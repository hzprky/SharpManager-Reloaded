"""SharpManager Reloaded: the Linux application (Python/Tk) for Sharp pocket computers with the Arduino interface.

Derived from the macOS V5.2 application of SharpManager-Updated (Linux port, English UI, diagnostics) and from SharpManager.
Copyright 2024 Wayne Venables / Codaris Computing (SharpManager)
Copyright 2026 Philippe Cavenel (macOS V5.2 application, protocol code, Linux port, firmware changes)
Copyright 2026-2027 Christian Becker (SharpManager Reloaded)
Licensed under the Apache License, Version 2.0; see LICENSE and NOTICE in the top folder of the package.
"""

import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import webbrowser
from types import SimpleNamespace
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from ce140f import LOC_FORMATS
from machinecode import (HEADER_SIZE, check_block, describe, existing_name, make_machine_code_file, name_problem,
                         parse_address, parse_header, suggest_name)
import etape
import theme
from protocol import E_SERIES, MACHINE_CODE_HEADER, MACHINE_CODE_TYPES, MAX_NAME, Driver, check_name, max_name, tape_name


PACKAGE_STATE = "2027-01-01_10"


def settings_path():
    """The file that remembers the pocket computer and the disk folder between runs."""
    override = os.environ.get("SHARPMANAGER_CONFIG")
    if override:
        return Path(override)
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "sharpmanager" / "settings.json"


def load_settings():
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(settings):
    try:
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings, indent=1), encoding="utf-8")
    except OSError:
        pass          # remembering is a convenience only


def resource_dir():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


TOOLS = resource_dir() / "PocketTools"
ICONS = resource_dir() / "icons"
PROJECT_URL = "https://github.com/hzprky/SharpManager-Reloaded"
APP_TITLE = "SharpManager Reloaded"
VERSION = "27.0.0"          # the version of the application; see CHANGELOG.md. PACKAGE_STATE below says which archive the code comes from

# (label shown in the GUI, --pc value for the PocketTools, cassette transfer supported, printer code style)
# The firmware generates and reads the 2 kHz / 4 kHz cassette signal of the PC-12xx/13xx/14xx
# family (also used by the PC-1245/1251). The PC-E220 and PC-E500 use a different cassette
# format (etape.py): the third value is False for them, because they have no .tap files; "Send .bas" sends
# BASIC programs to them (the firmware command 10), receiving follows.
# Printer code style: "ce126" = digit zero is 0xF0 (PC-1350/1360, PC-14xx, PC-E), "ascii" = plain
# ASCII (PC-1245/1251), "shifted" = every code is shifted left by one bit (PC-1260/1261/1262).
MODELS = [
    ("PC-1245/51", "1251", True, "ascii"),
    ("PC-1260/61/62", "1260", True, "shifted"),
    ("PC-1350", "1350", True, "ce126"),
    ("PC-1360", "1360", True, "ce126"),
    ("PC-1401/02", "1401", True, "ce126"),
    ("PC-1403/H", "1403", True, "ce126"),
    ("PC-1450", "1450", True, "ce126"),
    ("PC-1460", "1403", True, "ce126"),        # own serial interface and CE-140F; cassette and printer like the PC-1403/H
    ("PC-E220", "E220", False, "ce126"),
    ("PC-E500", "E500", False, "ce126"),
]
# Names used by earlier versions (kept in the settings file) and what they are called now
LEGACY_MODELS = {
    "PC-1245": "PC-1245/51", "PC-1251": "PC-1245/51",
    "PC-1260": "PC-1260/61/62", "PC-1261": "PC-1260/61/62", "PC-1262": "PC-1260/61/62",
    "PC-1401": "PC-1401/02", "PC-1402": "PC-1401/02",
    "PC-1403": "PC-1403/H", "PC-1403H": "PC-1403/H", "PC-1403/H/60": "PC-1403/H",
}
DEFAULT_MODEL = "PC-1403/H"


def run_tool(command, cwd):
    executable = TOOLS / command[0]
    if not executable.is_file():
        raise RuntimeError(f"Missing tool: {executable.name}. Run ./setup-linux.sh first.")
    result = subprocess.run([str(executable), *command[1:]], cwd=cwd,
                            capture_output=True, text=True, timeout=35)
    if result.returncode:
        raise RuntimeError(f"{executable.name} failed (exit code {result.returncode}):\n{result.stdout}\n{result.stderr}")
    return result.stdout


def check_basic(source):
    previous = 0
    for raw in source.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = re.match(r"^(\d+)(.+)$", line)
        if not match or not previous < int(match[1]) <= 65279:
            raise ValueError(f"The line numbers of a BASIC program must increase. Problem at: {line}")
        previous = int(match[1])
    if not previous:
        raise ValueError("The BASIC file is empty.")


def model_info(label):
    for entry in MODELS:
        if entry[0] == label:
            return entry
    raise ValueError(f"Unknown pocket computer: {label}")


def read_basic_source(path):
    """The text of a BASIC source file, or a ValueError that says what is wrong with the file (instead of a codec message)."""
    raw = Path(path).read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        name = Path(path).name
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            reason = "is saved as UTF-16 text. Save it as plain text (ASCII or UTF-8)."
        elif raw[:1] == b"\xff":
            reason = ("is probably a tokenized program, but pure ASCII text is expected!\nIt starts with the byte FF, like a program file "
                      "that a pocket computer saved itself (SAVE or CSAVE, tokenized BASIC with a 16-byte header). Send .bas needs "
                      "the program as plain text, lines like 10 PRINT \"HELLO\".")
        else:
            reason = (f"is not plain text (byte 0x{raw[exc.start]:02X} at position {exc.start}). Save it as plain text "
                      "(ASCII or UTF-8).")
        raise ValueError(f"Attention - the file {name} {reason}") from exc


def encode_basic(path, pc="1403", name=""):
    """A TAP for CLOAD made from a BASIC source; `name` (up to 7 characters, may be empty) becomes the program name."""
    name = check_name(name, pc)
    source = read_basic_source(path)
    check_basic(source)
    with tempfile.TemporaryDirectory(prefix="sharp-basic-") as folder:
        work = Path(folder)
        (work / "source.bas").write_text(source, encoding="utf-8")
        run_tool(["bas2img", f"--pc={pc}", "source.bas", "program.img"], folder)
        # Without a name the tape matches what CSAVE without a name writes. With a name, CLOAD "NAME" loads it
        # (confirmed on a PC-1403H, 16 December 2026).
        run_tool(["bin2wav", f"--pc={pc}"] + ([f"--name={name}"] if name else []) + ["--tap", "program.img", "program.tap"], folder)
        return (work / "program.tap").read_bytes()


def encode_basic_e(path, pc, name=""):
    """The blocks of a cassette file of the PC-E500 or PC-E220 (etape.build) made from a BASIC source; `name` may be empty."""
    name = check_name(name, pc)
    source = read_basic_source(path)
    check_basic(source)
    with tempfile.TemporaryDirectory(prefix="sharp-basic-") as folder:
        work = Path(folder)
        (work / "source.bas").write_text(source, encoding="utf-8")
        run_tool(["bas2img", "-q", f"--pc={pc}", "source.bas", "program.img"], folder)
        image = (work / "program.img").read_bytes()
    try:
        return etape.build(etape.TapeFile(etape.TYPE_BASIC, name, image, device=pc))
    except etape.EtapeError as exc:
        raise ValueError(str(exc)) from exc


def check_file_name_e(name):
    """The name of a file of the PC-E500 as NAME or NAME.EXT in capitals ("" for none), or a ValueError that says what is wrong."""
    name = name.strip()
    try:
        return etape.file_name(name) if name else ""
    except etape.EtapeError as exc:
        raise ValueError(str(exc)) from exc


def encode_machine_code_e(data, load, entry, pc, name=""):
    """The blocks of CSAVE M for the PC-E500 or PC-E220 (etape.build_memory) from raw `data` that is loaded at the address `load`;
    `entry` (the third value of CSAVE M) may be None. A ValueError says in words what is wrong."""
    name = check_name(name, pc)
    top = 0xFFFFF if pc == "E500" else 0xFFFF
    if not data:
        raise ValueError("The file is empty.")
    if load is None:
        raise ValueError("Enter the load address (hexadecimal), for example &B8000." if pc == "E500" else "Enter the load address (hexadecimal), for example &7800.")
    if not 0 <= load <= top or load + len(data) - 1 > top:
        raise ValueError(f"The block of {len(data)} bytes from &{load:X} must lie between &0000 and &{top:X}.")
    if entry is not None and not 0 <= entry <= top:
        raise ValueError(f"The entry address must be between &0000 and &{top:X}.")
    try:
        return etape.build_memory(name, data, load, entry)
    except etape.EtapeError as exc:
        raise ValueError(str(exc)) from exc


def encode_text_e(path, name=""):
    """The blocks of a file of the PC-E500 (type 04, for LOAD "CAS:" and OPEN "CAS:") made from a text file: lines end with CR LF, the
    characters become the character set of the pocket computer (CP437, like the BASIC source), the end mark 1A is added by etape. A file that
    is not UTF-8 text is taken as it is (for example a file that was received from the pocket computer). `name` is NAME or NAME.EXT."""
    name = check_file_name_e(name)
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        data = raw
    else:
        try:
            data = text.encode("cp437")
        except UnicodeEncodeError as exc:
            raise ValueError(f"The pocket computer has no character {text[exc.start]!r} (position {exc.start + 1}).") from exc
    data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n").replace(b"\n", b"\r\n")
    if etape.END_OF_FILE in data:
        raise ValueError("The file contains the byte 1A, which marks the end of a file on the pocket computer.")
    return etape.build_file(name, data)


def file_name_for(name, extension=""):
    """A name from the cassette (capitals, may contain signs that a file name should not have) as the proposal for a file name."""
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name.strip()).strip(" .") or "program"
    return name.lower() + extension


def decode_basic_e(blocks, pc):
    """The BASIC source of a program received from the PC-E500/E220 (the blocks of etape): the PocketTools read the signal, so the blocks
    are written as a short WAV file first (the same signal that the pocket computer would give)."""
    with tempfile.TemporaryDirectory(prefix="sharp-basic-") as folder:
        work = Path(folder)
        etape.write_wav(work / "received.wav", blocks, sync=2.0, pause_after_header=.5, pause_between_data=.5)
        run_tool(["wav2bin", "-q", f"--pc={pc}", "--type=bas", "--utf8=yes", "--width=0", "received.wav", "received.bas"], folder)
        source = (work / "received.bas").read_text(encoding="utf-8-sig")
    check_basic(source)
    return source


def e_series_sync(settings):
    """The length of the sync tone in front of every block for the PC-E500/E220 in seconds: the value "e_series_sync" of
    settings.json (0.5 to 20), else 5. Real devices send 3.4 to 8.7 s; some pocket computers need more than the 2 s of the PocketTools."""
    try:
        value = float(settings.get("e_series_sync", etape.DEFAULT_SYNC))
    except (TypeError, ValueError):
        return etape.DEFAULT_SYNC
    return min(20.0, max(0.5, value)) if value == value else etape.DEFAULT_SYNC


def decode_basic(tape, pc="1403"):
    if len(tape) < 10 or tape[0] not in (0x20, 0x70, 0x72):
        raise ValueError("Protected or non-BASIC cassette; keep the .tap file")
    with tempfile.TemporaryDirectory(prefix="sharp-basic-") as folder:
        work = Path(folder)
        (work / "received.tap").write_bytes(tape)
        run_tool(["wav2bin", f"--pc={pc}", "--tap", "--type=bas",
                  "--utf8=yes", "--width=0", "received.tap", "received.bas"], folder)
        source = (work / "received.bas").read_text(encoding="utf-8-sig")
        check_basic(source)
        return source


def encode_machine_code(data, load, pc="1403", name=""):
    """A TAP (type 0x76, 19 byte header) for CLOAD M that loads `data` at the address `load`; `name` is the optional program name."""
    name = check_name(name, pc)
    check_block(data, load)
    with tempfile.TemporaryDirectory(prefix="sharp-code-") as folder:
        work = Path(folder)
        (work / "data.bin").write_bytes(data)
        run_tool(["bin2wav", f"--pc={pc}", "--type=bin", f"--addr=0x{load:X}"] + ([f"--name={name}"] if name else [])
                 + ["--tap", "data.bin", "program.tap"], folder)
        return (work / "program.tap").read_bytes()


def decode_machine_code(tape, pc="1403"):
    """Splits a machine code cassette (type 0x76, or 0x26 of the old series) into its data with wav2bin. Returns (data, name, start, end); the name
    is empty if there is none, start and end are None if the report of wav2bin cannot be read."""
    if len(tape) < MACHINE_CODE_HEADER or tape[0] not in MACHINE_CODE_TYPES:
        raise ValueError("Not a machine code cassette")
    with tempfile.TemporaryDirectory(prefix="sharp-code-") as folder:
        work = Path(folder)
        (work / "received.tap").write_bytes(tape)
        report = run_tool(["wav2bin", f"--pc={pc}", "--tap", "--type=bin", "received.tap", "received.bin"], folder)
        data = (work / "received.bin").read_bytes()
    name = re.search(r"Save name[ \t]*:[ \t]*(.*)", report)
    start = re.search(r"Start address\s*:\s*0x([0-9A-Fa-f]+)", report)
    end = re.search(r"End\s+address\s*:\s*0x([0-9A-Fa-f]+)", report)
    return (data, name[1].strip() if name else "", int(start[1], 16) if start else None,
            int(end[1], 16) if end else None)


def describe_received_machine_code(name, start, end, size):
    """The log line for a received machine code cassette, for example: Machine code (no name): 0xF200-0xF20F, 16 bytes"""
    span = f": 0x{start:04X}-0x{end:04X}, {size} bytes" if start is not None and end is not None else f": {size} bytes"
    return f"Machine code {name or '(no name)'}{span}"


def ports():
    from serial.tools import list_ports
    # USB serial adapters on Linux use ttyUSB (FTDI, CH340/CH341) or ttyACM. The editable
    # combobox also accepts a stable /dev/serial/by-id/... path typed by hand.
    found = {}
    for port in list_ports.comports(include_links=True):
        if port.device.startswith(("/dev/ttyUSB", "/dev/ttyACM", "/dev/serial/")):
            found[port.device] = getattr(port, "vid", None) == 0x0403
    return sorted(found, key=lambda device: (not found[device], device))


def filetype(label, *extensions):
    """A file dialog filter that ignores the case of the extensions. Tk compares them exactly on Linux, so `*.tap` would
    not list MCTEST.TAP. Tcl's glob has character sets, so `tap` becomes `*.[tT][aA][pP]` (Tk shows only the label)."""
    return label, tuple("*." + "".join(f"[{c.lower()}{c.upper()}]" if c.isalpha() else c for c in extension)
                        for extension in extensions)


TAP_FILES = filetype("Sharp cassette", "tap")
BAS_FILES = filetype("BASIC program", "bas")
BIN_FILES = filetype("Machine code", "bin")
TXT_FILES = filetype("Text file", "txt")


def setup_file_dialogs(root):
    """Tk's own file dialog shows hidden files and has no switch for them. Hide them, show Tk's "Show hidden files"
    checkbox (Alt+H) and keep the choice for the whole session. tkfbox.tcl sets these variables when it is first loaded,
    so it is loaded now and the values are set afterwards.
    Ctrl+H toggles the checkbox as in Nemo. The dialogs are modal and their widgets do not exist yet, so the binding is
    global and only acts inside a file or folder dialog (`__tk_filedialog`, `__tk_choosedir`). The name field needs its
    own class binding with `break`; ttk's would otherwise delete the character before the cursor."""
    tcl = root.tk
    try:
        tcl.eval("auto_load ::tk::dialog::file::; "
                 "set ::tk::dialog::file::showHiddenVar 0; set ::tk::dialog::file::showHiddenBtn 1")
        in_dialog = r"[regexp {\.__tk_(filedialog|choosedir)\.} %W]"
        toggle = "catch {[winfo toplevel %W].contents.f2.hidden invoke}"
        tcl.call("bind", "all", "<Control-h>", "if {" + in_dialog + "} {" + toggle + "}")
        original = tcl.call("bind", "TEntry", "<Control-h>")
        if "__tk_" not in original:
            tcl.call("bind", "TEntry", "<Control-h>",
                     "if {" + in_dialog + "} {" + toggle + "; break}\n" + original)
    except tk.TclError:
        pass
    # The file list of the dialog is a canvas that Tk paints white with black text. Colour it like an entry of the current theme
    # each time a dialog builds its list, so that it follows a switch between the dark and the light theme.
    try:
        tcl.eval("auto_load ::tk::IconList; "
                 "if {\"CreateOrig\" ni [info class methods ::tk::IconList -all -private]} {"
                 "oo::define ::tk::IconList {renamemethod Create CreateOrig; method Create {} {"
                 "my CreateOrig; "
                 "set fill [ttk::style lookup TEntry -foreground]; "
                 "$canvas configure -background [ttk::style lookup TEntry -fieldbackground]}}}")
    except tk.TclError:
        pass


def suggested_tap_name(tape):
    """The file name the save dialog proposes for a received cassette: the program name from its header plus .tap, or
    PROGRAM.tap when the tape has no name. Characters that a file name cannot hold (or that would climb out of the
    folder) are dropped, so that the name stays a plain file name on every system."""
    name = "".join(character for character in tape_name(tape) if character not in '\\/:*?"<>|?').strip(" .")
    return (name or "PROGRAM") + ".tap"


class Application:
    def __init__(self):
        self.root = tk.Tk()
        setup_file_dialogs(self.root)
        self.settings = load_settings()
        self.model = tk.StringVar(value=self.remembered_model())
        self.root.title(self.title_text())
        self.root.geometry("940x680")
        self.root.minsize(860, 560)
        self.load_icon()
        self.menus = []          # all menus, so that a change of the theme can colour them again
        self.palette = theme.apply(self.root, self.settings.get("theme"))
        self.dark_theme = tk.BooleanVar(value=theme.theme_name(self.settings.get("theme")) == "dark")
        self.events = queue.Queue()
        self.driver = Driver(lambda kind, data: self.events.put((kind, data)))
        self.driver.print_style = self.print_style()
        self.settings.pop("tape_swap_name", None)      # the test switch of 16 December 2026 is gone; the setting is ignored
        self.driver.emit("log", f"{APP_TITLE} {VERSION}, package {PACKAGE_STATE}")
        loc_format = self.settings.get("disk_loc_format")
        if isinstance(loc_format, int) and 1 <= loc_format <= len(LOC_FORMATS):
            self.driver.disk.loc_format = loc_format - 1         # a fixed LOC reply format: no trying
            self.driver.disk.loc_auto = False
        status = self.settings.get("disk_not_found_status")
        if isinstance(status, int) and 1 <= status <= 255:
            self.driver.disk.not_found_status = status       # see the README: which ERROR the pocket computer shows
        self.disk_folder = tk.StringVar()
        self.set_disk_folder(self.settings.get("disk_directory"), remember=False)
        self.busy = False
        self.connected = False
        self.silent = False             # automatic connection attempts must not open error dialogs
        self.user_disconnect = False    # after Disconnect the app does not reconnect on its own
        self.reconnect_scheduled = False
        self.reconnect_reported = False
        self.port = tk.StringVar(value=self.settings.get("port", ""))
        self.auto_connect = tk.BooleanVar(value=bool(self.settings.get("auto_connect", True)))
        self.auto_reconnect = tk.BooleanVar(value=bool(self.settings.get("auto_reconnect", True)))
        self.debug_print = tk.BooleanVar(value=False)

        # The status bar is packed first, so that it keeps the bottom of the window.
        status = ttk.Frame(self.root, style="Panel.TFrame", padding=(12, 4))
        status.pack(side="bottom", fill="x")
        self.status_dot = ttk.Label(status, text="\u25cf", style="Status.TLabel")
        self.status_dot.pack(side="left")
        self.status_text = tk.StringVar()
        ttk.Label(status, textvariable=self.status_text, style="Status.TLabel").pack(side="left", padx=(6, 0))
        self.busy_text = tk.StringVar(value="Idle")
        ttk.Label(status, textvariable=self.busy_text, style="Status.TLabel").pack(side="right")

        # Row 1: the connection, and the menu on the right.
        top = ttk.Frame(self.root, padding=(12, 10, 12, 6))
        top.pack(fill="x")
        self.top_row = top
        ttk.Label(top, text="Serial port").pack(side="left")
        self.selection = ttk.Combobox(top, textvariable=self.port, width=28)
        self.selection.pack(side="left", padx=(6, 4))
        refresh_button = ttk.Button(top, text="\u27f3", command=self.refresh)
        refresh_button.pack(side="left")
        self.add_tooltip(refresh_button, "Refresh the list of serial ports")
        self.connect_button = ttk.Button(top, text="Connect", width=13, command=self.connect_clicked)
        self.connect_button.pack(side="left", padx=(8, 4))
        self.disconnect_button = ttk.Button(top, text="Disconnect", width=13, command=self.disconnect_clicked)
        self.disconnect_button.pack(side="left")
        ping_button = ttk.Button(top, text="Ping", command=lambda: self.start("ping"))
        ping_button.pack(side="left", padx=(4, 0))
        self.add_tooltip(ping_button, "Check the connection to the Arduino")
        menubutton = ttk.Menubutton(top, text="Menu")
        menubutton.pack(side="right")
        self.main_menu = tk.Menu(menubutton, tearoff=False)
        self.register_menu(self.main_menu)
        self.main_menu.add_checkbutton(label="Connect automatically", variable=self.auto_connect, command=self.options_changed)
        self.main_menu.add_checkbutton(label="Reconnect automatically", variable=self.auto_reconnect, command=self.options_changed)
        self.main_menu.add_checkbutton(label="Debug log", variable=self.debug_print, command=self.debug_print_changed)
        self.main_menu.add_separator()
        self.main_menu.add_checkbutton(label="Dark theme", variable=self.dark_theme, command=self.theme_changed)
        self.main_menu.add_separator()
        self.main_menu.add_command(label=f"About {APP_TITLE}\u2026", command=self.show_about)
        self.main_menu.add_separator()
        self.main_menu.add_command(label="Quit", accelerator="Ctrl+Q", command=self.close)
        menubutton["menu"] = self.main_menu
        self.root.bind("<Control-q>", lambda _event: self.close())

        # Row 2: the pocket computer and the cassette functions; row 3: the disk of the CE-140F.
        groups = ttk.Frame(self.root, padding=(12, 4, 12, 6))
        groups.pack(fill="x")
        cassette = ttk.LabelFrame(groups, text=" Pocket computer ", padding=(8, 4, 8, 8))
        cassette.pack(fill="x")
        chooser = ttk.Combobox(cassette, textvariable=self.model, width=13, state="readonly",
                               values=[entry[0] for entry in MODELS])
        chooser.pack(side="left", padx=(0, 8))
        chooser.bind("<<ComboboxSelected>>", self.model_changed)
        ttk.Separator(cassette, orient="vertical").pack(side="left", fill="y", padx=(0, 8), pady=2)
        self.functions = ttk.Frame(cassette)
        self.functions.pack(side="left")
        ttk.Label(self.functions, text="Cassette: send", style="Dim.TLabel").pack(side="left", padx=(0, 6))
        # The arrows tell the direction; the hints carry the names that the messages and the documentation use.
        for text, command, hint in (("\u2191 .tap", self.send_tap, "Send .tap: a cassette image made by bin2wav (CLOAD)"),
                                    ("\u2191 .bas", self.send_basic, "Send .bas: a BASIC program as text (CLOAD)"),
                                    ("\u2191 .bin\u2026", self.send_machine_code, "Send .bin: machine code (CLOAD M)"),
                                    ("\u2191 text", self.send_text, "Send text: a text file or data file for LOAD \"CAS:\" / OPEN \"CAS:\" (PC-E500)")):
            button = ttk.Button(self.functions, text=text, command=command)
            button.pack(side="left", padx=(0, 4))
            self.add_tooltip(button, hint)
        ttk.Separator(self.functions, orient="vertical").pack(side="left", fill="y", padx=8, pady=2)
        ttk.Label(self.functions, text="receive", style="Dim.TLabel").pack(side="left", padx=(0, 6))
        receive_button = ttk.Button(self.functions, text="\u2193 CSAVE", command=self.receive)
        receive_button.pack(side="left", padx=(0, 4))
        self.add_tooltip(receive_button, "Receive CSAVE: take a program that the pocket computer sends with CSAVE")
        self.cancel_button = ttk.Button(self.functions, text="Cancel", command=self.cancel_receive, state="disabled")
        self.cancel_button.pack(side="left")
        self.show_connection()

        disk = ttk.LabelFrame(groups, text=" Disk (CE-140F) ", padding=(8, 4, 8, 8))
        disk.pack(fill="x", pady=(6, 0))
        ttk.Entry(disk, textvariable=self.disk_folder, state="readonly").pack(side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(disk, text="Choose\u2026", command=self.choose_disk_folder).pack(side="left", padx=(0, 4))
        ttk.Button(disk, text="No disk", command=lambda: self.set_disk_folder(None)).pack(side="left", padx=(0, 4))
        ttk.Button(disk, text="Binary file\u2026", command=self.machine_code_dialog).pack(side="left")

        # Two panes side by side with a divider the user can drag: the log on the left and, like the paper strip of the
        # CE-126P printer, a narrow printer strip on the right. Everything the Sharp prints (LPRINT, LLIST) goes to the strip.
        panes = ttk.PanedWindow(self.root, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        log_pane = ttk.Frame(panes)
        printer_pane = ttk.Frame(panes)
        panes.add(log_pane, weight=1)
        panes.add(printer_pane, weight=0)       # the strip keeps its paper width; the log gets the rest

        header = ttk.Frame(log_pane)
        header.pack(fill="x", pady=(0, 3))
        ttk.Label(header, text="LOG", style="Dim.TLabel").pack(side="left")
        ttk.Button(header, text="Save\u2026", style="Tool.TButton", command=self.save_log).pack(side="right")
        ttk.Button(header, text="Clear", style="Tool.TButton", command=self.clear_log).pack(side="right")
        ttk.Button(header, text="Copy", style="Tool.TButton", command=self.copy_selection).pack(side="right")
        holder = ttk.Frame(log_pane)
        holder.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(holder, orient="vertical")
        scroll.pack(side="right", fill="y")
        self.output = tk.Text(holder, wrap="word", state="disabled", width=60, relief="flat", borderwidth=0, highlightthickness=1,
                              padx=8, pady=6, yscrollcommand=scroll.set)
        self.output.pack(side="left", fill="both", expand=True)
        scroll.configure(command=self.output.yview)

        printer_header = ttk.Frame(printer_pane)
        printer_header.pack(fill="x", pady=(0, 3), padx=(4, 0))
        ttk.Label(printer_header, text="PRINTER", style="Dim.TLabel").pack(side="left")
        ttk.Button(printer_header, text="Save\u2026", style="Tool.TButton", command=self.save_printout).pack(side="right")
        ttk.Button(printer_header, text="Clear", style="Tool.TButton", command=self.clear_printout).pack(side="right")
        ttk.Button(printer_header, text="Copy", style="Tool.TButton",
                   command=lambda: self.copy_selection(self.printout)).pack(side="right")
        # a paper strip: fixed-pitch text on a paper-coloured background, about as wide as the paper of the CE-126P (24 characters)
        self.printout = tk.Text(printer_pane, wrap="char", state="disabled", width=28, font="TkFixedFont", relief="flat",
                                padx=10, pady=8, borderwidth=0, highlightthickness=1)
        self.printout.pack(fill="both", expand=True, padx=(4, 0))
        self.recolor_widgets()
        # Right mouse button: copy and select all (Ctrl+C works as usual)
        self.log_menu = self.make_text_menu(self.output)
        self.print_menu = self.make_text_menu(self.printout)
        self.refresh()
        self.root.after(80, self.poll)
        self.root.after(700, self.auto_connect_start)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def remembered_model(self):
        remembered = self.settings.get("model")
        remembered = LEGACY_MODELS.get(remembered, remembered)
        return remembered if any(entry[0] == remembered for entry in MODELS) else DEFAULT_MODEL

    def add_tooltip(self, widget, text):
        return theme.Tooltip(widget, text)

    def register_menu(self, menu):
        """Remembers a menu so that a change of the theme colours it, and colours it now."""
        self.menus.append(menu)
        theme.recolor_menu(menu, self.palette)

    def recolor_widgets(self):
        """The widgets that are not ttk widgets take their colours from the palette: the log, the printer strip, the menus."""
        theme.recolor_text(self.output, self.palette)
        theme.recolor_text(self.printout, self.palette, paper=True)
        for menu in self.menus:
            theme.recolor_menu(menu, self.palette)
        theme.recolor_comboboxes(self.root, self.palette)

    def theme_changed(self):
        """Dark theme on or off (menu): applies it at once and remembers it in settings.json."""
        name = "dark" if self.dark_theme.get() else "light"
        self.settings["theme"] = name
        save_settings(self.settings)
        self.palette = theme.apply(self.root, name)
        self.recolor_widgets()
        self.update_status()

    def update_status(self):
        """The status bar: connection, port, pocket computer, disk folder, and whether a transfer is running."""
        if not hasattr(self, "status_text"):
            return
        palette = self.palette
        state = f"Connected  \u00b7  {self.port.get().strip()}" if self.connected else "Not connected"
        disk = self.disk_folder.get()
        self.status_text.set(f"{state}  \u00b7  {self.model.get()}  \u00b7  " + (f"Disk: {disk}" if disk else "No disk"))
        self.status_dot.configure(foreground=palette["green"] if self.connected else palette["red"])
        self.busy_text.set("Busy" if self.busy else "Idle")

    def add_link(self, parent, text, url):
        """A label that opens a web page when it is clicked (kept in self.about_links for the tests)."""
        label = ttk.Label(parent, text=text, cursor="hand2", style="Link.TLabel")
        label.pack(anchor="w")
        label.bind("<Button-1>", lambda _event: webbrowser.open(url))
        label.link_url = url
        self.about_links.append(label)

    def show_about(self):
        """The About window: version, package state, firmware of the connected Arduino, what the program is based on."""
        window = tk.Toplevel(self.root)
        window.title(f"About {APP_TITLE}")
        window.transient(self.root)
        window.resizable(False, False)
        frame = ttk.Frame(window, padding=(24, 20, 24, 16))
        frame.pack()
        title_font = tkfont.nametofont("TkDefaultFont").copy()
        title_font.configure(size=16, weight="bold")
        window.title_font = title_font                       # keep the font alive as long as the window exists
        ttk.Label(frame, text=APP_TITLE, font=title_font).pack(anchor="w")
        ttk.Label(frame, text=f"Version {VERSION}  \u00b7  package {PACKAGE_STATE}", style="Dim.TLabel").pack(anchor="w")
        ttk.Label(frame, justify="left", wraplength=470, text=(
            "Transfer programs and files between a PC and Sharp pocket computers through an Arduino interface: cassette "
            "(.tap, .bas, .bin, text), CE-140F disk emulation, and printer capture (LPRINT, LLIST).")).pack(anchor="w", pady=(12, 0))
        ttk.Label(frame, text="Arduino firmware", style="Dim.TLabel").pack(anchor="w", pady=(14, 0))
        firmware = self.driver.firmware_label if self.connected else ""
        ttk.Label(frame, justify="left", wraplength=470, text=firmware or "not connected").pack(anchor="w")
        ttk.Label(frame, text="Project page", style="Dim.TLabel").pack(anchor="w", pady=(14, 0))
        self.about_links = []
        self.add_link(frame, PROJECT_URL, PROJECT_URL)
        ttk.Label(frame, text="Based on", style="Dim.TLabel").pack(anchor="w", pady=(14, 0))
        self.add_link(frame, "SharpManager by Wayne Venables (Codaris Computing)", "https://github.com/codaris/SharpManager")
        self.add_link(frame, "SharpManager-Updated by Philippe Cavenel", "https://github.com/PhilippeCavenel/SharpManager-Updated")
        ttk.Label(frame, text="PocketTools 2.1.1 (bas2img, bin2wav, wav2bin)").pack(anchor="w")
        ttk.Label(frame, text="License", style="Dim.TLabel").pack(anchor="w", pady=(14, 0))
        ttk.Label(frame, justify="left", wraplength=470, text=(
            "Apache License 2.0. Copyright 2026-2027 Christian Becker; see the licenses for the parts of others.")).pack(anchor="w")
        buttons = ttk.Frame(frame)
        buttons.pack(anchor="e", pady=(16, 0))
        ttk.Button(buttons, text="Licenses\u2026", command=self.show_licenses).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="Close", command=window.destroy).pack(side="left")
        window.bind("<Escape>", lambda _event: window.destroy())
        window.update_idletasks()
        window.geometry(f"+{self.root.winfo_rootx() + max(0, (self.root.winfo_width() - window.winfo_width()) // 2)}"
                        f"+{self.root.winfo_rooty() + 90}")
        self.about_window = window
        return window

    def show_licenses(self):
        """A window with the license and notice files of the package (whichever of them are next to the program)."""
        base = resource_dir()
        pieces = []
        for path in (base.parent / "LICENSE", base.parent / "NOTICE", TOOLS / "NOTICE.txt", base / "LICENSE-SharpManager.txt"):
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            pieces.append(f"===== {path.name} =====\n\n{text.strip()}\n")
        window = tk.Toplevel(self.root)
        window.title("Licenses")
        window.transient(self.root)
        window.geometry("760x520")
        frame = ttk.Frame(window, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Button(frame, text="Close", command=window.destroy).pack(side="bottom", anchor="e", pady=(10, 0))
        holder = ttk.Frame(frame)
        holder.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(holder, orient="vertical")
        scroll.pack(side="right", fill="y")
        view = tk.Text(holder, wrap="word", relief="flat", borderwidth=0, highlightthickness=1, padx=8, pady=6,
                       yscrollcommand=scroll.set)
        view.pack(side="left", fill="both", expand=True)
        scroll.configure(command=view.yview)
        view.insert("1.0", "\n".join(pieces) or "The license files were not found next to the program.")
        view.configure(state="disabled")
        theme.recolor_text(view, self.palette)
        window.bind("<Escape>", lambda _event: window.destroy())
        self.license_window = window
        return window

    def options_changed(self):
        self.settings["auto_connect"] = self.auto_connect.get()
        self.settings["auto_reconnect"] = self.auto_reconnect.get()
        save_settings(self.settings)

    def connect_clicked(self):
        self.user_disconnect = False
        self.silent = False
        self.start("connect", self.port.get().strip())

    def disconnect_clicked(self):
        self.user_disconnect = True
        self.start("disconnect")

    def try_connect_silently(self):
        """Connects without error dialogs when the remembered port is there; True if an attempt was started."""
        port = self.port.get().strip()
        if self.busy or self.connected or not port or not os.path.exists(port):
            return False
        self.silent = True
        self.start("connect", port)
        return True

    def auto_connect_start(self):
        if not self.auto_connect.get():
            return
        port = self.port.get().strip()
        if not port or not os.path.exists(port):
            self.append(f"Automatic connection: {'no serial port chosen' if not port else 'port ' + port + ' not found'}\n")
        elif self.try_connect_silently():
            self.append(f"Connecting automatically to {port}\u2026\n")

    def schedule_reconnect(self):
        if self.auto_reconnect.get() and not self.user_disconnect and not self.reconnect_scheduled:
            self.reconnect_scheduled = True
            self.root.after(3000, self.reconnect_tick)

    def reconnect_tick(self):
        self.reconnect_scheduled = False
        if self.connected or self.user_disconnect or not self.auto_reconnect.get():
            return
        if not self.reconnect_reported:
            self.reconnect_reported = True
            self.append("Connection lost. Trying to reconnect automatically (press Disconnect to stop)\u2026\n")
        self.try_connect_silently()
        self.schedule_reconnect()

    def set_disk_folder(self, path, remember=True):
        """Selects the folder that acts as the CE-140F disk (None switches the disk off)."""
        self.driver.disk.directory = path
        folder = self.driver.disk.directory               # None if the folder does not exist
        self.disk_folder.set(folder or "")
        self.update_status()
        if remember:
            self.settings["disk_directory"] = folder
            save_settings(self.settings)
            self.append(f"Disk folder: {folder}\n" if folder else "Disk folder: none\n")

    def disk_dialog_options(self):
        """File dialogs for the pocket computer start in the CE-140F disk folder, if one is set and still exists."""
        folder = self.disk_folder.get()
        return {"initialdir": folder} if folder and Path(folder).is_dir() else {}

    def save_dialog_options(self):
        """File dialogs for the log and the printout start in the CE-140F disk folder; without a usable disk folder they start in the home folder."""
        return self.disk_dialog_options() or {"initialdir": str(Path.home())}

    def choose_disk_folder(self):
        folder = filedialog.askdirectory(title="Folder that acts as the CE-140F disk",
                                         initialdir=self.disk_folder.get() or str(Path.home()))
        if folder:
            self.set_disk_folder(folder)

    def create_machine_code_file(self, source, load_text, entry_text, name, confirm_overwrite=None):
        """Writes a file for LOAD M into the disk folder: a raw file gets the 16-byte header (load address, optional start
        address), a file that already has a header is copied unchanged. Returns the path, None if the user does not want to
        replace an existing file. A ValueError carries the reason in words for the user."""
        folder = self.driver.disk.directory
        if not folder:
            raise ValueError("Choose the disk folder first; the file is written there.")
        problem = name_problem(name)
        if problem:
            raise ValueError(problem)
        try:
            data = Path(source).read_bytes()
        except OSError as exc:
            raise ValueError(f"Cannot read {source}: {exc}")
        found = parse_header(data)
        if found:
            content, text = data, describe(found) + " (the file already had a header, copied unchanged)"
        else:
            content = make_machine_code_file(data, parse_address(load_text), parse_address(entry_text))
            text = describe(parse_header(content))
        existing = existing_name(folder, name)
        path = Path(folder) / (existing or name)
        if existing:
            replace = confirm_overwrite or (lambda target: messagebox.askyesno("Machine code file", f"{target} exists. Replace it?"))
            if not replace(str(path)):
                return None
        path.write_bytes(content)
        self.append(f"Machine code file {path.name} written to {folder}: {text}. On the pocket computer: LOAD M\"{path.name}\"\n")
        return path

    def machine_code_source_info(self, source, load_text):
        """One line for the user about the file chosen for CLOAD M."""
        try:
            data = Path(source).read_bytes()
        except OSError as exc:
            return f"Cannot read the file: {exc}"
        found = parse_header(data)
        if found and found["kind"] == "machine code":
            text = (f"This file has a CE-140F header: {describe(found)}. The header is not sent; its load address is used "
                    "unless you enter another one.")
            if found["entry"]:
                text += f" A cassette has no start address: after loading, start the program with CALL &{found['entry']:04X}."
            return text
        if found:
            return "This is a tokenized BASIC file, not machine code."
        try:
            start = parse_address(load_text)
        except ValueError:
            start = None
        span = f", at &{start:04X} to &{start + len(data) - 1:04X}" if start is not None and data and start + len(data) <= 0x10000 else ""
        return f"{len(data)} bytes of raw data{span}."

    def machine_code_source(self, source, load_text):
        """The data of a raw file or of a file with a CE-140F header (the header is dropped and its load address is used unless one is
        entered) and the load address (None if there is none). A ValueError carries the reason in words."""
        if not source:
            raise ValueError("Choose the machine code file first.")
        try:
            data = Path(source).read_bytes()
        except OSError as exc:
            raise ValueError(f"Cannot read {source}: {exc}")
        load = parse_address(load_text, 5 if self.pc_arg() == "E500" else 4)
        found = parse_header(data)
        if found and found["kind"] != "machine code":
            raise ValueError("This is a tokenized BASIC file, not machine code. Use Send .tap for a cassette file or "
                             "Send .bas for a BASIC source.")
        if found:
            if found["size"] < found["length"]:
                raise ValueError("The file is shorter than its header says.")
            data = data[HEADER_SIZE:HEADER_SIZE + found["length"]]
            if load is None:
                load = found["load"]
        return data, load

    def machine_code_tape(self, source, load_text, name=""):
        """The TAP for CLOAD M made from a raw file or from a file with a CE-140F header (its header is dropped and its
        load address is used unless one is entered); `name` is the optional program name. A ValueError carries the
        reason in words for the user."""
        name = check_name(name, self.pc_arg())
        data, load = self.machine_code_source(source, load_text)
        return encode_machine_code(data, load, self.pc_arg(), name)

    def machine_code_blocks_e(self, source, load_text, entry_text="", name=""):
        """The cassette blocks of CSAVE M for the PC-E500 or PC-E220 from the same kinds of file (see machine_code_tape)."""
        pc = self.pc_arg()
        name = check_name(name, pc)
        data, load = self.machine_code_source(source, load_text)
        return encode_machine_code_e(data, load, parse_address(entry_text, 5 if pc == "E500" else 4), pc, name)

    def send_machine_code(self):
        """Send machine code with CLOAD M: opens the window for the file and the load address."""
        if self.is_e_series():
            if not self.connected:
                messagebox.showwarning("Not connected", "There is no connection to the Arduino.\nChoose the port and click Connect first.")
                return None
            if not self.driver.tape_e_send:
                messagebox.showinfo("Firmware", "The cassette of the PC-E220/E500 needs the newer firmware of the Arduino: its identification "
                                                "must contain \"tape E-series send\". Flash SharpStreamSafe from the firmware folder.")
                return None
        elif not self.transfer_possible():
            return None
        return self.send_machine_code_dialog()

    def send_machine_code_dialog(self):
        window = tk.Toplevel(self.root)
        window.title("Send binary file (CLOAD M)")
        window.transient(self.root)
        window.resizable(False, False)
        source = tk.StringVar()
        load = tk.StringVar(value=self.settings.get("machine_code_load", ""))
        name = tk.StringVar()
        entry = tk.StringVar()
        e_series = self.is_e_series()
        info = tk.StringVar(value="Choose a raw file (without header) or a machine code file of the CE-140F.")
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)

        def refresh_info(*_):
            if source.get():
                info.set(self.machine_code_source_info(source.get(), load.get()))

        def browse():
            path = filedialog.askopenfilename(parent=window, title="Binary file",
                                              filetypes=[BIN_FILES, ("All files", "*")], **self.disk_dialog_options())
            if path:
                source.set(path)
                refresh_info()

        def send():
            try:
                if e_series:
                    tape = self.machine_code_blocks_e(source.get(), load.get(), entry.get(), name.get())
                else:
                    tape = self.machine_code_tape(source.get(), load.get(), name.get())
            except (ValueError, RuntimeError) as exc:
                messagebox.showerror("Send binary file", str(exc), parent=window)
                return
            if load.get().strip():
                self.settings["machine_code_load"] = load.get().strip()
                save_settings(self.settings)
            window.destroy()
            program = check_name(name.get(), self.pc_arg())
            command = f'CLOAD M "{program}"' if program else "CLOAD M"
            if e_series:
                self.confirm_send_e(tape, command)
            else:
                self.confirm_send(lambda: tape, command)

        ttk.Label(frame, text="File").grid(row=0, column=0, sticky="w")
        ttk.Entry(frame, textvariable=source, state="readonly", width=48).grid(row=0, column=1, padx=8, sticky="we")
        ttk.Button(frame, text="Browse\u2026", command=browse).grid(row=0, column=2)
        ttk.Label(frame, text="Load address (hex)").grid(row=1, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(frame, textvariable=load, width=10).grid(row=1, column=1, padx=8, pady=(10, 0), sticky="w")
        ttk.Label(frame, text="Program name (optional)").grid(row=2, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(frame, textvariable=name, width=10).grid(row=2, column=1, padx=8, pady=(10, 0), sticky="w")
        if e_series:
            ttk.Label(frame, text="Entry address (optional, hex)").grid(row=3, column=0, sticky="w", pady=(10, 0))
            ttk.Entry(frame, textvariable=entry, width=10).grid(row=3, column=1, padx=8, pady=(10, 0), sticky="w")
        ttk.Label(frame, textvariable=info, wraplength=600, justify="left").grid(row=4, column=0, columnspan=3, sticky="w", pady=(12, 0))
        ttk.Label(frame, text=f"Click Send, then enter CLOAD M on the pocket computer (CLOAD M \"NAME\" if you gave a "
                              f"program name of up to {max_name(self.pc_arg())} characters). The data is loaded at the address above.",
                  wraplength=600, justify="left").grid(row=5, column=0, columnspan=3, sticky="w", pady=(6, 0))
        buttons = ttk.Frame(frame)
        buttons.grid(row=6, column=0, columnspan=3, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="Send", command=send).pack(side="left")
        ttk.Button(buttons, text="Close", command=window.destroy).pack(side="left", padx=(8, 0))
        load.trace_add("write", refresh_info)
        frame.columnconfigure(1, weight=1)
        self.send_machine_code_window = window
        window.fields = {"source": source, "load": load, "name": name, "entry": entry, "send": send}
        return window

    def machine_code_dialog(self):
        """A small window: pick a raw machine code file, enter the load address, and the app writes it with the header."""
        folder = self.driver.disk.directory
        if not folder:
            messagebox.showinfo("Binary file", "Choose the disk folder first; the new file is written there.")
            return None
        window = tk.Toplevel(self.root)
        window.title("Binary file for LOAD M")
        window.transient(self.root)
        window.resizable(False, False)
        source, name = tk.StringVar(), tk.StringVar()
        load = tk.StringVar(value=self.settings.get("machine_code_load", ""))
        entry = tk.StringVar()
        info = tk.StringVar(value="Choose a raw file (without header) or a file that already has one.")
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)

        def refresh_info(*_):
            path = source.get()
            if not path:
                return
            try:
                data = Path(path).read_bytes()
            except OSError as exc:
                info.set(f"Cannot read the file: {exc}")
                return
            found = parse_header(data)
            if found:
                info.set(f"This file already has a header: {describe(found)}. It is copied unchanged.")
                return
            try:
                start = parse_address(load.get())
            except ValueError:
                start = None
            span = f", at &{start:04X} to &{start + len(data) - 1:04X}" if start is not None and data and start + len(data) <= 0x10000 else ""
            info.set(f"{len(data)} bytes of raw data{span}.")

        def browse():
            path = filedialog.askopenfilename(parent=window, title="Raw binary file", initialdir=folder,
                                              filetypes=[BIN_FILES, ("All files", "*")])
            if path:
                source.set(path)
                name.set(suggest_name(path))
                refresh_info()

        def create():
            try:
                path = self.create_machine_code_file(source.get(), load.get(), entry.get(), name.get().strip())
            except ValueError as exc:
                messagebox.showerror("Binary file", str(exc), parent=window)
                return
            if path is None:
                return
            if load.get().strip():
                self.settings["machine_code_load"] = load.get().strip()
                save_settings(self.settings)
            window.destroy()

        ttk.Label(frame, text="Raw file").grid(row=0, column=0, sticky="w")
        ttk.Entry(frame, textvariable=source, state="readonly", width=48).grid(row=0, column=1, padx=8, sticky="we")
        ttk.Button(frame, text="Browse\u2026", command=browse).grid(row=0, column=2)
        ttk.Label(frame, text="Load address (hex)").grid(row=1, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(frame, textvariable=load, width=10).grid(row=1, column=1, padx=8, pady=(10, 0), sticky="w")
        ttk.Label(frame, text="Start address (hex, optional)").grid(row=2, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(frame, textvariable=entry, width=10).grid(row=2, column=1, padx=8, pady=(6, 0), sticky="w")
        ttk.Label(frame, text="Name on the disk").grid(row=3, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(frame, textvariable=name, width=16).grid(row=3, column=1, padx=8, pady=(6, 0), sticky="w")
        ttk.Label(frame, textvariable=info, wraplength=600, justify="left").grid(row=4, column=0, columnspan=3, sticky="w", pady=(12, 0))
        ttk.Label(frame, text="The file is written to the disk folder. On the pocket computer: LOAD M\"NAME\"; with a start address "
                              "the program runs after loading.", wraplength=600, justify="left").grid(row=5, column=0, columnspan=3, sticky="w", pady=(6, 0))
        buttons = ttk.Frame(frame)
        buttons.grid(row=6, column=0, columnspan=3, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="Create file", command=create).pack(side="left")
        ttk.Button(buttons, text="Close", command=window.destroy).pack(side="left", padx=(8, 0))
        load.trace_add("write", refresh_info)
        frame.columnconfigure(1, weight=1)
        self.machine_code_window = window
        return window

    def debug_print_changed(self):
        self.driver.debug_print = self.debug_print.get()

    def title_text(self):
        return f"{APP_TITLE} {VERSION}"

    def load_icon(self):
        """The window icon: a pocket computer with a transfer symbol (icons/sharpmanager-*.png)."""
        images = []
        for size in (256, 64, 48, 32):
            path = ICONS / f"sharpmanager-{size}.png"
            if path.is_file():
                try:
                    images.append(tk.PhotoImage(file=str(path)))
                except tk.TclError:
                    pass
        if images:
            self.icons = images                    # keep the images alive
            self.root.iconphoto(True, *images)

    def pc_arg(self):
        return model_info(self.model.get())[1]

    def print_style(self):
        return model_info(self.model.get())[3]

    def model_changed(self, _event=None):
        self.driver.print_style = self.print_style()
        self.settings["model"] = self.model.get()
        save_settings(self.settings)
        self.root.title(self.title_text())
        self.update_status()
        self.append(f"Pocket computer: {self.model.get()}\n")
        if not self.tape_supported():
            self.append("Note: " + self.no_tape_note() + "\n")

    def tape_supported(self):
        return model_info(self.model.get())[2]

    def is_e_series(self):
        return self.pc_arg() in E_SERIES

    def no_tape_note(self):
        if self.is_e_series():
            return (f"The cassette of the {self.model.get()} is a different format and has no .tap files. Send .bas, Send .bin, Send text (PC-E500 only) "
                    "and Receive CSAVE work with it.")
        return (f"The {self.model.get()} uses a different cassette format that the firmware does not support yet. "
                "Only the disk emulation (CE-140F) and printing (LLIST, LPRINT) work with it.")

    def transfer_possible(self):
        """Checks the connection and the cassette format before a transfer is started."""
        if not self.connected:
            messagebox.showwarning("Not connected",
                                   "There is no connection to the Arduino.\n"
                                   "Choose the port and click Connect first.")
            return False
        if not self.tape_supported():
            messagebox.showinfo("Cassette format", self.no_tape_note())
            return False
        return True

    def show_connection(self):
        """Connect is green while connected, Disconnect is red without a connection."""
        self.connect_button.configure(style="Green.TButton" if self.connected else "TButton",
                                      text="Connected" if self.connected else "Connect")
        self.disconnect_button.configure(style="TButton" if self.connected else "Red.TButton",
                                         text="Disconnect" if self.connected else "Disconnected")
        self.update_status()

    def set_connected(self, connected):
        self.connected = connected
        self.show_connection()

    def make_text_menu(self, widget):
        """The right-mouse-button menu (copy and select all) of the log or of the printer strip."""
        menu = tk.Menu(self.root, tearoff=False)
        self.register_menu(menu)
        menu.add_command(label="Copy", command=lambda: self.copy_selection(widget))
        menu.add_command(label="Select all", command=lambda: self.select_all(widget))

        def show(event):
            widget.focus_set()
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        widget.bind("<Button-3>", show)
        widget.bind("<Control-Button-1>", show)
        return menu

    def selected_text(self, widget=None):
        try:
            return (widget or self.output).get("sel.first", "sel.last")
        except tk.TclError:          # nothing selected
            return ""

    def copy_selection(self, widget=None):
        """Copies the selected text of the log (or of the printer strip) to the clipboard, or all of it if nothing is selected."""
        widget = widget or self.output
        text = self.selected_text(widget) or widget.get("1.0", "end-1c")
        if text:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update()       # hand the text to the clipboard owner right away

    def select_all(self, widget=None):
        widget = widget or self.output
        widget.tag_add("sel", "1.0", "end-1c")

    def clear_log(self):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.configure(state="disabled")

    def save_log(self):
        path = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="sharpmanager-log.txt",
                                            filetypes=[TXT_FILES], **self.save_dialog_options())
        if not path:
            return
        try:
            Path(path).write_text(self.output.get("1.0", "end-1c") + "\n", encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("Save log", str(exc))
            return
        self.append(f"Log saved: {path}\n")

    def append(self, message):
        self.output.configure(state="normal")
        self.output.insert("end", message)
        self.output.see("end")
        self.output.configure(state="disabled")

    def append_printout(self, text):
        """Text that the Sharp prints (LPRINT, LLIST) goes to the printer strip, not to the log."""
        self.printout.configure(state="normal")
        self.printout.insert("end", text)
        self.printout.see("end")
        self.printout.configure(state="disabled")

    def clear_printout(self):
        self.printout.configure(state="normal")
        self.printout.delete("1.0", "end")
        self.printout.configure(state="disabled")

    def save_printout(self):
        path = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="sharpmanager-printout.txt",
                                            filetypes=[TXT_FILES], **self.save_dialog_options())
        if not path:
            return
        try:
            Path(path).write_text(self.printout.get("1.0", "end-1c") + "\n", encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("Save printout", str(exc))
            return
        self.append(f"Printout saved: {path}\n")

    def refresh(self):
        available = ports()
        self.selection["values"] = available
        # Keep manually entered by-id paths when refreshing the device list.
        if available and not self.port.get():
            self.port.set(available[0])

    def start(self, action, *args):
        if self.busy:
            return
        if action == "connect" and not args[0]:
            messagebox.showerror("Serial port", "Choose the serial port of the Arduino, for example /dev/ttyUSB0")
            return
        self.busy = True
        self.update_status()
        self.driver.submit(action, *args)

    def send_tap(self):
        if not self.transfer_possible():
            return
        path = filedialog.askopenfilename(filetypes=[TAP_FILES], **self.disk_dialog_options())
        if path:
            self.confirm_send(lambda: Path(path).read_bytes())

    def send_basic(self):
        if self.is_e_series():
            self.send_basic_e()
            return
        if not self.transfer_possible():
            return
        path = filedialog.askopenfilename(filetypes=[BAS_FILES], **self.disk_dialog_options())
        if path:
            pc = self.pc_arg()
            self.confirm_send(lambda name: encode_basic(path, pc, name), with_name=True)

    def send_basic_e(self):
        """Send .bas to the PC-E500 or PC-E220: converts with bas2img, builds the blocks of the E series cassette and sends them."""
        if not self.connected:
            messagebox.showwarning("Not connected", "There is no connection to the Arduino.\nChoose the port and click Connect first.")
            return
        if not self.driver.tape_e_send:
            messagebox.showinfo("Firmware", "The cassette of the PC-E220/E500 needs the newer firmware of the Arduino: its identification "
                                            "must contain \"tape E-series send\". Flash SharpStreamSafe from the firmware folder.")
            return
        path = filedialog.askopenfilename(filetypes=[BAS_FILES], **self.disk_dialog_options())
        if not path:
            return
        pc = self.pc_arg()
        sync = e_series_sync(self.settings)
        text = ("On the pocket computer enter CLOAD (or CLOAD \"NAME\" if you give a program name), then click OK to send. "
                f"The program is sent in two blocks, each with a sync tone of {sync:g} s in front.")
        name = self.ask_program_name(f"Load the {self.model.get()}", text)
        if name is None:
            return
        try:
            blocks = encode_basic_e(path, pc, name)
        except Exception as exc:
            messagebox.showerror("Conversion", str(exc))
            return
        self.start("send_e", blocks, sync)

    def send_text(self):
        """Send a text file to the PC-E500: a file of the file control system (type 04) that the pocket computer reads with LOAD "CAS:" or OPEN "CAS:"."""
        if self.pc_arg() != "E500":
            messagebox.showinfo("Text file", "Sending a text file by cassette works with the PC-E500 only: the other models have no "
                                             "files on the cassette (no LOAD \"CAS:\" and OPEN \"CAS:\"). For BASIC programs use Send .bas.")
            return
        if not self.connected:
            messagebox.showwarning("Not connected", "There is no connection to the Arduino.\nChoose the port and click Connect first.")
            return
        if not self.driver.tape_e_send:
            messagebox.showinfo("Firmware", "The cassette of the PC-E220/E500 needs the newer firmware of the Arduino: its identification "
                                            "must contain \"tape E-series send\". Flash SharpStreamSafe from the firmware folder.")
            return
        path = filedialog.askopenfilename(filetypes=[TXT_FILES, ("All files", "*")], **self.disk_dialog_options())
        if not path:
            return
        sync = e_series_sync(self.settings)
        proposal = re.sub(r"[^A-Za-z0-9]", "", Path(path).stem).upper()[:8]
        extension = re.sub(r"[^A-Za-z0-9]", "", Path(path).suffix).upper()[:3]
        text = ("Prepare the PC-E500 first, then click OK to send. A BASIC program as text (lines with numbers) with the extension BAS is read with "
                "LOAD \"CAS:NAME\" (BAS is added by itself). For any other extension and for every data file the pocket computer needs the full "
                "name with the extension, for example LOAD \"CAS:NAME.TXT\" or OPEN \"CAS:NAME.DAT\" FOR INPUT AS #1. "
                f"The sync tone in front of each block is {sync:g} s.")
        name = self.ask_program_name(f"Load the {self.model.get()}", text, label="File name (NAME or NAME.EXT, up to 8 + 3 characters)",
                                     initial=proposal + ("." + extension if proposal and extension else ""),
                                     check=check_file_name_e, width=16)
        if name is None:
            return
        try:
            blocks = encode_text_e(path, name)
        except Exception as exc:
            messagebox.showerror("Conversion", str(exc))
            return
        self.start("send_e", blocks, sync)

    def confirm_send_e(self, blocks, command):
        """The confirmation before blocks of the E series are sent (the name is already in them)."""
        if self.busy:
            return
        sync = e_series_sync(self.settings)
        if messagebox.askokcancel(f"Load the {self.model.get()}", f"On the pocket computer enter {command}, then click OK to send. "
                                  f"The sync tone in front of each block is {sync:g} s."):
            self.start("send_e", blocks, sync)

    def confirm_send(self, get_bytes, command="CLOAD", with_name=False):
        """Converts and sends after the user confirms. With `with_name` the confirmation asks for the optional program
        name first and `get_bytes` is called with it; otherwise `get_bytes()` is called before the confirmation."""
        if self.busy:
            return
        title = f"Load the {self.model.get()}"
        if with_name:
            name = self.ask_program_name(title, f"On the pocket computer enter {command} (or {command} \"NAME\" if you give a "
                                                f"program name), then click OK to send.")
            if name is None:
                return
        try:
            tape = get_bytes(name) if with_name else get_bytes()
        except Exception as exc:
            messagebox.showerror("Conversion", str(exc))
            return
        if with_name or messagebox.askokcancel(title, f"On the pocket computer enter {command}, then click OK to send."):
            self.start("send", tape)

    def ask_program_name(self, title, text, label=None, initial="", check=None, width=None):
        """The confirmation before sending BASIC, with the optional program name (up to 7 characters). Returns the
        checked name ("" for none) or None if the user cancels."""
        window = tk.Toplevel(self.root)
        window.title(title)
        window.transient(self.root)
        window.resizable(False, False)
        name = tk.StringVar(value=initial)
        answer = []
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=label or f"Program name (optional, up to {max_name(self.pc_arg())} characters)").grid(row=0, column=0, sticky="w")
        entry = ttk.Entry(frame, textvariable=name, width=width or max(10, max_name(self.pc_arg()) + 2))
        entry.grid(row=0, column=1, padx=(8, 0), sticky="w")
        ttk.Label(frame, text=text, wraplength=460, justify="left").grid(row=1, column=0, columnspan=2, sticky="w", pady=(12, 0))

        def ok(*_):
            try:
                checked = check(name.get()) if check else check_name(name.get(), self.pc_arg())
                if checked != name.get().strip():
                    self.append(f"Name {checked}: this pocket computer has capital letters only.\n")
                answer.append(checked)
            except ValueError as exc:
                messagebox.showerror("Program name", str(exc), parent=window)
                return
            window.destroy()

        def cancel(*_):
            window.destroy()

        buttons = ttk.Frame(frame)
        buttons.grid(row=2, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="OK", command=ok).pack(side="left")
        ttk.Button(buttons, text="Cancel", command=cancel).pack(side="left", padx=(8, 0))
        window.bind("<Return>", ok)
        window.bind("<Escape>", cancel)
        window.protocol("WM_DELETE_WINDOW", cancel)
        self.program_name_dialog = SimpleNamespace(window=window, name=name, ok=ok, cancel=cancel)
        entry.focus_set()
        try:
            window.wait_visibility()
            window.grab_set()
        except tk.TclError:
            pass
        window.wait_window()
        return answer[0] if answer else None

    def receive(self):
        if self.is_e_series():
            self.receive_e()
            return
        if self.busy or not self.transfer_possible():
            return
        if not messagebox.askokcancel(f"Save from the {self.model.get()}",
                                      "Click OK, then enter CSAVE (or CSAVE M start,end for machine code) on the pocket computer.\n"
                                      "The app saves the .tap file and, if possible, the BASIC source (.bas) or the machine code (.bin).\n"
                                      "Use Cancel to stop waiting."):
            return
        self.cancel_button.configure(state="normal")
        self.start("receive")

    def receive_e(self):
        """Receive CSAVE from the PC-E500 or PC-E220: waits for the blocks of CSAVE, CSAVE M or (PC-E500) SAVE "CAS:NAME"."""
        if self.busy:
            return
        if not self.connected:
            messagebox.showwarning("Not connected", "There is no connection to the Arduino.\nChoose the port and click Connect first.")
            return
        if not self.driver.tape_e_receive:
            messagebox.showinfo("Firmware", "Receiving from the PC-E220/E500 needs the newer firmware of the Arduino: its identification "
                                            "must contain \"tape E-series send/receive\". Flash SharpStreamSafe from the firmware folder.")
            return
        extra = " or SAVE \"CAS:NAME\"" if self.pc_arg() == "E500" else ""
        if not messagebox.askokcancel(f"Save from the {self.model.get()}",
                                      f"Click OK, then enter CSAVE \"NAME\" (or CSAVE M \"NAME\";start,end for machine code{extra}) on the pocket computer.\n"
                                      "The app saves a BASIC program as .bas, a memory area as .bin and a file as text.\n"
                                      "Use Cancel to stop waiting."):
            return
        self.cancel_button.configure(state="normal")
        self.start("receive_e", 120)

    def save_received_e(self, blocks):
        """Saves what arrived from the PC-E500/E220: a BASIC program as .bas, a memory area as .bin, a file of the file control system as text.
        If the blocks cannot be turned into a file the signal can be kept as a WAV file that the pocket computer can load again."""
        try:
            tape_file = etape.parse_blocks(blocks)
        except etape.EtapeError as exc:
            self.append(f"The received blocks are not a complete file: {exc}\n")
            self.offer_wav(blocks)
            return
        self.append(etape.describe(tape_file) + "\n")
        name = tape_file.name.strip() or "PROGRAM"
        try:
            if tape_file.kind == etape.TYPE_BASIC:
                source = decode_basic_e(blocks, tape_file.device)
                if re.search(r"\[[0-9A-F]{2}\]", source):
                    self.append("Note: the PocketTools could not convert some codes of the program (shown as [00], [01], ...). "
                                "Saving it as text with SAVE \"CAS:NAME\" on the PC-E500 avoids that.\n")
                path = filedialog.asksaveasfilename(defaultextension=".bas", initialfile=file_name_for(name, ".bas"), filetypes=[BAS_FILES],
                                                    **self.disk_dialog_options())
                if not path:
                    self.append("Save cancelled; no file was written.\n")
                    return
                Path(path).write_text(source, encoding="utf-8")
                self.append(f"BASIC saved: {path}\n")
            elif tape_file.kind == etape.TYPE_MEMORY:
                path = filedialog.asksaveasfilename(defaultextension=".bin", initialfile=file_name_for(name, ".bin"), filetypes=[BIN_FILES],
                                                    **self.disk_dialog_options())
                if not path:
                    self.append("Save cancelled; no file was written.\n")
                    return
                Path(path).write_bytes(tape_file.data)
                entry = "" if tape_file.entry is None else f", entry &{tape_file.entry:05X}"
                self.append(f"Memory area saved: {path} ({len(tape_file.data)} bytes without a header; start &{tape_file.start:05X}{entry})\n")
            else:
                text = name.upper().endswith((".BAS", ".TXT"))
                path = filedialog.asksaveasfilename(initialfile=file_name_for(name), filetypes=[BAS_FILES, TXT_FILES, ("All files", "*")],
                                                    **self.disk_dialog_options())
                if not path:
                    self.append("Save cancelled; no file was written.\n")
                    return
                content = tape_file.data.replace(b"\r\n", b"\n") if text else tape_file.data
                Path(path).write_bytes(content)
                self.append(f"File saved: {path} ({len(content)} bytes)\n")
        except Exception as exc:
            self.append(f"The file could not be created: {exc}\n")
            self.offer_wav(blocks)

    def offer_wav(self, blocks):
        """Keeps a received signal that could not be converted as a WAV file."""
        if not messagebox.askyesno("Save the signal", "The data could not be turned into a file. Save the received signal as a WAV file instead?"):
            return
        path = filedialog.asksaveasfilename(defaultextension=".wav", initialfile="received.wav", filetypes=[("WAV file", "*.wav")],
                                            **self.disk_dialog_options())
        if path:
            etape.write_wav(path, blocks)
            self.append(f"Signal saved: {path}\n")

    def cancel_receive(self):
        self.driver.cancel()
        self.cancel_button.configure(state="disabled")

    def save_received(self, tape):
        path = filedialog.asksaveasfilename(defaultextension=".tap", initialfile=suggested_tap_name(tape),
                                            filetypes=[TAP_FILES], **self.disk_dialog_options())
        if not path:
            self.append("Save cancelled; no file was written.\n")
            return
        try:
            Path(path).write_bytes(tape)
        except OSError as exc:
            messagebox.showerror("Save cassette", str(exc))
            return
        self.append(f"Cassette saved: {path}\n")
        if tape[:1] and tape[0] in MACHINE_CODE_TYPES:
            self.save_received_machine_code(tape, path)
            return
        if tape_name(tape):
            self.append(f"Program name: {tape_name(tape)}\n")
        try:
            source = decode_basic(tape, self.pc_arg())
            basic_path = str(Path(path).with_suffix(".bas"))
            # Never silently replace an existing BASIC file.
            if Path(basic_path).exists():
                if not messagebox.askyesno("Existing file", f"Replace {basic_path}?"):
                    return
            Path(basic_path).write_text(source, encoding="utf-8")
            self.append(f"BASIC saved: {basic_path}\n")
        except Exception as exc:
            self.append(f"The BASIC source could not be created: {exc}. The .tap file was kept.\n")

    def save_received_machine_code(self, tape, tap_path):
        """Writes a received machine code cassette next to the .tap as .bin, in the format of the CE-140F (16-byte header
        with load address and length, then the data), so that LOAD M and Send .bin can use it again. CSAVE M has no start
        address, so the header says there is none."""
        try:
            data, name, start, end = decode_machine_code(tape, self.pc_arg())
            if start is None:
                raise ValueError("the load address is missing in the output of wav2bin")
            content = make_machine_code_file(data, start)
        except Exception as exc:
            self.append(f"The machine code file could not be created: {exc}. The .tap file was kept.\n")
            return
        self.append(describe_received_machine_code(name, start, end, len(data)) + "\n")
        bin_path = str(Path(tap_path).with_suffix(".bin"))
        # Never silently replace an existing file.
        if Path(bin_path).exists() and not messagebox.askyesno("Existing file", f"Replace {bin_path}?"):
            self.append("The machine code file was not written; the .tap file was kept.\n")
            return
        try:
            Path(bin_path).write_bytes(content)
        except OSError as exc:
            messagebox.showerror("Save machine code", str(exc))
            return
        self.append(f"Machine code saved: {bin_path} (with the 16-byte header of the CE-140F: {describe(parse_header(content))})\n")

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "log":
                    self.append(value + "\n")
                elif kind == "print":
                    self.append_printout(value)
                elif kind == "connection":
                    self.set_connected(value)
                    if value:
                        self.reconnect_reported = False
                        self.settings["port"] = self.port.get().strip()
                        save_settings(self.settings)
                    else:
                        self.schedule_reconnect()
                elif kind == "received":
                    self.save_received(value)
                elif kind == "received_e":
                    self.save_received_e(value)
                elif kind == "error":
                    self.append("ERROR: " + value + "\n")
                    if not self.silent:
                        messagebox.showerror("SharpManager", value)
                elif kind == "done":
                    self.busy = False
                    self.update_status()
                    self.silent = False
                    self.cancel_button.configure(state="disabled")
        except queue.Empty:
            pass
        self.root.after(80, self.poll)

    def close(self):
        self.driver.submit("quit")
        self.root.destroy()


if __name__ == "__main__":
    if "--version" in sys.argv[1:]:
        print(f"{APP_TITLE} {VERSION} (package {PACKAGE_STATE})")
        sys.exit(0)
    if not sys.platform.startswith("linux"):
        sys.exit("Use the macOS or Windows version on this operating system.")
    try:
        Application().root.mainloop()
    except tk.TclError as exc:
        sys.exit(f"Cannot start the graphical interface: {exc}\n"
                 "Run SharpManager in an Ubuntu desktop session with python3-tk installed.")

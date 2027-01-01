"""Linux conversion and serial integration tests; no Sharp hardware required.

Added 6 October 2026. See ../LICENSE-SharpManager.txt.
The serial tests use real pySerial and a Linux pseudo-terminal. They check
host framing, acknowledgements and escaping, not physical cassette timing.
"""

import gc
import json
import os
from pathlib import Path
import pty
import queue
import re
import select
import shutil
import subprocess
import sys
import io
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

LINUX = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LINUX))

os.environ["SHARPMANAGER_CONFIG"] = os.path.join(tempfile.mkdtemp(prefix="sharpmanager-test-"), "settings.json")
from tkinter import filedialog, ttk

from app import (Application, BAS_FILES, BIN_FILES, MODELS, PACKAGE_STATE, TAP_FILES, TXT_FILES, VERSION, decode_basic, decode_machine_code,
                 suggested_tap_name,
                 describe_received_machine_code, encode_basic, encode_machine_code, filetype, ports)
from ce140f import CE140F, read_item, to_frame
from protocol import ACK, CAN, DLE, ETX, NAK, SOH, STX, SYN, Driver, check_name, tape_name


# A machine code TAP as bin2wav makes it (--pc=1403 --type=bin --addr=0x2000, the 40 bytes 0x10 to 0x37):
# type 0x76, a 19 byte header, the data, then FF FF and the sum.
MACHINE_CODE_TAP = (bytes.fromhex("76 00 00 00 00 00 00 00 5f 14 00 00 00 00 02 00 00 72 0b")
                    + bytes(range(0x10, 0x38)) + bytes.fromhex("ff ff 73"))
E_FIRMWARE = b"PC-E500 continuous stream V5 - guard 64 - print raw - tape header 10/19 - tape E-series send/receive"
NEW_FIRMWARE = b"PC-1403 continuous stream V5 - guard 64 - print raw - tape header 10/19"
# What the app received from a real PC-1403H for CSAVE M &F200,&F20F (14 December 2026): the 16 bytes 01 11 ... F1 at &F200.
RECEIVED_CSAVE_M_TAP = bytes.fromhex("76 00 00 00 00 00 00 00 5f 14 00 00 00 00 2f 00 00 f0 20"
                                     "01 11 21 31 41 51 61 71 81 91 a1 b1 c1 d1 e1 f1 ff ff a6")
# What SAVE M wrote through the CE-140F emulation on the real PC-1403H for &F200 to &F20F (the same 16 bytes): header and data.
SAVED_M_FILE = (bytes.fromhex("ff 20 00 00 10 10 00 00 00 f2 00 00 00 00 00 0f")
                + bytes.fromhex("01 11 21 31 41 51 61 71 81 91 a1 b1 c1 d1 e1 f1"))


# TAPs with the program name AB, made with the PocketTools (bas2img and bin2wav --pc=1403 --name=AB --tap): the name is stored in
# bytes 1 to 7 reversed and nibble-swapped (`24 14`), byte 9 is the sum of the nibbles of bytes 1 to 8.
NAMED_BASIC_TAP = bytes.fromhex("70 00 00 00 00 00 24 14 5f 1f 00 0a 06 de 22 48 49 22 0d 00 14 02 d8 0d ff ff a0")      # 10 PRINT "HI" / 20 END
NAMED_MC_TAP = bytes.fromhex("76 00 00 00 00 00 24 14 5f 1f 00 00 00 00 2f 00 00 f0 20 01 11 21 31 41 51 61 71 81 91 a1 b1 c1 d1 e1 f1 ff ff a6")
# What a real PC-1403H wrote for CSAVE "AB" (16 December 2026), 10 REM TEST4SHAMAN / 20 PRINT "XIAN WAS HERE": the name is `24 14` on the tape.
REAL_NAMED_BASIC_TAP = bytes.fromhex("70 00 00 00 00 00 24 14 5f 1f 00 0a 0e d7 20 54 45 53 54 34 53 48 41 4d 41 4e 0d 00 14 11 de 22"
                                     "58 49 41 4e 20 57 41 53 20 48 45 52 45 22 0d ff ff 6f")


def wire_header(tape):
    # What the driver sends to the Arduino: the TAP as it is. A TAP of the PocketTools already is the data stream.
    return tape


def swapped_header(tape):
    # What the app did until 16 December 2026 and what garbles the name: the nibbles of the name bytes 1 to 7 swapped.
    return tape[:1] + bytes((value % 16) * 16 + value // 16 for value in tape[1:8]) + tape[8:]


class FirmwarePeer:
    """Finite Arduino protocol peer at the other end of a real serial port."""

    def __init__(self, script):
        self.master, self.slave = pty.openpty()
        self.port = os.ttyname(self.slave)
        self.errors = []
        self.thread = threading.Thread(target=self.run, args=(script,), daemon=True)
        self.thread.start()

    def run(self, script):
        try:
            script(self)
        except Exception as exc:
            self.errors.append(exc)

    def read(self, length, timeout=10):
        result = bytearray()
        deadline = time.monotonic() + timeout
        while len(result) < length:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.master], [], [], remaining)[0]:
                raise AssertionError(f"Peer expected {length} bytes, got {bytes(result)!r}")
            result.extend(os.read(self.master, length - len(result)))
        return bytes(result)

    def expect(self, value):
        actual = self.read(len(value))
        if actual != value:
            raise AssertionError(f"Peer expected {value!r}, got {actual!r}")

    def write(self, value):
        os.write(self.master, bytes(value))

    def sync(self):
        self.expect(bytes([SYN]))
        self.write([SYN])

    def connect(self, label=b"PC-1403 flux continu V5"):
        self.sync()
        self.expect(bytes([SOH, 1]))
        self.write(bytes([SOH, 1, 3, 64, STX]) + label + bytes([ETX]))

    def close(self):
        self.thread.join(1)
        os.close(self.master)
        os.close(self.slave)


class LinuxTests(unittest.TestCase):
    def setUp(self):
        # every test starts without remembered settings and never touches the real ones
        folder = tempfile.mkdtemp(prefix="sharpmanager-test-")
        os.environ["SHARPMANAGER_CONFIG"] = os.path.join(folder, "settings.json")
        self.addCleanup(shutil.rmtree, folder, True)

    def test_usb_ports_and_ftdi_preference(self):
        devices = [
            SimpleNamespace(device="/dev/ttyACM0", vid=0x2341),
            SimpleNamespace(device="/dev/ttyUSB1", vid=0x0403),
            SimpleNamespace(device="/dev/ttyUSB0", vid=0x067B),
            SimpleNamespace(device="/dev/ttyS0", vid=None),
        ]
        with patch("serial.tools.list_ports.comports", return_value=devices) as scan:
            self.assertEqual(ports(), ["/dev/ttyUSB1", "/dev/ttyACM0", "/dev/ttyUSB0"])
            scan.assert_called_once_with(include_links=True)

    def test_basic_converter_round_trip(self):
        source_path = LINUX.parent / "examples/basic/BONJOUR.bas"
        tape = encode_basic(source_path)
        decoded = decode_basic(tape)
        expected = [line.strip() for line in source_path.read_text().splitlines() if line.strip()]
        self.assertEqual([line.strip() for line in decoded.splitlines() if line.strip()], expected)

    def test_basic_converter_round_trip_for_every_model(self):
        source_path = LINUX.parent / "examples/basic/BONJOUR.bas"
        expected = [line.strip() for line in source_path.read_text().splitlines() if line.strip()]
        for label, pc, tape_supported, _style in MODELS:
            if not tape_supported:
                continue    # PC-E220/E500: different cassette format, printing only
            with self.subTest(model=label):
                tape = encode_basic(source_path, pc)
                self.assertIn(tape[0], (0x20, 0x70, 0x72))
                self.assertEqual(tape[0] == 0x20, pc in ("1245", "1251"))
                decoded = decode_basic(tape, pc)
                self.assertEqual([line.strip() for line in decoded.splitlines() if line.strip()], expected)

    def test_basic_for_the_e_series_becomes_a_cassette_file_with_a_checked_name(self):
        import etape
        from app import encode_basic_e
        source_path = LINUX.parent / "examples/basic/BONJOUR.bas"
        for pc, device in (("E500", "E500"), ("E220", "E220")):
            with self.subTest(model=pc):
                blocks = encode_basic_e(source_path, pc, "bonjour")
                self.assertEqual(len(blocks), 2)
                tape_file = etape.parse_blocks(blocks)                # checksums and the size rule are checked there
                self.assertEqual((tape_file.kind, tape_file.name, tape_file.device), (etape.TYPE_BASIC, "BONJOUR", device))
                self.assertEqual(etape.parse_blocks(encode_basic_e(source_path, pc)).name, "")
        self.assertEqual(etape.parse_blocks(encode_basic_e(source_path, "E500", "A" * 8)).name, "A" * 8)
        with self.assertRaises(ValueError):
            encode_basic_e(source_path, "E500", "A" * 9)                # the manual says 8 characters for both models
        with self.assertRaises(ValueError):
            encode_basic_e(source_path, "E220", "A" * 9)                # the PC-E220 has 8 characters for a name

    def test_a_text_file_becomes_a_file_of_the_e500_with_crlf_and_the_character_set_of_the_pocket_computer(self):
        import etape, tempfile
        from app import encode_text_e
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "t.txt"
            source.write_bytes("H\u00e4llo\n\u00dcber\r\nEnde".encode("utf-8"))      # LF, CRLF and no end of line at the end
            blocks = encode_text_e(source, "hello.txt")
            tape_file = etape.parse_blocks(blocks)
            self.assertEqual((tape_file.kind, tape_file.name), (etape.TYPE_FILE, "HELLO.TXT"))
            self.assertEqual(tape_file.data, b"H\x84llo\r\n\x9aber\r\nEnde")             # CP437 as in the BASIC source
            source.write_bytes(b"\x84\x01 raw\r")                                         # not UTF-8: taken as it is, a lone CR becomes CR LF
            self.assertEqual(etape.parse_blocks(encode_text_e(source, "")).data, b"\x84\x01 raw\r\n")
            self.assertEqual(etape.parse_blocks(encode_text_e(source, "")).name, "")
            source.write_text("long \u20ac", encoding="utf-8")
            with self.assertRaises(ValueError):
                encode_text_e(source, "A")                                             # the euro sign does not exist on the pocket computer
            source.write_bytes(b"abc\x1a")
            with self.assertRaises(ValueError):
                encode_text_e(source, "A")                                             # 1A would end the file early
            source.write_bytes(b"x" * 600)
            self.assertEqual(len(encode_text_e(source, "BIG")), 1 + 3)                  # header and three blocks of 256 bytes (600 + end mark)
            for bad in ("TOOLONGNAME", "A.TOOL", "A.B.C"):
                with self.assertRaises(ValueError):
                    encode_text_e(source, bad)

    def test_send_text_is_for_the_e500_and_sends_a_file_with_a_proposed_name(self):
        import etape, tempfile
        app = self.make_app()
        app.set_connected(True)
        app.driver.tape_e_send = True
        app.model.set("PC-E220")
        app.model_changed()
        with patch("app.messagebox.showinfo") as info, patch("app.filedialog.askopenfilename") as chooser:
            app.send_text()                                            # the PC-E220 has no files on the cassette
        self.assertEqual(info.call_count, 1)
        chooser.assert_not_called()
        app.model.set("PC-E500")
        app.model_changed()
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "my notes.txt"
            source.write_text("one\ntwo\n")
            seen = {}

            def ask(title, text, label=None, initial="", check=None, width=None):
                seen.update(initial=initial, text=text, check=check)
                return "notes.txt"

            app.settings["e_series_sync"] = 3
            with patch("app.filedialog.askopenfilename", return_value=str(source)), \
                    patch.object(app, "ask_program_name", side_effect=ask), patch.object(app.driver, "submit") as submit:
                app.send_text()
        action, blocks, sync = submit.call_args[0]
        self.assertEqual((action, sync, seen["initial"]), ("send_e", 3.0, "MYNOTES.TXT"))
        self.assertIn("LOAD", seen["text"])
        self.assertIn("full name with the extension", seen["text"])
        tape_file = etape.parse_blocks(blocks)
        self.assertEqual((tape_file.name, tape_file.data), ("NOTES.TXT", b"one\r\ntwo\r\n"))
        with self.assertRaises(ValueError):
            seen["check"]("waytoolongname")

    def test_machine_code_for_the_e_series_becomes_csave_m_blocks(self):
        import etape
        from app import encode_machine_code_e
        data = bytes(range(1, 25))
        blocks = encode_machine_code_e(data, 0xB80E8, None, "E500", "var")
        tape_file = etape.parse_blocks(blocks)
        self.assertEqual((tape_file.kind, tape_file.name, tape_file.data, tape_file.start, tape_file.entry),
                         (etape.TYPE_MEMORY, "VAR", data, 0xB80E8, None))
        blocks = encode_machine_code_e(data, 0x7800, 0x7810, "E220", "")
        self.assertEqual(etape.parse_blocks(blocks).entry, 0x7810)
        for arguments in ((b"", 0x7800, None, "E220"), (data, None, None, "E220"), (data, 0x10000, None, "E220"),
                          (data, 0xFFF0, None, "E220"), (data, 0x7800, 0x10000, "E220"), (data, 0x100000, None, "E500"),
                          (data, 0x7800, None, "E220", "ABCDEFGHI")):
            with self.subTest(arguments=arguments):
                with self.assertRaises(ValueError):
                    encode_machine_code_e(*arguments)

    def test_the_machine_code_window_sends_csave_m_blocks_to_the_e_series(self):
        import etape
        app = self.make_app()
        with tempfile.TemporaryDirectory() as folder:
            raw = Path(folder) / "var.bin"
            raw.write_bytes(bytes(range(1, 25)))
            app.model.set("PC-E500")
            app.model_changed()
            with patch("app.messagebox.showwarning") as warning:
                self.assertIsNone(app.send_machine_code())                         # not connected
            warning.assert_called_once()
            app.set_connected(True)
            with patch("app.messagebox.showinfo") as info:
                self.assertIsNone(app.send_machine_code())                         # firmware without the command
            self.assertEqual(info.call_count, 1)
            app.driver.tape_e_send = True
            app.settings["e_series_sync"] = 3
            window = app.send_machine_code()
            fields = window.fields
            fields["source"].set(str(raw))
            fields["load"].set("B80E8")                                           # five digits: the PC-E500 has more than 64 KB
            fields["entry"].set("")
            fields["name"].set("var")
            with patch("app.messagebox.askokcancel", return_value=True) as ask, patch.object(app.driver, "submit") as submit:
                fields["send"]()
            self.assertIn('CLOAD M "VAR"', ask.call_args[0][1])
            action, blocks, sync = submit.call_args[0]
            tape_file = etape.parse_blocks(blocks)
            self.assertEqual((action, sync, tape_file.name, tape_file.start, tape_file.data), ("send_e", 3.0, "VAR", 0xB80E8, bytes(range(1, 25))))
            app.busy = False
            app.model.set("PC-E220")
            app.model_changed()
            window = app.send_machine_code()
            window.fields["source"].set(str(raw))
            window.fields["load"].set("B80E8")
            with patch("app.messagebox.showerror") as error:
                window.fields["send"]()                                            # the PC-E220 has 4 digits only
            error.assert_called_once()
            window.fields["load"].set("7800")
            window.fields["entry"].set("7810")
            with patch("app.messagebox.askokcancel", return_value=True), patch.object(app.driver, "submit") as submit:
                window.fields["send"]()
            tape_file = etape.parse_blocks(submit.call_args[0][1])
            self.assertEqual((tape_file.name, tape_file.start, tape_file.entry), ("", 0x7800, 0x7810))

    def test_the_e500_image_has_compiled_numbers_and_mark_distances(self):
        import etape, tempfile
        from app import encode_basic_e
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "t.bas"
            source.write_text('10 REM TEST\n20 LPRINT "XIAN WAS HERE"\n')
            image = etape.parse_blocks(encode_basic_e(source, "E500", "")).data
            self.assertIn(bytes([0x1E, 0x06]), image)                  # the distance mark of the REM line, as the real PC-E500 stores it
            source.write_text("10 A=1\n20 GOTO 10\n")
            image = etape.parse_blocks(encode_basic_e(source, "E500", "")).data
            self.assertIn(bytes([0x1D]), image)                        # the number 1 is compiled (1D and seven BCD bytes)

    def test_the_sync_tone_for_the_e_series_comes_from_the_settings(self):
        from app import e_series_sync
        self.assertEqual(e_series_sync({}), 5.0)
        self.assertEqual(e_series_sync({"e_series_sync": 3}), 3.0)
        self.assertEqual(e_series_sync({"e_series_sync": "8"}), 8.0)
        self.assertEqual(e_series_sync({"e_series_sync": 100}), 20.0)
        self.assertEqual(e_series_sync({"e_series_sync": 0.1}), 0.5)
        self.assertEqual(e_series_sync({"e_series_sync": "fast"}), 5.0)
        self.assertEqual(e_series_sync({"e_series_sync": float("nan")}), 5.0)

    def test_send_bas_to_the_e_series_in_the_gui(self):
        import etape
        app = self.make_app()
        app.model.set("PC-E500")
        app.model_changed()
        with patch("app.messagebox.showwarning") as warning, patch("app.filedialog.askopenfilename") as chooser:
            app.send_basic()                                          # not connected
        self.assertEqual(warning.call_count, 1)
        chooser.assert_not_called()
        app.set_connected(True)
        with patch("app.messagebox.showinfo") as info, patch("app.filedialog.askopenfilename") as chooser:
            app.send_basic()                                          # firmware without the command
        self.assertEqual(info.call_count, 1)
        self.assertIn("tape E-series send", info.call_args[0][1])
        chooser.assert_not_called()
        app.driver.tape_e_send = True
        app.settings["e_series_sync"] = 3
        shown = []
        with patch("app.filedialog.askopenfilename", return_value=str(LINUX.parent / "examples/basic/BONJOUR.bas")), \
                patch.object(app, "ask_program_name", side_effect=lambda title, text: shown.append(text) or "bonjour"), \
                patch.object(app.driver, "submit") as submit:
            app.send_basic()
        action, blocks, sync = submit.call_args[0]
        self.assertEqual((action, sync), ("send_e", 3.0))
        self.assertEqual(etape.parse_blocks(blocks).name, "BONJOUR")
        self.assertNotIn("TEXT", shown[0])                            # Pocket Tools 2.1 compile the PC-E500 program completely: no detour via TEXT and BASIC
        self.assertIn("3 s", shown[0])
        app.busy = False
        app.model.set("PC-E220")
        app.model_changed()
        shown.clear()
        with patch("app.filedialog.askopenfilename", return_value=str(LINUX.parent / "examples/basic/BONJOUR.bas")), \
                patch.object(app, "ask_program_name", side_effect=lambda title, text: shown.append(text) or ""), \
                patch.object(app.driver, "submit") as submit:
            app.send_basic()
        self.assertEqual(etape.parse_blocks(submit.call_args[0][1]).device, "E220")
        self.assertNotIn("TEXT", shown[0])

    def test_a_program_received_from_the_e_series_becomes_basic_source(self):
        import etape
        from app import decode_basic_e
        recordings = LINUX.parent / "docs/measurements/e-series-tape-48khz"
        if not recordings.is_dir():
            self.skipTest("the recordings are not in this copy of the package")
        for wav, pc in (("E500_name_TEST.wav", "E500"), ("E220_name_TEST.wav", "E220")):
            with self.subTest(recording=wav):
                blocks = etape.read_wav_blocks(recordings / wav)
                source = decode_basic_e(blocks, pc)
                self.assertEqual([line.strip() for line in source.splitlines() if line.strip()],
                                 ["10 REM TEST", '20 LPRINT "XIAN WAS HERE"'])

    def test_saving_what_arrived_from_the_e_series(self):
        import etape
        app = self.make_app()
        folder = Path(tempfile.mkdtemp(prefix="sharpmanager-e-"))
        self.addCleanup(shutil.rmtree, folder, True)
        lines = bytes.fromhex("00 0a 09 fe 59 1e 06 54 45 53 54 0d")
        cases = [
            (etape.TapeFile(etape.TYPE_BASIC, "TEST", lines), "test.bas", lambda text: "10 REM TEST" in text),
            (etape.TapeFile(etape.TYPE_MEMORY, "VAR", bytes(range(24)), start=0xB80E8), "var.bin", None),
            (etape.TapeFile(etape.TYPE_FILE, "NAME.BAS", b'10 PRINT "A"\r\n20 END\r\n'), "name.bas", lambda text: text == '10 PRINT "A"\n20 END\n'),
        ]
        for tape_file, proposal, check in cases:
            with self.subTest(kind=tape_file.kind):
                target = str(folder / proposal)
                with patch("app.filedialog.asksaveasfilename", return_value=target) as chooser:
                    app.save_received_e(etape.build(tape_file))
                self.assertEqual(chooser.call_args.kwargs["initialfile"], proposal)
                if check:
                    self.assertTrue(check(Path(target).read_text(encoding="utf-8").replace("\r\n", "\n")))
                else:
                    self.assertEqual(Path(target).read_bytes(), bytes(range(24)))
        broken = etape.build(cases[0][0])
        broken[1] = broken[1][:-1] + bytes([broken[1][-1] ^ 1])               # a wrong checksum
        with patch("app.filedialog.asksaveasfilename") as chooser, patch("app.messagebox.askyesno", return_value=False) as ask:
            app.save_received_e(broken)
        chooser.assert_not_called()
        self.assertEqual(ask.call_count, 1)                                    # offers to keep the signal as a WAV file
        with patch("app.filedialog.asksaveasfilename", return_value=str(folder / "kept.wav")), patch("app.messagebox.askyesno", return_value=True):
            app.save_received_e(broken)
        self.assertEqual(etape.read_wav_blocks(folder / "kept.wav"), broken)

    def test_receive_csave_from_the_e_series_in_the_gui(self):
        app = self.make_app()
        app.model.set("PC-E220")
        app.model_changed()
        with patch("app.messagebox.showwarning") as warning:
            app.receive()                                                   # not connected
        self.assertEqual(warning.call_count, 1)
        app.set_connected(True)
        with patch("app.messagebox.showinfo") as info:
            app.receive()                                                   # firmware without the command
        self.assertEqual(info.call_count, 1)
        app.driver.tape_e_receive = True
        with patch("app.messagebox.askokcancel", return_value=False) as ask, patch.object(app.driver, "submit") as submit:
            app.receive()
        self.assertEqual(ask.call_count, 1)
        submit.assert_not_called()
        with patch("app.messagebox.askokcancel", return_value=True), patch.object(app.driver, "submit") as submit:
            app.receive()
        submit.assert_called_once_with("receive_e", 120)

    def test_converted_tape_has_no_program_name(self):
        tape = encode_basic(LINUX.parent / "examples/basic/BONJOUR.bas", "1403")
        self.assertEqual(tape[1:8], bytes(7))

    def test_model_selection_in_gui(self):
        try:
            app = Application()
        except Exception as exc:  # no display available
            self.skipTest(f"no graphical display: {exc}")
        self.addCleanup(gc.collect)
        self.addCleanup(self.close_app, app)
        self.assertEqual(app.model.get(), "PC-1403/H")
        self.assertEqual(app.pc_arg(), "1403")
        self.assertEqual(app.root.title(), f"SharpManager Reloaded {VERSION}")      # the version, but no pocket computer in the title
        app.model.set("PC-1260/61/62")
        app.model_changed()
        self.assertEqual(app.pc_arg(), "1260")
        self.assertEqual(app.print_style(), "shifted")
        app.model.set("PC-1245/51")
        app.model_changed()
        self.assertTrue(app.tape_supported())
        self.assertEqual(app.pc_arg(), "1251")
        app.model.set("PC-E500")
        app.model_changed()
        self.assertFalse(app.tape_supported())
        self.assertEqual(app.pc_arg(), "E500")
        app.driver.submit("quit")

    def make_app(self):
        try:
            app = Application()
        except Exception as exc:  # no display available
            self.skipTest(f"no graphical display: {exc}")
        self.addCleanup(gc.collect)          # runs last: finalise Tk variables in the main thread
        self.addCleanup(self.close_app, app)
        self.addCleanup(app.driver.submit, "quit")
        return app

    @staticmethod
    def close_app(app):
        # destroy() does not cancel the pending `after` jobs (poll, auto_connect_start); they would fire later, in the event loop
        # of another test, and print "invalid command name".
        try:
            tcl = app.root.tk
            for job in tcl.splitlist(tcl.call("after", "info")):
                tcl.call("after", "cancel", job)
        except Exception:                    # already destroyed by the test itself
            pass
        try:
            app.root.destroy()
        except Exception:                    # already destroyed by the test itself
            pass

    def test_connection_state_colours_the_connect_and_disconnect_buttons(self):
        app = self.make_app()
        self.assertFalse(app.connected)
        self.assertEqual(str(app.connect_button.cget("style")), "TButton")
        self.assertEqual(str(app.disconnect_button.cget("style")), "Red.TButton")       # no connection: red
        self.assertEqual(app.connect_button.cget("text"), "Connect")
        self.assertEqual(app.disconnect_button.cget("text"), "Disconnected")
        app.events.put(("connection", True))
        app.poll()
        self.assertTrue(app.connected)
        self.assertEqual(str(app.connect_button.cget("style")), "Green.TButton")        # connected: green
        self.assertEqual(str(app.disconnect_button.cget("style")), "TButton")
        self.assertEqual(app.connect_button.cget("text"), "Connected")
        self.assertEqual(app.disconnect_button.cget("text"), "Disconnect")
        app.events.put(("connection", False))
        app.user_disconnect = True                                                       # no reconnect timer
        app.poll()
        self.assertEqual(str(app.disconnect_button.cget("style")), "Red.TButton")

    def test_dark_theme_is_the_default_and_can_be_switched_in_the_menu(self):
        import theme
        from tkinter import ttk
        app = self.make_app()
        style = ttk.Style(app.root)
        self.assertEqual(app.palette, theme.PALETTES["dark"])
        self.assertTrue(app.dark_theme.get())
        self.assertEqual(style.lookup("Green.TButton", "background"), theme.PALETTES["dark"]["green"])
        self.assertEqual(style.lookup("Red.TButton", "background"), theme.PALETTES["dark"]["red"])
        self.assertEqual(str(app.output.cget("background")), theme.PALETTES["dark"]["field"])
        self.assertEqual(str(app.printout.cget("background")), theme.PALETTES["dark"]["paper"])
        app.dark_theme.set(False)
        app.theme_changed()                                                    # the menu entry "Dark theme"
        self.assertEqual(app.palette, theme.PALETTES["light"])
        self.assertEqual(style.lookup("TButton", "background"), theme.PALETTES["light"]["button"])
        self.assertEqual(str(app.output.cget("background")), theme.PALETTES["light"]["field"])
        self.assertEqual(str(app.printout.cget("background")), theme.PALETTES["light"]["paper"])
        self.assertEqual(str(app.main_menu.cget("background")), theme.PALETTES["light"]["panel"])
        self.assertEqual(json.loads(Path(os.environ["SHARPMANAGER_CONFIG"]).read_text())["theme"], "light")

    def test_the_theme_is_remembered_and_an_unknown_value_means_dark(self):
        import theme
        Path(os.environ["SHARPMANAGER_CONFIG"]).write_text(json.dumps({"theme": "light"}))
        app = self.make_app()
        self.assertEqual(app.palette, theme.PALETTES["light"])
        self.assertFalse(app.dark_theme.get())
        self.assertEqual(theme.theme_name("blue"), "dark")
        self.assertEqual(theme.theme_name(None), "dark")

    def test_connection_colours_follow_the_theme_and_the_status_bar_shows_the_state(self):
        app = self.make_app()
        self.assertIn("Not connected", app.status_text.get())
        self.assertEqual(str(app.status_dot.cget("foreground")), app.palette["red"])
        app.events.put(("connection", True))
        app.poll()
        self.assertTrue(app.status_text.get().startswith("Connected"))
        self.assertIn(app.model.get(), app.status_text.get())
        self.assertEqual(str(app.status_dot.cget("foreground")), app.palette["green"])
        app.busy = True
        app.update_status()
        self.assertEqual(app.busy_text.get(), "Busy")
        app.busy = False
        app.update_status()
        self.assertEqual(app.busy_text.get(), "Idle")
        folder = tempfile.mkdtemp(prefix="sharpmanager-disk-")
        self.addCleanup(shutil.rmtree, folder, True)
        app.set_disk_folder(folder)
        self.assertIn(folder, app.status_text.get())

    def test_the_menu_has_the_options_the_theme_about_and_quit(self):
        app = self.make_app()
        menu = app.main_menu
        labels = [menu.entrycget(index, "label") for index in range(menu.index("end") + 1) if menu.type(index) != "separator"]
        self.assertEqual(labels, ["Connect automatically", "Reconnect automatically", "Debug log", "Dark theme",
                                  "About SharpManager Reloaded\u2026", "Quit"])
        self.assertEqual(menu.entrycget("end", "accelerator"), "Ctrl+Q")
        self.assertTrue(app.root.bind("<Control-q>"))

    def test_the_about_window_shows_version_package_and_firmware(self):
        app = self.make_app()
        window = app.show_about()
        self.addCleanup(window.destroy)

        def texts(widget):
            found = []
            for child in widget.winfo_children():
                try:
                    found.append(str(child.cget("text")))
                except Exception:
                    pass
                found += texts(child)
            return found

        shown = "\n".join(texts(window))
        self.assertIn(f"Version {VERSION}", shown)
        self.assertIn(PACKAGE_STATE, shown)
        self.assertIn("not connected", shown)
        self.assertIn("Wayne Venables", shown)
        self.assertIn("Philippe Cavenel", shown)
        self.assertIn("Apache License 2.0", shown)
        self.assertIn("https://github.com/hzprky/SharpManager-Reloaded", shown)
        self.assertEqual({label.link_url for label in app.about_links} >= {"https://github.com/codaris/SharpManager", "https://github.com/PhilippeCavenel/SharpManager-Updated"}, True)
        app.connected = True
        app.driver.firmware_label = "continuous stream V5 - guard 64"
        second = app.show_about()
        self.addCleanup(second.destroy)
        self.assertIn("continuous stream V5 - guard 64", "\n".join(texts(second)))

    def test_the_license_window_shows_the_files_of_the_package(self):
        app = self.make_app()
        window = app.show_licenses()
        self.addCleanup(window.destroy)
        views = [child for frame in window.winfo_children() for holder in frame.winfo_children()
                 for child in holder.winfo_children() if child.winfo_class() == "Text"]
        self.assertEqual(len(views), 1)
        content = views[0].get("1.0", "end")
        self.assertIn("NOTICE", content)
        self.assertIn("Pocket Tools", content)

    def test_the_cassette_buttons_have_hints_with_the_names_of_the_functions(self):
        app = self.make_app()
        buttons = [button for button in app.functions.winfo_children() if button.winfo_class() == "TButton"]
        self.assertEqual([button.cget("text") for button in buttons],
                         ["\u2191 .tap", "\u2191 .bas", "\u2191 .bin\u2026", "\u2191 text", "\u2193 CSAVE", "Cancel"])

    def test_automatic_connection_uses_the_remembered_port(self):
        app = self.make_app()
        app.port.set("/dev/null")                       # a path that exists
        with patch.object(app.driver, "submit") as submit:
            app.auto_connect.set(False)
            app.auto_connect_start()
            submit.assert_not_called()                  # switched off
            app.auto_connect.set(True)
            app.auto_connect_start()
            submit.assert_called_once_with("connect", "/dev/null")
        app.busy = False
        app.port.set("/dev/does-not-exist-ttyUSB9")
        with patch.object(app.driver, "submit") as submit:
            app.auto_connect_start()
            submit.assert_not_called()                  # the Arduino is not plugged in
        log = app.output.get("1.0", "end")
        self.assertIn("Connecting automatically to /dev/null", log)
        self.assertIn("Automatic connection: port /dev/does-not-exist-ttyUSB9 not found", log)

    def test_the_connection_buttons_are_wide_enough_for_their_texts(self):
        app = self.make_app()
        for connected in (True, False):
            app.set_connected(connected)
            app.root.update()
            for button in (app.connect_button, app.disconnect_button):
                self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
                self.assertGreaterEqual(int(str(button.cget("width"))), len(button.cget("text")))

    def test_automatic_reconnect_after_a_lost_connection(self):
        app = self.make_app()
        app.port.set("/dev/null")
        app.set_connected(True)
        scheduled = []
        with patch.object(app.root, "after", side_effect=lambda ms, func=None: scheduled.append((ms, func))):
            app.events.put(("connection", False))
            app.poll()
            self.assertTrue(any(func == app.reconnect_tick for _, func in scheduled), scheduled)
        self.assertFalse(app.connected)
        with patch.object(app.driver, "submit") as submit, patch.object(app.root, "after"):
            app.reconnect_tick()
            submit.assert_called_once_with("connect", "/dev/null")
        self.assertTrue(app.silent)
        # a failed automatic attempt does not open an error dialog
        with patch("app.messagebox.showerror") as dialog:
            app.events.put(("error", "connect : no such port"))
            app.poll()
            dialog.assert_not_called()

    def test_closing_the_receive_dialog_does_not_start_waiting(self):
        app = self.make_app()
        app.set_connected(True)
        with patch("app.messagebox.askokcancel", return_value=False):
            app.receive()
        self.assertFalse(app.busy)
        self.assertEqual(str(app.cancel_button.cget("state")), "disabled")

    def test_copy_selection_and_whole_log(self):
        app = self.make_app()
        app.append("first line\nsecond line\n")
        app.output.tag_add("sel", "1.0", "1.10")           # "first line"
        app.copy_selection()
        self.assertEqual(app.root.clipboard_get(), "first line")
        app.output.tag_remove("sel", "1.0", "end")
        app.copy_selection()                                # nothing selected: the whole log
        self.assertEqual(app.root.clipboard_get(), "first line\nsecond line\n")
        app.clear_log()
        app.copy_selection()                                # an empty log keeps the clipboard
        self.assertEqual(app.root.clipboard_get(), "first line\nsecond line\n")

    def test_disconnect_by_the_user_stops_the_reconnect(self):
        app = self.make_app()
        app.set_connected(True)
        app.user_disconnect = True
        scheduled = []
        with patch.object(app.root, "after", side_effect=lambda ms, func=None: scheduled.append(func)):
            app.events.put(("connection", False))
            app.poll()
        self.assertNotIn(app.reconnect_tick, scheduled)

    def test_the_firmware_hex_the_ide_zip_and_the_flash_script_belong_to_the_sketch(self):
        firmware = LINUX.parent / "firmware"
        lines = (firmware / "SharpStreamSafe.hex").read_text().split()
        self.assertTrue(lines and all(line.startswith(":") for line in lines))
        for line in lines:                              # every Intel HEX record sums to zero
            raw = bytes.fromhex(line[1:])
            self.assertEqual(sum(raw) % 256, 0, line)
        self.assertEqual(lines[-1], ":00000001FF")
        import zipfile
        with zipfile.ZipFile(firmware / "SharpStreamSafe-arduino-ide.zip") as archive:
            for member in archive.namelist():
                if not member.endswith("/"):
                    self.assertEqual(archive.read(member), (firmware / member).read_bytes(), member)
            self.assertEqual(len([m for m in archive.namelist() if not m.endswith("/")]),
                             len(list((firmware / "SharpStreamSafe").iterdir())))
        script = (firmware / "flash-hex.sh").read_text()
        self.assertIn("-b \"$BAUD\"", script)
        self.assertIn('BAUDS="57600 115200"', script)
        self.assertIn("--old-bootloader", script)
        self.assertIn("--new-bootloader", script)
        self.assertIn("sudo apt install -y avrdude", script)
        import os, subprocess, tempfile
        with tempfile.TemporaryDirectory() as tmp:           # a fake avrdude that only accepts 115200 baud
            fake = Path(tmp) / "avrdude"
            fake.write_text('#!/bin/bash\necho "fake $*"\n[[ "$*" == *"-b 115200"* ]]\n')
            fake.chmod(0o755)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"])
            both = subprocess.run([str(firmware / "flash-hex.sh"), "/dev/x"], env=env, capture_output=True, text=True)
            self.assertEqual(both.returncode, 0)
            self.assertIn("-b 57600", both.stdout)
            self.assertIn("-b 115200", both.stdout)
            old = subprocess.run([str(firmware / "flash-hex.sh"), "--old-bootloader"], env=env, capture_output=True, text=True)
            self.assertNotEqual(old.returncode, 0)
            self.assertNotIn("-b 115200", old.stdout)

    def test_permission_message_names_the_group_and_the_command(self):
        import protocol
        text = protocol.permission_message("/dev/null")
        self.assertIn("Permission denied for /dev/null", text)
        self.assertRegex(text, r"sudo usermod -aG \w+ \$USER")
        self.assertIn("log out and back in", text)
        self.assertIn("sudo usermod -aG dialout $USER", protocol.permission_message("/dev/does-not-exist"))

    def test_source_files_and_firmware_carry_the_copyright_and_license_header(self):
        root = LINUX.parent
        files = [p for p in LINUX.glob("*.py")] + list((root / "firmware" / "SharpStreamSafe").glob("*.ino")) \
            + list((root / "firmware" / "SharpStreamSafe").glob("*.h"))
        self.assertGreater(len(files), 15)
        for path in files:
            head = path.read_text(encoding="utf-8")[:900]
            self.assertIn("Apache License, Version 2.0", head, path.name)
            self.assertIn("Copyright", head, path.name)
            self.assertIn("Christian Becker", head, path.name)
        for path in (LINUX / "app.py", LINUX / "protocol.py"):
            head = path.read_text(encoding="utf-8")[:900]
            self.assertIn("Philippe Cavenel", head)
            self.assertIn("Wayne Venables", head)
        notice = (root / "NOTICE").read_text(encoding="utf-8")
        for name in ("Wayne Venables", "Philippe Cavenel", "Christian Becker", "PocketTools", "Lesser General Public License"):
            self.assertIn(name, notice)
        self.assertFalse((root / "docs" / "reference" / "CE-140F-Disk-Drive.pdf").exists())

    def test_pocket_computer_list_is_grouped_and_old_names_are_migrated(self):
        labels = [entry[0] for entry in MODELS]
        self.assertEqual(labels, ["PC-1245/51", "PC-1260/61/62", "PC-1350", "PC-1360", "PC-1401/02",
                                  "PC-1403/H", "PC-1450", "PC-1460", "PC-E220", "PC-E500"])
        Path(os.environ["SHARPMANAGER_CONFIG"]).write_text(json.dumps({"model": "PC-1403H"}))
        app = self.make_app()
        self.assertEqual(app.model.get(), "PC-1403/H")
        self.close_app(app)                  # only one Tk window at a time
        Path(os.environ["SHARPMANAGER_CONFIG"]).write_text(json.dumps({"model": "PC-1262"}))
        app2 = self.make_app()
        self.assertEqual(app2.model.get(), "PC-1260/61/62")
        self.close_app(app2)
        # the earlier combined entry becomes the PC-1403/H; the PC-1460 is its own entry that is treated like a PC-1403
        Path(os.environ["SHARPMANAGER_CONFIG"]).write_text(json.dumps({"model": "PC-1403/H/60"}))
        app3 = self.make_app()
        self.assertEqual(app3.model.get(), "PC-1403/H")
        app3.model.set("PC-1460")
        self.assertEqual(app3.pc_arg(), "1403")

    def test_printed_text_goes_to_the_printer_strip_and_not_to_the_log(self):
        app = self.make_app()
        for character in "HELLO\n10 REM":
            app.events.put(("print", character))
        app.events.put(("log", "a log line"))
        app.poll()
        self.assertEqual(app.printout.get("1.0", "end-1c"), "HELLO\n10 REM")
        self.assertNotIn("HELLO", app.output.get("1.0", "end"))
        self.assertIn("a log line", app.output.get("1.0", "end"))
        self.assertNotIn("a log line", app.printout.get("1.0", "end"))

    def test_printer_strip_copy_select_all_clear_and_save(self):
        import tempfile
        app = self.make_app()
        app.append("log text\n")
        app.append_printout("first\nsecond\n")
        app.select_all(app.printout)
        self.assertEqual(app.selected_text(app.printout), "first\nsecond\n")
        app.printout.tag_remove("sel", "1.0", "end")
        app.copy_selection(app.printout)                     # nothing selected: the whole strip, not the log
        self.assertEqual(app.root.clipboard_get(), "first\nsecond\n")
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "printout.txt"
            with patch("app.filedialog.asksaveasfilename", return_value=str(target)) as saver:
                app.save_printout()
            self.assertEqual(saver.call_args.kwargs["initialfile"], "sharpmanager-printout.txt")
            self.assertEqual(target.read_text(encoding="utf-8"), "first\nsecond\n\n")
        self.assertIn("Printout saved:", app.output.get("1.0", "end"))
        app.clear_printout()
        self.assertEqual(app.printout.get("1.0", "end-1c"), "")
        self.assertIn("log text", app.output.get("1.0", "end"))      # clearing the strip leaves the log alone
        app.clear_log()
        self.assertEqual(app.output.get("1.0", "end-1c"), "")

    def test_transfers_need_a_connection_and_a_tape_format(self):
        app = self.make_app()
        with patch("app.messagebox.showwarning") as warning, patch("app.filedialog.askopenfilename") as chooser:
            app.send_tap()
            app.send_basic()
            app.receive()
        self.assertEqual(warning.call_count, 3)
        chooser.assert_not_called()
        app.set_connected(True)
        app.model.set("PC-E220")
        with patch("app.messagebox.showinfo") as info, patch("app.filedialog.askopenfilename") as chooser:
            app.send_tap()
            app.receive()
        self.assertEqual(info.call_count, 2)
        chooser.assert_not_called()

    def test_select_all_selects_the_log(self):
        app = self.make_app()
        app.append("abc\n")
        app.select_all()
        self.assertEqual(app.selected_text(), "abc\n")

    def test_window_has_an_icon_and_the_new_labels(self):
        app = self.make_app()
        self.assertTrue(app.icons, "icons/sharpmanager-*.png not found")
        labels = []

        def collect(widget):
            for child in widget.winfo_children():
                try:
                    labels.append(str(child.cget("text")))
                except Exception:
                    pass
                collect(child)

        collect(app.root)
        self.assertIn("Serial port", labels)
        self.assertNotIn("FTDI port", labels)

    def test_log_and_printout_dialogs_start_in_the_disk_folder_or_else_in_the_home_folder(self):
        app = self.make_app()
        app.set_disk_folder(None)
        for save, kind in ((app.save_log, "log"), (app.save_printout, "printout")):
            with patch("app.filedialog.asksaveasfilename", return_value="") as saver:
                save()
            self.assertEqual(saver.call_args.kwargs["initialdir"], str(Path.home()), kind)         # no disk folder: home
        with tempfile.TemporaryDirectory() as folder:
            app.set_disk_folder(folder)
            for save, kind in ((app.save_log, "log"), (app.save_printout, "printout")):
                with patch("app.filedialog.asksaveasfilename", return_value="") as saver:
                    save()
                self.assertEqual(saver.call_args.kwargs["initialdir"], app.disk_folder.get(), kind)  # disk folder
            app.disk_folder.set(str(Path(folder) / "gone"))                                        # a folder that does not exist (any more)
            with patch("app.filedialog.asksaveasfilename", return_value="") as saver:
                app.save_log()
            self.assertEqual(saver.call_args.kwargs["initialdir"], str(Path.home()))

    def test_clear_and_save_log(self):
        import tempfile
        app = self.make_app()
        app.append("first line\nsecond line\n")
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "log.txt"
            with patch("app.filedialog.asksaveasfilename", return_value=str(target)):
                app.save_log()
            saved = target.read_text(encoding="utf-8")
        self.assertIn("first line\nsecond line", saved)
        app.clear_log()
        self.assertEqual(app.output.get("1.0", "end-1c"), "")

    def test_device_select_and_arduino_diagnostics_are_logged(self):
        go, finished = threading.Event(), threading.Event()

        def script(peer):
            peer.connect()
            go.wait(10)
            peer.write([SOH, 3, 0x45, SOH, 9, 1, 0x33, SOH, 9, 2, (2 << 4) | 3, SOH, 4, 0x41])
            finished.wait(10)

        self.make_driver(script)
        self.driver.debug_print = True
        go.set()
        messages = []
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not any(kind == "print" for kind, _ in messages):
            try:
                messages.append(self.events.get(timeout=.1))
            except queue.Empty:
                pass
        finished.set()
        logs = [data for kind, data in messages if kind == "log"]
        self.assertIn("Device select: 0x45", logs)
        self.assertIn("Arduino: device code 0x33 selected but not answered", logs)
        self.assertIn("Arduino: printer handshake failed at bit 3 while waiting for BUSY low", logs)
        self.assertIn("Print code: 0x41", logs)
        self.assertIn(("print", "A"), messages)

    def test_diagnostics_are_silent_without_debug_log(self):
        go, finished = threading.Event(), threading.Event()

        def script(peer):
            peer.connect()
            go.wait(10)
            peer.write([SOH, 3, 0x45, SOH, 9, 1, 0x20, SOH, 4, 0x42])
            finished.wait(10)

        self.make_driver(script)
        go.set()
        messages = []
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not any(kind == "print" for kind, _ in messages):
            try:
                messages.append(self.events.get(timeout=.1))
            except queue.Empty:
                pass
        finished.set()
        self.assertIn(("print", "B"), messages)
        self.assertEqual([data for kind, data in messages if kind == "log" and
                          ("Device" in data or "Arduino:" in data or "Print code" in data)], [])

    def run_disk_exchange(self, frame_bytes, expected_reply, debug=True):
        """The Sharp sends a disk command; check the framing and the reply sent back."""
        go, done = threading.Event(), threading.Event()

        def script(peer):
            peer.connect()
            go.wait(10)
            peer.write([SOH, 8, STX, *frame_bytes, ETX])
            peer.expect(bytes([SOH, 8, 0, len(expected_reply), 0]))
            peer.write([ACK])
            peer.expect(expected_reply)
            peer.write([ACK])
            done.wait(10)

        self.make_driver(script)
        self.driver.debug_print = debug     # the raw frame is only logged with the debug log
        go.set()
        logs = []
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not any("Disk command" in text for text in logs):
            try:
                kind, data = self.events.get(timeout=.1)
            except queue.Empty:
                continue
            if kind == "log":
                logs.append(data)
        time.sleep(.3)           # let the driver finish the exchange before the peer stops
        while True:              # collect the log lines that followed the first one
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                logs.append(data)
        done.set()
        self.peer.thread.join(5)
        self.assertEqual(self.peer.errors, [])
        self.assertFalse(any("Unsupported" in text for text in logs), logs)
        return logs

    def test_disk_close_all_is_answered_with_success(self):
        # 04 FF 03: CLOSE <All>, the checksum 03 is DLE-escaped like on the wire
        logs = self.run_disk_exchange([0x04, 0xFF, DLE, 0x03], bytes([0x00]))
        self.assertIn("Disk command (3 bytes): 04 FF 03", logs)

    def test_unknown_disk_command_is_answered_with_error(self):
        logs = self.run_disk_exchange([0x7E, 0x01], bytes([0x10]))
        self.assertIn("Disk command (2 bytes): 7E 01", logs)
        self.assertIn("Unknown disk command 7E", logs)

    def test_connect_skips_messages_sent_before_the_init_reply(self):
        def script(peer):
            peer.sync()
            peer.expect(bytes([SOH, 1]))
            # The Sharp is selecting a device while we connect: SOH 3 0x45 comes first
            peer.write(bytes([SOH, 3, 0x45, SOH, 1, 3, 64, STX]) + b"PC-1403 flux continu V5" + bytes([ETX]))
            time.sleep(.5)

        self.make_driver(script)        # fails if the connection is not established
        self.assertTrue(self.driver.stream_mode)

    def test_ping_skips_messages_that_arrive_before_the_ack(self):
        def script(peer):
            peer.connect()
            peer.sync()
            peer.expect(bytes([SOH, 2]))
            peer.write([SOH, 3, 0x41, SOH, 4, 0x41, ACK])
            time.sleep(.3)

        self.make_driver(script)
        seen = self.action("ping")
        self.assertIn(("log", "Ping: OK"), seen)
        self.assertIn(("print", "A"), seen)

    def test_driver_reports_the_connection_state(self):
        self.make_driver(lambda peer: peer.connect())
        self.assertIn(("connection", True), self.history)
        seen = self.action("disconnect")
        self.assertIn(("connection", False), seen)

    def test_printer_control_codes_are_not_shown_as_text(self):
        go, finished = threading.Event(), threading.Event()

        def script(peer):
            peer.connect()
            go.wait(10)
            peer.write([SOH, 4, 0x0F, SOH, 4, 0x41, SOH, 4, 0x0D, SOH, 4, 0x0E])
            finished.wait(10)

        self.make_driver(script)
        go.set()
        printed = []
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and printed != ["A", "\n"]:
            try:
                kind, data = self.events.get(timeout=.1)
            except queue.Empty:
                continue
            if kind == "print":
                printed.append(data)
        finished.set()
        self.assertEqual(printed, ["A", "\n"])

    def test_new_diagnostics_are_decoded(self):
        go, finished = threading.Event(), threading.Event()

        def script(peer):
            peer.connect()
            go.wait(10)
            # kind 3: device select failed (error 1 at bit 5); kind 4: BUSY and SEL1 high
            peer.write([SOH, 9, 3, (1 << 4) | 5, SOH, 9, 4, 0b100001, SOH, 4, 0x41])
            finished.wait(10)

        self.make_driver(script)
        self.driver.debug_print = True
        go.set()
        logs = []
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not any("Pins" in text for text in logs):
            try:
                kind, data = self.events.get(timeout=.1)
            except queue.Empty:
                continue
            if kind == "log":
                logs.append(data)
        finished.set()
        self.assertIn("Arduino: device select failed at bit 5 (error 1)", logs)
        pins = [text for text in logs if text.startswith("Pins")]
        self.assertEqual(len(pins), 1)
        self.assertIn("BUSY=1 DOUT=0 XOUT=0 DIN=0 SEL2=0 SEL1=1 ACK=0", pins[0])

    def test_connected_line_has_no_control_characters(self):
        def script(peer):
            peer.sync()
            peer.expect(bytes([SOH, 1]))
            peer.write(bytes([SOH, 1, 3, 64, STX]) + b"Sharp Arduino Driver 1.3 - print raw\r\n" + bytes([ETX]))
            time.sleep(.5)

        self.make_driver(script)
        logs = [data for kind, data in self.history if kind == "log"]
        connected = [line for line in logs if line.startswith("Connected:")]
        self.assertEqual(connected, ["Connected: Sharp Arduino Driver 1.3 - print raw"])

    def test_connected_line_of_the_older_firmware_is_shown_in_english(self):
        def script(peer):
            peer.sync()
            peer.expect(bytes([SOH, 1]))
            peer.write(bytes([SOH, 1, 3, 64, STX]) + b"PC-1403 - synchro 2s - flux continu V5 - garde 64 - print raw\r\n" + bytes([ETX]))
            time.sleep(.5)

        self.make_driver(script)
        logs = [data for kind, data in self.history if kind == "log"]
        connected = [line for line in logs if line.startswith("Connected:")]
        self.assertEqual(connected, ["Connected: PC-1403 - leader 2s - continuous stream V5 - guard 64 - print raw"])
        self.assertTrue(self.driver.stream_mode)
        self.assertTrue(self.driver.raw_print)
        self.assertFalse(self.driver.tape_header_19)

    def test_connected_line_of_the_current_firmware_is_shown_as_it_is(self):
        def script(peer):
            peer.sync()
            peer.expect(bytes([SOH, 1]))
            peer.write(bytes([SOH, 1, 3, 64, STX]) + b"PC-1403 - leader 3500ms - continuous stream V5 - guard 64 - print raw - tape header 10/19\r\n"
                       + bytes([ETX]))
            time.sleep(.5)

        self.make_driver(script)
        logs = [data for kind, data in self.history if kind == "log"]
        connected = [line for line in logs if line.startswith("Connected:")]
        self.assertEqual(connected, ["Connected: PC-1403 - leader 3500ms - continuous stream V5 - guard 64 - print raw - tape header 10/19"])
        self.assertTrue(self.driver.stream_mode)
        self.assertTrue(self.driver.raw_print)
        self.assertTrue(self.driver.tape_header_19)

    def test_a_message_cut_off_by_the_sync_does_not_break_the_next_command(self):
        # The Arduino reports pins and a failed device select while we synchronise. The SYN reply
        # read is only 8 bytes long, so the last byte (0x10) of the second message is left over.
        def script(peer):
            peer.connect()
            peer.expect(bytes([SYN]))
            peer.write([SYN, SOH, 9, 4, 0x20, SOH, 9, 3, 0x10])
            peer.expect(bytes([SOH, 2]))
            peer.write([ACK])
            time.sleep(.3)

        self.make_driver(script)
        seen = self.action("ping")
        self.assertIn(("log", "Ping: OK"), seen)

    def test_receive_can_be_cancelled_while_waiting_for_csave(self):
        done = threading.Event()

        def script(peer):
            peer.connect()
            peer.sync()
            peer.expect(bytes([SOH, 7]))
            peer.write([ACK])
            peer.expect(bytes([CAN]))
            done.wait(10)

        self.make_driver(script)
        self.driver.submit("receive")
        time.sleep(1.5)                      # the driver is now waiting for CSAVE
        self.driver.cancel()
        seen = []
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and ("done", "receive") not in seen:
            try:
                seen.append(self.events.get(timeout=.1))
            except queue.Empty:
                pass
        done.set()
        self.assertIn(("done", "receive"), seen)
        self.assertTrue(any(kind == "error" and "Receive cancelled" in text for kind, text in seen), seen)

    def test_diagnostics_before_the_csave_data_are_logged(self):
        def script(peer):
            peer.connect()
            peer.sync()
            peer.expect(bytes([SOH, 7]))
            peer.write([ACK, SOH, 9, 5, 0x10, STX, 0x72, 0x00, 0x11, ETX])
            time.sleep(.5)

        self.make_driver(script)
        self.driver.debug_print = True
        seen = self.action("receive")
        self.assertIn(("log", "Arduino: CSAVE device select 0x10"), seen)
        self.assertTrue(any(kind == "received" for kind, _ in seen), seen)

    def printed_text(self, raw_codes, style, firmware_label):
        """Sends printer codes from a simulated firmware and returns the text the driver prints."""
        go, finished = threading.Event(), threading.Event()
        message = []
        for code in raw_codes:
            message += [SOH, 4, code]

        def script(peer):
            peer.sync()
            peer.expect(bytes([SOH, 1]))
            peer.write(bytes([SOH, 1, 3, 64, STX]) + firmware_label + bytes([ETX]))
            go.wait(10)
            peer.write(message + [SOH, 4, 0x7F])      # 0x7F ends the test text
            finished.wait(10)

        self.make_driver(script)
        self.driver.print_style = style
        go.set()
        text = ""
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not text.endswith("\x7f"):
            try:
                kind, data = self.events.get(timeout=.1)
            except queue.Empty:
                continue
            if kind == "print":
                text += data
        finished.set()
        return text[:-1]

    RAW = b"PC-1403 - leader 2s - continuous stream V5 - guard 64 - print raw\r\n"
    LEGACY = b"PC-1403 - synchro 2s - flux continu V5 - garde 64\r\n"

    def test_printer_codes_of_the_pc_14xx_family(self):
        # 0xF0 is the digit zero, 0x30 the letter O; 0x0F/0x0E are control codes around the text
        text = self.printed_text([0x0F, 0x31, 0xF0, 0x3A, 0x30, 0x0D, 0x0E], "ce126", self.RAW)
        self.assertEqual(text, "10:O\n")

    def test_printer_codes_of_the_pc_1251(self):
        text = self.printed_text([0x31, 0x30, 0x3A, 0x4F, 0x0D, 0x03], "ascii", self.RAW)
        self.assertEqual(text, "10:O\n")

    def test_printer_codes_of_the_pc_126x_are_shifted_by_one_bit(self):
        text = self.printed_text([0x62, 0x60, 0x74, 0xA4, 0x8A, 0x9A, 0x1A], "shifted", self.RAW)
        self.assertEqual(text, "10:REM\n")

    def test_older_firmware_has_converted_the_printer_codes_itself(self):
        text = self.printed_text([0x31, 0x30, 0x4F], "shifted", self.LEGACY)
        self.assertEqual(text, "10O")

    def test_pulse_histogram_is_read_completely_and_logged(self):
        go, finished = threading.Event(), threading.Event()

        def script(peer):
            peer.connect()
            go.wait(10)
            for index in range(32):
                count = 1000 if index in (15, 31) else 0
                peer.write([SOH, 9, 7, index, count >> 8, count & 255])
            peer.write([SOH, 4, 0x41])
            finished.wait(10)

        self.make_driver(script)
        self.driver.debug_print = True
        go.set()
        logs, printed = [], False
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not printed:
            try:
                kind, data = self.events.get(timeout=.1)
            except queue.Empty:
                continue
            if kind == "log":
                logs.append(data)
            if kind == "print":
                printed = True            # the print byte after the histogram proves the stream stayed in step
        finished.set()
        self.assertTrue(printed)
        self.assertIn("Arduino: cycle length histogram (us:count) 240:1000 496:1000", logs)

    def test_disk_emulation_matches_the_original_csharp_implementation(self):
        """tests/ce140f_golden.json holds replies, logs and resulting files of the original CE140F.cs."""
        golden = json.loads((Path(__file__).with_name("ce140f_golden.json")).read_text())
        for name, case in golden.items():
            with self.subTest(scenario=name), tempfile.TemporaryDirectory() as folder:
                for file_name, content in case["files"].items():
                    (Path(folder) / file_name).write_bytes(bytes.fromhex(content))
                logs = []
                disk = CE140F(logs.append)
                disk.directory = folder
                disk.array_by_item = False              # the original answers INPUT #n,A(*) with a single line
                disk.input_by_item = False              # and INPUT #n with the whole line
                replies = []
                for frame in case["frames"]:
                    reply, capture = disk.process_command(bytes.fromhex(frame))
                    replies.append({"reply": reply.hex(), "capture": capture})
                disk.reset()
                after = {entry.name: entry.read_bytes().hex() for entry in sorted(Path(folder).iterdir())}
                # Intended differences to the original: an error reply is the single byte 10 (ERROR 8 on the pocket computer, measured on a real
                # CE-140F; the original sends FF 00, which gives ERROR 1),
                # FILES <Next>/<Previous> only appear in the debug log, and PRINT # writes exactly what
                # it receives (the original appends a line break after every item). CLOSE <All> is logged by
                # the original always but here only when a file is open, so the line is left out of both logs
                # (test_close_all_is_only_logged_when_a_file_is_open covers it).
                expected = [{**reply, "reply": "10" if reply["reply"] in ("ff00", "ff") else reply["reply"]}
                            for reply in case["replies"]]
                expected_logs = [line.replace("Unknown disk command 08",
                                              "INIT is not supported: the disk is a folder of this computer")
                                     .replace("Unknown disk command 0B", "Incomplete disk command 0B")
                                 for line in case["logs"] if not line.startswith("FILES <") and line != "CLOSE <All>"]
                self.assertEqual(replies, expected)
                self.assertEqual([line for line in logs if line != "CLOSE <All>"], expected_logs)
                if name not in ("open_output_and_print", "open_append"):
                    self.assertEqual(after, case["files_after"])

    def disk_frame(self, command, name=None, mode=None, number=None, *rest):
        data = bytes([command, 0, 0]) + (f"{name.split('.')[0]:<8}.{name.split('.')[1]:<3}".encode() if name else b"")
        if mode is not None:
            data += bytes([mode, number])
        data += bytes(rest)
        return data + bytes([sum(data) & 255])

    def test_disk_finds_files_ignoring_case_and_lists_capitals(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "hello.bas").write_bytes(b"10 PRINT\r")
            (Path(folder) / ".hidden").write_bytes(b"x")
            disk = CE140F()
            disk.directory = folder
            self.assertEqual(disk.process_command(bytes([5, 5]))[0], bytes([0, 1, 1]))   # one visible file
            listed = disk.process_command(bytes([6, 6]))[0]
            self.assertEqual(listed[1:-1], b"X:HELLO   .BAS ")
            opened = disk.process_command(self.disk_frame(0x0E, "HELLO.BAS"))[0]
            self.assertEqual(opened[1:-1], b" " + bytes([9, 0, 0]))
            line = disk.process_command(bytes([0x12, 0x12]))[0]       # 0, the line, checksum, 0
            self.assertEqual(line[1:-2], b"10 PRINT\r")
            disk.reset()

    def test_text_files_with_lf_line_endings_are_loaded_line_by_line(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "UNIX.TXT").write_bytes(b"ONE\nTWO\r\nTHREE")
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x0E, "UNIX.TXT"))
            lines = [disk.process_command(bytes([0x12, 0x12]))[0][1:-2] for _ in range(4)]
            self.assertEqual(lines, [b"ONE\r", b"TWO\r", b"THREE\x1a", b"\x1a"])
            disk.reset()

    def test_frame_of_an_unknown_disk_command_is_logged_without_debug_log(self):
        logs = self.run_disk_exchange([0x30, 1, 2, 4], bytes([0x10]), debug=False)
        self.assertIn("Unknown disk command 30", logs)
        self.assertIn("  frame (4 bytes): 30 01 02 04", logs)

    def test_close_all_is_only_logged_when_a_file_is_open(self):
        with tempfile.TemporaryDirectory() as folder:
            logs = []
            disk = CE140F(logs.append)
            disk.directory = folder
            self.assertEqual(disk.process_command(bytes([0x04, 0xFF, 0x03]))[0], bytes([0x00]))     # a program that only printed
            self.assertNotIn("CLOSE <All>", logs)
            disk.process_command(self.disk_frame(0x03, "REC.DAT", 2, 2))                           # OPEN ... FOR OUTPUT AS #2
            disk.process_command(bytes([0x04, 0xFF, 0x03]))
            self.assertIn("CLOSE <All>", logs)
            disk.reset()

    def test_the_pc_e500_can_open_a_file_as_number_1(self):
        """SAVE "X:NAME",A on the PC-E500 opens the file as #1 (log of 1 January 2027: "Invalid file #1" before)."""
        with tempfile.TemporaryDirectory() as folder:
            logs = []
            disk = CE140F(logs.append)
            disk.directory = folder
            reply = disk.process_command(self.disk_frame(0x03, "E500TEST.BAS", 2, 1))       # OPEN ... FOR OUTPUT AS #1
            self.assertEqual(reply[0], bytes([0x00]))
            self.assertNotIn("Invalid file #1", logs)
            data = b"10 PRINT 1\r\n\x00"
            disk.process_command(bytes([0x15, 1, 0x16]))
            disk.process_command(data + bytes([sum(data) & 255]))
            disk.process_command(bytes([0x04, 1, 0x05]))                                      # CLOSE #1
            self.assertEqual((Path(folder) / "E500TEST.BAS").read_bytes(), b"10 PRINT 1\r\n\x1a")
            self.assertEqual(disk.process_command(self.disk_frame(0x03, "X.DAT", 2, 8))[0], bytes([0x10]))   # #8 is still invalid
            disk.reset()

    def test_the_pc_e500_saves_a_text_file_through_an_opened_number(self):
        """SAVE "X:E500TEST",A on the PC-E500 (log of 1 January 2027): OPEN as #1, then 16 01 chk, a line with its checksum, 1A."""
        with tempfile.TemporaryDirectory() as folder:
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x03, "E500TEST.BAS", 2, 1))
            self.assertEqual(disk.process_command(bytes([0x16, 0x01, 0x17])), (bytes([0x00]), True))
            line = b'10 PRINT "HI"\r\n'
            self.assertEqual(disk.process_command(line + bytes([sum(line) & 255]))[0], bytes([0x00]))   # the checksum happens to be 1A
            self.assertEqual(disk.process_command(bytes([0x16, 0x01, 0x17]))[0], bytes([0x00]))
            self.assertEqual(disk.process_command(bytes([0x1A, 0x1A]))[0], bytes([0x00]))                # end of the file
            self.assertEqual((Path(folder) / "E500TEST.BAS").read_bytes(), line)                        # flushed before CLOSE
            disk.process_command(bytes([0x04, 0x01, 0x05]))                                              # CLOSE #1 adds the end mark
            self.assertEqual((Path(folder) / "E500TEST.BAS").read_bytes(), line + b"\x1a")
            disk.reset()

    def test_print_statement_with_several_items_makes_one_line(self):
        """The PC-1403 sends one frame per item and a CR LF frame at the end (seen in the log)."""
        with tempfile.TemporaryDirectory() as folder:
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x03, "REC.DAT", 2, 2))           # OPEN ... FOR OUTPUT AS #2
            for item in (b"RECORD ", b" 1. ", b"\r\n"):                             # PRINT #2,"RECORD ";I
                disk.process_command(bytes([0x15, 2, 0x17]))
                data = item + b"\x00"
                disk.process_command(data + bytes([sum(data) & 255]))
            disk.process_command(bytes([0x15, 2, 0x17]))                              # PRINT #2,I*I ...
            data = b" 1. \x00"
            disk.process_command(data + bytes([sum(data) & 255]))
            disk.process_command(bytes([0x15, 2, 0x17]))
            data = b"\r\n\x00"
            disk.process_command(data + bytes([sum(data) & 255]))
            disk.process_command(bytes([0x04, 0xFF, 0x03]))
            self.assertEqual((Path(folder) / "REC.DAT").read_bytes(), b"RECORD  1. \r\n 1. \r\n\x1a")      # CLOSE appends 1A
            # the file can be read back line by line with INPUT #
            disk.process_command(self.disk_frame(0x03, "REC.DAT", 1, 2))
            first = disk.process_command(bytes([0x13, 2, 0x15]))[0]
            self.assertEqual(first[1:-3], b"RECORD  1. ")
            disk.reset()

    @staticmethod
    def print_items(disk, *items):
        """PRINT #2: one frame per item, as the PC-1403 sends them."""
        for item in items:
            disk.process_command(bytes([0x15, 2, 0x17]))
            data = item + b"\x00"
            disk.process_command(data + bytes([sum(data) & 255]))

    def test_files_get_the_end_mark_1a_at_close_like_the_real_ce140f(self):
        """EOFTEST.BAS on a real CE-140F with PC-1403H (12.12.2026): every file ends with 1A, also the empty one,
        APPEND replaces the old 1A, LOF counts the 1A (0 became 1, 4 became 5, 8 became 9, 18 became 19)."""
        with tempfile.TemporaryDirectory() as folder:
            disk = CE140F()
            disk.directory = folder
            close = bytes([0x04, 2, 0x06])
            disk.process_command(self.disk_frame(0x03, "EOFT0.DAT", 2, 2))
            disk.process_command(close)
            disk.process_command(self.disk_frame(0x03, "EOFT1.DAT", 2, 2))
            self.print_items(disk, b"AB", b"\r\n")
            disk.process_command(close)
            disk.process_command(self.disk_frame(0x03, "EOFT2.DAT", 2, 2))
            self.print_items(disk, b"AB", b"\r\n", b"CD", b"\r\n")
            disk.process_command(close)
            disk.process_command(self.disk_frame(0x03, "EOFT3.DAT", 2, 2))
            self.print_items(disk, b"AB", b"\r\n")
            disk.process_command(close)
            disk.process_command(self.disk_frame(0x03, "EOFT3.DAT", 3, 2))             # FOR APPEND
            self.print_items(disk, b"CD", b"\r\n")
            disk.process_command(close)
            disk.process_command(self.disk_frame(0x03, "EOFT4.DAT", 2, 2))
            self.print_items(disk, b" 0. ", b"\r\n", b" 1. ", b"\r\n", b" 2. ", b"\r\n")
            disk.process_command(bytes([0x04, 0xFF, 0x03]))                           # CLOSE without number
            expected = {"EOFT0.DAT": b"\x1a", "EOFT1.DAT": b"AB\r\n\x1a", "EOFT2.DAT": b"AB\r\nCD\r\n\x1a",
                        "EOFT3.DAT": b"AB\r\nCD\r\n\x1a", "EOFT4.DAT": b" 0. \r\n 1. \r\n 2. \r\n\x1a"}
            for name, content in expected.items():
                self.assertEqual((Path(folder) / name).read_bytes(), content, name)
                disk.process_command(self.disk_frame(0x03, name, 1, 2))
                self.assertEqual(disk.process_command(bytes([0x1B, 2, 0x1D]))[0], to_frame(bytes([len(content), 0, 0])), name)
            disk.reset()

    def test_a_file_that_is_still_open_gets_its_end_mark_when_the_connection_ends(self):
        with tempfile.TemporaryDirectory() as folder:
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x03, "OPEN.DAT", 2, 2))
            self.print_items(disk, b"X", b"\r\n")
            disk.reset()
            self.assertEqual((Path(folder) / "OPEN.DAT").read_bytes(), b"X\r\n\x1a")

    def test_eof_is_true_in_front_of_the_end_mark(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "E.DAT").write_bytes(b"AB\r\n\x1a")
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x03, "E.DAT", 1, 2))
            self.assertEqual(disk.process_command(bytes([0x1A, 2, 0x1C]))[0], b"\x00")
            disk.process_command(bytes([0x13, 2, 0x15]))
            self.assertEqual(disk.process_command(bytes([0x1A, 2, 0x1C]))[0], b"\x01")    # only the 1A is left
            disk.reset()

    def test_eof_is_false_after_open_even_for_an_empty_file(self):
        """The real CE-140F (Calc-U documentation, rule 11, and LOCMEAS): EOF is false directly after OPEN FOR INPUT; the first INPUT #
        of a file that is empty or holds only the 1A gives one empty item, after that EOF is true."""
        cases = [("ONLY1A.DAT", b"\x1a", [b""]), ("EMPTY.DAT", b"", [b""]), ("ONE.DAT", b"AB\r\n\x1a", [b"AB"]),
                 ("TWO.DAT", b"AB\r\nCD\r\n", [b"AB", b"CD"]), ("NOCRLF.DAT", b"AB", [b"AB"])]
        for name, content, items in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as folder:
                (Path(folder) / name).write_bytes(content)
                disk = CE140F()
                disk.directory = folder
                disk.process_command(self.disk_frame(0x03, name, 1, 2))
                eof = bytes([0x1A, 2, 0x1C])
                self.assertEqual(disk.process_command(eof)[0], b"\x00")                   # false directly after OPEN
                for item in items:
                    self.assertEqual(disk.process_command(eof)[0], b"\x00")                   # false until the last item was read
                    reply = disk.process_command(bytes([0x13, 2, 0x15]))[0]
                    self.assertEqual(reply[1:1 + len(item)], item)
                    if not item:
                        self.assertEqual(reply, bytes([0, 0, 0, 0]))                       # one empty item
                self.assertEqual(disk.process_command(eof)[0], b"\x01")                   # true after the last item
                disk.reset()

    def test_eof_lof_and_loc_of_an_open_file(self):
        """The firmware measured how much of each reply the PC-1403 reads: EOF 1 byte, LOF 5, LOC 4."""
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "DATA.DAT").write_bytes(b"ONE\r\nTWO\r\n")
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x03, "DATA.DAT", 1, 2))
            self.assertEqual(disk.process_command(bytes([0x1A, 2, 0x1C]))[0], b"\x00")             # not at the end
            lof = disk.process_command(bytes([0x1B, 2, 0x1D]))[0]
            self.assertEqual(lof, bytes([0, 10, 0, 0, 10]))                                        # 3 byte length
            self.assertEqual(disk.process_command(bytes([0x1C, 2, 0x1E]))[0], bytes([0, 1, 0, 1]))   # record 1 right after OPEN FOR INPUT (measured)
            disk.process_command(bytes([0x13, 2, 0x15]))
            self.assertEqual(disk.process_command(bytes([0x1C, 2, 0x1E]))[0], bytes([0, 1, 0, 1]))   # still record 1, 16 bit little endian
            disk.process_command(bytes([0x13, 2, 0x15]))
            self.assertEqual(disk.process_command(bytes([0x1A, 2, 0x1C]))[0], b"\x01")             # at the end
            self.assertEqual(disk.process_command(bytes([0x1A, 5, 0x1F]))[0], b"\x10")             # file #5 is not open
            disk.reset()

    def test_file_names_without_extension_arrive_with_a_dot(self):
        with tempfile.TemporaryDirectory() as folder:
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x03, "DATA2.", 2, 2))                  # OPEN "X:DATA2" FOR OUTPUT
            disk.process_command(bytes([0x15, 2, 0x17]))
            data = b" 1. \r\n\x00"
            disk.process_command(data + bytes([sum(data) & 255]))
            disk.process_command(bytes([0x04, 0xFF, 0x03]))
            self.assertEqual(sorted(entry.name for entry in Path(folder).iterdir()), ["DATA2"])   # not "DATA2."
            listed = disk.process_command(bytes([5, 5]))[0]
            self.assertEqual(listed, bytes([0, 1, 1]))
            self.assertEqual(disk.process_command(bytes([6, 6]))[0][1:-1], b"X:DATA2   .    ")
            self.assertEqual(disk.process_command(self.disk_frame(0x03, "DATA2.", 1, 3))[0], b"\x00")
            disk.reset()

    def two_names_frame(self, command, old, new):
        def field(name):
            base, _, ext = name.partition(".")
            return b"X:" + f"{base:<8}.{ext:<3}".encode()
        data = bytes([command]) + field(old) + field(new)
        return data + bytes([sum(data) & 255])

    def test_files_with_a_trailing_dot_from_older_versions_are_still_found(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "DATA1.").write_bytes(b" 1. \r\n")
            disk = CE140F()
            disk.directory = folder
            self.assertEqual(disk.process_command(self.disk_frame(0x03, "DATA1.", 1, 2))[0], b"\x00")
            self.assertEqual(disk.process_command(bytes([0x13, 2, 0x15]))[0][1:-3], b"1. ")           # a string: the leading space goes
            disk.reset()

    def test_name_renames_and_copy_copies_a_file(self):
        """Both frames are 30 bytes: command, X: and the old name, X: and the new name, checksum."""
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "BMI.BAS").write_bytes(b"10 PRINT\r")
            disk = CE140F()
            disk.directory = folder
            self.assertEqual(disk.process_command(self.two_names_frame(0x0D, "BMI.BAS", "BMIX.BAS"))[0], b"\x00")
            self.assertEqual((Path(folder) / "BMIX.BAS").read_bytes(), b"10 PRINT\r")
            self.assertTrue((Path(folder) / "BMI.BAS").exists())                              # the original stays
            self.assertEqual(disk.process_command(self.two_names_frame(0x0D, "BMI.BAS", "BMIX.BAS"))[0], b"\x10")  # exists
            self.assertEqual(disk.process_command(self.two_names_frame(0x0B, "BMIX.BAS", "BMIY."))[0], b"\x00")
            self.assertEqual(sorted(entry.name for entry in Path(folder).iterdir()), ["BMI.BAS", "BMIY"])
            self.assertEqual(disk.process_command(self.two_names_frame(0x0B, "NONE.BAS", "X.BAS"))[0], b"\x10")
            self.assertEqual(disk.process_command(self.two_names_frame(0x0B, "BMIY", "BMI.BAS"))[0], b"\x10")    # target exists
            self.assertEqual((Path(folder) / "BMI.BAS").read_bytes(), b"10 PRINT\r")

    def input_items(self, content, count, command=0x13):
        """The elements INPUT # gets from a file with this content, asked one after the other."""
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "ITEMS.DAT").write_bytes(content)
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x03, "ITEMS.DAT", 1, 2))
            items = []
            for _ in range(count):
                reply = disk.process_command(bytes([command, 2, (command + 2) & 255]))[0]
                self.assertEqual(reply[0], 0)                                      # status
                self.assertEqual(reply[-3:-2], b"\x00")                             # terminator
                self.assertEqual(sum(reply[:-2]) & 255, reply[-2])                  # checksum
                self.assertEqual(reply[-1:], b"\x00")
                items.append(reply[1:-3])
            position = disk._handles[1].tell()
            disk.reset()
            return items, position

    def test_input_returns_one_element_per_request(self):
        """PRINT #2,A$;",";B$ writes HASE,KAROTTE<CR LF>; INPUT #3,C$,D$ asks twice and gets one element each time."""
        items, _ = self.input_items(b"HASE,KAROTTE\r\nZWEI\r\n", 3)
        self.assertEqual(items, [b"HASE", b"KAROTTE", b"ZWEI"])

    def test_input_numbers_end_at_a_space_and_a_lone_line_end_is_an_empty_item(self):
        items, _ = self.input_items(b" 56. , 58. \r\n\r\n 7. \r\n", 4, command=0x14)
        self.assertEqual(items, [b"56.", b"58.", b"", b"7."])

    def test_input_keeps_commas_inside_quotes_and_drops_the_quotes(self):
        items, _ = self.input_items(b'"SMITH, JOHN",42\r\n', 2)
        self.assertEqual(items, [b"SMITH, JOHN", b"42"])

    def test_input_stops_at_the_end_mark_1a_and_leaves_it_unread(self):
        items, position = self.input_items(b"A,B\r\n\x1a", 2)
        self.assertEqual(items, [b"A", b"B"])
        self.assertEqual(position, 5)                                               # in front of the 1A

    def test_filefunc_run_of_20_december_gives_the_values_of_the_real_drive(self):
        """FILEFUNC.BAS on a PC-1403H, with the Arduino and with a real CE-140F, gave the same lines (20 December 2026): before
        INPUT # EOF=0, LOC=1, LOF=98; then five times a string `RECORD  n.` and a number n*n, always LOC=1, and EOF=0 until the
        last number, where EOF=1; one more INPUT # is ERROR 8."""
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(LINUX / "examples" / "FILETEST.DAT", Path(folder) / "FILETEST.DAT")
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x03, "FILETEST.DAT", 1, 2))
            eof, loc, lof = bytes([0x1A, 2, 0x1C]), bytes([0x1C, 2, 0x1E]), bytes([0x1B, 2, 0x1D])
            self.assertEqual(disk.process_command(eof)[0], b"\x00")
            self.assertEqual(disk.process_command(loc)[0], bytes([0, 1, 0, 1]))
            self.assertEqual(disk.process_command(lof)[0], bytes([0, 98, 0, 0, 98]))
            for number in range(1, 6):
                text = disk.process_command(bytes([0x13, 2, 0x15]))[0]
                self.assertEqual(text[1:-3], b"RECORD  %d. " % number)             # a string keeps the space at its end
                value = disk.process_command(bytes([0x14, 2, 0x16]))[0]
                self.assertEqual(value[1:-3], b"%d." % (number * number))          # a number comes without spaces
                self.assertEqual(disk.process_command(loc)[0], bytes([0, 1, 0, 1]))
                self.assertEqual(disk.process_command(eof)[0], b"\x01" if number == 5 else b"\x00")
            self.assertEqual(disk.process_command(bytes([0x13, 2, 0x15])), (bytes([0x1E]), False))
            disk.reset()

    def test_read_item_splits_like_the_real_drive(self):
        """The rules of section 5.3 of the Calc-U documentation (a real CE-140F with ten test files): every case is
        whether the items are numbers, the content of a file, and the items INPUT # gets from it."""
        cases = [
            (False, b"AB,CD\r\n", [b"AB", b"CD"]),
            (False, b"  AB  ,  CD  \r\n", [b"AB  ", b"CD  "]),             # rule 1 and 2: leading spaces skipped, trailing kept
            (False, b'"A,B",C\r\n', [b"A,B", b"C"]),                      # rule 6: the quotes keep the comma
            (False, b'"IJ"KL,MN\r\n', [b"IJ", b"KL", b"MN"]),             # rule 6: other text after the closing quote is the next item
            (False, b'"IJ"  , KL\r\n', [b"IJ", b"KL"]),                   # rule 6: spaces and one delimiter after the closing quote
            (False, b'OP"QR,ST\r\n', [b'OP"QR', b"ST"]),                  # rule 7: a quote inside is an ordinary character
            (False, b'"AB,CD\r\nEF', [b"AB,CD\r\nEF"]),                   # no closing quote: to the end of the file
            (False, b"A,,B\r\n", [b"A", b"", b"B"]),                      # rule 8
            (False, b"A\r\n\r\nB\r\n", [b"A", b"", b"B"]),                # rule 8
            (False, b"A\rB\nC\r\n", [b"A", b"B", b"C"]),                 # rule 4: a lone CR and a lone LF end a line
            (False, b"AB,\x1a", [b"AB"]),                                # rule 10: the 1A behind the delimiter ends the file
            (False, b"", [b""]),                                         # rule 11: an empty file gives one empty item
            (False, b"\x1a", [b""]),
            (False, b"x" * 85 + b"\r\n", [b"x" * 80, b"x" * 5]),         # rule 9: at most 80 characters
            (False, b"x" * 80 + b"\r\n", [b"x" * 80, b""]),
            (True, b" 56. , 58. \r\n", [b"56.", b"58."]),                # rule 3 and 5: spaces behind a number belong to the delimiter
            (True, b" 0. \r\n 1. \r\n", [b"0.", b"1."]),
            (True, b"-2.5  3. \r\n", [b"-2.5", b"3."]),                  # rule 5: text after the spaces is the next item
            (True, b'1,"2"\r\n', [b"1", b'"2"']),                        # a number does not treat quotes in a special way
        ]
        for numeric, content, expected in cases:
            with self.subTest(content=content, numeric=numeric):
                handle = io.BytesIO(content)
                items, ended = [], False
                while not ended and len(items) < 10:
                    item, ended = read_item(handle, numeric)
                    items.append(item)
                self.assertEqual(items, expected)
                self.assertTrue(ended)

    def test_input_behind_the_end_of_the_file_is_an_error(self):
        """Rule 12: INPUT # when EOF is true is an error; the status 1E gives ERROR 8 on the pocket computer. A file that is
        empty gives one empty item first (rule 11)."""
        for content, first in ((b"A\r\n", b"A"), (b"A\r\n\x1a", b"A"), (b"", b""), (b"\x1a", b"")):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as folder:
                (Path(folder) / "END.DAT").write_bytes(content)
                disk = CE140F()
                disk.directory = folder
                disk.process_command(self.disk_frame(0x03, "END.DAT", 1, 2))
                reply = disk.process_command(bytes([0x13, 2, 0x15]))[0]
                self.assertEqual(reply[1:1 + len(first)], first)
                self.assertEqual(disk.process_command(bytes([0x1A, 2, 0x1C]))[0], b"\x01")           # EOF is true now
                self.assertEqual(disk.process_command(bytes([0x13, 2, 0x15])), (bytes([0x1E]), False))
                self.assertEqual(disk.process_command(bytes([0x14, 2, 0x16])), (bytes([0x1E]), False))
                disk.reset()

    def array_disk(self, folder, content):
        (Path(folder) / "ARR.DAT").write_bytes(content)
        logs = []
        disk = CE140F(logs.append)
        disk.directory = folder
        disk.process_command(self.disk_frame(0x03, "ARR.DAT", 1, 2))
        return disk, logs

    @staticmethod
    def element_reply(item):
        framed = b"\x00" + item + b"\x00"
        return framed + bytes([sum(framed) & 255]) + b"\x00"

    def test_array_input_logs_when_nothing_follows_the_first_reply(self):
        with tempfile.TemporaryDirectory() as folder:
            disk, logs = self.array_disk(folder, b" 0. \r\n 1. \r\n")
            disk.process_command(bytes([0x20, 2, 0x22]))
            disk.process_command(b"\xff")
            self.assertEqual(disk.process_command(b""), (b"", False))
            self.assertTrue(any("no continuation byte arrived" in line for line in logs), logs)
            reply, capture = disk.process_command(bytes([0x1D, 1, 0x1E]))              # the state is not stuck
            self.assertEqual((reply[0], capture), (0, False))
            disk.reset()

    def test_array_input_follows_the_calc_u_format_for_every_further_element(self):
        """After FF the reply is element, 00, sum from 0, status 00 without a status in front (Calc-U frame test)."""
        with tempfile.TemporaryDirectory() as folder:
            disk, logs = self.array_disk(folder, b"".join(b" %d. \r\n" % n for n in range(6)))
            reply, capture = disk.process_command(bytes([0x20, 2, 0x22]))
            self.assertEqual((reply, capture), (self.element_reply(b"0."), True))
            for n in range(1, 6):
                item = b"%d.\x00" % n
                self.assertEqual(disk.process_command(b"\xff"), (item + bytes([sum(item) & 255, 0]), True), n)
            self.assertEqual(disk.process_command(b"\xff"), (b"\x00\x00\x00", True))   # a seventh: an empty element
            self.assertEqual(disk.process_command(b"\x00"), (b"", False))               # 00: the array is full
            self.assertEqual(disk._handles[1].tell(), 36)
            disk.reset()

    def test_array_input_answers_numbers_without_their_spaces(self):
        """STUDCAL.BAS on a PC-1403H (12.12.2026) ran without ERROR when the numbers of DATA2 (6, 7, 8, 9 and 10) came with a space
        in front and behind (" 6. "). The real CE-140F drops the spaces (Calc-U documentation, rule 1 and 3); the elements are
        answered like that now: "6." and so on, each with its zero, its sum from 0 and the closing status."""
        with tempfile.TemporaryDirectory() as folder:
            disk, _ = self.array_disk(folder, b" 0. \r\n 6. \r\n 7. \r\n 8. \r\n 9. \r\n 10. \r\n\x1a")
            first, _ = disk.process_command(bytes([0x20, 2, 0x22]))
            self.assertEqual(first, bytes.fromhex("00 30 2E 00") + bytes([(0x30 + 0x2E) & 255, 0]))
            for number in (b"6.", b"7.", b"8.", b"9.", b"10."):
                item = number + b"\x00"
                self.assertEqual(disk.process_command(b"\xff")[0], item + bytes([sum(item) & 255, 0]), number)
            self.assertEqual(disk.process_command(b"\x00"), (b"", False))
            disk.reset()

    def test_string_array_input_1f_answers_like_the_number_array_with_quotes_and_commas(self):
        """INPUT #n,A$(*): the same sequence as command 20; quotes keep a comma, a comma and a line end part the elements."""
        with tempfile.TemporaryDirectory() as folder:
            disk, logs = self.array_disk(folder, b'"A,B",C\r\nD\r\n\x1a')
            reply, capture = disk.process_command(bytes([0x1F, 2, 0x21]))
            self.assertEqual((reply, capture), (self.element_reply(b"A,B"), True))
            self.assertEqual(disk.process_command(b"\xff"), (b"C\x00" + bytes([ord("C"), 0]), True))
            self.assertEqual(disk.process_command(b"\xff"), (b"D\x00" + bytes([ord("D"), 0]), True))
            self.assertEqual(disk.process_command(b"\x00"), (b"", False))
            self.assertTrue(any("INPUT #2 (string array)" in line for line in logs), logs)
            disk.reset()

    def test_string_array_written_by_the_rom_has_no_quotes_and_the_comma_parts_the_elements(self):
        """STRARRAY.BAS on 13.12.2026: PRINT #2,A$(*) with A$(1)="A,B" sent 4F 4E 45 0D 0A 41 2C 42 0D 0A ... (no quotes),
        so INPUT #2,A$(*) reads ONE, A, B, THREE (the same on the real CE-140F and in Calc-U)."""
        with tempfile.TemporaryDirectory() as folder:
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x03, "STRARR.DAT", 2, 2))
            disk.process_command(bytes([0x15, 2, 0x17]))
            disk.process_command(bytes.fromhex("4F 4E 45 0D 0A 41 2C 42 0D 0A 54 48 52 45 45 0D 0A 46 4F 55 52 0D 0A 00 A1"))
            disk.process_command(bytes([0x04, 2, 6]))
            disk.process_command(self.disk_frame(0x03, "STRARR.DAT", 1, 2))
            reply, capture = disk.process_command(bytes([0x1F, 2, 0x21]))
            self.assertEqual((reply, capture), (self.element_reply(b"ONE"), True))
            for item in (b"A", b"B", b"THREE", b"FOUR"):
                got = disk.process_command(b"\xff")[0]
                self.assertEqual(got, item + b"\x00" + bytes([sum(item + b"\x00") & 255, 0]), item)
            disk.reset()

    def test_string_array_input_1f_with_nothing_left_is_answered_with_1e(self):
        with tempfile.TemporaryDirectory() as folder:
            disk, _ = self.array_disk(folder, b"A\r\n\x1a")
            self.assertEqual(disk.process_command(bytes([0x1F, 2, 0x21])), (self.element_reply(b"A"), True))
            self.assertEqual(disk.process_command(b"\x00"), (b"", False))
            self.assertEqual(disk.process_command(bytes([0x1F, 2, 0x21])), (bytes([0x1E]), False))      # nothing left now
            disk.reset()

    def test_array_input_ends_with_the_continuation_byte_zero_and_leaves_the_rest_unread(self):
        with tempfile.TemporaryDirectory() as folder:
            disk, logs = self.array_disk(folder, b" 0. \r\n 1. \r\n 2. \r\n")
            disk.process_command(bytes([0x20, 2, 0x22]))
            self.assertEqual(disk.process_command(b"\x00"), (b"", False))
            self.assertEqual(disk._handles[1].tell(), 6)                               # only the first element is read
            self.assertTrue(any("continuation byte 00" in line for line in logs), logs)
            reply, capture = disk.process_command(bytes([0x13, 2, 0x15]))              # the next command works normally
            self.assertEqual(reply, self.element_reply(b"1. ")[:-1] + b"\x00")    # a string: the leading space goes, the trailing one stays
            self.assertFalse(capture)
            disk.reset()

    def test_array_input_without_a_continuation_byte_is_answered_with_nothing(self):
        """The firmware reports an empty frame when the pocket computer sent nothing within 50 ms."""
        with tempfile.TemporaryDirectory() as folder:
            disk, logs = self.array_disk(folder, b" 0. \r\n 1. \r\n")
            disk.process_command(bytes([0x20, 2, 0x22]))
            self.assertEqual(disk.process_command(b""), (b"", False))
            self.assertTrue(any("no continuation byte" in line for line in logs), logs)
            reply, _ = disk.process_command(bytes([0x1D, 1, 0x1E]))                    # DSKF: the state is not stuck
            self.assertEqual(reply[0], 0)
            disk.reset()

    def test_array_input_with_nothing_left_in_the_file_is_answered_with_1e(self):
        with tempfile.TemporaryDirectory() as folder:
            disk, _ = self.array_disk(folder, b" 5. \r\n\x1a")
            self.assertEqual(disk.process_command(bytes([0x20, 2, 0x22])), (self.element_reply(b"5."), True))
            self.assertEqual(disk.process_command(b"\x00"), (b"", False))
            self.assertEqual(disk.process_command(bytes([0x20, 2, 0x22])), (bytes([0x1E]), False))      # nothing left now
            disk.reset()

    def test_array_input_of_an_empty_file_gives_one_empty_element_first(self):
        """Rule 11 of the Calc-U documentation: directly after OPEN even an empty file has an item, an empty one."""
        with tempfile.TemporaryDirectory() as folder:
            disk, _ = self.array_disk(folder, b"\x1a")
            self.assertEqual(disk.process_command(bytes([0x20, 2, 0x22])), (self.element_reply(b""), True))
            disk.reset()

    def test_array_input_of_a_file_that_is_not_open_is_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            disk = CE140F()
            disk.directory = folder
            self.assertEqual(disk.process_command(bytes([0x20, 5, 0x25])), (b"\x10", False))

    def test_loc_reply_is_16_bit_little_endian(self):
        """LOC(n) of a file that is read is a record number from 1; record 300 is 2C 01 with the checksum 2D, the value stops at 65535."""
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "BIG.DAT").write_bytes(b"A")
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x03, "BIG.DAT", 1, 2))
            handle = disk._handle_for(2, writing=None)[0]
            handle.seek(299 * 256)
            self.assertEqual(disk.process_command(bytes([0x1C, 2, 0x1E]))[0], bytes([0, 0x2C, 0x01, 0x2D]))
            handle.seek(70000 * 256)
            self.assertEqual(disk.process_command(bytes([0x1C, 2, 0x1E]))[0], bytes([0, 0xFF, 0xFF, 0xFE]))
            disk.reset()

    def test_loc_follows_the_measurement_on_the_real_ce140f(self):
        """LOCMEAS on a PC-1403H with a CE-140F (20 December 2026): after OPEN for OUTPUT 0, after writing N bytes N // 256;
        after OPEN for INPUT 1, after reading all of the file N // 256 + 1 (the sizes 0, 80, 254, 256, 258, 512 and 1000)."""
        written = {0: 0, 80: 0, 254: 0, 256: 1, 258: 1, 512: 2, 1000: 3}
        at_the_end = {0: 1, 80: 1, 254: 1, 256: 2, 258: 2, 512: 3, 1000: 4}
        for size in written:
            with self.subTest(size=size), tempfile.TemporaryDirectory() as folder:
                disk = CE140F()
                disk.directory = folder
                loc = bytes([0x1C, 2, 0x1E])

                def value():
                    reply = disk.process_command(loc)[0]
                    return reply[1] + 256 * reply[2]

                disk.process_command(self.disk_frame(0x03, "LOCM.DAT", 2, 2))                  # OPEN FOR OUTPUT AS #2
                self.assertEqual(value(), 0)
                disk._handle_for(2, writing=None)[0].write(b"x" * size)
                self.assertEqual(value(), written[size])
                disk.process_command(bytes([0x04, 2, 0x06]))                                   # CLOSE #2
                disk.process_command(self.disk_frame(0x03, "LOCM.DAT", 1, 2))                  # OPEN FOR INPUT AS #2
                self.assertEqual(value(), 1)
                disk._handle_for(2, writing=None)[0].seek(size)
                self.assertEqual(value(), at_the_end[size])
                disk.reset()

    def test_loc_tries_the_next_reply_format_after_a_rejected_reply(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "DATA.DAT").write_bytes(b"ONE\r\n")
            logs = []
            disk = CE140F(logs.append)
            disk.directory = folder
            disk.process_command(self.disk_frame(0x03, "DATA.DAT", 1, 2))
            disk.process_command(bytes([0x13, 2, 0x15]))                      # one line read: sector 1
            first = disk.process_command(bytes([0x1C, 2, 0x1E]))[0]
            self.assertEqual(first, bytes([0, 1, 0, 1]))                      # format 1: low byte, high byte
            disk.reply_rejected()                                             # the firmware said "accepted only 3 of 4"
            second = disk.process_command(bytes([0x1C, 2, 0x1E]))[0]
            self.assertEqual(second, bytes([0, 0, 1, 1]))                     # format 2: the fallback
            self.assertTrue(any("reply format 2" in line for line in logs), logs)
            disk.process_command(bytes([0x1A, 2, 0x1C]))
            disk.reply_rejected()                                             # only LOC changes its format
            self.assertEqual(disk.loc_format, 1)
            disk.loc_auto = False                                             # a fixed format stays
            disk.process_command(bytes([0x1C, 2, 0x1E]))
            disk.reply_rejected()
            self.assertEqual(disk.loc_format, 1)
            disk.reset()

    def test_init_is_refused_with_a_message(self):
        logs = []
        disk = CE140F(logs.append)
        self.assertEqual(disk.process_command(bytes([0x08, 1, 9]))[0], b"\x10")
        self.assertTrue(any("INIT is not supported" in line for line in logs))

    def test_an_error_report_while_idle_does_not_disconnect(self):
        go, finished = threading.Event(), threading.Event()

        def script(peer):
            peer.connect()
            go.wait(10)
            peer.write([NAK, 1])                 # error code 1 is also the value of SOH
            peer.write([SOH, 4, 0x41])
            finished.wait(10)

        self.make_driver(script)
        go.set()
        events = []
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and ("print", "A") not in events:
            try:
                events.append(self.events.get(timeout=.1))
            except queue.Empty:
                pass
        finished.set()
        self.assertIn(("print", "A"), events)
        self.assertTrue(any(kind == "log" and "failed (timeout, error 1)" in text for kind, text in events), events)
        self.assertFalse(any(kind == "error" for kind, _ in events), events)

    def set_frame(self, name, attribute):
        data = bytes([0x0C]) + b"X:" + f"{name.split('.')[0]:<8}.{name.split('.')[1]:<3}".encode() + bytes([0, attribute])
        return data + bytes([sum(data) & 255])

    def test_set_protects_a_file_until_it_is_released(self):
        """SET "X:FILE","P" arrives as 0C X : name 00 01 checksum (seen on a PC-1403)."""
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "KEEP.BAS"
            target.write_bytes(b"10 PRINT\r")
            disk = CE140F()
            disk.directory = folder
            self.assertEqual(disk.process_command(self.set_frame("KEEP.BAS", 1))[0], b"\x00")
            self.assertFalse(target.stat().st_mode & 0o222)                       # read-only now
            self.assertEqual(disk.process_command(self.disk_frame(0x10, "KEEP.BAS"))[0], b"\x10")   # SAVE refused
            self.assertEqual(disk.process_command(self.disk_frame(0x03, "KEEP.BAS", 2, 2))[0], b"\x10")
            self.assertEqual(disk.process_command(self.disk_frame(0x0A, "KEEP.BAS"))[0], b"\x10")    # KILL refused
            self.assertEqual(target.read_bytes(), b"10 PRINT\r")                  # nothing was lost
            self.assertEqual(disk.process_command(self.disk_frame(0x0E, "KEEP.BAS"))[0][0:1], b"\x00")  # LOAD works
            disk.reset()
            self.assertEqual(disk.process_command(self.set_frame("KEEP.BAS", 0))[0], b"\x00")   # released
            self.assertTrue(target.stat().st_mode & 0o200)
            self.assertEqual(disk.process_command(self.disk_frame(0x0A, "KEEP.BAS"))[0], b"\x00")
            self.assertFalse(target.exists())
            self.assertEqual(disk.process_command(self.set_frame("KEEP.BAS", 1))[0], b"\x10")   # no such file

    def test_status_byte_for_a_missing_file_can_be_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            disk = CE140F()
            disk.directory = folder
            frame = self.disk_frame(0x0E, "NONE.BAS")
            self.assertEqual(disk.process_command(frame)[0], b"\x10")
            disk.not_found_status = 8
            self.assertEqual(disk.process_command(frame)[0], b"\x08")

    def test_driver_reports_how_many_reply_bytes_the_pocket_computer_took(self):
        go, finished = threading.Event(), threading.Event()

        def script(peer):
            peer.connect()
            go.wait(10)
            peer.write([SOH, 8, STX, 0x1A, 2, 0x1C, ETX])           # EOF(#2) of a file that is not open
            peer.expect(bytes([SOH, 8, 0, 1, 0]))
            peer.write([ACK])
            peer.expect(bytes([0x10]))
            peer.write([ACK])
            peer.write([NAK, 1, SOH, 9, 8, 0])                     # the pocket computer took 0 bytes
            finished.wait(10)

        self.make_driver(script)
        go.set()
        logs = []
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not any("accepted only" in text for text in logs):
            try:
                kind, data = self.events.get(timeout=.1)
            except queue.Empty:
                continue
            if kind == "log":
                logs.append(data)
        finished.set()
        self.assertIn("Arduino: the pocket computer accepted only 0 of 1 bytes of the disk reply", logs)

    def test_disk_refuses_paths_and_reports_missing_files(self):
        with tempfile.TemporaryDirectory() as parent:
            folder = Path(parent) / "disk"
            folder.mkdir()
            (Path(parent) / "SECRET.TXT").write_bytes(b"secret")
            disk = CE140F()
            disk.directory = str(folder)
            for bad in ("..", "SECRET.TXT", "NONE.TXT"):
                frame = bytes([0x0E, 0, 0]) + f"{bad:<12}".encode()
                self.assertEqual(disk.process_command(frame + b"\x00")[0], b"\x10", bad)
            frame = bytes([0x10, 0, 0]) + b"../ESC.TXT  " + b"\x00"          # SAVE outside the folder
            self.assertEqual(disk.process_command(frame)[0], b"\x10")
            self.assertFalse((Path(parent) / "ESC.TXT").exists())

    def test_disk_kill_deletes_and_save_replaces_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "OLD.TXT").write_bytes(b"a long old content")
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x10, "OLD.TXT"))            # SAVE opens for writing
            disk.process_command(bytes([0x16, 0x16]))
            disk.process_command(bytes([0x41, 0x0D, 0x4E]))                  # "A\r" + checksum
            disk.process_command(bytes([0x16, 0x16]))
            disk.process_command(bytes([0x1A, 0x1A]))                         # end of the file
            self.assertEqual((Path(folder) / "OLD.TXT").read_bytes(), b"A\r")
            self.assertEqual(disk.process_command(self.disk_frame(0x0A, "OLD.TXT"))[0], b"\x00")
            self.assertFalse((Path(folder) / "OLD.TXT").exists())
            self.assertEqual(disk.process_command(self.disk_frame(0x0A, "OLD.TXT"))[0], b"\x10")

    def test_machine_code_file_survives_save_m_and_load_m_byte_for_byte(self):
        """MON.BIN of the maintainer (13.12.2026): header FF 20 00 00 10 50 01 00 00 F1 00 78 F1 00 00 0F, 336 data bytes.
        SAVE M "MONX.BIN" gave a file identical to MON.BIN on the real PC-1403H. 1A and FF inside the data do not end the file."""
        header = bytes.fromhex("ff20 0000 10 5001 0000f1 0078f1 00000f".replace(" ", ""))
        payload = bytes((i * 7 + 3) & 255 for i in range(336))
        payload = payload[:20] + b"\x1a\xff\x1a" + payload[23:]
        content = header + payload
        self.assertEqual(len(content), 352)
        with tempfile.TemporaryDirectory() as folder:
            disk = CE140F()
            disk.directory = folder
            disk.process_command(self.disk_frame(0x10, "MONX.BIN"))                       # SAVE M opens for writing
            size = bytes([len(content) & 255, len(content) >> 8, 0])
            self.assertEqual(disk.process_command(bytes([0x11, 0]) + size + bytes([sum(size) + 0x11 & 255]))[1], True)
            for offset in range(0, len(content), 256):
                block = content[offset:offset + 256]
                disk.process_command(block + bytes([sum(block) & 255]))
            self.assertEqual((Path(folder) / "MONX.BIN").read_bytes(), content)           # no 1A is appended
            disk.process_command(self.disk_frame(0x0E, "MONX.BIN"))                       # LOAD M opens for reading
            reply = disk.process_command(bytes([0x0F, 0x0F]))[0]
            self.assertEqual(reply[0], 0)
            read = bytearray()
            position = 1
            while position < len(reply) - 1:
                block = reply[position:position + min(256, len(content) - len(read))]
                read += block
                position += len(block)
                self.assertEqual(reply[position], sum(block) & 255)
                position += 1
            self.assertEqual(bytes(read), content)
            self.assertEqual(reply[-1], 0)
            disk.reset()

    def test_machine_code_headers_equal_the_files_of_the_real_pc_1403(self):
        """MON.BIN (load &F100, start &F178, 336 bytes) and MCT-A (load &F200, no start, 16 bytes) of the maintainer."""
        import machinecode
        self.assertEqual(machinecode.build_header(0x150, 0xF100, 0xF178),
                         bytes.fromhex("ff20 0000 10 5001 0000f1 0078f1 00000f".replace(" ", "")))
        data = bytes(i * 16 + 1 for i in range(16))
        content = machinecode.make_machine_code_file(data, 0xF200)
        self.assertEqual(content[:16], bytes.fromhex("ff20 0000 1010 0000 00f2 0000 0000 000f".replace(" ", "")))
        self.assertEqual(content[16:], data)
        info = machinecode.parse_header(content)
        self.assertEqual((info["kind"], info["length"], info["load"], info["entry"]), ("machine code", 16, 0xF200, None))
        self.assertEqual(machinecode.describe(info), "machine code, 16 bytes at &F200 to &F20F, no start address")
        self.assertIsNone(machinecode.parse_header(data))                              # a raw file has no header
        self.assertEqual(machinecode.parse_header(bytes.fromhex("ff20 0000 21 00 00 00 00 00 00 00 00 00 00 0f".replace(" ", "")) + b"\xff\x00\x0a")["kind"], "BASIC")

    def test_machine_code_input_is_checked(self):
        import machinecode
        for text, value in (("F100", 0xF100), ("&f100", 0xF100), ("0xF100", 0xF100), ("$F100", 0xF100), ("0", 0), ("", None)):
            self.assertEqual(machinecode.parse_address(text), value, text)
        for text in ("F1000", "G1", "&", "-1"):
            with self.assertRaises(ValueError, msg=text):
                machinecode.parse_address(text)
        with self.assertRaises(ValueError):
            machinecode.make_machine_code_file(b"", 0xF100)                           # empty
        with self.assertRaises(ValueError):
            machinecode.make_machine_code_file(b"x" * 10, None)                       # no load address
        with self.assertRaises(ValueError):
            machinecode.make_machine_code_file(b"x" * 20, 0xFFF0)                     # ends behind &FFFF
        self.assertEqual(len(machinecode.make_machine_code_file(b"x" * 16, 0xFFF0)), 32)   # ends exactly at &FFFF
        self.assertIsNone(machinecode.name_problem("MCT-A"))
        self.assertIsNone(machinecode.name_problem("MONITOR.BIN"))
        for bad in ("TOOLONGNAME.BIN", "A.LONG", "A B.BIN", ".BIN", ""):
            self.assertIsNotNone(machinecode.name_problem(bad), bad)
        self.assertEqual(machinecode.suggest_name("/x/my monitor program.bin"), "MYMONITO.BIN")
        self.assertEqual(machinecode.suggest_name("/x/!!!.bin"), "PROGRAM.BIN")

    def test_app_adds_the_header_to_a_raw_machine_code_file_in_the_disk_folder(self):
        app = self.make_app()
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as other:
            raw = Path(other) / "mon.bin"
            data = bytes((i * 3) & 255 for i in range(40))
            raw.write_bytes(data)
            with self.assertRaises(ValueError):
                app.create_machine_code_file(str(raw), "F100", "", "MON.BIN")         # no disk folder yet
            app.set_disk_folder(folder)
            path = app.create_machine_code_file(str(raw), "&F100", "F108", "MON.BIN")
            self.assertEqual(path, Path(folder) / "MON.BIN")
            expected = bytes.fromhex("ff20 0000 10 2800 0000f1 0008f1 00000f".replace(" ", "")) + data
            self.assertEqual(path.read_bytes(), expected)
            self.assertIn("LOAD M\"MON.BIN\"", app.output.get("1.0", "end"))
            for bad in (("", "F100", "", "MON.BIN"), (str(raw), "", "", "MON.BIN"), (str(raw), "F100", "ZZ", "MON.BIN"),
                        (str(raw), "F100", "", "WAY-TOO-LONG.BIN"), (str(Path(other) / "missing"), "F100", "", "X.BIN")):
                with self.assertRaises(ValueError, msg=str(bad)):
                    app.create_machine_code_file(*bad)
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ["MON.BIN"])
            # an existing file is replaced only if the user agrees, ignoring the case of the name
            (Path(folder) / "MON.BIN").rename(Path(folder) / "mon.bin")
            self.assertIsNone(app.create_machine_code_file(str(raw), "F200", "", "MON.BIN", confirm_overwrite=lambda target: False))
            self.assertEqual((Path(folder) / "mon.bin").read_bytes(), expected)
            replaced = app.create_machine_code_file(str(raw), "F200", "", "MON.BIN", confirm_overwrite=lambda target: True)
            self.assertEqual(replaced, Path(folder) / "mon.bin")
            self.assertEqual(replaced.read_bytes()[7:10], bytes([0, 0x00, 0xF2]))
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ["mon.bin"])

    def test_app_copies_a_file_that_already_has_a_header_unchanged(self):
        app = self.make_app()
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as other:
            import machinecode
            content = machinecode.make_machine_code_file(b"\x1a\xff" * 8, 0xF100, 0xF104)
            source = Path(other) / "ready.bin"
            source.write_bytes(content)
            app.set_disk_folder(folder)
            path = app.create_machine_code_file(str(source), "", "", "READY.BIN")      # the load address is not needed
            self.assertEqual(path.read_bytes(), content)

    def test_machine_code_window_opens_and_closes(self):
        app = self.make_app()
        with tempfile.TemporaryDirectory() as folder:
            with patch("app.messagebox.showinfo") as info:
                self.assertIsNone(app.machine_code_dialog())                          # no disk folder: a hint, no window
                info.assert_called_once()
            app.set_disk_folder(folder)
            window = app.machine_code_dialog()
            app.root.update()
            self.assertEqual(window.title(), "Binary file for LOAD M")
            window.destroy()

    def test_machine_code_cassette_is_split_into_data_and_addresses(self):
        data, name, start, end = decode_machine_code(RECEIVED_CSAVE_M_TAP)
        self.assertEqual((data, name, start, end), (bytes(range(1, 256, 16)), "", 0xF200, 0xF20F))
        data, name, start, end = decode_machine_code(MACHINE_CODE_TAP)
        self.assertEqual((data, name, start, end), (bytes(range(0x10, 0x38)), "", 0x2000, 0x2027))
        self.assertEqual(describe_received_machine_code("", 0xF200, 0xF20F, 16), "Machine code (no name): 0xF200-0xF20F, 16 bytes")
        self.assertEqual(describe_received_machine_code("MON", 0x2000, 0x2027, 40), "Machine code MON: 0x2000-0x2027, 40 bytes")
        self.assertEqual(describe_received_machine_code("", None, None, 7), "Machine code (no name): 7 bytes")
        with self.assertRaises(ValueError):
            decode_machine_code(bytes([0x70]) + bytes(30))                                  # a BASIC cassette

    def test_machine_code_tape_is_made_from_a_raw_file_or_from_a_file_of_the_disk(self):
        import machinecode
        app = self.make_app()
        data = bytes(range(1, 256, 16))
        with tempfile.TemporaryDirectory() as folder:
            raw = Path(folder) / "mctest.bin"
            raw.write_bytes(data)
            tape = app.machine_code_tape(str(raw), "&F200")
            self.assertEqual(tape[0], 0x76)
            self.assertEqual(len(tape), 19 + len(data) + 3)
            self.assertEqual(decode_machine_code(tape), (data, "", 0xF200, 0xF20F))
            self.assertEqual(tape, encode_machine_code(data, 0xF200))
            self.assertEqual(tape, RECEIVED_CSAVE_M_TAP)       # byte for byte what the real PC-1403H wrote for CSAVE M
            # a file of the disk emulation: its 16 byte header is dropped, its load address is used unless one is entered
            disk = Path(folder) / "MCTEST.BIN"
            disk.write_bytes(machinecode.make_machine_code_file(data, 0xF200, 0xF204))
            self.assertEqual(app.machine_code_tape(str(disk), ""), tape)
            self.assertEqual(decode_machine_code(app.machine_code_tape(str(disk), "F300"))[2:], (0xF300, 0xF30F))
            # what is refused, in words
            basic = Path(folder) / "PROG.BIN"
            basic.write_bytes(bytes([0xFF, 0x20, 0, 0, 0x21]) + bytes(10) + bytes([0x0F]) + b"\x00" * 8)
            short = Path(folder) / "SHORT.BIN"
            short.write_bytes(disk.read_bytes()[:-4])
            empty = Path(folder) / "EMPTY.BIN"
            empty.write_bytes(b"")
            for source, address in (("", "F200"), (str(raw), ""), (str(raw), "ZZ"), (str(raw), "FFF8"), (str(basic), "F200"),
                                    (str(short), ""), (str(empty), "F200"), (str(Path(folder) / "missing.bin"), "F200")):
                with self.assertRaises(ValueError, msg=f"{source} {address}"):
                    app.machine_code_tape(source, address)

    def test_machine_code_source_info(self):
        import machinecode
        app = self.make_app()
        with tempfile.TemporaryDirectory() as folder:
            raw = Path(folder) / "a.bin"
            raw.write_bytes(bytes(40))
            self.assertEqual(app.machine_code_source_info(str(raw), "&2000"), "40 bytes of raw data, at &2000 to &2027.")
            self.assertEqual(app.machine_code_source_info(str(raw), ""), "40 bytes of raw data.")
            disk = Path(folder) / "B.BIN"
            disk.write_bytes(machinecode.make_machine_code_file(bytes(16), 0xF200))
            self.assertIn("machine code, 16 bytes at &F200 to &F20F", app.machine_code_source_info(str(disk), ""))
            self.assertNotIn("CALL", app.machine_code_source_info(str(disk), ""))             # no start address, no hint
            monitor = Path(folder) / "MON.BIN"
            monitor.write_bytes(machinecode.make_machine_code_file(bytes(336), 0xF100, 0xF178))
            text = app.machine_code_source_info(str(monitor), "")
            self.assertIn("336 bytes at &F100 to &F24F, start &F178", text)
            self.assertIn("A cassette has no start address: after loading, start the program with CALL &F178.", text)
            self.assertIn("Cannot read", app.machine_code_source_info(str(Path(folder) / "none.bin"), ""))

    def test_received_machine_code_is_saved_next_to_the_tap_as_bin_with_the_ce_140f_header(self):
        app = self.make_app()
        with tempfile.TemporaryDirectory() as folder:
            tap = Path(folder) / "PROGRAM.tap"
            binary = Path(folder) / "PROGRAM.bin"
            with patch("app.filedialog.asksaveasfilename", return_value=str(tap)):
                app.save_received(RECEIVED_CSAVE_M_TAP)
            self.assertEqual(tap.read_bytes(), RECEIVED_CSAVE_M_TAP)
            self.assertEqual(binary.read_bytes(), SAVED_M_FILE)            # as the real SAVE M wrote it: header, then the data
            self.assertFalse((Path(folder) / "PROGRAM.bas").exists())
            log = app.output.get("1.0", "end")
            self.assertIn("Machine code (no name): 0xF200-0xF20F, 16 bytes", log)
            self.assertIn("Machine code saved:", log)
            self.assertIn("machine code, 16 bytes at &F200 to &F20F, no start address", log)
            self.assertNotIn("The BASIC source could not be created", log)
            # and it can go back to the pocket computer: Send .bin makes exactly the cassette that the Sharp wrote
            self.assertEqual(app.machine_code_tape(str(binary), ""), RECEIVED_CSAVE_M_TAP)
            # an existing .bin is replaced only if the user agrees
            binary.write_bytes(b"old")
            with patch("app.filedialog.asksaveasfilename", return_value=str(tap)), \
                    patch("app.messagebox.askyesno", return_value=False) as ask:
                app.save_received(RECEIVED_CSAVE_M_TAP)
            ask.assert_called_once()
            self.assertEqual(binary.read_bytes(), b"old")
            with patch("app.filedialog.asksaveasfilename", return_value=str(tap)), \
                    patch("app.messagebox.askyesno", return_value=True):
                app.save_received(RECEIVED_CSAVE_M_TAP)
            self.assertEqual(binary.read_bytes(), SAVED_M_FILE)

    def test_old_series_machine_code_is_split_and_saved_as_bin(self):
        # CSAVE M "RSV";&B800,&B82F on a real PC-1251 (regression test of 22 December 2026): type 0x26, name block and address block
        tap = bytes.fromhex("26 00 00 00 00 66 36 26 5F 31 00 00 00 06 8B 00 00 F2 2A F4 B0 1E F1 B7 ED B6 E3 8C B6 F6 B6 1E"
                            " EC B7 1E E1 1C B7 5D 12 F3 B6 5D 12 00 7B 00 00 00 00 00 00 00 00 7B 00 00 00 00 00 00 00 00 7B"
                            " 00 00 00 00 00 00 00 00 7B F0")
        data, name, start, end = decode_machine_code(tap, "1251")
        self.assertEqual((len(data), name, start, end), (48, "RSV", 0xB800, 0xB82F))
        self.assertEqual(data[:8], bytes.fromhex("F4 B0 1E F1 B7 ED B6 E3"))
        self.assertEqual(tape_name(tap), "RSV")                            # the old series write the name in their own character codes
        self.assertEqual(suggested_tap_name(tap), "RSV.tap")
        app = self.make_app()
        app.model.set("PC-1245/51")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "RSV.tap"
            with patch("app.filedialog.asksaveasfilename", return_value=str(path)):
                app.save_received(tap)
            self.assertEqual(path.read_bytes(), tap)
            saved = path.with_suffix(".bin").read_bytes()
            self.assertEqual(saved[16:], data)
            self.assertIn("Machine code RSV: 0xB800-0xB82F, 48 bytes", app.output.get("1.0", "end"))
            # and back: the same name, address and data give a cassette of the same type
            again = encode_machine_code(data, 0xB800, "1251", "RSV")
            self.assertEqual(again[0], 0x26)
            self.assertEqual(decode_machine_code(again, "1251"), (data, "RSV", 0xB800, 0xB82F))
            for name in ("A", "AB", "ABC1", "X-Y", "A B", "ABCDEFG", "1251"):
                tape = encode_machine_code(data, 0xB800, "1251", name)
                self.assertEqual(tape_name(tape), name, name)
                self.assertEqual(decode_machine_code(tape, "1251")[1], name)
            self.assertEqual(tape_name(encode_machine_code(data, 0xB800, "1251")), "")       # no name

    def test_a_name_in_a_tap_is_already_the_data_stream(self):
        self.assertEqual(decode_machine_code(NAMED_MC_TAP), (bytes(range(1, 256, 16)), "AB", 0xF200, 0xF20F))
        self.assertEqual(decode_basic(NAMED_BASIC_TAP), '10 PRINT "HI"\n20 END \n')
        self.assertEqual(NAMED_MC_TAP[1:8], bytes.fromhex("00 00 00 00 00 24 14"))        # "AB" reversed, nibbles swapped
        # swapping it once more garbles the name: that is what the app did until 16 December 2026
        self.assertNotEqual(decode_machine_code(swapped_header(NAMED_MC_TAP))[1], "AB")
        # byte 9 is the sum of the nibbles of bytes 1 to 8 (without a name 5+15 = 0x14, with AB 0x1F); swapping nibbles keeps it
        for tape in (NAMED_BASIC_TAP, NAMED_MC_TAP, RECEIVED_CSAVE_M_TAP, swapped_header(NAMED_MC_TAP)):
            self.assertEqual(tape[9], sum(value // 16 + value % 16 for value in tape[1:9]))

    def test_the_version_is_shown_and_reported_by_the_command_line(self):
        self.assertRegex(VERSION, r"^\d+\.\d+\.\d+$")
        self.assertEqual(VERSION.split(".")[0], "27")             # the year of the publication, 2027
        result = subprocess.run([sys.executable, str(LINUX / "app.py"), "--version"], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), f"SharpManager Reloaded {VERSION} (package {PACKAGE_STATE})")
        changelog = (LINUX.parent / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"## {VERSION}", changelog)                 # every version is described in the change log

    def test_the_log_starts_with_the_package_state(self):
        app = self.make_app()
        self.assertIn(("log", f"SharpManager Reloaded {VERSION}, package {PACKAGE_STATE}"), list(app.events.queue))

    def test_the_old_test_switch_of_the_name_swap_is_dropped_from_the_settings(self):
        Path(os.environ["SHARPMANAGER_CONFIG"]).write_text(json.dumps({"tape_swap_name": True}), encoding="utf-8")
        app = self.make_app()
        self.assertNotIn("tape_swap_name", app.settings)

    def test_the_package_state_is_a_date_and_a_number(self):
        self.assertRegex(PACKAGE_STATE, r"^\d{4}-\d{2}-\d{2}_\d{2}$")

    def test_tape_name_reads_the_name_the_way_the_sharp_writes_it(self):
        for tape in (NAMED_BASIC_TAP, NAMED_MC_TAP, REAL_NAMED_BASIC_TAP):
            self.assertEqual(tape_name(tape), "AB")                        # reversed and nibble-swapped: 24 14
        self.assertEqual(tape_name(RECEIVED_CSAVE_M_TAP), "")              # no name
        self.assertEqual(tape_name(b""), "")
        self.assertEqual(tape_name(bytes([0x76])), "")
        self.assertEqual(tape_name(bytes([0x01]) + NAMED_BASIC_TAP[1:]), "")   # another type, another header
        self.assertIn("XIAN WAS HERE", decode_basic(REAL_NAMED_BASIC_TAP))     # the name does not disturb the program

    def test_program_names_are_checked(self):
        for name, expected in (("AB", "AB"), (" AB ", "AB"), ("", ""), ("   ", ""), ("ab c", "ab c"), ("ABCDEFG", "ABCDEFG")):
            self.assertEqual(check_name(name), expected)
        for name in ("ABCDEFGH", "\u00c4B", "A\tB"):
            with self.assertRaises(ValueError, msg=name):
                check_name(name)

    def test_old_series_names_are_capitals_and_signs_of_the_old_keyboard(self):
        self.assertEqual(check_name("ab", "1251"), "AB")
        self.assertEqual(check_name("a b-1", "1251"), "A B-1")
        self.assertEqual(check_name("ab", "1403"), "ab")                        # other models keep the case
        for name in ("A_B", "A{B", "A~"):
            with self.assertRaises(ValueError, msg=name):
                check_name(name, "1251")
        data = bytes(range(1, 49))
        self.assertEqual(tape_name(encode_machine_code(data, 0xB800, "1251", "rsv")), "RSV")
        with self.assertRaises(ValueError):
            encode_machine_code(data, 0xB800, "1251", "A_B")                  # no silent space
        app = self.make_app()
        app.model.set("PC-1245/51")
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "code.bin"
            source.write_bytes(data)
            self.assertEqual(tape_name(app.machine_code_tape(str(source), "B800", "rsv")), "RSV")

    def test_send_bas_explains_files_that_are_not_text(self):
        from app import encode_basic_e
        # A file that a pocket computer saved itself (first byte FF) gave "'utf-8' codec can't decode byte 0xff" (31 December 2026).
        with tempfile.TemporaryDirectory() as folder:
            cases = {"SAVED.BAS": (b"\xff\x20\x00\x00\x21" + bytes(20), "pure ASCII text is expected"),
                     "UTF16.BAS": ("10 PRINT 1\n".encode("utf-16"), "UTF-16"),
                     "ODD.BAS": (b"10 PRINT \"\xe4\"\n", "byte 0xE4 at position 10")}
            for name, (data, expected) in cases.items():
                path = Path(folder) / name
                path.write_bytes(data)
                for function in (lambda p: encode_basic(p, "1403"), lambda p: encode_basic_e(p, "E500")):
                    with self.assertRaises(ValueError) as caught:
                        function(path)
                    self.assertIn(expected, str(caught.exception))
                    self.assertIn(name, str(caught.exception))
                    self.assertNotIn("codec", str(caught.exception))

    def test_program_names_survive_the_pocket_tools(self):
        data = bytes(range(1, 256, 16))
        source = LINUX.parent / "examples/basic/BONJOUR.bas"
        unnamed = encode_basic(source, "1403")
        for name in ("AB", "ab", "A B", "A.B", "A-1", "ABCDEFG"):
            machine_code = encode_machine_code(data, 0xF200, name=name)
            self.assertEqual(tape_name(machine_code), name)
            self.assertEqual(decode_machine_code(machine_code), (data, name, 0xF200, 0xF20F))
            basic = encode_basic(source, "1403", name)
            self.assertEqual(tape_name(basic), name)
            self.assertEqual(decode_basic(basic), decode_basic(unnamed))      # the program itself is the same
        self.assertEqual(tape_name(unnamed), "")
        self.assertEqual(encode_machine_code(data, 0xF200, name=" AB "), encode_machine_code(data, 0xF200, name="AB"))
        with self.assertRaises(ValueError):
            encode_machine_code(data, 0xF200, name="ABCDEFGH")                # no silent cut to 7 characters

    def test_received_basic_shows_its_program_name(self):
        app = self.make_app()
        with tempfile.TemporaryDirectory() as folder:
            tap = Path(folder) / "PROGRAM.tap"
            with patch("app.filedialog.asksaveasfilename", return_value=str(tap)):
                app.save_received(REAL_NAMED_BASIC_TAP)
            self.assertEqual(tap.read_bytes(), REAL_NAMED_BASIC_TAP)
            log = app.output.get("1.0", "end")
            self.assertIn("Program name: AB\n", log)
            self.assertIn("BASIC saved:", log)
            other = Path(folder) / "OTHER.tap"
            with patch("app.filedialog.asksaveasfilename", return_value=str(other)):
                app.save_received(encode_basic(LINUX.parent / "examples/basic/BONJOUR.bas", "1403"))
            self.assertEqual(app.output.get("1.0", "end").count("Program name:"), 1)       # none for a tape without a name

    def test_save_dialog_proposes_the_program_name(self):
        app = self.make_app()
        self.assertEqual(suggested_tap_name(REAL_NAMED_BASIC_TAP), "AB.tap")                 # BASIC with a name
        self.assertEqual(suggested_tap_name(encode_machine_code(bytes(16), 0xF200, name="AB")), "AB.tap")   # machine code too
        self.assertEqual(suggested_tap_name(encode_basic(LINUX.parent / "examples/basic/BONJOUR.bas", "1403")), "PROGRAM.tap")
        self.assertEqual(suggested_tap_name(RECEIVED_CSAVE_M_TAP), "PROGRAM.tap")             # CSAVE M without a name
        self.assertEqual(suggested_tap_name(b""), "PROGRAM.tap")
        self.assertEqual(suggested_tap_name(encode_basic(LINUX.parent / "examples/basic/BONJOUR.bas", "1403", "A/B:C")), "ABC.tap")
        self.assertEqual(suggested_tap_name(encode_basic(LINUX.parent / "examples/basic/BONJOUR.bas", "1403", "..")), "PROGRAM.tap")
        with patch("app.filedialog.asksaveasfilename", return_value="") as saver:
            app.save_received(REAL_NAMED_BASIC_TAP)
        self.assertEqual(saver.call_args.kwargs["initialfile"], "AB.tap")

    def test_locmeas_example_converts_to_a_tape_and_back(self):
        """The measuring program for LOC, LOF and EOF (docs/LOCMEAS-INSTRUCTIONS.md) is accepted by the tools and keeps its 26 lines."""
        text = decode_basic(encode_basic(LINUX / "examples" / "LOCMEAS.BAS", "1403"))
        lines = [line for line in text.splitlines() if line.strip()]
        self.assertEqual(len(lines), 26)
        for statement in ("LOC (2)", "LOF (2)", "EOF (2)", 'OPEN "X:LOCM.DAT" FOR OUTPUT AS #2', "DATA 0,3,80,254,256,258,512,1000"):
            self.assertIn(statement, text)

    def test_send_bas_asks_for_an_optional_program_name(self):
        app = self.make_app()
        app.set_connected(True)
        source = LINUX.parent / "examples/basic/BONJOUR.bas"
        sent = []

        def convert(name):
            return encode_basic(source, "1403", name)

        with patch.object(app, "start", side_effect=lambda *args: sent.append(args)), \
                patch("app.messagebox.showerror") as error:
            def name_it():
                app.program_name_dialog.name.set("ABCDEFGH")         # too long: refused, the window stays
                app.program_name_dialog.ok()
                app.program_name_dialog.name.set(" AB ")
                app.program_name_dialog.ok()

            app.root.after(200, name_it)
            app.confirm_send(convert, with_name=True)
            error.assert_called_once()
            self.assertEqual(len(sent), 1)
            self.assertEqual((sent[0][0], tape_name(sent[0][1])), ("send", "AB"))
            app.root.after(200, lambda: app.program_name_dialog.ok())          # no name: as before
            app.confirm_send(convert, with_name=True)
            self.assertEqual(sent[1][1], encode_basic(source, "1403"))
            app.root.after(200, lambda: app.program_name_dialog.cancel())      # cancel: nothing is sent
            app.confirm_send(convert, with_name=True)
            self.assertEqual(len(sent), 2)

    def test_the_machine_code_window_sends_with_a_program_name(self):
        app = self.make_app()
        app.set_connected(True)
        with tempfile.TemporaryDirectory() as folder:
            raw = Path(folder) / "mctest.bin"
            raw.write_bytes(bytes(range(1, 256, 16)))
            window = app.send_machine_code()
            labels = [widget.cget("text") for widget in window.winfo_children()[0].winfo_children() if widget.winfo_class() == "TLabel"]
            self.assertIn("Program name (optional)", labels)
            fields = window.fields
            fields["source"].set(str(raw))
            fields["load"].set("F200")
            fields["name"].set("AB")
            sent = []
            with patch.object(app, "confirm_send", side_effect=lambda get_bytes, command="CLOAD", **_: sent.append((get_bytes(), command))):
                fields["send"]()
            self.assertEqual(sent[0][1], 'CLOAD M "AB"')
            self.assertEqual(decode_machine_code(sent[0][0]), (bytes(range(1, 256, 16)), "AB", 0xF200, 0xF20F))
            # without a name the tape is exactly what the Sharp wrote for CSAVE M, and the command is the plain one
            window = app.send_machine_code()
            window.fields["source"].set(str(raw))
            window.fields["load"].set("F200")
            with patch.object(app, "confirm_send", side_effect=lambda get_bytes, command="CLOAD", **_: sent.append((get_bytes(), command))):
                window.fields["send"]()
            self.assertEqual(sent[1], (RECEIVED_CSAVE_M_TAP, "CLOAD M"))
            # a name that is too long is refused and the window stays
            window = app.send_machine_code()
            window.fields["source"].set(str(raw))
            window.fields["load"].set("F200")
            window.fields["name"].set("ABCDEFGH")
            with patch("app.messagebox.showerror") as error:
                window.fields["send"]()
            error.assert_called_once()
            self.assertTrue(window.winfo_exists())
            window.destroy()

    def test_the_rows_of_the_main_window_fit_into_the_smallest_window(self):
        app = self.make_app()
        app.root.update_idletasks()
        for row in (app.top_row, app.functions.master, app.root.nametowidget(str(app.functions.master.master))):
            self.assertLessEqual(row.winfo_reqwidth(), app.root.minsize()[0])      # nothing is cut off
        self.assertLessEqual(app.root.minsize()[0], int(app.root.geometry().split("x")[0]))

    def test_send_machine_code_needs_a_connection_and_asks_for_cload_m(self):
        app = self.make_app()
        with patch("app.messagebox.showwarning") as warning:
            self.assertIsNone(app.send_machine_code())                                       # not connected: no window
            warning.assert_called_once()
        app.set_connected(True)
        window = app.send_machine_code()
        self.assertEqual(window.title(), "Send binary file (CLOAD M)")
        window.destroy()
        with patch("app.messagebox.askokcancel", return_value=False) as ask:
            app.confirm_send(lambda: b"x" * 30, "CLOAD M")
            self.assertIn("enter CLOAD M, then", ask.call_args.args[1])
            app.confirm_send(lambda: b"x" * 30)
            self.assertIn("enter CLOAD, then", ask.call_args.args[1])                         # BASIC is unchanged

    def test_disk_folder_and_model_are_remembered(self):
        app = self.make_app()
        with tempfile.TemporaryDirectory() as folder:
            app.set_disk_folder(folder)
            app.model.set("PC-1360")
            app.model_changed()
            saved = json.loads(Path(os.environ["SHARPMANAGER_CONFIG"]).read_text())
            self.assertEqual(saved["disk_directory"], folder)
            self.assertEqual(saved["model"], "PC-1360")
            self.assertEqual(app.driver.disk.directory, folder)
            app.set_disk_folder(None)
            self.assertIsNone(app.driver.disk.directory)
            self.assertEqual(app.disk_folder.get(), "")

    def test_transfer_dialogs_start_in_the_disk_folder(self):
        app = self.make_app()
        app.set_connected(True)
        with tempfile.TemporaryDirectory() as folder:
            app.set_disk_folder(folder)
            with patch("app.filedialog.askopenfilename", return_value="") as opener, \
                    patch("app.filedialog.asksaveasfilename", return_value="") as saver, \
                    patch("app.messagebox.showinfo"):
                app.send_tap()
                app.send_basic()
                app.save_received(b"\x70" + bytes(20))
            for dialog in (opener, saver):
                self.assertTrue(dialog.called)
                for call in dialog.call_args_list:
                    self.assertEqual(call.kwargs["initialdir"], folder)
            app.set_disk_folder(None)                          # no disk folder: the system's own default
            with patch("app.filedialog.askopenfilename", return_value="") as opener:
                app.send_tap()
            self.assertNotIn("initialdir", opener.call_args.kwargs)

    def test_file_dialog_hides_hidden_files_and_ctrl_h_toggles_them(self):
        app = self.make_app()
        tcl = app.root.tk
        self.assertEqual(tcl.eval("set ::tk::dialog::file::showHiddenVar"), "0")      # hidden files are not shown at first
        self.assertEqual(tcl.eval("set ::tk::dialog::file::showHiddenBtn"), "1")      # and the switch is visible
        seen = {}
        dialog = ".__tk_filedialog"
        entry = dialog + ".contents.f2.ent"
        files = dialog + ".contents.icons"
        var = "set ::tk::dialog::file::showHiddenVar"

        def press_ctrl_h():
            try:
                tcl.eval(f"{entry} insert 0 abc; {entry} icursor end; focus -force {entry}; update")
                tcl.eval(f"event generate {entry} <Control-h>; update")
                seen["entry"], seen["text"] = tcl.eval(var), tcl.eval(f"{entry} get")
                tcl.eval(f"focus -force {files}; update; event generate {files} <Control-h>; update")
                seen["list"] = tcl.eval(var)
                tcl.eval(f"focus -force {entry}; update; event generate {entry} <Control-h>; update")
                seen["entry again"] = tcl.eval(var)
            finally:
                tcl.eval(f"catch {{{dialog}.contents.f2.cancel invoke}}")

        app.root.after(500, press_ctrl_h)
        app.root.after(8000, lambda: tcl.eval(f"catch {{{dialog}.contents.f2.cancel invoke}}"))    # never hang the tests
        filedialog.askopenfilename()
        self.assertEqual(seen.get("entry"), "1")              # Ctrl+H in the name field shows the hidden files,
        self.assertEqual(seen.get("text"), "abc")             # without deleting a character there,
        self.assertEqual(seen.get("list"), "0")               # in the file list it hides them again,
        self.assertEqual(seen.get("entry again"), "1")        # and so on
        # outside the file dialogs a ttk entry keeps its Ctrl+H (delete the character before the cursor)
        probe = ttk.Entry(app.root)
        probe.place(x=0, y=0, width=120)          # pack would give it no room: the panes of the window take the space
        probe.insert(0, "abc")
        probe.icursor("end")
        probe.focus_force()
        app.root.update()
        probe.event_generate("<Control-h>")
        app.root.update()
        self.assertEqual(probe.get(), "ab")

    @staticmethod
    def dialog_listing(app, folder, filetypes):
        """The file names that Tk's own file dialog shows in `folder` with these filters (the real dialog is opened)."""
        tcl = app.root.tk
        dialog = ".__tk_filedialog"
        shown = []

        def walk(widget):
            yield widget
            for child in tcl.splitlist(tcl.eval(f"winfo children {widget}")):
                yield from walk(child)

        def collect():
            try:
                for widget in walk(dialog + ".contents.icons"):
                    if tcl.eval(f"winfo class {widget}") == "Canvas":
                        for item in tcl.splitlist(tcl.eval(f"{widget} find all")):
                            if tcl.eval(f"{widget} type {item}") == "text":
                                shown.append(tcl.eval(f"{widget} itemcget {item} -text"))
            finally:
                tcl.eval(f"catch {{{dialog}.contents.f2.cancel invoke}}")

        app.root.after(500, collect)
        app.root.after(8000, lambda: tcl.eval(f"catch {{{dialog}.contents.f2.cancel invoke}}"))    # never hang the tests
        filedialog.askopenfilename(initialdir=folder, filetypes=filetypes)
        return sorted(shown)

    def test_file_filters_ignore_the_case_of_the_extension(self):
        self.assertEqual(filetype("Sharp cassette", "tap"), ("Sharp cassette", ("*.[tT][aA][pP]",)))
        self.assertEqual(filetype("Archive", "7z", "zip")[1], ("*.7[zZ]", "*.[zZ][iI][pP]"))
        app = self.make_app()
        with tempfile.TemporaryDirectory() as folder:
            for name in ("mctest.tap", "MCTEST.TAP", "Mixed.Tap", "a.bas", "B.BAS", "c.bin", "D.BIN", "e.txt", "F.TXT",
                         "g.tapx", "tap", "h.dat"):
                (Path(folder) / name).write_bytes(b"")
            self.assertEqual(self.dialog_listing(app, folder, [TAP_FILES]), ["MCTEST.TAP", "Mixed.Tap", "mctest.tap"])
            self.assertEqual(self.dialog_listing(app, folder, [BAS_FILES]), ["B.BAS", "a.bas"])
            self.assertEqual(self.dialog_listing(app, folder, [BIN_FILES]), ["D.BIN", "c.bin"])
            self.assertEqual(self.dialog_listing(app, folder, [TXT_FILES]), ["F.TXT", "e.txt"])
            self.assertEqual(len(self.dialog_listing(app, folder, [("All files", "*")])), 12)      # nothing is hidden

    def test_the_dialogs_use_the_filters_that_ignore_case(self):
        app = self.make_app()
        app.set_connected(True)
        with patch("app.filedialog.askopenfilename", return_value="") as opener, \
                patch("app.filedialog.asksaveasfilename", return_value="") as saver, \
                patch("app.messagebox.showinfo"):
            app.send_tap()
            self.assertEqual(opener.call_args.kwargs["filetypes"], [TAP_FILES])
            app.send_basic()
            self.assertEqual(opener.call_args.kwargs["filetypes"], [BAS_FILES])
            app.save_received(b"\x70" + bytes(20))
            self.assertEqual(saver.call_args.kwargs["filetypes"], [TAP_FILES])
            app.save_log()
            self.assertEqual(saver.call_args.kwargs["filetypes"], [TXT_FILES])

    def test_driver_saves_a_binary_file_through_the_disk_emulation(self):
        folder = tempfile.mkdtemp(prefix="sharpmanager-disk-")
        self.addCleanup(shutil.rmtree, folder, True)
        go, finished = threading.Event(), threading.Event()

        def wire(frame):                      # like the firmware: DLE before control bytes, STX ... ETX
            body = bytearray()
            for value in frame:
                if value in (DLE, SYN, CAN, ETX, NAK):
                    body.append(DLE)
                body.append(value)
            return [SOH, 8, STX, *body, ETX]

        def exchange(peer, frame, reply, capture):
            peer.write(wire(frame))
            peer.expect(bytes([SOH, 8, 0xFF if capture else 0, len(reply), 0]))
            peer.write([ACK])
            peer.expect(reply)
            peer.write([ACK])

        def script(peer):
            peer.connect()
            go.wait(10)
            exchange(peer, self.disk_frame(0x10, "T.BIN"), b"\x00", False)     # SAVE "T.BIN"
            exchange(peer, bytes([0x11, 0, 3, 0, 0, 0x14]), b"\x00", True)      # binary data of 3 bytes follows
            exchange(peer, bytes([0x41, 0x42, 0x43, 0xC6]), b"\x00", False)    # the data and its checksum
            finished.wait(10)

        self.make_driver(script)
        self.driver.disk.directory = folder
        go.set()
        deadline = time.monotonic() + 10
        target = Path(folder) / "T.BIN"
        while time.monotonic() < deadline and not (target.exists() and target.read_bytes() == b"ABC"):
            time.sleep(.1)
        finished.set()
        self.peer.thread.join(5)
        self.assertEqual(self.peer.errors, [])
        self.assertEqual(target.read_bytes(), b"ABC")

    def test_driver_takes_the_second_acknowledgement_of_an_empty_disk_reply(self):
        """The end of INPUT #n,A(*) (continuation byte 00) is answered with an empty reply; the firmware acknowledges
        it twice (header and empty buffer). The driver must take both, or every later acknowledgement is one off."""
        folder = tempfile.mkdtemp(prefix="sharpmanager-disk-")
        self.addCleanup(shutil.rmtree, folder, True)
        (Path(folder) / "ARR.DAT").write_bytes(b" 0. \r\n 1. \r\n")
        go, finished = threading.Event(), threading.Event()
        logs = []

        def wire(frame):
            body = bytearray()
            for value in frame:
                if value in (DLE, SYN, CAN, ETX, NAK):
                    body.append(DLE)
                body.append(value)
            return [SOH, 8, STX, *body, ETX]

        def exchange(peer, frame, reply, capture, acknowledgements=1):
            peer.write(wire(frame))
            peer.expect(bytes([SOH, 8, 0xFF if capture else 0, len(reply), 0]))
            peer.write([ACK] * acknowledgements)
            if reply:
                peer.expect(reply)
                peer.write([ACK])

        def script(peer):
            peer.connect()
            go.wait(10)
            exchange(peer, self.disk_frame(0x03, "ARR.DAT", 1, 2), b"\x00", False)           # OPEN ... FOR INPUT AS #2
            exchange(peer, bytes([0x20, 2, 0x22]), self.element_reply(b"0."), True)          # INPUT #2,A(*)
            exchange(peer, bytes([0x00]), b"", False, acknowledgements=2)                     # continuation byte 00: end
            exchange(peer, bytes([0x1A, 2, 0x1C]), b"\x00", False)                           # EOF(2): the stream is in step
            finished.wait(10)

        self.make_driver(script)
        self.driver.disk.directory = folder
        go.set()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and self.driver.disk._last_command != 0x1A:
            time.sleep(.05)
        finished.set()
        self.peer.thread.join(5)
        self.assertEqual(self.peer.errors, [])
        self.assertEqual(self.driver.disk._last_command, 0x1A)

    def test_a_rejected_loc_reply_makes_the_driver_try_the_next_format(self):
        folder = tempfile.mkdtemp(prefix="sharpmanager-disk-")
        self.addCleanup(shutil.rmtree, folder, True)
        (Path(folder) / "D.DAT").write_bytes(b"ONE\r\n")
        go, finished = threading.Event(), threading.Event()

        def wire(frame):                      # like the firmware: DLE before control bytes
            body = bytearray()
            for value in frame:
                if value in (DLE, SYN, CAN, ETX, NAK):
                    body.append(DLE)
                body.append(value)
            return [SOH, 8, STX, *body, ETX]

        def script(peer):
            peer.connect()
            go.wait(10)
            peer.write(wire(self.disk_frame(0x03, "D.DAT", 1, 2)))                # OPEN ... FOR INPUT AS #2
            peer.expect(bytes([SOH, 8, 0, 1, 0])); peer.write([ACK]); peer.expect(b"\x00"); peer.write([ACK])
            peer.write(wire([0x13, 2, 0x15]))                                      # INPUT #2 reads the line
            line_reply = to_frame(b"ONE\x00") + b"\x00"
            peer.expect(bytes([SOH, 8, 0, len(line_reply), 0])); peer.write([ACK])
            peer.expect(line_reply); peer.write([ACK])
            peer.write(wire([0x1C, 2, 0x1E]))                                      # LOC(2): format 1, 4 bytes
            peer.expect(bytes([SOH, 8, 0, 4, 0])); peer.write([ACK]); peer.expect(bytes([0, 1, 0, 1])); peer.write([ACK])
            peer.write([NAK, 1, SOH, 9, 8, 3])                                     # the pocket computer took 3 bytes
            finished.wait(10)

        self.make_driver(script)
        self.driver.disk.directory = folder
        go.set()
        logs = []
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not any("reply format 2" in text and "next call" in text for text in logs):
            try:
                kind, data = self.events.get(timeout=.1)
            except queue.Empty:
                continue
            if kind == "log":
                logs.append(data)
        finished.set()
        self.assertTrue(any("next call uses reply format 2" in text for text in logs), logs)

    def make_driver(self, script):
        self.peer = FirmwarePeer(script)
        self.events = queue.Queue()
        self.history = []
        self.driver = Driver(lambda kind, data: self.events.put((kind, data)))
        self.addCleanup(self.cleanup_driver)
        self.action("connect", self.peer.port)

    def cleanup_driver(self):
        self.driver.submit("quit")
        self.driver.thread.join(2)
        self.peer.close()

    def action(self, action, *args, allow_error=False):
        self.driver.submit(action, *args)
        deadline = time.monotonic() + 15
        seen = []
        while time.monotonic() < deadline:
            if self.peer.errors:
                raise self.peer.errors[0]
            try:
                event = self.events.get(timeout=.1)
            except queue.Empty:
                continue
            self.history.append(event)
            seen.append(event)
            if event[0] == "error" and not allow_error:
                self.fail(event[1])
            if event == ("done", action):
                return seen
        self.fail(f"Driver did not finish {action}")

    def test_connect_ping_block_boundaries_receive_and_print(self):
        tests = LINUX.parent / "examples/transfer-tests"
        tapes = [(tests / folder / "TEST.tap").read_bytes()
                 for folder in ("64_bytes", "65_bytes")]
        self.assertEqual([len(tape) for tape in tapes], [64, 65])
        received = b"\x70ABCDEFG\x00\x00" + bytes([SOH, STX, ETX, DLE, NAK, CAN, SYN])
        counts = []
        final_signal = threading.Event()

        def script(peer):
            peer.connect()
            peer.sync()
            peer.expect(bytes([SOH, 2]))
            peer.write([ACK])
            for tape in tapes:
                peer.sync()
                peer.expect(bytes([SOH, 6, len(tape) & 255, len(tape) >> 8, 10]))
                peer.write([ACK])
                payload = bytearray()
                blocks = 0
                for offset in range(0, len(tape), 64):
                    payload.extend(peer.read(min(64, len(tape) - offset)))
                    blocks += 1
                    peer.write([ACK])
                self.assertEqual(bytes(payload), wire_header(tape))
                counts.append(blocks)
                time.sleep(.1)
                final_signal.set()
                peer.write([ETX])
            peer.sync()
            peer.expect(bytes([SOH, 7]))
            peer.write([ACK, STX])
            for value in wire_header(received):
                peer.write([DLE, value] if value in (ETX, DLE, NAK, CAN) else [value])
            peer.write([ETX])
            # Printer messages are processed by the same worker after CSAVE.
            for value in b"OK\r":
                peer.write([SOH, 4, value])
            peer.expect(bytes([CAN]))

        self.make_driver(script)
        self.assertTrue(self.driver.stream_mode)
        self.action("ping")
        for tape in tapes:
            final_signal.clear()
            self.action("send", tape)
            self.assertTrue(final_signal.is_set(), "Send finished before the final ETX")
        seen = self.action("receive")
        self.assertIn(("received", received), seen)
        printed = ""
        deadline = time.monotonic() + 3
        while len(printed) < 3 and time.monotonic() < deadline:
            kind, value = self.events.get(timeout=1)
            if kind == "print":
                printed += value
            elif kind == "error":
                self.fail(value)
        self.assertEqual(printed, "OK\n")
        self.assertEqual(counts, [1, 2])
        self.action("disconnect")
        self.peer.thread.join(1)
        self.assertFalse(self.peer.errors)

    def test_e_series_blocks_are_sent_with_sync_pattern_and_pauses(self):
        import etape
        blocks = etape.build(etape.TapeFile(etape.TYPE_FILE, "A.TXT", b"LINE\r\n" * 60))      # header, 2 data blocks (the second needs 5 packets)
        blocks.append(bytes(range(200)) + bytes(2))                                           # a block of 4 packets
        starts = []

        def script(peer):
            peer.connect(E_FIRMWARE)
            for number, block in enumerate(blocks):
                peer.sync()
                periods = round(2.0 / etape.SHORT_PERIOD)
                pattern = 40 if number == 0 else 20
                peer.expect(bytes([SOH, 10, periods & 255, periods >> 8, pattern, len(block) & 255, len(block) >> 8]))
                starts.append(time.monotonic())
                peer.write([ACK])
                payload = bytearray()
                for offset in range(0, len(block), 64):
                    payload.extend(peer.read(min(64, len(block) - offset)))
                    peer.write([ACK])
                self.assertEqual(bytes(payload), block)
                peer.write([ETX])

        self.make_driver(script)
        self.assertTrue(self.driver.tape_e_send and self.driver.tape_e_receive)
        self.action("send_e", blocks, 2.0, .3, .2)
        self.assertGreaterEqual(starts[1] - starts[0], .3)
        self.assertGreaterEqual(starts[2] - starts[1], .2)
        self.action("disconnect")
        self.peer.thread.join(1)
        self.assertFalse(self.peer.errors)

    def test_e_series_blocks_are_received_until_nothing_comes_any_more(self):
        import etape
        tape_file = etape.TapeFile(etape.TYPE_BASIC, "TEST", bytes.fromhex("00 0a 09 fe 59 1e 06 54 45 53 54 0d"))
        blocks = etape.build(tape_file)

        def script(peer):
            peer.connect(E_FIRMWARE)
            for number, block in enumerate(blocks):
                peer.sync()
                peer.expect(bytes([SOH, 11, 30 if number == 0 else 20]))
                peer.write([ACK])
                frame = bytes([40 if number == 0 else 20]) + block
                peer.write([STX] + [value for byte in frame for value in ((DLE, byte) if byte in (DLE, SYN, CAN, ETX, NAK) else (byte,))] + [ETX])
            # no third request: the driver sees from the header that the file is complete and does not wait for another block

        self.make_driver(script)
        seen = self.action("receive_e", 30)
        self.assertIn(("received_e", blocks), seen)
        self.assertEqual(etape.parse_blocks(blocks).name, "TEST")
        self.action("disconnect")
        self.peer.thread.join(1)
        self.assertFalse(self.peer.errors)

    def test_e_series_text_file_is_received_up_to_the_block_with_the_end_mark(self):
        import etape
        blocks = etape.build(etape.TapeFile(etape.TYPE_FILE, "LONG.TXT", b"x" * 300))      # header and two data blocks
        self.assertEqual(len(blocks), 3)

        def script(peer):
            peer.connect(E_FIRMWARE)
            for number, block in enumerate(blocks):
                peer.sync()
                peer.expect(bytes([SOH, 11, 30 if number == 0 else 20]))
                peer.write([ACK])
                frame = bytes([40 if number == 0 else 20]) + block
                peer.write([STX] + [value for byte in frame for value in ((DLE, byte) if byte in (DLE, SYN, CAN, ETX, NAK) else (byte,))] + [ETX])

        self.make_driver(script)
        seen = self.action("receive_e", 30)
        self.assertIn(("received_e", blocks), seen)
        self.action("disconnect")
        self.peer.thread.join(1)
        self.assertFalse(self.peer.errors)

    def test_e_series_receive_reports_a_missing_signal_and_old_firmware(self):
        def script(peer):
            peer.connect(E_FIRMWARE)
            peer.sync()
            peer.expect(bytes([SOH, 11, 5]))
            peer.write([ACK, NAK, 1])

        self.make_driver(script)
        seen = self.action("receive_e", 5, allow_error=True)
        errors = [data for kind, data in seen if kind == "error"]
        self.assertEqual(len(errors), 1)
        self.assertIn("Nothing received within 5 s", errors[0])
        self.action("disconnect")

    def refused_by_old_firmware(self, action, *args):
        def script(peer):
            peer.connect(NEW_FIRMWARE)

        self.make_driver(script)
        self.assertFalse(self.driver.tape_e_send)
        seen = self.action(action, *args, allow_error=True)
        errors = [data for kind, data in seen if kind == "error"]
        self.assertTrue(errors and "tape E-series" in errors[0], (action, errors))

    def test_sending_to_the_e_series_is_refused_by_firmware_without_the_command(self):
        self.refused_by_old_firmware("send_e", [b"x" * 50], 1.0)

    def test_receiving_from_the_e_series_is_refused_by_firmware_without_the_command(self):
        self.refused_by_old_firmware("receive_e", 5)

    def test_machine_code_cassette_is_sent_with_a_19_byte_header(self):
        tape = MACHINE_CODE_TAP
        self.assertEqual(len(tape), 62)

        def script(peer):
            peer.connect(NEW_FIRMWARE)
            peer.sync()
            peer.expect(bytes([SOH, 6, len(tape) & 255, len(tape) >> 8, 19]))      # header length 19, not 10
            peer.write([ACK])
            self.assertEqual(peer.read(len(tape)), wire_header(tape))
            peer.write([ACK])
            time.sleep(.1)
            peer.write([ETX])

        self.make_driver(script)
        self.assertTrue(self.driver.tape_header_19)
        seen = self.action("send", tape)
        self.assertIn(("log", "Machine code cassette: 19 byte header"), seen)
        self.peer.thread.join(1)
        self.assertFalse(self.peer.errors)

    def test_basic_cassette_keeps_the_10_byte_header_on_the_new_firmware(self):
        tape = (LINUX.parent / "examples/transfer-tests/64_bytes/TEST.tap").read_bytes()
        self.assertEqual(tape[0], 0x70)

        def script(peer):
            peer.connect(NEW_FIRMWARE)
            peer.sync()
            peer.expect(bytes([SOH, 6, len(tape) & 255, len(tape) >> 8, 10]))
            peer.write([ACK])
            self.assertEqual(peer.read(len(tape)), wire_header(tape))
            peer.write([ACK])
            time.sleep(.1)
            peer.write([ETX])

        self.make_driver(script)
        seen = self.action("send", tape)
        self.assertNotIn(("log", "Machine code cassette: 19 byte header"), seen)
        self.peer.thread.join(1)
        self.assertFalse(self.peer.errors)

    def test_machine_code_cassette_needs_the_firmware_with_the_19_byte_header(self):
        def script(peer):
            peer.connect()                          # the older firmware: no "tape header 10/19" in its label
            peer.expect(bytes([CAN]))               # nothing is sent to the Arduino; the failed send disconnects

        self.make_driver(script)
        self.assertFalse(self.driver.tape_header_19)
        seen = self.action("send", MACHINE_CODE_TAP, allow_error=True)
        errors = [value for kind, value in seen if kind == "error"]
        self.assertEqual(len(errors), 1)
        self.assertIn("tape header 10/19", errors[0])
        self.peer.thread.join(1)
        self.assertFalse(self.peer.errors)

    def test_machine_code_cassette_shorter_than_its_header_is_refused(self):
        def script(peer):
            peer.connect(NEW_FIRMWARE)
            peer.expect(bytes([CAN]))

        self.make_driver(script)
        seen = self.action("send", MACHINE_CODE_TAP[:18], allow_error=True)    # a BASIC tape of 18 bytes would be fine
        errors = [value for kind, value in seen if kind == "error"]
        self.assertEqual(len(errors), 1)
        self.assertIn("Invalid cassette size", errors[0])
        self.peer.thread.join(1)
        self.assertFalse(self.peer.errors)

    def test_a_named_tap_is_sent_unchanged(self):
        tapes = (NAMED_BASIC_TAP, NAMED_MC_TAP, REAL_NAMED_BASIC_TAP)

        def script(peer):
            peer.connect(NEW_FIRMWARE)
            for tape in tapes:
                peer.sync()
                peer.expect(bytes([SOH, 6, len(tape) & 255, len(tape) >> 8, 19 if tape[0] == 0x76 else 10]))
                peer.write([ACK])
                self.assertEqual(peer.read(len(tape)), tape)               # the name bytes are not touched
                peer.write([ACK])
                time.sleep(.1)
                peer.write([ETX])

        self.make_driver(script)
        for tape in tapes:
            self.action("send", tape)
        self.peer.thread.join(1)
        self.assertFalse(self.peer.errors)

    def receive_tap(self, wire):
        """The events of the driver when the Arduino passes `wire` on as the data of a CSAVE."""
        def script(peer):
            peer.connect(NEW_FIRMWARE)
            peer.sync()
            peer.expect(bytes([SOH, 7]))
            peer.write([ACK, STX])
            for value in wire:
                peer.write([DLE, value] if value in (ETX, DLE, NAK, CAN) else [value])
            peer.write([ETX])
            peer.expect(bytes([CAN]))

        self.make_driver(script)
        return self.action("receive")

    def test_a_received_tap_keeps_its_name(self):
        self.assertIn(("received", REAL_NAMED_BASIC_TAP), self.receive_tap(REAL_NAMED_BASIC_TAP))

    def test_rejected_block_disconnects_before_more_data(self):
        tape = (LINUX.parent / "examples/transfer-tests/65_bytes/TEST.tap").read_bytes()

        def script(peer):
            peer.connect()
            peer.sync()
            peer.expect(bytes([SOH, 6, 65, 0, 10]))
            peer.write([ACK])
            peer.expect(wire_header(tape)[:64])
            peer.write([NAK, 4])
            # A failed send closes the connection instead of sending byte 65.
            peer.expect(bytes([CAN]))

        self.make_driver(script)
        seen = self.action("send", tape, allow_error=True)
        errors = [value for kind, value in seen if kind == "error"]
        self.assertEqual(len(errors), 1)
        self.assertIn("block 1/2", errors[0])
        self.assertIn("Arduino error code 4", errors[0])
        self.assertIsNone(self.driver.serial)
        self.peer.thread.join(1)
        self.assertFalse(self.peer.errors)


if __name__ == "__main__":
    unittest.main()

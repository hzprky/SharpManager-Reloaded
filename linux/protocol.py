"""Serial protocol compatible with SharpManager's Arduino driver 1.3 (continuous cassette stream V5, CE-140F, cassette of the E series).

Derived from the macOS V5.2 driver of SharpManager-Updated and from SharpManager.
Copyright 2024 Wayne Venables / Codaris Computing (SharpManager)
Copyright 2026 Philippe Cavenel (macOS V5.2 application, protocol code, Linux port, firmware changes)
Copyright 2026-2027 Christian Becker (SharpManager Reloaded)
Licensed under the Apache License, Version 2.0; see LICENSE and NOTICE in the top folder of the package.
"""

import queue
import threading
import os
import time

import etape
from ce140f import CE140F

SOH, STX, ETX, ACK, DLE, NAK, SYN, CAN = 1, 2, 3, 6, 16, 21, 22, 24
# Commands the Arduino may send at any time: ping, device select, print character,
# data, disk command, diagnostics. The init reply starts with the protocol version 1.
ASYNC_COMMANDS = (2, 3, 4, 5, 8, 9)
# Control codes the pocket computers send around printed text (0x0F at the start of a print
# job, 0x0E or, on the PC-1251, 0x03 after each line); they are not text and are only shown in the
# debug log
PRINTER_CONTROL_CODES = (0x03, 0x0E, 0x0F)


E_BLOCK_WAIT = 20   # seconds to wait for the next block of an E series file (the longest pause of a real device is about 12 s)


# The older firmware reported its features in French ("synchro 2s - flux continu V5 - garde 64"). The log shows them in English.
OLD_IDENTIFICATION_WORDS = (("synchro ", "leader "), ("flux continu", "continuous stream"), ("garde ", "guard "))


def english_identification(label):
    """The identification text of the firmware with the French words of the older firmware translated."""
    for french, english in OLD_IDENTIFICATION_WORDS:
        label = label.replace(french, english)
    return label


class ProtocolError(Exception):
    pass


BASIC_HEADER = 10          # header bytes of a BASIC program (type 0x70) in a TAP
MACHINE_CODE_TYPE = 0x76   # TAP type of a machine code program (CSAVE M / CLOAD M)
MACHINE_CODE_HEADER = 19   # header bytes of a machine code program
OLD_MACHINE_CODE_TYPE = 0x26   # TAP type of the machine code of the old series (PC-1245/1251): name block, address block, data
MACHINE_CODE_TYPES = (MACHINE_CODE_TYPE, OLD_MACHINE_CODE_TYPE)


def header_length(tape):
    """How many bytes at the start of a TAP are the header (sent with 5 stop bits instead of 2): 19 for machine code
    (type 0x76), otherwise 10."""
    return MACHINE_CODE_HEADER if tape[:1] == bytes((MACHINE_CODE_TYPE,)) else BASIC_HEADER


MAX_NAME = 7                          # characters of a program name (bytes 1 to 7 of the header)
NAMED_TYPES = (0x70, 0x72, 0x76)      # TAP types with the name in bytes 1 to 7: BASIC of the PC-1403 family and of the PC-1360, machine code


OLD_SERIES_TYPES = (0x20, OLD_MACHINE_CODE_TYPE)   # BASIC and machine code of the old series (PC-1245/1251): same name block
# The old series do not use ASCII for names: PocketTools `CodeOld` maps ASCII 0x00..0x7F to the character code of the Sharp (0x11 = no character).
_CODE_OLD = (
    [0x11] * 32
    + [0x11, 0x14, 0x12, 0x15, 0x19, 0x16, 0x1F, 0x11, 0x30, 0x31, 0x37, 0x35, 0x1B, 0x36, 0x4A, 0x38,
       0x40, 0x41, 0x42, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49, 0x1D, 0x1C, 0x33, 0x34, 0x32, 0x13,
       0x1E, 0x51, 0x52, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5A, 0x5B, 0x5C, 0x5D, 0x5E, 0x5F,
       0x60, 0x61, 0x62, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68, 0x69, 0x6A, 0x11, 0x11, 0x11, 0x39, 0x11]
)
OLD_SERIES_CHARACTERS = {0x11: " "}                # 0x11 is the space (and also what PocketTools writes for characters the Sharp does not have)
for _ascii in range(0x21, 0x60):                  # the first ASCII character with a code wins ('$' before 'p')
    if _CODE_OLD[_ascii] != 0x11:
        OLD_SERIES_CHARACTERS.setdefault(_CODE_OLD[_ascii], chr(_ascii))


def old_series_name(tape):
    """The program name of a TAP of the old series (type 0x20 or 0x26): bytes 1 to 7 as in `tape_name`, but every character
    is the code of the Sharp (see `_CODE_OLD`) and not ASCII. Confirmed with `CSAVE M "RSV"` on a PC-1251 (22 December 2026):
    `00 00 00 00 66 36 26` is `RSV`. Codes that are not known give `?`."""
    codes = [((value & 15) << 4) | (value >> 4) for value in reversed(tape[1:8]) if value]
    return "".join(OLD_SERIES_CHARACTERS.get(code, "?") for code in codes)


def tape_name(tape):
    """The program name in the header of a TAP, "" if there is none or the type has another header. The Sharp writes the
    name reversed (the last character first, so the field reads backwards) with the nibbles of every character swapped,
    unused bytes are 00: `AB` is `00 00 00 00 00 24 14`. The driver sends and receives a TAP as it is (confirmed on a
    PC-1403H on 16 December 2026; swapping the nibbles, as the app did before, garbled the name)."""
    if len(tape) >= 8 and tape[0] in OLD_SERIES_TYPES:
        return old_series_name(tape)
    if len(tape) < 8 or tape[0] not in NAMED_TYPES:
        return ""
    codes = [((value & 15) << 4) | (value >> 4) for value in reversed(tape[1:8]) if value]
    return "".join(chr(code) if 32 <= code < 127 else "?" for code in codes)


E_SERIES = ("E500", "E220")        # the `--pc` values of the pocket computers with the cassette format of the PC-E500 (see etape.py)
E_NAME_LENGTH = {"E500": 8, "E220": 8}   # characters of a program name on the cassette of these models (the manual says 8; the header has room for 16)
OLD_SERIES_PCS = ("1251",)      # the `--pc` values of the models with the old cassette format (PC-1245/1251)


def max_name(pc=""):
    """The most characters a program name can have on the cassette of the pocket computer `pc` (a `--pc` value)."""
    return E_NAME_LENGTH.get(pc, MAX_NAME)


def check_name(name, pc=""):
    """The program name for a TAP ("" for none), or a ValueError that says in words what is wrong. For the old series
    (PC-1245/1251, `pc` = "1251") the name is also made upper case, which is all that these models have (the PocketTools
    do the same), and a character without a code of the old series is refused (the PocketTools would silently write a space)."""
    name = name.strip()
    if len(name) > max_name(pc):
        raise ValueError(f"A program name has at most {max_name(pc)} characters.")
    if any(not 32 <= ord(character) < 127 for character in name):
        raise ValueError("A program name can only contain the ASCII characters of the keyboard (no umlauts).")
    if pc in E_SERIES:
        return name.upper()           # the PC-E500 and PC-E220 show capital letters in the name of a file
    if pc in OLD_SERIES_PCS:
        name = name.upper()
        for character in name:
            if character != " " and character not in OLD_SERIES_CHARACTERS.values():
                raise ValueError(f"The PC-1245/1251 has no character \"{character}\" for a program name. "
                                 f"Use capital letters, digits and the signs of its keyboard.")
    return name


def permission_message(port):
    """The text for a serial port that the user may not open: names the group of the port and the command that adds the user."""
    group = "dialout"
    try:
        import grp
        group = grp.getgrgid(os.stat(port).st_gid).gr_name
    except (ImportError, KeyError, OSError):
        pass
    return (f"Permission denied for {port}. Add your user to the group '{group}' (copy this line into a terminal): "
            f"sudo usermod -aG {group} $USER   - then log out and back in. See INSTALL.md, step 4.")


class Driver:
    def __init__(self, emit):
        self.emit = emit
        self.serial = None
        self.stream_mode = False
        self.debug_print = False   # log raw printer codes, device codes and Arduino diagnostics
        self.raw_print = False     # set by the firmware label; then print_style converts the codes
        self.tape_header_19 = False   # set by the firmware label: the firmware also accepts the 19 byte machine code header
        self.firmware_label = ""      # the identification text of the connected firmware (English words), for the About window
        self.tape_e_send = False      # set by the firmware label "tape E-series send": command 10 sends a block of the PC-E500/E220 cassette format
        self.tape_e_receive = False   # "tape E-series send/receive": command 11 also receives one
        self.print_style = "ce126"  # "ce126": PC-13xx/14xx/E, "ascii": PC-1245/1251, "shifted": PC-126x
        self._histogram = {}
        self._last_pins = 0
        self._last_reply_length = 0
        self.cancel_requested = threading.Event()
        self.disk = CE140F(lambda text: self.emit("log", text),
                           lambda text: self.debug_print and self.emit("log", text))
        self.commands = queue.Queue()
        self.alive = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def submit(self, action, *args):
        self.commands.put((action, args))

    def cancel(self):
        """Stops a running wait (Receive CSAVE) at the next opportunity."""
        self.cancel_requested.set()

    def _read(self, timeout):
        self.serial.timeout = timeout
        value = self.serial.read(1)
        if not value:
            raise ProtocolError(f"No reply from the Arduino within {timeout:g} s")
        return value[0]

    def _write(self, data):
        self.serial.write(bytes(data))
        # On the macOS FTDI driver, the successful standalone probe explicitly
        # flushed each SYN. Do the same for every complete protocol write.
        self.serial.flush()

    def _expect(self, expected, timeout):
        value = self._read(timeout)
        if value != expected:
            raise ProtocolError(f"Reply 0x{value:02X}; expected 0x{expected:02X}")

    def _response(self, timeout=5):
        strays = 0
        while True:
            value = self._read(timeout)
            if value not in (ACK, NAK, SOH):
                strays += 1
                if strays <= 8:
                    continue          # leftover of a half message; keep waiting for ACK
            if value == SOH:
                command = self._read(1)
                if command in ASYNC_COMMANDS:
                    self._dispatch(command)   # e.g. a device select that arrived meanwhile
                    continue
                raise ProtocolError(f"Unexpected reply 0x01 0x{command:02X}")
            break
        if value == ACK:
            return
        if value == NAK:
            try:
                code = self._read(1)
            except ProtocolError:
                raise ProtocolError("Arduino answered NAK without an error code") from None
            raise ProtocolError(f"Arduino error code {code}")
        raise ProtocolError(f"Unexpected reply 0x{value:02X}")

    def _sync(self, attempts=11):
        for attempt in range(attempts):
            # Match the raw pyserial probe that succeeded on the maintainer's FT232R:
            # clear stale bytes, send SYN, read a short burst rather than one
            # byte, and leave a small interval before the next try.
            self.serial.reset_input_buffer()
            self._write((SYN,))
            self.serial.timeout = 1
            reply = self.serial.read(8)
            self.emit("log", f"SYN {attempt + 1}: {reply.hex(' ') or '(no reply)'}")
            if SYN in reply:
                self.emit("log", f"Synchronized on attempt {attempt + 1}")
                # The Arduino may have been in the middle of a message of its own; take
                # the rest of it now so that no half message is left for the next read.
                self.serial.timeout = .05
                while self.serial.read(16):
                    pass
                return
            time.sleep(.3)
        raise ProtocolError("Cannot synchronize with the Arduino (Pro Mini). Check the port, the cable and that the firmware is uploaded.")

    def _reset_driver(self):
        """Pulse FTDI RTS, wired to the Pro Mini DTR/reset input.

        A previous interrupted CLOAD can leave the firmware inside Tape::Load,
        where it cannot answer a new SYN. Reset is only attempted when a new
        connection has already failed to synchronize.
        """
        self.emit("log", "No reply: resetting the Pro Mini through RTS/DTR")
        self.serial.rts = True
        time.sleep(.12)
        self.serial.rts = False
        time.sleep(2.5)  # let the bootloader finish
        self.serial.reset_input_buffer()

    def _skip_to_soh(self, timeout):
        """Waits for SOH, ignoring a few stray bytes that a cut-off message may have left."""
        for _ in range(9):
            if self._read(timeout) == SOH:
                return
        raise ProtocolError("No start of header received")

    def _connect(self, port):
        import serial
        self._disconnect()
        # Supply the control-line state at open; RTS goes via DTR on the board.
        connection = serial.Serial(port=None, baudrate=115200, timeout=1)
        connection.dtr = False
        connection.rts = False
        connection.port = port
        try:
            connection.open()
        except serial.SerialException as exc:
            if "permission denied" in str(exc).lower():
                raise ProtocolError(permission_message(port)) from exc
            raise
        self.serial = connection
        try:
            # The FTDI RTS line is connected to Pro Mini DTR. Opening the USB
            # device can reset the ATmega; let its bootloader finish first.
            time.sleep(2)
            try:
                self._sync(attempts=3)
            except ProtocolError:
                self._reset_driver()
                self._sync(attempts=20)
            self._write((SOH, 1))
            while True:
                self._skip_to_soh(2.5)
                major = self._read(1)
                if major not in ASYNC_COMMANDS:
                    break
                self._dispatch(major)   # a message the Arduino sent before its init reply
            minor, size = (self._read(1) for _ in range(2))
            if (major, minor) != (1, 3) or size < 16:
                raise ProtocolError(f"Unsupported firmware: driver {major}.{minor}, buffer {size}; version 1.3 is expected. "
                                    "Upload SharpStreamSafe from the firmware folder.")
            self._expect(STX, 1)
            version = bytearray()
            while True:
                value = self._read(1)
                if value == ETX:
                    break
                if len(version) > 512:
                    raise ProtocolError("The firmware identification text is too long.")
                version.append(value)
            label = version.decode('latin-1', errors='replace').strip()     # the firmware ends it with CR LF
            # The firmware before 19 December 2026 reported "flux continu V5" (French); the current one says
            # "continuous stream V5". Both mean the same, and the log always shows the English words.
            self.stream_mode = "continuous stream V5" in label or "flux continu V5" in label
            self.raw_print = "print raw" in label     # the firmware sends the printer codes unconverted
            self.tape_header_19 = "tape header 10/19" in label
            self.tape_e_send = "tape E-series send" in label
            self.tape_e_receive = "tape E-series send/receive" in label
            self.firmware_label = english_identification(label)
            self.emit("log", f"Connected: {english_identification(label)}")
            self.disk.reset()
            self.emit("connection", True)
        except Exception:
            self._disconnect()
            raise

    def _disconnect(self):
        if self.serial is not None:
            try:
                self._write((CAN,))
            except Exception:
                pass
            self.serial.close()
            self.serial = None
            self.stream_mode = False
            self.tape_header_19 = False
            self.tape_e_send = False
            self.tape_e_receive = False
            self.disk.reset()
            self.emit("log", "Disconnected")
            self.emit("connection", False)

    def _ping(self):
        self._sync()
        self._write((SOH, 2))
        self._response(2.5)
        self.emit("log", "Ping: OK")

    def _send(self, tape, block_pause=0):
        header = header_length(tape)
        if not header <= len(tape) <= (32767 if self.stream_mode else 65535):
            raise ProtocolError("Invalid cassette size")
        if header == MACHINE_CODE_HEADER and not self.tape_header_19:
            raise ProtocolError("Machine code on cassette needs the newer firmware: its identification must end with "
                                "'tape header 10/19'. Flash SharpStreamSafe from the firmware folder.")
        self._sync()
        length = len(tape)
        self._write((SOH, 6, length & 255, length >> 8, header))
        try:
            self._response(20 if self.stream_mode else 5)
        except ProtocolError as exc:
            raise ProtocolError(f"CLOAD command, before data: {exc}") from exc
        payload = tape
        block_count = (length + 63) // 64
        if header == MACHINE_CODE_HEADER:
            self.emit("log", "Machine code cassette: 19 byte header")
        if self.stream_mode:
            self.emit("log", f"Sending {length} bytes in {block_count} blocks of 64")
        for offset in range(0, length, 64):
            if offset and block_pause and not self.stream_mode:
                # Controlled experiment: Arduino has ACKed the previous block
                # after generating its waveform. Delay only the next block.
                time.sleep(block_pause)
            self._write(payload[offset:offset + 64])
            block_number = offset // 64 + 1
            try:
                # The first block includes the 2 s cassette leader. Later
                # ACKs can also be delayed when the circular buffer is full.
                self._response(20 if self.stream_mode else (8 if offset == 0 else 5))
            except ProtocolError as exc:
                raise ProtocolError(
                    f"block {block_number}/{block_count}, bytes "
                    f"{offset + 1}–{min(length, offset + 64)}: {exc}"
                ) from exc
            if self.stream_mode and (block_number % 8 == 0 or block_number == block_count):
                self.emit("log", f"Arduino: {min(length, offset + 64)}/{length} bytes accepted")
        if self.stream_mode:
            # ACK acknowledges buffer intake. ETX follows the last waveform
            # bit, so the UI does not claim completion while XIN is active.
            try:
                self._expect(ETX, 10 + length * .040)
            except ProtocolError as exc:
                raise ProtocolError(f"Error at the end of the cassette signal after {length} bytes: {exc}") from exc
            self.emit("log", f"Cassette signal ended: {length} bytes; continuous stream")
        else:
            self.emit("log", f"Send complete: {length} bytes; block pause {int(block_pause * 1000)} ms")

    def _receive(self):
        self.cancel_requested.clear()
        self._sync()
        self._write((SOH, 7))
        self._response()
        self.emit("log", "Waiting for CSAVE…")
        deadline = time.monotonic() + 120
        while True:
            if self.cancel_requested.is_set():
                self._cancel_receive()
            try:
                start = self._read(.25)
            except ProtocolError:
                if time.monotonic() > deadline:
                    raise ProtocolError("Nothing received within 120 s. Did you enter CSAVE on the pocket computer?") from None
                continue
            if start == SOH:
                self._dispatch(self._read(1))   # e.g. a diagnostic message before the data
                continue
            break
        if start == NAK:
            raise ProtocolError(f"Arduino error {self._read(1)}")
        if start != STX:
            raise ProtocolError(f"Received 0x{start:02X} instead of STX")
        output = bytearray()
        while True:
            value = self._read(5)
            if value == DLE:
                value = self._read(1)
            elif value == ETX:
                break
            elif value == NAK:
                raise ProtocolError(f"Arduino error {self._read(1)}")
            elif value == CAN:
                raise ProtocolError("Receive cancelled")
            output.append(value)
            if len(output) > 65535:
                raise ProtocolError("Cassette is too long")
        tape = bytes(output)
        self.emit("received", tape)
        self.emit("log", f"CSAVE received: {len(tape)} bytes")

    # ---- E series (PC-E500, PC-E220): one block per command, see docs/E-SERIES-TAPE-FORMAT.md ----

    def _send_e(self, blocks, sync=etape.DEFAULT_SYNC, pause_after_header=None, pause_between_data=None):
        """Sends the blocks of a cassette file of the E series (etape.build) with the sync tone and the pauses of the real devices."""
        if not self.tape_e_send:
            raise ProtocolError("The E series on cassette needs the newer firmware: its identification must contain "
                                "'tape E-series send'. Flash SharpStreamSafe from the firmware folder.")
        if not blocks or any(not 1 <= len(block) <= 65535 for block in blocks):
            raise ProtocolError("Invalid cassette blocks")
        periods = round(sync / etape.SHORT_PERIOD)
        if not 1 <= periods <= 65535:
            raise ProtocolError(f"The sync tone of {sync:g} s is not possible (0.001 to 22 s)")
        if pause_after_header is None:
            pause_after_header = etape.PAUSE_AFTER_HEADER
        if pause_between_data is None:
            pause_between_data = etape.PAUSE_BETWEEN_DATA
        for number, block in enumerate(blocks):
            pattern = etape.START_PATTERN["header" if number == 0 else "data"]
            self.emit("log", f"E series: block {number + 1}/{len(blocks)}, {len(block)} bytes, sync {sync:g} s")
            self._sync()
            self._write((SOH, 10, periods & 255, periods >> 8, pattern, len(block) & 255, len(block) >> 8))
            try:
                self._response(5)
            except ProtocolError as exc:
                raise ProtocolError(f"E series command, block {number + 1}: {exc}") from exc
            for offset in range(0, len(block), 64):
                self._write(block[offset:offset + 64])
                try:
                    self._response(30)      # the ACK of a packet comes when 64 places of the ring buffer are free again
                except ProtocolError as exc:
                    raise ProtocolError(f"E series block {number + 1}, bytes {offset + 1}-{min(len(block), offset + 64)}: {exc}") from exc
            try:
                # ETX follows the last period of the block; the sync tone comes first
                self._expect(ETX, 15 + periods * etape.SHORT_PERIOD + len(block) * .01)
            except ProtocolError as exc:
                raise ProtocolError(f"E series block {number + 1}: no confirmation at the end of the signal: {exc}") from exc
            if number + 1 < len(blocks):
                time.sleep(pause_after_header if number == 0 else pause_between_data)
        self.emit("log", f"E series: {len(blocks)} blocks sent")

    def _receive_e(self, wait=120):
        """Receives a cassette file of the E series (CSAVE, CSAVE M, SAVE "CAS:"): block after block until nothing arrives
        for E_BLOCK_WAIT seconds, or until the file is complete (etape.is_complete). Emits "received_e" with the list of blocks (data and checksum bytes, as etape.parse_blocks wants them)."""
        if not self.tape_e_receive:
            raise ProtocolError("Receiving from the E series needs the newer firmware: its identification must contain "
                                "'tape E-series send/receive'. Flash SharpStreamSafe from the firmware folder.")
        self.cancel_requested.clear()
        wait = max(1, min(255, int(wait)))
        blocks = []
        self.emit("log", "Waiting for CSAVE…")
        while True:
            seconds = wait if not blocks else E_BLOCK_WAIT
            self._sync()
            self._write((SOH, 11, seconds))
            self._response(5)
            frame = self._read_e_frame(seconds + 10)
            if frame is None:                                   # nothing arrived
                if blocks:
                    break
                raise ProtocolError(f"Nothing received within {seconds} s. Did you enter CSAVE on the pocket computer?")
            if len(frame) < 3 or frame[0] not in (20, 40):
                raise ProtocolError("The Arduino sent a damaged block")
            blocks.append(frame[1:])
            self.emit("log", f"E series: block {len(blocks)} received, {len(frame) - 1} bytes")
            if etape.is_complete(blocks):                       # the header says that nothing follows: do not wait for another block
                break
        self.emit("received_e", blocks)
        self.emit("log", f"CSAVE received: {len(blocks)} blocks, {sum(len(block) for block in blocks)} bytes")

    def _read_e_frame(self, timeout):
        """Waits for the frame of one block; None when the Arduino reports that no signal came."""
        deadline = time.monotonic() + timeout
        while True:
            if self.cancel_requested.is_set():
                self._cancel_receive()
            try:
                start = self._read(.25)
            except ProtocolError:
                if time.monotonic() > deadline:
                    raise ProtocolError("The Arduino did not answer while waiting for the cassette signal") from None
                continue
            if start == SOH:
                self._dispatch(self._read(1))
                continue
            break
        if start == NAK:
            code = self._read(1)
            if code == 1:
                return None
            if code == 2:
                raise ProtocolError("Receive cancelled")
            if code == 5:
                raise ProtocolError("The cassette signal could not be read (start pattern or byte framing wrong)")
            raise ProtocolError(f"Arduino error {code}")
        if start != STX:
            raise ProtocolError(f"Received 0x{start:02X} instead of STX")
        frame = bytearray()
        while True:
            value = self._read(5)
            if value == DLE:
                value = self._read(1)
            elif value == ETX:
                return bytes(frame)
            elif value == NAK:
                raise ProtocolError(f"Arduino error {self._read(1)} in the middle of a block")
            frame.append(value)
            if len(frame) > 65536:
                raise ProtocolError("The block is too long")

    def _cancel_receive(self):
        """Tells the firmware to stop waiting and takes its answer, then reports the cancel."""
        self._write((CAN,))
        self.serial.timeout = .5
        while self.serial.read(16):
            pass
        raise ProtocolError("Receive cancelled")

    def _read_frame(self):
        """Reads one STX ... ETX frame (DLE-escaped) that the Arduino relays from the Sharp."""
        start = self._read(5)
        if start == NAK:
            raise ProtocolError(f"Arduino error {self._read(1)}")
        if start != STX:
            raise ProtocolError(f"Received 0x{start:02X} instead of STX")
        frame = bytearray()
        while True:
            value = self._read(5)
            if value == DLE:
                value = self._read(1)
            elif value == ETX:
                return bytes(frame)
            elif value == NAK:
                raise ProtocolError(f"Arduino error {self._read(1)}")
            elif value == CAN:
                raise ProtocolError("Disk command cancelled")
            frame.append(value)
            if len(frame) > 4096:
                raise ProtocolError("Disk command is too long")

    def _disk_command(self):
        """The Sharp selected the CE-140F disk drive: read its command frame completely
        (so the serial stream stays in step), log it, and send the emulation's reply."""
        frame = self._read_frame()
        if self.debug_print:
            self.emit("log", f"Disk command ({len(frame)} bytes): {frame.hex(' ').upper() or '-'}")
        data, capture = self.disk.process_command(frame)
        if self.disk.unknown_command and not self.debug_print:
            # a command that is not implemented: show its frame so that it can be analysed
            self.emit("log", f"  frame ({len(frame)} bytes): {frame.hex(' ').upper()}")
        self._disk_response(data, capture)

    def _disk_response(self, data, capture):
        self._last_reply_length = len(data)
        self._write((SOH, 8, 0xFF if capture else 0, len(data) & 255, len(data) >> 8))
        self._response(10)
        if not data:
            # The firmware counts the empty buffer as a block and acknowledges a second time (Manager.ino,
            # ReadByte); take that acknowledgement so that it does not shift the following ones.
            try:
                self._response(.5)
            except ProtocolError:
                pass
        for offset in range(0, len(data), 64):
            self._write(data[offset:offset + 64])
            self._response(10)

    def _printer_character(self, code):
        """Converts a raw printer code to ASCII for the selected pocket computer."""
        if not self.raw_print:
            return code           # older firmware: it has converted the code already
        if self.print_style == "shifted":
            return code >> 1      # the PC-1260/61/62 send every code shifted left by one bit
        if self.print_style == "ce126":
            if code == 0xF0:
                return 0x30       # digit zero (printed with a slash)
            if code == 0x30:
                return 0x4F       # letter O
        return code

    def _dispatch(self, command):
        """Handles a message the Arduino sends on its own; command is the byte after SOH."""
        if command == 2:
            self._write((ACK,))
        elif command == 3:
            code = self._read(1)
            if self.debug_print:
                self.emit("log", f"Device select: 0x{code:02X}")
        elif command == 4:
            character = self._read(1)
            if self.debug_print:
                self.emit("log", f"Print code: 0x{character:02X}")
            character = self._printer_character(character)
            if character not in PRINTER_CONTROL_CODES:   # control codes, not text
                self.emit("print", "\n" if character == 13 else chr(character))
        elif command == 5:
            self.emit("log", f"Data: {self._read(1):02X}")
        elif command == 8:
            self._disk_command()
        elif command == 9:
            kind, value = self._read(1), self._read(1)
            if kind == 7:                      # carries a 16 bit count; always read it to stay in step
                count = (self._read(1) << 8) | self._read(1)
            if kind == 8:
                # the pocket computer stopped reading a disk reply: shown always, it tells the reply length is wrong
                self.emit("log", f"Arduino: the pocket computer accepted only {value} of "
                                 f"{self._last_reply_length} bytes of the disk reply")
                self.disk.reply_rejected()
            elif not self.debug_print:
                pass
            elif kind == 1:
                self.emit("log", f"Arduino: device code 0x{value:02X} selected but not answered")
            elif kind == 2:
                step = "BUSY high" if value >> 4 == 1 else "BUSY low"
                self.emit("log", f"Arduino: printer handshake failed at bit {value & 15} "
                                 f"while waiting for {step}")
            elif kind == 3:
                self.emit("log", f"Arduino: device select failed at bit {value & 15} (error {value >> 4})")
            elif kind == 5:
                if value == 0xFF:
                    self.emit("log", "Arduino: CSAVE started without a readable device select")
                else:
                    self.emit("log", f"Arduino: CSAVE device select 0x{value:02X}")
            elif kind == 7:
                self._histogram[value] = count
                if value == 31:
                    shown = " ".join(f"{index * 16}:{self._histogram[index]}"
                                     for index in sorted(self._histogram) if self._histogram[index])
                    self.emit("log", f"Arduino: cycle length histogram (us:count) {shown}")
                    self._histogram = {}
            elif kind == 6:
                self.emit("log", f"Arduino: cassette sync error after {value} bytes")
            elif kind == 4:
                names = ("BUSY", "DOUT", "XOUT", "DIN", "SEL2", "SEL1", "ACK")
                now = time.monotonic()
                gap = int((now - self._last_pins) * 1000) if self._last_pins else 0
                self._last_pins = now
                self.emit("log", f"Pins +{gap} ms: " +
                          " ".join(f"{name}={(value >> bit) & 1}" for bit, name in enumerate(names)))
            else:
                self.emit("log", f"Arduino debug: kind {kind}, value {value}")
        else:
            self._write((NAK, 3))
            self.emit("log", f"Unsupported Arduino command: {command}")

    def _idle(self):
        self.serial.timeout = .08
        raw = self.serial.read(1)
        if not raw:
            return
        value = raw[0]
        if value == SYN:
            self._write((SYN,))
        elif value == SOH:
            self._dispatch(self._read(1))
        elif value == NAK:
            # The Arduino reports a failure on its own, e.g. when the pocket computer stopped
            # in the middle of a disk reply. The error code that follows can be 1, which is
            # also the value of SOH, so it has to be consumed here.
            try:
                code = self._read(1)
            except ProtocolError:
                code = None
            meaning = {1: "timeout", 2: "cancelled", 3: "unexpected data", 4: "overflow",
                       5: "sync error", 6: "checksum"}.get(code, "unknown")
            self.emit("log", f"Arduino: a transfer to the pocket computer failed ({meaning}, error {code})")
        else:
            self._write((NAK, 3))

    def _run(self):
        while self.alive:
            try:
                action, args = self.commands.get(timeout=.08 if self.serial else .5)
            except queue.Empty:
                if self.serial:
                    try:
                        self._idle()
                    except Exception as exc:
                        self.emit("error", str(exc))
                        self._disconnect()
                continue
            if action == "quit":
                self.alive = False
                self._disconnect()
                break
            try:
                if action == "connect":
                    self._connect(*args)
                elif action == "disconnect":
                    self._disconnect()
                else:
                    if not self.serial:
                        raise ProtocolError("Not connected: connect the Arduino first.")
                    {"ping": self._ping, "send": self._send, "receive": self._receive,
                     "send_e": self._send_e, "receive_e": self._receive_e}[action](*args)
                self.emit("done", action)
            except Exception as exc:
                self.emit("error", f"{action}: {exc}")
                if action in ("send", "send_e"):
                    # A partial tape command can leave the Arduino busy.
                    # Force a new connection, which can reset it through RTS.
                    self._disconnect()
                self.emit("done", action)

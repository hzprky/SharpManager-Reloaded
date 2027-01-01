"""Cassette files of the Sharp E series (PC-E500, PC-E220): blocks, headers, checksums and the tape signal.

Copyright 2026-2027 Christian Becker (SharpManager Reloaded)
Licensed under the Apache License, Version 2.0; see LICENSE and NOTICE in the top folder of the package.

Added 23 December 2026. The format was measured on real recordings, see ../docs/E-SERIES-TAPE-FORMAT.md; the recordings are in
../docs/measurements/e-series-tape-48khz/. This module needs no Arduino: it builds and splits the blocks of a file, writes the
tape signal as a WAV file and decodes a recording back into blocks. The Arduino firmware does not send or receive this format yet.

A file on tape is a header block of 50 bytes (48 bytes and the checksum) followed by one or more data blocks:

* CSAVE (BASIC program, type 0x02) and CSAVE M (memory area, type 0x01): exactly one data block of any length.
* SAVE "CAS:NAME" and OPEN "CAS:NAME" (type 0x04, a file of the file control system): any number of data blocks of 256 bytes;
  the text of the file ends with the byte 0x1A.

The last two bytes of every block are the checksum: the number of set bits of all bytes before them, high byte first.
"""

import array
import re
import struct
import wave
from dataclasses import dataclass

TYPE_MEMORY = 0x01        # CSAVE M: a memory area
TYPE_BASIC = 0x02         # CSAVE: a BASIC program in the internal code
TYPE_FILE = 0x04          # SAVE "CAS:..." and OPEN "CAS:...": a file of the file control system, in blocks of 256 bytes
TYPES = (TYPE_MEMORY, TYPE_BASIC, TYPE_FILE)

HEADER_BYTES = 48         # the header without its checksum
NAME_BYTES = 16
FILE_BLOCK = 256          # data bytes of a type 0x04 block
END_OF_FILE = 0x1A
NO_ENTRY = 0xFFFFFF       # entry address of CSAVE M without the third parameter
BASIC_HEAD = 18           # bytes in front of a BASIC program in block 2 of the PC-E500
BASIC_SIZE_PLUS = 33      # the size field in that head is the data length plus &21
E500_HEAD = bytes.fromhex("ff 00 00 00 34 00 00")      # the first 7 bytes of that head; the size follows
E220_HEAD = bytes.fromhex("ff 00 03") + bytes(9)         # the PC-E220 head: no size, 12 bytes; no 0d before and no ff after the lines
LINE_START = 0x0D         # E500: before the first line of a program
PROGRAM_END = 0xFF        # E500: behind the last line

# The signal (measured): bit 0 is one short period, bit 1 one long period; the real devices have 336 and 825 microseconds
SHORT_PERIOD = 336e-6
LONG_PERIOD = 825e-6
START_PATTERN = {"header": 40, "data": 20}       # periods of bit 1, then the same number of bit 0, behind the sync
DEFAULT_SYNC = 5.0        # seconds of sync in front of a block (the real devices use 3.4 to 8.7, bin2wav 2.15)
PAUSE_AFTER_HEADER = 3.1  # seconds of silence the real PC-E500 leaves between the blocks of its files
PAUSE_BETWEEN_DATA = 5.1


class EtapeError(Exception):
    """A block or a file of the E series that is not valid."""


# ---------------------------------------------------------------- checksum and blocks

def checksum(data):
    """The number of set bits of all bytes, as it ends every block (16 bits)."""
    return sum(bin(byte).count("1") for byte in data) & 0xFFFF


def with_checksum(data):
    """The data with the two checksum bytes (high byte first) behind it: one block as it is sent."""
    return bytes(data) + struct.pack(">H", checksum(data))


def block_data(block):
    """The data of a received block without the checksum; EtapeError when the checksum does not match."""
    if len(block) < 2:
        raise EtapeError("a block needs at least the 2 bytes of the checksum")
    data, stored = block[:-2], struct.unpack(">H", block[-2:])[0]
    if checksum(data) != stored:
        raise EtapeError(f"checksum {stored} in the block, counted {checksum(data)}")
    return bytes(data)


# ---------------------------------------------------------------- names

def tape_name(name):
    """The name of a CSAVE or CSAVE M file: capital letters, at most 16 characters of printable ASCII."""
    name = name.upper()
    if len(name) > NAME_BYTES:
        raise EtapeError(f"The name {name!r} has more than {NAME_BYTES} characters.")
    if any(not 0x20 <= ord(char) <= 0x7E for char in name):
        raise EtapeError(f"The name {name!r} has characters that are not printable ASCII.")
    return name


def file_name(name):
    """The name of a file of the file control system as NAME or NAME.EXT: capitals, at most 8 characters and 3 of extension."""
    name = tape_name(name)
    stem, _, extension = name.partition(".")
    if len(stem) > 8 or len(extension) > 3 or "." in extension:
        raise EtapeError(f"The file name {name!r} must be at most 8 characters, a point and at most 3 characters.")
    return f"{stem}.{extension}" if extension else stem


def _field_16(name):
    return name.encode("ascii").ljust(NAME_BYTES, b" ")


def _file_field(name):
    stem, _, extension = name.partition(".")
    return stem.encode("ascii").ljust(8, b" ") + b" " * 5 + extension.encode("ascii").ljust(3, b" ")


# ---------------------------------------------------------------- a file

@dataclass
class TapeFile:
    """What is on the tape.

    kind: TYPE_BASIC, TYPE_MEMORY or TYPE_FILE.
    name: the name; for a TYPE_FILE file NAME.EXT.
    data: BASIC: the program lines in the internal code (line number high byte first, length, code, 0d), without the head
          and the marks around them; memory area: the bytes; file: the content up to the end mark 0x1A (not included).
    start, entry: CSAVE M only, the start address and the entry address (None when the third parameter was not given).
    device: BASIC only, "E500" or "E220" (the head of the data differs).
    """
    kind: int
    name: str
    data: bytes
    start: int = 0
    entry: int = None
    device: str = "E500"


def build_basic(name, lines, device="E500"):
    """The blocks of a CSAVE file: [header block, data block], both with their checksums."""
    if device not in ("E500", "E220"):
        raise EtapeError("The device is E500 or E220.")
    if device == "E500":
        body_size = BASIC_HEAD + 1 + len(lines) + 1
        head = E500_HEAD + struct.pack("<I", body_size + BASIC_SIZE_PLUS)[:3] + bytes(BASIC_HEAD - len(E500_HEAD) - 3)
        body = head + bytes((LINE_START,)) + lines + bytes((PROGRAM_END,))
    else:
        body = E220_HEAD + lines
    header = _header(TYPE_BASIC, tape_name(name), len(body))
    header[24] = 1
    return [with_checksum(header), with_checksum(body)]


def build_memory(name, data, start, entry=None):
    """The blocks of a CSAVE M file."""
    if not 0 <= start <= 0xFFFFFF or not 0 <= start + len(data) - 1 <= 0xFFFFFF:
        raise EtapeError("The memory area is outside the 24 bit address range.")
    header = _header(TYPE_MEMORY, tape_name(name), len(data))
    header[20:22] = struct.pack("<H", start & 0xFFFF)
    header[30] = start >> 16
    entry = NO_ENTRY if entry is None else entry
    header[22:24] = struct.pack("<H", entry & 0xFFFF)
    header[31] = entry >> 16
    return [with_checksum(header), with_checksum(data)]


def build_file(name, text):
    """The blocks of a file of the file control system: the header and the data in blocks of 256 bytes.

    The end mark 0x1A follows the data; the rest of the last block is filled with zeros (the real device leaves old buffer
    content there, which nobody reads)."""
    name = file_name(name)
    header = bytearray(HEADER_BYTES)
    header[0] = TYPE_FILE
    header[1:17] = _file_field(name)
    header[17] = 0x0D
    header[24] = TYPE_FILE
    padded = bytes(text) + bytes((END_OF_FILE,))
    padded += bytes(-len(padded) % FILE_BLOCK)
    blocks = [with_checksum(header)]
    blocks += [with_checksum(padded[i:i + FILE_BLOCK]) for i in range(0, len(padded), FILE_BLOCK)]
    return blocks


def _header(kind, name, size):
    """The 48 bytes of a header of CSAVE and CSAVE M: type, name, 0d and the 3 bytes of the size."""
    if not 0 <= size <= 0xFFFFFF:
        raise EtapeError("The data are longer than 16 MB.")
    header = bytearray(HEADER_BYTES)
    header[0] = kind
    header[1:17] = _field_16(name)
    header[17] = 0x0D
    header[18:20] = struct.pack("<H", size & 0xFFFF)
    header[29] = size >> 16
    return header


def parse_blocks(blocks):
    """A TapeFile from the received blocks (each with its checksum); EtapeError when the checksum or the structure is wrong."""
    if len(blocks) < 2:
        raise EtapeError("A file has a header block and at least one data block.")
    header = block_data(blocks[0])
    if len(header) != HEADER_BYTES:
        raise EtapeError(f"The header has {len(header)} bytes instead of {HEADER_BYTES}.")
    kind = header[0]
    if kind not in TYPES:
        raise EtapeError(f"Unknown type {kind:#04x} of the file.")
    if kind == TYPE_FILE:
        return _parse_file(header, blocks[1:])
    if len(blocks) != 2:
        raise EtapeError("A CSAVE or CSAVE M file has one data block.")
    size = header[18] | header[19] << 8 | header[29] << 16
    body = block_data(blocks[1])
    if len(body) != size:
        raise EtapeError(f"The header says {size} bytes, the data block has {len(body)}.")
    name = header[1:17].decode("ascii", "replace").rstrip(" ")
    if kind == TYPE_MEMORY:
        start = header[20] | header[21] << 8 | header[30] << 16
        entry = header[22] | header[23] << 8 | header[31] << 16
        return TapeFile(kind, name, body, start, None if entry == NO_ENTRY else entry)
    return _parse_basic(name, body)


def is_complete(blocks):
    """True when the blocks received so far are a whole file, so that nothing more has to be waited for: CSAVE and CSAVE M have the
    header and one data block, a file of type 04 ends with the block that holds the end mark 1a. A damaged block counts as not complete."""
    try:
        if len(blocks) < 2:
            return False
        header = block_data(blocks[0])
        if len(header) != HEADER_BYTES or header[0] not in TYPES:
            return False
        if header[0] != TYPE_FILE:
            return len(blocks) == 2
        return bytes((END_OF_FILE,)) in block_data(blocks[-1])
    except EtapeError:
        return False


def _parse_basic(name, body):
    if body[:3] == E220_HEAD[:3]:
        return TapeFile(TYPE_BASIC, name, body[len(E220_HEAD):], device="E220")
    if body[:len(E500_HEAD)] != E500_HEAD or len(body) < BASIC_HEAD + 2:
        raise EtapeError("The head of the BASIC program is not one of the PC-E500 or the PC-E220.")
    size = body[7] | body[8] << 8 | body[9] << 16
    if size != len(body) + BASIC_SIZE_PLUS:
        raise EtapeError(f"The size field in the head is {size}, expected {len(body) + BASIC_SIZE_PLUS}.")
    if body[BASIC_HEAD] != LINE_START or body[-1] != PROGRAM_END:
        raise EtapeError("The program lines are not framed by 0d and ff.")
    return TapeFile(TYPE_BASIC, name, body[BASIC_HEAD + 1:-1])


def _parse_file(header, blocks):
    stem = header[1:9].decode("ascii", "replace").rstrip(" ")
    extension = header[14:17].decode("ascii", "replace").rstrip(" ")
    data = b"".join(block_data(block) for block in blocks)
    end = data.find(bytes((END_OF_FILE,)))
    if end < 0:
        raise EtapeError("The data of the file have no end mark 1a.")
    return TapeFile(TYPE_FILE, f"{stem}.{extension}" if extension else stem, data[:end])


def build(tape_file):
    """The blocks of a TapeFile."""
    if tape_file.kind == TYPE_BASIC:
        return build_basic(tape_file.name, tape_file.data, tape_file.device)
    if tape_file.kind == TYPE_MEMORY:
        return build_memory(tape_file.name, tape_file.data, tape_file.start, tape_file.entry)
    return build_file(tape_file.name, tape_file.data)


# ---------------------------------------------------------------- the signal

def _bits(block):
    for byte in block:
        yield 1                                  # start bit
        for shift in range(7, -1, -1):
            yield byte >> shift & 1


def signal(blocks, sync=DEFAULT_SYNC, pause_after_header=None, pause_between_data=None, tail=0.2):
    """The tape signal of a file as a list of items: a float is the duration of one period of the tone in seconds, a tuple
    ("silence", seconds) is a pause. Block 1 gets 40 + 40 start periods, every other block 20 + 20."""
    if pause_after_header is None:
        pause_after_header = PAUSE_AFTER_HEADER
    if pause_between_data is None:
        pause_between_data = PAUSE_BETWEEN_DATA
    items = []
    for number, block in enumerate(blocks):
        count = round(sync / SHORT_PERIOD)
        pattern = START_PATTERN["header" if number == 0 else "data"]
        items += [SHORT_PERIOD] * count + [LONG_PERIOD] * pattern + [SHORT_PERIOD] * pattern + [LONG_PERIOD]
        items += [LONG_PERIOD if bit else SHORT_PERIOD for bit in _bits(block)]
        items.append(SHORT_PERIOD)                   # a last edge ends the period of the last bit; the real E220 sends it too
        if number + 1 < len(blocks):
            items.append(("silence", pause_after_header if number == 0 else pause_between_data))
    items.append(("silence", tail))
    return items


def write_wav(path, blocks, sync=DEFAULT_SYNC, rate=48000, amplitude=26000, **pauses):
    """Write the tape signal of the blocks as a mono 16 bit WAV file. sync is the seconds of sync before every block."""
    samples = array.array("h")
    clock = 0.0                                    # seconds written so far, so that rounding does not add up
    for item in signal(blocks, sync, **pauses):
        if isinstance(item, tuple):
            clock += item[1]
            samples.extend(array.array("h", bytes(2 * (round(clock * rate) - len(samples)))))
            continue
        high_end = round((clock + item / 2) * rate)
        clock += item
        low_end = round(clock * rate)
        samples.extend(array.array("h", [amplitude]) * (high_end - len(samples)))
        samples.extend(array.array("h", [-amplitude]) * (low_end - len(samples)))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples.tobytes() if _LITTLE_ENDIAN else _swapped(samples))


_LITTLE_ENDIAN = struct.pack("<H", 1) == struct.pack("=H", 1)


def _swapped(samples):
    swapped = array.array("h", samples)
    swapped.byteswap()
    return swapped.tobytes()


def _edges(path):
    """The times in seconds of the rising edges of the recording; a moving average removes a DC offset, a hysteresis of 10 % of
    the peak level avoids false edges from noise."""
    with wave.open(str(path), "rb") as source:
        rate, channels, width = source.getframerate(), source.getnchannels(), source.getsampwidth()
        raw = source.readframes(source.getnframes())
    if width == 1:
        samples = array.array("h", [(byte - 128) * 256 for byte in raw])
    elif width == 2:
        samples = array.array("h", raw)
        if not _LITTLE_ENDIAN:
            samples.byteswap()
    else:
        raise EtapeError("Only 8 bit and 16 bit WAV files can be read.")
    samples = samples[::channels]
    average, state, edges, deviations = 0.0, 0, [], []
    for sample in samples:
        average += (sample - average) * 0.001
        deviations.append(sample - average)
    peak = max(max(deviations), -min(deviations)) if deviations else 0
    threshold = max(200.0, peak * 0.1)
    for index, value in enumerate(deviations):
        if state <= 0 and value > threshold:
            state = 1
            edges.append(index / rate)
        elif state >= 0 and value < -threshold:
            state = -1
    return edges


def read_wav_blocks(path):
    """The blocks of a recording of the tape signal, each with its checksum (not checked). EtapeError when none is found."""
    edges = _edges(path)
    periods = [(later - earlier) * 1e6 for earlier, later in zip(edges, edges[1:])]
    spans, begin = [], 0
    for index, period in enumerate(periods):
        if period > 50000:                           # a pause of more than 50 ms ends a block
            spans.append((begin, index))
            begin = index + 1
    spans.append((begin, len(periods)))
    blocks = []
    for begin, end in spans:
        bits = "".join("1" if period >= 580 else "0" for period in periods[begin:end + 1] if 200 < period < 1500)
        match = re.search(r"1{15,}0{15,}", bits)
        if end - begin < 500 or match is None:
            continue
        rest = bits[match.end():]
        if rest[:1] != "1":
            continue
        rest, block, index = rest[1:], bytearray(), 0
        while index + 9 <= len(rest) and rest[index] == "1":      # start bit 1, then 8 bits, most significant first
            block.append(int(rest[index + 1:index + 9], 2))
            index += 9
        blocks.append(bytes(block))
    if not blocks:
        raise EtapeError("No tape signal of the E series found in the recording.")
    return blocks


def read_wav(path):
    """The TapeFile in a recording of a PC-E500 or PC-E220 (or of a WAV file made with bin2wav or write_wav)."""
    return parse_blocks(read_wav_blocks(path))


def describe(tape_file):
    kinds = {TYPE_BASIC: "BASIC program", TYPE_MEMORY: "memory area", TYPE_FILE: "file"}
    text = f"{kinds[tape_file.kind]} {tape_file.name!r}, {len(tape_file.data)} bytes"
    if tape_file.kind == TYPE_MEMORY:
        text += f", start &{tape_file.start:05X}" + ("" if tape_file.entry is None else f", entry &{tape_file.entry:05X}")
    if tape_file.kind == TYPE_BASIC:
        text += f", {tape_file.device}"
    return text


if __name__ == "__main__":
    import sys
    for argument in sys.argv[1:]:
        print(f"{argument}: {describe(read_wav(argument))}")

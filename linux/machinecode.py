"""Machine code files for the CE-140F: build and read the 16-byte header.

Copyright 2026-2027 Christian Becker (SharpManager Reloaded)
Licensed under the Apache License, Version 2.0; see LICENSE and NOTICE in the top folder of the package.

Added 13 December 2026. See LICENSE-SharpManager.txt.
Format (measured on a real PC-1403H with a CE-140F, see ../docs/FILE-FORMATS.md): a binary file starts with
FF 20 00 00, the type (10 machine code, 21 tokenized BASIC), the length of the data (2 bytes, low byte first),
the load address (bank byte 00, low byte, high byte), the execution address (the same, 0 = none) and 00 00 0F;
the data follow. There is no end marker: the length ends machine code.
"""

import os
import re

HEADER_SIZE = 16
TYPE_MACHINE_CODE = 0x10
TYPE_BASIC = 0x21
MAX_ADDRESS = 0xFFFF


def parse_address(text, digits=4):
    """A hexadecimal address as typed by the user: F100, &F100, 0xF100 or $F100. Empty text is None. `digits` is the most that
    are allowed: 4 for the 16 bit models, 5 for the PC-E500 (for example &B80E8)."""
    text = (text or "").strip()
    if not text:
        return None
    for prefix in ("&", "$", "0x", "0X"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    if not re.fullmatch(r"[0-9A-Fa-f]{1,%d}" % digits, text):
        raise ValueError(f"An address is 1 to {digits} hexadecimal digits, for example &F100.")
    return int(text, 16)


def build_header(length, load, entry=None):
    """The 16-byte header of a machine code file; entry None (or 0) means: do not start the program after LOAD M."""
    entry = entry or 0
    return bytes([0xFF, 0x20, 0x00, 0x00, TYPE_MACHINE_CODE, length & 255, length >> 8,
                  0x00, load & 255, load >> 8, 0x00, entry & 255, entry >> 8, 0x00, 0x00, 0x0F])


def check_block(data, load):
    """Raises a ValueError in words for the user unless `data` fits into memory at the address `load`."""
    if not 1 <= len(data) <= MAX_ADDRESS:
        raise ValueError("The file must contain between 1 and 65535 bytes." if data else "The file is empty.")
    if load is None:
        raise ValueError("Enter the load address (hexadecimal), for example &F100.")
    if not 0 <= load <= MAX_ADDRESS:
        raise ValueError("The load address must be between &0000 and &FFFF.")
    if load + len(data) - 1 > MAX_ADDRESS:
        raise ValueError(f"The block of {len(data)} bytes would end at &{load + len(data) - 1:X}, behind &FFFF.")


def make_machine_code_file(data, load, entry=None):
    """The content of a file for LOAD M: the header followed by the raw data."""
    check_block(data, load)
    if entry is not None and not 0 <= entry <= MAX_ADDRESS:
        raise ValueError("The start address must be between &0000 and &FFFF.")
    return build_header(len(data), load, entry) + bytes(data)


def parse_header(content):
    """Describes a binary file made by SAVE or SAVE M, or None if the content has no such header."""
    if len(content) < HEADER_SIZE or content[:4] != b"\xff\x20\x00\x00" or content[15] != 0x0F:
        return None
    kind = content[4]
    if kind not in (TYPE_MACHINE_CODE, TYPE_BASIC):
        return None
    info = {"kind": "machine code" if kind == TYPE_MACHINE_CODE else "BASIC", "size": len(content) - HEADER_SIZE}
    if kind == TYPE_MACHINE_CODE:
        info["length"] = content[5] | content[6] << 8
        info["load"] = content[8] | content[9] << 8
        info["entry"] = (content[11] | content[12] << 8) or None
    return info


def describe(info):
    """One line for the user about parse_header()."""
    if info["kind"] == "BASIC":
        return "tokenized BASIC program"
    start = f", start &{info['entry']:04X}" if info["entry"] else ", no start address"
    last = info["load"] + info["length"] - 1
    span = f" to &{last:04X}" if info["length"] and last <= MAX_ADDRESS else ""
    return f"machine code, {info['length']} bytes at &{info['load']:04X}{span}{start}"


def name_problem(name):
    """Why name is not a file name the pocket computer can use (8 characters, optional dot and up to 3), or None."""
    stem, dot, ext = name.partition(".")
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,8}", stem) or (dot and not re.fullmatch(r"[A-Za-z0-9_\-]{0,3}", ext)):
        return "Use up to 8 letters, digits, - or _, optionally followed by a dot and up to 3 more, for example MONITOR.BIN."
    return None


def suggest_name(path):
    """A disk file name for a raw file: the capitalised name cut to 8 characters, with the extension .BIN."""
    stem = re.sub(r"[^A-Za-z0-9_\-]", "", os.path.splitext(os.path.basename(path))[0])[:8].upper() or "PROGRAM"
    return stem + ".BIN"


def existing_name(folder, name):
    """The file in folder that has this name ignoring case (the drive ignores case), or None."""
    for entry in os.listdir(folder):
        if entry.lower() == name.lower():
            return entry
    return None

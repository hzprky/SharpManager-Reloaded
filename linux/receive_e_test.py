#!/usr/bin/env python3
"""Hardware test tool: receives a cassette file from a PC-E500 or PC-E220 through the Arduino (firmware command 11).

Copyright 2026-2027 Christian Becker (SharpManager Reloaded)
Licensed under the Apache License, Version 2.0; see LICENSE and NOTICE in the top folder of the package.

Not part of the application. It needs the firmware of package 2026-12-23_10 or newer (the connection line ends with
"tape E-series send/receive") and etape.py in the same folder.

    python3 receive_e_test.py /dev/ttyUSB0                      # then enter CSAVE "TEST" (or CSAVE M "VAR",&B80E8,&B80FF) on the pocket computer
    python3 receive_e_test.py /dev/ttyUSB0 --wav out.wav        # also writes the signal of what was received as a WAV file
    python3 receive_e_test.py /dev/ttyUSB0 --wait 60            # seconds to wait for the CSAVE (default 120, at most 255)

Start this tool first, then CSAVE on the pocket computer. The tool receives block after block until nothing arrives for 15 seconds.
"""

import argparse
import sys
import time

import etape

SOH, STX, ETX, ACK, DLE, NAK, SYN, CAN = 1, 2, 3, 6, 16, 21, 22, 24
COMMAND_RECEIVE_E = 11
ERRORS = {1: "timeout (no signal)", 2: "cancelled", 3: "unexpected data", 5: "sync error (start pattern or byte framing)"}


class Failure(Exception):
    def __init__(self, code):
        super().__init__(ERRORS.get(code, f"error {code}"))
        self.code = code


def read_byte(port, timeout):
    port.timeout = timeout
    value = port.read(1)
    if not value:
        raise SystemExit("No answer from the Arduino.")
    return value[0]


def synchronize(port):
    for _ in range(11):
        port.reset_input_buffer()
        port.write(bytes([SYN]))
        port.flush()
        port.timeout = 1
        if SYN in port.read(8):
            port.timeout = .05
            while port.read(16):
                pass
            return
        time.sleep(.3)
    raise SystemExit("Cannot synchronize with the Arduino. Check the port and that the firmware is flashed.")


def message(port, verbose):
    """The Arduino reports on its own after SOH: device select, diagnostics."""
    command = read_byte(port, 1)
    if command == 9:
        kind, value = read_byte(port, 1), read_byte(port, 1)
        if kind == 7:
            read_byte(port, 1)
            read_byte(port, 1)
        text = {5: "device select 0x%02X" % value if value != 0xFF else "no device select (the pocket computer sent none)",
                6: "cassette error detail: %d" % value}.get(kind, f"debug kind {kind}, value {value}")
        if verbose or kind in (5, 6):
            print("  Arduino:", text)
    elif command == 3:
        print("  Arduino: device select 0x%02X" % read_byte(port, 1))
    elif command in (4, 5):
        read_byte(port, 1)


def receive_block(port, wait):
    synchronize(port)
    port.write(bytes([SOH, COMMAND_RECEIVE_E, wait]))
    port.flush()
    deadline = time.monotonic() + wait + 10
    while True:                                  # ACK of the command, then the frame
        if time.monotonic() > deadline:
            raise SystemExit("Timeout: no answer from the Arduino.")
        try:
            value = read_byte(port, 1)
        except SystemExit:
            continue
        if value == ACK:
            continue
        if value == SOH:
            message(port, False)
        elif value == NAK:
            raise Failure(read_byte(port, 1))
        elif value == STX:
            break
    frame = bytearray()
    while True:
        value = read_byte(port, 5)
        if value == DLE:
            value = read_byte(port, 1)
        elif value == ETX:
            return bytes(frame)
        elif value == NAK:
            raise Failure(read_byte(port, 1))
        frame.append(value)                      # inside a frame 0x01 is data: the firmware escapes only DLE, SYN, CAN, ETX and NAK


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("port")
    parser.add_argument("--wait", type=int, default=120, help="seconds to wait for the first block (default 120, at most 255)")
    parser.add_argument("--wav", help="write the signal of the received file as a WAV file")
    args = parser.parse_args()
    wait = max(1, min(255, args.wait))

    import serial
    port = serial.Serial(None, 115200, timeout=1)
    port.dtr = False
    port.rts = False
    port.port = args.port
    port.open()
    time.sleep(2)                       # the Pro Mini may reset when the port opens
    print(f"Waiting for CSAVE on the pocket computer (up to {wait} s) ...", flush=True)
    blocks = []
    while True:
        try:
            frame = receive_block(port, wait if not blocks else 15)
        except Failure as failure:
            if blocks and failure.code == 1:
                break                                  # nothing more arrives: the file is complete
            print(f"Stopped: {failure}")
            break
        pattern, block = frame[0], frame[1:]
        ok = len(block) > 2 and etape.checksum(block[:-2]) == int.from_bytes(block[-2:], "big")
        print(f"Block {len(blocks) + 1}: start pattern {pattern}, {len(block)} bytes, checksum {'OK' if ok else 'WRONG'}", flush=True)
        blocks.append(block)
    port.close()
    if not blocks:
        return 1
    try:
        tape_file = etape.parse_blocks(blocks)
    except etape.EtapeError as error:
        print("The blocks do not form a file:", error)
        for number, block in enumerate(blocks, 1):
            print(f"  block {number}: {block[:64].hex(' ')}{' ...' if len(block) > 64 else ''}")
        return 1
    print(etape.describe(tape_file))
    if args.wav:
        etape.write_wav(args.wav, blocks)
        print("WAV file written:", args.wav)
    return 0


if __name__ == "__main__":
    sys.exit(main())

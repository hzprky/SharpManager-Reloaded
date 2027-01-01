#!/usr/bin/env python3
"""Hardware test tool: sends a cassette file to a PC-E500 or PC-E220 through the Arduino (firmware command 10).

Copyright 2026-2027 Christian Becker (SharpManager Reloaded)
Licensed under the Apache License, Version 2.0; see LICENSE and NOTICE in the top folder of the package.

Not part of the application. It needs the firmware of package 2026-12-23_07 or newer (the connection line ends with "tape E-series send").

    python3 send_e_test.py /dev/ttyUSB0 --demo E500          # the program 10 REM TEST / 20 LPRINT "XIAN WAS HERE"; on the pocket computer: CLOAD "TEST"
    python3 send_e_test.py /dev/ttyUSB0 --demo E220
    python3 send_e_test.py /dev/ttyUSB0 --wav docs/measurements/e-series-tape-48khz/E500_name_TEST.wav   # plays a recording again

--sync <seconds> sets the sync tone in front of each block (default 5). Start CLOAD on the pocket computer first, then this tool.
"""

import argparse
import sys
import time

import etape
from etape import TapeFile

SOH, ETX, ACK, NAK, SYN, CAN = 1, 3, 6, 21, 22, 24
COMMAND_SEND_E = 10

TWO_LINES = bytes.fromhex("00 0a 09 fe 59 1e 06 54 45 53 54 0d"
                          "00 14 12 fe 64 22 58 49 41 4e 20 57 41 53 20 48 45 52 45 22 0d")


def read_byte(port, timeout):
    port.timeout = timeout
    value = port.read(1)
    if not value:
        raise SystemExit("No answer from the Arduino.")
    return value[0]


def wait_for(port, wanted, timeout):
    """Reads until one of the wanted bytes arrives (other bytes are leftovers of messages) and returns it."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        port.timeout = min(1.0, max(0.05, end - time.monotonic()))
        value = port.read(1)
        if not value:
            continue
        if value[0] == NAK:
            raise SystemExit(f"The Arduino refused with error code {read_byte(port, 1)} (1 timeout, 3 wrong parameter).")
        if value[0] in wanted:
            return value[0]
    raise SystemExit("Timeout: no answer from the Arduino.")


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


def send_block(port, block, sync_periods, pattern):
    synchronize(port)
    port.write(bytes([SOH, COMMAND_SEND_E, sync_periods & 255, sync_periods >> 8, pattern, len(block) & 255, len(block) >> 8]))
    port.flush()
    wait_for(port, (ACK,), 5)
    for offset in range(0, len(block), 64):
        port.write(block[offset:offset + 64])
        port.flush()
        if offset + 64 < len(block):
            wait_for(port, (ACK,), 30)
    wait_for(port, (ETX,), 15 + sync_periods * 336e-6 + len(block) * 0.01)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("port")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", choices=("E500", "E220"))
    source.add_argument("--wav")
    parser.add_argument("--sync", type=float, default=etape.DEFAULT_SYNC, help="seconds of sync tone per block (default 5)")
    args = parser.parse_args()

    if args.demo:
        blocks = etape.build(TapeFile(etape.TYPE_BASIC, "TEST", TWO_LINES, device=args.demo))
    else:
        blocks = etape.read_wav_blocks(args.wav)
    print(f"{len(blocks)} blocks: {[len(block) for block in blocks]} bytes")

    import serial
    port = serial.Serial(None, 115200, timeout=1)
    port.dtr = False
    port.rts = False
    port.port = args.port
    port.open()
    time.sleep(2)                       # the Pro Mini may reset when the port opens
    print("Start CLOAD on the pocket computer now; sending starts in 5 seconds.")
    time.sleep(5)
    sync_periods = round(args.sync / etape.SHORT_PERIOD)
    for number, block in enumerate(blocks):
        pattern = etape.START_PATTERN["header" if number == 0 else "data"]
        print(f"Block {number + 1}/{len(blocks)}: sync {args.sync:g} s, {len(block)} bytes ...", flush=True)
        send_block(port, block, sync_periods, pattern)
        if number + 1 < len(blocks):
            time.sleep(etape.PAUSE_AFTER_HEADER if number == 0 else etape.PAUSE_BETWEEN_DATA)
    print("Done.")
    port.close()


if __name__ == "__main__":
    sys.exit(main())

"""Generates tests/ce140f_golden.json from the ORIGINAL C# CE140F.cs of SharpManager.

Needs the .NET SDK and the reference harness in /tmp/cs (CE140F.cs + a small Program.cs that reads
hex frames from stdin and prints REPLY/LOG lines). The unit tests only use the JSON file, so
nobody needs .NET to run them. Run:  python3 tests/make_ce140f_golden.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HARNESS = Path(os.environ.get("CE140F_HARNESS", "/tmp/cs/out/cs.dll"))


def checksum(data):
    return sum(data) & 0xFF


def with_sum(data):
    return bytes(data) + bytes([checksum(data)])


def name12(name):
    base, _, ext = name.partition(".")
    return f"{base:<8}.{ext:<3}".encode()


def command(number, *rest):
    return with_sum(bytes([number, *rest]))


def open_cmd(command_number, name, mode=None, file_number=None):
    data = bytes([command_number, 0, 0]) + name12(name)
    if mode is not None:
        data += bytes([mode, file_number])
    return with_sum(data)


HELLO = b"HELLO\r\nWORLD\r\nLAST"
BINARY = bytes((i * 7 + 3) & 255 for i in range(600))

SCENARIOS = {
    "disk_free_and_one_file": {
        "files": {"A.TXT": HELLO},
        "frames": [command(0x1D, 1), command(0x05), command(0x06), command(0x06), command(0x07), command(0x07)],
    },
    "no_files": {
        "files": {},
        "frames": [command(0x05), command(0x06), command(0x07)],
    },
    "load_text_lines": {
        "files": {"TEXT.TXT": HELLO},
        "frames": [open_cmd(0x0E, "TEXT.TXT")] + [command(0x12)] * 5,
    },
    "load_bytes": {
        "files": {"SMALL.BIN": bytes([1, 2, 255, 0])},
        "frames": [open_cmd(0x0E, "SMALL.BIN")] + [command(0x17)] * 6,
    },
    "load_binary": {
        "files": {"DATA.BIN": BINARY},
        "frames": [open_cmd(0x0E, "DATA.BIN"), command(0x0F)],
    },
    "save_text": {
        "files": {},
        "frames": [open_cmd(0x10, "NEW.TXT"),
                   command(0x16), with_sum(b"LINE ONE\r"),
                   command(0x16), with_sum(b"LINE TWO\r"),
                   command(0x16), with_sum(b"\x1A")],
    },
    "save_binary": {
        "files": {},
        "frames": [open_cmd(0x10, "NEWB.BIN"), command(0x11, 0x58, 0x02, 0),
                   with_sum(BINARY[:300]), with_sum(BINARY[300:])],
    },
    "open_input_and_read": {
        "files": {"IN.TXT": b"ONE\r\nTWO\r\nTHREE"},
        "frames": [open_cmd(0x03, "IN.TXT", 1, 2), command(0x13, 2), command(0x14, 2), command(0x20, 2),
                   command(0x13, 2), command(0x04, 2)],
    },
    "open_output_and_print": {
        "files": {},
        "frames": [open_cmd(0x03, "OUT.TXT", 2, 3), command(0x15, 3), with_sum(b"HELLO\x00"),
                   command(0x15, 3), with_sum(b"WITH LF\x0a\x00"), command(0x15, 3), with_sum(b"\x0d\x0a"),
                   command(0x04, 0xFF)],
    },
    "open_append": {
        "files": {"LOG.TXT": b"OLD\r\n"},
        "frames": [open_cmd(0x03, "LOG.TXT", 3, 4), command(0x15, 4), with_sum(b"NEW\x00"), command(0x04, 4)],
    },
    "close_and_errors": {
        "files": {},
        "frames": [command(0x04, 0xFF), command(0x04, 5), command(0x13, 2), command(0x15, 3),
                   command(0x7E, 1), command(0x08, 1), command(0x0B, 1)],
    },
}


def run_reference(files, frames):
    folder = Path(tempfile.mkdtemp())
    try:
        for name, content in files.items():
            (folder / name).write_bytes(content)
        script = "\n".join(frame.hex() for frame in frames) + "\n"
        output = subprocess.run(["dotnet", str(HARNESS), str(folder)], input=script, capture_output=True,
                                text=True, check=True, env={**os.environ, "DOTNET_NOLOGO": "1"}).stdout
        replies, logs = [], []
        for line in output.splitlines():
            if line.startswith("REPLY "):
                _, data, capture = line.split()
                replies.append({"reply": data.lower(), "capture": capture == "1"})
            elif line.startswith("LOG "):
                logs.append(line[4:])
            elif line.startswith("EXCEPTION"):
                raise SystemExit(f"reference threw: {line}")
        after = {entry.name: entry.read_bytes().hex() for entry in sorted(folder.iterdir())}
        return replies, logs, after
    finally:
        shutil.rmtree(folder)


def main():
    golden = {}
    for name, scenario in SCENARIOS.items():
        replies, logs, after = run_reference(scenario["files"], scenario["frames"])
        golden[name] = {
            "files": {key: value.hex() for key, value in scenario["files"].items()},
            "frames": [frame.hex() for frame in scenario["frames"]],
            "replies": replies, "logs": logs, "files_after": after,
        }
        print(f"{name}: {len(replies)} replies, {len(logs)} log lines")
    target = Path(__file__).with_name("ce140f_golden.json")
    target.write_text(json.dumps(golden, indent=1))
    print("written", target)


if __name__ == "__main__":
    sys.exit(main())

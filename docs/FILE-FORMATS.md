# Disk file formats of the PC-1403 with the CE-140F

Measured on a real PC-1403H with a real CE-140F on 13 December 2026 (hex dumps provided by the maintainer). The
CE-140F stores every file **byte for byte as the pocket computer sends it**; the emulator does the same. Command syntax:
`docs/reference/Handling_Machine_Language_Programs_on_Sharp_PC-1403.md`.

## Binary files (`SAVE`, `SAVE M`)

Every binary file starts with a 16-byte header, followed by the payload:

| Offset | Bytes (example) | Meaning |
|---|---|---|
| 0-1 | `FF 20` | Binary file marker (the same for BASIC and machine code) |
| 2-3 | `00 00` | Always 0 |
| 4 | `10` or `21` | `10` = machine code (`SAVE M`), `21` = tokenized BASIC (`SAVE`) |
| 5-6 | `50 01` | Length of the payload, 16 bit, low byte first (`0x0150`); 0 for BASIC |
| 7-9 | `00 00 F1` | Load address: bank byte (`00`), then low and high byte (`0xF100`); 0 for BASIC |
| 10-12 | `00 78 F1` | Execution (autostart) address: bank byte, low, high (`0xF178`); 0 if none and for BASIC |
| 13-15 | `00 00 0F` | Header end, the last byte is always `0F` |

The Calc-U documentation of the CE-140F by Martin Erzberger (not part of this package, section 2) describes the same bytes as a 3-byte length followed by a
2-byte start address, a `00`, a 2-byte entry address and `00 00 0F`. Both readings give identical bytes; the bank-byte reading above matches the
3-byte addresses of the PC-1600.

**There is no end marker.** The payload may contain `1A` bytes, so `1A` does not end a binary file. For machine code the length field in the header
ends the payload (file size = 16 + length). A tokenized BASIC program ends by its own structure (see below).

### Machine code example (`MON.BIN`, 352 bytes, `&F100-&F24F`, autostart `&F178`)

```
00000000: ff20 0000 1050 0100 00f1 0078 f100 000f
00000010: 78f1 1f02 0734 8059 8644 f59e 0524 04f5
...
00000150: 3b33 3231 2b2a 2923 2221 2d4c 3c3d 3e45
```

File size `0x160` = 16 + `0x150`; `&F100-&F24F` is `0x150` = 336 bytes.

### Tokenized BASIC (`SAVE "X:NAME"`, header type `21`)

The 16-byte header has type `21` and zeros in length, load and execution fields (`ff20 0000 21 00 00 00 00 00 00 00 00 00 00 0f`). The payload is the
BASIC area of the pocket computer:

- It starts with `FF`.
- Each line is: line number (16 bit, high byte first, so up to 65535 can be stored), length byte, then the tokens up to and including `0D`. The length counts the bytes after
  the length byte, including the `0D`.
- The program ends with `FF` right after the `0D` of the last line, which is also the end of the file.

Example (`FILEFNC.BAS`), start: `ff00 0a13 d720 454f 4620 4c4f 4320 4c4f 4620 5445 5354 0d` is `FF`, line `0x000A` (10), length `0x13` (19 bytes: token `D7`, the
text `" EOF LOC LOF TEST"`, `0D`); the next line starts with `0014` (20), length `0x18`. The end of the file is `... e602 d80d ff`: line `0x00E6` (230), length 2,
token `D8` (`END`), `0D`, then `FF`. (The first two bytes of the payload, `FF 00`, are the end-of-area marker `FF` and the high byte of line number 10, not
a fixed pair; this was checked against two lines of the dump.)

## ASCII (text) files

`SAVE "X:NAME",A` writes the lines with CR LF and ends the file with `1A`. `LOAD` decides by the first byte: `FF` means binary, anything else ASCII.

## Data files (`OPEN`, `PRINT #`)

Text items as the pocket computer formats them, CR LF line ends, **and a `1A` end marker added by the drive at `CLOSE`** (also on an empty file;
`APPEND` overwrites it). Measured on 12 December 2026, see `docs/measurements/ce140f-real/`.

## Cassette

`CSAVE M` / `CLOAD M` use the tape format (TAP type `0x76`, 19-byte header), see `docs/PROTOCOL-FINDINGS.md`, section 5 and `docs/reference/Header_PC-1403_for_machine_language.md`.

# Cassette format of the Sharp PC-E500 and PC-E220 (measured)

Status: 23 December 2026. Basis: 13 recordings of the real devices and of `bin2wav` files (mono, 48 kHz) in
`docs/measurements/e-series-tape-48khz/`, decoded with `analyze_tape.py` from the same folder (results in `RESULTS.txt`).
The application and the firmware do **not** support the E series on cassette yet; this file is the basis for it. The Python module `linux/etape.py`
implements the format (blocks, headers, checksums, WAV signal, decoding of a recording); its tests are in `linux/tests/test_etape.py`. The PocketTools program
`wav2bin --pc=E500` reads the WAV files that `etape.write_wav` makes (checked for a program and a memory area).
The format agrees with the comments in the PocketTools sources (`linux/PocketTools/bin2wav_211c1d2.c`) and with the Sharp *PC-E500 Technical Reference Manual*
(tape driver, chapter 3) and the Sharp system manual, which the maintainer owns; the manuals are not part of the package.

## Summary

- `CSAVE` (BASIC program) and `CSAVE M` (memory area) store everything as **two blocks**: block 1 (name and header, 50 bytes) and block 2 (the data).
  Longer programs do **not** get more blocks: a program of 700 bytes is still one block 2.
- Files of the file control system (`SAVE "CAS:..."`, `OPEN "CAS:..." FOR OUTPUT`) are different: a header block (type `04`) followed by **any number of data
  blocks of 256 bytes**, see "Files with type 04" below.
- A bit is **one period of the tone**: a short period (about 336 µs, 2978 Hz) is a 0, a long period (about 825 µs, 1215 Hz) is a 1.
- The PC-E500 and the PC-E220 use the same bit coding and the same block structure. They differ in the header bytes,
  in the intermediate code of BASIC and in the length of the sync before block 2.
- Real devices and `bin2wav` produce identical byte streams for the same program (checked byte for byte on the PC-E220).
  Both devices accepted the WAV files of `bin2wav` with `CLOAD`.

## Signal

| Quantity | Measured | Remark |
|---|---|---|
| Bit 0 | short period 335 to 336 µs, standard deviation 8 µs | 2978 Hz |
| Bit 1 | long period 823 to 834 µs, standard deviation 19 µs | 1215 Hz |
| Decision limit | about 580 µs | the two values are more than 20 standard deviations apart |

## Structure of a block

1. **Sync**: many short periods (bit 0). Real devices: 10000 periods (3.36 s) before block 1; before block 2 10999 periods (3.7 s) on the
   PC-E500 and 25850 periods (8.7 s) on the PC-E220. `bin2wav` sends 6406 periods (2.15 s) by default and accepts `--sync=<seconds>`.
2. **Start pattern**: 40 long periods (bit 1), then 40 short periods (bit 0) in block 1; 20 and 20 in block 2.
3. **One long period** (bit 1) as separator.
4. **The bytes**: each byte is a start bit 1 followed by 8 data bits, **most significant bit first**. There is no gap between the bytes.
5. **The last two bytes are the checksum**: the number of set bits of all bytes before them (16 bit, high byte first).
   Checked on all 24 blocks of the recordings.
6. After block 1 there is a pause of 2.0 s (PC-E220) to 3.0 s (PC-E500), then the sync of block 2 starts. The signal fades out after the last bit.

## Block 1 (name and header, 50 bytes)

The header is always **48 bytes (30h) plus the 2-byte checksum**. The Sharp *PC-E500 Technical Reference Manual* (chapter 3, tape driver, pp. 64 to 66)
shows the same layout, and all recordings agree with it.

| Offset | Content |
|---|---|
| 0 | Type: `02` = BASIC program (`CSAVE`), `01` = memory area or machine code (`CSAVE M`), `04` = file written through the file control system (`SAVE`, `OPEN`; not recorded yet) |
| 1..16 | Name, capital letters, padded with spaces (`20`). No name: 16 spaces |
| 17 | `0d` |
| 18, 19 | **Length of the data in block 2** (without checksum), low byte first (the third byte `De` is at offset 29) |
| 20.. | BASIC: `00 00 00 00 01` and zeros. `CSAVE M`: see below |
| 48, 49 | Checksum |

`CSAVE M` header (manual: `Dl Dh Sl Sh El Eh`, then `De Se Ee`):

| Offset | Content |
|---|---|
| 18, 19, 29 | **Size** `Dl Dh De` (3 bytes, offset 29 is the high byte) |
| 20, 21, 30 | **Start address** `Sl Sh Se` (3 bytes, offset 30 is the high byte) |
| 22, 23, 31 | **Entry address** `El Eh Ee`, the optional third parameter of `CSAVE M` that `CLOAD M` runs in RUN mode. `ff ff ... ff` means no entry address |
| 24..28 | `00` |

Checked:

| Recording | Header after `0d` | Meaning |
|---|---|---|
| E500 BASIC program (55 bytes in block 2, 53 without checksum) | `35 00 00 00 00 00 01` | length 53 |
| E500 `HEXMON` (702 bytes in block 2) | `bc 02 00 00 00 00 01` | length 700 |
| E220 BASIC program | `2b 00 00 00 00 00 01` | length 43 |
| E500 `CSAVE M`, 24 bytes from `&B80E8` | `18 00 e8 80 ff ff 00 00 00 00 00 00 0b ff` | size 24, start `&B80E8`, no entry address |
| E500 `CSAVE M`, 313 bytes | `39 01 64 80 ff ff 00 00 00 00 00 00 0b ff` | size 313, start `&B8064` |
| E500 `CSAVE M`, 312 bytes from `&78064` | `38 01 64 80 ff ff 00 00 00 00 00 00 07 ff` | size 312, start `&78064`, high byte `07` |
| E220 `CSAVE M`, 208 bytes from `&7800` | `d0 00 00 78 ff ff 00 00 00 00 00 00 00 ff` | size 208, start `&7800`, high byte `00` |

The E220 recording follows the same layout (its high bytes are `00`).
The manual describes the checksum as one byte; **measured are two bytes** (16-bit count of set bits, verified on 24 blocks, the longest
block has the value 1878 which does not fit in one byte).

## Block 2 (data)

- **Memory area (`CSAVE M`)**: exactly the bytes of the area, followed by the checksum. No head and no end mark. Checked with
  24 bytes (PC-E500), 313 bytes (PC-E500, all `9f`) and 208 bytes (PC-E220).
- **BASIC program**: a head of 18 bytes, then the program lines in the internal code of the device, then `0d ff` and the checksum.

```
PC-E500:  ff 00 00 00 34 00 | LL LL LL ... | 00 x10 | lines ... | ff | checksum
```

  Fields: `ff 00 00 00 34 00`, then a 3-byte size field (low byte first) from offset 7, then zeros up to 18 bytes. The head is the same as in
  the memory block of a BASIC program on the PC-E500 (Sharp system manual, chapter 6.7 and 7.1: "the file length increased by `&21`").
  **The size field is the length of the block data (block 1 length) plus 33 (`&21`).** The earlier measurement (86 for 53, 733 for 700, 735 for 702)
  fits that rule, so the "plus 33" is explained.
  Each line is: line number (2 bytes, high byte first), length of the rest of the line, code, `0d`.
  The PC-E220 head is `ff 00 03 | 00 x10 ...` (no `34`, no end mark `ff`).
- The internal code is the one `bas2img --pc=E500` and `--pc=E220` generate; the table of the codes is in the Technical Reference Manual (chapter 3, p. 88 to 90).
  A number in a program is written with the discrimination codes `1f` (line number, 2 bytes high byte first, as in `1f 00 8c`), `1d` (real number) and
  `1e` (skip n bytes, as in `1e 06` after `REM`). The PC-E220 uses slightly different codes (for example `07 fe 59` for `REM`, the PC-E500 `09 fe 59 1e 06`).
- Jump targets of the original `HEXMON` program on the PC-E500 are stored differently (`fe 62 00 91 01`) from the `bin2wav` output
  (`fe 62 1f 00 8c`, which the PC-E500 loads without a problem). Only one place was compared, and `HEXMON` is a different version of the listing.

### Standard variables

**PC-E500** (Sharp system manual, chapter 5.2): the 26 numeric standard variables take 312 bytes from `&B8064` to `&B819B`
(after reset; the area moves up when arrays are defined). Each variable has 12 bytes: `01 0c 00 00 <ASCII name> <sign 00 or 08> <exponent> <5 bytes BCD>`.
`A` is at `&B8064`, `L` at `&B80E8`, `M` at `&B80F4`, so the 24-byte recording of the maintainer covers `L` and `M`.
**Machine with a big RAM card.** The maintainer's PC-E500 has a 256 KB card (`FRE` about 75 KB, a RAM disk `E:`). There the work memory does not start at `&B8000`:
the slot table in the system area (`&BFC09` to `&BFC1A`, three bytes address and two bytes size per slot, low byte first) gives `&78000` for slot 0, which is `&B8000` minus 256 KB.
Reading `&B8064` to `&B819B` returned only `9f` (unused memory), both with `PEEK` and with `CSAVE M`. The recording from `&78064` shows the tail of the variable head, and the entries
`01 0c 00 00 41 ...` (`A`) start at `&78086`, but only `A` to `L` look like variables (all zero although `L=7` was set) and from `&78116` the content is a table of
3-byte steps. The reason is not known (a mapped card, or the variables of the RUN mode lie elsewhere). The tape format does not depend on it.
The high address byte in the header is `0b` for `&B8xxx` and `07` for `&78xxx`, which confirms that offset 30 of the `CSAVE M` header is the third address byte.

**PC-E220** (`&7800` to `&78CF`): the 26 variables take 8 bytes each (26 x 8 = 208) and lie in **reverse order**: `Z` at `&7800`, `A` at `&78C8`. In the recording
`Z = 255` is `00 20 25 50 ...`, `F = 45` is `00 10 45 ...` and `A$ = "XIAN"` is `f5 58 49 41 4e ...`. The numbers look like BCD with an exponent
byte; this reading comes from two values and is not confirmed (there is no E220 manual at hand).

## Files with type 04 (`SAVE "CAS:NAME"`, `OPEN "CAS:NAME"`)

Recorded: `SAVE "CAS:HEXTLIST"` of the 696-byte listing `HEXLIST.BAS` on the PC-E500 (`E500_SAVE_CAS_HEXTLIST.wav`).

```
Block 1: 04 | name (8) + 5 spaces + extension (3) | 0d | 00 x6 | 04 | 00 x23 | checksum (2)      50 bytes
Block 2: 256 data bytes | checksum (2)
Block 3: 256 data bytes | checksum (2)
Block 4: rest of the text | 1a | old buffer content up to 256 bytes | checksum (2)
```

- The header has the same size (48 bytes plus checksum) and the same sync (10000 periods, 40 + 40 start periods) as the `CSAVE` header.
  The name is split like a file system name: 8 characters, 5 spaces, 3 characters of extension (the PC-E500 added `BAS`).
  There is **no size** in the header; offset 24 is `04` (`01` in a `CSAVE M` header).
- Every data block has its own sync of 10999 periods (3.7 s), 20 + 20 start periods and a checksum of 2 bytes (number of set bits, verified: 718, 734, 720).
  There is no header between the data blocks.
- The data of this file are **ASCII text** with CR LF at the end of every line (`10 '*** HEXLIST ...`), not the internal code. The end of the file is the byte
  `1a`; **the bytes behind it are not zero** but leftovers of the previous block in the buffer, so the length of the file is known only from the `1a`.
- Pauses (silence from the last tone of a block to the sync of the next one): about 3.1 s after the header, about 5.1 s between data blocks.
- This agrees with the PocketTools sources (`BLK_E_DAT` = 256, `EOF_ASC` = 0x1A) and with the Technical Reference Manual, p. 65 (data blocks of 256 bytes, end mark `1a`).

## Consequences for the firmware and the application

- The 250 µs time base of the current firmware is too coarse. **Timer 1** (16 bit, 0.5 µs at 16 MHz) can generate periods of 336 and 825 µs
  and measure the time between two equal edges. Receiving: shorter than about 580 µs is a 0, longer a 1.
- Only the bits have to be sent and counted by the Arduino; blocks, header and checksum can be built on the PC.
- **Sync length**: the real devices send 3.4 to 8.7 s. The PC-E500 and the PC-E220 of the maintainer accept 2.15 s from `bin2wav`;
  other pocket computers need more, so the maintainer uses 5 s. Plan: a default of 5 s and the value in `settings.json`, not in the user interface,
  with a hint in the documentation about the steps to try if there are problems.
- The receiver must cope with a pause of 2 to 3 s between block 1 and block 2 of a `CSAVE` file and with pauses of 5.1 s between the data blocks of a type 04 file;
  the end of a type 04 file is known from the `1a`, and when the tape stops. A time-out after the last block must therefore be longer than 5.1 s.
- A program as text (type 04) is the easiest way to exchange BASIC programs with the PC: no internal code to convert, the PC-E500 compiles the text on loading.
  The `CSAVE` format needs the internal code (`bas2img`).

## Firmware: command 10 (sending one block)

`firmware/SharpStreamSafe` sends the E-series blocks since package 2026-12-23_07 (confirmed on 23 December 2026 on the PC-E500 and PC-E220: `CLOAD "TEST"` with and
without the name loads the program, which prints `XIAN WAS HERE`; the signal logic also runs on the PC, see below). The connection line ends with `tape E-series send` when the firmware knows the command.

| Step | Bytes |
|---|---|
| Host → Arduino (after the usual SYN) | `01 0A` (SOH, command 10), sync periods (16 bit, low byte first, 1..65535), start pattern bits (20 or 40), number of bytes (16 bit, low byte first, 1..65535; data plus the two checksum bytes) |
| Arduino → host | `06` (ACK) when the command is accepted; `15 03` (NAK, unexpected) when a parameter is wrong |
| Host → Arduino | the bytes in packets of 64; after every packet except the last one the Arduino sends ACK, as soon as 64 places of its 256 byte ring are free |
| Arduino → host | after the last period `03` (ETX); `15 01` (NAK, timeout) when the ring ran empty in the middle of the block or the host stopped sending |

The signal of one block: sync periods of bit 0, the start pattern (n periods bit 1, n periods bit 0, one period bit 1 as separator), every byte as start bit 1
plus eight data bits (most significant bit first), and one extra short period at the end. Timer 1 runs at 2 MHz; half a period is 336 ticks for bit 0 and
825 ticks for bit 1. The host sends the first packet, and the Arduino starts the signal at once: the sync tone gives the host time to fill the ring.
The pauses between blocks (3.0 s after a CSAVE header, 3.1 s / 5.1 s for files of type 04) and the length of the sync tone (default 5 s = 14881 periods)
are decided by the host.

`firmware/simulation/e_series_wave_test.cpp` runs the code of `Tape.ino` between `namespace Tape` and `Default wait timeout` on the PC (stubs for the
ATmega registers) and prints every change of the XIN pin; `tests/test_etape.py` (class `FirmwareSignalTests`) compares the periods with `etape.signal()`
for BASIC (E500, E220), machine code, type 04 files, a 3000 byte block (ring buffer refill) and the longest real sync (25850 periods).

### Receiving: command 11

The connection line ends with `tape E-series send/receive` when the firmware knows the command. Confirmed on 23 December 2026 on the PC-E500 (`CSAVE`, `CSAVE M`, `SAVE "CAS:"`) and the PC-E220 (`CSAVE`, `CSAVE M`; the PC-E220 has no `SAVE "CAS:"`): all blocks arrived with correct checksums and `etape.py` rebuilt the files.

| Step | Bytes |
|---|---|
| Host → Arduino (after the usual SYN) | `01 0B` (SOH, command 11), seconds to wait for the sync tone (1..255) |
| Arduino → host | `06` (ACK) |
| Arduino → host | `02` (STX), the pattern length (20 or 40), the bytes of the block with the two checksum bytes, `03` (ETX); the bytes `10`, `16`, `18`, `03`, `15` are escaped with `10` in front, as in the old series |
| or | `15 01` timeout (no signal), `15 02` cancelled (host sent `18`), `15 05` start pattern or byte framing wrong (followed by `01 09 06 <detail>`) |

The firmware measures the time between two rising edges of XOUT: below 580 us is a 0 bit, above a 1 bit (nominal 336 and 825 us). It needs at least 100 short
periods, then counts the long periods (n), the short periods (m, equal to n within 2) and takes the next long period as the separator; n = 40 is a header block,
n = 20 a data block. Then it reads bytes of 9 periods (the first must be a 1). A pause of 5 ms without an edge ends the block, because the signal ends with
one extra short period. One command receives one block; the host issues the next command at once (the next sync tone is at least 3 s long).
The firmware does not store the block, so a block of any length (BASIC programs stay in one block) fits.

### Hardware test tool for receiving

`linux/receive_e_test.py <port>`: start it first, then `CSAVE "TEST"` (or `CSAVE M`, `SAVE "CAS:NAME"`) on the pocket computer. It receives block after block until nothing arrives
for 15 s, checks the checksums, rebuilds the file with `etape.py` and prints it; `--wav out.wav` also writes the signal as a WAV file.
The E series send no device select (unlike the old series): the firmware of package 2026-12-23_11 does not look for one; the first test version did, and it only read the sync tone of the following blocks as a "select" (codes 0x00, 0x0F) without harm.

### Hardware test tool (sending)

`linux/send_e_test.py` (not part of the application) sends a file to the pocket computer through command 10: `python3 send_e_test.py /dev/ttyUSB0 --demo E500`
(or `E220`; the program `10 REM TEST / 20 LPRINT "XIAN WAS HERE"`) or `--wav <recording>` to play a recording of `docs/measurements/e-series-tape-48khz` again.
Start `CLOAD "TEST"` on the pocket computer first, then the tool (it waits 5 s). `--sync <seconds>` changes the sync tone (default 5 s).

## Open

- Data files written with `OPEN "CAS:..." FOR OUTPUT` and `PRINT #1` (probably the same structure as the `SAVE` file above, not recorded yet) and the PC-E220 files of type 04.
- Where the live variables are on a PC-E500 with a big RAM card (see above).
- Variables and other BASIC data (arrays, strings in programs) in a longer text.
- The shortest sync that the devices accept.

## Reading a file that Send text sent (confirmed 1 January 2027, PC-E500)

The PC-E500 looks for the whole name of the header. `LOAD "CAS:NAME"` adds the extension `BAS` itself and finds `NAME.BAS` (a BASIC program as text, lines with numbers); a file `NAME.TXT` is not found by `LOAD "CAS:NAME"`
and not by `OPEN "CAS:NAME"` either. `OPEN "CAS:DATA.DAT" FOR INPUT AS #1` with `INPUT #1,A$` reads a data file when the full name with the extension is given. The bytes that Send text produces are identical to those of
the recording `E500_SAVE_CAS_HEXTLIST.wav` (header and data; only the filler after the end mark `1A` differs).

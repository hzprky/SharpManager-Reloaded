# Protocol findings (state of 1 January 2027)

Everything that was measured on real hardware or found in the source code. Where something is an assumption, it says so.

## 1. Hardware

An Arduino Nano (ATmega328P, 16 MHz) on the 11-pin socket of the Sharp. The firmware sees the lines like this:

| Nano | Function | Sharp pin |
|---|---|---|
| D2 | BUSY (from the Sharp) | 4 |
| D3 | DOUT | 5 |
| D4 | XIN (to the Sharp, tape signal) | 6 |
| D5 | XOUT (from the Sharp, tape signal, device select) | 7 |
| D6 | DIN | 8 |
| D7 | ACK (to the Sharp) | 9 |
| D8 | SEL2 | 10 |
| D9 | SEL1 | 11 |

The firmware uses the Arduino pin numbers. The project itself runs on a Pro Mini with an FTDI cable (the same ATmega328P, 5 V, 16 MHz).

Levels: the Arduino works with 5 V. 3.3 V controllers (Pico, ESP32) were dropped because they would need level shifters.
USB serial: an FTDI or a CH340/CH341 adapter works (`/dev/ttyUSB0`).

## 2. Serial protocol PC <-> Arduino (115200 baud, 8N1)

- Connecting: send `SYN`, get `SYN` back; then `SOH 1`. The answer is `SOH`, version 1, 3, buffer size 64, `STX`, a text
  ("Sharp Arduino Driver 1.3 - leader 2s - continuous stream V5 - guard 64 - print raw - tape header 10/19"), `ETX`. The app only looks for parts of the
  text; the ending `tape header 10/19` tells that the firmware accepts the 19-byte header of machine code.
  `leader 2s` is the length of the leader tone before the data (`LEADER_MS` in the firmware), `continuous stream V5` means that the cassette signal runs without
  gaps while the app delivers blocks of 64 bytes, `guard 64` that a block is acknowledged only when 64 slots of the ring buffer are free. The firmware before
  19 December 2026 said `synchro 2s - flux continu V5 - garde 64` (French); the app accepts both texts and shows the English one in the log.
- Commands PC -> Arduino: `SOH 2` ping; `SOH 6 length(2) header length` send a tape (CLOAD), then blocks of 64 bytes, each acknowledged with ACK
  (the header length is 10 for BASIC and 19 for machine code, type `0x76`; the app takes it from the type byte of the TAP); `SOH 7` receive a tape
  (CSAVE; the answer is ACK, then one frame `STX ... ETX`); `SOH 8 capture length(2)` answer to a disk command (ACK, data in pieces of 64 bytes, each with an ACK).
- Messages Arduino -> PC (at any time): `SOH 3 code` device select, `SOH 4 byte` print byte (raw), `SOH 5 byte` data,
  `SOH 8 STX ... ETX` disk command of the Sharp, `SOH 9 kind value` diagnostics.
- Inside frames, `DLE`, `SYN`, `CAN`, `ETX` and `NAK` are protected by a leading `DLE` (`SOH` is not).
- Errors of the Arduino: `NAK` and a code (1 timeout, 2 aborted, 3 unexpected, 4 overflow, 5 sync error, 6 checksum).
  **Code 1 has the same value as `SOH`**: when idle, the byte after `NAK` must be read and discarded.
- Diagnostics (`SOH 9`): 1 device code not answered, 2 print handshake failed (step<<4 | bit), 3 device select failed
  (error<<4 | bit), 4 levels of the lines (only with `PIN_TRACE`), 5 CSAVE device select (0xFF = not readable), 6 sync error after N bytes,
  7 histogram (only with `TAPE_HISTOGRAM`), 8 "the Sharp took only N bytes of the disk answer".

## 3. Device select (XOUT high)

The Sharp sends an 8-bit code, each bit with a BUSY/ACK handshake. Codes seen: `0x10` cassette, `0x0F` printer, `0x20` before
every print line (**the PC-1360 hangs if it is not acknowledged**: switch `ANSWER_DEVICE_20`), `0x41` disk,
`0x45` when switching on or off, `0x00` deselect. It is acknowledged with a 9 ms ACK pulse.

## 4. Printing

Every print byte is transferred with eight BUSY/ACK handshakes. The firmware passes the value on raw, the app converts it:

| Models | Peculiarity |
|---|---|
| PC-1350/1360, 14xx, E220/E500 | `0xF0` is the digit 0, `0x30` the letter O |
| PC-1245/51 | plain ASCII |
| PC-1260/61/62 | every code shifted one bit to the left (`0x62` = "1"); converted back with `code >> 1` |

The control codes `0x0F` (start), `0x0E` or `0x03` (end of line) are not text. Outside a handshake ACK must be **low**; if it stays
high after a failed handshake, the PC-1251/1260/1262 does not print.

## 5. Cassette (tape)

- Tones: bit 1 = 8 periods of about 4 kHz, bit 0 = 4 periods of about 2 kHz, about 2 ms each. Byte = start bit 0, upper nibble
  (lowest bit first), stop bit(s) 1, start bit 0, lower nibble, stop bits. Header bytes with 5 stop bits, data with 2 (firmware) or 3 (PocketTools).
  Old format (PC-1245/51): 4 stop bits between the nibbles, 5 after them. Lead-in 250 bits (the firmware sends 2 s).
- A TAP file of the PocketTools = the data stream byte by byte (checked against WAV files). Types: `0x70` BASIC of the PC-1403 family (header 10 bytes), `0x72` BASIC of the PC-1360 (the first byte identifies the model; confirmed by the user, 16 December 2026),
  `0x20` (PC-1245/51), `0x76` machine code (header 19 bytes), E series `0x02` (a different format; see `docs/E-SERIES-TAPE-FORMAT.md`).
  `0x26` is the machine code of the old series (PC-1245/51), seen on a real PC-1251 with `CSAVE M "RSV";&B800,&B82F` (22 December 2026): the stream is the type byte, a name block
  (8 bytes plus checksum), an address block (4 bytes `00`, start address and length minus 1 with swapped nibbles, plus checksum), the data in blocks of 8 bytes each followed by a checksum, and
  the end mark `F0`. `wav2bin --tap --type=bin` splits it (name, start, end, data); `bin2wav --pc=1251 --type=bin --addr=... --tap` builds it again. The app saves the `.bin` from it like for `0x76`.
  The name block is written like on the new series (7 bytes, last character first, nibbles swapped, `5F` after it), but the characters are the character codes of the old series, not ASCII
  (`CodeOld` in `bin2wav`: for example `R` is `62`, `S` is `63`, `V` is `66` before the nibble swap, so `RSV` is `00 00 00 00 66 36 26`; lower case letters and some signs have no code). `protocol.tape_name` decodes them
  for the types `0x20` and `0x26`; the type `0x20` follows from the PocketTools source and is not confirmed with a named BASIC program on a PC-1251 yet.
  Sending such a TAP (`Send .bin` or `Send .tap` with the PC-1251) uses the header length 10 of the driver; not tested on hardware yet.
- Machine code (`CSAVE M` / `CLOAD M`, type `0x76`): 19 header bytes, then the data, then `FF FF` and a sum byte. Without a program name the name bytes 1 to 7
  of the header are `00`. A name is stored by `bin2wav` (source `WriteSaveNameToWav`) in the 7 name bytes **reversed**, right-aligned with `00` in front, each
  character **nibble-swapped**, followed by `5F`: `AB` becomes `00 00 00 00 00 24 14 5F`. Byte 9 is the **sum of the nibbles of bytes 1 to 8** (without a name 5+15 = `14`,
  with `AB` `1F`; unchanged by swapping nibbles inside the bytes). **Confirmed on a PC-1403H (16 December 2026):** the Sharp writes `24 14` for `AB` on the tape, exactly the bytes that the PocketTools use, and the driver sends and receives a TAP **unchanged**. The nibble swap that the app did until then turned `24 14` into `42 41`, which the Sharp does not recognise as `AB` (`wav2bin` reads it as `~$`; a plain `CLOAD` still loaded the program). The app reads a name with `protocol.tape_name` (from byte 7 back to byte 1, nibbles swapped, `00` skipped) and accepts up to 7 ASCII characters (`protocol.check_name`; `bin2wav` would cut longer names silently). **Name length confirmed on a PC-1403H (31 December 2026):** `CSAVE "ABCDEFG"`, `CSAVE "ABCDEFGH"` and `CSAVE "ABCDEFGHI"` give three byte-identical TAPs (`70 74 64 54 44 34 24 14 5F …`, name `ABCDEFG`): the pocket computer stores at most 7 characters and cuts longer names without an error; byte 8 is the fixed `5F`. (The CE-140F disk names have 8 + 3 characters; that is a different thing.)
- Receiving: the firmware counts the periods (`TAPE_CYCLES`); fixed 2 ms windows tolerate only about ±2 % of timing deviation, the PC-1360 deviates.
  End of a recording: silence or a period longer than 1.2 ms.

## 6. CE-140F emulation

The Sharp sends a command frame (`command, parameter, checksum`), the firmware passes it on as `SOH 8 STX ... ETX`, the app answers.
File names are 12 characters `NAME    .EXT` (spaces and a final dot are removed); file numbers start at 2.

| Command | No. | Frame | Answer |
|---|---|---|---|
| OPEN | 03 | `03 X: name(12) mode number chk`, mode 1 read, 2 write, 3 append | 1 byte `00`/`10` |
| CLOSE | 04 | `04 number chk`, `FF` = all | `00` |
| FILES | 05/06/07 | start / next / previous | `[0, count, chk]`, `[0, 14 characters, chk]` |
| KILL | 0A | name | `00`/`10` |
| NAME / COPY | 0B / 0D | `command X: name1(12) X: name2(12) chk` | `00`/`10` |
| SET | 0C | `0C X: name 00 attr chk`, attr 1 = P (protection), FE = remove | `00` |
| LOAD | 0E, 17, 12, 0F | open, first byte, line, binary blocks | `[0, ' ', length(3), chk]`, `[0, byte, chk]`, `[0, line, chk]+00` (end: `1A`), blocks of 256 + sum, end `00` |
| SAVE | 10, 11, 16 | open, binary (with length), text (per line; `1A` = end) | `00` |
| INPUT # | 13 / 14 / 20 / 1F | text / number / numeric array `A(*)` / string array `A$(*)` | `[0, data, 0, chk, 0]` |
| PRINT # | 15 | one command per element, then a frame with text, `00`, chk; at the end of a line a frame `0D 0A 00 chk` | `00` |
| EOF / LOF / LOC | 1A / 1B / 1C | `command number chk` | 1 byte (0/1) / `[0, length(3), chk]` / `[0, value(2), chk]` |
| DSKF | 1D | `1D drive chk` | `[0, 65000 (3 bytes), chk]` |
| INIT | 08 | | error, message in the log |

- `LOC` (measured on a PC-1403H with a real CE-140F, 20 December 2026, `docs/measurements/ce140f-real/`): a file that is written gives `bytes // 256` (0 right after `OPEN`); a file that is read gives
  `position // 256 + 1` (1 right after `OPEN`). `LOF` of a file that is still open for output is the number of bytes written so far; `EOF` is false directly after `OPEN FOR INPUT`.
  `EOF` of a file that is read is not computed from the position: after every `INPUT #` the drive looks at the next byte, and the end mark 1A or the end of the file makes `EOF` true from then on.
  So a file that is empty or holds only the 1A has `EOF` false after `OPEN`; the first `INPUT #` gives one empty item, after that `EOF` is true (Calc-U documentation by Martin Erzberger, rule 11, measured on the PC-1403H).
- The error answer is **one** byte, `10`. The original C# code sends `FF 00`; the Sharp reads only the first byte, the firmware waits for the
  second and reports `NAK 1` after the timeout. The value matters: according to the ROM a status from `10` to `FE` gives **ERROR 8** and `FF` gives **ERROR 1** (for `COPY`:
  "INSERT DISK INTO d:"). A real CE-140F shows ERROR 8 for `OPEN`, `LOAD`, `NAME`, `SET` and `KILL "X:..."` of a missing file and for `EOF`, `LOF` and `LOC` of a file number that is
  not open (`docs/measurements/ce140f-real/ERRTEST-RESULTS.md`); the emulation with `FF` showed ERROR 1 everywhere, and with `disk_not_found_status` 16 `LOAD` showed ERROR 8. The pocket computer does not
  tell the codes from `10` to `FE` apart. `KILL "NOFILE.DAT"` without `X:` gives ERROR 1 on the real drive and in the emulation, so that one comes from the pocket computer.
- If the Sharp reads fewer bytes than the app sends, the data lines stay switched as outputs and the next command fails
  (ERROR 8). The firmware now releases them after one second and reports `accepted only N of M bytes`.
- For SAVE and PRINT # the app sets the capture flag, so that the firmware passes the data of the Sharp on as the next frame.
- `LOF` is the file size in bytes **including the final `1A`** (measured on the real CE-140F, `docs/measurements/ce140f-real/README.md`).
- **Splitting of the file into items for `INPUT #`** (`ce140f.read_item`, after section 5.3 of the Calc-U documentation by Martin Erzberger, which a real CE-140F followed with ten test files):
  spaces in front of an item are skipped; a string (commands 13 and 1F) ends at a comma or a line end (CR LF, a lone CR or a lone LF) and keeps the spaces at its end;
  a number (14 and 20) ends at a comma, a line end or a space, and the spaces behind it belong to its delimiter (other text after the spaces is the next item), so `PRINT #2,-2.5;3`
  gives two items and the PC-1403 gets `0.` where the file holds ` 0. `. A string that starts with a quote runs to the next quote (commas and line ends included, the quotes are not part
  of it), spaces and one delimiter behind the closing quote are skipped, other text there is the next item (`"IJ"KL` gives `IJ` and `KL`); a quote anywhere else is an ordinary
  character. Two delimiters in a row give an empty item, an item has at most 80 characters (the rest is the next item). `INPUT #` when `EOF` is true is answered with the status 1E
  (ERROR 8 on the PC-1403). The first `INPUT #` of an empty file gives one empty item.
- The sequence for the arrays (`INPUT #n,A(*)`, `INPUT #n,A$(*)`) is in `docs/reference/CALC-U-INPUT-ARRAY.md`. The formats of the files on the disk, also
  those of `SAVE M` and `LOAD M`, are in `docs/FILE-FORMATS.md`; the headers of machine code files per model (PC-1403/1403H/1460, PC-1360, PC-E500) in
  `docs/reference/Header_PC-1403_for_machine_language.md`.
- Compatible devices according to Sharp: PC-1280/85, 1403/H, 1425, 1460, 1470U, 1475, EL-5500III, E500/E500S, E550, E650, U6000, 1360/1360K, 1365/1365K (from 1986).
  The PC-1450 and the PC-E220 do not know the CE-140F.

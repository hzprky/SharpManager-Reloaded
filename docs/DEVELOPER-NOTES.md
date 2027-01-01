# Developer notes

Details of the CE-140F emulation, the firmware switches and the printer codes. The user guide is `linux/README.md`.

## CE-140F emulation: how it works

`ce140f.py` is a port of the original SharpManager's `CE140F.cs`.

The behaviour below was measured on real hardware (PC-1403H with a real CE-140F, see `docs/measurements/ce140f-real/`) unless it says otherwise.

- **Length of a reply.** The firmware reports `the pocket computer accepted only N of M bytes` when the pocket computer reads less than was sent. `EOF` is a single byte (0 or 1), `LOF` is status, three length bytes and checksum, `LOC` is status, low byte, high byte and checksum (16 bit, little endian; on a PC-1403H `00 00 01 01` showed 256 instead of 1). A reply of the wrong length leaves bytes that the pocket computer never takes; that was the cause of the ERROR 8 after `EOF` and `LOC`.
- **`LOC`.** The emulation tries six reply formats one after the other (the log shows `reply format N`): after every reply that the firmware reports as too long the next call uses the next format. For a file that is written, `LOC` is the number of 256-byte records completely written (`bytes // 256`); for a file that is read, the number of the record that holds the next byte, counted from 1 (`position // 256 + 1`). Measured on 20 December 2026.
- **`INPUT #`.** The file is split into items like the real drive (rules in `docs/PROTOCOL-FINDINGS.md`): a number ends at a space, a string keeps its trailing spaces, only a quote at the start of a string is special, an item has at most 80 characters, and `INPUT #` behind the last item gives ERROR 8. `INPUT #n,X$` and `INPUT #n,X` (commands 13 and 14) return one element per request: it ends at a comma or at the end of the line, quotes protect commas, and `1A` is the end of the file.
- **`EOF`.** For a file that is read it is false directly after `OPEN`, also for an empty file (or one that holds only the `1A`), and becomes true when an `INPUT #` has read the last item.
- **End mark.** A file opened for `OUTPUT` or `APPEND` gets the end mark `1A` at `CLOSE` (also an empty one), and `APPEND` replaces the old `1A`. `LOF` is the file size including the `1A`.
- **Arrays.** `INPUT #n,A(*)` (command 20) answers the first element like `INPUT #n`; the pocket computer then sends `FF` per further element (or `00` at the end), and each `FF` is answered with element, `00`, sum, status `00` without a status byte in front (see `docs/reference/CALC-U-INPUT-ARRAY.md`; confirmed with `STUDCAL.BAS` on a PC-1403H). `INPUT #n,A$(*)` (command 1F) runs the same sequence with string elements (`examples/STRARRAY.BAS`; confirmed on a PC-1403H with a real CE-140F and on the emulator). `PRINT #n,A(*)` writes all elements in one frame, one per line.
- **File names.** A file name without extension arrives as `NAME.` and is used as `NAME`.

**Logging.** The frame of a command that is not implemented is always written to the log (`frame (n bytes): ...`). The raw frame of every disk command is written to the debug log as `Disk command (n bytes): ..`. The command `CLOSE <All>` (`04 FF`), which the pocket
computer sends at the end of a program, is logged only when a file was open, so a program that only prints leaves nothing in the log.
`tests/ce140f_golden.json` holds replies, logs and resulting files of the original C# code for many
command sequences; the unit tests replay them against the Python port.
`tests/make_ce140f_golden.py` regenerates that file (it needs the .NET SDK and the harness in
`tests/reference_csharp/`).

## Firmware switches and behaviour

At the top of `SharpStreamSafe.ino`:

- `LEADER_MS` (default `2000`): length of the leader tone in milliseconds in front of a cassette that the Arduino sends. Raise it for a pocket computer that needs a longer one. The identification of the firmware shows it (`leader 2s`).
- `ANSWER_DEVICE_20` (default `1`): also acknowledge device code 0x20, which the pocket
  computers send before printing. The PC-1360 hangs without it; the others do not mind.
- `ACK_TAPE_SELECT` (default `1`): CSAVE also acknowledges the tape device select (0x10) when the app
  is already waiting, as the main loop does otherwise.
- `TAPE_CYCLES` (default `1`): CSAVE counts the cycles of the cassette tones (8 high cycles are a 1 bit,
  4 low cycles a 0 bit) instead of measuring fixed 2 ms windows. The old method only tolerates about
  ±2 % deviation of the pocket computer's bit timing; the PC-1360 CSAVE showed bit errors with it.
  Set to `0` to go back to the old decoder.
- `TAPE_DEBOUNCE_US` (default `30`): ignores changes of the cassette line shorter than this (microseconds).
- `TAPE_HISTOGRAM` (default `0`): after a CSAVE the debug log shows how long the cassette cycles lasted
  (`cycle length histogram (us:count)`), to analyse a pocket computer with timing problems.
- `PIN_TRACE` (default `0`): report every change of the Sharp lines (BUSY, DOUT, XOUT, DIN,
  SEL2, SEL1) and of ACK to the debug log as `Pins +n ms: ...`. The times are taken by the app
  (about 80 ms resolution), so only the order of the changes is reliable.

## Disk replies that are too long

If the pocket computer stops taking the bytes of a disk reply (a reply that is longer than it reads), the firmware
waits one second (before: ten), gives the data lines SEL1, SEL2, DOUT and DIN back to the pocket computer, drops ACK and reports
`the pocket computer accepted only N of M bytes of the disk reply`. Before, the lines stayed driven and the next disk
command of the pocket computer failed (ERROR 8). The message shows how long a reply must be.

## Printer codes

The firmware sends the printer codes unconverted (its label ends with `print raw`). The app converts
them for the selected model: PC-1350/1360, PC-14xx and PC-E use 0xF0 for the digit zero, the PC-1245/1251
send plain ASCII, and the PC-1260/1261/1262 send every code shifted left by one bit. With an older
firmware the app leaves the codes as they are. The firmware also always drives ACK low outside of
a handshake; before, a failed device select left it high, which kept the PC-1251/1260/1262 from printing.

Flashing and rebuilding the firmware: `INSTALL.md`, step 5. `firmware/make-hex.sh` builds `SharpStreamSafe.hex` without the Arduino IDE.

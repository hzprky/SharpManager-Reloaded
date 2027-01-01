# LOCMEAS: LOC, LOF and EOF on the real CE-140F

Program: `linux/examples/LOCMEAS.BAS` (19 December 2026). Use a PC-1403 or PC-1403H with a **real** CE-140F (without the Arduino) and a disk with at least 2 KB free.
The program writes eight files one after another under the name `X:LOCM.DAT`, reads each one back and shows the answers of `LOC`, `LOF` and `EOF`. Delete `X:LOCM.DAT` yourself before a new run and after the last one (`KILL "X:LOCM.DAT"` typed as a direct command: on the PC-1403 `KILL` does not work inside a program, so line 240 is a `REM`).

The questions it answers (the operation manual only says that `LOC` counts the 256-byte records read or written since `OPEN`):

- What does `LOC` give while a file is written, and when does it change: at 256 bytes, after 256 bytes, with every `PRINT #`?
- What does `LOC` give while a file is read, after the first `INPUT #` and at the end?
- What does `LOF` give while a file is still open for `OUTPUT` (before the 1A is added)?
- Is `EOF` false directly after `OPEN` for an empty file (the Calc-U documentation says so), and true after the last item?

## How to run

1. Get the program into the PC-1403: with the Linux app and the Arduino (**Send .bas**, then `CLOAD`), or type the 26 lines. Then connect the real CE-140F instead of the Arduino. Make sure that no old `X:LOCM.DAT` is on the disk.
2. `RUN`. The program starts with `WAIT`, so every line stays until you press ENTER. There are three lines for each of the eight sizes (24 lines).
3. Write the lines down (or take a photo of each) and send them. The sizes are 0, 3, 80, 254, 256, 258, 512 and 1000 bytes.

## What the lines mean

| Line | Meaning |
|---|---|
| `N<size> O<a> W<b> F<c>` | `<size>` bytes were written (without the 1A). `O`: `LOC` right after `OPEN ... FOR OUTPUT`. `W`: `LOC` after writing, file still open. `F`: `LOF` after writing, file still open. |
| `R F<d> L<e> E<f>` | the file is closed and opened `FOR INPUT`. `F`: `LOF`, `L`: `LOC`, `E`: `EOF`, all directly after `OPEN`. |
| `K<k> L1=<x> LE=<y> E<z>` | one `INPUT #` per line until `EOF` is true. `K`: number of items read, `L1`: `LOC` after the first `INPUT #`, `LE`: `LOC` at the end, `E`: `EOF` at the end. |

The file holds lines of 78 characters (80 bytes with CR LF) and one shorter line at the end; the number of items to expect is 1, 1, 1, 4, 4, 4, 7 and 13
(for size 0 the real drive should give one empty item, see below).

## What is known and what is guessed

| Value | Known or expected | Source |
|---|---|---|
| `R F` | `<size> + 1`: `LOF` counts the 1A, 1 for an empty file | measured on the real drive (`docs/measurements/ce140f-real`, Calc-U documentation) |
| `R E` | 0, even for size 0 | Calc-U documentation, rule 11 (measured 18 December 2026) |
| `K` for size 0 | 1 (one empty item), then `E` 1 | the same |
| `E` at the end | 1 | the same |
| `F` while writing, `O`, `W`, `L`, `L1`, `LE` | **not known** | this is what the test measures |

Before the measurement the emulator answered with the position in the file divided by 256, rounded up.
For the final position (`LE`) that gave 0, 1, 1, 1, 1, 2, 2 and 4 for the eight sizes; the real values are 1, 1, 1, 1, 2, 2, 3 and 4.
The real values decide which rule the emulator gets (see the result below).

## Result (20 December 2026)

Run on a PC-1403H with a CE-140F; the 24 lines are in `docs/measurements/ce140f-real/LOCMEAS-RESULTS.txt`, the table and the rules are in the `README.md` of that folder.
`LOC` of a file that is written is `bytes // 256`, of a file that is read `position // 256 + 1` (1 right after `OPEN`); `LOF` of an open output file is the bytes written so far; `EOF` is false directly after `OPEN`.
The emulator follows this since package 2026-12-20_02. The program needed two changes on the PC-1403 (`LET` after `THEN`; `KILL` only as a direct command), which are in `LOCMEAS.BAS` now.
The first two sizes showed 80 bytes more than written, most likely a leftover `X:LOCM.DAT`; delete the file before a run.

Optional: the program may run unchanged on a PC-1600 with a CE-1600F; if the PC-1600 refuses a line, send the message and the line number.

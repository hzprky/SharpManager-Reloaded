# ERRTEST: which ERROR number does a failing disk command give?

Question: when a disk command fails, the status byte of the drive decides the message on the pocket computer. According to the ROM (Calc-U documentation by Martin Erzberger, section 4.2):
a status from 10 to FE gives **ERROR 8**, the status FF gives **ERROR 1** (and for `COPY` "INSERT DISK INTO d:"). Our emulation answers every failure with the single byte `FF`.
What a real CE-140F shows for the same failures is not recorded yet. This test compares the two, with typed commands only (no program).

## Preparation

- A PC-1403 or PC-1403H. Use a disk (or, for the Arduino, a disk folder) **without any file whose name starts with NOFILE or OTHER**.
- Part A: the real CE-140F connected. Part B: the Arduino with the emulation and an empty or ordinary disk folder.
- Type each command in RUN mode (no program loaded is fine) and press ENTER. Write down the message (`ERROR 8`, `ERROR 1`, another number, or no error).
  If the PC-1403 does not accept a command in this form, write down that and the message.

## The commands

| # | Command | The emulation answers today | Real CE-140F | Arduino |
|---|---|---|---|---|
| 1 | `OPEN "X:NOFILE.DAT" FOR INPUT AS #2` | `FF` | | |
| 2 | `LOAD "X:NOFILE.BAS"` | `FF` (setting `disk_not_found_status`) | | |
| 3 | `KILL "X:NOFILE.DAT"` | `FF` | | |
| 4 | `NAME "X:NOFILE.DAT" AS "X:OTHER.DAT"` | `FF` | | |
| 5 | `SET "X:NOFILE.DAT","P"` | `FF` | | |
| 6 | `PRINT EOF(3)` (file number 3 is not open) | `FF` | | |
| 7 | `PRINT LOF(3)` | `FF` | | |
| 8 | `PRINT LOC(3)` | `FF` | | |
| 9 | `CLOSE #3` | `FF` | | |

What the Arduino shows is what the ROM does with `FF`, so for part B you should expect `ERROR 1` where the ROM says so; send me the table with what you really see.
The log of the app writes the command and the failure for every line (for example `File "NOFILE.DAT" not found`); a screenshot or the log text of part B helps.

## Optional experiment (part C)

To see that the status byte decides the message: in `~/.config/sharpmanager/settings.json` set `"disk_not_found_status": 16` (that is 10 in hexadecimal), restart the app,
connect the Arduino and run command 2 (`LOAD "X:NOFILE.BAS"`) again. If the ROM works as documented, the message is now `ERROR 8`. Set the value back to 255 afterwards if you like
(or leave it; the package will not change the default before the result is known).

## Result (20 December 2026)

The real CE-140F showed ERROR 8 for commands 1 to 8 (the `KILL` without `X:` gave ERROR 1, also in the emulation, so that message comes from the pocket computer), and no message for `CLOSE #3`.
The emulation with `FF` showed ERROR 1 everywhere, and with `disk_not_found_status` 16 `LOAD` showed ERROR 8: the status byte decides the message, as the ROM says.
Since package 2026-12-21_01 the emulation answers every failure with the status `10`; the full record is in `docs/measurements/ce140f-real/ERRTEST-RESULTS.md`.

## What happens with the result

If the real CE-140F shows ERROR 8 for these failures, the emulation will answer with a status from 10 to FE instead of `FF` (and `FF` stays for the disk change of `COPY`).
If the real drive shows something else for some commands, the table says which one.

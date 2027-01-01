# Files from the real CE-140F (12 December 2026)

Written with a PC-1403H and a CE-140F (`EOFTEST.BAS`, `STUDCAL.BAS`) and copied to the Linux computer through a PC-1600 and a CE-1600F.
The bytes are the hex dumps of the maintainer, reproduced. Every file ends with `1A`.

| File | Size | LOF on the PC-1403 (real) | LOF in the emulator before the change |
|---|---|---|---|
| EOFT0.DAT | 1 | 1 | 0 |
| EOFT1.DAT | 5 | 5 | 4 |
| EOFT2.DAT | 9 | 9 | 8 |
| EOFT3.DAT | 9 | 9 | 8 |
| EOFT4.DAT | 19 | 19 | 18 |

Conclusions: (1) The CE-140F always appends `1A` at CLOSE, even to an empty file. (2) APPEND overwrites the old `1A` (EOFT3 has only one,
at the end). (3) `LOF` is the file size in bytes including `1A`. (4) `PRINT #2,A(*)` stores the elements as the emulator does (element, CR LF).
The Calc-U documentation of the CE-140F (Martin Erzberger) says "no 1A" for PRINT #; the hardware is right.

# LOCMEAS: LOC, LOF and EOF (20 December 2026)

Run by the maintainer on a PC-1403H with a real CE-140F, with `linux/examples/LOCMEAS.BAS` (see `docs/LOCMEAS-INSTRUCTIONS.md`). The 24 lines as written down are in
`LOCMEAS-RESULTS.txt` (line 09 had been written down as `K1. K1=1, LE=1. E1.`; the maintainer checked his photos on 20 December 2026 and corrected it to `K1. L1=1. LE=1. E1.`, which the table already used; the comma in line 10, `W0, F254`, is a punctuation slip for `W0. F254`). Two changes were needed in the program
for the PC-1403: after `THEN` an assignment needs `LET`, and `KILL` works only as a direct command (it is a `REM` line now).

| Bytes written | `LOC` after OPEN OUTPUT | `LOC` after writing | `LOF` while open | `LOF` after reopening | `LOC` after OPEN INPUT | `EOF` after OPEN | items read | `LOC` after the first `INPUT #` | `LOC` at the end | `EOF` at the end |
|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 0 | 0 | 80 (*) | 81 (*) | 1 | 0 | 1 | 1 | 1 | 1 |
| 3 | 0 | 0 | 83 (*) | 84 (*) | 1 | 0 | 2 (*) | 1 | 1 | 1 |
| 80 | 0 | 0 | 80 | 81 | 1 | 0 | 1 | 1 | 1 | 1 |
| 254 | 0 | 0 | 254 | 255 | 1 | 0 | 4 | 1 | 1 | 1 |
| 256 | 0 | 1 | 256 | 257 | 1 | 0 | 4 | 1 | 2 | 1 |
| 258 | 0 | 1 | 258 | 259 | 1 | 0 | 4 | 1 | 2 | 1 |
| 512 | 0 | 2 | 512 | 513 | 1 | 0 | 7 | 1 | 3 | 1 |
| 1000 | 0 | 3 | 1000 | 1001 | 1 | 0 | 13 | 1 | 4 | 1 |

(*) The first two sizes show **80 bytes more** than written (the file had one line of 78 characters more, and for size 3 the program read two items instead of one). It looks like a file `X:LOCM.DAT`
of 80 bytes that was already on the disk. They are not used for the rules below and are not explained yet. From size 80 on every file has exactly the written bytes plus the `1A`.

Rules (sizes 80 to 1000, the pattern is the same in all):

1. **`LOC` of a file that is written** is the number of 256-byte records completely written: 0 after `OPEN`, `bytes // 256` afterwards (1 after 256 bytes, 3 after 1000).
2. **`LOC` of a file that is read** is the number of the record that holds the next byte, counted from 1: 1 right after `OPEN`, `position // 256 + 1` afterwards (2 at the end of 256 bytes, 4 at the end of 1000).
3. **`LOF` of a file that is still open for `OUTPUT`** is the number of bytes written so far (without the `1A`, which `CLOSE` adds); after reopening it is one more.
4. **`EOF` is false directly after `OPEN FOR INPUT`** and true after the last item. This is the case for every size here; the file of size 0 does not show the empty-file rule of the Calc-U documentation,
   because that file was not empty (81 bytes).

# INPUT # splitting and FILEFUNC with the emulator and the real drive (20 December 2026)

Run by the maintainer on a PC-1403H, first with the Arduino and the emulation of package 2026-12-20_05, then with a real CE-140F:

- `STUDCAL.BAS` (`INPUT #2,A(*)` and numbers) ran without any problem.
- `FILETEST.BAS` (writes and reads five records) ran without any problem; a temporary change that reads behind the end of the file gave **ERROR 8**, as expected.
- `FILEFUNC.BAS` (`linux/examples/FILEFUNC.BAS`, reads `FILETEST.DAT`, 98 bytes) printed the same lines with the emulation and with the real drive (with `LPRINT` on the Arduino, with `PRINT` on the real drive):

```
EOF=0  LOC=1  LOF=98                       before the first INPUT #
RECORD  1.   1.   LOC=1  EOF=0
RECORD  2.   4.   LOC=1  EOF=0
RECORD  3.   9.   LOC=1  EOF=0
RECORD  4.  16.   LOC=1  EOF=0
RECORD  5.  25.   LOC=1  EOF=1             EOF is true after the last number
```

So the new splitting (numbers without spaces, strings read as items) and `EOF`, `LOC`, `LOF` agree with the real CE-140F in this run.
The file `FILETEST.DAT` is in `linux/examples/`; `test_filefunc_run_of_20_december_gives_the_values_of_the_real_drive` repeats the run.

# ERRTEST: ERROR numbers of failing disk commands (20 December 2026)

Run by the maintainer on a PC-1403H, with the commands of `docs/ERRTEST-INSTRUCTIONS.md`: on the real CE-140F, on the emulation with the status `FF` for every failure, and on the emulation with
`disk_not_found_status` 16. The record is `ERRTEST-RESULTS.md` (the words "keine Meldung" are written as "no message"; two file names have typos, `MOFILE.DAT` and `NOFILE-DAT`, which are also files that do not exist).

| Command | Real CE-140F | Emulation, status FF | Emulation, `disk_not_found_status` 16 |
|---|---|---|---|
| `OPEN "NOFILE.DAT" FOR INPUT AS #2` | ERROR 8 | ERROR 1 | ERROR 1 |
| `LOAD "NOFILE.BAS"` | ERROR 8 | ERROR 1 | **ERROR 8** |
| `KILL "NOFILE.DAT"` (no `X:`) | ERROR 1 | ERROR 1 | ERROR 1 |
| `KILL "X:NOFILE.DAT"` | ERROR 8 | ERROR 1 | ERROR 1 |
| `NAME "X:..." AS "..."` of a missing file | ERROR 8 | ERROR 1 | ERROR 1 |
| `SET "X:NOFILE.DAT","P"` and `" "` | ERROR 8 | ERROR 1 | ERROR 1 |
| `EOF(3)`, `LOF(3)`, `LOC(3)` (file 3 not open) | ERROR 8 | ERROR 1 | ERROR 1 |
| `CLOSE #3` | no message | no message | no message |

So the real drive answers every failure with a status from 10 to FE, and the status byte decides the message. The emulation answers with `10` since package 2026-12-21_01.


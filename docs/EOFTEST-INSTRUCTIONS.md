# EOF test: does the real CE-140F write an end byte (1A) into its files?

Program: `linux/examples/EOFTEST.BAS` (PC-1403 with a **real** CE-140F, without the Arduino). It writes five files with known content
and then reads `LOF` of each file on the PC-1403.

Procedure: load the program and `RUN` it. After `WRITTEN` continue with `CONT`; five times `X:EOFTn.DAT LOF=...` appears (`CONT` each time).
Then put the floppy disk into the CE-1600F of the PC-1600 and look at the file sizes (and, if possible, at the bytes).

| File | The program writes | Content without end byte | Size without 1A | Size if 1A is written at CLOSE |
|---|---|---|---|---|
| EOFT0.DAT | OPEN, CLOSE (nothing written) | empty | 0 | 1 |
| EOFT1.DAT | `PRINT #2,"AB"` | `41 42 0D 0A` | 4 | 5 |
| EOFT2.DAT | two PRINT #: "AB", "CD" | `41 42 0D 0A 43 44 0D 0A` | 8 | 9 (10 if 1A comes after every PRINT #) |
| EOFT3.DAT | "AB", CLOSE, APPEND, "CD" | `41 42 0D 0A 43 44 0D 0A` | 8 | 9 (10 if the old 1A stays in the middle of the file) |
| EOFT4.DAT | `PRINT #2,A(*)` with A = 0, 1, 2 | `20 30 2E 20 0D 0A 20 31 2E 20 0D 0A 20 32 2E 20 0D 0A` | 18 | 19 |

Evaluation: an additional byte at the end of the file (usually `1A`) means that the real CE-140F writes an end byte at CLOSE. A size of 1 for
EOFT0 is the clearest sign. EOFT3 shows whether the byte is overwritten by APPEND. EOFT4 shows how the drive really stores the elements of
`PRINT #2,A(*)` (separators). If the CE-1600F shows the size in sectors or clusters, please look at the bytes instead (hex dump or a copy
on the PC).

Please also note the `LOF` values of the PC-1403: they show what the real CE-140F answers (so far the emulator returns the length in bytes,
which was a guess).

## Result (12 December 2026, real CE-140F)

Every file ends with `1A`: the sizes are 1, 5, 9, 9 and 19 (column "Size if 1A is written at CLOSE", the first value each time).
EOFT2 and EOFT3 contain only a single `1A`, at the end. Files and evaluation: `docs/measurements/ce140f-real/`. The emulator now writes the `1A` too.
Note: the program uses `N$(0)*14` instead of `N$`, because simple string variables hold only 8 characters (a change made by the maintainer).

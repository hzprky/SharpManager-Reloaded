# MCTEST: SAVE M and LOAD M on the real CE-140F and on the emulator (optional)

Optional since 13 December 2026: a round trip with `MON.BIN` (load from the Linux disk, `SAVE M` back) already gave an identical file, and the drive only stores bytes.
The addresses are evaluated by the pocket computer. Use this test for the relocated `LOAD M` and the missing execution address if you want to check them.

`linux/examples/MCTEST.BAS` fills 16 bytes of RAM at `&F200-&F20F`, and the commands `SAVE M` and `LOAD M` are typed as direct commands (`LOAD` is a direct
command only). Run the same steps on the real CE-140F and on the Arduino emulator and compare the files and the log. `&F200` lies inside the range
`&F100-&F24F` that is free on the PC-1403H of the maintainer; change the addresses in the program and in the commands if your memory differs.

| Step | Real CE-140F and emulator | Expected |
|---|---|---|
| 1 | `DEF A` (fills `&F200-&F20F` with `01 11 21 ... F1`) | |
| 2 | `SAVE M"X:MCTEST.BIN",&F200,&F20F,&F208` | file of 32 bytes |
| 3 | `DEF B` (wipes the block) | |
| 4 | `LOAD M"X:MCTEST.BIN"`, then `DEF C` | `1936` |
| 5 | `LOAD M"X:MCTEST.BIN",&F300`, then `DEF D` | `1936` (loaded to another address) |

Expected file (32 bytes): header `FF 20 00 00 10 10 00 00 00 F2 00 08 F2 00 00 0F`, then `01 11 21 31 41 51 61 71 81 91 A1 B1 C1 D1 E1 F1`.
Please send the hex dump of the file written by the real drive and the one written by the emulator, and the log of the emulator for steps 2, 4 and 5.
Also `SAVE M"X:MCTEST2.BIN",&F200,&F20F` (without the execution address) once, and note what `FILES` shows for `MCTEST.BIN`.

Result (13 December 2026, maintainer, emulator): `MCT-A` and `MCT-B` were written with the correct header (load `&F200`, no start address), `LOAD M` restored them, and both loaded to `&F300` gave the sums 1936 and 0 as expected.

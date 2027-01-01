# Regression test of 22 December 2026

Test of version 0.9.0 (package `2026-12-21_04`) on all pocket computers of the maintainer, with the Arduino interface. The report is kept as it was written (in German).

| File | Content |
|---|---|
| `REGRESSION-TEST-REPORT.md` | the report of the test, device by device (written before the fixes of version 0.9.1: the first PC-1251 items are the failures that were fixed afterwards) |
| `E500-CE140F-log.txt`, `E500-CE140F-printout.txt` | log and printer strip of `FILEFUNC.BAS` and `FILETEST.BAS` on a PC-E500 with the CE-140F emulation (all as expected; `EOF`, `LOC`, `LOF` as on the PC-1403H) |
| `pc-1251/RSV-CSAVE-M.tap`, `.bin` | `CSAVE M "RSV";&B800,&B82F` of a PC-1251 (the RSV memory with two defined keys), received by version 0.9.1: type `0x26`, name `RSV`, 48 bytes; the `.bin` has the 16-byte header of the CE-140F. Sending the `.bin` back with **Send .bin...** and `CLOAD M` restored the memory (confirmed 22 December 2026) |
| `e-series-tape/` | recordings of `10 REM TEST` / `20 LPRINT "XIAN WAS HERE"` saved with `CSAVE` on a **PC-E220** and a **PC-E500** (`TESTE220.wav`, `TESTE500.wav`: mono, 16 bit, 11025 Hz), made with a CE-124, a small USB sound card and Audacity on Linux Mint 22.3, and the files that the PocketTools made from them (`.IMG`, `.CFG` with `basefreq=3000`, `realfreq=2940`, and the `.BAS` source). Reference material for the cassette format of the E series, which is not implemented yet |

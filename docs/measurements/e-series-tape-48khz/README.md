# E-series cassette recordings (48 kHz)

Recordings of the cassette signal of the PC-E500 and PC-E220 (CE-124, USB sound card, Audacity, mono, 48 kHz; the files made with `bin2wav` are 8 bit).
`analyze_tape.py` decodes them (`python3 -I analyze_tape.py *.wav`), `RESULTS.txt` is its output. The format is described in `docs/E-SERIES-TAPE-FORMAT.md`.

| File | Content |
|---|---|
| `E500_no_name.wav`, `E500_name_TEST.wav` | `CSAVE` of a two-line program without and with the name `TEST` (PC-E500) |
| `E220_no_name.wav`, `E220_name_TEST.wav` | the same program on the PC-E220 |
| `E500_long_program_HEXMON.wav` | `HEXMON`, 700 bytes, saved by the PC-E500 (a version of `HEXLIST.BAS`) |
| `E500_long_program_bin2wav.wav` | `HEXLIST.BAS` converted with `bin2wav` and loaded into the PC-E500 (test passed) |
| `E220_long_program_HLISE220.wav` | `HEXLIST.BAS` saved by the PC-E220 as `HLISE220` (`HEX` is unknown on the PC-E220, the program loads but does not run) |
| `E220_long_program_bin2wav.wav` | the same program from `bin2wav` for the PC-E220 (byte-identical to the real recording) |
| `E500_CSAVEM_VAR_313_bytes.wav`, `E500_CSAVEM_24_bytes.wav` | `CSAVE M` of memory areas of the PC-E500 (the second is `&B80E8` to `&B80FF`) |
| `E500_CSAVEM_VAR_312_bytes_78064.wav` | `CSAVE M "VAR",&78064,&7819B` on a PC-E500 with a 256 KB RAM card (work memory from `&78000`); `A` to `L` are zero, from `&78116` a table instead of variables |
| `E220_CSAVEM_VAR_208_bytes.wav` | `CSAVE M "VAR";30720,30927`, the standard variables of the PC-E220 (loaded back with success) |
| `E500_OPEN_CAS_FILETEST.wav` | `OPEN "CAS:FILETEST.DAT" FOR OUTPUT` and five times `PRINT#1` on the PC-E500: the same type `04` structure with one data block of 256 bytes (87 bytes of text, then `1a` and old buffer content); the maintainer read the file back successfully |
| `E500_SAVE_CAS_HEXTLIST.wav` | `SAVE "CAS:HEXTLIST"` on the PC-E500: a file of the file control system (type `04`), header and 3 data blocks of 256 bytes, the program as ASCII text |
| `HEXLIST.BAS` | listing of the long program |

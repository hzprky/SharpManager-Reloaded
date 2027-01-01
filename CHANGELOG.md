# Change log

## 27.0.0 – 1 January 2027

The first published version (https://github.com/hzprky/SharpManager-Reloaded). The version numbering changed with the publication: `year.minor.fix`, the first number being the last two digits of the year (27 for 2027);
27.1.0 will bring new functions, 27.0.1 a fix. The versions 0.9.0, 0.9.1 and 0.10.0 below were development versions. Automatic tests: 181. The release file is `SharpManager-Reloaded-v27.0.0.zip`; the internal work documents (work list, session handover) are not part of it.

- **CE-140F emulation: file number #1 (PC-E500):** `SAVE "X:NAME",A` on the PC-E500 opens the file as #1 and got `Invalid file #1` (I/O error on the pocket computer). The emulation now accepts the file numbers #1 to #7 (before #2 to #7). Found in the hardware test of 1 January 2027; the test only checks the OPEN, PRINT # and CLOSE frames, the complete `SAVE ...,A` of the PC-E500 still has to be confirmed on the pocket computer.
- **CE-140F emulation: `SAVE "X:NAME",A` of the PC-E500 (text file):** the PC-E500 opens the file with `OPEN` as a numbered file and then sends the text command with that number (`16 01 chk`); the PC-1403 uses its own save command instead. Both ways now write the file (the log of 1 January 2027 showed an I/O error at the first text line). The lines are written at once, `CLOSE` adds the end mark `1A`. Not yet confirmed on the pocket computer.
- **Flashing and installation guide:** `firmware/flash-hex.sh` tries the old bootloader (57600 baud) and then the new one (115200 baud) by itself, has the options `--old-bootloader` and `--new-bootloader`, and offers to install `avrdude` when it is missing. `INSTALL.md` lists `avrdude` with the system packages, explains the two bootloaders, and describes the C23 problem only for old copies of the makefile (the makefile already selects `-std=gnu11`). `README.md`: quick start with unpacking and a note on `.venv`, firmware section with both ways, tested devices corrected (PC-1403 and PC-1403H, PC-1260 and PC-1262 were both used).
- **License:** SharpManager Reloaded is published under the Apache License 2.0. Philippe Cavenel gave his written permission (1 January 2027) for all his contributions (macOS V5.2 application, protocol code, Linux port, firmware changes). `NOTICE` was rewritten (origin, changes, third-party components); every Python source and firmware file now carries the copyright and license header; the About window shows the license. The PDF of the Calc-U documentation was removed from `docs/reference` (it is not ours to redistribute). The spelling is "license" everywhere (the *Licenses…* button of the About window).
- **Documentation:** `linux/README.md` is now the user guide (choosing the pocket computer, buttons and menu, settings file, CE-140F emulation, first hardware tests); the details for developers moved to the new `docs/DEVELOPER-NOTES.md`. Removed the outdated delivery notes of October 2026 and the duplicate installation text (`INSTALL.md` is the only installation guide). Small corrections in `INSTALL.md`.
- **Send text:** the dialog explains how the PC-E500 reads the file: `LOAD "CAS:NAME"` finds a BASIC program stored as `NAME.BAS`; every other extension and all data files need the full name with the extension (`LOAD "CAS:NOTES.TXT"`, `OPEN "CAS:DATA.DAT" FOR INPUT AS #1`). Confirmed on a PC-E500 on 1 January 2027 (transfer, `LOAD` of a BASIC text, `OPEN … FOR INPUT`).
- **Permission error:** when the serial port cannot be opened ("Permission denied"), the message now names the group of the port and gives the command to copy into a terminal: `sudo usermod -aG dialout $USER` (then log out and back in). The tape name length was measured on a PC-1403H: at most 7 characters (see `docs/PROTOCOL-FINDINGS.md`).
- **Pocket computer list:** `PC-1403/H` and `PC-1460` are separate entries (the old combined `PC-1403/H/60` in the settings file becomes `PC-1403/H`). The PC-1460 is handled like a PC-1403 (same cassette, printer and CE-140F behaviour).
- **File dialog:** the file list of Tk's dialog is dark in the dark theme (it was white); the label *Files of type* no longer has a grey patch. The light theme has warmer colours (cream and brown with an amber accent).
- **Firmware without the Arduino IDE:** `firmware/SharpStreamSafe.hex` (ATmega328P, 5 V, 16 MHz), `firmware/flash-hex.sh` (avrdude; 57600 baud for the Pro Mini and a Nano with the old bootloader, `--new-bootloader` for 115200) and `firmware/make-hex.sh` (build without the IDE). `INSTALL.md` step 5 has both ways. `SharpStreamSafe-arduino-ide.zip` and `firmware.diff` were renewed (they lacked the E-series changes).
- **New look and layout of the main window:** a dark theme with warm colours (the default) and a light theme, switched at once in the **Menu** (*Dark theme*) and kept in `settings.json` (`"theme": "dark"` or `"light"`). The window is grouped: connection row, group *Pocket computer* (model and cassette buttons with arrows: ↑ .tap, ↑ .bas, ↑ .bin…, ↑ text, ↓ CSAVE; hints give the full names), group *Disk (CE-140F)*, log and printer strip with small *Copy / Clear / Save…* buttons, and a status bar (connection, port, model, disk folder, Busy/Idle). It needs 860 instead of 1200 pixels of width. The options moved into the new **Menu** together with **About…** (version, package, firmware of the connected Arduino, what the program is based on, the license texts) and **Quit** (Ctrl+Q). The button images (`theme/`) are gone; the look is drawn by `linux/theme.py`. Automatic tests: 181.
- **Connection buttons:** *Connect* and *Disconnect* are wider; the red text "Disconnected" was cut off ("Disconnecte"). The log now says what the automatic connection does at start ("Connecting automatically to PORT…", or why it does not: no port chosen, port not found).
- **`setup-linux.sh` can be repeated after copying a new release over an old folder:** it now runs `make clean all`, so the PocketTools are always compiled again (before, `make` could keep an old binary when the new source file had an older date). `INSTALL.md` describes the update.
- **`build-linux.sh` removed** (with `requirements-build.txt`, the PyInstaller list): a program folder built on one computer cannot be copied to another one like an AppImage, so the script had no use for the installation. The package is installed with `setup-linux.sh` on each computer, as `INSTALL.md` describes.
- **`INSTALL.md`:** the serial group (`dialout`) is also needed for flashing the firmware; hint to check `groups` first, links to the Arduino support pages (port access, BRLTTY).
- **Clear message for files that are not text (Send .bas):** a file that starts with the byte FF (for example a program that a pocket computer saved itself with `SAVE`) gave the message `'utf-8' codec can't decode byte 0xff`. The dialog now starts with "Attention - the file NAME is probably a tokenized program, but pure ASCII text is expected!" and says what Send .bas needs (a text listing); UTF-16 files and other non-text files get their own hint. Found during the first installation on Linux Mint 27, 31 December 2026. Automatic tests: 170.
- **PocketTools build fixed for new compilers:** `linux/PocketTools/makefile` now builds with `-std=gnu11`. With C23 (the default of GCC 15, found on Linux Mint 27) the sources stopped with `'bool' cannot be defined via 'typedef'`. Found during the first installation on a fresh Linux Mint 27 system on 31 December 2026; checked here with `-std=gnu11` and `-std=gnu99`.

## 0.10.0 – 23 December 2026

The cassette of the **PC-E500 and PC-E220** works in both directions. It needs the newer firmware (the connection line ends with `tape E-series send/receive`) and the PocketTools 2.1.1 that are now part of the package.
New in this version: an installation guide (`INSTALL.md`). Automatic tests: 169.

- **Send .bas to the PC-E500 and PC-E220 (confirmed on both on 23 December 2026):** the same button as for the other models. `bas2img` converts the program, `etape.py` builds the two blocks of a `CSAVE` file and the driver sends them with a sync tone of 5 s
  (`"e_series_sync"` in `settings.json`, 0.5 to 20 s). After `CLOAD` the program runs with `RUN`, without `TEXT` and `BASIC`. The name field allows 8 characters (both models, as the manual says; the header has room for 16) and makes them capitals.
- **PocketTools 2.1.1 c1d2 bundled (bas2img 6.1.1, bin2wav 2.1.1, wav2bin 2.1.1, replacing 6.0.0 / 2.0.0 / 2.0.0a):** the new `bas2img` compiles the numbers and the branch distances of the PC-E500 BASIC (the old one stored 490 instead of 682 bytes for `HEXLIST.BAS`,
  so the program needed `TEXT` and `BASIC` after loading). The LGPL text and the notice requirement are included (`linux/PocketTools/NOTICE.txt`, `COPYING.LESSER`).
- **Receive CSAVE from the PC-E500 and PC-E220 (confirmed on 23 December 2026):** the same button. `CSAVE` is saved as a `.bas` file, `CSAVE M` as a `.bin` file with the data only (the log gives the start address) and `SAVE "CAS:NAME"` of the PC-E500 as a text file.
  The program name is proposed as the file name. If the blocks cannot be turned into a file (checksum, structure), the app offers to keep the signal as a WAV file that the pocket computer can load again.
  The app sees from the header when the file is complete and shows the save dialog at once (a damaged header still waits up to 20 s for another block).
- **Send .bin to the PC-E500 and PC-E220 (`CLOAD M`):** the same button and window as for the other models, with the load address in hexadecimal (up to 5 digits on the PC-E500, for example `B80E8`; 4 on the PC-E220), an optional entry address
  (the third value of `CSAVE M`) and an optional name of up to 8 characters. A raw file or a file with a CE-140F header is accepted as before; the header is dropped. The transfer to the PC-E500 works without an error message;
  checking the bytes in the memory is still open (the variable area of a PC-E500 with a RAM card could not be located).
- **Send text to the PC-E500:** a new button sends a text file as a file of the file control system (the kind that `SAVE "CAS:NAME"` writes). The transfer works (tested with `NAME.TXT`). The name needs an extension, because the PC-E500 completes `NAME`
  to `NAME.BAS` (`LOAD`) or `NAME.DAT` (`OPEN`) when it looks for a file. The name dialog proposes NAME.EXT from the file name (8 + 3 characters, capitals). Lines end with CR LF, UTF-8 text becomes the character set of the pocket computer (CP437, as in the BASIC source),
  any other file is sent byte for byte. Reading with `OPEN "CAS:NAME.TXT" FOR INPUT` and in TEXT mode is not tested yet; `LOAD` reports "Undefined line" for a text without line numbers, as expected. The PC-E220 has no files on the cassette and shows a note.
- **Window:** 1220 pixels wide (minimum 1200) for the extra button. The notes for the E models say what works.
- **Firmware (`firmware/SharpStreamSafe`):** new command 10 (`LoadTapeE`) sends E-series blocks (Timer 1 makes the signal, bit 0 = 336 us, bit 1 = 825 us) and new command 11 (`SaveTapeE`) receives them (period measurement, sync tone, start pattern 20 or 40,
  the bytes go to the app at once). The connection line ends with `tape E-series send/receive`. `firmware/simulation/` runs the real code of `Tape.ino` on the PC (10 tests). `firmware.diff`, `SharpStreamSafe-arduino-ide.zip` and a `.hex` do not contain these changes yet.
- **Driver and cassette format:** `linux/protocol.py` has the actions `send_e` and `receive_e`; `linux/etape.py` builds and splits the cassette files (header, checksums, names), writes the signal as a WAV file and decodes a recording.
  The format is in `docs/E-SERIES-TAPE-FORMAT.md`, the recordings are in `docs/measurements/e-series-tape-48khz/`. Hardware test tools: `linux/send_e_test.py` and `linux/receive_e_test.py`.

## 0.9.1 – 22 December 2026

A fix release after the regression test of all available pocket computers (PC-1251, 1261/1262, 1360, 1401/1402, 1403/H, 1450, 1460, E220, E500).

### Tested on real hardware

Regression test of all devices of the maintainer (`docs/measurements/regression-2026-12-22`): cassette transfer on the PC-1251, PC-1262, PC-1360, PC-1401, PC-1403H, PC-1450 and PC-1460; `LLIST` and `LPRINT` on all of them and on the PC-E220 and PC-E500;
the CE-140F emulation on the PC-1403H, PC-1360 and PC-E500. The PC-E220 does not know the CE-140F protocol. The cassette of the PC-E200/E220/E500 is not supported yet. The table is in `README.md`.

### Fixes

- **Receive CSAVE M** on the PC-1245/1251 (old series, cassette type `0x26`) now also writes the `.bin` file next to the `.tap`; before only the `.tap` was saved.
- **Save log** and **Save printout** open in the disk folder (the CE-140F folder); without a disk folder they open in the home folder.
- **Program names on the PC-1245/1251:** the app makes the name upper case (this model has capitals only) and says so in the log, and it refuses characters that this model cannot show (before, the PocketTools wrote a space for them silently).
- **Program names of the old series (PC-1245/1251):** the name of `CSAVE M "NAME"` is now read from the cassette (the old series write it in their own character codes, not ASCII); the save dialog proposes it as the file name (`RSV.tap`) and the log shows it.
- The dialog of **Send .bas** no longer says "RUN mode": `CLOAD` and `CSAVE` work in every mode of the pocket computer.

## 0.9.0 – 21 December 2026

The first numbered version of **SharpManager Reloaded**, a Linux application for Sharp pocket computers with an Arduino interface. Earlier work (the Ubuntu port of
SharpManager 1.0.5 and the PC-1403 adaptations of the SharpManager-Updated fork, October 2026) had no version number. `python3 linux/app.py --version` prints the version and the package state.

### What it does

- **Cassette transfer in both directions:** send BASIC programs (`.bas`, or a ready `.tap`) with `CLOAD`, send machine code with `CLOAD M`, receive `CSAVE` and `CSAVE M` as `.tap` plus `.bas` or `.bin`.
  Program names (`CLOAD "NAME"`, `CLOAD M "NAME"`) are supported and shown when receiving; the save dialog proposes the name as file name.
- **Printer strip:** everything the pocket computer prints (`LPRINT`, `LLIST`) appears on a paper strip next to the log, with its own **Copy**, **Clear** and **Save…**.
- **CE-140F disk emulation:** a folder of the PC acts as the disk drive (`SAVE`, `LOAD`, `FILES`, `KILL`, `NAME`, `COPY`, `SET`, `DSKF`, `OPEN`, `CLOSE`, `INPUT #` with arrays,
  `PRINT #`, `EOF`, `LOF`, `LOC`, `SAVE M`, `LOAD M`). The button **Binary file…** makes a disk file with the 16-byte header from a raw machine code file.
- **Firmware** (`firmware/SharpStreamSafe`, protocol 1.3): continuous cassette stream, machine code headers (`tape header 10/19`), and the length of the leader tone as a setting (`LEADER_MS` at the top of the sketch, default 2000 ms).

### Tested on real hardware

PC-1403H with a real CE-140F and with the Arduino (cassette, machine code, program names, disk emulation); PC-1360 and PC-E500 for the disk emulation. The behaviour of the emulation follows measurements
on a real CE-140F (`docs/measurements/ce140f-real`): `EOF`, `LOF`, `LOC`, the splitting of the items for `INPUT #`, and the error messages. 123 automatic tests pass.

### Changes in the last weeks

- Disk emulation: failures answer with the status `10`, so the pocket computer shows ERROR 8 like with a real drive (before: ERROR 1); `INPUT #` behind the end of the file gives ERROR 8; numbers
  arrive without spaces; `EOF` is false directly after `OPEN`; `LOC` and `LOF` as measured; `CLOSE` of all files is only logged when a file was open.
- The log of the app and the printed text are separated (printer strip). The connection line of the firmware is in English (`leader`, `continuous stream`, `guard`).
- The texts of the app were revised; the documentation, folder and file names are in English.

### Known limitations

- The cassette format of the PC-E200/E500 series and of the G series is **not implemented** yet (printing and the disk emulation work with these models).
- The header of machine code files is known for the PC-1403, PC-1403H and PC-1460; the PC-1360 and the PC-E500 differ (`docs/reference/Header_PC-1403_for_machine_language.md`).
- `LOC` of a file opened with `APPEND` was not measured on a real drive.
- A ready-made `.hex` of the firmware is not included yet; compile the sketch with the Arduino IDE.
- The macOS app of the original may not recognize the continuous stream of the firmware with the new English connection line (see `firmware/README.txt`).

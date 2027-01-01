# SharpManager Reloaded

A Linux application (Python and Tk) that connects Sharp pocket computers to a PC through a small Arduino interface:

- **Cassette transfer in both directions:** send BASIC programs (`.bas`, or a ready `.tap`) with `CLOAD`, send machine code with `CLOAD M`,
  and receive `CSAVE` / `CSAVE M` as `.tap` plus `.bas` or `.bin`.
- **Printer output:** everything the pocket computer prints (`LPRINT`, `LLIST`) appears on a paper strip, like the one of the CE-126P printer, right next to the log. The strip can be copied, cleared and saved.
- **CE-140F disk emulation:** a folder of the PC acts as the floppy disk drive of the pocket computer (`SAVE`, `LOAD`, `FILES`, `OPEN`, `INPUT #`,
  `PRINT #`, `SAVE M`, `LOAD M` and more).

It is based on SharpManager 1.0.5 (Wayne Venables, Codaris Computing, Apache License 2.0) and on the SharpManager-Updated fork with the PC-1403
adaptations made with Philippe Cavenel in October 2026. See `LICENSE` and `NOTICE`. The PocketTools in `linux/PocketTools` have their own terms.

## Status

**Version 27.0.0** (see `CHANGELOG.md`; `python3 linux/app.py --version` prints it). Project page: https://github.com/hzprky/SharpManager-Reloaded. Tested on real hardware with all the devices of the table below (regression test of 22 December 2026, `docs/measurements/regression-2026-12-22`).
The automatic tests (181) pass.

Version numbers have three parts, `year.minor.fix`: the first number is the last two digits of the year of the first release (27 for 2027); the minor number rises with new functions (the fix number starts again at 0); the fix number counts fixes. So 27.0.0 is followed by 27.1.0 for new functions and by 27.0.1 for a fix. Every change that belongs to a release is recorded in `CHANGELOG.md` under that version. The versions 0.9.0 to 0.10.0 in the change log were development versions before the publication.

What works, and what is still open:

- Program names (`CLOAD "NAME"`) work and were confirmed on a PC-1403H on 18 December 2026: a name field in **Send .bas** and **Send .bin…**, the name in the log when receiving,
  and the save dialog proposes the name as file name.
- The header of machine code files (`SAVE M` on the disk, and **Send .bin…**) is known for the PC-1403, PC-1403H and PC-1460 (`FF 20 00 00 ...`).
  The PC-1360 (`FF 30 00 00 ...`) and the PC-E500 differ, see `docs/reference/Header_PC-1403_for_machine_language.md`.
- The cassette of the **PC-E500 and PC-E220** works (confirmed on 23 December 2026) and needs the newer firmware (`tape E-series send/receive` in the connection line):
  **Send .bas** (the program runs after `CLOAD` without `TEXT` and `BASIC`), **Send .bin…** (`CLOAD M`; the transfer works, checking the stored bytes is open) and **Receive CSAVE** (`CSAVE` as `.bas`, `CSAVE M` as `.bin` without a header, and on the PC-E500
  `SAVE "CAS:NAME"` as text). **Send text** sends a text file to the PC-E500 (a file for `OPEN "CAS:NAME.EXT" FOR INPUT`; give the name with an extension; `LOAD "CAS:NAME"` finds `NAME.BAS` by itself, all other files need the full name on the pocket computer). Program names have up to 8 characters.
  The sync tone in front of each block is 5 s; to change it, put `"e_series_sync": 3` (seconds, 0.5 to 20; try 2, 3, 5 or 8) into `settings.json` (`~/.config/sharpmanager/settings.json`).
  The cassette format of the G series is different and not implemented yet; recordings of the PC-E220 and PC-E500 are in `docs/measurements/regression-2026-12-22/e-series-tape`.

### Tested devices

Tested by the maintainer with the Arduino interface. "Cassette" means `CLOAD`/`CSAVE` for BASIC and `CLOAD M`/`CSAVE M` for machine code, both directions, with program names where the model has them.

| Pocket computer | Cassette | `LLIST`, `LPRINT` | CE-140F disk emulation |
|---|---|---|---|
| PC-1251 (the PC-1245, 1252 and 1253 use the same cassette format, not tested) | works (machine code since 0.9.1) | works | not compatible with the CE-140F |
| PC-1260, PC-1261, PC-1262 (tested with the 1260 and the 1262) | works | works | not compatible with the CE-140F |
| PC-1360 | works | works | works |
| PC-1401, PC-1402 (tested with the 1401) | works | works | not compatible with the CE-140F |
| PC-1403, PC-1403H (tested with both; the ROMs are identical, the H only has more memory) | works | works | works (measured against a real CE-140F) |
| PC-1450 | works | works | not compatible with the CE-140F |
| PC-1460 | works | works | partially working (confirmed, not fully tested) |
| PC-E500 | works (BASIC, machine code and text files; since 0.10.0, a development version) | works | works (`LOAD`, `SAVE` and the file functions) |
| PC-E220 | works (BASIC and machine code) | works | not compatible with the CE-140F |

## Contents

```
README.md                      this file
INSTALL.md                     installation guide (Linux; what is missing for Windows and macOS)
CHANGELOG.md                   what each version brings and the known limitations
LICENSE, NOTICE                license and notices
linux/                         the application
    app.py                     window, transfers, file dialogs
    protocol.py                serial protocol of the Arduino firmware, cassette transfer
    ce140f.py, machinecode.py  CE-140F disk emulation, headers of machine code files
    etape.py                   cassette files of the PC-E500 and PC-E220 (blocks, headers, WAV signal); Send .bas, Send text and Receive CSAVE use it
    theme.py                   dark and light theme, tooltips
    receive_e_test.py, send_e_test.py   command line tools for the cassette of the PC-E500/E220 (see docs/E-SERIES-TAPE-FORMAT.md)
    icons/                     program icon (make_icons.py draws it)
    PocketTools/               converters (source only; setup-linux.sh compiles them)
    LICENSE-SharpManager.txt   license text of the original SharpManager (Apache-2.0)
    setup-linux.sh, run-linux.sh, requirements.txt
    examples/                  BASIC programs for the hardware tests (MCTEST.BAS, FILETEST.BAS, ...)
    tests/                     automatic tests and the reference data of the CE-140F emulation
    README.md                  use of the program, settings, CE-140F emulation, hardware tests
firmware/
    SharpStreamSafe/           the Arduino sketch (compile and flash it with the Arduino IDE)
    SharpStreamSafe.hex        the compiled firmware (ATmega328P, 5 V, 16 MHz)
    flash-hex.sh               flashes the .hex with avrdude, no Arduino IDE needed (see INSTALL.md, step 5)
    make-hex.sh                builds the .hex from the sketch without the IDE (for the maintainer)
    SharpStreamSafe-arduino-ide.zip    the same sketch as a ZIP for the IDE
    firmware.diff              differences to the firmware of the fork
    simulation/                tests of the cassette signal decoder on the PC
    README.txt                 history of the firmware changes
docs/
    FILE-FORMATS.md            disk file formats of the CE-140F (measured)
    MCTEST-INSTRUCTIONS.md     test of SAVE M / LOAD M
    EOFTEST-INSTRUCTIONS.md    measurement of the end byte of the CE-140F
    LOCMEAS-INSTRUCTIONS.md    measurement of LOC, LOF and EOF on the CE-140F
    ERRTEST-INSTRUCTIONS.md    comparison of the ERROR numbers of failing disk commands (real CE-140F against the emulation)
    PROTOCOL-FINDINGS.md       findings about the protocol (hardware, serial protocol, tape, CE-140F)
    DEVELOPER-NOTES.md         details of the CE-140F emulation, firmware switches, printer codes
    E-SERIES-TAPE-FORMAT.md    cassette format of the PC-E500 and PC-E220 (measured), with the reading of files sent by Send text
    reference/                 reference notes (machine code, INPUT #n,A(*), headers per model)
    measurements/              files and logs measured on real hardware
examples/                      sample BASIC programs and transfer test files
```

## Quick start (Ubuntu or Linux Mint)

```bash
unzip SharpManager-Reloaded-v27.0.0.zip    # the release from the GitHub page (or: git clone https://github.com/hzprky/SharpManager-Reloaded.git)
cd SharpManager-Reloaded-v27.0.0/linux     # with git clone: cd SharpManager-Reloaded/linux
./setup-linux.sh        # private Python environment (.venv) with pySerial, and the PocketTools
./run-linux.sh          # starts the application
```

The `.venv` folder keeps pySerial inside the program folder, so nothing is installed system-wide (newer Ubuntu and Mint versions refuse `pip install` outside
a virtual environment). `setup-linux.sh` creates it for you; you never need to activate it, `run-linux.sh` uses it.

The full installation guide (packages, serial port permissions, flashing the Arduino, first start, problems) is in [`INSTALL.md`](INSTALL.md).

Details, the model list and the hardware test list are in `linux/README.md`. For the automatic tests (they need a display, or `xvfb-run`, and the
compiled PocketTools):

```bash
cd linux
.venv/bin/python -m unittest discover -s tests -v
```

## Firmware

The Arduino needs the firmware once. There are two ways (an Arduino with the ATmega328P at 16 MHz; this project uses a Pro Mini with an FTDI cable):

- **Without the Arduino IDE (easiest):** flash the ready-made `firmware/SharpStreamSafe.hex` with `firmware/flash-hex.sh`. The script uses the small tool
  `avrdude` and offers to install it if it is missing (INSTALL.md, step 5, way A).
- **With the Arduino IDE:** compile and upload `firmware/SharpStreamSafe` (INSTALL.md, step 5, way B). Choose this if you want to change the sketch.

After connecting, the log shows the identification of the firmware; machine code on cassette (`CLOAD M`) needs a firmware whose identification ends with
`tape header 10/19`, and the app says so if it is older.

The pocket computers differ in how long a leader tone (the synchronization tone before the data) they need for `CLOAD`. The length is set by `LEADER_MS`
in the settings block at the top of `firmware/SharpStreamSafe/SharpStreamSafe.ino` (default 2000 ms, allowed 100 to 60000 ms). Change it, compile and upload the sketch again;
the connection line in the log of the app shows the value (`leader 2s`, or for example `leader 3500ms`).

## Documentation language

The documentation is in English. Only a few comments in the older measurement logs in `docs/measurements` are still German; they are records of the development and are not translated.

## Acknowledgements

SharpManager Reloaded builds on the work of others. Many thanks to:

- **Wayne Venables** (Codaris Computing) for SharpManager, the original application, the protocol and the Arduino firmware that everything here grew from (https://github.com/codaris/SharpManager).
- **Philippe Cavenel** for SharpManager-Updated: the macOS application, the continuous cassette stream of the firmware and the Linux port (https://github.com/PhilippeCavenel/SharpManager-Updated), and for his generous permission to build on it.
- **Martin Erzberger** for the Calc-U documentation of the CE-140F, which was a reference for the disk emulation (https://github.com/tinue).
- **The authors of the PocketTools** (Joachim Bohs, Norbert Roll, Manfred Nosswitz, Olivier De Smet, Torsten Muecker, Robert van Engelen and others) for bas2img, bin2wav and wav2bin.

## License

SharpManager Reloaded is licensed under the **Apache License, Version 2.0** (`LICENSE`). Copyright 2026-2027 Christian Becker.
It is derived from SharpManager (Copyright 2024 Wayne Venables / Codaris Computing, Apache-2.0, https://github.com/codaris/SharpManager) and from
SharpManager-Updated (Copyright 2026 Philippe Cavenel, published here under the Apache License 2.0 with his permission,
https://github.com/PhilippeCavenel/SharpManager-Updated). `NOTICE` lists the origin and the changes. The PocketTools converters in `linux/PocketTools` are
unchanged third-party programs under the GNU Lesser General Public License (`linux/PocketTools/COPYING.LESSER`, `linux/PocketTools/NOTICE.txt`).
Programs of third parties and the manuals of Sharp are not part of this package. The Calc-U documentation of the CE-140F by Martin Erzberger ([github.com/tinue](https://github.com/tinue)) was used as a reference.

# SharpManager Reloaded for Linux

SharpManager Reloaded connects Sharp pocket computers to a Linux PC through an Arduino Pro Mini interface. It sends BASIC programs, `.tap` files and
machine code through the cassette interface (`CLOAD`, `CLOAD M`), receives what the pocket computer sends with `CSAVE`, shows printed output (`LPRINT`,
`LLIST`) on a printer strip and emulates the **CE-140F** floppy disk drive with a folder of the PC. The PC-E500 and PC-E220 are supported with their own cassette
format.

Installation: `../INSTALL.md` (packages, setup, serial port, flashing the firmware). This file describes the use of the program. Details for developers are in
`../docs/DEVELOPER-NOTES.md` and `../docs/PROTOCOL-FINDINGS.md`.

## Choosing the pocket computer

The window title is *SharpManager Reloaded* with the version number (for example *SharpManager Reloaded 27.0.0*). The **Pocket computer** list selects the Sharp model.
The choice is passed to the PocketTools (`bas2img`, `bin2wav`, `wav2bin`) as `--pc=...` for BASIC conversion and decoding, and appears in the dialogs. The default is PC-1403/H.

| Entry in the list | Cassette (CLOAD/CSAVE) | Printing (LLIST/LPRINT) |
|---|---|---|
| PC-1245/51 | works (tested on a PC-1251) | works (tested on a PC-1251) |
| PC-1260/61/62 | works (tested on a PC-1260 and a PC-1262) | works, the app converts the shifted printer codes |
| PC-1350 | works (tested) | works (tested) |
| PC-1360 | works (tested; needs the cycle counting decoder of the firmware, `TAPE_CYCLES`) | works (tested; needs `ANSWER_DEVICE_20`) |
| PC-1401/02 | works (tested on a PC-1401) | works |
| PC-1403/H | works (tested) | works (tested) |
| PC-1450 | works | works |
| PC-1460 | works (same as the PC-1403/H; own serial interface) | works |
| PC-E220, PC-E500 | works (other cassette format; BASIC, machine code, and text or data files on the PC-E500; needs the newer firmware) | works |

"Tested" means a test on a real pocket computer. Entries without it work by the same method as their neighbours but have not been tried.
The BASIC conversion uses the PocketTools model of the first computer of an entry (1251, 1260, 1401, 1403). Names from earlier versions in the
settings file (for example `PC-1403H` or `PC-1403/H/60`) are mapped to the new entries.

BASIC programs are converted **without a program name**, so a plain `CLOAD` loads them.

## Connection, buttons and log

The window has four parts: the connection row (serial port, ⟳ refresh, **Connect**, **Disconnect**, **Ping**, and the **Menu** on the right), the group **Pocket computer**
(the model and the cassette buttons), the group **Disk (CE-140F)** and below them the log and the printer strip. The status bar at the bottom shows
whether the Arduino is connected (green or red dot), the port, the pocket computer, the disk folder and whether a transfer is running (*Busy* or *Idle*).

**Connect** is green while connected and **Disconnect** is red without a connection. Send and Receive only work while connected and otherwise
show a short message. The cassette buttons have an arrow for the direction. Rest the mouse on a button for a hint with its full name:

| Button | Name in this documentation | Function |
|---|---|---|
| ↑ .tap | **Send .tap** | send a `.tap` cassette image (`CLOAD`); does not apply to the PC-E220 and PC-E500 (their cassette is another format), the button explains that |
| ↑ .bas | **Send .bas** | send a BASIC program written as text (`CLOAD`) |
| ↑ .bin… | **Send .bin…** | send machine code (`CLOAD M`) |
| ↑ text | **Send text** | send a text or data file (PC-E500 only), read on the pocket computer with `LOAD "CAS:NAME"` (BASIC as text, extension `.BAS`) or `OPEN "CAS:NAME.EXT" FOR INPUT` |
| ↓ CSAVE | **Receive CSAVE** | receive what the pocket computer sends with `CSAVE` |

*Send text* makes a file of the file control system (the same that `SAVE "CAS:NAME"` writes). Type the name as `NAME` or `NAME.EXT` (up to 8 + 3 characters). The PC-E500 looks for the
full name: a BASIC program as text with the extension `.BAS` is found by `LOAD "CAS:NAME"` (the extension is added by itself), every other file, data files
included, needs the full name with the extension, for example `LOAD "CAS:NOTES.TXT"` or `OPEN "CAS:DATA.DAT" FOR INPUT AS #1`. Confirmed on a PC-E500 (1 January 2027).

**Menu.** *Connect automatically* connects at start when the port used last time (kept in the settings file) is there.
*Reconnect automatically* tries again every three seconds after the connection was lost, until it works or you press
*Disconnect*; automatic attempts do not open error dialogs. Both options are on by default. *Debug log* is described below.
*Dark theme* switches between the dark theme (warm brown colours, the default) and the light theme at once; the choice is kept in the settings file
(`"theme": "dark"` or `"theme": "light"`). *About…* shows the version, the package state, the firmware of the connected Arduino, what the program is based on and the license texts.
*Quit* (Ctrl+Q) closes the program, like the close button of the window.

The window has two panes with a divider that you can drag: the log on the left and, on the right, a narrow **printer strip** like the paper of the
CE-126P (about 28 characters wide). Everything the pocket computer prints (`LPRINT`, `LLIST`) goes to the strip and not to the log. *Clear* empties the
log window, *Save…* writes it to a text file and *Copy* copies the selected text to the clipboard (the whole log if nothing is selected).
The strip has its own *Clear*, *Save…* (a text file, `sharpmanager-printout.txt` is proposed) and *Copy*. The right mouse button opens a
menu with *Copy* and *Select all* in both panes; Ctrl+C works as well. While the app
waits for CSAVE the *Cancel* button stops the wait; the dialog before it also has a Cancel button.

## Settings file

`~/.config/sharpmanager/settings.json` keeps these values (delete the file to start from scratch):

- `model`, `port`: the pocket computer and the serial port used last time.
- `auto_connect`, `auto_reconnect`: the two connection options of the menu.
- `theme`: `"dark"` (default) or `"light"`.
- `disk_directory`: the folder of the CE-140F emulation.
- `machine_code_load`: the load address last entered in the dialogs for machine code.
- `disk_loc_format`: 1 to 6; 1 is the 16 bit format and the default. It fixes the reply format of `LOC` and stops the trying.
- `disk_not_found_status`: a number from 1 to 255, default 16 (10 in hexadecimal): the status byte that the disk answers with when `LOAD` does not find a file.
  The pocket computer shows an ERROR number that depends on it (a status from 10 to FE gives ERROR 8, FF gives ERROR 1).
- `e_series_sync`: seconds of sync tone in front of each block sent to a PC-E500 or PC-E220 (0.5 to 20).


**Debug log.** The entry of the menu (off by default) writes raw printer bytes (`Print code: 0x..`),
device codes (`Device select: 0x..`) and the firmware's diagnostics (unanswered device
codes, failed device selects, failed printer handshakes) to the log. Use it to look into
printing problems of a model; the diagnostics need the current sketch in `firmware/SharpStreamSafe`.
The printer control codes 0x0F and 0x0E that the pocket computers send around printed
text are not shown on the printer strip, only in the debug log.

## Serial port

Click ⟳ (refresh) and choose the port, normally `/dev/ttyUSB0`. USB CDC devices such as `/dev/ttyACM0` also appear, FTDI devices first. The port field
is editable and accepts a stable `/dev/serial/by-id/...` path. If opening the port reports **Permission denied**, the message tells you the group and the command
that adds your user to it (`INSTALL.md`, step 4). The driver uses **115200 baud** and verifies protocol version **1.3**. The connection log identifies the firmware with
`continuous stream V5`.

## CE-140F disk emulation

The pocket computers that know the CE-140F floppy disk drive (PC-1403/H, PC-1360, PC-1460 and
others) can use a folder of this computer as their disk. Choose it with **Disk (CE-140F)
→ Choose…** (the **No disk** button switches the disk off). The app remembers the folder and the
selected pocket computer between runs (`~/.config/sharpmanager/settings.json`).

**File dialogs.** **Send .tap**, **Send .bas** and the dialog that saves a received program start in the disk folder, if one is set
(you can still change the folder in the dialog). The dialogs hide hidden files and folders; press **Ctrl+H** (or **Alt+H**, or tick
**Show hidden files and directories**) to show or hide them. The choice is kept until the app is closed.
The file type filters ignore the case of the extension: `.tap` lists `MCTEST.TAP` and `Mixed.Tap` too (same for `.bas`, `.bin`, `.txt`).

**Machine code.** `SAVE M"NAME.BIN",&F100,&F24F[,&F178]` and `LOAD M"NAME.BIN"[,address]` work through the disk folder without any extra step;
the drive stores the file byte for byte (confirmed with a real CE-140F, see `docs/FILE-FORMATS.md`). For a raw machine code file made on the computer
(for example by an assembler) the button **Binary file…** next to **No disk** adds the 16-byte header: pick the raw file, enter the load address in
hexadecimal (`&F100`, `F100` or `0xF100`) and optionally the start address, check the name on the disk (up to 8 characters and an extension of up to 3),
and the app writes the file into the disk folder. A file that already has a header is copied unchanged. Then enter `LOAD M"NAME.BIN"` on the pocket
computer; with a start address the program runs after loading. The logic is in `machinecode.py`.

`ce140f.py` is a port of the original SharpManager's `CE140F.cs`. These commands are implemented:
`FILES` (also `LFILES`), `LOAD`, `MERGE` and `CHAIN` (BASIC programs and text/binary files), `SAVE` (text and
binary, also with `,A`), `OPEN` / `INPUT #` / `PRINT #` / `CLOSE` for the file numbers #2 to #7 (#1 is not accepted by
the PC-1403), `KILL`, `DSKF`, `EOF`, `LOF`, `LOC`, `SET`, `NAME` and `COPY`. Each command shows up in the log
(`LOAD "TEST.BAS"`, `OPEN "A.TXT" FOR INPUT AS #2`, …), so you can follow what the pocket computer asks for. A command
that is not implemented is logged as `Unknown disk command XX` with its frame. `INIT` is answered with an error and a
log message, because a folder cannot be formatted.

`SET "X:FILE","P"` protects a file: it becomes read-only, so it can be loaded but neither saved over nor killed;
`SET "X:FILE",""` releases it. `NAME` renames and `COPY` copies a file; neither replaces an existing file (the frames are
`0B` or `0D`, `X:`, the first name, `X:`, the second name and a checksum).

Differences from the Windows version: file names are matched without regard to case and listed in
capital letters in the 8.3 form the pocket computers use (longer names are cut, so use 8.3 names), only
plain file names inside the disk folder are accepted, `SAVE` replaces an existing file completely,
`KILL` deletes the file, and a missing file is answered with an error reply instead of an exception. An error reply is
a single status byte, 10: the pocket computers read only that byte, and with the original's two bytes (`FF 00`) the Arduino waited
ten seconds for the second one. The status 10 gives **ERROR 8**, as a real CE-140F does for a missing file, a file number that is not open and so on
(measured on a PC-1403H, 20 December 2026); the original's `FF` would give ERROR 1. `PRINT #` writes exactly what it receives; the pocket computer sends one frame per item
and a CR LF frame at the end of the statement, so `PRINT #2,"RECORD ";I` makes one line. The original added a line
break after every item. `FILES <Next>` lines only appear in the debug log.
`DSKF` reports 65000 bytes free like the original.

Pocket computers that work with the CE-140F, according to the Sharp documentation: PC-1280, PC-1285, PC-1403/H,
PC-1425, PC-1460, PC-1470U, PC-1475, EL-5500III, PC-E500/E500S, PC-E550, PC-E650, PC-U6000, and the PC-1360/1360K
and PC-1365/1365K from 1986 on. Tested here: PC-1403H, PC-1460, PC-1360 and PC-E500 (`FILES`, `DSKF`, `LOAD`, `SAVE`, `KILL`; files of 4 and 8.5 KB in both directions on the PC-1403 and the PC-E500).
The PC-1450 and PC-E220 do not know the CE-140F.

`examples/FILETEST.BAS` is a small program for the file commands: it writes five records with `OPEN`, `PRINT #`
and `CLOSE`, reads them back with `OPEN`, `INPUT #` and `CLOSE` and prints them with `LPRINT`. Copy it into the
disk folder and start it with `LOAD "X:FILETEST.BAS"` and `RUN`. It uses file number #2, because the PC-1403 does not
accept #1. Text files may have CR LF or LF line endings.

`examples/FILEFUNC.BAS` reads `examples/FILETEST.DAT` (the file `FILETEST.BAS` writes, 98 bytes) and prints `EOF`, `LOC` and `LOF` before and after every `INPUT #` with `LPRINT`
(the lines show up on the printer strip). It gave the same lines with the Arduino and with a real CE-140F on a PC-1403H (20 December 2026); see `docs/measurements/ce140f-real/README.md`.

How the emulation works in detail: `../docs/DEVELOPER-NOTES.md`.

## First hardware test

- Start with [`BONJOUR.bas`](../examples/basic/BONJOUR.bas). Put the Sharp in
  **RUN** mode and enter `CLOAD`, then use **Send .bas** and confirm.
- Use **Send .tap** with the [64-byte and 65-byte test files](../examples/transfer-tests/)
  to check the transition between one and two serial blocks.
- **Send .bin…** sends a raw machine code file as a cassette (a file of the disk folder with its 16-byte header works too: the header
  is not sent and its load address is used unless you enter another). Enter the load address in hexadecimal, click **Send**, then enter
  `CLOAD M` on the pocket computer. The cassette has no program name and no start address (the dialog tells you the start address of a file
  with a header, for example `CALL &F178` after loading). This needs the firmware whose identification ends with
  `tape header 10/19`; the app refuses machine code with an older firmware and says so. **Send .tap** also sends a machine code TAP made
  elsewhere (type `0x76`, for example `PocketTools/bin2wav --type=bin --tap`).
- Use **Receive CSAVE**, confirm, then enter `CSAVE` (or `CSAVE M start,end` for machine code) on the pocket computer.
  Save the received TAP; the app also tries to decode it: a BASIC program becomes a `.bas`, machine code a `.bin` in the format of
  `SAVE M` (16-byte header with load address and length, then the data, so **Send .bin…** and `LOAD M` can use it again; the log shows
  the addresses, for example `Machine code (no name): 0xF200-0xF20F, 16 bytes`). It asks before replacing an existing file.
- Program names: send a BASIC program with **Send .bas** and the name `AB` in the confirmation, then `CLOAD "AB"` loads it and `CLOAD "XY"` does not. Receive `CSAVE "AB"`: the log shows `Program name: AB`.
  The same name field is in **Send .bin…** (`CLOAD M "AB"`). The save dialog of **Receive CSAVE** proposes the program name as file name (`AB.tap`; `PROGRAM.tap` for a program without a name).
- Check `LPRINT "HELLO"` on the Sharp while the app is connected and idle.
- Try a longer program after the short tests pass, checking that the
  tokenized program and its variables fit in the Sharp's memory.

Transfers use 64-byte blocks and wait up to 20 seconds per block ACK in
continuous mode. The app also waits for the final ETX before reporting that
the cassette signal has ended. That message does not establish that the
Sharp completed `CLOAD` successfully: check its display and program contents.

When you report a problem, please give the Linux version, the port and adapter, the firmware identification (from **Ping**), the example used, the result on the pocket computer and the log (turn on *Debug log* in the menu for printing or timing problems).

## Tests

```bash
.venv/bin/python -m unittest discover -s tests
```

The automatic tests need a display (or `xvfb-run`) and the compiled PocketTools, and take about three minutes. They do not use a real Arduino: the serial
driver is tested over a pseudo-terminal. They cannot check reset wiring, cassette timing on a pocket computer or USB driver behaviour; that is what the
hardware tests above are for. Tested on real hardware so far: PC-1251, PC-1260/62, PC-1350, PC-1360, PC-1401, PC-1403H, PC-1460 (disk), PC-E220 and PC-E500.

## Attribution and license

SharpManager Reloaded is licensed under the Apache License 2.0 (`../LICENSE`), Copyright 2026-2027 Christian Becker. It is based on
[SharpManager by Wayne Venables / Codaris](https://github.com/codaris/SharpManager) (Copyright 2024, Apache-2.0; the license text is in
[`LICENSE-SharpManager.txt`](LICENSE-SharpManager.txt)) and on [SharpManager-Updated by Philippe Cavenel](https://github.com/PhilippeCavenel/SharpManager-Updated)
(Copyright 2026; the macOS V5.2 application, the protocol code, the Linux port and the firmware changes are used under the Apache License 2.0 with his permission).
The source files name the copyright holders. See [`../NOTICE`](../NOTICE) for the origin and the changes.

The PocketTools in `PocketTools/` (bas2img, bin2wav, wav2bin, version 2.1.1 c1d2) are third-party programs under the GNU Lesser General Public License, included
unchanged with [`NOTICE.txt`](PocketTools/NOTICE.txt) and `COPYING.LESSER`. SharpManager Reloaded starts them as separate programs; they are not covered by the Apache License.

Programs of third parties and the manuals of Sharp are not part of this package. Pointers: the game Queen's Quest by Patrick Zumstein ([github.com/paz71](https://github.com/paz71)) and the Calc-U documentation of the CE-140F by Martin Erzberger ([github.com/tinue](https://github.com/tinue)), which this project used as a reference.

Technical references: [pySerial port discovery](https://pyserial.readthedocs.io/en/latest/tools.html) and [pySerial API](https://pyserial.readthedocs.io/en/latest/pyserial_api.html).

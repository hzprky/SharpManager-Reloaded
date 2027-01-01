# Installing SharpManager Reloaded

This guide takes you from the downloaded package to a first transfer. It covers **Linux** (Ubuntu, Linux Mint and similar). The last section says what is
missing for Windows and macOS.

What you need:

- a **Sharp pocket computer** and the **Arduino interface** (an Arduino Pro Mini, ATmega328P, 5 V / 16 MHz, with an FTDI cable to the PC; the wiring to the
  11-pin socket of the Sharp is in `docs/PROTOCOL-FINDINGS.md`),
- a PC with a graphical desktop and a USB port,
- the package (a release of SharpManager Reloaded as a ZIP file, or a checkout of the repository).

## 1. Unpack the package

```bash
unzip SharpManager-Reloaded-v27.0.0.zip        # the release file from the GitHub page
cd SharpManager-Reloaded-v27.0.0/linux
```

If you prefer git: `git clone https://github.com/hzprky/SharpManager-Reloaded.git`, then `cd SharpManager-Reloaded/linux`.
If the scripts are not executable after unpacking, run `chmod +x *.sh` in this folder (and `chmod +x ../firmware/*.sh` for the firmware scripts).

## 2. Install the system packages

```bash
sudo apt update
sudo apt install python3 python3-venv python3-tk gcc make avrdude
```

`python3-tk` provides Tkinter (the window), `gcc` and `make` build the three converters of the PocketTools, and `avrdude` flashes the firmware to the Arduino in step 5 (way A; you can leave it out if you use the Arduino IDE, and the flash script offers to install it when it is missing). Nothing else is installed system-wide.
Any current Python 3 should do (the tests ran with 3.12). If your system has several Pythons, `SHARP_PYTHON=/path/to/python3 ./setup-linux.sh` chooses one;
it must have Tkinter.

## 3. Set up the application

```bash
./setup-linux.sh
```

The script creates a private Python environment in `linux/.venv`, installs pySerial there and compiles `bas2img`, `bin2wav` and `wav2bin` in `linux/PocketTools`.
It needs an internet connection once, for pySerial. It does not change anything outside the folder.
While the converters are compiled, the compiler prints a few warnings about misleading indentation in the PocketTools sources; they are harmless. The script ends with `Setup complete.`

To check the result, start the program:

```bash
./run-linux.sh
```

The window title shows the version (`SharpManager Reloaded 27.0.0`). You can also run `.venv/bin/python app.py --version`.

## 4. Allow access to the serial port

Connect the FTDI cable. The port is usually `/dev/ttyUSB0`. Your user must be in the serial group (usually `dialout`), both for the app and for flashing the firmware in step 5. Some systems (Linux Mint, for example) set this up already; check with `groups`. If `dialout` is not in the list, or the app says **Permission denied**:

```bash
ls -l /dev/ttyUSB0          # the group is usually dialout
sudo usermod -aG dialout "$USER"
```

Log out of the desktop session and log in again, then start the app. Close the Arduino Serial Monitor and other programs that use the port.
The Arduino documentation describes the same fix: [Fix port access on Linux](https://support.arduino.cc/hc/en-us/articles/360016495679-Fix-port-access-on-Linux).

## 5. Flash the firmware

The Arduino needs the firmware from `firmware/`. You must do this once, and again after an update that says the firmware changed
(the cassette of the PC-E500 and PC-E220 needs the newer firmware, so flash it for these models; the log shows `tape E-series send/receive` when the firmware is new enough). It is the same firmware for all pocket computers.
Before you start, disconnect the Sharp from the Pro Mini and close SharpManager. Flashing needs the same serial port access as the app (step 4).
Choose one of the two ways.

### Way A: the ready-made `.hex` with avrdude (no Arduino IDE)

1. The small flashing tool `avrdude` must be installed (step 2; otherwise `flash-hex.sh` offers to install it).
2. Connect the FTDI cable (Pro Mini) or the USB cable (Nano) and run, in the folder `firmware` (from the `linux` folder: `cd ../firmware`):

```
./flash-hex.sh                       # /dev/ttyUSB0; tries the old bootloader (57600 baud), then the new one (115200 baud)
./flash-hex.sh /dev/ttyUSB1          # another port
./flash-hex.sh --old-bootloader      # only 57600 baud (Pro Mini, Nano clone with the old bootloader)
./flash-hex.sh --new-bootloader      # only 115200 baud (a Nano with the new bootloader)
```

`SharpStreamSafe.hex` is for the ATmega328P at 5 V and 16 MHz: the Arduino Pro Mini (5 V) and the Nano. The script runs
`avrdude -p atmega328p -c arduino -P PORT -b 57600 -D -U flash:w:SharpStreamSafe.hex:i` (and the same with `-b 115200`); you can also type this yourself.
The bootloader is the small program on the Arduino that receives the upload. The Pro Mini and many Nano clones have the **old** one (57600 baud; in the Arduino IDE the Nano needs
**Processor: ATmega328P (Old Bootloader)**); newer Nano boards have the **new** one (115200 baud). You do not have to know which you have: without an option the script tries both.
If both fail, avrdude usually says `not in sync` (`stk500_getsync()`). Then check the port, the cable, and the connection of the DTR line
(the FTDI cable must be wired to the reset pin of the Pro Mini).

**Tested so far:** the script and the 57600 baud upload (old bootloader) were tested on a Nano clone. The switch to 115200 baud (new bootloader) is **not tested on real hardware** yet,
because no such board was available. If you have a Nano with the new bootloader, run `./flash-hex.sh --new-bootloader` first. If the upload fails with both baud rates, use way B
with the Arduino IDE and please report which board you have and what avrdude printed, so that this guide can be completed. If you change the sketch, the `.hex` is out of date; rebuild it in the IDE or with `firmware/make-hex.sh`.

### Way B: the Arduino IDE

1. Install the **Arduino IDE** (from arduino.cc or your package manager).
2. Open `firmware/SharpStreamSafe/SharpStreamSafe.ino`. The IDE loads the other `.ino` files of the folder as well.
3. Choose the board **Arduino Pro or Pro Mini**, the processor **ATmega328P (5 V, 16 MHz)** and the port of the FTDI cable. For a Nano choose
   **Arduino Nano** and the processor **ATmega328P (Old Bootloader)** if the upload fails with the default (a wrong bootloader setting is the most common reason why an upload
   stops with `not in sync`; the IDE does not say more than that).
4. Click **Upload**. Reconnect the Sharp afterwards.

If the upload stops with `avrdude: ser_open(): can't open device ... Permission denied`, your user is not in the `dialout` group yet (step 4). The Arduino support page
[Fix port access on Linux](https://support.arduino.cc/hc/en-us/articles/360016495679-Fix-port-access-on-Linux) explains it, including other programs that block the port.

The leader tone (`LEADER_MS` at the top of `SharpStreamSafe.ino`, 2000 ms by default) can be changed
for pocket computers that need a longer one; this needs the Arduino IDE (Way B) or `make-hex.sh`. See `docs/DEVELOPER-NOTES.md`.

## 6. First start and check

1. Start `./run-linux.sh`, click ⟳ (refresh), choose the port and click **Connect** (the app can also connect by itself).
2. Click **Ping**. The log shows the identification of the firmware, which should look like
   `… leader 2s - continuous stream V5 - guard 64 - print raw - tape header 10/19 - tape E-series send/receive`.
   If `tape E-series send/receive` is missing, the Arduino has an older firmware; the app tells you when a function needs the newer one.
3. Choose your **Pocket computer** from the list next to the transfer buttons.
4. Try a transfer. For a BASIC program: **Send .bas**, choose a file, then enter `CLOAD` on the pocket computer and click OK. The examples in `examples/basic`
   are small programs. To receive a program: **Receive CSAVE**, then `CSAVE` on the pocket computer.

The PC-E500 and PC-E220 use another cassette format; for them the buttons **Send .bas**, **Send .bin…** and **Receive CSAVE** work as described in `linux/README.md`
(the PC-E500 also has **Send text**).

The settings (model, port, options) are kept in `~/.config/sharpmanager/settings.json`. To start from scratch, delete that file.

## 7. Problems

| What you see | What to do |
|---|---|
| Window does not open, `No module named tkinter` | `sudo apt install python3-tk`, then run `./setup-linux.sh` again |
| `Missing bas2img` (or `bin2wav`, `wav2bin`) | Run `./setup-linux.sh` again; check that `gcc` and `make` are installed |
| `error: 'bool' cannot be defined via 'typedef'` while building the PocketTools | Newer compilers (GCC 15, for example on Linux Mint 27) use the C23 standard by default. The makefile of this package already selects `-std=gnu11`, so this only happens with an old copy of the makefile from an earlier package: use the `linux/PocketTools/makefile` of the current package and run `./setup-linux.sh` again |
| `Permission denied` on the port, also when flashing the firmware | Step 4 |
| The port does not appear at all (Ubuntu-based systems) | A service for Braille displays (BRLTTY) can take over USB serial adapters; see the Arduino page [Resolve BRLTTY conflict on Linux](https://support.arduino.cc/hc/en-us/articles/29350073597468-Resolve-BRLTTY-conflict-on-Linux) |
| Connect fails or Ping times out | Check the port, close other programs using it, check that the firmware is flashed and the Pro Mini is powered |
| `needs the newer firmware` | Flash the sketch of this package (step 5) |
| The pocket computer does not take a program | Choose the right model; for some models raise the leader tone (`LEADER_MS`); for the PC-E500 and PC-E220 you can set `"e_series_sync"` (seconds, 0.5 to 20) in `settings.json` |

## 8. Tests (optional)

```bash
.venv/bin/python -m unittest discover -s tests
```

The tests need a display (or `xvfb-run`) and the compiled PocketTools. They take about three minutes. The firmware simulation tests also need `g++`.

## 9. Update and remove

The cleanest way to update is to unpack the new package into a new folder and repeat steps 3 to 5. The settings in `~/.config/sharpmanager` are reused.

Copying the files of a new release over the old folder works too, if you then run `./setup-linux.sh` again (it can be repeated; it renews the Python packages and compiles the PocketTools from scratch). Copying alone is not enough:
the converters come from C sources and must be compiled again, a changed `requirements.txt` needs the setup, and a new firmware must be flashed (the `CHANGELOG.md` says when). Files that a new release no longer contains stay in the folder; they do no harm.
To remove the program, delete its folder and, if you wish, `~/.config/sharpmanager`.

## Windows and macOS (not supported yet)

The program is written in Python with Tkinter, so it is portable in principle, but **only Linux is tested and supported**. A port needs these steps (none of them is done):

- **Setup scripts** for the platform instead of `setup-linux.sh` and `run-linux.sh` (virtual environment, pySerial, a start command).
- **The PocketTools** (`bas2img`, `bin2wav`, `wav2bin`) are plain C and compile with gcc or clang. On Windows the program must look for `.exe` files; today it looks for the Linux file names
  and its error message points to `setup-linux.sh`.
- **The list of serial ports** only shows Linux names (`/dev/ttyUSB…`, `/dev/ttyACM…`); on Windows (`COM3`) and macOS (`/dev/cu.usbserial…`) the list has to accept those. You can already type a port by hand.
- **The settings folder** is `~/.config/sharpmanager`; Windows and macOS have their own places for it.
- **Packaging** for each platform (an AppImage on Linux, for example, would need a different build) and a test on real hardware.

The original SharpManager 1.0.5 (Windows) and a macOS version exist upstream, see `NOTICE`; they do not have the functions added here, such as the PC-E500 and PC-E220 cassette.

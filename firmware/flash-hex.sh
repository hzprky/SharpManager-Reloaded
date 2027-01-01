#!/bin/bash
# Flashes SharpStreamSafe.hex to the Arduino with avrdude (no Arduino IDE needed).
# Usage:  ./flash-hex.sh [PORT] [--old-bootloader | --new-bootloader]
#   PORT              serial port, default /dev/ttyUSB0 (the FTDI cable or the USB port of the Nano)
#   --old-bootloader  57600 baud only: Arduino Pro Mini, or a Nano (clone) that needs "ATmega328P (Old Bootloader)" in the Arduino IDE
#   --new-bootloader  115200 baud only: a Nano with the new bootloader
#   Without either option the script tries 57600 baud first and, if the Arduino does not answer, 115200 baud.
# If avrdude is missing, the script offers to install it (Debian, Ubuntu, Linux Mint).
# Disconnect the Sharp and close SharpManager before you flash.
PORT=/dev/ttyUSB0
BAUDS="57600 115200"
for argument in "$@"; do
    case "$argument" in
        --old-bootloader) BAUDS="57600" ;;
        --new-bootloader) BAUDS="115200" ;;
        -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) PORT="$argument" ;;
    esac
done
HERE="$(cd "$(dirname "$0")" && pwd)"
HEX="$HERE/SharpStreamSafe.hex"
if [ ! -f "$HEX" ]; then
    echo "$HEX not found" >&2
    exit 1
fi
if ! command -v avrdude >/dev/null; then
    echo "avrdude is not installed."
    if command -v apt-get >/dev/null && [ -t 0 ]; then
        read -r -p "Install it now with 'sudo apt install avrdude'? [y/N] " answer
        case "$answer" in
            [yYjJ]*) sudo apt install -y avrdude || exit 1 ;;
            *) exit 1 ;;
        esac
    else
        echo "Install it first (Debian/Ubuntu/Mint: sudo apt install avrdude)." >&2
        exit 1
    fi
    command -v avrdude >/dev/null || exit 1
fi
for BAUD in $BAUDS; do
    echo "Flashing $HEX to $PORT at $BAUD baud ..."
    if avrdude -p atmega328p -c arduino -P "$PORT" -b "$BAUD" -D -U "flash:w:$HEX:i"; then
        exit 0
    fi
    echo "Flashing at $BAUD baud failed." >&2
done
echo "Flashing failed. Check the port, the cable (DTR/reset line) and that no other program uses the port; see INSTALL.md, step 5." >&2
exit 1

#!/bin/bash
# Builds SharpStreamSafe.hex from the sketch without the Arduino IDE (for the maintainer of the package).
# Needs avr-gcc, avr-g++ and avr-libc (Debian/Ubuntu/Mint: sudo apt install gcc-avr avr-libc) and the Arduino AVR core,
# for example the release 1.8.6 from https://github.com/arduino/ArduinoCore-avr (unpack it and give its folder).
# Target: Arduino Pro Mini / Nano, ATmega328P, 5 V, 16 MHz.   Usage: ./make-hex.sh /path/to/ArduinoCore-avr-1.8.6
set -e
CORE="${1:?Usage: $0 /path/to/ArduinoCore-avr-1.8.6}"
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/SharpStreamSafe"
WORK="$(mktemp -d)"
trap 'rm -r "$WORK"' EXIT
mkdir "$WORK/obj"
# the IDE joins the .ino files (main file first, the others in alphabetical order) and adds Arduino.h
{ echo '#include <Arduino.h>'; cat "$SRC/SharpStreamSafe.ino"; echo
  for f in $(ls "$SRC"/*.ino | grep -v '/SharpStreamSafe.ino$' | sort); do echo "#line 1 \"$f\""; cat "$f"; echo; done
} > "$WORK/sketch.cpp"
COMMON="-g -Os -w -ffunction-sections -fdata-sections -flto -mmcu=atmega328p -DF_CPU=16000000L -DARDUINO=10819 -DARDUINO_AVR_PRO -DARDUINO_ARCH_AVR -I$CORE/cores/arduino -I$CORE/variants/eightanaloginputs -I$SRC"
CXXFLAGS="-std=gnu++11 -fpermissive -fno-exceptions -fno-threadsafe-statics $COMMON"
avr-g++ -c $CXXFLAGS "$WORK/sketch.cpp" -o "$WORK/obj/sketch.o"
for f in "$CORE"/cores/arduino/*.cpp; do avr-g++ -c $CXXFLAGS "$f" -o "$WORK/obj/$(basename "$f").o"; done
for f in "$CORE"/cores/arduino/*.c; do avr-gcc -c -std=gnu11 $COMMON -fno-fat-lto-objects "$f" -o "$WORK/obj/$(basename "$f").o"; done
for f in "$CORE"/cores/arduino/*.S; do avr-gcc -c -x assembler-with-cpp -mmcu=atmega328p -DF_CPU=16000000L -I"$CORE/cores/arduino" "$f" -o "$WORK/obj/$(basename "$f").o"; done
avr-gcc -Os -flto -fuse-linker-plugin -Wl,--gc-sections -mmcu=atmega328p -o "$WORK/sketch.elf" "$WORK"/obj/*.o -lm
avr-objcopy -O ihex -R .eeprom "$WORK/sketch.elf" "$HERE/SharpStreamSafe.hex"
avr-size --mcu=atmega328p -C "$WORK/sketch.elf"
echo "Written: $HERE/SharpStreamSafe.hex"

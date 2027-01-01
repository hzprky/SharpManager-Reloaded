SharpStreamSafe - history of the firmware changes

The firmware is the Arduino sketch in SharpStreamSafe/ (ATmega328P, 5 V, 16 MHz; Arduino Pro Mini or Nano). How to flash it: INSTALL.md, step 5.
SharpStreamSafe.hex is the compiled sketch; SharpStreamSafe-arduino-ide.zip is the same sketch as a ZIP for the Arduino IDE;
firmware.diff lists the differences to the firmware of the fork SharpManager-Updated (Philippe Cavenel).
Before you flash, close SharpManager and disconnect the Sharp from the Arduino.

RING BUFFER FIX FOR THE PC-1403 (6 October 2026, from the delivery notes of the fork)
The fix solves a problem seen with a 5717-byte TAP of the game Queen's Quest: an error at block 5, bytes 257-320. In the previous firmware, an ACK could allow
the next block to be sent while the 256-byte ring buffer was nearly full. The USB serial interface delivers 64 bytes very quickly, and the hardware receive
buffer cannot wait while the Sharp consumes them at about 26 ms per byte.
Each block ACK, except for the final block, is now sent only when at least 64 free slots remain in the ring buffer. Timer1 keeps generating the cassette
signal while the firmware waits. The application waits up to 20 seconds for an ACK.
The identification string was French in the fork ("synchro 2s - flux continu V5 - garde 64"). Since 19 December 2026 it is English:
"leader 2s - continuous stream V5 - guard 64".
  leader 2s           the tone before the data lasts 2 seconds (LEADER_MS in SharpStreamSafe.ino)
  continuous stream   the cassette signal runs without gaps while the application delivers 64-byte blocks
  guard 64            a block is acknowledged only when 64 slots of the ring buffer are free
An application that looks for the French words (SharpManager macOS V5.2) may not recognize the continuous stream with the English text.
Size at that time: 8220 bytes of flash, 682 bytes of static RAM.

UPDATE - 8 October 2026
Philippe Cavenel reported successful use of his physical FTDI / Pro Mini / PC-1403 setup from macOS, Ubuntu and Windows. No new firmware was produced by this update.

TAPE HEADER 10/19 (December 2026)
BASIC programs use a 10-byte tape header, machine code (CLOAD M) a 19-byte one. The connection line ends with "tape header 10/19".

E-SERIES SEND (23 December 2026, confirmed on the PC-E500 and PC-E220)
Command 10 sends one block of the PC-E500/PC-E220 cassette format (every bit is one period: bit 0 336 us, bit 1 825 us); the connection line ends with
"tape E-series send". The protocol is in docs/E-SERIES-TAPE-FORMAT.md. The signal logic also runs on the PC in firmware/simulation/e_series_wave_test.cpp.

E-SERIES RECEIVE (23 December 2026, confirmed on the PC-E500 and PC-E220)
Command 11 receives one block (CSAVE) of the PC-E500/PC-E220; the connection line ends with "tape E-series send/receive".
Protocol in docs/E-SERIES-TAPE-FORMAT.md; test tool linux/receive_e_test.py; the decoder runs on the PC in firmware/simulation/e_series_decoder_test.cpp.

HEX FILE (31 December 2026)
SharpStreamSafe.hex is the compiled current sketch (9354 bytes of flash, 782 bytes of RAM). It was built with avr-gcc 7.3 on the Arduino AVR core 1.8.6 by
make-hex.sh, not with the Arduino IDE, and flashed with avrdude (flash-hex.sh). firmware.diff and SharpStreamSafe-arduino-ide.zip were renewed and contain the E-series changes.

COPYRIGHT HEADERS (1 January 2027)
All sketch files carry a copyright and license header (Apache License 2.0). Only comments changed; the .hex file is identical.

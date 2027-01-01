# INPUT #n,A(*) in the Calc-U emulator (protocol behaviour, 12 December 2026)

Source: the Calc-U emulator (https://github.com/tinue/Calc-U, directory `products/calc-u-1403/core/Ce140f`, files `Ce140fDrive.cpp` and
`tests/ce140f_frame_tests.cpp`). Calc-U runs the original PC-1403 ROM; `STUDCAL.BAS` runs there without errors.
Calc-U is under the GPLv3. **No code was taken from Calc-U**, only the observable protocol behaviour, which is written down here in our own words.

Sequence for INPUT #n,A(*) (command 20, numeric) and INPUT #n,A$(*) (command 1F, strings; same sequence; a frame test of Calc-U with the
elements `A,B` (in quotation marks), `C`, `D` is reproduced in `tests/test_linux.py`):

1. Command frame `20 nn`. The answer is the same as for INPUT #n: status 00, element, 00, sum (from the status on), status 00.
2. Then the Sharp sends **one** byte without a new select: `FF` = one more element, `00` = the array is full.
3. To `FF` the drive answers with **element, 00, sum, status 00 without a status byte in front**. The sum starts at 0 and runs over the
   element and 00 (the ROM resets its sum after `FF`). Then comes another byte `FF` or `00`.
4. To `00` there is no answer.
5. If there is no element left: for the first command status 1E (ERROR 8), after `FF` an empty element (`00`, sum `00`, status `00`).

This fits measurements 2 and 3 on the Arduino (`docs/measurements/`): a status byte in front of the element made the Sharp stop after one byte.
With this format `STUDCAL.BAS` ran twice without errors on the Arduino (`docs/measurements/STUDCAL-array-calcu-format-2026-12-12.log`).

Open difference: Calc-U splits elements differently from `ce140f.py` (leading spaces and LF are skipped, and for numbers a space also ends
the element; for the file format ` 0. CR LF` this gives, by my calculation, alternately `0.` and an empty element). Since `STUDCAL.BAS`
nevertheless delivered correct values there, the calculation is probably incomplete. `ce140f.py` keeps its own splitting (a line or a value up
to the comma), which the Sharp already assumes for INPUT #n,X.

# Handling Machine Language Programs on Sharp PC-1403 et al.

## SAVE M - Save a Machine Language Program on CE-140F Disk Drive

### Syntax

SAVE M"NAME.BIN",<START>,<END>[,<EXEC>.]

### Semantics

The above SAVE M command saves a memory block beginning at <START>, lasting to <END> onto the Disk drive. If you want the memory block to be executed when loaded via LOAD M, you also add the <EXEC> value, which is the memory address where the program execution starts. The execution address is optional. If you don't want the block to be autostarted when loaded from the disk drive, skip the least parameter.

## LOAD M - Load a Machine Language Program from CE-140F Disk Drive

### Syntax

LOAD M "NAME.BIN"[,<LOAD ADDRESS>]

### Semanctics

The above LOAD M command loads a memory block from the disk drive (CE-140F) into memory. The parameter <LOAD ADDRESS> is optional. If you let out the load address, the memory block (machine language program) will be loaded to the same address as is defined with the SAVE M command. If you use this parameter you can load a memory block to a different address - maybe for examination purposes.

## CSAVE M - Save a Machine Language Program on Tape

### Syntax

CSAVE M ["NAME.BIN";]<START>,<END>

### Semantics

The above CSAVE M command saves a memory block beginning at <START>, lasting to <END> onto the tape. Unlike the SAVE M command, there is no parameter to indicate the program execution address. However, the file name is optional.

## CLOAD M - Load a Machine Language Program from Tape

### Syntax

CLOAD M ["NAME.BIN"][,<LOAD ADDRESS>]

### Semantics

The above CLOAD M command loads a memory block from the tape drive into memory. The parameter <LOAD ADDRESS> is optional. If you let out the load address, the memory block (machine language program) will be loaded to the same address as is defined with the SAVE M command. If you use this parameter you can load a memory block to a different address - maybe for examination purposes.

---

## Correction added on 13 December 2026 (tested by the maintainer on a real PC-1403H)

The text above was provided unchanged. One detail of the `CLOAD M` syntax is not right as written: the comma is only needed when **both** the optional name and the
optional load address are given. If the name is omitted, no comma is needed; if the name is given without a load address, no comma is needed either.
The exact accepted spellings (for example with the load address alone) are still to be recorded with example lines from the hardware.


# Header PC-1403 for machine language programs

FF 20 00 00 10 50 01 00 00 F1 00 78 F1 00 00 0F

- No. - Content
- 00  - FF
- 01  - 20  (indicator for 1403 et al.)
- 02  - 00
- 03  - 00
- 04  - 10 - end of marker block
- 05  - low byte length
- 06  - high byte lenth
- 07  - bank of RAM for load address
- 08  - low byte load address
- 09  - high byte load address
- 0A  - bank of RAM for start address
- 0B  - low byte of start address
- 0C  - high byte with start address
- 0D  - 00
- 0E  - 00
- 0F  - 0F - end of header marker

# Header PC-1360

FF 30 00 00 10 4C 12 00 10 E5 00 00 00 00 00 0F

- No. - Content
- 00  - FF
- 01  - 30 (indicator for PC-1360)
- 02  - 00
- 03  - 00
- 04  - 10 - end of marker block
- 05  - low byte length
- 06  - high byte lenth
- 07  - bank of RAM for load address
- 08  - low byte load address
- 09  - high byte load address
- 0A  - bank of RAM for start address
- 0B  - low byte of start address
- 0C  - high byte with start address
- 0D  - 00
- 0E  - 00
- 0F  - 0F - end of header marker

# Header PC-E500

FF 00 06 01 10 23 22 00 22 11 00 66 55 00 00 0F

- No. - Content
- 00  - FF
- 01  - 00 (indicator for PC-E500)
- 02  - 06 meaning unknown
- 03  - 01 meaning unknown
- 04  - 10 - end of marker block
- 05  - low byte length
- 06  - high byte lenth
- 07  - bank of RAM for load address
- 08  - low byte load address
- 09  - high byte load address
- 0A  - bank of RAM for start address
- 0B  - low byte of start address
- 0C  - high byte with start address
- 0D  - 00
- 0E  - 00
- 0F  - 0F - end of header marker


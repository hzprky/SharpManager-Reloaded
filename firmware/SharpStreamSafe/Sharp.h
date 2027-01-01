// SharpManager Arduino firmware
// Copyright 2024 Wayne Venables / Codaris Computing (SharpManager)
// Copyright 2026 Philippe Cavenel (macOS V5.2 application, protocol code, Linux port, firmware changes)
// Copyright 2026-2027 Christian Becker (SharpManager Reloaded)
// Licensed under the Apache License, Version 2.0; see LICENSE and NOTICE in the top folder of the package.

#pragma once
#ifndef __SHARP_H__
#define __SHARP_H__

/** Sharp pins */
const int SHARP_BEEP = 10;  // Pin D10, Beep
const int SHARP_BUSY = 2;   // Pin D9, Busy   Sharp pin 4 
const int SHARP_DOUT = 3;   // Pin D8, Dout   Sharp pin 5 
const int SHARP_XIN = 4;    // Arduino D4 (PD4), Xin = Sharp pin 6
const int SHARP_XOUT = 5;   // Pin D6, Xout   Sharp pin 7 
const int SHARP_DIN = 6;    // Pin D5, Din    Sharp pin 8
const int SHARP_ACK = 7;    // Pin D4, ACK    Sharp pin 9 
const int SHARP_SEL2 = 8;   // Pin D3, SEL2   Sharp pin 10
const int SHARP_SEL1 = 9;   // Pin D2, SEL1   Sharp pin 11


namespace Sharp
{
    /// @brief Bit (0..7) at which the last ReadDeviceSelect() failed; for diagnostics
    extern int DeviceSelectFailBit;

    /// @brief Bit (0..7) and step (1 = waiting for BUSY high, 2 = waiting for BUSY low) at which
    /// the last ReadPrintByte() failed; for diagnostics
    extern int PrintFailBit;
    extern int PrintFailStep;

    /**
     * @brief Reads the device select 
     */
    Result ReadDeviceSelect();

    /**
     * @brief Reads a byte to be sent to printer from pocket computer 
     * @returns The byte read
     */
    Result ReadPrintByte();

    /**
     * @brief Read a disk command from the pocket computer and sends data frame directly to desktop
     */
    void ProcessDiskCommand();

    /**
     * @brief Sends a disk byte to the pocket computer
     * @param value         Byte to send
     * @return Result of sending the byte
     */
    ResultType SendDiskByte(byte value);
}

#endif

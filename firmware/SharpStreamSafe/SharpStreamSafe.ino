// SharpManager Arduino firmware
// Copyright 2024 Wayne Venables / Codaris Computing (SharpManager)
// Copyright 2026 Philippe Cavenel (macOS V5.2 application, protocol code, Linux port, firmware changes)
// Copyright 2026-2027 Christian Becker (SharpManager Reloaded)
// Licensed under the Apache License, Version 2.0; see LICENSE and NOTICE in the top folder of the package.

#include "Ascii.h"
#include "Manager.h"
#include "Sharp.h"
#include "Tape.h"

#ifndef SERIAL_RX_BUFFER_SIZE
#error "SERIAL_RX_BUFFER_SIZE is not defined."
#endif

#if SERIAL_RX_BUFFER_SIZE < 64
#error "Serial RX buffer is too small. Must be at least 64 bytes."
#endif

#ifndef SERIAL_TX_BUFFER_SIZE
#error "SERIAL_TX_BUFFER_SIZE is not defined."
#endif

#if SERIAL_TX_BUFFER_SIZE < 64
#error "Serial TX buffer is too small. Must be at least 64 bytes."
#endif

// ---- Settings (change them here, then compile and upload the sketch again) ----
// LEADER_MS: length of the leader tone (the "synchronization" tone) that comes before the data when the Arduino
// sends a program to the pocket computer (CLOAD). The pocket computers differ in how long a leader they need; if
// CLOAD fails with a synchronization error, try a longer one, and a shorter one if CLOAD hangs or takes too long.
// Original value of the first fork: about 500 ms. Default here: 2000 ms. Allowed: 100 to 60000 (in milliseconds).
// The connection line the Arduino reports on connect shows the value, for example "leader 2s" or "leader 3500ms".
#define LEADER_MS 2000
#if LEADER_MS < 100 || LEADER_MS > 60000
#error "LEADER_MS must be between 100 and 60000 (milliseconds)."
#endif
// One HIGH tape bit is eight cycles of 250 us, that is 2 ms, so the leader is made of this many HIGH bits
// (at most 30000, which fits the 16-bit counter of the leader).
#define LEADER_BITS (LEADER_MS / 2)

// ---- Switches ----
// ANSWER_DEVICE_20 is on after tests with a PC-1360 and PC-1403. PIN_TRACE is a diagnostic aid and off
// by default; the app needs "Debug log" switched on to show its reports.
#define ANSWER_DEVICE_20 1   // also answer device code 0x20 (needed by the PC-1360 for printing; the others do not mind)
#define ACK_TAPE_SELECT 1    // CSAVE: acknowledge the tape device select (0x10) also while the app is already waiting
#define TAPE_CYCLES 1        // CSAVE: count cycles instead of measuring 2 ms windows (needed by the PC-1360)
#define TAPE_DEBOUNCE_US 30  // CSAVE: ignore XOUT changes shorter than this many microseconds (0 = off)
#define TAPE_HISTOGRAM 0     // diagnostics: report how long the XOUT pulses of a CSAVE last (needs Debug log)
#define PIN_TRACE 0          // report every change of the Sharp lines (BUSY, DOUT, XOUT, DIN, SEL2, SEL1) and ACK

unsigned long lastSelectDebug = 0;  // limits the diagnostic messages for failed device selects
unsigned long lastPrintDebug = 0;   // limits the diagnostic messages for printer handshake failures
unsigned long ledMillis = 0;        // will store last time LED was updated
const long ledInterval = 1000;      // LED blink interval

/**
 * @brief Setup the Arduino for connection to Sharp Pocket Computer
 */
void setup() 
{
    Serial.begin(115200);
    pinMode(SHARP_ACK, OUTPUT);
    pinMode(SHARP_XOUT, INPUT);
    pinMode(SHARP_DOUT, INPUT);
    pinMode(SHARP_BUSY, INPUT);
    pinMode(SHARP_XIN, OUTPUT);
    pinMode(SHARP_DIN, INPUT);
    pinMode(SHARP_SEL2, INPUT);
    pinMode(SHARP_SEL1, INPUT);
    pinMode(LED_BUILTIN, OUTPUT);
}


/**
 * @brief The main loop
 */
void loop() 
{   
    // We are not inside a handshake here, so ACK must be low (a stuck ACK keeps the PC-12xx from printing)
    digitalWrite(SHARP_ACK, LOW);

    // Process manager operations
    Manager::Task();

#if PIN_TRACE
    // Report changes of the Sharp lines: bit 0 BUSY, 1 DOUT, 2 XOUT, 3 DIN, 4 SEL2, 5 SEL1, 6 ACK (our output)
    static byte lastPins = 0xFF;
    byte pins = digitalRead(SHARP_BUSY) | (digitalRead(SHARP_DOUT) << 1) | (digitalRead(SHARP_XOUT) << 2)
              | (digitalRead(SHARP_DIN) << 3) | (digitalRead(SHARP_SEL2) << 4) | (digitalRead(SHARP_SEL1) << 5)
              | (digitalRead(SHARP_ACK) << 6);
    if (pins != lastPins) {
        lastPins = pins;
        Manager::SendDebug(4, pins);
    }
#endif

    // Read the Xout PIN
    bool xout = digitalRead(SHARP_XOUT);
    
    // if Xout is high, read device select
    if (xout) {
        Result device = Sharp::ReadDeviceSelect();       
        if (device.HasValue()) {
            int deviceCode = device.Value();
            if (deviceCode == 0x0F || deviceCode == 0x10 || deviceCode == 0x45 || deviceCode == 0x41
                || (ANSWER_DEVICE_20 && deviceCode == 0x20)) {
                digitalWrite(SHARP_ACK, 1);
                delayMicroseconds(9000);
                digitalWrite(SHARP_ACK, 0);

                Manager::SendDeviceSelect(deviceCode);
                // if (device == 0x10) SendRawData();
                if (deviceCode == 0x41) Sharp::ProcessDiskCommand();
            } else {
                Manager::SendDebug(1, deviceCode);   // device code we do not answer
            }
        } else if (millis() - lastSelectDebug > 500) {
            // Xout was high but the device select could not be read: report the bit and error type
            lastSelectDebug = millis();
            Manager::SendDebug(3, (Sharp::DeviceSelectFailBit & 15) | ((int)device.Type() << 4));
        }
    }

    // If busy pin and not Xout, read and print printer byte
    if (digitalRead(SHARP_BUSY) && !xout) {
        Result printChar = Sharp::ReadPrintByte();
        if (printChar.HasValue()) Manager::SendPrintChar(printChar.Value());
        else if (millis() - lastPrintDebug > 500) {          // handshake with the printer port failed
            lastPrintDebug = millis();
            Manager::SendDebug(2, (Sharp::PrintFailStep << 4) | (Sharp::PrintFailBit & 15));
        }
    }

    // Blink the LED
    unsigned long currentMillis = millis();
    if (currentMillis - ledMillis >= ledInterval) {
        // save the last time you blinked the LED
        ledMillis = currentMillis;
        // Flip the LED
        digitalWrite(LED_BUILTIN, digitalRead(LED_BUILTIN) == LOW);
    }      
}

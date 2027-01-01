// SharpManager Arduino firmware
// Copyright 2024 Wayne Venables / Codaris Computing (SharpManager)
// Copyright 2026 Philippe Cavenel (macOS V5.2 application, protocol code, Linux port, firmware changes)
// Copyright 2026-2027 Christian Becker (SharpManager Reloaded)
// Licensed under the Apache License, Version 2.0; see LICENSE and NOTICE in the top folder of the package.

#include "Tape.h"
#include "Ascii.h"
#include "Manager.h"
#include "Sharp.h"
#include "Result.h"
#include <avr/interrupt.h>


namespace Tape
{
    // Producer: serial bytes from the Mac. Consumer: Timer1 interrupt that
    // generates the cassette waveform. 8-bit indexes are atomic on ATmega328P.
    // One slot is reserved to distinguish a full ring from an empty ring.
    byte tapeRing[256];
    volatile uint8_t ringHead = 0, ringTail = 0;
    volatile uint16_t emitted = 0;
    volatile uint16_t totalBytes = 0;
    volatile uint16_t leaderRemaining = 0;
    volatile uint8_t frameBit = 0, frameBits = 0, currentByte = 0;
    // Number of header bytes at the start of the tape data (framed with 5 stop bits).
    // 10 = BASIC program (type 0x70), 19 = machine code (type 0x76). Set by Load().
    volatile uint8_t headerBytes = 10;
    volatile uint8_t cyclesRemaining = 8, tailRemaining = 0;
    volatile uint16_t halfTicks = 250; // Timer1: 2 MHz, 125 us for a '1'.
    volatile bool waveformDone = false;
    enum WaveState { Leader, Frame, Idle, Tail, Finished };
    volatile WaveState waveState = Finished;

    // ---- E series (PC-E500, PC-E220): every tape bit is ONE period, short (bit 0) or long (bit 1) ----
    // The PC sends complete blocks (data and checksum bytes); the firmware makes the sync tone, the start
    // pattern, the byte framing (start bit 1 + 8 data bits, MSB first) and the final edge. The pauses between
    // blocks and the length of the sync tone are decided by the PC (see docs/E-SERIES-TAPE-FORMAT.md).
    const uint16_t E_SHORT_TICKS = 336;      // bit 0: period 336 us (half period in Timer1 ticks of 0.5 us: 336)
    const uint16_t E_LONG_TICKS = 825;       // bit 1: period 825 us
    enum EPhase : uint8_t { ESync, EPattern, EByte, ETail, EDone };
    volatile bool eMode = false;             // true while a block of the E series is sent
    volatile EPhase ePhase = EDone;
    volatile uint16_t eSyncLeft = 0;         // sync periods still to send after the current one
    volatile uint8_t ePatternBits = 20;      // 40 = header block, 20 = data block: that many 1 bits, then as many 0 bits
    volatile uint8_t ePos = 0;               // position inside the start pattern or inside the byte (0 = start bit)
    volatile bool eUnderrun = false;         // the ring ran empty in the middle of a block: the block is damaged

    // The FTDI can deliver a complete 64-byte packet much faster than XIN
    // consumes it. Never ACK a packet while fewer than 64 ring slots remain:
    // otherwise the next packet can overrun HardwareSerial's 64-byte RX ring.
    uint8_t FreeRingSlots()
    {
        return (uint8_t)(ringTail - ringHead - 1);
    }

    // This runs only inside the Timer1 interrupt. A byte starts with two
    // framed nibbles, exactly as SendTapeByte in the original firmware.
    bool FrameValue(uint8_t bit)
    {
        if (bit == 0 || bit == 6) return false;
        if (bit == 5 || bit >= 11) return true;
        // Original SendTapeByte sends bitRead(value, 4..7), then 0..3.
        if (bit < 5) return (currentByte >> (bit + 3)) & 1;
        return (currentByte >> (bit - 7)) & 1;
    }

    void SetBit(bool one)
    {
        halfTicks = one ? 250 : 500;
        cyclesRemaining = one ? 8 : 4;
    }

    // BEGIN E-SERIES WAVE
    // Next bit of the E series; called when the period of the previous bit is complete (ISR only).
    bool ENextBit()
    {
        if (ePhase == ESync) {
            if (eSyncLeft > 0) { --eSyncLeft; return false; }
            ePhase = EPattern;
            ePos = 1;
            return true;                                         // first bit of the start pattern
        }
        if (ePhase == EPattern) {
            // 0 .. n-1: 1 bits; n .. 2n-1: 0 bits; 2n: the separator, one 1 bit
            if (ePos <= 2 * ePatternBits) {
                uint8_t index = ePos++;
                return index < ePatternBits || index == 2 * ePatternBits;
            }
        } else if (ePhase == EByte) {
            if (ePos < 9) {
                uint8_t index = ePos++;
                return index == 0 || ((currentByte >> (8 - index)) & 1);
            }
            ++emitted;
        } else if (ePhase == ETail) {
            ePhase = EDone;
            return false;
        } else {
            return false;
        }
        // The pattern or a byte is complete: the next byte, or the final edge after the last byte
        if (emitted == totalBytes) {
            ePhase = ETail;
            return false;                                        // one extra short period: the final edge
        }
        if (ringTail == ringHead) {
            eUnderrun = true;                                    // the PC was too slow: end the block
            ePhase = ETail;
            return false;
        }
        currentByte = tapeRing[ringTail++];
        ePhase = EByte;
        ePos = 1;
        return true;                                             // start bit
    }

    void ESetBit(bool one)
    {
        halfTicks = one ? E_LONG_TICKS : E_SHORT_TICKS;
        cyclesRemaining = 1;
    }

    void ENextCycle()
    {
        bool one = ENextBit();
        if (ePhase == EDone) {
            TIMSK1 &= ~_BV(OCIE1A);
            PORTD &= ~_BV(PD4);
            waveState = Finished;
            waveformDone = true;
        } else {
            ESetBit(one);
        }
    }
    // END E-SERIES WAVE

    void NextByteOrIdle()
    {
        if (ringTail != ringHead) {
            currentByte = tapeRing[ringTail++];
            frameBit = 0;
            frameBits = emitted < headerBytes ? 16 : 13;
            waveState = Frame;
            SetBit(false); // first start bit
        } else {
            waveState = Idle;
            SetBit(true); // uninterrupted stop/idle tone during Mac refill
        }
    }

    void NextBit()
    {
        if (waveState == Leader) {
            if (--leaderRemaining == 0) NextByteOrIdle();
            else SetBit(true);
        } else if (waveState == Frame) {
            if (++frameBit < frameBits) SetBit(FrameValue(frameBit));
            else {
                ++emitted;
                if (emitted == totalBytes) {
                    waveState = Tail;
                    tailRemaining = 2; // original two extra stop bits
                    SetBit(true);
                } else NextByteOrIdle();
            }
        } else if (waveState == Idle) {
            NextByteOrIdle();
        } else if (waveState == Tail) {
            if (--tailRemaining == 0) {
                TIMSK1 &= ~_BV(OCIE1A);
                PORTD &= ~_BV(PD4);
                waveState = Finished;
                waveformDone = true;
            } else SetBit(true);
        }
    }

    void OnTimer()
    {
        // SHARP_XIN is Arduino pin 4, i.e. PD4 on the ATmega328P.
        // Direct port access keeps ISR latency
        // short while UART receive interrupts remain enabled.
        if (PORTD & _BV(PD4)) {
            PORTD &= ~_BV(PD4);
            OCR1A += halfTicks; // complete the LOW half of the current cycle
            if (--cyclesRemaining == 0) {
                if (eMode) ENextCycle();
                else NextBit();
            }
        } else {
            PORTD |= _BV(PD4);
            OCR1A += halfTicks;
        }
    }

    void StartWave(uint16_t count)
    {
        totalBytes = count;
        emitted = 0;
        leaderRemaining = LEADER_BITS;     // the leader tone, set by LEADER_MS in SharpStreamSafe.ino
        waveState = Leader;
        waveformDone = false;
        SetBit(true);
        TCCR1A = 0;
        TCCR1B = _BV(CS11); // Timer1 free-running at 2 MHz
        TIFR1 = _BV(OCF1A);
        OCR1A = TCNT1 + halfTicks;
        TIMSK1 |= _BV(OCIE1A);
    }

    /// @brief Starts the signal of one E series block: sync periods, start pattern, count bytes from the ring
    void StartWaveE(uint16_t count, uint16_t syncPeriods, uint8_t patternBits)
    {
        totalBytes = count;
        emitted = 0;
        eUnderrun = false;
        ePatternBits = patternBits;
        eSyncLeft = syncPeriods - 1;
        ePhase = ESync;
        ePos = 0;
        waveformDone = false;
        waveState = Leader;
        ESetBit(false);
        TCCR1A = 0;
        TCCR1B = _BV(CS11);
        TIFR1 = _BV(OCF1A);
        OCR1A = TCNT1 + halfTicks;
        TIMSK1 |= _BV(OCIE1A);
    }

    void StopWave()
    {
        uint8_t saved = SREG;
        cli();
        TIMSK1 &= ~_BV(OCIE1A);
        PORTD &= ~_BV(PD4);
        waveState = Finished;
        SREG = saved;
    }

    // The length of the leader tone is LEADER_BITS (SharpStreamSafe.ino sets it from LEADER_MS):
    // each HIGH tape bit contains eight 250-us cycles, nominally 2 ms. The longer leader (the first fork
    // had about 0.5 s) is a synchronization aid, not proof of the ERROR 8 cause.

    /** Default wait timeout */
    const int TIMEOUT = 1000;           // 1 second timeout


    /**
     * @brief Wait for the XOUT pin to go out high or cancel from manager
     * @returns True if Xout goes high; false if cancelled
    */
    bool WaitForXoutHighOrCancel()
    {
        while (!digitalRead(SHARP_XOUT)) {      
            if (Manager::ReadCancel()) return false;       
        }  
        return true;
    }


    /**
     * @brief Wait for the XOUT pin to go out high
     * @param timeout   The amount to timeout
     * @returns True if Xout goes high; false if timed out
    */
    bool WaitForXoutHigh(int timeout = TIMEOUT)
    {
        unsigned long startTimeout = millis();
        while (!digitalRead(SHARP_XOUT)) {      
            if ((millis() - startTimeout) > timeout) return false;       
        }  
        return true;
    }


    /**
     * @brief Wait for XOUT pin to go low
    */
    bool WaitForXoutLow(int timeout = TIMEOUT)
    {
        unsigned long startTimeout = millis();
        while (digitalRead(SHARP_XOUT)) {      
            if ((millis() - startTimeout) > timeout) return false;       
        }  
        return true;
    }


    /**
     * @brief Sends a square wave pulse to the pocket computer
     * @param duration Number of microseconds to be on and off
     */
    void TapePulseOut(int duration) 
    {
        digitalWrite(SHARP_XIN, HIGH);
        delayMicroseconds(duration);
        digitalWrite(SHARP_XIN, LOW);
        delayMicroseconds(duration);
    }


    /**
     * @brief Sends a single bit over the tap interface
     * @param bit   The bit to send
     */
    void SendTapeBit(bool bit)
    {
        const int pulse8 = 125;  // μs, short pulse CSAVE/CLOAD (8 x pulse8 = HIGH)
        const int pulse4 = 250;  // μs, long  pulse CSAVE/CLOAD (4 x pulse4 = LOW)

        // Pulse the bits
        if (bit) { // Bit = 1
            for (int z = 0; z < 8; z++) TapePulseOut(pulse8); // 8 short pulses = HIGH
        }
        if (!bit) { // Bit = 0
            for (int z = 0; z < 4; z++) TapePulseOut(pulse4); // 4 long pulses = LOW
        }    
    }


    /**
     * @brief Sends a single byte over the tape interface
     * @param value     Byte to send
     * @param header    True if header byte else data byte
     */
    void SendTapeByte(byte value, bool header)
    {
        SendTapeBit(0);
        for (int j = 4; j < 8; j++) SendTapeBit(bitRead(value, j));
        SendTapeBit(1);
        SendTapeBit(0);
        for (int j = 0; j < 4; j++) SendTapeBit(bitRead(value, j));
        // Send 5 or 2 stop bits
        for (int sb = 0; sb < (header ? 5 : 2); sb++) SendTapeBit(1);
    }


    /**
     * @brief Reads the synchronization 
     * @param startTime The start of the next bit
     * @returns True if successful; false if timed out
    */
    bool ReadSync(unsigned long &startTime)
    {
        int timeout = 10000;  // Initial timeout - 10 seconds
        while (true) {
            // Wait for HIGH of XOUT and return false if timed out
            if (!WaitForXoutHigh(timeout)) return false;
            // Potential start time of the data
            startTime = micros();
            // Wait for low transition
            if (!WaitForXoutLow()) return false;
            // Wait for HIGH of XOUT and return false if timed out
            if (!WaitForXoutHigh()) return false;
            // Calculate the duration of the pulse
            unsigned long duration = micros() - startTime;
            // If duration is greater than 270 then sync over and return start time
            if (duration >= 270) return true;
            // Otherwise continue sync loop
            // After initial loop reset timeout to 1 second
            timeout = 1000;
        }
    }


    /**
     * @brief Reads the synchronization 
     * @param startTime The start of the next bit
     * @param totalSync The amount of time the sync took
     * @returns True if successful; false if timed out
    */
    bool ReadSync(unsigned long &startTime, unsigned long &totalSync)
    {
        unsigned long syncStart = micros();
        bool result = ReadSync(startTime);
        totalSync = micros() - syncStart;
        return result;
    }


    /**
     * @brief Read a bit from the tape
     * @param startTime The time where this bit starts
     * @returns The bit value 
    */
#if TAPE_HISTOGRAM
    // Duration of the XOUT pulses in 16 us steps (bin 31 = 496 us and longer)
    const int HISTOGRAM_BINS = 32;
    unsigned int histogram[HISTOGRAM_BINS];
    unsigned long histogramLastEdge = 0;
    int histogramLastState = 0;

    void HistogramReset()
    {
        for (int i = 0; i < HISTOGRAM_BINS; i++) histogram[i] = 0;
        histogramLastEdge = 0;
    }

    void HistogramSend()
    {
        for (int i = 0; i < HISTOGRAM_BINS; i++) Manager::SendDebugWord(7, i, histogram[i]);
    }
#endif

    bool ReadBit(unsigned long startTime = micros())
    {
        const int samplePeriod = 2000;
        int previousState = 0;
        int pulseCount = 0;
#if TAPE_DEBOUNCE_US > 0
        int candidate = 0;                      // state that is waiting to prove stable
        unsigned long candidateSince = startTime;
#endif
        while (micros() - startTime < samplePeriod)
        {
            int currentState = digitalRead(SHARP_XOUT);
#if TAPE_HISTOGRAM
            if (currentState != histogramLastState) {
                unsigned long now = micros();
                if (histogramLastEdge != 0) {
                    unsigned long bin = (now - histogramLastEdge) >> 4;
                    if (bin >= HISTOGRAM_BINS) bin = HISTOGRAM_BINS - 1;
                    if (histogram[bin] < 65535) histogram[bin]++;
                }
                histogramLastEdge = now;
                histogramLastState = currentState;
            }
#endif
#if TAPE_DEBOUNCE_US > 0
            if (currentState != previousState) {
                if (currentState != candidate) {
                    candidate = currentState;
                    candidateSince = micros();
                } else if (micros() - candidateSince >= TAPE_DEBOUNCE_US) {
                    pulseCount++;
                    previousState = currentState;
                }
            } else {
                candidate = previousState;      // back to the stable state: it was a glitch
            }
#else
            if (previousState != currentState) {
                pulseCount++;
                previousState = currentState;
            }
#endif
        }

        pulseCount /= 2; // Divide by 2 to get the number of cycles (full square waves)
        return pulseCount >= 6 ? 1 : 0; // If 6 or more cycles are detected, it's a 1 bit, otherwise it's a 0 bit
    }
    bool ReadStartBit(unsigned long startTime = micros()) { return !ReadBit(startTime); }


    /**
     * @brief Reads the stop bit
     * @returns True if stop bit
    */
    bool ReadStopBit() { return ReadBit(); }

    /**
     * @brief Reads a byte from the tape after the start bit
     * @returns The byte or error code
    */
    Result ReadByte()
    {
        int result = 0;
        for (int i = 4; i < 8; i++) bitWrite(result, i, ReadBit());
        // One or more stop bits (PC-1245/1251 send four), then the start bit of the low nibble
        int stopBits = 0;
        while (ReadBit()) {
            if (++stopBits > 8) return ResultType::SyncError;
        }
        if (stopBits == 0) return ResultType::SyncError;
        for (int i = 0; i < 4; i++) bitWrite(result, i, ReadBit());
        if (!ReadStopBit()) return ResultType::SyncError;       // Stop bit      
        return result;  
    }

    /// @brief Takes length bytes from the serial port into the ring and lets Timer1 send them (both series)
    /// @param length       Number of bytes of the tape data
    /// @param syncPeriods  E series only: sync periods before the start pattern
    /// @param patternBits  E series only: 20 or 40
    void Stream(uint16_t length, uint16_t syncPeriods = 0, uint8_t patternBits = 0)
    {
        ringHead = ringTail = 0;
        Manager::SendSuccess(); // command accepted; Mac can send first block
        uint16_t accepted = 0;
        bool started = false;
        while (accepted < length) {
            uint8_t blockSize = min((uint16_t)64, (uint16_t)(length - accepted));
            uint8_t inBlock = 0;
            unsigned long lastInput = millis();
            while (inBlock < blockSize) {
                if ((uint8_t)(ringHead + 1) != ringTail && Serial.available()) {
                    tapeRing[ringHead++] = Serial.read();
                    ++inBlock;
                    ++accepted;
                    lastInput = millis();
                } else if (millis() - lastInput > 5000) {
                    if (started) StopWave();
                    eMode = false;
                    digitalWrite(LED_BUILTIN, LOW);
                    Manager::SendFailure(ResultType::Timeout);
                    return;
                }
            }
            if (!started) {
                digitalWrite(LED_BUILTIN, HIGH);
                if (eMode) StartWaveE(length, syncPeriods, patternBits);
                else StartWave(length);
                started = true;
            }
            if (accepted < length) {
                // ACK grants permission for the *next* 64-byte packet. Wait
                // for enough room before granting it, while Timer1 continues
                // to clock out the current cassette data independently.
                // E series: the sync tone has to pass before the first byte leaves the ring.
                unsigned long waitLimit = 10000UL + (eMode ? (unsigned long)syncPeriods * 336UL / 1000UL : 0UL);
                unsigned long waitStart = millis();
                while (FreeRingSlots() < 64) {
                    if (millis() - waitStart > waitLimit) {
                        StopWave();
                        eMode = false;
                        digitalWrite(LED_BUILTIN, LOW);
                        Manager::SendFailure(ResultType::Timeout);
                        return;
                    }
                }
            }
            Manager::SendSuccess(); // next packet now fits; waveform continues
        }

        // The final ACK means all bytes are buffered, not yet emitted.
        // ETX tells the new Mac app the last cassette stop bit is complete.
        while (!waveformDone) { }
        digitalWrite(LED_BUILTIN, LOW);
        bool damaged = eMode && eUnderrun;
        eMode = false;
        if (damaged) Manager::SendFailure(ResultType::Timeout);   // the ring ran empty: the block was cut short
        else Serial.write(Ascii::ETX);
    }

    /**
     * @brief Loads data from the serial port to the pocket computer
     */
    void Load()
    {
        Result length = Manager::WaitReadWord();
        if (Manager::Error(length)) return;
        Result header = Manager::WaitReadByte();
        if (Manager::Error(header)) return;
        // The app sends the header length: 10 for BASIC, 19 for machine code (CLOAD M).
        if (length.Value() <= 0 || (header.Value() != 10 && header.Value() != 19)) {
            Manager::SendFailure(ResultType::Unexpected);
            return;
        }
        headerBytes = (uint8_t)header.Value();
        eMode = false;
        Stream((uint16_t)length.Value());
    }

    /**
     * @brief Sends ONE block of the E series (PC-E500, PC-E220) to the pocket computer
     *
     * Command parameters: sync periods (16 bit), start pattern bits per half (20 or 40), number of bytes
     * (16 bit, data and the two checksum bytes). The bytes follow in packets of 64 like Load().
     */
    void LoadE()
    {
        Result syncPeriods = Manager::WaitReadWord();
        if (Manager::Error(syncPeriods)) return;
        Result pattern = Manager::WaitReadByte();
        if (Manager::Error(pattern)) return;
        Result length = Manager::WaitReadWord();
        if (Manager::Error(length)) return;
        if (syncPeriods.Value() <= 0 || length.Value() <= 0 || (pattern.Value() != 20 && pattern.Value() != 40)) {
            Manager::SendFailure(ResultType::Unexpected);
            return;
        }
        eMode = true;
        Stream((uint16_t)length.Value(), (uint16_t)syncPeriods.Value(), (uint8_t)pattern.Value());
    }

    /**
     * @brief Saves data from the pocket computer to the serial port
     */
// BEGIN CYCLE DECODER
#if TAPE_CYCLES
    // Reception by counting cycles instead of measuring time. A 1 bit is 8 cycles of the high tone
    // (about 4 kHz), a 0 bit is 4 cycles of the low tone (about 2 kHz). Counting cycles does not
    // depend on the exact bit duration of the pocket computer, which the fixed 2 ms windows did.
    const unsigned long CYCLE_SPLIT = 375;       // us: a shorter cycle is the high tone, a longer one the low tone
    const unsigned long CYCLE_SILENCE = 20000;   // us without a cycle: the signal has ended
    const unsigned long CYCLE_END = 1200;        // us: a longer cycle is not part of a bit
    unsigned long lastRise = 0;                  // time of the last rising edge
    bool haveRise = false;

    /// @brief Waits until XOUT has stayed at level for TAPE_DEBOUNCE_US; returns when it got there (0 = timeout)
    unsigned long WaitLevel(int level, unsigned long timeoutUs, unsigned long begin)
    {
        unsigned long since = 0;
        bool candidate = false;
        while (micros() - begin < timeoutUs) {
            if (digitalRead(SHARP_XOUT) == level) {
                if (!candidate) { candidate = true; since = micros(); }
                if (micros() - since >= TAPE_DEBOUNCE_US) return since ? since : 1;
            } else {
                candidate = false;
            }
        }
        return 0;
    }

    /// @brief Waits for the next full cycle (rising edge to rising edge); returns its duration in us, 0 on timeout
    unsigned long NextCycle(unsigned long timeoutUs)
    {
        unsigned long begin = micros();
        if (!WaitLevel(0, timeoutUs, begin)) return 0;
        unsigned long rise = WaitLevel(1, timeoutUs, begin);
        if (!rise) return 0;
        if (!haveRise) {                          // first edge only sets the reference
            haveRise = true;
            lastRise = rise;
            return 1;
        }
        unsigned long period = rise - lastRise;
        lastRise = rise;
#if TAPE_HISTOGRAM
        unsigned long bin = period >> 4;
        if (bin >= HISTOGRAM_BINS) bin = HISTOGRAM_BINS - 1;
        if (histogram[bin] < 65535) histogram[bin]++;
#endif
        return period;
    }

    /// @brief Reads the remaining cycles of a bit whose first cycle lasted firstPeriod; 1, 0 or -1 on timeout
    int FinishBit(unsigned long firstPeriod)
    {
        bool one = firstPeriod < CYCLE_SPLIT;
        int wrong = 0;
        for (int i = 1; i < (one ? 8 : 4); i++) {
            unsigned long period = NextCycle(CYCLE_SILENCE);
            if (!period) return -1;
            if ((period < CYCLE_SPLIT) != one) wrong++;
        }
        return wrong >= 2 ? -2 : (one ? 1 : 0);   // -2: the cycles do not look like one bit
    }

    /// @brief Reads one complete bit; 1, 0 or a negative value on error
    int ReadBitCycles()
    {
        unsigned long period = NextCycle(CYCLE_SILENCE);
        if (!period) return -1;
        return FinishBit(period);
    }

    /// @brief Reads a byte after the first cycle of its start bit; the byte or an error code
    Result ReadByteCycles(unsigned long startPeriod)
    {
        if (FinishBit(startPeriod) != 0) return ResultType::SyncError;       // start bit
        int result = 0;
        for (int i = 4; i < 8; i++) {
            int bit = ReadBitCycles();
            if (bit < 0) return ResultType::SyncError;
            bitWrite(result, i, bit);
        }
        int stopBits = 0;                                                    // 1 or more stop bits, then the next start bit
        int bit;
        while ((bit = ReadBitCycles()) == 1) {
            if (++stopBits > 8) return ResultType::SyncError;
        }
        if (bit < 0 || stopBits == 0) return ResultType::SyncError;
        for (int i = 0; i < 4; i++) {
            bit = ReadBitCycles();
            if (bit < 0) return ResultType::SyncError;
            bitWrite(result, i, bit);
        }
        if (ReadBitCycles() != 1) return ResultType::SyncError;              // stop bit
        return result;
    }

    /// @brief Receives the bytes of a cassette signal by counting cycles and relays them to the app
    void ReceiveCycles()
    {
        haveRise = false;
        unsigned long period = 0;
        bool started = false;
        int received = 0;
        unsigned long timeoutUs = 10000000UL;       // the leader tone is long: 10 s for the first signal
        while (true) {
            // Wait for the first long cycle: the start of the next byte. A cycle that lasts far longer than any
            // bit cycle, or a long cycle after more than 10 ms of sync tone, is the end of the cassette.
            int shortCycles = 0;
            bool end = false;
            while (true) {
                period = NextCycle(timeoutUs);
                if (!period) break;
                timeoutUs = CYCLE_SILENCE;
                if (period > CYCLE_END) {
                    if (started) { end = true; break; }
                    continue;                         // a stray transition before the data
                }
                if (period >= CYCLE_SPLIT) {
                    if (started && shortCycles >= 40) end = true;
                    break;
                }
                shortCycles++;
            }
            if (end) {
                Manager::EndFrame();
                return;
            }
            if (!period) {
                if (started) {
                    Manager::EndFrame();                 // the signal stopped after complete bytes
                } else {
                    Manager::SendFailure(ResultType::Timeout);
                }
                return;
            }
            timeoutUs = CYCLE_SILENCE;
            Result data = ReadByteCycles(period);
            if (data.IsError()) {
                Manager::Error(data);
                Manager::SendDebug(6, received & 255);
                return;
            }
            if (!started) {
                Manager::StartFrame();
                started = true;
            }
            Manager::SendFrameByte(data);
            received++;
        }
    }

    void SaveCyclesCore()
    {
        // Acknowledge the save packet
        Manager::SendSuccess();
#if TAPE_HISTOGRAM
        HistogramReset();
#endif
        // Wait for xout to go high
        if (!WaitForXoutHighOrCancel()) {
            Manager::SendFailure(ResultType::Cancelled);
            return;
        }

        // Read the device select
        Result device = Sharp::ReadDeviceSelect();
        if (device.HasValue() && device.Value() != 0x10) {
            Manager::SendFailure(ResultType::Unexpected);
            return;
        }
#if ACK_TAPE_SELECT
        if (device.HasValue()) {
            digitalWrite(SHARP_ACK, 1);
            delayMicroseconds(9000);
            digitalWrite(SHARP_ACK, 0);
        }
#endif
        Manager::SendDebug(5, device.HasValue() ? device.Value() : 0xFF);

        ReceiveCycles();
    }
#endif
// END CYCLE DECODER

// BEGIN E-SERIES DECODER
#if TAPE_CYCLES
    // Reception of one block of the E series (PC-E500, PC-E220): every bit is one period between two rising edges of XOUT,
    // short (about 336 us) for 0 and long (about 825 us) for 1. A block is sync periods (0), the start pattern (n periods 1, n periods 0,
    // n = 40 for the header block and 20 for data blocks), a separator (1), then bytes of 9 periods (start bit 1, 8 data bits, MSB first).
    // After the last byte the pocket computer sends one more short period; its edge ends the period of the last bit. The end of the block is a
    // pause: no edge for E_GAP. The bytes go to the app at once (first the pattern length 20 or 40), so no RAM is needed.
    const unsigned long E_SPLIT = 580;       // us: a shorter period is a 0 bit, a longer one a 1 bit (336 and 825 us nominal)
    const unsigned long E_GAP = 5000;        // us without a rising edge: the block is over (the longest period of a block is 825 us)
    const uint8_t E_SYNC_MIN = 100;          // short periods in a row before the start pattern counts as the start pattern
    enum EResult : uint8_t { E_OK, E_NO_SIGNAL, E_CANCELLED, E_PATTERN, E_FRAMING };

    /// @brief Receives one block and relays it to the app; waitMs is the time to wait for the sync tone
    EResult ReceiveE(unsigned long waitMs, uint8_t &detail)
    {
        haveRise = false;
        detail = 0;
        unsigned long begin = millis();
        unsigned long period;
        uint8_t shorts = 0;
        // 1. the sync tone: at least E_SYNC_MIN short periods, then the first long one starts the pattern
        while (true) {
            if (Manager::ReadCancel()) return E_CANCELLED;
            if (millis() - begin > waitMs) return E_NO_SIGNAL;
            period = NextCycle(100000);
            if (period == 0) { shorts = 0; continue; }
            if (period == 1) continue;                      // the first edge only sets the reference
            if (period < E_SPLIT) { if (shorts < 255) shorts++; continue; }
            if (shorts >= E_SYNC_MIN) break;
            shorts = 0;
        }
        // 2. the start pattern: n long periods (the first is counted already), n short periods, the separator
        uint8_t longs = 1, shortsAfter = 1;
        while ((period = NextCycle(E_GAP)) >= E_SPLIT) { if (longs < 255) longs++; }
        if (period == 0) { detail = longs; return E_PATTERN; }
        while ((period = NextCycle(E_GAP)) != 0 && period < E_SPLIT) { if (shortsAfter < 255) shortsAfter++; }
        detail = longs;
        if (period == 0 || longs < 15 || longs > 45 || (longs > shortsAfter ? longs - shortsAfter : shortsAfter - longs) > 2) return E_PATTERN;
        // 3. the bytes: the period after the separator is the start bit of the first byte
        Manager::StartFrame();
        Manager::SendFrameByte(longs > 30 ? 40 : 20);
        uint16_t count = 0;
        while (true) {
            int value = 0;
            for (uint8_t bit = 0; bit < 9; bit++) {
                period = NextCycle(E_GAP);
                if (period == 0) {
                    if (bit == 0 && count > 0) { Manager::EndFrame(); return E_OK; }
                    detail = count < 255 ? count : 255;
                    return E_FRAMING;                       // the signal stopped in the middle of a byte, or there was no byte
                }
                bool one = period >= E_SPLIT;
                if (bit == 0) {
                    if (!one) { detail = count < 255 ? count : 255; return E_FRAMING; }   // a start bit is always 1
                } else {
                    value = (value << 1) | (one ? 1 : 0);
                }
            }
            Manager::SendFrameByte(value);
            count++;
        }
    }
#endif
// END E-SERIES DECODER

    void SaveCore()
    {
        // Acknowledge the save packet
        Manager::SendSuccess();
#if TAPE_HISTOGRAM
        HistogramReset();
#endif

        // Wait for xout to go high
        if (!WaitForXoutHighOrCancel()) {
            Manager::SendFailure(ResultType::Cancelled);
            return;
        }

        // Read the device select
        Result device = Sharp::ReadDeviceSelect();    
        if (device.HasValue() && device.Value() != 0x10) {
            // Device is not tape
            Manager::SendFailure(ResultType::Unexpected);
            return;
        }
#if ACK_TAPE_SELECT
        if (device.HasValue()) {
            // Acknowledge the device select as the main loop does when the app is not waiting yet
            digitalWrite(SHARP_ACK, 1);
            delayMicroseconds(9000);
            digitalWrite(SHARP_ACK, 0);
        }
#endif
        Manager::SendDebug(5, device.HasValue() ? device.Value() : 0xFF);   // diagnostics: select code or 0xFF
    
        unsigned long startTime = 0;
        if (!ReadSync(startTime)) {
            Manager::SendFailure(ResultType::Timeout);
            return;
        }

        bool started = false;                           // Have we started the frame
        int received = 0;                               // Bytes received so far (diagnostics)

        while (true) {
            // Start bit
            if (ReadStartBit(startTime)) {
                Result data = ReadByte();
                if (data.IsError()) {
                    Manager::Error(data);
                    Manager::SendDebug(6, received & 255);   // after the NAK: the byte at which the sync error happened
                    return;
                }
                received++;
                if (!started) {
                    Manager::StartFrame();
                    started = true;
                }
                Manager::SendFrameByte(data);
            }

            // Resync
            unsigned long syncTotal = 0;
            if (!ReadSync(startTime, syncTotal)) {
                if (started) {
                    // The signal simply stopped after complete bytes: end of the cassette
                    Manager::EndFrame();
                    return;
                }
                Manager::SendFailure(ResultType::Timeout);
                return;
            }
            if (syncTotal > 10000) {
                Manager::EndFrame();
                return;
            }
        }
    }

    /**
     * @brief Receives ONE block of the E series (PC-E500, PC-E220) from the pocket computer
     *
     * Command parameter: the time in seconds to wait for the sync tone (1..255). Answer: ACK, then (after CSAVE on the pocket computer)
     * a frame STX, pattern length (20 or 40), the bytes of the block with their checksum, ETX; or NAK and an error code.
     */
    void SaveE()
    {
#if TAPE_CYCLES
        Result seconds = Manager::WaitReadByte();
        if (Manager::Error(seconds)) return;
        if (seconds.Value() <= 0) { Manager::SendFailure(ResultType::Unexpected); return; }
        Manager::SendSuccess();
        // The E series send no device select (measured on the PC-E500 and PC-E220): ReceiveE waits for the sync tone itself
        uint8_t detail = 0;
        digitalWrite(LED_BUILTIN, HIGH);
        EResult result = ReceiveE((unsigned long)seconds.Value() * 1000UL, detail);
        digitalWrite(LED_BUILTIN, LOW);
        if (result == E_OK) return;
        Manager::SendFailure(result == E_NO_SIGNAL ? ResultType::Timeout
                           : result == E_CANCELLED ? ResultType::Cancelled : ResultType::SyncError);
        if (result == E_PATTERN || result == E_FRAMING) Manager::SendDebug(6, detail);
#else
        Manager::SendFailure(ResultType::Unexpected);
#endif
    }

    /**
     * @brief Receives a program from the pocket computer (CSAVE) and reports the pulse histogram if enabled
     */
    void Save()
    {
#if TAPE_CYCLES
        SaveCyclesCore();
#else
        SaveCore();
#endif
#if TAPE_HISTOGRAM
        HistogramSend();
#endif
    }    
}

ISR(TIMER1_COMPA_vect)
{
    Tape::OnTimer();
}

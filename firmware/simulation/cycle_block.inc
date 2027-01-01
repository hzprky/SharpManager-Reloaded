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

#endif

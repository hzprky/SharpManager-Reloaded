#!/usr/bin/env python3
"""Decode the cassette signal of the Sharp PC-E500 / PC-E220 from a WAV file.

Usage:  python3 -I analyze_tape.py file.wav [more.wav ...]

Method (see docs/E-SERIES-TAPE-FORMAT.md): rising edges with hysteresis, the
period between two rising edges is one bit (short = 0, long = 1), blocks are
found by the pause, the data start after 40 (block 1) or 20 (block 2) long
periods followed by the same number of short ones and one more long period.
The last two bytes of a block are the number of set bits of all bytes before.
Reads 8 bit and 16 bit mono WAV files.
"""
import array, re, sys, wave
import statistics as st


def rising_edges(path, threshold=3000):
    w = wave.open(path)
    rate = w.getframerate()
    raw = w.readframes(w.getnframes())
    if w.getsampwidth() == 1:
        data = array.array("h", [(b - 128) * 256 for b in raw])
    else:
        data = array.array("h", raw)
    average, state, edges = 0.0, 0, []
    for i, x in enumerate(data):
        average += (x - average) * 0.001   # remove the DC offset
        v = x - average
        if state <= 0 and v > threshold:
            state = 1
            edges.append(i / rate)
        elif state >= 0 and v < -threshold:
            state = -1
    return rate, len(data) / rate, edges


def decode(path):
    rate, seconds, edges = rising_edges(path)
    periods = [(edges[i + 1] - edges[i]) * 1e6 for i in range(len(edges) - 1)]
    short = [p for p in periods if 280 <= p < 420]
    long_ = [p for p in periods if 700 <= p < 1000]
    print(f"== {path}: {rate} Hz, {seconds:.2f} s; short {st.mean(short):.1f} us "
          f"(n={len(short)}), long {st.mean(long_):.1f} us (n={len(long_)})")
    start, spans = 0, []
    for i, p in enumerate(periods):               # a pause longer than 50 ms ends a block
        if p > 50000:
            spans.append((start, i))
            start = i + 1
    spans.append((start, len(periods)))
    for a, b in spans:
        if b - a < 500:
            continue
        bits = "".join("1" if 500 <= p < 1500 else "0"
                       for p in periods[a:b + 1] if 200 < p < 5000)
        m = re.search(r"1{15,}0{15,}", bits)
        sync = m.start()
        ones = len(re.match(r"1+", bits[sync:]).group(0))
        zeros = len(re.match(r"0+", bits[sync + ones:]).group(0))
        rest = bits[m.end():]
        assert rest[0] == "1"                      # separator bit
        rest, data, i = rest[1:], [], 0
        while i + 9 <= len(rest) and rest[i] == "1":   # start bit + 8 data bits, MSB first
            data.append(int(rest[i + 1:i + 9], 2))
            i += 9
        counted = sum(bin(x).count("1") for x in data[:-2])
        stored = data[-2] << 8 | data[-1]
        print(f" block {edges[a]:.2f}-{edges[b]:.2f} s: sync {sync} cycles "
              f"({sync * 0.000336:.2f} s), then {ones} long + {zeros} short, "
              f"{len(data)} bytes, checksum {stored} counted {counted}: "
              f"{'OK' if stored == counted else 'DIFFERENT'}")
        print("  " + " ".join(f"{x:02x}" for x in data))


if __name__ == "__main__":
    for name in sys.argv[1:]:
        decode(name)

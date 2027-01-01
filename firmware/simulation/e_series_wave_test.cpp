// Simulation of the E series signal generator of firmware/SharpStreamSafe/Tape.ino on the PC.
//
// The code between "namespace Tape {" and the line "Default wait timeout" of Tape.ino (the Timer1 interrupt
// logic, the ring buffer and the E series state machine) is copied by linux/tests/test_etape.py into
// tape_engine.inc and compiled here with stubs for the ATmega registers. The program plays the interrupt
// service routine like the hardware would: every compare match toggles the XIN pin (PD4) and schedules the
// next one. It also acts as the PC: it fills the ring buffer in packets of 64 bytes, as Tape::Stream does.
//
//   e_series_wave_test <sync periods> <pattern bits> <hex file>   -> lines "<time in 0.5 us ticks> <level>" and "underrun"
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <vector>
#include <string>
typedef uint8_t byte;
#define _BV(bit) (1 << (bit))
#define LEADER_BITS 1000
static uint8_t PORTD = 0, TCCR1A = 0, TCCR1B = 0, TIFR1 = 0, TIMSK1 = 0, SREG = 0;
static uint16_t OCR1A = 0, TCNT1 = 0;
const int PD4 = 4, OCIE1A = 1, OCF1A = 1, CS11 = 1;
static void cli() {}
#include "tape_engine.inc"

int main(int argc, char** argv)
{
    if (argc != 4) return 2;
    unsigned sync = atoi(argv[1]), pattern = atoi(argv[2]);
    std::vector<uint8_t> data;
    FILE* f = fopen(argv[3], "r");
    unsigned v;
    while (fscanf(f, "%2x", &v) == 1) data.push_back((uint8_t)v);
    fclose(f);

    size_t fed = 0;
    auto feed = [&]() {                                  // the PC side: one packet of 64 when 64 slots are free
        while (fed < data.size() && Tape::FreeRingSlots() >= 64) {
            size_t n = std::min<size_t>(64, data.size() - fed);
            for (size_t i = 0; i < n; i++) Tape::tapeRing[Tape::ringHead++] = data[fed++];
        }
    };
    Tape::eMode = true;
    Tape::ringHead = Tape::ringTail = 0;
    feed();
    Tape::StartWaveE((uint16_t)data.size(), (uint16_t)sync, (uint8_t)pattern);
    uint64_t now = Tape::halfTicks;                      // first compare match
    int level = 0;
    while (TIMSK1 & _BV(OCIE1A)) {
        uint16_t before = OCR1A;
        Tape::OnTimer();
        int now_level = (PORTD & _BV(PD4)) ? 1 : 0;
        if (now_level != level) { printf("%llu %d\n", (unsigned long long)now, now_level); level = now_level; }
        now += (uint16_t)(OCR1A - before);
        feed();
    }
    if (Tape::eUnderrun) printf("underrun\n");
    printf("done %zu %u\n", fed, (unsigned)Tape::emitted);
    return 0;
}

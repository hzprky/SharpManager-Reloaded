// Simulation of the E series decoder (ReceiveE) of firmware/SharpStreamSafe/Tape.ino on the PC.
//
// linux/tests/test_etape.py copies the code from "BEGIN CYCLE DECODER" to "END E-SERIES DECODER" of Tape.ino into tape_decoder.inc and
// compiles this program with it. The program reads the edges of an XOUT signal (lines "<time in us> <level>", made from etape.signal()
// by the test, with jitter if wanted), plays them to the decoder like the pin would and prints what the firmware sends to the app:
//   frame <hex bytes of the frame, first byte = pattern length>     result <code> <detail>
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <vector>
#include <algorithm>
#include <string>
typedef uint8_t byte;
#define bitWrite(value, bit, bitvalue) ((bitvalue) ? ((value) |= (1UL << (bit))) : ((value) &= ~(1UL << (bit))))
#include "../SharpStreamSafe/Result.h"

static double simTime = 0;                       // microseconds
static std::vector<double> evTime; static std::vector<int> evLevel;
static int levelAt(double t){
    auto it = std::upper_bound(evTime.begin(), evTime.end(), t);
    if (it == evTime.begin()) return 0;
    return evLevel[(it - evTime.begin()) - 1];
}
const int SHARP_XOUT = 5, SHARP_ACK = 7;
unsigned long micros(){ simTime += 2.0; return (unsigned long)simTime; }
unsigned long millis(){ return (unsigned long)(simTime / 1000.0); }
int digitalRead(int){ simTime += 5.0; return levelAt(simTime); }
#define TAPE_CYCLES 1
#define TAPE_DEBOUNCE_US 30
#define TAPE_HISTOGRAM 0

namespace Manager {
    std::vector<int> frame; bool started = false, ended = false; int failure = 0;
    void StartFrame(){ started = true; }
    void SendFrameByte(int d){ frame.push_back(d); }
    void EndFrame(){ ended = true; }
    void SendFailure(ResultType t){ failure = (int)t; }
    bool Error(Result r){ if(!r.IsError()) return false; failure = (int)r.Type(); return true; }
    void SendDebug(int, int){}
    bool ReadCancel(){ return false; }
}
namespace Tape {
#include "tape_decoder.inc"
}

int main(int argc, char** argv)
{
    if (argc != 3) return 2;
    FILE* f = fopen(argv[1], "r");
    double t; int level;
    while (fscanf(f, "%lf %d", &t, &level) == 2) { evTime.push_back(t); evLevel.push_back(level); }
    fclose(f);
    double start = atof(argv[2]);                // the time at which the pocket computer's CSAVE is already running
    simTime = start;
    uint8_t detail = 0;
    Tape::EResult result = Tape::ReceiveE(60000, detail);
    printf("frame");
    for (int b : Manager::frame) printf(" %02x", b);
    printf("\nresult %d %d ended %d\n", (int)result, (int)detail, (int)Manager::ended);
    return 0;
}

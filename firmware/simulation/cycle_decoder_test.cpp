#include <cstdio>
#include <cstdlib>
#include <vector>
#include <algorithm>
#include <random>
#include <string>
typedef unsigned char byte;
#define bitWrite(value, bit, bitvalue) ((bitvalue) ? ((value) |= (1UL << (bit))) : ((value) &= ~(1UL << (bit))))
#include "/home/claude/fw/src_new/SharpStreamSafe/Result.h"

// ---------- simulated hardware ----------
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
void digitalWrite(int,int){}
void delayMicroseconds(unsigned long us){ simTime += us; }
#define TAPE_CYCLES 1
#ifndef TAPE_DEBOUNCE_US
#define TAPE_DEBOUNCE_US 30
#endif
#define TAPE_HISTOGRAM 0
#define ACK_TAPE_SELECT 0

namespace Manager {
    std::vector<int> frame; bool started=false, ended=false; int failure=0;
    void StartFrame(){ started=true; }
    void SendFrameByte(int d){ frame.push_back(d); }
    void EndFrame(){ ended=true; }
    void SendFailure(ResultType t){ failure=(int)t; }
    bool Error(Result r){ if(!r.IsError()) return false; failure=(int)r.Type(); return true; }
    void SendDebug(int,int){}
    void reset(){ frame.clear(); started=ended=false; failure=0; }
}
namespace Tape {
#include "cycle_block.inc"
}

// ---------- the original fixed-window decoder (as in the fork's firmware, with the end-of-signal patch) ----------
namespace Old {
    bool WaitForXoutHigh(unsigned long timeoutMs){ unsigned long s=millis(); while(!digitalRead(SHARP_XOUT)){ if(millis()-s>timeoutMs) return false; } return true; }
    bool WaitForXoutLow(unsigned long timeoutMs=10000){ unsigned long s=millis(); while(digitalRead(SHARP_XOUT)){ if(millis()-s>timeoutMs) return false; } return true; }
    bool ReadSync(unsigned long &startTime, unsigned long timeoutMs){
        while(true){
            if(!WaitForXoutHigh(timeoutMs)) return false;
            startTime = micros();
            if(!WaitForXoutLow()) return false;
            if(!WaitForXoutHigh(10000)) return false;
            if(micros()-startTime >= 270) return true;
            timeoutMs = 1000;
        }
    }
    bool ReadBit(unsigned long startTime){
        int prev=0, cnt=0;
        while (micros()-startTime < 2000){ int cur=digitalRead(SHARP_XOUT); if(prev!=cur){cnt++;prev=cur;} }
        cnt/=2; return cnt>=6;
    }
    bool ReadBitNow(){ return ReadBit(micros()); }
    Result ReadByte(){
        int result=0;
        for(int i=4;i<8;i++) bitWrite(result,i,ReadBitNow());
        if(!ReadBitNow()) return SyncError;
        if(ReadBitNow()) return SyncError;     // start bit must be 0
        for(int i=0;i<4;i++) bitWrite(result,i,ReadBitNow());
        if(!ReadBitNow()) return SyncError;
        return result;
    }
    void Receive(){
        unsigned long startTime=0;
        if(!ReadSync(startTime,10000)){ Manager::SendFailure(Timeout); return; }
        bool started=false;
        while(true){
            if(!ReadBit(startTime)){                 // start bit (inverted)
                Result d=ReadByte();
                if(d.IsError()){ Manager::Error(d); return; }
                if(!started){ Manager::StartFrame(); started=true; }
                Manager::SendFrameByte(d);
            }
            unsigned long total0=micros();
            if(!ReadSync(startTime,1000)){ if(started){ Manager::EndFrame(); } else Manager::SendFailure(Timeout); return; }
            if(micros()-total0 > 10000){ Manager::EndFrame(); return; }
        }
    }
}

// ---------- waveform generation ----------
struct Params { double scale=1.0, jitter=0.0, glitch=0.0; int dataStops=2; };
static std::mt19937 rng(1234);
static double uni(double a,double b){ return std::uniform_real_distribution<double>(a,b)(rng); }
static void addCycle(double &t, double period, const Params&p){
    double P = period*p.scale*(1.0+uni(-p.jitter,p.jitter));
    evTime.push_back(t); evLevel.push_back(1);
    if (p.glitch>0 && uni(0,1)<p.glitch){ double g=uni(5,25); evTime.push_back(t+uni(10,40)); evLevel.push_back(0); evTime.push_back(t+uni(10,40)+g); evLevel.push_back(1); }
    evTime.push_back(t+P/2); evLevel.push_back(0);
    if (p.glitch>0 && uni(0,1)<p.glitch){ double g=uni(5,25); evTime.push_back(t+P/2+uni(10,40)); evLevel.push_back(1); evTime.push_back(t+P/2+uni(10,40)+g); evLevel.push_back(0); }
    t += P;
}
static void addBit(double &t, int bit, const Params&p){ int n=bit?8:4; for(int i=0;i<n;i++) addCycle(t, bit?250.0:500.0, p); }
static void buildTape(const std::vector<int>& data, const Params&p){
    evTime.clear(); evLevel.clear(); evTime.push_back(0); evLevel.push_back(0);
    double t=1000;
    for(int i=0;i<250;i++) addBit(t,1,p);                     // leader
    for(size_t k=0;k<data.size();k++){
        int b=data[k]; bool header = k<10;
        addBit(t,0,p); for(int i=4;i<8;i++) addBit(t,(b>>i)&1,p);
        addBit(t,1,p);
        addBit(t,0,p); for(int i=0;i<4;i++) addBit(t,(b>>i)&1,p);
        int stops = header?5:p.dataStops; for(int i=0;i<stops;i++) addBit(t,1,p);
    }
    for(int i=0;i<10;i++) addBit(t,1,p);                      // trailer, then silence
    std::stable_sort(evTime.begin(), evTime.end());            // events are already ordered except glitches
}
static std::vector<int> readFile(const char* path){
    FILE*f=fopen(path,"rb"); std::vector<int> v; int c; while((c=fgetc(f))!=EOF) v.push_back(c); fclose(f); return v;
}
static const char* verdict(const std::vector<int>& got, const std::vector<int>& want, int failure, bool ended){
    static std::string s; if(got==want && ended) return "ok";
    int wrong=0; for(size_t i=0;i<std::min(got.size(),want.size());i++) if(got[i]!=want[i]) wrong++;
    char b[120]; snprintf(b,sizeof b,"FAIL (%zu/%zu bytes, %d wrong, error %d%s)",got.size(),want.size(),wrong,failure,ended?"":", no end");
    s=b; return s.c_str();
}
int main(int argc,char**argv){
    std::vector<int> data = readFile(argv[1]);
    struct Case{ const char* name; Params p; };
    std::vector<Case> cases;
    auto add=[&](const char*n,double sc,double j,double g,int ds=2){ Params p; p.scale=sc; p.jitter=j; p.glitch=g; p.dataStops=ds; cases.push_back({n,p}); };
    add("nominal timing",1.0,0,0);
    add("tones 2% fast",0.98,0,0);
    add("tones 3% fast",0.97,0,0);
    add("tones 4% fast",0.96,0,0);
    add("tones 2% slow",1.02,0,0);
    add("tones 3% slow",1.03,0,0);
    add("nominal, 3 data stop bits",1.0,0,0,3);
    add("tones 5% fast (bit 1.90 ms)",0.95,0,0);
    add("tones 10% fast (bit 1.80 ms)",0.90,0,0);
    add("tones 5% slow (bit 2.10 ms)",1.05,0,0);
    add("tones 10% slow (bit 2.20 ms)",1.10,0,0);
    add("jitter 3 % per cycle",1.0,0.03,0);
    add("5% fast + jitter 3 %",0.95,0.03,0);
    add("glitches 5 % of edges",1.0,0,0.05);
    add("10% fast + glitches 5 %",0.90,0,0.05);
    printf("%-34s | %-44s | %s\n","case","fixed 2 ms windows (old)","cycle counting (new)");
    for(auto&c:cases){
        buildTape(data,c.p);
        simTime=0; Manager::reset(); Old::Receive(); std::string o=verdict(Manager::frame,data,Manager::failure,Manager::ended);
        simTime=0; Manager::reset(); Tape::ReceiveCycles(); std::string n=verdict(Manager::frame,data,Manager::failure,Manager::ended);
        printf("%-34s | %-44s | %s\n",c.name,o.c_str(),n.c_str());
    }
}

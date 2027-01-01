import sys, wave, numpy as np
w=wave.open(sys.argv[1]); n=w.getnframes(); sr=w.getframerate(); sw=w.getsampwidth(); ch=w.getnchannels()
a=np.frombuffer(w.readframes(n),dtype=np.uint8 if sw==1 else np.int16).astype(float)
if ch>1: a=a[::ch]
a-=a.mean(); s=(a>=0).astype(int)
idx=np.where(np.diff(s)!=0)[0]+1
with open(sys.argv[2],'w') as f:
    f.write(f"0 {s[0]}\n")
    for i in idx: f.write(f"{i/sr*1e6:.1f} {s[i]}\n")
print(sys.argv[1], "sr",sr,"edges",len(idx))

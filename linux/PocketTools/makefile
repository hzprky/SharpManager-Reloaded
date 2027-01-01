CC ?= cc
# The sources define their own "bool" type. Since GCC 15 the default is C23, where "bool" is a keyword,
# so the C dialect is fixed to GNU C11 (works with old and new compilers).
CFLAGS_ALL = -std=gnu11 -Wall $(CFLAGS)
all: bas2img bin2wav wav2bin

bas2img: bas2img_611c1d2.c
	$(CC) $(CFLAGS_ALL) -o bas2img bas2img_611c1d2.c
bin2wav: bin2wav_211c1d2.c
	$(CC) $(CFLAGS_ALL) -o bin2wav bin2wav_211c1d2.c -lm
wav2bin: wav2bin_211c1d2.c
	$(CC) $(CFLAGS_ALL) -o wav2bin wav2bin_211c1d2.c -lm

clean:
	rm -f bas2img bin2wav wav2bin

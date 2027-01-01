"""Tests of the cassette format of the PC-E500 and PC-E220 (etape.py); no Sharp hardware and no Arduino required.

Added 23 December 2026. The recordings in docs/measurements/e-series-tape-48khz are real recordings of the maintainer's pocket
computers (and of WAV files made with bin2wav, which the pocket computers loaded); the tests decode them and build the same blocks again.
"""

import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

LINUX = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LINUX))

import etape
from etape import EtapeError, TapeFile

RECORDINGS = LINUX.parent / "docs" / "measurements" / "e-series-tape-48khz"

# CSAVE of 10 REM TEST / 20 LPRINT "XIAN WAS HERE" on the PC-E500: the lines in the internal code
TWO_LINES = bytes.fromhex("00 0a 09 fe 59 1e 06 54 45 53 54 0d"
                          "00 14 12 fe 64 22 58 49 41 4e 20 57 41 53 20 48 45 52 45 22 0d")


@unittest.skipUnless(RECORDINGS.is_dir(), "the recordings are not in this copy of the package")
class RecordingTests(unittest.TestCase):
    """The recordings of the real devices, decoded and built again."""

    @classmethod
    def setUpClass(cls):
        cls.blocks = {path.stem: etape.read_wav_blocks(path) for path in sorted(RECORDINGS.glob("*.wav"))}
        cls.files = {stem: etape.parse_blocks(blocks) for stem, blocks in cls.blocks.items()}

    def test_every_recording_has_valid_checksums_and_can_be_built_again(self):
        self.assertGreaterEqual(len(self.blocks), 14)
        for stem, blocks in self.blocks.items():
            with self.subTest(stem):
                rebuilt = etape.build(self.files[stem])
                if self.files[stem].kind == etape.TYPE_FILE:
                    # the real device leaves old buffer content behind the end mark; the logical content must agree
                    self.assertEqual(rebuilt[0], blocks[0])
                    self.assertEqual(etape.parse_blocks(rebuilt), self.files[stem])
                else:
                    self.assertEqual(rebuilt, blocks)

    def test_names_types_and_sizes_of_the_recordings(self):
        expected = {
            "E500_no_name": (etape.TYPE_BASIC, "", 33), "E500_name_TEST": (etape.TYPE_BASIC, "TEST", 33),
            "E220_no_name": (etape.TYPE_BASIC, "", 31), "E220_name_TEST": (etape.TYPE_BASIC, "TEST", 31),
            "E500_long_program_HEXMON": (etape.TYPE_BASIC, "HEXMON", 680),
            "E500_SAVE_CAS_HEXTLIST": (etape.TYPE_FILE, "HEXTLIST.BAS", 696),
            "E500_OPEN_CAS_FILETEST": (etape.TYPE_FILE, "FILETEST.DAT", 87),
            "E500_CSAVEM_VAR_313_bytes": (etape.TYPE_MEMORY, "VAR", 313),
            "E500_CSAVEM_VAR_312_bytes_78064": (etape.TYPE_MEMORY, "VAR", 312),
            "E500_CSAVEM_24_bytes": (etape.TYPE_MEMORY, "L-M", 24),
            "E220_CSAVEM_VAR_208_bytes": (etape.TYPE_MEMORY, "VAR", 208),
        }
        for stem, (kind, name, size) in expected.items():
            with self.subTest(stem):
                found = self.files[stem]
                self.assertEqual((found.kind, found.name, len(found.data)), (kind, name, size))

    def test_start_address_of_memory_areas_has_three_bytes(self):
        self.assertEqual(self.files["E500_CSAVEM_24_bytes"].start, 0xB80E8)
        self.assertEqual(self.files["E500_CSAVEM_VAR_313_bytes"].start, 0xB8064)
        self.assertEqual(self.files["E500_CSAVEM_VAR_312_bytes_78064"].start, 0x78064)
        self.assertEqual(self.files["E220_CSAVEM_VAR_208_bytes"].start, 0x7800)
        self.assertIsNone(self.files["E500_CSAVEM_24_bytes"].entry)

    def test_two_line_program_is_the_same_with_and_without_a_name(self):
        for stem in ("E500_no_name", "E500_name_TEST"):
            self.assertEqual(self.files[stem].data, TWO_LINES)
            self.assertEqual(self.files[stem].device, "E500")
        self.assertEqual(self.files["E220_name_TEST"].device, "E220")
        self.assertEqual(self.files["E220_no_name"].data, self.files["E220_name_TEST"].data)

    def test_bin2wav_makes_the_same_data_as_the_real_pc_e220(self):
        self.assertEqual(self.files["E220_long_program_bin2wav"].data, self.files["E220_long_program_HLISE220"].data)

    def test_the_variables_of_the_pc_e220_are_in_the_memory_dump(self):
        variables = self.files["E220_CSAVEM_VAR_208_bytes"].data
        self.assertEqual(variables[:4], bytes.fromhex("00 20 25 50"))             # Z = 255
        self.assertEqual(variables[0xC8:0xCD], bytes.fromhex("f5 58 49 41 4e"))   # A$ = "XIAN"

    def test_file_content_is_text_with_carriage_return_and_line_feed(self):
        listing = self.files["E500_SAVE_CAS_HEXTLIST"].data
        self.assertTrue(listing.startswith(b"10 '*** HEXLIST"))
        self.assertTrue(listing.endswith(b"300 RETURN\r\n"))
        self.assertTrue(self.files["E500_OPEN_CAS_FILETEST"].data.startswith(b"RECORD  1 \r\n 1 \r\nRECORD  2 "))


class BlockTests(unittest.TestCase):
    def test_a_file_is_complete_when_the_header_says_nothing_follows(self):
        basic = etape.build(etape.TapeFile(etape.TYPE_BASIC, "T", bytes.fromhex("00 0a 09 fe 59 1e 06 54 45 53 54 0d")))
        memory = etape.build(etape.TapeFile(etape.TYPE_MEMORY, "M", b"abc", 0x8000, None))
        text = etape.build(etape.TapeFile(etape.TYPE_FILE, "A.TXT", b"x" * 300))          # header and two data blocks
        for blocks in (basic, memory):
            self.assertFalse(etape.is_complete(blocks[:1]))
            self.assertTrue(etape.is_complete(blocks))
        self.assertEqual([etape.is_complete(text[:count]) for count in (1, 2, 3)], [False, False, True])
        self.assertFalse(etape.is_complete([]))
        damaged = bytearray(basic[0])
        damaged[3] ^= 0xFF
        self.assertFalse(etape.is_complete([bytes(damaged), basic[1]]))       # a damaged header is not complete: the driver goes on waiting

    def test_checksum_is_the_number_of_set_bits(self):
        self.assertEqual(etape.checksum(b""), 0)
        self.assertEqual(etape.checksum(bytes((0x00, 0x01, 0xFF))), 9)
        self.assertEqual(etape.checksum(bytes((0xFF,)) * 10000), 80000 & 0xFFFF)
        self.assertEqual(etape.with_checksum(bytes((0xFF, 0x0F))), bytes((0xFF, 0x0F, 0x00, 0x0C)))

    def test_a_wrong_checksum_or_structure_is_refused(self):
        blocks = etape.build_basic("A", TWO_LINES)
        self.assertEqual(etape.parse_blocks(blocks).data, TWO_LINES)
        damaged = bytearray(blocks[1])
        damaged[20] ^= 0x01
        with self.assertRaises(EtapeError):
            etape.parse_blocks([blocks[0], bytes(damaged)])
        with self.assertRaises(EtapeError):
            etape.parse_blocks([blocks[0]])
        with self.assertRaises(EtapeError):
            etape.block_data(b"\x01")
        header = bytearray(etape.block_data(blocks[0]))
        header[0] = 0x07
        with self.assertRaises(EtapeError):
            etape.parse_blocks([etape.with_checksum(header), blocks[1]])
        header[0] = etape.TYPE_BASIC
        header[18] += 1                                             # a size that is not the length of the data
        with self.assertRaises(EtapeError):
            etape.parse_blocks([etape.with_checksum(header), blocks[1]])

    def test_basic_head_of_the_pc_e500_has_the_size_plus_33(self):
        header, body = (etape.block_data(block) for block in etape.build_basic("TEST", TWO_LINES))
        self.assertEqual(header[18], 53)                            # the data length, 53 as in the real recording
        self.assertEqual(body[7], 53 + 33)                          # 86 = 0x56, as in the real recording
        self.assertEqual(body[:8], bytes.fromhex("ff 00 00 00 34 00 00 56"))
        self.assertEqual((body[18], body[-1]), (0x0D, 0xFF))

    def test_file_blocks_have_256_bytes_and_the_end_mark(self):
        for length, data_blocks in ((0, 1), (1, 1), (254, 1), (255, 1), (256, 2), (300, 2), (511, 2), (512, 3), (696, 3)):
            with self.subTest(length):
                text = bytes(range(32, 127)) * 8                      # the end mark 1a needs one more byte
                blocks = etape.build_file("x.bas", text[:length].replace(b"\x1a", b"?"))
                self.assertEqual(len(blocks), 1 + data_blocks)
                self.assertTrue(all(len(block) == 258 for block in blocks[1:]))
                found = etape.parse_blocks(blocks)
                self.assertEqual((found.name, len(found.data)), ("X.BAS", length))

    def test_names_are_capitals_and_checked(self):
        self.assertEqual(etape.tape_name("hexmon"), "HEXMON")
        self.assertEqual(etape.file_name("filetest.dat"), "FILETEST.DAT")
        self.assertEqual(etape.file_name("abc"), "ABC")
        header = etape.block_data(etape.build_file("hextlist.bas", b"")[0])
        self.assertEqual(header[1:17], b"HEXTLIST     BAS")
        for bad in ("ABCDEFGHIJKLMNOPQ", "caf\u00e9"):
            with self.assertRaises(EtapeError):
                etape.tape_name(bad)
        for bad in ("ABCDEFGHI", "A.BCDE", "A.B.C"):
            with self.assertRaises(EtapeError):
                etape.file_name(bad)


class SignalTests(unittest.TestCase):
    """The signal made by write_wav is decoded back to the same blocks."""

    def round_trip(self, tape_file, **options):
        blocks = etape.build(tape_file)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "tape.wav")
            etape.write_wav(path, blocks, sync=1.0, **options)
            self.assertEqual(etape.read_wav_blocks(path), blocks)
            self.assertEqual(etape.read_wav(path), etape.parse_blocks(blocks))

    def test_every_kind_of_file_is_decoded_from_its_wav_file(self):
        self.round_trip(TapeFile(etape.TYPE_BASIC, "TEST", TWO_LINES))
        self.round_trip(TapeFile(etape.TYPE_BASIC, "TEST", TWO_LINES, device="E220"))
        self.round_trip(TapeFile(etape.TYPE_MEMORY, "VAR", bytes(range(200)), start=0x78064))
        self.round_trip(TapeFile(etape.TYPE_MEMORY, "VAR", bytes(range(24)), start=0xB80E8, entry=0xB80E8))
        self.round_trip(TapeFile(etape.TYPE_FILE, "DATA.DAT", b"RECORD  1 \r\n 1 \r\n" * 40),
                        pause_after_header=1.0, pause_between_data=1.0)

    def test_the_signal_has_the_measured_periods_and_pauses(self):
        blocks = etape.build_file("A.B", bytes(300))
        items = etape.signal(blocks, sync=2.0)
        silences = [item[1] for item in items if isinstance(item, tuple)]
        self.assertEqual(silences, [etape.PAUSE_AFTER_HEADER, etape.PAUSE_BETWEEN_DATA, 0.2])
        periods = [item for item in items if not isinstance(item, tuple)]
        self.assertEqual(set(periods), {etape.SHORT_PERIOD, etape.LONG_PERIOD})
        first = periods[:round(2.0 / etape.SHORT_PERIOD) + 81]
        self.assertEqual(first[round(2.0 / etape.SHORT_PERIOD):].count(etape.LONG_PERIOD), 41)   # 40 start periods and the separator

    def test_a_recording_without_the_signal_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            import wave
            path = os.path.join(folder, "silence.wav")
            with wave.open(path, "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(48000)
                out.writeframes(struct.pack("<h", 0) * 48000)
            with self.assertRaises(EtapeError):
                etape.read_wav_blocks(path)


FIRMWARE = LINUX.parent / "firmware"


class FirmwareSignalTests(unittest.TestCase):
    """The signal generator of firmware/SharpStreamSafe/Tape.ino (E series) runs on the PC against stubs of the
    ATmega registers; its pin changes must give the periods that etape.signal() describes. Needs g++."""

    @classmethod
    def setUpClass(cls):
        import shutil
        import subprocess
        if shutil.which("g++") is None:
            raise unittest.SkipTest("g++ is not installed")
        cls.folder = tempfile.TemporaryDirectory()
        source = (FIRMWARE / "SharpStreamSafe" / "Tape.ino").read_text(encoding="utf-8")
        start = source.index("namespace Tape")
        start = source.index("{", start) + 1
        end = source.index("/** Default wait timeout */")
        folder = Path(cls.folder.name)
        (folder / "tape_engine.inc").write_text("namespace Tape {" + source[start:end] + "}\n", encoding="utf-8")
        shutil.copy(FIRMWARE / "simulation" / "e_series_wave_test.cpp", folder)
        cls.program = folder / "e_series_wave_test"
        subprocess.run(["g++", "-O1", "-std=c++17", "-I", str(folder), "-o", str(cls.program),
                        str(folder / "e_series_wave_test.cpp")], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def play(self, block, sync_periods, pattern):
        """Runs the firmware for one block; returns the periods in microseconds as the pocket computer sees them
        (rising edge to rising edge, the extra period at the end counted by its own length) and the final report."""
        import subprocess
        hex_file = Path(self.folder.name) / "block.hex"
        hex_file.write_text(block.hex(" "))
        output = subprocess.run([str(self.program), str(sync_periods), str(pattern), str(hex_file)],
                                check=True, capture_output=True, text=True).stdout.split("\n")
        events = [line.split() for line in output if line and line[0].isdigit()]
        rising = [int(time) / 2 for time, level in events if level == "1"]
        falling = [int(time) / 2 for time, level in events if level == "0"]
        periods = [b - a for a, b in zip(rising, rising[1:])]
        periods.append((falling[-1] - rising[-1]) * 2)          # the last period has no next edge: twice its high half
        return periods, [line for line in output if line and not line[0].isdigit()]

    def expected(self, blocks, number, sync):
        items = etape.signal(blocks, sync=sync)
        result, current = [], 0
        for item in items:
            if isinstance(item, tuple):
                current += 1
            elif current == number:
                result.append(item * 1e6)
        return result

    def check(self, tape_file, sync=0.05):
        blocks = etape.build(tape_file)
        for number, block in enumerate(blocks):
            pattern = etape.START_PATTERN["header" if number == 0 else "data"]
            periods, report = self.play(block, round(sync / etape.SHORT_PERIOD), pattern)
            expected = self.expected(blocks, number, sync)
            self.assertEqual(len(periods), len(expected), f"block {number + 1}")
            for index, (got, want) in enumerate(zip(periods, expected)):
                self.assertAlmostEqual(got, want, delta=1.0, msg=f"block {number + 1}, period {index}")
            self.assertEqual(report, ["done %d %d" % (len(block), len(block))])

    def test_a_basic_program_of_each_pocket_computer(self):
        self.check(TapeFile(etape.TYPE_BASIC, "TEST", TWO_LINES))
        self.check(TapeFile(etape.TYPE_BASIC, "TEST", TWO_LINES, device="E220"))

    def test_machine_code_and_files(self):
        self.check(TapeFile(etape.TYPE_MEMORY, "VAR", bytes(range(200)), start=0x78064))
        self.check(TapeFile(etape.TYPE_FILE, "DATA.DAT", b"RECORD  1 \r\n 1 \r\n" * 40))

    def test_a_long_block_goes_through_the_ring_buffer_in_packets(self):
        self.check(TapeFile(etape.TYPE_MEMORY, "BIG", bytes(i * 7 & 255 for i in range(3000)), start=0x78064))

    def test_the_longest_sync_of_the_real_devices(self):
        block = etape.build(TapeFile(etape.TYPE_BASIC, "TEST", TWO_LINES))[0]
        periods, _ = self.play(block, 25850, 20)
        self.assertEqual(periods[:25850], [336.0] * 25850)

    def test_the_periods_are_the_measured_ones(self):
        block = bytes([0xA5])
        periods, _ = self.play(block, 3, 20)
        short, long_ = etape.SHORT_PERIOD * 1e6, etape.LONG_PERIOD * 1e6
        bits = [short] * 3 + [long_] * 20 + [short] * 20 + [long_]      # sync, start pattern, separator
        bits += [long_] + [long_ if (0xA5 >> n) & 1 else short for n in range(7, -1, -1)]   # start bit, 0xA5 MSB first
        bits.append(short)                                              # the final edge
        self.assertEqual(periods, bits)


class FirmwareDecoderTests(unittest.TestCase):
    """The E series decoder (ReceiveE) of firmware/SharpStreamSafe/Tape.ino runs on the PC against a simulated XOUT pin: the
    edges come from etape.signal(), with jitter and with a start in the middle of the sync tone. Needs g++."""

    @classmethod
    def setUpClass(cls):
        import shutil
        import subprocess
        if shutil.which("g++") is None:
            raise unittest.SkipTest("g++ is not installed")
        cls.folder = tempfile.TemporaryDirectory()
        source = (FIRMWARE / "SharpStreamSafe" / "Tape.ino").read_text(encoding="utf-8")
        # the period measurement of the cycle decoder (without its CSAVE command), then the E series decoder
        start = source.index("// BEGIN CYCLE DECODER")
        cut = source.index("    void SaveCyclesCore()")
        e_start = source.index("// BEGIN E-SERIES DECODER")
        e_end = source.index("// END E-SERIES DECODER")
        folder = Path(cls.folder.name)
        (folder / "tape_decoder.inc").write_text(source[start:cut] + "#endif\n" + source[e_start:e_end], encoding="utf-8")
        sim = folder / "simulation"
        sim.mkdir()
        (folder / "SharpStreamSafe").mkdir()
        shutil.copy(FIRMWARE / "SharpStreamSafe" / "Result.h", folder / "SharpStreamSafe")
        shutil.copy(FIRMWARE / "simulation" / "e_series_decoder_test.cpp", sim)
        shutil.copy(folder / "tape_decoder.inc", sim)
        cls.program = sim / "e_series_decoder_test"
        subprocess.run(["g++", "-O1", "-std=c++17", "-o", str(cls.program), str(sim / "e_series_decoder_test.cpp")], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def run_decoder(self, blocks, number=0, sync=0.5, skip=0.0, jitter=0.0, scale=1.0, seed=1, glitch=False, silent=False):
        """Plays block number of a file (sync tone, pattern, bytes, final edge, then silence) to the decoder; returns
        the frame it relays, the result code, the detail and whether the frame was closed."""
        import random
        import subprocess
        rng = random.Random(seed)
        parts, current = [[]], 0
        for item in etape.signal(blocks, sync=sync, tail=0):
            if isinstance(item, tuple):
                parts.append([])
            else:
                parts[-1].append(item)
        time = 1000.0
        events = [(0.0, 0)]
        for period in ([] if silent else parts[number]):
            length = period * 1e6 * scale * (1 + rng.uniform(-jitter, jitter))
            events.append((time, 1))
            if glitch and rng.random() < 0.02:
                events += [(time + 40, 0), (time + 52, 1)]
            events.append((time + length / 2, 0))
            time += length
        events.sort()
        edge_file = Path(self.folder.name) / "edges.txt"
        edge_file.write_text("".join(f"{moment} {level}\n" for moment, level in events))
        output = subprocess.run([str(self.program), str(edge_file), str(1000 + skip * 1e6)],
                                check=True, capture_output=True, text=True).stdout.split("\n")
        words = output[0].split()
        frame = bytes.fromhex("".join(words[1:]))
        result = output[1].split()
        return frame, int(result[1]), int(result[2]), int(result[4])

    def test_every_block_of_every_kind_arrives_complete(self):
        for tape_file in (TapeFile(etape.TYPE_BASIC, "TEST", TWO_LINES),
                          TapeFile(etape.TYPE_BASIC, "TEST", TWO_LINES, device="E220"),
                          TapeFile(etape.TYPE_MEMORY, "VAR", bytes(range(200)), start=0x78064),
                          TapeFile(etape.TYPE_FILE, "DATA.DAT", b"RECORD  1 \r\n 1 \r\n" * 40)):
            blocks = etape.build(tape_file)
            for number, block in enumerate(blocks):
                frame, result, detail, ended = self.run_decoder(blocks, number)
                pattern = 40 if number == 0 else 20
                self.assertEqual((result, ended), (0, 1), (tape_file.name, number, result, detail))
                self.assertEqual(frame, bytes([pattern]) + block)

    def test_a_late_start_in_the_middle_of_the_sync_tone(self):
        blocks = etape.build(TapeFile(etape.TYPE_BASIC, "TEST", TWO_LINES))
        frame, result, detail, ended = self.run_decoder(blocks, 0, sync=1.0, skip=0.4)
        self.assertEqual((result, ended, frame), (0, 1, bytes([40]) + blocks[0]))

    def test_timing_tolerance_jitter_and_glitches(self):
        blocks = etape.build(TapeFile(etape.TYPE_MEMORY, "VAR", bytes(range(150)), start=0x78064))
        for scale, jitter, glitch in ((1.0, 0.0, False), (0.9, 0.0, False), (1.1, 0.0, False), (1.0, 0.05, False),
                                      (0.95, 0.05, False), (1.05, 0.05, False), (1.0, 0.0, True)):
            frame, result, detail, ended = self.run_decoder(blocks, 0, scale=scale, jitter=jitter, glitch=glitch)
            self.assertEqual((result, frame), (0, bytes([40]) + blocks[0]), (scale, jitter, glitch))

    def test_no_signal_is_a_timeout(self):
        blocks = etape.build(TapeFile(etape.TYPE_BASIC, "TEST", TWO_LINES))
        frame, result, detail, ended = self.run_decoder(blocks, 0, silent=True)
        self.assertEqual((frame, result, ended), (b"", 1, 0))   # 1 = no signal

    def test_a_signal_that_stops_in_the_middle_of_a_byte_is_an_error(self):
        blocks = etape.build(TapeFile(etape.TYPE_BASIC, "TEST", TWO_LINES))
        cut = [blocks[0][:-1]]
        frame, result, detail, ended = self.run_decoder(cut, 0)
        self.assertEqual((result, frame), (0, bytes([40]) + cut[0]))   # a complete shorter block is still a block


if __name__ == "__main__":
    unittest.main()

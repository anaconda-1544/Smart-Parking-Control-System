import io
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
import wave

from main import Guide, Inbox, TransmitterError, main, parse_guide, synthesize, transmit


def msg(**overrides):
    return json.dumps({"car_num": "12가3456", "slot_id": "A1", "guide_on": True} | overrides).encode()


def fixture_wav():
    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
        wav.writeframes(b"\x20\x00" * 2205)
    return stream.getvalue()


class Node5Tests(unittest.TestCase):
    def test_announcement_preserves_entire_plate_and_spells_digits(self):
        guide = parse_guide(msg())
        self.assertEqual(guide.line, "차량번호 12가3456, A1 주차면으로 이동하세요. A1 주차면입니다.")
        self.assertEqual(guide.tts_line, "차량번호 일 이 가 삼 사 오 육, 에이 일 주차면으로 이동하세요. 에이 일 주차면입니다.")
        self.assertIn("일 이 삼 나 공 공 일 이", parse_guide(msg(car_num="123나0012")).tts_line)
        self.assertIn("공 공 일 이", parse_guide(msg(car_num="0012", slot_id="C19")).tts_line)

    def test_reject_old_off_and_invalid(self):
        self.assertIsNone(parse_guide(msg(), retained=True))
        for raw in (b"null", b"[]", b"\xff", b"{" * 1025, msg(guide_on=1), msg(guide_on=False),
                    msg(car_num="12가345"), msg(car_num="12가34０6"),
                    msg(slot_id="A1;touch"), msg(slot_id=None)):
            with self.subTest(raw=raw[:30]):
                self.assertIsNone(parse_guide(raw))

    def test_deduplication_staleness_and_bounded_queue(self):
        t = [0]
        box = Inbox(clock=lambda: t[0])
        guide = parse_guide(msg())
        box.accept(guide)
        box.accept(guide)
        self.assertEqual(box.events.qsize(), 1)
        t[:] = [16]
        self.assertIsNone(box.next())
        box.accept(guide)
        self.assertTrue(box.events.empty())
        t[:] = [46]
        for n in range(5):
            box.accept(Guide(f"{n:04}", "A1"))
        self.assertEqual(box.events.qsize(), 4)
        self.assertEqual(box.next()[1].car, "0000")

    @patch("main.subprocess.run")
    def test_synthesis_uses_offline_utf8_stdin_and_pads_audio(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, fixture_wav(), b"")
        data = synthesize("에이 일", "espeak-ng")
        self.assertEqual(run.call_args.args[0][:3], ["espeak-ng", "-v", "ko"])
        self.assertEqual(run.call_args.kwargs["input"], "에이 일".encode())
        with wave.open(io.BytesIO(data), "rb") as wav:
            self.assertEqual(wav.getnframes(), 35280)
            self.assertEqual(wav.readframes(11025), bytes(22050))
            self.assertEqual(wav.readframes(1), b"\x20\x00")

    @patch("main.subprocess.Popen")
    def test_fm_uses_nonseekable_one_shot_input(self, start):
        child = start.return_value.__enter__.return_value
        child.returncode = 0
        child.communicate.return_value = (b"Starting to transmit", b"Could not rewind in audio file, terminating\n")
        transmit(b"wav", Path("/lab/pi_fm_rds"), 90.1)
        cmd = start.call_args.args[0]
        self.assertEqual(cmd, ["sudo", "-n", "--", str(Path("/lab/pi_fm_rds")), "-freq", "90.1", "-audio", "-",
                               "-ps", "PARKING", "-rt", "Parking guidance"])
        self.assertEqual(start.call_args.kwargs["stdin"], subprocess.PIPE)
        child.communicate.assert_called_once_with(b"wav", timeout=25)

    @patch("main.subprocess.Popen")
    def test_fm_rejects_false_success_and_terminates_on_timeout(self, start):
        child = start.return_value.__enter__.return_value
        child.returncode = 0
        child.communicate.return_value = (b"", b"Error: unable to initialize")
        with self.assertRaises(TransmitterError):
            transmit(b"wav", Path("/lab/pi_fm_rds"), 90.1)
        child.communicate.side_effect = [subprocess.TimeoutExpired("pifm", 25), (b"", b"")]
        with self.assertRaises(TransmitterError):
            transmit(b"wav", Path("/lab/pi_fm_rds"), 90.1)
        child.terminate.assert_called_once()

    @patch("main.transmit")
    @patch("builtins.print")
    def test_default_fixture_never_touches_rf(self, _print, fm):
        self.assertEqual(main(["--once", "12가3456", "A1"]), 0)
        fm.assert_not_called()

    @patch("main.synthesize", return_value=b"fake-wav")
    @patch("pathlib.Path.write_bytes")
    def test_fixture_wav_synthesizes_full_plate(self, write_bytes, tts):
        self.assertEqual(main(["--once", "12가3456", "A1", "--wav", "guide.wav"]), 0)
        tts.assert_called_once_with(
            "차량번호 일 이 가 삼 사 오 육, 에이 일 주차면으로 이동하세요. 에이 일 주차면입니다.",
            "espeak-ng",
        )
        write_bytes.assert_called_once_with(b"fake-wav")

    @patch("main.sys.platform", "linux")
    @patch("main.transmit")
    def test_fm_requires_explicit_config(self, fm):
        with self.assertRaises(SystemExit) as caught:
            main(["--once", "1234", "A1", "--fm"])
        self.assertEqual(caught.exception.code, 2)
        fm.assert_not_called()


if __name__ == "__main__":
    unittest.main()

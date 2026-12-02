"""Node 5: listen to parking guidance and make a short Korean announcement."""
import argparse
from dataclasses import dataclass
import io
import json
import logging
import math
from pathlib import Path
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import wave

TOPIC = "parking/slot/guide"
LOG = logging.getLogger("node5")
DIGITS = "공일이삼사오육칠팔구"
LETTERS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (
    "에이", "비", "씨", "디", "이", "에프", "지", "에이치", "아이",
    "제이", "케이", "엘", "엠", "엔", "오", "피", "큐", "알", "에스",
    "티", "유", "브이", "더블유", "엑스", "와이", "제트",
)))


@dataclass(frozen=True)
class Guide:
    car: str
    slot: str

    @property
    def line(self):
        return f"차량번호 {self.car[-4:]} 은 {self.slot} 주차면으로 이동하세요, {self.slot} 주차면 입니다"

    @property
    def tts_line(self):
        suffix = " ".join(DIGITS[int(n)] for n in self.car[-4:])
        bay = LETTERS[self.slot[0]] + " " + " ".join(DIGITS[int(n)] for n in self.slot[1:])
        return f"차량번호 {suffix} 은 {bay} 주차면으로 이동하세요. {bay} 주차면입니다."


def parse_guide(raw, retained=False):
    if retained or len(raw) > 1024:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or data.get("guide_on") is not True:
        return None
    car, slot = data.get("car_num"), data.get("slot_id")
    if not isinstance(car, str) or not isinstance(slot, str):
        return None
    if not re.fullmatch(r"[0-9가-힣]{0,8}[0-9]{4}", car):
        return None
    if not re.fullmatch(r"[A-Z][1-9][0-9]?", slot):
        return None
    return Guide(car, slot)


def synthesize(text, executable):
    result = subprocess.run(
        [executable, "-v", "ko", "-s", "145", "--stdin", "--stdout"],
        input=text.encode("utf-8"), capture_output=True, check=True, timeout=8,
    )
    # Add a little silence for receiver lock and the transmitter's final buffer.
    with wave.open(io.BytesIO(result.stdout), "rb") as audio:
        if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
            raise ValueError("Korean TTS must produce mono PCM16 audio")
        rate = audio.getframerate()
        frames = audio.readframes(audio.getnframes())
        if not 0 < len(frames) <= rate * 2 * 16 or not any(frames):
            raise ValueError("Korean TTS produced empty or unusually long audio")
    wav = io.BytesIO()
    with wave.open(wav, "wb") as output:
        output.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        output.writeframes(b"\0" * (rate * 2 // 2) + frames + b"\0" * (rate * 2))
    return wav.getvalue()


class TransmitterError(Exception):
    pass


def transmit(wav, binary, frequency):
    # A pipe is intentionally non-seekable: a named WAV loops in PiFmRds.
    # At EOF this upstream implementation cannot rewind stdin and cleans up.
    cmd = [
        "sudo", "-n", "--", str(binary), "-freq", str(frequency), "-audio", "-",
        "-ps", "PARKING", "-rt", "Parking guidance",
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as child:
        try:
            out, err = child.communicate(wav, timeout=25)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            child.terminate()  # sudo forwards SIGTERM; PiFmRds must release DMA.
            child.communicate()
            raise TransmitterError("송출 제한 시간 초과 또는 중단. 송출 모드를 종료합니다.")
    expected_eof = b"Could not rewind in audio file, terminating"
    unexpected = [line for line in err.splitlines() if line.strip() != expected_eof]
    if child.returncode != 0 or b"Starting to transmit" not in out or unexpected:
        raise TransmitterError("PiFmRds 실패. 실행 권한, Pi 호환성 및 송출 환경을 확인하세요.")


class Inbox:
    """Keep MQTT callbacks nonblocking; play only fresh, unique guides."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.events = queue.Queue(maxsize=4)
        self.seen = {}

    def accept(self, guide):
        now = self.clock()
        self.seen = {key: t for key, t in self.seen.items() if now - t < 45}
        if guide in self.seen:
            return
        try:
            self.events.put_nowait((now, guide))
        except queue.Full:
            LOG.warning("안내 대기열이 가득 차 새 안내를 건너뜁니다.")
            return
        if len(self.seen) >= 128:
            del self.seen[next(iter(self.seen))]
        self.seen[guide] = now

    def next(self):
        try:
            received, guide = self.events.get(timeout=0.25)
        except queue.Empty:
            return None
        return (received, guide) if self.clock() - received < 15 else None


def listen(args, handle):
    import paho.mqtt.client as mqtt

    box = Inbox()
    stopped = threading.Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=args.client_id)

    def on_connect(mqtt_client, userdata, flags, reason, properties):
        if reason.is_failure:
            LOG.error("MQTT 연결 거부: %s", reason)
            return
        mqtt_client.subscribe(TOPIC, qos=1)

    def on_subscribe(mqtt_client, userdata, mid, reasons, properties):
        if any(reason.is_failure for reason in reasons):
            LOG.error("안내 토픽 구독 거부.")
            stopped.set()
        else:
            LOG.info("MQTT 연결 및 안내 토픽 구독 완료: %s", TOPIC)

    def on_message(mqtt_client, userdata, msg):
        if msg.topic == TOPIC:
            guide = parse_guide(msg.payload, msg.retain)
            if guide:
                box.accept(guide)

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=10)
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    client.connect_async(args.broker, args.port, keepalive=20)
    client.loop_start()
    try:
        while not stopped.is_set():
            event = box.next()
            if event and not stopped.is_set():
                received, guide = event
                handle(guide, lambda: not stopped.is_set() and box.clock() - received < 15)
    except KeyboardInterrupt:
        pass
    finally:
        client.disconnect()
        client.loop_stop()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--broker", help="Node 1 MQTT broker host")
    source.add_argument("--once", nargs=2, metavar=("PLATE", "SLOT"), help="local fixture")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--client-id", default="node5-fm-guide")
    parser.add_argument("--tts-bin", default="espeak-ng")
    parser.add_argument("--wav", type=Path, help="save audio without RF (each guide replaces this file)")
    parser.add_argument("--fm", action="store_true", help="enable PiFmRds on an authorized RF bench only")
    parser.add_argument("--fm-bin", type=Path, help="absolute path to locally reviewed PiFmRds binary")
    parser.add_argument("--frequency", type=float, help="authorized FM carrier in MHz; no default")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be in 1..65535")
    if args.fm:
        if (sys.platform != "linux" or not args.fm_bin or not args.fm_bin.is_absolute()
                or not args.fm_bin.is_file() or args.frequency is None
                or not math.isfinite(args.frequency) or not 87.5 <= args.frequency <= 108):
            parser.error("--fm requires Linux, an absolute existing --fm-bin, and an explicit FM --frequency")
    elif args.frequency is not None or args.fm_bin is not None:
        parser.error("--frequency and --fm-bin require --fm")
    if not args.wav and not args.fm and not args.once:
        parser.error("listening requires --wav or explicitly enabled --fm")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    def handle(guide, fresh=lambda: True):
        if args.wav or args.fm:
            wav = synthesize(guide.tts_line, args.tts_bin)
            if not fresh():
                return
            if args.wav:
                args.wav.write_bytes(wav)
            if args.fm:
                transmit(wav, args.fm_bin, args.frequency)
        LOG.info("주차 안내 처리: %s", guide.slot)

    try:
        if args.once:
            guide = parse_guide(json.dumps(dict(zip(("car_num", "slot_id"), args.once)) |
                                           {"guide_on": True}).encode())
            if not guide:
                parser.error("invalid plate or parking bay")
            print(guide.line)
            handle(guide)
        else:
            listen(args, handle)
    except (OSError, ValueError, EOFError, wave.Error, subprocess.SubprocessError, TransmitterError) as exc:
        LOG.error("Node5 종료: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

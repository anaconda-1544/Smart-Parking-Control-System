"""Loopback broker, real Node 1, and Korean TTS. No GPIO or FM transmission."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from urllib.request import urlopen
import wave

from amqtt.broker import Broker
import paho.mqtt.client as mqtt

from test_integration import ROOT, port, stop_server, wait


def exercise(mqtt_port, tts_bin, temp):
    temp = Path(temp)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PARKING_DISABLE_GPIO="1",
               PARKING_DB_PATH=str(temp / "node1.json"), MQTT_HOST="127.0.0.1",
               MQTT_PORT=str(mqtt_port), WEB_HOST="127.0.0.1", WEB_PORT=str(port()),
               PARKING_SLOT_IDS="A1")
    node1 = node5 = publisher = None
    node1_log, node5_log = temp / "node1.log", temp / "node5.log"
    wav = temp / "guide.wav"
    try:
        with node1_log.open("w", encoding="utf-8") as log:
            node1 = subprocess.Popen([sys.executable, str(ROOT / "node1/server.py")],
                                     env=env, cwd=temp, stdout=log, stderr=subprocess.STDOUT)
        with node5_log.open("w", encoding="utf-8") as log:
            node5 = subprocess.Popen([sys.executable, str(ROOT / "node5/main.py"),
                "--broker", "127.0.0.1", "--port", str(mqtt_port), "--wav", str(wav),
                "--tts-bin", tts_bin], env=env, cwd=temp, stdout=log, stderr=subprocess.STDOUT)

        ready = threading.Event()
        seen = []
        publisher = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="node5-test-fixture")
        publisher.on_connect = lambda c, *_: c.subscribe("parking/#", qos=1)
        publisher.on_subscribe = lambda *_: ready.set()
        publisher.on_message = lambda c, u, m: seen.append((m.topic, json.loads(m.payload)))
        publisher.connect("127.0.0.1", mqtt_port)
        publisher.loop_start()
        assert ready.wait(5), "test fixture could not subscribe"
        wait(lambda: "MQTT 연결 및 안내 토픽 구독 완료" in node5_log.read_text(encoding="utf-8"))

        def send(topic, value):
            result = publisher.publish(topic, json.dumps(value, ensure_ascii=False), qos=1)
            result.wait_for_publish(timeout=3)
            assert result.is_published()

        # Retry the sensor report until the real Node 1 has subscribed.
        def slot_ready():
            send("parking/slot/status", {"slot_id": "A1", "status": "EMPTY", "distance_cm": 40})
            with urlopen(f"http://127.0.0.1:{env['WEB_PORT']}/api/status", timeout=1) as response:
                data = json.load(response)
            return data["capacity"]["entry_available"] == 1

        wait(slot_ready)
        car = "12가3456"
        send("parking/gate/entry", {"car_num": car})
        wait(lambda: ("parking/slot/guide", {"slot_id": "A1", "guide_on": True, "car_num": car}) in seen)
        wait(lambda: "주차 안내 처리: A1" in node5_log.read_text(encoding="utf-8"))
        with wave.open(str(wav), "rb") as speech:
            assert speech.getnchannels() == 1 and speech.getsampwidth() == 2
            frames = speech.getnframes()
            assert 2 < frames / speech.getframerate() < 17.5
            assert any(speech.readframes(frames))
            print(f"PASS: real Node 1 -> MQTT -> Node 5 -> Korean PCM WAV ({frames / speech.getframerate():.2f}s)")

        before = wav.stat().st_mtime_ns
        send("parking/slot/guide", {"slot_id": "A2", "guide_on": False, "car_num": car})
        send("parking/slot/guide", {"slot_id": "A1", "guide_on": True, "car_num": car})
        time.sleep(1)
        assert before == wav.stat().st_mtime_ns
        assert car not in node5_log.read_text(encoding="utf-8")
        print("PASS: duplicate and guide-off did not replay; full plate absent from Node 5 log")
    except Exception:
        for path in (node1_log, node5_log):
            if path.exists():
                print(path.name, path.read_text(encoding="utf-8")[-2800:])
        raise
    finally:
        if publisher:
            publisher.disconnect()
            publisher.loop_stop()
        if node5:
            stop_server(node5)
        if node1:
            stop_server(node1)


async def run(tts_bin):
    mqtt_port = port()
    broker = Broker({"listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{mqtt_port}"}},
                     "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}}})
    await broker.start()
    try:
        with tempfile.TemporaryDirectory(prefix="parking-node5-") as temp:
            await asyncio.to_thread(exercise, mqtt_port, tts_bin, temp)
    finally:
        await broker.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tts-bin", default="espeak-ng")
    asyncio.run(run(parser.parse_args().tts_bin))

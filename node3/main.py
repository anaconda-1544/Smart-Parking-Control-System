import argparse
import json
import random
import time
from pathlib import Path

def load_config():
    p = Path(__file__).with_name("config.json")
    return json.loads((p if p.exists() else Path(__file__).with_name("config.example.json")).read_text(encoding="utf-8"))

def classify(distance_cm, threshold):
    return distance_cm < threshold

def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    cfg = load_config()
    simulated = args.simulate or args.dry_run or cfg.get("simulate", False)
    state = {"fan_override": None}
    client = None
    if not args.dry_run:
        import paho.mqtt.client as mqtt
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="parking-node3")
        def on_connect(client, userdata, flags, reason_code, properties):
            if not reason_code.is_failure:
                client.subscribe("parking/node3/command")
        def on_message(client, userdata, msg):
            try:
                command = json.loads(msg.payload.decode())
                if command.get("fan") == "auto":
                    state["fan_override"] = None
                elif isinstance(command.get("fan"), bool):
                    state["fan_override"] = command["fan"]
            except (ValueError, UnicodeDecodeError):
                print("Invalid command ignored")
        client.on_connect = on_connect
        client.on_message = on_message
        client.connect(cfg["mqtt_host"], cfg["mqtt_port"], 60)
        client.loop_start()
    sensor = led = fan = None
    if not simulated:
        from gpiozero import DistanceSensor, LED, OutputDevice
        sensor = DistanceSensor(echo=24, trigger=23, max_distance=2)
        led = LED(17)
        fan = OutputDevice(27, active_high=True, initial_value=False)
    try:
        while True:
            distance = round(random.uniform(8, 40), 1) if simulated else round(sensor.distance * sensor.max_distance * 100, 1)
            temperature = round(random.uniform(23, 34), 1) if simulated else None
            humidity = round(random.uniform(40, 65), 1) if simulated else None
            occupied = classify(distance, cfg["occupied_distance_cm"])
            fan_on = state["fan_override"] if state["fan_override"] is not None else (temperature is not None and temperature >= cfg["temperature_fan_on_c"])
            if led: led.value = occupied
            if fan: fan.value = fan_on
            payload = {"node":"node3","timestamp":int(time.time()),"spots":{"A1":{"occupied":occupied,"distance_cm":distance}},"temperature_c":temperature,"humidity_percent":humidity,"fan_on":fan_on,"simulated":simulated}
            print(json.dumps(payload, ensure_ascii=False), flush=True)
            if client: client.publish("parking/node3/telemetry", json.dumps(payload), qos=1)
            if args.once: break
            time.sleep(cfg["publish_interval_seconds"])
    except KeyboardInterrupt:
        pass
    finally:
        if fan:
            fan.off()
            fan.close()
        if led: led.close()
        if sensor: sensor.close()
        if client:
            client.loop_stop()
            client.disconnect()

if __name__ == "__main__":
    run()

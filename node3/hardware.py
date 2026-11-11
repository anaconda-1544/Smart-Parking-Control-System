"""Hardware adapters. Raspberry Pi imports only occur in RealHardware."""
from __future__ import annotations


class SimulatedHardware:
    """Deterministic three-space timeline; suitable for repeatable demo videos."""
    DISTANCES = {
        "A1": (40, 12, 10, 10, 38, 40, 40, 40),
        "A2": (10, 10, 10, 39, 39, 39, 10, 10),
        "A3": (40, 40, 13, 13, 13, 40, 40, 40),
    }
    TEMPERATURES = (26, 29, 31, 32, 32, 27, 26, 25)

    def __init__(self, config: dict):
        self.config = config
        self.step = 0
        self.leds = {}
        self.fan_on = False

    def read_distance_cm(self, spot_id: str) -> float:
        seq = self.DISTANCES.get(spot_id, (40, 40, 12, 12, 40, 40, 40, 40))
        return float(seq[self.step % len(seq)])

    def read_environment(self) -> tuple[float, float]:
        return float(self.TEMPERATURES[self.step % len(self.TEMPERATURES)]), 55.0

    def set_spot_led(self, spot_id: str, occupied: bool) -> None:
        self.leds[spot_id] = occupied

    def set_fan(self, on: bool) -> None:
        self.fan_on = on

    def advance(self) -> None:
        self.step += 1

    def close(self) -> None:
        self.set_fan(False)
        for spot_id in self.config["spots"]:
            self.set_spot_led(spot_id, False)


class RealHardware:
    """gpiozero HC-SR04+LED+MOSFET, Adafruit DHT22 on a Raspberry Pi."""

    def __init__(self, config: dict):
        try:
            from gpiozero import DistanceSensor, LED, OutputDevice
            import board
            import adafruit_dht
        except ImportError as exc:
            raise RuntimeError(
                "Raspberry Pi dependencies missing: install requirements-pi.txt"
            ) from exc

        self.sensors = {}
        self.leds = {}
        self.fan = None
        self.dht = None
        try:
            # BCM numbering, not physical header pin numbers.
            for spot_id, pins in config["spots"].items():
                self.sensors[spot_id] = DistanceSensor(
                    trigger=pins["trigger_bcm"],
                    echo=pins["echo_bcm"],
                    max_distance=config["occupancy"]["max_distance_cm"] / 100,
                    queue_len=3, partial=True)
                self.leds[spot_id] = LED(pins["led_bcm"])
            self.fan = OutputDevice(
                config["fan_bcm"], active_high=True, initial_value=False)
            dht_pin = getattr(board, f"D{config['dht22_bcm']}")
            self.dht = adafruit_dht.DHT22(dht_pin, use_pulseio=False)
        except Exception:
            self.close()
            raise

    def read_distance_cm(self, spot_id: str) -> float:
        # gpiozero.DistanceSensor.distance is already in METERS, not normalized.
        return round(self.sensors[spot_id].distance * 100.0, 1)

    def read_environment(self) -> tuple[float | None, float | None]:
        # DHT22 normally needs >=2s between reads; the application interval enforces this.
        try:
            temperature = self.dht.temperature
            humidity = self.dht.humidity
            if temperature is None or humidity is None:
                return None, None
            return float(temperature), float(humidity)
        except RuntimeError:
            return None, None  # Transient checksum/time-out

    def set_spot_led(self, spot_id: str, occupied: bool) -> None:
        if occupied:
            self.leds[spot_id].on()
        else:
            self.leds[spot_id].off()

    def set_fan(self, on: bool) -> None:
        if on:
            self.fan.on()
        else:
            self.fan.off()

    def advance(self) -> None:
        pass

    def close(self) -> None:
        if self.fan is not None:
            self.fan.off()
            self.fan.close()
        for led in self.leds.values():
            led.off()
            led.close()
        for sensor in self.sensors.values():
            sensor.close()
        if self.dht is not None:
            self.dht.exit()

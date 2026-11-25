"""Start the Node 4 web kiosk and open it on the Pi's Chromium display."""

import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import ProxyHandler, build_opener


ROOT = Path(__file__).resolve().parents[1]
HTTP = build_opener(ProxyHandler({}))


def port_number(value):
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return port


def four_digits(value):
    if len(value) != 4 or not value.isascii() or not value.isdecimal():
        raise argparse.ArgumentTypeError("demo suffix must contain four ASCII digits")
    return value


def display_environment():
    env = os.environ.copy()
    runtime = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    display = env.get("WAYLAND_DISPLAY")
    if not display:
        sockets = [path for path in runtime.glob("wayland-*") if path.is_socket()]
        if len(sockets) == 1:
            display = sockets[0].name
    if display and (runtime / display).is_socket():
        env.update(XDG_RUNTIME_DIR=str(runtime), WAYLAND_DISPLAY=display)
        if (runtime / "bus").is_socket():
            env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime / 'bus'}")
        return env, ["--ozone-platform=wayland"]
    if env.get("DISPLAY"):
        return env, []
    raise RuntimeError("No desktop display found. Start the desktop or set WAYLAND_DISPLAY.")


def wait_for_kiosk(process, url):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Node 4 exited with status {process.returncode}")
        try:
            with HTTP.open(url, timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.2)
    raise RuntimeError(f"Node 4 did not respond at {url}")


def stop(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def run(args):
    browser_path = args.browser or shutil.which("chromium") or shutil.which("chromium-browser")
    if not browser_path:
        raise RuntimeError("Chromium was not found")
    env, display_args = display_environment()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", args.port))

    host = f"[{args.node1_host}]" if ":" in args.node1_host else args.node1_host
    status_url = f"http://{host}:{args.node1_web_port}/api/status"
    try:
        with HTTP.open(status_url, timeout=5) as response:
            status = json.load(response)
        if not isinstance(status.get("sessions"), list):
            raise ValueError("missing session list")
    except (AttributeError, OSError, ValueError) as error:
        raise RuntimeError(f"Node 1 status API is unavailable at {status_url}") from error

    if args.demo_suffix:
        matches = [row for row in status['sessions'] if isinstance(row, dict)
                   and row.get('state') == 'PARKED'
                   and isinstance(row.get('car_num'), str) and row['car_num'].endswith(args.demo_suffix)]
        if len(matches) == 1 and matches[0].get('paid') is False:
            print(f"Unpaid vehicle ready for simulated settlement: {args.demo_suffix}", flush=True)
        else:
            print(f"No unique unpaid demo vehicle for suffix {args.demo_suffix}", flush=True)

    config = json.loads((ROOT / "node4/config.example.json").read_text(encoding="utf-8"))
    config.update(node_id="node4-pi-kiosk-demo", mqtt_host=args.node1_host,
                  mqtt_port=args.mqtt_port, node1_status_url=status_url)
    url = f"http://127.0.0.1:{args.port}/"

    with tempfile.TemporaryDirectory(prefix="parking-pi-kiosk-") as directory:
        config_path = Path(directory) / "node4.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        profile = Path(directory) / "chromium"
        preferences = profile / "Default" / "Preferences"
        preferences.parent.mkdir(parents=True)
        preferences.write_text(json.dumps({"intl": {"accept_languages": "ko-KR,ko"},
                                           "translate": {"enabled": False}}), encoding="utf-8")
        server = browser = None
        try:
            server = subprocess.Popen([
                sys.executable, str(ROOT / "node4/main.py"), "--web", "--config", str(config_path),
                "--host", "127.0.0.1", "--port", str(args.port),
            ])
            wait_for_kiosk(server, url)
            browser = subprocess.Popen([
                browser_path, *display_args, "--kiosk", "--no-first-run", "--no-default-browser-check",
                f"--user-data-dir={profile}", url,
            ], env=env)
            print(f"Node 4 kiosk on {url} using Node 1 at {status_url}", flush=True)
            while browser.poll() is None:
                if server.poll() is not None:
                    raise RuntimeError(f"Node 4 exited with status {server.returncode}")
                time.sleep(0.2)
            return browser.returncode
        finally:
            stop(browser)
            stop(server)


def interrupt(_signal, _frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("node1_host", help="Node 1 host name or unbracketed IP address")
    parser.add_argument("--mqtt-port", type=port_number, default=1883)
    parser.add_argument("--node1-web-port", type=port_number, default=8080)
    parser.add_argument("--port", type=port_number, default=8084, help="Pi 4 loopback kiosk port")
    parser.add_argument("--demo-suffix", type=four_digits, help="check the unpaid demo vehicle at startup")
    parser.add_argument("--browser", help="Chromium executable path")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    try:
        return run(args)
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError) as error:
        print(f"Kiosk launch failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

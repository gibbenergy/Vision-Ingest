"""Waits until VisionIngest is closed. A window that is still open keeps running the old version.

start.bat runs this first, so it only uses what comes with Python itself.
"""
import json
import socket
import time
from pathlib import Path

PORTS_FILE = Path(__file__).parent.parent / "ports.json"
WINDOWS = {"server": "VisionIngest - Backend", "screen": "VisionIngest - Frontend\" or \"npm run dev"}


def port_is_taken(port: int) -> bool:
    """Windows can let two programs share a port without any error, so check it first."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
        return True
    except OSError:
        return False


def wait(ports: dict[str, int]):
    asked = None
    while still_open := [name for name in WINDOWS if port_is_taken(ports[name])]:
        if still_open != asked:
            print("VisionIngest is still open. Please close:")
            for name in still_open:
                print(f"  - the window \"{WINDOWS[name]}\"")
            print("This continues by itself after that. If there is no such window, another program uses")
            print(f"port {' and '.join(str(ports[name]) for name in still_open)}. You can choose other ports in ports.json.\n", flush=True)
            asked = still_open
        time.sleep(0.5)


if __name__ == "__main__":
    wait(json.loads(PORTS_FILE.read_text(encoding="utf-8")))

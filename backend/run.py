"""Starts the server: python run.py"""
import sys

import uvicorn

from config import HOST, PORTS
from wait_until_closed import port_is_taken


def start():
    port = PORTS["server"]
    if port_is_taken(port):
        sys.exit(
            f"[ERROR] Port {port} is already in use. Is VisionIngest already running?\n"
            "Close the other program, or choose another port in ports.json."
        )
    uvicorn.run("main:app", host=HOST, port=port)


if __name__ == "__main__":
    start()

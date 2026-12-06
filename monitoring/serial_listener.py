"""USB console transport for the studio, using the existing device envelopes."""
import json
import threading
import time

import serial
from serial.tools import list_ports


def resolve_port(port):
    if port != "auto":
        return port
    candidates = [p.device for p in list_ports.comports()
                  if p.vid in {0x303A, 0x10C4, 0x1A86, 0x0403}]
    if len(candidates) != 1:
        raise ValueError("Specify --serial COMx; found " + (", ".join(candidates) or "no ESP32 USB ports"))
    return candidates[0]


class SerialListener:
    def __init__(self, port, router, monitor):
        self.port, self.router, self.monitor = port, router, monitor
        self.stop_event = threading.Event()

    def receive(self, line):
        # Boot logs share the console; only JSON lines are protocol frames.
        if not line.startswith(b"{"):
            return
        try:
            doc = json.loads(line)
            if not isinstance(doc, dict):
                raise ValueError("Expected a serial JSON object")
            kind = doc.get("kind")
            if kind == "telemetry":
                self.monitor.receive(doc)
            elif kind in ("status", "events"):
                self.router.receive(kind, doc)
        except (ValueError, TypeError, RecursionError):
            self.monitor.receive(None)

    def run(self):
        while not self.stop_event.is_set():
            try:
                port = resolve_port(self.port)
                with serial.Serial(port=None, baudrate=460800, timeout=.05, write_timeout=.2) as connection:
                    # Avoid intentionally resetting the board when opening its USB UART.
                    connection.dtr = connection.rts = False
                    connection.port = port
                    connection.open()
                    connection.reset_input_buffer()
                    self.router.connection(True)
                    pending = bytearray()
                    dropping = False
                    next_pulse = 0
                    while not self.stop_event.is_set():
                        now = time.monotonic()
                        with self.monitor.lock:
                            if (self.monitor.connected and self.monitor.last_seen is not None
                                    and self.monitor.clock() - self.monitor.last_seen > 1.5):
                                self.monitor.disconnected()
                        if now >= next_pulse:
                            payload = (json.dumps(self.router.pulse()) + "\n").encode()
                            if connection.write(payload) != len(payload):
                                raise OSError("Incomplete USB control write")
                            next_pulse = now + .4
                        chunk = connection.read(min(max(connection.in_waiting, 1), 4096))
                        for value in chunk:
                            if value == 10:
                                if not dropping:
                                    self.receive(bytes(pending))
                                pending.clear()
                                dropping = False
                            elif not dropping:
                                pending.append(value)
                                if len(pending) > 65536:
                                    pending.clear()
                                    dropping = True
                                    self.monitor.receive(None)
            except (OSError, ValueError) as exc:
                self.router.connection(False, error=f"USB: {exc}")
                self.monitor.disconnected()
                self.stop_event.wait(1)
        self.router.connection(False)
        self.monitor.disconnected()

    def close(self):
        self.stop_event.set()

"""Newline-delimited device frames shared by USB and Wi-Fi."""
import json


class DeviceFrames:
    def __init__(self, router, telemetry):
        self.router = router
        self.telemetry = telemetry
        self.pending = bytearray()
        self.dropping = False

    def feed(self, chunk):
        parts = chunk.split(b"\n")
        for index, part in enumerate(parts):
            complete = index < len(parts) - 1
            if not self.dropping:
                if len(self.pending) + len(part) > 65536:
                    self.dropping = True
                    self.telemetry(None)
                else:
                    self.pending.extend(part)
            if complete:
                if not self.dropping and self.pending.startswith(b"{"):
                    self.receive()
                self.pending.clear()
                self.dropping = False

    def receive(self):
        try:
            doc = json.loads(self.pending)
            kind = doc.get("kind")
            if kind == "telemetry":
                self.telemetry(doc)
            elif len(self.pending) <= 8192 and kind in ("status", "events"):
                self.router.receive(kind, doc)
        except (ValueError, TypeError, RecursionError):
            self.telemetry(None)

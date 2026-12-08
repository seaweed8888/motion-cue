"""Session/lease checks use host monotonic time, never device uptime subtraction."""
from collections import deque
import threading
import time
import uuid
from .keyboard_output import KEYS


class PresentationMode:
    def __init__(self):
        self.enabled = False
        self.disconnected_at = None

    def observe_connection(self, online, now):
        if self.disconnected_at is not None and now - self.disconnected_at >= 60:
            self.enabled = False
        if online:
            self.disconnected_at = None
        elif self.disconnected_at is None:
            self.disconnected_at = now


class Router:
    def __init__(self, device_id, keyboard, clock=time.monotonic):
        self.device_id, self.keyboard, self.clock = device_id, keyboard, clock
        self.lock = threading.RLock()
        self.history = deque(maxlen=100)
        self.mappings = {"swipe_left": "Left", "swipe_right": "Right"}
        self.connected = False
        self.error = None
        self.boot = None
        self.disable_keyboard_on_disconnect = False
        self.local_inference = False
        self.input_failed = False
        self.device_mode = None
        self.reset()

    def reset(self):
        if self.disable_keyboard_on_disconnect and getattr(self, "online", False):
            self.keyboard.enabled = False
        self.session = uuid.uuid4().hex
        self.leases = {}
        self.armed = self.online = False
        self.local_armed = False
        self.pending = None
        self.mode_ack = None
        self.last_seen = 0
        self.sequence = -1

    def connection(self, connected, error=None):
        with self.lock:
            self.connected = connected
            self.error = error
            self.reset()

    def expire(self, now):
        if self.online and now - self.last_seen > 1.5:
            self.reset()

    def pulse(self):
        with self.lock:
            now = self.clock()
            self.expire(now)
            self.leases = {k: t for k, t in self.leases.items() if now-t <= 1.2}
            lease = uuid.uuid4().hex
            self.leases[lease] = now
            return dict(v=1, device_id=self.device_id, session=self.session,
                        lease=lease, command=self.pending)

    def command(self, armed, command_id=None):
        if type(armed) is not bool:
            raise ValueError("armed must be boolean")
        with self.lock:
            self.expire(self.clock())
            if not self.online:
                raise ValueError("Device is offline")
            self.pending = dict(id=command_id or uuid.uuid4().hex, armed=armed)
            return self.pending

    @staticmethod
    def validate_mappings(mappings):
        if (not isinstance(mappings, dict) or set(mappings) != {"swipe_left", "swipe_right"}
                or any(v not in KEYS for v in mappings.values())):
            raise ValueError("Supply both swipes with allowed presentation keys")

    def remap(self, mappings):
        self.validate_mappings(mappings)
        with self.lock:
            self.mappings = mappings.copy()

    def local_gesture(self, gesture):
        with self.lock:
            self.expire(self.clock())
            if not (self.local_inference and self.connected):
                return "suppressed"
            if gesture == "twist":
                self.local_armed = not self.local_armed
                return "mode-change"
            if self.keyboard.enabled and self.local_armed and gesture in ("67", *self.mappings):
                return self._perform_gesture(gesture, self.mappings.get(gesture))
            return "suppressed"

    def _perform_gesture(self, gesture, key):
        try:
            return "effect" if gesture == "67" else self.keyboard.press(key)
        except OSError:
            self.reset()
            self.keyboard.enabled = False
            self.input_failed = True
            return "input-error"

    def receive(self, kind, msg, retained=False):
        with self.lock:
            if retained or not isinstance(msg, dict) or not self.connected:
                return "invalid"
            if type(msg.get("v")) is not int or msg["v"] != 1 or msg.get("device_id") != self.device_id:
                return "invalid"
            boot = msg.get("boot_id")
            if not isinstance(boot, str) or not 1 <= len(boot) <= 128:
                return "invalid"
            if kind == "status" and boot != self.boot:
                self.boot = boot
                self.reset()
                return "handshake"
            now = self.clock()
            self.expire(now)
            if not isinstance(msg.get("lease"), str) or not isinstance(msg.get("session"), str):
                return "invalid"
            issued = self.leases.get(msg.get("lease"))
            if (boot != self.boot or msg.get("session") != self.session
                    or issued is None or now - issued > 1.2):
                return "stale"
            seq = msg.get("seq")
            if type(seq) is not int or seq < 0:
                return "invalid"
            if seq <= self.sequence:
                return "duplicate"
            if type(msg.get("armed")) is not bool:
                return "invalid"
            if kind not in ("status", "events"):
                return "invalid"
            if kind == "events" and msg.get("gesture") not in ("twist", "other", "67", *self.mappings):
                return "invalid"
            self.sequence = seq
            if kind == "status":
                if msg.get("online") is not True:
                    self.reset()
                    return "offline"
                # A new session can only become live after an acknowledged disarm.
                if not self.online and msg["armed"]:
                    return "awaiting-disarm"
                self.online, self.last_seen = True, now
                self.armed = msg["armed"]
                applied = self.pending and msg.get("command_id") == self.pending["id"]
                # Keep the last mode through a reset, even if the UI has not polled yet.
                if self.armed or applied or (self.device_mode and self.device_mode[0] == self.session):
                    self.device_mode = self.session, self.armed
                if applied:
                    if self.armed == self.pending["armed"]:
                        self.mode_ack = self.pending["id"]
                    self.pending = None
                return "status"
            gesture = msg["gesture"]
            if self.online and (gesture == "twist" or (
                    not msg["armed"] and self.device_mode and self.device_mode[0] == self.session)):
                self.device_mode = self.session, msg["armed"]
            outcome, key = "suppressed", None
            if gesture == "twist":
                self.armed = msg["armed"]
                if not self.armed and self.pending and self.pending["armed"]:
                    self.command(False)
                outcome = "mode-change"
            elif gesture == "other":
                outcome = "rejected"
            elif (not self.local_inference and self.online and now-self.last_seen <= 1.5 and self.armed
                  and msg["armed"] and self.pending is None):
                key = self.mappings.get(gesture)
                outcome = self._perform_gesture(gesture, key)
            if not msg["armed"]:
                self.armed = False
            self.history.appendleft(dict(gesture=gesture, outcome=outcome, key=key,
                                         seq=seq, session=msg["session"], received_at=now,
                                         time=time.strftime("%H:%M:%S")))
            return outcome

    def snapshot(self):
        with self.lock:
            self.expire(self.clock())
            return dict(connected=self.connected, error=self.error, online=self.online, armed=self.armed,
                        session=self.session, device_mode=self.device_mode,
                        local_inference=self.local_inference, local_armed=self.local_armed,
                        pending=self.pending, mode_ack=self.mode_ack, mappings=self.mappings.copy(),
                        history=list(self.history), keyboard_enabled=self.keyboard.enabled)
# Generated by Codex

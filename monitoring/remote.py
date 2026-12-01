"""Dashboard replica. Only the native host owns device sessions and leases."""
import json
from .event_router import Router


class RequestConflict(ValueError):
    pass


class RemoteRouter(Router):
    def __init__(self, device_id, keyboard, **kwargs):
        super().__init__(device_id, keyboard, **kwargs)
        self.state = None
        self.publish = None
        self.updated = 0
        self.used_lease = None
        self.requested_mode = None
        self.mode_error = None

    def connection(self, connected, error=None):
        with self.lock:
            super().connection(connected, error)
            self.state = None
            if self.requested_mode:
                self.mode_error = "Mode change not confirmed. Check the controller and try again."
                self.requested_mode = None

    def pulse(self):
        return None

    def receive(self, kind, msg, retained=False):
        with self.lock:
            if (kind != "host-state" or retained or not self.broker
                    or not isinstance(msg, dict) or msg.get("v") != 1
                    or msg.get("device_id") != self.device_id
                    or not isinstance(msg.get("state"), dict)
                    or not isinstance(msg.get("lease"), str)):
                return "invalid"
            self.state = msg
            self.updated = self.clock()
            if self.requested_mode and msg["state"].get("mode_ack") == self.requested_mode["id"]:
                self.requested_mode = None

    def snapshot(self):
        with self.lock:
            if self.requested_mode and self.clock() >= self.requested_mode["deadline"]:
                self.mode_error = "Mode change not confirmed. Check the controller and try again."
                self.requested_mode = None
            if self.state is not None and self.clock() - self.updated <= 1.2:
                state = dict(self.state["state"])
            else:
                state = dict(super().snapshot(), online=False, armed=False,
                             error=self.error or "Windows agent unavailable")
            if self.requested_mode:
                state["pending"] = self.requested_mode
            if self.mode_error:
                state["mode_error"] = self.mode_error
            return state

    def request(self, action, value):
        with self.lock:
            if self.state is None or self.clock() - self.updated > 1.2 or not self.broker:
                raise ValueError("Windows agent unavailable")
            lease = self.state["lease"]
            if lease == self.used_lease:
                raise RequestConflict("Wait for the next agent update, then try again.")
            doc = dict(v=1, device_id=self.device_id, lease=lease,
                       action=action, value=value)
            if self.publish(json.dumps(doc)).rc != 0:
                raise ValueError("MQTT request could not be sent")
            self.used_lease = lease
            if action == "mode":
                self.mode_error = None
                self.requested_mode = dict(id=lease, armed=value, deadline=self.clock() + 3)

    def command(self, armed):
        if type(armed) is not bool:
            raise ValueError("armed must be boolean")
        self.request("mode", armed)

    def remap(self, mappings):
        self.validate_mappings(mappings)
        self.request("mappings", mappings)

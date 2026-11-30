"""Dashboard replica. Only the native host owns device sessions and leases."""
import json
from .event_router import Router


class RemoteRouter(Router):
    def __init__(self, device_id, keyboard, **kwargs):
        super().__init__(device_id, keyboard, **kwargs)
        self.state = None
        self.publish = None
        self.updated = 0

    def connection(self, connected, error=None):
        with self.lock:
            super().connection(connected, error)
            self.state = None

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

    def snapshot(self):
        with self.lock:
            if self.state is not None and self.clock() - self.updated <= 1.2:
                return dict(self.state["state"])
            return dict(super().snapshot(), online=False, armed=False,
                        error=self.error or "Windows agent unavailable")

    def request(self, action, value):
        with self.lock:
            if self.state is None or self.clock() - self.updated > 1.2 or not self.broker:
                raise ValueError("Windows agent unavailable")
            doc = dict(v=1, device_id=self.device_id, lease=self.state["lease"],
                       action=action, value=value)
            if self.publish(json.dumps(doc)).rc != 0:
                raise ValueError("MQTT request could not be sent")

    def command(self, armed):
        if type(armed) is not bool:
            raise ValueError("armed must be boolean")
        self.request("mode", armed)

    def remap(self, mappings):
        # Reuse the host's validation without displaying an unacknowledged change.
        Router.remap(self, mappings)
        self.request("mappings", mappings)

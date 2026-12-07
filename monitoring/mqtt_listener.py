import json
import ssl
import threading
import paho.mqtt.client as mqtt


class Listener:
    def __init__(self, config, router, telemetry=None, disconnected=None):
        if not isinstance(config.get("broker"), str) or not config["broker"].strip():
            raise ValueError("broker must be a nonempty hostname or IP address")
        port = config.get("port", 1883)
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("port must be an integer between 1 and 65535")
        self.config, self.router = config, router
        self.telemetry = telemetry
        self.telemetry_disconnected = disconnected
        self.subscription_id = None
        self.topics = [f"motioncue/{router.device_id}/{kind}" for kind in ("status", "events")]
        if telemetry is not None:
            self.topics.append(f"motioncue/{router.device_id}/telemetry")
        self.topic = f"motioncue/{router.device_id}/"
        self.stop_event = threading.Event()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, clean_session=True)
        if config.get("username"):
            self.client.username_pw_set(config["username"], config.get("password"))
        if config.get("tls"):
            if config.get("tls_cert"):
                # Trust only this broker certificate, independent of its current DHCP address.
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.load_verify_locations(cafile=config["tls_cert"])
                context.check_hostname = False
                self.client.tls_set_context(context)
            else:
                self.client.tls_set()
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect
        self.client.on_subscribe = self.on_subscribe
        self.client.on_connect_fail = self.on_connect_fail
        self.client.on_message = self.on_message
        self.client.max_queued_messages_set(4)

    def on_connect(self, client, userdata, flags, reason, properties):
        self.subscription_id = None
        self.router.connection(False, error=f"MQTT connection refused: {reason}" if reason.is_failure else None)
        if reason.is_failure:
            return
        result, self.subscription_id = client.subscribe([(topic, 0) for topic in self.topics])
        if result != mqtt.MQTT_ERR_SUCCESS:
            self.subscription_id = None
            self.router.connection(False, error=f"MQTT subscribe failed for {', '.join(self.topics)}: {mqtt.error_string(result)}")

    def on_subscribe(self, client, userdata, mid, reasons, properties):
        if mid != self.subscription_id:
            return
        self.subscription_id = None
        failures = [f"{topic}: {reason}" for topic, reason in zip(self.topics, reasons) if reason.is_failure]
        if len(reasons) != len(self.topics):
            failures.append("Incomplete subscription acknowledgement")
        self.router.connection(not failures, error="MQTT subscription rejected: " + "; ".join(failures) if failures else None)

    def on_connect_fail(self, client, userdata):
        self.router.connection(False, error=self.router.error or "MQTT connection failed; check broker address, port and network")

    def on_disconnect(self, client, userdata, flags, reason, properties):
        self.subscription_id = None
        error = self.router.error or (f"MQTT disconnected: {reason}" if reason.is_failure else None)
        self.router.connection(False, error=error)
        if self.telemetry_disconnected is not None:
            self.telemetry_disconnected()

    def on_message(self, client, userdata, message):
        kind = message.topic.rsplit("/", 1)[-1]
        if len(message.payload) > (65536 if kind == "telemetry" else 8192):
            if kind == "telemetry" and self.telemetry is not None:
                self.telemetry(None, message.retain)
            return
        try:
            msg = json.loads(message.payload)
            if kind == "telemetry" and self.telemetry is not None:
                self.telemetry(msg, message.retain)
            else:
                self.router.receive(kind, msg, message.retain)
        except (ValueError, TypeError, KeyError, RecursionError):
            if kind == "telemetry" and self.telemetry is not None:
                self.telemetry(None, message.retain)
            return

    def run(self):
        try:
            self.client.connect_async(self.config["broker"], self.config.get("port", 1883), 5)
            if self.client.loop_start() != mqtt.MQTT_ERR_SUCCESS:
                raise RuntimeError("Could not start MQTT network loop")
            while not self.stop_event.wait(0.4):
                pulse = self.router.pulse()
                if self.client.is_connected() and pulse is not None:
                    self.client.publish(self.topic + "control", json.dumps(pulse), qos=0, retain=False)
        except Exception as exc:
            self.close()
            self.router.connection(False, error=f"MQTT worker stopped: {exc}")

    def close(self):
        self.stop_event.set()
        self.router.connection(False)
        self.client.disconnect()
        self.client.loop_stop()
# Generated by Codex

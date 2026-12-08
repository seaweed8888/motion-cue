"""Direct IPv4 TCP transport. LAN connections require TLS and a device token."""
from contextlib import nullcontext, suppress
import hmac
import ipaddress
import json
import re
import socket
import ssl
import threading
import time

from .device_frames import DeviceFrames
from .wifi_network import has_local_address, wifi_endpoint

DEFAULT_PORT = 8765


class TcpListener:
    def __init__(self, config, router, telemetry, disconnected):
        self.config, self.router = config, router
        self.telemetry, self.disconnected = telemetry, disconnected
        self.stop_event = threading.Event()
        if not isinstance(config.get("bind"), str):
            raise ValueError("Set bind to the listener's IPv4 address")
        self.host = ipaddress.IPv4Address(config["bind"])
        if config.get("wifi_interface") and not (config.get("wifi_profile") or config.get("network_name")):
            raise ValueError("Set network_name or wifi_profile when using wifi_interface")
        self.port = config.get("port", DEFAULT_PORT)
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("port must be an integer between 1 and 65535")
        if self.host.is_unspecified:
            raise ValueError("bind must be a specific IPv4 address")
        self.context = None
        self.token = None
        if not self.host.is_loopback or config.get("wifi_interface") or config.get("tls_cert") or config.get("tls_key"):
            token = config.get("device_token")
            if (not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{24,128}", token)
                    or not config.get("tls_cert") or not config.get("tls_key")):
                raise ValueError("LAN Wi-Fi needs tls_cert, tls_key and a 24–128 character device_token")
            self.token = token.encode()
            self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.context.load_cert_chain(config["tls_cert"], config["tls_key"])

    def serve(self, connection):
        frames = DeviceFrames(self.router, self.telemetry)
        rest = b""
        if self.token:
            pending = bytearray()
            deadline = time.monotonic() + 1.5
            while not self.stop_event.is_set() and time.monotonic() < deadline:
                try:
                    chunk = connection.recv(4096)
                except TimeoutError:
                    continue
                if not chunk:
                    return
                pending.extend(chunk)
                token, newline, rest = pending.partition(b"\n")
                if len(token) > 128:
                    break
                if newline:
                    if not hmac.compare_digest(token, self.token):
                        raise OSError("Controller authentication failed")
                    break
            else:
                raise OSError("Controller authentication timed out")
            if not newline or len(token) > 128:
                raise OSError("Invalid controller authentication frame")
        self.router.connection(True)
        if rest:
            frames.feed(rest)
        next_pulse = 0
        last_read = time.monotonic()
        while not self.stop_event.is_set():
            now = time.monotonic()
            if now - last_read > 1.5:
                raise OSError("Controller stopped sending data")
            if now >= next_pulse:
                connection.sendall((json.dumps(self.router.pulse()) + "\n").encode())
                next_pulse = now + .4
            try:
                chunk = connection.recv(4096)
            except TimeoutError:
                continue
            if not chunk:
                return
            last_read = time.monotonic()
            frames.feed(chunk)

    def run(self):
        try:
            host = str(self.host)
            while not self.stop_event.is_set():
                endpoint = (wifi_endpoint(self.config) if self.config.get("wifi_interface")
                            else (host, None) if has_local_address(host) else None)
                if endpoint:
                    self.listen(*endpoint)
                else:
                    self.stop_event.wait(.5)
        except OSError as exc:
            self.router.connection(False, error=f"Wi-Fi: {exc}")
            self.disconnected()

    def listen(self, host, broadcast):
        with socket.socket() as server, (socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                                         if broadcast else nullcontext()) as beacon:
            server.setsockopt(socket.SOL_SOCKET,
                              socket.SO_EXCLUSIVEADDRUSE if hasattr(socket, "SO_EXCLUSIVEADDRUSE")
                              else socket.SO_REUSEADDR, 1)
            server.bind((host, self.port))
            server.listen(1)
            server.settimeout(.1)
            if beacon:
                beacon.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                beacon.bind((host, 0))
                announcement = f"motioncue/{self.router.device_id}/tcp {self.port}".encode()
            next_beacon = 0
            while not self.stop_event.is_set():
                now = time.monotonic()
                if now >= next_beacon:
                    if not has_local_address(host):
                        return
                    if beacon:
                        with suppress(OSError):
                            beacon.sendto(announcement, (broadcast, 1884))
                    next_beacon = now + .5
                try:
                    connection, _ = server.accept()
                except TimeoutError:
                    continue
                error = None
                try:
                    with connection:
                        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                        connection.settimeout(1)
                        with (self.context.wrap_socket(connection, server_side=True) if self.context
                              else nullcontext(connection)) as stream:
                            stream.settimeout(.05)
                            self.serve(stream)
                except OSError as exc:
                    error = f"Wi-Fi: {exc}"
                finally:
                    self.router.connection(False, error=error)
                    self.disconnected()

    def close(self):
        self.stop_event.set()
# Generated by Codex

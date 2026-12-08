"""Exercise the TCP host with a real socket and the simulated controller."""
import json
from pathlib import Path
import socket
import ssl
import threading
import time

from monitoring.event_router import Router
from monitoring.tcp_listener import TcpListener
from shared.examples.simulate import Simulator
from .test_event_routing import Keyboard


def wait_for(predicate):
    until = time.monotonic() + 5
    while time.monotonic() < until:
        if predicate():
            return
        time.sleep(.02)
    raise AssertionError("TCP integration timed out")


def test_tcp_handshake_keys_telemetry_and_reconnect(monkeypatch):
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    config = dict(device_id="integration", bind="127.0.0.1", port=port)
    keyboard = Keyboard()
    router = Router("integration", keyboard)
    telemetry, disconnects = [], []
    listener = TcpListener(config, router, telemetry.append, lambda: disconnects.append(True))
    bound = threading.Event()
    listen = socket.socket.listen

    def ready(server, backlog):
        listen(server, backlog)
        bound.set()

    monkeypatch.setattr(socket.socket, "listen", ready)
    worker = threading.Thread(target=listener.run)
    worker.start()
    device = Simulator(config)
    try:
        assert bound.wait(5), router.error
        device.start()
        wait_for(lambda: router.online)
        assert not router.armed
        device.gesture("twist")
        wait_for(lambda: router.armed)
        device.gesture("swipe_right")
        wait_for(lambda: keyboard.keys == ["Right"])
        router.command(False)
        wait_for(lambda: router.pending is None and not router.armed)
        device.gesture("swipe_left")
        wait_for(lambda: any(e["gesture"] == "swipe_left" for e in router.history))
        assert keyboard.keys == ["Right"]
        previous_session = router.session
        device.close()
        wait_for(lambda: disconnects and not router.connected)
        assert not router.armed
        assert router.session != previous_session

        batch = dict(kind="telemetry", device_id="integration", samples=[[1, 2, 3]])
        frame = json.dumps(batch).encode() + b"\n"
        with socket.create_connection(("127.0.0.1", port), timeout=2) as socket_peer:
            socket_peer.sendall(frame[:10])
            assert socket_peer.recv(4096).startswith(b"{")
            assert not telemetry
            socket_peer.sendall(frame[10:] + b"{" + b"0" * 65536 + b"\n" + frame)
            wait_for(lambda: len(telemetry) == 3)
            assert telemetry == [batch, None, batch]
        wait_for(lambda: len(disconnects) == 2 and not router.connected)
    finally:
        device.close()
        listener.close()
        worker.join(3)
        assert not worker.is_alive()


def test_tls_authenticates_controller_before_routing_frames(monkeypatch):
    keypair = Path(__file__).with_name("fixtures") / "loopback-test.pem"
    token = "motioncue-loopback-test-token"
    config = dict(bind="127.0.0.1", tls_cert=keypair, tls_key=keypair, device_token=token)
    keyboard = Keyboard()
    router = Router("integration", keyboard)
    telemetry = []
    listener = TcpListener(config, router, telemetry.append, lambda: None)
    listener.port = 0
    bound = threading.Event()
    listen = socket.socket.listen

    def ready(server, backlog):
        listen(server, backlog)
        listener.port = server.getsockname()[1]
        bound.set()

    monkeypatch.setattr(socket.socket, "listen", ready)
    client_context = ssl.create_default_context(cafile=keypair)
    worker = threading.Thread(target=listener.run)
    worker.start()
    try:
        assert bound.wait(5), router.error
        address = ("127.0.0.1", listener.port)
        frame = b'{"kind":"telemetry","device_id":"integration"}\n'
        with socket.create_connection(address, timeout=2) as peer:
            with client_context.wrap_socket(peer, server_hostname="motioncue-test.local") as tls:
                tls.sendall(b"wrong-token\n" + frame)
                assert tls.recv(4096) == b""
        wait_for(lambda: "authentication failed" in (router.error or ""))
        assert not router.connected and not telemetry and not keyboard.keys

        with socket.create_connection(address, timeout=2) as peer:
            with client_context.wrap_socket(peer, server_hostname="motioncue-test.local") as tls:
                tls.sendall(token[:8].encode())
                assert not router.connected
                tls.sendall(token[8:].encode() + b"\n" + frame)
                with tls.makefile("rb") as stream:
                    pulse = json.loads(stream.readline())
                assert pulse["device_id"] == "integration" and pulse["command"] is None
                assert telemetry == [{"kind": "telemetry", "device_id": "integration"}]
    finally:
        listener.close()
        worker.join(3)
        assert not worker.is_alive()
# Generated by Codex

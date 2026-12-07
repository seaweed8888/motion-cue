"""Reuse an MQTT broker or start one on the configured local address."""
import asyncio
from contextlib import suppress
import ipaddress
import re
import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def listening(host, port):
    try:
        with socket.create_connection((host, port), timeout=.3):
            return True
    except OSError:
        return False


def has_local_address(host):
    try:
        with socket.socket() as probe:
            probe.bind((host, 0))
        return True
    except OSError:
        return False


def wifi_endpoint(config):
    if sys.platform != "win32":
        return None
    import psutil

    adapter = config["wifi_interface"]
    name = config.get("wifi_profile") or config["network_name"]
    try:
        result = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True,
                                text=True, timeout=2, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    interfaces = re.split(r"(?m)^\s*Name\s*:\s*", result.stdout)
    if not any(block.splitlines()[0].strip() == adapter and
               re.search(rf"(?m)^\s*SSID\s*:\s*{re.escape(name)}\s*$", block)
               for block in interfaces[1:] if block.splitlines()):
        return None
    for info in psutil.net_if_addrs().get(adapter, ()):
        if info.family == socket.AF_INET and info.netmask:
            interface = ipaddress.IPv4Interface(f"{info.address}/{info.netmask}")
            if not interface.ip.is_link_local:
                return str(interface.ip), str(interface.network.broadcast_address)
    return None


async def announce_broker(host, broadcast, device_id, port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as beacon:
        beacon.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        beacon.bind((host, 0))
        message = f"motioncue/{device_id}/broker {port}".encode()
        while True:
            with suppress(OSError):
                beacon.sendto(message, (broadcast, 1884))
            await asyncio.sleep(.5)


def run_with_broker(config, listener):
    host, port = config["broker"], config.get("port", 1883)
    try:
        if config.get("start_local"):
            broadcast = None
            if config.get("wifi_interface"):
                while not listener.stop_event.is_set():
                    endpoint = wifi_endpoint(config)
                    if endpoint:
                        host, broadcast = endpoint
                        listener.config = {**config, "broker": host}
                        break
                    listener.stop_event.wait(.5)
                if listener.stop_event.is_set():
                    return
            address = ipaddress.IPv4Address(host)
            user, password = config.get("username"), config.get("password")
            accounts = {user: password}
            device_user = config.get("device_username")
            device_password = config.get("device_password")
            if device_user and device_user != user:
                accounts[device_user] = device_password
            if (address.is_unspecified or any(
                    not isinstance(name, str) or not name or ":" in name or any(ch.isspace() for ch in name)
                    or not isinstance(secret, str) or not secret for name, secret in accounts.items())):
                raise ValueError("A local LAN broker needs an exact IPv4 address and MQTT credentials")
            if not address.is_loopback and (not config.get("tls") or not config.get("tls_cert")
                                            or not config.get("tls_key") or len(accounts) != 2
                                            or device_password == password):
                raise ValueError("A LAN broker needs TLS and separate dashboard and controller credentials")
            # Windows may still be obtaining the configured address after changing Wi-Fi.
            while not listener.stop_event.is_set() and not has_local_address(host):
                listener.stop_event.wait(.2)
            if listener.stop_event.is_set():
                return
            if listening(host, port):
                listener.run()
                return
            from pwdlib.hashers.argon2 import Argon2Hasher
            with TemporaryDirectory() as directory:
                users = Path(directory) / "users"
                hasher = Argon2Hasher()
                users.write_text("".join(f"{name}:{hasher.hash(secret)}\n" for name, secret in accounts.items()),
                                 encoding="utf-8")
                asyncio.run(serve(host, port, listener, users, config, broadcast))
            return
        try:
            local = ipaddress.ip_address(host).is_loopback
        except ValueError:
            local = host.lower() == "localhost"
        if not local or listening(host, port):
            listener.run()
            return
        if config.get("tls") or config.get("username") or config.get("password"):
            raise RuntimeError("Start your configured TLS/authenticated MQTT broker separately; "
                               "automatic startup supports plain loopback connections only")
        asyncio.run(serve(host, port, listener))
    except Exception as exc:
        listener.router.connection(False, error=f"MQTT startup failed: {str(exc) or type(exc).__name__}")


async def serve(host, port, listener, users=None, config=None, broadcast=None):
    # Keep broker imports and startup off the GUI thread and the normal import path.
    from amqtt.broker import Broker
    from amqtt.errors import BrokerError

    address = f"[{host}]" if ":" in host else host
    plugins = ({"amqtt.plugins.authentication.FileAuthPlugin": {"password_file": str(users)}} if users else
               {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}})
    socket_config = {"type": "tcp", "bind": f"{address}:{port}"}
    if config and config.get("tls"):
        socket_config.update(ssl=True, certfile=config["tls_cert"], keyfile=config["tls_key"])
    if config and config.get("device_username"):
        prefix = f"motioncue/{listener.router.device_id}/"
        control = [prefix + "control"]
        data = [prefix + kind for kind in ("telemetry", "status", "events")]
        host_user, device_user = config["username"], config["device_username"]
        plugins["amqtt.plugins.topic_checking.TopicAccessControlListPlugin"] = {
            "publish_acl": {host_user: control, device_user: data},
            "acl": {host_user: data, device_user: control},
        }
    broker = Broker({
        "listeners": {"default": socket_config},
        "plugins": plugins,
    })
    try:
        await broker.start()
    except (OSError, BrokerError):
        # Another host may have started a broker after our initial check.
        if not listening(host, port):
            raise
        await asyncio.to_thread(listener.run)
        return
    announcement = (asyncio.create_task(announce_broker(host, broadcast, listener.router.device_id, port))
                    if broadcast and config.get("tls") else None)
    try:
        await asyncio.to_thread(listener.run)
    finally:
        if announcement:
            announcement.cancel()
            with suppress(asyncio.CancelledError):
                await announcement
        await broker.shutdown()
# Generated by Codex

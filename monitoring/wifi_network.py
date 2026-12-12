"""Resolve the Windows Wi-Fi profile address and broadcast subnet."""
import ipaddress
import re
import socket
import subprocess
import sys


def has_local_address(host):
    try:
        with socket.socket() as probe:
            probe.bind((host, 0))
        return True
    except OSError:
        return False


def wifi_endpoint(config, *, timeout=2):
    if sys.platform != "win32":
        return None
    import psutil

    adapter = config["wifi_interface"]
    ssid = config.get("network_name")
    field = "SSID" if ssid else "Profile"
    name = ssid or config["wifi_profile"]
    try:
        result = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True,
                                text=True, timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    interfaces = re.split(r"(?m)^\s*Name\s*:\s*", result.stdout)
    if not any(block.splitlines()[0].strip() == adapter and
               re.search(rf"(?m)^\s*{field}\s*:\s*{re.escape(name)}\s*$", block)
               for block in interfaces[1:] if block.splitlines()):
        return None
    for info in psutil.net_if_addrs().get(adapter, ()):
        if info.family == socket.AF_INET and info.netmask:
            interface = ipaddress.IPv4Interface(f"{info.address}/{info.netmask}")
            if not interface.ip.is_link_local:
                return str(interface.ip), str(interface.network.broadcast_address)
    return None

import json
from types import SimpleNamespace

import pytest

from monitoring.device_frames import DeviceFrames
from monitoring.event_router import Router
from monitoring.keyboard_output import Keyboard
from monitoring.live import LiveMonitor
from monitoring.serial_listener import SerialListener, resolve_port
from monitoring import serial_listener
from training.telemetry import UNITS
from .cpp import compile_cpp, run


def frame(start=0):
    return dict(kind="telemetry", v=1, device_id="controller01", boot_id="hardware",
                sample_rate_hz=100, units=UNITS,
                samples=[[start + i * .01, 0, 0, 9.80665, 0, 0, 0] for i in range(5)])


def test_serial_telemetry_and_validation():
    monitor = LiveMonitor("controller01")
    frames = DeviceFrames(Router("controller01", Keyboard()), monitor.receive)
    frames.feed(b"I (100) imu: calibration ready\r" + b"\n")
    assert monitor.invalid == 0
    frames.feed(json.dumps(frame()).encode() + b"\n")
    assert monitor.total == 5 and monitor.connected
    frames.feed(b'{"kind":"telemetry","v":1}' + b"\n")
    assert monitor.invalid == 1 and not monitor.connected
    frames.feed(json.dumps(frame(.05)).encode() + b"\n")
    frames.feed(b'{broken' + b"\n")
    assert monitor.invalid == 2 and not monitor.connected


def test_auto_port_requires_one_candidate(monkeypatch):
    ports = [SimpleNamespace(device="COM5", vid=0x303A)]
    monkeypatch.setattr(serial_listener.list_ports, "comports", lambda: ports)
    assert resolve_port("auto") == "COM5"
    ports.append(SimpleNamespace(device="COM6", vid=0x10C4))
    with pytest.raises(ValueError, match="Specify --serial"):
        resolve_port("auto")
    assert resolve_port("COM9") == "COM9"
    ports.clear()
    with pytest.raises(ValueError, match="no ESP32"):
        resolve_port("auto")


def test_oversized_numeric_sample_does_not_stop_serial_receiver():
    monitor = LiveMonitor("controller01")
    frames = DeviceFrames(Router("controller01", Keyboard()), monitor.receive)
    frames.feed(json.dumps(frame()).encode() + b"\n")
    monitor.start_recording("user", "session", 0, mode="pre")
    invalid = frame(.05)
    invalid["samples"][0][1] = 10**400
    frames.feed(json.dumps(invalid).encode() + b"\n")
    assert monitor.invalid == 1 and not monitor.connected
    assert monitor.recording["error"] and monitor.recording["state"] == "review"
    frames.feed(json.dumps(frame(.10)).encode() + b"\n")
    assert monitor.connected and monitor.total == 10


def test_serial_partial_frames_handshake_and_shutdown(monkeypatch):
    monitor = LiveMonitor("controller01")
    router = Router("controller01", Keyboard())
    listener = SerialListener("COM5", router, monitor)
    wire = json.dumps(frame()).encode() + b"\n"
    chunks = [wire[:21], wire[21:]]
    writes = []

    class Port:
        in_waiting = 4096
        def __init__(self, **kwargs):
            assert kwargs["baudrate"] == 460800
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def open(self):
            assert self.port == "COM5" and not self.dtr and not self.rts
        def reset_input_buffer(self): pass
        def write(self, payload):
            writes.append(json.loads(payload))
            return len(payload)
        def read(self, count):
            if chunks:
                return chunks.pop(0)
            assert monitor.total == 5
            listener.close()
            return b""

    monkeypatch.setattr(serial_listener.serial, "Serial", Port)
    listener.run()
    assert writes[0]["device_id"] == "controller01" and writes[0]["lease"]
    assert monitor.total == 5 and not monitor.connected and not router.connected


def test_serial_oversize_discards_whole_frame(monkeypatch):
    monitor = LiveMonitor("controller01")
    listener = SerialListener("COM5", Router("controller01", Keyboard()), monitor)
    chunks = [b"{" + b"x" * 65536, b"ignored\n" + json.dumps(frame()).encode() + b"\n"]
    class Port:
        in_waiting = 4096
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def open(self): pass
        def reset_input_buffer(self): pass
        def write(self, payload): return len(payload)
        def read(self, count):
            if chunks: return chunks.pop(0)
            listener.close()
            return b""
    monkeypatch.setattr(serial_listener.serial, "Serial", Port)
    listener.run()
    assert monitor.invalid == 1 and monitor.total == 5


def test_mpu6050_si_conversion_and_stationary_gate(tmp_path):
    executable = compile_cpp(tmp_path, r'''
#include "mpu6050.h"
#include <cassert>
int main() {
    // +1g X, -1g Y, zero Z, ignored temperature, +100/-100 deg/s gyro.
    uint8_t bytes[] = {0x10,0,0xf0,0,0,0,0xff,0xff,0x19,0x96,0xe6,0x6a,0,0};
    auto a = motioncue::mpu6050_axes(bytes);
    assert(std::abs(a[0] - 9.80665f) < 1e-5);
    assert(std::abs(a[1] + 9.80665f) < 1e-5);
    assert(a[2] == 0 && a[5] == 0);
    assert(std::abs(a[3] - 1.74532925f) < 1e-5);
    assert(std::abs(a[4] + 1.74532925f) < 1e-5);
    std::array<float, 3> reference{0,0,9.80665f};
    a = {0,0,9.80665f,.01f,-.02f,0};
    assert(motioncue::mpu6050_stationary(a, reference, true));
    a[3] = .2f;
    assert(!motioncue::mpu6050_stationary(a, reference, false));
    a[3] = 0; a[0] = 1;
    assert(!motioncue::mpu6050_stationary(a, reference, true));
    a = {};
    assert(!motioncue::mpu6050_stationary(a, reference, false));
}
''')
    run(executable, [])


def test_usb_disconnect_invalidates_take(monkeypatch):
    monitor = LiveMonitor("controller01")
    router = Router("controller01", Keyboard())
    listener = SerialListener("COM5", router, monitor)
    monitor.receive(frame())
    monitor.start_recording("user", "session", 0, mode="pre")
    class Port:
        in_waiting = 1
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def open(self): pass
        def reset_input_buffer(self): pass
        def write(self, payload): return len(payload)
        def read(self, count):
            listener.close()
            raise serial_listener.serial.SerialException("unplugged")
    monkeypatch.setattr(serial_listener.serial, "Serial", Port)
    listener.run()
    assert not monitor.connected and not router.connected
    assert monitor.recording["state"] == "review"
    assert "Connection lost" in monitor.recording["error"]
# Generated by Codex

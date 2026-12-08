"""Native studio checks. No real keyboard events or hardware are used."""
import json
from hashlib import sha256
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QMessageBox, QScrollArea
from monitoring import dashboard, wifi_network
from monitoring.event_router import Router
from monitoring.live import LiveMonitor
from .test_event_routing import Keyboard
from .test_live import telemetry


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path/"studio.ini"), QSettings.Format.IniFormat)


def wait_until(app, predicate, timeout=3):
    deadline = time.monotonic()+timeout
    while not predicate() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.001)
    assert predicate()


def test_offline_and_error_states(app, settings):
    router = Router("test", Keyboard())
    window = dashboard.Dashboard(router, settings=settings)
    try:
        window.show()
        app.processEvents()
        assert (window.threshold.value(), window.acceleration.value(), window.rotation.value()) == (.4, 1.2, .7)
        window.threshold.setValue(.8)
        window.acceleration.setValue(2.)
        window.rotation.setValue(1.4)
        window.reset.click()
        assert (window.monitor.threshold, window.monitor.acceleration_onset, window.monitor.rotation_onset) == (.4, 1.2, .7)
        assert window.threshold.lineEdit().width() > 50
        assert window.prediction.text() == "Idle"
        assert window.findChild(QFrame, "header") is None
        assert window.findChild(QScrollArea, "sidebar").width() == window.findChild(QScrollArea, "health").width()
        assert window.notice.isHidden() and "Record raw telemetry" in window.capture_status.text()
        copy = " ".join(label.text().lower() for label in window.findChildren(QLabel))
        assert window.episodes.count() == 0 and "saved episodes" not in copy
        assert "data collection" in copy
        for filler in ("ready when you are", "ready to record", "movement stays local", "no presentation keys are sent"):
            assert filler not in copy
        assert window.metrics["Connection"].text() == "Offline"
        assert not window.record.isEnabled() and not window.save.isEnabled()
        assert window.stop.isHidden() and window.save.isHidden() and window.discard.isHidden()
        router.connection(False, error="Wi-Fi: startup failed")
        window.refresh()
        assert "startup failed" in window.error.text()
        assert not window.record.isEnabled()
    finally:
        window.close()


def test_session_history_and_settings(app, settings, tmp_path, monkeypatch):
    router = Router("test", Keyboard())
    router.connection(True)
    live = LiveMonitor("test", clock=lambda: 1)
    live.receive(telemetry([[t, 0, 9.81, 9.81, 0, 0, 0] for t in (0, .01, .02)]))
    window = dashboard.Dashboard(router, live, settings, user="one")
    window.collection_mode.setCurrentIndex(1)
    monkeypatch.setattr("monitoring.live.ROOT", tmp_path)
    try:
        assert not window.record.isEnabled() and window.session_button.isEnabled()
        assert window.metrics["Telemetry"].text() == "Streaming"
        assert window.tilt.target.isNull()
        window.session.setText("../bad")
        window.session_button.click()
        assert window.active_session is None and "Enter a session name" in window.error.text()
        window.session.setText(" Day1 ")
        window.session_button.click()
        wait_until(app, lambda: window.active_session == "day1")
        assert not window.session.isEnabled() and window.session.text() == "day1"
        assert window.episodes.isHidden()
        assert not window.record.isEnabled()
        window.session_button.click()
        assert window.active_session is None and window.session.isEnabled()
        assert window.episodes.isHidden()
        window.acceleration.setValue(2.)
        window.threshold.setValue(.9)
        assert live.threshold == .9 and live.acceleration_onset == 2.
        assert float(settings.value("confidence")) == .9
        window.toggle_fullscreen()
        assert window.isFullScreen()
        assert window.fullscreen_button.property("active") is True
        window.leave_fullscreen()
        assert not window.isFullScreen()
        assert window.fullscreen_button.property("active") is False
    finally:
        window.monitor.discard_recording()
        window.close()
    restored = dashboard.Dashboard(router, settings=settings)
    assert restored.threshold.value() == .9
    assert restored.acceleration.value() == 2.
    raw = tmp_path / "data/day1/raw"
    raw.mkdir(parents=True)
    saved = dict(session_id="day1", user_id="one", boundaries=[])
    for number in range(10):
        path = raw / f"collector-{number}.json"
        path.write_text(json.dumps(dict(saved, recording_id=path.stem)))
    (raw / "other-user.json").write_text(json.dumps(dict(saved, user_id="someone-else")))
    try:
        restored.show()
        restored.session_button.click()
        wait_until(app, lambda: restored.active_session == "day1")
        assert restored.episodes.count() == 10
        assert restored.episodes.isVisible()
        assert restored.episodes.item(9).text() == "Episode 10 · Unlabeled"
        bar = restored.episodes.verticalScrollBar()
        assert not bar.isVisible() and bar.maximum() > 0
        restored.episodes.setCurrentRow(0)
        QTest.keyClick(restored.episodes, Qt.Key.Key_End)
        assert restored.episodes.currentRow() == 9 and bar.value() == bar.maximum()
        restored.session_button.click()
        assert restored.episodes.isHidden()
    finally:
        restored.close()


def test_unsaved_close_can_cancel_or_discard(app, settings, monkeypatch):
    router = Router("test", Keyboard())
    router.connection(True)
    live = LiveMonitor("test")
    live.receive(telemetry())
    live.model = SimpleNamespace()
    live.start_recording("one", "day1", 1)
    window = dashboard.Dashboard(router, live, settings)
    window.show()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Cancel)
    assert not window.close()
    assert live.recording is not None
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Discard)
    assert window.close()
    assert live.recording is None


def test_dashboard_reviews_and_saves_only_hard_example_mismatches(app, settings, tmp_path, monkeypatch):
    router = Router("test", Keyboard())
    router.connection(True)
    live = LiveMonitor("test", clock=lambda: 1)
    samples = json.loads(Path("data/sample/continuous.json").read_text())["samples"]
    live.receive(telemetry(samples[:3], synthetic=True))
    window = dashboard.Dashboard(router, live, settings, user="one")
    window.collection_mode.setCurrentIndex(1)
    monkeypatch.setattr("monitoring.live.ROOT", tmp_path)
    try:
        window.show()
        wait_until(app, lambda: not window._jobs)
        assert not window.record.isEnabled()
        assert "Load a model" in window.capture_status.text()
        live.install_model((tmp_path / "source.pkl", dict(model=SimpleNamespace(
            predict_proba=lambda _: [[.01, .03, .95, .01]])), .75))
        window.session.setFocus()
        QTest.keyClicks(window.session, "vcsxq")
        assert window.session.text() == "vcsxq" and live.recording is None
        window.session.setText("mining-day")
        window.session_button.click()
        wait_until(app, lambda: window.active_session == "mining-day")
        window.record_label.setCurrentIndex(2)
        window.record.setFocus()
        window.refresh()
        QTest.keyClick(window.record, Qt.Key.Key_V)
        assert live.snapshot()["recording_state"] == "recording"
        assert not window.reset.isEnabled() and not window.models.isEnabled()
        for start in range(3, len(samples), 10):
            batch = samples[start:start + 10]
            if len(batch) >= 3:
                live.receive(telemetry(batch, synthetic=True))
        QTest.keyClick(window.stop, Qt.Key.Key_C)
        wait_until(app, lambda: window.inferred_label.currentData() == 2)
        assert "Labels match" in window.capture_status.text() and not window.save.isEnabled()
        with pytest.raises(ValueError, match="Only mismatches"):
            live.save_hard_example(actual_label=2, inferred_label=2)
        QTest.keyClick(window, Qt.Key.Key_S)
        assert not list(tmp_path.rglob("hard-example-*.json"))
        window.record_label.setCurrentIndex(3)
        assert not window.inferred_label.isEnabled()
        assert window.save.isEnabled()
        QTest.keyClick(window.save, Qt.Key.Key_S)
        wait_until(app, lambda: "save" not in window._jobs)
        path, = (tmp_path / "data/mining-day/processed/hard_examples").glob("hard-example-*.json")
        example, = json.loads(path.read_text())
        assert example["label"] == 3 and example["synthetic"] and len(example["samples"]) > 3
        assert example["hard_example"]["prediction"] == 2
        assert example["hard_example"]["model_prediction"] == 2
        assert example["hard_example"]["source_model"] == str(tmp_path / "source.pkl")
        assert window.episodes.item(0).text() == "Episode 1 · Twist\nInferred Swipe right"
        assert window.episodes.isVisible()
        assert window.record.isEnabled()
        QTest.keyClick(window.record, Qt.Key.Key_V)
        assert live.snapshot()["recording_state"] == "recording"
        QTest.keyClick(window.stop, Qt.Key.Key_X)
        assert live.recording is None
        QTest.keyClick(window.record, Qt.Key.Key_Q)
        assert window._closed
    finally:
        live.discard_recording()
        window.close()


def test_presentation_status_starts_off_and_does_not_toggle_on_click(app, settings):
    router = Router("test", Keyboard())
    window = dashboard.Dashboard(router, settings=settings)
    try:
        assert not router.keyboard.enabled
        assert window.presentation.text() == "Presentation mode · Off"
        QTest.mouseClick(window.presentation, Qt.MouseButton.LeftButton)
        assert not router.keyboard.enabled
        assert window.presentation.text() == "Presentation mode · Off"
    finally:
        window.close()


def test_tilt_trail_fades_and_clears_on_disconnect(app):
    now = [0.]
    view = dashboard.TiltView(clock=lambda: now[0])
    view.show()
    view.animation.stop()
    try:
        view.set_motion(.6, -.3, True)
        for _ in range(20):
            now[0] += .016
            view.animate()
        assert view.trail and view.position.x() > 0
        assert view.position == view.target
        assert all(now[0]-timestamp < .55 for _, timestamp in view.trail)
        for _ in range(120):
            now[0] += .016
            view.animate()
        assert not view.trail
        view.set_motion(-.6, 0, True)
        view.animate()
        assert view.trail
        view.set_motion(0, 0, False)
        assert not view.trail and view.target.isNull()
    finally:
        view.close()


def test_health_updates_without_recoloring_sidebar_or_showing_connection_badge(app, settings):
    now = [100.]
    router = Router("test", Keyboard())
    live = LiveMonitor("test", clock=lambda: now[0])
    window = dashboard.Dashboard(router, live, settings)
    window.show()
    app.processEvents()
    try:
        idle_color = window.prediction.palette().color(QPalette.ColorRole.WindowText)
        surface = window.sidebar.widget().palette().color(QPalette.ColorRole.Window)
        assert window.findChild(QLabel, "pill") is None
        assert not window.tilt.online
        window.transport_changed.emit("University-Gateway-Resident")
        router.connection(True)
        live.receive(telemetry())
        live.prediction, live.confidence, live.predicted_at = "Swipe right", .9, now[0]
        live.history.appendleft(dict(gesture="Swipe right", confidence=.9, time="12:00:00", received_at=now[0]))
        now[0] += .4
        window.refresh()
        assert window.tilt.online
        assert window.metrics["Telemetry"].text() == "Streaming"
        assert window.prediction.palette().color(QPalette.ColorRole.WindowText) != idle_color
        assert window.sidebar.widget().palette().color(QPalette.ColorRole.Window) == surface
        assert window.metrics["Sample rate"].property("accent") is True
        assert window.metrics["Last sample"].text() == "0.4s ago"
        now[0] += 2
        window.refresh()
        assert not window.tilt.online
        assert window.metrics["Telemetry"].text() == "No signal"
        assert window.prediction.palette().color(QPalette.ColorRole.WindowText) == idle_color
        assert window.sidebar.widget().palette().color(QPalette.ColorRole.Window) == surface
        assert window.metrics["Sample rate"].property("accent") is False
        assert window.metrics["Transport"].text() == "University-Gateway-Resident · Disconnected"
        window.transport_changed.emit("USB")
        now[0] += 30
        window.refresh()
        assert window.metrics["Transport"].text() == "University-Gateway-Resident · Disconnected"
        assert window.metrics["Last sample"].text() == "0.4s ago"
        assert window.metrics["Samples received"].text() == "3"
        live.receive(telemetry())
        window.refresh()
        assert window.metrics["Transport"].text() == "USB"
        assert window.metrics["Last sample"].text() == "0.0s ago"
        assert window.metrics["Samples received"].text() == "6"
    finally:
        window.close()


@pytest.mark.parametrize("transport", ["auto", "COM5", "tcp", "wifi-loss", "hotspot", "all-lost",
                                       "saved-usb", "switch-usb", "switch-auto"])
def test_main_starts_maximized_and_stops_listener(app, settings, monkeypatch, tmp_path, transport):
    monkeypatch.setattr(dashboard, "gettempdir", lambda: str(tmp_path))
    if transport in ("saved-usb", "switch-auto"):
        settings.setValue("usb_only", True)

    class Listener:
        def __init__(self, config, router, telemetry=None, disconnected=None):
            self.stop_event = threading.Event()
            self.closed = False
            self.router = router
            self.config = config
            self.host = config["bind"] if config else None
            self.telemetry = telemetry
            self.disconnected = disconnected
            assert callable(telemetry) and callable(disconnected)
            listeners.append(self)

        def run(self):
            tcp_starts.append(self.host)
            self.router.connection(True)
            if (transport in ("tcp", "wifi-loss", "switch-usb", "switch-auto")
                    or (transport == "hotspot" and self.config.get("wifi_profile"))):
                self.telemetry(telemetry(device_id=self.router.device_id))
            self.stop_event.wait()

        def close(self):
            self.closed = True
            self.stop_event.set()

    listeners = []
    serial_ports = []
    tcp_starts = []
    usb_starts = []
    wifi_requests = []

    class SerialListener(Listener):
        def __init__(self, port, router, monitor):
            serial_ports.append(port)
            super().__init__(None, router, monitor.receive, monitor.disconnected)

        def run(self, idle_timeout=None):
            usb_starts.append(all(listener.closed for listener in listeners[1:]))
            if transport in ("saved-usb", "switch-usb", "switch-auto"):
                self.router.connection(True)
                self.telemetry(telemetry(device_id=self.router.device_id))
            self.stop_event.wait()
            self.router.connection(False)
            self.disconnected()

    monkeypatch.setattr(dashboard, "TcpListener", Listener)
    monkeypatch.setattr(dashboard, "SerialListener", SerialListener)
    monkeypatch.setattr(dashboard, "QApplication", lambda args: app)
    monkeypatch.setattr(dashboard, "QSettings", lambda *args: settings)
    monkeypatch.setattr(dashboard, "WIFI_TIMEOUT", .15)
    monkeypatch.setattr(dashboard, "ALTERNATE_WIFI_TIMEOUT", .35)
    monkeypatch.setattr(dashboard, "WIFI_PROFILE_RETRY", .1)

    def request_wifi(command, **kwargs):
        wifi_requests.append(command[-1])
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(dashboard.subprocess, "run", request_wifi)
    path_exists = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda path: path.name != "config.json" and path_exists(path))
    monkeypatch.chdir(tmp_path)
    maximized = []
    wifi_ready_at = None
    expected = {"tcp": "Wi-Fi", "hotspot": "Test hotspot", "switch-auto": "Wi-Fi"}.get(transport, "USB")
    expects_wifi = transport in ("tcp", "hotspot", "switch-auto")
    switched = False

    def observe():
        nonlocal wifi_ready_at, switched
        window = next(widget for widget in app.topLevelWidgets() if widget.isVisible())
        if window.metrics["Telemetry"].text() == "Streaming" and wifi_ready_at is None:
            wifi_ready_at = time.monotonic()
        wifi_ready = wifi_ready_at is not None and time.monotonic() - wifi_ready_at > .25
        if transport in ("switch-usb", "switch-auto") and not switched:
            if window.metrics["Telemetry"].text() == "Streaming":
                index = int(transport == "switch-usb")
                window.transport_mode.setCurrentIndex(index)
                window.transport_mode.activated.emit(index)
                switched = True
            return
        if transport == "wifi-loss" and wifi_ready:
            listeners[1].disconnected()
        selected = window.metrics["Transport"].text() == expected
        if transport in ("saved-usb", "switch-usb", "switch-auto"):
            selected &= window.metrics["Telemetry"].text() == "Streaming"
        if transport == "wifi-loss":
            selected = bool(usb_starts) and window.metrics["Transport"].text() == "Wi-Fi · Disconnected"
        if selected and (not expects_wifi or wifi_ready):
            maximized.append(window.isMaximized() and not window.isFullScreen())
            app.quit()

    example = Path(dashboard.__file__).with_name("config.example.json")
    config = json.loads(example.read_text(encoding="utf-8"))
    config["fallback"] = {"bind": "192.0.2.2", "wifi_profile": "Test hotspot"}
    dual = tmp_path / "dual.json"
    dual.write_text(json.dumps(config), encoding="utf-8")
    args = {
        "auto": [],
        "COM5": ["--serial", "COM5"],
        "tcp": ["--config", str(example)],
        "wifi-loss": [],
        "hotspot": ["--config", str(dual)],
        "all-lost": ["--config", str(dual)],
        "saved-usb": [],
        "switch-usb": [],
        "switch-auto": [],
    }
    poll, watchdog = QTimer(), QTimer()
    poll.timeout.connect(observe)
    watchdog.timeout.connect(app.quit)
    poll.start(20)
    watchdog.start(4000)
    try:
        assert dashboard.main(args[transport]) == 0
    finally:
        poll.stop()
        watchdog.stop()
    assert maximized == [True]
    assert all(listener.closed for listener in listeners)
    assert tcp_starts == (["127.0.0.1", "192.0.2.2"] if transport in ("hotspot", "all-lost")
                             else [] if transport in ("COM5", "saved-usb") else ["127.0.0.1"])
    assert serial_ports == ["COM5" if transport == "COM5" else "auto"]
    assert usb_starts == ([] if expects_wifi and transport != "switch-auto" else [True])
    if transport in ("switch-usb", "switch-auto"):
        assert settings.value("usb_only", type=bool) == (transport == "switch-usb")
    if sys.platform == "win32" and transport in ("hotspot", "all-lost"):
        assert wifi_requests.count("name=Test hotspot") >= 2
    assert not listeners[0].router.keyboard.enabled
    for widget in app.topLevelWidgets():
        widget.close()


def test_repeated_wifi_outages_trigger_usb_fallback(monkeypatch):
    router = Router("test", Keyboard())
    tcp_stop = threading.Event()
    transports = []
    samples = iter((True, False, True, False))
    tcp = SimpleNamespace(router=router, run=tcp_stop.wait, close=tcp_stop.set)
    usb = SimpleNamespace(stop_event=threading.Event())
    def stream(idle_timeout):
        transports.append("streaming")
        usb.stop_event.set()
    usb.run = stream
    monitor = SimpleNamespace(snapshot=lambda: {"online": next(samples), "rate": 100, "nominal": 100},
                              disconnected=lambda: None)

    dashboard.run_with_usb_fallback([({}, tcp)], usb, monitor, transports.append)

    assert transports == ["Wi-Fi", "USB", "streaming"]


def test_deployment_wifi_timeout_is_shared_across_profiles(monkeypatch):
    router = Router("test", Keyboard())
    tcp_stop = threading.Event()
    tcp = SimpleNamespace(router=router, run=tcp_stop.wait, close=tcp_stop.set)
    monitor = SimpleNamespace(snapshot=lambda: {"online": False}, disconnected=lambda: None)
    clock = 0.
    stopped = threading.Event()
    transports = []

    def wait(seconds):
        nonlocal clock
        clock = round(clock + seconds, 6)
        return stopped.is_set()

    usb = SimpleNamespace(stop_event=SimpleNamespace(is_set=stopped.is_set, wait=wait),
                          run=lambda idle_timeout: stopped.set())
    monkeypatch.setattr(dashboard, "time", SimpleNamespace(monotonic=lambda: clock))

    dashboard.run_with_usb_fallback([({"network_name": "Primary"}, tcp), ({"network_name": "Alternate"}, tcp)],
                                    usb, monitor, lambda name: transports.append((name, clock)), wifi_timeout=3)

    assert transports == [("Primary", 0.), ("USB", 3.)]
    assert tcp_stop.is_set() and stopped.is_set()


@pytest.mark.parametrize("alternate", [
    {"network_name": "Hotspot", "wifi_profile": "Saved hotspot"},
    {"wifi_profile": "Saved hotspot"},
    {"network_name": "Hotspot"},
])
def test_wifi_matches_ssid_and_supports_fallback_profile_overrides(monkeypatch, alternate):
    def connection(ssid, profile):
        return f"    Name : Wi-Fi\n    SSID : {ssid}\n    Profile : {profile}\n"

    interface = SimpleNamespace(stdout=connection("Campus", "Saved campus"))
    monkeypatch.setattr(wifi_network, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(wifi_network, "subprocess", SimpleNamespace(
        run=lambda *args, **kwargs: interface, CREATE_NO_WINDOW=0, TimeoutExpired=subprocess.TimeoutExpired))
    monkeypatch.setattr("psutil.net_if_addrs", lambda: {
        "Wi-Fi": [SimpleNamespace(family=socket.AF_INET, address="192.0.2.40", netmask="255.255.255.0")],
    })
    monkeypatch.setattr(dashboard, "TcpListener", lambda *args, **kwargs: None)
    config = {"wifi_interface": "Wi-Fi", "network_name": "Campus",
              "wifi_profile": "Saved campus", "fallback": alternate}
    monitor = LiveMonitor("test")
    (primary, _), (fallback, _) = dashboard.wireless_listeners(config, None, monitor)
    endpoint = ("192.0.2.40", "192.0.2.255")
    assert wifi_network.wifi_endpoint(primary) == endpoint
    assert wifi_network.wifi_endpoint(fallback) is None
    interface.stdout = connection("Hotspot", "Saved hotspot")
    assert wifi_network.wifi_endpoint(primary) is None
    assert wifi_network.wifi_endpoint(fallback) == endpoint
    if "wifi_profile" not in alternate:
        assert "wifi_profile" not in fallback


def test_wireless_prefers_the_already_connected_network(monkeypatch):
    router = Router("test", Keyboard())
    usb = SimpleNamespace(stop_event=threading.Event())
    routes = []
    networks = []
    for name in ("Hotspot", "University Gateway"):
        config = dict(network_name=name, wifi_interface="Wi-Fi")
        listener = SimpleNamespace(router=router, run=usb.stop_event.set, close=lambda: None)
        networks.append((config, listener))
    monkeypatch.setattr(dashboard, "wifi_endpoint", lambda cfg: (
        ("192.0.2.2", "192.0.2.255") if cfg["network_name"] == "University Gateway" else None))
    monitor = SimpleNamespace(disconnected=lambda: None)

    dashboard.try_wireless(networks, usb, monitor, routes.append)

    assert routes == ["University Gateway"]


@pytest.mark.parametrize("local_inference", [False, True])
def test_status_only_keeps_wifi_for_firmware_inference(monkeypatch, local_inference):
    router = Router("test", Keyboard())
    router.local_inference = local_inference
    router.connection(True)
    base = dict(v=1, device_id="test", boot_id="boot", online=True, armed=False, seq=0)
    router.receive("status", base)
    pulse = router.pulse()
    router.receive("status", dict(base, session=pulse["session"], lease=pulse["lease"]))
    monitor = LiveMonitor("test")
    tcp_stop = threading.Event()
    tcp = SimpleNamespace(router=router, run=tcp_stop.wait, close=tcp_stop.set)
    usb = SimpleNamespace(stop_event=threading.Event())
    monkeypatch.setattr(dashboard, "WIFI_TIMEOUT", .05)
    worker = threading.Thread(target=dashboard.try_wireless, args=([({}, tcp)], usb, monitor, lambda _: None))
    worker.start()
    try:
        worker.join(.35)
        assert worker.is_alive() is not local_inference
    finally:
        usb.stop_event.set()
        worker.join()


def test_controller_lock_is_exclusive_and_reusable(monkeypatch, tmp_path):
    monkeypatch.setattr(dashboard, "gettempdir", lambda: str(tmp_path))
    lock = dashboard.lock_controller("controller")
    try:
        with pytest.raises(RuntimeError, match="already running for controller"):
            dashboard.lock_controller("controller")
        another = dashboard.lock_controller("another-controller")
        another.unlock()
    finally:
        lock.unlock()
    reopened = dashboard.lock_controller("controller")
    reopened.unlock()


def test_unavailable_usb_returns_to_wireless(monkeypatch):
    router = Router("test", Keyboard())
    monitor = LiveMonitor("test")
    usb = SimpleNamespace(stop_event=threading.Event())
    routes = []
    listener = SimpleNamespace(router=router)
    replacement = SimpleNamespace(router=router)
    monkeypatch.setattr(dashboard, "TcpListener", lambda *args, **kwargs: replacement)
    monkeypatch.setattr(dashboard, "try_wireless", lambda networks, *_: routes.append(networks[0][1]))

    def serial_attempt(idle_timeout):
        assert idle_timeout == dashboard.USB_RETRY_TIMEOUT
        if len(routes) == 2:
            usb.stop_event.set()

    usb.run = serial_attempt
    dashboard.run_with_usb_fallback([({}, listener)], usb, monitor, lambda label: None)
    assert routes == [listener, replacement]


@pytest.mark.parametrize("module", [False, True])
def test_launch_help(module):
    root = Path(__file__).resolve().parents[1]
    command = ["-m", "monitoring.dashboard"] if module else ["dashboard.py"]
    result = subprocess.run([sys.executable, *command, "--help"],
                            cwd=root if module else root/"monitoring",
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert "--config" in result.stdout and "--user" in result.stdout and "--enable-keyboard" not in result.stdout


def test_bad_config_exits_before_opening_window(tmp_path, capsys, settings, monkeypatch):
    monkeypatch.setattr(dashboard, "QSettings", lambda *args: settings)
    config = tmp_path/"bad.json"
    config.write_text('{"device_id":"test","bind":"0.0.0.0"}')
    with pytest.raises(SystemExit) as error:
        dashboard.main(["--config", str(config)])
    assert error.value.code == 2
    assert "bind must be" in capsys.readouterr().err


def test_ball_reads_latest_pose_without_waiting_for_health_refresh(app, settings):
    router = Router("test", Keyboard())
    router.connection(True)
    now = [100.]
    live = LiveMonitor("test", clock=lambda: now[0])
    window = dashboard.Dashboard(router, live, settings)
    window.timer.stop()
    try:
        live.receive(telemetry())
        live.receive(telemetry([[t, 0, 2, 9.81, 0, 0, 0] for t in (.03, .04, .05)]))
        window.tilt.animate()
        assert window.tilt.position.x() > 0
        assert window.tilt.position.x() == pytest.approx(live.motion_pose()[0])
        assert window.tilt.online
        assert window.metrics["Telemetry"].text() == "No signal"
        now[0] += 2
        window.tilt.animate()
        assert not window.tilt.online and window.tilt.position.isNull()
        assert not window.tilt.trail
    finally:
        window.close()


def test_model_loading_leaves_ui_responsive(app, settings, monkeypatch, tmp_path):
    router = Router("test", Keyboard())
    router.connection(True)
    live = LiveMonitor("test")
    window = dashboard.Dashboard(router, live, settings)
    wait_until(app, lambda: not window._jobs)
    window.collection_mode.setCurrentIndex(1)
    started, release = threading.Event(), threading.Event()
    path = tmp_path/"fixture.pkl"

    def read(path, *, approved_digest):
        assert approved_digest == "approved"
        started.set()
        assert release.wait(3)
        return Path(path), dict(model=object(), synthetic=True), .85

    monkeypatch.setattr(live, "read_model", read)
    try:
        settings.setValue("model", str(path))
        settings.setValue("model_sha256", "approved")
        window.models.addItem("Fixture", str(path))
        window.models.setCurrentIndex(window.models.findData(str(path)))
        assert not started.is_set()
        window.load_model.click()
        assert started.wait(2)
        assert window.model_info.text() == "Loading model…"
        assert not window.models.isEnabled() and not window.threshold.isEnabled()
        live.receive(telemetry())
        live.receive(telemetry([[t, 0, 2, 9.81, 0, 0, 0] for t in (.03, .04, .05)]))
        window.tilt.animate()
        assert window.tilt.position.x() > 0
        assert window.tilt.position.x() == pytest.approx(live.motion_pose()[0])
        app.processEvents()
    finally:
        release.set()
        wait_until(app, lambda: "model" not in window._jobs)
        window.close()
    assert live.model is None  # Closing invalidates in-flight inference.
    assert window.threshold.value() == .4 and live.default_threshold == .85
    assert window.models.isEnabled()


def test_load_model_and_present_without_recording_session(app, settings, monkeypatch, tmp_path):
    now = [100.]
    live = LiveMonitor("test", clock=lambda: now[0])
    router = Router("test", Keyboard(), clock=lambda: now[0])
    router.connection(True)
    keys = []
    monkeypatch.setattr(router.keyboard, "press", lambda key: keys.append(key) or "executed")
    swipe, twist = [.01, .01, .97, .01], [.01, .01, .01, .97]
    predictions = iter([swipe, twist, swipe, swipe, twist, swipe, twist])
    model = SimpleNamespace(classes_=[0, 1, 2, 3], predict_proba=lambda _: [next(predictions)])
    path = tmp_path / "deployment.pkl"
    monkeypatch.setattr(live, "read_model", lambda *args, **kwargs: (path, {"model": model}, .75))
    window = dashboard.Dashboard(router, live, settings)

    def gesture(start, count=160, onset=50):
        now[0] += .25
        rows = [[(start+i)/100, 0., 0., 9.81, 2. if onset <= i < onset+15 else 0., 0., 0.]
                for i in range(count)]
        live.receive(telemetry(rows))
        wait_until(app, lambda: live.snapshot()["predicted_at"] == now[0])
        window.refresh()

    try:
        wait_until(app, lambda: not window._jobs)
        window.models.addItem("Deployment model", str(path))
        window.models.setCurrentIndex(window.models.findData(str(path)))
        assert live.model is None
        window.load_model.click()
        wait_until(app, lambda: live.model is model)
        gesture(0)
        assert window.prediction.text() == "Swipe right" and not keys and not window.presentation_mode.enabled
        assert "Swipe right" in window.history.text()
        assert window.active_session is None and live.recording is None
        now[0] += 1.1
        live.receive(telemetry([[(160+i)/100, 0., 0., 9.81, 0., 0., 0.] for i in range(3)]))
        now[0] += 1.1
        live.receive(telemetry([[(163+i)/100, 0., 0., 9.81, 0., 0., 0.] for i in range(3)]))
        window.refresh()
        assert live.snapshot()["prediction"] == "Idle"
        assert window.prediction.text() == "Idle"
        assert "Swipe right" in window.history.text()

        gesture(166)
        assert window.presentation_mode.enabled and router.local_armed and not keys
        gesture(326, count=95)
        assert keys == ["Right"]
        assert live.segmenter.state == "idle"
        window.refresh()
        assert keys == ["Right"]
        gesture(421, onset=6)
        assert keys == ["Right", "Right"]

        gesture(581)
        assert not window.presentation_mode.enabled and not router.local_armed
        gesture(741)
        assert window.prediction.text() == "Swipe right" and keys == ["Right", "Right"]
        gesture(901)
        assert window.presentation_mode.enabled

        live.disconnected()
        window.refresh()
        assert window.presentation_mode.enabled and not router.keyboard.enabled
        live.receive(telemetry([[i/100, 0., 0., 9.81, 0., 0., 0.] for i in range(1061, 1064)]))
        window.refresh()
        assert window.presentation_mode.enabled and router.keyboard.enabled
        live.disconnected()
        window.refresh()
        now[0] += 60.
        window.refresh()
        assert not window.presentation_mode.enabled
        assert not router.keyboard.enabled and not router.local_armed
    finally:
        window.close()


def test_firmware_gestures_preview_and_toggle_presentation(app, settings, monkeypatch):
    clock = [100.]
    live = LiveMonitor("test", clock=lambda: clock[0])
    router = Router("test", Keyboard(), clock=lambda: clock[0])
    router.connection(True)
    keys = []
    monkeypatch.setattr(router.keyboard, "press", lambda key: (
        keys.append(key) or "executed" if router.keyboard.enabled else "dry-run"))
    window = dashboard.Dashboard(router, live, settings)
    identity = dict(v=1, device_id="test", boot_id="boot")
    assert router.receive("status", identity) == "handshake"
    pulse = router.pulse()
    identity.update(session=pulse["session"], lease=pulse["lease"])
    assert router.receive("status", dict(identity, seq=0, armed=False, online=True)) == "status"

    def gesture(seq, label, armed):
        clock[0] += .1
        router.receive("events", dict(identity, seq=seq, gesture=label, armed=armed))
        window.refresh()

    try:
        gesture(1, "other", False)
        assert window.prediction.text() == "Unrecognized" and not keys
        gesture(2, "swipe_left", False)
        assert window.prediction.text() == "Swipe left" and not keys
        assert not window.presentation_mode.enabled
        gesture(3, "twist", True)
        assert window.presentation_mode.enabled and router.session == pulse["session"]
        gesture(4, "swipe_right", True)
        assert window.prediction.text() == "Swipe right" and keys == ["Right"]
        gesture(5, "twist", False)
        assert not window.presentation_mode.enabled and not router.keyboard.enabled
        gesture(6, "swipe_left", False)
        assert window.prediction.text() == "Swipe left" and keys == ["Right"]
        live.model = SimpleNamespace()
        gesture(7, "swipe_right", False)
        gesture(8, "other", False)
        assert window.prediction.text() == "Swipe right" and keys == ["Right"]
        assert window.metrics["Confidence"].text() == "—"
        assert "Swipe right     Controller" in window.history.text()
    finally:
        window.close()


def test_changed_model_requires_approval_before_deserialization(app, settings, monkeypatch, tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    path = models / "fixture.pkl"
    path.write_bytes(b"replacement")
    settings.setValue("model", str(path))
    settings.setValue("model_sha256", sha256(b"previous").hexdigest())
    monkeypatch.setattr(dashboard, "ROOT", tmp_path)
    live = LiveMonitor("test")
    read_model = live.read_model
    monkeypatch.setattr(live, "read_model", lambda path, **kw: read_model(path, models, **kw))
    decoded = []

    def decode(payload):
        decoded.append(payload)
        return dict(model=SimpleNamespace(n_features_in_=55, classes_=[0, 1, 2, 3]),
                    feature_version=1, threshold=.85)

    monkeypatch.setattr("monitoring.live.pickle.loads", decode)
    window = dashboard.Dashboard(Router("test", Keyboard()), live, settings)
    try:
        wait_until(app, lambda: not window._jobs)
        assert not decoded and "approve" in window.model_info.text()

        def ask(*args):
            path.write_bytes(b"changed during approval")
            monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
            return QMessageBox.StandardButton.Yes

        monkeypatch.setattr(QMessageBox, "question", ask)
        window.models.setCurrentIndex(1)
        window.load_model.click()
        wait_until(app, lambda: not window._jobs)
        assert not decoded
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
        window.models.setCurrentIndex(1)
        window.load_model.click()
        wait_until(app, lambda: not window._jobs)
        assert decoded == [b"changed during approval"]
        assert settings.value("model_sha256") == sha256(decoded[0]).hexdigest()
        assert window.threshold.value() == .85
    finally:
        window.close()


def test_failed_async_save_keeps_take_and_cancels_deferred_close(app, settings, monkeypatch):
    router = Router("test", Keyboard())
    router.connection(True)
    live = LiveMonitor("test")
    live.receive(telemetry())
    live.model = SimpleNamespace()
    live.start_recording("one", "day1", 1)
    live.receive(telemetry([[t, 0, 0, 9.81, 0, 0, 0] for t in (.03, .04, .05)]))
    live.stop_recording()
    monkeypatch.setattr(live, "analyze_hard_example", lambda: 2)
    window = dashboard.Dashboard(router, live, settings)
    window.collection_mode.setCurrentIndex(1)
    started, release = threading.Event(), threading.Event()

    def fail(**kwargs):
        started.set()
        assert release.wait(3)
        raise OSError("disk full")

    monkeypatch.setattr(live, "save_hard_example", fail)
    window.show()
    try:
        wait_until(app, lambda: window.save.isEnabled())
        window.save_recording()
        assert started.wait(2)
        assert not window.save.isEnabled() and not window.discard.isEnabled()
        assert not window.close()
        assert window._close_after_save
        release.set()
        wait_until(app, lambda: "save" not in window._jobs)
        assert "disk full" in window.error.text()
        assert live.recording is not None and window.isVisible()
        assert not window._close_after_save and window.save.isEnabled()
    finally:
        release.set()
        live.discard_recording()
        window.close()


@pytest.mark.parametrize("loss", ["timeout", "restart", "transport"])
def test_firmware_presentation_mode_survives_device_loss_and_fast_reconnect(app, settings, loss):
    now = [100.]
    router = Router("test", Keyboard(), clock=lambda: now[0])
    window = dashboard.Dashboard(router, settings=settings)
    try:
        router.connection(True)
        base = dict(v=1, device_id="test", boot_id="boot", armed=False, seq=0, online=True)
        assert router.receive("status", base) == "handshake"
        def handshake():
            pulse = router.pulse()
            message = dict(base, session=pulse["session"], lease=pulse["lease"])
            assert router.receive("status", message) == "status"
        handshake()
        pulse = router.pulse()
        assert router.receive("events", dict(base, session=pulse["session"], lease=pulse["lease"],
                                             seq=1, armed=True, gesture="twist")) == "mode-change"
        window.refresh()
        assert window.presentation_mode.enabled and router.keyboard.enabled
        if loss == "timeout":
            now[0] += 2
            router.pulse()
        elif loss == "restart":
            base["boot_id"] = "reboot"
            assert router.receive("status", base) == "handshake"
        else:
            router.connection(False)
            router.connection(True)
        window.refresh()
        assert window.presentation_mode.enabled
        assert not router.keyboard.enabled
        handshake()
        window.refresh()
        assert window.presentation_mode.enabled and router.keyboard.enabled
        pulse = router.pulse()
        assert pulse["command"]["armed"]
        assert router.receive("status", dict(base, session=pulse["session"], lease=pulse["lease"], seq=1,
                                             armed=True, command_id=pulse["command"]["id"])) == "status"
        window.refresh()
        assert router.armed and router.pending is None
    finally:
        window.close()


@pytest.mark.parametrize("disarm", ["overwritten-twist", "lost-twist", "fast-reconnect", "key-error"])
def test_firmware_presentation_stays_disarmed(app, settings, monkeypatch, disarm):
    router = Router("test", Keyboard(), clock=lambda: 100.)
    window = dashboard.Dashboard(router, settings=settings)
    try:
        router.connection(True)
        base = dict(v=1, device_id="test", boot_id="boot", online=True, armed=False)
        assert router.receive("status", base) == "handshake"

        def send(kind, seq, **fields):
            pulse = router.pulse()
            return router.receive(kind, {**base, "session": pulse["session"], "lease": pulse["lease"],
                                         "seq": seq, **fields})

        assert send("status", 0) == "status"
        send("events", 1, gesture="twist", armed=True)
        window.refresh()
        assert window.presentation_mode.enabled
        if disarm == "overwritten-twist":
            send("events", 2, gesture="twist")
            send("events", 3, gesture="other")
        elif disarm in ("lost-twist", "fast-reconnect"):
            send("status", 3)
            if disarm == "fast-reconnect":
                router.connection(False)
                router.connection(True)
                assert send("status", 4) == "status"
        else:
            def fail(key):
                raise OSError("test input failure")
            monkeypatch.setattr(router.keyboard, "press", fail)
            assert send("events", 2, gesture="swipe_right", armed=True) == "input-error"
            assert send("status", 3) == "status"
        window.refresh()
        assert not window.presentation_mode.enabled and not router.keyboard.enabled
        assert router.pulse()["command"] is None
        if disarm == "key-error":
            assert "Could not send a presentation key" in window.error.text()
    finally:
        window.close()
# Generated by Codex

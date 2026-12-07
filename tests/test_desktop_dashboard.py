"""Native studio checks. No real keyboard events or hardware are used."""
import json
from hashlib import sha256
import os
from pathlib import Path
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
from monitoring import dashboard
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
        assert window.metrics["MQTT Broker"].text() == "Offline"
        assert not window.record.isEnabled() and not window.save.isEnabled()
        assert window.stop.isHidden() and window.save.isHidden() and window.discard.isHidden()
        router.connection(False, error="MQTT worker stopped: startup failed")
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


def test_presentation_toggle_starts_off_and_resets_session(app, settings):
    router = Router("test", Keyboard())
    window = dashboard.Dashboard(router, settings=settings)
    try:
        assert not router.keyboard.enabled
        router.connection(True)
        old_session = router.session
        window.refresh()
        window.presentation.setChecked(True)
        assert router.keyboard.enabled and router.session != old_session
        assert not router.armed
        window.presentation.setChecked(False)
        assert not router.keyboard.enabled
        window.presentation.setChecked(True)
        router.connection(False)
        window.refresh()
        assert not router.keyboard.enabled and not window.presentation.isChecked()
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


def test_gray_off_orange_on_resets_after_timeout(app, settings):
    now = [100.]
    router = Router("test", Keyboard())
    live = LiveMonitor("test", clock=lambda: now[0])
    window = dashboard.Dashboard(router, live, settings)
    window.show()
    app.processEvents()
    try:
        idle_color = window.prediction.palette().color(QPalette.ColorRole.WindowText)
        off_surface = window.sidebar.widget().palette().color(QPalette.ColorRole.Window)
        assert window.sidebar.property("powered") is False
        assert not window.tilt.online
        router.connection(True)
        live.receive(telemetry())
        live.prediction, live.confidence, live.predicted_at = "Swipe right", .9, now[0]
        live.history.appendleft(dict(gesture="Swipe right", confidence=.9, time="12:00:00"))
        window.refresh()
        assert window.sidebar.property("powered") is True and window.tilt.online
        assert window.signal.property("live") is True
        assert window.prediction.palette().color(QPalette.ColorRole.WindowText) != idle_color
        assert window.sidebar.widget().palette().color(QPalette.ColorRole.Window) != off_surface
        assert window.metrics["Sample rate"].property("accent") is True
        now[0] += 2
        window.refresh()
        assert window.sidebar.property("powered") is False and not window.tilt.online
        assert window.signal.property("live") is False
        assert window.prediction.palette().color(QPalette.ColorRole.WindowText) == idle_color
        assert window.sidebar.widget().palette().color(QPalette.ColorRole.Window) == off_surface
        assert window.metrics["Sample rate"].property("accent") is False
    finally:
        window.close()


def test_main_starts_maximized_and_stops_listener(app, settings, monkeypatch, tmp_path):
    class Listener:
        def __init__(self, config, router, telemetry=None, disconnected=None):
            self.stop_event = threading.Event()
            self.closed = False
            self.router = router
            assert callable(telemetry) and callable(disconnected)
            listeners.append(self)

        def run(self):
            self.stop_event.wait()

        def close(self):
            self.closed = True
            self.stop_event.set()

    listeners = []
    broker_starts = []

    def run_with_broker(config, listener):
        broker_starts.append(config["broker"])
        listener.run()

    monkeypatch.setattr(dashboard, "run_with_broker", run_with_broker)
    monkeypatch.setattr(dashboard, "Listener", Listener)
    monkeypatch.setattr(dashboard, "QApplication", lambda args: app)
    monkeypatch.setattr(dashboard, "QSettings", lambda *args: settings)
    monkeypatch.chdir(tmp_path)
    maximized = []

    def exit_app():
        maximized.append(any(widget.isMaximized() and not widget.isFullScreen()
                             for widget in app.topLevelWidgets()))
        app.quit()

    QTimer.singleShot(50, exit_app)
    assert dashboard.main([]) == 0
    assert maximized == [True] and listeners[0].closed
    assert broker_starts == ["127.0.0.1"]
    assert not listeners[0].router.keyboard.enabled
    for widget in app.topLevelWidgets():
        widget.close()


@pytest.mark.parametrize("module", [False, True])
def test_launch_help(module):
    root = Path(__file__).resolve().parents[1]
    command = ["-m", "monitoring.dashboard"] if module else ["dashboard.py"]
    result = subprocess.run([sys.executable, *command, "--help"],
                            cwd=root if module else root/"monitoring",
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert "--config" in result.stdout and "--user" in result.stdout and "--enable-keyboard" not in result.stdout


def test_bad_config_exits_before_opening_window(tmp_path, capsys):
    config = tmp_path/"bad.json"
    config.write_text('{"device_id":"test"}')
    with pytest.raises(SystemExit) as error:
        dashboard.main(["--config", str(config)])
    assert error.value.code == 2
    assert "broker must be" in capsys.readouterr().err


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
    assert window.threshold.value() == .75 and live.default_threshold == .85
    assert window.models.isEnabled()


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
        wait_until(app, lambda: not window._jobs)
        assert not decoded
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
        window.models.setCurrentIndex(1)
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
# Generated by Codex


@pytest.mark.parametrize("loss", ["timeout", "restart", "broker"])
def test_presentation_stays_off_after_device_loss_and_fast_reconnect(app, settings, loss):
    now = [100.]
    router = Router("test", Keyboard(), clock=lambda: now[0])
    window = dashboard.Dashboard(router, settings=settings)
    try:
        router.connection(True)
        window.presentation.setChecked(True)
        base = dict(v=1, device_id="test", boot_id="boot", armed=False, seq=0, online=True)
        assert router.receive("status", base) == "handshake"
        window.refresh()
        assert window.presentation.isChecked() and router.keyboard.enabled
        def handshake():
            pulse = router.pulse()
            message = dict(base, session=pulse["session"], lease=pulse["lease"])
            assert router.receive("status", message) == "status"
        handshake()
        if loss == "timeout":
            now[0] += 2
            router.pulse()
        elif loss == "restart":
            base["boot_id"] = "reboot"
            assert router.receive("status", base) == "handshake"
        else:
            router.connection(False)
            router.connection(True)
        assert not router.keyboard.enabled
        handshake()
        window.refresh()
        assert not window.presentation.isChecked() and not router.keyboard.enabled
        window.presentation.setChecked(True)
        window.refresh()
        assert window.presentation.isChecked() and router.keyboard.enabled
    finally:
        window.close()

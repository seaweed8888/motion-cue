from PySide6.QtWidgets import QApplication

from main import Deployment
from monitoring.event_router import Router
from monitoring.keyboard_output import Keyboard
from monitoring.live import LiveMonitor
from monitoring.six_seven import SixSevenOverlay


def test_deployment_reports_gestures_and_arms_keys(monkeypatch):
    monkeypatch.setattr("main.sys.platform", "win32")
    monkeypatch.setattr("main.time.strftime", lambda _: "2026-12-06 22:15:00")
    now = [100.]
    clock = lambda: now[0]
    live = LiveMonitor("test", clock=clock)
    keyboard = Keyboard()
    keys, reports, flashes = [], [], []
    monkeypatch.setattr(keyboard, "press", lambda key: keys.append(key) or "executed")
    router = Router("test", keyboard, clock=clock)
    deployment = Deployment(router, live, lambda: flashes.append("67"), reports.append)
    deployment.set_transport("University-Gateway-Resident")
    identity = dict(v=1, device_id="test", boot_id="boot", online=True, armed=False)

    def connect():
        router.connection(True)
        router.receive("status", identity)
        pulse = router.pulse()
        router.receive("status", dict(identity, session=pulse["session"], lease=pulse["lease"], seq=0))

    def resume_telemetry():
        live.connected = True
        live.last_seen = clock()
        deployment.poll()

    def detect(label):
        now[0] += .1
        live.last_seen = live.predicted_at = clock()
        live.prediction = label
        deployment.poll()
        deployment.poll()

    connect()
    deployment.poll()
    assert reports == []
    resume_telemetry()
    detect("Swipe right")
    detect("67")
    detect("Twist")
    detect("Swipe left")
    detect("Twist")
    detect("Swipe right")
    detect("Other")
    detect("Twist")
    router.connection(False)
    live.disconnected()
    deployment.set_transport("USB")
    deployment.poll()
    assert deployment.presentation_mode.enabled and not keyboard.enabled
    detect("Swipe right")
    assert keys == ["Left"]
    connect()
    resume_telemetry()
    assert deployment.presentation_mode.enabled and keyboard.enabled
    detect("Swipe left")
    live.disconnected()
    deployment.poll()
    assert deployment.presentation_mode.enabled and not keyboard.enabled
    resume_telemetry()
    assert keys == ["Left", "Left"]
    detect("Twist")
    assert not deployment.presentation_mode.enabled and not keyboard.enabled
    detect("Twist")
    router.connection(False)
    live.disconnected()
    deployment.poll()
    now[0] += 59.
    deployment.poll()
    assert deployment.presentation_mode.enabled
    now[0] += 1.1
    deployment.poll()
    assert not deployment.presentation_mode.enabled and not keyboard.enabled

    assert keys == ["Left", "Left"]
    assert flashes == ["67"]
    assert reports == [
        "Connected | Live telemetry | Presentation mode off | University-Gateway-Resident",
        "Swipe right | Presentation mode off | University-Gateway-Resident",
        "67 | Presentation mode off | University-Gateway-Resident",
        "Twist | Presentation mode on | University-Gateway-Resident",
        "Swipe left | Presentation mode on | University-Gateway-Resident",
        "Twist | Presentation mode off | University-Gateway-Resident",
        "Swipe right | Presentation mode off | University-Gateway-Resident",
        "Other | Presentation mode off | University-Gateway-Resident",
        "Twist | Presentation mode on | University-Gateway-Resident",
        "2026-12-06 22:15:00 | Disconnected | Waiting for connection | Presentation mode on | University-Gateway-Resident",
        "Connected | Live telemetry | Presentation mode on | USB",
        "Swipe left | Presentation mode on | USB",
        "2026-12-06 22:15:00 | Disconnected | Waiting for connection | Presentation mode on | USB",
        "Connected | Live telemetry | Presentation mode on | USB",
        "Twist | Presentation mode off | USB",
        "Twist | Presentation mode on | USB",
        "2026-12-06 22:15:00 | Disconnected | Waiting for connection | Presentation mode on | USB",
        "Controller offline for 60 seconds | Presentation mode off | USB",
    ]

    connect()
    resume_telemetry()
    detect("Twist")
    assert deployment.presentation_mode.enabled

    def fail(key):
        raise OSError("test input failure")

    with monkeypatch.context() as failure:
        failure.setattr(keyboard, "press", fail)
        detect("Swipe right")
    assert reports[-2:] == [
        "Swipe right | Presentation mode off | Could not send a key | USB",
        "2026-12-06 22:15:00 | Disconnected | Waiting for connection | Presentation mode off | USB",
    ]
    connect()
    resume_telemetry()
    detect("Swipe right")
    assert not deployment.presentation_mode.enabled and not keyboard.enabled
    assert keys == ["Left", "Left"]


def test_overlay_flashes_without_a_dashboard(monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtCore import QRect
    from monitoring import six_seven
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 1920, 1080))
    monkeypatch.setattr(six_seven, "QGuiApplication", SimpleNamespace(screenAt=lambda _: screen))
    overlay = SixSevenOverlay()
    try:
        assert not overlay.isVisible()
        overlay.flash()
        assert overlay.isVisible() and not overlay.pixmap().isNull()
        assert overlay.parentWidget() is None
        target = overlay.source.size() * (8 * .85)
        assert abs(overlay.pixmap().width() - target.width()) <= 1
        assert abs(overlay.pixmap().height() - target.height()) <= 1
        assert screen.availableGeometry().contains(overlay.geometry())
        overlay.animation.setCurrentTime(overlay.animation.duration())
        app.processEvents()
        assert not overlay.isVisible()
    finally:
        overlay.close()
# Generated by Codex

import os
import pickle
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
from monitoring.dashboard import Dashboard
from monitoring.event_router import Router
from monitoring.live import LiveMonitor, gesture_scores
from tests.test_event_routing import Keyboard
from tests.test_live import telemetry
from training.export_model import export
from sklearn.ensemble import RandomForestClassifier


def test_five_class_model_scores_and_export(tmp_path):
    model = RandomForestClassifier(n_estimators=2, random_state=0).fit(
        np.repeat(np.arange(5), 55).reshape(5, 55), np.arange(5))
    artifact = dict(model=model, feature_version=1, threshold=.75, synthetic=True)
    header = tmp_path / "gesture_model.h"
    export(artifact, header)
    assert "#define MOTIONCUE_CLASS_COUNT 5" in header.read_text()
    path = tmp_path / "five.pkl"
    path.write_bytes(pickle.dumps(artifact))
    live = LiveMonitor("test")
    live.load_model(path, model_dir=tmp_path)
    assert list(live.model.classes_) == [0, 1, 2, 3, 4]
    window = np.zeros((128, 7))
    window[:, 0] = np.arange(128) / 100
    assert gesture_scores(model, window).shape == (5,)


def test_detection_flashes_once_shakes_and_cleans_up(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from monitoring import six_seven
    from PySide6.QtCore import QSettings
    monkeypatch.setattr(six_seven, "sys", SimpleNamespace(platform="test"))
    app = QApplication.instance() or QApplication([])
    router = Router("test", Keyboard())
    router.connection(True)
    live = LiveMonitor("test", clock=lambda: 100.)
    live.receive(telemetry())
    window = Dashboard(router, monitor=live, settings=QSettings(str(tmp_path / "studio.ini"), QSettings.Format.IniFormat))
    try:
        assert window.record_label.findData(4) >= 0
        live.prediction, live.confidence, live.predicted_at = "67", .99, 100.
        window.refresh()
        overlay = window.six_seven
        assert overlay.isVisible() and not overlay.pixmap().isNull()
        assert overlay.pixmap().width() > overlay.source.width()
        assert window.screen().availableGeometry().contains(overlay.geometry())
        frames = []
        for time_ms, displacement in ((50, 43.2), (150, -43.2)):
            overlay.animation.setCurrentTime(time_ms)
            assert np.isclose(overlay.animation.currentValue(), displacement)
            image = overlay.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            pixels = np.frombuffer(image.bits(), dtype=np.uint8).reshape(image.height(), image.width(), 4)
            halves = np.split(pixels, [image.width() // 2], axis=1)
            frames.append([np.where(half[:, :, 3] > 0)[0].min() for half in halves])
        assert frames[0][0] - frames[1][0] == 86
        assert frames[0][1] - frames[1][1] == -86
        overlay.animation.setCurrentTime(200)
        window.refresh()
        assert overlay.animation.currentTime() == 200
        overlay.animation.setCurrentTime(800)
        assert not overlay.isVisible()
        live.predicted_at = 100.1
        window.refresh()
        assert overlay.isVisible()
        def disable_animation(action, parameter, value, flags):
            value._obj.value = 0
        monkeypatch.setattr(six_seven, "sys", SimpleNamespace(platform="win32"))
        monkeypatch.setattr(six_seven.ctypes, "windll", SimpleNamespace(
            user32=SimpleNamespace(SystemParametersInfoW=disable_animation)), raising=False)
        overlay.flash()
        for time_ms in (50, 150):
            overlay.animation.setCurrentTime(time_ms)
            assert overlay.animation.currentValue() == 0
            assert overlay.isVisible()
    finally:
        window.close()
        app.processEvents()
    assert not overlay.isVisible()

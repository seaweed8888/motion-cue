"""Native local IMU/model studio: python monitoring/dashboard.py."""
import argparse
from collections import deque
from getpass import getuser
from hashlib import sha256
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import gettempdir
import threading
import time

from PySide6.QtCore import QLockFile, QPointF, QRectF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient, QShortcut
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from monitoring.six_seven import SixSevenOverlay
from monitoring.event_router import PresentationMode, Router
from monitoring.keyboard_output import Keyboard
from monitoring.wifi_network import has_local_address, wifi_endpoint
from monitoring.live import FEATURE_VERSION, LABELS, ROOT, LiveMonitor, ModelApprovalRequired, saved_episodes
from monitoring.tcp_listener import TcpListener
from monitoring.serial_listener import SerialListener
from training.preprocess import DEFAULT_ACCELERATION_ONSET, DEFAULT_ROTATION_ONSET
from training.session_paths import session_name


def text_label(text, name=""):
    label = QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


def style_state(widget, name, value):
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


class TiltView(QWidget):
    def __init__(self, clock=time.monotonic, source=None):
        super().__init__()
        self.clock = clock
        self.source = source
        self.setMinimumSize(260, 260)
        self.setAccessibleName("IMU gesture ball; follows movement and centers at rest")
        self.position = QPointF()
        self.target = QPointF()
        self.online = False
        self.trail = deque(maxlen=36)
        self.animation = QTimer(self)
        self.animation.setTimerType(Qt.TimerType.PreciseTimer)
        self.animation.timeout.connect(self.animate)
        self.animation.start(16)

    def set_motion(self, x, y, online):
        changed = self.online != online
        self.online = online
        if not online:
            self.trail.clear()
        self.target = QPointF(x, y) if online else QPointF()
        if changed:
            self.update()

    def animate(self):
        if self.source is not None:
            self.set_motion(*self.source())
        now = self.clock()
        had_trail = bool(self.trail)
        while self.trail and now-self.trail[0][1] >= .55:
            self.trail.popleft()
        delta = self.target-self.position
        if abs(delta.x()) + abs(delta.y()) > .0005:
            if self.online:
                self.trail.append((QPointF(self.position), now))
            self.position = QPointF(self.target)
            self.update()
        elif had_trail:
            self.update()

    def hideEvent(self, event):
        self.animation.stop()
        self.trail.clear()
        super().hideEvent(event)

    def showEvent(self, event):
        self.animation.start(16)
        super().showEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(12, 6, -12, -20)
        painter.setPen(Qt.PenStyle.NoPen)
        for spread, opacity in ((12, 2), (9, 3), (6, 4), (3, 5)):
            painter.setBrush(QColor(35, 42, 54, opacity))
            shadow = area.adjusted(-spread, -spread, spread, spread).translated(0, 7)
            painter.drawRoundedRect(shadow, 16+spread, 16+spread)
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawRoundedRect(area, 16, 16)
        center = area.center()
        radius = max(60., min(area.width(), area.height())*.33)
        well = QRadialGradient(center, radius)
        well.setColorAt(0, QColor("#F1F2F5"))
        well.setColorAt(1, QColor("#FFFFFF"))
        painter.setBrush(well)
        painter.drawEllipse(center, radius, radius)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for factor in (1., .66, .33):
            painter.setPen(QPen(QColor("#E0E2E7"), 1))
            painter.drawEllipse(center, radius*factor, radius*factor)
        painter.setPen(QPen(QColor("#D3D6DD"), 1, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(center.x()-radius-18, center.y()), QPointF(center.x()+radius+18, center.y()))
        painter.drawLine(QPointF(center.x(), center.y()-radius-18), QPointF(center.x(), center.y()+radius+18))
        painter.setPen(QColor("#686C74"))
        painter.setFont(QFont("Segoe UI", 10))
        painter.drawText(QRectF(area.left()+24, area.top()+20, area.width()-48, 24), "Gesture motion")
        painter.drawText(QRectF(area.left()+24, area.bottom()-38, area.width()-48, 24),
                         Qt.AlignmentFlag.AlignCenter, "Live movement  ·  Centers at rest")
        point = center + self.position*radius
        now = self.clock()
        trail = [*self.trail, (self.position, now)]
        left, right = [], []
        for index, (position, timestamp) in enumerate(trail):
            tangent = trail[min(index+1, len(trail)-1)][0]-trail[max(index-1, 0)][0]
            length = math.hypot(tangent.x(), tangent.y())
            if length < .00001:
                continue
            strength = max(0., 1-(now-timestamp)/.55)
            normal = QPointF(-tangent.y(), tangent.x())*((1+9*strength)/length)
            left.append(center+position*radius+normal)
            right.append(center+position*radius-normal)
        if len(left) > 1:
            ribbon = QPainterPath(left[0])
            for edge in [*left[1:], *reversed(right)]:
                ribbon.lineTo(edge)
            ribbon.closeSubpath()
            fade = max(0., 1-(now-self.trail[-1][1])/.55)
            gradient = QLinearGradient(left[0], left[-1])
            gradient.setColorAt(0, QColor(211, 82, 48, 0))
            gradient.setColorAt(1, QColor(211, 82, 48, round(70*fade)))
            painter.fillPath(ribbon, gradient)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(70, 45, 28, 14))
        painter.drawEllipse(point+QPointF(0, 7), 24, 24)
        gradient = QRadialGradient(point-QPointF(7, 9), 36)
        gradient.setColorAt(0, QColor("#F8B294" if self.online else "#DDE0E5"))
        gradient.setColorAt(.45, QColor("#D35230" if self.online else "#9298A2"))
        gradient.setColorAt(1, QColor("#B43718" if self.online else "#656C77"))
        painter.setBrush(gradient)
        painter.drawEllipse(point, 22, 22)
        painter.end()


class Dashboard(QWidget):
    transport_changed = Signal(str)
    task_finished = Signal(str, object)

    def __init__(self, router, monitor=None, settings=None, *, user=None):
        super().__init__()
        router.keyboard.enabled = False
        router.disable_keyboard_on_disconnect = True
        self.router = router
        self.monitor = monitor or LiveMonitor(router.device_id)
        self.six_seven = SixSevenOverlay(self)
        self._last_effect_prediction = None
        self._last_effect_event = None
        self._firmware_session = None
        self.presentation_mode = PresentationMode()
        self._transport_name = "—"
        self._transport_switching = False
        self._live_transport = None
        self._last_sample_age = None
        self._samples_received = 0
        self._model_library_loaded = False
        self.settings = settings if settings is not None else QSettings("MotionCue", "Studio")
        self.recording_user = user if user is not None else self.settings.value("user") or getuser()
        self.active_session = None
        self._jobs = set()
        self._closed = False
        self._close_after_save = False
        self._mining_checked = False
        self.task_finished.connect(self.finish_task)
        self.setWindowTitle("Motion Cue — Live studio")
        self.resize(1440, 900)
        self.setMinimumSize(1050, 680)
        stylesheet = Path(__file__).with_name("desktop.qss").read_text()
        self.setStyleSheet(stylesheet.replace("@CHEVRON@", Path(__file__).with_name("chevron.svg").as_posix()))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QHBoxLayout()
        body.setSpacing(0)
        outer.addLayout(body, 1)
        left, left_layout = self.panel("sidebar", 292)
        self.sidebar = left
        body.addWidget(left)
        left_layout.addWidget(text_label("Model", "section"))
        self.models = QComboBox()
        self.models.setAccessibleName("Local trained model")
        self.models.addItem("Choose a model…", "")
        left_layout.addWidget(self.models)
        model_actions = QHBoxLayout()
        self.load_model = QPushButton("Load model")
        self.load_model.setObjectName("primary")
        self.load_model.setEnabled(False)
        self.load_model.clicked.connect(lambda: self.load_selected_model(confirm=True))
        self.models.currentIndexChanged.connect(self.refresh_model_action)
        model_actions.addWidget(self.load_model)
        self.reload = QPushButton("Refresh library")
        self.reload.setAccessibleName("Refresh model library")
        self.reload.setObjectName("quiet")
        self.reload.clicked.connect(self.refresh_models)
        model_actions.addWidget(self.reload)
        model_actions.addStretch()
        left_layout.addLayout(model_actions)
        self.model_info = text_label("No model loaded. Add a trained .pkl to models/.", "modelState")
        left_layout.addWidget(self.model_info)
        self.divider(left_layout)
        left_layout.addWidget(text_label("Fine tuning", "section"))
        form = QFormLayout()
        form.setVerticalSpacing(12)
        self.threshold = self.spin(0, 1, self.monitor.default_threshold, .05, "")
        self.acceleration = self.spin(.61, 10, DEFAULT_ACCELERATION_ONSET, .1, " m/s²")
        self.rotation = self.spin(.36, 10, DEFAULT_ROTATION_ONSET, .05, " rad/s")
        form.addRow("Confidence", self.threshold)
        form.addRow("Accel. onset", self.acceleration)
        form.addRow("Gyro onset", self.rotation)
        left_layout.addLayout(form)
        self.reset = QPushButton("Reset thresholds")
        self.reset.setObjectName("quiet")
        self.reset.clicked.connect(self.reset_thresholds)
        left_layout.addWidget(self.reset, alignment=Qt.AlignmentFlag.AlignLeft)
        self.divider(left_layout)
        left_layout.addWidget(text_label("Data collection", "section"))
        self.collection_mode = QComboBox()
        self.collection_mode.setAccessibleName("Data collection mode")
        self.collection_mode.addItem("Pre-model Data", "pre")
        self.collection_mode.addItem("Hard Example Mining", "mining")
        left_layout.addWidget(self.collection_mode)
        self.session = QLineEdit(self.settings.value("session", ""))
        self.session.setPlaceholderText("Session name")
        self.session.setAccessibleName("Session name")
        self.session.setToolTip(f"Session name for recordings by {self.recording_user}.")
        left_layout.addWidget(self.session)
        self.record_label = QComboBox()
        self.record_label.setAccessibleName("Gesture label for this recording")
        self.record_label.setToolTip("Record one gesture type per take; this label covers the entire recording.")
        for key, label in LABELS.items():
            self.record_label.addItem(label.replace("_", " ").capitalize(), int(key))
        self.actual_caption = text_label("Actual label", "muted")
        self.actual_caption.setBuddy(self.record_label)
        left_layout.addWidget(self.actual_caption)
        left_layout.addWidget(self.record_label)
        self.inferred_caption = text_label("Inferred label", "muted")
        self.inferred_label = QComboBox()
        self.inferred_label.setAccessibleName("Inferred label for this take")
        self.inferred_label.setPlaceholderText("Available after Stop")
        for i in range(self.record_label.count()):
            self.inferred_label.addItem(self.record_label.itemText(i), self.record_label.itemData(i))
        self.inferred_label.setCurrentIndex(-1)
        self.inferred_caption.setBuddy(self.inferred_label)
        left_layout.addWidget(self.inferred_caption)
        left_layout.addWidget(self.inferred_label)
        self.collection_mode.currentIndexChanged.connect(self.refresh)
        self.record_label.currentIndexChanged.connect(self.refresh)
        self.inferred_label.currentIndexChanged.connect(self.refresh)
        row = QHBoxLayout()
        self.record = QPushButton("Record")
        self.record.setObjectName("primary")
        self.record.clicked.connect(self.start_recording)
        self.stop = QPushButton("Stop")
        self.stop.clicked.connect(self.stop_recording)
        self.session_button = QPushButton("Start session")
        self.session_button.clicked.connect(self.toggle_session)
        self.session.returnPressed.connect(self.session_button.click)
        row.addWidget(self.session_button)
        row.addWidget(self.record)
        row.addWidget(self.stop)
        self.save = QPushButton("Save mismatch")
        self.save.setObjectName("primary")
        self.save.clicked.connect(self.save_recording)
        self.discard = QPushButton("Discard")
        self.discard.setObjectName("quiet")
        self.discard.clicked.connect(self.discard_recording)
        row.addWidget(self.save)
        row.addWidget(self.discard)
        row.addStretch()
        left_layout.addLayout(row)
        self.capture_status = text_label("", "muted")
        left_layout.addWidget(self.capture_status)
        left_layout.addWidget(text_label("V Record    C Stop\nS Save    X Discard    Q Close", "muted"))
        self.episodes = QListWidget()
        self.episodes.setObjectName("episodes")
        self.episodes.setAccessibleName("Saved episodes in this session")
        self.episodes.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.episodes.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.episodes.setFixedHeight(140)
        left_layout.addWidget(self.episodes)
        left_layout.addStretch()
        middle = QWidget()
        center = QVBoxLayout(middle)
        center.setContentsMargins(32, 28, 32, 24)
        center.setSpacing(12)
        self.prediction = text_label("Idle", "prediction")
        self.prediction.setAlignment(Qt.AlignmentFlag.AlignCenter)
        center.addWidget(self.prediction)
        self.prediction_info = text_label("Connect your controller to see live movement.", "muted")
        self.prediction_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        center.addWidget(self.prediction_info)
        self.tilt = TiltView(source=self.motion_pose)
        center.addWidget(self.tilt, 1)
        self.angles = text_label("Roll  —      Pitch  —", "angles")
        self.angles.setAlignment(Qt.AlignmentFlag.AlignCenter)
        center.addWidget(self.angles)
        center.addSpacing(10)
        center.addWidget(text_label("Recent predictions", "section"))
        self.history = text_label("", "muted")
        self.history.setMinimumHeight(52)
        center.addWidget(self.history)
        body.addWidget(middle, 1)
        right, right_layout = self.panel("health", 292)
        body.addWidget(right)
        self.presentation = text_label("Presentation mode · Off", "presentationStatus")
        self.presentation.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.presentation.setToolTip("Twist to turn Presentation mode on or off.")
        right_layout.addWidget(self.presentation)
        self.divider(right_layout)
        right_layout.addWidget(text_label("Connection & health", "section"))
        right_layout.addWidget(text_label(router.device_id, "muted"))
        self.transport_mode = QComboBox()
        self.transport_mode.setAccessibleName("Connection mode")
        self.transport_mode.setToolTip("Automatic tries Wi-Fi first, then USB. USB only connects directly over serial.")
        self.transport_mode.addItem("Automatic", False)
        self.transport_mode.addItem("USB only", True)
        right_layout.addWidget(self.transport_mode)
        self.metrics = {}
        for group in (("Transport", "Connection", "Controller", "Telemetry"),
                      ("Sample rate", "Expected rate", "Last sample", "Samples received"),
                      ("Data gaps", "Invalid batches", "Inference skips", "Device mode"),
                      ("Last gesture", "Confidence", "Feature version")):
            self.divider(right_layout)
            for name in group:
                line = QHBoxLayout()
                line.addWidget(text_label(name, "muted"))
                value = text_label("—", "metric")
                value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                line.addWidget(value)
                self.metrics[name] = value
                right_layout.addLayout(line)
        self.transport_changed.connect(self.set_transport)
        right_layout.addStretch()
        self.fullscreen_button = QPushButton("Fullscreen")
        self.fullscreen_button.setObjectName("quiet")
        self.fullscreen_button.setToolTip("Toggle fullscreen (F11). Esc returns to a window.")
        self.fullscreen_button.clicked.connect(self.toggle_fullscreen)
        right_layout.addWidget(self.fullscreen_button, alignment=Qt.AlignmentFlag.AlignRight)
        self.error = text_label("", "error")
        self.error.setContentsMargins(28, 6, 28, 6)
        self.error.setAccessibleName("Dashboard error")
        outer.addWidget(self.error)
        self.notice = text_label("", "muted")
        self.notice.setContentsMargins(28, 8, 28, 8)
        outer.addWidget(self.notice)
        QShortcut(QKeySequence("F11"), self, activated=self.toggle_fullscreen)
        QShortcut(QKeySequence("Escape"), self, activated=self.leave_fullscreen)
        for key, action in (("V", self.record.click), ("C", self.stop.click), ("S", self.save.click),
                            ("X", self.discard.click), ("Q", self.close)):
            shortcut = QShortcut(QKeySequence(key), self, activated=action)
            shortcut.setAutoRepeat(False)
        for key, control in (("confidence", self.threshold), ("acceleration", self.acceleration),
                             ("rotation", self.rotation)):
            try:
                control.setValue(float(self.settings.value(key, control.value())))
            except (ValueError, TypeError):
                pass
            control.valueChanged.connect(self.apply_thresholds)
        self.apply_thresholds()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(80)
        self.refresh()
        self.models.setFocus()
        self.refresh_models()

    def panel(self, name, width):
        scroll = QScrollArea()
        scroll.setObjectName(name)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedWidth(width)
        widget = QWidget()
        widget.setObjectName(name + "Content")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(8)
        scroll.setWidget(widget)
        return scroll, layout

    def divider(self, layout):
        line = QFrame()
        line.setObjectName("divider")
        line.setFixedHeight(1)
        layout.addSpacing(2)
        layout.addWidget(line)
        layout.addSpacing(2)

    def spin(self, low, high, value, step, suffix):
        control = QDoubleSpinBox()
        control.setRange(low, high)
        control.setSingleStep(step)
        control.setValue(value)
        control.setSuffix(suffix)
        control.setKeyboardTracking(False)
        control.setAlignment(Qt.AlignmentFlag.AlignRight)
        control.lineEdit().setTextMargins(8, 0, 8, 0)
        control.setToolTip("Laptop testing only. Type a value or use the up/down arrow keys to adjust.")
        control.setMinimumWidth(110)
        return control

    def refresh_models(self):
        if self._jobs & {"library", "model"}:
            return
        self.models.setEnabled(False)
        self.load_model.setEnabled(False)
        self.reload.setEnabled(False)
        self.run_task("library", lambda: sorted((ROOT / "models").rglob("*.pkl")))

    def populate_models(self, paths):
        first_scan = not self._model_library_loaded
        self._model_library_loaded = True
        selected = self.settings.value("model", "") if first_scan else self.models.currentData()
        self.models.blockSignals(True)
        self.models.clear()
        self.models.addItem("Choose a model…", "")
        for path in paths:
            self.models.addItem(str(path.relative_to(ROOT / "models")), str(path))
        index = self.models.findData(selected)
        self.models.setCurrentIndex(max(0, index))
        self.models.blockSignals(False)
        if first_scan and index > 0 and selected:
            self.load_selected_model()
        self.refresh_model_action()

    def refresh_model_action(self):
        selected = self.models.currentData()
        self.load_model.setText("Unload model" if not selected and self.monitor.model is not None else "Load model")
        self.load_model.setEnabled(bool(selected or self.monitor.model is not None)
                                   and self.models.isEnabled() and not self._jobs & {"model", "library"})

    def load_selected_model(self, *, confirm=False):
        if self._jobs & {"model", "library"}:
            return
        path = self.models.currentData()
        if not path:
            self.monitor.clear_model()
            self.model_info.setText("No model loaded. Add a trained .pkl to models/.")
            if confirm:
                self.settings.remove("model")
                self.settings.remove("model_sha256")
            self.refresh()
            return
        digest = (self.settings.value("model_sha256", "") or "") if path == self.settings.value("model", "") else ""
        self.start_model_load(path, digest, confirm)

    def start_model_load(self, path, digest, confirm):
        with self.router.lock:
            self.router.keyboard.enabled = False
        self._model_request = path, digest, confirm
        self.model_info.setText("Loading model…")
        self.models.setEnabled(False)
        self.load_model.setEnabled(False)
        self.reload.setEnabled(False)
        for control in (self.threshold, self.acceleration, self.rotation):
            control.setEnabled(False)
        self.run_task("model", lambda: self.monitor.read_model(path, approved_digest=digest))

    def run_task(self, kind, action):
        if kind in self._jobs:
            return
        self._jobs.add(kind)

        def work():
            try:
                result = action()
            except Exception as exc:
                result = exc
            self.task_finished.emit(kind, result)

        threading.Thread(target=work, daemon=True).start()

    def finish_task(self, kind, result):
        self._jobs.discard(kind)
        if self._closed:
            return
        if kind in ("library", "model"):
            self.models.setEnabled(True)
            self.reload.setEnabled(True)
        if kind == "model":
            for control in (self.threshold, self.acceleration, self.rotation):
                control.setEnabled(True)
        if isinstance(result, ModelApprovalRequired):
            path, _, confirm = self._model_request
            if confirm and QMessageBox.question(
                    self, "Trust this model?",
                    f"Only open model files from sources you trust.\n\n{path}\n\nSHA-256 {result.digest}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
                self.start_model_load(path, result.digest, confirm=True)
                return
            self.model_info.setText("Click Load model to approve its current contents." if self.monitor.model is None
                                    else f"Live inference · {self.monitor.model_path.name}")
        elif isinstance(result, Exception):
            action = dict(library="scan models", model="load model", save="save take",
                          analyze="review mining take", session="start session")
            self.error.setText(f"Could not {action[kind]}: {result}")
            if kind == "model":
                self.model_info.setText("Model could not be loaded." if self.monitor.model is None
                                        else f"Live inference · {self.monitor.model_path.name}")
            self._close_after_save = False
        elif kind == "library":
            self.populate_models(result)
        elif kind == "model":
            path, digest, _ = self._model_request
            same_model = path == self.settings.value("model", "") and digest == self.settings.value("model_sha256", "")
            confidence = self.threshold.value()
            self.monitor.install_model(result)
            self.threshold.setValue(confidence if same_model else self.monitor.threshold)
            self.apply_thresholds()
            self.model_info.setText("Fixture model · test only" if self.monitor.synthetic_model
                                    else f"Live inference · {self.monitor.model_path.name}")
            self.settings.setValue("model", str(result[0]))
            self.settings.setValue("model_sha256", digest)
            self.error.clear()
        elif kind == "session":
            self.active_session, episodes = result
            self.session.setText(self.active_session)
            self.settings.setValue("session", self.active_session)
            self.settings.setValue("user", self.recording_user)
            self.episodes.clear()
            for path, label, inferred in episodes:
                self.add_episode(path, label, inferred)
            self.error.clear()
            self.notice.clear()
        elif kind == "save":
            if self.active_session is not None:
                self.add_episode(result, self.record_label.currentData() if self.collection_mode.currentData() == "mining" else None,
                                 self.inferred_label.currentData() if self.collection_mode.currentData() == "mining" else None)
            self.inferred_label.setCurrentIndex(-1)
            self.notice.setText(f"Saved to {result}")
            self.error.clear()
            if self._close_after_save:
                self._close_after_save = False
                self.close()
                return
        elif kind == "analyze":
            self.inferred_label.setCurrentIndex(self.inferred_label.findData(result))
        self.refresh()
        if kind in ("session", "save") and not isinstance(result, Exception):
            self.episodes.scrollToBottom()
        if kind == "analyze":
            (self.save if self.save.isEnabled() else self.discard).setFocus()
        elif kind == "session" and not isinstance(result, Exception):
            (self.record if self.record.isEnabled() else self.session_button).setFocus()
        elif kind == "save" and not isinstance(result, Exception):
            (self.record if self.record.isEnabled() else self.session_button).setFocus()

    def motion_pose(self):
        x, y, online = self.monitor.motion_pose()
        return x, y, online and self.router.connected

    def apply_thresholds(self):
        self.monitor.configure(self.threshold.value(), self.acceleration.value(), self.rotation.value())
        for key, control in (("confidence", self.threshold), ("acceleration", self.acceleration),
                             ("rotation", self.rotation)):
            self.settings.setValue(key, control.value())

    def reset_thresholds(self):
        self.threshold.setValue(self.monitor.default_threshold)
        self.acceleration.setValue(DEFAULT_ACCELERATION_ONSET)
        self.rotation.setValue(DEFAULT_ROTATION_ONSET)

    def toggle_session(self):
        if self.monitor.recording is not None or self._jobs & {"session", "save"}:
            return
        if self.active_session is not None:
            self.active_session = None
            self.refresh()
            self.session.setFocus()
            self.session.selectAll()
            return
        try:
            name = session_name(self.session.text())
        except ValueError as exc:
            self.error.setText(str(exc))
            self.refresh()
            self.session.setFocus()
            return
        self.run_task("session", lambda: (name, saved_episodes(self.recording_user, name)))
        self.refresh()

    def add_episode(self, path, label, inferred):
        actual = LABELS.get(str(label), "unlabeled").replace("_", " ").capitalize()
        title = f"Episode {self.episodes.count() + 1} · {actual}"
        if inferred is not None:
            prediction = LABELS.get(str(inferred), "unknown").replace("_", " ").capitalize()
            title += f"\nInferred {prediction}"
        item = QListWidgetItem(title)
        item.setToolTip(str(path))
        self.episodes.addItem(item)

    def start_recording(self):
        if self.active_session is None:
            return
        with self.router.lock:
            self.router.keyboard.enabled = False
        try:
            self.monitor.start_recording(self.recording_user, self.active_session, self.record_label.currentData(),
                                         mode=self.collection_mode.currentData())
            self._mining_checked = False
            self.inferred_label.setCurrentIndex(-1)
            self.error.clear()
            self.notice.clear()
        except ValueError as exc:
            self.error.setText(str(exc))
        self.refresh()
        if self.stop.isEnabled():
            self.stop.setFocus()

    def stop_recording(self):
        self.monitor.stop_recording()
        self.refresh()
        if self.save.isEnabled():
            self.save.setFocus()

    def save_recording(self):
        if not self.save.isEnabled():
            return
        actual, inferred = self.record_label.currentData(), self.inferred_label.currentData()
        if self.collection_mode.currentData() == "pre":
            self.run_task("save", lambda: self.monitor.save_pre_model())
        else:
            self.run_task("save", lambda: self.monitor.save_hard_example(actual_label=actual, inferred_label=inferred))
        self.refresh()

    def discard_recording(self):
        self.monitor.discard_recording()
        self.inferred_label.setCurrentIndex(-1)
        self.notice.setText("Unsaved take discarded.")
        self.error.clear()
        self.refresh()
        (self.record if self.record.isEnabled() else self.session_button).setFocus()

    def set_transport(self, name):
        self._transport_name = name
        if not self._closed:
            self.refresh()

    def refresh(self):
        with self.monitor.lock, self.router.lock:
            uses_local_model = self.monitor.model is not None and not self.monitor.synthetic_model
            switching_to_device = self.router.local_inference and not uses_local_model
            self.router.local_inference = uses_local_model
            host, live = self.router.snapshot(), self.monitor.snapshot()
            if not host["connected"] and live["online"]:
                self.monitor.disconnected()
                live = self.monitor.snapshot()
            ready = (not self._transport_switching and host["connected"]
                     and (live["online"] if uses_local_model else host["online"]))
            now = self.router.clock()
            mode = self.presentation_mode
            mode.observe_connection(ready, now)
            input_failed = self.router.input_failed
            if input_failed:
                mode.enabled = False
            if uses_local_model:
                self._firmware_session = None
            else:
                session, device_mode = host["session"], host["device_mode"]
                new_session = session != self._firmware_session
                if new_session and device_mode == (self._firmware_session, False):
                    mode.enabled = False
                if ready:
                    self._firmware_session = session
                    pending = host["pending"]
                    reported = pending["armed"] if pending else host["armed"]
                    if switching_to_device and mode.enabled != reported:
                        self.router.command(mode.enabled)
                    elif new_session and mode.enabled and not pending and (not device_mode or device_mode[0] != session):
                        self.router.command(True)
                    else:
                        mode.enabled = reported
            can_send = ready and live["recording_state"] == "idle" and "model" not in self._jobs
            self.router.local_armed = ready and uses_local_model and mode.enabled
            self.router.keyboard.enabled = can_send and mode.enabled and sys.platform == "win32"
            new_prediction = live["predicted_at"] != self._last_effect_prediction
            outcome = None
            local_effect = live["prediction"] == "67" and new_prediction
            if uses_local_model:
                local_effect = False
                if ready and new_prediction and "model" not in self._jobs:
                    outcome = self.router.local_gesture(live["prediction"].lower().replace(" ", "_"))
                    if outcome == "executed":
                        self.monitor.rearm_after_key()
                    elif outcome == "mode-change":
                        mode.enabled = self.router.local_armed
                        self.router.keyboard.enabled = can_send and mode.enabled and sys.platform == "win32"
                    elif outcome == "input-error":
                        mode.enabled = False
                        input_failed = True
                    local_effect = outcome == "effect"
            event = host["history"][0] if host["history"] else None
            new_event = (host["online"] and event and event is not self._last_effect_event
                         and event["session"] == host["session"] and now - event["received_at"] < 1.5)
            device_effect = new_event and event["gesture"] == "67" and event["outcome"] == "effect"
            self._last_effect_prediction = live["predicted_at"]
            self._last_effect_event = event
            self.router.input_failed = False
            host = self.router.snapshot()
        self.presentation.setText(f"Presentation mode · {'On' if mode.enabled else 'Off'}")
        style_state(self.presentation, "active", mode.enabled)
        style_state(self.model_info, "active", self.monitor.model is not None)
        if input_failed:
            self.error.setText("Could not send a presentation key. Check the foreground app permissions.")
        if local_effect or device_effect:
            self.six_seven.flash()
        model_gesture = next((item for item in live["history"] if item["gesture"] != "Other"), None)
        firmware_predictions = [
            {**item, "gesture": item["gesture"].replace("_", " ").capitalize(), "confidence": None}
            for item in host["history"] if item["session"] == host["session"] and item["gesture"] != "other"
        ] if host["online"] else []
        firmware_event = firmware_predictions[0] if firmware_predictions else None
        last_detection = model_gesture
        if firmware_event and (model_gesture is None
                               or firmware_event["received_at"] > model_gesture["received_at"]):
            last_detection = firmware_event
        last_gesture = last_detection["gesture"] if last_detection else "—"
        confidence = last_detection["confidence"] if last_detection else None
        prediction = "Idle"
        info = ""
        if live["online"] or host["online"]:
            if last_detection and self.monitor.clock() - last_detection["received_at"] < 2:
                prediction = last_gesture
            elif live["prediction"] == "Other" or (host["online"] and event
                     and event["session"] == host["session"] and self.router.clock() - event["received_at"] < 2):
                prediction, info = "Unrecognized", "Motion detected"
        self.prediction.setText(prediction)
        active_prediction = prediction == last_gesture
        style_state(self.prediction, "active", active_prediction)
        if active_prediction and confidence is not None:
            info = f"{confidence:.0%} confidence"
        self.prediction_info.setText(info)
        self.prediction_info.setVisible(bool(info))
        self.tilt.set_motion(*self.motion_pose())
        self.angles.setText(f"Roll  {live['roll']:+.1f}°      Pitch  {live['pitch']:+.1f}°"
                            if live["online"] else "Roll  —      Pitch  —")
        if live["online"] and not self._transport_switching:
            self._live_transport = self._transport_name
            self._last_sample_age = live["age"]
            self._samples_received = live["total"]
        disconnected = not live["online"] and self._live_transport not in (None, "—")
        transport = f"{self._live_transport} · Disconnected" if disconnected else self._transport_name
        if self._transport_switching:
            transport = "Switching…"
        armed = host["local_armed"] if host["local_inference"] else host["online"] and host["armed"]
        values = {"Transport": transport, "Connection": "Connected" if host["connected"] else "Offline",
                  "Controller": "Connected" if host["online"] else "Waiting",
                  "Telemetry": "Streaming" if live["online"] else "No signal",
                  "Sample rate": f"{live['rate']:.1f} Hz" if live["online"] else "—",
                  "Expected rate": f"{live['nominal']:g} Hz" if live["nominal"] else "—",
                  "Last sample": f"{self._last_sample_age:.1f}s ago" if self._last_sample_age is not None else "—",
                  "Samples received": f"{self._samples_received:,}", "Data gaps": str(live["gaps"]),
                  "Invalid batches": str(live["invalid"]),
                  "Inference skips": str(live["inference_skips"]),
                  "Device mode": "Armed" if armed else "Disarmed",
                  "Last gesture": last_gesture,
                  "Confidence": f"{confidence:.0%}" if confidence is not None else "—",
                  "Feature version": str(FEATURE_VERSION)}
        for name, value in values.items():
            self.metrics[name].setText(value)
            accent = ((name in ("Connection", "Controller", "Telemetry", "Device mode")
                       and value in ("Connected", "Streaming", "Armed"))
                      or (name == "Sample rate" and live["online"])
                      or (name in ("Last gesture", "Confidence") and active_prediction))
            warning = ((name in ("Data gaps", "Invalid batches", "Inference skips") and value != "0")
                       or (name == "Transport" and disconnected))
            style_state(self.metrics[name], "accent", accent or warning)
        recent = live["history"] + [
            item for item in firmware_predictions[:3]
            if not any(local["gesture"] == item["gesture"] and abs(local["received_at"] - item["received_at"]) < .35
                       for local in live["history"])
        ]
        recent.sort(key=lambda item: item["received_at"], reverse=True)
        self.history.setText("\n".join(
            f"{item['time']}     {item['gesture']}     "
            + (f"{item['confidence']:.0%}" if item["confidence"] is not None else "Controller")
            for item in recent[:3]
        ))
        state = live["recording_state"]
        self.transport_mode.setEnabled(not (self._transport_switching or state == "recording"
                                            or self.transport_mode.count() == 1))
        idle, review, saving = state == "idle", state == "review", "save" in self._jobs
        opening = "session" in self._jobs
        self.episodes.setVisible(self.active_session is not None and self.episodes.count() > 0)
        mining = self.collection_mode.currentData() == "mining"
        self.collection_mode.setEnabled(idle and not saving)
        self.actual_caption.setVisible(mining)
        self.record_label.setVisible(mining)
        self.inferred_caption.setVisible(mining)
        self.inferred_label.setVisible(mining)
        self.save.setText("Save mismatch" if mining else "Save take")
        if mining and review and not self._mining_checked and not live["recording_error"]:
            self._mining_checked = True
            self.run_task("analyze", self.monitor.analyze_hard_example)
        analyzing = "analyze" in self._jobs
        inferred = self.inferred_label.currentData()
        mismatch = inferred is not None and inferred != self.record_label.currentData()
        self.inferred_label.setEnabled(False)
        if not self._jobs & {"library", "model"}:
            self.models.setEnabled(idle)
            self.reload.setEnabled(idle)
        self.refresh_model_action()
        for control in (self.threshold, self.acceleration, self.rotation, self.reset):
            control.setEnabled(idle and "model" not in self._jobs)
        self.record.setVisible(state == "idle")
        self.session_button.setVisible(idle)
        self.session_button.setEnabled(idle and not opening)
        self.session_button.setText("Opening…" if opening else "End session" if self.active_session else "Start session")
        self.stop.setVisible(state == "recording")
        self.save.setVisible(state == "review")
        self.discard.setVisible(state != "idle")
        self.record.setEnabled(not self._transport_switching and idle and self.active_session is not None
                               and live["online"] and host["connected"]
                               and (not mining or self.monitor.model is not None) and "model" not in self._jobs)
        self.stop.setEnabled(state == "recording")
        self.save.setEnabled(review and not saving and not live["recording_error"] and (mismatch if mining else live["recording_count"] >= 3))
        self.discard.setEnabled(not idle and not saving and not analyzing)
        self.session.setEnabled(idle and self.active_session is None and not opening)
        self.record_label.setEnabled(idle or review and not saving)
        if not mining and idle:
            status = "Record raw telemetry for up to 300 seconds. Add gesture boundaries before preprocessing."
        elif idle:
            status = ("Record one gesture. Start still and let the controller settle before stopping."
                      if not mining or self.monitor.model is not None else "Load a model to mine hard examples.")
        elif analyzing:
            status = "Waiting for the live prediction…"
        elif review and inferred is not None:
            status = "Mismatch · ready to save" if mismatch else "Labels match · discard this take"
        else:
            status = f"{live['recording_count']:,} samples · {'Review take' if review else 'Recording'}"
        self.capture_status.setText(status)
        self.capture_status.setVisible(bool(status))
        failure = host["error"] or live["recording_error"] or live["error"]
        if failure:
            self.error.setText(failure)
        self.error.setVisible(bool(self.error.text()))
        self.notice.setVisible(bool(self.notice.text()))
        self.fullscreen_button.setText("Exit fullscreen" if self.isFullScreen() else "Fullscreen")
        style_state(self.fullscreen_button, "active", self.isFullScreen())

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.leave_fullscreen()
        else:
            self._was_maximized = self.isMaximized()
            self.showFullScreen()
        self.refresh()

    def leave_fullscreen(self):
        if self.isFullScreen():
            self.showMaximized() if getattr(self, "_was_maximized", False) else self.showNormal()
            self.refresh()

    def closeEvent(self, event):
        if "save" in self._jobs:
            self._close_after_save = True
            event.ignore()
            return
        if self.monitor.recording is not None:
            self.monitor.stop_recording()
            self.refresh()
            buttons = QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel
            if self.save.isEnabled():
                buttons |= QMessageBox.StandardButton.Save
            result = QMessageBox.question(self, "Unsaved recording", "Review or discard this take before closing.",
                                          buttons, QMessageBox.StandardButton.Cancel)
            if result == QMessageBox.StandardButton.Cancel:
                event.ignore()
                self.refresh()
                return
            if result == QMessageBox.StandardButton.Save:
                self._close_after_save = True
                self.save_recording()
                event.ignore()
                return
            else:
                self.monitor.discard_recording()
        with self.router.lock:
            self.router.keyboard.enabled = False
        self.timer.stop()
        self.six_seven.hide()
        self.tilt.animation.stop()
        self._closed = True
        self.monitor.clear_model()
        self.settings.sync()
        event.accept()


WIFI_TIMEOUT = 5
ALTERNATE_WIFI_TIMEOUT = 18
WIFI_PROFILE_RETRY = 4
WIFI_OUTAGE_WINDOW = 30
USB_RETRY_TIMEOUT = 8


def try_wireless(networks, usb, monitor, transport_changed, wifi_timeout=None):
    shared_deadline = time.monotonic() + wifi_timeout if wifi_timeout is not None else None

    def current_endpoint(config):
        if shared_deadline is None:
            return wifi_endpoint(config)
        remaining = shared_deadline - time.monotonic()
        return remaining > 0 and wifi_endpoint(config, timeout=min(2, remaining))

    if len(networks) > 1:
        networks = sorted(networks, key=lambda entry: not (
            entry[0].get("wifi_interface") and current_endpoint(entry[0])))
    for config, listener in networks:
        if usb.stop_event.is_set():
            return
        if shared_deadline is not None and time.monotonic() >= shared_deadline:
            return
        profile = config.get("wifi_profile")
        transport_changed(profile or config.get("network_name") or "Wi-Fi")
        next_profile_attempt = 0
        timeout = ALTERNATE_WIFI_TIMEOUT if len(networks) > 1 else WIFI_TIMEOUT
        wifi = threading.Thread(target=listener.run, daemon=True)
        wifi.start()
        deadline = shared_deadline if shared_deadline is not None else time.monotonic() + timeout
        was_online = False
        last_outage = float("-inf")
        try:
            while wifi.is_alive() and not usb.stop_event.wait(.1):
                now = time.monotonic()
                if profile and sys.platform == "win32" and next_profile_attempt <= now < deadline:
                    if (current_endpoint(config) if config.get("wifi_interface")
                            else has_local_address(str(listener.host))):
                        profile = None
                    else:
                        profile_timeout = 5 if shared_deadline is None else min(5, deadline - time.monotonic())
                        try:
                            if profile_timeout > 0:
                                subprocess.run(["netsh", "wlan", "connect", f"name={profile}"],
                                               capture_output=True, timeout=profile_timeout,
                                               creationflags=subprocess.CREATE_NO_WINDOW)
                        except (OSError, subprocess.TimeoutExpired):
                            pass
                    next_profile_attempt = now + WIFI_PROFILE_RETRY
                live = monitor.snapshot()
                with listener.router.lock:
                    listener.router.expire(listener.router.clock())
                    online = listener.router.online
                    device_ready = online and not listener.router.local_inference
                telemetry_ready = live["online"] and live["rate"] >= .8 * live["nominal"]
                if device_ready or (telemetry_ready and (shared_deadline is None or online)):
                    was_online = True
                    deadline = time.monotonic() + (WIFI_TIMEOUT if wifi_timeout is None else wifi_timeout)
                    if shared_deadline is not None:
                        shared_deadline = deadline
                elif time.monotonic() >= deadline:
                    break
                elif was_online:
                    was_online = False
                    if now - last_outage < WIFI_OUTAGE_WINDOW:
                        break
                    last_outage = now
        finally:
            listener.close()
            wifi.join()
        monitor.disconnected()
        with listener.router.lock:
            listener.router.keyboard.enabled = False


def run_with_usb_fallback(networks, usb, monitor, transport_changed, wifi_timeout=None):
    while not usb.stop_event.is_set():
        try_wireless(networks, usb, monitor, transport_changed, wifi_timeout)
        if usb.stop_event.is_set():
            break
        transport_changed("USB")
        usb.run(idle_timeout=USB_RETRY_TIMEOUT)
        if not usb.stop_event.is_set():
            networks = [(config, TcpListener(config, listener.router, telemetry=monitor.receive,
                                         disconnected=monitor.disconnected))
                        for config, listener in networks]


def controller_config(config_path):
    local_config = Path(__file__).with_name("config.json")
    config_path = config_path or (local_config if local_config.is_file()
                                  else local_config.with_name("config.example.json"))
    return json.loads(config_path.read_text(encoding="utf-8"))


def wireless_listeners(config, router, monitor):
    fallback = config.get("fallback")
    candidates = [config]
    if fallback:
        alternate = {**config, **fallback}
        if fallback.get("wifi_profile") and "network_name" not in fallback:
            alternate.pop("network_name", None)
        if fallback.get("network_name") and "wifi_profile" not in fallback:
            alternate.pop("wifi_profile", None)
        candidates.append(alternate)
    return [(candidate, TcpListener(candidate, router, telemetry=monitor.receive,
                                 disconnected=monitor.disconnected)) for candidate in candidates]


def controller_transport(config_path, serial):
    config = controller_config(config_path)
    return configured_transport(config, serial)


def configured_transport(config, serial):
    router = Router(config["device_id"], Keyboard())
    monitor = LiveMonitor(config["device_id"])
    usb = SerialListener(serial or "auto", router, monitor)
    return router, monitor, usb, [] if serial else wireless_listeners(config, router, monitor)


def start_transport(networks, usb, monitor, transport_changed, *, wifi_timeout=None):
    worker = (threading.Thread(target=run_with_usb_fallback,
                               args=(networks, usb, monitor, transport_changed, wifi_timeout), daemon=True)
              if networks else threading.Thread(target=usb.run, daemon=True))
    worker.start()
    return worker


def lock_controller(device_id):
    if not isinstance(device_id, str) or not device_id:
        raise ValueError("device_id must be a nonempty string")
    key = sha256(device_id.encode("utf-8")).hexdigest()
    path = Path(gettempdir()) / f"motioncue-controller-{key}.lock"
    lock = QLockFile(str(path))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        if lock.error() == QLockFile.LockError.LockFailedError:
            raise RuntimeError(f"Motion Cue is already running for {device_id}. Close the other dashboard or main.py.")
        raise RuntimeError(f"Could not lock the controller for {device_id}: {lock.error().name}")
    return lock


def main(argv=None):
    parser = argparse.ArgumentParser(description="Open the Motion Cue desktop IMU and model studio")
    parser.add_argument("--config", type=Path, help="Use this device and Wi-Fi configuration")
    parser.add_argument("--user", help="Recording user ID. Defaults to the saved user or Windows account.")
    parser.add_argument("--serial", metavar="PORT", nargs="?", const="auto",
                        help="Use USB directly, with an optional port such as COM5")
    args = parser.parse_args(argv)
    if args.user is not None and not args.user.strip():
        parser.error("--user requires a nonblank recording user ID")
    settings = QSettings("MotionCue", "Studio")
    usb_only = bool(args.serial) or settings.value("usb_only", False, type=bool)
    try:
        config = controller_config(args.config)
        router, monitor, usb, networks = configured_transport(config, (args.serial or "auto") if usb_only else None)
        controller_lock = lock_controller(router.device_id)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        parser.error(str(exc))
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    window = Dashboard(router, monitor, settings, user=args.user.strip() if args.user else None)
    window.transport_mode.setCurrentIndex(int(usb_only))
    if args.serial:
        window.transport_mode.removeItem(0)
    switch_timer = QTimer(window)

    def launch_transport():
        window._live_transport = None
        window.set_transport((networks[0][0].get("network_name") or "Wi-Fi") if networks else "USB")
        return start_transport(networks, usb, monitor, window.transport_changed.emit)

    worker = launch_transport()

    def request_switch():
        if window.transport_mode.currentData() == usb_only:
            return
        window._transport_switching = True
        usb.stop_event.set()
        window.refresh()
        switch_timer.start(50)

    def finish_switch():
        nonlocal worker, networks, usb_only
        if worker.is_alive():
            return
        switch_timer.stop()
        usb_only = window.transport_mode.currentData()
        try:
            networks = [] if usb_only else wireless_listeners(config, router, monitor)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            usb_only = True
            networks = []
            window.transport_mode.setCurrentIndex(1)
            window.error.setText(f"Could not start automatic mode: {exc}")
        settings.setValue("usb_only", usb_only)
        usb.stop_event.clear()
        window._transport_switching = False
        worker = launch_transport()

    window.transport_mode.activated.connect(request_switch)
    switch_timer.timeout.connect(finish_switch)
    try:
        window.showMaximized()
        return app.exec()
    finally:
        switch_timer.stop()
        window.timer.stop()
        window.tilt.animation.stop()
        usb.stop_event.set()
        worker.join()
        usb.close()
        monitor.clear_model()
        controller_lock.unlock()


if __name__ == "__main__":
    sys.exit(main())
# Generated by Codex

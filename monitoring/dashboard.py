"""Native local IMU/model studio: python monitoring/dashboard.py."""
import argparse
from collections import deque
from getpass import getuser
import json
import math
from pathlib import Path
import sys
import threading
import time

from PySide6.QtCore import QPointF, QRectF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient, QShortcut
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from monitoring.six_seven import SixSevenOverlay
from monitoring.event_router import Router
from monitoring.keyboard_output import Keyboard
from monitoring.local_broker import run_with_broker
from monitoring.live import FEATURE_VERSION, LABELS, ROOT, LiveMonitor, ModelApprovalRequired, saved_episodes
from monitoring.mqtt_listener import Listener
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
        self.models.currentIndexChanged.connect(lambda _: self.load_selected_model(confirm=True))
        left_layout.addWidget(self.models)
        self.reload = QPushButton("Refresh model library")
        self.reload.setObjectName("quiet")
        self.reload.clicked.connect(self.refresh_models)
        left_layout.addWidget(self.reload, alignment=Qt.AlignmentFlag.AlignLeft)
        self.model_info = text_label("No model loaded. Add a trained .pkl to models/.", "modelState")
        left_layout.addWidget(self.model_info)
        self.divider(left_layout)
        left_layout.addWidget(text_label("Fine tuning", "section"))
        form = QFormLayout()
        form.setVerticalSpacing(12)
        self.threshold = self.spin(0, 1, .75, .05, "")
        self.acceleration = self.spin(.61, 10, 1.2, .1, " m/s²")
        self.rotation = self.spin(.36, 10, .7, .05, " rad/s")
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
        title = QHBoxLayout()
        title.addStretch()
        self.signal = text_label("Waiting for device", "pill")
        title.addWidget(self.signal)
        center.addLayout(title)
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
        self.presentation = QPushButton("Presentation mode · Off")
        self.presentation.setObjectName("presentationToggle")
        self.presentation.setCheckable(True)
        self.presentation.setAccessibleName("Enable presentation keyboard injection")
        self.presentation.setToolTip("Enable, focus your slideshow, then twist to arm. Requires a trained firmware model.")
        self.presentation.toggled.connect(self.toggle_presentation)
        right_layout.addWidget(self.presentation)
        self.divider(right_layout)
        right_layout.addWidget(text_label("Connection & health", "section"))
        right_layout.addWidget(text_label(router.device_id, "muted"))
        self.metrics = {}
        for group in (("MQTT Broker", "Controller", "Telemetry"),
                      ("Sample rate", "Expected rate", "Last sample", "Samples received"),
                      ("Data gaps", "Invalid batches", "Inference skips", "Device mode"),
                      ("Last gesture", "Confidence", "Feature version")):
            self.divider(right_layout)
            for name in group:
                line = QHBoxLayout()
                line.addWidget(text_label("Connection" if name == "MQTT Broker" else name, "muted"))
                value = text_label("—", "metric")
                value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                line.addWidget(value)
                self.metrics[name] = value
                right_layout.addLayout(line)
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
        self.reload.setEnabled(False)
        self.run_task("library", lambda: sorted((ROOT / "models").rglob("*.pkl")))

    def populate_models(self, paths):
        selected = self.models.currentData() or self.settings.value("model", "")
        self.models.blockSignals(True)
        self.models.clear()
        self.models.addItem("Choose a model…", "")
        for path in paths:
            self.models.addItem(str(path.relative_to(ROOT / "models")), str(path))
        index = self.models.findData(selected)
        self.models.setCurrentIndex(max(0, index))
        self.models.blockSignals(False)
        self.load_selected_model()

    def load_selected_model(self, *, confirm=False):
        path = self.models.currentData()
        self.monitor.clear_model()
        if not path:
            self.model_info.setText("No model loaded. Add a trained .pkl to models/.")
            if confirm:
                self.settings.remove("model")
                self.settings.remove("model_sha256")
            return
        digest = (self.settings.value("model_sha256", "") or "") if path == self.settings.value("model", "") else ""
        self.start_model_load(path, digest, confirm)

    def start_model_load(self, path, digest, confirm):
        self._model_request = path, digest, confirm
        self.model_info.setText("Loading model…")
        self.models.setEnabled(False)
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
            self.models.blockSignals(True)
            self.models.setCurrentIndex(0)
            self.models.blockSignals(False)
            self.model_info.setText("Select the model to approve its current contents.")
        elif isinstance(result, Exception):
            action = dict(library="scan models", model="load model", save="save take",
                          analyze="review mining take", session="start session")
            self.error.setText(f"Could not {action[kind]}: {result}")
            if kind == "model":
                self.model_info.setText("Model could not be loaded. Choose another model.")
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
                                    else f"Model ready · {len(self.monitor.model.classes_)} classes · 55 features")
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
        return x, y, online and self.router.broker

    def apply_thresholds(self):
        self.monitor.configure(self.threshold.value(), self.acceleration.value(), self.rotation.value())
        for key, control in (("confidence", self.threshold), ("acceleration", self.acceleration),
                             ("rotation", self.rotation)):
            self.settings.setValue(key, control.value())

    def reset_thresholds(self):
        self.threshold.setValue(self.monitor.default_threshold)
        self.acceleration.setValue(1.2)
        self.rotation.setValue(.7)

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
        self.presentation.setChecked(False)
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

    def refresh(self):
        host, live = self.router.snapshot(), self.monitor.snapshot()
        if self.presentation.isChecked() and (not host["broker"] or not host["keyboard_enabled"] or live["recording_state"] != "idle"):
            self.presentation.setChecked(False)
        self.presentation.setEnabled(sys.platform == "win32" and host["broker"] and live["recording_state"] == "idle")
        if not host["broker"] and live["online"]:
            self.monitor.disconnected()
            live = self.monitor.snapshot()
        if self.sidebar.property("powered") != live["online"]:
            for widget in (self.sidebar, *self.sidebar.findChildren(QWidget)):
                style_state(widget, "powered", live["online"])
        style_state(self.model_info, "active", self.monitor.model is not None)
        self.signal.setText("Live telemetry" if live["online"] else "Waiting for device")
        style_state(self.signal, "live", live["online"])
        self.prediction.setText(live["prediction"])
        local_effect = live["prediction"] == "67" and live["predicted_at"] != self._last_effect_prediction
        event = host["history"][0] if host["history"] else None
        device_effect = event and event["gesture"] == "67" and event["outcome"] == "effect" and event is not self._last_effect_event
        if local_effect or device_effect:
            self.six_seven.flash()
        self._last_effect_prediction = live["predicted_at"]
        self._last_effect_event = event
        active_prediction = live["online"] and live["prediction"] not in ("Idle", "Other")
        style_state(self.prediction, "active", active_prediction)
        info = f"{live['confidence']:.0%} confidence" if active_prediction else ""
        self.prediction_info.setText(info)
        self.prediction_info.setVisible(bool(info))
        self.tilt.set_motion(*self.motion_pose())
        self.angles.setText(f"Roll  {live['roll']:+.1f}°      Pitch  {live['pitch']:+.1f}°"
                            if live["online"] else "Roll  —      Pitch  —")
        values = {"MQTT Broker": "Connected" if host["broker"] else "Offline",
                  "Controller": "Connected" if host["online"] else "Waiting",
                  "Telemetry": "Streaming" if live["online"] else "No signal",
                  "Sample rate": f"{live['rate']:.1f} Hz" if live["online"] else "—",
                  "Expected rate": f"{live['nominal']:g} Hz" if live["nominal"] else "—",
                  "Last sample": f"{live['age']:.1f}s ago" if live["age"] is not None else "—",
                  "Samples received": f"{live['total']:,}", "Data gaps": str(live["gaps"]),
                  "Invalid batches": str(live["invalid"]),
                  "Inference skips": str(live["inference_skips"]),
                  "Device mode": "Armed" if host["online"] and host["armed"] else "Disarmed",
                  "Last gesture": live["history"][0]["gesture"] if live["history"] else "—",
                  "Confidence": f"{live['confidence']:.0%}" if live["confidence"] is not None else "—",
                  "Feature version": str(FEATURE_VERSION)}
        for name, value in values.items():
            self.metrics[name].setText(value)
            accent = ((name in ("MQTT Broker", "Controller", "Telemetry", "Device mode")
                       and value in ("Connected", "Streaming", "Armed"))
                      or (name == "Sample rate" and live["online"])
                      or (name in ("Last gesture", "Confidence") and active_prediction))
            warning = name in ("Data gaps", "Invalid batches", "Inference skips") and value != "0"
            style_state(self.metrics[name], "accent", accent or warning)
        self.history.setText("\n".join(f"{item['time']}     {item['gesture']}     {item['confidence']:.0%}"
                                      for item in live["history"][:3])
                             or "")
        state = live["recording_state"]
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
        for control in (self.threshold, self.acceleration, self.rotation, self.reset):
            control.setEnabled(idle and "model" not in self._jobs)
        self.record.setVisible(state == "idle")
        self.session_button.setVisible(idle)
        self.session_button.setEnabled(idle and not opening)
        self.session_button.setText("Opening…" if opening else "End session" if self.active_session else "Start session")
        self.stop.setVisible(state == "recording")
        self.save.setVisible(state == "review")
        self.discard.setVisible(state != "idle")
        self.record.setEnabled(idle and self.active_session is not None and live["online"] and host["broker"]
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

    def toggle_presentation(self, enabled):
        with self.router.lock:
            self.router.reset()
            self.router.keyboard = Keyboard(enabled)
        self.presentation.setText("Presentation mode · On" if enabled else "Presentation mode · Off")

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
        self.presentation.setChecked(False)
        self.timer.stop()
        self.six_seven.hide()
        self.tilt.animation.stop()
        self._closed = True
        self.monitor.clear_model()
        self.settings.sync()
        event.accept()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Open the Motion Cue desktop IMU and model studio")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.example.json"))
    parser.add_argument("--user", help="Recording user ID. Defaults to the saved user or Windows account.")
    parser.add_argument("--serial", metavar="PORT", nargs="?", const="auto",
                        help="Read the ESP32 over USB (COMx, or auto-detect with no value)")
    args = parser.parse_args(argv)
    if args.user is not None and not args.user.strip():
        parser.error("--user requires a nonblank recording user ID")
    try:
        config = json.loads(args.config.read_text(encoding="utf-8"))
        router = Router(config["device_id"], Keyboard())
        monitor = LiveMonitor(config["device_id"])
        if args.serial:
            from monitoring.serial_listener import SerialListener
            listener = SerialListener(args.serial, router, monitor)
        else:
            listener = Listener(config, router, telemetry=monitor.receive, disconnected=monitor.disconnected)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        parser.error(str(exc))
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    window = Dashboard(router, monitor, user=args.user.strip() if args.user else None)
    worker = (threading.Thread(target=listener.run, daemon=True) if args.serial else
              threading.Thread(target=run_with_broker, args=(config, listener), daemon=True))
    worker.start()
    try:
        window.showMaximized()
        return app.exec()
    finally:
        window.timer.stop()
        window.tilt.animation.stop()
        monitor.clear_model()
        listener.stop_event.set()
        worker.join()
        listener.close()


if __name__ == "__main__":
    sys.exit(main())
# Generated by Codex

"""Brief, non-activating desktop feedback for the 67 gesture."""
import ctypes
import math
import sys
from pathlib import Path

from PySide6.QtCore import QVariantAnimation, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QLabel


class SixSevenOverlay(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet("background: transparent;")
        self.setAccessibleName("6 7 detected")
        image = QPixmap(str(Path(__file__).with_name("67.png")))
        self.source = image.copy(QRegion(image.mask()).boundingRect())
        self.shake = 0
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(800)
        self.animation.valueChanged.connect(self.update)
        self.animation.finished.connect(self.hide)

    def flash(self):
        if self.source.isNull():
            return
        self.animation.stop()
        parent = self.parentWidget()
        screen = (parent.screen() if parent else
                  QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen())
        area = screen.availableGeometry()
        scale = min(8, area.width() / self.source.width(), (area.height() - 24) / self.source.height())
        previous_shake = min(36, (area.height() - (self.source.size() * scale).height()) // 2)
        image = self.source.scaled(self.source.size() * (scale * .85), Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
        amplitude = min(previous_shake * 1.2, (area.height() - image.height()) // 2)
        self.shake = math.ceil(amplitude)
        self.setPixmap(image)
        self.setFixedSize(image.width(), image.height() + 2 * self.shake)
        animate = ctypes.c_int(1)
        if sys.platform == "win32":
            ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(animate), 0)
        for step in range(65):
            offset = amplitude * math.sin(step * math.pi / 8) if animate.value else 0.
            self.animation.setKeyValueAt(step / 64, offset)
        self.move(area.center() - self.rect().center())
        self.show()
        self.animation.start()

    def paintEvent(self, event):
        painter = QPainter(self)
        image = self.pixmap()
        split = image.width() // 2
        offset = round(self.animation.currentValue() or 0)
        painter.drawPixmap(0, self.shake + offset, image, 0, 0, split, image.height())
        painter.drawPixmap(split, self.shake - offset, image, split, 0, image.width() - split, image.height())

    def hideEvent(self, event):
        self.animation.stop()
        super().hideEvent(event)

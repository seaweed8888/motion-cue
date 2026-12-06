"""Brief, non-activating desktop feedback for the 67 gesture."""
import ctypes
import math
import sys
from pathlib import Path

from PySide6.QtCore import QVariantAnimation, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QLabel


class SixSevenOverlay(QLabel):
    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet("background: transparent;")
        self.setAccessibleName("6 7 detected")
        self.setPixmap(QPixmap(str(Path(__file__).parent / "web" / "67.png")))
        self.setFixedSize(self.pixmap().width(), self.pixmap().height() + 72)
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(800)
        self.animation.valueChanged.connect(self.update)
        self.animation.finished.connect(self.hide)

    def flash(self):
        self.animation.stop()
        center = self.parentWidget().screen().availableGeometry().center() - self.rect().center()
        animate = ctypes.c_int(1)
        if sys.platform == "win32":
            ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(animate), 0)
        for step in range(65):
            offset = 36 * math.sin(step * math.pi / 8) if animate.value else 0.
            self.animation.setKeyValueAt(step / 64, offset)
        self.move(center)
        self.show()
        self.animation.start()

    def paintEvent(self, event):
        painter = QPainter(self)
        image = self.pixmap()
        split = image.width() // 2
        offset = round(self.animation.currentValue() or 0)
        painter.drawPixmap(0, 36 + offset, image, 0, 0, split, image.height())
        painter.drawPixmap(split, 36 - offset, image, split, 0, image.width() - split, image.height())

    def hideEvent(self, event):
        self.animation.stop()
        super().hideEvent(event)

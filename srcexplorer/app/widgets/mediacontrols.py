"""EXPLORE surface. Shared native transport behavior: exact seeking and
explicit disabled icons."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QSlider, QStyle, QStyleOptionSlider
from ...theme.icons import load


def transport_icon(role, tokens):
    icon = QIcon(load(role, 16, tokens.text.primary))
    icon.addPixmap(load(role, 16, tokens.text.disabled).pixmap(16, 16), QIcon.Mode.Disabled)
    return icon


def clock(milliseconds):
    seconds = max(0, int(milliseconds) // 1000)
    return "%d:%02d" % (seconds // 60, seconds % 60)


class SeekSlider(QSlider):
    """A timeline click selects time; keyboard arrows retain native stepping."""

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setTracking(False)
        self._drag_offset = 0

    def _geometry(self):
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        groove = self.style().subControlRect(QStyle.ComplexControl.CC_Slider, option,
                                             QStyle.SubControl.SC_SliderGroove, self)
        handle = self.style().subControlRect(QStyle.ComplexControl.CC_Slider, option,
                                             QStyle.SubControl.SC_SliderHandle, self)
        return option, groove, handle

    def _at(self, point):
        option, groove, handle = self._geometry()
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(),
            round(point.x() - self._drag_offset - groove.x() - handle.width() / 2),
            max(1, groove.width() - handle.width()), option.upsideDown)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            _option, _groove, handle = self._geometry()
            self._drag_offset = (event.position().x() - handle.center().x()
                                 if handle.contains(event.position().toPoint()) else 0)
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.setSliderDown(True)
            self.setSliderPosition(self._at(event.position()))
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setSliderPosition(self._at(event.position()))
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            self.setSliderPosition(self._at(event.position()))
            value = self.sliderPosition()
            self.setSliderDown(False)
            self.setValue(value)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

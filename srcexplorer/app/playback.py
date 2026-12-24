"""EXPLORE surface. Shared audio session: worker decoding, native transport on
the GUI thread."""
from __future__ import annotations

import threading
import weakref

from PySide6.QtCore import QObject, Qt, QTimer, Signal, QSize, QBuffer, QIODevice, QUrl
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QLabel, QSizePolicy, QWidget, QToolButton, QSlider

from ..adapter import tasks_preview
from .widgets.mediacontrols import SeekSlider, transport_icon


#: `srcsdk.core.preview.HALVES`: rows that play one channel of another row.
CHANNELS = "Separate channels"


class NativeAudioTransport(QObject):
    """Retain a seekable WAV buffer while Qt owns playback and pause position."""

    finished = Signal()
    failed = Signal(str)
    capabilities_changed = Signal()

    def __init__(self, parent=None, *, audio_output=True):
        super().__init__(parent)
        from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self) if audio_output else None
        if self.output is not None:
            self.player.setAudioOutput(self.output)
        self.buffer = None
        self.player.mediaStatusChanged.connect(self._status)
        self.player.errorOccurred.connect(lambda _code, message: self.failed.emit(message))
        self.player.seekableChanged.connect(lambda *_: self.capabilities_changed.emit())
        self.player.durationChanged.connect(lambda *_: self.capabilities_changed.emit())

    def _status(self, status):
        from PySide6.QtMultimedia import QMediaPlayer
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.finished.emit()

    def start(self, wav, loop=False):
        self.stop()
        self.buffer = QBuffer(self)
        self.buffer.setData(wav)
        self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self.set_loop(loop)
        self.player.setSourceDevice(self.buffer, QUrl("file:///src-preview.wav"))
        self.player.play()

    def stop(self):
        self.player.stop()
        self.player.setSource(QUrl())
        if self.buffer is not None:
            self.buffer.close()
            self.buffer.deleteLater()
            self.buffer = None

    def pause(self):
        self.player.pause()

    def resume(self):
        self.player.play()

    def set_loop(self, enabled):
        self.player.setLoops(-1 if enabled else 1)

    def seek(self, seconds):
        if self.seekable:
            self.player.setPosition(round(seconds * 1000))

    @property
    def seekable(self):
        return self.player.isSeekable()

    def set_volume(self, value):
        if self.output is not None:
            self.output.setVolume(value)

    def set_muted(self, muted):
        if self.output is not None:
            self.output.setMuted(muted)

    @property
    def volume_available(self):
        return self.output is not None

    @property
    def position(self):
        return self.player.position() / 1000.0


class PlaybackController(QObject):
    """The sole audio state for this window; no document owns playback."""

    changed = Signal()

    def __init__(self, bridge, parent=None, *, transport=None):
        super().__init__(parent)
        self.bridge = bridge
        self.asset = None
        self.index = -1
        self.label = ""
        self.summary = ""
        self.state = "idle"
        self.message = ""
        self._request = threading.Event()
        self._task = None
        self.loop = False
        self.autoplay = False
        self.volume = 1.0
        self.muted = False
        self._row_sets = {}
        self._duration = 0.0
        self._clock = QTimer(self)
        self._clock.setInterval(250)
        self._clock.timeout.connect(self._tick)
        # A transport can be injected by silent tests/captures. Production
        # creates the native output only on an explicit Play request.
        self._transport = transport
        if transport is not None:
            self._connect_transport()

    def _connect_transport(self):
        self._transport.finished.connect(self._finished)
        self._transport.failed.connect(self._failed)
        # An injected silent transport may declare no capability signal. The
        # connection is spelled on the attribute itself so the signal census
        # (`test_viewmodel_census`, RC-B13), which reads the source, sees
        # this listener; a `getattr` alias hid it (2026-12-11).
        if hasattr(self._transport, "capabilities_changed"):
            self._transport.capabilities_changed.connect(self.changed)

    def _finished(self):
        if self.state in ("playing", "paused"):
            advance = self.autoplay and self.state == "playing"
            self._clock.stop()
            self.state = "finished"
            self.message = "Finished %s." % self.label
            asset, index, request = self.asset, self.index, self._request
            target = self._adjacent(1) if advance else None
            wrapped = advance and target is None and self.loop
            if wrapped:
                rows = self._playable_rows()
                target = rows[0] if rows else None
            self.changed.emit()
            if target is not None:
                def advance_bank():
                    if (self.state == "finished" and self.asset is asset and self.index == index
                            and self._request is request and not request.is_set() and self.autoplay
                            and (not wrapped or self.loop)):
                        self.play(asset, target[0], target[1])
                QTimer.singleShot(0, advance_bank)

    def _failed(self, message):
        if self.state in ("playing", "paused", "decoding"):
            self._clock.stop()
            self.state = "error"
            self.message = "Could not play %s: %s" % (self.label, message)
            self.changed.emit()

    def play(self, asset, index, label=""):
        self.stop()
        self.asset, self.index = asset, index
        self.label = label or "Audio"
        self.summary = ""
        self._duration = 0.0
        self.state = "decoding"
        self.message = "Reading %s…" % self.label
        request = self._request = threading.Event()
        self.changed.emit()

        def run(_surface):
            return tasks_preview.decode_audio(asset, index,
                                              lambda: not request.is_set())

        def done(answer):
            if request.is_set() or request is not self._request or answer is None:
                return
            wav, source_label, summary, duration = answer
            self.label = label or source_label or self.label
            self.summary = summary
            self.state = "playing"
            self.message = "Playing %s  (%s)" % (self.label, self.summary)
            self._duration = duration
            try:
                if self._transport is None:
                    self._transport = NativeAudioTransport(self)
                    self._connect_transport()
                self._transport.start(wav, self.loop and not self.autoplay)
                self._transport.set_volume(self.volume)
                self._transport.set_muted(self.muted)
            except Exception as exc:  # unavailable device/backend is inline
                failed(exc)
                return
            if self.state == "playing":
                self._clock.start()
            self.changed.emit()

        def failed(exc):
            if request.is_set() or request is not self._request:
                return
            self.state = "error"
            self.message = "Could not play %s: %s" % (self.label, exc)
            self.changed.emit()

        if self.bridge is None:
            try:
                done(run(None))
            except Exception as exc:                           # noqa: BLE001
                failed(exc)
        else:
            self._task = self.bridge.run(run, name="play %s" % self.label,
                            key="audio-playback", on_done=done,
                            on_error=failed, cancellable=True)

    def restart(self):
        if self.asset is not None and self.index >= 0:
            self.play(self.asset, self.index, self.label)

    def register_rows(self, asset, rows):
        """Retain the declared source order/labels; table sorting is separate."""
        try:
            reference = weakref.ref(asset)
        except TypeError:
            reference = lambda: asset
        self._row_sets[id(asset)] = (reference, tuple(
            (r.index, r.label, r.playable, getattr(r, "group", "") == CHANNELS)
            for r in rows))
        while len(self._row_sets) > 16:
            del self._row_sets[next(iter(self._row_sets))]

    def _playable_rows(self):
        if self.asset is None:
            return ()
        known = self._row_sets.get(id(self.asset))
        rows = known[1] if known and known[0]() is self.asset else tuple(
            (i, t.label, bool(getattr(t, "playable", True)), False)
            for i, t in enumerate(getattr(self.asset, "audio", ())))
        rows = tuple(row for row in rows if row[2])
        # One channel of a sound is not the next sound: it is only reached
        # from another channel.
        if next((row[3] for row in rows if row[0] == self.index), False):
            return rows
        return tuple(row for row in rows if not row[3])

    def _adjacent(self, step):
        rows = self._playable_rows()
        position = next((i for i, r in enumerate(rows) if r[0] == self.index), -1)
        target = position + step
        return rows[target] if position >= 0 and 0 <= target < len(rows) else None

    @property
    def can_autoplay(self):
        return len(self._playable_rows()) > 1

    @property
    def can_previous(self):
        return self._adjacent(-1) is not None

    @property
    def can_next(self):
        return self._adjacent(1) is not None

    def previous(self):
        target = self._adjacent(-1)
        if target:
            self.play(self.asset, target[0], target[1])

    def next(self):
        target = self._adjacent(1)
        if target:
            self.play(self.asset, target[0], target[1])

    @property
    def duration(self):
        return self._duration

    @property
    def seekable(self):
        return (self.state in ("playing", "paused") and self._transport is not None
                and bool(getattr(self._transport, "seekable", False)))

    def seek(self, seconds):
        if self.seekable:
            self._transport.seek(max(0.0, min(float(seconds), self._duration)))
            self.changed.emit()

    @property
    def volume_available(self):
        return self._transport is not None and bool(getattr(self._transport, "volume_available", False))

    def set_volume(self, value):
        self.volume = max(0.0, min(float(value), 1.0))
        if self.volume_available:
            self._transport.set_volume(self.volume)
        self.changed.emit()

    def set_muted(self, muted):
        self.muted = bool(muted)
        if self.volume_available:
            self._transport.set_muted(self.muted)
        self.changed.emit()

    def stop(self):
        self._request.set()
        cancel = getattr(self._task, "cancel", None)
        if cancel is not None:
            cancel()
        self._clock.stop()
        if self._transport is not None:
            self._transport.stop()
        if self.asset is not None:
            self.state = "stopped"
            self.message = "Stopped."
            self.changed.emit()

    def dismiss(self):
        self.stop()
        self.asset = None
        self.index = -1
        self.label = self.summary = self.message = ""
        self.state = "idle"
        self.changed.emit()

    def set_loop(self, enabled):
        self.loop = bool(enabled)
        if self._transport is not None:
            self._transport.set_loop(self.loop and not self.autoplay)
        self.changed.emit()

    def set_autoplay(self, enabled):
        """Advance playable source rows; Loop then repeats the whole bank.

        This changes the current transport loop without decoding or replacing
        its retained buffer. Manual navigation still does not wrap.
        """
        self.autoplay = bool(enabled)
        if self._transport is not None:
            self._transport.set_loop(self.loop and not self.autoplay)
        self.changed.emit()

    def give_way(self):
        """A movie starts: one player at a time. A sound that plays waits
        where it is, and one still being read does not begin."""
        if self.state == "playing":
            self.toggle_pause()
        elif self.state == "decoding":
            self.stop()

    def toggle_pause(self):
        if self.state == "playing":
            self._transport.pause()
            self._clock.stop()
            self.state = "paused"
            self.message = "Paused %s." % self.label
        elif self.state == "paused":
            self._transport.resume()
            self._clock.start()
            self.state = "playing"
            self.message = "Playing %s  (%s)" % (self.label, self.summary)
        else:
            return
        self.changed.emit()

    def _tick(self):
        # The native media-status event owns completion; elapsed time cannot
        # finish a suspended track or count buffering time as heard audio.
        self.changed.emit()

    @property
    def elapsed(self):
        if self.state not in ("playing", "paused") or self._transport is None:
            return 0.0
        return self._transport.position


class _Title(QLabel):
    """The sound's name, cut to the room that is left for it."""

    def minimumSizeHint(self):                               # noqa: N802
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, _event):                            # noqa: N802
        painter = QPainter(self)
        self.style().drawItemText(
            painter, self.rect(), int(Qt.AlignmentFlag.AlignLeft
                                      | Qt.AlignmentFlag.AlignVCenter),
            self.palette(), self.isEnabled(), self.fontMetrics().elidedText(
                self.text(), Qt.TextElideMode.ElideRight, self.width()),
            self.foregroundRole())


class CompactAudioPlayer(QWidget):
    """Persistent controls, kept visible after playback until another starts."""

    def __init__(self, controller, tokens, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("compactAudioPlayer")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAccessibleName("Audio player")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 7, 12, 7)
        lay.setSpacing(tokens.spacing.sm)
        self.title = _Title()
        self.title.setSizePolicy(QSizePolicy.Policy.Preferred,
                                 QSizePolicy.Policy.Preferred)
        self.title.setMaximumWidth(280)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self._controls = controls = lay
        controls.addWidget(self.title)
        def transport(label, role, callback, checkable=False):
            control = QToolButton()
            control.setText(label)
            control.setAccessibleName(label)
            control.setToolTip(label)
            control.setIconSize(QSize(16, 16))
            control.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            control.setFixedSize(30, 28)
            control.setCheckable(checkable)
            if not checkable:
                control.clicked.connect(callback)
            return control
        self.restart_button = transport("Restart", "restart", controller.restart)
        self.restart_button.setToolTip("Play this track from the beginning")
        self.stop_button = transport("Stop", "stop", controller.stop)
        self.pause_button = transport("Pause", "pause", controller.toggle_pause)
        self.previous_button = transport("Previous track", "chevron-left", controller.previous)
        self.next_button = transport("Next track", "chevron-right", controller.next)
        self.loop_button = transport("Loop", "refresh", None, True)
        self.loop_button.toggled.connect(controller.set_loop)
        self.autoplay_button = transport("Autoplay", "play", None, True)
        self.autoplay_button.toggled.connect(controller.set_autoplay)
        self.dismiss_button = transport("Dismiss player", "close", controller.dismiss)
        for control in (self.previous_button, self.restart_button, self.pause_button,
                        self.stop_button, self.next_button, self.loop_button, self.autoplay_button):
            controls.addWidget(control)
        self._timeline = timeline = lay
        self.time = QLabel("0:00 / 0:00")
        self.time.setAccessibleName("Audio elapsed and total time")
        timeline.addWidget(self.time)
        self.seek_slider = SeekSlider()
        self.seek_slider.setAccessibleName("Audio position")
        self.seek_slider.setMinimumWidth(80)
        self.seek_slider.setSingleStep(1000)
        self.seek_slider.setPageStep(10000)
        self.seek_slider.setTracking(False)
        self.seek_slider.valueChanged.connect(lambda value: controller.seek(value / 1000.0))
        timeline.addWidget(self.seek_slider, 1)
        self.mute_button = transport("Mute audio", "sound", None, True)
        self.mute_button.toggled.connect(controller.set_muted)
        timeline.addWidget(self.mute_button)
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setAccessibleName("Audio volume")
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setMaximumWidth(100)
        self.volume_slider.setMinimumWidth(60)
        self.volume_slider.valueChanged.connect(lambda value: controller.set_volume(value / 100.0))
        timeline.addWidget(self.volume_slider)
        lay.addWidget(self.dismiss_button)
        #: What gives way in a narrow window, the least needed first. In one of
        #: 1,000 pixels the first three buttons were outside the bar.
        self._spare = (self.volume_slider, self.autoplay_button,
                       self.loop_button, self.restart_button)
        self.set_tokens(tokens)
        controller.changed.connect(self._sync)
        self._sync()

    def minimumSizeHint(self):                               # noqa: N802
        """The room of what never gives way, so that the rest can."""
        hint = self.layout().minimumSize()
        gap = self.layout().spacing()
        return QSize(hint.width() - sum(
            control.minimumSizeHint().expandedTo(control.minimumSize()).width()
            + gap for control in self._spare if not control.isHidden()),
            hint.height())

    def resizeEvent(self, event):                            # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        for control in self._spare:
            control.show()
        for control in self._spare:
            if self.layout().totalMinimumSize().width() <= self.width():
                break
            control.hide()

    def set_tokens(self, tokens):
        """Refresh persistent transport chrome when the host theme changes."""
        self.tokens = tokens
        self.setStyleSheet("#compactAudioPlayer { border-top: 1px solid %s; }" % tokens.divider)
        self.layout().setSpacing(tokens.spacing.sm)
        self._controls.setSpacing(tokens.spacing.xs)
        self._timeline.setSpacing(tokens.spacing.sm)
        for control, role in ((self.restart_button, "restart"),
                              (self.stop_button, "stop"),
                              (self.pause_button, "play" if self.controller.state == "paused" else "pause"),
                              (self.previous_button, "chevron-left"),
                              (self.next_button, "chevron-right"),
                              (self.mute_button, "muted" if self.controller.muted else "sound"),
                              (self.loop_button, "refresh"),
                              (self.autoplay_button, "play"),
                              (self.dismiss_button, "close")):
            control.setIcon(transport_icon(role, tokens))
            control.setProperty("iconRole", role)

    def _sync(self):
        c = self.controller
        self.setVisible(c.asset is not None)
        status = c.state.capitalize()
        self.title.setText("%s · %s" % (c.label, status))
        self.title.setToolTip(c.message)
        self.title.setAccessibleName(c.message)
        self.restart_button.setEnabled(c.asset is not None
                                       and c.state != "decoding")
        self.stop_button.setEnabled(c.state in ("playing", "paused", "decoding"))
        self.pause_button.setEnabled(c.state in ("playing", "paused"))
        pause_label = "Resume" if c.state == "paused" else "Pause"
        self.pause_button.setText(pause_label)
        self.pause_button.setAccessibleName(pause_label)
        self.pause_button.setToolTip(pause_label)
        self.pause_button.setIcon(transport_icon("play" if c.state == "paused" else "pause", self.tokens))
        self.loop_button.blockSignals(True)
        self.loop_button.setChecked(c.loop)
        self.loop_button.blockSignals(False)
        self.loop_button.setToolTip("Repeat every sound of this file" if c.autoplay else "Repeat this sound")
        self.autoplay_button.blockSignals(True)
        self.autoplay_button.setChecked(c.autoplay)
        self.autoplay_button.blockSignals(False)
        self.autoplay_button.setEnabled(c.can_autoplay)
        self.autoplay_button.setToolTip("Play the next sound of this file when one ends; with Loop, repeat them all"
                                       if c.can_autoplay else "Autoplay needs a file with two or more sounds")
        self.previous_button.setEnabled(c.can_previous)
        self.next_button.setEnabled(c.can_next)
        def clock(seconds):
            value = max(0, int(seconds))
            return "%d:%02d" % (value // 60, value % 60)
        self.time.setText("%s / %s" % (clock(c.elapsed), clock(c.duration)))
        self.seek_slider.blockSignals(True)
        self.seek_slider.setRange(0, round(c.duration * 1000))
        if not self.seek_slider.isSliderDown():
            self.seek_slider.setValue(round(c.elapsed * 1000))
        self.seek_slider.blockSignals(False)
        self.seek_slider.setEnabled(c.seekable)
        self.seek_slider.setToolTip("Move to another moment of this sound" if c.seekable else
                                   "You can move through the sound once it has loaded")
        self.volume_slider.blockSignals(True)
        self.volume_slider.setValue(round(c.volume * 100))
        self.volume_slider.blockSignals(False)
        self.volume_slider.setEnabled(c.volume_available)
        self.volume_slider.setToolTip("Audio volume: %d%%" % round(c.volume * 100)
                                     if c.volume_available else "No audio output is attached")
        self.mute_button.blockSignals(True)
        self.mute_button.setChecked(c.muted)
        self.mute_button.blockSignals(False)
        self.mute_button.setEnabled(c.volume_available)
        role = "muted" if c.muted else "sound"
        self.mute_button.setProperty("iconRole", role)
        self.mute_button.setIcon(transport_icon(role, self.tokens))
        action = "Unmute audio" if c.muted else "Mute audio"
        self.mute_button.setAccessibleName(action)
        self.mute_button.setToolTip(action if c.volume_available else "No audio output is attached")

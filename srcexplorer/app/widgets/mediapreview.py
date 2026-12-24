"""EXPLORE surface. What the file looks like and sounds like: rasters and
waves.

The third preview kind — the untextured scene — already has a widget
(``scene_view``), so this module covers the two slice D adds:

* :class:`ImagePreview` — the image tracks a codec produced, drawn from the
  RGBA the adapter handed over. A car carries eight (its paint atlas and seven
  swatches, measured on ``CAR1.BGV``), a ``.TXD`` carries hundreds, so the
  tracks are a list beside the picture rather than a wall of thumbnails.
* :class:`AudioPreview` — the wave list with the codec's own columns and its
  playable flag, and *Play* / *Stop* which go through the adapter on a worker
  (decoding a wave is ``O(bytes)``: 0.37 s per MiB documented, and a music
  bank is 176 MB, so pressing Play must never be a UI-thread call).

Neither widget decides whether something is playable or viewable — both flags
are the codec's, carried on the adapter's rows.
"""
from __future__ import annotations

import time
from typing import Callable, Sequence

import shiboken6
from PySide6.QtCore import Qt, Signal, QTimer, QUrl, QEvent, QSize
from PySide6.QtGui import QImage, QPixmap, QPainter
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QVBoxLayout, QWidget, QSlider, QSizePolicy)

from ...kindnames import remark
from ...theme.tokens import Tokens
from ..viewmodels.rows import TableModel
from .basic import button, caption, chip_row, secondary
from .datatable import DataTable
from .mediacontrols import SeekSlider, transport_icon, clock

#: The picture's box. 256 px is every shipped PS2 vehicle raster's own size
#: (b3 roster measurement), so a car's paint is drawn 1:1 and nothing larger
#: pushes the page's sections below the fold at 720 px.
IMAGE_BOX = 256


from .imagepreview import ImagePreview


class _AudioTableModel(TableModel):
    """Transport cells expose their action to assistive technology too."""

    def __init__(self, owner, columns, rows, numeric=()):
        super().__init__(("Play",) + tuple(columns), rows, numeric=numeric)
        self.owner = owner

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and index.column() == 0:
            from ...theme.icons import load
            row = index.row()
            active = self.owner._is_active(row)
            action = "Stop" if active else "Play"
            label = self.owner._rows[row].label
            if role == Qt.ItemDataRole.DecorationRole:
                return load("stop" if active else "play", 16,
                            self.owner.tokens.text.primary)
            if role in (Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole,
                        Qt.ItemDataRole.AccessibleDescriptionRole):
                if not self.owner._rows[row].playable or self.owner._blocked:
                    return "Unavailable: %s. %s" % (label, remark(self.owner._rows[row].note) or self.owner._reason)
                return "%s %s (Space or Enter)" % (action, label)
            if role == Qt.ItemDataRole.DisplayRole:
                return ""
        return super().data(index, role)


#: What the list says about a sound besides its name, most telling first.
#: ``values`` are the codec's columns by their place in ``AUDIO_COLUMNS``.
_WORDS, _KIND = "What it is", "Kind"
_FACTS = ("Duration", "Codec", "Rate", "Ch", "Bytes", "3D")
_LEFT_FACTS = ("Codec",)
#: A window that is not in *Advanced* leaves these out, and spells the rest.
_EXPERT_FACTS = ("Codec", "Bytes")
_SPELLED = {"Ch": "Channels"}
from ..playback import CHANNELS as _CHANNELS                   # noqa: E402


def _last_heading(values):
    """The codecs share one last column for what is special about a sound: its
    place in 3D, that it loops, or the room a replacement has."""
    values = values - {""}
    return "3D" if values <= {"yes"} else \
        "Loop" if values <= {"looped"} else "Notes"


def _widest(rows, columns):
    """The column that gets the room left over: the words, or the names where
    those are longer (songs, with artist and title). Column 0 is Play."""
    longest = lambda field: max((len(getattr(r, field, "") or "")  # noqa: E731
                                 for r in rows), default=0)
    return 2 if _WORDS in columns and longest("words") >= longest("label") \
        else 1


def _sound_table(rows, headings, advanced=True):
    """``(columns, cells, numeric)`` of the list. A column that would be empty
    on every row is left out: most banks say nothing in "3D", and a file of
    one sound has no kinds."""
    columns, picks = ["Sound"], [lambda r: r.label]
    if any(getattr(r, "words", "") for r in rows):
        columns.append(_WORDS)
        picks.append(lambda r: r.words)
    if any(getattr(r, "group", "") for r in rows):
        columns.append(_KIND)
        picks.append(lambda r: r.group)
    numeric = []
    for name in _FACTS:
        if name in _EXPERT_FACTS and not advanced:
            continue
        at = headings.index(name) - 1
        if any(len(r.values) > at and r.values[at] not in ("", "-")
               for r in rows):
            if name not in _LEFT_FACTS:
                numeric.append(len(columns) + 1)
            columns.append((name if advanced else _SPELLED.get(name, name))
                           if name != "3D" else _last_heading(
                {r.values[at] for r in rows if len(r.values) > at}))
            picks.append(lambda r, i=at: r.values[i]
                         if len(r.values) > i else "")
    return columns, [("",) + tuple(p(r) for p in picks) for r in rows], \
        tuple(numeric)


class AudioPreview(QWidget):
    """The wave list, with Play and Stop going through the adapter."""

    def __init__(self, rows: Sequence, tokens: Tokens, *,
                 play: Callable[[int], None], stop: Callable[[], None],
                 limitation: str = "", about: str = "", parent=None,
                 advanced: bool = True) -> None:
        super().__init__(parent)
        self.tokens = tokens
        self._advanced = advanced
        self._rows = list(rows)
        self._play = play
        self._stop = stop
        self._controller = None
        self._asset = None
        self._current = 0 if self._rows else -1
        playable = any(r.playable for r in self._rows)
        self._blocked = bool(limitation) or not playable
        self._reason = limitation or ("" if playable else
                                     "None of the waves in this file decode yet.")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, tokens.spacing.sm, 0, 0)
        lay.setSpacing(tokens.spacing.sm)

        #: What the file is, in a sentence: a list of names alone does not say
        #: that they are the engine of one car.
        self.about = None
        if about:
            self.about = secondary(about)
            self.about.setWordWrap(True)
            self.about.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
            lay.addWidget(self.about)

        from ...adapter.tasks_preview import AUDIO_COLUMNS      # noqa: PLC0415
        columns, cells, numeric = _sound_table(self._rows, AUDIO_COLUMNS,
                                               advanced)
        model = _AudioTableModel(self, columns, cells, numeric)
        self.table = DataTable(model, tokens,
                               empty="This file holds no sounds.",
                               filterable=len(self._rows) > 12,
                               filter_hint="Filter sounds…",
                               stretch_column=_widest(self._rows, columns),
                               lead_width=360,
                               max_height=220)
        self.table.on_row_activated(self._row_chosen)
        self.table.view.setIconSize(QSize(16, 16))
        self.table.view.clicked.connect(self._cell_clicked)
        self.table.view.doubleClicked.connect(self._double_clicked)
        self.table.view.installEventFilter(self)
        from PySide6.QtWidgets import QHeaderView
        self.table.view.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.view.setColumnWidth(0, 40)
        self.table.set_expandable(True)
        lay.addWidget(self.table, 1000)

        #: Playback is off for the whole file: the system cannot play, or no
        #: wave in it decodes. A per-row flag decides the rest.
        self._blocked = bool(limitation) or not playable
        self.status = secondary("")
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        lay.addWidget(self.status)
        if any(getattr(r, "group", "") == _CHANNELS for r in self._rows):
            channels = secondary(
                "A row marked %s plays one part of a sound that also has a "
                "row of its own." % _CHANNELS)
            channels.setWordWrap(True)
            lay.addWidget(channels)
        if limitation:
            lay.addWidget(chip_row("unsupported", limitation, tokens))
        # A list of one sound is one row high, and what is under it stays there.
        lay.addStretch(1)
        if self._rows:
            self.table.select_source_row(0)

    # -- behavior ------------------------------------------------------------
    def set_player(self, play: Callable[[int], None]) -> None:
        """Replace the play callable after construction.

        The caller needs this widget to report back into, and the widget needs
        the caller to start the decode, so one of the two has to be wired
        second. This is that wire, named rather than assigned into.
        """
        self._play = play

    def bind_controller(self, controller, asset) -> None:
        """Observe the shell's playback state, including Stop from elsewhere."""
        self._controller, self._asset = controller, asset
        controller.register_rows(asset, self._rows)
        controller.changed.connect(self._sync_playback)
        self._sync_playback()

    def _sync_playback(self) -> None:
        controller = self._controller
        if controller is not None:
            if controller.asset is self._asset:
                self.status.setText(controller.message)
            model = self.table.model
            if self._rows:
                model.dataChanged.emit(model.index(0, 0), model.index(len(self._rows) - 1, 0))

    def _is_active(self, row):
        c = self._controller
        return (c is not None and c.asset is self._asset
                and 0 <= row < len(self._rows) and c.index == self._rows[row].index
                and c.state in ("playing", "paused", "decoding"))

    def _toggle_row(self, row):
        if not 0 <= row < len(self._rows):
            return
        self._current = row
        if self._is_active(row):
            self._stop_pressed()
        elif self._rows[row].playable and not self._blocked:
            self._play_pressed()

    def _cell_clicked(self, index):
        if index.column() == 0:
            self._toggle_row(self.table.proxy.mapToSource(index).row())

    def _double_clicked(self, index):
        # A double click on the action cell already generated a click. Do
        # not start/stop twice; elsewhere double click always starts a track.
        if index.column() != 0:
            self._row_chosen(self.table.proxy.mapToSource(index).row())
            self._play_pressed()

    def eventFilter(self, watched, event):
        if watched is self.table.view and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                index = self.table.view.currentIndex()
                if index.isValid():
                    self._toggle_row(self.table.proxy.mapToSource(index).row())
                    return True
        return super().eventFilter(watched, event)

    def _row_chosen(self, row: int) -> None:
        self._current = row
        if 0 <= row < len(self._rows):
            entry = self._rows[row]
            self.status.setText(entry.note if self._advanced else
                                entry.named if entry.playable
                                else remark(entry.note))

    def _play_pressed(self) -> None:
        if (0 <= self._current < len(self._rows)
                and self._rows[self._current].playable and not self._blocked):
            self.status.setText("Reading %s…"
                                % self._rows[self._current].label)
            self._play(self._rows[self._current].index)

    def _stop_pressed(self) -> None:
        self._stop()
        self.status.setText("Stopped.")

    def report(self, playback) -> None:
        """What the adapter said about the last *Play* (UXRN D9 — inline)."""
        if playback is None:
            return
        if playback.ok:
            self.status.setText("Playing %s  (%s)" % (playback.label,
                                                      playback.summary))
        else:
            self.status.setText(playback.sentence)


class _VideoPicture(QWidget):
    """Paint decoded frames in the existing widget surface, without a new GL window."""

    def __init__(self, sink, parent=None):
        super().__init__(parent)
        self._sink = sink
        self._frame = QImage()
        sink.videoFrameChanged.connect(self._receive)

    def videoSink(self):
        return self._sink

    def _receive(self, frame):
        if frame.isValid():
            self._frame = frame.toImage().copy()
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        if not self._frame.isNull():
            size = self._frame.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            x, y = (self.width() - size.width()) // 2, (self.height() - size.height()) // 2
            painter.drawImage(x, y, self._frame.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                                     Qt.TransformationMode.SmoothTransformation))


#: `(when, prepared file, state)` of the last movie whose page went away. Only
#: the page that replaces it within a moment asks for it.
_LEFT: list = []
_LEFT_SECONDS = 3.0


def _leave(source, state) -> None:
    _LEFT[:] = [(time.monotonic(), source, state)]


def _take_left(source):
    """The state a page for `source` left a moment ago, or None. Once."""
    if _LEFT and _LEFT[0][1] == source \
            and time.monotonic() - _LEFT[0][0] <= _LEFT_SECONDS:
        return _LEFT.pop()[2]
    return None


READY = "Ready to play."
NO_PICTURE = ("No picture comes out of this movie, so its data is damaged. "
              "It can still be saved as it is.")
STOPPED = ('This movie stopped playing. The player said: "%s." Exporting it '
           "does not depend on the player.")


class VideoPreview(QWidget):
    """Embedded native media playback; never opens an external application."""

    def __init__(self, rows, tokens, parent=None, *, previous=None, next_file=None,
                 navigation_state=None, sounds=None):
        """``sounds`` is the window's ``PlaybackController``: a song went on
        under a movie, and a movie under a song (2026-12-24)."""
        super().__init__(parent)
        self.tokens = tokens
        self._sounds = sounds
        if sounds is not None:
            sounds.changed.connect(self._a_sound_plays)
        import os
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(tokens.spacing.sm)
        self.player = None
        self.status = secondary("")
        row = rows[0]
        self._source = row.source
        layout.addWidget(caption("%s · %s · %d × %d" % (row.label, row.codec, row.width, row.height)))
        if not row.source:
            self.status.setText(row.note)
            layout.addWidget(self.status)
            return
        try:
            from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QVideoSink
        except ImportError:
            self.status.setText("The embedded media component is unavailable in this installation. The movie can still be exported.")
            layout.addWidget(self.status)
            return
        self.player = QMediaPlayer(self)
        self.audio = None
        if os.environ.get("SRCSDK_NO_AUDIO") != "1":
            self.audio = QAudioOutput(self)
            self.player.setAudioOutput(self.audio)
        self.sink = QVideoSink(self)
        self.video = _VideoPicture(self.sink, self)
        self.video.setMinimumHeight(90)
        self.video.setAccessibleName("Video preview")
        self.player.setVideoSink(self.sink)
        layout.addWidget(self.video, 1)
        controls = QHBoxLayout()
        from PySide6.QtWidgets import QToolButton
        from ...theme.icons import load
        def transport(label, role, callback, checkable=False):
            control = QToolButton()
            control.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            control.setText(label)
            control.setAccessibleName(label)
            control.setToolTip(label)
            control.setIcon(transport_icon(role, tokens))
            control.setProperty("iconRole", role)
            control.setIconSize(QSize(16, 16))
            control.setMinimumSize(30, 28)
            control.setCheckable(checkable)
            if callback is not None:
                control.clicked.connect(lambda _checked=False: callback())
            return control
        self.previous_button = transport("Previous video", "chevron-left", previous)
        self.next_button = transport("Next video", "chevron-right", next_file)
        state = navigation_state() if navigation_state is not None else (False, False)
        self.previous_button.setEnabled(previous is not None and state[0])
        self.next_button.setEnabled(next_file is not None and state[1])
        self.previous_button.setToolTip("Previous video in this folder" if self.previous_button.isEnabled()
                                       else "There is no video before this one in this folder")
        self.next_button.setToolTip("Next video in this folder" if self.next_button.isEnabled()
                                   else "There is no video after this one in this folder")
        self.play_button = transport("Play video", "play", self.toggle)
        self.stop_button = transport("Stop video", "stop", self.stop)
        controls.addWidget(self.previous_button)
        controls.addWidget(self.play_button)
        controls.addWidget(self.stop_button)
        controls.addWidget(self.next_button)
        self.seek = SeekSlider()
        self.seek.setAccessibleName("Video position")
        self.seek.setRange(0, max(0, int(row.duration * 1000)))
        self.seek.setEnabled(False)
        self.seek.setTracking(False)
        self.seek.setSingleStep(1000)
        self.seek.setPageStep(10000)
        self.seek.valueChanged.connect(self.player.setPosition)
        controls.addWidget(self.seek, 1)
        self.time = QLabel("0:00 / %s" % clock(self.seek.maximum()))
        self.time.setAccessibleName("Video elapsed and total time")
        controls.addWidget(self.time)
        self.mute_button = transport("Mute video", "sound", None, True)
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setAccessibleName("Video volume")
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(100)
        self.volume_slider.setMaximumWidth(100)
        self.volume_slider.setMinimumWidth(60)
        self.mute_button.toggled.connect(self._set_muted)
        self.volume_slider.valueChanged.connect(self._set_volume)
        controls.addWidget(self.mute_button)
        controls.addWidget(self.volume_slider)
        layout.addLayout(controls)
        self.status.setText(READY)
        layout.addWidget(self.status)
        # A movie with several sound tracks, one per language or per mix,
        # offers them by the name they carry inside the file.
        self.sound_choice = None
        if len(row.sounds) > 1:
            from PySide6.QtWidgets import QComboBox
            self.sound_choice = QComboBox()
            self.sound_choice.setAccessibleName("Sound track")
            self.sound_choice.setToolTip("The sound track that plays with this movie")
            for name in row.sounds:
                self.sound_choice.addItem(name)
            self.sound_choice.currentIndexChanged.connect(self.player.setActiveAudioTrack)
            controls.addWidget(self.sound_choice)
        self.about = secondary(row.note)
        self.about.setWordWrap(True)
        self.about.setVisible(bool(row.note))
        layout.addWidget(self.about)
        self.status.setToolTip(row.note)
        self.player.positionChanged.connect(self._position_changed)
        self.player.durationChanged.connect(self._duration_changed)
        self.player.seekableChanged.connect(self.seek.setEnabled)
        self.player.playbackStateChanged.connect(self._state_changed)
        self.player.hasAudioChanged.connect(self._audio_capability_changed)
        self.player.errorOccurred.connect(lambda _code, message: self.status.setText(STOPPED % (message or "nothing").rstrip(". ")))
        self.player.mediaStatusChanged.connect(self._first_picture)
        # A damaged movie can open and never give a picture. The first one
        # comes within half a second, so after this long the page says so.
        self._blank = QTimer(self)
        self._blank.setSingleShot(True)
        self._blank.setInterval(5000)
        self._blank.timeout.connect(self._no_picture)
        self.sink.videoFrameChanged.connect(self._picture_came)
        #: What an earlier page for this movie was doing when it was redrawn.
        self._left = _take_left(row.source)
        #: Whether anybody has pressed Play here, or had before the redraw.
        self._started = False
        self.player.setSource(QUrl.fromLocalFile(row.source))
        self._state_changed(self.player.playbackState())
        self._audio_capability_changed(self.player.hasAudio())

    def _first_picture(self, status):
        """Show the movie's first picture, not a black box, once it is open.

        A page is redrawn when the second half of its facts arrives, a moment
        after it opens. A movie somebody started in that moment goes on from
        where it was.
        """
        from PySide6.QtMultimedia import QMediaPlayer
        if status != QMediaPlayer.MediaStatus.LoadedMedia or self._started \
                or self.player.playbackState() \
                != QMediaPlayer.PlaybackState.StoppedState:
            return
        left, self._left = self._left, None
        self._blank.start()
        if left is None:
            self.player.pause()
            return
        position, playing, volume, muted, track = left
        self.volume_slider.setValue(volume)
        self.mute_button.setChecked(muted)
        if self.sound_choice is not None and track is not None:
            self.sound_choice.setCurrentIndex(track)
        self.player.setPosition(position)
        self._started = True
        (self.player.play if playing else self.player.pause)()

    def _picture_came(self, frame):
        if frame.isValid():
            self._blank.stop()
            if self.status.text() == NO_PICTURE:
                self.status.setText(READY)

    def _no_picture(self):
        self.status.setText(NO_PICTURE)

    def stop(self):
        self.player.stop()

    def give_back(self):
        """Close the movie's file. The window is about to go.

        A thread of the player's reads the file and may be at it still. An
        empty source only asks it to end; the end of the player waits."""
        if self.player is not None:
            self._blank.stop()
            self.player.stop()
            player, self.player = self.player, None
            shiboken6.delete(player)

    def _duration_changed(self, value):
        if value > 0:
            self.seek.setMaximum(value)
        self._update_time()

    def _update_time(self):
        self.time.setText("%s / %s" % (clock(self.seek.value()), clock(self.seek.maximum())))

    def _position_changed(self, value):
        if not self.seek.isSliderDown():
            self.seek.blockSignals(True)
            self.seek.setValue(value)
            self.seek.blockSignals(False)
        self._update_time()

    def set_tokens(self, tokens):
        """Retheme retained video controls without replacing the native player."""
        self.tokens = tokens
        self.layout().setSpacing(tokens.spacing.sm)
        if self.player is None:
            return
        from ...theme.icons import load
        for control in (self.previous_button, self.next_button,
                        self.play_button, self.stop_button):
            control.setIcon(transport_icon(control.property("iconRole"), tokens))
        self._sync_mute_icon()

    def _set_volume(self, value):
        if self.audio is not None:
            self.audio.setVolume(value / 100.0)
        self.volume_slider.setToolTip("Video volume: %d%%" % value)

    def _set_muted(self, muted):
        if self.audio is not None:
            self.audio.setMuted(muted)
        label = "Unmute video" if muted else "Mute video"
        self.mute_button.setAccessibleName(label)
        self.mute_button.setToolTip(label)
        self._sync_mute_icon()

    def _sync_mute_icon(self):
        from ...theme.icons import load
        role = "muted" if self.mute_button.isChecked() or not self._has_audio else "sound"
        self.mute_button.setProperty("iconRole", role)
        self.mute_button.setIcon(transport_icon(role, self.tokens))

    def _audio_capability_changed(self, has_audio):
        self._has_audio = bool(has_audio)
        self._sync_mute_icon()
        available = bool(has_audio) and self.audio is not None
        self.mute_button.setEnabled(available)
        self.volume_slider.setEnabled(available)
        reason = ("No audio output is attached" if self.audio is None else
                  "This video has no audio track")
        if not available:
            self.mute_button.setToolTip(reason)
            self.volume_slider.setToolTip(reason)
        else:
            self._set_muted(self.mute_button.isChecked())
            self._set_volume(self.volume_slider.value())

    def resizeEvent(self, event) -> None:                       # noqa: N802
        """Where the pane is too low for all of it, what the movie's sound is
        gives way: it was drawn over the picture (2026-12-23). The line above
        has it for a hover then, and the export says it."""
        super().resizeEvent(event)
        about = getattr(self, "about", None)
        if about is None or not about.text():
            return
        others = [self.layout().itemAt(at) for at in range(self.layout().count())]
        needed = sum(item.minimumSize().height() + self.layout().spacing()
                     for item in others if item.widget() is not about)
        about.setVisible(needed + about.heightForWidth(self.width())
                         <= self.height())

    def toggle(self):
        from PySide6.QtMultimedia import QMediaPlayer
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def _a_sound_plays(self):
        from PySide6.QtMultimedia import QMediaPlayer
        if self._sounds.state in ("decoding", "playing") \
                and self.player is not None and self.player.playbackState() \
                == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()

    def _state_changed(self, state):
        from PySide6.QtMultimedia import QMediaPlayer
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        if playing and self._sounds is not None:
            self._sounds.give_way()
        self._started = self._started or playing
        label = "Pause video" if playing else "Play video"
        self.play_button.setText(label)
        self.play_button.setAccessibleName(label)
        self.play_button.setToolTip(label)
        from ...theme.icons import load
        self.play_button.setProperty("iconRole", "pause" if playing else "play")
        self.play_button.setIcon(transport_icon(self.play_button.property("iconRole"), self.tokens))
        self.stop_button.setEnabled(
            self._started and state != QMediaPlayer.PlaybackState.StoppedState)
        if state == QMediaPlayer.PlaybackState.PausedState and self._started:
            self.status.setText("Paused.")
        elif playing:
            self.status.setText("Playing video.")
        else:
            self.status.setText(READY)

    def hideEvent(self, event):
        from PySide6.QtMultimedia import QMediaPlayer
        if self.player is not None:
            playing = self.player.playbackState() == \
                QMediaPlayer.PlaybackState.PlayingState
            if self._started:
                _leave(self._source, (
                    self.player.position(), playing, self.volume_slider.value(),
                    self.mute_button.isChecked(),
                    self.sound_choice.currentIndex()
                    if self.sound_choice is not None else None))
            if playing:
                self.player.pause()
        super().hideEvent(event)

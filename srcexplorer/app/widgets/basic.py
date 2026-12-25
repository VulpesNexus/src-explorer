"""EXPLORE surface. The small pieces every document and pane is built from.

Why these live here and not in each document: the shell must look like one
product, so a chip, a key/value table, an empty state, and a step summary are
drawn once and reused (UXRN D21, BRIEF 39 "no per-pane styling"). Nothing here
knows what a car, a project, or a patch is, and nothing here composes a
sentence — a sentence has one owner and it is the adapter (UXRN D22).

Colors never appear in this module. A widget declares a role or a dynamic
property and ``theme/qss.py`` decides what that looks like in both themes and
all three densities.
"""
from __future__ import annotations

import os
import re
import html
from typing import Callable, Iterable, Sequence

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QProgressBar, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from ...theme.icons import load as load_icon
from ...theme.icons import state_role
from ...theme.tokens import READINESS_WORDS, Tokens
from ...words import agree

#: The twelve user words as the adapter spells them → the token/chip key.
#: ``vocab`` writes "modified source" and "not checked" with a space; the
#: token table keys them with an underscore. One table, both directions —
#: and since RC-C5 the two spellings are two fields of one row rather than
#: two tables that agreed by hand.
WORD_KEY: dict[str, str] = {w.word.lower(): w.key for w in READINESS_WORDS}
KEY_WORD: dict[str, str] = {w.key: w.word for w in READINESS_WORDS}


#: Identifier-shaped values are drawn in the mono step (BRIEF 40): a locator,
#: a digest, a car id, an offset. The key names are the adapter's own labels.
MONO_KEYS = frozenset({
    "Locator", "Address", "Internal ID", "Car id", "Identity", "SHA-256",
    "Digest", "Catalog id", "Serial", "Codec", "Offset", "Size", "Path",
    "Folder", "File", "Spec", "Command", "Boot executable", "Volume id",
})


#: The zero-width break ``breakable`` inserts.
ZWSP = "​"

#: A double hyphen with a space on each side, as a backend sentence spells an
#: em dash when it has no way to type one. It tolerates a zero-width break
#: between and after the hyphens, because ``breakable`` may already have run:
#: the two functions are applied in the caller's order, not in one pipeline.
_SPACED_DOUBLE_HYPHEN = re.compile(r"(?<=\s)-​?-(?=​?\s)")

#: Markdown emphasis around a run of words. A backend refusal is written for a
#: Markdown reader — ``*Create vehicle* tab``, ``**New vehicle...**`` — and a
#: ``QLabel`` in plain-text mode draws the asterisks (`text/07_error_missing_
#: project.json`, WALKTHROUGH_BEGINNER A7, WALKTHROUGH_ERROR 6). The marker is
#: dropped and the words are kept: emphasis is not information the shell can
#: render here, and a literal asterisk reads as an unfinished sentence. Only a
#: marker that opens and closes around non-space text is touched, so a
#: multiplication sign or a footnote star survives.
_EMPHASIS = re.compile(r"\*{1,2}(?=\S)(.+?)(?<=\S)\*{1,2}")


def plain(value: str) -> str:
    """Typography, applied where a backend sentence meets the screen.

    The writing directive (true em and en dashes) governs the product,
    not only its documents, and a backend sentence is written by a library that
    cannot type one: ``series_label`` composes *CUPE -- COUPE* and the identity
    gap composes *its `CGtID` -- four characters…*, and both were drawn raw in
    every capture of the Phase 3 matrix (`06`, `07`, `08b`, `09`).

    This is typography and not meaning: it changes no word, decides no state,
    and rewrites no sentence. It turns a spaced double hyphen into an em dash
    and drops markdown backticks and emphasis markers, which the shell cannot
    render as a mono or bold span inside a plain label anyway. Mono labels are
    left exactly as given — a command line's ``--json`` is not a dash.

    Fix pass 2 added the emphasis markers: the *not a vehicle project* refusal
    reached the screen as ``*Create vehicle* tab`` and ``**New vehicle...**``
    with the asterisks drawn (WALKTHROUGH_BEGINNER A7, WALKTHROUGH_ERROR §4
    row 6), which reads as an unfinished sentence. The words are kept; only
    the marker goes.

    The durable fix is the adapter normalizing its own sentences
    (PHASE3_CRITIQUE 2 row 16); until it does, one function at the boundary
    beats sixteen call sites remembering.
    """
    if not value:
        return value
    value = agree(value)
    if "*" in value:
        value = _EMPHASIS.sub(r"\1", value)
    if "`" not in value and "-" not in value:
        return value
    return _SPACED_DOUBLE_HYPHEN.sub("—", value).replace("`", "")


#: How many characters a line of wrapped copy holds before it turns. A page is
#: as wide as its pane (2026-12-12), and on a 2,560 px screen a paragraph ran
#: to 300 characters a line.
LINE = 120


class _CompactLabel(QLabel):
    """Wrapped copy keeps its height at the width the layout actually gives
    it, and no line of it is longer than :data:`LINE` characters."""

    def _spare(self, width: int) -> int:
        """How much of ``width`` the copy leaves empty on its right: nothing
        where all of it stands on one line of up to twice :data:`LINE`. A note
        of 148 characters turned under a movie 2,300 px wide (2026-12-25)."""
        if not self.wordWrap():
            return 0
        most = LINE * self.fontMetrics().averageCharWidth()
        if most < width and self._on_one_line() <= min(width, 2 * most):
            return 0
        return max(0, width - most)

    def _on_one_line(self) -> int:
        """How wide the copy is where nothing turns it."""
        words = self.text()
        if self.textFormat() == Qt.TextFormat.RichText:
            words = html.unescape(re.sub("<[^>]*>", "", words))
        return max(map(self.fontMetrics().horizontalAdvance, words.split("\n")))

    def _own(self, hint):
        hint.setWidth(max(0, hint.width() - self.contentsMargins().right()))
        return hint

    def heightForWidth(self, width):                         # noqa: N802
        used = width - self._spare(width) + self.contentsMargins().right()
        return super().heightForWidth(used)

    def minimumSizeHint(self):                               # noqa: N802
        return self._own(super().minimumSizeHint())

    def sizeHint(self):
        hint = self._own(super().sizeHint())
        if self.wordWrap() and self.width() > 0:
            hint.setHeight(self.heightForWidth(self.width()))
        return hint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            spare = self._spare(event.size().width())
            if spare != self.contentsMargins().right():
                self.setContentsMargins(0, 0, spare, 0)
            self.updateGeometry()
            if self.wordWrap():
                QTimer.singleShot(0, self, self._uncut)

    def _uncut(self):
        """Ask again when the row came out too low: a grid measures its rows
        before it knows the width of its columns, and the last line was cut."""
        if self.height() < self.heightForWidth(self.width()):
            self.updateGeometry()


def text(value: str, *, type_: str | None = None, tone: str | None = None,
         wrap: bool = False, mono: bool = False,
         selectable: bool = True) -> QLabel:
    """One label. ``type_`` is a step of the type ramp, ``tone`` its color
    role; both are read by the stylesheet, never by the caller."""
    import html
    rich = not mono and bool(re.search(r"`[^`]+`|\*\*[^*]+\*\*|(?<!\*)\*[^*]+\*(?!\*)", value))
    if rich:
        safe = html.escape(_SPACED_DOUBLE_HYPHEN.sub("—", agree(value)))
        safe = re.sub(r"`([^`]+)`", r"<code>\1</code>", safe)
        safe = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", safe)
        safe = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", safe)
        lab = _CompactLabel(safe)
        lab.setTextFormat(Qt.TextFormat.RichText)
    else:
        lab = _CompactLabel(value if mono else plain(value))
    if mono:
        lab.setProperty("type", "code")
    elif type_:
        lab.setProperty("type", type_)
    if tone:
        lab.setProperty("tone", tone)
    lab.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
    lab.setWordWrap(wrap)
    if selectable:
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lab


def title(value: str) -> QLabel:
    return text(value, type_="title", wrap=True)


def subtitle(value: str) -> QLabel:
    return text(value, type_="subtitle", wrap=True)


def body(value: str) -> QLabel:
    return text(value, wrap=True)


def secondary(value: str) -> QLabel:
    return text(value, tone="secondary", wrap=True)


def caption(value: str) -> QLabel:
    return text(value, type_="caption", wrap=True)


def section_heading(value: str) -> QLabel:
    """A section title inside a document or an inspector."""
    return text(value, type_="subtitle")


def separator() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFrameShadow(QFrame.Shadow.Plain)
    line.setProperty("role", "divider")
    line.setFixedHeight(1)
    return line


def chip(word: str, tokens: Tokens, label: str = "", *, reason: str = "") -> QFrame:
    """A readiness chip: the word's icon in the chip's own text color, then
    the word (UXRN D6 — icon **and** word, one color axis).

    ``word`` must be one of the twelve the adapter produces. A word this
    module does not know is drawn as a neutral chip carrying the text it was
    given and a tooltip saying so: presentation may not promote an unknown
    backend answer into a readiness verdict (PRODUCT_MODEL 5.2).

    ``label`` prints a **second** closed vocabulary on the same color axis
    rather than a rewording of the first: a build target's four readings
    (``knowledge.modtargets.STATES`` — *derivable · same bytes · installable
    · evidenced*) are the words a person needs on a disc chip, and the
    readiness word is what says how much weight to give them. Both are the
    backend's; presentation still chooses neither. Empty means the readiness
    word prints itself, which is every other chip in the product.
    """
    key = WORD_KEY.get((word or "").strip().lower())
    frame = QFrame()
    frame.setProperty("role", "chip")
    lay = QHBoxLayout(frame)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(tokens.spacing.xs)
    if key is not None:
        frame.setProperty("state", key)
        glyph = QLabel()
        icon = load_icon(state_role(key), 16,
                         tokens.readiness[key].fg, frame.devicePixelRatioF())
        glyph.setPixmap(icon.pixmap(16, 16))
        glyph.setFixedSize(16, 16)
        lay.addWidget(glyph)
        frame.setToolTip(next(w.meaning for w in READINESS_WORDS
                              if w.key == key))
    else:
        frame.setToolTip("Not one of the readiness words; shown as it "
                         "was given.")
    lay.addWidget(QLabel(label or KEY_WORD.get(key or "", word)))
    if reason:
        hint='<qt><table width="440"><tr><td>'+html.escape(agree(reason)).replace('\n','<br><br>')+'</td></tr></table></qt>'
        frame.setToolTip(hint)
        for child in frame.findChildren(QLabel):child.setToolTip(hint)
    frame.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return frame


def chip_row(word: str, sentence: str, tokens: Tokens, *, reason: str = "") -> QWidget:
    """A chip and the backend's own sentence beside it."""
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(tokens.spacing.sm)
    if word:
        lay.addWidget(chip(word, tokens, reason=reason), 0, Qt.AlignmentFlag.AlignTop)
    lay.addWidget(secondary(sentence), 1)
    return box


#: Where a button keeps the callable it dispatches to. Read by
#: :func:`has_handler` and rewritten by :func:`set_handler`; nothing else
#: touches it.
HANDLER = "_src_handler"


def literal(label: str) -> str:
    """``label`` as Qt has to be handed it to draw every character.

    Qt reads ``&`` in a button's or a menu entry's text as the mark of a
    shortcut letter and draws a gap or an underline in its place: *Settings &
    tools* was drawn *Settings _tools*, and a folder with an ampersand in its
    name lost it in *Recent games*. A label already written ``&&`` is left as
    it is.
    """
    return label.replace("&&", "&").replace("&", "&&")


def open_folder(path: str) -> None:
    """Show a file's folder, or a folder, in the file manager. The one place
    the shell asks the desktop for anything; it never opens the file."""
    from PySide6.QtCore import QUrl                             # noqa: PLC0415
    from PySide6.QtGui import QDesktopServices                  # noqa: PLC0415
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    if folder:
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


def button(label: str, on_click: Callable[[], None] | None = None, *,
           variant: str = "", enabled: bool = True, reason: str = "",
           icon_role: str = "", tokens: Tokens | None = None) -> QPushButton:
    """A verb. ``reason`` is why it is off, and it is carried as both tooltip
    and status tip so keyboard focus states it too (UXRN D7, BRIEF 27).

    **The click is always connected, once, to a dispatcher that reads the
    handler when it fires.** This used to be ``if on_click is not None:
    btn.clicked.connect(...)``, and that one condition is the whole of a defect
    class: a widget built while its capability is still being measured is
    handed ``None``, connects nothing, and is then enabled a worker turn later
    — enabled, looking live, wired to nothing. It shipped on the asset page's
    two primary authoring verbs and an audit found five more call sites one bad
    tuple away from the same thing.

    Connecting unconditionally makes the failure mode *visible* instead of
    silent: a button with no handler is now a button that :func:`has_handler`
    reports on, and ``test_action_wiring`` walks every document asserting that
    no **enabled** button is without one. Assigning the handler after
    construction is a supported operation — :func:`set_handler` — rather than
    something a caller has to re-implement with a closure each time.
    """
    btn = QPushButton(literal(label))
    if variant:
        btn.setProperty("variant", variant)
    if icon_role and tokens is not None:
        btn.setProperty("iconRole", icon_role)
        color = (tokens.text.on_accent if variant == "primary"
                 else tokens.text.primary)
        btn.setIcon(load_icon(icon_role, 16, color, btn.devicePixelRatioF()))
    btn.setEnabled(enabled)
    if reason:
        btn.setToolTip(reason)
        btn.setStatusTip(reason)
    setattr(btn, HANDLER, on_click)
    btn.clicked.connect(lambda _=False, b=btn: _dispatch(b))
    return btn


def _dispatch(btn) -> None:
    handler = getattr(btn, HANDLER, None)
    if handler is not None:
        handler()


def set_handler(button_widget, on_click: Callable[[], None] | None) -> None:
    """Give a button its callable after it was built. One connection, always.

    For the shape the shell keeps producing: a verb declared before its
    capability answer arrives. The alternative every call site reached for was
    a second ``clicked.connect``, which stacks — and did, on *Create a car
    from …*, which opened the New-vehicle dialog twice for one press.
    """
    setattr(button_widget, HANDLER, on_click)


def has_handler(button_widget) -> bool:
    """Would pressing this button do anything?"""
    return getattr(button_widget, HANDLER, None) is not None


def verb_button(label: str, on_click: Callable[[], None] | None = None, *,
                variant: str = "", enabled: bool = True, reason: str = "",
                icon_role: str = "", tokens: Tokens | None = None) -> QWidget:
    """A verb, with its reason **printed under it** when it is off.

    ``button`` carries ``reason`` as a tooltip and a status tip, and both are
    mouse channels: Qt raises a status tip on mouse-over, and a disabled
    ``QPushButton`` is skipped by Tab, so a person driving the keyboard never
    receives the reason at all (PHASE3_CRITIQUE 4.2). ARCHITECTURE 2.3 says a
    verb that is merely not applicable yet is "disabled with the reason printed
    in place"; this is that. The tooltip stays — it is the fastest channel for
    the mouse.

    An enabled verb is a bare button, so the row keeps its rhythm and only the
    off ones grow a caption.

    **The caption is given the height its own words need.** A wrapping
    ``QLabel`` reports a one-line ``sizeHint`` unless its size policy says it
    has a height for its width, so a two-line reason was laid out inside one
    line's worth of space and the second line was sliced through the middle by
    the control beneath it — the failed-source page's three stacked verbs
    (WALKTHROUGH_BEGINNER A1, WALKTHROUGH_ERROR §4 row 9). UXRN D19 forbids
    exactly that: the explanation existed and could not be read.
    """
    btn = button(label, on_click, variant=variant, enabled=enabled,
                 reason=reason, icon_role=icon_role, tokens=tokens)
    if enabled or not reason:
        return btn
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(tokens.spacing.xs if tokens else 4)
    lay.addWidget(btn)
    note = caption(reason)
    width = max(260, btn.sizeHint().width() + 120)
    note.setMaximumWidth(width)
    policy = note.sizePolicy()
    policy.setHeightForWidth(True)
    note.setSizePolicy(policy)
    note.setMinimumHeight(note.heightForWidth(width))
    lay.addWidget(note)
    return box


def kv_table(rows: Sequence[tuple[str, str]], tokens: Tokens) -> QWidget:
    """Two columns: the field name, then the value. Identifier-shaped values
    are drawn in the mono step so an id is never mistaken for prose."""
    grid = QWidget()
    lay = QGridLayout(grid)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setHorizontalSpacing(tokens.spacing.lg)
    lay.setVerticalSpacing(tokens.spacing.xs)
    for i, (key, value) in enumerate(rows):
        k = text(key, tone="secondary")
        k.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        v = text(breakable(str(value)), wrap=True, mono=key in MONO_KEYS)
        lay.addWidget(k, i, 0)
        lay.addWidget(v, i, 1)
    lay.setColumnStretch(1, 1)
    return grid


def breakable(value: str) -> str:
    """Let a path or a locator wrap at its separators.

    Without this a long address is one unbreakable word and forces a
    horizontal scrollbar on a 280-px inspector (observed on Concept B at
    1280x720).

    Polish pass 1 added ``.`` and ``_``: a project is named by its folder, and
    ``vehicle.srcvehicle`` and ``srcreference.vehicle-1.0.0.bpatch`` were the
    single unbreakable words that set the inspector's minimum width and pushed
    every value in it past the pane's right edge (`06`, `07`, `08b`, `11`)."""
    for sep in ("\\", "!/", "/", "-", ".", "_"):
        value = value.replace(sep, sep + "​")
    return value


def empty_state(sentence: str,
                links: Iterable[tuple[str, Callable[[], None]]] = (),
                tokens: Tokens | None = None) -> QWidget:
    """A sentence in the surface's own words plus at most two links — never a
    banner, never a third action (UXRN D8, BRIEF 25)."""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(tokens.spacing.sm if tokens else 8)
    lay.addWidget(secondary(sentence))
    pairs = list(links)[:2]
    if pairs:
        row = QWidget()
        rlay = QHBoxLayout(row)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(tokens.spacing.sm if tokens else 8)
        for label, cb in pairs:
            rlay.addWidget(button(label, cb, variant="quiet"))
        rlay.addStretch(1)
        lay.addWidget(row)
    return box


#: How wide the status bar's progress bar is drawn. The row sits beside a
#: stage sentence and an elapsed clock in a status bar that is not a page, so
#: the bar stays compact so the stage sentence remains readable at the narrow
#: breakpoint. The loading motif supplies its own 26 px height.
PROGRESS_BAR_WIDTH = 420


class ProgressRow(QWidget):
    """The status bar's task row: stage, a bar, elapsed, and *Stop* where the
    task allows it (UXRN D10 — no fake fraction, cleared on finish).

    **A bar is not a number** (``srcsdk/core/longtask.py``: "a bar that invents
    a percentage is worse than one that admits it cannot count"). What was
    added here is the *bar*, never a fabricated percentage: ``setTextVisible``
    is False, and a task that reported no denominator gets ``setRange(0, 0)``;
    the loading-car sequence signals work without claiming a position. A determinate
    range is entered only when a ``fraction >= 0`` arrives, and that fraction
    is the backend's own — ``Surface.report`` folds a real ``(done, total)``
    pair, and nothing between there and here manufactures one.

    MEASURED offscreen before the change: a freshly built row had
    ``QProgressBar count: 0`` and children ``['QHBoxLayout', 'QLabel',
    'QPushButton']``, so the style at ``theme/qss.py:352`` and the design the
    gallery demonstrates at ``theme/gallery_sections.py:441-447`` reached no
    product widget at all (revalidation C-6).
    """

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.spacing.sm)
        self._stage = text("", tone="secondary")
        from .progress import BurnoutProgressBar
        self._bar = BurnoutProgressBar(tokens)
        # The custom painter centers the adapter's stage and elapsed time.
        # Qt's automatic percentage remains disabled.
        self._bar.setTextVisible(False)
        self._bar.setFixedWidth(PROGRESS_BAR_WIDTH)
        self._elapsed = text("", tone="secondary")
        self._stop = button("Stop", variant="quiet")
        self._stop.hide()
        self._stage.hide()
        self._elapsed.hide()
        self._balance = QWidget()
        self._balance.setFixedWidth(self._stop.sizeHint().width())
        lay.addWidget(self._balance)
        lay.addWidget(self._bar)
        lay.addWidget(self._stop)
        self.clear()

    def set_tokens(self, tokens: Tokens) -> None:
        """Keep loading colors and reduced-motion behavior with the shell."""
        self._bar.set_tokens(tokens)

    def show_task(self, stage: str, elapsed: float,
                  on_stop: Callable[[], None] | None = None,
                  fraction: float = -1.0) -> None:
        """Draw one task. ``fraction`` is the backend's own or ``-1.0``.

        ``fraction < 0`` — the default, and what every task that reports a
        stage with no ``total`` produces — puts the bar in Qt's busy range
        ``(0, 0)``. A reported fraction is scaled onto ``(0, 1000)`` so a
        thousandth of a long job still moves the chunk; the value is
        ``int(fraction * 1000)`` and nothing rounds it up to look finished.
        """
        self._stage.setText(stage)
        self._bar.setAccessibleDescription(stage)
        self._bar.setToolTip(stage)
        if fraction < 0:
            self._bar.setRange(0, 0)
        else:
            self._bar.setRange(0, 1000)
            self._bar.setValue(int(max(0.0, min(1.0, fraction)) * 1000))
        self._bar.setVisible(True)
        self._elapsed.setText("%.1f s" % elapsed if elapsed >= 0.1 else "")
        self._bar.set_display_text(stage, self._elapsed.text())
        # Through the one mechanism, not a second one beside it. This row kept
        # its own ``_on_stop`` field and its own ``clicked`` connection, which
        # was correct and invisible to ``has_handler`` -- so the guard that
        # walks every page for an enabled button with no handler reported this
        # one, and the choice was to widen the guard or narrow the code. The
        # code narrows: one place where a button's callable lives.
        set_handler(self._stop, on_stop)
        self._stop.setVisible(on_stop is not None)
        self._balance.setVisible(on_stop is not None)
        self.setVisible(True)

    def clear(self) -> None:
        self._stage.setText("")
        # Reset before hiding: a finished task must not leave a chunk parked
        # at 60 %, or the next task to start reads as a resumed one.
        self._bar.setRange(0, 0)
        self._bar.reset()
        self._bar.hide()
        self._elapsed.setText("")
        self._bar.set_display_text("")
        self._stop.hide()
        set_handler(self._stop, None)
        self.setVisible(False)


def step_summary(completed: int, total: int, incomplete: int,
                 next_step: str, tokens: Tokens) -> QWidget:
    """One line above a checklist: *n of m completed · k incomplete · next X*
    (Concept C's graft, ARCHITECTURE 2.3). "next" is a step marker and never
    a twelfth readiness word (ARCHITECTURE 13)."""
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(tokens.spacing.sm)
    lay.addWidget(secondary("%d of %d completed · %d incomplete"
                            % (completed, total, incomplete)))
    if next_step:
        lay.addWidget(text("· next", tone="secondary"))
        lay.addWidget(text(next_step, type_="subtitle"))
    lay.addStretch(1)
    return box


def discard(widget: QWidget) -> None:
    """Remove a widget now rather than at the next event-loop turn.

    ``deleteLater`` alone leaves the old document painted underneath until the
    loop runs, and a screenshot taken right after a rebuild never waits for it
    (observed on the Phase 2 concept shells)."""
    # The document can contain an OpenGL viewport. Its textures belong to
    # that viewport's context and must be released before hiding/reparenting
    # the document, which may destroy the context on this event-loop turn.
    for child in widget.findChildren(QWidget):
        release = getattr(child, "release_gl", None)
        if callable(release):
            release()
    widget.hide()
    widget.setParent(None)
    widget.deleteLater()


def clear_layout(layout) -> None:
    """Empty a layout, discarding the widgets it held."""
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            discard(w)
        elif item.layout() is not None:
            clear_layout(item.layout())

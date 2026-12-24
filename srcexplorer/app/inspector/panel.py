"""EXPLORE surface. Facts about the selection, in a fixed shape, with a pin.

ARCHITECTURE 2.1: the document tells the story of the thing; the inspector is
the same facts in a shape that does not move, so the eye finds *what is it,
where is it from, what state, who uses it* in the same place for every kind
(UXRN D2). Four sections always, four more under Advanced:

    Identity · Source · Validation · Used by
    + Codec · Offsets · Evidence · Locator          (Advanced, UXRN D11)

The **pin** is the navigator's pin of the row shown here: ticking it lists
the row under *Pinned* at the top of the tree, exactly as the row's context
menu and *Edit* do, and each of them shows the other's change at once. Until
2026-10-24 it was a second pin with its own meaning (Concept A's graft: hold
these facts while the arrow keys walk past others), and a hand test pinned a
row from its menu, saw this tick stay empty, and could not find what had
been pinned. One state now; the inspector always follows the selection.

Every row here is a value the adapter produced. The inspector composes no
sentence, decides no state word, and never opens a file: when an asset has
been opened its ``AssetView`` is passed in, and when it has not, the section
says *not checked* rather than inventing a verdict.
"""
from __future__ import annotations

from typing import Any, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)

from ...theme.tokens import Tokens
from ...kindnames import plain
from ...words import counted
from .. import nodes
from ..nodes import Node
from ..viewmodels.validation import reasons_text
from ..widgets import (breakable, chip, clear_layout, kv_table, secondary,
                       section_heading, text)

#: The four sections every kind answers, in this order.
SECTIONS = ("Identity", "Source", "Checks", "Used by")
#: What Advanced adds, under the same heading style and below the four.
ADVANCED_SECTIONS = ("Codec", "Offsets", "Evidence", "Locator")

NOT_CHECKED = "not checked"


def _tidy(sentence: str) -> str:
    """A backend verdict, laid out as lines rather than as ragged indentation.

    The patcher answers with a several-line report whose continuation lines are
    indented for a terminal; drawn into a 280-px pane it read as a wrapped
    paragraph with random gaps (`11`). Nothing is added, removed, or reworded
    — only the leading run of spaces on each line.
    """
    if chr(10) not in sentence:
        return sentence
    return chr(10).join(line.strip() for line in sentence.splitlines()
                        if line.strip())

#: kind -> a callable ``(node, view, advanced) -> [(section, rows)]`` that a
#: slice registers for its own kind. The four fixed sections stay the four
#: fixed sections (UXRN D2: the shape does not move); this only lets a kind
#: fill them with facts the foundation cannot know, which live in a view model
#: and not on the node.
EXTRA_SECTIONS: dict[str, object] = {}


def register_sections(kind: str, provider) -> None:
    """Claim the extra rows for one node kind. Last registration wins."""
    EXTRA_SECTIONS[kind] = provider


class Inspector(QScrollArea):
    """One node's facts. ``show_node(node, view)`` is the only entry."""

    #: The person ticked or cleared *Pin* (the shell asks the navigator;
    #: :meth:`set_pinned` is how the answer comes back).
    pinToggled = Signal(bool)

    def __init__(self, tokens: Tokens, parent=None) -> None:
        super().__init__(parent)
        self.setAccessibleName("Inspector")
        self.tokens = tokens
        self.advanced = False
        self._last: tuple[Node | None, Any] = (None, None)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumWidth(240)
        self._body_margin = tokens.spacing.md * 2
        body = QWidget()
        body.setProperty("role", "pane")
        self._lay = QVBoxLayout(body)
        self._lay.setContentsMargins(tokens.spacing.md, tokens.spacing.md,
                                     tokens.spacing.md, tokens.spacing.md)
        self._lay.setSpacing(tokens.spacing.sm)
        self.setWidget(body)
        self.pin = QCheckBox("Pin")
        self.pin.setToolTip("Keep this under Pinned at the top of the tree. "
                            "The row's own menu pins and unpins it too.")
        # A long node name must not eat the pin. The head row gives the title
        # the stretch, so without this the checkbox is squeezed until only its
        # box is drawn and the word *Pin* is gone — observed on "Mod from SRC
        # REFERENCE" at 1,280 px. A control is never narrower than its own
        # label (UXRN D19); the title wraps instead.
        self.pin.setSizePolicy(QSizePolicy.Policy.Fixed,
                               QSizePolicy.Policy.Fixed)
        self.pin.setMinimumWidth(self.pin.sizeHint().width())
        self.pin.toggled.connect(self._pin_toggled)
        self.show_nothing()

    def resizeEvent(self, event) -> None:                       # noqa: N802
        """Bind the inner widget to the viewport.

        ``setWidgetResizable`` grows the inner widget to the viewport but never
        shrinks it below its own minimum, and the horizontal scrollbar is off,
        so anything wider than 280 px was simply cut — Identity *File* and
        Source *Path* / *Game* stopped mid-word in every capture that had a
        long path (`06`, `07`, `08b`, `09`, `11`; INDEX note 8). Capping the
        width here is what makes every wrapping label wrap at the width the
        person can actually see.
        """
        super().resizeEvent(event)
        widget = self.widget()
        if widget is not None:
            widget.setMaximumWidth(max(1, self.viewport().width()))

    # -- state ---------------------------------------------------------------
    def set_advanced(self, on: bool) -> None:
        if on == self.advanced:
            return
        self.advanced = on
        node, view = self._last
        if node is None:
            self.show_nothing()
        else:
            self.show_node(node, view, force=True)

    def _pin_toggled(self, on: bool) -> None:
        self.pinToggled.emit(on)

    def set_pinned(self, on: bool, enabled: bool = True) -> None:
        """Show the navigator's answer without asking it again."""
        blocked = self.pin.blockSignals(True)
        try:
            self.pin.setChecked(bool(on))
            self.pin.setEnabled(bool(enabled) and self._last[0] is not None)
        finally:
            self.pin.blockSignals(blocked)

    @property
    def is_pinned(self) -> bool:
        """Whether the row shown here is pinned, as the tick shows it."""
        return self.pin.isChecked()

    # -- content -------------------------------------------------------------
    def _reset(self) -> None:
        """Empty the panel without destroying the pin.

        ``clear_layout`` deletes what it removes, and the pin is a long-lived
        control that lives inside the rebuilt head row; taking it out first is
        what keeps it alive across a redraw."""
        self.pin.setParent(None)
        clear_layout(self._lay)

    def show_nothing(self, head: str = "Nothing selected",
                     said: str = "Select something on the left. Its facts "
                                 "appear here.") -> None:
        self._last = (None, None)
        # A pin with nothing to pin would be a checked control that does
        # nothing (UXRN D7: enabled means operational).
        self.set_pinned(False, enabled=False)
        self._reset()
        self._lay.addWidget(self._head_row(head, ""))
        self._lay.addWidget(secondary(said))
        self._lay.addStretch(1)

    def show_node(self, node: Node, view: Any = None,
                  force: bool = False) -> None:
        """Draw one node. ``view`` is the adapter's ``AssetView`` when the
        node has been opened, and ``None`` when nothing has looked at it."""
        if node.kind == nodes.FAILED_SOURCE:
            view = None         # what it says of itself, not as a loose file
        self._last = (node, view)
        self.pin.setEnabled(True)
        self._reset()
        detail = reasons_text(getattr(view, "validation", None), self.advanced) \
            or getattr(node, "validation_detail", "")
        self._lay.addWidget(self._head_row(node.display, node.state, detail))
        self._lay.addWidget(secondary(nodes.KIND_LABEL.get(node.kind,
                                                           node.kind)))
        if node.sentence:
            self._lay.addWidget(secondary(_tidy(node.sentence)))
        for title, rows in self._sections(node, view):
            if not rows:
                continue
            self._lay.addWidget(section_heading("Relationships" if title == "Used by" else title))
            self._lay.addWidget(kv_table(rows, self.tokens))
        self._lay.addStretch(1)

    def _head_row(self, name: str, state: str, reason: str = '') -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(self.tokens.spacing.sm)
        # ``vehicle.srcvehicle`` and ``srcreference.vehicle-1.0.0.bpatch`` are
        # one unbreakable word each, and that word was the pane's minimum
        # width: it pushed the whole panel wider than the viewport and took
        # the *Pin* label with it (INDEX note 9).
        lab = text(breakable(name), type_="subtitle", wrap=True)
        lay.addWidget(lab, 1)
        if state:
            lay.addWidget(chip(state, self.tokens, reason=reason), 0,
                          Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.pin, 0, Qt.AlignmentFlag.AlignTop)
        return box

    # -- the sections, by kind -----------------------------------------------
    def _sections(self, node: Node, view: Any
                  ) -> list[tuple[str, Sequence[tuple[str, str]]]]:
        """The fixed shape first, then whatever this kind registered.

        The shape stays fixed (four sections, then four more under Advanced);
        only the rows change, which is what lets the eye find *what is it,
        where from, what state* in the same place for a car and for a patch.

        The extras are merged **after** the Advanced four are in place, and
        that ordering is the point: merging before meant a provider's
        ``Evidence`` rows were appended as a new heading and then Advanced
        added its own, so a project in Advanced drew *Evidence* twice
        (observed at integration, 2026-09-04).
        """
        out: list[tuple[str, list[tuple[str, str]]]] = [
            ("Identity", list(self._identity(node, view))),
            ("Source", list(self._source(node, view))),
            ("Checks", list(self._validation(node, view))),
            ("Used by", list(self._used_by(node, view))),
        ]
        if self.advanced:
            out.extend([
                ("Codec", list(self._codec(node, view))),
                ("Offsets", list(self._offsets(node, view))),
                ("Evidence", list(self._evidence(node, view))),
                ("Locator", list(self._locator(node))),
            ])
        provider = EXTRA_SECTIONS.get(node.kind)
        if provider is None:
            return out
        try:
            extra = list(provider(node, view, self.advanced))
        except Exception:                                       # noqa: BLE001
            # A kind's own module failing is not the panel's failure: the
            # fixed four still answer, which is the whole reason the shape is
            # fixed.
            return out
        index = {title: i for i, (title, _rows) in enumerate(out)}
        for title, rows in extra:
            if title in index:
                out[index[title]][1].extend(rows)
            else:
                index[title] = len(out)
                out.append((title, list(rows)))
        return out

    def _identity(self, node: Node, view: Any) -> list[tuple[str, str]]:
        rows: list[tuple[str, str]] = [("Name", node.display)]
        if node.secondary_text:
            rows.append(("File", node.secondary_text))
        rows.append(("Kind", nodes.KIND_LABEL.get(node.kind, node.kind)))
        if node.kind in (nodes.CAR, nodes.TRACK) and node.name != node.display:
            rows.append(("Code", node.name))
        data = node.data
        if node.kind == nodes.GAME and data is not None:
            build = getattr(data, "build", None)
            if build is not None:
                for label, value in (("Title", build.title),
                                     ("Platform", build.platform_label
                                      or build.platform),
                                     ("Region", build.region_label),
                                     ("Serial", build.identifier),
                                     ("Build", build.build_label or
                                      build.build_type)):
                    if value and value != node.display:
                        rows.append((label, value))
            if getattr(data, "volume_id", ""):
                rows.append(("Volume id", data.volume_id))
        identity = getattr(data, "identity", "")
        if identity:
            rows.append(("Internal ID", identity))
        if view is not None:
            if view.display_name and view.display_name != node.display:
                rows.append(("Display name", view.display_name))
            if view.kind_label:
                rows.append(("Content", view.purpose
                             or plain(view.kind_label)))
            size = getattr(view.identity, "size", 0)
            if size:
                rows.append(("Size", counted(size, "byte")))
        elif getattr(data, "size", None):
            rows.append(("Size", counted(data.size, "byte")))
        return rows

    def _source(self, node: Node, view: Any) -> list[tuple[str, str]]:
        rows: list[tuple[str, str]] = []
        if view is not None and view.source_line:
            rows.append(("From", view.source_line))
        game = node.game()
        if game is not None and game is not node:
            rows.append(("Game", game.display))
            if game.state and self.advanced:
                rows.append(("Health", "%s — %s" % (game.state,
                                                    game.sentence)
                             if game.sentence else game.state))
        if node.kind == nodes.GAME:
            data = node.data
            rows.append(("Path", node.path))
            if getattr(data, "kind", ""):
                rows.append(("Opened as", "disc image"
                             if data.kind == "disc" else "game folder"))
            health = getattr(data, "health", None)
            if health is not None:
                rows.append(("Health", health.user_word or health.state))
        elif node.kind in nodes.ADDED or (
                self.advanced and node.path and node.path != node.locator):
            rows.append(("Path", node.path))
        return rows

    def _validation(self, node: Node, view: Any) -> list[tuple[str, str]]:
        if view is None:
            return []                    # not a file that was opened: no row
        summary = view.validation
        if not summary.has_report:
            if view.route == "executable" and not self.advanced:
                return []                # a program is named, never checked
            return [("Checked", NOT_CHECKED)]
        word = summary.user_word or NOT_CHECKED
        rows = [("Result", word)]
        if summary.errors or summary.warnings or summary.infos:
            rows.append(("Counts", "%s · %s · %s"
                         % (counted(summary.errors, "error"),
                            counted(summary.warnings, "warning"),
                            counted(summary.infos, "note"))))
        if view.headline is not None and (self.advanced or word != "ready"):
            rows.append(("Note", view.headline.what))
        return rows

    def _used_by(self, node: Node, view: Any) -> list[tuple[str, str]]:
        if view is None:
            return []
        if view.enrichment is None:
            return [("Goes with", NOT_CHECKED)]
        count = view.enrichment.relations
        if not count:
            return [("Goes with", "none that SRC knows of")]
        return [("Goes with", counted(count, "other file"))]

    # -- Advanced -------------------------------------------------------------
    def _codec(self, node: Node, view: Any) -> list[tuple[str, str]]:
        if view is None:
            return []
        rows = [("Codec", view.codec or "none claimed these bytes")]
        if view.declared_label:
            rows.append(("Declared", view.declared_label))
        if view.detected_label:
            rows.append(("Detected", view.detected_label))
        if view.agreement:
            rows.append(("Agreement", view.agreement))
        if view.confidence_text:
            rows.append(("Confidence", view.confidence_text))
        return rows

    def _offsets(self, node: Node, view: Any) -> list[tuple[str, str]]:
        if view is None:
            return []
        rows = []
        if view.outline_nodes:
            rows.append(("Outline nodes", str(view.outline_nodes)))
        if view.member_count:
            rows.append(("Members", str(view.member_count)))
        previews = view.previews
        if previews.scene_meshes:
            rows.append(("Scene", "%s · %s"
                         % (counted(previews.scene_meshes, "mesh",
                                    "meshes"),
                            counted(previews.scene_triangles, "triangle"))))
        if previews.image_tracks:
            rows.append(("Images", str(previews.image_tracks)))
        return rows

    def _evidence(self, node: Node, view: Any) -> list[tuple[str, str]]:
        if view is None:
            return []
        rows = []
        if view.identity.sha256:
            rows.append(("SHA-256", view.identity.short or
                         view.identity.sha256[:12]))
        for kind, detail in view.concerns:
            rows.append((kind, detail))
        if view.capability_line:
            rows.append(("Capabilities", view.capability_line))
        return rows

    def _locator(self, node: Node) -> list[tuple[str, str]]:
        rows = [("Address", node.address)]
        row = node.data
        internal = getattr(row, "internal_path", "")
        if internal:
            rows.append(("Address", internal))
        return rows

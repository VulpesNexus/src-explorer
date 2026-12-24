"""EXPLORE surface. What *Advanced* adds to an asset: structure, bytes, fields, evidence.

UXRN D11: Advanced adds rows and sections **under the same headings** and
never moves a primary pane. So these are four more sections at the bottom of
the same page, in the order a person reading technically asks for them:

1. **Structure and bytes** — the outline as a tree, synchronized both ways
   with a hex window (ARCHITECTURE 8). Selecting a part moves the bytes to it;
   clicking in the bytes selects the part that owns them
   (``tasks_inspect.node_at_offset`` is the backend's own answer, and
   :class:`StructureModel.row_for_offset` gives the view the same one without
   holding an outline node).
2. **Fields** — the identification block, then the selected part's own fields
   (``Explorer._node_metadata``'s four rules, then the codec's).
3. **Evidence** — the codec's ledger with the SDK's own grade words, and the
   *weakest link* line the current Explorer prints.
4. **How SRC identified this** — the name's claim, the bytes' answer, whether
   they agree, and every concern, each with ``vocab``'s user word.

Nothing here decides anything. Every value is an adapter row, and the two
sentences about disagreement are ``core.identify``'s own.
"""
from __future__ import annotations

from PySide6.QtWidgets import (QSplitter, QTreeView, QVBoxLayout, QWidget)
from PySide6.QtCore import Qt

from .. import addon
from ...words import agree
from ..viewmodels.structure import StructureModel
from ..viewmodels.validation import (EvidenceModel, ValidationModel,
                                     stats_rows)
from ..widgets import caption, chip_row, kv_table, secondary
from ..widgets.datatable import DataTable, simple_table
from ..widgets.hexview import HexView
from .base import DocumentContext


def advanced_sections(ctx: DocumentContext, view, asset
                      ) -> list[tuple[str, QWidget]]:
    """``[(heading, widget)]`` for the page to append, in reading order."""
    out = [("Structure and bytes", StructureAndBytes(ctx, view, asset)),
           ("Fields", _fields(ctx, asset)),
           ("Evidence", _evidence(ctx, asset)),
           ("How SRC identified this", _identification(ctx, view))]
    issues = _issues(ctx, view, asset)
    if issues is not None:
        out.append(("Every check that ran", issues))
    out += support_sections(ctx, view, asset)
    return out


def support_sections(ctx: DocumentContext, view, asset
                     ) -> list[tuple[str, QWidget]]:
    """The expert rows brief §46 named that the four sections above leave
    out: the *format* and *codec* of the file that is open, what was measured
    on it, and who reads the points it names.

    Read-only tables under Advanced, so §45's rule holds: this adds no
    control, no tab and no mode — the same headings the page already had,
    with more under them (UXRN D11).
    """
    out: list[tuple[str, QWidget]] = []
    out.append((SUPPORT_HEADING, _support(ctx, view)))
    reach = _reach(ctx, view)
    if reach is not None:
        out.append((MEASURED_HEADING, reach))
    readers = _marker_readers(ctx, asset)
    if readers is not None:
        out.append(("Who reads these points", readers))
    return out


#: The heading over the format's and the codec's own rows.
SUPPORT_HEADING = "Format and codec"
#: The heading over what the codec measured on this file's bytes.
MEASURED_HEADING = "What was measured on this file"


def _support(ctx: DocumentContext, view) -> QWidget:
    """This file's own row of the formats registry, and its codec's.

    Both registries are the SDK's, read for one key: ``core.formats`` for the
    format and ``tools.codecdirectory`` for the codec. Neither is derived
    from the other: the two registries are not derivable from one another
    (register RC-K9).
    """
    import os as _os                                            # noqa: PLC0415
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    ext = _os.path.splitext(view.file_name or "")[1]
    fmt = tasks_inspect.format_for(ext, view.codec or "")
    codec = tasks_inspect.codec_for(view.codec) if view.codec else None
    rows: list[tuple[str, str]] = []
    if fmt is not None:
        rows += [("Format", fmt.ext),
                 ("What it is", fmt.label),
                 ("Subsystem", fmt.subsystem),
                 ("How well it is known", fmt.grade)]
    rows.append(("Codec", view.codec or "none claimed these bytes"))
    if codec is not None:
        if codec.title:
            rows.append(("What it reads", codec.title))
        # **The reader's, not the file's.** `codec.platform` is a class
        # attribute ("any" on every .bgv); the platform read out of the
        # opened bytes is the Metadata row `tools.openasset` draws with its
        # witness. Two rows both called "Platform" said different things.
        rows.append(("Reader's platform", codec.platform))
        rows.append(("Extensions", ", ".join(codec.ext)))
        rows.append(("Members", "listed by this codec" if codec.member_tree
                     else "this codec lists no members"))
    added = addon.current()
    rows.extend(added.format_rows(ctx, view, codec))
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setAlignment(Qt.AlignmentFlag.AlignTop)
    lay.setSpacing(ctx.tokens.spacing.xs)
    lay.addWidget(kv_table(rows, ctx.tokens))
    for sentence in (added.format_notes(ctx, view),
                     fmt.note if fmt is not None else ""):
        if sentence:
            note = caption(sentence)
            note.setWordWrap(True)
            lay.addWidget(note)
    return box


def _reach(ctx: DocumentContext, view) -> QWidget | None:
    """Every ``codecs.base.ASSET_CAPABILITIES`` row, with the state the codec
    measured on this file and its reason."""
    caps = list(getattr(view, "capabilities", ()) or ())
    tables = list(addon.current().file_tables(ctx, view))
    if not caps and not tables:
        return None
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setAlignment(Qt.AlignmentFlag.AlignTop)
    lay.setSpacing(ctx.tokens.spacing.xs)
    if caps:
        lay.addWidget(simple_table(
            ("Capability", "On this file", "Word", "Why"),
            [(c.name, c.state, c.user_word or "—", c.reason)
             for c in caps],
            ctx.tokens, empty="No codec measured a capability here.",
            stretch_column=3, max_height=10000))
    for table in tables:
        lay.addWidget(table)
    return box


def _marker_readers(ctx: DocumentContext, asset) -> QWidget | None:
    """The per-kind consumer status for the named points this file publishes.

    **Register row RC-V17, the 9 half** (GE-143; Stage 4 lane 4-4 §4). The
    SDK answers this with *two instruments on two executables* and the row
    carries both, because either alone would mislead: the **status** is
    ``model.vehicletagauthor.READER_SEARCH``'s paired count+pointer scan of
    Burnout 3's ``SLUS_210.50`` (20 sites over 14 of the 18 kinds), and the
    **second clause** is GE-143's signature-typed search of the corona chain
    on the two symbol-bearing Generation 3 builds.

    Neither is allowed to become *"nothing reads this"*, and nothing here
    shortens a sentence: the sentences carry their own search space, which is
    what keeps *not found* from reading as *never read*. The words are
    ``vehicletagauthor``'s closed pair (``CONSUMER_STATES``) and the order is
    the producer's.

    Until this section existed the answer reached the viewport's effects-layer
    detail and nowhere else, so a person reading a car technically had no
    route to it at all.
    """
    from ...adapter import tasks_scene                          # noqa: PLC0415
    if asset is None:
        return None
    batch = tasks_scene.markers_of(asset)
    if not len(batch) or not batch.consumers:
        return None
    counts = dict(batch.counts())
    rows = [(kind, str(counts.get(kind, 0)), status, sentence)
            for kind, status, sentence in batch.consumers]
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setAlignment(Qt.AlignmentFlag.AlignTop)
    lay.setSpacing(ctx.tokens.spacing.xs)
    lay.addWidget(simple_table(
        ("Kind", "In this file", "Reader", "What was searched"), rows,
        ctx.tokens, empty="This file publishes no named points.",
        numeric=(1,), stretch_column=3, max_height=280))
    if batch.note:
        note = caption("%s · %s" % (batch.label or batch.role
                                       or "named points", batch.note))
        note.setWordWrap(True)
        lay.addWidget(note)
    return box


class StructureAndBytes(QWidget):
    """The outline tree, the hex window, and the two-way synchronization."""

    def __init__(self, ctx: DocumentContext, view, asset, parent=None) -> None:
        super().__init__(parent)
        from ...adapter import tasks_inspect, tasks_preview     # noqa: PLC0415
        self.ctx = ctx
        self.asset = asset
        # The same pre-order walk *What this asset is made of* wants, and the
        # session already has it: flattened once on the worker that opened the
        # file rather than again here, on the GUI thread, every time Advanced
        # is ticked (revalidation D-4). ``tasks_inspect`` is still the owner
        # of the rows and is still the fallback for a document built with no
        # session behind it -- a harness, or a test holding one ``OpenAsset``.
        self._rows = (ctx.session.structure(getattr(view, "locator", ""))
                      if ctx.session is not None
                      else tasks_inspect.structure_rows(asset))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        lay.setSpacing(ctx.tokens.spacing.sm)

        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        self.model = StructureModel(self._rows)
        self.tree = QTreeView()
        self.tree.setAccessibleName("Asset structure and byte spans")
        self.tree.setModel(self.model)
        self.tree.setUniformRowHeights(True)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.expandToDepth(0)
        # As tall as the outline needs, capped: a one-node outline in a
        # 240-px box is mostly empty box (UXRN D8, D19).
        visible = 1 + sum(1 for row in self._rows if row.depth == 1)
        room = min(240, max(64, 26 + visible * (ctx.tokens.row_height + 2)))
        self.tree.setMinimumHeight(room)
        self.tree.setMaximumHeight(240)
        for column, width in ((0, 260), (1, 90), (2, 90)):
            self.tree.setColumnWidth(column, width)
        if not self._rows:
            # An empty grid with headers reads as "something failed"; the
            # caption below says what actually happened (UXRN D8).
            self.tree.hide()
        split.addWidget(self.tree)

        self.hex = HexView(ctx.tokens,
                           lambda offset, length: tasks_preview.read_bytes(
                               asset, offset, length),
                           tasks_preview.byte_size(asset))
        split.addWidget(self.hex)
        lay.addWidget(split)
        self.fields = secondary("")
        self.fields.setWordWrap(True)
        lay.addWidget(self.fields)
        if not self._rows:
            lay.addWidget(caption(
                "No codec produced a structural outline for this file, so the "
                "bytes are shown on their own."))

        self.tree.selectionModel().selectionChanged.connect(self._tree_moved)
        self.hex.offsetPicked.connect(self._hex_moved)
        self._syncing = False
        if self._rows:
            self.tree.setCurrentIndex(self.model.index_of(0))

    # -- synchronization -----------------------------------------------------
    def _tree_moved(self, *_args) -> None:
        row = self.model.row_at(self.tree.currentIndex())
        if row is None or self._syncing:
            return
        self._syncing = True
        try:
            if self.hex.follows:
                self.hex.show_span(row.offset, row.size, row.label)
            self.fields.setText(_row_line(row))
        finally:
            self._syncing = False

    def _hex_moved(self, offset: int) -> None:
        """Bytes → outline: the deepest part whose span holds this offset."""
        if self._syncing or not self._rows:
            return
        row_id = self.model.row_for_offset(offset)
        if row_id < 0:
            return
        self._syncing = True
        try:
            index = self.model.index_of(row_id)
            self.tree.setCurrentIndex(index)
            self.tree.scrollTo(index)
            row = self.model.row_at(index)
            if row is not None:
                self.fields.setText(_row_line(row))
        finally:
            self._syncing = False


def _row_line(row) -> str:
    """One line about the selected part: its understanding, its claim, its
    detail — all three the outline node's own values."""
    parts = [row.grade_text]
    if row.claim:
        parts.append("claim %s" % row.claim)
    if row.detail:
        parts.append(row.detail)
    return agree(" · ".join(p for p in parts if p))


def _fields(ctx: DocumentContext, asset) -> QWidget:
    """The identification block and the root node's fields."""
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    rows = [(r.field, r.value) for r in tasks_inspect.identification_rows(asset)]
    node = tasks_inspect.node_at(asset, 0)
    rows += [(r.field, r.value)
             for r in tasks_inspect.node_metadata_rows(node)]
    if not rows:
        return secondary("Nothing identified this file, so it has no fields.")
    return simple_table(("Field", "Value"), rows, ctx.tokens,
                        empty="No fields.", stretch_column=1, max_height=260)


def _evidence(ctx: DocumentContext, asset) -> QWidget:
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    rows = tasks_inspect.evidence_rows(asset)
    flag, summary, weakest = tasks_inspect.evidence_summary(asset)
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setAlignment(Qt.AlignmentFlag.AlignTop)
    lay.setSpacing(ctx.tokens.spacing.xs)
    lay.addWidget(DataTable(EvidenceModel(rows), ctx.tokens,
                            empty="No codec claimed this file, so it has no "
                                  "evidence ledger.",
                            filterable=len(rows) > 12, stretch_column=3,
                            max_height=240))
    if summary:
        lay.addWidget(caption("Evidence: %s%s" % (
            summary, " · weakest link %s" % weakest if weakest else "")))
    lay.addWidget(caption("Grades: OBS observed · SUP strongly supported · "
                          "INF inferred · SPEC speculative"))
    return box


def _identification(ctx: DocumentContext, view) -> QWidget:
    """What the name claims, what the bytes say, and whether they agree."""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setAlignment(Qt.AlignmentFlag.AlignTop)
    lay.setSpacing(ctx.tokens.spacing.xs)
    rows = [("Declared", view.declared_label or "—"),
            ("Detected", view.detected_label or
             "no probe in the SDK claims these bytes"),
            ("Codec", view.codec or "none claimed these bytes")]
    if view.confidence_text:
        rows.append(("Confidence", view.confidence_text))
    if view.agreement:
        rows.append(("Agreement", view.agreement))
    if view.identity.sha256:
        rows.append(("SHA-256", view.identity.sha256))
    lay.addWidget(kv_table(rows, ctx.tokens))
    for kind, detail in view.concerns:
        lay.addWidget(chip_row("warning", "%s — %s" % (kind, detail),
                               ctx.tokens))
    return box


def _issues(ctx: DocumentContext, view, asset) -> QWidget | None:
    """Every validation issue, worst first — the report's own order."""
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    rows = tasks_inspect.validation_rows(asset)
    stats = stats_rows(view.validation)
    if not rows and not stats:
        return None
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setAlignment(Qt.AlignmentFlag.AlignTop)
    lay.setSpacing(ctx.tokens.spacing.xs)
    lay.addWidget(DataTable(ValidationModel(rows), ctx.tokens,
                            empty="The validator found nothing to report.",
                            filterable=len(rows) > 12, stretch_column=1,
                            max_height=220))
    if stats:
        lay.addWidget(simple_table(("Measured", "Value"), stats, ctx.tokens,
                                   numeric=(1,), stretch_column=0,
                                   max_height=140))
    return box

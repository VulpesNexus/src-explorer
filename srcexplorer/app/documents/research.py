"""EXPLORE surface. The Research document: how well SRC knows this file, and
what it knows at all.

ARCHITECTURE 2.1 and 8. This is the one surface that is allowed to be
technical without apology, and the one the judges asked Concept A to keep: the
outline beside the bytes, the spans with their grades, the evidence ledger,
the provenance of an executable, digests **on request**, the formats registry,
and the developer log. It is reached from *View › Research* (Ctrl+Shift+R) and
from *Technical details* on an asset — the same document either way, which is
why :func:`focus` exists: the asset's button names the file it is about, and
the menu falls back to whatever the session has open.

Two rules this page keeps that the current Explorer's Advanced tabs did not:

* **nothing is computed because you looked.** Digests are an explicit action
  with a stage in the status bar and a sentence beforehand when the file is
  big enough for the wait to matter (map §4.2 — identity never hashes an
  image as a side effect).
* **a section exists because there is something in it.** What a surface
  beside this one adds arrives through ``addon.Addon.reference_sections``.
"""
from __future__ import annotations

import os
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QSplitter, QSizePolicy, QTabWidget, QVBoxLayout, QWidget

from ... import surface
from ...theme import qss
from .. import addon
from ..viewmodels.structure import SPAN_HEADERS, span_rows
from ..viewmodels.validation import EvidenceModel
from ..widgets import button, caption, empty_state, kv_table, secondary
from ..widgets.datatable import DataTable, simple_table
from ..widgets.hexview import HexView
from ..widgets.research_text import inline_html as _inline_html, dress_table
from . import registry
from .assetadvanced import StructureAndBytes, support_sections, _row_line
from .base import DocumentContext, Page

#: Sentences the shell owns on this page.
#: **Words about this window** (register RC-K3, resolved 2026-09-06).
#:
#: Judged one sentence at a time against one rule: a sentence that states a
#: fact about the BACKEND belongs to `adapter.vocab`, keyed on the backend
#: word it describes, or to the SDK where the SDK owns the fact; a sentence
#: about what THIS WINDOW is doing, or about a control only this window has,
#: stays. `test_adapter_core_vocab.NoBackendSentenceInApp` is that rule as a
#: test: no sentence under `app/` may name a state word the backend mints or
#: a format of the game.
#:
#: All of them stay: what this pane is for, what it needs that this release
#: does not ship, and where the log it points at is. The one that names
#: a backend behavior -- nothing is hashed until you ask -- is about
#: what THIS pane will not do to your disc when you open it.
SHELL_SENTENCES = {
    "nothing": "Open a file and its bytes, spans, and evidence appear here. "
               "SRC reference contains the application-wide format and codec "
               "catalogs and is always available.",
    "digests": "Nothing is hashed until you ask. SRC identifies a build from "
               "its boot executable instead, which is why opening a 4 GB disc "
               "image takes milliseconds.",
    "executable": "This is a build image, so it has no codec outline and no "
                  "evidence ledger. What it does have is the strongest "
                  "identity SRC produces, below.",
    "log": "What SRC did in this session, newest last. It is the same log "
           "*Details…* points at when something goes wrong.",
}

#: The locator *Technical details* asked for. A module-level focus rather than
#: a field on the synthetic node: the shell builds that node itself, and this
#: keeps the asset document from having to reach into it.
_FOCUS: str = ""


def _prose(value, ctx, *, small=False):
    label = caption(value) if small else secondary(value)
    if isinstance(label, QLabel):
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setText(_inline_html(value, qss.mono_family(ctx.tokens)))
        label.setWordWrap(True)
    return label


def _expanding(table):
    table.set_expandable(True)
    return table


class ResearchDocument(QTabWidget):
    """Two explicit scopes, each with its own local tasks and scroll state."""

    def __init__(self, file_page, reference_page, has_file):
        super().__init__()
        self.setDocumentMode(True)
        self.setAccessibleName("Research scope")
        self.tabBar().setAccessibleName("Research scope")
        self.setObjectName("researchScopes")
        self.file_page = file_page
        self.reference_page = reference_page
        self.addTab(file_page, "File research")
        self.addTab(reference_page, "SRC reference")
        self.setTabEnabled(0, has_file)
        self.setTabToolTip(0, "Bytes, evidence, and capabilities of the selected file." if has_file
                           else "Open a file to inspect its bytes, evidence, and capabilities.")
        self.setTabToolTip(1, "Application-wide format and codec catalogs, and the session log.")
        self.setCurrentIndex(0 if has_file else 1)
        for table in self.findChildren(DataTable):
            dress_table(table, file_page.tokens)

    @property
    def tabs(self):
        return self.currentWidget().tabs

    @property
    def sections(self):
        return self.file_page.sections + self.reference_page.sections


class ResearchStructureAndBytes(StructureAndBytes):
    """Keep outline controls compact while the byte editor uses spare height."""

    def __init__(self, ctx, view, asset):
        self._mono_font = qss.mono_family(ctx.tokens)
        super().__init__(ctx, view, asset)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = self.layout()
        layout.setAlignment(Qt.AlignmentFlag(0))
        split = self.findChild(QSplitter)
        layout.setStretch(layout.indexOf(split), 1)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        self.hex.text.setMaximumHeight(16777215)
        self.hex.layout().setStretch(self.hex.layout().indexOf(self.hex.body), 1)

    def _tree_moved(self, *args):
        super()._tree_moved(*args)
        self._format_fields()

    def _hex_moved(self, offset):
        super()._hex_moved(offset)
        self._format_fields()

    def _format_fields(self):
        row = self.model.row_at(self.tree.currentIndex())
        if row is None:
            return
        self.fields.setTextFormat(Qt.TextFormat.RichText)
        self.fields.setText(_inline_html(_row_line(row), self._mono_font))


def focus(locator: str) -> None:
    """Name the file the next Research document is about."""
    global _FOCUS
    _FOCUS = locator or ""


def build(ctx: DocumentContext) -> QWidget:
    """The document for the synthetic ``research`` node."""
    from ...adapter import tasks_inspect, tasks_preview         # noqa: PLC0415
    session = ctx.session
    locator = _FOCUS or (getattr(session, "current", "") or "")
    view = session.view(locator) if session and locator else None
    asset = session.asset(locator) if session and locator else None

    # What the file is stands in the heading, so that the page opens on its
    # bytes: one line on a tab of its own hid them behind a second
    # (2026-12-23).
    page = Page("File research", ctx.tokens,
                subtitle=" · ".join(dict.fromkeys(filter(None, (
                    view.file_name, view.display_name, view.kind_label,
                    "from %s" % view.source_line if view.source_line else ""))))
                if view is not None else
                "Formats, spans, provenance, and the bytes.")
    if view is None:
        page.add(empty_state(SHELL_SENTENCES["nothing"], (), ctx.tokens))
    else:
        if asset is not None:
            structure = ResearchStructureAndBytes(ctx, view, asset)
            page.section("Outline and bytes",
                         structure)
            page._lay.setAlignment(Qt.AlignmentFlag(0))
            page._lay.setStretch(page._lay.indexOf(structure), 1)
            page.section("Spans", _spans(ctx, asset))
            page.section("Evidence", _evidence(ctx, asset))
        else:
            # The executable route holds an ``OpenExecutable``, not an
            # ``OpenAsset``: no codec outline, no ledger — and the provenance
            # below is the strongest identity the SDK produces, so this page
            # is *more* useful for a build image, not less.
            source = tasks_preview.byte_source(view.locator)
            page.section("Bytes", HexView(ctx.tokens, source.read, source.size,
                                          outline=False))
        page.section("Provenance", *(
            [] if asset is not None else
            [_prose(SHELL_SENTENCES["executable"], ctx)]),
            _provenance(ctx, view, asset, locator))
        # **Brief §46's remaining rows, for the open asset**: format, codec,
        # and consumer. One owner (`assetadvanced`), drawn
        # on both surfaces, so Advanced and Research cannot disagree about
        # what the registries say (register RC-V17, the 9 half).
        for heading, widget in support_sections(ctx, view, asset):
            page.section(heading, widget)
    reference = Page("SRC reference", ctx.tokens,
                     subtitle="Application-wide catalogs and diagnostics")
    reference.add(_prose("Format and codec catalogs describe **this SRC build**. "
                         "What was measured on the open file is under **File research**.", ctx))
    reference.section("Formats SRC knows", _formats(ctx))
    reference.section("Codecs in this build", _codecs(ctx))
    for heading, widget in addon.current().reference_sections(ctx):
        reference.section(heading, widget)
    reference.section("Developer log", _log(ctx))
    return ResearchDocument(page.finish(), reference.finish(), view is not None)


# ---------------------------------------------------------------- sections --
def _spans(ctx: DocumentContext, asset) -> QWidget:
    """Every outline node with its offset, size, and grade, in file order."""
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    rows = span_rows(tasks_inspect.structure_rows(asset))
    return _expanding(simple_table(SPAN_HEADERS, rows, ctx.tokens,
                        empty="No codec produced an outline for this file, so "
                              "it has no spans.",
                        mono=(1, 2), filterable=len(rows) > 12,
                        stretch_column=5, max_height=260))


#: The grades of the ledger's one line; its table has the words beside them.
GRADES = {"OBS": "observed", "SUP": "strongly supported", "INF": "inferred",
          "SPEC": "speculative", "UNK": "unknown"}
_GRADE = re.compile(r"\b(%s)\b" % "|".join(GRADES))


def _evidence(ctx: DocumentContext, asset) -> QWidget:
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    rows = tasks_inspect.evidence_rows(asset)
    flag, summary, weakest = tasks_inspect.evidence_summary(asset)
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.xs)
    lay.addWidget(_expanding(DataTable(EvidenceModel(rows), ctx.tokens,
                            empty="No codec claimed this file, so there is no "
                                  "ledger to show.",
                            filterable=len(rows) > 12, stretch_column=3,
                            max_height=240)), 1)
    if summary:
        said = "Ledger: %s%s" % (summary, " · weakest link %s" % weakest
                                 if weakest else "")
        lay.addWidget(_prose(_GRADE.sub(lambda m: GRADES[m[0]], said), ctx,
                             small=True))
    return box


def _provenance(ctx: DocumentContext, view, asset, locator: str) -> QWidget:
    """Where these bytes came from, and — on request — what they hash to.

    For an executable this is the build identity with the witness for each
    row, which is the strongest provenance the SDK produces
    (``Explorer._executable_metadata`` minus its corpus rows, ADAPTER_NOTES 1).
    For everything else it is the build the file sits inside, plus the digests
    the user may ask for.
    """
    from ...adapter import tasks_inspect, tasks_preview         # noqa: PLC0415
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.sm)

    rows: list[tuple[str, str]] = []
    build_ref = view.build
    if build_ref is not None:
        rows.append(("Build", build_ref.line))
        for label, value in (("Title", build_ref.title),
                             ("Platform", build_ref.platform),
                             ("Region", build_ref.region),
                             ("Catalog id", build_ref.identifier),
                             ("Build", build_ref.build_label
                              or build_ref.build_type)):
            if value:
                rows.append((label, value))
    if view.identity.sha256:
        rows.append(("Content SHA-256", view.identity.sha256))
    if rows:
        lay.addWidget(kv_table(rows, ctx.tokens))

    executable = ctx.session.executable(locator) if ctx.session else None
    if executable is not None:
        pairs = [(r.field, r.value)
                 for r in tasks_inspect.executable_metadata_rows(executable)]
        lay.addWidget(_expanding(simple_table(("Field", "Value"), pairs, ctx.tokens,
                                   empty="Nothing identified this build.",
                                   filterable=len(pairs) > 12,
                                   stretch_column=1, max_height=260)))
    elif view.route == "executable":
        lay.addWidget(caption("SRC is still reading this executable; its "
                              "witnesses appear when it finishes."))

    lay.addWidget(_digests(ctx, view, locator))
    return box


def _digests(ctx: DocumentContext, view, locator: str) -> QWidget:
    """*Compute digests…* — an action, with its wait stated in advance."""
    from ...adapter import tasks_preview                        # noqa: PLC0415
    path = locator.split("!", 1)[0]
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.xs)
    result = secondary("")
    result.setWordWrap(True)
    warning = tasks_preview.digests_warning(path) if path else ""
    exists = bool(path) and os.path.exists(path)

    def run_it() -> None:
        result.setText("Hashing %s…" % os.path.basename(path))

        def run(surface, target=path):
            return tasks_preview.digests(target, surface)

        def done(digests) -> None:
            try:
                result.setText("SHA-256 %s · MD5 %s · CRC-32 %s  (%s bytes, "
                               "%.2f s)"
                               % (digests.sha256, digests.md5, digests.crc32,
                                  f"{digests.size:,}", digests.seconds))
            except RuntimeError:
                pass

        def failed(err) -> None:
            try:
                result.setText(getattr(err, "cause", None) or str(err))
            except RuntimeError:
                pass

        if ctx.bridge is None:                                 # pragma: no cover
            done(tasks_preview.digests(path))
            return
        ctx.bridge.run(run, name="digests of %s" % os.path.basename(path),
                       on_done=done, on_error=failed)

    verb = ctx.verb("Compute digests…", run_it if exists else None,
                    enabled=exists, icon="evidence",
                    reason="" if exists else
                    "This file is inside a container, so there is no single "
                    "file on disk to hash.")
    lay.addWidget(button(verb.label, verb.run, enabled=verb.enabled,
                         reason=verb.reason, icon_role=verb.icon,
                         tokens=ctx.tokens))
    lay.addWidget(_prose(warning or SHELL_SENTENCES["digests"], ctx, small=True))
    lay.addWidget(result)
    return box


def _formats(ctx: DocumentContext) -> QWidget:
    """``core.formats.all_formats`` — the registry, in the backend's order."""
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    rows = [(f.ext, f.label, f.subsystem, f.grade, f.codec or "—", f.note)
            for f in tasks_inspect.formats_registry()]
    return _expanding(simple_table(("Extension", "What it is", "Subsystem", "Grade",
                         "Codec", "Note"), rows, ctx.tokens,
                        empty="No formats are registered.",
                        mono=(0,), filterable=True, stretch_column=5,
                        max_height=280))


def _codecs(ctx: DocumentContext) -> QWidget:
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    headers, cells, note = addon.current().codec_columns()
    rows = [(c.name, ", ".join(c.ext), c.title, c.platform, *cells(c))
            for c in tasks_inspect.codec_rows()]
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.xs)
    lay.addWidget(_expanding(simple_table(
        ("Codec", "Extensions", "What it reads", "Platform", *headers), rows,
        ctx.tokens, empty="No codecs are registered.",
        mono=(0,), filterable=True, stretch_column=2, max_height=280)), 1)
    if note:
        scope = _prose(note, ctx, small=True)
        scope.setWordWrap(True)
        lay.addWidget(scope)
    return box


def _log(ctx: DocumentContext) -> QWidget:
    """The developer log as it stands, with a Refresh.

    Not live-subscribed here on purpose: the bridge already marshals log
    records and a page that scrolls itself while being read is worse than one
    with a button (UXRN D10 — status is honest, not busy).
    """
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.xs)
    records = tasks_inspect.log_records()
    rows = [(r.category, r.message, r.detail) for r in records[-200:]]
    table = simple_table(("Category", "What", "Detail"), rows, ctx.tokens,
                         empty="Nothing has been logged yet.",
                         filterable=len(rows) > 12, stretch_column=1,
                         max_height=220)
    lay.addWidget(_expanding(table), 1)
    lay.addWidget(_prose(SHELL_SENTENCES["log"], ctx, small=True))

    def refresh() -> None:
        fresh = tasks_inspect.log_records()
        try:
            table.model.set_rows([(r.category, r.message, r.detail)
                                  for r in fresh[-200:]])
            table.refresh()
        except RuntimeError:
            pass

    verb = ctx.verb("Refresh the log", refresh, icon="refresh")
    lay.addWidget(button(verb.label, verb.run, variant="quiet",
                         icon_role=verb.icon, tokens=ctx.tokens))
    return box


registry.register("research", build)

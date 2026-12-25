"""EXPLORE surface. The asset landing view: what this file is, what you can do, what is in it.

Slice D of ARCHITECTURE 12. The order of this page is the order of the
questions a person actually asks, and each answer has an owner:

1. **What is it** — the display name first, the kind label under it, the file
   name and the source line beside them (UXRN D12). Health is quiet when the
   game is clean and states its consequence when it is not.
2. **What can I do** — the verbs, outcome-named, the primary one first
   (Concept C's graft). A verb that cannot run right now is disabled with its
   reason in place and on focus; a verb that can *never* apply to this file is
   not a gray button at all but an *unsupported* chip row carrying the
   backend's own sentence (ARCHITECTURE 2.3, 6).
3. **What does it look or sound like** — the scene, the rasters, the waves;
   and where there is no preview, the backend's sentence saying why
   (``tasks_preview.absence_text``), never an empty box.
4. **Is it well formed** — one chip and one sentence, both the adapter's.
5. **What is it made of** — the outline's parts counted by kind, then what the
   previews found. Materials and connections fill in when phase 2 lands, on
   the same page: nothing a person is looking at is built again.
6. **Advanced** — the full structure tree synchronized with the bytes, the
   metadata fields, the evidence ledger, and how SRC identified the file
   (UXRN D11: added under the same headings, moving nothing).

Nothing on this page is a mock value, and nothing here composes a sentence a
backend owns. The three sentences the shell does own are collected in
``SHELL_SENTENCES`` so a later slice can move them into ``adapter.vocab``
(UXRN D22, APP_NOTES 7).
"""
from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ...kindnames import plain
from ...words import counted
from .. import addon
from ..inspector import asset_sections  # noqa: F401  (registers its rows)
from ..viewmodels.structure import made_of_rows
from ..viewmodels.validation import counts_line, noted, reasons_text
from ..widgets import (button, caption, chip_row, kv_table, secondary,
                       separator)
from ..widgets.datatable import simple_table
from . import registry
from .assetadvanced import advanced_sections
from .assetpreview import (drawn_facets, preview_section,
                           track_world_pointer)
from .assetverbs import VerbSection
from .base import DocumentContext, Page

#: Sentences the **shell** owns because no adapter owner exists for them yet.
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
#: All three stay: an answer is in flight on the worker, a second one is
#: still arriving, and the counts in this document's own table were
#: counted rather than estimated. None of them is a claim a person could
#: check without this window in front of them.
SHELL_SENTENCES = {
    "opening": "SRC is opening this file. What it finds appears here.",
    "made_of": "Counted in the file itself.",
    "enriching": "SRC is still looking for the files this one connects to.",
    "stopped": "You stopped this file before SRC had read it.",
    "not_connected": "You stopped SRC before it had found the files this one "
                     "connects to.",
    "not_looked": "Something went wrong inside SRC while it looked for the "
                  "files this one connects to.",
}


#: The sections this document always draws, in the order it draws them. The
#: page below is the only writer of them; this tuple exists so a test can say
#: *the first section* without matching heading widgets by font (RC-C18).
SECTIONS: tuple[str, ...] = ("What you can do here", "Preview",
                             "Is this file well formed",
                             "What this asset is made of")

#: The section that answers each facet ``core.content.DEFAULT_ORDER`` names.
#: The Tk Explorer answered *what opens first?* by selecting a tab; this shell
#: has one page, so the answer is *which section, and which block inside it*.
#: The block order inside *Preview* is ``assetpreview.preview_order``, which
#: reads ``DEFAULT_ORDER`` itself.
FACET_SECTION: dict[str, str] = {
    "filesystem": "",                       # a container is a different kind
    "scene": "Preview",
    "video": "Preview",
    "audio": "Preview",
    "image": "Preview",
    "text": "Preview",
    "executable": "Fields",
    "metadata": "What this asset is made of",
    "bytes": "Structure and bytes",
}


def leading_facet(content) -> str:
    """The facet the backend would open this content on, or ``""``.

    **Asked, never re-derived** (register RC-C18): ``core.content.default_tab``
    is the one owner of *what does a person want to see first*, and its
    argument — never default to a component when the whole thing is available
    — is the reason a car leads with its model rather than with its paint
    sheet. This maps its answer back onto the facet that produced it, which is
    what a shell with no tabs can act on.

    **Through the adapter, not through the SDK** (RC-C18b). This function
    imported ``srcsdk.core.content`` here, inside ``app/``, which is what rule
    3 forbids and what ``app/__init__.py:13`` claims never happens; it went in
    with 453 tests green because nothing watched it.
    ``test_zz_guard.NothingUnderAppReachesTheSdk`` watches it now.
    """
    from ...adapter import tasks_preview                        # noqa: PLC0415
    return tasks_preview.leading_facet(content)


def build(ctx: DocumentContext) -> QWidget:
    """The document for a node of kind ``asset``."""
    node, view = ctx.node, ctx.view
    if view is None:
        return _opening(ctx)
    from ...adapter import tasks_preview                        # noqa: PLC0415
    from . import research                                      # noqa: PLC0415
    # Research is *about* something, and the shell clears the selection when
    # it opens a document about no node. So the file being drawn here names
    # itself as the subject the moment it is drawn; *Technical details* sets
    # the same pointer explicitly.
    research.focus(view.locator)
    asset = ctx.session.asset(view.locator) if ctx.session else None
    verdict = tasks_preview.verdict(asset) if asset is not None else None

    from ...adapter import tasks_members
    member_context = tasks_members.image_context(ctx.session, view.locator)
    kind = ("One texture of the file it is in" if member_context else
            'Program' if view.route=='executable' and 'executable' in view.facets else view.purpose or plain(view.kind_label))
    page = Page(view.subject or (node.display if member_context or view.route=='executable' or '!' in view.locator else (view.display_name or node.display)), ctx.tokens,
                subtitle=" · ".join(filter(None, (view.file_name, kind)))
                if view.subject else kind,
                state=(verdict.word if verdict else "") or
                      (view.validation.user_word or ""),
                state_reason=reasons_text(view.validation, ctx.advanced))
    if verdict is not None and verdict.word not in ("", "ready"):
        # The chip says *Invalid*; what is wrong is the first thing to read.
        page.add(chip_row(verdict.word, view.headline.what
                          if view.headline is not None else verdict.sentence,
                          ctx.tokens))
    verbs = VerbSection(ctx, view, asset)
    if not addon.current().tools_tab:
        page.add(verbs)                 # exports only: the first thing here
    page.add(_identity_line(ctx, view))
    page.add(_source_line(ctx, view))
    if addon.current().tools_tab:
        page.section("What you can do here", verbs)
    preview = preview_section(ctx, view, asset)
    if drawn_facets(view) or preview.property("hasContentPreview"):
        page.section("Preview", preview)
    else:
        page.add(preview)
    pointer = track_world_pointer(ctx, view)
    if pointer is not None:
        page.add(pointer)
    page.section("Is this file well formed",
                 _verdict_block(ctx, view, verdict, asset))
    page.section("What this asset is made of", _made_of(ctx, view, asset))
    facts = _Connected(ctx, view)
    page.add(facts)
    if view.phase < 2 and view.route != "executable":
        page.fill_in = facts.fill
        page.halt = facts.halt
    if ctx.advanced and asset is not None:
        for title, widget in advanced_sections(ctx, view, asset):
            page.section(title, widget, advanced=True)
    elif ctx.advanced:
        executable = (ctx.session.executable(view.locator)
                      if ctx.session else None)
        if executable is not None:
            page.section("Fields", _executable_fields(ctx, executable),
                         advanced=True)
    return page.finish()


def _executable_fields(ctx: DocumentContext, executable) -> QWidget:
    """A build image has no codec outline; it has an identity with a witness
    per row (``Explorer._executable_metadata`` minus its corpus rows)."""
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    rows = [(r.field, r.value)
            for r in tasks_inspect.executable_metadata_rows(executable)]
    return simple_table(("Field", "Value"), rows, ctx.tokens,
                        empty="Nothing identified this build.",
                        filterable=len(rows) > 12, stretch_column=1,
                        max_height=280)


# ------------------------------------------------------------- the header ---
def _opening(ctx: DocumentContext) -> QWidget:
    """Before phase 1 lands (0.12–0.37 s measured): the row's own facts and a
    line saying what is happening. Never a spinner with no words."""
    node = ctx.node
    page = Page(node.display, ctx.tokens, subtitle=node.detail or "",
                state=node.state)
    rows = [("File", node.name or node.display)]
    if node.address:
        rows.append(("Address", node.address))
    page.add(kv_table(rows, ctx.tokens))
    if ctx.resume is not None:
        page.add(stopped_row(ctx, SHELL_SENTENCES["stopped"], "Read it now",
                             ctx.resume))
    else:
        page.add(secondary(SHELL_SENTENCES["opening"]))
    return page.finish()


def stopped_row(ctx, words: str, label: str, again) -> QWidget:
    """What *Stop* left undone, and the way to go on."""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.sm)
    lay.addWidget(secondary(words))
    lay.addWidget(button(label, again, tokens=ctx.tokens), 0,
                  Qt.AlignmentFlag.AlignLeft)
    return box


def _identity_line(ctx: DocumentContext, view) -> QWidget:
    """The file name, its size, and what SRC will use to read it.

    The codec is named once, here. ``capability_line`` used to end with the
    codec's own name in brackets, so the row read *Read by  bgv — preview,
    export, edit and write back, rebuild, validate  (bgv)* — the reader named
    twice on one line (WALKTHROUGH_BEGINNER B4), and this page stripped the
    repeat back off. It is not there to strip any more: RC-C23 gave the line
    one owner, ``tools.openasset.capability_line``, and that owner returns the
    capabilities and nothing else. So this row composes the two facts it
    wanted all along, and neither of them is edited on the way in.
    """
    rows = [("File", view.file_name)]
    if view.identity.size:
        rows.append(("Size", counted(view.identity.size, "byte")))
    elif _is_empty(ctx.session.asset(view.locator) if ctx.session else None):
        rows.append(("Size", "0 bytes: this file is empty"))
    line = (view.capability_line or "").strip()
    if view.codec and (line or ctx.advanced):
        rows.append(("Read by", "%s — %s" % (view.codec, line) if line
                     else view.codec))
    return kv_table(rows, ctx.tokens)


def _source_line(ctx: DocumentContext, view) -> QWidget:
    """Where it came from — disc or folder, build, health (UXRN D12).

    Quiet when clean: a healthy game contributes its identity line and no
    chip. A modified or unknown one carries the word and the backend's own
    sentence, which states the consequence rather than the mechanism.
    """
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.xs)
    lay.addWidget(secondary("From %s" % view.source_line))
    game = ctx.node.game()
    if game is not None and game.state and game.state != "ready":
        lay.addWidget(chip_row(game.state, game.sentence, ctx.tokens))
    return box


def _is_empty(asset) -> bool:
    """Whether the file has no byte at all: a place in the menus of Dominator
    keeps the name of a track file and everything it shows in the others."""
    return asset is not None and getattr(asset, "blob", None) == b""


# ---------------------------------------------------------- the verdict -----
def _verdict_block(ctx: DocumentContext, view, verdict,
                   asset=None) -> QWidget:
    """One chip, one sentence, and the counts under it. Nothing else.

    A file no codec claimed has no verdict at all, and says so in the
    diagnosis layer's own words rather than being called *invalid* — nobody
    looked, and absence is not a measurement (PRODUCT_MODEL 5.2).
    """
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.xs)
    if _is_empty(asset):
        lay.addWidget(chip_row("not checked", "This file is empty: it has a "
                               "name and nothing in it to check.", ctx.tokens))
        return box
    if verdict is None or (not verdict.word and not verdict.sentence):
        lay.addWidget(chip_row("not checked",
                               "SRC does not check this kind of file.", ctx.tokens))
        return box
    # What is wrong comes first, in a sentence; what the reader measured
    # stands under it, for who knows the format.
    wrong = view.headline is not None and verdict.word not in ("", "ready")
    lay.addWidget(chip_row(verdict.word or "not checked",
                           view.headline.what if wrong else verdict.sentence,
                           ctx.tokens,
                           reason=reasons_text(view.validation, ctx.advanced)))
    counts = counts_line(view.validation)
    if counts:
        lay.addWidget(caption(counts))
    # *1 note* stood here with nothing to say what it was (2026-12-23).
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    lines = noted(tasks_inspect.validation_rows(asset), ctx.advanced)
    if lines and wrong:
        lay.addWidget(caption("What SRC measured, in the terms of the "
                              "format:"))
    for line in lines:
        lay.addWidget(secondary(line))
    return box


# ------------------------------------------------------- what it is made of -
def _made_of(ctx: DocumentContext, view, asset) -> QWidget:
    """The outline counted by kind, then what the previews found.

    **The walk is asked for, not done here** (revalidation D-4). This called
    ``tasks_inspect.structure_rows(asset)``, which is a pre-order walk of the
    whole outline, on the GUI thread, inside the callback the bridge drains --
    21.6 ms on retail ``FWYL.PSW``, and the shell rebuilds this document four
    times per open. ``Session.structure`` is the same rows, flattened once on
    the worker that opened the file (``adapter/session.py``). Nothing this
    section says changed; only where the walk happened.
    """
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.xs)
    have = ctx.session is not None and asset is not None
    rows = ctx.session.structure(view.locator) if have else ()
    pairs = made_of_rows(rows, view.previews)
    if pairs:
        lay.addWidget(kv_table(pairs, ctx.tokens))
        lay.addWidget(caption(SHELL_SENTENCES["made_of"]))
    else:
        lay.addWidget(secondary(
            "SRC cannot break this file into parts yet."))
    return box


class _Connected(QWidget):
    """What the second, slower half of an open adds to a page.

    Filled in where it stands. The shell used to build the whole page again
    when that half landed, two to four seconds after the first: a painted car
    turned white and back, and a hidden part, a chosen color, or a movie
    already playing was lost with it (2026-12-23).
    """

    def __init__(self, ctx: DocumentContext, view) -> None:
        super().__init__()
        self.ctx = ctx
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(ctx.tokens.spacing.sm)
        self.fill(view)

    def _empty(self) -> None:
        while self._lay.count():
            old = self._lay.takeAt(0).widget()
            if old is not None:
                old.hide()
                old.deleteLater()

    def halt(self, again, why: str = "not_connected") -> None:
        self._empty()

        def go() -> None:
            self.fill(self.ctx.view)
            again()
        self._lay.addWidget(stopped_row(
            self.ctx, SHELL_SENTENCES[why], "Look again", go))
        self.show()

    def fill(self, view) -> None:
        self._empty()
        materials = _materials(self.ctx, view)
        if materials is not None:
            self._lay.addWidget(separator())
            self._lay.addWidget(materials)
        connections = _connections(self.ctx, view)
        if connections is not None:
            self._lay.addWidget(connections)
        # Not shown before it has a parent: that would be a window of its own.
        if self.parentWidget() is not None or not self._lay.count():
            self.setVisible(self._lay.count() > 0)


#: A material's state (``MaterialBinding.state``) in the table's words.
TEXTURE_STATES = {
    "bound": "found", "listed": "could not be read", "missing": "not found",
    "unnamed": "not named", "untextured": "none: a plain color",
    "collision": "none: collision", "shadow": "none: a shadow",
}


#: The name the codec makes for a material that states no texture.
_UNNAMED = re.compile(r"^untextured:material\[(\d+)\]$")


def _materials(ctx: DocumentContext, view) -> QWidget | None:
    """The material bindings phase 2 resolved: role, where its texture lives,
    and — for a listed-but-undecoded one — the codec's own reason (BRIEF 35)."""
    enrichment = view.enrichment
    if enrichment is None:
        return None
    if not enrichment.materials:
        # No binding at all: where the codec said why (a DS vehicle whose
        # loader table gives several liveries), its sentence is the answer.
        session = getattr(ctx, "session", None)
        asset = session.asset(view.locator) if session is not None else None
        from ...adapter import tasks_scene                    # noqa: PLC0415
        note = tasks_scene.material_note(asset)
        return secondary(note) if note else None
    from ...adapter import tasks_scene                        # noqa: PLC0415
    rows = []
    # What was not found comes first: it is what a person looks for here.
    for binding in sorted(enrichment.materials, key=lambda b:
                          not tasks_scene.lacks_texture(b.state)):
        size = ("%d×%d" % (binding.width, binding.height)
                if binding.width and binding.height else "")
        rows.append((_UNNAMED.sub(r"material \1", binding.material),
                     TEXTURE_STATES.get(binding.state, binding.state),
                     binding.source, size, binding.why))
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.xs)
    count = tasks_scene.texture_count(enrichment.materials)
    if count is not None:
        lay.addWidget(secondary("Materials: %s." % count.line()))
    lay.addWidget(simple_table(
        ("Material", "Texture", "Where it is", "Size", "Note"), rows,
        ctx.tokens, empty="No materials were resolved.", stretch_column=4,
        max_height=200))
    return box


def _connections(ctx: DocumentContext, view) -> QWidget | None:
    """*Used by*: how many files the SDK's relation index joins to this one.

    The second phase takes seconds on a worker, so this is a sentence that
    says so, and then the answer (``_Connected``).
    """
    if view.enrichment is None:
        return caption(SHELL_SENTENCES["enriching"])
    count = view.enrichment.relations
    if not count:
        return None
    return secondary("SRC knows %s in this game that %s with this one."
                     % (counted(count, "file"),
                        "goes" if count == 1 else "go"))


registry.register("asset", build)

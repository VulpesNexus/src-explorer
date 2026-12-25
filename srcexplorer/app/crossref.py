r"""EXPLORE surface. The knowledge-to-UI cross-reference: every public
control, and the chain behind it.

Brief §47: *"For major public controls establish UI CONTROL → SEMANTIC DOMAIN
→ SDK API → WRITER/CONSUMER → CERTIFICATE. Mechanically inspectable where
reasonable. A dead public control then becomes obvious."*

This module is that table, as data. It holds **no logic and no Qt**, and — the
reason it lives under ``app/`` rather than under ``adapter/`` — it imports no
``srcsdk``: an SDK API is a *string* here, and
``tests/test_crossref.py`` is what imports it and proves it resolves. A table
that imported what it describes could not be read without loading the thing it
is a map of, and the layering guard (``test_zz_guard``, rule: nothing under
``app/`` imports the SDK) would have to grow an exemption.

**The columns.** The last, ``surface``, says which half of the program the
control belongs to (:mod:`srcexplorer.surface`). The author surface's rows are
its own data and are added here when it is present, so in an exploring build
this table holds exactly the controls that build draws.


* **CONTROL** — the text a person sees, with ``{}`` standing for the subject an
  outcome-named verb carries (*Save CAR1.BGV as it is…* and *Save GLOBAL.TXD
  as it is…* are one decision, not two — the same convention
  ``test_registry_census`` uses, and :func:`matches` is the same rule).
* **DOMAIN** — the semantic domain or registry entry the control acts on, in
  the SDK's nouns.
* **SDK API** — ``module.attribute``: the backend door the chain ends at. Not
  the adapter function in between, because the adapter is a translation layer
  and the question §47 asks is what *knowledge* the control reaches. Where a
  control changes only what this window shows — the camera, a filter, a
  disclosure — the field is empty, which is a stated answer and not a gap.
* **EFFECT** — writer or consumer: what writes the result, or what reads it.
  This is the column that separates an export, which produces a file nothing
  in the game will ever read back, from a writer.
* **CERTIFICATE** — a test module that **drives** this control: presses the
  widget, or calls the callable the control is wired to, or exercises the SDK
  API the control reaches through the adapter. ``NONE`` where none does. A row
  is never given a certificate for a module that merely asserts the control
  *exists*: §49 is explicit that a button that exists and is enabled is not
  parity, and a certificate that means "somebody typed this label in a test"
  would make this column decorative.

  **``NONE`` is a failure from 1.8.0** (register row **RC-Z8**). It was a
  finding the checkpoint counted, and counting it was right while nothing had
  been done about it: the three rows that carried it — *Choose a game…*,
  *Copy* and *Go* — were live controls that no test pressed. All three are
  pressed now, each by the module that owns its surface, and
  ``tests/test_crossref`` fails at any ``NONE`` rather than printing one. The
  cost is stated where it lands: adding a public control to this product now
  costs a line here **and** a test that presses it.

**What ``walked`` means.** The census that produced this table drives the
browse surface offscreen — home, a game, a container, a file, a file with no
game, a source that would not open, settings, About, Research — which is the
same walk ``test_registry_census`` uses and the same one Stage 9 measured the
control count with. ``walked=True`` rows are reached by it and are checked in
**both** directions by ``test_crossref``: every control that walk builds is a
row, and every such row is built by that walk. Pages that need something
created before they exist carry ``walked=False`` and name the module that
drives them, exactly as
``test_registry_census.COVERED_ELSEWHERE`` does, so nothing is uncovered in
silence.
"""
from __future__ import annotations

from dataclasses import dataclass

from .. import surface

#: What the empty SDK-API field means, spelled once.
VIEW_STATE = ""

#: What the empty certificate field means, spelled once.
NONE = "NONE"


@dataclass(frozen=True)
class Control:
    """One public control and the chain behind it."""

    #: The label as drawn, with ``{}`` for an outcome-named subject.
    label: str
    #: Where a person meets it: a page key from the census walk, or
    #: ``"menu: File"``, or the widget that owns it.
    where: str
    #: The semantic domain or registry entry it acts on, in the SDK's nouns.
    domain: str
    #: ``module.attribute`` in ``srcsdk``, or ``""`` for a view-state control.
    sdk_api: str
    #: Writer or consumer: what writes the result, or what reads it.
    effect: str
    #: A test module that drives it, or :data:`NONE`.
    certificate: str
    #: Reached by the browse-surface census walk.
    walked: bool = True
    #: When ``walked`` is False, the module that drives this page.
    driven_by: str = ""
    #: For a row labeled :data:`SUBJECT_NAME`: the subject list whose
    #: controls it covers. Empty for every other row.
    subject_list: str = ""
    #: The surface the control is on.
    surface: str = surface.EXPLORE


#: **The label of a row whose controls carry their subject's own name**
#: (decided 2026-12-11). The Library lists each open game as a button
#: labeled with that subject's name and nothing else, so no
#: fixed text or ``{}`` pattern can name it without matching every label.
#: Such a row is matched by **where the control is built**: the builder sets
#: :data:`SUBJECT_LIST_PROPERTY` to the row's ``subject_list``, and a census
#: records that control as :func:`subject_label` of it. A bare subject name
#: built anywhere else carries no property and still needs a row of its own.
#: The angle brackets make the label one no product text spells, and
#: :func:`matches` compares it by equality.
SUBJECT_NAME = "‹the subject's own name›"

#: The Qt dynamic property a subject list's builder sets on each control.
SUBJECT_LIST_PROPERTY = "crossrefSubjectList"

#: The Library's list of open subjects (``documents/workspaces.py``).
LIBRARY_SUBJECTS = "library-subjects"


def subject_label(subject_list: str) -> str:
    """What a census records for a control built in ``subject_list``: the
    label of that list's row, or a name no row answers to when the list has
    none (so an unknown list fails the census like an unknown control)."""
    for control in CONTROLS:
        if control.label == SUBJECT_NAME and control.subject_list == subject_list:
            return control.label
    return "%s in the unlisted subject list %r" % (SUBJECT_NAME, subject_list)


def matches(label: str, pattern: str) -> bool:
    """Does ``label`` answer to ``pattern``?

    ``{}`` matches a non-empty subject, so an outcome-named verb is one row
    however many cars it is offered on. Copied in shape from
    ``test_registry_census.census_key`` on purpose: two censuses of the same
    window must fold the same labels together, or one of them will report a
    regression the other cannot see.
    """
    if "{}" not in pattern:
        return label == pattern
    head, _sep, tail = pattern.partition("{}")
    return (label.startswith(head) and label.endswith(tail)
            and len(label) > len(head) + len(tail))


def row_for(label: str) -> "Control | None":
    """The row ``label`` answers to, or ``None``."""
    for control in CONTROLS:
        if matches(label, control.label):
            return control
    return None


def findings() -> tuple[Control, ...]:
    """Every row with no certificate — what §47 exists to make obvious.

    Empty on this tree since register row **RC-Z8** (Stage 10A), and
    ``tests/test_crossref`` fails while it is not.
    """
    return tuple(c for c in CONTROLS if c.certificate == NONE)


#: The menu that holds the open page's own verbs, pinning, and the address.
#: Nothing in it edits anything in an exploring build, so there it is named
#: for what it acts on.
VERBS_MENU: str = surface.table("VERBS_MENU", "Selection")

#: The four menu-bar **titles**, which are the one part of this window's
#: public vocabulary :data:`CONTROLS` has no row for.
#:
#: A row here would be a lie about the column that matters: a menu title
#: reaches no knowledge, writes nothing and reads nothing — it opens a menu —
#: so it has no domain, no SDK door and no writer-or-consumer answer, and the
#: certificate column would have to say *the test that proves File exists*,
#: which is the decorative certificate the module docstring above refuses.
#: The titles are still vocabulary, because a document that writes *File >
#: Open game…* is naming this product's menu bar and a gate needs to know
#: that *File* is one of ours.
#:
#: **Mirrors** ``app/main.REQUIRED_MENUS``, minus Qt's ``&`` mnemonic marker
#: — that tuple is what ``menus.build`` actually passes to ``addMenu`` and is
#: therefore the source; this is the drawn reading of it, and
#: ``tests/test_crossref`` fails if the two ever disagree. It is spelled
#: again rather than imported because ``main`` imports Qt and this module
#: must stay importable with no Qt at all (module docstring above), which is
#: what lets a gate outside this package read the vocabulary from a package
#: or a checkout.
MENUS: tuple[str, ...] = ("File", VERBS_MENU, "View", "Help")

#: The typographic folds, spelled as escapes so that a no-break space is
#: visible in this source rather than being a character nobody can see. Every
#: one of them was measured against the shipped guides, where the difference
#: between a document's name for a control and the window's was typographic
#: in every case: ``Apply edits...`` against *Apply edits…*, and
#: ``Export Diagnostic Bundle…`` against *Export diagnostic bundle…*.
_FOLDS = {
    "\u2026":    "...",  # the typographic ellipsis
    "\u2018":    "'",    # left single quotation mark
    "\u2019":    "'",    # right single quotation mark -- an apostrophe, usually
    "\u201c":    '"',    # left double quotation mark
    "\u201d":    '"',    # right double quotation mark
    "\u00a0":    " ",    # no-break space
    "\u202f":    " ",    # narrow no-break space
}


def normalize(text: str) -> str:
    """The one fold both sides of a name comparison go through.

    A document and a window rarely spell a control the same way, and every
    difference measured on the shipped guides was typographic rather than
    semantic: ``Apply edits...`` against the window's ``Apply edits…``, and
    ``Export Diagnostic Bundle…`` against the product's *Export diagnostic
    bundle…*. Four folds cover all of them, and the fifth is Qt's:

    * ``…`` becomes ``...``, because Markdown carries either;
    * curly quotes become straight ones, because an editor substitutes them;
    * a no-break space (and the narrow one) becomes an ordinary space;
    * Qt's ``&`` mnemonic marker is dropped, so ``&File`` and ``File`` are one
      name — this is why :data:`MENUS` can mirror ``main.REQUIRED_MENUS``;
    * runs of whitespace collapse to one space, and the ends are trimmed,
      because a line wrap in a document is not a different control.

    **Case is preserved.** *Apply edits…* and *APPLY EDITS…* are different
    drawn text and a gate that folded them would stop being able to report
    the one real case error the guides have; the caller that wants a
    case-insensitive read can lower both sides itself and say so.

    Idempotent by construction — it is run to a fixpoint, and
    ``tests/test_crossref`` checks that on every label this product draws,
    because a fold applied twice by two consumers of one census must not
    produce a third string.
    """
    seen = text
    for _pass in range(4):
        folded = seen
        for bad, good in _FOLDS.items():
            folded = folded.replace(bad, good)
        folded = _drop_mnemonics(folded)
        folded = " ".join(folded.split())
        if folded == seen:
            return folded
        seen = folded
    return seen                                              # pragma: no cover


def _drop_mnemonics(text: str) -> str:
    """``&`` before a letter or digit is Qt's mnemonic marker, not a word."""
    out = []
    index = 0
    while index < len(text):
        char = text[index]
        nxt = text[index + 1:index + 2]
        if char == "&" and nxt[:1].isalnum():
            index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)


def vocabulary() -> frozenset[str]:
    """Every name this window's public surface answers to, normalized.

    The menu titles, and every control label — the four labels carrying
    ``{}`` included, as the *patterns* they are, because folding a subject
    away here would turn *Create a car from {}…* into a name no document ever
    writes. A resolver checks membership first and falls back to
    :func:`row_for`, which is the one place ``{}`` is interpreted.

    This is the **curated** half of the vocabulary and it is deliberately not
    the whole oracle: a gate whose only oracle is a hand-maintained table can
    be made green by editing the table. ``testing/uicensus.py`` builds the
    census this set seeds and a live or packaged window widens it;
    ``srcsdk.tools.docgate`` resolves against the census, never against this
    function directly.
    """
    names = {normalize(control.label) for control in CONTROLS}
    names.update(normalize(title) for title in MENUS)
    return frozenset(names)


CONTROLS: tuple[Control, ...] = (
    # ---------------------------------------------------------------- home --
    Control("Open game…", "home · the header · menu: %s" % VERBS_MENU,
            "GAME / SOURCE identity: what a folder or an image is",
            "srcsdk.model.gamesource.describe",
            "consumer — nothing is written; the answer seeds the container "
            "chain",
            "test_registry_census"),
    # The one prompt and the two direct routes (register row C-3). *Open
    # game…* is the label for the person who has not decided which kind of
    # source they have; *File* is where the person who has says so in one
    # press, and Ctrl+O is on the image route because that is the one the
    # double ask used to open first.
    Control("Open disc image…", "menu: File",
            "GAME / SOURCE identity: what an image is, and which containers "
            "this SDK can open",
            "srcsdk.core.openable.image_filters",
            "consumer — the chooser's filter is the SDK's own list of what "
            "it reads; the answer seeds the container chain",
            "test_window_state"),
    Control("Open game folder…", "menu: File",
            "GAME / SOURCE identity: what a folder is",
            "srcsdk.model.gamesource.describe",
            "consumer — nothing is written; the answer seeds the container "
            "chain",
            "test_window_state"),
    # One file that belongs to no game, the Files group's own route (RC-C20).
    # Home promised it; no control reached it until 2026-10-22.
    Control("Open file…", "menu: File",
            "ASSET identity: what one loose file is",
            "srcsdk.tools.openasset.OpenAsset",
            "consumer — nothing is written; the file becomes a row under "
            "Files and opens its own document",
            "test_open_file_and_drop"),
    Control("Disc image…", "the Open game prompt",
            "GAME / SOURCE identity: which kind of source the person has",
            VIEW_STATE,
            "view state — it chooses which one chooser opens; nothing is "
            "read until that chooser is answered",
            "test_window_state", walked=False,
            driven_by="test_window_state"),
    Control("Game folder…", "the Open game prompt",
            "GAME / SOURCE identity: which kind of source the person has",
            VIEW_STATE,
            "view state — it chooses which one chooser opens; nothing is "
            "read until that chooser is answered",
            "test_window_state", walked=False,
            driven_by="test_window_state"),
    # The Library's subject list: one button per open game,
    # labeled with the subject's own name (DESIGN.md, December 6: "Entry
    # pages offer games already in the library before subject lists").
    Control(SUBJECT_NAME, "home (the Library's subject list)",
            "",
            VIEW_STATE,
            "navigation — shows that subject's own document; nothing is "
            "read or written that selecting it in the tree would not",
            "test_crossref", subject_list=LIBRARY_SUBJECTS),
    # ---------------------------------------------------------------- game --
    Control("{} vehicles", "game",
            "ENTITY: the vehicles the SDK groups in a game",
            "srcsdk.knowledge.entities.census",
            "navigation — shows the game's vehicles; nothing is decoded",
            "test_browse_is_broader"),
    Control("{} tracks", "game",
            "ENTITY: the tracks the SDK groups in a game",
            "srcsdk.knowledge.entities.census",
            "navigation — shows the game's tracks; nothing is decoded",
            "test_browse_is_broader"),
    # ----------------------------------------------------------- container --
    Control("Show in source", "container · asset · placeholders · menu: %s" % VERBS_MENU,
            "LOCATOR: the address of a thing inside a source",
            "srcsdk.core.locator.resolve",
            "consumer — navigation only",
            "test_registry_census"),
    # Drawn only on a file the SDK reads as a font, which the browse walk's
    # one asset is not.
    Control("Export font (.fnt and PNG)…", "asset",
            "font export: an AngelCode .fnt, its PNG and a description "
            "per font",
            "srcsdk.tools.fontexport.build",
            "one-way — a glyph table and a picture of every glyph",
            "test_font_actions", walked=False,
            driven_by="test_font_actions"),
    Control("Export 3D scene (glTF)…", "asset",
            "scene export: the 3D view's own scene, one .glb",
            "srcsdk.model.gltf.standalone_glb",
            "one-way — a file any glTF reader opens, with the textures, "
            "opacity, and lighting the view shows",
            "test_gltf_export"),
    Control("Export mesh (OBJ), {}…", "track",
            "mesh export: the whole track, one way round, with its pictures",
            "srcsdk.model.export.write_bundle",
            "one-way — geometry and its pictures, for any 3D program",
            "test_player_exports"),
    Control("Export 3D scene (glTF), {}…", "track",
            "scene export: the whole track, one way round, one .glb",
            "srcsdk.model.gltf.standalone_glb",
            "one-way — a file any glTF reader opens, with the textures, "
            "opacity, and lighting the view shows",
            "test_player_exports"),
    Control("Export mesh (OBJ)…", "asset",
            "mesh export: OBJ, its .mtl, and a .png per resolved texture",
            "srcsdk.model.export.write_bundle",
            "one-way — geometry and its pictures, for any 3D program",
            "test_slice_asset"),
    Control("Export textures…", "asset",
            "raster export: one PNG per viewable image track",
            "srcsdk.model.export.write_png",
            "one-way — the pixels the codec decoded",
            "test_slice_asset"),
    # The page of several selected rows. A button that takes some of them says
    # how many: *Export 3D scenes (glTF), 2 of 5…*.
    Control("Export 3D scenes (glTF)…", "asset",
            "3D scenes of several files, cars, or tracks: one .glb each, as "
            "the page of each opens",
            "srcsdk.model.gltf.standalone_glb",
            "one-way — the scene as the view opens it",
            "test_several_rows", walked=False,
            driven_by="test_several_rows"),
    Control("Export meshes (OBJ)…", "asset",
            "mesh export of several files, cars, or tracks",
            "srcsdk.model.export.write_bundle",
            "one-way — geometry and its pictures, for any 3D program",
            "test_several_rows", walked=False,
            driven_by="test_several_rows"),
    Control("Export sounds as WAV…", "asset",
            "audio of several files: one wave per track that decodes",
            "srcsdk.model.audio.Waveform",
            "one-way — a decoded copy, not the game's bytes",
            "test_several_rows", walked=False,
            driven_by="test_several_rows"),
    Control("Save copies as they are…", "asset",
            "copies of several files, byte for byte",
            "srcsdk.core.openable.read",
            "nothing — the bytes behind each address, unchanged",
            "test_several_rows", walked=False,
            driven_by="test_several_rows"),
    Control("Export JSON…", "asset",
            "the asset document: identity, diagnostics, codec, outline; on an "
            "executable page, the build identity and its fields",
            "srcsdk.tools.openasset.OpenAsset",
            "one-way — a report about the file, not a form of it",
            "test_slice_asset"),
    Control("Export sound as WAV…", "asset",
            "audio: one wave per preview track whose samples decode, from "
            "whichever codec produced it",
            "srcsdk.model.audio.Waveform",
            "one-way — the SDK's own PCM encoder, the bytes Play hears",
            "test_export_paths"),
    Control("Export movie as MKV…", "asset",
            "video: the pictures and every sound track of one movie",
            "srcsdk.tools.moviefile.write",
            "one-way — pictures copied, never encoded again; the file is "
            "read back and compared before it is handed over",
            "test_movieplayer"),
    Control("Export streams as they are…", "asset",
            "video: every elementary stream a codec delimits",
            "srcsdk.core.videostream.write",
            "one-way — extraction byte for byte, read back before it "
            "returns; never a decode",
            "test_export_paths"),
    Control("Save {} as it is…", "asset",
            "ASSET bytes behind any address: a file, a disc member, a member "
            "a container lists",
            "srcsdk.core.locator.resolve",
            "one-way — the stored bytes, unchanged",
            "test_export_paths"),
    Control("Technical details", "asset",
            "",
            VIEW_STATE,
            "navigation — opens the Research document about this file",
            "test_registry_census"),
    # ------------------------------------------------------- car and track --
    Control("Open the car model", "car",
            "ASSET identity: the file that carries the vehicle",
            "srcsdk.knowledge.entities.census",
            "navigation — opens that file's page",
            "test_entity_pages"),
    Control("Open the model", "car",
            "ASSET identity: the file that carries a vehicle of the traffic "
            "or of a rival",
            "srcsdk.knowledge.entities.census",
            "navigation — opens that file's page",
            "test_entity_pages", walked=False, driven_by="test_entity_pages"),
    Control("Open the track", "track · asset (a file of a track)",
            "ASSET identity: the world the track is drawn from",
            "srcsdk.knowledge.entities.census",
            "navigation — opens that file's page",
            "test_entity_pages", walked=False, driven_by="test_entity_pages"),
    Control("Open the track, {}", "track",
            "ASSET identity: the world of one direction or course",
            "srcsdk.knowledge.entities.census",
            "navigation — opens that file's page",
            "test_entity_pages"),
    # ------------------------------------------------------- failed source --
    Control("Open it as a file", "failed_source",
            "ASSET identity, with no game around it",
            "srcsdk.tools.openasset.OpenAsset",
            "consumer — the file is read, never written",
            "test_loose_files"),
    Control("Open the folder it is in", "failed_source",
            "GAME / SOURCE identity",
            "srcsdk.model.gamesource.describe",
            "consumer — a listing",
            "test_registry_census"),
    Control("Choose a game…", "failed_source (the refusal banner's primary "
                              "action)",
            "GAME / SOURCE identity",
            "srcsdk.model.gamesource.describe",
            "consumer — the chooser, then a listing",
            "test_slice_errors"),
    # -------------------------------------------- settings and diagnostics --
    Control("Export diagnostic bundle…", "settings · about · menu: %s" % VERBS_MENU,
            "SUPPORT BUNDLE: what SRC may send about this machine",
            "srcsdk.core.support.write",
            "writer — a .zip the person chooses the path of; the consumer is "
            "a human reading a bug report",
            "test_action_wiring"),
    Control("Save the log…", "settings · about",
            "DEVELOPER LOG: what SRC did in this session",
            "srcsdk.core.devlog.format_record",
            "writer — a text file; nothing reads it back",
            "test_registry_census"),
    Control("Diagnostics…", "settings · about",
            "",
            VIEW_STATE,
            "navigation — opens the Diagnostics tab",
            "test_slice_settings"),
    # ------------------------------------------------------------ research --
    Control("Compute digests…", "research",
            "PROVENANCE: SHA-256, MD5, CRC-32 of a file on disc",
            "srcsdk.tools.provenance.digests",
            "consumer — reads the file; nothing is written, and nothing is "
            "hashed until this is pressed",
            "test_slice_asset"),
    Control("Refresh the log", "research",
            "DEVELOPER LOG",
            "srcsdk.core.devlog.records",
            "consumer — re-reads the in-process log",
            "test_registry_census"),
    Control("Reset", "settings",
            "SETTINGS: put one preference back to its default",
            "srcsdk.core.settings.get",
            "writer — core.settings",
            "test_slice_settings"),
    Control("Open folder", "settings · diagnostics",
            "",
            VIEW_STATE,
            "consumer — reveals a produced file in the desktop shell",
            "test_slice_h_build_share"),
    Control("Details…", "failed_source · settings (the banner)",
            "",
            VIEW_STATE,
            "disclosure — expands the refusal's own detail; wired outside "
            "the button dispatcher, which is why it is named in "
            "test_action_wiring._KNOWN_INERT",
            "test_action_wiring"),
    # ----------------------------------------------------------- the About --
    Control("Show the SRC license", "about",
            "",
            VIEW_STATE,
            "consumer — this product's own GPL text, the copy that ships "
            "beside this build, read in the window",
            "test_slice_settings"),
    Control("Show the third-party notices", "about",
            "",
            VIEW_STATE,
            "consumer — every component that ships, with its license and "
            "where its source is, read in the window",
            "test_slice_settings"),
    Control("Open the license folder", "about",
            "",
            VIEW_STATE,
            "consumer — the folder with every license text, in the file "
            "manager",
            "test_slice_settings"),
    # -------------------------------------------------------- the viewport --
    Control("Frame all", "asset (the viewport toolbar)",
            "",
            VIEW_STATE,
            "view state — the camera; the scene is untouched",
            "test_view3d_camera"),
    Control("Frame selected", "asset (the viewport toolbar)",
            "",
            VIEW_STATE,
            "view state — the camera",
            "test_view3d_camera"),
    # The rest of the bar, one icon each since 2026-12-12 (DESIGN.md, that
    # day's review): the names below are the buttons' own text, kept for a
    # screen reader and for this table while the bar draws only the icon.
    Control("Center on selection", "asset (the viewport toolbar)",
            "",
            VIEW_STATE,
            "view state — the point the camera turns about; zoom and angle "
            "are kept",
            "test_view_controls"),
    Control("Reset view center", "asset (the viewport toolbar)",
            "",
            VIEW_STATE,
            "view state — the camera turns about the scene's middle again",
            "test_view_controls"),
    Control("Isolate", "asset (the viewport toolbar)",
            "",
            VIEW_STATE,
            "view state — draws only the selection; picking inside it "
            "leaves it as it is",
            "test_view_controls"),
    Control("Grid", "asset (the viewport toolbar)",
            "",
            VIEW_STATE,
            "view state — the ground grid",
            "test_view_controls"),
    Control("Mark loose parts", "asset (the viewport toolbar)",
            "ROLE TAXONOMY: which placements come off in a crash",
            "semantics.explorer.roles.DEFAULTS",
            "view state — dims those placements; nothing in the scene moves",
            "test_view3d_roles"),
    Control("Only this file", "asset (the viewport toolbar)",
            "TRACK COMPOSITE: the world's own companions",
            "srcexplorer.adapter.tasks_track_scene.prepare",
            "consumer — read-only; draws the opened file without the rest of "
            "its track",
            "test_logical_sidecar_role"),
    Control("Object list", "asset (the viewport toolbar)",
            "",
            VIEW_STATE,
            "disclosure — the scene's objects beside the view",
            "test_view_controls"),
    Control("View options", "asset (the viewport toolbar)",
            "",
            VIEW_STATE,
            "disclosure — a menu of view state: roles, details, the bar, "
            "the screen",
            "test_view3d_refinement"),
    Control("Full screen", "asset (over the 3D view)",
            "",
            VIEW_STATE,
            "view state — the viewport takes the whole screen",
            "test_view_controls"),
    Control("Leave full screen", "asset (over the 3D view)",
            "",
            VIEW_STATE,
            "view state — the viewport returns to its place",
            "test_view_controls", walked=False,
            driven_by="test_view_controls"),
    Control("Show controls", "asset (over the 3D view)",
            "",
            VIEW_STATE,
            "disclosure — brings the viewport's bar back",
            "test_view_controls"),
    Control("Load it again", "asset (after Stop)",
            "PREVIEW: the scene, the textures, or the movie Stop ended",
            "srcsdk.tools.openasset.OpenAsset",
            "consumer — asks for the same reading once more",
            "test_stopped_work", walked=False, driven_by="test_stopped_work"),
    Control("Read it now", "asset (after Stop)",
            "ASSET: the file whose opening Stop ended",
            "srcsdk.tools.openasset.OpenAsset",
            "consumer — opens the file after all",
            "test_stopped_work", walked=False, driven_by="test_stopped_work"),
    Control("Look again", "asset (after Stop)",
            "RELATIONS: the files this one connects to",
            "srcsdk.knowledge.relations.about",
            "consumer — looks for them after all",
            "test_stopped_work", walked=False, driven_by="test_stopped_work"),
    Control("Open", "a Recent row reached with the arrow keys",
            "RECENT: the file or the game the row names",
            "srcsdk.core.settings.recent_entries",
            "navigation — goes to it, opening its disc image if need be",
            "test_recent_opens", walked=False, driven_by="test_recent_opens"),
    Control("Finish the export", "the question on closing",
            "",
            VIEW_STATE,
            "view state — the window closes when the files are written",
            "test_close_while_writing", walked=False,
            driven_by="test_close_while_writing"),
    Control("Stop and close", "the question on closing",
            "WRITERS: no new file, and no half one",
            "srcsdk.core.atomicwrite.stopping",
            "the export ends at a whole file, and the window closes",
            "test_close_while_writing", walked=False,
            driven_by="test_close_while_writing"),
    Control("Show the whole track", "asset",
            "TRACK COMPOSITE: the world a component belongs to",
            "srcexplorer.adapter.tasks_track_scene.offer",
            "navigation — opens the track's world with the files that "
            "belong to it",
            "test_track_world_pointer", walked=False,
            driven_by="test_track_world_pointer"),
    Control("Show all", "asset (the viewport toolbar)",
            "ROLE TAXONOMY: which placements the filter withholds",
            "semantics.explorer.roles.DEFAULTS",
            "view state — the filter; nothing in the scene moves",
            "test_view3d_roles"),
    # Hide and restore single objects (DESIGN.md, ninth screenshot
    # refinement, December 8: "Delete hides the selected geometry"; explicit
    # role-off and Hide selected take precedence for their own placements).
    Control("Hide selected", "asset (the viewport toolbar)",
            "",
            VIEW_STATE,
            "view state — withholds the selected placements; isolation and "
            "role filters stay as they are, and the scene is untouched",
            "test_scene_refine7"),
    Control("Show hidden", "asset (the viewport toolbar)",
            "",
            VIEW_STATE,
            "view state — restores what Hide selected withheld; role filters "
            "still apply",
            "test_scene_refine7"),
    # The same button while something is hidden: it names how many
    # placements it restores (``Viewport._sync_buttons``), and ``{}`` holds
    # that count (2026-12-12). Drawn only after *Hide selected*, which the
    # browse walk never presses.
    Control("Show hidden ({})", "asset (the viewport toolbar)",
            "",
            VIEW_STATE,
            "view state — restores the placements Hide selected withheld, "
            "as many as the label counts; role filters still apply",
            "test_crossref", walked=False, driven_by="test_crossref"),
    # The shared raster browser (DESIGN.md, sixth screenshot refinement,
    # December 7: "Fit, Actual Size, zoom, transparency and checkerboard";
    # "Presentation controls do not imply a new format writer").
    Control("Fit", "asset (the raster browser)",
            "",
            VIEW_STATE,
            "view state — scales the drawn picture to the pane; the decoded "
            "pixels are unchanged",
            "test_image_controls"),
    Control("Actual size", "asset (the raster browser)",
            "",
            VIEW_STATE,
            "view state — draws one image pixel per screen pixel; the decoded "
            "pixels are unchanged",
            "test_image_controls"),
    # The decoded-text editor (DESIGN.md, seventh screenshot refinement,
    # December 7, and the eighth: document Find with Previous/Next).
    Control("Previous", "loose · asset (the text reader's Find)",
            "",
            VIEW_STATE,
            "view state — moves the selection to the previous match, "
            "wrapping",
            "test_database_edit"),
    Control("Next", "loose · asset (the text reader's Find)",
            "",
            VIEW_STATE,
            "view state — moves the selection to the next match, wrapping",
            "test_database_edit"),
    Control("Go", "asset · research (the hex window)",
            "",
            VIEW_STATE,
            "view state — moves the byte window and selects the part that "
            "owns the offset",
            "test_slice_asset"),
    # One *Recent* submenu became two on 2026-12-06 (DESIGN.md, third
    # screenshot refinement: "Recent files and Recent games are separate
    # menus"). One history, divided by `tasks_bulk.recent_groups`
    # (`test_uicensus` asserts the division); the door is the same.
    Control("Recent files", "menu: File",
            "RECENT: what this person opened and produced, minus whole games",
            "srcsdk.core.recent.remember",
            "consumer here; the writer is every route that opens something",
            "test_adapter_core_doors"),
    Control("Recent games", "menu: File",
            "RECENT: the game folders and whole disc images this person opened",
            "srcsdk.core.recent.remember",
            "consumer here; the writer is every route that opens a game",
            "test_adapter_core_doors"),
    Control("Close source and its documents", "menu: File",
            "",
            VIEW_STATE,
            "view state — closes the selected source and the documents it "
            "owns; the files are untouched",
            "test_workbench"),
    Control("Close selection", "menu: File",
            "",
            VIEW_STATE,
            "view state — clears the container chain",
            "test_registry_census"),
    Control("Quit", "menu: File",
            "",
            VIEW_STATE,
            "view state — closes the window",
            "test_registry_census"),
    Control("Pin", "menu: %s" % VERBS_MENU,
            "",
            VIEW_STATE,
            "view state — lists the row under Pinned at the top of the tree; "
            "one state with the inspector's Pin (2026-10-24)",
            "test_navigation_fixes"),
    Control("Copy address", "menu: %s" % VERBS_MENU,
            "LOCATOR: the canonical address of the selection",
            "srcsdk.core.locator.resolve",
            "consumer — the clipboard, for a bug report",
            "test_registry_census"),
    Control("Advanced", "menu: View",
            "",
            VIEW_STATE,
            "disclosure — adds rows under the same headings (UXRN D11)",
            "test_advanced_expert_rows"),
    Control("Inspector", "menu: View",
            "",
            VIEW_STATE,
            "disclosure — shows or hides the facts column",
            "test_registry_census"),
    Control("Source pane", "menu: View",
            "",
            VIEW_STATE,
            "disclosure — shows or folds the source pane beside the document",
            "test_pane_fold"),
    Control("Research", "menu: View",
            "FORMATS and CODEC registries",
            "srcsdk.core.formats.all_formats",
            "consumer — the registries, read-only",
            "test_advanced_expert_rows"),
    Control("Theme", "menu: View",
            "THEME: the backend's own theme names",
            "srcsdk.core.theme.choice",
            "writer — core.settings; both shells honor it",
            "test_slice_settings"),
    Control("Density", "menu: View",
            "",
            VIEW_STATE,
            "view state — this shell's own row heights",
            "test_design_tokens"),
    Control("Filter the tree", "menu: View",
            "",
            VIEW_STATE,
            "view state — focuses the source pane's filter",
            "test_registry_census"),
    Control("Home", "menu: View",
            "",
            VIEW_STATE,
            "view state — clears the selection",
            "test_registry_census"),
    Control("Show the guides folder", "menu: Help",
            "",
            VIEW_STATE,
            "consumer — reveals the folder the guides ship in",
            "test_registry_census"),
    Control("Settings", "menu: File · home (the Library)",
            "PREFERENCES: the choices stored in the settings file",
            "srcsdk.core.settings",
            "consumer — opens the Settings document on its first tab",
            "test_settings_columns"),
    Control("About", "menu: Help",
            "PRODUCT IDENTITY: version, build, and what this copy is",
            "srcsdk.core.version.identity",
            "consumer — read-only",
            "test_slice_settings"),
) + tuple(Control(**row, surface=surface.AUTHOR)
          for row in surface.table("CONTROLS"))

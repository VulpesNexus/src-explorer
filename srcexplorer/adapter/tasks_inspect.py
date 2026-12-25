"""EXPLORE surface. Inspection tasks: rows for the structure, metadata, validation, evidence,
capability, format, and help surfaces; export JSON; diagnostics; the log.

Every function takes the backend object the ``Session`` holds (an
``OpenAsset``, an ``OpenExecutable``, an ``OutlineNode``) and returns plain
rows from ``models``. Where the current Explorer composes a surface in a
widget method whose body is pure (``_node_metadata``, ``_executable_metadata``,
``_export_dict``, ``_fill_validation``, ``_fill_evidence``), the *composition*
is reproduced here — row order and wording — over the same backend calls
(map §4.8). Where the composition is already a module function
(``_identification_rows``, ``_first_note_text``, ``_no_reader_text``,
``_audio_lives_in_the_video_tab``) it is imported.
"""
from __future__ import annotations

import json
import os
import time
from collections import Counter
from typing import Any, Callable

from .. import surface
from . import bootstrap, vocab
from .compose import build_ref_view, health_view
from .models import (BuildRefView, CodecRow, DiagnosticBundle, EvidenceRow,
                     FormatRow, Health, HelpDoc, LogRecord, MetadataRow,
                     StructureRow, ValidationRow)

bootstrap.import_sdk()

from srcsdk.core import buildid, devlog, formats, formatregistry  # noqa: E402
from srcsdk.core import provenance, title  # noqa: E402
from srcsdk.core import atomicwrite  # noqa: E402
from srcsdk.core import support as support_mod  # noqa: E402
from srcsdk.core import version as version_mod  # noqa: E402
from srcsdk.knowledge import sourcehealth  # noqa: E402
# **Which readers exist, and what one may be asked to do** (RC-K9).
# `core.formats` owns *formats*; this owns *codecs*, and the two are not
# derivable from one another. It is the Tk-free half of what
# `tools.formatspanel` renders for the incumbent.
from srcsdk.tools import codecdirectory  # noqa: E402
# **The Tk-free owners, not the two windows** (register RC-P1c). This read
# `tools.explorer_gui`, which imports `tkinter` at module level, for names
# that have lived in `tools.openasset` since Stage 1b -- so `import
# srcexplorer.adapter` loaded Tcl/Tk into the Qt product, which is the
# 7.4 MiB payload RC-P1 exists to remove (Stage 3 verification, L-2).
from srcsdk.tools import openasset  # noqa: E402

#: ``openasset.GRADE_TEXT`` — the words for a provenance grade.
GRADE_TEXT = dict(openasset.GRADE_TEXT)

#: Where this package keeps its own guides. Beside the code, so a checkout, a
#: clone, and a frozen build all find them the same way.
GUIDES_ROOT = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "guides")

#: The guides of the exploring build, in the order a person needs them:
#: ``(title, file name, reading path, what it gives you)``.
GUIDES = (
    ("Getting started", "GETTING_STARTED.md", "start",
     "Open a game, find your way around the window, and see your first car."),
    ("Where things are on each disc", "WHERE_THINGS_ARE.md", "start",
     "Which folder holds the cars, the tracks, the music, and the menus."),
    ("Looking at cars, tracks, and textures", "LOOKING.md", "start",
     "Move the camera, change the paint, and read what a page tells you."),
    ("Exporting", "EXPORTING.md", "start",
     "What each export writes, and what opens it."),
    ("What to expect from each game", "WHAT_TO_EXPECT.md", "reference",
     "What SRC reads of each game and platform, and what it does not."),
    ("The builds SRC knows", "BUILDS.md", "reference",
     "Every release, demo, and prototype it was checked with, by number."),
    ("Report a problem", "REPORT_A_PROBLEM.md", "reference",
     "What to send when something looks wrong."),
)


# ------------------------------------------------------------ structure ------
#: What :func:`grow_outline` calls the bytes a codec has no name for.
NOT_READ = "not accounted for"


def grow_outline(asset) -> None:
    """Give an outline that is one row, *Vehicle container*, the parts its
    codec accounts for byte by byte (``Codec.spans``). A car of Burnout 3 and
    later has hundreds, and *Technical details* promised a structure and showed
    that one row (2026-12-24)."""
    from srcsdk.core import outline                            # noqa: PLC0415
    root, codec = getattr(asset, "outline", None), getattr(asset, "codec", None)
    if root is None or root.children or not hasattr(codec, "spans"):
        return
    try:
        spans = codec.spans(asset.model, asset.blob, asset.ctx).spans()
    except Exception:                                          # noqa: BLE001
        return                      # an account of the bytes, not a reading
    if len(spans) < 2:
        return
    times, met, nodes = Counter(s.owner for s in spans), Counter(), {(): root}
    for span in spans:
        # ``bgv/lod0/wheel[0]/mesh1 CB4VehicleMesh``
        words = (span.owner.partition("/")[2] or NOT_READ).split("/")
        if times[span.owner] > 1:
            met[span.owner] += 1
            words.append("%s %d" % (words[-1], met[span.owner]))
        key = ()
        for word in words:
            parent, key = nodes[key], key + (word.partition(" CB")[0],)
            if key not in nodes:
                nodes[key] = parent.add(outline.OutlineNode(
                    word, outline.LEAF, span.offset, 0, span.grade))
        node = nodes[key]
        node.label, node.offset, node.size = words[-1], span.offset, span.length
        node.detail, node.claim = str(span.detail or ""), span.claim or ""
    for node, _depth in reversed(list(root.walk())):
        if node is not root and node.children:
            node.kind = outline.CONTAINER
            ends = [node.end, *(child.end for child in node.children)]
            node.offset = min(node.offset, *(
                child.offset for child in node.children))
            node.size = max(ends) - node.offset
    # The gaps between the parts reach over the whole file, and come last.
    root.children.sort(key=lambda node: node.label == NOT_READ)


def structure_rows(asset, max_nodes: int = 50000) -> tuple[StructureRow, ...]:
    """The outline, flattened pre-order with parent ids, for a tree model.
    ``id`` is the pre-order index; the root's parent is -1."""
    outline = getattr(asset, "outline", None)
    if outline is None:
        return ()
    rows: list[StructureRow] = []
    stack: list[tuple[Any, int, int]] = [(outline, -1, 0)]
    while stack and len(rows) < max_nodes:
        node, parent, depth = stack.pop()
        nid = len(rows)
        rows.append(StructureRow(
            id=nid, parent=parent, depth=depth, label=str(node.label),
            kind=node.kind, grade=node.grade,
            grade_text=GRADE_TEXT.get(node.grade, node.grade),
            offset=node.offset, size=node.size, detail=node.detail or "",
            claim=node.claim or "", children=len(node.children)))
        for child in reversed(node.children):
            stack.append((child, nid, depth + 1))
    return tuple(rows)


def node_at(asset, node_id: int):
    """The ``OutlineNode`` behind a ``StructureRow.id`` (pre-order index)."""
    outline = getattr(asset, "outline", None)
    if outline is None:
        return None
    for i, (node, _depth) in enumerate(outline.walk()):
        if i == node_id:
            return node
    return None


def node_at_offset(asset, offset: int):
    """Hex → structure: ``OutlineNode.find_at`` (the reverse sync)."""
    outline = getattr(asset, "outline", None)
    return outline.find_at(offset) if outline is not None else None


# ------------------------------------------------------------- metadata ------
def identification_rows(asset) -> tuple[MetadataRow, ...]:
    """The pinned identification block — ``openasset.identification_rows``
    verbatim (a module function; imported, not copied)."""
    return tuple(MetadataRow(f, str(v))
                 for f, v in openasset.identification_rows(asset))


def node_metadata_rows(node) -> tuple[MetadataRow, ...]:
    """``Explorer._node_metadata`` (explorer_gui.py:4707): the four rules —
    understanding, evidence claim, file offset, total size — then the codec's
    own fields, unchanged."""
    if node is None:
        return ()
    rows = [MetadataRow("understanding", GRADE_TEXT.get(node.grade, node.grade))]
    if node.claim:
        rows.append(MetadataRow("evidence claim", str(node.claim)))
    if node.offset is not None:
        rows.append(MetadataRow("file offset", "0x%X (%d)" % (node.offset,
                                                              node.offset)))
    if node.size is not None:
        rows.append(MetadataRow("total size", "%d bytes" % node.size))
    for k, v in node.fields.items():
        rows.append(MetadataRow(str(k), str(v)))
    return tuple(rows)


def executable_metadata_rows(x) -> tuple[MetadataRow, ...]:
    """``Explorer._executable_metadata`` (explorer_gui.py:3806), minus its
    ``_generation_rows`` (corpus-rooted, map §4.12): the build's identity with
    the witness for each row, then the image's own facts."""
    ident = getattr(x, "identity", None)
    rows = [("path", x.path)]
    if ident is not None:
        rows.append(("title", x.title_name))
        rows.append(("build", x.build_label or "unidentified"))
        if x.canonical_name:
            rows.append(("canonical name", x.canonical_name))
        claim = (ident.claim("build") or ident.claim("canonical")
                 or ident.claim("title"))
        if claim is not None:
            rows.append(("identified by", "%s -- %s"
                         % (claim.witness, claim.evidence)))
            extra = [w for w in ident.corroborated(claim.field)
                     if w != claim.witness]
            if extra:
                rows.append(("corroborated by", ", ".join(extra)))
        else:
            rows.append(("identified by",
                         "no witness named this build: neither its SHA-256, "
                         "nor a declared image digest, nor a catalog "
                         "identifier"))
        for field in ("build_type", "region", "identifier", "catalog",
                      "platform", "host"):
            c = ident.claim(field)
            if c is not None:
                rows.append((field.replace("_", " "),
                             "%s   [%s]" % (c.value, c.witness)))
        if ident.answer("sha256"):
            rows.append(("file sha256", ident.answer("sha256")))
        for field, have, others in ident.disagreements():
            rows.append(("disagreement: %s" % field,
                         "%s (%s) vs %s"
                         % (have.value, have.witness,
                            "; ".join("%s (%s)" % (o.value, o.witness)
                                      for o in others))))
    if not x.ok:
        for n in x.notes:
            rows.append((n.title, n.what))
        return tuple(MetadataRow(f, str(v)) for f, v in rows)
    e = x.executable
    rows.extend([
        ("toolchain", e.toolchain),
        ("compiler stamp", e.comment or "(none)"),
        ("entry", "0x%08X" % e.entry),
        ("image sha1", e.image_sha1),
        ("symbols", "%d" % len(e.symbols)),
        ("relocations", "%d" % len(e.relocations)),
        ("debug info", ", ".join(w for _s, w in e.debug_formats()) or "none"),
    ])
    for i, (addr, n, _o) in enumerate(e.load_windows):
        rows.append(("load window %d" % i, "0x%08X + %d bytes" % (addr, n)))
    return tuple(MetadataRow(f, str(v)) for f, v in rows)


def build_identity_rows(ident) -> tuple[tuple[str, str, str, str], ...]:
    """``core.buildid.BuildIdentity.rows()``: (field, value, witness, evidence)."""
    if ident is None:
        return ()
    return tuple((str(f), str(v), str(w), str(e)) for f, v, w, e in ident.rows())


# ----------------------------------------------------------- validation ------
def validation_rows(asset) -> tuple[ValidationRow, ...]:
    """Every issue of the report, worst first, each with its user word."""
    r = getattr(asset, "report", None)
    if r is None:
        return ()
    return tuple(ValidationRow(i.severity, i.code, i.message, i.where or "",
                               i.claim or "", vocab.severity(i.severity).user)
                 for i in r.sorted_issues())


def validation_text(asset) -> str:
    """``Explorer._fill_validation`` (explorer_gui.py:4723): every note's
    title and text, then ``report.format(max_issues=200)``; the two sentences
    for a file no codec claimed."""
    parts = []
    for note in getattr(asset, "notes", ()) or ():
        parts.append("%s\n%s\n%s\n" % (note.title, "-" * len(note.title),
                                       note.text()))
    report = getattr(asset, "report", None)
    if report is not None:
        parts.append(report.format(max_issues=200))
    elif not parts:
        parts.append("SRC has no reader for this kind of file, so there was "
                     "nothing to check.")
    return "\n".join(parts)


def first_note_text(asset, about: str) -> str:
    return openasset.first_note_text(asset, about)


def no_reader_text(asset) -> str:
    return openasset.no_reader_text(asset)


def audio_lives_in_the_video_tab(asset) -> str:
    return openasset.audio_lives_in_the_video_tab(asset)


# ------------------------------------------------------------- evidence ------
def evidence_rows(asset) -> tuple[EvidenceRow, ...]:
    codec = getattr(asset, "codec", None)
    if codec is None:
        return ()
    return tuple(EvidenceRow(
        c.id, c.statement, c.grade, GRADE_TEXT.get(c.grade, c.grade),
        tuple(c.builds), c.evidence or "", c.reproduce or "",
        provenance.tier_name(c.tier) if c.tier else "",
        tuple(c.witnesses)) for c in openasset.evidence_ledger(asset))


def evidence_summary(asset) -> tuple[str, str, str]:
    """``(codec capabilities flag, ledger summary, weakest link)`` — the header
    lines of ``_fill_evidence``. The ``[R]`` flag is a codec-level fact and
    must not be shown as "read-only" (map §2.8)."""
    codec = getattr(asset, "codec", None)
    if codec is None:
        return "", "No codec, so no evidence ledger.", ""
    led = openasset.evidence_ledger(asset)
    weak = led.weakest()
    return (openasset.capabilities(asset), led.summary() or "undocumented",
            "[%s] %s" % (weak.grade, weak.id) if weak is not None else "")


def evidence_text(asset) -> str:
    """``Explorer._fill_evidence`` (explorer_gui.py:4735), line for line."""
    codec = getattr(asset, "codec", None)
    if codec is None:
        return "No codec, so no evidence ledger."
    led = openasset.evidence_ledger(asset)
    lines = ["%s  [%s]" % (codec.name, openasset.capabilities(asset)),
             "evidence: %s" % (led.summary() or "undocumented"),
             "",
             "Grades: OBS observed · SUP strongly supported · "
             "INF inferred · SPEC speculative", ""]
    for c in led:
        lines.append("[%s] %s" % (c.grade, c.id))
        lines.append("    %s" % c.statement)
        if c.builds:
            lines.append("    builds:    %s" % ", ".join(c.builds))
        if c.evidence:
            lines.append("    evidence:  %s" % c.evidence)
        if c.reproduce:
            lines.append("    reproduce: %s" % c.reproduce)
        lines.append("")
    weak = led.weakest()
    if weak is not None:
        lines.append("Weakest link: [%s] %s" % (weak.grade, weak.id))
    return "\n".join(lines)


# ---------------------------------------------------------- capabilities -----
def capability_names() -> tuple[str, ...]:
    return codecdirectory.capability_names()


# ---------------------------------------------------------------- formats ----
def formats_registry() -> tuple[FormatRow, ...]:
    """``core.formats.all_formats()`` — already sorted; never re-sort."""
    return tuple(FormatRow(f.ext, f.label, f.subsystem, f.grade,
                           f.codec, f.note or "") for f in formats.all_formats())


def codec_rows() -> tuple[CodecRow, ...]:
    return tuple(CodecRow(r.name, r.exts, r.title, r.concept, r.platform,
                          r.round_trip_proven, r.member_tree, r.capabilities, r.writer_scope)
                 for r in codecdirectory.codec_rows())


def format_for(ext: str, codec: str = "") -> FormatRow | None:
    """This asset's own row of the formats registry, or ``None``.

    Matched on the extension first, because that is the key ``core.formats``
    is keyed by, and on the codec only as a fallback for a file whose name
    says nothing (a member of a container, an extensionless boot image). The
    registry is never re-sorted and never filtered here beyond this.
    """
    want = (ext or "").lower()
    if not want.startswith(".") and want:
        want = "." + want
    rows = formats_registry()
    for row in rows:
        if row.ext.lower() == want:
            return row
    if codec:
        for row in rows:
            if (row.codec or "") == codec:
                return row
    return None


def codec_for(name: str) -> CodecRow | None:
    """The codec directory's row for one codec, or ``None``."""
    for row in codec_rows():
        if row.name == name:
            return row
    return None


def format_research_summary() -> dict:
    """``core.formatregistry.summary()`` — the research-status registry."""
    return dict(formatregistry.summary())


# ------------------------------------------------------------------ help -----
def help_documents(docs_root: str | None = None) -> tuple[HelpDoc, ...]:
    """Every guide this process has: the author surface's first, when it is
    here, then this package's own (:data:`GUIDES`).

    A guide of the same file name is one guide: the author surface has a
    *Getting started* that covers its own half too, and listing both would
    ask a reader to choose between two pages of one name.
    """
    author = surface.contributed("backend")
    out = list(author.help_documents(
        docs_root or bootstrap.environment().docs_root)) \
        if author is not None else []
    taken = {doc.filename for doc in out}
    out += [doc for doc in own_guides() if doc.filename not in taken]
    return tuple(out)


def own_guides() -> tuple[HelpDoc, ...]:
    """The window's own six, wherever else a guide may come from."""
    return tuple(_guide(*row) for row in GUIDES)


def _guide(title: str, name: str, path_key: str, promise: str) -> HelpDoc:
    path = os.path.join(GUIDES_ROOT, name)
    return HelpDoc("guide", title, name, path, os.path.isfile(path),
                   promise=promise, path_key=path_key)


# ----------------------------------------------------------- export JSON -----
def export_dict(asset) -> dict:
    """``Explorer._export_dict`` (explorer_gui.py:4770), key for key."""
    a = asset
    d: dict[str, Any] = {
        "asset": a.asset.as_dict() if a.asset else {"path": a.path},
        "diagnostics": [n.as_dict() for n in a.notes],
        "codec": a.codec.name if a.codec else None,
        "capabilities": openasset.capabilities(a) if a.codec else None,
        "validation": {
            "ok": a.report.ok if a.report else None,
            "stats": a.report.stats if a.report else {},
            "issues": [i._asdict() for i in a.report.issues] if a.report
            else [],
        },
        "evidence": [c.as_dict() for c in openasset.evidence_ledger(a)] if a.codec
        else [],
        "outline": a.outline.to_dict() if a.outline else None,
    }
    if a.scene is not None:
        d["geometry"] = {
            "meshes": len(a.scene.meshes),
            "vertices": a.scene.vertex_count(),
            "triangles": a.scene.triangle_count(),
            "bounds": [list(x) for x in a.scene.bounds()],
        }
    if a.audio:
        d["audio"] = [
            {"label": t.label, "playable": t.playable,
             "offset": t.offset, "size": t.size,
             "columns": list(t.columns), "note": t.note}
            for t in a.audio]
    scope = openasset.capability_scope(a)
    if scope:
        d['capability_scope'] = scope
    return d


def executable_export_dict(x) -> dict:
    """*Export JSON…* for an executable page: what the page itself shows.

    An ``OpenExecutable`` is not an ``OpenAsset`` -- no codec, no outline, no
    previews -- and ``export_dict`` read ``a.asset`` off it and raised. This is
    the executable's own document, made of the rows the executable page
    already draws and nothing composed for the file: the *Fields* rows
    (:func:`executable_metadata_rows`), the build identity with its witness
    per row (:func:`build_identity_rows`), the diagnostics, and the
    capability report ``OpenExecutable.report`` measured.
    """
    capabilities = []
    if getattr(x, "ok", False):
        try:
            for name, av in x.report():
                capabilities.append({
                    "capability": name, "state": av.state,
                    "reason": av.reason,
                    "measured": {str(k): str(v)
                                 for k, v in av.measured.items()}})
        except Exception as exc:                              # noqa: BLE001
            devlog.exception(exc, "reporting an executable's capabilities")
    return {
        "executable": {"path": x.path,
                       "title": getattr(x, "title_name", "") or "",
                       "build": getattr(x, "build_label", "") or "",
                       "canonical_name": getattr(x, "canonical_name", "")
                       or "",
                       "ok": bool(getattr(x, "ok", False))},
        "fields": [{"field": r.field, "value": r.value}
                   for r in executable_metadata_rows(x)],
        "identity": [{"field": f, "value": v, "witness": w, "evidence": e}
                     for f, v, w, e in build_identity_rows(
                         getattr(x, "identity", None))],
        "diagnostics": [n.as_dict() for n in getattr(x, "notes", ()) or ()],
        "capabilities": capabilities,
    }


def is_executable(obj) -> bool:
    """Is this an ``OpenExecutable`` rather than an ``OpenAsset``?"""
    return obj is not None and hasattr(obj, "executable") and \
        not hasattr(obj, "blob")


def export_json(asset, path: str) -> str:
    """Write ``export_dict`` as the Explorer's *Export JSON…* does; an
    executable writes :func:`executable_export_dict` instead."""
    document = (executable_export_dict(asset) if is_executable(asset)
                else export_dict(asset))
    # Staged, then committed (TRUST + FLOW Wave B): the JSON a script reads
    # is either the whole document or absent, never a truncated one.
    with atomicwrite.staged(path, encoding="utf-8") as fh:
        json.dump(document, fh, indent=2)
    return path


# ------------------------------------------------------------ diagnostics ----
def diagnostics_preview(tool: str = "SRCExplorer", operation: str = "",
                        identities: tuple[str, ...] = (), error=None,
                        config: dict | None = None,
                        stalls: tuple[dict, ...] | None = None,
                        operations: tuple[dict, ...] | None = None
                        ) -> dict[str, str]:
    """``core.support.collect`` — what the bundle would contain, for showing a
    person before writing. Hashes each identity path (map §2.23): never pass
    a disc image here.

    ``stalls`` is threaded rather than gathered: the sampler is a **window**
    concern (``app/stallprobe.py`` needs the GUI thread's identity), and an
    adapter that reached into the app layer for it would invert the one
    dependency this package exists to keep pointing the other way. ``None``
    is the honest default here for the same reason it is in ``collect`` — a
    caller that knows nothing about a sampler is a run in which none was
    armed.
    """
    return support_mod.collect(tool=tool, operation=operation,
                               identities=identities, error=error,
                               config=config, stalls=stalls,
                               operations=operations)


def diagnostics_write(path: str, **kw) -> DiagnosticBundle:
    got = support_mod.write(path, **kw)
    return DiagnosticBundle(got["path"], int(got["bytes"]),
                            bool(got["over_target"]), tuple(got["files"]))


def diagnostics_default_name(tool: str = "SRCExplorer") -> str:
    return support_mod.default_name(tool)


# ------------------------------------------------------------ developer log --
def log_records() -> tuple[LogRecord, ...]:
    return tuple(LogRecord(r.when, r.category, r.message, r.detail)
                 for r in devlog.records())


def log_categories() -> tuple[str, ...]:
    return tuple(devlog.CATEGORIES)


def log_format(rec: LogRecord) -> str:
    return devlog.format_record(devlog.Record(rec.when, rec.category,
                                              rec.message, rec.detail))


def log_subscribe(post: Callable[[str, Any], None]) -> Callable[[], None]:
    """Subscribe to ``core.devlog`` and marshal every record through ``post``
    (a ``Worker.post``), because subscribers are called on the logging
    thread (map §2.24). Returns the unsubscribe."""
    def relay(rec) -> None:
        post("log", LogRecord(rec.when, rec.category, rec.message, rec.detail))
    return devlog.subscribe(relay)


def log_write(path: str) -> int:
    """Save the log as ``DevLogWindow._save`` does: ``format_record`` lines,
    redacted as a bundle is, because a saved log is sent to somebody too."""
    rows = devlog.records()
    with atomicwrite.staged(path, encoding="utf-8") as fh:
        for rec in rows:
            fh.write(support_mod.redact(devlog.format_record(rec)) + "\n")
    return len(rows)


# ------------------------------------------- source health, build identity --
def source_health(root: str, deep: bool = False, fresh: bool = False) -> Health:
    """``knowledge.sourcehealth.check`` on an extracted game folder, as a
    value with its user word. Synchronous — 0.19 s cold measured under load,
    8.5 s in the map's worst sample — so a UI reaches it through
    ``Session.check_health`` (the source's worker lane); this direct form is
    for tests and command-line use. An image answers nothing here: the check
    lists a directory (map §2.26)."""
    return health_view(sourcehealth.check(root, deep=deep, fresh=fresh))


def build_identity(path: str) -> BuildRefView:
    """``core.buildid.of_path`` for an executable or a loose file, as a
    ``BuildRefView``. It hashes the file whole (map §2.27) — 0.015 s on the
    3.5 MB retail ELF — so never hand it a disc image; ``Session.identity_of``
    routes an image to ``discfs.build_ref`` instead."""
    ident = buildid.of_path(path)
    return build_ref_view(buildid.BuildRef.from_identity(ident))


def title_matches(path: str) -> tuple[tuple[str, str, str, str], ...]:
    """``core.title.identify_path``: every title profile that claims the
    executable, as ``(title, build, confidence, evidence)`` rows. Confidence
    is ``exact`` (loadable-image digest), ``shape``, or ``ambiguous``; an
    ambiguous shape is never resolved to a name (documented
    ``core/title.py:680–700``). Empty for a file that is not an executable —
    and empty for the retail B3 ELF, whose digest no shipped profile carries
    (observed 2026-09-04; ``build_identity`` is the route that names it).
    Loads the executable: 1.7 s measured, so a worker call, never the UI's."""
    out = []
    for m in title.identify_path(path):
        prof = m.title
        name = getattr(prof, "name", "") or getattr(prof, "id", "") or str(prof)
        out.append((str(name), str(m.build or ""), str(m.confidence),
                    str(m.evidence or "")))
    return tuple(out)


# ------------------------------------------------------------------ about ----
def product_identity() -> dict[str, str]:
    """``core.version.identity()`` — the product's own answer, and only it.

    The proof of concept added a ``poc_version`` key of its own, which About
    drew as a *Proof of concept* row. There is one version of this product and
    ``core.version`` owns it (``explorer_version`` in the dict below); a second
    version number in the About window would be a second authority on what a
    person is running.
    """
    ident = dict(version_mod.identity())
    ident["captured"] = time.strftime("%Y-%m-%d")
    return ident

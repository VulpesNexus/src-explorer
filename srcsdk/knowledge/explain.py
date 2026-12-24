"""
srcsdk.knowledge.explain — everything the SDK knows about one file, assembled.

The question this answers is the one the Explorer could not:

    *What does the SDK now know that the user still cannot see?*

Measured on 2026-08-01: **none** of `core.formatregistry`, `core.ecology`,
`core.worldcompiler` or `core.semantic` was reachable from the Explorer GUI.
Four sprints of architecture, archaeology and semantic-object work existed only
in documentation and in command-line tools. A user selecting `EU21.SID` saw a
name and a hex dump; the SDK knew it was the names half of a Track Segment,
emitted by `export-logical`, index-parallel to `.sgd` on 159 of 159 files, with
two refuted hypotheses on record.

Why this is a knowledge module and not a panel
----------------------------------------------
**The panel must hold no logic.** Everything here is available to
`tools.explain`, to a test, and to any future view, because the project's rule
is that a view exists because data exists — not that data exists because
somebody wrote a view. A panel that assembled these stores itself would be the
fifth place that knows how to read them.

It also **states nothing of its own**. Every row is read from a store that
already established it, and carries `source` so a reader can always ask "who
says so?". That is the same contract `knowledge.relations` follows and for the
same reason: an assembler that adds a fact is a store, and stores need
provenance of their own.

What an explanation contains
----------------------------
Sections, in the order a person actually asks them:

    IDENTITY     what the file is, and how confidently
    CODEC        which parser claims it, and what it can actually do to it
    OBJECT       the semantic object it belongs to, and what it contributes
    ORIGIN       which compiler stage produced it, and from what
    HISTORY      generations, variants, and what replaced it
    EVIDENCE     measured claims, graded
    SETTLED      hypotheses this project has refuted — so nobody retries them
    OPEN         what is still unknown, and the experiment that would close it

Stdlib-only. No I/O.
"""
import collections
import os

from ..core import ecology, formats, formatregistry, semantic, worldcompiler
from ..core.ignorance import Grade

#: One line of an explanation. `source` names the store, never a person.
Row = collections.namedtuple("Row", "section text grade source")

#: Section order. Closed, and deliberately not alphabetical — it is the order
#: a reader's questions arrive in.
SECTIONS = ("identity", "codec", "object", "origin", "history", "evidence",
            "limits", "assumed", "settled", "open")


def _ext(path):
    """The format key for a path.

    **Not simply the extension.** A PlayStation 2 executable is named by its
    catalog serial — `SLUS_204.97` — so splitting on the dot yields `.97`
    and the knowledge layer sees nothing. That is not a cosmetic miss: it made
    an ELF light five tabs where an XBE and a DOL lit six, which
    `test_content.PlatformNeutralityTests` correctly refused.

    The serial rule is `validate.hunt.SERIAL`, reused rather than restated --
    a second copy would be a second thing to get wrong.
    """
    base = os.path.basename(path or "")
    try:
        from ..validate.hunt import SERIAL
        if SERIAL.match(base):
            return ".elf"
    except Exception:                                        # noqa: BLE001
        pass
    return os.path.splitext(base)[1].lower()


def _paragraphs(note):
    """Split a catalog note into readable rows.

    Notes are written as prose with newline breaks and can run to several hundred
    words. One row per paragraph keeps a tree readable; one row for the whole
    note would produce a single unreadable line.
    """
    if not note:
        return []
    out = []
    for chunk in str(note).splitlines():
        chunk = chunk.strip()
        if chunk:
            out.append(chunk)
    return out


def _identity(ext, path):
    out = []
    described = formats.describe(path) if path else None
    if described:
        label, subsystem, note, how = described
        out.append(Row("identity", "%s (%s)" % (label, subsystem), "measured",
                       "core.formats [%s]" % how))
        # The catalog's *note* is often the only thing the SDK knows about a
        # format, and it is frequently substantial — `.eff`'s entry carries a
        # measured analysis of the DS `0x87654321` container across 1,212
        # files. Dropping it left 20 formats with an empty Explain tab while
        # the knowledge sat one field away.
        for para in _paragraphs(note):
            out.append(Row("identity", para, "measured", "core.formats"))
    rec = formatregistry.get(ext)
    if rec is not None:
        out.append(Row("identity",
                       "understanding: **%s**" % rec.status,
                       "measured", "core.formatregistry"))
        if rec.blocker and rec.blocker != "none":
            out.append(Row("identity",
                           "why it is not fully understood: **%s**"
                           % rec.blocker, "measured", "core.formatregistry"))
        if rec.titles:
            out.append(Row("identity", "titles: %s" % ", ".join(rec.titles),
                           "measured", "core.formatregistry"))
    return out


def _codec(ext, path):
    """Which codec claims this file, and what it can do with it.

    The closing instruction on the Closed Build Loop brief was that
    verification must never lag behind what the SDK knows — and the SDK knew
    per-codec capability verdicts, with evidence, that no per-file view showed.
    A user could read in `core.verbs` that `.rcx` export is *validated by 22 of
    22 Blender imports* and that rebuild is *blocked because the round trip is
    unproven*, and see none of it while looking at a car.

    `state` and `quality` are two different things and both are shown.
    `exposed` says a button exists; `validated` says somebody proved it works.
    Collapsing them would let an untested feature read as a working one.
    """
    out = []
    try:
        import srcsdk.codecs as _codecs                       # noqa: F401
        from ..codecs import base as codec_base
    except Exception:                                        # noqa: BLE001
        return out

    claimed = None
    for codec in codec_base.registry():
        exts = getattr(codec, "ext", None)
        exts = (exts,) if isinstance(exts, str) else (exts or ())
        if ext in [e.lower() for e in exts]:
            claimed = codec
            break
    if claimed is None:
        # Only worth saying when the SDK knows the format at all. Saying it
        # about an unrecognised extension would make `explain()` non-empty for
        # every unknown file and defeat the facet gate.
        if formats.by_ext(ext) is not None or formatregistry.get(ext) is not None:
            out.append(Row("codec", "no codec claims this format -- it can be "
                           "named but not parsed", "measured",
                           "codecs.registry"))
        return out

    name = getattr(claimed, "name", type(claimed).__name__)
    out.append(Row("codec", "parsed by the **%s** codec" % name, "measured",
                   "codecs.registry"))
    if getattr(claimed, "round_trip_proven", False):
        out.append(Row("codec",
                       "**rebuilds byte-exact** -- `build()` reproduces the "
                       "bytes it read", "measured", "codec.round_trip_proven"))
    else:
        out.append(Row("codec",
                       "round trip is not proven, so writing is refused -- "
                       "the codec behaving correctly, not a defect",
                       "measured", "codec.round_trip_proven"))

    try:
        from ..core import verbs as verbs_mod
        for v in verbs_mod.for_codec(claimed):
            text = "%s: **%s**" % (v.verb, v.state)
            if v.quality and v.quality != "unproven":
                text += " (%s)" % v.quality
            if v.why:
                text += " -- %s" % v.why
            grade = "measured" if v.evidence else "inferred"
            out.append(Row("codec", text, grade,
                           v.evidence or "core.verbs"))
    except Exception:                                        # noqa: BLE001
        pass
    return out


def _object(ext):
    out = []
    for obj, part in semantic.for_format(ext):
        verb = "is part of" if part.kind == semantic.COMPOSED else "is referenced by"
        out.append(Row("object",
                       "%s **%s** -- contributes the *%s*"
                       % (verb, obj.name, part.role),
                       "measured", "core.semantic"))
        out.append(Row("object", obj.what, "inferred", "core.semantic"))
        out.append(Row("object",
                       "the merge rests on %d independent kinds of evidence: %s"
                       % (len(set(obj.basis)), ", ".join(obj.basis)),
                       "measured", "core.semantic"))
        if part.note:
            out.append(Row("object", part.note, "measured", "core.semantic"))
    return out


def _origin(ext):
    out = []
    for concept, projection in ecology.for_format(ext):
        out.append(Row("origin",
                       "serialises the engine concept **%s** at the *%s* stage, "
                       "role *%s*" % (concept.label, projection.stage,
                                      projection.role),
                       "measured", "core.ecology"))
        out.append(Row("origin", "why the concept exists: %s" % concept.why,
                       "inferred", "core.ecology"))
    for stage in worldcompiler.stages():
        if ext not in stage.formats:
            continue
        out.append(Row("origin",
                       "produced by the compiler stage **%s** on the %s"
                       % (stage.id, stage.where),
                       "measured", "core.worldcompiler"))
        if stage.tool:
            out.append(Row("origin", "tool: %s" % stage.tool,
                           "external", "core.worldcompiler"))
        out.append(Row("origin", "that stage consumed: %s"
                       % ", ".join(stage.inputs), "measured",
                       "core.worldcompiler"))
        nxt = dict((s.id, n) for s, n in worldcompiler.chain()).get(stage.id, ())
        if nxt:
            out.append(Row("origin",
                           "editing this invalidates: %s" % ", ".join(nxt),
                           "measured", "core.worldcompiler"))
    return out


def _history(ext):
    """Generations and variants — what came before this format and after it."""
    out = []
    for direction, predicate, other, note in formatregistry.about(ext):
        arrow = "->" if direction == "forward" else "<-"
        out.append(Row("history", "%s %s `%s`%s"
                       % (arrow, predicate, other,
                          (" -- " + note) if note else ""),
                       "measured", "core.formatregistry"))
    # genealogy: the same concept, serialized differently in other titles
    gen = ecology.genealogy()
    for concept, _p in ecology.for_format(ext):
        rows = gen.get(concept.id, ())
        if len(rows) > 1:
            trail = " | ".join("%s: %s" % (t.replace("Burnout ", "B"),
                                           " ".join(f)) for t, f in rows)
            out.append(Row("history",
                           "the same concept across the series -- %s" % trail,
                           "measured", "core.ecology"))
    return out


def _evidence(ext):
    rec = formatregistry.get(ext)
    if rec is None:
        return []
    return [Row("evidence", c.text, c.grade,
                c.support or "core.formatregistry") for c in rec.claims]


def _registers(ext):
    """The two executable registers, matched by extension.

    `validate.assumptions` (31 records) and `validate.refutations` (21) are the
    project's standing beliefs and its permanently disproved ones, each keyed by
    the extensions it applies to and each carrying a live predicate. Both were
    reachable only from `tools.hunt` — a command line — so a modder opening a
    `.bcd` saw a hex dump while the SDK held four standing assumptions about
    that exact format and one refutation telling them what not to retry.

    Imported lazily and defensively for the same reason `_codec` is: the
    validate package pulls in the codecs, and an assembler that cannot be
    imported without them would make this module unusable in the places that
    deliberately avoid I/O.
    """
    try:
        from ..validate import assumptions as _a, refutations as _r
    except Exception:                                        # noqa: BLE001
        return [], []
    ext = (ext or "").lower()
    assumed = [a for a in getattr(_a, "REGISTER", ())
               if ext and ext in [e.lower() for e in (a.exts or ())]]
    refuted = [r for r in getattr(_r, "REGISTER", ())
               if ext and ext in [e.lower() for e in (r.exts or ())]]
    return assumed, refuted


#: Formats that are an executable image, and therefore carry engine capacities.
_IMAGE_EXTS = (".elf", ".xbe", ".dol", ".bin", ".self")


def _limits(ext):
    """The engine's editable limits, for an executable.

    `knowledge.capacities` measures where a bound actually lives — and its
    central finding is one no user could previously reach: **`crash_zones` has
    no authority site.** Fourteen sites restate the value and none reads
    another, which is exactly why the count is editable and why no single edit
    changes it. A modder asking "can I add a sixteenth crash zone?" was being
    answered in a document.

    `count` and `capacity` are different questions — conflating them is how
    fifteen crash zones read as an engine limit for months — so this section
    reports the *sites*, which is the thing that decides editability.
    """
    if ext not in _IMAGE_EXTS:
        return []
    try:
        from . import capacities as _cap
    except Exception:                                        # noqa: BLE001
        return []
    out = []
    for name in dir(_cap):
        if name.startswith("_") or not name.isupper():
            continue
        obj = getattr(_cap, name)
        if not hasattr(obj, "sites") or not hasattr(obj, "concept"):
            continue
        sites = list(getattr(obj, "sites", ()) or ())
        # `authority` is a method on `Capacity`, not a field. Reading it as an
        # attribute rendered the bound method's repr into the panel.
        authority = getattr(obj, "authority", None)
        if callable(authority):
            try:
                authority = authority()
            except TypeError:                                # noqa: PERF203
                authority = None
        out.append(Row("limits",
                       "**%s** (%s): %d site%s restate this value"
                       % (obj.name, obj.concept, len(sites),
                          "" if len(sites) == 1 else "s"),
                       "measured", "knowledge.capacities"))
        out.append(Row("limits",
                       "authority site: %s" % (
                           authority if authority else
                           "**none** -- no site reads another, so the value is "
                           "editable and no single edit changes it"),
                       "measured", "knowledge.capacities"))
        for para in _paragraphs(getattr(obj, "note", "")):
            out.append(Row("limits", para, "measured", "knowledge.capacities"))
    return out


def _assumed(ext):
    """What the SDK currently *believes* about this format, and why.

    Distinct from `evidence`, which is what was measured, and from `settled`,
    which is what was disproved. An assumption is load-bearing and unproven --
    the most useful thing a person can be told before they trust a decode, and
    the thing most likely to be wrong.
    """
    out = []
    assumed, _ = _registers(ext)
    for a in assumed:
        text = "**%s** -- %s" % (a.id, a.statement)
        if getattr(a, "narrowed_to", ""):
            text += " *(narrowed: %s)*" % a.narrowed_to
        out.append(Row("assumed", text, "inferred",
                       "validate.assumptions [%s]" % a.id))
        if getattr(a, "because", ""):
            out.append(Row("assumed", "why we believe it: %s" % a.because,
                           "inferred", "validate.assumptions [%s]" % a.id))
    return out


def _settled(ext):
    """Refuted hypotheses. The section that stops work being redone."""
    rec = formatregistry.get(ext)
    out = []
    if rec is not None:
        for h in rec.hypotheses:
            if h.verdict == "refuted":
                out.append(Row("settled", "**not** %s -- %s" % (h.text, h.note),
                               "measured", "core.formatregistry"))
    for obj, _part in semantic.for_format(ext):
        for attempt, result in obj.falsifications:
            out.append(Row("settled", "%s %s" % (attempt, result),
                           "measured", "core.semantic"))

    # The executable refutation register. Each entry is guarded by a
    # `still_false` predicate that the test suite re-runs, so these are not
    # historical notes — they are claims the corpus is still checking.
    _, refuted = _registers(ext)
    for r in refuted:
        out.append(Row("settled", "**not** %s" % r.hypothesis, "measured",
                       "validate.refutations [%s]" % r.id))
        if getattr(r, "disproved_by", ""):
            out.append(Row("settled", "disproved by: %s" % r.disproved_by,
                           "measured", "validate.refutations [%s]" % r.id))
        if getattr(r, "replaced_by", ""):
            out.append(Row("settled", "what is true instead: %s"
                           % r.replaced_by, "measured",
                           "validate.refutations [%s]" % r.id))
    return out


def _open(ext):
    rec = formatregistry.get(ext)
    out = []
    if rec is not None:
        for h in rec.hypotheses:
            if h.verdict == "open":
                out.append(Row("open", h.text, "speculative",
                               "core.formatregistry"))
        # **An experiment that has run is not an open question.** `done` names
        # what ran it (2026-09-03); listing those here would report `.pcf`'s
        # relocation-base check as outstanding work a codec did weeks ago.
        for e in formatregistry.open_experiments(rec):
            un = (" -- would unlock %s" % ", ".join(e.unlocks)) if e.unlocks else ""
            out.append(Row("open", "[%s cost] %s%s" % (e.cost, e.text, un),
                           "measured", "core.formatregistry"))
    for obj, _part in semantic.for_format(ext):
        for u in obj.unknowns:
            out.append(Row("open", u, "speculative", "core.semantic"))
    return out


def explain(path):
    """[Row] — everything the SDK knows about this file, in reading order.

    Takes a path rather than an extension because `core.formats.describe`
    resolves some files by **filename stem** — `static.dat` is a world and
    `Ghost.dat` is a replay, and an extension-only signature would lose that.
    """
    ext = _ext(path)
    rows = (_identity(ext, path) + _codec(ext, path) + _object(ext) +
            _origin(ext) + _history(ext) + _evidence(ext) + _limits(ext) +
            _assumed(ext) + _settled(ext) + _open(ext))
    order = dict((s, i) for i, s in enumerate(SECTIONS))
    rows.sort(key=lambda r: order.get(r.section, len(SECTIONS)))
    return rows


def sections(path):
    """{section: [Row]} — the same, grouped, empty sections omitted."""
    out = collections.OrderedDict()
    for r in explain(path):
        out.setdefault(r.section, []).append(r)
    return out


def has_explanation(path):
    """True when there is anything to show.

    The facet gate. A file the SDK can only name is **not** explained — the
    catalog row alone is what every other view already shows, so lighting a
    tab for it would be the empty-tab failure `core.content` exists to prevent.
    """
    ext = _ext(path)
    # A substantial catalog note is knowledge too. `.eff` carries a measured
    # analysis of the DS `0x87654321` container across 1,212 files and nothing
    # else in the SDK mentions it; gating on the registry alone left twenty
    # formats with an empty tab while that text sat one field away.
    described = formats.describe(path) if path else None
    if described and len(str(described[2] or "")) > 80:
        return True
    if (formatregistry.get(ext) is not None or ecology.for_format(ext)
            or semantic.for_format(ext)
            or any(ext in s.formats for s in worldcompiler.stages())):
        return True
    # A codec claiming the format is enough on its own: "what can I do to this
    # file?" is exactly the question a person verifying the SDK arrives with.
    try:
        import srcsdk.codecs as _codecs                       # noqa: F401
        from ..codecs import base as codec_base
        for codec in codec_base.registry():
            exts = getattr(codec, "ext", None)
            exts = (exts,) if isinstance(exts, str) else (exts or ())
            if ext in [e.lower() for e in exts]:
                return True
    except Exception:                                        # noqa: BLE001
        pass
    return False


def summary(path):
    """One line, for a status bar or a tree tooltip."""
    ext = _ext(path)
    bits = []
    rec = formatregistry.get(ext)
    if rec is not None:
        bits.append(rec.status)
    objs = semantic.for_format(ext)
    if objs:
        bits.append("part of %s" % objs[0][0].name)
    for s in worldcompiler.stages():
        if ext in s.formats:
            bits.append("built by %s" % s.id)
            break
    return " - ".join(bits)

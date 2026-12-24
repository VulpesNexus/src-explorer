"""
srcsdk.model.assetlog — the companion report an exported asset carries.

**A bundle explains itself, or the explanation lives in somebody's session
history.** Everything this project learns about an asset — what a modder may
change, what an edit reaches, what the SDK refused and why — has until now
been reachable only from the Explorer, a terminal, or a conversation. The
asset traveled and the knowledge did not.

This is the generic half, and it is generic on purpose. **There is no B2
concept in this module and none may be added.** A gameplay layer, a wheel
matrix, a palette and a collision tag are asset-specific; an identity, a
provenance, a classification vocabulary, a warning and a limitation are not.
An asset kind contributes its own `Section`s and the framework never learns
what they mean — which is what stops this becoming a "track log format" that
gets copied for vehicles six weeks later.

The split:

  COMMON, built here from the container's own document — identity, source,
  build, versions, hashes, timestamp, counts, what is absent and why, what is
  authorable, round-trip status, dependencies, warnings, limitations.

  ASSET-SPECIFIC, passed in by the exporter as `Section`s — anything whose
  vocabulary belongs to one kind.

**It is a report for a person, not a dump for a machine.** `asset.json` is the
machine-readable copy and it is right beside it; anything this file adds must
be something a modder would act on. Internal structures are never rendered
verbatim: a reader who wanted the dict would open the manifest.
"""
import collections
import datetime
import hashlib
import os

#: The companion's extension. Upper case because it sits beside `asset.json`
#: in a directory a person browses, and because every other name in a bundle
#: is lower case — it should not look like another payload.
SUFFIX = ".LOG"

#: How wide a rendered line may run before it is wrapped. Chosen for a
#: terminal and a text editor, not for a browser.
WIDTH = 78

# ---------------------------------------------------------------------------
# The classification vocabulary — COMMON, and shared by every asset kind
# ---------------------------------------------------------------------------
#: What the SDK can do with one field, record or subsystem. This is the same
#: distinction `model.trackedit.PROJECTION` draws for a track and
#: `model.appearance.Property` draws for a material, named once here so two
#: asset kinds cannot answer the same question in two vocabularies.
EDITABLE = "editable"
READ_ONLY = "read-only"
DERIVED = "derived"
REFUSED = "refused"
UNSUPPORTED = "unsupported"
UNREPRESENTED = "not represented"
UNRESOLVED = "unresolved"

#: Ordered worst-last, so a rendered table reads from "you can change this"
#: down to "nobody knows what this is".
CLASSES = (EDITABLE, READ_ONLY, DERIVED, REFUSED, UNSUPPORTED,
           UNREPRESENTED, UNRESOLVED)

#: One sentence per class, printed once in the report so a reader never has to
#: guess what the SDK means by a word.
MEANING = {
    EDITABLE: "change it and the SDK writes it back to the game's own file",
    READ_ONLY: "the SDK reads and shows it; there is no writer",
    DERIVED: "computed from something else -- change the source, not this",
    REFUSED: "the SDK could write it and deliberately will not; the reason "
             "is given",
    UNSUPPORTED: "the format carries it and this SDK does not model it yet",
    UNREPRESENTED: "deliberately left out of the bundle; the reason is given",
    UNRESOLVED: "nobody has established what this is",
}

#: How storage relates to consumers. A modder needs this to know whether an
#: edit reaches one thing or several, and the two failure modes are opposite:
#: a shared record edited as though it were private breaks other content, and
#: a duplicated record edited as though it were shared leaves the copies
#: stale. Both are asset-agnostic.
SHARED = "shared storage"
DUPLICATED = "duplicated, independently stored"
LOCAL = "local to this asset"
DERIVED_FROM = "derived from another resource"
SHARING_UNKNOWN = "sharing not established"

SHARING_MEANING = {
    SHARED: "ONE file holds this and several consumers read it -- an edit "
            "reaches all of them",
    DUPLICATED: "other copies exist in their own files -- an edit here "
                "reaches NONE of them, and they keep the old value",
    LOCAL: "nothing else reads this copy",
    DERIVED_FROM: "regenerated from another resource; edit that instead",
    SHARING_UNKNOWN: "the SDK cannot prove who else reads this",
}


class Section(object):
    """One titled block. `body` is lines; `rows` is a table.

    An asset kind builds these and the framework renders them. It never
    inspects their contents, which is the whole of why this is reusable.
    """

    __slots__ = ("title", "body", "rows", "columns", "note")

    def __init__(self, title, body=(), rows=(), columns=(), note=""):
        self.title = title
        self.body = list(body)
        self.rows = [list(r) for r in rows]
        self.columns = list(columns)
        self.note = note

    def is_empty(self):
        return not (self.body or self.rows or self.note)


def _wrap(text, width, indent=""):
    """Wrap without importing textwrap's paragraph semantics.

    A line already short enough is returned untouched, so a table row or a
    deliberately aligned line is never reflowed.
    """
    text = str(text)
    if len(text) + len(indent) <= width:
        return [indent + text] if text else [""]
    out, line = [], indent
    for word in text.split():
        if line.strip() and len(line) + 1 + len(word) > width:
            out.append(line)
            line = indent + word
        else:
            line = (line + " " + word) if line.strip() else indent + word
    if line.strip():
        out.append(line)
    return out


def _table(columns, rows, width=WIDTH):
    """A fixed-width table. Columns are sized from their content."""
    if not rows:
        return []
    cols = list(columns) or [""] * len(rows[0])
    n = max(len(cols), max(len(r) for r in rows))
    cols += [""] * (n - len(cols))
    grid = [[("" if c is None else str(c)) for c in r] + [""] * (n - len(r))
            for r in rows]
    widths = [max(len(cols[i]), max(len(r[i]) for r in grid))
              for i in range(n)]
    # **Shrink the widest column, not always the last.** Capping only the last
    # one let a 95-character first column squeeze the reason to 12 characters,
    # so the useful half of the row was rendered one word per line. Columns are
    # trimmed widest-first until the row fits, and every column keeps a floor.
    # **A column's floor is its longest unbreakable token**, not a constant.
    # Trimming below that cannot make the row narrower — the token overflows
    # the cell anyway — and it costs every *other* value in the column its
    # alignment for nothing. Capped so one pathological token cannot claim the
    # whole table; above the cap the token simply prints long, which is the
    # rule the header's sha256 already follows.
    def _longest_token(i):
        best = 0
        for r in [cols] + grid:
            for tok in str(r[i]).replace("\n", " ").split():
                best = max(best, len(tok))
        return best

    cap = max(12, width // max(1, n))
    floors = [min(max(12, _longest_token(i)), cap) for i in range(n)]
    total = sum(widths) + 2 * (n - 1)
    # **The bound is derived from the content, never a round number.** This
    # loop always makes progress — each pass takes one character off some
    # column, and the only way to make none is for every column to be at the
    # floor, which is the `break`. A fixed guard of 200 was therefore never a
    # termination condition, only a cap on how much shrinking was allowed, and
    # the first absence table with a long reason exceeded it: the reason column
    # needed ~1,000 characters removed, stopped at 200, and rendered a 340-
    # character separator across a report that is 78 wide. A safety valve that
    # fires on legitimate content is a defect wearing a comment about safety.
    guard = sum(widths) + 1
    while total > width and n > 1 and guard > 0:
        guard -= 1
        movable = [i for i in range(n) if widths[i] > floors[i]]
        if not movable:
            break
        widest = max(movable, key=lambda i: widths[i])
        widths[widest] -= 1
        total -= 1
    out = []
    if any(cols):
        out.append("  ".join(cols[i].ljust(widths[i]) for i in range(n))
                   .rstrip())
        out.append("  ".join("-" * widths[i] for i in range(n)))
    # **Every column wraps, because every column can now be narrowed.** The
    # earlier version wrapped only the last one, which was safe while only the
    # last one shrank; a narrowed first column would have overflowed its cell
    # and pushed the whole row out of alignment.
    # **A newline inside a cell is a break the author asked for**, and a cell
    # is where it matters most: flowed by words, a list of "6 eGAMEMODE_X"
    # pairs breaks between the number and its name, and the reader pairs a
    # value with the wrong enumerator. Wrapping is the renderer's business;
    # which items belong together is not.
    def _cell(text, w):
        lines = []
        for part in text.split("\n"):
            lines.extend(_wrap(part, w) if len(part) > w else [part])
        return lines or [""]

    for r in grid:
        stacks = [_cell(r[i], widths[i]) for i in range(n)]
        height = max(len(s) for s in stacks)
        for line in range(height):
            cells = [(stacks[i][line] if line < len(stacks[i]) else "")
                     .ljust(widths[i]) for i in range(n)]
            out.append("  ".join(cells).rstrip())
    return out


class Log(object):
    """An asset's companion report.

    Common fields are set by the framework from the container document; an
    exporter adds `Section`s for anything its own kind means.
    """

    def __init__(self, identity=None, sections=(), generated=None):
        #: `{label: value}` — the header block. Ordered, and only what a
        #: person reads: nothing here is a Python repr.
        self.identity = collections.OrderedDict(identity or {})
        self.sections = list(sections)
        self.generated = generated

    def add(self, section):
        if section is not None and not section.is_empty():
            self.sections.append(section)
        return self

    def render(self, width=WIDTH):
        out = []
        title = self.identity.get("Asset") or "Asset"
        out.append("=" * width)
        out.append(("%s -- authoring and provenance report" % title)[:width])
        out.append("=" * width)
        out.append("")
        if self.identity:
            pad = max(len(k) for k in self.identity)
            for k, v in self.identity.items():
                if v in (None, "", []):
                    continue
                # **A hash is one token and must not be wrapped.** Wrapping it
                # put a 64-character digest on its own continuation line under
                # an empty label, which reads as a missing value. A line that
                # cannot be broken is printed long instead.
                text = "%s : %s" % (k.ljust(pad), v)
                if len(str(v).split()) == 1:
                    out.append(text)
                    continue
                lines = _wrap(text, width)
                out.append(lines[0])
                out.extend(" " * (pad + 3) + l.strip() for l in lines[1:])
            out.append("")
        for sec in self.sections:
            out.append("-" * width)
            out.append(sec.title)
            out.append("-" * width)
            if sec.note:
                # **An explicit newline is a break the author asked for.**
                # `_wrap` splits on whitespace, so passing a multi-line note
                # through it whole reflows a legend's entries into one
                # paragraph and the terms stop lining up with their meanings.
                for para in as_note(sec.note).split("\n"):
                    out.extend(_wrap(para, width) if para else [""])
                out.append("")
            for line in sec.body:
                out.extend(_wrap(line, width) if line else [""])
            if sec.rows:
                if sec.body:
                    out.append("")
                out.extend(_table(sec.columns, sec.rows, width))
            out.append("")
        while out and not out[-1]:
            out.pop()
        return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# The COMMON sections, derived from the container's own document
# ---------------------------------------------------------------------------
def _fmt_count(value):
    return "{:,}".format(value) if isinstance(value, int) else str(value)


def identity_block(doc, sdk_version="", source_hashes=None, generated=None):
    """The header. Everything here is a container-level fact."""
    out = collections.OrderedDict()
    out["Asset"] = doc.get("name") or doc.get("track") or "(unnamed)"
    out["Kind"] = doc.get("label") or doc.get("kind") or "(unclassified)"
    src = doc.get("source") or doc.get("projected_from") or ""
    if src:
        out["Projected from"] = os.path.basename(str(src))
        # Only when it says something the basename did not. A manifest often
        # stores the bare filename, and printing it twice under two labels
        # reads as a defect in the report.
        if str(src) != os.path.basename(str(src)):
            out["Source path"] = str(src)
    ident = doc.get("build_identity") or {}
    if isinstance(ident, dict):
        for label, key in (("Game", "title"), ("Platform", "platform"),
                           ("Region", "region"), ("Build", "build"),
                           ("Serial", "serial")):
            if ident.get(key):
                out[label] = ident[key]
        if ident.get("sha256"):
            out["Executable sha256"] = ident["sha256"]
    if sdk_version:
        out["SDK"] = sdk_version
    for name, digest in sorted((source_hashes or {}).items()):
        out["sha256 %s" % name] = digest
    out["Generated"] = (generated or datetime.datetime.now()).strftime(
        "%Y-%m-%d %H:%M:%S")
    return out


def vocabulary_section():
    """Print the vocabulary once, so no reader has to infer a word."""
    rows = [[c, MEANING[c]] for c in CLASSES]
    rows += [["", ""]] + [[k, SHARING_MEANING[k]]
                          for k in (SHARED, DUPLICATED, LOCAL, DERIVED_FROM,
                                    SHARING_UNKNOWN)]
    return Section(
        "What the words in this report mean",
        rows=rows, columns=["term", "meaning"],
        note="These are the SDK's own classifications and they are the same "
             "for every kind of asset it exports.")


def contents_section(doc):
    """What is in the bundle, counted."""
    counts = doc.get("counts") or {}
    rows = [[k.replace("_", " "), _fmt_count(v)]
            for k, v in sorted(counts.items()) if v]
    if not rows:
        return None
    return Section("What this bundle contains", rows=rows,
                   columns=["subsystem", "count"])


def absence_section(doc, states=None):
    """Everything the bundle does NOT carry, with the reason.

    **This is the section that stops a bundle lying by omission.** A subsystem
    that is absent and unexplained is indistinguishable from one the asset
    never had.
    """
    unavailable = doc.get("unavailable") or {}
    rows = []
    for key in sorted(unavailable):
        entry = unavailable[key]
        if isinstance(entry, dict):
            state, why = entry.get("state") or "", entry.get("why") or ""
        else:
            state, why = "", str(entry)
        if states is not None and state in states:
            # `exported` is not an absence; a caller may exclude it.
            continue
        rows.append([key, state, why])
    if not rows:
        return None
    return Section(
        "What is not here, and why", rows=rows,
        columns=["subsystem", "state", "reason"],
        note="A row here is the SDK telling you something is missing on "
             "purpose or could not be read. It is never a silent omission.")


def as_note(value):
    """Text for a section note, from text or from a legend structure.

    **`str()` on a structure is how a provenance report becomes a debug
    dump**, and it happened here: an exporter's authoring legend is naturally
    a sequence of state-and-reason mappings, the framework called `str()` on
    it, and a modder opening the report found a line of Python beginning
    `[{'state': 'editable', 'why': ...`. Rejecting the structure would have
    pushed every kind into rendering its own legend and drifting; accepting it
    and rendering it here keeps one renderer.

    A mapping or a pair is `term -- meaning`; anything already text is
    returned unchanged; anything else is refused rather than stringified,
    because a report is allowed to be missing a note and is not allowed to
    contain a repr.
    """
    if not value:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        value = [{"state": k, "why": v} for k, v in value.items()]
    if not isinstance(value, (list, tuple)):
        return ""
    out = []
    for item in value:
        if isinstance(item, str):
            out.append(item)
            continue
        if isinstance(item, dict):
            term = item.get("state") or item.get("term") or item.get("name")
            why = item.get("why") or item.get("meaning") or item.get("reason")
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            term, why = item[0], item[1]
        else:
            continue
        if term and why:
            out.append("%s -- %s" % (term, why))
        elif term or why:
            out.append(str(term or why))
    return "\n".join(out)


def authoring_section(doc):
    """What may be changed, from the document's own authoring states."""
    states = doc.get("authoring_states") or {}
    if not isinstance(states, dict) or not states:
        return None
    rows = [[k.replace("_", " "), str(v)] for k, v in sorted(states.items())]
    return Section("What you can change", rows=rows,
                   columns=["subsystem", "state"],
                   note=as_note(doc.get("authoring_legend")))


def resource_section(doc):
    """Per-resource ownership, sharing and writability, if the kind states it.

    Generic: `model.trackresource` happens to be a track's producer today, but
    the shape — a resource with an owner, a scope and a round-trip flag — is
    what any asset kind's resource table would carry, so nothing here names a
    track.
    """
    resources = doc.get("resources") or []
    if not isinstance(resources, list) or not resources:
        return None
    rows = []
    for r in resources:
        if not isinstance(r, dict) or not r.get("present"):
            continue
        if r.get("read_only"):
            state = READ_ONLY
        elif r.get("derived"):
            state = DERIVED
        elif r.get("round_trippable"):
            # A resource's writable flag means that at least one edit has a
            # native route. It does not certify every field or count change.
            state = "supported edits only"
        else:
            state = UNSUPPORTED
        share = SHARED if r.get("fans_out") else (
            DUPLICATED if r.get("may_diverge") else LOCAL)
        rows.append([r.get("label") or r.get("id"), r.get("scope") or "",
                     state, share])
    if not rows:
        return None
    return Section(
        "Where each part of this asset comes from", rows=rows,
        columns=["resource", "scope", "you can", "sharing"])


def warnings_section(warnings):
    if not warnings:
        return None
    return Section("Warnings", body=["* " + str(w) for w in warnings])


def limitations_section(limitations):
    """Every remaining limitation, stated. An empty list is itself a claim."""
    if not limitations:
        return None
    rows = [[l[0], l[1]] if isinstance(l, (list, tuple)) else ["", str(l)]
            for l in limitations]
    return Section("Known limitations", rows=rows,
                   columns=["item", "what it means for you"])


def build(doc, sections=(), warnings=(), limitations=(), sdk_version="",
          source_hashes=None, generated=None, skip_states=("exported",)):
    """Assemble a `Log` from a container document plus asset-specific parts.

    Order is deliberate: identity, then the vocabulary, then what IS here,
    then what is NOT and why, then what you may change, then the kind's own
    sections, then warnings and limitations last — a reader looking for a
    caveat finds it at the end, and a reader looking for orientation finds it
    at the top.
    """
    log = Log(identity_block(doc, sdk_version, source_hashes, generated),
              generated=generated)
    log.add(vocabulary_section())
    log.add(contents_section(doc))
    log.add(absence_section(doc, states=skip_states))
    log.add(authoring_section(doc))
    log.add(resource_section(doc))
    for sec in sections:
        log.add(sec)
    log.add(warnings_section(warnings))
    log.add(limitations_section(limitations))
    return log


def path_for(outdir, doc):
    """Where an asset's log goes: **inside** the bundle, named for the asset.

    Inside, because a bundle is a directory a person copies around and a
    report that does not travel with it is a report they will not have when
    they need it. Named for the asset rather than a constant so a directory
    holding two exports never has one file explaining both.
    """
    stem = doc.get("name") or doc.get("track") or "asset"
    return os.path.join(outdir, "%s%s" % (stem, SUFFIX))


def write(outdir, doc, **kwargs):
    """Render and write the log. Returns `(path, text)`."""
    log = build(doc, **kwargs)
    text = log.render()
    path = path_for(outdir, doc)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path, text


def digest_of(path):
    """sha256 of a source file, for the identity block. Cheap and optional."""
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except (OSError, ValueError):
        return ""

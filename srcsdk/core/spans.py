"""The span ledger: binary ownership for every byte of every parsed file.

Every byte of a supported file belongs to **exactly one** span. A span is either
*interpreted* — some parser read it and can rebuild it from the model — or
*carried* — nobody modeled it, so it is preserved verbatim and re-emitted
unchanged.

Why this exists
---------------
`rwstream` round-trips 426 Burnout 2 files byte-for-byte while modeling 2.21%
of the Xbox corpus, because it models the chunk tree and copies leaf payloads
through. The other codecs parse into domain objects and discard the source
bytes, so they cannot rebuild at all. Byte-exact reconstruction needs every
byte *accounted for*, not every byte *understood* — and this module is that
accounting.

The invariant
-------------
After `seal()`, the spans tile ``[0, size)`` exactly: no gaps, no overlaps.
Gaps are not an error — they are the definition of a carried span, and
`seal()` converts them. **Overlaps are always an error**, because two owners
claiming one byte means at least one of them is wrong.

Coverage is checkable *without an encoder*, which is what makes the ledger
worth building before any `build()` exists: it turns "modelled %" from a
statistic into a proof obligation, and it surfaces bytes a parser silently
skips.

Vocabulary
----------
`grade` reuses `core.provenance` (``OBS/SUP/INF/SPEC/UNK``) rather than
introducing a second confidence scale. `CANONICAL_ASSET_MODEL.md` §4 records
that the project has two overlapping vocabularies and recommends this one; this
module follows that recommendation rather than adding a third.
"""
import bisect
import collections

from . import provenance
from .counts import counted

# ---- what a span is ---------------------------------------------------------

INTERPRETED = "interpreted"   # a parser read it and can rebuild it
CARRIED = "carried"           # nobody modeled it; preserve verbatim
KINDS = (INTERPRETED, CARRIED)

# ---- why a carried span is carried -----------------------------------------
# Required, and drawn from a closed set: a carried payload with no reason is a
# bug, not a placeholder (CANONICAL_ASSET_MODEL.md 3.10).
NOT_MODELLED = "not-modelled"                  # inside our remit, not yet read
RUNTIME_STATE = "runtime-state"                # written by the game at load
PLATFORM_UNRECOVERED = "platform-unrecovered"  # another platform's encoding
PADDING = "padding"                            # alignment or filler
UNKNOWN = "unknown"                            # genuinely unclassified
REASONS = (NOT_MODELLED, RUNTIME_STATE, PLATFORM_UNRECOVERED, PADDING, UNKNOWN)

# ---- what an editor may do with it -----------------------------------------
EDITABLE = "editable"      # authored semantic content
DERIVED = "derived"        # computed from editable content; recompute, never edit
IMMUTABLE = "immutable"    # carried or structural; copy, never edit
EDITABILITY = (EDITABLE, DERIVED, IMMUTABLE)


class SpanError(Exception):
    """A ledger invariant was violated. Carries the offending spans."""

    def __init__(self, message, spans=()):
        Exception.__init__(self, message)
        self.spans = tuple(spans)


class Span(object):
    """One contiguous run of bytes with exactly one owner.

    `offset` and `length` are absolute in the file the ledger describes, never
    relative to a sub-reader window — a span whose position depends on who is
    looking cannot be checked for overlap.
    """

    __slots__ = ("offset", "length", "owner", "kind", "grade", "claim",
                 "editability", "reason", "detail")

    def __init__(self, offset, length, owner, kind=INTERPRETED,
                 grade=provenance.OBS, claim="", editability=IMMUTABLE,
                 reason=None, detail=""):
        if not isinstance(offset, int) or offset < 0:
            raise SpanError("invalid offset %r for %r" % (offset, owner))
        if not isinstance(length, int) or length < 0:
            raise SpanError("invalid length %r for %r" % (length, owner))
        if kind not in KINDS:
            raise SpanError("unknown span kind %r for %r" % (kind, owner))
        if grade not in provenance.GRADES:
            raise SpanError("unknown grade %r for %r" % (grade, owner))
        if editability not in EDITABILITY:
            raise SpanError("unknown editability %r for %r"
                            % (editability, owner))
        if kind == CARRIED:
            if reason is None:
                reason = UNKNOWN
            if reason not in REASONS:
                raise SpanError("unknown carried reason %r for %r"
                                % (reason, owner))
        elif reason is not None:
            raise SpanError("interpreted span %r must not carry a reason"
                            % (owner,))
        self.offset = offset
        self.length = length
        self.owner = owner
        self.kind = kind
        self.grade = grade
        self.claim = claim
        self.editability = editability
        self.reason = reason
        self.detail = detail

    @property
    def end(self):
        return self.offset + self.length

    @property
    def carried(self):
        return self.kind == CARRIED

    def contains(self, position):
        return self.offset <= position < self.end

    def as_dict(self):
        """Deterministic mapping — key order is fixed, not dict-dependent."""
        return collections.OrderedDict([
            ("offset", self.offset),
            ("length", self.length),
            ("owner", self.owner),
            ("kind", self.kind),
            ("grade", self.grade),
            ("claim", self.claim),
            ("editability", self.editability),
            ("reason", self.reason),
            ("detail", self.detail),
        ])

    def __repr__(self):
        return ("Span(%d..%d %s %s)"
                % (self.offset, self.end, self.owner, self.kind))


Problem = collections.namedtuple("Problem", "code message spans")

OVERLAP = "OVERLAP"
GAP = "GAP"
OUT_OF_RANGE = "OUT_OF_RANGE"
DUPLICATE_OWNER = "DUPLICATE_OWNER"
EMPTY = "EMPTY"


class SpanLedger(object):
    """Every byte of one file, owned exactly once.

    Not to be confused with `core.provenance.Ledger`, which holds *claims*.
    This holds *bytes*; the two meet at `Span.claim`.

    Usage::

        led = SpanLedger(len(blob))
        led.own(0, 64, "header", grade=provenance.OBS, claim="pss.header")
        ...
        led.seal()          # gaps become carried spans
        led.verify()        # raises on any remaining violation
    """

    def __init__(self, size, name=""):
        if not isinstance(size, int) or size < 0:
            raise SpanError("invalid ledger size %r" % (size,))
        self.size = size
        self.name = name
        self._spans = []
        self._sealed = False

    # ---- recording ---------------------------------------------------------

    def own(self, offset, length, owner, **kw):
        """Record an interpreted span. Returns it."""
        return self._add(Span(offset, length, owner, kind=INTERPRETED, **kw))

    def carry(self, offset, length, owner="(unmodelled)",
              reason=NOT_MODELLED, **kw):
        """Record a carried span — bytes preserved verbatim."""
        kw.setdefault("grade", provenance.UNK)
        kw.setdefault("editability", IMMUTABLE)
        return self._add(Span(offset, length, owner, kind=CARRIED,
                              reason=reason, **kw))

    def _add(self, span):
        if self._sealed:
            raise SpanError("ledger %r is sealed; cannot add %r"
                            % (self.name, span), [span])
        if span.end > self.size:
            raise SpanError(
                "span %r ends at %d, past the %d-byte file"
                % (span.owner, span.end, self.size), [span])
        if span.length == 0:
            # A zero-length span owns nothing and would make coverage
            # ambiguous. Rejected rather than silently dropped.
            raise SpanError("zero-length span %r at %d"
                            % (span.owner, span.offset), [span])
        self._spans.append(span)
        return span

    # ---- sealing -----------------------------------------------------------

    def seal(self, reason=NOT_MODELLED, owner="(unmodelled)"):
        """Convert every uncovered region into a carried span.

        This is what makes "no gaps" true by construction rather than by
        discipline: a parser that skips a region does not produce a hole, it
        produces a *carried* region that a future encoder must copy. Overlaps
        are deliberately **not** repaired — they mean two owners disagree, and
        silently picking one would hide a real defect.
        """
        if self._sealed:
            return self
        for lo, hi in self.gaps():
            self._spans.append(Span(lo, hi - lo, owner, kind=CARRIED,
                                    grade=provenance.UNK, reason=reason,
                                    editability=IMMUTABLE))
        self._sealed = True
        self._sort()
        return self

    @property
    def sealed(self):
        return self._sealed

    def _sort(self):
        # Deterministic: by offset, then length, then owner. Two spans can
        # share an offset only in an overlapping (invalid) ledger, so the tie
        # breakers exist purely so diagnostics are reproducible.
        self._spans.sort(key=lambda s: (s.offset, s.length, s.owner))

    # ---- inspection --------------------------------------------------------

    def spans(self):
        """Spans in deterministic offset order."""
        if not self._sealed:
            return sorted(self._spans,
                          key=lambda s: (s.offset, s.length, s.owner))
        return list(self._spans)

    def __len__(self):
        return len(self._spans)

    def __iter__(self):
        return iter(self.spans())

    def gaps(self):
        """Uncovered ranges as [(lo, hi)), in offset order."""
        out = []
        cursor = 0
        for s in sorted(self._spans, key=lambda s: (s.offset, s.length)):
            if s.offset > cursor:
                out.append((cursor, s.offset))
            cursor = max(cursor, s.end)
        if cursor < self.size:
            out.append((cursor, self.size))
        return out

    def overlaps(self):
        """Pairs of spans that claim a common byte, in deterministic order."""
        out = []
        ordered = sorted(self._spans, key=lambda s: (s.offset, s.length,
                                                     s.owner))
        for i, a in enumerate(ordered):
            for b in ordered[i + 1:]:
                if b.offset >= a.end:
                    break
                out.append((a, b))
        return out

    def at(self, position):
        """The span owning `position`, or None.

        The Explorer's primary query: *which bytes produced this field, and
        what is its standing?*
        """
        ordered = self.spans()
        starts = [s.offset for s in ordered]
        i = bisect.bisect_right(starts, position) - 1
        if i < 0:
            return None
        s = ordered[i]
        return s if s.contains(position) else None

    def by_owner(self, owner):
        return [s for s in self.spans() if s.owner == owner]

    # ---- measurement -------------------------------------------------------

    def interpreted_bytes(self):
        return sum(s.length for s in self._spans if s.kind == INTERPRETED)

    def carried_bytes(self):
        return sum(s.length for s in self._spans if s.kind == CARRIED)

    def coverage(self):
        """Fraction of the file owned by any span, 0.0-1.0."""
        if not self.size:
            return 1.0
        covered = self.size - sum(hi - lo for lo, hi in self.gaps())
        return covered / float(self.size)

    def modelled(self):
        """Fraction of the file that is *interpreted*, 0.0-1.0.

        Distinct from `coverage()`: a sealed ledger always has coverage 1.0,
        and this is the number that says how much is actually understood.

        **Not the same number as `validate.compat`'s `modelled_fraction`, and
        deliberately so.** That one measures what a codec *claims* to account
        for; this one measures bytes actually attributed to a registered span.
        For PS2 `.pss` the two currently read 8.19% and ~0.7%, because the span
        integration registers the header, materials, textures and rasters but
        not yet the instance, prop, bbox, seek-table or DMA-geometry regions.
        The gap is the remaining integration work, not a disagreement — and
        having it visible is the point of the ledger.
        """
        if not self.size:
            return 1.0
        return self.interpreted_bytes() / float(self.size)

    # ---- validation --------------------------------------------------------

    def problems(self):
        """Every invariant violation, as deterministic `Problem` records."""
        found = []
        for s in self.spans():
            if s.offset < 0 or s.length <= 0:
                found.append(Problem(EMPTY, "invalid extent for %r" % s.owner,
                                     (s,)))
            elif s.end > self.size:
                found.append(Problem(
                    OUT_OF_RANGE,
                    "%r spans %d..%d, past the %d-byte file"
                    % (s.owner, s.offset, s.end, self.size), (s,)))
        for a, b in self.overlaps():
            found.append(Problem(
                OVERLAP,
                "%r (%d..%d) overlaps %r (%d..%d)"
                % (a.owner, a.offset, a.end, b.owner, b.offset, b.end),
                (a, b)))
        for lo, hi in self.gaps():
            found.append(Problem(
                GAP, "%d..%d (%d bytes) owned by nothing" % (lo, hi, hi - lo),
                ()))
        seen = collections.defaultdict(list)
        for s in self.spans():
            if s.kind == INTERPRETED:
                seen[(s.owner, s.offset)].append(s)
        for (owner, offset), group in sorted(seen.items()):
            if len(group) > 1:
                found.append(Problem(
                    DUPLICATE_OWNER,
                    "%r registered %d times at offset %d"
                    % (owner, len(group), offset), tuple(group)))
        return found

    def ok(self):
        return not self.problems()

    def verify(self):
        """Raise `SpanError` with a deterministic report if anything is wrong."""
        found = self.problems()
        if found:
            lines = ["%s: %s" % (self.name or "ledger",
                                counted(len(found), "problem"))]
            lines += ["  [%s] %s" % (p.code, p.message) for p in found]
            raise SpanError("\n".join(lines),
                            [s for p in found for s in p.spans])
        return self

    # ---- reconstruction ----------------------------------------------------

    def reconstruct(self, blob, parts=None):
        """Rebuild the file from `blob`, substituting interpreted spans.

        `parts` maps an owner to replacement bytes. Carried spans are always
        copied from `blob`, which is the whole point: an encoder that models
        nothing still reproduces the file exactly.

        This is the ledger's own round-trip proof, available before any codec
        implements `build()`.
        """
        if len(blob) != self.size:
            raise SpanError("blob is %d bytes, ledger describes %d"
                            % (len(blob), self.size))
        self.verify()
        parts = parts or {}
        out = bytearray()
        for s in self.spans():
            replacement = parts.get(s.owner)
            if replacement is not None and s.kind == INTERPRETED:
                if len(replacement) != s.length:
                    raise SpanError(
                        "replacement for %r is %d bytes, span is %d"
                        % (s.owner, len(replacement), s.length), [s])
                out += replacement
            else:
                out += blob[s.offset:s.end]
        return bytes(out)

    # ---- serialization -----------------------------------------------------

    def as_dict(self):
        return collections.OrderedDict([
            ("name", self.name),
            ("size", self.size),
            ("sealed", self._sealed),
            ("interpreted_bytes", self.interpreted_bytes()),
            ("carried_bytes", self.carried_bytes()),
            ("modelled", round(self.modelled(), 6)),
            ("spans", [s.as_dict() for s in self.spans()]),
        ])

    def summary(self):
        return ("%s: %d spans, %d/%d bytes interpreted (%.4f%%), %d carried"
                % (self.name or "ledger", len(self._spans),
                   self.interpreted_bytes(), self.size,
                   100.0 * self.modelled(), self.carried_bytes()))


class Recorder(object):
    """Records spans as a `BinaryReader` is consumed.

    Wraps the read-and-register pattern so a parser writes::

        with rec.owning("header", grade=provenance.OBS, claim="pss.header"):
            version = r.u32()
            count = r.u32()

    and the span is derived from how far the reader actually moved. That
    matters: a hand-written offset is a second source of truth that can drift
    from the parser, and this cannot.

    `base` is the reader's absolute position of its own window start, so spans
    are absolute in the file even when a sub-reader is in use.
    """

    def __init__(self, ledger, reader=None):
        self.ledger = ledger
        self.reader = reader

    def owning(self, owner, **kw):
        return _Owning(self, owner, kw)

    def span_for(self, reader, start_abs, owner, **kw):
        length = reader.abs_tell() - start_abs
        if length <= 0:
            return None
        return self.ledger.own(start_abs, length, owner, **kw)


class _Owning(object):
    __slots__ = ("_rec", "_owner", "_kw", "_start")

    def __init__(self, rec, owner, kw):
        self._rec = rec
        self._owner = owner
        self._kw = kw
        self._start = None

    def __enter__(self):
        self._start = self._rec.reader.abs_tell()
        return self._rec.reader

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self._rec.span_for(self._rec.reader, self._start, self._owner,
                               **self._kw)
        return False


# ---------------------------------------------------------------------------
# Explorer API
#
# `EXPLORER_DESIGN.md` requires that every displayed field be traceable to the
# bytes that produced it, and that unknown data is never silently hidden. These
# are the underlying calls for that; no GUI work lives here.
# ---------------------------------------------------------------------------

def describe(ledger, position):
    """Answer the Explorer's five questions about one byte position.

    Returns an ordered mapping, or None if the position is outside the file:

        origin        which owner produced it
        bytes         the exact (offset, length) it came from
        interpreted   was it read, or only carried?
        preserved     is it carried verbatim (and why)?
        evidence      the provenance grade and claim id backing it

    Deliberately a plain mapping rather than an object: the Explorer, the JSON
    export and a future diff view all want the same five answers, and none of
    them should need to know about `Span`.
    """
    span = ledger.at(position)
    if span is None:
        return None
    return collections.OrderedDict([
        ("origin", span.owner),
        ("bytes", (span.offset, span.length)),
        ("interpreted", span.kind == INTERPRETED),
        ("preserved", span.reason if span.carried else None),
        ("evidence", collections.OrderedDict([
            ("grade", span.grade),
            ("claim", span.claim),
            ("editability", span.editability),
        ])),
        ("detail", span.detail),
    ])


def outline_nodes(ledger, carried_only=False):
    """One `OutlineNode` per span, for the Explorer tree.

    Carried spans become **first-class rows**, never omitted and never folded
    into a parent: a codec that models 0.6% of a file must look like it models
    0.6%, which is the pressure that improves it.

    `carried_only` is for a coverage view that shows just the unknown regions.
    """
    from . import outline as outline_mod

    nodes = []
    for span in ledger.spans():
        if carried_only and not span.carried:
            continue
        detail = span.detail
        if span.carried:
            detail = ("preserved: %s%s"
                      % (span.reason, " -- " + detail if detail else ""))
        nodes.append(outline_mod.OutlineNode(
            span.owner,
            kind=outline_mod.RAW if span.carried else outline_mod.LEAF,
            offset=span.offset, size=span.length,
            grade=span.grade, claim=span.claim, detail=detail,
            fields=collections.OrderedDict([
                ("kind", span.kind),
                ("editability", span.editability),
                ("reason", span.reason or ""),
            ]),
            obj=span))
    return nodes


def coverage_map(ledger, buckets=64):
    """A fixed-width profile of the file for a coverage bar.

    Each bucket reports the fraction of its bytes that are interpreted. Purely
    a projection of the ledger — it invents nothing and needs no GUI.
    """
    if ledger.size <= 0 or buckets <= 0:
        return []
    width = ledger.size / float(buckets)
    out = [0.0] * buckets
    for span in ledger.spans():
        if span.kind != INTERPRETED:
            continue
        first = int(span.offset / width)
        last = int((span.end - 1) / width)
        for b in range(max(first, 0), min(last, buckets - 1) + 1):
            lo = max(span.offset, int(b * width))
            hi = min(span.end, int((b + 1) * width))
            if hi > lo:
                out[b] += (hi - lo) / width
    return [min(v, 1.0) for v in out]

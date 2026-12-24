"""
srcsdk.validate.roundtrip — the gate that authorizes a codec's build().

A codec may declare `round_trip_proven = True` only if, for every fixture,
    parse(build(parse(blob))) == parse(blob)          [semantic round-trip]
and, ideally,
    build(parse(blob)) == blob                          [byte-exact round-trip]

Byte-exact is the strong form; some formats legitimately cannot reach it (padding,
non-canonical ordering) and pass on semantic equality with a documented reason.
And the strong form implies the weak one: a rebuild that reproduces its input
byte for byte passes whether or not the model class can compare itself (below).

**`first_diff` is appended, never inserted** (TRUST + FLOW, revalidation id
E-1). `RoundTripResult` is re-exported by `srcsdk/validate/__init__.py`, so a
field added anywhere but the end would silently rename three existing ones for
every caller. MEASURED 2026-09-12: of the nine call sites in this tree
(`validate.corpus`, `validate.compat`, `validate.survey`, `codecs.base`,
`tools.capability`, `tools.rwdump`, `tools.explorer_gui`, `tests.test_rwstream`,
`tests.test_texdict`) all nine read fields by name and none unpacks the tuple --
so nothing here breaks either way, and the rule is kept for the caller this
package cannot see. The field defaults to `-1`, which is the answer *"the bytes
did not differ, or nothing was compared"* — a real offset is `>= 0` and `0` is a
legitimate one, so a caller must test `>= 0` rather than truthiness.

Why an offset at all: *"byte diff: in=817828 out=817828 md5 3f2a->9c11"* tells a
reader that a rebuild is wrong and nothing about **where**, and where is the
whole of the next question. Two md5s cannot be subtracted.
"""
import collections
import hashlib

RoundTripResult = collections.namedtuple(
    "RoundTripResult", "ok byte_exact semantic detail first_diff")
#: Appended field, defaulted, so `RoundTripResult(ok, be, sem, detail)` keeps
#: working for any caller outside this package.
RoundTripResult.__new__.__defaults__ = (-1,)

#: How much is compared per C-level slice comparison when locating the first
#: difference. At 64 KiB a 12 MB rebuild is at most 184 chunk comparisons, and
#: the bisect inside the one chunk that disagrees costs 16 more -- so no slice
#: longer than 64 KiB is ever copied.
_DIFF_CHUNK = 1 << 16


def first_difference(a, b):
    """Offset of the first differing byte, or `-1` when `a == b`.

    Byte-for-byte in Python is a per-byte loop and this runs on files that
    reach tens of megabytes, so the search is two C-level comparisons deep: a
    chunk scan to find *which* 64 KiB block disagrees, then a bisect inside it.
    A length difference with a common prefix answers the shorter length, which
    is where a truncated rebuild actually stops matching.

    MEASURED 2026-09-12 (observed), on Burnout 2 NTSC-U `TRACKS/FORWARD/APTL/
    APTL.PSW` (11,220,992 bytes) against a copy with one byte flipped: the
    worst case, a difference in the last byte, took **0.0025 s** here and
    **0.308 s** as a per-byte generator; a difference at byte 3 took 0.0001 s
    either way. Two orders of magnitude, on the path that runs when a person
    opens a file.
    """
    if a == b:
        return -1
    n = min(len(a), len(b))
    base = 0
    while base < n:
        end = min(base + _DIFF_CHUNK, n)
        if a[base:end] != b[base:end]:
            lo, hi = base, end          # a[:lo] agrees, a[:hi] does not
            while hi - lo > 1:
                mid = (lo + hi) // 2
                if a[base:mid] == b[base:mid]:
                    lo = mid
                else:
                    hi = mid
            return lo
        base = end
    return n                            # one is a prefix of the other


def _model_eq(a, b):
    """Structural equality for domain objects (namedtuples, lists, dicts, dataclasses)."""
    if a is b:
        return True
    if hasattr(a, "_asdict") and hasattr(b, "_asdict"):
        return _model_eq(a._asdict(), b._asdict())
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_model_eq(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_model_eq(x, y) for x, y in zip(a, b))
    return a == b


def round_trip(codec, blob, ctx=None):
    """Run parse/build/parse on one blob. Returns RoundTripResult."""
    obj = codec.parse(blob, ctx)
    reason = getattr(codec, 'authoring_refusal', lambda obj, operation: '')(obj, 'round-trip')
    if reason:
        return RoundTripResult(False, False, False, 'build() unavailable: '+reason, -1)
    try:
        rebuilt = codec.build(obj, ctx)
    except NotImplementedError as e:
        return RoundTripResult(False, False, False,
                               "build() unavailable: %s" % e, -1)
    byte_exact = (rebuilt == blob)
    reparsed = codec.parse(rebuilt, ctx)
    semantic = _model_eq(obj, reparsed)
    # **An empty model may not pass.**
    #
    # `parse(build(parse(x))) == parse(x)` is trivially true when both sides are
    # empty, and that is not a round trip — it is two nothings agreeing.
    # `iso9660` passed this way on a real 3.25 GB Xbox disc image, emitting
    # 43,008 bytes, because the disc's ISO 9660 descriptor is a stub and the
    # model came back with zero entries. The shortfall is the giveaway: a
    # rebuild an order of magnitude smaller than its input has not round-tripped
    # whatever the model comparison says.
    vacuous = ""
    if semantic and not byte_exact and blob and len(rebuilt) * 10 < len(blob):
        semantic = False
        vacuous = ("; rejected as vacuous: rebuilt %d bytes from %d, so the "
                   "model cannot be describing the input"
                   % (len(rebuilt), len(blob)))
    detail = vacuous
    first_diff = -1
    if not byte_exact:
        first_diff = first_difference(blob, rebuilt)
        detail = "byte diff: in=%d out=%d md5 %s->%s" % (
            len(blob), len(rebuilt),
            hashlib.md5(blob).hexdigest()[:8],
            hashlib.md5(rebuilt).hexdigest()[:8])
        if first_diff >= 0:
            detail += "; first difference at offset %d (0x%X)" % (first_diff,
                                                                  first_diff)
        detail += vacuous
    # **Byte equality is the stronger witness, and it implies the weaker.**
    # `_model_eq` ends at `a == b`, so a model class with no `__eq__` compares
    # by identity and can never match its own reparse. MEASURED 2026-09-12:
    # `tra` and `icn` returned `ok=False, byte_exact=True` on retail files that
    # came back byte-identical, and `validate.corpus.run` graded both shipped
    # writers FAIL (2 of 2 files byte-exact, 0 of 2 semantic, verdict FAIL)
    # while `bgd`, whose model is a namedtuple, read PASS on the same rule.
    # The identity fallback is a property of the comparator, not of the
    # file; `ok` answers for the file.
    return RoundTripResult(byte_exact or semantic, byte_exact, semantic,
                           detail, first_diff)


def check_fixtures(codec, fixtures, ctx=None):
    """Run round_trip over (name, blob) pairs; return (all_ok, results)."""
    results = {}
    ok = True
    for name, blob in fixtures:
        r = round_trip(codec, blob, ctx)
        results[name] = r
        ok = ok and r.ok
    return ok, results

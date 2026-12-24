"""
srcsdk.model.aisegment — what an AI segment *is*, according to the engine.

A `.bgd` carries three parallel networks — racing, AI and traffic — and the
AI one stores 32-byte `AISegmentData` records. The SDK has read those records
since the `.bgd` codec was written, and reported them as a count. What each
segment *means* was an opaque byte.

It is not opaque. `EAISegmentTypes` is declared in the August 5 prototype's
DWARF-1 `.debug` section with six enumerators and a count sentinel, and
`AISegmentData`'s first field is one of them:

    0  eAI_SEGMENT_SAMEWAY           drive it in the race direction
    1  eAI_SEGMENT_ONCOMING          the opposing carriageway
    2  eAI_SEGMENT_SAMEWAY_DETOUR    a same-way alternative line
    3  eAI_SEGMENT_ONCOMING_DETOUR   an oncoming alternative line
    4  eAI_SEGMENT_SOFT_NOGO         discouraged
    5  eAI_SEGMENT_HARD_NOGO         forbidden
    6  eAI_SEGMENT_MAX_TYPES         count sentinel, never stored

**The field is at +0 and the measurement is the proof, not the guess.** Across
**3,195,971 AI segment records in 547 `.bgd` files on three platforms** — PS2,
Xbox and GameCube retail, two endiannesses — byte +0 takes exactly the values
0–5 and **never 6**. A field that ranges over precisely an enum's real members
and never its count sentinel is that enum; a coincidence would have to avoid
one specific value 3.2 million times.

The distribution is the corroboration. Detours are rare (0.3% and 0.06%) and
no-go segments dominate (34% and 29%) — which is what a track's AI network
should look like, since most of a segment graph is boundary rather than road.
A wrong field would not produce a plausible *shape* as well as a plausible
range.

Related: `model.gamemode` (`EGameModeUniqueTypes`, the `.bgd` layer digit),
`model.replaycam` (the `.bcd` trigger flag word). All three are the same move:
an enumeration the DWARF has always declared, finally consumed.
"""
import collections

#: `EAISegmentTypes`, as declared in the Aug 5 prototype's `.debug` section.
#: Recovered by `model.enums.recover()`; transcribed rather than imported so
#: this module states what it depends on and works without a build present.
SEGMENT_TYPES = (
    (0, "eAI_SEGMENT_SAMEWAY"),
    (1, "eAI_SEGMENT_ONCOMING"),
    (2, "eAI_SEGMENT_SAMEWAY_DETOUR"),
    (3, "eAI_SEGMENT_ONCOMING_DETOUR"),
    (4, "eAI_SEGMENT_SOFT_NOGO"),
    (5, "eAI_SEGMENT_HARD_NOGO"),
    (6, "eAI_SEGMENT_MAX_TYPES"),
)

#: The sentinel. Stored values must be below it — that is the invariant the
#: 3.2-million-record measurement established, and `validate()` enforces it.
MAX_TYPES = 6

#: Byte offset of `meType` within a 32-byte `AISegmentData`, and its width.
#: The three bytes above it are zero in every record measured, so the field is
#: read as a byte and the endian only decides *which* byte of the word.
TYPE_OFFSET = 0
RECORD_SIZE = 32

_NAMES = dict(SEGMENT_TYPES)

#: Short, human-facing labels for anything user-visible — the Explorer, a
#: package summary, a Blender object name. `name_of` keeps the engine's own
#: spelling; this is for people reading a list.
SHORT = {
    0: "same-way",
    1: "oncoming",
    2: "same-way detour",
    3: "oncoming detour",
    4: "soft no-go",
    5: "hard no-go",
}

#: Which types a car may actually be routed along. Detours are drivable; no-go
#: segments are the network's boundary. Used by the Blender exporter to decide
#: what to draw as road versus what to draw as limit.
DRIVABLE = frozenset((0, 1, 2, 3))


def name_of(value):
    """The engine's own enumerator name, or `None` if the value is not one.

    Returns `None` rather than inventing a name, so a caller can tell the
    difference between "the engine calls this eAI_SEGMENT_ONCOMING" and "this
    build stores something this enum does not describe".
    """
    return _NAMES.get(value)


def short_of(value):
    """A label for display. Falls back to the raw value, visibly."""
    return SHORT.get(value, "type %d" % value)


def is_drivable(value):
    return value in DRIVABLE


def read_type(blob, offset, endian="<"):
    """`meType` of the `AISegmentData` record starting at `offset`.

    `endian` is the target's, not the host's: the field is the low byte of a
    little-endian word and the high byte of a big-endian one, which is why
    GameCube reads +3.
    """
    return blob[offset + (TYPE_OFFSET if endian == "<" else 3)]


def census(blob, offset, count, endian="<"):
    """`{type_value: n}` over `count` consecutive records.

    The primitive behind every user-visible summary: the Explorer's segment
    line, the package's AI network description, and the validator.
    """
    out = collections.Counter()
    for i in range(count):
        out[read_type(blob, offset + i * RECORD_SIZE, endian)] += 1
    return out


def describe(counts):
    """A one-line mix, commonest first — e.g. `soft no-go 38%, same-way 18%`."""
    total = sum(counts.values())
    if not total:
        return "no segments"
    parts = ["%s %d%%" % (short_of(v), round(100.0 * n / total))
             for v, n in sorted(counts.items(), key=lambda kv: -kv[1])]
    return ", ".join(parts)


def unknown_values(counts):
    """Values this enum does not name, including the sentinel. Empty is normal.

    A non-empty result is a real finding — either a build stores something the
    Aug 5 enum does not declare, or the field is not at +0 in that build — so
    it is surfaced rather than clamped.
    """
    return sorted(v for v in counts if v not in _NAMES or v >= MAX_TYPES)

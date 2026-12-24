"""
srcsdk.model.enums — the engine's own enumerations, read from the image.

CodeWarrior wrote every enumeration's members into the `.debug` section as an
`AT_element_list` block: a packed run of `int32 value` followed by a
NUL-terminated name. So an enum's body is **declared, not reconstructed** --
the same evidence tier as `model.inherit`, and for the same reason.

    from srcsdk.bin.elf import Elf
    from srcsdk.model import enums
    e = enums.recover(Elf.load(path))
    e.members("ETriggerType")     # [(0, 'eTRIG_CHECKPOINT'), ...]
    e.name_of("ETrackID", 0)      # 'eTRACK_CITY_LONG'

**This module exists because the knowledge was there for months and nobody
read it.** `srcsdk.bin.dwarf1` had no entry for attribute `0x00f0`, so 6,205
enumeration DIEs per build reached the type database carrying a name, a size
and nothing else — and the project went on reconstructing enum values from
jump tables, array extents and filename digits. Two one-off scripts
(`archaeology/enums.py`, `xbox/dwarfenum.py`) had each decoded the attribute
correctly and neither result ever entered the SDK. That is the defect this
module closes, and `tests/test_dwarf1_coverage.py` is what keeps it closed.

An image without `.debug` — every retail build — yields an empty set, which
is a statement about the image and never about the engine. `covers()` answers
that for one enum so a caller cannot read silence as fact.
"""
import collections

from ..bin import dwarf1

#: An enum whose last member's value equals its position is a *count sentinel*
#: -- `eNUM_CRASH_ZONES`, `eTRACK_NUM_TRACKS`, `eGAMEMODE_MAX_UNIQUE_TYPES`.
#: The engine uses these as loop bounds and array extents, so telling a real
#: member from a terminator decides whether "15 crash zones" is a count or a
#: capacity. `Enumeration.terminator` reports it; nothing here strips it,
#: because a caller counting array slots wants it and a caller listing content
#: does not.
_SENTINEL_HINTS = ("_NUM", "_MAX", "NUM_", "_COUNT", "_TOTAL")

#: A **width forcer** is a trailing enumerator with an enormous value, present
#: only to make the compiler give the enum a full `int`. It is not a member the
#: engine ever stores and it is not a count, so it is neither content nor a
#: count sentinel — it is a third thing, and conflating it with either is how
#: `RpMeshHeaderFlags` came to report 8 members when 7 are real.
#:
#: **52 of the reference build's 169 enumerations carry one**, in two idioms:
#: RenderWare writes `0x7FFFFFFF` (50 enums, 45 of them named
#: `...FORCEENUMSIZEINT` and 5 named `..._MAX_ENUM`), and Criterion's own audio
#: code writes `0x07FFFFFF` named `...ForceLong` (`eCurrentScrapeType`,
#: `eFrontEndSFXEvent`). A name-only rule misses the first five; a
#: single-value rule misses the last two.
#:
#: The threshold is licensed by measurement rather than chosen: in the whole
#: image **no enumerator that is not one of these 52 exceeds 0x10000**, so
#: nothing real is anywhere near the cut. Every one of the 52 is its enum's
#: final member and no enum carries two.
WIDTH_FORCER_FLOOR = 0x01000000


class Enumeration(object):
    """One declared enumeration and its members, in declaration order."""

    __slots__ = ("name", "members", "byte_size", "die", "cu")

    def __init__(self, name, members, byte_size=None, die=0, cu=""):
        self.name = name
        self.members = list(members)          # [(value, name), ...]
        self.byte_size = byte_size
        self.die = die
        self.cu = cu

    def __repr__(self):
        return "<Enumeration %s (%d members)>" % (self.name, len(self.members))

    def __len__(self):
        return len(self.members)

    def value_of(self, member):
        for value, name in self.members:
            if name == member:
                return value
        return None

    def name_of(self, value):
        for candidate, name in self.members:
            if candidate == value:
                return name
        return None

    @property
    def terminator(self):
        """The trailing count sentinel, or None.

        Measured, not assumed: the last member qualifies only when its value
        equals the number of members before it *and* its name carries a
        counting word. `eTRACK_NONE = -1` starts `ETrackID`, so a positional
        rule alone would misjudge that enum by one.
        """
        if not self.members:
            return None
        value, name = self.members[-1]
        preceding = [v for v, _n in self.members[:-1]]
        if not preceding or value != max(preceding) + 1:
            return None
        upper = name.upper()
        return name if any(h in upper for h in _SENTINEL_HINTS) else None

    @property
    def width_forcer(self):
        """The trailing compiler-width forcing enumerator, or None.

        Distinct from `terminator` on purpose. A count sentinel is a value the
        engine *uses* — as a loop bound and an array extent — and telling it
        from a real member decides whether "15 crash zones" is a count or a
        capacity. A width forcer is a compiler instruction that no code ever
        reads. Merging them would lose that distinction; leaving the forcer in
        `content` overstates 52 enumerations by one member each.
        """
        if not self.members:
            return None
        value, name = self.members[-1]
        return name if value >= WIDTH_FORCER_FLOOR else None

    @property
    def content(self):
        """Members the engine can actually store.

        Excludes a trailing count sentinel *and* a trailing width forcer. An
        enum has at most one of the two — no enumeration in the reference
        build carries both — so this trims at most one member.
        """
        if self.terminator or self.width_forcer:
            return self.members[:-1]
        return list(self.members)

    def as_dict(self):
        return collections.OrderedDict([
            ("name", self.name),
            ("byte_size", self.byte_size),
            ("members", [{"value": v, "name": n} for v, n in self.members]),
            ("terminator", self.terminator),
            ("width_forcer", self.width_forcer),
            ("compile_unit", self.cu),
        ])


class Enumerations(object):
    """Every enumeration one image declares."""

    def __init__(self, items, build=""):
        self.build = build
        self._by_name = {}
        for item in items:
            # A header included by many translation units emits the same enum
            # once per unit. They agree; keep the first and count the rest,
            # so `witnesses` can report how strongly an enum is attested.
            if item.name not in self._by_name:
                self._by_name[item.name] = [item]
            else:
                self._by_name[item.name].append(item)

    def __len__(self):
        return len(self._by_name)

    def __contains__(self, name):
        return name in self._by_name

    def __iter__(self):
        for name in sorted(self._by_name):
            yield self._by_name[name][0]

    def names(self):
        return sorted(self._by_name)

    def get(self, name):
        found = self._by_name.get(name)
        return found[0] if found else None

    def members(self, name):
        found = self.get(name)
        return found.members if found else []

    def value_of(self, name, member):
        found = self.get(name)
        return found.value_of(member) if found else None

    def name_of(self, name, value):
        found = self.get(name)
        return found.name_of(value) if found else None

    def witnesses(self, name):
        """How many translation units declared this enum identically."""
        return len(self._by_name.get(name, ()))

    def disagreements(self, name):
        """Declarations of `name` whose members differ from the first.

        A non-empty result means the corpus disagrees with itself about an
        enum, which is a finding rather than an error — an enum that grew
        between compile units cannot be read as one value set.
        """
        found = self._by_name.get(name)
        if not found:
            return []
        first = found[0].members
        return [item for item in found[1:] if item.members != first]

    def covers(self, name):
        """Whether this image declares `name` at all."""
        return name in self._by_name

    def with_sentinel(self):
        """Enums terminating in a count sentinel — the engine's own registries."""
        return [item for item in self if item.terminator]


def recover(elf, build=""):
    """Read every declared enumeration out of an image's `.debug` section.

    Returns an empty `Enumerations` for an image without debugging
    information.
    """
    try:
        blob = elf.section_bytes(".debug")
    except (KeyError, ValueError, AttributeError):
        blob = None
    if not blob:
        return Enumerations([], build=build)
    return Enumerations(_walk(blob), build=build)


def from_section(blob, build=""):
    """Same, from a `.debug` section already in hand."""
    return Enumerations(_walk(blob) if blob else [], build=build)


def _walk(blob):
    cu = ""
    for die in dwarf1.dies(blob):
        if die.tag == "compile_unit":
            cu = die.attrs.get("name", "")
            continue
        if die.tag != "enumeration_type":
            continue
        body = die.attrs.get("element_list")
        name = die.attrs.get("name")
        if not body or not name:
            continue
        members = dwarf1.element_list(body)
        if not members:
            continue
        yield Enumeration(name, members, die.attrs.get("byte_size"),
                          die.offset, cu)

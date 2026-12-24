"""
srcsdk.model.inherit — the declared class hierarchy, read from the image.

Burnout 2's PS2 prototypes were compiled by CodeWarrior with full DWARF 1
debugging information, and the compiler wrote down every base-class
relationship the source declared. Each one is a `TAG_inheritance` entry nested
inside its derived class, carrying a reference to the base class's entry and a
location expression giving where the base sits inside the derived object.

That makes inheritance *observed*, not inferred. Everything else the SDK knows
about class relationships is reconstruction: vtable slot-name agreement
(`srcsdk.model.protocol`) recovers a behavioral contract, and object-layout
arithmetic — a derived class's first own member lands at sizeof(base) — can
corroborate one. Both are inference. This module reads the declaration.

    from srcsdk.bin.elf import Elf
    from srcsdk.model import inherit
    h = inherit.recover(Elf.load(path))
    h.base_of("CPlayerCar")        # 'CAICar'
    h.chain("CAICarPhysics")       # ['CAICarPhysics', 'CRaceCarPhysics', ...]

What this cannot do is see a class the compiler did not describe. An image
without `.debug` (every retail build) yields an empty hierarchy, and an empty
hierarchy means *not recorded*, never *no base*. `covers()` answers that
question for one class so a caller is never forced to read silence as fact.
"""
import collections

from ..bin import dwarf1
from ..core import provenance, uri

#: Attribute of an inheritance entry naming the base class's DIE.
_BASE_REF = "user_def_type"


class Edge(object):
    """One declared base-class relationship, as the compiler recorded it."""

    __slots__ = ("derived", "base", "offset", "die", "cu")

    def __init__(self, derived, base, offset, die, cu=""):
        self.derived = derived
        self.base = base
        self.offset = offset      # byte position of the base subobject
        self.die = die            # .debug offset of the inheritance entry
        self.cu = cu              # translation unit that declared it

    def as_dict(self):
        return collections.OrderedDict([
            ("derived", self.derived),
            ("base", self.base),
            ("offset", self.offset),
            ("die", "0x%X" % self.die),
            ("cu", self.cu),
        ])

    def __repr__(self):
        return "Edge(%s : %s @+%d)" % (self.derived, self.base, self.offset)


class Hierarchy(object):
    """Every inheritance relationship one image declares."""

    def __init__(self, edges, sizes=None, build="", conflicts=None,
                 described=(), first_member=None):
        self.build = build
        self.edges = list(edges)
        self.sizes = dict(sizes or {})
        #: cls → (offset, name) of its lowest-addressed own data member
        self.first_member = dict(first_member or {})
        #: derived → base, for classes whose declarations all agree
        self._base = {}
        #: derived → sorted bases, where translation units disagreed
        self.conflicts = dict(conflicts or {})
        #: every aggregate the image describes, whether or not it has a base
        self.described = frozenset(described)
        self._children = collections.defaultdict(list)
        for e in self.edges:
            if e.derived in self.conflicts:
                continue
            self._base[e.derived] = e.base
        for d, b in self._base.items():
            self._children[b].append(d)
        for kids in self._children.values():
            kids.sort()

    # -- queries --------------------------------------------------------
    def covers(self, cls):
        """Did the compiler describe this class at all?

        Distinguishes "declared to have no base" from "never described", so a
        caller cannot mistake a gap in the debug information for a root class.
        """
        return cls in self.described

    def base_of(self, cls):
        """Immediate base, or '' when the class declares none or is unknown.

        Ask `covers()` before reading '' as "this is a root".
        """
        return self._base.get(cls, "")

    def children_of(self, cls):
        return list(self._children.get(cls, ()))

    def descendants(self, cls):
        out, queue = [], list(self.children_of(cls))
        while queue:
            c = queue.pop(0)
            out.append(c)
            queue.extend(self.children_of(c))
        return out

    def chain(self, cls):
        """[cls, base, base's base, ...] up to the declared root."""
        out, seen = [cls], {cls}
        cur = cls
        while True:
            nxt = self.base_of(cur)
            if not nxt or nxt in seen:
                return out
            out.append(nxt)
            seen.add(nxt)
            cur = nxt

    def root_of(self, cls):
        return self.chain(cls)[-1]

    def depth(self, cls):
        return len(self.chain(cls)) - 1

    def roots(self):
        """Classes that have at least one child and no base of their own."""
        return sorted(c for c in self._children if not self.base_of(c))

    def size_of(self, cls):
        return self.sizes.get(cls)

    def first_member_offset(self, cls):
        """Byte offset of the class's own lowest data member, or None."""
        fm = self.first_member.get(cls)
        return None if fm is None else fm[0]

    def first_ancestor_outside(self, cls, exclude):
        """Nearest declared ancestor of `cls` that is not in `exclude`.

        This is how a protocol finds its declaration: walk out of the set of
        classes that agree on a contract, and the first class you leave it for
        is the base that declared the contract.
        """
        for c in self.chain(cls)[1:]:
            if c not in exclude:
                return c
        return ""

    # -- shape ----------------------------------------------------------
    def multiple_inheritance(self):
        """Classes with a base subobject at a nonzero offset.

        A single-inheritance class always has its base at offset 0. A second or
        later base has to sit past it, so a nonzero offset is the signature of
        multiple inheritance — worth knowing, because it changes what a vtable
        at object+0 means.
        """
        return sorted(set(e.derived for e in self.edges if e.offset))

    def coverage(self, classes):
        """How much of `classes` this hierarchy can speak about.

        Returns (described, with_base, unknown): a class the image never
        described is `unknown`, and no conclusion about its base may be drawn.
        """
        classes = list(classes)
        described = [c for c in classes if self.covers(c)]
        with_base = [c for c in described if self.base_of(c)]
        unknown = [c for c in classes if not self.covers(c)]
        return described, with_base, unknown

    # -- addressing and evidence ----------------------------------------
    def uri(self, cls):
        return uri.cls(cls)

    def claims(self):
        builds = (self.build,) if self.build else ()
        led = provenance.Ledger()
        led.add(provenance.Claim(
            "inherit.declared",
            "%d classes declare a base class; %d distinct bases"
            % (len(self._base), len(self._children)),
            provenance.OBS, builds,
            "TAG_inheritance entries in the image's .debug section, each "
            "naming its base by DIE reference",
            "python -m srcsdk.tools.inheritws",
            tier=provenance.DECLARED, about="src://hierarchy/classes",
            supersedes=("inherit.by_layout", "protocol.base_by_vtable_size")))
        led.add(provenance.Claim(
            "inherit.by_layout",
            "%d of %d checkable classes place their first own data member at "
            "exactly sizeof(base)" % (len(self.audit()[0]),
                                      sum(len(x) for x in self.audit()[:2])),
            provenance.SUP, builds,
            "class byte_size compared against member byte_offset; corroborates "
            "the declaration and is superseded by it where they differ",
            "python -m srcsdk.tools.inheritws --audit",
            tier=provenance.STRUCTURAL, about="src://hierarchy/classes"))
        mi = self.multiple_inheritance()
        led.add(provenance.Claim(
            "inherit.single",
            "every declared base sits at offset 0: the engine uses single "
            "inheritance throughout" if not mi else
            "%d classes place a base at a nonzero offset" % len(mi),
            provenance.OBS, builds,
            "location expression of each inheritance entry decoded as "
            "OP_CONST k; OP_ADD",
            "python -m srcsdk.tools.inheritws --shape",
            tier=provenance.DECLARED, about="src://hierarchy/layout"))
        if self.conflicts:
            led.add(provenance.Claim(
                "inherit.conflicts",
                "%d classes are declared with different bases in different "
                "translation units" % len(self.conflicts),
                provenance.OBS, builds,
                "per-CU inheritance entries compared",
                "python -m srcsdk.tools.inheritws --conflicts",
                tier=provenance.DECLARED, about="src://hierarchy/classes"))
        return led

    def audit(self):
        """(agree, disagree, undecidable) for the layout corroborator."""
        return audit_layout(self)

    def as_dict(self):
        return collections.OrderedDict([
            ("build", self.build),
            ("classes_described", len(self.described)),
            ("classes_with_base", len(self._base)),
            ("bases", len(self._children)),
            ("multiple_inheritance", self.multiple_inheritance()),
            ("conflicts", collections.OrderedDict(sorted(
                (k, list(v)) for k, v in self.conflicts.items()))),
            ("inheritance", collections.OrderedDict(
                (d, self._base[d]) for d in sorted(self._base))),
            ("claims", [c.as_dict() for c in self.claims()]),
        ])

    def __len__(self):
        return len(self._base)

    def __repr__(self):
        return "Hierarchy(%d edges, %d bases)" % (len(self._base),
                                                  len(self._children))


def recover(elf, build=""):
    """Read the declared class hierarchy out of an image's `.debug` section.

    Returns an empty `Hierarchy` for an image without debugging information --
    which is a statement about the image, not about the engine.
    """
    try:
        blob = elf.section_bytes(".debug")
    except (KeyError, ValueError, AttributeError):
        blob = None
    if not blob:
        return Hierarchy([], build=build)

    # One pass. DIEs arrive in order, and an inheritance entry is nested inside
    # the aggregate it belongs to, so a stack keyed on AT_sibling tracks the
    # enclosing class without needing to build the whole tree.
    names = {}                      # die offset → class name
    sizes = {}
    first_member = {}
    described = set()
    incomplete = set()
    raw = []
    stack = []
    cu = ""
    pending = []                    # inheritance entries, resolved after pass

    for die in dwarf1.dies(blob):
        while stack and stack[-1][1] is not None and die.offset >= stack[-1][1]:
            stack.pop()
        a = die.attrs
        if die.tag == "compile_unit":
            cu = a.get("name", "")
            continue
        if die.tag in dwarf1.AGGREGATES:
            nm = a.get("name", "")
            names[die.offset] = nm
            if nm:
                described.add(nm)
                # A translation unit that only forward-declares a class emits
                # it with byte_size 0 and no members. Those entries are real
                # DIEs but they are not the class's size, so the complete
                # definition — the largest one — is the one to keep.
                if "byte_size" in a:
                    if a["byte_size"] > sizes.get(nm, -1):
                        sizes[nm] = a["byte_size"]
                    if not a["byte_size"]:
                        incomplete.add(nm)
            stack.append((nm, a.get("sibling")))
        elif die.tag == "inheritance":
            derived = stack[-1][0] if stack else ""
            pending.append((derived, a.get(_BASE_REF), a.get("location"),
                            die.offset, cu))
        elif die.tag == "member" and stack and stack[-1][0]:
            k = dwarf1.const_offset(a.get("location") or b"")
            if k is None:
                continue
            owner = stack[-1][0]
            cur = first_member.get(owner)
            if cur is None or k < cur[0]:
                first_member[owner] = (k, a.get("name", ""))

    for derived, ref, loc, off, in_cu in pending:
        if not derived or ref is None:
            continue
        base = names.get(ref)
        if not base:
            continue
        k = dwarf1.const_offset(loc) if loc else None
        raw.append(Edge(derived, base, 0 if k is None else k, off, in_cu))

    # A type is redeclared in every translation unit that includes its header,
    # so the same edge appears many times. Agreement is expected; disagreement
    # is a finding and is kept rather than resolved by first-wins.
    seen = collections.defaultdict(set)
    for e in raw:
        seen[e.derived].add(e.base)
    conflicts = dict((d, sorted(b)) for d, b in seen.items() if len(b) > 1)

    dedup, done = [], set()
    for e in raw:
        key = (e.derived, e.base)
        if key in done:
            continue
        done.add(key)
        dedup.append(e)
    dedup.sort(key=lambda e: (e.derived, e.base))
    return Hierarchy(dedup, sizes, build, conflicts, described, first_member)


def from_edges(rows, sizes=None, build="", described=()):
    """A `Hierarchy` from edges a caller has already read. Second producer.

    `recover()` reads DWARF-1 out of an image because that is the format this
    module owns. Generations 2 and 3 record inheritance as **STABS**, inside a
    `.mdebug` section, which the knowledge layer has already exported to a
    database — and a model may not reach into a store. So the rows arrive as
    tuples and this function performs the same de-duplication, the same
    conflict detection and the same ordering `recover()` does.

    **One `Hierarchy`, two producers, no second class.** Before this existed,
    the only inheritance model in the SDK was blind to two of the project's
    five type-bearing witnesses: `recover()` returns an *empty* hierarchy for
    Revenge and Dominator, and this module's own docstring warns that empty
    means *not recorded*, never *no base*. Anything that consumed it — the
    Xbox class projection, `model.protocol` — silently inherited that
    blindness.

    Each row is `(derived, base, byte_offset, unit)`. `byte_offset` is the base
    subobject's position, which is what `multiple_inheritance()` tests: a
    second base cannot sit at 0, and *that* test is robust where a set of base
    names is not. Dominator spells one base two ways across its translation
    units mid-rename, which makes a name-set look like multiple inheritance and
    leaves the offsets correctly at 0.
    """
    raw = []
    for r in rows:
        derived, base, off, unit = r[0], r[1], r[2], (r[3] if len(r) > 3 else "")
        if not derived or not base:
            continue
        raw.append(Edge(derived, base, int(off or 0), 0, unit))

    seen = collections.defaultdict(set)
    for e in raw:
        seen[e.derived].add(e.base)
    conflicts = dict((d, sorted(b)) for d, b in seen.items() if len(b) > 1)

    dedup, done = [], set()
    for e in raw:
        key = (e.derived, e.base)
        if key in done:
            continue
        done.add(key)
        dedup.append(e)
    dedup.sort(key=lambda e: (e.derived, e.base))

    known = set(described) | set(e.derived for e in dedup) | \
        set(e.base for e in dedup)
    return Hierarchy(dedup, sizes, build, conflicts, known)


def layout_agrees(h, cls):
    """Does object layout corroborate the declared base for `cls`?

    An independent check on the same fact. A single-inheritance derived class
    puts its own first member immediately after the base subobject, so the
    base's byte_size should equal that member's offset. Returns True, False, or
    None when the image does not carry enough of the layout to decide (a class
    that adds no data members of its own has nothing to measure).

    This corroborates; it does not decide. Where the two disagree the
    declaration wins and the disagreement is itself worth investigating --
    padding, an empty base, or a misparse would all show up here.
    """
    base = h.base_of(cls)
    if not base:
        return None
    bs = h.size_of(base)
    fm = h.first_member_offset(cls)
    if bs is None or fm is None:
        return None
    return bs == fm


def audit_layout(h):
    """Run `layout_agrees` over every declared edge.

    Returns (agree, disagree, undecidable) as lists of class names. The point
    is to publish the corroboration rate rather than assert one.
    """
    agree, disagree, undecidable = [], [], []
    for cls in sorted(h._base):
        r = layout_agrees(h, cls)
        (undecidable if r is None else agree if r else disagree).append(cls)
    return agree, disagree, undecidable

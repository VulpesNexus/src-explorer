"""
srcsdk.intel.ownership — which class holds which, and how.

This required no new evidence. The compiler already recorded, for every data
member, the type of the thing at that offset; the environment simply never read
the type, only the name and the offset. Inverting that gives the relation the
planner kept reporting as a gap.

The distinction English collapses and the DWARF does not:

    CGame.mRecords            AT_user_def_type -> CRecords
                              the object IS inside CGame: CONTAINS
    CGame.mpCurrentGameMode   AT_mod_u_d_type  -> pointer to CGameMode
                              CGame holds its address: REFERENCES

"Owns" is neither of those, and this module will not claim it. Containment is
lifetime responsibility — a contained subobject cannot outlive its container,
which the layout proves. A pointer proves only that an address is stored;
whether the pointing class allocates or frees the target is a question about
code, and no member list can answer it.
"""
import collections

from ..bin import dwarf1
from ..core import provenance, uri

CONTAINS = "contains"       # by value: the subobject lives inside the owner
REFERENCES = "references"   # by pointer: the owner stores an address
ARRAY_OF = "array of"       # a member whose type is an array (element unresolved)


class Relation(object):
    """One member: who holds what, at what offset, in what way."""

    __slots__ = ("holder", "member", "target", "kind", "offset", "modifiers")

    def __init__(self, holder, member, target, kind, offset, modifiers=()):
        self.holder = holder
        self.member = member
        self.target = target
        self.kind = kind
        self.offset = offset
        self.modifiers = tuple(modifiers)

    @property
    def lifetime_bound(self):
        """Does holding this prove the target cannot outlive the holder?

        Only containment proves it. A stored pointer proves nothing about
        lifetime, which is exactly why this is a property and not the default.
        """
        return self.kind == CONTAINS

    def as_dict(self):
        return collections.OrderedDict([
            ("holder", self.holder), ("member", self.member),
            ("target", self.target), ("kind", self.kind),
            ("offset", self.offset),
            ("modifiers", [dwarf1.MOD_NAMES.get(m, str(m))
                           for m in self.modifiers]),
            ("lifetime_bound", self.lifetime_bound),
        ])

    def __repr__(self):
        return "Relation(%s.%s %s %s)" % (self.holder, self.member, self.kind,
                                          self.target)


class Ownership(object):
    """Every holder/target relation one image declares."""

    def __init__(self, relations=(), build=""):
        self.build = build
        self.relations = list(relations)
        self._by_holder = collections.defaultdict(list)
        self._by_target = collections.defaultdict(list)
        for r in self.relations:
            self._by_holder[r.holder].append(r)
            self._by_target[r.target].append(r)

    def holds(self, cls):
        """What `cls` holds."""
        return list(self._by_holder.get(cls, ()))

    def held_by(self, cls):
        """Who holds `cls`. The question the planner could not answer."""
        return list(self._by_target.get(cls, ()))

    def containers_of(self, cls):
        return [r for r in self.held_by(cls) if r.kind == CONTAINS]

    def referrers_of(self, cls):
        return [r for r in self.held_by(cls) if r.kind == REFERENCES]

    def chain_to(self, cls, _seen=None):
        """Containment chain upward: cls, its container, its container's…

        Follows CONTAINS only. A pointer is not a step in a lifetime chain, so
        following one here would fabricate an ownership hierarchy the evidence
        does not support.
        """
        _seen = _seen or set()
        if cls in _seen:
            return [cls]
        _seen.add(cls)
        outer = self.containers_of(cls)
        if len(outer) != 1:
            return [cls]                 # none, or ambiguous: stop and say so
        return [cls] + self.chain_to(outer[0].holder, _seen)

    def claims(self):
        led = provenance.Ledger()
        builds = (self.build,) if self.build else ()
        n_c = sum(1 for r in self.relations if r.kind == CONTAINS)
        n_r = sum(1 for r in self.relations if r.kind == REFERENCES)
        led.add(provenance.Claim(
            "ownership.declared",
            "%d declared member relations: %d by value (the holder's lifetime "
            "bounds the target) and %d by pointer (an address only)"
            % (len(self.relations), n_c, n_r),
            provenance.OBS, builds,
            "member type attributes in .debug: AT_user_def_type is "
            "containment, AT_mod_u_d_type with a pointer modifier is a "
            "reference",
            "python -m srcsdk.tools.askws 'who holds CGameMode'",
            tier=provenance.DECLARED, about="src://hierarchy/ownership"))
        return led

    def as_dict(self):
        return collections.OrderedDict([
            ("build", self.build),
            ("relations", len(self.relations)),
            ("by_value", sum(1 for r in self.relations if r.kind == CONTAINS)),
            ("by_pointer", sum(1 for r in self.relations
                               if r.kind == REFERENCES)),
        ])

    def uri_for(self, cls):
        return uri.cls(cls)

    def __len__(self):
        return len(self.relations)

    def __repr__(self):
        return "Ownership(%d relations)" % len(self.relations)


def recover(elf, build=""):
    """Read every declared member relation out of an image's `.debug`."""
    try:
        blob = elf.section_bytes(".debug")
    except (KeyError, ValueError, AttributeError):
        blob = None
    if not blob:
        return Ownership([], build)

    kinds = {}                       # die offset → (tag, name)
    pending = []                     # (holder, member, offset, attrs)
    stack = []
    for die in dwarf1.dies(blob):
        while stack and stack[-1][1] is not None and die.offset >= stack[-1][1]:
            stack.pop()
        a = die.attrs
        if die.tag in dwarf1.AGGREGATES or die.tag == "array_type":
            kinds[die.offset] = (die.tag, a.get("name"))
            if die.tag in dwarf1.AGGREGATES:
                stack.append((a.get("name", ""), a.get("sibling")))
        elif die.tag == "member" and stack and stack[-1][0]:
            k = dwarf1.const_offset(a.get("location") or b"")
            if k is not None and a.get("name"):
                pending.append((stack[-1][0], a["name"], k, a))

    seen, rels = set(), []
    for holder, member, off, a in pending:
        target = kind = None
        mods = ()
        if "user_def_type" in a:
            t = kinds.get(a["user_def_type"])
            if t and t[0] == "array_type":
                # The element type lives in AT_subscr_data, which this reader
                # does not decode. Recording it as an array rather than
                # guessing the element keeps the relation honest.
                target, kind = "(array)", ARRAY_OF
            elif t and t[1]:
                target, kind = t[1], CONTAINS
        elif "mod_u_d_type" in a:
            mods, ref = dwarf1.modified_type(a["mod_u_d_type"])
            if mods is not None:
                t = kinds.get(ref)
                if t and t[1]:
                    target = t[1]
                    kind = (REFERENCES
                            if dwarf1.MOD_POINTER_TO in mods
                            or dwarf1.MOD_REFERENCE_TO in mods
                            else CONTAINS)
        if not target or not kind or target == "(array)":
            continue                 # fundamental types and unresolved: not a relation
        key = (holder, member, target, kind, off)
        if key in seen:
            continue                 # one entry per translation unit that saw it
        seen.add(key)
        rels.append(Relation(holder, member, target, kind, off, mods or ()))
    rels.sort(key=lambda r: (r.holder, r.offset, r.member))
    return Ownership(rels, build)

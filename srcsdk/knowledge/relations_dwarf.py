"""
srcsdk.knowledge.relations_dwarf — the compiler's own edges, promoted.

Every other relation producer reads something the SDK derived. This one reads
what **CodeWarrior wrote down while compiling the game**, which makes it the
strongest relationship source in the project: a `member_of` here is not an
inference from object layout, it is the compiler stating the member.

Five edge families, all first-party, none computed:

    type      defined_in    source-file    the compile unit that declared it
    function  defined_in    source-file    likewise
    global    defined_in    source-file    likewise
    field     member_of     type           TAG_member inside its aggregate
    type      part_of       type           TAG_inheritance — base class
    function  references    global         AT_referenced_variables (0x2300)

**The last one is the reason this module exists.** The project has an entire
apparatus for answering *"which globals does this function touch?"* by
inference — `lui`/`addiu` pair scanning, `$gp`-relative window analysis, five
correlator databases. CodeWarrior recorded the answer directly, in a vendor
attribute nobody had decoded, and on the August 5 prototype **4,925 of 4,925
references resolve to a variable DIE**. That is 100%, against a heuristic that
can never reach it.

So where this producer and a scanner disagree on the three builds carrying
`.debug`, **this one is right** — and where the scanner finds an edge this one
does not, the scanner has found something real that the compiler did not record
as a variable reference. Both outcomes are informative; neither is a tie.

Grading
-------
`OBS` throughout. A relation here is not "we measured this and it held" but
"the compiler emitted it", which is the strongest grade the provenance model
has and the reason DWARF outranks every structural recovery in this project.

What is *not* claimed
---------------------
A reference is a **use**, never ownership: `errorModule` is referenced by
`_rwErrorOpen`, `_rwErrorClose` and `RwErrorSet` alike, and reading the first
as its owner would be exactly the kind of invention the relationship layer
exists to prevent. Nothing here emits `owns`.

Nor does absence mean anything: a retail build carries no `.debug`, so this
producer reports `available() is False` rather than an empty edge set. **No
relations is not the same as no relationships**, and a consumer that cannot
tell those apart will read silence as fact.
"""
import collections

from ..bin import dwarf1
from ..core import provenance
from .model import Ref
from . import relations

#: Cap on DIEs walked in one pass. The August 5 section is 16 MB and 317,949
#: DIEs; a full walk is ~4 seconds, which is fine for a producer that runs on
#: demand and far too slow for one that runs while a user types. The Explorer
#: asks for relations about *one* subject, so the walk is cached per image.
_CACHE = {}
_CACHE_LIMIT = 4


def _index(blob, key):
    """Walk `.debug` once and keep the five edge families. Cached per image."""
    if key in _CACHE:
        return _CACHE[key]
    found = _walk(blob)
    if len(_CACHE) >= _CACHE_LIMIT:
        _CACHE.clear()
    _CACHE[key] = found
    return found


class _Index(object):
    __slots__ = ("declared", "emitters", "members", "member_types", "bases",
                 "refs", "enums", "names")

    def __init__(self):
        #: (kind, name) → the FIRST compile unit that emits it (stream order).
        #: Kept for callers that only need a unit that saw the entry; it is
        #: **not** a definition site — see `declaring_unit`.
        self.declared = {}
        #: (kind, name) → every compile unit that emits it
        self.emitters = collections.defaultdict(set)
        #: type name → [field name]
        self.members = collections.defaultdict(list)
        #: type name → [type name of each member that has a named type]
        #:
        #: **This is what makes serialization coverage automatic.** A codec
        #: declares one root type (`bgd` declares `GameDataHeader`); every
        #: type reachable from that root through its members is also carried
        #: by that format, and the compiler recorded the whole graph. Nobody
        #: has to list `TriggerData`, `LaneData` and the rest — they are
        #: reachable, so they are covered.
        self.member_types = collections.defaultdict(list)
        #: derived type name → [base type name]
        self.bases = collections.defaultdict(list)
        #: function name → [global name]
        self.refs = collections.defaultdict(list)
        #: enum name → [(value, enumerator)]
        self.enums = {}
        #: DIE offset → (tag, name), for resolving references
        self.names = {}

    def declaring_unit(self, key):
        """The unit that defines `key`, or None when the section cannot say.

        CodeWarrior's DWARF-1 repeats a class, struct, union or enum in every
        unit that includes its header, and many extern globals likewise, so
        the first emitter is whichever file came first — `main.cpp` for 412
        types on the Burnout 1 September 2001 prototype. Measured against the
        linker map (independent producer; lane B1 unit B1-X2, 2026-09-25):
        first emitter = the class's method object for 1 of 136 Burnout 1
        classes and 52 of 229 Burnout 2 classes; a unit that is the *only*
        emitter agrees with the map for 409 of 410 Burnout 1 globals and 49
        of 49 Burnout 2 single-unit classes. Functions are one per unit.
        """
        units = self.emitters.get(key)
        if units and len(units) == 1:
            return next(iter(units))
        return None

    def reachable_types(self, root, limit=4000):
        """Every type reachable from `root` through member types and bases.

        Breadth-first, cycle-safe. A self-referential structure — a linked
        list node holding a pointer to itself — is extremely common in this
        engine and would hang a naive walk.

        Includes `root` itself. Returns a set of type names.
        """
        seen = {root}
        queue = collections.deque([root])
        while queue and len(seen) < limit:
            current = queue.popleft()
            for nxt in (list(self.member_types.get(current, ()))
                        + list(self.bases.get(current, ()))):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
        return seen


def _first_pass(blob):
    """DIE offset → (tag, name).

    A separate pass because a reference points *forward* as often as back --
    `AT_referenced_variables` on an early function names a global declared
    later in the section, so resolving during a single walk would silently
    drop those and report a smaller, plausible-looking edge set.
    """
    names = {}
    for die in dwarf1.dies(blob):
        if die.tag in ("global_variable", "local_variable", "class_type",
                       "structure_type", "union_type", "enumeration_type",
                       "global_subroutine", "subroutine"):
            name = die.attrs.get("name")
            if name:
                names[die.offset] = (die.tag, name)
    return names


def _walk(blob):
    return _second_pass(blob, _first_pass(blob))


def _member_type(attrs, names):
    """The named type of one member, or None for a fundamental one.

    Three encodings, all first-party and all in the same DIE:

      `user_def_type`   a direct reference to the type's DIE
      `mod_u_d_type`    modifiers (`pointer to`, `const`) then that reference
      `fund_type`       `int`, `float` — no named type, so None

    A pointer counts. `CGameData *mpNext` is still a structural dependency of
    `CGameData`, and a serialization walk that skipped pointers would miss
    every list, tree and back-reference in the engine — which is most of it.
    """
    ref = attrs.get("user_def_type")
    if ref is None:
        block = attrs.get("mod_u_d_type")
        if block:
            _mods, ref = dwarf1.modified_type(block)
    if ref is None:
        return None
    found = names.get(ref)
    return found[1] if found else None


def _second_pass(blob, names):
    index = _Index()
    index.names = names
    cu = ""
    stack = []

    for die in dwarf1.dies(blob):
        while stack and stack[-1][1] is not None and die.offset >= stack[-1][1]:
            stack.pop()
        attrs = die.attrs
        name = attrs.get("name")

        if die.tag == "compile_unit":
            cu = name or ""
            continue

        if die.tag in ("class_type", "structure_type", "union_type"):
            if name:
                index.declared.setdefault(("type", name), cu)
                index.emitters[("type", name)].add(cu)
            stack.append((name, attrs.get("sibling")))
            continue

        if die.tag == "enumeration_type":
            if name:
                index.declared.setdefault(("type", name), cu)
                index.emitters[("type", name)].add(cu)
                body = attrs.get("element_list")
                if body and name not in index.enums:
                    decoded = dwarf1.element_list(body)
                    if decoded:
                        index.enums[name] = decoded
            continue

        if die.tag == "member":
            owner = stack[-1][0] if stack else None
            if owner and name:
                # **A class is re-declared in every translation unit that
                # includes its header**, so a naive append records `CHotspot`
                # as having 288 members when it has 6. The first count is not
                # merely inflated, it is meaningless — and it read as a
                # plausible 214,540 `member_of` relations until a field list
                # was printed and showed the same three names 48 times.
                if name not in index.members[owner]:
                    index.members[owner].append(name)
                typed = _member_type(attrs, names)
                if typed and typed not in index.member_types[owner]:
                    index.member_types[owner].append(typed)
            continue

        if die.tag == "inheritance":
            owner = stack[-1][0] if stack else None
            base = names.get(attrs.get("user_def_type"))
            if owner and base:
                if base[1] not in index.bases[owner]:
                    index.bases[owner].append(base[1])
            continue

        if die.tag in ("global_subroutine", "subroutine"):
            if name:
                index.declared.setdefault(("function", name), cu)
                index.emitters[("function", name)].add(cu)
                body = attrs.get("referenced_variables")
                if body:
                    seen = index.refs[name]
                    for off in dwarf1.referenced_variables(body):
                        target = names.get(off)
                        if target and target[1] not in seen:
                            seen.append(target[1])
            continue

        if die.tag == "global_variable":
            if name:
                index.declared.setdefault(("global", name), cu)
                index.emitters[("global", name)].add(cu)
            continue

    return index


def _debug_of(executable):
    try:
        return executable.section_bytes(".debug")
    except Exception:                                       # noqa: BLE001
        return None


@relations.register
class DwarfRelations(relations.Producer):
    """Declarations, membership, inheritance and variable references."""

    name = "dwarf"
    #: Above every structural producer. The compiler outranks a recovery.
    priority = 95

    def __init__(self, ctx=None):
        relations.Producer.__init__(self, ctx)
        self._blob = None
        self._key = ""

    def available(self):
        ctx = self.ctx
        if ctx is None or getattr(ctx, "executable", None) is None:
            return False
        exe = ctx.executable
        blob = _debug_of(exe)
        if not blob:
            return False
        self._blob = blob
        self._key = getattr(exe, "path", "") or str(id(exe))
        return True

    def relations(self):
        if self._blob is None and not self.available():
            return
        index = _index(self._blob, self._key)

        for (kind, name) in index.declared:
            # Only a unit that alone emits the entry is a definition site;
            # the first of many includers is not (see `declaring_unit`).
            cu = index.declaring_unit((kind, name))
            if not cu:
                continue
            yield relations.Relation(
                Ref(kind, name), "defined_in", Ref("source-file", cu),
                origin=self.name, grade=provenance.OBS,
                note="declared in this translation unit")

        for owner, fields in index.members.items():
            for field in fields:
                yield relations.Relation(
                    Ref("field", "%s::%s" % (owner, field)), "member_of",
                    Ref("type", owner),
                    origin=self.name, grade=provenance.OBS,
                    note="TAG_member")

        for derived, bases in index.bases.items():
            for base in bases:
                yield relations.Relation(
                    Ref("type", derived), "part_of", Ref("type", base),
                    origin=self.name, grade=provenance.OBS,
                    note="TAG_inheritance -- %s derives from %s"
                         % (derived, base))

        for function, globals_ in index.refs.items():
            for target in globals_:
                yield relations.Relation(
                    Ref("function", function), "references",
                    Ref("global", target),
                    origin=self.name, grade=provenance.OBS,
                    note="AT_referenced_variables -- the compiler recorded "
                         "this use; it is not inferred from instructions")


def enums_of(executable):
    """Every enumeration the image declares, as `{name: [(value, name)]}`.

    A convenience over the same walk, so a caller wanting enum bodies does not
    pay for a second pass.
    """
    blob = _debug_of(executable)
    if not blob:
        return {}
    key = getattr(executable, "path", "") or str(id(executable))
    return dict(_index(blob, key).enums)


def index_of(executable):
    """The whole walked index, or None when the image carries no `.debug`."""
    blob = _debug_of(executable)
    if not blob:
        return None
    key = getattr(executable, "path", "") or str(id(executable))
    return _index(blob, key)

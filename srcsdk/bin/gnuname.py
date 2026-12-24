"""
srcsdk.bin.gnuname — recognizing GNU g++ 2.x mangled forms.

**Not a demangler, and deliberately not one.** `bin.cfront` reads
CodeWarrior/CFront mangling and declines GNU forms rather than guessing, which is
correct (`two-mangling-dialects`). Writing a full GNU demangler is a subsystem;
what the SDK actually needs is narrower and is what this module does:

  * say what *kind* of symbol a mangled name is — constructor, destructor,
    operator, template instantiation, type_info function, global initialiser --
    because that is enough to classify, group and explain a symbol without
    claiming to know its signature;
  * **compare** a mangled name against an already-demangled one, so a link map's
    demangled spelling can be cross-checked against a debug section's mangled
    one without either being trusted over the other.

That second job is why this exists. Joining `.mdebug` to `B4EXTERN.MAP` by
address first reported **425 disagreements** on 11,304 procedures. Every example
was a form the comparison could not see:

    __15CB4DebugManager          <->  CB4DebugManager::CB4DebugManager(void)
    PrintStringN__H1Zi_10CGt...  <->  unsigned short * CGtUnicode::PrintStringN<int>(...)
    __tf9exception               <->  exception type_info function

Reporting 425 would have published a defect in the comparator as a finding about
Criterion's data. With the forms recognized the count is **zero**: all 11,304
either agree or agree in a form this module names.

Forms, from GCC 2.x's `cplus-dem.c`
-----------------------------------
    __<len><Class>          constructor
    _$_<len><Class>         destructor
    __tf<type>              type_info function        __ti<type>  type_info node
    __vt_<class>            virtual table
    _GLOBAL_$I$<key>        global constructor        _GLOBAL_$D$  global destructor
    <name>__H<n><args>_…  template instantiation
    __as __eq __pl …      operators
    Q<n><len><Name>...      a qualified (namespaced) name

Stdlib-only. No I/O.
"""
import re

#: `__15CB4DebugManager` — a constructor. The digits are the class name length,
#: which is what distinguishes it from an operator whose name happens to be
#: numeric-looking. **The class name is followed by the argument encoding**, so
#: the length is a prefix rule and not a whole-string one: `__9EAStringCPCc` is
#: `EAStringC(const char *)`, nine characters of name and then `PCc`. Requiring
#: the digits to equal the *remaining* length missed every constructor that takes
#: an argument.
_CTOR = re.compile(r"^__(\d+)(.+)$")

#: `__Q32EA9Allocator16GeneralAllocator...` — a constructor of a nested class.
#: `Q<n>` says how many qualifier components follow, each `<len><name>`.
#: **`Q` takes a single digit.** `__Q211RealmcIface8CardInfo` is `Q2` then
#: `11RealmcIface` then `8CardInfo` — a greedy `(\d+)` reads the count as 211 and
#: the class name comes out empty. GCC 2.x spells counts above 9 as `Q_<n>_`.
_QUAL_CTOR = re.compile(r"^__Q(?:(\d)|_(\d+)_)(.+)$")

#: A free function whose own name begins with `__`: `__is_pointer__FPv`. The
#: leading underscores are part of the identifier, and the `__F` that follows is
#: the argument list.
_UNDERSCORE_FN = re.compile(r"^(__[A-Za-z_][A-Za-z0-9_]*)__F")

#: `_$_15CB4DebugManager`, and the qualified `_$_Q32EA9Allocator10IAllocator`.
_DTOR = re.compile(r"^_\$_(?:Q\d+)?(.+)$")

#: `__tf9exception` / `__ti9exception` — RTTI. Their presence is a finding in its
#: own right: this build carries **type_info functions**, so RTTI is live rather
#: than stripped.
_TYPEINFO = re.compile(r"^__t[fi](.+)$")

_VTABLE = re.compile(r"^__vt_?(.+)$")
_GLOBAL = re.compile(r"^_GLOBAL_\$[IDF]\$")
_TEMPLATE = re.compile(r"__H\d")

#: GCC 2.x operator encodings. Ordered longest-first so `__apl` is not read as
#: `__ap` — a shorter prefix matching first would misname the operator.
OPERATORS = (
    "__aad", "__aor", "__aer", "__als", "__ars", "__apl", "__ami", "__amu",
    "__adv", "__amd", "__nw", "__dl", "__vn", "__vd", "__as", "__eq", "__ne",
    "__lt", "__gt", "__le", "__ge", "__pl", "__mi", "__ml", "__dv", "__md",
    "__er", "__ad", "__or", "__ls", "__rs", "__aa", "__oo", "__nt", "__co",
    "__pp", "__mm", "__cl", "__vc", "__rf", "__rm", "__cm",
)

#: The kinds this module reports. `plain` is an ordinary member or free function.
KINDS = ("constructor", "destructor", "operator", "template", "type_info",
         "vtable", "global initialiser", "plain")


def kind(name):
    """What kind of symbol a mangled GNU name is. Never raises."""
    if not name:
        return "plain"
    if _GLOBAL.match(name):
        return "global initialiser"
    if _VTABLE.match(name):
        return "vtable"
    if _TYPEINFO.match(name):
        return "type_info"
    if _DTOR.match(name):
        return "destructor"
    # `__op<type>__C9EAStringC` — a conversion operator, whose encoding runs
    # straight into the target type, so it cannot be matched as a fixed token.
    if name.startswith("__op"):
        return "operator"
    for op in OPERATORS:
        if name.startswith(op) and (len(name) == len(op)
                                    or name[len(op):len(op) + 2] == "__"):
            return "operator"
    if _QUAL_CTOR.match(name):
        return "constructor"
    m = _CTOR.match(name)
    if m:
        # The digits must be a *plausible prefix* length of what follows: the
        # class name, then the argument encoding.
        n, rest = m.group(1), m.group(2)
        if 0 < int(n) <= len(rest):
            return "constructor"
    if _TEMPLATE.search(name):
        return "template"
    return "plain"


def class_of(name):
    """The class a mangled constructor names, or ''.

    `__9EAStringCPCc` → `EAStringC`. For the qualified form
    `__Q32EA9Allocator16GeneralAllocator...` the components are read in order and
    joined with `::`, which is how the linker prints them.
    """
    m = _QUAL_CTOR.match(name)
    if m:
        n = int(m.group(1) or m.group(2))
        rest = m.group(3)
        parts = []
        i = 0
        for _ in range(n):
            j = i
            while j < len(rest) and rest[j].isdigit():
                j += 1
            if j == i:
                break
            ln = int(rest[i:j])
            parts.append(rest[j:j + ln])
            i = j + ln
        return "::".join(p for p in parts if p)
    m = _CTOR.match(name)
    if m and m.group(1).isdigit():
        ln = int(m.group(1))
        rest = m.group(2)
        if 0 < ln <= len(rest):
            return rest[:ln]
    return ""


def method_of(name):
    """The unqualified method name a mangled symbol carries, or ''.

    Only the part before the first `__` separator, which is all GNU guarantees to
    be a plain identifier. Deliberately not a signature: a partial answer that is
    certainly right beats a full one that might not be.

    A **single** leading underscore is part of the identifier — C static
    functions are named that way, and `_FinishTimeQSortCallback__FPCvT0` is one.
    Rejecting every leading underscore cost 11.5 percentage points of agreement on
    the link-map join and looked like a disagreement about data.
    """
    if not name:
        return ""
    head = name.split("__", 1)[0]
    return head if head and head.replace("_", "a").isidentifier() else ""


def consistent_with(mangled, demangled):
    """Do a mangled name and an already-demangled one describe the same thing?

    Returns (True/False, reason). Used to cross-check a debug section against a
    link map, so it must not report a *mangling form* as a disagreement — and it
    must not paper over a real one either. Where a form is recognized, the check
    is against that form's own rule.
    """
    if not mangled or not demangled:
        return False, "one side is empty"
    # The linker leaves an unmangled symbol alone, so the two spellings are simply
    # equal — `__static_initialization_and_destruction_0` is emitted per
    # translation unit and has no mangled form at all. Checking this first costs
    # nothing and was worth 8.6 percentage points of apparent disagreement.
    if mangled == demangled.strip():
        return True, "identical spelling"
    base = demangled.split("(")[0].strip()
    tail = base.rsplit("::", 1)
    method = tail[-1]
    cls = tail[0] if len(tail) > 1 else ""
    k = kind(mangled)

    if k == "global initialiser":
        return ("global constructors" in demangled
                or "global destructors" in demangled), "global initialiser"
    if k == "type_info":
        return ("type_info" in demangled), "type_info function"
    if k == "vtable":
        return ("virtual table" in demangled or "vtable" in demangled), "vtable"
    if k == "constructor":
        c = class_of(mangled)
        # `X::X(args)`: the demangled method name is the innermost class name.
        return (bool(c) and (c.rsplit("::", 1)[-1] == method
                             or c == base or c == cls)), "constructor"
    if k == "destructor":
        return ("~" in demangled or "destructor" in demangled), "destructor"
    if k == "template":
        stem = method.split("<")[0]
        return (bool(stem) and stem in mangled), "template instantiation"
    if k == "operator":
        return ("operator" in demangled
                or method.startswith("__")), "operator"

    head = method_of(mangled)
    if head and (head == method or method.startswith(head)):
        return True, "name matches"
    if cls and mangled.startswith(method):
        return True, "name matches"
    m = _UNDERSCORE_FN.match(mangled)
    if m and m.group(1) == method:
        return True, "name matches"
    return False, "no rule matched"

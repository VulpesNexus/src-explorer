"""
srcsdk.bin.cfront — CFront/CodeWarrior symbol demangling.

Burnout 2's PS2 builds were compiled by Metrowerks CodeWarrior, which emits
CFront-style mangling: `Update__9CFrontEndFv` is `CFrontEnd::Update(void)`, and
`__vt__9CFrontEnd` is that class's vtable. Recovering the *method name* — not
just the owning class — is what makes a vtable readable as an interface rather
than a list of addresses, which is why this returns both.

The grammar handled here, and nothing else:

    <method>__<len><Class>F<args>     ordinary member function
    <method>__<len><Class>            member with no argument list encoded
    <method>__Q<n><len><Name>...F...  nested class (A::B::method)
    <method>__F<args>                 free function — class is ''
    __vt__<len><Class>                vtable
    __vt__Q<n>...                     nested class vtable
    __<op>__<len><Class>F<args>       operator; method name kept verbatim

Anything unrecognised returns a Symbol with cls='' and method=the raw name.
Guessing is worse than declining: a wrong owner silently reparents a function in
every view built on top of this.

NOTE: `Software/graph/ingest_exec.py:101` carries an older class-only copy of
this logic. It predates the SDK owning the executable layer. The two agree on
class extraction (tested in tests/test_cfront.py); the graph should migrate to
this module rather than the two drifting apart.

Stdlib-only. No I/O at import time.
"""
import collections

Symbol = collections.namedtuple("Symbol", "raw method cls is_vtable")

_VT = "__vt__"


def _read_len_name(s, i):
    """Read `<len><name>` at s[i:]. Returns (name, next_i) or (None, i)."""
    j = i
    while j < len(s) and s[j].isdigit():
        j += 1
    if j == i:
        return None, i
    n = int(s[i:j])
    name = s[j:j + n]
    if len(name) != n or not name:
        return None, i
    return name, j + n


def _read_qualified(s, i):
    """Read a `Q<depth><len><name>...` nested-class form at s[i:]."""
    if i >= len(s) or s[i] != "Q":
        return None, i
    k = i + 1
    if k >= len(s) or not s[k].isdigit():
        return None, i
    depth = int(s[k])
    k += 1
    parts = []
    for _ in range(depth):
        name, k2 = _read_len_name(s, k)
        if name is None:
            return None, i
        parts.append(name)
        k = k2
    return "::".join(parts), k


def _class_at(s, i):
    """A class name in either the plain or nested form, at s[i:]."""
    if i < len(s) and s[i] == "Q":
        return _read_qualified(s, i)
    return _read_len_name(s, i)


def demangle(name):
    """Split a mangled symbol into method + owning class.

    Returns a Symbol. `cls` is '' for free functions and unrecognised forms;
    `method` is always populated (falling back to the raw symbol).
    """
    if not name:
        return Symbol(name, name, "", False)

    # -- vtables
    if name.startswith(_VT):
        cls, end = _class_at(name, len(_VT))
        if cls is not None and end == len(name):
            return Symbol(name, "__vt__", cls, True)
        return Symbol(name, name, "", True)

    # -- find the separator that is followed by a class or an 'F'
    i = name.find("__", 1)
    while i != -1:
        rest_at = i + 2
        method = name[:i]
        if rest_at < len(name):
            ch = name[rest_at]
            if ch == "F":                       # free function
                return Symbol(name, method, "", False)
            if ch.isdigit() or ch == "Q":
                cls, end = _class_at(name, rest_at)
                if cls is not None:
                    # A real member is followed by end-of-symbol or an argument
                    # list 'F', optionally preceded by cv-qualifiers: a const
                    # member mangles as `Get__5CLaneCFv`, so the 'C' sits
                    # between the class name and the 'F'.
                    tail = name[end:]
                    while tail[:1] in ("C", "V"):
                        tail = tail[1:]
                    if not tail or tail[:1] == "F":
                        return Symbol(name, method or name[:i], cls, False)
        i = name.find("__", i + 1)

    return Symbol(name, name, "", False)


def owner(name):
    """Owning class of a mangled symbol, or '' — the common case."""
    return demangle(name).cls


def is_vtable(name):
    return bool(name) and name.startswith(_VT)


def vtable_symbol(class_name):
    """The vtable symbol a class would have. Inverse of `demangle` for vtables.

    Only the plain (non-nested) form; nested classes are not round-tripped
    because their depth is not recoverable from the joined name alone.
    """
    if "::" in class_name:
        raise ValueError("cannot re-mangle a nested class name: %r" % class_name)
    return "%s%d%s" % (_VT, len(class_name), class_name)

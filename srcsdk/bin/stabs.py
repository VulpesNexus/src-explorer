"""
srcsdk.bin.stabs — the STABS type grammar, as GNU C++ 2.x emits it.

`.mdebug` does not hold MIPS/SGI native type information. It holds **STABS
strings encapsulated in ECOFF** — `bin.mdebug` proves it, because every file's
symbol range opens with the literal `@stabs` marker binutils documents. So the
type information is text, and this module is the reader for that text.

Searched before written
-----------------------
The format is documented, and the documentation was read first:

* *The "stabs" representation of debugging information*, Menapace, Kingdon and
  MacKenzie (Cygnus/FSF) — the grammar, the type descriptors, the C++
  extensions. `sourceware.org/gdb/onlinedocs/stabs.pdf`.
* GNU `gdb/stabsread.c` — the reference consumer, and where the awkward cases
  are written down rather than specified.
* `chaoticgd/ccc` (MIT) — an independent PS2-focused implementation of exactly
  this problem. Consulted as a **witness**, not copied and not depended on;
  `COMMUNITY_EVIDENCE_REGISTER.md` records what it agreed with.

Nothing here was reverse engineered that the documentation already states. What
*was* measured is which subset of the grammar this producer emits, and that is
recorded in `ASSUMPTION_REGISTER.md`.

The grammar, in one place
------------------------
A stab is `name:descriptor<type>`. The letters after the colon say what kind of
thing is declared:

    t   typedef                  T   struct/union/enum tag
    Tt  tag that is also a typedef — what GNU emits for a C++ class
    F   global function          f   file-static function
    G   global variable          S   file-static variable
    V   function-static          r   register variable
    p   parameter                P   register parameter
    c   constant                 (none) local variable

Then a **type reference**: a bare id, or `<id>=<definition>` which both defines
and names the id. Definitions nest, which is why this is a recursive-descent
reader and not a regular expression:

    <n>                        alias for id n
    r<type>;<lo>;<hi>;         range — how integers are declared
    *<type>   &<type>          pointer, C++ reference
    f<type>                    function returning
    ar<index>;<lo>;<hi>;<el>   array
    s<size>...   u<size>...    struct, union
    e<name>:<v>,...;           enum
    x<s|u|e><name>:            cross-reference to a tag not yet defined
    @s<bits>;<type>            GNU's explicit bit width
    #<class>,<ret>,<args>;     C++ method type

Struct members are `name:<type>,<bit offset>,<bit size>;`. **Bit offsets, not
byte offsets** — which is exactly why STABS beats a C header for this project:
it states what the compiler actually laid out, padding included, in bits, so
bitfields are exact and nothing has to be inferred from a `sizeof`.

C++ adds base classes (`!<count>,<spec>;`), access-qualified members (`/0`
private, `/1` protected, `/2` public), method blocks (`name::...`), and virtual
table indices. Layout-bearing constructs are parsed; the rest is **preserved
verbatim in `tail`, never discarded**, so a later reader can do better without
re-reading the executable.

**A stab string may be continued.** One that ends in a backslash goes on in the
next stab of the same translation unit: the backslash is dropped and the two
strings are one declaration (the stabs manual's "continuation"; GDB's
`mdebugread.c` joins them before parsing). `join_continuations()` does that for
a list of strings, and `bin.mdebug` does it when it hands out a file's stabs.
Until 2026-09-26 nothing in the SDK joined them, so a continued class or enum
kept only its first fragment and the rest was parsed as a junk stab of its own:
on Dominator's `.mdebug` (2007-01-31) 80 of 27,576 type definitions are
continued (`TaskState` kept 38 of its 124 enumerators), and on Revenge's
(2005-07-14) 1,992 strings continue, which is why 274 type ids defined in a
class's later fragments never reached an id index (SRC-RTC-SDKFIX lane A; the
REV2-J2 join had recovered them from raw text).

Stdlib-only.
"""
import collections

#: What the letters after the colon mean, in this project's vocabulary.
DESCRIPTORS = {
    "t": "typedef",
    "T": "tag",
    "Tt": "tag typedef",
    "F": "function",
    "f": "static function",
    "G": "global",
    "S": "static",
    "V": "function static",
    "r": "register variable",
    "p": "parameter",
    "P": "register parameter",
    "a": "reference parameter",
    "v": "reference variable",
    "c": "constant",
    "":  "local",
}

#: C++ member access, from the `/N` prefix on a member name.
ACCESS = {"0": "private", "1": "protected", "2": "public"}

#: C++ virtualness, from the character after a method's visibility.
VIRTUALNESS = {".": "normal", "?": "static", "*": "virtual"}


class StabsError(Exception):
    """A stab string that does not parse. Carries the offending text."""


Member = collections.namedtuple("Member", "name type bit_offset bit_size access")

Enumerator = collections.namedtuple("Enumerator", "name value")

#: `vindex` / `vcontext` exist only for a virtual method, whose record ends
#: `*<index>;<context type>;`: `vindex` is the slot the image's own vtable
#: gives the method (on the GNU 2.x PS2 producer slot 0 is the header, so
#: the first virtual is 1) and `vcontext` the type that introduced the
#: virtual, as an id or an inline `Type`. Both were read and discarded until
#: 2026-09-25; on Revenge's `.mdebug` 4,149 of 4,149 named slots of the
#: image's symbol-table vtables sit at the declared index, and the index equals
#: the slot mined from the executable's `_vt$` data for 1,107 of 1,107
#: Dominator and 1,266 of 1,266 Revenge joinable methods. The index is kept as
#: written with the sign bit removed (GDB adds 2 to form its `voffset`; this
#: does not). None otherwise, and a caller that builds a `Method` with five
#: fields still can.
Method = collections.namedtuple("Method", "name mangled type access virtual vindex vcontext",
                                defaults=(None, None))

Base = collections.namedtuple("Base", "type virtual access bit_offset")

Field = collections.namedtuple("Field", "name descriptor kind type value tail")


class Type(object):
    """One STABS type definition.

    `kind` is the leading descriptor normalized to a word: `struct`, `union`,
    `enum`, `range`, `pointer`, `reference`, `function`, `array`, `alias`,
    `cross-reference`, `method`, `unknown`.

    Deliberately a plain record rather than a class hierarchy. A type read out of
    a debug section is data, and the SDK's rule is that decoded evidence is
    inspectable and serializable before it is clever.
    """

    __slots__ = ("kind", "id", "name", "size", "members", "methods", "bases",
                 "target", "low", "high", "count", "tail")

    def __init__(self, kind, **kw):
        self.kind = kind
        for s in self.__slots__:
            if s != "kind":
                setattr(self, s, kw.get(s))
        for s in ("members", "methods", "bases"):
            if getattr(self, s) is None:
                setattr(self, s, [])

    def is_aggregate(self):
        return self.kind in ("struct", "union")

    def bitfields(self):
        """Members that are not byte-aligned, i.e. genuine bitfields."""
        return [m for m in self.members
                if m.bit_offset is not None and m.bit_offset % 8]

    def accounted(self):
        """(bytes covered by members, stated sizeof), or None.

        The same bookkeeping the SDK applies to files. A layout whose members do
        not reach its stated `sizeof` has either trailing padding — fine, and
        worth seeing — or a member this reader dropped, which is not fine. Being
        able to tell those apart is the point.
        """
        if self.size is None or not self.members:
            return None
        top = 0
        for m in self.members:
            if m.bit_offset is None:
                continue
            top = max(top, m.bit_offset + (m.bit_size or 0))
        return ((top + 7) // 8, self.size)

    def __repr__(self):
        bits = [self.kind]
        if self.name:
            bits.append(repr(self.name))
        if self.id is not None:
            bits.append("id=%s" % (self.id,))
        if self.size is not None:
            bits.append("sizeof=%d" % self.size)
        if self.members:
            bits.append("%d members" % len(self.members))
        if self.methods:
            bits.append("%d methods" % len(self.methods))
        if self.bases:
            bits.append("%d bases" % len(self.bases))
        if self.target is not None and not self.members:
            bits.append("-> %s" % (self.target,))
        return "Type(%s)" % ", ".join(bits)


def _split_name(text):
    """`name:rest` → (name, rest), tolerating `::` inside a qualified name.

    Splitting on the first colon is wrong: `Outer::Inner:T99=s4...` would lose
    its tag. Splitting on the last is wrong too, because definitions are full of
    colons. Skip `::` pairs and stop at the first lone colon — which is what gdb
    does, and for the same reason.
    """
    i = 0
    n = len(text)
    while i < n:
        if text[i] == ":":
            if i + 1 < n and text[i + 1] == ":":
                i += 2
                continue
            return text[:i], text[i + 1:]
        i += 1
    return text, None


class _Reader(object):
    """Recursive descent over one stab string.

    Hand-written rather than a regular expression because the grammar nests: a
    member's type may itself be a struct definition, and the `;` that ends a
    member also ends things inside it.
    """

    def __init__(self, text):
        self.s = text
        self.i = 0

    # -- primitives ---------------------------------------------------------
    def eof(self):
        return self.i >= len(self.s)

    def peek(self, k=0):
        j = self.i + k
        return self.s[j] if j < len(self.s) else ""

    def take(self):
        c = self.peek()
        self.i += 1
        return c

    def expect(self, c):
        if self.peek() != c:
            raise StabsError("expected %r at offset %d of %r"
                             % (c, self.i, self.s))
        self.i += 1

    def rest(self):
        return self.s[self.i:]

    def number(self):
        """A possibly-negative decimal, or None."""
        j = self.i
        if self.peek() in "+-":
            self.i += 1
        k = self.i
        while self.peek().isdigit():
            self.i += 1
        if self.i == k:
            self.i = j
            return None
        return int(self.s[j:self.i])

    def until(self, stops):
        j = self.i
        while not self.eof() and self.peek() not in stops:
            self.i += 1
        return self.s[j:self.i]

    # -- type references ----------------------------------------------------
    def type_ref(self):
        """`<n>`, `<n>=<def>`, `(f,n)`, or `(f,n)=<def>`.

        Returns (id, Type or None). The Type is present only where the reference
        also defines the id.

        `(file,number)` is the GNU extension for an id qualified by include file.
        This producer emits bare numbers per translation unit, but the
        parenthesized form is accepted, because refusing it would fail silently
        on the first build that uses it.
        """
        if self.peek() == "(":
            self.take()
            a = self.number()
            self.expect(",")
            b = self.number()
            self.expect(")")
            tid = (a, b)
        else:
            tid = self.number()
            if tid is None:
                return None, None
        if self.peek() == "=":
            self.take()
            return tid, self.definition(tid)
        return tid, None

    def definition(self, tid=None):
        """A type definition: what follows `=`."""
        size = None
        # `@s<bits>;` states a size and `@a<n>;` an alignment, ahead of the real
        # definition. `bool:t21=@s8;-16;` is the commonest instance in this build.
        while self.peek() == "@":
            self.take()
            k = self.take()
            n = self.number()
            if k == "s" and n is not None:
                size = n // 8
            if self.peek() == ";":
                self.take()

        c = self.peek()
        if c == "":
            return Type("unknown", id=tid, size=size, tail="")

        if c.isdigit() or c in "-(":
            ref, inner = self.type_ref()
            if inner is not None:
                if size is not None and inner.size is None:
                    inner.size = size
                return inner
            return Type("alias", id=tid, target=ref, size=size)

        self.take()
        if c == "r":
            base, _ = self.type_ref()
            self.expect(";")
            lo = self.until(";")
            self.expect(";")
            hi = self.until(";")
            if self.peek() == ";":
                self.take()
            return Type("range", id=tid, target=base, low=lo, high=hi, size=size)
        if c in "*&":
            tgt, inner = self.type_ref()
            return Type("pointer" if c == "*" else "reference", id=tid,
                        target=inner if inner is not None else tgt,
                        size=4 if size is None else size)
        if c == "f":
            ret, inner = self.type_ref()
            return Type("function", id=tid,
                        target=inner if inner is not None else ret, size=size)
        if c == "a":
            return self._array(tid, size)
        if c in "su":
            return self._aggregate("struct" if c == "s" else "union", tid, size)
        if c == "e":
            return self._enum(tid, size)
        if c == "x":
            k = self.take()
            # Namespace colons inside template arguments belong to the name.
            # At depth zero, a colon terminates this cross-reference even when
            # the enclosing method contributes another colon immediately after.
            start, depth = self.i, 0
            while not self.eof():
                char = self.peek()
                if char == ":" and depth == 0:
                    break
                if char == "<":
                    depth += 1
                elif char == ">" and depth:
                    depth -= 1
                self.take()
            if depth or self.peek() != ":":
                # parse() retains the complete body rather than silently
                # treating the rest of a malformed record as a valid name.
                raise StabsError("unterminated cross-reference")
            nm = self.s[start:self.i]
            self.take()
            return Type("cross-reference", id=tid, name=nm, size=size,
                        target={"s": "struct", "u": "union",
                                "e": "enum"}.get(k, k))
        if c == "#":
            return self._method_type(tid, size)
        # An unknown descriptor is a finding, not an error. Preserve it.
        self.i -= 1
        tail = self.rest()
        self.i = len(self.s)
        return Type("unknown", id=tid, size=size, tail=tail)

    # -- composites ---------------------------------------------------------
    def _array(self, tid, size):
        """`ar<index type>;<low>;<high>;<element>` — the `a` is consumed."""
        if self.peek() == "r":
            self.take()
        idx, _ = self.type_ref()
        if self.peek() == ";":
            self.take()
        lo = self.number()
        if self.peek() == ";":
            self.take()
        hi = self.number()
        if self.peek() == ";":
            self.take()
        el, inner = self.type_ref()
        count = None
        if lo is not None and hi is not None and hi >= lo:
            count = hi - lo + 1
        return Type("array", id=tid, size=size, low=lo, high=hi, count=count,
                    target=inner if inner is not None else el)

    def _enum(self, tid, size):
        """`e<name>:<value>,...;`

        Enumerators land in `members` as `Enumerator`, not `Member`. An
        enumerator has a value and no offset; a member has an offset and no
        value. Sharing one record type would mean punning a field, and a punned
        field is the thing this project spends most of its time undoing.
        """
        t = Type("enum", id=tid, size=size)
        while not self.eof() and self.peek() != ";":
            nm = self.until(":,;")
            if self.peek() != ":":
                break
            self.take()
            v = self.number()
            t.members.append(Enumerator(nm, v))
            if self.peek() == ",":
                self.take()
        if self.peek() == ";":
            self.take()
        return t

    def _aggregate(self, kind, tid, size):
        """`s<size>` or `u<size>` and everything after it."""
        n = self.number()
        t = Type(kind, id=tid, size=n if n is not None else size)

        if self.peek() == "!":                      # C++ base classes
            self.take()
            cnt = self.number() or 0
            if self.peek() == ",":
                self.take()
            for _ in range(cnt):
                virt = self.take()
                acc = self.take()
                off = self.number()
                if self.peek() == ",":
                    self.take()
                bt, binner = self.type_ref()
                t.bases.append(Base(binner if binner is not None else bt,
                                    virt == "1", ACCESS.get(acc, acc), off))
                if self.peek() == ";":
                    self.take()

        while not self.eof() and self.peek() != ";":
            if not self._member(t):
                break
        if self.peek() == ";":
            self.take()
        # `~%<type>;` names the type holding the virtual table pointer.
        if self.peek() == "~":
            self.take()
            if self.peek() == "%":
                self.take()
            self.type_ref()
            if self.peek() == ";":
                self.take()
        # **No tail is captured here on purpose.** An aggregate may be nested --
        # `segment:10915=u4name:2106,0,32;...` is a member whose type is an
        # anonymous union — and an earlier version grabbed `rest()` at this
        # point, which consumed the *enclosing* member's `,0,32;` and everything
        # after it. Five of Revenge's 87 RWA aggregates came back with zero
        # members and the whole struct in a tail. Where the cursor stops is the
        # honest signal; the caller records it.
        return t

    def _member(self, t):
        """One member, method block, or — returning False — something else.

        `start` is captured before anything is consumed, because the tail has to
        be what the reader *could not* read. Recording `rest()` after a failed
        scan records the empty string, which loses exactly the evidence the tail
        exists to keep.
        """
        start = self.i
        acc = None
        if self.peek() == "/":
            self.take()
            acc = ACCESS.get(self.take())
        nm = self.until(":")
        if self.peek() != ":":
            t.tail = self.s[start:]
            self.i = len(self.s)
            return False
        self.take()
        if self.peek() == ":":                      # `name::` — method block
            self.take()
            return self._methods(t, nm, acc)

        # **The C++ visibility marker follows the colon, not the name.** A
        # protected member is `meRaceCarType:/17797,89984,32;` — `/1` then type
        # 7797 — and reading `/` only ahead of the name meant the first
        # non-public member ended the struct. `CB4RaceCar` stopped at 41 members
        # of 11,424 bytes, and 214 of one file's 1,695 declarations carried an
        # unread tail for this one reason.
        if self.peek() == "/" and self.peek(1) in ACCESS:
            self.take()
            acc = ACCESS.get(self.take())

        tid, inner = self.type_ref()
        ty = inner if inner is not None else tid
        if self.peek() == ",":
            self.take()
            off = self.number()
            if self.peek() == ",":
                self.take()
            width = self.number()
            if self.peek() == ";":
                self.take()
            t.members.append(Member(nm, ty, off, width, acc))
            return True
        if self.peek() == ":":                      # a static data member
            self.take()
            phys = self.until(";")
            if self.peek() == ";":
                self.take()
            t.methods.append(Method(nm, phys, ty, acc, None))
            return True
        if self.peek() == ";":
            self.take()
            t.members.append(Member(nm, ty, None, None, acc))
            return True
        t.tail = self.s[start:]
        self.i = len(self.s)
        return False

    def _methods(self, t, nm, acc):
        """One method block, i.e. every overload of one name.

        The shape, measured against real strings rather than assumed:

            __as::64=##65=&61;:RC11ThreadParam;2A.;
            ThreadParam::66=##67=*61;:RC11ThreadParam;2A.68=##67;:;2A.;

        so an overload is `<type>:<physname>;<visibility><cv><virtualness>` and
        overloads run on until a bare `;` closes the block. **Three characters
        after the physname, not two** — the middle one is the const/volatile
        flag (`A` plain, `B` const, `C` volatile, `D` const volatile), and
        reading two put the parser one byte out of step, which is how a method
        block came back looking like a data member called `.1373=##1372;`.
        """
        while not self.eof():
            tid, inner = self.type_ref()
            if tid is None and inner is None:
                break
            if self.peek() != ":":
                break
            self.take()
            phys = self.until(";")
            if self.peek() == ";":
                self.take()
            vis = self.take()
            self.take()                             # const/volatile flag
            virt = self.take()
            vindex = vcontext = None
            if virt == "*":                         # virtual: index, then context
                vindex = self.number()
                if vindex is not None:              # GNU sets the sign bit; GDB's stabsread masks it too
                    vindex &= 0x7FFFFFFF
                if self.peek() == ";":
                    self.take()
                vtid, vinner = self.type_ref()
                vcontext = vinner if vinner is not None else vtid
                if self.peek() == ";":
                    self.take()
            t.methods.append(Method(nm, phys, inner if inner is not None else tid,
                                    ACCESS.get(vis, acc),
                                    VIRTUALNESS.get(virt, virt), vindex, vcontext))
            if self.peek() == ";":                  # the block ends here
                self.take()
                return True
        return True

    def _method_type(self, tid, size):
        """`#<class>,<return>,<args>;` or the short `#<return>;` form."""
        t = Type("method", id=tid, size=size)
        if self.peek() == "#":                      # `##<return>;`
            self.take()
            ret, inner = self.type_ref()
            t.target = inner if inner is not None else ret
            if self.peek() == ";":
                self.take()
            return t
        cls, cinner = self.type_ref()
        t.name = cinner.name if cinner is not None else None
        t.low = cls
        if self.peek() == ",":
            self.take()
        ret, inner = self.type_ref()
        t.target = inner if inner is not None else ret
        while self.peek() == ",":
            self.take()
            a, ainner = self.type_ref()
            t.members.append(Member(None, ainner if ainner is not None else a,
                                    None, None, None))
        if self.peek() == ";":
            self.take()
        return t


def parse(text):
    """One stab string → `Field`.

    Never raises for real input. A string this reader cannot follow comes back
    with `kind='unparsed'` and the whole text in `tail`, because a stab the SDK
    cannot read is a fact to record, not an exception to swallow.
    """
    if not text:
        return Field("", None, "empty", None, None, None)
    name, rest = _split_name(text)
    if rest is None:
        # `$LBB2`, `$LBE2` and friends: a label with no type at all.
        return Field(name, None, "label", None, None, None)

    # `Tt` is the only two-letter descriptor, and it is the common one: GNU emits
    # it for a C++ class, which is simultaneously a tag and a typedef.
    if rest[:2] == "Tt":
        desc, body = "Tt", rest[2:]
    elif rest[:1] in DESCRIPTORS and rest[:1].isalpha():
        desc, body = rest[:1], rest[1:]
    else:
        desc, body = "", rest

    r = _Reader(body)
    try:
        if desc == "c":
            if r.peek() == "=":
                r.take()
            k = r.take()
            return Field(name, desc, "constant", None, k + r.rest(), None)
        tid, ty = r.type_ref()
        tail = r.rest() or None
        if ty is not None and ty.name is None and desc in ("T", "Tt", "t"):
            ty.name = name
        kind = ty.kind if ty is not None else "reference"
        return Field(name, desc, kind, ty if ty is not None else tid, None, tail)
    except StabsError:
        return Field(name, desc, "unparsed", None, None, body)


def walk(t, seen=None, methods=False):
    """Yield `t` and every `Type` nested inside it, once each.

    Ids are not only declared at the top of a stab. `__pfn:25=*22,32,32;` defines
    id 25 **inside a member**, and a great many scalar and pointer ids exist only
    that way — so an id map built from top-level declarations alone leaves
    members reading `type id 25` on screen with nothing to resolve them to.

    `methods=True` also enters a class's methods: each method's type (its class,
    return and argument types) and a virtual method's context type. GNU g++ 2.x
    defines many ids only there, the `this` pointer type first among them
    (`Ctor::9640=##9641=*9637;`). An id index needs them: on Revenge's
    `.mdebug` (2005-07-14) 53,931 member and 22,071 parameter/local references
    resolve only through a method type (Dominator 2007-01-31: 4,905 and 17,503).
    Off by default, so a caller counting or exporting the types a declaration
    holds sees the same set as before.
    """
    if seen is None:
        seen = set()
    if t is None or not hasattr(t, "kind") or id(t) in seen:
        return
    seen.add(id(t))
    yield t
    for m in t.members:
        for x in walk(getattr(m, "type", None), seen, methods):
            yield x
    for b in t.bases:
        for x in walk(b.type, seen, methods):
            yield x
    for x in walk(t.target, seen, methods):
        yield x
    if methods:
        if t.kind == "method":
            for x in walk(t.low, seen, methods):
                yield x
        for m in t.methods:
            for x in walk(m.type, seen, methods):
                yield x
            for x in walk(getattr(m, "vcontext", None), seen, methods):
                yield x


def typeref(t):
    """A stable text reference to a stabs type, for storage.

    Deliberately text, not a foreign key. A member's type may be an unnamed
    inline construction (`ptr -> array -> struct`), a cross-reference to a tag
    defined in another translation unit, or a plain id — and only some of those
    can be resolved without the whole-program view the SDK does not yet build.
    Storing the reference verbatim keeps the evidence and defers the join.

    Lived in `Software/mdebug/mdebug_export.py` as `_typeref` and moved here
    unchanged when `mdebug.locals()` needed the same reference for the same
    reason. The exporter now calls this one, so the columns it has already
    written cannot drift from the columns it writes next.
    """
    if t is None:
        return None
    if isinstance(t, (str, int)):
        return str(t)
    name = getattr(t, "name", None)
    if name:
        return name
    tid = getattr(t, "id", None)
    kind = getattr(t, "kind", None)
    if kind and tid is not None:
        return "%s:%s" % (kind, tid)
    return kind or (str(tid) if tid is not None else None)


#: The last character of a stab string that goes on in the next stab.
CONTINUATION = "\\"


def join_continuations(strings):
    """[stab string] → [stab string], each continued string joined with the rest.

    A string ending in `CONTINUATION` is followed by its next fragment with the
    backslash removed, for as many fragments as keep ending in one. The strings
    must be one translation unit's, in symbol order: a continuation never
    crosses a file. A chain still open at the end is kept as it is, backslash
    included, so the parser's unread tail shows where the text stopped rather
    than the fragment vanishing.

    Measured on the two held `.mdebug` witnesses before it was written: every
    string ending in a backslash (1,992 in Revenge 2005-07-14, all `N_LSYM` but
    one `N_RSYM`; 157 in Dominator 2007-01-31, all `N_LSYM`) is followed in its
    file by a stab of the same code, never by the end of the file.
    """
    out = []
    buf = None
    for s in strings:
        if buf is not None:
            buf = buf[:-1] + s
            if not s.endswith(CONTINUATION):
                out.append(buf)
                buf = None
            continue
        if s.endswith(CONTINUATION):
            buf = s
            continue
        out.append(s)
    if buf is not None:
        out.append(buf)
    return out


def parse_all(strings):
    """[stab string] → [Field], skipping the ones that carry no declaration.

    Continued strings are joined first (`join_continuations`): parsed one
    fragment at a time, a continued declaration loses everything after its
    first fragment and the rest reads as a stab that declares nothing real.
    """
    out = []
    for s in join_continuations(strings):
        f = parse(s)
        if f.kind not in ("empty", "label"):
            out.append(f)
    return out

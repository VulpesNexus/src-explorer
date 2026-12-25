"""
srcsdk.core.locator — one address for a member of any container.

    locator.parse("D:/discs/B3.iso!/PVEH/COMP/CAR1.BGV")   -> Locator
    locator.resolve(loc)                                   -> Resolved
    resolved.source.read(0, 64)                            -> bytes, no copy

Authority: `Reversing/Documentation/CONTAINER_LOCATOR_ARCHITECTURE.md`. This
module is that document's §3.1–§3.3 and §5, and nothing else: the model, the
grammar, the registry and the walk. The disc resolver (§3.4), the codec
participation contract (§4) and every consumer (§6) are later stages and
**nothing imports this yet**.

WHAT THIS REPLACES, AND WHY IT IS NOT A STRING SPLIT
----------------------------------------------------
`core.discfs` gave one container kind — a disc image — one un-escaped
separator and one resolver. `image!/INTERNAL/PATH` is still valid here and
still spelled exactly that way (§5.1), because every recent-files entry, window
title and command line written since `discfs` landed uses it. What is new is
that the separator now introduces a **chain**: each later segment is resolved
by the resolver of the content the previous segment produced, so
`disc → STATIC.DAT → texture/12` is three levels and the disc is still level 0
when the texture is open (§3.7.1, a stated requirement).

FOUR PROPERTIES THE MODEL KEEPS APART (§1)
------------------------------------------
P1 *is a container* is a **display** fact — how a codec chose to draw a tree —
and decides nothing here. Measured 2026-09-03 over 26 codec families: 24 draw a
container-kind root with children, including `.PNG` (5 chunks), `.PCF` (11) and
`.BCD` (3), while `rwaudiobank` — a bank of waves — draws a **leaf** root. A
test of "container kind with children" measures a drawing convention. So
membership is never inferred from an outline: it is a **codec declaration**
(P3, `Resolver.members`), and being openable is a second declaration on top of
it (P4, `Member.opens`). A codec that declares neither is a leaf whatever its
outline looks like.

A SOURCE IS A WINDOW, NOT A COPY (§3.2)
---------------------------------------
`Resolver.members` and `Resolver.open` are handed a `Source`, never a blob.
`FileSource` seeks; `RangeSource` is a view over its parent; `BytesSource`
exists only for members whose bytes are *computed*. A resolver whose format
fits in memory may read all of it — that is right for a 3 MB `.TXD` — but the
resolution path itself never does, so a 4 GB image resolves a member by reading
its directory sectors and nothing more. The invariant is tested:
`test_resolving_a_disc_member_reads_less_than_one_megabyte_of_the_image`.

IDENTITY IS TWO-TIER, AND THE CACHE KEY CARRIES THE HOST'S SIZE AND MTIME
------------------------------------------------------------------------
**Address identity** is the canonical locator string. **Content identity** is
sha256 of the member's bytes, cached per process on
`(host abspath, host size, host mtime_ns, segments)`. The size and the mtime are
not decoration: a cache keyed on an identity that omits what changes is a
three-defect memory entry in this project, and the shape of all three was that
patching an image twice showed the first patch's content. A patched image must
not answer with its pre-patch member.

NOTHING HERE EXTRACTS
---------------------
No copy, no cache directory, no temporary file — `discfs`'s rule, carried over
verbatim. This module adds no writer of any kind.

Layer 1. Reads storage, describes content, writes nothing. Stdlib-only.
"""
import hashlib
import os
import re

__all__ = [
    "SEPARATOR", "DISC", "MAX_SEGMENTS", "LocatorError", "AmbiguousMember",
    "escape", "unescape", "Segment", "Locator", "parse",
    "Member", "Source", "FileSource", "RangeSource", "BytesSource",
    "Claim", "Resolver", "RESOLVERS", "register", "unregister",
    "resolver_named", "Step", "Resolved", "resolve",
]

#: `discfs.SEPARATOR`, unchanged and deliberately so. Chosen because no ISO
#: 9660, Joliet, XDVDFS or GameCube name generator emits it and it is not a
#: legal Windows filename character.
SEPARATOR = "!"

#: The storage resolver's name, and the one token that may be **omitted** from a
#: segment (§3.4). A decision, not an accident: spelling it `disc:` in the
#: canonical form would invalidate the recent-files list of every release since
#: `discfs`. Recorded here so nobody "fixes" it.
DISC = "disc"

#: Depth has no limit in the model (§3.7); this is a bound on a *parse*, so a
#: malformed recent-files entry cannot cost an unbounded walk. Stated, and
#: tested. The corpus's deepest observed structure is 6 (RenderWare chunk
#: nesting in `BUSES.DFF`), and that is display depth, not chain depth.
MAX_SEGMENTS = 8

#: How much of a source to hash at a time. Content identity must not hold a
#: 4 GB image in memory any more than resolution may.
IDENTITY_CHUNK = 1 << 20

#: The title a locator refusal wears in front of a user. Local rather than in
#: `core.diagnostics` because no consumer exists yet (stage 1 imports nothing
#: and nothing imports stage 1); when `core.openable` routes through here it
#: should move next to its siblings.
LOCATOR_UNRESOLVED = "This address could not be resolved"


class LocatorError(ValueError):
    """A string that cannot be read as an address at all.

    Raised by `parse` only, and only for the two conditions that have no honest
    reading: more segments than `MAX_SEGMENTS`, and an empty segment. `resolve`
    catches it, because a stale entry in a menu must not raise through a walk.

    Also the base of `AmbiguousMember` and the type `register` raises on a
    duplicate resolver name — both are "this address cannot mean one thing".
    """


class AmbiguousMember(LocatorError):
    """Two members of one parent answer to one key. §4 rule 2.

    *"Uniqueness among siblings is a hard error at `members()` time in strict
    contexts and a Diagnosis otherwise; a codec that cannot guarantee it does
    not participate."* Both halves of that sentence route through this type:
    `codecs.base.check_member_keys` raises it out of `members()` when the
    context is strict, and `CodecResolver.find` raises it when a lookup lands
    on more than one member, where `resolve` turns it into a refusal.

    **Why it is a refusal and not a first-match.** `Resolver.find` scans and
    returns the first key that compares equal, so a duplicate does not fail —
    it silently picks one of two byte ranges, and which one depends on the
    codec's iteration order. That makes one locator name two different things
    across SDK versions, which is precisely what §5.3's address identity
    promises it does not: a certificate citing `!txd:12` would no longer name a
    fixed set of bytes. Refusing keeps the container open and says which key is
    ambiguous, which is the same shape as every other level's refusal.

    Collisions are counted on the **normalised** key — what `find` actually
    compares — so a codec normalising `"012"` and `"12"` onto one address is
    caught even though the two raw keys are distinct strings.
    """

    def __init__(self, message, resolver="", key="", count=0):
        LocatorError.__init__(self, message)
        self.resolver = resolver
        self.key = key
        self.count = count


# ------------------------------------------------------------- escaping ----
_PERCENT = re.compile(r"%([0-9A-Fa-f]{2})")
#: `[a-z][a-z0-9_-]*` — §5.1. Lowercase-led on purpose: a Windows drive letter
#: (`C:`) can never match, so a host is never mistaken for a token, and keys are
#: relative so a key never begins with one either.
_TOKEN = re.compile(r"^([a-z][a-z0-9_-]*):(.+)$", re.S)


def escape(text):
    """A key, spelled so it survives the separator. `/` is **not** escaped.

    `!` -> `%21`, `%` -> `%25`, and U+0000–U+001F -> `%XX`. `/` stays literal
    because a disc key is a path and escaping its separators would make every
    stored locator in the corpus unreadable to a human for no gain.
    """
    out = []
    for ch in text:
        if ch == "%":
            out.append("%25")
        elif ch == SEPARATOR:
            out.append("%21")
        elif ch < " ":
            out.append("%%%02X" % ord(ch))
        else:
            out.append(ch)
    return "".join(out)


def unescape(text):
    """The inverse of `escape`, in one non-overlapping pass.

    One pass is the point: `%2521` decodes to `%21`, not to `!`. A second pass
    would make an escaped escape indistinguishable from the thing it escapes.
    A `%` not followed by two hex digits is left alone, which is what keeps a
    legacy path such as `C:/100%/x.iso` readable.
    """
    if "%" not in text:
        return text
    return _PERCENT.sub(lambda m: chr(int(m.group(1), 16)), text)


# ------------------------------------------------------------- addresses ---
class Segment(object):
    """One `(resolver, key)` pair. Immutable, hashable, `str`-serialisable.

    The **resolver name travels with the key** so that a key is interpreted by
    the vocabulary that minted it: a `txd` key `12` and a hypothetical
    `rwstream` key `12` are different things, and a locator that carried only
    `12` would be asking whichever codec happened to answer.
    """

    __slots__ = ("resolver", "key")

    def __init__(self, resolver, key):
        self.resolver = resolver
        self.key = key

    def __str__(self):
        """Canonical spelling: the token, except for a `disc` path key.

        A `disc` segment whose key begins with `/` is written token-less
        (`!/A/B`) — §3.4's backward-compatibility decision. A `disc` key that
        does **not** begin with `/` cannot use the token-less form without
        becoming ungrammatical, so it carries the token.
        """
        if self.resolver == DISC and self.key.startswith("/"):
            return escape(self.key)
        return "%s:%s" % (self.resolver, escape(self.key))

    def __repr__(self):
        return "Segment(%r, %r)" % (self.resolver, self.key)

    def __eq__(self, other):
        return (isinstance(other, Segment) and self.resolver == other.resolver
                and self.key == other.key)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash((self.resolver, self.key))


class Locator(object):
    """A host path plus zero or more member segments. A **value**.

    Immutable and hashable, so it travels anywhere a path travels: a
    recent-files list, a window title, a command line, a session log.
    """

    __slots__ = ("host", "segments", "_identity")

    def __init__(self, host, segments=()):
        self.host = host
        self.segments = tuple(segments)
        if len(self.segments) > MAX_SEGMENTS:
            raise LocatorError(
                "%d segments is past the %d-segment bound"
                % (len(self.segments), MAX_SEGMENTS))
        self._identity = None

    # ---------------------------------------------------------- spelling --
    def __str__(self):
        """The canonical form. `str(parse(s)) == s` for every canonical `s`.

        The host is emitted **as it was given** — not normalised — because a
        canonical string has to survive a round trip through a recent-files
        list unchanged, and `normcase(abspath(...))` is a comparison rule, not
        a spelling. It is percent-escaped only when the locator has segments,
        so a host-only locator is byte-for-byte the path it names.
        """
        if not self.segments:
            return self.host
        return escape(self.host) + "".join(
            SEPARATOR + str(seg) for seg in self.segments)

    def __repr__(self):
        return "Locator(%r)" % str(self)

    # ---------------------------------------------------------- structure --
    @property
    def is_member(self):
        """True when this addresses something *inside* the host."""
        return bool(self.segments)

    @property
    def parent(self):
        """The locator one level out, or None when this is the host itself."""
        if not self.segments:
            return None
        return Locator(self.host, self.segments[:-1])

    @property
    def last(self):
        """The innermost `Segment`, or None."""
        return self.segments[-1] if self.segments else None

    def ancestors(self):
        """Every prefix, host first — the breadcrumb §3.7.1 requires.

        The requirement is that *no ancestor is ever unreachable, at
        any depth*; this is the list a breadcrumb draws, and the reason a
        single `source_container` string was replaced rather than extended.
        """
        out = [Locator(self.host, ())]
        for i in range(1, len(self.segments) + 1):
            out.append(Locator(self.host, self.segments[:i]))
        return out

    def child(self, resolver, key):
        """This locator plus one segment. The only way to mint a member address."""
        if len(self.segments) + 1 > MAX_SEGMENTS:
            raise LocatorError(
                "a %d-segment locator is past the %d-segment bound"
                % (len(self.segments) + 1, MAX_SEGMENTS))
        return Locator(self.host, self.segments + (Segment(resolver, key),))

    # ---------------------------------------------------------- identity ---
    @property
    def host_key(self):
        """The host as equality sees it: `normcase(abspath(host))` (§5.3)."""
        try:
            return os.path.normcase(os.path.abspath(self.host))
        except (OSError, ValueError):                        # noqa: BLE001
            return self.host

    @property
    def unregistered(self):
        """The resolver names in this locator that no resolver answers to.

        Non-empty means equality below is falling back to exact string
        comparison for those segments — §5.3's *"without a registry (a stripped
        client) it falls back to exact string equality and says so"*. This is
        the saying-so.
        """
        return tuple(seg.resolver for seg in self.segments
                     if seg.resolver not in RESOLVERS)

    def equality_basis(self):
        """`"resolver"` when every segment's key is compared by its resolver's
        own rule, `"string"` when at least one falls back to exact text."""
        return "string" if self.unregistered else "resolver"

    def identity_key(self):
        """The tuple `__eq__` and `__hash__` use.

        **Computed once and then frozen on the instance.** A key normalised by
        its resolver is the right comparison (ISO 9660 is case-insensitive;
        `txd` compares integers) but it would otherwise change the moment a
        resolver registered, and a value whose hash changes while it sits in a
        dict corrupts the dict. Resolvers register at import time, so freezing
        at first comparison costs nothing real and removes the hazard.
        """
        if self._identity is None:
            keys = []
            for seg in self.segments:
                resolver = RESOLVERS.get(seg.resolver)
                key = seg.key
                if resolver is not None:
                    try:
                        key = resolver.normalize_key(key)
                    except Exception:                        # noqa: BLE001
                        key = seg.key
                keys.append((seg.resolver, key))
            self._identity = (self.host_key, tuple(keys))
        return self._identity

    def __eq__(self, other):
        return (isinstance(other, Locator)
                and self.identity_key() == other.identity_key())

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash(self.identity_key())


def _isfile(path):
    """`os.path.isfile`, never raising. The only I/O `parse` does (§5.2 step 3)."""
    try:
        return bool(path) and os.path.isfile(path)
    except (OSError, ValueError):                            # noqa: BLE001
        return False


def _legacy_split(text):
    """`discfs.split`'s measured rule, or None.

    Deferred import, and deliberately **not** a second copy of the rule: the
    longest-left-half-that-is-a-file measurement has one owner. Deferred
    because the disc resolver (stage 2) lives in `discfs` and will import this
    module, and a top-level import here would close the cycle.
    """
    try:
        from . import discfs
    except Exception:                                        # noqa: BLE001
        return None
    try:
        return discfs.split(text)
    except Exception:                                        # noqa: BLE001
        return None


def parse(text):
    """A `Locator` from its string form. §5.2, step for step.

    1. No separator -> host only, verbatim.
    2. Split on every separator; the first piece is the host **candidate** and
       each later piece is a segment: an optional `token:` prefix, then
       percent-decoding.
    3. **Legacy fallback**, reached only when step 2 does not yield a
       well-formed locator over an existing host *and* no `%` appears anywhere
       — that is, only for strings this SDK did not write. It runs
       `discfs.split`'s rule and treats the whole remainder as one raw `disc`
       key, so an un-escaped `!` inside an internal path still resolves. A
       locator parsed this way re-serialises canonically, so the fallback
       self-heals the stored strings it touches.
    4. More than `MAX_SEGMENTS` segments -> `LocatorError`, **before** any I/O.

    Raises `LocatorError` for a past-the-bound or empty-segment string.
    """
    if not isinstance(text, str):
        raise LocatorError("a locator is a string, not %s"
                           % type(text).__name__)
    if SEPARATOR not in text:
        return Locator(text, ())

    pieces = text.split(SEPARATOR)
    if len(pieces) - 1 > MAX_SEGMENTS:
        # Checked on the *shape*, before the fallback's stat, so a malformed
        # entry costs a split and nothing else. T13.
        raise LocatorError(
            "%d segments is past the %d-segment bound; refusing to walk it"
            % (len(pieces) - 1, MAX_SEGMENTS))

    # A locator is well-formed when the host is non-empty and every token-less
    # segment's key begins with "/" (§5.1: an absent token means `disc` and
    # such a key MUST be a path). Ill-formedness is what tells the fallback
    # that the separator it split on was probably part of a name -- the
    # document's step 3 names only the not-a-file condition, which alone cannot
    # reach its own worked example `DISC!/DATA/A!B/C.BGD`, whose host IS a
    # file. Noted rather than silently widened.
    well_formed = bool(pieces[0])
    segments = []
    for piece in pieces[1:]:
        if not piece:
            well_formed = False
            segments.append(Segment(DISC, ""))
            continue
        match = _TOKEN.match(piece)
        if match:
            segments.append(Segment(match.group(1), unescape(match.group(2))))
            continue
        key = unescape(piece)
        if not key.startswith("/"):
            well_formed = False
        segments.append(Segment(DISC, key))

    if "%" not in text and (not well_formed or not _isfile(unescape(pieces[0]))):
        legacy = _legacy_split(text)
        if legacy is not None:
            return Locator(legacy[0], (Segment(DISC, legacy[1]),))
        if _isfile(text):
            # Measured, not lexed, exactly as `discfs.split` is: a path that
            # merely contains the separator is still a path, and answering
            # otherwise would hand `settings.reachable_root` half a directory
            # name as a host.
            #
            # **Superseded 2026-09-03 (stage 3); the old condition was
            # `not well_formed and _isfile(text)` and is kept here because
            # somebody will wonder why it widened.** The `not well_formed`
            # guard made this unreachable for the case that actually occurs:
            # a real file under a directory whose name ends in the separator
            # is *well formed* as a locator -- `.../Burnout!/CAR.BGV` splits
            # into a host `.../Burnout` and a key `/CAR.BGV` that begins with
            # `/` -- so the fallback never ran and the address resolved to
            # `WinError 2` on a host that does not exist. Measured before the
            # change on a fixture of exactly that shape:
            # `openable.read` returned the 11 bytes and `locator.resolve`
            # returned *"cannot find the file .../Burnout"*. `!` is a legal
            # Windows filename character (the illegal set is `<>:"/\|?*`),
            # so this is a shape the corpus can hold, and `discfs.split`'s
            # own docstring already states the rule this now applies:
            # *"a path that merely contains the separator is still a path"*.
            #
            # Reached only when the host candidate is not a file AND the
            # legacy split found nothing, so a canonical locator over a real
            # image never gets here and `str(parse(s)) == s` is untouched.
            return Locator(text, ())

    for seg in segments:
        if not seg.key:
            raise LocatorError("%r has an empty segment" % (text,))
    return Locator(unescape(pieces[0]), tuple(segments))


# --------------------------------------------------------------- members ---
class Member(object):
    """One addressable child of a resolved parent (§3.1).

    `key` is P3 and `opens` is P4, and they are genuinely different states: a
    member may be selectable, navigable and citable in a session log while
    having no bytes anyone can hand to a codec. Saying so is the honest answer;
    hiding such a member would make the tree lie about what the file contains.
    """

    __slots__ = ("key", "label", "kind", "path", "opens", "size", "extent",
                 "obj")

    def __init__(self, key, label="", kind="", path="", opens=True, size=None,
                 extent=None, obj=None):
        #: Derived from DATA -- an index the file states, a path the directory
        #: states, a name the record states. Never a Python id and never an
        #: iteration order the codec does not promise.
        self.key = str(key)
        self.label = label or self.key
        self.kind = kind
        #: "/"-joined tree position, or "". P2 holds only when every member has
        #: one and the resolver says `tree = True`.
        self.path = path
        self.opens = bool(opens)
        self.size = size
        #: `(offset, size)` inside the **parent** Source when the member IS a
        #: byte range, else None. A member may open to *derived* bytes, in
        #: which case the resolver overrides `open` and this stays None.
        self.extent = extent
        #: The codec's model object. Never serialized, never part of identity.
        self.obj = obj

    def __repr__(self):
        return "Member(%r, opens=%s, extent=%r)" % (self.key, self.opens,
                                                    self.extent)

    def __eq__(self, other):
        return (isinstance(other, Member) and self.key == other.key
                and self.extent == other.extent and self.opens == other.opens)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash((self.key, self.extent, self.opens))


# --------------------------------------------------------------- sources ---
#: Content identity, keyed on `(host abspath, host size, host mtime_ns,
#: segments)`. **The size and the mtime are the point.** A cache keyed on an
#: identity that omits what changes is this project's three-defect memory
#: entry; the visible symptom was patching an image twice and being shown the
#: first patch's member.
_IDENTITY_CACHE = {}


def clear_identity_cache():
    """Forget every cached content identity. For tests and for a long-lived
    process that has just been told the world changed underneath it."""
    _IDENTITY_CACHE.clear()


class Source(object):
    """Random-access bytes with an identity — `read(off, n)` · `size` · `host`.

    **A window, not a copy.** Every subclass below either seeks, views its
    parent, or holds bytes it was *given*; none of them reads a parent in order
    to exist. That is what lets a 4 GB image resolve a member without ever
    being in memory, and it is the single most important constraint in the
    design (§2.4, §3.2).
    """

    __slots__ = ("locator", "size", "host")

    def __init__(self, locator=None, size=0, host=""):
        self.locator = locator
        self.size = int(size)
        #: The abspath of the file at the root of the chain, "" when there is
        #: none (a free `BytesSource`). Identity is keyed on it.
        self.host = host

    # -- bytes ------------------------------------------------------------
    def read(self, offset=0, length=None):
        raise NotImplementedError

    def read_all(self, limit=None):
        """Every byte of this source. Named so nobody calls it by accident.

        A resolver whose format fits in memory is *expected* to call this —
        that is right for a 3 MB `.TXD` and wrong for a disc — and the name is
        long enough that reaching for it is a decision.
        """
        want = self.size if limit is None else min(self.size, limit)
        return self.read(0, want)

    def close(self):
        """Release anything held. Idempotent; the base holds nothing."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # -- identity ---------------------------------------------------------
    @property
    def address(self):
        """Address identity: the canonical locator string (§3.2)."""
        return str(self.locator) if self.locator is not None else ""

    def identity(self):
        """Content identity: a `core.identity.AssetId` over these bytes.

        Computed on demand — a chain is resolved far more often than it is
        hashed — streamed in `IDENTITY_CHUNK` pieces so that hashing a large
        source is not a way to violate §3.2 by the back door, and cached on
        `(host abspath, host size, host mtime_ns, segments)`.

        Equal by construction to `core.identity.of_bytes(self.read_all())`;
        `tests/test_locator.py` pins that equality rather than leaving two
        ways to make an `AssetId`.
        """
        key = self._identity_key()
        if key is not None:
            got = _IDENTITY_CACHE.get(key)
            if got is not None:
                return got
        ident = self._compute_identity()
        if key is not None:
            _IDENTITY_CACHE[key] = ident
        return ident

    def _identity_key(self):
        """The cache key, or None when this source must never be cached.

        The host is stat'ed **here**, at identity time, not at construction:
        that is what makes a patched image miss. A source with no host on disk
        (derived bytes) returns None and is recomputed every time, because
        there is nothing to notice a change in.
        """
        if not self.host:
            return None
        try:
            st = os.stat(self.host)
        except OSError:
            return None
        segs = ()
        if self.locator is not None:
            segs = tuple(str(seg) for seg in self.locator.segments)
        return (os.path.normcase(os.path.abspath(self.host)),
                st.st_size, st.st_mtime_ns, segs)

    def _compute_identity(self):
        from . import identity as identity_mod
        digest = hashlib.sha256()
        offset = 0
        remaining = self.size
        head = b""
        while remaining > 0:
            chunk = self.read(offset, min(IDENTITY_CHUNK, remaining))
            if not chunk:
                break
            if not head:
                head = chunk
            digest.update(chunk)
            offset += len(chunk)
            remaining -= len(chunk)
        return identity_mod.AssetId(
            digest.hexdigest(), offset,
            ext=self._ext(), platform=self._platform(head),
            source=self._label())

    def _platform(self, head):
        """The member's platform: its **own bytes** first, the host path last.

        This read `identity.platform_of(self.host)` and nothing else, so every
        member of every container inherited the claim made by the folder the
        *host* sits in -- and a `.bgv` lifted out of an Xbox disc into a
        directory named for PS2 was handed to a codec as PS2, with nothing
        anywhere recording that a folder had decided it.

        The head chunk is already in hand: the digest walk reads it. So the
        content probe costs no extra I/O, and when it does not answer -- a
        format with no probe, or a member whose first `IDENTITY_CHUNK` is too
        short for one to parse -- the host's directory claim is the fallback,
        which is witness `"name"` in `core.buildid.WITNESSES` and is the
        weakest thing that answers at all. `AssetId` carries the value and not
        the witness; a caller that must show one asks
        `core.identify.verdict().platform_witness`, which is the slot that has
        it.
        """
        from . import identify as identify_mod
        from . import identity as identity_mod
        got, _witness = identify_mod.platform_from_content(self._label(), head)
        if got and got != identify_mod.PLATFORM_UNRESOLVED:
            return got
        return identity_mod.platform_of(self.host)

    def _ext(self):
        """The extension hint — from the innermost key, else from the host.

        A key such as `/PVEH/COMP/CAR1.BGV` carries one and it is evidence; a
        key such as `texture/12` carries none, and "" is the honest answer
        rather than the host's suffix borrowed one level down.
        """
        seg = self.locator.last if self.locator is not None else None
        name = seg.key if seg is not None else self.host
        return os.path.splitext(name.replace("\\", "/"))[1].lower()

    def _label(self):
        seg = self.locator.last if self.locator is not None else None
        name = seg.key if seg is not None else self.host
        return name.replace("\\", "/").rsplit("/", 1)[-1]


class FileSource(Source):
    """A seekable window on a file on disk.

    The handle is opened **once, at construction, and then kept**, because
    `bin.discimage.open_image` probes the file to decide whether it is a `.cso`
    or a raw 2352-byte CD image, and paying that probe per read would make a
    sector-by-sector directory walk quadratic in syscalls. `close()` and the
    context manager exist because a handle held on a disc image is a handle
    `tools.discreplace` cannot write past on Windows; `Resolved.close()` closes
    a whole chain, and the callers in §6 are expected to use it.

    **Superseded 2026-09-03 (stage 2), and the old wording kept here because
    somebody will wonder why it changed.** This said *"the handle is opened
    lazily, on the first read, and then kept"* and took `size` from
    `os.path.getsize`. The two together are a defect the disc resolver would
    have inherited whole: `open_image` presents a `.cso` as **the volume it
    decompresses to**, which is *larger* than the file on disk, and a raw
    2352-byte CD image as its 2048-byte logical volume, which is smaller. What
    a window over this source may address is therefore the **transport's**
    length, not the file's — and `RangeSource` clamps to `parent.size` at
    *construction*, before anything is read, so a size adopted on the first
    read would be adopted too late and every member past a `.cso`'s compressed
    length would have opened to nothing. Asking the transport at construction
    costs the one open `_handle` would have paid anyway.

    Measured while writing this: **0 `.cso` images in this corpus** — so it is
    a latent defect repaired, not an observed failure, and the CISO fixture in
    `tests/test_locator_stage2.py` is authored precisely because a corpus that
    cannot exhibit the fault cannot certify the repair either.
    """

    __slots__ = ("path", "_fh")

    def __init__(self, path, locator=None):
        self.path = path
        self._fh = None
        size = os.path.getsize(path)            # OSError -> level 0 Diagnosis
        Source.__init__(self,
                        locator if locator is not None else Locator(path, ()),
                        size, os.path.abspath(path))
        #: `total` is what `CisoReader` and `RawCdReader` call the length they
        #: present; a plain handle has none and the file's own length stands.
        self.size = int(getattr(self._handle(), "total", size))

    def _handle(self):
        if self._fh is None:
            try:
                from ..bin import discimage
                self._fh = discimage.open_image(self.path)
            except Exception:                                # noqa: BLE001
                self._fh = open(self.path, "rb")
        return self._fh

    def read(self, offset=0, length=None):
        if length is None:
            length = self.size - offset
        if length <= 0 or offset < 0 or offset >= self.size:
            return b""
        fh = self._handle()
        fh.seek(offset)
        return fh.read(min(length, self.size - offset))

    def close(self):
        if self._fh is not None:
            try:
                self._fh.close()
            except Exception:                                # noqa: BLE001
                pass
            self._fh = None

    def __repr__(self):
        return "FileSource(%r, %d B)" % (self.path, self.size)


class RangeSource(Source):
    """A view of `size` bytes at `offset` inside another Source.

    Constructing one reads **nothing**. That is the whole contract: a member of
    a 4 GB image is a `RangeSource` over the image's `FileSource`, and it costs
    two integers.

    `missing` counts the bytes the range should have and the parent does not
    hold, as in a disc image whose download stopped. `size` leaves them out.
    """

    __slots__ = ("parent", "offset", "missing")

    def __init__(self, parent, offset, size, locator=None):
        self.parent = parent
        self.offset = int(offset)
        avail = max(0, parent.size - self.offset)
        self.missing = max(0, int(size) - avail)
        Source.__init__(self, locator, min(int(size), avail), parent.host)

    def read(self, offset=0, length=None):
        if length is None:
            length = self.size - offset
        if length <= 0 or offset < 0 or offset >= self.size:
            return b""
        return self.parent.read(self.offset + offset,
                                min(length, self.size - offset))

    def __repr__(self):
        return "RangeSource(+%d, %d B, of %r)" % (self.offset, self.size,
                                                  self.parent)


class BytesSource(Source):
    """Bytes that were **computed**, not addressed — an inflated Xbox 360
    `STATIC.DAT`, a de-interleaved wave, a concatenation.

    `derived_from` names the Source the bytes came out of, so a chain that
    passed through a decompressor can still say what it read. Content identity
    is **not cached** for one of these: its host's stat cannot notice a change
    in a transform, and answering from a cache that cannot see its input change
    is the defect this module's header warns about, one level up.
    """

    __slots__ = ("blob", "derived_from")

    def __init__(self, blob, derived_from=None, locator=None):
        self.blob = bytes(blob)
        self.derived_from = derived_from
        Source.__init__(self, locator, len(self.blob), "")

    def read(self, offset=0, length=None):
        if length is None:
            length = self.size - offset
        if length <= 0 or offset < 0 or offset >= self.size:
            return b""
        return self.blob[offset:offset + length]

    def __repr__(self):
        return "BytesSource(%d B, from %r)" % (self.size, self.derived_from)


# ------------------------------------------------------------- resolvers ---
class Claim(object):
    """Whether the resolver a locator names still claims the bytes it lands on.

    `Resolver.claims` may return a plain bool — the signature §3.3 states — and
    `Claim.of` lifts it. Returning a `Claim` instead lets the refusal name
    **both** answers, which is the difference between *"the locator says
    gen2static, the bytes say txd"* and a message that leaves the user to guess
    what they actually opened. A resolver that knows what the bytes are should
    say so; one that does not leaves `actual` empty and the message says
    "nothing claims them".
    """

    __slots__ = ("ok", "named", "actual")

    def __init__(self, ok, named="", actual=""):
        self.ok = bool(ok)
        self.named = named
        self.actual = actual

    @classmethod
    def of(cls, value, named):
        if isinstance(value, Claim):
            return value
        return cls(bool(value), named, named if value else "")

    def __repr__(self):
        return "Claim(%s, named=%r, actual=%r)" % (self.ok, self.named,
                                                   self.actual)


class Resolver(object):
    """Turns `(parent Source, key)` into a child Source. §3.1.

    Two families implement it (§3.4) and they share this one protocol: a
    **storage** resolver finds members by seeking (the disc, `tree = True`), a
    **codec** resolver by parsing the parent's bytes. Neither is a subclass of
    the other and neither is special-cased in `resolve`.
    """

    #: The token that goes in a locator segment.
    name = ""
    #: P2 — do the members form a "/"-separated tree a Disc pane can draw?
    tree = False

    def claims(self, source, ctx=None):
        """Does this resolver still claim these bytes? `True`, `False` or a `Claim`.

        **The base answers `True` and that is not a licence.** Re-identification
        is what stops a stored locator from being re-routed silently when a
        file is replaced by something else with the same name, so a resolver
        whose content can be mistaken for another's MUST override — the codec
        family does it with `codecs.base.identify_all`, the disc family with
        `bin.discimage.identify`. `True` is right only for a resolver that
        cannot be wrong about its input.
        """
        return True

    def members(self, source, ctx=None):
        """-> iterable of `Member`. Default `()`: this content has no
        addressable children, whatever its outline draws."""
        return ()

    def normalize_key(self, key):
        """The key as *this* vocabulary compares it. Identity by default.

        The disc resolver upper-cases (ISO 9660 is case-insensitive, and
        `discfs.locate` already matches that way); a codec keyed on an integer
        normalises to its decimal spelling.
        """
        return key

    def find(self, source, key, ctx=None):
        """The `Member` this key names, or None.

        A linear scan by default, which is right for a resolver whose members
        are already a list in memory and wrong for a disc — the storage family
        overrides it with a lookup that does not enumerate.
        """
        want = self.normalize_key(key)
        for member in self.members(source, ctx):
            if self.normalize_key(member.key) == want:
                return member
        return None

    def open(self, source, member, ctx=None):
        """-> a child `Source`, or None when this member has no bytes.

        The default is a `RangeSource` over `member.extent`. A member whose
        payload is derived MUST override; a member with `opens = False` never
        reaches here.
        """
        if member.extent is None:
            return None
        offset, size = member.extent
        return RangeSource(source, offset, size)

    def __repr__(self):
        return "<%s %r tree=%s>" % (type(self).__name__, self.name, self.tree)


#: One registry, keyed by name, for both families (§3.4).
RESOLVERS = {}


def register(resolver):
    """Add a resolver. **Two resolvers with one name is a hard error.**

    A duplicate would make a stored locator mean whichever module imported
    last, which is a silent re-route by another route.
    """
    name = getattr(resolver, "name", "")
    if not name:
        raise LocatorError("a resolver must have a name")
    if name in RESOLVERS and RESOLVERS[name] is not resolver:
        raise LocatorError("a resolver named %r is already registered (%r)"
                           % (name, RESOLVERS[name]))
    RESOLVERS[name] = resolver
    return resolver


def unregister(name):
    """Remove a resolver by name. Returns it, or None."""
    return RESOLVERS.pop(name, None)


def resolver_named(name):
    return RESOLVERS.get(name)


# ------------------------------------------------------------ resolution ---
class Step(object):
    """One level of a resolved chain: the Source, and how it was reached.

    Level 0 has no resolver and no member — it is the host file itself, and it
    stays in the chain for the whole walk. That is the requirement of
    §3.7.1 made structural: *opening level 2 must not discard level 0*, and it
    cannot, because the chain is the context.
    """

    __slots__ = ("source", "resolver", "member")

    def __init__(self, source, resolver=None, member=None):
        self.source = source
        self.resolver = resolver
        self.member = member

    def __repr__(self):
        return "Step(%r, %r, %r)" % (self.source, self.resolver, self.member)


class Resolved(object):
    """The outcome of walking a Locator. **Never raised out of, ever.**

    `problem` is "" on success and a sentence on refusal; `diagnosis` is the
    same refusal as a `core.diagnostics.Diagnosis` for a surface that wants
    the four-part explanation. A partial chain is kept: a walk that reached
    level 1 and refused at level 2 still says what level 1 was, which is what
    lets the Explorer keep the container open and select nothing.
    """

    __slots__ = ("locator", "chain", "problem", "diagnosis", "_host_ref")

    def __init__(self, locator, chain=(), problem="", diagnosis=None):
        self.locator = locator
        self.chain = tuple(chain)
        self.problem = problem
        self.diagnosis = diagnosis
        self._host_ref = None

    @property
    def ok(self):
        return not self.problem

    @property
    def depth(self):
        """Levels reached, host included. `DISC!/A/B.BGV` resolves to 2."""
        return len(self.chain)

    @property
    def source(self):
        """The innermost Source, or None when the last level produced none."""
        return self.chain[-1].source if self.chain else None

    @property
    def member(self):
        """The innermost `Member`, or None when this is the host itself.

        Set even when the walk refused because the member does not open — T7's
        *addressable but not openable* is a selected member with no source.
        """
        return self.chain[-1].member if self.chain else None

    @property
    def host_source(self):
        return self.chain[0].source if self.chain else None

    def tree_resolver(self):
        """The nearest ancestor resolver with `tree = True`, or None.

        §3.7: this is the level the Disc pane draws. A `.TXD` opened from a
        disc keeps the disc tree; so does a texture opened from that `.TXD`,
        because only the `disc` level has a tree.
        """
        for step in reversed(self.chain):
            if step.resolver is not None and step.resolver.tree:
                return step.resolver
        return None

    def tree_level(self):
        """The index in `chain` of `tree_resolver`'s level, or -1."""
        for i in range(len(self.chain) - 1, -1, -1):
            step = self.chain[i]
            if step.resolver is not None and step.resolver.tree:
                return i
        return -1

    def identity(self):
        """Content identity of the innermost Source, or None."""
        src = self.source
        return None if src is None else src.identity()

    def host_ref(self):
        """Host identity (§5.3), computed once: the image's `BuildRef`, or the
        loose file's `AssetId`.

        A build is its executable's hash, not its pressing, so an image is
        asked through `discfs.build_ref` rather than hashed whole.
        """
        if self._host_ref is None:
            self._host_ref = self._compute_host_ref()
        return self._host_ref[0]

    def _compute_host_ref(self):
        host = self.locator.host if self.locator is not None else ""
        try:
            from ..bin import discimage
            from . import discfs, identity as identity_mod
        except Exception:                                    # noqa: BLE001
            return (None,)
        try:
            if discimage.identify(host).container != discimage.UNKNOWN:
                return (discfs.build_ref(host),)
        except Exception:                                    # noqa: BLE001
            pass
        try:
            return (identity_mod.of_path(host),)
        except Exception:                                    # noqa: BLE001
            return (None,)

    def close(self):
        """Close every Source in the chain. Safe to call twice."""
        for step in self.chain:
            if step.source is not None:
                step.source.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def __repr__(self):
        return "Resolved(%r, depth=%d, problem=%r)" % (
            self.locator, self.depth, self.problem)


def _diagnose(what, detail="", limitation=""):
    from . import diagnostics
    return diagnostics.Diagnosis(LOCATOR_UNRESOLVED, what,
                                 limitation=limitation, detail=detail)


def resolve(locator, ctx=None):
    """Walk a Locator. §3.3, and it **never raises**.

    Every level is re-identified from bytes before its key is looked up, so a
    host that was replaced by something else with the same name is a refusal
    naming both answers rather than a silent re-route. That is
    `the-filename-is-evidence-the-content-is-truth` applied to a segment
    instead of a suffix.
    """
    if isinstance(locator, str):
        try:
            locator = parse(locator)
        except LocatorError as exc:
            return Resolved(None, (), str(exc), _diagnose(str(exc)))
    if not isinstance(locator, Locator):
        what = "%s is not an address" % type(locator).__name__
        return Resolved(None, (), what, _diagnose(what))

    try:
        src = FileSource(locator.host, Locator(locator.host, ()))
    except OSError as exc:
        from . import diagnostics
        return Resolved(locator, (), str(exc),
                        diagnostics.unreadable(locator.host, exc))
    except Exception as exc:                                 # noqa: BLE001
        what = "%s could not be opened: %s" % (locator.host, exc)
        return Resolved(locator, (), what, _diagnose(what, detail=repr(exc)))

    chain = [Step(src)]
    for depth, seg in enumerate(locator.segments, start=1):
        prefix = Locator(locator.host, locator.segments[:depth])
        resolver = RESOLVERS.get(seg.resolver)
        if resolver is None:
            what = ("no resolver named %r; this SDK knows %s"
                    % (seg.resolver,
                       ", ".join(sorted(RESOLVERS)) or "none"))
            return Resolved(locator, chain, what, _diagnose(
                what,
                limitation="A locator names the vocabulary its key belongs "
                           "to, and that vocabulary is not present."))

        try:
            claim = Claim.of(resolver.claims(src, ctx), resolver.name)
        except Exception as exc:                             # noqa: BLE001
            what = ("%s could not say whether it claims these bytes: %s"
                    % (seg.resolver, exc))
            return Resolved(locator, chain, what,
                            _diagnose(what, detail=repr(exc)))
        if not claim.ok:
            what = ("the locator says %s, the bytes say %s"
                    % (claim.named or seg.resolver, claim.actual or "nothing"))
            return Resolved(locator, chain, what, _diagnose(
                what,
                limitation="Re-routing the address to whatever does claim "
                           "them would open something the locator does not "
                           "name."))

        try:
            member = resolver.find(src, seg.key, ctx)
        except AmbiguousMember as exc:
            # §4 rule 2. Its own branch rather than the generic one below,
            # because "the address is ambiguous" and "the lookup crashed" are
            # different facts about the container and only the first one is a
            # statement about the *file*.
            return Resolved(locator, chain, str(exc), _diagnose(
                str(exc),
                limitation="A key selects one member or none. Handing back "
                           "the first of several would make this address "
                           "mean whichever the codec happened to yield "
                           "first, which is not a fixed set of bytes."))
        except Exception as exc:                             # noqa: BLE001
            what = "%s could not look up %r: %s" % (seg.resolver, seg.key, exc)
            return Resolved(locator, chain, what,
                            _diagnose(what, detail=repr(exc)))
        if member is None:
            what = ("no member %r in %s"
                    % (seg.key, str(Locator(locator.host,
                                            locator.segments[:depth - 1]))))
            return Resolved(locator, chain, what, _diagnose(what))

        if not member.opens:
            # P3 without P4. The member IS selected -- it is in the chain, the
            # Explorer can navigate to it and a session log can cite it -- and
            # the refusal says why there are no bytes rather than pretending
            # the address was wrong.
            chain.append(Step(None, resolver, member))
            what = ("%s is addressable but has no bytes to open"
                    % (member.label or seg.key))
            return Resolved(locator, chain, what, _diagnose(
                what,
                limitation="This member is part of its parent's structure "
                           "rather than a payload of its own, so there is "
                           "nothing to hand to a reader."))

        try:
            child = resolver.open(src, member, ctx)
        except Exception as exc:                             # noqa: BLE001
            what = "%s could not open %r: %s" % (seg.resolver, seg.key, exc)
            return Resolved(locator, chain, what,
                            _diagnose(what, detail=repr(exc)))
        if child is None:
            what = ("%s says %r opens but produced no bytes"
                    % (seg.resolver, seg.key))
            return Resolved(locator, chain, what, _diagnose(
                what,
                limitation="A member that declares itself openable and has "
                           "no extent needs its resolver to override open()."))

        if child.locator is None:
            child.locator = prefix
        chain.append(Step(child, resolver, member))
        src = child

    return Resolved(locator, chain)

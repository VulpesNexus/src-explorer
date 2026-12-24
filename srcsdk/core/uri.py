"""
srcsdk.core.uri — stable addresses for engine entities.

The Development Environment's founding problem is that its root noun was a file
path. `Explorer.open_paths()` could reach a `.psw`, but nothing in the project
could *address* `CGameMode`, the mode lifecycle protocol, a vtable slot, `main`,
or a control surface — so none of them could be linked, navigated, cited by a
session log, or returned by a search. A file is one projection of an engine
object, not the object.

An EntityRef fixes that. It is a stable, printable, parseable name for anything
the project can talk about:

    src://class/CGameMode
    src://protocol/GameModeLifecycle
    src://vtable-slot/CFrontEnd/+24
    src://function/0x0011F9A0
    src://asset/ps2/CHECK.DFF
    src://surface/vtable-slot/CFrontEnd.ActualPause

Why a closed KINDS set rather than free text: an address that can be spelled two
ways is not an address. The same discipline `graph.schema` applies to node kinds
applies here, and for the same reason — the two vocabularies are deliberately
alignable, so a graph node id and an EntityRef can name the same thing.

A ref is a *name*, never a promise that the thing exists. Resolution is the
caller's job; `parse` refusing a malformed ref and a resolver reporting "no such
entity" are different failures and must stay that way.

Stdlib-only. No I/O at import time.
"""
import collections

SCHEME = "src"

# What an address may name. Grouped by layer, mirroring how the environment's
# workspaces are organized.
KINDS = {
    # -- executable entities
    "class":        "a C++ class recovered from an image",
    "function":     "a subroutine, named or addressed",
    "global":       "a variable with static storage",
    "vtable":       "a class's virtual function table",
    "vtable-slot":  "one slot of one class's vtable",
    "subsystem":    "a named grouping of engine code",

    # -- engine concepts
    "protocol":     "a reusable behavioural contract between classes",
    "mode":         "a CGameMode implementation",
    "logic":        "a CGameLogic implementation",
    "frame-phase":  "a named step of one frame",

    # -- artifacts
    "asset":        "a file, addressed by platform and name",
    "format":       "a file format",
    "track":        "a track, as the game names it",
    "vehicle":      "a vehicle, as the game names it",
    "texture":      "a single texture",

    # -- scopes a claim is made *within*
    #
    # **Added 2026-09-03, because production had been addressing these for
    # months and `parse` refused all 23 of them.** These are not new concepts;
    # they are the kinds `Claim.about` was already spelled with, in shipping
    # modules, while this set did not contain them:
    #
    #     src://hierarchy/...       15 literals  (intel/ownership, intel/service,
    #                                             model/classgraph, model/inherit,
    #                                             model/projection)
    #     src://build/...            4 literals  (intel/runtime, intel/service)
    #     src://runtime-object/...   2 literals  (intel/service)
    #     src://platform/...         2 literals  (model/parity)
    #
    # The cost was not theoretical. `intel/service.py` had written the correct
    # address, watched `parse` raise, and disabled it in place --
    # `uri.parse("src://build/" + build) if False else "src://build/running"` --
    # so every build the runtime identified was labelled *"running"* instead of
    # by name. A vocabulary that refuses the words its own callers use does not
    # get bypassed loudly; it gets bypassed with a constant.
    #
    # `vehicle` above is the same omission one layer up: `track` was a kind and
    # the vehicle -- this project's flagship authoring subject -- was not.
    "build":        "one build of one title, the corpus's dominant scope axis",
    "hierarchy":    "a recovered structural relation: ownership, classes, layout",
    "platform":     "a platform, or a comparison held across platforms",
    "runtime-object": "a live object or field observed in an attached engine",

    # -- engineering
    "surface":      "a control surface: something whose change predictably alters behaviour",
    "patch":        "a modification, as a first-class object",
    "runtime":      "a live observation channel or reading",

    # -- the project's own record
    "unknown":      "an open question",
    "claim":        "a graded statement",
    "session":      "an investigation log",
}

_RESERVED = ("/", "?", "#", " ")


class UriError(ValueError):
    """A ref could not be parsed, or names a kind outside the closed set."""


class EntityRef(object):
    """A stable address for one engine entity.

    `path` is kind-specific and may contain '/' as a separator (a vtable slot is
    `CFrontEnd/+24`). `query` carries non-identifying context — which build an
    address was read from, which platform an asset came from — and is excluded
    from equality on purpose: two refs naming the same entity are equal even if
    one of them remembers where it was seen.
    """

    __slots__ = ("kind", "path", "query")

    def __init__(self, kind, path, query=None):
        if kind not in KINDS:
            raise UriError("unknown entity kind %r (want one of: %s)"
                           % (kind, ", ".join(sorted(KINDS))))
        path = str(path)
        if not path:
            raise UriError("entity ref needs a path (kind=%r)" % kind)
        for ch in ("?", "#", " "):
            if ch in path:
                raise UriError("path may not contain %r: %r" % (ch, path))
        self.kind = kind
        self.path = path
        self.query = dict(query or {})

    # -- identity -------------------------------------------------------
    @property
    def base(self):
        """The ref without its query — the part that establishes identity."""
        return "%s://%s/%s" % (SCHEME, self.kind, self.path)

    def __str__(self):
        if not self.query:
            return self.base
        q = "&".join("%s=%s" % (k, self.query[k]) for k in sorted(self.query))
        return "%s?%s" % (self.base, q)

    def __repr__(self):
        return "EntityRef(%r)" % str(self)

    def __eq__(self, other):
        return (isinstance(other, EntityRef)
                and self.kind == other.kind and self.path == other.path)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash((self.kind, self.path))

    # -- navigation -----------------------------------------------------
    @property
    def segments(self):
        return tuple(self.path.split("/"))

    def child(self, kind, suffix):
        """Derive a related ref, e.g. a class → one of its vtable slots."""
        return EntityRef(kind, "%s/%s" % (self.path, suffix), self.query)

    def with_query(self, **kw):
        q = dict(self.query)
        q.update(kw)
        return EntityRef(self.kind, self.path, q)

    def as_dict(self):
        return collections.OrderedDict([
            ("uri", str(self)),
            ("kind", self.kind),
            ("path", self.path),
            ("query", collections.OrderedDict(sorted(self.query.items()))),
        ])


def parse(text):
    """Parse `src://kind/path[?k=v&...]` into an EntityRef."""
    if not isinstance(text, str):
        raise UriError("not a string: %r" % (text,))
    s = text.strip()
    prefix = SCHEME + "://"
    if not s.startswith(prefix):
        raise UriError("not a %s ref: %r" % (SCHEME, text))
    s = s[len(prefix):]
    s, _, frag = s.partition("#")          # fragments are not identity
    body, _, qs = s.partition("?")
    kind, sep, path = body.partition("/")
    if not sep or not path:
        raise UriError("ref needs kind and path: %r" % text)
    query = {}
    if qs:
        for pair in qs.split("&"):
            if not pair:
                continue
            k, _, v = pair.partition("=")
            query[k] = v
    return EntityRef(kind, path, query)


def is_ref(text):
    """True if `text` parses. For scanning prose without raising."""
    try:
        parse(text)
        return True
    except UriError:
        return False


# -- constructors for the kinds with structured paths ---------------------
# These exist so callers never hand-format a path and drift apart.

def cls(name):
    return EntityRef("class", name)


def function(name_or_addr):
    if isinstance(name_or_addr, int):
        return EntityRef("function", "0x%08X" % name_or_addr)
    return EntityRef("function", name_or_addr)


def vtable(class_name):
    return EntityRef("vtable", class_name)


def vtable_slot(class_name, offset):
    return EntityRef("vtable-slot", "%s/+%d" % (class_name, offset))


def protocol(name):
    return EntityRef("protocol", name)


def asset(platform, name):
    return EntityRef("asset", "%s/%s" % (platform, name))


def surface(kind, name):
    return EntityRef("surface", "%s/%s" % (kind, name))

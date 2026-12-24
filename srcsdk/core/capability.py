"""
srcsdk.core.capability — what a specimen can tell us, and how well.

The Explorer serves one Criterion engine across several titles. Whether a given
capability works on a given executable is a *measurement*, not a configuration
setting: Burnout 1 has no parameter system, and the way we know that is that a
probe counted zero `UValue` symbols among 3,615 named functions — not because
someone wrote `value_database = false` in a file that can drift out of date.

So every provider answers `probe()` with an `Availability`, never a boolean:

    PRESENT      the capability works here
    PARTIAL      it works, with a measured limit that callers must respect
    ABSENT       the specimen genuinely lacks the underlying phenomenon
    UNKNOWN      the probe itself could not run

`PARTIAL` is the load-bearing case. Burnout 1's object model is not "broken" --
19% of its vtables have a single slot, which is below the two-pointer floor the
detector needs, giving a hard ceiling of 81.4% recall. That is a fact about the
specimen, it is reproducible, and it belongs in the UI rather than in a support
matrix maintained by hand.

Stdlib-only.
"""
import collections

PRESENT = "present"
PARTIAL = "partial"
ABSENT = "absent"
UNKNOWN = "unknown"

_ORDER = {PRESENT: 3, PARTIAL: 2, ABSENT: 1, UNKNOWN: 0}


class Availability(object):
    """The result of probing one capability against one specimen.

    `reason` is mandatory for everything except PRESENT: a capability that is
    missing must say why, because "no data" and "no such thing" are different
    answers and the difference is usually the interesting part.

    `measured` carries the numbers behind the verdict — recall, ceiling, counts.
    It is free-form on purpose; each provider knows what its own quality means.
    """

    __slots__ = ("state", "reason", "measured")

    def __init__(self, state, reason="", **measured):
        if state not in _ORDER:
            raise ValueError("unknown availability state %r" % (state,))
        if state != PRESENT and not reason:
            raise ValueError("%s availability requires a reason" % state)
        self.state = state
        self.reason = reason
        self.measured = dict(measured)

    # -- constructors, so call sites read as statements ------------------
    @classmethod
    def present(cls, reason="", **m):
        return cls(PRESENT, reason, **m)

    @classmethod
    def partial(cls, reason, **m):
        return cls(PARTIAL, reason, **m)

    @classmethod
    def absent(cls, reason, **m):
        return cls(ABSENT, reason, **m)

    @classmethod
    def unknown(cls, reason, **m):
        return cls(UNKNOWN, reason, **m)

    # -- predicates -------------------------------------------------------
    @property
    def usable(self):
        """True when a caller may consume the capability's output at all."""
        return self.state in (PRESENT, PARTIAL)

    def __bool__(self):
        return self.usable

    __nonzero__ = __bool__

    def __repr__(self):
        m = ("; " + ", ".join("%s=%s" % kv for kv in sorted(self.measured.items()))
             ) if self.measured else ""
        return "<%s%s%s>" % (self.state.upper(),
                             (": " + self.reason) if self.reason else "", m)

    def describe(self):
        """One line for a report or a status bar."""
        return repr(self)[1:-1]


class Provider(object):
    """Base class for a capability provider.

    Subclasses set `capability` to one of the names in `CAPABILITIES` and
    implement `probe()`. They may implement anything else their capability's
    contract calls for; this base deliberately does not prescribe it, because
    the nine capabilities have genuinely different shapes.

    **The rule that keeps this from becoming a per-game fork:** a provider may
    branch on a *measured property* of the specimen — `has_debug_info`,
    `toolchain`, a slot count — and must never branch on a title id. If a title
    needs different behavior, either a probe distinguishes it, or it registers
    its own provider against the same capability. This is the codec package's
    existing rule ("no codec may branch on which game its bytes came from")
    applied to the rest of the SDK.
    """

    capability = None
    #: Higher wins when several providers serve the same capability.
    priority = 0

    def __init__(self, executable, title=None, build=None, owner=None):
        self.executable = executable
        self.title = title
        self.build = build
        #: The `CapabilitySet` that created this provider, when there is one.
        #: Lets a provider consume a *sibling* capability — resolving a
        #: subsystem root needs a global map, and on a stripped image that map
        #: comes from cross-build correlation rather than from the symbol table.
        self.owner = owner
        self._probe = None

    def sibling(self, capability):
        """Another resolved capability, or None. Never recurses into itself."""
        if self.owner is None or capability == self.capability:
            return None
        return self.owner.get(capability)

    def probe(self):
        raise NotImplementedError

    def availability(self):
        """Cached `probe()`. Probes may be expensive; nothing should re-run one."""
        if self._probe is None:
            try:
                self._probe = self.probe()
            except Exception as exc:                      # noqa: BLE001
                # The `reason` is read by users, in the Capabilities report and
                # in the workbench's "Not available here" list, so it says what
                # it means for them. The exception class and its traceback go to
                # the developer log, which is what a bug report needs.
                from . import devlog
                devlog.exception(exc, "probing capability %s" % self.capability)
                self._probe = Availability.unknown(
                    "the check for this capability could not be completed on "
                    "this image (%s)" % exc)
        return self._probe

    def __repr__(self):
        return "<%s %s %s>" % (type(self).__name__, self.capability,
                               self.availability().state)


#: The concept vocabulary. Fixed on purpose — a closed set can be enumerated,
#: reported on, and told what it cannot do.
CAPABILITIES = (
    "executable",        # a loadable file: format, entry, sections, symbols
    "memory-image",      # address space: read/word, load windows, code region
    "small-data-area",   # $gp and its cells
    "global-map",        # address ↔ name ↔ extent
    "type-database",     # classes, sizes, inheritance
    "field-database",    # members, offsets, widths, read/write disposition
    "object-model",      # vtables, constructor chains, vptr offsets
    "runtime-state",     # a live, attached engine
    "subsystem",         # declared resolvers: root symbol → field → object
    "parameter-system",  # named, ranged, possibly paged tunables
)

_REGISTRY = collections.defaultdict(list)


def register(cls):
    """Class decorator: make a provider discoverable."""
    if cls.capability not in CAPABILITIES:
        raise ValueError("%s declares unknown capability %r"
                         % (cls.__name__, cls.capability))
    _REGISTRY[cls.capability].append(cls)
    _REGISTRY[cls.capability].sort(key=lambda c: -c.priority)
    return cls


def providers_for(capability):
    if capability not in CAPABILITIES:
        raise KeyError("unknown capability %r" % (capability,))
    return tuple(_REGISTRY[capability])


class CapabilitySet(object):
    """Every capability, resolved against one specimen.

    Resolution is by probe: for each capability the highest-priority provider
    whose probe is usable wins. When none is usable the best explanation is
    kept, so the caller still learns *why* rather than getting `None`.
    """

    def __init__(self, executable, title=None, build=None):
        self.executable = executable
        self.title = title
        self.build = build
        self._resolved = {}

    def get(self, capability):
        """The winning provider, or None. `explain()` says why when None."""
        p, _a = self._resolve(capability)
        return p

    def explain(self, capability):
        """The `Availability` behind `get()`, winning or best-failing."""
        _p, a = self._resolve(capability)
        return a

    def _resolve(self, capability):
        if capability in self._resolved:
            return self._resolved[capability]
        # Guard against a provider asking for a capability whose resolution is
        # already in progress — `sibling()` must not deadlock or recurse.
        self._resolved[capability] = (
            None, Availability.unknown("resolution of %r is in progress"
                                       % capability))
        best = None
        for cls in providers_for(capability):
            prov = cls(self.executable, self.title, self.build, owner=self)
            av = prov.availability()
            if av.usable:
                best = (prov, av)
                break
            if best is None or _ORDER[av.state] > _ORDER[best[1].state]:
                best = (None, av)
        if best is None:
            best = (None, Availability.unknown(
                "no provider is registered for %r" % capability))
        self._resolved[capability] = best
        return best

    def report(self):
        """[(capability, Availability)] for every capability, in fixed order."""
        return [(c, self.explain(c)) for c in CAPABILITIES]

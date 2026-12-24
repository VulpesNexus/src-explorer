r"""
srcsdk.model.renderresource — what an asset can cause the engine to **sample**,
and who owns each of it.

    for r in bgv.render_resources(vehicle):
        r.ownership          # LOCAL / GLOBAL / SHARED / …
        r.warning()          # None, or a true sentence about who else it hits

Why this is not a texture list
------------------------------
*"Which textures does this file contain?"* and *"which textures are sampled when
this file is drawn?"* are different questions, and for a Generation 2/3 vehicle
they have different answers. A `.bgv` contains **one** texture — its paint --
and drawing it samples **five**: the paint plus an underside and three glass
states that live in `Data/Global.txd` and belong to every vehicle in the build.
`CB4VehicleMesh.mu8TextureIndex` selects among five GS `TEX0_1` registers the
renderer holds, not among anything in the file. Full working:
`Reversing/Documentation/GEN23_VEHICLE_TEXTURE_PROVENANCE.md`.

A surface that enumerates the file's contents and calls the result "this
vehicle's textures" is therefore wrong in the direction that costs most: it
tells a modder the windows are theirs to edit, and the edit they would make
belongs to a resource shared by every car in the game.

Ownership, and why `UNREAD` is not `UNKNOWN`
--------------------------------------------
================  =========================================================
LOCAL             inside this asset. Editing it affects this asset only.
SHARED            in another file, reached by a *named* set of consumers.
GLOBAL            in another file, reached by every asset of this kind.
VARIANT_SPECIFIC  the owner differs by title, platform, build or revision,
                  so a single answer would be false somewhere.
DERIVED           the engine produces it at run time. There is no file.
UNREAD            the reference is located and declared and nobody has
                  decoded the far end.
UNKNOWN           nobody has traced it.
================  =========================================================

`UNREAD` and `UNKNOWN` are apart because they cost different things. `UNREAD` is
a transcription — the field is named by a witness and its owner is known --
while `UNKNOWN` is research. Collapsing them prices a morning like a month, and
this project has made that mistake often enough to give the distinction a type.

**`UNKNOWN` is acceptable during research and never as a final answer about a
resource that can be traced.** `Resource` cannot be constructed without
`evidence`, so a row that says `UNKNOWN` still has to say what was looked at.

Two rules the corpus forced
---------------------------
**A `GLOBAL` states its consumers or it is not a warning.** *"This texture is
shared"* tells a modder nothing they can act on; *"every vehicle in this build
samples it"* does. `consumers` is a count or a name list, and `warning()`
refuses to produce a sentence without one.

**Ownership is variant-sensitive and the variant is usually the platform.** *"A
vehicle's paint is inside its own file"* is true of 1,922 `.bgv`/`.btv` and
false of 693 — every Xbox and Xbox 360 file — so a surface that says it
unconditionally has lied to a quarter of the corpus. `VARIANT_SPECIFIC` is the
state for that, and `variant` names which axis moves.
"""
import collections

# -- ownership ---------------------------------------------------------------
LOCAL = "LOCAL"
SHARED = "SHARED"
GLOBAL = "GLOBAL"
VARIANT_SPECIFIC = "VARIANT-SPECIFIC"
DERIVED = "DERIVED"
UNREAD = "UNREAD"
UNKNOWN = "UNKNOWN"

OWNERSHIP = (LOCAL, SHARED, GLOBAL, VARIANT_SPECIFIC, DERIVED, UNREAD, UNKNOWN)

#: One sentence per state, for a surface that has to explain itself. Kept here
#: rather than in a panel because a second copy would drift, and this table is
#: the reason the states exist.
MEANING = collections.OrderedDict([
    (LOCAL, "inside this file -- editing it affects this asset and nothing "
            "else"),
    (SHARED, "in another file, and a known set of other assets reach it too"),
    (GLOBAL, "in another file, and every asset of this kind reaches it"),
    (VARIANT_SPECIFIC, "the owner differs between builds or platforms, so "
                       "there is no single answer"),
    (DERIVED, "the engine produces this while drawing; there is no file to "
              "edit"),
    (UNREAD, "the reference is located and declared, and nothing has decoded "
             "what is at the far end"),
    (UNKNOWN, "nobody has traced where this comes from"),
])

#: The states that mean *"an edit here reaches somebody else"*. A surface that
#: offers an edit must warn on these and need not on the others.
REACHES_OTHERS = (SHARED, GLOBAL)

#: The states that cannot be edited at all, whatever a writer exists for. A
#: `DERIVED` resource has no file; an `UNREAD`/`UNKNOWN` one has no model.
NOT_ADDRESSABLE = (DERIVED, UNREAD, UNKNOWN)


class ResourceError(ValueError):
    pass


class Resource(object):
    """One thing the engine samples while drawing an asset.

    Refuses to construct without an `ownership` in `OWNERSHIP` and without
    `evidence`. The second is the load-bearing one: an ownership claim with no
    stated basis is the shape of every wrong answer this document exists to
    prevent, and `UNKNOWN` is not an excuse to skip it — it still has to say
    what was looked at and did not answer.
    """

    __slots__ = ("name", "role", "ownership", "source", "mechanism",
                 "consumers", "variant", "evidence", "editable", "detail")

    def __init__(self, name, role, ownership, evidence, source=None,
                 mechanism=None, consumers=None, variant=None, editable=False,
                 detail=None):
        if ownership not in OWNERSHIP:
            raise ResourceError(
                "%r is not an ownership state; the seven are %s"
                % (ownership, ", ".join(OWNERSHIP)))
        if not evidence:
            raise ResourceError(
                "%s (%s) states no evidence. An ownership claim with no basis "
                "is how a shared texture comes to be presented as the "
                "asset's own." % (name, ownership))
        if ownership in REACHES_OTHERS and consumers is None:
            raise ResourceError(
                "%s is %s and names no consumers. 'this is shared' is not a "
                "warning a modder can act on; say who else reaches it."
                % (name, ownership))
        if ownership == VARIANT_SPECIFIC and not variant:
            raise ResourceError(
                "%s is VARIANT-SPECIFIC and does not say which axis moves "
                "(title, platform, build, revision)." % name)
        if editable and ownership in NOT_ADDRESSABLE:
            raise ResourceError(
                "%s is %s and cannot be editable: there is nothing to address."
                % (name, ownership))
        self.name = name
        self.role = role
        self.ownership = ownership
        self.evidence = evidence
        self.source = source
        self.mechanism = mechanism
        self.consumers = consumers
        self.variant = variant
        self.editable = bool(editable)
        self.detail = detail

    @property
    def local(self):
        return self.ownership == LOCAL

    def _consumer_phrase(self):
        if isinstance(self.consumers, int):
            return "%d asset%s" % (self.consumers,
                                   "" if self.consumers == 1 else "s")
        if isinstance(self.consumers, str):
            return self.consumers
        names = list(self.consumers or ())
        if len(names) <= 4:
            return ", ".join(names)
        return "%s and %d more" % (", ".join(names[:4]), len(names) - 4)

    def warning(self):
        """The sentence to show before an edit, or None when there is none.

        Only `SHARED` and `GLOBAL` produce one — a `LOCAL` edit reaches
        nobody, and warning about it would be the banner-on-the-ordinary-case
        that users learn to dismiss.
        """
        if self.ownership not in REACHES_OTHERS:
            return None
        where = (" in %s" % self.source) if self.source else ""
        return ("%s is a %s texture%s, reached by %s. Editing it changes every "
                "one of them." % (self.name, self.ownership.lower(), where,
                                  self._consumer_phrase()))

    def __repr__(self):
        return "<Resource %s %s>" % (self.name, self.ownership)


class Provenance(object):
    """Every resource one asset can sample, and the questions about the set."""

    def __init__(self, subject, resources, notes=()):
        self.subject = subject
        self.resources = list(resources)
        self.notes = list(notes)

    def __iter__(self):
        return iter(self.resources)

    def __len__(self):
        return len(self.resources)

    def by_ownership(self, state):
        return [r for r in self.resources if r.ownership == state]

    def local(self):
        return self.by_ownership(LOCAL)

    def warnings(self):
        return [w for w in (r.warning() for r in self.resources) if w]

    def editable(self):
        return [r for r in self.resources if r.editable]

    def problems(self):
        """Contradictions in the model itself. Empty is the healthy answer.

        Same intent as `assetcapability.Capability.problems` and written for
        the same reason: the first run of that one caught three modeling
        errors in the hand that wrote it.
        """
        bad = []
        seen = set()
        for r in self.resources:
            key = (r.name, r.role)
            if key in seen:
                bad.append("%s/%s is listed twice; a resource has one row"
                           % (r.name, r.role))
            seen.add(key)
            if r.ownership in REACHES_OTHERS and not r.source:
                bad.append("%s is %s and names no file it lives in"
                           % (r.name, r.ownership))
            if r.ownership == LOCAL and r.consumers not in (None, 1):
                bad.append("%s is LOCAL and claims %r consumers; a local "
                           "resource has exactly one"
                           % (r.name, r.consumers))
        if not self.resources:
            bad.append("%s lists no render resources at all -- an asset that "
                       "draws samples something" % self.subject)
        return bad

    def __repr__(self):
        return "<Provenance %s, %d resources>" % (self.subject,
                                                  len(self.resources))


def table(prov):
    """The provenance as rows, for a report or a panel. Renders nothing."""
    rows = []
    for r in prov:
        rows.append(collections.OrderedDict([
            ("resource", r.name),
            ("role", r.role),
            ("owner", r.ownership),
            ("source", r.source or ""),
            ("mechanism", r.mechanism or ""),
            ("shared with", "" if r.consumers is None
             else r._consumer_phrase()),
            ("variant", r.variant or ""),
            ("editable", "yes" if r.editable else "no"),
        ]))
    return rows

r"""
srcsdk.model.b3roster — `PVEH/VLIST.BIN`, the Generation 2 vehicle roster.

    read(blob) -> Roster          every slot, decoded
    add(blob, name, template=..)  -> new bytes, one more vehicle

**A vehicle is a name, not a slot.** `VLIST.BIN` stores a 64-bit `CGtID` per
vehicle and every consumer builds its own key from it: the asset path is
`"pveh/" + name[0:4] + "/" + name[4:]`, the parameter path is
`"../Export/ValueDB/VehiclePhysics/" + name + ".cfg"`, and the class is a
`strncmp` chain over nine four-character literals. Nothing is indexed by
position, so a vehicle added at the end of the array is a first-class member of
its class — measured, built and driven
(`B3_IMPORTED_VEHICLE_IDENTITY.md`, `B3_COMPCAR20_PROTOTYPE.md`).

The layout, and how the capacity was proven
-------------------------------------------
**4,096 bytes in Burnout 3 (107 vehicles) and in Burnout Revenge (123), with
every array at the same offset in both.** So the file is a fixed arena and the
count at +4 says only how many slots are *used*.

    +0     u32       6 on Burnout 3, 9 on Revenge                    [UNK]
    +4     u32       vehicles used
    +8     u32[128]  1 = drivable (a .BGV), 0 = traffic (a .BTV)
    +520   u32[128]  1 on every drivable, 4 on every traffic vehicle
    +1032  u64[128]  the CGtID -- the vehicle's whole identity
    +2056  u32[128]  0 on every drivable, a per-vehicle value on traffic [UNK]
    +2568  u32[128]  20000 typical, 0 on traffic                        [UNK]
    +3080  u32[128]  107 distinct values over 107 vehicles, none zero   [UNK]
    +3592  504 B     a run byte-identical in BOTH games, so not per-file

*Named 2026-11-12; the table above is kept as first written.* **+0 is
`mnVersionNumber` and +4 is `mnVehicleCount`.** Revenge's 2005-07-14 `.mdebug`
(`mdebug/gen3_mdebug.sqlite`) declares `CB4VehicleList`, 4,096 bytes, with
`mnVersionNumber` at +0 and `mnVehicleCount` at +4 (decoded), then
`mabVehicleIsDriveable[128]` +8, `maeRaceCarRanks[128]` +520,
`maVehicleIDs[128]` +1032, `manVehicleMaxCrashScore[128]` +2056,
`manVehicleGrudgePoints[128]` +2568, `manVehiclePrice[128]` +3080,
`man8VehicleDefaultColour[128]` +3592, and `mau8Pad[376]` +3720. Burnout 3's
own assert tables (`B3DEBUG.AST` and `B3INTERN.AST`, 2004-06-08 prototype;
observed) hold `mVehicleList.mnVersionNumber == knB3VehicleListVersionNumber`
and `mVehicleList.mnVehicleCount <= knB3GameMaxVehicles`, so both members
exist under those names in Burnout 3; that they sit at +0 and +4 there is
**inferred** from Revenge's layout and the arrays sharing every offset. The 6
and the 9 are therefore list versions, and the word behaves like one: over
the held 4,096-byte lists it is 6 on 21 of 21 Burnout 3 files and, on
Revenge, 7 on 12 and 9 on 12 (observed 2026-11-12), so it moved within one
title, which a per-title constant would not. **Revenge's names for
+2056, +2568, and +3080 are not carried to Burnout 3**: no Burnout 3 debug
record names those arrays, and `manVehicleGrudgePoints` at +2568 disagrees
with the crash-score reading decoded from Burnout 3's own consumers below.

Each array's tail beyond the count holds uninitialized junk and the junk stops
exactly where the next array starts — after **21** spare slots in Burnout 3
and **5** in Revenge, at the same boundary. One build would only have shown
"some junk"; two counts pin the stride at 128.

**+520 and +2568, decoded from their consumers (RC24, audit F12).** Read
off the NTSC-U executable `SLUS_210.50` with the function names of the
community symbol map for the PAL build, whose addresses match
(*rc24/b3/evidence/F12_VLIST.txt*, `rc24/b3/tools/f12_vlist.py`):

* **+520 is `EB3BoostBarSize`, and retail ignores it.** Its one reader is
  `CB3VehicleList::GetVehicleBoostBarSize` (0x251EA0, `lw v0,520(v0)`), whose
  one call site (0x15C380, `CB3Score::Prepare`) passes the value as the
  argument of `CB3Burn::Prepare(EB3BoostBarSize)` (0x14E500) -- which never
  reads it: it zeroes its size index at +48, reads the three boost tables at
  index 0, and sets the index to 2 only on an unrelated check (decoded, this
  project's MIPS reader). No absolute reference to the array exists
  (`lui 0x52` + `0x88A8` scanned: none). So the 0/1/2/3 the drivable cars
  carry (1 on 59 of 67, 2 on 6, 0 and 3 once each; 4 on all 40 traffic) are
  **inert in the retail game**; copying the template's stays harmless.
* **+2568 is the vehicle's crash-score value, and two systems read it.**
  `CB3CrashScore` (0x3CD4D0..0x3CD5D0) finds a crashed vehicle's slot by its
  `CGtID` and stores `+2568[slot]` into its per-car score table (+288), and
  `CB3TrafficSystem::GenerateInitialTraffic` copies `+2568[slot]` for every
  traffic type it spawns (six reads, 0x165EF0..0x166140). Values: 20,000 on
  47 of 67 drivable cars, 25,000 on 16 (every class's tenth car among them),
  22,000 / 30,000 / 35,000 once or twice; traffic 4,500 (small cars) to
  110,000 (heavy trucks), 0 on five special traffic types. That it is the
  dollar value Crash mode scores is **inferred** from the consumer's name and
  the ordering of the values; what one unit is worth on screen is
  unmeasured. The template's value is copied, so an added car scores like
  the car it is modeled on. Revenge names the array
  `manVehicleGrudgePoints`; the Burnout 3 semantics come from Burnout 3's own
  readers, not from that name.

> *Corrected 2026-10-06 (RC24).* `Reversing/Documentation/
> B3_VEHICLE_CONSUMER_MAP.md` counts **0** loads of +2568 because it counted
> displacement loads; the readers above address the array absolutely, and
> the count over that space is seven.

**128 is the array stride and is NOT "the capacity".** Whether the front end
tolerates a count above 107 is a separate question and is unmeasured; what is
measured is that 108 works, because a vehicle was added at slot 107 and driven.

What `add` writes, and what it copies
-------------------------------------
The identity is derived from the name and everything else is **copied from a
template slot the caller names** — ordinarily the donor whose container the new
vehicle wears. Three of the six arrays are unresolved, and a value invented for
an unresolved field is a value nobody can check; a value the target itself
wrote for a car of the same class is one somebody can at least attribute.

**The copy has one stated cost.** `+3080` holds 107 distinct values over 107
vehicles, so copying a template's duplicates it. Nothing in this project knows
what that field is for, so nothing here can say whether a duplicate matters --
it is reported by `Addition.duplicated`, never smoothed over.

Stdlib-only.
"""
import collections
import struct

from ..core import gtid


class RosterRefused(ValueError):
    """An edit this module will not perform, carrying the reason."""


#: The file is this long in both games measured, and the arrays below tile it.
SIZEOF = 4096
#: Slots per array. **The stride, not a stated capacity.** See the docstring.
SLOTS = 128

OFF_UNKNOWN0 = 0
#: `mnVersionNumber` (named 2026-11-12; see the docstring). `OFF_UNKNOWN0` is
#: kept because callers import it.
OFF_VERSION = OFF_UNKNOWN0
#: `mnVehicleCount`.
OFF_COUNT = 4
#: The compiler's names for the two header words, by offset (decoded from the
#: Revenge `.mdebug`; observed in Burnout 3's assert text).
HEADER_MEMBERS = ((OFF_VERSION, "mnVersionNumber"),
                  (OFF_COUNT, "mnVehicleCount"))
OFF_DRIVABLE = 8
OFF_KIND = 520
OFF_ID = 1032
OFF_TRAFFIC_KEY = 2056
OFF_SCALAR = 2568
OFF_PER_VEHICLE = 3080
OFF_TAIL = 3592

#: `(name, offset, format)` for the five 32-bit arrays, in file order. Kept as
#: data so a reader and a writer cannot disagree about which array is where.
U32_ARRAYS = (
    ("drivable", OFF_DRIVABLE),
    ("kind", OFF_KIND),
    ("traffic_key", OFF_TRAFFIC_KEY),
    ("scalar", OFF_SCALAR),
    ("per_vehicle", OFF_PER_VEHICLE),
)

#: The three arrays no measurement in this project explains. Named so that a
#: caller can see what it is copying rather than trusting a function.
UNRESOLVED = ("traffic_key", "scalar", "per_vehicle")

#: A `.BGV` is drivable and a `.BTV` is not, on 107 of 107.
DRIVABLE = 1
TRAFFIC = 0


class Vehicle(object):
    """One roster slot."""

    __slots__ = ("index", "id", "name") + tuple(n for n, _o in U32_ARRAYS)

    def __init__(self, index):
        self.index = index
        self.id = 0
        self.name = ""
        for n, _o in U32_ARRAYS:
            setattr(self, n, 0)

    @property
    def is_drivable(self):
        return self.drivable == DRIVABLE

    @property
    def class_name(self):
        """The first four characters of the name. **Not a stored field.**"""
        return self.name[:4]

    def as_dict(self):
        return collections.OrderedDict(
            (k, getattr(self, k)) for k in self.__slots__)

    def __repr__(self):
        return "<Vehicle %d %s%s>" % (self.index, self.name,
                                      "" if self.is_drivable else " (traffic)")


class Roster(object):
    """A decoded `VLIST.BIN`."""

    __slots__ = ("blob", "word0", "count", "vehicles")

    def __init__(self, blob):
        self.blob = blob
        self.word0 = 0
        self.count = 0
        self.vehicles = []

    @property
    def version(self):
        """`mnVersionNumber`, the word at +0: 6 on Burnout 3, 9 on Revenge.

        The same value as `word0`, which keeps its name for callers.
        """
        return self.word0

    def by_name(self, name):
        for v in self.vehicles:
            if v.name == name.upper():
                return v
        return None

    def of_class(self, four):
        return [v for v in self.vehicles if v.class_name == four.upper()]

    @property
    def free_slots(self):
        return SLOTS - self.count

    def as_dict(self):
        return collections.OrderedDict([
            ("word0", self.word0), ("count", self.count),
            ("slots", SLOTS),
            ("vehicles", [v.as_dict() for v in self.vehicles])])

    def __repr__(self):
        return "<Roster %d of %d slots used>" % (self.count, SLOTS)


def read(blob):
    """Decode `VLIST.BIN`. Reads only."""
    if len(blob) != SIZEOF:
        raise RosterRefused(
            "a vehicle list is %d bytes in both games measured and this is %d; "
            "the arrays are at fixed offsets and a different length means a "
            "layout this module has not seen" % (SIZEOF, len(blob)))
    out = Roster(bytes(blob))
    out.word0 = struct.unpack_from("<I", blob, OFF_UNKNOWN0)[0]
    out.count = struct.unpack_from("<I", blob, OFF_COUNT)[0]
    if not 0 < out.count <= SLOTS:
        raise RosterRefused(
            "the count is %d and the arrays hold %d slots" % (out.count, SLOTS))
    ids = struct.unpack_from("<%dQ" % SLOTS, blob, OFF_ID)
    cols = dict((n, struct.unpack_from("<%dI" % SLOTS, blob, o))
                for n, o in U32_ARRAYS)
    for i in range(out.count):
        v = Vehicle(i)
        v.id = ids[i]
        v.name = gtid.decode(ids[i])
        for n, _o in U32_ARRAYS:
            setattr(v, n, cols[n][i])
        out.vehicles.append(v)
    return out


class Addition(object):
    """What adding one vehicle changes, before a byte moves."""

    __slots__ = ("name", "id", "index", "template", "count_before",
                 "count_after", "copied", "duplicated", "derived", "spans")

    def __init__(self, name):
        self.name = name
        self.id = 0
        self.index = -1
        self.template = None
        self.count_before = 0
        self.count_after = 0
        #: `{array: value}` taken from the template rather than derived.
        self.copied = collections.OrderedDict()
        #: Arrays whose copied value now occurs twice in the file.
        self.duplicated = []
        #: `{array: (value_the_template_had, value_written)}` for arrays the
        #: caller asked to keep unique. Empty unless `unique` was passed.
        self.derived = collections.OrderedDict()
        #: `[(offset, bytes)]` — the whole edit, in file order.
        self.spans = []

    @property
    def bytes_changed(self):
        return sum(len(b) for _o, b in self.spans)

    def as_dict(self):
        out = collections.OrderedDict()
        for k in ("name", "id", "index", "count_before", "count_after",
                  "duplicated"):
            out[k] = getattr(self, k)
        out["template"] = None if self.template is None else self.template.name
        out["copied"] = dict(self.copied)
        out["spans"] = [(o, len(b)) for o, b in self.spans]
        out["bytes_changed"] = self.bytes_changed
        return out

    def __repr__(self):
        return "<Addition %s at slot %d>" % (self.name, self.index)



def addition_refusal(blob, name):
    """Why `name` may not be ADDED to this roster, or `""`. Reads only.

    **The one statement of the rule**, and it exists because the rule had no
    statement anything could ask — only two places that raised it. Measured
    2026-08-31 on `SRC-RC11-PRODUCT-INTERNAL`: `modexport.export` wrote a
    690,363-byte `.bpatch` adding `MSCLCAR1` with `problems()` reporting
    nothing, and `modcompose --plan` then died with an uncaught
    `CarComposeRefused: MSCLCAR1 is already in the shipped roster`. The
    writer could not consult what the composer consults, because
    `Descriptor` carried no `build_root` and `problems()` was structurally
    incapable of asking any question about the build.

    Defect C-5 had been closed by **deleting the ADDITIVE radio button**, and
    C-13 by adding a roster check **inside the branch that deletion made
    unreachable** — so one fix disabled the other in the same sprint.
    *Removing a control is not removing a capability*: nothing that reaches
    the writer programmatically passes through a widget.

    Answering `""` for an unreadable roster would be the wrong direction --
    a template cannot be verified against a build nobody named, and writing a
    patch on that basis moves the refusal to a stranger's machine — so the
    caller that owns a path refuses when it cannot read one.
    """
    try:
        roster = read(blob)
    except RosterRefused as exc:
        return str(exc)
    slot = roster.by_name((name or "").upper())
    if slot is None:
        return ""
    return ("%s is already in the shipped roster at slot %d"
            % (name.upper(), slot.index))


def plan_add(blob, name, template, drivable=True, unique=()):
    """What adding `name` after the last used slot would write. Reads only.

    `template` is a vehicle **name already in the roster**, and every array
    this module does not derive is taken from it. Passing a name rather than a
    row is deliberate: the caller has to say which shipped vehicle the new one
    is being modeled on, and that statement lands in the record.

    `unique` names unresolved arrays whose copied value must not already occur
    in the file. **This is not a guess at what the field means — it is the
    one property of it that has been measured.** `+3080` holds 128 distinct
    values over 128 slots in every shipped build, so a duplicate is a state
    the target never ships, and the first car authored here was the only
    collision anywhere in the arena. What the field is *for* is still unknown
    and `duplicated` still reports; what `unique` buys is that the file keeps
    an invariant the game's own data keeps.

    The replacement is derived from the vehicle's **own** CGtID — folded to
    32 bits and advanced until free — so it is reproducible from the name and
    attributable to this tool. Sixty-four hash candidates over eight
    algorithms and seven string forms were tried against the shipped pairs and
    none reproduces a single one, so **Criterion's own derivation is not known
    and this does not claim to be it.**
    """
    roster = read(blob)
    name = name.upper()
    why = addition_refusal(blob, name)
    if why:
        raise RosterRefused(why)
    src = roster.by_name(template)
    if src is None:
        raise RosterRefused(
            "%s is not in this roster, so there is nothing to copy the "
            "unresolved arrays from and this module authors none of them"
            % template)
    if roster.count >= SLOTS:
        raise RosterRefused(
            "every one of the %d array slots is used" % SLOTS)
    try:
        ident = gtid.encode(name)
    except ValueError as exc:
        raise RosterRefused(
            "%r is not expressible as a CGtID: %s. The alphabet is %r"
            % (name, exc, gtid.ALPHABET))
    if gtid.decode(ident) != name:
        raise RosterRefused(
            "%r encodes to a CGtID that decodes back as %r"
            % (name, gtid.decode(ident)))

    out = Addition(name)
    out.id = ident
    out.index = roster.count
    out.template = src
    out.count_before = roster.count
    out.count_after = roster.count + 1
    i = out.index
    out.spans.append((OFF_COUNT, struct.pack("<I", out.count_after)))
    out.spans.append((OFF_ID + 8 * i, struct.pack("<Q", ident)))
    for n, o in U32_ARRAYS:
        if n == "drivable":
            value = DRIVABLE if drivable else TRAFFIC
        else:
            value = getattr(src, n)
            out.copied[n] = value
        out.spans.append((o + 4 * i, struct.pack("<I", value)))
    seen = dict((n, [getattr(v, n) for v in roster.vehicles])
                for n, _o in U32_ARRAYS)
    for n, o in U32_ARRAYS:
        if n not in unique or n not in out.copied:
            continue
        if out.copied[n] not in seen[n]:
            continue
        taken = set(seen[n])
        value = ((ident >> 32) ^ (ident & 0xFFFFFFFF)) & 0xFFFFFFFF
        while value in taken or value == 0:
            value = (value + 1) & 0xFFFFFFFF
        out.derived[n] = (out.copied.pop(n), value)
        out.spans = [(off, raw) for off, raw in out.spans
                     if off != o + 4 * i]
        out.spans.append((o + 4 * i, struct.pack("<I", value)))
    out.duplicated = [n for n in UNRESOLVED
                      if n in out.copied and out.copied[n] in seen[n]]
    out.spans.sort()
    return out


def apply_add(blob, addition):
    """`blob` with the addition written. Pure; returns new bytes."""
    out = bytearray(blob)
    for offset, raw in addition.spans:
        out[offset:offset + len(raw)] = raw
    return bytes(out)


def add(blob, name, template, drivable=True, unique=()):
    """`(bytes, Addition)` — plan and apply."""
    plan = plan_add(blob, name, template, drivable, unique)
    return apply_add(blob, plan), plan


def validate(before, after, addition):
    """Every invariant, re-derived from the two blobs. `[]` when clean."""
    problems = []
    if len(after) != len(before):
        problems.append("length changed: %d -> %d" % (len(before), len(after)))
        return problems
    allowed = set()
    for offset, raw in addition.spans:
        allowed.update(range(offset, offset + len(raw)))
    stray = sorted(i for i, (x, y) in enumerate(zip(before, after))
                   if x != y and i not in allowed)
    if stray:
        problems.append("%d byte(s) changed outside the plan, first at %d"
                        % (len(stray), stray[0]))
    now = read(after)
    if now.count != addition.count_after:
        problems.append("the count is %d and the plan states %d"
                        % (now.count, addition.count_after))
    v = now.by_name(addition.name)
    if v is None:
        problems.append("%s is not in the roster afterwards" % addition.name)
        return problems
    if v.index != addition.index:
        problems.append("%s landed at slot %d and the plan states %d"
                        % (addition.name, v.index, addition.index))
    was = read(before)
    if [x.name for x in was.vehicles] != [x.name for x in now.vehicles[:-1]]:
        problems.append("an existing roster entry moved or changed name")
    for old, new in zip(was.vehicles, now.vehicles):
        for n, _o in U32_ARRAYS:
            if getattr(old, n) != getattr(new, n):
                problems.append("%s's %s changed" % (old.name, n))
    return problems

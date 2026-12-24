r"""
srcsdk.model.b3cardinality — how many vehicles a Burnout 3 build can hold.

    build = resolve(open("SLUS_210.50", "rb").read())
    limits(build)                        every ceiling, with its owner
    plan(build, [Added("HSPCCAR26"), ...])   the whole edit, for any count

**Burnout 3 has two rosters and only the second one is a limit.**
`PVEH/VLIST.BIN` is a 128-slot arena whose count is data and whose every lookup
is a linear scan (`model.b3roster`). The limit is a *second* roster compiled
into the executable's `.data`: **nine parallel 67-entry tables**, indexed by an
ordinal that a linear scan of the first of them produces.

This module is parametric in the target count. There is no "68 case": the same
storage planner decides that `67 * 4 = 268` fits the 272 bytes the linker
allocated and that `69 * 4 = 276` does not, from the same arithmetic. What
changes with the count is *where the group lives*, and that is decided by
measurement rather than by a constant.

WHY RELOCATION IS CHEAP HERE AND EXPENSIVE ELSEWHERE
----------------------------------------------------
Every reference to the nine tables is a `lui`/`lo` pair and **all of them sit
inside one 1.2 KB block of accessors**. A whole-image materialization census
over `SLUS_210.50` finds 22 into the group and none anywhere else. So moving
the group is a pure address rewrite: no displacement changes, no inserted
instructions, nothing to get subtly wrong.

The per-vehicle *progression* arrays are the opposite. They are member 0 of a
record; the record base is materialized and then indexed with the offsets of
**every other member** — 67, 87, 160, 260, 296, 306, 316, 336, 346 and more --
and the 67-byte arrays are copied between records by **unrolled `lq`/`sq`
sequences with the length compiled into the instruction stream** (four 16-byte
moves, then an `lh`, then an `lbu`). Growing them means rewriting displacements
at about a hundred sites and re-emitting eight copy loops whose new length does
not fit the space the old ones occupy. `plan` refuses that and says so, rather
than doing it approximately.

THE HAZARD THAT MAKES THE REFUSAL SAFE
--------------------------------------
`IsVehicleAvailable` is::

    if (!VListContains(id)) return 0;
    ord = VehicleNameOrdinal(id);       /* -1 when the exe roster lacks it */
    if (ord == -1) return 1;            /* a benign default: available     */
    return gUnlockedByOrdinal[ord];     /* a 67-byte array                 */

That `-1` default is why an imported vehicle appears in the front end at all
today. **The moment the vehicle is added to the executable roster the default
stops applying and the read goes one byte past the array**, into the record's
next member. So this is not a ceiling that can be left alone: adding a vehicle
*creates* the out-of-bounds read. `plan` closes it by turning the `!= -1` test
into an unsigned range test — two words, independent of the target count --
which restores the benign default for every ordinal the array does not cover.

The cost is stated, not hidden: **an added vehicle has no persistent unlock
state.** It is always available. `progression="grow"` is the policy that would
buy per-vehicle state, and it refuses.

WHERE THE RELOCATED GROUP LIVES
-------------------------------
Above `_end`. `crt0` clears BSS between two constants it carries, then calls
`SetupHeap(_end, -1)`, so the address space from `_end` to the thread stack is
the kernel heap and **nothing else claims it**. A region appended there is not
zeroed by the BSS clear, which is what lets the group's contents be a static
initializer, and the only edit it costs is the `SetupHeap` base.

Unreferenced ranges *inside* BSS are not an alternative and are not offered:
a gap between two referenced addresses is the interior of an array, and no
census of materialized addresses can tell that apart from free space.

FIVE CLASSES OF CEILING
-----------------------
    SOFT_LIMIT         a value a bigger number would simply fit into.
    PATCHABLE_LIMIT    an instruction or a table this module rewrites.
    FORMAT_LIMIT       a file layout whose offsets are compiled into code.
    ENGINE_HARD_LIMIT  no edit in this module's reach removes it.
    UNKNOWN            nobody has measured it. **Reported, and it refuses**,
                       because a ceiling nobody has measured is not a ceiling
                       anybody may drive through.

Layer 3. Reads content, describes, writes nothing to storage.

Stdlib-only.
"""
import bisect
import collections
import re
import struct

from ..core import gtid

__all__ = [
    "SOFT_LIMIT", "PATCHABLE_LIMIT", "FORMAT_LIMIT", "ENGINE_HARD_LIMIT",
    "UNKNOWN", "CLASSES", "SHIPPED_COUNT", "GROUP", "CLASS_NAMES",
    "VLIST_SLOTS", "FRONTEND_LIST", "FAILURE_STRING",
    "CardinalityRefused", "Table", "Build", "Limit", "Owner", "Edit", "Added",
    "Plan", "resolve", "limits", "owners", "plan", "region_layout", "apply",
]

SOFT_LIMIT = "SOFT_LIMIT"
PATCHABLE_LIMIT = "PATCHABLE_LIMIT"
FORMAT_LIMIT = "FORMAT_LIMIT"
ENGINE_HARD_LIMIT = "ENGINE_HARD_LIMIT"
UNKNOWN = "UNKNOWN"
CLASSES = (SOFT_LIMIT, PATCHABLE_LIMIT, FORMAT_LIMIT, ENGINE_HARD_LIMIT,
           UNKNOWN)

#: What every retail Burnout 3 build ships. Not a limit — a measurement, and
#: `resolve` re-derives the roster from the file rather than trusting this.
SHIPPED_COUNT = 67

#: The string id the engine's own accessors return on their failure path. A
#: vehicle with no authored name displays it, which is how `UNKNOWN TRACK`
#: came to be the name of an imported car.
FAILURE_STRING = 1279

#: The nine tables, in the order the linker laid them out, with the element
#: width and what an entry means. Only `maCarID` keeps a name Criterion wrote.
GROUP = (
    ("maCarID", 8, "the vehicle's CGtID; a linear scan of it IS the ordinal"),
    ("carClass", 4, "0..6, the class index the front end groups by"),
    ("strA", 4, "display name, upper case"),
    ("strB", 4, "display name, title case"),
    ("t4kind", 4, "unlock-condition kind, 1..14"),
    ("t5param", 4, "unlock-condition parameter: an index into a 26-entry event "
                   "table when the kind is 1 or 2, a raw value otherwise"),
    ("strC", 4, "unlock description"),
    ("strD", 4, "unlock short label"),
    ("tuning", 8, "two floats: the vehicle's explosion STRENGTH and RADIUS -- "
                  "see BLAST_TIERS"),
)

#: What the two floats in `tuning` actually are, read off their only consumer.
#:
#: **The description above used to say *"the skill threshold and the score
#: scale"*, and that was a guess.** Two accessors in Burnout 3 retail NTSC-U --
#: `0x003EAD60` returning the second float and `0x003EADD0` returning the first
#: -- linear-scan `maCarID` for a `CGtID` and index this table by the ordinal.
#: Each has exactly one caller, at `0x001B36E4` and `0x001B36F4`, inside one
#: 997-instruction function, and that function is an **area-of-effect impulse**
#: over up to 254 world entities:
#:
#:     for each of 254 entities, alive and not already flagged:
#:         d = |entity.position - source.position|          (vsqrt)
#:         if d < RADIUS:
#:             f = clamp((1 - d / RADIUS) * 2.0, 0.0, 1.0)
#:             impulse = 1600.0 * STRENGTH * f / entity.mass
#:             apply along normalize(entity.position - source.position)
#:
#: `1.0` and `2.0` are `lui 0x3F80` / `lui 0x4000` at `0x001B3874`/`0x001B3878`,
#: the clamp bounds are `mtc1 $zero` and `lui 0x3F80` at `0x001B2D80`/
#: `0x001B2D6C`, and `1600.0` is `lui 0x44C8` at `0x001B3898`. So the falloff is
#: full strength inside half the radius and linear to zero at the radius.
#:
#: The roster corroborates the reading and no other reading explains it: every
#: ordinary car is `(2.0, 15.0)`, **every class's own `*CAR10`** — the car each
#: class unlocks last — is `(2.5, 25.0)` on 5 of the 6 classes that have one,
#: and the heavy class scales with size, `HEVYCAR1..3` 2.5, `4..6` 3.0, `7..10`
#: 3.5 and `HEVYCAR36` **4.5 / 65.0**, the largest vehicle in the game.
#:
#: And the two floats are one parameter: **`radius = 20 * strength - 25` on all
#: five shipped pairs**, with no exception.
BLAST_TIERS = ((2.0, 15.0), (2.5, 25.0), (3.0, 35.0), (3.5, 45.0),
               (4.5, 65.0))

#: What the accessors return for a vehicle the 67-entry roster does not name.
#: **Not garbage**: both end `if (ordinal == -1) return 0.0f` (`mtc1 $zero,
#: $f0` at `0x003EAE2C`), so an imported vehicle's blast has strength 0 and
#: radius 0. Nothing is read out of bounds, nothing faults — the effect is
#: simply inert, and `d < 0.0` is false for every entity.
BLAST_WHEN_UNROSTERED = (0.0, 0.0)

#: The impulse the consumer computes, restated as constants so a caller can
#: reproduce it rather than re-deriving it from prose.
BLAST_IMPULSE_SCALE = 1600.0
BLAST_FALLOFF_GAIN = 2.0
BLAST_FALLOFF_CLAMP = (0.0, 1.0)


def blast_default(name):
    """The `(strength, radius)` the shipped roster gives a name of this shape.

    A class's `*CAR10` is that class's last unlock and every one of them is one
    tier up; `HEVY` scales by index. Anything else takes the base tier, which
    is what 55 of the 67 shipped vehicles carry.

    This is a **default an author may override**, not a derivation of the value
    from the model: nothing in a `.bgv` states a blast radius, so the pair is
    an authored parameter with a measured range.
    """
    # **The progression is a fact about the shipped roster**, so the shape
    # this reads is the shipped one. `MSCLGT40` is a legal id the engine can
    # address and is not on any progression — it takes the base tier, which
    # is what `name_note` tells the author.
    if not SHIPPED_NAME_RE.match(name or ""):
        return BLAST_TIERS[0]
    cls, num = name[:4], int(name[7:])
    if cls == "HEVY":
        # `HEVYCAR36` is the largest vehicle in the game and the **only**
        # vehicle at the top tier. It does not sit on the 1–3 / 4–6 / 7–10
        # progression — its index is not even in that range — so it is a
        # named exception rather than an extrapolation, and a heavy the roster
        # has never seen takes the highest tier the progression actually
        # reaches. Guessing the outlier for an unknown index would hand a new
        # truck the biggest blast in the game on the strength of one car.
        if num == 36:
            return BLAST_TIERS[4]
        return BLAST_TIERS[min(1 + max(num - 1, 0) // 3, 3)]
    if num == 10:
        return BLAST_TIERS[1]
    return BLAST_TIERS[0]

#: The four-character class prefixes in class-index order, derived from the
#: shipped roster. `resolve` checks the derivation against the file.
CLASS_NAMES = ("COMP", "MSCL", "CUPE", "SPRT", "SUPR", "HSPC", "HEVY")

#: The twelve unlock kinds, `{kind: (what the parameter is, the shipped
#: sentence, how many of the 67 use it)}`.
#:
#: **Named from the game's own strings, not inferred.** Every shipped vehicle
#: carries an unlock kind, a parameter, and two string ids the front end
#: prints; reading those strings out of `GLOBALUS.BIN` names each kind
#: outright.
UNLOCK_KINDS = {
    1: ("16 + the car's class index",
        "AWARDED AT START OF <SERIES> SERIES", 15),
    2: ("an index into the 26-entry event table",
        "AWARDED FOR GOLD IN <EVENT>", 21),
    4: ("Burnout points", "AWARDED AT <n> BURNOUT POINTS", 5),
    5: ("takedowns", "AWARDED AT <n> TAKEDOWNS", 5),
    6: ("gold medals", "AWARDED FOR <n> GOLD MEDALS", 5),
    7: ("nothing; it is 0", "COLLECT ALL RACE GOLD MEDALS", 1),
    8: ("nothing; it is 0", "COLLECT ALL CRASH GOLD MEDALS", 1),
    10: ("crash-mode dollars", "AWARDED AT $<n> IN CRASH MODE", 10),
    11: ("nothing; it is 0", "COLLECT ALL SIGNATURE TAKEDOWNS", 1),
    12: ("nothing; it is 0", "COLLECT ALL TAKEDOWN TROPHIES", 1),
    13: ("nothing; it is 0", "COLLECT ALL SPECIAL EVENT POSTCARDS", 1),
    14: ("nothing; it is 0", "COLLECT ALL CRASH HEADLINES", 1),
}

#: Kind 1's parameter, on all 15 vehicles that use it: COMP 16 .. SUPR 20.
UNLOCK_SERIES_BASE = 16

#: **What the kind gates for an ADDED vehicle: nothing.** `plan` refuses to
#: grow the 67-byte `gUnlockedByOrdinal` array and converts the `!= -1` test
#: into an unsigned range test instead, so an ordinal at or past 67 takes the
#: benign default and the car is always available. The kind and parameter
#: choose the sentence the chooser prints beside it and decide nothing else.
UNLOCK_IS_COSMETIC_FOR_ADDED = True


#: What a descriptor that states no unlock still gets. **Kind 10 is the
#: crash-mode dollar threshold, so this reads "awarded at $10 in crash mode"**
#: -- an unrelated stock bucket, reused because it was the first thing to
#: hand, and harmless because the field gates nothing for an added car.
#:
#: **It stays the default deliberately.** Every package published before
#: `unlock` was declarable states nothing, so changing what "nothing" means
#: would silently reinterpret them: the shipped three-car release reproduces
#: `TEST-0086` byte for byte, and it does so through this value. A new car
#: gets `unlock_recommended` instead, stated explicitly by the authoring
#: surface, which is a decision recorded in the package rather than a default
#: that moved underneath it.
LEGACY_UNLOCK = (10, 10)


def unlock_recommended(name):
    """`(kind, parameter)` the authoring surface states for a NEW vehicle.

    **Kind 1, `16 + class`** — *"awarded at start of <series>"*, which is the
    game's own idiom for a car you have from the moment its series opens, and
    is true of an added car because nothing gates one.

    Not the default: see `LEGACY_UNLOCK` for why an existing package must keep
    meaning what it meant.
    """
    if name_refusal(name):
        return (1, UNLOCK_SERIES_BASE)
    return (1, UNLOCK_SERIES_BASE + CLASS_NAMES.index(name[:4]))

#: The alignment the linker gave every object in the group: `67 * 4 = 268` was
#: allocated 272 and `67 * 8 = 536` was allocated 544.
ALIGN = 16

#: `VLIST.BIN`'s array stride. The file's array offsets are compiled into
#: instruction displacements (`ld $v0, 1032($a0)`), so this is a layout the
#: executable asserts rather than a header field.
VLIST_SLOTS = 128

#: Vehicles one car-chooser ROW holds. **The value is unchanged and its
#: justification is corrected (2026-08-22).** This said `u64 list[20]`, which
#: is the shape of the opponent picker's stack buffer at `0x0030B6E0` and not
#: of the chooser: the chooser's entry stride is **12**, measured at
#: `0x0042B988`, and the 20 comes from its clear loop's `slti $v1, $a1, 20` at
#: `0x0042B80C`, which puts row 2 at `+240`. `model.b3series` holds the whole
#: address map and asserts this constant against it.
FRONTEND_LIST = 20

#: Where the thread stack starts, from `crt0`'s own `SetupThread` argument.
#: The kernel heap runs from `_end` to here.
STACK_BASE = 0x01FF0000

#: Unlock kinds whose parameter is an *index* rather than a value. `0x003EAF00`
#: reads `t5param[ord]` as an index into a 26-entry event table when the kind
#: is 1 or 2 and returns it raw otherwise, so a kind-1 parameter of 10,000 is
#: not a threshold — it is a read four hundred entries past that table.
EVENT_KEYED_UNLOCKS = (1, 2)
#: Entries in the event table the two kinds above index. Read from the loop
#: that registers it (`slti $v1, $s0, 26`).
EVENTS = 26

#: The shape **every shipped name has**: four capitals, `CAR`, one or two
#: digits — 107 of 107 in retail `PVEH/VLIST.BIN`, drivable and traffic
#: alike. This is a description of the roster Criterion authored, and its job
#: here is to **recognize** that roster: `roster_in` scans an executable for a
#: run of 67 consecutive CGtIDs and this pattern is what makes the scan
#: discriminating enough to have one answer.
#:
#: **It is not the language the engine can address**, and conflating the two
#: is what this constant used to do. Every shipped name having two digits is a
#: fact about 107 cars; it says nothing about the 108th. See `NAME_RE`.
SHIPPED_NAME_RE = re.compile(r"^[A-Z]{4}CAR[0-9]{1,2}$")

#: Characters a stem may hold. ISO 9660 Level 1 d-characters, which is what
#: the disc actually uses: over all 778 files of SLUS-21050 the longest stem
#: is 8 and the longest extension is 3, and every one is upper case.
_STEM_RE = re.compile(r"^[A-Z0-9_]+$")

#: How many characters `name[4:]` may hold. **Two independent mechanisms give
#: the same number**, which is why it is trustworthy rather than a guess:
#:
#: * a CGtID holds twelve characters (`core.gtid.LENGTH`, `40**12 < 2**64`),
#:   and the class takes four — so eight;
#: * the stem *is* the filename on disc, `/PVEH/<class>/<stem>.BGV`, and the
#:   disc is ISO 9660 Level 1 throughout — so eight.
#:
#: Nothing in between binds. The engine's own path builder, `BuildVehiclePath`
#: at `0x00251F40`, decodes the id into a thirteen-byte stack buffer, trims
#: trailing spaces by scanning `[4, 12)`, and appends `name[0:4]`, `"/"` and
#: `name[4:]`. A full twelve-character name finds no space in that scan and is
#: never terminated by the loop — but `GtIDUnCompress` at `0x0021ADF0` has
#: already written `sb $zero, 12($s1)`, so twelve is handled and not an
#: overrun. That instruction is the reason this bound is 8 and not 7.
STEM_MAX = gtid.LENGTH - 4

#: Stems Windows cannot hold, whatever the game thinks. The disc path becomes
#: a real file on the author's machine before it becomes a sector, and
#: `PVEH/MSCL/CON.BGV` is a device on every Windows host. The panel used to
#: accept `MSCLCON`, and the build died deep in the writer.
RESERVED_STEMS = frozenset(
    ("CON", "PRN", "AUX", "NUL")
    + tuple("COM%d" % n for n in range(1, 10))
    + tuple("LPT%d" % n for n in range(1, 10)))

#: The language the **engine** can address, exported. A disc path is composed
#: from a car id — `/PVEH/<id[:4]>/<id[4:]>.BGV` — so the composer has to be
#: able to check the shape at PLAN time rather than discovering it when
#: `Added` raises out of `author()`. One owner, several readers.
#:
#: Wider than `SHIPPED_NAME_RE` on purpose. See `name_refusal` for what each
#: half of this is measured against, and `name_note` for the shipped
#: convention, which is an observation and not a rule.
NAME_RE = re.compile(r"^[A-Z]{4}[A-Z0-9_]{1,%d}$" % STEM_MAX)

_NAME_RE = NAME_RE


def name_refusal(name):
    """Why `name` may not be a Burnout 3 car id, or `""`. Reads; never raises.

    **The one statement of the rule.** It had six implementations and one
    owner: this regex, `Added.__init__` below, `compose.b3cars`, a length
    test in `tools.modexport`, and two experiments — while the surface a
    modder actually types into, the Create-vehicle Name box, enforced only
    *length*. So the panel accepted `MSCLGT`, `MSCLCAR123` and `MSCLCON`
    (a Windows reserved device name), reported no identity gap, enabled
    Build, and let the author model the whole car, export it from Blender,
    encode it and add it to `VLIST.BIN` before dying at the very end with
    `CardinalityRefused` — exactly the late, type-named refusal the panel
    was written to remove (defect A-16).

    What each half is measured against
    ----------------------------------
    The rule used to be *"four capitals, CAR, one or two digits"*, and the
    evidence for it was that all 107 shipped names have that shape. **That is
    a description of the roster Criterion authored, not a bound the engine
    imposes**, and reading it as a bound cost seven retail cars: a whole-roster
    census named its clones `SUPRCAR100`..`SUPRCAR106` and the writer refused
    every one, so SUPRCAR3 through SUPRCAR9 went untested behind a refusal
    about a digit count (H-21).

    So each clause below now names a mechanism:

    * **class** — `name[:4]`, because the engine's own `strncmp` chain
      dispatches on exactly four characters;
    * **length** — `STEM_MAX`, which the CGtID's twelve-character capacity
      and the disc's ISO 9660 Level 1 stem *both* give as eight;
    * **alphabet** — ISO 9660 d-characters, which is what all 778 filenames
      on the disc use;
    * **reserved** — a Windows device name, which is about the author's
      machine and is stated as such.

    Nothing here refuses a name for being unlike the shipped ones. That
    observation is `name_note`, it is advisory, and it does not block a build.
    """
    text = "" if name is None else str(name)
    if not text:
        return ("a vehicle needs a name -- it is the whole identity: the "
                "roster stores it, the disc path is built from it, and the "
                "parameter database is keyed on it.")
    if text != text.upper():
        return ("%r has lower case in it. A CGtID's alphabet has no lower "
                "case, so the game would read this as %r."
                % (text, text.upper()))
    if len(text) < 5:
        return ("%r is %d characters. The first four are the class and at "
                "least one more has to name the car within it."
                % (text, len(text)))
    if len(text) > gtid.LENGTH:
        return ("%r is %d characters and a CGtID holds %d -- the id is the "
                "whole identity and there is nowhere else to put the rest. "
                "The class takes four, so the name after it may be %d."
                % (text, len(text), gtid.LENGTH, STEM_MAX))
    if text[:4] not in CLASS_NAMES:
        return ("%r is class %r, and the seven the engine's own strncmp "
                "chain knows are %s"
                % (text, text[:4], ", ".join(CLASS_NAMES)))
    stem = text[4:]
    if not _STEM_RE.match(stem):
        bad = sorted(set(c for c in stem if not _STEM_RE.match(c)))
        return ("%r is the name on disc -- /PVEH/%s/%s.BGV -- and %s cannot "
                "be in a filename there. The disc holds A-Z, 0-9 and _ only, "
                "in all 778 of its files."
                % (stem, text[:4], stem,
                   " or ".join(repr(c) for c in bad)))
    if stem in RESERVED_STEMS:
        return ("%r would be written to /PVEH/%s/%s.BGV, and %s is a device "
                "name on every Windows machine -- the build cannot create "
                "the file even though the game could read it."
                % (text, text[:4], stem, stem))
    return ""


def name_note(name):
    """What is unusual about a legal `name`, or `""`. Never blocks a build.

    **A convention is not a rule, and the difference has to be visible.**
    Every one of the 107 shipped cars is `<CLASS>CAR<n>` with one or two
    digits. A name outside that shape is one the engine can address — the
    class dispatch reads four characters, the path builder appends the rest,
    and every per-vehicle table in the executable is a linear scan keyed on
    the 64-bit id, so nothing anywhere parses the digits — but it is also a
    name no shipped car has, and the defaults derived from the shipped
    progression (`blast_default`) will not recognize it.

    Said, not refused. The author is told what SRC knows and what it is
    guessing, which is the same distinction `authorseverity` draws for the
    rest of the build.
    """
    text = "" if name is None else str(name)
    if name_refusal(text):
        return ""
    if SHIPPED_NAME_RE.match(text):
        return ""
    return ("No shipped car is named this way -- all 107 are <CLASS>CAR<n> "
            "with one or two digits. SRC accepts %s because the engine "
            "addresses a vehicle by its 64-bit CGtID and never parses the "
            "name, but the blast defaults taken from the shipped "
            "progression do not recognise it and it takes the base tier."
            % (text,))

#: A GtID packs its name most-significant-character-first and pads with
#: trailing spaces, so a roster name — seven to nine characters, first
#: character a letter — has its top digit in the letter range and at least
#: three trailing zero digits. Both tests are O(1), which is what makes a
#: whole-image content scan cheap enough to run on every build.
_TOP = 40 ** 11
_TAIL = 40 ** 3
_LETTER_LO = 13                      # 'A' in " -/0123456789ABC..."
_LETTER_HI = 38                      # 'Z'


def _roster_shaped(v):
    """Could this 64-bit value be a `XXXXCARn` GtID, decided by arithmetic?"""
    return v % _TAIL == 0 and _LETTER_LO <= v // _TOP <= _LETTER_HI

_LOAD_STORE = {
    0x20: "lb", 0x21: "lh", 0x23: "lw", 0x24: "lbu", 0x25: "lhu",
    0x27: "lwu", 0x28: "sb", 0x29: "sh", 0x2B: "sw", 0x31: "lwc1",
    0x39: "swc1", 0x37: "ld", 0x3F: "sd", 0x1E: "lq", 0x1F: "sq",
}
_BYTE_LOAD = (0x24, 0x20)
_LUI = 0x0F
_ADDIU = 0x09
_DADDIU = 0x19
_ORI = 0x0D
_JAL = 0x03
_BNE = 0x05
_SLTI = 0x0A
_SLTIU = 0x0B
_SYSCALL = 0x0000000C
_JR_RA = 0x03E00008
_ADDU = 0x21
_DADDU = 0x2D
_SETUP_HEAP = 61
_V0 = 2

#: Displacements that reach the *profile* copy of the per-vehicle arrays. The
#: profile is a heap object, so its base is a pointer and cannot be relocated
#: by rewriting a constant; only these displacements identify it.
_PROFILE_DISP = (1075, 1095, 1105)


class CardinalityRefused(ValueError):
    """An expansion this module will not plan, carrying the reason."""


# --------------------------------------------------------------------------
# the image
# --------------------------------------------------------------------------

class _Image(object):
    """One PT_LOAD, which is what every Burnout 3 PS2 build measured is."""

    def __init__(self, blob):
        if blob[:4] != b"\x7fELF":
            # **Name the file, not the header.** "not an ELF" tells a modder
            # nothing they can act on and nothing about what SRC wanted.
            raise CardinalityRefused(
                "That file is not a PlayStation 2 game executable. SRC needs "
                "the game's own boot program -- the file named after its "
                "serial, like SLUS_210.50, at the top of the game folder.")
        self.blob = blob
        e_phoff, = struct.unpack_from("<I", blob, 28)
        e_phentsize, e_phnum = struct.unpack_from("<HH", blob, 42)
        self.phoff, self.phentsize, self.phnum = e_phoff, e_phentsize, e_phnum
        loads = []
        for i in range(e_phnum):
            o = e_phoff + i * e_phentsize
            t, off, va, pa, fsz, msz, fl, al = struct.unpack_from("<8I", blob, o)
            if t == 1 and fsz:
                loads.append((i, off, va, fsz, msz))
        if len(loads) != 1:
            # **Say what it MEANS, and keep the arithmetic behind it.**
            # A modder reading *"2 loadable segments carry content; this
            # module reads the single-PT_LOAD layout"* has been handed an ELF
            # program-header fact and asked to work out what to do with it.
            #
            # There is only one way a Burnout 3 executable gets a second
            # loadable segment, and this project is the thing that does it:
            # `compose.b3cars` grows the roster tables into one. So the
            # condition is *this game already has cars added to it*, which is
            # a sentence with an action attached, and it is what
            # `base_refusal` has been showing the raw version of.
            #
            # Every retail and prototype Burnout 3 PS2 build measured carries
            # exactly one, so the count is a reliable tell rather than a
            # guess — and the technical text is kept, because a bug report
            # needs it.
            raise CardinalityRefused(
                "This copy of the game already has extra cars added to it, so "
                "SRC cannot use it as a starting point -- building on top "
                "would stack this mod onto the last one instead of replacing "
                "it.\n\n"
                "Start from a clean copy of Burnout 3 and apply the patches "
                "you want to it together.\n\n"
                "Technical detail: the executable carries %d loadable "
                "segments; every unmodified Burnout 3 build has exactly one, "
                "and growing the vehicle roster is what adds the second."
                % len(loads))
        self.seg_index, self.off, self.va, self.fsz, self.msz = loads[0]
        self.words = struct.unpack_from("<%dI" % (self.fsz // 4), blob, self.off)

    def file_offset(self, va):
        return va - self.va + self.off

    def addr(self, index):
        return self.va + index * 4

    def index(self, va):
        return (va - self.va) // 4

    def in_image(self, va, n=1):
        return self.va <= va and va + n <= self.va + self.fsz

    def read(self, va, n):
        o = self.file_offset(va)
        return self.blob[o:o + n]

    def word(self, va):
        return struct.unpack_from("<I", self.blob, self.file_offset(va))[0]

    def u32s(self, va, n):
        return struct.unpack_from("<%dI" % n, self.blob, self.file_offset(va))

    def u64s(self, va, n):
        return struct.unpack_from("<%dQ" % n, self.blob, self.file_offset(va))

    @property
    def bss_start(self):
        return self.va + self.fsz

    @property
    def image_end(self):
        """`_end`: the top of BSS, and where the kernel heap begins."""
        return self.va + self.msz


def _materialise_all(img, window=20):
    """Every `lui` + use pair, as (use_pc, addr, mnemonic, lui_pc).

    One pass over the image. That is how a compiler reaches a static object, so
    this list IS the set of static addresses the code touches — and callers
    filter it by range rather than re-scanning.
    """
    ws = img.words
    n = len(ws)
    out = []
    add = out.append
    for i, w in enumerate(ws):
        if (w >> 26) != _LUI:
            continue
        rt = (w >> 16) & 31
        if rt == 0:
            continue
        hi16 = (w & 0xFFFF) << 16
        for k in range(1, window + 1):
            j = i + k
            if j >= n:
                break
            u = ws[j]
            op = u >> 26
            if op == _LUI and ((u >> 16) & 31) == rt:
                break
            if ((u >> 21) & 31) != rt:
                continue
            if op in (_ADDIU, _DADDIU, _ORI):
                imm = u & 0xFFFF
                if op != _ORI and imm & 0x8000:
                    imm -= 0x10000
                add((img.addr(j), (hi16 + imm) & 0xFFFFFFFF, "addiu",
                     img.addr(i)))
                break
            if op in _LOAD_STORE:
                imm = u & 0xFFFF
                if imm & 0x8000:
                    imm -= 0x10000
                add((img.addr(j), (hi16 + imm) & 0xFFFFFFFF, _LOAD_STORE[op],
                     img.addr(i)))
    return out


def _functions(img):
    """Split the text at `jr $ra` plus its delay slot.

    Crude and sufficient: the only question asked of a function here is which
    static objects it touches, and a boundary off by one instruction cannot
    change that answer for any site this module classifies.
    """
    ws = img.words
    bounds = [0]
    for i, w in enumerate(ws):
        if w == _JR_RA:
            bounds.append(i + 2)
    bounds.append(len(ws))
    return [(img.addr(a), img.addr(b))
            for a, b in zip(bounds, bounds[1:]) if b > a]


def _jal_target(pc, w):
    return (pc & 0xF0000000) | ((w & 0x3FFFFFF) << 2)


def _slot(width, count=SHIPPED_COUNT):
    """Bytes the linker gives a `count`-entry table of this element width."""
    n = width * count
    return (n + ALIGN - 1) // ALIGN * ALIGN


# --------------------------------------------------------------------------
# resolution
# --------------------------------------------------------------------------

Table = collections.namedtuple("Table", "name addr width count meaning")


def _find_group(img):
    """Locate `maCarID` by content: the only run of 67 distinct CGtIDs in the
    image that all decode as `XXXXCARn`. No address constant is involved."""
    b, base = img.blob, img.off
    limit = img.off + img.fsz - 8 * SHIPPED_COUNT
    off = base
    while off < limit:
        v = struct.unpack_from("<Q", b, off)[0]
        if _roster_shaped(v):
            try:
                first = gtid.decode(v)
            except Exception:
                first = ""
            # **The scan is looking for retail's roster, so it looks for
            # retail's shape.** Widening this to the authorable language
            # would make a content scan over 4 MiB match more junk; what is
            # wanted here is the tightest pattern all 107 shipped names obey.
            if SHIPPED_NAME_RE.match(first):
                ids = struct.unpack_from("<%dQ" % SHIPPED_COUNT, b, off)
                names = []
                for x in ids:
                    if not _roster_shaped(x):
                        names = None
                        break
                    try:
                        s = gtid.decode(x)
                    except Exception:
                        names = None
                        break
                    if not SHIPPED_NAME_RE.match(s):
                        names = None
                        break
                    names.append(s)
                if names and len(set(ids)) == SHIPPED_COUNT:
                    return img.va + (off - base), ids, names
        off += 4
    raise CardinalityRefused(
        "no run of %d CGtIDs decoding as XXXXCARn: this is not a Burnout 3 PS2 "
        "executable, or its roster is not %d long"
        % (SHIPPED_COUNT, SHIPPED_COUNT))


class Build(object):
    """One resolved executable: where the roster is and who reaches it."""

    def __init__(self, blob):
        img = _Image(blob)
        self.img = img
        addr, ids, names = _find_group(img)
        self.ids, self.names = ids, names
        tables, cursor = [], addr
        for name, width, meaning in GROUP:
            tables.append(Table(name, cursor, width, SHIPPED_COUNT, meaning))
            cursor += _slot(width)
        self.tables = collections.OrderedDict((t.name, t) for t in tables)
        self.group_start, self.group_end = addr, cursor
        self._check_group()
        self._materialised = _materialise_all(img)
        self.functions = _functions(img)
        self._fstarts = [lo for lo, _hi in self.functions]
        self.refs = self._group_refs()
        self.accessors = self._accessors()
        self._reaching = self._reach()
        self.records = self._records()
        self.sbrk_break = self._sbrk_break()
        self.stored_count = self._stored_count()
        self.count_readers = self._count_readers()
        self.available_site = self._available_site()
        self.bounds = self._bounds()

    # -- checks ------------------------------------------------------------
    def _check_group(self):
        img = self.img
        for name, width, _m in GROUP:
            t = self.tables[name]
            pad = t.addr + width * SHIPPED_COUNT
            if img.word(pad) != 0:
                raise CardinalityRefused(
                    "%s's alignment padding at 0x%08x is not zero, so the "
                    "table is longer than %d entries or the group is laid out "
                    "differently in this build" % (name, pad, SHIPPED_COUNT))
        cls = img.u32s(self.tables["carClass"].addr, SHIPPED_COUNT)
        if cls[0] != 0 or max(cls) >= len(CLASS_NAMES):
            raise CardinalityRefused(
                "the class table holds %r, which is not 0..%d"
                % (sorted(set(cls)), len(CLASS_NAMES) - 1))
        for i, name in enumerate(self.names):
            if name[:4] != CLASS_NAMES[cls[i]]:
                raise CardinalityRefused(
                    "ordinal %d is %s but its class index %d says %s"
                    % (i, name, cls[i], CLASS_NAMES[cls[i]]))
        for name in ("strA", "strB", "strC", "strD"):
            v = img.u32s(self.tables[name].addr, SHIPPED_COUNT)
            if any(v[i] != v[0] + i for i in range(SHIPPED_COUNT)):
                raise CardinalityRefused(
                    "%s is not the sequential run every build measured has, so "
                    "the group may be laid out differently here" % name)

    # -- who reaches the group --------------------------------------------
    def _group_refs(self):
        out = []
        for use, addr, mn, lui in self._materialised:
            if not (self.group_start <= addr < self.group_end):
                continue
            for t in self.tables.values():
                if t.addr <= addr < t.addr + _slot(t.width):
                    out.append({"use": use, "lui": lui, "mnemonic": mn,
                                "addr": addr, "table": t.name,
                                "delta": addr - t.addr})
                    break
        return out

    def _function_of(self, pc):
        """The function containing `pc`, by bisection over the starts.

        A linear scan here is `len(functions)` per lookup and this is asked
        once per materialized address and once per call edge — about 10^8
        comparisons on a 4 MB image, which is the difference between resolving
        a build in seconds and in minutes.
        """
        i = bisect.bisect_right(self._fstarts, pc) - 1
        if i < 0:
            return None
        lo, hi = self.functions[i]
        return (lo, hi) if lo <= pc < hi else None

    def _accessors(self):
        """Functions that reference the group: the roster accessors.

        A caller reaches one by `jal`, and a `jal` target is an *entry*, not a
        function start — the partition puts the alignment `nop`s after a
        `jr $ra` at the head of the next function, so the two differ by up to
        two words. `_calls_accessor` maps a target through `_function_of`
        rather than comparing it to a start address, which is the bug that
        first made this classifier report eleven roster bounds where the
        executable has thirty-three.
        """
        out = set()
        for r in self.refs:
            f = self._function_of(r["use"])
            if f:
                out.add(f[0])
        return out

    def _calls_accessor(self, target):
        f = self._function_of(target)
        return bool(f) and f[0] in self._reaching

    def _reach(self):
        """Accessors, plus the functions that call one.

        Two levels and no more. `IsVehicleAvailable` reaches the group through
        `VehicleNameOrdinal`, and its own callers are the front-end loops that
        must count to the target — so one level would leave six carousel
        bounds at the shipped count and the roster invisible in the front end.
        Beyond two the closure swallows `main`, and a bound whose function
        merely sits upstream of the roster is not a roster bound.
        """
        out = set(self.accessors)
        for lo, hi in self.functions:
            if lo in out:
                continue
            pc = lo
            while pc < hi:
                w = self.img.word(pc)
                if (w >> 26) == _JAL:
                    f = self._function_of(_jal_target(pc, w))
                    if f and f[0] in self.accessors:
                        out.add(lo)
                        break
                pc += 4
        return out

    def _records(self):
        """BSS bases that carry the signature of a progression record.

        `A`, `A + 67` and `A + 87` all separately materialized, which is what
        the record's first three members produce. **Reported, and used only to
        classify a function as save-touching** — a coincidence can produce the
        same signature, and misclassifying a function as save-touching costs a
        bound that stays 67, which is the safe direction.
        """
        seen = set(a for _u, a, _m, _l in self._materialised
                   if self.img.bss_start <= a < self.img.image_end)
        return sorted(a for a in seen
                      if (a + SHIPPED_COUNT) in seen and (a + 87) in seen)

    # -- the ordinal-indexed read that adding a vehicle creates ------------
    def _scanners(self):
        """Functions that linear-scan `maCarID` against a `67` bound."""
        out = set()
        for r in self.refs:
            if r["table"] != "maCarID" or r["delta"] != 0:
                continue
            f = self._function_of(r["use"])
            if not f:
                continue
            lo, hi = f
            pc = lo
            while pc < hi:
                w = self.img.word(pc)
                if (w >> 26) == _SLTI and (w & 0xFFFF) == SHIPPED_COUNT:
                    out.add(lo)
                    break
                pc += 4
        return out

    def _available_site(self):
        """The `gUnlocked[VehicleNameOrdinal(id)]` read, located by shape.

        Refuses if the shape matches more than once: a site this module cannot
        name uniquely is one it will not rewrite.
        """
        img, ws = self.img, self.img.words
        scanners = self._scanners()
        if not scanners:
            return None
        found = []
        for i, w in enumerate(ws):
            if (w >> 26) != _JAL:
                continue
            pc = img.addr(i)
            if _jal_target(pc, w) not in scanners:
                continue
            guard = branch = None
            for k in range(1, 8):
                j = i + k
                if j >= len(ws):
                    break
                u = ws[j]
                if (u >> 26) == _ADDIU and ((u >> 21) & 31) == 0 \
                        and (u & 0xFFFF) == 0xFFFF:
                    guard = (img.addr(j), (u >> 16) & 31)
                    continue
                if guard and (u >> 26) == _BNE:
                    rs, rt = (u >> 21) & 31, (u >> 16) & 31
                    if guard[1] in (rs, rt) and _V0 in (rs, rt):
                        branch = img.addr(j)
                    break
            if not (guard and branch):
                continue
            bi = img.index(branch)
            for k in range(1, 12):
                j = bi + k
                if j + 1 >= len(ws):
                    break
                u = ws[j]
                if (u >> 26) != 0 or (u & 63) not in (_ADDU, _DADDU):
                    continue
                rs, rt = (u >> 21) & 31, (u >> 16) & 31
                if _V0 not in (rs, rt):
                    continue
                nxt = ws[j + 1]
                if (nxt >> 26) not in _BYTE_LOAD or (nxt & 0xFFFF) != 0:
                    continue
                base = self._base_before(j, rs if rt == _V0 else rt)
                found.append({"call": pc, "guard": guard[0],
                              "guard_reg": guard[1], "branch": branch,
                              "load": img.addr(j + 1), "base": base})
                break
        if len(found) == 1:
            return found[0]
        if not found:
            return None
        raise CardinalityRefused(
            "the ordinal-indexed unlock read matches at %s; this module "
            "rewrites it only when it can name it uniquely"
            % ", ".join("0x%08x" % f["load"] for f in found))

    def _lui_before(self, at, reg, window=6):
        """The `hi << 16` of the nearest preceding `lui` into `reg`.

        A store to a static word is `lui` plus the displacement in the store
        itself — there is no `addiu`, which is why `_base_before` cannot see
        it.
        """
        ws = self.img.words
        for k in range(1, window + 1):
            j = at - k
            if j < 0:
                break
            u = ws[j]
            if (u >> 26) == _LUI and ((u >> 16) & 31) == reg:
                return (u & 0xFFFF) << 16
            if (u >> 26) == 0 and (u & 63) in (_ADDU, _DADDU)                     and ((u >> 11) & 31) == reg:
                return None
        return None

    def _base_before(self, at, reg, window=10):
        ws = self.img.words
        for k in range(1, window + 1):
            j = at - k
            if j < 1:
                break
            u = ws[j]
            if (u >> 26) == _ADDIU and ((u >> 16) & 31) == reg:
                p = ws[j - 1]
                if (p >> 26) == _LUI and ((p >> 16) & 31) == ((u >> 21) & 31):
                    imm = u & 0xFFFF
                    if imm & 0x8000:
                        imm -= 0x10000
                    return (((p & 0xFFFF) << 16) + imm) & 0xFFFFFFFF
        return None

    # -- the allocator's break, and why it is the load-bearing edit ---------
    def _sbrk_break(self):
        """The data word the C library grows the heap from.

        **`SetupHeap`'s argument is not where the game allocates.** Measured on
        three PCSX2 save states, including one of the *unmodified* retail
        build: the first heap object sits at `_end` and the allocator's break
        reads `_end + 144,896` — while `crt0` had passed the kernel a base
        this module had already moved. The game never asks the kernel. Its
        `sbrk` is the ordinary newlib one:

            v0 = *break; s0 = v0 + size; if (v0 < s0) *break = s0

        and `break` is a **static data word initialized by the linker to
        `_end`**. Reserving space above `_end` therefore means moving *this*,
        and moving `SetupHeap` alone reserves nothing at all.

        Located by content — the unique word in the loaded image equal to
        `_end` — and refused unless it is unique. Measured: exactly one in
        each of the six retail PS2 builds.
        """
        end = self.img.image_end
        found = [i for i, w in enumerate(self.img.words) if w == end]
        if len(found) != 1:
            return None
        return self.img.addr(found[0])

    # -- the stored count and who displays it ------------------------------
    def _stored_count(self):
        """The BSS word the initializer writes `SHIPPED_COUNT` into.

        Found by shape, not by address: a `addiu rX, $zero, 67` whose value is
        stored to a `lui`-materialized BSS word within a few instructions. It
        is the roster total the front end divides by, and it is the *only*
        place in the build where the count is a datum rather than an inlined
        literal.
        """
        img, ws = self.img, self.img.words
        for i, w in enumerate(ws):
            if (w >> 26) != _ADDIU or ((w >> 21) & 31) != 0:
                continue
            if (w & 0xFFFF) != SHIPPED_COUNT:
                continue
            src = (w >> 16) & 31
            for k in range(1, 5):
                j = i + k
                if j >= len(ws):
                    break
                u = ws[j]
                if (u >> 26) != 0x2B or ((u >> 16) & 31) != src:   # sw
                    continue
                hi16 = self._lui_before(j, (u >> 21) & 31, window=4)
                if hi16 is None:
                    continue
                d = u & 0xFFFF
                if d & 0x8000:
                    d -= 0x10000
                addr = (hi16 + d) & 0xFFFFFFFF
                if img.bss_start <= addr < img.image_end:
                    return addr
        return None

    def _count_readers(self):
        """Functions that return the stored count. Their callers display it."""
        addr = self.stored_count
        if addr is None:
            return set()
        out = set()
        for use, a, mn, _lui in self._materialised:
            if a != addr or mn not in ("lw", "lwu"):
                continue
            f = self._function_of(use)
            if f and f[1] - f[0] <= 32:          # a getter, not a user
                out.add(f[0])
        return out

    # -- the bound population ---------------------------------------------
    def _bounds(self):
        """Every `67` immediate, classified by what its function touches.

        Three classes, and the order they are tested in matters:

        `progression`  the function reaches a per-vehicle *save* array, whose
                       length this module does not change. Its 67 stays 67.
        `roster`       the function reaches the group, or calls something that
                       does. Its 67 becomes the target count.
        `unrelated`    neither. Untouched — in the shipped builds these are an
                       ASCII 'C', GIF tag fields, a message opcode and a
                       67-entry *track* table.

        Progression is tested first because misclassifying a roster bound as a
        save bound costs a feature and the other way costs an out-of-bounds
        write. **Only `roster` is ever rewritten**, so the two other classes
        differ in what they report, not in what happens to them: the
        classifier has to be precise about `roster` and merely honest about
        the rest.
        """
        img = self.img
        rec = set(self.records)
        by_function = collections.defaultdict(list)
        for use, addr, _mn, _lui in self._materialised:
            f = self._function_of(use)
            if f:
                by_function[f[0]].append(addr)
        out = []
        for i, w in enumerate(img.words):
            if (w & 0xFFFF) != SHIPPED_COUNT:
                continue
            op = w >> 26
            if op not in (_SLTI, _SLTIU, _ADDIU, _DADDIU, 0x08, 0x18):
                continue
            pc = img.addr(i)
            f = self._function_of(pc)
            if f is None:
                out.append({"pc": pc, "word": w, "op": op, "kind": UNKNOWN,
                            "function": None,
                            "why": "outside every function boundary found"})
                continue
            lo, hi = f
            touch_prof = any(a in rec for a in by_function.get(lo, ()))
            calls = set()
            p = lo
            while p < hi:
                v = img.word(p)
                o = v >> 26
                if o in _LOAD_STORE:
                    d = v & 0xFFFF
                    if d & 0x8000:
                        d -= 0x10000
                    if d in _PROFILE_DISP:
                        touch_prof = True
                elif o == _JAL:
                    calls.add(_jal_target(p, v))
                p += 4
            touch_group = lo in self.accessors or                 any(self._calls_accessor(t) for t in calls)
            shows_total = op == _ADDIU and any(
                (self._function_of(t) or (None,))[0] in self.count_readers
                for t in calls)
            if touch_prof:
                kind, why = "progression", "reaches a per-vehicle save array"
            elif touch_group:
                kind, why = "roster", "reaches the executable roster group"
            elif shows_total:
                kind, why = ("display",
                             "the denominator beside the stored count")
            else:
                kind, why = "unrelated", "touches neither"
            out.append({"pc": pc, "word": w, "op": op, "kind": kind,
                        "function": lo, "why": why})
        return out

    # -- summary -----------------------------------------------------------
    def counts(self):
        c = collections.Counter(b["kind"] for b in self.bounds)
        return dict(c)

    def class_histogram(self):
        return collections.Counter(n[:4] for n in self.names)

    def as_dict(self):
        c = self.counts()
        return {"count": SHIPPED_COUNT,
                "group": "0x%08x..0x%08x" % (self.group_start, self.group_end),
                "refs": len(self.refs),
                "roster_bounds": c.get("roster", 0),
                "progression_bounds": c.get("progression", 0),
                "display_bounds": c.get("display", 0),
                "unrelated_bounds": c.get("unrelated", 0),
                "unknown_bounds": c.get(UNKNOWN, 0),
                "records": len(self.records),
                "image_end": "0x%08x" % self.img.image_end}

    def __repr__(self):
        d = self.as_dict()
        return ("<Build %s refs=%d roster=%d progression=%d>"
                % (d["group"], d["refs"], d["roster_bounds"],
                   d["progression_bounds"]))


def resolve(blob):
    """Resolve a Burnout 3 PS2 executable. Every address comes from content."""
    return Build(blob)


# --------------------------------------------------------------------------
# limits
# --------------------------------------------------------------------------

Limit = collections.namedtuple("Limit", "name owner reason cls max_count")


def limits(build, vlist_used=107, vlist_traffic=40):
    """Every ceiling on the vehicle count, most binding first.

    `vlist_used` and `vlist_traffic` describe the roster file the build ships;
    pass what `model.b3roster` read rather than trusting the defaults.
    """
    drivable = vlist_used - vlist_traffic
    return [
        Limit("roster file slots", "PVEH/VLIST.BIN",
              "the file's six arrays are reached by compiled-in displacements "
              "(`ld $v0, 1032($a0)`), so the %d-slot stride is a layout the "
              "executable asserts rather than a header field. %d traffic "
              "entries share it, and the file ships %d drivable."
              % (VLIST_SLOTS, vlist_traffic, drivable),
              FORMAT_LIMIT, VLIST_SLOTS - vlist_traffic),
        Limit("front-end car art", "DATA/FRONTEND.TXD",
              "chosen by `strcmp` on the vehicle's own decompressed CGtID, so "
              "it has no index space at all; the ceiling is the texture heap "
              "block, measured at 912,576 B spare over an 8,524,608 B file "
              "(B3_FRONTEND_VEHICLE_MAP, PAL, live)",
              SOFT_LIMIT, SHIPPED_COUNT + 53),
        Limit("front-end selection list",
              "u64 list[%d] in a front-end object" % FRONTEND_LIST,
              "a list the car chooser fills is capped by an inline "
              "`slti $at, $s1, %d`. The cap is per list, so it binds one "
              "class rather than the roster" % FRONTEND_LIST,
              PATCHABLE_LIMIT, None),
        Limit("bound immediates",
              "%d `%d` sites classified roster"
              % (sum(1 for b in build.bounds if b["kind"] == "roster"),
                 SHIPPED_COUNT),
              "each is a 16-bit signed immediate, so it expresses any count "
              "below 32768", PATCHABLE_LIMIT, 0x7FFF),
        Limit("the group's own storage", "nine tables in .data",
              "`67 * 4 = 268` in 272 allocated and `67 * 8 = 536` in 544, so "
              "exactly one spare entry each. Beyond that the group relocates, "
              "and the region it relocates into is bounded only by the memory "
              "taken from the %d B kernel heap"
              % (STACK_BASE - build.img.image_end),
              SOFT_LIMIT, None),
        Limit("per-vehicle progression arrays",
              "%d record bases in BSS plus the profile at +1105"
              % len(build.records),
              "member 0 of a record whose other members are reached by "
              "displacement from the same base, and copied between records by "
              "unrolled `lq`/`sq` with the length compiled in. This module "
              "does not grow them; it removes the read that would overrun",
              ENGINE_HARD_LIMIT, None),
        Limit("localised strings", "DATA/GLOBAL??.BIN",
              "no immediate in the executable holds the string count, so the "
              "table's length is a property of the file (`model.b3strings`)",
              SOFT_LIMIT, None),
    ]


Owner = collections.namedtuple(
    "Owner", "name kind addr width count capacity refs relocates note")


def owners(build):
    """Every structure whose size depends on the vehicle count."""
    out = []
    per_table = collections.Counter(r["table"] for r in build.refs)
    for name, width, meaning in GROUP:
        t = build.tables[name]
        cap = _slot(width)
        out.append(Owner(name, "data table", t.addr, width, SHIPPED_COUNT,
                         cap, per_table[name], cap // width <= SHIPPED_COUNT,
                         meaning))
    for a in build.records:
        out.append(Owner("progression record", "bss record", a, 1,
                         SHIPPED_COUNT, SHIPPED_COUNT, None, True,
                         "member 0 of a record; not grown by this module"))
    out.append(Owner("profile flags", "heap record", None, 1, SHIPPED_COUNT,
                     SHIPPED_COUNT, len(_PROFILE_DISP), True,
                     "at +1105 inside the saved profile; +1172 is a live field "
                     "written with -1, so there is no slack to widen into"))
    return out


# --------------------------------------------------------------------------
# the plan
# --------------------------------------------------------------------------

Edit = collections.namedtuple("Edit", "offset before after why")


class Added(object):
    """One vehicle a mod author is adding.

    `name` is the CGtID name (`HSPCCAR26`); the class comes from its first four
    characters, which is what the engine's own `strncmp` chain does. `strings`
    are the four localized string ids `model.b3strings.append` produced.
    `unlock` is `(kind, param)` from the shipped vocabulary, and `tuning` is
    the `(strength, radius)` of the vehicle's **explosion** — see
    `BLAST_TIERS` for what reads it and `blast_default` for what the shipped
    roster gives a name of each shape.

    **`tuning` defaults from the name, not from a constant.** It used to
    default to `(2.0, 15.0)` for every vehicle, which is right for 55 of the 67
    shipped ones and wrong for every heavy: `HEVYCAR9` ships 3.5 / 45.0 and a
    plan that wrote 2.0 / 15.0 would have given a truck a compact's blast. Pass
    `tuning` explicitly to override; the default is what the class would have.
    """

    __slots__ = ("name", "strings", "unlock", "tuning")

    def __init__(self, name, strings=None, unlock=None,
                 tuning=None):
        # **State the bound, not the shape.** This read *"%r is not
        # <CLASS>CAR<n>"* about `SUPRCAR100`, which IS `<CLASS>CAR<n>`; what
        # it was not was *two digits*, and that turned out not to be a bound
        # at all. `name_refusal` states every clause against the mechanism
        # that imposes it and is the one owner — this had a second copy of
        # the class test underneath, which is how a rule grows six
        # implementations.
        refusal = name_refusal(name)
        if refusal:
            raise CardinalityRefused(refusal)
        if strings is not None and len(tuple(strings)) != 4:
            raise CardinalityRefused(
                "%s needs four string ids -- upper-case name, title-case name, "
                "unlock description, unlock label" % name)
        unlock = tuple(unlock) if unlock is not None else LEGACY_UNLOCK
        if unlock[0] not in UNLOCK_KINDS:
            raise CardinalityRefused(
                "unlock kind %r is not one the shipped roster uses; the "
                "twelve are %s, and `UNLOCK_KINDS` says what each one's "
                "parameter means"
                % (unlock[0], ", ".join(str(k) for k in sorted(UNLOCK_KINDS))))
        if unlock[0] in EVENT_KEYED_UNLOCKS and not 0 <= unlock[1] < EVENTS:
            raise CardinalityRefused(
                "unlock kind %d makes the parameter an index into the "
                "%d-entry event table, and %d is not one"
                % (unlock[0], EVENTS, unlock[1]))
        self.name = name
        self.strings = tuple(strings) if strings is not None else None
        self.unlock = unlock
        self.tuning = tuple(tuning) if tuning is not None             else blast_default(name)
        if len(self.tuning) != 2:
            raise CardinalityRefused(
                "%s's tuning is the explosion's (strength, radius) and needs "
                "exactly two floats" % name)
        strength, radius = self.tuning
        if radius < 0 or strength < 0:
            raise CardinalityRefused(
                "%s: a blast strength and radius are both non-negative; the "
                "consumer computes `1600 * strength * clamp((1 - d/radius) * "
                "2, 0, 1) / mass` and a negative radius makes the falloff "
                "increase with distance" % name)

    @property
    def cls(self):
        return CLASS_NAMES.index(self.name[:4])

    @property
    def gtid(self):
        return gtid.encode(self.name)

    def __repr__(self):
        return "<Added %s class=%d>" % (self.name, self.cls)


def region_layout(target):
    """Where each table sits inside the appended region, for any target count.

    The linker's own arithmetic applied to a different count. Returns
    `(offsets, size)` with `offsets[name]` relative to the region base.
    """
    if target < 1:
        raise CardinalityRefused("a target count of %d is not a roster"
                                 % target)
    off, cursor = collections.OrderedDict(), 0
    for name, width, _m in GROUP:
        off[name] = cursor
        cursor += _slot(width, target)
    return off, cursor


class Plan(object):
    """A complete, deterministic expansion. Nothing here has been applied."""

    def __init__(self, build, target, added, edits, region_va, region,
                 refusals, notes):
        self.build = build
        self.target = target
        self.added = list(added)
        self.edits = list(edits)
        self.region_va = region_va
        self.region = bytes(region)
        self.refusals = list(refusals)
        self.notes = list(notes)

    @property
    def feasible(self):
        return not self.refusals

    def overlaps(self):
        """Edits that touch the same byte twice. Always empty, and checked."""
        seen, clash = {}, []
        for e in self.edits:
            for k in range(len(e.before)):
                o = e.offset + k
                if o in seen:
                    clash.append((o, seen[o], e.why))
                seen[o] = e.why
        return clash

    def as_dict(self):
        return {"target": self.target, "added": [a.name for a in self.added],
                "edits": len(self.edits), "region_bytes": len(self.region),
                "region_va": "0x%08x" % self.region_va,
                "refusals": list(self.refusals), "notes": list(self.notes)}

    def __repr__(self):
        return ("<Plan %d -> %d, %d edits, %d B appended%s>"
                % (SHIPPED_COUNT, self.target, len(self.edits),
                   len(self.region), "" if self.feasible else ", REFUSED"))


def _lo_hi(addr):
    lo = addr & 0xFFFF
    if lo & 0x8000:
        lo -= 0x10000
    return ((addr - lo) >> 16) & 0xFFFF, lo & 0xFFFF


def _patch_pair(img, edits, lui_pc, use_pc, new_addr, why):
    hi, lo = _lo_hi(new_addr)
    w_lui, w_use = img.word(lui_pc), img.word(use_pc)
    n_lui = (w_lui & 0xFFFF0000) | hi
    n_use = (w_use & 0xFFFF0000) | lo
    if n_lui != w_lui:
        edits.append(Edit(img.file_offset(lui_pc), struct.pack("<I", w_lui),
                          struct.pack("<I", n_lui), why + " (hi)"))
    if n_use != w_use:
        edits.append(Edit(img.file_offset(use_pc), struct.pack("<I", w_use),
                          struct.pack("<I", n_use), why + " (lo)"))


def _heap_site(img):
    """`SetupHeap(_end, -1)`: syscall 61 with `_end` materialized just above."""
    end, ws = img.image_end, img.words
    for i, w in enumerate(ws):
        if (w >> 26) != _ADDIU or ((w >> 21) & 31) != 0:
            continue
        if (w & 0xFFFF) != _SETUP_HEAP or ((w >> 16) & 31) != 3:
            continue
        if i + 1 >= len(ws) or ws[i + 1] != _SYSCALL:
            continue
        for k in range(2, 10):
            j = i - k
            if j < 1:
                break
            u = ws[j]
            if (u >> 26) != _ADDIU:
                continue
            p = None
            for m in range(1, 5):
                if j - m < 0:
                    break
                c = ws[j - m]
                if (c >> 26) == _LUI and ((c >> 16) & 31) == ((u >> 21) & 31):
                    p = j - m
                    break
            if p is None:
                continue
            imm = u & 0xFFFF
            if imm & 0x8000:
                imm -= 0x10000
            if ((((ws[p] & 0xFFFF) << 16) + imm) & 0xFFFFFFFF) == end:
                return img.addr(p), img.addr(j)
    return None


def plan(build, added, region_va=None, progression="static",
         vlist_used=107, vlist_traffic=40):
    """Plan the expansion to `SHIPPED_COUNT + len(added)` vehicles.

    `progression="static"` keeps the per-vehicle save arrays at their shipped
    length and makes added vehicles permanently available. `"grow"` is the
    policy that would give them persistent state, and it refuses with the
    reason. There is no third option that is safe and none that is silent.
    """
    img = build.img
    added = list(added)
    target = SHIPPED_COUNT + len(added)
    refusals, notes, edits = [], [], []

    if progression not in ("static", "grow"):
        raise CardinalityRefused("progression is 'static' or 'grow', not %r"
                                 % (progression,))
    if progression == "grow":
        refusals.append(
            "progression='grow' is refused: the per-vehicle arrays are member "
            "0 of a record addressed by displacement from a shared base, and "
            "the 67-byte copies between records are unrolled `lq`/`sq` "
            "sequences whose length is the instruction count. Growing them "
            "needs about a hundred displacement rewrites and eight re-emitted "
            "copies that do not fit the space the originals occupy.")

    for lim in limits(build, vlist_used, vlist_traffic):
        if lim.max_count is None or target <= lim.max_count:
            continue
        if lim.cls in (FORMAT_LIMIT, ENGINE_HARD_LIMIT, UNKNOWN):
            refusals.append("%d vehicles exceeds %s (max %d): %s"
                            % (target, lim.name, lim.max_count, lim.reason))
        else:
            notes.append("%d vehicles is past %s (%d): %s"
                         % (target, lim.name, lim.max_count, lim.reason))

    seen = set(build.names)
    per_class = build.class_histogram()
    for a in added:
        if a.name in seen:
            refusals.append("%s is already in the shipped roster" % a.name)
        seen.add(a.name)
        per_class[a.name[:4]] += 1
    for four, n in sorted(per_class.items()):
        if n > FRONTEND_LIST:
            notes.append(
                "class %s would hold %d vehicles, past the %d a front-end "
                "selection list holds; the %dst entry is written at "
                "obj+12+12*%d, which is row 2 entry 0 of the adjacent "
                "carousel page byte for byte, and this module does not grow "
                "the list" % (four, n, FRONTEND_LIST, FRONTEND_LIST + 1,
                              FRONTEND_LIST))

    unknown = [b for b in build.bounds if b["kind"] == UNKNOWN]
    if unknown:
        refusals.append(
            "%d immediate-%d sites fall outside every function boundary found "
            "and cannot be classified; a bound this module cannot name is one "
            "it will not rewrite" % (len(unknown), SHIPPED_COUNT))
    if target > 0x7FFF:
        refusals.append("a target of %d does not fit a signed 16-bit immediate"
                        % target)

    # -- the appended region ------------------------------------------------
    if region_va is None:
        region_va = img.image_end
    off, size = region_layout(target)
    region = bytearray(size)
    for name, width, _m in GROUP:
        t = build.tables[name]
        src = img.read(t.addr, width * SHIPPED_COUNT)
        region[off[name]:off[name] + len(src)] = src
    for k, a in enumerate(added):
        i = SHIPPED_COUNT + k
        struct.pack_into("<Q", region, off["maCarID"] + 8 * i, a.gtid)
        struct.pack_into("<I", region, off["carClass"] + 4 * i, a.cls)
        for j, nm in enumerate(("strA", "strB", "strC", "strD")):
            struct.pack_into("<I", region, off[nm] + 4 * i,
                             a.strings[j] if a.strings else FAILURE_STRING)
        struct.pack_into("<I", region, off["t4kind"] + 4 * i, a.unlock[0])
        struct.pack_into("<I", region, off["t5param"] + 4 * i, a.unlock[1])
        struct.pack_into("<ff", region, off["tuning"] + 8 * i, *a.tuning)
        if a.strings is None:
            notes.append(
                "%s carries no string ids, so it will display the engine's own "
                "failure string %d ('UNKNOWN TRACK')" % (a.name,
                                                         FAILURE_STRING))

    # -- 1. every reference to the group ------------------------------------
    for r in build.refs:
        _patch_pair(img, edits, r["lui"], r["use"],
                    region_va + off[r["table"]] + r["delta"],
                    "%s+%d -> relocated group (%s)"
                    % (r["table"], r["delta"], r["mnemonic"]))

    # -- 2. every roster bound ---------------------------------------------
    for b in build.bounds:
        if b["kind"] not in ("roster", "display"):
            continue
        w = b["word"]
        edits.append(Edit(img.file_offset(b["pc"]), struct.pack("<I", w),
                          struct.pack("<I", (w & 0xFFFF0000) |
                                      (target & 0xFFFF)),
                          "%s bound %d -> %d" % (b["kind"], SHIPPED_COUNT, target)))

    # -- 3. the ordinal-indexed unlock read ---------------------------------
    site = build.available_site
    if site is None:
        refusals.append(
            "the `gUnlocked[ordinal]` read was not located, so the "
            "out-of-bounds read that adding a vehicle creates cannot be "
            "closed; refusing rather than shipping it")
    elif progression == "static":
        w = img.word(site["guard"])
        edits.append(Edit(
            img.file_offset(site["guard"]), struct.pack("<I", w),
            struct.pack("<I", (_SLTIU << 26) | (_V0 << 21) |
                        (site["guard_reg"] << 16) | SHIPPED_COUNT),
            "ordinal != -1  ->  (unsigned) ordinal < %d" % SHIPPED_COUNT))
        wb = img.word(site["branch"])
        edits.append(Edit(
            img.file_offset(site["branch"]), struct.pack("<I", wb),
            struct.pack("<I", (_BNE << 26) | (site["guard_reg"] << 21) |
                        (wb & 0xFFFF)),
            "branch on the range test instead of on != -1"))
        notes.append(
            "added vehicles have no persistent unlock state: they are always "
            "available, and the shipped %d keep theirs unchanged. No save "
            "field moves, so old saves stay readable." % SHIPPED_COUNT)

    # -- 4. the heap the appended region takes ------------------------------
    top = (region_va + size + 0x7F) & ~0x7F
    if build.sbrk_break is None:
        refusals.append(
            "the allocator's break word was not located -- no unique word in "
            "the loaded image equals `_end` -- so the appended region would be "
            "handed out by the first allocation. Refusing: this is the edit "
            "that actually reserves the space, and a save state of the "
            "unmodified retail build shows the first heap object sitting "
            "exactly at `_end`.")
    else:
        before = img.word(build.sbrk_break)
        edits.append(Edit(img.file_offset(build.sbrk_break),
                          struct.pack("<I", before), struct.pack("<I", top),
                          "the allocator's break starts above the appended "
                          "region"))
        notes.append(
            "the allocator's break moves 0x%08x -> 0x%08x, reserving %d B of "
            "the %d B between `_end` and the stack"
            % (before, top, size, STACK_BASE - img.image_end))
    heap = _heap_site(img)
    if heap is None:
        notes.append(
            "`SetupHeap`'s base was not located and is not patched. It is not "
            "what the game allocates from -- see `Build._sbrk_break` -- so "
            "this is a note rather than a refusal.")
    else:
        _patch_pair(img, edits, heap[0], heap[1], top,
                    "the kernel heap starts above the appended region too")

    counted = collections.Counter(b["kind"] for b in build.bounds)
    notes.append(
        "%d references relocated, %d roster and %d display bounds rewritten, "
        "%d left at %d because they index a save array, %d left alone because "
        "they are not about vehicles"
        % (len(build.refs), counted.get("roster", 0),
           counted.get("display", 0), counted.get("progression", 0),
           SHIPPED_COUNT, counted.get("unrelated", 0)))

    p = Plan(build, target, added, edits, region_va, region, refusals, notes)
    clash = p.overlaps()
    if clash:
        p.refusals.append("%d bytes are written by two edits: %r"
                          % (len(clash), clash[:4]))
    return p


def apply(blob, plan_):
    """Apply a plan to the executable and return the new bytes.

    Refuses a plan that refused. Every edit states the bytes it expects to
    replace and this checks all of them before writing any, so a plan built
    against a different image cannot half-apply.
    """
    if not plan_.feasible:
        raise CardinalityRefused("; ".join(plan_.refusals))
    out = bytearray(blob)
    for e in plan_.edits:
        got = bytes(out[e.offset:e.offset + len(e.before)])
        if got != e.before:
            raise CardinalityRefused(
                "at 0x%06x the image holds %r and the plan expected %r (%s)"
                % (e.offset, got, e.before, e.why))
    for e in plan_.edits:
        out[e.offset:e.offset + len(e.after)] = e.after

    img = plan_.build.img
    # the appended segment: file bytes at the end, mapped at `_end`
    pad = (-len(out)) % 0x80
    out += b"\x00" * pad
    seg_off = len(out)
    out += plan_.region
    o = img.phoff + img.phentsize * img.phnum
    if o + img.phentsize > img.off:
        raise CardinalityRefused(
            "no room for another program header: the table ends at %d and the "
            "first segment starts at %d" % (o, img.off))
    struct.pack_into("<8I", out, o, 1, seg_off, plan_.region_va,
                     plan_.region_va, len(plan_.region), len(plan_.region),
                     6, 0x80)
    struct.pack_into("<H", out, 44, img.phnum + 1)
    return bytes(out)

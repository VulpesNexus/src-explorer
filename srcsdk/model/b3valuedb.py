r"""
srcsdk.model.b3valuedb — `CGtValueDatabase`, the baked parameter store, and
how a vehicle's stats are carried into it.

    read(blob) -> Database            header, value rows, file rows
    key(name, section, path) -> int   the engine's own hash, reproduced
    add_vehicle(blob, ...) -> bytes   one vehicle's parameters, inserted

**Two files and one format.** Burnout 3 ships `DATA/VDB.XML`, Burnout Revenge
`DATA/VDB.BIN`, and neither is XML: both are a `CGtCommsDatabaseBuffer` — a
20-byte header, a sorted table of `{f32 value, i32 key}`, an array region the
authoring tool dumped out of its own heap, and a sorted table of
`{i32 active, i32 key}` naming the source `.cfg` files. A Generation 3 vehicle
also carries **its own** database, baked into the `.bgv` at `mpcVDB`: 165 value
rows for a Revenge car.

    +0   u32   type, 2 on 73 of 73 databases measured
    +4   u32   value rows
    +8   u32   arrays — the region between the tables is 16 * this, plus a pool
    +12  u32   file rows
    +16  u32   where the file table starts; + 8 * fileRows == the file length

The key, recovered from the executable rather than fitted
---------------------------------------------------------
`CGtHash::CalculateHash` is the stock reflected CRC-32 table (`0xEDB88320`)
with **three deviations, all load-bearing**: the character is loaded *signed*,
the accumulator is shifted *arithmetically*, and there is **no final XOR**.
`AddEntry(p, name, section, file)` composes

    key = hash(name + section + ("/" unless the section ends in one) + file)

and the file table is keyed on the path hashed alone. Reproduced here and
checked against shipped values: `COMPCAR3`'s `Mass (Kg)` reads **1000.0** and
its front `Spring Force` **60000.0**, at the keys this module computes.

**Both tables are sorted by the key read as a SIGNED int32.** That is the
search order, so a writer that sorts unsigned emits a file the binary search
cannot read. `validate` checks it in both tables.

A VALUE ROW CAN BE A POINTER, AND THAT IS THE DANGEROUS DETAIL
--------------------------------------------------------------
An earlier version of this module said of the array region: *"Nothing in it is
a file-absolute offset, which is what makes carrying it right."* That is true
of the region and it is the wrong half of the relation. **478 of Burnout 3's
7,525 value rows hold a file-absolute offset INTO the region** — the array's
own start — and they tile it exactly: `arrays` fixed 16-byte cells at
`base + 4 + 16*i`, then a pool, on all nine retail builds, PS2 and Xbox.

So inserting a value row moves the region, and a writer that only copies the
region leaves every one of those 478 pointing at what the growth pushed
underneath — the tail of its own value table. Adding three vehicles to
Burnout 3 shifted it 1,824 bytes and an array that reads `[0.0, 4.0, 5.0]` in
retail read `[5.49e34, -100.0, 5.50e34]`, because the arrays are the camera,
AI, boost and score curves. `build` re-points them, `array_pointers` proves
which rows they are before moving any, and `validate` checks the bytes each
one addresses rather than the region as a whole — **the region comparison is
invariant under exactly this defect**, which is why it stayed green.

The vocabulary, and how it was recovered without a disassembler
---------------------------------------------------------------
`VOCABULARY` is 76 `(kind, section, name)` triples. **It was not read off a
call site; it was recovered by membership.** Every printable string in the
executable was crossed with every plausible section, and a triple was kept only
when `hash(name + section + "/" + path)` is a key the database holds **for
three different vehicles at once** — so a false positive would have to collide
three times in a 32-bit space against a 7,525-key table.

What it covers, measured over Burnout 3 retail PAL: **5,371 of 7,525 value rows
(71.4%)** are explained by these 76 triples over the roster's 107 vehicles, and
the remainder are the non-vehicle sections (cameras, input, AI, sound). Of the
**100** vehicles with any parameters at all, **52 carry all 76**, 12 carry 75
and 3 carry 74.

**The two generations share it.** Of the 76 triples, **75 are keys in a Revenge
vehicle's own baked database** — the same section names, the same field names,
a different path prefix (`../Data/Export/...` against `../Export/...`). That is
what makes a stat transfer a *lookup* rather than a correspondence: the source
states a value under a name the target's engine also asks for.

Stdlib-only.
"""
import collections
import struct


class ValueDatabaseRefused(ValueError):
    """An edit this module will not perform, carrying the reason."""


def _count(n, noun):
    """`n` and its noun, singular for exactly one: "1 byte", "8 bytes"."""
    return "%d %s" % (n, noun if n == 1 else noun + "s")


SIZEOF_HEADER = 20
SIZEOF_ROW = 8
#: Every database measured declares this type.
TYPE = 2

#: The path templates each family builds from a vehicle's `CGtID`, read from
#: the two executables' own string tables. **Generation 3 prefixes `Data/`.**
PATHS = {
    "gen2": {
        "VehiclePhysics": "../Export/ValueDB/VehiclePhysics/%s.cfg",
        "VehicleAudio": "../Export/ValueDB/VehicleAudio/%s.cfg",
        "VehicleAudioAI": "../Export/ValueDB/VehicleAudioAI/%s.cfg",
    },
    "gen3": {
        "VehiclePhysics": "../Data/Export/ValueDB/VehiclePhysics/%s.cfg",
        "VehicleAudio": "../Data/Export/ValueDB/VehicleAudio/%s.cfg",
        "VehicleAudioAI": "../Data/Export/ValueDB/VehicleAudioAI/%s.cfg",
    },
}

#: Recovered by membership across three vehicles; see the module docstring.
VOCABULARY = {
    "VehicleAudioAI": (
        ("VehicleAudioAI", (
            "Car Volume",
        )),
    ),
    "VehicleAudio": (
        ("VehicleAudio", (
            "Car Volume",
            "Gear Change Volume",
        )),
        ("VehicleAudio/Turbo", (
            "Dump Valve Kick-in Max Falloff",
            "Dump Valve Kick-in Min Falloff",
            "Dump Valve Volume Max",
            "Dump Valve Volume Min",
            "Rpm to Turbo Falloff Lag",
            "Rpm to Turbo Max Rpm Volume",
            "Rpm to Turbo Min Rpm",
            "Rpm to Turbo Rising Lag",
            "Wave Attack Offset",
        )),
    ),
    "VehiclePhysics": (
        ("Physics/Vehicle", (
            "Mass (Kg)",
        )),
        ("Physics/Transmission/Engine", (
            "Change Down RPM",
            "Change Up RPM",
            "Fall Off Torque Revs",
            "Idle RPM",
            "Max RPM",
            "Peak Torque Revs",
            "Torque",
        )),
        ("Physics/Transmission/Gear Ratios", (
            "1st Gear",
            "2nd Gear",
            "3rd Gear",
            "4th Gear",
            "5th Gear",
            "6th Gear",
            "Final Gear",
            "Neutral",
            "Reverse",
        )),
        ("Physics/Transmission/Boost Kick", (
            "Boost Kick Time",
            "Boost Kick Torque",
        )),
        ("Physics/Suspension/Front", (
            "Attatch Height",
            "Spring Damping",
            "Spring Force",
            "Spring Length",
        )),
        ("Physics/Suspension/Rear", (
            "Attatch Height",
            "Spring Damping",
            "Spring Force",
            "Spring Length",
        )),
        ("Physics/Steering", (
            "Drag Coef",
            "Max Angle (degrees)",
            "Max Velocity",
            "Min Angle (degrees)",
            "Min Velocity",
            "Response",
        )),
        ("Physics/Race Car/Misc", (
            "Accel Multiplier",
            "Braking Factor",
            "Downforce Coef",
            "Drag Coef",
            "Engine Braking Factor",
            "In Air Corkscrew Damping",
            "Max Speed In Boost",
            "Min Drift Angle In Air",
            "Wall Collsion Penalty",
        )),
        ("Physics/Race Car/Body Roll", (
            "Accel Force Height",
            "Brake Force Height",
            "Drift Force Height",
            "Steer Force Height",
        )),
        ("Physics/Race Car/LSDM", (
            "Speed Limit",
            "Steering Angle",
            "Torque 1",
            "Torque 2",
        )),
        ("Physics/Drift", (
            "Auto Drift Delay",
            "Max Drift Angle",
            "Max Speed Pressure",
            "Min Drift Speed",
            "Slide Max",
            "Slide Min",
            "Turn Momentum Fast",
            "Turn Momentum Slow",
            "Turn Rate",
        )),
        ("Physics/Aggressive Driving Reaction", (
            "Steer Away Time (s)",
            "Steering Drag Coef",
            "Steering Max Angle (degrees)",
            "Steering Max Velocity",
            "Total Out-Of-Control Time (s)",
        )),
    ),
}


#: **One field the two families spell differently, with its measurement.**
#: Generation 2 states a vehicle's mass once; Generation 3 states it twice --
#: `Driving Mass (Kg)` and `Crashing Mass (Kg)` — and it is the only one of the
#: target's 76 fields a Generation 3 vehicle does not also state under the same
#: name. Measured over all 79 Revenge vehicles that carry both: driving mass
#: runs 550..1900 (median 1000) and crashing mass 675..5500 (median 1000), with
#: driving >= crashing on 43 of 79 and a median ratio of exactly 1.00. Burnout
#: 3's single `Mass (Kg)` runs 800..10000 over its 100 valued vehicles.
#:
#: The driving figure is the one carried, because the target's single field is
#: read by the driving physics; the crashing figure has no home in the target
#: and `VehicleNode.discarded` says so per vehicle rather than dropping it
#: silently. **A value below the target's own 800 is reported, not clamped.**
CROSS_FAMILY_FIELDS = {
    ("gen2", "gen3"): {
        ("VehiclePhysics", "Physics/Vehicle", "Mass (Kg)"):
            ("VehiclePhysics", "Physics/Vehicle", "Driving Mass (Kg)"),
    },
}

#: Fields a Generation 3 vehicle states that the target has nowhere to put, and
#: which are therefore reported per vehicle rather than dropped in silence.
#: One entry, for the same reason `CROSS_FAMILY_FIELDS` has one.
UNMAPPED_SOURCE_FIELDS = {
    ("gen2", "gen3"): (
        ("VehiclePhysics", "Physics/Vehicle", "Crashing Mass (Kg)"),
    ),
}


def _table():
    out = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
        out.append(c)
    return tuple(out)


_CRC = _table()


def hash_of(text, acc=0xFFFFFFFF):
    """`CGtHash::CalculateHash`, as an unsigned 32-bit accumulator.

    `acc` lets a caller hash a prefix once and finish it many times, which is
    what makes crossing a string table against a path cheap. The three
    deviations from stock CRC-32 are in the module docstring and all three are
    here: signed load, arithmetic shift, no final XOR.
    """
    raw = text.encode("ascii") if isinstance(text, str) else text
    for ch in raw:
        signed = ch if ch < 128 else ch - 256
        index = (acc ^ signed) & 0xFF
        top = 0xFF000000 if acc & 0x80000000 else 0
        acc = (_CRC[index] ^ ((acc >> 8) | top)) & 0xFFFFFFFF
    return acc


def as_signed(value):
    """The key as the engine sorts and compares it."""
    return value - 0x100000000 if value & 0x80000000 else value


def key(name, section, path):
    """The key `AddEntry(p, name, section, file)` produces, signed."""
    joined = section if section.endswith("/") else section + "/"
    return as_signed(hash_of(name + joined + path))


def file_key(path):
    """The file table's key: the whole path, hashed alone."""
    return as_signed(hash_of(path))


def vehicle_keys(vehicle_name, family="gen2"):
    """`{(kind, section, name): key}` for one vehicle's whole node."""
    paths = PATHS[family]
    out = collections.OrderedDict()
    for kind in sorted(VOCABULARY):
        if kind not in paths:
            continue
        path = paths[kind] % vehicle_name
        for section, names in VOCABULARY[kind]:
            for field in names:
                out[(kind, section, field)] = key(field, section, path)
    return out


class Database(object):
    """A decoded `CGtCommsDatabaseBuffer`."""

    __slots__ = ("type", "arrays", "file_offset", "values", "files",
                 "array_region", "size", "array_base")

    def __init__(self):
        self.type = 0
        self.arrays = 0
        self.file_offset = 0
        #: Where the array region starts, relative to the header. **The value
        #: rows that point into it hold this as part of a file-absolute
        #: offset**, so a writer that moves the region must move them too.
        self.array_base = 0
        #: `[(key, value)]`, in file order — which is signed-key order.
        self.values = []
        #: `[(key, active)]`, in file order.
        self.files = []
        #: The bytes between the two tables, carried verbatim. Nothing *inside*
        #: it is a file-absolute offset — but **478 of the value rows hold one
        #: that points into it**, so carrying these bytes is only half of
        #: carrying the arrays. `array_pointers` is the other half.
        self.array_region = b""
        self.size = 0

    def value(self, k):
        for kk, v in self.values:
            if kk == k:
                return v
        return None

    def as_dict(self):
        return collections.OrderedDict([
            ("type", self.type), ("values", len(self.values)),
            ("arrays", self.arrays), ("files", len(self.files)),
            ("file_offset", self.file_offset), ("bytes", self.size)])

    def __repr__(self):
        return "<Database %d values, %d arrays, %d files, %d bytes>" % (
            len(self.values), self.arrays, len(self.files), self.size)


def read(blob, offset=0, endian="<"):
    """Decode a database. `offset` is where the header starts.

    A vehicle's own database is not at the start of a file — it sits at
    `mpcVDB` inside the `.bgv` — so the offset is an argument and never
    assumed.
    """
    if len(blob) < offset + SIZEOF_HEADER:
        raise ValueDatabaseRefused("no room for a header at %d" % offset)
    kind, nvalues, narrays, nfiles, at = struct.unpack_from(
        endian + "5I", blob, offset)
    if kind != TYPE:
        raise ValueDatabaseRefused(
            "the type word is %d and every database measured declares %d"
            % (kind, TYPE))
    end = offset + at + SIZEOF_ROW * nfiles
    if end > len(blob):
        raise ValueDatabaseRefused(
            "the file table ends at %d and the buffer is %d bytes"
            % (end, len(blob)))
    out = Database()
    out.type = kind
    out.arrays = narrays
    out.file_offset = at
    out.array_base = SIZEOF_HEADER + SIZEOF_ROW * nvalues
    out.size = at + SIZEOF_ROW * nfiles
    base = offset + SIZEOF_HEADER
    for i in range(nvalues):
        v, k = struct.unpack_from(endian + "fi", blob, base + SIZEOF_ROW * i)
        out.values.append((k, v))
    out.array_region = bytes(
        blob[base + SIZEOF_ROW * nvalues:offset + at])
    for i in range(nfiles):
        a, k = struct.unpack_from(endian + "ii", blob,
                                  offset + at + SIZEOF_ROW * i)
        out.files.append((k, a))
    return out


#: How far past the last array pointer the region may run, and how large a gap
#: between two consecutive pointers may be. Both are the length of one array,
#: and the largest either takes over the whole retail corpus is 32.
MAX_ARRAY_BYTES = 256

# ---------------------------------------------------------------------------
# The load ceiling — how large `DATA/VDB.XML` may be before it buries a static
# ---------------------------------------------------------------------------
#: Burnout 3 reads `DATA/VDB.XML` to a **fixed** address and **nothing bounds
#: the read**, so a file larger than the gap between that address and the next
#: live static overwrites the static and the boot dies somewhere else entirely.
#: Four boots put the boundary between 71,912 (boots) and 76,968 (faults).
#:
#: **This address is a RUNTIME fact and it was taken on ONE build.** The buffer
#: is allocated, not linked: re-measured 2026-09-03 with the same static census
#: that found the ceiling, it is referenced from **0 sites in each of the three
#: PS2 retail executables held whole** (`SLUS_210.50`, `SLES_525.84`,
#: `SLES_525.85`), so no amount of reading an image can confirm or refute it —
#: only a boot can, and the four boots behind it were all NTSC-U. See
#: `VDB_LOAD_ADDRESS_MEASURED_ON` and `ceiling_provenance`, which is what a
#: caller targeting a PAL disc has to consult.
#:
#: **Corrected 2026-12-11: the image can confirm it** (*observed* on
#: `SLUS_210.50`). The buffer is a member of the static game object, so its
#: address is never formed whole, which is why the census found 0 references:
#: the boot function's only caller (`0x0012ECA4`) passes `0x004EE040`, the
#: boot function calls the loader with that plus `0x8860` (`0x00133750`), and
#: the loader reads to that plus `0xE540`. `0x004EE040 + 0x8860 + 0xE540 =
#: 0x00504DE0`, the booted value, and `0x004EE040 + 0x28DB0` is the first
#: live static below. The same three hops would give the other five builds'
#: addresses without a boot; they are booted already.
VDB_LOAD_ADDRESS = 0x00504DE0

#: **The builds this address has actually been taken on.** Everything else in
#: `resourcevalidity`' supported six inherits it, which is a carried value and
#: not a measurement — `ceiling_provenance` says so at the point of use rather
#: than leaving a reader to infer it from the comment above.
VDB_LOAD_ADDRESS_MEASURED_ON = ("SLUS-21050", "SLES-52584", "SLES-52585",
                                "SLPM-65719", "SLAJ-25053", "SLKA-25206")

#: **The buffer moves, and was measured on every build (2026-10-23).** One
#: boot of each retail PS2 disc on the hidden desktop (the redesign program's
#: PCSX2 copy, about 100 s in, at the front end), a savestate, and 24 windows
#: of `DATA/VDB.XML` (byte-identical on all six, sha256 `acd74262...`) found
#: in the state's EE RAM: every window agreed and all 70,648 bytes were equal
#: at the base, on every build. The NTSC-U boot reproduces the four-boot
#: `0x00504DE0` with a different instrument (the control). The boot
#: records are kept outside the repository, with the redesign program's.
#:
#:     *SUPERSEDED 2026-10-23, kept verbatim: `VDB_LOAD_ADDRESS_MEASURED_ON =
#:     ("SLUS-21050",)`, and above: "the four boots behind it were all
#:     NTSC-U".*
VDB_LOAD_ADDRESS_BY_BUILD = collections.OrderedDict((
    ("SLUS-21050", 0x00504DE0),
    ("SLES-52584", 0x00505360),
    ("SLES-52585", 0x00505260),
    ("SLPM-65719", 0x005292E0),
    ("SLAJ-25053", 0x00504AE0),
    ("SLKA-25206", 0x005050E0),
))

#: The first live static above the buffer in Burnout 3 retail NTSC-U, and the
#: ceiling is the gap. **Measured by reading the image rather than by bisecting
#: boots** (`harnesses/vu0renderer/vdbceiling.py`): every static address the
#: whole executable materializes is enumerated — `lui` pairs, `lui`s in delay
#: slots resolved at both successors, and the `$gp`-relative population — and
#: the lowest one above the buffer sits at `0x00516DF0`, reached from **7
#: sites**. Nothing at all is referenced between the buffer and it, which is
#: what closes the 71,913–73,744 band the boots never tested.
#:
#: The `$gp` half had to be solved rather than read: this image takes `$gp`
#: from a caller-supplied argument (`or $gp, $a0, $zero` at `0x001001C0`) and
#: reloads it from thread contexts at 771 sites, and it carries no symbol
#: table, so `_gp` is named nowhere. Solving it against the absolute
#: population — the candidate the most `$gp` offsets agree on — gives
#: `0x004D1180` at 31.5% of 2,040 offsets against a 25.1% floor outside the
#: band, and **even at the most extreme admissible candidate the small-data
#: area ends 183,855 bytes below the buffer**. So no `$gp`-relative access can
#: reach it, on any candidate the evidence permits.
VDB_FIRST_LIVE_STATIC = 0x00516DF0

#: **The same census, run on every PS2 retail executable held whole,
#: 2026-09-03.** The instrument was calibrated first: pointed at `SLUS_210.50`
#: it reproduces `0x00516DF0` and 73,744 exactly, the figure the module already
#: published, and it returns a *different* address on each of the three images,
#: so it discriminates rather than echoing a constant.
#:
#:     SLUS-21050   first live static 0x00516DF0   gap 73,744   7 sites
#:     SLES-52584   first live static 0x00517370   gap 75,152   7 sites
#:     SLES-52585   first live static 0x00517270   gap 74,896   7 sites
#:
#: **A gap is not a ceiling here, and this is the half that is missing.** Each
#: number above is `first_live_static - VDB_LOAD_ADDRESS`, and the load address
#: is NTSC-U's runtime answer carried onto a PAL image that references it from
#: nowhere. So PAL's static half is measured and *favourable* — 1,152 to 1,408
#: bytes of extra room **if the buffer has not moved** — and the "if" is
#: unmeasured. `VDB_SIZE_CEILING` therefore stays at NTSC-U's 73,744 for every
#: build: it is the smallest of the three and the only one whose two halves
#: were both measured on the same disc, so carrying it onto PAL is the
#: conservative direction. Raising it would need a PAL boot, not this table.
#:
#: **The other three, 2026-10-23,** by the same harness (run unedited through
#: a wrapper naming the builds and the corpus root, calibrated first on
#: NTSC-U and SLES-52584, both reproduced):
#:
#:     SLAJ-25053   0x00516AF0          SLKA-25206   0x005170F0
#:     SLPM-65719   0x0053B2F0, 7 sites, above its own buffer 0x005292E0
#:
#: NTSC-J's run also lists two single-site hits below that, `0x00534E03`
#: (`lui a1, 0x53` / `ori a1, a1, 0x4E03` at `0x00400E00`, an odd-valued
#: argument) and `0x00535310` (`lui`/`ori` joined by `dsll32` and `or` at
#: `0x002656F4`, a 64-bit literal whose low word is ASCII `51US`). Neither is
#: an address -- the harness counts `ori` as a completer -- and the retail
#: file, 70,648 bytes, lies over both on a booting disc (decoded from the
#: instructions). **So the gap is 73,744 bytes on all six builds**, each the
#: difference of two measurements of that build: the buffer and its first
#: static move together.
VDB_FIRST_LIVE_STATIC_BY_BUILD = collections.OrderedDict((
    ("SLUS-21050", 0x00516DF0),
    ("SLES-52584", 0x00517370),
    ("SLES-52585", 0x00517270),
    ("SLPM-65719", 0x0053B2F0),
    ("SLAJ-25053", 0x00516AF0),
    ("SLKA-25206", 0x005170F0),
))

#: The date the table above was taken, so a reader need not use `git blame`.
VDB_STATIC_CENSUS_MEASURED = "2026-09-03"

#: What a caller may write: **73,744 bytes, measured on each of the six
#: builds** (2026-10-23; `VDB_LOAD_ADDRESS_BY_BUILD`,
#: `VDB_FIRST_LIVE_STATIC_BY_BUILD`). *Superseded, kept verbatim: "Per-build
#: in principle and NTSC-U's in fact -- both halves of this subtraction were
#: measured on `SLUS_210.50`, and it is applied to all six builds
#: `model.resourcevalidity` supports. On the two PAL discs that is a CARRIED
#: bound, not a measured one; it is conservative there on the static evidence
#: and `ceiling_provenance` says which is which."* That last clause was also
#: wrong for one disc: SLAJ-25053's first static is 768 bytes LOWER than
#: NTSC-U's, so NTSC-U's bound would have been 768 bytes too generous there
#: had its buffer not moved down by the same 768.
VDB_SIZE_CEILING = VDB_FIRST_LIVE_STATIC - VDB_LOAD_ADDRESS      # 73,744

#: The loader rounds the length it asks for up to this (2026-12-11): at
#: `0x0021B868`..`0x0021B884` of `SLUS_210.50` it takes the size word, adds
#: `0x7FF`, masks with `~0x7FF`, and passes the result to the read with the
#: buffer above. **The read transfers the rounded length: measured
#: 2026-12-11** on the retail NTSC-U disc in PCSX2. The 1,032 bytes between
#: the file's end (70,648) and the rounded end (71,680) were filled with a
#: marker before the call; at its return all 1,032 held the disc sector's
#: own bytes, the callee's length argument read 0x11800, and a 64-byte
#: control past the rounded end kept its marker. Replayed from a savestate
#: with a second marker, same result. So a file of 73,729 to 73,744 bytes
#: writes up to 2,032 bytes past the gap, and `safe_size` is what
#: `ceiling_problem` and `capacity` enforce: 73,728. The four earlier boots
#: did not separate the two readings (70,648 and 71,912 are under both;
#: 76,968 is over both). `VDB_SIZE_CEILING` stays the measured gap. A file in
#: the 16-byte band has not itself been booted.
VDB_READ_GRANULE = 0x800


def safe_size(ceiling=VDB_SIZE_CEILING):
    """The largest file a caller may write under `ceiling`.

    `ceiling` itself, unless it lies in the last partial sector under the
    measured gap, where it is the sector boundary. The rounded read is a
    fact about the loader and that gap, so a caller that states any other
    ceiling, smaller or hypothetical, is held to its own number.
    """
    floor = VDB_SIZE_CEILING - VDB_SIZE_CEILING % VDB_READ_GRANULE
    return floor if floor < ceiling <= VDB_SIZE_CEILING else ceiling

#: `(ceiling, measured, why)` — what `ceiling_problem` is actually asserting
#: for one target.
CeilingProvenance = collections.namedtuple(
    "CeilingProvenance", "ceiling measured why")


def ceiling_provenance(catalogue=""):
    """Whether `VDB_SIZE_CEILING` is a **measured** bound for this build.

    **The ceiling is the thinnest margin in the product** — retail's own
    `DATA/VDB.XML` is 70,648 bytes on all six PS2 discs (byte-identical,
    sha256 `acd7426217029684…`), so the whole headroom is 3,096 bytes — and it
    is enforced identically on every target.

    Since 2026-10-23 both halves are measured on each of the six retail PS2
    builds: the load address by a boot of that build
    (`VDB_LOAD_ADDRESS_BY_BUILD`), the first live static from its own image
    (`VDB_FIRST_LIVE_STATIC_BY_BUILD`), and their difference is 73,744 on
    every one. A build outside those tables is answered as before: CARRIED.

        *Superseded 2026-10-23, kept verbatim: "SLUS-21050 MEASURED. The load
        address came from four boots and the first live static from the
        image; the gap is 73,744. every other CARRIED. The static half is
        measured per build (`VDB_FIRST_LIVE_STATIC_BY_BUILD` on the two PAL
        discs, unmeasured on the other three) and the load address is
        NTSC-U's, referenced from 0 static sites anywhere, so nothing in those
        images can confirm it. The bound applied is the smallest measured one,
        which is the safe direction, but it is not a measurement of that
        disc."*
    """
    catalogue = (catalogue or "").upper()
    load = VDB_LOAD_ADDRESS_BY_BUILD.get(catalogue)
    static = VDB_FIRST_LIVE_STATIC_BY_BUILD.get(catalogue)
    if load is not None and static is not None:
        gap = static - load
        return CeilingProvenance(
            min(gap, VDB_SIZE_CEILING), True,
            "the load address (0x%08X) is from a boot of this build and the "
            "first live static (0x%08X) from this build's own image; the "
            "ceiling is the gap, %d bytes" % (load, static, gap))
    return CeilingProvenance(
        VDB_SIZE_CEILING, False,
        "NOT MEASURED on %s: `DATA/VDB.XML`'s load address is a runtime fact "
        "and moves from build to build (six retail PS2 builds booted, "
        "2026-10-23), and no Value Database has been booted on this one. The "
        "%d-byte ceiling enforced here is the one measured on all six, "
        "carried." % (catalogue or "an unnamed build", VDB_SIZE_CEILING))


def ceiling_problem(size, ceiling=VDB_SIZE_CEILING):
    """Why `size` bytes will not boot, or None.

    Separate from `build` so a planner can price a vehicle **before** emitting
    the file, and so the sentence exists in one place.

    `ceiling` defaults to NTSC-U's measured gap and is applied to every build.
    `ceiling_provenance(catalogue)` says whether that is a measurement or a
    carried value for the disc in hand; this function does not ask, because
    the number it enforces is the same either way and the smallest measured.
    """
    if size <= safe_size(ceiling):
        return None
    if size <= ceiling:
        return ("this database is %d bytes, which fits the %d-byte gap above "
                "the load address (0x%08X), but Burnout 3 rounds the length "
                "it reads up to a multiple of %d, and a read of %d bytes would end "
                "%s past that gap, over the first live static "
                "(0x%08X). The read was measured to transfer the rounded "
                "length (retail NTSC-U, 2026-12-11), so "
                "the limit enforced is %d bytes."
                % (size, ceiling, VDB_LOAD_ADDRESS, VDB_READ_GRANULE,
                   size + (-size) % VDB_READ_GRANULE,
                   _count(size + (-size) % VDB_READ_GRANULE - ceiling,
                          "byte"),
                   VDB_FIRST_LIVE_STATIC, safe_size(ceiling)))
    return ("this database is %d bytes and Burnout 3 reads `DATA/VDB.XML` to "
            "a fixed address (0x%08X) with no bound on the read, so anything "
            "past %d bytes overwrites the first live static above it "
            "(0x%08X). The overrun is %s. This is not a format limit "
            "-- the file is well formed -- and it does not fault where it is "
            "written: the boot dies later, wherever that static is next read."
            % (size, VDB_LOAD_ADDRESS, ceiling, VDB_FIRST_LIVE_STATIC,
               _count(size - ceiling, "byte")))


def projected_size(db, added_values=0, added_files=0):
    """Exactly how many bytes `build` will emit for this database plus rows.

    **Exact, not an estimate.** The header is fixed, both tables are
    `SIZEOF_ROW` per row, and the array region is carried verbatim — a
    vehicle contributes value rows and file rows and nothing else — so the
    emitted length is a function of three counts. `build` lays the file out
    the same way, and `test_vdbcapacity` compares this against what `build`
    actually produced rather than against arithmetic repeated here.

    This exists so that a planner can price a selection **before** any bytes
    are made. `ceiling_problem` answers "will this size boot"; this answers
    "what size will it be", and the pair is what makes a refusal possible at
    plan time rather than at write time.
    """
    size = (SIZEOF_HEADER + SIZEOF_ROW * (len(db.values) + added_values)
            + len(db.array_region)
            + SIZEOF_ROW * (len(db.files) + added_files))
    # The preamble before the cells is 4 or 12 bytes by the parity of the
    # value table (`cell_lead`), and `build` rewrites it. Three counts and one
    # parity, then; still exact.
    if db.arrays and db.array_region:
        was = cell_lead((db.array_base - SIZEOF_HEADER) // SIZEOF_ROW)
        now = cell_lead(len(db.values) + added_values)
        if now != was and _follows_cell_law(db):
            size += now - was
    return size


def _follows_cell_law(db):
    """Whether `build` will re-pad this database: its cells sit where
    `cell_lead` says, read in the byte order whose pointers verify."""
    for endian in ("<", ">"):
        try:
            pointers = array_pointers(db, endian)
        except ValueDatabaseRefused:
            continue
        at = _cells_at(db, pointers, endian)
        if at is not None:
            return at == cell_lead(
                (db.array_base - SIZEOF_HEADER) // SIZEOF_ROW)
    return False


def capacity(db, value_rows, file_rows=0, ceiling=VDB_SIZE_CEILING):
    """How many more contributors of this shape fit under `ceiling`.

    `value_rows` and `file_rows` are what **one** contributor adds. Returns 0
    when the database is already at or over the ceiling, which is a fact about
    the base and not a refusal to answer.

    **This is the current proven safe capacity of one composition method, not
    an engine-wide maximum.** The ceiling it divides is measured — the gap
    between the fixed load address and the first live static above it — and
    the divisor is the shape of a vehicle in *this* vocabulary. Relocating the
    load address, or shipping a vehicle with fewer parameters, moves it. The
    number is therefore derived on every call and typed nowhere.
    """
    per = SIZEOF_ROW * (value_rows + file_rows)
    if per <= 0:
        raise ValueDatabaseRefused(
            "a contributor that adds no rows has no capacity to compute")
    room = safe_size(ceiling) - projected_size(db)
    if room < 0:
        return 0
    return room // per


def word_of(value, endian="<"):
    """A value row's raw 32-bit word. Rows hold floats *and* offsets."""
    return struct.unpack(endian + "I", struct.pack(endian + "f", value))[0]


def value_of(word, endian="<"):
    """The inverse of `word_of`."""
    return struct.unpack(endian + "f", struct.pack(endian + "I", word))[0]


#: The one named parameter that is a whole number: 15,000 to 30,000 or zero on
#: all 482 vehicle rows of the 19 distinct databases, never a decimal.
WHOLE_NUMBERS = frozenset((
    ("VehicleAudio", "VehicleAudio/Turbo", "Wave Attack Offset"),))


def number(value, endian="<"):
    """A row's value as the program that asked for it reads it.

    The table does not say which rows are whole numbers, and `read` takes every
    word as a float, so 15,000 came out as 2.1e-41 and -3 as "not a number".
    **Decoded 2026-12-23** over the 41,380 keys of the 19 distinct databases:
    3,166 keys hold a word of one of those two kinds, and not one of them holds
    a decimal in any other database, so such a word is a whole number.
    """
    word = word_of(value, endian)
    exponent = word >> 23 & 0xFF
    if exponent == 0 and word & 0x7FFFFF or exponent == 0xFF and word >> 31:
        return as_signed(word)
    return value


def stored(triple, value, endian="<"):
    """`value` as the row of the parameter `triple` holds it: the float whose
    word is the whole number, where the parameter is one."""
    if triple in WHOLE_NUMBERS and abs(value) >= 1:
        return value_of(int(round(value)) & 0xFFFFFFFF, endian)
    return value


def array_pointers(db, endian="<"):
    """The keys whose value word is a file offset into the array region.

    **This is the half of the array region a reader does not see.** The region
    itself holds no offsets and can be copied anywhere; the *value rows* hold
    file-absolute offsets into it, so a writer that grows the value table --
    which moves the region — must move these too or every array-typed
    parameter reads whatever the growth pushed under it. In Burnout 3 that is
    478 rows, and what they point at is the camera, AI, boost and score curves.

    The classification is proved rather than assumed, because a genuine
    integer-typed parameter could in principle hold a value in the same range.
    The header declares `arrays` fixed 16-byte cells, and the pointers into
    them must be **exactly** `base + lead + 16*i` for every `i` — an
    arithmetic identity a stray integer breaks, in either direction: an extra
    offset below the cells makes the list one too long, and one that displaces
    the lead makes every later cell miss.

    **`lead` is measured, not assumed.** The region opens with a preamble the
    authoring tool left — 4 bytes on every Burnout 3 retail build and on
    Revenge retail PS2, 12 on Revenge Xbox. Writing 4 as a law refused four
    Revenge Xbox databases whose grid is otherwise identical, cell for cell
    and gap for gap. *Corrected 2026-12-11:* the 12 is not "a wider heap
    record the host wrote". On all 18 distinct held databases the preamble is
    `cell_lead(values)`, the padding that puts the cells on a 16-byte file
    boundary, and it is 12 on two Burnout 3 prototypes and two Revenge PS2
    builds as well (*observed*). `build` keeps that law. Anything past the cells is a
    pool, and those pointers must tile it: 4-aligned, strictly increasing, no
    gap and no tail beyond one array's length. Measured over all nine Burnout 3
    retail builds the grid holds with 452 cells and a 26-array pool, and over
    Revenge with 32 cells and a 25-array pool on both platforms.

    Returns a `frozenset` of keys. Raises `ValueDatabaseRefused` if the
    structure is not the one the header describes, because re-pointing a set
    this module cannot verify is how a correct-looking file gets written.
    """
    base, end = db.array_base, db.file_offset
    span = end - base
    if span <= 0:
        return frozenset()
    hits = [(k, word_of(v, endian) - base) for k, v in db.values
            if base <= word_of(v, endian) < end]
    rel = sorted(set(r for _k, r in hits))
    if not rel:
        raise ValueDatabaseRefused(
            "no value row points into the %d-byte array region, so this module "
            "cannot say what is in it" % span)
    lead = rel[0]
    if lead % 4 or lead > MAX_ARRAY_BYTES:
        raise ValueDatabaseRefused(
            "the array region's first array starts %d bytes in, which is not a "
            "preamble this module recognises" % lead)
    fixed = lead + 16 * db.arrays
    if fixed > span:
        raise ValueDatabaseRefused(
            "the header declares %d arrays, needing %d bytes after a %d-byte "
            "preamble, and the region between the tables is %d"
            % (db.arrays, 16 * db.arrays, lead, span))
    grid = [lead + 16 * i for i in range(db.arrays)]
    if [r for r in rel if r < fixed] != grid:
        raise ValueDatabaseRefused(
            "%d value rows point into the array region's %d fixed cells and "
            "the header declares %d. They must be exactly the offsets "
            "base+%d+16i; this module will not move a set it cannot verify"
            % (len([r for r in rel if r < fixed]), db.arrays, db.arrays, lead))
    pool = [r for r in rel if r >= fixed]
    if not pool:
        if span != fixed:
            raise ValueDatabaseRefused(
                "%d bytes past the %d fixed cells are pointed at by no value "
                "row, so this module cannot say what is in them" % (span - fixed, db.arrays))
        return frozenset(k for k, _r in hits)
    if pool[0] != fixed:
        raise ValueDatabaseRefused(
            "the array pool starts at %d and the %d fixed cells end at %d, so "
            "%s to nothing"
            % (pool[0], db.arrays, fixed,
               _count(pool[0] - fixed, "byte")
               + (" belongs" if pool[0] - fixed == 1 else " belong")))
    edges = pool + [span]
    for lo, hi in zip(edges, edges[1:]):
        if hi <= lo or hi - lo > MAX_ARRAY_BYTES or hi % 4:
            raise ValueDatabaseRefused(
                "the array pool does not tile: %d follows %d" % (hi, lo))
    return frozenset(k for k, _r in hits)


def cell_lead(n_values):
    """The preamble that puts the 16-byte cells on a 16-byte file boundary.

    `(16 - (header + 8 x values) % 16) % 16`: 4 for an odd number of value
    rows and 12 for an even one. Measured on 18 of 18 distinct held databases
    (Burnout 3, Revenge, Legends, and Dominator; four platforms).
    """
    return (16 - (SIZEOF_HEADER + SIZEOF_ROW * n_values) % 16) % 16


def _cells_at(db, pointers, endian):
    """Offset of the first 16-byte cell inside the array region, or None."""
    if not db.arrays or not pointers:
        return None
    return min(word_of(v, endian) for k, v in db.values
               if k in pointers) - db.array_base


def _lead_change(db, pointers, endian):
    """`(old, new)` preamble lengths when `build` must change it, else None.

    Only for a database that follows the law as read: one that does not is
    carried verbatim, as every database was before 2026-12-11.
    """
    old = _cells_at(db, pointers, endian)
    if old is None:
        return None
    was_values = (db.array_base - SIZEOF_HEADER) // SIZEOF_ROW
    if old != cell_lead(was_values):
        return None
    new = cell_lead(len(db.values))
    return None if new == old else (old, new)


def build(db, endian="<", ceiling=None):
    """Re-emit a database. Pure; returns new bytes.

    `ceiling`, when given, is the largest the emitted file may be **for the
    target that will load it** — `VDB_SIZE_CEILING` for a Burnout 3
    `DATA/VDB.XML`. It defaults to None and is never applied on its own,
    because this module writes two files for two games: Burnout Revenge's
    `DATA/VDB.BIN` is a different file loaded by a different executable, and
    the first version of this guard enforced Burnout 3's number on it and
    refused a 94,200-byte Revenge database that has never been anywhere near
    that address. **A budget belongs to a target, not to a format** — the same
    mistake `carbuild` had to have corrected when the PS2 vehicle slot was
    applied to an Xbox carrier.

    The array region is carried and the two tables are written in the order
    they are held, so a caller that inserts out of order gets a file `validate`
    refuses rather than one the console silently mis-reads.

    **A row that points into the array region is re-pointed when the region
    moves**, which it does whenever the value table's length changes. This is
    the one place it happens, so no caller can add a row and forget — and a
    database whose pointers `array_pointers` cannot verify is refused here
    rather than written with some of them moved.

    The source blob is never touched. `db` is brought into agreement with what
    was written — the re-pointed rows and the new `array_base` — so building
    twice is the same as building once, rather than shifting twice.

    **The 16-byte cells stay on a 16-byte file boundary** (2026-12-11). They
    are vectors, and retail `SLUS_210.50` copies one with `lq`/`sq`
    (`0x002500CC`, `0x002500D4`) out of a buffer that is itself 16-aligned
    (`0x00504DE0`); `lq` ignores the low four address bits. The preamble in
    front of the cells is the padding to that boundary on every held database
    (`cell_lead`), so it is 4 or 12 by the parity of the value table, and it
    is rewritten here when an odd number of rows is added. Before this, the
    preamble was carried verbatim and an odd addition left every cell at 8
    mod 16. A vehicle adds 76 rows, so no database this module had written
    was affected. That a misaligned cell is misread was **measured under
    PCSX2** later the same day: the game's own getter (`0x0024FFC0`), called
    on its loaded database with a row's value word 8 bytes off the grid,
    stored the 16 bytes at the address with its low four bits cleared (the
    8 bytes before the cell and the cell's first 8) on 6 of 6 calls, with
    4 of 4 aligned controls exact and no fault. It was a forced call from
    a savestate, not gameplay, and real-hardware `lq` rests on the
    emulator's fidelity. *Superseded wording, kept: "is **inferred** from
    the instruction and has not been booted."*
    """
    new_base = SIZEOF_HEADER + SIZEOF_ROW * len(db.values)
    delta = new_base - db.array_base
    if delta:
        moved = array_pointers(db, endian)
        if moved:
            change = _lead_change(db, moved, endian)
            if change:
                old_lead, new_lead = change
                head = db.array_region[:old_lead]
                # Grown at the front, cut at the front: whatever sits directly
                # before the first cell stays there.
                head = (b"\xFD" * (new_lead - old_lead) + head
                        if new_lead > old_lead
                        else head[old_lead - new_lead:])
                db.array_region = head + db.array_region[old_lead:]
                delta += new_lead - old_lead
            db.values = [
                (k, value_of(word_of(v, endian) + delta, endian))
                if k in moved else (k, v)
                for k, v in db.values]
        db.array_base = new_base
    out = bytearray()
    out += struct.pack(endian + "5I", db.type, len(db.values), db.arrays,
                       len(db.files), new_base + len(db.array_region))
    for k, v in db.values:
        out += struct.pack(endian + "fi", v, k)
    out += db.array_region
    for k, a in db.files:
        out += struct.pack(endian + "ii", a, k)
    db.file_offset = new_base + len(db.array_region)
    db.size = db.file_offset + SIZEOF_ROW * len(db.files)
    # **The target's ceiling, checked before the bytes leave this function.**
    # A database that exceeds it is well formed and unbootable, and the boot
    # dies nowhere near the file — so refusing here is the only place a
    # caller finds out cheaply. Only where the caller named a target: see the
    # docstring for why this is not a default.
    if ceiling is not None:
        why = ceiling_problem(len(out), ceiling)
        if why:
            raise ValueDatabaseRefused(why)
    return bytes(out)


class VehicleNode(object):
    """One vehicle's parameters, and where each value came from."""

    __slots__ = ("name", "source_name", "values", "files", "carried",
                 "renamed", "defaulted", "missing", "discarded")

    def __init__(self, name):
        self.name = name
        self.source_name = ""
        #: `[(key, value)]` to insert into the value table.
        self.values = []
        #: `[(key, active)]` to insert into the file table.
        self.files = []
        #: Fields taken from the source vehicle under the same name.
        self.carried = []
        #: Fields taken from the source under a **different** name, through
        #: `CROSS_FAMILY_FIELDS`. Separated from `carried` because a rename is
        #: a claim and a copy is not.
        self.renamed = []
        #: Fields the source does not state, taken from a template vehicle.
        self.defaulted = []
        #: Fields neither states.
        self.missing = []
        #: `[(triple, value)]` the source states and the target cannot hold.
        self.discarded = []

    def as_dict(self):
        return collections.OrderedDict([
            ("name", self.name), ("source", self.source_name),
            ("values", len(self.values)), ("files", len(self.files)),
            ("carried", len(self.carried)),
            ("renamed", [list(t) for t in self.renamed]),
            ("defaulted", [list(t) for t in self.defaulted]),
            ("missing", [list(t) for t in self.missing]),
            ("discarded", [[list(t), v] for t, v in self.discarded])])

    def __repr__(self):
        return "<VehicleNode %s %d values (%d carried)>" % (
            self.name, len(self.values), len(self.carried))


def node_from(source, source_name, name, template=None, template_name="",
              source_family="gen3", family="gen2"):
    """One vehicle's node, valued from `source` and keyed for `name`.

    `source` is the **source vehicle's own baked database** and `template` is
    the target-family database a field falls back to when the source does not
    state it. Every field records which of the two it came from, because a
    parameter set that cannot say where each number came from is a parameter
    set nobody can audit.
    """
    src_keys = vehicle_keys(source_name, source_family)
    dst_keys = vehicle_keys(name, family)
    # A source row whose value is an offset into the SOURCE database's array
    # region carries a pointer, not a number. Copying it into the target names
    # a position in a region that was never copied, so it is discarded with
    # the reason rather than carried as a denormal float nobody would notice.
    try:
        src_arrays = array_pointers(source)
    except ValueDatabaseRefused:
        src_arrays = frozenset()
    tmpl_keys = (vehicle_keys(template_name, family)
                 if template is not None and template_name else {})
    renames = CROSS_FAMILY_FIELDS.get((family, source_family), {})
    out = VehicleNode(name)
    out.source_name = source_name
    for triple in UNMAPPED_SOURCE_FIELDS.get((family, source_family), ()):
        kind, section, field = triple
        path = PATHS[source_family][kind] % source_name
        value = source.value(key(field, section, path))
        if value is not None:
            out.discarded.append((triple, value))
    for triple, dst in dst_keys.items():
        if src_keys[triple] in src_arrays:
            out.discarded.append(
                (triple, "an array in the source database, which is not carried"))
            out.missing.append(triple)
            continue
        value = source.value(src_keys[triple])
        if value is not None:
            out.carried.append(triple)
        elif triple in renames:
            kind, section, field = renames[triple]
            path = PATHS[source_family][kind] % source_name
            value = source.value(key(field, section, path))
            if value is not None:
                out.renamed.append((triple, renames[triple]))
        if value is not None:
            pass
        elif tmpl_keys:
            value = template.value(tmpl_keys[triple])
            if value is not None:
                out.defaulted.append(triple)
        if value is None:
            out.missing.append(triple)
            continue
        out.values.append((dst, value))
    for kind, pattern in PATHS[family].items():
        if kind in VOCABULARY:
            out.files.append((file_key(pattern % name), 1))
    out.values.sort()
    out.files.sort()
    return out


def add_vehicle(blob, node, endian="<", ceiling=None):
    """`(bytes, Database)` — the database with one vehicle's node inserted.

    `ceiling` is passed through to `build`; see there for why it has no
    default.

    Rows go in **signed-key order** into both tables, the counts rise and the
    file-table offset moves by eight per inserted value row. The array region
    is copied verbatim; nothing in it is a file-absolute offset.
    """
    db = read(blob, 0, endian)
    have = set(k for k, _v in db.values)
    clash = [k for k, _v in node.values if k in have]
    if clash:
        raise ValueDatabaseRefused(
            "%d of %s's %s already in this database -- the first is "
            "%d. Either the vehicle is already here or two names collide, and "
            "this module will not overwrite a value it did not write"
            % (len(clash), node.name,
               _count(len(node.values), "key")
               + (" is" if len(clash) == 1 else " are"), clash[0]))
    have_files = set(k for k, _a in db.files)
    db.values = sorted(db.values + list(node.values))
    db.files = sorted(db.files
                      + [(k, a) for k, a in node.files if k not in have_files])
    return build(db, endian, ceiling), db


def _array_problems(before, after, was, now, endian):
    """Does every array still hold the bytes it held, at the offset that names it?

    Not *"is the array region identical"* — it always is, because it is copied
    verbatim, and that is exactly why the region comparison stayed green while
    every pointer into it went stale. This walks the pointers instead: for each
    one, the bytes it addresses in the new file must equal the bytes its old
    pointer addressed in the old one, over the array's own length. An off-by-N
    on the whole set fails on the first array.
    """
    out = []
    try:
        old_keys = array_pointers(was, endian)
        new_keys = array_pointers(now, endian)
    except ValueDatabaseRefused as exc:
        return ["the array pointers no longer describe the array region: %s" % exc]
    if old_keys != new_keys:
        out.append("%s stopped pointing into the array region and "
                   "%d started" % (_count(len(old_keys - new_keys),
                                          "value row"),
                                   len(new_keys - old_keys)))
        return out
    old_at = dict((k, word_of(v, endian)) for k, v in was.values if k in old_keys)
    new_at = dict((k, word_of(v, endian)) for k, v in now.values if k in new_keys)
    # The region moves with the value table, and its preamble may change
    # length to keep the cells 16-aligned (`cell_lead`), so the pointers
    # follow the first cell, not the region's first byte.
    delta = ((now.array_base + (_cells_at(now, new_keys, endian) or 0))
             - (was.array_base + (_cells_at(was, old_keys, endian) or 0)))
    bad = [k for k in old_keys if new_at[k] != old_at[k] + delta]
    if bad:
        out.append("%s did not follow the array region, which "
                   "moved by %s -- the first is key %d, %d against %d"
                   % (_count(len(bad), "array pointer"),
                      _count(delta, "byte"), bad[0], new_at[bad[0]],
                      old_at[bad[0]] + delta))
        return out
    edges = sorted(set(old_at.values())) + [was.file_offset]
    for lo, hi in zip(edges, edges[1:]):
        if before[lo:hi] != after[lo + delta:hi + delta]:
            out.append("the array at %d does not read back the same %s "
                       "at its new offset %d"
                       % (lo, _count(hi - lo, "byte"), lo + delta))
            break
    return out


def _past_preamble(db, endian):
    """The array region from its first cell on: what must not change."""
    try:
        at = _cells_at(db, array_pointers(db, endian), endian)
    except ValueDatabaseRefused:
        at = None
    return db.array_region[at or 0:]


def validate(before, after, node, endian="<"):
    """Every invariant, re-derived from the two blobs. `[]` when clean."""
    problems = []
    was = read(before, 0, endian)
    now = read(after, 0, endian)
    if now.arrays != was.arrays or (_past_preamble(now, endian)
                                    != _past_preamble(was, endian)):
        problems.append("the array region changed")
    problems.extend(_array_problems(before, after, was, now, endian))
    if len(now.values) != len(was.values) + len(node.values):
        problems.append("the value table holds %d rows and %d + %d were "
                        "expected" % (len(now.values), len(was.values),
                                      len(node.values)))
    keys = [k for k, _v in now.values]
    if keys != sorted(keys):
        problems.append("the value table is not in signed-key order, so the "
                        "engine's binary search cannot read it")
    fkeys = [k for k, _a in now.files]
    if fkeys != sorted(fkeys):
        problems.append("the file table is not in signed-key order")
    if len(set(keys)) != len(keys):
        problems.append("the value table holds a duplicate key")
    # **Compared as bytes, not as floats.** A shipped value table holds NaN,
    # and `nan != nan` is true of two reads of the same four bytes — so a
    # float comparison reports every carried NaN as a value that changed.
    def bits(x):
        return struct.pack(endian + "f", x)
    # An array pointer is *expected* to change when the region moves, and
    # `_array_problems` has already checked that each moved by exactly the
    # right amount and still addresses the same bytes. Comparing it here as a
    # value would report the repair as the defect.
    try:
        pointers = array_pointers(was, endian)
    except ValueDatabaseRefused:
        pointers = frozenset()
    old = dict((k, bits(v)) for k, v in was.values if k not in pointers)
    for k, v in now.values:
        if k in old and old[k] != bits(v):
            problems.append("an existing value changed at key %d" % k)
            break
    want = dict((k, bits(v)) for k, v in node.values)
    for k, v in want.items():
        got = now.value(k)
        if got is None:
            problems.append("key %d is missing after the insert" % k)
        elif bits(got) != v:
            problems.append("key %d does not read back as written" % k)
    if now.file_offset != (SIZEOF_HEADER + SIZEOF_ROW * len(now.values)
                           + len(now.array_region)):
        problems.append("the file-table offset does not follow the value "
                        "table and the array region")
    if now.size != len(after):
        problems.append("the file is %d bytes and the header describes %d"
                        % (len(after), now.size))
    return problems

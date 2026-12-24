"""
srcsdk.validate.assumptions — the SDK's assumptions, written down and executable.

Every parser rests on statements nobody has proved: *".bcd always starts with
that banner"*, *"the PS2 and Xbox forms of this record are the same"*, *"this
field is always zero"*. They are usually right, they are the reason a decoder
works at all, and they are invisible — which means the corpus can quietly stop
supporting one and nothing notices until a file opens wrong.

This module makes them **first-class and re-runnable**. An assumption declares:

  * what it claims,
  * **why it was reasonable when it was written**, which is the part a bare
    `assert` throws away and the part a future reader most needs,
  * a predicate over the corpus,
  * which files it is about.

`check_all()` runs every one against every matching file and reports HOLDS,
VIOLATED or UNTESTED with counts. A violation is not a bug to patch quietly --
it is a finding, and `ASSUMPTION_CHANGES.md` is where the replacement gets
argued.

Why this is not just tests
--------------------------
A test asserts that code does what it did yesterday. An assumption asserts
something about **Criterion's data**, and the corpus grows. When a new build
arrives, the tests still pass and the assumptions are what should be re-run --
because the new build is the only thing that can disprove them.

The distinction the project cares about is between *unknown because nobody
looked* and *unknown because every witness was searched*. This module adds the
same distinction one level up: between *believed because it has held so far* and
*believed because nobody has ever checked*. `UNTESTED` is a real result here.

Stdlib-only. Reads the corpus lazily; safe to import with no corpus present.
"""
import collections
import os
import struct

from . import survey
from ..bin import mdebug
from ..codecs.bgv import ZLIB_MAGIC

# Outcomes. Ordered so that the worst sorts first in a report.
VIOLATED = "VIOLATED"     # the corpus contradicts it
UNTESTED = "UNTESTED"     # no file in the corpus exercises it
NARROWED = "NARROWED"     # holds only on a subset, and the subset is stated
HOLDS = "HOLDS"           # every matching file agrees

OUTCOMES = (VIOLATED, UNTESTED, NARROWED, HOLDS)


class Assumption(object):
    """One provisional statement about Criterion's data.

    `predicate(path, blob, size)` returns True (agrees), False (contradicts) or
    None (this file has nothing to say). The three-way return matters: a file
    that cannot speak to an assumption must not be counted as agreeing with it,
    which is how a predicate ends up "holding" on a population it never
    examined.

    **`size` is the file's real length, and `blob` may be a truncated head.**
    That distinction is not cosmetic — the first run of this module reported
    four false violations because predicates about whole-file properties were
    comparing against `len(blob)` where `blob` was 64 bytes. `suspect-the-
    harness-first`: a measurement that indicts long-standing code is usually
    measuring itself.
    """

    __slots__ = ("id", "statement", "because", "predicate", "exts", "titles",
                 "platforms", "scope", "narrowed_to", "head")

    def __init__(self, id, statement, because, predicate, exts=(), titles=(),
                 platforms=(), scope="", narrowed_to="", head=64):
        self.id = id
        self.statement = statement
        #: Why this was reasonable when written. Never deleted, even when the
        #: assumption is disproved — `ASSUMPTION_CHANGES.md` needs it.
        self.because = because
        self.predicate = predicate
        self.exts = tuple(e.lower() for e in exts)
        self.titles = tuple(titles)
        self.platforms = tuple(platforms)
        self.scope = scope
        #: Set when the statement is true of a subset and the subset is known.
        self.narrowed_to = narrowed_to
        #: Bytes to read, or None for the whole file. Most assumptions are
        #: about a header, and reading 64 bytes of 8,362 files costs a second
        #: where reading all 23 GB does not. An assumption about a whole-file
        #: property must say so.
        self.head = head

    def applies(self, ext, title, platform):
        if self.exts and ext not in self.exts:
            return False
        if self.titles and title not in self.titles:
            return False
        if self.platforms and platform not in self.platforms:
            return False
        return True

    def __repr__(self):
        return "<Assumption %s>" % self.id


class Result(object):
    __slots__ = ("assumption", "outcome", "agree", "disagree", "silent",
                 "examples")

    def __init__(self, assumption):
        self.assumption = assumption
        self.outcome = UNTESTED
        self.agree = 0
        self.disagree = 0
        self.silent = 0
        self.examples = []

    def note(self, path, verdict):
        if verdict is None:
            self.silent += 1
        elif verdict:
            self.agree += 1
        else:
            self.disagree += 1
            if len(self.examples) < 5:
                self.examples.append(path)

    def finish(self):
        if self.disagree:
            self.outcome = VIOLATED
        elif self.agree:
            self.outcome = NARROWED if self.assumption.narrowed_to else HOLDS
        else:
            self.outcome = UNTESTED
        return self

    @property
    def tested(self):
        return self.agree + self.disagree

    def line(self):
        a = self.assumption
        return "%-9s %-22s %5d/%-5d  %s" % (
            self.outcome, a.id, self.agree, self.tested, a.statement[:60])

    def as_dict(self):
        return collections.OrderedDict([
            ("id", self.assumption.id),
            ("statement", self.assumption.statement),
            ("because", self.assumption.because),
            ("outcome", self.outcome),
            ("agree", self.agree), ("disagree", self.disagree),
            ("silent", self.silent),
            ("narrowed_to", self.assumption.narrowed_to),
            ("examples", [os.path.basename(p) for p in self.examples]),
        ])


# ---------------------------------------------------------------- helpers ----
def _u32(blob, off, big=False):
    if len(blob) < off + 4:
        return None
    return struct.unpack_from(">I" if big else "<I", blob, off)[0]


def _either_order(blob, off, value):
    """True if the word at `off` is `value` in *either* byte order.

    Used by assumptions about a value rather than about its encoding, which is
    most of them: the project's standing rule is that byte order is
    platform-specific and never a format difference, so an assumption that
    accidentally tests the encoding would fail on half the corpus for the wrong
    reason.
    """
    le = _u32(blob, off)
    be = _u32(blob, off, big=True)
    if le is None:
        return None
    return le == value or be == value


# ------------------------------------------------------------ the register ---
# Each entry is a statement the SDK relies on. They are written as the *positive*
# claim, so a False result is genuinely a contradiction rather than a
# double-negative to unpick.

def _a_bcd_banner(path, blob, size):
    return blob[:8] == b"B2RIDV 0" if len(blob) >= 8 else None


def _a_bcd_three_banners(path, blob, size):
    if len(blob) < 8:
        return None
    return blob.count(b"B2RIDV 0") == 3


def _a_rwa_id(path, blob, size):
    v = _u32(blob, 0)
    return None if v is None else v == 0x0809


def _a_rwa_not_chunk_header(path, blob, size):
    """The word at +4 is NOT a chunk size that tiles the file.

    Stated positively as "this is not a RenderWare chunk stream", because that
    is what the SDK relies on when `rwstream` declines these files.
    """
    sz = _u32(blob, 4)
    if sz is None:
        return None
    return 12 + sz != size


def _a_rwa_uuid_per_platform(path, blob, size):
    """The codec UUID at +0x18 is one of the two the corpus established."""
    if len(blob) < 0x28:
        return None
    g = blob[0x18:0x28]
    tl, tm, th = struct.unpack_from("<IHH", g, 0)
    canon = "%08x%04x%04x%s" % (tl, tm, th, g[8:16].hex())
    return canon in ("aaeac9acfc384917ae8164eadbc79353",
                     "453a2d04e45f4bc881f0df758b01f273")


def _a_sgd_banner(path, blob, size):
    return blob[:6] == b"SGDVER" if len(blob) >= 6 else None


def _a_sgd_unknown8_zero(path, blob, size):
    v = _u32(blob, 8)
    return None if v is None else v == 0


def _a_bnkl(path, blob, size):
    return blob[:4] == b"BNKl" if len(blob) >= 4 else None


def _a_dnbw(path, blob, size):
    return blob[:4] == b"DNBW" if len(blob) >= 4 else None


def _a_wbnd(path, blob, size):
    return blob[:4] == b"WBND" if len(blob) >= 4 else None


def _a_neko(path, blob, size):
    return blob[:4] == b"Neko" if len(blob) >= 4 else None


def _a_neko_v1(path, blob, size):
    return _either_order(blob, 4, 1)


def _a_gnsu(path, blob, size):
    return blob[:6] == b"Gnsu20" if len(blob) >= 6 else None


def _a_loch(path, blob, size):
    return blob[:4] == b"LOCH" if len(blob) >= 4 else None


def _a_esm_text(path, blob, size):
    """`.esm` is human-readable text, not a binary format."""
    if not blob:
        return None
    head = blob[:256]
    printable = sum(1 for c in head if 32 <= c < 127 or c in (9, 10, 13))
    return printable == len(head)


def _a_riff(path, blob, size):
    return blob[:4] == b"RIFF" if len(blob) >= 4 else None


def _a_elf(path, blob, size):
    return blob[:4] == b"\x7fELF" if len(blob) >= 4 else None


def _a_bgv_zlib_inflates(path, blob, size):
    """A zlib-headed `.bgv` inflates AND the inflated version agrees.

    Two conditions, deliberately in one predicate: inflating is easy to get by
    accident and agreeing is not.
    """
    if blob[:2] != ZLIB_MAGIC:
        return None
    import zlib as _z
    try:
        out = _z.decompress(blob)
    except Exception:                                   # noqa: BLE001
        return False
    if len(out) < 4:
        return False
    return struct.unpack_from(">I", out, 0)[0] <= 0x40


def _a_bgv_version_small(path, blob, size):
    """`.bgv`'s leading word is a small version number, not a size or a magic.

    Tested in either byte order and bounded generously: the point is that the
    value is version-shaped (a few tens), which is what distinguishes it from a
    length or a fourcc.
    """
    if blob[:2] == ZLIB_MAGIC:
        # Compressed. The version is inside, and testing the *wrapper* for a
        # version was the first version of this predicate — it reported 134
        # violations that were really one unmodelled fact.
        import zlib as _z
        try:
            blob = _z.decompress(blob)
        except Exception:                               # noqa: BLE001
            return False
    le, be = _u32(blob, 0), _u32(blob, 0, big=True)
    if le is None:
        return None
    return min(le, be) <= 0x40


def _a_texdict_prefixed_or_bare(path, blob, size):
    """A `.dic` is a TEXDICTIONARY at +0 or at +4, and nowhere else."""
    for off in (0, 4):
        if len(blob) >= off + 12:
            t, sz, _v = struct.unpack_from("<3I", blob, off)
            if t == 0x0016 and off + 12 + sz == size:
                return True
    return False


#: Files the corpus is known to hold in damaged form, with the measurement.
#:
#: A format assumption must not be failed by a *damaged file* — that would leave
#: a permanent red flag and train readers to ignore the register. But nor may the
#: damage be hidden: it is recorded here with its shortfall, so an excluded file
#: is an excluded file and not an invisible one.
#:
#: `credits.rws` arrived with the March 2003 tree ingested on 2026-07-29. Its
#: header declares 14,735,348 bytes and 14,301,172 remain — **truncated by
#: 434,176 bytes**, and the tail is all zero. `rwstream` declines it with a
#: precise message, which is the correct behavior; the assumption found it on
#: the register's first run over newly ingested evidence, which is the register
#: working exactly as intended.
KNOWN_DAMAGED = {
    "credits.rws": "truncated by 434,176 bytes; declared 14,735,348, has "
                   "14,301,172. Found on ingest of the March 2003 tree.",
}


#: **An exporter defect with a date range, not a format dialect.**
#:
#: 63 `.rws` files on Burnout 2's 2002 PS2 prototypes declare a root size
#: exactly 4 bytes short of the file (68 on one). The trailing bytes are
#: **not** alignment padding: 54 are zero, but nine carry content — four
#: `0E 40 43 13`, two `E0 E0 EE EE`, two `FD F0 00 FF` — which is allocator
#: fill, i.e. the exporter wrote past the chunk it had just declared.
#:
#: It was being fixed, and the rate dates it:
#:
#:     Jul 27 2002 PS2    50 / 85   59%
#:     Aug  5 2002 PS2    13 / 81   16%
#:     Aug  6 2002 demo    4 / 19   21%
#:     Retail PS2          0 / 86    0%
#:
#: **Corroborated 2026-08-05, and it moves nothing.** The August 2026 demo
#: accession brought two more Aug 6 2002 builds — the `SCED-50748` and
#: `SCUS-97190` coverdisc components — and both show the same **4 / 19**, on
#: the same four files, byte-identical to the standalone demo's. Three
#: independent carriers of one exporter run, so the rate above is a property
#: of the build and not of the disc it shipped on.
#:
#: **And it is PS2-only.** The March 2003 Xbox debug tree, ingested the same
#: day, has **0 of 206** — its one violation is `credits.rws`, already in
#: KNOWN_DAMAGED for a different reason (truncated by 434,176 bytes). Xbox
#: retail: 0 of 182. So this is one platform's exporter, not the format.
#:
#: So these builds are **excluded and recorded**, exactly as `KNOWN_DAMAGED`
#: is, rather than the predicate being relaxed to `12 + sz <= size`. Widening
#: the tolerance would turn the run green and delete the finding; the claim is
#: narrowed to what it is actually true of instead. See `ASSUMPTION_CHANGES.md`
#: A8, and **T95** for the question this leaves open — whether a parser
#: walking the tree overshoots too, or only the root's own field is wrong.
PROTOTYPE_SHORT_ROOT = (
    "Burnout 2 (Prototype) (NTSC-U) (2002-07-27) (PS2)",
    # **Added 2026-08-31 (A8b).** This build sat between two already-excluded
    # neighbors and was omitted — a clerical hole, not a judgment. The two
    # July trees hold 728 files each with identical path sets and **727 are
    # byte-identical**; the only file that differs is the executable. All 85
    # `.rws` are byte-identical between them, so 07–29's 50 violations ARE
    # 07–27's 50 violations, and no measurement could tell them apart.
    "Burnout 2 (Prototype) (NTSC-U) (2002-07-29) (PS2)",
    "Burnout 2 (Prototype) (NTSC-U) (2002-08-05) (PS2)",
    # All three carriers of the Aug 6 2002 demo build. The first was named
    # `Burnout 2 (Demo) (PAL) (2002-08-06) (PS2)` until 2026-08-05; the other
    # two arrived with the August 2026 coverdisc accession carrying the same
    # four files, byte for byte.
    "Burnout 2 (Demo) (PAL) (SLED-51211) (PS2)",
    "Burnout 2 (Demo) (PAL) (SCED-50748) (PS2)",
    "Burnout 2 (Demo) (NTSC-U) (SCUS-97190) (PS2)",
)


def _a_rws_tiles(path, blob, size):
    """A `.rws` is a chunk stream whose root covers the whole file.

    Retail only — see PROTOTYPE_SHORT_ROOT for the builds this cannot speak
    to and why they are excluded rather than tolerated.

    **The mechanism, re-measured 2026-08-31 (A8b), and it is not what A8
    said.** The root's declared size undercounts its own children's tiling by
    exactly 4 on **125 of 125** violating PS2 files, while the same field is
    exact on **183 of 183** non-violating files in the same six builds — one
    chunk header counted as 8 bytes (type + size) instead of 12 (type + size +
    version). The trailing bytes are **not** uninitialized exporter buffer:
    they are the last bytes of the root's own `0x080C` wave payload, whose
    declared extent ends exactly at EOF on 123 of 125. So a tree-walking
    parser lands on EOF and only the root's own field is wrong, which answers
    A8's stated open question and T95.
    """
    if len(blob) < 12:
        return None
    if os.path.basename(path).lower() in KNOWN_DAMAGED:
        return None                      # excluded, and recorded above
    norm = path.replace("\\", "/")
    if any(("/" + b + "/") in norm for b in PROTOTYPE_SHORT_ROOT):
        return None                      # excluded, and recorded above
    _t, sz, _v = struct.unpack_from("<3I", blob, 0)
    return 12 + sz == size


def _a_rws_root_is_audio(path, blob, size):
    """A `.rws` root chunk is a RenderWare Audio id.

    Deliberately written to accept **both** 0x0809 and 0x080D, because the id
    moved between Burnout 2 and Burnout 3 and an assumption naming only one
    would be a false negative on half the corpus.
    """
    v = _u32(blob, 0)
    return None if v is None else v in (0x0809, 0x080D)


#: `.txd`'s magic, measured: an **8-byte** sequence, not a 4-byte one.
#:
#: This corrects `EXPLORER_COMPLETENESS_REPORT.md` §4.6, which said "23 begin
#: 0x543C0000 and 2 begin 0x81EDDEBC — the same bytes reversed". The direction
#: was right and the arithmetic was not: reversing `0x543C0000` gives
#: `0x00003C54`, not `0x81EDDEBC`. What actually reverses is the whole 8-byte
#: run, so reading only the first word sees two unrelated-looking values. The
#: first version of this assumption tested four bytes and duly failed on the two
#: big-endian files — the register catching an error in the document that
#: created it.
TXD_MAGIC = bytes.fromhex("00003c5481eddebc")


def _a_txd_magic(path, blob, size):
    """`.txd` begins with the 8-byte magic, in either byte order."""
    if len(blob) < 8:
        return None
    return blob[:8] in (TXD_MAGIC, TXD_MAGIC[::-1])


def _a_dat_byteorder_pair(path, blob, size):
    """`streamed.dat`/`propinst.dat`'s leading word is small in one order.

    The evidence for "byte order is platform-specific, never a format
    difference": the same small value appears as 0x00000001 and 0x01000000.

    **Scoped by filename**, because `.dat` is at least six formats and the first
    version of this predicate applied it to all of them — including
    `AUTH_ENG.DAT`, which has no reason to obey a rule about world data. A
    predicate that tests the wrong population reports a violation that means
    nothing.
    """
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    if stem not in ("streamed", "propinst"):
        return None
    le, be = _u32(blob, 0), _u32(blob, 0, big=True)
    if le is None:
        return None
    return min(le, be) <= 0x100


#: The PSP wave-descriptor prefix, as **raw bytes on disc**.
#:
#: The first version of this assumption used the *canonicalized* UUID form
#: (`00010000440046ac`), which is what `_uuid_key` prints after byte-swapping
#: the leading fields — so it failed on 180 of 180 files. A UUID's printed form
#: and its bytes are not the same thing, and an assumption has to be written in
#: whichever one it is going to be tested against.
PSP_WAVE_PREFIX = bytes.fromhex("00000100004 4ac46".replace(" ", ""))


def _a_psp_wave_prefix(path, blob, size):
    """PSP `.hwd`/`.lwd` carry the constant 8-byte prefix at +0x18."""
    if len(blob) < 0x20:
        return None
    return blob[0x18:0x20] == PSP_WAVE_PREFIX


def _a_iso9660(path, blob, size):
    """An `.iso` carries the CD001 descriptor at the standard offset."""
    if len(blob) < 0x8001 + 5:
        return None
    return blob[0x8001:0x8006] == b"CD001"


def _a_b3_bgd_tag(path, blob, size):
    """A Burnout 3+ `.bgd` carries `dT?/` at offset 10, or `/?Td` on X360.

    Scoped by excluding **all three** Burnout 2 banner families. Excluding only
    `B2 Start Info` leaves 27 `B2Starts*` and 6 `B2SGDV 2` files in scope, and
    they have no offset-10 tag either — which is how this reported 179/212 on its
    first run.
    """
    from .refutations import _is_b2_bgd
    if len(blob) < 14 or _is_b2_bgd(blob):
        return None
    return blob[10:14] in (b"dT?/", b"/?Td")


#: The two record tags `.bcd` uses. The second was missed for a whole sprint
#: because every scan searched only for the first.
BCD_TAGS = (b"B2RIDV 0", b"B2RTDV 1")


def _a_bcd_record_table(path, blob, size):
    """A .bcd opens with a 20-byte record whose tag is NUL-terminated at +8."""
    if len(blob) < 20:
        return None
    return blob[:8] in BCD_TAGS and blob[8] == 0


def _a_bcd_uninitialised_tail(path, blob, size):
    """Bytes +9..+11 are uninitialized exporter memory, not a field.

    Held by taking one of only three values corpus-wide, one of which is MSVC's
    stack fill. Stated as an assumption rather than a fact because "uninitialised"
    is an inference from a small value set — a fourth value would be interesting
    and this is how it would surface.
    """
    if len(blob) < 12:
        return None
    return blob[9:12] in (b"\xcc\xcc\xcc", b"\xf7\x12\x00", b"\xfc\x12\x00")


def _mdebug_of(path, blob, size):
    """A `.mdebug` reader for an assumption predicate, or None.

    The predicate contract hands over a 64-byte head, and a `.mdebug`'s tables
    are at the *end* of the file. Rather than declare `head=None` — which on an
    extension-agnostic assumption would read every file in the corpus in full --
    this checks the head is an ELF of plausible size and only then opens the path
    itself. Three files in the corpus reach the second step.
    """
    if len(blob) < 4 or blob[:4] != b"ELF" or size < 1 << 20:
        return None
    if not _elf_has_section(path, b".mdebug"):
        return None
    try:
        with open(path, "rb") as fh:
            whole = fh.read()
    except OSError:
        return None
    try:
        return mdebug.read(whole)
    except mdebug.MdebugError:
        return None


def _elf_has_section(path, name):
    """Whether an ELF names a section, read by seeking rather than by slurping.

    Matters more than it looks. This predicate applies to every extension, so
    without a cheap gate it would read every multi-megabyte ELF in the corpus in
    full to discover that most have no `.mdebug`. Three do; the rest are settled
    from a few hundred bytes.
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(0x34)
            if len(head) < 0x34:
                return False
            e_shoff, = struct.unpack_from("<I", head, 0x20)
            e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(
                "<3H", head, 0x2E)
            if not e_shoff or not e_shnum or e_shstrndx >= e_shnum:
                return False
            fh.seek(e_shoff)
            table = fh.read(e_shentsize * e_shnum)
            if len(table) < e_shentsize * e_shnum:
                return False
            str_off, str_size = struct.unpack_from(
                "<2I", table, e_shstrndx * e_shentsize + 0x10)
            fh.seek(str_off)
            names = fh.read(min(str_size, 1 << 16))
            for i in range(e_shnum):
                at, = struct.unpack_from("<I", table, i * e_shentsize)
                if names[at:at + len(name) + 1] == name + bytes([0]):
                    return True
    except (OSError, struct.error):
        return False
    return False


def _a_mdebug_strides(path, blob, size):
    """Every documented ECOFF record size equals the stride the header implies."""
    md = _mdebug_of(path, blob, size)
    if md is None:
        return None
    checked = 0
    for _cnt, _n, _off, stride, doc in md.header.strides():
        if stride is None or doc is None:
            continue
        if abs(stride - doc) > 1e-9:
            return False
        checked += 1
    return True if checked >= 6 else None


def _a_mdebug_is_stabs(path, blob, size):
    """A `.mdebug` in this corpus carries STABS, not native MIPS type records."""
    md = _mdebug_of(path, blob, size)
    if md is None:
        return None
    census = md.stab_census()
    if not census:
        return False
    # the marker, and the bracket balance that proves the mark was read right
    return bool(census.get(0x00)) and census.get(0xC0) == census.get(0xE0)


#: Why the two `.mdebug` assumptions name no extension. Stated once, because an
#: unscoped assumption is normally one nobody thought about and the register's
#: own well-formedness test exists to catch exactly that.
_MDEBUG_SCOPE = (
    "every extension. The three specimens are executables named `SLUS_212.42`, `NFS.ELF` and `SLES_546.27`, so there is no extension to scope to -- and scoping to `.elf` would silently exclude two of the three, which is a selected denominator wearing a scope's clothes. The predicate is silent in microseconds unless the head is an ELF over 1 MB whose section table names `.mdebug`, so the whole register still runs in 18 s.")


#: The register. Order is by subsystem, not by importance — importance is what
#: the outcome column reports.
REGISTER = (
    # ---- Burnout 2's own formats -------------------------------------------
    Assumption(
        "bcd.banner",
        'every .bcd begins with the ASCII banner "B2RIDV 0"',
        "Burnout 2's other authored containers announce themselves the same way "
        "-- .bgd carries 'B2 Start Info version 3' and .sgd carries 'SGDVER 7' "
        "-- and the loader strcmp's the banner before reading anything else, so "
        "a file without it could not load.",
        _a_bcd_banner, exts=(".bcd",)),
    Assumption(
        "bcd.records",
        "a .bcd opens with a 20-byte record: an 8-byte tag, NUL at +8",
        "Measured on 540 of 540 across four platforms and two corpora. The tag is "
        "one of `B2RIDV 0` or `B2RTDV 1` and byte +8 is the string terminator "
        "every time, which is what makes the 20-byte stride a record boundary "
        "rather than a coincidence of the first file anyone looked at.",
        _a_bcd_record_table, exts=(".bcd",)),
    Assumption(
        "bcd.garbage",
        "the .bcd bytes at +9..+11 are uninitialised exporter memory",
        "Three values corpus-wide: `CC CC CC` on 390 files -- MSVC's "
        "uninitialised-stack fill, the same signature as .dff's `unused` field "
        "and .hsm/.lsm's post-version word -- and `F7 12 00` / `FC 12 00` on the "
        "other 150. A field takes many values or one; a field that takes three, "
        "one of which is a compiler's fill pattern, is not a field. **This is why "
        "the earlier reading of that word as an EE-RAM pointer was wrong.**",
        _a_bcd_uninitialised_tail, exts=(".bcd",)),
    Assumption(
        "bcd.three",
        "every .bcd contains at least one `B2RIDV 0` occurrence",
        "**Narrowed 2026-07-29.** This read \"exactly three banner "
        "occurrences\", measured 390 of 390 -- and it was counting only "
        "`B2RIDV 0` while a second tag, `B2RTDV 1`, exists. Once both are "
        "counted the leading record count runs 1..4 and 289 files carry trailing "
        "records too, so \"three\" was an artifact of the search string. The "
        "suspicion recorded at the time -- that three was too specific a number "
        "for an undecoded format -- was right, and for the right reason.",
        _a_bcd_three_banners, exts=(".bcd",), head=None),
    Assumption(
        "bgd.b3_tag",
        "a Burnout 3+ .bgd carries the tag dT?/ at offset 10 (/?Td on X360)",
        "Measured on 179 of 179 foreign-title .bgd files across four platforms. "
        "Worth stating because the later .bgd has **no banner at all** -- the "
        "Burnout 2 codec declines every one of them, correctly, and this tag is "
        "the only thing that identifies the later generation. It is also a sixth "
        "witness for the byte-order rule: one value, 0x2F3F5464, written both "
        "ways along platform lines.",
        _a_b3_bgd_tag, exts=(".bgd",)),
    Assumption(
        "sgd.banner",
        'every .sgd begins with "SGDVER"',
        "The `sgd` codec identifies files this way and `LoadGameData` in the "
        "Burnout 1 link map checks it.",
        _a_sgd_banner, exts=(".sgd",)),
    Assumption(
        "sgd.unknown8",
        "the .sgd word at +8 is zero",
        "Measured 0 on 299 of 299. Deliberately kept as an assumption and NOT "
        "used to rename the field: `static-is-not-proof-of-dead-code` says an "
        "unchanging value never proves nothing reads it. If a future build ever "
        "sets this word, that is a finding, and this is how it gets noticed.",
        _a_sgd_unknown8_zero, exts=(".sgd",)),
    # ---- RenderWare containers ---------------------------------------------
    Assumption(
        "rws.tiles",
        "a .rws root chunk's declared size covers the file exactly "
        "**in retail**",
        "The chunk-tree tiling property held on all 426 .rws and .dff files "
        "when the container was established, and it is the identification test "
        "`rwstream.sniff` uses. It was written when every .rws in the corpus "
        "was retail; the 2002 PS2 prototypes ingested 2026-07-30 trail up to "
        "4 bytes of uninitialised exporter buffer past the declared root, on "
        "63 of 166 files, at a rate that falls to zero by release.",
        _a_rws_tiles, exts=(".rws",),
        scope="retail",
        narrowed_to="excludes Burnout 2's 2002-07-27 and 2002-08-05 PS2 "
                    "prototypes; see ASSUMPTION_CHANGES.md A8 and T95"),
    Assumption(
        "rws.audio_root",
        "a .rws root chunk id is 0x0809 or 0x080D (RenderWare Audio)",
        "Burnout 2's wave banks are 0x0809. The id moved to 0x080D by Burnout "
        "3, which is why this assumption names both -- an assumption written "
        "for one title would fail on the next for the wrong reason.",
        _a_rws_root_is_audio, exts=(".rws",)),
    Assumption(
        "texdict.offset",
        "a .dic is a TEXDICTIONARY chunk at +0 (bare) or +4 (count-prefixed)",
        "Burnout 1 ships bare dictionaries; Burnout 2 prepends a texture count "
        "its own loader reads and discards. `texdict` probes both offsets "
        "rather than asking which game shipped the file.",
        _a_texdict_prefixed_or_bare, exts=(".dic",)),
    Assumption(
        "txd.magic",
        "a .txd begins with the 8-byte magic 00 00 3C 54 81 ED DE BC, in "
        "either byte order",
        "Measured on 25 of 25: 23 little-endian and 2 big-endian. Written "
        "order-agnostically on purpose. The **8-byte** width is a correction "
        "this register produced: the first version tested four bytes, on the "
        "strength of a claim in EXPLORER_COMPLETENESS_REPORT.md that the two "
        "leading words were byte-swaps of each other. They are not -- the whole "
        "eight-byte run reverses.",
        _a_txd_magic, exts=(".txd",)),
    # ---- RenderWare Audio wave dictionaries --------------------------------
    Assumption(
        "rwa.id",
        "an .awd/.hwd/.lwd begins with chunk id 0x0809",
        "It does on every console file, which is what made the project treat "
        "these as RenderWare Audio in the first place. **Stated here already "
        "narrowed to consoles**, because the unnarrowed form was disproved by "
        "the PSP builds before this register existed -- see "
        "ASSUMPTION_CHANGES.md A1. Kept in the register in its corrected form "
        "so that a *third* platform behaving differently would still surface.",
        _a_rwa_id, exts=(".awd", ".hwd", ".lwd"),
        platforms=("ps2", "xbox", "gc"),
        narrowed_to="console builds; PSP reuses the extensions for descriptors"),
    Assumption(
        "rwa.not_a_stream",
        "an .awd/.hwd/.lwd is NOT a tiling chunk stream",
        "The word at +4 is a linked-list pointer, not a size. This is the "
        "assumption `rwstream` relies on when it declines these files, so if it "
        "ever failed the codec would be wrongly refusing a file it could read.",
        _a_rwa_not_chunk_header, exts=(".awd", ".hwd", ".lwd")),
    Assumption(
        "rwa.uuid",
        "a console wave dictionary's UUID at +0x18 is one of the two known",
        "Measured on 651 PS2 and 49 Xbox files with perfect platform "
        "correlation. A third UUID appearing would mean either a third codec or "
        "a wrong offset, and both are worth knowing about immediately.",
        _a_rwa_uuid_per_platform, exts=(".awd", ".hwd", ".lwd"),
        platforms=("ps2", "xbox"),
        narrowed_to="console builds only"),
    Assumption(
        "rwa.psp_prefix",
        "PSP .hwd/.lwd carry the constant prefix 00 01 00 00 44 00 46 AC at +0x18",
        "Measured across Burnout Legends and Dominator PSP. The same signature "
        "appears in .swd records, which is the evidence that the two belong to "
        "one PSP audio system.",
        _a_psp_wave_prefix, exts=(".hwd", ".lwd"), platforms=("psp",)),
    # ---- formats named by magic in the 2026-07-29 survey -------------------
    Assumption("bnkl.magic", 'every .hdt/.ldt/.sdt begins with "BNKl"',
               "Measured 301 of 301, PSP only. Externally attributed to EA's "
               "SDT/BNKL format.",
               _a_bnkl, exts=(".hdt", ".ldt", ".sdt")),
    Assumption("dnbw.magic", 'every Xbox 360 .hwb/.xwb begins with "DNBW"',
               "Measured 140 of 140 on Xbox 360. The tag is 'WBND' "
               "byte-reversed, which is what a little-endian fourcc looks "
               "like in a big-endian file. "
               "**Narrowed 2026-07-30 by new evidence.** The statement was "
               "scoped to Xbox 360 in prose and the predicate was not, so it "
               "fired on every .xwb. Extracting Burnout 3's PAL Xbox assets "
               "produced 64 wave banks beginning 'WBND' -- the same format on "
               "a little-endian console, which is the project's own rule that "
               "byte order is platform-specific and never a format difference. "
               "Now 140 DNBW on x360 and 64 WBND on xbox, each 100%.",
               _a_dnbw, exts=(".hwb", ".xwb"), platforms=("x360",),
               scope="Xbox 360",
               narrowed_to="Xbox 360; the original Xbox writes the same tag "
                           "little-endian as 'WBND'"),
    Assumption("wbnd.magic", 'every original-Xbox .xwb begins with "WBND"',
               "Measured 64 of 64 on Burnout 3's PAL Xbox disc, the first "
               "original-Xbox wave banks in the corpus. The counterpart to "
               "dnbw.magic, and the pair is the evidence that the two consoles "
               "differ in byte order rather than in format.",
               _a_wbnd, exts=(".xwb",), platforms=("xbox",),
               scope="original Xbox"),
    Assumption("neko.magic", 'every .arena begins with "Neko"',
               "Measured 146 of 146, Burnout Dominator on PSP only. A magic "
               "constant across an entire single-title population is about as "
               "safe as an identification gets, which is exactly why it is "
               "worth stating rather than assuming: nothing else identifies "
               "this format.",
               _a_neko, exts=(".arena",)),
    Assumption("neko.version", "an .arena's version word is 1",
               "Measured 146 of 146. Held separately from the magic because a "
               "version that never varies is exactly the field a later build "
               "would bump.",
               _a_neko_v1, exts=(".arena",)),
    Assumption("gnsu.magic", 'every .gin begins with "Gnsu20"',
               "Measured 180 of 180, Burnout Revenge on Xbox 360 only. Nothing "
               "external describes this tag; the magic is all there is.",
               _a_gnsu, exts=(".gin",)),
    Assumption("loch.magic", 'every .loc begins with "LOCH"',
               "Measured 20 of 20 across Revenge and Dominator on three "
               "platforms.",
               _a_loch, exts=(".loc",)),
    Assumption("esm.text", "a .esm is human-readable text throughout its header",
               "All 38 open with ';***' and the line ';Src Engine Model "
               "Definition'. If this holds, the format needs a viewer rather "
               "than a decoder.",
               _a_esm_text, exts=(".esm",)),
    Assumption("mus.riff", 'every .mus is a RIFF file',
               "Measured 57 of 57: RIFF/WAVE, fmt tag 0xFFFE "
               "(WAVE_FORMAT_EXTENSIBLE) at 44,100 Hz. Stated as an assumption "
               "because the extension is Criterion's while the container is "
               "Microsoft's, and a later build could easily have put something "
               "else behind the same name -- which is what happened to "
               ".hwd/.lwd on PSP.",
               _a_riff, exts=(".mus",)),
    Assumption("bgv.zlib",
               "a .bgv/.btv beginning 78 DA inflates, and the inflated buffer "
               "repeats the same version word",
               "134 of 134 zlib-headed files inflate cleanly and every one "
               "begins 0x25 big-endian afterwards. The **agreement between the "
               "outer and inner readings** is what makes this a decode rather "
               "than 'the bytes happen to decompress' -- a wrong decompression "
               "would not produce a plausible version at offset zero 134 times.",
               _a_bgv_zlib_inflates, exts=(".bgv", ".btv"), head=None),
    Assumption("bgv.version", "a .bgv/.btv leading word is a small version number",
               "Measured as 0x17, 0x1F, 0x15 and six other small values, and "
               "independently described externally as a version byte. Tested in "
               "either order and bounded at 0x40 -- the claim is that the value "
               "is version-shaped, not that it is one of the six seen so far.",
               _a_bgv_version_small, exts=(".bgv", ".btv"), head=None),
    Assumption("dat.byteorder",
               "streamed/propinst .dat leading words are small in one order",
               "The fourth independent witness for the project's rule that byte "
               "order is platform-specific and never a format difference: the "
               "same small value appears as 0x00000001 and 0x01000000, split "
               "along PS2+PSP versus Xbox 360+GameCube.",
               _a_dat_byteorder_pair, exts=(".dat",)),
    # ---- system formats ----------------------------------------------------
    Assumption(
        "mdebug.strides",
        "a .mdebug's own count/offset pairs imply exactly the documented ECOFF "
        "record sizes",
        "binutils' `include/coff/sym.h` states FDR 72, PDR 52, SYMR 12, EXTR 16, "
        "AUXU 4, RFD 4 -- but a documented size is a claim about a *format*, not "
        "about the producer that wrote this file. Each table's distance to the "
        "next, divided by its entry count, is an independent measurement of the "
        "same number using nothing but the header. Recorded as an assumption "
        "because a producer is free to pad a table, and the first one that does "
        "would otherwise be read as garbage rather than as news.",
        _a_mdebug_strides, scope=_MDEBUG_SCOPE),
    Assumption(
        "mdebug.stabs",
        "a .mdebug in this corpus holds STABS encapsulated in ECOFF, not native "
        "MIPS type records",
        "Measured on all three specimens (Revenge, Dominator, NFS Most Wanted): "
        "the `@stabs` marker binutils documents is present, and the stab mark in "
        "`SYMR.index` reads back as standard stab codes with `N_LBRAC` exactly "
        "equal to `N_RBRAC`. Reasonable to state as provisional rather than "
        "settled because the format's native path exists and SGI's own compilers "
        "used it; a build from a different toolchain could carry `TIR`/`AUXU` "
        "types instead, and this is how that would surface -- as a violation "
        "rather than as an empty type list.",
        _a_mdebug_is_stabs, scope=_MDEBUG_SCOPE),
    Assumption("elf.magic", "every .elf and .irx begins with the ELF magic",
               "Both are ELF32 MIPS images -- R5900 for .elf, R3000 for .irx "
               "-- and `core.executable` relies on the magic to open either. "
               "Included in the register despite being nearly tautological "
               "because it is the cheapest possible check that the corpus "
               "iterator is actually reading the files it thinks it is.",
               _a_elf, exts=(".elf", ".irx")),
    Assumption("iso.cd001", "an .iso carries CD001 at offset 0x8001",
               "ISO 9660 places the primary volume descriptor at sector 16 and "
               "`iso9660.magic` matches there. **Untested for two sprints** "
               "because the corpus's only .iso was 0 bytes; a real 3.25 GB image "
               "arrived 2026-07-29 and it HOLDS. But note what it does not mean: "
               "the same disc's descriptor is a deliberate stub with an empty "
               "root record, and its filesystem is XDVDFS. `CD001` present is "
               "not `CD001` meaningful -- see REFUTATION_REGISTER.md RF12. The "
               "assumption is kept in its narrow form on purpose: it is a "
               "statement about six bytes, and it was only ever a statement "
               "about six bytes.",
               _a_iso9660, exts=(".iso",), head=0x8100),
)


# ------------------------------------------------------------------ runner ---
def check_all(register=REGISTER, roots=None, limit_per_ext=None):
    """Run every assumption against every matching corpus file.

    Reads only each assumption's declared `head` bytes, so a full pass over
    8,000 files costs a few seconds rather than reading 23 GB.
    """
    by_ext = collections.defaultdict(list)
    wildcard = []
    for a in register:
        if a.exts:
            for e in a.exts:
                by_ext[e].append(a)
        else:
            wildcard.append(a)

    results = {a.id: Result(a) for a in register}
    seen_per_ext = collections.Counter()

    for path, build, ext, size in survey.iter_corpus(roots):
        candidates = by_ext.get(ext, []) + wildcard
        if not candidates:
            continue
        if limit_per_ext is not None:
            seen_per_ext[ext] += 1
            if seen_per_ext[ext] > limit_per_ext:
                continue
        title, platform = survey.attribute(build)
        applicable = [a for a in candidates if a.applies(ext, title, platform)]
        if not applicable:
            continue
        heads = [a.head for a in applicable]
        need = None if any(h is None for h in heads) else max(heads)
        try:
            with open(path, "rb") as fh:
                blob = fh.read() if need is None else fh.read(need)
        except OSError:
            continue
        for a in applicable:
            try:
                verdict = a.predicate(path, blob, size)
            except Exception:                           # noqa: BLE001
                verdict = False
            results[a.id].note(path, verdict)

    return [results[a.id].finish() for a in register]


def summary(results):
    c = collections.Counter(r.outcome for r in results)
    return collections.OrderedDict((k, c.get(k, 0)) for k in OUTCOMES)


def render(results):
    out = ["ASSUMPTION VERIFICATION", "=" * 74]
    s = summary(results)
    out.append("  ".join("%s %d" % (k, v) for k, v in s.items()))
    out.append("")
    out.append("%-9s %-22s %11s  %s" % ("outcome", "id", "agree/tested",
                                        "statement"))
    for r in sorted(results, key=lambda r: OUTCOMES.index(r.outcome)):
        out.append(r.line())
        if r.outcome == VIOLATED:
            out.append("          disagreed on %d file(s), e.g. %s"
                       % (r.disagree,
                          ", ".join(os.path.basename(p) for p in r.examples)))
        if r.outcome == UNTESTED:
            out.append("          no corpus file exercises this")
    return "\n".join(out)

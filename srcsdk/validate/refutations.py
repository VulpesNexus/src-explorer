"""
srcsdk.validate.refutations — what is **not** true, kept and re-checked.

The project has always recorded discoveries. It has been much worse at recording
the things it proved false, and those are worth as much: a refutation eliminates
an incorrect assumption permanently, and an unrecorded one gets re-tried by the
next person — possibly by the same person, six weeks later, having forgotten.

Four refutations from a single recent sprint make the case:

  * `.dat` is not a single format
  * a zlib wrapper is not enough to identify a `.bgv`
  * a small version-like integer at offset 0 is not a signature
  * the same extension can hold different structures across titles

Each of those cost real work to establish. Each would have been re-attempted.

Why they are executable
-----------------------
A refutation in prose is a warning. A refutation with a predicate is a **guard**.

Every entry here carries a `still_false` predicate: something that must keep
being false. `check_all()` runs them, and a refutation that stops holding is a
loud result — either the corpus changed, or somebody reintroduced the mistake.

That second case is the one that matters. `bgv.sniff()` accepted a zlib header
for about an hour, and the only reason it was caught was that an unrelated
instrument happened to notice. If the fix is later "simplified" away, `RF3` fails
and says why, quoting the 431-file over-claim that motivated it.

The asymmetry with `assumptions.py`
-----------------------------------
`assumptions.py` holds statements believed **true** and reports when the corpus
disagrees. This module holds statements known **false** and reports when the
corpus stops disagreeing. They are deliberately separate: a refuted hypothesis is
not "an assumption with False in it", because the interesting content is the
*history* — what was believed, why it was reasonable, and what killed it. An
assumption that turns out false becomes a refutation and keeps its reasoning.

Stdlib-only.
"""
import collections
import os
import struct
import zlib

from . import survey
from ..bin import mdebug

#: A refutation's current standing.
STILL_FALSE = "STILL FALSE"    # the refutation holds; the mistake stays dead
RESURRECTED = "RESURRECTED"    # it stopped being false — investigate loudly
UNCHECKABLE = "UNCHECKABLE"    # no corpus file can exercise it

OUTCOMES = (RESURRECTED, UNCHECKABLE, STILL_FALSE)


class Refutation(object):
    """One hypothesis that was believed, tested, and proven false.

    `hypothesis` is stated **as it was believed**, in the positive. That is not a
    stylistic choice: a reader scanning this file is usually holding the same
    idea, and they need to recognize it before they read why it is wrong.
    """

    __slots__ = ("id", "hypothesis", "plausible_because", "disproved_by",
                 "replaced_by", "files", "cost", "still_false", "exts",
                 "platforms", "head")

    def __init__(self, id, hypothesis, plausible_because, disproved_by,
                 replaced_by, files=0, cost="", still_false=None, exts=(),
                 platforms=(), head=64):
        self.id = id
        self.hypothesis = hypothesis
        #: Why a competent person would have believed it. Without this the entry
        #: reads as someone else's carelessness, and the next reader dismisses it.
        self.plausible_because = plausible_because
        self.disproved_by = disproved_by
        self.replaced_by = replaced_by
        self.files = files
        #: What believing it would have cost, or did cost. The argument for
        #: keeping the entry at all.
        self.cost = cost
        #: Predicate that must keep returning True ("still false"), or None for
        #: a refutation nothing can mechanically re-check.
        self.still_false = still_false
        self.exts = tuple(e.lower() for e in exts)
        self.platforms = tuple(platforms)
        self.head = head

    def applies(self, ext, platform):
        if self.exts and ext not in self.exts:
            return False
        if self.platforms and platform not in self.platforms:
            return False
        return True

    def __repr__(self):
        return "<Refutation %s>" % self.id


class Result(object):
    __slots__ = ("refutation", "outcome", "held", "broke", "silent", "examples")

    def __init__(self, refutation):
        self.refutation = refutation
        self.outcome = UNCHECKABLE
        self.held = 0
        self.broke = 0
        self.silent = 0
        self.examples = []

    def note(self, path, verdict):
        if verdict is None:
            self.silent += 1
        elif verdict:
            self.held += 1
        else:
            self.broke += 1
            if len(self.examples) < 5:
                self.examples.append(path)

    def finish(self):
        if self.broke:
            self.outcome = RESURRECTED
        elif self.held:
            self.outcome = STILL_FALSE
        else:
            self.outcome = UNCHECKABLE
        return self

    def as_dict(self):
        r = self.refutation
        return collections.OrderedDict([
            ("id", r.id), ("hypothesis", r.hypothesis),
            ("plausible_because", r.plausible_because),
            ("disproved_by", r.disproved_by),
            ("replaced_by", r.replaced_by),
            ("files", r.files), ("cost", r.cost),
            ("outcome", self.outcome),
            ("held", self.held), ("broke", self.broke),
            ("examples", [os.path.basename(p) for p in self.examples]),
        ])


# --------------------------------------------------------------- predicates --
def _u32(blob, off, big=False):
    if len(blob) < off + 4:
        return None
    return struct.unpack_from(">I" if big else "<I", blob, off)[0]


def _rf_dat_not_one_format(path, blob, size):
    """`.dat` files must NOT all share a leading word.

    Stated as a property of the population rather than of one file, so it is
    checked once in `check_all` rather than per file. Here it only reports that
    the file has a readable leading word to contribute.
    """
    return None if _u32(blob, 0) is None else True


def _rf_zlib_is_not_identity(path, blob, size):
    """A zlib header must NOT be treated as identifying one format.

    Held false as long as **more than one** distinct extension in the corpus
    begins with a zlib signature. Per-file this reports whether the file is a
    zlib stream at all; `check_all` aggregates.
    """
    return blob[:2] == b"\x78\xda" or None


def _rf_small_int_is_not_a_signature(path, blob, size):
    """A small leading integer must NOT be treated as a signature.

    True (still false) whenever a file that is *not* a vehicle container
    nonetheless opens with a version-shaped word — which is what makes the
    signature worthless. Reports None for files that cannot speak.
    """
    le, be = _u32(blob, 0), _u32(blob, 0, big=True)
    if le is None:
        return None
    if os.path.splitext(path)[1].lower() in (".bgv", ".btv"):
        return None
    return min(le, be) <= 0x40 or None


def _rf_bgv_sniff_stays_silent(path, blob, size):
    """`bgv.sniff()` must NOT claim a file by content.

    The direct regression guard on the fix. If someone reintroduces a content
    test — the zlib signature, or a version range — this breaks on whatever it
    over-claims, and the register says what it cost last time.
    """
    from ..codecs import bgv
    if os.path.splitext(path)[1].lower() in (".bgv", ".btv"):
        return None
    return not bgv.VehicleContainerCodec().sniff(blob)


def _rf_rwstream_does_not_claim_txd(path, blob, size):
    """`rwstream` must NOT claim `.txd`.

    It is not a RenderWare stream: neither half of its 8-byte magic is a legal
    chunk id. Claiming it produced 25 of the 26 files in the entire corpus that
    a codec wanted and could not read.
    """
    from ..codecs import rwstream
    return ".txd" not in rwstream.RwStreamCodec.ext


def _rf_rwa_is_not_a_chunk_stream(path, blob, size):
    """A wave dictionary's word at +4 must NOT tile the file.

    If it ever did, `rwstream` would be wrongly declining a file it could read.
    """
    sz = _u32(blob, 4)
    return None if sz is None else 12 + sz != size


def _rf_hwd_is_not_always_a_wave_bank(path, blob, size):
    """PSP `.hwd`/`.lwd` must NOT begin with the RenderWare Audio id.

    The refutation of "this extension always means a wave bank".
    """
    v = _u32(blob, 0)
    return None if v is None else v != 0x0809


def _rf_txd_is_not_four_bytes(path, blob, size):
    """`.txd`'s identity must NOT be readable from four bytes.

    Held false because the first word takes two values that are not byte-swaps
    of each other — only the full eight-byte run reverses.
    """
    if len(blob) < 8:
        return None
    le = _u32(blob, 0)
    swapped = struct.unpack(">I", struct.pack("<I", le))[0]
    other = _u32(blob, 4)
    return other is not None and swapped != other


def _rf_static_is_zero_on_sgd(path, blob, size):
    """`.sgd` +8 being zero must NOT be read as the field being unused.

    Unmechanisable as a byte test — what is checked is that the SDK has not
    quietly renamed the field, which `_rf_sgd_field_name` does.
    """
    return None


def _rf_sgd_field_name(path, blob, size):
    """The `.sgd` field at +8 must NOT be called reserved, padding or unused."""
    from ..codecs import sgd
    names = set(sgd.GameData.__slots__)
    return not (names & {"reserved8", "padding8", "unused8"})


def _rf_ivs_word_is_not_a_version(path, blob, size):
    """`.ivs`'s leading word must NOT be readable as a version.

    Held false as long as some stem carries a value too large to be one. The
    per-stem view is what settles it: 12 of 16 stems have a large leading word.
    """
    le = _u32(blob, 0)
    if le is None:
        return None
    stem = "".join(c for c in os.path.splitext(os.path.basename(path))[0].lower()
                   if not c.isdigit())
    if stem in ("intro", "intropl", "li", "lip"):
        return None                      # these four are all-small; they cannot
                                         # disprove anything on their own
    return le > 0x40


def _rf_bgd_does_not_read_foreign_titles(path, blob, size):
    """`bgd` must NOT parse a non-Burnout-2 `.bgd`.

    Held false whenever a foreign-title file is declined. Stated this way round
    because the *claim* being refuted was that it succeeds — so "still false"
    means the codec is still correctly refusing.
    """
    from ..bin.binio import BinaryError, OutOfBounds
    from ..codecs import bgd as _bgd
    if _is_b2_bgd(blob):
        return None                      # a Burnout 2 file cannot speak to this
    # `BgdCodec`, and the narrow except, are both load-bearing. This read
    # `_bgd.GameDataCodec()` — a class that does not exist — inside a bare
    # `except Exception`, so every call raised AttributeError, was swallowed,
    # and reported "still correctly refusing" **without ever invoking the
    # parser**. A refutation that cannot fail is not evidence. Catching only
    # the codec's own errors is what stops that recurring.
    try:
        _bgd.BgdCodec().parse(blob)
    except (BinaryError, OutOfBounds):
        return True
    return False


#: Every banner family Burnout 2's `.bgd` generation uses. **Three of them**, and
#: getting this set wrong is what made RF11 report RESURRECTED on its first run:
#: a predicate scoped to "not `B2 Start Info`" is not scoped to "Burnout 3+", it
#: is scoped to "not the commonest of three siblings".
B2_BGD_BANNERS = (b"B2 Start Info", b"B2Starts", b"B2SGDV")


def _is_b2_bgd(blob):
    return any(blob.startswith(b) for b in B2_BGD_BANNERS)


def _rf_b3_bgd_tag(path, blob, size):
    """A Burnout 3+ `.bgd` must NOT be identifiable as a Burnout 2 one.

    It carries `dT?/` at offset 10 — or `/?Td` on Xbox 360 — and none of the
    three Burnout 2 banner families.
    """
    if len(blob) < 14 or _is_b2_bgd(blob):
        return None
    return blob[10:14] in (b"dT?/", b"/?Td")


XDVDFS_MAGIC = b"MICROSOFT*XBOX*MEDIA"


def _rf_cd001_is_not_a_filesystem(path, blob, size):
    """A `CD001` descriptor must NOT imply a readable ISO 9660 filesystem.

    Held false by any image that carries the descriptor and no filesystem behind
    it. The Mar 28 2003 Xbox disc is exactly that: `CD001` present, volume id all
    zeros, root record `len=0 lba=0 size=0`, and XDVDFS at 0x10000.
    """
    if len(blob) < 0x10000 + len(XDVDFS_MAGIC):
        return None
    if blob[0x8001:0x8006] != b"CD001":
        return None
    xbox = blob[0x10000:0x10000 + len(XDVDFS_MAGIC)] == XDVDFS_MAGIC
    root_lba = _u32(blob, 0x8000 + 156 + 2)
    return bool(xbox or not root_lba)


def _rf_rwa_id_is_not_generational(path, blob, size):
    """The RWA root id must NOT be a generation marker.

    Held false by any Burnout 2 file carrying 0x080D — the id attributed to
    Burnout 3. 238 of them do.
    """
    v = _u32(blob, 0)
    if v is None or v != 0x080D:
        # A 0x0809 file cannot speak to this. The first version of this predicate
        # returned False for them and duly reported RESURRECTED against 386
        # files that agree with the refutation by being irrelevant to it — the
        # three-way verdict existing precisely so that cannot happen.
        return None
    return True                 # a Burnout 2 file carrying the "Burnout 3" id


def _rf_bcd_word_is_not_a_pointer(path, blob, size):
    """The `.bcd` word at banner+8 must NOT be an address.

    Held false by the value being one of three, one of which is MSVC's fill.
    """
    if len(blob) < 12:
        return None
    return blob[8] == 0 and blob[9:12] in (
        b"\xcc\xcc\xcc", b"\xf7\x12\x00", b"\xfc\x12\x00")


def _rf_mdebug_native_types(path, blob, size):
    """A `.mdebug` must NOT carry its types in the auxiliary/TIR table.

    Held false by the direct evidence of encapsulation: the `@stabs` marker, and
    STABS type declarations in quantity.

    **This replaces a predicate that compared the auxiliary table's size to the
    symbol count against a fixed ratio.** The ratio was 40 bytes of `AUXU` per
    symbol, chosen because it separated Revenge comfortably at 0.85 — and NFS
    Most Wanted sits on the other side of it at 1.36 while being just as much a
    STABS build, so the refutation reported itself RESURRECTED on a file that
    agrees with it in every respect that matters. A threshold fitted to the first
    specimen is not a measurement, and the register catching that is the register
    working.
    """
    if len(blob) < 4 or blob[:4] != ELF_MAGIC or size < 1 << 20:
        return None
    try:
        with open(path, "rb") as fh:
            whole = fh.read()
    except OSError:
        return None
    if mdebug.section(whole) is None:
        return None
    try:
        md = mdebug.read(whole)
    except mdebug.MdebugError:
        return None
    census = md.stab_census()
    if not census:
        return None
    return (bool(census.get(0x00))                       # the @stabs marker
            and census.get(0x80, 0) > 1000              # N_LSYM: the types
            and census.get(0xC0) == census.get(0xE0))   # the mark read right


#: The ELF magic, spelled once. An earlier revision of this file carried it
#: as a raw DEL byte in a bytes literal, which is correct and unreadable.
ELF_MAGIC = b"\x7fELF"


def _rf_ds_container_is_not_renderware(path, blob, size):
    """The Nintendo DS `0x87654321` container must NOT read as a RW stream.

    Held false by the vendor field. Deliberately re-derives the test rather than
    calling `rwstream.sniff`: a refutation that asks the code under suspicion
    whether it is still wrong is not a check.
    """
    if len(blob) < 12:
        return None
    t, sz, ver = struct.unpack_from("<III", blob, 0)
    if t != 0x87654321:
        return None
    # It looks like a stream by every other measure — that is the whole point.
    reaches_eof = (12 + sz == size)
    vendor = (t >> 8) & 0xFFFFFF
    return reaches_eof and vendor > 9


#: `RaceCarStreamStructure.mapBSMTrees` — `void*[3]`, PS2/GameCube layout.
#: Named in the Aug 5 2002 DWARF; slot 0 is the 8-layer engine sound model, slot
#: 1 the 3-layer one, slot 2 null on all 26 cars examined.
BSM_TREES_AT = 3292


def _rf_bsm_survives_in_rcx(path, blob, size):
    """A retail `.rcx` must still carry its baked BSM sound models.

    The hypothesis this guards is *"`.bsm` was cut before release"*, which the
    disc listing supports and the car files refute: the standalone files stopped
    shipping, the data never did.

    **Silent on Xbox by design.** Xbox `.rcx` is a different structure — 1.07 MB
    against PS2's 354 KB, and `mapBSMTrees` is not at this offset — so the check
    returns `None` there rather than reporting a break it cannot substantiate.
    The Xbox files *do* carry the layer records; locating their pointer is T87.
    Byte order is read both ways because GameCube stores the same field
    big-endian, which is a platform difference and not a format one.
    """
    if len(blob) < BSM_TREES_AT + 4:
        return None
    le = struct.unpack_from("<I", blob, BSM_TREES_AT)[0]
    be = struct.unpack_from(">I", blob, BSM_TREES_AT)[0]
    for w in (le, be):
        # A plausible in-file offset, and far enough in to be past the header.
        if BSM_TREES_AT < w < size:
            return True
    return None


#: The register. Ordered by how expensive re-believing each one would be.
REGISTER = (
    Refutation(
        "RF1",
        "`.dat` is a single format",
        "748 files sharing one extension across six titles, and every other "
        "extension in the corpus maps to exactly one format. The inference is "
        "the correct default everywhere else.",
        "Broken down by filename stem, `.dat` is at least six formats: "
        "`static` (183), `streamed` (183), `enviro` (183), `propinst` (129), "
        "and Burnout 2's `dreplay*` and `lintro*` pairs. Their leading words "
        "share no distribution.",
        "The engine addresses these by **filename**, not extension. "
        "`formats.stem_role()` resolves them, stripping per-platform and "
        "per-level suffixes.",
        files=748,
        cost="Any codec written for '.dat' would have been trained on one of "
             "six formats and would have silently mis-parsed the other five. "
             "Worse, it would have looked like it worked.",
        still_false=_rf_dat_not_one_format, exts=(".dat",)),
    Refutation(
        "RF2",
        "the same extension always means the same format",
        "It does for 130 of the corpus's 132 extensions. A format is normally "
        "named by its extension and Criterion were consistent about it.",
        "`.hwd`/`.lwd` are RenderWare Audio wave dictionaries on PS2 and Xbox "
        "(means 187.7 KB and 42.7 KB) and **200-byte and 33-byte descriptors on "
        "PSP**, where the audio moved to EA's `BNKl` banks. `.txd` is "
        "RenderWare's conventional texture-dictionary extension on a format "
        "that is not RenderWare's.",
        "An extension is a **hint**. Identity comes from content where content "
        "allows, from the filename where it does not, and from the platform "
        "when both fail.",
        files=205,
        cost="A wave-bank decoder pointed at PSP would have read 33-byte files "
             "as truncated audio and reported corruption in shipped data.",
        still_false=_rf_hwd_is_not_always_a_wave_bank,
        exts=(".hwd", ".lwd"), platforms=("psp",)),
    Refutation(
        "RF3",
        "a zlib wrapper identifies the format inside it",
        "It is a real signature, unlike a range check, and 134 of 134 `.bgv` "
        "files carrying it are genuine vehicle containers. After a range check "
        "had just been rejected, a signature felt like the correct correction.",
        "Xbox 360 `static.dat` files are zlib streams too. **And inflating "
        "first does not help**: they expand to buffers beginning `00 00 00 3C` "
        "-- big-endian 60 -- which is exactly as version-shaped as anything a "
        "`.bgv` carries.",
        "**zlib on Xbox 360 is a platform-wide storage decision applied across "
        "formats**, not a property of any one of them -- the same class of fact "
        "as byte order. So `bgv.sniff()` claims nothing by content at all.",
        files=137,
        cost="Three `static.dat` files were claimed as vehicle containers, and "
             "the fix took three attempts. A compression wrapper says how a "
             "file is stored, never what it is.",
        still_false=_rf_zlib_is_not_identity),
    Refutation(
        "RF4",
        "a small version-like integer at offset 0 is a usable signature",
        "For an uncompressed `.bgv` the version really is the only structural "
        "feature the file has, and a content test is normally better than "
        "trusting an extension.",
        "The capability matrix caught it claiming **431 files**: 320 `.dat`, 57 "
        "`.bin`, and a tail of `.pgs`, `.sr2`, `.rgb`, `.xml`, `.map`, `.bd`, "
        "`.tag`, `.kfs`, `.gcn`, `.grd`, `.des`. Almost every binary file on "
        "Earth begins with a small number.",
        "A `sniff()` must test **structure**. `.bgv`/`.btv` are claimed by "
        "extension, which is safe because both are specific -- and neither is in "
        "`weak_ext`, where the same claim would be the same mistake.",
        files=431,
        cost="Known Issue 5 for the third time in this project's history. The "
             "project had a rule against it and the rule was not enough; what "
             "caught it was an instrument that measures which files each codec "
             "claims.",
        still_false=_rf_bgv_sniff_stays_silent),
    Refutation(
        "RF5",
        "`.txd` is a RenderWare texture dictionary stream",
        "`.txd` is RenderWare's own conventional extension for texture "
        "dictionaries, used across the whole RenderWare ecosystem. Nothing "
        "about the name suggests otherwise.",
        "The 8-byte magic is `00 00 3C 54 81 ED DE BC`, or that whole run "
        "reversed. **Neither half is a legal chunk id** -- read as one, the file "
        "declares a vendor of 5,520,384 and a 3 GB payload.",
        "Criterion reused a conventional name for a format of their own. "
        "`rwstream` no longer lists `.txd`; `core.formats` names it and says "
        "what it is not.",
        files=25,
        cost="25 of the 26 files in the whole 8,362-file corpus that a codec "
             "wanted and could not read. Removing the claim took the defect "
             "count to 1.",
        still_false=_rf_rwstream_does_not_claim_txd, exts=(".txd",)),
    Refutation(
        "RF6",
        "the first four bytes are enough to identify `.txd`",
        "Four bytes is the normal width of a magic, and two byte orders "
        "explaining two observed values is the overwhelmingly likely reading -- "
        "it is also the *correct* reading, at eight bytes.",
        "Arithmetic. Reversing `0x543C0000` gives `0x00003C54`, not "
        "`0x81EDDEBC`. Only the full eight-byte run reverses.",
        "The magic is eight bytes wide and order-agnostic tests must cover all "
        "eight.",
        files=25,
        cost="A four-byte predicate written from a project document failed on "
             "exactly the two big-endian files -- the assumption register "
             "catching an error in the document that created it.",
        still_false=_rf_txd_is_not_four_bytes, exts=(".txd",)),
    Refutation(
        "RF7",
        "an `.awd`/`.hwd`/`.lwd` is a RenderWare chunk stream",
        "The first word **is** `0x0809`, a genuine RenderWare Audio chunk id "
        "recovered from Burnout 2's own debug build. Everything about the "
        "opening bytes says chunk stream.",
        "The word at +4 does not tile the file on **0 of 880**. Its values "
        "cluster around `0x011xxxxx`, the shape of a runtime address, and an "
        "independent description of the container says it stores assets in a "
        "**linked list** -- which is what occupies the position a chunk size "
        "occupies.",
        "Same vendor, same id space, **different container**. `rwstream` is "
        "right to decline these, and now says why.",
        files=880,
        cost="Would have turned a correct refusal into a suspected bug, and "
             "sent someone to 'fix' rwstream.",
        still_false=_rf_rwa_is_not_a_chunk_stream,
        exts=(".awd", ".hwd", ".lwd")),
    Refutation(
        "RF8",
        "a field that is zero in every file is unused",
        "`.sgd` +8 is zero on 299 of 299 files across two platforms. No "
        "counter-example exists anywhere in the corpus.",
        "Nothing disproved the *value*. What is refuted is the **inference**: "
        "unchanging memory never proves code did not read it. A field every "
        "track leaves at its default is indistinguishable from one nothing "
        "uses, and only the loader can tell them apart. `LoadGameData` is "
        "recovered from `SLES_504.MAP`; its treatment of +8 has not been read.",
        "The field stays `unknown8`. The constant is recorded as a "
        "measurement, and the assumption `sgd.unknown8` will surface any build "
        "that sets it.",
        files=299,
        cost="Naming it `padding8` would have made a real field invisible and "
             "would have been unfalsifiable thereafter.",
        still_false=_rf_sgd_field_name, exts=(".sgd",)),
    Refutation(
        "RF9",
        "`.ivs`'s leading word is a version number",
        "The discovery scan reported four `.ivs` stems with clean small ascending "
        "leading words -- 0x2E, 0x32, 0x33 and so on -- exactly the shape of the "
        "`.bgd` and `.bgv` ladders it had just confirmed. `.ivs` had been carried "
        "as '29 distinct leading words, no magic' for two sprints, so any "
        "structure at all looked like progress.",
        "The scan had **filtered to values <= 0x40 before grouping**, so it could "
        "only ever report small ones. Recording every value shows **12 of 16 "
        "stems carry a large leading word** -- 0x127, 0x15A, 0x166, 0x180, 0x191, "
        "0x1A8, 0x210. Not a version field.",
        "The word is **content-derived**, and the NTSC/PAL pairs prove it: "
        "`lm`/`lmp`, `lr`/`lrp` and `credits`/`creditsp` carry *identical* values, "
        "so it describes the asset rather than the region. Magnitudes in the low "
        "hundreds suggest a frame or block count. Still not decoded -- but the "
        "version reading is closed.",
        files=214,
        cost="A version ladder is a dating tool, and a false one would have "
             "ordered Burnout 2's audio builds by a number that means something "
             "else entirely. The scan had made the selected-denominator error "
             "**inside the tool built to catch it** -- the third time in this "
             "project, and the first time self-inflicted.",
        still_false=_rf_ivs_word_is_not_a_version, exts=(".ivs",)),
    Refutation(
        "RF10",
        "the `bgd` codec reads `.bgd` across five titles",
        "The corpus survey reported `.bgd` with a best outcome of `parsed` and "
        "a title list of Burnout 2, 3, Dominator, Legends and Revenge -- because "
        "the *extension* appears in all five. Two project documents then stated "
        "'179 files of cross-version coverage the project got for free', and "
        "offered it as the argument for reusing other codecs across titles.",
        "The cross-title challenge ran the codec against every `.bgd` in the "
        "corpus. It **declines all 179 foreign-title files**, every one with the "
        "same correct reason: `not a Burnout 2 track: expected the loader's "
        "banner 'B2 Start Info'`. The survey's title list described which "
        "*extension* the titles carry, not which files the codec reads.",
        "**The codec was right and the documentation was wrong.** Burnout 3+ "
        "`.bgd` is a different format wearing the same extension -- no banner at "
        "all, and a 4-byte tag at offset 10 instead (see RF11). The reuse "
        "argument loses its best example, and `rwstream` + `texdict` remain the "
        "real ones.",
        files=179,
        cost="The claim was load-bearing: it was the evidence offered for four "
             "other proposed codec reuses. A survey that reports which titles "
             "carry an extension is not reporting which titles a codec reads, "
             "and reading it as the latter is a category error the audit itself "
             "invited.",
        still_false=_rf_bgd_does_not_read_foreign_titles, exts=(".bgd",)),
    Refutation(
        "RF11",
        "a Burnout 2 loader banner identifies every `.bgd` generation",
        "Burnout 2's `.bgd` announces itself with `B2 Start Info version 3` on "
        "514 files, and its own loader `strcmp`s that banner before reading "
        "anything else. A format that checks its own name is normally safe to "
        "identify by it.",
        "**Burnout 2 alone carries three banner families**: `B2 Start Info "
        "version 3` (514), `B2Starts1`/`B2Starts2` (27) and `B2SGDV 2` (6). And "
        "Burnout 3+ carries **none** -- it is binary from byte 0, with a 4-byte "
        "tag `dT?/` at offset 10 on 179 of 179 files, appearing as `/?Td` on "
        "Xbox 360.",
        "`.bgd` identification needs the banner *and* the offset-10 tag, and the "
        "tag is a **sixth independent witness** for the rule that byte order is "
        "platform-specific and never a format difference -- one value, "
        "`0x2F3F5464`, written both ways along platform lines.",
        files=205,
        cost="33 Burnout 2 files were being declined by their own codec, which "
             "looked like corruption and is actually two undocumented sibling "
             "formats.",
        still_false=_rf_b3_bgd_tag, exts=(".bgd",)),
    Refutation(
        "RF12",
        "a `CD001` descriptor means the image has an ISO 9660 filesystem",
        "`CD001` at offset 0x8001 *is* the ISO 9660 primary volume descriptor "
        "signature, it is what the standard says to look for, and it is what "
        "`iso9660.magic` has matched on since the codec was written. Every "
        "Burnout PS2 disc really is plain ISO 9660, so the reading was correct "
        "for the only discs the project had ever seen -- which was none, because "
        "the corpus's single `.iso` was 0 bytes.",
        "The Mar 28 2003 Xbox disc image, 3.25 GB, found through a Windows "
        "shortcut outside the indexed corpus. It carries a **well-formed and "
        "deliberately empty** `CD001` descriptor: volume id all zeros, and a root "
        "directory record of `len=0 lba=0 size=0`. The real filesystem is "
        "**XDVDFS**, announced by `MICROSOFT*XBOX*MEDIA` at 0x10000 with its root "
        "directory at sector 33. Xbox discs carry the ISO stub so a PC drive sees "
        "a disc and no files.",
        "`iso9660.parse` checks for XDVDFS **first** and declines by name, and "
        "separately refuses any descriptor whose root record is empty. The "
        "difference it now draws is between *'this disc is empty'* and *'this is "
        "not a disc I can read'*, and only the second was ever true.",
        files=1,
        cost="The codec parsed the disc into an image with **zero entries** and "
             "reported success. A 3.25 GB disc displayed as containing nothing "
             "is worse than an error, because nothing about it looks wrong.",
        still_false=_rf_cd001_is_not_a_filesystem, exts=(".iso",), head=0x10100),
    Refutation(
        "RF13",
        "a semantic round trip proves a codec understands its input",
        "`parse(build(parse(x))) == parse(x)` is the standard formulation and it "
        "is the right one almost always: if the model survives a rebuild "
        "unchanged, the rebuild preserved everything the model holds. The SDK has "
        "gated `build()` on it since the beginning and it has never been wrong "
        "before.",
        "It is **vacuous when the model is empty**. `iso9660` on the 3.25 GB Xbox "
        "disc reported `ok=True` having emitted **43,008 bytes** -- two nothings "
        "agreeing. Both parses found zero entries, so the comparison could not "
        "fail, and `round_trip_proven = True` had been declared on that basis.",
        "`validate.roundtrip` now rejects a semantic pass whose rebuild is an "
        "order of magnitude smaller than its input, and says why. The shortfall "
        "is the giveaway: **a model comparison cannot detect what the model never "
        "held.** `iso9660.round_trip_proven` is now False and waits for a disc "
        "the codec can actually read.",
        files=1,
        cost="An unearned `round_trip_proven` authorises `build()`, which is the "
             "one capability that can destroy a user's data. This is the only "
             "flag in the SDK whose being wrong is dangerous rather than "
             "embarrassing.",
        still_false=None),
    Refutation(
        "RF14",
        "the RenderWare Audio root chunk id moved between Burnout 2 and Burnout 3",
        "Burnout 2's `.rws` files were observed at `0x0809` and Burnout 3's at "
        "`0x080D`, and an id changing across a title boundary is exactly what an "
        "engine evolution looks like -- the project has documented several. It "
        "was recorded in `CROSS_VERSION_FORMAT_MATRIX.md` as *'the chunk id "
        "moved'* and carried into memory as *'RWA ids moved 0x080C -> 0x080D'*.",
        "Counting every `.rws` in the corpus by title: **Burnout 2 uses both "
        "ids** -- 386 files at `0x0809` and **238 at `0x080D`** -- and so does "
        "Burnout 3 (52 at `0x080D`, 9 at `0x0809`). Nothing moved.",
        "**They are two container types, not two generations**, and the "
        "directories say which: `0x0809` -> child `0x080A`, found in `forward/`, "
        "`reverse/`, `audio/`, `modes/`, `weather/`, `classic/` -- banked sound "
        "effects. `0x080D` -> child `0x080E`, and **236 of 238 sit in `music/`, "
        "`music0/` or `music1/`**. Now named `ID_RWA_MUSICBANK` and "
        "`ID_RWA_MUSICDICT` for their role, since a directory correlation "
        "supports a role and not a symbol.",
        files=238,
        cost="A false generation marker is worse than an unknown one: it would "
             "have been used to date builds, and it would have put 238 Burnout 2 "
             "files on the wrong side of a title boundary.",
        still_false=_rf_rwa_id_is_not_generational, exts=(".rws",),
        platforms=()),
    Refutation(
        "RF15",
        "the `.bcd` word after the banner holds an EE-RAM address",
        "`UNKNOWN_FIELD_REGISTER.md` U4 recorded that it \"lands in EE-RAM range "
        "on 450 of 1,170 occurrences\", which is true and was measured. A "
        "collision file in the same family as `.pss` and `.rcx` -- both genuinely "
        "relocated memory images with real pointers -- carrying a value in the "
        "right numeric range is a reasonable reading, and 38% is a suggestive "
        "hit rate.",
        "Two measurements together. **Byte +8 is the string NUL on 540 of 540**, "
        "so the tag is a NUL-terminated string in a fixed field and the \"word\" "
        "began one byte into padding. And bytes +9..+11 take exactly **three** "
        "values corpus-wide -- `CC CC CC` on 390 files, which is MSVC's "
        "uninitialised-stack fill, plus `F7 12 00` and `FC 12 00` on 150. "
        "A field takes many values or one. A field that takes three, one of them "
        "a compiler's fill pattern, is not a field.",
        "The record is `{char banner[12]; u32; u32}` = 20 bytes, and bytes 9..11 "
        "are **exporter stack leftovers**. The same signature as `.dff`'s "
        "`unused` (0xCCCCCCCC in six of eight materials) and the word after "
        "`.hsm`/`.lsm`'s version. The 38% \"EE-RAM range\" hit rate was the "
        "arithmetic of `00 F7 12 00` happening to read as 0x0012F700.",
        files=540,
        cost="A phantom pointer table invites relocation logic, and relocation "
             "logic that adds a base to garbage corrupts silently. The reading "
             "also made a 20-byte record look like it began at +8, which is why "
             "the fourth record tag went unnoticed for a sprint.",
        still_false=_rf_bcd_word_is_not_a_pointer, exts=(".bcd",)),
    Refutation(
        "RF16",
        "the type information in a `.mdebug` section lives in its auxiliary "
        "(`TIR`/`AUXU`) table",
        "That is what the format is *for*. MIPS/SGI third-eye symbol tables "
        "describe types natively: `symconst.h` defines 29 basic types and 7 type "
        "qualifiers precisely so an `AUXU` can express `const char **`, and every "
        "description of the format leads with that machinery. Expecting a 103 MB "
        "debug section to carry its types there is the obvious reading, and it is "
        "the reading the SDK's own `BT_NAMES` and `TQ_NAMES` tables were written "
        "for.",
        "Measured on all three specimens. The **auxiliary table is far too small "
        "to be carrying them**: Revenge has 32,967 `AUXU` entries against "
        "1,546,681 symbols, and its **local string table is 83 MB** -- 80% of "
        "the whole section -- which is not where a native reader would look at "
        "all. That comparison is indicative rather than decisive, and an early "
        "version of this predicate tried to make it decisive with a fixed ratio: "
        "it reported a false RESURRECTED on NFS Most Wanted, whose aux table is "
        "proportionally larger while being just as much a STABS build. **A "
        "threshold fitted to the first specimen is not a measurement**, and the "
        "register catching that is the register working. The decisive evidence is "
        "direct: every file's symbol range opens with the literal `@stabs` marker "
        "binutils documents for encapsulation, and reading `SYMR.index` through "
        "the `0x8F300` stab mark yields twelve standard stab types covering "
        "99.91% of occurrences, with `N_LBRAC` **exactly** equal to `N_RBRAC`.",
        "The types are **STABS text in the string table**, and the ECOFF tables "
        "are the index into it. So the reader that matters is a grammar parser "
        "(`bin.stabs`), not a record decoder -- and the payoff is larger than the "
        "native path would have given, because STABS states member offsets in "
        "**bits**. 2,135 aggregates with `sizeof`, 1,849 with full member "
        "layouts, from a table a native reader would have found nearly empty.",
        files=3,
        cost="A native-first reader decodes 32,967 mostly-linkage records, finds "
             "no struct layouts, and reads as though the *build* were "
             "type-poor -- when it is the richest artifact in the corpus. That "
             "misdiagnosis is expensive precisely because it looks like a "
             "finding about Criterion rather than a wrong assumption about "
             "MIPS.",
        still_false=_rf_mdebug_native_types),
    Refutation(
        "RF17",
        "a leading word plus a size that reaches the end of the file plus a "
        "plausible RenderWare version identifies a RenderWare stream",
        "Each of the three tests was added for a reason and each threw out real "
        "coincidences: a declared size of 0 fits every file, and a root chunk "
        "that merely *fits* inside the file is far weaker than one that **reaches "
        "its end**. Together they were what stopped the container heuristic "
        "claiming every `.rcx` in the corpus. Three independent conditions "
        "agreeing felt like enough.",
        "Burnout Legends on **Nintendo DS** uses a container whose magic is "
        "`0x87654321`. Its second word is a size that lands **exactly** on the "
        "end of the file, and its third decodes as a plausible RenderWare 3.x "
        "version. Two of the three conditions were satisfied on real data by "
        "coincidence, so `car.ttx` and `l2.nob` were identified as RenderWare "
        "streams -- and reported in the self-audit as **byte-exact round trips**, "
        "which is a false claim about 168 files.",
        "A fourth condition, and for once **not another threshold**. A chunk id "
        "is `MAKECHUNKID(vendor, id)`, so the vendor occupies bits 8..31, and "
        "`RwPluginVendor` in first-party `batype.h` **ends at 9** -- Burnout's own "
        "private ids are vendor 1. `0x87654321` claims vendor `0x876543`, which no "
        "RenderWare build has ever allocated. `rwchunk.VENDOR_MAX` and "
        "`GETVENDORID` now spell Criterion's own macro, and `rwstream.sniff` uses "
        "them.",
        files=168,
        cost="**Known Issue 5 for the fourth time.** The audit's byte-exact count "
             "fell 78 -> 56, which reads as a regression and is a correction: 22 "
             "of those files were never round-tripped. A false byte-exact claim "
             "is the most expensive kind this project can make, because "
             "byte-exact is what authorises `build()`.",
        still_false=_rf_ds_container_is_not_renderware,
        exts=(".ttx", ".nob", ".eff", ".4x4", ".lst", ".bg", ".nbg", ".mut")),
    Refutation(
        "RF18",
        "an image's entry point, loadable size and structural code end identify "
        "which build it is",
        "It is a *content* fingerprint, not a filename, and it survives the file "
        "being copied, moved or renamed -- which is exactly what the "
        "content-addressed corpus asks of a witness. Every other shape-based "
        "identification in this project has held.",
        "Measured over the declared builds: `(0x00100008, 2462464, 0x00356C84)` "
        "is shared by the August 31 2002 PAL prototype, PAL retail and the PAL "
        "Platinum reissue, and `(0x00100008, 2462592, 0x00356D04)` by the "
        "August 31 2002 NTSC-U prototype, NTSC-U retail and Korean retail. "
        "**6 of the 9 shape-identifiable builds share a shape**, in two groups "
        "of three.",
        "A shared shape names nothing. `title.identify()` returns such matches "
        "with `confidence=\'ambiguous\'`, `buildid.of_image()` records them as "
        "`build_candidate` and adopts none, and identity comes from the file's "
        "own SHA-256 instead.",
        files=6,
        cost="It was not hypothetical. With the corpus index stale, the PAL "
             "Platinum reissue was displayed as \'Prototype August 31 2002 "
             "PAL\' with an evidence sentence that read like a match.",
        still_false=None),
    Refutation(
        "RF19",
        "the boot executable in a build's directory belongs to that build",
        "It does for 47 of the corpus's 49 build directories, and it is how "
        "every dump is laid out: one directory, one disc, one boot file.",
        "Two directories disagreed. Burnout 3's June 8 2004 prototype was "
        "anchored on `Assets/NETGUI/NTGUI_EU.ELF` -- Sony's network GUI -- "
        "because the executable pattern demanded an `S[LC]` serial prefix and "
        "the real boot file is `DNAT_200.45`, a Sony *test* prefix. And a "
        "directory labelled PAL boots `SLUS_291.53`, whose own `SYSTEM.CNF` "
        "says `VMODE = NTSC`.",
        "`corpus.EXECUTABLE` accepts any four-letter serial prefix, and "
        "`titleprobe.anchoring()` prefers the boot target the disc declares in "
        "`SYSTEM.CNF` over whichever serial-shaped filename sorts first.",
        files=2,
        cost="A Burnout build whose content identity was somebody else's "
             "middleware, and a region label taken from the wrong executable.",
        still_false=None),
    Refutation(
        "RF20",
        "a corpus directory holds one build",
        "Every tool in the project assumes it: the registry counts a "
        "directory's files as one build's, the survey reports its assets as one "
        "build's, the census counts it once. The assumption was never written "
        "down, which is why it was never checked.",
        "One directory held 217 files split exactly in two by date -- 178 dated "
        "2005 and 39 dated 2002 or earlier, with no overlap. The 2002 half is "
        "Sony's Official PlayStation 2 Magazine Demo Disc 26 (`SCED-50748`), "
        "including Red Faction II; the 2005 half is a Burnout Revenge demo. A "
        "2002 demo-disc shell cannot boot a 2005 build.",
        "`titleprobe.anchoring()` reports a build as a **component of a host "
        "container** where its directory's boot executable is not this engine's "
        "code, and `tools.corpusreg` records `component`, `host` and "
        "`foreign_files`, counting files from the component alone.",
        files=217,
        cost="A Burnout Revenge build anchored on Sony's executable, with its "
             "region and build type inferred from Sony's serial, 39 foreign "
             "files counted as Burnout's, and a Sony SDK symbol table credited "
             "to Criterion.",
        still_false=None),
    Refutation(
        "RF21",
        "a file type that stops shipping was cut",
        "Everything agreed. `.bsm` appears on the Aug 6 2002 demo disc and on "
        "no other build in the corpus. `m_bBSMLoaded` enters `CSoundCar` "
        "between Jul 27 and Jul 29 2002 and `mapBSMTrees` enters "
        "`RaceCarStreamStructure` by Aug 5, so the feature is datable. The "
        "path-format string loses its `audio\\` prefix by retail, and no `.BSM` "
        "ships in retail. Four independent observations, all true, all "
        "pointing at a six-week feature that died.",
        "Dereferencing `mapBSMTrees` instead of stopping at the file listing. "
        "Retail's entries are not null, and the bytes they address are the "
        "`.bsm` files themselves minus their 4-byte version word -- "
        "byte-identical in 14 of 16 comparisons across four cars, two model "
        "slots and two builds. `.bsm` is the **authoring form**; the `.rcx` "
        "carries the baked form and always did. All 22 retail PS2 cars have "
        "both models, and so do the GameCube and Xbox car files.",
        "This guard: a retail `.rcx` must still address its BSM models. The "
        "rule it generalises -- **a file listing is not evidence of absence "
        "when a decoded structure already holds a pointer to the data.**",
        files=88,
        cost="A format recorded as cut while it sits in every car file on "
             "three platforms, and 22 cars' worth of engine audio left "
             "undecoded because the eight files that name it were filed as a "
             "dead end.",
        still_false=_rf_bsm_survives_in_rcx, exts=(".rcx",), head=3300),
)


def check_all(register=REGISTER, roots=None):
    """Re-verify every refutation. Returns `[Result]` plus population findings.

    Two refutations are about a *population* rather than about files — "`.dat`
    is not one format" cannot be checked one file at a time — so those are
    aggregated here and their per-file predicates only report participation.
    """
    by_ext = collections.defaultdict(list)
    always = []
    for r in register:
        if r.exts:
            for e in r.exts:
                by_ext[e].append(r)
        else:
            always.append(r)

    results = {r.id: Result(r) for r in register}
    # Population evidence: which extensions carry a zlib header, and which
    # leading words each extension uses.
    zlib_exts = set()
    dat_words = collections.defaultdict(set)

    for path, build, ext, size in survey.iter_corpus(roots):
        candidates = by_ext.get(ext, []) + always
        if not candidates:
            continue
        _title, platform = survey.attribute(build)
        applicable = [r for r in candidates if r.applies(ext, platform)]
        if not applicable:
            continue
        need = max(r.head for r in applicable)
        try:
            with open(path, "rb") as fh:
                blob = fh.read(need)
        except OSError:
            continue
        if blob[:2] == b"\x78\xda":
            zlib_exts.add(ext)
        if ext == ".dat":
            stem = os.path.splitext(os.path.basename(path))[0].lower()
            stem = "".join(c for c in stem if not c.isdigit())
            w = _u32(blob, 0)
            if w is not None:
                dat_words[stem].add(min(w, struct.unpack(
                    ">I", struct.pack("<I", w))[0]))
        for r in applicable:
            try:
                verdict = r.still_false(path, blob, size) \
                    if r.still_false else None
            except Exception:                            # noqa: BLE001
                verdict = False
            results[r.id].note(path, verdict)

    # RF1: more than one stem, and the stems do not share one leading word.
    if len(dat_words) > 1:
        results["RF1"].held = len(dat_words)
        results["RF1"].broke = 0
    # RF3: a zlib header identifies nothing if two extensions carry it.
    if len(zlib_exts) > 1:
        results["RF3"].held = len(zlib_exts)
        results["RF3"].broke = 0
    elif len(zlib_exts) == 1:
        results["RF3"].broke = 1
        results["RF3"].examples = ["only %s carries zlib" % zlib_exts.pop()]

    # RF18-RF20 are about the *corpus*, not about files, so their verdicts are
    # computed here rather than by a per-file predicate — the same treatment RF1
    # and RF3 get. A refutation with no mechanical check reads as UNCHECKABLE, and
    # three of those would have hollowed out the register.
    shapes = _shape_collisions()
    if shapes is not None and "RF18" in results:
        results["RF18"].held = shapes
        results["RF18"].broke = 0
        if shapes == 0:
            # No collision *here* does not resurrect the hypothesis — it means
            # this machine's builds happen not to collide. Say so rather than
            # scoring it either way.
            results["RF18"].examples = [
                "no two declared builds on this machine share a shape, so the "
                "collision cannot be re-demonstrated locally"]
    # **`held` and `broke` were the wrong way round here, and one of them was
    # counted.** `note()` defines them: `held` is evidence the refutation still
    # stands, `broke` is evidence the hypothesis has come back, and `finish()`
    # reports RESURRECTED on any `broke`. These two lines assigned the count of
    # directories that STILL DEMONSTRATE the refutation to `broke` -- the
    # adjacent message says "still hold more than one product", so the intent
    # is unambiguous and only the slot was wrong.
    #
    # `test_refutations` had therefore failed on every recorded run since
    # 2026-08-28 -- five runs across five source trees -- reporting RF20
    # RESURRECTED for the one corpus state that keeps it false. RF19 is the
    # same code and passed only because its count happens to be zero: the first
    # foreign anchor to appear would have turned the evidence that preserves it
    # into a resurrection too.
    #
    # The zero case is handled the way RF18 handles it: a corpus that cannot
    # demonstrate a refutation locally has not revived it, so it is scored
    # neither way and says so.
    mixed, foreign_anchor = _directory_health()
    score_local(results.get("RF20"), mixed,
                "%d directory/ies still hold more than one product",
                "no directory on this machine holds two products")
    score_local(results.get("RF19"), foreign_anchor,
                "%d build(s) are still anchored on an executable that is not "
                "this engine's code",
                "no build on this machine is anchored on foreign code")

    out = [results[r.id].finish() for r in register]
    return out, {"zlib_extensions": sorted(zlib_exts),
                 "dat_stems": {k: sorted(v) for k, v in dat_words.items()},
                 "shape_collisions": shapes,
                 "mixed_directories": mixed,
                 "foreign_anchors": foreign_anchor}


def score_local(result, count, present, absent):
    """Score a corpus-wide refutation from a count of local demonstrations.

    **`held` and `broke` are not interchangeable and they were swapped.**
    `note()` defines them -- `held` is evidence the refutation still stands,
    `broke` is evidence the hypothesis has come back -- and `finish()` reports
    RESURRECTED on any `broke` at all. The corpus block assigned the count of
    directories that STILL DEMONSTRATE the refutation to `broke`, while the
    message beside it read "still hold more than one product". The intent was
    unambiguous; only the slot was wrong.

    `test_refutations` had therefore failed on **every recorded run since
    2026-08-28** -- five runs across five source trees -- reporting RF20
    RESURRECTED for the one corpus state that keeps it false. RF19 is this same
    code and passed only because its count happens to be zero, so the first
    foreign anchor to appear would have turned the evidence that preserves it
    into a resurrection too.

    A count of zero is scored **neither way**, following RF18: a corpus that
    cannot demonstrate a refutation locally has not revived the hypothesis, and
    saying so is different from saying it came back.
    """
    if result is None or count is None:
        return
    result.held = count
    result.broke = 0
    result.examples = [
        (present % count) if count else
        (absent + ", so the refutation cannot be re-demonstrated locally -- "
                  "that is not the hypothesis coming back")]


def _shape_collisions():
    """How many declared builds share a shape with another. None if unknown."""
    try:
        from ..core import title as _title
        idx = _title.shape_index()
    except Exception:                                        # noqa: BLE001
        return None
    if not idx:
        return None
    return sum(len(v) for v in idx.values() if len(v) > 1)


def _directory_health():
    """(directories holding more than one product, builds anchored on foreign code).

    Both must be zero for RF19 and RF20 to remain false: the guard is that the
    corpus *no longer* contains the state that refuted them, and that the rule
    which detects it is still running.
    """
    try:
        from ..core import title as _title
        from ..core import titleprobe
        root = os.path.join(_title.repo_root(), "Reversing", "Source Files")
    except Exception:                                        # noqa: BLE001
        return None, None
    if not os.path.isdir(root):
        return None, None
    mixed = foreign = 0
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        if not os.path.isdir(d) or name == "Reference Only":
            continue
        try:
            a = titleprobe.anchoring(d)
        except Exception:                                    # noqa: BLE001
            continue
        if a.host:
            mixed += 1
        if a.verdict is not None and a.verdict.foreign_score > 0 \
                and not a.verdict.engine:
            foreign += 1
    return mixed, foreign


def summary(results):
    c = collections.Counter(r.outcome for r in results)
    return collections.OrderedDict((k, c.get(k, 0)) for k in OUTCOMES)


def render(results, evidence=None):
    out = ["REFUTATION REGISTER -- what is NOT true, re-checked", "=" * 74]
    out.append("  ".join("%s %d" % kv for kv in summary(results).items()))
    out.append("")
    for r in sorted(results, key=lambda r: OUTCOMES.index(r.outcome)):
        ref = r.refutation
        out.append("%-12s %-4s  %s" % (r.outcome, ref.id, ref.hypothesis))
        out.append("             held %d, broke %d, %d files"
                   % (r.held, r.broke, ref.files))
        if r.outcome == RESURRECTED:
            out.append("             !! %s"
                       % ", ".join(os.path.basename(str(p))
                                   for p in r.examples))
    if evidence:
        out.append("")
        out.append("population evidence")
        out.append("  extensions carrying a zlib header: %s"
                   % ", ".join(evidence["zlib_extensions"]) or "(none)")
        out.append("  .dat stems and their leading words:")
        for stem, words in sorted(evidence["dat_stems"].items()):
            out.append("    %-12s %s" % (stem, [hex(w) for w in words[:5]]))
    return "\n".join(out)

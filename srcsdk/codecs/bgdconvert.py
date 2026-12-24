"""`B2Starts2` → `B2 Start Info version 3` — a converting `.bgd` writer.

`BgdCodec.build()` is a *substituting* writer: it re-emits a file in its own
generation through the span ledger. This module is the other thing — it emits a
file in a **different** generation, which the ledger cannot do because the layout
itself moves.

Authority for every field: `Reversing/Documentation/BGD_WRITER_FIELD_CENSUS.md`.
Nothing here re-interprets a field the census already classified. The census's
four classes appear directly in the code:

  copied    -- taken byte-for-byte from the source model
  derived   -- recomputed (only `mnGameDataHeaderSize`)
  constant  -- a value proven against the shipped corpus (the pads, and w = 0)
  refused   -- `Unconvertible`, naming the missing dependency

WHAT IS NOT HERE, DELIBERATELY
------------------------------
No corner solver. A source whose header has fewer than four traffic-tail pairs
carries no `CornerData` and none can be recovered from what remains — the
missing dependency is Criterion's corner analysis, not a field that moved. Such a
source is **refused**. It is never given `count = 0`: zero corners occurs in 0 of
2,363 shipped files that have the pair, so a zero-corner track is outside
everything the engine has been observed to load.

THE BANNERS ARE READ, NOT HARDCODED
-----------------------------------
The two banner strings differ per build — Jul 27/29 say `B2 Game Data version
7`, Aug 5 and the three demos say `8`, and everything later says `9`. Emitting
the wrong one reproduces the `CSTL5_01.BGD` hang, where the loader rejects a file
whose banner the executable does not contain. So a `TargetProfile` is read from
the destination build, and `convert()` will not run without one. The banner is a
**fifth** provenance class beside the census's four — a *profile input* — and
`profile_from_build` states the denominator it read and names any file that
disagreed rather than resolving the disagreement silently.

HOW TO REACH IT
---------------
Not directly. `BgdCodec.conversions()` declares this conversion as a
`codecs.base.Conversion`, and both surfaces go through that — the Explorer's
**Convert...** button and `python -m srcsdk.tools.bgdconvert`. There is one
writer and one refusal boundary underneath both, and a test asserts the two
surfaces emit identical bytes.
"""

import os
import struct

from ..core import title as title_mod
from . import bgd

__all__ = ["Unconvertible", "TargetProfile", "profile_from_blob",
           "profile_from_build", "profile_for_destination", "reference_files",
           "convertible", "convert"]

#: The destination generation, taken from the reader's own table so the two
#: cannot drift. Every offset below comes from this record, never from a literal.
TARGET = next(g for g in bgd.GENERATIONS
              if g.name == "B2 Start Info version 3")

#: `CornerData` is the 4th traffic-tail pair. A source needs all four.
REQUIRED_TAIL_PAIRS = 4

#: **The destination engine's strides, which are what the output must declare
#: and be laid out at.** Not the source's — carrying those was the T437 bug:
#: the emitted file wore a `B2 Game Data version 9` banner over a payload laid
#: out at `B2Starts2` strides, and retail's `CGameData::Reset` walked 1,996
#: bytes off the end of a 745,420-byte file. `bgd.ENGINE_SIZEOF` is read out of
#: that function's shift immediates and every one of the 1,858 shipped version-9
#: files in the corpus declares exactly it.
TARGET_SIZEOF = bgd.ENGINE_SIZEOF


def _racing_segment_data_4_to_8(rec):
    """`B2Starts2`/version-7 `RacingSegmentData` (4 B) → version-9 (8 B).

    Declared by each build's own DWARF, so this is transcription and not a
    guess about which bytes are which:

        Jul 27 (4 B)                    Aug 5 / version 9 (8 B)
        +0 mxIndicate8         u8       +0 mxIndicate8          u8
        +1 muSector8           u8       +1 muSector8            u8
        +2 muWeatherIntensity8 u8       +2 mauWeatherIntensity8 u8[6]
        +3 mnPad8              s8       --

    The field **widened from a scalar to an array**, and `mnPad8` went away. So
    the source carries every value the target needs except five of the six
    weather slots, and what to put in them is a **decision, not a derivation**
    -- the one such decision in this whole converter.

    Measured over the 153,630 version-9 records retail ships: 120,111 have all
    six bytes equal and 33,519 do not, and the varying ones are `[v]*k +
    [0]*(6-k)` -- a prefix. Replicating the source's single value is the `k=6`
    member of that family and preserves what the old field meant, which was an
    intensity for the whole segment. `[v, 0, 0, 0, 0, 0]` is the `k=1` member
    and is equally consistent with the corpus. **Nothing measured here decides
    between them**, because nothing has established what indexes the array;
    that is `Q37`. The choice is named rather than buried so it can be changed
    in one place when something does.
    """
    return bytes((rec[0], rec[1])) + bytes([rec[2]]) * 6


#: `(type, source stride, target stride) -> transcoder`. A divergence with no
#: entry here and a non-zero count is **refused**: re-declaring a stride the
#: payload is not actually laid out at makes the file worse, not better.
RELAYOUT = {
    ("RacingSegmentData", 4, 8): _racing_segment_data_4_to_8,
}


class Unconvertible(Exception):
    """A source this writer refuses. Carries the dependency that is missing."""

    def __init__(self, reason, missing_dependency=None, path=None):
        super(Unconvertible, self).__init__(reason)
        self.reason = reason
        self.missing_dependency = missing_dependency
        self.path = path


class TargetProfile(object):
    """The two banner strings the destination build expects.

    Read from that build's own version-3 files. There is no default: a wrong
    banner is the one failure mode that produces a file which parses, validates,
    round-trips, and then hangs the renderer.
    """

    __slots__ = ("start_banner", "header_banner", "source", "agreement",
                 "dissent")

    def __init__(self, start_banner, header_banner, source=None,
                 agreement=(), dissent=()):
        if not start_banner.startswith(bgd.START_BANNER.decode()):
            raise ValueError("start banner %r is not a %s banner"
                             % (start_banner, bgd.START_BANNER.decode()))
        if not header_banner.startswith(bgd.GAMEDATA_BANNER.decode()):
            raise ValueError("header banner %r is not a %s banner"
                             % (header_banner, bgd.GAMEDATA_BANNER.decode()))
        self.start_banner = start_banner
        self.header_banner = header_banner
        self.source = source
        #: `(files agreeing, files read)` — the denominator travels with the
        #: claim, because "the build says version 9" means something different
        #: at 162 of 163 than at 2 of 3.
        self.agreement = tuple(agreement) if agreement else (0, 0)
        #: Every banner pair a minority of the build's files carry, with its
        #: count and one example. **Never silently discarded**: a build with a
        #: dissenting file is a fact a modder should be told, and the whole
        #: reason this field exists is that five shipped builds have one.
        self.dissent = tuple(dissent)

    def sentence(self):
        """One line, with the denominator and any dissent named."""
        got, total = self.agreement
        s = "%s / %s" % (self.start_banner, self.header_banner)
        if total:
            s += "  (%d of %d files in the build)" % (got, total)
        for banners, count, example in self.dissent:
            s += ("; %d file(s) disagree and say %s -- e.g. %s"
                  % (count, " / ".join(banners), example))
        return s

    def __repr__(self):
        return "TargetProfile(%r, %r)" % (self.start_banner,
                                          self.header_banner)


def profile_from_blob(blob, source=None):
    """Read a profile out of one shipped version-3 file."""
    t = bgd.BgdCodec().parse(blob)
    if t.generation.name != TARGET.name:
        raise ValueError("reference file is %s, not %s"
                         % (t.generation.name, TARGET.name))
    return TargetProfile(t.start_version, t.gamedata_version, source)


def profile_from_build(paths):
    """Read a profile from a build. Refuses when the build cannot state one.

    **The rule is a strict majority, and the reason is measured.** The first
    version demanded unanimity, which is the right instinct and the wrong
    threshold: five shipped builds — PS2 retail NTSC-U, PAL (both), Korea, and
    the Aug 31 PAL prototype — carry **162 files saying `B2 Game Data version
    9` and exactly one saying `version 7`**, and that one is `APTS6_02.BGD` in
    every case. It is a July-era asset shipped unchanged into a later tree; the
    same file is independently the only one in the corpus that exists in both a
    3-component and a 4-component grid form (`BGD_GRID_SLOT_FORENSICS.md`), so
    two unrelated measurements agree it is stale. Refusing on it made
    conversion impossible for every retail PS2 build on the strength of one
    leftover, which is the instrument mis-measuring rather than the build being
    ambiguous.

    A strict majority is a property rather than a tuned percentage: *more files
    in this build say X than say everything else combined*. Measured over the
    whole corpus, every build is either unanimous or 162-to-1, so nothing here
    sits near the boundary — and a build that genuinely held two populations
    would still be refused, which is the case the unanimity rule was protecting.

    **The minority is reported, never dropped** (`TargetProfile.dissent`). The
    banner sub-version belongs to the build, and a build with a dissenting file
    is something a modder should be told about rather than something the writer
    quietly resolves.
    """
    seen = {}
    for p in paths:
        with open(p, "rb") as fh:
            head = fh.read(4096)
        if head[:len(bgd.START_BANNER)] != bgd.START_BANNER:
            continue
        sv = head[:32].split(b"\0")[0].decode("ascii", "replace")
        gv = head[TARGET.start_size:TARGET.start_size + 32].split(b"\0")[0] \
            .decode("ascii", "replace")
        seen.setdefault((sv, gv), []).append(p)
    if not seen:
        raise Unconvertible(
            "no version-3 .bgd found in the destination build, so its banner "
            "strings are unknown",
            missing_dependency="a reference version-3 file from the target build")
    total = sum(len(v) for v in seen.values())
    (sv, gv), where = max(seen.items(), key=lambda kv: len(kv[1]))
    if len(where) * 2 <= total:
        raise Unconvertible(
            "the destination build's version-3 files disagree about their "
            "banners with no majority (%s); a single profile would be a guess"
            % ", ".join("%r x%d" % (k, len(v)) for k, v in seen.items()))
    dissent = tuple((k, len(v), os.path.basename(sorted(v)[0]))
                    for k, v in sorted(seen.items())
                    if k != (sv, gv))
    return TargetProfile(sv, gv, sorted(where)[0],
                         agreement=(len(where), total), dissent=dissent)


def reference_files(root):
    """Every `.bgd` under `root`, which is what a profile is read from."""
    out = []
    for dirpath, _dirs, names in os.walk(root):
        for n in names:
            if n.lower().endswith(".bgd"):
                out.append(os.path.join(dirpath, n))
    return out


def profile_for_destination(source_path, build_root=None):
    """The profile of the build a file sits in, or `Unconvertible` saying why.

    **The destination build is the unit, not the folder and not the corpus.**
    A banner sub-version belongs to a build — the July 27 prototype says
    `B2 Game Data version 7` where another build says 9 — so the reference
    files are the ones that build ships, exactly as `core.title.build_root_of`
    defines a build for every other cross-file question here.

    Refusing is the whole point of this function existing. A file outside the
    corpus has no build to read, and there is no default banner to fall back on:
    guessing one reproduces the `CSTL5_01.BGD` failure, where a file parses,
    validates, round-trips and then hangs the renderer because the executable
    does not contain its banner string.
    """
    root = build_root or title_mod.build_root_of(source_path)
    if not root:
        raise Unconvertible(
            "cannot tell which build %s belongs to, so its banner strings are "
            "unknown; name a reference build explicitly"
            % (os.path.basename(source_path) if source_path else "this file"),
            missing_dependency="a reference version-3 .bgd from the build this "
                               "file is destined for",
            path=source_path)
    return profile_from_build(reference_files(root))


def convertible(t):
    """Why this source cannot be converted, or None. Never raises."""
    gen = t.generation
    if gen.name == TARGET.name:
        return "already %s" % TARGET.name
    if not gen.start_size:
        return ("%s has no start block at all (start_size 0), so it carries "
                "no grid to convert" % gen.name)
    if gen.start_pos is None or gen.start_dir is None:
        return "%s declares no grid arrays" % gen.name
    pairs = bgd._tail_pairs(gen, t.header_size)
    if pairs < REQUIRED_TAIL_PAIRS:
        return ("%s declares a %d-byte header holding %d traffic-tail pair(s); "
                "%s requires %d, and the missing pair is Corners"
                % (gen.name, t.header_size, pairs, TARGET.name,
                   REQUIRED_TAIL_PAIRS))
    for d in unrelayoutable(t):
        return ("%s declares sizeof(%s) = %d where the destination engine "
                "walks %d, and its %d record(s) would displace every later "
                "table by %+d bytes; no re-layout is registered for that "
                "widening" % (gen.name, d.type, d.declared, d.required,
                              d.count, d.shift))
    return None


def unrelayoutable(t):
    """Divergences that would shift the engine's walk and cannot be repaired.

    A divergence whose block is **empty** shifts nothing and needs no rule --
    which is not a technicality: retail's own `APTS6_02.BGD` is the one
    shipped NTSC-U file whose vector diverges, and every other version-7 file
    in the corpus diverges too, so a rule keyed on the vector rather than on
    the shift would refuse a quarter of the corpus for a difference that in
    most files has no consequence.
    """
    return tuple(d for d in bgd.stride_divergences(t, TARGET_SIZEOF)
                 if d.shift and (d.type, d.declared, d.required) not in RELAYOUT)


def _relaid_payload(t):
    """The source's blocks, re-emitted at the destination engine's strides.

    Walks `t.blocks` — the codec's own ledger — rather than re-deriving a
    layout, so the writer cannot disagree with the reader that validated it.
    A block with no re-layout rule is **copied verbatim**, which is every block
    on a file whose vector already matches.

    The ledger is made to police the rebuild: a block that does not begin where
    the previous one ended is a gap or an overlap, and carrying on would emit a
    file whose payload silently omits or repeats bytes. That is a refusal, not
    something to repair.
    """
    out = bytearray()
    at = t.data_start
    for block in t.blocks:
        if block.offset != at:
            raise Unconvertible(
                "the block ledger does not tile: %s begins at %d and the "
                "previous block ended at %d" % (block.name, block.offset, at))
        src = t.blob[block.offset:block.offset + block.size]
        if len(src) != block.size:
            raise Unconvertible(
                "%s claims %d bytes at %d and the file holds %d"
                % (block.name, block.size, block.offset, len(src)))
        at = block.offset + block.size
        rule = RELAYOUT.get((block.record, block.stride,
                             TARGET_SIZEOF.get(block.record)))
        if rule is None:
            out += src                                           # copied
            continue
        for i in range(block.count):                             # re-laid
            out += rule(src[i * block.stride:(i + 1) * block.stride])
    # Anything past the last block is carried. The corpus has none — every
    # file's blocks tile to `mnChunkSize` exactly — but dropping a remainder
    # silently is how a file loses bytes nobody modeled.
    out += t.blob[at:]
    return bytes(out)


def _fixed(text, width):
    raw = text.encode("ascii") if isinstance(text, str) else text
    if len(raw) >= width:
        raise ValueError("%r does not fit in %d bytes" % (text, width))
    return raw + b"\0" * (width - len(raw))


def convert(t, profile, source_path=None):
    """Emit `t` as version-3 bytes. Raises `Unconvertible` rather than guessing.

    `t` is a model from `BgdCodec.parse`. The block payload is carried verbatim
    from the source blob — this writer never re-encodes a record's interior.
    """
    if not isinstance(profile, TargetProfile):
        raise TypeError("convert() needs a TargetProfile read from the "
                        "destination build; there is no safe default")
    why = convertible(t)
    if why is not None:
        raise Unconvertible(
            why,
            missing_dependency=(
                "Criterion's corner analysis (the authoring stage that produced "
                "CornerData from the AI lane network) -- it is absent from the "
                "source file and is not derivable from what remains"
                if "Corners" in why else None),
            path=source_path)

    e = t.endian
    gen = t.generation
    blob = t.blob

    # ---- StartData: 176 bytes -------------------------------------------
    start = bytearray(TARGET.start_size)
    start[0:TARGET.start_pos] = _fixed(profile.start_banner, TARGET.start_pos)
    for i, v in enumerate(t.start_positions):           # copied + constant w
        struct.pack_into(e + "4f", start, TARGET.start_pos + i * 16,
                         v[0], v[1], v[2], 0.0)
    for i, v in enumerate(t.start_directions):
        struct.pack_into(e + "4f", start, TARGET.start_dir + i * 16,
                         v[0], v[1], v[2], 0.0)
    # derived: the target generation states its own header size
    struct.pack_into(e + "i", start, TARGET.declares_header_size,
                     TARGET.header_size)
    # constant: everything after it is zero, and `bytearray` already is

    # ---- the payload, at the destination engine's strides ----------------
    # This must happen before the header, because `mnChunkSize` is derived
    # from its length and a re-laid block changes it.
    payload = _relaid_payload(t)                                 # re-laid

    # ---- GameDataHeader: 176 bytes --------------------------------------
    head = bytearray(TARGET.header_size)
    head[0:TARGET.sizes] = _fixed(profile.header_banner, TARGET.sizes)
    # derived from the destination, NOT copied from the source: the banner
    # three bytes earlier is a promise about record layout, and declaring the
    # source's strides under it is the promise being broken (T437).
    struct.pack_into(e + "13i", head, TARGET.sizes,
                     *[TARGET_SIZEOF[k] for k in bgd.SIZED])     # derived
    struct.pack_into(e + "13i", head, TARGET.counts,
                     *[t.counts[k] for k in bgd.COUNTS])         # copied
    # derived: mnChunkSize is the BLOCK total and excludes the header, so
    # growing the header does not change it — but re-laying a block does.
    struct.pack_into(e + "i", head, TARGET.chunk, len(payload))  # derived
    tail = []
    for count_key, size_key in bgd.TRAFFIC_TAIL[:REQUIRED_TAIL_PAIRS]:
        tail += [t.tail_counts[count_key], TARGET_SIZEOF[size_key]]
    struct.pack_into(e + "8i", head, TARGET.chunk + 4, *tail)    # count copied
    # constant: the 4 bytes after the 4th pair are zero on 1400/1400 files

    out = bytes(start) + bytes(head) + payload

    _assert_shape(t, out, e, payload)
    return out


def _assert_shape(t, out, e, payload):
    """Invariants checked on the EMITTED bytes, not on the intent."""
    expect = TARGET.start_size + TARGET.header_size + len(payload)
    if len(out) != expect:
        raise Unconvertible("emitted %d bytes, expected %d" % (len(out), expect))
    # The size the source's own strides would have produced, so a re-layout
    # that silently did nothing cannot pass as one that was not needed.
    shift = bgd.stride_shift(t, TARGET_SIZEOF)
    carried = len(t.blob) - t.data_start
    if len(payload) != carried + shift:
        raise Unconvertible(
            "payload is %d bytes; the source carries %d and the declared "
            "re-layout accounts for %+d" % (len(payload), carried, shift))
    data_start = TARGET.start_size + TARGET.header_size
    chunk, = struct.unpack_from(e + "i", out,
                                TARGET.start_size + TARGET.chunk)
    if chunk != len(out) - data_start:
        raise Unconvertible(
            "mnChunkSize %d does not equal the emitted block total %d"
            % (chunk, len(out) - data_start))
    if out[TARGET.start_size + TARGET.chunk + 4 + 32:
            TARGET.start_size + TARGET.header_size] != b"\0" * 4:
        raise Unconvertible("header pad after the traffic tail is not zero")
    # **The one check that would have caught T437.** Re-read the emitted bytes
    # with no knowledge of what produced them and ask the question the console
    # asks: does this file's declared layout cost the engine's walk zero
    # displacement? Everything above is satisfied by a wrong stride — the
    # file that hung the EE passed a size check and a `mnChunkSize` check,
    # because it was internally consistent and externally wrong.
    if not bgd.loads_in_engine(out, TARGET_SIZEOF):
        try:
            back = bgd.BgdCodec().parse(out)
        except bgd.BinaryError as exc:
            raise Unconvertible("the emitted file does not parse: %s" % exc)
        raise Unconvertible(
            "the emitted file would displace the engine's walk by %+d bytes: %s"
            % (bgd.stride_shift(back, TARGET_SIZEOF),
               ", ".join("%s declared %d, engine walks %d, %d record(s)"
                         % (d.type, d.declared, d.required, d.count)
                         for d in bgd.stride_divergences(back, TARGET_SIZEOF)
                         if d.shift)))

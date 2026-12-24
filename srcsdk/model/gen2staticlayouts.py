"""
srcsdk.model.gen2staticlayouts — the `CB4StaticTrackData` layouts no symbol
witness covers: PSP (Legends v39, Dominator v48) and Xbox 360 (Revenge v60).

`model.gen2track.Track._layout` knows 96 (Revenge v50) and 104 (Dominator v62)
from Criterion's own symbols and 100 (v52) solved against the seek table. This
module adds three more, **solved the same way and by the same two laws** —
`count == mn16HullCount` and every record addressing streaming units that exist
— and keyed by `(header size, version)`, because a header size alone is not an
identity: Legends' `pveh/vlist.bin` (version 7) also states 136 at +24.

What each layout is, measured 2026-10-23 over every held file (*observed*
unless labeled):

**Xbox 360, v60, 136 bytes, big-endian (zlib-wrapped on disc).** The first
+52 bytes are the PS2 fields. The tail moved: `mpKDTree` +104,
`mn16HullCount` +108, `mpaStreamSeekOffsets1P` +112, `...2P` +116.
On **259 of 259** files the hull count read there addresses a 1P table whose
record 0 starts at 0, whose records obey `lod == high + highSize`, whose units
all end inside the sibling `streamed.dat` and whose last unit ends exactly at
its end; the 2P table follows the 1P table exactly. `mpKDTree` reads as a
`CGtCollisionKDTree` on 70 of 259 and is null on the other 189 — a null tree is
the answer Dominator's `01_V1` also gives (*observed*; why so many Xbox 360
tracks ship no resident tree is *unmeasured*). The words between +52 and +104
(instances, prop types and nine more) are **not assigned** here.

**PSP, Legends v39 (208 bytes) and Dominator v48 (224 bytes), little-endian.**
The first 52 bytes are the PS2 fields, field for field. +52..+163 are zero on
every file (112 bytes; *unmeasured* — present in the file and never written,
which is what a runtime-only block looks like). From +164 the tail resumes:

    Legends v39    +164 mn16NumInstances   +168 mpaInstances
                   +192 a pointer (see below)
                   +196 mn16HullCount      +200 1P   +204 2P
    Dominator v48  +164 mn16NumInstances   +168 mpaInstances
                   +196 0 on 162 of 162    (the word before the hull count)
                   +200 mn16HullCount      +204 1P   +208 2P

The seek table is **not ordered the PS2 way on PSP**. Every record still names
two units whose offsets and sizes are exactly tiles of `streamed.dat` and whose
`mnOriginalHullID` both equal the record's index — but the LOD unit is not the
one after the high-detail unit: Legends stores LOD *first*, and Dominator's LOD
units run in their own order (record 0's LOD is unit 113). So the contiguity
law `lod == high + highSize`, which holds on 7,674 of 7,674 PS2/Xbox records, is
a fact about those platforms and not about this container. What holds on every
platform is weaker and still exact: **the 2 x hulls units tile `[0, end)` with
no gap and no overlap** (`seek_tiling`). The 2P table is zero-filled on PSP.

Legends' `+192` addresses a 48-byte head whose box is zero and whose words are
absolute file offsets; it is not the `CGtCollisionKDTree` shape `gen2collision`
reads, so it is located and **not read** (`kdtree` is None here).
"""

#: `(header size, version)` -> field offsets. `kdtree` None means "located, not
#: read" (PSP) — `codecs.gen2static` reports that rather than scanning.
LAYOUTS = {
    (136, 60): {"platform": "x360", "kdtree": 104, "hulls": 108,
                "seek1p": 112, "seek2p": 116, "contiguous": True},
    (208, 39): {"platform": "psp", "kdtree": None, "kd_located": 192,
                "hulls": 196, "seek1p": 200, "seek2p": 204,
                "instances": (164, 168), "contiguous": False},
    (224, 48): {"platform": "psp", "kdtree": None, "kd_located": None,
                "hulls": 200, "seek1p": 204, "seek2p": 208,
                "instances": (164, 168), "contiguous": False},
}

#: Every `(header, version)` this module or `gen2track` reads, for `sniff`.
#: 96/100/104 are `gen2track`'s own; the version ranges are the corpus's.
KNOWN_PAIRS = {96: range(33, 51), 100: (52,), 104: (62,),
               136: (60,), 208: (39,), 224: (48,)}


def layout(header_size, version):
    """The field offsets for this pair, or None."""
    got = LAYOUTS.get((header_size, version))
    return dict(got) if got is not None else None


def platform(header_size, version):
    got = LAYOUTS.get((header_size, version))
    return got["platform"] if got else None


def contiguity_measured(header_size, version):
    """Does the PS2/Xbox seek law `lod == high + highSize` apply here?

    True for every layout except the PSP two, where it is measured *not* to
    hold (the units are ordered differently; see the module docstring).
    """
    got = LAYOUTS.get((header_size, version))
    return True if got is None else got["contiguous"]


def known_pair(header_size, version):
    allowed = KNOWN_PAIRS.get(header_size)
    return allowed is not None and version in allowed


def seek_tiling(records):
    """`(ok, detail)` — do the records' 2 x n units tile `[0, end)` exactly?

    The law that holds on every platform: each record names a high-detail and
    a LOD unit, and together they cover the streamed file once, with no gap
    and no overlap, whatever order the platform stores them in. A zero-filled
    table (Legends `C5_V1`, whose `streamed.dat` is empty) is reported as such
    rather than as a tiling.
    """
    spans = []
    for r in records:
        spans.append((r.high_offset, r.high_size))
        spans.append((r.lod_offset, r.lod_size))
    if not spans:
        return True, "no records"
    if all(off == 0 and size == 0 for off, size in spans):
        return True, "zero-filled"
    spans.sort()
    end = 0
    for off, size in spans:
        if size <= 0:
            return False, "a unit of size %d at +%d" % (size, off)
        if off != end:
            return False, ("gap" if off > end else "overlap") + \
                " at +%d (expected +%d)" % (off, end)
        end = off + size
    return True, "tiles [0, %d)" % end

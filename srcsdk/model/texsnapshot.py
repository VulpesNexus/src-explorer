"""
srcsdk.model.texsnapshot — a relocated in-memory RwTexDictionary, read as
raster sites (TODO T71).

    snap = texsnapshot.read(blob)                 # FRONTEND/FRONTEND.PS2
    sites = texsnapshot.sites(snap)               # [textureedit.RasterSite]

**What the file is (decoded, `rc23/research/carpictures/CARPICTURES.md`
§1b).** Burnout 2's `FRONTEND/FRONTEND.PS2` (4,198,400 bytes, retail
SLUS-20497) is not a RenderWare stream: it has no chunk tree. It is a
snapshot of a texture dictionary *as it lay in memory*, every pointer still
an address at the place the game loads it. The research walked it with
three prototypes (`fe_probe.py`, `fe_award_peek.py`, `fe_identity.py`) and a
load base typed in by hand; this is the product reader, and it derives the
base from the file.

The layout, as read (decoded; RenderWare 3 field order)
--------------------------------------------------------
* **word 0** is the dictionary's `RwObject` type, 6 (`rwTEXDICTIONARY`);
  **word 2** is the head of `texturesInDict`: the address of the first
  texture's `lInDictionary` link, which is `RwTexture + 8`;
* each `RwTexture` is `{raster*, dict*, next*, prev*, name[32], mask[32],
  filterAddressing, refCount}`, 16-aligned. `dict*` is **0** in the
  snapshot (observed on the first record), so it cannot name the base;
* the ring closes on the dictionary's own list head, **base + 8**: the first
  texture's `prev*` holds it (observed: 0x01128008);
* each `RwRaster` begins `{parent*, cpPixels*, palette*, width, height,
  depth, stride}`, and `cpPixels`/`palette` point straight at the index
  plane and the flat 1,024-byte CLUT `texture.Image.from_ps2` reads.

**The base is solved, not typed.** For a record at file offset `r`, its link
is `head = base + r + 8`, and its `prev*` is `base + 8`; so `base = head - 8
- r` must equal `prev* - 8`. Exactly one 16-aligned `r` satisfies that on the
retail file (base 0x01128000), and the solution is accepted only if the
whole ring then walks back to `base + 8` with every raster inside the file.
A file where that fails is refused by name rather than guessed at.

What it does not claim
----------------------
**Engine acceptance of an edited snapshot is unmeasured.** A same-size
substitution inside a raster's pixel plane or CLUT moves no pointer, so the
relocated addresses stay true; whether the game re-validates anything else
on load is a runtime question (`CARPICTURES.md` §2). The writer is
`textureedit.plan_sites`, the same planner every other container uses.

Stdlib-only. No I/O.
"""
import collections
import struct

from . import texture as _texture
from . import textureedit as _te

#: `rwTEXDICTIONARY`, the RwObject type a dictionary declares in word 0.
TEXDICTIONARY_TYPE = 6
#: Where the list head sits in the dictionary, and where a texture's link
#: sits in its record.
HEAD_OFFSET = 8
LINK_OFFSET = 8
#: A texture record: raster, dict, next, prev, name[32], mask[32],
#: filterAddressing, refCount.
RECORD_BYTES = 88
NAME_AT, MASK_AT, FILTER_AT = 16, 48, 80

Texture = collections.namedtuple(
    "Texture", "name mask record raster width height depth pixels palette "
               "filter_addressing")
Snapshot = collections.namedtuple("Snapshot", "base textures")


class SnapshotRefused(ValueError):
    """The blob is not a texture-dictionary snapshot this reader walks."""


def _u32(blob, off):
    return struct.unpack_from("<I", blob, off)[0]


def _cstr(raw):
    return raw.split(b"\0", 1)[0].decode("latin-1")


def solve_base(blob):
    """The load address the snapshot's pointers are relative to.

    Every 16-aligned record offset `r` is tried: `base = head - 8 - r` must
    equal the record's `prev*` minus 8. Refuses when no candidate, or more
    than one, survives.
    """
    if len(blob) < 64 or _u32(blob, 0) != TEXDICTIONARY_TYPE:
        raise SnapshotRefused("this is not a texture dictionary snapshot: "
                              "word 0 is not the dictionary type 6")
    head = _u32(blob, HEAD_OFFSET)
    found = []
    for r in range(16, len(blob) - RECORD_BYTES + 1, 16):
        base = head - LINK_OFFSET - r
        if base <= 0:
            break
        if _u32(blob, r + 12) == base + HEAD_OFFSET:
            found.append(base)
    if len(found) != 1:
        raise SnapshotRefused(
            "the snapshot's load base could not be solved: %d candidate(s) "
            "satisfy head - 8 - r = prev - 8" % len(found))
    return found[0]


def read(blob):
    """`Snapshot(base, [Texture])` in list order. Refuses a broken ring."""
    base = solve_base(blob)
    end = base + len(blob)
    out = []
    seen = set()
    link = _u32(blob, HEAD_OFFSET)
    while link != base + HEAD_OFFSET:
        rec = link - LINK_OFFSET - base
        if not (0 <= rec <= len(blob) - RECORD_BYTES) or rec in seen:
            raise SnapshotRefused("the texture list leaves the file or loops "
                                  "at 0x%08X" % link)
        seen.add(rec)
        raster_p, _dict, nxt, _prv = struct.unpack_from("<4I", blob, rec)
        if not base <= raster_p < end:
            raise SnapshotRefused("texture at 0x%X points its raster outside "
                                  "the file" % rec)
        ras = raster_p - base
        _parent, pix, pal, width, height, depth = struct.unpack_from(
            "<3I3i", blob, ras)
        pix = pix - base if base <= pix < end else None
        pal = pal - base if base <= pal < end else None
        out.append(Texture(_cstr(blob[rec + NAME_AT:rec + NAME_AT + 32]),
                           _cstr(blob[rec + MASK_AT:rec + MASK_AT + 32]),
                           rec, ras, width, height, depth, pix, pal,
                           _u32(blob, rec + FILTER_AT)))
        link = nxt
    return Snapshot(base, out)


def sites(snapshot):
    """Every writable raster as a `textureedit.RasterSite`: 4 or 8 bpp with
    both a pixel plane and a flat CLUT inside the file."""
    out = []
    for t in snapshot.textures:
        if t.depth not in _texture.ENCODABLE_DEPTHS:
            continue
        if t.pixels is None or t.palette is None:
            continue
        scalars = {"filter_addressing": t.filter_addressing}
        if t.mask:
            scalars["mask"] = t.mask
        out.append(_te.RasterSite(t.name, t.width, t.height, t.depth,
                                  t.pixels, t.palette, scalars))
    return out


def header_ranges(snapshot, name):
    """`[(offset, length)]` of the bytes a raster's pixels depend on beyond
    themselves: its texture record and its raster header. What a patch that
    rewrites the raster's pixels should name as guards (`bpatch` revision 3):
    another mod that renames, resizes or repoints it breaks this one."""
    for t in snapshot.textures:
        if t.name == name:
            return [(t.record, RECORD_BYTES), (t.raster, 28)]
    raise KeyError(name)

"""
srcsdk.codecs.fepackage — Burnout 2's front-end texture snapshots:
`FRONTEND/FRONTEND.PS2` (PS2), `Frontend/frontend.gcn` and
`Frontend/global.grd` (GameCube). Census 2026-10-23: 13 `.ps2`, 2 `.gcn`, 2
`.grd`. (The fourteenth `frontend.ps2`, the Xbox prototype's, is a RenderWare
stream and belongs to `codecs.texdict`.)

None of them is a RenderWare stream. Each is a texture dictionary **as it lay
in memory**, every pointer an address at the place the game loads it:
`RwTexture` records `{raster*, dict*, link next*, link prev*, name[32],
mask[32], filterAddressing, refCount}` on a ring, and each `RwRaster` after
its record.

* PS2 (little-endian): read by `model.texsnapshot`, which solves the load
  base from the ring and reads `{parent*, cpPixels*, palette*, width, height,
  depth}`; pixels decode through `model.texture` (4/8-bit indexed).
* GameCube (big-endian): the raster's `cpPixels`/`palette` are zero and the
  native extension carries the GX format at +64, the palette at +76 and the
  pixels at +80 (the layout `model.pixels` documents for Burnout 2's GameCube
  worlds). `frontend.gcn` opens with the dictionary (type 6 in the first
  byte) and its ring is walked as on PS2. `global.grd` has no dictionary head
  in front: its base is solved by vote, the one address that makes the most
  records' link words point at other records (148 of 168 link words on the
  corpus files), and every named record whose raster then lies in the file is
  read. The formats seen are CMPR, RGB5A3 and IA4.

The pictures are the check that the base is right (a wrong base reads noise
or nothing): the Burnout 2 logo, the credits photographs and the in-game
effect sprites decode on both GameCube files (inspected 2026-10-23), and the
GameCube and PS2 copies of same-named textures are compared in
`tests/test_fepackage`.

Read-only. Stdlib-only.
"""
import collections
import re
import struct

from .base import Codec, register
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

RECORD = 88
DICT_TYPE = 6
POW2 = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024)
GX_NAMES = {0: "I4", 1: "I8", 2: "IA4", 3: "IA8", 4: "RGB565", 5: "RGB5A3",
            6: "RGBA8", 8: "C4", 9: "C8", 14: "CMPR"}

CLAIMS = (
    provenance.Claim(
        "fepkg.snapshot",
        "Burnout 2 front-end package: a relocated in-memory RenderWare texture "
        "dictionary (texture records on a ring, rasters, pixels), PS2 "
        "little-endian or GameCube big-endian.",
        provenance.INF, ("Burnout 2",),
        "13 of 13 PS2 files solve one base and walk their ring; both "
        "GameCube frontend.gcn walk theirs; both global.grd solve one base "
        "by link vote; the decoded pictures are the game's front end.",
        "python -m unittest srcsdk.tests.test_fepackage",
        witnesses=(provenance.REVERSED,)),
)


class FeTexture(object):
    __slots__ = ("name", "record", "raster", "width", "height", "depth",
                 "format", "pixels", "palette")

    def __init__(self, name, record, raster, width, height, depth, fmt,
                 pixels, palette):
        self.name = name
        self.record = record
        self.raster = raster
        self.width = width
        self.height = height
        self.depth = depth
        self.format = fmt          # "PS2 8-bit" or a GX name
        self.pixels = pixels
        self.palette = palette


class FePackage(object):
    def __init__(self, blob, platform, base, textures, how):
        self.blob = blob
        self.platform = platform   # "ps2" or "gc"
        self.base = base
        self.textures = textures
        self.how = how


def _u(blob, o):
    return struct.unpack_from(">I", blob, o)[0]


def _cstr(raw):
    return raw.split(b"\0", 1)[0].decode("latin-1")


def _gc_texture(blob, base, rec, name):
    end = base + len(blob)
    rp = _u(blob, rec)
    if not base <= rp < end - 96:
        return None
    ras = rp - base
    w, h, d = struct.unpack_from(">3i", blob, ras + 12)
    code = _u(blob, ras + 64)
    pal, pix = _u(blob, ras + 76), _u(blob, ras + 80)
    if w not in POW2 or h not in POW2 or code not in GX_NAMES:
        return None
    pix = pix - base if base <= pix < end else None
    pal = pal - base if base <= pal < end else None
    return FeTexture(name, rec, ras, w, h, d, GX_NAMES[code], pix, pal)


def _gc_ring(blob):
    """`(base, [FeTexture])` for a snapshot that opens with its dictionary."""
    head = _u(blob, 8)
    found = []
    for r in range(16, len(blob) - RECORD, 16):
        base = head - 8 - r
        if base <= 0:
            break
        if _u(blob, r + 12) == base + 8:
            found.append(base)
    if len(found) != 1:
        raise ValueError("the dictionary ring's base could not be solved (%d "
                         "candidates)" % len(found))
    base = found[0]
    out, seen = [], set()
    link = head
    while link != base + 8:
        rec = link - 8 - base
        if not 0 <= rec <= len(blob) - RECORD or rec in seen:
            raise ValueError("the texture ring leaves the file or loops at "
                             "0x%08X" % link)
        seen.add(rec)
        name = _cstr(blob[rec + 16:rec + 48])
        t = _gc_texture(blob, base, rec, name)
        if t is None:
            raise ValueError("texture %r's raster is not a GameCube raster "
                             "inside the file" % name)
        out.append(t)
        link = _u(blob, rec + 8)
    return base, out


_NAME = re.compile(rb"[\x21-\x7e][\x20-\x7e]{1,30}\x00")


def _gc_vote(blob):
    """`(base, [FeTexture], votes)` for a snapshot with no dictionary head."""
    cands = {}
    for m in _NAME.finditer(blob):
        rec = m.start() - 16
        if rec >= 0 and rec % 4 == 0 and 0x80000000 <= _u(blob, rec) < \
                0x81800000:
            cands[rec] = m.group()[:-1].decode("latin-1")
    votes = collections.Counter()
    for rec in cands:
        for f in (8, 12):
            p = _u(blob, rec + f)
            for other in cands:
                if other != rec:
                    votes[p - other - 8] += 1
    if not votes:
        raise ValueError("no named texture records with GameCube pointers")
    (base, n), = votes.most_common(1)
    links = 2 * len(cands)
    if n * 3 < links:
        raise ValueError("no single base makes most link words point at "
                         "records (best: %d of %d)" % (n, links))
    out = [t for t in (_gc_texture(blob, base, rec, cands[rec])
                       for rec in sorted(cands)) if t is not None]
    return base, out, (n, links)


def parse_package(blob):
    blob = bytes(blob)
    if len(blob) < 64:
        raise ValueError("a front-end snapshot is larger than 64 bytes")
    if blob[0] == DICT_TYPE and not any(blob[1:8]) and \
            0x80000000 <= _u(blob, 8) < 0x81800000:
        base, tex = _gc_ring(blob)
        return FePackage(blob, "gc", base, tex, "ring")
    if struct.unpack_from("<I", blob, 0)[0] == DICT_TYPE:
        from ..model import texsnapshot
        try:
            snap = texsnapshot.read(blob)
        except ValueError as exc:
            raise ValueError("PS2 snapshot: %s" % exc)
        tex = [FeTexture(t.name, t.record, t.raster, t.width, t.height,
                         t.depth, "PS2 %d-bit" % t.depth, t.pixels, t.palette)
               for t in snap.textures]
        return FePackage(blob, "ps2", snap.base, tex, "ring")
    if 0x80000000 <= _u(blob, 0x10) < 0x81800000 or not any(blob[:16]):
        base, tex, votes = _gc_vote(blob)
        pkg = FePackage(blob, "gc", base, tex, "vote")
        pkg.votes = votes
        return pkg
    raise ValueError("neither a PS2 dictionary snapshot (word 0 = 6), a "
                     "GameCube one (byte 0 = 6, big-endian pointers) nor a "
                     "headless GameCube image")


def texture_rgba(pkg, t):
    from ..model import pixels as px
    if pkg.platform == "ps2":
        from ..model import texture
        if t.pixels is None or t.palette is None:
            raise ValueError("the raster's pixel or palette pointer lies "
                             "outside the file")
        img = texture.Image.from_ps2(pkg.blob, t.pixels, t.palette, t.width,
                                     t.height, t.depth, name=t.name)
        return img.rgba()
    if t.pixels is None:
        raise ValueError("the raster's pixel pointer lies outside the file")
    from . import gctpl
    code = [k for k, v in GX_NAMES.items() if v == t.format][0]
    if code in gctpl.LOCAL:
        return gctpl.LOCAL[code](pkg.blob, t.pixels, t.width, t.height)
    out = px.gx_rgba(pkg.blob, t.pixels, t.width, t.height, code, t.palette,
                     2 if code == 9 else None)
    if out is None:
        raise ValueError("GX %s has no decoder here" % t.format)
    return out


def sniff_snapshot(blob):
    """A dictionary snapshot's first 16 bytes: the type 6, a zero word, and
    the ring's head and tail words equal (a dictionary whose list is one
    loop), little-endian with PS2 addresses or big-endian with GameCube
    ones."""
    if blob is None or len(blob) < 16:
        return False
    head = bytes(blob[:16])
    le = struct.unpack_from("<4I", head)
    if le[0] == DICT_TYPE and le[1] == 0 and le[2] == le[3] and le[2]:
        return True
    be = struct.unpack_from(">4I", head)
    return (head[0] == DICT_TYPE and not any(head[1:8]) and be[2] == be[3]
            and 0x80000000 <= be[2] < 0x81800000)


@register
class FePackageCodec(Codec):
    name = "fepkg"
    ext = (".grd",)
    weak_ext = (".ps2", ".gcn")
    platform = "any"
    title = "Burnout 2 front-end texture snapshot"
    needs_whole_file = True
    claims = CLAIMS

    def sniff(self, blob):
        return sniff_snapshot(blob)

    def match(self, path=None, blob=None):
        # The snapshot's own first 16 bytes are its signature; `.grd`, which
        # has no dictionary head, is claimed by its extension. A `.ps2` that
        # is something else (the Xbox prototype's RenderWare stream) is not
        # claimed.
        from .base import Match, MAGIC, DECLARED
        import os
        if blob is not None and sniff_snapshot(blob):
            return Match(self, MAGIC, "dictionary type 6 and a closed ring "
                                      "head in the first 16 bytes")
        ext = os.path.splitext(path)[1].lower() if path else ""
        if ext == ".grd":
            return Match(self, DECLARED, "declared extension .grd")
        return None

    def parse(self, blob, ctx=None):
        return parse_package(blob)

    def validate(self, obj, ctx=None):
        c = Checker("fepkg")
        names = [t.name for t in obj.textures]
        c.warn(len(set(names)) == len(names), "DUPLICATE_NAME",
               "%d texture names repeat" % (len(names) - len(set(names))),
               "fepkg.snapshot")
        c.error(bool(obj.textures), "EMPTY", "no textures", "fepkg.snapshot")
        c.count("textures", len(obj.textures))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        seen = set()
        for i, t in enumerate(obj.textures):
            for off, size, what in ((t.record, RECORD, "record"),):
                if off not in seen and off + size <= len(blob):
                    seen.add(off)
                    led.own(off, size, "fepkg/%d/%s" % (i, what),
                            grade=provenance.INF, claim="fepkg.snapshot")
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="fepkg/(rasters, pixels, other memory)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Front-end texture snapshot", kind=outline.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.INF, claim="fepkg.snapshot",
            detail="%s, %d textures" % (obj.platform, len(obj.textures)),
            fields=[("platform", obj.platform),
                    ("load base", "0x%08X" % obj.base),
                    ("base solved by", obj.how),
                    ("textures", len(obj.textures))]
            + ([("link votes", "%d of %d" % obj.votes)]
               if getattr(obj, "votes", None) else []), obj=obj)
        for t in obj.textures:
            root.add(OutlineNode(
                t.name or "(unnamed)", kind=outline.TEXTURE, offset=t.record,
                size=RECORD, grade=provenance.INF, claim="fepkg.snapshot",
                detail="%d x %d %s" % (t.width, t.height, t.format),
                fields=[("raster", "0x%x" % t.raster),
                        ("pixels", "0x%x" % t.pixels if t.pixels is not None
                         else "outside the file"),
                        ("palette", "0x%x" % t.palette
                         if t.palette is not None else "none")], obj=t))
        return root

    def previews(self, obj, ctx=None):
        tracks = []
        for t in obj.textures:
            try:
                rgba = texture_rgba(obj, t)
                note = t.format
            except (ValueError, struct.error) as exc:
                rgba, note = None, str(exc)
            tracks.append(preview.ImageTrack(t.name, width=t.width,
                                             height=t.height, rgba=rgba,
                                             note=note, obj=t))
        return {preview.IMAGE: tracks}

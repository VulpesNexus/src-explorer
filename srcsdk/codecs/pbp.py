"""
srcsdk.codecs.pbp — PSP PBP packages: eight named sections and their bytes.

The PBP is Sony's documented PSP package (an `EBOOT.PBP` is one). In this corpus
the population is the Burnout Legends `PSP_GAME/USRDIR/.../data/upload.dat`
files — ten of them, named `.dat`, identified by content alone.

    +0x00  "\\0PBP"
    +0x04  u32 LE   version (0x00010000 on every corpus file)
    +0x08  8 x u32 LE section offsets, in this fixed order:
           PARAM.SFO, ICON0.PNG, ICON1.PMF, PIC0.PNG, PIC1.PNG, SND0.AT3,
           DATA.PSP, DATA.PSAR

Section *i* runs from its offset to the next one's, and the last to the end of
the file; an empty section is two equal offsets. The names are the format's own
section names, so they are the member keys. Every section is listed; an empty
one is listed with `opens=False`, because "this package has no icon" is a fact
about the file worth showing.

The `PARAM.SFO` section is decoded in place through `codecs.sfo`, and a
non-empty `ICON0.PNG` / `PIC0.PNG` / `PIC1.PNG` through `codecs.png` for the
image view. `DATA.PSP` is handed over as a member and not read here: on every
corpus file it begins `~PSP`, an encrypted PSP module, which the SDK identifies
and does not decrypt.

Measured 2026-10-23 over the census population (10 files): **10 parse**, 0
refused, 0 fail. On all ten only `PARAM.SFO` and `DATA.PSP` are non-empty.

Stdlib-only.
"""
import struct

from .base import Codec, register
from . import png as png_mod
from . import sfo as sfo_mod
from ..core import locator as locator_mod
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAGIC = b"\x00PBP"
HEADER = 0x28
SECTIONS = ("PARAM.SFO", "ICON0.PNG", "ICON1.PMF", "PIC0.PNG", "PIC1.PNG",
            "SND0.AT3", "DATA.PSP", "DATA.PSAR")
IMAGES = ("ICON0.PNG", "PIC0.PNG", "PIC1.PNG")

CLAIMS = (
    provenance.Claim(
        "pbp.header",
        "PBP: '\\0PBP', a version word, then eight ascending little-endian "
        "section offsets in the fixed order PARAM.SFO, ICON0.PNG, ICON1.PMF, "
        "PIC0.PNG, PIC1.PNG, SND0.AT3, DATA.PSP, DATA.PSAR.",
        provenance.OBS, ("Legends PSP",),
        "Census population 2026-10-23: 10 of 10 have ascending offsets, the "
        "first at 0x28 and the last inside the file, and the PARAM.SFO "
        "section parses as a PSF table on 10 of 10.",
        "python -m unittest srcsdk.tests.test_pbp",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
)


class PbpSection(object):
    __slots__ = ("index", "name", "offset", "size", "head")

    def __init__(self, index, name, offset, size, head):
        self.index = index
        self.name = name
        self.offset = offset
        self.size = size
        self.head = head                # first bytes, for display only

    def __repr__(self):
        return "PbpSection(%s @%d +%d)" % (self.name, self.offset, self.size)


class Pbp(object):
    def __init__(self, version, sections, length, sfo=None, sfo_error="",
                 images=()):
        self.version = version
        self.sections = sections
        self.length = length
        self.sfo = sfo
        self.sfo_error = sfo_error
        self.images = list(images)      # [(name, png model or None, note)]

    def section(self, name):
        for s in self.sections:
            if s.name == name:
                return s
        return None

    def __repr__(self):
        return "Pbp(%s)" % ", ".join("%s:%d" % (s.name, s.size)
                                     for s in self.sections if s.size)


def parse_pbp(blob):
    blob = bytes(blob)
    n = len(blob)
    if blob[:4] != MAGIC:
        raise ValueError("not a PBP package: the file begins %s, not '\\0PBP'"
                         % blob[:4].hex(" "))
    if n < HEADER:
        raise ValueError("PBP header is 40 bytes; the file is %d" % n)
    version = struct.unpack_from("<I", blob, 4)[0]
    offs = list(struct.unpack_from("<8I", blob, 8))
    if offs[0] < HEADER:
        raise ValueError("PBP first section offset %d is inside the 40-byte "
                         "header" % offs[0])
    for i in range(7):
        if offs[i + 1] < offs[i]:
            raise ValueError("PBP section offsets are not ascending: %s at %d "
                             "follows %s at %d" % (SECTIONS[i + 1],
                                                   offs[i + 1], SECTIONS[i],
                                                   offs[i]))
    if offs[7] > n:
        raise ValueError("PBP section %s starts at %d, past the %d-byte file"
                         % (SECTIONS[7], offs[7], n))
    ends = offs[1:] + [n]
    sections = [PbpSection(i, SECTIONS[i], offs[i], ends[i] - offs[i],
                           blob[offs[i]:min(ends[i], offs[i] + 4)])
                for i in range(8)]
    sfo, sfo_error = None, ""
    s = sections[0]
    if s.size:
        try:
            sfo = sfo_mod.parse_sfo(blob[s.offset:s.offset + s.size])
        except ValueError as exc:
            sfo_error = str(exc)
    images = []
    for name in IMAGES:
        s = sections[SECTIONS.index(name)]
        if not s.size:
            continue
        try:
            images.append((name, png_mod.PngCodec().parse(
                blob[s.offset:s.offset + s.size]), ""))
        except ValueError as exc:
            images.append((name, None, str(exc)))
    return Pbp(version, sections, n, sfo, sfo_error, images)


@register
class PbpCodec(Codec):
    name = "pbp"
    ext = (".pbp",)
    magic = MAGIC
    platform = "psp"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_pbp(blob)

    def validate(self, obj, ctx=None):
        c = Checker("pbp")
        sfo_sec = obj.sections[0]
        c.error(sfo_sec.size > 0, "NO_PARAM_SFO",
                "the PARAM.SFO section is empty", "pbp.header")
        c.error(not obj.sfo_error, "PARAM_SFO",
                "PARAM.SFO section does not parse: %s" % obj.sfo_error,
                "pbp.header")
        if obj.sfo is not None:
            sfo_mod.check_sfo(c.at("PARAM.SFO"), obj.sfo)
        for name, model, note in obj.images:
            c.warn(model is not None, "IMAGE_SECTION",
                   "%s section is not a PNG: %s" % (name, note))
        c.count("sections", sum(1 for s in obj.sections if s.size))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, HEADER, "pbp/header", claim="pbp.header")
        for s in obj.sections:
            if not s.size:
                continue
            if s.name == "PARAM.SFO" and obj.sfo is not None:
                led.own(s.offset, s.size, "pbp/PARAM.SFO", claim="sfo.table")
            else:
                led.carry(s.offset, s.size, "pbp/%s" % s.name,
                          reason=spans_mod.NOT_MODELLED,
                          detail="a member; its own codec reads it")
        return led.seal(reason=spans_mod.PADDING, owner="pbp/(padding)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "PSP PBP package", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="pbp.header",
            detail=", ".join(s.name for s in obj.sections if s.size),
            fields=[("version", "0x%08X" % obj.version),
                    ("sections present",
                     sum(1 for s in obj.sections if s.size))]
                   + ([("TITLE", obj.sfo.get("TITLE")),
                       ("DISC_ID", obj.sfo.get("DISC_ID"))]
                      if obj.sfo is not None else []),
            obj=obj)
        for s in obj.sections:
            if s.name == "PARAM.SFO" and obj.sfo is not None:
                node = sfo_mod.outline_nodes(obj.sfo, base=s.offset)
                node.kind = outline.FILE
                node.fields["index"] = s.index
                root.add(node)
                continue
            root.add(OutlineNode(
                s.name, kind=outline.FILE if s.size else outline.LEAF,
                offset=s.offset, size=s.size, grade=provenance.OBS,
                claim="pbp.header",
                detail=("empty" if not s.size else "%d bytes, begins %r"
                        % (s.size, s.head)),
                fields=[("index", s.index), ("offset", s.offset),
                        ("size", s.size)], obj=s))
        return root

    def members(self, obj, ctx=None):
        return [locator_mod.Member(
            s.name, label=s.name, kind=outline.FILE, path=s.name,
            opens=s.size > 0, size=s.size,
            extent=(s.offset, s.size) if s.size else None, obj=s)
            for s in obj.sections]

    def previews(self, obj, ctx=None):
        out = []
        for name, model, note in obj.images:
            if model is None:
                out.append(preview.ImageTrack(name, note=note))
                continue
            ok, why = model.decodable
            out.append(preview.ImageTrack(
                name, width=model.width, height=model.height,
                rgba=model.rgba() if ok else None, note=why, obj=model))
        return {preview.IMAGE: out} if out else {}

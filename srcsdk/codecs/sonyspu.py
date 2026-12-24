"""srcsdk.codecs.sonyspu — Sony's SPU sound bank, a `.hd` header and a `.bd` body.

32 corpus files: `NETGUI/EFF.HD` and `NETGUI/EFF.BD` on 16 Burnout 3 and
Burnout Revenge PS2 builds, retail and prototype. **One bank**: the 16
`.hd` are byte-identical, and so are the 16 `.bd` [observed: one SHA-256
each]. It is the sound of Sony's network-configuration GUI (`NETGUI`), not
Criterion's audio, which is why it is the only SPU bank in the corpus.

THE HEADER (`.hd`), MEASURED
----------------------------
A run of chunks, each a 16-byte tag that reads `IECS` + a reversed name
(`SCEI` and the name as little-endian words) and a u32 chunk size::

    IECSsreV  Vers   16 bytes; version 1.1
    IECSdaeH  Head   u32 .hd size (560 = the file), u32 .bd size (127,536
                     = the paired body), then u32 offsets of the Prog,
                     Sset, Smpl and Vagi chunks (-1 where absent)
    IECSigaV  Vagi   u32 last index, then one u32 offset per entry (from
                     the chunk's start) to 8 bytes: u32 offset into the
                     body, u16 sample rate, u8 loop flag, u8 0xFF
    IECSlpmS  Smpl, IECStesS  Sset, IECSgorP  Prog   instrument data,
                     outlined and carried, not interpreted

`core.formatregistry` records the byte-swapped tags and `+28 == file size`;
the chunk names and the Vagi entry layout are Sony's published `.hd`
format [external], and the file checks them: the Head's two sizes are the
two files' sizes, the four Vagi offsets ascend from 0 inside the body, and
every body range they cut is whole ADPCM blocks that open on a zero block
and close on an end flag [observed].

**The rates are stated**: all four Vagi entries say 44,100 Hz [observed].

THE BODY (`.bd`)
----------------
Headerless Sony 4-bit ADPCM (`rwaudio.decode_vag`), one sample after
another with no gap: sample *i* runs from Vagi offset *i* to offset *i + 1*
(the last to the end of the file). Each of the four opens with a zero block
then a block flagged 4 (start), and ends with a block flagged 1 (end)
followed by one block flagged 7 (the stop block), which is not played
[observed]. The body names nothing: without its `.hd` neither the cuts nor
the rates are known, so a `.bd` opened alone lists its blocks and plays
nothing, and says why.

Both halves play from either file: the codec reads the partner beside the
file (`codecs.soundpair`), and the outline names it.

Read-only. Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from . import rwaudio, soundpair

MAGIC = b"IECSsreV"
TAG_SIZE = 8
BLOCK = rwaudio.VAG_BLOCK
#: Chunk tags as they sit in the file -> Sony's name.
CHUNKS = {b"IECSsreV": "Vers", b"IECSdaeH": "Head", b"IECSigaV": "Vagi",
          b"IECSlpmS": "Smpl", b"IECStesS": "Sset", b"IECSgorP": "Prog"}
NONE = 0xFFFFFFFF
FLAG_END = 1
FLAG_STOP = 7

CLAIMS = (
    provenance.Claim(
        "sonyspu.hd",
        "A .hd is Sony's SPU bank header: Vers, Head, Vagi, Smpl, Sset and "
        "Prog chunks under byte-swapped 'SCEI' tags; Head states both "
        "files' sizes and the chunk offsets; Vagi lists, per sample, its "
        "body offset, its sample rate and a loop flag.",
        provenance.SUP, ("Burnout 3 PS2", "Burnout Revenge PS2"),
        "16 of 16 corpus .hd (one bank): Head sizes equal the .hd and the "
        "paired .bd sizes; Vagi offsets ascend inside the body; each cut "
        "is whole ADPCM blocks ending on an end flag. Layout as Sony's "
        "published .hd format.",
        "python -m unittest srcsdk.tests.test_sonyspu",
        witnesses=(provenance.BURNOUT, provenance.OFFICIAL)),
    provenance.Claim(
        "sonyspu.bd",
        "A .bd is headerless Sony 4-bit ADPCM, the samples back to back at "
        "the offsets its .hd names; each opens on a zero block and a "
        "start flag and closes on an end flag and one stop block.",
        provenance.OBS, ("Burnout 3 PS2", "Burnout Revenge PS2"),
        "4 of 4 samples in the one corpus bank, every block legal.",
        "python -m unittest srcsdk.tests.test_sonyspu",
        witnesses=(provenance.BURNOUT,)),
)


class SpuError(ValueError):
    """Not the SPU bank layout this module reads. Says where."""


class Chunk(object):
    __slots__ = ("name", "tag", "offset", "size")

    def __init__(self, name, tag, offset, size):
        self.name, self.tag, self.offset, self.size = name, tag, offset, size


class VagEntry(object):
    __slots__ = ("index", "entry_offset", "body_offset", "rate", "loop",
                 "end")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))

    @property
    def size(self):
        return (self.end or 0) - (self.body_offset or 0)


class Header(object):
    """A parsed `.hd`."""

    __slots__ = ("blob", "chunks", "version", "hd_size", "bd_size",
                 "offsets", "vags")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))


class Body(object):
    """A parsed `.bd`: its blocks, and the header that cuts it, if found."""

    __slots__ = ("blob", "header", "header_path", "header_problem")

    def __init__(self, blob, header=None, header_path=None,
                 header_problem=""):
        self.blob = blob
        self.header = header
        self.header_path = header_path
        self.header_problem = header_problem


def read_header(blob):
    blob = bytes(blob or b"")
    if blob[:8] != MAGIC:
        raise SpuError("a Sony .hd opens with 'IECSsreV' and this one with "
                       "%r" % blob[:8].decode("latin-1"))
    chunks, at = [], 0
    while at + 12 <= len(blob):
        tag = blob[at:at + 8]
        name = CHUNKS.get(tag)
        if name is None:
            if set(blob[at:]) <= {0xFF, 0x00}:
                break
            raise SpuError("unknown chunk tag %r at +0x%X"
                           % (tag.decode("latin-1"), at))
        size = struct.unpack_from("<I", blob, at + 8)[0]
        if size < 12 or at + size > len(blob):
            raise SpuError("chunk %s at +0x%X states %d bytes, which do not "
                           "fit the file" % (name, at, size))
        chunks.append(Chunk(name, tag, at, size))
        at += size
    by = dict((c.name, c) for c in chunks)
    for need in ("Vers", "Head", "Vagi"):
        if need not in by:
            raise SpuError("no %s chunk" % need)
    head = by["Head"].offset
    hd_size, bd_size = struct.unpack_from("<II", blob, head + 12)
    offsets = dict(zip(("Prog", "Sset", "Smpl", "Vagi"),
                       struct.unpack_from("<4I", blob, head + 20)))
    if hd_size != len(blob):
        raise SpuError("the Head chunk states a %d-byte .hd and this one is "
                       "%d" % (hd_size, len(blob)))
    if offsets["Vagi"] != by["Vagi"].offset:
        raise SpuError("the Head puts Vagi at +0x%X and it is at +0x%X"
                       % (offsets["Vagi"], by["Vagi"].offset))
    vagi = by["Vagi"].offset
    last = struct.unpack_from("<I", blob, vagi + 12)[0]
    if last > 4096:
        raise SpuError("Vagi states %d entries" % (last + 1))
    vags = []
    for i in range(last + 1):
        rel = struct.unpack_from("<I", blob, vagi + 16 + 4 * i)[0]
        at = vagi + rel
        if rel == NONE:
            continue
        if at + 8 > vagi + by["Vagi"].size:
            raise SpuError("Vagi entry %d at +0x%X is outside its chunk"
                           % (i, at))
        off, rate, loop, _ff = struct.unpack_from("<IHBB", blob, at)
        vags.append(VagEntry(index=i, entry_offset=at, body_offset=off,
                             rate=rate, loop=loop))
    for k, v in enumerate(vags):
        v.end = vags[k + 1].body_offset if k + 1 < len(vags) else bd_size
        if not v.body_offset <= v.end <= bd_size:
            raise SpuError("sample %d runs from +0x%X to +0x%X of a %d-byte "
                           "body" % (v.index, v.body_offset, v.end, bd_size))
        if not v.rate:
            raise SpuError("sample %d states a rate of 0 Hz" % v.index)
    version = struct.unpack_from("<BB", blob, by["Vers"].offset + 14)
    return Header(blob=blob, chunks=chunks, version=version, hd_size=hd_size,
                  bd_size=bd_size, offsets=offsets, vags=vags)


def legal(data):
    """Index of the first block that is not Sony ADPCM, or -1."""
    for k in range(len(data) // BLOCK):
        head, flag = data[k * BLOCK], data[k * BLOCK + 1]
        if (head >> 4) > 4 or (head & 0x0F) > 12 or flag > 7:
            return k
    return -1


def played(data):
    """The blocks that sound: through the first end-flagged block, so the
    stop block after it is not played (module header)."""
    for k in range(len(data) // BLOCK):
        if data[k * BLOCK + 1] & FLAG_END:
            return data[:(k + 1) * BLOCK]
    return data[:len(data) // BLOCK * BLOCK]


def read_body(blob):
    blob = bytes(blob or b"")
    if not blob or len(blob) % BLOCK:
        raise SpuError("a .bd is whole 16-byte ADPCM blocks and this one is "
                       "%d bytes" % len(blob))
    bad = legal(blob)
    if bad >= 0:
        raise SpuError("the block at +0x%X is not Sony ADPCM (header 0x%02X, "
                       "flag 0x%02X)" % (bad * BLOCK, blob[bad * BLOCK],
                                         blob[bad * BLOCK + 1]))
    return Body(blob)


def _tracks(header, body_blob, stem, where):
    out = []
    for v in header.vags:
        seg = body_blob[v.body_offset:v.end]
        data = played(seg)
        label = "%s / sample %d" % (stem, v.index)
        out.append(preview.AudioTrack(
            label,
            waveform=(lambda d=data, lab=label, r=v.rate:
                      rwaudio.decode_vag(d, lab, r, 1)),
            decodable=bool(data),
            note="Sony 4-bit ADPCM from %s; rate stated by the .hd's Vagi "
                 "entry%s." % (where, ", which flags a loop" if v.loop
                               else ""),
            columns=("SPU ADPCM", "%d Hz" % v.rate, 1,
                     "%.2f s" % (len(data) // BLOCK * rwaudio.VAG_SAMPLES
                                 / float(v.rate)),
                     "%d" % len(seg), "loop" if v.loop else ""),
            offset=v.body_offset, size=len(seg), obj=v))
    return out


@register
class SpuHeaderCodec(Codec):
    name = "sonyspu-hd"
    ext = (".hd",)
    platform = "ps2"
    title = "Sony SPU sound-bank header"
    magic = MAGIC
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return read_header(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(bool(obj.vags), "NO_SAMPLES", "the Vagi chunk lists no "
                "samples", claim="sonyspu.hd")
        source = ctx.source if ctx else ""
        path, body = soundpair.read_partner(source, (".bd",))
        if body is not None:
            c.error(len(body) == obj.bd_size, "BODY_SIZE",
                    "the Head states a %d-byte .bd and %s is %d"
                    % (obj.bd_size, soundpair.shown(path, source), len(body)),
                    claim="sonyspu.hd")
        elif source:
            c.warn(False, "NO_BODY", "the paired .bd is not beside this "
                   "file, so nothing can play", claim="sonyspu.hd")
        rep = c.done()
        rep.stats.update(samples=len(obj.vags))
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        for ch in obj.chunks:
            if ch.name in ("Vers", "Head", "Vagi"):
                led.own(ch.offset, ch.size, "sonyspu/%s" % ch.name,
                        grade=provenance.SUP, claim="sonyspu.hd")
            else:
                led.carry(ch.offset, ch.size, "sonyspu/%s" % ch.name,
                          reason=spans_mod.NOT_MODELLED, claim="sonyspu.hd")
        return led.seal(reason=spans_mod.PADDING, owner="sonyspu/(padding)")

    def outline(self, obj, ctx=None):
        source = ctx.source if ctx else ""
        path = soundpair.partner_path(source, (".bd",))
        root = OutlineNode(
            "Sony SPU bank header (%d samples)" % len(obj.vags),
            kind=outline_mod.CONTAINER, offset=0, size=len(obj.blob),
            grade=provenance.SUP, claim="sonyspu.hd",
            detail="version %d.%d, body %d bytes" % (obj.version[1],
                                                    obj.version[0],
                                                    obj.bd_size),
            fields=[("body", soundpair.shown(path, source) if path
                     else "not beside this file"),
                    ("body size (Head)", "%d bytes" % obj.bd_size)],
            obj=obj)
        for ch in obj.chunks:
            node = OutlineNode(ch.name, kind=outline_mod.CONTAINER,
                               offset=ch.offset, size=ch.size,
                               grade=provenance.SUP if ch.name in (
                                   "Vers", "Head", "Vagi") else provenance.UNK,
                               claim="sonyspu.hd",
                               detail="%d bytes%s" % (ch.size, "" if ch.name
                                                      in ("Vers", "Head",
                                                          "Vagi")
                                                      else ", carried"))
            if ch.name == "Vagi":
                for v in obj.vags:
                    node.add(OutlineNode(
                        "sample %d" % v.index, kind=outline_mod.AUDIO,
                        offset=v.entry_offset, size=8, grade=provenance.OBS,
                        claim="sonyspu.hd",
                        detail="body +0x%X, %d bytes, %d Hz%s"
                               % (v.body_offset, v.size, v.rate,
                                  ", loop" if v.loop else ""), obj=v))
            root.add(node)
        return root

    def previews(self, obj, ctx=None):
        source = ctx.source if ctx else ""
        stem = soundpair.stem_of(source, "bank")
        path, body = soundpair.read_partner(source, (".bd",))
        if body is None or len(body) != obj.bd_size:
            why = ("its body (.bd) is not beside it" if body is None else
                   "its body is %d bytes and the header states %d"
                   % (len(body), obj.bd_size))
            return {preview.AUDIO: [preview.AudioTrack(
                "%s / sample %d" % (stem, v.index), waveform=None,
                decodable=False,
                note="A .hd holds no samples, and %s." % why,
                columns=("SPU ADPCM", "%d Hz" % v.rate, 1, "-", "-", ""),
                obj=v) for v in obj.vags]}
        return {preview.AUDIO: _tracks(obj, body, stem,
                                       soundpair.shown(path, source))}


@register
class SpuBodyCodec(Codec):
    name = "sonyspu-bd"
    ext = (".bd",)
    platform = "ps2"
    title = "Sony SPU sound-bank body"
    claims = CLAIMS

    def sniff(self, blob):
        """Never: headerless ADPCM is an encoding, not a file format (the
        same reason `codecs.vag` declines content-only claims)."""
        return False

    def parse(self, blob, ctx=None):
        body = read_body(blob)
        source = ctx.source if ctx else ""
        path, hd = soundpair.read_partner(source, (".hd",))
        if hd is not None:
            try:
                body.header = read_header(hd)
                body.header_path = path
                if body.header.bd_size != len(body.blob):
                    body.header_problem = (
                        "its header states a %d-byte body and this one is %d"
                        % (body.header.bd_size, len(body.blob)))
                    body.header = None
            except SpuError as exc:
                body.header_problem = "its header is not readable: %s" % exc
        else:
            body.header_problem = "its header (.hd) is not beside it"
        return body

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.warn(obj.header is not None, "NO_HEADER",
               "the samples cannot be cut or timed: %s" % obj.header_problem,
               claim="sonyspu.bd")
        if obj.header is not None:
            for v in obj.header.vags:
                seg = obj.blob[v.body_offset:v.end]
                c.warn(len(seg) % BLOCK == 0 and seg[:BLOCK] == bytes(BLOCK),
                       "SAMPLE_START", "sample %d does not open on a zero "
                       "block" % v.index, claim="sonyspu.bd")
                c.warn(len(played(seg)) < len(seg), "SAMPLE_END",
                       "sample %d has no end flag before its last block"
                       % v.index, claim="sonyspu.bd")
        rep = c.done()
        rep.stats.update(blocks=len(obj.blob) // BLOCK)
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        if obj.header is not None:
            for v in obj.header.vags:
                if v.size:
                    led.own(v.body_offset, v.size,
                            "sonyspu/sample %d" % v.index,
                            grade=provenance.OBS, claim="sonyspu.bd")
        else:
            led.carry(0, len(blob), "sonyspu/(uncut ADPCM)",
                      reason=spans_mod.NOT_MODELLED, grade=provenance.OBS,
                      claim="sonyspu.bd")
        return led.seal(reason=spans_mod.PADDING, owner="sonyspu/(padding)")

    def outline(self, obj, ctx=None):
        source = ctx.source if ctx else ""
        root = OutlineNode(
            "Sony SPU bank body", kind=outline_mod.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.OBS, claim="sonyspu.bd",
            detail="%d ADPCM blocks" % (len(obj.blob) // BLOCK),
            fields=[("header", soundpair.shown(obj.header_path, source)
                     if obj.header is not None else obj.header_problem)],
            obj=obj)
        if obj.header is not None:
            for v in obj.header.vags:
                root.add(OutlineNode(
                    "sample %d" % v.index, kind=outline_mod.AUDIO,
                    offset=v.body_offset, size=v.size, grade=provenance.OBS,
                    claim="sonyspu.bd",
                    detail="%d bytes, %d Hz (from the header)"
                           % (v.size, v.rate), obj=v))
        return root

    def previews(self, obj, ctx=None):
        source = ctx.source if ctx else ""
        stem = soundpair.stem_of(source, "body")
        if obj.header is None:
            return {preview.AUDIO: [preview.AudioTrack(
                "%s / (uncut)" % stem, waveform=None, decodable=False,
                note="Sony ADPCM, but %s: the cuts and the sample rates are "
                     "the header's, so nothing is played." % obj.header_problem,
                columns=("SPU ADPCM", "-", 1, "-", "%d" % len(obj.blob), ""),
                offset=0, size=len(obj.blob), obj=obj)]}
        return {preview.AUDIO: _tracks(
            obj.header, obj.blob, stem,
            "this body, cut by %s" % soundpair.shown(obj.header_path, source))}

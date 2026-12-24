"""Xbox DirectSound DSP effect images, header and effect map (read-only).

Measured on all 30 held Xbox images (six distinct byte layouts):

    +0x000  0x800 zero bytes
    +0x800  six u32 LE: zero, code DWORD count, state start,
            state DWORD count, revision 3, zero
    +0x818  code bytes (code count * 4), ends at state start
             state bytes (state count * 4), ends at effect map
             u32 effect count, u32 total scratch bytes
             count x 8 u32 effect maps (0x20 each)
             count x 8-byte opaque trailing records, then EOF

The eight map words have the same order as the Xbox XDK's DSEFFECTMAP:
code offset/size, state offset/size, Y-memory address/size, scratch-memory
address/size. Code and state offsets/lengths are *file bytes* here: every
held range fits its section, and adjacent records advance by the given size.
The Y and scratch addresses refer to DSP memory, not file offsets. This view
exposes those words but does not disassemble the DSP56000-family code or assign
meaning to the opaque eight-byte records.

The XDK structure declaration is mirrored at
https://gist.github.com/inactive123/2985275 (dsound.h). The on-disk geometry
and units above are established by the 30 files, not by that declaration.
"""
import os
import struct

from .base import Codec, DECLARED, Match, register
from ..core import outline, spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

NAMES = ("dsstdfx", "b2distfx", "b3xboxfx", "b4xboxfx")
HEADER = 0x818
MAP_SIZE = 32
TRAILER_SIZE = 8


class DspImage(object):
    def __init__(self, length, words, map_offset, effect_count, scratch,
                 maps, opaque):
        self.length = length
        self.words = words
        self.map_offset = map_offset
        self.effect_count = effect_count
        self.scratch = scratch
        self.maps = maps
        self.opaque = opaque
        self.code_start = HEADER
        self.state_start = words[2]

    def __repr__(self):
        return "DspImage(%d effects, %d bytes)" % (self.effect_count,
                                                    self.length)


@register
class XboxDspCodec(Codec):
    name = "xboxdsp"
    title = "Xbox DirectSound DSP effects image"
    platform = "xbox"
    ext = ()
    weak_ext = (".bin",)
    round_trip_proven = False

    def match(self, path=None, blob=None):
        stem = os.path.splitext(os.path.basename(path or ""))[0].lower()
        if stem not in NAMES:
            return None
        if blob is None or (len(blob) >= HEADER and
                            not any(blob[:0x800]) and
                            struct.unpack_from("<I", blob, 0x810)[0] == 3):
            return Match(self, DECLARED, "named Xbox DSP effects image with a "
                         "0x800-byte zero preamble and revision word 3")
        return None

    def parse(self, blob, ctx=None):
        if len(blob) < HEADER + 8:
            raise ValueError("DSP image is shorter than its preamble and map")
        if any(blob[:0x800]):
            raise ValueError("DSP image zero preamble contains nonzero bytes")
        words = struct.unpack_from("<6I", blob, 0x800)
        if words[0] != 0 or words[4] != 3 or words[5] != 0:
            raise ValueError("DSP image leading words differ from the held images")
        code_words, state_start, state_words = words[1:4]
        if not code_words or not state_words or HEADER + code_words * 4 != state_start:
            raise ValueError("DSP code word count does not reach state start")
        p = state_start + state_words * 4
        if p + 8 > len(blob):
            raise ValueError("DSP state word count runs past the file")
        n, scratch = struct.unpack_from("<2I", blob, p)
        if not 1 <= n <= 128 or p + 8 + n * (MAP_SIZE + TRAILER_SIZE) != len(blob):
            raise ValueError("DSP effect count does not fit map and trailer")
        maps = []
        for i in range(n):
            m = struct.unpack_from("<8I", blob, p + 8 + i * MAP_SIZE)
            if not (HEADER <= m[0] and m[1] and m[0] + m[1] <= state_start
                    and state_start <= m[2] and m[3]
                    and m[2] + m[3] <= p):
                raise ValueError("DSP effect %d code/state range is outside "
                                 "its section" % i)
            maps.append(m)
        trailer = p + 8 + n * MAP_SIZE
        opaque = [blob[trailer + i * TRAILER_SIZE:
                       trailer + (i + 1) * TRAILER_SIZE] for i in range(n)]
        return DspImage(len(blob), words, p, n, scratch, maps, opaque)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.note("DSP_IMAGE", "Xbox DSP image: %d effects, %d code bytes, "
               "%d state bytes, %d scratch bytes; DSP code and trailing "
               "records remain uninterpreted" %
               (obj.effect_count, obj.words[1] * 4, obj.words[3] * 4,
                obj.scratch))
        c.count("effects", obj.effect_count)
        return c.report

    def outline(self, obj, ctx=None):
        root = OutlineNode("Xbox DirectSound DSP image", kind=outline.CONTAINER,
                           offset=0, size=obj.length,
                           detail="%d effects" % obj.effect_count,
                           fields=[("revision", obj.words[4]),
                                   ("code DWORD words", obj.words[1]),
                                   ("state DWORD words", obj.words[3]),
                                   ("total scratch bytes", obj.scratch)])
        root.add(OutlineNode("zero preamble", kind=outline.LEAF,
                             offset=0, size=0x800))
        root.add(OutlineNode("image header", kind=outline.LEAF,
                             offset=0x800, size=24))
        root.add(OutlineNode("DSP code (uninterpreted)", kind=outline.LEAF,
                             offset=HEADER, size=obj.state_start-HEADER))
        root.add(OutlineNode("DSP state", kind=outline.LEAF,
                             offset=obj.state_start,
                             size=obj.map_offset-obj.state_start))
        table = root.add(OutlineNode("effect map", kind=outline.CONTAINER,
                                    offset=obj.map_offset,
                                    size=8 + MAP_SIZE * obj.effect_count,
                                    detail="%d maps" % obj.effect_count,
                                    fields=[("effect count", obj.effect_count),
                                            ("total scratch bytes", obj.scratch)]))
        for i, m in enumerate(obj.maps):
            table.add(OutlineNode("effect %d" % i, kind=outline.LEAF,
                      offset=obj.map_offset + 8 + MAP_SIZE * i,
                      size=MAP_SIZE,
                      fields=[("code file offset", "+0x%X" % m[0]),
                              ("code bytes", m[1]),
                              ("state file offset", "+0x%X" % m[2]),
                              ("state bytes", m[3]),
                              ("Y-memory address", "0x%X" % m[4]),
                              ("Y-memory size", m[5]),
                              ("scratch-memory address", "0x%X" % m[6]),
                              ("scratch-memory size", m[7]),
                              ("opaque trailer", obj.opaque[i].hex())]))
        root.add(OutlineNode("opaque eight-byte records", kind=outline.LEAF,
                             offset=obj.map_offset + 8 + MAP_SIZE * obj.effect_count,
                             size=TRAILER_SIZE * obj.effect_count))
        return root

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 0x800, "xboxdsp/zero-preamble")
        led.own(0x800, 24, "xboxdsp/header")
        led.own(HEADER, obj.state_start - HEADER, "xboxdsp/code")
        led.own(obj.state_start, obj.map_offset - obj.state_start,
                "xboxdsp/state")
        led.own(obj.map_offset, 8, "xboxdsp/map-header")
        for i in range(obj.effect_count):
            led.own(obj.map_offset + 8 + MAP_SIZE * i, MAP_SIZE,
                    "xboxdsp/effect-map")
            led.own(obj.map_offset + 8 + MAP_SIZE * obj.effect_count
                    + TRAILER_SIZE * i, TRAILER_SIZE,
                    "xboxdsp/opaque-record")
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="xboxdsp/(uninterpreted)")

    def tables(self, obj, ctx=None):
        rows = [[i, "+0x%X" % m[0], m[1], "+0x%X" % m[2], m[3],
                 "0x%X" % m[4], m[5], "0x%X" % m[6], m[7],
                 obj.opaque[i].hex()]
                for i, m in enumerate(obj.maps)]
        return [("effects", ["index", "code offset", "code bytes",
                              "state offset", "state bytes", "Y address",
                              "Y size", "scratch address", "scratch size",
                              "opaque record"], rows)]

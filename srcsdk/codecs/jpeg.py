"""
srcsdk.codecs.jpeg — JPEG images (.jpg): segments and a sequential decoder.

ITU-T T.81 / ISO 10918-1, the published standard; JFIF for the color space.
The corpus holds two, Burnout 3's Xbox demo dashboard images (`burnout3.jpg`,
640 x 480, baseline, three components), and they are why this exists: the
Explorer showed them as hex.

**Decoded:** baseline and extended-sequential Huffman frames (SOF0, SOF1),
8-bit samples, one (grayscale) or three (YCbCr, or RGB when an Adobe APP14
marker says the transform is 0) components, any sampling factors, restart
intervals, interleaved and non-interleaved scans. **Refused by name:**
progressive (SOF2), lossless (SOF3), hierarchical (SOF5-7) and arithmetic-coded
(SOF9-15) frames, 12-bit samples, and four-component (CMYK) images. A refused
file still parses — its segment list and frame header are shown and only the
raster is withheld, the `codecs.png` rule.

The decoder is the textbook one: Huffman decode, dequantize, a separable
floating-point inverse DCT, level shift, and **box (replicating) chroma
upsampling**. libjpeg, and so Pillow, uses "fancy" triangular upsampling by
default, so the two differ near chroma edges by design; luminance agrees within
rounding. The comparison is in `tests/test_jpeg.py`.

Measured 2026-10-23 over the census population (2 files): **2 parse and
decode**, 0 refused, 0 fail.

Stdlib-only.
"""
import math
import struct

from .base import Codec, register
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

SOI = b"\xff\xd8"
MARKER_NAMES = {0xC0: "SOF0 baseline", 0xC1: "SOF1 extended sequential",
                0xC2: "SOF2 progressive", 0xC3: "SOF3 lossless",
                0xC4: "DHT", 0xCC: "DAC", 0xD8: "SOI", 0xD9: "EOI",
                0xDA: "SOS", 0xDB: "DQT", 0xDD: "DRI", 0xFE: "COM"}
SOF_REFUSED = {0xC2: "progressive (SOF2)", 0xC3: "lossless (SOF3)",
               0xC5: "differential sequential (SOF5)",
               0xC6: "differential progressive (SOF6)",
               0xC7: "differential lossless (SOF7)",
               0xC9: "arithmetic-coded sequential (SOF9)",
               0xCA: "arithmetic-coded progressive (SOF10)",
               0xCB: "arithmetic-coded lossless (SOF11)",
               0xCD: "arithmetic-coded differential (SOF13)",
               0xCE: "arithmetic-coded differential progressive (SOF14)",
               0xCF: "arithmetic-coded differential lossless (SOF15)"}
ZIGZAG = (0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26,
          33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28, 35, 42, 49, 56,
          57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38,
          31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63)
#: Above this the image view is refused by name rather than attempted: the
#: decoder is pure Python (0.5 s for the corpus' 640 x 480), and a frame header
#: is free to declare 65,535 x 65,535 in a 300-byte file.
MAX_PIXELS = 16000000
_COS = [[(math.sqrt(0.5) if u == 0 else 1.0)
         * math.cos((2 * x + 1) * u * math.pi / 16) / 2
         for u in range(8)] for x in range(8)]

CLAIMS = (
    provenance.Claim(
        "jpeg.t81",
        "JPEG per ITU-T T.81: marker segments, a frame header, Huffman "
        "tables and entropy-coded scans; JFIF YCbCr color.",
        provenance.OBS, ("Burnout 3 Xbox demo",),
        "Census population 2026-10-23: 2 of 2 decode; luminance agrees with "
        "Pillow's libjpeg decode within rounding (tests/test_jpeg).",
        "python -m unittest srcsdk.tests.test_jpeg",
        witnesses=(provenance.OFFICIAL, provenance.REVERSED)),
)


class Segment(object):
    __slots__ = ("marker", "offset", "length")

    def __init__(self, marker, offset, length):
        self.marker = marker
        self.offset = offset            # of the FF byte
        self.length = length            # marker + payload (+ entropy data)

    @property
    def name(self):
        m = self.marker
        if 0xE0 <= m <= 0xEF:
            return "APP%d" % (m - 0xE0)
        if 0xD0 <= m <= 0xD7:
            return "RST%d" % (m - 0xD0)
        return MARKER_NAMES.get(m, SOF_REFUSED.get(m, "marker 0x%02X" % m))


class Component(object):
    __slots__ = ("cid", "h", "v", "tq", "td", "ta", "blocks_w", "blocks_h",
                 "plane", "pred")

    def __init__(self, cid, h, v, tq):
        self.cid, self.h, self.v, self.tq = cid, h, v, tq
        self.td = self.ta = 0
        self.blocks_w = self.blocks_h = 0
        self.plane = None
        self.pred = 0


class Jpeg(object):
    def __init__(self, blob):
        self.blob = blob
        self.length = len(blob)
        self.segments = []
        self.sof = None
        self.precision = 0
        self.width = self.height = 0
        self.components = []
        self.qt = {}
        self.dc = {}
        self.ac = {}
        self.restart = 0
        self.adobe_transform = None
        self.jfif = None
        self.scans = []                 # (components, ss, se, data offset)
        self.end = 0

    @property
    def frame_name(self):
        return MARKER_NAMES.get(self.sof, SOF_REFUSED.get(
            self.sof, "none" if self.sof is None else "0x%02X" % self.sof))

    @property
    def refusal(self):
        if self.sof is None:
            return "no frame header"
        if self.sof in SOF_REFUSED:
            return "a %s frame; only baseline and extended sequential " \
                   "Huffman frames are decoded" % SOF_REFUSED[self.sof]
        if self.precision != 8:
            return "%d-bit samples; only 8-bit is decoded" % self.precision
        if len(self.components) not in (1, 3):
            return "%d components (CMYK or other); only 1 and 3 are " \
                   "decoded" % len(self.components)
        if not self.scans:
            return "no scan"
        if self.width * self.height > MAX_PIXELS:
            return ("%dx%d is past the %d-megapixel preview ceiling of this "
                    "pure-Python decoder" % (self.width, self.height,
                                            MAX_PIXELS // 1000000))
        return ""

    def __repr__(self):
        return "Jpeg(%dx%d %s, %d components)" % (
            self.width, self.height, self.frame_name, len(self.components))


def _build_huffman(counts, values):
    """{(length, code): value} — the canonical code of T.81 Annex C."""
    table = {}
    code = 0
    k = 0
    for length in range(1, 17):
        for _ in range(counts[length - 1]):
            table[(length, code)] = values[k]
            k += 1
            code += 1
        code <<= 1
    return table


def parse_jpeg(blob):
    blob = bytes(blob)
    if blob[:2] != SOI:
        raise ValueError("not a JPEG: the file begins %s, not FF D8"
                         % blob[:2].hex(" "))
    j = Jpeg(blob)
    j.segments.append(Segment(0xD8, 0, 2))
    pos, n = 2, len(blob)
    while pos < n:
        if blob[pos] != 0xFF:
            raise ValueError("expected a marker at +%d, found 0x%02X"
                             % (pos, blob[pos]))
        while pos + 1 < n and blob[pos + 1] == 0xFF:      # fill bytes
            pos += 1
        if pos + 1 >= n:
            raise ValueError("truncated JPEG: a marker at +%d has no code"
                             % pos)
        m = blob[pos + 1]
        if m == 0xD9:
            j.segments.append(Segment(m, pos, 2))
            j.end = pos + 2
            break
        if 0xD0 <= m <= 0xD7 or m == 0x01:
            pos += 2
            continue
        if pos + 4 > n:
            raise ValueError("truncated JPEG: segment 0x%02X at +%d" % (m,
                                                                       pos))
        (length,) = struct.unpack_from(">H", blob, pos + 2)
        body = blob[pos + 4:pos + 2 + length]
        if length < 2 or pos + 2 + length > n:
            raise ValueError("JPEG segment 0x%02X at +%d declares %d bytes, "
                             "past the end of the file" % (m, pos, length))
        seg = Segment(m, pos, 2 + length)
        j.segments.append(seg)
        if m == 0xDB:
            _dqt(j, body)
        elif m == 0xC4:
            _dht(j, body)
        elif m == 0xDD:
            j.restart = struct.unpack_from(">H", body, 0)[0]
        elif 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            j.sof = m
            j.precision, j.height, j.width, nc = struct.unpack_from(
                ">BHHB", body, 0)
            for i in range(nc):
                cid, hv, tq = struct.unpack_from(">BBB", body, 6 + 3 * i)
                if not (1 <= hv >> 4 <= 4 and 1 <= hv & 15 <= 4):
                    raise ValueError("component %d declares sampling factors "
                                     "%dx%d; T.81 allows 1 to 4"
                                     % (cid, hv >> 4, hv & 15))
                j.components.append(Component(cid, hv >> 4, hv & 15, tq))
        elif m == 0xE0 and body[:5] == b"JFIF\0" and len(body) >= 7:
            j.jfif = "%d.%02d" % (body[5], body[6])
        elif m == 0xEE and body[:5] == b"Adobe" and len(body) >= 12:
            j.adobe_transform = body[11]
        pos += 2 + length
        if m == 0xDA:
            ns = body[0] if body else 0
            if not body or len(body) < 4 + 2 * ns:
                raise ValueError("SOS header at +%d is %d bytes; %d "
                                 "components need %d" % (seg.offset,
                                                         len(body), ns,
                                                         4 + 2 * ns))
            comps = []
            for i in range(ns):
                cid, t = body[1 + 2 * i], body[2 + 2 * i]
                comps.append((cid, t >> 4, t & 15))
            ss, se = body[1 + 2 * ns], body[2 + 2 * ns]
            start = pos
            while pos + 1 < n:                # find the next real marker
                if blob[pos] == 0xFF and blob[pos + 1] != 0 and not (
                        0xD0 <= blob[pos + 1] <= 0xD7):
                    break
                pos += 1
            if pos + 1 >= n:                  # the scan runs to the end:
                pos = n                       # truncated; no EOI follows
            j.scans.append((comps, ss, se, start, pos))
            seg.length = pos - seg.offset
    if not j.end:
        j.end = n
    if j.sof is None:
        raise ValueError("JPEG has no frame header (SOFn) before the end of "
                         "the file")
    if j.width == 0 or j.height == 0:
        raise ValueError("JPEG frame declares %dx%d (a DNL height is not "
                         "supported)" % (j.width, j.height))
    return j


def _dqt(j, body):
    p = 0
    while p < len(body):
        pq, tq = body[p] >> 4, body[p] & 15
        if pq:
            j.qt[tq] = struct.unpack_from(">64H", body, p + 1)
            p += 129
        else:
            table = tuple(body[p + 1:p + 65])
            if len(table) != 64:
                raise ValueError("a DQT table holds %d of its 64 entries"
                                 % len(table))
            j.qt[tq] = table
            p += 65


def _dht(j, body):
    p = 0
    while p < len(body):
        tc, th = body[p] >> 4, body[p] & 15
        counts = body[p + 1:p + 17]
        total = sum(counts)
        values = body[p + 17:p + 17 + total]
        if len(counts) < 16 or len(values) < total:
            raise ValueError("a DHT table declares %d codes and the segment "
                             "holds %d" % (total, len(values)))
        (j.ac if tc else j.dc)[th] = _build_huffman(counts, values)
        p += 17 + total


class _Bits(object):
    """Entropy-coded bytes with stuffing removed; reads MSB first."""
    __slots__ = ("data", "pos", "buf", "cnt")

    def __init__(self, data):
        self.data = data
        self.pos = 0
        self.buf = 0
        self.cnt = 0

    def bit(self):
        if not self.cnt:
            if self.pos < len(self.data):
                self.buf = self.data[self.pos]
            else:
                self.buf = 0xFF                 # T.81 pads with 1-bits
            self.pos += 1
            self.cnt = 8
        self.cnt -= 1
        return (self.buf >> self.cnt) & 1

    def receive(self, s):
        v = 0
        for _ in range(s):
            v = (v << 1) | self.bit()
        return v

    def huff(self, table):
        code = 0
        for length in range(1, 17):
            code = (code << 1) | self.bit()
            val = table.get((length, code))
            if val is not None:
                return val
        raise ValueError("a Huffman code longer than 16 bits")


def _extend(v, s):
    return v - (1 << s) + 1 if s and v < (1 << (s - 1)) else v


def _intervals(raw):
    """Split a scan's bytes at RST markers and remove FF 00 stuffing."""
    out = []
    cur = bytearray()
    i, n = 0, len(raw)
    while i < n:
        b = raw[i]
        if b == 0xFF and i + 1 < n:
            nxt = raw[i + 1]
            if nxt == 0:
                cur.append(0xFF)
                i += 2
                continue
            if 0xD0 <= nxt <= 0xD7:
                out.append(bytes(cur))
                cur = bytearray()
                i += 2
                continue
        cur.append(b)
        i += 1
    out.append(bytes(cur))
    return out


def _idct(coef):
    """8x8 dequantized coefficients (row-major) -> 64 samples, level-shifted
    and clamped."""
    if not any(coef[1:]):
        v = int(round(coef[0] / 8.0 + 128))
        return [0 if v < 0 else 255 if v > 255 else v] * 64
    rows = []
    for v in range(8):
        r = coef[v * 8:v * 8 + 8]
        if any(r):
            rows.append([sum(r[u] * _COS[x][u] for u in range(8) if r[u])
                         for x in range(8)])
        else:
            rows.append(None)
    out = [0] * 64
    for y in range(8):
        cy = _COS[y]
        for x in range(8):
            s = 0.0
            for v in range(8):
                rv = rows[v]
                if rv is not None:
                    s += cy[v] * rv[x]
            p = int(round(s + 128))
            out[y * 8 + x] = 0 if p < 0 else 255 if p > 255 else p
    return out


def decode_jpeg(j):
    """RGBA8888 row-major for a parsed `Jpeg`, or raise ValueError."""
    if j.refusal:
        raise ValueError(j.refusal)
    hmax = max(c.h for c in j.components)
    vmax = max(c.v for c in j.components)
    mcux = (j.width + 8 * hmax - 1) // (8 * hmax)
    mcuy = (j.height + 8 * vmax - 1) // (8 * vmax)
    by_id = {}
    for c in j.components:
        c.blocks_w, c.blocks_h = mcux * c.h, mcuy * c.v
        c.plane = bytearray(c.blocks_w * 8 * c.blocks_h * 8)
        by_id[c.cid] = c
    for comps, _ss, _se, start, stop in j.scans:
        scomps = []
        for cid, td, ta in comps:
            c = by_id.get(cid)
            if c is None:
                raise ValueError("scan names component %d, which the frame "
                                 "does not declare" % cid)
            c.td, c.ta = td, ta
            scomps.append(c)
        intervals = _intervals(j.blob[start:stop])
        if len(scomps) == 1:
            c = scomps[0]
            bw = (int(math.ceil(j.width * c.h / float(hmax))) + 7) // 8
            bh = (int(math.ceil(j.height * c.v / float(vmax))) + 7) // 8
            units = [[(c, bx, by)] for by in range(bh) for bx in range(bw)]
        else:
            units = []
            for my in range(mcuy):
                for mx in range(mcux):
                    unit = []
                    for c in scomps:
                        for v in range(c.v):
                            for h in range(c.h):
                                unit.append((c, mx * c.h + h, my * c.v + v))
                    units.append(unit)
        # Every block costs at least two bits (a DC code and an AC code, each
        # at least one bit long), so a scan shorter than that is truncated --
        # and decoding it would spend minutes reading padding.
        blocks = sum(len(u) for u in units)
        have = 8 * sum(len(x) for x in intervals)
        if have < 2 * blocks:
            raise ValueError("the scan holds %d bits; its %d blocks need at "
                             "least %d" % (have, blocks, 2 * blocks))
        _decode_scan(j, scomps, units, intervals)
    return _to_rgba(j, hmax, vmax)


def _decode_scan(j, scomps, units, intervals):
    per = j.restart or len(units)
    for k, unit in enumerate(units):
        if k % per == 0:
            idx = k // per
            if idx >= len(intervals):
                raise ValueError("the scan ends before MCU %d" % k)
            bits = _Bits(intervals[idx])
            for c in scomps:
                c.pred = 0
        for c, bx, by in unit:
            dc = j.dc.get(c.td)
            ac = j.ac.get(c.ta)
            q = j.qt.get(c.tq)
            if dc is None or ac is None or q is None:
                raise ValueError("component %d names a table the file does "
                                 "not define" % c.cid)
            coef = [0] * 64
            s = bits.huff(dc)
            c.pred += _extend(bits.receive(s), s)
            coef[0] = c.pred * q[0]
            i = 1
            while i < 64:
                rs = bits.huff(ac)
                r, s = rs >> 4, rs & 15
                if s == 0:
                    if r != 15:
                        break
                    i += 16
                    continue
                i += r
                if i > 63:
                    raise ValueError("an AC run passes coefficient 63")
                coef[ZIGZAG[i]] = _extend(bits.receive(s), s) * q[i]
                i += 1
            if bx >= c.blocks_w or by >= c.blocks_h:
                continue
            samples = _idct(coef)
            stride = c.blocks_w * 8
            base = by * 8 * stride + bx * 8
            plane = c.plane
            for y in range(8):
                o = base + y * stride
                plane[o:o + 8] = bytes(samples[y * 8:y * 8 + 8])


def _to_rgba(j, hmax, vmax):
    w, h = j.width, j.height
    out = bytearray(w * h * 4)
    comps = j.components
    if len(comps) == 1:
        c = comps[0]
        stride = c.blocks_w * 8
        for y in range(h):
            row = c.plane[y * stride:y * stride + w]
            o = y * w * 4
            out[o:o + w * 4:4] = row
            out[o + 1:o + w * 4:4] = row
            out[o + 2:o + w * 4:4] = row
        out[3::4] = b"\xff" * (w * h)
        return bytes(out)
    ycc = j.adobe_transform != 0
    planes = []
    for c in comps:
        stride = c.blocks_w * 8
        xs = [x * c.h // hmax for x in range(w)]
        planes.append((c.plane, stride, xs, c.v))
    for y in range(h):
        rows = []
        for plane, stride, xs, cv in planes:
            sy = y * cv // vmax
            base = sy * stride
            rows.append([plane[base + sx] for sx in xs])
        a, b, cc = rows
        o = y * w * 4
        for x in range(w):
            if ycc:
                yy, cb, cr = a[x], b[x] - 128, cc[x] - 128
                r = yy + 1.402 * cr
                g = yy - 0.344136 * cb - 0.714136 * cr
                bl = yy + 1.772 * cb
            else:
                r, g, bl = a[x], b[x], cc[x]
            r, g, bl = int(round(r)), int(round(g)), int(round(bl))
            out[o] = 0 if r < 0 else 255 if r > 255 else r
            out[o + 1] = 0 if g < 0 else 255 if g > 255 else g
            out[o + 2] = 0 if bl < 0 else 255 if bl > 255 else bl
            out[o + 3] = 255
            o += 4
    return bytes(out)


@register
class JpegCodec(Codec):
    name = "jpeg"
    title = "JPEG image"
    # **Content only, no extension.** `core.role` files `.jpg` as foreign, and
    # `test_role` holds that an extension a codec declares is content. The
    # rule, 2026-10-23: a JPEG a game ships is content, a stray file is not;
    # the corpus's only two are the coverdisc launcher's title panel on the
    # Burnout 3 Xbox demo discs (`formatregistry` `.jpg`), so `.jpg` stays
    # foreign. The signature identifies every JPEG whatever its name.
    ext = ()
    magic = b"\xff\xd8\xff"
    platform = "any"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_jpeg(blob)

    def validate(self, obj, ctx=None):
        c = Checker("jpeg")
        c.warn(not obj.refusal, "PIXELS_NOT_DECODED", obj.refusal,
               "jpeg.t81")
        c.warn(any(s.marker == 0xD9 for s in obj.segments), "NO_EOI",
               "no end-of-image marker", "jpeg.t81")
        c.warn(obj.end >= obj.length, "TRAILING",
               "%d bytes follow the end-of-image marker"
               % (obj.length - obj.end), "jpeg.t81")
        c.count("segments", len(obj.segments))
        c.count("scans", len(obj.scans))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        for i, s in enumerate(obj.segments):
            led.own(s.offset, min(s.length, len(blob) - s.offset),
                    "jpeg/%d/%s" % (i, s.name), claim="jpeg.t81")
        return led.seal(reason=spans_mod.UNKNOWN, owner="jpeg/(other)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "JPEG image", kind=outline.CONTAINER, offset=0, size=obj.length,
            grade=provenance.OBS, claim="jpeg.t81",
            detail="%dx%d %s" % (obj.width, obj.height, obj.frame_name),
            fields=[("width", obj.width), ("height", obj.height),
                    ("frame", obj.frame_name),
                    ("precision", obj.precision),
                    ("components", ", ".join(
                        "%d (%dx%d)" % (c.cid, c.h, c.v)
                        for c in obj.components)),
                    ("JFIF", obj.jfif or "-"),
                    ("restart interval", obj.restart),
                    ("pixels", "decoded" if not obj.refusal
                     else "not decoded -- %s" % obj.refusal)], obj=obj)
        for s in obj.segments:
            root.add(OutlineNode(s.name, kind=outline.LEAF, offset=s.offset,
                                 size=s.length, claim="jpeg.t81",
                                 detail="%d bytes" % s.length))
        return root

    def previews(self, obj, ctx=None):
        note = obj.refusal
        rgba = None
        if not note:
            try:
                rgba = decode_jpeg(obj)
            except ValueError as exc:
                note = "the scan did not decode: %s" % exc
        return {preview.IMAGE: [preview.ImageTrack(
            "image", width=obj.width, height=obj.height, rgba=rgba,
            note=note, obj=obj)]}

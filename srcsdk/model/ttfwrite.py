"""srcsdk.model.ttfwrite — a TrueType font traced from glyph bitmaps.

A convenience export for bitmap fonts: every ink pixel becomes a square of
outline, merged into rectilinear contours. One way only; the round-trip
format is `model.fontpair`. Deterministic and standard-library-only.

Since 2026-11-15 an antialiased bitmap can be traced along its half-coverage
line instead (`smooth=True`, `_smooth_contours`): squares turn every soft
edge into a staircase, which is what the first exports showed.

Written 2026-11-13. Windows refused its first output;
the cause was two missing name records (3 and 5), added here, and
`tests/test_ttfwrite` now loads the font through GDI.


This module performs no file I/O. Glyph indexes in reports include .notdef at 0.
"""

import operator
import struct


class Glyph:
    """A top-down, row-major coverage bitmap with integer pixel metrics."""

    def __init__(self, code, width, height, coverage, xoffset=0, yoffset=0,
                 advance=None, xscale=1):
        #: Whole factor the outline is stretched across by: an atlas stored
        #: squeezed is drawn wide. Offsets and the advance are given already
        #: stretched; only the bitmap's own columns are multiplied.
        self.xscale = xscale
        #: The glyph's own pixels as PNG bytes, `width * xscale` by
        #: `height`, for the color strike; None for no bitmap.
        self.png = None
        self.code = code
        self.width = width
        self.height = height
        self.coverage = coverage
        self.xoffset = xoffset
        self.yoffset = yoffset
        self.advance = width if advance is None else advance


def _pack(fmt, *values):
    return struct.pack('>' + fmt, *values)


def _integer(value, label):
    try:
        return operator.index(value)
    except TypeError:
        raise ValueError(f'{label} must be an integer.') from None


def _range(value, low, high, label):
    if not low <= value <= high:
        raise ValueError(f'{label} must be in {low}..{high}; got {value}.')
    return value


def _pad(data):
    return data + b'\0' * (-len(data) % 4)


def _checksum(data):
    data = _pad(data)
    return sum(v[0] for v in struct.iter_unpack('>I', data)) & 0xffffffff


def _contours(width, height, coverage, threshold):
    # Boundary edges run clockwise in bitmap coordinates (ink on the right).
    # At diagonal-only contacts, take the right turn: each pixel region keeps
    # its own contour instead of making a self-intersecting figure eight.
    if width == 0 or height == 0:
        return []
    ink = {(x, y) for y in range(height) for x in range(width)
           if coverage[y * width + x] >= threshold}
    edges = set()
    for x, y in ink:
        if (x, y - 1) not in ink:
            edges.add(((x, y), (x + 1, y)))
        if (x + 1, y) not in ink:
            edges.add(((x + 1, y), (x + 1, y + 1)))
        if (x, y + 1) not in ink:
            edges.add(((x + 1, y + 1), (x, y + 1)))
        if (x - 1, y) not in ink:
            edges.add(((x, y + 1), (x, y)))
    directions = {(1, 0): 0, (0, 1): 1, (-1, 0): 2, (0, -1): 3}
    outgoing = {}
    for a, b in edges:
        outgoing.setdefault(a, []).append(b)
    # Fix the successor using ALL edges before tracing. This also makes
    # ambiguous vertices independent of which contour is visited first.
    successor = {}
    turn_priority = {1: 0, 0: 1, 3: 2, 2: 3}
    for a, b in edges:
        incoming = directions[(b[0] - a[0], b[1] - a[1])]
        def priority(c):
            direction = directions[(c[0] - b[0], c[1] - b[1])]
            return turn_priority[(direction - incoming) % 4]
        successor[(a, b)] = (b, min(outgoing[b], key=priority))
    result = []
    # Sort once, rather than repeatedly finding the minimum of a shrinking set.
    for start in sorted(edges):
        if start not in edges:
            continue
        points = []
        edge = start
        while True:
            edges.remove(edge)
            points.append(edge[0])
            edge = successor[edge]
            if edge == start:
                break
        corners = []
        for i, b in enumerate(points):
            a, c = points[i - 1], points[(i + 1) % len(points)]
            if (b[0] - a[0]) * (c[1] - b[1]) != (b[1] - a[1]) * (c[0] - b[0]):
                corners.append(b)
        result.append(corners)
    return result


def _smooth_contours(width, height, coverage, threshold):
    """Contours along the line where the coverage crosses `threshold`.

    For an antialiased bitmap: a pixel's coverage is how much of it the
    original outline filled, so the outline ran where the coverage, read as
    a surface through the pixel centers, passes the half level. Marching
    squares over that surface, each crossing placed by linear interpolation
    between its two samples, gives the edge back at sub-pixel positions
    where `_contours` gives a staircase. Points are in bitmap coordinates
    (pixel centers at +0.5), same direction as `_contours` (ink on the
    right, y down). A cell whose diagonal corners alone are ink is joined
    when the mean of its four samples is ink and split when it is not.

    Not for a bitmap with hard edges: with only two levels every crossing
    sits halfway, and each pixel corner comes out cut at 45 degrees.
    """
    if width == 0 or height == 0:
        return []
    level = threshold - 0.5          # so a sample is never exactly on it

    def value(i, j):
        if 0 <= i < width and 0 <= j < height:
            return coverage[j * width + i]
        return 0

    def cross(a, b):
        (ai, aj), (bi, bj) = a, b
        va, vb = value(ai, aj), value(bi, bj)
        t = (level - va) / float(vb - va)
        return (ai + 0.5 + t * (bi - ai), aj + 0.5 + t * (bj - aj))

    follows = {}                     # edge key -> next edge key
    points = {}
    for j in range(-1, height):
        for i in range(-1, width):
            tl, tr = value(i, j) >= threshold, value(i + 1, j) >= threshold
            bl = value(i, j + 1) >= threshold
            br = value(i + 1, j + 1) >= threshold
            case = tl * 8 + tr * 4 + br * 2 + bl
            if case in (0, 15):
                continue
            edge = {"T": ("h", i, j), "B": ("h", i, j + 1),
                    "L": ("v", i, j), "R": ("v", i + 1, j)}
            ends = {"T": ((i, j), (i + 1, j)), "B": ((i, j + 1), (i + 1, j + 1)),
                    "L": ((i, j), (i, j + 1)), "R": ((i + 1, j), (i + 1, j + 1))}
            if case in (5, 10):
                mean = (value(i, j) + value(i + 1, j) + value(i, j + 1)
                        + value(i + 1, j + 1)) / 4.0
                joined = mean >= threshold
                if case == 5:
                    pairs = ("LT", "RB") if joined else ("RT", "LB")
                else:
                    pairs = ("TR", "BL") if joined else ("TL", "BR")
            else:
                pairs = (_MARCH[case],)
            for a, b in pairs:
                follows[edge[a]] = edge[b]
                for side in (a, b):
                    if edge[side] not in points:
                        points[edge[side]] = cross(*ends[side])
    result = []
    for start in sorted(follows):
        if start not in follows:
            continue
        loop, key = [], start
        while key in follows:
            loop.append(points[key])
            key = follows.pop(key)
        kept = []
        for n, b in enumerate(loop):
            a, c = loop[n - 1], loop[(n + 1) % len(loop)]
            bend = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
            if abs(bend) > 1e-3:
                kept.append(b)
        if len(kept) >= 3:
            result.append(kept)
    return result


#: Marching squares: corner bits TL 8, TR 4, BR 2, BL 1; the segment goes
#: from the first edge to the second with the ink on its right (y down).
_MARCH = {1: "LB", 2: "BR", 4: "RT", 8: "TL", 3: "LR", 12: "RL", 6: "BT",
          9: "TB", 7: "LT", 11: "TR", 13: "RB", 14: "BL"}


def _color_strike(bitmaps, line_height, base):
    """`(CBDT, CBLC)` for one strike at `line_height` pixels per em, or None.

    `bitmaps[gid - 1]` is None or `(png, width, height, bearing x, bearing
    y, advance)` in pixels, bearing y from the baseline up to the bitmap's
    top. Image format 17 (small metrics, then PNG), index format 1, one
    index subtable over every glyph; a glyph without a bitmap has an empty
    entry. None when nothing has a bitmap or a figure does not fit the
    format's bytes (255 pixels a side, bearings in a signed byte).
    """
    if not any(bitmaps) or not 0 < line_height <= 255 or base > 127:
        return None
    cbdt = bytearray(_pack('HH', 3, 0))
    offsets, widest = [], 0
    for item in bitmaps:
        offsets.append(len(cbdt) - 4)
        if not item:
            continue
        png, width, height, bx, by, advance = item
        if not (0 < width <= 255 and 0 < height <= 255 and -128 <= bx <= 127
                and -128 <= by <= 127 and 0 <= advance <= 255):
            return None
        widest = max(widest, width)
        cbdt += _pack('BBbbB', height, width, bx, by, advance)
        cbdt += _pack('I', len(png)) + png
    offsets.append(len(cbdt) - 4)
    count = len(bitmaps)
    index = (_pack('HHI', 1, count, 8) + _pack('HHI', 1, 17, 4)
             + _pack('I' * len(offsets), *offsets))
    desc = base - line_height
    line = _pack('bbBbbbbbbbbb', base, max(-128, desc), widest, 1, 0, 0,
                 0, 0, base, max(-128, desc), 0, 0)
    cblc = (_pack('HHI', 3, 0, 1) + _pack('IIII', 56, len(index), 1, 0)
            + line + line + _pack('HHBBBb', 1, count, line_height,
                                  line_height, 32, 1) + index)
    return bytes(cbdt), cblc


def _glyph_data(contours, label):
    if not contours:
        return b'', (0, 0, 0, 0), 0
    points = [point for contour in contours for point in contour]
    _range(len(contours), 0, 32767, label + ' contour count')
    _range(len(points), 0, 65535, label + ' point count')
    bbox = (min(x for x, y in points), min(y for x, y in points),
            max(x for x, y in points), max(y for x, y in points))
    for coordinate in bbox:
        _range(coordinate, -32768, 32767, label + ' outline coordinate')
    ends, count = [], 0
    for contour in contours:
        count += len(contour)
        ends.append(count - 1)
    dx, dy = [], []
    last_x = last_y = 0
    for x, y in points:
        dx.append(_range(x - last_x, -32768, 32767, label + ' x delta'))
        dy.append(_range(y - last_y, -32768, 32767, label + ' y delta'))
        last_x, last_y = x, y
    data = (_pack('h4h', len(contours), *bbox)
            + _pack('H' * len(ends), *ends) + _pack('H', 0)
            + b'\x01' * len(points)  # On-curve, signed 16-bit x and y deltas.
            + _pack('h' * len(dx), *dx) + _pack('h' * len(dy), *dy))
    return _pad(data), bbox, len(points)


def _cmap4(mapping):
    items = sorted((code, gid) for code, gid in mapping.items() if code <= 0xffff)
    runs = []
    for code, gid in items:
        if runs and code == runs[-1][-1][0] + 1:
            runs[-1].append((code, gid))
        else:
            runs.append([(code, gid)])
    if not items or items[-1][0] != 0xffff:
        runs.append([(0xffff, 0)])
    n = len(runs)
    ends, starts, deltas, offsets, array = [], [], [], [], []
    for i, run in enumerate(runs):
        starts.append(run[0][0])
        ends.append(run[-1][0])
        delta = (run[0][1] - run[0][0]) & 0xffff
        if all((gid - code) & 0xffff == delta for code, gid in run):
            deltas.append(delta)
            offsets.append(0)
        else:
            deltas.append(0)
            offsets.append(2 * (n - i + len(array)))
            array.extend(gid for code, gid in run)
    length = 16 + 8 * n + 2 * len(array)
    if length > 65535:
        raise ValueError('The BMP cmap format 4 exceeds its 65535-byte table limit.')
    power = 1 << (n.bit_length() - 1)
    data = _pack('7H', 4, length, 0, 2 * n, 2 * power,
                 power.bit_length() - 1, 2 * n - 2 * power)
    for values in (ends, [0], starts, deltas, offsets, array):
        data += _pack('H' * len(values), *values)
    return data


def _cmap(mapping):
    bmp = _cmap4(mapping)
    records = [(0, 3, bmp), (3, 1, bmp)]
    if any(code > 0xffff for code in mapping):
        groups = []
        for code, gid in sorted(mapping.items()):
            if groups and code == groups[-1][1] + 1 and gid == groups[-1][2] + code - groups[-1][0]:
                groups[-1][1] = code
            else:
                groups.append([code, code, gid])
        wide = _pack('HHIII', 12, 0, 16 + 12 * len(groups), 0, len(groups))
        wide += b''.join(_pack('III', *group) for group in groups)
        records += [(0, 4, wide), (3, 10, wide)]
    records.sort(key=lambda r: r[:2])
    offset = 4 + 8 * len(records)
    directory, payload, seen = b'', b'', {}
    for platform, encoding, data in records:
        if data not in seen:
            seen[data] = offset + len(payload)
            payload += data
        directory += _pack('HHI', platform, encoding, seen[data])
    return _pack('HH', 0, len(records)) + directory + payload


def _name(family, style):
    full = family + ' ' + style
    psname = ''.join(c for c in family + '-' + style
                     if c.isascii() and (c.isalnum() or c == '-'))[:63] or 'BitmapFont'
    # Windows (GDI) refuses a font without a unique identifier (3) and a
    # version string (5): measured 2026-11-13 with AddFontMemResourceEx, which
    # accepted the same font once these two records were added.
    names = {1: family, 2: style, 3: full + ' (pixel trace)', 4: full,
             5: 'Version 1.0', 6: psname}
    records, storage = [], b''
    for platform, encoding, language, codec in ((1, 0, 0, 'mac_roman'),
                                               (3, 1, 0x409, 'utf-16-be')):
        for name_id, value in names.items():
            data = value.encode(codec, errors='replace')
            if len(data) > 65535 or len(storage) + len(data) > 65535:
                raise ValueError('The name table strings exceed the 65535-byte storage limit.')
            records.append(_pack('6H', platform, encoding, language, name_id,
                                 len(data), len(storage)))
            storage += data
    return _pack('HHH', 0, len(records), 6 + 12 * len(records)) + b''.join(records) + storage


def _kern(kerning, mapping, scale):
    pairs = {}
    for first, second, pixels in kerning:
        if first in mapping and second in mapping:
            amount = _integer(pixels, 'Kerning adjustment') * scale
            pairs[(mapping[first], mapping[second])] = _range(amount, -32768, 32767, 'Kerning adjustment')
    if not pairs:
        return None
    n = len(pairs)
    if 14 + 6 * n > 65535:
        raise ValueError('The kern format 0 subtable exceeds its 65535-byte length limit.')
    power = 1 << (n.bit_length() - 1)
    return (_pack('HH', 0, 1) + _pack('7H', 0, 14 + 6 * n, 1, n,
                                     6 * power, power.bit_length() - 1, 6 * (n - power))
            + b''.join(_pack('HHh', a, b, value) for (a, b), value in sorted(pairs.items())))


def build(family, glyphs, line_height, base, kerning=(), style='Regular',
          threshold=128, units_per_pixel=None, smooth=False):
    """Return a TrueType font as bytes; see build_report for scale and reports.

    By default unitsPerEm is 1024 and the integer pixel scale is
    max(1, 1024 // line_height), fitting a line in 1024 units when possible.
    With an explicit positive integer units_per_pixel, that scale is used
    unchanged and unitsPerEm is clamp(line_height * units_per_pixel, 16, 16384).
    Pixel-grid alignment depends on font size * scale / unitsPerEm being an
    integer; line_height multiples guarantee it only when that ratio permits.
    """
    return build_report(family, glyphs, line_height, base, kerning, style,
                        threshold, units_per_pixel, smooth)[0]


def build_report(family, glyphs, line_height, base, kerning=(), style='Regular',
                 threshold=128, units_per_pixel=None, smooth=False):
    """Return (font_bytes, report), using the scale documented in build.

    All sizes, offsets, advances, and kerning amounts are integer pixels.
    line_height is positive; base is in 0..line_height; threshold is in 0..255.
    There may be at most 65,534 input glyphs, plus the generated empty .notdef.
    Report indexes are font glyph indexes (the first input glyph has index 1).
    unmapped_glyph_indexes includes None codes, controls U+0000..U+001F, and
    later duplicates. duplicate_codes is sorted and unique, including repeated
    control codes. control_glyph_indexes lists every suppressed control glyph.
    Missing kerning endpoints are ignored; the last repeated pair wins.
    Unrepresentable TrueType fields and table sizes raise ValueError.
    Macintosh names replace characters unavailable in Mac Roman with '?'.
    """
    line_height = _integer(line_height, 'line_height')
    if line_height <= 0:
        raise ValueError('line_height must be positive.')
    base = _range(_integer(base, 'base'), 0, line_height, 'base')
    threshold = _range(_integer(threshold, 'threshold'), 0, 255, 'threshold')
    if not isinstance(family, str) or not family or not isinstance(style, str) or not style:
        raise ValueError('Family and style must be nonempty strings.')
    if units_per_pixel is None:
        scale, upem = max(1, 1024 // line_height), 1024
    else:
        scale = _integer(units_per_pixel, 'units_per_pixel')
        if scale <= 0:
            raise ValueError('units_per_pixel must be positive.')
        upem = max(16, min(16384, line_height * scale))
    asc = _range(base * scale, -32768, 32767, 'Ascender')
    desc = _range((base - line_height) * scale, -32768, 32767, 'Descender')
    report = {'unmapped_glyph_indexes': [], 'duplicate_codes': [],
              'control_glyph_indexes': [], 'units_per_pixel': scale,
              'units_per_em': upem}
    mapping, seen_codes, duplicate_codes = {}, set(), set()
    chunks, locations, boxes = [], [0, 0], [(0, 0, 0, 0)]
    metrics = [(min(65535, max(1, line_height // 2) * scale), 0)]
    max_points = max_contours = 0
    bitmaps = []
    for gid, glyph in enumerate(glyphs, 1):
        label = f'Glyph {gid} (input index {gid - 1})'
        if gid > 65534:
            raise ValueError(f'{label} exceeds the limit of 65,534 input glyphs.')
        width = _integer(glyph.width, label + ' width')
        height = _integer(glyph.height, label + ' height')
        if width < 0 or height < 0:
            raise ValueError(f'{label} has a negative bitmap size ({width} by {height}).')
        if not isinstance(glyph.coverage, bytes):
            raise ValueError(f'{label} coverage must be bytes.')
        if len(glyph.coverage) != width * height:
            raise ValueError(f'{label} coverage length {len(glyph.coverage)} does not equal width*height ({width * height}).')
        code = glyph.code
        if code is not None:
            code = _range(_integer(code, label + ' code'), 0, 0x10ffff, label + ' code')
            duplicate = code in seen_codes
            if duplicate:
                duplicate_codes.add(code)
            seen_codes.add(code)
            if code < 32:
                report['control_glyph_indexes'].append(gid)
            if not duplicate and code >= 32:
                mapping[code] = gid
            else:
                report['unmapped_glyph_indexes'].append(gid)
        else:
            report['unmapped_glyph_indexes'].append(gid)
        xoff = _integer(glyph.xoffset, label + ' xoffset')
        yoff = _integer(glyph.yoffset, label + ' yoffset')
        advance = _range(_integer(glyph.advance, label + ' advance') * scale,
                         0, 65535, label + ' scaled advance')
        xscale = _integer(getattr(glyph, 'xscale', 1), label + ' xscale')
        if xscale < 1:
            raise ValueError(f'{label} xscale must be at least 1.')
        png = getattr(glyph, 'png', None)
        bitmaps.append((png, width * xscale, height, xoff, base - yoff,
                        _integer(glyph.advance, label + ' advance'))
                       if png and width and height else None)
        trace = _smooth_contours if smooth else _contours
        contours = [[(int(round((x * xscale + xoff) * scale)),
                      int(round((base - yoff - y) * scale)))
                     for x, y in contour]
                    for contour in trace(width, height, glyph.coverage, threshold)]
        # Rounding to font units can fold a tiny smooth contour flat.
        contours = [c for c in contours
                    if len(set(c)) >= 3] if smooth else contours
        data, bbox, count = _glyph_data(contours, label)
        chunks.append(data)
        locations.append(locations[-1] + len(data))
        boxes.append(bbox)
        metrics.append((advance, bbox[0]))
        max_points = max(max_points, count)
        max_contours = max(max_contours, len(contours))
    report['duplicate_codes'] = sorted(duplicate_codes)
    num_glyphs = len(metrics)
    nonempty = [box for box in boxes if box[0] != box[2] and box[1] != box[3]]
    bbox = ((min(b[0] for b in nonempty), min(b[1] for b in nonempty),
             max(b[2] for b in nonempty), max(b[3] for b in nonempty))
            if nonempty else (0, 0, 0, 0))
    bold, italic = 'bold' in style.lower(), 'italic' in style.lower() or 'oblique' in style.lower()
    fixed_pitch = len({advance for advance, lsb in metrics}) == 1
    mac_style = int(bold) | (int(italic) << 1)
    selection = (int(bold) << 5) | int(italic) | (0 if bold or italic else 64) | 128
    # 1970-01-01 in seconds since the TrueType epoch (1904), never wall time.
    timestamp = 2082844800
    tables = {
        b'cmap': _cmap(mapping), b'glyf': b''.join(chunks),
        b'loca': _pack('I' * len(locations), *locations),
        b'hmtx': b''.join(_pack('Hh', *metric) for metric in metrics),
        b'head': _pack('IIIIHHQQ4hHHhhh', 0x10000, 0x10000, 0, 0x5f0f3cf5,
                       3, upem, timestamp, timestamp, *bbox, mac_style, 8, 2, 1, 0),
        b'maxp': _pack('I14H', 0x10000, num_glyphs, max_points, max_contours,
                       0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0),
        b'name': _name(family, style),
        b'post': _pack('IIhhIIIII', 0x30000, 0, -max(1, scale), max(1, scale),
                       int(fixed_pitch), 0, 0, 0, 0),
    }
    strike = _color_strike(bitmaps, line_height, base)
    if strike and upem == line_height * scale:
        tables[b'CBDT'], tables[b'CBLC'] = strike
        report['color_strike_ppem'] = line_height
    min_lsb = min(lsb for advance, lsb in metrics)
    min_rsb = min(advance - box[2] for (advance, lsb), box in zip(metrics, boxes))
    extent = max(box[2] for box in boxes)
    for value in (min_lsb, min_rsb, extent):
        _range(value, -32768, 32767, 'Horizontal header metric')
    tables[b'hhea'] = _pack('IhhhH' + 'h' * 11 + 'H', 0x10000, asc, desc, 0,
                           max(a for a, lsb in metrics), min_lsb, min_rsb, extent,
                           1, 0, 0, 0, 0, 0, 0, 0, num_glyphs)
    average = sum(a for a, lsb in metrics[1:]) // max(1, num_glyphs - 1)
    _range(average, 0, 32767, 'Average character width')
    first = min(mapping, default=0xffff)
    last = max(mapping, default=0xffff)
    unicode_ranges = [0, 0, 0, 0]
    for bit, low, high in ((0, 0, 127), (1, 128, 255), (2, 256, 383),
                           (3, 384, 591), (7, 880, 1023), (9, 1024, 1279),
                           (57, 0x10000, 0x10ffff)):
        if any(low <= code <= high for code in mapping):
            unicode_ranges[bit // 32] |= 1 << (bit % 32)
    def character_top(code, fallback):
        return max(0, boxes[mapping[code]][3]) if code in mapping else fallback
    os2 = _pack('HhHHH', 4, average, 700 if bold else 400, 5, 0)
    os2 += _pack('11h', upem // 2, upem // 2, 0, upem // 5,
                 upem // 2, upem // 2, 0, upem // 3, max(1, scale), asc // 3, 0)
    os2 += bytes((2, 0, 8 if bold else 5, 9 if fixed_pitch else 0,
                  0, 0, 0, 0, 0, 0))
    os2 += _pack('4I', *unicode_ranges) + b'NONE'
    os2 += _pack('HHHhhhHH', selection, min(first, 65535), min(last, 65535),
                 asc, desc, 0, max(asc, bbox[3], 0), max(-desc, -bbox[1], 0))
    os2 += _pack('IIhhHHH', int(all(c in mapping for c in range(32, 127))), 0,
                 character_top(ord('x'), asc // 2), character_top(ord('H'), asc * 7 // 10),
                 0, 32 if 32 in mapping else 0, 1)
    tables[b'OS/2'] = os2
    kern = _kern(kerning, mapping, scale)
    if kern is not None:
        tables[b'kern'] = kern
    n = len(tables)
    power = 1 << (n.bit_length() - 1)
    header = _pack('IHHHH', 0x10000, n, power * 16, power.bit_length() - 1, (n - power) * 16)
    offset = 12 + 16 * n
    directory, payload, offsets = b'', b'', {}
    for tag, data in sorted(tables.items()):
        offsets[tag] = offset + len(payload)
        directory += tag + _pack('III', _checksum(data), offsets[tag], len(data))
        payload += _pad(data)
    font = bytearray(header + directory + payload)
    adjustment = (0xb1b0afba - _checksum(font)) & 0xffffffff
    struct.pack_into('>I', font, offsets[b'head'] + 8, adjustment)
    return bytes(font), report

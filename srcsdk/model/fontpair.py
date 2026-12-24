"""srcsdk.model.fontpair — a neutral bitmap font, and its exchange as a BMFont pair.

The model every native font layout is converted to (`model.fontexchange`), and
its serialization as a pair bitmap-font editors read and write: an AngelCode
BMFont text `.fnt`, PNG atlas pages, and a `.srcfont.json` sidecar holding what
BMFont cannot express, so a native file can be rebuilt exactly. An edit made
in an editor wins over the sidecar for the fields it touches, and every such
field is reported.

Written 2026-11-13.

No file I/O is performed. Metrics round to nearest integer, with ties away from
zero (never half-even). Boxes use floor(near), ceil(far) - floor(near), including
zero-size boxes at fractional coordinates. The sidecar restores exact values
field by field. Its list order also preserves the native glyph order.

BMFont has no stable slot identifier. After matching written IDs, a changed ID
is recognized only by a unique unchanged page/metric signature on both sides.
An indistinguishable deletion plus addition necessarily looks like reassignment.
Other unmatched records are removals/additions; sidecar indexes are never reused.

Opaque JSON data must be a finite JSON tree (string keys, lists, no tuples).
Synthetic IDs must fit U+F0000..U+FFFFD and must not collide with any real code.
Such collisions are refused rather than silently changing the specified IDs.
"""

from dataclasses import dataclass, field
import hashlib
import json
import math
import re


METRICS = ("x", "y", "width", "height", "xoffset", "yoffset", "xadvance")


@dataclass
class Page:
    name: str
    width: int
    height: int
    rgba: bytes

    def __repr__(self):
        return (f"Page(name={self.name!r}, width={self.width!r}, height={self.height!r}, "
                f"rgba=<{len(self.rgba)} bytes>)")


@dataclass
class Glyph:
    index: int
    code: int | None
    page: int
    x: float
    y: float
    width: float
    height: float
    xoffset: float
    yoffset: float
    xadvance: float
    native: dict = field(default_factory=dict)


@dataclass
class Kerning:
    first: int
    second: int
    amount: float


@dataclass
class Font:
    face: str
    size: int
    line_height: float
    base: float
    pages: list[Page]
    glyphs: list[Glyph]
    kernings: list[Kerning]
    layout: str = ""
    native: dict = field(default_factory=dict)
    source: dict = field(default_factory=dict)

    def check(self):
        """Raise a descriptive ValueError for invalid model data; return None."""
        if not isinstance(self.face, str) or not isinstance(self.layout, str):
            raise ValueError("Font face and layout must be strings.")
        _integer(self.size, "Font size")
        _number(self.line_height, "Font line_height")
        _number(self.base, "Font base")
        _opaque(self.native, "Font native")
        _opaque(self.source, "Font source")
        if not self.pages:
            raise ValueError("Font must contain at least one page.")
        for n, page in enumerate(self.pages):
            label = f"Page {n}"
            _safe_name(page.name, label + " name")
            _integer(page.width, label + " width", minimum=1)
            _integer(page.height, label + " height", minimum=1)
            if not isinstance(page.rgba, bytes) or len(page.rgba) != page.width * page.height * 4:
                raise ValueError(f"{label} rgba length must be width * height * 4 bytes.")
        indexes = set()
        for glyph in self.glyphs:
            label = f"Glyph {glyph.index}"
            _integer(glyph.index, label + " index", minimum=0)
            if glyph.index in indexes:
                raise ValueError(f"{label} has a duplicate index.")
            indexes.add(glyph.index)
            if glyph.code is not None:
                _code(glyph.code, label + " code")
            _integer(glyph.page, label + " page", minimum=0)
            if glyph.page >= len(self.pages):
                raise ValueError(f"{label} page {glyph.page} is out of range.")
            for key in METRICS:
                _number(getattr(glyph, key), label + " " + key)
            page = self.pages[glyph.page]
            if (min(glyph.x, glyph.y, glyph.width, glyph.height) < 0
                    or glyph.x + glyph.width > page.width
                    or glyph.y + glyph.height > page.height):
                raise ValueError(f"{label} box is outside page {glyph.page}.")
            _opaque(glyph.native, label + " native")
        for kerning in self.kernings:
            for index in (kerning.first, kerning.second):
                _integer(index, f"Kerning glyph {index} index", minimum=0)
                if index not in indexes:
                    raise ValueError(f"Kerning glyph {index} does not exist.")
            _number(kerning.amount, f"Kerning glyphs {kerning.first}, {kerning.second} amount")


def _integer(value, label, minimum=None):
    if type(value) is not int or (minimum is not None and value < minimum):
        raise ValueError(f"{label} must be an integer" +
                         (f" at least {minimum}." if minimum is not None else "."))
    return value


def _number(value, label):
    if type(value) not in (int, float) or (isinstance(value, float) and not math.isfinite(value)):
        raise ValueError(f"{label} must be a finite number.")
    return value


def _code(value, label):
    _integer(value, label, 0)
    if value > 0x10FFFF:
        raise ValueError(f"{label} must be a Unicode code point.")
    return value


def _safe_name(value, label):
    if (not isinstance(value, str) or not value or value in (".", "..")
            or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in value)
            or value.endswith((" ", "."))
            or value.split(".")[0].upper() in
            {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}):
        raise ValueError(f"{label} must be a file-safe basename.")


def _opaque(value, label):
    def visit(item):
        if item is None or type(item) in (str, bool, int):
            return
        if type(item) is float and math.isfinite(item):
            return
        if type(item) is list:
            for child in item:
                visit(child)
            return
        if type(item) is dict and all(type(k) is str for k in item):
            for child in item.values():
                visit(child)
            return
        raise ValueError(f"{label} must contain only finite JSON values with string keys.")
    if type(value) is not dict:
        raise ValueError(f"{label} must be a JSON object.")
    try:
        visit(value)
    except RecursionError as exc:
        raise ValueError(f"{label} must be an acyclic JSON object.") from exc


def _round(value):
    if type(value) is int:
        return value
    magnitude = abs(value)
    near = math.floor(magnitude)
    result = near + (magnitude - near >= 0.5)
    return -result if value < 0 else result


def _box(glyph):
    x, y = math.floor(glyph.x), math.floor(glyph.y)
    return x, y, math.ceil(glyph.x + glyph.width) - x, math.ceil(glyph.y + glyph.height) - y


def _written(glyph):
    result = dict(zip(METRICS[:4], _box(glyph)))
    result.update({key: _round(getattr(glyph, key)) for key in METRICS[4:]})
    result["page"] = glyph.page
    return result


def _sha(rgba):
    return hashlib.sha256(rgba).hexdigest()


_KEY = re.compile(r"([^\s=]+)\s*=\s*")
_INT = re.compile(r"[+-]?\d+\Z")


def parse_fnt(text):
    """Parse text (or UTF-8 bytes) into info/common dicts and record lists.

    `pages`, `chars`, and `kernings` are lists. Count records are retained as
    `chars_header` / `kernings_header`, but are not trusted. Unknown keys stay
    in their records; unknown line types are in `unknown` as (kind, dict) pairs.
    Unquoted integers become ints; other tokens stay strings. Quoted strings
    use JSON-style escapes, including escaped quotes and backslashes. Blank
    lines and whole-line # or ; comments are ignored. Malformed tokens fail.
    """
    if isinstance(text, bytes):
        try:
            text = text.decode("utf-8-sig")
        except UnicodeError as exc:
            raise ValueError("BMFont text must be UTF-8.") from exc
    if not isinstance(text, str):
        raise ValueError("BMFont text must be a string or bytes.")
    result = {"info": {}, "common": {}, "pages": [], "chars": [],
              "kernings": [], "unknown": []}
    for line_no, line in enumerate(text.lstrip("\ufeff").split("\n"), 1):
        line = line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        pieces = line.split(None, 1)
        kind, tail = pieces[0], pieces[1] if len(pieces) == 2 else ""
        values = {}
        position = 0
        while position < len(tail):
            if tail[position].isspace():
                position += 1
                continue
            match = _KEY.match(tail, position)
            if match is None:
                raise ValueError(f"BMFont line {line_no} contains a malformed key/value token.")
            key, position = match.group(1), match.end()
            if position == len(tail):
                raise ValueError(f"BMFont line {line_no} has no value for {key}.")
            if tail[position] == '"':
                try:
                    value, length = json.JSONDecoder().raw_decode(tail[position:])
                except ValueError as exc:
                    raise ValueError(f"BMFont line {line_no} has an invalid quoted string.") from exc
                position += length
                if position < len(tail) and not tail[position].isspace():
                    raise ValueError(f"BMFont line {line_no} needs whitespace after a quoted string.")
            else:
                end = position
                while end < len(tail) and not tail[end].isspace():
                    end += 1
                value = tail[position:end]
                value = int(value) if _INT.fullmatch(value) else value
                position = end
            values[key] = value
        if kind in ("info", "common"):
            result[kind].update(values)
        elif kind in ("chars", "kernings"):
            result[kind + "_header"] = values
        elif kind in ("page", "char", "kerning"):
            result[{"page": "pages", "char": "chars", "kerning": "kernings"}[kind]].append(values)
        else:
            result["unknown"].append((kind, values))
    return result


_ORDER = {
    "info": "face size bold italic charset unicode stretchH smooth aa padding spacing",
    "common": "lineHeight base scaleW scaleH pages packed",
    "page": "id file",
    "chars": "count",
    "char": "id x y width height xoffset yoffset xadvance page chnl",
    "kernings": "count",
    "kerning": "first second amount",
}


def format_fnt(data):
    """Format parse_fnt's dictionary as deterministic text with a final newline.

    Record list order is preserved; keys use canonical order then sorted extras.
    Counts are recomputed. Strings are quoted except padding/spacing tuples.
    Unknown line types are appended in their original order.
    """
    def line(kind, values):
        preferred = _ORDER.get(kind, "").split()
        keys = [key for key in preferred if key in values]
        keys += sorted(set(values) - set(keys))
        tokens = [kind]
        for key in keys:
            value = values[key]
            if isinstance(value, str):
                value = value if key in ("padding", "spacing") and re.fullmatch(r"-?\d+(,-?\d+)+", value) else json.dumps(value, ensure_ascii=False)
            else:
                _integer(value, f"BMFont {kind} {key}")
                value = str(value)
            tokens.append(f"{key}={value}")
        return " ".join(tokens)
    lines = [line("info", data["info"]), line("common", data["common"])]
    lines.extend(line("page", page) for page in data.get("pages", []))
    lines.append(line("chars", {**data.get("chars_header", {}), "count": len(data.get("chars", []))}))
    lines.extend(line("char", char) for char in data.get("chars", []))
    lines.append(line("kernings", {**data.get("kernings_header", {}), "count": len(data.get("kernings", []))}))
    lines.extend(line("kerning", kerning) for kerning in data.get("kernings", []))
    lines.extend(line(kind, values) for kind, values in data.get("unknown", []))
    return "\n".join(lines) + "\n"


def write_pair(font, name, png_encode):
    """Return named UTF-8 FNT/JSON and PNG bytes; the encoder must be deterministic.

    Chars are sorted by slot; the lowest index retains a duplicated real code.
    Common scaleW/H are maximum page dimensions (unequal page sizes are allowed).
    Original Page names and native list order are preserved in the sidecar.
    """
    font.check()
    _safe_name(name, "Pair name")
    ids, seen = {}, set()
    real_codes = {g.code for g in font.glyphs if g.code is not None}
    for glyph in sorted(font.glyphs, key=lambda g: g.index):
        code = glyph.code
        if code is None or code in seen:
            code = 0xF0000 + glyph.index
            if code > 0xFFFFD or code in real_codes or code in ids.values():
                raise ValueError(f"Glyph {glyph.index} synthetic ID is out of range or collides with a real code.")
        ids[glyph.index] = code
        seen.add(glyph.code)
    common = {"lineHeight": _round(font.line_height), "base": _round(font.base),
              "scaleW": max(p.width for p in font.pages),
              "scaleH": max(p.height for p in font.pages), "pages": len(font.pages), "packed": 0}
    data = {
        "info": {"face": font.face, "size": font.size, "bold": 0, "italic": 0,
                 "charset": "", "unicode": 1, "stretchH": 100, "smooth": 0,
                 "aa": 1, "padding": "0,0,0,0", "spacing": "0,0"},
        "common": common,
        "pages": [{"id": i, "file": f"{name}_{i}.png"} for i in range(len(font.pages))],
        "chars": [{"id": ids[g.index], **_written(g), "chnl": 15}
                  for g in sorted(font.glyphs, key=lambda g: g.index)],
        "kernings": [{"first": ids[k.first], "second": ids[k.second], "amount": _round(k.amount)}
                     for k in font.kernings],
    }
    sidecar = {
        "format": "srcfont", "version": 1, "layout": font.layout, "face": font.face,
        "native": font.native, "source": font.source,
        "line_height": font.line_height, "base": font.base, "written": common,
        "pages": [{"name": p.name, "width": p.width, "height": p.height, "sha256": _sha(p.rgba)} for p in font.pages],
        "glyphs": [{"index": g.index, "code": g.code, "unmapped": g.code is None,
                    "id": ids[g.index], "exact": {key: getattr(g, key) for key in METRICS},
                    "written": _written(g), "native": g.native} for g in font.glyphs],
        "kernings": [{"first": k.first, "second": k.second, "amount": k.amount,
                      "written": _round(k.amount)} for k in font.kernings],
    }
    files = {name + ".fnt": format_fnt(data).encode("utf-8")}
    for i, page in enumerate(font.pages):
        encoded = png_encode(page.width, page.height, page.rgba)
        if not isinstance(encoded, bytes):
            raise ValueError(f"Page {i} PNG encoder must return bytes.")
        files[f"{name}_{i}.png"] = encoded
    files[name + ".srcfont.json"] = (json.dumps(sidecar, ensure_ascii=False, sort_keys=True,
                                             indent=2, allow_nan=False) + "\n").encode("utf-8")
    return files


def read_pair(files, png_decode):
    """Read one .fnt with its PNGs and optional matching-basename sidecar.

    Existing glyphs retain sidecar order; additions follow FNT order, with new
    indexes above every historical index. Kerning records retain FNT order;
    repeated pairs match sidecar occurrences in order. Missing kerning endpoints
    (e.g., after glyph deletion) are dropped and reported. Sparse page IDs are
    normalized to list positions. Unknown FNT fields are parser-only metadata.
    Face and size always come from FNT; the sidecar has no original size to
    compare. Actual page records override the common page count. Only sidecar
    version 1 is supported. Restored metrics are validated together: a mixture
    of exact and edited fields that places a box outside a page is refused.
    """
    try:
        return _read_pair(files, png_decode)
    except (KeyError, TypeError, UnicodeError, OverflowError, RecursionError) as exc:
        raise ValueError(f"Invalid font pair data: {exc}.") from exc


def _read_pair(files, png_decode):
    fnts = sorted(key for key in files if key.lower().endswith(".fnt"))
    if not fnts:
        raise ValueError("No .fnt file was found.")
    if len(fnts) != 1:
        raise ValueError("More than one .fnt file was found.")
    filename = fnts[0]
    data = parse_fnt(files[filename])
    report = []
    side_name = filename[:-4] + ".srcfont.json"
    side = None
    if side_name in files:
        try:
            side = json.loads(files[side_name].decode("utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise ValueError("The sidecar must contain valid UTF-8 JSON.") from exc
        if not isinstance(side, dict) or side.get("format") != "srcfont":
            raise ValueError("The sidecar format must be srcfont.")
        if type(side.get("version")) is not int or side["version"] != 1:
            raise ValueError("The sidecar version is unsupported; only version 1 is supported.")
    else:
        report.append("No sidecar was found; all values come from the .fnt and PNG pages.")
    common, info = data["common"], data["info"]
    for key in ("lineHeight", "base", "scaleW", "scaleH", "pages"):
        _integer(common[key], "BMFont common " + key)
    _integer(info["size"], "BMFont info size")
    if not isinstance(info["face"], str):
        raise ValueError("BMFont face must be a string.")
    pages, page_ids = [], {}
    old_pages = side["pages"] if side else []
    for record in sorted(data["pages"], key=lambda p: p["id"]):
        page_id = _integer(record["id"], "Page ID", 0)
        if page_id in page_ids:
            raise ValueError(f"Page {page_id} has a duplicate ID.")
        reference = record["file"]
        _safe_name(reference, f"Page {page_id} filename")
        if reference not in files:
            raise ValueError(f"Page {page_id} file {reference!r} named by the .fnt is missing.")
        try:
            width, height, rgba = png_decode(files[reference])
        except Exception as exc:
            raise ValueError(f"Page {page_id} PNG could not be decoded: {exc}.") from exc
        old = old_pages[page_id] if page_id < len(old_pages) else None
        expected = (old["width"], old["height"]) if old else (common["scaleW"], common["scaleH"])
        if (width, height) != expected:
            report.append(f"Page {page_id} resized to {width} x {height}; PNG dimensions were used.")
        if old and _sha(rgba) != old["sha256"]:
            report.append(f"Page {page_id} pixels were edited; PNG pixels were used.")
        expected_file = f"{filename[:-4]}_{page_id}.png"
        name = old["name"] if old and reference == expected_file else reference
        if old and reference != expected_file:
            report.append(f"Page {page_id} name taken from the .fnt: {reference}.")
        page_ids[page_id] = len(pages)
        pages.append(Page(name, width, height, rgba))

    chars = data["chars"]
    by_id = {}
    for char in chars:
        code = _code(char["id"], "BMFont char ID")
        if code in by_id:
            raise ValueError(f"Glyph ID {code} appears more than once in the .fnt.")
        by_id[code] = char
        for key in (*METRICS, "page"):
            _integer(char[key], f"Glyph ID {code} {key}")
        if char["page"] not in page_ids:
            raise ValueError(f"Glyph ID {code} page {char['page']} is out of range.")
        page = pages[page_ids[char["page"]]]
        if min(char["x"], char["y"], char["width"], char["height"]) < 0 or char["x"] + char["width"] > page.width or char["y"] + char["height"] > page.height:
            raise ValueError(f"Glyph ID {code} box is outside page {char['page']}.")

    old_glyphs = side["glyphs"] if side else []
    old_ids, old_indexes = set(), set()
    for old in old_glyphs:
        _integer(old["index"], "Sidecar glyph index", 0)
        _code(old["id"], f"Sidecar glyph {old['index']} ID")
        if old["id"] in old_ids or old["index"] in old_indexes:
            raise ValueError(f"Sidecar glyph {old['index']} has a duplicate index or ID.")
        old_ids.add(old["id"])
        old_indexes.add(old["index"])
    matches = {old["index"]: by_id[old["id"]] for old in old_glyphs if old["id"] in by_id}
    unused_chars = [c for c in chars if c["id"] not in old_ids]
    unmatched_old = [o for o in old_glyphs if o["index"] not in matches]

    def signature(values):
        return tuple(values[key] for key in (*METRICS, "page"))

    old_signatures, new_signatures = {}, {}
    for old in unmatched_old:
        old_signatures.setdefault(signature(old["written"]), []).append(old)
    for char in unused_chars:
        new_signatures.setdefault(signature(char), []).append(char)
    for sig, olds in old_signatures.items():
        candidates = new_signatures.get(sig, [])
        if len(olds) == len(candidates) == 1:
            matches[olds[0]["index"]] = candidates[0]
    glyphs, id_to_index = [], {}

    def restored(value, written, exact, label):
        if value == written:
            return exact
        report.append(label + " taken from the .fnt.")
        return float(value)

    for old in old_glyphs:
        index = old["index"]
        if index not in matches:
            report.append(f"Glyph {index} removed from the .fnt.")
            continue
        char = matches[index]
        id_to_index[char["id"]] = index
        code = old["code"] if char["id"] == old["id"] else char["id"]
        if char["id"] != old["id"]:
            report.append(f"Glyph {index} code assigned from the .fnt ID {code}.")
        values = {key: restored(char[key], old["written"][key], old["exact"][key],
                                f"Glyph {index} {key}") for key in METRICS}
        if char["page"] != old["written"]["page"]:
            report.append(f"Glyph {index} page taken from the .fnt.")
        glyphs.append(Glyph(index, code, page_ids[char["page"]], **values, native=old["native"]))
    next_index = max(old_indexes, default=-1) + 1
    for char in chars:
        if char["id"] in id_to_index:
            continue
        index = next_index
        next_index += 1
        id_to_index[char["id"]] = index
        glyphs.append(Glyph(index, char["id"], page_ids[char["page"]],
                            **{key: float(char[key]) for key in METRICS}))
        if side:
            report.append(f"Glyph {index} added from the .fnt ID {char['id']}.")
    old_kernings = {}
    for old in side["kernings"] if side else []:
        old_kernings.setdefault((old["first"], old["second"]), []).append(old)
    kernings = []
    for record in data["kernings"]:
        for key in ("first", "second", "amount"):
            _integer(record[key], "BMFont kerning " + key)
        if record["first"] not in id_to_index or record["second"] not in id_to_index:
            report.append(f"Kerning IDs {record['first']}, {record['second']} removed because a glyph is missing.")
            continue
        first, second = id_to_index[record["first"]], id_to_index[record["second"]]
        previous = old_kernings.get((first, second), [])
        if previous:
            old = previous.pop(0)
            amount = restored(record["amount"], old["written"], old["amount"], f"Kerning {first}, {second} amount")
        else:
            amount = float(record["amount"])
            if side:
                report.append(f"Kerning {first}, {second} added from the .fnt.")
        kernings.append(Kerning(first, second, amount))
    if side:
        for pair, records in old_kernings.items():
            for _ in records:
                report.append(f"Kerning {pair[0]}, {pair[1]} removed from the result.")
    if side:
        line_height = restored(common["lineHeight"], side["written"]["lineHeight"], side["line_height"], "Font lineHeight")
        base = restored(common["base"], side["written"]["base"], side["base"], "Font base")
        if info["face"] != side["face"]:
            report.append("Font face taken from the .fnt.")
    else:
        line_height, base = float(common["lineHeight"]), float(common["base"])
    font = Font(info["face"], info["size"], line_height, base, pages, glyphs, kernings,
                side["layout"] if side else "", side["native"] if side else {}, side["source"] if side else {})
    font.check()
    return font, report


def coverage(font, glyph):
    """Return (width, height, coverage bytes) for the covering integer box.

    Use alpha unless alpha is 255 everywhere on the entire page; in that case
    use integer BT.601 luminance (299R + 587G + 114B + 500) // 1000.
    Rows are top first. A fractional zero-size box follows the same covering
    box formula as write_pair. No premultiplication or gamma conversion occurs.
    """
    font.check()
    # Also validate a caller-supplied glyph that is not in font.glyphs.
    Font(font.face, font.size, font.line_height, font.base, font.pages, [glyph], []).check()
    page = font.pages[glyph.page]
    x, y, width, height = _box(glyph)
    opaque = all(alpha == 255 for alpha in page.rgba[3::4])
    output = bytearray()
    for row in range(y, y + height):
        for column in range(x, x + width):
            offset = (row * page.width + column) * 4
            r, g, b, a = page.rgba[offset:offset + 4]
            output.append((299 * r + 587 * g + 114 * b + 500) // 1000 if opaque else a)
    return width, height, bytes(output)

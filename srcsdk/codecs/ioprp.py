"""
srcsdk.codecs.ioprp — PS2 IOP replacement images (`IOPRP*.IMG`, `DNAS*.IMG`):
a ROMDIR directory of IOP modules.

Sony's PS2 IOP boot images use the same `ROMDIR` layout as the console's own
BIOS ROM, and the layout is publicly documented by the PS2 homebrew community
(ps2sdk `romdir`, PCSX2's BIOS loader). This codec reads it and checks it
against the corpus.

    count x 16-byte entries, ending with an all-zero entry:
        char name[10]       "RESET", "ROMDIR", "EXTINFO", "LOADCORE", ...
        u16  extinfo size   bytes this entry owns in EXTINFO
        u32  file size
    file i starts where file i-1 ends, rounded up to 16 bytes; the first
    file (RESET, size 0) starts at 0, and ROMDIR is the directory itself.

    EXTINFO: per entry with an extinfo size, a run of fields
        u16 value, u8 data length, u8 type, then data length bytes
        type 1 date (u32, BCD yyyymmdd), 2 version (in value),
        3 comment (text), 0x7F fixed-address marker

The checks: ROMDIR's own size is `16 x (entries + 1)` (the terminator
included), EXTINFO's size is the sum of the entries' extinfo sizes, and the
last module ends at the end of the file -- **142 of 142** corpus images with
the `RESET` head pass all three, except that 8 `DNAS280.IMG` images carry
160 bytes after their last module, carried and labeled (observed,
`test_ioprp`).

**Population note.** The census's `.img` group is 147 files: the 142 above
and five GameCube `apploader.img` files (Burnout 1 and 2), which are not
IOPRP images; `codecs.consolesys` reads those.

Members: every module, keyed by its ROMDIR name (`#<index>` if a name
repeats). A module is an IOP IRX (ELF) the executable page reads; `RESET` is
empty and `ROMDIR` / `EXTINFO` are this codec's own tables.

Read-only; stdlib only.
"""
import struct

from .base import Codec, register
from ..core import locator as locator_mod
from ..core import outline, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAGIC = b"RESET\0"
ENTRY = 16
EXT_TYPES = {1: "date", 2: "version", 3: "comment", 0x7F: "fixed address"}

CLAIMS = (
    provenance.Claim(
        "ioprp.romdir",
        "IOPRP image: ROMDIR of {name[10], u16 extinfo size, u32 size} ending "
        "in a zero entry; files consecutive, each starting on 16 bytes.",
        provenance.OBS, ("Burnout 1-3, Revenge, Dominator PS2",),
        "ROMDIR size == 16 x (entries + 1), EXTINFO size == sum of extinfo "
        "sizes and the last module ends at EOF on 142 of 142 (8 DNAS280 "
        "images carry 160 trailing bytes).",
        "python -m unittest srcsdk.tests.test_ioprp",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
)


class Module(object):
    __slots__ = ("index", "name", "ext_size", "size", "offset", "ext")

    def __init__(self, index, name, ext_size, size, offset):
        self.index = index
        self.name = name
        self.ext_size = ext_size
        self.size = size
        self.offset = offset
        self.ext = []                   # [(type name, value)]

    @property
    def end(self):
        return self.offset + self.size


class IopImage(object):
    def __init__(self, modules, length, trailing):
        self.modules = modules
        self.length = length
        self.trailing = trailing        # (offset, size)

    def module(self, name):
        for m in self.modules:
            if m.name == name:
                return m
        return None


def _bcd_date(v):
    s = "%08X" % v
    return "%s-%s-%s" % (s[:4], s[4:6], s[6:]) if s.isdigit() else "0x%s" % s


def _extinfo(blob, start, size):
    out = []
    pos, end = start, start + size
    while pos + 4 <= end:
        value, length, kind = struct.unpack_from("<HBB", blob, pos)
        data = blob[pos + 4:pos + 4 + length]
        name = EXT_TYPES.get(kind, "type 0x%02X" % kind)
        if kind == 1 and len(data) >= 4:
            shown = _bcd_date(struct.unpack_from("<I", data, 0)[0])
        elif kind == 2:
            shown = "%d.%d" % (value >> 8, value & 0xFF)
        elif kind == 3:
            shown = data.split(b"\0", 1)[0].decode("latin-1")
        else:
            shown = "value 0x%04X%s" % (value, (", " + data.hex())
                                        if data else "")
        out.append((name, shown))
        pos += 4 + length
    return out


def parse_ioprp(blob):
    blob = bytes(blob)
    n = len(blob)
    if blob[:6] != MAGIC:
        raise ValueError("not an IOPRP image: the first ROMDIR entry is not "
                         "RESET (the file begins %r)" % blob[:8])
    modules = []
    pos = 0
    offset = 0
    while True:
        if pos + ENTRY > n:
            raise ValueError("the ROMDIR has no terminating zero entry before "
                             "the end of the file")
        raw = blob[pos:pos + ENTRY]
        if raw == b"\0" * ENTRY:
            break
        name = raw[:10].split(b"\0", 1)[0].decode("latin-1")
        ext, size = struct.unpack_from("<HI", raw, 10)
        if not name:
            raise ValueError("ROMDIR entry %d has an empty name"
                             % len(modules))
        offset = (offset + 15) // 16 * 16 if modules else 0
        if offset + size > n:
            raise ValueError("module %s (%d bytes at %d) runs past the %d-byte "
                             "file" % (name, size, offset, n))
        modules.append(Module(len(modules), name, ext, size, offset))
        offset += size
        pos += ENTRY
        if len(modules) > 4096:
            raise ValueError("more than 4,096 ROMDIR entries")
    romdir = next((m for m in modules if m.name == "ROMDIR"), None)
    if romdir is None:
        raise ValueError("no ROMDIR entry")
    extinfo = next((m for m in modules if m.name == "EXTINFO"), None)
    if extinfo is not None:
        p = extinfo.offset
        for m in modules:
            if m.ext_size:
                m.ext = _extinfo(blob, p, m.ext_size)
                p += m.ext_size
    end = modules[-1].end
    trailing = (end, n - end) if end < n else (end, 0)
    return IopImage(modules, n, trailing)


def module_key(img, m):
    names = [x.name for x in img.modules]
    return m.name if names.count(m.name) == 1 else "#%d" % m.index


@register
class IoprpCodec(Codec):
    name = "ioprp"
    title = "PS2 IOP replacement image (ROMDIR)"
    weak_ext = (".img",)
    magic = MAGIC
    platform = "ps2"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_ioprp(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        romdir = obj.module("ROMDIR")
        c.error(romdir.size == ENTRY * (len(obj.modules) + 1), "ROMDIR_SIZE",
                "ROMDIR is %d bytes; %d entries and the terminator are %d"
                % (romdir.size, len(obj.modules),
                   ENTRY * (len(obj.modules) + 1)), "ioprp.romdir")
        ext = obj.module("EXTINFO")
        if ext is not None:
            want = sum(m.ext_size for m in obj.modules)
            c.error(ext.size == want, "EXTINFO_SIZE",
                    "EXTINFO is %d bytes; the entries own %d"
                    % (ext.size, want), "ioprp.romdir")
        if obj.trailing[1]:
            c.note("TRAILING", "%d bytes follow the last module; carried, "
                   "not read" % obj.trailing[1], "ioprp.romdir")
        c.count("modules", len(obj.modules))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        for m in obj.modules:
            if not m.size:
                continue
            if m.name in ("ROMDIR", "EXTINFO"):
                led.own(m.offset, m.size, "ioprp/%s" % m.name,
                        grade=provenance.OBS, claim="ioprp.romdir")
            else:
                led.carry(m.offset, m.size, "ioprp/%s" % m.name,
                          reason=spans_mod.NOT_MODELLED,
                          detail="an IOP module; the executable page reads it")
        off, size = obj.trailing
        if size:
            led.carry(off, size, "ioprp/trailing", reason=spans_mod.UNKNOWN,
                      detail="bytes after the last module")
        return led.seal(reason=spans_mod.PADDING, owner="ioprp/(alignment)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "IOP replacement image", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="ioprp.romdir",
            detail="%d modules" % len(obj.modules),
            fields=[("modules", len(obj.modules)),
                    ("trailing bytes", obj.trailing[1])], obj=obj)
        for m in obj.modules:
            root.add(OutlineNode(
                m.name, kind=outline.FILE if m.size else outline.LEAF,
                offset=m.offset, size=m.size, grade=provenance.OBS,
                claim="ioprp.romdir",
                detail="; ".join("%s %s" % e for e in m.ext) or
                       "%d bytes" % m.size,
                fields=[("index", m.index), ("size", m.size),
                        ("extinfo bytes", m.ext_size)] + list(m.ext),
                obj=m))
        return root

    def members(self, obj, ctx=None):
        return [locator_mod.Member(
            module_key(obj, m), label=m.name, kind=outline.FILE,
            opens=m.size > 0, size=m.size,
            extent=(m.offset, m.size) if m.size else None, obj=m)
            for m in obj.modules]

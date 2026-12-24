"""
srcsdk.codecs.afs — CRI `AFS` archives (the Virtua Tennis World Tour demo on
the Burnout Legends PSP demo disc).

`AFS` is CRI Middleware's archive, widely documented by the console-modding
community (it ships in hundreds of Sega titles). 19 corpus files, all under
`PSP_GAME/USRDIR/VTWT/` on the Legends PAL demo (2005-07-08).

    +0x00  "AFS\\0"
    +0x04  u32 count
    +0x08  count x {u32 offset, u32 size}
    then   {u32 name-table offset, u32 name-table size}, either right after
           the entries or in the 8 bytes before the first member (both are
           in the corpus: SE_HARD, SPRITE_COMMON_SPR_START), or absent
    name table: count x 48 bytes {char name[32], u16 year, month, day, hour,
           minute, second, u32 (a size; unmeasured)}

The checks: every member lies inside the file and after the table, members do
not overlap, and the name table (when present) is inside the file -- 19 of 19
(observed, `test_afs`); 17 carry names, 2 (`EMOTION.AFS`, `TG_PS2_WM.AFS`) do
not and are keyed by index.

Members are keyed by name (`#<index>` when the archive has no names or a name
repeats). The audio members are `VAGp` and RIFF/ATRAC3 files that `codecs.vag`
and `codecs.riff` read; `SPRITE_*` members are Virtua Tennis sprite data that
`codecs.foreign` identifies.

**`pcf` used to claim `EMOTION.AFS`** (the census's misclaim note): that
was a refusal on a file this codec now owns by its magic.

Read-only; stdlib only.
"""
import struct

from .base import Codec, register
from ..core import locator as locator_mod
from ..core import outline, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAGIC = b"AFS\0"
NAME_RECORD = 48

CLAIMS = (
    provenance.Claim(
        "afs.layout", "AFS: magic, count, {offset, size} entries, a name-table "
        "pointer after the entries or before the first member, 48-byte name "
        "records.", provenance.OBS, ("Legends PSP demo (VTWT)",),
        "19 of 19: members inside the file and disjoint; name tables inside "
        "the file on the 17 that have one.",
        "python -m unittest srcsdk.tests.test_afs",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
)


class AfsEntry(object):
    __slots__ = ("index", "offset", "size", "name", "stamp")

    def __init__(self, index, offset, size):
        self.index = index
        self.offset = offset
        self.size = size
        self.name = ""
        self.stamp = ""


class AfsArchive(object):
    def __init__(self, entries, names_at, length):
        self.entries = entries
        self.names_at = names_at        # (offset, size) or None
        self.length = length


def parse_afs(blob):
    blob = bytes(blob)
    n = len(blob)
    if blob[:4] != MAGIC or n < 8:
        raise ValueError("not an AFS archive: the file begins %s"
                         % blob[:4].hex(" "))
    count = struct.unpack_from("<I", blob, 4)[0]
    table_end = 8 + 8 * count
    if count > 65536 or table_end + 8 > n:
        raise ValueError("%d AFS entries do not fit a %d-byte file"
                         % (count, n))
    entries = []
    for i in range(count):
        off, size = struct.unpack_from("<II", blob, 8 + 8 * i)
        if size and (off < table_end or off + size > n):
            raise ValueError("AFS entry %d (%d bytes at %d) is outside the "
                             "%d-byte file's data area" % (i, size, off, n))
        entries.append(AfsEntry(i, off, size))
    used = sorted((e.offset, e.offset + e.size) for e in entries if e.size)
    for (a0, a1), (b0, b1) in zip(used, used[1:]):
        if b0 < a1:
            raise ValueError("AFS members overlap at %d" % b0)
    names_at = None
    candidates = [table_end]
    if used:
        candidates.append(used[0][0] - 8)
    for at in candidates:
        if at + 8 > n or at < table_end:
            continue
        noff, nsize = struct.unpack_from("<II", blob, at)
        if noff and nsize >= NAME_RECORD * count and noff + nsize <= n:
            names_at = (noff, nsize)
            break
    if names_at:
        noff = names_at[0]
        for e in entries:
            rec = blob[noff + NAME_RECORD * e.index:
                       noff + NAME_RECORD * (e.index + 1)]
            e.name = rec[:32].split(b"\0", 1)[0].decode("latin-1")
            y, mo, d, h, mi, s = struct.unpack_from("<6H", rec, 32)
            if y:
                e.stamp = "%04d-%02d-%02d %02d:%02d:%02d" % (y, mo, d, h, mi,
                                                             s)
    return AfsArchive(entries, names_at, n)


def entry_key(arc, e):
    names = [x.name for x in arc.entries]
    if e.name and "/" not in e.name and names.count(e.name) == 1:
        return e.name
    return "#%d" % e.index


@register
class AfsCodec(Codec):
    #: Other games' data on a Burnout disc: identified and listed, never
    #: authored (decided 2026-10-23). `tools.assetexport` says so.
    foreign = True
    name = "afs"
    title = "CRI AFS archive"
    ext = (".afs",)
    magic = MAGIC
    platform = "any"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_afs(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.count("members", len(obj.entries))
        c.count("member_bytes", sum(e.size for e in obj.entries))
        if obj.names_at is None:
            c.note("NO_NAMES", "this archive carries no name table; members "
                   "are keyed by index", "afs.layout")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 8 + 8 * len(obj.entries), "afs/table",
                grade=provenance.OBS, claim="afs.layout")
        for e in obj.entries:
            if e.size:
                led.carry(e.offset, e.size, "afs/member/%d" % e.index,
                          reason=spans_mod.NOT_MODELLED,
                          detail="%s -- a member; its own codec reads it"
                                 % (e.name or "#%d" % e.index))
        if obj.names_at:
            led.own(obj.names_at[0], obj.names_at[1], "afs/names",
                    grade=provenance.OBS, claim="afs.layout")
        return led.seal(reason=spans_mod.PADDING, owner="afs/(padding)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "AFS archive", kind=outline.CONTAINER, offset=0, size=obj.length,
            grade=provenance.OBS, claim="afs.layout",
            detail="%d members%s" % (len(obj.entries),
                                     "" if obj.names_at else ", unnamed"),
            fields=[("members", len(obj.entries)),
                    ("name table", "%d bytes at %d" % (obj.names_at[1],
                                                       obj.names_at[0])
                     if obj.names_at else "none")], obj=obj)
        for e in obj.entries:
            root.add(OutlineNode(
                e.name or "#%d" % e.index, kind=outline.FILE, offset=e.offset,
                size=e.size, grade=provenance.OBS, claim="afs.layout",
                detail=("%d bytes%s" % (e.size, ", " + e.stamp if e.stamp
                                        else "")),
                fields=[("index", e.index), ("offset", e.offset),
                        ("size", e.size)], obj=e))
        return root

    def members(self, obj, ctx=None):
        return [locator_mod.Member(
            entry_key(obj, e), label=e.name or "#%d" % e.index,
            kind=outline.FILE, opens=e.size > 0, size=e.size,
            extent=(e.offset, e.size) if e.size else None, obj=e)
            for e in obj.entries]

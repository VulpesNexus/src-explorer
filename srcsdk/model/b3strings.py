r"""
srcsdk.model.b3strings — `DATA/GLOBAL??.BIN`, Burnout 3's localized string table.

    read(blob) -> StringTable          every string, decoded
    append(blob, ["NEW CAR", ...])     -> new bytes, new ids

**String ids are authored, not scavenged.** The table is a count, an offset
array and a run of UTF-16LE strings, and *the executable holds no copy of the
count* — a whole-image immediate census for 4006 over `SLUS_210.50` returns
**zero sites**. So the number of strings a build has is a property of the file
and of nothing else, and adding four strings to it is a container edit rather
than a hunt for unused ids.

That matters because the four per-vehicle string tables in the executable hold
**strictly sequential** ids — `1574+i`, `1641+i`, `2918+i`, `2985+i` over 67
cars — and the "next" value of each is the *first* value of the table after
it. Read as a pool to draw from, a 68th car has nowhere to go. Read as what it
is — four ordinary indices into a file the SDK can rewrite — a 68th car takes
four ids off the end of the table and the sequence never has to hold.

The layout, and how it was checked
----------------------------------
    +0   u64   eight bytes; `08 03` on every title, the other six per title
    +8   u32   count
    +12  u32   offset of the offset array; 0x10 in every file measured
    +16  u32[count]   absolute file offsets, ascending
         UTF-16LE, NUL-terminated, in offset order

`0x10 + 4 * count` lands **exactly** on the first string's offset in every file
measured, which is what pins the header: the array is `count` entries long and
nothing separates it from the payload.

    GLOBALUS.BIN  4006 strings, 214,850 B     HEADUS.BIN  11 strings, 336 B

What a caller must know
-----------------------
**Appending rewrites every offset**, because the array grows into the payload.
That is a property of the format, not a choice: `write` regenerates the whole
file and is byte-exact for an unmodified table, which is the only check worth
having (`identity-catches-inventions-a-deliberate-edit-catches-omissions`).

**Every language file of a build must be appended to together.** A PAL disc
carries three or four of them and the executable picks one at boot; a string id
that exists in `GlobalEn` and not in `GlobalFr` is a build that shows one
language a name and another nothing. `append` operates on one file; the caller
holds the set.

Stdlib-only.
"""
import struct

# `CGtHash::CalculateHash` has one owner and this is not it. A keyed string
# table is looked up with the same hash the value database uses — reproduced
# there, checked against shipped values there — so it is imported rather than
# restated.
from .b3valuedb import as_signed as _signed, hash_of

__all__ = ["MAGIC", "MAGIC_PREFIX", "HEADER", "StringTable", "TableRefused",
           "read", "write", "append", "lookup", "hash_of"]

#: The eight bytes both of Burnout 3's `GLOBAL??.BIN` and `HEAD??.BIN` open
#: with, and what `write` uses for a table nobody read.
MAGIC = b"\x08\x03\xf6\x69\xfa\x22\x36\xb9"

#: What is actually checked. **The last six bytes are not a format
#: signature.** Burnout Revenge's `LANGUAGE/STRINGS/MAIN??.BIN` opens
#: `08 03 6A 58 91 F5 6B 76` and is the same table field for field, so reading
#: all eight as a magic refused a file this module reads correctly. What pins
#: the format is the arithmetic below — `0x10 + 4 * count` must land exactly
#: on the first string — which a wrong layout cannot satisfy. A table carries
#: its own eight bytes and `write` puts them back, so a title whose magic is
#: not Burnout 3's still round-trips byte for byte.
MAGIC_PREFIX = b"\x08\x03"

#: Bytes before the offset array. The value at `+12` equals this on every file
#: measured; `read` checks it rather than assuming it.
HEADER = 16


class TableRefused(ValueError):
    """A table this module will not read or write, carrying the reason."""


class StringTable(object):
    """A decoded `GLOBAL??.BIN`. `strings` is indexed by string id."""

    __slots__ = ("strings", "source_len", "magic", "keys", "alignment")

    def __init__(self, strings, source_len=0, magic=MAGIC, keys=None,
                 alignment=2):
        self.strings = list(strings)
        self.source_len = source_len
        #: What each entry's length is rounded up to. **Measured per file, not
        #: per title** — Burnout Revenge ships 63 tables at 4 and 12 at 2, so
        #: a title branch would be wrong within one build.
        self.alignment = alignment
        #: The eight bytes this table opened with, carried so a title whose
        #: magic is not Burnout 3's round-trips byte for byte.
        self.magic = magic
        #: `[key]` parallel to `strings` on a **keyed** table, `None` on a
        #: plain one. See `read` for how the two are told apart.
        self.keys = list(keys) if keys is not None else None

    @property
    def keyed(self):
        return self.keys is not None

    def __len__(self):
        return len(self.strings)

    def __getitem__(self, i):
        return self.strings[i]

    def as_dict(self):
        return {"count": len(self.strings), "bytes": self.source_len}

    def __repr__(self):
        return "<StringTable %d strings, %d B>" % (len(self.strings),
                                                   self.source_len)


def read(blob):
    """Decode a string table. Raises `TableRefused` on anything unexpected."""
    if len(blob) < HEADER:
        raise TableRefused("%d bytes is shorter than the %d-byte header"
                           % (len(blob), HEADER))
    if blob[:2] != MAGIC_PREFIX:
        raise TableRefused("the table opens %r, not %r"
                           % (blob[:2], MAGIC_PREFIX))
    count, table = struct.unpack_from("<II", blob, 8)
    if table != HEADER:
        raise TableRefused(
            "the offset array starts at %d, and every file measured starts it "
            "at %d; this module does not guess" % (table, HEADER))
    need = table + 4 * count
    if need > len(blob):
        raise TableRefused("%d offsets do not fit in %d bytes"
                           % (count, len(blob)))
    offsets = struct.unpack_from("<%dI" % count, blob, table)
    if count and offsets[0] != need:
        raise TableRefused(
            "the first string is at %d but the offset array ends at %d -- "
            "something sits between them and this module cannot carry it"
            % (offsets[0], need))
    lead = [struct.unpack_from("<i", blob, off)[0] for off in offsets]
    keyed = count > 1 and all(lead[i] < lead[i + 1] for i in range(count - 1))
    skip = 4 if keyed else 0
    out = []
    ends = []
    for i, off in enumerate(offsets):
        end = off + skip
        while end + 1 < len(blob) and (blob[end] or blob[end + 1]):
            end += 2
        if end + 1 >= len(blob):
            raise TableRefused("string %d at %d is not terminated" % (i, off))
        try:
            out.append(blob[off + skip:end].decode("utf-16-le"))
        except UnicodeDecodeError as exc:
            raise TableRefused("string %d at %d is not UTF-16LE: %s"
                               % (i, off, exc))
        ends.append(end + 2)
    align = _alignment(offsets, ends, len(blob))
    return StringTable(out, len(blob), bytes(blob[:8]),
                       lead if keyed else None, align)


#: The alignments that reproduce a shipped table's gaps. Both occur, and
#: nothing else does over 492 corpus tables.
ALIGNMENTS = (2, 4)


def _alignment(offsets, ends, total):
    """The smallest alignment that reproduces every gap in this file.

    Refuses rather than guessing: a gap no alignment explains means the file
    holds something between two strings, and writing it back would drop that.
    """
    edges = list(offsets) + [total]
    for a in ALIGNMENTS:
        if all((ends[i] + a - 1) // a * a == edges[i + 1]
               for i in range(len(ends) - 1)):
            return a
    raise TableRefused(
        "no alignment in %s reproduces the gaps between this table's strings, "
        "so something sits between them that this module cannot carry"
        % (ALIGNMENTS,))


def lookup(table, name):
    """The text a keyed table holds for `name`, or `None`.

    **The name is the vehicle's own `CGtID`**, and nothing else is needed:
    `CGtHash(name)` *is* the key. Measured over Burnout Revenge NTSC-U --
    every one of the 123 vehicles `PVEH/VLIST.BIN` declares resolves to a
    string, including all 79 drivable, with no misses and no table anywhere in
    between. `HIGHUSCAR1A` hashes to `0xA3F5D3B8`, which is string 518,
    *FACTORY R160 ST*.

    Raises `TableRefused` on a plain table, because Burnout 3's strings are
    reached by index and asking one for a name is asking the wrong question.
    """
    if table.keys is None:
        raise TableRefused(
            "this table is reached by index and holds no keys, so it cannot "
            "answer for a name")
    want = _signed(hash_of(name))
    lo, hi = 0, len(table.keys)
    while lo < hi:
        mid = (lo + hi) // 2
        if table.keys[mid] < want:
            lo = mid + 1
        else:
            hi = mid
    if lo < len(table.keys) and table.keys[lo] == want:
        return table.strings[lo]
    return None


def write(table):
    """Encode a `StringTable`. Byte-exact for a table `read` produced."""
    strings = table.strings if isinstance(table, StringTable) else list(table)
    magic = table.magic if isinstance(table, StringTable) else MAGIC
    keys = table.keys if isinstance(table, StringTable) else None
    if keys is not None and len(keys) != len(strings):
        raise TableRefused(
            "a keyed table holds %d key(s) and %d string(s); every string is "
            "reached by its key, so one without is a string nobody can ask for"
            % (len(keys), len(strings)))
    align = table.alignment if isinstance(table, StringTable) else 2
    n = len(strings)
    payload = []
    offsets = []
    pos = HEADER + 4 * n
    for i, s in enumerate(strings):
        b = s.encode("utf-16-le") + b"\x00\x00"
        if keys is not None:
            b = struct.pack("<i", keys[i]) + b
        # The last entry is never padded: **0 bytes follow the final
        # terminator in all 492 corpus tables**, so the file ends on the
        # string rather than on the alignment.
        if len(b) % align and i != n - 1:
            b += b"\x00" * (align - len(b) % align)
        offsets.append(pos)
        payload.append(b)
        pos += len(b)
    out = bytearray()
    out += magic
    out += struct.pack("<II", n, HEADER)
    out += struct.pack("<%dI" % n, *offsets)
    for b in payload:
        out += b
    return bytes(out)


def append(blob, new_strings):
    """Add strings to a table. Returns `(bytes, [id, ...])` for the new ones.

    The ids are the positions the strings land at, which is the only thing a
    caller needs: they go straight into the executable's per-vehicle tables.

    Refused on a keyed table: a string appended there needs a key, and a key
    is a hash of a name only the caller knows.
    """
    t = read(blob)
    if t.keyed:
        raise TableRefused(
            "this table is reached by key, so a string appended to it needs "
            "the name it is to be found by, which `append` is not told")
    first = len(t.strings)
    for s in new_strings:
        if "\x00" in s:
            raise TableRefused("%r holds a NUL, which terminates a string" % s)
        t.strings.append(s)
    return write(t), list(range(first, len(t.strings)))

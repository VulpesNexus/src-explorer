r"""
srcsdk.model.gen3stringsbe — the big-endian twin of `model.b3strings`.

    read(blob) -> b3strings.StringTable   every string, decoded
    write(table) -> bytes                 byte-exact for an unmodified table

Burnout Revenge on Xbox 360 ships its `LANGUAGE/STRINGS/MAIN??.BIN` and
`CRED??.BIN` (84 files: 42 of each, 11 + 11 on the prototype and 31 + 31 on
the retail discs) **byte-swapped**, while its
`DATA/GLOBAL??.BIN` and `HEAD??.BIN` stay little-endian and `b3strings` reads
them as it reads every other platform's. `b3strings.read` refuses the swapped
ones at its first check (*"the table opens b'vk', not b'\x08\x03'"*), and
correctly: the bytes are a different encoding of the same table.

The table, field for field against `b3strings` (observed, NTSC-U Xbox 360
retail `MainUS.bin` against NTSC-U PS2 retail `MAINUS.BIN`):

    +0   u64   the PS2 file's eight bytes, reversed: `76 6B F5 91 58 6A 03 08`
               against `08 03 6A 58 91 F5 6B 76`, so the word is written as a
               big-endian 64-bit value and `03 08` closes it
    +8   u32   count, big-endian
    +12  u32   offset of the offset array, big-endian; 0x10
    +16  u32[count]  big-endian absolute offsets
         per entry: a big-endian i32 key on a keyed table, then UTF-16BE text,
         NUL-terminated, padded to the table's alignment

The same arithmetic pins it: `0x10 + 4 * count` lands exactly on the first
string (`0x10 + 4 * 0x10AE = 0x42C8` in `MainUS.bin`), and the first entry's
key, `0x80180D05`, is the PS2 file's first key read the other way round. What
makes this a reader rather than a guess is `write`: it regenerates every byte
of the file from what `read` decoded, and the test compares the two.

`StringTable.magic` holds the eight bytes as they sit in the file, so `write`
puts them back unchanged. `b3strings.lookup` works on a table from here as it
does on its own: the keys are integers by then, and the hash is the same.

Tests: `srcsdk/tests/test_gen3stringsbe.py`; its docstring records the
drills that turned each guard red.

Stdlib-only.
"""
import struct

from .b3strings import ALIGNMENTS, HEADER, StringTable, TableRefused

#: The last two bytes of the eight, as a big-endian table carries them.
MAGIC_SUFFIX = b"\x03\x08"


def sniff(blob):
    """Cheap: the closing magic bytes and the header arithmetic, nothing read
    past the offset array."""
    if blob is None or len(blob) < HEADER or blob[6:8] != MAGIC_SUFFIX:
        return False
    count, table = struct.unpack_from(">II", blob, 8)
    if table != HEADER:
        return False
    need = HEADER + 4 * count
    if need > len(blob):
        return False
    return count == 0 or struct.unpack_from(">I", blob, HEADER)[0] == need


def read(blob):
    """Decode a big-endian string table. Raises `TableRefused` on anything
    unexpected, in `b3strings`' own words where the check is the same."""
    if len(blob) < HEADER:
        raise TableRefused("%d bytes is shorter than the %d-byte header"
                           % (len(blob), HEADER))
    if blob[6:8] != MAGIC_SUFFIX:
        raise TableRefused("a big-endian table closes its first eight bytes "
                           "with %r, and this one with %r"
                           % (MAGIC_SUFFIX, bytes(blob[6:8])))
    count, table = struct.unpack_from(">II", blob, 8)
    if table != HEADER:
        raise TableRefused(
            "the offset array starts at %d, and every file measured starts it "
            "at %d; this module does not guess" % (table, HEADER))
    need = table + 4 * count
    if need > len(blob):
        raise TableRefused("%d offsets do not fit in %d bytes"
                           % (count, len(blob)))
    offsets = struct.unpack_from(">%dI" % count, blob, table)
    if count and offsets[0] != need:
        raise TableRefused(
            "the first string is at %d but the offset array ends at %d -- "
            "something sits between them and this module cannot carry it"
            % (offsets[0], need))
    lead = [struct.unpack_from(">i", blob, off)[0] for off in offsets]
    keyed = count > 1 and all(lead[i] < lead[i + 1] for i in range(count - 1))
    skip = 4 if keyed else 0
    out, ends = [], []
    for i, off in enumerate(offsets):
        end = off + skip
        while end + 1 < len(blob) and (blob[end] or blob[end + 1]):
            end += 2
        if end + 1 >= len(blob):
            raise TableRefused("string %d at %d is not terminated" % (i, off))
        try:
            out.append(blob[off + skip:end].decode("utf-16-be"))
        except UnicodeDecodeError as exc:
            raise TableRefused("string %d at %d is not UTF-16BE: %s"
                               % (i, off, exc))
        ends.append(end + 2)
    align = _alignment(offsets, ends, len(blob))
    return StringTable(out, len(blob), bytes(blob[:8]),
                       lead if keyed else None, align)


def _alignment(offsets, ends, total):
    edges = list(offsets) + [total]
    for a in ALIGNMENTS:
        if all((ends[i] + a - 1) // a * a == edges[i + 1]
               for i in range(len(ends) - 1)):
            return a
    raise TableRefused(
        "no alignment in %s reproduces the gaps between this table's strings, "
        "so something sits between them that this module cannot carry"
        % (ALIGNMENTS,))


def write(table):
    """Encode a table read here. Byte-exact for an unmodified one."""
    strings, keys = table.strings, table.keys
    if keys is not None and len(keys) != len(strings):
        raise TableRefused("a keyed table holds %d key(s) and %d string(s)"
                           % (len(keys), len(strings)))
    n = len(strings)
    payload, offsets = [], []
    pos = HEADER + 4 * n
    for i, s in enumerate(strings):
        b = s.encode("utf-16-be") + b"\x00\x00"
        if keys is not None:
            b = struct.pack(">i", keys[i]) + b
        if len(b) % table.alignment and i != n - 1:
            b += b"\x00" * (table.alignment - len(b) % table.alignment)
        offsets.append(pos)
        payload.append(b)
        pos += len(b)
    out = bytearray(table.magic)
    out += struct.pack(">II", n, HEADER)
    out += struct.pack(">%dI" % n, *offsets)
    for b in payload:
        out += b
    return bytes(out)

"""
srcsdk.bin.binio — endian-aware, bounds-checked binary IO (L1 primitive).

The one place the SDK reads and writes scalars. Every codec is built on this, so
that:

  * a malformed file produces a *diagnosable* error (byte offset + a structural
    path like "clump[0]/geometrylist/geometry[3]") instead of a struct.error or a
    silently truncated slice;
  * endianness is a property of the reader, not of every format string, so the
    same codec body serves PS2/Xbox (LE) and GameCube (BE);
  * reader/writer are exact mirrors, which is what makes byte-exact round-trip
    achievable rather than accidental.

`BinaryReader.view()` returns a *sub-reader* over a byte range with its own
bounds and its own path segment. That is the composability primitive: a container
codec hands each child a view and cannot corrupt its siblings.

Stdlib-only.
"""
import struct

LE = "<"
BE = ">"


class BinaryError(Exception):
    """Base for IO faults; carries the offset and structural path."""

    def __init__(self, message, offset=None, path=""):
        self.message = message
        self.offset = offset
        self.path = path
        loc = []
        if path:
            loc.append(path)
        if offset is not None:
            loc.append("@0x%X" % offset)
        super(BinaryError, self).__init__(
            "%s%s" % (message, (" [" + " ".join(loc) + "]") if loc else ""))


class OutOfBounds(BinaryError):
    """A read/seek left the reader's window."""


class IncompleteFile(BinaryError):
    """The file ends before its own declared structure does.

    **A refusal has two meanings and only one of them is about the file being
    damaged.** *"This is a layout the SDK has not recorded"* — a Burnout 1
    world handed to Burnout 2's codec — is an ordinary, blameless outcome, and
    `core.diagnostics.rejected` says so at length. *"This file is truncated"*
    is a different sentence with a different action: re-copy it. Both arrive as
    a `BinaryError` carrying an offset and a path, so nothing downstream could
    tell them apart, and a `.bgv` cut to 512 bytes was announced to the user as
    an **undocumented format variant** — an invitation to go and document a
    format that does not exist (P-2).

    Raise this only when the **file's own declaration** is what it fails: a
    length it states, an offset it states, a count it states. A file that is
    merely shorter than any example we hold is not incomplete, it is small, and
    refusing it here would be a corpus maximum wearing a format rule's clothes.

    `carries_code` is the stable diagnostic token a support bundle quotes.
    `stated` and `held` are the two lengths in bytes, when the file states one
    for the whole of itself: a person can be told both.
    """

    def __init__(self, message, offset=None, path="", code="", stated=0,
                 held=0):
        self.code = code or ""
        self.stated, self.held = stated, held
        BinaryError.__init__(self, message, offset=offset, path=path)


class BinaryReader(object):
    """Cursor over a bytes window. Never reads outside [start, end)."""

    __slots__ = ("_buf", "start", "end", "endian", "path", "_pos")

    def __init__(self, buf, start=0, end=None, endian=LE, path=""):
        self._buf = buf
        self.start = start
        self.end = len(buf) if end is None else end
        if self.start < 0 or self.end > len(buf) or self.start > self.end:
            raise OutOfBounds("window [%d,%s) outside buffer of %d bytes"
                              % (start, end, len(buf)), path=path)
        self.endian = endian
        self.path = path
        self._pos = start

    # ---- cursor ----
    @property
    def size(self):
        return self.end - self.start

    def tell(self):
        """Position relative to this reader's window start."""
        return self._pos - self.start

    def abs_tell(self):
        """Position in the underlying buffer (for diagnostics/fixups)."""
        return self._pos

    def seek(self, rel):
        p = self.start + rel
        if p < self.start or p > self.end:
            raise OutOfBounds("seek to %d outside window of %d bytes"
                              % (rel, self.size), self._pos, self.path)
        self._pos = p
        return self

    def skip(self, n):
        return self.seek(self.tell() + n)

    def remaining(self):
        return self.end - self._pos

    def eof(self):
        return self._pos >= self.end

    def align(self, n):
        """Advance to the next multiple of n, relative to the window start."""
        rem = self.tell() % n
        if rem:
            self.skip(n - rem)
        return self

    # ---- raw ----
    def _need(self, n, what):
        if n < 0:
            raise BinaryError("negative read length %d for %s" % (n, what),
                              self._pos, self.path)
        if self._pos + n > self.end:
            raise OutOfBounds(
                "need %d bytes for %s, only %d left"
                % (n, what, self.remaining()), self._pos, self.path)

    def bytes(self, n):
        self._need(n, "bytes(%d)" % n)
        b = self._buf[self._pos:self._pos + n]
        self._pos += n
        return bytes(b)

    def peek(self, n, at=None):
        """Read without advancing. `at` is window-relative; default is cursor."""
        p = self._pos if at is None else self.start + at
        if p < self.start or p + n > self.end:
            return b""
        return bytes(self._buf[p:p + n])

    def view(self, n, path=None):
        """Sub-reader over the next n bytes; advances this reader past them."""
        self._need(n, "view(%d)" % n)
        v = BinaryReader(self._buf, self._pos, self._pos + n, self.endian,
                         path if path is not None else self.path)
        self._pos += n
        return v

    # ---- scalars ----
    def _unpack(self, fmt, size, what):
        self._need(size, what)
        v = struct.unpack_from(self.endian + fmt, self._buf, self._pos)[0]
        self._pos += size
        return v

    def u8(self):
        return self._unpack("B", 1, "u8")

    def i8(self):
        return self._unpack("b", 1, "i8")

    def u16(self):
        return self._unpack("H", 2, "u16")

    def i16(self):
        return self._unpack("h", 2, "i16")

    def u32(self):
        return self._unpack("I", 4, "u32")

    def i32(self):
        return self._unpack("i", 4, "i32")

    def f32(self):
        return self._unpack("f", 4, "f32")

    def array(self, kind, count):
        fn = getattr(self, kind)
        return [fn() for _ in range(count)]

    def cstring(self, limit=None):
        """NUL-terminated string; consumes the NUL. `limit` caps a fixed field."""
        end = self.end if limit is None else min(self.end, self._pos + limit)
        i = self._buf.find(b"\0", self._pos, end)
        if i < 0:
            raw = self.bytes(end - self._pos)
            return raw.decode("latin1")
        raw = self._buf[self._pos:i]
        self._pos = i + 1
        return bytes(raw).decode("latin1")

    def fixed_string(self, n):
        """Fixed-width field; trailing NUL/space stripped, field fully consumed."""
        return self.bytes(n).split(b"\0")[0].decode("latin1").rstrip()

    def child(self, path):
        """A reader over the same window with a deeper structural path."""
        r = BinaryReader(self._buf, self.start, self.end, self.endian, path)
        r._pos = self._pos
        return r


class BinaryWriter(object):
    """Append-only byte builder; the exact mirror of BinaryReader."""

    __slots__ = ("_buf", "endian")

    def __init__(self, endian=LE):
        self._buf = bytearray()
        self.endian = endian

    def __len__(self):
        return len(self._buf)

    def tell(self):
        return len(self._buf)

    def getvalue(self):
        return bytes(self._buf)

    # ---- raw ----
    def raw(self, b):
        self._buf.extend(b)
        return self

    def zeros(self, n):
        self._buf.extend(b"\0" * n)
        return self

    def align(self, n, fill=b"\0"):
        rem = len(self._buf) % n
        if rem:
            self._buf.extend(fill * (n - rem))
        return self

    # ---- scalars ----
    def _pack(self, fmt, v):
        self._buf.extend(struct.pack(self.endian + fmt, v))
        return self

    def u8(self, v):
        return self._pack("B", v)

    def i8(self, v):
        return self._pack("b", v)

    def u16(self, v):
        return self._pack("H", v)

    def i16(self, v):
        return self._pack("h", v)

    def u32(self, v):
        return self._pack("I", v)

    def i32(self, v):
        return self._pack("i", v)

    def f32(self, v):
        return self._pack("f", v)

    def array(self, kind, values):
        fn = getattr(self, kind)
        for v in values:
            fn(v)
        return self

    def cstring(self, s):
        self._buf.extend(s.encode("latin1"))
        self._buf.append(0)
        return self

    def fixed_string(self, s, n, pad=b"\0"):
        b = s.encode("latin1")[:n]
        self._buf.extend(b + pad * (n - len(b)))
        return self

    # ---- back-patching (size fields that precede their payload) ----
    def placeholder_u32(self):
        """Reserve a u32 and return its offset for patch_u32()."""
        at = len(self._buf)
        self._buf.extend(b"\0\0\0\0")
        return at

    def patch_u32(self, at, v):
        self._buf[at:at + 4] = struct.pack(self.endian + "I", v)
        return self

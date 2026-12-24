"""
srcsdk.bin.xex — Xbox 360 `XEX2`, unwrapped.

For months `bin.container.xex_parse` raised with the note *"a XEX's payload is
compressed and usually encrypted; reading it is a real piece of work"*. That was
an estimate nobody had checked, and it was wrong: **all seven `DEFAULT.XEX`
files in this corpus declare `encryption = AES-128-CBC` and `compression =
BASIC`, with two blocks each.** `basic` is a list of *(copy N bytes, then append
M zero bytes)* pairs. The expensive case the note was guarding against — LZX, a
sliding-window decompressor — does not occur here, and the reader is small
enough to read in one sitting.

**Six of the seven declare the identical block pair** `(7045120, 6914048)` and
`(327680, 0)`; the seventh — the 2006-03-21 Korea link, whose `.text` is 49,512
bytes larger — declares `(7110656, 6914048)`. Re-measured 2026-09-03 when the
corpus's sixth Xbox 360 retail pressing arrived, and the counts above were
five and six before it. **`compression = delta` does occur**, in the title
updates carried in `.DLC/`: those are `DELTA_PATCH_DESCRIPTOR` XEXes with no
image of their own, and `_reconstruct` refuses them by name rather than
producing something.

The shape of a XEX2
-------------------
    header            magic, module flags, PE data offset, security offset, N
    optional headers  N x (key, value), where key = (id << 8) | kind
    security info     image size, and the AES **session key** at +0x150
    payload           the PE image, compressed then encrypted

The optional-header key encodes its own storage: the low byte is `0x01` for an
inline value, `0xFF` for "value is an offset to a length-prefixed structure",
and anything else for "value is an offset to that many dwords". **Match on
`key >> 8`, never on the whole key** — the first version of this reader looked
for `0x00000003` and never found `FILE_FORMAT_INFO`, which is stored as
`0x000003FF`.

Keys
----
The session key at `security_info + 0x150` is itself encrypted, with a master
key that depends on how the executable was signed. Two are known and both occur
here: the **retail** key, and the **devkit** key, which is sixteen zero bytes.
The reader tries each and keeps whichever yields a PE — and *which key works is
evidence*: a build that only opens under the devkit key is a devkit build,
independently of what its folder is called.

What this reader will not do
----------------------------
Disassemble PowerPC. The SDK has a MIPS disassembler and no PPC one, and adding
one is a different project. Everything here serves *inspection*: what is this,
what was it built from, what does it reference.

Stdlib-only — see `bin.aes` for why the AES is ours.
"""
import collections
import hashlib
import struct

from . import aes, pe

__all__ = ["sniff", "parse", "XexError", "XexImage", "RETAIL_KEY", "DEVKIT_KEY"]

XEX_MAGIC = b"XEX2"

#: The retail XEX2 master key, and the devkit's, which is simply zeroes. These
#: are long-published console constants; they are here because a reader that
#: cannot try both cannot tell a retail build from a devkit one.
RETAIL_KEY = bytes.fromhex("20B185A59D28FDC340583FBB0896BF91")
DEVKIT_KEY = b"\x00" * 16
KEYS = (("retail", RETAIL_KEY), ("devkit", DEVKIT_KEY))

#: `(id << 8) | kind` — so these are the **id**, matched against `key >> 8`.
#:
#: **This table was wrong once and the symptom was quiet.** An earlier draft
#: guessed the ids from a probe and put `EXECUTION_INFO` at `0x0403`, which is
#: `GAME_RATINGS`; every build then reported `title_id 0xFFFFFFFF`, a plausible
#: value that happens to be four rating bytes. The ids below are the documented
#: `XEX_HEADER_*` constants with their storage byte removed, and `ID_KEYS`
#: records the full key each came from so the derivation is checkable.
ID_KEYS = {
    0x000002FF: "RESOURCE_INFO",
    0x000003FF: "FILE_FORMAT_INFO",
    0x00000405: "BASE_REFERENCE",
    0x000005FF: "DELTA_PATCH_DESCRIPTOR",
    0x000080FF: "BOUNDING_PATH",
    0x00008105: "DEVICE_ID",
    0x00010001: "ORIGINAL_BASE_ADDRESS",
    0x00010100: "ENTRY_POINT",
    0x00010201: "IMAGE_BASE_ADDRESS",
    0x000103FF: "IMPORT_LIBRARIES",
    0x00018002: "CHECKSUM_TIMESTAMP",
    0x00018102: "ENABLED_FOR_CALLCAP",
    0x00018200: "ENABLED_FOR_FASTCAP",
    0x000183FF: "ORIGINAL_PE_NAME",
    0x000200FF: "STATIC_LIBRARIES",
    0x00020104: "TLS_INFO",
    0x00020200: "DEFAULT_STACK_SIZE",
    0x00020301: "DEFAULT_FILESYSTEM_CACHE_SIZE",
    0x00020401: "DEFAULT_HEAP_SIZE",
    0x00028002: "PAGE_HEAP_SIZE_AND_FLAGS",
    0x00030000: "SYSTEM_FLAGS",
    0x00040006: "EXECUTION_INFO",
    0x00040201: "TITLE_WORKSPACE_SIZE",
    0x00040310: "GAME_RATINGS",
    0x00040404: "LAN_KEY",
    0x000405FF: "XBOX360_LOGO",
    0x000406FF: "MULTIDISC_MEDIA_IDS",
    0x000407FF: "ALTERNATE_TITLE_IDS",
    0x00040801: "ADDITIONAL_TITLE_MEMORY",
    0x00E10402: "EXPORTS_BY_NAME",
}
HEADER_IDS = {k >> 8: v for k, v in ID_KEYS.items()}

#: The ids this reader actually reaches for, named so a search finds them.
ID_FILE_FORMAT = 0x0003
ID_IMPORT_LIBRARIES = 0x0103
ID_ORIGINAL_PE_NAME = 0x0183
ID_STATIC_LIBRARIES = 0x0200
ID_EXECUTION_INFO = 0x0400
ID_ENTRY_POINT = 0x0101
ID_IMAGE_BASE = 0x0102
ID_DELTA_PATCH = 0x0005

#: How much of the security block a title update's `digest_source` covers.
#: **Measured, not read off a specification.** The 29FD0247 Burnout Revenge
#: title update declares `digest_source = 95592578f27cd733…`; sweeping every
#: `(start, end)` on a four-byte grid over that pressing's header found
#: exactly one window producing it — `security_offset + 8` for `0x100` bytes,
#: which is `XEX2_SECURITY_INFO.image_info`'s head. One window, one file, and
#: it then failed to match any of the corpus's other six Xbox 360 XEXes,
#: which is what makes it a discriminator rather than a coincidence.
#:
#: **Re-measured 2026-09-03 against a seventh XEX** — the 213B2D4C pressing
#: accessioned that day — and it still discriminates: all seven digests are
#: distinct, and 213B2D4C's `75b7a119…` is exactly what *its* title update
#: names. That is the test this constant needed: a digest that separated five
#: files could have been separating five arbitrary blobs, and a sixth and
#: seventh that keep landing on the right disc is the property being claimed.
IMAGE_DIGEST_OFFSET = 8
IMAGE_DIGEST_LENGTH = 0x100

ENCRYPTION = {0: "none", 1: "AES-128-CBC"}
COMPRESSION = {0: "none", 1: "basic", 2: "normal (LZX)", 3: "delta"}

#: `XEX_MODULE_FLAG_*`, the bits that say what kind of module this is.
MODULE_FLAGS = (
    (0x00000001, "title"),
    (0x00000002, "exports-to-title"),
    (0x00000004, "system-debugger"),
    (0x00000008, "dll"),
    (0x00000010, "module-patch"),
    (0x00000020, "patch-full"),
    (0x00000040, "patch-delta"),
    (0x00000080, "user-mode"),
)


class XexError(ValueError):
    """Identified as XEX2 and not walkable. Always names what stopped it."""


class Unsupported(XexError):
    """A XEX feature this reader deliberately does not implement.

    Separate from `XexError` because *"the SDK has not implemented LZX"* and
    *"this file is malformed"* are different facts, and only the first is a gap
    in the SDK.
    """


Block = collections.namedtuple("Block", "data_size zero_size")
#: What a title update says about the image it patches. `digest_source` is the
#: strongest field here: it identifies **one** XEX, where `source_version`
#: identifies a revision that several regional pressings could share.
DeltaPatch = collections.namedtuple(
    "DeltaPatch", "size target_version source_version digest_source "
                  "image_key_source")
ImportLib = collections.namedtuple("ImportLib", "name version count")
StaticLib = collections.namedtuple("StaticLib", "name major minor build qfe")


class XexImage(object):
    """A XEX2, its metadata, and the PE it wraps.

    `basefile` is the reconstructed PE bytes; `image` is that PE parsed. Either
    can be absent — an encrypted XEX whose key is unknown still exposes every
    header this class reads, because those are in the clear.
    """

    def __init__(self, blob, name="<memory>"):
        self.data = blob
        self.name = name
        self.module_flags = 0
        self.pe_data_offset = 0
        self.security_offset = 0
        self.headers = collections.OrderedDict()
        self.encryption = 0
        self.compression = 0
        self.blocks = ()
        self.image_size = 0
        self.load_address = 0
        self.session_key = b""
        self.key_used = ""
        self.basefile = b""
        self.image = None
        self.import_libraries = ()
        self.static_libraries = ()
        self.import_count = 0
        self.title_id = 0
        self.media_id = 0
        self.version = 0
        self.base_version = 0
        self.platform = 0
        self.disc_number = 0
        self.disc_count = 0
        self.original_name = ""
        self.refusal = ""
        self._parse()

    # -- header ------------------------------------------------------------
    def _parse(self):
        b = self.data
        if not sniff(b):
            raise XexError("%s: not a XEX2 image" % self.name)
        if len(b) < 24:
            raise XexError("%s: truncated XEX2 header" % self.name)
        (self.module_flags, self.pe_data_offset, _reserved,
         self.security_offset, count) = struct.unpack_from(">5I", b, 4)
        if count > 512:
            raise XexError("%s: %d optional headers is not credible"
                           % (self.name, count))
        for i in range(count):
            o = 24 + i * 8
            if o + 8 > len(b):
                break
            key, val = struct.unpack_from(">2I", b, o)
            self.headers[key >> 8] = val

        self._read_security()
        self._read_format()
        self._read_metadata()
        self._reconstruct()

    def _read_security(self):
        b, so = self.data, self.security_offset
        if so and so + 0x160 <= len(b):
            self.image_size = struct.unpack_from(">I", b, so + 4)[0]
            self.load_address = struct.unpack_from(">I", b, so + 0x10C)[0]
            self.session_key = b[so + 0x150:so + 0x160]

    @property
    def image_digest(self):
        """The SHA-1 a title update's `digest_source` names, or `""`.

        This is the field that answers *"which pressing does this update
        patch?"* — and it answers it about **one XEX**, where a media id
        answers about a disc and a version answers about a revision. Empty
        when the security block is not present, never a zero digest.
        """
        so = self.security_offset
        end = so + IMAGE_DIGEST_OFFSET + IMAGE_DIGEST_LENGTH
        if not so or end > len(self.data):
            return ""
        return hashlib.sha1(
            self.data[so + IMAGE_DIGEST_OFFSET:end]).hexdigest()

    @property
    def delta_patch(self):
        """`DeltaPatch` if this XEX is a patch, else `None`.

        A title update's payload is a XEX carrying no image of its own: it
        declares the version it produces, the version it consumes, and a
        digest of the exact image it consumes.
        """
        off = self.headers.get(ID_DELTA_PATCH)
        if not off or off + 48 > len(self.data):
            return None
        size, tgt, src = struct.unpack_from(">3I", self.data, off)
        return DeltaPatch(size=size, target_version=tgt, source_version=src,
                          digest_source=self.data[off + 12:off + 32].hex(),
                          image_key_source=self.data[off + 32:off + 48].hex())

    def _read_format(self):
        off = self.headers.get(ID_FILE_FORMAT)
        if not off or off + 8 > len(self.data):
            # No FILE_FORMAT_INFO means an uncompressed, unencrypted basefile.
            self.encryption, self.compression = 0, 0
            return
        size, enc, comp = struct.unpack_from(">I2H", self.data, off)
        self.encryption, self.compression = enc, comp
        if comp == 1:
            n = max(0, (size - 8) // 8)
            words = struct.unpack_from(">%dI" % (n * 2), self.data, off + 8)
            self.blocks = tuple(Block(words[i * 2], words[i * 2 + 1])
                                for i in range(n))

    def _read_metadata(self):
        b = self.data
        off = self.headers.get(ID_EXECUTION_INFO)
        if off and off + 24 <= len(b):
            (self.media_id, self.version, self.base_version,
             self.title_id) = struct.unpack_from(">4I", b, off)
            self.platform = b[off + 16]
            self.disc_number = b[off + 18]
            self.disc_count = b[off + 19]
        off = self.headers.get(ID_ORIGINAL_PE_NAME)
        if off and off + 4 <= len(b):
            n = struct.unpack_from(">I", b, off)[0]
            if 4 < n < 512 and off + n <= len(b):
                self.original_name = b[off + 4:off + n].split(
                    b"\x00")[0].decode("latin1", "replace")
        self._read_static_libraries()
        self._read_imports()

    def _read_static_libraries(self):
        """Every statically linked library, with its version.

        This is the single most useful header in a XEX for archaeology and it
        costs sixteen bytes a record: `char[8] name · u16 major · u16 minor ·
        u16 build · u8 approval · u8 qfe`. It names the **XDK version** the
        title was built against and every middleware library linked into it,
        which is exactly what `core.witness` asks of an executable and what no
        other Xbox 360 artifact in this corpus states.
        """
        off = self.headers.get(ID_STATIC_LIBRARIES)
        b = self.data
        if not off or off + 4 > len(b):
            return
        size = struct.unpack_from(">I", b, off)[0]
        if not (4 < size <= len(b) - off):
            return
        out = []
        for cur in range(off + 4, off + size, 16):
            if cur + 16 > len(b):
                break
            nm = b[cur:cur + 8].split(b"\x00")[0].decode("latin1", "replace")
            major, minor, build = struct.unpack_from(">3H", b, cur + 8)
            qfe = b[cur + 15]
            if nm:
                out.append(StaticLib(nm, major, minor, build, qfe))
        self.static_libraries = tuple(out)

    def _read_imports(self):
        """XEX import libraries. A XEX does not use PE import descriptors.

        A string table of library names, then one record per library:

            u32 size · u8[20] next_import_digest · u32 id · u32 version ·
            u32 version_min · u16 name_index · u16 count · u32[count] records

        **The imported symbol names are not stored.** The console resolves them
        by ordinal against a known export table, so this reports libraries and
        counts — which is what the file contains, not a reduced version of
        something richer.
        """
        off = self.headers.get(ID_IMPORT_LIBRARIES)
        b = self.data
        if not off or off + 12 > len(b):
            return
        try:
            _size, str_size, lib_count = struct.unpack_from(">3I", b, off)
            if str_size > len(b) or lib_count > 256:
                return
            names = [x.decode("latin1", "replace") for x
                     in b[off + 12:off + 12 + str_size].split(b"\x00") if x]
            cur = off + 12 + str_size
            libs = []
            for _ in range(lib_count):
                if cur + 40 > len(b):
                    break
                size = struct.unpack_from(">I", b, cur)[0]
                ver = struct.unpack_from(">I", b, cur + 28)[0]
                name_index, count = struct.unpack_from(">2H", b, cur + 36)
                nm = names[name_index] if name_index < len(names) else "?"
                libs.append(ImportLib(nm, ver, count))
                cur += size if 40 <= size <= len(b) else 40 + count * 4
            self.import_libraries = tuple(libs)
            self.import_count = sum(x.count for x in libs)
        except struct.error:
            return

    # -- payload -----------------------------------------------------------
    def _reconstruct(self):
        """Decrypt and decompress the basefile, or record why not.

        A refusal is a value, not an exception: a XEX whose payload cannot be
        rebuilt still has readable headers, and the caller should get those
        plus a sentence explaining the rest.
        """
        payload = self.data[self.pe_data_offset:]
        if not payload:
            self.refusal = "no payload at the declared PE data offset"
            return
        if self.compression in (2, 3):
            self.refusal = ("compression is %s, which this reader does not "
                            "implement" % COMPRESSION.get(self.compression,
                                                          self.compression))
            return
        if self.compression not in (0, 1):
            self.refusal = "unknown compression id %d" % self.compression
            return

        candidates = []
        if self.encryption == 0:
            candidates.append(("none", payload))
        elif self.encryption == 1:
            if len(self.session_key) != 16:
                self.refusal = "encrypted, and the session key field is absent"
                return
            for label, master in KEYS:
                key = aes.ecb_decrypt_block(master, self.session_key)
                candidates.append((label, aes.cbc_decrypt(key, payload)))
        else:
            self.refusal = "unknown encryption id %d" % self.encryption
            return

        for label, body in candidates:
            image = self._decompress(body)
            if image[:2] == pe.DOS_MAGIC and pe.sniff(image):
                self.key_used = label
                self.basefile = image
                try:
                    # The reconstructed payload is the **loaded image**, not the
                    # PE file — its length equals `image_size` and its sections
                    # sit at their RVAs with the gaps zero-filled.
                    self.image = pe.parse(image, self.name, pe.IMAGE_LAYOUT)
                except pe.PeError as exc:
                    self.refusal = "payload rebuilt but not walkable: %s" % exc
                return
        self.refusal = ("payload did not rebuild into a PE under any known key "
                        "(tried %s)" % ", ".join(k for k, _ in candidates))

    def _decompress(self, body):
        if self.compression != 1 or not self.blocks:
            return body
        out = bytearray()
        off = 0
        for blk in self.blocks:
            out += body[off:off + blk.data_size]
            out += b"\x00" * blk.zero_size
            off += blk.data_size
        return bytes(out)

    # -- what a person wants to know ---------------------------------------
    @property
    def readable(self):
        return self.image is not None

    @property
    def encryption_name(self):
        return ENCRYPTION.get(self.encryption, "id %d" % self.encryption)

    @property
    def compression_name(self):
        return COMPRESSION.get(self.compression, "id %d" % self.compression)

    @property
    def flags(self):
        return tuple(n for bit, n in MODULE_FLAGS if self.module_flags & bit)

    @property
    def build_class(self):
        """`retail` / `devkit` / `plain`, derived from the key that worked.

        **This is evidence, not a label.** The retail master key cannot decrypt
        a devkit-signed image and vice versa, so a build that only opens under
        the zero key was signed for a development kit — regardless of what the
        folder it lives in is called.
        """
        if not self.readable:
            return "unknown"
        if self.encryption == 0:
            return "plain"
        return self.key_used

    def header_names(self):
        """Optional headers present, by name, in file order."""
        return tuple(HEADER_IDS.get(k, "0x%04X" % k) for k in self.headers)

    def __repr__(self):
        return "<XexImage %s %s/%s %s>" % (
            self.name, self.encryption_name, self.compression_name,
            "readable" if self.readable else "refused")


def sniff(blob):
    return blob[:4] == XEX_MAGIC


#: Decrypting a 7 MB payload costs a few seconds, and the Explorer, the witness
#: layer and the capability matrix all open the same file. Memoising a pure
#: function of the bytes is the cheap fix; the key is a digest rather than
#: `id(blob)`, which would alias two different files that reused an address.
_CACHE = collections.OrderedDict()
_CACHE_MAX = 8


def parse(blob, name="<memory>"):
    """`XexImage` for these bytes. Raises only when the XEX itself is broken."""
    import hashlib
    key = hashlib.sha1(blob).digest()
    got = _CACHE.get(key)
    if got is not None:
        _CACHE.move_to_end(key)
        return got
    img = XexImage(blob, name)
    _CACHE[key] = img
    while len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)
    return img

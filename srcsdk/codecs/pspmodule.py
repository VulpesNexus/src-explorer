"""
srcsdk.codecs.pspmodule — PSP system files: encrypted modules (`~PSP`,
`~SCE`), `UMD_DATA.BIN`, `PSAR` update archives and `kbooti.bin`.

**Nothing here is decrypted, and nothing will be.** These are console
executables and firmware; the codecs show the structure their plaintext
headers declare and say plainly that the payload is encrypted.

**`~PSP` module header** (176 files: `EBOOT.BIN`, `*.prx`). The layout is the
community's long-published one (PRXDecrypter, psptool, PPSSPP's
`PSP_Header`), and the corpus agrees with it where it can be checked:

    +0x00 "~PSP"            +0x04 u16 module attributes  +0x06 u16 compression
    +0x08 u8 version lo/hi  +0x0A char name[28]
    +0x26 u8 header version +0x27 u8 segment count
    +0x28 u32 decrypted ELF size   +0x2C u32 PSP file size
    +0x30 u32 entry         +0x34 u32 module-info offset   +0x38 u32 BSS size
    +0x3C u16 segment alignment[4] +0x44 u32 segment address[4]
    +0x54 u32 segment size[4]      +0x78 u32 SDK version
    +0x7C u8 decryption mode       +0x7E u16 overlap size
    +0x80 0x50 bytes of key material and hashes     +0xB0 u32 compressed size
    +0xD0 u32 tag           +0xD4 0x58 signature check  +0x12C SHA-1
    +0x150 the encrypted payload

The check that a wrong reading fails: the PSP file size word equals the file
size on **176 of 176** (observed, `test_pspmodule`); the header version is 1
and the segment count 2 on all of them.

**`~SCE` wrapper** (96 files, `*.prx` under `kmodule/`): `"~SCE"`, a u32
header size (0x40 on 96 of 96), 56 bytes that are not plain text and are not
decoded, then a complete `~PSP` module whose size word plus 0x40 is the file
size on **96 of 96**.

**`UMD_DATA.BIN`** (16, 48 bytes): `|`-separated ASCII: disc id, a 16-digit
hexadecimal identifier, a four-digit number and a type letter (`G`), then
zero padding and a final `|` (observed; field meanings beyond the disc id are
the community's, not measured here).

**`PSAR`** (13, `SYSDIR/UPDATE/DATA.BIN`): `"PSAR"`, u32 version (3), u32 data
size (== file size - 16 on 13 of 13), u32 (1, unmeasured), then an encrypted
payload.

**`kbooti.bin`** (2): no plaintext header at all; 7.98 bits per byte. Named,
measured and listed as encrypted.

Read-only; stdlib only.
"""
import math
import re
import struct

from .base import Codec, DECLARED, Match, register
from ..core import outline, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

PSP = b"~PSP"
SCE = b"~SCE"
PSAR = b"PSAR"
PSP_HEAD = 0x150
ENCRYPTED = ("the payload is encrypted and is not decrypted -- the SDK shows "
             "the plaintext header only")

CLAIMS = (
    provenance.Claim(
        "psp.header",
        "~PSP module header: name, ELF and PSP sizes, entry, module info, "
        "segments, SDK version, decryption mode, key material, tag.",
        provenance.OBS, ("Legends PSP", "Dominator PSP"),
        "The PSP size word equals the file size on 176 of 176 ~PSP files and, "
        "plus 0x40, on 96 of 96 ~SCE files.",
        "python -m unittest srcsdk.tests.test_pspmodule",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
    provenance.Claim(
        "psp.psar", "PSAR: magic, version, data size == file - 16, a word, "
        "then encrypted data.", provenance.OBS, ("Dominator PSP",
                                                 "Legends PSP"),
        "13 of 13 corpus PSAR files.",
        "python -m unittest srcsdk.tests.test_pspmodule",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "psp.umd", "UMD_DATA.BIN: '|'-separated disc id, identifier, number "
        "and type letter.", provenance.OBS, ("PSP",),
        "16 of 16 corpus files.",
        "python -m unittest srcsdk.tests.test_pspmodule",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
)

DECRYPT_MODES = {1: "kernel module", 2: "kernel (VSH) module",
                 3: "updater / VSH", 4: "user module", 9: "user module (MS)"}


def entropy(blob):
    if not blob:
        return 0.0
    counts = [0] * 256
    for b in blob:
        counts[b] += 1
    n = float(len(blob))
    return -sum(c / n * math.log(c / n, 2) for c in counts if c)


class PspHeader(object):
    def __init__(self, base, f):
        self.base = base
        self.__dict__.update(f)


def parse_psp_header(blob, base=0):
    if blob[base:base + 4] != PSP:
        raise ValueError("no ~PSP header at %d (found %s)"
                         % (base, blob[base:base + 4].hex(" ")))
    if len(blob) < base + PSP_HEAD:
        raise ValueError("a ~PSP header is 0x150 bytes; %d remain after %d"
                         % (len(blob) - base, base))
    u = lambda fmt, o: struct.unpack_from("<" + fmt, blob, base + o)  # noqa
    f = dict(
        attributes=u("H", 4)[0], compression=u("H", 6)[0],
        version="%d.%d" % (blob[base + 9], blob[base + 8]),
        name=blob[base + 0x0A:base + 0x26].split(b"\0", 1)[0]
        .decode("latin-1"),
        header_version=blob[base + 0x26], segments=blob[base + 0x27],
        elf_size=u("I", 0x28)[0], psp_size=u("I", 0x2C)[0],
        entry=u("I", 0x30)[0], modinfo=u("I", 0x34)[0],
        bss=u("I", 0x38)[0], seg_align=u("4H", 0x3C),
        seg_addr=u("4I", 0x44), seg_size=u("4I", 0x54),
        sdk=u("I", 0x78)[0], decrypt_mode=blob[base + 0x7C],
        overlap=u("H", 0x7E)[0], comp_size=u("I", 0xB0)[0],
        tag=u("I", 0xD0)[0])
    return PspHeader(base, f)


class PspModule(object):
    def __init__(self, wrapper, wrapper_size, wrapper_raw, header, length,
                 payload_entropy):
        self.wrapper = wrapper              # "" | "~SCE"
        self.wrapper_size = wrapper_size
        self.wrapper_raw = wrapper_raw
        self.header = header
        self.length = length
        self.payload_entropy = payload_entropy

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        stated = self.header.psp_size + self.wrapper_size
        return (stated, self.length) if stated > self.length else None

    @property
    def payload(self):
        start = self.header.base + PSP_HEAD
        return start, self.length - start


def parse_module(blob):
    blob = bytes(blob)
    wrapper, wsize, wraw = "", 0, b""
    if blob[:4] == SCE:
        if len(blob) < 8:
            raise ValueError("a ~SCE head is 64 bytes; this file is %d"
                             % len(blob))
        wsize = struct.unpack_from("<I", blob, 4)[0]
        if not 8 <= wsize <= 0x1000 or wsize >= len(blob):
            raise ValueError("~SCE header size %d does not leave room for a "
                             "module in a %d-byte file" % (wsize, len(blob)))
        wrapper, wraw = "~SCE", blob[8:wsize]
    elif blob[:4] != PSP:
        raise ValueError("not an encrypted PSP module: the file begins %s"
                         % blob[:4].hex(" "))
    head = parse_psp_header(blob, wsize)
    start = wsize + PSP_HEAD
    sample = blob[start:start + 65536]
    return PspModule(wrapper, wsize, wraw, head, len(blob), entropy(sample))


def _module_fields(h):
    segs = ["%d: 0x%08X, %d bytes, align %d" % (i, h.seg_addr[i],
                                                h.seg_size[i],
                                                h.seg_align[i])
            for i in range(min(h.segments, 4))]
    return [("module name", h.name), ("module version", h.version),
            ("attributes", "0x%04X" % h.attributes),
            ("compression attribute", "0x%04X" % h.compression),
            ("decrypted ELF size", h.elf_size),
            ("PSP size", h.psp_size), ("entry", "0x%08X" % h.entry),
            ("module info offset", "0x%08X" % h.modinfo),
            ("BSS size", h.bss), ("segments", h.segments)] + \
        [("segment " + s.split(":")[0], s.split(": ", 1)[1]) for s in segs] + \
        [("SDK version", "0x%08X" % h.sdk),
         ("decryption mode", "%d (%s)" % (h.decrypt_mode,
                                          DECRYPT_MODES.get(h.decrypt_mode,
                                                            "unlisted"))),
         ("overlap size", h.overlap), ("compressed size", h.comp_size),
         ("tag", "0x%08X" % h.tag)]


class _ModuleCodec(Codec):
    platform = "psp"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_module(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        h = obj.header
        c.error(h.psp_size + obj.wrapper_size == obj.length, "PSP_SIZE",
                "the PSP size word says %d (+%d); the file is %d bytes"
                % (h.psp_size, obj.wrapper_size, obj.length), "psp.header")
        c.warn((h.header_version, h.segments) == (1, 2), "HEADER_SHAPE",
               "header version %d with %d segments; every corpus module has "
               "1 and 2" % (h.header_version, h.segments), "psp.header")
        c.note("ENCRYPTED", ENCRYPTED, "psp.header")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        if obj.wrapper:
            led.own(0, 8, "sce/head", grade=provenance.OBS,
                    claim="psp.header")
            if obj.wrapper_size > 8:
                led.carry(8, obj.wrapper_size - 8, "sce/opaque",
                          reason=spans_mod.UNKNOWN,
                          detail="not plain text; not decoded")
        b = obj.header.base
        led.own(b, 0x80, "psp/header", grade=provenance.OBS,
                claim="psp.header")
        led.carry(b + 0x80, PSP_HEAD - 0x80, "psp/keys-and-hashes",
                  reason=spans_mod.PLATFORM_UNRECOVERED,
                  detail="key material, hashes and signature check")
        start, size = obj.payload
        if size > 0:
            led.carry(start, size, "psp/payload",
                      reason=spans_mod.PLATFORM_UNRECOVERED,
                      detail="encrypted; not decrypted")
        return led.seal()

    def outline(self, obj, ctx=None):
        h = obj.header
        root = OutlineNode(
            "%sencrypted PSP module" % ("~SCE-wrapped " if obj.wrapper else ""),
            kind=outline.CONTAINER, offset=0, size=obj.length,
            grade=provenance.OBS, claim="psp.header",
            detail="%s -- %s" % (h.name, ENCRYPTED),
            fields=_module_fields(h) + [
                ("payload", "encrypted, not decrypted (%.2f bits/byte over "
                            "the first 64 KiB)" % obj.payload_entropy)],
            obj=obj)
        if obj.wrapper:
            root.add(OutlineNode("~SCE head", kind=outline.LEAF, offset=0,
                                 size=obj.wrapper_size, grade=provenance.OBS,
                                 detail="magic and header size; 56 bytes "
                                        "not decoded"))
        root.add(OutlineNode("~PSP header", kind=outline.LEAF,
                             offset=h.base, size=PSP_HEAD,
                             grade=provenance.OBS, claim="psp.header"))
        start, size = obj.payload
        root.add(OutlineNode("encrypted payload", kind=outline.LEAF,
                             offset=start, size=max(size, 0),
                             grade=provenance.OBS, detail=ENCRYPTED))
        return root


@register
class PspModuleCodec(_ModuleCodec):
    name = "psp-enc"
    title = "Encrypted PSP module (~PSP header shown, payload not decrypted)"
    magic = PSP


@register
class SceModuleCodec(_ModuleCodec):
    name = "sce-enc"
    title = "Encrypted Sony module (~SCE wrapper, payload not decrypted)"
    magic = SCE


# ------------------------------------------------------------ UMD ----
UMD_RE = re.compile(rb"^[A-Z]{4}-\d{5}\|[0-9A-F]{16}\|\d{4}\|[A-Z]")


class UmdData(object):
    def __init__(self, fields, length):
        self.fields = fields
        self.length = length


def parse_umd(blob):
    blob = bytes(blob)
    if not UMD_RE.match(blob):
        raise ValueError("not a UMD_DATA.BIN: expected 'XXXX-00000|<16 hex>|"
                         "0000|<letter>', found %r" % blob[:32])
    parts = blob.split(b"|")
    names = ("disc id", "identifier", "number", "type")
    fields = [(names[i], parts[i].split(b"\0", 1)[0].decode("latin-1"))
              for i in range(min(4, len(parts)))]
    return UmdData(fields, len(blob))


@register
class UmdDataCodec(Codec):
    name = "psp-umd"
    title = "PSP UMD_DATA.BIN"
    platform = "psp"
    claims = CLAIMS

    def match(self, path=None, blob=None):
        if blob is not None and UMD_RE.match(bytes(blob[:40])):
            return Match(self, DECLARED, "disc id, identifier, number and "
                                         "type in '|'-separated text")
        return None

    def parse(self, blob, ctx=None):
        return parse_umd(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.count("bytes", obj.length)
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, len(blob), "umd/text", grade=provenance.OBS,
                claim="psp.umd")
        return led.seal()

    def outline(self, obj, ctx=None):
        return OutlineNode("UMD_DATA.BIN", kind=outline.LEAF, offset=0,
                           size=obj.length, grade=provenance.OBS,
                           claim="psp.umd", detail=obj.fields[0][1],
                           fields=obj.fields, obj=obj)


# ----------------------------------------------------------- PSAR ----
class Psar(object):
    def __init__(self, version, data_size, word, length, ent):
        self.version = version
        self.data_size = data_size
        self.word = word
        self.length = length
        self.entropy = ent

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        stated = self.data_size + 16
        return (stated, self.length) if stated > self.length else None


def parse_psar(blob):
    blob = bytes(blob)
    if blob[:4] != PSAR or len(blob) < 16:
        raise ValueError("not a PSAR archive: the file begins %s"
                         % blob[:4].hex(" "))
    version, size, word = struct.unpack_from("<III", blob, 4)
    return Psar(version, size, word, len(blob), entropy(blob[16:65552]))


@register
class PsarCodec(Codec):
    name = "psar"
    title = "PSP update archive (PSAR; payload not decrypted)"
    magic = PSAR
    platform = "psp"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_psar(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(obj.data_size + 16 == obj.length, "PSAR_SIZE",
                "the data size word says %d; the file holds %d after the head"
                % (obj.data_size, obj.length - 16), "psp.psar")
        c.note("ENCRYPTED", ENCRYPTED, "psp.psar")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 16, "psar/head", grade=provenance.OBS, claim="psp.psar")
        if len(blob) > 16:
            led.carry(16, len(blob) - 16, "psar/payload",
                      reason=spans_mod.PLATFORM_UNRECOVERED,
                      detail="encrypted; not decrypted")
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "PSP update archive (PSAR)", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="psp.psar",
            detail=ENCRYPTED,
            fields=[("version", obj.version), ("data size", obj.data_size),
                    ("word at +0x0C (unmeasured)", obj.word),
                    ("payload entropy", "%.2f bits/byte" % obj.entropy)],
            obj=obj)
        root.add(OutlineNode("head", kind=outline.LEAF, offset=0, size=16,
                             grade=provenance.OBS))
        root.add(OutlineNode("encrypted payload", kind=outline.LEAF,
                             offset=16, size=obj.length - 16,
                             grade=provenance.OBS, detail=ENCRYPTED))
        return root


# --------------------------------------------------------- kbooti ----
class Opaque(object):
    def __init__(self, length, ent):
        self.length = length
        self.entropy = ent


@register
class KbootiCodec(Codec):
    name = "psp-kbooti"
    title = "PSP kbooti.bin (encrypted, no plaintext header)"
    platform = "psp"
    claims = CLAIMS

    def match(self, path=None, blob=None):
        base = (path or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
        if base == "kbooti.bin":
            return Match(self, DECLARED, "file name kbooti.bin")
        return None

    def parse(self, blob, ctx=None):
        blob = bytes(blob)
        if len(blob) < 256:
            raise ValueError("%d bytes is too short to judge" % len(blob))
        ent = entropy(blob[:65536])
        if ent < 7.5:
            raise ValueError("%.2f bits per byte: this is not the encrypted "
                             "kbooti.bin the corpus holds (7.98)" % ent)
        return Opaque(len(blob), ent)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.note("ENCRYPTED", "no plaintext header; %s" % ENCRYPTED)
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.carry(0, len(blob), "kbooti/payload",
                  reason=spans_mod.PLATFORM_UNRECOVERED,
                  detail="encrypted; not decrypted")
        return led.seal()

    def outline(self, obj, ctx=None):
        return OutlineNode("kbooti.bin", kind=outline.LEAF, offset=0,
                           size=obj.length, grade=provenance.OBS,
                           detail="encrypted, %.2f bits/byte; not decrypted"
                                  % obj.entropy, obj=obj)

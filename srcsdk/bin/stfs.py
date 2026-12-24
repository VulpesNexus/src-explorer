"""
srcsdk.bin.stfs — the Xbox 360 package header (`CON `/`LIVE`/`PIRS`).

Every downloadable Xbox 360 artifact — a marketplace item, a title update, a
save, a theme — is one of these. The header is in the clear and states what
the package *is*: its content type, the title it belongs to, the version it
patches, and its display name in every language the publisher shipped.

Why this exists
---------------
`DLC_ARTIFACTS.md` recorded seven Burnout Revenge car packages and two title
updates by opening them in a hex editor and writing the offsets into prose.
Prose cannot answer *"which pressing does this update patch?"* for the next
artifact that arrives, and the corpus has one artifact that has been waiting on
exactly that question since 2026-08-01.

What is deliberately not here
-----------------------------
**The file table and the payload.** A title update's payload is an XEX delta
patch and `bin.xex` already reads XEX2; a marketplace item's payload is
whatever the publisher put in it. This module reads the header, which is the
part that is the same in every package, and hands the payload's offset to
whoever wants it.

**And a title update's media id is not in this header.** Field `+0x354` is
*"media id"* in every published layout, and measured over every package this
corpus holds it is **zero on both Burnout Revenge title updates, on all three
Xbox 360 system updates, and on the three Burnout CRASH! prototype packages**
-- and **non-zero (`734ABC74`) on the retail Burnout CRASH! XBLA title.** So
the field is real and a title update simply does not use it: what names the
disc a title update patches is the XEX delta-patch descriptor inside the
payload (`bin.xex.Xex.delta_patch`), and the folder a download client wrote
the package into. **Measure the payload; a zero here is a fact about the kind
of package, not about the disc.**

Stdlib-only.
"""
import collections
import hashlib
import struct

MAGICS = (b"CON ", b"LIVE", b"PIRS")

#: Signature length by magic. `CON ` is console-signed and carries a
#: certificate; `LIVE` and `PIRS` are Microsoft-signed.
SIG_LEN = {b"CON ": 0x1A8, b"LIVE": 0x228, b"PIRS": 0x228}

#: `XCONTENT_TYPE`. Only the ones this corpus can encounter are named; an
#: unknown value is reported as its hex, never guessed at.
CONTENT_TYPES = {
    0x00000001: "saved game",
    0x00000002: "marketplace content",
    0x00000003: "publisher",
    0x00001000: "Xbox 360 title",
    0x00002000: "installer",
    0x00004000: "Xbox original game",
    0x00005000: "game on demand",
    0x00007000: "avatar item",
    0x00009000: "profile",
    0x00010000: "gamer picture",
    0x00020000: "theme",
    0x00040000: "cache file",
    0x00050000: "storage download",
    0x00060000: "Xbox saved game",
    0x00070000: "Xbox download",
    0x00080000: "game demo",
    0x00090000: "video",
    0x000A0000: "game title",
    0x000B0000: "title update",
    0x000C0000: "game trailer",
    0x000D0000: "arcade title",
    0x000E0000: "XNA",
    0x000F0000: "licence store",
    0x00100000: "movie",
    0x00200000: "TV",
    0x00300000: "music video",
    0x00400000: "podcast video",
    0x00500000: "viral video",
    0x02000000: "community game",
}

#: The metadata block, which begins immediately after the license table and the
#: content id. Offsets are from the start of the file and are the same for
#: every magic, because the signature area is padded to a fixed size.
OFF_CONTENT_ID = 0x32C          # SHA-1 of the header, 0x14 bytes
OFF_ENTRY_ID = 0x340
OFF_CONTENT_TYPE = 0x344
OFF_METADATA_VERSION = 0x348
OFF_CONTENT_SIZE = 0x34C        # u64
OFF_MEDIA_ID = 0x354
OFF_VERSION = 0x358
OFF_BASE_VERSION = 0x35C
OFF_TITLE_ID = 0x360
OFF_PLATFORM = 0x364
OFF_EXECUTABLE_TYPE = 0x365
OFF_DISC_NUMBER = 0x366
OFF_DISC_IN_SET = 0x367
OFF_SAVEGAME_ID = 0x368
OFF_TITLE_NAME = 0x1691         # UTF-16BE, 0x80 bytes
OFF_DISPLAY_NAME = 0x411        # UTF-16BE, 0x80 bytes, first locale

Package = collections.namedtuple(
    "Package",
    "magic size sha1 content_id entry_id content_type content_type_name "
    "metadata_version content_size media_id version base_version title_id "
    "platform executable_type disc_number disc_in_set savegame_id "
    "title_name display_name payload_offset")


def sniff(blob):
    return len(blob) >= 4 and blob[:4] in MAGICS


def _utf16(blob, off, length=0x80):
    if off + length > len(blob):
        return ""
    text = blob[off:off + length].decode("utf-16-be", "replace")
    return text.split("\x00")[0]


def parse(blob, name="<memory>"):
    """Read one package header. Raises `ValueError` if it is not one."""
    if not sniff(blob):
        raise ValueError("%s: not a CON /LIVE/PIRS package" % name)
    if len(blob) < 0x971A:
        raise ValueError("%s: truncated package header (%d bytes)"
                         % (name, len(blob)))
    u32 = lambda o: struct.unpack_from(">I", blob, o)[0]      # noqa: E731
    ctype = u32(OFF_CONTENT_TYPE)
    return Package(
        magic=blob[:4].decode("latin1"),
        size=len(blob),
        sha1=hashlib.sha1(blob).hexdigest(),
        content_id=blob[OFF_CONTENT_ID:OFF_CONTENT_ID + 0x14].hex(),
        entry_id=u32(OFF_ENTRY_ID),
        content_type=ctype,
        content_type_name=CONTENT_TYPES.get(ctype, "0x%08X" % ctype),
        metadata_version=u32(OFF_METADATA_VERSION),
        content_size=struct.unpack_from(">Q", blob, OFF_CONTENT_SIZE)[0],
        media_id=u32(OFF_MEDIA_ID),
        version=u32(OFF_VERSION),
        base_version=u32(OFF_BASE_VERSION),
        title_id=u32(OFF_TITLE_ID),
        platform=blob[OFF_PLATFORM],
        executable_type=blob[OFF_EXECUTABLE_TYPE],
        disc_number=blob[OFF_DISC_NUMBER],
        disc_in_set=blob[OFF_DISC_IN_SET],
        savegame_id=u32(OFF_SAVEGAME_ID),
        title_name=_utf16(blob, OFF_TITLE_NAME),
        display_name=_utf16(blob, OFF_DISPLAY_NAME),
        payload_offset=0xA000 if blob[:4] == b"CON " else 0xB000)


def payload_xex_offset(blob):
    """Where the packaged XEX starts, measured rather than assumed.

    A title update's payload is an XEX2 image inside the package's file table.
    The table's block layout depends on the package's block-separation flag,
    so rather than reconstruct it — which this module deliberately does not do
    -- the XEX is located by its own magic. Returns `-1` if there is none, and
    a package with no XEX is a fact about the package.
    """
    return blob.find(b"XEX2", 0x1000)

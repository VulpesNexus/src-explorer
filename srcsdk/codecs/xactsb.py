"""srcsdk.codecs.xactsb — Burnout 2 Xbox's XACT sound bank (`data/sample.xsb`).

Three corpus files, one per Burnout 2 Xbox build (NTSC-U, PAL, the
2003-03-28 prototype), byte-identical (one MD5), 152 bytes each. Microsoft
XACT's sound bank, `SDBK`: the cue table that points into a wave bank. It
holds **no samples**.

WHAT IT SAYS, MEASURED ON THE ONE FILE
--------------------------------------
::

    +0x00  'SDBK', u16 8 (the version), u16 (0x2FB4, carried)
    +0x08  u32 -> the wave-bank name table ('sample' at +0x58)
    +0x14  u32 152, the file's size
    +0x24  the sound bank's own name, 'sample'
    +0x38  u32 -> the first cue's name ('Cue1' at +0x68)

The field positions are this file's; what they point at is read off it
[observed], and that the pointed-at strings are the wave-bank and cue names
is XACT's published vocabulary [external, inferred for this version]. One
cue, `Cue1`, in a bank called `sample`, referencing a wave bank called
`sample`: the template a new XACT project starts with, shipped unused.

**The wave bank it names is not in the corpus**: no `.xwb` file, and no
file named `sample.*` other than this one, exists in any of the three
Burnout 2 Xbox builds (searched by name, the builds' whole trees including
`.srcsdk/`) [proven negative over that space]. So there is nothing to play,
and `previews()` returns no tracks; the outline says why. Everything past
the strings is carried.

Read-only. Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline as outline_mod
from ..core import provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAGIC = b"SDBK"

CLAIMS = (
    provenance.Claim(
        "xactsb.sdbk",
        "Burnout 2 Xbox's sample.xsb is an XACT SDBK v8 sound bank named "
        "'sample' with one cue 'Cue1', referencing a wave bank 'sample' that "
        "no Burnout 2 Xbox build ships.",
        provenance.SUP, ("Burnout 2 Xbox",),
        "3 of 3 byte-identical; +0x14 == 152 == size; the pointers at +0x08 "
        "and +0x38 land on NUL-terminated names; no .xwb in the three "
        "builds.",
        "python -m unittest srcsdk.tests.test_xactsb",
        witnesses=(provenance.BURNOUT, provenance.OFFICIAL)),
)


class XsbError(ValueError):
    """Not the SDBK layout this module reads."""


class SoundBank(object):
    __slots__ = ("blob", "version", "name", "wavebank", "cue", "pointers")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))


def _name_at(blob, at, what):
    if not 0 < at < len(blob):
        raise XsbError("the %s pointer (+0x%X) is outside the file" % (what,
                                                                       at))
    end = blob.find(b"\0", at)
    raw = blob[at:end if end >= 0 else len(blob)]
    if not raw or any(c < 0x20 or c > 0x7E for c in raw):
        raise XsbError("the %s pointer (+0x%X) does not land on a name"
                       % (what, at))
    return raw.decode("ascii")


def read(blob):
    blob = bytes(blob or b"")
    if len(blob) < 0x40 or blob[:4] != MAGIC:
        raise XsbError("an XACT sound bank opens with 'SDBK'; this file "
                       "opens with %r" % blob[:4].decode("latin-1"))
    version = struct.unpack_from("<H", blob, 4)[0]
    if version != 8:
        raise XsbError("SDBK version %d; the corpus file is version 8 and "
                       "no other layout is modeled" % version)
    size = struct.unpack_from("<I", blob, 0x14)[0]
    if size != len(blob):
        raise XsbError("+0x14 states %d bytes and the file is %d"
                       % (size, len(blob)))
    wave_at = struct.unpack_from("<I", blob, 0x08)[0]
    cue_at = struct.unpack_from("<I", blob, 0x38)[0]
    return SoundBank(blob=blob, version=version,
                     name=_name_at(blob, 0x24, "bank name"),
                     wavebank=_name_at(blob, wave_at, "wave bank"),
                     cue=_name_at(blob, cue_at, "cue"),
                     pointers=(wave_at, cue_at))


@register
class XactSoundBankCodec(Codec):
    name = "xactsb"
    ext = (".xsb",)
    platform = "xbox"
    title = "XACT sound bank (Xbox)"
    magic = MAGIC
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return read(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.note("NO_SAMPLES", "a sound bank holds cues, not samples; its wave "
               "bank '%s' is not shipped by any Burnout 2 Xbox build"
               % obj.wavebank, claim="xactsb.sdbk")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 0x08, "xactsb/magic and version", grade=provenance.OBS,
                claim="xactsb.sdbk")
        for at, label in ((0x24, "bank name"), (obj.pointers[0],
                                                "wave bank name"),
                          (obj.pointers[1], "cue name")):
            end = blob.find(b"\0", at)
            led.own(at, (end if end >= 0 else len(blob)) - at + 1,
                    "xactsb/%s" % label, grade=provenance.OBS,
                    claim="xactsb.sdbk")
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="xactsb/(carried)")

    def outline(self, obj, ctx=None):
        return OutlineNode(
            "XACT sound bank '%s'" % obj.name, kind=outline_mod.CONTAINER,
            offset=0, size=len(obj.blob), grade=provenance.SUP,
            claim="xactsb.sdbk",
            detail="1 cue, wave bank '%s' (not shipped)" % obj.wavebank,
            fields=[("version", str(obj.version)), ("bank", obj.name),
                    ("wave bank", "%s (no .xwb in any Burnout 2 Xbox build)"
                     % obj.wavebank), ("cue", obj.cue),
                    ("samples", "none: a sound bank holds cues")],
            obj=obj)

    def previews(self, obj, ctx=None):
        """No tracks: there are no samples here and the wave bank this file
        names is not in the corpus (module header)."""
        return {}

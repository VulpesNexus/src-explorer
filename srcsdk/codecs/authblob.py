"""srcsdk.codecs.authblob — Burnout 3 prototype `NETWORK/AUTH_*.DAT`.

Three files on the 2004-06-08 PS2 prototype: `AUTH_ENG.DAT`, `AUTH_FRE.DAT`,
`AUTH_US.DAT`, 65,536 bytes each. **Nothing in them is decodable without a
key, and this codec says exactly how much that sentence rests on.**

What the bytes say (measured on all three; the test recomputes every number):

* byte entropy 7.997 bits/byte; chi-square against uniform 225, 271 and 278
  on 255 degrees of freedom (the uniform expectation is 255 +/- 23);
* zlib at level 9 grows each file (65,562 bytes);
* no 8-byte or 16-byte block repeats inside any file, so no block-cipher ECB
  structure or zero padding shows at either granularity;
* the three share no prefix and agree on 269-318 byte positions, the 256 two
  independent uniform files would share.

So: no header, no magic, no length field, no plaintext. **Identified, not
decoded.** What the files are rests on their surroundings, and is inferred:
they sit in `NETWORK/` beside `DNAS_EU.ELF` and `DNAS_US.ELF`, EA's
"DirtyDnasRel" wrapper around Sony's DNAS2 library, whose status table names
`sceDNAS2_SS_INVALID_AUTHDATA`; the language/region suffixes (ENG, FRE, US)
pair with the two regional DNAS executables. That they are the per-title
DNAS authentication data Sony issued (encrypted by design) is the reading
this supports; the call that loads them was **not found**: the strings
``AUTH_`` and ``.DAT`` were searched in `DNAT_200.45`, `NETWORK/DNAS_US.ELF`
and both `NETGUI/NTGUI_*.ELF` and the names are not composed in any of them
(proven negative over those four images; the loader may build the name at
run time or live in an IOP module not searched).

Read-only. Stdlib-only.
"""
import collections
import math
import os
import re
import zlib

from .base import DECLARED, Codec, Match, register
from ..core import outline as outline_mod
from ..core import provenance
from ..core.outline import OutlineNode
from ..validate.framework import Checker

SIZE = 65536
_NAME = re.compile(r"^auth_[a-z]+\.dat$", re.I)

CLAIMS = (
    provenance.Claim(
        "authblob.random",
        "AUTH_*.DAT carry no measurable structure: uniform byte statistics, "
        "incompressible, no repeated 8- or 16-byte block.",
        provenance.OBS, ("Burnout 3 PS2 prototype",),
        "Entropy, chi-square, zlib, block repeats and pairwise agreement "
        "on all three files.",
        "python -m unittest srcsdk.tests.test_authblob",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "authblob.dnas",
        "They are DNAS authentication data.",
        provenance.INF, ("Burnout 3 PS2 prototype",),
        "Co-located with DNAS_EU.ELF / DNAS_US.ELF (DirtyDnasRel, "
        "sceDNAS2_SS_INVALID_AUTHDATA); the loader was not found in four "
        "searched images.", "",
        witnesses=(provenance.BURNOUT, provenance.INFERENCE)),
)


def measure(blob):
    n = len(blob)
    counts = collections.Counter(blob)
    entropy = -sum(v / n * math.log2(v / n) for v in counts.values()) if n \
        else 0.0
    exp = n / 256.0
    chi = sum((counts.get(i, 0) - exp) ** 2 / exp for i in range(256)) if n \
        else 0.0
    rep = {}
    for k in (8, 16):
        blocks = collections.Counter(blob[i:i + k] for i in range(0, n, k))
        rep[k] = sum(v - 1 for v in blocks.values() if v > 1)
    return {"size": n, "entropy": entropy, "chi2": chi,
            "zlib9": len(zlib.compress(bytes(blob), 9)),
            "repeated_8": rep[8], "repeated_16": rep[16]}


class AuthBlob(object):
    def __init__(self, blob):
        self.blob = bytes(blob)
        self.stats = measure(self.blob)


@register
class AuthBlobCodec(Codec):
    name = "authblob"
    weak_ext = (".dat",)
    platform = "ps2"
    title = "Network authentication data (encrypted)"
    claims = CLAIMS

    def match(self, path=None, blob=None):
        # Content cannot identify random bytes; only the name, with the
        # measured size, can.
        name = os.path.basename(path or "")
        if _NAME.match(name) and (blob is None or len(blob) == SIZE):
            return Match(self, DECLARED, "name AUTH_*.DAT, 65,536 bytes")
        return None

    def sniff(self, blob):
        return False

    def parse(self, blob, ctx=None):
        if len(blob) != SIZE:
            raise ValueError("every AUTH_*.DAT is 65,536 bytes; this file is "
                             "%d, so it is not one of them" % len(blob))
        return AuthBlob(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        s = obj.stats
        c.warn(s["entropy"] > 7.99, "ENTROPY", "entropy %.4f bits/byte is "
               "below what the three corpus files measure" % s["entropy"],
               claim="authblob.random")
        c.note("NOT_DECODABLE", "no structure to decode without a key; "
               "identified by location as DNAS authentication data "
               "(inferred)", claim="authblob.dnas")
        rep = c.done()
        rep.stats.update(s)
        return rep

    def outline(self, obj, ctx=None):
        s = obj.stats
        return OutlineNode(
            "Network authentication data", kind=outline_mod.RAW, offset=0,
            size=s["size"], grade=provenance.INF, claim="authblob.dnas",
            detail="encrypted or random; not decodable",
            fields=[("entropy", "%.5f bits/byte [observed]" % s["entropy"]),
                    ("chi-square vs uniform", "%.1f on 255 df [observed]"
                     % s["chi2"]),
                    ("zlib level 9", "%d bytes (does not compress)"
                     % s["zlib9"]),
                    ("repeated 8/16-byte blocks", "%d / %d"
                     % (s["repeated_8"], s["repeated_16"])),
                    ("role", "DNAS authentication data, by location "
                     "[inferred]")], obj=obj)

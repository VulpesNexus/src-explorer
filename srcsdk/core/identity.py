"""
srcsdk.core.identity — stable identity for an asset blob.

Everything downstream wants to name a specific pile of bytes without depending
on where it happened to sit on someone's disk: fixtures, regression pins,
round-trip reports, patch manifests, and "is the file the user opened the same
one the codec was proven against?".

An AssetId is content-addressed (sha256), so it is reproducible across machines
and stable across the retail/prototype/platform corpora. The *hint* fields (ext,
platform, source) are convenience, never identity — two AssetIds are equal iff
their bytes are.

Stdlib-only.
"""
import collections
import hashlib
import os

import re

# Legacy per-platform dump directories, pre-2026-07-25. Retained for a checkout
# still holding that layout; they are no longer how a platform is recognized.
_PLATFORM_HINTS = (
    ("ps2 retail", "ps2"),
    ("xbox retail", "xbox"),
    ("gc retail", "gc"),
)

#: Platform words as the canonical naming convention spells them, mapped to the
#: SDK's short codes. **The one table.** There were three — here, in
#: `validate.survey`, and in `validate.corpus` — and the two that were not
#: maintained both went silently wrong after a rename.
#: Both spellings of every platform appear in real directory names: the
#: canonical convention writes the word (`(Xbox 360)`, `(GameCube)`) and the
#: older bracketed one wrote the code (`[X360]`, `[GC]`). Consolidating the
#: three copies of this table dropped the codes, and `[X360] Burnout Revenge
#: Feb 2006` lost its platform — the exact silent-attribution failure the
#: consolidation was undertaken to prevent.
PLATFORM_WORDS = {
    "ps2": "ps2", "xbox": "xbox", "xbox 360": "x360", "x360": "x360",
    "gamecube": "gc", "gc": "gc", "ngc": "gc",
    "psp": "psp", "nintendo ds": "ds", "ds": "ds", "nds": "ds",
}

#: The word a person reads for each short code -- `PLATFORM_WORDS` the other
#: way round, and **the one table** for it, because a second copy is what the
#: note above records going wrong three times. Used wherever a platform is
#: shown rather than compared: `core.identify.Verdict.platform_phrase`,
#: `codecs.bgvmodel.platform_sentence`, `tools.openasset`'s Platform row.
PLATFORM_DISPLAY = {"ps2": "PS2", "xbox": "Xbox", "x360": "Xbox 360",
                    "gc": "GameCube", "psp": "PSP", "ds": "Nintendo DS"}


def platform_label(code):
    """The word for a platform code, or the code unchanged when it is not one.

    Returning the code rather than `""` for an unknown value keeps a caller
    that is showing an answer from silently showing nothing: a platform this
    table has not learned to spell is still a platform something measured.
    """
    return PLATFORM_DISPLAY.get(code, code)


_BRACKETED = re.compile(r"^\[([^\]]+)\]")
_PARENS = re.compile(r"\(([^()]+)\)")


def platform_from_name(name):
    """The platform a build **directory name** declares, or "".

    Reads both of the project's naming conventions, in the order they were
    used: the old one led with a bracketed platform (`[PS2] Burnout 2 ...`),
    the canonical one ends with a parenthesized platform word
    (`Burnout 2 (Retail) (NTSC-U) (SLUS-20497) (PS2)`).

    Why this is in `core` and not next to its callers: it had been written
    three times, and the copies that nobody re-ran after the 2026-07-25 rename
    stopped recognizing anything. One of them was `identity.platform_of`, which
    made every corpus asset's platform `""` — reported as `?` — and the other
    was the resolver that made the entire round-trip harness invisible. A rule
    about how this project names its own directories is engine knowledge and
    belongs in one place.
    """
    m = _BRACKETED.match(name.strip())
    if m:
        got = PLATFORM_WORDS.get(m.group(1).strip().lower())
        if got:
            return got
    # Last parenthesized group wins: the canonical format puts the platform
    # last, and an earlier group may legitimately be a region or a date.
    for part in reversed(_PARENS.findall(name)):
        got = PLATFORM_WORDS.get(part.strip().lower())
        if got:
            return got
    return ""


class AssetId(object):
    """Content identity of one asset blob, plus non-authoritative hints."""

    __slots__ = ("sha256", "size", "ext", "platform", "source")

    def __init__(self, sha256, size, ext="", platform="", source=""):
        self.sha256 = sha256
        self.size = size
        self.ext = ext
        self.platform = platform
        self.source = source

    @property
    def short(self):
        """First 12 hex digits — enough to disambiguate a 797-file corpus."""
        return self.sha256[:12]

    def as_dict(self):
        return collections.OrderedDict([
            ("sha256", self.sha256),
            ("size", self.size),
            ("ext", self.ext),
            ("platform", self.platform),
            ("source", self.source),
        ])

    def __eq__(self, other):
        # An identity with no digest is of a file read in part, and two of
        # those are not known to be the same file.
        return self is other or (
            isinstance(other, AssetId) and bool(self.sha256)
            and self.sha256 == other.sha256)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash(self.sha256)

    def __repr__(self):
        return "AssetId(%s, %d B, %s)" % (self.short, self.size,
                                          self.ext or "?")

    def __str__(self):
        who = self.source or self.ext or "asset"
        return "%s [%s, %d B]" % (who, self.short, self.size)


def of_bytes(blob, ext="", platform="", source=""):
    return AssetId(hashlib.sha256(blob).hexdigest(), len(blob),
                   ext.lower(), platform, source)


def platform_of(path):
    """The platform a file's **path** claims, or `""`. Witness `"name"`.

    Tries every directory component, outermost last, so a build directory names
    the platform of everything beneath it. Falls back to the legacy dump names
    for a checkout that still has them.

    **This is the weakest witness in `core.buildid.WITNESSES` that answers at
    all, and it stays that way on purpose.** A directory name is a claim about
    a build and never evidence from one: a file copied out of its build, or
    into a folder named for another platform, carries the new folder's claim
    and none of its own. So a caller that has the bytes must ask them first --
    `core.identify.verdict` sets `Verdict.platform` with witness `"content"`
    when a probe answers -- and may fall back to this only as witness
    `"name"`, saying which it used.

    `""` when nothing names one, and `""` is the whole of the fallback: this
    function has never guessed `ps2` and must not start. `tools.openasset` did
    the guessing instead (`platform=self.asset.platform or "ps2"`), which put a
    PS2 `Context` -- and with it `ctx.endian` -- on every file outside the
    corpus layout with no record that anything had been assumed.
    """
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    for part in parts:
        got = platform_from_name(part)
        if got:
            return got
    low = path.replace("\\", "/").lower()
    for needle, tag in _PLATFORM_HINTS:
        if needle in low:
            return tag
    return ""


def of_path(path, blob=None):
    """AssetId for a file. Reads it unless `blob` is supplied."""
    if blob is None:
        with open(path, "rb") as fh:
            blob = fh.read()
    return of_bytes(blob,
                    ext=os.path.splitext(path)[1],
                    platform=platform_of(path),
                    source=os.path.basename(path))

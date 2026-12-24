"""srcsdk.codecs.soundpair — find the other half of a two-file sound format.

Several sound formats in the corpus split one bank over two files: a
directory or header that says where the waves are, and a body that holds
them (PSP `.hwd`/`.hdt`, `.swm`/`.sdt`; Sony `.hd`/`.bd`; the Lemmings
`.sbk`/`.sbr`; Mercury `.msc` and its name list `.txt`). A codec reads its
own bytes; this module is the one place a codec reaches for the other half,
and only beside the file it was given (`Context.source`), never anywhere
else on the disk.

**Case-insensitive, same folder, same stem.** The corpus spells the same
pair `Car1.hwd`/`Car1.hdt` and `CAR1.hwd`/`CAR1.HDT`, so a lookup by exact
name finds half of them on a case-sensitive host. Directory listings only;
never raises.

**Nothing absolute leaves this module.** `shown()` gives the partner's name
relative to the file the user opened, which is what an outline or a note may
carry; an exported outline must not name anybody's disk.

Stdlib-only.
"""
import os

#: The largest partner read whole. The biggest body in the corpus is a
#: Burnout Legends `.sdt` of 1.0 MB and the biggest `.sbr` 741 KB; the cap
#: keeps a misnamed multi-gigabyte file from being pulled into memory.
MAX_PARTNER_BYTES = 64 << 20


def partner_path(source, exts):
    """The path of `<stem><ext>` beside `source` for the first `ext` held,
    or None. `exts` are lowercase and carry their dot."""
    try:
        source = os.fspath(source)
        if not source:
            return None
        from ..core import openable
        names = {name.casefold(): path for name, path in openable.siblings(source)}
    except (OSError, TypeError, ValueError):
        return None
    stem = os.path.splitext(stem_of(source))[0].casefold()
    for ext in exts:
        hit = names.get(stem + ext.casefold())
        if hit is not None:
            return hit
    return None


def read_partner(source, exts, limit=MAX_PARTNER_BYTES):
    """`(path, bytes)` of the partner, or `(None, None)`. Never raises."""
    path = partner_path(source, exts)
    if path is None:
        return None, None
    try:
        from ..core import openable
        got = openable.read(path, limit=limit)
        if got.problem or got.truncated or got.size > limit:
            return path, None
        return path, got.blob
    except (OSError, TypeError, ValueError):
        return path, None


def shown(path, source):
    """`path` as the user would name it from `source`'s folder: a bare file
    name when the two sit together, which is the only case this module
    finds. Forward slashes; never absolute."""
    if not path:
        return ""
    return stem_of(path, "")


def stem_of(source, default="sound"):
    """The file name the user opened, for track labels."""
    text = str(source or "").replace("\\", "/").rsplit("/", 1)[-1]
    return text or default

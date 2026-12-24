"""
srcsdk.knowledge.relations_crash — the crash junction, promoted out of a track.

The Migration Demonstration Sprint's second experiment found a relationship the
SDK had no way to state, and it is exactly the shape the relationship layer was
built for: **one subsystem turned out to contain another.**

Retail PS2 ships no `Crash` directory. The Xbox and GameCube ports ship 30
`tracks/Crash/crash_N.bcd`. That looks like a filesystem reorganization until
the bytes are hashed, at which point 15 of the 30 turn out to be **identical to
a PS2 track's own `<TRACK>_2.BCD`**. `.bcd` is replay **camera** data — the
sole loader is `CReplayCameraData::Setup(EGameMode)`, which picks the layer from
the game mode, and modes 7 and 14 are the crash modes — so a junction's `_2`
file is that track's crash-mode camera set. The ports promoted the set to a
first-class object with its own directory, numbering and Value Database page.

Two relations follow, and neither belongs in a codec:

    crash_3.bcd   equivalent_to   APTL_2.BCD      (the bytes are the same)
    APTL_2.BCD    part_of         asset:APTL      (already stated by layout)

`equivalent_to` is deliberate. `variant_of` would say these are two versions of
one thing; they are not — they are **one file addressed two ways**, and the
difference matters to a migration, which can move the bytes without converting
anything.

Why this producer exists rather than a note in `codecs/bcd.py`
--------------------------------------------------------------
A codec that had to know another build's file exists would be reading storage
from Layer 2, and `codecs/bcd.py` deliberately does not: it reads one file and
says what is in it. The join is made here, from content, where a producer is
allowed to look at siblings and at other builds.

Grade: `OBS`. Nothing is inferred — the digests either match or they do not,
and the producer computes them.

Stdlib-only.
"""
import hashlib
import os
import re

from ..core import provenance
from .model import Ref
from .relations import Producer, Relation, register

ORIGIN = "content"

#: Where a port keeps its promoted junctions, relative to a build's
#: **content root** — which `core.corpus.content_root` answers and this
#: module must not spell. 2026-08-20: both entries carried a leading
#: `Assets`, the level the 2026-08-19 shape normalization retired, so
#: `_promoted()` listed nothing on a corpus that holds the files and this
#: whole producer returned zero links. Measured: `<build>/Assets` exists in
#: 0 of 106 build directories.
_CRASH_DIRS = (os.path.join("tracks", "Crash"),
               os.path.join("TRACKS", "CRASH"))
#: The camera layer the crash game modes select inside a track.
_JUNCTION_LAYER = re.compile(r"_2\.bcd$", re.I)
#: A promoted junction file.
_PROMOTED = re.compile(r"^crash_\d+\.bcd$", re.I)
#: Layers smaller than this are the 80-byte empty placeholder. 339 of the
#: corpus's 788 `.bcd` files are one, and a placeholder is a free slot rather
#: than a junction.
_MIN_JUNCTION = 1000


def _digest(path):
    try:
        with open(path, "rb") as fh:
            return hashlib.md5(fh.read()).hexdigest()
    except (IOError, OSError):
        return None


def _is_build(d):
    """Is this directory a build root?

    **The marker is `.srcsdk/`, not `Assets/`.** Every build this project has
    recorded anything about carries a `META_DIR`, and the pre-2026-08-19
    layout's `Assets/` is accepted beside it so a checkout that still has the
    old shape keeps working — the same both-ways rule `content_root` uses.
    """
    from ..core import corpus as _corpus
    return (os.path.isdir(os.path.join(d, _corpus.META_DIR))
            or os.path.isdir(os.path.join(d, _corpus.LEGACY_CONTENT_DIR)))


def _build_root(path):
    """Walk up to this file's build root, or None."""
    d = os.path.dirname(os.path.abspath(path))
    for _ in range(8):
        if _is_build(d):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return None


@register
class CrashJunctionRelations(Producer):
    """`crash_N.bcd equivalent_to <TRACK>_2.BCD`, computed from the bytes.

    Fires on either end: opening a junction layer inside a track finds the
    promoted file, and opening a promoted file finds the layer. A consumer
    almost always arrives from the wrong end, which is the whole reason
    `about()` returns both directions.
    """

    name = "crash"
    priority = 40

    def available(self):
        ctx = self.ctx
        if ctx is None or not ctx.path:
            return False
        name = os.path.basename(ctx.path)
        return bool(_PROMOTED.match(name) or _JUNCTION_LAYER.search(name))

    def relations(self):
        path = os.path.abspath(self.ctx.path)
        if os.path.getsize(path) < _MIN_JUNCTION:
            return []
        mine = _digest(path)
        if mine is None:
            return []
        me = Ref("asset", os.path.basename(path))
        out = []
        for other, kind in self._candidates(path):
            if _digest(other) != mine:
                continue
            if os.path.abspath(other) == path:
                continue
            out.append(Relation(
                me, "equivalent_to", Ref("asset", os.path.basename(other)),
                ORIGIN, provenance.OBS,
                note=self._note(kind),
                locator=os.path.basename(os.path.dirname(other))))
        return out

    @staticmethod
    def _note(kind):
        if kind == "promoted":
            return ("byte-identical to this track's crash-mode camera set "
                    "(layer 2); the Xbox and GameCube ports promoted it to "
                    "a standalone crash junction file")
        return ("byte-identical to a track's crash-mode camera set -- "
                "this junction is that layer, addressed a second way")

    def _candidates(self, path):
        """Every file on the other side of the promotion, in this build tree.

        Searches the *sibling builds* as well as this one, because the whole
        finding is cross-build: PS2 has the layer and no `Crash` directory,
        and the ports have the reverse.
        """
        root = _build_root(path)
        if root is None:
            return []
        corpus = os.path.dirname(root)
        out = []
        promoted = bool(_PROMOTED.match(os.path.basename(path)))
        for build in self._builds(corpus, root):
            if promoted:
                out.extend((p, "layer") for p in self._layers(build))
            else:
                out.extend((p, "promoted") for p in self._promoted(build))
        return out

    @staticmethod
    def _builds(corpus, root):
        """This build first, then its siblings. Bounded: a corpus directory
        can hold dozens of builds and this runs on every file open."""
        yield root
        try:
            names = sorted(os.listdir(corpus))
        except (IOError, OSError):
            return
        for n in names:
            d = os.path.join(corpus, n)
            if d != root and _is_build(d):
                yield d

    @staticmethod
    def _promoted(build):
        from ..core import corpus as _corpus
        content = _corpus.content_root(build)
        for rel in _CRASH_DIRS:
            d = os.path.join(content, rel)
            if not os.path.isdir(d):
                continue
            for f in sorted(os.listdir(d)):
                if _PROMOTED.match(f):
                    yield os.path.join(d, f)

    @staticmethod
    def _layers(build):
        from ..core import corpus as _corpus
        base = _corpus.content_root(build)
        for tracks in ("TRACKS", "tracks"):
            root = os.path.join(base, tracks)
            if not os.path.isdir(root):
                continue
            for dp, dn, fn in os.walk(root):
                if os.path.basename(dp).lower() == "crash":
                    dn[:] = []
                    continue
                for f in sorted(fn):
                    if _JUNCTION_LAYER.search(f):
                        p = os.path.join(dp, f)
                        try:
                            if os.path.getsize(p) >= _MIN_JUNCTION:
                                yield p
                        except (IOError, OSError):
                            continue

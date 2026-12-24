"""
srcsdk.model.scenesource — one answer to "does this file have geometry?"

    verdict = scenesource.scene_of(path)
    if verdict:
        do_something_with(verdict.scene)
    else:
        print(verdict.reason)

**Four modules asked this question and three of them answered it themselves.**
`tools.blendercheck`, `tools.geomcheck` and `tools.exportaudit` each carried a
private extension-to-codec table, and the three tables disagreed:

    blendercheck   .psw .p2w .pss .rcx .rcf
    geomcheck      .psw .p2w .pss .rcx .rcf
    exportaudit    .psw      .pss .rcx      .bgd

The registry's own answer — every codec that implements `scene()` — is
**nine** extensions: `.psw .p2w .p1w .pss .rcx .rcf .bgd .rws .dff`. So the
best of the three tables saw 5 of 9, the union of all three saw 6, and the
disagreement was not a design decision anybody made. `.bgd` emits a point
cloud and two of the three tools could not see it; `.rws`/`.dff` emit a
RenderWare scene and none of them could.

That is the whole failure mode of a hardcoded type table: it is written once,
correctly, and then a codec grows a capability and nothing tells the table.
Here the question is put to the registry, so **a codec that gains `scene()`
becomes visible to every caller by existing** — which is the same bargain
`core.openable` makes for the file dialog and `core.verbs` makes for the
capability ledger.

A verdict, not None
-------------------
`core.trackasset` established the pattern and the reason: "this file has no
geometry" is at least four different facts, and a caller that gets `None`
cannot tell a car from a corrupt file. So the outcomes are named:

    SCENE        geometry, with triangles
    POINTS       a scene with vertices and no faces — `.bgd`'s lane nodes and
                 start grid are a point cloud, and that is faithful rather
                 than broken
    EMPTY        the codec produced a scene with nothing in it
    NOT_CLAIMED  the codec looked at the bytes and declined
    NO_CODEC     nothing in the registry reads this extension
    UNREADABLE   the codec refused the bytes — a fact about the file
    DEFECT       the codec raised a programming error — a fact about the SDK

`POINTS` exists because `tools.exportaudit` had already discovered it needed
the distinction and expressed it privately: an OBJ with no faces is not a
failed export, and it is not what a user pressing "Export" expects either.

What this is not
----------------
**It is not the textured scene.** `knowledge.resolve.textured_world_scene`
joins a world to its `.pss` sibling's materials and rasters, which needs the
corpus and therefore Layer 3. This module is Layer 2: it turns bytes into
geometry and knows nothing about where the file's neighbors are. A caller
that wants textures asks `resolve`; a caller that wants triangles asks here.

Stdlib-only apart from the SDK. Reads a file only when the caller does not
supply the bytes.
"""
import collections
import os

from ..codecs import base as codec_base


#: Outcomes, ordered from most to least geometry. The order is used by
#: `summary()` and is the order a reader should think in.
SCENE = "scene"
POINTS = "points"
EMPTY = "empty"
NOT_CLAIMED = "not-claimed"
NO_CODEC = "no-codec"
UNREADABLE = "unreadable"
#: The decode raised a **programming** error: the file is innocent and the SDK
#: is broken. Separated from `UNREADABLE` because they call for opposite
#: actions — one is a file to investigate, the other is a bug to fix — and
#: because collapsing them is how `png.spans()` stayed broken across 35 files
#: while every report said the format was merely unmodelled.
DEFECT = "defect"

#: Verdicts that carry a usable `Scene` object.
HAS_SCENE = (SCENE, POINTS)


class SceneVerdict(object):
    """What this file's geometry is, and when there is none, why not.

    Truthy exactly when there are triangles. `POINTS` is deliberately falsey
    while still carrying its scene: a caller writing an OBJ wants to know that
    what it is about to write has no faces, and one that is counting vertices
    can still reach `.scene`.
    """

    __slots__ = ("outcome", "scene", "codec", "reason", "path")

    def __init__(self, outcome, scene=None, codec=None, reason="", path=""):
        self.outcome = outcome
        self.scene = scene
        self.codec = codec
        self.reason = reason
        self.path = path

    def __bool__(self):
        return self.outcome == SCENE

    __nonzero__ = __bool__

    @property
    def has_scene(self):
        """A `Scene` object exists, whether or not it has faces."""
        return self.outcome in HAS_SCENE and self.scene is not None

    def as_dict(self):
        return {"outcome": self.outcome, "reason": self.reason,
                "codec": self.codec.name if self.codec else "",
                "path": os.path.basename(self.path)}

    def __repr__(self):
        return "<SceneVerdict %s %s>" % (self.outcome,
                                         os.path.basename(self.path))


# ---------------------------------------------------------------------------
# What the registry says
# ---------------------------------------------------------------------------
def scene_codecs():
    """Every registered codec that can produce a `model.mesh.Scene`.

    Asked of the class, not the instance, so a codec inheriting `scene()` from
    a base counts and a codec that merely has an attribute of that name on one
    object does not.
    """
    from .. import codecs                                  # noqa: F401
    return [c for c in codec_base.registry() if hasattr(type(c), "scene")]


def scene_extensions():
    """Lowercase extensions that a scene-bearing codec claims, weak included.

    A weak claim is still a claim a caller must be able to see; whether it
    survives is `sniff()`'s decision, not this function's.
    """
    out = set()
    for codec in scene_codecs():
        out.update(e.lower() for e in codec.ext)
        out.update(e.lower() for e in getattr(codec, "weak_ext", ()))
    return out


def codecs_for(path):
    """Every scene-bearing codec that claims this path's extension.

    Strong claimants first, then weak ones. **A weak extension can have more
    than one claimant and the order they registered in must never decide
    between them** — `.dat` is claimed weakly by four Generation 2/3 codecs,
    and returning the first of them handed `STREAMED.DAT` to whichever module
    imported earliest. Its `sniff()` then refused, correctly, and the 3D View
    reported `not-claimed` for a track carrying 1,389 meshes. Only the bytes
    can separate weak claimants, so this returns all of them and `scene_of`
    asks each in turn.

    **Extension only, deliberately.** Content identification is
    `codecs.base.identify`'s job and it is the stronger answer; this is the
    cheap first pass that decides whether reading the file is worth it at all.
    """
    ext = os.path.splitext(path)[1].lower()
    if not ext:
        return []
    codecs_ = scene_codecs()
    strong = [c for c in codecs_
              if ext in tuple(e.lower() for e in c.ext)]
    weak = [c for c in codecs_
            if ext in tuple(e.lower() for e in getattr(c, "weak_ext", ()))]
    return strong + weak


def strong_claimants(path):
    """The scene-bearing codecs that claim this path's extension **strongly**.

    A strong claim is `Codec.ext`; `weak_ext` is the other kind, and the
    difference is the whole reason `codecs_for` returns a list. `Codec.match`
    calls a strong extension claim a `DECLARED` match and makes it *"even when
    the signature is absent"*, because "the signature is missing" has two
    causes with opposite remedies — a truncated file, which its codec should
    be allowed to describe, and something else wearing the name, which
    nothing should touch. Only a caller that can see every claimant can tell
    those apart, which is why this is separated out and `scene_of` uses it.
    """
    ext = os.path.splitext(path)[1].lower()
    if not ext:
        return []
    return [c for c in scene_codecs()
            if ext in tuple(e.lower() for e in c.ext)]


def codec_for(path):
    """The first codec claiming this path's extension, or None.

    Kept for callers that only need to know whether *anything* claims the
    suffix. Where the answer decides what gets parsed, use `codecs_for` and
    let `sniff()` choose — see its docstring.
    """
    got = codecs_for(path)
    return got[0] if got else None


# ---------------------------------------------------------------------------
# The question
# ---------------------------------------------------------------------------
def scene_of(path, blob=None, sniff=True):
    """Decode `path` and return its geometry as a `SceneVerdict`.

    `blob` lets a caller that has already read the file avoid a second read --
    `tools.exportaudit` reads the whole file to sniff it and then parses the
    same bytes.

    **The whole file is sniffed, never a head.** `sniff()` is not required to
    decide from the first bytes; `psw` and `rcx` both read structure near the
    end, and a 4 KB window silently declined 52 of 245 assets while reporting a
    clean result. The file has to be read for parsing anyway.
    """
    candidates = codecs_for(path)
    if not candidates:
        return SceneVerdict(
            NO_CODEC, path=path,
            reason="no registered codec produces geometry for %s"
                   % (os.path.splitext(path)[1].lower() or "a file with no "
                      "extension"))
    if blob is None:
        try:
            from ..core import openable
            blob = openable.read_bytes(path)
        except OSError as exc:
            return SceneVerdict(UNREADABLE, codec=candidates[0], path=path,
                                reason="could not be read: %s" % exc)
    if sniff:
        # The bytes choose, not the registration order. Naming every codec
        # that was asked matters: with four codecs claiming `.dat`, "the
        # gen2static codec does not claim this file" is a true sentence about
        # the wrong codec, and it reads exactly like a decode regression.
        codec = next((c for c in candidates if c.sniff(blob)), None)
        if codec is None:
            # **A sole strong claimant is a claim, and refusing to ask it is
            # how a whole codec became unreachable** (register row RC-V22).
            # `codecs.bgv.sniff` returns False unconditionally and by argument
            # — three content tests were tried and the third found that an
            # Xbox 360 `static.dat` inflates to `00 00 00 3C`, "exactly as
            # version-shaped as anything a `.bgv` carries", so *"no content
            # test at this level can separate them"*. That is a fact about
            # `.dat`, not about `.bgv`; the codec still claims `.bgv`/`.btv`
            # strongly, decodes 45 placements from a retail one, and every
            # consumer had to pass `sniff=False` to reach it. Measured
            # 2026-09-06 over 631 files: 230 answered *"no codec claiming
            # this extension recognises these bytes (tried bgv)"* about files
            # the same codec reads.
            #
            # **Only when it is alone**, which is the whole point. `.dat` is
            # claimed weakly by three Generation 2/3 codecs and by no codec
            # strongly, so a `.dat` nothing sniffs stays `NOT_CLAIMED` --
            # returning the first of three would hand `STREAMED.DAT` to
            # whichever module imported earliest, which is the defect
            # `codecs_for` was written to remove. Two strong claimants for
            # one extension would be the same coin toss and are refused for
            # the same reason.
            sole = strong_claimants(path)
            if len(sole) != 1:
                return SceneVerdict(
                    NOT_CLAIMED, codec=candidates[0], path=path,
                    reason="no codec claiming this extension recognizes these "
                           "bytes (tried %s)"
                           % ", ".join(c.name for c in candidates))
            codec = sole[0]
    else:
        codec = candidates[0]
    parsed = codec_base.attempt(codec, "parse", blob,
                                codec_base.Context(source=path))
    got = parsed if parsed.failed else codec_base.attempt(
        codec, "scene", parsed.value)
    if got.failed:
        return SceneVerdict(DEFECT if got.is_defect else UNREADABLE,
                            codec=codec, path=path, reason=got.sentence())
    scene = got.value
    if scene is None or not scene.meshes:
        return SceneVerdict(EMPTY, scene, codec, path=path,
                            reason="this asset has no surfaces")
    if not scene.triangle_count():
        return SceneVerdict(
            POINTS, scene, codec, path=path,
            reason="%d vertices and no faces: this format's scene is a point "
                   "cloud (%s)"
                   % (scene.vertex_count(),
                      ", ".join(m.name for m in scene.meshes[:3])))
    return SceneVerdict(SCENE, scene, codec, path=path,
                        reason="%d triangles in %d mesh%s"
                               % (scene.triangle_count(), len(scene.meshes),
                                  "" if len(scene.meshes) == 1 else "es"))


def scenes_in(paths, blob_for=None):
    """`(path, SceneVerdict)` for each path. Never raises."""
    for path in paths:
        blob = blob_for(path) if blob_for else None
        yield path, scene_of(path, blob)


def summary(verdicts):
    """`{outcome: count}` in the module's own order, zeros included.

    Zeros are kept because a run with no `UNREADABLE` files should say so
    rather than leaving the reader to notice an absent line.
    """
    counts = collections.OrderedDict(
        (k, 0) for k in (SCENE, POINTS, EMPTY, NOT_CLAIMED, NO_CODEC,
                         UNREADABLE, DEFECT))
    for v in verdicts:
        counts[v.outcome] = counts.get(v.outcome, 0) + 1
    return counts

"""EXPLORE surface. Projections: backend objects in, ``models`` values out.

Everything here is a pure function of one backend object (a ``BuildRef``, a
``Health``, a ``Diagnosis``, an ``OpenAsset``). No I/O, no threads, no
state — which is what lets ``session`` stay about *transactions* and
``tasks_inspect`` about *rows*.

**Four functions that used to live here have gone back to the SDK**
(RC-C1, RC-C2, RC-C3, RC-C23). Each of them was a *backend rule* restated
in the adapter rather than a projection of a backend answer, and the SDK
now publishes a door for every one: ``knowledge.vehiclenames``
``identity_of_path`` (which car a disc path names), ``core.title.boot_file``
(what a build root boots), ``model.gamesource.is_image`` (whether a file is
a disc image, by content) and ``tools.openasset.capability_line`` (what a
person can do with an asset). The callers import those directly; nothing is
re-exported from here, so there is no second name for one rule.
"""
from __future__ import annotations

import os

from .. import kindnames, surface
from ..words import agree
from . import bootstrap, vocab
from .models import (BuildRefView, DiagnosisView, Health, PreviewSummary,
                     ValidationSummary)

bootstrap.ensure()

from srcsdk.core import formats, title  # noqa: E402


# ------------------------------------------------------------- identity ------
def platform_label(platform: str) -> str:
    """The SDK's key as it is written: *ps2* is *PS2*."""
    from srcsdk.core import corpus                             # noqa: PLC0415
    return corpus.PLATFORMS.get((platform or "").lower(), platform or "")


def game_title(ref) -> str:
    """One name for a game. A disc image was *Burnout 1* and the same disc as
    a folder *Burnout*, by the two lists that know them (2026-12-24)."""
    return title.canonical_title_name(ref.title)


def region_label(ref) -> str:
    """Where the build was sold, as a person writes it. The profiles spell
    Korea *kor* and the registry says *UNK* for a disc sold in Asia, whose
    canonical name states it: *Burnout Legends (Retail) (Asia) (...)*. What
    neither knows is left out.

    A disc sold in Korea or in the rest of Asia is coded *NTSC-J* like the
    Japanese one, and three *Burnout Revenge* on Xbox 360 had one name until
    2026-12-24; the canonical name tells them apart."""
    region = ref.region or ""
    named = (ref.canonical or "").split(") (")
    stated = named[1] if len(named) > 2 else ""
    if stated in ("Asia", "Korea"):
        return stated
    if (ref.identifier or "").upper().startswith(("SLKA", "ULKS")):
        return "Korea"          # by its serial; the image's list says NTSC-J
    if region.lower() not in ("", "unk", "kor"):
        return region
    if stated not in ("", "UNK", "RF"):
        return stated
    return "Korea" if region.lower() == "kor" else ""


#: Said of a build no witness names: a game of somebody else's on the disc,
#: a folder with half a game in it.
UNKNOWN_GAME = "A game SRC does not know"


def build_line(ref) -> str:
    """The build in one line a player reads: *Burnout 3 · PS2 · NTSC-U ·
    SLUS-21050*. ``BuildRef.describe`` is the engineering line, with its
    *(incomplete: no title, platform)*; what is not known is left out here,
    and Research lists it. *Retail* goes without saying; *Prototype* and
    *Demo* do not."""
    platform = platform_label(ref.platform)
    kind = ref.build_type if (ref.build_type or "").lower() != "retail" else ""
    parts = [p for p in (game_title(ref), platform, region_label(ref),
                         ref.identifier, kind) if p]
    return " · ".join(parts) or ref.canonical or UNKNOWN_GAME


def build_ref_view(ref) -> BuildRefView:
    """``core.buildid.BuildRef`` -> value; :func:`build_line` is the line."""
    if ref is None:
        return BuildRefView()
    return BuildRefView(
        title=game_title(ref), platform=ref.platform, region=ref.region,
        identifier=ref.identifier, build_type=ref.build_type, build=ref.build,
        canonical=ref.canonical, build_label=ref.build_label,
        sha256=ref.sha256, release=ref.release, complete=bool(ref.complete),
        missing=tuple(ref.missing), line=build_line(ref),
        platform_label=platform_label(ref.platform),
        region_label=region_label(ref))


def health_view(h) -> Health:
    """``knowledge.sourcehealth.Health`` -> value, with its user word."""
    word = vocab.health(h)
    author = surface.contributed("backend")
    note = author.health_note(h) if author is not None else ""
    return Health(state=h.state, user_word=word.user,
                  sentence=agree("%s\n\n%s" % (h.sentence, note) if note
                                 else h.sentence),
                  build=h.build or "", serial=h.serial or "",
                  region=h.region or "", label=h.label or "",
                  checked=int(h.checked or 0), differing=tuple(h.differing or ()),
                  missing=tuple(h.missing or ()), scope=h.scope or "",
                  seconds=float(h.seconds or 0.0),
                   reference=getattr(h, "reference", "") or "",
                   classification=getattr(h, "classification", "") or "",
                   evidence=tuple(getattr(h, "evidence", ()) or ()))


def diagnosis_view(note) -> DiagnosisView:
    return DiagnosisView(title=note.title,
                         what=kindnames.in_sentence(note.what),
                         severity=note.severity,
                         user_word=vocab.diagnosis(note).user,
                         limitation=note.limitation or "",
                         unlocks=note.unlocks or "", detail=note.detail or "")


def described(name: str) -> tuple[str, str]:
    """``(label, subsystem)`` of a file by its path alone, for a list:
    ``core.formats.describe``, except for a name that is known to mislead."""
    known = kindnames.named_otherwise(name)
    if known is not None:
        return known
    try:
        d = formats.describe(kindnames.set_aside(name))
    except Exception:                                        # noqa: BLE001
        return "", ""
    return (d[0], d[1] or "") if d else ("", "")


def format_label(name: str) -> str:
    """What a list calls a file, or ``""``."""
    return described(name)[0]


def level_label(loc) -> str:
    """What a breadcrumb button says: a file name, never a whole path
    (``ContextLevel.label``)."""
    text = str(loc)
    if loc.segments:
        text = loc.segments[-1].key
    return os.path.basename(text.replace("\\", "/").rstrip("/")) or text


# ---------------------------------------------------------------- asset ------
def picture_name(track) -> str:
    """What a list of pictures calls one."""
    return kindnames.picture(str(getattr(track, "title", "") or track.label),
                             surface.authoring())


def pictures(a) -> tuple:
    """The pictures the open file has, or else the ones its model wears from
    the files beside it (``tasks_scene.borrow_pictures``)."""
    return tuple((getattr(a, "previews", None) or {}).get("image") or
                 getattr(a, "borrowed", ()))


def preview_summary(a) -> PreviewSummary:
    """Counts and labels of what ``OpenAsset.previews`` holds; no bytes."""
    previews = a.previews or {}
    scene = a.scene
    images = pictures(a)
    audio = previews.get("audio") or []
    video = previews.get("video") or []
    extents = previews.get("extents") or []
    bounds: tuple = ()
    meshes = vertices = triangles = 0
    if scene is not None and getattr(scene, "meshes", None):
        meshes = len(scene.meshes)
        try:
            vertices = int(scene.vertex_count())
            triangles = int(scene.triangle_count())
            bounds = tuple(tuple(float(v) for v in corner)
                           for corner in scene.bounds())
        except Exception:                                    # noqa: BLE001
            bounds = ()
    author = surface.contributed("backend")
    return PreviewSummary(
        database_editable=(author is not None
                           and author.database_editable(a)),
        kinds=tuple(sorted({*previews, *(("image",) if images else ())})),
        scene_meshes=meshes,
        scene_vertices=vertices, scene_triangles=triangles,
        scene_bounds=bounds, image_tracks=len(images),
        images=tuple((picture_name(t), int(t.width),
                      int(t.height)) for t in images),
        audio_tracks=len(audio),
        audio_playable=sum(1 for t in audio if getattr(t, "playable", False)),
        video_tracks=len(video), extents=len(extents),
        decoded_records=(not any((meshes, images, audio, video, extents, previews.get("text")))
                         and getattr(a, "outline", None) is not None
                         and any(bool(node.fields) for node, _depth in a.outline.walk())))


def is_shipped(a) -> bool:
    """Whether the open file is byte for byte one of a disc SRC knows."""
    from srcsdk.knowledge import heldbuilds                   # noqa: PLC0415
    return heldbuilds.is_shipped(
        getattr(getattr(a, "asset", None), "sha256", "") or "")


def damage(a):
    """The diagnosis that says this file is cut short or damaged, where its
    reader never came to check it, or ``None``. Half a Burnout 1 car on Xbox
    had no mark on its row and nothing on its page (2026-12-24)."""
    from srcsdk.core import diagnostics                        # noqa: PLC0415
    if a.report is not None:
        return None
    return next((note for note in a.notes if note.title in (
        diagnostics.INCOMPLETE_ASSET, diagnostics.CORRUPT_ASSET)), None)


def validation_summary(a) -> ValidationSummary:
    r = a.report
    if r is None:
        note = damage(a)
        return ValidationSummary(False, None) if note is None else \
            ValidationSummary(False, False,
                              user_word=vocab.diagnosis(note).user,
                              reasons=(note.what,))
    c = r.counts()
    return ValidationSummary(
        True, bool(r.ok), int(c.get("ERROR", 0)), int(c.get("WARN", 0)),
        int(c.get("INFO", 0)), r.subject or "",
        vocab.validation(r, is_shipped(a)).user,
        tuple((k, str(r.stats[k])) for k in sorted(r.stats)),
        tuple('%s: %s%s' % (i.code, i.message, ' [' + i.where + ']' if i.where else '')
              for i in r.sorted_issues() if i.severity in ('ERROR', 'WARN')))

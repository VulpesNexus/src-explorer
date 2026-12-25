"""EXPLORE surface. One level of a container as ``ChildRow`` rows (map §2.3).

Three shapes, and they are kept apart because the backend keeps them apart:

* a **disc image** — ``core.discfs.listdir``: a directory is listed and does
  not open (P4), a file opens through its locator with no extraction;
* a **game folder** — the OS listing, directories first, the format's label
  from ``core.formats.describe`` as the detail;
* an opened asset whose codec **declares members** (``.TXD`` today) — the
  codec's ``Member`` rows, ``opens`` per member, addressed by
  ``Locator.child(codec, key)`` as ``Explorer.member_locator`` does.

A car row carries the game's own display name when the session has read
it (``knowledge.vehiclenames``), and its id (``MSCLCAR1``) always. Which
car a path names is ``vehiclenames.identity_of_path``: that is the inverse of
the engine's own path builder, the SDK owns it, and the adapter used to derive
it a second time (RC-C1). Burnout Revenge has no such builder: its cars have
the code ``knowledge.entities`` gives them (:func:`car_of_path`).
"""
from __future__ import annotations

import os
import re
from functools import lru_cache

from . import bootstrap
from .compose import described, format_label
from .models import ChildRow

bootstrap.ensure()

from srcsdk.core import (buildid, corpus, discfs, formats, locator as locator_mod,
                         role, title)  # noqa: E402
from srcsdk.knowledge import foreigngames  # noqa: E402
from srcsdk.knowledge.vehiclenames import identity_of_path  # noqa: E402


class _BuildPath(str):
    """A normal internal path carrying the already resolved build anchor.

    ChildRow has no build field and the app passes only internal_path to
    format_family. Keeping the anchor on the string avoids a global path map,
    which would confuse two open builds with the same relative file name.
    """

    def __new__(cls, path: str, build_key: str, home: str = ""):
        obj = super().__new__(cls, path)
        obj.build_key = build_key
        obj.home = home
        return obj


@lru_cache(maxsize=128)
def _build_key(host: str, *, image: bool = False) -> str:
    """The Explorer's BuildRef SHA-256, once per listed source, not per row."""
    try:
        if image:
            return discfs.build_ref(host).sha256 or ""
        ref = buildid.ref_of_folder(host)
        if ref is not None:
            return ref.sha256 or ""
    except Exception:                                        # noqa: BLE001
        pass
    return ""


@lru_cache(maxsize=128)
def _home(host: str, *, image: bool = False) -> str:
    """The folder Burnout has on a disc of several games, where all of that disc
    is open; ``""`` for any other game, and for a copy of that folder alone."""
    folder = foreigngames.home(_build_key(host, image=image))
    if not folder or image or os.path.isdir(os.path.join(host, folder)):
        return folder
    return ""


#: Burnout Revenge keeps its cars by tier and region: ``PVEH/HIGH/AS/CAR1A.BGV``.
_TIERED = re.compile(r"(?i)/pveh/([a-z]{4}/[a-z]+/car\w+)\.bgv$")


def car_of_path(internal_path: str) -> str:
    """The code of the car a file is the model of (``tasks_entities``), or
    ``""``: what a row is called by in the tree."""
    tiered = _TIERED.search("/" + internal_path.replace("\\", "/"))
    return tiered[1].upper() if tiered else identity_of_path(internal_path)


def disc_rows(image: str, directory: str, names: dict[str, str]
              ) -> tuple[ChildRow, ...]:
    rows = []
    build_key, home = _build_key(image, image=True), _home(image, image=True)
    for e in discfs.listdir(image, directory):
        identity = car_of_path(e.internal_path)
        display = names.get(identity, "") if identity else ""
        rows.append(ChildRow(
            locator=e.locator, name=e.name, display=display or e.name,
            kind="dir" if e.is_dir else "file",
            size=None if e.is_dir else e.size, opens=not e.is_dir,
            identity=identity,
            detail="" if e.is_dir else format_label(e.internal_path),
            internal_path=_BuildPath(e.internal_path, build_key, home),
            container=e.container))
    return tuple(rows)


def folder_rows(root: str, directory: str, names: dict[str, str]
                ) -> tuple[ChildRow, ...]:
    folder = os.path.normpath(os.path.join(root, directory.lstrip("/\\")))
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return ()
    # The SDK's own notes about a copy it extracted. They were never on the
    # disc, and the tree calls this list "Folders on the disc".
    entries = [d for d in entries if d.name != corpus.META_DIR]
    entries.sort(key=lambda d: (not d.is_dir(), d.name.upper()))
    rows = []
    build_key, home = _build_key(root), _home(root)
    for d in entries:
        internal = "/" + os.path.relpath(d.path, root).replace("\\", "/")
        identity = car_of_path(internal)
        display = names.get(identity, "") if identity else ""
        is_dir = d.is_dir()
        size = None
        if not is_dir:
            try:
                size = d.stat().st_size
            except OSError:
                size = None
        rows.append(ChildRow(
            locator=d.path, name=d.name, display=display or d.name,
            kind="dir" if is_dir else "file", size=size, opens=not is_dir,
            identity=identity, detail="" if is_dir else format_label(internal),
            internal_path=_BuildPath(internal, build_key, home),
            container="folder"))
    return tuple(rows)


#: The subsystem of a file whose format the SDK's table gives none, or only
#: the console or the wrapping it comes in: *Show: Tracks* had no file of a
#: DS game, and no collision, racing line, or light glow of any (2026-12-24).
_OF_NONE = frozenset(("", "container", "collision", "ds", "unclassified"))
_SUBSYSTEM = {ext: word for word, exts in {
    "car": ".tag",
    "world": ".bsp .crs .eds .helpsri .hit .mut .nbg .ngp .nob .pgs .rgd "
             ".si2 .sr2 .sri .sth .xbw",
    "audio": ".bd .gcb .hd .hwm .iop .msc .raw .sbk .sbr .sdat .swm .ulw .wav",
    "texture": ".bg .bnr .bum .char .chr .dds .grd .map .pag .plt .rgb .tif "
               ".tiff .xbx",
    "geometry": ".con .eff",
    "font": ".fnt .mfn .otf .pf .pfr .ttf",
    "text": ".cfg .cue .dir .ed .idx .pls .ref",
    "parameters": ".kfs .lst .rle",
    "video": ".asf .wmv",
}.items() for ext in exts.split()}
#: The DS keeps a car's model and a track's list under extensions that say
#: neither, in folders that do.
_DS_FOLDER = re.compile(r"(?i)/game_data/(?:(cars|enemy|traffic)/[^/]+\.eff|"
                        r"tracks/.+\.lst)$")


def _subsystem(path: str, word: str) -> str:
    """``word``, or what the file is about where that says nothing of it."""
    if word not in _OF_NONE:
        return word
    placed = _DS_FOLDER.search("/" + path.replace("\\", "/"))
    if placed:
        return "car" if placed[1] else "world"
    return _SUBSYSTEM.get(os.path.splitext(path)[1].lower(), word)


def format_family(path: str, *, is_dir: bool = False) -> str:
    """The SDK subsystem word used by the tree's mark and accessible text.

    A shipped, digest-keyed census table recognizes other games' full folders
    and files without opening each listed asset. A stray foreign file is
    recognized by role.of_path from its name. The normal format description
    handles Burnout assets. Unknown builds never inherit another build's path.
    """
    try:
        if foreigngames.is_foreign(getattr(path, "build_key", ""), path,
                                   is_dir=is_dir,
                                   home=getattr(path, "home", "")):
            return "foreign"
        if is_dir:
            return ""
        if role.of_path(path).role == role.FOREIGN:
            return "foreign"
        label, word = described(path)
    except Exception:                                        # noqa: BLE001
        return ""
    return _subsystem(path, word)


def member_rows(host: str, codec, members) -> tuple[ChildRow, ...]:
    """The codec's declared members (P3), each saying whether it opens (P4)."""
    base = locator_mod.parse(host)
    rows = []
    for m in members:
        rows.append(ChildRow(
            locator=str(base.child(codec.name, m.key)), name=m.label,
            display=m.label, kind="member", size=m.size, opens=bool(m.opens),
            identity=m.key, detail=m.kind or "", internal_path=m.path or "",
            container=codec.name))
    return tuple(rows)


def measured_family(asset) -> str:
    """Content beats an extension when the identifier measured a program or a
    movie: a `.PSS` opened on its own is a track by its name.

    Unidentified content returns no override; path-only listing remains cheap.
    Music on Xbox (``.wma``) is in the container of its movies and begins like
    one, so there only a stream of pictures makes a movie.
    """
    detected = getattr(getattr(asset, "verdict", None), "detected", None)
    family = getattr(detected, "family", "")
    if family == "video" and getattr(detected, "probe", "") == "asf" and not (
            asset.model is not None and asset.model.ordered("video")):
        return ""
    return family if family in ("executable", "video") else ""

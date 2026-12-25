"""EXPLORE surface. Where an export goes and what it is called (2026-12-23).

A person who exports two cars into one folder has two cars there. So an
export carries the name the car or the track has in the game, several files
go in a folder of their own, and nothing that is already there is replaced:

* *Compact Type 1.glb*, *Silver Lake Northbound.glb*
* *Compact Type 1 - textures/*, *Compact Type 1 - sounds, full detail/*
* *Compact Type 1 (2).glb*, where another file has the first name

Before this every track of Burnout 3 was ``C3_V1_STREAMED.glb`` and every
car's first paint was ``paint.png``, in the folder that was chosen, and the
second export replaced the first without a word.

The writers (``tasks_preview``, ``tasks_gltf``, ``tasks_fonts``) are given a
folder and write into it; this module chooses the folder and the name.
"""
from __future__ import annotations

import contextlib
from dataclasses import dataclass, field, replace
import filecmp
import os
import re
import time
from typing import Any, Callable

from . import (bootstrap, compose, leftovers, tasks_entities, tasks_gltf,
               tasks_inview, tasks_layers, tasks_preview, tasks_scene,
               tasks_track_scene)

#: The longest name an export gets, its ending and its number not counted. A
#: Windows path has room for 260 characters, and the chosen folder needs some.
LONGEST = 80
#: Names Windows keeps for itself, with or without an ending.
_KEPT = re.compile(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(?=\.|$)")

#: What a folder of each export is called after the name of its subject.
FOLDERS = {"mesh": "mesh", "textures": "textures", "audio": "sounds",
           "streams": "streams", "font": "font", "scene": "3D scene",
           "movie": "movie"}


@dataclass(frozen=True)
class Placed(tasks_preview.ExportResult):
    """An export where it ended up. ``said`` names it, ``folder`` is what
    *Open folder* opens, and ``files`` are the files there now."""

    said: str = ""
    folder: str = ""


@dataclass(frozen=True)
class LeftOut:
    """What a person switched off, hid, or left out by *Isolate* in the 3D view
    of ``source``, and what they switched on (``added``). An export of that
    file is as they left it, and says what it goes without; what the view
    starts without is each export's own to treat (``tasks_inview``)."""

    source: str = ""
    parts: dict = field(default_factory=dict)       # {placement: its label}
    said: tuple = ()
    added: dict = field(default_factory=dict)

    def of(self, address: str) -> "LeftOut":
        """This, for the file it is about, and nothing for another."""
        def plain(path):
            return str(path).replace("\\", "/").casefold()
        return self if plain(self.source) == plain(address) else LeftOut()


def file_name(text: str) -> str:
    """``text`` as the name of a file, without an ending: legal on Windows
    and no longer than :data:`LONGEST`."""
    name = tasks_preview.safe_name(str(text or "").replace(" · ", " - "))
    name = _KEPT.sub(r"\1_", name)
    return name[:LONGEST].rstrip(" .") or "untitled"


def known_name(address: str, part: bool | None = None) -> str:
    """The name a person knows what is at ``address`` by, as a file name
    (``tasks_entities.export_name``), or the file's own."""
    own = tasks_preview.as_is_name(address)
    stem, ending = os.path.splitext(own)
    return file_name(tasks_entities.export_name(address, part) or (
        # The end of *SLUS_204.97* is a part of the name.
        own if ending[1:].isdigit() else stem))


def _numbered(outdir: str, name: str, ending: str = ""):
    """*name*, *name (2)*, *name (3)*, as paths in ``outdir``."""
    yield os.path.join(outdir, name + ending)
    number = 2
    while True:
        yield os.path.join(outdir, "%s (%d)%s" % (name, number, ending))
        number += 1


def _tree(folder: str) -> dict[str, int]:
    return {os.path.relpath(os.path.join(at, name), folder).casefold():
            os.path.getsize(os.path.join(at, name))
            for at, _dirs, names in os.walk(folder) for name in names}


def _same(made: str, there: str) -> bool:
    """Whether two files, or two folders, hold the same bytes."""
    try:
        if os.path.isfile(made) and os.path.isfile(there):
            return filecmp.cmp(made, there, False)
        if not (os.path.isdir(made) and os.path.isdir(there)):
            return False
        names = _tree(made)
        return names == _tree(there) and all(
            filecmp.cmp(os.path.join(made, name), os.path.join(there, name),
                        False) for name in names)
    except OSError:
        return False


def _take_back(files, at: str) -> None:
    """Remove what this export has just written at ``at``, nothing else."""
    for path in files:
        os.remove(path)
    if os.path.isdir(at):
        for folder in {os.path.dirname(path) for path in files} - {at}:
            os.rmdir(folder)
        os.rmdir(at)


def _free(outdir: str, name: str, ending: str = "") -> str:
    return next(path for path in _numbered(outdir, name, ending)
                if not os.path.lexists(path))


def copy_path(address: str, outdir: str, name: str = "") -> str:
    """Where one of several files copied as they are goes: under its own name,
    after the car's or the track's, since every class has a *CAR1.BGV*."""
    subject = tasks_entities.export_name(address, False)
    stem, ending = os.path.splitext(name or tasks_preview.as_is_name(address))
    ending = "." + tasks_preview.safe_name(ending[1:]) if ending[1:] else ""
    return _free(outdir, file_name(" - ".join(filter(None, (subject, stem)))),
                 ending)


@contextlib.contextmanager
def stoppable(surface: Any):
    """Around one export on a worker: *Stop* ends it before its next file, or
    inside a long copy or a decode, whichever writer runs."""
    from srcsdk.core import atomicwrite, decodecontrol         # noqa: PLC0415
    if surface is None or not hasattr(surface, "raise_if_cancelled"):
        yield
        return

    def wanted() -> bool:
        return not getattr(surface, "cancelled", False)
    try:
        with atomicwrite.while_wanted(wanted), \
                decodecontrol.cancellable(wanted):
            yield
    except (atomicwrite.Stopped, decodecontrol.DecodeCancelled):
        surface.raise_if_cancelled()
        raise


def settle(folder: str, at: str, files) -> tuple[str, ...]:
    """Give a finished export folder its name; ``files`` where they are now."""
    for _again in range(15):
        try:
            os.replace(folder, at)
            break
        except PermissionError:         # a scanner reads what was just written
            time.sleep(0.2)
    else:
        os.mkdir(at)
        for path in files:
            there = os.path.join(at, os.path.relpath(path, folder))
            os.makedirs(os.path.dirname(there), exist_ok=True)
            os.replace(path, there)
        leftovers.remove(folder)
    return tuple(os.path.join(at, os.path.relpath(path, folder))
                 for path in files)


def saved(result: Any) -> Placed:
    """An export the person named in a file chooser, with its sentence."""
    if isinstance(result, Placed):
        return result
    from ..words import counted                                 # noqa: PLC0415
    what = os.path.basename(result.files[0]) if len(result.files) == 1 \
        else counted(len(result.files), "file")
    return Placed(result.kind, tuple(result.files), result.outdir,
                  getattr(result, "note", ""),
                  "Exported %s to %s." % (what, result.outdir), result.outdir)


def place(address: str, outdir: str, kind: str,
          write: Callable[[str, str], Any], part: bool | None = None,
          more: str = "", called: str = "") -> Placed:
    """Run ``write(folder, name)`` and settle what it wrote in ``outdir``.

    It writes into a new folder that says it is unfinished, and that goes
    again when the export is stopped or fails (``leftovers``). Several files
    stay in the folder, which has its own name once they are all there; a
    single one is moved out of it and carries the subject's name itself. What is
    there already under the name is compared: the same bytes are not kept
    twice, and anything else is left alone. ``more`` is put after the name:
    the paint a car is exported in. ``called`` is the name of what is more
    than the one file: a track with both its ways round.
    """
    from ..words import counted                                 # noqa: PLC0415
    name, word = (file_name(called) if called else known_name(
        address, part)) + more, FOLDERS[kind]
    # *Compact Type 1 - sounds, full detail* says it already.
    title = name if word in name.casefold() else "%s - %s" % (name, word)
    ending = ""
    os.makedirs(outdir, exist_ok=True)
    folder = _free(outdir, title + leftovers.UNFINISHED)
    with leftovers.unfinished(folder):
        os.mkdir(folder)
        made = write(folder, name)
        files = tuple(made.files)
        if len(files) == 1:
            title, ending = os.path.splitext(os.path.basename(files[0]))
            if not title.casefold().startswith(name.casefold()) and (
                    kind != "audio" or tasks_entities.export_name(address)):
                title = "%s - %s" % (name, title)   # a car's one picture
            at = _free(outdir, title, ending)
            os.replace(files[0], at)
            os.rmdir(folder)
            files = (at,)
        else:
            at = _free(outdir, title)
            files = settle(folder, at, files)
    note, first = getattr(made, "note", ""), title + ending
    for there in _numbered(outdir, title, ending):
        if there == at:
            break
        if _same(at, there):
            names = (there,) if os.path.isfile(there) else tuple(
                os.path.join(there, os.path.relpath(p, at)) for p in files)
            _take_back(files, at)
            return Placed(made.kind, names, outdir, note,
                          "%s is in %s already, and it is the same."
                          % (os.path.basename(there), outdir),
                          there if os.path.isdir(there) else outdir)
    whole = os.path.isdir(at)
    said = "Exported %s to %s." % (
        (counted(len(files), "file"), at) if whole
        else (os.path.basename(at), outdir))
    if os.path.basename(at) != first:
        said += " %s was there already and was left as it is." % first
    return Placed(made.kind, files, outdir, note, said, at if whole else outdir)


def opened(address: str) -> Any:
    """The file at ``address``, for a page that shows it unopened."""
    from .tasks_scene import open_model                        # noqa: PLC0415
    asset = open_model(address)
    if asset.failed:
        raise ValueError("SRC could not read %s, so nothing was exported."
                         % tasks_preview.as_is_name(address))
    return asset


def _painted(asset: Any, paint: str | None) -> str:
    """" (Color 5)" for a car in a paint that is not its first."""
    choice = tasks_scene.choose_paint(tasks_scene.paints(asset), paint)
    return "" if choice is None or choice.default else \
        " (%s)" % file_name(choice.name)


def _shown_alone(asset: Any, left: LeftOut) -> str:
    """The one vehicle that is shown of a file of many, or ""."""
    if not left.parts or not getattr(tasks_scene.scene_of(asset), "lineup",
                                     None):
        return ""
    return tasks_inview.InView(tasks_scene.data_for_asset(
        asset, materials=False), left).vehicle


def _of_many(asset: Any, left: LeftOut) -> str:
    """" (Car taxi)" for the one that was chosen, as :func:`_painted`."""
    name = _shown_alone(asset, left)
    return name and " (%s)" % file_name(tasks_layers.vehicle_name(name))


def scene(asset: Any, outdir: str, surface: Any = None, whole: bool = False,
          paint: str | None = None, left: LeftOut | None = None,
          **how: Any) -> Placed:
    """The 3D scene as glTF. ``whole`` is the whole track a file belongs to."""
    path = str(asset.path)
    left = (left or LeftOut()).of(path)
    return place(path, outdir, "scene", lambda folder, name:
                 tasks_gltf.export_scene(
                     asset, folder, sidecars=whole, surface=surface,
                     paint=paint, stem=name, left=left, **how),
                 _alone(path, whole),
                 _of_many(asset, left) + _painted(asset, paint))


def mesh(asset: Any, outdir: str, surface: Any = None, whole: bool = False,
         paint: str | None = None, left: LeftOut | None = None,
         content: Any = None) -> Placed:
    """The same as an OBJ, its materials, and its pictures."""
    path = str(asset.path)
    left = (left or LeftOut()).of(path)
    return place(path, outdir, "mesh", lambda folder, name:
                 tasks_preview.export_mesh(
                     asset, folder, paint, name, left, whole, content,
                     surface),
                 _alone(path, whole),
                 _of_many(asset, left) + _painted(asset, paint))


def _alone(path: str, whole: bool) -> bool | None:
    """The ``part`` of :func:`known_name`: a file of a track by itself has its
    own name beside the track's."""
    return False if whole else \
        tasks_track_scene.offer(path).supported or None


def opens_whole(asset: Any, whole: bool = True) -> bool:
    """Whether a 3D export of this file is of its whole track: ``whole`` as
    the page has it, and always for a file with no shapes of its own."""
    return tasks_track_scene.offer(str(asset.path)).supported and (
        whole or not tasks_gltf.state(asset).ok)


def textures(asset: Any, outdir: str, levels: bool = False,
             left: LeftOut | None = None) -> Placed:
    """``levels``: also the smaller copies the file keeps of each picture,
    174 of the 204 files of one Xbox 360 car. Of a file of many vehicles, the
    pictures of the ones that are shown."""
    path = str(asset.path)
    left = (left or LeftOut()).of(path)
    worn = _worn(asset, left)
    if worn == []:
        raise ValueError("The vehicles that are shown wear no picture that "
                         "this file holds.")
    done = place(path, outdir, "textures", lambda folder, _name:
                 tasks_preview.export_textures(asset, folder, levels, worn),
                 more=_of_many(asset, left))
    return done if worn is None else replace(done, note="\n".join(filter(
        None, (done.note, "Left out, as in the view: the textures of the "
                          "vehicles that are not shown."))))


def _worn(asset: Any, left: LeftOut) -> list | None:
    """The file's pictures that the vehicles still shown wear, or None where
    all of them are."""
    if not left.parts or not getattr(tasks_scene.scene_of(asset), "lineup",
                                     None):
        return None
    view = tasks_inview.InView(tasks_scene.data_for_asset(
        asset, materials=False), left)
    seen = {part.vehicle for part in view.parts.values()}
    if seen >= {part.vehicle for part in view.data.parts if part.index in
                view.layers.opening_parts(view.data)}:
        return None
    wears = {batch.material for batch in view.data.batches
             if batch.part in view.parts}
    names = {row.texture for row in tasks_scene.appearance_for(asset)[0]
             if row.name in wears}
    return [track for track in compose.pictures(asset) if track.label in names]


def track_textures(worlds, outdir: str, surface: Any = None,
                   levels: bool = False, called: str = "") -> Placed:
    """Every picture of the track these worlds are of, in one folder."""
    return place(worlds[0], outdir, "textures", lambda folder, _name:
                 tasks_preview.export_textures(
                     None, folder, levels,
                     tasks_track_scene.pictures(worlds, surface)),
                 False, called=called)


def audio(asset: Any, outdir: str) -> Placed:
    return place(str(asset.path), outdir, "audio", lambda folder, _name:
                 tasks_preview.export_audio(asset, folder))


def movie(asset: Any, outdir: str) -> Placed:
    return place(str(asset.path), outdir, "movie", lambda folder, name:
                 tasks_preview.export_movie(asset, folder, stem=name))


def streams(asset: Any, outdir: str) -> Placed:
    return place(str(asset.path), outdir, "streams", lambda folder, name:
                 tasks_preview.export_streams(asset, folder, name))

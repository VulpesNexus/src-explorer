"""EXPLORE surface. What a file goes without, opened away from its game.

A car keeps some of its textures in a file all cars share, and a track is
several files. Opened alone, the car has gray glass and the track is patches of
stand-in colors, under *Ready* and with no word why (2026-12-24). The readers
know which file each of them wanted: this is their answer as the one line a
page shows over the picture, or ``""`` where nothing is missing.
"""
from __future__ import annotations

import re

from srcsdk.core import title

from . import tasks_scene

REMEDY = "Open the whole game, as a folder or a disc image, to see all of it."
_FILE = re.compile(r"[\w*]*\.\w{2,4}\b")
_LACK = re.compile(r"beside|was not found|damaged|cut short")
_AWAY = re.compile(r"beside|was not found")
_NEEDED = re.compile(r"(?:keeps this texture in|wears) (.+?),? "
                     r"(?:and that file was not found|which the game keeps)")


def _are(many: int) -> str:
    return "is" if many == 1 else "are"


def _named(files, where: str, rest: str) -> str:
    files = list(dict.fromkeys(files))
    if len(files) > 4:
        files[3:] = ["%d more files" % (len(files) - 3)]
    names = files[0] if len(files) == 1 else " and ".join(files) \
        if len(files) == 2 else "%s, and %s" % (", ".join(files[:-1]), files[-1])
    return "%s %s not %s, so %s %s" % (
        names, _are(len(files)), where, rest, REMEDY)


def of_track(notes, materials) -> str:
    """``notes`` are what the track's readers say of its files
    (``knowledge.resolve``, ``dstrack``, ``b1xboxtrack``)."""
    lacks = [note for note in notes if _LACK.search(note)]
    away = [name for note in lacks if _AWAY.search(note)
            for name in _FILE.findall(re.split(r"\. |, so ", note)[0])]
    harm = [note for note in lacks if not _AWAY.search(note)]
    bare = not materials or any(
        tasks_scene.lacks_texture(row.state) for row in materials)
    said = [_named(away, "beside this file", "the track is not whole%s." % (
        ", and the colors of its surfaces are stand-ins" if bare else ""))] \
        if away else []
    return " ".join(said + harm)


def of_model(asset, materials) -> str:
    """For a car or another model that is a file of its own."""
    gone = [row for row in materials if tasks_scene.lacks_texture(row.state)]
    said = [row.why for row in gone] + [tasks_scene.material_note(asset)]
    files = [found[1] for found in map(_NEEDED.search, said) if found]
    path = str(getattr(asset, "path", "") or "")
    if not files:
        if not gone or "!" in path or title.build_root_near(path):
            return ""
        if path.lower().endswith((".bgv", ".btv")):
            files = ["Data/Global.txd"]
    many = "%d of its %d textures" % (len(gone), len(materials)) \
        if len(materials) > 1 else "its texture"
    place = ("and stand-in colors are in their place." if len(gone) > 1
             else "and a stand-in color is in its place.")
    if files:
        return _named(files, "to be found from here", "%s %s missing, %s" % (
            many, _are(len(gone) or 1), place))
    return "%s %s not in this file or beside it, %s %s" % (
        many[:1].upper() + many[1:], _are(len(gone)), place, REMEDY)


def in_line(asset, materials) -> str:
    """:func:`of_model` for a worker: a page never fails over its words."""
    try:
        return of_model(asset, materials)
    except Exception:                                          # noqa: BLE001
        return ""


__all__ = ["REMEDY", "in_line", "of_model", "of_track"]

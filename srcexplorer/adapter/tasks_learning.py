"""EXPLORE surface. Shipped guidance, read through the same inventory as the
Help menu."""
from __future__ import annotations

import os
from dataclasses import dataclass

from .. import surface
from . import bootstrap, tasks_inspect
from .models import HelpDoc


def documents():
    return tuple(tasks_inspect.help_documents())


@dataclass(frozen=True)
class Collection:
    key: str
    title: str
    description: str
    documents: tuple


#: The reading paths, as ``(key, title, description)``. A guide names its own
#: (``HelpDoc.path_key``).
PATHS = (
    ("start", "Start here", "Open a game, look around, and take a copy of what you find."),
    ("reference", "Reference", "What to expect from each game, and what to send when something looks wrong."),
)


def collections(inventory=None):
    """Reading paths over the installed inventory; never hide absent guides."""
    docs = tuple(documents() if inventory is None else inventory)
    paths = {key: (title, description) for key, title, description in PATHS}
    paths.update({key: (title, description) for key, title, description
                  in surface.table("LEARNING_PATHS")})
    # "Reference" is what is left when nothing else is; it reads last.
    order = [key for key in paths if key != "reference"] + ["reference"]
    return tuple(Collection(key, *paths[key],
                            tuple(d for d in docs
                                  if (d.path_key or "reference") == key))
                 for key in order)


#: Every component that ships, with its license and where its source is.
NOTICES = "THIRD_PARTY_NOTICES.md"


def license_folder() -> str:
    """The folder with the text of every license this copy is under, or
    ``""``: ``LICENSES`` beside the program or in the release it is part of,
    and in a checkout the folder a release's is made from."""
    folders = [os.path.join(bootstrap.ROOT, "LICENSES"),
               os.path.join(bootstrap.ROOT, os.pardir, os.pardir, "LICENSES")
               ] if bootstrap.FROZEN else [
        os.path.join(bootstrap.ROOT, "srcexplorer", "packaging", "licenses")]
    return next((os.path.normpath(f) for f in folders if os.path.isdir(f)),
                "")


def notices() -> HelpDoc:
    """The third-party notices this copy carries, to read in the window."""
    return _shipped("notices", "Third-party notices", NOTICES,
                    os.path.join(license_folder(), NOTICES))


def own_license() -> HelpDoc:
    """The GPL text SRC itself is under: beside the program in an exploring
    release, with the others in a full one, or the checkout's own."""
    beside = os.path.join(bootstrap.ROOT, "LICENSE.txt"
                          if bootstrap.FROZEN else "LICENSE")
    return _shipped("license", "GNU General Public License", "LICENSE.txt",
                    beside if os.path.isfile(beside) else
                    os.path.join(license_folder(), "GPL-3.0.txt"))


def _shipped(kind, title, name, path) -> HelpDoc:
    held = os.path.isfile(path)
    return HelpDoc(kind, title, name, os.path.normpath(path) if held else "",
                   held)


def linked(path, href):
    """The shipped document a link in the document at ``path`` leads to, or
    ``None``. A guide links to another by its file name; where two surfaces
    have a page of that name, the one that is listed is the one."""
    target = os.path.normcase(os.path.abspath(
        os.path.join(os.path.dirname(path), *href.split("/"))))
    held = [d for d in documents() if d.exists]
    return next((d for d in held
                 if os.path.normcase(os.path.abspath(d.path)) == target),
                next((d for d in held if d.filename == href), None))


def read(path):
    known = {os.path.normcase(os.path.abspath(d.path))
             for d in (*documents(), notices(), own_license()) if d.exists}
    actual = os.path.normcase(os.path.abspath(path))
    if actual not in known:
        raise ValueError("This guide was not found in the installed documentation inventory.")
    if os.path.getsize(path) > 3 * 1024 * 1024:
        raise ValueError("This guide is too large for the built-in reader. Use Help to open it in your reader.")
    with open(path, encoding="utf-8-sig") as source:
        return source.read()

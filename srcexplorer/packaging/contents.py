"""EXPLORE surface. Which files a build carries, for each surface.

The full build carries the SDK whole (``explorerpackage.sdk_sources``). An
exploring build carries the SDK modules its own modules reach
(:mod:`.closure`), as readable source beside the executable, and the data
those modules open. Nothing else: no writers of discs, patches, projects or
tracks that no explore module reaches, no Blender add-on, no Progress Atlas.

Stdlib-only and no Qt, so the ``.spec``, the packager and the tests share it.
"""
from __future__ import annotations

import os

from .. import surface
from . import closure

ROOT = closure.ROOT
#: Folders under the package whose data an exploring build opens. ``titles``
#: is listed by folder and ``knowledge`` holds names composed at run time, so
#: a search of the source for file names would miss some of both.
DATA_FOLDERS = ("srcsdk/knowledge", "srcsdk/titles", "retail/data")
DATA_SUFFIXES = (".json", ".toml", ".txt")
#: Data in those folders that only authoring or the research checkout reads.
NOT_FOR_EXPLORING = {
    "srcsdk/knowledge/progress_declarations.json":
        "the Progress Atlas's own declarations",
    # Their readers are modules no explore module reaches.
    "srcsdk/knowledge/b3_retail_name_carry_v1.json": "a symbol index",
    "srcsdk/knowledge/leg_psp_carry_v1.json": "a symbol index",
    "srcsdk/knowledge/leg_psp_assert_bindings_v1.json": "a symbol index",
    "srcsdk/knowledge/vehicle_correlation.json": "research",
    "srcsdk/knowledge/b2_retail_builds.json": "research",
    "srcsdk/knowledge/variant_ledger.json": "research",
    "srcsdk/knowledge/DOMINATOR_PSP_STAGE_RESET.json": "research",
    "srcsdk/knowledge/CLASSIC_BURNOUT_LINEAGE.json":
        "the Lineage view, which the full edition has",
    "retail/data/handling_builds.json": "handling editing",
    "retail/data/RETAIL_HANDLING_BINDINGS.json": "handling editing",
    "retail/data/RETAIL_HANDLING_BEHAVIOUR.json": "handling editing",
    "retail/data/RETAIL_HANDLING_RUNTIME_VALIDATION.json": "handling editing",
}
#: What an exploring build may not hold at all, whoever imports it: the
#: Explorer does not use them, and each would bring a license and megabytes.
UNUSED_LIBRARIES = ("tkinter", "_tkinter", "ssl", "_ssl", "lzma", "_lzma",
                    "bz2", "_bz2", "compression.zstd", "_zstd", "turtle",
                    "idlelib", "test", "unittest", "pydoc", "pdb", "doctest")


#: The 3D view's optional web pane. Every build carries it; one made with
#: ``SRC_FREEZE_PANE=0`` does not, and ``adapter.extras`` answers "no" there.
PANE = "srcexplorer.view3d.pane"
PANE_FOLDER = PANE.replace(".", "/")


def with_pane() -> bool:
    return os.environ.get("SRC_FREEZE_PANE", "").strip() != "0"


def exploring_modules() -> tuple[str, ...]:
    """The modules of ``srcexplorer`` an exploring build carries."""
    return tuple(m for m in surface.modules(surface.EXPLORE) if with_pane()
                 or not (m == PANE or m.startswith(PANE + ".")))


def left_out() -> tuple[str, ...]:
    """Every module of ``srcexplorer`` an exploring build must not carry."""
    held = set(exploring_modules())
    return tuple(sorted(m for m in surface.MODULES if m not in held))


def sdk_files(edges=None) -> list[tuple[str, str]]:
    """``[(path in the build, path on disk)]`` of the SDK an exploring build
    carries, sorted."""
    known = closure.sources()
    out = {}
    for module in closure.sdk(edges):
        path = known[module]
        out[os.path.relpath(path, ROOT).replace(os.sep, "/")] = path
    for folder in DATA_FOLDERS:
        base = os.path.join(ROOT, *folder.split("/"))
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            rel = "%s/%s" % (folder, name)
            if name.endswith(DATA_SUFFIXES) and rel not in NOT_FOR_EXPLORING:
                out[rel] = os.path.join(base, name)
    return sorted(out.items())


def guide_files() -> list[tuple[str, str]]:
    """The guides Learn opens, at the path the frozen package finds them."""
    base = os.path.join(ROOT, "srcexplorer", "guides")
    return [("_internal/srcexplorer/guides/" + name, os.path.join(base, name))
            for name in sorted(os.listdir(base)) if name.endswith(".md")]

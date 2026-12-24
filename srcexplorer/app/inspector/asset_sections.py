"""EXPLORE surface. The inspector's asset rows: what the four fixed sections say about a file.

The inspector's shape never moves (UXRN D2): Identity · Source · Validation ·
Used by, plus Codec · Offsets · Evidence · Locator under Advanced. Slice D does
not add a section for an asset — it fills the existing ones with what phase 1
and phase 2 measured, and adds exactly one heading of its own, *Preview*,
because "33 meshes, 8 rasters" is a fact about the file that belongs nowhere
else and is the answer to *what am I looking at* on a page the user has
scrolled away from.

Every row is an adapter value. Where a measurement has not arrived — phase 2
takes 2.5 s on a worker — the row says *not checked* rather than *none*, which
are different answers (PRODUCT_MODEL 5.2).
"""
from __future__ import annotations

from typing import Any, Sequence

from ...words import counted
from .. import addon
from ..nodes import Node
from ..viewmodels.structure import sounds_text
from . import panel

NOT_CHECKED = "not checked"


def rows_for(node: Node, view: Any, advanced: bool
             ) -> list[tuple[str, Sequence[tuple[str, str]]]]:
    """``[(section, rows)]`` for one opened file.

    Titles that already exist are appended to; *Preview* is the one new
    heading. A node whose file has not been opened yet contributes nothing:
    the foundation already draws its name, kind, and address.
    """
    if view is None:
        return []
    out: list[tuple[str, Sequence[tuple[str, str]]]] = [
        ("Identity", _identity(view) if advanced else []),
        ("Checks", _validation(view)
         if advanced or view.route != "executable" else []),
        ("Used by", _used_by(view)),
        ("Preview", [("Raster", "Through parent dictionary"), ("Context", node.preview_context)]
                    if node.preview_context else _preview(view)),
    ]
    if advanced:
        out.append(("Evidence", _evidence(view)))
    return [(title, rows) for title, rows in out if rows]


def _identity(view: Any) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    if view.codec:
        rows.append(("Read by", view.codec))
    if view.identity.short:
        rows.append(("Content id", view.identity.short))
    return rows


def _validation(view: Any) -> list[tuple[str, str]]:
    """Why there is no verdict, for a file no codec claimed.

    The counts used to be here too, and the panel's own *Validation* section
    already draws them as *Counts* — so one inspector carried
    ``0 error(s) · 0 warning(s) · 1 note(s)`` twice under one heading, beside
    the page saying it a third time (WALKTHROUGH_BEGINNER C12). The panel's
    row is the one that stays: it is the row every kind gets.

    That quotation is the old spelling and is kept as the record: the row
    the panel draws now reads *0 errors · 0 warnings · 1 note*, through
    :func:`srcexplorer.words.counted`.
    """
    summary = view.validation
    if summary.has_report:
        return []
    if view.headline is not None:
        return [("Why not", view.headline.title)]
    return []


#: How many textures that were not found are named in the panel. The page's
#: *Contents* lists them all.
NAMED_GONE = 5


def _used_by(view: Any) -> list[tuple[str, str]]:
    """The materials phase 2 resolved. A texture that was not found is the one
    thing in this panel a person can act on or report, so it has its name."""
    from ...adapter import tasks_scene                          # noqa: PLC0415
    enrichment = view.enrichment
    count = tasks_scene.texture_count(enrichment.materials) \
        if enrichment is not None else None
    if count is None:
        return []
    rows = [("Materials", count.line())]
    if count.gone:
        named = [m.material or "a material without a name"
                 for m in count.gone[:NAMED_GONE]]
        if len(count.gone) > NAMED_GONE:
            named.append("%d more" % (len(count.gone) - NAMED_GONE))
        rows.append(("Not found", ", ".join(named)))
    return rows


def _preview(view: Any) -> list[tuple[str, str]]:
    previews = view.previews
    rows = []
    if previews.scene_meshes:
        rows.append(("Model", "%s · %s"
                     % (counted(previews.scene_meshes, "mesh", "meshes"),
                        counted(previews.scene_triangles, "triangle"))))
    if previews.image_tracks:
        rows.append(("Textures", str(previews.image_tracks)))
    if previews.audio_tracks:
        rows.append(("Sounds", sounds_text(previews)))
    if previews.video_tracks:
        rows.append(("Movies", str(previews.video_tracks)))
    if 'text' in previews.kinds:
        rows.append(("Text", "yes"))
    if view.codec == 'ttf' and view.validation.ok:
        rows.append(("Font", "a sample of its letters"))
    if getattr(view, 'route', '')=='executable' and 'executable' in view.facets:
        rows.append(("Program", "its sections, names, and bytes"))
    rows.extend(addon.current().preview_rows(previews))
    if getattr(previews, 'decoded_records', False) and not rows:
        rows.append(("Records", "values you can search"))
    if not rows and view.facets:
        rows.append(("Preview", NOT_CHECKED if view.phase < 2 else "none"))
    return rows


def _evidence(view: Any) -> list[tuple[str, str]]:
    rows = []
    if view.outline_nodes:
        rows.append(("Outline nodes", str(view.outline_nodes)))
    if view.facets:
        rows.append(("Facets", ", ".join(view.facets)))
    return rows


panel.register_sections("asset", rows_for)

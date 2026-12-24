"""EXPLORE surface. kind → document factory. One ``register`` line per slice, and nothing else.

This table *is* the information architecture (ARCHITECTURE 1): a node kind
maps to exactly one document, so adding tracks, audio banks, or tables to the
product is a new kind and a new module here — never a new pane, never a new
mode (JUDGE_engineer's reason for ranking Concept B first on technical
scalability).

Keeping the file to registration alone is deliberate: every slice edits it,
and a shared file that also holds logic is a shared file that conflicts.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import QWidget

from .base import DocumentContext

#: kind → factory. A factory takes the context and returns the page widget.
Factory = Callable[[DocumentContext], QWidget]

_FACTORIES: dict[str, Factory] = {}


def register(kind: str, factory: Factory) -> None:
    """Claim a node kind. The last registration wins, so a slice may replace
    the foundation's placeholder with its real document."""
    _FACTORIES[kind] = factory


def registered_kinds() -> tuple[str, ...]:
    return tuple(sorted(_FACTORIES))


def has(kind: str) -> bool:
    return kind in _FACTORIES


def document_for(ctx: DocumentContext) -> QWidget:
    """The document for the selected node's kind."""
    factory = _FACTORIES.get(ctx.node.kind)
    if factory is None:
        from .placeholders import unknown_kind                # noqa: PLC0415
        return unknown_kind(ctx)
    return factory(ctx)


def install_defaults() -> None:
    """Register the documents the shell ships with, then the add-on's.

    Called once by the shell. A module may also call ``register`` from its own
    body afterwards (``asset.py`` does), and the last registration wins, so a
    replacement is never a race.

    Importing these modules here is also what claims their inspector rows:
    each one calls ``inspector.panel.register_sections`` at import, because the
    inspector draws a node's facts on *selection*, which happens before its
    document is built.
    """
    from .. import addon                                        # noqa: PLC0415
    from . import (asset, container, entities, failed_source, game, guide,
                   placeholders, research, settings)
    register("guide", guide.build)
    register("game", game.build)                 # a game or a disc image
    register("container", container.build)       # a level inside one
    register("failed_source", failed_source.build)   # one that would not open
    register("asset", asset.build)               # a file: the landing view
    register("shelf", entities.build_shelf)      # Cars or Tracks in a game
    register("car", entities.build_car)          # one car and its files
    register("track", entities.build_track)      # one track, both directions
    register("research", research.build)         # outline, bytes, provenance
    register("settings", settings.build)         # settings, about, diagnostics
    # A recent row is a pointer with no page of its own; placeholders.py says
    # so in the product's words (docs/FEATURE_PARITY_MAP.md).
    register("recent", placeholders.recent)
    for kind, factory in addon.current().documents().items():
        register(kind, factory)

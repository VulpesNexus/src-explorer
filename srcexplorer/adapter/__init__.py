"""EXPLORE surface. The adapter: the UI → these tasks → the checkout's ``srcsdk`` (BRIEF 63).

Importing this package wires the process to the SDK through
``bootstrap.ensure()`` — the checkout on ``sys.path``, the isolated state
applied only under tests — and registers every codec. Nothing here imports
Qt, and nothing outside this package imports ``srcsdk``.

The proof of concept consumed a frozen, vendored copy of the SDK and this
sentence said "the frozen ``srcsdk``". There is no vendored copy here: the
SDK is the sibling directory, edited in the same tree the shell ships from.

    from srcexplorer.adapter import Session, Worker, Preferences, vocab
    session = Session()
    game = session.open_source(path)          # cheap identity, no hashing
    rows = session.list_children(game, "/")    # P1–P4 kept apart
    view = session.open_asset(rows[0].locator) # phase 1, ~0.13 s for a car
    session.enrich(view.locator, on_done=...)  # phase 2 on a worker
    session.worker.drain()                     # from the UI loop
"""
from __future__ import annotations

from . import bootstrap
from .errors import AdapterError
from .models import (AssetView, BuildRefView, CapabilityRow, ChildRow,
                     ContainerLevel, DiagnosisView, Enrichment, GameSource,
                     Health, HelpDoc, Identity, MetadataRow, Obstacle,
                     ReadinessRow, RecentItem, StructureRow, ValidationRow,
                     VerbRow, as_dict)
from .prefs import Preferences
from .session import Session
from .worker import Event, Surface, Task, Worker
from . import tasks_inspect, vocab

__all__ = [
    "AdapterError", "AssetView", "BuildRefView", "CapabilityRow", "ChildRow",
    "ContainerLevel", "DiagnosisView", "Enrichment", "Event", "GameSource",
    "Health", "HelpDoc", "Identity", "MetadataRow", "Obstacle", "Preferences",
    "ReadinessRow", "RecentItem", "Session", "StructureRow", "Surface", "Task",
    "ValidationRow", "VerbRow", "Worker", "as_dict", "bootstrap",
    "tasks_inspect", "vocab",
]


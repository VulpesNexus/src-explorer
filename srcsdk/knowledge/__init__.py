"""
srcsdk.knowledge — the recovered engine, browsable.

Everything the SDK has recovered lived in five stores that could not talk to
each other: the DWARF database, the curated knowledge graph, the cross-build
correlation maps, the Value Database, and the capability providers that read the
image directly. This package projects all of them into one namespace so a person
can start at a class and walk to its members, its methods, the vtable that
dispatches them, the translation unit they were compiled from, the evidence
behind each claim, and the address the same class occupies in a different build.

    from srcsdk.core import session
    from srcsdk.knowledge import Workbench

    wb = Workbench(session.open_executable(path))
    wb.index()                          # {kind: count}
    wb.search("CPlayerCar")             # [Ref, ...]
    wb.card(Ref("type", "CPlayerCar"))  # one merged page

The package computes nothing. Every fact it shows was established elsewhere and
is displayed with the store that established it.
"""
from .model import Card, KINDS, LinkGroup, Ref, Row, Source
from .workbench import History, SOURCES, Workbench

__all__ = ["Card", "History", "KINDS", "LinkGroup", "Ref", "Row", "SOURCES",
           "Source", "Workbench"]

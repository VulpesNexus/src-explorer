"""EXPLORE surface. View models: adapter rows shaped for a Qt view, and nothing
else.

A view model may hold a ``QAbstractItemModel``, a filter, or a small list of
plain rows; it may not import ``srcsdk`` (only ``srcexplorer.adapter``), it
may not compose a sentence a backend owns (UXRN D22), and it may not decide
readiness, capability, identity, or health — those are answers, and the
adapter is where they are given (ARCHITECTURE 4).
"""

"""EXPLORE surface. The Qt shell: one window, one tree, one document per
selection.

    python -m srcexplorer                   # launch it
    python -m srcexplorer --measure         # print time-to-window
    python -m srcexplorer --self-test       # build it offscreen, check, exit
    python -m srcexplorer --script FILE     # drive it and capture

Layers (ARCHITECTURE 4): ``main`` starts the process, ``shell`` owns the
window, ``navigation`` owns selection and the chain, ``nodes`` is the one tree
of everything, ``sourcepane`` draws it, ``documents`` map a kind to a page,
``inspector`` shows the same facts in the same place, ``widgets`` are the
shapes they are all made of, and ``bridge`` is the only place a worker answer
becomes a UI event. Nothing here imports ``srcsdk``; the adapter does.
"""

__all__ = ["main", "shell"]

"""
srcsdk.tools.audiotable — the columns a list of decoded waves is shown in.

    from srcsdk.tools.audiotable import AUDIO_COLUMNS
    for key, label, width in AUDIO_COLUMNS: ...

**A table is data, and this one was a widget local.** The seven headings a
bank of waves is listed under lived inside `AudioPanel.__init__` as two
parallel tuples (`tools/audiopanel.py:173-174` before this), so the only way
to know what an audio list shows was to build a Tk window — and the second
shell, which draws the same list in Qt, could not: it copied them
(`SRC-Explorer-Next/explorer_next/adapter/tasks_preview.py:57`,
`AUDIO_COLUMNS = ("Wave", "Codec", "Rate", "Ch", "Duration", "Bytes", "3D")`,
cited back to those two lines). Two copies of one table, and nothing
comparing them. Register row RC-P1, evidence
`reconciliation/recon/lineB_commits_b2.md:240,460`.

`audiopanel` imports this and builds its `Treeview` from it; the Qt adapter
can import it instead of restating it. Neither list of headings can now drift
from the other without a test seeing it.

**Why a triple and not two parallel tuples.** Two sequences that must stay
the same length are a defect waiting for somebody to insert one column; the
`Treeview` was already built by `zip`ping them with a third tuple of widths,
which is the same argument made three times. One row per column says it once.

Layer 3, and stdlib-only: no tkinter, so a headless consumer — the second
shell, a certification run, a build server with no Tcl/Tk — can ask what an
audio list shows without a window (`tests/test_tkfree.py`).
"""

__all__ = ["AUDIO_COLUMNS", "TREE_COLUMN", "column_keys", "column_labels"]

#: The name of the first column, whose key `ttk.Treeview` spells `#0` and
#: which every other toolkit calls a column like any other. Named rather than
#: spelled at each site, because it is the one heading the two shells
#: disagreed about: the Qt adapter's copy starts with `"Wave"` and the Tk
#: panel's `cols` tuple did not contain it at all.
TREE_COLUMN = ("#0", "Wave", 190)

#: `(key, label, width)` per column, the first being the tree column itself.
#:
#: The keys are the identifiers the Tk `Treeview` is configured with and are
#: therefore a contract inside this SDK; the labels are what a person reads.
#: Widths are the Tk panel's, in pixels, and are a hint any other toolkit is
#: free to ignore.
#:
#: `3D` is `positional`: whether the wave carries the data the engine needs to
#: place it in space. The heading is two characters because the column is a
#: flag; the key is a word because a key that reads `3d` tells a maintainer
#: nothing.
AUDIO_COLUMNS = (
    TREE_COLUMN,
    ("codec", "Codec", 86),
    ("rate", "Rate", 74),
    ("channels", "Ch", 44),
    ("duration", "Duration", 78),
    ("bytes", "Bytes", 82),
    ("positional", "3D", 44),
)


def column_keys(include_tree=False):
    """The column identifiers, in order. `#0` only when it is asked for.

    `ttk.Treeview(columns=...)` must NOT be given `#0` — it owns that one —
    so the default is the six that follow it, and a caller that draws a plain
    table asks for all seven.
    """
    rows = AUDIO_COLUMNS if include_tree else AUDIO_COLUMNS[1:]
    return tuple(key for key, _label, _width in rows)


def column_labels(include_tree=False):
    """The headings a person reads, in the same order as `column_keys`."""
    rows = AUDIO_COLUMNS if include_tree else AUDIO_COLUMNS[1:]
    return tuple(label for _key, label, _width in rows)

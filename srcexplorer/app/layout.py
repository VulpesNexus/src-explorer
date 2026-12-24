"""EXPLORE surface. The responsive rules of ARCHITECTURE 9, in one place.

| width | source pane | inspector |
|---|---|---|
| >= 1,280 px | 304 px in the splitter, group captions shown | 320 px, with its pin |
| 1,100-1,279 px | 280 px, captions hidden | collapsed; F7 or the box brings it back |
| < 1,100 px | a flyout over the body, open by default, with a checkbox to reclaim the width | collapsed; the box brings it back |

**A drag outranks the table, at the width it was made.** The widths above
are what the window chooses when the person has not; once they drag a
splitter handle, that is their answer and it survives a resize
(:func:`note_drag`). It survives only while the panes keep the **shape** they
were dragged in — source in the splitter or in the flyout, inspector shown
or folded — because a remembered 420 px source pane re-applied after the
window crossed a breakpoint would make the table above false, and the table
is what a person is promised. Crossing a breakpoint therefore *drops* the
memory rather than re-keying it, and the documented widths come back.

Two rules govern every line below. **Collapse, never clip** (BRIEF 47): a
region that cannot fit moves or folds, and no label is ever cut to make it fit.
**Never hidden with no way back** (ARCHITECTURE 2.1): the pane that becomes a
flyout opens with the window and has a visible toggle, and the document is
inset by the flyout's width while it is open, so an overlay never covers the
words underneath.

Written as functions over the shell rather than a mixin: there is one window,
and a reader looking for "why did the inspector disappear" should find one
file, not a class hierarchy.
"""
from __future__ import annotations

#: The breakpoints, in device-independent pixels.
WIDE = 1280
MEDIUM = 1100
#: Wide enough for a car's name under its game: at 272 the first four cars of
#: Burnout 3 all read *Compact Typ...*.
SOURCE_WIDE, SOURCE_NARROW = 304, 280
INSPECTOR_W = 320

#: The document never goes below this, dragged or computed. It is what the
#: window is for; a source pane dragged wide enough to squeeze it takes the
#: difference back.
CENTRE_MIN = 320


def topology(shell) -> str:
    """The **shape** the panes are in, which is what a drag is keyed on.

    Two facts, because those are the two the breakpoints change: whether the
    source pane is in the splitter or in the flyout, and whether the
    inspector is one of the splitter's widgets or folded to nothing. A
    remembered triple means nothing under a different shape — it has a
    different number of panes, or the same number with different jobs.
    """
    panes = ("three" if shell.source_holder.parent() is shell.splitter
             else "flyout")
    shape = "%s+%s" % (panes, "inspector" if shell.inspector_wanted
                       else "document")
    # A folded source pane is a different shape: a drag made with it shown
    # says nothing about the widths without it.
    return shape if getattr(shell, "source_wanted", True) \
        else shape + "+nosource"


def note_drag(shell) -> None:
    """Remember what the person just dragged, keyed on the current shape.

    Called from ``Shell._splitter_dragged``, which is connected to
    ``QSplitter.splitterMoved`` and returns early while ``reflow`` is the one
    setting the sizes. Without that guard every reflow would record the
    widths it had just computed and the memory could never differ from the
    default — a persistence feature that could not fail.
    """
    shell._pane_memory = (topology(shell), list(shell.splitter.sizes()))


def dragged_sizes(shell) -> tuple[str, tuple[int, ...]]:
    """``(topology, sizes)`` for the shell to store, or ``("", ())``."""
    memory = getattr(shell, "_pane_memory", None)
    if not memory:
        return "", ()
    where, sizes = memory
    return where, tuple(int(n) for n in sizes)


def restore_sizes(shell, where: str, sizes) -> None:
    """A stored drag, back into the memory. Anything malformed is ignored:
    the settings file is the person's and may hold anything."""
    if not where or not isinstance(sizes, (list, tuple)) or len(sizes) < 2:
        return
    try:
        widths = [int(n) for n in sizes]
    except (TypeError, ValueError):
        return
    if any(n < 0 for n in widths):
        return
    shell._pane_memory = (str(where), widths)


def _honored(shell, computed: list[int]) -> list[int]:
    """The sizes to apply: the person's drag where there is one, else the
    table's.

    The drag is *rescaled*, not replayed: the pane widths a person chose are
    kept in pixels and the difference in window width goes to the document,
    which is the pane that is about the window's size in the first place.
    """
    memory = getattr(shell, "_pane_memory", None)
    if not memory:
        return computed
    where, sizes = memory
    if where != topology(shell) or len(sizes) != len(computed):
        # The shape changed under it. Drop it, so the documented widths are
        # what the person meets at the new breakpoint, and keep dropping it
        # rather than re-keying: a drag is an answer about one shape.
        shell._pane_memory = None
        return computed
    total = sum(computed)
    floor = max(0, shell.source_holder.minimumWidth())
    if len(computed) == 3:
        source = max(floor, sizes[0]) if computed[0] else 0
        inspector = max(0, sizes[2]) if computed[2] else 0
        over = source + inspector + CENTRE_MIN - total
        if over > 0:
            taken = min(over, inspector)
            inspector -= taken
            source = max(floor, source - (over - taken)) if computed[0] else 0
        return [source, max(CENTRE_MIN, total - source - inspector),
                inspector]
    inspector = max(0, sizes[1]) if computed[1] else 0
    if total - inspector < CENTRE_MIN:
        inspector = max(0, total - CENTRE_MIN)
    return [total - inspector, inspector]


def body_top(shell) -> int:
    """Where the body starts, in the central widget: under the header and the
    document tabs, which the flyout used to cover (2026-12-23)."""
    central = shell.centralWidget()
    if central is None:
        return 0
    central.layout().activate()
    return shell.splitter.mapTo(central, shell.splitter.rect().topLeft()).y()


def fit_flyout(shell, width: int = 0) -> None:
    """The flyout is as tall as the body it lies over. It went down to the
    window's edge, over the first buttons of the player (2026-12-24)."""
    if shell.source_holder.parent() is shell.flyout:
        shell.flyout.setGeometry(0, body_top(shell),
                                 width or shell.flyout.width(),
                                 shell.splitter.height())


def reflow(shell) -> None:
    """Place every region for the current width.

    Wrapped in a counter rather than done directly, because everything this
    function does to the splitter is the *window* moving a pane and none of
    it is a drag. The counter and not a flag: this function re-enters itself
    through :meth:`Shell.set_inspector` on the two auto-fold paths below.
    """
    shell._reflowing = getattr(shell, "_reflowing", 0) + 1
    try:
        _place(shell)
    finally:
        shell._reflowing -= 1


def _place(shell) -> None:
    from .header import HEADER_ONE_ROW                          # noqa: PLC0415
    width = shell.width()
    wide = width >= WIDE
    medium = width >= MEDIUM
    shell.header.place(width >= HEADER_ONE_ROW)
    if getattr(shell, "source", None) is not None:
        shell.source.set_captions(wide)
    source_w = SOURCE_WIDE if wide else SOURCE_NARROW
    # Half of what the words gained: at 150 % the names in the tree were cut
    # to *Big S...*, and the page needs its share of a small window too.
    larger = 1 + (shell.tokens.text_scale - 100) / 200
    source_w = round(source_w * larger)
    shell.header.source_box.setVisible(not medium)
    if medium:
        if shell.source_holder.parent() is not shell.splitter:
            shell.flyout_lay.removeWidget(shell.source_holder)
            shell.splitter.insertWidget(0, shell.source_holder)
            shell.flyout.hide()
        shell.source_holder.setVisible(bool(getattr(shell, "source_wanted", True)))
    else:
        if shell.source_holder.parent() is not shell.flyout:
            shell.flyout_lay.addWidget(shell.source_holder)
            shell.header.source_box.blockSignals(True)
            shell.header.source_box.setChecked(True)
            shell.header.source_box.blockSignals(False)
        fit_flyout(shell, source_w)
        shell.flyout.setVisible(shell.header.source_box.isChecked())
        shell.source_holder.setVisible(shell.header.source_box.isChecked())
        if shell.flyout.isVisible():
            shell.flyout.raise_()
    inset = source_w if (not medium and
                         shell.header.source_box.isChecked()) else 0
    shell.centre_lay.setContentsMargins(inset, 0, 0, 0)
    # The inspector collapses below 1,280 px — and the two controls that claim
    # to govern it (the header box, View › Inspector) must say so. Until this
    # was fixed at integration they stayed ticked over a pane that was not
    # there, which is a control that lies (UXRN D7), and ticking them below
    # the breakpoint did nothing at all. Now the collapse *is* the toggle: it
    # remembers that it was automatic, so widening restores what the person
    # had, and ticking the box at 1,100 px still brings the pane back beside a
    # narrower document (ARCHITECTURE 9, "one click shows it").
    if not wide and shell.inspector_wanted and not shell.inspector_auto_hidden:
        shell.inspector_auto_hidden = True
        # ``automatic``: the window folded it, the person did not, so the
        # stored preference is left saying what they asked for.
        shell.set_inspector(False, automatic=True)
        return
    if wide and shell.inspector_auto_hidden:
        shell.inspector_auto_hidden = False
        shell.set_inspector(True, automatic=True)
        return
    # A document with its own evidence inspector does not need an empty
    # second pane. Keep the person's preference for other documents.
    show_inspector = shell.inspector_wanted and not bool(
        getattr(getattr(shell, "_document", None), "owns_inspector", False))
    getattr(shell, "inspector_deck", shell.inspector).setVisible(show_inspector)
    inspector_w = round(INSPECTOR_W * larger) if show_inspector else 0
    if medium:
        # Folded by the person (``Shell.set_source``): it takes no width.
        beside = source_w if getattr(shell, "source_wanted", True) else 0
        centre = max(CENTRE_MIN, width - beside - inspector_w)
        computed = [beside, centre, inspector_w]
    else:
        # The source pane has moved into the flyout, so the splitter holds
        # the document and the inspector only.
        computed = [max(CENTRE_MIN, width - inspector_w), inspector_w]
    # A folded pane leaves its rail, whose button brings it back.
    if getattr(shell, "source_rail", None) is not None:
        shell.source_rail.setVisible(
            medium and not getattr(shell, "source_wanted", True))
        # Only where the person folded it: a pane the narrow window folded
        # comes back by widening, and a rail there would take the width the
        # document was just given.
        shell.inspector_rail.setVisible(
            not shell.inspector_wanted and not shell.inspector_auto_hidden)
        if getattr(shell, "source", None) is not None:
            # In the flyout the pane is closed by its own switch.
            shell.source.fold_button.setVisible(medium)
    shell.splitter.setSizes(_honored(shell, computed))


def toggle_flyout(shell, on: bool) -> None:
    """Open or close the narrow-window source flyout."""
    shell.flyout.setVisible(bool(on))
    shell.source_holder.setVisible(bool(on))
    if on:
        shell.flyout.raise_()
    reflow(shell)

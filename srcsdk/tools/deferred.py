"""
srcsdk.tools.deferred — a panel computes when it is first looked at.

    class MyPanel(DeferredMixin, ttk.Frame):
        def __init__(self, master):
            ttk.Frame.__init__(self, master)
            ...build widgets…
            self.defer(self.refresh)        # instead of self.refresh()

        def refresh(self):
            ...the expensive query…

**Why this exists, measured rather than assumed.** On 2026-08-07 the Explorer
took **11.0 s** to reach an empty window, and every millisecond of it was
construction — importing the whole package costs 148 ms. Four tabs, none of
which is about the file the user is about to open, did the following before the
window appeared:

    Gen3Panel          2.6 s   17 sqlite queries over the Generation 3 database
    DashboardPanel     4.2 s   computed twice (see `refresh_once` below)
    CorpusPanel        3.8 s   crossbuild.index() -- a walk of the whole corpus
    CapabilityPanel    1.0 s   core.verbs.subsystems()

They share one underlying cost: `core.reachability.graph()` AST-parses 493
modules, and `consumers()` then runs a BFS per (module, surface) pair. That is
the right way to measure reachability and the wrong time to do it — **nobody
had asked the question yet.**

**A deferred panel is not a lazier panel; it is a panel that answers when
asked.** The rule this module enforces is that *being visible is the ask*. The
Explorer binds `<<NotebookTabChanged>>` and calls `ensure_loaded()` on whatever
became visible, so a tab is never shown holding a placeholder. Selecting a tab
programmatically fires the same event, so `select_tab("Capability")` loads it
too, and a test that calls `refresh()` directly is unaffected.

**Correctness rule: a deferred panel may not be read before it is loaded.**
Anything that queries a panel for content — an export, a report, a test --
calls `ensure_loaded()` first, which is why that method is public and cheap to
call repeatedly. `loaded` is the falsifier: a panel that answers while `loaded`
is False is a panel that has invented an answer.
"""
from __future__ import annotations


class DeferredMixin(object):
    """Run a panel's expensive fill the first time it becomes visible."""

    #: True once the deferred loader has run to completion at least once.
    loaded = False
    _deferred_loader = None
    _deferring = False

    def defer(self, loader, placeholder=None):
        """Record `loader` to run on first view instead of running it now.

        `placeholder` is an optional callable that draws whatever the panel
        should show in the meantime. Most panels need none — they are built
        empty and the loader fills them — but a panel whose empty state reads
        as *"there is nothing here"* rather than *"not computed yet"* should
        supply one, because those are different facts.
        """
        self._deferred_loader = loader
        self.loaded = False
        if placeholder is not None:
            try:
                placeholder()
            except Exception:                                # noqa: BLE001
                pass

    def ensure_loaded(self):
        """Run the deferred loader if it has not run. Safe to call always.

        Re-entrant by design: a loader that touches the widget tree can make Tk
        deliver another visibility event, and loading twice would double
        exactly the cost this module exists to remove.
        """
        if self.loaded or self._deferred_loader is None or self._deferring:
            return
        self._deferring = True
        try:
            self._deferred_loader()
            self.loaded = True
        finally:
            self._deferring = False

    def invalidate(self):
        """Mark the panel stale so the next view recomputes it.

        Used when something the panel derives from has changed — a new asset,
        a theme switch that changes what is drawn rather than how. A panel that
        is currently visible is *not* reloaded here: the Explorer reloads it,
        because only the Explorer knows whether this panel is the one on screen.
        """
        if self._deferred_loader is not None:
            self.loaded = False

    def refresh_once(self):
        """Refresh only if already loaded; otherwise leave it deferred.

        **This is the method that fixes the double computation.**
        `DashboardPanel.apply_theme()` calls `refresh()`, and `theme_ready()`
        calls `apply_theme()` immediately — so a constructor that called
        `theme_ready()` and then `refresh()` ran the whole 2.1 s metric sweep
        **twice** before the window existed. Nothing was wrong with either call
        on its own, which is why it survived: each is correct and neither knew
        about the other.

        A theme switch must repaint what is drawn. It must not compute what has
        never been drawn.
        """
        if self.loaded and self._deferred_loader is not None:
            self._deferred_loader()

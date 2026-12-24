"""
srcsdk.tools.corpuspanel — the two verbs that were never about one file.

Every other Explorer pane answers a question about the asset that is open.
These two are not: *"which builds contain this file?"* and *"what changed
between these two builds?"* are questions about the corpus, and they were the
last two entries in `core.verbs` marked `sdk-only` at project scope. The
project had answered the second one by hand at least five times.

Holds no corpus knowledge whatsoever. Searching, pairing and diffing are
`core.crossbuild`; this file has an entry box, a list and a text area, and the
same rule applies here as to every other panel — if this module needed to know
what a build is, the knowledge would be in the wrong place.

Two conveniences that turn a report into a workflow:

  * a search result opens in the Explorer on double-click, so *find* and *look
    at* are one action rather than a search followed by a file dialog and a
    remembered path;
  * a changed file in a diff opens too, which is the difference between "472
    files changed" and actually looking at one.

Stdlib-only, and it degrades rather than fails: with no corpus it says so in
the status line and both controls stay usable.
"""
import os
import tkinter as tk
from tkinter import ttk

from ..core import crossbuild
from .deferred import DeferredMixin

#: Widest useful result set. Beyond this a list stops being readable and the
#: user wants a narrower query, so the count is reported and the list truncated
#: rather than the Treeview being made to hold 16,000 rows.
RESULT_LIMIT = 2000


def _human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%d %s" % (n, unit) if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024.0
    return "%d B" % n


class CorpusPanel(DeferredMixin, ttk.Frame):
    """Search every build for a file; diff two builds."""

    def __init__(self, master, on_open=None, **kw):
        ttk.Frame.__init__(self, master, **kw)
        #: Called with a list of paths when the user asks to open something.
        self.on_open = on_open
        self._index = None
        self._hits = []
        self._diff = None
        #: Build the host asked to preselect, applied when the pane fills.
        self._wanted_build = ""

        body = ttk.PanedWindow(self, orient="vertical")
        body.pack(fill="both", expand=True, padx=6, pady=6)
        body.add(self._build_search(body), weight=3)
        body.add(self._build_compare(body), weight=2)

        # **Compare must not require prior activity.** `refresh_builds` used to
        # be reachable only through `set_build`, which the Explorer calls when
        # an executable is opened — so the two pickers were empty until the
        # user had already navigated somewhere, and comparing looked broken on
        # a fresh launch. The corpus is known at startup; the list is filled
        # from it. Failures are swallowed because an unreadable index must not
        # stop the panel from existing.
        #
        # **`after_idle` was the wrong deferral and it silently stopped
        # working.** `crossbuild.index()` walks the whole corpus — measured at
        # 3.8 s over 16,500 files — and this scheduled it into Tk's idle
        # queue, which the window then drained *before it was mapped*:
        # `dnd.enable()` calls `widget.update_idletasks()` to get an HWND, so
        # the walk ran on the critical path anyway and the comment above kept
        # claiming construction stayed fast. Idle is not "later"; it is "as
        # soon as this event finishes".
        #
        # First view is the honest trigger, and it is the one the user's
        # attention actually follows.
        self.defer(self._populate_builds,
                   placeholder=lambda: self.compare_info.configure(
                       text="Reading the corpus index..."))

    def _populate_builds(self):
        try:
            self._apply_wanted_build(self.refresh_builds())
            self.compare_info.configure(text="")
        except Exception as exc:                             # noqa: BLE001
            self.compare_info.configure(
                text="the corpus index could not be read: %s" % exc)

    # ---- search ----------------------------------------------------------
    def _build_search(self, master):
        frame = ttk.LabelFrame(master, text="Find a file in any build")
        bar = ttk.Frame(frame)
        bar.pack(fill="x", padx=6, pady=(6, 2))
        self.query = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.query)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _e: self.search())
        ttk.Button(bar, text="Search", command=self.search).pack(side="left",
                                                                  padx=4)
        self.search_info = ttk.Label(bar, text="", style="Muted.TLabel")
        self.search_info.pack(side="left", padx=8)

        hint = ttk.Label(frame, style="Muted.TLabel",
                         text="A plain word matches anywhere in the filename; "
                              "* and ? make it a wildcard.  Double-click a "
                              "result to open it.")
        hint.pack(anchor="w", padx=8)

        cols = ("size", "ext", "build")
        self.results = ttk.Treeview(frame, columns=cols, show="tree headings",
                                    selectmode="browse")
        self.results.heading("#0", text="File")
        self.results.column("#0", width=210, stretch=False)
        for c, label, w in (("size", "Size", 80), ("ext", "Type", 60),
                            ("build", "Build", 380)):
            self.results.heading(c, text=label)
            self.results.column(c, width=w,
                                anchor="e" if c == "size" else "w")
        sb = ttk.Scrollbar(frame, orient="vertical",
                           command=self.results.yview)
        self.results.configure(yscrollcommand=sb.set)
        self.results.pack(side="left", fill="both", expand=True,
                          padx=(6, 0), pady=6)
        sb.pack(side="right", fill="y", pady=6)
        self.results.bind("<Double-1>", lambda _e: self.open_selected())
        self.results.bind("<Return>", lambda _e: self.open_selected())
        return frame

    def index(self):
        """The corpus index, built once. ~0.6s over 16,500 files."""
        if self._index is None:
            self._index = crossbuild.index()
        return self._index

    def search(self):
        q = self.query.get().strip()
        self.results.delete(*self.results.get_children())
        self._hits = []
        if not q:
            self.search_info.configure(text="Type part of a filename.")
            return
        idx = self.index()
        if not idx:
            self.search_info.configure(
                text="No corpus builds are visible from here.")
            return
        hits = crossbuild.search(q, idx=idx)
        self._hits = hits
        for h in hits[:RESULT_LIMIT]:
            self.results.insert("", "end", text=h.name,
                                values=(_human(h.size), h.ext or "-", h.build))
        builds = len(set(h.build for h in hits))
        self.search_info.configure(
            text="%d file%s in %d build%s%s"
                 % (len(hits), "" if len(hits) == 1 else "s", builds,
                    "" if builds == 1 else "s",
                    ", showing %d" % RESULT_LIMIT
                    if len(hits) > RESULT_LIMIT else ""))

    def open_selected(self):
        sel = self.results.selection()
        if not sel or not self.on_open:
            return
        i = self.results.index(sel[0])
        if 0 <= i < len(self._hits):
            self.on_open([self._hits[i].path])

    # ---- compare ---------------------------------------------------------
    def _build_compare(self, master):
        frame = ttk.LabelFrame(master, text="Compare two builds")
        bar = ttk.Frame(frame)
        bar.pack(fill="x", padx=6, pady=(6, 2))
        self.build_a = tk.StringVar()
        self.build_b = tk.StringVar()
        self.box_a = ttk.Combobox(bar, textvariable=self.build_a, width=42,
                                  state="readonly")
        self.box_b = ttk.Combobox(bar, textvariable=self.build_b, width=42,
                                  state="readonly")
        self.box_a.pack(side="left")
        ttk.Label(bar, text="vs").pack(side="left", padx=6)
        self.box_b.pack(side="left")
        ttk.Button(bar, text="Compare",
                   command=self.compare).pack(side="left", padx=8)
        self.compare_info = ttk.Label(bar, text="", style="Muted.TLabel")
        self.compare_info.pack(side="left")

        wrap = ttk.Frame(frame)
        wrap.pack(fill="both", expand=True, padx=6, pady=6)
        self.report = tk.Text(wrap, wrap="none", height=10,
                              font=("Consolas", 9))
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.report.yview)
        self.report.configure(yscrollcommand=vsb.set, state="disabled")
        self.report.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        return frame

    #: Titles whose builds belong in a Burnout comparison. The corpus also
    #: holds a compatibility corpus — Need For Speed, a PlayStation magazine
    #: demo disc, generic containers — which are *evidence about the engine*
    #: and are not Burnout builds. Offering them in a build comparison invites
    #: a diff that cannot mean anything.
    BURNOUT = "burnout"

    def _is_burnout(self, name):
        low = name.lower()
        if self.BURNOUT not in low:
            return False
        # `Reference Only` sits above the compatibility corpus and a magazine
        # disc may carry a Burnout demo without being a Burnout build.
        return not any(w in low for w in ("magazine", "demo disc",
                                          "reference only"))

    def refresh_builds(self):
        """Fill the two pickers. Cheap; safe to call whenever the tab opens."""
        names = [name for name, _n in crossbuild.builds(self.index())
                 if self._is_burnout(name)]
        names.sort()
        self.box_a.configure(values=names)
        self.box_b.configure(values=names)
        if names and not self.build_a.get():
            self.build_a.set(names[0])
        if len(names) > 1 and not self.build_b.get():
            self.build_b.set(names[1])
        return names

    def compare(self):
        a, b = self.build_a.get(), self.build_b.get()
        if not a or not b:
            self._set_report("Choose two builds.")
            return
        if a == b:
            self._set_report("Those are the same build.")
            return
        self.compare_info.configure(text="comparing...")
        self.update_idletasks()
        # Hashing is the slow part and it only happens for same-size pairs, so
        # a diff of two large builds is seconds rather than minutes. The cap
        # keeps a pathological pair (two 600 MB videos) from stalling the UI;
        # those are reported as undetermined, never as unchanged.
        d = crossbuild.compare(a, b, idx=self.index(),
                               hash_limit=64 * 1024 * 1024)
        self._diff = d
        self._set_report(crossbuild.format_diff(d, limit=200))
        self.compare_info.configure(text=d.summary())

    def _set_report(self, text):
        self.report.configure(state="normal")
        self.report.delete("1.0", "end")
        self.report.insert("1.0", text)
        self.report.configure(state="disabled")

    # ---- API used by the Explorer ----------------------------------------
    def set_build(self, name):
        """Preselect a build in the left-hand picker, **without querying**.

        **The Explorer's own comment beside the call already said this, and
        the code did the opposite.** `_fill_corpus` is documented as making
        two *suggestions* — *"Neither runs a query — the corpus index is
        cheap but not free, and a pane that starts working because a file was
        opened is a pane that surprises people"* — and this method's first
        act was `refresh_builds()`, which builds the whole-corpus index.

        Measured: **4.0 s added to opening any file at all**, on a panel the
        user may never look at, on a suggestion they did not ask for. It is
        the single largest cost in `show_asset`, larger than decoding the
        asset.

        So the name is *remembered* and applied when the pane is actually
        filled — which is on first view, where the cost is something the
        user asked for and can see happening.
        """
        self._wanted_build = name or ""
        if self.loaded:
            self._apply_wanted_build(self.refresh_builds())

    def _apply_wanted_build(self, names):
        want = getattr(self, "_wanted_build", "")
        if want and want in names:
            self.build_a.set(want)

    def clear(self):
        self.results.delete(*self.results.get_children())
        self._hits = []
        self.search_info.configure(text="")
        self._set_report("")
        self.compare_info.configure(text="")

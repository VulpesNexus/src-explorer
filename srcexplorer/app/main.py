"""EXPLORE surface. Start the window, then attach the backend.

Order is the whole point of this module. ``import srcexplorer.adapter``
imports ``srcsdk`` and registers every codec — **0.99 s measured on this tree,
2026-09-06** — and a person who double-clicks an application judges it by when
the window appears, not by when it is useful (UXP: Nielsen's 1 s limit). So:

1. build the ``QApplication``, apply the theme, construct the window with no
   adapter at all, and ``show()`` it;
2. on the next event-loop turn, ``Shell.bootstrap()`` imports the adapter,
   which wires the process as its own first act and fills Home.

**Why there is no isolation step here any more.** The proof of concept
isolated the process in this module, by path, before anything else ran,
because it also had to keep a vendored copy of the SDK byte-identical. There
is no vendored copy here, and isolation is opt-in (register RC-B5): it is
applied when ``SRC_EXPLORER_ISOLATED`` is set or the process is running tests,
by :func:`srcexplorer.adapter.bootstrap.ensure`, which runs before the first
thing that reads ``APPDATA`` — because that first thing is the adapter itself.
Doing it here as well would cost either a second copy of that decision or the
adapter's whole import before the window, and both are worse than none.

``--measure`` prints the time to that first paint. ``--self-test`` builds the
same window offscreen, never shows it, asserts a handful of propositions about
it and exits — the flag a machine runs, modelled on the Tk Explorer's own
(``srcsdk.tools.explorer_gui``). ``--script FILE`` is the capture harness's
hook: one command per line, driven from the event loop, so the window is live
while it runs and a capture is a real window.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

START = time.perf_counter()

from .. import surface                                          # noqa: E402
from .crossref import MENUS                                    # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.dirname(HERE)
ROOT = os.path.dirname(PACKAGE)
if getattr(sys, "frozen", False):
    # In the portable package ``__file__`` is the bare name the bootloader
    # recorded, so climbing from it lands wherever the process happened to
    # start. The bundle directory is the root instead — ``srcsdk/`` and
    # ``srcexplorer/`` are copied into it — and the state root is resolved
    # from the executable by ``srcexplorer.testing.isolated_env``. What the
    # package looks like is Stage 10's decision; this is only the climb.
    ROOT = getattr(sys, "_MEIPASS", ROOT)
    PACKAGE = os.path.join(ROOT, "srcexplorer")

#: The script commands, in the order the harness documents them.
#:
#: ``press`` and ``check`` were added by register row **RC-P7** (Stage 10A,
#: lane 10A-3) for the Qt Lane A gate. ``verb`` runs the ``QAction`` a
#: document declared, which brief §87 explicitly refuses as evidence about a
#: button — *"actual widgets; no QAction-for-button substitution"* — and
#: ``recon/cert_mapping.md`` §C.3 named both commands as what a Qt driver
#: needs and does not have.
COMMANDS = ("open-game", "open-file", *surface.table("SCRIPT_COMMANDS"),
            "select", "verb", "press", "check", "answer", "dialog", "pin", "advanced",
            "inspector", "research", "settings", "error", "size", "theme",
            "scroll", "scrollto", "wait", "capture", "quit")

#: The line ``check NAME`` writes, and what a driver reads back. One token
#: nothing else in this program prints, then one JSON object per line, so a
#: gate parsing the child's stdout cannot mistake a product message for an
#: answer.
CHECK_MARK = "SRCCHECK"

#: What ``check NAME`` may ask about. **Closed on purpose.** The alternative
#: is a command that evaluates an expression in the product's own process,
#: which makes the gate's assertions unreviewable and lets a driver assert
#: something no person can see. Each probe below answers with what the window
#: is *drawing* -- widget text, enablement, visibility -- or with a fact about
#: the process a package test needs (``modules``, ``state``).
PROBES = ("title", "document", "selection", "verbs", "buttons", "labels",
          "menus", "groups", "children", "toggles", "modules", "state",
          "recent")

#: The menus ``menus.build`` creates. A window that drew fewer than these did
#: not build, and ``--self-test`` has to be able to say so: a check that
#: cannot fail is the shape the Tk gate shipped once (RC12 U-6, recorded in
#: ``explorer_gui._report_self_test``).
REQUIRED_MENUS = tuple("&" + title for title in MENUS)

#: The source pane's groups, in order (``navigation.Navigator``).
REQUIRED_GROUPS = surface.table("SOURCE_GROUPS", ("Games", "Files", "Recent"))

#: How long ``--self-test`` lets the worker finish what opening the window
#: started (reading the recent list, and whatever an add-on looks for). Generous on
#: purpose: the machine a gate runs on is not always idle, and a timeout here
#: would be a failure the flag invented rather than found.
SETTLE_SECONDS = 60.0


def capture_root() -> str:
    """Where ``capture NAME`` writes when the command line does not say.

    **Never inside the checkout.** The proof of concept wrote
    ``evidence/screenshots/app`` beside its own source; this tree is hashed by
    the suite, so a harness that writes into it moves the digest a release is
    certified against. The isolated state root is where harness output
    belongs, and ``adapter.bootstrap`` is the one thing that knows where that
    is. Called late — after the adapter is attached — so asking the question
    costs nothing on the path to the window.
    """
    from srcexplorer.adapter import bootstrap                  # noqa: PLC0415
    return os.path.join(bootstrap.environment().state, "captures")


def module_roots() -> dict:
    """Where every module this process has imported came from.

    Brief §94: *"at minimum ensure runtime imports resolve only from the
    package."* A packaged product that quietly imported one module from a
    developer checkout would look identical from the outside and would be
    certified about code the tester does not have — so the question is asked
    of the running process rather than of the file listing.

    **Three answers, not two**, and the third was found by running this
    against the real package. A module's ``__file__`` may name a file that
    does not exist: PySide6 loads ``shibokensupport`` out of an embedded
    archive and gives it a *relative* ``__file__``, which ``abspath`` then
    resolves against whatever the working directory happens to be — measured
    2026-09-07, 31 modules of a frozen run "came from" the checkout because
    the gate's own ``cwd`` was there, and not one of those paths existed. A
    report that called those a leak would have been wrong; one that silently
    counted them as inside would have been useless. So each module is
    ``inside`` (a real file under the package), ``outside`` (a real file
    somewhere else — the only leak) or ``embedded`` (no file at that path at
    all, so the name is not evidence of a location).

    The **package** is the directory holding the executable when frozen — not
    ``sys._MEIPASS``, which is ``<product>/_internal`` and excludes the SDK
    source component that rides beside it — and the directory holding
    ``srcexplorer/`` otherwise. Built-in modules have no ``__file__`` and are
    counted separately, because *"no file"* and *"a file somewhere else"* are
    different answers (absence is not measurement).
    """
    here = os.path.normcase(os.path.abspath(ROOT))
    frozen = bool(getattr(sys, "frozen", False))
    package = os.path.normcase(os.path.abspath(
        os.path.dirname(sys.executable) if frozen else ROOT))
    meipass = os.path.normcase(os.path.abspath(
        getattr(sys, "_MEIPASS", package)))
    files, roots, builtin, embedded, outside = {}, {}, [], {}, {}
    for name, mod in sorted(sys.modules.items()):
        path = getattr(mod, "__file__", None)
        if not path:
            builtin.append(name)
            continue
        full = os.path.normcase(os.path.abspath(path))
        files[name] = full
        if not os.path.exists(full):
            embedded[name] = full
            continue
        for candidate in (package, meipass, here):
            if full == candidate or full.startswith(candidate + os.sep):
                roots[candidate] = roots.get(candidate, 0) + 1
                break
        else:
            # A real file outside the package: the only shape that is a leak,
            # and it is reported by name so it can be fixed rather than
            # merely counted.
            outside[name] = full
            roots[os.path.dirname(full)] = roots.get(
                os.path.dirname(full), 0) + 1
    return {"package": package, "meipass": meipass, "checkout_root": here,
            "frozen": frozen,
            "roots": roots, "modules": files, "builtin": len(builtin),
            "embedded": embedded, "outside": outside,
            "executable": os.path.abspath(sys.executable),
            "cwd": os.path.abspath(os.getcwd()),
            "path": [os.path.abspath(p) for p in sys.path if p]}


def pressable(root) -> list:
    """Buttons a person could press right now, on ``root``.

    The same rule ``tests/test_action_wiring.pressable`` uses, and it is the
    same rule for the same reason: enabled **and** visible, because the defect
    class is a widget that invites a press and does nothing, and a hidden one
    invites nothing. ``isVisibleTo`` is the per-widget answer that holds
    whether or not the window was ever shown.
    """
    from PySide6.QtWidgets import QAbstractButton              # noqa: PLC0415
    if root is None:
        return []
    return [b for b in root.findChildren(QAbstractButton)
            if b.isEnabled() and b.isVisibleTo(root)]


def probe(window, name: str):
    """Answer one :data:`PROBES` question about the live window.

    Everything here reads; nothing changes what the window is showing. A name
    outside the closed set answers with the set, because a gate that silently
    got ``None`` for a misspelt probe would report a green about nothing.
    """
    from PySide6.QtWidgets import QLabel                       # noqa: PLC0415
    doc = window._document
    if name == "title":
        return window.windowTitle()
    if name == "document":
        shown = window._shown
        return {"kind": shown.kind if shown is not None else "home",
                "class": type(doc).__name__ if doc is not None else ""}
    if name == "selection":
        node = window.nav.selected if window.nav is not None else None
        return {"key": node.key if node is not None else None,
                "display": node.display if node is not None else None,
                "kind": node.kind if node is not None else None}
    if name == "verbs":
        return [{"label": v.label, "enabled": bool(v.enabled),
                 "runnable": v.run is not None} for v in window.verbs]
    if name == "buttons":
        from PySide6.QtWidgets import QAbstractButton          # noqa: PLC0415
        out = []
        for widget in (doc, window):
            if widget is None:
                continue
            for b in widget.findChildren(QAbstractButton):
                if not b.text():
                    continue
                out.append({"text": b.text(), "enabled": bool(b.isEnabled()),
                            "visible": bool(b.isVisibleTo(widget)),
                            "reason": b.toolTip(),
                            "on": type(widget).__name__})
        return out
    if name == "labels":
        # Capped, and the cap is stated: the Settings page alone draws about
        # a hundred labels and several of them are paragraphs, so an uncapped
        # answer makes a gate's ledger a copy of the product's prose. A gate
        # asks whether the words are there, not what all of them are.
        source = doc if doc is not None else window
        got = [w.text() for w in source.findChildren(QLabel)
               if w.text().strip()]
        return [t[:200] for t in got[:250]]
    if name == "menus":
        out = {}
        for act in window.menuBar().actions():
            menu = act.menu()
            if menu is None:
                continue
            out[act.text()] = [
                {"text": e.text(), "enabled": bool(e.isEnabled())}
                for e in menu.actions()
                if e.text() and not e.isSeparator()]
        return out
    if name == "groups":
        return [n.display for n in window.nav.roots] if window.nav else []
    if name == "children":
        node = window.nav.selected if window.nav is not None else None
        if node is None or window.nav is None:
            return []
        return [{"name": c.name, "kind": c.kind, "key": c.key}
                for c in window.nav.children_of(node)]
    if name == "toggles":
        return {"advanced": bool(window.advanced),
                "inspector": bool(window.inspector.isVisible())}
    if name == "modules":
        return module_roots()
    if name == "state":
        from srcexplorer.adapter import bootstrap              # noqa: PLC0415
        env = bootstrap.environment()
        return {"state": env.state, "isolated": bool(env.isolated)}
    if name == "recent":
        # Through the adapter, never through ``srcsdk``: nothing under
        # ``app/`` imports the SDK, and ``test_zz_guard`` polices it by
        # parsing this file.
        from srcexplorer.adapter import Preferences            # noqa: PLC0415
        from srcexplorer.adapter import bootstrap              # noqa: PLC0415
        return {"path": bootstrap.environment().settings_path,
                "files": [item.locator for item in
                          Preferences.recent_files()]}
    return {"error": "unknown probe", "known": list(PROBES)}


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="python -m srcexplorer",
        description="One window, one tree, one document per selection.")
    p.add_argument("--measure", action="store_true",
                   help="print the time to the first painted window")
    p.add_argument("--self-test", dest="self_test", action="store_true",
                   help="build the window offscreen, check it, and exit: 0 "
                        "when every required proposition held")
    p.add_argument("--self-test-audio", action="store_true",
                   help="check native six-channel PCM and natural bank completion "
                        "without an audio output device, then exit")
    p.add_argument("--modules", action="store_true",
                   help="with --self-test: print where every loaded module "
                        "came from, so a package can be shown to import only "
                        "from itself")
    p.add_argument("--script", metavar="FILE",
                   help="run one command per line (the capture harness)")
    p.add_argument("--capture-dir", metavar="DIR", default="",
                   help="where 'capture NAME' writes its PNG and JSON "
                        "(default: captures/ under the isolated state root)")
    p.add_argument("--theme", choices=("dark", "light"), default="",
                   help="the theme to open on, when nothing is remembered")
    p.add_argument("--density", choices=("compact", "default", "comfortable"),
                   default="")
    p.add_argument("--size", metavar="WxH", default="",
                   help="window size, e.g. 1280x720")
    p.add_argument("path", nargs="?", help="a game or a file to open on start")
    args = p.parse_args(argv)
    if args.self_test_audio and (args.self_test or args.script or args.path):
        p.error("--self-test-audio runs alone; do not combine it with a GUI run")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(list(sys.argv[1:] if argv is None else argv))
    if PACKAGE not in sys.path and ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    if args.self_test_audio:
        from .audio_selftest import report
        return report()
    return self_test(args) if args.self_test else run(args)


def build(args):
    """Everything on the path to the first paint, and nothing else.

    Shared by :func:`run` and :func:`self_test` so that the window a machine
    checks is the window a person opens, built by one piece of code. Nothing
    here touches the adapter: that is ``Shell.bootstrap()``, one event-loop
    turn later.
    """
    from srcexplorer import firstlook                          # noqa: PLC0415
    from srcexplorer.theme import qss                          # noqa: PLC0415
    from srcexplorer.app import graphics                       # noqa: PLC0415
    from srcexplorer.app.shell import Shell                    # noqa: PLC0415

    app = graphics.application(sys.argv[:1])
    tokens = firstlook.tokens(args.theme, args.density)
    qss.apply(app, tokens)
    window = Shell(tokens)
    if args.size:
        width, _sep, height = args.size.lower().partition("x")
        window.resize(int(width), int(height))
    return app, window


#: Borders and title bar of a Windows window, in logical pixels.
FRAME = (16, 40)


def fit_first(window, room) -> None:
    """A window that nobody has sized yet stays on the screen, whole.

    It comes 1,440 by 900, and on a small laptop its last row was behind the
    taskbar (seen at 1,024 by 768, 2026-12-24). ``FRAME`` is what Windows adds
    around it. The size a person left is put back later and wins."""
    width = min(window.width(), room.width() - FRAME[0])
    height = min(window.height(), room.height() - FRAME[1])
    if (width, height) != (window.width(), window.height()):
        window._resize_to(width, height)
        window.move(room.x() + (room.width() - FRAME[0] - width) // 2,
                    room.y() + (room.height() - FRAME[1] - height) // 2)


def run(args) -> int:
    """Open the window a person uses, and hand it the event loop."""
    from PySide6.QtCore import QTimer                          # noqa: PLC0415

    from srcexplorer.theme import qss                          # noqa: PLC0415

    app, window = build(args)
    if not args.size:
        fit_first(window, window.screen().availableGeometry())
    window.show()
    qss.apply_window_frame(window, window.tokens)
    app.processEvents()
    shown = time.perf_counter() - START
    if args.measure:
        print("time-to-window %.3f s" % shown, flush=True)

    def start() -> None:
        window.bootstrap()
        if args.path:
            path = os.path.abspath(args.path)
            if args.script or not os.path.exists(path):
                window.open_game(path)
            else:
                window.open_dropped(path)
        if args.script:
            runner = ScriptRunner(window, args.script,
                                  args.capture_dir or capture_root(),
                                  measured=shown)
            window.script_runner = runner       # keep it alive
            runner.start()

    # The stall sampler, when this run asked for one. Off by default and
    # silent when unarmed, so an ordinary launch pays nothing for it; armed,
    # it is the only thing in the product that can say what the UI thread was
    # doing while it was not answering (``app/stallprobe.py``). The window
    # owns the heartbeat timer, so the instrument dies with it.
    from srcexplorer.app import stallprobe                      # noqa: PLC0415
    if stallprobe.arm(window) is not None and args.measure:
        print("stall sampler armed (%s)" % stallprobe.ENV_VAR, flush=True)

    QTimer.singleShot(0, start)
    return app.exec()


class Check:
    """One proposition ``--self-test`` asserts, and whether it held.

    The shape is ``srcsdk.tools.explorer_gui._SelfCheck``'s, and so is the
    reason for it: ``required`` is what makes an exit code mean something. An
    optional dependency that is absent is a documented status and not a
    failure; a required proposition that did not hold is a non-zero exit; and
    there is no third state that prints green.
    """

    __slots__ = ("name", "ok", "detail", "required")

    def __init__(self, name: str, ok: bool, detail: str = "",
                 required: bool = True) -> None:
        self.name = name
        self.ok = bool(ok)
        self.detail = detail
        self.required = bool(required)


def report(checks: list[Check]) -> int:
    """Print every proposition and return the exit code.

    # SELF-TEST EXIT 0 MEANS EVERY REQUIRED PROPOSITION HELD.

    Printed before the return, and counted from the same list, so a failing
    run says *which* one and the report cannot disagree with the status — the
    split that let the Tk gate print ``OK`` over a package that had not built
    (RC12 U-6).
    """
    failed = [c for c in checks if c.required and not c.ok]
    for c in checks:
        state = "ok  " if c.ok else ("FAIL" if c.required else "skip")
        print("self-test %s %-16s %s" % (state, c.name, c.detail), flush=True)
    from ..words import counted                        # noqa: PLC0415
    req = counted(sum(1 for c in checks if c.required), "required proposition")
    print("self-test %s: %d of %s held" % ("FAILED" if failed else "OK",
          sum(1 for c in checks if c.required and c.ok), req), flush=True)
    return 1 if failed else 0


def self_test(args) -> int:
    """Build the window offscreen, exercise Home, and say what held.

    **Never shown.** A gate runs on a machine, and a window that appears is a
    window somebody has to close; the offscreen platform is asserted rather
    than assumed, because a self-test that quietly opened a real window on the
    person's desktop would be a different program from the one it reports on.

    Exit codes: **0** every required proposition held · **1** one did not ·
    **2** something raised, and the reason is one line, because whoever reads
    a gate's output reads one line.
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from ..words import counted                                # noqa: PLC0415
    checks: list[Check] = []
    try:
        from PySide6.QtWidgets import QLabel                   # noqa: PLC0415
        app, window = build(args)
        app.processEvents()
        built = time.perf_counter() - START
        checks.append(Check(
            "offscreen", app.platformName() == "offscreen",
            "the platform plugin is %r" % app.platformName()))
        drawn = [a.text() for a in window.menuBar().actions()]
        checks.append(Check(
            "menu-bar", all(m in drawn for m in REQUIRED_MENUS),
            "%s: %s" % (counted(len(drawn), "menu"),
                        ", ".join(drawn) or "none")))
        window.bootstrap()
        app.processEvents()
        attached = time.perf_counter() - START
        parts = [("session", window.session), ("bridge", window.bridge),
                 ("navigator", window.nav)]
        checks.append(Check(
            "adapter", all(p is not None for _n, p in parts),
            ", ".join("%s %s" % (n, "yes" if p is not None else "NO")
                      for n, p in parts)))
        from srcexplorer.adapter import tasks_inspect          # noqa: PLC0415
        product = tasks_inspect.product_identity().get("product", "")
        checks.append(Check(
            "product-name", bool(product) and window.windowTitle() == product,
            "the window says %r and the SDK says %r"
            % (window.windowTitle(), product)))
        # *Pinned* is in the tree only while the person has pinned
        # something (2026-10-24), so it is theirs, not the product's shape.
        groups = tuple(n.display for n in window.nav.roots
                       if n is not window.nav.pinned_group)
        checks.append(Check(
            "source-tree", groups == REQUIRED_GROUPS,
            "the groups are %s" % (", ".join(groups) or "none")))
        window.select(None)
        app.processEvents()
        home = window._document
        lines = [w.text() for w in home.findChildren(QLabel)
                 if w.text().strip()] if home is not None else []
        # Verify the current landing surface, including actual entry actions.
        # A label count alone also passes for an empty or misrouted frame.
        from .documents import workspaces                      # noqa: PLC0415
        drawn = " ".join(lines)
        said = [name for name, want in
                (("library-description", workspaces.LIBRARY_DESCRIPTION),
                 ("originals-policy", workspaces.SOURCE_POLICY))
                if want not in drawn]
        live = {v.label for v in window.verbs if v.enabled and v.run is not None}
        said.extend(label for label in ("Open game…",
                                        *surface.table("LIBRARY_VERBS"))
                    if label not in live)
        checks.append(Check(
            "home", window._shown is None and window.workspace == "Library" and not said,
            "Library drew %s with nothing selected%s"
            % (counted(len(lines), "line"),
               "" if not said else "; missing " + ", ".join(said))))
        idle = window.bridge.wait_until_idle(SETTLE_SECONDS)
        checks.append(Check(
            "worker-idle", idle,
            "the worker finished what opening the window started" if idle
            else "still busy after %.0f s" % SETTLE_SECONDS))
        window.close()
        app.processEvents()
    except Exception as exc:                                    # noqa: BLE001
        print("self-test FAILED: %s: %s"
              % (type(exc).__name__, " ".join(str(exc).split())),
              file=sys.stderr, flush=True)
        return 2
    print("self-test phases: window %.3f s, adapter %.3f s, total %.3f s"
          % (built, attached - built, time.perf_counter() - START), flush=True)
    if getattr(args, "modules", False):
        # **Where the code came from, asked of the process that ran it**
        # (brief §94, register RC-P7). Printed after the window has been
        # built and the adapter attached, so the answer covers what the
        # product actually imports rather than what it imports on the way to
        # `main`. One machine-readable line, then a human summary.
        doc = module_roots()
        print("%s %s" % (CHECK_MARK, json.dumps({"name": "modules",
                                                 "value": doc})), flush=True)
        print("modules: %d with a file, %d built in, %d embedded (no file at "
              "that path); package %s"
              % (len(doc["modules"]), doc["builtin"], len(doc["embedded"]),
                 doc["package"]), flush=True)
        known = (doc["package"], doc["meipass"], doc["checkout_root"])
        for root, count in sorted(doc["roots"].items(),
                                  key=lambda kv: -kv[1]):
            print("  %-7s %5d  %s" % ("in" if root in known else "OUTSIDE",
                                      count, root), flush=True)
        for name, path in sorted(doc["outside"].items())[:20]:
            print("  OUTSIDE %s  %s" % (name, path), flush=True)
    return report(checks)


class ScriptRunner:
    """Drive the window from a text file, one command per line.

    Why a step machine and not a loop: the window must stay live — a capture
    of a window whose event loop is blocked is a picture of a frozen program,
    and *wait* has to let the bridge's 30 ms timer run so worker events are
    delivered on the UI thread as they are in normal use.

    Commands (blank lines and ``#`` comments are ignored)::

        open-game PATH        open a disc image or a game folder
        open-file PATH        open one file with no game, under *Files*
        select KEY            a node key, a locator, or a path
        verb PREFIX           run the current document's verb by label prefix
        press PREFIX          press the BUTTON whose text starts with PREFIX
        check NAME            print one probe as JSON (see PROBES)
        answer [PATH]         what the next system chooser answers ("" = cancel)
        dialog accept|cancel  what the next modal QDialog answers
        pin [off]             pin the current document, or release it
        advanced on|off       the Advanced toggle
        inspector on|off      the Inspector toggle
        research              the Research document
        settings [TAB]        Settings, on Settings | About | Diagnostics
        error CASE            one of BRIEF 76's seven refusals, for real
        size WxH              resize the window
        scroll 0..1           scroll the document (0 top, 1 bottom)
        scrollto TEXT         scroll to the heading starting with TEXT
        theme dark|light      switch theme
        wait [SECONDS]        until the worker is idle (default 60 s) and no
                              3D view is still settling after a gesture
        capture NAME          window PNG + a JSON sidecar beside it
        quit                  close the window

    Read-or-act steps (2026-12-11). Each answers one ``SRCCHECK`` line named
    ``step``: ``{"step": ..., "ok": true, ...}``, or ``"ok": false`` with
    ``"refused"`` and ``"known"`` when the name is unknown, ambiguous, off,
    or not shown -- never a guess::

        tab [@BAR] TEXT       choose the tab reading TEXT on the one shown
                              tab bar that has it (@BAR: the bar's or its
                              tab widget's object or accessible name)
        row VIEW | TEXT [#N]  click the one row of an item view (VIEW: object
                              name, accessible name, or a column header);
                              TEXT is a cell's exact text or a first-column
                              path "Parent > Child"; #N takes the Nth of
                              rows that read alike, and without it two
                              matches are refused with each one's cells
        combo NAME | TEXT     choose TEXT in the combo box NAME (object or
                              accessible name, e.g. "Look from"), without
                              opening its list
        camera K=V ...        set the 3D view's camera: yaw=DEG pitch=DEG
                              (within +-89) distance=D target=X,Y,Z
        orbit DX DY           a left drag of DX, DY pixels on the 3D view
        pan DX DY             a right drag of DX, DY pixels on the 3D view
        zoom NOTCHES          wheel notches on the 3D view (+ toward)
        role NAME on|off      the role switch that reads "NAME (N)"
        hide-object PATH [#N] click the object list's row PATH, then
                              *Hide selected* (needs *Object list* on)
        click X Y | center    a left press and release at one pixel of the
                              3D view, the viewer's selecting click; answers
                              the placement picked (title, role, materials)
        capture NAME view     the 3D view widget alone, at its own size,
                              whatever the side panels do
        menu BUTTON | ACTION [on|off]
                              an entry of BUTTON's menu, filled as opening
                              fills it, without showing the menu
        resize WxH            the window size, without ``showNormal``; the
                              capture size guard then resizes only

    And ``check NAME ARG`` reads, in the same grammar: ``text [@NAME] [|
    TEXT]`` (every label, uncut and uncapped, with its visibility),
    ``checked [| TEXT]`` (checkable buttons and actions with their state),
    ``tabs [@BAR]``, ``rows VIEW [| TEXT]`` (cell text, check state and
    tooltip, hidden, selected, current, occurrence), ``combos [TEXT]``,
    ``camera``, ``picked`` (the 3D view's selected and hidden placements).
    """

    def __init__(self, window, path: str, capture_dir: str,
                 measured: float = 0.0) -> None:
        from PySide6.QtCore import QTimer
        self.window = window
        self.capture_dir = capture_dir
        self.measured = measured
        self.lines = [ln.strip() for ln in
                      open(path, encoding="utf-8").read().splitlines()]
        self.index = 0
        self.mode = "step"
        self.deadline = 0.0
        #: The size the walk last asked for. Windows re-fits a window that
        #: has once filled the screen, minutes after the ``resize`` that did
        #: it and long after the harness has moved on, so the request is kept
        #: and re-asserted at every capture (see ``capture``).
        #: Seeded from the window as ``main()`` sized it, so a walk with no
        #: ``size`` command of its own (the display-scaling walks) is guarded
        #: too — observed 2026-09-04: both 150 % light captures came back
        #: maximized because ``want_size`` was still None.
        self.want_size: tuple[int, int] | None = (window.width(),
                                                  window.height())
        self.timer = QTimer(window)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._tick)
        #: Answers the script has armed for the next system chooser, oldest
        #: first. Empty means *cancel*, which is what a person who presses
        #: Escape does.
        self.answers: list[str] = []
        #: What to do with the next modal ``QDialog.exec()``: ``"cancel"``
        #: (the default) or ``"accept"``.
        self.dialog_answer = "cancel"
        self.install_stubs()
        #: The modal watchdog. ``exec()`` runs a nested event loop, so a
        #: timer is the only thing that still runs while one is open.
        self.modal = QTimer(window)
        self.modal.setInterval(80)
        self.modal.timeout.connect(self._answer_modal)
        self.modal.start()

    # -- what a person answers, scripted -------------------------------------
    def install_stubs(self) -> None:
        """In script mode SRC never opens a system chooser.

        The Tk gate learned this once and wrote it down: *"`dialogs.choose`
        is a MODAL and was never stubbed. The first asset that raises a
        diagnosis blocks this gate forever with no output, which reads
        exactly like a product hang."* The Qt product has the same shape in
        ``QFileDialog``'s three static methods, and **measured 2026-09-07**
        it has the same consequence: ``press Export diagnostic bundle…``
        under ``--script`` never returned, because the chooser it opened was
        waiting for a mouse that a script does not have.

        So a scripted run answers its own choosers. What the harness scripts
        is exactly what ``harnesses/publicclosure/README.md`` says a harness
        may script — *what a person answers in a dialog, and what path they
        choose in a file browser* — and **everything between them is the
        product**: the button is still a real button, its handler still runs,
        and what it writes is still what it would write.

        Only ``ScriptRunner`` installs these, and it is built only for
        ``--script``. A person's own run reaches none of this code.
        """
        from PySide6.QtWidgets import QFileDialog               # noqa: PLC0415
        runner = self

        def save(parent=None, caption="", directory="", *a, **kw):
            return runner._answer("save", caption), ""

        def open_one(parent=None, caption="", directory="", *a, **kw):
            return runner._answer("open", caption), ""

        def directory(parent=None, caption="", dir="", *a, **kw):
            return runner._answer("directory", caption)

        QFileDialog.getSaveFileName = staticmethod(save)
        QFileDialog.getOpenFileName = staticmethod(open_one)
        QFileDialog.getExistingDirectory = staticmethod(directory)

    def _answer(self, kind: str, caption: str) -> str:
        """The scripted answer for one chooser, or `""` for *cancelled*."""
        given = self.answers.pop(0) if self.answers else ""
        print("chooser %s %r -> %s"
              % (kind, caption, given or "(cancelled)"), flush=True)
        return given

    def _answer_modal(self) -> None:
        """Close any modal dialog the product opened, and say which.

        ``NewVehicleDialog.exec()`` is the one blocking modal in this product
        (``documents/project_create``), and a nested event loop is a hang
        from a script's point of view. The default is **cancel**, because a
        gate that pressed *Create* on a dialog it had not filled in would be
        asserting about a car nobody asked for; ``dialog accept`` arms the
        other answer for one dialog.
        """
        from PySide6.QtWidgets import QApplication, QDialog     # noqa: PLC0415
        active = QApplication.activeModalWidget()
        if not isinstance(active, QDialog):
            return
        answer, self.dialog_answer = self.dialog_answer, "cancel"
        print("dialog %s: %s" % (answer, active.windowTitle()
                                 or type(active).__name__), flush=True)
        if answer == "accept":
            active.accept()
        else:
            active.reject()

    def start(self) -> None:
        self.timer.start(0)

    def _scroll_bar(self):
        """The bar that actually moves this document.

        Usually the page's own. Settings is the exception: its tab body is the
        scroll region and the page around it does not scroll at all (one bar
        per document, ``documents/settings._scrolling``), so a ``scroll``
        aimed at the page moved nothing and the state below the fold — the
        failure banner on *Diagnostics* — never reached a capture. "Scroll the
        document" means the region a person would drag, not one particular
        widget.
        """
        from PySide6.QtWidgets import QAbstractScrollArea
        doc = self.window._document
        if doc is None:
            return None
        bar = (doc.verticalScrollBar()
               if hasattr(doc, "verticalScrollBar") else None)
        if bar is not None and bar.maximum() > 0 and bar.isVisible():
            return bar
        for area in doc.findChildren(QAbstractScrollArea):
            inner = area.verticalScrollBar()
            if inner is not None and inner.maximum() > 0 and area.isVisible():
                return inner
        return bar

    def _settled(self) -> bool:
        """True when the window has nothing queued that it has not submitted.

        ``Bridge.idle()`` counts *submitted* tasks, and selecting a file starts
        phase 1 only after a 150 ms debounce (``shell.OPEN_DEBOUNCE_MS``). A
        ``wait`` issued right after a ``select`` therefore saw an idle bridge
        before the open had been submitted at all, and the capture that
        followed photographed a transitional page: `05` at 1280x720 shows *SRC
        is opening this file* where the index describes the finished state, and
        `08b` at 1280x720 shows *Nothing has arrived yet* where it describes
        the arrivals table (PHASE3_CRITIQUE 7). A harness whose *wait* does not
        wait for what the product is still going to do is a harness that
        records the wrong picture under the right name.
        """
        window = self.window
        timer = getattr(window, "_open_timer", None)
        if timer is not None and timer.isActive():
            return False
        if getattr(window, "_pending_open", None) is not None:
            return False
        # A 3D view stays in its sampled drawing until its settle timer runs
        # out after a drag or a wheel (``orbit``, ``pan``, ``zoom``); a capture
        # taken before then is of the sampled frame (2026-12-11).
        doc = window._document
        viewport_module = sys.modules.get("srcexplorer.view3d.viewport")
        if doc is not None and viewport_module is not None:
            for view in doc.findChildren(viewport_module.Viewport):
                settle = getattr(view, "_settle", None)
                if settle is not None and settle.isActive():
                    return False
        return window.addon.settled(window)

    def _tick(self) -> None:
        """One timer, two modes: run the next command, or keep waiting.

        Waiting re-arms the same timer instead of sleeping, so the bridge's
        own 30 ms drain keeps running and the window stays live."""
        from PySide6.QtWidgets import QApplication
        if self.mode == "wait":
            bridge = self.window.bridge
            if bridge is None or (self._settled() and bridge.idle()) or \
                    time.perf_counter() > self.deadline:
                self.mode = "step"
                self.timer.start(0)
            else:
                self.timer.start(30)
            return
        while self.index < len(self.lines):
            line = self.lines[self.index]
            self.index += 1
            if not line or line.startswith("#"):
                continue
            verb, _sep, rest = line.partition(" ")
            rest = rest.strip()
            if verb == "wait":
                self.deadline = time.perf_counter() + float(rest or 60.0)
                self.mode = "wait"
                self.timer.start(0)
                return
            try:
                self.run_one(verb, rest)
            except Exception as exc:                            # noqa: BLE001
                print("script error on %r: %s" % (line, exc), flush=True)
            QApplication.processEvents()
            if self.index >= len(self.lines):
                # **Said here, not on the next turn.** The last command of
                # every walk is `quit`, which closes the last window; Qt then
                # leaves `exec()` and no later timer ever fires, so *script
                # done* was printed by no run that ended the way every run
                # ends. A gate reading the child's output for it therefore
                # called fourteen good sections incomplete (measured
                # 2026-09-07, lane 10A-3's first Lane A pass). The loop knows
                # it has consumed the last line; it says so before handing
                # control back.
                print("script done", flush=True)
                return
            self.timer.start(50)
            return
        print("script done", flush=True)

    def run_one(self, verb: str, rest: str) -> None:
        window = self.window
        if verb == "open-game":
            window.open_game(os.path.abspath(rest))
        elif verb == "open-file":
            # ``open-file PATH`` — a file with no game, under *Files*. The
            # shell has had ``open_file`` since slice C and the script
            # language did not, so a walk could reach a loose file only by
            # selecting one already in the tree; a two-instance gate needs
            # each instance to open a file of its own (register RC-P9).
            if window.open_file(os.path.abspath(rest)) is None:
                print("script: nothing opened at %r" % rest, flush=True)
        elif verb == "select":
            if window.select_key(rest) is None:
                print("script: nothing answers to %r" % rest, flush=True)
        elif verb == "verb":
            # ``verb LABEL-PREFIX`` — run the current document's own verb, the
            # way a person clicks its button. Every document declares its
            # verbs as QActions (ARCHITECTURE 2.4), so one command reaches
            # every slice's actions without the harness knowing any of them.
            if not window.run_verb(rest):
                print("script: no enabled verb starts with %r" % rest,
                      flush=True)
        elif verb == "press":
            # ``press LABEL-PREFIX`` — the **widget**, not the verb.
            #
            # Brief §87 refuses a QAction as evidence about a button, and
            # ``verb`` above is exactly that substitution: it runs the
            # ``QAction`` the document declared and never touches the thing a
            # person clicks. So this finds a real ``QAbstractButton`` that is
            # enabled and visible, and activates it through
            # ``QAbstractButton.click()``, which runs the widget's own
            # ``clicked`` connections — the path a mouse takes after the
            # press is delivered.
            #
            # **``QTest.mouseClick`` is deliberately not used**, and the
            # reason is a packaging fact rather than a preference:
            # ``PySide6.QtTest`` is in the freeze's ``excludes`` (the spec
            # keeps six bindings), so a gate written on it could run against
            # the checkout and never against the package it exists to judge.
            # The distinction that matters to §87 — widget or ``QAction`` --
            # is kept either way.
            self.press(rest)
        elif verb == "check":
            # ``check NAME`` — one closed probe, answered as JSON on stdout.
            # The driver reads it back; nothing is evaluated in this process
            # on the driver's behalf.
            name, _sep, arg = rest.strip().partition(" ")
            try:
                value = (probe_more(window, name, arg.strip())
                         if name in MORE_PROBES else probe(window, name))
            except Exception as exc:                            # noqa: BLE001
                value = {"error": "%s: %s" % (type(exc).__name__, exc)}
            print("%s %s" % (CHECK_MARK,
                             json.dumps({"name": name, "value": value},
                                        default=str)), flush=True)
        elif verb == "answer":
            # ``answer PATH`` arms the next system chooser; ``answer`` alone
            # arms a cancel, which is what pressing Escape does.
            self.answers.append(os.path.abspath(rest) if rest else "")
        elif verb == "dialog":
            self.dialog_answer = "accept" if rest.strip() == "accept" \
                else "cancel"
        elif verb == "pin":
            # ``pin off`` releases it. A walk that pins and never unpins is a
            # walk whose every later step draws the pinned document, which is
            # correct behavior and a broken script.
            if rest == "off":
                window.nav.unpin()
            else:
                window.nav.pin()
        elif verb == "advanced":
            window.set_advanced(rest != "off")
        elif verb == "inspector":
            window.set_inspector(rest != "off")
        elif verb == "research":
            window.show_research()
        elif verb == "settings":
            # slice J: Settings · About · Diagnostics, on a named tab.
            window.show_settings(rest or "Settings")
        elif verb == "error":
            # slice I: one of the real refusals of BRIEF 76, performed
            # on the surface that owns it (viewmodels/error_walk.py).
            from srcexplorer.app.viewmodels import error_walk
            window.capture_target = None
            error_walk.run(window, rest)
        elif verb == "size":
            # ``showNormal()`` first, and it is not a nicety. Resizing to the
            # screen's own rectangle (2560x1440 here) makes Windows record the
            # window as *maximized*, and a maximized window ignores every
            # later ``resize`` — observed 2026-09-04: 30 of one 60-capture
            # matrix came back 2560x1369 with 1280x720 in their names. A
            # capture harness that silently records the wrong size is worse
            # than one that fails.
            width, _sep, height = rest.lower().partition("x")
            self.want_size = (int(width), int(height))
            self.enforce_size()
        elif verb == "scroll":
            # A long document has states below the fold (slice E's Model and
            # Build sections at 720 px). Scrolling is a view operation, so it
            # belongs to the harness and not to any document.
            bar = self._scroll_bar()
            if bar is not None:
                bar.setValue(int(bar.maximum() * float(rest or 1.0)))
        elif verb == "scrollto":
            # ``scroll F`` is a *fraction* of the scroll range, and the range
            # changes with the window: the same fraction lands on a different
            # section at 720 px and at 1440 px, so a size matrix captured with
            # fractions is a matrix of different states. ``scrollto TEXT``
            # names the section instead — the heading a person would look for
            # — and is therefore the same state at every size (BRIEF 46).
            self.scroll_to(rest)
        elif verb == "theme":
            window.set_theme(rest or "dark")
        elif verb == "capture":
            self.capture(rest or "capture")
        elif verb == "quit":
            window.close()
        elif verb in ("tab", "row", "combo", "camera", "orbit", "pan", "zoom",
                      "role", "hide-object", "menu", "resize", "click"):
            self.step(verb, rest)
        elif not window.addon.script(window, verb, rest):
            print("script: unknown command %r" % verb, flush=True)

    # -- the 2026-12-11 steps ----------------------------------------------
    def step(self, verb: str, rest: str) -> dict:
        """Run one of the read-or-act steps and answer one ``SRCCHECK`` line.

        ``{"step": verb, "ok": true, ...}`` when it acted, or ``"ok": false``
        with ``"refused"`` (the sentence) and ``"known"`` (what the step did
        find) when it would have had to guess. Nothing here opens a window:
        a combo box is set without its popup, a menu is filled the way opening
        it fills it (``aboutToShow``) without being shown, and a row or the 3D
        view gets the mouse events a person's click or drag delivers.
        """
        from PySide6.QtWidgets import QApplication               # noqa: PLC0415
        handler = getattr(self, "_step_" + verb.replace("-", "_"))
        try:
            value = {"step": verb, "ok": True}
            value.update(handler(rest.strip()) or {})
        except Refused as no:
            value = {"step": verb, "ok": False, "refused": no.sentence,
                     "known": no.known}
        QApplication.processEvents()
        print("%s %s" % (CHECK_MARK, json.dumps({"name": STEP, "value": value},
                                                default=str)), flush=True)
        return value

    def _step_tab(self, rest: str) -> dict:
        """``tab [@BAR] TEXT`` -- choose the tab that reads TEXT."""
        bar_name, text = parse_target(rest)
        if not text:
            raise Refused("name the tab")
        window = self.window
        bars = [b for b in tab_bars(window, bar_name)
                if any(clean(b.tabText(i)) == text for i in range(b.count()))]
        seen = [b for b in bars if on_screen(b, window)]
        if not seen:
            raise Refused(("no shown tab bar has a tab %r" % text) if not bars
                          else "the tab %r is on a bar that is not shown" % text,
                          [describe_bar(b, window)
                           for b in tab_bars(window, bar_name)
                           if on_screen(b, window)])
        if len(seen) > 1:
            raise Refused("%d shown tab bars have a tab %r; name one with @BAR"
                          % (len(seen), text),
                          [describe_bar(b, window) for b in seen])
        bar = seen[0]
        index = next(i for i in range(bar.count())
                     if clean(bar.tabText(i)) == text)
        if not bar.isTabEnabled(index):
            raise Refused("the tab %r is off: %s" % (text, bar.tabToolTip(index)))
        bar.setCurrentIndex(index)
        return describe_bar(bar, window)

    def _step_row(self, rest: str) -> dict:
        """``row VIEW | TEXT`` -- click the one row TEXT names."""
        selector, text = view_target(rest)
        view = find_view(self.window, selector)
        if not view.isEnabled():
            raise Refused("the view %r is off" % selector)
        row, index = find_row(view, text)
        click_row(view, index)
        return {"view": names_of(view), "row": row["path"],
                "selected": [" > ".join(r["path"]) for r in view_rows(view)
                             if r["selected"]]}

    def _step_combo(self, rest: str) -> dict:
        """``combo NAME | TEXT`` -- choose TEXT from the combo box NAME."""
        from PySide6.QtWidgets import QComboBox                  # noqa: PLC0415
        name, text = view_target(rest)
        window = self.window
        box = unique(window, QComboBox,
                     lambda b: name in (b.objectName(), b.accessibleName()),
                     "combo box %r" % name,
                     lambda b: describe_combo(b, window))
        index = next((i for i in range(box.count())
                      if box.itemText(i) == text), -1)
        if index < 0:
            raise Refused("the combo box %r has no item %r" % (name, text),
                          [box.itemText(i) for i in range(box.count())])
        if not box.isEnabled():
            raise Refused("the combo box %r is off" % name)
        before = box.currentText()
        box.setCurrentIndex(index)
        # What a choice from the open list emits besides the index change.
        box.activated.emit(index)
        box.textActivated.emit(text)
        out = describe_combo(box, window)
        out["before"] = before
        return out

    def _step_camera(self, rest: str) -> dict:
        """``camera yaw=DEG pitch=DEG distance=D target=X,Y,Z`` -- any subset."""
        import math                                              # noqa: PLC0415
        from dataclasses import replace                          # noqa: PLC0415
        viewport = viewport_of(self.window)
        changes = {}
        for token in rest.split():
            key, sep, value = token.partition("=")
            try:
                if not sep:
                    raise ValueError
                if key in ("yaw", "pitch"):
                    angle = float(value)
                    if key == "pitch" and abs(angle) > 89.0:
                        raise Refused("pitch %s is past the camera's +-89 "
                                      "degree limit" % value)
                    changes[key] = math.radians(angle)
                elif key == "distance":
                    changes[key] = float(value)
                    if changes[key] <= 0:
                        raise ValueError
                elif key == "target":
                    parts = [float(v) for v in value.split(",")]
                    if len(parts) != 3:
                        raise ValueError
                    changes[key] = tuple(parts)
                else:
                    raise Refused("unknown camera key %r" % key,
                                  ["yaw", "pitch", "distance", "target"])
            except ValueError:
                raise Refused("cannot read %r" % token,
                              ["yaw=DEG", "pitch=DEG", "distance=D",
                               "target=X,Y,Z"]) from None
        if not changes:
            raise Refused("name at least one of yaw, pitch, distance, target")
        before = camera_state(viewport)
        viewport._move_camera(replace(viewport._camera, **changes))
        viewport._refresh_status()
        return {"before": before, "camera": camera_state(viewport)}

    def _drag(self, rest: str, button) -> dict:
        from PySide6.QtCore import QEvent, QPointF, Qt           # noqa: PLC0415
        from PySide6.QtGui import QMouseEvent                    # noqa: PLC0415
        from PySide6.QtWidgets import QApplication               # noqa: PLC0415
        viewport = viewport_of(self.window)
        try:
            dx, dy = (float(v) for v in rest.split())
        except ValueError:
            raise Refused("give DX DY in pixels") from None
        if abs(dx) + abs(dy) < 4:
            raise Refused("a drag under 4 pixels is a click, which selects")
        view = viewport._view
        before = camera_state(viewport)
        start = QPointF(view.width() / 2.0, view.height() / 2.0)
        end = QPointF(start.x() + dx, start.y() + dy)
        no = Qt.KeyboardModifier.NoModifier
        for kind, at, held in ((QEvent.Type.MouseButtonPress, start, button),
                               (QEvent.Type.MouseMove, end, button),
                               (QEvent.Type.MouseButtonRelease, end,
                                Qt.MouseButton.NoButton)):
            QApplication.sendEvent(view, QMouseEvent(
                kind, at, QPointF(view.mapToGlobal(at.toPoint())),
                button if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton,
                held, no))
        return {"before": before, "camera": camera_state(viewport)}

    def _step_orbit(self, rest: str) -> dict:
        """``orbit DX DY`` -- a left drag of DX, DY pixels on the 3D view."""
        from PySide6.QtCore import Qt                            # noqa: PLC0415
        return self._drag(rest, Qt.MouseButton.LeftButton)

    def _step_pan(self, rest: str) -> dict:
        """``pan DX DY`` -- a right drag of DX, DY pixels on the 3D view."""
        from PySide6.QtCore import Qt                            # noqa: PLC0415
        return self._drag(rest, Qt.MouseButton.RightButton)

    def _step_zoom(self, rest: str) -> dict:
        """``zoom NOTCHES`` -- wheel notches on the 3D view (+ toward)."""
        from PySide6.QtCore import QPoint, QPointF, Qt           # noqa: PLC0415
        from PySide6.QtGui import QWheelEvent                    # noqa: PLC0415
        from PySide6.QtWidgets import QApplication               # noqa: PLC0415
        viewport = viewport_of(self.window)
        try:
            notches = float(rest)
        except ValueError:
            raise Refused("give a number of wheel notches") from None
        view = viewport._view
        before = camera_state(viewport)
        at = QPointF(view.width() / 2.0, view.height() / 2.0)
        QApplication.sendEvent(view, QWheelEvent(
            at, QPointF(view.mapToGlobal(at.toPoint())), QPoint(0, 0),
            QPoint(0, int(round(120 * notches))), Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
        return {"before": before, "camera": camera_state(viewport)}

    def _role_boxes(self) -> list:
        import re                                                # noqa: PLC0415
        from PySide6.QtWidgets import QCheckBox                  # noqa: PLC0415
        return [b for b in candidates(self.window, QCheckBox)
                if re.fullmatch(r".+ \(\d+\)", b.text())]

    def _step_role(self, rest: str) -> dict:
        """``role NAME on|off`` -- the role switch that reads ``NAME (N)``."""
        name, _sep, want = rest.rpartition(" ")
        if want not in ("on", "off") or not name:
            raise Refused("give a role name and on or off")
        window = self.window
        boxes = [b for b in self._role_boxes()
                 if b.text().rsplit(" (", 1)[0] == name.strip()]
        known = sorted({b.text() for b in self._role_boxes()
                        if on_screen(b, window)})
        seen = [b for b in boxes if on_screen(b, window)]
        if len(seen) != 1:
            raise Refused(("no shown role switch reads %r" % name) if not seen
                          else "%d shown switches read %r" % (len(seen), name),
                          known)
        box = seen[0]
        if not box.isEnabled():
            raise Refused("the role switch %r is off: %s"
                          % (box.text(), box.toolTip()))
        before = bool(box.isChecked())
        if before != (want == "on"):
            box.click()
        return {"role": box.text(), "before": before,
                "checked": bool(box.isChecked())}

    def _step_hide_object(self, rest: str) -> dict:
        """``hide-object PATH`` -- click the object list's row, then *Hide
        selected*: the two things a person does to withhold one placement."""
        viewport = viewport_of(self.window)
        tree = viewport._tree
        if not on_screen(tree, self.window):
            raise Refused("the object list is not shown; switch on "
                          "'Object list' first")
        row, index = find_row(tree, rest)
        click_row(tree, index)
        button = viewport._btn_hide
        if not (button.isEnabled() and on_screen(button, self.window)):
            raise Refused("'%s' is not pressable: %s"
                          % (button.text(), button.toolTip()))
        button.click()
        return {"row": row["path"], "hidden": len(viewport._hidden_parts),
                "show_hidden": viewport._btn_show_hidden.text()}

    def _step_menu(self, rest: str) -> dict:
        """``menu BUTTON | ACTION [on|off]`` -- an entry of a button's menu."""
        from PySide6.QtWidgets import QAbstractButton            # noqa: PLC0415
        name, text = view_target(rest)
        want = None
        if text.endswith((" on", " off")):
            text, _sep, want = text.rpartition(" ")
        window = self.window
        button = unique(window, QAbstractButton,
                        lambda b: clean(b.text()) == name and
                        getattr(b, "menu", lambda: None)() is not None,
                        "menu button %r" % name, lambda b: clean(b.text()))
        menu = button.menu()
        menu.aboutToShow.emit()                 # filled as opening fills it
        actions = [a for a in menu.actions()
                   if not a.isSeparator() and a.text()]
        hits = [a for a in actions if clean(a.text()) == text]
        if len(hits) != 1:
            raise Refused("%d entries of %r read %r" % (len(hits), name, text),
                          [clean(a.text()) for a in actions])
        action = hits[0]
        if not action.isEnabled():
            raise Refused("the entry %r is off" % text)
        before = bool(action.isChecked())
        if want is None:
            if action.isCheckable():
                raise Refused("%r is checkable; say on or off" % text)
            action.trigger()
        elif not action.isCheckable():
            raise Refused("%r is not checkable" % text)
        elif before != (want == "on"):
            action.trigger()
        return {"menu": name, "action": text, "before": before,
                "checked": bool(action.isChecked())}

    def _step_resize(self, rest: str) -> dict:
        """``resize WxH`` -- the size, without ``showNormal``.

        ``size`` restores the window first, which calls ``ShowWindow``; on a
        window started hidden that is the one show a journey run did not want.
        After ``resize`` the capture's size guard resizes only.
        """
        from PySide6.QtWidgets import QApplication               # noqa: PLC0415
        try:
            width, _sep, height = rest.lower().partition("x")
            want = (int(width), int(height))
        except ValueError:
            raise Refused("give WxH, e.g. 1440x1000") from None
        self.want_size = want
        self.resize_only = True
        self.window.resize(*want)
        QApplication.processEvents()
        return {"asked": list(want),
                "given": [self.window.width(), self.window.height()]}

    def press(self, prefix: str) -> bool:
        """Press the button whose text starts with *prefix*. Say either way.

        Searched on the document first and then on the whole window, so a
        page's own control wins over a chrome control of the same name; the
        document, the header's verb bar, the inspector and any open dialog
        are all reachable. A prefix that matches a button which is present
        but **off** is reported as off *with the reason the button carries*,
        because *"no such button"* and *"that button is disabled and here is
        why"* are different findings and a gate that folded them together
        would report the second as the first.
        """
        from PySide6.QtWidgets import QAbstractButton          # noqa: PLC0415
        from PySide6.QtWidgets import QApplication             # noqa: PLC0415
        window = self.window
        want = prefix.strip()
        seen: list = []
        for root in ([self.window._document, window]
                     + list(QApplication.topLevelWidgets())):
            if root is None:
                continue
            for button in root.findChildren(QAbstractButton):
                text = button.text()
                if not text or not text.startswith(want):
                    continue
                if button in seen:
                    continue
                seen.append(button)
                if button.isEnabled() and button.isVisibleTo(root):
                    button.click()
                    QApplication.processEvents()
                    print("pressed %s" % text, flush=True)
                    return True
        if seen:
            worst = seen[0]
            print("press: %r is present and not pressable (enabled=%s, "
                  "visible=%s, reason=%r)"
                  % (worst.text(), worst.isEnabled(),
                     worst.isVisibleTo(window), worst.toolTip()), flush=True)
        else:
            print("press: no button starts with %r" % want, flush=True)
        return False

    def enforce_size(self) -> bool:
        """Put the window back at the size the walk asked for.

        Resizing to the screen's own rectangle makes Windows record the
        window as maximized, and a maximized window silently ignores every
        later ``resize`` — measured 2026-09-04: one 60-capture matrix came
        back with 14 pictures at 2560x1369 under names that said 1366x768,
        and the re-fit happened *after* the ``size`` command had already
        reported the right number. So this is called again at every capture,
        and it reports rather than hides a size it could not obtain.
        """
        from PySide6.QtWidgets import QApplication as _App     # noqa: PLC0415
        want = self.want_size
        if want is None:
            return True
        window = self.window
        for _attempt in range(3):
            if (window.width(), window.height()) == want:
                return True
            if not getattr(self, "resize_only", False):
                window.showNormal()
            window.resize(*want)
            _App.processEvents()
        if (window.width(), window.height()) != want:
            print("script: size %dx%d asked, %dx%d given"
                  % (want[0], want[1], window.width(), window.height()),
                  flush=True)
            return False
        return True

    def scroll_to(self, label: str) -> None:
        """Scroll the document until the section whose heading starts with
        *label* is at the top of the view.

        Why by name and not by fraction: the capture matrix of BRIEF 46 takes
        the same state at four window sizes, and a scroll *fraction* is a
        fraction of ``maximum() = content height - viewport height``, which
        changes with every one of them. Naming the heading makes the four
        pictures the same state instead of four different ones.
        """
        from PySide6.QtCore import QPoint                        # noqa: PLC0415
        from PySide6.QtWidgets import QLabel                     # noqa: PLC0415
        doc = self.window._document
        bar = (doc.verticalScrollBar()
               if hasattr(doc, "verticalScrollBar") else None)
        body = doc.widget() if hasattr(doc, "widget") else None
        if bar is None or body is None:
            print("script: the document does not scroll", flush=True)
            return
        want = label.strip().casefold()
        for widget in body.findChildren(QLabel):
            if widget.text().strip().casefold().startswith(want):
                y = widget.mapTo(body, QPoint(0, 0)).y()
                bar.setValue(max(0, y - 12))
                return
        print("script: no heading starts with %r" % label, flush=True)

    def capture(self, name: str) -> None:
        """The window as a PNG, with a JSON sidecar naming what it shows.

        ``window.capture_target`` overrides the window for one capture. Slice I
        needs it for the one case whose surface is a dialog — the *New vehicle*
        dialog with the adapter's name refusal drawn inside it — because that
        dialog is its own top-level window and would not appear in a grab of
        the main one. It is cleared after use.
        """
        from PySide6.QtWidgets import QApplication
        base, _sep, mode = name.partition(" ")
        if mode.strip() == "view":
            self.capture_view(base)
            return
        self.enforce_size()
        QApplication.processEvents()
        os.makedirs(self.capture_dir, exist_ok=True)
        png = os.path.join(self.capture_dir, "%s.png" % name)
        target = getattr(self.window, "capture_target", None) or self.window
        target.grab().save(png)
        self.window.capture_target = None
        node = self.window.nav.selected if self.window.nav else None
        shown = self.window._shown
        sidecar = {
            "name": name,
            "png": os.path.basename(png),
            "size": [self.window.width(), self.window.height()],
            "title": self.window.windowTitle(),
            "selection": node.key if node is not None else None,
            "selection_display": node.display if node is not None else None,
            "document": shown.kind if shown is not None else "home",
            "theme": self.window.tokens.name,
            "density": self.window.tokens.density.value,
            "advanced": self.window.advanced,
            "inspector": self.window.inspector.isVisible(),
            "time_to_window_s": round(self.measured, 3),
            "captured": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        with open(os.path.join(self.capture_dir, "%s.json" % name), "w",
                  encoding="utf-8") as fh:
            json.dump(sidecar, fh, indent=2)
        print("captured %s" % png, flush=True)

    def capture_view(self, name: str) -> None:
        """``capture NAME view`` (2026-12-11): the 3D view widget alone.

        A whole-window capture changes when a side panel opens (*Object
        list* narrows the view), so two pictures of one scene stopped being
        comparable; this grabs the document's one shown 3D view, at its own
        size, and says so in the sidecar with the camera it was taken from.
        A page without exactly one shown 3D view answers a refusal and
        writes nothing.
        """
        from PySide6.QtWidgets import QApplication              # noqa: PLC0415
        QApplication.processEvents()
        try:
            viewport = viewport_of(self.window)
        except Refused as no:
            print("%s %s" % (CHECK_MARK, json.dumps(
                {"name": STEP, "value": {"step": "capture", "ok": False,
                                         "refused": no.sentence}})), flush=True)
            return
        view = viewport._view
        os.makedirs(self.capture_dir, exist_ok=True)
        png = os.path.join(self.capture_dir, "%s.png" % name)
        view.grab().save(png)
        sidecar = {"name": name, "png": os.path.basename(png),
                   "target": "3d view", "size": [view.width(), view.height()],
                   "camera": camera_state(viewport),
                   "captured": time.strftime("%Y-%m-%dT%H:%M:%S")}
        with open(os.path.join(self.capture_dir, "%s.json" % name), "w",
                  encoding="utf-8") as fh:
            json.dump(sidecar, fh, indent=2)
        print("captured %s" % png, flush=True)

    def _step_click(self, rest: str) -> dict:
        """``click X Y`` or ``click center`` -- a left press and release at one
        point of the 3D view (view pixels), which the viewer treats as a
        selecting click. Answers what the click picked and what is selected."""
        from PySide6.QtCore import QEvent, QPointF, Qt           # noqa: PLC0415
        from PySide6.QtGui import QMouseEvent                    # noqa: PLC0415
        from PySide6.QtWidgets import QApplication               # noqa: PLC0415
        viewport = viewport_of(self.window)
        view = viewport._view
        if rest.strip() == "center":
            x, y = view.width() // 2, view.height() // 2
        else:
            try:
                x, y = (int(v) for v in rest.split())
            except ValueError:
                raise Refused("give X Y in the 3D view's pixels, or 'center'") from None
        if not (0 <= x < view.width() and 0 <= y < view.height()):
            raise Refused("(%d, %d) is outside the 3D view (%d x %d)"
                          % (x, y, view.width(), view.height()))
        picked = []
        viewport.selectionChanged.connect(picked.append)
        try:
            at = QPointF(x, y)
            world = QPointF(view.mapToGlobal(at.toPoint()))
            for kind, held in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                               (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
                QApplication.sendEvent(view, QMouseEvent(
                    kind, at, world, Qt.MouseButton.LeftButton, held,
                    Qt.KeyboardModifier.NoModifier))
            QApplication.processEvents()
        finally:
            viewport.selectionChanged.disconnect(picked.append)
        out = scene_selection(viewport)
        out.update({"at": [x, y], "view_size": [view.width(), view.height()],
                    "picked": scene_part(viewport, picked[-1])
                    if picked and picked[-1] >= 0 else None})
        return out

# -- the 2026-12-11 steps' shared readers ---------------------------------------
class Refused(Exception):
    """A step or probe that will not guess. ``known`` is what it did find."""

    def __init__(self, sentence: str, known=()) -> None:
        super().__init__(sentence)
        self.sentence = sentence
        self.known = list(known)


def parse_target(arg: str) -> tuple[str, str]:
    """``[@NAME] [| TEXT]`` -> ``(NAME, TEXT)``; either may be ``""``.

    ``@NAME`` runs to the ``|`` when there is one, so a name with spaces
    (*Look from*) needs no quoting; without a ``|`` it is one word.
    """
    arg = (arg or "").strip()
    name, text = "", arg
    if "|" in arg:
        head, _sep, text = arg.partition("|")
        head, text = head.strip(), text.strip()
        name = head[1:].strip() if head.startswith("@") else head
    elif arg.startswith("@"):
        name, _sep, text = arg[1:].partition(" ")
        name, text = name.strip(), text.strip()
    return name, text


def view_target(arg: str) -> tuple[str, str]:
    """``SELECTOR [| TEXT]`` for the view steps: the selector is everything
    before the ``|`` (a header such as *Object* needs no ``@``)."""
    head, _sep, text = (arg or "").partition("|")
    head = head.strip()
    return (head[1:].strip() if head.startswith("@") else head), text.strip()


def clean(text: str) -> str:
    """Widget text as a person reads it: no mnemonic ampersand."""
    return (text or "").replace("&&", "\0").replace("&", "").replace("\0", "&")


def candidates(window, cls) -> list:
    """Widgets of ``cls`` a step may address: the document's, then the
    chrome's that are on screen. Documents left in other tabs are hidden
    children of the window and are not addressable."""
    doc = window._document
    out = []
    if doc is not None:
        if isinstance(doc, cls):
            out.append(doc)
        out += doc.findChildren(cls)
    for widget in window.findChildren(cls):
        if widget in out or (doc is not None and doc.isAncestorOf(widget)):
            continue
        if widget.isVisibleTo(window):
            out.append(widget)
    return out


def names_of(widget) -> list[str]:
    """The names a step may call ``widget`` by: object and accessible name,
    its own and, for a tab bar or a view's header, its owner's."""
    out = []
    for w in (widget, widget.parentWidget()):
        if w is None:
            continue
        for n in (w.objectName(), w.accessibleName()):
            if n and n not in out:
                out.append(n)
    return out


def on_screen(widget, window) -> bool:
    return bool(widget.isVisibleTo(window))


def unique(window, cls, match, what: str, describe):
    """The one widget of ``cls`` that ``match`` accepts, preferring those a
    person can see; refuse none and refuse two."""
    pool = candidates(window, cls)
    hits = [w for w in pool if match(w)]
    seen = [w for w in hits if on_screen(w, window)]
    if len(seen) == 1:
        return seen[0]
    if len(seen) > 1:
        raise Refused("%s matches %d visible widgets; name one with @NAME"
                      % (what, len(seen)), [describe(w) for w in seen])
    if hits:
        raise Refused("%s is on a widget that is not shown" % what,
                      [describe(w) for w in hits])
    raise Refused("nothing answers to %s" % what,
                  [describe(w) for w in pool if on_screen(w, window)])


def tab_bars(window, name: str = "") -> list:
    from PySide6.QtWidgets import QTabBar                       # noqa: PLC0415
    return [b for b in candidates(window, QTabBar)
            if not name or name in names_of(b)]


def describe_bar(bar, window) -> dict:
    return {"bar": names_of(bar), "visible": on_screen(bar, window),
            "current": clean(bar.tabText(bar.currentIndex())),
            "tabs": [{"text": clean(bar.tabText(i)),
                      "enabled": bool(bar.isTabEnabled(i)),
                      "tooltip": bar.tabToolTip(i)}
                     for i in range(bar.count())]}


def columns(model, parent) -> int:
    """How many columns ``model`` has under ``parent``, for every model kind.

    A list model has one, and says so in C++ only: ``QAbstractListModel``
    makes ``columnCount`` private, so PySide6 refuses the call on a C++ list
    model (``QStringListModel``, ``QListWidget``'s) and requires the parent on
    a Python one."""
    from PySide6.QtCore import QAbstractListModel               # noqa: PLC0415
    if isinstance(model, QAbstractListModel):
        return 1
    return model.columnCount(parent)


def headers(view) -> list[str]:
    """The column headers of ``view``'s model.

    ``columnCount`` is asked with an explicit root index: PySide6 binds
    ``QAbstractListModel.columnCount`` with its parent argument required, so
    the bare call raised on a page that also held a list view (the *Rasters*
    list), and every ``rows``/``row`` step on that page failed (packaged run
    2026-12-11, receipts in ``journeys/PART2_VERDICT.json``).
    """
    from PySide6.QtCore import QModelIndex, Qt                  # noqa: PLC0415
    model = view.model()
    if model is None:
        return []
    out = []
    for c in range(columns(model, QModelIndex())):
        value = model.headerData(c, Qt.Orientation.Horizontal,
                                 Qt.ItemDataRole.DisplayRole)
        out.append("" if value is None else str(value))
    return out


def find_view(window, selector: str):
    """An item view by object name, accessible name, or a column header."""
    from PySide6.QtWidgets import QAbstractItemView, QHeaderView  # noqa: PLC0415
    if not selector:
        raise Refused("name the view: an object name, accessible name, or "
                      "column header")
    # A header is an item view of its owner's model; it is part of the view.
    return unique(window, QAbstractItemView,
                  lambda v: not isinstance(v, QHeaderView) and
                  (selector in (v.objectName(), v.accessibleName())
                   or selector in headers(v)),
                  "view %r" % selector,
                  lambda v: {"names": names_of(v), "headers": headers(v)})


def _checked(value):
    if value is None:
        return None
    number = getattr(value, "value", value)
    try:
        number = int(number)
    except (TypeError, ValueError):
        return None
    return {0: "unchecked", 1: "partial", 2: "checked"}.get(number)


def view_rows(view) -> list[dict]:
    """Every row of ``view``'s model, depth first, as a person would read it:
    the text, check state and tooltip of each cell, and whether the row is
    hidden, selected or current. ``occurrence`` counts rows with the same
    path, from 1, so two rows that read alike can still be named apart
    (``row VIEW | PATH #2``). Children are read for tree views only, and
    every count is asked with an explicit parent, whatever the model kind."""
    from PySide6.QtCore import QModelIndex, Qt                  # noqa: PLC0415
    from PySide6.QtWidgets import QTreeView                     # noqa: PLC0415
    model = view.model()
    if model is None:
        return []
    selection = view.selectionModel()
    current = view.currentIndex()
    tree = isinstance(view, QTreeView)
    seen: dict = {}
    out = []

    def hidden(row, parent) -> bool:
        try:
            return bool(view.isRowHidden(row, parent))
        except TypeError:
            return bool(view.isRowHidden(row))

    def walk(parent, depth, path, names):
        for r in range(model.rowCount(parent)):
            first = model.index(r, 0, parent)
            cells = []
            for c in range(columns(model, parent)):
                index = model.index(r, c, parent)
                text = model.data(index, Qt.ItemDataRole.DisplayRole)
                tip = model.data(index, Qt.ItemDataRole.ToolTipRole)
                cells.append({"text": "" if text is None else str(text),
                              "checked": _checked(model.data(
                                  index, Qt.ItemDataRole.CheckStateRole)),
                              "tooltip": "" if tip is None else str(tip)})
            label = cells[0]["text"] if cells else ""
            key = tuple(names + [label])
            seen[key] = seen.get(key, 0) + 1
            out.append({"path": names + [label], "occurrence": seen[key],
                        "rows": path + [r],
                        "depth": depth, "cells": cells,
                        "hidden": hidden(r, parent),
                        "selected": bool(selection is not None and
                                         selection.isRowSelected(r, parent)),
                        "current": first == current})
            if tree and depth < 32 and model.hasChildren(first):
                walk(first, depth + 1, path + [r], names + [label])

    walk(QModelIndex(), 0, [], [])
    return out


def find_row(view, text: str) -> tuple:
    """The one row ``text`` names: a path of first-column texts joined with
    ``" > "``, or the exact text of one of its cells, optionally followed by
    ``#N`` to take the Nth of several rows that read alike. Without ``#N``,
    two matches are refused with each one's cells, so a driver can see what
    tells them apart and name one."""
    import re                                                    # noqa: PLC0415
    from PySide6.QtCore import QModelIndex                      # noqa: PLC0415
    if not text:
        raise Refused("name the row after '|'")
    which = None
    numbered = re.fullmatch(r"(.*?)\s+#(\d+)", text.strip())
    if numbered:
        text, which = numbered.group(1), int(numbered.group(2))
    rows = view_rows(view)
    if " > " in text:
        want = [p.strip() for p in text.split(" > ")]
        hits = [r for r in rows if r["path"] == want]
    else:
        hits = [r for r in rows if any(c["text"] == text for c in r["cells"])]
    if not hits:
        raise Refused("no row reads %r" % text,
                      [" > ".join(r["path"]) for r in rows[:40]])
    if which is not None:
        if not 1 <= which <= len(hits):
            raise Refused("%d rows read %r; #%d is not one of them"
                          % (len(hits), text, which),
                          [" > ".join(r["path"]) for r in hits])
        hits = [hits[which - 1]]
    if len(hits) > 1:
        raise Refused("%d rows read %r; add #1 to #%d, or give a path with "
                      "' > '" % (len(hits), text, len(hits)),
                      [{"match": "#%d" % (k + 1), "path": " > ".join(r["path"]),
                        "cells": [{"text": c["text"], "tooltip": c["tooltip"]}
                                  for c in r["cells"]]}
                       for k, r in enumerate(hits)])
    model, index = view.model(), QModelIndex()
    for r in hits[0]["rows"]:
        index = model.index(r, 0, index)
    return hits[0], index


def click_row(view, index) -> None:
    """A left click on the row's first cell, delivered as a mouse would be."""
    from PySide6.QtCore import QEvent, QPointF, Qt               # noqa: PLC0415
    from PySide6.QtGui import QMouseEvent                        # noqa: PLC0415
    from PySide6.QtWidgets import QApplication                   # noqa: PLC0415
    view.scrollTo(index)
    QApplication.processEvents()
    rect = view.visualRect(index)
    if rect.isEmpty():
        raise Refused("the row is not drawn (is its parent collapsed?)")
    port = view.viewport()
    local = QPointF(rect.center())
    world = QPointF(port.mapToGlobal(rect.center()))
    for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        QApplication.sendEvent(port, QMouseEvent(
            kind, local, world, Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton if kind == QEvent.Type.MouseButtonPress
            else Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()


def describe_combo(box, window) -> dict:
    return {"names": names_of(box), "current": box.currentText(),
            "items": [box.itemText(i) for i in range(box.count())],
            "enabled": bool(box.isEnabled()), "visible": on_screen(box, window),
            "tooltip": box.toolTip()}


def viewport_of(window):
    """The document's one shown 3D viewport, or a refusal."""
    from srcexplorer.view3d.viewport import Viewport            # noqa: PLC0415
    doc = window._document
    pool = ([doc] if isinstance(doc, Viewport) else []) + \
        (doc.findChildren(Viewport) if doc is not None else [])
    seen = [v for v in pool if on_screen(v, window)]
    if len(seen) != 1:
        raise Refused("this page shows %d 3D views; the camera steps need one"
                      % len(seen))
    return seen[0]


def camera_state(viewport) -> dict:
    import math                                                  # noqa: PLC0415
    cam = viewport._camera
    drawn = getattr(viewport._view, "_camera", None)
    look = getattr(viewport, "_look", None)
    return {"yaw": round(math.degrees(cam.yaw), 6),
            "pitch": round(math.degrees(cam.pitch), 6),
            "distance": cam.distance, "target": list(cam.target),
            "eye": list(cam.eye), "fov": round(math.degrees(cam.fov), 6),
            "radius": cam.radius, "ortho": bool(cam.ortho),
            "renderer": type(viewport._view).__name__,
            "renderer_agrees": drawn == cam,
            "look": look.currentText() if look is not None else None}


def scene_part(viewport, index: int) -> dict:
    """One placement of the 3D view as a person reads it in the object list,
    with the materials of the batches it draws."""
    data = viewport._data
    part = next((p for p in getattr(data, "parts", ()) if p.index == index), None)
    if part is None:
        return {"index": index}
    wrap = getattr(data, "material_wrap", {}) or {}
    materials = sorted({b.material for b in data.batches
                        if b.part == index and b.material})
    return {"index": index, "title": getattr(part, "title", ""),
            "label": getattr(part, "label", ""),
            "mesh_role": getattr(part, "mesh_role", ""),
            "role": viewport._layers.part_role.get(index, ""),
            "materials": materials,
            "wrap": {m: list(wrap.get(m, ("repeat", "repeat"))) for m in materials}}


def scene_selection(viewport) -> dict:
    """What the 3D view has selected and hidden, and the texture addressing
    its scene declares (``material_wrap``: what the view samples with)."""
    data = viewport._data
    return {"selected": [scene_part(viewport, i) for i in sorted(viewport._selected)],
            "hidden": sorted(viewport._hidden_parts),
            "material_wrap": {str(k): list(v) for k, v in
                              (getattr(data, "material_wrap", {}) or {}).items()}}


def texts(window, arg: str) -> dict:
    """Every label under the document (or ``@NAME``), uncut and uncapped."""
    from PySide6.QtWidgets import QLabel, QWidget                # noqa: PLC0415
    name, text = parse_target(arg)
    root = window._document if window._document is not None else window
    if name:
        # A read, so a hidden ancestor is allowed (a page's other tab).
        hits = [w for w in candidates(window, QWidget)
                if name in (w.objectName(), w.accessibleName())]
        if len(hits) != 1:
            raise Refused("@%s names %d widgets" % (name, len(hits)),
                          [names_of(w) for w in hits])
        root = hits[0]
    rows = [{"text": w.text(), "visible": on_screen(w, window),
             "object": w.objectName()}
            for w in root.findChildren(QLabel) if w.text().strip()]
    if text:
        rows = [r for r in rows if text in r["text"]]
    return {"root": names_of(root) or [type(root).__name__],
            "count": len(rows), "labels": rows}


def checked_states(window, arg: str) -> dict:
    """Check boxes and checkable buttons and actions, with their state."""
    from PySide6.QtGui import QAction                            # noqa: PLC0415
    from PySide6.QtWidgets import QAbstractButton                # noqa: PLC0415
    _name, text = parse_target(arg)
    buttons = [{"text": clean(b.text()), "checked": bool(b.isChecked()),
                "enabled": bool(b.isEnabled()), "visible": on_screen(b, window),
                "tooltip": b.toolTip()}
               for b in candidates(window, QAbstractButton)
               if b.isCheckable() and b.text()]
    actions = []
    roots = [window._document, window] if window._document is not None \
        else [window]
    seen = set()
    for root in roots:
        for a in root.findChildren(QAction):
            if not a.isCheckable() or not a.text() or id(a) in seen:
                continue
            seen.add(id(a))
            owner = a.parent()
            actions.append({"text": clean(a.text()), "checked": bool(a.isChecked()),
                            "enabled": bool(a.isEnabled()),
                            "menu": clean(getattr(owner, "title", lambda: "")())
                            if owner is not None else ""})
    if text:
        buttons = [b for b in buttons if text in b["text"]]
        actions = [a for a in actions if text in a["text"]]
    return {"buttons": buttons, "actions": actions}


#: The probes ``check NAME ARG`` adds (2026-12-11). They take an argument
#: in the grammar the steps share -- ``[@NAME] [| TEXT]``, where ``@NAME``
#: names a widget by object or accessible name and ``TEXT`` filters by
#: substring. ``labels`` keeps its cut and cap, because gates written
#: against it count on them; ``text`` is the uncut, uncapped read. Defined
#: here, below the original module, because ``SIDE_EFFECTS.md`` cites a
#: line number above.
MORE_PROBES = ("text", "checked", "tabs", "rows", "combos", "camera", "picked")
PROBES = PROBES + MORE_PROBES

#: The read-or-act steps (2026-12-11); see :class:`ScriptRunner`.
STEPS = ("tab", "row", "combo", "camera", "orbit", "pan", "zoom", "role",
         "hide-object", "menu", "resize", "click")
COMMANDS = COMMANDS + STEPS

#: The ``SRCCHECK`` name every step answers under.
STEP = "step"


def probe_more(window, name: str, arg: str = ""):
    """Answer one :data:`MORE_PROBES` question; a refusal is an answer."""
    try:
        if name == "text":
            return texts(window, arg)
        if name == "checked":
            return checked_states(window, arg)
        if name == "tabs":
            bar, _text = parse_target(arg)
            return [describe_bar(b, window) for b in tab_bars(window, bar)]
        if name == "rows":
            selector, text = view_target(arg)
            view = find_view(window, selector)
            rows = view_rows(view)
            if text:
                rows = [r for r in rows if any(text in c["text"] or
                                               text in c["tooltip"]
                                               for c in r["cells"])]
            return {"view": names_of(view), "headers": headers(view),
                    "visible": on_screen(view, window), "matched": len(rows),
                    "rows": rows}
        if name == "combos":
            _name, text = parse_target(arg)
            from PySide6.QtWidgets import QComboBox             # noqa: PLC0415
            return [describe_combo(b, window)
                    for b in candidates(window, QComboBox)
                    if not text or any(text in n for n in names_of(b))]
        if name == "camera":
            return camera_state(viewport_of(window))
        if name == "picked":
            return scene_selection(viewport_of(window))
    except Refused as no:
        return {"refused": no.sentence, "known": no.known}
    return {"error": "unknown probe", "known": list(PROBES)}


if __name__ == "__main__":
    sys.exit(main())

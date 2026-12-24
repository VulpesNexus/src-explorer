"""
srcsdk.core.verbs — what a **user** can do, as opposed to what the SDK knows.

**The instrument this project was missing.** `tools.audit` measures format
coverage — how many extensions a codec claims, how many round-trip. It has no
column for whether any of that is reachable, so the Explorer shipped for weeks
with a proven-exact OBJ exporter that no button invoked, an image viewer with
zero buttons, and 3,780 tunable game parameters sitting in the corpus as plain
text that no pane displayed. None of that was hidden. It was simply never
measured, and a gap nothing measures is a gap nobody sees.

So this module answers, per format, the question the *Capability First* policy
asks of every discovery:

    "What new capability does this unlock?"

and, for each verb, distinguishes the three states that actually matter:

    SDK_ONLY    the SDK can do it and no user can reach it   ← the actionable one
    EXPOSED     a user can do it
    BLOCKED     it is not possible yet, and the reason is stated

`SDK_ONLY` is the whole point. `BLOCKED` is not a failure — a codec that
refuses to write what it cannot rebuild is behaving correctly, and the policy
explicitly accepts *"explain why that capability is not yet possible"* as a
complete answer.

Why GUI exposure is introspected and not declared
-------------------------------------------------
A hand-maintained table of "which panels have export buttons" would be wrong
within a sprint, and wrong in the flattering direction. Instead the panel
classes are inspected for the methods that implement each verb. When somebody
adds an export button to `ImagePanel`, this ledger turns green **by itself** —
which is the only kind of self-report worth having.

Stdlib-only. Imports the GUI panels defensively: this must work headless.
"""
import collections
import io
import json
import os

#: The verb vocabulary, from the Capability First policy. Closed on purpose --
#: a closed set can be enumerated and reported as incomplete.
VERBS = ("view", "preview", "search", "export", "replace", "rebuild",
         "validate", "compare", "visualize", "edit", "patch")

#: Where a codec's round-trip proof actually came from, when it was not
#: `validate.corpus`.
#:
#: **That harness is scoped to `CORPUS_TITLE = "Burnout 2"`**, so a Generation 0
#: format can never appear in it — and the default sentence below would send a
#: reader to a run that reports nothing. Only codecs whose evidence is
#: elsewhere need a row; everything else takes the default, which stays true.
_ROUND_TRIP_EVIDENCE = {
    "psw": "byte-exact on 1,054 of 1,054 .psw/.p2w/.p1w that parse, across "
           "both titles and all three platforms (srcsdk/tests/test_pswwrite.py). **The "
           "writer's authoring surface is one subsystem** -- a collision "
           "sector's tag, flags and vertex positions; see codecs.pswwrite",
    "sgd": "byte-exact on 1,909 of 1,909 Burnout 1 .sgd across 14 builds and "
           "both byte orders (srcsdk/tests/test_sgd_build.py -- not "
           "validate.corpus, which is scoped to Burnout 2)",
}

SDK_ONLY = "sdk-only"
EXPOSED = "exposed"
BLOCKED = "blocked"
NA = "n/a"

#: Ordered worst-actionable first, so a report sorts usefully.
_ORDER = {SDK_ONLY: 0, BLOCKED: 1, EXPOSED: 2, NA: 3}

# -- the second axis: reachable is not the same as correct -------------------
#
# `EXPOSED` answers "can a user get at this?". It answered nothing at all about
# whether what came out was usable, and the two were being read as one: the
# moment export buttons existed, the ledger reported `export` exposed for every
# scene format, including `.bgd` — whose scene is a **point cloud** of AI lane
# nodes and whose OBJ therefore contains 13,498 vertices and zero faces. That
# is a faithful export and it is not what a user pressing "Export OBJ" expects
# to open. A ledger where that looks identical to a car that round-trips
# exactly through Blender is a ledger nobody should trust.
#
# So quality is measured separately, from evidence a tool produced, and
# `VALIDATED` is only ever claimed when that evidence exists.
VALIDATED = "validated"      # an external witness confirmed the output
CAVEATED = "caveated"        # it works, and the user must be told something
UNPROVEN = "unproven"        # reachable; nothing has ever checked the result
FAILING = "failing"          # measured, and the output is wrong

_QUALITY_ORDER = {FAILING: 0, UNPROVEN: 1, CAVEATED: 2, VALIDATED: 3, NA: 4}

#: Where `tools.exportaudit --json` writes the evidence this module reads.
EVIDENCE_FILE = "export_validation.json"

# -- the third axis: a yes can be narrower than the verb it answers ----------
#
# **A capability that is real for part of a format reads as a capability for
# all of it.** `replace` on `xmv` is *"one declared PCM track, at the duration
# it already has"* — and rendered as the word `exposed` in a column headed
# *replace*, it says the SDK can replace what a user means by "the audio". The
# restriction was being carried in `evidence` as *"scoped: … See the codec's
# own contract for what it accepts"*, which is a **pointer** where a sentence
# belongs: it tells a reader there is a rule and not what the rule is.
#
# `scope` is the same idea `core.videocontract.answer(scope=)` carries for the
# six video verbs, deliberately spelled the same, and it obeys the same law --
# a restriction may only narrow a *yes*. Hanging one on `BLOCKED` or `NA` says
# the answer is smaller than a no, which is not a thing an answer can be.
#
# It is the codec's own words, never composed here: `payload_scope` is read off
# the codec by `getattr`, so a container that declares a payload operation
# declares what that operation accepts in the same module, and nothing above
# the codec layer holds a table of restrictions.
Verdict = collections.namedtuple("Verdict",
                                 "verb state why quality evidence scope")
Verdict.__new__.__defaults__ = (UNPROVEN, "", "")

#: States a `scope` may narrow. Both mean *"a user can get at this"*; the
#: other two mean the opposite and a restriction on them is meaningless.
NARROWABLE = (EXPOSED, SDK_ONLY)


def verdict(verb, state, why, quality=UNPROVEN, evidence="", scope=""):
    """A `Verdict`, refusing a scope that does not narrow a yes.

    A plain `Verdict(...)` still constructs — the namedtuple is the storage
    and this is the checked door. Everything in this module goes through it.
    """
    if scope and state not in NARROWABLE:
        raise ValueError(
            "the %s row states %s and declares a scope. A scope narrows a "
            "yes; %s is not one." % (verb, state, state))
    return Verdict(verb, state, why, quality, evidence, scope)


#: The attribute a codec declares to say what its payload substitution accepts.
#: One sentence, in the codec's own words, completing *"this can replace ..."*.
PAYLOAD_SCOPE_ATTR = "payload_scope"

#: What is reported when a codec declares a payload operation and no scope.
#: **Deliberately unhelpful**, because it is what an unqualified yes looks like
#: once the qualifier is missing, and `tests.test_verbs` fails on it.
UNDECLARED_SCOPE = ("this codec declares a payload operation and does not say "
                    "what it accepts")


def payload_scope(codec):
    """What a payload substitution on this codec is restricted to.

    Read off the codec, never composed here — the same discovery
    `replaces_a_payload` uses for the operation itself, so the restriction and
    the capability arrive together or the gap is visible.
    """
    return getattr(codec, PAYLOAD_SCOPE_ATTR, "") or UNDECLARED_SCOPE


# **How panel exposure is established, and why it is read and not imported**
# (register §10 row RC-P1b / F-b, closed in Stage 9).
#
# Until Stage 9 the three functions below imported the Tk panel classes and
# introspected them, so `for_codec` — which every capability sentence in both
# shells goes through — loaded Tcl/Tk on every call. Measured 2026-09-06 in
# fresh interpreters: `openasset.capability_line` was Tk-free to import and not
# to call, and `python -m srcsdk.tools.uicontract` still needed Tk on the
# machine after RC-P1 had lifted `OpenAsset` out of the window.
#
# The row named three ways out — parse the panels' source, declare exposure
# per panel, or ask the panels through a Tk-free registry — and this is the
# **first**: :func:`declared_methods` reads the panel module with `ast` and
# returns the method names the class declares, following only bases it can
# resolve inside `srcsdk`.
#
# Why that one, in the module's own terms. The reason these functions
# introspect at all is written into their docstrings: *"the alternative is a
# table somebody has to remember to update"*, and a table that is not updated
# flatters. Declaring exposure per panel is that table. A Tk-free registry is
# the same table with an import in front of it. Reading the source keeps the
# property the module was built on — **add an export button to `ImagePanel`
# and this ledger turns green by itself** — and pays for it with a parser
# instead of an interpreter.
#
# What it cannot see, stated: names a panel inherits from **`ttk.Frame` and
# its bases**, because those live in Tcl/Tk and reading them is the thing
# being avoided. The measurement that settles whether that matters is in the
# commit: `for_codec` over all 28 registered codecs, and `_panel_verbs`,
# `_app_verbs` and `_pane_offers` on their own, are byte-identical before and
# after. `_pane_offers` never saw them anyway — it reads `vars(cls)` on
# purpose, because Tk contributes hundreds of inherited names and a substring
# match over `dir()` would answer yes for every pane and turn a measurement
# into a rubber stamp.
#
# The history this module records at `_pane_offers` still governs: widening a
# shared signal to fix one row silently deleted a real `sdk-only` gap. Nothing
# here widens a signal. Each function asks the same question of the same class
# and gets the same answer by a route with no window in it.
#: `srcsdk/tools`, resolved from this file rather than spelled: the panel
#: modules are read from disc and never imported.
_TOOLS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")


def _class_defs(path, _cache={}):
    """`{class name: ast.ClassDef}` for one module, parsed once.

    A parse failure is an empty mapping, never an exception: this module is
    the one that must work headless, and a panel that will not parse is the
    same kind of absence as a panel that is not installed.
    """
    if path in _cache:
        return _cache[path]
    out = {}
    try:
        import ast
        with io.open(path, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), path)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                out.setdefault(node.name, node)
    except Exception:                                        # noqa: BLE001
        out = {}
    _cache[path] = out
    return out


def _module_path(module):
    """`srcsdk/tools/<module>.py`, or "" when it is not there."""
    path = os.path.join(_TOOLS_DIR, module + ".py")
    return path if os.path.isfile(path) else ""


def _own_names(node):
    """Every public name the class body binds to something callable.

    `def`, `async def`, and a class-level assignment whose value is a lambda
    or a `staticmethod`/`classmethod` wrapper — which is the ast-level
    reading of `callable(vars(cls)[name])`.
    """
    import ast
    names = []
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not item.name.startswith("_"):
                names.append(item.name)
        elif isinstance(item, ast.Assign) and isinstance(
                item.value, (ast.Lambda, ast.Call)):
            for target in item.targets:
                if isinstance(target, ast.Name) and \
                        not target.id.startswith("_"):
                    names.append(target.id)
    return names


def declared_methods(module, cls_name, inherited=True, _cache={}):
    """Public method names `cls_name` declares in `srcsdk/tools/<module>.py`.

    Read with `ast`; nothing is imported and no window is created, which is
    the whole of register row RC-P1b. `inherited` follows base classes that
    can be resolved **inside `srcsdk`** — in the same file, or through a
    `from .x import Y` / `from srcsdk.tools.x import Y` in it. A base spelled
    `ttk.Frame` cannot be resolved and is left out, deliberately and visibly.

    Returns `[]` for a module that is not installed, which is the same answer
    the old `try: import ... except Exception: pass` gave.
    """
    key = (module, cls_name, bool(inherited))
    if key in _cache:
        return _cache[key]
    path = _module_path(module)
    if not path:
        _cache[key] = []
        return []
    names = _collect(path, cls_name, bool(inherited), set())
    _cache[key] = names
    return names


def _collect(path, cls_name, inherited, seen):
    """`declared_methods`, recursing through resolvable bases."""
    import ast
    if (path, cls_name) in seen:
        return []
    seen.add((path, cls_name))
    classes = _class_defs(path)
    node = classes.get(cls_name)
    if node is None:
        return []
    names = list(_own_names(node))
    if not inherited:
        return names
    imports = _srcsdk_imports(path)
    for base in node.bases:
        if isinstance(base, ast.Name):
            if base.id in classes:
                names += _collect(path, base.id, True, seen)
            elif base.id in imports:
                other = _module_path(imports[base.id])
                if other:
                    names += _collect(other, base.id, True, seen)
        # An `ast.Attribute` base -- `ttk.Frame`, `themed.ThemedMixin` --
        # is resolved only for the `srcsdk` half.
        elif isinstance(base, ast.Attribute) and \
                isinstance(base.value, ast.Name):
            other = _module_path(base.value.id)
            if other:
                names += _collect(other, base.attr, True, seen)
    return names


def _srcsdk_imports(path, _cache={}):
    """`{imported name: tools module}` for `from ... import Name` lines that
    name a module of `srcsdk.tools`."""
    if path in _cache:
        return _cache[path]
    import ast
    out = {}
    try:
        with io.open(path, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), path)
    except Exception:                                        # noqa: BLE001
        _cache[path] = out
        return out
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or not node.module:
            continue
        module = node.module.rsplit(".", 1)[-1]
        if not _module_path(module):
            continue
        for alias in node.names:
            out[alias.asname or alias.name] = module
    _cache[path] = out
    return out


def _panel_verbs():
    """{preview kind: set of verbs the panel for it actually implements}.

    Measured by introspection. A panel implements `export` when it has a
    callable whose name contains 'export' or 'save'; `replace` when it has one
    containing 'import' or 'replace'. Crude, and crude is correct here: the
    alternative is a table somebody has to remember to update.
    """
    from . import preview as _preview
    out = {}
    panels = ((_preview.AUDIO, "audiopanel", "AudioPanel"),
              (_preview.IMAGE, "imagepanel", "ImagePanel"),
              (_preview.SCENE, "viewport", "Viewport"),
              (_preview.VIDEO, "videopanel", "VideoPanel"))
    for kind, module, cls_name in panels:
        if not _module_path(module):
            continue                # not installed: the same answer as before
        names = [m.lower() for m in declared_methods(module, cls_name)]
        verbs = {"view", "preview"}
        if any("export" in n or "save" in n for n in names):
            verbs.add("export")
        if any("import" in n or "replace" in n for n in names):
            verbs.add("replace")
        out[kind] = verbs
    return out


def export_evidence(_cache=[]):
    """`{ext: (quality, note)}` from the last export audit, or {}.

    Read from the file `tools.exportaudit --json` writes. **Absence means
    `UNPROVEN`, never `VALIDATED`** — a capability nobody has checked and a
    capability that passed are different claims, and defaulting to the
    flattering one is how a ledger becomes decoration.
    """
    if _cache:
        return _cache[0]
    out = {}
    from . import db
    try:
        path = os.path.join(db.repo_root(), "Reversing", "Documentation",
                            EVIDENCE_FILE)
    except RuntimeError:                    # no repository root
        _cache.append(out)
        return out
    # Narrow on purpose. A missing file is the normal state on a fresh
    # checkout; a malformed one is a defect and must not be swallowed into
    # "unproven", which is the H1 failure — a score that fails looks like a
    # number.
    if not os.path.isfile(path):
        _cache.append(out)
        return out
    with open(path, encoding="utf-8") as fh:
        rows = json.load(fh)
    seen = {}
    for row in rows:
        ext = (row.get("ext") or "").lower()
        seen.setdefault(ext, collections.Counter())[row.get("verdict")] += 1
    for ext, counts in seen.items():
        total = sum(counts.values())
        broken = counts.get("broken", 0)
        ok = counts.get("ok", 0)
        soft = counts.get("invisible", 0) + counts.get("points-only", 0)
        if broken:
            out[ext] = (FAILING, "%d of %d exports disagreed with Blender"
                                 % (broken, total))
        elif ok and not soft:
            out[ext] = (VALIDATED, "%d of %d imported into Blender with "
                                   "matching counts" % (ok, total))
        elif ok or soft:
            kinds = [k for k in ("invisible", "points-only") if counts.get(k)]
            out[ext] = (CAVEATED,
                        "%d of %d import correctly; %s"
                        % (ok + soft, total, " and ".join(
                            "%d are %s" % (counts[k], k) for k in kinds)))
    _cache.append(out)
    return out


def _evidence_for_codec(codec):
    """`(quality, note)` for one codec's export, from the audit's extensions.

    A codec claims several extensions; the weakest measured verdict across them
    wins, because a user who exports the one that fails is not consoled by the
    others. Same rule as `Ledger.weakest()` elsewhere in the project.
    """
    ev = export_evidence()
    if not ev:
        return UNPROVEN, "no export audit has been run"
    seen = [ev[e.lower()] for e in getattr(codec, "ext", ()) if e.lower() in ev]
    if not seen:
        return UNPROVEN, "the export audit did not cover this format"
    seen.sort(key=lambda row: _QUALITY_ORDER.get(row[0], 9))
    return seen[0]


def forget():
    """Drop cached evidence, so a re-run of the audit is picked up."""
    del export_evidence.__defaults__[0][:]
    del _app_verbs.__defaults__[0][:]


def _app_verbs(_cache=[]):
    """Verbs the Explorer window itself offers, as opposed to a preview panel.

    `rebuild`, `replace` and `edit` act on a whole asset, so they live on the
    application rather than in the pane that draws a texture. Introspected for
    the same reason panel exposure is: a table somebody has to remember to
    update is a table that flatters.
    """
    if _cache:
        return _cache[0]
    verbs = set()
    names = [m.lower() for m in declared_methods("explorer_gui", "Explorer")]
    for verb in ("rebuild", "replace", "edit"):
        if any(verb in n for n in names):
            verbs.add(verb)
    _cache.append(verbs)
    return verbs


def return_route_extensions(_cache=[]):
    """Extensions whose asset kind the Explorer can write back. `set`.

    **`_app_verbs` looks for a method whose name contains the verb, and the
    button is named for the user's intent.** *Apply edits...* implements
    `replace`; no method on `Explorer` or `Viewport` contains the string
    `replace`, so the ledger reported `replace: sdk only` for every codec in
    the registry — including, measured 2026-08-27, `.bgv`, on the same build
    where pressing that button writes an edited car. A ledger whose whole
    purpose is to find the capabilities nobody can reach had a row saying
    nobody could reach one a tester had just used.

    Derived from the two owners rather than declared: `tools.blendercap`
    states which asset kinds have a return route and `core.assetkind` states
    which extensions are the root of a kind. A route added to the first
    reaches this by existing.

    Empty on any failure, which is the safe direction: an under-claim is
    reported as a gap and shows up in `gaps()`; an over-claim is a lie.
    """
    if _cache:
        return _cache[0]
    out = set()
    try:
        from ..tools import blendercap
        from . import assetkind
        for kind in assetkind.kinds():
            if kind.id not in blendercap.RETURN_ROUTES:
                continue
            narrowed = blendercap.ROUTE_CONTAINERS.get(kind.id)
            out.update(e.lower() for e in (narrowed if narrowed else kind.root))
    except Exception:                                        # noqa: BLE001
        out = set()
    # **A route the SDK has is not a route the Explorer runs** (RC21
    # Candidate 2). `trackimport` writes an edited track back, and the
    # Explorer's *Apply edits* refuses every track bundle; this set fed the
    # `.psw` row "Apply edits writes it back" for two releases. The product
    # contract says which routes the Explorer applies.
    out = set(e for e in out if not contract_refusal(e))
    _cache.append(out)
    return out


def contract_refusal(ext):
    """Why the Explorer does not apply Blender edits to `ext`, or `""`.

    `core.productcap` is the one owner: a format whose capability record
    refuses the Explorer's `plan` or `apply` stage gets that record's
    sentence. A format with no record keeps the older answers here, because
    the contract never invents a refusal for a format nobody has scoped.
    """
    try:
        from . import productcap
    except Exception:                                        # noqa: BLE001
        return ""
    ext = str(ext or "").lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    kind = productcap.KIND_OF_EXTENSION.get(ext, "")
    if not kind:
        return ""
    for cap in productcap.registry():
        if kind not in cap.asset_kinds or cap.release_class !=                 productcap.SDK_ONLY:
            continue
        if productcap.REFUSED in (cap.state("plan"), cap.state("apply")):
            why = cap.why_refused
            return why if isinstance(why, str) and why else cap.label
    return ""


def _codec_contract_refusal(codec):
    ext = getattr(codec, "ext", ()) or ()
    ext = (ext,) if isinstance(ext, str) else tuple(ext)
    for e in ext:
        why = contract_refusal(e)
        if why:
            return why
    return ""


def member_route_extensions(_cache=[]):
    """Extensions a return route writes as a member of another asset. `set`.

    Derived from `tools.blendercap.ROUTE_MEMBERS`. Empty on failure, the safe
    direction, for the reason `return_route_extensions` gives.
    """
    if _cache:
        return _cache[0]
    try:
        from ..tools import blendercap
        out = set(e.lower() for exts in blendercap.ROUTE_MEMBERS.values()
                  for e in exts)
    except Exception:                                        # noqa: BLE001
        out = set()
    # The contract's answer, as in `return_route_extensions`: the members of
    # a route the Explorer does not apply are not edited from the Explorer
    # (RC21 I-11 claimed they were; RC21 Candidate 2 withdrew it).
    out = set(e for e in out if not contract_refusal(e))
    _cache.append(out)
    return out


def edit_route_extensions(_cache=[]):
    """Extensions a **public button** can edit the content of. `set`.

    Wider than `return_route_extensions()` on purpose, and the reason is the
    fourth instance of U-3's defect class. The bundle round trip is one way to
    edit a file; `tools.imagepanel.ImagePanel.import_edited` is another, and
    `.dic` — which has no bundle route — read `edit: sdk only, nothing offers
    editing` on a build with a button that repaints its rasters and writes the
    dictionary back.

    Derived from the owner again: `tools.textures.CONTAINERS` is the one place
    that says which containers hold a writable raster, and the panel is
    forbidden from restating it. A container added there reaches this by
    existing.

    Empty additions on failure, which is the safe direction: an under-claim
    shows up in `gaps()`, an over-claim is a lie.
    """
    if _cache:
        return _cache[0]
    out = set(return_route_extensions())
    try:
        from ..tools import textures
        out.update(e.lower() for e in textures.CONTAINERS)
    except Exception:                                        # noqa: BLE001
        pass
    _cache.append(out)
    return out


def _pane_offers(module, cls_name, verb, _cache={}):
    """Does one named pane declare a public command implementing `verb`?

    **Deliberately not folded into `_app_verbs`.** The first attempt at U-25
    added the Disc pane to that function, which made `"replace" in app` true
    for *every* codec — and `bgd`, whose write path is proven and which no
    button offers, immediately flipped from `sdk-only` to `exposed`. That is
    an over-claim, and `sdk-only` is the actionable state this whole module
    exists to produce, so widening a shared signal to fix one row silently
    deleted a real gap. A regression test caught it in the same run.

    Read from the class's **own** dictionary rather than `dir()`: these are
    `ttk.Frame` subclasses and Tk contributes hundreds of inherited names, so
    a substring match over `dir()` would answer yes for every pane and turn a
    measurement into a rubber stamp.
    """
    key = (module, cls_name, verb)
    if key in _cache:
        return _cache[key]
    # `inherited=False` is `vars(cls)`, which is what this function has always
    # read and for the reason two paragraphs up.
    found = any(verb in m.lower()
                for m in declared_methods(module, cls_name, inherited=False))
    _cache[key] = found
    return found


def container_replacement_extensions(_cache=[]):
    """Extensions a **public button** can write a file back *into*. `set`.

    The sixth instance of one defect. `core/verbs.py` derived `replace` from
    the codec's own `build()` and payload operations, so a container whose
    replacement is implemented **somewhere else** could only ever read
    `blocked` — and `iso9660` is exactly that: `model.discedit` owns
    `measure`/`plan`/`replace`, the Disc pane's *Replace in disc image...*
    drives it, and the master patcher has 774 MATCH recorded against the
    result. The ledger said the SDK could not write a file into a disc image
    while shipping a certified button that does (L-14 / U-25).

    Derived from `discedit.SUPPORTED_CONTAINER`, never restated: a second
    writable container turns this green by being declared at its owner, the
    same contract `PAYLOAD_OPERATIONS` and `edit_route_extensions` already use.
    The container name is matched against the codec *names* in the registry,
    because a container and a codec are the same vocabulary here — `iso9660`
    is both — and falling back to nothing is correct if that ever stops being
    true, since an empty route set restores the old, honest `blocked`.
    """
    if _cache:
        return _cache[0]
    out = set()
    try:
        from ..model import discedit
        from ..codecs import base as _base
        want = str(discedit.SUPPORTED_CONTAINER).lower()
        for codec in _base.registry():
            if str(getattr(codec, "name", "")).lower() != want:
                continue
            ext = getattr(codec, "ext", ()) or ()
            ext = (ext,) if isinstance(ext, str) else tuple(ext)
            out.update(str(e).lower() for e in ext)
    except Exception:                                        # noqa: BLE001
        pass
    _cache.append(out)
    return out


def _extension_in(codec, routes):
    """Is any of this codec's extensions in `routes`?

    `Codec.ext` is a **tuple** — `('.psw', '.p2w', '.p1w')` — and reading it
    as a string is how the first version of `_writes_back` answered False for
    every codec in the registry. One reader, so the mistake has one place to
    be made.
    """
    ext = getattr(codec, "ext", ()) or ()
    ext = (ext,) if isinstance(ext, str) else tuple(ext)
    return any(str(e).lower() in routes for e in ext)


def _writes_back(codec):
    """Does a button in the Explorer write this codec's files back?

    `Codec.ext` is a **tuple** — `('.psw', '.p2w', '.p1w')` — and reading it
    as a string is how the first version of this answered False for every
    codec in the registry while looking like it worked.
    """
    routes = return_route_extensions()
    if not routes:
        return False
    declared = getattr(codec, "ext", ()) or ()
    if isinstance(declared, str):
        declared = (declared,)
    for ext in declared:
        ext = str(ext).lower()
        if not ext.startswith("."):
            ext = "." + ext
        if ext in routes:
            return True
    return False


def _codec_kinds(codec):
    """Which preview kinds this codec can emit, without running it.

    A codec that overrides `previews()` can emit something; which kinds it
    emits depends on the file, so this reports the codec's *declared* subsystem
    reach rather than pretending to know per-file. Over-reporting here is the
    safe direction: it makes `SDK_ONLY` more likely, not less.

    **The geometry half is asked of the registry, and it used to be a list.**
    `SCENE` was `("bgd", "pss", "psw", "rcx")`, written when those were the
    four — and `codecs.sgd` grew `scene()` in the Generation 0 semantic sprint
    and nothing told this table, so a Burnout 1 `.sgd` reported *"this format
    has nothing to show"* and *"nothing to export"* while the Explorer drew its
    node cloud. `model.scenesource` exists for exactly this question and its
    own docstring names this module as one of the callers that should ask it;
    this is that call. A codec that gains `scene()` now becomes visible here by
    existing.

    **`VIDEO` is derived too, as of 2026-08-19, and it had never been asked
    at all.** There was no video row here in any form, so `.m2v` reported
    *"this format has nothing to show"* and *"nothing to export"* for the
    seventeen days its panel had been exporting elementary streams — and
    three more containers would have landed into the same silence. A codec
    that declares `video_contract()` is a video container by its own
    statement, which is the registry answering rather than a fourth list.

    `IMAGE` and `AUDIO` stay declared, because no registry query answers them:
    `previews()` decides per file and nothing on `Codec` states the kinds in
    advance. They are the next thing to derive, not a decision to leave them.
    """
    from ..codecs import base as _base
    from ..model import scenesource as _scenesource
    from . import preview as _preview
    kinds = set()
    # **VIDEO is decided before the `previews()` gate, and that is the third
    # time this predicate has been the wrong question.** The Video tab opens
    # on `previews[VIDEO] or asset.video_streams` — either one — so a codec
    # that declares a video contract and a stream reader and no `previews()`
    # is fully served by the product and reported `n/a` here. Measured when
    # `codecs.mvi` landed: it was the only such codec, and the ledger said
    # *"this format has nothing to show"* and *"nothing to export"* about a
    # format whose frames the panel lists and exports. The `previews()` gate
    # is right for SCENE, IMAGE and AUDIO, which have no other surface.
    if getattr(codec, "video_contract", None) is not None and (
            type(codec).video_streams is not _base.Codec.video_streams):
        kinds.add(_preview.VIDEO)
    if type(codec).previews is _base.Codec.previews:
        return kinds
    name = codec.name
    if name in set(c.name for c in _scenesource.scene_codecs()):
        kinds.add(_preview.SCENE)
    if name in ("texdict", "png", "pss"):
        kinds.add(_preview.IMAGE)
    # `rwaudiobank` joined this on 2026-08-31 with the codec's own
    # `previews()`. A hand-kept list beside an overridable method is two
    # owners for one fact, and it went stale the moment the second codec
    # gained audio — so the ledger said the Audio tab was unreachable for
    # every `.HWD`/`.LWD` in the game, which it was.
    if name in ("rwstream", "rwaudiobank"):
        kinds.add(_preview.AUDIO)
    return kinds


def for_codec(codec, panel_verbs=None, model=None, locator=None):
    """`[Verdict]` for one codec. Every entry is measured or explained."""
    from . import preview as _preview
    panel_verbs = _panel_verbs() if panel_verbs is None else panel_verbs
    kinds = _codec_kinds(codec)
    reachable = set()
    for k in kinds:
        reachable |= panel_verbs.get(k, set())

    out = []

    # -- view / preview / visualize
    if kinds:
        state = EXPOSED if reachable & {"view"} else SDK_ONLY
        out.append(Verdict("view", state,
                           "emits %s" % ", ".join(sorted(kinds))))
        out.append(Verdict("visualize", state,
                           "a panel renders %s" % ", ".join(sorted(kinds))))
    else:
        out.append(Verdict("view", NA, "this format has nothing to show"))
        out.append(Verdict("visualize", NA, "no visual payload"))

    # -- export: the verb the audit found missing most often
    if not kinds:
        out.append(Verdict("export", NA, "nothing to export", NA))
    elif "export" in reachable:
        # Quality comes from the export audit, not from the button existing.
        quality, note = _evidence_for_codec(codec)
        out.append(Verdict("export", EXPOSED,
                           "the panel has an export action", quality, note))
    else:
        why = ("the SDK produces %s but no panel for it offers export"
               % ", ".join(sorted(kinds)))
        if _preview.SCENE in kinds:
            why += "; `model.export.write_obj` exists and is proven exact"
        out.append(Verdict("export", SDK_ONLY, why))

    # -- rebuild / replace
    if getattr(codec, "round_trip_proven", False):
        app = _app_verbs()
        # `rebuild` is the one verb with pre-existing measured evidence:
        # `round_trip_proven` is set only after `validate.corpus` parsed,
        # rebuilt and byte-compared every matching asset in the retail corpus.
        # That is a measurement over shipping data, not a self-report, so
        # calling it "unproven" would under-claim as badly as calling an
        # unchecked export "validated" over-claims.
        out.append(Verdict("rebuild", EXPOSED if "rebuild" in app else SDK_ONLY,
                           "the Explorer rebuilds the open asset and reports "
                           "whether it is byte-exact" if "rebuild" in app
                           else "build() is authorised; no UI invokes it",
                           VALIDATED,
                           # **Name the harness that actually ran.**
                           # `validate.corpus` is scoped to `CORPUS_TITLE =
                           # "Burnout 2"`, so it can never see a Generation 0
                           # format — and a row claiming it for `.sgd` would
                           # send somebody to a harness that reports nothing.
                           # The evidence is the codec's, not this module's.
                           _ROUND_TRIP_EVIDENCE.get(
                               codec.name,
                               "byte-exact on every matching retail asset "
                               "(validate.corpus)")))
        exposed = "replace" in app or _writes_back(codec)
        out.append(Verdict("replace", EXPOSED if exposed else SDK_ONLY,
                           "the Explorer's Apply edits... writes an edited "
                           "bundle back into this format"
                           if exposed else
                           "the write path is proven byte-exact, so replacing "
                           "a payload is reachable work, not research"))
    elif _writes_some_variants(codec):
        # **A variant-scoped writer is not a refused one.** `round_trip_proven`
        # is a claim about the *codec*, and `codecs.bgv` writes one of the six
        # versions it reads — 0x1F, 413 of 413 byte-exact — so the flag is
        # correctly False and *"build() is refused"* is nonetheless a false
        # sentence about that codec. `CAVEATED` is the state that exists for
        # exactly this: it works, and the user must be told something.
        why = ("build() emits some variants of this format and not others; the "
               "codec's capability() answers per file, and round_trip_proven "
               "stays false because it grades the codec rather than the file")
        # **This branch forgot to ask whether anything exposes the verb**, and
        # both branches around it ask. Measured 2026-08-27: `.bgv` reported
        # `rebuild: sdk only` and `replace: sdk only` in the Supported formats
        # window on the same build whose *Rebuild & verify...* button rebuilds
        # a car and whose *Apply edits...* button writes one back. A ledger
        # whose whole purpose is to find the capabilities nobody can reach had
        # two rows saying nobody could reach two a user had just used.
        app = _app_verbs()
        scope = ("the versions of this format the codec's capability() "
                 "accepts, not every version it reads")
        out.append(verdict("rebuild", EXPOSED if "rebuild" in app else SDK_ONLY,
                           why, CAVEATED, "", scope))
        out.append(verdict("replace",
                           EXPOSED if ("replace" in app or _writes_back(codec))
                           else SDK_ONLY,
                           why, CAVEATED, "", scope))
    elif replaces_a_payload(codec):
        # **A payload writer is not a `build()`.** `rebuild` asks whether the
        # file can be re-emitted from the model and the answer here is still
        # no; `replace` asks whether one payload can be substituted, and
        # `codecs.xmvaudio` does exactly that — proven over the corpus, with
        # every other byte copied. Reading `replace` off `round_trip_proven`
        # alone said *"build() is refused"* about a codec a user can edit
        # through, which is the flattering direction to be wrong in and the
        # one `enabled implies appliable` exists to catch.
        out.append(Verdict(
            "rebuild", BLOCKED,
            "build() is refused until the round trip is proven on fixtures; "
            "the payload writer below does not change that"))
        out.append(verdict(
            "replace", EXPOSED if "replace" in reachable else SDK_ONLY,
            "one payload can be substituted in place -- the codec declares "
            "the operation and a panel offers it" if "replace" in reachable
            else "one payload can be substituted in place and nothing offers "
                 "it",
            CAVEATED,
            "the codec's payload-replacement operation, not the whole file",
            # **The restriction is the codec's sentence, not a pointer to
            # it.** This slot used to read *"See the codec's own contract for
            # what it accepts"*, which tells a reader a rule exists and not
            # what it says — and the whole reason `CAVEATED` is set here is
            # that *"a user must be told something"*. Telling them requires
            # having the something.
            payload_scope(codec)))
    elif _extension_in(codec, container_replacement_extensions()):
        # **The operation is real and it is not this codec's.** `rebuild` is
        # still blocked — nothing re-emits a disc image from a model — but
        # `replace` asks whether a file inside this container can be
        # substituted, and `model.discedit` does exactly that, through a
        # button the Disc pane ships. Answering from `build()` alone reported
        # `blocked` about a certified capability, which is the flattering
        # direction and the one `enabled implies appliable` exists to catch.
        out.append(Verdict(
            "rebuild", BLOCKED,
            "build() is refused until the round trip is proven on fixtures; "
            "the container writer below does not change that"))
        # The **pane that carries the command**, not the window and not a
        # preview kind: `iso9660` emits no preview kind at all, and folding
        # this into `_app_verbs` over-claimed for every other codec. Two
        # independent conditions have to hold before this reads `exposed` --
        # `model.discedit` declares the container writable, and the Disc pane
        # declares a public command — so neither a writer with no button nor
        # a button with no writer can produce a green row.
        offered = _pane_offers("discpanel", "DiscPanel", "replace")
        out.append(verdict(
            "replace",
            EXPOSED if offered else SDK_ONLY,
            "one file inside the image can be replaced -- *Replace in disc "
            "image...* in the Disc pane drives model.discedit"
            if offered else
            "one file inside the image can be replaced and nothing offers it",
            CAVEATED,
            "one file inside an ISO 9660 image, written to a new image -- "
            "never the whole container, and never the source in place",
            "the replacement is placed in the image's own free space and both "
            "filesystems are updated; a size or structure the writer cannot "
            "express is refused before anything is written"))
    else:
        why = ("build() is refused until the round trip is proven on fixtures "
               "-- this is the codec behaving correctly, not a defect")
        out.append(Verdict("rebuild", BLOCKED, why))
        out.append(Verdict("replace", BLOCKED, why))

    # -- validate
    from ..codecs import base as _base
    has_validate = type(codec).validate is not _base.Codec.validate
    out.append(Verdict("validate", EXPOSED if has_validate else NA,
                       "the Validation pane shows it" if has_validate
                       else "no invariants declared"))

    # -- edit: per-format, because it depends on this codec's write path
    #
    # **This branch was the third of the same defect, and the U-4 fix walked
    # past it.** `rebuild` and `replace` were corrected on 2026-08-27 to ask
    # `_app_verbs()` and `_writes_back()` before saying nobody can reach a
    # write path. `edit` was left asserting *"nothing offers editing"* from a
    # constant — on a build whose whole headline capability is *export a car
    # to Blender, edit it, and apply the edits back*. A ledger that exists to
    # find unreachable capabilities said `.bgv edit: sdk only` about the one
    # workflow the release is named for.
    #
    # A public return route is what makes editing reachable: the Explorer
    # writes a bundle, an editor changes it, and *Apply edits* writes the
    # file back. `return_route_extensions()` already knows which formats have
    # one, because `replace` needed the same fact an hour earlier.
    # **Name the route, not just the answer.** `texdict` has no bundle route
    # and is edited through the Image pane; saying "export to a bundle" about
    # it would be a true verdict with a false reason, which is the same
    # failure as a false verdict for a reader following the sentence.
    if _extension_in(codec, return_route_extensions()):
        editable = True
        offers = "export to a bundle, edit it, and *Apply edits* writes it back"
        route = ("what the round trip through a bundle can carry -- the "
                 "read-only markers do not go back")
        if getattr(codec, "name", "") == "rcx":
            # RC21: a Burnout 2 PS2 car's reshaped meshes do go back
            # (`tools.rcxreturn`); topology, materials, placements and the
            # hull do not, and Xbox and GameCube cars are refused per file.
            route = ("the reshaped render meshes of a Burnout 2 PS2 car, at "
                     "fixed topology (experimental) -- materials, placements, "
                     "the hull and the markers do not go back")
    elif _extension_in(codec, member_route_extensions()):
        editable = True
        offers = ("open the track it belongs to, export that to a bundle, "
                  "edit it, and *Apply edits* writes this file back with it")
        route = ("the records the track's bundle carries for this file -- "
                 "not this file opened on its own")
    elif _extension_in(codec, edit_route_extensions()):
        editable = True
        offers = ("the Image pane exports the rasters as PNGs and *Import "
                  "edited...* writes them back into a copy of the asset")
        route = ("the palettised rasters this container holds, at their own "
                 "size -- never the file's other payloads")
    else:
        editable = False
        offers = ""
        route = ""
    # A codec-wide ledger cannot promote every track world: the Explorer's
    # combined writer is scoped to an extracted Burnout 2 PS2 folder. The
    # selected PSW or one of its companions can ask the product contract about
    # the actual one-player source. Keep other-build answers unchanged.
    scoped_track = False
    if locator and getattr(codec, "name", "") in ("psw", "pss", "bgd"):
        from . import productcap, trackasset
        extension = os.path.splitext(locator)[1].lower()
        source = (locator if extension == ".psw" else
                  trackasset._streamed_beside(locator) if extension == ".p2w"
                  else trackasset.classify(locator).companion)
        if source and os.path.splitext(source)[1].lower() == ".psw":
            scoped = productcap.answer(source, productcap.AUTHOR)
            scoped_track = (scoped.available and
                            scoped.capability == "b2.track.folder.author")
        if scoped_track:
            editable = True
            offers = ("Author this track in Blender, Apply edits, then Write "
                      "the edited track to a separate folder")
            route = ("Burnout 2 PS2 extracted track files; the combined "
                     "return writes BGD, PSW, PSS and P2W as applicable; "
                     "disc installation is separate and experimental")
            out = [verdict("replace", EXPOSED,
                           "Apply edits previews a combined track return; "
                           "Write the edited track emits the changed BGD, "
                           "PSW, PSS and P2W files to a separate folder",
                           CAVEATED, route) if v.verb == "replace" else v
                   for v in out]
    # **The SDK's route, named, when the Explorer does not run it** (RC21
    # Candidate 2). "Nothing offers editing" was as false about a track as
    # "Apply edits writes it back": Blender edits it and `trackimport` writes
    # it, from a command line.
    sdk_route = "" if editable else _codec_contract_refusal(codec)
    if getattr(codec, "round_trip_proven", False):
        out.append(verdict(
            "edit", EXPOSED if editable else SDK_ONLY,
            offers if editable
            else (sdk_route or "the write path is proven; nothing offers "
                               "editing"),
            CAVEATED if editable else UNPROVEN, "",
            route if editable else ""))
    elif _writes_some_variants(codec):
        out.append(verdict(
            "edit", EXPOSED if editable else SDK_ONLY,
            (offers + "; the codec's capability() says which versions "
             "accept a write") if editable else
            "some variants of this format have a proven write path and others "
            "do not; the codec's capability() says which, per file",
            CAVEATED, "",
            route if editable else ""))
    elif replaces_a_payload(codec):
        out.append(verdict(
            "edit", EXPOSED if editable else SDK_ONLY,
            offers if editable else
            "one payload has a proven substituting write path; editing the "
            "rest of the file does not",
            CAVEATED, "",
            payload_scope(codec) if editable else ""))
    else:
        out.append(Verdict("edit", BLOCKED,
                           "editing needs a proven write path"))
    return _scope_model_verdicts(codec, model, out)


def replaces_a_payload(codec):
    """Does this codec declare a substituting write of one payload?

    **Public because a second module asks.** `model.ladder` needs the same
    fact to stop saying *"an edit cannot be expressed and written back"* about
    a format one can be written into, and a fact with two owners is the defect
    this whole package exists to prevent.

    **Derived, never listed.** A codec joins by declaring the operation --
    today that is `audio_replacement()`, the route `tools.videoedit` finds by
    `getattr` — so a second container with an equal-length payload writer
    turns this ledger's `replace` row green by existing, exactly as
    `video_contract` already does for the read side. A hardcoded tuple of
    codec names here would be the fourth stale list this module has shipped.
    """
    return any(getattr(codec, name, None) is not None
               for name in PAYLOAD_OPERATIONS)


#: The optional codec methods that mean *"one payload of this file can be
#: substituted"*. Closed, so it can be enumerated and reported as incomplete,
#: and open to extension in the only way that matters: adding a row here is
#: what admits a new kind of substitution, and a codec is admitted by
#: declaring one of them.
PAYLOAD_OPERATIONS = ("audio_replacement",)


def _writes_some_variants(codec):
    """Does this codec write *some* of what it reads, without claiming all?

    Two signals, and both are needed. A `build()` override says a writer
    exists; a `capability()` in the codec's own module says the answer is
    **per file** rather than per codec. A codec with a writer and no capability
    is not this case — it either proved the round trip and set the flag, or it
    has not, and the existing two states cover both.
    """
    import sys as _sys
    from ..codecs import base as _base
    if type(codec).build is _base.Codec.build:
        return False
    module = _sys.modules.get(type(codec).__module__)
    return getattr(module, "capability", None) is not None


#: Verbs that belong to the **tool**, not to any one format. Reported once.
#:
#: The first version of this emitted `search` and `compare` inside
#: `for_codec()`, which turned two project-level gaps into twenty-two rows and
#: made the ledger's own summary wrong — the exact "a count that does not
#: discriminate" defect `HEURISTIC_REGISTER.md` exists to catch, committed
#: while building the instrument meant to catch it.
def project_verbs():
    """Measured the same way the per-codec rows are: by looking at the panel.

    These were hardcoded `SDK_ONLY` when there was no corpus pane to inspect,
    which was honest then and would have been a lie the moment one landed --
    and a hand-maintained ledger is always wrong in the flattering direction.
    """
    panel = None
    try:
        from ..tools.corpuspanel import CorpusPanel
        panel = [m.lower() for m in dir(CorpusPanel)
                 if not m.startswith("_")
                 and callable(getattr(CorpusPanel, m, None))]
    except Exception:                                        # noqa: BLE001
        panel = []

    def state(name, gap_why, done_why):
        return (Verdict(name, EXPOSED, done_why) if name in panel
                else Verdict(name, SDK_ONLY, gap_why))

    return [
        state("search",
              "the corpus is indexed by content and no UI searches it",
              "the Corpus pane searches every build by filename"),
        state("compare",
              "cross-build comparison has been written as a throwaway script "
              "at least five times; no pane does it",
              "the Corpus pane diffs two builds, pairing files across "
              "differing layouts"),
        Verdict("patch", BLOCKED,
                "patch generation needs a diff of two rebuilt payloads, so it "
                "waits on replace"),
    ]


def ledger():
    """`{codec name: [Verdict]}` over every registered codec."""
    from ..codecs import base as _base
    from .. import codecs as _c                              # noqa: F401
    panel_verbs = _panel_verbs()
    out = {}
    for cls in _base._REGISTRY:
        codec = cls() if isinstance(cls, type) else cls
        out[codec.name] = for_codec(codec, panel_verbs)
    return out


def gaps(led=None):
    """Only the actionable rows: what the SDK can do and no user can reach.

    Format verbs only, and the name says so. `subsystem_gaps()` is the other
    half; `all_gaps()` is both, and is what a report should print.
    """
    led = ledger() if led is None else led
    out = [("(project)", v) for v in project_verbs() if v.state == SDK_ONLY]
    for name, verdicts in sorted(led.items()):
        for v in verdicts:
            if v.state == SDK_ONLY:
                out.append((name, v))
    return out


def all_gaps(led=None):
    """`(verb_gaps, subsystem_gaps)` — everything no user can reach.

    Two lists rather than one concatenation, because they are different shapes
    and different work: a verb gap is a button, a subsystem gap is a page.
    Flattening them would produce a count that does not discriminate, which is
    the defect `project_verbs()` was split out to avoid.
    """
    return gaps(led), subsystem_gaps()


# ------------------------------------------------------- the subsystem axis --
#
# **Why this exists, and why it is not a second module.** Until 2026-08-07 this
# ledger iterated `codecs.base._REGISTRY` and nothing else, so every row it
# could produce was a `(codec, verb)` pair. A subsystem with no codec --
# `model.ladder`, `model.parity`, `model.maturity`, `core.symbols` — could not
# appear *at all*, not even as `SDK_ONLY`, which is the one state here that
# exists to be actionable. The stabilization audit measured 21 such modules
# and none was reportable by the instrument built to report them.
#
# That is `ownership-needs-a-denominator` and `a-metric-must-report-ignorance`
# firing on the module written to enforce them, so the repair belongs here
# rather than in a new file: a second module would give "what can a user reach?"
# two owners, which is the defect `tools/sdkaudit.py` exists to catch.

#: A module that is correctly not a user surface, and **why**.
#:
#: Modeled on `core.ecology`, which holds 30 formats out of the concept map and
#: makes every one carry a reason — *"marking them foreign is the point"*. A
#: bare exclusion list is indistinguishable from a gap somebody gave up on, so
#: `subsystems()` refuses an entry here without a reason and a test asserts it.
#:
#: **The bar is high on purpose.** *"An audit is not a user surface"* is a real
#: reason; *"nobody has got to it"* is not, and belongs in `SDK_ONLY` where it
#: will be counted.
#: `core.reachability` was listed here on the reasoning that *"it measures the
#: surfaces, so consuming itself would be circular"* — and the test below
#: rejected it on its first run, correctly: this module imports it, panels
#: import this module, so it **is** reached and the exemption was a claim about
#: intent rather than about the code. It is `EXPOSED` and the Capability page
#: is what a user reaches it through. *An exemption that disagrees with the
#: measurement is the measurement's finding, not its bug.*
NOT_A_SURFACE = {
    "srcsdk.knowledge.cli":
        "a command line is a surface of its own, not a panel",
    "srcsdk.model.debt":
        "the SDK's own tech-debt register -- addressed to maintainers, and "
        "`tools/sdkreport.py` already generates it",
    "srcsdk.model.propagation":
        "it classifies how a discovery travels between generations; its "
        "consumer is a person planning research, not a user opening a file",
}

#: `subject` the module, `owner` who owns the fact, `question` what it answers,
#: `state` the same vocabulary as a verb, `consumers` the surfaces that reach
#: it. No new adjective: `SDK_ONLY` here means exactly what it means above.
Capability = collections.namedtuple(
    "Capability", "subject owner question state consumers why")


def _docsummary(module):
    """A module's own one-line answer to *"what does this know?"*.

    **Read with `ast`, never by importing.** Importing `model.ladder` to ask
    what it does would make this ledger fail differently depending on whether a
    GUI toolkit is installed, and the whole point is that it works headless.
    It also means the description has exactly one owner — the module docstring
    -- instead of a table here that drifts from it.
    """
    import ast
    import io
    from . import reachability
    cached = reachability.graph()
    if not cached:
        return ""
    _g, mods = cached
    entry = mods.get(module)
    if entry is None:
        return ""
    try:
        with io.open(entry[0], encoding="utf-8", errors="replace") as fh:
            doc = ast.get_docstring(ast.parse(fh.read())) or ""
    except (OSError, SyntaxError):
        return ""
    for line in doc.split("\n"):
        line = line.strip()
        if not line:
            continue
        # The house style is `srcsdk.x.y -- what it does`.
        if "--" in line:
            line = line.split("--", 1)[1].strip()
        return line
    return ""


def subsystems():
    """`[Capability]` — every SDK subsystem, and whether a user can reach it.

    The rows `ledger()` structurally cannot hold. Everything is derived: the
    population and the consumers from `core.reachability`'s import walk, the
    description from the module's own docstring. Nothing here is authored
    except the `NOT_A_SURFACE` reasons.
    """
    from . import reachability
    out = []
    for module in reachability.population():
        cons = reachability.consumers(module)
        if cons:
            state, why = EXPOSED, "reached by " + ", ".join(
                c.rsplit(".", 1)[-1] for c in sorted(cons))
        elif module in NOT_A_SURFACE:
            state, why = NA, NOT_A_SURFACE[module]
        else:
            state, why = SDK_ONLY, "no user surface imports it"
        out.append(Capability(module.rsplit(".", 1)[-1], module,
                              _docsummary(module), state, tuple(sorted(cons)),
                              why))
    out.sort(key=lambda c: (_ORDER[c.state], c.owner))
    return out


def subsystem_gaps():
    """Only the subsystems no user can reach — the actionable rows."""
    return [c for c in subsystems() if c.state == SDK_ONLY]


def summary(led=None, include_subsystems=True):
    """`{state: count}` over every (codec, verb) pair, project verb **and
    subsystem**.

    **The denominator changed on 2026-08-07 and the old number was the bug.**
    This used to count format verbs only and its ratio was quoted throughout
    the documentation as *SDK* reachability; 21 modules could not be counted
    either way. `include_subsystems=False` reproduces the old figure, and
    exists so a historical document can be checked against what it meant --
    not so a caller can keep quoting it.
    """
    led = ledger() if led is None else led
    c = collections.Counter()
    for verdicts in led.values():
        for v in verdicts:
            c[v.state] += 1
    for v in project_verbs():
        c[v.state] += 1
    if include_subsystems:
        for s in subsystems():
            c[s.state] += 1
    return dict(c)


def trust(led=None):
    """`(validated, exposed)` — of what a user can reach, how much is proven?

    The companion to reach, and the number this project was missing. Reach can
    be raised by adding a button; this cannot. A verb only counts as validated
    when a witness outside the SDK confirmed the output.
    """
    led = ledger() if led is None else led
    exposed = validated = 0
    for verdicts in led.values():
        for v in verdicts:
            if v.state != EXPOSED:
                continue
            exposed += 1
            if v.quality == VALIDATED:
                validated += 1
    return validated, exposed


def quality_summary(led=None):
    """`{quality: count}` over exposed verbs only."""
    led = ledger() if led is None else led
    c = collections.Counter()
    for verdicts in led.values():
        for v in verdicts:
            if v.state == EXPOSED:
                c[v.quality] += 1
    return dict(c)


def format_report(led=None):
    led = ledger() if led is None else led
    lines = ["CAPABILITY LEDGER  --  what a user can do, not what the SDK knows",
             "=" * 78]
    s = summary(led)
    e, o = s.get(EXPOSED, 0), s.get(SDK_ONLY, 0)
    lines.append("exposed %-4d   sdk-only %-4d   blocked %-4d   n/a %d"
                 % (e, o, s.get(BLOCKED, 0), s.get(NA, 0)))
    if e + o:
        lines.append("REACH  %d/%d = %.0f%%   of what the SDK can do, this "
                     "much is reachable" % (e, e + o, 100.0 * e / (e + o)))
    val, exp = trust(led)
    if exp:
        lines.append("TRUST  %d/%d = %.0f%%   of what is reachable, this much "
                     "has been checked by something outside the SDK"
                     % (val, exp, 100.0 * val / exp))
    q = quality_summary(led)
    if q:
        lines.append("       " + "   ".join(
            "%s %d" % (k, q[k]) for k in sorted(q, key=lambda k:
                                                _QUALITY_ORDER.get(k, 9))))
    lines.append("")
    # **The first column was headed `scope` and holds a format name.** That
    # was harmless until a verdict grew a real `scope` — a restriction on the
    # answer — and one word cannot head a column of codec names and also mean
    # the thing marked `*` below it. The column is what it always held.
    lines.append("%-10s %-11s %-9s %-10s %s"
                 % ("format", "verb", "state", "quality", "why"))
    lines.append("-" * 78)
    restricted = []
    for v in sorted(project_verbs(), key=lambda v: (_ORDER[v.state], v.verb)):
        lines.append("%-10s %-11s %-9s %-10s %s"
                     % ("(project)", v.verb, v.state,
                        "" if v.state != EXPOSED else v.quality, v.why[:44]))
    lines.append("-" * 78)
    for name, verdicts in sorted(led.items()):
        for v in sorted(verdicts, key=lambda v: (_ORDER[v.state], v.verb)):
            if v.state == NA:
                continue
            # A restricted yes is marked where the state is read, not only
            # where the note is. Same rule `core.videocontract.format_table`
            # applies to the six-verb matrix, and for the same reason: a
            # reader scanning a column meets one word.
            state = v.state + ("*" if v.scope else "")
            if v.scope:
                restricted.append((name, v.verb, v.scope))
            lines.append("%-10s %-11s %-9s %-10s %s"
                         % (name, v.verb, state,
                            "" if v.state != EXPOSED else v.quality,
                            (v.evidence or v.why)[:44]))
    if restricted:
        lines.append("")
        lines.append("* a yes, restricted to what follows -- read the row as "
                     "this and no wider:")
        for name, verb, scope in restricted:
            lines.append("    %s %s: %s" % (name, verb, scope))
    subs = subsystems()
    if subs:
        lines.append("")
        lines.append("SUBSYSTEMS  --  what the project knows, and who shows it")
        lines.append("-" * 78)
        lines.append("%-9s %-22s %s" % ("state", "owner", "consumers / why"))
        lines.append("-" * 78)
        for c in subs:
            lines.append("%-9s %-22s %s" % (c.state, c.subject, c.why[:44]))
    if not export_evidence():
        lines.append("")
        lines.append("No export audit has been run, so every export reads "
                     "'unproven'.")
        lines.append("Run: python -m srcsdk.tools.exportaudit --all --json "
                     "Reversing/Documentation/export_validation.json")
    return "\n".join(lines)


def main(argv=None):
    """`python -m srcsdk.core.verbs` — the ledger, or just the gaps."""
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--gaps", action="store_true",
                    help="only what the SDK can do and no user can reach")
    ap.add_argument("--subsystems", action="store_true",
                    help="the subsystem half of the ledger only")
    a = ap.parse_args(argv)
    if a.gaps:
        verb_gaps, sub_gaps = all_gaps()
        for scope, v in verb_gaps:
            print("%-14s %-10s %s" % (scope, v.verb, v.why))
        for c in sub_gaps:
            print("%-14s %-10s %s" % (c.subject, "(no page)",
                                      c.question or c.why))
    elif a.subsystems:
        for c in subsystems():
            print("%-9s %-22s %s" % (c.state, c.subject,
                                     c.question or c.why))
    else:
        print(format_report())
    return 0



def _scope_model_verdicts(codec, model, rows):
    from ..codecs.base import authoring_refusal
    scope = getattr(codec, 'writer_scope', '') or ''
    out = []
    for row in rows:
        if row.verb in ('rebuild', 'replace', 'edit', 'export'):
            why = authoring_refusal(codec, model, row.verb) if model is not None else ''
            if why:
                row = Verdict(row.verb, BLOCKED, why, CAVEATED)
            elif scope and model is None and row.state in NARROWABLE:
                # **Qualify the reason; do not replace it** (RC21). Replacing
                # it dropped the route a person uses -- the `.psw` edit row
                # stopped saying "bundle" -- and `test_verbs` caught it.
                said = (row.why or "").rstrip(". ")
                row = verdict(row.verb, row.state,
                              "%s. %s" % (said, scope) if said else scope,
                              CAVEATED, row.evidence, scope)
        out.append(row)
    return out


if __name__ == "__main__":
    raise SystemExit(main())

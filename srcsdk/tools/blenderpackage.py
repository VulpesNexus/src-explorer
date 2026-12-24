"""
srcsdk.tools.blenderpackage — build the installable Blender addon.

    python -m srcsdk.tools.blenderpackage            # build if stale
    python -m srcsdk.tools.blenderpackage --force    # always rebuild
    python -m srcsdk.tools.blenderpackage --check    # is it stale? exit 1 if so

**A user should never have to ask for a fresh package.** The addon is real
source in `srcsdk/blender/`, and until now the only way to get it into Blender
was to let the Explorer's "Open in Blender" copy it in. That works for somebody
running the Explorer from this checkout and does nothing for anybody who just
wants to install an addon the normal way — Preferences > Add-ons > Install,
pick a zip.

So there is a zip, it is built from the source rather than maintained beside
it, and **staleness is a measurement, not a habit**: `is_stale()` hashes the
addon's files and compares that with the hash recorded inside the last zip.
Nothing has to remember to rebuild.

Why the version comes out of `bl_info`
--------------------------------------
Blender reads the addon's version from `bl_info["version"]` and that is the
number a user sees in Preferences. Any second place recording it — a filename,
a constant here, a line in a README — is a copy that will disagree, so this
module *parses* `bl_info` out of the addon source rather than importing it
(importing needs `bpy`, which exists only inside Blender).

Why the zip also carries `blender_manifest.toml`
------------------------------------------------
**Measured 2026-08-03 against Blender 5.2, on the released zip.** From 4.2
onward the *Install from Disk...* button is not the legacy
`preferences.addon_install`; it is `extensions.package_install_files`. That
operator classifies a zip with no `blender_manifest.toml` as a legacy add-on
(`bl_pkg.cli.blender_ext.pkg_is_legacy_addon`), installs it through the legacy
path — and then returns **`{'CANCELLED'}`**, because its own extension list
came out empty (`bl_extension_ops.py`, `if not pkg_files: return None`).

The legacy path *copies files*; it does not enable anything that was not
enabled already. So on a profile where the add-on's folder already existed and
was not enabled — which is every machine `tools.blender_launch` has ever
copied the checkout onto — installing the zip put the files in place, enabled
nothing, reported `CANCELLED`, and left `File > Import` exactly as it was. The
tester follows the instructions, the package is intact, and nothing happens.

**Do not read the `CANCELLED` as the cause.** On a clean profile the same zip
comes out working, which is why this survived testing: the failure needs a
profile that has seen the add-on before. What the manifest changes is the
classification — Blender installs it as an extension, into an extension
repository, and *enables it as part of installing it*.

That is the whole defect: **the package was never wrong about what it
contained, it was wrong about what it *was***, and it only reproduces through
the button a tester actually presses, on a profile that is not fresh.

The manifest is *generated from `bl_info`* rather than kept beside it, for the
same reason the version is parsed rather than restated: two files declaring the
add-on's name and version is two files that will disagree. `bl_info` stays the
one owner, and `_manifest_or_error` refuses to build a package Blender would
reject, so a bad tagline fails here instead of on a tester's machine.

The zip carries *both*, deliberately — Blender 4.2+ reads the manifest and
ignores `bl_info`, 3.x reads `bl_info` and ignores the manifest, and the author
has both installed.

Stdlib-only at import time. `blendercap` is consulted lazily by
`config_root_status`, and its absence is read as "which Blenders are installed
could not be measured" rather than as an error.
"""
import argparse
import ast
import hashlib
import io
import os
import sys
import zipfile

#: The folder name the addon unpacks to, and therefore its Python package name
#: inside Blender. Must match `tools.blender_launch.ADDON`, and a test pins
#: them together — two names would install two addons that both claim
#: `File > Import > Burnout Asset`.
ADDON = "srcsdk_asset"

#: What a user downloads. Named for the product, not for the package: nobody
#: outside this repository knows what `srcsdk` is.
#: **`BABA`, which IS `BA²` spelled out** -- BA squared is BA times BA.
#: The product is BA² and the FILE cannot be: a superscript survives
#: this filesystem and does not survive every zip tool, mail gateway and
#: shell a tester will drag the archive through. `BABA` says the same
#: thing in ASCII, which is why it beats `BA2`.
PACKAGE = "BABA.zip"

#: Recorded inside the zip so staleness can be measured rather than assumed.
STAMP = "BUILD_HASH"

#: What makes the zip an *extension* rather than a legacy add-on, and therefore
#: what makes `extensions.package_install_files` return `FINISHED` and persist
#: the enable. Generated from `bl_info`; never authored beside it.
MANIFEST = "blender_manifest.toml"

#: The oldest Blender that understands the manifest. Below this the file is
#: ignored and `bl_info` drives the install, which is why the zip carries both.
EXTENSION_MIN = "4.2.0"

#: Blender requires an SPDX identifier and add-ons are GPL-compatible by
#: necessity — they import `bpy`. Stated once, here, because nothing else in
#: the SDK declares a license.
LICENSE = "SPDX:GPL-3.0-or-later"

#: `bl_pkg` rejects a longer one, and rejects one ending in punctuation
#: (`cli/blender_ext.py`, `TERSE_DESCRIPTION_MAX_LENGTH`).
TAGLINE_MAX = 64

#: Files that are source, as opposed to build residue.
def _is_source(name):
    # The README ships inside the zip so a user who downloads only the package
    # still has the instructions. It is content, so it is hashed like source:
    # editing it makes the package stale, which is the point.
    return name.endswith(".py") or name == "README.md"


def addon_dir():
    return os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), os.pardir, "blender"))


def dist_dir():
    return os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir,
        "dist"))


def package_path():
    return os.path.join(dist_dir(), PACKAGE)


def sources():
    """The addon's files, sorted, so the hash is reproducible."""
    folder = addon_dir()
    return [f for f in sorted(os.listdir(folder)) if _is_source(f)]


def bl_info():
    """The addon's own `bl_info`, parsed rather than imported.

    Importing it would need `bpy`. Parsing keeps this runnable anywhere and
    keeps `bl_info` the single owner of the addon's name and version.
    """
    path = os.path.join(addon_dir(), "__init__.py")
    with io.open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "bl_info":
                    return ast.literal_eval(node.value)
    raise RuntimeError("%s declares no bl_info" % path)


def version():
    return ".".join(str(n) for n in bl_info().get("version", (0,)))


def _tagline_or_error(info):
    """`bl_info["description"]`, checked against the rules `bl_pkg` enforces.

    Returned rather than trimmed. A silently shortened tagline is a second
    wording of the add-on's description that nobody wrote and nobody can find,
    which is the failure mode this module exists to avoid — so an over-long
    description is a build error naming the count, and `bl_info` gets edited.
    """
    text = (info.get("description") or "").strip()
    if not text:
        return None, "bl_info has no description to use as the tagline"
    if len(text) > TAGLINE_MAX:
        return None, ("bl_info description is %d characters; Blender allows %d "
                      "for a tagline — shorten it:\n    %r"
                      % (len(text), TAGLINE_MAX, text))
    if not (text[-1].isalnum() or text[-1] in ")]}"):
        return None, ("bl_info description must not end with punctuation "
                      "(Blender requires an alphanumeric suffix): %r" % text)
    return text, None


def manifest_text():
    """`blender_manifest.toml`, derived entirely from `bl_info`.

    Raises if `bl_info` cannot produce a manifest Blender would accept, so the
    package is never built into a shape that installs and then vanishes.
    """
    info = bl_info()
    tagline, error = _tagline_or_error(info)
    if error:
        raise RuntimeError("%s\n  (%s)" % (error, os.path.join(addon_dir(),
                                                               "__init__.py")))
    # `maintainer` and `name` are `bl_info`'s; the rest is what the format
    # requires and the SDK does not otherwise have an opinion about.
    return (
        'schema_version = "1.0.0"\n'
        '\n'
        'id = "%s"\n'
        'name = "%s"\n'
        'version = "%s"\n'
        'tagline = "%s"\n'
        'maintainer = "%s"\n'
        'type = "add-on"\n'
        '\n'
        'license = ["%s"]\n'
        'blender_version_min = "%s"\n'
        % (ADDON, info.get("name", ADDON), version(), tagline,
           info.get("author", "SRCSDK"), LICENSE, EXTENSION_MIN))


def source_hash():
    """One hash over every addon source file and its name.

    Names are hashed too, so *deleting* a file changes the hash. A hash over
    contents alone would call a package fresh after a module was removed from
    it.

    The generated manifest is hashed with them. It is not a file in the
    checkout, so a hash over `sources()` alone would call the package fresh
    after the manifest's content changed — and the manifest is the field that
    decides whether Blender installs this as an extension at all.
    """
    return _hash_folder(addon_dir())


def packaged_hash(path=None):
    """The hash recorded in the built package, or "" if there is none."""
    path = path or package_path()
    if not os.path.isfile(path):
        return ""
    try:
        with zipfile.ZipFile(path) as zf:
            return zf.read("%s/%s" % (ADDON, STAMP)).decode("ascii").strip()
    except (OSError, KeyError, zipfile.BadZipFile, UnicodeDecodeError):
        return ""


def is_stale(path=None):
    """Does the built package differ from the source? Missing counts as stale."""
    return packaged_hash(path) != source_hash()


def build(path=None, force=False):
    """Write the package. Returns `(path, rebuilt)`.

    Deterministic: entries are sorted and every timestamp is fixed, so building
    twice from unchanged source produces byte-identical zips. That is what
    makes "did this change?" answerable by comparing files, and it stops a
    rebuild from showing up as a change in anything that watches the folder.
    """
    path = path or package_path()
    if not force and not is_stale(path):
        return path, False
    folder = addon_dir()
    digest = source_hash()
    if not os.path.isdir(os.path.dirname(path)):
        os.makedirs(os.path.dirname(path))
    # A fixed date, not "now": a timestamp is the one field that would make an
    # unchanged rebuild look different.
    when = (2026, 1, 1, 0, 0, 0)
    manifest = manifest_text()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        # The manifest goes in first so it is the cheapest entry to find. Its
        # presence in the single top-level folder is the whole test
        # `pkg_is_legacy_addon` applies.
        entry = zipfile.ZipInfo("%s/%s" % (ADDON, MANIFEST), date_time=when)
        entry.compress_type = zipfile.ZIP_DEFLATED
        entry.external_attr = 0o644 << 16
        zf.writestr(entry, manifest.encode("utf-8"))
        for name in sources():
            info = zipfile.ZipInfo("%s/%s" % (ADDON, name), date_time=when)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with open(os.path.join(folder, name), "rb") as fh:
                zf.writestr(info, fh.read())
        stamp = zipfile.ZipInfo("%s/%s" % (ADDON, STAMP), date_time=when)
        stamp.external_attr = 0o644 << 16
        zf.writestr(stamp, digest + "\n")
    return path, True


#: Why the last `ensure()` could not build, or `""`. Read by `--self-test`.
#:
#: **A swallowed failure with no record is indistinguishable from success**,
#: and this is the one swallow in the codebase where that matters most: a
#: stale `BurnoutAsset.zip` is, in the words of the comment at the Explorer's
#: own call site, *the single most confusing failure this workflow can
#: produce*, because the SDK and Blender then disagree about a bundle neither
#: will blame. RC12 U-6.
LAST_FAILURE = ""


def _in_a_release():
    """Is this `srcsdk` running from an unpacked release rather than a
    checkout? `core.title.is_release_root` is the one owner of that question.

    Read from this module's own location, because that is what decides where
    `dist/` would be written: a release lays out
    `<release>/explorer/SRCExplorer/srcsdk/tools/blenderpackage.py`, so the
    release root is four directories up.
    """
    from ..core import title
    here = os.path.dirname(os.path.abspath(__file__))
    for _ in range(6):
        parent = os.path.dirname(here)
        if parent == here:
            return False
        here = parent
        try:
            if title.is_release_root(here):
                return True
        except Exception:                                    # noqa: BLE001
            return False
    return False


def ensure(path=None):
    """Build if stale. **The call every entry point should make.**

    "Never require me to ask for a new package" is the requirement, so the
    package is produced as a side effect of the SDK being used rather than as
    a step somebody has to remember.

    A read-only tree still must not stop the Explorer starting — a release
    directory being read-only is the DOCUMENTED normal case — so the failure
    is recorded rather than raised, in `LAST_FAILURE` and in the developer
    log. `--self-test` reads it and refuses to exit 0.
    """
    global LAST_FAILURE
    LAST_FAILURE = ""
    # **A release does not rebuild its own add-on, and the reason is the
    # integrity gate.** `ensure()` is called on Explorer startup, so simply
    # OPENING a release wrote `explorer/SRCExplorer/dist/BurnoutAsset.zip`
    # inside it — measured on CANDIDATE-8, whose `rcbuild --check` went from
    # INTACT to ALTERED with nothing else touched. A tester who opens the
    # product once and then verifies their download is told it has been
    # tampered with.
    #
    # A release ships a BUILT package at `blender/BurnoutAsset.zip`, and
    # `test_publicpath` already pins that zip against what the add-on
    # installs. The staleness check exists so a DEVELOPER's Blender side is
    # the code they just edited; in a release there is no source to have
    # edited it from.
    if _in_a_release():
        return (path or package_path()), False
    try:
        got = build(path)
        return got
    except OSError as exc:
        LAST_FAILURE = "%s: %s" % (type(exc).__name__, exc)
        try:
            from ..core import devlog
            devlog.exception(exc, "building the Blender add-on package")
        except Exception:                                    # noqa: BLE001
            pass
        return (path or package_path()), False


#: Where Blender keeps a legacy add-on, per platform, relative to the user's
#: configuration root. The extension path is *not* used: an extension install
#: is a package operation Blender itself must perform, and writing into that
#: tree by hand leaves its repository index disagreeing with what is on disc.
_ADDON_SUBPATH = os.path.join("scripts", "addons")


#: `FOLDERID_RoamingAppData`. Blender asks the shell for this folder; it does
#: **not** read `%APPDATA%` (register RC-B11, lane 7-2 F-7).
_ROAMING_APPDATA_GUID = "{3EB685DB-65F9-4CF6-A03A-E3EF65729F3D}"


def _known_roaming_appdata():
    """`SHGetKnownFolderPath(FOLDERID_RoamingAppData)`, or `""`.

    **Not `os.environ["APPDATA"]`.** A process can be started with `APPDATA`
    pointing anywhere — every test this project runs is — and Blender goes on
    resolving its user folders through the known-folder API, so a harness that
    redirected the variable moved this SDK's idea of the profile and not
    Blender's. That disagreement is register RC-B11: lane 7-2 measured the
    add-on installed in the real user profile by two tests that believed
    they were isolated.

    `""` on any failure — a non-Windows platform, no `ctypes`, a shell that
    refuses — and `config_base` falls back to the documented layout under the
    home directory, which `USERPROFILE` answers and `APPDATA` does not.
    """
    if not sys.platform.startswith("win"):
        return ""
    try:
        import ctypes                                          # noqa: PLC0415

        class _Guid(ctypes.Structure):
            _fields_ = [("Data1", ctypes.c_ulong),
                        ("Data2", ctypes.c_ushort),
                        ("Data3", ctypes.c_ushort),
                        ("Data4", ctypes.c_ubyte * 8)]

        guid = _Guid()
        ole32 = ctypes.windll.ole32
        if ole32.CLSIDFromString(ctypes.c_wchar_p(_ROAMING_APPDATA_GUID),
                                 ctypes.byref(guid)) != 0:
            return ""
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(
                ctypes.byref(guid), 0, None, ctypes.byref(out)) != 0:
            return ""
        try:
            return out.value or ""
        finally:
            ole32.CoTaskMemFree(out)
    except Exception:                                          # noqa: BLE001
        return ""


#: The two variables Blender reads **before** it asks the platform where the
#: user's files live. `BLENDER_USER_RESOURCES` names the whole user tree;
#: `BLENDER_USER_SCRIPTS` and `BLENDER_USER_CONFIG` name one leaf of it, and
#: the tree is their parent in the layout Blender lays out and in the layout
#: every profile this project writes uses (`srcsdk.tests._blender.child_env`,
#: `srcexplorer.testing.isolated_env.state_dirs`). `BLENDER_USER_EXTENSIONS`
#: is not read here: this SDK installs into `scripts/addons` and never into an
#: extensions repository (see `_EXTENSION_SUBPATH`).
_OVERRIDE_LEAVES = (("BLENDER_USER_SCRIPTS", "scripts"),
                    ("BLENDER_USER_CONFIG", "config"))


def user_resource_override():
    """The user resource root Blender was **told** to use, or `""`.

    Blender honors its own `BLENDER_USER_*` variables ahead of everything
    else, and an overridden tree is *not* versioned: Blender uses the
    directory it was given, so there is one root and no `major.minor` folder
    under it. `config_root_for` and `blender_config_roots` therefore answer
    this root directly when it is set.

    **A leaf moved on its own names no root.** `BLENDER_USER_SCRIPTS=D:\\x`
    moves only the scripts directory and leaves the rest of the tree where it
    was; this SDK's model is one root with the standard layout under it and
    cannot describe that, so a leaf whose own name is not `scripts` or
    `config` is ignored rather than guessed at. NOT MEASURED against a Blender
    given one leaf and nothing else — every profile this project writes sets
    all four variables under one root.
    """
    value = (os.environ.get("BLENDER_USER_RESOURCES") or "").strip()
    if value:
        return os.path.abspath(value)
    for name, leaf in _OVERRIDE_LEAVES:
        value = (os.environ.get(name) or "").strip()
        if not value:
            continue
        root = os.path.abspath(value)
        if os.path.basename(root).lower() == leaf:
            return os.path.dirname(root)
    return ""


def config_base():
    """The directory that holds one folder per Blender `major.minor`.

    Where `bpy.utils.user_resource("SCRIPTS")` resolves from, per platform,
    **named whether or not it exists**. `blender_config_roots` discovers what
    is there; this one is what the layout *is*, and `config_root_for` needs it
    for a Blender that has never been started on this machine — a first *Open
    in Blender* creates the folder, and a sentence that could only name a
    folder that already exists would say nothing on exactly that machine.

    Stated once here because it was stated once inside `blender_config_roots`
    and a second reader (register RC-B5's panel sentence) is how two answers
    to one question start.

    **Resolved the way Blender resolves it** (register RC-B11, lane 7-2 F-7):
    the known folder on Windows, never `%APPDATA%`, and `XDG_CONFIG_HOME`
    elsewhere, which Blender reads too. This is the platform layout only; the
    `BLENDER_USER_*` overrides come before it and are
    :func:`user_resource_override`'s, because an overridden tree has no
    version folders for this function to be the base of.
    """
    home = os.path.expanduser("~")
    if sys.platform.startswith("win"):
        appdata = _known_roaming_appdata() or os.path.join(
            home, "AppData", "Roaming")
        return os.path.join(appdata, "Blender Foundation", "Blender")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support", "Blender")
    config = (os.environ.get("XDG_CONFIG_HOME") or "").strip() \
        or os.path.join(home, ".config")
    return os.path.join(config, "blender")


def config_root_for(version):
    """`<config base>/<major.minor>`, or `""` when the version is unknown.

    The directory Blender resolves its user scripts under for one version. Not
    probed: an install that has never run has no folder yet and the installer
    creates it.

    **An override answers for every version** (RC-B11): a Blender told where
    its user tree is uses that directory and does not put a `major.minor`
    folder inside it. `""` for an unknown version either way — a machine with
    no Blender has no install plan, override or not.
    """
    version = str(version or "").strip()
    if not version:
        return ""
    return user_resource_override() or os.path.join(config_base(), version)


def blender_config_roots():
    """Every `<config>/<version>` directory a Blender install could be using.

    Discovered rather than declared, and **every** version found is returned:
    a machine with 4.2 and 5.2 installed has two, and installing into one of
    them and reporting success is the stale-install failure this function
    exists to end.

    **Under an override there is exactly one** and it is not version-shaped
    (RC-B11), so it is returned as itself rather than searched for below.
    """
    override = user_resource_override()
    if override:
        return [override] if os.path.isdir(override) else []
    roots = []
    base = config_base()
    if os.path.isdir(base):
        for name in sorted(os.listdir(base)):
            path = os.path.join(base, name)
            if os.path.isdir(path) and name[:1].isdigit():
                roots.append(path)
    return roots


def config_root_version(config_root):
    """The `major.minor` a configuration directory is named for."""
    return os.path.basename(os.path.normpath(config_root))


def config_root_status():
    """`[(root, version, live)]` for every profile found, live or orphaned.

    **The profile tree records where Blender has been, not where it is.** See
    `blendercap.installed_versions` for the measurement and for why an
    unmeasurable machine reports every root live: under-installing is the
    failure this module exists to end, so a root is called orphaned only when
    discovery positively found Blenders and this version was not one of them.

    `blendercap` is imported here rather than at module scope so this file
    stays runnable on its own, and a discovery that raises is read as
    *unknown* — the same fallback as an unmeasurable platform.

    **An overridden root is live by construction** (RC-B11): it is where the
    Blender that was told about it loads from, it carries no `major.minor` to
    compare against an install, and calling it orphaned would leave the
    never-stale gate with nothing to measure on exactly the machines that set
    the variable.
    """
    if user_resource_override():
        return [(root, config_root_version(root), True)
                for root in blender_config_roots()]
    try:
        from . import blendercap
        versions = blendercap.installed_versions()
    except Exception:                                        # noqa: BLE001
        versions = ()
    return [(root, config_root_version(root),
             not versions or config_root_version(root) in versions)
            for root in blender_config_roots()]


def live_config_roots():
    """The configuration directories a Blender on this machine could load from.

    What `install()` writes to, and what the never-stale gate measures. An
    orphaned profile can never match the checkout again, so counting it makes
    that gate permanently red on any machine where a Blender was removed.
    """
    return [root for root, _version, live in config_root_status() if live]


#: Every sub-path under a Blender configuration root that can hold a loadable
#: copy of this add-on. **Blender 5.x has two mechanisms**: the legacy
#: `scripts/addons` tree, which `blender_launch` writes, and the extensions
#: repositories, which `extensions.package_install_files` writes and which the
#: shipped zip's `blender_manifest.toml` exists to satisfy. A user who installs
#: the zip through Preferences gets the second; the Explorer writes the first.
_EXTENSION_SUBPATH = "extensions"


def installed_path(config_root):
    """Where THIS SDK installs. See `installed_copies` for what may exist."""
    return os.path.join(config_root, _ADDON_SUBPATH, ADDON)


def installed_copies(config_root):
    """Every loadable copy of the add-on under one configuration root.

    `[(path, version string or "")]`, legacy first.

    **A gate that looks in one root can be green beside a stale copy in the
    other.** Measured on this machine 2026-08-30: 0.4.9 in
    `scripts/addons` and 0.4.6 in `extensions/user_default`, both discoverable
    by Blender, both defining `import_scene.burnout_asset`. `installed_hash`
    reported the fresh one and had no way to mention the other.
    """
    found = []
    legacy = installed_path(config_root)
    if os.path.isdir(legacy):
        found.append((legacy, installed_version(legacy)))
    repos = os.path.join(config_root, _EXTENSION_SUBPATH)
    if os.path.isdir(repos):
        for name in sorted(os.listdir(repos)):
            target = os.path.join(repos, name, ADDON)
            if os.path.isdir(target):
                found.append((target, installed_version(target)))
    return found


def installed_version(folder):
    """`bl_info["version"]` of an installed copy, as `"0.4.9"`, or `""`.

    Parsed rather than imported: reading it needs no `bpy`, so the same
    function answers inside Blender and out, and `blenderpackage` stays
    importable from the Explorer.
    """
    init = os.path.join(folder, "__init__.py")
    if not os.path.isfile(init):
        return ""
    try:
        with io.open(init, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return ""
    marker = '"version": ('
    at = text.find(marker)
    if at < 0:
        return ""
    end = text.find(")", at)
    if end < 0:
        return ""
    parts = []
    for piece in text[at + len(marker):end].split(","):
        piece = piece.strip()
        if piece.isdigit():
            parts.append(piece)
    return ".".join(parts)


def version_tuple(text):
    """`"0.4.9"` → `(0, 4, 9)`. An unparseable version sorts below every real
    one, so an unreadable copy is never treated as newer."""
    out = []
    for piece in str(text or "").split("."):
        piece = piece.strip()
        out.append(int(piece) if piece.isdigit() else 0)
    return tuple(out) or (0,)


class InstallPlan(object):
    """What starting Blender will do to this machine's Blender. One object.

    **The install is a product decision, not an accident** (register RC-B5,
    brief §37 *no global side effects*): every time the Explorer starts
    Blender, `tools.blender_launch._install` copies this checkout's add-on
    over the copy in the person's own Blender profile, because a stale
    installed copy is — in that function's own words — *the single most
    confusing failure this workflow can produce*. §37 permits a global side
    effect the final design "explicitly requires and documents". This object
    is that documentation, **computed rather than written down**, so the
    sentence a person reads and the folder the installer writes to cannot
    come to disagree: `target` is `installed_path(config_root_for(version))`,
    which is `config_root/scripts/addons/srcsdk_asset` — the composition
    `_install` performs as `bpy.utils.user_resource("SCRIPTS",
    path="addons")` joined with `ADDON`, and `install()` performs here.

    Nothing in this class probes Blender and nothing starts it: a plan that
    spawned a process to describe itself would be the side effect it exists
    to disclose.
    """

    def __init__(self, blender="", blender_version="", version="", name="",
                 target="", installed="", other=()):
        #: The executable SRC would start, or `""` when none was found.
        self.blender = blender
        #: Its `major.minor`, or `""` when the layout does not name one.
        self.blender_version = blender_version
        #: The add-on version in THIS checkout, as `"0.10.0"`.
        self.version = version
        #: What `bl_info` calls the add-on, for a person who will look for it
        #: in Blender's own Add-ons list.
        self.name = name
        #: The folder that will be written, or `""` when it cannot be named.
        self.target = target
        #: The version already at `target`, or `""` when nothing is there.
        self.installed = installed
        #: `[(path, version)]` — every other loadable copy on this machine.
        #: Reported, never removed; see `installed_copies`.
        self.other = tuple(other)

    @property
    def keeps_installed(self):
        """True when the installed copy is NEWER and will therefore be kept.

        `_install` refuses a downgrade by name and prints why; the panel says
        it before a person presses the button rather than after.
        """
        if not self.installed or not self.version:
            return False
        return version_tuple(self.installed) > version_tuple(self.version)

    def sentence(self):
        """The one sentence the shell draws. `""` when nothing will happen.

        Empty when there is no Blender to start: `blendercap.NO_BLENDER`
        already owns *"SRC could not find Blender"*, and a second sentence
        about a folder nothing will write is noise on the one page where a
        person is trying to find Blender.
        """
        if not self.blender:
            return ""
        verb = _open_verb()
        if not self.target:
            return ("%s installs this copy of the add-on, %s %s, into your "
                    "own Blender's add-ons folder. SRC could not tell which "
                    "version folder that is from %s, so it cannot name the "
                    "path here." % (verb, self.name, self.version,
                                    self.blender))
        head = ("%s installs this copy of the add-on, %s %s, into your own "
                "Blender at %s." % (verb, self.name, self.version,
                                    self.target))
        if self.keeps_installed:
            tail = ("Version %s is installed there now. It is newer, so it is "
                    "kept and nothing is written." % self.installed)
        elif self.installed:
            tail = ("Version %s is installed there now and is replaced. A "
                    "newer copy would be kept instead." % self.installed)
        else:
            tail = ("Nothing is installed there yet. A copy newer than this "
                    "one would be kept rather than replaced.")
        rest = " Nothing else on your machine is changed."
        if self.other:
            rest += (" A second copy is installed at %s; both register the "
                     "same menu entries and Blender runs whichever loaded "
                     "last." % self.other[0][0])
        return "%s %s%s" % (head, tail, rest)


def _open_verb():
    """What the verb that starts Blender is called, from the SDK's own table.

    `blendercap` is imported inside the function for this module's own rule:
    the file stays runnable on its own, and a discovery that raises is read as
    unknown rather than as a crash in a sentence.
    """
    try:
        from . import blendercap
        return blendercap.VERB_LABEL[blendercap.OPEN]
    except Exception:                                        # noqa: BLE001
        return "Opening this in Blender"


def install_plan(blender=""):
    """The `InstallPlan` for one Blender executable. Reads; never writes.

    `blender` is what `tools.blenderpath.search()` answered — the one place
    the product decides which Blender it would start. Passing `""` describes a
    machine with no Blender, whose plan has an empty sentence.
    """
    from . import blendercap                                 # noqa: PLC0415
    info = {}
    try:
        info = bl_info()
    except Exception:                                        # noqa: BLE001
        info = {}
    name = str(info.get("name") or ADDON)
    here = ".".join(str(n) for n in info.get("version", ())) or ""
    blender_version = blendercap.version_of(blender)
    root = config_root_for(blender_version)
    target = installed_path(root) if root else ""
    installed = installed_version(target) if target else ""
    other = []
    if root:
        for path, found in installed_copies(root):
            if os.path.normcase(os.path.abspath(path)) != \
                    os.path.normcase(os.path.abspath(target)):
                other.append((path, found))
    return InstallPlan(blender=blender, blender_version=blender_version,
                       version=here, name=name, target=target,
                       installed=installed, other=tuple(other))


def installed_hash(config_root):
    """The digest of the *installed* sources, or "" where none is installed.

    Computed by `source_hash`'s own arithmetic over a different folder, so the
    two are comparable by construction. Restating the arithmetic here is how
    the first version reported `FAILED to verify` on a byte-identical
    install — it hashed the name *after* the contents and omitted the
    generated manifest, which is two ways of being a second owner of one
    formula.
    """
    target = installed_path(config_root)
    if not os.path.isdir(target):
        return ""
    if any(not os.path.isfile(os.path.join(target, n)) for n in sources()):
        return ""
    return _hash_folder(target)


def _hash_folder(folder):
    """`source_hash`'s formula, over whichever copy of the addon is named."""
    digest = hashlib.sha256()
    for name in sources():
        digest.update(name.encode("utf-8"))
        with open(os.path.join(folder, name), "rb") as fh:
            digest.update(fh.read())
    digest.update(MANIFEST.encode("utf-8"))
    digest.update(manifest_text().encode("utf-8"))
    return digest.hexdigest()


def install(roots=None):
    """Replace every installed copy of the addon with the checkout's.

    **The deployment step, run rather than remembered.** A Blender-facing
    change that is not installed is a change the author cannot test and a user
    does not have, and this project has already paid for that once: four
    defects were reported against an add-on whose installed copy predated the
    fixes. `is_stale()` measures the *zip*; nothing measured the thing Blender
    actually loads.

    Returns a list of `{root, before, after, changed}`, one per **live**
    configuration directory — see `live_config_roots`, and note that an
    orphaned profile left behind by an uninstall is skipped rather than
    written to. Copying is per file with an explicit read/write rather than
    `shutil.copytree`, so a partially-written install is visible in the digest
    instead of being masked by a directory that exists.
    """
    results = []
    for root in (roots if roots is not None else live_config_roots()):
        target = installed_path(root)
        before = installed_hash(root)
        if not os.path.isdir(target):
            os.makedirs(target)
        for name in sources():
            with open(os.path.join(addon_dir(), name), "rb") as handle:
                blob = handle.read()
            with open(os.path.join(target, name), "wb") as handle:
                handle.write(blob)
        # **Blender caches bytecode and will happily load a stale `.pyc`.**
        cache = os.path.join(target, "__pycache__")
        if os.path.isdir(cache):
            for name in os.listdir(cache):
                try:
                    os.remove(os.path.join(cache, name))
                except OSError:
                    pass
        after = installed_hash(root)
        results.append({"root": root, "path": target, "before": before,
                        "after": after, "changed": before != after})
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Build the installable Burnout Asset addon for Blender.")
    ap.add_argument("--force", action="store_true", help="rebuild regardless")
    ap.add_argument("--check", action="store_true",
                    help="report staleness and exit 1 if stale")
    ap.add_argument("--install", action="store_true",
                    help="replace every installed copy with the checkout's")
    ap.add_argument("-o", "--out", default=None)
    args = ap.parse_args(argv)

    if args.check:
        stale = is_stale(args.out)
        print("%s is %s (addon %s, %d source files)"
              % (os.path.basename(args.out or package_path()),
                 "STALE" if stale else "up to date", version(), len(sources())))
        return 1 if stale else 0

    path, rebuilt = build(args.out, force=args.force)
    print("%s %s" % ("built" if rebuilt else "already up to date", path))
    print("  addon   %s %s" % (bl_info().get("name", ADDON), version()))
    print("  files   %s" % ", ".join(sources()))
    print("  sha256  %s" % packaged_hash(args.out))
    if not args.install:
        print("  install Blender > Edit > Preferences > Add-ons > Install...")
        return 0
    want = source_hash()
    status = config_root_status()
    # **A skipped root is printed.** Silently declining to deploy is the
    # failure this module exists to end, so the one case where it now declines
    # says so, with the reason.
    for root, name, live in status:
        # Only where something is actually there: reporting "kept" about a
        # directory that does not exist describes a file nobody has.
        if not live and os.path.isdir(installed_path(root)):
            print("  install %-16s %s (Blender %s is not installed here)"
                  % ("orphaned, kept", installed_path(root), name))
    rows = install()
    if not rows:
        if status:
            print("  install %d Blender profile(s) found and none has a "
                  "Blender behind it" % len(status))
        else:
            print("  install no Blender configuration directory found")
        return 1
    bad = 0
    for row in rows:
        state = ("replaced" if row["changed"] else "already current")
        if row["after"] != want:
            state, bad = "FAILED to verify", bad + 1
        print("  install %-16s %s" % (state, row["path"]))
    print("  checkout sha256 %s" % want)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

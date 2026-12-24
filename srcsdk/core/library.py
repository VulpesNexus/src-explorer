"""Where this user's game library is. Declared by the user, never compiled in.

The SDK reads the user's own copies of the games and never ships one, so the
tools that search, move or measure disc images have to be told where the
library is. That place belongs to the user. Until 2026-09-11 a path compiled
into three tools and a title profile named one collector's drive and folder,
and it shipped in every copy of the SDK (measured on RC17).

Resolution, first answer wins:

  1. ``SRC_ARCHIVE`` in the environment -- scripting, CI and test lanes
  2. ``archive`` in the Explorer's ``settings.json`` -- what a user sets
  3. ``""`` -- there is no library, and every caller degrades to that

Further image roots come from ``SRC_IMAGE_ROOTS`` (separated by
``os.pathsep``) and from ``image_roots`` in ``settings.json``.

A declared path may begin with ``{archive}``. It resolves against the archive
root, so a title profile or a test names a folder inside the library without
naming anybody's drive.
"""
import hashlib
import os
import re

ARCHIVE_VARIABLE = "SRC_ARCHIVE"
ROOTS_VARIABLE = "SRC_IMAGE_ROOTS"
NAMED_ROOTS_VARIABLE = "SRC_NAMED_ROOTS"
TOKEN = "{archive}"
HOME_TOKEN = "{home}"
RESERVED_ROOT_NAMES = ("archive", "home", "external")
_ROOT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")


def _setting(key):
    try:
        from . import settings
        return settings.get(key)
    except Exception:                                        # noqa: BLE001
        # No profile, or an unreadable one, is the ordinary state of a
        # release on a machine nobody has configured.
        return None


def archive_root():
    """The user's archive root, or `""` when nobody has declared one."""
    value = (os.environ.get(ARCHIVE_VARIABLE) or "").strip()
    if value:
        return value
    stored = _setting("archive")
    return stored.strip() if isinstance(stored, str) else ""


def image_roots():
    """Every declared image root, the archive first, without duplicates."""
    candidates = [archive_root()]
    candidates += (os.environ.get(ROOTS_VARIABLE) or "").split(os.pathsep)
    stored = _setting("image_roots")
    if isinstance(stored, (list, tuple)):
        candidates += [r for r in stored if isinstance(r, str)]
    out = []
    for root in candidates:
        root = (root or "").strip()
        if root and root not in out:
            out.append(root)
    return tuple(out)


def expand(declared):
    """`declared` with a leading `{archive}` resolved.

    `""` when the path needs an archive and none is declared, so a caller's
    existence check answers "not here" instead of looking under whatever the
    working directory is. Any other path comes back as it was.
    """
    if not declared.startswith(TOKEN):
        return declared
    root = archive_root()
    if not root:
        return ""
    rest = declared[len(TOKEN):].lstrip("\\/")
    return os.path.normpath(root.rstrip("\\/") + os.sep + rest)


def named_roots():
    """`{name: path}` from ``SRC_NAMED_ROOTS`` (``name=path`` entries separated
    by ``os.pathsep``) and ``named_roots`` in ``settings.json``.

    The mapping is the user's and stays on the user's machine; a record says
    ``{name}/...`` and never the path it stands for.
    """
    out = {}
    stored = _setting("named_roots")
    if isinstance(stored, dict):
        out.update({k.strip(): v.strip() for k, v in stored.items() if isinstance(k, str) and isinstance(v, str)})
    for entry in (os.environ.get(NAMED_ROOTS_VARIABLE) or "").split(os.pathsep):
        name, sep, value = entry.partition("=")
        if sep and name.strip() and value.strip():
            out[name.strip()] = value.strip()
    # A name must survive a round trip through `{name}/...`: letters, digits,
    # `_` and `-`, and none of the names the records already use.
    return {k: v for k, v in out.items()
            if _ROOT_NAME.fullmatch(k) and k not in RESERVED_ROOT_NAMES and v}


def portable(path):
    """`path` as a record that ships may state it.

    Inside the project it is written relative to the project, inside the
    archive from `{archive}`, inside a named root from `{name}`, and anywhere
    else as `{external:<digest>}/` plus its last two components: a census
    records *over what* it ran, and the account that ran it is not part of
    that answer.

    The digest (8 hex digits of the SHA-256 of the hidden, case-folded parent
    folder) was added on 2026-09-24 (SRC cross-title follow-through, C2):
    before it, `C:/one/x/a.bin` and `D:/two/x/a.bin` were both written
    `x/a.bin`, one identity for two files. It names no folder, and the same
    path always gives the same record.

    Also since then: a path in the user's home is written from `{home}`; a
    shown component equal to the account's folder name is written
    `<account>`; a root itself is written as its bare token; and root names
    that could not survive `{name}/…` are ignored (`named_roots`).
    """
    if not path:
        return path
    full = os.path.abspath(path)
    try:
        from .title import repo_root
        project = repo_root()
    except Exception:                                        # noqa: BLE001
        project = ""
    bases = [(project, "", "."), (archive_root(), TOKEN + "/", TOKEN)]
    named = sorted(named_roots().items(), key=lambda kv: -len(kv[1]))
    bases += [(value, "{%s}/" % name, "{%s}" % name) for name, value in named]
    # The user's home comes last: a file there is written from `{home}`, never
    # with the folder that names the account (C2 verifier, 2026-09-24).
    bases.append((os.path.expanduser("~"), HOME_TOKEN + "/", HOME_TOKEN))
    for base, prefix, itself in bases:
        if not base:
            continue
        base = os.path.abspath(base)
        bare = os.path.normcase(base.rstrip("\\/"))
        if os.path.normcase(full.rstrip("\\/")) == bare:
            return itself
        if os.path.normcase(full).startswith(bare + os.sep):
            return prefix + os.path.relpath(full, base).replace(os.sep, "/")
    parts = [p for p in full.replace("\\", "/").split("/") if p]
    hidden = os.path.normcase("/".join(parts[:-2]))
    digest = hashlib.sha256(hidden.encode("utf-8")).hexdigest()[:8]
    account = os.path.basename(os.path.expanduser("~").rstrip("\\/")).casefold()
    tail = ["<account>" if account and p.casefold() == account else p for p in parts[-2:]]
    return "{external:%s}/%s" % (digest, "/".join(tail))


def resolve(record):
    """The path a `portable` record stands for on this machine, or `""`.

    Project-relative records resolve against the project, `{archive}/` and
    `{name}/` against the declared roots. An `{external:...}` record does not
    resolve: it keeps two files apart without saying where either one is.
    """
    if not record:
        return ""
    if record.startswith("{external:"):
        return ""
    if record.startswith("{"):
        name, sep, rest = record[1:].partition("}")
        if not sep or (rest and not rest.startswith("/")):
            return ""
        if "{%s}" % name == TOKEN:
            base = archive_root()
        elif "{%s}" % name == HOME_TOKEN:
            base = os.path.expanduser("~")
        else:
            base = named_roots().get(name, "")
        rest = rest.lstrip("/")
    else:
        try:
            from .title import repo_root
            base = repo_root()
        except Exception:                                    # noqa: BLE001
            return ""
        rest = record
    # A record never climbs out of its root, and never names a drive itself.
    parts = rest.replace("\\", "/").split("/")
    if (not base or ".." in parts or os.path.isabs(rest) or os.path.splitdrive(rest)[0]
            or rest.startswith(("/", "\\"))):
        return ""
    return os.path.normpath(os.path.join(base, rest)) if rest not in ("", ".") else os.path.normpath(base)

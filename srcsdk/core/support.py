r"""
srcsdk.core.support — the diagnostic bundle a tester hands over.

One small archive, written from any of the tools, holding everything a bug
report needs and **no game data**. `SRC_DIAGNOSTICS_CONTRACT.md` sec 7 is the
specification; this is it.

    manifest.json     tool, version, source hash, run_id, platform, Python
                      version, timestamps
    devlog.jsonl      the ring buffer, verbatim
    operations.jsonl  one contract-section-2 record per operation
    identities.json   path + sha256 + size for every input and output touched
    error.json        the last diagnosis or refusal, with its stable code
    config.json       non-sensitive settings
    environment.json  OS build, console code page, stream encodings
    captions.json     every caption the guard refused (D-3)
    stalls.json       where the GUI thread was while it was not answering,
                      when the stall sampler was armed (D-4)

Excluded by RULE, not by option
-------------------------------
* **no retail payloads** — identities only. A support bundle that carries a
  car is a support bundle nobody may forward;
* **no disc images** — the point is that it is small;
* **no user name, machine name, or path the user did not type.** Every path
  is redacted through `redact()` before it is written, which is why
  `identities.json` holds a basename, a size and a digest rather than a path
  from somebody's desktop;
* nothing outside the tools' own directories.

**Target: under 1 MB.** `write()` measures the result and records the figure
in the manifest, so an archive that grows past the target says so rather than
being discovered by a user on a slow connection.

Stdlib-only.
"""
import getpass
import hashlib
import io
import json
import os
import platform
import re
import socket
import sys
import time
import zipfile

#: What the bundle should never exceed. Not a hard cap — truncating a log to
#: hit a number produces a bundle that is small and useless — but a measured
#: figure the manifest carries, so growth is visible.
TARGET_BYTES = 1 << 20

#: Strings replaced wherever they appear in any text this module writes.
#: Computed rather than typed, because the two that matter are the two that
#: are different on every machine.
def _secrets():
    out = []
    for value in (os.path.expanduser("~"), ):
        if value and len(value) > 3:
            out.append((value, "<HOME>"))
    try:
        user = getpass.getuser()
        if user and len(user) > 2:
            out.append((user, "<USER>"))
    except Exception:                                       # noqa: BLE001
        pass
    try:
        host = socket.gethostname()
        if host and len(host) > 2:
            out.append((host, "<HOST>"))
    except Exception:                                       # noqa: BLE001
        pass
    return out


#: A folder on a drive or a share, up to the last name in the path. A game
#: kept in `D:\\Games\\Maria's discs\\` says something about a person too, and
#: only the file's own name helps to find a problem. Inside a disc image
#: (`game.iso!/PVEH/...`) the folders are the game's, and they stay.
_FOLDER = re.compile(
    r"(?:(?<![A-Za-z])[A-Za-z]:|\\\\[^\\/:*?\"<>|\r\n]+)"
    r"[\\/](?:[^\\/:*?\"<>|\r\n]*(?<!!)[\\/])*")


def redact(text):
    """`text` with the user's home, name and machine name removed, and every
    folder: a path keeps the name of its file.

    Applied to **everything** this module writes, including log lines the
    Explorer produced hours earlier, because a diagnostic bundle is a file a
    user forwards to a stranger.
    """
    out = str(text)
    for value, token in _secrets():
        out = out.replace(value, token)
        out = out.replace(value.replace("\\", "/"), token)
    return _FOLDER.sub("<FOLDER>/", out)


def _clean(value):
    """`value` with every string in it redacted. Walked rather than redacted
    as JSON text, where a path's separators are doubled and `\\n` looks like
    one more folder."""
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return redact(value)


def identity_of(path):
    """`{name, bytes, sha256}` for a file. **Never its contents.**"""
    row = {"name": os.path.basename(path), "bytes": None, "sha256": ""}
    try:
        row["bytes"] = os.path.getsize(path)
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        row["sha256"] = digest.hexdigest()
    except Exception as exc:                                # noqa: BLE001
        row["unreadable"] = redact(exc)
    return row


def environment():
    from . import console
    from . import version as _version
    # **`platform.platform()` and `platform.machine()` route through WMI on
    # Windows and can hang indefinitely when that service is degraded.** This
    # is the support bundle: the thing a tester runs *because* something is
    # already wrong, so hanging here means the bug report cannot be filed at
    # all. `core.version._host` is the one owner of that answer and gets it
    # from a syscall. Measured 2026-08-27: 45+ seconds and still blocked,
    # against 0.02 s.
    host, machine = _version._host()
    out = {
        "os": host,
        "python": platform.python_version(),
        "python_build": " ".join(platform.python_build()),
        "machine": machine,
        "streams": console.describe(),
        "filesystem_encoding": sys.getfilesystemencoding(),
    }
    try:
        # The one environment fact the diagnostics contract singles out: a
        # non-UTF-8 console code page is what turns a successful run into a
        # traceback, and it is invisible on the machine that reports the bug.
        import ctypes
        out["console_codepage"] = int(
            ctypes.windll.kernel32.GetConsoleOutputCP())          # noqa: E501
    except Exception:                                       # noqa: BLE001
        out["console_codepage"] = None
    return out


def _jsonl(rows):
    return "\n".join(json.dumps(r, sort_keys=True, default=str)
                     for r in rows) + ("\n" if rows else "")


def _error_record(error):
    """The refusal as structured fields, **including its stable code**.

    This module's own docstring has promised *"the last diagnosis or refusal,
    with its stable code"* since it was written, and the implementation
    serialized `str(exc)` — so the code was in the sentence and in no field,
    and a triager had to parse English to group two reports of one defect.
    Found by section 15 of the 2026-08-27 alpha sprint, which exists to ask
    exactly this: can a tester hand us enough without knowing anything?

    A stable code is the difference between *"my car file will not open"* and
    `BGV_TRUNCATED_HEADER`. The message stays — it is what a human reads --
    but the code, the structural path and the offset become their own keys so
    a bug tracker can sort on them.

    Anything without those attributes serializes exactly as it did before, so
    a plain `ValueError` is unaffected.
    """
    if error is None:
        return None
    record = {"message": str(error), "type": type(error).__name__}
    for attr, key in (("code", "code"), ("path", "structural_path"),
                      ("offset", "offset")):
        value = getattr(error, attr, None)
        if value not in (None, ""):
            record[key] = value
    return record


def collect(tool="", operation="", identities=(), error=None, config=None,
            operations=None, stalls=None):
    """Everything the bundle will contain, as `{filename: text}`.

    Separated from `write()` so it can be tested without a zip, and so a
    caller that wants to show a user what is about to be sent can.

    `operations` is what the tool refused or failed at in this session, and
    `None` from a tool that keeps no such list.

    `stalls` carries **three** states and the difference between the last two
    is the whole reason it is not a plain list. `None` means the stall sampler
    was never armed, so nothing could have been seen; `()` means it was armed
    and saw nothing over its threshold; rows mean it saw something. A bundle
    that collapsed the first two would answer *was the window blocked?* with
    the same empty member either way, which is this file's own standing
    complaint about `operations.jsonl` committed a second time.
    """
    from . import captions, devlog, runid, version as version_mod
    now = time.time()
    ident = version_mod.identity()
    manifest = {
        "product": ident["product"],
        "tool": tool or ident["product"],
        "operation": operation,
        "run_id": runid.current(operation or "support bundle"),
        "run_inherited": runid.inherited(),
        "explorer_version": ident["explorer_version"],
        "sdk_version": ident["sdk_version"],
        "written_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        "contract": "src-support-bundle/1",
        "contains_game_data": False,
    }
    if "addon_version" in ident:                # an authoring build's own
        manifest["addon_version"] = ident["addon_version"]
    log_rows = [{"when": r.when, "category": r.category,
                 "message": redact(r.message), "detail": redact(r.detail)}
                for r in devlog.records()]
    # **A zero has two meanings and a reader cannot tell them apart.** Until
    # 2026-12-23 every bundle carried an empty `operations.jsonl`, because
    # nothing in the Explorer passed one. Somebody
    # reading a bundle sees an empty member and concludes *nothing happened*,
    # which is the `absence-is-not-measurement` defect committed inside the
    # file we ask testers to send us. So the manifest counts what each member
    # holds, and an empty one that is empty **by construction** says so.
    stall_rows = list(stalls or ())
    manifest["records"] = {
        "devlog": len(log_rows),
        "operations": len(operations or ()),
        "identities": len(identities or ()),
        "captions": len(captions.defect_lines()),
        "stalls": len(stall_rows),
    }
    manifest["empty_because"] = {} if operations else {
        "operations.jsonl":
            "this tool keeps no list of what it refused, so this member is "
            "empty in every bundle it writes. What the session did is in "
            "devlog.jsonl."
            if operations is None else
            "nothing was refused in this session. What it did is in "
            "devlog.jsonl.",
    }
    manifest["stall_sampler"] = "off" if stalls is None else "armed"
    if stalls is None:
        manifest["empty_because"]["stalls.json"] = (
            "the stall sampler was not armed for this run, so nothing could "
            "have been sampled. This is NOT a report that the window never "
            "stalled. Set SRC_EXPLORER_STALLPROBE before starting the "
            "Explorer to arm it.")
    elif not stall_rows:
        manifest["empty_because"]["stalls.json"] = (
            "the stall sampler was armed and recorded nothing: the GUI thread "
            "was never late by more than its threshold while this session "
            "ran. This one IS a measurement.")
    out = {
        "manifest.json": json.dumps(manifest, indent=1, sort_keys=True),
        "devlog.jsonl": _jsonl(log_rows),
        "operations.jsonl": _jsonl([_clean(o) for o in (operations or ())]),
        "identities.json": json.dumps(
            [identity_of(p) for p in (identities or ())], indent=1),
        "error.json": json.dumps(_clean(_error_record(error)), indent=1),
        "config.json": json.dumps(_clean(config or {}), indent=1,
                                  sort_keys=True),
        "environment.json": json.dumps(environment(), indent=1,
                                       sort_keys=True),
        "captions.json": json.dumps(
            [redact(line) for line in captions.defect_lines()], indent=1),
        # Redacted like every other text member, and for a sharper reason:
        # a stack is program text off this machine. `app/stallprobe.py`
        # already trims each frame to two path components; this is the second
        # pass, against the home directory and the user name.
        "stalls.json": json.dumps(_clean(stall_rows), indent=1),
    }
    return out


def write(path, **kw):
    """Write the archive. Returns `{path, bytes, over_target, files}`."""
    from . import devlog
    parts = collect(**kw)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in sorted(parts.items()):
            zf.writestr(name, text.encode("utf-8"))
    blob = buf.getvalue()
    # The size goes in the manifest, which means writing it twice — the first
    # pass is what measures the second. Cheap, and it makes the figure a
    # measurement rather than an estimate.
    manifest = json.loads(parts["manifest.json"])
    manifest["bundle_bytes"] = len(blob)
    manifest["over_target"] = len(blob) > TARGET_BYTES
    manifest["target_bytes"] = TARGET_BYTES
    parts["manifest.json"] = json.dumps(manifest, indent=1, sort_keys=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in sorted(parts.items()):
            zf.writestr(name, text.encode("utf-8"))
    blob = buf.getvalue()
    with open(path, "wb") as fh:
        fh.write(blob)
    result = {"path": path, "bytes": len(blob),
              "over_target": len(blob) > TARGET_BYTES,
              "files": sorted(parts)}
    devlog.log(devlog.SUPPORT,
               "diagnostic bundle written (%d bytes)" % len(blob),
               os.path.basename(path))
    return result


#: The container a diagnostic bundle travels in, and the file-chooser filter
#: for it.
#:
#: **Here rather than at the call site**, because `tools/layeraudit.py`
#: forbids an Explorer surface from naming a container or an extension and it
#: was right to: two `.zip` literals in `Explorer.export_diagnostics` were the
#: whole of that audit's remaining red, `INHERITED` in the suite's expected
#: register since 2026-08-25. The rule exists so a format's spelling has one
#: owner; a support bundle's format is `core.support`'s.
SUFFIX = ".zip"

#: `[(label, pattern)]`, in the shape `tkinter.filedialog` wants.
FILE_TYPES = (("Zip archive", "*" + SUFFIX),)


def default_name(tool="SRCExplorer"):
    return "%s-diagnostics-%s%s" % (
        tool, time.strftime("%Y%m%d-%H%M%S", time.gmtime()), SUFFIX)

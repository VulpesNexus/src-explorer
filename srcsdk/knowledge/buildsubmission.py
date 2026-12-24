"""Classify an unlisted build and export a path-free digest submission.

The report is a candidate for accession, not a source-image link or a claim
that a structurally valid program has unmodified instructions. Ambiguous
near-neighbors remain CANT_TELL. No game bytes or host paths are serialized.
"""
import collections
import hashlib
import io
import json
import os
import struct

from ..bin import container, discimage
from ..core import publication, title
from . import cdsector, heldbuilds
from ..core.counts import counted, plural

UNKNOWN_INTACT = "UNKNOWN_INTACT"
DAMAGED = "DAMAGED"
CANT_TELL = "CANT_TELL"
# The project's own public address. A release is published from it, so it is
# the one place a release may name the publishing account: `rcbuild` admits
# exactly this string and still refuses the account anywhere else.
REPOSITORY_URL = "https://github.com/VulpesNexus/src-explorer"
ISSUE_URL = REPOSITORY_URL + "/issues/new"
INVITATION = ("This looks like a build SRC does not know yet. Adding it "
              "would help everyone. Open an issue on the project's public "
              "GitHub repository and attach the submission report: " + ISSUE_URL)

Assessment = collections.namedtuple(
    "Assessment", "verdict evidence platform region serial title boot "
                  "boot_sha256 boot_size image_sha256 files closest",
    defaults=(None,))


def _digest(fh, size=None):
    h = hashlib.sha256()
    left = size
    while left is None or left > 0:
        block = fh.read((1 << 20) if left is None else min(1 << 20, left))
        if not block:
            break
        h.update(block)
        if left is not None:
            left -= len(block)
    if left:
        raise ValueError("a file ends before its declared extent")
    return h.hexdigest()


def _relative(raw):
    """A medium path only. Reject traversal, drive letters, and UNC names."""
    p = raw.replace("\\", "/")
    if p.startswith("//"):
        raise ValueError("absolute path in build")
    p = p.lstrip("/")
    bits = p.split("/")
    if (not p or any(b in ("", ".", "..") for b in bits)
            or ":" in p or p.startswith("//")):
        raise ValueError("invalid path in build")
    return "/" + p


def _folder_files(root):
    from ..core import corpus
    out = {}
    root_real = os.path.realpath(root)
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in corpus.RESERVED_DIRS
                         and not os.path.islink(os.path.join(base, d)))
        for name in sorted(names):
            real = os.path.join(base, name)
            if os.path.islink(real) or os.path.commonpath(
                    (root_real, os.path.realpath(real))) != root_real:
                raise ValueError("a build file is a symbolic link")
            rel = _relative(os.path.relpath(real, root))
            with io.open(real, "rb") as fh:
                out[rel] = (_digest(fh), os.path.getsize(real), real)
    return out


def _image_files(image):
    img = discimage.identify(image)
    walked = discimage.walk(img, fold=False)
    if not walked:
        raise ValueError("SRC cannot walk this image's filesystem")
    out = {}
    seen = set()
    with discimage.open_image(image) as fh:
        for name, size, where in walked:
            rel = _relative(name)
            if rel.upper() in seen:
                raise ValueError("duplicate image path")
            seen.add(rel.upper())
            fh.seek(discimage.data_offset(img, where))
            out[rel] = (_digest(fh, int(size)), int(size), None)
    with io.open(image, "rb") as fh:
        image_sha = _digest(fh)
    return img, out, image_sha


def _boot_path(files, folder, img):
    if img is not None and img.container == discimage.NDS:
        return "@arm9"  # ROM extent, never inserted into the FNT file list.
    if folder:
        named = title.boot_file(folder)
        if named:
            rel = _relative(os.path.relpath(named, folder))
            if rel.upper() == "/BOOT.BIN" and "/main.dol" in files:
                return "/main.dol"
            return next((p for p in files if p.upper() == rel.upper()), "")
    if img is not None:
        declared = (img.boot or "").replace("\\", "/").split(";")[0]
        declared = declared.rsplit(":", 1)[-1].lstrip("/")
        if img.platform == "gc":
            declared = "main.dol"
        elif img.platform == "xbox":
            declared = "default.xbe"
        elif img.platform == "x360":
            declared = "default.xex"
        elif img.platform == "psp":
            declared = "PSP_GAME/SYSDIR/EBOOT.BIN"
        return next((p for p in files if p.upper() == ("/" + declared).upper()), "")
    return ""


def _read_boot(path, folder, img):
    if not path:
        return b""
    if path == "@arm9" and img is not None:
        with discimage.open_image(img.path) as fh:
            head = fh.read(0x160)
            if len(head) != 0x160:
                return b""
            off, size = struct.unpack_from("<II", head, 0x20)[0], \
                struct.unpack_from("<I", head, 0x2C)[0]
            if not off or not size or off + size > img.size:
                return b""
            fh.seek(off)
            data = fh.read(size)
            return data if len(data) == size else b""
    if folder:
        with io.open(os.path.join(folder, path.lstrip("/").replace("/", os.sep)),
                     "rb") as fh:
            return fh.read()
    entry = next((e for e in discimage.walk(img, fold=False)
                  if ("/" + e[0].lstrip("/")).upper() == path.upper()), None)
    if entry is None:
        return b""
    with discimage.open_image(img.path) as fh:
        fh.seek(discimage.data_offset(img, entry[2]))
        blob = fh.read(int(entry[1]))
    return blob if len(blob) == int(entry[1]) else b""


def _executable(blob, platform):
    """Validate the executable header and every declared backed section."""
    if platform == "psp" and blob[:4] in (b"~PSP", b"~SCE"):
        from ..codecs import pspmodule
        mod = pspmodule.parse_module(blob)
        if mod.header.psp_size + mod.wrapper_size != len(blob):
            raise ValueError("encrypted EBOOT size word differs from file size")
        return "encrypted EBOOT header and size consistent; payload not decrypted"
    if platform == "gc" and not container.dol_sniff(blob):
        raise ValueError("DOL header or section extent is invalid")
    parsed = container.parse(blob, "boot executable")
    if platform == "ps2" and parsed.container != "ELF":
        raise ValueError("PS2 boot is not an ELF")
    if platform == "xbox" and parsed.container != "XBE":
        raise ValueError("Xbox boot is not an XBE")
    if platform == "gc" and parsed.container != "DOL":
        raise ValueError("GameCube executable is not a DOL")
    if not parsed.sections:
        raise ValueError("executable has no sections")
    for sec in parsed.sections:
        if sec.type != container.SHT_NOBITS and sec.size and (
                sec.off < 0 or sec.off + sec.size > len(blob)):
            raise ValueError("executable section exceeds file size")
    return "%s header and %d sections fit" % (parsed.container,
                                                 len(parsed.sections))


def _identity(files, boot, blob, folder, img, rows):
    platform = (img.platform if img is not None else "")
    serial = (img.serial if img is not None else "")
    region = (img.region if img is not None else "")
    if folder:
        head = blob[:4]
        platform = ("ps2" if head == b"\x7fELF" else
                    "xbox" if head == b"XBEH" else
                    "x360" if head == b"XEX2" else
                    "psp" if head in (b"~PSP", b"~SCE") else
                    "gc" if boot.lower().endswith(".dol") else "")
        if not platform:
            lowered = boot.lower()
            platform = ("ps2" if publication.catalogue_from_boot(
                boot.rsplit("/", 1)[-1]) else
                        "xbox" if lowered.endswith(".xbe") else
                        "psp" if lowered.endswith("/eboot.bin") else
                        "gc" if lowered.endswith(".dol") else "")
        if platform == "ps2":
            serial = publication.catalogue_from_boot(boot.rsplit("/", 1)[-1])
        elif platform == "psp":
            umd = next((p for p in files if p.upper() == "/UMD_DATA.BIN"), "")
            if umd:
                with io.open(files[umd][2], "rb") as fh:
                    serial = fh.read(32).split(b"|", 1)[0].decode("ascii", "ignore")
                serial = serial[:4] + "-" + serial[4:] if len(serial) == 9 else serial
        elif platform == "gc":
            header = os.path.join(folder, "boot.bin")
            if os.path.isfile(header):
                with io.open(header, "rb") as fh:
                    serial = fh.read(6).decode("ascii", "ignore")
        elif platform == "xbox":
            meta = discimage.xbe_identity(blob)
            serial = meta.get("catalog") or meta.get("title_id") or ""
            region = meta.get("region") or ""
        elif platform == "x360":
            meta = discimage.xex_identity(blob)
            serial = meta.get("catalog") or meta.get("title_id") or ""
            region = meta.get("region") or ""
    elif platform == "xbox" and blob:
        meta = discimage.xbe_identity(blob)
        serial = meta.get("catalog") or meta.get("title_id") or serial
        region = meta.get("region") or region
    elif platform == "x360" and blob:
        meta = discimage.xex_identity(blob)
        serial = meta.get("catalog") or meta.get("title_id") or serial
        region = meta.get("region") or region
    title_name = ""
    if folder and boot:
        try:
            matches = title.identify_path(os.path.join(
                folder, boot.lstrip("/").replace("/", os.sep)))
            certain = [m for m in matches if m.confidence in ("exact", "shape")]
            if len(certain) == 1:
                title_name = certain[0].title.name
        except Exception:  # An identification gap cannot certify a build.
            pass
    if title_name:
        short = {r.get("title") for r in rows if r.get("title") and
                 (title_name == r.get("title") or
                  title_name.startswith(r.get("title") + ":"))}
        if len(short) == 1:
            title_name = short.pop()
    # Shared assets identify a title only when the best match is unequivocal.
    if not title_name:
        scores = []
        for row in rows:
            if row.get("platform") != platform:
                continue
            ref = heldbuilds.files(row)
            same = sum(1 for p, (sha, size, _real) in files.items()
                       if p in ref and ref[p] == (sha[:16], size))
            scores.append((same, row.get("title") or ""))
        if scores:
            top = max(s for s, _t in scores)
            named = {t for s, t in scores if s == top and t}
            if top >= 10 and len(named) == 1:
                title_name = named.pop()
    if not region and serial:
        named = {r.get("region") or "" for r in rows
                 if r.get("platform") == platform and r.get("serial") == serial}
        if len(named) == 1:
            region = named.pop()
    if not region and serial and platform in ("ps2", "psp"):
        prefix = serial.split("-", 1)[0]
        named = {r.get("region") or "" for r in rows
                 if r.get("platform") == platform and
                 (r.get("serial") or "").split("-", 1)[0] == prefix}
        if len(named) == 1:
            region = named.pop()
    return platform, region, serial, title_name


def _closest(files, rows, platform, serial, title_name):
    scores = []
    for row in rows:
        if row.get("platform") != platform or (title_name and
                                               row.get("title") != title_name):
            continue
        ref = heldbuilds.files(row)
        shared = [p for p in files if p in ref]
        same = sum(ref[p] == (files[p][0][:16], files[p][1]) for p in shared)
        different = len(shared) - same
        missing = len([p for p in ref if p not in files])
        scores.append((same, -different, row, len(shared), different, missing))
    if not scores:
        return None
    scores.sort(key=lambda s: (s[0], s[1]), reverse=True)
    _same, _neg, row, shared, different, missing = scores[0]
    return row, _same, shared, different, missing


def _changed_file_checks(source, kind, files, nearest, boot):
    """Run available codecs on files that differ from the nearest held row.

    A parser refusal without a measured sibling result is uncertainty, not
    proof of damage. A file too large to parse here is also uncertainty when a
    codec claims it. Return ``(problem, explanation)`` or ``("", summary)``.
    """
    from .. import codecs
    from ..core import formats
    ref = heldbuilds.files(nearest) if nearest else {}
    changed = [(p, value) for p, value in files.items()
               if p != boot and ref.get(p) != (value[0][:16], value[1])]
    walked = None
    img = None
    checked = unclaimed = 0
    for p, (sha, size, real) in changed:
        if size > (32 << 20):
            known = formats.by_ext(os.path.splitext(p)[1].lower())
            if known is not None:
                return CANT_TELL, "%s is too large for a codec check" % p
            unclaimed += 1
            continue
        if kind == "folder":
            with io.open(real, "rb") as fh:
                blob = fh.read()
        else:
            if walked is None:
                img = discimage.identify(source)
                walked = {("/" + name.lstrip("/")).upper(): (n, where)
                          for name, n, where in discimage.walk(img, fold=False)}
            n, where = walked[p.upper()]
            with discimage.open_image(source) as fh:
                fh.seek(discimage.data_offset(img, where))
                blob = fh.read(int(n))
        if len(blob) != size:
            return DAMAGED, "%s could not be read to its declared size" % p
        codec = codecs.identify(path=p, blob=blob)
        if codec is None:
            unclaimed += 1
            continue
        try:
            obj = codec.parse(blob)
            verdict = codec.validate(obj)
        except Exception:  # A refusal may be a parser gap or damaged bytes.
            return CANT_TELL, "%s is refused by its codec" % p
        if not verdict.ok:
            return CANT_TELL, "%s fails its codec validation" % p
        checked += 1
    return "", "%s passed a codec; %d %s no codec check" % (
        counted(checked, "changed file"), unclaimed,
        plural(unclaimed, "has", "have"))


def assess(source, *, kind="folder", held=None, exclude_id=""):
    """Inspect all files. ``exclude_id`` is the leave-one-out test hook."""
    rows = [r for r in heldbuilds.rows(held) if r.get("id") != exclude_id]
    img = None
    image_sha = ""
    try:
        if kind == "disc":
            img, files, image_sha = _image_files(source)
            folder = ""
        elif kind == "folder":
            files = _folder_files(source)
            folder = source
        else:
            raise ValueError("source must be a folder or disc image")
    except (OSError, ValueError):
        return Assessment(DAMAGED, ("filesystem walk or file read failed",),
                          "", "", "", "", "", "", 0, "", {})
    boot = _boot_path(files, folder, img)
    blob = _read_boot(boot, folder, img)
    platform, region, serial, title_name = _identity(
        files, boot, blob, folder, img, rows)
    evidence = ["walked and hashed %s" % counted(len(files), "file")]
    raw_report = None
    if kind == "disc" and _raw_cd(source):
        raw_report = cdsector.verify_image(source)
        evidence.append("raw CD: %s checked; %s" % (
            counted(raw_report["sectors"], "sector"),
            "all sync, headers, EDC, and applicable P/Q ECC verified"
            if raw_report["status"] == "verified" else
            "sector %d: %s" % (raw_report["first_bad"], raw_report["reason"])))
    if img is not None and img.container == discimage.NDS:
        executable_ok = bool(blob and any(blob))
        evidence.append("DS header CRC valid, FNT walked, and ARM9 extent "
                        "fits ROM" if executable_ok else
                        "DS ARM9 extent is missing, empty, or unreadable")
    else:
        try:
            evidence.append(_executable(blob, platform))
            executable_ok = True
        except (ValueError, IndexError) as exc:
            evidence.append("boot executable refused: %s" % exc)
            executable_ok = False
    closest = _closest(files, rows, platform, serial, title_name)
    if closest:
        row, same, shared, different, missing = closest
        evidence.append("nearest held build: %d identical, %d different, %d "
                        "missing of %d shared file paths (%s)" % (
                            same, different, missing, shared,
                            row.get("serial") or "no serial"))
    else:
        row = None
    if not executable_ok and platform in ("ps2", "xbox", "gc", "psp", "ds"):
        verdict = DAMAGED
    elif (not executable_ok or not files or not platform or not region or
          not serial or not title_name):
        verdict = CANT_TELL
    elif raw_report and raw_report["status"] != "verified":
        verdict = (DAMAGED if raw_report["status"] == "failed" else
                   CANT_TELL)
    elif row and row.get("serial") == serial and closest[1] >= 4 and \
            closest[3] + closest[4] <= 3:
        evidence.append("same serial and only a few files differ; a genuine "
                        "revision and a damaged copy cannot be separated")
        verdict = CANT_TELL
    elif row and row.get("serial") == serial and closest[3] < max(
            8, int(0.05 * max(1, closest[2]))):
        verdict = CANT_TELL
    else:
        # An identified serial absent from the held rows, or a known serial
        # whose file differences are pervasive, is a candidate, subject to the
        # executable and filesystem checks above. Content is never certified.
        evidence.append("serial absent from held rows" if not any(
            r.get("serial") == serial and r.get("platform") == platform
            for r in rows) else "same-serial file differences are pervasive")
        verdict = UNKNOWN_INTACT
    if verdict == UNKNOWN_INTACT:
        problem, detail = _changed_file_checks(source, kind, files,
                                               row, boot)
        evidence.append(detail)
        if problem:
            verdict = problem
    safe_files = collections.OrderedDict(
        (p, (sha, size)) for p, (sha, size, _real) in sorted(files.items()))
    boot_sha, boot_size = ((_digest(io.BytesIO(blob)), len(blob))
                           if boot == "@arm9" else
                           safe_files.get(boot, ("", 0)))
    return Assessment(verdict, tuple(evidence), platform, region, serial,
                      title_name, boot, boot_sha, boot_size, image_sha,
                      safe_files, closest)


def _raw_cd(image):
    with discimage.open_image(image) as fh:
        return isinstance(fh, discimage.RawCdReader)


def report(assessment):
    """Only medium-relative names, lengths, and digests cross this boundary."""
    if assessment.verdict != UNKNOWN_INTACT:
        raise ValueError("only an unknown but intact build may be submitted")
    for field in (assessment.platform, assessment.region, assessment.serial,
                  assessment.title):
        if not field or any(c in field for c in "\\/\r\n"):
            raise ValueError("build identity contains a host path or is absent")
    return collections.OrderedDict([
        ("schema", "src-build-submission-v1"),
        ("platform", assessment.platform), ("region", assessment.region),
        ("serial", assessment.serial), ("title", assessment.title),
        ("boot", collections.OrderedDict([
            ("path", assessment.boot if assessment.boot == "@arm9" else
             _relative(assessment.boot).lstrip("/")),
            ("sha256", assessment.boot_sha256),
            ("size", assessment.boot_size),
            ("kind", "rom-region" if assessment.boot == "@arm9" else "file")])),
        ("image_sha256", assessment.image_sha256),
        ("files", [collections.OrderedDict([
            ("path", _relative(p).lstrip("/")), ("size", size),
            ("sha256", sha)])
            for p, (sha, size) in assessment.files.items()]),
    ])


def export(source, target, *, kind="folder", held=None, exclude_id=""):
    """Write JSON and adjacent short text, returning both output paths."""
    a = assess(source, kind=kind, held=held, exclude_id=exclude_id)
    data = report(a)
    target = os.path.abspath(target)
    if not target.lower().endswith(".json"):
        target += ".json"
    sidecar = os.path.splitext(target)[0] + ".txt"
    if os.path.exists(target) or os.path.exists(sidecar):
        raise FileExistsError("choose a new submission report name")
    text = ("SRC build submission\n%s · %s · %s · %s\n%d files\n"
            "Boot SHA-256: %s (%d bytes)\nImage SHA-256: %s\n\n%s\n"
            % (a.title, a.platform, a.region, a.serial, len(a.files),
               a.boot_sha256, a.boot_size, a.image_sha256 or "not an image",
               INVITATION))
    with io.open(target, "x", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    try:
        with io.open(sidecar, "x", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    except Exception:
        os.remove(target)
        raise
    return target, sidecar

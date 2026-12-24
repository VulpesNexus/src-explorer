r"""Write QT-THIRD-PARTY.txt and FFMPEG-FILE-NOTICES.txt from published sources.

    python tools/qt-ffmpeg/qtnotices.py qt SOURCES SBOMS OUT.txt
    python tools/qt-ffmpeg/qtnotices.py ffmpeg OUT.txt SOURCE [SOURCE ...]

Run it when the Qt or FFmpeg a release carries changes version, and read the
difference before committing it. Nothing here downloads anything.

`qt`: SOURCES holds the unpacked source archives of Qt and of Qt for Python
(`qtbase-everywhere-src-6.11.2` and so on); SBOMS holds the `*.spdx` files of
Qt's own binary packages for Windows (`sbom/qtbase-6.11.2.spdx` and so on, in
the 7z archives under `online/qtsdkrepository/` on download.qt.io). The bill of
materials says which third-party code each Qt library was built with, and the
source's `qt_attribution.json` files hold the copyright lines and name the
license texts. An entry of the bill with no attribution is an error, not a gap.

`ffmpeg`: every notice, in the libraries of the unpacked FFmpeg sources, that is
not FFmpeg's usual LGPL one. Stdlib only.
"""
import json
import os
import re
import sys
import textwrap

VERSION = "6.11.2"
#: What a release keeps of Qt, by the name the bill of materials gives it.
SHIPPED = {
    "Core": "Qt6Core.dll", "Gui": "Qt6Gui.dll", "Widgets": "Qt6Widgets.dll",
    "Svg": "Qt6Svg.dll", "OpenGL": "Qt6OpenGL.dll",
    "OpenGLWidgets": "Qt6OpenGLWidgets.dll",
    "Multimedia": "Qt6Multimedia.dll",
    "MultimediaWidgets": "Qt6MultimediaWidgets.dll",
    "Network": "Qt6Network.dll",
    "QWindowsIntegrationPlugin": "qwindows.dll",
    "QOffscreenIntegrationPlugin": "qoffscreen.dll",
    "QModernWindowsStylePlugin": "qmodernwindowsstyle.dll",
    "QSvgPlugin": "qsvg.dll", "QJpegPlugin": "qjpeg.dll",
    "QICOPlugin": "qico.dll", "QSvgIconPlugin": "qsvgicon.dll",
    "QFFmpegMediaPlugin": "ffmpegmediaplugin.dll",
    "QWindowsMediaPlugin": "windowsmediaplugin.dll",
    # Built into ffmpegmediaplugin.dll; the bill keeps it as its own package.
    "FFmpegMediaPluginImplPrivate": "ffmpegmediaplugin.dll",
}
#: What Qt's own entry does not say, or says of another version.
NOTES = {
    "extra-cmake-modules": "Build scripts. No code of theirs is in the "
                           "libraries.",
    "kwin": "Build scripts. No code of theirs is in the libraries.",
    "ffmpeg": "The version is the one the libraries report; Qt's entry still "
              "says 7.1.3. No file of FFmpeg 7.1.5 names the Mozilla Public "
              "License: its text is here because Qt's entry lists it. "
              "FFMPEG-FILE-NOTICES.txt holds the notices of FFmpeg's own "
              "files.",
    "ffmpeg-zlib": "Qt's build also links zlib 1.3.1 itself, copyright (C) "
                   "1995-2024 Jean-loup Gailly and Mark Adler, into "
                   "avcodec-61.dll and avformat-61.dll.",
}
#: What the FFmpeg libraries say of themselves (av_version_info).
FFMPEG_VERSION = "7.1.5"
FFMPEG_LIBRARIES = ("avcodec-61.dll, avformat-61.dll, avutil-59.dll, "
                    "swresample-5.dll, swscale-8.dll")
#: License texts this package carries as files of their own.
OWN_FILE = {"LGPL-2.1-or-later": "LGPL-2.1.txt"}
WIDTH = 78


def read(path):
    with open(path, encoding="utf-8-sig", newline=None) as fh:
        return fh.read()


def rule(title, char="="):
    return "%s\n%s\n%s" % (char * WIDTH, title, char * WIDTH)


def fold(label, text):
    lead = "  %-11s" % label
    return "\n".join(textwrap.wrap(text, WIDTH, initial_indent=lead,
                                   subsequent_indent=" " * len(lead),
                                   break_long_words=False,
                                   break_on_hyphens=False))


# ---------------------------------------------------------------------- Qt --
def bill(folder):
    """`{package id: {"name", "id", "version"}}` and `{package id: [ids]}`."""
    packages, needs = {}, {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".spdx") or name.endswith(".source.spdx"):
            continue
        text = read(os.path.join(folder, name))
        for block in re.split(r"\n(?=PackageName: )", text)[1:]:
            block = block.split("\nFileName:")[0]

            def field(pattern):
                found = re.search(pattern, block, re.M)
                return found.group(1).strip() if found else ""
            packages[field(r"^SPDXID: (.*)$")] = {
                "name": field(r"^PackageName: (.*)$"),
                "version": field(r"^PackageVersion: (.*)$"),
                "id": field(r"^\s+Id: (.*)$")}
        for a, b in re.findall(r"^Relationship: (\S+) DEPENDS_ON (\S+)", text,
                               re.M):
            needs.setdefault(a.split(":")[-1], []).append(b.split(":")[-1])
    return packages, needs


def in_the_build(folder):
    """`{attribution id: (version, {shipped files})}` the bill ties to them."""
    packages, needs = bill(folder)
    out, seen = {}, set()
    for key, package in packages.items():
        if package["name"] not in SHIPPED:
            continue
        seen.add(package["name"])
        todo, met = [key], {key}
        while todo:
            for other in needs.get(todo.pop(), ()):
                there = packages.get(other)
                if other in met or not there or there["name"] in SHIPPED:
                    continue
                met.add(other)
                todo.append(other)
                if there["id"]:
                    row = out.setdefault(there["id"], [there["version"], set()])
                    row[1].add(SHIPPED[package["name"]])
    lost = sorted(set(SHIPPED) - seen)
    if lost:
        raise SystemExit("the bill of materials has no package for %s"
                         % ", ".join(lost))
    return out


def attributions(sources):
    """`{id: entry}` of every `qt_attribution.json`, with where it lies."""
    out = {}
    for top in sorted(os.listdir(sources)):
        for here, dirs, names in os.walk(os.path.join(sources, top)):
            dirs[:] = sorted(d for d in dirs
                             if d not in ("tests", "examples", "doc"))
            for name in names:
                if name != "qt_attribution.json":
                    continue
                rows = json.loads(read(os.path.join(here, name)), strict=False)
                for row in rows if isinstance(rows, list) else [rows]:
                    row["_here"], row["_top"] = here, os.path.join(sources, top)
                    out.setdefault(row["Id"], row)
    return out


def texts_of(row):
    """`[(title, text)]`: the files the entry names, or Qt's own copy of each
    license it is under, which is what Qt's page for the entry shows."""
    named = row.get("LicenseFiles") or (
        [row["LicenseFile"]] if row.get("LicenseFile") else [])
    if named:
        return [(None, read(os.path.join(row["_here"], n))) for n in named]
    out = []
    for part in re.split(r" AND | OR ", row["LicenseId"]):
        if part in OWN_FILE:
            continue
        for path in (os.path.join(row["_here"], "LICENSE.%s.txt" % part),
                     os.path.join(row["_top"], "LICENSES", part + ".txt"),
                     os.path.join(row["_base"], "LICENSES", part + ".txt")):
            if os.path.isfile(path):
                out.append((part, read(path)))
                break
        else:
            raise SystemExit("no license text for %s (%s)" % (row["Id"], part))
    return out


QT_HEAD = """\
Third-party code in the Qt libraries of this package
====================================================

Qt %(v)s and Qt for Python %(v)s, 64-bit Windows.

SRC Explorer carries nine Qt libraries, nine Qt plugins, and the FFmpeg
libraries Qt Multimedia uses. Qt itself is under the GNU Lesser General Public
License, version 3 (LGPL-3.0.txt, with GPL-3.0.txt). It includes code by
others, under the licenses below. Part 1 lists each component, and part 2 holds
the license texts it names.

Acknowledgments some of these licenses ask for:

  * This software is based in part on the work of the Independent JPEG Group.
  * Portions of this software are copyright (c) 2026 The FreeType Project
    (https://freetype.org). All rights reserved.
  * This software uses code from Imlib2 (image scaling in Qt GUI).
  * The Public Suffix List inside Qt6Network.dll is under the Mozilla Public
    License 2.0. Its source form is src/3rdparty/libpsl in the qtbase source
    (THIRD-PARTY-SOURCE.txt) and https://publicsuffix.org/list/.

How the list was made
---------------------

Qt publishes a software bill of materials with its binary packages. It names,
for each library, the third-party code the library was built with. The Qt
libraries and plugins here were compared with the ones in those packages (Qt
%(v)s, Windows, MSVC 2022, 64-bit): apart from the Authenticode signature, they
are the same files, byte for byte. So the bill describes them, and every entry
it ties to them is below. (THIRD_PARTY_NOTICES.md states the one byte SRC
Explorer's own build then changes in some of them.)

Copyright lines and license texts are the ones in the Qt %(v)s source. Where
Qt names no text file for an entry, the text is Qt's copy of that license, which
is also what Qt's page shows: https://doc.qt.io/qt-6.11/licenses-used-in-qt.html
follows the newest 6.11 release, so some versions there are later than these.
"""

QT_ELSEWHERE = """\
Listed by Qt for these modules, and not in this package
-------------------------------------------------------

Qt's page also lists the following under the modules above. The bill of
materials ties none of them to the Windows files, and Qt describes each as used
on another system.
"""


def qt(sources, sboms, target):
    held, known = in_the_build(sboms), attributions(sources)
    base = next(os.path.join(sources, t) for t in os.listdir(sources)
                if t.startswith("qtbase"))
    for key in held:
        if key.split("-")[0] == "ffmpeg":
            held[key] = [FFMPEG_VERSION if key == "ffmpeg" else "",
                         {FFMPEG_LIBRARIES}]
    lost = sorted(set(held) - set(known))
    if lost:
        raise SystemExit("no qt_attribution.json entry for %s" % ", ".join(lost))
    numbers, bodies, entries = {}, [], []
    for key in sorted(held, key=lambda k: known[k]["Name"].lower()):
        row, (version, files) = known[key], held[key]
        row["_base"] = base
        refs = [OWN_FILE[p] for p in row["LicenseId"].split(" AND ")
                if p in OWN_FILE]
        for title, text in texts_of(row):
            text = "\n".join(l.rstrip() for l in text.strip("\n").splitlines())
            if text not in numbers:
                numbers[text] = len(numbers) + 1
                bodies.append([title or row["Name"], text])
            refs.append("[%d]" % numbers[text])
        copyright_ = row.get("Copyright") or ""
        if isinstance(copyright_, str):
            copyright_ = copyright_.splitlines()
        if row.get("CopyrightFile"):
            copyright_ = read(os.path.join(
                row["_here"], row["CopyrightFile"])).splitlines()
        copyright_ = [c.strip() for c in copyright_ if c.strip()] or [
            "none stated by Qt"]
        if version in ("", "unknown", VERSION):
            version = row.get("Version")
        name = row["Name"] + (" (code inside FFmpeg)"
                              if key.startswith("ffmpeg-") else "")
        lines = [name, fold("Version", version or "not stated by Qt"),
                 fold("In", ", ".join(sorted(files))),
                 fold("License", row["LicenseId"]),
                 fold("Text", ", ".join(refs))]
        lines += [fold("Copyright" if i == 0 else "", c)
                  for i, c in enumerate(copyright_)]
        if row.get("Homepage"):
            lines.append(fold("Home", row["Homepage"]))
        if key in NOTES:
            lines.append(fold("Note", NOTES[key]))
        entries.append("\n".join(lines))
    shiboken = next(
        r for r in [json.loads(read(os.path.join(
            sources, t, "sources", "shiboken6", "shibokenmodule", "files.dir",
            "shibokensupport", "signature", "qt_attribution.json")))
            for t in os.listdir(sources) if t.startswith("pyside")])
    where = next(os.path.join(sources, t, "sources", "shiboken6",
                              "shibokenmodule", "files.dir", "shibokensupport",
                              "signature")
                 for t in os.listdir(sources) if t.startswith("pyside"))
    text = read(os.path.join(where, shiboken["LicenseFile"])).strip("\n")
    bodies.append(["Python 3.7.0", "\n".join(
        l.rstrip() for l in text.splitlines())])
    entries.append("\n".join([
        "Python (parts copied into Qt for Python)",
        fold("Version", shiboken["Version"]),
        fold("In", "shiboken6.abi3.dll and Shiboken.pyd"),
        fold("License", shiboken["LicenseId"]),
        fold("Text", "[%d]" % len(bodies)),
        fold("Copyright", shiboken["Copyright"]),
        fold("Home", shiboken["Homepage"])]))
    modules = ("qtcore", "qtgui", "qtnetwork", "qtsvg", "qtmultimedia",
               "qtwidgets", "qtopengl")
    others = [r for k, r in known.items()
              if r.get("QDocModule") in modules and k not in held
              and "tools" not in (r.get("QtParts") or ())]
    out = [QT_HEAD % {"v": VERSION}, rule("Part 1: components"), "",
           "\n\n".join(entries), "", QT_ELSEWHERE,
           "\n".join("  * %s: %s." % (r["Name"], " ".join(
               (r.get("QtUsage") or "").split(". ")[0].rstrip(".").split()))
               for r in sorted(others, key=lambda r: r["Name"].lower())), "",
           rule("Part 2: license texts"), ""]
    for i, (title, text) in enumerate(bodies, 1):
        out += [rule("[%d] %s" % (i, title), "-"), "", text, ""]
    write(target, "\n".join(out))
    print("%d components, %d texts, %d listed for other systems"
          % (len(entries), len(bodies), len(others)))


# ------------------------------------------------------------------ FFmpeg --
LIBRARIES = ("compat", "libavcodec", "libavformat", "libavutil",
             "libswresample", "libswscale")
OTHER_CPU = {"aarch64", "arm", "loongarch", "mips", "ppc", "riscv", "wasm",
             "tests", "bfin", "android", "metal", "cuda"}
GRANT = re.compile(
    r"redistribution and use|permission to use, copy|permission is hereby "
    r"granted|provided 'as-is'|independent jpeg group|boost software license|"
    r"public domain|permission is granted|bsd licen[sc]e", re.I)
#: Wrappers around libraries neither build has.
NOT_BUILT = re.compile(r"libavcodec/lib|cuda|opencl|kperf|_gpl\.")

FFMPEG_HEAD = """\
Notices inside FFmpeg's own source files
========================================

SRC Explorer carries two builds of FFmpeg: the libraries Qt Multimedia uses
(FFmpeg 7.1.5) and tools/ffmpeg/ffmpeg.exe (FFmpeg 9.0.2). Both are under the
GNU Lesser General Public License, version 2.1 or later (LGPL-2.1.txt). Some of
FFmpeg's files came from other projects and carry a notice of their own, which
asks to be reproduced with the binaries. These are those notices, copied from
the sources of both versions, each with the files that carry it.

The list covers the C and x86 assembly files of libavcodec, libavformat,
libavutil, libswresample, and libswscale. It leaves out libavfilter: Qt's build
has none, and no filter in ffmpeg.exe comes from a file with such a notice.
Which of the files below a build uses depends on its components, so the list may
name more than either build holds.
"""


def comments(text):
    """The comment blocks of a C or NASM file, without their markers."""
    for found in re.finditer(r"/\*.*?\*/|(?:^[ \t]*(?://|;)[^\n]*\n)+", text,
                             re.S | re.M):
        lines = []
        for line in found.group(0).splitlines():
            line = re.sub(r"^\s*(?:/\*+|\*+/|\*(?!/)|//+|;+\*?)", "", line)
            line = re.sub(r"\*+/\s*$", "", line).rstrip()
            lines.append(line)
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        yield textwrap.dedent("\n".join(lines))


def ffmpeg(target, sources):
    found = {}
    for source in sources:
        version = read(os.path.join(source, "RELEASE")).strip()
        for lib in LIBRARIES:
            for here, dirs, names in os.walk(os.path.join(source, lib)):
                dirs[:] = sorted(d for d in dirs if d not in OTHER_CPU)
                for name in sorted(names):
                    path = os.path.join(here, name)
                    rel = os.path.relpath(path, source).replace(os.sep, "/")
                    if not name.endswith((".c", ".h", ".asm")) \
                            or NOT_BUILT.search(rel):
                        continue
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        text = fh.read()
                    for block in comments(text):
                        key = " ".join(block.split())
                        if GRANT.search(key) and len(key) > 60:
                            row = found.setdefault(key, [block, {}])
                            row[1].setdefault(rel, []).append(version)
    out = [FFMPEG_HEAD]
    every = len(sources)
    for block, files in sorted(found.values(), key=lambda r: min(r[1])):
        names = ", ".join(
            rel if len(v) == every else "%s (%s)" % (rel, ", ".join(v))
            for rel, v in sorted(files.items()))
        out += ["-" * WIDTH, "\n".join(textwrap.wrap(
            names, WIDTH, break_long_words=False, break_on_hyphens=False)),
            "-" * WIDTH, "", block, ""]
    write(target, "\n".join(out))
    print("%d notices in %d files" % (len(found), len(
        {f for _b, fs in found.values() for f in fs})))


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text.rstrip("\n") + "\n")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "qt":
        qt(*sys.argv[2:])
    elif len(sys.argv) > 3 and sys.argv[1] == "ffmpeg":
        ffmpeg(sys.argv[2], sys.argv[3:])
    else:
        raise SystemExit(__doc__)

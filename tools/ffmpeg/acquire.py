r"""Build, verify, and install the FFmpeg that SRC releases ship.

    python tools/ffmpeg/acquire.py --check
    python tools/ffmpeg/acquire.py --build --msys2 DIR [--work DIR] [--repin]

The repository never holds `ffmpeg.exe` (`Software/.gitignore`); this script is
how a checkout gets one, from unmodified FFmpeg source, the same way every time.

`--check` verifies the `ffmpeg.exe` beside this file: its SHA-256 equals
`BINARY_SHA256`, `srcsdk.core.ffmpeg.bundle_problems` finds nothing (LGPL by
`-buildconf` and `-L`, every required component present), and its `-buildconf`
and `-L` equal the records `ffmpeg-buildconf.txt` and `ffmpeg-L.txt`. Exit 0
when all hold, 1 otherwise, with one line per finding.

`--build` downloads `SOURCE_URL`, refuses it unless its SHA-256 is
`SOURCE_SHA256`, unpacks it in an ASCII-only work folder, runs `build.sh` there
in an MSYS2 UCRT64 shell (`--msys2` names the folder holding `usr/bin/bash.exe`;
or set `SRC_MSYS2`), and checks the result as `--check` does. It installs the
executable beside this file only when its SHA-256 is `BINARY_SHA256`; with
`--repin` it installs a different one and prints the hash to pin, for a
deliberate toolchain or version change. The work folder is deleted afterwards
unless `--keep` is given.

No window opens: every child runs with `CREATE_NO_WINDOW`. Stdlib only.
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOFTWARE = os.path.dirname(os.path.dirname(HERE))

VERSION = "9.0.2"
SOURCE_URL = "https://ffmpeg.org/releases/ffmpeg-%s.tar.xz" % VERSION
SOURCE_SHA256 = (
    "8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e")
#: The executable `build.sh` produced from that source with the toolchain the
#: README names. A different GCC or binutils gives different bytes.
BINARY_SHA256 = (
    "6791c45adde1314369162cb2cf57387ef25dd9ae01a1e30b5d38b9bea08f5102")

EXE = os.path.join(HERE, "ffmpeg.exe")
RECORDS = (("-buildconf", "ffmpeg-buildconf.txt"), ("-L", "ffmpeg-L.txt"))
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) \
    if os.name == "nt" else 0


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _sdk_ffmpeg():
    if SOFTWARE not in sys.path:
        sys.path.insert(0, SOFTWARE)
    from srcsdk.core import ffmpeg
    return ffmpeg


def info(exe, flag):
    """`exe -hide_banner flag`'s standard output, as text with LF endings."""
    done = subprocess.run([exe, "-hide_banner", flag], capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=60,
                          creationflags=NO_WINDOW)
    return done.stdout.decode("utf-8", "replace").replace("\r\n", "\n")


def findings(exe, pinned=True):
    """Everything wrong with `exe` as SRC's release copy; `[]` when nothing."""
    if not os.path.isfile(exe):
        return ["%s does not exist; run --build" % os.path.basename(exe)]
    out = []
    got = sha256(exe)
    if pinned and got != BINARY_SHA256:
        out.append("SHA-256 %s is not the pinned %s" % (got, BINARY_SHA256))
    out += _sdk_ffmpeg().bundle_problems(exe)
    for flag, name in RECORDS:
        path = os.path.join(HERE, name)
        try:
            with open(path, encoding="utf-8", newline="") as fh:
                want = fh.read().replace("\r\n", "\n")
        except OSError:
            out.append("%s is missing" % name)
            continue
        if info(exe, flag) != want:
            out.append("%s differs from the executable's %s" % (name, flag))
    return out


def build(msys2, work=None, keep=False, repin=False):
    bash = os.path.join(msys2, "usr", "bin", "bash.exe")
    if not os.path.isfile(bash):
        raise SystemExit("REFUSED: %s holds no usr/bin/bash.exe; name an "
                         "MSYS2 folder with --msys2" % msys2)
    work = os.path.abspath(work or tempfile.mkdtemp(prefix="srcffmpeg-"))
    if not work.isascii():
        raise SystemExit("REFUSED: the work folder must be ASCII-only "
                         "(native build tools fail otherwise); name one with "
                         "--work")
    os.makedirs(work, exist_ok=True)
    try:
        tarball = os.path.join(work, "ffmpeg-%s.tar.xz" % VERSION)
        print("downloading %s" % SOURCE_URL, flush=True)
        with urllib.request.urlopen(SOURCE_URL, timeout=120) as r, \
                open(tarball, "wb") as fh:
            shutil.copyfileobj(r, fh)
        got = sha256(tarball)
        if got != SOURCE_SHA256:
            raise SystemExit("REFUSED: the source's SHA-256 is %s, not %s"
                             % (got, SOURCE_SHA256))
        shutil.copy2(os.path.join(HERE, "build.sh"),
                     os.path.join(work, "build.sh"))
        script = ("tar -xf ffmpeg-%s.tar.xz && sh ./build.sh ffmpeg-%s "
                  "\"$PWD/ffmpeg.exe\"" % (VERSION, VERSION))
        env = dict(os.environ, MSYSTEM="UCRT64", CHERE_INVOKING="1")
        print("building in %s (several minutes)" % work, flush=True)
        with open(os.path.join(work, "build.log"), "wb") as log:
            code = subprocess.call([bash, "-lc", script], cwd=work, env=env,
                                   stdin=subprocess.DEVNULL, stdout=log,
                                   stderr=subprocess.STDOUT,
                                   creationflags=NO_WINDOW)
        built = os.path.join(work, "ffmpeg.exe")
        if code != 0 or not os.path.isfile(built):
            raise SystemExit("REFUSED: the build failed (exit %d); see "
                             "build.log in %s (kept)" % (code, work))
        got = sha256(built)
        print("built ffmpeg.exe, %d bytes, SHA-256 %s"
              % (os.path.getsize(built), got))
        problems = _sdk_ffmpeg().bundle_problems(built)
        if problems:
            raise SystemExit("REFUSED: " + "; ".join(problems))
        if got != BINARY_SHA256 and not repin:
            raise SystemExit("REFUSED: SHA-256 %s is not the pinned %s. A "
                             "different toolchain gives different bytes; pass "
                             "--repin to install it and pin the new hash"
                             % (got, BINARY_SHA256))
        shutil.copy2(built, EXE)
        if got != BINARY_SHA256:
            print("REPIN: set BINARY_SHA256 = %r and regenerate %s"
                  % (got, ", ".join(n for _f, n in RECORDS)))
            for flag, name in RECORDS:
                with open(os.path.join(HERE, name), "w", encoding="utf-8",
                          newline="\n") as fh:
                    fh.write(info(EXE, flag))
        print("installed tools/ffmpeg/ffmpeg.exe")
    except BaseException:
        keep = True
        raise
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--build", action="store_true")
    ap.add_argument("--msys2", default=os.environ.get("SRC_MSYS2", ""))
    ap.add_argument("--work")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--repin", action="store_true")
    args = ap.parse_args(argv)
    if args.build:
        if not args.msys2:
            ap.error("--build needs --msys2 DIR (or SRC_MSYS2)")
        build(args.msys2, args.work, args.keep, args.repin)
    found = findings(EXE)
    for line in found:
        print("FINDING %s" % line)
    print("tools/ffmpeg/ffmpeg.exe %s" % ("OK" if not found else "REFUSED"))
    return 0 if not found else 1


if __name__ == "__main__":
    sys.exit(main())

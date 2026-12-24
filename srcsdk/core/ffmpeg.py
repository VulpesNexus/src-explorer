"""
srcsdk.core.ffmpeg — the one owner of the external decoder.

    if ffmpeg.can_decode("wmav2"):
        pcm = ffmpeg.decode(asf_bytes, decoder="wmav2")   # -> Decoded
    else:
        print(ffmpeg.refusal("wmav2"))                    # a sentence, never a crash

**Why an external program, and why only one module may run it.** The
rule (2026-10-23) is that every sound in the corpus gets the same features:
it plays in SRC Explorer and exports as WAV, whatever its codec. Five of the
corpus's codecs are compressed formats this project does not decode and
should not reimplement — WMA (v2 and Pro), Sony ATRAC3 and ATRAC3plus,
Xbox 360 XMA, and Dolby AC-3. FFmpeg decodes every one of them. It is run
as a separate program and never linked. A release ships one copy of its own,
a minimal LGPL build made from unmodified FFmpeg source with only the
components below (`tools/ffmpeg/README.md` holds the version, configure line
and source); the repository never holds the binary, and
`tools/ffmpeg/acquire.py` rebuilds and verifies it.

The release copy is held to `bundle_problems()`: it must say it is LGPL
(`-L`, `-buildconf`: no `--enable-gpl`, `--enable-nonfree` or
`--enable-version3`), and it must carry every component in `REQUIRED`.
`srcsdk.tools.rcbuild` refuses a release whose copy fails either.

Everything that touches that program goes through here: where it is, whether
it has a given decoder, what version it is, and how bytes go in and samples
come out. A codec asks this module and never spells a command line of its
own, so there is one place that knows the arguments, one place that sets
the no-window flag, and one refusal sentence for a machine without FFmpeg.

Where FFmpeg is looked for, first answer wins
---------------------------------------------
1. **`SRC_FFMPEG`**, the path of the executable. A value that names no file
   is a mistake worth stating, so it is a refusal — never a silent fall back
   to some other binary the user did not choose.
2. **A release copy**: `tools/ffmpeg/ffmpeg.exe` (`ffmpeg` elsewhere) beside
   the SDK — next to the folder holding the `srcsdk` package, and, in a
   frozen build, next to the executable. Derived from this file's own
   location; this module holds no absolute path.
3. **`PATH`** (`shutil.which`).

`tools.media` (an MPEG-2 remux that SRC Explorer does not use) predates this
module and keeps its own `FFMPEG`/`PATH` lookup; folding it in is an
integration step, not done here.

How bytes go through
--------------------
Bytes (or a file read in chunks) are written to FFmpeg's **stdin** and a WAV
is read from its **stdout**: no temporary file, no path handed to FFmpeg,
so the workspace's non-ASCII folder names never reach a program that might
read them in the ANSI code page. The output is always 16-bit PCM
(`-c:a pcm_s16le`) at the decoder's own rate and channel count — nothing
is resampled or remixed — and the WAV header FFmpeg writes is how the
caller learns that rate and count, so they are FFmpeg's statement and can
be checked against what the container declared. Every run has a timeout
and, on Windows, `CREATE_NO_WINDOW`, so no console ever appears.

The refusal
-----------
`refusal(decoder)` is `""` when the decoder is usable and otherwise one
sentence a person can act on: FFmpeg not found (and the three places
looked), `SRC_FFMPEG` naming nothing, or an FFmpeg without that decoder
(and which build it is). Codecs put it in `AudioTrack.note` with
`decodable=False`, so the Explorer lists the sound and says why it is
silent rather than failing.

Provenance
----------
`provenance()` reports the version line, the compiler line and the
`--enable-*` configuration of the FFmpeg in use, and how it was found. Measured
on the development machine (2026-10-23, observed): `ffmpeg version
2021-12-23-git-60ead5cd68-essentials_build-www.gyan.dev`, with decoders
`wmav1`, `wmav2`, `wmapro`, `atrac3`, `atrac3p`, `xma1`, `xma2`, `ac3`.
The release copy since then (observed the same day): `ffmpeg version
9.0.2-srcsdk-lgpl`, 6,233,600 bytes against that build's 77,547,520. Its
decodes equal a GPL 9.0.2 build's byte for byte (153 tracks and 4 poster
frames over 23 corpus files, six formats); against the 2021 build, the
float decoders differ by at most 1 in some samples (3,144 of 10,838,016 on
one WMA), same lengths and formats, because 9.0.2's decoders return
slightly different floats, while the rounding to 16 bits is unchanged.

Drills (2026-10-23, `tools/drill.py`, each restored and hash-checked):
`_wav_split` reading the channel count from the fmt chunk's byte-rate field
turned `srcsdk.tests.test_ffmpeg` red (round trip `(88200, 22050, 0) != (2,
22050, 3000)`); `_pipe` put back to `Popen.communicate` beside the feeder
thread turned the long-input test red (the completeness guard: *ffmpeg
stopped reading after 4194304 bytes*); `locate` falling through to PATH when
`SRC_FFMPEG` names nothing turned the wrong-`SRC_FFMPEG` test red. All green
as written.

Stdlib-only.
"""
import os
import shutil
import struct
import subprocess
import sys
import threading
import time

from . import decodecontrol

#: The environment variable that names the executable.
ENV = "SRC_FFMPEG"

#: Where a release ships its copy, relative to the folder beside the SDK.
RELEASE_PARTS = ("tools", "ffmpeg")

#: Process creation flag that keeps a console window from appearing.
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

#: Default timeout: a floor plus a generous allowance per input megabyte.
TIMEOUT_FLOOR = 60.0
TIMEOUT_PER_MB = 2.0

#: How much of a file one stdin write carries.
CHUNK = 1 << 20

#: What SRC asks of an FFmpeg, by the `-h <kind>=<name>` kind that names it.
#: Read off the callers (2026-10-23): the decoders are the ones the codecs
#: name (`asf`/`xwb` WMA tags, `riff` ATRAC, `xwbx360` XMA, `iec61937` AC-3,
#: the `pcm_s16le` round trip, and `wmv3` for the `.xmv` poster frame); the
#: demuxers are the `input_format`s they pass (`asf_o`, `wav`, `ac3`) plus
#: `spdif`, which `test_iec61937` uses as an oracle; the muxers, encoders and
#: filters are what `decode` and `frame` spell, plus the ones FFmpeg inserts
#: itself to convert sample and pixel formats (`aresample`, `scale`).
#: `decoders` is checked against the `-decoders` listing `can_decode` reads.
REQUIRED = (
    ("decoder", ("ac3", "atrac3", "atrac3plus", "pcm_s16le", "wmalossless",
                 "wmapro", "wmav1", "wmav2", "wmv3", "xma1", "xma2")),
    ("demuxer", ("ac3", "asf", "asf_o", "spdif", "wav")),
    ("muxer", ("ac3", "image2pipe", "wav")),
    ("encoder", ("pam", "pcm_s16le")),
    ("filter", ("aresample", "scale", "thumbnail")),
    ("protocol", ("file", "pipe")),
)

#: Configure switches that make a copy something other than LGPL v2.1+.
NOT_LGPL = ("--enable-gpl", "--enable-nonfree", "--enable-version3",
            "--enable-libx264", "--enable-libx265")


class FFmpegUnavailable(Exception):
    """FFmpeg, or the decoder asked for, is not usable here. `str()` is the
    refusal sentence."""


class FFmpegError(Exception):
    """FFmpeg ran and failed. Carries what it said.

    `partial` is the `Decoded` of what it gave before it stopped, or None.
    It looks like a whole short sound, so only a caller that says it is not
    may use it (`core.decoders.decode(partial=True)`).
    """

    partial = None


# ------------------------------------------------------------ locating ----
class Located(object):
    """Where FFmpeg is, how it was found, or why it was not."""

    __slots__ = ("path", "how", "problem")

    def __init__(self, path="", how="", problem=""):
        self.path = path
        self.how = how
        self.problem = problem

    @property
    def ok(self):
        return bool(self.path) and not self.problem

    def __repr__(self):
        return "Located(%s)" % (self.how if self.ok else "absent")


def _exe_name():
    return "ffmpeg.exe" if sys.platform.startswith("win") else "ffmpeg"


def release_candidates():
    """The release-layout paths, in order. Derived, never spelled."""
    here = os.path.dirname(os.path.abspath(__file__))       # .../srcsdk/core
    beside_sdk = os.path.dirname(os.path.dirname(here))     # holds srcsdk/
    roots = [beside_sdk]
    if getattr(sys, "frozen", False):
        roots.append(os.path.dirname(os.path.abspath(sys.executable)))
    out = []
    for root in roots:
        path = os.path.join(root, *(RELEASE_PARTS + (_exe_name(),)))
        if path not in out:
            out.append(path)
    return out


def locate():
    """`Located`: the first of `SRC_FFMPEG`, a release copy, `PATH`."""
    configured = os.environ.get(ENV, "")
    if configured:
        if os.path.isfile(configured):
            return Located(configured, ENV)
        return Located("", ENV, (
            "%s names %s, which is not a file. Point it at an ffmpeg "
            "executable, or clear it so SRC looks beside the SDK and on PATH."
            % (ENV, configured)))
    for path in release_candidates():
        if os.path.isfile(path):
            return Located(path, "release copy")
    found = shutil.which("ffmpeg")
    if found:
        return Located(found, "PATH")
    return Located("", "", (
        "FFmpeg was not found, so this sound is listed but cannot be "
        "played or exported as WAV. SRC comes with a copy, %s beside the "
        "program: unpack SRC again to get it back, or set %s to another "
        "ffmpeg.exe."
        % (os.sep.join(RELEASE_PARTS + (_exe_name(),)), ENV)))


def available():
    return locate().ok


# ------------------------------------------------------------ running -----
def _popen_kw():
    kw = {}
    if sys.platform.startswith("win"):
        kw["creationflags"] = CREATE_NO_WINDOW
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kw["startupinfo"] = si
    return kw


def _image(path):
    """The `executable=` that starts `path`: the program named on its own.

    **Not only the command line** (measured 2026-12-04). Started as
    `subprocess.run([path, ...])`, Windows reads the program out of the
    command line and refuses it with error 206, *The filename or extension is
    too long*, once its full path reaches 260 characters, long paths enabled
    and the process long-path aware or not: a release unpacked 236 characters
    deep put `tools/ffmpeg/ffmpeg.exe` at 260 and could not start it. Named
    as the application as well, the same file starts at every length
    measured (255 to 262, and from a folder of 300). A bare name keeps the
    command line alone, because the application name is never searched for
    on PATH; a path with a folder resolves the same way either way.
    """
    return path if os.path.dirname(path) else None


def _run_info(path, args, timeout=30.0):
    """Run FFmpeg for a listing (`-version`, `-decoders`); text or raise."""
    try:
        proc = subprocess.run([path, "-hide_banner"] + list(args),
                              executable=_image(path),
                              stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=timeout, **_popen_kw())
    except subprocess.TimeoutExpired:
        raise FFmpegError("ffmpeg %s did not answer within %d seconds"
                          % (" ".join(args), timeout))
    except OSError as exc:
        raise FFmpegError("ffmpeg could not be started: %s" % exc)
    return (proc.stdout or b"").decode("utf-8", "replace")


_CACHE = {}


def _stamp(path):
    try:
        st = os.stat(path)
        return (path, st.st_size, int(st.st_mtime))
    except OSError:
        return (path, 0, 0)


def decoders():
    """`frozenset` of decoder names the located FFmpeg has. Empty when absent.

    Read once per executable (keyed by path, size and mtime) from
    `ffmpeg -decoders`, so asking costs one process per session.
    """
    loc = locate()
    if not loc.ok:
        return frozenset()
    return _decoders_of(loc.path)


def _decoders_of(path):
    key = ("decoders",) + _stamp(path)
    if key not in _CACHE:
        names = set()
        try:
            text = _run_info(path, ["-decoders"])
        except FFmpegError:
            text = ""
        started = False
        for line in text.splitlines():
            if line.strip().startswith("------"):
                started = True
                continue
            parts = line.split()
            if started and len(parts) >= 2 and len(parts[0]) == 6:
                names.add(parts[1])
        _CACHE[key] = frozenset(names)
    return _CACHE[key]


#: What `ffmpeg -h <kind>=<name>` prints when it has no such component, per
#: kind (FFmpeg 9.0.2's `fftools/opt_common.c`, observed against the built
#: copy). Anything else is the component's own help, so it exists.
_ABSENT = ("not recognized by FFmpeg", "Unknown format", "Unknown filter",
           "Unknown protocol", "Unknown bitstream filter")


def _has(path, kind, name):
    """Whether the FFmpeg at `path` has the `kind` component `name`."""
    if kind == "decoder":
        return name in _decoders_of(path)
    try:
        text = _run_info(path, ["-h", "%s=%s" % (kind, name)])
    except FFmpegError:
        return False
    return bool(text.strip()) and not any(a in text for a in _ABSENT)


def bundle_problems(path=None):
    """Why the FFmpeg at `path` (default: the located one) may not ship with
    SRC, one sentence each; `[]` when it may. The refusal the release uses.

    Two witnesses for the license, so a copy cannot pass on one reading:
    `-buildconf` must name `--disable-gpl` and none of `NOT_LGPL`, and `-L`
    must state the GNU Lesser General Public License, version 2.1. Then every
    component in `REQUIRED` must be present.
    """
    if path is None:
        loc = locate()
        if not loc.ok:
            return [loc.problem]
        path = loc.path
    if not os.path.isfile(path):
        return ["%s is not a file" % os.path.basename(path)]
    problems = []
    try:
        conf = _run_info(path, ["-buildconf"])
        notice = _run_info(path, ["-L"])
    except FFmpegError as exc:
        return [str(exc)]
    switches = conf.split()
    if "--disable-gpl" not in switches:
        problems.append("its -buildconf does not name --disable-gpl, so it "
                        "does not state that it is an LGPL build")
    for bad in NOT_LGPL:
        if any(s == bad or s.startswith(bad + "=") for s in switches):
            problems.append("its -buildconf names %s, which makes it "
                            "something other than LGPL v2.1+" % bad)
    flat = " ".join(notice.split())
    if "GNU Lesser General Public License" not in flat \
            or "version 2.1" not in flat:
        problems.append("its -L does not state the GNU Lesser General Public "
                        "License, version 2.1")
    for kind, names in REQUIRED:
        missing = [n for n in names if not _has(path, kind, n)]
        if missing:
            problems.append("it has no %s %s" % (
                kind + ("s" if len(missing) > 1 else ""), ", ".join(missing)))
    return problems


def can_decode(decoder):
    return refusal(decoder) == ""


def refusal(decoder=None):
    """`""` when `decoder` (or FFmpeg itself, if None) is usable; else why."""
    loc = locate()
    if not loc.ok:
        return loc.problem
    if decoder and decoder not in decoders():
        info = provenance()
        return ("The FFmpeg found (%s, %s) has no '%s' decoder, so this "
                "sound cannot be decoded. Use an FFmpeg build that includes "
                "it and point %s at it."
                % (info.get("version", "unknown version"), loc.how, decoder,
                   ENV))
    return ""


def provenance():
    """`{"version", "built_with", "configuration", "how"}` of the FFmpeg in use,
    or `{"how": "", "problem": sentence}`. The path itself is left out on
    purpose: provenance travels into records, and a path names a machine."""
    loc = locate()
    if not loc.ok:
        return {"how": "", "problem": loc.problem}
    key = ("version",) + _stamp(loc.path)
    if key not in _CACHE:
        try:
            text = _run_info(loc.path, ["-version"])
        except FFmpegError as exc:
            text = ""
            _CACHE[key] = {"how": loc.how, "problem": str(exc)}
            return dict(_CACHE[key])
        info = {"how": loc.how, "version": "", "built_with": "",
                "configuration": ""}
        for line in text.splitlines():
            if line.startswith("ffmpeg version ") and not info["version"]:
                info["version"] = line.split(" Copyright", 1)[0][
                    len("ffmpeg version "):].strip()
            elif line.startswith("built with ") and not info["built_with"]:
                info["built_with"] = line[len("built with "):].strip()
            elif line.startswith("configuration:"):
                info["configuration"] = line[len("configuration:"):].strip()
        _CACHE[key] = info
    return dict(_CACHE[key])


# ------------------------------------------------------------ decoding ----
class Decoded(object):
    """16-bit interleaved PCM as FFmpeg produced it, and what it said."""

    __slots__ = ("pcm", "channels", "sample_rate", "log", "command")

    def __init__(self, pcm, channels, sample_rate, log="", command=()):
        self.pcm = pcm                  # bytes, s16le interleaved
        self.channels = channels
        self.sample_rate = sample_rate
        self.log = log
        self.command = tuple(command)

    @property
    def frames(self):
        return len(self.pcm) // (2 * max(1, self.channels))

    @property
    def duration(self):
        return self.frames / float(self.sample_rate or 1)

    def __repr__(self):
        return "Decoded(%d frames, %d Hz, %d ch)" % (
            self.frames, self.sample_rate, self.channels)


def _wav_split(blob):
    """`(channels, rate, bits, pcm)` from a WAV FFmpeg wrote to a pipe.

    On a pipe FFmpeg cannot seek back to fill in sizes, so the RIFF and data
    sizes may be 0 or 0xFFFFFFFF; the data chunk is taken to run to the end.
    """
    if len(blob) < 12 or blob[:4] not in (b"RIFF", b"RF64") \
            or blob[8:12] != b"WAVE":
        raise FFmpegError("ffmpeg's output is not a WAV (%d bytes, begins %s)"
                          % (len(blob), blob[:12].hex(" ")))
    pos = 12
    fmt = None
    while pos + 8 <= len(blob):
        cid = blob[pos:pos + 4]
        (size,) = struct.unpack_from("<I", blob, pos + 4)
        if cid == b"fmt ":
            fmt = struct.unpack_from("<HHIIHH", blob, pos + 8)
        elif cid == b"data":
            if fmt is None:
                raise FFmpegError("ffmpeg's WAV has data before its format")
            _tag, channels, rate, _byte_rate, _align, bits = fmt
            return channels, rate, bits, blob[pos + 8:]
        pos += 8 + size + (size & 1)
    raise FFmpegError("ffmpeg's WAV has no data chunk")


def _feeder(stdin, source, state):
    """Write `source` to FFmpeg's stdin; `state["fed"]` counts the bytes
    written and `state["complete"]` says whether all of them were."""
    try:
        if isinstance(source, (bytes, bytearray, memoryview)):
            view = memoryview(source)
            for at in range(0, len(view), CHUNK):
                stdin.write(view[at:at + CHUNK])
                state["fed"] += len(view[at:at + CHUNK])
        else:
            for chunk in source:
                if chunk:
                    stdin.write(chunk)
                    state["fed"] += len(chunk)
        stdin.flush()
        state["complete"] = True
    except (BrokenPipeError, OSError, ValueError):
        pass          # FFmpeg stopped reading; the caller decides if that is ok
    finally:
        try:
            stdin.close()
        except OSError:
            pass


def _drain(pipe, sink):
    try:
        sink.append(pipe.read())
    finally:
        pipe.close()


def _pipe(cmd, source, timeout, verb):
    """Run `cmd`, feeding `source` to stdin and collecting stdout and stderr
    on threads of their own. `(returncode, out, err, state)`.

    **Not `Popen.communicate`.** Called without `input`, `communicate` closes
    stdin at once; with a feeder thread writing to it, that close races the
    writes and FFmpeg receives a truncated stream and exits 0. Observed
    2026-10-23: the same 7.8 MB AC-3 stream decoded to 2,697,216 frames
    through `communicate` and to all 6,718,464 through this.
    """
    try:
        proc = subprocess.Popen(cmd, executable=_image(cmd[0]),
                                stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, **_popen_kw())
    except OSError as exc:
        raise FFmpegError("ffmpeg could not be started: %s" % exc)
    state = {"fed": 0, "complete": False}
    out, err = [], []
    threads = [threading.Thread(target=_feeder, args=(proc.stdin, source,
                                                      state), daemon=True),
               threading.Thread(target=_drain, args=(proc.stdout, out),
                                daemon=True),
               threading.Thread(target=_drain, args=(proc.stderr, err),
                                daemon=True)]
    for t in threads:
        t.start()
    ends = time.monotonic() + timeout
    try:
        while True:
            try:
                proc.wait(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                decodecontrol.poll()    # raises when nobody waits any more
                if time.monotonic() >= ends:
                    raise FFmpegError("ffmpeg did not finish %s within %d "
                                      "seconds" % (verb, timeout)) from None
    except BaseException:
        proc.kill()
        proc.wait()
        for t in threads:
            t.join(5)
        raise
    for t in threads:
        t.join(30)
    return (proc.returncode, b"".join(out), b"".join(err), state)


def file_chunks(path, offset=0, length=None):
    """An iterator over a file's bytes in `CHUNK` pieces, for `decode`."""
    with open(path, "rb") as fh:
        fh.seek(offset)
        left = length
        while left is None or left > 0:
            want = CHUNK if left is None else min(CHUNK, left)
            chunk = fh.read(want)
            if not chunk:
                return
            if left is not None:
                left -= len(chunk)
            yield chunk


def decode(source, decoder=None, input_format=None, stream="a:0",
           size_hint=None, timeout=None):
    """Decode `source` to 16-bit PCM. Returns `Decoded`.

    `source`: bytes, or an iterable of byte chunks (`file_chunks`).
    `decoder`: the FFmpeg decoder that must exist (checked first; also
    forced with `-c:a`, so FFmpeg cannot quietly pick another one).
    `input_format`: an FFmpeg demuxer name (`asf`, `wav`, `ac3`), or None
    to let it probe. `stream`: which input stream to decode.

    Raises `FFmpegUnavailable` (with the refusal sentence) or `FFmpegError`.
    """
    why = refusal(decoder)
    if why:
        raise FFmpegUnavailable(why)
    loc = locate()
    if size_hint is None and isinstance(source, (bytes, bytearray,
                                                 memoryview)):
        size_hint = len(source)
    if timeout is None:
        timeout = TIMEOUT_FLOOR + TIMEOUT_PER_MB * (size_hint or 0) / 1e6
    cmd = [loc.path, "-hide_banner", "-nostdin", "-loglevel", "error"]
    if decoder:
        cmd += ["-c:a", decoder]
    if input_format:
        cmd += ["-f", input_format]
    cmd += ["-i", "pipe:0", "-map", "0:%s" % stream, "-vn", "-sn", "-dn",
            "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"]
    code, out, err, state = _pipe(cmd, source, timeout, "decoding")
    log = (err or b"").decode("utf-8", "replace").strip()
    if code != 0:
        raise FFmpegError(log.splitlines()[-1] if log else
                          "ffmpeg exited with status %d" % code)
    short = None
    if not state["complete"]:
        # A decoder that stops reading early and exits 0 would hand back a
        # short sound that looks whole; refuse it instead.
        short = FFmpegError("ffmpeg stopped reading after %d bytes of the "
                            "input, so the decode is incomplete"
                            % state["fed"])
        if len(out) < 12:
            raise short
    channels, rate, bits, pcm = _wav_split(out)
    if bits != 16:
        raise FFmpegError("ffmpeg wrote %d-bit samples; 16 were asked for"
                          % bits)
    pcm = pcm[:len(pcm) // (2 * max(1, channels)) * 2 * max(1, channels)]
    got = Decoded(pcm, channels, rate, log, cmd[1:])
    if short is not None:
        short.partial = got
        raise short
    return got


def frame(source, input_format=None, size_hint=None, timeout=None,
          select="thumbnail=48"):
    """One RGBA video frame: `(width, height, rgba_bytes)`.

    `select` is an FFmpeg video filter that picks the frame; the default,
    `thumbnail`, takes the most representative of the first 48 frames, so a
    movie that opens on black does not preview as black.
    """
    why = refusal()
    if why:
        raise FFmpegUnavailable(why)
    loc = locate()
    if size_hint is None and isinstance(source, (bytes, bytearray,
                                                 memoryview)):
        size_hint = len(source)
    if timeout is None:
        timeout = TIMEOUT_FLOOR + TIMEOUT_PER_MB * (size_hint or 0) / 1e6
    cmd = [loc.path, "-hide_banner", "-nostdin", "-loglevel", "error"]
    if input_format:
        cmd += ["-f", input_format]
    cmd += ["-i", "pipe:0", "-map", "0:v:0", "-an", "-sn", "-dn",
            "-vf", select, "-frames:v", "1", "-c:v", "pam", "-f", "image2pipe",
            "pipe:1"]
    # FFmpeg may stop reading once it has its frame; an incomplete feed is
    # expected here, unlike in `decode`.
    code, out, err, _state = _pipe(cmd, source, timeout, "producing a frame")
    if not out:
        log = (err or b"").decode("utf-8", "replace").strip()
        raise FFmpegError(log.splitlines()[-1] if log else
                          "ffmpeg produced no frame (status %d)" % code)
    return _pam_rgba(out)


def _pam_rgba(blob):
    """`(width, height, rgba)` from one PAM image (`P7`)."""
    end = blob.find(b"ENDHDR\n")
    if not blob.startswith(b"P7\n") or end < 0:
        raise FFmpegError("ffmpeg's frame is not a PAM image")
    head = {}
    for line in blob[3:end].decode("ascii", "replace").splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2:
            head[parts[0]] = parts[1].strip()
    w, h = int(head.get("WIDTH", 0)), int(head.get("HEIGHT", 0))
    depth = int(head.get("DEPTH", 0))
    pix = blob[end + 7:end + 7 + w * h * depth]
    if depth == 4:
        return w, h, bytes(pix)
    if depth == 3:
        out = bytearray(w * h * 4)
        out[0::4], out[1::4], out[2::4] = pix[0::3], pix[1::3], pix[2::3]
        out[3::4] = b"\xff" * (w * h)
        return w, h, bytes(out)
    raise FFmpegError("ffmpeg's frame has %d channels per pixel" % depth)

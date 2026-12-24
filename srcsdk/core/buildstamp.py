"""
srcsdk.core.buildstamp — when was this executable built, and who says so?

One question, asked of any container, answered as a **ledger of dated
witnesses** rather than as a single date. The project already treats build
*identity* that way (`core.buildid`); this module is the same discipline
applied to build *chronology*, and it exists because the naming policy now
prefers the executable's own build date over the carrier's catalog number.

Why a ledger and not a field
----------------------------
An executable can carry several dates that mean different things, and the
project has already been bitten by reading one and calling it *the* date:

* An **XBE carries two.** The header time-date at file offset `0x114` is
  stamped by the *linker*; the certificate's, at `cert - base + 4`, is stamped
  at *signing*. Two Xbox Burnout 3 folders differ in **529 of 4,268,032 bytes**
  -- all of them certificate — and were accessioned as two builds thirteen
  days apart. They are **one build signed twice**. Quote the certificate to
  date a pressing and the header to date a build; never let one stand for the
  other.
* A **PS2 ELF and a GameCube DOL carry no linker stamp at all.** What they do
  carry is ANSI C `__DATE__`/`__TIME__` expansions compiled into individual
  translation units. The newest of those is a genuine, checkable fact — the
  image cannot have been linked before its newest translation unit was
  compiled — but it is a **lower bound**, not the link date.
* Worse, on this corpus most of those expansions are **not Criterion's**.
  `SLUS_204.97` carries `"Core built at Aug 16 2002 14:21:26"` next to
  `//RenderWare/dev/rwsdk/src/badevice.c#205`, and `"Version %s, built on %s at
  %s"` with `1.08` / `Aug  8 2002` / `16:56:04`. Those date **RenderWare's
  middleware drop**, not Burnout's build. Reading them as a build date dates
  the supplier.

So each stamp declares its `kind`, and a caller asks for the kind it wants.
`build()` returns only what genuinely dates the build; `pressing()` returns
only what dates a signing. There is no method that returns "the date",
because for a PS2 ELF there is no such measurement and returning the strongest
available number would be exactly the failure this module was written after.

Kinds, and what each one actually dates
---------------------------------------
=============  =============================================================
`link`         the linker wrote this timestamp when it produced the image.
               **Dates the build.** XBE header `0x114`; PE/COFF
               `TimeDateStamp`, including the PE inside a XEX.
`sign`         a signing authority wrote this when the image was signed for a
               carrier. **Dates a pressing, never a build.** XBE certificate.
`compile`      the newest `__DATE__` `__TIME__` a translation unit expanded
               into the image. **A lower bound on the link**, and only when
               the string is attributable to the title rather than to
               middleware.
`middleware`   a middleware banner naming its own build (`Core built at ...`).
               Dates the *supplier's* drop. Never dates the build, and is
               carried anyway because two images sharing one middleware drop
               is a strong build-configuration witness.
`medium`       the carrier's ISO 9660 directory record for this file. Dates
               the mastering. Supplied by the caller; nothing here opens a
               disc image.
=============  =============================================================

Stdlib-only. Nothing here raises at the caller: an unreadable image is a
`Stamps` with no stamps and a stated reason.
"""
import collections
import datetime
import os
import re
import struct
from .counts import counted, plural

__all__ = ["Stamp", "Stamps", "of_executable", "of_blob", "KINDS",
           "LINK", "SIGN", "COMPILE", "MIDDLEWARE", "MEDIUM"]

LINK = "link"
SIGN = "sign"
COMPILE = "compile"
MIDDLEWARE = "middleware"
MEDIUM = "medium"

#: Ordered by how directly the kind dates *the build*. `sign` and `medium`
#: appear here so they can be carried and reported; neither ever answers
#: `build()`, and a test pins that.
KINDS = (LINK, COMPILE, MIDDLEWARE, SIGN, MEDIUM)

#: Kinds that date the build itself.
BUILD_KINDS = (LINK, COMPILE)

#: Kinds that date a carrier rather than a build.
CARRIER_KINDS = (SIGN, MEDIUM)

#: How exactly a stamp locates the build in time.
EXACT = "exact"              # the linker wrote this at link time
NOT_BEFORE = "not before"    # the build cannot predate this
UNRELATED = "unrelated"      # dates something other than this build

_MONTHS = {m: i + 1 for i, m in enumerate(
    ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"))}

#: ANSI C `__DATE__` is `"Mmm dd yyyy"` with a space-padded day, and `__TIME__`
#: is `"hh:mm:ss"`. Matching them separately and pairing by adjacency is how a
#: date that happens to sit in a table of month names is excluded.
_DATE = re.compile(rb"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
                   rb"([ 0-9][0-9]) ((?:19|20)[0-9]{2})")
_TIME = re.compile(rb"([0-2][0-9]):([0-5][0-9]):([0-5][0-9])")

#: Middleware banners that expand `__DATE__` into a string naming their own
#: build. Measured in this corpus, not imagined: every PS2 and GameCube image
#: that carries a date carries one of these beside it.
_MIDDLEWARE_CONTEXT = (
    (b"Core built at", "RenderWare core"),
    (b"RenderWare", "RenderWare"),
    (b"rwsdk", "the RenderWare SDK"),
    (b"RWS::", "RenderWare Studio"),
    # Nintendo's Dolphin SDK stamps every module it links in:
    # `<< Dolphin SDK - GX  release build: Nov  7 2002 05:47:57 (0x2301) >>`
    # and `Dolphin OS $Revision: 60 $ ... Kernel built : %s %s`. Burnout 2's
    # GameCube DOL carries five of them and **not one Criterion date**, so a
    # naive reading dates a Criterion build from a Nintendo library drop.
    (b"Dolphin SDK", "the Nintendo Dolphin SDK"),
    (b"Dolphin OS", "the Nintendo Dolphin OS kernel"),
    (b"Kernel built", "a platform kernel"),
    (b"release build:", "a middleware release banner"),
    (b"DSPInit", "the Nintendo Dolphin DSP library"),
    # EA's network SDK reports itself through `SDKVERS`/`BUILDDATE` keys, and
    # Logitech's PS2 USB libraries through `liblg*`/`LgKbM` version banners.
    # Both ride in Burnout Revenge and Dominator and neither is Criterion's.
    (b"BUILDDATE", "EA's network SDK"),
    (b"SDKVERS", "EA's network SDK"),
    (b"lobbyapi", "EA's lobby API"),
    (b"liblg", "a Logitech PS2 library"),
    (b"LgKbM", "the Logitech keyboard/mouse library"),
    (b"lgAudInit", "the Logitech audio library"),
    (b"built on", "a middleware version banner"),
    (b"Exp $", "an RCS/CVS keyword banner"),
    (b"$Id:", "an RCS/CVS keyword banner"),
    (b"Metrowerks", "the Metrowerks toolchain"),
    (b"CodeWarrior", "the CodeWarrior toolchain"),
    (b"SN Systems", "the SN Systems toolchain"),
    (b"GNU C", "the GNU toolchain"),
    (b"gcc version", "the GNU toolchain"),
    (b"libc", "the C runtime"),
)

#: How far either side of a date string to look for the banner that owns it.
_CONTEXT = 96

Stamp = collections.namedtuple("Stamp", "kind when precision owner evidence")


def _iso(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _from_unix(value):
    """A `time_t` as a UTC datetime, or None when it is not a plausible one.

    Bounds are deliberately wide (1990–2038) rather than tuned to Burnout: a
    stamp outside them is a field that is not a timestamp, and a stamp inside
    them that looks wrong for the title is a *finding*, not something to filter.
    """
    if not isinstance(value, int) or not (631152000 < value < 2147483647):
        return None
    try:
        return datetime.datetime.fromtimestamp(value, datetime.timezone.utc
                                               ).replace(tzinfo=None)
    except (OverflowError, OSError, ValueError):
        return None


class Stamps(object):
    """Every date an executable states about itself, each saying what it dates.

    `add()` is the only mutator. Reading is by kind, because the whole point is
    that the kinds are not interchangeable.
    """

    def __init__(self, path="", container=""):
        self.path = path
        self.container = container
        self.stamps = []
        self.notes = []
        self.refusal = ""

    # -- assembly ----------------------------------------------------------
    def add(self, kind, when, precision, owner, evidence):
        if when is None:
            return self
        if kind not in KINDS:
            raise ValueError("unknown stamp kind %r" % (kind,))
        s = Stamp(kind, when, precision, owner, evidence)
        if s not in self.stamps:
            self.stamps.append(s)
        return self

    def note(self, text):
        if text and text not in self.notes:
            self.notes.append(text)
        return self

    # -- reading -----------------------------------------------------------
    def of_kind(self, kind):
        return tuple(s for s in self.stamps if s.kind == kind)

    def build(self):
        """The stamp that dates the *build*, strongest first, or None.

        A `link` stamp wins outright. Failing that the newest attributable
        `compile` stamp is returned — and it is returned with
        `precision = "not before"`, so a caller that prints it without
        qualification is printing the qualification too.
        """
        link = self.of_kind(LINK)
        if link:
            return max(link, key=lambda s: s.when)
        comp = self.of_kind(COMPILE)
        if comp:
            return max(comp, key=lambda s: s.when)
        return None

    def pressing(self):
        """The stamp that dates a *signing or mastering*, or None."""
        carrier = [s for s in self.stamps if s.kind in CARRIER_KINDS]
        if not carrier:
            return None
        return max(carrier, key=lambda s: s.when)

    def build_date(self):
        """`YYYY-MM-DD` for the build, or "" when nothing dates it.

        This is what the naming policy consumes. It is empty rather than
        approximate when the container carries no build-dating witness, because
        a folder named from a middleware banner is a folder named after
        somebody else's release schedule.
        """
        b = self.build()
        return b.when.strftime("%Y-%m-%d") if b is not None else ""

    def rows(self):
        """[(kind, when, precision, owner, evidence)] in `KINDS` order."""
        out = []
        for k in KINDS:
            for s in sorted(self.of_kind(k), key=lambda s: s.when):
                out.append((s.kind, _iso(s.when), s.precision, s.owner,
                            s.evidence))
        return out

    def __len__(self):
        return len(self.stamps)

    def __repr__(self):
        b = self.build()
        return "<Stamps %s %s %d stamp(s)>" % (
            os.path.basename(self.path) or "<memory>",
            b.when.strftime("%Y-%m-%d") if b else "undated", len(self.stamps))


# ---------------------------------------------------------------------------
# containers
# ---------------------------------------------------------------------------
def _xbe(blob, out):
    """Both XBE dates, each named for what it stamps.

    The header field and the certificate field are read independently and
    reported independently even when they are equal — which they are on every
    devkit signing in this corpus, and are not on any retail one.
    """
    if len(blob) < 0x184:
        return
    try:
        base = struct.unpack_from("<I", blob, 0x104)[0]
        hdr = struct.unpack_from("<I", blob, 0x114)[0]
        cert_va = struct.unpack_from("<I", blob, 0x118)[0]
    except struct.error:
        return
    dt = _from_unix(hdr)
    out.add(LINK, dt, EXACT, "the XBE linker",
            "the XBE header time-date at file offset 0x114, written when the "
            "image was linked")
    off = cert_va - base
    if 0 < off < len(blob) - 8:
        cdt = _from_unix(struct.unpack_from("<I", blob, off + 4)[0])
        out.add(SIGN, cdt, UNRELATED, "the signing authority",
                "the XBE certificate time-date at 0x%X (cert - base + 4), "
                "written when the image was signed for a carrier" % (off + 4))
        if dt is not None and cdt is not None and dt == cdt:
            out.note("The header and certificate stamps are equal, which in "
                     "this corpus means the image was signed by the same "
                     "process that linked it -- a devkit signing rather than "
                     "a submission.")


def _pe(blob, out, name=""):
    """The COFF `TimeDateStamp`, which is what a Microsoft linker writes."""
    if len(blob) < 0x40 or blob[:2] != b"MZ":
        return
    try:
        e_lfanew = struct.unpack_from("<I", blob, 0x3C)[0]
        if e_lfanew + 8 > len(blob) or blob[e_lfanew:e_lfanew + 4] != b"PE\0\0":
            return
        ts = struct.unpack_from("<I", blob, e_lfanew + 8)[0]
    except struct.error:
        return
    out.add(LINK, _from_unix(ts), EXACT, "the PE linker",
            "the COFF TimeDateStamp%s" % (" of " + name if name else ""))


def _xex(path, out):
    """A XEX's build date is its decrypted PE's — so it needs the reader."""
    try:
        from . import witness as _w
        w = _w.open_artifact(path)
    except Exception:                                        # noqa: BLE001
        return
    stamp = getattr(w, "build_stamp", "")
    if not stamp:
        return
    try:
        dt = datetime.datetime.strptime(stamp, "%Y-%m-%d %H:%M:%SZ")
    except ValueError:
        return
    module = (w.build_metadata or {}).get("module", "")
    out.add(LINK, dt, EXACT, "the PE linker",
            "the COFF TimeDateStamp of the decrypted XEX basefile%s"
            % (" (%s)" % module if module else ""))
    signing = (w.build_metadata or {}).get("signing")
    if signing:
        out.note("The XEX opens under the %s master key, which is itself "
                 "evidence about the build." % signing)


def _compile_dates(blob, out):
    """Every `__DATE__` expansion, attributed to the code that expanded it.

    A date is admitted as a `compile` stamp only when nothing in its
    neighborhood names middleware or a toolchain. On this corpus that
    attribution matters enormously: **every** date in a Burnout 2 PS2 retail
    image belongs to RenderWare, so a naive reading dates Criterion's build
    from Criterion's supplier's build.
    """
    for m in _DATE.finditer(blob):
        mon = _MONTHS.get(m.group(1).decode())
        try:
            day = int(m.group(2))
            year = int(m.group(3))
            when = datetime.datetime(year, mon, day)
        except (TypeError, ValueError):
            continue
        # `__DATE__ " " __TIME__` and `__DATE__ ", " __TIME__` both occur; so
        # does a printf that puts them in separate arguments, in which case the
        # time sits a few bytes further on with a NUL between them.
        tail = blob[m.end():m.end() + 24]
        tm = _TIME.match(tail.lstrip(b"\0 ,at"))
        if tm:
            try:
                when = when.replace(hour=int(tm.group(1)),
                                    minute=int(tm.group(2)),
                                    second=int(tm.group(3)))
            except ValueError:
                pass
        lo = max(0, m.start() - _CONTEXT)
        ctx = blob[lo:m.end() + _CONTEXT]
        owner = ""
        for needle, who in _MIDDLEWARE_CONTEXT:
            if needle in ctx:
                owner = who
                break
        text = m.group(0).decode("latin1")
        if owner:
            out.add(MIDDLEWARE, when, UNRELATED, owner,
                    "a `%s` banner names its own build date (%s) at file "
                    "offset 0x%X" % (owner, text, m.start()))
        else:
            out.add(COMPILE, when, NOT_BEFORE, "a translation unit",
                    "a __DATE__ expansion (%s) at file offset 0x%X, with no "
                    "middleware or toolchain banner within %d bytes"
                    % (text, m.start(), _CONTEXT))


# ---------------------------------------------------------------------------
# entry points
# ---------------------------------------------------------------------------
def of_blob(blob, path="", container=""):
    """Every date `blob` states about itself. Never raises."""
    out = Stamps(path, container)
    if not blob:
        out.refusal = "the file is empty"
        return out
    magic = bytes(blob[:4])
    if magic == b"XBEH":
        out.container = out.container or "XBE"
        _xbe(blob, out)
    elif magic[:2] == b"MZ":
        out.container = out.container or "PE"
        _pe(blob, out)
    elif magic == b"XEX2":
        out.container = out.container or "XEX"
        if path:
            _xex(path, out)
        else:
            out.note("A XEX's build date is inside its encrypted basefile, "
                     "which needs the file on disc to decrypt.")
    elif magic == b"\x7fELF":
        out.container = out.container or "ELF"
    else:
        # A DOL has no magic number, so it can only be recognized by proving
        # its declared sections fit inside the file. Ask the owner of that
        # test rather than looking at the filename.
        recognised = False
        try:
            from ..bin import container as _c
            recognised = bool(_c.dol_sniff(blob))
        except Exception:                                    # noqa: BLE001
            recognised = False
        out.container = out.container or ("DOL" if recognised
                                          else "unrecognised")
        if recognised:
            out.note("A GameCube DOL carries no link timestamp of any kind; "
                     "the container has no field for one.")
    _compile_dates(blob, out)
    if not out.stamps and not out.refusal:
        out.refusal = ("this container states no date about itself, and no "
                       "attributable __DATE__ expansion is compiled into it")
    return out


def of_executable(path):
    """Every date the executable at `path` states about itself."""
    try:
        with open(path, "rb") as fh:
            blob = fh.read()
    except OSError as exc:
        out = Stamps(path)
        out.refusal = "cannot read %s: %s" % (os.path.basename(path), exc)
        return out
    return of_blob(blob, path)


def explain(stamps):
    """Prose a person can read, naming what each date does and does not date."""
    lines = []
    b = stamps.build()
    if b is None:
        lines.append("Nothing in this image dates the build. %s"
                     % (stamps.refusal or
                        "It carries dates, and none of them is Criterion's."))
    elif b.precision == EXACT:
        lines.append("Built %s -- %s." % (_iso(b.when), b.evidence))
    else:
        lines.append("Built no earlier than %s -- %s."
                     % (_iso(b.when), b.evidence))
    p = stamps.pressing()
    if p is not None:
        lines.append("Signed or mastered %s -- %s. This dates a carrier, not "
                     "the build." % (_iso(p.when), p.evidence))
    mw = stamps.of_kind(MIDDLEWARE)
    if mw:
        newest = max(mw, key=lambda s: s.when)
        lines.append("Carries %s; the newest is %s "
                     "(%s). %s the supplier's drop and %s worth "
                     "comparing between builds."
                     % (counted(len(mw), "middleware build banner"),
                        newest.when.strftime("%Y-%m-%d"), newest.owner,
                        plural(len(mw), "It dates", "These date"),
                        plural(len(mw), "is", "are")))
    for n in stamps.notes:
        lines.append(n)
    return lines

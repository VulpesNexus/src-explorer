"""
srcsdk.core.program — the software inside an executable artifact.

`core.carrier.Build` is keyed by the SHA-256 of an executable **file**, and
that key is right: it survives a rename, a re-dump, a different disc and a
different continent. It answers *"are these the same bytes?"*.

It does not answer *"is this the same software?"*, and this corpus contains
two measured families where those questions have different answers.

**Xbox, 2026-08-19, `Burnout 2 (Prototype) (RF) (2003-03-28) (Xbox)`.** Seven
XBEs sit at that disc's root. Differenced byte for byte, the seven fall into
three groups whose members differ **only** below offset `0x370` — the digital
signature, the certificate and the entry/thunk obfuscation keys. Not one byte
of code or data differs inside a group. Seven artifacts; three programs; two
source snapshots.

**Xbox, corpus-wide, measured the same day.** Four *registered corpus builds*
pair off the same way, and each pair shares its XBE header link timestamp to
the second:

    Burnout 1 (Prototype) (NTSC-U) (2002-03-21)  ==  Burnout 1 (Retail) (NTSC-U) (AC-006)
    Burnout 3 (Demo) (NTSC-U) (2004-11-03)       ==  Burnout 3 (Demo) (NTSC-U) (2004-11-16)
    Burnout 3 (Retail) (Asia) (EA-091)           ==  Burnout 3 (Retail) (NTSC-U) (EA-091)
    Burnout Revenge (Retail) (Asia) (EA-118)     ==  Burnout Revenge (Retail) (NTSC-U) (EA-118)

Each pair is one link, certificated twice. Before this module the SDK called
them `DIFFERENT_BUILD`, which is exactly true of the artifacts and exactly
wrong about the software.

What a program digest is
------------------------
The SHA-256 of every **addressed window** — the loadable content at its
virtual address — in address order, with the container family and window
count bound in. Nothing outside a window contributes: no signature, no
certificate, no header timestamp, no obfuscated entry key.

    program_digest(blob) == program_digest(other)

means *every loadable byte at every virtual address is identical*, so the two
artifacts execute the same instructions over the same data. That is the
strongest statement this project can make about two executables short of byte
equality, and it is the one that decides whether an asset authored against one
runs against the other.

Three rules, each written because the alternative is a lie
----------------------------------------------------------
* **The container family is bound into the digest.** An ELF and an XBE of one
  source are different programs for every purpose this SDK has — different
  architecture, different loader, different addresses — and letting them
  compare equal would be a cross-platform claim nobody measured.
* **Unreadable is `UNMEASURED`, never `DIFFERENT`.** A retail PSP `EBOOT.BIN`
  is encrypted (`~PSP`, no ELF magic anywhere inside) and a DS cartridge is a
  ROM with no container the SDK reads. Fifteen of this corpus's sixteen PSP
  primaries and both DS primaries cannot be digested, and reporting them as
  *different* would manufacture 17 false distinctions out of a missing
  capability. `relation()` returns `UNMEASURED` and says which side was
  unreadable.
* **A program digest never replaces a file digest.** It is *derived*, it is
  *additional*, and `Build.key` stays the file's SHA-256. Two artifacts of one
  program remain two artifacts, separately hashed, separately held.

Configuration
-------------
Where an artifact declares the build-system directory it came out of, that
directory names its **configuration** — the same source compiled a different
way. The Xbox debug pathname field says it outright:

    b2_xbox___Xbox_Debug\\b2_dxbox.exe               -> Debug
    b2_xbox___Xbox_Release_with_Debug\\b2_rdxbox.exe -> Release-with-Debug
    Release No LTCG\\b2_rxbox.exe                    -> Release

`configuration()` reads that and normalizes it against a table whose every row
was observed in this corpus. A path with no configuration word yields `""` --
`Export_dev\\Exe\\Unofficial\\XBox\\Burnout4_External.exe` is real, and
inventing a label for it would be worse than admitting there is none.

Stdlib-only. Reads bytes; owns no store; writes nothing.
"""
import hashlib
import os

from ..bin import container
from .counts import counted

__all__ = ["digest", "of_path", "of_blob", "relation", "configuration",
           "declared_path", "Program", "RELATIONS", "IDENTICAL_ARTIFACT",
           "SAME_PROGRAM", "DIFFERENT_PROGRAM", "UNMEASURED",
           "CONFIGURATIONS", "same_program"]

#: The two artifacts are the same file.
IDENTICAL_ARTIFACT = "IDENTICAL ARTIFACT"
#: Different files, identical loadable content at identical addresses. The
#: difference is entirely container-identity material — signature,
#: certificate, header stamps, obfuscation keys.
SAME_PROGRAM = "SAME PROGRAM, DIFFERENT ARTIFACT"
#: At least one loadable byte differs. Different software.
DIFFERENT_PROGRAM = "DIFFERENT PROGRAM"
#: One side could not be digested. **Never collapse this into
#: `DIFFERENT_PROGRAM`**: it is a missing reader, not a measured difference.
UNMEASURED = "UNMEASURED"

RELATIONS = (IDENTICAL_ARTIFACT, SAME_PROGRAM, DIFFERENT_PROGRAM, UNMEASURED)

#: Normalized configuration labels, and the substrings that evidence each.
#: Every needle below appears in a build path read out of this corpus; order
#: matters because `Release_with_Debug` contains both `Release` and `Debug`.
CONFIGURATIONS = (
    ("Release-with-Debug", ("release_with_debug", "release with debug",
                            "relwithdeb")),
    ("Debug", ("_debug", "\\debug\\", "/debug/", "debug\\", "debug/")),
    ("Release", ("release no ltcg", "_release", "\\release", "/release",
                 "release\\", "release/")),
)


class Program(object):
    """What one artifact's bytes say about the software inside it."""

    __slots__ = ("digest", "container", "windows", "loadable", "entry",
                 "configuration", "declared_path", "unreadable")

    def __init__(self, **kw):
        for n in self.__slots__:
            setattr(self, n, kw.get(n, "" if n not in
                                    ("windows", "loadable", "entry") else 0))

    @property
    def measured(self):
        return bool(self.digest)

    @property
    def short(self):
        return self.digest[:12]

    def to_json(self):
        return dict((n, getattr(self, n)) for n in self.__slots__
                    if getattr(self, n) not in ("", 0))

    def __repr__(self):
        if not self.measured:
            return "<Program UNMEASURED %s>" % (self.unreadable or "?")
        return ("<Program %s %s windows=%d loadable=%d%s>"
                % (self.short, self.container, self.windows, self.loadable,
                   " " + self.configuration if self.configuration else ""))


def of_blob(blob, name="<memory>"):
    """`Program` for these bytes. Never raises; an unreadable container is a
    `Program` whose `measured` is False and whose `unreadable` says why."""
    try:
        parsed = container.parse(blob, name)
    except Exception as exc:                                  # noqa: BLE001
        return Program(unreadable=str(exc))
    h = hashlib.sha256()
    h.update(("%s|%d|" % (parsed.container, len(parsed.windows))).encode("ascii"))
    total = 0
    for vaddr, size, raw in sorted(parsed.windows):
        h.update(("%d:%d:" % (vaddr, size)).encode("ascii"))
        chunk = blob[raw:raw + size]
        h.update(chunk)
        total += len(chunk)
    path = declared_path(blob, parsed)
    return Program(digest=h.hexdigest(), container=parsed.container,
                   windows=len(parsed.windows), loadable=total,
                   entry=parsed.entry, declared_path=path,
                   configuration=configuration(path))


def of_path(path):
    """`Program` for a file. An unreadable file is `UNMEASURED`, not an error."""
    try:
        with open(path, "rb") as fh:
            blob = fh.read()
    except OSError as exc:
        return Program(unreadable="%s: %s" % (os.path.basename(path), exc))
    return of_blob(blob, os.path.basename(path))


def digest(blob, name="<memory>"):
    """The program digest of these bytes, or `""` when unreadable."""
    return of_blob(blob, name).digest


def declared_path(blob, parsed=None):
    """The build-system path an artifact names for itself, or `""`.

    Only the XBE states one in a field this SDK reads. It is the linker's
    output path on the machine that built it, and it is why `b2_dxbox.xbe` can
    be shown to be a *Debug* build rather than guessed to be one.
    """
    if blob[:4] != container.XBE_MAGIC or len(blob) < 0x180:
        return ""
    import struct
    base = struct.unpack_from("<I", blob, 0x104)[0]
    va = struct.unpack_from("<I", blob, 0x14C)[0]
    if not va or va < base:
        return ""
    off = va - base
    if off >= len(blob):
        return ""
    end = blob.find(b"\0", off)
    if end < 0 or end - off > 512:
        return ""
    return blob[off:end].decode("latin1", "replace")


def configuration(path):
    """The normalized build configuration a declared path names, or `""`."""
    low = (path or "").lower()
    if not low:
        return ""
    for label, needles in CONFIGURATIONS:
        for n in needles:
            if n in low:
                return label
    return ""


def relation(a, b):
    """`(verdict, why)` between two artifacts, given as bytes or `Program`s.

    One of `RELATIONS`. The file digests decide `IDENTICAL_ARTIFACT`, so a
    caller that already holds them may pass `Program`s and the two SHA-256s
    separately — see `same_program`, which is the cheap form.
    """
    pa = a if isinstance(a, Program) else of_blob(a)
    pb = b if isinstance(b, Program) else of_blob(b)
    if not pa.measured or not pb.measured:
        side = pa if not pa.measured else pb
        return UNMEASURED, ("one side could not be digested: %s"
                            % (side.unreadable or "no container reader"))
    if pa.digest == pb.digest:
        return SAME_PROGRAM, (
            "every loadable byte at every virtual address is identical "
            "(%s, %s, %d loadable bytes); the artifacts differ only "
            "in container-identity material"
            % (pa.short, counted(pa.windows, "window"), pa.loadable))
    return DIFFERENT_PROGRAM, ("the loadable content differs (%s vs %s)"
                               % (pa.short, pb.short))


def same_program(a_digest, b_digest):
    """True only when both digests are present and equal.

    Written as a function rather than an `==` so that the empty-string case --
    *nobody measured this* — can never be mistaken for equality by a caller
    comparing two blanks.
    """
    return bool(a_digest) and a_digest == b_digest

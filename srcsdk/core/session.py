"""
srcsdk.core.session — opening a Criterion engine executable.

`OpenExecutable` is the peer of the Explorer's `OpenAsset`: one loaded thing and
everything the SDK could say about it. It lives in `core` rather than in the GUI
so the command line and the window share it literally, which is what makes
"Burnout 1 and Burnout 2 go through the same codepath" a fact rather than a
resemblance.

It follows `OpenAsset`'s contract exactly: **nothing raises at the caller.**
Every failure becomes a `core.diagnostics.Diagnosis`, because the person on the
other side of this object is a user.

The title is *identified from the bytes* (`title.identify`), never passed in --
that is the "no title switch" requirement from EXPLORER_ARCHITECTURE. A caller
may override the identification, but nothing in the normal path does.

Stdlib-only.
"""
import os

from . import capability
from . import buildid as _bid
from . import progress, diagnostics, executable as _exe, title as _title
from . import provenance as _prov
from .counts import counted

#: ELF section types, for the structure tree. The numbers are the ELF standard's,
#: not this project's; `core.executable` already names the four it acts on.
_SHT = {0: "null", 1: "code or data", 2: "symbol table", 3: "strings",
        4: "relocations (rela)", 5: "hash", 6: "dynamic", 7: "note",
        8: "no bits (bss)", 9: "relocations", 11: "dynamic symbols",
        # MIPS processor-specific range. `.reginfo` is 0x70000006 and was
        # rendering as "type 1879048198", which is a number a user cannot use.
        0x70000006: "MIPS register usage", 0x7000000D: "MIPS options",
        0x70000001: "MIPS liblist", 0x7000000A: "MIPS debug"}


def _section_type(value):
    if value in _SHT:
        return _SHT[value]
    if 0x70000000 <= value <= 0x7FFFFFFF:
        return "processor-specific (0x%08X)" % value
    if 0x80000000 <= value <= 0xFFFFFFFF:
        return "application-specific (0x%08X)" % value
    return "type %d" % value

#: A capability's verdict, in the same colors the evidence grades use, so
#: "present" reads green and "absent" reads gray in the structure tree without
#: the GUI learning what a capability is.
_CAP_GRADE = {capability.PRESENT: _prov.OBS, capability.PARTIAL: _prov.INF,
              capability.ABSENT: _prov.UNK, capability.UNKNOWN: _prov.SPEC}


def _container_note(exc):
    """The reader's own explanation, with the filename stripped off the front."""
    text = str(exc)
    return text.split(": ", 1)[1] if ": " in text else text


class OpenExecutable(object):
    """One executable, its identified title, and its capability report."""

    def __init__(self, path, title_id=None, build=None, report=None):
        #: 876 ms on Burnout Revenge's 108 MB prototype, of which the read
        #: is most. Silence for most of a second reads as a hang.
        report = progress.of(report)
        self.path = path
        self.executable = None
        self.title = None
        self.build = build
        self.matches = ()
        self.capabilities = None
        self.notes = []                 # Diagnosis list

        # **Identity first, and without a parser.** The file's own SHA-256 is the
        # strongest witness there is, it needs no format knowledge, and the corpus
        # registry can name a build from it — so it runs *before* the ELF loader
        # rather than after. Doing it the other way round meant an Xbox
        # `default.xbe` or a GameCube `main.dol` was displayed as its filename and
        # nothing else, on eight declared builds whose canonical name, catalog
        # number and region the corpus knew all along.
        report("identifying %s" % os.path.basename(path), 0, 5)
        self.identity = _bid.of_path(path)

        try:
            report("reading %s" % os.path.basename(path), 1, 5)
            self.executable = _exe.Executable.load(path)
        except _exe.NotAnExecutable as exc:
            # **"Not an executable" was wrong on an Xbox XBE**: it is an
            # executable, and one the corpus names exactly. What is true is
            # narrower — the SDK has no parser for this container — so that is
            # what the note says now, and the identity is offered rather than
            # withheld.
            named = self.identity.named
            if _encrypted_psp(path):
                # 15 held `EBOOT.BIN` (2026-10-24 census): encrypted with
                # Sony's keys. Said plainly rather than as "no reader for this
                # format", which read as work SRC had not done yet.
                self.notes.append(diagnostics.Diagnosis(
                    "Encrypted PSP executable",
                    "%s is a PSP executable encrypted with Sony's keys (it "
                    "begins ~PSP). SRC identifies the build and shows the "
                    "module header; the code and data inside are encrypted, "
                    "and SRC does not decrypt them."
                    % os.path.basename(path),
                    detail=str(exc),
                    unlocks=("The build is identified from its own SHA-256: "
                             "%s." % self.identity.label()) if named else "",
                    limitation="Sections, symbols and code are not available "
                               "from an encrypted image.",
                    severity="info"))
                self._adopt_identity()
                return
            self.notes.append(diagnostics.Diagnosis(
                "Image not parsed: no reader for this format"
                if named else "Not an executable",
                # **Never name a format the file was not claiming to be.**
                # `container.parse` already reports in terms of the container it
                # identified — or of the fact that it identified none — so the
                # reader's own sentence is the honest one and is passed through.
                "%s could not be read: %s"
                % (os.path.basename(path), _container_note(exc))
                if named else
                "%s is not an executable container the SDK reads."
                % os.path.basename(path),
                detail=str(exc),
                unlocks=("The build is still identified, from its own SHA-256: "
                         "%s. Everything on the build's card comes from that "
                         "identification rather than from the image."
                         % self.identity.label()) if named else "",
                limitation="Capabilities that need the image's own sections, "
                           "symbols or code will report ABSENT with this reason."
                if named else "",
                severity="info"))
            self._adopt_identity()
            return
        except OSError as exc:
            self.notes.append(diagnostics.unreadable(path, exc))
            return
        except Exception as exc:                          # noqa: BLE001
            self.notes.append(diagnostics.internal(
                exc, "loading %s" % os.path.basename(path)))
            return

        report("identifying the build", 2, 5)
        self._identify(title_id)
        # Importing the provider package is what registers the providers.
        # Done here rather than at module scope so `core` never depends on a
        # package that depends on `core`.
        try:
            from .. import providers                      # noqa: F401
        except Exception as exc:                          # noqa: BLE001
            self.notes.append(diagnostics.internal(exc, "loading providers"))
        report("probing what this image can be asked", 3, 5)
        self.capabilities = capability.CapabilitySet(
            self.executable, self.title, self.build)
        report("opened %s" % os.path.basename(path), 5, 5)

    # -- identification ----------------------------------------------------
    def _adopt_identity(self):
        """Take the ledger's answer where the loader could not supply one.

        The ledger is the authority on *what this build is*; `self.title` and
        `self.build` are the objects the rest of the SDK wants, and they only
        exist for builds a title profile declares. Where the ledger named a build
        and the profile route did not reach it, this is what closes the gap --
        including for an XBE or a DOL, where the ELF route cannot run at all.
        """
        tid = self.identity.answer("title_id")
        if self.title is None and tid:
            try:
                self.title = _title.load(tid)
            except KeyError:
                self.title = None
        if self.build is None:
            bid = self.identity.answer("build")
            if bid and (self.title is None or self.title.build(bid) is not None):
                self.build = bid

    def _identify(self, title_id):
        if title_id:
            try:
                self.title = _title.load(title_id)
            except KeyError as exc:
                self.notes.append(diagnostics.Diagnosis(
                    "Unknown title", str(exc),
                    unlocks="Falling back to identifying the image by content.",
                    severity="warning"))
                title_id = None
        # The image witnesses — the loadable digest, and the shape — fold into
        # the ledger, which decides whether they are strong enough to change the
        # answer. `content` already spoke, so neither can overwrite it.
        try:
            _bid.of_image(self.identity, self.executable)
        except Exception as exc:                          # noqa: BLE001
            self.notes.append(diagnostics.internal(exc, "identifying the image"))
        for text in self.identity.notes:
            self.notes.append(diagnostics.Diagnosis(
                "Shape shared by several builds", text,
                limitation="Reported rather than resolved. A stronger witness -- "
                           "the file's SHA-256 or a declared build's -- names "
                           "this image without ambiguity when one is available.",
                severity="info"))
        if self.title is not None:
            self._adopt_identity()
            return
        try:
            self.matches = tuple(_title.identify(self.executable))
        except Exception as exc:                          # noqa: BLE001
            self.notes.append(diagnostics.internal(exc, "identifying the image"))
            self._adopt_identity()
            return
        self._adopt_identity()
        if self.title is not None:
            return
        if not self.matches:
            named = self.identity.named
            self.notes.append(diagnostics.Diagnosis(
                # **"Unrecognised build" is only true when nothing named it.** The
                # corpus registry names builds no title profile declares, and
                # saying "unrecognised" over the top of a correct name is the
                # defect this whole sprint was about.
                # The two sentences are read by players (2026-12-23): a retail
                # Burnout 3 said "No title profile declares this build".
                "SRC has no map of this program" if named
                else "SRC does not know this release",
                ("This is the program of %s. SRC keeps maps of functions for "
                 "some releases, and not for this one."
                 % self.identity.label()) if named else
                "This program matches no release SRC knows.",
                limitation="Everything the program states itself is still "
                           "shown.",
                severity="info"))
            return
        ambiguous = [m for m in self.matches if m.confidence == "ambiguous"]
        if ambiguous:
            # **Do not adopt any of them.** Three PAL builds share one shape, and
            # taking element zero displayed the Platinum reissue as the August 31
            # 2002 prototype — confidently, with an evidence sentence that read
            # like a match.
            self.notes.append(diagnostics.Diagnosis(
                "Build not named: several candidates share this shape",
                "%d declared builds have this image's entry point, loadable size "
                "and code end: %s."
                % (len(self.matches),
                   ", ".join("%s/%s" % (m.title.id, m.build)
                             for m in self.matches)),
                limitation="No build is adopted from an ambiguous shape. "
                           "Everything the image itself carries is still read.",
                severity="info"))
            return
        if len(self.matches) > 1:
            names = ", ".join("%s/%s" % (m.title.id, m.build)
                              for m in self.matches)
            self.notes.append(diagnostics.Diagnosis(
                "Ambiguous build",
                "This image matches more than one declared build: %s." % names,
                limitation="Using the first. An ambiguous identification is "
                           "reported, never resolved silently.",
                severity="warning"))
        best = self.matches[0]
        self.title = best.title
        if self.build is None:
            self.build = best.build

    # -- presentation ------------------------------------------------------
    @property
    def ok(self):
        return self.executable is not None

    @property
    def title_name(self):
        """The title, from the strongest witness that named one.

        `Unrecognised title` is now what it says: no witness named it. It used to
        appear for builds the corpus knew by hash, because only the ELF route was
        consulted.
        """
        if self.title is not None:
            return self.title.name
        t = self.identity.answer("title")
        return t or "Unrecognised title"

    @property
    def build_label(self):
        if self.title is not None and self.build is not None:
            b = self.title.build(self.build)
            if b:
                return b.label
            return self.build
        return self.identity.answer("build_label") or \
            self.identity.answer("identifier")

    @property
    def canonical_name(self):
        """The corpus's canonical name for this build, when it has one."""
        c = self.identity.claim("canonical")
        if c is None or c.witness == "name":
            # A directory name is not a canonical name; it is the guess the
            # content-addressed corpus exists to replace.
            return ""
        return c.value

    @property
    def route(self):
        """Which witness named this build: content, image, catalog, shape."""
        return self.identity.route

    def headline(self):
        """One line naming what was opened, for a status bar."""
        if not self.ok:
            # **An unreadable format is not an unidentifiable build.** An XBE or a
            # DOL reaches here, and the corpus names it by content. The filename
            # is not repeated: every caller already shows it beside this string.
            return self.identity.label() or os.path.basename(self.path)
        bits = [self.title_name]
        if self.build_label:
            bits.append(self.build_label)
        bits.append(self.executable.toolchain)
        # ASCII only: this string reaches a console whose codepage may not be
        # UTF-8, and the Explorer's rule is that a user never sees a traceback.
        return " - ".join(bits)

    def outline(self):
        """The image's structure as a `core.outline.OutlineNode` tree.

        The same shape a codec returns, on purpose: the Explorer's structure
        tree, hex synchronization and evidence coloring are all driven by
        `OutlineNode`, so an executable gets every one of them by producing this
        rather than by the GUI growing a second tree builder. Before this the
        Structure pane was simply blank whenever an executable was open — a
        third of the window, empty, next to a file whose section table, load
        windows and symbol table the SDK had already read.

        Returns None when nothing loaded.
        """
        if not self.ok:
            return None
        from . import outline as _outline
        from . import provenance
        e = self.executable
        root = _outline.OutlineNode(
            os.path.basename(self.path), kind=_outline.CONTAINER,
            offset=0, size=os.path.getsize(self.path)
            if os.path.exists(self.path) else 0,
            grade=provenance.OBS, detail=self.headline(),
            fields=[("format", e.format), ("machine", "%d" % e.machine),
                    ("toolchain", e.toolchain),
                    ("entry", "0x%08X" % e.entry),
                    ("sections", "%d" % len(e.sections)),
                    ("symbols", "%d" % len(e.symbols)),
                    ("relocations", "%d" % len(e.relocations)),
                    ("debug info", "yes" if e.has_debug_info else "no")])

        secs = _outline.OutlineNode(
            "sections", kind=_outline.CONTAINER, grade=provenance.OBS,
            detail="%d section headers" % len(e.sections))
        for s in e.sections:
            if not s.name and not s.size:
                continue
            secs.children.append(_outline.OutlineNode(
                s.name or "(unnamed)", kind=_outline.LEAF,
                offset=s.off if s.type != 8 else None, size=s.size,
                grade=provenance.OBS,
                detail="%s  %s bytes" % (_section_type(s.type),
                                         "{:,}".format(s.size)),
                fields=[("type", _section_type(s.type)),
                        ("virtual address", "0x%08X" % s.addr if s.addr
                         else "not loaded"),
                        ("file offset", "0x%X" % s.off),
                        ("size", "%s bytes" % "{:,}".format(s.size))]))
        root.children.append(secs)

        wins = _outline.OutlineNode(
            "load windows", kind=_outline.CONTAINER, grade=provenance.OBS,
            detail=counted(len(e.load_windows), "mapped range"))
        for i, (addr, size, off) in enumerate(e.load_windows):
            wins.children.append(_outline.OutlineNode(
                "window %d" % i, kind=_outline.LEAF, offset=off, size=size,
                grade=provenance.OBS,
                detail="0x%08X + %s bytes" % (addr, "{:,}".format(size)),
                fields=[("virtual address", "0x%08X" % addr),
                        ("file offset", "0x%X" % off),
                        ("size", "%s bytes" % "{:,}".format(size))]))
        root.children.append(wins)

        for name, av in self.report():
            root.children.append(_outline.OutlineNode(
                name, kind=_outline.LEAF,
                grade=_CAP_GRADE.get(av.state, provenance.UNK),
                detail=av.state.upper(),
                fields=([("status", av.state.upper())]
                        + ([("reason", av.reason)] if av.reason else [])
                        + sorted((k, str(v))
                                 for k, v in av.measured.items()))))
        return root

    def report(self):
        """[(capability, Availability)] — every capability, fixed order."""
        if self.capabilities is None:
            return []
        return self.capabilities.report()

    def summary(self):
        """Counts by state, for an at-a-glance line."""
        out = {}
        for _name, av in self.report():
            out[av.state] = out.get(av.state, 0) + 1
        return out

    def __repr__(self):
        return "<OpenExecutable %s %s>" % (os.path.basename(self.path),
                                           self.headline())


def open_executable(path, title_id=None, build=None):
    return OpenExecutable(path, title_id, build)


def looks_like_executable(path, blob=None):
    """Cheap test used to route an opened file. Never raises."""
    try:
        if blob is not None:
            return len(blob) >= 52 and blob[:4] == b"\x7fELF" and blob[4] == 1
        with open(path, "rb") as fh:
            head = fh.read(6)
        return len(head) >= 6 and head[:4] == b"\x7fELF" and head[4] == 1
    except OSError:
        return False


def _encrypted_psp(path):
    """True when the file begins with the encrypted PSP module magic `~PSP`."""
    try:
        with open(path, "rb") as fh:
            return fh.read(4) == b"~PSP"
    except OSError:
        return False


def _valid_xbe(path, blob=None):
    """An Xbox executable that states itself one: `XBEH` magic **and** a header
    `bin.xbe.parse` accepts (sections declared). Like an ELF, the bytes say
    what they are, so the corpus need not name them. Added 2026-10-24 for the
    23 secondary XBEs (`update.xbe`, `dashupdate.xbe`, and the Burnout 2 RF
    prototype's `b2_release_test{1,2,3}.xbe`) that parse (17-27 sections) and
    were shown as hex because only a corpus-named boot file reached the
    executable page. Never by extension alone."""
    try:
        if blob is None:
            with open(path, "rb") as fh:
                head = fh.read(4)
            if head != b"XBEH":
                return False
            with open(path, "rb") as fh:
                blob = fh.read()
        elif blob[:4] != b"XBEH":
            return False
        from ..bin import xbe
        xbe.parse(blob, os.path.basename(path or ""))
        return True
    except Exception:                                        # noqa: BLE001
        return False


def is_build_image(path, blob=None):
    """Should this file be presented as a *build* rather than as an asset?

    True for any 32-bit ELF, and for a file that **the corpus itself identifies as
    a build's boot executable by content** — an Xbox `default.xbe`, a GameCube
    `main.dol`, a DS `rom.nds`, a PSP `EBOOT.BIN`.

    Why the second clause exists: the Explorer routed on ELF magic alone, so eight
    declared Xbox and GameCube builds arrived at the asset path, found no codec,
    and were shown as raw hex with their filename for a title — while the
    registry held their canonical name, catalog number, region and the evidence
    for each. Routing on *"the corpus names this content"* rather than on *"a
    parser we happen to own reads this format"* is the same correction the identity
    ledger makes one layer down.

    Deliberately conservative: a name that merely looks like an executable is not
    enough. Something must state that these bytes are a build, or the file stays an
    asset and keeps whatever codec would have claimed it.
    """
    if looks_like_executable(path, blob):
        return True
    if _valid_xbe(path, blob):
        return True
    from . import corpus, registry
    if not corpus.EXECUTABLE.match(os.path.basename(path or "")):
        return False
    try:
        digest = corpus.sha256_of(path)
    except OSError:
        return False
    if registry.by_sha256(digest) is not None:
        return True
    for tid in _title.available():
        try:
            prof = _title.load(tid)
        except Exception:                                    # noqa: BLE001
            continue
        for b in prof.builds.values():
            if b.sha256 and b.sha256.lower() == digest.lower():
                return True
    return False

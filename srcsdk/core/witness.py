"""
srcsdk.core.witness — one question set, asked of any executable artifact.

The SDK grew a reader per format — ELF, XBE, DOL, PE, XEX, DWARF-1, `.mdebug`,
STABS, link maps, MSF — and every consumer had to know which one it was talking
to. So *"does this build have types?"* was answered by four different pieces of
code with four different vocabularies, and *"which source tree was this built
from?"* could only be asked of the two formats somebody had wired up.

A `Witness` is the answer to that. It is **not** a new reader and holds no
parsing logic: every field below is delegated to the module that already owns
the fact, and this class's whole job is to make the question askable without
knowing the answer's format first.

    witness.open(path) -> Witness
    w.capabilities()   -> the same dict shape for every artifact

What "witness" means here
-------------------------
An executable is not the only thing that testifies about a build. A link map, a
PDB and a `.mdebug` section are all evidence about the same program, and two of
those are not executables at all. So the unit is the **artifact**, and
`kind` says which sort it is — `image` (something loadable), `database`
(a PDB), `map` (a link map). A build usually has several.

Honesty rules this class enforces
---------------------------------
* **`None` and `0` are different answers.** A field nobody could measure is
  `None`; a field measured as empty is `0`. `has_types` is a tri-state for the
  same reason `model.maturity.Score` refuses a number without a denominator.
* **A refusal carries its reason**, and a `Witness` that could not be opened is
  still a `Witness` — with `readable = False` and `refusal` set. Nothing here
  raises for a file it merely cannot read, because the capability matrix has to
  be able to report the failure rather than crash on it.
* **Nothing is inferred from the filename.** The container decides.

Stdlib-only.
"""
import collections
import os
import re
import struct

__all__ = ["open_artifact", "Witness", "KINDS", "IMAGE", "DATABASE", "MAP",
           "classify_path", "MIDDLEWARE"]

IMAGE = "image"
DATABASE = "database"
MAP = "map"
UNKNOWN = "unknown"
KINDS = (IMAGE, DATABASE, MAP, UNKNOWN)

#: Substrings that identify a source tree's owner. Ordered: the first match
#: wins, so the more specific patterns come first.
#:
#: These are **measured** from the corpus rather than imagined — `alienbrain`
#: and `GameShared` come out of Burnout 2's DWARF line tables and Revenge's PDB,
#: `RenderWare` out of the Xbox builds, and the EA middleware names out of the
#: Xbox 360 PDB's module table.
OWNERS = (
    ("criterion", ("alienbrainwork", "alienbrain", "cg4game", "burnout",
                   "criterion", "gamesource", "\\ab\\", "/ab/")),
    ("gameshared", ("gameshared",)),
    ("renderware", ("renderware", "rwsdk", "rwstudio", "rwsud")),
    ("ea-middleware", ("dirtysock", "realcore", "realmemcard", "realsystem",
                       "realstd", "realdebug", "voip", "eacore")),
    ("platform-sdk", ("xbox 360 sdk", "xdk", "sn systems", "sndevkit",
                      "metrowerks", "codewarrior", "程序", "sce", "psp",
                      "sony", "nintendo", "dolphin sdk", "microsoft visual",
                      "program files")),
)

#: Middleware whose presence is worth reporting wherever it is seen.
MIDDLEWARE = ("renderware", "dirtysock", "realcore", "d3d9", "d3dx9",
              "xgraphc", "xonline", "xmedia", "xaud", "x3daud", "xhv", "xmp",
              "xapilib", "xboxkrnl", "vcomp", "libcmt", "apt")

_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s\"'<>|*?]{3,}|[\\/][A-Za-z0-9_.\-]+"
                      r"[\\/][A-Za-z0-9_.\-\\/]{3,}")

#: DWARF-1 tags that declare a named aggregate. Used for counting *things*
#: rather than DIEs — see `Witness.types`.
_DWARF_TYPE_TAGS = ("class_type", "structure_type", "union_type",
                    "enumeration_type")


def classify_path(path):
    """Which tree a source or object path belongs to: see `OWNERS`."""
    low = path.lower()
    for owner, needles in OWNERS:
        for n in needles:
            if n in low:
                return owner
    return "unattributed"


def _sniff_kind(head, path):
    from ..bin import msf
    if msf.sniff_any(head):
        return DATABASE
    from ..bin import container
    if container.identify(head) is not None:
        return IMAGE
    # **A DOL has no magic number, so it cannot be identified from a head.**
    # `container.dol_sniff` earns its confidence by proving every declared
    # section fits inside the file, and that question is unanswerable from the
    # first 4 KB — so head-based identification returns None for every
    # GameCube executable in the corpus, and the sweep that reported
    # "747 artifacts, 747 opened, 0 refused" had never been offered one.
    # The reader was correct and complete the whole time; the selector could
    # not see the files. That is the project's own recorded failure mode --
    # a reader nobody calls is a reader nobody tests — and this is the
    # second instance of it found in the same subsystem.
    #
    # The cheap half of the DOL header *is* answerable from a head: the entry
    # point at +0xE0 must land in GameCube's physical memory window. Gating a
    # whole-file read on that keeps the strong check without reading every
    # candidate in a 53 GB corpus.
    if len(head) >= 0xE4:
        try:
            entry = struct.unpack_from(">I", head, 0xE0)[0]
        except struct.error:
            entry = 0
        if 0x80000000 <= entry < 0x81800000:
            try:
                with open(path, "rb") as fh:
                    blob = fh.read()
            except OSError:
                blob = b""
            if blob and container.identify(blob) is not None:
                return IMAGE
    ext = os.path.splitext(path)[1].lower()
    if ext == ".map":
        return MAP
    # A link map is text and says so in its first lines; checking that beats
    # trusting an extension, which is how `.map` files on a DS disc (tilemaps,
    # binary) would otherwise be handed to a text parser.
    try:
        text = head.decode("latin1")
    except Exception:                                        # noqa: BLE001
        return UNKNOWN
    if "Link map of" in text or "Archive member included" in text:
        return MAP
    return UNKNOWN


class Witness(object):
    """One executable artifact, answering the same questions as every other."""

    def __init__(self, path, kind=UNKNOWN):
        self.path = path
        self.name = os.path.basename(path)
        self.kind = kind
        self.readable = False
        self.refusal = ""
        self.size = 0

        self.container = ""
        self.format = ""
        self.architecture = ""
        self.endianness = ""
        self.platform = ""
        self.entry = 0
        self.image_base = 0

        self.toolchain = ""
        self.linker = ""
        self.build_stamp = ""
        self.build_metadata = collections.OrderedDict()

        self.debug_formats = ()
        self.section_names = ()
        self._exe = None
        self._pdb = None
        self._xex = None
        self._map = None

        self._counts = {}
        self._source_paths = None
        self._strings = None

        self._open()

    # -- opening -----------------------------------------------------------
    def _open(self):
        try:
            self.size = os.path.getsize(self.path)
            with open(self.path, "rb") as fh:
                head = fh.read(4096)
        except OSError as exc:
            self.refusal = "cannot read: %s" % exc
            return
        if self.kind == UNKNOWN:
            self.kind = _sniff_kind(head, self.path)
        try:
            if self.kind == DATABASE:
                self._open_database()
            elif self.kind == IMAGE:
                self._open_image()
            elif self.kind == MAP:
                self._open_map()
            else:
                self.refusal = ("not an executable artifact the SDK "
                                "recognises")
        except Exception as exc:                             # noqa: BLE001
            # A refusal is a value here on purpose: `tools.witness` has to be
            # able to print a row for every artifact, including the ones that
            # do not open, and an exception escaping would end the sweep.
            self.refusal = "%s: %s" % (type(exc).__name__, exc)

    def _blob(self):
        with open(self.path, "rb") as fh:
            return fh.read()

    def _open_image(self):
        from . import executable
        from ..bin import pe, xex
        exe = executable.load(self.path)
        self._exe = exe
        self.readable = True
        self.container = exe.container
        self.format = exe.format
        self.entry = exe.entry
        self.image_base = exe.base
        self.endianness = "little" if exe.little_endian else "big"
        self.architecture = _architecture(exe)
        self.section_names = tuple(s.name for s in exe.sections)
        # `debug_formats()` and `toolchain()` are methods on `Executable`, not
        # properties. Reading them as attributes yielded a bound method, which
        # is truthy and not iterable — so an ELF with 16 MB of DWARF reported
        # *no debug information* and set a `TypeError` refusal beside
        # `readable=True`. Delegation has to match the callee's shape.
        self.debug_formats = tuple(what for _sec, what in exe.debug_formats())
        # ...and `toolchain` next door *is* a property. Delegation means
        # matching each callee's own shape, not picking one and hoping.
        # `Executable.toolchain` answers `"unknown"` rather than `""` when the
        # compiler stamp says nothing. That is right for its caller and wrong
        # as an input here — a XEX's XDK version is a better answer than the
        # word "unknown", so an unknown must not look like a filled field.
        tc = exe.toolchain
        self.toolchain = "" if tc == "unknown" else (tc or "")
        self.platform = _platform_of(exe)
        if exe.container == "XEX":
            self._xex = xex.parse(exe.data, self.name)
            self._xex_metadata()
        if exe.container in ("XEX", "PE"):
            self._pe_metadata()

    def _xex_metadata(self):
        x = self._xex
        self.build_metadata["module"] = x.original_name or "?"
        self.build_metadata["signing"] = x.build_class
        self.build_metadata["encryption"] = x.encryption_name
        self.build_metadata["compression"] = x.compression_name
        self.build_metadata["title_id"] = "0x%08X" % x.title_id
        self.build_metadata["media_id"] = "0x%08X" % x.media_id
        if x.static_libraries:
            v = x.static_libraries[0]
            self.build_metadata["sdk"] = "XDK %d.%d.%d.%d" % (
                v.major, v.minor, v.build, v.qfe)
            self.toolchain = self.toolchain or self.build_metadata["sdk"]

    def _pe_metadata(self):
        from ..bin import pe
        img = self._xex.image if self._xex else pe.parse(
            self._exe.data, self.name)
        if img is None:
            return
        self._pe = img
        if img.timestamp:
            import datetime
            self.build_stamp = datetime.datetime.fromtimestamp(
                img.timestamp, datetime.timezone.utc).strftime(
                    "%Y-%m-%d %H:%M:%SZ")
            self.build_metadata["timestamp"] = self.build_stamp

    def _open_database(self):
        from ..bin import msf
        pdb = msf.parse(self._blob(), self.name)
        self._pdb = pdb
        self.readable = True
        self.container = "MSF 7.00"
        self.format = "pdb"
        self.debug_formats = ("PDB (CodeView)",)
        self.architecture = _pe_machine_name(pdb.machine)
        self.endianness = "little"
        self.linker = pdb.toolchain_build
        self.build_metadata["guid"] = pdb.guid
        self.build_metadata["age"] = str(pdb.age)
        if pdb.toolchain_build:
            self.build_metadata["linker"] = pdb.toolchain_build
        named = pdb.named_streams()
        if named:
            self.build_metadata["named_streams"] = str(len(named))

    def _open_map(self):
        from ..bin import linkmap
        lm = linkmap.read(self.path)
        self._map = lm
        self.readable = True
        self.container = "MAP"
        self.format = type(lm).__name__.replace("LinkMap", "").lower() or "sn"
        self.debug_formats = ("link map (names + addresses)",)
        if isinstance(lm, linkmap.MetrowerksLinkMap):
            self.toolchain = "codewarrior"
            self.build_metadata["references"] = str(len(lm.references))
            self.build_metadata["unreferenced"] = str(len(lm.unreferenced))
            self.build_metadata["linker_defined"] = str(len(lm.linker_defined))

    # -- the common question set -------------------------------------------
    def _count(self, key, fn):
        if key not in self._counts:
            try:
                self._counts[key] = fn()
            except Exception:                                # noqa: BLE001
                self._counts[key] = None
        return self._counts[key]

    @property
    def symbols(self):
        """Number of symbol records the artifact's table holds, or None.

        For an ELF this is **every** `Elf32_Sym` entry -- `sh_size / 16`,
        including the reserved index-0 entry and any unnamed `STT_SECTION`
        symbols -- and not just the named ones, which the docstring used to
        say. The distinction has been read as loss at least once: this returns
        19,241 for the Dominator prototype where the name-keyed store holds
        19,157, and the 84 are index 0 plus one section symbol per section.
        `Software/mdebug/build_gen3_symtab.py` carries the reconciliation and
        `symbols/elfsymtab.unnamed_census` is the instrument.
        """
        def go():
            if self._pdb is not None:
                return len(self._pdb.symbols())
            if self._map is not None:
                return len(getattr(self._map, "symbols", ()) or ())
            if self._exe is not None:
                return len(self._exe.symbols) if self._exe.has_symbols else 0
            return None
        return self._count("symbols", go)

    @property
    def types(self):
        """Number of type records, or None where the format has no notion."""
        def go():
            if self._pdb is not None:
                return self._pdb.type_count
            if self._exe is None:
                return None
            if ".debug" in self.section_names:
                from ..bin import dwarf1
                blob = self._exe.section_bytes(".debug")
                if not blob:
                    return 0
                # **A DIE count is not a type count.** Every compile unit
                # re-emits the types it includes, so the reference build's
                # 353,887 DIEs are 601 classes and 169 enumerations — an
                # overstatement of up to 37x, a standing trap. Count distinct *named* aggregates.
                seen = set()
                for die in dwarf1.dies(blob):
                    if die.tag in _DWARF_TYPE_TAGS:
                        nm = die.attrs.get("name")
                        if nm:
                            seen.add((die.tag, nm))
                return len(seen)
            if ".mdebug" in self.section_names:
                from ..bin import mdebug
                md = mdebug.read(self._exe.data)
                return len(md.structs()) + len(md.enums())
            return 0
        return self._count("types", go)

    @property
    def functions(self):
        def go():
            if self._pdb is not None:
                return sum(1 for s in self._pdb.symbols()
                           if s.kind in ("S_GPROC32", "S_LPROC32",
                                         "S_PUB32_FUNC"))
            if self._exe is not None and self._exe.has_symbols:
                return len(self._exe.symbols_of("FUNC"))
            return None
        return self._count("functions", go)

    @property
    def globals(self):
        def go():
            if self._pdb is not None:
                return sum(1 for s in self._pdb.symbols()
                           if s.kind in ("S_GDATA32", "S_LDATA32"))
            if self._exe is not None and self._exe.has_symbols:
                return len(self._exe.symbols_of("OBJECT"))
            return None
        return self._count("globals", go)

    @property
    def line_info(self):
        """True/False/None — whether statement-level line data is present."""
        if self._pdb is not None:
            return any(m.sym_stream >= 0 for m in self._pdb.modules())
        if self._exe is None:
            return None
        if ".line" in self.section_names:
            return True
        if ".mdebug" in self.section_names:
            return True
        return False

    @property
    def modules(self):
        """Translation units this artifact names, or None."""
        def go():
            if self._pdb is not None:
                return len(self._pdb.modules())
            return None
        return self._count("modules", go)

    def source_paths(self):
        """Every build path this artifact states, de-duplicated, in order."""
        if self._source_paths is not None:
            return self._source_paths
        out = collections.OrderedDict()
        if self._pdb is not None:
            for p in self._pdb.source_paths():
                out[p] = None
        elif self._map is not None:
            for p in sorted(getattr(self._map, "sources", ()) or ()):
                out[p] = None
        elif self._exe is not None:
            for s in self.strings():
                for m in _PATH_RE.finditer(s):
                    t = m.group()
                    if len(t) > 6 and ("\\" in t or "/" in t):
                        out[t] = None
        self._source_paths = tuple(out)
        return self._source_paths

    def source_trees(self):
        """`{owner: count}` over `source_paths()` — who built what."""
        hist = collections.Counter()
        for p in self.source_paths():
            hist[classify_path(p)] += 1
        return dict(hist)

    def strings(self, minimum=6):
        """Printable runs in the artifact's addressed content.

        For an image this is the loadable bytes, so a XEX contributes its
        *decrypted* payload — which is the only reason string mining works on
        Xbox 360 at all.
        """
        if self._strings is not None:
            return self._strings
        blob = b""
        if self._xex is not None and self._xex.basefile:
            blob = self._xex.basefile
        elif self._exe is not None:
            blob = self._exe.data
        elif self._pdb is not None:
            blob = self._blob()
        pat = re.compile(rb"[\x20-\x7e]{%d,}" % minimum)
        self._strings = tuple(m.group().decode("latin1")
                              for m in pat.finditer(blob))
        return self._strings

    def middleware(self):
        """Middleware this artifact names, measured not assumed.

        **Matched on whole tokens, never substrings.** The first version tested
        `"apt" in haystack` and reported the Xbox 360 presentation toolkit as
        present in a PlayStation 2 ELF, because `adapter` contains `apt`. Short
        library names make substring matching actively wrong.
        """
        tokens = set()
        for p in self.source_paths():
            for part in re.split(r"[\\/.\s()\[\],;:+_-]+", p.lower()):
                if part:
                    tokens.add(part)
        for lib in getattr(self._xex, "static_libraries", ()) or ():
            tokens.add(lib.name.lower())
        for lib in getattr(self._xex, "import_libraries", ()) or ():
            tokens.add(lib.name.lower().replace(".xex", "").replace(".exe", ""))
        if self._pdb is not None:
            for m in self._pdb.modules():
                for part in re.split(r"[\\/.\s]+", m.object_file.lower()):
                    if part:
                        tokens.add(part)
        return tuple(sorted(t for t in MIDDLEWARE if t in tokens))

    def imports(self):
        if self._xex is not None:
            return tuple("%s (%d)" % (l.name, l.count)
                         for l in self._xex.import_libraries)
        pe_img = getattr(self, "_pe", None)
        if pe_img is not None:
            return tuple(sorted({i.library for i in pe_img.imports}))
        return ()

    def exports(self):
        pe_img = getattr(self, "_pe", None)
        if pe_img is not None:
            return tuple(e.name for e in pe_img.exports if e.name)
        if self._pdb is not None:
            return ()
        return ()

    # -- the row a matrix prints -------------------------------------------
    def capabilities(self):
        """The same keys for every artifact, so a matrix can be built."""
        return collections.OrderedDict((
            ("name", self.name),
            ("kind", self.kind),
            ("readable", self.readable),
            ("refusal", self.refusal),
            ("container", self.container),
            ("architecture", self.architecture),
            ("endianness", self.endianness),
            ("platform", self.platform),
            ("debug", ", ".join(self.debug_formats)),
            ("symbols", self.symbols),
            ("types", self.types),
            ("functions", self.functions),
            ("globals", self.globals),
            ("line_info", self.line_info),
            ("modules", self.modules),
            ("source_paths", len(self.source_paths())),
            ("imports", len(self.imports())),
            ("exports", len(self.exports())),
            ("toolchain", self.toolchain or self.linker),
            ("build", self.build_stamp),
        ))

    def __repr__(self):
        return "<Witness %s %s %s>" % (
            self.name, self.kind,
            "readable" if self.readable else "refused")


# --------------------------------------------------------------- helpers ----
def _pe_machine_name(machine):
    from ..bin import pe
    return pe.machine_name(machine) if machine else ""


def _architecture(exe):
    """Architecture from whatever the container states.

    ELF and PE both carry a machine id and they are *different numbering
    schemes*, so the id alone is not an answer — the container decides which
    table to read it in.
    """
    if exe.container in ("PE", "XEX"):
        return _pe_machine_name(exe.machine)
    if exe.container == "ELF":
        return {8: "mips", 0x3E: "x86-64", 3: "i386",
                20: "powerpc"}.get(exe.machine, "machine %s" % exe.machine)
    if exe.container == "XBE":
        return "i386"
    if exe.container == "DOL":
        return "powerpc"
    return ""


def _platform_of(exe):
    """The console, derived from the container and the architecture.

    A container almost determines a platform in this corpus: XBE is Xbox, DOL
    is GameCube, XEX is Xbox 360. ELF is the ambiguous one — PS2 and PSP both
    use it — and it is left to the caller's own corpus metadata rather than
    guessed here.
    """
    return {"XBE": "xbox", "DOL": "gamecube", "XEX": "x360"}.get(
        exe.container, "")


def platform_of(exe):
    """The console this artifact was built for, or `""`. Witness "content".

    The public entry point for `_platform_of`: the mapping from container to
    console lives here because this module is where the build panel already
    reads it, and `core.identify` asks it rather than keeping a second copy.
    Answers in this module's own words (`gamecube`); a caller comparing against
    the project's short codes normalizes through
    `core.identity.PLATFORM_WORDS`, which is the table for that.
    """
    return _platform_of(exe)


def open_artifact(path, kind=UNKNOWN):
    """A `Witness` for any executable artifact. Never raises for content."""
    return Witness(path, kind)

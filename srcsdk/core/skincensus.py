r"""
srcsdk.core.skincensus — the vehicle skin census, as one dated file.

A number in a sentence a person reads is a census claim, and a census claim
belongs to the measurement that established it rather than to the module that
happens to say it out loud. `model.vehicleskin` used to spell **7,118**,
**3,127**, **2,045** and **1,946** into its refusal sentences: they were true
when they were typed and there was nothing in the tree that could ever have
told anybody they had stopped being true. That is the shape register row
**RC-T5** exists to remove — *"a number in a user sentence is a census claim;
A owns censuses"*.

So the numbers live in `knowledge/skin_census.json`, beside
`content_census.json`, which is the same kind of thing for the same reason:
measured knowledge about the corpus rather than code — and this reader sits in
`core/` beside `core.attestation`, which reads that neighbour for exactly this
reason: `knowledge/` is where a measurement is kept, not where it is read from.
The file is written by

    python reconciliation/harnesses/skincorpus.py census

over every `.bgv`/`.btv` the corpus holds, and it is **the one source**. No
surface may type a denominator of its own; every sentence formats from this.

What the file carries, and why each field is in it
--------------------------------------------------
`generated` and `corpus_root` say **when** and **over what**, so a reader can
go and take it again. `tree` is `suiterun.tree_digest()` at the moment of the
measurement, which names the whole `srcsdk` source the census ran against.

`sources` is the narrow half and the load-bearing one: the sha256 of every
module whose behaviour *decides* the counts — the writer that answers "is
there a writable skin here?" and the codecs it asks. A census taken before one
of those modules changed is not a stale date, it is a **wrong number in a
sentence a person is reading**, and `stale()` makes that a red test rather
than a silent claim. A census result that cannot go stale in a way anybody
notices is the same class of defect as the typed number it replaced.

When the file is absent
-----------------------
`census()` returns an unmeasured census — every count zero and `measured`
False — and never raises. `core.attestation` made the same choice for the same
reason: the SDK must still open files on a machine that has never run the
audit. What must NOT happen is a sentence that carries a number anyway, so the
callers ask `measured` and say the shape of the fact without a count when the
answer is no. Silence about the count, never an invented one.

Stdlib-only. No I/O beyond one read of one small file, memoized on the file's
own (size, mtime) so an edit is picked up without re-reading it per sentence.
"""
import hashlib
import json
import os

from . import library as _library

#: Where the generated census lives. Beside `content_census.json`, because it
#: is measured knowledge about the corpus rather than code. The path is
#: composed the way `core.attestation.CENSUS_PATH` composes its own.
CENSUS_PATH = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "knowledge", "skin_census.json")

#: Schema version. Bumped when the shape changes, so a stale file is refused
#: rather than half-read — `core.attestation.SCHEMA`'s rule, and its wording.
SCHEMA = 1

#: The `Software/` directory: `core/` -> `srcsdk/` -> here. `sources` is keyed
#: on paths relative to it so the file is machine-independent.
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

#: **The modules whose behaviour decides the counts**, and not one more.
#:
#: `vehicleskin.skin_of` is what answers "does this file state a writable
#: skin?", so it decides `with_a_writable_skin` and every `refused_by_*` row;
#: it asks `codecs.bgv` for the texture record, `codecs.txd` for the raster and
#: the CLUT layout, and `model.texture` for which depths can be encoded. Widen
#: this list and a census goes stale for edits that cannot move a number, which
#: is the way a staleness check gets switched off. Narrow it and a real change
#: passes unnoticed.
SOURCES = (
    "srcsdk/model/vehicleskin.py",
    "srcsdk/codecs/bgv.py",
    "srcsdk/codecs/txd.py",
    "srcsdk/model/texture.py",
)


def source_digest(relpath):
    """The sha256 of one source file, or `""` when it is not on this machine."""
    path = os.path.join(ROOT, relpath.replace("/", os.sep))
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return ""


def source_digests():
    """`{relpath: sha256}` for every module in `SOURCES`, now."""
    return dict((rel, source_digest(rel)) for rel in SOURCES)


def count(n):
    """A count as a person reads it: `1946` -> `1,946`.

    One spelling, in one place. The defect this replaces shipped in
    `vehicleskin.NOT_INDEXED`, which rendered *"3127 of 3,127"* — the same
    number twice, once with a separator and once without, because one half was
    a `%d` and the other was typed into the string.
    """
    return "{:,}".format(int(n))


class SkinCensus(object):
    """One taking of the skin census: what it counted, and what it ran on."""

    __slots__ = ("generated", "tree", "corpus_root", "sources", "files",
                 "by_platform", "writable", "writable_by_platform",
                 "refused_by_platform", "compressed", "compressed_by_platform",
                 "depth", "clut_entries", "pixels_offset", "schemes", "shape")

    def __init__(self, generated="", tree="", corpus_root="", sources=None,
                 files=0, by_platform=None, writable=0,
                 writable_by_platform=None, refused_by_platform=None,
                 compressed=0, compressed_by_platform=None, depth=None,
                 clut_entries=None, pixels_offset=None, schemes=None,
                 shape=None):
        self.generated = generated
        self.tree = tree
        self.corpus_root = corpus_root
        self.sources = dict(sources or {})
        self.files = int(files)
        self.by_platform = dict(by_platform or {})
        self.writable = int(writable)
        self.writable_by_platform = dict(writable_by_platform or {})
        #: `{reason-key: {platform: count}}` — the refusals, kept per platform
        #: because every refusal sentence in `vehicleskin` is an argument about
        #: a platform and needs to be able to name one.
        self.refused_by_platform = dict(refused_by_platform or {})
        self.compressed = int(compressed)
        self.compressed_by_platform = dict(compressed_by_platform or {})
        #: Value histograms over the files with a writable skin. Each is a
        #: `{value-as-string: count}` so JSON round-trips it unchanged.
        self.depth = dict(depth or {})
        self.clut_entries = dict(clut_entries or {})
        self.pixels_offset = dict(pixels_offset or {})
        self.schemes = dict(schemes or {})
        self.shape = dict(shape or {})

    # ---- what a sentence may ask -------------------------------------------
    @property
    def measured(self):
        """Has this census been taken at all? A sentence asks before counting."""
        return self.files > 0

    def platform(self, name):
        """How many files of one platform the census read."""
        return int(self.by_platform.get(name, 0))

    def refused(self, key):
        """How many files were refused for `key`, over every platform."""
        return sum(int(v) for v in
                   (self.refused_by_platform.get(key) or {}).values())

    def refused_platforms(self, key):
        """Which platforms `key` was refused on, in the census's own order."""
        return tuple(self.refused_by_platform.get(key) or ())

    def only(self, histogram):
        """The one value a histogram holds, or `None` when it holds more.

        Written for the facts the corpus states unanimously — 8 bpp, 256 CLUT
        entries, `cpPixels` at `+592`. `None` is the interesting answer: it
        means a sentence that says *"always"* has stopped being true and the
        caller has to say what it found instead.
        """
        if len(histogram) != 1:
            return None
        return list(histogram)[0]

    # ---- staleness ---------------------------------------------------------
    def stale(self):
        """`((path, recorded, current), ...)` for every source that has moved.

        Empty means the census was taken against exactly the modules that are
        here now. Anything else is a census whose numbers describe code that is
        no longer in the tree, which is the failure this class exists to make
        visible: a sentence carrying a measured-looking number that nothing
        measured.
        """
        out = []
        for rel in SOURCES:
            recorded = str(self.sources.get(rel, ""))
            current = source_digest(rel)
            if recorded != current:
                out.append((rel, recorded, current))
        return tuple(out)

    def _asdict(self):
        return {"schema": SCHEMA, "generated": self.generated,
                "tree": self.tree,
                # Portable: the absolute path named the account that ran it.
                "corpus_root": _library.portable(self.corpus_root),
                "sources": dict(self.sources), "files": self.files,
                "by_platform": dict(self.by_platform),
                "with_a_writable_skin": self.writable,
                "writable_by_platform": dict(self.writable_by_platform),
                "refused_by_platform": dict(self.refused_by_platform),
                "compressed": self.compressed,
                "compressed_by_platform": dict(self.compressed_by_platform),
                "depth": dict(self.depth),
                "clut_entries": dict(self.clut_entries),
                "pixels_offset": dict(self.pixels_offset),
                "schemes": dict(self.schemes), "shape": dict(self.shape)}

    @classmethod
    def _fromdict(cls, d):
        return cls(generated=d.get("generated", ""), tree=d.get("tree", ""),
                   corpus_root=d.get("corpus_root", ""),
                   sources=d.get("sources"), files=d.get("files", 0),
                   by_platform=d.get("by_platform"),
                   writable=d.get("with_a_writable_skin", 0),
                   writable_by_platform=d.get("writable_by_platform"),
                   refused_by_platform=d.get("refused_by_platform"),
                   compressed=d.get("compressed", 0),
                   compressed_by_platform=d.get("compressed_by_platform"),
                   depth=d.get("depth"), clut_entries=d.get("clut_entries"),
                   pixels_offset=d.get("pixels_offset"),
                   schemes=d.get("schemes"), shape=d.get("shape"))

    def __repr__(self):
        if not self.measured:
            return "<SkinCensus unmeasured>"
        return "<SkinCensus %s: %s files, %s writable>" % (
            self.generated, count(self.files), count(self.writable))


#: The unmeasured answer, shared. Immutable in practice: nothing mutates a
#: census, and handing every caller the same object keeps "no census" from
#: costing a file stat per sentence.
UNMEASURED = SkinCensus()

_CACHE = [None, None]                  # (size, mtime_ns) -> SkinCensus


def census(path=""):
    """The census, or `UNMEASURED` when there is none on this machine.

    Never raises: an absent, unreadable or wrong-schema file is *"nothing has
    been measured"*, which every caller can say out loud. Memoized on the
    file's own `(size, mtime_ns)` rather than outright, because a memo that
    cannot see a re-taken census is `suiterun.tree_digest`'s GE-120 bug in a
    third place.
    """
    target = path or CENSUS_PATH
    try:
        st = os.stat(target)
        shape = (target, st.st_size, st.st_mtime_ns)
    except OSError:
        return UNMEASURED
    if _CACHE[0] == shape:
        return _CACHE[1]
    try:
        with open(target, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return UNMEASURED
    if not isinstance(data, dict) or int(data.get("schema", 0)) != SCHEMA:
        return UNMEASURED
    result = SkinCensus._fromdict(data)
    _CACHE[0], _CACHE[1] = shape, result
    return result

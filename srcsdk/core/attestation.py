"""
srcsdk.core.attestation — what an extension has been *observed* to hold.

    for u in attestation.usages(".ac3"):
        print(u.content, u.files, u.titles)

    ->  Car model (Gen 0, AI, detail 3)     90 files   Burnout 1
        Dolby Digital (AC-3) in IEC 61937   36 files   Burnout 1

**Polymorphism is the ordinary case, and this is the module that says so.**

`core.identify` answers *"what is this one file?"*. That question has a sibling
the SDK could not previously ask: *"what does this extension turn out to be, in
practice, across everything we hold?"* Without it, every surface was forced to
write `.ac3 is a Generation 0 AI car` — a singular claim about an extension
that demonstrably names two formats — and a file holding the other one looked
like an anomaly instead of a second attested usage.

A census, not a table
---------------------
Nothing here is authored. `tools.contentaudit --census` classifies **every file
in the corpus by content** and writes what it found; this module reads it back.
So an extension gains a second usage by a file existing, not by somebody
remembering to add a row — the same derivation rule that made
`core.formats.codec` trustworthy after it spent months as a stale hand copy.

**The census is evidence, and it is dated.** `Census.generated` is the day it
was taken and `Census.files` the corpus size it saw; a caller comparing that
against today's corpus can tell whether it has gone stale. When the file is
absent, `census()` returns an empty one that answers every question with
"nothing has been measured" rather than raising — the Explorer must still open
files on a machine that has never run the audit.

Grades, not a new scale
-----------------------
A usage carries a `core.provenance` grade, and it is derived from *how* the
content was recognized, never asserted:

    OBS   a declared signature matched — the bytes say so
    SUP   a codec's structural check accepted them
    UNK   nothing named it; the usage is "unidentified", which is still a fact
          about the extension worth counting

There is deliberately no fourth. Two answers to "how sure are we?" with no way
to compare them is the failure `model.experiment` already refuses.

Stdlib-only.
"""
import collections
import json
import os

from . import library as _library

#: Where the generated census lives. Beside the knowledge layer, because it is
#: measured knowledge about the corpus rather than code.
CENSUS_PATH = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "knowledge", "content_census.json")

#: Schema version. Bumped when the shape changes, so a stale file is refused
#: rather than half-read.
SCHEMA = 1


class Usage(object):
    """One content class an extension has been observed to carry."""

    __slots__ = ("content", "family", "probe", "files", "titles", "platforms",
                 "grade")

    def __init__(self, content, family="", probe="", files=0, titles=(),
                 platforms=(), grade="UNK"):
        self.content = content
        self.family = family
        #: The probe that recognized it — the *reason* this usage is attested,
        #: and what a reader needs in order to go and check.
        self.probe = probe
        self.files = files
        self.titles = tuple(titles)
        self.platforms = tuple(platforms)
        self.grade = grade

    @property
    def identified(self):
        """Is this a named format, or the count of what nobody could name?"""
        return self.probe != ""

    def _asdict(self):
        return {"content": self.content, "family": self.family,
                "probe": self.probe, "files": self.files,
                "titles": list(self.titles), "platforms": list(self.platforms),
                "grade": self.grade}

    @classmethod
    def _fromdict(cls, d):
        return cls(d.get("content", ""), d.get("family", ""),
                   d.get("probe", ""), int(d.get("files", 0)),
                   d.get("titles") or (), d.get("platforms") or (),
                   d.get("grade", "UNK"))

    def __repr__(self):
        return "<Usage %s x%d>" % (self.content, self.files)


class Census(object):
    """Every extension's attested usages, as one dated measurement."""

    __slots__ = ("generated", "files", "corpus_root", "_by_ext")

    def __init__(self, generated="", files=0, corpus_root="", by_ext=None):
        self.generated = generated
        self.files = files
        self.corpus_root = corpus_root
        self._by_ext = by_ext or {}

    @property
    def available(self):
        """Has anybody run the audit? **Not the same as "has no usages".**

        A surface that cannot tell these apart tells a user an extension has
        one known usage when in fact nothing has ever been measured.
        """
        return bool(self._by_ext)

    def usages(self, ext):
        """`[Usage]` for this extension, most files first. Never raises."""
        return tuple(self._by_ext.get((ext or "").lower(), ()))

    def identified_usages(self, ext):
        """Only the usages that name a format — what a user calls "uses"."""
        return tuple(u for u in self.usages(ext) if u.identified)

    def polymorphic(self, ext):
        """Does this extension carry more than one *named* content class?"""
        return len(self.identified_usages(ext)) > 1

    def measured(self, ext):
        """Was this extension in the corpus when the census was taken?

        **Not the same as having no usages**, and the difference is the whole
        value of the field: an extension the census never saw yields `None`
        from `Verdict.expected`, while one it saw and never saw holding *this*
        content yields `False`. Collapsing them reported every `.dic` in the
        Explorer as an unattested surprise, because the census run that was
        loaded at the time covered two extensions.
        """
        return (ext or "").lower() in self._by_ext

    def attests(self, ext, probe):
        """Has this extension been seen holding content this probe named?

        `None` when the extension was never measured, so a caller can tell
        *"never seen"* from *"never looked"*.

        Keyed on the **probe**, not on the label: a label is display text and
        may be reworded, while a probe name is the identity of the test that
        recognized the bytes.
        """
        if not self.measured(ext):
            return None
        if not probe:
            return False
        return any(u.probe == probe for u in self.usages(ext))

    def extensions(self):
        return tuple(sorted(self._by_ext))

    def summary(self):
        ident = sum(1 for e in self._by_ext if self.polymorphic(e))
        return {"generated": self.generated, "corpus_files": self.files,
                "extensions": len(self._by_ext), "polymorphic": ident}

    # -- persistence -------------------------------------------------------
    def _asdict(self):
        return {
            "schema": SCHEMA,
            "generated": self.generated,
            # Where the census ran, as a shipped record may say it: the
            # absolute path named the account that ran it (RC17, 2026-09-11).
            "corpus_root": _library.portable(self.corpus_root),
            "files": self.files,
            "extensions": collections.OrderedDict(
                (e, [u._asdict() for u in self._by_ext[e]])
                for e in sorted(self._by_ext)),
        }

    def write(self, path=None):
        path = path or CENSUS_PATH
        folder = os.path.dirname(path)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self._asdict(), fh, indent=1)
            fh.write("\n")
        return path

    @classmethod
    def read(cls, path=None):
        """The census on disk, or an empty one. **Never raises.**"""
        path = path or CENSUS_PATH
        try:
            with open(path, "r", encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:                                    # noqa: BLE001
            return cls()
        if d.get("schema") != SCHEMA:
            # A file from an older shape is not half-read: a partly-understood
            # census would report absences that are really schema drift.
            return cls()
        by_ext = {}
        for ext, rows in (d.get("extensions") or {}).items():
            us = [Usage._fromdict(r) for r in rows]
            us.sort(key=lambda u: (-u.files, u.content))
            by_ext[ext] = us
        return cls(d.get("generated", ""), int(d.get("files", 0)),
                   d.get("corpus_root", ""), by_ext)


_CACHE = {}


def census(path=None, reload=False):
    """The census, read once per process."""
    key = path or CENSUS_PATH
    if reload or key not in _CACHE:
        _CACHE[key] = Census.read(key)
    return _CACHE[key]


def forget():
    """Drop the cache. For tests, and for a tool that has just rewritten it."""
    _CACHE.clear()


# -- the convenience wrappers every surface uses -----------------------------
def usages(ext):
    return census().usages(ext)


def identified_usages(ext):
    return census().identified_usages(ext)


def polymorphic(ext):
    return census().polymorphic(ext)


def attests(ext, probe):
    return census().attests(ext, probe)


def measured(ext):
    return census().measured(ext)


def available():
    return census().available


# -- building it -------------------------------------------------------------
def build(rows, generated="", corpus_root="", files=0):
    """A `Census` from `tools.contentaudit`'s rows.

    Takes the audit's rows rather than walking the corpus itself, because the
    audit has already done the expensive part and a second walk would be a
    second answer to *"what is in this file?"*.

    `rows` is any iterable of objects carrying `ext`, `detected`, `family`,
    `probe`, `path`. **A row whose probe is empty is still counted** — how much
    of an extension nobody can identify is a fact about that extension, and
    dropping it would make every extension look fully understood.
    """
    per = collections.defaultdict(dict)
    for r in rows:
        ext = (getattr(r, "ext", "") or "").lower()
        if not ext:
            continue
        probe = getattr(r, "probe", "") or ""
        label = getattr(r, "detected", "") or "not identified"
        key = probe or "\x00unidentified"
        slot = per[ext].setdefault(key, {
            "content": label, "family": getattr(r, "family", "") or "",
            "probe": probe, "files": 0, "titles": set(), "platforms": set()})
        slot["files"] += 1
        title, platform = _origin(getattr(r, "path", ""), corpus_root)
        if title:
            slot["titles"].add(title)
        if platform:
            slot["platforms"].add(platform)

    by_ext = {}
    for ext, slots in per.items():
        us = [Usage(s["content"], s["family"], s["probe"], s["files"],
                    tuple(sorted(s["titles"])), tuple(sorted(s["platforms"])),
                    _grade(s["probe"]))
              for s in slots.values()]
        us.sort(key=lambda u: (-u.files, u.content))
        by_ext[ext] = us
    return Census(generated, files, corpus_root, by_ext)


def _grade(probe):
    """How strongly this usage is attested, from **how it was recognized**.

    `core.provenance`'s grades, reused rather than a fourth scale. The mapping
    is the same ranking `core.identify` already uses: a declared signature is
    content evidence; a structural sniff is a heuristic; nothing at all is
    nothing at all.
    """
    from . import provenance
    if not probe:
        return provenance.UNK
    if probe in ("structural",):
        return provenance.INF
    if probe.endswith(".sniff") or probe in _SNIFF_PROBES():
        return provenance.SUP
    return provenance.OBS


def _SNIFF_PROBES():
    """Codec names whose identification comes from `sniff()`, not a magic."""
    try:
        from .. import codecs                                # noqa: F401
        from ..codecs import base as codec_base
        return frozenset(c.name for c in codec_base.registry()
                         if c.magic is None)
    except Exception:                                        # noqa: BLE001
        return frozenset()


def _origin(path, corpus_root):
    """`(title, platform)` for a corpus path, from the build directory's name.

    Read through `core.corpus.parse_canonical`, which owns the convention, so a
    change to the naming scheme is one edit and not one per consumer. A path
    outside the corpus, or a directory that is not in the convention, yields
    `("", "")` — silently, because the census is about extensions and a file
    whose provenance cannot be parsed still counts toward its extension.
    """
    if not path:
        return ("", "")
    try:
        from . import corpus as corpus_mod
        rel = os.path.relpath(path, corpus_root) if corpus_root else path
        first = rel.replace("\\", "/").split("/")[0]
        got = corpus_mod.parse_canonical(first)
    except Exception:                                        # noqa: BLE001
        return ("", "")
    if got is None:
        return ("", "")
    return (getattr(got, "title", "") or "",
            getattr(got, "platform", "") or "")

"""
srcsdk.core.publication — a magazine is a family of publications, and a
publication numbers its own issues.

The level above `core.carrier`. A carrier is one physical pressing; this is
what that pressing was an *installment of*, and it exists because the archive
filenames the project inherited flatten four things into one string:

    "Official PlayStation 2 Magazine Demo 34 (Germany) (En,De)"
     \\_______ publication ______/ \\_ issue _/  \\_region_/ \\_langs_/

and one of those four is **wrong**.

Why the German edition is a sibling, not a translation
-------------------------------------------------------
Read off the discs and cross-checked against *demo pals*:

===================================  ============  ==========================
our carrier (Redump's filename)      serial        what the magazine called it
===================================  ============  ==========================
…Magazine Demo 15 (Germany)          `SCED-50685`  **OPS2M Germany 2002/02**
…Magazine Demo 61 (Germany)          `SCED-53209`  **OPS2M Germany 2005/07**
…Magazine Demo 64 (Germany)          `SCED-53212`  **OPS2M Germany 2005/10**
…Magazine Demo 72 (Germany)          `SCED-54051`  **OPS2M Germany 06–2006**
…Magazine Demo 84 (Germany)          `SCED-54758`  **OPS2M Germany 2007/04**
===================================  ============  ==========================

**The German magazine numbered its discs by year and month.** Redump aligned
two independent schemes under one label, and a model that stores *"Demo 84
(Germany)"* as a German issue number inherits that alignment as though it were
a fact.

So `Publication.numbering` is a field, and `Issue` **refuses a designation its
publication's scheme cannot express**. That is not tidiness; it is the one
mechanism that makes the mistake unrepresentable.

Under-merge
-----------
`Relationship.equivalence` has three states and starts at the weakest:

    not-established        they share branding and nothing more is proven
    content-equivalent     measured: their carriers ship identical components
    editorially-equivalent  a source states they are the same issue

Only *measured shared content* or *an explicit editorial statement* may raise
it. **A split is cheap to collapse; a wrong merge is expensive to unwind**, and
nothing here merges on a shared title.

Every level is optional
-----------------------
A kiosk disc belongs to no publication. `Carrier.issue` is empty far more often
than it is filled, and a consumer that cannot render a carrier without a
publication is broken rather than under-supplied.

Stdlib-only. The data lives in `Reversing/Documentation/publications.json`;
this module reads it and never writes it.
"""
import collections
import io
import json
import os
import re

__all__ = ["Family", "Publication", "Issue", "Relationship", "Catalogue",
           "Publications", "load", "forget", "NUMBERING", "EQUIVALENCE",
           "normalise_catalogue", "catalogue_from_boot",
           "designation_fits", "DATA"]

DATA = "publications.json"

#: How a publication numbers its installments. Closed, because the whole point
#: is that a designation must be checkable against a scheme.
SEQUENTIAL = "sequential"      # "34"
YEAR_MONTH = "year-month"      # "2002/02", "06-2006"
VOLUME = "volume"              # "Volume 11"
NAMED = "named"                # "Crime Special", "Yearbook 2002"
UNKNOWN_NUMBERING = "unknown"
NUMBERING = (SEQUENTIAL, YEAR_MONTH, VOLUME, NAMED, UNKNOWN_NUMBERING)

#: How strongly two publications are known to be the same thing.
NOT_ESTABLISHED = "not-established"
CONTENT_EQUIVALENT = "content-equivalent"
EDITORIALLY_EQUIVALENT = "editorially-equivalent"
EQUIVALENCE = (NOT_ESTABLISHED, CONTENT_EQUIVALENT, EDITORIALLY_EQUIVALENT)

_SEQ = re.compile(r"^\d{1,4}$")
_YM = re.compile(r"^(?:\d{4}[-/]\d{1,2}|\d{1,2}[-/]\d{4})$")
_VOL = re.compile(r"^(?:volume|vol\.?)\s*\d+$", re.I)

#: A catalog number as it appears across Redump, a disc's own volume
#: descriptor and *demo pals*: `SCED-51569`, `SCED_51569`, `SCED 51569`,
#: `sced51569`. One shape reaches the index.
_CAT = re.compile(r"^\s*([A-Za-z]{2,5})[\s_-]*([0-9]{3,6})([A-Za-z0-9\-]*)\s*$")


class ModelError(ValueError):
    """A record that cannot be stored without losing the thing it records."""


def normalise_catalogue(text):
    """`SCED-51569` from any of its spellings, or "" if it is not one."""
    m = _CAT.match(str(text or ""))
    if not m:
        return ""
    suffix = (m.group(3) or "").strip("-_ ").upper()
    return "%s-%s%s" % (m.group(1).upper(), m.group(2),
                        "-" + suffix if suffix else "")


def catalogue_from_boot(name):
    """`SLUS-21050` from a PS2 boot filename like `SLUS_210.50`, or "".

    **A boot filename is a catalog number in ISO 9660's 8.3 clothing.** The
    medium may not hold a name longer than eight characters and a dot, so
    `SLUS-21050` is written `SLUS_210.50` — and the dot there belongs to the
    serial rather than to a suffix, which `core.identify` already has to know
    to stop `.50` being read as an extension.

    It lives here because this module owns how a catalog number is spelled,
    and it is a separate function from `normalise_catalogue` on purpose: that
    one folds the spellings a human or a catalog site writes, and refusing
    `SLUS_210.50` is correct there because those four extra characters are not
    a variant anybody types. A caller that fed a boot name to it got `""` and,
    in the first version of `tools.modoffer`, shipped a package whose target
    was the empty string.
    """
    text = "".join(ch for ch in str(name or "").upper()
                   if ch.isalnum())
    if len(text) < 5:
        return ""
    head = text[:4]
    tail = text[4:]
    if not head.isalpha() or not tail.isdigit():
        return ""
    return "%s-%s" % (head, tail)


def designation_fits(numbering, designation):
    """Can this publication's scheme express this designation?

    The check that makes *"Demo 84 (Germany)"* unrepresentable as a German
    issue number. `unknown` accepts anything, because refusing a designation on
    the basis of a scheme nobody has measured would be inventing a constraint.
    """
    d = str(designation or "").strip()
    if not d:
        return False
    if numbering == UNKNOWN_NUMBERING:
        return True
    if numbering == SEQUENTIAL:
        return bool(_SEQ.match(d))
    if numbering == YEAR_MONTH:
        return bool(_YM.match(d))
    if numbering == VOLUME:
        return bool(_VOL.match(d))
    if numbering == NAMED:
        return not _SEQ.match(d)
    return False


class Family(object):
    """A magazine brand across territories. Holds nothing territorial."""

    __slots__ = ("id", "name", "publisher", "platform", "notes")

    def __init__(self, fid, name, publisher="", platform="", notes=None):
        self.id = str(fid or "").strip()
        self.name = str(name or "").strip()
        if not self.id or not self.name:
            raise ModelError("a family needs an id and a name")
        self.publisher = publisher
        self.platform = platform
        self.notes = list(notes or ())

    def to_json(self):
        return {n: getattr(self, n) for n in self.__slots__}

    def __repr__(self):
        return "<Family %s>" % self.name


class Publication(object):
    """One territorial edition, **with its own numbering scheme**."""

    __slots__ = ("id", "family", "name", "edition", "numbering",
                 "territories", "publisher", "references", "notes")

    def __init__(self, pid, family, name, numbering=UNKNOWN_NUMBERING, **kw):
        self.id = str(pid or "").strip()
        self.family = str(family or "").strip()
        self.name = str(name or "").strip()
        if not self.id or not self.name:
            raise ModelError("a publication needs an id and a name")
        if numbering not in NUMBERING:
            raise ModelError("%r is not a numbering scheme; one of %s"
                             % (numbering, ", ".join(NUMBERING)))
        self.numbering = numbering
        self.edition = kw.get("edition", "")
        self.territories = list(kw.get("territories") or ())
        self.publisher = kw.get("publisher", "")
        self.references = dict(kw.get("references") or {})
        self.notes = list(kw.get("notes") or ())

    def to_json(self):
        return {n: getattr(self, n) for n in self.__slots__}

    def __repr__(self):
        return "<Publication %s [%s]>" % (self.name, self.numbering)


class Issue(object):
    """One installment, designated in **its own publication's** scheme."""

    __slots__ = ("id", "publication", "designation", "published", "notes")

    def __init__(self, iid, publication, designation, numbering=None, **kw):
        self.id = str(iid or "").strip()
        self.publication = str(publication or "").strip()
        self.designation = str(designation or "").strip()
        if not self.id or not self.publication or not self.designation:
            raise ModelError("an issue needs an id, a publication and a "
                             "designation")
        if numbering is not None and not designation_fits(numbering,
                                                          self.designation):
            raise ModelError(
                "%r cannot be an issue of a %s publication. This is the check "
                "that stops Redump's 'Demo 84 (Germany)' being stored as a "
                "German issue number when the German magazine numbered by "
                "year and month." % (self.designation, numbering))
        self.published = kw.get("published", "")
        self.notes = list(kw.get("notes") or ())

    def to_json(self):
        return {n: getattr(self, n) for n in self.__slots__}

    def __repr__(self):
        return "<Issue %s %s>" % (self.publication, self.designation)


class Relationship(object):
    """Two publications, and how strongly they are known to be one thing."""

    __slots__ = ("left", "right", "kind", "equivalence", "evidence")

    def __init__(self, left, right, kind="sibling",
                 equivalence=NOT_ESTABLISHED, evidence=""):
        self.left, self.right, self.kind = left, right, kind
        if equivalence not in EQUIVALENCE:
            raise ModelError("%r is not an equivalence; one of %s"
                             % (equivalence, ", ".join(EQUIVALENCE)))
        if equivalence != NOT_ESTABLISHED and not evidence:
            raise ModelError(
                "raising equivalence above %r requires evidence -- measured "
                "shared content digests, or a source stating the two are the "
                "same issue. A split is cheap to collapse; a wrong merge is "
                "not." % NOT_ESTABLISHED)
        self.equivalence = equivalence
        self.evidence = evidence

    def to_json(self):
        return {n: getattr(self, n) for n in self.__slots__}

    def __repr__(self):
        return "<%s %s~%s [%s]>" % (self.kind, self.left, self.right,
                                    self.equivalence)


Catalogue = collections.namedtuple("Catalogue", "number issue carrier source")


class Publications(object):
    """The hierarchy, and the queries `core.carrier` and the Explorer ask."""

    def __init__(self, families=(), publications=(), issues=(),
                 relationships=(), catalogues=(), meta=None):
        self.families = {f.id: f for f in families}
        self.publications = {p.id: p for p in publications}
        self.issues = {i.id: i for i in issues}
        self.relationships = list(relationships)
        self.meta = dict(meta or {})
        self._by_cat = {}
        for c in catalogues:
            n = normalise_catalogue(c.number)
            if n:
                self._by_cat[n] = c

    # -- lookup ------------------------------------------------------------
    def family(self, fid):
        return self.families.get(fid)

    def publication(self, pid):
        return self.publications.get(pid)

    def issue(self, iid):
        return self.issues.get(iid)

    def issues_of(self, pid):
        return tuple(sorted((i for i in self.issues.values()
                             if i.publication == pid),
                            key=lambda i: (i.published or "", i.designation)))

    def publications_of(self, fid):
        return tuple(sorted((p for p in self.publications.values()
                             if p.family == fid), key=lambda p: p.name))

    def by_catalogue(self, number):
        """The catalog row for any spelling of a number, or None."""
        return self._by_cat.get(normalise_catalogue(number))

    def issue_for_catalogue(self, number):
        row = self.by_catalogue(number)
        return self.issues.get(row.issue) if row else None

    def siblings_of(self, pid):
        """[(Publication, Relationship)] — never merged, always listed."""
        out = []
        for r in self.relationships:
            other = (r.right if r.left == pid else
                     r.left if r.right == pid else None)
            if other and other in self.publications:
                out.append((self.publications[other], r))
        return tuple(out)

    def chain(self, catalogue):
        """`[(level, label, detail)]` from family down to carrier.

        What the Explorer renders. **Every level is optional** — a kiosk disc
        answers with one row and that is a complete answer.
        """
        out = []
        row = self.by_catalogue(catalogue)
        iss = self.issues.get(row.issue) if row else None
        pub = self.publications.get(iss.publication) if iss else None
        fam = self.families.get(pub.family) if pub else None
        if fam is not None:
            out.append(("family", fam.name,
                        "%s%s" % (fam.publisher,
                                  " -- " + fam.platform if fam.platform
                                  else "")))
        if pub is not None:
            out.append(("publication", pub.name,
                        "numbers its instalments %s%s"
                        % (pub.numbering,
                           "; " + ", ".join(pub.territories)
                           if pub.territories else "")))
        if iss is not None:
            out.append(("issue", iss.designation,
                        "published %s" % iss.published if iss.published
                        else "publication date not recorded"))
        if row is not None:
            out.append(("carrier", normalise_catalogue(row.number),
                        row.source or ""))
        if not out:
            out.append(("carrier", normalise_catalogue(catalogue) or
                        str(catalogue),
                        "no publication is recorded for this catalogue "
                        "number -- a kiosk, press or standalone disc belongs "
                        "to none, and so does one nobody has researched"))
        return out

    def to_json(self):
        return {"meta": self.meta,
                "families": [f.to_json() for f in
                             sorted(self.families.values(),
                                    key=lambda f: f.name)],
                "publications": [p.to_json() for p in
                                 sorted(self.publications.values(),
                                        key=lambda p: p.name)],
                "issues": [i.to_json() for i in
                           sorted(self.issues.values(),
                                  key=lambda i: (i.publication,
                                                 i.published or "",
                                                 i.designation))],
                "relationships": [r.to_json() for r in self.relationships],
                "catalogues": [c._asdict() for c in
                               sorted(self._by_cat.values(),
                                      key=lambda c: c.number)]}

    def __repr__(self):
        return "<Publications %d families, %d publications, %d issues, %d " \
               "catalogues>" % (len(self.families), len(self.publications),
                                len(self.issues), len(self._by_cat))


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------
_CACHE = {}


def path():
    from . import db
    try:
        return os.path.join(db.repo_root(), "Reversing", "Documentation", DATA)
    except RuntimeError:
        return ""


def load(data_path=None):
    """The hierarchy, or an empty one. Never raises."""
    p = data_path or path()
    if not p:
        return Publications()
    if p in _CACHE:
        return _CACHE[p]
    out = Publications()
    try:
        with io.open(p, encoding="utf-8") as fh:
            doc = json.load(fh)
        fams, pubs, isss, rels, cats = [], [], [], [], []
        for d in doc.get("families", ()):
            try:
                fams.append(Family(d.get("id"), d.get("name"),
                                   d.get("publisher", ""),
                                   d.get("platform", ""), d.get("notes")))
            except ModelError:
                continue
        for d in doc.get("publications", ()):
            try:
                pubs.append(Publication(d.get("id"), d.get("family"),
                                        d.get("name"),
                                        d.get("numbering",
                                              UNKNOWN_NUMBERING), **{
                    k: d.get(k) for k in ("edition", "territories",
                                          "publisher", "references", "notes")}))
            except ModelError:
                continue
        scheme = {p_.id: p_.numbering for p_ in pubs}
        for d in doc.get("issues", ()):
            try:
                isss.append(Issue(d.get("id"), d.get("publication"),
                                  d.get("designation"),
                                  numbering=scheme.get(d.get("publication")),
                                  published=d.get("published", ""),
                                  notes=d.get("notes")))
            except ModelError:
                continue
        for d in doc.get("relationships", ()):
            try:
                rels.append(Relationship(d.get("left"), d.get("right"),
                                         d.get("kind", "sibling"),
                                         d.get("equivalence",
                                               NOT_ESTABLISHED),
                                         d.get("evidence", "")))
            except ModelError:
                continue
        for d in doc.get("catalogues", ()):
            cats.append(Catalogue(d.get("number", ""), d.get("issue", ""),
                                  d.get("carrier", ""), d.get("source", "")))
        out = Publications(fams, pubs, isss, rels, cats, doc.get("meta"))
    except (OSError, ValueError):
        out = Publications()
    _CACHE[p] = out
    return out


def forget():
    _CACHE.clear()

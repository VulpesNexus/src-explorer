"""
srcsdk.knowledge.research — the half of the knowledge layer a person writes.

    from ..knowledge import research
    store = research.open_store()
    inv = store.investigation("ai-steering", "Why do AI cars brake early?")
    inv.observe("csv", "aicarTrack.csv row 42: corner_speed 18.0",
                refs=["parameter:aicar/corner_speed"])
    inv.hypothesis("Cornering speed lookup", confidence="SUPPORTED")

Every other source in `knowledge/` is a **projection**: it reads a fact the SDK
already established and says where it read it. This one is the opposite — it is
where a person records what they are trying to find out, what they saw, and what
they concluded. Both are knowledge; they are not the same kind of knowledge, and
the difference is load-bearing:

* an authored hypothesis must never be mistaken for a measurement, so
  `ResearchSource.priority` is the lowest in the workbench and every row it
  contributes carries the origin `research (authored)`;
* an observation records **what was seen**, and is graded; a hypothesis records
  **what is believed**, and is graded separately. Conflating them is how a guess
  becomes a fact three sessions later.

Why this is not a folder of Markdown
------------------------------------
Because a Markdown note cannot be *linked from the thing it is about*. The
`Ref` vocabulary already spans DWARF types, link-map functions, Value Database
parameters, corpus builds and graph claims — so an investigation that names
`function:CGame::Update` becomes visible **on that function's card**, without the
function knowing research exists. Cross-referencing is not a feature here; it is
what the store is for.

Storage
-------
One JSON document beside the other registries, for the same reasons they are
JSON: it diffs, it merges, it survives a schema change, and it can be read by a
human when the tool is broken. The volume is hundreds of objects, not millions.

Stdlib-only.
"""
import collections
import datetime
import io
import json
import os
import re

from ..core.capability import Availability
from .model import Ref, Source
from ..core.counts import counted

STORE = "research.json"

#: Confidence on an authored claim. Deliberately the same vocabulary as
#: `knowledge.confidence`, so a reader never has to translate between two
#: scales — and `UNRESOLVED` is the default, because a hypothesis starts
#: unproven and saying so is the point.
CONFIDENCE = ("PROVEN", "SUPPORTED", "LIKELY", "UNRESOLVED")

#: What kind of thing was observed. Closed, and matching the sprint's list:
#: a closed set can be counted and can be told what it does not contain.
OBSERVATION_KINDS = (
    "memory-watch",         # a value read from a running game
    "breakpoint",           # a breakpoint that fired, and what was in scope
    "csv-comparison",       # two Value Database exports differing
    "binary-comparison",    # two images differing at an offset
    "disassembly",          # an instruction sequence and its reading
    "prototype-comparison",  # the same thing across two builds
    "runtime",              # observed behavior, not a value
    "screenshot",           # what the Explorer showed
    "hash-comparison",      # two digests, equal or not
    "document",             # something external said so
    "note",                 # a plain remark that is not any of the above
)

#: Task lifecycle. `BLOCKED` is computed from `depends_on`, never set.
TASK_STATES = ("OPEN", "ACTIVE", "DONE", "ABANDONED")

STATUSES = ("OPEN", "ACTIVE", "RESOLVED", "ABANDONED")


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today():
    return datetime.datetime.now().strftime("%Y-%m-%d")


def _slug(text, taken=()):
    base = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:48]
    base = base or "item"
    slug, n = base, 2
    while slug in taken:
        slug, n = "%s-%d" % (base, n), n + 1
    return slug


def _repo():
    from ..tools import accession
    return accession._repo()


def store_path():
    return os.path.join(_repo(), "Reversing", "Documentation", STORE)


# ------------------------------------------------------------- records ------
class Record(object):
    """A stored object. Thin: the store owns persistence, this owns meaning."""

    kind = "record"

    def __init__(self, store, data):
        self._store = store
        self.data = data

    def __getitem__(self, key):
        return self.data.get(key)

    @property
    def key(self):
        return self.data["key"]

    @property
    def ref(self):
        return Ref(self.kind, self.key)

    @property
    def title(self):
        return self.data.get("title") or self.key

    @property
    def refs(self):
        """Every `Ref` this record points at, skipping any that no longer parse."""
        out = []
        for text in self.data.get("refs") or ():
            r = Ref.parse(text)
            if r is not None:
                out.append(r)
        return out

    def link(self, *refs):
        """Attach this record to things in knowledge space."""
        have = list(self.data.setdefault("refs", []))
        for r in refs:
            text = r.id if isinstance(r, Ref) else str(r)
            if Ref.parse(text) is None:
                raise ValueError("not a ref: %r" % text)
            if text not in have:
                have.append(text)
        self.data["refs"] = have
        self._touch()
        return self

    def _touch(self):
        self.data["updated"] = _now()
        self._store.dirty = True


class Investigation(Record):
    """A question being worked on, with its evidence and its conclusion."""

    kind = "investigation"

    @property
    def confidence(self):
        return self.data.get("confidence") or "UNRESOLVED"

    def observations(self):
        return [o for o in self._store.observations()
                if o["investigation"] == self.key]

    def questions(self):
        return [q for q in self._store.questions()
                if q["investigation"] == self.key]

    def observe(self, kind, summary, refs=(), grade="OBS", detail=""):
        """Record something seen. **Not** a conclusion — see `hypothesis`."""
        return self._store.observe(kind, summary, refs=refs, grade=grade,
                                   detail=detail, investigation=self.key)

    def ask(self, text, refs=()):
        return self._store.ask(text, refs=refs, investigation=self.key)

    def hypothesis(self, text, confidence="UNRESOLVED", why=""):
        """State what is believed, and how strongly.

        Kept separate from `observe` on purpose. An observation is what the
        machine showed; a hypothesis is what a person concluded from it. A store
        that merges the two cannot later answer *"what did we actually see?"*.
        """
        if confidence not in CONFIDENCE:
            raise ValueError("confidence must be one of %s" % (CONFIDENCE,))
        self.data["hypothesis"] = text
        self.data["confidence"] = confidence
        if why:
            self.data["reasoning"] = why
        self._touch()
        return self

    def next_step(self, text):
        self.data["next_step"] = text
        self._touch()
        return self

    def resolve(self, finding, confidence="SUPPORTED"):
        self.hypothesis(finding, confidence)
        self.data["status"] = "RESOLVED"
        self.data["resolved"] = _today()
        self._touch()
        return self


class Observation(Record):
    kind = "observation"

    @property
    def title(self):
        return self.data.get("summary") or self.key


class Question(Record):
    kind = "question"

    @property
    def title(self):
        return self.data.get("text") or self.key

    def answer(self, text, refs=()):
        self.data["answer"] = text
        self.data["status"] = "RESOLVED"
        if refs:
            self.link(*refs)
        self._touch()
        return self


class Task(Record):
    kind = "task"

    @property
    def title(self):
        return self.data.get("title") or self.key

    @property
    def blocked_by(self):
        """Dependencies that are not done. **Computed, never stored.**

        A stored `BLOCKED` flag is wrong the moment a dependency completes and
        nobody re-runs whatever maintains it — which is exactly how a TODO file
        rots. Derived state cannot go stale.
        """
        out = []
        for key in self.data.get("depends_on") or ():
            dep = self._store.task(key)
            if dep is not None and dep["state"] not in ("DONE", "ABANDONED"):
                out.append(dep)
        return out

    def blocks(self):
        return [t for t in self._store.tasks()
                if self.key in (t["depends_on"] or ())]

    def complete(self, evidence_refs=()):
        self.data["state"] = "DONE"
        self.data["completed"] = _today()
        if evidence_refs:
            self.link(*evidence_refs)
        self._touch()
        return self


class Session(Record):
    """A saved workspace: what was open, and what was being asked."""

    kind = "session"

    def capture(self, build="", executable="", files=(), tabs=(),
                searches=(), investigations=(), note=""):
        self.data.update({
            "build": build or self.data.get("build") or "",
            "executable": executable or self.data.get("executable") or "",
            "files": list(files) or self.data.get("files") or [],
            "tabs": list(tabs) or self.data.get("tabs") or [],
            "searches": list(searches) or self.data.get("searches") or [],
            "investigations": (list(investigations)
                               or self.data.get("investigations") or []),
        })
        if note:
            self.data["note"] = note
        self._touch()
        return self


_CLASSES = {"investigation": Investigation, "observation": Observation,
            "question": Question, "task": Task, "session": Session}


# --------------------------------------------------------------- store ------
class Store(object):
    """Every authored research object, in one JSON document."""

    def __init__(self, path=None, data=None):
        self.path = path or store_path()
        self.dirty = False
        self.doc = data if data is not None else self._read()

    def _read(self):
        try:
            with io.open(self.path, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError):
            doc = {}
        for kind in _CLASSES:
            doc.setdefault(kind + "s", [])
        doc.setdefault("version", 1)
        return doc

    def save(self):
        d = os.path.dirname(self.path)
        if d and not os.path.isdir(d):
            os.makedirs(d)
        with io.open(self.path, "w", encoding="utf-8") as fh:
            json.dump(self.doc, fh, indent=1, ensure_ascii=False, sort_keys=True)
        self.dirty = False
        return self.path

    # -- generic ----------------------------------------------------------
    def _rows(self, kind):
        return self.doc.setdefault(kind + "s", [])

    def _wrap(self, kind, data):
        return _CLASSES[kind](self, data)

    def all(self, kind):
        return [self._wrap(kind, d) for d in self._rows(kind)]

    def get(self, kind, key):
        for d in self._rows(kind):
            if d.get("key") == key:
                return self._wrap(kind, d)
        return None

    def resolve(self, ref):
        """The record a Ref names, or None."""
        ref = Ref.parse(ref) if not isinstance(ref, Ref) else ref
        if ref is None or ref.kind not in _CLASSES:
            return None
        return self.get(ref.kind, ref.key)

    def _add(self, kind, data):
        data.setdefault("created", _now())
        data.setdefault("updated", data["created"])
        self._rows(kind).append(data)
        self.dirty = True
        return self._wrap(kind, data)

    def _next(self, kind, prefix):
        taken = {d.get("key") for d in self._rows(kind)}
        n = len(taken) + 1
        while "%s%03d" % (prefix, n) in taken:
            n += 1
        return "%s%03d" % (prefix, n)

    # -- creation ---------------------------------------------------------
    def investigation(self, key, question="", refs=(), create=True):
        found = self.get("investigation", key)
        if found is not None or not create:
            return found
        return self._add("investigation", {
            "key": key, "title": question or key, "question": question,
            "status": "OPEN", "confidence": "UNRESOLVED",
            "hypothesis": "", "next_step": "",
            "refs": [r.id if isinstance(r, Ref) else str(r) for r in refs]})

    def start(self, question, refs=()):
        """Begin an investigation, keyed by a slug of its question."""
        taken = {d.get("key") for d in self._rows("investigation")}
        return self.investigation(_slug(question, taken), question, refs)

    def observe(self, kind, summary, refs=(), grade="OBS", detail="",
                investigation=""):
        if kind not in OBSERVATION_KINDS:
            raise ValueError("observation kind must be one of %s"
                             % (OBSERVATION_KINDS,))
        return self._add("observation", {
            "key": self._next("observation", "OB"), "obs_kind": kind,
            "summary": summary, "detail": detail, "grade": grade,
            "investigation": investigation, "date": _today(),
            "refs": [r.id if isinstance(r, Ref) else str(r) for r in refs]})

    def ask(self, text, refs=(), investigation=""):
        return self._add("question", {
            "key": self._next("question", "Q"), "text": text,
            "status": "OPEN", "answer": "", "investigation": investigation,
            "refs": [r.id if isinstance(r, Ref) else str(r) for r in refs]})

    def task(self, key_or_title, depends_on=(), priority=3, value="",
             create=False, refs=()):
        found = self.get("task", key_or_title)
        if found is not None or not create:
            return found
        taken = {d.get("key") for d in self._rows("task")}
        return self._add("task", {
            "key": _slug(key_or_title, taken), "title": key_or_title,
            "state": "OPEN", "priority": priority,
            "depends_on": list(depends_on), "research_value": value,
            "refs": [r.id if isinstance(r, Ref) else str(r) for r in refs]})

    def session(self, name, create=True):
        found = self.get("session", name)
        if found is not None or not create:
            return found
        return self._add("session", {"key": name, "title": name,
                                     "files": [], "tabs": [], "searches": [],
                                     "investigations": [], "refs": []})

    # -- reading ----------------------------------------------------------
    def investigations(self):
        return self.all("investigation")

    def observations(self):
        return self.all("observation")

    def questions(self):
        return self.all("question")

    def tasks(self):
        return self.all("task")

    def sessions(self):
        return self.all("session")

    def referencing(self, ref):
        """Every research record pointing at `ref`. The cross-reference index.

        Linear rather than indexed, deliberately: the store holds hundreds of
        objects, and an index that can go stale is a worse problem than a scan
        that cannot.
        """
        ref = Ref.parse(ref) if not isinstance(ref, Ref) else ref
        if ref is None:
            return []
        out = []
        for kind in _CLASSES:
            for rec in self.all(kind):
                if ref in rec.refs:
                    out.append(rec)
        return out

    def timeline(self, limit=None):
        """Every dated record, newest first. `(date, kind, key, title)`.

        Derived from the records themselves rather than kept as a separate log,
        because a log that is written alongside the data is a log that
        eventually disagrees with it.
        """
        rows = []
        for kind in _CLASSES:
            for rec in self.all(kind):
                when = (rec["date"] or rec["created"] or "")[:10]
                if when:
                    rows.append((when, kind, rec.key, rec.title))
        rows.sort(reverse=True)
        return rows[:limit] if limit else rows

    def ready_tasks(self):
        """Tasks nothing is blocking, highest priority first."""
        open_tasks = [t for t in self.tasks() if t["state"] in ("OPEN",
                                                               "ACTIVE")]
        ready = [t for t in open_tasks if not t.blocked_by]
        ready.sort(key=lambda t: (t["priority"] or 9, t.key))
        return ready

    def counts(self):
        c = collections.OrderedDict()
        for kind in ("investigation", "observation", "question", "task",
                     "session"):
            c[kind] = len(self._rows(kind))
        c["open questions"] = len([q for q in self.questions()
                                   if q["status"] != "RESOLVED"])
        c["active investigations"] = len(
            [i for i in self.investigations() if i["status"] != "RESOLVED"])
        c["ready tasks"] = len(self.ready_tasks())
        c["blocked tasks"] = len([t for t in self.tasks()
                                  if t["state"] in ("OPEN", "ACTIVE")
                                  and t.blocked_by])
        return c


_open = {}


def open_store(path=None):
    """The shared store. One instance per path, so edits are not lost."""
    path = path or store_path()
    if path not in _open:
        _open[path] = Store(path)
    return _open[path]


def reset(path=None):
    """Forget the cached store. For tests."""
    if path is None:
        _open.clear()
    else:
        _open.pop(path, None)


# -------------------------------------------------------------- source ------
class ResearchSource(Source):
    """Authored research, projected into the workbench like any other store.

    Two jobs, and the second is the one that matters:

    1. serve cards for research objects themselves;
    2. **contribute rows to everything else's cards.** Open
       `function:CGame::Update` and the investigations, observations and
       questions naming it are there, because this source is asked about every
       Ref the workbench resolves. Nothing else has to know research exists.
    """

    name = "research"
    #: Lowest in the workbench. An authored note must never outrank a
    #: measurement on a merged card, however confident its author was.
    priority = -10

    def __init__(self, opened, store=None):
        Source.__init__(self, opened)
        self.store = store or open_store()

    def probe(self):
        counts = self.store.counts()
        total = sum(counts[k] for k in ("investigation", "observation",
                                        "question", "task", "session"))
        if not total:
            return Availability.absent(
                "the research store is empty -- it fills as investigations are "
                "started, and nothing else generates it")
        return Availability.present(counted(total, "authored record"), **counts)

    def kinds(self):
        return tuple(_CLASSES)

    def count(self, kind):
        return len(self.store._rows(kind)) if kind in _CLASSES else None

    def list(self, kind, limit=None, offset=0):
        if kind not in _CLASSES:
            return ()
        recs = self.store.all(kind)
        recs = recs[offset:offset + limit] if limit else recs[offset:]
        return [r.ref for r in recs]

    def search(self, text, limit=50):
        low = (text or "").lower()
        if not low:
            return ()
        out = []
        for kind in _CLASSES:
            for rec in self.store.all(kind):
                haystack = " ".join(str(v) for v in rec.data.values()
                                    if isinstance(v, str)).lower()
                if low in haystack:
                    out.append(rec.ref)
                    if len(out) >= limit:
                        return out
        return out

    # -- cards -------------------------------------------------------------
    def card(self, ref):
        if ref.kind in _CLASSES:
            return self._own_card(ref)
        return self._backlinks(ref)

    def _own_card(self, ref):
        from .model import Card
        rec = self.store.resolve(ref)
        if rec is None:
            return None
        card = Card(ref, title=rec.title, subtitle=ref.kind)
        origin = "research (authored)"
        for label, key in (("question", "question"),
                           ("hypothesis", "hypothesis"),
                           ("reasoning", "reasoning"),
                           ("confidence", "confidence"),
                           ("next step", "next_step"),
                           ("status", "status"), ("state", "state"),
                           ("answer", "answer"), ("summary", "summary"),
                           ("detail", "detail"), ("kind", "obs_kind"),
                           ("date", "date"), ("priority", "priority"),
                           ("research value", "research_value"),
                           ("created", "created"), ("updated", "updated")):
            value = rec[key]
            if value not in (None, "", []):
                card.row(label, value, origin)
        if rec.refs:
            card.link("about", rec.refs, origin)
        if isinstance(rec, Investigation):
            obs = rec.observations()
            if obs:
                card.link("observations", [o.ref for o in obs], origin,
                          note="%d recorded" % len(obs))
            qs = rec.questions()
            if qs:
                card.link("questions", [q.ref for q in qs], origin)
        if isinstance(rec, Task):
            blocked = rec.blocked_by
            if blocked:
                card.row("blocked by", ", ".join(t.key for t in blocked),
                         "computed from depends_on, never stored")
                card.link("depends on", [t.ref for t in blocked], origin)
            blocks = rec.blocks()
            if blocks:
                card.link("blocks", [t.ref for t in blocks], origin)
        if isinstance(rec, Session):
            for label in ("build", "executable"):
                if rec[label]:
                    card.row(label, rec[label], origin)
            for label in ("files", "tabs", "searches"):
                if rec[label]:
                    card.row(label, ", ".join(str(x) for x in rec[label]),
                             origin)
        return card

    def _backlinks(self, ref):
        """What research says about something that is not research.

        This is the whole reason the store is inside the knowledge layer rather
        than beside it.
        """
        from .model import Card
        found = self.store.referencing(ref)
        if not found:
            return None
        card = Card(ref)
        by_kind = collections.OrderedDict()
        for rec in found:
            by_kind.setdefault(rec.kind, []).append(rec)
        for kind, recs in by_kind.items():
            card.link("research: %s" % kind, [r.ref for r in recs],
                      "research (authored)",
                      note="; ".join(r.title for r in recs[:3])[:120])
        return card

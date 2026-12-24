r"""
srcsdk.core.certgraph — certificates as data, and the staleness rule as code.

`SRC_CERTIFICATION_GRAPH.md` documented a DAG and nothing executed it, so
after a change somebody still re-ran a multi-hour suite to find out which
half of it could not possibly have been affected. This is that document's
schema as a **file format** and its two rules as a **function**.

The two rules, and they are the whole module
--------------------------------------------
> **Evidence transfers by bit identity.** If the artifact a certificate is
> about is byte-identical, the certificate stands.
>
> **Evidence does not transfer by resemblance.** *"Looks equivalent"*, *"same
> idea"*, *"small change"* are not arguments. A certificate whose artifact
> moved is invalid until re-measured, however small the move looked.

So `stale()` distinguishes four things a difference set can say, and only the
third invalidates:

    source file moved            -> stale ONLY if the file matches an
                                    `invalidated_by` glob
    artifact moved (path)        -> not stale; a path is not an identity
    artifact rebuilt IDENTICAL   -> not stale. This is the rule that saves
                                    the hours
    artifact rebuilt DIFFERENT   -> stale, and every certificate that
                                    depends on it is stale too

What a certificate is
---------------------
A JSON document under `Reversing/Documentation/certificates/`, one per
proposition. `Certificate.check()` refuses an incomplete one at read time
rather than letting it into a report, because a certificate missing its
`scope` is a claim about everything.

`NOT MEASURED` and `NOT APPLICABLE` are separate results and this module
never maps one onto the other — `PASS`, `FAIL`, `NOT MEASURED` and
`NOT APPLICABLE` are the closed set, and `result()` refuses anything else.

Stdlib-only.
"""
import collections
import fnmatch
import json
import os

#: The closed result vocabulary. Four, and the last two are not the same.
PASS = "PASS"
FAIL = "FAIL"
NOT_MEASURED = "NOT MEASURED"
NOT_APPLICABLE = "NOT APPLICABLE"
RESULTS = (PASS, FAIL, NOT_MEASURED, NOT_APPLICABLE)

#: What a certificate must carry. A missing field is a refusal, not a default.
REQUIRED = ("certificate_id", "proposition", "scope", "artifacts", "inputs",
            "dependencies", "measurements", "result", "limitations")

#: How a difference was classified. The names are the brief's own.
SOURCE_MOVED = "source-moved"
ARTIFACT_MOVED = "artifact-moved"
ARTIFACT_IDENTICAL = "artifact-identical"
ARTIFACT_DIFFERENT = "artifact-different"
KINDS = (SOURCE_MOVED, ARTIFACT_MOVED, ARTIFACT_IDENTICAL,
         ARTIFACT_DIFFERENT)


class CertificateInvalid(ValueError):
    """A certificate this system will not read, carrying the reason."""


Difference = collections.namedtuple("Difference", "name kind digest was")
Difference.__new__.__defaults__ = ("", "")

Verdict = collections.namedtuple("Verdict", "certificate_id state reason via")


class Certificate(object):
    """One measured proposition, inert."""

    __slots__ = tuple(REQUIRED) + ("evidence", "invalidated_by",
                                   "not_invalidated_by", "source", "measured")

    def __init__(self, doc, source=""):
        missing = [k for k in REQUIRED if k not in doc]
        if missing:
            raise CertificateInvalid(
                "%s is missing %s. A certificate without its %s is a claim "
                "nobody can bound."
                % (source or doc.get("certificate_id") or "this certificate",
                   ", ".join(missing), missing[0]))
        for key in REQUIRED:
            setattr(self, key, doc[key])
        if self.result not in RESULTS:
            raise CertificateInvalid(
                "%s reads result %r; the four are %s. NOT MEASURED and NOT "
                "APPLICABLE are different answers and neither is a FAIL."
                % (self.certificate_id, self.result, ", ".join(RESULTS)))
        if not str(self.scope).strip():
            raise CertificateInvalid(
                "%s states no scope. 'generally' is not a scope."
                % self.certificate_id)
        self.evidence = doc.get("evidence", "")
        self.invalidated_by = list(doc.get("invalidated_by") or [])
        self.not_invalidated_by = list(doc.get("not_invalidated_by") or [])
        self.measured = doc.get("measured", "")
        self.source = source

    def __repr__(self):
        return "<Certificate %s %s>" % (self.certificate_id, self.result)

    def to_dict(self):
        out = collections.OrderedDict()
        for key in REQUIRED:
            out[key] = getattr(self, key)
        for key in ("evidence", "invalidated_by", "not_invalidated_by",
                    "measured"):
            out[key] = getattr(self, key)
        return out


def read(path):
    with open(path, encoding="utf-8") as fh:
        return Certificate(json.load(fh), source=os.path.basename(path))


def read_all(folder):
    """Every certificate in a folder, by id. Refuses a duplicate id."""
    out = collections.OrderedDict()
    if not os.path.isdir(folder):
        return out
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        cert = read(os.path.join(folder, name))
        if cert.certificate_id in out:
            raise CertificateInvalid(
                "two certificates claim the id %r (%s and %s); an id is how a "
                "dependency names one" % (cert.certificate_id, name,
                                          out[cert.certificate_id].source))
        out[cert.certificate_id] = cert
    return out


def _classify(cert, diff):
    """Does this one difference invalidate this one certificate, and why?"""
    name = diff.name
    if diff.kind == ARTIFACT_IDENTICAL:
        # **The rule that saves the hours.** A rebuilt artifact whose bytes
        # are the same is the same artifact, so every measurement about it
        # still describes it.
        return None
    if diff.kind == ARTIFACT_MOVED:
        # A path is not an identity. `core.buildid` has made this argument
        # about builds since it was written; it is the same argument.
        return None
    if diff.kind == ARTIFACT_DIFFERENT:
        for key in list(cert.artifacts) + list(cert.inputs):
            if key == name or fnmatch.fnmatch(name, key):
                return "%s changed, and this certificate is about it" % name
        for pattern in cert.invalidated_by:
            if fnmatch.fnmatch(name, pattern):
                return "%s matches invalidated_by %r" % (name, pattern)
        return None
    # SOURCE_MOVED: only an explicit `invalidated_by` glob bites. Source is
    # not evidence — an artifact rebuilt from it either moved or did not.
    for pattern in cert.invalidated_by:
        if fnmatch.fnmatch(name, pattern):
            return "%s matches invalidated_by %r" % (name, pattern)
    return None


def stale(certs, differences):
    """`[Verdict]` for every certificate: STALE or PRESERVED, with the reason.

    Staleness propagates along `dependencies`: a certificate that rests on a
    stale one is stale, and the verdict says which one made it so, because
    *"something upstream"* is not a reason anybody can act on.
    """
    diffs = [d if isinstance(d, Difference) else Difference(*d)
             for d in differences]
    for d in diffs:
        if d.kind not in KINDS:
            raise CertificateInvalid(
                "%r is not a difference kind; the four are %s"
                % (d.kind, ", ".join(KINDS)))
    direct = {}
    for cid, cert in certs.items():
        for d in diffs:
            why = _classify(cert, d)
            if why:
                direct[cid] = why
                break
    # Transitive closure over dependencies, breadth-first so the reason names
    # the nearest stale ancestor rather than the furthest.
    state = dict(direct)
    via = {cid: "" for cid in certs}
    changed = True
    while changed:
        changed = False
        for cid, cert in certs.items():
            if cid in state:
                continue
            for dep in cert.dependencies:
                if dep in state:
                    state[cid] = "it depends on %s, which is stale" % dep
                    via[cid] = dep
                    changed = True
                    break
    out = []
    for cid, cert in certs.items():
        if cid in state:
            out.append(Verdict(cid, "STALE", state[cid], via.get(cid, "")))
        else:
            reason = "no difference touches its artifacts or its inputs"
            if cert.not_invalidated_by:
                reason += " (and it states it is not invalidated by %s)" \
                    % ", ".join(cert.not_invalidated_by[:3])
            out.append(Verdict(cid, "PRESERVED", reason, ""))
    return out


def order(certs):
    """Certificate ids in dependency order. Raises on a cycle.

    A DAG that is not one is a modeling error, and the failure mode of
    pretending otherwise is an infinite re-measurement.
    """
    seen, done, out = set(), set(), []

    def walk(cid, trail):
        if cid in done:
            return
        if cid in seen:
            raise CertificateInvalid(
                "the certificates form a cycle: %s"
                % " -> ".join(trail + [cid]))
        seen.add(cid)
        for dep in certs.get(cid).dependencies if cid in certs else ():
            if dep in certs:
                walk(dep, trail + [cid])
        seen.discard(cid)
        done.add(cid)
        out.append(cid)

    for cid in certs:
        walk(cid, [])
    return out


def unknown_dependencies(certs):
    """Every dependency naming a certificate that does not exist."""
    out = []
    for cid, cert in certs.items():
        for dep in cert.dependencies:
            if dep not in certs:
                out.append((cid, dep))
    return out

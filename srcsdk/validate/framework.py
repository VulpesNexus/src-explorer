"""
srcsdk.validate.framework — issues, reports, and the checker every codec uses.

`parse()` answers "what is this?". `validate()` answers "is it well-formed, and
which parts do we actually understand?" — and it is the same call whether the
bytes came off a retail disc or out of an editor five minutes ago. That symmetry
is the point: an authored asset is checked by exactly the code that vets a
shipped one, so a mod cannot pass a weaker bar than the original.

Three severities, and the distinction matters:

  ERROR  the file violates a structural rule we hold at [OBS]/[SUP]. It is
         malformed, or our model of it is wrong. Never author this.
  WARN   well-formed but suspicious, or exercising a path only [INF] supports.
  INFO   an observation worth surfacing — notably UNMODELLED, which marks bytes
         the codec preserved verbatim without understanding them. Honest
         coverage reporting beats a parser that pretends totality.

Stdlib-only.
"""
import collections

ERROR = "ERROR"
WARN = "WARN"
INFO = "INFO"

_ORDER = {ERROR: 0, WARN: 1, INFO: 2}

Issue = collections.namedtuple("Issue", "severity code message where claim")


def issue(severity, code, message, where="", claim=""):
    return Issue(severity, code, message, where, claim)


class Report(object):
    """The result of validating one asset."""

    def __init__(self, subject="", issues=(), stats=None):
        self.subject = subject
        self.issues = list(issues)
        self.stats = dict(stats or {})

    # ---- verdicts ----
    @property
    def ok(self):
        """No ERRORs. WARN/INFO do not fail a file."""
        return not any(i.severity == ERROR for i in self.issues)

    def errors(self):
        return [i for i in self.issues if i.severity == ERROR]

    def warnings(self):
        return [i for i in self.issues if i.severity == WARN]

    def infos(self):
        return [i for i in self.issues if i.severity == INFO]

    def counts(self):
        return collections.Counter(i.severity for i in self.issues)

    # ---- composition ----
    def add(self, i):
        self.issues.append(i)
        return self

    def extend(self, other):
        """Fold a child report in, keeping its `where` paths intact."""
        self.issues.extend(other.issues)
        for k, v in other.stats.items():
            if isinstance(v, int) and isinstance(self.stats.get(k, 0), int):
                self.stats[k] = self.stats.get(k, 0) + v
        return self

    def sorted_issues(self):
        return sorted(self.issues, key=lambda i: (_ORDER.get(i.severity, 9),
                                                  i.where, i.code))

    def __len__(self):
        return len(self.issues)

    def __repr__(self):
        c = self.counts()
        return "Report(%s, %s, %dE/%dW/%dI)" % (
            self.subject or "?", "ok" if self.ok else "FAIL",
            c[ERROR], c[WARN], c[INFO])

    def format(self, max_issues=40, min_severity=INFO):
        floor = _ORDER[min_severity]
        lines = [repr(self)]
        shown = [i for i in self.sorted_issues()
                 if _ORDER.get(i.severity, 9) <= floor]
        for i in shown[:max_issues]:
            tag = (" <%s>" % i.claim) if i.claim else ""
            loc = (" @%s" % i.where) if i.where else ""
            lines.append("  %-5s %-22s %s%s%s"
                         % (i.severity, i.code, i.message, loc, tag))
        if len(shown) > max_issues:
            lines.append("  ... %d more" % (len(shown) - max_issues))
        if self.stats:
            lines.append("  stats: " + ", ".join(
                "%s=%s" % (k, self.stats[k]) for k in sorted(self.stats)))
        return "\n".join(lines)


class Checker(object):
    """Small helper so a codec's validate() reads as a list of assertions.

    Each check names the claim it is testing, which is how a validation failure
    points at the piece of reverse-engineering that is wrong (or at the file
    that violates it) rather than at a line number.
    """

    def __init__(self, subject="", where=""):
        self.report = Report(subject)
        self.where = where

    def at(self, where):
        c = Checker(self.report.subject, where)
        c.report = self.report          # share the issue list
        return c

    def _emit(self, severity, cond, code, message, claim, where):
        if not cond:
            self.report.add(issue(severity, code, message,
                                  where if where is not None else self.where,
                                  claim))
        return bool(cond)

    def error(self, cond, code, message, claim="", where=None):
        """A violated [OBS]/[SUP] structural rule. Returns the condition."""
        return self._emit(ERROR, cond, code, message, claim, where)

    def warn(self, cond, code, message, claim="", where=None):
        return self._emit(WARN, cond, code, message, claim, where)

    def note(self, code, message, claim="", where=None):
        """Unconditional INFO — coverage and 'preserved but not understood'."""
        self._emit(INFO, False, code, message, claim, where)
        return self

    def unmodelled(self, nbytes, what, where=None):
        """Record bytes carried verbatim. The codec's honesty budget."""
        if nbytes:
            self.report.stats["unmodelled_bytes"] = (
                self.report.stats.get("unmodelled_bytes", 0) + nbytes)
            self.note("UNMODELLED", "%d bytes preserved verbatim (%s)"
                      % (nbytes, what), where=where)
        return self

    def count(self, key, n=1):
        self.report.stats[key] = self.report.stats.get(key, 0) + n
        return self

    def done(self):
        return self.report

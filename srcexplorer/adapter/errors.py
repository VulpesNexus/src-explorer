"""EXPLORE surface. One error shape for the shell: what happened, why, what now
(BRIEF 26).

``AdapterError`` is built from the backend's own ``Diagnosis`` (title, what,
limitation, unlocks, detail, severity) or from an exception the backend let
out. The backend's sentences are kept verbatim; this module only decides the
*shape*: a title of at most four words, the cause, a primary and a secondary
action, and the technical text kept behind Details. Nothing here diagnoses
anything — that is ``core.diagnostics``' job.
"""
from __future__ import annotations

from typing import Any

from .. import kindnames

#: ``core.diagnostics`` titles in a player's words, at most four of them.
#: Every other title is used as it is.
_SHORT_TITLES = {
    "This file's identification is uncertain": "Uncertain kind of file",
    "Codec not yet implemented": "Can't read this yet",
    "Corrupt asset": "Damaged file",
    "Partial decode": "Read in part",
    "Validation failed": "Unusual file",
    "Unidentified content": "Unknown kind of file",
    "Incomplete or damaged file": "File incomplete",
    "Undocumented format variant": "Unknown version",
    "Platform not yet supported": "Platform not read yet",
    "File could not be read": "File unreadable",
    "Unexpected internal error": "Internal error",
    "This address could not be resolved": "Address not found",
    # Slice I found this one by driving the refusal: five words, and the
    # four-word truncation ("This vehicle was not") is not a sentence. The
    # short form has to be true of both branches of ``AuthoringProject.create``
    # — a refused id and a folder the model would not make.
    "This vehicle was not created": "Vehicle not created",
}

#: The recovery a person can attempt, per diagnosis title. Presentation
#: data, not a rule: the backend says what is wrong; this names the button.
_PRIMARY = {
    "File could not be read": "Choose another file",
    "Unidentified content": "Show what was tried",
    "Codec not yet implemented": "Open as bytes",
    "Undocumented format variant": "Open as bytes",
    "Platform not yet supported": "Open as bytes",
    "Corrupt asset": "Show validation",
    "Incomplete or damaged file": "Show validation",
    "Empty file": "OK",
    "Validation failed": "Show validation",
    "Partial decode": "Continue",
    "This file's identification is uncertain": "Continue",
    "Unexpected internal error": "Copy report",
    "This address could not be resolved": "Locate the file",
}

SEE_LOG = "The full technical report is in the log, under Diagnostics."


def short_title(title: str, limit: int = 4) -> str:
    """At most ``limit`` words. Known long titles have a written short form."""
    text = _SHORT_TITLES.get(title, title or "Something went wrong")
    words = text.split()
    if len(words) <= limit:
        return text
    return " ".join(words[:limit])


class AdapterError(Exception):
    """A refusal or failure, already in the shape a dialog needs."""

    def __init__(self, title: str, cause: str, primary_action: str = "",
                 secondary_action: str = "Details", details: str = "",
                 severity: str = "error", backend_title: str = "",
                 user_word: str | None = None) -> None:
        super().__init__("%s: %s" % (title, cause))
        self.title = short_title(title)
        self.cause = cause
        self.primary_action = primary_action
        self.secondary_action = secondary_action
        self.details = details
        self.severity = severity
        self.backend_title = backend_title or title
        self.user_word = user_word

    def as_dict(self) -> dict[str, Any]:
        return {"title": self.title, "cause": self.cause,
                "primary_action": self.primary_action,
                "secondary_action": self.secondary_action,
                "details": self.details, "severity": self.severity,
                "backend_title": self.backend_title,
                "user_word": self.user_word}

    @classmethod
    def from_diagnosis(cls, note: Any, primary_action: str = "",
                       secondary_action: str = "Details",
                       user_word: str | None = None) -> "AdapterError":
        """From a ``core.diagnostics.Diagnosis`` (or the ``DiagnosisView``)."""
        title = getattr(note, "title", "") or "Something went wrong"
        what = kindnames.in_sentence(getattr(note, "what", "") or str(note))
        parts = []
        if getattr(note, "limitation", ""):
            parts.append("What this means: " + note.limitation)
        if getattr(note, "unlocks", ""):
            parts.append("What would help: " + note.unlocks)
        if getattr(note, "detail", ""):
            parts.append("Technical detail: " + note.detail)
        parts.append(SEE_LOG)
        return cls(title, what,
                   primary_action or _PRIMARY.get(title, "OK"),
                   secondary_action, "\n\n".join(parts),
                   severity=getattr(note, "severity", "error") or "error",
                   backend_title=title, user_word=user_word)

    @classmethod
    def from_exception(cls, exc: BaseException, doing: str = "",
                       primary_action: str = "Try again",
                       secondary_action: str = "Details") -> "AdapterError":
        """From an exception the backend let out. The class name stays in
        Details; the cause is the exception's own sentence."""
        import traceback
        cause = str(exc) or type(exc).__name__
        if doing:
            cause = "%s while %s." % (cause.rstrip("."), doing)
        details = "".join(traceback.format_exception(type(exc), exc,
                                                     exc.__traceback__))
        return cls("Something went wrong", cause, primary_action,
                   secondary_action, details.strip() + "\n\n" + SEE_LOG,
                   backend_title=type(exc).__name__, user_word="failed")

    @classmethod
    def own_fault(cls, exc: BaseException, doing: str, what: str = ""
                  ) -> "AdapterError":
        """``exc`` as it is when it says already what happened, or else as the
        fault of SRC's own that an error nobody expected is: in full in the
        log, and a sentence for the page."""
        if isinstance(exc, cls):
            return exc
        from srcsdk.core import devlog, diagnostics             # noqa: PLC0415
        devlog.exception(exc, "%s: %s" % (doing, what) if what else doing)
        return cls.from_diagnosis(diagnostics.internal(exc, doing),
                                  user_word="failed")

    @classmethod
    def refusal(cls, title: str, cause: str, primary_action: str = "OK",
                secondary_action: str = "", details: str = "",
                user_word: str | None = None) -> "AdapterError":
        """A refusal the adapter itself makes (a folder where a file was
        expected, an address with no host). Calm by construction.

        ``details`` defaults to the untruncated title plus the pointer to the
        developer log, the way ``from_refusal`` already does: slice I found
        that a refusal built here reached the banner with no *Details…* at all,
        so the four-word title was the only thing on screen naming what SRC
        had refused (BRIEF 26, UXRN D9).
        """
        return cls(title, cause, primary_action, secondary_action or "Details",
                   details or "%s\n\n%s" % (title, SEE_LOG),
                   severity="info", backend_title=title, user_word=user_word)

    @classmethod
    def from_refusal(cls, exc: BaseException, title: str,
                     primary_action: str = "OK",
                     user_word: str | None = None) -> "AdapterError":
        """A refusal the *backend* made (``ProjectRefused``, ``AuthorRefused``,
        ``ExportRefused``, ``SoundRefused`` …): its sentence verbatim as the
        cause, its class name kept as ``backend_title``. A refusal is calm —
        nothing was written and the sentence says what to do — so the
        severity is ``info``, not ``error``; ``from_exception`` is for the
        exceptions the backend did not mean to raise."""
        return cls(title, str(exc) or type(exc).__name__, primary_action,
                   "Details", "%s\n\n%s" % (type(exc).__name__, SEE_LOG),
                   severity="info", backend_title=type(exc).__name__,
                   user_word=user_word)

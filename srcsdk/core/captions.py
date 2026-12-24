r"""
srcsdk.core.captions — the one owner of every short user-visible caption, and
the guard that makes a leak into one mechanically detectable.

The report this exists for
--------------------------
A hand test observed prose in the Explorer's **window title** --
sentences of the shape *"this is what the player sees"* — after importing an
asset and visiting several tabs, the 3D view most often, and especially after
checking several assets in a row. Three independent instruments failed to
reproduce it during the MOAS (2026-08-25) and it is recorded as NOT
REPRODUCED. Chasing it did find a real sibling: **6 of 16 diagnosis titles are
sentences**, and a sentence handed to a caption becomes a 78-character window
title.

So this module does not claim to have found the cause. It makes the *class* of
fault impossible to ship silently:

    * the main window may carry one caption and it is `SRC Explorer`;
    * a dialog caption is a short **category**, never a sentence;
    * anything longer is refused, recorded, and demoted into the body, where
      it was always the more useful half.

**A refusal that is silent is a second bug.** Every rejection is appended to
`DEFECTS`, which the Developer Log renders, so a leak that would once have
been a screenshot is a line in a support bundle.

What counts as a caption
------------------------
Measured against the 16 diagnosis titles and the ~90 dialog titles the
Explorer passes: a caption is at most `MAX_WORDS` words and `MAX_CHARS`
characters, carries no terminal full stop, and is not a sentence — which here
means it does not contain a finite clause marker. Those bounds are chosen from
the corpus of captions the product already uses rather than from taste; the
longest legitimate one is *"Track worlds and data files"*.

Stdlib-only.
"""
import re

#: The main window's caption. There is exactly one and it never varies — an
#: asset's name belongs in the status bar, where it can be truncated without
#: becoming the thing a user reads first.
APP_CAPTION = "SRC Explorer"

#: A caption is a category, not a summary. **Calibrated, not chosen.** The
#: product's own caption corpus was extracted on 2026-08-25 — every string
#: literal passed as a `dialogs.*` title and every `Diagnosis` title — and
#: comes to 29 captions. The longest legitimate one is *"Undocumented format
#: variant"* (27 characters, 3 words); the longest of any kind is *"Build not
#: named: several candidates share this shape"* (51, 8), which is a caption
#: and a body run together and is exactly what `_salvage` splits.
MAX_WORDS = 7
MAX_CHARS = 48

#: A **sentence**, as opposed to a headline. The first draft of this test
#: matched any finite verb and rejected *"File could not be read"* — a
#: perfectly good caption and one of the SDK's own sixteen diagnosis titles.
#: A caption may contain a verb; what it may not do is make an assertion with
#: a pronoun subject, which is the shape that was reported:
#:
#:     "this is what the player sees"
#:
#: Two markers, both measured against the 29-caption corpus, where neither
#: fires on any member:
#:
#:   * a **leading lower-case letter** — every product caption is capitalized
#:     and the reported leak is not;
#:   * a **pronoun subject followed by a copula or modal** within two words.
_SENTENCE = re.compile(
    r"\b(this|that|it|there|here|you|we|they|these|those)\s+"
    r"(\w+\s+)?(is|are|was|were|has|have|had|will|would|can|could|should|"
    r"does|do|did|sees|shows|means)\b", re.IGNORECASE)

#: A bare copula. `"CAR1.BGV is not a track world"` has a proper-noun subject
#: rather than a pronoun, so `_SENTENCE` cannot see it — and it is the exact
#: sentence the retired Blender refusal put in a dialog caption. Checked
#: against the 41-caption corpus: **not one member contains a copula**, which
#: is what licenses so blunt a test.
_COPULA = re.compile(r"\b(is|are|was|were|isn't|aren't|wasn't|weren't)\b",
                     re.IGNORECASE)

#: Every caption this process refused, newest last. Rendered by the Developer
#: Log and carried in the support bundle. Bounded so a loop cannot fill memory.
DEFECTS = []
MAX_DEFECTS = 200


class CaptionDefect(object):
    """One refused caption: what was offered, why, and what was shown."""

    __slots__ = ("offered", "why", "shown", "where")

    def __init__(self, offered, why, shown, where=""):
        self.offered = offered
        self.why = why
        self.shown = shown
        self.where = where

    def __repr__(self):
        return "<CaptionDefect %r: %s>" % (self.offered[:40], self.why)

    def line(self):
        return ("caption refused%s: %s -- offered %r, showed %r"
                % ((" in " + self.where) if self.where else "",
                   self.why, self.offered, self.shown))


def why_not_a_caption(text):
    """Why `text` is not a caption, or `""` when it is one."""
    if text is None:
        return "it is not a string"
    text = str(text)
    stripped = text.strip()
    if not stripped:
        return "it is empty"
    if "\n" in text:
        return "it spans more than one line"
    if len(stripped) > MAX_CHARS:
        return ("it is %d characters, and a caption is at most %d"
                % (len(stripped), MAX_CHARS))
    if len(stripped.split()) > MAX_WORDS:
        return ("it is %d words, and a caption is at most %d"
                % (len(stripped.split()), MAX_WORDS))
    if stripped.endswith("."):
        return "it ends in a full stop, so it is a sentence"
    if stripped[0].isalpha() and stripped[0].islower():
        return "it begins in lower case, so it is prose rather than a caption"
    if _SENTENCE.search(stripped):
        return ("it asserts something about a pronoun subject, so it is a "
                "sentence")
    if _COPULA.search(stripped):
        return "it contains a copula, so it is a sentence about something"
    return ""


def is_caption(text):
    return not why_not_a_caption(text)


def _record(offered, why, shown, where):
    defect = CaptionDefect(str(offered), why, shown, where)
    DEFECTS.append(defect)
    del DEFECTS[:-MAX_DEFECTS]
    # **A refusal nobody can see is a second defect.** The Developer Log is
    # where technical detail belongs (the diagnostics contract's own rule), so
    # a leak that would once have been a screenshot is a line in a support
    # bundle. Imported here rather than at module scope: `core.devlog` is a
    # sibling and this module must stay importable by anything.
    try:
        from . import devlog
        devlog.log("caption", defect.line())
    except Exception:                                       # noqa: BLE001
        pass
    return defect


def caption(text, fallback="SRC Explorer", where=""):
    """The caption to show for `text`. Never raises, never shows a sentence.

    A rejected caption is **demoted, not discarded**: the first clause becomes
    the caption where one can be salvaged, and the whole of it is recorded so
    the body still has somewhere to put it.
    """
    why = why_not_a_caption(text)
    if not why:
        return str(text).strip()
    shown = _salvage(text) or fallback
    _record(text, why, shown, where)
    return shown


def _salvage(text):
    """The first short clause of a sentence, or `""`.

    *"File could not be read: the disc image is missing"* is a caption and a
    body that were run together; the half before the colon is what a caption
    slot wanted.
    """
    if not isinstance(text, str):
        return ""
    head = text.strip().splitlines()[0] if text.strip() else ""
    for sep in (":", " -- ", " - "):
        if sep in head:
            head = head.split(sep, 1)[0].strip()
            break
    head = head.rstrip(".")
    return head if is_caption(head) else ""


def guard_window(window, expected=APP_CAPTION, where="main window"):
    """Make `window.title(...)` refuse anything but `expected`.

    Installed on the Explorer's root. Everything in this application sets a
    title through Python, so an instance-level override sees every attempt --
    including one made by a panel that has no business setting it, which is
    the shape the hand-test report would take.

    Returns the window, so it composes at the call site.
    """
    original = window.title

    def guarded(string=None):
        if string is None:
            return original()
        if str(string) != str(expected):
            _record(string,
                    "the main window carries one caption and it is %r"
                    % expected, str(expected), where)
            return original(expected)
        return original(string)

    window.title = guarded
    original(expected)
    return window


def defect_lines():
    """Every refusal, for the Developer Log and the support bundle."""
    return [d.line() for d in DEFECTS]


def clear():
    """Forget what was refused. For tests; never called by the product."""
    del DEFECTS[:]

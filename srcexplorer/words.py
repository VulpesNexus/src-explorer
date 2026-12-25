"""EXPLORE surface. The readiness vocabulary — **one table, one owner, one
spelling.**

PRODUCT_MODEL.md §5.2 maps the backend's many closed vocabularies onto a
small set of words a person reads. That set was written down twice: as
``adapter.vocab.USER_WORDS`` plus ``USER_MEANING`` (the adapter's, in the
product's own lowercase spelling — *not checked*) and again as
``theme.tokens.READINESS_WORDS`` (the design system's, keyed on identifiers —
``not_checked`` — with its own sentence for each). The two agreed by hand.

They are this module now (register RC-C5). The adapter owns the word and the
sentence; the theme owns only the **tier** — the color axis a word sits on —
and reads the rest from here. Nothing in this file imports SRC: it sits
below both halves on purpose, so the design system does not have to load the
SDK to know how to spell *modified source*, and the adapter does not have to
know what a chip is.

**The twelfth word, and why absence is not measurement.** *unverified* was
added 2026-09-06 (register RC-C5, a decision question whose default ships).
Three backend answers used to draw as *ready* or as *not checked*:

* ``sourcehealth.SUPPORTED_UNVERIFIED`` — the SDK knows this build and has
  never fingerprinted this copy of it. That drew **ready**, which claims a
  measurement nobody took.
* ``b3vehicledomains.HEURISTIC_UNPROVEN`` — a heuristic answered. That drew
  **not checked**, which says nobody looked, when somebody did and guessed.

Both are the same confidence axis and the vocabulary had no word for it, so
the axis collapsed into its neighbours in opposite directions. *not checked*
now means only what it says: nobody has looked. The register's third member,
``vehicleledger.PROVEN_READ_ONLY`` where an edit is offered, has no surface
in this shell (no reference outside this note),
and a row for a word nothing emits is the defect RC-K2 removed on the same
day, so it is recorded here and not mapped.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

READY = "ready"
INCOMPLETE = "incomplete"
WARNING = "warning"
MODIFIED_SOURCE = "modified source"
UNSUPPORTED = "unsupported"
INVALID = "invalid"
FAILED = "failed"
BUILDING = "building"
COMPLETED = "completed"
NOT_CHECKED = "not checked"
INHERITED = "inherited"
UNVERIFIED = "unverified"


@dataclass(frozen=True)
class UserWord:
    """One user word: its identifier, its spelling, and what it means.

    ``key`` is the identifier form — a design token, a stylesheet selector,
    an icon role, a settings value. ``word`` is what the adapter carries and
    what a person reads. ``meaning`` is the one line the legend prints and
    the chip carries as its tooltip.
    """

    key: str
    word: str
    meaning: str

    @property
    def label(self) -> str:
        """The chip's own capitalization: *Not checked*, *Modified source*."""
        return self.word[:1].upper() + self.word[1:]


WORDS: tuple[UserWord, ...] = (
    UserWord("ready", READY,
             "Nothing is wrong here."),
    UserWord("incomplete", INCOMPLETE,
             "Something only you can supply is missing, and here is the step."),
    UserWord("warning", WARNING,
             "It will work; something you would notice or want to know."),
    UserWord("modified_source", MODIFIED_SOURCE,
             # SUPERSEDED 2026-10-24, kept: "Your game is not the retail one
             # SRC measured, ..." -- the word now also answers for a held
             # prototype or demo, which was never a retail disc.
             "Your game does not match SRC's fingerprints of its release, and "
             "here is what differs."),
    UserWord("unsupported", UNSUPPORTED,
             "SRC cannot do this here, and says why."),
    UserWord("invalid", INVALID,
             "Something in this is wrong, and SRC says what."),
    UserWord("failed", FAILED,
             "An operation ran and did not finish."),
    UserWord("building", BUILDING,
             "Running now, with the stage named and a real fraction only when "
             "one exists."),
    UserWord("completed", COMPLETED,
             "It finished, here is what it produced, and here is what next."),
    UserWord("not_checked", NOT_CHECKED,
             "Nobody looked; not a verdict either way."),
    UserWord("inherited", INHERITED,
             "A value came from a car you named, by choice; not a fault."),
    # The confidence word. Deliberately not a fault and deliberately not
    # silence: SRC answered, and nothing has confirmed the answer.
    UserWord("unverified", UNVERIFIED,
             "SRC has an answer and nothing has confirmed it — a build it "
             "supports but has not fingerprinted here, or a heuristic that "
             "has never been proven."),
)

#: The words, in the adapter's spelling. What ``Word.user`` carries.
USER_WORDS: tuple[str, ...] = tuple(w.word for w in WORDS)

#: The identifier form of each, in the same order. What a token is keyed on.
KEYS: tuple[str, ...] = tuple(w.key for w in WORDS)

#: word -> its one-line meaning (BRIEF 24's legend, and a chip's tooltip).
MEANING: dict[str, str] = {w.word: w.meaning for w in WORDS}

#: word -> identifier, and back.
KEY_OF: dict[str, str] = {w.word: w.key for w in WORDS}
WORD_OF: dict[str, str] = {w.key: w.word for w in WORDS}


# -- Counting in words -------------------------------------------------------
#
# A number and its noun, rendered once. The shell wrote ``"%d mesh(es)"`` in
# twenty-two live places under ``app/`` (measured 2026-09-11 at cde46ab by an
# AST scan for ``[A-Za-z]\((?:s|es|ies)\)`` over every string literal that is
# not a docstring: 51 live literals under ``srcexplorer/`` — 22 in ``app/``,
# 17 in ``adapter/``, 10 in ``testing/``, 1 in ``packaging/``, 1 in
# ``theme/``). ``mesh(es)`` is the machine asking the reader to finish the
# sentence: the count is in hand at every one of those sites, so the program
# already knows whether it is one or many and declines to say. It is the
# same defect ``asset_sections._validation``'s docstring records for
# *0 error(s) · 0 warning(s) · 1 note(s)* — a surface hedging about something
# it measured — and the one the 2026-09-11 studio comparison found on the
# other front, where ``FieldText::counted`` carries 669 call sites and
# ``noSurfaceHedgesAPluralItAlreadyKnows`` keeps them honest. The
# parenthesis also costs the one thing the row is for: *1 mesh* and
# *2 meshes* differ at a glance, *1 mesh(es)* and *2 mesh(es)* do not.
#
# This lives in ``words.py`` because it is the same claim the readiness
# vocabulary makes — one table, one owner, one spelling — and because this
# module imports nothing, so ``app/``, ``adapter/`` and ``theme/`` may all
# reach it without inverting a layer.


def _noun(n: int, singular: str, plural: str | None) -> str:
    """The noun alone. Only ``n == 1`` is singular; ``0`` and ``-1`` are not.

    English agrees with *one*, not with *at least one*: it is *0 meshes* and
    *-1 meshes*, and a count that reads *0 mesh* would be a second defect in
    the place the first one was. ``plural`` defaults to ``singular + "s"``,
    which is right for every noun this shell counts except the two the call
    sites name explicitly: *meshes* and *vertices*.
    """
    if n == 1:
        return singular
    return singular + "s" if plural is None else plural


def plural(n: int, singular: str, plural: str | None = None) -> str:
    """*mesh* / *meshes* — the noun for ``n``, with no number in front.

    For the sites that have already printed the number themselves, or print
    it in another column. ``counted`` is the one to reach for otherwise.
    """
    return _noun(n, singular, plural)


def listed(names) -> str:
    """*doors*, *doors and wheels*, *doors, wheels, and lamps*."""
    names = list(names)
    if len(names) < 3:
        return " and ".join(names)
    return "%s, and %s" % (", ".join(names[:-1]), names[-1])


def counted(n: int, singular: str, plural: str | None = None) -> str:
    """*1 mesh*, *2 meshes*, *0 meshes*, *1,234 triangles*.

    The thousands separator is kept, because the sites this replaces already
    used it (``f"{previews.scene_triangles:,}"`` in ``app/inspector/
    asset_sections.py``) and a five-digit triangle count is unreadable
    without it. It is the same ``format(n, ",")`` those sites called, so no
    number changes — **only how it is rendered.** Nothing here counts
    anything; every caller already had the number.
    """
    return "%s %s" % (format(n, ","), _noun(n, singular, plural))


def broken_words(count: int) -> str:
    """Said of parts that reach where no model does (``PartRow.damaged``)."""
    return "%s reach%s far beyond any model: the file is damaged there" % (
        counted(count, "object"), "es" if count == 1 else "")


_HEDGE = re.compile(r"\b([A-Za-z]+)\((s|es|ies)\)")
#: The number a hedged noun agrees with: up to four words before it, inside
#: the same clause.
_COUNT = re.compile(r"(?<![\w.])(\d[\d,]*)(?:\s+[\w-]+){0,4}\s+$")
#: Verbs that directly follow a hedged noun in the SDK's sentences, as they
#: are written (plural) and as one thing takes them.
_ONE = {"are": "is", "were": "was", "have": "has", "do": "does",
        "differ": "differs", "hold": "holds", "name": "names",
        "declare": "declares", "carry": "carries", "read": "reads",
        "index": "indexes", "disagree": "disagrees", "point": "points",
        "match": "matches", "use": "uses", "fall": "falls"}
_VERB = re.compile(r"\s+(%s)\b" % "|".join(_ONE))


def agree(text: str) -> str:
    """*242 file(s) match* → *242 files match*; *1 file(s) match* → *1 file
    matches*.

    The SDK writes a few hundred sentences this way (counted 2026-12-23), so
    the shell settles them where text is drawn. A hedge with no number before
    it reads as a plural, which is what an uncounted noun is.
    """
    if not text or "(" not in text:
        return text
    out, at = [], 0
    for m in _HEDGE.finditer(text):
        if m.start() < at:
            continue
        head = text[:m.start()]
        found = _COUNT.search(head)
        one = bool(found) and found.group(1).replace(",", "") == "1"
        noun, ending = m.group(1), m.group(2)
        if one:
            word = noun
        elif ending == "ies" or (ending == "s" and noun.endswith("y")
                                 and noun[-2:-1] not in "aeiou"):
            word = noun[:-1] + "ies"
        else:
            word = noun + ending
        out.append(text[at:m.start()] + word)
        at = m.end()
        verb = _VERB.match(text, at) if one else None
        if verb:
            out.append(text[at:verb.start(1)] + _ONE[verb.group(1)])
            at = verb.end()
    return "".join(out) + text[at:]


def editable_number(value) -> str:
    """A stored number as an editable field shows it: every digit it needs
    to come back unchanged, and nothing more.

    ``repr(float)`` replaced ``"%g"`` (2026-12-06), whose six significant
    digits would have rewritten a value such as 1234.567 when the form was
    saved again. It also turned a whole number typed as *1500* into *1500.0*
    after Save (``test_car_project_page``); the trailing ``.0`` carries no
    digit, so it is dropped and the round trip is unchanged. One spelling for
    every project form (2026-12-12): the Burnout 2 car project's handling,
    and a Burnout 3 project's handling overrides and anchor coordinates
    (``test_editable_numbers``)."""
    shown = repr(float(value))
    return shown[:-2] if shown.endswith(".0") else shown


_DIGITS = re.compile(r"\d+")


def in_order(text: str) -> str:
    """``text`` as a sort key a person agrees with: *CAR2* before *CAR10*."""
    return _DIGITS.sub(lambda m: m.group().zfill(9), str(text).casefold())

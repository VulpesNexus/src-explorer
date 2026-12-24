"""EXPLORE surface. The state vocabulary: backend word in, user word and
sentence out.

PRODUCT_MODEL.md §5.2 maps the backend's many closed vocabularies onto the
twelve user words of :mod:`srcexplorer.words`. This module *is* that mapping,
executable. Three rules:

* The backend word stays the truth and travels with the user word
  (``Word.backend``); Details can always show it.
* One sentence has one owner (UX_RESEARCH_NOTES D22): sentences are composed
  here or reused verbatim from the backend's own words (a ``Health.sentence``,
  a ``Diagnosis.text()``). Widgets never compose one.
* Absence is not measurement: nothing that says *nobody looked* may become
  a verdict. ``FORBIDDEN`` states those pairs and the test asserts them.

**What is here is what a file, a game, or a task can say about itself.** The
words for projects, Blender, mods, and patches are ``vocab_author``'s since
2026-12-23; it adds its rows to :data:`MAPPING` through :func:`extend` when it
is imported, so one lookup answers for both.
"""
from __future__ import annotations

from dataclasses import dataclass

from .. import words
from . import bootstrap

bootstrap.ensure()

from srcsdk.core import capability as capability_mod  # noqa: E402
from srcsdk.core import diagnostics  # noqa: E402
from srcsdk.core import identify as identify_mod  # noqa: E402
from srcsdk.core import measurement  # noqa: E402
from srcsdk.knowledge import buildsubmission, sourcehealth  # noqa: E402

# -- the twelve user words ---------------------------------------------------
# **One table, one owner, one spelling** (register RC-C5, done 2026-09-06).
# The words, their identifier form and their meanings live in
# `srcexplorer.words`, which `theme/tokens` reads too; the theme keeps only
# the tier -- the color axis a word sits on -- and this module keeps the
# mapping from backend words onto them. They used to be two hand-agreed
# tables in two spellings.
#
# The twelfth word is **unverified**: a confidence answer that is neither a
# verdict nor silence. See `words.py` for the two backend states that used to
# collapse into `ready` and `not checked` in opposite directions, and for the
# register's third member, which has no surface in this shell and is
# therefore not mapped.
READY = words.READY
INCOMPLETE = words.INCOMPLETE
WARNING = words.WARNING
MODIFIED_SOURCE = words.MODIFIED_SOURCE
UNSUPPORTED = words.UNSUPPORTED
INVALID = words.INVALID
FAILED = words.FAILED
BUILDING = words.BUILDING
COMPLETED = words.COMPLETED
NOT_CHECKED = words.NOT_CHECKED
INHERITED = words.INHERITED
UNVERIFIED = words.UNVERIFIED

USER_WORDS = words.USER_WORDS

#: What each user word means, for a legend (BRIEF 24). The table's own.
USER_MEANING = words.MEANING


@dataclass(frozen=True)
class Word:
    """A user word, the backend word it came from, and the sentence."""

    user: str | None
    backend: str
    owner: str
    sentence: str

    @property
    def label(self) -> str:
        """What a badge prints: the user word, or the sentence when there is
        no badge."""
        return self.user if self.user is not None else self.sentence


# -- the table ---------------------------------------------------------------
# (owner, backend word) -> (user word or None, sentence or "" to compose)
MAPPING: dict[tuple[str, str], tuple[str | None, str]] = {
    # ready
    ("sourcehealth", sourcehealth.KNOWN_CLEAN): (READY, ""),
    ("capability", capability_mod.PRESENT): (READY, "measured, and it works on this file"),
    ("identify", identify_mod.AGREES): (READY, "the name and the bytes agree"),
    # warning
    ("validate", "WARN"): (WARNING, "SRC read this file and found something unusual in it."),
    ("identify", identify_mod.MISMATCH): (WARNING, "the name and the bytes disagree; the bytes win"),
    ("identify", identify_mod.CONTESTED): (WARNING, "more than one probe claimed these bytes"),
    ("identify", identify_mod.TRUNCATED): (WARNING, "decided on part of the file"),
    ("identify", identify_mod.UNATTESTED): (WARNING, "identified, and never seen under this name before"),
    ("capability", capability_mod.PARTIAL): (WARNING, "measured, and only part of it works here"),
    ("diagnostics", diagnostics.PARTIAL_DECODE): (WARNING, ""),
    ("diagnostics", diagnostics.CONTENT_MISMATCH): (WARNING, ""),
    ("diagnostics", "warning"): (WARNING, ""),
    # modified source
    ("sourcehealth", sourcehealth.KNOWN_MODIFIED): (MODIFIED_SOURCE, ""),
    # unsupported
    ("diagnostics", diagnostics.CODEC_NOT_IMPLEMENTED): (UNSUPPORTED, ""),
    ("diagnostics", diagnostics.PLATFORM_UNSUPPORTED): (UNSUPPORTED, ""),
    ("diagnostics", diagnostics.UNDOCUMENTED_VARIANT): (UNSUPPORTED, ""),
    ("diagnostics", diagnostics.UNSUPPORTED_FORMAT): (UNSUPPORTED, ""),
    # invalid
    ("validate", "ERROR"): (INVALID, "This file breaks a rule that every known file of its kind follows, so what SRC shows of it may be wrong."),
    ("diagnostics", diagnostics.CORRUPT_ASSET): (INVALID, ""),
    ("diagnostics", diagnostics.INCOMPLETE_ASSET): (INVALID, ""),
    ("diagnostics", diagnostics.EMPTY_FILE): (INVALID, ""),
    ("diagnostics", diagnostics.VALIDATION_FAILED): (INVALID, ""),
    ("identify", identify_mod.REFUTED): (INVALID, "the name's own format refuses these bytes"),
    ("identify", identify_mod.CONTRADICTED): (INVALID, "the name's own signature is absent and nothing else claimed the bytes"),
    ("diagnostics", "error"): (INVALID, ""),
    # failed
    ("longtask", "failed"): (FAILED, "It stopped before it finished."),
    ("longtask", "cancelled"): (FAILED, "Stopped, as you asked."),
    ("diagnostics", diagnostics.FILE_UNREADABLE): (FAILED, ""),
    ("diagnostics", diagnostics.INTERNAL): (FAILED, ""),
    # building
    ("longtask", "running"): (BUILDING, "running now"),
    # completed
    ("longtask", "done"): (COMPLETED, "finished"),
    # not checked
    # `core/measurement.py:88` -- the word and the sentence are both its own.
    ("measurement", measurement.UNMEASURED): (NOT_CHECKED, "the population could not be established"),
    ("capability", capability_mod.UNKNOWN): (NOT_CHECKED, "not measured on this file"),
    ("sourcehealth", sourcehealth.UNKNOWN_BUILD): (NOT_CHECKED, ""),
    ("sourcehealth", buildsubmission.UNKNOWN_INTACT): (UNVERIFIED, ""),
    ("sourcehealth", buildsubmission.DAMAGED): (INVALID, ""),
    ("sourcehealth", buildsubmission.CANT_TELL): (NOT_CHECKED, ""),
    ("identify", identify_mod.UNIDENTIFIED): (NOT_CHECKED, "no probe in the SDK claims these bytes"),
    ("identify", identify_mod.UNDETECTED): (NOT_CHECKED, "the catalog names the extension; no probe recognized the bytes"),
    ("identify", identify_mod.UNDECLARED): (NOT_CHECKED, "content recognized; nothing in the catalog names this extension"),
    ("identify", identify_mod.UNKNOWN): (NOT_CHECKED, "neither the name nor the bytes were recognized"),
    ("diagnostics", "info"): (NOT_CHECKED, ""),
    # unverified -- SRC answered and nothing confirmed the answer (RC-C5).
    # `sourcehealth`'s own sentence travels with it (`vocab.health`).
    ("sourcehealth", sourcehealth.SUPPORTED_UNVERIFIED): (UNVERIFIED, ""),
    # no badge, only a sentence
    ("capability", capability_mod.ABSENT): (None, "measured, and absent on this file"),
    ("validate", "INFO"): (None, "Worth knowing; nothing is wrong."),
    # ---- Part 3: sentences the shell used to own (register RC-K3) ---------
    # Each of these states a fact about the BACKEND, so each is here rather
    # than in a `SHELL_SENTENCES` table in `app/`, keyed on the backend word
    # it describes. What stayed in `app/` is what a person could only learn
    # by looking at this window: a heading, a control's name, what pressing
    # a button in Windows' own dialog will do.
    ("asset", "NO_GEOMETRY"): (None, "There is no 3D model in this file to export."),
    ("asset", "NO_RASTER"): (None, "There is no texture in this file to export."),
    # **The exports every codec gains** (format census 2026-10-23, package
    # W4; `tasks_preview` under *what leaves as it is*). Facts about what the
    # codec produced -- a wave that decodes, a stream with byte ranges, an
    # address with bytes behind it -- so they are keyed here and the page
    # prints them.
    ("asset", "NO_AUDIO"): (None, "There is no sound in this file to export."),
    ("asset", "NO_AUDIO_DECODED"): (None, "SRC cannot play or export the sounds in this file yet. The list still says what each one is."),
    ("asset", "NOT_DECODED"): (None, "it did not decode. Usually its file was cut short or damaged when it was copied; the log has the details."),
    ("asset", "AUDIO_SKIPPED"): (None, "Not written: %d sound(s) that SRC cannot read yet."),
    ("asset", "AUDIO_MISSING"): (None, "Not written: %d missing sound(s). The file was cut short before that place."),
    ("asset", "AUDIO_DAMAGED"): (None, "Written up to the damage: %d damaged sound(s)."),
    ("asset", "NO_MOVIE"): (None, "There is no movie in this file to export."),
    ("asset", "NO_STREAM"): (None, "There is no movie or sound stream in this file to export."),
    ("asset", "STREAMS_SKIPPED"): (None, "%d stream(s) are named in the file and empty, so they were not written."),
    ("asset", "NO_BYTES"): (None, "This file is empty, so there is nothing to save."),
    ("asset", "AS_IS"): (None, "The file exactly as it is on the disc, byte for byte."),
}

#: Every backend word PRODUCT_MODEL §5.2 lists as a *producer* of a user word.
#: The test asserts each maps to one of the twelve.
LISTED: tuple[tuple[str, str], ...] = tuple(
    k for k, (user, _s) in MAPPING.items() if user is not None)

#: (owner, word) -> the user word it must NOT produce (the §5.2 right column).
FORBIDDEN: tuple[tuple[tuple[str, str], str], ...] = (
    (("validate", "ERROR"), INCOMPLETE),
    (("sourcehealth", sourcehealth.UNKNOWN_BUILD), MODIFIED_SOURCE),
    (("sourcehealth", sourcehealth.SUPPORTED_UNVERIFIED), MODIFIED_SOURCE),
    # RC-C5: a build nobody has fingerprinted is not *ready*.
    (("sourcehealth", sourcehealth.SUPPORTED_UNVERIFIED), READY),
    (("validate", "WARN"), INVALID),
)


def extend(rows, forbidden=()) -> None:
    """Add another module's rows to this one table, so a word is looked up in
    one place whoever maps it. A word already mapped is a second owner."""
    global LISTED, FORBIDDEN
    taken = sorted(k for k in rows if k in MAPPING)
    if taken:
        raise ValueError("already mapped: %r" % (taken,))
    MAPPING.update(rows)
    LISTED += tuple(k for k, (user, _s) in rows.items() if user is not None)
    FORBIDDEN += tuple(forbidden)


# -- lookup ------------------------------------------------------------------
def user_word(owner: str, backend: str) -> str | None:
    """The user word for a backend word, or None when only a sentence applies.
    Raises ``KeyError`` for a word the table does not know — a new backend
    state must be mapped on purpose, never guessed."""
    return MAPPING[(owner, backend)][0]


def describe(owner: str, backend: str, sentence: str = "") -> Word:
    """The ``Word`` for a backend word. ``sentence`` is the backend's own
    sentence when it wrote one (a ``Health``, a ``Diagnosis``); otherwise the
    table's meaning is used."""
    user, meaning = MAPPING[(owner, backend)]
    return Word(user, backend, owner, sentence or meaning or backend)


def known(owner: str, backend: str) -> bool:
    return (owner, backend) in MAPPING


# -- projections from backend objects ------------------------------------------
def health(h) -> Word:
    """``knowledge.sourcehealth.Health`` -> Word, with the backend's sentence.

    The classification grades an *unlisted* build only (``sourcehealth``'s
    CLASSIFICATIONS: "an unlisted build keeps UNKNOWN_BUILD as its state"); a
    listed build's word is its state's. Taking the classification first for
    every state made a held build with one changed byte read *invalid*, since
    its KNOWN_MODIFIED answer carries the classification DAMAGED, while its
    sentence says "You can carry on" (found 2026-11-13,
    ``test_game_open_and_check``)."""
    backend = h.state
    if backend == sourcehealth.UNKNOWN_BUILD:
        backend = getattr(h, "classification", "") or backend
    return describe("sourcehealth", backend, h.sentence)


def diagnosis(note) -> Word:
    """``core.diagnostics.Diagnosis`` -> Word by title, then by severity."""
    title = getattr(note, "title", "")
    sentence = note.text() if hasattr(note, "text") else str(note)
    if ("diagnostics", title) in MAPPING:
        return describe("diagnostics", title, sentence)
    severity = getattr(note, "severity", "error") or "error"
    return describe("diagnostics", severity, sentence)


def validation(report, shipped: bool = False) -> Word:
    """``validate.framework.Report`` -> Word: ERROR is invalid, WARN a warning,
    a clean report is ready. A file that is ``shipped``, byte for byte what a
    known disc holds, is ready however unusual: the finding is about the game,
    and a player with an untouched disc read it as damage (2026-12-23)."""
    if report is None:
        return Word(None, "n/a", "validate", "SRC did not check this file.")
    if not report.ok:
        return describe("validate", "ERROR")
    if report.warnings() and shipped:
        return Word(READY, "shipped", "validate",
                    "SRC found %s unusual in this file, and the game shipped "
                    "it like this. Nothing is wrong with your copy."
                    % words.counted(len(report.warnings()), "thing"))
    if report.warnings():
        return describe("validate", "WARN")
    return Word(READY, "ok", "validate",
                "SRC checked this file and found nothing wrong.")


def severity(level: str) -> Word:
    """A validation issue's severity (ERROR / WARN / INFO) -> Word."""
    return describe("validate", level)


def capability(availability) -> Word:
    """``core.capability.Availability`` -> Word."""
    return describe("capability", availability.state,
                    getattr(availability, "reason", "") or "")


def agreement(verdict) -> Word:
    """``core.identify.Verdict`` -> Word from its name/bytes agreement."""
    if verdict is None:
        return describe("identify", identify_mod.UNKNOWN)
    return describe("identify", verdict.agreement, verdict.warning())


def concern(kind: str, detail: str = "") -> Word:
    return describe("identify", kind, detail)


def task_outcome(outcome: str | None) -> Word:
    """``core.longtask.Task.outcome`` (None while running) -> Word."""
    return describe("longtask", outcome or "running")


def scene_channel_note(markers) -> str:
    """What a scene with no surfaces and no volumes still holds (RC-V28).

    A scene carries three channels — triangles, bounded volumes and named
    points — and `SceneData.empty` was taught to answer for all three by
    RC-V21. The **sentence** a person reads was not: `data_for_asset` called
    an asset with markers and nothing else *"no geometry"*, which is a surface
    contradicting the backend fact it had just learned.

    The words are the producer's, not this module's: the array's own label,
    its per-kind counts and its caveat all arrive on the preview track and are
    reused verbatim (`tasks_scene.MarkerBatch`, whose own docstring says
    nothing there shortens a sentence). What is composed here is the one
    sentence that joins them, because a sentence has one owner and a task
    module is not it.

    Returns `""` when there is no marker to speak for, which leaves the
    caller's own no-geometry sentence in place.
    """
    if markers is None or not len(markers):
        return ""
    counts = ", ".join("%d %s" % (n, kind) for kind, n in markers.counts())
    label = (getattr(markers, "label", "") or "").strip() \
        or (getattr(markers, "role", "") or "").strip() or "named points"
    line = ("SRC cannot read a 3D model from this file yet. It does read %s: "
            "%s." % (label, counts))
    note = (getattr(markers, "note", "") or "").strip()
    if note:
        line += " %s." % note.rstrip(".")
    return line


def sentence(owner: str, backend: str) -> str:
    """The sentence for a backend word — the shell's one door to a sentence.

    ``app/`` prints sentences; it does not compose them (UX_RESEARCH_NOTES
    D22, register RC-K3). A widget that needs to say something about a
    backend fact asks here, keyed on the backend word, and what it gets back
    is the one spelling of that fact in the product.
    """
    return describe(owner, backend).sentence


def image_health_sentence(identity_line: str) -> str:
    """The honest line beside a disc image (map §2.22): the health check
    lists a directory, so an image can only be UNKNOWN_BUILD until it is
    extracted — and nothing here extracts a 4 GB disc as a side effect."""
    return ("This is a disc image, and SRC checks a game's health by reading "
            "its extracted files, so it can only be reported as UNKNOWN_BUILD "
            "until it is extracted. That is not a verdict: nobody has looked. "
            "Its boot executable says it is %s." % (identity_line or
                                                    "an unidentified build"))

"""EXPLORE surface. What was checked, and how well the project knows it.

Two tables and one rule. The rule is that neither table decides anything: a
``ValidationRow`` already carries the user word ``adapter.vocab`` mapped from
the issue's severity, and an ``EvidenceRow`` already carries the SDK's own
words for a provenance grade. This module chooses columns and order, and that
is all it chooses.

Order: issues arrive from ``tasks_inspect.validation_rows`` already sorted
worst first (``Report.sorted_issues``) and are **not** re-sorted here — the
backend's order is a rule, and a table that re-sorts by its first column on
load would quietly overrule it. The user may still sort by clicking, which is
their decision rather than the view's.
"""
from __future__ import annotations

import re
from typing import Any, Sequence

from ...kindnames import remark
from ...words import agree, counted
from .rows import TableModel

#: Columns for the issue table. *Severity* is the user word, not ERROR/WARN --
#: the backend word travels in the tooltip and under Advanced (PM §5.2).
VALIDATION_HEADERS = ("Severity", "What", "Code", "Where")

#: Columns for the evidence ledger (Research, ARCHITECTURE 8).
EVIDENCE_HEADERS = ("Claim", "Grade", "Understanding", "Statement", "Builds")


class ValidationModel(TableModel):
    """``ValidationRow`` values as a table, in the report's own order."""

    def __init__(self, rows: Sequence[Any] = (), parent=None) -> None:
        super().__init__(VALIDATION_HEADERS, self.project(rows),
                         mono=(2,), parent=parent)

    @staticmethod
    def project(rows: Sequence[Any]) -> list[tuple[str, ...]]:
        return [(row.user_word or row.severity, agree(row.message), row.code,
                 row.where or "") for row in rows]

    def refresh(self, rows: Sequence[Any]) -> None:
        self.set_rows(self.project(rows))


class EvidenceModel(TableModel):
    """``EvidenceRow`` values as a table: what SRC claims about this format,
    how strongly, and on which builds it was measured."""

    def __init__(self, rows: Sequence[Any] = (), parent=None) -> None:
        super().__init__(EVIDENCE_HEADERS, self.project(rows),
                         mono=(0,), parent=parent)

    @staticmethod
    def project(rows: Sequence[Any]) -> list[tuple[str, ...]]:
        return [(row.id, row.grade, row.grade_text, agree(row.statement),
                 ", ".join(row.builds)) for row in rows]

    def refresh(self, rows: Sequence[Any]) -> None:
        self.set_rows(self.project(rows))


def reasons_text(summary: Any, advanced: bool = False) -> str:
    """What SRC noticed in a file, for a hover: the findings themselves with
    *Advanced* on, which name fields and codes, and without it how many, and
    where they are read (:func:`noted`)."""
    reasons = getattr(summary, "reasons", ()) or ()
    if advanced or not reasons:
        return "\n".join(reasons)
    return "SRC noticed %s in this file. The Checks tab of its page has %s." % (
        counted(len(reasons), "thing"), "it" if len(reasons) == 1 else "them")


NOTED_MAX = 12
#: Over a list that holds notes alone.
ONLY_NOTES = ("A note says how the file is laid out, for people who study "
              "its format. It is not a problem.")


def _plainly(row) -> str:
    """One finding without its code. The commonest note counts the bytes a
    reader hands on whole, in the words of the surface that writes them back."""
    if row.code == "UNMODELLED":
        size = re.match(r"(\d+) bytes?\b", row.message)
        if size:
            return ("%s bytes of this file are listed as one block in "
                    "Technical details." % f"{int(size[1]):,}")
    message = remark(row.message)
    return message[:1].upper() + message[1:]


def noted(rows, advanced: bool = False) -> list[str]:
    """What SRC found in a file, a sentence each, for the page that counts
    them (``adapter.tasks_inspect.validation_rows``). *Advanced* has each
    finding as its checker wrote it, with its code and where it is."""
    said = list(dict.fromkeys(
        "%s: %s%s" % (row.code, row.message,
                      " [%s]" % row.where if row.where else "") if advanced
        else _plainly(row) for row in rows))
    more = len(said) - NOTED_MAX
    lead = [ONLY_NOTES] if rows and not advanced and all(
        str(row.severity).upper() == "INFO" for row in rows) else []
    return lead + said[:NOTED_MAX] + (["And %s more." % f"{more:,}"]
                                      if more > 0 else [])


def counts_line(summary: Any) -> str:
    """*2 errors · 0 warnings · 1 note* from a ``ValidationSummary``.

    A count is not a sentence: this is the one arrangement of numbers the
    landing view prints beside the adapter's own verdict sentence, and it says
    nothing the summary did not already measure.

    It used to read *n error(s) · n warning(s) · n note(s)* -- the machine
    asking the reader to finish a sentence it had already measured. The
    numbers are the same numbers; :func:`srcexplorer.words.counted` renders
    them, and ``tests/test_adapter_core_vocab.NoHedgedPluralInApp`` keeps the
    parenthesis from coming back.
    """
    if summary is None or not summary.has_report:
        return ""
    return "%s · %s · %s" % (
        counted(summary.errors, "error"),
        counted(summary.warnings, "warning"),
        counted(summary.infos, "note"))


def stats_rows(summary: Any) -> list[tuple[str, str]]:
    """The report's own statistics (``payload_bytes``, ``unmodelled_bytes``, …)
    as key/value rows, under Advanced. The keys are the validator's."""
    if summary is None:
        return []
    return [(str(k).replace("_", " "), str(v)) for k, v in summary.stats]

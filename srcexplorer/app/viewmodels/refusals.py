"""EXPLORE surface. Every refusal this window has surfaced, kept for the length
of the session.

``documents/failed_source.py`` names the defect this repairs: *"the current
Explorer's refusal is a dialog: it is acknowledged, and then the thing the user
pointed at is gone, so there is nothing to retry, no record of what was tried,
and no way to ask a smaller question about it."* A failed **source** keeps its
node; a failed anything-else had nowhere to be kept. This is that place —
Diagnostics shows it, and the diagnostic bundle can carry it.

It is deliberately small: an append-only list of what the shell already drew
inline. It stores the adapter's own ``AdapterError`` object, never a rewritten
copy, so the row in Diagnostics and the banner on the surface are the same
sentences (UXRN D22, D9).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

#: How many are kept. A session that produced more than this has a bigger
#: problem than a scroll bar, and the developer log holds every one anyway.
LIMIT = 200


@dataclass(frozen=True)
class Refusal:
    """One refusal, as it was shown."""

    when: float
    where: str                       # the surface that drew it, in its words
    error: Any                       # the adapter's AdapterError, untouched
    doing: str = ""                  # what the person had asked for
    case: str = ""                   # the walkthrough case id, when driven

    @property
    def title(self) -> str:
        return getattr(self.error, "title", "") or "Something went wrong"

    @property
    def cause(self) -> str:
        return getattr(self.error, "cause", "") or ""

    @property
    def word(self) -> str:
        return getattr(self.error, "user_word", "") or ""

    @property
    def clock(self) -> str:
        return time.strftime("%H:%M:%S", time.localtime(self.when))


@dataclass
class Ledger:
    """The session's refusals, newest last."""

    rows: list[Refusal] = field(default_factory=list)

    def record(self, error: Any, where: str = "", doing: str = "",
               case: str = "") -> Refusal:
        row = Refusal(time.time(), where, error, doing, case)
        self.rows.append(row)
        del self.rows[:-LIMIT]
        return row

    def newest_first(self) -> tuple[Refusal, ...]:
        return tuple(reversed(self.rows))

    def clear(self) -> None:
        self.rows.clear()

    def __len__(self) -> int:
        return len(self.rows)


#: One ledger per process. The shell has one window; a second window would
#: want its own, and that is the day this becomes an attribute of the Shell.
LEDGER = Ledger()


def record(error: Any, where: str = "", doing: str = "",
           case: str = "") -> Refusal:
    return LEDGER.record(error, where, doing, case)

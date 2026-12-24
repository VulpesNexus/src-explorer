"""srcsdk.validate — L3 gate: round-trip, invariants, corpus proof, regression.

`framework` is what a codec's validate() is written against; `roundtrip` is the
single-file gate; `corpus` runs that gate over the real retail dumps and is what
authorizes `round_trip_proven` on a codec.
"""
from .roundtrip import round_trip, RoundTripResult, check_fixtures  # noqa: F401
from .framework import (  # noqa: F401
    Checker, Report, Issue, issue, ERROR, WARN, INFO)
from . import corpus  # noqa: F401
#: The corpus run's verdict vocabulary. **`PASS` is one of four**, and the
#: other three are three different reasons no proof exists -- see
#: `corpus.CorpusReport`.
from .corpus import (  # noqa: F401
    PASS, FAIL, NOT_MEASURED, INFRASTRUCTURE_FAILURE, VERDICTS)

"""
srcsdk.core.measurement — did this run observe the population it is about to act on?

    m = measurement.measured(rows=0, source_count=884, unit="file",
                             subject="Burnout 3 (Retail) ...")
    m.status                      -> "measured-empty"
    m.may_write                   -> False        (there is nothing to write)
    m.sentence()                  -> "No outstanding file was found after
                                      scanning 884 files."

    m = measurement.unmeasured(measurement.BASELINE_LAYOUT_MISMATCH,
                               subject=..., source_count=228, matched=2)
    m.may_write                   -> False        (and this one is a refusal)
    m.sentence()                  -> "Could not measure ...: the baseline
                                      names 228 paths and only 2 of them are
                                      in this directory …"

**An empty list is two different facts and the code could not tell them
apart.** `[]` from a tool that walked a build and found nothing outstanding
means *this build is complete*. `[]` from a tool whose build directory was not
where it looked means *nothing was measured at all*. Both render as `0`, both
exit `0`, and one of them is a tool reporting a corpus it never opened.

Three of the four writers this module was written for could produce the second
kind, and two of them would then **write into a build directory** on the
strength of it. Measured on 2026-08-21, before any change:

    tools.ledgerrepair    the 2026-08-18 baseline names 32,395 paths and
                          **6,375 of them (19.7%) still address the tree**,
                          because the 2026-08-19 shape normalization retired
                          the `Assets/` level the census recorded. `--apply`
                          would have rewritten 100+ ledgers stamping **55,782
                          files as extracted by this project**, 24,533 of them
                          falsely, each with a recomputed SHA-256 beside it
    tools.discextract     a build directory that is not there walks to `{}`,
                          so **every file on the disc reads as missing** and
                          `apply_plan` calls `os.makedirs` and writes the whole
                          image into a directory it just created
    tools.geomfill        the same shape: `_held` on an absent directory
                          returns two empty indexes and the entire dependency
                          closure is planned for extraction
    tools.corpusextract   resolved its source image through a `{basename:
                          path}` index. **5 of the 99 basenames the corpus
                          names are ambiguous over 12 instances** — `track.bin`
                          names four discs — so 11 files, 20,007,232 bytes,
                          would have been written into five build directories
                          **from another game's disc**, and recorded in the
                          ledger as extracted from that build's own image

None of those is a bug in a loop. Each is one value — an empty container --
being asked to carry two meanings.

The three states
----------------
    MEASURED_NONEMPTY   the population was observed and holds records
    MEASURED_EMPTY      the population was observed and holds none. **This is
                        a success**, and a fix that refuses every empty result
                        would break the normal state of a complete corpus
    UNMEASURED          the population could not be established at all: the
                        directory is absent, the index is missing, the image
                        did not open, the prerequisite is not there

`PARTIAL` is a **fourth** state and exists at one level only: a *run* covering
many builds, where some were measured and some were not. A single population is
never `PARTIAL` — it was observed or it was not — and `combine()` is the only
producer.

Why the reason is a code and not a sentence
-------------------------------------------
`REASONS` is closed, the way `core.ignorance.Blocker` is closed, and for the
same argument: *"unknown"* is not a finding, *"unknown because the directory
this tool addressed does not exist"* is. A caller can branch on the code, a
report can render the sentence, and a reason nobody declared cannot be
invented at a call site.

Not a framework
---------------
No base class, no registry, no exception hierarchy, and nothing here knows what
a build or a disc is. It is a value and a vocabulary; the tools keep their own
plans, ledgers and reports. Stdlib-only.
"""

#: The population was observed and holds records.
NONEMPTY = "measured-nonempty"
#: The population was observed and genuinely holds none. A success.
EMPTY = "measured-empty"
#: The population could not be established. **Never a license to write.**
UNMEASURED = "unmeasured"
#: A *run* in which some populations were measured and some were not. Produced
#: only by `combine()`; a single `Measurement` is never this.
PARTIAL = "partial"

#: The two states that mean *the tool looked*.
MEASURED = (NONEMPTY, EMPTY)
STATUSES = (NONEMPTY, EMPTY, UNMEASURED)

# --------------------------------------------------------------- reasons ---
#: The directory the tool addressed is not on disk. `os.walk` over a missing
#: root yields nothing and raises nothing, which is how this became invisible.
BUILD_DIRECTORY_ABSENT = "build-directory-absent"
#: No source image is reachable for this build, so nothing can be differenced
#: against it.
NO_SOURCE_IMAGE = "no-source-image"
#: An image was resolved by name and nothing proves it is *this build's* image.
#: A name is not an identifier: five of the corpus's image basenames name more
#: than one disc.
IMAGE_UNPROVEN = "image-unproven"
#: The image is there and would not open.
IMAGE_DID_NOT_OPEN = "image-did-not-open"
#: The image opened and its file tree walked to nothing.
IMAGE_TREE_EMPTY = "image-tree-did-not-walk"
#: The container is one no walker in this SDK reads — a cartridge ROM, an
#: encrypted disc. Declared rather than failed.
CONTAINER_UNSUPPORTED = "container-unsupported"
#: One directory holding more than one build. One directory, one image.
MULTI_BUILD_DIRECTORY = "multi-build-directory"
#: The pre-extraction baseline census has no row for this directory, so what it
#: held before this project touched it is not on record.
BASELINE_ROW_ABSENT = "baseline-row-absent"
#: The baseline has a row and its paths address a layout this directory no
#: longer uses, so the overlap is not a measurement of anything.
BASELINE_LAYOUT_MISMATCH = "baseline-layout-mismatch"
#: The file ledger the plan is derived from is absent or empty.
FILE_LEDGER_ABSENT = "file-ledger-absent"
#: The build occupies a subtree of somebody else's disc and that subtree is not
#: on the image the link names.
COMPONENT_ABSENT = "component-absent-from-image"
#: *2026-09-03.* No in-scope extracted asset tree resolved at all, so the
#: population a corpus run is about was never walked. Distinct from *walked and
#: held none*: `validate.corpus` has gone dark three times — a retired
#: `Assets/` level, a hardcoded dump path, a registry join — and each time it
#: reported the same `0` a genuinely empty corpus reports. The two need
#: different words because they need different repairs.
CORPUS_TREES_ABSENT = "corpus-trees-absent"
#: The build's own extraction ledger is there and does not parse. Writing would
#: replace the only record of what earlier runs added.
LEDGER_DAMAGED = "ledger-damaged"

#: Every reason, and the sentence a person reads. **A reason not in this table
#: cannot be constructed**, which is what keeps the set closed.
REASONS = {
    BUILD_DIRECTORY_ABSENT:
        "the directory this tool addressed is not on disk, so nothing in it "
        "was examined",
    NO_SOURCE_IMAGE:
        "no source image is reachable for this build",
    IMAGE_UNPROVEN:
        "an image was found by filename and nothing proves it is this "
        "build's, and five of the corpus's image filenames name more than "
        "one disc",
    IMAGE_DID_NOT_OPEN:
        "the source image would not open",
    IMAGE_TREE_EMPTY:
        "the source image opened and its file tree walked to nothing",
    CONTAINER_UNSUPPORTED:
        "no walker in this SDK reads this image's container",
    MULTI_BUILD_DIRECTORY:
        "this is a multi-build directory: it holds more than one build and "
        "this tool completes one directory from one image",
    BASELINE_ROW_ABSENT:
        "the pre-extraction baseline census has no row for this directory, so "
        "what it held before this project touched it is not on record",
    BASELINE_LAYOUT_MISMATCH:
        "the baseline's paths address a layout this directory no longer uses",
    FILE_LEDGER_ABSENT:
        "the file ledger this plan is derived from is absent or empty",
    COMPONENT_ABSENT:
        "the subtree this build occupies is not on the image the link names",
    CORPUS_TREES_ABSENT:
        "no in-scope extracted asset tree resolved, so the corpus this run "
        "reports on was never walked",
    LEDGER_DAMAGED:
        "the build's extraction ledger is damaged",
}


class Measurement(object):
    """One population, and whether it was observed.

    `rows` is whatever the caller counts — outstanding files, ledger entries,
    plans. `source_count` is **how much was examined to get there**, and it is
    what makes a zero legible: *"no outstanding file after scanning 884"* is a
    measurement and *"0 found"* is not.
    """

    __slots__ = ("status", "rows", "reason", "source_count", "subject",
                 "unit", "source_unit", "detail")

    def __init__(self, status, rows=0, reason="", source_count=0, subject="",
                 unit="file", detail="", source_unit="file"):
        if status not in STATUSES:
            raise ValueError("not a measurement status: %r" % (status,))
        if status is UNMEASURED and reason not in REASONS:
            raise ValueError("unmeasured needs a declared reason: %r"
                             % (reason,))
        if status in MEASURED and reason:
            raise ValueError("a measured population has no refusal reason")
        self.status = status
        self.rows = rows
        self.reason = reason
        self.source_count = source_count
        self.subject = subject
        self.unit = unit
        #: What `source_count` counts. **Not the same noun as `unit`**: a tool
        #: reports *"3 outstanding files after scanning 884 files"*, and using
        #: one word for both produced *"scanning 3 outstanding files"*.
        self.source_unit = source_unit
        self.detail = detail

    # -- the three questions a caller actually asks ------------------------
    @property
    def measured(self):
        """Did the tool observe this population at all?"""
        return self.status in MEASURED

    @property
    def may_write(self):
        """**May a caller mutate a build on the strength of this?**

        Only when something was observed *and* there is something to act on.
        An unmeasured population never reaches here, which is the whole point;
        a measured-empty one returns `False` because there is nothing to write,
        not because anything is wrong.
        """
        return self.status == NONEMPTY

    @property
    def refused(self):
        return self.status == UNMEASURED

    # -- rendering ---------------------------------------------------------
    def sentence(self):
        """One line, in the language the CLI prints.

        **Never `0 found` for an unmeasured population.** The count and the
        denominator are both in the measured sentence so a reader can see the
        difference without knowing the tool.
        """
        who = (" for %s" % self.subject) if self.subject else ""
        if self.status == UNMEASURED:
            return ("Could not measure%s: %s%s."
                    % ((" " + self.subject) if self.subject else " this",
                       REASONS[self.reason],
                       (" -- " + self.detail) if self.detail else ""))
        scanned = ("" if not self.source_count else
                   " after scanning %s %s%s"
                   % (format(self.source_count, ","), self.source_unit,
                      "" if self.source_count == 1 else "s"))
        if self.status == EMPTY:
            return ("No matching %s was found%s%s."
                    % (self.unit, who, scanned))
        return ("%s %s%s found%s%s."
                % (format(self.rows, ","), self.unit,
                   "" if self.rows == 1 else "s", who, scanned))

    def as_dict(self):
        return {"status": self.status, "rows": self.rows,
                "reason": self.reason, "source_count": self.source_count,
                "subject": self.subject, "unit": self.unit,
                "source_unit": self.source_unit, "detail": self.detail}

    def __repr__(self):
        return "<Measurement %s %s rows=%d%s>" % (
            self.status, self.subject or "-", self.rows,
            " " + self.reason if self.reason else "")


def measured(rows, source_count=0, subject="", unit="file", detail="",
             source_unit="file"):
    """A population that was observed. `rows` decides which of the two it is."""
    n = rows if isinstance(rows, int) else len(rows)
    return Measurement(NONEMPTY if n else EMPTY, rows=n,
                       source_count=source_count, subject=subject, unit=unit,
                       detail=detail, source_unit=source_unit)


def unmeasured(reason, subject="", source_count=0, unit="file", detail="",
               source_unit="file"):
    """A population that could not be established. **Refuses to be a zero.**"""
    return Measurement(UNMEASURED, rows=0, reason=reason,
                       source_count=source_count, subject=subject, unit=unit,
                       detail=detail, source_unit=source_unit)


# ------------------------------------------------------------- run level ---
#: What a command-line tool returns. **The semantic result is authoritative
#: and the exit code renders it**, which is why these live beside the states
#: rather than inside any one tool.
#:
#: `2` is not new: `tools.collisionrebuild.main` has ended
#: `return 2  # measured nothing != measured clean` since the collision work,
#: and it was the only instance of the distinction in the SDK. This makes it
#: the convention rather than a local habit.
EXIT_OK = 0            # every population was measured; nonempty or empty
EXIT_ERROR = 1         # something failed: a write, a verify, a parse
EXIT_REFUSED = 2       # at least one population was not measured


def combine(items):
    """Run-level status over many populations.

    `PARTIAL` is returned when the run both measured something and refused
    something, because a run that repaired 99 builds and could not see the
    100th is neither a success nor a refusal, and reporting it as either
    loses the half the reader needs.
    """
    items = list(items)
    if not items:
        return UNMEASURED
    refused = [m for m in items if m.refused]
    if len(refused) == len(items):
        return UNMEASURED
    if refused:
        return PARTIAL
    return NONEMPTY if any(m.status == NONEMPTY for m in items) else EMPTY


def exit_code(status):
    """The exit code that renders a run-level status."""
    return EXIT_REFUSED if status in (UNMEASURED, PARTIAL) else EXIT_OK

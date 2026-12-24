"""
srcsdk.core.identify — what a file *is*, asked of its bytes.

    v = identify.verdict(path, blob)
    v.detected.label        "PlayStation 2 executable (ELF32 MIPS)"
    v.declared.label        "MPEG-2 video elementary stream"
    v.agreement             identify.MISMATCH

**The filename is evidence. The detected format is truth.**

Every other classifier in this package is keyed by name. `core.formats.describe`
answers from the path, then the stem, then the extension, then the ignorance
registry — four rungs, and *all four are the file's name*. `core.formatregistry`
is keyed by extension. `codecs.base.identify` prefers a declared magic and then
falls straight to `Codec.ext`. Nothing in the SDK asked the bytes first, and the
corpus has falsified the naming assumption in every direction:

  * **`.AC3` is two formats.** 90 files are Criterion's *AI car, detail 3* --
    a `RaceCarHeader` over RenderWare — and 36 are Dolby Digital audio. Both
    readings are correct for their own files and neither is correct for the
    extension.
  * **`.PSS` is two formats.** Burnout's streamed static world, and — on a
    magazine coverdisc — Sony's MPEG program stream. A first pass at disc
    triage scored 144 "hits" on a disc holding one Burnout folder because of it.
  * **`.M2V` is four formats.** 341 are genuine MPEG-2 elementary streams and
    42 are not — **26 of them are PlayStation 2 executables**, wrapped 2,048
    bytes in, which is why `_wrapped_container` exists: a magic test that only
    looks at offset 0 found none of them.
  * **`.XML` is not XML.** All 15 `VDB.XML` in the corpus open `02 00 00 00`;
    none begins with a tag. The registry recorded *"standard XML, so it needs
    no codec"* — read off the name, with nothing opened.
  * **The extension can be a serial number.** A PlayStation boot executable is
    `SLUS_204.97`: the dot belongs to the catalog serial, not to a suffix.
    **55 of the corpus's 847 executables** are named this way, across **33
    distinct** two-digit "extensions", so anything grouping by suffix sees 33
    formats where there is one. Matched here as a *convention*, not a suffix.
  * **`.eff`/`.4x4`/`.ttx`/`.bg`/`.nbg`/`.lst`/`.mut`/`.nob`/`.nds`** are one
    container under nine names, and 14 of 338 `.4x4` do not carry it.

This module is the answer to the question those all share: *ask the bytes*.

Three rules
-----------
**A signature owns the names it expects.** `Signature.ext` lists the extensions
this content normally appears under, so a mismatch is *measured* — content
found under a name its own signature does not list — rather than looked up in a
second table that would drift from the first. A signature that declares no
extensions makes no claim about naming and can never report a mismatch.

**Identification is a list of checks, not a verdict.** `Objective 6` of the
sprint that produced this module: *do not stop after detecting ELF; measure why
it is ELF*. Every probe returns the checks it ran and whether each passed, so
`confidence` is `passed of attempted` — a fraction with a denominator and a
named producer, which is the only kind of score `model.maturity.Score` permits.
There is deliberately **no percentage invented here**: `5 of 5 checks` is a
measurement and `100%` is a rounding of one.

**A probe delegates; it does not re-implement.** The executable probe asks
`bin.container`, the RenderWare probe asks `bin.rwchunk`, the codec probe asks
each `Codec.magic` the codecs already declare. This module owns *which question
to ask first*, and owns no format knowledge that another module owns — the rule
`tools.sdkaudit` exists to enforce.

Three more rules govern when a name may be **accused** rather than merely
described — only a declared signature may refute, a partial read never may, and
an extension any codec calls `weak_ext` never may. They are at `testable()`,
`refuted()` and `Verdict.mismatched`, each beside the defect that earned it.

Precedence — when a specific claimant outranks a generic one
------------------------------------------------------------
**A generic container signature can hide a stronger reading, and it did.** The
`riff` row above matches `RIFF` at +0 and sits at rung 2; `codecs.mvi` matches
`MVI_` at +8 and sits at rung 3. So the twelve Burnout Legends DS movies --
a format this SDK reads to the final byte, exports, and lists in its video
matrix — were *described* as **"RIFF container (WAV / AVI / ATRAC3)"**, which
is true of the transport and says nothing about the file. `MVI_` at +8 is
RIFF's own **form type**: the field a RIFF header carries in order to say which
RIFF format follows. The specific claimant was reading the generic one's
discriminator and losing to it.

`refines()` is the rule, it has one owner, and both of its conditions are
about bytes:

  * **a structural sniff never outranks a declared signature.** Same argument
    `testable()` makes for refutation: a sniff's false negatives are a fact
    about the SDK, so putting one above a declared magic puts our heuristics
    above Criterion's bytes.
  * **a declared magic outranks a signature when it reads further into that
    signature's own header** — deeper in, or longer at the same offset. That
    is the same evidence measured further, not a rival reading.

**Equal evidence does not flip, and that is deliberate.** Four signatures
state exactly the magic a codec states — `mpeg2-es`/`m2v`, `psmf`, `png`,
`mpeg-ps` — and a codec is arguably the better claimant for them because it
names a reader and reaches the concept layers. That is a *preference*, not
evidence, so nothing here acts on it and those 3,363 files are untouched.

Measured before the rule was written, over **68,353 corpus files**: nine
signature-versus-specific conflicts exist, and the rule moves exactly two of
them — **12** `.mvi` (RIFF's form type) and **1,783** `.sgd` (`SGDVER` inside
the eight-byte banner `SGDVER 7`). The other seven — 3,363 equal-evidence
matches and 2,432 sniffs, including two TrickStyle `.PAK` that `psw.sniff`
claims and is wrong about — keep the identification they already had.
`Reversing/Documentation/CONTENT_IDENTIFICATION.md` §8 holds the table.

Authority: `Reversing/Documentation/CONTENT_IDENTIFICATION.md`. Findings:
`DISGUISED_EXECUTABLES.md`. Corpus measurement:
`python -m srcsdk.tools.contentaudit`.

Stdlib-only.
"""
import collections
import math
import os
import re
import struct
from .counts import counted

# ---- how strongly the content was recognized -------------------------------
# The same ordering `codecs.base` uses for codec matching, extended one rung
# down. Words, not numbers: a strength is a *kind* of evidence, and the project
# already refuses a second confidence scale (`model/experiment.py`).
MAGIC = "magic"            # a declared signature matched at a declared offset
STRUCTURE = "structure"    # no magic; the header is self-consistent
WEAK = "weak"              # a statistical property only (entropy, all-zero)

STRENGTHS = (MAGIC, STRUCTURE, WEAK)

# ---- what the name and the bytes said about each other ---------------------
AGREES = "agrees"          # content recognized, and its own signature expects this name
MISMATCH = "mismatch"      # content recognized, and its signature does not expect this name
REFUTED = "refuted"        # nothing recognized it, and the name's own format has a
                           # content test that these bytes fail
UNDECLARED = "undeclared"  # content recognized, nothing in the catalog names this extension
UNDETECTED = "undetected"  # catalog names the extension, no probe recognized the bytes
UNKNOWN = "unknown"        # neither

AGREEMENTS = (AGREES, MISMATCH, REFUTED, UNDECLARED, UNDETECTED, UNKNOWN)

#: The two agreements that are findings rather than states of knowledge.
#:
#: They are kept apart because they answer different questions and cost
#: different work. **MISMATCH** means the SDK knows what this is and the name is
#: wrong — actionable immediately. **REFUTED** means the SDK knows what the
#: name promised, has a test for it, and these bytes fail it: the file is a
#: disguise whose contents are still unidentified, which is a research item.
#: Collapsing them would have hidden the whole `.m2v` finding inside
#: "unrecognised", where 3,700 ordinary undecoded files already live.
DISAGREEMENTS = (MISMATCH, REFUTED)

#: How much of a file a probe may look at. Every probe here reads a header or a
#: bounded window; nothing scans a 93 MB world to decide what it is.
WINDOW = 1 << 16

Check = collections.namedtuple("Check", "name passed detail")


class Identification(object):
    """What the bytes are, and the checks that say so."""

    __slots__ = ("label", "family", "probe", "strength", "checks", "note",
                 "expects", "purpose")

    def __init__(self, label, family, probe, strength=MAGIC, checks=(),
                 note="", expects=None, purpose=""):
        self.label = label
        self.family = family
        self.probe = probe
        self.strength = strength
        self.checks = tuple(checks)
        self.note = note
        #: Extensions this *particular* identification expects, when the probe
        #: can compute them and a static `Signature.ext` cannot express them.
        #: The RenderWare container is the case: it is `.rws`, `.dff`, `.dic`,
        #: `.awd`, `.hwd`, `.lwd` and more, and which of those a given stream
        #: could be is decided by *which codecs also claim these bytes* — a
        #: per-file answer. `None` means "ask the static tables".
        self.expects = None if expects is None else tuple(
            e.lower() for e in expects)
        #: **What the thing is for**, when a probe measured it from the bytes.
        #: Distinct from `label`, which says what the bytes *are*: an ELF32
        #: MIPS relocatable object is a representation, and *Sony's DNAS 2
        #: network authentication module* is a purpose. Empty is the honest
        #: default — most probes recognize a shape and know nothing about
        #: intent, and `purpose_of()` then falls back to what the SDK's own
        #: concept and asset-kind layers say about the *detected* format.
        self.purpose = purpose

    # -- Objective 6: measure WHY, never only WHAT --------------------------
    @property
    def passed(self):
        return sum(1 for c in self.checks if c.passed)

    @property
    def attempted(self):
        return len(self.checks)

    @property
    def confidence(self):
        """`(passed, attempted)` — never a bare number, never a percentage.

        A percentage would be a number this module invented. `5 of 5 checks`
        names its own denominator and the reader can see which five.
        """
        return (self.passed, self.attempted)

    def reasons(self):
        """The evidence, strongest first, for display beside the label."""
        return tuple("%s%s" % (c.name, " -- " + c.detail if c.detail else "")
                     for c in self.checks if c.passed)

    def failures(self):
        return tuple("%s%s" % (c.name, " -- " + c.detail if c.detail else "")
                     for c in self.checks if not c.passed)

    def __repr__(self):
        return "<Identification %s (%s, %d/%d)>" % (
            self.label, self.strength, self.passed, self.attempted)


Declaration = collections.namedtuple("Declaration", "label subsystem how note")

#: One thing about a file that is genuinely uncertain. **Not** "this extension
#: has more than one meaning" — that is a measured property of the corpus and
#: the ordinary case, not an exception.
Concern = collections.namedtuple("Concern", "kind detail")

#: How a structural tie names the other readers (`_codec_sniff`).
CLAIMED_BY = "also claimed by "

UNIDENTIFIED = "unidentified"    # no probe claimed these bytes
UNATTESTED = "unattested"        # identified, and this extension has never
                                 # been observed holding this before
CONTESTED = "contested"          # more than one probe claimed it
TRUNCATED = "truncated"          # decided on a partial read
CONTRADICTED = "contradicted"    # the name's own signature is absent and
                                 # nothing else claimed the bytes

CONCERNS = (UNIDENTIFIED, UNATTESTED, CONTESTED, TRUNCATED, CONTRADICTED)

#: What the Explorer shows instead of one "format" field.
#:
#: Four questions that were one word. `container` is transport and naming;
#: `content` is what the bytes are; `codec` is which reader the SDK will use;
#: `purpose` is what the thing is *for*. A `.m2v` holding Sony's authentication
#: module has a different answer to all four, and a UI with one slot has to
#: pick one and be wrong about three.
#:
#: `platform` was added last and defaults to `""` on purpose: every caller
#: builds a `Description` through `Verdict.describe()`, and the two that read
#: one -- `core.diagnostics.no_reader` and `tools.openasset.identification_rows`
#: -- read it by name, so a fifth question costs neither of them an edit.
Description = collections.namedtuple("Description",
                                     "container content codec purpose "
                                     "platform",
                                     defaults=("",))


class Verdict(object):
    """One file's name and one file's content, kept apart on purpose.

    The Explorer renders this directly: *filename*, *detected content*,
    *confidence*, *reason*. Collapsing the two halves into one "type" field is
    exactly how the window title came to read `M2V` over a file the SDK had
    never opened as one.
    """

    __slots__ = ("path", "detected", "declared", "agreement", "signature",
                 "complete", "provisional", "platform", "platform_witness",
                 "_blob")

    def __init__(self, path, detected, declared, agreement, signature=None,
                 complete=True, provisional=False, blob=b"",
                 platform="", platform_witness=""):
        self.path = path
        #: The bytes the verdict was reached on. Kept so `tested()` and
        #: `describe()` can answer *afterward* without the caller having to
        #: hold them — a UI that has to keep the blob alive to ask a follow-up
        #: question is a UI that will forget to.
        self._blob = blob or b""
        self.detected = detected
        self.declared = declared
        self.agreement = agreement
        self.signature = signature
        #: Were the *whole* file's bytes available? A signature sits in the
        #: first bytes and survives a window; a **refutation does not**, because
        #: it is a statement that no test accepted, and several content tests
        #: check a declared size against the file's actual length.
        self.complete = complete
        #: True when a window-only reading would have disagreed with the name
        #: and the disagreement has not been confirmed against the whole file.
        #: `tools.contentaudit` re-reads exactly these.
        self.provisional = provisional
        #: **Which console wrote these bytes, and who says so.** A platform
        #: code as `core.identity.PLATFORM_WORDS` spells it, or
        #: `PLATFORM_UNRESOLVED` when a probe ran and its own oracles
        #: contradicted each other, or `""` when nothing answered.
        #:
        #: `platform_witness` is a name from `core.buildid.WITNESSES` and is
        #: `"content"` whenever this slot is filled here, because every row of
        #: `PLATFORM_PROBES` reads the file. The weaker witnesses are for the
        #: callers: `tools.openasset` falls back to `"name"` -- a directory
        #: claim -- and records that it did. Nothing sets this from a folder,
        #: and **nothing here defaults to PS2**: the SDK spent a release
        #: handing every unplaced file a PS2 `Context` because `""` was read
        #: as `"ps2"` one layer up.
        self.platform = platform
        self.platform_witness = platform_witness

    @property
    def ext(self):
        return os.path.splitext(self.path or "")[1].lower()

    @property
    def label(self):
        """The one line to show a user: content if known, else the name's."""
        if self.detected is not None:
            return self.detected.label
        if self.declared is not None:
            return self.declared.label
        return "unrecognised"

    @property
    def mismatched(self):
        """A confirmed disagreement. **Never true on a partial read.**

        This is the property the Explorer's warning banner and the audit's
        headline both gate on, so a disagreement that has not been checked
        against the whole file cannot be reported as one. That defect was live
        for the length of one test run: a 64 KB window made `GLOBAL.DIC` and
        every Generation 0 vehicle read as *refuted*, because `texdict.sniff`
        and `pcf.sniff` check a declared extent against `len(blob)` and a
        truncated blob fails them. A content-first identifier that reports
        false disguises is worse than an extension-first one that reports none.
        """
        return self.agreement in DISAGREEMENTS and not self.provisional

    def warning(self):
        """The mismatch sentence, or "".

        Names **both** readings, because a user who came looking for a video
        needs to be told what they have instead, and a user who suspected a
        disguise needs the filename's claim quoted back.
        """
        if not self.mismatched:
            return ""
        name = os.path.basename(self.path or "") or "this file"
        declared = self.declared.label if self.declared else (
            "the %s extension" % self.ext if self.ext else "its name")
        if self.agreement == REFUTED:
            return ("%s is named as %s and its contents are not: the content "
                    "test for that format refuses these bytes, and no other "
                    "format the SDK knows claims them%s. The filename is "
                    "evidence; the detected format is truth."
                    % (name, declared,
                       " (%s)" % self.detected.label
                       if self.detected is not None else ""))
        return ("%s is named as %s and its contents are %s (%d of %d checks: "
                "%s). The filename is evidence; the detected format is truth."
                % (name, declared, self.detected.label,
                   self.detected.passed, self.detected.attempted,
                   "; ".join(self.detected.reasons()[:4])))

    # -- Objective 1: four questions, not one word -------------------------
    def describe(self):
        """`Description(container, content, codec, purpose)`.

        **Every field is derived; none is written here.** `container` is the
        suffix as worn plus what the catalog says that name claims; `content`
        is the probe's label; `codec` is whichever reader `codecs.base.identify`
        would actually select for these bytes; `purpose` is the probe's own
        measurement if it made one, else what `core.ecology` and
        `core.assetkind` say about the **detected** format — never about the
        extension, which is the whole point.
        """
        container = self.ext.lstrip(".").upper() or "(no extension)"
        content = (self.detected.label if self.detected is not None
                   else "not identified")
        return Description(container, content, self._codec_name(),
                           self.purpose(), self.platform_phrase())

    def platform_phrase(self):
        """The platform and the witness for it, as one line, or `""`.

        **A platform shown without its witness is a claim with no grade**, and
        the Explorer had one of those for a year: its Platform row read the
        *codec class attribute* (`codecs.base.Codec.platform`), which says what
        a reader is for and nothing whatever about the file on screen. So the
        witness travels with the value, in the vocabulary
        `core.buildid.WITNESSES` already uses for builds rather than in a
        second one invented for assets.
        """
        if not self.platform:
            return ""
        from . import identity
        if self.platform == PLATFORM_UNRESOLVED:
            return ("not established -- a probe read these bytes and its "
                    "oracles disagree (witness: %s)"
                    % (self.platform_witness or "none"))
        return "%s (witness: %s)" % (identity.platform_label(self.platform),
                                     self.platform_witness or "none")

    def _codec_name(self):
        return _reader_name(self.path, self._blob)

    def purpose(self):
        """What this content is *for*, or "". Never guessed from the name."""
        if self.detected is None:
            return ""
        if self.detected.purpose:
            return self.detected.purpose
        return purpose_of(self.detected)

    # -- Objective 2: polymorphism is ordinary -----------------------------
    def attested(self):
        """`[attestation.Usage]` — what this extension has been seen holding.

        From the generated census, so an extension gains a usage by a file
        existing rather than by somebody remembering to write a row.
        """
        from . import attestation
        return attestation.identified_usages(self.ext)

    @property
    def polymorphic(self):
        from . import attestation
        return attestation.polymorphic(self.ext)

    @property
    def expected(self):
        """Is the detected content a **known** usage of this extension?

        `None` when nothing has been measured — which is different from
        `False`, and collapsing them would report every file as a surprise on a
        machine that has never run the audit.
        """
        from . import attestation
        if not attestation.available():
            return None
        if self.detected is None:
            return None
        return attestation.attests(self.ext, self.detected.probe)

    # -- Objective 3: warn about uncertainty, not about polymorphism -------
    def concerns(self):
        """`[Concern]` — what is genuinely uncertain about this file.

        **An extension having several attested meanings is not a concern.**
        That was the defect this method exists to fix: the first content-first
        Explorer raised a warning on every `.ac3` vehicle and every disguised
        `.m2v`, which trains a user to dismiss the banner — and the banner is
        then unavailable for the cases that matter.

        A concern is one of five things, and each names an action:

          `unidentified`   nobody can say what this is
          `unattested`     identified, and never seen under this name before
          `contested`      more than one probe claimed it
          `truncated`      decided on a partial read; ask again with the file
          `contradicted`   the name's own signature is absent and nothing else
                           claimed the bytes
        """
        out = []
        if self.provisional or not self.complete:
            out.append(Concern(TRUNCATED,
                               "only part of the file was read, so this "
                               "reading is provisional"))
        if self.detected is None:
            out.append(Concern(UNIDENTIFIED,
                               "no probe in the SDK claims these bytes"))
            if self.agreement == REFUTED:
                out.append(Concern(
                    CONTRADICTED,
                    "the content test for %s refuses these bytes"
                    % (self.declared.label if self.declared
                       else "this extension")))
            return out
        if not self.identified:
            out.append(Concern(
                UNIDENTIFIED,
                "%s is a property of the bytes, not a format" %
                self.detected.label))
        elif self.expected is False:
            out.append(Concern(
                UNATTESTED,
                "%s has not been observed under %s anywhere in the corpus"
                % (self.detected.label, self.ext or "this name")))
        for check in self.detected.checks:
            if check.name == "sole claimant" and not check.passed \
                    and not self._settled_by_name(check):
                out.append(Concern(CONTESTED, check.detail))
        return out

    def _settled_by_name(self, check):
        """Whether the file's name decides between the readers that claim it.

        It does when this content is known under the name and the content of
        no rival is. Burnout 2's `.bgd` files opened, were drawn, and said
        above the picture that nobody could be sure (2026-12-23). The tie
        stays in the checks.
        """
        from . import attestation
        rivals = check.detail.replace(CLAIMED_BY, "").split(", ")
        return bool(self.expected) and not any(
            attestation.attests(self.ext, rival) for rival in rivals)

    @property
    def identified(self):
        """Did a probe name a **format**, as opposed to a property of bytes?

        `_structural` answers *empty*, *all-zero*, *plain text* and *high
        entropy*. All four are true, useful and **not formats**: they describe
        the bytes without saying what the file is. Treating them as
        identification made a 26-byte file reading `not a burnout asset at all`
        come back as *plain text, no codec* — accurate, and not what a user
        who cannot open their file needs told.

        `plain text` is the interesting one, because for `.txt`, `.inf` and
        `.cfg` it is exactly right. The difference is corroboration: a byte
        property is an identification **when something else already names the
        extension**, and is a description of bytes when nothing does.
        """
        if self.detected is None:
            return False
        if self.detected.probe != "structural":
            return True
        return self.declared is not None

    @property
    def uncertain(self):
        return bool(self.concerns())

    # -- Objective 4: an unknown that explains itself ----------------------
    def tested(self):
        """`[(name, matched)]` — every signature tried against these bytes.

        *"Unknown format"* is a dead end; *"ELF, RenderWare, MPEG, PNG, PBP and
        31 others were tested and none matched"* is a report a person can act
        on, and it is the difference between the SDK saying **it** does not
        know and implying the file is broken.
        """
        return signatures_tried(self.path, self._blob)

    def __repr__(self):
        return "<Verdict %s %s>" % (os.path.basename(self.path or "?"),
                                    self.agreement)


# ============================================================== signatures ===
class Signature(object):
    """One content class, its test, and the names it expects to wear.

    `ext` is the load-bearing field and the reason this is a class rather than
    a dict: **the signature declares which extensions are consistent with it**,
    so a mismatch is derived from one declaration instead of from a second
    table mapping formats to extensions. A signature with an empty `ext` makes
    no claim about naming — `entropy` and `zeroes` are properties of bytes and
    say nothing about what a file should be called.
    """

    __slots__ = ("name", "label", "family", "ext", "definitive", "test",
                 "strength", "offset", "magic", "header")

    def __init__(self, name, label, family, test, ext=(), definitive=(),
                 strength=MAGIC, magic=b"", offset=0, header=0):
        self.name = name
        self.label = label
        self.family = family
        self.ext = tuple(e.lower() for e in ext)
        #: The bytes this signature tests, and where. Kept because
        #: `refines()` compares one claimant's evidence against another's and
        #: cannot do that through an opaque `test` callable.
        self.magic = bytes(magic or b"")
        self.offset = int(offset)
        #: **How many bytes at `offset` belong to this signature's own
        #: header** — the extent within which a finer claimant is reading one
        #: of *this* header's fields rather than making a different claim.
        #:
        #: Defaults to the magic's own length, which is the honest answer for
        #: a signature that tests everything it knows about: `PSMF` is four
        #: bytes and the fifth is payload, so nothing can refine it.
        #:
        #: It is larger exactly twice, and both were measured rather than
        #: assumed. **RIFF is 12** — tag, size, and the *form type* at +8 that
        #: says which of the eight RIFF formats this is; `codecs.mvi` matches
        #: `MVI_` there, so it is reading RIFF's own discriminator and is not
        #: making a rival claim. **`SGDVER 7` is 8** — the whole ASCII banner,
        #: of which this signature tests the first four and `codecs.sgd` tests
        #: six; 1,909 of 1,909 corpus `.sgd` open with those eight bytes.
        #:
        #: A value here is a claim about the *format*, so it may not be raised
        #: to make a precedence work out. `assert header >= len(magic)` is the
        #: only structural guard available and it is applied at construction.
        self.header = max(int(header or 0), len(self.magic))
        #: Extensions this signature is the **definitive** test for — a file
        #: wearing one and lacking the signature is a disguise. A subset of
        #: `ext`, and usually empty: `.wav` is RIFF and so are five other
        #: suffixes, so RIFF's absence from a `.wav` says something, while
        #: RIFF's absence from a `.csp` says only that `.csp` is not always
        #: RIFF. **Refutation is opt-in**, for the same reason a structural
        #: sniff may not refute: a test that is merely *consistent* with an
        #: extension cannot speak for the extension's absence.
        self.definitive = tuple(e.lower() for e in definitive)
        self.test = test
        self.strength = strength

    # Naming conventions an extension cannot express — a PlayStation boot
    # executable is `SLUS_204.97`, whose "extension" is two digits of a
    # catalog serial — are handled by `_names_it`, which is the one place
    # that compares a detection against a filename. An earlier draft gave
    # `Signature` its own `names_ok` predicate as well; two places answering
    # "does this name fit?" is the defect `sdkaudit` exists to catch, so the
    # unused half was removed rather than left as a second route.


#: PlayStation boot executables are named for their catalog serial:
#: `SLUS_204.97`, `SLES_510.44`, `SCED_507.48`. The dot is part of the serial,
#: not an extension, which is why the corpus holds ELF images under 41 distinct
#: two-digit "extensions". Matching the *convention* is the only way to say
#: that such a file is correctly named.
_SERIAL = re.compile(r"^[A-Z]{4}_\d{3}\.\d{2}$")


def _is_serial_name(base):
    return bool(_SERIAL.match(base.upper()))


def _u32(blob, off, little=True):
    if off + 4 > len(blob):
        return None
    return struct.unpack_from("<I" if little else ">I", blob, off)[0]


# ------------------------------------------------------------- executables --
#: ELF `e_machine` values this corpus contains, and what runs them. Named so a
#: verdict can say *PlayStation 2* rather than *ELF*, which is what a person
#: opening `INTRO.M2V` needs to be told.
ELF_MACHINES = {
    8: ("MIPS", "PlayStation 2 / PSP (MIPS)"),
    0x2A: ("MIPS-RS3-LE", "PlayStation (MIPS little-endian)"),
    20: ("PowerPC", "PowerPC"),
    3: ("i386", "x86"),
}


def _elf(blob, path):
    """ELF, checked all the way down rather than by its four-byte magic.

    `bin.container.elf_sniff` is `blob[:4] == b"\\x7fELF"` and that is the whole
    of it — correct as a router and far too weak as a *claim*, because four
    bytes occur by accident. Objective 6 of this sprint: **measure why it is an
    ELF.** Nine checks, and `elf_parse` is the one that has to succeed for the
    rest to mean anything.
    """
    if blob[:4] != b"\x7fELF":
        return None
    checks = [Check("ELF magic", True, "7f 45 4c 46 at +0")]
    cls = blob[4] if len(blob) > 4 else 0
    data = blob[5] if len(blob) > 5 else 0
    checks.append(Check("ELF class", cls in (1, 2),
                        "ELF%d" % (32 if cls == 1 else 64 if cls == 2 else 0)))
    checks.append(Check("byte order", data in (1, 2),
                        "little-endian" if data == 1 else
                        "big-endian" if data == 2 else "declared %d" % data))
    little = data != 2
    e = "<" if little else ">"
    machine = (struct.unpack_from(e + "H", blob, 18)[0]
               if len(blob) >= 20 else 0)
    known = ELF_MACHINES.get(machine)
    checks.append(Check("machine", known is not None,
                        known[0] if known else "e_machine %d" % machine))
    e_type = struct.unpack_from(e + "H", blob, 16)[0] if len(blob) >= 18 else 0
    checks.append(Check("object type", e_type in (1, 2, 3, 4),
                        {1: "relocatable", 2: "executable",
                         3: "shared object", 4: "core"}.get(e_type,
                                                            "type %d" % e_type)))
    entry = struct.unpack_from(e + "I", blob, 24)[0] if len(blob) >= 28 else 0
    checks.append(Check("entry point", entry != 0, "0x%08X" % entry))
    phnum = struct.unpack_from(e + "H", blob, 44)[0] if len(blob) >= 46 else 0
    checks.append(Check("program headers", phnum > 0,
                        counted(phnum, "program header")))

    sections = ()
    parsed = None
    try:
        from ..bin import container
        parsed = container.parse(blob, os.path.basename(path or "<memory>"))
        sections = parsed.sections
    except Exception as exc:                                 # noqa: BLE001
        checks.append(Check("section table walks", False, str(exc)[:90]))
    else:
        checks.append(Check("section table walks", True,
                            "%d sections" % len(sections)))
        names = set(s.name for s in sections)
        checks.append(Check("named sections", bool(names & {
            ".text", ".data", ".bss", ".rodata"}),
            ", ".join(sorted(n for n in names if n)[:6])))
        debug = sorted(n for n in names
                       if n.startswith(".debug") or n in (".mdebug", ".stab",
                                                          ".stabstr"))
        checks.append(Check("debug sections", bool(debug),
                            ", ".join(debug) if debug else "none"))
        symtab = sorted(n for n in names if n in (".symtab", ".dynsym"))
        checks.append(Check("symbol table", bool(symtab),
                            ", ".join(symtab) if symtab else "none"))

    label = "%s executable (ELF32 %s)" % (
        known[1] if known else "unknown-architecture",
        "MIPS" if machine == 8 else (known[0] if known else "e_machine %d"
                                     % machine))
    if e_type == 1:
        label = label.replace("executable", "relocatable object")
    return Identification(label, "executable", "elf", MAGIC, checks)


#: Offsets a wrapped executable is looked for at, and nothing else.
#:
#: **A bounded list, not a search.** Scanning a file for `7f 45 4c 46` finds one
#: in any large binary by accident — four bytes recur — so the probe only
#: looks where a wrapper would plausibly put a payload: sector and page
#: boundaries. 2,048 is where the corpus's disguised executables actually sit
#: (one CD sector), and it is the only value that has ever answered.
WRAPPER_OFFSETS = (0x800, 0x1000, 0x200, 0x400, 0x100, 0x80, 0x2000, 0x4000)


def _wrapped_container(blob, path):
    """An executable behind a header. **The case this module was built for.**

    Burnout 3's and Burnout Legends' `INTRO2*.M2V` are not videos, are not
    MPEG anything, and are not ELF *at offset zero* — which is why an
    identifier that only asks `blob[:4]` reports them as unrecognised and an
    identifier that asks the extension reports them as MPEG-2. They are a
    **2,048-byte wrapper over a complete PS2 ELF**: `.text` at `0x00100000`,
    `.rel.text`, `.rel.data`, `.rel.rodata`, a 59,728-byte `.symtab` naming
    3,733 symbols, and `e_type` 1 — a *relocatable* module, entered through an
    import table rather than an entry point, which is why `e_entry` is 0.

    So the payload is checked as an executable in its own right, by the same
    reader and the same checks a file that led with the magic would get, and
    the wrapper's size is reported as evidence rather than assumed away.
    """
    if len(blob) < 64:
        return None
    for off in WRAPPER_OFFSETS:
        if blob[off:off + 4] != b"\x7fELF":
            continue
        inner = _elf(blob[off:], path)
        if inner is None:
            continue
        # A wrapped payload has to be a *whole* executable, not four bytes that
        # happened to line up: the section table must have walked.
        walked = [c for c in inner.checks if c.name == "section table walks"]
        if not walked or not walked[0].passed:
            continue
        checks = [Check("wrapper", True,
                        "%d-byte header before the payload" % off)] + \
                 list(inner.checks)
        purpose, why = _payload_purpose(blob)
        if why is not None:
            checks.append(why)
        return Identification(
            "%s, wrapped at +%d" % (inner.label, off), "executable",
            inner.probe, MAGIC, checks,
            note="the executable does not begin at offset 0; %d bytes of "
                 "container precede it" % off,
            purpose=purpose)
    return None


#: Markers that name what a wrapped module is **for**, all read out of the
#: payload itself. Each row is `(name, markers, purpose)` and a row fires only
#: when *every* marker is present — one string is a coincidence, a set of them
#: from different parts of a binary is a statement.
#:
#: `DISGUISED_EXECUTABLES.md` §1.2 measured six independent witnesses for this
#: one; three of them are cheap substring tests and are the three used here.
#: A module the table does not recognize gets **no purpose**, which is correct:
#: the SDK knows what it *is* and does not know what it is *for*.
PAYLOAD_PURPOSE = (
    ("dnas2",
     (b"sceDNAS2", b"_dnasimports", b"DNAS Error"),
     "Sony DNAS 2 network authentication module (third-party, not Criterion)"),
)


def _payload_purpose(blob):
    """`(purpose, Check)` for a wrapped payload, or `("", None)`."""
    window = blob[:WINDOW * 32]          # these markers live in .data/.strtab
    for name, markers, purpose in PAYLOAD_PURPOSE:
        if all(m in window for m in markers):
            return purpose, Check(
                "purpose", True,
                "%s -- %s all present" % (
                    name, ", ".join(m.decode("latin1") for m in markers)))
    return "", None


def _other_container(blob, path):
    """XBE, XEX, PE and DOL — delegated whole to `bin.container`.

    Only ELF gets its own check list above, because ELF is the one that turns
    up under a disguised name in this corpus. The rest are identified by the
    reader that already owns them, and the reader's success *is* the check.
    """
    from ..bin import container
    reader = container.identify(blob)
    if reader is None or reader.name == "elf":
        return None
    checks = [Check("%s signature" % reader.container, True,
                    "%s.sniff accepted these bytes" % reader.name)]
    try:
        parsed = container.parse(blob, os.path.basename(path or "<memory>"))
    except Exception as exc:                                 # noqa: BLE001
        checks.append(Check("header parses", False, str(exc)[:90]))
        parsed = None
    else:
        checks.append(Check("header parses", True,
                            "%d sections" % len(parsed.sections)))
        checks.append(Check("entry point", bool(parsed.entry),
                            "0x%08X" % parsed.entry))
    labels = {"XBE": "Xbox executable (XBE)",
              "XEX": "Xbox 360 executable (XEX2)",
              "PE": "Windows/Xbox PE image",
              "DOL": "GameCube executable (DOL)"}
    return Identification(labels.get(reader.container, reader.container),
                          "executable", reader.name,
                          MAGIC if reader.name != "dol" else STRUCTURE, checks)


# ---------------------------------------------------------------- signatures
def _fixed(magic, offset=0):
    def test(blob, path):
        return blob[offset:offset + len(magic)] == magic
    return test


def _image_ext(reader):
    """The extensions one `bin.discimage` reader is met under.

    **The disc-image extension set has exactly one owner**, and it is the
    module that opens the images: `bin.discimage.IMAGE_READERS`. This row used
    to spell `(".iso", ".bin", ".img", ".gcm", ".cso")` — one of eleven
    hand-typed lists `LOST_DISCOVERIES.md` §3.3 found, no two agreeing.

    It asks **by reader**, not for the whole union, and that distinction is the
    point: `.nds` and `.xiso` are disc-image names and neither ever carries
    `CD001`, so widening this signature's `ext` to `discimage.EXTENSIONS`
    would turn a measured naming claim into a guess and would silence the
    mismatch report this column exists to produce.

    Imported inside the function because `bin.discimage` is stdlib-plus-
    `bin.nds` and this call runs while `_FIXED` is still being built.
    """
    from ..bin import discimage
    return discimage.extensions(reader)


#: Content classes recognized by a signature at a fixed offset.
#:
#: Every row is a magic **measured in this corpus**, and `ext` is the set of
#: extensions the corpus actually shows it under — so the mismatch report is
#: derived from observation rather than from what a name ought to mean. Where a
#: format legitimately appears under several names (the Nintendo DS container
#: wears nine) every one is listed, because a mismatch has to be a genuine
#: surprise or nobody will read the report.
#:
#: Column 6 is `ext` — where this content is *seen*. Column 7 is `definitive`
#: -- where its **absence is a finding**. Almost every row leaves column 7
#: empty, and that is the honest default: RIFF is six extensions, so RIFF's
#: absence from a `.csp` says only that `.csp` is not always RIFF, while its
#: absence from a `.wav` says the file is not a WAV.
#:
#: Column 8 is optional and is `Signature.header` — the extent of this
#: format's own header, which is what lets a *finer* claimant outrank a
#: generic one (see `refines()`). Omitting it means the magic is the whole of
#: what this signature knows, which is true of 34 of these 36 rows.
_FIXED = (
    # name, label, family, magic, offset, ext, definitive[, header]
    # -- containers and images ------------------------------------------------
    # `ext` is **derived** — see `_image_ext`. `bin.discimage` owns which
    # suffixes name a disc image, and this row asks it for the ISO 9660
    # reader's own share rather than keeping a twelfth copy of the answer.
    ("iso9660", "Disc image (ISO 9660)", "container", b"CD001", 0x8001,
     _image_ext("iso9660"), (".iso",)),
    ("zip", "ZIP archive", "container", b"PK\x03\x04", 0, (".zip", ".xpr"),
     (".zip",)),
    ("gzip", "gzip stream", "container", b"\x1f\x8b\x08", 0, (".gz",), (".gz",)),
    ("cab", "Microsoft cabinet", "container", b"MSCF", 0, (".cab", ".hdr"), ()),
    ("msf7", "PDB / RenderWare Studio MSF 7.00", "debug",
     b"Microsoft C/C++ MSF 7.00", 0, (".pdb", ".msf"), (".pdb",)),
    # -- media ---------------------------------------------------------------
    ("mpeg2-es", "MPEG-2 video elementary stream", "video",
     b"\x00\x00\x01\xb3", 0, (".m2v", ".mpv"), (".m2v", ".mpv")),
    ("mpeg-ps", "MPEG program stream (Sony PSS / DVD)", "video",
     b"\x00\x00\x01\xba", 0, (".pss", ".mpg", ".mpeg", ".ipu"), ()),
    ("psmf", "PSP media format (PSMF)", "video", b"PSMF", 0, (".pmf",),
     (".pmf",)),
    # **12, because RIFF's header is a tag, a size and a form type** — and the
    # form type at +8 is the field that says which RIFF format this is. A
    # codec matching there is reading RIFF's own discriminator, which is why
    # `codecs.mvi` outranks this row on the 12 Burnout Legends DS movies
    # rather than being hidden behind it.
    ("riff", "RIFF container (WAV / AVI / ATRAC3)", "audio", b"RIFF", 0,
     (".wav", ".avi", ".at3", ".mus", ".mvi", ".dls", ".csp", ".rmi"),
     (".wav", ".avi"), 12),
    ("xwb", "XACT wave bank (XWB)", "audio", b"WBND", 0, (".xwb",), ()),
    ("xwb-be", "XACT wave bank (XWB, big-endian)", "audio", b"DNBW", 0,
     (".xwb", ".hwb"), ()),
    ("asf", "ASF / WMV / WMA stream", "video",
     b"\x30\x26\xb2\x75", 0, (".xmv", ".wmv", ".wma", ".asf"), (".wma",)),
    ("iec61937", "Dolby Digital (AC-3) in IEC 61937 bursts", "audio",
     b"\x72\xf8\x1f\x4e", 0, (".ac3",), ()),
    ("ac3-raw", "Dolby Digital (AC-3) elementary stream", "audio",
     b"\x0b\x77", 0, (".ac3",), ()),
    ("ogg", "Ogg stream", "audio", b"OggS", 0, (".ogg",), (".ogg",)),
    ("png", "PNG image", "image", b"\x89PNG\r\n\x1a\n", 0, (".png",),
     (".png",)),
    ("dds", "DirectDraw surface", "image", b"DDS ", 0, (".dds",), (".dds",)),
    ("bmp", "Windows bitmap", "image", b"BM", 0, (".bmp",), ()),
    # -- Criterion / Burnout, named by their own banners ---------------------
    # None of these is `definitive`: every one of these formats has revisions
    # whose banner differs, and `.bgd` is the proof — its three known banners
    # (`B2 Start Info version 3`, `B2Starts2`, and Generation 2's leading
    # version word) mean a `B2 ` test refutes 422 perfectly good files.
    ("bcd", "Replay camera data (B2RIDV/B2RTDV)", "camera", b"B2R", 0,
     (".bcd",), ()),
    # **8, because the banner is `SGDVER 7`** — eight ASCII bytes on 1,909 of
    # 1,909 corpus `.sgd`. This row tests four of them and `codecs.sgd` tests
    # six, so the codec is the same claim measured further.
    ("sgd", "Generation 0 track data (SGDV)", "gameplay", b"SGDV", 0,
     (".sgd",), (), 8),
    ("sid", "Generation 0 symbol table (Object)", "gameplay", b"Objec", 0,
     (".sid",), ()),
    ("bnk", "Criterion BNKl bank", "audio", b"BNKl", 0,
     (".hdt", ".ldt", ".sdt"), ()),
    ("arena", "Criterion arena block (Neko)", "gameplay", b"Neko", 0,
     (".arena",), ()),
    # **Renamed and reclassified 2026-09-03.** It read "Criterion Gnsu block",
    # subsystem `gameplay`, on the strength of the four magic bytes alone.
    # `Ginsu` is a namespace rather than a Criterion tag, and B4Extern.pdb names
    # its entire consumer -- `Ginsu::GinsuSynthData::{BindToData, DecodeBlock,
    # GetSamples(int,int,short*), FrequencyToSample, CycleToSample,
    # SampleToCycle, CyclePeriod}` and `CB4SoundEngineModelGinsu` -- so it is
    # engine-audio synthesis data, not gameplay. See `core.formats` for the
    # argument and for exactly what is still undecoded.
    ("gnsu", "Ginsu engine-audio synthesis", "audio", b"Gnsu", 0, (".gin",), ()),
    ("loch", "Criterion LOCH block", "gameplay", b"LOCH", 0, (".loc",), ()),
    ("fntm", "Criterion FntM font", "ui", b"FntM", 0, (".mfn",), ()),
    ("pack", "Criterion PACK archive", "container", b"PACK", 0, (".pak",), ()),
    ("big", "EA BIGF archive", "container", b"BIGF", 0, (".big",), ()),
    # **Not Criterion's, and its reader is on the same disc.** `QL01` was the
    # registry's "only genuinely undiscovered on-disc content"; it is EA
    # Tiburon's NFL Street 2 pack file, and the consumer is `STREET/DEMO.ELF`,
    # the second PS2 executable Burnout Revenge boots through
    # `cdrom0:\STREET\DEMO.ELF;1`. `definitive` because all 4 corpus files
    # carry it and no other extension does. See `core.formats` for the boot
    # path, the counts and the negatives.
    ("qkl", "NFL Street 2 pack file (QL01) -- foreign, EA Tiburon",
     "container", b"QL01", 0, (".qkl",), (".qkl",)),
    # -- Nintendo DS: one container under nine names -------------------------
    ("ds-container", "Nintendo DS asset container (0x87654321)", "ds",
     b"\x21\x43\x65\x87", 0,
     (".eff", ".4x4", ".ttx", ".bg", ".nbg", ".lst", ".mut", ".nob", ".nds"),
     ()),
    ("ds-chr", "Nintendo DS glyph container (0x12345678)", "ds",
     b"\x78\x56\x34\x12", 0, (".chr", ".map"), ()),
    ("sdat", "Nintendo DS sound archive (SDAT)", "audio", b"SDAT", 0,
     (".dsxe", ".sdat"), (".dsxe",)),
    # -- PlayStation ---------------------------------------------------------
    ("pbp", "PSP PBP package", "system", b"\x00PBP", 0, (".pbp",), (".pbp",)),
    ("psp-enc", "Encrypted PSP module (~PSP)", "system", b"~PSP", 0,
     (".prx", ".bin"), ()),
    ("sce-enc", "Encrypted Sony module (~SCE)", "system", b"~SCE", 0,
     (".prx", ".bin"), ()),
    ("sfo", "PlayStation system description (SFO)", "system", b"\x00PSF", 0,
     (".sfo",), (".sfo",)),
    ("ps2d", "PS2 save-directory descriptor (PS2D)", "system", b"PS2D", 0,
     (".sys", ".icn"), ()),
)


def _entropy(blob):
    """Shannon entropy in bits per byte over the sampled window."""
    if not blob:
        return 0.0
    counts = collections.Counter(blob)
    n = float(len(blob))
    return -sum((c / n) * math.log(c / n, 2) for c in counts.values())


def _renderware(blob, path):
    """A RenderWare binary stream, asked of the chunk walker that owns it.

    `.rws`, `.dff`, `.dic`, `.awd`, `.hwd`, `.lwd` and several more are all this
    one container. The test is the vendor field, which is what retired the
    false positive on the Nintendo DS container: `0x87654321` satisfies a naive
    "size reaches EOF and the version decodes" sniff and claims a vendor id
    (`0x876543`) that `RwPluginVendor` never allocates.
    """
    if len(blob) < 12:
        return None
    codec = None
    for c in _codec_registry():
        if c.name == "rwstream":
            codec = c
            break
    if codec is None or not codec.sniff(blob):
        return None
    typ, size, ver = _u32(blob, 0), _u32(blob, 4), _u32(blob, 8)
    checks = [
        Check("chunk header", True, "type 0x%08X, size %d" % (typ or 0,
                                                              size or 0)),
        Check("vendor field", True, "a vendor RwPluginVendor allocates"),
        Check("RenderWare version", True, "0x%08X" % (ver or 0)),
        Check("rwstream.sniff", True, "the codec that owns the container "
                                      "accepts these bytes"),
    ]
    # **The container is not the format.** `.rws`, `.dff`, `.dic`, `.awd`,
    # `.hwd`, `.lwd` are all RenderWare streams, so two things follow.
    #
    # First, the expected names are a **union**: `rwstream` declares only
    # `.rws` and `.dff`, so reporting `.dic` as a mismatch against
    # `rwstream.ext` accused 42 perfectly ordinary texture dictionaries. Ask
    # which codecs also claim *these bytes*.
    #
    # Second, **a more specific claimant wins.** A texture dictionary is a
    # RenderWare stream *and* a texture dictionary, and saying only the first
    # is like calling every `.psw` "a file". Running before `_codec_sniff`
    # meant the container answered for most `.dic` and `texdict` answered for
    # the few whose root chunk understates its size — so the census reported
    # `.dic` as **two content types**, a polymorphism that is an artifact of
    # probe order and not a property of the corpus.
    specific = []
    expects = set(codec.ext)
    for other in _codec_registry():
        if other is codec:
            continue
        try:
            if other.sniff(blob):
                expects.update(other.ext)
                specific.append(other)
        except Exception:                                    # noqa: BLE001
            continue
    if len(specific) == 1:
        inner = specific[0]
        return Identification(
            "%s (read by the %s codec)" % (_codec_label(inner, path),
                                           inner.name),
            "asset", inner.name, MAGIC,
            list(checks) + [Check("container", True,
                                  "a RenderWare binary stream"),
                            Check("sole claimant", True,
                                  "%s is the only codec claiming these bytes"
                                  % inner.name)],
            expects=sorted(expects))
    return Identification("RenderWare binary stream", "renderware",
                          "rwstream", MAGIC, checks, expects=sorted(expects))


def _codec_registry():
    try:
        from .. import codecs                                # noqa: F401
        from ..codecs import base as codec_base
        return codec_base.registry()
    except Exception:                                        # noqa: BLE001
        return ()


def _codec_magic(blob, path):
    """Any codec whose *declared magic* matches — content, never extension.

    `Codec.magic` is already a content signature and already lives on the
    codec. Reading it here is the `codec-claim` rule applied to identification:
    the codec says what its bytes look like, and this module does not keep a
    second copy of that.
    """
    for codec in _codec_registry():
        if codec.magic is None:
            continue
        if not codec.match_magic(blob):
            continue
        return _magic_identification(codec, path)
    return None


def _codec_sniff(blob, path):
    """A codec's structural content test — `Codec.sniff`, asked of every codec.

    Weaker than a magic and stronger than nothing, and it is the rung that
    identifies the formats with **no signature at all**: a Generation 0 vehicle
    opens with a live EE pointer, a `.psw` with a DMA tag, a `.bgd` with a
    banner whose first bytes vary by revision. `sniff()` is where each codec
    already encodes "these bytes are mine"; not asking it would have left 90
    `.ac3` vehicles reported as unidentified beside 36 that were named.

    **Selected by content, never by extension** — the file's own name is not
    passed in, so a codec cannot win here by owning the suffix. Where two
    codecs both sniff true the first registered wins and the tie is recorded,
    because a contested file is a fact worth reporting rather than a coin toss.
    """
    hits = []
    for codec in _codec_registry():
        if codec.name == "plaintext":
            # The viewer can open printable bytes as text under any name.
            # That says a property of the bytes, not which game format they
            # are. The structural text probe below keeps that distinction and
            # lets a catalogued extension corroborate it.
            continue
        if codec.magic is not None:
            continue                     # already tried, and stronger
        try:
            if codec.sniff(blob):
                hits.append(codec)
        except Exception:                                    # noqa: BLE001
            continue
    if not hits:
        return None
    codec = hits[0]
    checks = [Check("structural sniff", True,
                    "%s.sniff() accepts these bytes" % codec.name)]
    if len(hits) > 1:
        checks.append(Check("sole claimant", False,
                            CLAIMED_BY
                            + ", ".join(c.name for c in hits[1:])))
    else:
        checks.append(Check("sole claimant", True,
                            "no other codec claims these bytes"))
    return Identification(
        "%s (read by the %s codec)" % (_codec_label(codec, path), codec.name),
        "asset", codec.name, STRUCTURE, checks)


def _codec_label(codec, path=None):
    """What to call the content a codec claims.

    **The codec decides the format; the extension may still select the label
    within it.** `pcf` reads one layout — a `RaceCarHeader` over RenderWare --
    under six names, and those names encode the variant: `.pc1` is the player
    car at detail 1, `.ac3` the AI car at detail 3. Once the *bytes* have
    settled which codec owns the file, using its own suffix to pick between
    that codec's labels is not a naming assumption; it is reading a convention
    the codec itself declares.

    So: the file's own extension when this codec claims it, and the codec's
    first otherwise — the second case being a disguise, where the suffix
    describes something else entirely and must not be believed.

    **A codec with no strong extension names its own content.** `weak_ext` is
    deliberately not consulted here: `.dat` is eight families in this corpus, so
    a catalog label for it would be wrong for seven of them, and looking one
    up is the mistake `codecs.gen2streamed` was written to avoid. `Codec.title`
    is the codec saying what it reads, which is the same ownership rule
    `sdkaudit`'s `codec-claim` already applies in the other direction — only
    the codec may say which extensions it claims.

    **`codec.name` is the last resort and it is a defect when it shows.** It is
    an SDK identifier, so a user reading *"gen2streamed (read by the gen2streamed
    codec)"* has been shown our internals twice and told nothing. That is what
    this fallback produced for every Generation 2 track until `title` existed.
    """
    from . import formats
    ext = os.path.splitext(path or "")[1].lower()
    order = ((ext,) if ext in codec.ext else ()) + tuple(codec.ext)
    for e in order:
        f = formats.by_ext(e)
        if f is not None:
            return f.label
    return getattr(codec, "title", "") or codec.name


def _structural(blob, path):
    """Last resort: say something true about bytes nothing recognized.

    Never a format claim, so these never produce a mismatch — `Signature.ext`
    is empty for all of them. They exist because *"the SDK does not recognize
    this"* and *"this is 1.8 MB of incompressible data"* are different reports,
    and the second is what tells a reader a payload is encrypted or already
    compressed rather than merely unparsed.
    """
    window = blob[:WINDOW]
    if not window:
        return Identification("empty file", "empty", "structural", WEAK,
                              [Check("length", True, "0 bytes")])
    if not any(window):
        return Identification("all-zero bytes", "padding", "structural", WEAK,
                              [Check("every sampled byte is zero", True,
                                     "%d bytes sampled" % len(window))])
    printable = sum(1 for b in window if 32 <= b < 127 or b in (9, 10, 13))
    if printable == len(window):
        return Identification("plain text", "text", "structural", STRUCTURE,
                              [Check("every sampled byte is printable", True,
                                     "%d bytes sampled" % len(window))])
    h = _entropy(window)
    if h >= 7.98:
        return Identification(
            "high-entropy payload (compressed or encrypted)", "opaque",
            "structural", WEAK,
            [Check("Shannon entropy", True, "%.3f bits/byte over %d sampled "
                                            "bytes" % (h, len(window))),
             Check("no signature matched", True,
                   "no probe in core.identify claims these bytes")],
            note="entropy alone cannot tell compression from encryption")
    return None


# **The probe order lives in `identify()` and nowhere else.** A `_PROBES` tuple
# was declared here and never read; by the time it was noticed it had already
# gone stale, omitting `_wrapped_container` and `_codec_sniff` — the two probes
# added after it. A second statement of an order is a second statement that
# diverges, and this one diverged before it was ever used.


def _fixed_signatures():
    out = []
    for row in _FIXED:
        name, label, family, magic, offset, ext, definitive = row[:7]
        header = row[7] if len(row) > 7 else 0
        assert set(definitive) <= set(ext), name   # definitive is a subset
        out.append(Signature(name, label, family, _fixed(magic, offset),
                             ext=ext, definitive=definitive, strength=MAGIC,
                             magic=magic, offset=offset, header=header))
    return tuple(out)


SIGNATURES = _fixed_signatures()


# ============================================================ precedence ====
def refines(codec, sig):
    """Is this codec's **declared magic** strictly stronger evidence than
    `sig`'s, about the same header?

    This is the whole of the precedence rule and it has one owner on purpose.
    `identify()` asks it and nothing else decides.

    Two conditions, and both are about *bytes*, never about which module the
    claimant lives in:

      1. **It must be a declared magic.** `codec.magic is None` — a
         structural sniff — can never outrank a signature, for the reason
         `testable()` already gives at length: a sniff's false negatives are a
         fact about the SDK, and letting one overrule a declared signature
         puts our heuristics above Criterion's bytes. Measured, this is what
         leaves 2,432 corpus files exactly where they were: 1,922 `.bcd` and
         508 `.sid`, whose codecs carry no magic at all, and 2 TrickStyle
         `.PAK` that `psw.sniff` claims and is wrong about.

      2. **Its magic must lie inside the signature's own header, and be more
         of it.** Deeper into the header, or longer at the same offset, or
         both. A claimant reading a *field* of a header another claimant only
         recognized is the same evidence measured further — not a rival
         reading — so it is strictly stronger and it wins.

    **Equal is not stronger, and that is the load-bearing half.** Four
    signatures state exactly the magic a codec of the same name states --
    `mpeg2-es`/`m2v`, `psmf`, `png`, `mpeg-ps`, together 3,363 corpus files.
    Those are the *same* evidence held by two claimants, so nothing here
    flips them, and 3,363 files keep the identification they have had all
    along. Flipping them would have been defensible on the grounds that a
    codec is the more capable claimant, and it would have been a change made
    on preference rather than on evidence — which is the thing this function
    exists to refuse.

    Measured over 68,353 corpus files, this returns True for exactly two
    populations: the 12 Burnout Legends DS `.mvi` (RIFF's form type at +8) and
    the 1,783 `.sgd` reached through the signature table (`SGDVER` inside
    `SGDVER 7`).
    """
    if getattr(codec, "magic", None) is None:
        return False
    lo, hi = sig.offset, sig.offset + sig.header
    start = codec.magic_offset
    end = start + len(codec.magic)
    if not (lo <= start and end <= hi):
        return False
    # Strictly more of the same header: further in, or further along.
    return start > sig.offset or end > sig.offset + len(sig.magic)


def _shown(magic):
    """A signature as a person reads it: `MOIK`, or `00 00 01 B3`."""
    return magic.decode("ascii") if magic.isascii() \
        and magic.decode("ascii").isprintable() else magic.hex(" ").upper()


def _magic_identification(codec, path):
    """The `Identification` a matched `Codec.magic` produces.

    Extracted so `_codec_magic` and the precedence hand-off in `identify()`
    cannot describe the same match two different ways — which is the defect
    class `sdkaudit` exists to catch, at the scale of one sentence.
    """
    return Identification(
        "%s (read by the %s codec)" % (_codec_label(codec, path), codec.name),
        "asset", codec.name, MAGIC,
        [Check("declared magic", True, "%s at +%d"
               % (_shown(codec.magic), codec.magic_offset)),
         Check("codec claims it", True, codec.name)])


def _refining_codec(blob, sig):
    """The codec whose declared magic refines `sig` and matches these bytes.

    First registered wins, exactly as `_codec_magic` does, so the two rungs
    resolve a tie the same way.
    """
    for codec in _codec_registry():
        if not refines(codec, sig):
            continue
        try:
            if codec.match_magic(blob):
                return codec
        except Exception:                                    # noqa: BLE001
            continue
    return None


def signature_for(name):
    for sig in SIGNATURES:
        if sig.name == name:
            return sig
    return None


# ================================================================== the API ==
def identify(path=None, blob=b""):
    """`Identification` for these bytes, or None. Never raises.

    **This is the only statement of the probe order.** Strongest question
    first:

      1. `_elf` · `_other_container` · `_wrapped_container` — executable
         containers, including one hidden behind a header. They lead because a
         disguised executable is the case this module was built for and because
         a container's header is the least ambiguous evidence available.
      2. `SIGNATURES` — fixed magics at fixed offsets. **A matched signature
         is not the last word**: before it answers, `refines()` is asked
         whether a codec's declared magic reads further into the *same*
         header, and if one does, that codec answers instead. See the
         *Precedence* section of this module's own docstring; the rule is
         `refines()` and nothing else decides.
      3. `_codec_magic` · `_renderware` — signatures the codecs already
         declare, asked of the codecs.
      4. `_codec_sniff` — a structural content test. Weaker, and it is the
         rung that finds the formats with no signature at all.
      5. `_structural` — empty · all-zero · text · high entropy. Last, and the
         only probes that may answer **without naming a format**.

    A caller that only wants to know *whether* something is an executable
    should ask `bin.container.identify` directly; this exists to give one
    answer for any file at all.
    """
    blob = blob or b""
    for probe in (_elf, _other_container, _wrapped_container):
        try:
            got = probe(blob, path)
        except Exception:                                    # noqa: BLE001
            continue
        if got is not None:
            return got
    for sig in SIGNATURES:
        try:
            if not sig.test(blob, path):
                continue
        except Exception:                                    # noqa: BLE001
            continue
        finer = _refining_codec(blob, sig)
        if finer is not None:
            got = _magic_identification(finer, path)
            got.checks = got.checks + (
                Check("outranks %s" % sig.name, True,
                      "%s at +%d reads inside %s's %d-byte header"
                      % (_shown(finer.magic), finer.magic_offset, sig.name,
                         sig.header)),)
            return got
        return Identification(
            sig.label, sig.family, sig.name, sig.strength,
            [Check("signature", True, "%s matched" % sig.name)])
    for probe in (_codec_magic, _renderware, _codec_sniff):
        try:
            got = probe(blob, path)
        except Exception:                                    # noqa: BLE001
            continue
        if got is not None:
            return got
    try:
        return _structural(blob, path)
    except Exception:                                        # noqa: BLE001
        return None


def signatures_tried(path=None, blob=b""):
    """`[(name, matched)]` for every signature test, in the order run.

    The list `Verdict.tested()` publishes, and the answer to *"why could you
    not identify this?"*. Every entry is a test that **actually ran** against
    these bytes — executable containers, the fixed signature table, and every
    `Codec.magic` — so a reader can see the shape of the SDK's ignorance
    rather than being told it has none.

    Structural sniffs are excluded on purpose. A sniff is a heuristic and its
    silence is a fact about the SDK, so listing it beside the signatures would
    invite reading "did not match" as "is not one" — the distinction §3.1 of
    `CONTENT_IDENTIFICATION.md` exists to keep.
    """
    blob = blob or b""
    out = []
    try:
        from ..bin import container
        for reader in container.READERS:
            try:
                hit = bool(reader.sniff(blob))
            except Exception:                                # noqa: BLE001
                hit = False
            out.append((reader.container, hit))
    except Exception:                                        # noqa: BLE001
        pass
    out.append(("wrapped executable",
                _wrapped_container(blob, path) is not None))
    for sig in SIGNATURES:
        try:
            out.append((sig.name, bool(sig.test(blob, path))))
        except Exception:                                    # noqa: BLE001
            out.append((sig.name, False))
    for codec in _codec_registry():
        if codec.magic is None:
            continue
        try:
            out.append((codec.name, bool(codec.match_magic(blob))))
        except Exception:                                    # noqa: BLE001
            out.append((codec.name, False))
    return tuple(out)


def purpose_of(detected):
    """What the **detected** format is for, from the SDK's own concept layers.

    `core.ecology` answers *"which engine concept does this format project?"*
    and `core.assetkind` answers *"what would a user call this?"*. Both are
    keyed by extension, so this asks them about the extensions the *detected*
    format owns — never about the extension the file happens to wear. That
    inversion is the whole content-first idea applied to purpose.

    Returns "" freely. A purpose nobody has modeled is not a purpose to
    invent, and *"the SDK does not model this"* is the sentence this project
    requires over *"this has none"*.
    """
    if detected is None:
        return ""
    # **Only a codec's identification may reach the concept layers.** A codec
    # *is* the SDK's model of a format, so what `core.ecology` says about the
    # extensions it owns is a statement about that format. A fixed signature is
    # a magic number and nothing more: asking ecology about `.ac3` because the
    # Dolby preamble matched returned *"Vehicle geometry"*, because the other
    # format under that name is the one the concept layer models. A probe that
    # measures a purpose from the bytes sets `Identification.purpose` and is
    # returned before this function is reached; one that does not says nothing,
    # which is the honest answer and not a gap to fill.
    if signature_for(detected.probe) is not None:
        return ""
    try:
        from . import ecology as ecology_mod
    except Exception:                                        # noqa: BLE001
        ecology_mod = None
    # **A codec with no extension of its own names its concept directly.**
    # `Codec.concept` is an id, resolved here, so ecology remains the sole owner
    # of what that concept is called and what stage it belongs to. Asked first
    # because it is the more specific claim: the codec read these bytes, where
    # the extension merely contains them.
    named = _detected_concept(detected)
    if named and ecology_mod is not None:
        for c in ecology_mod.concepts():
            if c.id != named:
                continue
            for p in c.projections:
                role = getattr(p, "role", "")
                return "%s%s" % (c.label, " (%s)" % role if role else "")
            return c.label
    exts = _detected_extensions(detected)
    if not exts:
        return ""
    if ecology_mod is not None:
        for ext in exts:
            try:
                got = ecology_mod.for_format(ext)
            except Exception:                                # noqa: BLE001
                got = []
            if got:
                concept, projection = got[0]
                role = getattr(projection, "role", "")
                return ("%s%s" % (concept.label, " (%s)" % role if role
                                  else ""))
    try:
        from . import assetkind as kind_mod
        for ext in exts:
            kinds = kind_mod.for_format(ext)
            if kinds:
                return kinds[0].label
    except Exception:                                        # noqa: BLE001
        pass
    return ""


def _detected_concept(detected):
    """The `core.ecology` concept id the detecting codec declares, or "".

    Only a codec answers here. A signature is a magic number and knows nothing
    about intent — the same reason `purpose_of` refuses to ask ecology about a
    fixed-signature match at all.
    """
    for codec in _codec_registry():
        if codec.name == detected.probe:
            return getattr(codec, "concept", "") or ""
    return ""


def _detected_extensions(detected):
    """The extensions the *detected* format is known by, strongest source first."""
    sig = signature_for(detected.probe)
    if sig is not None and sig.ext:
        return sig.ext
    for codec in _codec_registry():
        if codec.name == detected.probe:
            return tuple(codec.ext)
    return ()


def declaration(path):
    """`Declaration` — what the *name* claims, or None.

    Delegates entirely to `core.formats.describe`, which is the owner of every
    name-keyed answer and already reports which rung answered. Nothing about
    the bytes reaches this function, deliberately: the whole point of the
    verdict is that the two halves were computed independently.
    """
    if not path:
        return None
    from . import formats
    got = formats.describe(path)
    if got is None:
        return None
    label, subsystem, note, how = got
    return Declaration(label, subsystem, how, note)


# ----------------------------------------------------------------- platform
#: What a probe answers when it read the bytes and its own oracles contradict
#: each other. **Not a platform**, and deliberately distinct from `""` so a
#: caller can tell *"asked, and the reads do not agree"* from *"never asked"*.
#: Spelled the same as `codecs.bgvmodel.PLATFORM_UNKNOWN`, which is the only
#: probe that can currently return it.
PLATFORM_UNRESOLVED = "unknown"


def _platform_bgv(blob, path):
    from ..codecs import bgvmodel
    got = bgvmodel.platform_of_blob(blob)
    return "" if got is None else got.platform


def _platform_sgd(blob, path):
    from ..codecs import sgd
    return sgd.platform_of_blob(blob)


def _platform_tra(blob, path):
    from ..codecs import tra
    return tra.platform_of_blob(blob)


def _platform_texdict(blob, path):
    from ..codecs import rwtexture, texdict
    return rwtexture.platform_of_stream(
        texdict.TexDictionaryCodec().parse(blob).stream)


def _platform_executable(blob, path):
    """XBE -> Xbox, DOL -> GameCube, XEX -> Xbox 360, from the container.

    `core.witness` owns that mapping -- it is the one the build panel already
    shows -- and it answers in its own words (`gamecube`), so the result is
    normalized through `core.identity.PLATFORM_WORDS`, which is the table that
    turns a word into this project's short code.
    """
    from ..bin import container
    from . import identity as identity_mod
    from . import witness
    reader = container.identify(blob)
    if reader is None:
        return ""
    got = witness.platform_of(reader)
    return identity_mod.PLATFORM_WORDS.get(got, got)


#: Which reader owns *"which platform wrote these bytes?"*, and the entry point
#: that answers it. **Every row is a call into the module that already owns the
#: format**, the same delegation rule `_codec_magic` follows: this module owns
#: which question to ask and owns no format knowledge of its own.
#:
#: `elf` is deliberately absent. PS2 and PSP both ship ELF and the container
#: does not separate them -- `core.witness._platform_of` says exactly that in
#: its own docstring -- so the honest answer is no answer, and the value this
#: project would otherwise reach for, `ps2`, is the one the corpus would most
#: often make wrong.
#:
#: A disc image is absent too, and for a different reason: `bin.discimage`
#: establishes a platform by walking the image's directory
#: (`discimage.platform_of` is its entry point), which is not a read that an
#: identification may make -- a verdict is taken on a window.
PLATFORM_PROBES = {
    "bgv": _platform_bgv,
    "sgd": _platform_sgd,
    "tra": _platform_tra,
    "texdict": _platform_texdict,
    "xbe": _platform_executable,
    "xex": _platform_executable,
    "dol": _platform_executable,
}


def _reader_name(path, blob):
    """Which codec `codecs.base.identify` would select for these bytes, or ""."""
    try:
        from .. import codecs                                # noqa: F401
        from ..codecs import base as codec_base
        got = codec_base.identify(path, blob)
    except Exception:                                        # noqa: BLE001
        return ""
    return got.name if got is not None else ""


def platform_from_content(path=None, blob=b"", detected=None):
    """`(platform, witness)` read from the bytes, or `("", "")`.

    The witness is `"content"` whenever there is an answer, because every row
    of `PLATFORM_PROBES` reads the file.

    **The content probe is asked first, and the selected reader second.** A
    `.bgv` has no content test at all -- `bgv.VehicleContainerCodec.sniff`
    returns False after three attempts that each claimed files belonging to
    other formats -- so `detected` is None for every vehicle in the corpus and
    dispatching on it alone would answer for nothing this task was about. The
    fallback asks *which reader would open this file*, which the extension may
    have chosen; what it never does is let the extension answer. The probe
    parses, and a file wearing the wrong suffix fails that parse and gets `""`.

    So a name can pick the question and only bytes may give the answer, which
    is the same rule this module's first paragraph states about the label.
    """
    for name in (detected.probe if detected is not None else "",
                 _reader_name(path, blob)):
        probe = PLATFORM_PROBES.get(name)
        if probe is None:
            continue
        try:
            got = probe(blob, path)
        except Exception:                                    # noqa: BLE001
            # A probe that raises has not answered. It must not take the
            # identification down with it: this runs on every open.
            got = ""
        if got:
            return got, "content"
    return "", ""


def verdict(path=None, blob=b"", complete=True):
    """`Verdict` — the filename's claim, the bytes' answer, and their relation.

    This is the call the Explorer makes. It never merges the two: a mismatch is
    a *finding*, and a UI that shows one type field has nowhere to put it.

    `complete` says whether `blob` is the whole file. Pass False when handing in
    a header window and a disagreement will come back **provisional** rather
    than asserted — see `Verdict.mismatched`.
    """
    blob = blob or b""
    detected = identify(path, blob)
    declared = declaration(path)
    sig = None
    if detected is not None:
        sig = signature_for(detected.probe)
    agreement = _agreement(path, detected, declared, sig, blob)
    provisional = bool(not complete and agreement in DISAGREEMENTS)
    platform, witness = platform_from_content(path, blob, detected)
    return Verdict(path or "", detected, declared, agreement, sig,
                   complete=bool(complete), provisional=provisional,
                   blob=blob, platform=platform, platform_witness=witness)


def generic_extensions():
    """Extensions too generic for any absence to mean anything. **Derived.**

    `Codec.weak_ext` already exists to say *"this suffix is too generic to
    claim on its own"* — `.bin`, `.img`, `.dat`. Using the same suffix to
    **accuse** a file inverts the purpose of that declaration, so an extension
    any codec calls weak can never be refuted.

    Read from the codecs rather than written down here, because a second list
    of generic suffixes is a second list that goes stale. Caught by the first
    property test written against this module: 4 KB of zeroes called
    `padding.bin` was reported as a disguise, on the grounds that the only
    signature claiming `.bin` is ISO 9660's.
    """
    out = set()
    for codec in _codec_registry():
        out.update(e.lower() for e in codec.weak_ext)
    return out


def testable(ext):
    """`[(name, test)]` — every **declared signature** that claims this extension.

    The list a refutation needs, and it deliberately contains signatures only:
    a fixed magic from `_FIXED`, or a `Codec.magic`.

    **A structural sniff may identify and may not refute.** A sniff is a
    heuristic, so its *false negatives are a fact about the SDK, not about the
    file*, and letting one refute an extension puts our own gaps into a report
    about Criterion's naming. That is not hypothetical: `pcf.sniff` carries
    `len(blob) < AI_CAR_SIZE` — a floor measured when the corpus held 216
    vehicles and every one was at least 307,200 bytes — and the corpus now
    holds **540**, of which **351 are refused by `pcf.sniff` and read by
    `pcf.parse`**. Allowing sniffs to refute made the first run of this module
    report every Generation 0 AI car and every `GLOBAL.DIC` as a disguise.

    Empty means the extension has no signature at all, and a file under it can
    never be *refuted* — only unidentified, which is a far weaker statement and
    is the honest one.
    """
    ext = (ext or "").lower()
    if not ext:
        return ()
    out = []
    for codec in _codec_registry():
        if ext not in codec.ext:            # weak_ext never refutes — §3.3
            continue
        if codec.magic is None:
            # **A codec claims this extension and offers only a heuristic.**
            # Its silence cannot mean the file is a disguise, so the extension
            # is not refutable at all — not by this codec and not by anybody
            # else's signature either. This is what keeps 81 Generation 0
            # `.ac3` vehicles out of the disguise report while `pcf.sniff`
            # carries the size floor recorded as debt CD2, and 422 `.bgd`
            # files out of it because their banner has three known forms.
            return ()
        out.append((codec.name + ".magic",
                    lambda b, p, c=codec: c.match_magic(b)))
    for sig in SIGNATURES:
        if ext in sig.definitive:
            out.append((sig.name, sig.test))
    return tuple(out)


def refuted(path, blob):
    """Do the *declared signatures* belonging to this file's extension refuse it?

    **This is what makes a disguise visible.** Without it a `.m2v` that is not
    an MPEG-2 stream lands in `undetected` beside every ordinary file the SDK
    has not decoded, and the finding disappears into a bucket of thousands.
    With it the question becomes falsifiable: *the format this name promises
    has a signature, and these bytes do not carry it.*

    Returns `(is_refuted, [test names that ran])`. An empty test list is never
    a refutation — see `testable`.
    """
    ext = os.path.splitext(path or "")[1].lower()
    if ext in generic_extensions():
        return (False, ())
    tests = testable(ext)
    if not tests:
        return (False, ())
    ran = []
    for name, test in tests:
        ran.append(name)
        try:
            if test(blob, path):
                return (False, tuple(ran))
        except Exception:                                    # noqa: BLE001
            continue
    return (True, tuple(ran))


#: Families that describe **bytes**, not a format. They may be reported and may
#: never produce an agreement: *"this is 1.8 MB of incompressible data"* is a
#: true and useful sentence, and reading it as *"the extension was right"* would
#: book the SDK's ignorance as coverage. `text` is deliberately **not** here --
#: printability really is what `.txt`, `.inf` and `.cfg` are.
_NOT_A_FORMAT = ("empty", "padding", "opaque")


def _agreement(path, detected, declared, sig, blob=b""):
    """Which of the six states this file is in.

    **The refutation is asked even when something *was* identified**, because
    the two questions are independent: *"do these bytes carry the signature this
    name promises?"* and *"does anything else claim them?"*. Sixteen bytes of
    ASCII in a `.m2v` are identified — as plain text — and are still a file
    whose name promises an MPEG sequence header it does not have. An earlier
    draft only asked when nothing had been identified, and that case came back
    `agrees`.
    """
    is_refuted, _ran = refuted(path, blob)
    weak = detected is not None and detected.family in _NOT_A_FORMAT
    if detected is not None and not weak:
        names_it = _names_it(path, detected, sig)
        if names_it is False:
            return MISMATCH             # we know what it is, and it is not this
        if names_it is True:
            return AGREES
        # The identification makes no claim about naming (`plain text`, a
        # RenderWare stream whose codec set is open). The name's own signature
        # still gets to speak.
        if is_refuted:
            return REFUTED
        return AGREES if declared is not None else UNDECLARED
    if is_refuted:
        return REFUTED
    # A property of bytes may not accuse a name **and may not endorse one
    # either**. Both halves matter: booking "1.8 MB of incompressible data" as
    # `agrees` would count the SDK's ignorance as coverage, which is the same
    # error as quoting a span-ledger percentage as a readiness score.
    return UNDETECTED if declared is not None else UNKNOWN


#: Extensions consistent with an executable, beyond the serial convention.
#: Measured from the corpus: ELF appears as `.elf`, `.irx`, `.prx`, `.bin` and
#: `.old`; XBE as `.xbe`; DOL as `.dol`; PE as `.exe`, `.dll`, `.drv`, `.vxd`,
#: `.uc`, `.ocx`, `.sys`; XEX as `.xex`.
_EXECUTABLE_EXT = {
    "elf": (".elf", ".irx", ".prx", ".bin", ".old", ".rel", ".o", ".ko",
            ".self", ".bl", ".mod"),
    "xbe": (".xbe",),
    "xex": (".xex",),
    "dol": (".dol", ".bin"),
    "pe": (".exe", ".dll", ".drv", ".vxd", ".ocx", ".sys", ".uc", ".cpl",
           ".scr", ".pe"),
}


def _names_it(path, detected, sig):
    """Does the file's *name* fit the content? True / False / None (no claim)."""
    base = os.path.basename(path or "")
    if not base:
        return None
    ext = os.path.splitext(base)[1].lower()
    if detected.expects is not None:
        return ext in detected.expects if detected.expects else None
    if detected.family == "executable":
        if _is_serial_name(base):
            return True
        allowed = _EXECUTABLE_EXT.get(detected.probe)
        if allowed is None:
            return None
        return ext in allowed
    if sig is not None and sig.ext:
        return ext in sig.ext
    if detected.probe in ("rwstream",) or detected.family == "asset":
        # A codec's own extension set is the claim, and the codec owns it.
        for codec in _codec_registry():
            if codec.name == detected.probe:
                exts = tuple(codec.ext) + tuple(codec.weak_ext)
                return ext in exts if exts else None
        return None
    return None


# ------------------------------------------------------------------ sweep ---
def sweep(paths, read=None, full=None):
    """`[Verdict]` for many files. **Two passes, and the second is the point.**

    Pass one reads a header window from each file, which is what makes a
    72 GB corpus surveyable at all. Pass two re-reads *only* the files whose
    window reading disagreed with their name, in full, and re-asks — so every
    disagreement in the output was decided against the whole file and every
    file that agreed cost 64 KB.

    Used by `tools.contentaudit`. Takes its readers so a caller holding bytes
    already — inside a disc image, inside a zip — does not have to put them
    on disk first, the same reason `core.openable.read` exists.
    """
    def _window(p):
        try:
            with open(p, "rb") as fh:
                return fh.read(WINDOW)
        except OSError:
            return b""

    def _whole(p):
        try:
            with open(p, "rb") as fh:
                return fh.read()
        except OSError:
            return b""

    read = read or _window
    full = full or _whole
    out = []
    for path in paths:
        v = verdict(path, read(path), complete=False)
        if v.provisional:
            v = verdict(path, full(path), complete=True)
        out.append(v)
    return out

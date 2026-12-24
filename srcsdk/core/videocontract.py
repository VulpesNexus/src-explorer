"""
srcsdk.core.videocontract — six questions, not one, and they are independent.

    python -m srcsdk.tools.videodump --capabilities

**"Can the SDK do video?" was one word covering six different answers**, and
the word chosen was whichever of them the speaker happened to mean. This module
is the vocabulary that stops that, and it exists as its own owner because
`core.videostream` is deliberately read-side: a `Stream` is a range list into a
file that already exists, and nothing in it may learn to write.

The six verbs
-------------
    read        can the SDK understand the container?
    extract     can it reproduce an elementary stream byte for byte?
    remux       can it place known elementary streams into a valid,
                playable container?
    author      can it create a new valid container from newly supplied
                streams?
    encode      can it generate the proprietary codec's elementary stream
                itself?
    reproduce   can it recreate the original container byte for byte?

They are **independent**, and the shape that makes the distinction worth having
is a format that answers

    read yes . extract yes . remux yes . author yes . encode NO . reproduce NO

which is a coherent and useful position: a modder supplies an already-encoded
stream and the SDK boxes it. Collapsing those six into "supported" is how a
container that needs only a muxer gets filed beside one that needs a codec.

Why not `model.ladder`
----------------------
`model.ladder` grades **a codec against a file** — `SUBSTITUTING` means it can
re-emit this file with edits applied — and that is the right question for a
format whose records the SDK models. A video container's payload is a
proprietary bitstream nothing here decodes, so "can you re-emit the file?" and
"can you build a new one around somebody else's stream?" have different answers
and a rung cannot carry both. These verbs decompose the same territory for one
media domain; they do not replace the ladder and no rung name appears here.

What an answer stands on
------------------------
The same evidence vocabulary the feasibility study uses, so a cell in a
document and a cell here cannot mean different things:

    PROVEN         demonstrated by running it over the corpus
    MEASURED       established from the bytes, not yet exercised end to end
    DERIVED        follows from measured facts; nobody has run it
    NOT ATTEMPTED  nobody has looked — **not** a refusal
    REFUSED        measured and found impossible, with the measurement stated
    UNKNOWN        looked at and genuinely insufficient evidence

`NOT ATTEMPTED` and `REFUSED` are the pair this module exists for. The
disposition vocabulary in `core.videostream` cannot tell them apart — a row
reading `NEEDS_CODEC_WORK` may be either — and a register that cannot express
"nobody has looked" stops asking. See
`Reversing/Documentation/VIDEO_AUTHORING_FEASIBILITY.md`.

Stdlib-only. Declares nothing a codec can answer for itself.
"""
import collections

#: verb → the question it answers, in the order a pipeline meets them.
VERBS = collections.OrderedDict((
    ("read", "Can the SDK understand the container?"),
    ("extract", "Can the SDK reproduce an elementary stream byte for byte?"),
    ("remux", "Can the SDK place known elementary streams into a valid, "
              "playable container?"),
    ("author", "Can the SDK create a new valid container from newly supplied "
               "streams?"),
    ("encode", "Can the SDK generate the proprietary codec's elementary "
               "stream itself?"),
    ("reproduce", "Can the SDK recreate the original container byte for "
                  "byte?"),
))

PROVEN = "PROVEN"
MEASURED = "MEASURED"
DERIVED = "DERIVED"
NOT_ATTEMPTED = "NOT ATTEMPTED"
REFUSED = "REFUSED"
UNSETTLED = "UNKNOWN"
#: Strongest first. `NOT ATTEMPTED` sits beside `UNKNOWN` and is not the same:
#: one is a statement about our effort, the other about the evidence.
STANDS = (PROVEN, MEASURED, DERIVED, NOT_ATTEMPTED, REFUSED, UNSETTLED)

#: A stand that licenses a "yes". `DERIVED` does not — it means the argument
#: is sound and nothing has run.
AFFIRMATIVE = (PROVEN, MEASURED)


class ContractError(Exception):
    """A capability was declared with a verb or a stand nothing knows."""


Answer = collections.namedtuple("Answer", "verb stand note scope")
Answer.__new__.__defaults__ = ("",)


def answer(verb, stand, note, scope=""):
    """One cell, checked. `note` is required, including for a refusal.

    **A cell with no sentence is not an answer.** `REFUSED` without the
    measurement behind it is indistinguishable from `NOT ATTEMPTED` written
    confidently, which is the failure this whole vocabulary exists to prevent.

    `scope` narrows a **yes**, in the few words a table can carry
    ------------------------------------------------------------
    Added 2026-08-19 by the closure audit, for one measured reading failure.
    `XMV remux` stood at PROVEN, and its note opened *"for one stream, at one
    duration, into the container it came from"* — true, complete, and
    invisible in `format_table()`, which prints the stand alone. A reader
    scanning the matrix met `remux PROVEN` under the column headed *"can the
    SDK place known elementary streams into a valid, playable container?"* and
    would have been wrong in the flattering direction about a capability the
    note describes exactly.

    So a restriction that changes what the word means now travels **with the
    word** and not only behind it, and the table marks the cell. Allowed on a
    `PROVEN` or `MEASURED` cell only: those are the two stands that license a
    yes, and a stand that already says nobody ran it cannot over-claim by
    being read quickly.
    """
    if verb not in VERBS:
        raise ContractError("unknown video capability verb %r; the six are %s"
                            % (verb, ", ".join(VERBS)))
    if stand not in STANDS:
        raise ContractError("unknown stand %r; the six are %s"
                            % (stand, ", ".join(STANDS)))
    if not note:
        raise ContractError(
            "the %s cell states %s and gives no reason. A stand with no "
            "sentence cannot be checked, and 'refused' with no measurement "
            "reads exactly like 'nobody looked'." % (verb, stand))
    if scope and stand not in AFFIRMATIVE:
        raise ContractError(
            "the %s cell states %s and declares a scope. A scope narrows a "
            "yes; %s is not one, and hanging a restriction on it says the "
            "answer is smaller than a no." % (verb, stand, stand))
    return Answer(verb, stand, note, scope)


class Contract(object):
    """What the SDK can do with one video-bearing format, verb by verb."""

    __slots__ = ("container", "extensions", "codec", "burnout", "answers")

    def __init__(self, container, extensions, codec, burnout, answers):
        self.container = container
        self.extensions = tuple(extensions)
        #: The codec that owns it, or `""` where no codec claims the format.
        self.codec = codec
        #: How many corpus files a Burnout title ships, or a sentence saying
        #: none does. **Measured before a writer is scoped, never after.**
        self.burnout = burnout
        missing = [v for v in VERBS if v not in answers]
        if missing:
            raise ContractError(
                "%s answers %d of the six verbs; %s unanswered. An omitted "
                "verb reads as a 'no' and is usually a 'nobody looked'."
                % (container, len(answers), ", ".join(missing)))
        self.answers = collections.OrderedDict(
            (v, answers[v]) for v in VERBS)

    def stand(self, verb):
        return self.answers[verb].stand

    def scope(self, verb):
        """What this cell's yes is restricted to, or `""` for an open one."""
        return self.answers[verb].scope

    def yes(self, verb):
        return self.stand(verb) in AFFIRMATIVE

    def unrestricted(self, verb):
        """A yes with nothing narrowing it. **Not the same as `yes`.**"""
        return self.yes(verb) and not self.scope(verb)

    def __repr__(self):
        return "Contract(%s, %s)" % (
            self.container, " ".join("%s=%s" % (v, a.stand)
                                     for v, a in self.answers.items()))


def _from_codec(codec):
    """The contract a codec declares, or one derived from its read contract.

    A codec that has not declared `video_capabilities()` answers the two read
    verbs from what its `video_contract()` already says and **NOT ATTEMPTED**
    for the rest — which is the honest default and the one that keeps the
    question open.
    """
    label, exts, disposition, _sentence, evidence = codec.video_contract()
    declared = getattr(codec, "video_capabilities", None)
    if declared is not None:
        rows, burnout = declared()
        return Contract(label, exts, codec.name, burnout, rows)
    from . import videostream
    read = MEASURED if disposition != videostream.UNKNOWN else NOT_ATTEMPTED
    got = MEASURED if disposition in (videostream.READY, videostream.LOSSLESS) \
        else NOT_ATTEMPTED
    rows = {
        "read": answer("read", read, evidence),
        "extract": answer("extract", got, evidence),
    }
    for verb in ("remux", "author", "encode", "reproduce"):
        rows[verb] = answer(
            verb, NOT_ATTEMPTED,
            "this codec declares a read contract and no capability contract, "
            "so nobody has answered this")
    return Contract(label, exts, codec.name, "not measured", rows)


#: Formats no codec claims. Declared here for the same reason
#: `videostream._DECLARED` exists: leaving a format out entirely reports a
#: blind spot as an empty set.
_DECLARED = ()


def declare(*contracts):
    """Register contracts for formats no codec claims. Idempotent by name."""
    global _DECLARED
    known = {c.container for c in _DECLARED}
    _DECLARED = _DECLARED + tuple(c for c in contracts
                                  if c.container not in known)
    return _DECLARED


def contracts():
    """`[Contract]` — every video-bearing format, derived where it can be.

    Codec-backed rows come from the registry, so a new video codec appears
    here by being written. The declared rows are the formats with no codec.
    """
    from . import videostream
    rows = [_from_codec(c) for c in videostream.video_codecs()]
    rows.extend(_DECLARED)
    rows.sort(key=lambda r: r.container)
    return rows


def format_table(rows=None):
    """The matrix, as text. One line per format, one column per verb.

    A cell marked `*` is a yes with a stated restriction, and the restriction
    is printed under the table rather than left in the note, where a reader
    scanning columns does not meet it.
    """
    rows = contracts() if rows is None else rows
    heads = ["format"] + [v for v in VERBS] + ["Burnout files"]
    widths = [max(len(h), *(len(_cell(r, h)) for r in rows)) if rows
              else len(h) for h in heads]
    out = ["  ".join(h.ljust(w) for h, w in zip(heads, widths)).rstrip()]
    out.append("  ".join("-" * w for w in widths))
    for row in rows:
        out.append("  ".join(_cell(row, h).ljust(w)
                             for h, w in zip(heads, widths)).rstrip())
    scoped = [(r, v) for r in rows for v in VERBS if r.scope(v)]
    if scoped:
        out.append("")
        out.append("* a yes, restricted to what follows -- read the cell as "
                   "this and no wider:")
        for row, verb in scoped:
            out.append("    %s / %s: %s"
                       % (row.container, verb, row.scope(verb)))
    return "\n".join(out)


def _cell(row, head):
    if head == "format":
        return row.container
    if head == "Burnout files":
        return str(row.burnout)
    return row.stand(head) + ("*" if row.scope(head) else "")


# ---- the formats no codec claims -------------------------------------------
#
# Declared for the same reason `videostream._DECLARED` exists: a format left
# out of the table entirely reports a blind spot as an empty set.

declare(
    Contract(
        "ASF / WMV (Xbox `.wma`, Xbox 360 `.xmv` and `.wma`)",
        (".xmv", ".wma", ".wmv", ".asf"), "", "846", {
            "read": answer(
                "read", NOT_ATTEMPTED,
                "**The SDK does not read ASF.** `codecs.base.identify()` "
                "returns None for every one of them, no codec claims the "
                ".asf/.wmv/.wma extensions, none appears in "
                "`videostream.video_codecs()`, and no ASF object is parsed "
                "anywhere. The cell said MEASURED until 2026-08-19 on the "
                "strength of a scratch script that read the header GUID "
                "once; what that established is a property of the files, "
                "recorded here as a note rather than as a capability: 846 "
                "corpus files open with GUID 75B22630-668E-11CF, declaring "
                "540 WMV3 video streams at 1280x720 and 846 audio streams -- "
                "442 WMA (tag 0x0161) stereo 44.1 kHz 16-bit and 404 WMA Pro "
                "(tag 0x0162) at 48 kHz 24-bit, 397 of them six-channel. "
                "**What those files are was audited on 2026-08-19** and is a "
                "note about the corpus, still not a capability: three "
                "populations, all of them game content and none a system "
                "leftover -- 540 Burnout Revenge Xbox 360 movies in OVID, "
                "246 EA Trax tracks in EATRAX, and 60 files on the Burnout 2 "
                "Xbox discs carrying Burnout 1's twelve-track soundtrack."),
            "extract": answer(
                "extract", NOT_ATTEMPTED,
                "**The SDK demultiplexes no elementary stream from an ASF.** "
                "It offers no ASF operation at all. That a whole-file copy "
                "preserves the bytes is true of every file on the machine "
                "and is a property of the filesystem, not of this SDK; "
                "stating it in this column made the operating system look "
                "like a capability."),
            "remux": answer(
                "remux", NOT_ATTEMPTED,
                "Standard tooling remuxes ASF. The SDK offers no muxer and "
                "no copy operation, and should grow neither: this is a "
                "documented, solved format with mature external tools."),
            "author": answer(
                "author", DERIVED,
                "The path is external, not ours: an encoder that emits WMV3 "
                "video and WMA or WMA Pro audio into a standard ASF -- "
                "Windows Media Encoder, the Windows Media Format SDK, or any "
                "tool built on them -- produces the shape these files "
                "declare. FFmpeg is the wrong tool here: it can mux ASF and "
                "its WMV encoders are WMV1/WMV2, not the WMV3 (VC-1 Simple/"
                "Main) these files carry. What has **not** been established "
                "is what the game's own player accepts -- resolution, bit "
                "rate, profile and whether an index is required -- so the "
                "recipe is derived from what the discs ship and has not been "
                "tested against a consumer."),
            "encode": answer(
                "encode", REFUSED,
                "**By this SDK: refused**, by the same rule as every other "
                "format. **Externally: encoders exist** -- Windows Media "
                "Encoder and the Windows Media Format SDK emit WMV3 and WMA/"
                "WMA Pro. FFmpeg is the wrong tool: its WMV encoders are "
                "WMV1/WMV2, not the WMV3 these files carry."),
            "reproduce": answer(
                "reproduce", NOT_ATTEMPTED,
                "The SDK does not model ASF's object tree, so it cannot "
                "reconstruct one. The export preserves the file exactly "
                "because it copies it, which is a different claim."),
        }),
    # **The 4XM row left this list on 2026-08-19, because `codecs.mvi` was
    # written.** It was declared here for the reason `_DECLARED` exists — a
    # format with no codec is otherwise a blind spot reported as an empty set
    # -- and the moment a codec declares `video_capabilities()` the same row
    # arrives from the registry instead. Leaving it would publish the format
    # twice with two owners, which is the defect this module's own
    # `contracts()` docstring warns about.
)

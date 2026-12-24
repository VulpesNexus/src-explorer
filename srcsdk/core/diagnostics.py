"""
srcsdk.core.diagnostics — turning failures into explanations.

Usability is an engineering requirement here, not a polish pass. A person who
drops a file into SRC Explorer and gets a Python traceback has learned
nothing except that the tool is broken. The same situation, described properly,
teaches them something about their asset — and tells them whether waiting for
the next release would help.

So every unexpected condition becomes a `Diagnosis` with four parts:

    title       the category, in the user's language
    what        what actually happened, in one or two sentences
    limitation  what the SDK cannot currently do about it
    unlocks     what would become possible once that support lands (optional)

plus `detail`, the technical text, kept because a bug report needs it — shown
in a secondary position rather than as the headline.

This module lives in `core` and not in the GUI on purpose: the CLI tools, a
future web front end and the test suite all need the same wording, and a message
a user can quote back is only useful if it is the same message everywhere.

Stdlib-only. Imports nothing from the codec or GUI layers, so anything may
raise through it.
"""
import dis
import os
import re

#: **"Unidentified content", not "Unsupported format".** Three words, three
#: corrections. *Unsupported* is a claim about the SDK's roadmap when the fact
#: is about a single file. *Format* is the word this project retired for
#: carrying four meanings at once (`CONTENT_IDENTIFICATION_MODEL.md` §2). And
#: the title used to appear over files the SDK identifies precisely and merely
#: cannot parse — which is `CODEC_NOT_IMPLEMENTED`, a different and much less
#: alarming state.
UNSUPPORTED_FORMAT = "Unidentified content"
CODEC_NOT_IMPLEMENTED = "Codec not yet implemented"
PARTIAL_DECODE = "Partial decode"
VALIDATION_FAILED = "Validation failed"
CORRUPT_ASSET = "Corrupt asset"
INCOMPLETE_ASSET = "Incomplete or damaged file"
EMPTY_FILE = "Empty file"
UNDOCUMENTED_VARIANT = "Undocumented format variant"
PLATFORM_UNSUPPORTED = "Platform not yet supported"
FILE_UNREADABLE = "File could not be read"
INTERNAL = "Unexpected internal error"
#: Deliberately about *uncertainty*, not about disagreement. A name and its
#: bytes disagreeing is the ordinary case for a polymorphic extension; what
#: warrants a banner is the SDK not being sure.
CONTENT_MISMATCH = "This file's identification is uncertain"

#: **The twelve titles, as a set.** Each is a closed vocabulary member and
#: consumers -- the Qt shell's `adapter.vocab` among them -- must map every
#: one, so the set has to be readable rather than reconstructed by reading
#: this file. Named 2026-09-06 for the vocabulary fence (register RC-K2): a
#: consumer that keys on a title it typed by hand cannot be told when a
#: thirteenth one appears.
TITLES = (UNSUPPORTED_FORMAT, CODEC_NOT_IMPLEMENTED, PARTIAL_DECODE,
          VALIDATION_FAILED, CORRUPT_ASSET, INCOMPLETE_ASSET, EMPTY_FILE,
          UNDOCUMENTED_VARIANT, PLATFORM_UNSUPPORTED, FILE_UNREADABLE,
          INTERNAL, CONTENT_MISMATCH)

#: The three severities a `Diagnosis` carries, which is the fallback a
#: consumer keys on when a title is not one of `TITLES`.
SEVERITIES = ("error", "warning", "info")

#: Appended wherever a user might otherwise go looking for the technical text.
#: The report itself lives in `core.devlog`, in full, including the traceback --
#: no exception class name, module path or parser internal appears in anything
#: this module produces.
#:
#: **The sentences here are read by people who play these games** (2026-12-23),
#: so they name SRC and not the SDK, a codec, or a pane by its old name, and
#: say what a person can do rather than what the project could.
SEE_LOG = "The full technical report is in the log, under Diagnostics."


class Diagnosis(object):
    """One explained condition. Never raised — returned, displayed, logged."""

    __slots__ = ("title", "what", "limitation", "unlocks", "detail", "severity")

    def __init__(self, title, what, limitation="", unlocks="", detail="",
                 severity="error"):
        self.title = title
        self.what = what
        self.limitation = limitation
        self.unlocks = unlocks
        self.detail = detail
        self.severity = severity        # error | warning | info

    def text(self, include_detail=True):
        """The whole thing as prose, for a dialog, a status line or a log."""
        parts = [self.what]
        if self.limitation:
            parts.append("What this means: " + self.limitation)
        if self.unlocks:
            parts.append("What would help: " + self.unlocks)
        if include_detail and self.detail:
            parts.append("Technical detail: " + self.detail)
        return "\n\n".join(parts)

    def as_dict(self):
        return {"title": self.title, "what": self.what,
                "limitation": self.limitation, "unlocks": self.unlocks,
                "detail": self.detail, "severity": self.severity}

    def __repr__(self):
        return "Diagnosis(%s)" % self.title

    def __str__(self):
        return "%s: %s" % (self.title, self.what)


def own_words(exc):
    """What SRC said when it refused something, or `""` for an error Python
    raised itself: *unpack requires a buffer of 4 bytes* and *list index out
    of range* say nothing to a person, and neither do quoted bytes. The log
    has all of them in full.

    Python's own errors are told by where they came from: no `raise` of SRC's
    stands at the end of their traceback.
    """
    message = str(exc)
    at = exc.__traceback__
    if _QUOTED_BYTES.search(message):
        return ""
    if at is None:                              # made and never raised
        return message
    while at.tb_next is not None:
        at = at.tb_next
    ours = at.tb_frame.f_globals.get("__name__", "").partition(".")[0] in (
        "srcsdk", "srcexplorer", "__main__")
    raised = at.tb_frame.f_code.co_code[at.tb_lasti] == \
        dis.opmap["RAISE_VARARGS"]
    return message if ours and raised else ""


_QUOTED_BYTES = re.compile(r"\bb(?:'|\")|\\x[0-9a-f]{2}")


# ------------------------------------------------------------- constructors --
def unreadable(path, exc):
    name = os.path.basename(path) or path
    host = path.split("!", 1)[0]
    if host != path and str(exc).startswith("no member "):
        return Diagnosis(
            FILE_UNREADABLE, "%s is not in %s." % (name,
                                                   os.path.basename(host)),
            limitation="The address may belong to another copy of the game.",
            detail="%s %s" % (exc, SEE_LOG))
    # SRC's own refusal names what is wrong: the block of a compressed disc
    # image that is missing, where Windows had read every byte it was asked for.
    ours = own_words(exc) if isinstance(exc, OSError) \
        and exc.errno is None else ""
    reason = ours if ours \
        else "the file no longer exists" if isinstance(exc, FileNotFoundError) \
        else "another program is holding it open, or it is not readable" \
        if isinstance(exc, PermissionError) \
        else "the operating system refused the read"
    return Diagnosis(
        FILE_UNREADABLE,
        "%s could not be opened because %s." % (name, reason),
        limitation="SRC can show nothing of it until it can be read.",
        detail="%s %s" % (exc, SEE_LOG))


#: What each kind of uncertainty means, and what a person can do about it.
#: Keyed by `core.identify`'s concern kinds, so a new kind that arrives without
#: a sentence here still shows — with its own detail and no invented advice.
_UNCERTAINTY = {
    "unidentified": (
        "SRC can't tell what this file holds.",
        "You can still look at its bytes and save it as it is."),
    "unattested": (
        "SRC has not met this kind of content under this name before.",
        "That is rare in these games, so check it before you rely on what "
        "SRC shows of it."),
    "contested": (
        "This file looks like more than one kind of file.",
        "SRC shows it as the likeliest one, which may be wrong."),
    "truncated": (
        "SRC looked at only part of this file to tell what it is.",
        "The answer can change once the whole file is read."),
    "contradicted": (
        "The contents of this file are not what its name says.",
        "It is something else, and SRC can't tell what yet."),
}


def content_uncertain(verdict, concerns=None):
    """A file about which something is **genuinely** uncertain.

    Takes a `core.identify.Verdict` and renders `verdict.concerns()`.

    > **This replaced `content_mismatch`, and the replacement is the point.**
    > The first content-first Explorer warned whenever a name and its bytes
    > disagreed — which fired on every Generation 0 vehicle under `.ac3` and
    > every disguised `.m2v`, files the SDK identifies perfectly well and whose
    > extensions are *measured* to carry more than one format. A banner on the
    > ordinary case is a banner users learn to dismiss, and it is then
    > unavailable for the case that matters. **Polymorphism is a property of
    > the corpus, not a defect in a file.**

    `severity` is **warning**, not error: an uncertain file is still shown, and
    refusing to show it would repeat the "snap-back" defect this module exists
    to prevent.
    """
    # `concerns` lets a caller render a **subset** — the Explorer drops
    # `unidentified` when the note beside this one already says it in full.
    concerns = verdict.concerns() if concerns is None else list(concerns)
    what = " ".join(_UNCERTAINTY.get(c.kind, ("", ""))[0] or
                    "%s: %s" % (c.kind, c.detail) for c in concerns)
    limitation = " ".join(_UNCERTAINTY.get(c.kind, ("", ""))[1]
                          for c in concerns if c.kind in _UNCERTAINTY)
    detail = "; ".join("%s -- %s" % (c.kind, c.detail) for c in concerns)
    detected = verdict.detected
    if detected is not None and detected.attempted:
        detail += ". %d of %d content checks passed: %s" % (
            detected.passed, detected.attempted,
            "; ".join(detected.reasons()) or "none")
    return Diagnosis(
        CONTENT_MISMATCH,
        what or "SRC is not sure what this file is.",
        limitation=limitation,
        unlocks="",
        detail=detail,
        severity="warning")


def unrecognised(path, size=0, tested=(), verdict=None):
    """No reader claimed this file — and **why**, not merely that.

    `tested` is `core.identify.signatures_tried()`: every signature that
    actually ran against these bytes. Naming them turns a dead end into a
    report. *"Unknown format"* is indistinguishable from *"this file is
    broken"*; *"38 signatures were tried — ELF, XBE, RenderWare, MPEG-2, PNG,
    PBP and 32 more — and none matched"* says clearly that the gap is the
    SDK's, which is both true and actionable.

    The old sentence also asserted the extension *"is not a known Burnout 2
    extension"*, which was a claim about the name made by a function that had
    just failed to read the bytes — and false for the 12 `.icn` files that are
    PNGs, whose extension the project documents perfectly well.
    """
    ext = os.path.splitext(path)[1].lower() or "(no extension)"
    names = [n for n, hit in tested if not hit]
    if names:
        shown = ", ".join(names[:8])
        rest = (" and %d more" % (len(names) - 8)) if len(names) > 8 else ""
        why = ("It is none of the %d kinds of file SRC looked for: %s%s."
               % (len(names), shown, rest))
    else:
        why = ("SRC compared it with nothing, which is a fault in SRC and "
               "not in the file.")
    # **Say what *is* known before saying what is not.** A structural probe may
    # have measured a real property — that the file is plain text, or 1.8 MB
    # of incompressible data — and that is worth stating even though it is not
    # a format. Withholding it makes the SDK look blinder than it is.
    known = ""
    detected = getattr(verdict, "detected", None) if verdict else None
    if detected is not None:
        known = " What it looks like: %s." % detected.label
    return Diagnosis(
        UNSUPPORTED_FORMAT,
        "SRC can't tell what %s holds (%s bytes, named %s).%s %s"
        % (os.path.basename(path), "{:,}".format(size), ext, known, why),
        limitation="You can look at its bytes and save it as it is, and "
                   "nothing else.",
        unlocks="If you know what this file is, please send a report.",
        severity="warning")


def generic_text(path):
    """Readable lines whose game-specific format is still unidentified."""
    return Diagnosis(
        UNSUPPORTED_FORMAT,
        "%s is plain text. SRC shows its lines but does not know what the "
        "game uses them for."
        % os.path.basename(path),
        limitation="The text can be read, searched, and saved as it is.",
        severity="warning")


def no_reader(verdict, size=0):
    """The content **is** identified and no codec reads it.

    A third state, between *"we know what this is and can open it"* and *"we
    have no idea"*, and the Explorer had no way to say it. Most of the corpus
    sits here: the SDK can name far more formats than it can parse, and a user
    told *"unrecognised"* about a file the SDK has just described in eleven
    checks correctly concludes the tool is confused.
    """
    d = verdict.describe()
    return Diagnosis(
        CODEC_NOT_IMPLEMENTED,
        "%s is %s (%s bytes). SRC knows what it is but can't read it yet."
        % (os.path.basename(verdict.path), d.content, "{:,}".format(size)),
        limitation="You can look at its bytes and save it as it is.",
        detail="; ".join(verdict.detected.reasons())
               if verdict.detected is not None else "",
        severity="info")


def not_implemented(what, unlocks=""):
    return Diagnosis(
        CODEC_NOT_IMPLEMENTED,
        "SRC recognizes %s but can't read it yet." % what,
        limitation="Only the parts SRC understands are shown; the rest is "
                   "there as bytes.",
        unlocks=unlocks, severity="warning")


def partial(what, reason, unlocks=""):
    return Diagnosis(
        PARTIAL_DECODE,
        "SRC could read only part of %s." % what,
        limitation=reason,
        unlocks=unlocks, severity="warning")


def track_gap(sentence):
    """A track whose own files are missing, damaged, or another track's.

    The file that was opened is fine and is shown. `sentence` says what is not,
    and the remedy is to put the right file back, so nothing here promises a
    later release.
    """
    return Diagnosis(PARTIAL_DECODE, sentence, severity="warning")


def corrupt(path, exc, codec_name="", label=""):
    return Diagnosis(
        CORRUPT_ASSET,
        "%s looks like %s, but its contents do not follow that format."
        % (os.path.basename(path), label or codec_name or "a known format"),
        limitation="Usually the file was cut short or damaged when it was "
                   "copied, or it comes from a build SRC does not know.",
        unlocks="Copy the file from its source again. If it still does not "
                "open, please send a report.",
        detail=("%s %s" % (own_words(exc), SEE_LOG)).strip())


def empty(path):
    """A file of zero bytes. Not damage: a disc can name a file and give it
    nothing (Burnout Dominator PSP's ``ABG.at3``)."""
    return Diagnosis(
        EMPTY_FILE,
        "%s is empty: it has a name and nothing in it."
        % (os.path.basename(path) or path),
        limitation="Some files on these discs are empty as sold. If you "
                   "copied this one yourself, copy it again.",
        severity="info")


def incomplete(path, exc, codec_name=""):
    """The file ends before its own declared structure does.

    **Not `rejected` and not `corrupt`.** `rejected` says *the SDK has not
    recorded this layout*, which sends a modder to document a format; for a
    half-copied download that is a wild goose chase, and it is what a `.bgv`
    truncated to 512 bytes used to say. `corrupt` is closer but blames the
    *contents* for not following the format, when the contents are fine and
    there are simply fewer of them than the file itself promised.

    The action this one implies is the one that actually helps: get the file
    again. So the sentence names the cause a modder can act on — an
    interrupted copy, a part-downloaded archive, a bad extraction — and the
    developer-facing arithmetic (what was expected, what was there) rides in
    `detail`, where the Developer Log and a support bundle pick it up.
    """
    name = os.path.basename(path) or path
    code = getattr(exc, "code", "") or ""
    if getattr(exc, "stated", 0):
        # A warning: the file still opens, on the bytes it has.
        return Diagnosis(
            INCOMPLETE_ASSET,
            "%s is cut short. By its own header it is %s bytes long, and it "
            "holds %s." % (name, format(exc.stated, ","),
                           format(exc.held, ",")),
            limitation="What it holds can be looked at and saved as it is.",
            unlocks="Copying it from the disc again helps if the copy was "
                    "interrupted. Some discs hold it cut.",
            detail=str(exc), severity="warning")
    return Diagnosis(
        INCOMPLETE_ASSET,
        "%s is incomplete. SRC expected more data than the file contains."
        % name,
        limitation="The file was probably cut short when it was copied or "
                   "extracted. SRC guesses nothing from the missing part; "
                   "the bytes that are there can still be looked at.",
        unlocks="Copy or extract the file from its source again. If the new "
                "copy says the same, the file is incomplete on the disc.",
        detail="%s%s %s" % (("[%s] " % code) if code else "", exc, SEE_LOG),
        severity="error")


def cut_and_open(path, stated, held):
    """A file that ends early, and still opens on what it has."""
    return Diagnosis(
        INCOMPLETE_ASSET,
        "%s is cut short. By what it says of itself it is at least %s bytes "
        "long, and it holds %s." % (os.path.basename(path) or path,
                                    format(stated, ","), format(held, ",")),
        limitation="SRC shows and plays what is there, up to where it ends. "
                   "It can be saved as it is.",
        unlocks="Copy it from the disc again, in case the copy was "
                "interrupted.",
        severity="warning")


def validation_failed(report, subject=""):
    errs = report.errors()
    head = errs[0] if errs else None
    return Diagnosis(
        VALIDATION_FAILED,
        "SRC read %s, but it breaks %d rule%s that every known file of its "
        "kind follows. The copy may be damaged, or the file is an unusual "
        "one." % (subject or "this file", len(errs),
                  "" if len(errs) == 1 else "s"),
        limitation="What SRC shows of it may be wrong.",
        detail=("first failure: %s -- %s" % (head.code, head.message))
        if head else "", severity="warning")


def platform_unsupported(platform, what=""):
    return Diagnosis(
        PLATFORM_UNSUPPORTED,
        "This file comes from the %s version%s." % (platform, (" " + what)
                                                     if what else ""),
        limitation="SRC does not read every file of that platform yet, so "
                   "parts of it show as bytes.",
        severity="warning")


def internal(exc, doing=""):
    """The last resort. Still a sentence, still nothing internal on screen."""
    return Diagnosis(
        INTERNAL,
        "Something went wrong inside SRC while %s." % (doing or "working"),
        limitation="This is a fault in SRC, not in the file. " + SEE_LOG,
        detail=own_words(exc))


def located(exc):
    """`(message, offset, path)` when an exception located its own failure.

    The SDK's binary readers refuse a file by naming the field, the byte offset
    and the structural path they were reading — "the unit at +0 declares 0
    bytes at +192" at `psw/unit0/munDataSize @0xC0". An exception carrying that
    much is a codec that read the bytes and *decided*, not a codec that crashed,
    and the two must not be reported the same way.

    Matched on shape rather than on class deliberately. `core` may not import
    the binary layer — it is below it — and any future layer adopting the same
    convention becomes explainable for free.
    """
    message = getattr(exc, "message", None)
    if not isinstance(message, str) or not message:
        return None
    offset = getattr(exc, "offset", None)
    path = getattr(exc, "path", None)
    if offset is None and not path:
        return None
    return message, offset, (path if isinstance(path, str) else "")


def rejected(path, exc, codec_name="", label=""):
    """A codec read the file and refused it, saying where and why.

    This is the common case for a file from a build — or a *game* — the
    project has not documented, and it is neither a defect nor a corrupt asset.
    Presenting it as either was actively misleading: a Burnout 1 world is a
    perfectly good file that Burnout 2's codec is right to decline.
    """
    parts = located(exc)
    message, offset, where = parts if parts else (str(exc), None, "")
    name = os.path.basename(path) or path
    at = []
    if offset is not None:
        at.append("byte 0x%X (%d)" % (offset, offset))
    if where:
        at.append("in " + where)
    return Diagnosis(
        UNDOCUMENTED_VARIANT,
        "%s looks like %s, in a version SRC does not know, or "
        "damaged: %s."
        % (name, label or codec_name or "a known format", message),
        limitation="It may come from another build, another platform, or "
                   "another game that uses the same kind of name, or the copy "
                   "is cut short or damaged. SRC guesses "
                   "nothing about it; its bytes can still be looked at.",
        detail=("failed at %s" % ", ".join(at)) if at else "",
        severity="warning")


def explain(exc, doing="", path="", codec_name="", label=""):
    """Best available explanation for an arbitrary exception.

    Order matters. A *located* refusal is checked first, because it is the one
    case where the codec already produced a better sentence than anything
    guessed from the exception's class — and because `BinaryError` derives from
    `Exception`, so without this it fell all the way through to `internal()` and
    a Burnout 1 track was announced to the user as an SDK defect.
    """
    if isinstance(exc, (FileNotFoundError, PermissionError, IsADirectoryError,
                        OSError)) and path:
        return unreadable(path, exc)
    # **Before the located check, deliberately.** An `IncompleteFile` *is*
    # located — it carries an offset and a path — so the generic branch below
    # would claim it and announce a truncated file as an undocumented variant.
    # Order is the whole mechanism here, exactly as it is for `located`
    # itself one line down.
    from ..bin.binio import IncompleteFile
    if isinstance(exc, IncompleteFile) and path:
        return incomplete(path, exc, codec_name)
    if located(exc) is not None and path:
        return rejected(path, exc, codec_name, label)
    if isinstance(exc, (ValueError, struct_error(), IndexError, KeyError)) \
            and path:
        return corrupt(path, exc, codec_name, label)
    if isinstance(exc, MemoryError):
        return Diagnosis(
            INTERNAL,
            "There was not enough memory to open this file.",
            limitation="SRC reads a file whole. Close other files or programs "
                       "and try again.",
            detail=str(exc))
    return internal(exc, doing)


def struct_error():
    import struct
    return struct.error

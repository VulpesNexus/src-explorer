"""
srcsdk.tools.codecdirectory — which readers exist, and what the SDK can be
asked to do with a file. **The Tk-free door for a surface that lists them.**

    from srcsdk.tools import codecdirectory
    codecdirectory.capability_names()      # the closed set, in order
    codecdirectory.codec_rows()            # one row per registered codec

Why this module exists (register row **RC-K9**)
----------------------------------------------
Rule 3 of the reconciliation says the Explorer's adapter imports no codec
module directly: a codec is the SDK's *reader for one format*, and a surface
that reaches into one is deciding for itself which reader owns a fact. Two
adapter sites nevertheless read `codecs.base` at module level to build the
*Supported formats* table — `ASSET_CAPABILITIES` and `registry()` — and both
were asking a question no door answered.

`core.formats` owns *formats*: extension, label, subsystem, grade. That is a
different question from *readers*, and it cannot be derived from the other:
one codec claims several extensions, and a format the catalog names may have
no reader at all. `tools.formatspanel` already renders this join for the Tk
Explorer and cannot be the door, because it imports `tkinter` at module level
and the Qt shell's adapter is measured Tk-free (`tests.test_tkfree_adapter`).
So the join moves here, where both shells and `tools.uicontract` can reach it.

**Nothing is declared here.** Every field is read off the registered codec
object, and the normalization this module does — a single-extension codec's
`ext` string becoming a one-tuple, an absent optional attribute becoming its
empty value, the rows sorted by name — is exactly the normalization the two
surfaces were each doing for themselves.

Stdlib-only, Tk-free, no window.
"""
from __future__ import annotations

import collections
import os

#: The registration import: a codec registers by being imported, and
#: `registry()` answers out of that registry. `tools.openasset` carries this
#: line for the same reason.
from .. import codecs as sdk_codecs                          # noqa: F401
from ..codecs import base as codec_base


#: One registered codec, as facts rather than as an object. A named tuple
#: rather than the codec itself, because handing a caller the live object is
#: how a surface ends up calling `parse` on it.
CodecFacts = collections.namedtuple(
    "CodecFacts",
    "name exts title concept platform round_trip_proven member_tree "
    "capabilities writer_scope")
CodecFacts.__new__.__defaults__ = ("",)


def register() -> int:
    """Make sure every codec has registered, and say how many there are.

    **The door for the registration import** (register row RC-K11). A codec
    registers by being imported (`srcsdk/codecs/__init__.py`), so a process
    that has not imported the *package* identifies nothing — and the only way
    for a caller to do that was to write `import srcsdk.codecs` itself.
    `srcexplorer.adapter.bootstrap` did, which made it the one site
    `test_zz_guard` had to exempt by name from rule 3's *the adapter imports
    no codec module*; an exemption is the two-authorities shape one door down,
    and rule 3 has no exception clause.

    The import is at the top of this module, where it has always been, and
    happens when this module is first imported; this function exists so a
    caller can **say** that it wants registration rather than relying on an
    import for its side effect, and so the thing it wants is a number it can
    check. There is no cycle to fear: `codecs/__init__.py` imports no
    `tools` module, and this module is the SDK's own.
    """
    return len(codec_base.registry())


def capability_names() -> tuple[str, ...]:
    """`codecs.base.ASSET_CAPABILITIES` — what the SDK can be asked to do with
    one file, in the order it declares. A closed, ordered set."""
    return tuple(codec_base.ASSET_CAPABILITIES)


def codec_rows() -> tuple[CodecFacts, ...]:
    """Every registered codec as a `CodecFacts`, sorted by name.

    `exts` is always a tuple: a codec may declare `ext` as a string, and a
    caller that iterates it then gets characters. That is not hypothetical --
    both surfaces that read this registry wrote the same `isinstance(ext, str)`
    guard, which is the duplication this module removes.
    """
    out = []
    for c in codec_base.registry():
        ext = getattr(c, "ext", ()) or ()
        if isinstance(ext, str):
            ext = (ext,)
        out.append(CodecFacts(
            name=c.name,
            exts=tuple(ext),
            title=getattr(c, "title", "") or "",
            concept=getattr(c, "concept", "") or "",
            platform=getattr(c, "platform", "") or "",
            round_trip_proven=bool(getattr(c, "round_trip_proven", False)),
            member_tree=bool(getattr(c, "member_tree", False)),
            capabilities=c.capabilities(), writer_scope=getattr(c, "writer_scope", "")))
    return tuple(sorted(out, key=lambda r: r.name))
# ------------------------------------------------- the page, and its gate ---
#: The generated roster, beside `README.md`, `EXPLORER.md` and `SDK_SPEC.md`
#: in the package root, because it is a document about the SDK rather than a
#: report about the corpus.
PAGE = "CODECS.md"

#: The command that writes it, quoted in the page itself so a reader who finds
#: the page stale knows what to run.
WRITE_COMMAND = "python -m srcsdk.tools.codecdirectory --write"


def page_path() -> str:
    """Absolute path of `srcsdk/CODECS.md`."""
    return os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), PAGE)


def _cell(text: str) -> str:
    """A table cell. Empty becomes an em dash, because a blank cell reads as
    a column that does not apply rather than as a fact nobody recorded."""
    text = (text or "").replace("|", "\\|")
    return text if text else "—"


def _names(names, _unused: str = "", empty: str = "none") -> str:
    """`` `a`, `b` and `c` `` — or `empty` when there are none.

    Only the disagreeing branch of `render()` uses this, and that branch has
    never been taken by the live registry. It is written and tested anyway:
    the day the columns disagree is the day somebody needs the page to say so,
    and a sentence first exercised on that day is a sentence nobody has read.
    """
    quoted = ["`%s`" % n for n in names]
    if not quoted:
        return empty
    if len(quoted) == 1:
        return quoted[0]
    return "%s and %s" % (", ".join(quoted[:-1]), quoted[-1])


def render() -> str:
    """`CODECS.md` — every registered codec, one row each.

    **Why this page is generated and `SDK_SPEC.md` §8 is not.** §8 carries a
    proof sentence per format — corpus sizes, the counts that predict each
    other, the symbol a relocation was read from — and those are written by a
    person who did the reading. Six formats have them. The other twenty-two
    have a registered reader and no such paragraph, and until 2026-09-12 the
    consequence was that a reader of §8 could not tell the difference between
    *"this codec does not exist"* and *"nobody wrote its paragraph"*: measured
    2026-09-11, §8 listed 6 of 28 registered codecs, and `bgv` — the format
    the shipped product edits — was one of the twenty-two it did not name.

    So the roster is rendered from `codec_rows()`, which asks the registry,
    and the prose stays where prose belongs. A codec registered tomorrow is in
    this page the moment it is written, and `--check` says so until it is.
    """
    rows = codec_rows()
    proven = set(r.name for r in rows if r.round_trip_proven)
    writers = set(r.name for r in rows if "W" in r.capabilities)
    claiming = sum(1 for r in rows if r.exts)
    members = sum(1 for r in rows if r.member_tree)
    untitled = sum(1 for r in rows if not (r.title or r.concept))
    caps = capability_names()
    out = []
    out.append("# Codecs — the complete roster")
    out.append("")
    out.append("**GENERATED. Do not edit by hand.** Written by")
    out.append("`%s`, checked by" % WRITE_COMMAND)
    out.append("`python -m srcsdk.tools.codecdirectory --check`, and read out")
    out.append("of `tools.codecdirectory.codec_rows()` — which asks the codec")
    out.append("registry itself, so this page can neither name a reader the")
    out.append("SDK does not hold nor omit one it does.")
    out.append("")
    out.append("`SDK_SPEC.md` §8 is the other half and is *not* generated: it")
    out.append("carries the evidence paragraph behind each of the formats whose")
    out.append("decode was proven against the retail corpus, and a paragraph")
    out.append("is written by a person who did the reading. **This page is the")
    out.append("roster; that section is the proof, and it is deliberately")
    out.append("shorter than this one.**")
    out.append("")
    out.append("**%d registered codecs.** %d answer `R/W` — they can rebuild"
               % (len(rows), len(writers)))
    out.append("supported layouts as well as read them — scoped writers exclude read-only variants — and %d carry"
               % len(proven))
    out.append("`round_trip_proven`, which this project flips only after a")
    out.append("corpus run reproduced the shipped bytes. %d claim at least one"
               % claiming)
    out.append("file extension; the rest are reached by content, or by a")
    out.append("container that names them. %d declare a member tree." % members)
    out.append("")
    if proven == writers:
        out.append("Measured on this render, the two columns name the **same**")
        out.append("set: every writer here has been proven byte-exact, and no")
        out.append("codec has been proven without one. That is a fact about")
        out.append("today's registry rather than a rule — a writer lands before")
        out.append("its corpus run, and on that day the columns differ.")
    else:
        out.append("Measured on this render, the two columns **differ**.")
        out.append("Writes without a byte-exact proof: %s."
                   % _names(sorted(writers - proven), "", "none"))
        out.append("Proven byte-exact while answering `R` only: %s."
                   % _names(sorted(proven - writers), "", "none"))
    out.append("")
    out.append("| Codec | Extensions | Caps | Platform | Byte-exact | Members "
               "| What it reads |")
    out.append("|---|---|:--:|:--:|:--:|:--:|---|")
    for r in rows:
        out.append("| `%s` | %s | %s | %s | %s | %s | %s |" % (
            r.name,
            " ".join("`%s`" % e for e in r.exts) if r.exts else "—",
            _cell(r.capabilities),
            _cell(r.platform),
            ("**scoped proof**" if r.writer_scope else "**yes**") if r.round_trip_proven else "no",
            "yes" if r.member_tree else "no",
            _cell(r.title or r.concept)))
    out.append("")
    out.append("**Caps** is what the codec answers when asked: `R` reads,")
    out.append("`R/W` also rebuilds. **Byte-exact** is the codec's own")
    out.append("`round_trip_proven` — an `R/W` codec whose column says *no*")
    out.append("can write a file, and nobody has proven the file is the one it")
    out.append("read. **Members** means the format is a container whose parts")
    out.append("the SDK enumerates. **What it reads** is the codec's own")
    out.append("`title`, or its `concept` where it has no title; a dash there")
    out.append("means the codec declares neither — %d of %d do — and is not a"
               % (untitled, len(rows)))
    out.append("statement that nothing is known about the format.")
    out.append("")
    out.append("What a caller may ask of any of them, in the order")
    out.append("`codecs.base.ASSET_CAPABILITIES` declares: %s."
               % ", ".join("`%s`" % c for c in caps))
    out.append("")
    for row in rows:
        if row.writer_scope:
            out.extend(['', row.name + ': ' + row.writer_scope])
    return "\n".join(out)


def pages() -> dict:
    """`{path: text}` for `tools.generated`. One page."""
    return {page_path(): render()}


def main(argv=None) -> int:
    """`--write` / `--check` / `--print`, through `tools.generated`.

    `generated` is imported **here and not at module level** on purpose: this
    module is a door the Qt Explorer's adapter imports at start-up
    (`codecdirectory` is what `registry()` and the *Formats SRC knows* table
    ask), and a command-line helper has no business riding into a window's
    import graph.
    """
    import argparse                                          # noqa: PLC0415
    from . import generated                                  # noqa: PLC0415
    ap = argparse.ArgumentParser(
        prog="python -m srcsdk.tools.codecdirectory",
        description="Write or check `srcsdk/CODECS.md`, the generated roster "
                    "of every registered codec.")
    generated.add_arguments(ap)
    return generated.dispatch(ap.parse_args(argv), pages)


if __name__ == "__main__":
    import sys                                               # noqa: PLC0415
    sys.exit(main())

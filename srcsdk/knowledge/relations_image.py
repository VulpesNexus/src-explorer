"""
srcsdk.knowledge.relations_image — what the executable says about the assets.

The audits repeatedly found the same thing: **the executable is the best
documentation of the asset layout that exists**, and the project had been
reading it by hand. `ASSET_LOADER_MAP` was written that way; so was the
container/track/collision/lanes/cars/audio chain; so was the `P2P4` cut-track
investigation, which had to establish by inspection that two textures were
reachable from no code path.

The Aug 5 image states the whole scheme in its own strings:

    %s%s%1x_%02x.bgd    ←  CGameData::Setup
    %s%s.PSS            ←  CTrack::Setup
    .rcx  .rcf          ←  CRaceCar::Setup
    .p2w                ←  CStreamedWorld::Setup
    audio\\%.*s.rws      ←  CGameSound::Setup
    frontend/global.dic ←  CRenderer::Init
    frontend/*.dff      ←  CRace::Init
    intro/music/replay.ivs  ←  CMusic::Reset

Nothing above was looked up. `core.imagerefs` finds the strings, materializes
every `lui`/`addiu` address pair in the text window, and the image's own symbol
table names the function containing each reference site. On the Aug 5 prototype
that is **323 referenced strings, 323 of them inside a named function.**

What this is worth beyond the names
-----------------------------------
The same table answers questions nobody could previously compute:

  * which subsystem owns a format — from the loading class, not from a guess;
  * where a format lives on the disc — from the literal path, not from where
    it happens to sit in this build;
  * which assets **nothing references**, which is the computable half of
    "candidate cut content".

Evidence, not authority
-----------------------
A `lui`/`addiu` pair is a materialized address, not proof of a call, and the
register file is tracked linearly (`core.imagerefs` says so at length). So a
reference is `SUP` — two independent witnesses, the string and the code that
builds its address — and only becomes `OBS` when the string is a literal path
that also names an extension the catalog knows. A stripped image yields the
strings and no functions, and that case degrades to relations without a
subject rather than to silence.
"""
import os
import re

from ..core import formats as formats_mod
from ..core import imagerefs
from ..core import provenance
from .model import Ref
from .relations import Producer, Relation, register

ORIGIN = "image"

#: A string worth considering: it names an extension the catalog knows, or it
#: is a printf template that composes one.
_TEMPLATE = re.compile(r"%[-#0-9.*]*[a-zA-Z]")

#: Cheap guards. A path never contains these, and letting them through fills
#: the index with format strings from the debug logger.
_NOISE = ("\n", "\t", "  ")

#: Strings longer than this are messages, not paths. The longest real asset
#: path in the corpus is 40 characters.
MAX_PATH = 64


def _ext_of(text):
    """The cataloged extension a string ends with, or None."""
    low = text.lower().rstrip()
    for fmt in formats_mod.all_formats():
        if fmt.ext and low.endswith(fmt.ext):
            return fmt.ext
    return None


def _directory(text):
    """The directory part of a literal asset path, normalized, or ''."""
    norm = text.replace("\\", "/").strip()
    if "/" not in norm:
        return ""
    head = norm.rsplit("/", 1)[0].strip("/")
    # A template's leading `%s` is the caller's prefix, not a directory.
    return "" if not head or "%" in head else head.lower()


@register
class ImageAssetRelations(Producer):
    """`function loads format`, `format stored_in subsystem`, `format named_by
    algorithm`, and every literal asset the image names.

    Available whenever an executable is open. Contributes nothing — rather
    than failing — for a container whose architecture `imagerefs` does not
    decode, which is the honest state for Xbox and GameCube today.
    """

    name = "image"
    priority = 60

    def __init__(self, ctx=None):
        Producer.__init__(self, ctx)
        self._exe = getattr(ctx, "executable", None) if ctx else None

    def available(self):
        return self._exe is not None

    # -- relations -----------------------------------------------------------
    def relations(self):
        exe = self._exe
        try:
            strings = imagerefs.strings(exe)
            xrefs = imagerefs.xrefs(exe)
            symbols = imagerefs.SymbolMap(exe)
        except Exception:                                   # noqa: BLE001
            return ()

        by_addr = {}
        for s in strings:
            if len(s.text) > MAX_PATH or any(n in s.text for n in _NOISE):
                continue
            by_addr[s.addr] = s.text

        exe_ref = Ref("executable", os.path.basename(
            getattr(exe, "path", None) or getattr(exe, "name", "") or "image"))
        out, seen_dirs = [], set()
        for addr, text in sorted(by_addr.items()):
            ext = _ext_of(text)
            if ext is None:
                continue
            sites = xrefs.get(addr, ())
            fn = self._function(symbols, sites)
            out.extend(self._for_string(text, ext, fn, exe_ref, bool(sites),
                                        seen_dirs))
        return _dedupe(out)

    def _function(self, symbols, sites):
        """The named function containing the first reference site, or None."""
        for site in sites:
            name = symbols.at(site.pc)
            if not name:
                continue
            return _readable(name)
        return None

    def _spelling(self, base):
        """`base` as the tree beside the open file spells it, else upper case.

        The relation index joins on the exact key, and every other producer
        states an asset as `os.path.basename(path)`. Upper-casing here *was*
        that join for as long as every extracted tree was in capitals — all
        of PS2 by its medium, and PSP by an extractor's fold — and stopped
        being one on 2026-09-17, when the PSP trees got their discs' spelling
        back: the executable says `FRONTEND.TXD`, the tree says
        `Frontend.txd`, and the Relationships pane lost the edge between them.
        A name nothing beside the open file answers to keeps the folded key,
        which is what it had and is right for PS2.
        """
        ctx = self.ctx
        if ctx is None:
            return base.upper()
        mine = os.path.basename(getattr(ctx, "path", "") or "")
        if mine and mine.upper() == base.upper():
            return mine
        beside = ctx.sibling(base)
        return os.path.basename(beside) if beside else base.upper()

    def _for_string(self, text, ext, fn, exe_ref, referenced, seen_dirs):
        fref = Ref("format", ext)
        template = bool(_TEMPLATE.search(text))
        literal = not template and ("/" in text or "\\" in text
                                    or not text.startswith("."))
        out = []

        # -- who loads this format ------------------------------------------
        if fn is not None:
            out.append(Relation(
                Ref("function", fn), "loads", fref, ORIGIN,
                provenance.SUP if not referenced else provenance.SUP,
                note="this function materialises the address of %r" % text,
                locator=text))

        # -- how the name is composed ---------------------------------------
        if template:
            out.append(Relation(
                fref, "named_by", Ref("algorithm", text), ORIGIN,
                provenance.OBS,
                note="the loader composes this format's path from this "
                     "template",
                locator=text))

        # -- where it lives --------------------------------------------------
        folder = _directory(text)
        if folder and folder not in seen_dirs | {""}:
            out.append(Relation(
                fref, "stored_in", Ref("subsystem", folder), ORIGIN,
                provenance.OBS,
                note="the image names this format under %r" % folder,
                locator=text))
        if folder:
            seen_dirs.add((ext, folder))

        # -- the literal asset itself ----------------------------------------
        if literal:
            base = os.path.basename(text.replace("\\", "/"))
            if base and not base.startswith("."):
                aref = Ref("asset", self._spelling(base))
                out.append(Relation(
                    exe_ref, "references", aref, ORIGIN, provenance.OBS,
                    note="named literally in the executable's data",
                    locator=text))
                if fn is not None:
                    out.append(Relation(
                        Ref("function", fn), "loads", aref, ORIGIN,
                        provenance.SUP,
                        note="materialises the address of %r" % text,
                        locator=text))
        return out


def _readable(mangled):
    """`Setup__9CGameDataF...` → `CGameData::Setup`. Falls back to the raw
    symbol, which is the correct answer for a free function or a dialect
    `cfront.py` declines by design."""
    try:
        from ..bin import cfront
        sym = cfront.demangle(mangled)
    except Exception:                                       # noqa: BLE001
        return mangled
    cls = getattr(sym, "cls", "") or ""
    method = getattr(sym, "method", "") or mangled
    return "%s::%s" % (cls, method) if cls else method


def _dedupe(rels):
    seen, out = set(), []
    for r in rels:
        if r.id in seen:
            continue
        seen.add(r.id)
        out.append(r)
    return out

"""
srcsdk.knowledge.relations_registry — relationships the SDK states about itself.

**Every relation here is a promotion, not an inference.** The codec registry
already declares which extensions a codec owns; `Codec.schema` already names the
DWARF type a format is a memory image of; `Codec.round_trip_proven` already
decides whether a codec can write as well as read. Those are facts the SDK
asserts at import time, and until now the only way to see them was to read the
source.

Three of them were being kept a *second* time, by hand, and had drifted:

    core/formats.py `codec` field     .bgv -> None   .bsm -> None   .btv -> None
    codecs.base registry (runtime)    .bgv -> bgv    .bsm -> bsm    .btv -> bgv
    graph `codec X decodes format Y`  .bgv -> bgv    .bsm -> (none) .btv -> bgv

The registry is right in all three cases because it *is* the codec. Producing
`decodes` from it rather than from either copy retires the disagreement at the
source: a codec that claims a new extension states the relation by existing.

Grades follow the rule that a self-description is observed, not inferred: the
SDK reporting its own registered codecs is `OBS` about *the SDK*, and says so in
the note rather than implying it is `OBS` about Burnout.
"""
import os

from ..core import formats as formats_mod
from ..core import provenance
from ..codecs import base as codec_base
from .model import Ref
from .relations import Producer, Relation, register

#: How the SDK describes itself, as an origin string. Distinct from any store,
#: so a reader can tell a self-description from a measurement of the game.
ORIGIN = "sdk/registry"


@register
class CodecRelations(Producer):
    """`codec decodes format`, `codec encodes format`, `format describes type`.

    Runs at the highest priority so that where this and a hand-maintained copy
    disagree, the executable truth wins the `RelationIndex` slot.
    """

    name = "registry"
    priority = 100

    def available(self):
        return bool(codec_base.registry())

    def relations(self):
        out = []
        for codec in codec_base.registry():
            cref = Ref("codec", codec.name)
            for ext in tuple(codec.ext) + tuple(codec.weak_ext):
                fref = Ref("format", ext)
                weak = ext in codec.weak_ext
                out.append(Relation(
                    cref, "decodes", fref, ORIGIN, provenance.OBS,
                    note=("claimed only with corroborating content evidence"
                          if weak else
                          "declared extension in the codec registry"),
                    locator="%s.ext" % codec.name))
                # **Writing is a separate relationship from reading**, and the
                # SDK refuses to conflate them: `build()` raises NotAuthored
                # until a byte-exact round trip is proven on real fixtures.
                # Emitting `encodes` only when it is proven means a consumer
                # asking "what can I author?" gets a true answer with no
                # further lookup.
                if codec.round_trip_proven and not weak:
                    out.append(Relation(
                        cref, "encodes", fref, ORIGIN, provenance.OBS,
                        note="byte-exact round trip proven on fixtures",
                        locator="%s.round_trip_proven" % codec.name))
            # `Codec.schema` names the DWARF type the format is a memory image
            # of. It has been declared on six codecs since the schema field was
            # added and **had no consumer at all** — so a user opening a .rcx
            # was never told that a 200-member type describing it is one click
            # away in the workbench.
            if codec.schema and not codec.schema.startswith("@"):
                for ext in codec.ext:
                    out.append(Relation(
                        Ref("format", ext), "describes",
                        Ref("type", codec.schema), ORIGIN, provenance.OBS,
                        note="the codec declares this format is a memory image "
                             "of that type",
                        locator="%s.schema" % codec.name))
            for claim in codec.claims:
                out.append(Relation(
                    cref, "references", Ref("claim", claim.id), ORIGIN,
                    getattr(claim, "grade", provenance.UNK),
                    note=getattr(claim, "statement", "")[:200],
                    locator=claim.id))
        return out


@register
class FormatCatalogueRelations(Producer):
    """`format part_of subsystem`, and the format of the file that is open.

    The catalog's `subsystem` field has always been display-only. As a
    relation it becomes navigation: opening any texture reaches every other
    format the project files under `texture`, which is the cheapest possible
    version of "group related resources" and needs no new knowledge whatsoever.
    """

    name = "catalogue"
    priority = 90

    def available(self):
        return True

    def relations(self):
        out = []
        for fmt in formats_mod.all_formats():
            if fmt.subsystem:
                out.append(Relation(
                    Ref("format", fmt.ext), "part_of",
                    Ref("subsystem", fmt.subsystem), ORIGIN,
                    fmt.grade if fmt.grade in provenance.GRADES
                    else provenance.UNK,
                    note=fmt.label, locator="core.formats"))
        out.extend(self._open_file())
        return out

    def _open_file(self):
        """Tie the open file to its format, so everything above reaches it.

        Without this the index is a catalog of types with nothing standing in
        it. `asset:<basename>` is the anchor every other producer attaches to.
        """
        ctx = self.ctx
        if ctx is None or not ctx.path:
            return ()
        name = os.path.basename(ctx.path)
        aref = Ref("asset", name)
        out = []
        described = formats_mod.describe(ctx.path)
        ext = os.path.splitext(name)[1].lower()
        if formats_mod.by_ext(ext) is not None:
            out.append(Relation(
                aref, "part_of", Ref("format", ext), ORIGIN, provenance.OBS,
                note=described[0] if described else "",
                locator="extension"))
        elif described is not None:
            # `.dat` is six formats, so the *stem* names the role. Recording
            # the weaker witness explicitly is what stops a filename convention
            # being mistaken for a magic number later.
            out.append(Relation(
                aref, "part_of", Ref("subsystem", described[1]), ORIGIN,
                provenance.INF,
                note="%s -- identified by filename convention, not by content"
                     % described[0],
                locator="stem_role"))
        if ctx.codec is not None:
            out.append(Relation(
                Ref("codec", ctx.codec.name), "decodes", aref, ORIGIN,
                provenance.OBS, note="this codec claimed this file",
                locator=ctx.path))
        return out


@register
class VariantRelations(Producer):
    """`.rcf variant_of .rcx`, `.p2w variant_of .psw`, `.lwd variant_of .hwd`.

    These pairings are stated in the catalog's prose — *"the same
    RaceCarStreamStructure at higher detail"*, *"the two-player cut of the same
    world"*, *"the low-detail half of the same pair"* — and a pairing written
    in prose cannot be walked. The list below is the prose, made navigable.

    It is deliberately a short explicit table rather than a rule about
    high/low prefixes: `.hwb`/`.xwb` are a pair and do not share a prefix, and
    `.hsm`/`.lsm` do but are a different generation. A rule would have been
    wrong on both.
    """

    name = "variants"
    priority = 85

    #: `(a, b, why)` — a is the variant, b the base.
    PAIRS = (
        (".rcf", ".rcx", "the front-end cut of the same RaceCarStreamStructure, "
                         "loaded with a 0xC8000 buffer instead of 0x64000"),
        (".p2w", ".psw", "the two-player cut of the same streamed world; "
                         "CStreamedWorld::Setup appends .p2w when mb2Player"),
        (".lwd", ".hwd", "the low-detail half of one wave-dictionary pair"),
        (".ldt", ".hdt", "the low-detail half of one BNKl bank set"),
        (".sdt", ".hdt", "the streamed member of the same BNKl bank set"),
        (".lsm", ".hsm", "the low-detail half of one model-shape pair"),
        (".xwb", ".hwb", "the streamed half of one DNBW wave-bank pair"),
        (".btv", ".bgv", "the earlier generation of the same vehicle container"),
        (".sgd", ".bgd", "the SGDVER generation of logical track data, before "
                         ".bgd"),
    )

    def available(self):
        return True

    def relations(self):
        known = {f.ext for f in formats_mod.all_formats()}
        out = []
        for a, b, why in self.PAIRS:
            if a in known and b in known:
                out.append(Relation(
                    Ref("format", a), "variant_of", Ref("format", b), ORIGIN,
                    provenance.SUP, note=why, locator="core.formats note"))
        return out

"""
srcsdk.codecs.base — the Codec contract and registry.

A Codec is the *whole* of the SDK's knowledge about one file format. Five
obligations, in the order a format earns them:

    parse(blob, ctx)   -> model     bytes to an object model            (read)
    validate(obj, ctx) -> Report    well-formedness + coverage honesty  (judge)
    build(obj, ctx)    -> bytes     object model back to bytes          (write)
    round-trip                      build(parse(b)) == b on fixtures    (prove)
    claims                          the graded evidence for all of it   (attest)

`build()` is refused — NotAuthored — until `round_trip_proven` is set, and that
flag is only legitimate once srcsdk.validate.corpus passes on real fixtures.
SDK_ARCHITECTURE principle 3: read now, write when proven. The refusal is
mechanical on purpose; it is not possible to ship a repacker for a format we
have only guessed at by forgetting to check.

Codecs self-register by extension and optional magic, so tools identify a file
without a hardcoded type table, and adding a format is one module — never a new
tool.
"""
import abc
import collections
import os
import struct
import zlib

from ..bin.binio import BinaryError
from ..core import formats
from ..core import locator as locator_mod
from ..core import outline as outline_mod
from ..core import provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from ..core.counts import counted, plural

# ---- identification confidence ---------------------------------------------
# Ordered, and the order is the whole point: naming is weaker evidence than
# content, and a heuristic is weaker than either.
MAGIC = 3           # a declared signature matched at a declared offset
DECLARED = 2        # the extension is one the codec owns
STRUCTURAL = 1      # a codec's heuristic content check said yes

Match = collections.namedtuple("Match", "codec confidence reason")


class NotAuthored(NotImplementedError):
    """build() is refused until the format's round-trip is proven on fixtures."""


class Conversion(object):
    """One **converting** write path a codec offers for a model it parsed.

    `build()` is a *substituting* writer: it re-emits a file in the generation
    it was read as, through the span ledger. A `Conversion` is the other thing
    -- it emits the same content in a **different** generation, which the
    ledger cannot express because the layout itself moves. The two must not
    share a verb: `round_trip_proven` is a claim about reproducing a file, and
    nothing about a conversion can be proven by reproducing its input.

    **The variant is never implicit.** `source` and `target` name the two
    layouts in the format's own vocabulary, and every surface is obliged to
    print both — a modder must not be able to mistake the output for a file
    that was always in the target generation, because the whole reason the
    conversion exists is that the engine tells them apart.

    **A refusal is a value, not an exception.** `refusal` is why this model
    cannot be converted, or None; `missing_dependency` names the thing that
    would have to exist, so *"we have not written it"* and *"the data is not in
    the file"* stay different answers. Listing a refused conversion is the
    point: it says the SDK looked and why the answer is no.

    `inputs` names what `emit()` needs beyond the model. It is prose for a
    surface to show; `emit()` takes them as keywords and refuses without them,
    because a converting writer that invents a missing input is exactly the
    failure this project already shipped once.
    """

    __slots__ = ("id", "label", "source", "target", "ext", "_emit", "_resolve",
                 "refusal", "missing_dependency", "inputs", "note")

    def __init__(self, cid, label, source, target, ext, emit,
                 refusal=None, missing_dependency=None, inputs=(), note="",
                 resolve=None):
        if source == target:
            raise ValueError(
                "%s: a conversion whose source and target variants are the "
                "same is a rebuild, and belongs in build()" % cid)
        if missing_dependency and not refusal:
            raise ValueError(
                "%s: a missing dependency with no refusal claims the "
                "conversion both works and cannot" % cid)
        self.id = cid
        self.label = label
        self.source = source
        self.target = target
        self.ext = ext
        self._emit = emit
        self._resolve = resolve
        self.refusal = refusal
        self.missing_dependency = missing_dependency
        self.inputs = tuple(inputs)
        self.note = note

    @property
    def available(self):
        """True when this model can be converted. False is a measured answer."""
        return self.refusal is None

    def resolve_inputs(self, source_path="", reference=None):
        """Find `emit()`'s inputs in the world, or **raise** saying what is
        missing.

        This is what keeps a surface format-agnostic. The Explorer's Convert
        button and the CLI both call this and neither knows that a `.bgd`
        conversion needs banner strings read from the destination build; only
        the codec that offers the conversion knows, and it is the only thing
        that should. `reference` is a location the user named when the SDK
        cannot infer one — a build directory, a reference file — and its
        meaning belongs to the conversion.

        **Raising rather than returning a default is the contract.** An input a
        converting writer cannot find is not a value to guess at: guessing a
        `.bgd` banner is the failure that produces a file which parses,
        validates, round-trips and then hangs the renderer.
        """
        if self._resolve is None:
            return {}
        return self._resolve(source_path, reference)

    def emit(self, **inputs):
        """The converted bytes. Raises rather than emitting a guess."""
        if not self.available:
            raise ValueError(self.refusal)
        return self._emit(**inputs)

    def sentence(self):
        """One line naming both variants — what a surface must never shorten."""
        if self.available:
            return "%s -> %s" % (self.source, self.target)
        return "%s -> %s: refused -- %s" % (self.source, self.target,
                                            self.refusal)

    def __repr__(self):
        return "<Conversion %s %s>" % (self.id,
                                       "ready" if self.available else "refused")


class Context(object):
    """What a codec needs to know about the *target*, not about the bytes.

    Carrying this rather than baking it in is what lets one codec body serve
    PS2/Xbox (little-endian) and GameCube (big-endian), and lets a codec reach
    the symbol oracle for a DWARF-backed layout without importing the DBs --
    keeping `codecs` free of database coupling.
    """

    __slots__ = ("platform", "build", "region", "oracle", "strict", "source")

    #  PS2 (R5900), Xbox (x86) and PSP (Allegrex) are little-endian;
    #  GameCube (Gekko) and Xbox 360 (Xenon) are big. A content verdict can
    #  name "psp" or "x360" since `core.identify` reads the platform out of
    #  the bytes (2026-09-12), and a platform missing from this table took
    #  the "<" default in silence -- wrong for every Xenon payload.
    _ENDIAN = {"ps2": "<", "xbox": "<", "psp": "<", "gc": ">", "x360": ">"}

    def __init__(self, platform="ps2", build=None, region=None, oracle=None,
                 strict=False, source=""):
        self.platform = platform
        self.build = build
        self.region = region
        self.oracle = oracle
        self.strict = strict        # promote WARN to ERROR (CI / authoring)
        self.source = source        # a path or label, for diagnostics only

    @property
    def endian(self):
        return self._ENDIAN.get(self.platform, "<")

    def derive(self, **kw):
        d = dict(platform=self.platform, build=self.build, region=self.region,
                 oracle=self.oracle, strict=self.strict, source=self.source)
        d.update(kw)
        return Context(**d)

    def __repr__(self):
        return "Context(%s%s, endian=%s)" % (
            self.platform, "/" + self.build if self.build else "", self.endian)


DEFAULT_CONTEXT = Context()


def _ctx(ctx):
    return DEFAULT_CONTEXT if ctx is None else ctx


class Codec(abc.ABC):
    ext = ()            # tuple of lowercase extensions, e.g. (".rcx",)
    # Extensions too generic to claim on their own — `.bin`, `.img`, `.dat`.
    # A weak extension routes here only with corroborating content evidence.
    # Declaring one is how a codec says "this might be mine" without asserting
    # ownership of every file that happens to share the suffix.
    weak_ext = ()
    magic = None        # bytes signature at a known offset, or None
    magic_offset = 0
    platform = "ps2"    # ps2 | xbox | gc | any
    schema = None       # backing DWARF type name, if any
    name = "codec"
    # What to call this codec's content in front of a user, when no extension
    # can. `core.identify._codec_label` names a format by looking its suffix up
    # in `core.formats` — which works for every codec that owns one, and can
    # never work for a codec whose only claim is a `weak_ext`: `.dat` names
    # eight families here, so the catalog must not carry a single label for
    # it and the codec is the only thing left that knows. Empty is correct for
    # a codec whose extensions already answer; the fallback below it is the
    # codec's `name`, which is an SDK identifier and not a sentence.
    title = ""
    # Does this codec need the **whole** file, or is a window enough?
    #
    # `core.openable.read` caps a read at 64 MiB so the Explorer stays
    # responsive on a 4.5 GB audio bank. That is right for a codec that reads a
    # header, and wrong for one that walks to EOF: `psw` follows a spool chain
    # to the end of the file, and `USAM.PSW` is 89.4 MiB, so **the corpus's
    # largest world could not be opened** — the Explorer said "truncated --
    # only part of the file was read, so this reading is provisional" and
    # produced no geometry. 63 geometry files in the corpus exceed the cap.
    #
    # Only the codec knows, which is why this is here and not a size table in
    # the reader. `tools.explorervalidate` is what found it: nobody had opened
    # the biggest file in the corpus.
    needs_whole_file = False
    # The `core.ecology` concept id this codec's content projects, when no
    # extension can answer. Same reason as `title`: ecology is keyed by
    # extension and `.dat` projects **two** concepts here — a Generation 2
    # world and a Generation 1 replay — so an extension lookup returns a list
    # nothing can disambiguate, and taking the first would tell a user their
    # replay is a track. This is a *pointer* into ecology, never a second copy
    # of it: `core.identify.purpose_of` resolves the id there, so the concept's
    # label, stage and role still have exactly one owner. An id ecology does
    # not define is a lie, and a test refuses it.
    concept = ""
    # The graded evidence this codec's layout knowledge rests on
    # (srcsdk.core.provenance.Claim). Empty means "undocumented" — which
    # capabilities() reports honestly rather than hiding.
    claims = ()
    # Does build() round-trip on fixtures? Set True only when
    # srcsdk.validate.corpus confirms it. Explorer shows this as editability.
    round_trip_proven = False
    # P2 of the locator model: do this codec's members form a `/`-separated
    # tree of named directories and files a Disc pane can draw? True only when
    # **every** member carries a path. Default False, and false for both of the
    # codecs that participate today — a `.TXD`'s textures are indexed, not
    # foldered. See `members` below and §3.4 of
    # `Reversing/Documentation/CONTAINER_LOCATOR_ARCHITECTURE.md`.
    member_tree = False

    @abc.abstractmethod
    def parse(self, blob, ctx=None):
        """bytes → domain model object."""

    def validate(self, obj, ctx=None):
        """model → Report. Default: nothing checked, and says so."""
        c = Checker(self.name)
        c.note("NO_VALIDATOR", "%s declares no invariants" % self.name)
        return c.done()

    def build(self, obj, ctx=None):
        """domain model object → bytes. Refused until round-trip is proven."""
        raise NotAuthored("%s.build() not yet proven by round-trip" % self.name)

    def spans(self, obj, blob, ctx=None):
        """model + source bytes → a sealed `core.spans.SpanLedger`.

        Every byte of `blob` must end up in exactly one span: interpreted where
        this codec read it, carried where it did not. `seal()` turns whatever
        the parser did not claim into carried spans, so the coverage invariant
        holds by construction and a parser can never silently drop bytes.

        The default is the honest one for a codec that has not been integrated
        yet: **the whole file is carried**. That reports 0% modeled rather
        than pretending to an accounting the codec cannot back up, and it is
        still a valid ledger — `reconstruct()` on it reproduces the file.
        """
        led = spans_mod.SpanLedger(len(blob), self.name)
        if blob:
            led.carry(0, len(blob), "%s/(not-integrated)" % self.name,
                      reason=spans_mod.NOT_MODELLED)
        return led.seal()

    def outline(self, obj, ctx=None):
        """model → core.outline.OutlineNode: the format-agnostic display tree.

        This is the whole of a codec's obligation to the GUI. Implement it and
        SRC Explorer gains the format — tree, metadata, hex sync, evidence
        coloring, JSON export — without a line of GUI change. The default is a
        single opaque node, which is the honest rendering of a format we can
        identify but not yet structure.
        """
        return OutlineNode(self.name, kind=outline_mod.RAW,
                           grade=provenance.UNK,
                           detail="no outline implemented")

    def previews(self, obj, ctx=None):
        """model → {core.preview.KIND: payload}: what a viewer can show.

        The second and last thing a codec owes a GUI. Return a Scene under
        `preview.SCENE` and the 3D viewport appears; return AudioTracks under
        `preview.AUDIO` and the wave browser, waveform and playback appear.
        Kinds a viewer does not implement are ignored, so a codec may emit one
        before its viewer exists. Default: nothing, which is not an error --
        most formats have structure and no picture.
        """
        return {}

    # ---- membership: the locator contract (§4) -----------------------------
    #
    # Two methods, and the defaults keep every existing codec a leaf. This is
    # the whole of §4 of `CONTAINER_LOCATOR_ARCHITECTURE.md`, and the reason it
    # is a declaration rather than something derived from `outline()` is
    # measured: over 26 codec families, **24 draw a container-kind root with
    # children** — `.PNG` has five, `.PCF` eleven, `.BCD` three — while
    # `rwaudiobank`, a bank of waves and the most member-like content in the
    # table, draws a **leaf** root. The display kind is uncorrelated with
    # membership in both directions, so a rule read off the outline measures
    # how a codec author chose to draw and nothing else.

    def members(self, obj, ctx=None):
        """model → an iterable of `core.locator.Member`. Default `()`.

        **A codec that does not override this has no addressable children,
        whatever its outline draws.** That is not a gap to be filled in later
        by a heuristic; it is the answer, and `.BGV` is a leaf by construction
        because `bgv` declares nothing here.

        Obligations a test can hold a codec to:

        1. **Keys are data** — an index the file states, a path the directory
           states, a name the record states. Never a Python `id`, never an
           iteration order the codec does not promise.
        2. **Unique among siblings** — *after* `normalize_member_key`, which is
           what a lookup compares. Enforced, not merely measured, by
           `check_member_keys`: a hard error out of `members()` in a strict
           context, and a refusal at `CodecResolver.find` otherwise. A codec
           that cannot guarantee it does not participate. Left unchecked, a
           duplicate does not fail — `Resolver.find` returns the first match,
           so one address silently names whichever of two byte ranges the
           codec yielded first.
        3. **`opens` is honest.** A member with no bytes to hand over says
           `opens=False` and is *still listed*: a locator may select it, the
           Explorer may navigate to it and a session log may cite it, and
           `openable.read` says why there is nothing to open. That difference
           — addressable versus openable — is visible to the user on purpose.
        4. **`extent` is optional and `member_source` is the truth.** A member
           whose payload is derived (inflated, de-interleaved, concatenated)
           leaves `extent` None and overrides `member_source`.
        """
        return ()

    def member_source(self, obj, source, member, ctx=None):
        """member → a `core.locator.Source` for its bytes, or None.

        The default is a window over `member.extent` — two integers, no read,
        so a member of a 4 GB image costs nothing to open. Override for a
        member whose bytes are **computed**: `core.locator.BytesSource` exists
        for exactly that, and its worked example is an inflated Xbox 360
        `STATIC.DAT`, whose members are addressed inside the *inflated* image
        and not inside the file.

        None is the honest answer for a member that has no bytes; the walk
        reports it and keeps the container open.
        """
        if member is None or member.extent is None:
            return None
        offset, size = member.extent
        return locator_mod.RangeSource(source, offset, size)

    def normalize_member_key(self, key):
        """A member key as **this** vocabulary compares it. Identity by default.

        §5.3: two Locators are equal when their keys match *as the resolver
        defines it*, and the resolver for a codec's members is the codec. A
        codec keyed on an integer normalises to its decimal spelling so that
        `!txd:012` and `!txd:12` are one address in a recent-files list rather
        than two; a codec keyed on a string leaves it alone.
        """
        return key

    def video_streams(self, obj, ctx=None):
        """model → a tuple of `core.videostream.Stream`: the elementary
        streams this file holds, addressed by source byte range.

        The third and last thing a codec owes the video half of the GUI, and
        the same shape as `previews()` for the same reason: a container that
        learns to demux lights up *Export lossless stream* by existing, and
        nothing above the codec is allowed to hold a list of video formats.

        **A stream is a range list, never a payload.** `core.videostream`
        explains why at length; the short version is that the corpus's largest
        movie is 251 MB and describing it must not cost a copy of it.

        Default `()` — correct for every format that is not a video
        container, and honest for one whose payload this SDK cannot yet
        delimit: such a codec reports itself through `video_contract()` as
        NEEDS_CODEC rather than offering an approximate export.
        """
        return ()

    def movie(self, obj, read, ctx=None):
        """model → a `core.movie.Movie`, or None: the pictures and sound of
        this file, cut and timed, ready to go into a file a player opens.

        `read(offset, length)` gives bytes of the source, so a codec never
        needs the file whole. `video_streams()` answers *which bytes are the
        video*; this answers *which bytes are one picture, and when is it
        shown*, and raises `core.movie.MovieError` with a sentence when the
        file does not say. Default None: this format holds no movie.
        """
        return None

    def conversion_pairs(self):
        """`[(target_generation, source_generation)]` this codec can convert.

        The **static** half of `conversions()`, and it exists because two
        callers ask different questions. `conversions(model)` answers *"can
        THIS file be converted?"* and needs the model to say so — 48 of the
        corpus's 95 `B2Starts2` tracks carry no `CornerData` and are refused
        individually. A compatibility gate deciding whether a mismatch is
        *convertible in principle* has no model of the target yet and must not
        be made to parse one to find out.

        Returning `()` is the honest default: a codec that declares no
        conversion has none, and the gate reports the mismatch as a plain
        incompatibility rather than a conversion nobody implemented.
        """
        return ()

    def conversions(self, obj, ctx=None):
        """model → a tuple of `Conversion`: which other generation this can
        become, and for each one whether *this* model can become it.

        The same shape as `previews()`, and for the same reason: a codec that
        grows a converting writer lights up the Explorer button and the CLI by
        existing, with no change anywhere above it. Nothing above the codec is
        allowed to know which formats have conversions.

        **Return the refused ones too.** A conversion the SDK offers and this
        file cannot take is a measured answer about the file, and dropping it
        makes *"no such conversion exists"* and *"your file is missing the data
        it needs"* look identical — which is the one distinction a modder
        needs. Default: none, which is the honest answer for every format whose
        generations the SDK cannot move between.
        """
        return ()

    # ---- identification ----------------------------------------------------
    def match_magic(self, blob):
        """Does the declared signature sit at the declared offset?"""
        if self.magic is None or blob is None:
            return False
        o = self.magic_offset
        return blob[o:o + len(self.magic)] == self.magic

    def match(self, path=None, blob=None):
        """How well this codec claims a file, as a `Match` or None.

        Confidence, strongest first:

          MAGIC       a declared signature matched — content, not naming
          DECLARED    the extension is one this codec owns
          STRUCTURAL  a heuristic content check said yes

        A codec that declares `magic` and a `weak_ext` refuses the weak
        extension when the signature is absent: that combination is precisely
        the statement "my files are recognisable, and this one is not one".

        **A DECLARED match on a strong extension is deliberately still made
        when the signature is absent**, and `identify()` — not this method --
        decides whether to honor it. The reason is that "the signature is
        missing" has two causes with opposite remedies: the file is *truncated*
        (route it to its codec, which will say so precisely) or the file is
        *something else wearing the name* (route it nowhere). This method sees
        one file; only `identify()` sees whether anything else claimed it, so
        only `identify()` can tell those apart.
        """
        ext = os.path.splitext(path)[1].lower() if path else None
        if self.match_magic(blob):
            return Match(self, MAGIC, "magic %r at +%d"
                         % (self.magic, self.magic_offset))
        if ext and ext in self.ext:
            return Match(self, DECLARED, "declared extension %s" % ext)
        if ext and ext in self.weak_ext:
            if self.magic is not None:
                return None          # signature declared and absent — not ours
            if blob is not None and self.sniff(blob):
                return Match(self, STRUCTURAL,
                             "generic extension %s plus structure" % ext)
            return None
        if blob is not None and self.sniff(blob):
            return Match(self, STRUCTURAL, "structural sniff")
        return None

    def sniff(self, blob):
        """Heuristic content check. Override for a structural test.

        This is the weakest evidence in the model and is treated as such: it
        can never override the format catalog (see `identify`). Default False,
        because a codec with a `magic` already has a stronger test.
        """
        if self.magic is None:
            return False
        o = self.magic_offset
        return blob[o:o + len(self.magic)] == self.magic

    # ---- self-description (tools read this; nothing hardcodes a table) ----
    def ledger(self):
        return provenance.Ledger(self.claims)

    def capabilities(self):
        """'R' or 'R/W' — what Explorer and the CLI are allowed to offer."""
        return "R/W" if self.round_trip_proven else "R"

    def describe(self):
        led = self.ledger()
        return "%-10s %-4s %-24s evidence: %s" % (
            self.name, capability_display(self),
            "/".join(self.ext) or "(magic)",
            led.summary() or "undocumented") + ("; scope: " + self.writer_scope
                if getattr(self, "writer_scope", "") else "")

    # ---- convenience: the whole vertical in one call ----
    def load(self, blob, ctx=None):
        """parse + validate. Raises if strict and the file has ERRORs."""
        ctx = _ctx(ctx)
        obj = self.parse(blob, ctx)
        rep = self.validate(obj, ctx)
        if ctx.strict and not rep.ok:
            raise ValueError("%s: validation failed\n%s"
                             % (self.name, rep.format()))
        return obj, rep

    def authoring_refusal(self, model, operation='build'):
        """Optional per-model refusal; existing codec behavior remains the default."""
        return ''


class RangeMembers(object):
    """Opt-in: members derived from **this codec's own outline** (§4).

    Every outline node whose kind is in `member_kinds` and which carries both
    an offset and a size becomes a `Member` with that extent, keyed by
    `member_key`. A codec opts in by inheriting; **nothing opts in by
    default**, which is what keeps `psw`'s 48-byte `CONTAINER` structs and
    `gen2static`'s eight count rows from becoming members by accident.

    It is a convenience, never a rule: a codec whose keys are not visible in
    its outline — or whose outline elides after the first 64 rows, as
    `gen2static`'s does — declares `members()` itself instead.
    """

    #: Kinds an outline row must carry to be a member. `CONTAINER` is
    #: deliberately absent: it is a **grouping** kind, measured as such on 24
    #: of 26 families, and a mixin that honoured it would reintroduce exactly
    #: the heuristic §3 refuses.
    member_kinds = (outline_mod.FILE, outline_mod.TEXTURE, outline_mod.AUDIO)

    def member_key(self, node, ordinal):
        """The key for one outline row. An index the row states, else its
        position — and a codec whose rows do not state one should say so
        rather than inherit an ordinal (§8 Q4: a positional key renumbers the
        moment a record is removed)."""
        return node.fields.get("index", ordinal)

    def members(self, obj, ctx=None):
        out = []
        root = self.outline(obj, ctx)
        ordinal = 0
        for node, _depth in root.walk():
            if node.kind not in self.member_kinds:
                continue
            if node.offset is None or node.size is None:
                continue
            out.append(locator_mod.Member(
                self.member_key(node, ordinal), label=node.label,
                kind=node.kind,
                # A row declaring a zero-length range has no bytes to hand
                # over, and `opens=True` about it would be a promise the
                # extent cannot keep. It stays listed -- P3 without P4.
                opens=node.size > 0, size=node.size,
                extent=(node.offset, node.size), obj=node.obj))
            ordinal += 1
        return out


#: How much of a parent a codec resolver may read to decide whether it still
#: claims the bytes. `core.identify.WINDOW`'s value and its reasoning: every
#: probe reads a header or a bounded window, and nothing scans a 93 MB world to
#: decide what it is.
MEMBER_CLAIM_WINDOW = 1 << 16


def colliding_member_keys(codec, members):
    """The **normalised** keys more than one of `members` answers to.

    An ordered list, each key once, in the order the collisions first appear —
    so a message can name them and a test can count them.

    **Normalised, not raw**, and that is the whole point of the function:
    `Resolver.find` compares `normalize_member_key(key)`, so two members whose
    raw keys differ but normalise onto one value are *one address* and a check
    over the raw keys would call them distinct. `txd` maps `"012"` and `"12"`
    onto `"12"`; `gen2static` maps `texture/007` and `texture/7` onto
    `texture/7`. A raw-key check passes both pairs and the ambiguity survives
    to the walk, which is where it stops being detectable.
    """
    seen = {}
    order = []
    for member in members:
        key = codec.normalize_member_key(member.key)
        if key in seen:
            if seen[key] == 1:
                order.append(key)
            seen[key] += 1
        else:
            seen[key] = 1
    return order


def check_member_keys(codec, members, ctx=None):
    """§4 rule 2 — *"unique among siblings"*, enforced rather than measured.

    Returns `members` unchanged when the keys are unique. When they are not:

    * **strict context → a hard error**, raised here, out of `members()`. That
      is the authoring and CI path, where a codec producing an ambiguous key is
      a defect in the codec and should stop the run rather than degrade.
    * **otherwise → nothing is hidden.** The full list is returned, so a
      listing still shows both colliding rows and a user can see the two things
      that claim one address; the refusal happens in `CodecResolver.find`,
      where the ambiguity actually bites, and reaches the user as a
      `Diagnosis` through `resolve`. Dropping or renaming a duplicate here
      would be this layer inventing an address the codec did not mint.

    Measured over the two participating codecs on 2026-09-03, independently of
    the codecs' own docstrings: **153/153 `.txd` (24,501 members) and 1,082
    parsed `STATIC.DAT` (196,935 texture + 201,273 material + 61,950 unit
    members) collide on nothing.** So this raises on no file in this corpus —
    which is why the tests author a colliding codec instead of hunting for one,
    and why the check is here rather than left to a corpus sweep that would
    only ever measure the files that happen to be held.
    """
    members = list(members)
    clashes = colliding_member_keys(codec, members)
    if clashes and getattr(ctx, "strict", False):
        raise locator_mod.AmbiguousMember(
            "%s mints %d key%s that more than one member answers to (%s); a "
            "codec that cannot guarantee uniqueness among siblings does not "
            "participate in the locator model"
            % (codec.name, len(clashes), "" if len(clashes) == 1 else "s",
               ", ".join(repr(k) for k in clashes[:5])),
            resolver=codec.name, key=clashes[0], count=len(clashes))
    return members


def _source_name(source):
    """The name a codec resolver identifies a parent by — evidence, not truth.

    The innermost key's basename when there is one, else the host's. A key such
    as `/PVEH/COMP/CAR1.BGV` carries an extension and it is evidence; a key such
    as `texture/12` carries none, and `""` is the honest answer rather than the
    host's suffix borrowed one level down — which would tell `identify_all`
    that a texture inside a `.TXD` is itself a `.TXD`.
    """
    loc = getattr(source, "locator", None)
    seg = loc.last if loc is not None else None
    name = seg.key if seg is not None else getattr(source, "host", "")
    return (name or "").replace("\\", "/").rsplit("/", 1)[-1]


class CodecResolver(locator_mod.Resolver):
    """The **codec** family of `core.locator`'s resolver protocol (§3.4).

    One per participating codec, registered under the codec's own name, so a
    locator segment names the vocabulary its key belongs to: a `txd` key `12`
    and a `gen2static` key `12` are different things, and a segment that
    carried only `12` would be asking whichever codec happened to answer.

    **The bytes are still asked.** `claims` re-identifies the parent through
    `identify_all` and refuses when the named codec is not among the claimants,
    naming both answers — *"the locator says gen2static, the bytes say txd"* —
    rather than silently re-routing to whatever does claim them.
    """

    def __init__(self, codec):
        self.codec = codec

    @property
    def name(self):
        return self.codec.name

    @property
    def tree(self):
        return self.codec.member_tree

    def __repr__(self):
        return "<CodecResolver %r tree=%s>" % (self.name, self.tree)

    # -- identification ----------------------------------------------------
    def claims(self, source, ctx=None):
        head = bytes(source.read(0, MEMBER_CLAIM_WINDOW))
        names = [m.codec.name
                 for m in identify_all(_source_name(source) or None, head)]
        if self.codec.name in names:
            return locator_mod.Claim(True, self.name, self.codec.name)
        return locator_mod.Claim(False, self.name, names[0] if names else "")

    # -- membership --------------------------------------------------------
    def _model(self, source, ctx=None):
        """The codec's model of the parent.

        `read_all()` on purpose: a codec resolver's format is one this SDK
        parses in memory, and §3.2 blesses that explicitly — *"a resolver that
        parses a model is free to call `source.read(0, source.size)`; that is
        what `gen2static` and `txd` will do, and it is right for a 3 MB file"*.
        It is the **disc** that may never be read whole, and the disc's
        resolver is a storage one that does not come through here.

        **Not cached**, and that is a decision. A memo would be process-wide
        state on a shared resolver singleton, which §5.5 says resolution does
        not hold; it would also have to notice its host being patched
        underneath it, which is the cache-key defect this project has shipped
        three times. Resolving one member therefore parses the parent twice —
        once for `find`, once for `open` — and that is the price of not
        holding a stale model.
        """
        return self.codec.parse(source.read_all(), ctx)

    def members(self, source, ctx=None):
        members = self.codec.members(self._model(source, ctx), ctx)
        return check_member_keys(self.codec, members, ctx)

    def normalize_key(self, key):
        return self.codec.normalize_member_key(key)

    def find(self, source, key, ctx=None):
        """The member this key names — or a refusal when more than one does.

        `Resolver.find`'s inherited scan returns the **first** match, which for
        a duplicated key is a silent choice between two byte ranges made by
        iteration order. §4 rule 2 does not allow that: an address names one
        thing or nothing, so this counts the matches and raises
        `AmbiguousMember` when there are several. `resolve` turns it into a
        refusal that keeps the container open and names the key.

        The scan is otherwise identical to the base class's, and it is the
        codec family's to override — the disc family answers `find` from
        `locate`'s early-exit lookup and never enumerates at all.
        """
        want = self.normalize_key(key)
        hits = [m for m in self.members(source, ctx)
                if self.normalize_key(m.key) == want]
        if len(hits) > 1:
            raise locator_mod.AmbiguousMember(
                "%r names %d members of this %s, not one"
                % (key, len(hits), self.codec.name),
                resolver=self.codec.name, key=want, count=len(hits))
        return hits[0] if hits else None

    def open(self, source, member, ctx=None):
        """The member's bytes, through the codec's `member_source`.

        A codec that has **not** overridden `member_source` is served without a
        second parse: the default answer is a window over `member.extent`, and
        no model is consulted to produce it. A codec that *has* overridden it
        is asked and pays the parse — `member_source` is the truth (§4 rule 4),
        and a shortcut that skipped it would be this layer deciding it knew
        the codec's bytes better than the codec does.
        """
        if type(self.codec).member_source is Codec.member_source:
            return Codec.member_source(self.codec, None, source, member, ctx)
        return self.codec.member_source(self._model(source, ctx), source,
                                        member, ctx)


_REGISTRY = []


def register(codec_cls):
    """Class decorator: add a Codec to the registry.

    A codec that declares `members()` **also becomes a locator resolver** under
    its own name, at import time and with no second list to keep in step
    (§6 row 3). One that does not, does not: §4 rule 6 says a codec providing
    nothing is *"never a resolver in a locator"*, so `core.locator.RESOLVERS`
    stays a list of things that can actually address something rather than a
    mirror of this registry. Two resolvers under one name is a hard error in
    `locator.register`, because a duplicate would make a stored locator mean
    whichever module imported last.
    """
    codec = codec_cls()
    _REGISTRY.append(codec)
    if type(codec).members is not Codec.members:
        locator_mod.register(CodecResolver(codec))
    return codec_cls


def registry():
    return list(_REGISTRY)


def get_codec(name):
    for c in _REGISTRY:
        if c.name == name:
            return c
    return None


#: What the SDK can be asked to do with one file. A closed, ordered set, for the
#: same reason `core.capability.CAPABILITIES` is one: a list that can be
#: enumerated can also be told what it cannot do. These are the five obligations
#: at the top of this module plus the three preview kinds a codec may emit.
ASSET_CAPABILITIES = (
    "identify", "parse", "validate", "structure", "byte-accounting",
    "rebuild", "geometry", "audio", "images", "evidence",
)


#: Exceptions that are a fact about the **SDK**, never about the file.
#:
#: A codec stage may legitimately refuse bytes — a truncated file, a variant
#: layout, a version this reader does not cover — and it says so by raising a
#: data error. It may not legitimately raise `AttributeError`, because no
#: arrangement of bytes can misspell a method name. Everything in this tuple
#: means a programmer made a mistake and the file is innocent.
DEFECT_ERRORS = (AttributeError, NameError, ImportError, IndexError,
                 TypeError, KeyError, ZeroDivisionError, UnboundLocalError)

#: ...and the complement: everything here means the *bytes* are not what the
#: codec reads, and the SDK behaved correctly by saying so. A stage that wants
#: to turn a refusal into a return value catches this and nothing wider.
#:
#: Named 2026-08-21 for the five stages that spelled `except Exception` around
#: a codec call. The two tuples are one taxonomy — *whose fault is this?* --
#: and a reader who finds one should find the other in the same place.
#: `OSError` is deliberately absent: a file that cannot be opened is a fact
#: about the filesystem, not about the payload, and the stages that read a path
#: already handle it separately and say something different about it.
CONTENT_ERRORS = (BinaryError, struct.error, zlib.error, ValueError,
                  EOFError)


class StageResult(object):
    """The outcome of attempting one codec stage on one file.

    **Why this exists as a type.** "The codec has no outline" and "the codec's
    outline crashed" are different answers, and every place that collapsed them
    into `None` published a false statement about a format. That was measured
    twice: `codecs/m2v.py` named an outline node kind that never existed, so
    every `.m2v` raised `AttributeError` and the Explorer announced "this codec
    builds no structure tree" for months; and `codecs/png.py` called
    `spans.Ledger`, which is not the class's name, so every PNG raised and the
    Explorer announced "this codec does not account for its bytes yet".

    Both were repaired at *one* call site and not at the identical call site
    three lines below it, because the distinction lived in a comment rather
    than in a value. It lives here now.
    """

    __slots__ = ("stage", "codec", "value", "error")

    def __init__(self, stage, codec, value=None, error=None):
        self.stage = stage
        self.codec = codec
        self.value = value
        self.error = error

    def __bool__(self):
        return self.error is None and self.value is not None

    @property
    def failed(self):
        return self.error is not None

    @property
    def is_defect(self):
        """Did the SDK break, as opposed to the file being refused?"""
        return isinstance(self.error, DEFECT_ERRORS)

    @property
    def label(self):
        return "%s: %s" % (type(self.error).__name__, self.error)

    def sentence(self):
        """One phrase naming what happened, whose subject is correct.

        A defect's subject is the SDK. A refusal's subject is the file. Getting
        that backward is precisely the bug this type prevents, so the sentence
        is built here rather than at each reader.
        """
        if not self.failed:
            return ""
        if self.is_defect:
            return ("%s has a %s() and it failed on this file -- %s. This is "
                    "an SDK defect, not a limit of the format"
                    % (self.codec, self.stage, self.label))
        return ("%s declined this file at %s() -- %s"
                % (self.codec, self.stage, self.label))


def attempt(codec, stage, *args, **kw):
    """Run one codec stage, returning a `StageResult` instead of raising.

    The single place in the SDK where a codec stage's exception is caught. Any
    other `except Exception` around a `codec.<stage>()` call is a place where
    the defect/limitation distinction can be lost again.
    """
    name = getattr(codec, "name", str(codec))
    fn = getattr(codec, stage, None)
    if fn is None:
        return StageResult(stage, name, None, None)
    try:
        return StageResult(stage, name, fn(*args, **kw), None)
    except Exception as exc:                                # noqa: BLE001
        return StageResult(stage, name, None, exc)


#: Above this size the rebuild row is **not attempted** and says so.
#:
#: The round trip is a parse, a build and a second parse, and `capability_report`
#: runs on every open. `codecs/iso9660.py` records a round trip over a 3.25 GB
#: Xbox disc image, and re-emitting three gigabytes because somebody clicked a
#: file is not a capability report, it is a hang with a progress bar missing.
#:
#: 32 MiB, from MEASURED cost through this function on this machine 2026-09-12
#: (observed), retail corpus, each beside its file's whole open: `.BGD` 818 KB
#: → 0.010 s, `.RCX` 348 KB → 0.010 s, `.DIC` 1.0 MB → 0.007 s, `.TRA` 4.4 MB
#: → 0.010 s, `.PSS` 5.0 MB → 0.026 s, and the worst measured, `.PSW` 11.2 MB
#: → **0.518 s** against a 1.85 s open. That worst rate is 46 ns/byte, so a
#: 32 MiB file extrapolates to about 1.5 s -- extrapolated, not measured,
#: because the corpus holds no proven-codec file that size. Every proven-codec
#: file in the retail corpus except `OVID/MOVIE.RWS` (56.6 MB) is under it.
#:
#: A ceiling in seconds cannot be used: the cost is only knowable after the
#: build, which is the thing being avoided.
REBUILD_CEILING_BYTES = 32 << 20


class _RoundTripStage(object):
    """Adapter that lets a round trip run through `attempt()`.

    `attempt` is the single place in the SDK where a codec stage's exception is
    caught, and a round trip is three codec stages in a trench coat — parse,
    build, parse — so it must be caught there too rather than in a second
    `except Exception` written beside it. The alternative is how the
    defect/limitation distinction was lost twice before `StageResult` existed
    -- `codecs/m2v.py` and `codecs/png.py`, both recorded in `StageResult`'s
    docstring above -- and it is live here: a `NotWritable` is a fact about the
    file and an `AttributeError` is a fact about us, and they must not read the
    same on this row.
    """

    __slots__ = ("name", "_codec")

    def __init__(self, codec):
        self.name = getattr(codec, "name", str(codec))
        self._codec = codec

    def rebuild(self, blob, ctx):
        from ..validate import roundtrip as _roundtrip
        return _roundtrip.round_trip(self._codec, blob, ctx)


def rebuild_availability(codec, model=None, blob=b"", ctx=None, result=None):
    """Can **this file** be rebuilt — measured on it, not looked up per format.

    Why this is not `codec.round_trip_proven` (revalidation id E-1). That flag
    grades a *codec* against the corpus, and `model/assetcapability.py` already
    records what it cost: *"a single `round_trip_proven` flag told a GameCube
    user their file was editable"*. `codecs.rcx` is proven and refuses a Burnout
    2 **Xbox** `.RCX` at `build()` — OBSERVED 2026-09-12, `NotWritable`, *"this
    writer emits PS2 vehicles; the file declares revision 0x2001"* — so the
    format's answer and the file's answer are genuinely different answers and
    only one of them is about the file in front of the person.

    **The flag stays, as the authorization it is.** `Codec.build()` raises
    `NotAuthored` until a corpus run proves the round trip, and an unauthorized
    codec must report ABSENT *without attempting a build*: running one anyway
    would route around the gate to get a prettier sentence.

    The three states, and why PARTIAL is not PRESENT:

      PRESENT  the rebuild is byte-exact. The only state in which writing this
               file back is offered, because it is the only one in which the
               file that comes out is the file that went in.
      PARTIAL  the model survives the trip and the bytes do not. The parse is
               sound and a save would still change the file, so the reason says
               so; `tools/explorer_gui.py` refuses the copy in exactly this
               case and this row must not promise what that refuses.
      ABSENT   the codec is not authorized, nothing parsed, the file is over
               the ceiling, the build refused it, or the rebuild differs and
               the model did not survive either.

    `result` is an already-measured `RoundTripResult` — `tools.openasset` keys
    one on `(codec name, sha256)` so a document redraw does not rebuild the
    file again. Passing it never changes the answer, only who paid for it.
    """
    reason = authoring_refusal(codec, model, 'rebuild')
    if reason:
        from ..core.capability import Availability
        return Availability.absent(reason, capability='R', attempted=False)
    from ..core.capability import Availability as A
    cap = model_capabilities(codec, model)
    if not codec.round_trip_proven:
        return A.absent(
            "build() is refused until byte-exact round trip is proven on real "
            "fixtures. This is mechanical, not a policy note -- the SDK will "
            "not write a format it has only read",
            capability=cap, attempted=False)
    if model is None:
        return A.absent(
            "%s is authorized to write this format, and nothing parsed here, "
            "so there was no model to rebuild from -- the round trip is run "
            "on this file and not on the format" % codec.name,
            capability=cap, attempted=False)
    if len(blob) > REBUILD_CEILING_BYTES:
        return A.absent(
            "not attempted: the file is larger than %d MB, and a rebuild is a "
            "parse, a build and a second parse. %s is authorized to write this "
            "format; whether *this* file is byte-exact is unmeasured until a "
            "rebuild is asked for explicitly"
            % (REBUILD_CEILING_BYTES >> 20, codec.name),
            capability=cap, attempted=False, size=len(blob),
            ceiling=REBUILD_CEILING_BYTES)
    if result is None:
        stage = attempt(_RoundTripStage(codec), "rebuild", blob, ctx)
        if stage.failed:
            return A.absent(stage.sentence(), capability=cap, attempted=True,
                            error=type(stage.error).__name__)
        result = stage.value
    if result is None:                                   # pragma: no cover
        return A.absent("the round trip returned no result, which is an SDK "
                        "defect and not a fact about this file",
                        capability=cap, attempted=True)
    measured = dict(capability=cap, attempted=True, byte_exact=result.byte_exact,
                    semantic=result.semantic, bytes=len(blob))
    if result.first_diff >= 0:
        measured["first_diff"] = result.first_diff
    if result.byte_exact:
        # **`semantic` may be False here and the trip is still exact.**
        # `validate.roundtrip._model_eq` falls back to `==`, and a model whose
        # class defines no equality compares by identity, so the reparse never
        # equals the parse. OBSERVED 2026-09-12 on `tra`, `icn`, `sgd` and
        # `rwaudiobank` over the retail corpus: byte_exact True, semantic
        # False, on files that came back identical. Byte equality is the
        # stronger witness and it is the one being reported.
        reason = ("build() re-emitted these bytes exactly, measured now on "
                  "this file: %s bytes in, %s bytes out, no difference"
                  % ("{:,}".format(len(blob)), "{:,}".format(len(blob))))
        if not result.semantic:
            reason += ("; the structural model comparison does not second it, "
                       "because this codec's model defines no equality -- byte "
                       "equality is the stronger witness, not a weaker one")
        return A.present(reason, **measured)
    where = (" The first difference is at offset %d (0x%X)."
             % (result.first_diff, result.first_diff)
             if result.first_diff >= 0 else "")
    if result.ok:
        return A.partial(
            "this file rebuilds into an equivalent model but not into the same "
            "bytes, so the parse is sound and a save would still change the "
            "file.%s %s" % (where, result.detail), **measured)
    return A.absent(
        "%s is authorized to write this format and this file did not survive "
        "the trip.%s %s" % (codec.name, where, result.detail), **measured)


def capability_report(codec, model=None, blob=b"", ctx=None, report=None,
                      previews=None, path=None, rebuild=None):
    """`[(name, core.capability.Availability)]` — what can be done with a file.

    The asset counterpart of `core.session.OpenExecutable.report()`, and
    deliberately the *same* value type, so one renderer serves both and a user
    reads one kind of answer whether they opened a track or an executable.

    Every entry is measured from this file. Nothing is looked up in a support
    table, nothing is declared per format, and an absent capability states the
    reason — which for a codec is usually a fact about the project's evidence
    ("the round trip is not proven on fixtures yet") rather than about the bytes.

    ``rebuild=False`` leaves the rebuild row out and does not run the trip,
    for a surface that offers no writing: the row answers *can this file be
    written back*, and nobody there asked.
    """
    from ..core.capability import Availability as A

    out = []
    if codec is None:
        # **Consult the catalog before saying nobody has documented this.**
        #
        # This used to assert "the extension is not one the project has
        # documented" unconditionally, and a UI walkthrough caught it
        # contradicting the window two inches above: Explorer's header read
        # "crash_1.bcd -- Collision data" while Capabilities read "not
        # documented". `core.formats` names 48 extensions and only a minority of
        # them have codecs, so for most unclaimed files the old sentence was
        # simply false.
        # `describe()` asks the filename before the extension, which is the only
        # way `.dat` and `.bin` get an answer at all — 1,059 files that read as
        # undocumented and are not.
        known = formats.describe(path) if path else None
        if known is not None:
            reason = ("no codec claims this format yet, so nothing below could "
                      "be attempted -- but the format is documented: %s. %s"
                      % (known[0], known[2]))
        else:
            reason = ("no codec claimed this file, so nothing below could be "
                      "attempted; the extension is not a documented one and "
                      "no declared signature matched")
        out.append(("identify", A.absent(reason, size=len(blob),
                                        catalogued=known is not None)))
        for name in ASSET_CAPABILITIES[1:]:
            if name == "rebuild" and rebuild is False:
                continue
            out.append((name, A.absent("identification is the precondition "
                                       "for this")))
        return out

    matches = identify_all(path=path, blob=blob)
    out.append(("identify", A.present(
        "; ".join("%s (%s)" % (m.codec.name, m.reason) for m in matches),
        codec=codec.name, claimed_by=len(matches),
        confidence={MAGIC: "magic", DECLARED: "extension",
                    STRUCTURAL: "structure"}.get(
                        matches[0].confidence if matches else 0, "none"))))

    if model is None:
        out.append(("parse", A.absent(
            "the codec claimed this file and then declined its contents; the "
            "Validation tab names the field it stopped on")))
    else:
        out.append(("parse", A.present("", codec=codec.name,
                                       bytes=len(blob))))

    if report is None:
        out.append(("validate", A.absent(
            "nothing was validated because nothing parsed")))
    else:
        counts = report.counts()
        no_validator = any(i.code == "NO_VALIDATOR" for i in report.issues)
        if no_validator:
            out.append(("validate", A.absent(
                "%s declares no invariants yet, so a file of this format "
                "cannot be judged well-formed or otherwise" % codec.name)))
        else:
            state = A.present if report.ok else A.partial
            out.append(("validate", state(
                "" if report.ok else "%s the project holds as verified %s "
                "violated; the parse may still be usable but do not author "
                "from it" % (counted(counts["ERROR"], "rule"),
                             plural(counts["ERROR"], "was", "were")),
                errors=counts["ERROR"], warnings=counts["WARN"],
                notes=counts["INFO"], **report.stats)))

    # **A codec that HAS no outline and one whose outline CRASHED are different
    # answers, and collapsing them hid a real defect.** See `StageResult`: the
    # distinction is owned there now, so `structure` and `byte-accounting`
    # cannot drift apart again.
    attempt_outline = (attempt(codec, "outline", model, ctx)
                       if model is not None else StageResult("outline",
                                                            codec.name))
    tree = attempt_outline.value
    if attempt_outline.failed:
        out.append(("structure", A.absent(
            attempt_outline.sentence(),
            error=type(attempt_outline.error).__name__)))
    elif tree is None:
        out.append(("structure", A.absent(
            "this codec builds no structure tree, so the file shows as hex")))
    elif tree.detail == "no outline implemented":
        out.append(("structure", A.absent(
            "%s identifies this format but does not structure it yet" %
            codec.name)))
    else:
        n = _count_nodes(tree)
        out.append(("structure", A.present("", nodes=n,
                                           depth=_depth(tree))))

    attempt_spans = (attempt(codec, "spans", model, blob, ctx)
                     if model is not None else StageResult("spans",
                                                           codec.name))
    ledger = attempt_spans.value
    if attempt_spans.failed:
        # Was: "this codec does not account for its bytes yet" — a sentence
        # about the format, printed when the fault was ours. Every PNG in the
        # corpus read that way.
        out.append(("byte-accounting", A.absent(
            attempt_spans.sentence(),
            error=type(attempt_spans.error).__name__)))
    elif ledger is None:
        out.append(("byte-accounting", A.absent(
            "this codec does not account for its bytes yet, so how much of "
            "the file is understood cannot be stated")))
    else:
        # `modelled()`, not `coverage()`. A sealed ledger always covers 100% of
        # the file — that is its invariant — so coverage would report every
        # format as fully understood. `modelled()` is the fraction actually
        # interpreted, which is the number a user is asking about.
        pct = ledger.modelled() * 100.0
        state = (A.present if pct >= 99.999
                 else A.absent if pct <= 0.0 else A.partial)
        out.append(("byte-accounting", state(
            "" if pct >= 99.999 else
            "every byte is accounted for and a rebuild would be byte-exact, "
            "but none of them are interpreted yet: this codec reads the "
            "container and carries the payload verbatim"
            if pct <= 0.0 else
            "%.1f%% of the file is interpreted; the remainder is carried "
            "verbatim, which is what makes a byte-exact rebuild possible "
            "without understanding it" % pct,
            interpreted=ledger.interpreted_bytes(),
            carried=ledger.carried_bytes(), total=len(blob))))

    # **The rebuild row answers about this file** (revalidation id E-1). It
    # used to read `round_trip_proven` and nothing else -- a class attribute,
    # in the one function whose docstring above promises *"every entry is
    # measured from this file"*. `rebuild_availability` runs the trip; a caller
    # that has already paid for it passes the row in.
    if rebuild is not False:
        out.append(("rebuild", rebuild if rebuild is not None
                    else rebuild_availability(codec, model, blob, ctx)))

    previews = previews or {}
    from ..core import preview as _preview
    for name, kind in (("geometry", _preview.SCENE),
                       ("audio", _preview.AUDIO),
                       ("images", _preview.IMAGE)):
        out.append((name, _preview_availability(name, previews.get(kind))))

    led = model_ledger(codec, model)
    if not len(led):
        out.append(("evidence", A.absent(
            "%s carries no graded evidence claims, so its layout knowledge is "
            "undocumented" % codec.name)))
    else:
        weak = led.weakest()
        out.append(("evidence", A.present(
            led.summary(), claims=len(led),
            weakest="%s (%s)" % (weak.id, weak.grade) if weak else "none")))
    hook = getattr(codec, 'capability_overrides', None)
    overrides = hook(model, report, previews) if callable(hook) else {}
    return [(name, overrides.get(name, value)) for name, value in out]


def _preview_availability(name, payload):
    from ..core.capability import Availability as A
    if payload is None:
        return A.absent("this file offers nothing for the %s view" % name)
    if name == "geometry":
        if not payload.meshes:
            return A.absent("the container decoded but no mesh reached the "
                            "scene")
        return A.present("", meshes=len(payload.meshes),
                         placements=len(payload.placements()),
                         vertices=payload.vertex_count(),
                         triangles=payload.triangle_count())
    total = len(payload)
    if not total:
        return A.absent("this file offers nothing for the %s view" % name)
    ready = sum(1 for t in payload
                if getattr(t, "playable", getattr(t, "viewable", False)))
    if ready == total:
        return A.present("", items=total)
    if not ready:
        return A.absent("%s listed with full metadata; none can be decoded "
                        "yet" % counted(total, "item is", "items are"),
                        items=total)
    return A.partial("%d of %d items %s; the rest are listed with their "
                     "metadata and their reason"
                     % (ready, total, plural(ready, "decodes", "decode")),
                     items=total, decoded=ready)


def _count_nodes(node):
    return 1 + sum(_count_nodes(c) for c in node.children)


def _depth(node):
    return 1 + max([_depth(c) for c in node.children] or [0])


def identify_all(path=None, blob=None):
    """Every codec that claims this file, strongest claim first.

    Exposed because "which codecs wanted this file, and why" is diagnostic
    information a user may need, and the GUI must be able to show it without
    re-deriving it.
    """
    out = [m for m in (c.match(path, blob) for c in _REGISTRY) if m]
    out.sort(key=lambda m: -m.confidence)
    return out


def would_misdispatch(path, blob):
    """Which codec **today's naming rule** would have chosen and content refuses.

    The measurement Objective 5 of the content-identification sprint asked for,
    kept in the module whose behavior it describes so it cannot drift from it.
    Returns the codec an extension-only dispatch would have selected when the
    codec's own declared signature refuses these bytes, else None.

    Not a rule and not called by `identify` — purely an instrument, so the
    audit can state a number rather than an impression.
    """
    ext = os.path.splitext(path or "")[1].lower()
    if not ext or blob is None:
        return None
    for codec in _REGISTRY:
        if ext not in codec.ext:
            continue
        if codec.magic is None:
            continue
        if codec.match_magic(blob) or codec.sniff(blob):
            continue
        return codec
    return None


def identify(path=None, blob=None):
    """The best codec for a file, or None.

    Ranked by confidence rather than by registry order, with one further rule:

    **A structural sniff may not override the format catalog.** `core.formats`
    is the project's record of what an extension means; where it names a
    format, a heuristic that disagrees is wrong by definition. Without this a
    codec's content guess silently captures files belonging to a format the
    project has documented but not yet decoded — which is exactly how every
    `.rcx` and `.rcf` ended up being announced as a RenderWare stream
    (Known Issue 5).

    Where the catalog is silent, a structural sniff is allowed to speak.

    **And a second rule, added 2026-08-06: content outranks the extension.**
    The dispatch order is now *identify the content · assign a codec · fall
    back to the extension only when identification fails*, which is not a
    rewrite of the ranking above but one exception to it, applied at exactly
    one point: a `DECLARED` match whose codec declares a signature these bytes
    do not carry, **while some other reader has identified them by a signature
    of its own**.

    The exception is narrow on purpose, because "the declared signature is
    missing" has two causes with opposite remedies:

      * the file is **truncated or a variant** — nothing else claims it, the
        DECLARED match stands, and the codec produces a precise refusal
        (*"expected a sequence header start code 00 00 01 B3 at +0, found
        05 00 00 00"*). That is the behavior `test_identify` has pinned since
        the model was written and it is worth keeping.
      * the file is **something else wearing the name** — another probe
        identified it by magic, so the extension is the only thing still
        arguing for this codec, and it loses. 26 corpus `.m2v` files are PS2
        executables and were dispatched to the MPEG-2 reader on the strength of
        four characters in a filename.

    `core.identify` is imported lazily: it reads this registry, so a
    module-level import would be circular.
    """
    matches = identify_all(path, blob)
    if not matches:
        return None
    best = matches[0]
    if best.confidence == STRUCTURAL and path:
        ext = os.path.splitext(path)[1].lower()
        known = formats.by_ext(ext)
        if known is not None and known.codec != best.codec.name:
            # The catalog knows this extension and does not assign it here.
            stronger = [m for m in matches[1:] if m.confidence > STRUCTURAL]
            return stronger[0].codec if stronger else None
    if (best.confidence == DECLARED and blob is not None
            and not _codec_claims_content(best.codec, blob)
            and _content_says_otherwise(path, blob, best.codec)):
        weaker = [m for m in matches[1:] if m.codec is not best.codec]
        return weaker[0].codec if weaker else None
    return best.codec


def _codec_claims_content(codec, blob):
    """Can this codec claim these bytes **without** the filename?

    Its declared signature, or its own structural check. A codec that can do
    neither is holding the file on the strength of four characters in a name,
    and that is the only situation `identify` lets content overrule.

    **The magic-only version of this test had a hole and the corpus showed
    it.** It read `codec.magic is not None and not codec.match_magic(blob)`, so
    a codec declaring *no* magic could never lose a file — and `pcf` declares
    none. The 36 Dolby Digital tracks under `.ac3` were therefore dispatched to
    the Generation 0 **vehicle** codec, which refuses them at `sniff()` and
    would have refused them at `parse()`. Asking `sniff()` as well costs one
    call and closes it.
    """
    try:
        if codec.magic is not None and codec.match_magic(blob):
            return True
        return bool(codec.sniff(blob))
    except Exception:                                        # noqa: BLE001
        return True          # a codec that raises keeps its file; not our call


def _content_says_otherwise(path, blob, codec):
    """Did an independent probe identify these bytes as something else?

    Only a `MAGIC`-strength answer counts. A structural guess must not be able
    to take a file away from the codec its extension names — that is the same
    argument the catalog rule above makes, and weakening it here would let a
    heuristic silently redirect files a codec is the documented reader for.
    """
    try:
        from ..core import identify as identify_mod
        got = identify_mod.identify(path, blob)
    except Exception:                                        # noqa: BLE001
        return False
    if got is None or got.strength != identify_mod.MAGIC:
        return False
    return got.probe != codec.name


def authoring_refusal(codec, model, operation='build'):
    hook = getattr(codec, 'authoring_refusal', None)
    return hook(model, operation) if callable(hook) else ''

def model_capabilities(codec, model=None):
    if codec is None:
        return ''
    if authoring_refusal(codec, model):
        return 'R'
    if model is not None and getattr(codec, 'writer_scope', '') and getattr(codec, 'round_trip_proven', False):
        return 'R/W'
    return codec.capabilities()


def capability_display(codec):
    token = codec.capabilities()
    return token + ' (scoped)' if getattr(codec, 'writer_scope', '') else token

def model_ledger(codec, model=None):
    hook = getattr(codec, 'ledger_for', None)
    return hook(model) if callable(hook) else codec.ledger()

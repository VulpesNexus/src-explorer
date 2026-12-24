r"""
srcsdk.model.texturecapability — what can be done with the textures in **one
file**, and the registry that answers it.

    answer = texturecapability.of(path)
    answer.can(EXPORT)          # True
    answer.why(WRITE_BACK)      # "" or the sentence to print
    answer.slots                # one per raster, with its own verdict

Why this exists
---------------
A window asked *"can I edit this file's textures?"* by looking at the
extension. `tools.textures` already refused to let a frontend do that once --
`editable_images` exists precisely so a panel does not restate `CONTAINERS` --
but the answer it gives is a dict, so a surface that wanted to know *which*
verb was available, or *why* one was not, had nowhere to ask and went back to
guessing. It could not say that a `.bgv`'s palettes are writable while its
extent is not.

So this is the per-**file** texture answer, in the same shape
`model.assetcapability` gives the per-file format answer: a set of verbs, each
an `Answer(ok, why)`, and **a false answer must carry a reason**. It measures
nothing itself. A provider fills it in from what its own codec has already
established, exactly as a codec fills in a `Capability`.

The registry is the point
-------------------------
Providers are **registered**, not branched on. Adding a texture-bearing
container is `register_texture_provider()` in the codec that owns that format,
listed once in `srcsdk.codecs.install()` — no edit here, and no edit in any
window.
`tests/test_texturecapability.py::TestANewContainerNeedsNoEditAnywhere` proves
that with a container this SDK has never heard of.

This registry is also the **one owner** of *"which extensions have a texture
route"*: `tools.textures.CONTAINERS` is a view over it rather than a second
list, and `tools.textures.ELSEWHERE` keeps only the extensions nothing claims
(RC-T3).

The verbs, and why they are these
---------------------------------
They are the questions a modder asks in the order they ask them, and each can
genuinely be the first `no`:

============  ================================================================
EXPORT        the pixels come out as something an image editor opens
EDIT_PIXELS   an edited plane can go back in
EDIT_PALETTE  an edited palette can go back in
RESIZE        the extent, depth or palette count can change
WRITE_BACK    a new file carrying the edit will be written
ROUND_TRIP    exporting and re-importing unedited changes nothing at all
============  ================================================================

`EDIT_PIXELS` and `EDIT_PALETTE` are apart because a `.bgv` separates them in
practice: its palettes are the car's selectable colors and `model.vehiclepaint`
has a semantic writer for them, while its plane is artwork and had none. A
single "editable" flag cannot say that, and the sentence a user was shown --
*"its color schemes are editable and its pixels are not"* — is exactly the
distinction this pair makes machine-readable.

`RESIZE` is a verb rather than a footnote because it is **false everywhere**,
for a stated reason: a PS2 raster's extent is declared in the record, in the
GIF packet beside it and in that packet's `TRXREG`, and its neighbors are
addressed by absolute offset. Changing it is a relayout of the containing file
(T120). A surface that knows this is false can say so *before* a person spends
an hour resizing a PNG.

Stdlib-only.
"""
import collections
import os

from ..core import atomicwrite
from . import assetcapability as cap_mod
from . import texture as texture_mod
from . import textureedit as te

#: The verbs. Display order is the order a person meets them in.
EXPORT = "export"
EDIT_PIXELS = "edit_pixels"
EDIT_PALETTE = "edit_palette"
RESIZE = "resize"
WRITE_BACK = "write_back"
ROUND_TRIP = "round_trip"

VERBS = (EXPORT, EDIT_PIXELS, EDIT_PALETTE, RESIZE, WRITE_BACK, ROUND_TRIP)

#: What an applied edit *changed*, re-exported from the planner. `EDIT_PIXELS`
#: and `EDIT_PALETTE` say what a file allows and these say what a person's edit
#: actually moved, which is the same split seen after the fact: a surface that
#: asks the registry for its verbs asks it for these too, rather than spelling
#: a second set of words for the two outcomes. RC-T2.
PIXELS = te.PIXELS
PALETTE = te.PALETTE
PAINT = te.PAINT
DOMAINS = te.DOMAINS

#: What each verb means, in a sentence a modder can read. Surfaces render
#: these; nothing restates them, so there is one wording to keep true.
VERB_MEANING = collections.OrderedDict([
    (EXPORT, "the textures come out as files an image editor opens"),
    (EDIT_PIXELS, "an edited picture can go back into the game file"),
    (EDIT_PALETTE, "an edited palette can go back into the game file"),
    (RESIZE, "the size, bit depth or palette count can be changed"),
    (WRITE_BACK, "a new file carrying the edit will be written"),
    (ROUND_TRIP, "exporting and re-importing unedited changes nothing at all"),
])

#: The one reason `RESIZE` is false, everywhere, on every container this SDK
#: writes. Stated once because it is one fact about the PS2 raster layout.
NO_RESIZE = ("a PS2 raster's size and bit depth are declared in the record, in "
             "the GS transfer packet beside it and in that packet's own "
             "extent, and the data after it is addressed by absolute offset. "
             "Changing any of them is a relayout of the whole containing file "
             "and not a substitution, so keep each exported file's size "
             "and bit depth exactly as it came out")

#: How a raster becomes an editable file and back: an indexed PNG carrying the
#: game's own palette in `PLTE` + `tRNS` and the RenderWare scalars in `tEXt`.
#: One sentence, shown by every surface, so the containers cannot come to
#: describe the same carrier differently.
CARRIER = ("one indexed PNG per texture, carrying the game's own palette. Any "
           "image editor opens it; keep the size and the bit depth and it goes "
           "straight back in")


class Slot(collections.namedtuple(
        "Slot", "name width height depth entries schemes editable why")):
    """One raster in the file, and whether *this* one can go back.

    `schemes` is how many palettes share the plane — 1 for a track texture and
    up to 8 for a car, where they are the selectable colors. It is here rather
    than derived by a surface because a panel that counted PNGs would report a
    car's eight colors as eight textures.
    """

    __slots__ = ()

    @property
    def size(self):
        return "%dx%d" % (self.width, self.height) if self.width else "—"

    @property
    def depth_label(self):
        """Said in colors, because that is what a person editing a palette is
        about to run out of. The count is `model.texture.CLUT_ENTRIES`'s, not
        a second table of the same fact."""
        entries = texture_mod.CLUT_ENTRIES.get(self.depth)
        if entries:
            return "%d bpp · %d colors" % (self.depth, entries)
        return "%d bpp" % self.depth if self.depth else ""


class TextureCapability(object):
    """What this SDK can do with one file's textures. Built by a provider."""

    __slots__ = ("path", "container", "owner", "_grants", "slots", "note")

    def __init__(self, path, container="", owner="", note=""):
        self.path = path
        #: The provider's word for the kind of file — `"world"`,
        #: `"dictionary"`, `"vehicle"`.
        self.container = container
        #: Which module owns the container's storage, named so a reader can go
        #: and check. Not shown by default.
        self.owner = owner
        self._grants = collections.OrderedDict(
            (v, cap_mod.Answer(False, "")) for v in VERBS)
        self.slots = ()
        self.note = note

    # -- filling in --------------------------------------------------------
    def grant(self, verb, ok, why=""):
        if verb not in self._grants:
            raise KeyError("%r is not a texture verb; the verbs are %s"
                           % (verb, ", ".join(VERBS)))
        if not ok and not why:
            raise ValueError(
                "%r was refused with no reason. A surface that prints "
                "'unsupported' and stops is the state this module exists to "
                "abolish" % verb)
        self._grants[verb] = cap_mod.Answer(bool(ok), "" if ok else why)
        return self

    def refuse_all(self, why):
        """Every verb false, one reason. The whole-file `no`."""
        for verb in VERBS:
            self._grants[verb] = cap_mod.Answer(False, why)
        return self

    # -- reading -----------------------------------------------------------
    def can(self, verb):
        return self._grants[verb].ok

    def why(self, verb):
        return self._grants[verb].why

    def answer(self, verb):
        return self._grants[verb]

    @property
    def grants(self):
        return collections.OrderedDict(self._grants)

    @property
    def any(self):
        """Is there anything at all to do here?"""
        return any(a.ok for a in self._grants.values())

    @property
    def editable(self):
        """The one question the old `editable_images` answered, kept."""
        return self.can(EDIT_PIXELS) or self.can(EDIT_PALETTE)

    @property
    def count(self):
        return sum(1 for s in self.slots if s.editable)

    @property
    def reason(self):
        """Why nothing can be done, or `""`. The first refusal that has one.

        `EXPORT` first, deliberately: when a file cannot even be looked at,
        that is the sentence to show, and the downstream verbs' reasons are
        consequences of it rather than separate facts.
        """
        for verb in (EXPORT, WRITE_BACK, EDIT_PIXELS, EDIT_PALETTE):
            answer = self._grants[verb]
            if not answer.ok and answer.why:
                return answer.why
        return ""

    @property
    def problems(self):
        """Verbs refused with no reason. Should always be empty; a test says so
        for every provider, because the constructor cannot catch a grant that
        was never made."""
        return tuple(v for v, a in self._grants.items()
                     if not a.ok and not a.why)

    def __repr__(self):
        return "TextureCapability(%s, %d slot(s), %s)" % (
            self.container or "?", len(self.slots),
            "+".join(v for v in VERBS if self._grants[v].ok) or "nothing")


# ---- the registry -----------------------------------------------------------
class Provider(collections.namedtuple(
        "Provider", "name extensions capability images plan write owner "
                    "container codecs")):
    """One texture-bearing container, and what a surface needs from it.

    * `capability(path)`  -> `TextureCapability`
    * `images(path)`      -> `{name: Image}` for editing, or `{}`
    * `plan(path, images)`-> `(blob, textureedit.Plan)`, writing nothing
    * `write(path, images, outpath)` -> `(Plan, bytes written or None)`
    * `owner`             -> the module a reader should go and check
    * `container(path)`   -> `(blob, [RasterSite])`, or **None** when this
      format has no flat site list. A `.bgv` is the None case and that is a
      fact about the format, not a shortfall: a car is one index plane with N
      palettes over it at declared origins, which no list of independent sites
      can describe.
    * `codecs`            -> codec names (`codecs.base.Codec.name`) whose
      files this provider writes, **keyed on what the file is** rather than
      on its extension. A Generation 2/3 `STATIC.DAT` shares `.dat` with a
      `STREAMED.DAT`, a `PROPINST.DAT`, an `ENVIRO.DAT` and a dozen other
      formats, so an extension key would claim all of them or none; the codec
      that identified the bytes is the only key that names the format. Empty
      for an extension-keyed provider. Added 2026-10-24.

    `plan` and `write` are separate because a refusal has to be able to arrive
    *before* a file is written, which is the rule `tools.textures` already
    follows with `destination_refusal`.
    """

    __slots__ = ()

    def __new__(cls, name, extensions, capability, images, plan, write, owner,
                container=None, codecs=()):
        return super(Provider, cls).__new__(
            cls, name, extensions, capability, images, plan, write, owner,
            container, tuple(codecs))


_PROVIDERS = collections.OrderedDict()

#: `{codec name: Provider}` — the content-keyed half of the registry. Asked
#: only when no extension claims the path (`provider_for`), so every
#: extension-keyed answer is exactly what it was before this existed.
_BY_CODEC = collections.OrderedDict()


def register(provider):
    """Add a container. Called by the codec that owns the format, never here.

    A second provider for the same extension is refused rather than allowed to
    win: two answers to *"can this file be edited?"* is the defect this module
    exists to prevent, and discovering it at registration time beats
    discovering it when a user's edit goes to the wrong writer. The same rule
    holds for a codec name.
    """
    for ext in provider.extensions:
        held = _PROVIDERS.get(ext.lower())
        if held is not None and held.name != provider.name:
            raise ValueError(
                "%s is already provided by %r and %r claims it too; one "
                "extension cannot have two writers"
                % (ext, held.name, provider.name))
    for codec in provider.codecs:
        held = _BY_CODEC.get(codec)
        if held is not None and held.name != provider.name:
            raise ValueError(
                "files the %s reader claims are already provided by %r and %r "
                "claims them too; one kind of file cannot have two writers"
                % (codec, held.name, provider.name))
    for ext in provider.extensions:
        _PROVIDERS[ext.lower()] = provider
    for codec in provider.codecs:
        _BY_CODEC[codec] = provider
    _CLAIMED.clear()
    return provider


def provider_for_extension(ext):
    """The provider that claims `ext` (with its dot), or None."""
    return _PROVIDERS.get((ext or "").lower())


def provider_for_codec(name):
    """The provider that writes files the codec `name` claims, or None."""
    return _BY_CODEC.get(name or "")


def provider_for(path):
    """The provider that claims `path`, or None.

    **The extension first, then the content.** An extension a provider
    claims answers as it always has. Otherwise, when some provider is keyed
    on a codec, the bytes are identified the way the Explorer identifies an
    opened file (`codecs.base.identify` over `core.openable.read`, as
    `tools.openasset.OpenAsset` does) and the codec that claims them names
    the provider — so a `STATIC.DAT` and a `STREAMED.DAT` beside it get
    different answers although both end in `.dat`.
    """
    provider = provider_for_extension(os.path.splitext(path or "")[1])
    if provider is not None or not _BY_CODEC:
        return provider
    return provider_for_codec(claimed_by(path))


#: `{(path, size, mtime_ns): codec name}` — `provider_for` is asked several
#: times per user action (capability, export, apply), and identification
#: reads the file. A changed file has a new key. Cleared on `register`.
_CLAIMED = collections.OrderedDict()
_CLAIMED_MAX = 64


def claimed_by(path):
    """The name of the codec that claims the file at `path`, or `""`.

    Never raises: a path that cannot be read is claimed by nothing.
    Imported inside the call: `codecs` imports this module to register its
    providers, so a module-scope import would be a cycle.
    """
    key = None
    try:
        st = os.stat(path)
        key = (os.path.normcase(os.path.abspath(path)), st.st_size,
               st.st_mtime_ns)
    except (OSError, TypeError, ValueError):
        pass                       # a disc locator: identified, not cached
    if key is not None and key in _CLAIMED:
        return _CLAIMED[key]
    name = ""
    try:
        from ..codecs import base as codec_base
        from ..core import openable
        got = openable.read(path)
        if not got.problem:
            codec = codec_base.identify(path=path, blob=got.blob)
            name = codec.name if codec is not None else ""
    except Exception:                                        # noqa: BLE001
        name = ""
    if key is not None:
        _CLAIMED[key] = name
        while len(_CLAIMED) > _CLAIMED_MAX:
            _CLAIMED.popitem(last=False)
    return name


def providers():
    """Every registered provider, once each, in registration order."""
    seen, out = set(), []
    for provider in tuple(_PROVIDERS.values()) + tuple(_BY_CODEC.values()):
        if provider.name not in seen:
            seen.add(provider.name)
            out.append(provider)
    return tuple(out)


def extensions():
    """Every extension some provider claims."""
    return tuple(sorted(_PROVIDERS))


def content_kinds():
    """`(codec name, title)` for every content-keyed provider's codec — the
    files with a texture route that no extension names. The title is the
    codec's own (`Codec.title`), so the sentence a refusal quotes is the
    reader's description of the format, not a second one."""
    out = []
    try:
        from ..codecs import base as codec_base
    except Exception:                                        # noqa: BLE001
        codec_base = None
    for name in _BY_CODEC:
        codec = codec_base.get_codec(name) if codec_base is not None else None
        out.append((name, getattr(codec, "title", "") or name))
    return tuple(out)


def of(path):
    """The texture capability of one file. Never raises.

    An unclaimed extension is a real answer rather than an error: *"this file
    holds no texture container the SDK can write, and here is where the pixels
    you were looking for actually live"* is what a person who opened a `.psw`
    needs. The sentence comes from `tools.textures.ELSEWHERE`, which is the one
    place that knowledge lives.
    """
    answer = TextureCapability(path)
    provider = provider_for(path)
    if provider is None:
        answer.container = "unclaimed"
        answer.refuse_all(_elsewhere(path))
        return answer
    answer.container = provider.name
    answer.owner = provider.owner
    try:
        return provider.capability(path)
    except Exception as exc:                                 # noqa: BLE001
        answer.refuse_all("this file did not read: %s" % exc)
        return answer


def _elsewhere(path):
    """Where the pixels are, when they are not here. `tools.textures`' words.

    Imported inside the call rather than at the top: `tools.textures` reads
    this module's registry to derive its own `CONTAINERS`, so the two would
    import each other at module scope, and a model that reached up into tools
    to load itself would be the layering the SDK's own docstring forbids.
    """
    from ..tools import textures as textures_mod
    ext = os.path.splitext(path or "")[1].lower()
    said = textures_mod.ELSEWHERE.get(ext)
    if said:
        return said
    known = ", ".join(list(extensions())
                      + ["%s files" % title
                         for _name, title in content_kinds()]) or "none"
    return ("SRC cannot write textures back into this kind of file yet. The "
            "formats it can write are %s." % known)


def destination_refusal(path, outpath):
    """Why `outpath` may not be written from `path`, or `""`.

    `core.atomicwrite` owns this rule for every container the SDK writes — the
    original is never a destination, because the alternative is a tool that
    edits a game the user may not have a second copy of — and a provider is not
    an exception to it. Asking there rather than restating it is what keeps one
    rule one rule; the owner moved from `tools.textures` down into `core` on
    2026-09-12 so that the refusal and the atomic commit are one vocabulary,
    and `tools.textures.destination_refusal` is now a delegate beside this one.
    Asking `core` directly rather than through `tools` also drops a model layer
    reaching up into the tools layer for a rule that belongs underneath both.

    A failure of the question is still an answer, and still a refusing one:
    `core` answers an unanswerable comparison with a sentence naming why, and
    the `except` below is a belt to that rule — a raise here would otherwise
    reach `_refused` as a crash, i.e. as neither a refusal nor a
    permission.
    """
    try:
        return str(atomicwrite.destination_refusal(path, outpath) or "")
    except Exception as exc:                                 # noqa: BLE001
        return str(exc)


def _refused(path, outpath):
    """Raise `tools.textures.ImportRefused` when the destination is refused."""
    why = destination_refusal(path, outpath)
    if why:
        from ..tools import textures as textures_mod
        raise textures_mod.ImportRefused(why)


# ---- the shape a flat container reduces to ----------------------------------
def flat_provider(name, extensions_, codec_cls, sites, owner):
    """A `Provider` for a container whose CLUT is one flat palette per raster.

    `.pss` worlds and `.dic` dictionaries are the same answer with two readers,
    and both already reach `textureedit.plan_sites`, so what is new is only
    that the verbs are named and the refusals carry sentences. Written once
    here rather than twice in the two codecs: a second copy is a second place
    for the refusal wording to drift.

    The codec supplies what only it knows — its own class and its own site
    producer — and everything else is this module's.
    """

    none_why = ("this %s holds no PS2 raster the SDK can write. A GameCube "
                "or Xbox raster decodes and does not re-encode: `model.pixels` "
                "is the PS2 page interleave and nothing else" % name)

    def survey(blob):
        """`sites` may answer a list or, since 2026-10-24, a
        `textureedit.Survey` (`textureedit.world_survey`, whose refusals —
        a mipmapped raster whose chain is not the measured shape — must reach
        the person with their sentence)."""
        got = sites(codec_cls().parse(blob))
        if isinstance(got, te.Survey):
            return got._replace(none_why=got.none_why or none_why)
        return te.Survey(tuple(got), (), none_why)

    return _site_provider(name, extensions_, (), survey, owner)


def surveyed_provider(name, codecs_, survey, owner):
    """A `Provider` for files **identified by content**, whose producer states
    what it refused as well as what it offers.

    `codecs_` are the codec names whose files this writes (see
    `Provider.codecs`); `survey(blob)` returns a `textureedit.Survey`. The
    verbs, the refusal sentences, the planner and the atomic write are
    `flat_provider`'s, by construction — both are `_site_provider` — so the
    two kinds of key cannot come to answer differently about one site list.

    What the survey adds: a raster it refuses is a slot with its sentence
    (not an absence), a PNG named for one is refused with that sentence
    rather than *"no texture of this name"*, and a file with no writable
    raster at all is refused with `none_why` — the platform's own reason, for
    an Xbox, Xbox 360 or PSP `STATIC.DAT`. Added 2026-10-24 for the
    Generation 2/3 track textures (`model.mipchain.static_survey`).
    """
    return _site_provider(name, (), codecs_, survey, owner)


def _site_provider(name, extensions_, codecs_, survey, owner):
    """The one implementation of a site-list provider; see the two above."""

    def read_survey(path):
        """`(blob, Survey)`. `core.openable`, never builtin `open`: `path` may
        be a disc locator (`image!/INTERNAL/PATH`)."""
        from ..core import openable
        blob = openable.read_bytes(path)
        return blob, survey(blob)

    def read(path):
        """`(blob, sites)` — `Provider.container`."""
        blob, found = read_survey(path)
        return blob, list(found.sites)

    def capability(path):
        answer = TextureCapability(path, name, owner, note=CARRIER)
        try:
            _blob, found = read_survey(path)
        except Exception as exc:                             # noqa: BLE001
            return answer.refuse_all("this file did not read: %s" % exc)
        answer.slots = tuple(
            Slot(site.name, site.width, site.height, site.depth,
                 texture_mod.CLUT_ENTRIES.get(site.depth, 0), 1, True, "")
            for site in found.sites) + tuple(
            Slot(r.name, r.width, r.height, r.depth,
                 texture_mod.CLUT_ENTRIES.get(r.depth, 0), 1, False, r.why)
            for r in found.refused)
        if not found.sites:
            return answer.refuse_all(found.none_why or (
                "this %s holds no raster the SDK can write" % name))
        for verb in (EXPORT, EDIT_PIXELS, EDIT_PALETTE, WRITE_BACK,
                     ROUND_TRIP):
            answer.grant(verb, True)
        answer.grant(RESIZE, False, NO_RESIZE)
        return answer

    def images(path):
        try:
            blob, found = read_survey(path)
        except Exception:                                    # noqa: BLE001
            return {}
        return te.images_from_sites(blob, found.sites, os.path.basename(path))

    def plan(path, wanted):
        blob, found = read_survey(path)
        wanted = dict(wanted)
        refused = [te.Refusal(r.name, r.kind, r.why) for r in found.refused
                   if wanted.pop(r.name, None) is not None]
        made = te.plan_sites(blob, found.sites, wanted,
                             os.path.basename(path))
        if not found.sites and wanted:
            # Nothing here is writable: every name gets the file's own
            # reason, not "no texture of this name".
            made.refusals = [te.Refusal(r.what, "implementation",
                                        found.none_why or r.why)
                             for r in made.refusals]
        made.refusals.extend(refused)
        return blob, made

    def write(path, wanted, outpath):
        _refused(path, outpath)
        blob, made = plan(path, wanted)
        if not made.substitutions:
            return made, None
        out = made.apply(blob)
        # `_refused` above is the refusal; this is the other half of it. A
        # provider that refused the original as a destination and then wrote
        # the new one by truncation still had a window in which the file on
        # disc was neither the old container nor the new one.
        atomicwrite.write_bytes(outpath, out)
        return made, out

    return Provider(name, tuple(extensions_), capability, images, plan, write,
                    owner, read, codecs_)

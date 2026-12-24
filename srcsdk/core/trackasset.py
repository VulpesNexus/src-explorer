"""
srcsdk.core.trackasset — is this a Criterion Track, and can it be exported?

**One authoritative answer, asked by everyone.** The Viewer, the Explorer, the
Blender exporter and the future round-trip pipeline all need to know whether an
asset is an editable track. Before this module they each decided separately,
and they disagreed:

  * `core.formats` says `.psw`, `.p2w`, `.p1w` **and `.pss`** are family
    `"world"`, so the Explorer labels all four "Track world ...".
  * `viewport._track_source()` had its own tuple `(".psw", ".p2w", ".p1w")`,
    which silently excluded `.pss` — correctly, but for a reason it never
    stated and nobody else could see.
  * `tools.trackexport.build()` is the only one that actually knows, because
    it is the thing that has to find the companions.

Three classifiers, one subject. A `.pss` renders geometry, placements and
statistics in the viewport exactly like a `.psw`, so a user looking at one has
every reason to expect "Export for Blender" to work — and got
**"This is not a track."**, which is false. It *is* a track; it is the static
half of one.

The verdict, not a boolean
--------------------------
`classify()` returns a `TrackVerdict` whose `reason` is written for a person.
A boolean cannot distinguish these, and every one of them needs a different
sentence:

    EXPORTABLE      the streamed world, with the companions it needs
    STATIC_HALF     a `.pss` — the same track, the wrong file to start from
    INCOMPLETE      the right file, but a companion is missing; says which
    NOT_A_TRACK     a car, a font, an archive
    NOTHING_OPEN    no asset at all

**`STATIC_HALF` is the case that produced the bug report**, and it is the one a
boolean can never express: the answer is not "no", it is "yes, but open the
other file" — so the message can name it.

What this module refuses to do
------------------------------
It does not parse. Deciding whether a track is exportable by exporting it would
make opening a folder cost a full decode, and the Explorer asks this question
every time the selection changes. It reads the format registry for family and
the filesystem for companions, and it is honest that "the companions exist" is
weaker than "the export succeeded" — `EXPORTABLE` means *nothing known blocks
it*, which `TrackVerdict.certain` states outright.
"""
import collections
import os

from . import dstracklayout

#: The streamed world is the entry point: it carries the geometry the bundle is
#: built around, and its name is the stem every companion is found from.
STREAMED = (".psw", ".p2w", ".p1w")

#: The static half of the same track. Real, renderable, and not the file an
#: export starts from — it holds materials, sky, backdrops and props, and the
#: *index* of the streamed world rather than the streamed world itself.
STATIC = (".pss",)
XBOX_STREAMED = (".xbw",)
XBOX_COMPANION = (".hit",)

#: A track's other pieces: gameplay layers and replay cameras. They belong to a
#: track and are pulled into the bundle automatically, so selecting one and
#: asking to export is a reasonable thing to do — and answering "not a track"
#: is the same falsehood as for `.pss`.
#:
#: **The regression test found these, not a person.** Asserting that nothing in
#: the format registry's `world` subsystem may be called `NOT_A_TRACK` failed on
#: `.bgd`, which is exactly the reported bug wearing a different extension --
#: and it fired a **third** time on 2026-08-04, the moment `.sid` entered the
#: registry as a `world` format. `.sid` is Generation 0's symbol table: it names
#: the records inside its same-stem `.sgd`, on 159 of 159 files, and it is the
#: only artifact in the whole engine family holding a designer's own name for a
#: trigger or a spline. A track's bundle should carry it, so refusing it here
#: would have been the same falsehood a third time.
#: **`.sr2` and `.si2` joined on 2026-12-23**: one Burnout 1 GameCube build
#: ships them beside the world they were compiled into (`codecs.b1stream`).
COMPANION = (".bgd", ".bcd", ".sgd", ".sid", ".sr2", ".si2")

#: Generation 2/3 replaced the `.psw`/`.pss` pair with `STREAMED.DAT` and
#: `STATIC.DAT`, whose extension names at least eight other families. There is
#: no extension to key on, so the two halves are separated by **content**: the
#: codecs' own `sniff`, which is the SDK's one authority on "do these bytes
#: belong to me" and is measured at 426/426 and 409/409 against 0 of 1,233
#: other `.dat`.
#:
#: **This sniffs; it still does not parse.** A sniff reads the head of a window
#: and decides structurally — `gen2streamed` walks four unit headers,
#: `gen2static` reads the first 96 bytes — so asking it every time the
#: selection changes costs a bounded read, not a decode. The distinction the
#: module header draws is between *deciding from structure* and *exporting to
#: find out*, and this stays on the right side of it.
GEN2_STREAMED = "gen2streamed"
GEN2_STATIC = "gen2static"
_GEN2_WEAK_EXT = (".dat",)

EXPORTABLE = "exportable"
STATIC_HALF = "static-half"
COMPANION_PART = "companion"
INCOMPLETE = "incomplete"
NOT_A_TRACK = "not-a-track"
NOTHING_OPEN = "nothing-open"

VERDICTS = (EXPORTABLE, STATIC_HALF, COMPANION_PART, INCOMPLETE, NOT_A_TRACK,
            NOTHING_OPEN)


#: Why a track's shared file is not the one to export from.
STATIC_SAYS = ("This file holds the textures and shared objects of the track. "
               "Its roads and buildings are in %s, where an export of the "
               "track starts.")
STATIC_ALONE = ("This file holds the textures and shared objects of a track. "
                "The file with its roads and buildings (%s) is not beside it, "
                "so there is no track to export.")


class TrackVerdict(object):
    """Whether an asset can become a Criterion Track, and why not if it cannot."""

    __slots__ = ("verdict", "path", "reason", "companion", "certain")

    def __init__(self, verdict, path="", reason="", companion="",
                 certain=False):
        if verdict not in VERDICTS:
            raise ValueError("unknown track verdict %r" % (verdict,))
        self.verdict = verdict
        self.path = path
        self.reason = reason
        #: For `STATIC_HALF`, the streamed world to open instead — so a caller
        #: can offer it rather than describing it.
        self.companion = companion
        #: True only when something has actually been decoded. `classify()`
        #: never sets it: existing companions are not a successful export.
        self.certain = certain

    def __bool__(self):
        return self.verdict == EXPORTABLE

    __nonzero__ = __bool__

    def __repr__(self):
        return "<TrackVerdict %s %s>" % (self.verdict,
                                         os.path.basename(self.path or ""))

    def as_dict(self):
        return collections.OrderedDict([
            ("verdict", self.verdict), ("path", self.path),
            ("reason", self.reason), ("companion", self.companion),
            ("certain", self.certain),
        ])


def _beside(path):
    """`[(name, address)]` of the files of this track's folders.

    The files beside `path`, on a disk or in a disc image, then the ones a
    retail Xbox Burnout 2 keeps elsewhere (`core.xboxtracklayout`).
    """
    from . import openable, xboxtracklayout
    return tuple(openable.siblings(path)) \
        + tuple(xboxtracklayout.companions(path))


def _held(path):
    """Whether the bytes behind `path` can be had, on a disk or in an image."""
    if "!" not in path:
        return os.path.isfile(path)
    from . import openable
    return not openable.read(path, limit=1).problem


def _sibling_named(path, name):
    """A file called `name` in the same folder, matched case-insensitively."""
    return next((full for entry, full in _beside(path)
                 if entry.upper() == name.upper()), "")


#: `{path: codec name or ""}`. The Explorer asks per selection change.
_GEN2_CACHE = {}


def gen2_half(path):
    """`"gen2streamed"`, `"gen2static"` or `""` — decided from the bytes."""
    if path in _GEN2_CACHE:
        return _GEN2_CACHE[path]
    answer = ""
    try:
        from ..codecs import base as codec_base
        from . import openable
        got = openable.read(path)
        if not got.problem and got.blob:
            for name in (GEN2_STREAMED, GEN2_STATIC):
                codec = codec_base.get_codec(name)
                if codec is not None and codec.sniff(got.blob):
                    answer = name
                    break
        elif not got.problem and os.path.basename(path).lower() == "streamed.dat":
            from ..knowledge import resolve
            if resolve.gen2_room_world(path) is not None:
                answer = GEN2_STREAMED
    except Exception:                                       # noqa: BLE001
        answer = ""
    _GEN2_CACHE[path] = answer
    return answer


def _streamed_beside(path):
    """The streamed world sharing this static world's stem, or "".

    **Read the directory; do not compose a name and test it.** `os.path.isfile`
    is case-insensitive on Windows, so probing `P2P4.psw` succeeds against a
    file actually called `P2P4.PSW` — and the caller then tells the user to
    open a filename that does not exist as spelled. Harmless on this host and
    simply wrong on a case-sensitive one, which is where the corpus is
    archived. Listing gives the real name.
    """
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    entries = _beside(path)
    for ext in STREAMED:                    # preference order, not disk order
        for entry, full in entries:
            base, found = os.path.splitext(entry)
            if base.lower() == stem and found.lower() == ext:
                return full
    return ""


def _streamed_in_folder(path):
    """Any streamed world in this asset's directory, or "".

    **The directory is the logical asset**, which `knowledge.relations_asset`
    established from two independent witnesses: the shipped layout groups a
    track's files in one folder, and the loader's own `%s%s%1x_%02x.bgd`
    template composes names from the track stem.

    That is why this looks in the folder rather than parsing the filename.
    `P2P41_01.BGD` is track `P2P4`, layer 1, zone 1 — deriving the stem means
    re-implementing the loader's template and getting `.bcd`'s different shape
    wrong as well. The folder answers both without a parser.
    """
    entries = _beside(path)
    for ext in STREAMED + XBOX_STREAMED:
        for entry, full in entries:
            if os.path.splitext(entry)[1].lower() == ext:
                return full
    # Generation 2/3 uses a .DAT container. Its actual content, rather than
    # the extension shared with unrelated data, identifies the world.
    for entry, candidate in entries:
        if os.path.splitext(entry)[1].lower() == ".dat" and gen2_half(candidate) == GEN2_STREAMED:
            return candidate
    return ""


def _ds_verdict(path):
    """A Burnout Legends DS track: `l1.lst` and the files beside it."""
    name = os.path.basename(path)
    world = dstracklayout.world(path)
    if dstracklayout.is_world(path):
        if _held(path):
            return TrackVerdict(
                EXPORTABLE, path,
                reason="%s is the world of a Nintendo DS track; its texture "
                       "pages, sky, ground, and race layouts are pulled in "
                       "from beside it" % name)
        return TrackVerdict(INCOMPLETE, path, reason="the DS world is not on "
                                                     "disk at %s" % path)
    if world:
        return TrackVerdict(
            COMPANION_PART, path, companion=world,
            reason="%s is one part of a Nintendo DS track. Export from %s to "
                   "get the whole track." % (name, os.path.basename(world)))
    return TrackVerdict(
        COMPANION_PART, path,
        reason="%s is one part of a Nintendo DS track, but no l1.lst sits "
               "beside it, so there is no world to export with it." % name)


def classify(path):
    """The one authoritative answer. Never raises, never parses."""
    if not path:
        return TrackVerdict(NOTHING_OPEN, reason="nothing is open")
    if dstracklayout.is_member(path):
        return _ds_verdict(path)

    ext = os.path.splitext(path)[1].lower()

    if ext in _GEN2_WEAK_EXT:
        gen2 = gen2_half(path)
        if gen2 == GEN2_STREAMED:
            return TrackVerdict(
                EXPORTABLE, path,
                reason="%s is the streamed half of a Generation 2/3 track: its "
                       "geometry, its visibility set and the material binding "
                       "that paints it. Its STATIC.DAT is pulled in "
                       "automatically." % os.path.basename(path))
        if gen2 == GEN2_STATIC:
            streamed = _sibling_named(path, "STREAMED.DAT")
            if streamed:
                return TrackVerdict(
                    STATIC_HALF, path, companion=streamed,
                    reason=STATIC_SAYS % os.path.basename(streamed))
            return TrackVerdict(
                STATIC_HALF, path,
                reason=STATIC_ALONE % "STREAMED.DAT")

    if ext in XBOX_COMPANION:
        stem = os.path.splitext(os.path.basename(path))[0]
        world = _sibling_named(path, stem + ".xbw")
        if world:
            return TrackVerdict(
                COMPANION_PART, path, companion=world,
                reason="%s is the collision half of this Burnout 1 Xbox track; "
                       "export from %s to include it."
                       % (os.path.basename(path), os.path.basename(world)))
        return TrackVerdict(
            COMPANION_PART, path,
            reason="%s is Burnout 1 Xbox collision, but its matching .xbw "
                   "world is absent." % os.path.basename(path))

    if ext in XBOX_STREAMED:
        if not _held(path):
            return TrackVerdict(
                INCOMPLETE, path, reason="the Xbox world is not on disk at %s"
                % path)
        return TrackVerdict(
            EXPORTABLE, path, reason="a Burnout 1 Xbox track world; "
            "collision is included when its same-stem .hit is present")

    if ext in COMPANION:
        streamed = _streamed_in_folder(path)
        if streamed:
            return TrackVerdict(
                COMPANION_PART, path, companion=streamed,
                reason="An export of this track has what is in %s already. "
                       "It starts from %s."
                       % (os.path.basename(path),
                          os.path.basename(streamed)))
        return TrackVerdict(
            COMPANION_PART, path,
            reason="%s belongs to a track, but the file with its roads and "
                   "buildings (.psw or .p2w) is not beside it, so there is no "
                   "track to export."
                   % os.path.basename(path))

    if ext in STATIC:
        streamed = _streamed_beside(path)
        if streamed:
            return TrackVerdict(
                STATIC_HALF, path, companion=streamed,
                reason=STATIC_SAYS % os.path.basename(streamed))
        return TrackVerdict(
            STATIC_HALF, path,
            reason=STATIC_ALONE % ".psw or .p2w")

    if ext not in STREAMED:
        # **Name the file.** A refusal that does not say what it was looking at
        # is unfalsifiable: when this fires on something the user believes *is*
        # a track, the basename is the whole diagnosis — it says immediately
        # whether the classifier is wrong or the selection was.
        if os.path.isfile(path) and not os.path.getsize(path):
            return TrackVerdict(
                NOT_A_TRACK, path,
                reason="%s is empty (0 bytes), so this track has nothing to "
                       "export." % os.path.basename(path))
        return TrackVerdict(
            NOT_A_TRACK, path,
            reason="%s is not a track world.\n\nA Criterion Track is built "
                   "from a .psw, .p2w or .p1w; this asset carries no gameplay "
                   "objects to edit." % (os.path.basename(path) or path))

    if not _held(path):
        return TrackVerdict(
            INCOMPLETE, path,
            reason="the world file is not on disk at %s" % path)

    return TrackVerdict(
        EXPORTABLE, path,
        reason="a track world; nothing known blocks exporting it")


def is_track(path):
    """Whether `path` is *any* half of a track. For labeling, not exporting."""
    ext = os.path.splitext(path or "")[1].lower()
    return ext in STREAMED or ext in STATIC or ext in XBOX_STREAMED \
        or dstracklayout.is_world(path)


def exportable(path):
    """Shorthand for `bool(classify(path))`."""
    return bool(classify(path))


def unit_visibility(model):
    """The visibility set of each unit of a `gen2streamed` world that has one
    this SDK can use, in unit order, on every platform."""
    from ..codecs import base as codec_base
    codec = codec_base.get_codec(GEN2_STREAMED)
    for index in range(len(getattr(model, "offsets", ()) or ())):
        try:
            pvs = codec.unit_pvs(model, index)
        except Exception:                                    # noqa: BLE001
            continue
        if pvs is not None and pvs.usable:
            yield pvs

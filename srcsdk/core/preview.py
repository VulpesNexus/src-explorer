"""
srcsdk.core.preview — what a codec offers a viewer, beyond structure.

`outline()` answers "what is in this file?". A preview answers "what does it
look or sound like?", and it is the second and last thing the SDK owes a GUI.

The contract is one call, `Codec.previews(obj, ctx)`, returning a dict of
`kind -> payload`:

    SCENE   srcsdk.model.mesh.Scene       -> 3D viewport, shaded
    EXTENTS [VolumeTrack]                -> 3D viewport, wireframe overlay
    MARKERS [MarkersTrack]               -> 3D viewport, glyph overlay
    AUDIO   [AudioTrack]                 -> wave browser, waveform, playback
    IMAGE   [ImageTrack]                 -> texture viewer
    VIDEO   [VideoTrack]                 -> movie player, stream export
    GRAPH   [GraphTrack]                 -> node/edge diagram   (no viewer yet)

Why a dict of kinds rather than a method per kind: the Explorer iterates the
kinds it can render and ignores the rest, so a codec may start emitting a new
preview kind before any viewer exists, and a viewer may exist before any codec
emits it. Neither side has to know about the other, which is the same property
that makes `outline()` work.

The payload types live here rather than in the GUI because a CLI exporter, a
regression test and a future web viewer all want the identical rows. A GUI that
had to build them itself would be holding format knowledge again.

Stdlib-only.
"""
import re

from . import devlog

SCENE = "scene"
EXTENTS = "extents"
MARKERS = "markers"
AUDIO = "audio"
IMAGE = "image"
VIDEO = "video"
TEXT = "text"
GRAPH = "graph"


class VolumeTrack(object):
    """One recovered *extent*: where something is and how big, not its surface.

    Kept rigorously separate from `SCENE`, and the separation is the whole
    reason this type exists. A great deal of the corpus is in the state where a
    decoder knows an object's bounding volume, its placement and its role but
    cannot yet reconstruct the triangles it draws — every Xbox and GameCube
    car, every GameCube stream unit. Those extents are real recovered data and
    a viewer that shows nothing is lying about how much is known.

    They must not be *mixed into a Scene*, though. A bounding box added as a
    mesh would be counted as geometry by the exporter, by the fidelity audit,
    by the vertex-count oracles and by every future consumer, and on screen a
    user could mistake a box for the model. So extents travel in their own
    preview kind, are drawn as wireframe, and each says what it bounds and how
    strongly the project believes it.

    `corners` is world space. `edges` is the topology, stated by the decoder
    rather than guessed by the viewer — an eight-corner list is an AABB to one
    format and a quad prism to another, and only the format knows which.
    """

    __slots__ = ("label", "corners", "edges", "role", "grade", "note", "obj")

    def __init__(self, label, corners=(), edges=(), role="", grade="",
                 note="", obj=None):
        self.label = label
        self.corners = [tuple(c[:3]) for c in corners]
        self.edges = list(edges)
        self.role = role                # what kind of thing this bounds
        self.grade = grade              # core.provenance grade, if known
        self.note = note
        self.obj = obj

    @property
    def drawable(self):
        """Two or more *distinct* corners and a stated topology.

        The distinctness matters: a volume whose corners are all identical
        collapses to a point, and a point at the origin inside a track that
        sits 1,500 units away silently ruins the framing of everything else.
        An extent that bounds nothing is not an extent.
        """
        return (bool(self.edges) and len(self.corners) >= 2
                and len(set(self.corners)) >= 2)

    def bounds(self):
        if not self.corners:
            return ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        xs, ys, zs = zip(*self.corners)
        return ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))

    # -- constructors, so a decoder states a shape instead of building one --
    #: The 12 edges of a box whose corners are ordered
    #: (base 0..3 counter-clockwise, then the same four raised).
    BOX_EDGES = ((0, 1), (1, 2), (2, 3), (3, 0),
                 (4, 5), (5, 6), (6, 7), (7, 4),
                 (0, 4), (1, 5), (2, 6), (3, 7))

    @classmethod
    def box(cls, label, inf, sup, **kw):
        """An axis-aligned box from its two extreme corners."""
        (x0, y0, z0), (x1, y1, z1) = tuple(inf[:3]), tuple(sup[:3])
        corners = [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1),
                   (x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]
        return cls(label, corners, cls.BOX_EDGES, **kw)

    @classmethod
    def prism(cls, label, base, height, **kw):
        """A convex quad prism: four coplanar base corners, raised by `height`.

        The shape Burnout 2 uses for both stream-unit and per-mesh bounds --
        never an AABB, which is why the viewer is not allowed to assume one.
        """
        base = [tuple(c[:3]) for c in base]
        if len(base) != 4:
            return cls(label, base, (), **kw)
        top = [(x, y + height, z) for (x, y, z) in base]
        return cls(label, base + top, cls.BOX_EDGES, **kw)

    def __repr__(self):
        return "VolumeTrack(%s, %d corners, %s)" % (self.label,
                                                    len(self.corners),
                                                    self.role or "?")


class Marker(object):
    """One named **point**: where something is attached, not what it draws.

    `position` and `normal` are the producer's numbers, unchanged. A normal of
    all zeros means *this marker states no direction* — the same distinction
    `VolumeTrack` draws between a topology the decoder stated and one a viewer
    guessed — so a consumer that draws a direction has to test for one.

    `kind` is the slot of the producer's own table this point came out of, and
    it is carried rather than parsed back out of `label` because the consumer
    status a viewer shows is stated **per kind**
    (`MarkersTrack.consumers`). Joining the two through a parsed name would be
    inventing a classifier, which is the thing this project keeps refusing to
    do: a name may say where something is, an attached fact says what it is.
    """

    __slots__ = ("label", "position", "normal", "kind", "role", "grade",
                 "note")

    def __init__(self, label, position=(0.0, 0.0, 0.0),
                 normal=(0.0, 0.0, 0.0), kind="", role="", grade="", note=""):
        self.label = label
        self.position = tuple(float(c) for c in tuple(position)[:3])
        self.normal = tuple(float(c) for c in tuple(normal)[:3])
        self.kind = kind                # the producer's slot name
        self.role = role                # what kind of thing this anchors
        self.grade = grade              # core.provenance grade, if known
        self.note = note

    @property
    def oriented(self):
        """Does this marker state a direction at all?"""
        return any(self.normal)

    def __repr__(self):
        return "Marker(%s, %s)" % (self.label, self.kind or "?")


class MarkersTrack(object):
    """The named points one object declares, and who reads each kind.

    Kept out of `SCENE` for the reason `VolumeTrack` gives at length: a point
    promoted to geometry would be counted by the exporter, by the fidelity
    audit and by every vertex-count oracle, and on screen a person could
    mistake a glyph for a model. So markers travel in their own kind, are
    drawn as glyphs, and each says which slot it came out of.

    **A position is a rest-pose position, and a consumer has to say so.** The
    first producer of this kind is a Generation 2/3 vehicle's `mpaTagPoints`
    (`codecs.bgvmodel.tag_points`), and there the numbers are the car's own
    space at rest: they are read file-relative, which is the reading
    `codecs.bgvmodel.TAG_POINTER_BASE` settles against the two record-relative
    ones, and every tag is **skinned to two of the main bones**
    (`codecs.bgvmodel.TAG_BONES`) exactly as the geometry is. So a marker
    drawn at `position` is right for the undamaged car and wrong the moment a
    pose is applied, and `note` is where the producer says that in words a
    surface can print.

    `consumers` is `{kind: (status, sentence)}` — **whether the game reads
    that kind, in the producer's words**. It is here rather than in a viewer
    for the same reason `edges` is on `VolumeTrack`: only the format knows,
    and a viewer that drew every kind alike would present a kind with no
    located reader as live. `status` is one of a small vocabulary the producer
    declares; the sentence carries the search space, because a negative
    without its search space is a statement about somebody's grep.
    """

    __slots__ = ("label", "markers", "role", "grade", "note", "consumers",
                 "obj")

    def __init__(self, label, markers=(), role="", grade="", note="",
                 consumers=None, obj=None):
        self.label = label
        self.markers = list(markers)
        self.role = role                # what these anchor, in one word
        self.grade = grade              # core.provenance grade, if known
        self.note = note
        self.consumers = dict(consumers or {})
        self.obj = obj

    def __len__(self):
        return len(self.markers)

    @property
    def drawable(self):
        """At least one point. A track with none is not a track.

        Deliberately weaker than `VolumeTrack.drawable`, which needs two
        *distinct* corners: a single point is the whole of what a marker
        claims, so collapsing is not a failure mode here.
        """
        return bool(self.markers)

    def by_kind(self):
        """`{kind: [Marker]}`, in the order the producer emitted them."""
        out = {}
        for m in self.markers:
            out.setdefault(m.kind, []).append(m)
        return out

    def counts(self):
        """`[(kind, count)]` — the census a status line prints."""
        return [(k, len(v)) for k, v in self.by_kind().items()]

    def bounds(self):
        if not self.markers:
            return ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        xs, ys, zs = zip(*[m.position for m in self.markers])
        return ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))

    def __repr__(self):
        return "MarkersTrack(%s, %d markers, %d kinds)" % (
            self.label, len(self.markers), len(self.by_kind()))


#: What a row says of a sound the file ends before.
MISSING = "This sound is missing. The file was cut short before it."


def cut_short(held, whole, about=False):
    """What a row says of a sound that its file ends in the middle of, from
    the seconds it holds and the seconds it should; `about` where the first
    is an estimate. `MISSING` when it holds none of it."""
    if held <= 0:
        return MISSING
    there, all_of_it = format_duration(held), format_duration(whole)
    return "The end is missing. This file was cut short: it holds " + (
        "all but the last moment of %s." % all_of_it if there == all_of_it
        else "%s%s of %s." % ("about " if about else "", there, all_of_it))


def _impossible(columns):
    """`model.audio.impossible` of what a row states, as every codec lists it:
    codec, rate, channels, length."""
    from ..model import audio
    rate, channels, lasts = (tuple(columns) + ("",) * 4)[1:4]
    rate = _RATE.match(str(rate))
    lasts = _LASTS.match(str(lasts))
    return audio.impossible(
        int(rate[1]) if rate else None,
        channels if isinstance(channels, int) else None,
        (int(lasts[1] or 0) * 3600 + int(lasts[2] or 0) * 60
         + float(lasts[3])) if lasts else None)


_RATE = re.compile(r"(-?\d+) Hz$")
_LASTS = re.compile(r"(?:(?:(\d+):)?(\d+):)?(-?\d+(?:\.\d+)?)(?: s)?$")


class AudioTrack(object):
    """One playable-or-not sound, with the columns a browser shows.

    `waveform` is a `srcsdk.model.audio.Waveform`, or None when the SDK cannot
    decode this sound's codec yet. In that case `note` must say why, in words a
    user can act on — an undecodable track is still listed, still described and
    still exportable as raw data.

    **A waveform may arrive as a callable, and for a stream it must.** Decoding
    is `O(bytes)` in pure Python — 0.37 s per MiB of SPU2 ADPCM — and
    `Codec.previews()` runs the moment a user opens a file. Measured before this
    existed: `_EATRAX1.RWS` (176.9 MB, one streamed music bank) parsed in
    **0.04 s and took 62.04 s to preview**, because building the row decoded the
    whole bank. A `.ivs` is the same shape. So a producer may pass a zero-argument
    loader and the samples are decoded on first access to `.waveform` — which is
    the *user selecting the row*, not the file opening.

    `decodable` is what makes that honest. A lazy track still has to answer
    *"will this play?"* in the list, and the only answer that does not decode is
    the one the codec already knows: it named the codec. Pass it explicitly for
    a deferred track; leave it None and `playable` falls back to asking the
    waveform, which is right for a track whose samples are already in hand.

    **A header can lie.** A row whose columns state a rate, a number of
    channels, or a length no sound has (`model.audio.impossible`) is listed and
    cannot be played, and its note says why. The check is here because every
    codec's rows come through here.

    `failure` is the exception of the last decode that gave nothing, or None.
    `note` says how the track is decoded, which is not why it was not;
    `core.decoders.in_plain_words` turns the exception into that.

    `cut` is the sentence of a sound the file ends in or before
    (`cut_short`), or `""`. It opens the note, and an export repeats it.

    `label` places the sound in its file. `name` is what the game calls it,
    when this file or one beside it says so, and `named_by` says which.
    `group` is the heading a long list files it under. All three are what the
    codec itself knows; `tools.soundnames` adds what other files know.
    """

    __slots__ = ("label", "_waveform", "_loader", "_decodable", "note",
                 "columns", "offset", "size", "raw", "obj", "name",
                 "named_by", "group", "cut", "failure")

    def __init__(self, label, waveform=None, note="", columns=(), offset=None,
                 size=None, raw=None, obj=None, decodable=None, name="",
                 named_by="", group="", cut=""):
        self.label = label
        self.name = name or ""
        self.named_by = named_by
        self.group = group
        if callable(waveform):
            self._loader, self._waveform = waveform, None
        else:
            self._loader, self._waveform = None, waveform
        self._decodable = decodable
        self.note = note
        self.columns = tuple(columns)
        self.cut = cut
        if cut:
            self.note = ("%s %s" % (cut, note)).strip()
        if cut == MISSING:
            self._loader = self._waveform = None
            self._decodable = decodable = False
        refused = "" if decodable is False else _impossible(self.columns)
        if refused:
            self._loader = self._waveform = None
            self._decodable = False
            self.note = refused
        self.offset = offset
        self.size = size
        self.raw = raw                  # undecoded sample bytes, if any
        self.obj = obj
        self.failure = None

    @property
    def waveform(self):
        """The samples, decoding them now if this track was built deferred.

        A loader that raises yields None rather than propagating: a preview is
        never allowed to take the window down, and `note` already carries the
        producer's explanation. It runs **once** either way — a loader that
        returned None is not retried, because the second attempt costs the same
        minute as the first and cannot answer differently.
        """
        if self._loader is not None:
            from .decodecontrol import DecodeCancelled
            loader, self.failure = self._loader, None
            try:
                self._waveform = loader()
            except DecodeCancelled:
                # A canceled preview is still playable on a later request.
                # Keep its loader; a partial decode never becomes the cache.
                raise
            except Exception as exc:                            # noqa: BLE001
                devlog.exception(exc, "decoding %s" % self.label)
                self._waveform, self.failure = None, exc
            self._loader = None
        return self._waveform

    def decode_waveform(self, *, cache=False):
        """Decode samples without retaining them unless cache is requested.

        Playback owns encoded PCM separately; retaining each played row's
        Python sample list can accumulate gigabytes for long banks.
        Noncached calls preserve the loader, including after cancellation.
        The historical waveform property remains a once-only cache.
        """
        if cache or self._loader is None:
            return self.waveform
        from .decodecontrol import DecodeCancelled
        self.failure = None
        try:
            return self._loader()
        except DecodeCancelled:
            raise
        except Exception as exc:                            # noqa: BLE001
            devlog.exception(exc, "decoding %s" % self.label)
            self.failure = exc
            return None

    @property
    def deferred(self):
        """Would reading `.waveform` do work? Answering costs nothing."""
        return self._loader is not None

    @property
    def playable(self):
        """Will this track produce samples — **without decoding to find out**."""
        if self._decodable is not None:
            return bool(self._decodable)
        return self.waveform is not None

    def as_row(self):
        """The dict shape `tools.audiopanel` consumes.

        It carries the **track**, not the waveform: putting samples in here is
        what made a browser decode every row it listed. `playable` is the flag
        the list draws from, and the panel reaches `row["track"].waveform` at
        the three points that genuinely need samples — draw, play, export.
        """
        return {"label": self.label, "track": self, "playable": self.playable,
                "deferred": self.deferred, "note": self.note,
                "columns": self.columns, "offset": self.offset,
                "size": self.size}

    def __repr__(self):
        return "AudioTrack(%s, %s)" % (
            self.label,
            "deferred" if self.deferred
            else "playable" if self.playable else "undecoded")


#: The heading of the one-channel halves of the stereo sounds of a bank.
HALVES = "Separate channels"


def _sides(names):
    """`[(left, right, name without the side)]` of names that differ only in a
    last L or R."""
    at = {n.casefold(): i for i, n in enumerate(names) if n}
    out = []
    for name in names:
        low = name.casefold()
        if low.endswith("l") and low[:-1] + "r" in at:
            out.append((at[low], at[low[:-1] + "r"], name[:-1].rstrip("_ ")))
    return out


def name_tracks(tracks, names, by="The bank names it %s."):
    """Give a bank's rows the names its own directory has, in their order, and
    add its stereo sounds (`with_stereo`). A name that is one of a family reads
    as such (`core.wavename`)."""
    from . import wavename
    names = [n or "" for n in names]
    for track, name, row in zip(tracks, names, wavename.family(names)):
        if name:
            track.name, track.named_by = row[0], by % name
    return with_stereo(tracks, names)


def with_stereo(tracks, names):
    """The rows, and one more for each sound the bank keeps as two halves.

    A wave has one channel in most of these banks, so the games keep a stereo
    sound as two: `selectL` and `selectR`, played together, one on each side.
    Where a bank has both, as long as each other and at one rate, a row that
    plays them as the game does is added after the waves, so that a wave's
    place in the list stays its place in the bank; the halves go under a
    heading of their own.
    """
    whole = []
    for left, right, name in _sides(names):
        a, b = tracks[left], tracks[right]
        # Rate, channels, and duration, as the codec lists them. A half that
        # its file ends in is shorter than the other, and still its half.
        last = 3 if a.cut or b.cut else 4
        if not name or a.columns[1:last] != b.columns[1:last] \
                or a.columns[2] != 1 or MISSING in (a.cut, b.cut):
            continue
        row = together("%s (stereo)" % a.label, (a, b))
        row.name = name
        row.named_by = "The bank holds it as %s and %s, one for each side." \
            % (names[left], names[right])
        whole.append(row)
        a.group = b.group = HALVES
    return list(tracks) + whole


def together(label, tracks, note=""):
    """One row that plays several one-channel rows at once, in their order.

    A stereo stream listed as its left and its right channel is described
    correctly and cannot be listened to: each row is half of the music. This
    is the row a person presses *Play* on; the separate channels stay below
    it for whoever wants one.
    """
    import array
    from ..model.audio import Waveform
    tracks = tuple(tracks)              # the caller's list gains this very row
    first = tracks[0]

    def load():
        # One channel at a time, each let go before the next is decoded.
        out, step, frames, rate = None, len(tracks), 0, 0
        for lane, track in enumerate(tracks):
            wave = track.decode_waveform(cache=False)
            if wave is None:
                return None
            part = wave.samples
            if not isinstance(part, array.array):
                part = array.array("h", part)
            if out is None:
                frames, rate = wave.frames, wave.sample_rate
                out = array.array("h", [0]) * (frames * step)
            elif wave.frames < frames:      # the shortest ends the sound
                frames = wave.frames
                del out[frames * step:]
            out[lane::step] = part[:frames]
            del wave, part
        return Waveform(label, out, rate, step)

    size = sum(t.size or 0 for t in tracks)
    # The part that the file ends in ends the sound.
    ends = next((t for t in tracks if t.cut), first)
    columns = list(first.columns)
    columns[3:4] = ends.columns[3:4]
    if len(columns) > 4:
        columns[2] = sum(t.columns[2] for t in tracks)
        columns[4] = "%d" % size
    return AudioTrack(label, waveform=load,
                      decodable=all(t.playable for t in tracks),
                      note=note or first.note[len(first.cut):].lstrip(),
                      columns=columns, offset=first.offset, size=size or None,
                      obj=first.obj, cut=ends.cut)


class VideoTrack(object):
    """One video stream: what it declares about itself, and its structure.

    **`frames` is a count of coded pictures, not decoded ones, and the class
    says so by having nowhere to put a picture.** Reading an MPEG-2 stream's
    headers and reconstructing its images are separate problems separated by
    several orders of magnitude of work, and the first is entirely worth
    having on its own: dimensions, frame rate, duration, GOP structure and
    picture-type mix are what someone asks about a cutscene, and every one of
    them is stated by the stream rather than derived from pixels.

    A track that could not be understood at all still travels, with `note`
    saying why — the same rule `AudioTrack` follows for a codec the SDK
    cannot decode.
    """

    __slots__ = ("label", "codec", "width", "height", "frame_rate", "frames",
                 "duration", "note", "columns", "structure", "obj")

    def __init__(self, label, codec="", width=0, height=0, frame_rate=0.0,
                 frames=0, duration=0.0, note="", columns=(), structure=(),
                 obj=None):
        self.label = label
        self.codec = codec
        self.width = width
        self.height = height
        self.frame_rate = frame_rate
        self.frames = frames
        self.duration = duration
        self.note = note
        #: `[(field, value)]` — everything the stream declares, in its own
        #: order, so a viewer never has to know which fields a codec has.
        self.columns = tuple(columns)
        #: `[(label, detail)]` — the stream's shape, e.g. its GOPs.
        self.structure = tuple(structure)
        self.obj = obj

    @property
    def viewable(self):
        return self.width > 0 and self.height > 0

    def summary(self):
        if not self.viewable:
            return self.note or "not understood"
        return "%dx%d  %.3f fps  %d frames  %s" % (
            self.width, self.height, self.frame_rate, self.frames,
            format_duration(self.duration))

    def __repr__(self):
        return "VideoTrack(%s, %s)" % (self.label, self.summary())


def format_duration(seconds):
    """`h:mm:ss.mmm`, or `mm:ss.mmm` under an hour."""
    if seconds <= 0:
        return "0:00.000"
    whole = int(seconds)
    ms = int(round((seconds - whole) * 1000))
    if ms == 1000:
        whole, ms = whole + 1, 0
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    if h:
        return "%d:%02d:%02d.%03d" % (h, m, s, ms)
    return "%d:%02d.%03d" % (m, s, ms)


class ImageLevel(object):
    """One smaller picture a raster carries besides itself: a mip level.

    `rgba` is bytes, or a callable that decodes them when first asked, and
    `None` when that fails, as on the picture it belongs to.
    """

    __slots__ = ("width", "height", "_rgba")

    def __init__(self, width, height, rgba):
        self.width = width
        self.height = height
        self._rgba = rgba

    @property
    def rgba(self):
        held = self._rgba               # once: another thread may replace it
        if callable(held):
            try:
                held = held()
            except Exception:                               # noqa: BLE001
                held = None
            self._rgba = held
        return held


def ps2_chain(blob, pixels, palette, width, height, depth):
    """`model.pixels.ps2_chain` as `ImageLevel`s, for a codec to attach."""
    from ..model import pixels as px
    return [ImageLevel(w, h, decode) for w, h, decode in
            px.ps2_chain(blob, pixels, palette, width, height, depth)]


class ImageTrack(object):
    """One raster: its size, its pixels, and the smaller levels it carries.

    **The pixels may arrive as a callable**, and for a dictionary they should.
    A file is opened by reading what its rasters state, and a picture is
    decoded when somebody looks at it, exports it, or binds it to a surface;
    decoding 280 of them to list 280 names is what made a dictionary slow to
    open. A producer passes a callable only for a raster it has checked — a
    format it decodes, and an extent that fits — because `viewable` answers
    without decoding. One that fails anyway yields no pixels and leaves its
    reason in `note`.

    `levels` holds the levels below this one, largest first (`ImageLevel`).
    They are pictures the file stores, not pictures made here.

    `paint` is the paint color this picture belongs to, when the file stores
    the same surface once per color, and `material` the scene material it is
    drawn on. A vehicle may change several materials with one color. `title`
    is what a person reads where the label is a name other code joins on.
    """

    __slots__ = ("label", "key", "width", "height", "_rgba", "note", "obj",
                 "levels", "material", "paint", "title")

    def __init__(self, label, width=0, height=0, rgba=None, note="", obj=None,
                 key=None, levels=(), material=None, paint=None, title=""):
        self.label = label
        # A display label may include a record's human name while materials
        # still refer to its stable engine key.
        self.key = key or label
        self.width = width
        self.height = height
        self._rgba = rgba               # bytes, RGBA8888, row-major
        self.note = note
        self.obj = obj
        self.levels = tuple(levels)
        self.material = material
        self.paint = paint
        self.title = title or label

    @property
    def rgba(self):
        held = self._rgba               # once: another thread may replace it
        if callable(held):
            try:
                held = held()
            except Exception as exc:                        # noqa: BLE001
                held = None
                self.note = str(exc) or type(exc).__name__
            self._rgba = held
        return held

    @rgba.setter
    def rgba(self, value):
        self._rgba = value

    @property
    def viewable(self):
        return bool(self._rgba) and self.width > 0 and self.height > 0


class GraphTrack(object):
    """Nodes and edges for AI lane networks, track graphs and camera paths."""

    __slots__ = ("label", "nodes", "edges", "note", "obj")

    def __init__(self, label, nodes=(), edges=(), note="", obj=None):
        self.label = label
        self.nodes = list(nodes)        # [(x, y, z, label)]
        self.edges = list(edges)        # [(i, j)]
        self.note = note
        self.obj = obj

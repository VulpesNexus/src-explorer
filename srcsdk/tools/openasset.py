"""
srcsdk.tools.openasset — one opened file, and every sentence about it, with no
window anywhere.

    from srcsdk.tools.openasset import OpenAsset
    a = OpenAsset(path)

**This is the Explorer's entry point, and it was inside the Explorer.**
`OpenAsset` reads the bytes, asks `core.identify` what they are, dispatches a
codec, parses, validates, outlines, builds previews, joins a streamed world to
its sibling, and turns every failure into a `core.diagnostics.Diagnosis`. None
of that is a window. It nevertheless lived in `tools/explorer_gui.py`, a
5,800-line Tk module, so **every consumer of the SDK's own front door imported
tkinter** — `tools.uicontract`, the certification tool that has to run
headless, most of all. Measured 2026-09-06: importing `tools.explorer_gui`
puts `tkinter` in `sys.modules`; importing this module does not, and
`tests.test_tkfree` is the guard that keeps it that way.

What moved here, and why each one is a sentence rather than a widget:

  * `OpenAsset` — the loaded file. Nothing here raises at the caller.
  * `GRADE_TEXT` — the words for a provenance grade. The *color* for one stays
    in the shell, because a color is a theme's business and a word is not.
  * `IDENTITY_FIELDS` and `identification_rows` — the four questions that used
    to be one word called "format", as `(field, value)` pairs.
  * `no_reader_text`, `audio_lives_in_the_video_tab`, `first_note_text` — three
    sentences read off notes the diagnosis layer already wrote, so a pane that
    borrows one cannot say something the Validation tab does not.
  * `capability_line` — what a person can do with this asset, in verbs.
  * `export_dict` — the parsed structure as JSON-ready data. The *file dialog*
    that saves it stays in the shell.
  * `HELP_DOCS` — which guides the Help menu offers. `explorer_gui._help_path`
    still finds them; only the list is here.

The names are public because the consumers are two shells and a certification
tool, and a leading underscore across a package boundary is a contract with no
name on it. `tools.explorer_gui` re-exports every old private spelling, so the
Tk shell and every test that names `explorer_gui.OpenAsset` are unchanged.

**Nothing in `OpenAsset` reaches Tk** — verified by reading the whole class:
no `dialogs`, no `messagebox`, no widget. There was no callback to split out.

Layer 4, and consumes Layer 3 and below only.
"""
from __future__ import annotations

import collections
import copy
import hashlib
import os
import re
import threading

#: The registration import: a codec registers by being imported, and
#: `codec_base.identify` answers out of that registry. `tools.explorer_gui`
#: carried this line for the same reason.
from .. import codecs as sdk_codecs                          # noqa: F401
from ..codecs import base as codec_base
from ..core import devlog
from ..core import diagnostics
from ..core import formats
from ..core import identify as identify_mod
from ..core import identity
from ..core import openable
from ..core import preview
from ..core import provenance


def human_size(n):
    """`"1.4 MB"`. Public because `OpenAsset`'s own notes are written with it.

    Three other copies exist (`tools.batchexport`, `tools.corpuspanel`,
    `tools.explorer`) — measured 2026-09-06, and consolidating them is not
    this item. Moving the Explorer's copy here rather than duplicating it
    keeps the count at three; `explorer_gui._human` is this function.
    """
    for unit, scale in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if n >= scale:
            return "%.1f %s" % (n / float(scale), unit)
    return "%d B" % n


#: Evidence grade → the words a person reads. The *color* for the same grade
#: is `explorer_gui.GRADE_COLOR`, which asks `core.theme`: a grade's wording is
#: a fact about evidence and belongs with the object that carries the evidence,
#: while its color is a fact about a theme and belongs to the window.
GRADE_TEXT = {
    provenance.OBS: "verified (observed)",
    provenance.SUP: "verified (strongly supported)",
    provenance.INF: "inferred",
    provenance.SPEC: "speculative",
    provenance.UNK: "raw / uninterpreted",
}


class OpenAsset(object):
    """One loaded file and everything the SDK could say about it.

    Nothing here raises at the caller. Every failure becomes a
    `core.diagnostics.Diagnosis`, because the person on the other side of this
    object is a user, not a stack trace reader.
    """

    def __init__(self, path, report=None):
        #: `core.progress`-shaped reporter, or None. **Opening is the longest
        #: thing this application does and it was the one long operation with
        #: no progress at all**: measured 2026-08-27, `EUM.PSW` (62.7 MB)
        #: takes 18.2 s and reported **zero** stages, so the window sat mute
        #: and looked hung. `OpenExecutable` has taken one since it was
        #: written; this is the same reporter, on the path a modder actually
        #: uses.
        self._report = report if callable(report) else (lambda *a, **k: None)
        self.path = path
        self.blob = b""
        self.asset = None
        self.codec = None
        self.model = None
        self.report = None
        self.outline = None
        self._previews, self._decoding = {}, threading.Lock()
        #: `core.videostream.Stream` per elementary stream this file holds --
        #: what *Export lossless stream* offers. Empty for everything that is
        #: not a video container, which is almost everything.
        self.video_streams = ()
        #: `tools.videoedit.Offer` — may this file's audio be replaced, and
        #: on what terms. `None` until the video branch asks, because the
        #: question is only meaningful for a file that holds video.
        self.audio_edit = None
        self.notes = []              # Diagnosis list, worst first
        self.ctx = None
        #: `core.identify.Verdict` — what the *bytes* are, computed
        #: independently of what the file is called. Never merged into a single
        #: "type" field: the filename is evidence and the detected format is
        #: truth, and a UI with one slot has nowhere to put the disagreement.
        self.verdict = None
        #: **Which platform these bytes are for, and who says so.** The
        #: `Context` the codec is given is built from these two, and the
        #: Metadata pane shows both -- a platform without its witness is a
        #: claim with no grade. `platform_witness` is a name from
        #: `core.buildid.WITNESSES`, or `""` when the value is
        #: `ASSUMED_PLATFORM` and nothing witnessed anything.
        self.platform = ""
        self.platform_witness = ""

        # The SDK supplies bytes. This was `open(path, "rb")` — Layer 0 read
        # from Layer 4, and the one call that would have had to change the day
        # content arrives from inside an archive or a disc image instead of
        # from a file.
        self._report("reading %s" % os.path.basename(path))
        got = openable.read(path)
        if got.problem:
            self.notes.append(diagnostics.unreadable(path, got.problem))
            return
        self.blob = got.blob
        #: The source's whole length. `blob` can be a window of it.
        self.source_size = got.size

        self.asset = identity.of_path(path, self.blob)
        if got.truncated:
            # The digest of a window is nobody's content id, and the window's
            # length is not the file's: a 119 MB movie read "67,108,864 bytes".
            self.asset.sha256, self.asset.size = "", got.size
        devlog.log(devlog.OPEN, "open %s" % os.path.basename(path),
                   "%d bytes, sha256 %s" % (len(self.blob), self.asset.short))

        # **Ask the bytes before asking the name.** This runs before codec
        # dispatch and does not feed it: the two answers are computed
        # independently so that when they disagree the disagreement survives to
        # the screen instead of one quietly overwriting the other.
        self._report("identifying %s" % os.path.basename(path))
        self.verdict = identify_mod.verdict(
            path, self.blob, complete=not got.truncated)
        devlog.log(devlog.IDENTIFY,
                   "content: %s -> %s" % (os.path.basename(path),
                                          self.verdict.label),
                   "%s; declared %s; %s"
                   % (self.verdict.agreement,
                      self.verdict.declared.label if self.verdict.declared
                      else "nothing in the catalog names this extension",
                      "; ".join(self.verdict.detected.reasons())
                      if self.verdict.detected else "no probe claimed it"))
        if not self.source_size:
            if not self._open_room(path):
                self.notes.append(diagnostics.empty(path))
            return
        matches = codec_base.identify_all(path=path, blob=self.blob)
        self.codec = codec_base.identify(path=path, blob=self.blob)
        devlog.log(devlog.IDENTIFY,
                   "%s -> %s" % (os.path.basename(path),
                                 self.codec.name if self.codec else "no codec"),
                   "; ".join("%s (%s: %s)" % (m.codec.name, m.confidence,
                                              m.reason)
                             for m in matches) or "nothing claimed this file")
        # **A codec that walks to EOF gets the whole file, and only it knows.**
        # `openable.read` caps at 64 MiB so the Explorer stays responsive on a
        # 4.5 GB audio bank; `psw` follows a spool chain to the end, and
        # `USAM.PSW` is 89.4 MiB — so **the largest world in the corpus could
        # not be opened**, and the Explorer said so honestly and produced no
        # geometry. Nobody had noticed because nobody had opened it: it took a
        # sweep over every asset in every build to find. Re-reading is the same
        # shape as `core.identify.RECHECK_MAX` — a correctness bound, not an
        # optimization — and it happens only when the codec asks and the first
        # read was actually short.
        if got.truncated and getattr(self.codec, "needs_whole_file", False):
            whole = openable.read(path, limit=got.size)
            if not whole.problem and not whole.truncated:
                self.blob = whole.blob
                got = whole
                self.asset = identity.of_path(path, self.blob)
                devlog.log(devlog.OPEN, "re-read %s in full"
                           % os.path.basename(path),
                           "%s needs the whole file; %d bytes"
                           % (self.codec.name, len(self.blob)))
                # **And the verdict is retaken, because it was a claim about
                # the window.** It was computed above with `complete=False`
                # and therefore carried a `truncated` concern — so every
                # asset over 64 MiB whose codec asks for the whole file
                # displayed *"this file's identification is uncertain: this
                # reading was reached on part of the file"* after the file had
                # been read in full and parsed in full. True when it was
                # taken, false by the time it was shown; a census is a claim
                # about a moment, and so is an identification.
                self.verdict = identify_mod.verdict(path, self.blob,
                                                    complete=True)
        # **Before the no-reader branch, not after it.** The platform is a
        # fact about the bytes and is worth showing whether or not a codec
        # claims them: a disguised `.m2v` holding a PS2 relocatable object has
        # a platform and no asset codec, and the row that reports it must not
        # go silent on exactly the files a user is most puzzled by.
        self.platform, self.platform_witness = self._platform_for_context()
        devlog.log(devlog.IDENTIFY,
                   "platform: %s -> %s" % (os.path.basename(path),
                                           self.platform),
                   "witness %s" % (self.platform_witness or
                                   "none -- assumed, nothing answered"))
        if self.codec is None:
            # **"No reader" and "no idea" are different answers.** A disguised
            # `.m2v` is identified precisely — a PS2 relocatable object with
            # 3,733 symbols — and has no *asset* codec, because an executable
            # is not an asset. Telling that user the SDK cannot identify their
            # file would be false, and it is what the single `unrecognised`
            # note said for every codec-less file until the content layer
            # existed to tell the two apart.
            if not self.verdict.identified:
                self.notes.append(diagnostics.unrecognised(
                    path, len(self.blob), self.verdict.tested(),
                    self.verdict))
            else:
                self.notes.append(diagnostics.no_reader(self.verdict,
                                                        len(self.blob)))
            self._note_uncertainty()
            return
        self._note_uncertainty()

        self.ctx = codec_base.Context(platform=self.platform, source=path)
        self._report("reading %s as %s" % (os.path.basename(path),
                                           self.format_label))
        try:
            self.model = self.codec.parse(self.blob, self.ctx)
            said = repr(self.model)
            devlog.log(devlog.PARSE, "%s parsed %s" % (self.codec.name,
                                                       os.path.basename(path)),
                       "" if " object at 0x" in said else said[:400])
        except Exception as exc:
            devlog.exception(exc, "parsing %s with %s"
                             % (os.path.basename(path), self.codec.name))
            self.notes.append(diagnostics.explain(
                exc, doing="parsing this file", path=path,
                codec_name=self.codec.name, label=self.format_label))
            return
        self._report("checking %s" % os.path.basename(path))
        # `(bytes stated, bytes held)` from a model that shows as far as it
        # goes, which says more than the rule it breaks, and than a doubt about
        # what the file is: half a track answers to fewer of the signs of one.
        # What then fails further on is the missing half, and no fault of SRC.
        cut = getattr(self.model, "cut_short", None)
        if cut:
            self.notes = [n for n in self.notes
                          if n.title != diagnostics.CONTENT_MISMATCH]
            self.notes.append(diagnostics.cut_and_open(path, *cut))

        def fault(exc, doing):
            if not cut:
                self.notes.append(diagnostics.internal(exc, doing))
        try:
            self.report = self.codec.validate(self.model, self.ctx)
            devlog.log(devlog.VALIDATE,
                       "%s validate: %s" % (self.codec.name,
                                            "ok" if self.report.ok else "FAILED"),
                       "; ".join("%s %s" % (i.code, i.message)
                                 for i in self.report.issues[:12])
                       or "no issues")
            if not cut and not self.report.ok:
                self.notes.append(diagnostics.validation_failed(
                    self.report, os.path.basename(path)))
        except Exception as exc:
            devlog.exception(exc, "validating %s" % os.path.basename(path))
            fault(exc, "validating this file")
        try:
            self.outline = self.codec.outline(self.model, self.ctx)
        except Exception as exc:
            devlog.exception(exc, "outlining %s" % os.path.basename(path))
            fault(exc, "building the structure tree")
        try:
            self._report("building previews for %s"
                         % os.path.basename(path))
            self._decode()
        except Exception as exc:
            devlog.exception(exc, "previewing %s" % os.path.basename(path))
            fault(exc, "preparing previews")
        try:
            self.video_streams = tuple(
                self.codec.video_streams(self.model, self.ctx) or ())
        except Exception as exc:
            devlog.exception(exc, "enumerating streams in %s"
                             % os.path.basename(path))
            fault(exc, "enumerating this file's elementary streams")
        self._name_world_materials(path)
        self._note_undecoded_previews()
        self._note_unsupported_content()
        self._note_partial_support()

    def _decode(self):
        self.previews = self.codec.previews(self.model, self.ctx) or {}
        # Codecs own DS same-stem map composition for every consumer.
        # Repeating it here used the retired ScreenResult.track API.
        devlog.log(devlog.PREVIEW,
                   "%s offers: %s" % (self.codec.name,
                                      ", ".join(sorted(self.previews))
                                      or "nothing"))

    @property
    def previews(self):
        """What the file has to show: `{kind: scene, pictures, sounds}`. Read
        again from the file's model where `let_go` gave it back, which takes
        as long as it did the first time: not for a thread that draws."""
        held = self._previews
        if held is None:
            with self._decoding:
                held = self._previews
                if held is None:
                    # On a copy: the notes and the outline are said already.
                    again = copy.copy(self)
                    again.notes, again._previews = [], {}
                    try:
                        again._decode()
                    except Exception as exc:            # noqa: BLE001
                        devlog.exception(exc, "previewing %s again"
                                         % os.path.basename(self.path))
                    again._name_world_materials(self.path)
                    held = self._previews = again._previews
        return held

    @previews.setter
    def previews(self, made):
        self._previews = made

    def let_go(self):
        """Give the decoded scene and pictures back until something asks for
        them. An opened track of Burnout Revenge holds 180 to 390 MB of them
        beside its 7 to 13 MB of file."""
        if self.model is not None and self.codec is not None:
            self._previews = None

    @property
    def gave_back(self):
        return self._previews is None

    def _open_room(self, path):
        """Whether the empty file is the `STREAMED.DAT` of the room the menus
        show their cars in, which is whole in the files beside it
        (`model.gen2scenery`). Then it opens as that."""
        if os.path.basename(path).lower() != "streamed.dat":
            return False
        from ..knowledge import resolve as resolve_mod
        world = resolve_mod.gen2_room_world(path)
        if world is None:
            return False
        self.codec = codec_base.get_codec("gen2streamed")
        self.model = world
        self.platform, self.platform_witness = self._platform_for_context()
        self.ctx = codec_base.Context(platform=self.platform, source=path)
        self.outline = self.codec.outline(world, self.ctx)
        self._name_gen2_materials(path)
        return True

    def _platform_for_context(self):
        """`(platform, witness)` for the codec `Context`. **Content first.**

        This was `platform=self.asset.platform or "ps2"`, which is two defects
        in one expression. `AssetId.platform` is `core.identity.platform_of`
        -- a walk over the *directory components*, witness `"name"` -- so a
        folder outranked the file; and `or "ps2"` turned its honest `""` into
        a PS2 `Context`, and with it `ctx.endian`, for every file outside the
        corpus layout, with nothing recording that anything had been assumed.

        The order is the witness order `core.buildid.WITNESSES` already
        declares: `"content"` (a probe read the bytes), then `"name"` (a
        directory claims it), then `ASSUMED_PLATFORM` with **no** witness --
        recorded in the devlog and shown in the Metadata pane, because an
        assumption a user cannot see is indistinguishable from a measurement.

        `PLATFORM_UNRESOLVED` is not an answer: a probe that read these bytes
        and found its own oracles disagreeing has measured a contradiction,
        and a contradiction cannot be handed to a codec as a platform. It
        falls through to the name, and the row says the probe disagreed.
        """
        v = self.verdict
        got = v.platform if v is not None else ""
        if got and got != identify_mod.PLATFORM_UNRESOLVED:
            return got, (v.platform_witness or "content")
        named = self.asset.platform if self.asset is not None else ""
        if named:
            return named, "name"
        return ASSUMED_PLATFORM, ""

    def _note_uncertainty(self):
        """Raise the uncertainty banner — **for what is not already said.**

        **Warn about uncertainty, never about polymorphism.** The first
        content-first Explorer raised a banner on every disagreement, which
        meant every Generation 0 vehicle under `.ac3` and every disguised
        `.m2v` — files the SDK identifies perfectly well. A banner a user
        learns to dismiss is not available for the cases that need it, so the
        gate is `concerns()` and nothing else.

        **And a banner must not restate the note beside it.** When nothing
        identified the file, `unrecognised` already says so precisely, names
        every signature that was tried and reports what *can* be said about the
        bytes. Appending *"this file's identification is uncertain"* on top
        added a second, vaguer warning — and because it was appended first,
        `headline` chose the vaguer one. Two notes about one fact, and the
        useless one won.
        """
        if (self.codec is not None and self.codec.name == "plaintext"
                and not self.verdict.identified
                and self.verdict.detected is not None
                and self.verdict.detected.family == "text"):
            self.notes.append(diagnostics.generic_text(self.path))
        rest = [c for c in self.verdict.concerns()
                if not (c.kind == identify_mod.UNIDENTIFIED
                        and not self.verdict.identified)]
        if rest:
            self.notes.append(diagnostics.content_uncertain(self.verdict,
                                                            rest))

    def _name_world_materials(self, path):
        """Give a streamed world's scene the material names its sibling holds.

        **The last missing link in the world export chain.** `previews()` builds
        the scene with `codec.scene(world)`, and that call deliberately supplies
        no material names — turning a slot number into a texture name is a
        cross-file join and a codec may not perform one. So the scene arrives
        with 2,244 meshes and zero materials, and everything downstream
        faithfully exported exactly that: no textured materials, from a track
        whose textures all decode.

        The join belongs to the knowledge layer, which is where it now happens.
        Doing it here, once, means the 3D view, the export, the material pane
        and the Blender bundle all see the same named scene rather than each
        re-deriving it.
        """
        if self.codec.name == "b1xbw":
            self._join_b1xbox_track(path)
            return
        scene = self.previews.get(preview.SCENE)
        # A Burnout 2 Xbox world has no scene of its own: its vertex layouts are
        # chosen by the materials in the sibling `.pss`, so the join below is
        # what draws it.
        if scene is None and not getattr(self.model, "indexed_records", False):
            return
        if self.codec.name == "gen2streamed":
            self._name_gen2_materials(path)
            return
        if not callable(getattr(self.model, "mesh_materials", None)):
            return
        try:
            from ..knowledge import resolve as resolve_mod
            named, _notes = resolve_mod.track_world_scene(path, self.model,
                                                          self.codec)
        except Exception as exc:                            # noqa: BLE001
            devlog.exception(exc, "naming world materials")
            return
        if named is None or not named.meshes:
            return
        # **The same scene the bundle carries.** `track_world_scene` adds the
        # sibling's own renderables — the sky, the backdrops, the water, the
        # chevrons and the instanced scenery — so the 3D view, the export and
        # the Blender bundle show one track rather than the 3D view showing
        # the road and Blender showing the horizon as well.
        #
        # **The "did anything arrive" decision is not this object's.**
        # `resolve.world_join_arrived` owns it, beside the join it is about,
        # so the Tk shell and the Qt shell reach one answer rather than two
        # (register row RC-V19).
        join = resolve_mod.world_join_arrived(named)
        native = getattr(self.model, "indexed_records", False)
        images = (resolve_mod.static_world_images(path, self.model)
                  if native else ())
        from ..knowledge import trackcompanion
        self.notes.extend(map(diagnostics.track_gap, trackcompanion.gaps(
            path, self.model, len(images) if native else None)))
        if not join.arrived and not native:
            return
        self.previews[preview.SCENE] = named
        if native:
            if images:
                self.previews[preview.IMAGE] = images
            # The hulls stood in for surfaces that had no vertex layout yet.
            self.previews.pop(preview.EXTENTS, None)
            hulls = self.codec.extents(self.model)
            if hulls:
                self.previews[preview.EXTENTS] = hulls
        devlog.log(devlog.PREVIEW,
                   "named %d of %d world meshes from the sibling .pss, and "
                   "took %d resident object(s) from it"
                   % (join.with_material, join.streamed, join.resident))

    def _join_b1xbox_track(self, path):
        """The rest of a Burnout 1 Xbox track, from the files beside its world.

        `knowledge.b1xboxtrack` owns the join, and the Blender bundle makes the
        same call, so the window and the bundle hold one track.
        """
        if self.model is None or preview.SCENE not in self.previews:
            return
        try:
            from ..knowledge import b1xboxtrack
            track = b1xboxtrack.track_scene(path, self.model,
                                            os.path.basename(path))
        except Exception as exc:                            # noqa: BLE001
            devlog.exception(exc, "joining the Xbox track's other files")
            return
        self.previews[preview.SCENE] = track.scene
        # Every unit draws its surfaces, so its prism would only cover them:
        # the rule `PswCodec.extents` states for the other platforms.
        self.previews.pop(preview.EXTENTS, None)
        if track.images:
            self.previews[preview.IMAGE] = track.images
        self.notes.extend(map(diagnostics.track_gap, track.gaps))
        devlog.log(devlog.PREVIEW, "joined %d files into the track"
                   % len(track.files),
                   "; ".join("%s: %s" % kv for kv in track.notes.items()))

    def _name_gen2_materials(self, path):
        """The Generation 2/3 half of the same join, plus its rasters.

        **A `STREAMED.DAT` holds no pixels and a `STATIC.DAT` holds no
        geometry**, so opening either alone showed half a track: the streamed
        half drew untextured and the static half listed 118 rasters with
        nothing to put them on. The join is one directory away and the
        knowledge layer owns it, exactly as it does for a `.psw` and its
        `.pss`.

        Both halves of the result are installed: the named scene *and* the
        `preview.IMAGE` tracks. The second is not decoration — the viewport
        keys its material colors by `ImageTrack.label`, so a named scene
        without the images would still draw in fabricated hues, which is the
        Generation 0 defect that `_resolve_material_colours` documents.
        """
        try:
            from ..knowledge import resolve as resolve_mod
            named, images, _blended = resolve_mod.gen2_textured_scene(
                path, self.model, self.codec)
        except Exception as exc:                            # noqa: BLE001
            devlog.exception(exc, "naming Generation 2/3 world materials")
            return
        if named is None or not named.meshes:
            return
        with_material = sum(1 for m in named.meshes if m.materials)
        # The rasters are installed even when nothing could be named — see
        # `resolve.gen2_textured_scene`. A build with no known PVS layout still
        # has a texture browser.
        if with_material:
            self.previews[preview.SCENE] = named
        if images:
            # Do not displace rasters the codec found itself; a streamed world
            # has none today, and appending rather than assigning means that
            # stays true if one ever does.
            existing = list(self.previews.get(preview.IMAGE) or ())
            have = set(t.label for t in existing)
            existing.extend(t for t in images if t.label not in have)
            self.previews[preview.IMAGE] = existing
        devlog.log(devlog.PREVIEW,
                   "named %d of %d streamed meshes and loaded %d rasters from "
                   "the sibling STATIC.DAT"
                   % (with_material, len(named.meshes), len(images)))

    def _note_partial_support(self):
        """Turn a codec's "I decoded the container, not the payload" warning
        into the four-part explanation SDK_SPEC.md 10.5 requires.

        The codec already says exactly what it could not read and why, in the
        Checker message; this only routes it to the user. A file that opens,
        shows its structure and shows no picture is otherwise the one case
        where Explorer looks broken while behaving correctly.
        """
        if self.report is None:
            return
        for issue in self.report.warnings():
            if issue.code not in ("PIPELINE_NOT_MODELLED", "OBJECT_LAYOUT",
                                  "BASE_UNRESOLVED"):
                continue
            self.notes.append(diagnostics.partial(
                "this file's 3D model", issue.message))
            return

    def _note_unsupported_content(self):
        """Say *"known content, no decoder"* rather than showing nothing.

        **The case that motivated it.** `femusic.rws` and `credits.rws` open,
        walk their chunk tree cleanly, produce no audio preview — so the
        Audio tab grayed out and no surface said a word. That is the format
        holding **98.43% of every `.rws` byte in this corpus**, and a user's
        only available reading was that the Explorer had failed.

        This is deliberately **not** an error and deliberately not the word
        *corrupt*: the file is fine, the container is understood, and what is
        missing is a decoder the project has already classified as
        implementation. The one genuinely damaged file in 1,766 gets a
        different sentence, from `MusicBank.reason()`, because *"we cannot
        read this yet"* and *"this copy is short"* send a person to two
        different places.
        """
        if self.model is None or self.codec is None:
            return
        try:
            from ..codecs import rwaudio
            banks = rwaudio.music_banks_in(self.model)
        except Exception:                                    # noqa: BLE001
            return
        if not banks:
            return
        if self.previews.get(preview.AUDIO):
            return          # a wave bank in the same file already plays
        bank = banks[0]
        # A declared extent larger than the file is the truncation case, and
        # the parser has already reported it; asking the chunk is cheaper and
        # does not depend on the warning's wording.
        try:
            bank.truncated = (bank.chunk.size + 12) > len(self.blob or b"")
        except Exception:                                    # noqa: BLE001
            pass
        self.notes.append(diagnostics.partial(
            "the audio in this file",
            "it is a %s (RenderWare chunk 0x080D), and %s. The chunk tree, "
            "the %d-byte dictionary and the %s payload are all shown; nothing "
            "here is damaged and nothing is being hidden."
            % (bank.label, bank.reason(), bank.dict_size,
               human_size(bank.payload_size)),
            "these banks play and export as WAV, which is most of the "
            "remaining audio in the series — 1,132 of the corpus's 1,766 "
            ".rws files and 98.43% of their bytes."))

    def _note_undecoded_previews(self):
        tracks = self.previews.get(preview.AUDIO) or []
        stuck = [t for t in tracks if not t.playable]
        if tracks and stuck:
            self.notes.append(diagnostics.partial(
                "%d of %d sounds" % (len(stuck), len(tracks)),
                "SRC knows how they are stored but can't decode them yet, so "
                "they are listed and cannot be played."))

    @property
    def failed(self):
        return self.model is None

    @property
    def declined(self):
        """Did a codec read this file and *decide* it is a layout it does not
        model, as opposed to failing on it?

        The distinction is `diagnostics.located()`'s: an exception naming the
        field, the offset and the structural path it stopped at came from a
        deliberate check, and a file that fails one is a good file from a build
        -- or a game — the project has not documented. A truncated PNG is not
        that, and neither is a parser defect.
        """
        return any(n.title == diagnostics.UNDOCUMENTED_VARIANT
                   or n.title == diagnostics.INCOMPLETE_ASSET
                   and n.severity == "warning"     # its bytes are still there
                   for n in self.notes)

    @property
    def openable(self):
        """Can this be *shown*, as opposed to merely constructed?

        Three cases, and the middle one is the change:

        * **Parsed.** Shown, as always.
        * **Declined** — a codec read it and said which check failed. Shown.
          There is a great deal behind the tabs for such a file: hex, the
          identification, the named field it stopped on, and the capability
          report saying which of the SDK's ten abilities that leaves. Refusing
          it was the strongest possible way of saying "we know nothing about
          this" about a file the SDK can describe precisely, and it is what made
          every Burnout 1 world vanish into a modal while the view stayed on the
          previous asset.
        * **Failed** — unreadable bytes, a truncated file, a parser defect.
          Not shown. The original reasoning still holds here: there is nothing
          behind the tabs, the file is not a documented variant of anything, and
          committing to it would replace a good view with an empty one. That was
          a real bug once ("the snap-back") and this is the half of the rule
          that fixed it.

        A file of no byte that has a model is a room (`_open_room`).
        """
        if not self.blob:
            return self.model is not None
        if self.codec is None:
            return True          # hex only, and always has been
        if self.model is None:
            return self.declined
        return True

    @property
    def scene(self):
        return self.previews.get(preview.SCENE)

    @property
    def audio(self):
        return self.previews.get(preview.AUDIO) or []

    @property
    def headline(self):
        """The worst thing worth telling the user, or None."""
        for note in self.notes:
            if note.severity == "error":
                return note
        return self.notes[0] if self.notes else None

    @property
    def declared_label(self):
        """What the file's **name** claims. Kept as its own property.

        `describe()` rather than `by_ext()`: `.dat` is at least six formats, so
        the extension names none of them and the **stem** names all of them.
        This used to be `format_label` and used to be the only answer the window
        title had — which is how the Explorer came to print `M2V` over files it
        had never opened as one.
        """
        d = formats.describe(self.path)
        if d is not None:
            return d[0]
        return self.codec.name if self.codec else "unrecognized"

    @property
    def detected_label(self):
        """What the file's **bytes** are, or "" when no probe claimed them."""
        v = self.verdict
        if v is None or v.detected is None:
            return ""
        return v.detected.label

    @property
    def format_label(self):
        """The one line at the top of the window.

        **Content first, and the name second when they differ.** A user looking
        at `INTRO2.M2V` is told *PlayStation 2 executable (ELF32 MIPS)* if that
        is what it holds, with the filename's claim in parentheses behind it, so
        the disguise is visible at a glance rather than buried in a tab.

        Where the two agree — which is 29,000 of the corpus's 30,248 files --
        this reads exactly as it always did, because the detected label and the
        declared label are the same sentence. That is the test of the change
        being principled rather than noisy: it says something new only where
        there is something new to say.
        """
        v = self.verdict
        declared = self.declared_label
        if self.codec is not None and self.codec.name in READ_WHOLE:
            return self.codec.title
        if v is None or v.detected is None:
            return declared
        # Seventeen files of the corpus were named after a reader that had not
        # read them (2026-12-25): a WipEout archive was a *Ghost recording*.
        reader = READ_BY.search(v.detected.label)
        if reader and self.codec is not None and reader[1] != self.codec.name:
            return self.codec.title
        if not v.mismatched:
            return declared if v.declared is not None else v.detected.label
        return "%s  (named %s)" % (v.detected.label, declared)

    @property
    def confidence_text(self):
        """`"5 of 5 checks"`, or "". **Never a percentage.**

        A percentage would be a number this SDK invented; `5 of 5 checks` names
        its own denominator and the Capabilities pane can list the five.
        """
        v = self.verdict
        if v is None or v.detected is None or not v.detected.attempted:
            return ""
        passed, attempted = v.detected.confidence
        return "%d of %d checks" % (passed, attempted)

#: Codecs that know a file by every record in it, where a probe of its first
#: bytes knows nothing or errs. The symbol lists of three programs were called
#: a movie (`B4Extern.pmf`, by its name) and a ghost recording (`B3DEBUG.MAP`),
#: and 72 movies of other demos (`.PSS`) a track, which played all the same.
READ_WHOLE = ("binmap", "mpeg-ps")
#: The reader a detected label names.
READ_BY = re.compile(r"\(read by the ([\w-]+) codec\)")

#: The platform a codec `Context` is given when **nothing** witnessed one --
#: no probe answered for this content and no directory names a platform.
#:
#: It is PS2 because that is the platform this SDK's codecs were written
#: against and a `Context` must carry something; it is a **named constant with
#: a witness of `""`** because the previous spelling, `or "ps2"` inside the
#: `Context` call, was indistinguishable in the product from a measurement.
#: The Platform row says "assumed" for it, in as many words.
ASSUMED_PLATFORM = "ps2"

#: The four questions that used to be one word called "format", and the order
#: a person reads them in. Container is what the file is *called* and how it
#: travels; content is what the bytes *are*; codec is which reader the SDK will
#: use; purpose is what the thing is *for*. `core.identify.Description` owns
#: the answers — this table only owns the labels.
IDENTITY_FIELDS = ("Container", "Detected content", "Codec", "Purpose")


def identification_rows(a):
    """`[(field, value)]` — the Metadata pane's pinned identification block.

    **Four fields, then the evidence for them.** Before this the pane had one
    row called "format", which forced a `.m2v` holding Sony's authentication
    module to be described by whichever of four different answers happened to
    be chosen — and three of them were wrong.

    Everything here is read from `core.identify` and `core.attestation`.
    This function decides *layout*; it decides nothing about identification,
    which is why a new probe or a new census reaches the pane by existing.

    **Confidence is `9 of 12 checks`, never a percentage.** A percentage is a
    number this SDK would have invented; the fraction names its own denominator
    and the row beneath it lists the numerator.
    """
    v = getattr(a, "verdict", None)
    rows = [("File name", os.path.basename(a.path))]
    if v is None:
        rows.append(("Container", a.declared_label))
        return tuple(rows)

    d = v.describe()
    named = ("%s (from the %s)" % (v.declared.label, v.declared.how)
             if v.declared is not None
             else "nothing in the catalog names this extension")
    rows.append(("Container", "%s — %s" % (d.container, named)))
    rows.append(("Detected content",
                 d.content if v.detected is not None
                 else "not identified"))
    rows.append(("Codec", d.codec or
                 "none — the SDK has no reader for this content"))
    if d.purpose:
        rows.append(("Purpose", d.purpose))
    # **After the four questions, never among them.** `srcexplorer`'s
    # `test_adapter_core_asset` asserts `meta[1:4]` is Container / Detected
    # content / Codec, so a fifth row inserted higher would move three rows
    # that a test and a reader both expect where they are.
    rows.extend(_platform_rows(a, v))

    if v.detected is not None and v.detected.attempted:
        rows.append(("Confidence", "%d of %d checks"
                     % (v.detected.passed, v.detected.attempted)))
    # ASCII separators on purpose: these rows reach a developer log and a
    # console as well as a Tk label, and a cp932 terminal cannot encode a
    # middle dot. The GUI is Unicode; the log is not guaranteed to be.
    if v.detected is not None:
        reasons = v.detected.reasons()
        if reasons:
            rows.append(("Reason", "; ".join(reasons)))
        if v.detected.failures():
            rows.append(("Not established", "; ".join(v.detected.failures())))
        if v.detected.note:
            rows.append(("Note", v.detected.note))

    rows.extend(_attestation_rows(v))
    rows.extend(_concern_rows(v))
    return tuple(rows)


def _platform_rows(a, v):
    """The Platform row -- **the value and who says so, never one alone**.

    There was no platform row at all on the Metadata pane, and the only
    "Platform" anywhere on an asset document was the Advanced page's, which
    reads `codecs.base.Codec.platform`: a *registry* fact saying what a reader
    is for, drawn over a file it says nothing about. It reads `any` on a `.bgv`
    while `BGV_TITLE` calls the same file `PS2/PSP` and the bytes are Xbox --
    three answers, none of them about these bytes.

    So the row names the reading and its witness together, in
    `core.buildid.WITNESSES`' vocabulary, and spells out what the weak ones are
    worth. Silent when `OpenAsset` never got as far as choosing one.
    """
    platform = getattr(a, "platform", "") or ""
    if not platform:
        return ()
    witness = getattr(a, "platform_witness", "") or ""
    if witness == "content":
        note = "read from this file's own bytes"
    elif witness == "name":
        note = ("read from a directory name -- a claim about the build, not "
                "evidence from it; no content probe answered for this format")
    else:
        note = ("assumed: no probe answered and no directory names one, and "
                "the reader has to be given a platform, so the assumption is "
                "recorded here rather than made silently")
    row = "%s -- %s (witness: %s)" % (identity.platform_label(platform),
                                      note, witness or "none")
    if v is not None and v.platform == identify_mod.PLATFORM_UNRESOLVED:
        row += ("; a probe did read these bytes and its own oracles "
                "disagree, which is a measurement and not an answer")
    return (("Platform", row),)


def _attestation_rows(v):
    """The polymorphism block — *"this name is known to hold N things"*.

    **Presented as ordinary, because it is.** The census measures what each
    extension actually carries across the whole corpus, so an extension with
    two attested usages is a fact about Criterion's naming rather than an
    anomaly about this file. A tick marks the one detected here.

    Silent when the census has never been run, and silent when an extension has
    exactly one usage — a list of one is not a list.
    """
    from ..core import attestation
    if not attestation.available():
        return ()
    uses = v.attested()
    if len(uses) < 2:
        return ()
    here = v.detected.probe if v.detected is not None else ""
    lines = []
    for u in uses:
        mark = "[x]" if u.probe == here else "[ ]"
        lines.append("%s %s (%s file%s)"
                     % (mark, u.content, "{:,}".format(u.files),
                        "" if u.files == 1 else "s"))
    return (("Known content types",
             "%d attested under %s:  %s"
             % (len(uses), v.ext or "this name", "   ".join(lines))),)


def _concern_rows(v):
    """Only what is genuinely uncertain. **Polymorphism is not a concern.**"""
    out = []
    for c in v.concerns():
        out.append(("Uncertain — %s" % c.kind, c.detail))
    return out


# **This function is Tk-free to import and, since Stage 9, to call**
# (register row RC-P1b, closed). It asks `core.verbs.for_codec`, and until
# Stage 9 that function built its answers by *importing* the Tk panels and
# reading their method names, so importing this module pulled no Tk while
# calling `capability_line` did. Measured 2026-09-06 on `PLAYCARS/BUS.PCF`:
# `tkinter` stayed out of `sys.modules` through `OpenAsset`,
# `identification_rows` and `export_dict`, and arrived through three separate
# chains when this function answered "preview, export, validate".
#
# `core.verbs` reads the panel modules with `ast` now and imports none of
# them; see the block above `_panel_verbs` there for why that route was taken
# over a declared table. The verdicts did not move: `for_codec` over all 28
# registered codecs is byte-identical before and after, and
# `tests/test_tkfree.TheTkRoutesThatAreLeftTests` was inverted in the same
# commit to assert the absence it used to assert the presence of.
def capability_line(a, locator=None):
    """What a person can do with this asset, in verbs.

    **`codec: bgv  [R]` was two internal facts and one misleading one.**
    `Codec.capabilities()` returns `R` unless `round_trip_proven` is set,
    and that flag grades a *codec* against every version it reads — so a
    retail Burnout 3 car read `[R]`, meaning read-only, on the same build
    whose *Apply edits...* button writes one back and whose *Rebuild &
    verify...* button re-emits it byte for byte. A modder reading `[R]`
    beside an enabled write button learns not to trust the labels.

    `core.verbs` is the module that answers this question for the
    Supported formats window, so it answers it here.

    **The line is the capabilities; the codec is the caller's** (RC-C23).
    This used to end `"   (bgv)"`, and the internal name is still worth
    printing — a bug report that carries it is worth more than one that does
    not — but it is not a capability, it is an identity, and a surface that
    already prints the format elsewhere was printing it twice. So the shell
    that wants it appends it: `tools.explorer_gui.Explorer._capability_line`
    does, and Explorer Next's `adapter/compose.capability_line`, which
    reproduced this composition verbatim and asserted equality with it, can
    stop reproducing it.
    """
    if a.codec is None:
        return "no reader for this format - shown as bytes"
    from ..core import verbs as verbs_mod
    try:
        # `getattr`: an asset without a model (a format-level caller, and
        # `test_verbs`' minimal asset) is asked about the format. A plain
        # attribute read raised inside this `try` and turned every verb into
        # "open and inspect" (inherited from RC19, fixed RC21).
        verdicts = verbs_mod.for_codec(a.codec, model=getattr(a, "model", None),
                                      locator=locator)
    except Exception as exc:                             # noqa: BLE001
        devlog.exception(exc, "reading this codec's verbs")
        verdicts = []
    can = [v.verb for v in verdicts if v.state == verbs_mod.EXPOSED]
    # `view`, not `preview`. `core.verbs.VERBS` has both and a codec that
    # emits a scene reports the first — so the first draft of this line
    # understated every previewable format in the corpus, which is the
    # direction that is merely unhelpful rather than untrue, and is still
    # wrong.
    # **`edit` and `replace` are one word to a user and two verbs here,
    # and they do not mean the same thing.** *Apply edits* writes the file
    # back; the Image pane's *Import edited...* deliberately never writes
    # in place, because a texture import is what somebody runs on a disc
    # they ripped once. Saying "write back" about a `.dic` would promise
    # the thing that panel refuses to do. Showing neither — which is what
    # this line did until `edit` started being measured — understates a
    # format the product can edit.
    if "replace" in can:
        can = [v for v in can if v != "edit"]
    order = ("view", "export", "replace", "edit", "rebuild", "validate")
    words = {"view": "preview", "export": "export",
             "replace": "edit and write back",
             "edit": "edit and save as a new file",
             "rebuild": "rebuild", "validate": "validate"}
    shown = [words[v] for v in order if v in can]
    return ", ".join(shown) if shown else "open and inspect"


#: How many per-file rebuild answers are remembered at once. Bounded because an
#: unbounded one is a leak with good manners: a corpus sweep opens thousands of
#: files in one process. 24 is four documents' worth of redraws deep, and an
#: `Availability` is a state, a sentence and a small dict — kilobytes, not the
#: blobs, which are deliberately **not** held here.
REBUILD_CACHE_ENTRIES = 24

_REBUILD_CACHE = collections.OrderedDict()
_REBUILD_LOCK = threading.Lock()
#: `asked` counts the calls that reached the cache -- an unauthorized codec, an
#: unparsed file and anything over the ceiling are answered before it and
#: counted nowhere, because none of them ran a build. `measured` counts round
#: trips actually run, and the difference is what the cache saved. Exported
#: rather than inferred, because *"the cache works"* is a claim a test has to
#: be able to fail.
_REBUILD_STATS = {"asked": 0, "measured": 0, "hits": 0}


def rebuild_cache_stats():
    """`{"asked", "measured", "hits", "entries"}` — a copy, never the dict."""
    with _REBUILD_LOCK:
        out = dict(_REBUILD_STATS)
        out["entries"] = len(_REBUILD_CACHE)
    return out


def rebuild_cache_clear():
    """Forget every remembered answer. For tests and for a corpus re-scan."""
    with _REBUILD_LOCK:
        _REBUILD_CACHE.clear()
        for key in _REBUILD_STATS:
            _REBUILD_STATS[key] = 0


def rebuild_availability(codec, model, blob, ctx, sha256=""):
    """`codecs.base.rebuild_availability`, memoized on `(codec, sha256)`.

    **Why a cache is load-bearing and not polish** (revalidation id E-1). The
    rebuild row is now a measurement, and `srcexplorer/adapter/session.py`
    composes the view on open *and* rebuilds documents afterwards, so the
    unmemoized cost is paid once per redraw of a page nobody changed. The key
    is content-addressed — `core/identity.py` already hashes the blob on open,
    so the digest costs nothing here — and content addressing is what makes the
    answer safe to reuse: same codec, same bytes, same trip.

    The key is deliberately **not** the path. Two locators can name one file
    (`image!inner/path` and the extracted copy), and one path can name two
    files across an edit.

    Nothing is cached above `codecs.base.REBUILD_CEILING_BYTES`: that answer is
    a refusal to attempt, it costs a comparison, and hashing three gigabytes to
    remember it would cost more than the thing it avoids.
    """
    if codec is not None and codec_base.authoring_refusal(codec, model, 'rebuild'):
        return codec_base.rebuild_availability(codec, model, blob, ctx)
    if codec is None:
        return None
    ceiling = codec_base.REBUILD_CEILING_BYTES
    if not codec.round_trip_proven or model is None or len(blob) > ceiling:
        return codec_base.rebuild_availability(codec, model, blob, ctx)
    if not sha256:
        sha256 = hashlib.sha256(blob).hexdigest()
    key = (codec.name, sha256)
    with _REBUILD_LOCK:
        _REBUILD_STATS["asked"] += 1
        held = _REBUILD_CACHE.get(key)
        if held is not None:
            _REBUILD_CACHE.move_to_end(key)
            _REBUILD_STATS["hits"] += 1
            return held
        _REBUILD_STATS["measured"] += 1
    # Measured outside the lock: a round trip is seconds and a second thread
    # asking about a *different* file must not wait behind it. Two threads
    # racing on the same key each measure once and store the same answer,
    # which costs one extra trip and never a wrong one.
    row = codec_base.rebuild_availability(codec, model, blob, ctx)
    with _REBUILD_LOCK:
        _REBUILD_CACHE[key] = row
        _REBUILD_CACHE.move_to_end(key)
        while len(_REBUILD_CACHE) > REBUILD_CACHE_ENTRIES:
            _REBUILD_CACHE.popitem(last=False)
    return row


def capability_report(a, path=None, rebuild=True):
    """`[(name, core.capability.Availability)]` — what can be done with *this*
    opened asset, measured from its own bytes.

    The door for `codecs.base.capability_report`, which takes seven arguments
    that are all fields of an `OpenAsset` and are all this object's business
    (register row **RC-K9**). A surface asking *"what can I do with this
    file?"* was assembling that call itself — `a.codec, a.model, a.blob,
    a.ctx, a.report, a.previews` — and so had to import a codec module to ask
    a question about an asset. It asks the asset now.

    `path` is the locator to report against when it is not `a.path` — an
    archive member's `image!inner/path` spelling, which is what a shell shows
    the person and not where the bytes were read from.

    The value type is `core.session.OpenExecutable.report()`'s, deliberately,
    so one renderer serves both; `capability_line` above is the same answer in
    a sentence rather than a table.

    `rebuild=False` leaves out the row that answers *can this file be written
    back*, and does not run the rebuild behind it.
    """
    digest = a.asset.sha256 if getattr(a, "asset", None) is not None else ""
    return codec_base.capability_report(
        a.codec, a.model, a.blob, a.ctx, a.report, a.previews,
        path if path is not None else getattr(a, "path", None),
        rebuild=rebuild_availability(a.codec, a.model, a.blob, a.ctx, digest)
        if rebuild else False)


def export_dict(a):
    d = {
        "asset": a.asset.as_dict() if a.asset else {"path": a.path},
        "diagnostics": [n.as_dict() for n in a.notes],
        "codec": a.codec.name if a.codec else None,
        "capabilities": capabilities(a) if a.codec else None,
        "validation": {
            "ok": a.report.ok if a.report else None,
            "stats": a.report.stats if a.report else {},
            "issues": [i._asdict() for i in a.report.issues] if a.report
            else [],
        },
        "evidence": [c.as_dict() for c in evidence_ledger(a)] if a.codec
        else [],
        "outline": a.outline.to_dict() if a.outline else None,
    }
    if a.scene is not None:
        d["geometry"] = {
            "meshes": len(a.scene.meshes),
            "vertices": a.scene.vertex_count(),
            "triangles": a.scene.triangle_count(),
            "bounds": [list(x) for x in a.scene.bounds()],
        }
    if a.audio:
        d["audio"] = [
            {"label": t.label, "playable": t.playable,
             "offset": t.offset, "size": t.size,
             "columns": list(t.columns), "note": t.note}
            for t in a.audio]
    scope = capability_scope(a)
    if scope:
        d['capability_scope'] = scope
    return d


def no_reader_text(a):
    """The *"identified, and no codec reads it"* sentence, or `""`.

    Read off the note the diagnosis layer already wrote rather than composed
    again here, so a pane that borrows it cannot say something the Validation
    tab does not. Only for a file with **no codec**: where one parsed, its own
    panes speak for it and this would talk over them.
    """
    if getattr(a, "codec", None) is not None:
        return ""
    for note in getattr(a, "notes", ()) or ():
        if getattr(note, "title", "") == diagnostics.CODEC_NOT_IMPLEMENTED:
            return getattr(note, "what", "") or ""
    return ""


def audio_lives_in_the_video_tab(a):
    """The sentence for a file whose audio the *video* pane owns, or `""`.

    Read from the offer the video pane was given, so this can never claim a
    track the codec did not find.
    """
    off = getattr(a, "audio_edit", None)
    if off is None or not off.available:
        return ""
    return ("This file's audio is a track inside its video container, so it "
            "lives on the Video tab — listed under Lossless streams, and "
            "extractable as a .wav with Extract audio. %s" % off.summary())


def first_note_text(a, about):
    """The text of the asset's note whose subject starts with `about`.

    Matched on the note's own subject rather than on a flag, so a panel gets
    the sentence the diagnosis layer wrote and never a paraphrase of it.
    Returns `""` when nothing applies, which is the ordinary case and must
    leave the panel's own wording alone.
    """
    for note in getattr(a, "notes", ()) or ():
        try:
            if str(getattr(note, "what", "")).startswith(about):
                return note.text()
        except Exception:                                    # noqa: BLE001
            continue
    return ""

#: The guides the Help menu offers, in the order a person needs them.
#: Filenames rather than paths: `explorer_gui._help_path` searches the
#: places a release and a checkout each put them, so the menu works in
#: both.
HELP_DOCS = (
    ("Getting started", "GETTING_STARTED.md"),
    ("Your first vehicle edit", "FIRST_VEHICLE_EDIT.md"),
    ("Create a vehicle from scratch", "CREATE_A_VEHICLE.md"),
    ("The Vehicle Modeller's Atlas", "b3-vehicle-atlas.html"),
    ("Known limitations", "KNOWN_LIMITATIONS.md"),
    ("How to report a bug", "REPORT_A_BUG.md"),
)


def authoring_refusal(asset, operation='build'):
    if asset is None:
        return ''
    return codec_base.authoring_refusal(getattr(asset, 'codec', None), getattr(asset, 'model', None), operation)

def capabilities(asset):
    return codec_base.model_capabilities(getattr(asset, 'codec', None), getattr(asset, 'model', None))

def evidence_ledger(asset):
    return codec_base.model_ledger(asset.codec, getattr(asset, 'model', None))

def capability_scope(asset):
    hook = getattr(getattr(asset, 'codec', None), 'capability_overrides', None)
    rows = hook(asset.model, asset.report, asset.previews) if callable(hook) else {}
    return {name: {'state': value.state, 'reason': value.reason, 'measured': value.measured}
            for name, value in rows.items()}

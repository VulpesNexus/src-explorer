"""EXPLORE surface. Explicit, copied-output batch exports. Never open documents
or replace sources."""
import os
from pathlib import Path
from . import bootstrap
bootstrap.ensure()


def standalone_available(locator):
    """Cheap host availability only; opening a member remains an explicit action."""
    from srcsdk.core.locator import parse
    try:
        return bool(locator and os.path.exists(parse(locator).host))
    except (ValueError, OSError):
        return False


def recent_groups(items):
    from srcsdk.core.locator import parse
    files, games = [], []
    for item in items:
        try:
            loc = parse(item.locator)
            game = not loc.segments and (os.path.isdir(loc.host) or
                    Path(loc.host).suffix.lower() in {'.iso', '.xiso', '.gcm', '.cso', '.chd', '.wbfs'})
        except (ValueError, OSError):
            game = False
        (games if game else files).append(item)
    return files, games


def stop_writing(on: bool) -> None:
    """While on, no export starts another file and a long copy ends; what is
    finished stays (``core.atomicwrite``). The window sets it as it closes."""
    from srcsdk.core import atomicwrite                        # noqa: PLC0415
    (atomicwrite.stopping.set if on else atomicwrite.stopping.clear)()


def unfinished() -> list[str]:
    """The scratch files that stay behind if the program ends now."""
    from srcsdk.core import atomicwrite                        # noqa: PLC0415
    return atomicwrite.unfinished()


def clear_unfinished(paths) -> list[str]:
    """Remove those of an earlier run; what could not be removed is left."""
    from srcsdk.core import atomicwrite                        # noqa: PLC0415
    return atomicwrite.clear_unfinished(paths)


#: The families (``listing.format_family``) whose files are drawn in 3D, and
#: those with pictures. A track's files count for both: it is exported whole.
MODELS = frozenset({"car", "traffic", "geometry", "world"})
PICTURES = frozenset({"car", "traffic", "texture", "world"})


#: ``(mode of export_files, what its button says, the families it takes)``. The
#: one the guide recommends comes first.
OFFERS = (("scene", "Export 3D scenes (glTF)", MODELS),
          ("mesh", "Export meshes (OBJ)", MODELS),
          ("textures", "Export textures", PICTURES),
          ("audio", "Export sounds as WAV", frozenset({"audio"})))


def takes(mode, address, family):
    """Whether a file can go through an export of :data:`OFFERS`. Nintendo DS
    files are of one family, and the ending says which are models."""
    if family == "ds" and str(address).casefold().endswith(('.eff', '.lst')):
        family = "geometry"
    return any(family in families for held, _label, families in OFFERS if held == mode)


def export_files(entries, destination, source_roots=(), mode='raw', surface=None):
    """Each selected file gets a unique output; failures don't erase successful
    copies. *Stop* takes all of them back."""
    from . import leftovers, tasks_export
    from srcsdk.core.locator import parse
    target = Path(destination).resolve()
    roots = [Path(root).resolve() for root in source_roots if root]
    roots += [Path(parse(locator).host).resolve() for locator, _name in entries]
    for root in roots:
        if target == root or (root.is_dir() and target.is_relative_to(root)):
            raise ValueError('Choose an export folder outside the original game or source folder.')
    for number in range(1, 10000):
        outdir = target / ('SRC export' if number == 1 else 'SRC export %d' % number)
        folder = target / (outdir.name + leftovers.UNFINISHED)
        if not outdir.exists() and not folder.exists():
            break
    else:
        raise ValueError('No unused export folder name is available.')
    with leftovers.unfinished(str(folder)), tasks_export.stoppable(surface):
        folder.mkdir()
        written, errors, same, cut = _copies(entries, str(folder), mode, surface)
        files = tasks_export.settle(str(folder), str(outdir), written)
    return dict(outdir=str(outdir), files=files, errors=tuple(errors), same=tuple(same),
                cut=tuple(cut))


def _copies(entries, outdir, mode, surface):
    """``(files written, (name, why) of what was not, names of the files that
    are parts of a track written already, names of the copies whose disc image
    holds only a part of them)``. A model goes out as its page would
    open: a track whole, and in it what the switches start with."""
    from . import tasks_export, tasks_preview, tasks_track_scene
    from .tasks_scene import open_model as OpenAsset
    written, errors, same, cut, tracks = [], [], [], [], set()
    for index, (locator, name) in enumerate(entries):
        if surface is not None:
            surface.raise_if_cancelled()
            surface.report('Exporting %s (%d of %d)' % (name, index + 1, len(entries)))
        try:
            if mode == 'raw':
                result = tasks_preview.save_as_is(locator, tasks_export.copy_path(
                    locator, outdir, name))
                if result.note:
                    cut.append(name)
            else:
                offer = tasks_track_scene.offer(locator) if mode != 'audio' else None
                if offer is not None and offer.supported:
                    if offer.world in tracks:
                        same.append(name)
                        continue
                    tracks.add(offer.world)
                asset = OpenAsset(locator)
                if asset.failed:
                    raise ValueError('The selected file could not be opened for export.')
                if mode in ('scene', 'mesh'):
                    result = getattr(tasks_export, mode)(asset, outdir, surface, tasks_export.opens_whole(asset))
                elif offer is not None and offer.supported:
                    result = tasks_export.track_textures([offer.world], outdir, surface)
                else:
                    result = getattr(tasks_export, mode)(asset, outdir)
            written.extend(result.files)
        except Exception as exc:
            # A cancellation is a control signal, never a per-file failure.
            if surface is not None:
                surface.raise_if_cancelled()
            errors.append((name, str(exc)))
    return written, errors, same, cut

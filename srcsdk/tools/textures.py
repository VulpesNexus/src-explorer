r"""
srcsdk.tools.textures — edit a Burnout texture in any image editor.

    python -m srcsdk.tools.textures export <file> <outdir>
    python -m srcsdk.tools.textures import <file> <indir> <out-file>
    python -m srcsdk.tools.textures check  <file>

**The first authoring path the SDK has for a pixel.** Everything it wrote
before this was gameplay data; a texture could be looked at and never changed,
on any platform, in any format.

Which files it covers is **not written down here**: it is
`model.texturecapability`'s registry, which each codec fills for the format it
owns (RC-T3). Today that is `.pss` worlds, `.dic` dictionaries and `.bgv`/`.btv`
vehicles — a track's rasters and a car's own skin with every color scheme over
it. A container joins by registering in its own codec, and no line in this file
changes.

What a user actually does
-------------------------
1. `export` writes one **indexed PNG per texture**. Any editor opens it. The
   palette is the game's own, in `PLTE` + `tRNS`, and the RenderWare scalars
   ride along in `tEXt` so nothing is lost on the way out.
2. Edit the pixels, or the palette, or both. Keep the size, the bit depth and
   the filename.
3. `import` reads the folder back, works out **what moved**, and writes a copy
   of the original file with those bytes replaced. Everything else is carried
   verbatim, byte for byte.

The property that makes it safe: **exporting and re-importing without editing
anything produces no change at all.** Not a rewritten file that happens to
match — zero substitutions, reported as such. Run `check` to see it on your
own file before trusting the tool with a texture you care about.

What it refuses, and why that is the point
------------------------------------------
Changing a texture's **size or bit depth** is refused, naming both shapes. A
raster's extent is declared in structures around it and its neighbors are
addressed by absolute offset, so resizing one is a relayout of the containing
file — the same obstacle as adding a `.bgd` record (T120). A tool that padded
instead would hand back a file that parses and renders garbage.

Nothing is written in place, ever. The output path is a separate file the
caller names, because the alternative is a tool that edits a game the user may
not have a second copy of.

Stdlib-only apart from the SDK.
"""
import argparse
import collections
import collections.abc          # `import collections` alone does not bind it
import os
import sys

from .. import codecs as _codecs          # noqa: F401  fills the registry
from ..core import atomicwrite
from ..model import export as export_mod, texture as texture_mod
from ..model import texturecapability as tc


class _Containers(collections.abc.Mapping):
    """Which extensions have a texture route, mapped to the provider.

    **A view over `model.texturecapability`'s registry, never a second list.**
    This used to be a hand-written table of extension to `(kind, codec class,
    site producer)`, so *"which files hold a writable raster?"* had two owners:
    the codec, which knows, and this tool, which had copied the answer. The
    copy is how a `.bgv` came to be told *"nothing writes a CGtTexture back"*
    by a tool that could not have known whether anything did (RC-T3).

    Live rather than a snapshot: a provider registered after import — which is
    exactly what `TestANewContainerNeedsNoEditAnywhere` does — appears here
    with no edit in this file, which is the property the registry exists for.
    """

    def __getitem__(self, ext):
        provider = tc.provider_for_extension(ext)
        if provider is None:
            raise KeyError(ext)
        return provider

    def __iter__(self):
        return iter(tc.extensions())

    def __len__(self):
        return len(tc.extensions())

    def __repr__(self):
        return "{%s}" % ", ".join(
            "%r: %r" % (ext, tc.provider_for_extension(ext).name)
            for ext in tc.extensions())


CONTAINERS = _Containers()

#: Extensions a user will reach for that hold no raster, and where to go
#: instead. `.psw`/`.p2w` are the *geometry* halves of a world — they carry no
#: `RwRaster` at all, and an earlier version of this tool listed them as
#: supported and then failed to parse 60 files. **Name the thing, then the
#: file**: a modder looking for a track's textures does not know that the
#: pixels are in the sibling.
#:
#: **Unclaimed extensions only.** `.bgv` was here, saying a Burnout 3 car's
#: pixels are not writable and pointing at *Create vehicle -> Paint...*. That
#: sentence was measured false on 3,127 of 3,127 PS2 cars, and the entry left
#: in place would have made this tool redirect a file it can now write. Deleted
#: with the vehicle provider's registration (hazard 1 of
#: `BGV_TEXTURE_INTEGRATION` §8, RC-T1); `test_ps2encode` asserts the two
#: tables stay disjoint, which is what would have caught it.
ELSEWHERE = {
    ".psw": "a world's textures are in its .PSS sibling, not the .PSW",
    ".p2w": "a world's textures are in its .PSS sibling, not the .P2W",
    # RC23: the skin is written with the car (`model.vehicleskinb2` through
    # `tools.rcxreturn`), into both models at once, so this tool sends a
    # person there rather than replacing one model's raster on its own.
    ".rcx": "a car's skin is written with the car: open the .RCX, send it to "
            "Blender, paint and save, and SRC writes it into both models",
    ".rcf": "a car's skin is written with the car: open the .RCF, send it to "
            "Blender, paint and save, and SRC writes it into both models",
    ".bgd": "a Burnout 3 track's textures are not in its .BGD",
}


def _read(path):
    """The asset's bytes — `core.openable`, never builtin `open`.

    `path` may be a disc locator (`image!/INTERNAL/PATH`). See RC12 B-1:
    three enabled Blender verbs, three `FileNotFoundError`s, one builtin
    `open` apiece.
    """
    from ..core import openable
    return openable.read_bytes(path)


def provider_for(path):
    """The registered texture provider for `path`, or raise with the reason.

    The refusal names the extensions that *are* supported rather than only the
    one that is not, because a user who reached for a `.rcx` needs to know
    where to go next. Both halves of the sentence are the registry's:
    `ELSEWHERE` says where this file's pixels actually live, and the list of
    what can be written is `CONTAINERS`, which is the registry itself.
    """
    ext = os.path.splitext(path or "")[1].lower()
    # `tc.provider_for`, not the extension alone: a Generation 2/3
    # `STATIC.DAT` is claimed by the codec that identifies it, not by `.dat`.
    provider = tc.provider_for(path)
    if provider is None:
        raise SystemExit(
            "%s: %s\nWritable texture containers: %s"
            % (os.path.basename(path or ""),
               ELSEWHERE.get(ext, "this file holds no texture container the "
                                  "SDK can write"),
               ", ".join(sorted(CONTAINERS))))
    return provider


def open_container(path):
    """`(blob, sites)` for a **flat** container, or raise with the reason.

    The door into `textureedit.plan_sites`, and only some containers have one.
    A `.bgv` does not: a car is one index plane with up to eight palettes over
    it at declared origins in a single PSMCT32 buffer, which no list of
    independent sites describes — so its provider states `container = None` and
    this says so instead of composing a site the wrong planner would then
    write. Ask `editable_images`, `write_import` or the provider for a vehicle.
    """
    provider = provider_for(path)
    if provider.container is None:
        raise SystemExit(
            "%s: a %s's textures are not a flat list of rasters, so this door "
            "does not open one. %s reads it; the export, import and check "
            "verbs of this tool go through the provider and work on it."
            % (os.path.basename(path or ""), provider.name, provider.owner))
    return provider.container(path)


def editable_images(path):
    """`{name: Image}` for a file, or `{}` when nothing here is writable.

    **The question a frontend asks**, and it must not be answered by a second
    reading of `CONTAINERS`: a panel that decided for itself which extensions
    are editable would be the frontend restating an SDK fact, which is how the
    Blender sidebar came to name a kind the SDK had renamed. Returns empty for
    an unsupported file rather than raising, because "this asset has no
    editable texture" is a normal answer to a user opening a `.rcx`.
    """
    provider = tc.provider_for(path)
    if provider is None:
        return {}
    try:
        return provider.images(path)
    except Exception:                                      # noqa: BLE001
        return {}


class ImportRefused(ValueError):
    """A texture import this tool will not perform, carrying the reason."""


def destination_refusal(path, outpath):
    """Why `outpath` may not be written from `path`, or `""`. Reads only.

    **A delegate.** :func:`core.atomicwrite.destination_refusal` owns the one
    statement of *"the SDK does not overwrite a game file in place"* now,
    because the refusal and the atomic commit are one vocabulary and the
    project had the rule in three spellings: this one, the model-layer copy at
    `model/texturecapability.py:366`, and a stronger one in the Blender add-on
    (`blender/__init__.py:589`, which normcased when this one did not). Three
    spellings of one rule are three rules, and the add-on's was the only one
    that would have refused the case-variant destination.

    The history is kept here because the call sites are: until 2026-08-31 the
    rule lived only in a Tk callback — `tools.imagepanel.import_edited`
    compared the two paths and warned — so both write paths underneath it,
    `write_import` and the `import` CLI verb, would happily take a source and
    a destination that were the same file. The panel's own comment read as
    though it were duplicating a backend rule; it *was* the rule, and nothing
    programmatic passed through it. The whole source is read and parsed before
    anything is opened for writing, so an in-place import produced a correct
    edit rather than a truncated file — which is why nobody met it.

    **The sentence a person reads is unchanged.** What changed underneath, and
    what this delegation is for: the comparison was
    `os.path.abspath(path) == os.path.abspath(outpath)`, and MEASURED on this
    machine that answers **False** for `CAR1.BGV` against `car1.bgv` while
    `os.path.samefile` answers **True** — a case-variant destination was not
    refused and the original was overwritten. And the old `except Exception:
    return ""` turned any failure of the question into permission to write; a
    rule that fails open is not a rule, so an unanswerable comparison now
    refuses and says why.
    """
    return atomicwrite.destination_refusal(path, outpath)


def write_import(path, indir, outpath):
    """Apply a folder of edited PNGs to `path`, writing `outpath`.

    Returns the `Plan`, so a caller can render what happened. **The file
    writing lives here rather than in the panel** — an Explorer surface may
    not reach storage, and a GUI that opened files itself would be the fourth
    place in this project that learned to.

    Nothing is written when there is nothing to write — a wider condition
    than `plan.is_identity`, and deliberately so: a plan whose every edit was
    REFUSED has no substitutions and is not the identity, and writing an
    identical copy of the source there would report a successful import of an
    edit that was discarded.
    """
    why = destination_refusal(path, outpath)
    if why:
        raise ImportRefused(why)
    provider = provider_for(path)
    plan, _out = provider.write(path, _load_images(indir, _targets(path)),
                                outpath)
    return plan


def _targets(path):
    """`{name: depth}` for every raster this file holds, however it holds one.

    The one question `_load_images` needs answered about the asset, asked of
    the provider so a container with no flat site list can answer it too: a
    vehicle's names are its color schemes and a world's are its rasters, and
    neither this function nor its caller can tell which it is looking at.

    It costs a second read of the asset on an import, because the provider's
    contract takes a path rather than bytes. That is deliberate: the
    alternative is a branch here on whether the container has a flat site list,
    which is exactly the branch the registry exists to delete, and an import is
    an operation a person triggers once.
    """
    return collections.OrderedDict(
        (name, image.depth) for name, image in editable_images(path).items())


def do_export(path, outdir):
    provider = provider_for(path)
    images = provider.images(path)
    if not images:
        print("%s holds no PS2 palettised raster; nothing to export"
              % os.path.basename(path))
        return 0
    if not os.path.isdir(outdir):
        os.makedirs(outdir)
    written = 0
    for name, image in images.items():
        out = os.path.join(outdir,
                           export_mod.safe_name(name or "texture") + ".png")
        # A bare `open(out, "wb")` truncates before it writes, so an export
        # interrupted over a PNG the person had already edited destroyed the
        # edit. It cannot destroy a game asset — this writes into a chosen
        # folder — but the name appearing before the bytes are all there is
        # the same defect either way.
        atomicwrite.write_bytes(out, image.to_png())
        written += 1
    print("%d textures -> %s" % (written, outdir))
    print("Edit the PNGs, keep their size and bit depth, then run `import`.")
    return 0


def _load_images(indir, targets):
    """`{name: Image}` from a folder, keyed by the asset's own name.

    The join is on the file's own name for the texture, recovered from the
    PNG's `srcsdk.name` text where the export put it, and falling back to the
    filename. `export_mod.safe_name` may have flattened a character, so the
    text chunk is the reliable key and the filename is the courtesy one.

    `targets` is `{name: depth}` — `_targets()`'s answer.
    """
    by_safe = dict((export_mod.safe_name(name), name) for name in targets)
    out = {}
    for entry in sorted(os.listdir(indir)):
        if not entry.lower().endswith(".png"):
            continue
        image = texture_mod.Image.from_png(_read(os.path.join(indir, entry)))
        stem = os.path.splitext(entry)[0]
        name = image.name or by_safe.get(stem, stem)
        if name in targets:
            # The PNG's own bit depth is the authority on the index space, but
            # the *raster's* depth is what the encoder must produce, and an
            # editor is free to have widened 4 bpp to 8 while keeping all 16
            # colors. Take the file's depth and let the planner refuse if the
            # palette no longer fits.
            image.depth = targets[name]
        out[name] = image
    return out


def do_import(path, indir, outpath):
    why = destination_refusal(path, outpath)
    if why:
        print("REFUSED: " + why, file=sys.stderr)
        return 2
    provider = provider_for(path)
    images = _load_images(indir, _targets(path))
    blob, plan = provider.plan(path, images)
    print(plan.explain())
    if plan.is_identity:
        print("\nNo file written: nothing changed.")
        return 0
    if not plan.substitutions:
        # **Nothing to write is not the same as nothing wrong.** A run whose
        # every edit was refused, or that compared nothing at all, wrote no
        # file and must not exit 0: a script reading the status code would
        # carry on believing the import landed.
        print("", file=sys.stderr)
        if plan.refusals:
            print("No file written: %d texture(s) were REFUSED, so your edit "
                  "was NOT applied." % len(plan.refusals), file=sys.stderr)
        else:
            print("No file written: nothing in %s could be compared against "
                  "this asset." % indir, file=sys.stderr)
        return 1
    out = plan.apply(blob)
    # Refusal *and* atomicity: `destination_refusal` above says this is not the
    # file that was opened, and `write_bytes` says the destination is either
    # the finished import or whatever it was before — never a truncated
    # container that an asset browser will still try to parse.
    atomicwrite.write_bytes(outpath, out)
    print("\n%s written, %d bytes (%d changed, %.4f%% of the file)"
          % (outpath, len(out), plan.bytes_changed,
             100.0 * plan.bytes_changed / max(1, len(out))))
    return 0


def do_check(path):
    """Prove the identity property on this file, without writing anything."""
    provider = provider_for(path)
    images = provider.images(path)
    _blob, direct = provider.plan(path, images)
    _blob, through_png = provider.plan(
        path,
        collections.OrderedDict(
            (n, texture_mod.Image.from_png(i.to_png(), name=n, depth=i.depth))
            for n, i in images.items()))
    print("%s: %d PS2 rasters" % (os.path.basename(path), len(images)))
    print("  re-encoded directly : %d changes, %d refusals"
          % (len(direct.substitutions), len(direct.refusals)))
    print("  round-tripped as PNG: %d changes, %d refusals"
          % (len(through_png.substitutions), len(through_png.refusals)))
    ok = direct.is_identity and through_png.is_identity
    print("  identity holds      : %s" % ("yes" if ok else "NO"))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="python -m srcsdk.tools.textures",
        description="Export, edit and re-import Burnout PS2 textures.")
    sub = ap.add_subparsers(dest="verb")

    p = sub.add_parser("export", help="write one indexed PNG per texture")
    p.add_argument("file")
    p.add_argument("outdir")

    p = sub.add_parser("import", help="put edited PNGs back into a copy")
    p.add_argument("file")
    p.add_argument("indir")
    p.add_argument("out")

    p = sub.add_parser("check", help="prove an unedited round trip changes "
                                     "nothing")
    p.add_argument("file")

    args = ap.parse_args(argv)
    if args.verb == "export":
        return do_export(args.file, args.outdir)
    if args.verb == "import":
        return do_import(args.file, args.indir, args.out)
    if args.verb == "check":
        return do_check(args.file)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())

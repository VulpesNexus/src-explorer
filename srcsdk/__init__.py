"""
srcsdk — SRCSDK, the Burnout 2 modding SDK.

SRC is Shiny Red Car, the development title of the first Burnout: the package is
named for the engine lineage it reads rather than for one game in it. Burnout 2 is
the supported target; earlier and later titles are a compatibility corpus
(Reversing/Documentation/COMPATIBILITY_CORPUS.md), not additional products.

Layered toolkit (see Reversing/Documentation/SDK_ARCHITECTURE.md):
  core     L0  symbol/type/address oracle, region porting, provenance
  bin      L1  ELF/IRX loader, MIPS disassembler, byte-struct primitives
  codecs   L1  one Codec per asset format (parse + serialize + validate)
  model    L2  format-agnostic domain objects (Track, Car, ValueSet, ...)
  validate L3  round-trip harness, invariants, loader-accept
  runtime  L4  PCSX2 bridge, live inspector, capture recorder
  tools    L5  apps (SRC Explorer, CLI utilities)
  patch    L6  patch/asset compiler + region/platform porter

Design law: the databases are the single source of truth; tools read them.
Reusable infrastructure over one-off decoders. Every parser gains a serializer,
a validator, and a round-trip test before the next format is started.
Stdlib-only below the editor layer; deterministic; no build-time network.
"""

#: **The SDK's number moves when its bytes move between releases** (RC21
#: Candidate 2). It sat at 0.1.0 from RC18 to RC21 Candidate 1 while the SDK
#: changed in every release, and the release README promises that a component
#: whose number is unchanged has not changed; the release driver now compares
#: every component's digest and version with the previous release and refuses
#: a changed component under an unchanged number. 0.2.0: the product
#: capability contract, the replacement-patch composer and the Burnout 2 car
#: journey. 0.3.0 (RC22): Burnout 3 part crumple weights
#: (`model.vehiclepartweights`), the Burnout 2 car project and its validation
#: (`tools.b2carproject`, `tools.b2carvalidate`). 0.3.1 (RC22 Candidate 2):
#: a Burnout 2 car's collision cage follows its reshaped body
#: (`model.rcxhull`). 0.5.0 (RC24): the car project's engine-sound check
#: (`tools.b2enginesound`), car pictures (`tools.b2carpicture`,
#: `tools.b2iconrender`, `model.texsnapshot`) and the shared-file range merge
#: (`dist.rangepatch`), Burnout 3 body crumple weights
#: (`model.vehiclebodyweights`), and the Korean and PAL retail builds.
#: 0.5.1 (RC24 Candidate 2): no behavior changed; the bytes moved with the
#: Explorer's version (`core.version`), so the number moves too.
#: 0.6.1 (RC25 Candidate 2): Explorer's version and its packaged source
#: moved for the track authoring entry-point correction.
#: 0.6.2 (RC25 Candidate 3): verified disc-track preparation and persistent
#: Blender working files for asset bundles.
#: 0.6.3 (RC25 Candidate 4): collision diagnostics and authored mesh preflight.
#: 0.6.4 (RC25 Candidate 5): packaged Explorer Blender open correction.
#: 0.6.5 (RC25 Candidate 6): B2 PS2 world-mesh topology rebuild and return.
#: 0.6.6 (RC25 Candidate 7): reject partial track return on discarded edits.
#: 0.6.7 (RC25 Candidate 8): bounded fresh-track weather fields.
#: 0.7.0 (Explorer 1.18.0): whole tracks of every console with their light and
#: shared pictures, vehicle paints of every game, the sound of a movie and the
#: names of cars, tracks, songs, and sounds read from the disc, the Nintendo DS
#: music, and builds that are named without a registry beside them.
__version__ = "0.7.0"

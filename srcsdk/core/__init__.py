"""srcsdk.core — L0 substrate over the project databases (the source of truth).

  db          locate/open the canonical SQLite knowledge bases
  symbols     the symbol / type / address oracle
  formats     the asset-format catalog
  identity    content-addressed asset identity (fixtures, pins, manifests)
  provenance  graded claims — the evidence a codec's layout knowledge rests on
  outline     the format-agnostic display tree every codec projects into
  preview     what a codec offers a viewer: scenes, audio tracks, images, graphs
  diagnostics failures translated into explanations a person can act on
"""
from .provenance import (  # noqa: F401
    Claim, Ledger, OBS, SUP, INF, SPEC, UNK, GRADES)
from .identity import AssetId, of_bytes, of_path  # noqa: F401
from .outline import OutlineNode  # noqa: F401
from .preview import (  # noqa: F401
    SCENE, AUDIO, IMAGE, GRAPH, AudioTrack, ImageTrack, GraphTrack)
from .diagnostics import Diagnosis, explain  # noqa: F401

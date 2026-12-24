"""srcsdk.model — L2 format-agnostic domain objects.

Codecs decode *formats*; this layer holds what those formats are *of*. A viewer,
an exporter or a Blender bridge consumes these types, so each new geometry
format costs one decoder rather than one more viewer.

  mesh    Mesh, Scene, Triangle  (geometry from .dff today; .bgd/.rcx later)
  audio   Waveform               (sound from .rws wave banks today; .ivs later)
  bounds  Prism                  (the engine's convex quad prism: stream unit
                                  hulls, mesh bounding prisms, and the
                                  logical/visual world cross-check)
"""
from .mesh import (Mesh, Scene, Triangle, IDENTITY,  # noqa: F401
                   from_rw_basis, determinant, is_mirrored)
from .audio import Waveform  # noqa: F401
from .bounds import Prism, contains_any, best_margin  # noqa: F401

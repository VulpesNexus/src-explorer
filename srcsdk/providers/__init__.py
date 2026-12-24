"""
srcsdk.providers — capability providers.

Importing this package registers every provider. Callers work through
`srcsdk.core.capability.CapabilitySet`, which resolves each capability by probe
rather than by configuration:

    from srcsdk.core import executable, title, capability
    from srcsdk import providers                    # noqa: F401 (registers)

    exe = executable.load(path)
    caps = capability.CapabilitySet(exe, title.load("burnout2"),
                                    "ps2-retail-ntscu")
    for name, av in caps.report():
        print(name, av.describe())

No provider may branch on a title id. See `EXPLORER_ARCHITECTURE.md` section 4.
"""
from . import image, objects, knowledge    # noqa: F401

from ..core.capability import (            # noqa: F401  (re-export)
    Availability, CapabilitySet, Provider, CAPABILITIES,
    PRESENT, PARTIAL, ABSENT, UNKNOWN, providers_for, register,
)


def inspect(path, title_id=None, build=None):
    """Convenience: load an image and resolve every capability against it."""
    from ..core import executable as _exe
    from ..core import title as _title
    exe = _exe.load(path)
    prof = _title.load(title_id) if title_id else None
    return CapabilitySet(exe, prof, build)

"""EXPLORE surface. The bundled icon family.

Re-exported so that call sites read ``from srcexplorer.theme.icons import
load`` and never have to know that the mapping table lives in ``icons.py``
beside the SVGs it names.
"""

from .icons import (
    ICON_DIR,
    LUCIDE_COMMIT,
    LUCIDE_VERSION,
    ROLE_TO_LUCIDE,
    STATE_ROLE,
    SUBSTITUTIONS,
    available_roles,
    disabled,
    load,
    missing_files,
    state_role,
    svg_path,
)

__all__ = [
    "ICON_DIR",
    "LUCIDE_COMMIT",
    "LUCIDE_VERSION",
    "ROLE_TO_LUCIDE",
    "SUBSTITUTIONS",
    "available_roles",
    "disabled",
    "load",
    "missing_files",
    "svg_path",
]

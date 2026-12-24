"""EXPLORE surface. Bounded, validated sfnt bytes for a process-local native
font specimen."""
from dataclasses import dataclass


@dataclass(frozen=True)
class NativeFont:
    data: bytes
    family: str
    glyphs: int
    original_family: str = ""
    attribution: str = ""


def specimen(asset):
    """Return sfnt bytes only for successfully parsed/validated ttf assets.

    No file reads, font installation, mutation, or fallback decoder. Qt may
    still refuse a native face, which the presentation must report explicitly.
    """
    if getattr(getattr(asset, 'codec', None), 'name', '') != 'ttf':
        return None
    model = getattr(asset, 'model', None)
    report = getattr(asset, 'report', None)
    data = getattr(asset, 'blob', b'')
    if model is None or report is None or not report.ok or not 0 < len(data) <= 16*1024*1024:
        return None
    family = model.name(1) or ''
    # A distinct typographic-family record is an explicit stored name. Neither
    # visual similarity nor a vendor/copyright string establishes a family.
    original = model.name(16) or ''
    if original.casefold() == family.casefold():
        original = ''
    attribution = 'Stored sfnt typographic family (name ID 16)' if original else ''
    return NativeFont(bytes(data), family, model.glyphs or 0, original, attribution)

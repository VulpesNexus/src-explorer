"""EXPLORE surface. Decoded text, as the codec's own text tracks. No Qt."""
from __future__ import annotations
from dataclasses import dataclass
from . import bootstrap
bootstrap.import_sdk()


@dataclass(frozen=True)
class TextDocument:
    label: str
    text: str
    encoding: str
    dialect: str
    editable: bool
    reason: str
    newline: str = "\n"
    bom: bytes = b""


def documents(asset) -> tuple[TextDocument, ...]:
    """Return actual codec TextTracks; binary string scans remain read-only."""
    result = []
    for track in (getattr(asset, 'previews', None) or {}).get('text', ()):
        obj = track.obj
        encoding = track.encoding.lower().replace('utf-16le', 'utf-16-le').replace('utf-16be', 'utf-16-be')
        editable = getattr(obj, 'mode', '') == 'text'
        reason = '' if editable else 'Embedded string scans are read-only.'
        newline = {'CRLF':'\r\n', 'CR':'\r', 'LF':'\n', 'none':'\n'}.get(getattr(obj, 'eol_style', ''), '')
        raw = getattr(obj, 'blob', b'')
        bom = raw[:getattr(obj, 'bom', 0)]
        try:
            original = raw[len(bom):].decode(encoding, 'strict')
            if not newline:
                raise ValueError('Mixed line endings are preserved in read-only mode.')
            if bom + original.encode(encoding, 'strict') != raw:
                raise ValueError('The decoded text does not round-trip exactly.')
        except (UnicodeError, LookupError, ValueError) as exc:
            editable, reason = False, str(exc)
            original = track.text
        normalized = original.replace('\r\n', '\n').replace('\r', '\n') if editable else track.text
        result.append(TextDocument(track.label, normalized, encoding,
                                  getattr(obj, 'dialect', 'lines'), editable, reason,
                                  newline or '\n', bom))
    return tuple(result)

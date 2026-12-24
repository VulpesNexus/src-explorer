"""Account for the active loading artwork in local internal candidates.

These game-derived sprites carry attribution and exact provenance, not a
redistribution grant. Public assembly refuses them before copying anything.
"""
from pathlib import Path
import hashlib

RELATIVE = '_internal/srcexplorer/theme/icons/loading'
FILES = {
    "loadCAR1.png": {
        "sha256": "cdc2c28b58ebd11251f8a1f36d1fa2f522b12f6f964e390aa82ab1abf2502244",
        "bytes": 2977
    },
    "loadCAR2.png": {
        "sha256": "d8c1e4dcde604427619409df24ed6fcfa27e741c7f04aa277faa7d266553ec41",
        "bytes": 1185
    },
    "NOTICE.txt": {
        "sha256": "5436f3bab2d52244a51b7cd025e3120370d0861addfeb7553ecc7b27b3ec97ad",
        "bytes": 515
    },
    "PROVENANCE.md": {
        "sha256": "f5f15fe7f1e06655319d73da7af742950f4e977d48c530fd641f55298358f3c4",
        "bytes": 992
    }
}

def inspect(product, *, internal, certified=False):
    """Return exact accounted resources, or refuse an unsupported artifact."""
    folder = Path(product) / RELATIVE
    if not folder.exists():
        return []
    if folder.is_symlink():
        raise ValueError('Loading artwork may not be redirected through a symbolic link.')
    pictures = sorted(p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file() and p.suffix.lower() in ('.png','.jpg','.jpeg','.bmp','.gif'))
    if not pictures:
        raise ValueError('Loading artwork directory is missing its two reviewed runtime sprites.')
    if internal is not True or certified is not False:
        raise ValueError('Public or certified assembly refuses game-derived loading artwork: redistribution permission is not established.')
    if pictures != ['loadCAR1.png','loadCAR2.png']:
        raise ValueError('Unaccounted loading artwork; expected the two reviewed runtime sprites.')
    rows = []
    for name, expected in FILES.items():
        path = folder / name
        if not path.is_file() or path.is_symlink():
            raise ValueError('Loading artwork requires its exact attribution and provenance files.')
        data = path.read_bytes()
        if len(data) != expected['bytes'] or hashlib.sha256(data).hexdigest() != expected['sha256']:
            raise ValueError('Loading artwork or provenance differs from the reviewed resource.')
        rows.append(dict(path=RELATIVE+'/'+name, **expected, scope='internal-only; redistribution rights unresolved'))
    return rows

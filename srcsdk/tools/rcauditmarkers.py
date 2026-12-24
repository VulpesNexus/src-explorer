"""Exact-artifact adjudication for reviewed Qt PEM parser string literals.

The publication scanner always sees original bytes. This policy accepts no
filename-only exception, modified library, container member, or key body.
The review hash identifies retained human-reviewed evidence; its bytes are not
read at runtime. The library, reversed transform, and RECORD entry are checked.
"""
from collections import Counter
import base64
import hashlib
import re

KNOWN = {
    "explorer/SRCExplorer/_internal/PySide6/Qt6Network.dll": {
    "sha256": "26f66db42c05512c4c013d83e7c4d52e371eb20ab08420fc1a5320275e44acdf",
    "bytes": 1751352,
    "installed_dll_sha256": "dd3512d1c5ed062d30c98426cd0a850f13e0cf31437afb5b0b474132b9c52922",
    "distribution": "pyside6_essentials-6.11.2.dist-info",
    "record_entry_sha256": "e458ed300e7b98df787dd22a1bfe390d339dc0149b12772b63f3eb2cf5d49f26",
    "review_reference_sha256": "8171ad6ae7031122ee9cb8406df2bef5fb8668fc8389ee50711f2fb086d6651e",
    "transform": {
        "offset": 1729096,
        "installed": 2,
        "frozen": 17
    },
    "ranges": [
        {
            "offset": 1168928,
            "length": 31,
            "sha256": "8bcac7908eb950419537b91e19adc83ce2c9cbfdacf4f81157fdadfec11f7017"
        },
        {
            "offset": 1168960,
            "length": 31,
            "sha256": "07b213c05939fb7f3f763f3ff68e73ba65d602ab7c027b9a535cb60e845ffcbb"
        },
        {
            "offset": 1168992,
            "length": 30,
            "sha256": "33ea101ddbe7c33be8f143a2779736d0264a4f4c8f323331a4aa9a1f72d8ab2a"
        },
        {
            "offset": 1169024,
            "length": 27,
            "sha256": "3021d90eb9437b2d8f30e8363695c4418b5e5f1870801b5c317e9398ee0f572d"
        }
    ]
}
}

MARKERS = re.compile(rb"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY(?: BLOCK)?-----")

def adjudicate(path, data, findings):
    """Return retained findings and a masked receipt only for an exact witness."""
    known = KNOWN.get(path)
    if (known is None or len(data) != known['bytes'] or
            hashlib.sha256(data).hexdigest() != known['sha256']):
        return findings, []
    def refuse():
        return findings + [dict(path=path, rule='secret.adjudication-evidence',
                                line=None, detail='Reviewed artifact requires complete original scanner and provenance evidence.')], []
    try:
        original = bytearray(data)
        change = known['transform']
        if original[change['offset']] != change['frozen']:
            return refuse()
        original[change['offset']] = change['installed']
        digest = hashlib.sha256(original).hexdigest()
        record = 'PySide6/Qt6Network.dll,sha256=%s,%d' % (
            base64.urlsafe_b64encode(bytes.fromhex(digest)).decode().rstrip('='), len(original))
        if (digest != known['installed_dll_sha256'] or
                hashlib.sha256(record.encode()).hexdigest() != known['record_entry_sha256'] or
                not re.fullmatch(r'[0-9a-f]{64}', known['review_reference_sha256']) or
                known['distribution'] != 'pyside6_essentials-6.11.2.dist-info'):
            return refuse()
        ranges = known['ranges']
        if len(ranges) != 4:
            return refuse()
    except (KeyError, TypeError, ValueError, IndexError):
        return refuse()
    matches = list(MARKERS.finditer(data))
    if len(matches) != len(ranges):
        return refuse()
    for match, span in zip(matches, ranges):
        start, end = match.span()
        if (start != span['offset'] or end-start != span['length'] or
                start == 0 or end == len(data) or
                data[start-1] != 0 or data[end] != 0 or
                hashlib.sha256(data[start:end]).hexdigest() != span['sha256']):
            return refuse()
    expected = Counter((path, 'secret.private-key', None,
                        '----…(%d chars)' % span['length']) for span in ranges)
    keys = [row for row in findings if row['rule'] == 'secret.private-key']
    observed = Counter((row['path'], row['rule'], row['line'], row['detail'])
                       for row in keys)
    if observed != expected:
        return refuse()
    retained = [row for row in findings if row['rule'] != 'secret.private-key']
    receipt = dict(policy='qt-pem-marker-only-v1', path=path,
                   sha256=known['sha256'], bytes=known['bytes'],
                   installed_dll_sha256=known['installed_dll_sha256'],
                   record_entry_sha256=known['record_entry_sha256'],
                   review_reference_sha256=known['review_reference_sha256'],
                   distribution=known['distribution'], rule='secret.private-key',
                   count=len(keys), ranges=[dict(span) for span in ranges],
                   findings=[dict(row) for row in keys],
                   reason='Exact reviewed library contains four separate NUL-delimited parser markers without key bodies; all other findings remain.')
    return retained, [receipt]

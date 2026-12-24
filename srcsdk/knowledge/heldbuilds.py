"""
srcsdk.knowledge.heldbuilds -- every file of every build SRC holds a proven
image of, by digest, so an opened game can be told whether it is that build.

    heldbuilds.rows()                 # every build instance the table carries
    heldbuilds.by_boot(sha16)         # the rows whose boot file has this digest
    heldbuilds.files(row)             # {"/PATH": (sha16, bytes)}
    heldbuilds.is_retail(row)         # retail disc, or a held prototype/demo

**Why this exists (2026-10-24).** On the redesign preview: *"Many
builds are still marked as unchecked even though we've held them for
months."* `knowledge.sourcehealth` carried file digests for eight builds,
every one a Burnout 3 PS2 disc, so every other game opened read *Not checked
-- nobody looked*, including retail discs whose every file the project had
already hashed for `knowledge.retaildigests`. This table is the reference for
the rest: written by `tools.retaildigesttable --held` from each build's **own
source image** (never from the extracted folder under question), for every
build instance whose link to that image is `PROVEN` in `disc_links.json` --
retail, prototype and demo; PS2, Xbox, GameCube, Xbox 360, PSP and DS.

**Retail and held copy are different claims** and the table keeps them apart
(`build_type`, `is_retail`). For a retail build, a match says *these are the
retail disc's files*. For a prototype or a demo, it says *these are the files
of the copy SRC holds* -- one surviving copy of a pre-release build, which is
not a statement that no other copy of it exists or differs.

What it is not: `knowledge.retaildigests` stays the authoring gate's table and
BPatcher's, unchanged; it carries full digests, because a patch's base is
compared against it, and its semantics (`RETAIL`, `DIFFERS`, `NOT_RETAIL`) are
the authoring gate's.

The compact form, and why
-------------------------
Measured 2026-10-24 over the 108 PROVEN instances (2,559,848 bytes): see
`SIZE_NOTE`. Each
digest is the first `DIGEST_CHARS` hex characters of SHA-256 (64 bits), the
same width `sourcehealth.DIGEST_CHARS` already ships, and files are stored per
directory as one string, so a directory name is written once (`ENCODING`).

**The collision bound.** The check compares a file in the person's folder with
the reference digest of the same path. A file that differs is missed only
when its truncated digest equals the reference's: for a change that is not
crafted against the table, probability 2**-64 per file, so over all 67,193
files the table names, at most 67,193 / 2**64, below 4 x 10**-15. It is a
change detector, not a signature: a person who wants a file to pass can make
one that does, and nothing here claims otherwise.

Stdlib-only.
"""
import collections
import io
import json
import os

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "held_build_digests.json")

#: Hex characters of SHA-256 per file (64 bits); see the collision bound.
DIGEST_CHARS = 16

#: What the table says about itself.
WHAT = ("the SHA-256 (first 16 hex characters) and byte count of every file "
        "on the source image of every build instance SRC holds a PROVEN link "
        "for, keyed by the path the medium spells, so an opened game can be "
        "told whether it is the held copy of its build")

#: How `dirs` is spelled, stated in the table too.
ENCODING = ("dirs maps a directory ('' for the root, else '/A/B') to one "
            "string of files separated by '|', each 'digest bytes name' with "
            "the name last; a path is directory + '/' + name")

SEPARATOR = "|"

#: The shipped table's size in bytes; `tests/test_heldbuilds` requires the
#: file to be exactly this, so a table that grows is a decision, not drift.
SIZE_BYTES = 2559848

#: What was measured before the representation was chosen (2026-10-24,
#: `tools.retaildigesttable --held`, 108 instances, 67,193 files, each
#: instance's image read once, in place):
SIZE_NOTE = (
    "retail_file_digests.json's own form (full SHA-256, one file per line) "
    "would be 7,597,344 bytes (2,650,058 compressed); the same with digests "
    "cut to 16 hex characters, 4,372,080; the shipped form (16 hex, files "
    "grouped per directory) is 2,559,848 bytes (721,216 compressed). The "
    "67,193 files hold 14,606 distinct digests, and no two of them share "
    "their first 16 hex characters; a pool of distinct digests would save "
    "about a third more and was not worth a second indirection.")


def encode_files(files):
    """`{"/A/B/NAME": (sha, size)}` -> `{"/A/B": "sha size NAME|..."}`."""
    out = collections.OrderedDict()
    for path in sorted(files, key=lambda p: p.upper()):
        sha, size = files[path]
        head, _sep, name = path.rpartition("/")
        if SEPARATOR in name or "\n" in name:
            raise ValueError("%r cannot be stored: its name holds %r"
                             % (path, SEPARATOR))
        item = "%s %d %s" % (sha, size, name)
        out[head] = (out[head] + SEPARATOR + item) if head in out else item
    return out


def decode_files(dirs):
    """The inverse of `encode_files`: `{"/A/B/NAME": (sha, size)}`."""
    out = {}
    for head, line in (dirs or {}).items():
        for item in line.split(SEPARATOR):
            sha, size, name = item.split(" ", 2)
            out[head + "/" + name] = (sha, int(size))
    return out


_TABLE = []


def table(path=None):
    """The shipped table, or `{}` when it is not there. Cached when `path` is
    the shipped one."""
    if path is None and _TABLE:
        return _TABLE[0]
    try:
        with io.open(path or PATH, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        doc = {}
    if path is None:
        _TABLE[:] = [doc]
    return doc


def rows(path=None):
    return list(table(path).get("builds") or ())


def row(build_id, path=None):
    for r in rows(path):
        if r.get("id") == build_id:
            return r
    return None


_FILES = {}


def files(build_row):
    """`{"/PATH": (sha16, bytes)}` for one row, decoded once."""
    key = (build_row.get("id"), build_row.get("primary_build"))
    if key not in _FILES:
        _FILES[key] = decode_files(build_row.get("dirs"))
    return _FILES[key]


_DIGESTS = []


def is_shipped(sha256):
    """Whether a file with this digest is on one of the builds in the table:
    byte for byte what a disc holds, wherever this copy of it is."""
    if not _DIGESTS:
        _DIGESTS.append(frozenset(sha for r in rows()
                                  for sha, _size in files(r).values()))
    return (sha256 or "")[:DIGEST_CHARS].lower() in _DIGESTS[0]


def by_boot(sha16, path=None):
    """The rows whose boot file's digest is `sha16` (several when builds
    share an executable)."""
    want = (sha16 or "")[:DIGEST_CHARS].lower()
    if not want:
        return []
    return [r for r in rows(path) if r.get("boot_sha") == want]


def is_retail(build_row):
    return (build_row.get("build_type") or "").lower() == "retail"


def not_held(path=None):
    """`[{"id", "why"}]`: corpus instances left out, each with its reason."""
    return list(table(path).get("not_held") or ())


def label(build_row):
    """A build's name for a person: its corpus name, version included."""
    bid = build_row.get("id") or ""
    return bid.replace("/", " ") if bid else (build_row.get("serial")
                                              or "this build")


def forget():
    del _TABLE[:]
    del _DIGESTS[:]
    _FILES.clear()

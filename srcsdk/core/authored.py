"""
srcsdk.core.authored — an image this project wrote says so, in the image.

    authored.banner(record)        the bytes that go in the reserved sectors
    authored.detect(path)          the record, or None if the image is a dump
    authored.is_authored(path)     the one-line question a tool asks

`MULTI_FORMAT_DISC_FEASIBILITY.md` §8 filed this as **G-D**, and said of it:

    *G-D is the one that must land before G-A, not after. An emitter that can
    produce an image indistinguishable from a dump is the single most dangerous
    thing this project could build, and the corpus has already had one
    contamination incident caused by files whose provenance nobody could
    recover.*

So this module exists before `model.dualdisc` writes a byte, and the emitter
refuses to write an image that is not stamped.

WHY THE STAMP IS **INSIDE** THE IMAGE
-------------------------------------
A sidecar file is the obvious answer and it is not enough: a sidecar does not
survive a copy, a rename, a zip, a torrent or a re-hash, and the failure this
guards against is precisely an image arriving somewhere with no context. The
stamp therefore lives in sectors the image already reserves and no console
reads:

    LBA 21..31   free on every disc this project authors — ISO 9660 finishes
                 its descriptor set at 17 (plus a UDF bridge at 18..20) and
                 XDVDFS starts at 32

An authentic dump can never accidentally contain it: the marker is a 32-byte
ASCII sentinel that no mastering tool emits, and `detect` reads it back into
the record that produced it. The sidecar is written too, because a human
reading a directory listing should not have to hexdump anything.

**Nothing here makes an image harder to identify as authored, ever.** A change
that weakens the stamp is a change in the wrong direction, whatever it buys.

Layer 0. Stdlib-only, reads and writes bytes, knows no title.
"""
import io
import copy
import hashlib
import json
import os

SECTOR = 2048

#: Where the stamp lives. Between the ISO 9660 descriptor set (16..17, with an
#: optional UDF bridge at 18..20) and the XDVDFS volume descriptor at 32.
STAMP_LBA = 21
STAMP_SECTORS = 11

#: 32 ASCII bytes no mastering tool emits. Searched for at `STAMP_LBA` first
#: and then across the reserved window, so a future layout change cannot make
#: an already-written image undetectable.
SENTINEL = b"SRCSDK-AUTHORED-IMAGE-NOT-A-DUMP"

SCHEMA = "srcsdk/authored-image/1"

#: The word for what this is, in the corpus's own vocabulary. An authored image
#: is never `SOURCE-AUTHENTIC` and is never accessioned.
AUTHORED = "AUTHORED"
SIDECAR_SUFFIX = ".AUTHORED.json"

HEADING = (
    "THIS IS AN AUTHORED IMAGE. IT IS NOT A DUMP OF ANY DISC.\n"
    "No disc like this was ever pressed. Every file inside it is byte-exact\n"
    "from the source builds named below, and the container around them was\n"
    "written by this project. Do not accession it, do not submit it to a\n"
    "preservation database, and do not treat its hash as a disc's hash.\n")


class NotAuthored(Exception):
    """Asked for the record of an image that carries no stamp."""


def record(kind, payloads, layout, generator, note=""):
    """The dictionary a stamp carries. Every field is stated, never derived
    later from the filename."""
    return {
        "schema": SCHEMA,
        "status": AUTHORED,
        "kind": kind,
        "generator": generator,
        "payloads": payloads,
        "layout": layout,
        "note": note,
    }


#: Payload lists that grow with the source disc rather than with the payload.
#: Selecting one build out of a magazine disc removes every other title's
#: files, and naming all of them can exceed the reserved window several times
#: over while saying nothing about what the image actually carries.
ABRIDGABLE = ("removed_files", "authored_files", "replaced_files",
              "dropped_empty_directories")


def _digest_of(items):
    h = hashlib.sha256()
    for item in items:
        h.update(item.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def _abridge(rec, field):
    """Replace one list with its length and a digest, and say that we did.

    The list is **not lost**: `write_sidecar` writes the unabridged record
    beside the image, and the digest here is over exactly the same sequence,
    so a reader can prove the sidecar is the list this stamp stands for.
    """
    changed = False
    for payload in rec.get("payloads", []):
        items = payload.get(field)
        if not isinstance(items, list) or not items:
            continue
        payload[field] = {
            "count": len(items),
            "sha256": _digest_of(items),
            "full_list": "in the sidecar" + SIDECAR_SUFFIX,
        }
        changed = True
    return changed


def banner(rec):
    """`STAMP_SECTORS` sectors of ASCII: sentinel, heading, then the record.

    The record is abridged if it does not fit, largest list first, and each
    abridgment replaces a list with its length and a SHA-256 over it. That is
    a stated summary, not a truncation: the stamp stays valid JSON, still says
    what the image is, and the sidecar keeps the full text.

    Refusing outright — which this used to do — made the stamp fail exactly
    when the image was most worth stamping: one build selected out of a
    1,692-file magazine disc names 1,549 removals and needs three times the
    window.
    """
    room = STAMP_SECTORS * SECTOR

    def rendered(r):
        return (SENTINEL + b"\n" + HEADING.encode("ascii")
                + json.dumps(r, indent=1, sort_keys=True).encode("utf-8")
                + b"\n")

    body = rendered(rec)
    if len(body) > room:
        rec = copy.deepcopy(rec)
        abridged = []
        for field in ABRIDGABLE:
            if len(body) <= room:
                break
            if _abridge(rec, field):
                abridged.append(field)
                rec["abridged"] = {
                    "fields": abridged,
                    "why": ("these lists did not fit the reserved window; "
                            "each is replaced by its length and a SHA-256 "
                            "over its entries, in order"),
                    "full_record": "the sidecar" + SIDECAR_SUFFIX,
                }
                body = rendered(rec)

    if len(body) > room:
        # Nothing left that may be summarized. Refuse rather than truncate a
        # provenance record into invalid JSON.
        raise ValueError("the authored-image record is %d bytes and the "
                         "reserved window is %d, with every abridgable list "
                         "already summarised" % (len(body), room))
    return body + b"\0" * (room - len(body))


def detect(path):
    """The record inside an image, or `None` when there is no stamp."""
    size = os.path.getsize(path)
    with io.open(path, "rb") as fh:
        for lba in range(STAMP_LBA, STAMP_LBA + STAMP_SECTORS):
            if (lba + 1) * SECTOR > size:
                return None
            fh.seek(lba * SECTOR)
            blob = fh.read(STAMP_SECTORS * SECTOR)
            if not blob.startswith(SENTINEL):
                continue
            text = blob.split(b"\0", 1)[0].decode("utf-8", "replace")
            start = text.find("{")
            if start < 0:
                return {"schema": SCHEMA, "status": AUTHORED,
                        "note": "stamp present, record unreadable"}
            try:
                return json.loads(text[start:])
            except ValueError:
                return {"schema": SCHEMA, "status": AUTHORED,
                        "note": "stamp present, record is not valid JSON"}
    return None


def is_authored(path):
    return detect(path) is not None


def sidecar_path(image_path):
    return image_path + SIDECAR_SUFFIX


def write_sidecar(image_path, rec):
    p = sidecar_path(image_path)
    with io.open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(rec, indent=1, sort_keys=True))
        fh.write("\n")
    return p

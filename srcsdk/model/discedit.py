"""
srcsdk.model.discedit — write one file back into a disc image, auditably.

    space  = discedit.measure(image)
    plan   = discedit.plan(space, entry, len(payload))
    result = discedit.replace(image, "/TRACKS/.../APTL1.BGD", payload, out)

WHAT THIS IS NOT
----------------
It is not `codecs.iso9660.build()`, which authors a **canonical** image and
relocates every file to do it; and it is not `model.isoemit`, which emits from
a `BuildPlan` and refuses when regenerated metadata will not fit under the
first file. Both are right for building an image from a plan. Neither is right
for *"change one file in this 4 GB disc and leave the other 797 alone"*, which
is what a modder does a hundred times a day, and which needs the opposite
property: **the output differs from the input only where it must.**

THE ALLOCATION POLICY IS FOUR NAMED OUTCOMES
--------------------------------------------
    IN_PLACE  the artifact fits the target's existing sector allocation.
              Only the payload sectors and the record's length change.
    GAP       a measured free run is large enough. No existing file moves.
    APPEND    the image is extended. No existing file moves; the PVD's
              volume space size changes.
    REFUSE    with the numbers.

A boolean `relocated` cannot tell `GAP` from `APPEND`, and their audits differ:
one changes nothing outside the file's own record, the other also changes the
volume descriptor. So the outcome is a name, and it is in the report.

**No existing file is ever displaced.** That is a deliberate restriction, not a
missing feature: shuffling neighbors to close a gap would turn a one-file edit
into a whole-image rewrite whose correctness nobody could check by inspection,
and this corpus does not need it — the working disc carries 505,470 free
sectors. `Plan.displaced` exists and is always empty, because a field that
reports the restriction is worth more than a rule stated in prose.

WHAT MAKES A RELOCATION SAFE HERE, AND WHY IT IS NARROW
-------------------------------------------------------
Moving a **file** changes exactly one thing in the filesystem: its own
directory record's extent and length, in both byte orders. It does *not* touch
the path tables, which record **directory** locations only — so the temptation
to regenerate them is not merely unnecessary, it is a way to break an image
that was fine.

Two conditions are checked rather than assumed, and refused rather than
guessed at:

* **a supplementary volume descriptor.** A Joliet tree holds a second record
  for the same file, and updating one would leave the other pointing at stale
  sectors. Measured: the corpus's PS2 images carry a primary and a terminator
  and nothing else — but "the images I looked at" is not "images", so an SVD
  is a refusal with its reason.
* **a multi-extent file.** The multi-extent flag means the payload continues
  in a following record; this writes one extent.

Layer 3. Reads storage through `bin.discimage`, writes one new file that the
caller named.

Stdlib-only.
"""
import collections
import contextlib
import hashlib
import os
import shutil
import struct
import uuid

from ..bin import discimage, discwalk
from ..codecs import udf
from ..core import atomicwrite
from . import assetlog

__all__ = ["SECTOR", "IN_PLACE", "GAP", "APPEND", "REFUSE", "ALLOCATIONS",
           "DVD5_SECTORS", "DVD9_SECTORS", "Space", "Plan", "Audit", "Result",
           "WouldOverwriteSource", "WillNotFit", "Unsupported",
           "measure", "plan", "replace"]

SECTOR = discimage.SECTOR

IN_PLACE = "IN_PLACE"
GAP = "GAP"
APPEND = "APPEND"
REFUSE = "REFUSE"
ALLOCATIONS = (IN_PLACE, GAP, APPEND, REFUSE)

#: Sector counts of the two DVD types Burnout 2 and its neighbors ship on.
#: A plan may exceed DVD5 — an image on a hard disk is not a pressing — but
#: the report says when it has, because a modder burning the result needs to
#: know before they buy the media rather than after.
DVD5_SECTORS = 2_298_496
DVD9_SECTORS = 4_173_824

#: Beyond this an image is not a disc any console reads, and continuing would
#: produce a file nothing can open. The refusal states the number.
MAX_SECTORS = DVD9_SECTORS


class WouldOverwriteSource(ValueError):
    """The output path is the source image. Refused, never backed up.

    A backup is a second thing to get wrong, and a modder who asked to write
    over their only clean image has made a mistake the SDK can simply decline.
    """


def _is_source(image, out_path):
    """Is `out_path` the source image, **under any spelling of its path**?

    `os.path.abspath(a) == os.path.abspath(b)` compares spellings, and Windows
    does not: `E:\\ISOs\\Burnout3.iso` and `e:\\isos\\burnout3.iso` are one file
    and two strings, so that compare let the one write this module must never
    make go ahead (found 2026-09-17, in the case audit). `core.atomicwrite`
    owns the rule — case, junctions, `subst` drives, `samefile`, and a refusal
    when the question cannot be answered.
    """
    return bool(atomicwrite.destination_refusal(image, out_path))


class WillNotFit(ValueError):
    """No allocation exists for this payload. Carries the numbers."""


class NotEnoughSpace(ValueError):
    """The output drive cannot hold the image this is about to write.

    Raised **before** the copy starts. On 2026-08-24 a `TEST-0109` build spent
    its time and then failed on a full `E:`, which is the expensive way to
    learn a number that was available at the first sector. A refusal here
    costs a second and names the shortfall.
    """


class Unsupported(ValueError):
    """This image has a structure this writer does not handle, and says which."""


# --------------------------------------------------------------- measuring --
class Space(object):
    """What is where in an image: occupancy, gaps, and the medium's limits."""

    __slots__ = ("image", "volume_space_size", "image_sectors", "occupied",
                 "gaps", "tail_sectors", "first_data_lba", "pvd_offset",
                 "udf")

    def __init__(self, image, volume_space_size, image_sectors, occupied,
                 gaps, tail_sectors, first_data_lba, pvd_offset, udf=None):
        self.image = image
        self.volume_space_size = volume_space_size
        self.image_sectors = image_sectors
        #: `[(lba, sectors)]`, sorted, merged. Metadata included.
        self.occupied = occupied
        #: `[(lba, sectors)]` of free runs strictly inside the volume.
        self.gaps = gaps
        self.tail_sectors = tail_sectors
        self.first_data_lba = first_data_lba
        self.pvd_offset = pvd_offset
        #: This image's UDF layer, or None. Held because a file that moves has
        #: to move in both filesystems — `TEST-0091` boots and hands Windows
        #: the unmodified track, because only one of them was updated.
        self.udf = udf

    @property
    def free_sectors(self):
        return sum(n for _lba, n in self.gaps)

    def __repr__(self):
        return ("Space(%d sectors, %d files' worth occupied, %d gaps "
                "totalling %d sectors)"
                % (self.volume_space_size, len(self.occupied), len(self.gaps),
                   self.free_sectors))


def measure(image):
    """Where every sector of `image` is spoken for.

    Metadata is counted as occupied by reserving everything below the first
    file: the system area, the descriptors, both path tables and every
    directory extent live there, and a gap finder that only knew about files
    would happily allocate on top of the root directory.

    **And everything the UDF bridge owns, which reserving "below the first
    file" does not reach.** A bridged disc keeps its file set descriptor and
    every File Entry *inside* the partition, above the ISO directory extents
    and below the first payload — so on retail Burnout 2 this function used to
    report **LBA 328 for 933 sectors as a free run**, and those 933 sectors are
    the entire UDF filesystem. Any replacement small enough to fit there and
    too large to fit in place would have been written straight over it.
    """
    _check_supported(image)
    with discimage.open_image(image) as fh:
        pvd = discimage._read_at(fh, 16 * SECTOR, SECTOR)
    volume_space_size = struct.unpack_from("<I", pvd, 80)[0]
    image_sectors = (os.path.getsize(image) + SECTOR - 1) // SECTOR

    runs = []
    for record_offset, entry in _records(image):
        if entry.is_dir:
            runs.append((entry.lba, _sectors(entry.size)))
        else:
            runs.append((entry.lba, _sectors(entry.size)))
    root_lba = struct.unpack_from("<I", pvd, 156 + 2)[0]
    root_size = struct.unpack_from("<I", pvd, 156 + 10)[0]
    runs.append((root_lba, _sectors(root_size)))
    first_data_lba = min([lba for lba, n in runs if n] or [root_lba])
    # Everything below the first extent is descriptors, path tables and the
    # system area. Reserving the whole block is what makes a gap safe.
    runs.append((0, first_data_lba))

    # -- the second filesystem, if there is one.
    volume = udf.read(image)
    if volume is not None:
        for lba, count, _what in volume.metadata_extents():
            runs.append((lba, count))

    occupied = _merge(runs)
    gaps = []
    cursor = 0
    for lba, n in occupied:
        if lba > cursor:
            gaps.append((cursor, lba - cursor))
        cursor = max(cursor, lba + n)
    tail = max(0, volume_space_size - cursor)
    return Space(image, volume_space_size, image_sectors, occupied, gaps,
                 tail, first_data_lba, 16 * SECTOR, volume)


def _sectors(size):
    return (int(size) + SECTOR - 1) // SECTOR


def _merge(runs):
    out = []
    for lba, n in sorted(r for r in runs if r[1] > 0):
        if out and lba <= out[-1][0] + out[-1][1]:
            end = max(out[-1][0] + out[-1][1], lba + n)
            out[-1] = (out[-1][0], end - out[-1][0])
        else:
            out.append((lba, n))
    return out


#: The container this writer edits, **declared rather than left implicit in a
#: refusal**. `core.verbs` reads it to answer *"can a public button replace a
#: file inside this?"*, and before it existed that question was answered by
#: `codecs/iso9660.py` having no `build()` — which is a fact about the codec
#: and says nothing about this module, where the operation actually lives.
#:
#: That mismatch is L-14 / U-25: *Help → Supported formats* read
#: `iso9660 replace: blocked` beside a working `Replace in disc image...` with
#: 774 MATCH recorded against it by the patcher. One owner, read by the ledger,
#: so a second supported container turns the row green by being added here.
SUPPORTED_CONTAINER = discimage.ISO9660


def unsupported_reason(image):
    """Why this writer cannot edit `image`, or `""` when it can.

    **A statement, so a surface can ASK instead of finding out by raising.**
    `_check_supported` was the only owner of this rule and it could only
    refuse, so `tools.discpanel` enabled *Replace in disc image...* for every
    container it could list — and `measure()` then raised `Unsupported` out of
    a Tk callback, which under the shipped windowed launcher goes to a stderr
    that does not exist. On an Xbox or GameCube image, or any ISO 9660 image
    carrying a supplementary volume descriptor, the button did nothing at all.

    Same shape as `textures.destination_refusal` and
    `b3roster.addition_refusal`: the rule keeps one owner, the refusal keeps
    its exact words, and *enabled implies appliable* becomes a property of one
    expression rather than an agreement between two.

    Never raises — an image that cannot be identified is a reason, not a
    traceback, because the caller is deciding whether to gray a button.
    """
    try:
        img = discimage.identify(image)
    except Exception as exc:                                # noqa: BLE001
        return ("%s could not be identified as a disc image: %s"
                % (os.path.basename(image), exc))
    if img.container != SUPPORTED_CONTAINER:
        return ("this writer edits ISO 9660; %s is %s. XDVDFS and the GameCube "
                "FST are read by bin.discwalk and have no writer."
                % (os.path.basename(image), img.container or "unidentified"))
    try:
        with discimage.open_image(image) as fh:
            i = 16
            while i < 64:
                sec = discimage._read_at(fh, i * SECTOR, 8)
                if len(sec) < 8 or sec[1:6] != b"CD001":
                    break
                if sec[0] == 2:
                    return (
                        "this image carries a supplementary volume descriptor "
                        "at sector %d -- a second directory tree holds a "
                        "second record for every file, and updating only the "
                        "primary would leave it pointing at sectors the file "
                        "no longer occupies. Refused rather than "
                        "half-written." % i)
                if sec[0] == 255:
                    break
                i += 1
    except Exception as exc:                                # noqa: BLE001
        return "%s could not be read: %s" % (os.path.basename(image), exc)
    return ""


def _check_supported(image):
    """Refuse a structure this writer would silently corrupt."""
    why = unsupported_reason(image)
    if why:
        raise Unsupported(why)


# ------------------------------------------------- directory record access --
def _records(image):
    """Yield `(absolute record offset, Entry)` for every entry in the tree.

    The offset is what makes relocation possible: a file's extent and length
    live in this record and nowhere else, so writing those four fields is the
    whole of the filesystem change.
    """
    with discimage.open_image(image) as fh:
        pvd = discimage._read_at(fh, 16 * SECTOR, SECTOR)
        if len(pvd) < 190 or pvd[1:6] != b"CD001":
            raise Unsupported("no ISO 9660 primary volume descriptor")
        root = pvd[156:190]
        lba = struct.unpack_from("<I", root, 2)[0]
        size = struct.unpack_from("<I", root, 10)[0]
        for item in _dir_records(fh, lba, size, "", 0):
            yield item


def _dir_records(fh, lba, size, prefix, depth):
    if depth > discwalk.MAX_DEPTH or size <= 0:
        return
    blob = discimage._read_at(fh, lba * SECTOR, size)
    for pos, entry in discimage._iso_dir_records(blob, with_offsets=True):
        path = "%s/%s" % (prefix, entry.name)
        yield (lba * SECTOR + pos, _Named(entry, path))
        if entry.is_dir:
            for item in _dir_records(fh, entry.lba, entry.size, path,
                                     depth + 1):
                yield item


class _Named(object):
    """An `Entry` plus its full path. Not a namedtuple field, because
    `discimage.Entry` is shared and widening it would touch every reader."""

    __slots__ = ("name", "size", "is_dir", "lba", "path")

    def __init__(self, entry, path):
        self.name = entry.name
        self.size = entry.size
        self.is_dir = entry.is_dir
        self.lba = entry.lba
        self.path = path


def _find_record(image, internal_path):
    """`(offset, _Named)` for one path, or raise."""
    want = internal_path.upper()
    for offset, entry in _records(image):
        if entry.path.upper() == want and not entry.is_dir:
            return offset, entry
    raise KeyError("%s holds no %s" % (os.path.basename(image), internal_path))


# ---------------------------------------------------------------- planning --
class Plan(object):
    """Where the new payload goes, and what that costs."""

    __slots__ = ("allocation", "lba", "sectors", "size", "why",
                 "volume_space_size", "displaced", "target")

    def __init__(self, allocation, lba, sectors, size, why="",
                 volume_space_size=0, displaced=(), target=None):
        self.allocation = allocation
        self.lba = lba
        self.sectors = sectors
        self.size = size
        self.why = why
        self.volume_space_size = volume_space_size
        #: Always empty. See the module docstring: no existing file is moved.
        self.displaced = list(displaced)
        self.target = target

    @property
    def relocated(self):
        return self.allocation in (GAP, APPEND)

    def __repr__(self):
        return "Plan(%s, LBA %s, %d sectors)" % (self.allocation, self.lba,
                                                 self.sectors)


def _first_zero_run(image, gaps, need):
    """First measured gap run whose payload sectors are actually empty.

    Directory reachability alone does not make orphaned bytes disposable: a
    game may still address them by physical LBA. Refuse to overwrite any
    nonzero sector outside the current ISO/UDF file index.
    """
    zero = bytes(SECTOR)
    try:
        with open(image, "rb") as stream:
            for lba, count in gaps:
                if count < need:
                    continue
                stream.seek(lba * SECTOR)
                run = 0
                for offset in range(count):
                    block = stream.read(SECTOR)
                    if len(block) != SECTOR:
                        return None
                    run = run + 1 if block == zero else 0
                    if run >= need:
                        return lba + offset - need + 1
    except OSError:
        return None
    return None


def plan(space, entry, new_size, prefer=None):
    """Choose an allocation. Never writes, never raises — `REFUSE` is a value.

    `prefer` forces a policy where it is legal, which is what lets the caller
    ask for `APPEND` when they want the most auditable outcome rather than the
    tightest one: appending touches no other file's neighborhood at all.
    """
    need = _sectors(new_size)
    have = _sectors(entry.size)

    if prefer in (None, IN_PLACE) and need <= have:
        return Plan(IN_PLACE, entry.lba, have, new_size,
                    why=("fits the target's existing %d-sector allocation "
                         "(%d bytes of padding)"
                         % (have, have * SECTOR - entry.size)),
                    volume_space_size=space.volume_space_size, target=entry)

    if prefer in (None, GAP):
        safe_lba = _first_zero_run(space.image, space.gaps, need)
        if safe_lba is not None:
            return Plan(GAP, safe_lba, need, new_size,
                        why=("a measured zero-filled run at LBA %d holds %d "
                             "sectors; no existing file or unindexed data moves"
                             % (safe_lba, need)),
                        volume_space_size=space.volume_space_size,
                        target=entry)
        if prefer == GAP:
            return Plan(REFUSE, None, need, new_size,
                        why=("no measured zero-filled gap holds %d sectors; "
                             "nonzero unindexed sectors are reserved" % need),
                        target=entry)

    at = max(space.volume_space_size, space.image_sectors)
    # **One sector for the anchor.** A UDF volume wants an anchor at its last
    # recorded sector, so an append that ends exactly at the new volume end
    # leaves the anchor nowhere to go — and writing it anyway lands it on the
    # last sector of the payload. Measured: on `B4DEMO_DEBUG.ISO` that
    # overwrote 2,048 bytes of the appended file, and the read-back caught it.
    tail = 1 if space.udf is not None else 0
    total = at + need + tail
    if total > MAX_SECTORS:
        return Plan(REFUSE, None, need, new_size,
                    why=("appending %d sectors at LBA %d would make the image "
                         "%d sectors, past the %d-sector limit of the largest "
                         "medium this writer will produce"
                         % (need, at, total, MAX_SECTORS)),
                    target=entry)
    note = ("appended at LBA %d; the image grows to %d sectors and the PVD's "
            "volume space size changes. No existing file moves."
            % (at, total))
    if tail:
        note += (" One sector is reserved at the end for the UDF backup "
                 "anchor, which moves with the volume.")
    if total > DVD5_SECTORS >= space.volume_space_size:
        note += (" This takes the image past DVD5 (%d sectors) -- it will no "
                 "longer fit single-layer media." % DVD5_SECTORS)
    return Plan(APPEND, at, need, new_size, why=note,
                volume_space_size=total, target=entry)


# ----------------------------------------------------------------- writing --
class Audit(object):
    """What actually changed, measured on the two images rather than claimed.

    The distinction that matters: `changed_files` is files whose **bytes**
    differ, and `metadata_changes` is filesystem fields the writer edited on
    purpose. A writer that reported only the second could relocate a file on
    top of another and call itself clean.
    """

    __slots__ = ("compared_files", "changed_files", "changed_paths",
                 "changed_sectors", "corrupted_files", "metadata_changes",
                 "source_sha256", "output_sha256", "missing_paths",
                 "added_paths", "ran")

    def __init__(self):
        #: False until `_audit` compares the images: the zeros below are then
        #: the state of an audit nobody asked for, not its result.
        self.ran = False
        self.compared_files = 0
        self.changed_files = 0
        self.changed_paths = []
        self.changed_sectors = 0
        self.corrupted_files = 0
        self.metadata_changes = []
        self.source_sha256 = ""
        self.output_sha256 = ""
        self.missing_paths = []
        self.added_paths = []

    def __repr__(self):
        return ("Audit(%d files compared, %d changed, %d sectors, %d "
                "corrupted)" % (self.compared_files, self.changed_files,
                                self.changed_sectors, self.corrupted_files))


class Result(object):
    """The outcome of one replacement, and everything a LOG needs."""

    def __init__(self, image, out_path, target, payload_size, plan_,
                 audit, report=None):
        self.image = image
        self.out_path = out_path
        self.target = target
        self.payload_size = payload_size
        self.plan = plan_
        self.audit = audit
        self.report = report

    @property
    def allocation(self):
        return self.plan.allocation

    @property
    def lba(self):
        return self.plan.lba

    def log(self):
        """A `model.assetlog.Log`. **Not a disc-specific format.**

        The framework's own docstring says there is no B2 concept in it and
        none may be added; the same rule applies to disc concepts. A
        replacement contributes `Section`s and gets a report, exactly as a
        track export does.
        """
        ident = [
            ("Asset", self.target.path if hasattr(self.target, "path")
             else self.target.internal_path),
            ("Source image", os.path.basename(self.image)),
            ("Output image", os.path.basename(self.out_path)),
        ]
        if self.audit.ran:
            ident.insert(2, ("Source image sha256", self.audit.source_sha256))
            ident.append(("Output image sha256", self.audit.output_sha256))
        log = assetlog.Log(ident)
        log.add(assetlog.Section(
            "TARGET FILE",
            rows=[["target file", getattr(self.target, "path", "")
                   or getattr(self.target, "internal_path", "")],
                  ["original size", "%d bytes" % self.target.size],
                  ["replacement size", "%d bytes" % self.payload_size],
                  ["original location", "LBA %d" % self.target.lba],
                  ["new location", "LBA %s" % self.plan.lba],
                  ["relocation", "none (in place)"
                   if self.plan.allocation == IN_PLACE
                   else "%s" % self.plan.allocation]],
            columns=["", ""], note=self.plan.why))
        if self.report is not None:
            log.add(assetlog.Section(
                "COMPATIBILITY", body=[self.report.result],
                note=" ".join(self.report.section("RESULT").body[1:2])))
        else:
            log.add(assetlog.Section(
                "COMPATIBILITY",
                note="no compatibility assessment was supplied to this "
                     "replacement"))
        log.add(assetlog.Section(
            "VALIDATION",
            rows=[["files compared", self.audit.compared_files],
                  ["files whose bytes changed", self.audit.changed_files],
                  ["sectors changed", self.audit.changed_sectors],
                  ["files corrupted", self.audit.corrupted_files],
                  ["files lost", len(self.audit.missing_paths)],
                  ["files appeared", len(self.audit.added_paths)]],
            columns=["", ""],
            body=["changed: " + (", ".join(self.audit.changed_paths)
                                 or "nothing")])
            if self.audit.ran else assetlog.Section(
                "VALIDATION", note="not run (--no-audit): the two images were "
                                   "not compared"))
        log.add(assetlog.Section("METADATA CHANGED",
                                 body=self.audit.metadata_changes
                                 or ["none"]))
        return log


def replace(image, internal_path, payload, out_path, prefer=None,
            report=None, audit=True, expected_plan=None):
    """Write `payload` over `internal_path`, into a **new** image at `out_path`.

    Returns a `Result`. Raises `WouldOverwriteSource`, `WillNotFit` or
    `Unsupported`; every check runs **before** the first byte is written, so a
    refusal leaves no partial image behind — the same discipline
    `codecs.pswwrite` uses, and for the same reason.
    """
    if _is_source(image, out_path):
        raise WouldOverwriteSource(
            "the output is the source image (%s). A modder's clean image is "
            "the one thing this must never destroy; write somewhere else."
            % os.path.basename(image))

    space = measure(image)                       # raises Unsupported early
    record_offset, entry = _find_record(image, internal_path)
    chosen = plan(space, entry, len(payload), prefer=prefer)
    if chosen.allocation == REFUSE:
        raise WillNotFit(chosen.why)
    if expected_plan is not None:
        bound = expected_plan.target
        bound_path = getattr(bound, "internal_path", getattr(bound, "path", ""))
        entry_path = getattr(entry, "path", getattr(entry, "internal_path", ""))
        if (bound is None or getattr(bound, "image", None) != image
                or bound_path.upper() != entry_path.upper()
                or bound.size != entry.size or bound.lba != entry.lba
                or any(getattr(chosen, key) != getattr(expected_plan, key)
                       for key in ("allocation", "lba", "sectors", "size",
                                   "volume_space_size"))):
            raise Unsupported("the validated allocation changed before the write")

    # -- the other filesystem. Checked here, before anything is written, so a
    # placement UDF cannot express costs a refusal rather than a copied image.
    udf_ref = _udf_target(space, internal_path)
    grown = _udf_partition_after(space, chosen)
    if udf_ref is not None:
        try:
            udf.check_extent(space.udf, udf_ref,
                             space.udf.logical(chosen.lba), len(payload),
                             partition_length=grown)
        except udf.UdfError as exc:
            raise Unsupported(
                "%s is described by this image's UDF bridge as well as by its "
                "ISO 9660 tree, and the chosen %s allocation at LBA %d cannot "
                "be expressed there: %s. "
                "Both filesystems have to name the "
                "same sectors -- an image where they disagree boots on a "
                "PlayStation 2 and hands every other reader the old file, "
                "which is exactly what TEST-0091 does. Try a GAP allocation "
                "inside the partition."
                % (internal_path, chosen.allocation, chosen.lba, exc))

    # -- room to land. Last precondition before the first byte, so it keeps
    # the promise the docstring makes: a refusal leaves nothing behind.
    _check_space(out_path, chosen.volume_space_size * SECTOR)

    _write(image, out_path, record_offset, entry, payload, chosen, space,
           udf_ref, grown)

    result = Result(image, out_path, entry, len(payload), chosen, Audit(),
                    report)
    result.audit.metadata_changes = _metadata_changes(entry, chosen, udf_ref,
                                                     grown)
    if audit:
        _audit(image, out_path, internal_path, payload, result.audit)
    return result


def _udf_target(space, internal_path):
    """The UDF File Entry for `internal_path`, or None if there is no bridge.

    A file the ISO tree names and UDF does not is left alone rather than
    invented: the two views legitimately differ on a disc where one was
    written later, and `model.discstructure.compare` is what reports it.
    """
    if space.udf is None:
        return None
    key = "/" + internal_path.strip("/").upper()
    return space.udf.files().get(key)


def _udf_partition_after(space, chosen):
    """How long the UDF partition must be once `chosen` has been applied.

    `APPEND` puts a payload past the volume's old end, which is outside the
    partition — so on a bridged image the partition has to widen or the file
    is describable by ISO 9660 and by nothing else. Every bridged image in
    this corpus is a read-only partition with no space bitmap, so widening it
    is one field in two descriptors; `codecs.udf.grow_partition` refuses an
    image where it would be more.
    """
    if space.udf is None:
        return None
    need = chosen.lba + chosen.sectors - space.udf.partition_start
    return max(space.udf.partition_length, need)


def _metadata_changes(entry, chosen, udf_ref=None, grown=None):
    out = ["the target's directory record: data length %d -> %d (both byte "
           "orders)" % (entry.size, chosen.size)]
    if chosen.lba != entry.lba:
        out.append("the target's directory record: extent LBA %d -> %d (both "
                   "byte orders)" % (entry.lba, chosen.lba))
    if chosen.allocation == APPEND:
        out.append("the primary volume descriptor: volume space size -> %d "
                   "sectors (both byte orders)" % chosen.volume_space_size)
    if udf_ref is not None:
        out.append("the target's UDF File Entry at LBA %d: extent, "
                   "InformationLength, LogicalBlocksRecorded, and the "
                   "descriptor tag's CRC and checksum" % udf_ref.fe_lba)
    if grown is not None and chosen.allocation == APPEND:
        out.append("the UDF partition descriptor in both sequences: length "
                   "-> %d blocks; and the backup anchor moves to the new last "
                   "sector" % grown)
    return out


#: Streamed rather than held: a 4 GB image read into memory to change 700 KB
#: is how a tool becomes unusable on the machine it is meant to help.
CHUNK = 8 << 20


#: Headroom over the image itself. `_write` builds the whole thing as
#: `<out>.partial` and only then renames, so the peak demand is one image --
#: but a drive filled to its last sector is a drive that fails at its last
#: sector, and the filesystem wants room for the rename too.
SPACE_HEADROOM = 1.10


def _free(path):
    """Free bytes on the volume `path` will be written to."""
    parent = os.path.dirname(os.path.abspath(path)) or "."
    while parent and not os.path.isdir(parent):
        up = os.path.dirname(parent)
        if up == parent:
            break
        parent = up
    if hasattr(os, "statvfs"):                       # not Windows
        st = os.statvfs(parent)
        return st.f_bavail * st.f_frsize
    import ctypes
    fb = ctypes.c_ulonglong(0)
    ctypes.windll.kernel32.GetDiskFreeSpaceExW(
        ctypes.c_wchar_p(parent), None, None, ctypes.pointer(fb))
    return fb.value


def _check_space(out_path, image_bytes):
    need = int(image_bytes * SPACE_HEADROOM)
    have = _free(out_path)
    if have >= need:
        return
    gib = 1024.0 ** 3
    raise NotEnoughSpace(
        "not enough room on the output volume to write %s.\n"
        "  required peak workspace: %.2f GiB  (a %.2f GiB image written as "
        "<out>.partial, plus %d%% headroom for the rename)\n"
        "  available:               %.2f GiB\n"
        "  shortfall:               %.2f GiB\n"
        "This is refused before the copy starts, so nothing partial is left "
        "behind. To see what can go: "
        "`python -m srcsdk.tools.storagehygiene` lists retired artifacts "
        "still on disk and large artifacts carrying no retention reason; "
        "`--preflight %.1f` answers this same question without building."
        % (os.path.basename(out_path), need / gib, image_bytes / gib,
           int((SPACE_HEADROOM - 1) * 100), have / gib,
           (need - have) / gib, image_bytes / gib))


def _write(image, out_path, record_offset, entry, payload, chosen, space,
           udf_ref=None, grown=None):
    """Copy the image and apply the edits. The only writer here."""
    parent = os.path.dirname(os.path.abspath(out_path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    tmp = out_path + ".partial"
    try:
        # `w+b`, not `wb`: the UDF File Entry has to be read back before
        # it is restamped, and a write-only handle turns that into a
        # runtime error from the middle of a four-gigabyte copy.
        with discimage.open_image(image) as src, open(tmp, "w+b") as dst:
            while True:
                block = src.read(CHUNK)
                if not block:
                    break
                dst.write(block)
            if chosen.allocation == APPEND:
                dst.seek(chosen.lba * SECTOR)
            # Payload first, then metadata: if the process dies between the
            # two the image still describes the file it had, which is a
            # readable disc with a stale extent rather than a record pointing
            # into a hole.
            dst.seek(chosen.lba * SECTOR)
            dst.write(payload)
            pad = (-len(payload)) % SECTOR
            if pad:
                dst.write(b"\x00" * pad)
            if chosen.allocation == IN_PLACE:
                # The tail of the old allocation is the previous file's
                # residue. Zero it: leaving it makes a byte-for-byte audit of
                # a shrinking replacement report bytes nobody wrote.
                old = _sectors(entry.size) * SECTOR
                new = _sectors(len(payload)) * SECTOR
                if old > new:
                    dst.write(b"\x00" * (old - new))
            _patch_record(dst, record_offset, chosen.lba, len(payload))
            if chosen.allocation == APPEND and space.udf is not None:
                # Widen the partition and move the backup anchor BEFORE the
                # File Entry, so the extent it is about to name is inside the
                # partition by the time anything points at it.
                udf.grow_partition(dst, space.udf, grown)
                udf.move_backup_anchor(dst, space.udf,
                                       chosen.volume_space_size - 1)
            if udf_ref is not None:
                udf.update_extent(dst, space.udf, udf_ref,
                                  space.udf.logical(chosen.lba), len(payload),
                                  partition_length=grown)
            if chosen.allocation == APPEND:
                _patch_volume_size(dst, space.pvd_offset,
                                   chosen.volume_space_size)
        os.replace(tmp, out_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _patch_record(fh, offset, lba, size):
    """Extent and length, in **both** byte orders.

    ISO 9660 stores every multi-byte number twice, little-endian then
    big-endian. Writing one and not the other produces an image that opens on
    the tool you tested with and not on the one somebody else uses — and PS2's
    own `GTFSDVD` reads the little-endian half, so the failure would not show
    up in an emulator either.
    """
    fh.seek(offset + 2)
    fh.write(struct.pack("<I", lba) + struct.pack(">I", lba))
    fh.seek(offset + 10)
    fh.write(struct.pack("<I", size) + struct.pack(">I", size))


def _patch_volume_size(fh, pvd_offset, sectors):
    fh.seek(pvd_offset + 80)
    fh.write(struct.pack("<I", sectors) + struct.pack(">I", sectors))


# ----------------------------------------------------------------- auditing --
def _audit(image, out_path, internal_path, payload, audit):
    """Compare the two images, file by file, and read the target back.

    This is a genuine second pass over both images — it does not trust the
    writer's account of what it did. That is the whole point: *"validate the
    RESULTING IMAGE, not merely the inserted file"*.
    """
    audit.ran = True
    audit.source_sha256 = _sha(image)
    audit.output_sha256 = _sha(out_path)

    before = {}
    for disc_file in discwalk.walk(image):
        before[disc_file.path.upper()] = disc_file
    after = {}
    for disc_file in discwalk.walk(out_path):
        after[disc_file.path.upper()] = disc_file

    audit.missing_paths = sorted(set(before) - set(after))
    audit.added_paths = sorted(set(after) - set(before))

    want = internal_path.upper()
    with discimage.open_image(image) as a, discimage.open_image(out_path) as b:
        for key in sorted(before):
            if key not in after:
                continue
            audit.compared_files += 1
            old, new = before[key], after[key]
            same = _same_bytes(a, old, b, new)
            if same:
                continue
            audit.changed_files += 1
            audit.changed_paths.append(before[key].path)
            audit.changed_sectors += _sectors(max(old.size, new.size))
            if key != want:
                # A file nobody asked to change whose bytes moved is the one
                # outcome this whole module exists to make impossible.
                audit.corrupted_files += 1

    # Read the target back through the filesystem, not from the offset we
    # wrote to: an extent field that was not updated would still pass a
    # by-offset check.
    if want in after:
        try:
            got = discwalk.read(out_path, after[want])
        except OSError:                      # the image ends inside the file
            got = b""
        if got != payload:
            audit.corrupted_files += 1
            audit.metadata_changes.append(
                "READ-BACK FAILED: the target reads back %d bytes, not the %d "
                "written" % (len(got), len(payload)))


def _same_bytes(fh_a, a, fh_b, b):
    if a.size != b.size:
        return False
    left = a.size
    fh_a.seek(a.offset)
    fh_b.seek(b.offset)
    while left > 0:
        n = min(CHUNK, left)
        if fh_a.read(n) != fh_b.read(n):
            return False
        left -= n
    return True


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------- insertion --
#
# Adding a file is a different operation from replacing one and it is *not* a
# general one. `replace` rewrites four fields of a record that already exists;
# an insertion has to author a record, and a record nobody authored is a record
# nobody can check. Everything below therefore either copies a sibling's bytes
# or refuses.

class NoRoomInDirectory(ValueError):
    """The parent directory's extent cannot hold another record."""


class AlreadyPresent(ValueError):
    """The path exists. Use `replace`, which is a different operation."""


#: A directory record's fixed head, before the name.
_REC_HEAD = 33


def _dir_of(image, internal_path):
    """`(grandparent record offset, parent _Named)`.

    The grandparent offset is where the parent's own **size** is written, and
    the reason this returns it as well: growing a directory is two writes in
    two different places, and forgetting the second produces an image whose new
    record exists and is never read.
    """
    want = internal_path.upper().rstrip("/")
    parent_path = want.rpartition("/")[0]
    if not parent_path:
        raise Unsupported(
            "%s sits in the root directory, whose size is written in the PVD "
            "as well as in its own record. This writer grows a subdirectory "
            "only" % internal_path)
    for offset, entry in _records(image):
        if entry.is_dir and entry.path.upper() == parent_path:
            return offset, entry
    raise KeyError("%s holds no directory %s"
                   % (os.path.basename(image), parent_path))


def _dir_blob(image, entry):
    with discimage.open_image(image) as fh:
        return bytearray(discimage._read_at(fh, entry.lba * SECTOR,
                                            _sectors(entry.size) * SECTOR))


def _make_record(template, name, lba, size):
    """A new record with `template`'s conventions and the new identity.

    **Every byte that is not the name, the extent or the length comes from a
    sibling.** A PS2 disc's records carry a 14-byte CD-XA System Use area after
    the name; inventing one, or omitting it, would produce a record that
    differs from the hundreds around it in a way nothing here could justify.
    """
    nlen = template[32]
    sysoff = _REC_HEAD + nlen + (1 - (nlen & 1))
    system_use = bytes(template[sysoff:template[0]])
    # **The version suffix is the directory's, not a constant.** ISO 9660
    # stores `NAME.EXT;1`; `discimage` strips it when it reports a name, so a
    # caller naming `/PVEH/HSPC/CAR26.BGV` means the same thing the disc spells
    # with a `;1`. Taking it from the sibling rather than writing `;1` here is
    # what makes a directory using `;2` — or none — come out right.
    sibling = bytes(template[_REC_HEAD:_REC_HEAD + nlen])
    _stem, semi, version = sibling.partition(b";")
    ident = name.encode("ascii") + semi + version
    body = bytearray(template[:_REC_HEAD])
    body[32] = len(ident)
    rec = bytes(body) + ident
    if len(ident) % 2 == 0:
        rec += b"\x00"
    rec += system_use
    if len(rec) % 2:
        rec += b"\x00"
    out = bytearray(rec)
    out[0] = len(rec)
    struct.pack_into("<I", out, 2, lba)
    struct.pack_into(">I", out, 6, lba)
    struct.pack_into("<I", out, 10, size)
    struct.pack_into(">I", out, 14, size)
    return bytes(out)


class Insertion(object):
    """What adding one file would change, before a byte moves."""

    __slots__ = ("internal_path", "parent", "record", "record_offset",
                 "directory_size", "new_directory_size", "lba", "sectors",
                 "size", "volume_space_size", "why", "grand_offset")

    def __init__(self, internal_path):
        self.internal_path = internal_path
        self.parent = None
        self.record = b""
        self.record_offset = 0
        self.directory_size = 0
        self.new_directory_size = 0
        self.lba = 0
        self.sectors = 0
        self.size = 0
        self.volume_space_size = 0
        self.why = ""
        self.grand_offset = 0

    def as_dict(self):
        out = collections.OrderedDict()
        for k in self.__slots__:
            if k in ("record", "parent"):
                continue
            out[k] = getattr(self, k)
        out["parent"] = None if self.parent is None else self.parent.path
        out["record_bytes"] = len(self.record)
        return out

    def __repr__(self):
        return "<Insertion %s %d bytes at LBA %d>" % (
            self.internal_path, self.size, self.lba)


def plan_insert(image, internal_path, size):
    """Where a new file's record and payload would go. Writes nothing.

    Refuses, with the measurement, when:

    * the path already exists — that is `replace`, a different operation;
    * the parent is the root, whose size is stated in the PVD as well;
    * the parent holds a subdirectory, whose `..` record states the parent's
      size a third time and would have to be found and rewritten;
    * the new record does not fit in the sectors the parent already occupies,
      or would straddle a sector boundary. **A directory record may not cross
      one** (ECMA-119 6.8.1.1), so the last record in a sector is followed by
      zero fill and the next begins the next sector;
    * the new record would end exactly on the sector's last byte, which the
      game's GTFS module reads past (`model.gtfs`; since 2026-10-24).
    """
    _check_supported(image)
    want = internal_path.upper().rstrip("/")
    for _offset, entry in _records(image):
        if entry.path.upper() == want:
            raise AlreadyPresent(
                "%s already holds %s; adding is not replacing and this writer "
                "will not do one under the other's name"
                % (os.path.basename(image), internal_path))

    grand_offset, parent = _dir_of(image, internal_path)
    blob = _dir_blob(image, parent)
    kids = list(discimage._iso_dir_records(bytes(blob[:parent.size]),
                                           with_offsets=True))
    subdirs = [e.name for _p, e in kids
               if e.is_dir and e.name not in (".", "..")]
    if subdirs:
        raise Unsupported(
            "%s holds %d subdirectory/subdirectories (%s), each of which "
            "states this directory's size in its own `..` record. Growing it "
            "would mean rewriting every one, and this writer does not"
            % (parent.path, len(subdirs), ", ".join(sorted(subdirs)[:4])))
    template = None
    for pos, entry in kids:
        if not entry.is_dir:
            template = blob[pos:pos + blob[pos]]
    if template is None:
        raise Unsupported(
            "%s holds no file whose record could serve as the template for a "
            "new one, and this writer authors no record from nothing"
            % parent.path)

    space = measure(image)
    name = want.rpartition("/")[2]
    at = max(space.volume_space_size, space.image_sectors)
    need = _sectors(size)
    if at + need > MAX_SECTORS:
        raise WillNotFit(
            "appending %d sectors at LBA %d would make the image %d sectors, "
            "past the %d-sector limit" % (need, at, at + need, MAX_SECTORS))
    record = _make_record(template, name, at, size)

    used = parent.size
    allocated = _sectors(parent.size) * SECTOR
    # Was `> SECTOR` until 2026-10-24, which accepted a record ending exactly
    # on byte 2,048: legal ECMA-119, and fatal to Criterion's GTFS module,
    # whose walk stops only at a zero length byte (`model.gtfs`; `isoemit`
    # and `codecs.iso9660` already refuse it).
    if used % SECTOR + len(record) >= SECTOR:
        ends = used % SECTOR + len(record)
        raise NoRoomInDirectory(
            "%s uses %d of its %d allocated byte(s) and a record for %s is %d "
            "bytes; %s. This writer does not allocate a directory another "
            "sector" % (parent.path, used, allocated, name, len(record),
                        "it would straddle a sector boundary, which ECMA-119 "
                        "6.8.1.1 forbids" if ends > SECTOR else
                        "it would fill the sector to its last byte, which "
                        "the game's disc module reads past (no zero length "
                        "byte would stop its walk)"))
    if used + len(record) > allocated:
        raise NoRoomInDirectory(
            "%s uses %d of its %d allocated byte(s) and a record for %s needs "
            "%d more" % (parent.path, used, allocated, name, len(record)))
    tail = bytes(blob[used:used + len(record)])
    if any(tail):
        raise NoRoomInDirectory(
            "the %d byte(s) after %s's last record are not zero, so this "
            "writer cannot tell padding from something it has not modelled"
            % (len(record), parent.path))

    out = Insertion(internal_path)
    out.parent = parent
    out.record = record
    out.record_offset = parent.lba * SECTOR + used
    out.directory_size = parent.size
    out.new_directory_size = used + len(record)
    out.lba = at
    out.sectors = need
    out.size = size
    out.volume_space_size = at + need
    out.grand_offset = grand_offset
    out.why = ("a %d-byte record appended to %s (%d -> %d of %d allocated "
               "bytes, copied from a sibling record's own conventions), and "
               "the payload appended at LBA %d. No existing file moves and no "
               "directory is relocated"
               % (len(record), parent.path, used, out.new_directory_size,
                  allocated, at))
    return out


def _insert_record(dst, ins, payload, space):
    dst.seek(ins.lba * SECTOR)
    dst.write(payload)
    pad = (-len(payload)) % SECTOR
    if pad:
        dst.write(b"\x00" * pad)
    dst.seek(ins.record_offset)
    dst.write(ins.record)
    for offset in (ins.parent.lba * SECTOR + 10, ins.grand_offset + 10):
        dst.seek(offset)
        dst.write(struct.pack("<I", ins.new_directory_size)
                  + struct.pack(">I", ins.new_directory_size))
    _patch_volume_size(dst, space.pvd_offset, ins.volume_space_size)


@contextlib.contextmanager
def work_folder(parent, prefix):
    """A folder in `parent` to build an output in, removed on the way out.

    Not `tempfile.TemporaryDirectory`: on Windows, since Python 3.12.4, that
    folder admits only its owner, and a file renamed out of it stays that way.
    Windows then attaches a finished disc image and shows no volume for it
    (observed 2026-12-23; a plain copy of the same image mounts). A folder
    made here passes on `parent`'s own permissions.
    """
    path = os.path.join(parent, prefix + uuid.uuid4().hex)
    os.mkdir(path)
    try:
        yield path
    finally:
        shutil.rmtree(path)


def insert_many(image, entries, out_path, before=None):
    """Append a group of files to one private copy, planning each in turn.

    A later entry sees all previous records and extent growth. An error
    discards only this transaction's scratch directory.

    On a bridged image the files are added to the UDF tree as well, once all
    of them are placed: one File Entry each, then a backup anchor as the new
    last sector (`codecs.udf.add_files`). A UDF tree that cannot take them is
    refused before the image is copied. `insert` writes ISO 9660 only.
    """
    if _is_source(image, out_path):
        raise WouldOverwriteSource("the output is the source image")
    if os.path.lexists(out_path):
        raise FileExistsError(out_path)
    if not entries:
        raise ValueError("no files to insert")
    volume = udf.read(image)
    if volume is not None:
        with discimage.open_image(image) as src:
            udf.plan_add(src, volume, [(path, len(data)) for path, data in entries])
    parent = os.path.dirname(os.path.abspath(out_path))
    planned = []
    with work_folder(parent, ".insert-") as work:
        tmp = os.path.join(work, "stage.iso")
        for index, (path, data) in enumerate(entries):
            if before:
                before(index, path)
            current = tmp if index else image
            ins = plan_insert(current, path, len(data))
            space = measure(current)
            if not index:
                with discimage.open_image(image) as src, open(tmp, "xb") as dest:
                    while True:
                        block = src.read(CHUNK)
                        if not block:
                            break
                        dest.write(block)
            with open(tmp, "r+b") as dest:
                _insert_record(dest, ins, data, space)
            planned.append(ins)
        if volume is not None:
            with open(tmp, "r+b") as dest:
                last = udf.add_files(
                    dest, udf.read(dest),
                    [(ins.internal_path, ins.lba, ins.size) for ins in planned],
                    planned[-1].lba + planned[-1].sectors)
                _patch_volume_size(dest, space.pvd_offset, last + 1)
        if os.name == "nt":
            os.rename(tmp, out_path)
        else:
            os.link(tmp, out_path)
    return planned


def insert(image, internal_path, payload, out_path, report=None):
    """Add `payload` as a new file, into a **new** image at `out_path`.

    ISO 9660 only: on a bridged image the UDF tree does not name the new file.
    `insert_many` writes both.

    Four writes: the payload, appended past the end of the volume; the new
    record; the parent's size, in its own `.` record and in the grandparent's
    record for it; and the PVD's volume space size. The allocation is the one
    `CROSSGEN_VEHICLE_RUNTIME.md` 17.1 has already been read by the console.
    """
    if _is_source(image, out_path):
        raise WouldOverwriteSource(
            "the output is the source image (%s); write somewhere else"
            % os.path.basename(image))
    ins = plan_insert(image, internal_path, len(payload))
    space = measure(image)
    parent = os.path.dirname(os.path.abspath(out_path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    tmp = out_path + ".partial"
    try:
        with discimage.open_image(image) as src, open(tmp, "wb") as dst:
            while True:
                block = src.read(CHUNK)
                if not block:
                    break
                dst.write(block)
            _insert_record(dst, ins, payload, space)
        os.replace(tmp, out_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    if report is not None:
        report(ins)
    return ins

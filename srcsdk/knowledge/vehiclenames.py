r"""
srcsdk.knowledge.vehiclenames — what the game calls its own cars.

    display_names(build_root)     -> {"MSCLCAR1": "Muscle Type 1", ...}
    label(build_root, "MSCLCAR1") -> "MSCLCAR1 -- Muscle Type 1"
    identity_of_path("PVEH/MSCL/CAR1.BGV") -> "MSCLCAR1"

**A modder says "Sports Type 2" and every surface in this product says
`SPRTCAR2`.** The tester feedback that opened the RC14 brief names four cars
and names all four the way the game does; nothing here could translate. The
join is not archaeology and it is not stored anywhere in this project: it is
read out of the user's own executable, at run time, from tables
`model.b3cardinality` has resolved for months.

Where it comes from
-------------------
`resolve()` locates the nine per-vehicle tables the linker laid out together.
Two of them are string ids — `strA` upper case, `strB` title case — and both
index the build's own `GLOBAL<xx>.BIN`, which `model.b3strings` reads. So the
name a player sees is `strings[strB[ordinal]]`, and the ordinal is the position
of the car's CGtID in `maCarID`, which is what the engine's own
`GetVehicleIndexFromID` scans.

Measured 2026-09-02 on SLUS-21050: **67 of 67** resolve, and the four the
tester named come back `Sports Type 2`, `Sports Type 4`, `Muscle Type 1`,
`Compact Type 2`.

Why it is not a shipped table
-----------------------------
It is the user's game's text, in the user's game's language. `GLOBALFR.BIN`
sits beside `GLOBALUS.BIN` on the same disc and a French modder's cars are
called French things. Shipping one region's list would be shipping game data
*and* would be wrong for everybody else.

Never a refusal
---------------
Every failure — no build, no executable, a build whose roster this cannot
locate, a string table that will not read — answers `{}`. A display name is a
convenience, and a surface that could not decorate a list must still show the
list.

Stdlib-only.
"""
import io
import itertools
import os
import struct

#: `{build_root: {name: display}}`. Resolving costs one executable read and one
#: string-table read; a picker refills whenever a project opens.
_CACHE = {}

#: The directory every Burnout 3 vehicle is addressed under, and the file that
#: carries the vehicle itself. **One spelling for both.**
#: `tools.modoffer.EXPORTABLE["b3.car"]` reads them from here rather than
#: restating them, so the packaging table and the identity rule below cannot
#: disagree about where a car lives.
VEHICLE_ROOT = "PVEH"
CARRIER_SUFFIX = ".BGV"

#: Which of the two name tables is offered. `strB` is title case, which is what
#: the front end prints beside a car.
TABLE = "strB"

#: The string id the engine returns on its failure path. A vehicle whose name
#: was never authored resolves to `UNKNOWN TRACK` through it, and that is not a
#: name — it is the absence of one, so it is dropped rather than shown.
FAILURE_STRING = 1279


def _is_table(name):
    upper = name.upper()
    return upper.startswith("GLOBAL") and upper.endswith(".BIN")


def _from_image(image, region):
    """`(executable, [string table])` of a disc image, as bytes, in the order
    of `gamenames.language_files`."""
    from ..core import discfs
    boot = discfs.boot_entry(image)
    if boot is None:
        return b"", ()
    from .gamenames import language_files
    found = {e.name: e for e in discfs.entries(image) if _is_table(e.name)}
    return discfs.read(boot), _each(
        found[name] for name in language_files(
            [(e.name, e.size) for e in found.values()], region))


def _each(entries):
    """The bytes of each entry the image holds whole."""
    from ..core import discfs
    for entry in entries:
        try:
            yield discfs.read(entry)
        except OSError:
            continue


def _from_folder(build_root, region):
    """`_from_image` for an extracted game folder."""
    boot = _boot(build_root)
    if not boot:
        return b"", ()
    with io.open(boot, "rb") as fh:
        return fh.read(), _string_tables(build_root, region)


def _string_tables(build_root, region=""):
    """The bytes of the build's own `GLOBAL<xx>.BIN` files.

    A disc ships one per language and they are the same table in different
    words. `gamenames.language_files` orders them for every game: the English
    one, then the largest. (Until 2026-12-23 the largest came first. The names
    are in English in every Burnout 3 file, so nothing changed here; on a
    Legends disc the largest is Spanish.)
    """
    from .gamenames import language_files
    found = {}
    for base, _dirs, names in os.walk(build_root):
        for name in names:
            if _is_table(name):
                path = os.path.join(base, name)
                try:
                    found[name] = (os.path.getsize(path), path)
                except OSError:
                    continue
    for name in language_files([(n, size) for n, (size, _path)
                                in found.items()], region):
        try:
            with io.open(found[name][1], "rb") as fh:
                yield fh.read()
        except OSError:
            continue


def _readable(blobs):
    """The string tables among ``blobs``, read one at a time as asked."""
    from ..model import b3strings
    for blob in blobs:
        try:
            yield b3strings.read(blob)
        except Exception:                                    # noqa: BLE001
            continue


def _boot(build_root):
    for name in sorted(os.listdir(build_root)):
        if name.upper().startswith(("SLUS", "SLES", "SLPM", "SLAJ", "SLKA",
                                    "SCES", "SCUS")):
            path = os.path.join(build_root, name)
            if os.path.isfile(path):
                return path
    return ""


def display_names(build_root, refresh=False):
    """`{car id: what the game calls it}`. `{}` when anything is missing.

    `build_root` is a game folder or a disc image.
    """
    key = os.path.abspath(build_root) if build_root else ""
    if not key or not os.path.exists(key):
        return {}
    if not refresh and key in _CACHE:
        return _CACHE[key]
    out = {}
    try:
        from ..model import b3cardinality
        from . import entities
        region = getattr(entities._scope_of(key)[1], "region", "") or ""
        blob, tables = (_from_image if os.path.isfile(key)
                        else _from_folder)(key, region)
        build = b3cardinality.resolve(blob) if blob else None
        if build is not None:
            img = build.img
            column = build.tables[TABLE]
            offset = img.off + (column.addr - img.va)
            wanted = [(name, sid) for name, sid in zip(
                build.names, struct.unpack_from("<%dI" % column.count, blob,
                                                offset))
                if sid != FAILURE_STRING]
            # The second table is asked for what the first does not say.
            for table in itertools.islice(_readable(tables), 2):
                for name, sid in wanted:
                    text = (table.strings[sid] or "").strip() \
                        if sid < len(table.strings) else ""
                    if text:
                        out.setdefault(name, text)
                if len(out) == len(wanted):
                    break
    except Exception:                                        # noqa: BLE001
        out = {}
    _CACHE[key] = out
    return out


def label(build_root, name, names=None):
    """`"MSCLCAR1 -- Muscle Type 1"`, or just the id.

    The id comes first and always: it is what every other surface, every
    refusal and every disc path uses, and a list sorted by a display name
    would put `Assassin Muscle` under A when the author is looking for MSCL.
    """
    text = (names if names is not None
            else display_names(build_root)).get(name)
    return "%s -- %s" % (name, text) if text else str(name)


def labels(build_root, names):
    """`[(id, label)]` for a list of ids, resolved once."""
    table = display_names(build_root)
    return [(n, label(build_root, n, table)) for n in names]


def id_of(text):
    """The id out of a label. Accepts a bare id unchanged.

    A picker stores what the project holds — the id — and shows the label, so
    every commit path goes through this rather than through a `split` written
    at the call site.
    """
    return str(text or "").split(" -- ", 1)[0].strip()


def _split_path(internal_path):
    """`(CLASS, STEM, SUFFIX)` out of a disc path, upper case. Never raises."""
    text = str(internal_path or "").replace("\\", "/")
    base = text.rsplit("/", 1)[-1]
    stem, suffix = os.path.splitext(base)
    parts = text.rsplit("/", 2)
    klass = parts[-2] if len(parts) >= 2 else ""
    return klass.upper(), stem.upper(), suffix.upper()


def identity_of_path(internal_path):
    """Which car a disc path names — `PVEH/MSCL/CAR1.BGV` → `"MSCLCAR1"`.

    `""` when the path names no vehicle, and `path_refusal` says why.

    **The one owner of the inverse of the engine's own path builder.**
    `model.b3cardinality` states the forward direction: a disc path is
    composed from a car id as `/PVEH/<id[:4]>/<id[4:]>.BGV`, because
    `BuildVehiclePath` at `0x00251F40` appends `name[0:4]`, `"/"` and
    `name[4:]` (`b3cardinality.py:337-343, 355-358`). Reading it backwards is
    therefore the class directory followed by the file's stem, and nothing
    else — which is exactly what `tools.modoffer.offer_for` derived inline and
    what Explorer Next's `adapter/compose.car_identity` derived a second time
    with a `.BGV` suffix test of its own. Two copies of a game rule is one
    copy too many (RC-C1).

    **What is checked and what is the caller's.** The carrier suffix is
    checked here, because that is the half the adapter was restating. The
    `PVEH` component is **not** required: `core.title.build_root_by_layout`
    is what establishes it, callers reach this with a build root already in
    hand, and a car the author has copied out of the game keeps its class
    directory while losing everything above it. So this reads the last two
    components and says so, rather than pretending to a check it does not
    make.

    The class is four characters because the engine's dispatch is a
    `strncmp` chain over exactly four (`b3cardinality.name_refusal`). Which
    four are legal is `b3cardinality.CLASS_NAMES`' question and it is asked
    when somebody *authors* a name, not when a path is read: a disc that
    holds a class this table has not met is evidence, and answering `""` for
    it would lose the evidence.
    """
    klass, stem, suffix = _split_path(internal_path)
    if suffix != CARRIER_SUFFIX or len(klass) != 4 or not stem:
        return ""
    return klass + stem


def revenge_default_paint_bank(path):
    """The nearby Revenge roster's valid default bank, or ``None``.

    The roster codec and its sibling lookup remain SDK implementation details;
    the Explorer asks this per-vehicle question through a knowledge door.
    """
    from ..codecs import gen3tables                       # noqa: PLC0415

    try:
        parts = os.path.normpath(path).split(os.sep)
        at = next(i for i, part in enumerate(parts)
                  if part.lower() == "pveh")
        key = "".join(parts[at + 1:-1]) + os.path.splitext(parts[-1])[0]
        source = gen3tables.find_sibling(
            path, ("pveh", "vehicles"), ("vlist.bin",))
        if not source:
            return None
        with open(source, "rb") as fh:
            roster = gen3tables.read_vehicle_list(fh.read())
        if roster.version not in (7, 9):
            return None
        row = next((r for r in roster.rows if r.name.upper() == key.upper()),
                   None)
        value = row.fields.get("man8VehicleDefaultColour") if row else None
        return value if isinstance(value, int) and 0 <= value < 8 else None
    except (OSError, ValueError, StopIteration):
        return None


def path_refusal(internal_path):
    """Why `internal_path` names no vehicle, or `""` when it names one.

    The sentence `tools.modoffer.offer_for` used to compose inline, kept
    beside the rule it explains so that the refusal and the test cannot drift.
    """
    klass, stem, suffix = _split_path(internal_path)
    if suffix != CARRIER_SUFFIX:
        return ("a Burnout 3 vehicle is carried by a %s file, and %r is not"
                % (CARRIER_SUFFIX, suffix or "extension-less"))
    if len(klass) != 4 or not stem:
        return ("a Burnout 3 vehicle is named by its four-letter class "
                "directory and its file, and %r is not"
                % os.path.join(klass, stem))
    return ""

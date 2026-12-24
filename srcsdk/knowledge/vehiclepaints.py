"""srcsdk.knowledge.vehiclepaints — every paint a vehicle comes in.

    choices(path, codec, model, images) -> [Paint, ...]     default first

A Burnout car's color is stored in one of three ways, and a person choosing
one should not have to know which:

* **As pictures.** Burnout 3 onward keeps one index map and up to eight
  palettes (PS2, PSP, Xbox), or a map and a palette picture with one row per
  color (Xbox 360). Burnout 2's Xbox Custom Series, stock and super cars keep
  four whole skins. The Nintendo DS cars keep separate pages. The codec says so
  on each `core.preview.ImageTrack` (`paint` and `material`), and the choices
  here are those tracks grouped.
* **As a multiplier.** Burnout 1 and 2 paint a white skin: the chosen color is
  written into the material color of the painted surfaces and the hardware
  multiplies it in. The surfaces are the codec's to name
  (`codecs.rcx.PAINTED`); the colors are not in the car at all.
* **As a statement of which one is first.** Revenge, Dominator and their
  handheld siblings keep each car's default color in `PVEH/VLIST.BIN`.

Where the multiplied colors come from
-------------------------------------
**Burnout 1** ships them as text beside the cars, and the game parses that
text (`CPowerPipe::Init`, 2001-09-12 prototype): `PLAYCARS/GLOBAL/RC_GLOSS.TXT`
is fifteen colors with the designers' names after a built-in white, and
`RC_PALET.TXT` lists, per car, up to five of the sixteen, counted from 1.
Traffic takes one of the sixteen in `TRAFCARS/GLOSS.TXT`.

**Burnout 2** compiles them in. `CMenuManager::Init` writes each car's list
into its `CCarData`, and `kanDefaultColourIndices` says which one each player
starts on. `B2_CAR_COLOURS` is that list, read out of the code of ten PS2
executables and the Xbox ones by the same reader (2026-12-23), which agree but
for three rows; the default table is read from the player's own executable,
and its rows tell the variants apart (`_b2_variant`). Traffic cycles through
`_trafficColours`, the same sixteen Burnout 1 names.

Stdlib-only. Never raises: a missing file or executable costs a name or a
default, never the list.
"""
import collections
import os
import re
import struct

from ..core import openable

#: One paint. `pictures` is `{material: ImageTrack}` and `tint` the RGB the
#: painted surfaces are multiplied by (1.0 is the skin as stored); either may
#: be empty. `swatch` is an RGB of 0..255 to show beside the name, or None.
Paint = collections.namedtuple(
    "Paint", "index name default pictures tint swatch note")

#: `CRaceCar::SetAndRebuildColour` writes `channel / 255 * 1.1`.
B2_CAR_GAIN = 1.1
#: `CTrafficSystem::FixUpTRA` divides by 232.
TRAFFIC_WHITE = 232.0

#: `ECarID`, by the folder each car is loaded from.
B2_CARS = ("comp", "coupe", "sport", "road", "pick", "usmus", "suv", "compcs",
           "coupecs", "sportcs", "roadcs", "pickcs", "usmuscs", "suvcs",
           "copcar", "hotrod", "stock", "jmus", "super", "classic", "gangsta",
           "driveed")

_WHITE = ("e6e6e6",)
B2_CAR_COLOURS = {
    "comp": ("e6e6e6", "460000", "a00000", "d2b400", "8c8c91", "3c3c3c",
             "465aaf", "282887"),
    "coupe": ("e6e6e6", "460000", "8c0000", "f0be00", "8c8c91", "1e1e1e",
              "3c3c8c"),
    "sport": ("e6e6e6", "460000", "8c0000", "d2b400", "8c8c91", "1e1e1e",
              "323282"),
    "road": ("ebebeb", "460000", "8c0000", "f09d04", "8c8c91", "282828",
             "282882"),
    "pick": ("e6e6e6", "460000", "a00000", "d2b400", "8c8c91", "282828",
             "465aaf", "282887"),
    "usmus": ("e6e6e6", "460000", "8c0000", "f0be00", "8c8c91", "323282"),
    "suv": ("dcdcdc", "5a0000", "232323", "00285a"),
    "roadcs": ("e6e6e6", "fdd112", "5a0005", "212264"),
    "jmus": ("e6e6e6", "697d7d", "141414", "000064", "820000", "500000",
             "e1b900", "5a3950"),
    "classic": ("e6e6e6", "7d7d7d", "141414", "282864", "6e0000", "e6e6a0",
                "e6a0b0", "7d7dbe"),
    "gangsta": ("e6e6e6", "141414", "3c0000", "50507d"),
}
#: The three rows that differ between builds, by the default table's own row
#: for that car: the 2002-07-27 and 07-29 prototypes have a seventh muscle
#: color, the prototypes and demos before 2002-08-31 give the custom roadster
#: two, and the Xbox builds one (and four liveries).
B2_VARIANTS = {
    ("usmus", (5, 4, 6, 3)): ("e6e6e6", "460000", "8c0000", "f0be00",
                              "8c8c91", "1e1e1e", "323282"),
    ("roadcs", (0, 1, 0, 1)): ("e6e6e6", "101010"),
    ("roadcs", (0, 0, 0, 0)): _WHITE,
}
#: `kanDefaultColourIndices`, 22 rows of 4 words, one per player.
B2_DEFAULTS = {"comp": 6, "coupe": 6, "sport": 5, "road": 2, "pick": 4,
               "usmus": 5, "suv": 1, "roadcs": 1, "jmus": 4, "classic": 2}
_B2_DEFAULT_KEY = (6, 2, 3, 4, 6, 4, 3, 1)

#: `_trafficColours` (Burnout 2, every held build) and `TRAFCARS/GLOSS.TXT`
#: (Burnout 1), whose comments are the names.
TRAFFIC_COLOURS = (
    ("White", (229, 229, 229)), ("Red", (153, 0, 0)),
    ("Silver", (158, 166, 166)), ("Cherry red", (130, 40, 40)),
    ("Silvery sky blue", (78, 96, 131)), ("Dark blue", (72, 72, 127)),
    ("Light green", (0, 66, 99)), ("Dark forest green", (144, 141, 127)),
    ("Darkish red", (111, 0, 0)), ("Dark blue 2", (60, 60, 105)),
    ("Black", (101, 129, 122)), ("Grey / silver", (180, 180, 180)),
    ("Yellow", (232, 195, 11)), ("Light blue", (123, 151, 174)),
    ("Dark green", (0, 66, 99)), ("Bright blue", (75, 90, 125)))

#: The largest file read whole for a table that sits in an executable.
_EXECUTABLE_LIMIT = 32 * 1024 * 1024


def choices(path, codec, model, images=()):
    """Every paint of the vehicle at `path`, the default first. Empty when it
    comes in one."""
    codec = codec or ""
    found = _pictures(images, default_bank(path)
                      if codec == "bgv" else None)
    if len(found) > 1:
        return found
    tints = {"rcx": _b2_car, "pcf": _b1_car, "tra": _traffic,
             "rwstream": _b1_model}.get(codec)
    if not tints:
        return []
    try:
        return tints(path, model)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return []                       # a damaged file has no paint to offer


def _ordered(rows):
    """The default first, the rest as the game orders them."""
    return sorted(rows, key=lambda p: (not p.default, p.index))


# ------------------------------------------------------------------ pictures --
def _pictures(images, default):
    rows = collections.OrderedDict()
    for track in images or ():
        if getattr(track, "paint", None) is None:
            continue
        rows.setdefault(track.paint, {})[track.material or "paint"] = track
    if default not in rows:
        default = 0
    out = []
    for k, pictures in sorted(rows.items()):
        lead = pictures.get("paint") or next(iter(pictures.values()))
        named = lead.title if lead.title != lead.label else ""
        name = named or "Color %d" % (k + 1)
        out.append(Paint(k, name, k == default, pictures, None, None,
                         lead.note))
    return _ordered(out)


def default_bank(path):
    """The palette a Revenge, Dominator or later roster gives this car.

    `man8VehicleDefaultColour` (Revenge) and `mn8VehicleDefaultColour`
    (Dominator) in the `VLIST.BIN` beside the class folders. None where there
    is no roster, the roster has no such field (Burnout 3, Legends), or the
    value is outside the eight a car can have: 8 is authored on specials with
    one bank.
    """
    from ..codecs import gen3tables
    parts = [p for p in re.split(r"[/\\!]", str(path or "")) if p]
    at = next((i for i, p in enumerate(parts) if p.lower() == "pveh"), None)
    if at is None or at + 1 >= len(parts):
        return None
    key = "".join(parts[at + 1:-1]) + os.path.splitext(parts[-1])[0]
    folder = _ancestor(path, len(parts) - 1 - at)
    source = _named(folder, "vlist.bin")
    if not source:
        return None
    try:
        got = openable.read(source)
        roster = gen3tables.read_vehicle_list(got.blob)
    except (OSError, ValueError, struct.error, AttributeError):
        return None
    row = next((r for r in roster.rows if r.name.upper() == key.upper()), None)
    if row is None:
        return None
    value = row.fields.get("man8VehicleDefaultColour",
                           row.fields.get("mn8VehicleDefaultColour"))
    return value if isinstance(value, int) and 0 <= value < 8 else None


# -------------------------------------------------------------------- tints --
def _tint(index, name, rgb, default, gain, white=255.0, note=""):
    return Paint(index, name, default, {},
                 tuple(min(1.0, c / white * gain) for c in rgb), tuple(rgb),
                 note)


def _b2_car(path, model):
    stem = _stem(path)
    if stem not in B2_CARS:
        return []
    rows = _b2_default_rows(path)
    row = rows[B2_CARS.index(stem)] if rows else None
    colours = B2_VARIANTS.get((stem, row),
                              B2_CAR_COLOURS.get(stem, _WHITE))
    if len(colours) < 2:
        return []
    first = row[0] if row else B2_DEFAULTS.get(stem, 0)
    return _ordered([_tint(
        k, "Color %d" % (k + 1), tuple(bytes.fromhex(c)),
        k == first, B2_CAR_GAIN,
        note="the car select screen's color %d of %d" % (k + 1, len(colours)))
        for k, c in enumerate(colours)])


def _b2_default_rows(path):
    """`kanDefaultColourIndices` out of the player's own executable, or None."""
    blob = _executable(path)
    for order in "<>":
        at = blob.find(struct.pack(order + "8I", *_B2_DEFAULT_KEY))
        if at >= 0 and at + 352 <= len(blob):
            words = struct.unpack_from(order + "88I", blob, at)
            # The last row's spare words are past the table on GameCube.
            return [words[4 * k:4 * k + 4] for k in range(22)]
    return None


def _executable(path):
    from ..core import title
    try:
        boot = title.boot_locator(path)
        if not boot:
            return b""
        got = openable.read(boot, limit=_EXECUTABLE_LIMIT)
        return got.blob or b""
    except (OSError, ValueError, TypeError):
        return b""


def _b1_model(path, model):
    """A Burnout 1 vehicle kept as a RenderWare model (every Xbox one, and the
    PS2 prototype's): which list it takes is its painted material's pipeline."""
    from ..codecs import rwgeometry
    kinds = rwgeometry.pipelines(model)
    if rwgeometry.PIPELINE_PAINTED_CAR in kinds:
        return _b1_car(path, model)
    if rwgeometry.PIPELINE_PAINTED_TRAFFIC in kinds:
        for up in (1, 2, 3):
            gloss = _gloss(_text(_ancestor(path, up), "gloss.txt"))
            if gloss:
                return _gloss_rows(gloss)
        return _gloss_rows(())
    return []


def _b1_car(path, model):
    """`RC_PALET.TXT`'s row for this car, in `RC_GLOSS.TXT`'s colors.

    A `.PCF` sits in `PLAYCARS`, the streamed halves one folder down, and
    `GLOBAL` is in the first of them.
    """
    gloss = palet = ""
    for up in (1, 2):
        shared = _child(_ancestor(path, up), "global")
        gloss, palet = (_text(shared, "rc_gloss.txt"),
                        _text(shared, "rc_palet.txt"))
        if gloss and palet:
            break
    if not gloss or not palet:
        return []
    colours = [("White", (255, 255, 255))] + _gloss(gloss)
    stem = re.sub(r"gcn$", "", _stem(path))
    row = next((line.split(":", 1)[1] for line in palet.splitlines()
                if ":" in line and stem.startswith(
                    line.split(":", 1)[0].strip().lower())), "")
    picks = [int(n) - 1 for n in re.findall(r"\d+", row)][:5]
    picks = [n for n in picks if 0 <= n < len(colours)]
    if len(picks) < 2:
        return []
    return [_tint(k, colours[n][0], colours[n][1], k == 0, 1.0,
                  note="color %d of the car's row in RC_PALET.TXT" % (k + 1))
            for k, n in enumerate(picks)]


def _traffic(path, model):
    """The sixteen traffic colors, when some model in the library takes one."""
    painted = getattr(model, "painted_models", None)
    if not painted or not painted():
        return []
    if getattr(model, "generation", None) == 0:
        return _gloss_rows(_gloss(_text(_ancestor(path, 1), "gloss.txt")))
    return [_tint(k, name, rgb, k == 0, 1.0, TRAFFIC_WHITE, _TRAFFIC_NOTE)
            for k, (name, rgb) in enumerate(TRAFFIC_COLOURS)]


_TRAFFIC_NOTE = "traffic takes these in turn, from the first"


def _gloss_rows(listed):
    """Burnout 1's sixteen as `TRAFCARS/GLOSS.TXT` lists them, or as every
    held copy of it does when the file is not there."""
    return [_tint(k, name, rgb, k == 0, 1.0, note=_TRAFFIC_NOTE)
            for k, (name, rgb) in enumerate(
                listed if len(listed) == 16 else TRAFFIC_COLOURS)]


def _gloss(text):
    """`[(name, (r, g, b))]` of a `GLOSS.TXT`: three numbers and a comment."""
    out = []
    for line in (text or "").splitlines():
        m = re.match(r"\s*(\d+)\s+(\d+)\s+(\d+)\s*(?://\s*(.*?))?\s*$", line)
        if m:
            name = (m.group(4) or "").replace(" duplicate", "").strip()
            # The file abbreviates its own comments ("light blu").
            name = re.sub(r"\bblu$", "blue", name)
            name = (name[:1].upper() + name[1:]) or "Color %d" % (len(out) + 1)
            held = {other for other, _rgb in out}
            number, plain = 1, name
            while name in held:
                number += 1
                name = "%s %d" % (plain, number)
            out.append((name, tuple(min(255, int(m.group(k)))
                                    for k in (1, 2, 3))))
    return out


# ---------------------------------------------------------- finding the files --
def _stem(path):
    name = re.split(r"[/\\!]", str(path or ""))[-1]
    return os.path.splitext(name)[0].lower()


def _ancestor(path, up):
    """The folder `up` levels above a file, on a disk or in an image."""
    text = str(path or "")
    head, bang, member = text.partition("!")
    if not bang:
        for _ in range(up):
            text = os.path.dirname(text)
        return text
    parts = member.replace("\\", "/").split("/")
    return head + bang + "/".join(parts[:len(parts) - up])


def _child(folder, name):
    """`folder`'s subfolder called `name` in any case, as the source spells it."""
    if "!" in folder:
        return folder + "/" + name               # members match in any case
    try:
        return next((os.path.join(folder, n) for n in os.listdir(folder)
                     if n.lower() == name), "")
    except OSError:
        return ""


def _named(folder, name):
    if not folder:
        return ""
    return next((p for n, p in openable.directory_files(folder)
                 if n.lower() == name), "")


def _text(folder, name):
    where = _named(folder, name)
    if not where:
        return ""
    try:
        return (openable.read(where).blob or b"").decode("latin-1")
    except (OSError, ValueError):
        return ""

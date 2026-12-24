"""
srcsdk.model.gamemode — what a `.bgd` gameplay layer is, according to the engine.

A track's authored gameplay data is split across files named by the loader's
own template, `"%s%s%1x_%02x.bgd"`. The `%1x` digit is a **gameplay layer**,
and for a long time this project could state the arithmetic that produced it
but not what any layer meant — so the exporter picked one with a heuristic
("richest node count"), which silently exported crash-junction data as though
it were the race track.

The digit is `EGameModeUniqueTypes + 1`. That comes from `CGameData::Setup`
(Aug 5 prototype, `0x0022B750`, mangled
`Setup__9CGameDataF20EGameModeUniqueTypesScPv`, from
`M:\\Burnout 2 Code\\gamesource\\Race\\CGameData.cpp`) — the only reference to
the format string at `0x002D7780`, whose key instruction is
`22b794  addiu $t0, $s2, 1`.

The enumerators come from the same executable, via `AT_element_list`:

    0  eGAMEMODE_NORMAL           ->  layer 1
    1  eGAMEMODE_CUSTOM_SERIES    ->  layer 2
    2  eGAMEMODE_TIME_ATTACK      ->  layer 3
    3  eGAMEMODE_PURSUIT          ->  layer 4
    4  eGAMEMODE_CRASH            ->  layer 5
    5  eGAMEMODE_DRIVERS_ED       ->  layer 6
    6  eGAMEMODE_MAX_UNIQUE_TYPES     (count sentinel, not a layer)

**`EGameModeUniqueTypes` is not `EGameMode`.** The latter has 22 members and
drives the replay-camera layer; this one has 7 and drives the `.bgd` layer.
Several game modes share one set of authored gameplay objects — that is what
"unique types" means — so a one-player race and a two-player race both read
layer 1, and the enum is the engine saying which modes need their own data.

Nothing here is inferred from the filesystem. The corpus *agrees* — layer 5
carries zone slots `01`-`09` where layers 1–4 carry only `_01`, and layer 6
carries `01`-`06` — and that agreement is a check, not the source.
"""
import collections

#: `EGameModeUniqueTypes`, as declared. Recovered from the August 5 prototype's
#: `.debug` section and identical in the July 27 and July 29 builds.
UNIQUE_TYPES = (
    (0, "eGAMEMODE_NORMAL"),
    (1, "eGAMEMODE_CUSTOM_SERIES"),
    (2, "eGAMEMODE_TIME_ATTACK"),
    (3, "eGAMEMODE_PURSUIT"),
    (4, "eGAMEMODE_CRASH"),
    (5, "eGAMEMODE_DRIVERS_ED"),
    (6, "eGAMEMODE_MAX_UNIQUE_TYPES"),
)

#: The count sentinel terminating the enum. Not a layer.
SENTINEL = "eGAMEMODE_MAX_UNIQUE_TYPES"

#: Short, human-facing names. **These are labels for a UI, not evidence** --
#: the enumerator is the fact and this is a rendering of it, which is why both
#: travel together in `Layer` rather than one replacing the other.
_LABELS = {
    "eGAMEMODE_NORMAL": "Race",
    "eGAMEMODE_CUSTOM_SERIES": "Custom Series",
    "eGAMEMODE_TIME_ATTACK": "Time Attack",
    "eGAMEMODE_PURSUIT": "Pursuit",
    "eGAMEMODE_CRASH": "Crash",
    "eGAMEMODE_DRIVERS_ED": "Driving Lessons",
}


class Layer(object):
    """One `.bgd` gameplay layer: its digit, its mode, and what names it."""

    __slots__ = ("digit", "mode", "enumerator", "label")

    def __init__(self, digit, mode, enumerator, label):
        self.digit = digit
        self.mode = mode
        self.enumerator = enumerator
        self.label = label

    def __repr__(self):
        return "<Layer %d %s>" % (self.digit, self.enumerator)

    def as_dict(self):
        return collections.OrderedDict([
            ("layer", self.digit),
            ("mode", self.mode),
            ("enumerator", self.enumerator),
            ("label", self.label),
            # **The consumers travel with the layer.** Several player modes
            # read one gameplay layer, so this is what says how far an edit
            # reaches; a consumer computing it would need the jump table, and
            # the Blender add-on cannot import this module.
            ("consumer_modes", modes_consuming_layer(self.digit)),
        ])


#: Every layer the engine can name, keyed by its filename digit.
LAYERS = collections.OrderedDict(
    (value + 1, Layer(value + 1, value, name, _LABELS[name]))
    for value, name in UNIQUE_TYPES if name != SENTINEL)

#: **Which player modes consume which gameplay layer.** `EGameMode` value →
#: `EGameModeUniqueTypes` value, read out of the jump table `CTrack::Setup`
#: dispatches through at `0x002486A8` (`jr $v0` over a 16-entry table at
#: **`0x002D84A0`**, Aug 5 prototype). This is the *sharing* relation: several
#: player modes read one authored gameplay set, which is what "unique types"
#: means and what makes an edit to one layer reach more than one mode.
#:
#: `sltiu $at, $v0, 16` guards the table, so **every mode >= 16 takes the
#: default**, `eGAMEMODE_NORMAL`. Modes 16–21 (`ILINKRACE`, `ILINKFREERUN`,
#: `CREDITS`, `DEMOLOOP`, `CARVIEWER`, and the count sentinel) are therefore
#: not absent from this table — they are covered by its default arm.
#:
#: `RACE_OR_CUSTOM_SERIES` is a genuine runtime branch, not an unread one: the
#: race family lands on `0x002486B0`, which loads a value and picks
#: `eGAMEMODE_NORMAL` when it is `< 7`, `eGAMEMODE_CUSTOM_SERIES` when it is
#: `7..13`, and `eGAMEMODE_NORMAL` again at `>= 14`. Which of the two a given
#: session reads is decided by state this table cannot see, so it is named
#: rather than guessed.
RACE_OR_CUSTOM_SERIES = "race-or-custom-series"

MODE_CONSUMES = {
    0: 0,                       # eGAMEMODE_FRONTEND
    1: RACE_OR_CUSTOM_SERIES,   # eGAMEMODE_ONEPLAYERRACE
    2: RACE_OR_CUSTOM_SERIES,   # eGAMEMODE_ONEPLAYERGRANDPRIX
    3: 3,                       # eGAMEMODE_ONEPLAYERPURSUIT
    4: 3,                       # eGAMEMODE_ONEPLAYERCHAMPIONSHIPPURSUIT
    5: RACE_OR_CUSTOM_SERIES,   # eGAMEMODE_ONEPLAYERFACEOFF
    6: RACE_OR_CUSTOM_SERIES,   # eGAMEMODE_ONEPLAYERCHAMPIONSHIPFACEOFF
    7: 4,                       # eGAMEMODE_ONEPLAYERCRASH
    8: 2,                       # eGAMEMODE_ONEPLAYERTIMEATTACK
    9: 0,                       # eGAMEMODE_ONEPLAYERFREERUN
    10: RACE_OR_CUSTOM_SERIES,  # eGAMEMODE_TWOPLAYERSSRACE
    11: RACE_OR_CUSTOM_SERIES,  # eGAMEMODE_TWOPLAYERSSFACEOFF
    12: 3,                      # eGAMEMODE_TWOPLAYERSSPURSUIT
    13: 4,                      # eGAMEMODE_TURNBASEDGAME
    14: 4,                      # eGAMEMODE_TURNBASEDCRASH
    15: 5,                      # eGAMEMODE_DRIVINGLESSON
}

#: Modes the jump table does not index; they take its default arm.
MODE_TABLE_SIZE = 16
DEFAULT_UNIQUE_TYPE = 0


def unique_type_of_mode(mode):
    """The `EGameModeUniqueTypes` an `EGameMode` reads, or the split marker."""
    if mode is None:
        return None
    if mode >= MODE_TABLE_SIZE:
        return DEFAULT_UNIQUE_TYPE
    return MODE_CONSUMES.get(mode, DEFAULT_UNIQUE_TYPE)


def modes_consuming_layer(digit, mode_names=None):
    """Every `EGameMode` value that reads a gameplay layer digit.

    **This is the answer to "what else changes if I edit this?"** — an edit to
    a layer reaches every mode listed here, because they read one file. A mode
    whose branch is `RACE_OR_CUSTOM_SERIES` is reported for *both* layers it
    can take, since the SDK cannot see which the session picks and omitting it
    from either would understate the blast radius.
    """
    want = mode_of_layer(digit)
    if want is None:
        return []
    out = []
    for mode in range(max(MODE_CONSUMES) + 1 if MODE_CONSUMES else 0):
        got = unique_type_of_mode(mode)
        if got == want or (got == RACE_OR_CUSTOM_SERIES and want in (0, 1)):
            out.append(mode)
    if want == DEFAULT_UNIQUE_TYPE:
        out.append(">=%d (default arm)" % MODE_TABLE_SIZE)
    return out


#: **The camera dimension, measured, and it is NOT a jump table.**
#: `CReplayCameraData::Setup(EGameMode)` (`0x0023D6F0`, Aug 5 prototype) is a
#: comparison chain over the *same* mode global `0x00323540` that `CTrack::
#: Setup` reads, and — delay slots included — it can only ever produce
#: **0, 2 or 3**:
#:
#:     23d710  beq $v1, 15 → 23d740      mode 15            → 3
#:     23d71c  beq $v1, 14 → 23d738      mode 14            → 2
#:     23d720  li  $s1, 2                 (delay slot, always runs)
#:     23d728  beq $v1,  7 → 23d738      mode 7             → 2
#:     23d730  b            → 23d744     everything else
#:     23d734  move $s1, $zero            (delay slot, always runs) → 0
#:
#: `$s1` is then passed to the filename builder, so it *is* the `.bcd` layer.
#:
#: **`<track>_1.BCD` is shipped and this build never names it.** That is a
#: statement about the August 5 prototype and nothing else. An earlier reading
#: has a four-way mapping with modes 10–12 selecting layer 1; retail carries no
#: symbols, so which build that came from is unresolved and the two-player
#: row below is deliberately **not** asserted for retail.
CAMERA_LAYER_OF_MODE = {7: 2, 14: 2, 15: 3}
CAMERA_LAYER_DEFAULT = 0
CAMERA_LAYER_EVIDENCE = ("Burnout 2 (Prototype) (NTSC-U) (2002-08-05) (PS2) "
                         "SLUS_204.97 @ 0x0023D6F0")

#: **The modes this build's chain answers and another reading disputes.**
#: The Aug 5 chain is exhaustive — it returns 0 for everything that is not
#: 7, 14 or 15 — so *in that build* the two-player modes read layer 0 and
#: there is no ambiguity. What is unresolved is whether that is true of the
#: build a bundle actually comes from: an earlier reading has a four-way
#: mapping with 10–12 selecting layer 1, retail carries no symbols to check it
#: against, and `<track>_1.BCD` is shipped with real cameras in it (176 on
#: APTL) which the measured chain never names.
#:
#: **Listing these under layer 0 states the disputed reading as fact, and
#: leaving them out entirely makes layer 1 read as "no mode reads this".**
#: Both are worse than saying which modes are unsettled, so they are reported
#: as their own answer and belong to no layer's consumer set.
CAMERA_LAYER_UNRESOLVED = (10, 11, 12)
CAMERA_LAYER_UNRESOLVED_WHY = (
    "the measured build sends these to layer 0 and an earlier reading has "
    "them selecting layer 1; <track>_1.BCD ships with cameras in it and no build "
    "held here has the symbols to settle which reading is retail's")


def camera_layer_of_mode(mode):
    """The `.bcd` layer an `EGameMode` reads, in the measured build."""
    if mode is None:
        return None
    return CAMERA_LAYER_OF_MODE.get(mode, CAMERA_LAYER_DEFAULT)


def modes_using_camera_layer(digit, highest=MODE_TABLE_SIZE - 1):
    """Every `EGameMode` proven to read a `.bcd` layer.

    **The count sentinel is not a consumer.** `highest` defaulted to 21, which
    is `eGAMEMODE_NUM_GAMEMODES` — the terminator of a 22-member enum — so
    the report listed it beside real modes as though the engine could be in
    it. Same trap `EGameModeUniqueTypes`'s own sentinel already carries a
    comment about, one enum along.

    Modes in `CAMERA_LAYER_UNRESOLVED` appear in no layer's set; ask
    `modes_with_unresolved_camera_layer()` for them.
    """
    if digit is None:
        return []
    return [m for m in range(highest + 1)
            if m not in CAMERA_LAYER_UNRESOLVED
            and camera_layer_of_mode(m) == digit]


def modes_with_unresolved_camera_layer():
    """The modes no held build settles, and why — never silence."""
    return list(CAMERA_LAYER_UNRESOLVED)


#: The layer a track editor opens by default. `eGAMEMODE_NORMAL` is the race
#: track — the thing a person means by "the track" — and it is chosen because
#: the enum says it is mode 0, not because it is the lowest digit present.
DEFAULT_LAYER = 1


def layer_of_mode(mode):
    """The `.bgd` filename digit for an `EGameModeUniqueTypes` value."""
    return None if mode is None else mode + 1


def mode_of_layer(digit):
    """The `EGameModeUniqueTypes` value a filename digit encodes."""
    return None if digit is None else digit - 1


def describe(digit):
    """The `Layer` for a filename digit, or None if the engine names none.

    A digit outside the enum is **not** an error and must not be renamed into
    one: the ports and prototypes are free to carry files this build's enum
    does not cover, and reporting that honestly is the point.
    """
    return LAYERS.get(digit)


def label(digit):
    """A display name for a layer digit, never invented.

    An unknown digit renders as `layer 7`, which reads as "the SDK does not
    know" rather than as a gameplay mode nobody measured.
    """
    found = LAYERS.get(digit)
    return found.label if found else "layer %s" % digit


def enumerator(digit):
    found = LAYERS.get(digit)
    return found.enumerator if found else None


def verify(enumerations):
    """Check this table against an image's own DWARF. Returns a list of faults.

    **The point of holding the table at all is that retail builds carry no
    `.debug`.** When a build does carry it, the table must agree with it, and
    this is how a future build that changed the enum announces itself instead
    of being silently mis-labeled. An empty list means agreement; an image
    that does not declare the enum yields `[]` too, and `covers()` is how a
    caller tells those apart.
    """
    declared = enumerations.members("EGameModeUniqueTypes")
    if not declared:
        return []
    faults = []
    if tuple(declared) != UNIQUE_TYPES:
        faults.append(
            "EGameModeUniqueTypes differs from the recorded table: "
            "image declares %r" % (declared,))
    return faults

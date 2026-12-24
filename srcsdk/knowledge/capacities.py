"""
srcsdk.knowledge.capacities — the crash-zone capacity, derived not stored.

Every site here was measured, not assumed: the eight compiled immediates by
disassembling every crash-named function in the August 5 build, and the retail
addresses by **behavior** — masking each function's relocatable fields and
requiring a unique match, then verifying the instruction word at the relocated
offset is byte-identical.

Three of five loop sites relocated uniquely. The two that did not are recorded
with their August 5 address and no retail one, because a site the SDK cannot
place is a site it must not emit a patch for.

Layer 3.

Stdlib-only.
"""
from ..model import capacity as cap

AUG5 = "SLUS-20497 (2002-08-05)"
RETAIL = "SLUS-20497"


def _registered_zones(content):
    """The one derivation: how many crash zones the CONTENT declares.

    `content` is anything exposing `zones()` — the registration table read
    from a build, or an SDK project's zone list. The count is never stored;
    this function is the authority the executable should eventually consume.
    """
    return len(content.zones())


#: Every place a build restates the crash-zone count.
SITES = (
    # -- the enum. Declares the value and has NO runtime presence at all.
    cap.Site(AUG5, 0x00000000, "ECrashZone: eNUM_CRASH_ZONES = 15",
             cap.CACHE, owner="ECrashZone",
             evidence="Aug 5 .debug; no loop reads it at runtime",
             note="a cache with no reader -- the compiler consumed it in 2002 "
                  "and nothing has re-read it since"),

    # -- counted loops (CONSUMER) -------------------------------------------
    cap.Site(RETAIL, 0x002027B0, "sltiu $v1, $a3, 15", cap.CONSUMER,
             owner="CCrashForCashDataSave::SetAllLocked",
             evidence="relocated by behaviour from aug5 0x001F88C0; "
                      "retail word 2ce3000f matches",
             note="writes locked state across the medal array"),
    cap.Site(RETAIL, 0x002027F4, "slti $v1, $a2, 15", cap.PRESENTATION,
             owner="CCrashForCashDataSave::GetNumMedals",
             evidence="relocated by behaviour from aug5 0x001F8904, retail "
                      "word 28c3000f; role WITNESSED by Flight 4 -- lowering "
                      "it to 14 moved the profile total 21 -> 20 and moved "
                      "nothing else",
             witness=cap.OBSERVED,
             note="pure counting. Its only two callers are "
                  "CMenuGfxComponentProfileView::InitObjects and "
                  "CMemoryCard::GetSavedGameStats, and each sums this with "
                  "CDrivingLessonProgressionSave::GetNumMedals (bound 6)"),
    cap.Site(RETAIL, 0x00202824, "sltiu $v1, $a1, 15", cap.CONSUMER,
             owner="CCrashForCashDataSave::InitSave",
             evidence="relocated by behaviour from aug5 0x001F8934; "
                      "retail word 2ca3000f matches",
             note="initialises the medal array"),
    cap.Site(RETAIL, 0x00200648, "sltiu $v0, $s0, 15", cap.CONSUMER,
             owner="CMenuPageOnePlayerCrashZoneSelect::Enter",
             evidence="anchored 16-instruction window from aug5 0x001F6B48, "
                      "unique, word verified; the two menu sites are 124 "
                      "bytes apart in BOTH builds",
             note="builds the zone list AND writes the list length from the "
                  "loop counter (sw $s0, 12($s3)) -- so the menu is "
                  "count-driven, not group-driven"),
    cap.Site(RETAIL, 0x0020275C, "slti $v1, $t2, 15", cap.CONSUMER,
             owner="CCrashForCashData::Initialise",
             evidence="anchored 16-instruction window from aug5 0x001F8874, "
                      "unique, word verified; falls inside the "
                      "CCrashForCash* cluster 0x00202340-0x00202824"),

    # -- literals ------------------------------------------------------------
    cap.Site(RETAIL, 0x0011D4D8, "addiu $a1, $zero, 15", cap.CONSUMER,
             owner="COnePlayerCRASH::Update",
             evidence="anchored 8-instruction window from aug5 0x00123CAC, "
                      "unique, word verified"),
    cap.Site(RETAIL, 0x002005CC, "addiu $v1, $zero, 15", cap.CONSUMER,
             owner="CMenuPageOnePlayerCrashZoneSelect::Enter",
             evidence="anchored 16-instruction window from aug5 0x001F6ACC, "
                      "unique, word verified",
             note="loaded before the list loop; a capacity handed to the "
                  "carousel rather than the loop bound itself"),
    cap.Site(RETAIL, 0x00251A2C, "addiu $v1, $zero, 15", cap.CONSUMER,
             owner="CScore::HandleCrashReset",
             evidence="anchored 12-instruction window from aug5 0x0023F68C, "
                      "unique, word verified"),

    # -- where the registry LIVES. One instruction owns this. ---------------
    cap.Site(RETAIL, 0x00202348, "addiu $v0, $v0, 0x19D0", cap.CONSUMER,
             owner="CCrashForCashData::GetCrashZoneTrack",
             evidence="the ONLY site in retail forming 0x003019D0, of 677 lui "
                      "candidates; table is at $gp-387360, out of range. "
                      "WITNESSED by Flight 5 -- re-pointing it one entry "
                      "earlier moved in-game zones 3 and 6 onto different "
                      "junctions",
             witness=cap.OBSERVED,
             note="owns the table's LOCATION, not its size. Transferring it "
                  "unblocks every allocation site below"),

    # -- allocations (DERIVED) — these move FIRST or memory corrupts --------
    cap.Site(RETAIL, 0x003019D0, "kaeTrackData[15], stride 4", cap.DERIVED,
             owner="kaeTrackData",
             evidence="read live over Pine; four flights patched it. "
                      "SUPERSEDED at runtime by Flight 6 -- the engine ran "
                      "from an SDK-authored copy at 0x01FF0000 instead, so "
                      "this allocation holds the data only by default",
             witness=cap.OBSERVED,
             note="the extent still bounds the loops; the CONTENT no longer "
                  "has to live here"),
    cap.Site(RETAIL, 0x002B3FFC, "name pointer array[15], stride 4",
             cap.DERIVED, owner="crash zone name table",
             evidence="pointer array solved; runtime-confirmed "
                      "(zone 9 Freeway Fury, zone 10 Avalanche)",
             witness=cap.OBSERVED),
    cap.Site(AUG5, 0x00000000, "CCrashForCashDataSave sizeof = 60 = 15 x 4",
             cap.DERIVED, owner="CCrashForCashDataSave",
             evidence="Aug 5 .debug",
             note="the save record. Widening breaks memory-card interchange"),
    cap.Site(AUG5, 0x00000000, "maZoneEntries[15] @ +24, page sizeof 356",
             cap.DERIVED, owner="CMenuPageOnePlayerCrashZoneSelect",
             evidence="Aug 5 .debug; 324 - 24 = 300 = 15 x 20",
             note="stride derived from two offsets, not declared"),
)

CRASH_ZONES = cap.Capacity(
    "crash_zones",
    concept="registered crash zones",
    derivation=_registered_zones,
    sites=SITES,
    note="No AUTHORITY site exists. Thirteen sites restate the value and none "
         "reads another -- which is why the count is editable at all, and why "
         "no single edit changes it.")


def eliminations():
    """One `Elimination` per site, ordered so nothing corrupts memory.

    `DERIVED` last: widening a consumer before its allocation is the one change
    class that overruns rather than misbehaving.
    """
    out = []
    for s in CRASH_ZONES.ordering():
        if s.role == cap.DERIVED:
            repl, risk = ("generated array sized by CrashRegistry.count()",
                          "layout: a stale sizeof at any allocation site "
                          "corrupts the neighbouring object")
        elif s.role == cap.CACHE:
            repl, risk = ("generated enum, emitted from the registry",
                          "none -- it has no runtime reader")
        else:
            repl, risk = ("load CrashRegistry.count() instead of an immediate",
                          "overrun if the array has not moved first")
        out.append(cap.Elimination(
            s, repl,
            experiment=("flight 4" if s.address == 0x002027F4 else ""),
            risk=risk))
    return out


def flight_four(serial=RETAIL):
    """The next experiment: is this instruction authoritative or a consumer?

    **One assumption, and deliberately not the interesting one.** Lower
    `GetNumMedals`'s bound from 15 to **14** at retail `0x002027F4`.

    Lower, not higher: raising a bound before the arrays move reads past
    `meZoneMedal[15]`, which corrupts memory rather than misbehaving. Lowering
    stays inside every existing allocation and cannot overrun anything.

    `GetNumMedals` is pure counting — it feeds the group-unlock display and
    nothing that loads, allocates or renders — so the worst credible failure
    is a wrong number on a menu.
    """
    from ..core import provenance as prov
    from ..model import experiment as exp

    assumptions = [
        exp.Assumption(
            "site-is-a-consumer",
            "the immediate at retail 0x002027F4 is a loop bound with no other "
            "consumer, so changing it changes this loop and nothing else",
            prov.INF,
            "eight compiled sites were found and none reads another; the enum "
            "has no runtime presence"),
        exp.Assumption(
            "relocation-is-sound",
            "the retail site is the same instruction as Aug 5 0x001F8904",
            prov.SUP,
            "masked-pattern match was unique and the retail word 28c3000f is "
            "byte-identical to Aug 5's",
            rests_on=()),
        exp.Assumption(
            "counting-is-presentation",
            "GetNumMedals only feeds display and unlock arithmetic, so a wrong "
            "answer cannot corrupt state",
            prov.INF,
            "the function is 56 bytes and calls nothing",
            rests_on=("site-is-a-consumer",)),
    ]
    predictions = [
        exp.Prediction(
            "with all 15 zones medalled, the medal total displays 14",
            tests=("site-is-a-consumer", "relocation-is-sound"),
            outcome_if_absent=exp.FALSIFIES),
        exp.Prediction(
            "nothing else changes -- zones still load, medals still award, "
            "groups still unlock in the same order",
            tests=("counting-is-presentation",),
            outcome_if_absent=exp.REVEALS_GAP),
    ]
    notes = [
        "Four bytes on an unmodified disc. No asset change, no ISO rebuild.",
        "LOWER not higher: raising a bound before the arrays move overruns "
        "meZoneMedal[15].",
        "This tests ONE assumption. It says nothing about whether the engine "
        "can run sixteen zones, and must not be read as if it did.",
        "Nothing has been run.",
    ]
    return exp.Experiment(
        "flight 4: authority or consumer",
        "a compiled count is a consumer, not an authority -- so a capacity can "
        "be moved out of the executable one site at a time",
        assumptions, predictions, plan=None, notes=notes)


#: `GetNumMedals` has exactly two callers, and each calls BOTH siblings — the
#: crash one and `CDrivingLessonProgressionSave::GetNumMedals` (bound 6). So
#: every total either displays is `crash_golds + lesson_golds`.
GETNUMMEDALS_CALLERS = (
    "CMenuGfxComponentProfileView::InitObjects",
    "CMemoryCard::GetSavedGameStats",
)

FLIGHT_4_SOURCE = ("PCSX2, retail NTSC-U SLUS-20497, fresh profile, "
                   "2026-08-01; all 15 zones and all 6 lessons gold")


def flight_four_result():
    """Flight 4 as flown. Returns `(experiment, [(index, changes)])`.

    **The site is a CONSUMER, and its only effect is PRESENTATION.** With all
    15 zones and all 6 driving lessons gold, the profile view read **20**.
    That is `14 + 6`: the patched crash count plus the unpatched lesson count,
    summed by `CMenuGfxComponentProfileView::InitObjects`, which calls both
    `GetNumMedals` siblings. Unpatched the same screen reads 21.

    The per-zone display still showed **all 15 gold**, because it reads
    `meZoneMedal` directly rather than through `GetNumMedals`. That is the
    distinction the experiment was built to draw: one aggregate consumer moved,
    and nothing that reads the array moved with it.

    Navigating away and back did not recompute the total, so **no upstream
    authority exists** — the last of the five outcomes the design had to be
    able to tell apart.

    What this does **not** establish: that the engine can run any other number
    of zones. One site of thirteen has been shown to be a consumer.
    """
    from ..core import provenance as prov
    from ..model import experiment as exp

    e = flight_four()
    log = []

    log.append((0, e.record(0, exp.Observation(
        "the profile view read 20 gold medals where an unpatched build reads "
        "21 -- the crash contribution fell from 15 to 14",
        exp.CONFIRMS, prov.OBS,
        detail="20 = 14 crash + 6 driving lessons. Both callers of "
               "GetNumMedals call the crash and lesson siblings and sum them, "
               "so the total is the only place the patched count surfaces. "
               "The 21 baseline is derived from the call graph, not observed",
        source=FLIGHT_4_SOURCE))))

    log.append((1, e.record(1, exp.Observation(
        "the per-zone display still showed all 15 zones gold, and navigating "
        "away and back recomputed nothing",
        exp.CONFIRMS, prov.SUP,
        detail="the zone list reads meZoneMedal directly, not through "
               "GetNumMedals, so an aggregate consumer moved and nothing that "
               "reads the array moved with it. Persistence across navigation "
               "rules out an upstream authority. SUP not OBS: group unlock "
               "ORDER was not separately exercised",
        source=FLIGHT_4_SOURCE))))

    return e, log


def flight_five():
    """Is the registry's ADDRESS owned by the executable, or by an operand?

    The largest single ownership remaining, because all four allocation sites
    are blocked behind "can this data live somewhere else?".

    A shift inside the existing allocation rather than a true relocation: the
    spare `PT_LOAD` at `0x004EB400` is `_end`, and the image's zero runs are
    most likely zero-initialized globals. Same architectural question, and
    nothing can be corrupted.
    """
    from ..core import provenance as prov
    from ..model import experiment as exp

    assumptions = [
        exp.Assumption(
            "address-is-an-operand",
            "the registration table's location is owned by one instruction's "
            "immediate, so re-pointing it re-points the whole registry",
            prov.SUP,
            "exactly one of 677 lui candidates forms 0x003019D0, and the "
            "table is out of $gp range"),
        exp.Assumption(
            "one-reader-drives-loading",
            "no other code path supplies the track a crash zone loads",
            prov.INF,
            "three exhaustive searches found no junction-indexed table; the "
            "mode picks the camera layer and the menu picks the track",
            rests_on=("address-is-an-operand",)),
        exp.Assumption(
            "derivation-predicts-the-engine",
            "CrashRegistry.shifted() correctly derives which zones survive a "
            "re-point, because the segment is named by zone and the track "
            "comes from the slot",
            prov.INF,
            "the same rule resolves all 15 shipped zones"),
    ]
    predictions = [
        exp.Prediction(
            "in-game zone 3 loads a Coastal junction instead of the Airport "
            "one, and keeps the name Out of Control Tower",
            tests=("address-is-an-operand", "one-reader-drives-loading"),
            outcome_if_absent=exp.FALSIFIES),
        exp.Prediction(
            "zones 6 and 9 also load, and every other zone hangs",
            tests=("derivation-predicts-the-engine",),
            outcome_if_absent=exp.PARTIAL),
    ]
    return exp.Experiment(
        "flight 5: who owns the table's address",
        "the executable does not own where registration data lives -- the "
        "address is an operand the SDK can place",
        assumptions, predictions, plan=None,
        notes=["One instruction. No new memory, no save, no disc change.",
               "Select zone 3 only; the SDK derived which zones survive.",
               "Nothing has been run."])


FLIGHT_5_SOURCE = ("PCSX2, retail NTSC-U SLUS-20497, 2026-08-01; "
                   "zones 3 and 6 loaded, both verified in game")


def flight_five_result():
    """Flight 5 as flown. `(experiment, [(index, changes)])`.

    **Confirmed.** In-game zone 3 loaded the Coastal junction, and the player
    independently unlocked zone 6 and found it likewise on a different
    junction — a second, unprompted check of the SDK's derivation.

    What this settles, precisely: **the code path that supplies a crash zone's
    track reads it through the operand at `0x00202348`, and nothing else
    contributes.** A second reader elsewhere in the image is not excluded --
    only a second reader *on the loading path* is.
    """
    from ..core import provenance as prov
    from ..model import experiment as exp

    e = flight_five()
    log = []
    log.append((0, e.record(0, exp.Observation(
        "in-game zone 3 loaded the Coastal junction",
        exp.CONFIRMS, prov.OBS,
        detail="re-pointing one immediate moved the whole registry by an "
               "entry, so the table's location is an operand and the loading "
               "path has no second contributor",
        source=FLIGHT_5_SOURCE))))
    log.append((1, e.record(1, exp.Observation(
        "zone 6 also loaded a different junction, checked independently",
        exp.CONFIRMS, prov.OBS,
        detail="two of the three zones CrashRegistry.shifted() predicted "
               "would survive were verified, one of them unprompted. Zone 9 "
               "and the predicted hangs were not exercised",
        source=FLIGHT_5_SOURCE))))
    return e, log


def flight_six():
    """Will the engine consume a registry the SDK AUTHORED, at an address the
    SDK CHOSE?

    Flight 5 changed the low half of one operand and stayed inside the shipped
    array. This moves both halves to `0x01FF0000` and supplies fifteen words
    from `CrashRegistry.registration()` — fourteen stock, one probe.

    The destination was **measured, not reasoned about**. The in-image zero
    runs were tested first and disqualified: zero in the file, live float data
    at runtime.
    """
    from ..core import provenance as prov
    from ..model import experiment as exp

    assumptions = [
        exp.Assumption(
            "sdk-can-supply-the-registry",
            "the engine will read registration data the SDK produced, from "
            "memory the SDK chose, with no allocation of its own",
            prov.INF,
            "Flight 5 showed the address is an operand; nothing yet showed "
            "the engine will accept foreign bytes at a foreign address"),
        exp.Assumption(
            "destination-is-free",
            "0x01FF0000 is memory the game never touches",
            prov.SUP,
            "measured on the live emulator: zeros before and after a full "
            "crash-zone load, play and exit cycle"),
        exp.Assumption(
            "generator-is-correct",
            "CrashRegistry.registration() produces a table the engine can run, "
            "not merely one that compares equal",
            prov.SUP,
            "it reproduces the shipped kaeTrackData byte-for-byte",
            rests_on=("sdk-can-supply-the-registry",)),
    ]
    predictions = [
        exp.Prediction(
            "in-game zone 3 loads the Desert Short junction",
            tests=("sdk-can-supply-the-registry", "destination-is-free"),
            outcome_if_absent=exp.FALSIFIES),
        exp.Prediction(
            "the other fourteen zones behave exactly as stock",
            tests=("generator-is-correct",),
            outcome_if_absent=exp.FALSIFIES),
    ]
    return exp.Experiment(
        "flight 6: the SDK supplies the registry",
        "the executable owns neither where registration data lives nor what "
        "it contains",
        assumptions, predictions, plan=None,
        notes=["Both address halves plus fifteen SDK-generated words.",
               "Fourteen zones are controls: stock in our copy, so they must "
               "behave normally IF the engine is reading our table.",
               "Nothing has been run."])


FLIGHT_6_SOURCE = ("PCSX2, retail NTSC-U SLUS-20497, 2026-08-01; registry "
                   "supplied at 0x01FF0000, gate measured on the live machine")


def flight_six_result():
    """Flight 6 as flown. `(experiment, [(index, changes)])`.

    **Confirmed.** In-game zone 3 loaded the Desert Short junction — content
    cut from PS2 before release — and the other zones behaved as stock.

    The engine consumed **a table the SDK authored, from memory the SDK
    chose**. The fourteen unchanged zones are what make that conclusion safe:
    had the engine still been reading its own array, the probe would have shown
    the Airport junction; had it read our memory at the wrong stride, the
    controls would have moved.

    So the executable owns neither **where** registration data lives nor
    **what it contains**. Both belong to the SDK.
    """
    from ..core import provenance as prov
    from ..model import experiment as exp

    e = flight_six()
    log = []
    log.append((0, e.record(0, exp.Observation(
        "in-game zone 3 loaded the Desert Short junction from the SDK's table",
        exp.CONFIRMS, prov.OBS,
        detail="both address halves re-pointed to 0x01FF0000 and fifteen "
               "SDK-generated words placed there; the engine read them",
        source=FLIGHT_6_SOURCE))))
    log.append((1, e.record(1, exp.Observation(
        "the other zones loaded as expected",
        exp.CONFIRMS, prov.SUP,
        detail="the fourteen stock entries in the SDK's copy drove the engine "
               "correctly, which validates the generator at runtime rather "
               "than only by byte-comparison. SUP not OBS: the player checked "
               "several zones, not all fourteen individually",
        source=FLIGHT_6_SOURCE))))
    return e, log


def eliminated_sites():
    """Sites whose role has been settled by a runtime experiment.

    The Generalization Program's ledger. It moves only when something has run.
    """
    done = []
    for s in CRASH_ZONES.sites:
        if s.address == 0x002027F4 and s.build == RETAIL:
            done.append(s)
    return done

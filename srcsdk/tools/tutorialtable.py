"""
srcsdk.tools.tutorialtable — what the Tutorials tab offers, as data.

    from srcsdk.tools.tutorialtable import TUTORIALS, REFERENCE, filenames

**Ten walkthroughs, one reference vehicle and one project route — and every
one of them was inside a Tk frame.** `tools/tutorialpanel.py` imports
`tkinter` at module level, so *what tutorials exist* could only be asked by a
process that could open a window. Three consumers already asked it anyway:
`tools/rcbuild.py:269` uses `filenames()` to check that a release carries the
documents it advertises, `experiments/rc11_productaudit.py:313` reads
`TUTORIALS`, and the second shell's adapter reproduces the rows positionally
(`SRC-Explorer-Next/explorer_next/adapter/tasks_inspect.py:303-317`, measured
in `reconciliation/recon/lineB_commits_b1.md:694`). Register row RC-P1,
evidence `reconciliation/recon/package_portability.md` §3.2 and F-3.

The panel imports this and routes; nothing about the content moved with it.

Layer 3, and stdlib-only — no `tkinter`, no `os`, no reading of anything.
A shipping check may now ask which documents a release owes without a display
(`tests/test_tkfree.py`).
"""

__all__ = ["TUTORIALS", "REFERENCE", "TUTORIAL_PROJECT", "filenames"]


#: `(number, title, promise, filename)`.
#:
#: **`promise` is what you will HAVE, not what the document covers.** A
#: tutorial index whose rows are topics is a table of contents; the thing a
#: person is choosing between is outcomes.
TUTORIALS = (
    ("01", "Your first vehicle, start to finish",
     "A car of your own in the game, driveable, in about an hour.",
     "TUTORIAL_01_FIRST_VEHICLE.md"),
    ("02", "Create a vehicle from a car the game already has",
     "A second copy of a shipped car, in its own roster slot, that you can "
     "then change without touching the original.",
     "TUTORIAL_02_FROM_AN_EXISTING_CAR.md"),
    ("03", "Create a vehicle from nothing",
     "A car built from Blender primitives, owning every one of its own "
     "domains — no shipped car's data inside it.",
     "TUTORIAL_03_FROM_SCRATCH.md"),
    ("04", "Change a car the game already has",
     "A shipped car with your model, your paint, or your handling, keeping "
     "its own name and slot.",
     "TUTORIAL_04_EDIT_EXISTING.md"),
    ("05", "Materials, paint, and glass",
     "A car with your own texture, your own paint colors, and windows you "
     "can see through.",
     "TUTORIAL_05_MATERIALS_AND_PAINT.md"),
    ("06", "Wheels, body parts, and anchors",
     "Wheels that turn the right way, a bonnet that flies off, and "
     "headlights that light up where you put them.",
     "TUTORIAL_06_WHEELS_PARTS_ANCHORS.md"),
    ("07", "Handling",
     "A car that drives the way you meant, and a way to tell whether a "
     "number you changed did anything.",
     "TUTORIAL_07_HANDLING.md"),
    ("08", "Sound",
     "A car that sounds like something, and an honest account of what "
     "cannot yet be authored.",
     "TUTORIAL_08_SOUND.md"),
    ("09", "Build a mod and give it to somebody",
     "A `.bpatch` file that turns their copy of the game into yours.",
     "TUTORIAL_09_BUILD_AND_SHARE.md"),
    ("10", "When it goes wrong",
     "Every refusal this product can print, what it means, and what to do "
     "about it.",
     "TUTORIAL_10_WHEN_IT_GOES_WRONG.md"),
)

#: The example project, and what makes it worth opening.
#: **What this fixture proves, said as narrowly as it is true.** The blurb
#: used to end *"it is the answer to 'what is a correct SRC car supposed to
#: LOOK like?'"* — and it is not, and cannot be. It is 456 vertices of
#: primitives with two texture registers assigned across twenty-three
#: material roles, so it draws flat and its glass is on the opaque side of
#: retail's range. Both are what its project asks for. Describing it as a
#: visual answer sent the first person who booted it looking for a rendering
#: defect that was never there. The car that proves preservation — textures,
#: transparent glass, paint, LODs — is a RETAIL one taken through the same
#: pipeline, which is what *The tutorial's car, out of your own game* below
#: makes and what every walkthrough follows.
REFERENCE = (
    "SRC Reference Vehicle",
    "A complete Burnout 3 car generated from Blender primitives through "
    "these workflows and nothing else — no donor geometry, a collision hull "
    "built from its own body, every anchor authored rather than carried. It "
    "is the proof that SRC can make a whole car from nothing, and it is the "
    "fixture the test suite checks. It is deliberately plain and is NOT a "
    "visual example: for what a finished car looks like, make the tutorial's "
    "car out of your own game below.")

#: The tutorial's own car, made from the reader's own game.
#:
#: **This is the route tutorial 01 and 02 actually need, and until
#: 2026-08-31 the only way to walk it was
#: `python -m srcsdk.tools.tutorialproject`** — a developer command, from a
#: checkout, with a working directory that is not optional. A tutorial step
#: may not be a Python command, so the backend stayed and the button arrived.
TUTORIAL_PROJECT = (
    "The tutorial's car, out of your own game",
    "The walkthroughs follow one shipped car — the Custom Coupe. This "
    "reads it out of your own Burnout 3 disc or game folder and makes a "
    "project from it: the geometry, the textures, the paint, the sound, and "
    "the physics all come out of the copy you already own. SRC ships none "
    "of it, and your game is never written to.")


def filenames():
    """Every document `TUTORIALS` names. Used by the shipping check.

    A tutorial index that lists a document the release does not carry is the
    Help-menu defect (`_help_path`) one layer up, and it is worth a test of
    its own rather than a fixed list somewhere else.
    """
    return tuple(f for _n, _t, _p, f in TUTORIALS)

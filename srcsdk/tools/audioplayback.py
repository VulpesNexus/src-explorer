"""
srcsdk.tools.audioplayback — whether this machine can play a decoded wave,
and the sentence that says why not.

    from srcsdk.tools.audioplayback import playback_available, playback_limitation
    if not playback_available():
        say(playback_limitation())

**A capability declared inside a window is a capability only a window can
ask about.** Both names lived in `tools/audiopanel.py` (`:52` and `:56`),
which imports `tkinter` at `:36`. Their content has never had anything to do
with Tk — `winsound is not None and sys.platform.startswith("win")`, and a
sentence — but the Qt shell's asset page calls the second of them
(`srcexplorer/app/documents/assetpreview.py:414`), so **the Qt product loaded
Tcl/Tk the first time it drew a waveform**. Measured 2026-09-07 in a fresh
interpreter before this module existed: importing
`srcexplorer.adapter.tasks_preview` left `tkinter` out of `sys.modules`, and
calling `playback_available()` put both `tkinter` and `_tkinter` in. That is
RC-P1's whole payload back in the product by one call.

Register row **RC-P18** (Stage 9 verifier V9-8, lane 9-1 §5.3). The default
the register shipped is *place them*: one Tk-free owner beside
`tools.audiotable`, `tools.patchersentences`, `tools.openasset` and
`tools.tutorialtable`, imported by the panel rather than copied into it, so
there is exactly one answer to *can this machine play sound* and both shells
read it.

**Why the import is guarded and the platform is still asked.** `winsound` is
a Windows-only stdlib module, so `import winsound` raises on anything else —
and on a Windows build where it is present the platform check is what keeps
the two halves of the answer separate: a missing module and a system that is
not Windows are different reasons, and the sentence says which. The panel's
own docstring records why playback goes through a scratch file
(`winsound.PlaySound` refuses `SND_MEMORY | SND_ASYNC`); that is the player's
business and stays there. This module answers one question and holds no
state.

Layer 3, and stdlib-only: no tkinter, so a headless consumer — the Qt shell,
a certification run, a build server with no Tcl/Tk — can ask whether sound is
available without a window (`tests/test_tkfree.py`).
"""
import sys

__all__ = ["winsound", "playback_available", "playback_limitation"]

try:                                            # pragma: no cover - platform
    import winsound
except Exception:                               # pragma: no cover
    winsound = None


def playback_available():
    """Whether built-in playback works on this machine."""
    return winsound is not None and sys.platform.startswith("win")


def playback_limitation():
    """Why playback is unavailable, in a sentence, or "" when it works.

    A disabled button with no explanation is the thing this project treats as a
    defect, so the reason is a first-class value rather than a tooltip.
    """
    if playback_available():
        return ""
    if winsound is None:
        return ("Built-in playback needs Python's winsound module, which is "
                "only present on Windows. Export WAV works everywhere and the "
                "waveform is drawn from the SDK's own decode either way.")
    return ("Built-in playback uses the Windows sound API and this system is "
            "%s. Export WAV works everywhere." % sys.platform)

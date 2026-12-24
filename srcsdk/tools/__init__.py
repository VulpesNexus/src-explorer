"""srcsdk.tools — L5 apps and CLIs (SRC Explorer and friends).

**This layer is where a console exists**, so it is where the code page is
made safe. Every `python -m srcsdk.tools.<anything>` imports this module
before the tool's `main()` runs, so no tool has to remember and none of them
can forget.

The failure it prevents was measured on this machine, whose console
code page is **cp932**: a report containing `·`, `—` or `→` raises
`UnicodeEncodeError` *after* the work is done, so a tool that succeeded
prints a traceback. `core.console.configure()` is idempotent and is a no-op
on a stream that already encodes UTF-8, so a developer machine, a pipe under
`PYTHONIOENCODING=utf-8` and a test capturing output see no change.

Deliberately **not** done in `srcsdk/__init__.py`: a library must not
reconfigure its host's streams, and a caller importing a codec has no console
of its own to protect.
"""
from ..core import console as _console

_console.configure()

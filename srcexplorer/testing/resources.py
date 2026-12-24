"""EXPLORE surface. Free RAM, without the WMI calls that hang
(``platform.system()`` does).

    python -m srcexplorer.testing.resources

Used by the test harness to record what the machine was doing when a timing
was taken: a number measured on a machine with 400 MiB free is a different
number, and one that does not say so is not evidence.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def memory():
    m = MEMORYSTATUSEX()
    m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return {"total_gib": m.ullTotalPhys / 2**30,
            "free_gib": m.ullAvailPhys / 2**30,
            "load_pct": m.dwMemoryLoad}


if __name__ == "__main__":
    m = memory()
    print("RAM free %.2f GiB of %.1f GiB (load %d%%)"
          % (m["free_gib"], m["total_gib"], m["load_pct"]))
    if m["free_gib"] < 2.0:
        print("WARNING: under 2 GiB free -- do not start anything heavy")

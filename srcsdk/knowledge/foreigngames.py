"""Measured foreign-game paths for cheap Explorer tree marks.

Decoded from retier-2026-10-24.jsonl, anchored by the corpus registry's
primary-executable SHA-256 rather than a marketing title or folder name.
Measured population: 991 files and 78 all-foreign folders in 20 builds.
The 20 builds comprise three Burnout 1 GameCube builds, two Burnout 3 Xbox
demos, five Burnout 3 PS2 builds, the Legends PSP demo, seven Revenge Xbox 360
builds, and two Revenge PS2 builds. The generated JSON records the exact
build names, source hash, and measured file/folder counts. Whole-demo roots
also include the 22 census rows missed by generic ownership classification.
This is a listing hint, not a content identification or authoring claim.

A magazine's disc holds Burnout in a folder of its own, beside other games and
the disc's menu. `beside` names that folder for the 14 builds that came this
way, from `held_build_digests.json`, and everything outside it is foreign: until
2026-12-25 the tracks, cars, and movies of the other games wore Burnout's marks.
Only the caller knows whether the whole disc is open or a copy of that folder
alone, which has nothing outside it, so the caller asks `home` and passes it on.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _table() -> dict:
    path = Path(__file__).with_name("foreigngames.json")
    return json.loads(path.read_text(encoding="utf-8"))


def home(build_key: str) -> str:
    """The folder Burnout has on the disc it shares, or ``""``."""
    return _table()["beside"].get((build_key or "").lower(), {}).get("folder", "")


def is_foreign(build_key: str, rel_path: str, *, is_dir: bool = False,
               home: str = "") -> bool:
    """Whether the measured build's relative file or whole folder is foreign:
    by the census, or by lying outside ``home`` where that is given.

    Unknown builds fail closed; a table lookup never opens the listed file.
    """
    row = _table()["builds"].get((build_key or "").lower())
    if (row is None and not home) or not rel_path:
        return False
    path = rel_path.replace("\\", "/").strip("/").casefold()
    if not path or any(part in ("", ".", "..") for part in path.split("/")):
        return False
    if home and not (path + "/").startswith(home + "/") \
            and not (is_dir and home.startswith(path + "/")):
        return True
    if row is None:
        return False
    if any(path == root or path.startswith(root + "/")
           for root in row["dirs"]):
        return True
    return not is_dir and path in row["files"]

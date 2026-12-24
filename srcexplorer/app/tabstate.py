"""EXPLORE surface. Plain tab organization and pinned-session persistence,
independent of Qt.

Availability is current-session evidence. Loading saved tabs always starts
them waiting; missing sources never discard pinned tabs or pinned groups.
"""
from __future__ import annotations

from copy import deepcopy


class TabState:
    VERSION = 1
    FIELDS = ("title", "workspace", "kind", "locator", "source", "focus", "group")

    def __init__(self):
        self.tabs = {}
        self.order = []
        self.groups = {}

    @staticmethod
    def key(value):
        if isinstance(value, str):
            return (value,) if value else ()
        if isinstance(value, (tuple, list)) and value and all(isinstance(v, str) for v in value):
            return tuple(value)
        return ()

    @staticmethod
    def group_name(value):
        return str(value or "").strip()[:80]

    def upsert(self, key, **values):
        key = self.key(key)
        if not key:
            return None
        record = self.tabs.get(key)
        if record is None:
            record = {name: "" for name in self.FIELDS}
            record.update(key=key, pinned=False, available=True)
            self.tabs[key] = record
            self.order.append(key)
        for name in self.FIELDS:
            if name in values:
                record[name] = str(values[name] or "")
        for name in ("pinned", "available"):
            if name in values:
                record[name] = bool(values[name])
        if record["group"]:
            self.groups.setdefault(record["group"], {"pinned": False})
        return record

    def persistent(self, key):
        record = self.tabs.get(self.key(key))
        return bool(record and (record["pinned"] or
                    self.groups.get(record["group"], {}).get("pinned", False)))

    def reorder(self, keys):
        ordered = list(dict.fromkeys(self.key(key) for key in keys))
        self.order = [key for key in ordered if key in self.tabs]
        included = set(self.order)
        self.order.extend(key for key in self.tabs if key not in included)

    def pin(self, keys, on=True):
        for key in keys:
            record = self.tabs.get(self.key(key))
            if record is not None:
                record["pinned"] = bool(on)

    def assign_group(self, keys, name):
        name = self.group_name(name)
        if name:
            self.groups.setdefault(name, {"pinned": False})
        chosen = [self.key(key) for key in keys if self.key(key) in self.tabs]
        chosen_set = set(chosen)
        for key in chosen:
            self.tabs[key]["group"] = name
        if name and chosen:
            # A new group stays together; subsequent manual dragging retains
            # its chosen order without silently changing group membership.
            positions = {key: i for i, key in enumerate(self.order)}
            remaining = [key for key in self.order if key not in chosen_set]
            existing = [i for i, key in enumerate(remaining) if self.tabs[key]["group"] == name]
            target = (existing[-1] + 1) if existing else min(
                (positions[key] for key in chosen), default=len(remaining))
            self.order = remaining[:target] + chosen + remaining[target:]

    def pin_group(self, name, on=True):
        name = self.group_name(name)
        if name:
            self.groups.setdefault(name, {})["pinned"] = bool(on)

    def rename_group(self, old, new):
        new = self.group_name(new)
        if old not in self.groups or not new or (new != old and new in self.groups):
            return False
        self.groups[new] = self.groups.pop(old)
        for record in self.tabs.values():
            if record["group"] == old:
                record["group"] = new
        return True

    def remove(self, key, *, explicit=False):
        key = self.key(key)
        if key not in self.tabs:
            return
        if self.persistent(key) and not explicit:
            self.tabs[key]["available"] = False
            return
        self.tabs.pop(key)
        self.order = [candidate for candidate in self.order if candidate != key]

    def snapshot(self):
        kept = [key for key in self.order if self.persistent(key)]
        records = []
        for key in kept:
            record = deepcopy(self.tabs[key])
            record.pop("dirty", None)
            record["key"] = list(key)
            record["available"] = False
            records.append(record)
        return {"version": self.VERSION, "order": [list(key) for key in kept],
                "tabs": records, "groups": deepcopy(self.groups)}

    def restore(self, payload):
        if not isinstance(payload, dict) or payload.get("version") != self.VERSION:
            return False
        self.tabs, self.order, self.groups = {}, [], {}
        raw_groups = payload.get("groups", {})
        if isinstance(raw_groups, dict):
            for name, data in raw_groups.items():
                if isinstance(name, str) and self.group_name(name) and isinstance(data, dict):
                    self.groups[self.group_name(name)] = {"pinned": bool(data.get("pinned"))}
        raw_tabs = payload.get("tabs", [])
        for raw in raw_tabs if isinstance(raw_tabs, list) else []:
            if not isinstance(raw, dict):
                continue
            key = self.key(raw.get("key"))
            if not key:
                continue
            values = {name: raw.get(name, "") for name in self.FIELDS}
            values["group"] = self.group_name(values["group"])
            record = self.upsert(key, **values, pinned=bool(raw.get("pinned")), available=False)
            if not self.persistent(key):
                self.remove(record["key"], explicit=True)
        order = payload.get("order", [])
        self.reorder(order if isinstance(order, list) else [])
        return True

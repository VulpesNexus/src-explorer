"""
semantics.explorer.layers — the role filter, and what it withholds.

`EXPLORER_PRESENTATION_MODEL.md` §3.2 asks for "a role filter bar, not a
settings dialog": one row of toggles, **one per role present in this file**,
each showing its object count. Roles absent from a file do not appear — a
`.pss` never offers "LOD" — which is why this is built per scene rather than
from a fixed list.

Three things it must not do, and each has a reason recorded in the model:

**Never silently omit.** A hidden role is hidden, not absent: it has a toggle,
a count, and a stated reason. `withheld()` puts that in words, so the
difference between *there are no shadow objects* and *the shadow objects are
off* is always visible.

**Never duplicate an instanced group.** The wheel is one mesh drawn four times.
Counts here are counts of objects, and the placement multiplier is reported
beside them rather than folded in — §3.4.

**Never hide `unknown`.** It is `flagged`: shown, and marked. The single
worst thing a semantic viewer can do is quietly drop what it failed to
classify, because the result looks like a complete picture.

Stdlib-only.
"""
import collections

from . import roles as R

# Per-format defaults from EXPLORER_PRESENTATION_MODEL.md §4. Where a format
# is not listed the role defaults in `roles.DEFAULTS` apply unchanged.
FORMAT_NOTES = {
    "rcx": "body and wheels; detachable dimmed because those parts are on the "
           "car when it is intact. Shadow, collision and corona tags off",
    "rcf": "the front-end car: main objects only. It has no detachable, wheel "
           "or collision groups at all, which the panel states rather than "
           "showing empty rows",
    "pss": "instances, props, backdrops, water and chevrons; the sky is its "
           "own object",
    "psw": "the units and their meshes. A unit picker is the right primary "
           "control, and 'show the PVS set' the most informative toggle",
    "bgd": "no meshes at all -- trigger volumes are planes and spheres",
    "rwstream": "geometry, with the frame hierarchy as a tree",
    "texdict": "the dictionary's textures",
}


class LayerSet(object):
    """The role filter for one scene: state, counts and reasons."""

    def __init__(self, scene):
        self.scene = scene
        self.note = FORMAT_NOTES.get(scene.codec, "")
        self.counts = collections.Counter()
        self.placements = collections.Counter()
        self.meshes = collections.Counter()
        for node, _ in scene.walk():
            if node is scene.root:
                continue
            self.counts[node.role] += 1
            if node.mesh is not None:
                self.meshes[node.role] += 1
                self.placements[node.role] += max(1, node.placements)
        # Only roles this file actually contains get a switch.
        self.roles = [r for r in _ROLE_ORDER if self.counts.get(r)]
        self.state = {r: R.default_state(r) for r in self.roles}

    # ---- state -------------------------------------------------------------
    def rows(self):
        """[(role, state, count, meshes, placements, why)] in display order."""
        out = []
        for role in self.roles:
            out.append((role, self.state[role], self.counts[role],
                        self.meshes.get(role, 0),
                        self.placements.get(role, 0),
                        R.why_default(role)))
        return out

    def set(self, role, state):
        if role not in self.state:
            raise KeyError("this asset has no %r objects" % role)
        if state not in (R.SHOWN, R.DIMMED, R.HIDDEN, R.FLAGGED):
            raise ValueError("unknown presentation state %r" % state)
        self.state[role] = state
        return self

    def toggle(self, role):
        current = self.state.get(role)
        return self.set(role, R.HIDDEN if current in R.VISIBLE_STATES
                        else R.enabled_state(role))

    def show_all(self):
        for role in self.roles:
            if self.state[role] == R.HIDDEN:
                self.state[role] = R.SHOWN
        return self

    def solo(self, role):
        """Show exactly one role. 'Only shadows', 'only collision'."""
        for other in self.roles:
            self.state[other] = (R.enabled_state(other) if other == role
                                 else R.HIDDEN)
        return self

    def hide_all(self):
        for role in self.roles:
            self.state[role] = R.HIDDEN
        return self

    # ---- queries -----------------------------------------------------------
    def is_visible(self, node):
        """Visible if its own role is on and no ancestor's role is off."""
        cur = node
        while cur is not None and cur is not self.scene.root:
            if self.state.get(cur.role, R.HIDDEN) not in R.VISIBLE_STATES:
                return False
            cur = cur.parent
        return True

    def is_dimmed(self, node):
        return self.state.get(node.role) == R.DIMMED

    def visible_nodes(self):
        return [n for n, _ in self.scene.walk()
                if n is not self.scene.root and self.is_visible(n)]

    def visible_meshes(self):
        return [n for n in self.visible_nodes() if n.mesh is not None]

    def totals(self):
        """(vertices, triangles) actually on screen, counting each mesh once."""
        v = t = 0
        for node in self.visible_meshes():
            v += node.vertex_count
            t += node.triangle_count
        return v, t

    def scene_totals(self):
        return self.scene.totals()

    # ---- honesty -----------------------------------------------------------
    def withheld(self):
        """What is being held back, in words. Empty when nothing is."""
        parts = []
        for role, state, count, meshes, _placements, why in self.rows():
            if state == R.HIDDEN and count:
                parts.append("%d %s (%s)" % (count, role, why))
        return "withheld: " + "; ".join(parts) if parts else ""

    def absent_roles(self):
        """Roles this format could have and this file does not.

        The presentation model asks for this explicitly: a `.rcf` has no
        detachable, wheel or collision groups, and the panel should *say* so
        rather than showing empty rows.
        """
        return [r for r in _ROLE_ORDER if not self.counts.get(r)]

    def __repr__(self):
        on = [r for r in self.roles if self.state[r] in R.VISIBLE_STATES]
        return "LayerSet(%s: %s)" % (self.scene.codec, ", ".join(on) or "-")


# Display order: what the player sees first, then what supports it, then what
# nobody has classified — which goes last so it is never mistaken for content.
_ROLE_ORDER = (R.VISIBLE, R.ANIMATION, R.FADE, R.DETACHABLE, R.BROKEN, R.LOD, R.BACKDROP, R.UNUSED, R.SHADOW,
               R.EFFECTS, R.LIGHTING, R.COLLISION, R.PROXY, R.TRIGGER,
               R.VISIBILITY, R.LOGICAL, R.HELPER, R.UNKNOWN_ROLE)

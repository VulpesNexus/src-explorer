"""
semantics.explorer.sgraph — one scene hierarchy for every supported asset.

The question this module had to answer before anything else could be built:
**can a car, a track unit, a menu clump, a texture dictionary and a wave bank
share one hierarchy?** They can, and the reason is that the engine already
treats them the same way — every one of them is a container of render objects,
each render object owns geometry and draw state, and geometry references
materials which reference textures. That is `GsPS2RenderObject` on PS2 and the
same object model compiled by two other compilers elsewhere.

So there is no vehicle node type and no track node type. A wheel is a
`render_object` whose *role* is `wheel`, and the role came from a field the
executable declares (`RaceCarStreamStructure.mnNumWheels`), not from the fact
that the file happened to be a car.

What a node carries, and why each field is here rather than in the GUI:

  `evidence`     the graph entity ids and citations behind the classification.
                 A node that cannot say why it is what it is renders as UNKNOWN.
  `source_span`  the byte range it came from, so the hex view still works.
  `platform`     which build this node was read out of, for comparison.
  `unknowns`     the open questions attached to it, so remaining RE work is
                 visible in the place where it bites.

Stdlib-only.
"""
import collections

from . import roles as roles_mod

Citation = collections.namedtuple("Citation", "entity source locator note")


class SemanticNode(object):
    """One node of the semantic scene."""

    __slots__ = ("name", "type", "role", "parent", "children", "fields",
                 "evidence", "unknowns", "source_span", "platform",
                 "role_grade", "role_reason", "mesh", "obj", "editability",
                 "edit_reason", "diagnostics", "subsystem", "group", "gate",
                 "placements", "transform")

    def __init__(self, name, node_type=roles_mod.UNKNOWN_TYPE,
                 role=roles_mod.UNKNOWN_ROLE, role_grade="UNK",
                 role_reason="", fields=None, evidence=(), source_span=None,
                 platform="", mesh=None, obj=None, subsystem="", group="",
                 gate=""):
        roles_mod.validate_type(node_type)
        roles_mod.validate_role(role)
        self.name = name
        self.type = node_type
        self.role = role
        self.role_grade = role_grade
        self.role_reason = role_reason
        self.parent = None
        self.children = []
        self.fields = collections.OrderedDict(fields or ())
        self.evidence = list(evidence)
        self.unknowns = []
        self.source_span = source_span          # (offset, size) or None
        self.platform = platform
        self.mesh = mesh                        # srcsdk.model.mesh.Mesh or None
        self.obj = obj                          # the codec's own object
        self.editability = roles_mod.BLOCKED_CODEC
        self.edit_reason = ""
        self.diagnostics = []
        self.subsystem = subsystem
        # The engine's own name for the array this object was reached through
        # (OBJECT_GROUP_TAXONOMY.md 6). Role and group are separate axes: a
        # wheel object is `visible` in group `wheel object`.
        self.group = group
        # What decides whether the engine draws this at all, in the engine's
        # own terms — "skipped when the wheel is eWS_LOOSE".
        self.gate = gate
        self.placements = 0
        # A frame node's 4x3 transform, kept as numbers rather than as a
        # formatted string: the render filter rebuilds placements from these,
        # and a display-only copy would have made the viewport re-derive
        # something the projection already knew.
        self.transform = None

    # ---- structure ---------------------------------------------------------
    def add(self, child):
        child.parent = self
        self.children.append(child)
        return child

    def walk(self, depth=0):
        yield self, depth
        for c in self.children:
            for item in c.walk(depth + 1):
                yield item

    def descendants(self):
        for node, _ in self.walk():
            if node is not self:
                yield node

    def path(self):
        parts, cur = [], self
        while cur is not None:
            parts.append(cur.name)
            cur = cur.parent
        return "/".join(reversed(parts))

    def find(self, predicate):
        return [n for n, _ in self.walk() if predicate(n)]

    def of_role(self, role):
        return [n for n, _ in self.walk() if n.role == role]

    def of_type(self, node_type):
        return [n for n, _ in self.walk() if n.type == node_type]

    # ---- classification ----------------------------------------------------
    def classify(self, role, grade, reason, evidence=()):
        """Assign a role, with the evidence that justifies it.

        Refuses a role with no reason. An unexplained classification is
        indistinguishable from a guess once it is on screen, and the whole
        point of this layer is that the two never look alike.
        """
        roles_mod.validate_role(role)
        if role != roles_mod.UNKNOWN_ROLE and not reason:
            raise ValueError("%s: a role may not be assigned without a reason"
                             % self.name)
        self.role = role
        self.role_grade = grade
        self.role_reason = reason
        for c in evidence:
            if c not in self.evidence:
                self.evidence.append(c)
        return self

    def cite(self, citation):
        if citation not in self.evidence:
            self.evidence.append(citation)
        return self

    @property
    def state(self):
        """shown | dimmed | flagged | hidden, per the presentation model."""
        return roles_mod.default_state(self.role)

    @property
    def visible_by_default(self):
        return roles_mod.shown_by_default(self.role)

    @property
    def classified(self):
        return self.role != roles_mod.UNKNOWN_ROLE

    # ---- geometry ----------------------------------------------------------
    @property
    def vertex_count(self):
        return len(self.mesh.vertices) if self.mesh else 0

    @property
    def triangle_count(self):
        return len(self.mesh.triangles) if self.mesh else 0

    def totals(self):
        """(vertices, triangles) for this node and everything under it."""
        v = t = 0
        for node, _ in self.walk():
            v += node.vertex_count
            t += node.triangle_count
        return v, t

    def __repr__(self):
        return "SemanticNode(%s, %s/%s)" % (self.name, self.type, self.role)


class SemanticScene(object):
    """A whole asset, projected into the shared hierarchy."""

    def __init__(self, name, path="", codec="", platform="", fmt=""):
        self.root = SemanticNode(name, roles_mod.SCENE, roles_mod.VISIBLE,
                                 role_grade="OBS",
                                 role_reason="the asset itself")
        self.path = path
        self.codec = codec
        self.platform = platform
        self.format = fmt
        self.notes = []             # things the projection could not do
        self.report = None          # the codec's validation Report, if any

    # ---- access ------------------------------------------------------------
    def walk(self):
        return self.root.walk()

    def nodes(self):
        return [n for n, _ in self.root.walk()]

    def by_path(self, path):
        for n, _ in self.root.walk():
            if n.path() == path:
                return n
        return None

    def of_role(self, role):
        return self.root.of_role(role)

    def of_type(self, node_type):
        return self.root.of_type(node_type)

    def role_census(self):
        return collections.Counter(n.role for n, _ in self.root.walk())

    def type_census(self):
        return collections.Counter(n.type for n, _ in self.root.walk())

    def unclassified(self):
        return [n for n, _ in self.root.walk()
                if n.role == roles_mod.UNKNOWN_ROLE
                and n.type in (roles_mod.RENDER_OBJECT, roles_mod.GEOMETRY,
                               roles_mod.UNKNOWN_TYPE)]

    def coverage(self):
        """What share of the scene carries an evidence-backed role.

        Counted over every node but the root, not only over geometry: a
        texture, a trigger table and a wave record all have gameplay meaning,
        and a measure that ignored them would flatter a scene made mostly of
        things nobody has classified.
        """
        nodes = [n for n, _ in self.root.walk() if n is not self.root]
        if not nodes:
            return 1.0, 0, 0
        known = sum(1 for n in nodes if n.classified)
        return known / float(len(nodes)), known, len(nodes)

    def geometry_coverage(self):
        """The same measure restricted to things the engine draws."""
        drawable = [n for n, _ in self.root.walk()
                    if n.type in (roles_mod.RENDER_OBJECT, roles_mod.GEOMETRY)]
        if not drawable:
            return 1.0, 0, 0
        known = sum(1 for n in drawable if n.classified)
        return known / float(len(drawable)), known, len(drawable)

    def note(self, text):
        self.notes.append(text)

    def totals(self):
        return self.root.totals()

    def __repr__(self):
        v, t = self.totals()
        return "SemanticScene(%s, %d nodes, %d verts, %d tris)" % (
            self.root.name, len(self.nodes()), v, t)

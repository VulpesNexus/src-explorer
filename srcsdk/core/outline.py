"""
srcsdk.core.outline — the format-agnostic tree a tool can display.

This is the contract that keeps SRC Explorer from knowing anything about
file formats. A codec turns bytes into its own domain model; `outline()` then
projects that model into a uniform tree of OutlineNode, and the Explorer renders
*that*. Add a codec, implement `outline()`, and the GUI gains the format --
tree view, metadata pane, hex synchronization, evidence coloring — with no GUI
change at all.

Three things every node carries, and each one earns its place:

  * `offset` / `size`   the byte range in the source blob. This is what makes
                        the hex view synchronize with the parse: select a node,
                        see exactly which bytes it came from.
  * `grade`             how well we understand *this node*, on the project's
                        evidence scale. The Explorer colors by it, so verified
                        structure, inference, and raw bytes are visually
                        distinct rather than silently equivalent.
  * `fields`            ordered decoded metadata. Unknown values belong here too,
                        labeled as unknown — surfacing an undecoded word is
                        more useful than hiding it.

Stdlib-only.
"""
import collections

from . import provenance

# Node kinds the Explorer knows how to decorate. Unknown kinds render plainly,
# which is the graceful-degradation default rather than an error.
CONTAINER = "container"
LEAF = "leaf"
DIR = "dir"
FILE = "file"
MESH = "mesh"
TEXTURE = "texture"
AUDIO = "audio"
RAW = "raw"


class OutlineNode(object):
    """One row in the Explorer's tree; a projection of a codec's model."""

    __slots__ = ("label", "kind", "offset", "size", "grade", "detail",
                 "fields", "children", "claim", "obj")

    def __init__(self, label, kind=LEAF, offset=None, size=None,
                 grade=provenance.OBS, detail="", fields=None, children=None,
                 claim="", obj=None):
        self.label = label
        self.kind = kind
        self.offset = offset            # absolute byte offset in the blob
        self.size = size                # byte length, header included
        self.grade = grade              # OBS | SUP | INF | SPEC | UNK
        self.detail = detail            # short right-hand column text
        self.fields = collections.OrderedDict(fields or ())
        self.children = list(children or ())
        self.claim = claim              # provenance claim id backing this node
        self.obj = obj                  # the underlying model object, if any

    def add(self, node):
        self.children.append(node)
        return node

    def walk(self, depth=0):
        yield self, depth
        for c in self.children:
            for item in c.walk(depth + 1):
                yield item

    def count(self):
        return sum(1 for _ in self.walk())

    @property
    def end(self):
        if self.offset is None or self.size is None:
            return None
        return self.offset + self.size

    def find_at(self, offset):
        """Deepest node whose byte range contains `offset`. Powers the reverse
        direction of hex synchronization: click a byte, select its structure."""
        hit = None
        for node, _ in self.walk():
            if node.offset is None or node.size is None:
                continue
            if node.offset <= offset < node.offset + node.size:
                if hit is None or node.size <= hit.size:
                    hit = node
        return hit

    def to_dict(self):
        """JSON-ready. This is the Explorer's 'export parsed structure' and the
        SDK's debugging lingua franca — identical shape for every format."""
        d = collections.OrderedDict()
        d["label"] = self.label
        d["kind"] = self.kind
        if self.offset is not None:
            d["offset"] = self.offset
        if self.size is not None:
            d["size"] = self.size
        d["grade"] = self.grade
        if self.detail:
            d["detail"] = self.detail
        if self.claim:
            d["claim"] = self.claim
        if self.fields:
            d["fields"] = collections.OrderedDict(
                (k, _jsonable(v)) for k, v in self.fields.items())
        if self.children:
            d["children"] = [c.to_dict() for c in self.children]
        return d

    def __repr__(self):
        return "OutlineNode(%s, %s, %d children)" % (
            self.label, self.kind, len(self.children))

    def tree(self, max_depth=99, max_nodes=500):
        lines = []
        for node, depth in self.walk():
            if depth > max_depth:
                continue
            if len(lines) >= max_nodes:
                lines.append("  ... truncated")
                break
            rng = ("@%-8d" % node.offset) if node.offset is not None else " " * 9
            lines.append("%s%-4s %s%-28s %s"
                         % ("  " * depth, node.grade, rng,
                            node.label, node.detail))
        return "\n".join(lines)


def _jsonable(v):
    """Bytes are summarized, never dumped — a 46 MB leaf must not blow up an
    export. Everything else passes through."""
    if isinstance(v, (bytes, bytearray)):
        return {"bytes": len(v), "head": v[:16].hex()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return collections.OrderedDict((k, _jsonable(x)) for k, x in v.items())
    return v

"""srcsdk.knowledge.materialstates — one exported material per way a picture is
drawn.

A track's material is a picture and a render state, and one picture serves
several: Burnout 2's Airport draws `APT_ReflectLONG` half transparent on one
pane and solid on another. A bundle names a material after its picture, so two
states of one picture used to share a name and one of them won. Here the state
most of its triangles use keeps the plain name and every other one is named for
what differs.

What a glTF material cannot say travels beside it (`material_blend` in the
manifest): that the texture's alpha is not read, that a glow adds to what is
behind it, and which materials the game draws from one side only.
"""
import collections

#: How far past its picture a coordinate may reach and still mean its edge.
EDGE = 0.01


def hold_edges(scene):
    """Stop a cut-out at the edges of its picture where nothing repeats it.

    A tree or a sign is a card that shows part of one picture. The game's
    records say *repeat* for every picture, and there it costs nothing: at the
    edge its filter reaches a few thousandths of a texel into the far side.
    A viewer that shrinks the picture for distance reaches a whole texel of a
    small copy, and a hair-thin line of the opposite edge stood along each
    card: the bark at the foot of `CTY_trunk` above the crown (Burnout 2
    `CSTL`). A picture some mesh repeats along either axis is left alone.
    """
    span, cut = {}, set()
    alpha = getattr(scene, "material_alpha", None) or {}
    for mesh in scene.meshes:
        if len(mesh.materials) != 1 or not mesh.uvs or not mesh.uvs[0]:
            continue
        name, state = mesh.materials[0], mesh.draw_state
        said = (state.declared_alpha() if state is not None and state.equation
                else alpha.get(name))
        if said and said[0] != "OPAQUE":
            cut.add(name)
        us, vs = zip(*mesh.uvs[0])
        low, high = span.get(name, (0.0, 1.0))
        span[name] = min(low, min(us), min(vs)), max(high, max(us), max(vs))
    wrap = dict(getattr(scene, "material_wrap", None) or {})
    for name in cut:
        if name not in wrap and name in span \
                and span[name][0] >= -EDGE and span[name][1] <= 1.0 + EDGE:
            wrap[name] = ("clamp", "clamp")
    scene.material_wrap = wrap


#: How much of a picture may lie between empty and solid while its alpha is
#: still a shape, not a gradation.
SHAPE = 0.1


def shapes(images, declared):
    """The cut-outs whose alpha is a plain shape, sorted.

    The consoles test nearly every one of them against zero, which is right
    for the picture at full size. Blender tests the picture it has shrunk for
    distance, and there a little of each strand is in every texel: a chain-link
    fence stood as a gray wall from thirty meters. A shape may be drawn by how
    much of it a texel holds instead (`blender.scenebuild._apply_alpha`).
    """
    return sorted(name for name, (mode, _cutoff) in declared.items()
                  if mode == "MASK"
                  and is_shape(getattr(images.get(name), "rgba", None)))


_ENDS = bytes(range(13)) + bytes(range(243, 256))


def is_shape(rgba):
    """Whether a picture's alpha is on or off almost everywhere."""
    alpha = bytes(rgba[3::4]) if rgba else b""
    return bool(alpha) and len(alpha.translate(None, _ENDS)) <= SHAPE * len(alpha)


def is_solid(rgba):
    """No texel of this picture lets anything through."""
    return bool(rgba) and min(bytes(rgba[3::4])) >= 250


def settle(images, declared):
    """Call a blended picture solid where it has no texel to see through.

    Burnout 1's GameCube worlds draw some rock among the glass. Blended with
    nothing it is the same picture, but a viewer writes no depth for what
    blends, and whatever lies behind that rock showed through it.
    """
    for name, (mode, _cutoff) in list(declared.items()):
        if mode == "BLEND" and is_solid(getattr(images.get(name), "rgba", None)):
            declared[name] = ("OPAQUE", None)


def _key(state):
    return (state.declared_alpha(), state.equation, state.opacity,
            state.reads_texture_alpha, bool(state.cull_backfaces))


def _suffix(state, first):
    if _key(state)[:-1] == first[:-1]:
        return " one side" if state.cull_backfaces else " both sides"
    if state.equation == "add":
        return " glow"
    if state.equation == "subtract":
        return " shade"
    if state.opacity is not None:
        return " %d%%" % round(state.opacity * 100)
    mode = state.declared_alpha()[0]
    return {"OPAQUE": " solid", "MASK": " cut out"}.get(mode, " blended")


def label_draws(draws):
    """One name per `(picture, draw state, weight)` in `draws`.

    The state most of a picture's weight uses keeps the picture's own name.
    The answer depends on the draws alone and not on their order, so a viewer
    that asks about the same draws names them the same
    (`srcexplorer.testing.trackparity`).
    """
    weight = collections.OrderedDict()
    states, keys = {}, []
    for name, state, amount in draws:
        key = None
        if state is not None and state.equation:
            key = _key(state)
            weight.setdefault(name, collections.Counter())[key] += amount
            states[name, key] = state
        keys.append((name, key))
    label, taken = {}, set(weight)
    for name, uses in weight.items():
        first = min(uses, key=lambda key: (-uses[key], repr(key)))
        for key in sorted(uses, key=repr):
            text = name if key == first else name + _suffix(states[name, key], first)
            while key != first and text in taken:
                text += "'"
            taken.add(text)
            label[name, key] = text
    return [label.get(row, row[0]) for row in keys]


def split(scene, images, declared):
    """Name every state in `scene`; returns `{material: what glTF cannot say}`.

    `images` and `declared` gain the new names; a material whose meshes state
    nothing is left as it is.
    """
    copies = collections.Counter(index for index, _t, _l in scene.placements())
    meshes, draws = [], []
    for index, mesh in enumerate(scene.meshes):
        if len(mesh.materials) == 1:
            meshes.append(mesh)
            draws.append((mesh.materials[0], mesh.draw_state,
                          len(mesh.triangles) * copies[index]))
    names = label_draws(draws)
    blend = collections.OrderedDict()
    for mesh, text in zip(meshes, names):
        name, state = mesh.materials[0], mesh.draw_state
        if state is None or not state.equation:
            continue
        if text != name:
            mesh.materials = [text]
            if name in images:
                images.setdefault(text, images[name])
            wrap = getattr(scene, "material_wrap", None) or {}
            if name in wrap:
                wrap[text] = wrap[name]
        declared[text] = state.declared_alpha()
        blend[text] = {
            "picture": name, "equation": state.equation,
            "opacity": 1.0 if state.opacity is None else round(state.opacity, 4),
            # A tested pane still needs the alpha its shape is cut from.
            "reads_texture_alpha": bool(state.reads_texture_alpha
                                        or declared[text][1] is not None),
            "one_sided": bool(state.cull_backfaces)}
        cutoff = declared[text][1]
        if declared[text][0] == "BLEND" and cutoff is not None \
                and not state.reads_texture_alpha:
            # The alpha says which texels are drawn; the constant says how
            # solid all of those are. Read as an amount, soft texels faded.
            blend[text]["cutoff"] = round(cutoff, 6)
            blend[text]["shape"] = is_shape(getattr(images.get(name), "rgba", None))
        if state.reflects:
            blend[text]["reflects"] = state.reflects
    return blend

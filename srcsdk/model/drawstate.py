"""Decoded per-draw state, independent of the texture a draw samples.

A texture may be shared by materials with different native blend, lighting,
and pass state. Unknown values remain None. No file reads or renderer defaults.
"""
from dataclasses import dataclass, replace

from . import b2reflection

@dataclass(frozen=True)
class VehicleMeshMaterial:
    '''Raw PS2 CB4VehicleMesh controls read by native RenderMesh.

    These are static record fields. Runtime suppression, reflectivity, object
    factor and pass override remain explicit inputs, independent of opacity.
    '''
    roles: int
    alpha_selectors: int
    texture_index: int
    current_opacity: int

    def __post_init__(self):
        for name,limit in (('roles',65535),('alpha_selectors',255),
                           ('texture_index',255),('current_opacity',255)):
            value=getattr(self,name)
            if type(value) is not int or not 0<=value<=limit:
                raise ValueError(name+' exceeds its native unsigned field')


@dataclass(frozen=True)
class DrawState:
    material_index: int = -1
    source: str = ""
    shader: str = ""
    render_pass: int | None = None
    cull_backfaces: bool | None = None
    specularity: float | None = None
    glossiness: float | None = None
    alpha1: int | None = None
    test1: int | None = None
    mask_alpha_write: bool | None = None
    mask_z_write: bool | None = None
    evidence: str = ""
    texture_alpha_transfer: str | None = None
    vehicle_material: VehicleMeshMaterial | None = None
    #: The alpha every vertex of this draw carries, of 128, where it changes
    #: what the alpha test keeps (`gen2track.Material.vertex_alpha`).
    vertex_alpha: int | None = None
    #: How the surface meets what is behind it, stated for every platform
    #: alike: `gsstate.blend_rule`'s word, "" where the file does not say.
    equation: str = ""
    #: The constant the blend multiplies the whole surface by, 0..1, or None
    #: where the material states none.
    opacity: float | None = None
    #: False where the blend reads that constant and not the texture's alpha.
    reads_texture_alpha: bool = True
    #: The smallest texture alpha drawn, 0..1, on a platform whose test is not
    #: a GS word (`test1` states it there); None for no test.
    alpha_cutoff: float | None = None
    #: The console whose rule lays a sky picture out over this surface from the
    #: eye (`b2reflection.texture_coordinate`), or "".
    reflects: str = ""

    def declared_alpha(self):
        """`(alphaMode, cutoff)` in glTF's words, or None where nothing is
        stated. A cutoff beside `"BLEND"` is a surface both cut out and
        see-through. It is on the scale of the decoded picture, which holds
        twice a PlayStation 2 texel's alpha, up to 255."""
        if self.alpha1 is not None and self.test1 is not None:
            from . import gsstate
            mode = gsstate.transparency(self.alpha1, self.test1)
            if gsstate.alpha_cutoff(self.test1) is None:
                return mode, None
            _on, compare, reference = gsstate.alpha_test(self.test1)
            least = reference + (0 if compare == "GEQUAL" else 1)
            # The GS tests the texel's alpha times the vertex's, over 128.
            if self.vertex_alpha:
                least = -(-least * 128 // self.vertex_alpha)
            if self.texture_alpha_transfer == "ps2_double_clamp":
                # Past 128 no texel passes; 256 says so on a scale of 255.
                least = min(255, 2 * least) if least <= 128 else 256
            return mode, least / 255.0
        if not self.equation:
            return None
        if self.equation == "replace":
            return ("OPAQUE" if self.alpha_cutoff is None else "MASK",
                    self.alpha_cutoff)
        return "BLEND", self.alpha_cutoff

    @property
    def identity(self):
        return (self.source, self.material_index) if self.source and self.material_index >= 0 else None


def _blend(alpha1):
    """The three neutral blend fields of one GS `ALPHA_1` word."""
    from . import gsstate
    equation, opacity = gsstate.blend_rule(alpha1)
    return dict(equation=equation, opacity=opacity,
                reads_texture_alpha=opacity is None)


#: The pipelines of Burnout 2 whose microprogram computes the vertex alpha, and
#: the least it writes (`worn_by`).
SPECULAR_PIPELINES = ("PRELIT_SPECULAR", "PRELIT_SPECULAR_BFC")
SPECULAR_LEAST_ALPHA = 4


def worn_by(state, mesh):
    """`state` with the alpha the vertices of `mesh` carry, where its test
    reads it: Burnout 2 on PlayStation 2.

    The GS tests `At * Af >> 7`. *Decoded*: a cut-out or a pane that states
    `> 0` has `Af` 4 on every vertex, as in Burnout 3
    (`gen2track.Material.alpha_cutoff`), so it keeps a texel from 32 of 128 up.
    Surfaces with no test have 0. *Observed*
    in the running game: an authored chevron with `Af` 0 was not drawn, and with
    4, the only change, it was. Without this a tree whose clear part is stored
    as alpha 1 and not 0 stood in a black box (`FWY_ShrtBck`).

    Surfaces of the specular pipelines store 128, and `Af` is not that: their
    microprogram writes the strength of the highlight over it, and at least 4,
    which `CStaticWorld::SetCurrentMaterial` hands it for them (0x24122C in
    the prototype of 2002-08-05, 0x2535BC in retail NTSC-U).
    """
    from . import gsstate
    if state is None or state.test1 is None or not mesh.colors \
            or gsstate.alpha_cutoff(state.test1) is None:
        return state
    if state.shader in SPECULAR_PIPELINES:
        return replace(state, vertex_alpha=SPECULAR_LEAST_ALPHA)
    worn = {c[3] for c in mesh.colors if len(c) > 3}
    return replace(state, vertex_alpha=worn.pop()) if len(worn) == 1 else state


def from_pss(material, source=""):
    """Preserve a decoded PSS material; GS words are PS2-only."""
    from ..codecs.pss import DRAW_BLOCK_REFLECTIVE, draw_semantics
    ps2 = material.platform == "ps2"
    # A GameCube mesh of this kind carries coordinates of its own.
    reflects = (material.platform if material.platform in ("ps2", "xbox")
                and material.properties & DRAW_BLOCK_REFLECTIVE else "")
    flags = draw_semantics(material.properties)
    if material.platform == "xbox":
        from . import xboxmaterial
        opacity = xboxmaterial.opacity(material.properties, material.xbox_alpha)
        mode = material.transparency()
        return DrawState(
            reflects=reflects,
            equation={"BLEND": "over", None: ""}.get(mode, "replace"),
            opacity=None if opacity is None else opacity / xboxmaterial.ALPHA_UNITY,
            reads_texture_alpha=xboxmaterial.reads_texture_alpha(
                material.properties, material.xbox_alpha),
            alpha_cutoff=material.alpha_cutoff(),
            material_index=material.index, source=source,
            shader=material.pipeline_name(),
            cull_backfaces=xboxmaterial.culls_back_faces(material.properties),
            specularity=material.specularity, glossiness=material.glossiness,
            mask_z_write=not xboxmaterial.writes_depth(material.properties),
            evidence="PSS material record; platform=xbox; state chain "
                     "model.xboxmaterial")
    if ps2:
        rule = _blend(material.alpha1)
    else:
        from ..codecs import gcstatic
        opacity = gcstatic.constant_alpha(material.test1) / 255.0
        mode = material.transparency()
        rule = dict(equation={"BLEND": "over", None: ""}.get(mode, "replace"),
                    opacity=opacity if mode == "BLEND" and opacity < 1.0 else None,
                    reads_texture_alpha=gcstatic.reads_texture_alpha(
                        material.properties),
                    alpha_cutoff=material.alpha_cutoff())
    return DrawState(
        **rule,
        reflects=reflects,
        material_index=material.index, source=source,
        shader=material.pipeline_name(),
        # The bit is in `mxProperties`, which both files share, and GameCube
        # strips face the way PS2's do (`tests.test_gxworld`).
        cull_backfaces=(not material.double_sided())
            if material.platform in ("ps2", "gc")
            and material.pipeline() in (0,1,2,3,5,6) else None,
        specularity=material.specularity, glossiness=material.glossiness,
        alpha1=material.alpha1 if ps2 else None,
        test1=material.test1 if ps2 else None,
        mask_alpha_write=flags["mask_alpha_write"] if ps2 else None,
        # The same two bits, tested by the GameCube setter too
        # (`codecs.gcstatic`); what it does with 0x800 was not seen there.
        mask_z_write=(flags["mask_z_write"]
                      if material.platform in ("ps2", "gc") else None),
        evidence="PSS material record; platform=" + material.platform,
        texture_alpha_transfer="ps2_double_clamp" if ps2 else None)


def _gen2_blend(material, alpha1):
    """`_blend`, with the opacity a texture's alpha is multiplied by as well.

    PS2 puts that constant on every vertex, and `At * Af >> 7` is the source
    alpha its blend reads (`gen2track.Material.vertex_alpha`); the others keep
    it in the material. `_blend` alone sees it only where the equation reads
    the constant and no texture alpha.
    """
    rule = _blend(alpha1)
    stated = getattr(material, "opacity", None)
    if rule["opacity"] is None and stated is not None:
        rule["opacity"] = stated / 128.0
    return rule


def from_gen2(material, source="", *, ps2=False):
    """Preserve CB4TrackMaterial state with an explicit payload platform vote.

    Similar record offsets on another platform are not GS declarations. An
    Xbox, Xbox 360, or PSP record states the same facts in its own fields
    (`gen2staticnative.material_state`), and its GS words are the equivalent
    ones, marked as such in `evidence`.
    """
    native = getattr(material, "native", None)
    if native is not None and not ps2:
        return DrawState(
            **_gen2_blend(material, native.alpha1),
            material_index=material.index, source=source,
            shader=material.shader_name,
            specularity=material.specularity, glossiness=material.glossiness,
            alpha1=native.alpha1, test1=native.test1,
            mask_z_write=native.mask_z_write,
            evidence="CB4TrackMaterial; native blend, alpha-test, and depth "
                     "bits given as the GS words they amount to",
            reflects={"xbox": b2reflection.XBOX_LATER, "x360": b2reflection.X360}.get(
                native.platform, "") if material.shader_name == "eTS_Reflective" else "")
    return DrawState(
        **(_gen2_blend(material, material.alpha_abcd
                       | (material.alpha_fix << 32)) if ps2 else {}),
        material_index=material.index, source=source,
        shader=material.shader_name,
        specularity=material.specularity, glossiness=material.glossiness,
        alpha1=(material.alpha_abcd | (material.alpha_fix << 32)) if ps2 else None,
        test1=material.test1 if ps2 else None,
        # SetMaterial (Revenge prototype 0x142784..1427B8) shifts the
        # alpha mask into FRAME.FBMSK and the depth mask into ZBUF.ZMSK.
        mask_alpha_write=bool(material.properties & 0x18) if ps2 else None,
        mask_z_write=bool(material.properties & 0x400) if ps2 else None,
        evidence="CB4TrackMaterial; " + ("PS2 DMA payload" if ps2 else "native GS state unclaimed"),
        texture_alpha_transfer="ps2_double_clamp" if ps2 else None,
        vertex_alpha=getattr(material, "vertex_alpha", None) if ps2 else None,
        reflects=b2reflection.PS2 if ps2 and material.shader_name == "eTS_Reflective" else "")


def from_vehicle_mesh(mesh, source=''):
    '''Retain the PS2 vehicle descriptor; infer no dynamic GS words.

    Caller must own the PS2-DMA platform vote. RenderMesh433E64..433E84
    reads flags+8, texture+11, current opacity+13 and alpha selectors+10.
    Source opacity+12 and shininess+14 are not substituted for those fields.
    '''
    return DrawState(material_index=mesh.offset,source=source,shader='vehicle',
        vehicle_material=VehicleMeshMaterial(mesh.flags,mesh.alpha,
            mesh.texture_index,mesh.current_opacity),
        evidence='PS2 CB4VehicleMesh raw descriptor; dynamic cache/pass state explicit')

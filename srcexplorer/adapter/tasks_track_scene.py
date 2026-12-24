"""EXPLORE surface. Qt-free, original-safe track component/composite scene
service.

The GUI checkbox and folder operation call this same service. Joins remain
the SDK's existing material/resident/environment readers, never a new decoder.
"""
from __future__ import annotations
import math
import os
import re
from dataclasses import dataclass
from types import SimpleNamespace
from . import bootstrap,tasks_scene
bootstrap.import_sdk()
from srcsdk.core import diagnostics,dstracklayout,openable,trackasset,xboxtracklayout,content as content_mod
from srcsdk.tools.openasset import OpenAsset
from srcsdk.knowledge import materialstates,resolve,startline


@dataclass(frozen=True)
class TrackSceneOffer:
    supported: bool
    world: str = ''
    components: tuple[str,...] = ()
    reason: str = ''


@dataclass(frozen=True)
class TrackSceneResult:
    data: tasks_scene.SceneData
    materials: tuple
    rasters: dict
    components: tuple[str,...]
    notes: tuple[str,...] = ()
    scene: object = None  # the composed SDK Scene the data was flattened from


def is_primary_world(name: str) -> bool:
    """Is a file of this name the world a track is opened from?

    The one-player world where a track has several (``.psw`` beside ``.p2w``
    and ``.p1w``); ``.xbw`` is Burnout 1's on Xbox. By name only: the worker
    validates the bytes.
    """
    lower = str(name).casefold()
    return lower == 'streamed.dat' or dstracklayout.is_world(lower) or \
        os.path.splitext(lower)[1] in ('.psw', '.xbw')


#: The role of those points (``semantics.explorer.roles``).
LOGICAL='logical'


def is_race_data(path: str) -> bool:
    """Is this a file of a track's lanes, starts, and checkpoints, or of its
    cameras? The view of the whole track opens with them on."""
    return str(path).casefold().removesuffix('.des').endswith(('.bgd', '.sgd', '.bcd', '.ngp'))


def offer(path: str) -> TrackSceneOffer:
    path=str(path or '')
    if not path:return TrackSceneOffer(False,reason='No track component is selected.')
    is_folder=('!' not in path and os.path.isdir(path)) or ('!' in path and not os.path.splitext(path.replace('\\','/').rsplit('/',1)[-1])[1])
    if is_folder:
        files=openable.directory_files(path)
        worlds=[p for n,p in files if n.casefold()=='streamed.dat']
        if not worlds:
            worlds=[p for ext in ('.psw','.p2w','.p1w','.xbw') for n,p in files if os.path.splitext(n)[1].casefold()==ext]
        worlds=worlds or [p for n,p in files if dstracklayout.is_world(n)]
        if not worlds:return TrackSceneOffer(False,reason='This folder has no supported streamed track component.')
        selected=offer(worlds[0])
        return TrackSceneOffer(selected.supported,selected.world,selected.components,
            'Primary world: %s. %s' % (worlds[0].replace('\\','/').rsplit('/',1)[-1],selected.reason))
    ds_world=dstracklayout.world(path)
    if ds_world:return TrackSceneOffer(True,ds_world,dstracklayout.components(ds_world),
        'Load the whole Nintendo DS track: its world, road objects, sky, ground, and race layouts.')
    siblings=list(openable.siblings(path));name=path.replace('\\','/').rsplit('/',1)[-1]
    lower=name.casefold();stem,ext=os.path.splitext(lower)
    world=''
    # Menu discovery must never sniff/decode payloads: DAT classification can
    # read the entire streamed world. The worker validates the actual codec.
    if not world:
        if ext in trackasset.STREAMED+trackasset.XBOX_STREAMED or lower=='streamed.dat':world=path
        elif ext in trackasset.STATIC+trackasset.COMPANION+trackasset.XBOX_COMPANION or lower in ('static.dat','enviro.dat','propinst.dat'):
            candidates=[p for n,p in siblings if n.casefold()=='streamed.dat']
            if not candidates:
                candidates=[p for extension in ('.psw','.p2w','.p1w','.xbw') for n,p in siblings
                            if (os.path.splitext(n)[0].casefold()==stem or ext in trackasset.COMPANION) and os.path.splitext(n)[1].casefold()==extension]
                # A folder may hold a second world ("Copy of eu2.PSW"): the one named like the component comes first.
                def distance(path):
                    own=os.path.splitext(path.replace('\\','/').rsplit('/',1)[-1])[0].casefold()
                    return 0 if own==stem else 1 if stem.startswith(own) else 2
                candidates.sort(key=distance)
            candidates=candidates or xboxtracklayout.worlds(path)
            if candidates:world=candidates[0]
    if not world:return TrackSceneOffer(False,reason='No supported streamed world is linked to this component.')
    # A retail Xbox Burnout 2 track lies in three folders, and a Burnout 1 Xbox
    # world is joined to its dictionary and clumps by knowledge.b1xboxtrack.
    all_files=[(os.path.basename(world),world),*openable.siblings(world),*xboxtracklayout.companions(world)]
    wname=world.replace('\\','/').rsplit('/',1)[-1].casefold();wstem=os.path.splitext(wname)[0]
    components=tuple(dict.fromkeys(p for n,p in all_files if p==world or
        (wname=='streamed.dat' and n.casefold() in ('static.dat','enviro.dat','propinst.dat','gamedata.bgd')) or
        (wname.endswith('.xbw') and n.casefold() in ('sky.dff','skys.dff','water.dff','chev.dff',wstem+'.dic')) or
        (wname!='streamed.dat' and ((os.path.splitext(n)[0].casefold()==wstem and os.path.splitext(n)[1].casefold()=='.pss') or os.path.splitext(n)[1].casefold() in ('.bgd','.sgd','.bcd')))))
    return TrackSceneOffer(True,world,components,
        'Load the SDK-supported resident geometry, materials and environment from this track’s actual companions.')


def world_material_sequences(model, codec_name: str) -> list[list[int]]:
    """Each stream unit's material slots, in the order the world draws them.

    Burnout 1 and 2 (``psw``): ``RenderWorld`` walks the current unit's
    ``manMatIndices`` slot by slot and gathers every visible mesh of that
    material before the next (``Reversing/Documentation/PSW_RENDER_SUBMISSION_PATH.md``
    section 2; ``Reversing/Documentation/GEOMETRY_PIPELINE.md`` section 5, "render order is material-major").
    The post-specular slots follow in their own pass. Burnout 3 onward
    (``gen2streamed``): each unit's PVS ``man16MaterialIndices`` is the slot
    list in draw order, partitioned into the three world passes
    (``model.gen2track.UnitPVS.materials``/``pass_of``). Read-only use of the
    codec models; nothing here decodes bytes.
    """
    out = []
    if codec_name == 'psw':
        for unit in getattr(model, 'units', ()) or ():
            seq = [m for m in tuple(unit.material_indices or ()) + tuple(unit.post_material_indices or ())
                   if isinstance(m, int) and m >= 0]
            if seq:
                out.append(seq)
    elif codec_name == 'gen2streamed':
        for pvs in trackasset.unit_visibility(model):
            seq = [m for m in pvs.materials() if isinstance(m, int) and m >= 0]
            if seq:
                out.append(seq)
    return out


def merge_material_order(sequences) -> dict[int, int]:
    """One rank per material from every unit's slot order.

    The game draws from the current unit's list, and units need not agree
    (APTL: 1,103 of 5,294 ordered material pairs are ordered both ways by
    different units), while the viewport shows every unit at once. So the
    merge is a topological order over the pairs **every** unit that holds
    both materials orders the same way; among the materials free to come
    next it takes the one with the lowest mean relative slot position across
    units, then the lowest index. If those unanimous pairs ever close a
    cycle, the remaining material with the fewest unanimous predecessors
    left is taken, by the same tie-break. Deterministic, and no camera input.
    """
    votes = {}
    position = {}
    for seq in sequences:
        seen = []
        for m in seq:
            if m not in seen:
                seen.append(m)
        for i, m in enumerate(seen):
            position.setdefault(m, []).append(i / max(1, len(seen) - 1))
            for earlier in seen[:i]:
                votes[(earlier, m)] = votes.get((earlier, m), 0) + 1
    nodes = set(position)
    preds = {m: set() for m in nodes}
    for (a, b), count in votes.items():
        if count and not votes.get((b, a), 0):
            preds[b].add(a)
    mean = {m: sum(v) / len(v) for m, v in position.items()}
    remaining = set(nodes)
    order = []
    while remaining:
        free = [m for m in remaining if not (preds[m] & remaining)]
        if free:
            pick = min(free, key=lambda m: (mean[m], m))
        else:
            pick = min(remaining, key=lambda m: (len(preds[m] & remaining), mean[m], m))
        order.append(pick)
        remaining.discard(pick)
    return {m: rank for rank, m in enumerate(order)}


def world_material_ranks(model, codec_name: str) -> dict[int, int]:
    """``merge_material_order`` of this world's unit sequences, or ``{}``."""
    sequences = world_material_sequences(model, codec_name)
    return merge_material_order(sequences) if sequences else {}


def submission_order(data, ranks: dict) -> tuple:
    """Per-batch rank for the batches of the streamed world, else None.

    A batch is ranked when its placement carries a world pass
    (``DrawState.render_pass``, which only the streamed world's scene
    producers set) and a material index the world's slot lists name. Resident
    geometry, collision, logical points and sidecar meshes are not part of
    the material-major walk and keep the renderer's ordinary policy.
    """
    parts = {p.index: p for p in data.parts}
    out = []
    for b in data.batches:
        state = getattr(parts.get(b.part), 'draw_state', None)
        if (state is not None and state.render_pass is not None
                and state.material_index in ranks):
            out.append(ranks[state.material_index])
        else:
            out.append(None)
    return tuple(out)


def _declared_blend(state):
    """``True`` blended, ``False`` opaque, ``None`` unknown, from GS words."""
    if state is None or state.alpha1 is None or state.test1 is None:
        return None
    from .nativegraphics import transparency
    return transparency(state.alpha1, state.test1) == 'BLEND'


def superseded_overlays(data, order) -> frozenset:
    """Ranked blended batches that repeat triangles of a later opaque batch.

    The in-race GS stream of Revenge (parity lane, ``PARITY415_RACE_*``)
    draws an identical-geometry world overlay with the base's own depth
    state, GEQUAL with write, so the last writer wins. Burnout 2 APTL's
    ``APT_RoadBlankWET`` (blended, rank before) repeats 24 of its 69
    triangles in ``APT_Road_Blank`` (opaque, rank after) in every unit that
    holds both; drawing the wet layer after all opaque surfaces showed the
    wet layer where the game shows the road. A triangle is identical when its
    three world vertices are the same three floats in any order; the pass
    (``render_pass``) must match. Batches without GS words take no part.
    """
    if order is None:
        return frozenset()
    parts = {p.index: p for p in data.parts}
    P, I = data.positions, data.indices

    def key(k):
        return tuple(sorted(tuple(P[I[k + j] * 3:I[k + j] * 3 + 3]) for j in range(3)))

    later = {}
    for position, b in enumerate(data.batches):
        rank = order[position]
        state = getattr(parts.get(b.part), 'draw_state', None)
        if b.kind != 'tri' or rank is None or _declared_blend(state) is not False:
            continue
        if getattr(parts.get(b.part), 'opacity', 1.0) < 0.999:
            continue
        for k in range(b.start, b.start + b.count, 3):
            seen = later.setdefault(key(k), [])
            seen.append((state.render_pass, rank))
    out = set()
    for position, b in enumerate(data.batches):
        rank = order[position]
        state = getattr(parts.get(b.part), 'draw_state', None)
        if b.kind != 'tri' or rank is None or _declared_blend(state) is not True:
            continue
        if any(phase == state.render_pass and other > rank
               for k in range(b.start, b.start + b.count, 3)
               for phase, other in later.get(key(k), ())):
            out.add(position)
    return frozenset(out)


def world_collision_scene(world):
    """The collision shell of a Burnout 1 or 2 world, or an empty scene.

    The Blender bundle carries it as ``collision.glb``, one mesh per unit with
    the surface kind as the material; a world scene does not, so it is joined
    here from the same reader. It takes the hidden Collision role.
    """
    from srcsdk.model import collision,mesh
    scene=mesh.Scene(name='collision')
    sectors=getattr(world,'collision_sectors',None)
    for sector in (sectors() if callable(sectors) else ()):
        shell=collision.to_mesh(sector,'collision_unit_%d'%sector.unit)
        if shell.triangles:
            scene.place(scene.add_mesh(shell),None,'collision[unit%d]'%sector.unit,mesh_extras={'srcsdk.object_role':'collision'})
    return scene


def _with_alpha(materials,rasters,sheets=frozenset()):
    """The rows whose file states no blend state, with the exporter's answer.

    A Burnout 1 PlayStation 2 world states none. Drawn as plain coverage, the
    faint rim of a leaf texture mixes with the sky and still writes depth, so
    the tree behind leaves a pale outline around the one in front. The Blender
    bundle infers cut-out or blended from the picture
    (``model.gltf.alpha_mode``); this is the same inference. Its *opaque* means
    that no texel is empty, which a sheet of water satisfies too, so that
    answer is left unstated and the picture's own coverage is drawn. So is a
    blended one of the ``sheets`` (``resolve.sheets``).
    """
    from dataclasses import replace
    from srcsdk.model import gltf
    out=[]
    for row in materials:
        pixels=rasters.get(row.name)
        if row.name in sheets and row.alpha_mode=='BLEND' and pixels is not None:
            # A shaft of light, nearly all of it empty, stays blended: it would
            # hide whatever is drawn after it.
            mode=gltf.alpha_mode(SimpleNamespace(rgba=pixels[2],width=pixels[0],height=pixels[1],viewable=True))
            out.append(row if mode=='BLEND' else replace(row,alpha_mode=''))
            continue
        if pixels is not None and not row.alpha_mode and row.alpha_is_coverage:
            mode=gltf.alpha_mode(SimpleNamespace(rgba=pixels[2],width=pixels[0],height=pixels[1],viewable=True))
            if mode!='OPAQUE':row=replace(row,alpha_mode=mode,alpha_cutoff=gltf.ALPHA_CUTOFF)
        elif pixels is not None and row.alpha_mode=='BLEND' and materialstates.is_solid(pixels[2]):
            row=replace(row,alpha_mode='OPAQUE')
        out.append(row)
    return tuple(out)


def _hit_collision_scene(path):
    """The collision of a Burnout 1 Xbox world: the ``.hit`` of its stem."""
    from srcsdk.model.mesh import Scene
    stem=os.path.splitext(os.path.basename(path.replace('\\','/')))[0].casefold()
    beside=next((p for n,p in openable.siblings(path) if n.casefold()==stem+'.hit'),None)
    opened=OpenAsset(beside) if beside else None
    scene=getattr(opened,'scene',None)
    if scene is None or opened.codec is None or opened.codec.name!='b1hit':return Scene(name='collision')
    return _as_collision(scene)


def _as_collision(scene):
    scene.instance_mesh_extras=[{'srcsdk.object_role':'collision'}]*len(scene.placements())
    return scene


def viewpoints(scene,world):
    """Which far scenery each unit of the track shows, with the unit's prism.

    ``srcsdk.seen_from`` (``resolve.name_viewpoints``) says it per object; a
    renderer asks it per place, so it is turned around here once.
    """
    shown={}
    for part in range(len(scene.placements())):
        for unit in (scene.mesh_extras_for(part) or {}).get('srcsdk.seen_from',()):
            shown.setdefault(unit,set()).add(part)
    if not shown:return ()
    rows=[]
    for unit in world.places():
        hull=unit.hull() if callable(unit.hull) else unit.prism()
        if hull is not None:rows.append((hull,frozenset(shown.get(unit.index,()))))
    return tuple(rows)


def far_copies(data) -> frozenset:
    """The far scenery that repeats a part of the track itself.

    For an export of the scene as it stands. The view asks where the eye is
    (``palette.unseen_backdrops``); a file cannot, and with every piece in it a
    road lies under a blurred copy of itself. The rule and its measurement are
    ``resolve.set_far_copies_apart``'s.
    """
    rows=data.viewpoints
    named=frozenset().union(*(parts for _hull,parts in rows)) if rows else frozenset()
    P,I=data.positions,data.indices
    area,covered={},{}
    for b in data.batches:
        if b.part not in named or b.kind!='tri':continue
        others=[hull for hull,parts in rows if b.part not in parts]
        for k in range(b.start,b.start+b.count,3):
            a,c,d=(P[I[k+j]*3:I[k+j]*3+3] for j in range(3))
            u=[c[i]-a[i] for i in range(3)];v=[d[i]-a[i] for i in range(3)]
            size=((u[1]*v[2]-u[2]*v[1])**2+(u[2]*v[0]-u[0]*v[2])**2+(u[0]*v[1]-u[1]*v[0])**2)**.5
            area[b.part]=area.get(b.part,0.)+size
            middle=tuple((a[i]+c[i]+d[i])/3. for i in range(3))
            if any(hull.contains(middle) for hull in others):covered[b.part]=covered.get(b.part,0.)+size
    return frozenset(p for p in covered if covered[p]>=resolve.FAR_COPY_SHARE*area[p])|_mirrored(data)


def _mirrored(data) -> frozenset:
    return frozenset(p.index for p in getattr(data,'parts',()) if p.role==tasks_scene.MIRRORED)


#: What a material that is no picture says where the SDK would say *missing*.
COLLISION_KIND='A collision surface kind. The game draws nothing for it.'


def _named_kinds(materials):
    """Material rows with the collision kinds told apart from lost textures."""
    from dataclasses import replace
    return tuple(replace(row,state='',why=COLLISION_KIND)
                 if row.name.startswith('collision') and not row.has_raster else row for row in materials)


#: How near a track lets the eye come: about the width of a car, in the units
#: every track uses. Legends DS among them: its 68 player cars are 2.2 wide at
#: the median.
STREET=2.0


#: What `Gen2StaticCodec.catalogue` lays out in rows.
CATALOGUE_ROLES=('prop-type','instance-type')


def _framed_on_the_catalogue(data):
    """Frame the rows, not the hidden collision of the whole track with them."""
    from dataclasses import replace
    rows=[p for p in data.parts if p.role in CATALOGUE_ROLES and p.vertices]
    if not rows or len(rows)==len(data.parts):return data
    return replace(data,lo=tuple(min(p.lo[k] for p in rows) for k in range(3)),hi=tuple(max(p.hi[k] for p in rows) for k in range(3)))


def _catalogue_notes(asset) -> list:
    """What the rows of a ``STATIC.DAT`` drawn alone are, and how many of its
    prop types the track itself never places."""
    roles=[(asset.scene.mesh_extras_for(i) or {}).get('srcsdk.object_role') for i in range(len(asset.scene.placements()))]
    if not set(CATALOGUE_ROLES)&set(roles):return []
    out=['Each row is one type of prop or instanced scenery: the shapes this file keeps to be copied, laid out here to be looked at.']
    counted=resolve.gen2_unplaced_props(asset.path,asset.model)
    if counted and counted[0]:
        types,never=counted
        whole='The one prop type' if types==1 else 'All %d prop types'%types
        out.append('%s %s on the track.'%(whole,'stands' if types==1 else 'stand') if not never else
            '%d of the %d prop types %s never placed by the track itself.'%(never,types,'is' if never==1 else 'are') if types>1 else
            'The one prop type is never placed by the track itself.')
    return out


def _prepare_ds(path: str, world: str, surface, asset) -> TrackSceneResult:
    """A whole Legends DS track; ``knowledge.dstrack`` owns the join, and the
    Blender bundle makes the same call."""
    from srcsdk.core import preview
    from srcsdk.knowledge import dstrack
    if asset is None or getattr(asset,'path','')!=world:asset=OpenAsset(world)
    try:whole=dstrack.track(world,asset.model)
    except ValueError as problem:raise ValueError(_why_nothing(asset)) from problem
    if surface is not None:surface.raise_if_cancelled()
    proxy=SimpleNamespace(path=world,scene=whole.scene,codec=None,model=None,previews={preview.IMAGE:whole.images})
    data=tasks_scene.data_for_asset(proxy,None,surface=surface,materials=False,prepared=True,uvs=True)
    from dataclasses import replace
    data=named(opening(replace(data,closest=STREET),startline.ds_grid(whole.name,whole.races)))
    materials,rasters=tasks_scene.appearance_for(proxy,None)
    if is_race_data(path):data=replace(data,subject=LOGICAL)
    return TrackSceneResult(data,_named_kinds(materials),rasters,tuple(whole.files),tuple(whole.notes.values()),whole.scene)


def _nothing_drawn(asset) -> str:
    return 'Nothing in %s could be drawn. The file is damaged.'%str(asset.path).replace('\\','/').rsplit('/',1)[-1]


#: How high above the road a first look stands: over a car's roof.
EYE_HEIGHT=3.0
#: The share of a track's triangles left out at either end of each axis when
#: the overview is framed. A few meshes stand far out: a lighthouse, a hill.
OUTLYING=0.01
#: The same for the front end's room, which has a city or a yard outside it.
ROOM_OUTLYING=0.2


def _the_track_itself(data,outlying=OUTLYING) -> tuple:
    """``(lo, hi)`` around the roads and buildings, for the overview."""
    parts=[p for p in data.parts if not p.role and p.triangles and p.index not in data.sky_parts]
    if not parts:return ()
    total=sum(p.triangles for p in parts);keep=[]
    for axis in (0,1,2):
        rows=sorted(((p.lo[axis]+p.hi[axis])/2,p.triangles) for p in parts);run=0;ends=[rows[0][0],rows[-1][0]]
        for place,count in rows:
            if run<=total*outlying:ends[0]=place
            run+=count
            if run>=total*(1-outlying):ends[1]=place;break
        keep.append(ends)
    inside=[p for p in parts if all(keep[k][0]<=(p.lo[k]+p.hi[k])/2<=keep[k][1] for k in (0,1,2))]
    # A sheet of ground wider than the track is under it, not around it.
    def across(p):return max(p.hi[k]-p.lo[k] for k in (0,2))
    typical=sorted(across(p) for p in inside for _ in range(1+100*p.triangles//total)) if inside else [0.0]
    wide=max(max(keep[k][1]-keep[k][0] for k in (0,2)),4*typical[len(typical)//2])
    inside=[p for p in inside if across(p)<=wide] or parts
    return tuple(min(p.lo[k] for p in inside) for k in range(3)),tuple(max(p.hi[k] for p in inside) for k in range(3))


def _road_height(data,x,y,z,reach=2.5):
    """The highest drawn surface at ``x, z`` up to ``reach`` above ``y``, or None."""
    P,I=data.positions,data.indices;best=None
    under={p.index for p in data.parts if not p.role and p.triangles and p.lo[0]<=x<=p.hi[0] and p.lo[2]<=z<=p.hi[2]}
    for batch in data.batches:
        if batch.part not in under or batch.kind!='tri':continue
        for k in range(batch.start,batch.start+batch.count,3):
            a,b,c=(P[i*3:i*3+3] for i in I[k:k+3])
            det=(b[0]-a[0])*(c[2]-a[2])-(c[0]-a[0])*(b[2]-a[2])
            if abs(det)<1e-9:continue
            u=((x-a[0])*(c[2]-a[2])-(c[0]-a[0])*(z-a[2]))/det;v=((b[0]-a[0])*(z-a[2])-(x-a[0])*(b[2]-a[2]))/det
            if u<0 or v<0 or u+v>1:continue
            at=a[1]+u*(b[1]-a[1])+v*(c[1]-a[1])
            if y-20<at<y+reach and (best is None or at>best):best=at
    return best


#: How much open road a first look needs before it.
OPEN_ROAD=16.0


def _blocked(data,eye,ahead) -> bool:
    """Whether a wall or a tree stands within :data:`OPEN_ROAD` of the eye."""
    return _clear(data,eye,ahead,OPEN_ROAD)<OPEN_ROAD


def _clear(data,eye,ahead,reach) -> float:
    """How far the eye sees along ``ahead``, up to ``reach``."""
    P,I=data.positions,data.indices;end=tuple(eye[k]+ahead[k]*reach for k in range(3))
    lo=[min(eye[k],end[k]) for k in range(3)];hi=[max(eye[k],end[k]) for k in range(3)]
    near={p.index for p in data.parts if p.triangles and p.index not in data.sky_parts
          and p.role in ('','instance','prop') and all(p.lo[k]<=hi[k] and p.hi[k]>=lo[k] for k in range(3))}
    for batch in data.batches:
        if batch.part not in near or batch.kind!='tri':continue
        for k in range(batch.start,batch.start+batch.count,3):
            a,b,c=(P[i*3:i*3+3] for i in I[k:k+3])
            u=[b[i]-a[i] for i in range(3)];v=[c[i]-a[i] for i in range(3)]
            h=(ahead[1]*v[2]-ahead[2]*v[1],ahead[2]*v[0]-ahead[0]*v[2],ahead[0]*v[1]-ahead[1]*v[0])
            det=sum(u[i]*h[i] for i in range(3))
            if abs(det)<1e-9:continue
            s=[eye[i]-a[i] for i in range(3)];m=sum(s[i]*h[i] for i in range(3))/det
            if not 0<=m<=1:continue
            q=(s[1]*u[2]-s[2]*u[1],s[2]*u[0]-s[0]*u[2],s[0]*u[1]-s[1]*u[0]);n=sum(ahead[i]*q[i] for i in range(3))/det
            if n<0 or m+n>1:continue
            at=sum(v[i]*q[i] for i in range(3))/det
            if 0<at<reach:reach=at
    return reach


def _far_twins(data) -> frozenset:
    """``far_copies`` from a dozen triangles of each piece instead of all of
    them: an estimate for a picture from the air, and a hundredth of the work."""
    rows=data.viewpoints;P,I=data.positions,data.indices;seen={}
    named=frozenset().union(*(parts for _hull,parts in rows)) if rows else frozenset()
    for b in data.batches:
        if b.part not in named or b.kind!='tri':continue
        others=[hull for hull,parts in rows if b.part not in parts];step=max(1,b.count//3//12)*3
        for k in range(b.start,b.start+b.count,step):
            middle=tuple(sum(P[I[k+j]*3+i] for j in range(3))/3. for i in range(3))
            row=seen.setdefault(b.part,[0,0]);row[0]+=1;row[1]+=any(hull.contains(middle) for hull in others)
    # And what is turned over in the water, which hangs below the track there.
    return frozenset(p for p,(all_,over) in seen.items() if over>=resolve.FAR_COPY_SHARE*all_)|_mirrored(data)


def _planes(data) -> dict:
    """``SceneData.planes``."""
    from array import array
    P,I=data.positions,data.indices;out={}
    far={p.index for p in data.parts if p.role in tasks_scene.FAR_ROLES and not p.has_normals}
    for b in data.batches:
        if b.part not in far or b.kind!='tri':continue
        faces=array('f')
        for k in range(b.start,b.start+b.count,3):
            i,j,l=I[k]*3,I[k+1]*3,I[k+2]*3;x,y,z=P[i],P[i+1],P[i+2]
            a,c,d=P[j]-x,P[j+1]-y,P[j+2]-z;e,f,g=P[l]-x,P[l+1]-y,P[l+2]-z
            n=(c*g-d*f,d*e-a*g,a*f-c*e);size=(n[0]*n[0]+n[1]*n[1]+n[2]*n[2])**.5 or 1.
            faces.extend((n[0]/size,n[1]/size,n[2]/size)*3)
        out[b.start]=faces
    return out


def opening(data,grid,room=False) -> 'tasks_scene.SceneData':
    """The scene with its overview and, where the game states a start grid and
    a road is drawn there, the place a first look stands."""
    from dataclasses import replace
    start=();name=''
    if room:start=_in_the_room(data);name='Inside';grid=()
    # A car's height above the slot, as on every track but one: Revenge states
    # the race grid of `EU/K2_V1` three units under its road.
    for how in ({},{'reach':4.0}):
        for (x,y,z),(dx,_dy,dz) in startline.behind(grid):
            road=_road_height(data,x,y,z,**how)
            if road is not None:
                length=(dx*dx+dz*dz)**.5
                look=((x,road+EYE_HEIGHT,z),(dx/length,0.0,dz/length))
                if not _blocked(data,*look):start=look;break
        if start:break
    return replace(data,home=_the_track_itself(data,ROOM_OUTLYING if room else OUTLYING),start=start,start_name=name,far_twins=_far_twins(data),planes=_planes(data))


def _in_the_room(data) -> tuple:
    """The front end's room from where it is built around, along its longest
    open side: ``(eye, ahead)``, or ``()``."""
    floor=_road_height(data,0.0,0.0,0.0)
    if floor is None:return ()
    eye=(0.0,floor+EYE_HEIGHT,0.0)
    ways=[(math.sin(k*math.pi/8),0.0,math.cos(k*math.pi/8)) for k in range(16)]
    def open_(way):return _clear(data,eye,way,200.0)
    ahead=max(ways,key=open_);back=min(open_(tuple(-v for v in ahead))-2.0,20.0)
    return (tuple(eye[k]-ahead[k]*max(back,0.0) for k in range(3)),ahead)


#: What the object list calls the things of a track, by the word their codec
#: gives them: ``{word: (heading, one of them)}``.
_THINGS={
    'instance':('Repeated objects','Object'),'lit_instance':('Repeated objects','Lit object'),
    'prop':('Props','Prop'),'prop-broken':('Broken props','Prop'),
    'backdrop':('Backdrops','Backdrop'),'backdrop_alpha':('Backdrops','Backdrop'),'sky_s':('Backdrops','Backdrop'),
    'chevron':('Chevrons','Chevron'),'water':('Water','Water'),'reflection':('Reflections in the water','Reflection'),
    'sky':('Sky','Sky'),'logical':('Race data',''),
    'collision':('Collision',''),'corona':('Light glows',''),
    'particle-emitter':('Particle emitters',''),'audio-emitter':('Sound emitters','')}
_IN_ADDRESS=re.compile(r'(unit|instance|backdrop|chevron|water|reflection|mesh)(\d+)')


def named(data,paired=False) -> 'tasks_scene.SceneData':
    """The scene with words for its parts, where a list had their addresses:
    ``eTS_Prelit[unit0/mesh3]`` is *Piece 4* of *Road and buildings, section 1*.

    ``paired`` is the world of Burnout 3 and later, which holds each hull twice
    in a row, near and far (``gen2track.StreamedFile.hull_pairs``)."""
    from dataclasses import replace
    worn={}
    for batch in data.batches:
        if batch.material and not batch.material.startswith(('material','untextured','unbound')):
            worn.setdefault(batch.part,dict())[batch.material]=True
    def words(part):
        label=part.label or '';at={w:int(n) for w,n in _IN_ADDRESS.findall(label)}
        inner=label.partition('[')[2].partition(']')[0];numbers=[int(n) for n in re.findall(r'\d+',label)]
        section='Section %d'%((at['unit']//2 if paired else at['unit'])+1) if 'unit' in at else ''
        word=part.role or next((w for w in ('instance','backdrop','chevron','water','reflection') if w in at),'')
        if data.start_name and 'backdrop' in at:word,(heading,one)='room',('The room','Part')
        elif part.unused:heading,one='Unused scenery',_THINGS.get(word,('','Piece'))[1]
        elif word in _THINGS:heading,one=_THINGS[word]
        elif section:heading,one='Road and buildings, %s'%section.lower(),'Wires' if label.startswith('eTS_LineList') else 'Piece'
        elif label.startswith('cell '):return 'Road and buildings','Tile %s'%label[5:].replace(',',', ')
        else:return '',''
        if word=='logical':
            if part.group:return '',''
            text=re.sub(r'^(\D+?)(\d+)$',lambda m:'%s %d'%(m[1],int(m[2])+1),label)
            return heading,text[:1].upper()+text[1:]
        if word=='sky':
            place={'sky lower':'lower sky','sky upper':'upper sky','sky clouds':'clouds'}.get(inner,'' if inner.isdigit() else inner)
            return heading,(place[:1].upper()+place[1:]) or one
        if not one:return heading,section or ('Tile %s'%inner.replace(',',', ') if ',' in inner else heading)
        if not word:name='%s %d'%(one,at.get('mesh',0)+1)
        else:
            name='%s %d'%(one,numbers[0]+1) if numbers else one
            if word in ('instance','lit_instance') and section:name+=', '+section.lower()
            elif len(numbers)>1:name+=', %s %d'%('piece' if 'mesh' in at else 'copy',numbers[1]+1)
        pictures=list(worn.get(part.index,()))
        return heading,name+(', '+pictures[0]+(' and %d more'%(len(pictures)-1) if pictures[1:] else '') if pictures else '')
    parts=[]
    for part in data.parts:
        heading,called=words(part);parts.append(replace(part,heading=heading,called=called) if called else part)
    return replace(data,parts=tuple(parts))


def pictures(worlds, surface=None) -> list:
    """Every picture of a track, once: those its files hold and those its
    scene wears, for each of ``worlds``, one for each way round.

    A track is several files, and which of them has the pictures differs from
    console to console: Burnout 2's world has none and its ``.pss`` has 174,
    and Burnout 3's world shows the ones of ``STATIC.DAT`` without their names.
    So the world comes last of the files, and the same picture is kept under
    the first name.
    """
    from hashlib import md5
    from srcsdk.core import preview as preview_mod
    out,held=[],set()
    def keep(track):
        if not getattr(track,'viewable',False) or not track.rgba:return
        key=(track.width,track.height,md5(bytes(track.rgba)).digest())
        if key not in held:held.add(key);out.append(track)
    for world in worlds:
        offered=offer(world);name=os.path.basename(world.replace('\\','/'))
        for component in sorted(offered.components,key=lambda c:c==offered.world):
            if surface is not None:
                surface.raise_if_cancelled()
                surface.report('reading %s'%os.path.basename(component.replace('\\','/')))
            for track in (OpenAsset(component).previews or {}).get(preview_mod.IMAGE) or ():keep(track)
        if surface is not None:surface.report('reading the pictures %s wears'%name)
        for name,(width,height,rgba) in prepare(world,True,surface).rasters.items():
            keep(preview_mod.ImageTrack(name,width,height,bytes(rgba)))
    return out


def _why_nothing(asset) -> str:
    """One sentence for a track whose world has no model: the reader's own."""
    said=[note.what for note in getattr(asset,'notes',None) or () if note.what]
    name=str(getattr(asset,'path','')).replace('\\','/').rsplit('/',1)[-1]
    if any(note.title==diagnostics.EMPTY_FILE for note in getattr(asset,'notes',None) or ()):
        return '%s is empty (0 bytes), so this track has nothing to draw.'%name
    if any(word in what for what in said for word in ('past EOF','beyond EOF','past the end')):
        return '%s ends before its own data does. It was cut short or damaged when it was copied, so this track cannot be drawn.'%name
    if getattr(asset,'model',None) is not None or any(note.title in (diagnostics.UNDOCUMENTED_VARIANT,diagnostics.CORRUPT_ASSET,diagnostics.INCOMPLETE_ASSET) for note in asset.notes):
        return '%s is damaged or cut short, or it comes from a version SRC does not know, so this track cannot be drawn.'%name
    return said[0] if said else 'SRC could not read %s, which holds this track\'s geometry.'%name


def prepare(path: str, load_sidecars: bool=True, surface=None, *, asset=None, content=None) -> TrackSceneResult:
    offered=offer(path)
    if not offered.supported:raise ValueError(offered.reason)
    selected=str(path)
    if ('!' not in selected and os.path.isdir(selected)) or ('!' in selected and not os.path.splitext(selected.replace('\\','/').rsplit('/',1)[-1])[1]):selected=offered.world
    if surface is not None:surface.raise_if_cancelled()
    if load_sidecars and dstracklayout.is_world(offered.world):return _prepare_ds(path,offered.world,surface,asset)
    selected_asset=asset if asset is not None and getattr(asset,'path','')==selected else OpenAsset(selected)
    active=selected_asset
    if load_sidecars and selected!=offered.world:active=OpenAsset(offered.world)
    if active.codec is None or active.model is None:raise ValueError(_why_nothing(active))
    scene=active.scene
    notes=[];grid=[]
    if not load_sidecars:
        if active.codec.name=='psw':
            scene=resolve.textured_world_scene(active.path,active.model,active.codec)
        elif active.codec.name=='gen2streamed':
            _static,names,_images,shaders,_blend,declared=resolve.gen2_track_textures(active.path)
            states=resolve.gen2_draw_states(_static,resolve.gen2_static_for(active.path) or "",
                ps2=active.model.carries_dma_payload is True)
            scene=active.codec.scene(active.model,material_names=names,shader_names=shaders,draw_states=states)
            scene.material_alpha=declared;scene.material_states.update(resolve.gen2_untextured(_static))
        elif active.codec.name=='b1hit' and scene is not None:
            scene=_as_collision(scene)
        elif active.codec.name=='pss' and scene is not None:
            scene.material_alpha=resolve.static_world_declared_alpha(active.model,active.codec)
    if surface is not None:surface.raise_if_cancelled()
    if scene is None:
        data=tasks_scene.unreadable_scene(_nothing_drawn(active) if load_sidecars else 'This file has no geometry of its own.')
        return TrackSceneResult(data,(),{},(selected,),tuple(notes))
    consumed=[active.path]
    if load_sidecars:
        from srcsdk.model.mesh import Scene
        combined=Scene(name=scene.name);combined.absorb(scene)
        combined.material_alpha=dict(getattr(scene,'material_alpha',{}) or {})
        combined.environment=getattr(scene,'environment',None)
        combined.material_wrap=dict(getattr(scene,'material_wrap',{}) or {})
        if active.codec.name=='psw':combined.absorb(world_collision_scene(active.model))
        elif active.codec.name=='b1xbw':combined.absorb(_hit_collision_scene(active.path))
        placed_props=any((scene.mesh_extras_for(i) or {}).get('srcsdk.object_role')=='prop' for i in range(len(scene.placements())))
        for component in offered.components:
            if component==active.path:continue
            basename=component.replace('\\','/').rsplit('/',1)[-1].casefold()
            if (basename in ('enviro.dat','static.dat') or basename.endswith(('.pss','.dic','.dff'))
                    or (basename=='propinst.dat' and placed_props)):
                consumed.append(component);continue # already joined by the authoritative world reader
            if surface is not None:surface.raise_if_cancelled()
            metadata=openable.read(component,limit=1)
            if metadata.problem:
                notes.append('%s could not be read: %s'%(basename,metadata.problem));continue
            side=selected_asset if component==selected else OpenAsset(component)
            grid=grid or startline.grid(side.model)
            if side.scene is not None and side.scene.meshes:
                combined.absorb(side.scene);consumed.append(component)
            # An empty camera table is a track without an intro, and no loss.
            elif not basename.endswith('.bcd') and (basename!='propinst.dat' or not getattr(active.scene,'gaps',())):
                notes.append('%s has nothing to draw.'%basename) # else `gaps` says why
        scene=combined
        notes.extend(getattr(active.scene,'gaps',()))
        for diagnosis in getattr(active,'notes',None) or ():
            # `diagnostics.track_gap`: a missing, damaged, or foreign file.
            if (diagnosis.title==diagnostics.PARTIAL_DECODE and not diagnosis.limitation
                    and diagnosis.what not in notes):notes.append(diagnosis.what)
        notes.append('Not drawn: fog, bloom, highlights, moving textures, and particles, which the game adds while it runs.')
    elif active.codec.name=='gen2static':
        notes.extend(_catalogue_notes(active))
    materialstates.hold_edges(scene)
    proxy=SimpleNamespace(path=active.path,scene=scene,codec=active.codec,model=active.model,previews=active.previews)
    active_content=content if active is selected_asset and content is not None else content_mod.Content.phase1(asset=active,path=active.path,corpus=False,research=False)
    data=tasks_scene.data_for_asset(proxy,active_content,surface=surface,materials=False,prepared=True,uvs=True)
    from dataclasses import replace
    if active.codec.name=='gen2streamed':
        # A captured frame of the July 2005 Revenge prototype submits these
        # vertex colors as stored, around 0.3 of GS unity, and lights the
        # picture up afterward: fog, a full-screen specular pass, bloom.
        data=replace(data,lift_light=True)
    elif active.codec.name=='gen2static':
        data=_framed_on_the_catalogue(data)
    data=replace(data,closest=STREET,subject=LOGICAL if is_race_data(path) else '')
    if active.codec.name in ('psw','b1xbw','gen2streamed'):
        data=replace(data,viewpoints=viewpoints(scene,active.model))
        room=getattr(active.scene,'room',False)
        if load_sidecars:data=opening(data,grid,room)
        if room:
            from .tasks_entities import ROOM
            notes.insert(0,ROOM)
    data=named(data,active.codec.name=='gen2streamed')
    ranks=world_material_ranks(active.model,active.codec.name)
    if ranks:
        order=submission_order(data,ranks)
        data=replace(data,submission_order=order,submission_early=superseded_overlays(data,order))
    materials,rasters=tasks_scene.appearance_for(proxy,active_content)
    materials=_with_alpha(_named_kinds(materials),rasters,resolve.sheets(scene,active.model))
    components=tuple(dict.fromkeys(consumed)) if load_sidecars else (selected,)
    if load_sidecars and not data.triangle_count:
        notes.insert(0,_nothing_drawn(active));data=replace(data,note=notes[0])
    return TrackSceneResult(data,materials,rasters,components,tuple(notes),scene)

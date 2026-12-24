"""
semantics.explorer — the Semantic Explorer's backend.

Turns a parsed Burnout 2 asset into a scene of gameplay concepts rather than
serialized structures, with every classification traced to executable evidence
through the knowledge graph.

    from semantics.explorer.build import build_scene
    scene = build_scene("RACECARS/CLASSIC/CLASSIC.RCX")

The vocabulary is not this package's. Roles are `OBJECT_GROUP_TAXONOMY.md` 2's
thirteen admitted categories, the defaults are
`EXPLORER_PRESENTATION_MODEL.md` 3.1's, and the central finding they rest on is
`SCENE_SEMANTICS.md` 1's: **a render object's role is the array it lives in.**

Dependencies run one way — this package reads `srcsdk` (codecs, meshes) and
`graph` (evidence), and neither knows it exists. The GUI reads this and holds
no format or semantic knowledge of its own.
"""

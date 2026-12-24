"""EXPLORE surface. Shared native graphics contracts for Qt presentation.

Only public SDK types and operations cross this adapter. Numeric projection,
clipping, material state, and source preparation keep their single SDK owner.
No Qt dependency, provider discovery, or renderer arithmetic lives here.
"""
from srcsdk.model.gsstate import (
    fragment_rgba32,
    blend_rgba32,
    sample_rgba32,
    sample_mip_rgba32,
    sample_stq_mip_rgba32,
    project_stq_uv16,
    round_texel_coordinates,
    round_texel_words,
    transparency,
    alpha_cutoff,
    alpha_test,
    depth_test,
)
from srcsdk.model.b2reflection import texture_coordinate as picture_coordinate
from srcsdk.model.vehiclelighting import (
    ProjectedVehicleVertex,
    VehicleVertex,
    FrontendReflectionPlan,
    FrontendReflectionFace,
    FRONTEND_FACE_WARPS,
    frontend_warp_strip,
    frontend_reflection_stq,
    retain_frontend_reflection_history,
    frontend_reflection_depth_destination,
    ObjectVehicleUniforms,
    MaterialUniforms,
    reflection_uv_vu1,
    reflection_stq_vu1,
)
from srcsdk.model.skylighting import (
    backdrop_sprite_plan,
    prepare_sky_submission,
    sky_component_strips,
    clip_sky_strip,
    initialize_sky_camera_headers,
    SkySubmission,
    sun_envmap_submission,
    SunEnvmapSubmission,
    finite_binary32,
)
from srcsdk.model.immediate import (
    clip_immediate_triangle,
)
from srcsdk.model.tracklighting import (
    clip_track_triangle,
    clip_normal_track_triangle,
)

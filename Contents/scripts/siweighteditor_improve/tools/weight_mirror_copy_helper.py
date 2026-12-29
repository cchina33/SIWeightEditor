# -*- coding: utf-8 -*-
"""ボーン・メッシュ・頂点選択すべてに対応する安全・高精度スキンウェイトミラーおよびコピー用ヘルパー（ファサード）。"""

try:
    from importlib import reload as _reload
except ImportError:
    from imp import reload as _reload

from .weight_mirror import surface_sampler
from .weight_mirror import mirror_copy_ops
from .weight_mirror import skeleton_remap
from .weight_mirror import vertex_clipboard

_reload(surface_sampler)
_reload(mirror_copy_ops)
_reload(skeleton_remap)
_reload(vertex_clipboard)

from .weight_mirror.surface_sampler import (
    WEIGHT_EPS,
    DUST_EPS,
    SNAP_TOL_DEFAULT,
    SEAM_TOL_DEFAULT,
    PLANE_AXIS_MAP,
    _mirror_point,
    _mirror_normal,
    _dot3,
    _dist_sq,
    _closest_point_barycentric_on_triangle,
    sample_polygon_barycentric_weights,
    _clean_and_normalize_weight_vector,
    _collect_full_skeleton_joints_from_seeds,
    _read_mesh_geometry_and_weights,
    _make_surface_sampler,
    _blend_weights_from_terms,
    _collect_selection_components_by_mesh,
    _get_selected_polygon_transforms,
    _ensure_influences_on_skin,
)
from .weight_mirror.mirror_copy_ops import (
    build_hybrid_mirror_joint_map,
    compute_precision_mirror_weights,
    compute_cross_mesh_copy_weights,
    _compute_mirror_center_from_pairs,
    _compute_mesh_mirror_center,
    _decide_bone_mirror_direction,
    execute_precision_weight_mirror,
    execute_safe_weight_copy,
)
from .weight_mirror.skeleton_remap import (
    _detect_common_char_prefix,
    _strip_char_prefix,
    _point_to_segment_dist_sq,
    _collect_skeleton_graph,
    _extract_active_joint_chains,
    _enumerate_skeleton_paths_of_length,
    _extract_name_diff_rule,
    _find_joint_by_short_name,
    infer_joint_remap_from_anchor,
    _collect_target_skeleton_for_mesh,
    auto_resolve_clipboard_joint_map,
)
from .weight_mirror.vertex_clipboard import (
    _VERTEX_CLIPBOARD_SYS_ATTR,
    _COMP_INDEX_RE,
    get_vertex_weight_clipboard,
    set_vertex_weight_clipboard,
    clear_vertex_weight_clipboard,
    _collect_ordered_selected_vertices,
    _cross3,
    _norm3,
    _build_bone_orthonormal_frame,
    _warp_source_positions_to_target,
    capture_selected_vertex_weights_clipboard,
    paste_vertex_weights_clipboard,
)

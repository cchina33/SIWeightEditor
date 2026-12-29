# -*- coding: utf-8 -*-
"""ジョイント値整理・Joint Orient・メッシュクリーンアップ・シーンクリーンアップ用ヘルパー（ファサード）。"""

try:
    from importlib import reload as _reload
except ImportError:
    from imp import reload as _reload

from .rig_cleanup import joint_common
from .rig_cleanup import pose_backup
from .rig_cleanup import keyframe_backup
from .rig_cleanup import joint_orient
from .rig_cleanup import scene_clean
from .rig_cleanup import skin_bind
from .rig_cleanup import unweighted_bind

_reload(joint_common)
_reload(pose_backup)
_reload(keyframe_backup)
_reload(joint_orient)
_reload(scene_clean)
_reload(skin_bind)
_reload(unweighted_bind)

from .rig_cleanup.joint_common import (
    EPSILON_ROT,
    EPSILON_SCALE,
    EPSILON_TRANS,
    _dag_depth,
    _get_orthonormal_rotation_matrix,
    _get_parent_rotation_matrix,
    _is_attr_editable,
    _set_joint_world_rot_to_orient,
    collect_target_joints,
    find_skin_clusters_for_joints,
    find_meshes_sharing_skeleton,
    snapshot_joints_transform,
    count_moved_joints,
    cleanup_orphaned_bind_poses,
    _has_attr_incoming_connection,
    _has_attr_locked,
    inspect_joints,
    normalize_joint_scales,
    freeze_joint_rotations_to_orient,
    _mul_mat4,
    _transpose_rot3_mat4,
    _euler_xyz_deg_to_mat4,
    compute_local_rotate_euler_from_matrices,
    build_opposite_joint_name_candidates,
    find_opposite_joint_in_list,
)
from .rig_cleanup.pose_backup import (
    POSE_BACKUP_SUBDIR,
    get_pose_backup_dir,
    _ensure_attr_unlocked_for_key,
    _collect_joint_key_times,
    export_joints_pose_json,
    break_and_unlock_joint_attrs,
    force_freeze_joints,
    _time_in_list,
    import_joints_pose_json,
    freeze_joints_with_pose_backup,
)
from .rig_cleanup.keyframe_backup import (
    _resolve_attr_anim_curve,
    _snapshot_single_attr_keyframes,
    snapshot_joints_keyframes_exact,
    _apply_attr_keyframe_snapshot,
    restore_joints_keyframes_exact,
    freeze_selected_bone_rotation_preserving_keyframes,
)
from .rig_cleanup.joint_orient import (
    execute_orient_joints,
    _capture_direct_children_world_state,
    _restore_direct_children_world_state,
    capture_joint_local_axis_snapshot,
    apply_joint_local_axis_delta,
    set_joint_orient_keeping_children,
    freeze_joint_transformations_keeping_children,
    bake_rotate_axis_to_orient_keeping_children,
    tweak_joint_orient_axis,
    _compute_maya_mirrored_joint_world_xform,
    _resolve_mirror_target_name_and_existing,
    mirror_selected_joints_only,
    toggle_local_axes_visibility,
)
from .rig_cleanup.scene_clean import (
    run_mesh_cleanup,
    scan_scene_cleanup_targets,
    run_scene_cleanup,
)
from .rig_cleanup.skin_bind import (
    _get_visible_mesh_shape_dag_for_bind,
    _get_skin_cluster_for_mesh_bind,
    _set_weights_without_norm_warning,
    _apply_vertex_weights_undoable,
    compute_mirrored_weights_for_targets,
    _mirror_weights_from_opposite_bones,
    _auto_bind_new_weights_preserving_existing,
    safe_bind_joints_to_meshes,
)
from .rig_cleanup.unweighted_bind import (
    _get_visible_mesh_dag_for_unweighted,
    _is_dag_visible,
    find_unweighted_meshes,
    list_scene_joints_hierarchy,
    bind_unweighted_meshes_to_joints,
)

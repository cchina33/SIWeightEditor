# -*- coding: utf-8 -*-
"""モデル＆ボーン修正用の JSON 退避・復元・補間・Combine 結合管理ファサード。"""

try:
    from importlib import reload as _reload
except ImportError:
    from imp import reload as _reload

from ...helpers.dag import get_visible_mesh_dag as _get_visible_mesh_dag
from . import storage
from . import restore_core
from . import combine_core

_reload(storage)
_reload(restore_core)
_reload(combine_core)

from .storage import (
    WEIGHT_EPSILON, DATA_DIR_NAME, LAST_JOINT_CACHE_FILENAME, MODEL_EDIT_PREFS_FILENAME, OLD_JSON_DIR_NAME, BACKUP_DIR_NAME, COMBINE_SUFFIX, MEMORY_RECORD_PREFIX, _get_memory_store, _get_weight_dirty_state, _get_weight_modified_listeners, is_memory_record_path, normalize_record_key, make_memory_record_key, get_memory_records, get_memory_payload, set_memory_payload, delete_memory_record, clear_memory_records, _get_reused_json_store, mark_reused_json_editing, unmark_reused_json_editing, get_reused_json_editing_info, clear_reused_json_editing, record_exists, load_record_payload, save_record_payload, _is_callback_owner_alive, _notify_weight_modified_listeners, register_weight_modified_listener, unregister_weight_modified_listener, mark_weights_modified, clear_weights_modified, is_weights_modified, get_weights_modified_reason, list_disk_json_backup_paths, has_any_disk_json_backup, find_disk_json_for_mesh, has_mesh_weights_changed_since_json, _active_storage_dir, _get_storage_dir, _get_last_joint_cache_path, _get_model_edit_prefs_path, load_model_edit_prefs, save_model_edit_prefs, apply_maya_symmetry_setting, _save_last_seed_joints, _load_last_seed_joints, _clear_last_seed_joints, _resolve_cached_joints, _is_hips_named_joint, _find_hips_joint_in_skeleton, _make_safe_filename, _make_legacy_safe_filename, _get_skin_cluster, archive_json_files_to_old, backup_json_files_to_timestamp_dir, reset_restored_records_to_editing, _get_scene_callback_id_store, unregister_model_edit_scene_callbacks, register_model_edit_scene_callbacks,
)
from .restore_core import (
    _safe_freeze_transform, _cleanup_unused_intermediate_shapes, _compute_barycentric_weights, _normalize_and_limit_weights, _format_frame_value, capture_mesh_skin_payload, export_mesh_skin_memory, export_mesh_skin_json, _resolve_existing_influences, _resolve_target_mesh_for_record, _has_reparentable_children, _detach_and_freeze_for_modeling, _compute_restored_weights_by_surface, _should_use_index_mode_for_auto, finish_modeling_and_restore,
)
from .combine_core import (
    make_combined_object_name, make_combined_json_filename, _get_mesh_shading_engines, _get_mesh_object_sets, _get_outliner_sibling_index, _resolve_non_combined_parent, combine_meshes_preserving_info, build_combined_skin_payload, combine_editing_meshes_and_json,
)

# -*- coding: utf-8 -*-
"""スキニング済みメッシュ＆ボーンの修正、ジョイント修正、メッシュ＆シーンクリーンアップ専用ウィンドウ（ファサード）。"""

import datetime as dt
import sys

from maya import cmds
from maya import OpenMayaUI as omui

try:
    from importlib import reload as _reload
except ImportError:
    from imp import reload as _reload

from .. import lang
from .. import qt
from . import rig_cleanup_helper
from . import unweighted_bind_window
from . import weight_mirror_copy_helper
from .unweighted_bone_bind import core as unweighted_bone_core
from .unweighted_bone_bind import collision_rig as unweighted_bone_collision_rig
from .unweighted_bone_bind import collision_window as unweighted_bone_collision_window
from .unweighted_bone_bind import window as unweighted_bone_window
from .helper_bone import weight_backup as helper_weight_backup
from .helper_bone import wire_controllers as helper_wire_controllers
from .helper_bone import elbow_rig as helper_elbow_rig
from .helper_bone import rig_json_io as helper_rig_json_io
from .helper_bone import helper_bone_tab
from .reference_weight import storage as ref_weight_storage
from .reference_weight import analyzer as ref_weight_analyzer
from .reference_weight import skeleton_builder as ref_weight_skeleton_builder
from .reference_weight import reference_weight_tab
from .model_edit import core as model_edit_core
from .model_edit import progress_dialog
from .model_edit import backface_window
from .model_edit import combine_window
from .model_edit import vertex_pos_ref
from .model_edit import vtx_check_backface_tab
from .model_edit import model_bone_tab
from .model_edit import bind_mirror_tab
from .model_edit import joint_edit_tab
from .model_edit import mesh_check_helper
from .model_edit import cleanup_tab
from .pose_model_edit import math_utils as pose_math_utils
from .pose_model_edit import storage as pose_storage
from .pose_model_edit import core as pose_core
from .pose_model_edit import pose_edit_tab

_reload(rig_cleanup_helper)
_reload(unweighted_bind_window)
_reload(weight_mirror_copy_helper)
_reload(unweighted_bone_core)
_reload(unweighted_bone_collision_rig)
_reload(unweighted_bone_collision_window)
_reload(unweighted_bone_window)
_reload(helper_weight_backup)
_reload(helper_wire_controllers)
_reload(helper_elbow_rig)
_reload(helper_rig_json_io)
_reload(helper_bone_tab)
_reload(ref_weight_storage)
_reload(ref_weight_analyzer)
_reload(ref_weight_skeleton_builder)
_reload(reference_weight_tab)
_reload(model_edit_core)
_reload(progress_dialog)
_reload(backface_window)
_reload(combine_window)
_reload(vertex_pos_ref)
_reload(vtx_check_backface_tab)
_reload(model_bone_tab)
_reload(bind_mirror_tab)
_reload(joint_edit_tab)
_reload(mesh_check_helper)
_reload(cleanup_tab)
_reload(pose_math_utils)
_reload(pose_storage)
_reload(pose_core)
_reload(pose_edit_tab)

from ..qt import *
from .model_edit.core import (
    WEIGHT_EPSILON,
    DATA_DIR_NAME,
    LAST_JOINT_CACHE_FILENAME,
    MODEL_EDIT_PREFS_FILENAME,
    OLD_JSON_DIR_NAME,
    BACKUP_DIR_NAME,
    COMBINE_SUFFIX,
    MEMORY_RECORD_PREFIX,
    is_memory_record_path,
    normalize_record_key,
    make_memory_record_key,
    get_memory_records,
    get_memory_payload,
    set_memory_payload,
    delete_memory_record,
    clear_memory_records,
    mark_reused_json_editing,
    unmark_reused_json_editing,
    get_reused_json_editing_info,
    clear_reused_json_editing,
    record_exists,
    load_record_payload,
    save_record_payload,
    register_weight_modified_listener,
    unregister_weight_modified_listener,
    mark_weights_modified,
    clear_weights_modified,
    is_weights_modified,
    get_weights_modified_reason,
    list_disk_json_backup_paths,
    has_any_disk_json_backup,
    find_disk_json_for_mesh,
    has_mesh_weights_changed_since_json,
    capture_mesh_skin_payload,
    export_mesh_skin_memory,
    _get_storage_dir,
    _get_last_joint_cache_path,
    load_model_edit_prefs,
    save_model_edit_prefs,
    apply_maya_symmetry_setting,
    _save_last_seed_joints,
    _load_last_seed_joints,
    _clear_last_seed_joints,
    _resolve_cached_joints,
    _is_hips_named_joint,
    _find_hips_joint_in_skeleton,
    _make_safe_filename,
    _make_legacy_safe_filename,
    _get_visible_mesh_dag,
    _get_skin_cluster,
    _safe_freeze_transform,
    _cleanup_unused_intermediate_shapes,
    _compute_barycentric_weights,
    _normalize_and_limit_weights,
    _format_frame_value,
    export_mesh_skin_json,
    _resolve_existing_influences,
    _resolve_target_mesh_for_record,
    _detach_and_freeze_for_modeling,
    _compute_restored_weights_by_surface,
    finish_modeling_and_restore,
    make_combined_object_name,
    make_combined_json_filename,
    combine_meshes_preserving_info,
    build_combined_skin_payload,
    archive_json_files_to_old,
    backup_json_files_to_timestamp_dir,
    reset_restored_records_to_editing,
    register_model_edit_scene_callbacks,
    unregister_model_edit_scene_callbacks,
    combine_editing_meshes_and_json,
)
from .model_edit.progress_dialog import (
    ModelEditProgressDialog,
    ToolboxStartupSplash,
    format_duration_mmss,
    estimate_remaining_seconds,
)
from .model_edit.combine_window import CombineModelEditWindow
from .model_edit.model_bone_tab import ModelBoneTabMixin
from .model_edit.vtx_check_backface_tab import VtxCheckBackfaceTabMixin
from .model_edit.bind_mirror_tab import BindMirrorTabMixin
from .model_edit.joint_edit_tab import JointEditTabMixin
from .model_edit.cleanup_tab import CleanupTabMixin
from .pose_model_edit.storage import (
    POSE_DATA_DIR_NAME,
    POSE_MEMORY_PREFIX,
    RECORD_ID_ATTR,
    BACKUP_FOR_ID_ATTR,
    BACKUP_GROUP_NAME,
    _get_pose_storage_dir,
    active_pose_storage_dir,
    is_pose_memory_path,
    get_pose_memory_records,
    clear_pose_memory_records,
    list_all_pose_records,
    register_scene_callbacks as register_pose_scene_callbacks,
    unregister_scene_callbacks as unregister_pose_scene_callbacks,
    sync_pose_record_with_scene,
)
from .pose_model_edit.core import (
    detect_other_deformers,
    check_bind_pose_mismatch,
    check_bind_pose_mismatches_for_meshes,
    check_base_joint_pose_drift,
    check_pose_symmetry,
    start_pose_edit_for_mesh,
    start_pose_edit_for_meshes,
    prepare_pose_inverse_restore,
    commit_pose_inverse_restore,
    finish_pose_edit_and_restore,
    discard_pose_edit_and_restore,
)
from .pose_model_edit.pose_edit_tab import PoseEditTabMixin
from .helper_bone.helper_bone_tab import HelperBoneTabMixin
from .reference_weight.reference_weight_tab import ReferenceWeightTabMixin


from .model_edit import window_tabs
_reload(window_tabs)
from .model_edit.window_tabs import (
    TAB_VISIBILITY,
    TAB_PHASE_MAP,
    ModelEditLogWindow,
    _notify_startup_splash,
    ModelEditTabManagerMixin,
)


class ModelEditWindow(
    ModelEditTabManagerMixin,
    ModelBoneTabMixin,
    VtxCheckBackfaceTabMixin,
    PoseEditTabMixin,
    BindMirrorTabMixin,
    ReferenceWeightTabMixin,
    HelperBoneTabMixin,
    JointEditTabMixin,
    CleanupTabMixin,
    qt.DockWindow,
):
    """スキニング済みメッシュ＆ボーン修正・ジョイント修正・クリーンアップ専用ウィンドウ。"""

    WINDOW_TITLE = "Rig & Model Toolbox - SIWeightEditor Improve"
    WINDOW_OBJECT_NAME = "SIWeightEditorImproveModelEditWindow"
    WORKSPACE_CONTROL_NAME = WINDOW_OBJECT_NAME + "WorkspaceControl"

    def __init__(self, editor_window=None, startup_splash=None):
        super(ModelEditWindow, self).__init__(parent=qt.get_maya_window())
        self.editor = editor_window
        self._closed_flag = False
        _init_prefs = load_model_edit_prefs()
        self._dockable_pref = bool(_init_prefs.get("dockable", False))
        self._work_phase = str(_init_prefs.get("work_phase", "all")).lower()
        if self._work_phase not in ("all", "model_rig", "weight"):
            self._work_phase = "all"
        self.setWindowTitle(
            lang.Lang(
                en="Rig & Model Toolbox - SIWeightEditor Improve",
                ja=u"リグ＆モデル ツールボックス - SIWeightEditor Improve",
            ).output()
        )
        self.setObjectName(self.WINDOW_OBJECT_NAME)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(650, 645)

        self._records = []
        self._pose_records = []
        self._log_entries = []
        self._saved_frame = None
        self._cached_joints = _load_last_seed_joints()
        self._weight_copy_src_mesh = None
        self._radius_syncing = False
        self._radius_undo_open = False
        self._radius_script_job_id = None
        self._lra_syncing = False
        self._lra_undo_open = False
        self._lra_drag_snapshot = None
        self._lra_tool_active = False
        self._lra_skinned_warned_joints = set()
        self.log_window = None
        self.unweighted_bind_window = None
        self.unweighted_bone_bind_window = None
        self.combine_window = None
        self.backface_window = None
        self._init_ui(startup_splash=startup_splash)
        _notify_startup_splash(
            startup_splash,
            0.78,
            lang.Lang(
                en="Loading weight backup records...",
                ja=u"ウェイトバックアップ一覧を読み込み中...",
            ).output(),
        )
        self._update_cached_joint_ui()
        self.reload_record_list()
        _notify_startup_splash(
            startup_splash,
            0.88,
            lang.Lang(
                en="Loading pose adjustment records...",
                ja=u"ポーズ修正レコードを読み込み中...",
            ).output(),
        )
        self.reload_pose_record_list()
        _notify_startup_splash(
            startup_splash,
            0.95,
            lang.Lang(
                en="Synchronizing joints and selection...",
                ja=u"ジョイント・選択状態を同期中...",
            ).output(),
        )
        register_model_edit_scene_callbacks(on_scene_opened=self._on_model_edit_scene_opened)
        register_pose_scene_callbacks(on_scene_changed=self._on_pose_edit_scene_changed)
        self._weight_mod_listener = self._update_memory_only_checkbox_state
        register_weight_modified_listener(self._weight_mod_listener)
        self._pose_weight_mod_listener = self._update_pose_memory_only_checkbox_state
        register_weight_modified_listener(self._pose_weight_mod_listener)
        self._install_radius_selection_job()
        self._sync_radius_from_selection()
        self._sync_lra_from_selection()
        if hasattr(self, "_update_joint_session_banner"):
            self._update_joint_session_banner()

    def _init_ui(self, startup_splash=None):
        central = QWidget(self)
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(6)

        # 上部：作業フェーズ切替バー（すべて / モデル・リグ修正 / ウェイト作業）
        phase_row = QHBoxLayout()
        phase_row.setContentsMargins(0, 0, 0, 0)
        phase_row.setSpacing(4)

        phase_lbl = QLabel(lang.Lang(en="Phase:", ja=u"作業フェーズ:").output())
        phase_lbl.setStyleSheet("color: #c2c8d4; font-weight: bold;")
        phase_row.addWidget(phase_lbl, 0)

        self.phase_all_but = QPushButton(lang.Lang(en="All", ja=u"すべて").output())
        self.phase_model_but = QPushButton(lang.Lang(en="Model / Rig Edit", ja=u"モデル・リグ修正").output())
        self.phase_weight_but = QPushButton(lang.Lang(en="Weight Work", ja=u"ウェイト作業").output())

        self._phase_buttons = {
            "all": self.phase_all_but,
            "model_rig": self.phase_model_but,
            "weight": self.phase_weight_but,
        }
        self._phase_button_group = QButtonGroup(self)
        self._phase_button_group.setExclusive(True)
        for p_key, p_btn in (
            ("all", self.phase_all_but),
            ("model_rig", self.phase_model_but),
            ("weight", self.phase_weight_but),
        ):
            p_btn.setCheckable(True)
            p_btn.setFixedHeight(25)
            p_btn.clicked.connect(lambda _checked=False, k=p_key: self.set_work_phase(k, save_pref=True, show_status=True))
            self._phase_button_group.addButton(p_btn)
            phase_row.addWidget(p_btn, 0)

        self.phase_info_label = QLabel("")
        self.phase_info_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.phase_info_label.setFixedHeight(25)
        self.phase_info_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.phase_info_label.setStyleSheet("color: #aeb6c4; font-size: 11px; padding-right: 2px;")
        phase_row.addWidget(self.phase_info_label, 1)
        main_layout.addLayout(phase_row)

        self.tabs = QTabWidget(self)
        self.tabs.setMovable(True)
        self._tab_order = []
        self._default_tab_order = []
        self._tab_entries = {}
        self._tab_visibility = dict(TAB_VISIBILITY)
        self._reordering_tabs = False

        tab_builders = [
            (
                "model_bone",
                self._build_model_bone_tab,
                lang.Lang(en="Model / Bone Edit", ja=u"モデル / ボーン修正").output(),
            ),
            (
                "pose_edit",
                self._build_pose_edit_tab,
                lang.Lang(en="Pose Model Edit", ja=u"ポーズモデル修正").output(),
            ),
            (
                "cleanup",
                self._build_cleanup_tab,
                lang.Lang(en="Mesh / Scene Cleanup", ja=u"メッシュ / シーンクリーンアップ").output(),
            ),
            (
                "joint_orient",
                self._build_joint_orient_tab,
                lang.Lang(en="Joint Edit", ja=u"ジョイント修正").output(),
            ),
            (
                "helper_bone",
                self._build_helper_bone_tab,
                lang.Lang(en="Helper Bone", ja=u"補助ボーン").output(),
            ),
            (
                "vtx_check_backface",
                self._build_vtx_check_backface_tab,
                lang.Lang(en="0F Vtx Check / Backface", ja=u"0F 頂点チェック / 裏面作成").output(),
            ),
            (
                "bind_skin",
                self._build_bind_skin_tab,
                lang.Lang(en="Bind", ja=u"バインド").output(),
            ),
            (
                "bind_mirror",
                self._build_bind_mirror_tab,
                lang.Lang(en="Mirror / Copy / Paste", ja=u"ミラー / コピー / 頂点貼付").output(),
            ),
            (
                "weight_analyzer",
                self._build_weight_analyzer_tab,
                lang.Lang(en="Analyze / Saved Weights", ja=u"解析 / 保存ウェイト").output(),
            ),
        ]
        self._default_tab_order = [k for k, _fn, _lbl in tab_builders]
        builder_map = {k: (fn, lbl) for k, fn, lbl in tab_builders}
        resolved_order = self._resolve_initial_tab_order(self._default_tab_order)

        total_tabs = max(1, len(resolved_order))
        for idx, tab_key in enumerate(resolved_order):
            builder_fn, label = builder_map[tab_key]
            step_ratio = 0.24 + (0.48 * float(idx) / float(total_tabs))
            _notify_startup_splash(
                startup_splash,
                step_ratio,
                lang.Lang(
                    en="Building UI: {0}...",
                    ja=u"UI を構築中: {0}...",
                ).output().format(label),
            )
            widget = builder_fn()
            self._tab_order.append(tab_key)
            self._tab_entries[tab_key] = {
                "widget": widget,
                "label": label,
                "phase": TAB_PHASE_MAP.get(tab_key, "model_rig"),
            }
            self.tabs.addTab(widget, label)

        _notify_startup_splash(
            startup_splash,
            0.73,
            lang.Lang(
                en="Applying tab layout...",
                ja=u"タブ表示設定を適用中...",
            ).output(),
        )

        tab_bar = self.tabs.tabBar()
        tab_bar.setContextMenuPolicy(Qt.CustomContextMenu)
        tab_bar.customContextMenuRequested.connect(self._on_tab_bar_context_menu)
        tab_bar.tabMoved.connect(self._on_tab_moved)
        self.tabs.currentChanged.connect(self._on_toolbox_tab_changed)

        self._tab_visibility = self._resolve_initial_tab_visibility()
        self._update_phase_bar_ui()
        self.apply_tab_visibility(self._tab_visibility)
        main_layout.addWidget(self.tabs, 1)

        # 全タブ共通の 1 行ステータス欄・タブ表示設定・Dock Enable・詳細ログボタン
        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(6)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(False)
        self.status_label.setFixedHeight(26)
        self.status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        qt.change_button_color(self.status_label, textColor=[150, 230, 160], bgColor=[42, 44, 48])
        self.status_label.setMargin(4)
        status_row.addWidget(self.status_label, 1)

        self.tab_visibility_but = QPushButton(
            lang.Lang(en="Tabs", ja=u"タブ表示").output()
        )
        self.tab_visibility_but.setFixedHeight(26)
        self.tab_visibility_but.setMinimumWidth(86)
        self.tab_visibility_but.setToolTip(
            lang.Lang(
                en=(
                    "Show or hide individual tabs, or reset tab order.\n"
                    "Drag tab headers to reorder them, or right-click a tab header to hide it.\n"
                    "Visibility and tab order are saved automatically."
                ),
                ja=(
                    u"必要なタブだけを表示し、不要なタブを非表示にできます。\n"
                    u"タブの見出しをドラッグ＆ドロップで自由に並び替えでき、右クリックから非表示も可能です。\n"
                    u"表示設定と並び順は自動保存され、次回起動時も引き継がれます。"
                ),
            ).output()
        )
        self.tab_visibility_but.clicked.connect(self._show_tab_visibility_menu)
        self._update_tab_visibility_button_label()
        status_row.addWidget(self.tab_visibility_but, 0)

        self.docking_but = QPushButton(
            lang.Lang(en="Dock Enable", ja=u"Dock Enable").output()
        )
        self.docking_but.setCheckable(True)
        self.docking_but.setChecked(self._dockable_pref)
        self.docking_but.setFixedHeight(26)
        self.docking_but.setMinimumWidth(94)
        self.docking_but.setToolTip(
            lang.Lang(
                en=(
                    "Toggle docking to Maya UI (Default: OFF).\n"
                    "ON: Drag the window to dock it into Maya's UI.\n"
                    "OFF: Floating window only (prevents unintended docking)."
                ),
                ja=(
                    u"Maya UI へのドッキング有効 / 無効を切り替えます（既定: OFF）。\n"
                    u"ON：ウィンドウをドラッグして Maya UI へドッキングできます。\n"
                    u"OFF：通常ウィンドウとして表示し、意図しないドッキングを防止します。"
                ),
            ).output()
        )
        self._update_dock_button_style(self._dockable_pref)
        self.docking_but.clicked.connect(self.toggle_dockable)
        status_row.addWidget(self.docking_but, 0)

        self.open_log_but = QPushButton(lang.Lang(en="Log (0)", ja=u"ログ表示 (0)").output())
        self.open_log_but.setFixedHeight(26)
        self.open_log_but.setMinimumWidth(96)
        self.open_log_but.clicked.connect(self.open_log_window)
        status_row.addWidget(self.open_log_but, 0)
        main_layout.addLayout(status_row)

    def _update_dock_button_style(self, enabled):
        """Dock Enable トグルボタンの配色を ON / OFF 状態に合わせて更新する。"""
        if not hasattr(self, "docking_but"):
            return
        if enabled:
            qt.change_button_color(self.docking_but, textColor=[255, 255, 255], bgColor=[56, 120, 168])
        else:
            qt.change_button_color(self.docking_but, textColor=[210, 214, 222], bgColor=[66, 70, 78])

    def toggle_dockable(self):
        """Maya UI へのドッキング有効 / 無効を保存し、現在のタブを維持したまま安全に再表示する。"""
        new_dockable = bool(self.docking_but.isChecked())
        self._dockable_pref = new_dockable
        save_model_edit_prefs({"dockable": new_dockable})
        self._update_dock_button_style(new_dockable)

        editor_ref = self.editor
        cur_tab_key = self.get_current_tab_key()
        cur_w = max(480, int(self.width()))
        cur_h = max(420, int(self.height()))

        def _reopen():
            show_model_edit_window(
                editor_window=editor_ref,
                active_tab_key=cur_tab_key,
                width=cur_w,
                height=cur_h,
                force_dockable=new_dockable,
            )

        is_batch = False
        try:
            is_batch = bool(cmds.about(batch=True))
        except Exception:
            is_batch = False

        if is_batch:
            _reopen()
        else:
            cmds.evalDeferred(_reopen)

    def _cleanup_resources(self):
        """ウィンドウ閉鎖時（通常 / ドッキング両方）の内部リソースを重複なく 1 回だけ解放する。"""
        if getattr(self, "_closed_flag", False):
            return
        self._closed_flag = True
        if self._radius_undo_open:
            try:
                cmds.undoInfo(closeChunk=True)
            except Exception:
                pass
            self._radius_undo_open = False
        if self._lra_undo_open:
            try:
                cmds.undoInfo(closeChunk=True)
            except Exception:
                pass
            self._lra_undo_open = False
            self._lra_drag_snapshot = None
        self._remove_radius_selection_job()
        if getattr(self, "_weight_mod_listener", None) is not None:
            try:
                unregister_weight_modified_listener(self._weight_mod_listener)
            except Exception:
                pass
            self._weight_mod_listener = None
        if getattr(self, "_pose_weight_mod_listener", None) is not None:
            try:
                unregister_weight_modified_listener(self._pose_weight_mod_listener)
            except Exception:
                pass
            self._pose_weight_mod_listener = None
        try:
            unregister_model_edit_scene_callbacks()
        except Exception:
            pass
        try:
            unregister_pose_scene_callbacks()
        except Exception:
            pass
        if self.log_window is not None:
            try:
                self.log_window.close()
            except Exception:
                pass
            self.log_window = None
        if self.unweighted_bind_window is not None:
            try:
                self.unweighted_bind_window.close()
            except Exception:
                pass
            self.unweighted_bind_window = None
        if getattr(self, "unweighted_bone_bind_window", None) is not None:
            try:
                self.unweighted_bone_bind_window.close()
            except Exception:
                pass
            self.unweighted_bone_bind_window = None
        if self.combine_window is not None:
            try:
                self.combine_window.close()
            except Exception:
                pass
            self.combine_window = None
        if getattr(self, "backface_window", None) is not None:
            try:
                self.backface_window.close()
            except Exception:
                pass
            self.backface_window = None
        if self.editor is not None and getattr(self.editor, "model_edit_window", None) is self:
            self.editor.model_edit_window = None
        if getattr(sys, "_siwe_active_model_edit_window", None) is self:
            setattr(sys, "_siwe_active_model_edit_window", None)

    def _on_toolbox_tab_changed(self, _index=None):
        """タブ切替時にポーズモデル修正／モデル修正の一覧とフレーム表示を最新状態へ同期する。"""
        if getattr(self, "_closed_flag", False) or getattr(self, "_reordering_tabs", False):
            return
        cur_key = self.get_current_tab_key()
        if cur_key == "pose_edit":
            try:
                self.reload_pose_record_list(preserve_selection=True)
            except Exception:
                pass
        elif cur_key == "model_bone":
            try:
                self.reload_record_list()
            except Exception:
                pass
        elif cur_key == "helper_bone":
            try:
                self.refresh_helper_bone_tab()
            except Exception:
                pass

    def _on_pose_edit_scene_changed(self):
        """シーン開き直し・新規シーン作成時にポーズモデル修正の一覧ステータスを自動更新する。"""
        if getattr(self, "_closed_flag", False):
            return
        try:
            if hasattr(qt, "shiboken") and not qt.shiboken.isValid(self):
                return
        except Exception:
            return
        try:
            self.reload_pose_record_list()
        except Exception:
            pass

    def _on_model_edit_scene_opened(self, updated_count=0):
        """シーン開き直し時に復元済みレコードを修正中へ戻したうえで一覧を更新する。"""
        if getattr(self, "_closed_flag", False):
            return
        try:
            if hasattr(qt, "shiboken") and not qt.shiboken.isValid(self):
                return
        except Exception:
            return
        try:
            self.reload_record_list()
            self.reload_pose_record_list()
            self._update_memory_only_checkbox_state()
            if updated_count and updated_count > 0:
                self._set_status(
                    lang.Lang(
                        en="Scene reopened: reset {0} restored record(s) back to Editing.",
                        ja=u"シーン開き直しを検知：{0} 件の記録を「修正中」へ戻しました。",
                    ).output().format(updated_count),
                    error=False,
                )
        except Exception:
            pass

    def closeEvent(self, event):
        self._cleanup_resources()
        if event is not None:
            super(ModelEditWindow, self).closeEvent(event)

    def dockCloseEventTriggered(self):
        self._cleanup_resources()

    def _update_log_button_label(self):
        cnt = len(self._log_entries)
        self.open_log_but.setText(
            lang.Lang(en="Log ({0})", ja=u"ログ表示 ({0})").output().format(cnt)
        )

    def open_log_window(self):
        """詳細ログを表示する別ウィンドウを開く（既に開いていれば前面へ表示する）。"""
        if self.log_window is not None:
            try:
                self.log_window.show()
                self.log_window.raise_()
                self.log_window.activateWindow()
                return
            except Exception:
                self.log_window = None

        self.log_window = ModelEditLogWindow(self)
        self.log_window.set_entries(self._log_entries)
        self.log_window.show()

    def clear_log_entries(self):
        """保持しているログ履歴をクリアする。"""
        self._log_entries = []
        self._update_log_button_label()

    def _set_status(self, message, error=False, detail=None):
        """下部 1 行バーへ簡潔な状態を表示し、詳細履歴をログウィンドウへ記録する。"""
        single_line = message.replace("\r", " ").replace("\n", " ")
        self.status_label.setText(single_line)
        self.status_label.setToolTip(detail if detail else message)
        if error:
            qt.change_button_color(self.status_label, textColor=[255, 145, 95], bgColor=[54, 40, 38])
        else:
            qt.change_button_color(self.status_label, textColor=[155, 235, 165], bgColor=[40, 48, 42])

        timestamp = dt.datetime.now().strftime("%H:%M:%S")
        level = "ERR" if error else "OK"
        entry = "[{0}] [{1}] {2}".format(timestamp, level, message)
        if detail:
            entry += "\n" + detail
        self._log_entries.append(entry)
        self._update_log_button_label()
        if self.log_window is not None:
            try:
                self.log_window.append_entry(entry)
            except Exception:
                self.log_window = None

    def _get_selected_polygon_transforms(self):
        """ビューポート選択（オブジェクトまたはコンポーネント）から対象メッシュのトランスフォーム一覧を返す。"""
        selection = cmds.ls(sl=True, long=True) or []
        meshes = []
        for item in selection:
            node = item.split(".")[0]
            if not cmds.objExists(node):
                continue
            node_type = cmds.nodeType(node)
            if node_type == "mesh":
                parents = cmds.listRelatives(node, parent=True, fullPath=True) or []
                if parents and parents[0] not in meshes:
                    meshes.append(parents[0])
            elif node_type == "transform":
                shapes = cmds.listRelatives(node, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
                if shapes and node not in meshes:
                    meshes.append(node)
        return meshes

    def _confirm_skinned_joints_edit(self, joints):
        """修正対象のジョイントがスキニング接続中であればユーザーへ確認ダイアログを出す。"""
        active_skins = rig_cleanup_helper.find_skin_clusters_for_joints(joints)
        if not active_skins:
            return True
        ans = QMessageBox.warning(
            self,
            "SIWeightEditor Improve",
            lang.Lang(
                en="Target joints are currently bound to {0} skinCluster(s).\nModifying joint transforms/orient while bound can deform the mesh.\nIt is recommended to unbind via Tab 1 (Step 1) first.\n\nContinue anyway?",
                ja=u"対象ジョイントは現在 {0} 個のスキンクラスタへバインドされています。\nバインドしたまま回転・スケール・Joint Orient を変更するとメッシュが崩れる可能性があります。\n先に「モデル / ボーン修正」タブのステップ 1 で記録・解除することを推奨します。\n\nこのまま続行しますか？",
            ).output().format(len(active_skins)),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return ans == QMessageBox.Yes




_ACTIVE_MODEL_EDIT_WINDOW = None


def _set_active_model_edit_window(win):
    """現在稼働中の ModelEditWindow 参照をリロード耐性のある sys 属性へ保持する。"""
    global _ACTIVE_MODEL_EDIT_WINDOW
    _ACTIVE_MODEL_EDIT_WINDOW = win
    setattr(sys, "_siwe_active_model_edit_window", win)
    return win


def get_active_model_edit_window():
    """現在開いていて有効な ModelEditWindow インスタンスを返す（未起動・閉鎖済なら None）。"""
    candidates = []
    sys_win = getattr(sys, "_siwe_active_model_edit_window", None)
    if sys_win is not None:
        candidates.append(sys_win)
    if _ACTIVE_MODEL_EDIT_WINDOW is not None and _ACTIVE_MODEL_EDIT_WINDOW is not sys_win:
        candidates.append(_ACTIVE_MODEL_EDIT_WINDOW)
    try:
        for widget in list(QApplication.topLevelWidgets() or []):
            if (
                widget.__class__.__name__ == "ModelEditWindow"
                or widget.objectName() == ModelEditWindow.WINDOW_OBJECT_NAME
            ):
                if widget not in candidates:
                    candidates.append(widget)
    except Exception:
        pass

    for win in candidates:
        try:
            if hasattr(qt, "shiboken") and not qt.shiboken.isValid(win):
                continue
            if getattr(win, "_closed_flag", False):
                continue
            if getattr(win, "_is_workspace_docked", False):
                ws_ctrl = getattr(win, "WORKSPACE_CONTROL_NAME", ModelEditWindow.WORKSPACE_CONTROL_NAME)
                if cmds.workspaceControl(ws_ctrl, exists=True):
                    return win
                continue
            if win.isVisible():
                return win
        except Exception:
            continue
    return None


def close_existing_model_edit_windows(editor_window=None):
    """既存の ModelEditWindow および残存 workspaceControl を安全にすべて閉じる。"""
    candidates = []
    sys_win = getattr(sys, "_siwe_active_model_edit_window", None)
    if sys_win is not None:
        candidates.append(sys_win)
    if _ACTIVE_MODEL_EDIT_WINDOW is not None:
        candidates.append(_ACTIVE_MODEL_EDIT_WINDOW)
    _set_active_model_edit_window(None)
    if editor_window is not None:
        ew = getattr(editor_window, "model_edit_window", None)
        if ew is not None:
            candidates.append(ew)
            editor_window.model_edit_window = None
    try:
        for widget in list(QApplication.topLevelWidgets() or []):
            if (
                widget.__class__.__name__ == "ModelEditWindow"
                or widget.objectName() == ModelEditWindow.WINDOW_OBJECT_NAME
            ):
                candidates.append(widget)
    except Exception:
        pass

    seen = set()
    for win in candidates:
        if id(win) in seen:
            continue
        seen.add(id(win))
        try:
            if hasattr(qt, "shiboken") and not qt.shiboken.isValid(win):
                continue
        except Exception:
            pass
        try:
            if hasattr(win, "_cleanup_resources"):
                win._cleanup_resources()
            # ドッキング中は workspaceControl の deleteUI へ C++ 破棄を 1 回だけ委ねる
            if not getattr(win, "_is_workspace_docked", False):
                win.close()
        except Exception:
            pass

    ws_ctrl = ModelEditWindow.WORKSPACE_CONTROL_NAME
    try:
        if cmds.workspaceControl(ws_ctrl, exists=True):
            cmds.deleteUI(ws_ctrl)
    except Exception:
        pass


def show_model_edit_window(
    editor_window=None,
    active_tab_key=None,
    width=None,
    height=None,
    force_dockable=None,
    startup_splash=None,
    show_splash=True,
):
    """設定（既定: 非ドッキング）に応じて ModelEditWindow をドッキング可能 / 非ドッキングで開く。"""
    global _ACTIVE_MODEL_EDIT_WINDOW
    splash = startup_splash
    if splash is None and show_splash:
        try:
            is_batch = bool(cmds.about(batch=True))
        except Exception:
            is_batch = False
        if not is_batch:
            try:
                splash = ToolboxStartupSplash(parent=editor_window)
                splash.open_splash(
                    lang.Lang(
                        en="Initializing toolbox window...",
                        ja=u"ウィンドウを準備中...",
                    ).output()
                )
                splash.update_step(0.18)
            except Exception:
                splash = None

    try:
        dockable = (
            bool(force_dockable)
            if force_dockable is not None
            else bool(load_model_edit_prefs().get("dockable", False))
        )
        close_existing_model_edit_windows(editor_window=editor_window)

        win = ModelEditWindow(editor_window, startup_splash=splash)
        _set_active_model_edit_window(win)
        if editor_window is not None:
            editor_window.model_edit_window = win

        target_w = int(width) if width is not None else 650
        target_h = int(height) if height is not None else 645
        win.resize(target_w, target_h)
        if active_tab_key:
            win.select_tab_by_key(active_tab_key)

        if hasattr(win, "docking_but"):
            win.docking_but.blockSignals(True)
            try:
                win.docking_but.setChecked(dockable)
                win._update_dock_button_style(dockable)
            finally:
                win.docking_but.blockSignals(False)

        _notify_startup_splash(
            splash,
            0.99,
            lang.Lang(
                en="Opening window...",
                ja=u"ウィンドウを表示中...",
            ).output(),
        )

        if dockable and hasattr(cmds, "workspaceControl"):
            ui_script = (
                "import siweighteditor_improve.tools.model_edit_window as _mew;"
                "_mew.restoration_model_edit_workspacecontrol()"
            )
            close_cb = (
                "import siweighteditor_improve.tools.model_edit_window as _mew;"
                "_mew._on_model_edit_workspace_closed()"
            )
            qt.embed_widget_in_workspace_control(
                win,
                workspace_control_name=ModelEditWindow.WORKSPACE_CONTROL_NAME,
                label=win.windowTitle(),
                width=target_w,
                height=target_h,
                ui_script=ui_script,
                close_callback=close_cb,
            )
        else:
            win._is_workspace_docked = False
            win.setAttribute(Qt.WA_DeleteOnClose, True)
            win.setWindowFlags(Qt.Window)
            QMainWindow.show(win)
            qt.attach_maya_window_owner(win)
            try:
                win.raise_()
                win.activateWindow()
            except Exception:
                pass
        return win
    finally:
        if splash is not None:
            try:
                if hasattr(splash, "finish_and_close"):
                    splash.finish_and_close()
            except Exception:
                pass


def _on_model_edit_workspace_closed():
    """workspaceControl が閉じられた際に ModelEditWindow の内部リソースを安全に解放する。"""
    win = getattr(sys, "_siwe_active_model_edit_window", None) or _ACTIVE_MODEL_EDIT_WINDOW
    _set_active_model_edit_window(None)
    if win is not None:
        try:
            win.dockCloseEventTriggered()
        except Exception:
            pass


def restoration_model_edit_workspacecontrol():
    """Maya ワークスペース復元時に ModelEditWindow を workspaceControl へ再接続する。"""
    editor_ref = None
    try:
        from ..editor import state as editor_state
        editor_ref = editor_state.WINDOW
    except Exception:
        editor_ref = None

    win = ModelEditWindow(editor_ref)
    _set_active_model_edit_window(win)
    if editor_ref is not None:
        editor_ref.model_edit_window = win

    qt.attach_widget_to_current_workspace_control(win)
    return win

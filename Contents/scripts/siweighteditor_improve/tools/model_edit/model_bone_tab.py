# -*- coding: utf-8 -*-
"""モデル / ボーン修正タブ（ウェイト保持・JSON 退避＆再バインド復元）の UI とハンドラ。"""

import contextlib
import json
import os

from maya import OpenMayaUI as omui
from maya import cmds
from maya import mel

from ... import lang
from ... import qt
from ...qt import *
from .. import rig_cleanup_helper
from . import backface_window
from . import combine_window
from . import core
from . import progress_dialog
from . import vertex_pos_ref
from .core import (
    LAST_JOINT_CACHE_FILENAME,
    MODEL_EDIT_PREFS_FILENAME,
    _active_storage_dir as _get_storage_dir,
    _clear_last_seed_joints,
    _detach_and_freeze_for_modeling,
    _find_hips_joint_in_skeleton,
    _format_frame_value,
    _get_skin_cluster,
    _is_hips_named_joint,
    _resolve_cached_joints,
    _resolve_target_mesh_for_record,
    _save_last_seed_joints,
    apply_maya_symmetry_setting,
    archive_json_files_to_old,
    backup_json_files_to_timestamp_dir,
    clear_weights_modified,
    delete_memory_record,
    export_mesh_skin_json,
    export_mesh_skin_memory,
    find_disk_json_for_mesh,
    finish_modeling_and_restore,
    get_memory_records,
    get_reused_json_editing_info,
    has_any_disk_json_backup,
    has_mesh_weights_changed_since_json,
    is_memory_record_path,
    is_weights_modified,
    load_model_edit_prefs,
    load_record_payload,
    mark_reused_json_editing,
    mark_weights_modified,
    normalize_record_key,
    save_model_edit_prefs,
    save_record_payload,
    unmark_reused_json_editing,
)

try:
    from importlib import reload as _reload
except ImportError:
    from imp import reload as _reload

from . import model_bone_ops
from . import model_bone_restore_ops

_reload(model_bone_ops)
_reload(model_bone_restore_ops)

from .model_bone_ops import ModelBoneOpsMixin
from .model_bone_restore_ops import ModelBoneRestoreOpsMixin


class ModelBoneTabMixin(ModelBoneOpsMixin, ModelBoneRestoreOpsMixin):
    """モデル / ボーン修正タブの UI 構築とイベント処理を提供する Mixin。"""

    def _build_model_bone_tab(self):
        outer = QWidget(self)
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        tab = QWidget(scroll)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        scroll.setWidget(tab)
        outer_layout.addWidget(scroll)

        guide_label = QLabel(
            lang.Lang(
                en="Safely edit skinned meshes (verts/edges) AND bone positions while preserving weights via JSON.",
                ja=u"メッシュ（頂点移動・エッジ追加/削除）だけでなくボーン位置の変更にも対応します。\nJSON へ記録・解除してから自由にモデルやジョイントを修正し、完了後に新ボーン位置で再バインド＆ウェイト復元を行います。",
            ).output()
        )
        guide_label.setWordWrap(True)
        qt.change_button_color(guide_label, textColor=[220, 220, 220], bgColor=[50, 52, 58])
        guide_label.setMargin(6)
        layout.addWidget(guide_label)

        # ステップ：修正開始
        step1_box = QGroupBox(
            lang.Lang(
                en="Step 1 : Start Editing (Record JSON -> Freeze & Unbind)",
                ja=u"ステップ 1：修正開始（JSON 記録 → フリーズ・ヒストリ削除・バインド解除）",
            ).output()
        )
        step1_layout = QVBoxLayout(step1_box)
        step1_layout.setSpacing(4)

        frame_row = QHBoxLayout()
        frame_row.setContentsMargins(0, 0, 0, 0)
        frame_row.setSpacing(6)

        self.restore_frame_chk = QCheckBox(
            lang.Lang(
                en="Move to frame",
                ja=u"修正時は",
            ).output()
        )
        self.restore_frame_chk.setChecked(True)
        frame_row.addWidget(self.restore_frame_chk)

        self.edit_frame_spin = QSpinBox(self)
        self.edit_frame_spin.setRange(-100000, 100000)
        self.edit_frame_spin.setValue(0)
        self.edit_frame_spin.setMaximumWidth(72)
        self.edit_frame_spin.setToolTip(
            lang.Lang(
                en="Frame used while modifying mesh/bones (default: 0)",
                ja=u"モデリング・ボーン修正時に移動する基準フレーム（デフォルト: 0）",
            ).output()
        )
        self.restore_frame_chk.toggled.connect(self.edit_frame_spin.setEnabled)
        frame_row.addWidget(self.edit_frame_spin)
        self.edit_frame_suffix_label = QLabel(
            lang.Lang(
                en="(restore original frame on finish)",
                ja=u"フレームへ移動（完了後に元のフレームへ戻す）",
            ).output()
        )
        self.restore_frame_chk.toggled.connect(self.edit_frame_suffix_label.setEnabled)
        frame_row.addWidget(self.edit_frame_suffix_label)
        frame_row.addStretch(1)
        step1_layout.addLayout(frame_row)

        self.bind_pose_chk = QCheckBox(
            lang.Lang(
                en="Go to bind pose before recording weights (Recommended)",
                ja=u"記録前にバインドポーズへ戻す（推奨）",
            ).output()
        )
        self.bind_pose_chk.setChecked(True)
        step1_layout.addWidget(self.bind_pose_chk)

        self.include_shared_meshes_chk = QCheckBox(
            lang.Lang(
                en="Include all meshes sharing the same skeleton (Best when moving bones)",
                ja=u"同じスケルトンを共有する全スキニングメッシュも一括記録・解除（ボーン位置変更時は推奨）",
            ).output()
        )
        self.include_shared_meshes_chk.setChecked(True)
        step1_layout.addWidget(self.include_shared_meshes_chk)

        # メモリ (RAM) 保持モード（JSON を SSD へ書かず高速退避・初回未保存時／ウェイト調整後は選択不可）
        sym_prefs = load_model_edit_prefs()
        saved_skip_weight_save = bool(sym_prefs.get("skip_weight_save", False))
        saved_memory_only = bool(sym_prefs.get("memory_only", False)) and (not saved_skip_weight_save)

        self.memory_only_chk = QCheckBox(
            lang.Lang(
                en="Keep weights in memory (RAM) without saving JSON (Fast / No SSD write; cleared on Maya exit)",
                ja=u"JSON を保存せずメモリ (RAM) に保持する（高速・SSD 負担軽減 / Maya 終了で消去）",
            ).output()
        )
        self._syncing_memory_chk = True
        try:
            self.memory_only_chk.setChecked(saved_memory_only)
        finally:
            self._syncing_memory_chk = False
        self.memory_only_chk.toggled.connect(self._on_memory_only_toggled)
        step1_layout.addWidget(self.memory_only_chk)

        # ウェイト値を保存せず既存 JSON を再利用してモデル修正するモード（未保存・不一致時は安全のため自動保存）
        self.skip_weight_save_chk = QCheckBox(
            lang.Lang(
                en="Modify model without saving weights (Reuse existing JSON; auto-saves if missing or changed)",
                ja=u"ウェイト値を保存せずにモデルを修正する（既存 JSON を再利用 / 未保存・変更時は自動保存）",
            ).output()
        )
        self.skip_weight_save_chk.setToolTip(
            lang.Lang(
                en="Skips saving JSON when a matching disk JSON already exists for each mesh.\nSafety guard: Automatically saves JSON if no backup exists yet or if current weights differ from the saved JSON.",
                ja=u"保存済み JSON と現在のウェイト値が一致しているメッシュは JSON 保存をスキップし、既存 JSON を再利用して復元します。\n事故防止のため、JSON が未保存またはウェイト値が変更されているメッシュは自動的に JSON へ保存します。",
            ).output()
        )
        self._syncing_skip_save_chk = True
        try:
            self.skip_weight_save_chk.setChecked(saved_skip_weight_save)
        finally:
            self._syncing_skip_save_chk = False
        self.skip_weight_save_chk.toggled.connect(self._on_skip_weight_save_toggled)
        step1_layout.addWidget(self.skip_weight_save_chk)

        # 修正開始時に 0F（基準フレーム）の頂点座標も JSON 保存するチェックボックス
        saved_vtx_pos_on_start = bool(sym_prefs.get("save_vtx_pos_on_start", True))
        self.save_vtx_pos_on_start_chk = QCheckBox(
            lang.Lang(
                en="Also save 0F vertex positions to JSON on start (A/T-pose protection)",
                ja=u"修正開始時に 0F 頂点座標も JSON 保存する（A/T ポーズ保護・推奨）",
            ).output()
        )
        self.save_vtx_pos_on_start_chk.setToolTip(
            lang.Lang(
                en="After switching to the reference frame (0F), saves world-space vertex positions of all target meshes to '_vtx_pos_refs/' for later verification and repair.",
                ja=u"基準フレーム（0F）へ切り替えた後、対象となる全メッシュの頂点ワールド座標を _vtx_pos_refs/ へ JSON 保存します。後でウェイトが消えて戻らない場合に照合・修復できます。",
            ).output()
        )
        self.save_vtx_pos_on_start_chk.setChecked(saved_vtx_pos_on_start)
        self.save_vtx_pos_on_start_chk.toggled.connect(
            lambda checked: save_model_edit_prefs({"save_vtx_pos_on_start": bool(checked)})
        )
        step1_layout.addWidget(self.save_vtx_pos_on_start_chk)

        # 修正開始時のシンメトリ自動設定行（初期状態 OFF / 設定を JSON へ記録）
        sym_row = QHBoxLayout()
        sym_row.setContentsMargins(0, 0, 0, 0)
        sym_row.setSpacing(6)

        self.enable_symmetry_chk = QCheckBox(
            lang.Lang(
                en="Symmetry on start:",
                ja=u"修正開始時にシンメトリを ON:",
            ).output()
        )
        self.enable_symmetry_chk.setToolTip(
            lang.Lang(
                en="ON: Enables Maya Symmetry with the selected Space & Axis on Step 1.\nOFF: Turns Maya Symmetry OFF on Step 1.",
                ja=u"ON：修正開始時に指定した空間・軸で Maya のシンメトリを ON にします。\nOFF：修正開始時に Maya のシンメトリを OFF にします。",
            ).output()
        )
        sym_row.addWidget(self.enable_symmetry_chk)

        self.sym_space_group = QButtonGroup(self)
        self.sym_space_object_rb = QRadioButton(lang.Lang(en="Object", ja=u"オブジェクト").output())
        self.sym_space_world_rb = QRadioButton(lang.Lang(en="World", ja=u"ワールド").output())
        self.sym_space_group.addButton(self.sym_space_object_rb)
        self.sym_space_group.addButton(self.sym_space_world_rb)
        sym_row.addWidget(self.sym_space_object_rb)
        sym_row.addWidget(self.sym_space_world_rb)

        sym_sep = QLabel("|")
        sym_sep.setStyleSheet("color: #777d88;")
        sym_row.addWidget(sym_sep)

        self.sym_axis_group = QButtonGroup(self)
        self.sym_axis_x_rb = QRadioButton("X")
        self.sym_axis_y_rb = QRadioButton("Y")
        self.sym_axis_z_rb = QRadioButton("Z")
        self.sym_axis_group.addButton(self.sym_axis_x_rb)
        self.sym_axis_group.addButton(self.sym_axis_y_rb)
        self.sym_axis_group.addButton(self.sym_axis_z_rb)
        sym_row.addWidget(self.sym_axis_x_rb)
        sym_row.addWidget(self.sym_axis_y_rb)
        sym_row.addWidget(self.sym_axis_z_rb)
        sym_row.addStretch(1)
        step1_layout.addLayout(sym_row)

        self._syncing_sym_ui = True
        try:
            self.enable_symmetry_chk.setChecked(bool(sym_prefs.get("symmetry_enabled", False)))
            if sym_prefs.get("symmetry_space", "world") == "object":
                self.sym_space_object_rb.setChecked(True)
            else:
                self.sym_space_world_rb.setChecked(True)
            saved_axis = sym_prefs.get("symmetry_axis", "x")
            if saved_axis == "y":
                self.sym_axis_y_rb.setChecked(True)
            elif saved_axis == "z":
                self.sym_axis_z_rb.setChecked(True)
            else:
                self.sym_axis_x_rb.setChecked(True)
        finally:
            self._syncing_sym_ui = False

        self._update_symmetry_radio_enabled()
        self.enable_symmetry_chk.toggled.connect(self._on_symmetry_ui_changed)
        self.sym_space_object_rb.toggled.connect(self._on_symmetry_ui_changed)
        self.sym_space_world_rb.toggled.connect(self._on_symmetry_ui_changed)
        self.sym_axis_x_rb.toggled.connect(self._on_symmetry_ui_changed)
        self.sym_axis_y_rb.toggled.connect(self._on_symmetry_ui_changed)
        self.sym_axis_z_rb.toggled.connect(self._on_symmetry_ui_changed)

        # 記憶済みジョイント表示行（2 回目以降は未選択でも修正開始可能）
        cached_row = QHBoxLayout()
        cached_row.setContentsMargins(0, 0, 0, 0)
        cached_row.setSpacing(6)

        self.cached_joint_label = QLabel("")
        self.cached_joint_label.setWordWrap(False)
        self.cached_joint_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.cached_joint_label.setFixedHeight(22)
        qt.change_button_color(self.cached_joint_label, textColor=[180, 215, 245], bgColor=[44, 48, 56])
        self.cached_joint_label.setMargin(3)
        cached_row.addWidget(self.cached_joint_label, 1)

        self.clear_cached_joint_but = QPushButton(lang.Lang(en="Clear", ja=u"クリア").output())
        self.clear_cached_joint_but.setFixedHeight(22)
        self.clear_cached_joint_but.setMaximumWidth(64)
        self.clear_cached_joint_but.setToolTip(
            lang.Lang(
                en="Clear temporarily saved joint memory",
                ja=u"一時保存しているジョイント記憶をクリアします",
            ).output()
        )
        self.clear_cached_joint_but.clicked.connect(self.clear_cached_joint_memory)
        cached_row.addWidget(self.clear_cached_joint_but, 0)
        step1_layout.addLayout(cached_row)

        self.start_edit_but = QPushButton(
            lang.Lang(
                en="Step 1 : Start Editing (Selected Mesh / Joint)",
                ja=u"ステップ 1：修正開始（選択メッシュ / ジョイント）",
            ).output()
        )
        self.start_edit_but.setMinimumHeight(38)
        start_font = self.start_edit_but.font()
        start_font.setBold(True)
        self.start_edit_but.setFont(start_font)
        self.start_edit_but.setToolTip(
            lang.Lang(
                en="Records skin weights to JSON/RAM and unbinds for editing. Uses the saved joint automatically if nothing is selected.",
                ja=u"選択中のメッシュ／ジョイント（未選択時は上の記憶ジョイント）のウェイトを記録してバインド解除し、修正を開始します。",
            ).output()
        )
        self.start_edit_but.clicked.connect(self.start_modeling_selected)
        step1_layout.addWidget(self.start_edit_but)
        layout.addWidget(step1_box)

        # 記録済みバックアップ一覧
        list_box = QGroupBox(
            lang.Lang(en="Recorded Weight Backups (JSON) - Multi-select supported",
                      ja=u"記録済みバックアップ一覧（JSON / 複数選択で一括復元に対応）").output()
        )
        list_layout = QVBoxLayout(list_box)
        list_layout.setSpacing(4)

        self.record_table = QTableWidget(0, 5, self)
        self.record_table.setHorizontalHeaderLabels([
            lang.Lang(en="Mesh", ja=u"メッシュ").output(),
            lang.Lang(en="Status", ja=u"状態").output(),
            lang.Lang(en="Verts", ja=u"元頂点数").output(),
            lang.Lang(en="Bones", ja=u"ボーン数").output(),
            lang.Lang(en="Saved At", ja=u"記録日時").output(),
        ])
        self.record_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.record_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.record_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.record_table.setAlternatingRowColors(True)
        self.record_table.verticalHeader().setVisible(False)
        self.record_table.verticalHeader().setDefaultSectionSize(22)
        self.record_table.setMinimumHeight(140)

        header = self.record_table.horizontalHeader()
        resize_fn = getattr(header, "setSectionResizeMode", None) or getattr(header, "setResizeMode")
        resize_fn(0, QHeaderView.Stretch)
        resize_fn(1, QHeaderView.ResizeToContents)
        resize_fn(2, QHeaderView.ResizeToContents)
        resize_fn(3, QHeaderView.ResizeToContents)
        resize_fn(4, QHeaderView.ResizeToContents)
        list_layout.addWidget(self.record_table, 1)

        list_btn_row = QHBoxLayout()
        self.reload_list_but = QPushButton(lang.Lang(en="Refresh", ja=u"一覧更新").output())
        self.reload_list_but.clicked.connect(self.reload_record_list)
        list_btn_row.addWidget(self.reload_list_but)

        self.select_editing_but = QPushButton(lang.Lang(en="Select Editing", ja=u"修正中を全選択").output())
        self.select_editing_but.clicked.connect(self.select_all_editing_records)
        list_btn_row.addWidget(self.select_editing_but)

        self.select_mesh_but = QPushButton(lang.Lang(en="Select Mesh", ja=u"対象メッシュ選択").output())
        self.select_mesh_but.clicked.connect(self.select_recorded_mesh)
        list_btn_row.addWidget(self.select_mesh_but)

        self.open_folder_but = QPushButton(lang.Lang(en="Open JSON Folder", ja=u"JSONフォルダを開く").output())
        self.open_folder_but.clicked.connect(self.open_json_folder)
        list_btn_row.addWidget(self.open_folder_but)

        list_btn_row.addStretch(1)
        list_layout.addLayout(list_btn_row)

        # JSON 退避（_old 移動）および日時バックアップ（_backups）ボタン行
        archive_btn_row = QHBoxLayout()
        archive_btn_row.setSpacing(6)

        self.archive_record_but = QPushButton(
            lang.Lang(en="Move Selected JSON to _old", ja=u"選択 JSON を _old へ移動").output()
        )
        self.archive_record_but.setToolTip(
            lang.Lang(
                en="Safely moves the selected JSON file(s) into the '_old' folder (creates '_old' if missing) and refreshes the list.",
                ja=u"一覧で選択しているメッシュの JSON ファイルを _old フォルダへ移動し（無ければ自動作成）、一覧を更新します。",
            ).output()
        )
        self.archive_record_but.clicked.connect(self.archive_selected_records_to_old)
        archive_btn_row.addWidget(self.archive_record_but, 1)

        self.backup_records_but = QPushButton(
            lang.Lang(en="Backup All JSON (_backups)", ja=u"JSON バックアップ (_backups)").output()
        )
        self.backup_records_but.setToolTip(
            lang.Lang(
                en="Creates a timestamped folder inside '_backups' and copies all weight JSON files safely.",
                ja=u"_backups 内に現在日時名のフォルダを自動作成し、保存フォルダ内の全ウェイト JSON をコピー保存します。",
            ).output()
        )
        self.backup_records_but.clicked.connect(self.backup_all_json_records)
        archive_btn_row.addWidget(self.backup_records_but, 1)
        list_layout.addLayout(archive_btn_row)

        # 修正中メッシュの結合＋統合 JSON 作成ボタン（ステップ 1 実行後のみ有効）
        self.open_combine_but = QPushButton(
            lang.Lang(
                en="Combine Meshes + Create JSON (Combine)",
                ja=u"メッシュ結合＋JSON作成 (Combine)",
            ).output()
        )
        self.open_combine_but.setMinimumHeight(28)
        self.open_combine_but.setEnabled(False)
        self.open_combine_but.clicked.connect(self.open_combine_window)
        list_layout.addWidget(self.open_combine_but)

        # ボーン・LRA 調整用のジョイント修正タブへのワンクリック移動ボタン
        self.open_joint_edit_tab_but = QPushButton(
            lang.Lang(
                en="Open 'Joint Edit' Tab (LRA / Mirror / Freeze) ->",
                ja=u"ジョイント修正タブを開く（LRA / ミラー / 回転フリーズ） →",
            ).output()
        )
        self.open_joint_edit_tab_but.setMinimumHeight(26)
        self.open_joint_edit_tab_but.setToolTip(
            lang.Lang(
                en="Switch to the Joint Edit tab to adjust LRA, mirror joints, or freeze rotations (auto-restores if hidden).",
                ja=u"ボーンの位置・LRA・ミラー・回転フリーズを行う「ジョイント修正」タブへ切り替えます（非表示時は自動表示）。",
            ).output()
        )
        qt.change_button_color(self.open_joint_edit_tab_but, textColor=[215, 232, 250], bgColor=[52, 66, 84])
        self.open_joint_edit_tab_but.clicked.connect(
            lambda _checked=False: self.jump_to_tab_by_key("joint_orient")
        )
        list_layout.addWidget(self.open_joint_edit_tab_but)

        layout.addWidget(list_box, 1)

        # ステップ：修正完了
        step2_box = QGroupBox(
            lang.Lang(
                en="Step 2 : Finish Editing (Clean bindPose -> Freeze -> Rebind -> Restore)",
                ja=u"ステップ 2：修正完了（古い bindPose 整理 → フリーズ → 再バインド → ウェイト復元）",
            ).output()
        )
        step2_layout = QVBoxLayout(step2_box)
        step2_layout.setSpacing(6)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(6)
        opt_row.addWidget(QLabel(lang.Lang(en="Restore:", ja=u"復元方式:").output()))
        self.restore_mode_combo = QComboBox(self)
        self.restore_mode_combo.addItem(
            lang.Lang(en="Auto (Index if same count / Surface if changed)",
                      ja=u"自動（頂点数一致はインデックス / 変更時はサーフェス補間）").output(),
            "auto",
        )
        self.restore_mode_combo.addItem(
            lang.Lang(en="Surface Barycentric (Best for add/delete edges)",
                      ja=u"サーフェス重心補間（エッジ追加・削除・移動向け）").output(),
            "surface",
        )
        self.restore_mode_combo.addItem(
            lang.Lang(en="Vertex Index Only (Same topology)",
                      ja=u"インデックス優先（頂点数が同じ場合）").output(),
            "index",
        )
        opt_row.addWidget(self.restore_mode_combo, 1)

        opt_row.addWidget(QLabel(lang.Lang(en="Smooth New:", ja=u"追加頂点スムース:").output()))
        self.smooth_spin = QSpinBox(self)
        self.smooth_spin.setRange(0, 5)
        self.smooth_spin.setValue(0)
        opt_row.addWidget(self.smooth_spin)
        step2_layout.addLayout(opt_row)

        self.clean_bind_pose_chk = QCheckBox(
            lang.Lang(
                en="Clean orphaned bindPose before rebinding (Recommended after moving bones)",
                ja=u"再バインド前に孤立した古い bindPose を整理する（ボーン位置変更時は推奨）",
            ).output()
        )
        self.clean_bind_pose_chk.setChecked(True)
        step2_layout.addWidget(self.clean_bind_pose_chk)

        # 補助ボーン導入後のモデル／ボーン修正を安全に完結させる連携オプション
        hb_link_box = QGroupBox(
            lang.Lang(
                en="Helper Bone Sync (for rigs with elbow helpers)",
                ja=u"補助ボーン連携（補助ジョイント導入済みモデル向け）",
            ).output()
        )
        hb_link_layout = QVBoxLayout(hb_link_box)
        hb_link_layout.setContentsMargins(6, 5, 6, 5)
        hb_link_layout.setSpacing(3)

        self.hb_link_status_label = QLabel(u"")
        self.hb_link_status_label.setWordWrap(True)
        self.hb_link_status_label.setStyleSheet("color: #b8c8dc; font-size: 11px;")
        hb_link_layout.addWidget(self.hb_link_status_label)

        saved_sync_hb = bool(sym_prefs.get("sync_helper_bones_on_finish", True))
        saved_sync_hb_json = bool(sym_prefs.get("sync_helper_json_on_finish", True))
        saved_add_missing_hb = bool(sym_prefs.get("add_missing_helpers_on_finish", False))

        self.sync_helper_bones_chk = QCheckBox(
            lang.Lang(
                en="Auto-sync helper bone positions & drivers before rebind (preserves weights)",
                ja=u"完了前に補助ボーン位置・駆動を最新骨格へ自動同期する（ウェイト・調整値を保持）",
            ).output()
        )
        self.sync_helper_bones_chk.setChecked(saved_sync_hb)
        self.sync_helper_bones_chk.toggled.connect(
            lambda checked: save_model_edit_prefs({"sync_helper_bones_on_finish": bool(checked)})
        )
        hb_link_layout.addWidget(self.sync_helper_bones_chk)

        self.sync_helper_json_chk = QCheckBox(
            lang.Lang(
                en="Auto-update dedicated helper weight JSONs (_helper_bone_weights)",
                ja=u"完了後に補助ボーン専用 JSON（_helper_bone_weights）を自動更新する",
            ).output()
        )
        self.sync_helper_json_chk.setToolTip(
            lang.Lang(
                en="Updates __helper.json after restore. If vertex count changed, archives the old __base.json to '_old' and refreshes it cleanly.",
                ja=u"復元後に __helper.json を最新状態で更新します。頂点数が変わった場合は旧 __base.json を _old へ退避した上で再生成し、頂点数不一致エラーを防ぎます。",
            ).output()
        )
        self.sync_helper_json_chk.setChecked(saved_sync_hb_json)
        self.sync_helper_json_chk.toggled.connect(
            lambda checked: save_model_edit_prefs({"sync_helper_json_on_finish": bool(checked)})
        )
        hb_link_layout.addWidget(self.sync_helper_json_chk)

        self.add_missing_helpers_chk = QCheckBox(
            lang.Lang(
                en="Add missing helper joints (weight 0) to meshes that did not have them",
                ja=u"補助未登録のメッシュへも全補助ジョイントをウェイト 0 で追加する",
            ).output()
        )
        self.add_missing_helpers_chk.setToolTip(
            lang.Lang(
                en="OFF (Recommended): Keeps helper joints only on meshes that already had them (e.g., blazer) and avoids adding unused influences to hand/blouse.",
                ja=u"OFF（推奨）：もともと補助ジョイントが入っていたメッシュ（例：blazer）のみ保持し、手やブラウス等への不要な混入を防ぎます。",
            ).output()
        )
        self.add_missing_helpers_chk.setChecked(saved_add_missing_hb)
        self.add_missing_helpers_chk.toggled.connect(
            lambda checked: save_model_edit_prefs({"add_missing_helpers_on_finish": bool(checked)})
        )
        hb_link_layout.addWidget(self.add_missing_helpers_chk)

        step2_layout.addWidget(hb_link_box)

        finish_btn_row = QHBoxLayout()
        finish_btn_row.setSpacing(6)

        self.finish_edit_but = QPushButton(
            lang.Lang(
                en="Step 2 : Finish Editing (Rebind & Restore All)",
                ja=u"ステップ 2：修正完了（全メッシュを再バインド＆復元）",
            ).output()
        )
        self.finish_edit_but.setMinimumHeight(38)
        finish_font = self.finish_edit_but.font()
        finish_font.setBold(True)
        self.finish_edit_but.setFont(finish_font)
        self.finish_edit_but.setToolTip(
            lang.Lang(
                en="Freezes modified meshes, rebinds them to the skeleton, and restores all recorded skin weights.",
                ja=u"修正中（または記録済み）の全メッシュをフリーズ・再バインドし、保存しておいたウェイトを復元します。",
            ).output()
        )
        self.finish_edit_but.clicked.connect(lambda: self.finish_modeling_selected(use_viewport_mesh=False))
        finish_btn_row.addWidget(self.finish_edit_but, 2)

        self.apply_to_sel_but = QPushButton(
            lang.Lang(en="Restore to Selected Mesh", ja=u"選択メッシュへ適用").output()
        )
        self.apply_to_sel_but.setMinimumHeight(38)
        qt.change_button_color(self.apply_to_sel_but, textColor=[215, 224, 236], bgColor=[58, 66, 78])
        self.apply_to_sel_but.clicked.connect(lambda: self.finish_modeling_selected(use_viewport_mesh=True))
        finish_btn_row.addWidget(self.apply_to_sel_but, 1)
        step2_layout.addLayout(finish_btn_row)

        layout.addWidget(step2_box)

        self._update_model_bone_primary_buttons()
        return outer

    def _update_model_bone_primary_buttons(self):
        """修正中レコードの有無に応じてステップ 1（修正開始）とステップ 2（修正完了）ボタンの強調表示を更新する。"""
        if not hasattr(self, "start_edit_but") or not hasattr(self, "finish_edit_but"):
            return
        editing_count = sum(1 for r in (getattr(self, "_records", None) or []) if r.get("status") == "editing")
        if editing_count > 0:
            # 修正中あり：ステップ 2（修正完了）を最も目立つ配色にして次の操作を一目で示す
            qt.change_button_color(self.start_edit_but, textColor=[220, 240, 228], bgColor=[46, 92, 68])
            qt.change_button_color(self.finish_edit_but, textColor=[255, 255, 255], bgColor=[42, 120, 204])
            self.finish_edit_but.setText(
                lang.Lang(
                    en="Step 2 : Finish Editing (Rebind & Restore {0} Mesh(es))",
                    ja=u"ステップ 2：修正完了（修正中 {0} 件を再バインド＆復元）",
                ).output().format(editing_count)
            )
        else:
            # 修正中なし：ステップ 1（修正開始）を鮮やかな緑で強調する
            qt.change_button_color(self.start_edit_but, textColor=[255, 255, 255], bgColor=[40, 136, 84])
            qt.change_button_color(self.finish_edit_but, textColor=[215, 228, 245], bgColor=[50, 82, 120])
            self.finish_edit_but.setText(
                lang.Lang(
                    en="Step 2 : Finish Editing (Rebind & Restore All)",
                    ja=u"ステップ 2：修正完了（全メッシュを再バインド＆復元）",
                ).output()
            )

    def open_json_folder(self):
        """JSON バックアップ保存先フォルダをエクスプローラーで開く。"""
        folder = os.path.normpath(_get_storage_dir())
        try:
            if hasattr(os, "startfile"):
                os.startfile(folder)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
            self._set_status(
                lang.Lang(en="Opened JSON folder.", ja=u"JSON 保存フォルダを開きました。").output(),
                error=False,
                detail=folder,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Folder open error: {0}", ja=u"フォルダを開けませんでした: {0}").output().format(exc),
                error=True,
            )

    def _update_cached_joint_ui(self):
        """一時保存中の記憶ジョイント表示ラベルとクリアボタンの状態を更新する。"""
        if not hasattr(self, "cached_joint_label"):
            return
        cached = self._cached_joints or []
        if not cached:
            self.cached_joint_label.setText(
                lang.Lang(
                    en="Saved Joint: None (Recorded automatically on Step 1)",
                    ja=u"記憶ジョイント: なし（ステップ 1 実行時に自動記憶）",
                ).output()
            )
            self.cached_joint_label.setToolTip("")
            self.clear_cached_joint_but.setEnabled(False)
            return

        short_names = [j.split("|")[-1] for j in cached]
        head = short_names[0]
        if len(short_names) > 1:
            disp = "{0} (+{1})".format(head, len(short_names) - 1)
        else:
            disp = head

        is_hips_ok = all(_is_hips_named_joint(j) for j in cached)
        if is_hips_ok:
            self.cached_joint_label.setText(
                lang.Lang(
                    en="Saved Joint: {0} (auto-used when unselected)",
                    ja=u"記憶ジョイント: {0}（未選択時に自動使用）",
                ).output().format(disp)
            )
            qt.change_button_color(self.cached_joint_label, textColor=[180, 215, 245], bgColor=[44, 48, 56])
        else:
            self.cached_joint_label.setText(
                lang.Lang(
                    en="Saved Joint: {0} (Not [Char]_Hips - will ask confirmation)",
                    ja=u"記憶ジョイント: {0}（[キャラ名]_Hips 以外・開始時に確認）",
                ).output().format(disp)
            )
            qt.change_button_color(self.cached_joint_label, textColor=[255, 200, 120], bgColor=[62, 48, 38])
        self.cached_joint_label.setToolTip("\n".join(cached[:20]))
        self.clear_cached_joint_but.setEnabled(True)

    def clear_cached_joint_memory(self):
        """一時保存していた記憶ジョイント情報をクリアする。"""
        self._cached_joints = []
        _clear_last_seed_joints()
        self._update_cached_joint_ui()
        self._set_status(
            lang.Lang(
                en="Cleared saved joint memory.",
                ja=u"一時保存していたジョイント記憶をクリアしました。",
            ).output(),
            error=False,
        )

    def _get_selected_records(self):
        rows = sorted(set(idx.row() for idx in self.record_table.selectedIndexes()))
        return [self._records[r] for r in rows if 0 <= r < len(self._records)]

    def reload_record_list(self, select_paths=None):
        """保存フォルダ内の JSON およびメモリ (RAM) 保持バックアップ一覧を読み込んでテーブルへ表示する。"""
        storage_dir = _get_storage_dir()
        records = []
        for fname in sorted(os.listdir(storage_dir)):
            if (
                not fname.lower().endswith(".json")
                or fname == LAST_JOINT_CACHE_FILENAME
                or fname == MODEL_EDIT_PREFS_FILENAME
            ):
                continue
            full_path = os.path.join(storage_dir, fname)
            try:
                with open(full_path, "r") as fp:
                    data = json.load(fp)
                if "weights" not in data or "influences" not in data:
                    continue
                reused_info = get_reused_json_editing_info(full_path)
                is_reused = reused_info is not None
                rec_status = "editing" if is_reused else data.get("status", "editing")
                rec_mesh_long = (
                    (reused_info.get("mesh_long") or data.get("mesh_long", ""))
                    if is_reused
                    else data.get("mesh_long", "")
                )
                rec_mesh_short = (
                    (reused_info.get("mesh_short") or data.get("mesh_short", fname))
                    if is_reused
                    else data.get("mesh_short", fname)
                )
                # 実シーンのスキンクラスタ有無と双方向で照合してステータスを最新化する
                if not is_reused:
                    resolved_mesh = _resolve_target_mesh_for_record(
                        {"mesh_long": rec_mesh_long, "mesh_short": rec_mesh_short}
                    )
                    if resolved_mesh and cmds.objExists(resolved_mesh):
                        has_skin = _get_skin_cluster(resolved_mesh) is not None
                        new_status = "restored" if has_skin else "editing"
                        if rec_status != new_status:
                            rec_status = new_status
                            try:
                                data["status"] = new_status
                                with open(full_path, "w") as wfp:
                                    json.dump(data, wfp)
                            except Exception:
                                pass
                records.append({
                    "path": full_path,
                    "is_memory": False,
                    "is_reused": is_reused,
                    "mesh_short": rec_mesh_short,
                    "mesh_long": rec_mesh_long,
                    "status": rec_status,
                    "vertex_count": int(data.get("vertex_count", 0)),
                    "bone_count": len(data.get("influences") or []),
                    "saved_at": data.get("saved_at", ""),
                })
            except Exception:
                continue

        # メモリ (RAM) 上に保持しているレコードも実シーン照合付きで一覧へ統合する
        for mem_key, data in get_memory_records().items():
            if not isinstance(data, dict) or ("weights" not in data) or ("influences" not in data):
                continue
            mem_status = data.get("status", "editing")
            resolved_mem_mesh = _resolve_target_mesh_for_record(
                {"mesh_long": data.get("mesh_long", ""), "mesh_short": data.get("mesh_short", mem_key)}
            )
            if resolved_mem_mesh and cmds.objExists(resolved_mem_mesh):
                has_mem_skin = _get_skin_cluster(resolved_mem_mesh) is not None
                synced_mem_status = "restored" if has_mem_skin else "editing"
                if mem_status != synced_mem_status:
                    mem_status = synced_mem_status
                    data["status"] = synced_mem_status
            records.append({
                "path": mem_key,
                "is_memory": True,
                "mesh_short": data.get("mesh_short", mem_key),
                "mesh_long": data.get("mesh_long", ""),
                "status": mem_status,
                "vertex_count": int(data.get("vertex_count", 0)),
                "bone_count": len(data.get("influences") or []),
                "saved_at": data.get("saved_at", ""),
            })

        # 修正中（editing）を上位、同一ステータス内は新しい順に並べる
        records.sort(key=lambda r: r["saved_at"], reverse=True)
        records.sort(key=lambda r: 0 if r["status"] == "editing" else 1)
        self._records = records

        norm_targets = set()
        if select_paths:
            if isinstance(select_paths, (list, tuple, set)):
                norm_targets = set(normalize_record_key(p) for p in select_paths if p)
            else:
                norm_targets = {normalize_record_key(select_paths)}

        self.record_table.setRowCount(len(records))
        rows_to_select = []
        for idx, rec in enumerate(records):
            mesh_item = QTableWidgetItem(rec["mesh_short"])
            mesh_item.setToolTip(rec["mesh_long"])

            is_editing = rec["status"] == "editing"
            is_mem = bool(rec.get("is_memory", False))
            is_reused = bool(rec.get("is_reused", False))
            if is_mem:
                status_text = (
                    lang.Lang(en="Editing [RAM]", ja=u"修正中 [RAM]").output()
                    if is_editing
                    else lang.Lang(en="Restored [RAM]", ja=u"復元済 [RAM]").output()
                )
                status_color = QColor(115, 220, 255) if is_editing else QColor(140, 235, 200)
            elif is_reused and is_editing:
                status_text = lang.Lang(en="Editing [Reuse]", ja=u"修正中 [再利用]").output()
                status_color = QColor(180, 225, 130)
            else:
                status_text = (
                    lang.Lang(en="Editing", ja=u"修正中").output()
                    if is_editing
                    else lang.Lang(en="Restored", ja=u"復元済").output()
                )
                status_color = QColor(255, 200, 90) if is_editing else QColor(150, 225, 160)
            status_item = QTableWidgetItem(status_text)
            status_item.setForeground(status_color)

            vtx_item = QTableWidgetItem(str(rec["vertex_count"]))
            vtx_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            bone_item = QTableWidgetItem(str(rec["bone_count"]))
            bone_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            time_item = QTableWidgetItem(rec["saved_at"])

            self.record_table.setItem(idx, 0, mesh_item)
            self.record_table.setItem(idx, 1, status_item)
            self.record_table.setItem(idx, 2, vtx_item)
            self.record_table.setItem(idx, 3, bone_item)
            self.record_table.setItem(idx, 4, time_item)

            if norm_targets and normalize_record_key(rec["path"]) in norm_targets:
                rows_to_select.append(idx)

        self.record_table.clearSelection()
        if rows_to_select:
            sel_model = self.record_table.selectionModel()
            for r in rows_to_select:
                idx_left = self.record_table.model().index(r, 0)
                idx_right = self.record_table.model().index(r, 4)
                sel_model.select(QItemSelection(idx_left, idx_right), QItemSelectionModel.Select)
        elif records:
            self.record_table.selectRow(0)

        self._update_model_bone_primary_buttons()
        self._update_combine_button_state()
        self._refresh_helper_bone_link_status()

    def _refresh_helper_bone_link_status(self):
        """モデル / ボーン修正タブ内の補助ボーン連携ステータス表示を更新する。"""
        if not hasattr(self, "hb_link_status_label"):
            return
        try:
            from ..helper_bone import elbow_rig as _hb_elbow_rig
            st = _hb_elbow_rig.get_elbow_rig_summary_status()
            rig_cnt = int(st.get("rig_count", 0))
            if rig_cnt > 0:
                j_cnt = sum(len(r.get("items") or []) for r in (st.get("rigs") or []))
                self.hb_link_status_label.setText(
                    lang.Lang(
                        en="Detected: {0} elbow helper rig(s) ({1} tip joints). Sync & JSON update are ready.",
                        ja=u"検出：肘補助リグ {0} 組（先端ジョイント {1} 本）。再バインド時の自動同期・専用 JSON 更新が有効です。",
                    ).output().format(rig_cnt, j_cnt)
                )
                self.hb_link_status_label.setStyleSheet("color: #9fe2bf; font-size: 11px;")
            else:
                self.hb_link_status_label.setText(
                    lang.Lang(
                        en="No elbow helper rig detected in the current scene.",
                        ja=u"現在のシーンに補助ボーンリグは検出されていません。",
                    ).output()
                )
                self.hb_link_status_label.setStyleSheet("color: #9aa3b2; font-size: 11px;")
        except Exception:
            self.hb_link_status_label.setText("")
        self._update_memory_only_checkbox_state()
        if hasattr(self, "refresh_helper_bone_tab"):
            self.refresh_helper_bone_tab()
        elif hasattr(self, "_update_helper_bone_session_banner"):
            self._update_helper_bone_session_banner()
        if hasattr(self, "_update_joint_session_banner"):
            self._update_joint_session_banner()
        try:
            vp = self.record_table.viewport()
            if vp is not None:
                vp.update()
        except Exception:
            pass

    def _on_memory_only_toggled(self, checked):
        """メモリ保持チェックボックス変更時に設定を記録し、再利用モードと排他制御する。"""
        if getattr(self, "_syncing_memory_chk", False):
            return
        updates = {"memory_only": bool(checked)}
        if checked and hasattr(self, "skip_weight_save_chk") and self.skip_weight_save_chk.isChecked():
            self._syncing_skip_save_chk = True
            try:
                self.skip_weight_save_chk.setChecked(False)
            finally:
                self._syncing_skip_save_chk = False
            updates["skip_weight_save"] = False
        save_model_edit_prefs(updates)

    def _on_skip_weight_save_toggled(self, checked):
        """ウェイト保存スキップ（既存 JSON 再利用）チェックボックス変更時に設定を記録し、メモリ保持モードと排他制御する。"""
        if getattr(self, "_syncing_skip_save_chk", False):
            return
        updates = {"skip_weight_save": bool(checked)}
        if checked and hasattr(self, "memory_only_chk") and self.memory_only_chk.isChecked():
            self._syncing_memory_chk = True
            try:
                self.memory_only_chk.setChecked(False)
            finally:
                self._syncing_memory_chk = False
            updates["memory_only"] = False
        save_model_edit_prefs(updates)

    def _update_memory_only_checkbox_state(self):
        """ディスク JSON の存在有無とウェイト変更状態に応じてメモリ保持チェックの有効状態を制御する。"""
        if not hasattr(self, "memory_only_chk"):
            return
        shiboken_mod = getattr(qt, "shiboken", None)
        if shiboken_mod is not None and hasattr(shiboken_mod, "isValid"):
            if (not shiboken_mod.isValid(self)) or (not shiboken_mod.isValid(self.memory_only_chk)):
                return

        # ウェイト変更済みならディスク JSON 走査をスキップして即時無効化する
        dirty = is_weights_modified()
        has_disk = True if dirty else has_any_disk_json_backup()
        can_use = bool(has_disk and (not dirty))

        self._syncing_memory_chk = True
        try:
            if not can_use:
                self.memory_only_chk.setChecked(False)
                self.memory_only_chk.setEnabled(False)
            else:
                self.memory_only_chk.setEnabled(True)
        finally:
            self._syncing_memory_chk = False

        if dirty:
            self.memory_only_chk.setToolTip(
                lang.Lang(
                    en="Disabled: Weight value(s) were modified. Run Step 1 with JSON save once to re-enable.",
                    ja=u"選択不可：ウェイト値が調整されたため無効です。次回 1 度 JSON 保存を行うと再び選択できます。",
                ).output()
            )
        elif not has_disk:
            self.memory_only_chk.setToolTip(
                lang.Lang(
                    en="Disabled: Save at least one JSON backup first to prevent data loss.",
                    ja=u"選択不可：事故防止のため、1 度以上 JSON バックアップを保存してから使用できます。",
                ).output()
            )
        else:
            self.memory_only_chk.setToolTip(
                lang.Lang(
                    en="Available: Stores weights in RAM without writing JSON to SSD/M.2 (cleared when Maya closes).",
                    ja=u"使用可能：SSD/M.2 へ JSON を書き込まずメモリ (RAM) 上で高速に退避・復元します（Maya 終了で消去）。",
                ).output()
            )

    def _update_combine_button_state(self):
        """ステップ 1（修正開始）済みの修正中レコード有無に応じて Combine ボタンの有効状態を更新する。"""
        if not hasattr(self, "open_combine_but"):
            return
        editing_count = sum(1 for rec in self._records if rec.get("status") == "editing")
        has_editing = editing_count >= 1
        self.open_combine_but.setEnabled(has_editing)
        if has_editing:
            self.open_combine_but.setToolTip(
                lang.Lang(
                    en="Open Combine preview window to merge 2+ editing meshes and generate a combined JSON (Editing records: {0}).",
                    ja=u"修正中メッシュを 2 個以上結合して統合 JSON を作成する事前確認ウィンドウを開きます（修正中: {0} 件）。",
                ).output().format(editing_count)
            )
        else:
            self.open_combine_but.setToolTip(
                lang.Lang(
                    en="Available only after running Step 1 (Start Editing) at least once.",
                    ja=u"ステップ 1（修正開始）を 1 度以上実行して「修正中」レコードがある状態でのみ使用できます。",
                ).output()
            )

    def _get_symmetry_ui_state(self):
        """シンメトリ設定 UI（ON/OFF・空間・軸）の現在値を辞書で返す。"""
        enabled = bool(self.enable_symmetry_chk.isChecked()) if hasattr(self, "enable_symmetry_chk") else False
        space = "object" if (hasattr(self, "sym_space_object_rb") and self.sym_space_object_rb.isChecked()) else "world"
        if hasattr(self, "sym_axis_y_rb") and self.sym_axis_y_rb.isChecked():
            axis = "y"
        elif hasattr(self, "sym_axis_z_rb") and self.sym_axis_z_rb.isChecked():
            axis = "z"
        else:
            axis = "x"
        return {
            "symmetry_enabled": enabled,
            "symmetry_space": space,
            "symmetry_axis": axis,
        }

    def _update_symmetry_radio_enabled(self):
        """シンメトリ ON/OFF チェック状態に応じて空間・軸ラジオボタンの有効状態を更新する。"""
        enabled = bool(self.enable_symmetry_chk.isChecked()) if hasattr(self, "enable_symmetry_chk") else False
        for widget_name in (
            "sym_space_object_rb",
            "sym_space_world_rb",
            "sym_axis_x_rb",
            "sym_axis_y_rb",
            "sym_axis_z_rb",
        ):
            widget = getattr(self, widget_name, None)
            if widget is not None:
                widget.setEnabled(enabled)

    def _on_symmetry_ui_changed(self, *_args):
        """シンメトリ設定 UI の変更時にラジオボタン活性状態を更新し設定を JSON へ保存する。"""
        if getattr(self, "_syncing_sym_ui", False):
            return
        self._update_symmetry_radio_enabled()
        save_model_edit_prefs(self._get_symmetry_ui_state())

    def _apply_symmetry_setting_for_start(self):
        """修正開始時の UI 設定に従って Maya のシンメトリを ON/OFF 設定して結果を返す。"""
        st = self._get_symmetry_ui_state()
        save_model_edit_prefs(st)
        try:
            return apply_maya_symmetry_setting(
                enabled=st["symmetry_enabled"],
                space=st["symmetry_space"],
                axis=st["symmetry_axis"],
            )
        except Exception as exc:
            print("ModelEdit symmetry setting warning:", exc)
            return None

    def open_combine_window(self):
        """修正中メッシュの結合＋JSON 作成ウィンドウを開く（ステップ 1 未開始時は開かない）。"""
        self.reload_record_list()
        editing_records = [rec for rec in self._records if rec.get("status") == "editing"]
        if not editing_records:
            self._set_status(
                lang.Lang(
                    en="Combine is available only after running Step 1 (Start Editing).",
                    ja=u"メッシュ結合＋JSON作成は、先にステップ 1（修正開始）を実行してから使用してください。",
                ).output(),
                error=True,
            )
            return

        if getattr(self, "combine_window", None) is not None:
            try:
                self.combine_window.refresh_entries(sync_initial_selection=True)
                self.combine_window.show()
                self.combine_window.raise_()
                self.combine_window.activateWindow()
                return
            except Exception:
                self.combine_window = None

        self.combine_window = combine_window.CombineModelEditWindow(self)
        self.combine_window.show()

    def open_backface_mesh_window(self):
        """おまけ機能：UV 維持型の裏面メッシュ作成ウィンドウを開く。"""
        win = backface_window.show(owner_window=self)
        self.backface_window = win
        return win

    def open_vtx_pos_ref_folder(self):
        """基準頂点座標 JSON の保存フォルダをエクスプローラーで開く。"""
        folder = os.path.normpath(vertex_pos_ref.get_vtx_pos_ref_dir())
        try:
            if hasattr(os, "startfile"):
                os.startfile(folder)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
            self._set_status(
                lang.Lang(
                    en="Opened 0F vertex position reference folder.",
                    ja=u"0F 頂点座標 JSON の保存フォルダを開きました。",
                ).output(),
                error=False,
                detail=folder,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Folder open error: {0}", ja=u"フォルダを開けませんでした: {0}").output().format(exc),
                error=True,
            )

    def save_selected_mesh_vertex_positions(self):
        """選択メッシュの基準フレーム（0F）頂点ワールド座標を JSON へ保存する。"""
        meshes = self._get_selected_polygon_transforms()
        if not meshes:
            self._set_status(
                lang.Lang(
                    en="Select one or more polygon meshes to save 0F vertex positions.",
                    ja=u"頂点座標を保存するポリゴンメッシュを選択してください。",
                ).output(),
                error=True,
            )
            return

        ref_frame = float(self.vtx_ref_frame_spin.value())
        switch_frame = bool(self.vtx_ref_switch_frame_chk.isChecked())
        res = vertex_pos_ref.save_meshes_vertex_positions(
            meshes,
            ref_frame=ref_frame,
            switch_to_ref_frame=switch_frame,
        )
        saved = res.get("saved") or []
        errors = res.get("errors") or []
        frame_txt = _format_frame_value(res.get("ref_frame", ref_frame))

        if not saved:
            err_detail = "\n".join("{0}: {1}".format(n, msg) for n, msg in errors)
            self._set_status(
                lang.Lang(
                    en="Failed to save vertex positions.",
                    ja=u"頂点座標 JSON の保存に失敗しました。",
                ).output(),
                error=True,
                detail=err_detail or None,
            )
            return

        short_msg = lang.Lang(
            en="Saved {0}F vertex positions for {1} mesh(es).",
            ja=u"{0}F の頂点座標を {1} メッシュぶん JSON 保存しました。",
        ).output().format(frame_txt, len(saved))
        if errors:
            short_msg += lang.Lang(en=" (Failed: {0})", ja=u"（失敗: {0} 件）").output().format(len(errors))

        detail_lines = []
        for item in saved:
            skin_tag = u"スキン有" if item.get("has_skin") else u"未バインド"
            detail_lines.append(
                u"  {0} ({1} 頂点 / {2}F / {3}) -> {4}".format(
                    item["mesh_short"],
                    item["vertex_count"],
                    _format_frame_value(item["ref_frame"]),
                    skin_tag,
                    os.path.basename(item["save_path"]),
                )
            )
        for name, err_msg in errors:
            detail_lines.append(u"  [失敗] {0}: {1}".format(name, err_msg))

        self.vtx_ref_result_label.setText(short_msg)
        qt.change_button_color(self.vtx_ref_result_label, textColor=[165, 225, 250], bgColor=[40, 50, 62])
        self._set_status(short_msg, error=bool(errors), detail="\n".join(detail_lines))

    def verify_selected_mesh_vertex_positions(self):
        """選択メッシュの頂点ワールド座標を保存済み 0F 基準 JSON と照合する。"""
        meshes = self._get_selected_polygon_transforms()
        if not meshes:
            self._set_status(
                lang.Lang(
                    en="Select one or more polygon meshes to verify vertex positions.",
                    ja=u"座標を照合するポリゴンメッシュを選択してください。",
                ).output(),
                error=True,
            )
            return

        ref_frame = float(self.vtx_ref_frame_spin.value())
        switch_frame = bool(self.vtx_ref_switch_frame_chk.isChecked())
        tol = float(self.vtx_ref_tol_spin.value())

        res = vertex_pos_ref.verify_meshes_vertex_positions(
            meshes,
            tolerance=tol,
            ref_frame=ref_frame,
            switch_to_ref_frame=switch_frame,
        )
        results = res.get("results") or []
        mismatch_comps = res.get("all_mismatched_components") or []
        self._last_vtx_ref_mismatch_comps = list(mismatch_comps)
        self.select_vtx_mismatch_but.setEnabled(bool(mismatch_comps))

        matched_meshes = [r for r in results if r["status"] == "matched"]
        mismatch_meshes = [r for r in results if r["status"] == "mismatch"]
        vtx_diff_meshes = [r for r in results if r["status"] == "vertex_count_mismatch"]
        no_ref_meshes = [r for r in results if r["status"] == "no_reference"]

        detail_lines = []
        for r in results:
            st = r["status"]
            f_txt = _format_frame_value(r.get("checked_frame", ref_frame))
            skin_tag = u"スキン有" if r.get("has_skin") else u"ウェイト/スキン無し"
            if st == "matched":
                detail_lines.append(
                    u"  [一致] {0} ({1}F / {2} 頂点 / 最大誤差: {3:.6f} / {4})".format(
                        r["mesh_short"], f_txt, r["cur_vertex_count"], r["max_error"], skin_tag
                    )
                )
            elif st == "mismatch":
                detail_lines.append(
                    u"  [ズレあり] {0} ({1}F / ズレ: {2}/{3} 頂点 / 最大誤差: {4:.6f} / 平均: {5:.6f} / {6})".format(
                        r["mesh_short"],
                        f_txt,
                        r["mismatched_count"],
                        r["cur_vertex_count"],
                        r["max_error"],
                        r["avg_error"],
                        skin_tag,
                    )
                )
            elif st == "vertex_count_mismatch":
                detail_lines.append(
                    u"  [頂点数不一致] {0} (保存: {1} -> 現在: {2} / {3})".format(
                        r["mesh_short"], r["ref_vertex_count"], r["cur_vertex_count"], skin_tag
                    )
                )
            elif st == "no_reference":
                detail_lines.append(
                    u"  [参照JSONなし] {0} (先に 0F 頂点座標を JSON 保存してください)".format(r["mesh_short"])
                )
            else:
                detail_lines.append(u"  [未検出] {0}".format(r["mesh_short"]))

        has_problem = bool(mismatch_meshes or vtx_diff_meshes or no_ref_meshes)
        if not has_problem and matched_meshes:
            max_all = max(r["max_error"] for r in matched_meshes)
            summary = lang.Lang(
                en="OK: All {0} mesh(es) matched 0F reference (max err: {1:.6f}).",
                ja=u"一致（正常）：全 {0} メッシュの座標が基準 JSON と一致しました（最大誤差: {1:.6f}）。",
            ).output().format(len(matched_meshes), max_all)
            qt.change_button_color(self.vtx_ref_result_label, textColor=[155, 235, 165], bgColor=[38, 52, 42])
        else:
            parts = []
            if matched_meshes:
                parts.append(u"一致: {0}".format(len(matched_meshes)))
            if mismatch_meshes:
                max_m = max(r["max_error"] for r in mismatch_meshes)
                parts.append(u"座標ズレ: {0} メッシュ（計 {1} 頂点 / 最大誤差 {2:.5f}）".format(
                    len(mismatch_meshes), len(mismatch_comps), max_m
                ))
            if vtx_diff_meshes:
                parts.append(u"頂点数不一致: {0}".format(len(vtx_diff_meshes)))
            if no_ref_meshes:
                parts.append(u"未保存: {0}".format(len(no_ref_meshes)))
            summary = u"照合結果（要注意）：" + u" ｜ ".join(parts)
            qt.change_button_color(self.vtx_ref_result_label, textColor=[255, 175, 115], bgColor=[62, 42, 38])

        self.vtx_ref_result_label.setText(summary)
        self._set_status(summary, error=has_problem, detail="\n".join(detail_lines))

    def select_mismatched_ref_vertices(self):
        """直近の座標照合でズレが検出された頂点群をビューポート上で選択する。"""
        comps = [c for c in (getattr(self, "_last_vtx_ref_mismatch_comps", None) or []) if cmds.objExists(c.split(".")[0])]
        if not comps:
            self._set_status(
                lang.Lang(
                    en="No mismatched vertices to select.",
                    ja=u"選択可能なズレ頂点がありません。",
                ).output(),
                error=True,
            )
            return
        cmds.select(comps, replace=True)
        self._set_status(
            lang.Lang(
                en="Selected {0} mismatched vertex/vertices.",
                ja=u"座標ズレが検出された {0} 頂点を選択しました。",
            ).output().format(len(comps)),
            error=False,
        )

    def fix_mismatched_ref_vertices(self):
        """ズレが検出された頂点を保存済み 0F 基準 JSON のワールド座標へ修正し、自動で再照合する。"""
        meshes = self._get_selected_polygon_transforms()
        if not meshes:
            self._set_status(
                lang.Lang(
                    en="Select one or more polygon meshes to fix mismatched vertices.",
                    ja=u"ズレ頂点を修正するポリゴンメッシュを選択してください。",
                ).output(),
                error=True,
            )
            return

        ref_frame = float(self.vtx_ref_frame_spin.value())
        switch_frame = bool(self.vtx_ref_switch_frame_chk.isChecked())
        tol = float(self.vtx_ref_tol_spin.value())
        only_selected = bool(getattr(self, "vtx_ref_only_sel_chk", None) and self.vtx_ref_only_sel_chk.isChecked())

        selected_vtx_map = None
        if only_selected:
            selected_vtx_map = vertex_pos_ref.collect_selected_vertex_indices_by_mesh()
            if not selected_vtx_map:
                self._set_status(
                    lang.Lang(
                        en="'Selected vertices only' is ON, but no vertices are selected.",
                        ja=u"「選択頂点のみ修正」が ON ですが、頂点（またはエッジ／フェース）が選択されていません。",
                    ).output(),
                    error=True,
                )
                return

        # 修正前に現在のズレ件数・スキン有無を確認する
        pre_verify = vertex_pos_ref.verify_meshes_vertex_positions(
            meshes,
            tolerance=tol,
            ref_frame=ref_frame,
            switch_to_ref_frame=switch_frame,
        )
        candidates = []
        skinned_names = []
        for entry in pre_verify.get("results") or []:
            if entry["status"] != "mismatch":
                continue
            m_ids = list(entry.get("mismatched_indices") or [])
            if selected_vtx_map is not None:
                allowed = selected_vtx_map.get(entry["mesh_long"])
                if not allowed:
                    continue
                m_ids = [vid for vid in m_ids if vid in allowed]
            if not m_ids:
                continue
            candidates.append((entry, m_ids))
            if entry.get("has_skin"):
                skinned_names.append(entry["mesh_short"])

        if not candidates:
            self.verify_selected_mesh_vertex_positions()
            self._set_status(
                lang.Lang(
                    en="No mismatched vertices found to fix.",
                    ja=u"修正対象となるズレ頂点は見つかりませんでした。",
                ).output(),
                error=False,
            )
            return

        total_target_verts = sum(len(ids) for _e, ids in candidates)
        target_mesh_names = ", ".join(e["mesh_short"] for e, _ids in candidates[:5])
        if len(candidates) > 5:
            target_mesh_names += " ..."

        allow_skinned = False
        if skinned_names:
            ans = QMessageBox.warning(
                self,
                "SIWeightEditor Improve",
                lang.Lang(
                    en=(
                        "Target mesh(es) still have active skinCluster(s): {0}\n"
                        "Overwriting vertex positions while skinned may distort deformations.\n"
                        "For best safety, unbind via Step 1 first.\n\n"
                        "Proceed with moving {1} mismatched vertex/vertices to 0F coordinates?"
                    ),
                    ja=(
                        u"対象メッシュに有効なスキンクラスタ（ウェイト）が残っています：{0}\n"
                        u"バインドされたまま頂点座標を戻すと変形が崩れる恐れがあります。\n"
                        u"安全のため、通常はステップ 1 で解除してから実行することを推奨します。\n\n"
                        u"それでも {1} 頂点を 0F 基準座標へ修正しますか？（Ctrl+Z で元へ戻せます）"
                    ),
                ).output().format(", ".join(skinned_names), total_target_verts),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                self._set_status(
                    lang.Lang(
                        en="Canceled fixing vertex positions on skinned mesh.",
                        ja=u"スキン付きメッシュの座標修正をキャンセルしました。",
                    ).output(),
                    error=False,
                )
                return
            allow_skinned = True
        else:
            ans = QMessageBox.question(
                self,
                "SIWeightEditor Improve",
                lang.Lang(
                    en="Move {0} mismatched vertex/vertices on [{1}] back to saved 0F reference coordinates?\n(Undoable with Ctrl+Z)",
                    ja=u"[{1}] のズレ頂点 {0} 個を保存済み 0F 基準座標へ戻しますか？\n（Ctrl+Z 1 回で元へ戻せます）",
                ).output().format(total_target_verts, target_mesh_names),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if ans != QMessageBox.Yes:
                self._set_status(
                    lang.Lang(
                        en="Canceled fixing vertex positions.",
                        ja=u"ズレ頂点の修正をキャンセルしました。",
                    ).output(),
                    error=False,
                )
                return

        res = vertex_pos_ref.restore_meshes_vertex_positions(
            meshes,
            tolerance=tol,
            ref_frame=ref_frame,
            switch_to_ref_frame=switch_frame,
            selected_vtx_map=selected_vtx_map,
            allow_skinned=allow_skinned,
        )
        restored = res.get("restored") or []
        skipped = res.get("skipped") or []
        moved_total = int(res.get("total_moved_vertices", 0))

        # 修正後に自動で再照合して結果表示を最新化する
        post_verify = vertex_pos_ref.verify_meshes_vertex_positions(
            meshes,
            tolerance=tol,
            ref_frame=ref_frame,
            switch_to_ref_frame=switch_frame,
        )
        post_mismatch = post_verify.get("all_mismatched_components") or []
        self._last_vtx_ref_mismatch_comps = list(post_mismatch)
        self.select_vtx_mismatch_but.setEnabled(bool(post_mismatch))

        detail_lines = [
            u"  [修正] {0}: {1} 頂点を {2}F 基準座標へ復元".format(
                item["mesh_short"],
                item["moved_count"],
                _format_frame_value(item["checked_frame"]),
            )
            for item in restored
        ]
        for name, reason in skipped:
            detail_lines.append(u"  [スキップ] {0}: {1}".format(name, reason))

        if post_mismatch:
            summary = u"座標修正完了（{0} 頂点復元）｜ 残りズレ: {1} 頂点".format(moved_total, len(post_mismatch))
            qt.change_button_color(self.vtx_ref_result_label, textColor=[255, 195, 120], bgColor=[60, 46, 36])
        else:
            summary = u"座標修正完了（{0} 頂点復元）｜ 再照合：一致（正常）".format(moved_total)
            qt.change_button_color(self.vtx_ref_result_label, textColor=[155, 235, 165], bgColor=[38, 52, 42])

        self.vtx_ref_result_label.setText(summary)
        self._set_status(summary, error=False, detail="\n".join(detail_lines))

    def select_all_editing_records(self):
        """一覧の中から「修正中」ステータスのバックアップをすべて選択する。"""
        self.record_table.clearSelection()
        sel_model = self.record_table.selectionModel()
        count = 0
        for idx, rec in enumerate(self._records):
            if rec["status"] == "editing":
                idx_left = self.record_table.model().index(idx, 0)
                idx_right = self.record_table.model().index(idx, 4)
                sel_model.select(QItemSelection(idx_left, idx_right), QItemSelectionModel.Select)
                count += 1
        self._set_status(
            lang.Lang(en="Selected {0} editing backup(s).", ja=u"修正中のバックアップを {0} 件選択しました。").output().format(count),
            error=(count == 0),
        )

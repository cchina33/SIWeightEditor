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

class ModelBoneTabMixin(object):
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
                en="Record Weights & Start Editing (Selected Mesh / Joint, or Saved Joint)",
                ja=u"選択メッシュ / ジョイント（または記憶ジョイント）で修正開始",
            ).output()
        )
        self.start_edit_but.setMinimumHeight(30)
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

        finish_btn_row = QHBoxLayout()
        finish_btn_row.setSpacing(6)

        self.finish_edit_but = QPushButton(
            lang.Lang(
                en="Finish & Restore All Recorded Meshes",
                ja=u"修正完了（全メッシュを再バインド＆復元）",
            ).output()
        )
        self.finish_edit_but.setMinimumHeight(30)
        self.finish_edit_but.clicked.connect(lambda: self.finish_modeling_selected(use_viewport_mesh=False))
        finish_btn_row.addWidget(self.finish_edit_but, 2)

        self.apply_to_sel_but = QPushButton(
            lang.Lang(en="Restore to Viewport Mesh", ja=u"選択メッシュへ適用").output()
        )
        self.apply_to_sel_but.setMinimumHeight(30)
        self.apply_to_sel_but.clicked.connect(lambda: self.finish_modeling_selected(use_viewport_mesh=True))
        finish_btn_row.addWidget(self.apply_to_sel_but, 1)
        step2_layout.addLayout(finish_btn_row)

        layout.addWidget(step2_box)

        # おまけ機能（補助ツール）
        bonus_box = QGroupBox(
            lang.Lang(en="Bonus Tools", ja=u"おまけ機能（補助ツール）").output()
        )
        bonus_layout = QHBoxLayout(bonus_box)
        bonus_layout.setContentsMargins(8, 6, 8, 6)
        bonus_layout.setSpacing(6)

        self.open_backface_but = QPushButton(
            lang.Lang(
                en="Create Backface Mesh (Preserve UV / Inner Offset)...",
                ja=u"裏面メッシュ作成（UV 維持・内側オフセット）...",
            ).output()
        )
        self.open_backface_but.setMinimumHeight(26)
        self.open_backface_but.setToolTip(
            lang.Lang(
                en="Create a backface mesh from selected mesh or faces with reversed normals and live inward offset without breaking UVs.",
                ja=u"選択メッシュまたは選択フェースから、元メッシュと UV を壊さずに法線反転＋内側オフセットした裏面メッシュを作成します。",
            ).output()
        )
        self.open_backface_but.clicked.connect(self.open_backface_mesh_window)
        bonus_layout.addWidget(self.open_backface_but)
        layout.addWidget(bonus_box)

        return outer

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
                # 復元済でも現在シーンの対象メッシュが未バインド状態なら自動で修正中へ戻す
                if rec_status != "editing":
                    resolved_mesh = _resolve_target_mesh_for_record(
                        {"mesh_long": rec_mesh_long, "mesh_short": rec_mesh_short}
                    )
                    if resolved_mesh and cmds.objExists(resolved_mesh) and _get_skin_cluster(resolved_mesh) is None:
                        rec_status = "editing"
                        try:
                            data["status"] = "editing"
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

        # メモリ (RAM) 上に保持しているレコードも一覧へ統合する
        for mem_key, data in get_memory_records().items():
            if not isinstance(data, dict) or ("weights" not in data) or ("influences" not in data):
                continue
            records.append({
                "path": mem_key,
                "is_memory": True,
                "mesh_short": data.get("mesh_short", mem_key),
                "mesh_long": data.get("mesh_long", ""),
                "status": data.get("status", "editing"),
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

        self._update_combine_button_state()
        self._update_memory_only_checkbox_state()
        if hasattr(self, "_update_helper_bone_session_banner"):
            self._update_helper_bone_session_banner()
        if hasattr(self, "_update_joint_session_banner"):
            self._update_joint_session_banner()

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

    @staticmethod
    def _disable_auto_keyframe_temporarily():
        """処理中の意図しないキー上書きを防ぐためオートキーを一時停止し、元の状態を返す。"""
        try:
            prev_state = bool(cmds.autoKeyframe(query=True, state=True))
            if prev_state:
                cmds.autoKeyframe(state=False)
            return prev_state
        except Exception:
            return None

    @staticmethod
    def _restore_auto_keyframe_state(prev_state):
        """一時停止していたオートキーを元の状態へ戻す。"""
        if prev_state is True:
            try:
                cmds.autoKeyframe(state=True)
            except Exception:
                pass

    @staticmethod
    def _restore_locked_outliners_if_needed():
        """旧処理等で mainListConnection が lockedList* のまま残留したアウトライナーがあれば worldList へ修復する。"""
        try:
            if cmds.about(batch=True):
                return
        except Exception:
            return
        try:
            panels = cmds.getPanel(type="outlinerPanel") or []
        except Exception:
            panels = []
        for panel in panels:
            try:
                ed_name = cmds.outlinerPanel(panel, query=True, outlinerEditor=True)
            except Exception:
                ed_name = None
            if not ed_name:
                continue
            try:
                mlc = cmds.outlinerEditor(ed_name, query=True, mainListConnection=True) or ""
            except Exception:
                mlc = ""
            if str(mlc).startswith("lockedList"):
                try:
                    cmds.outlinerEditor(ed_name, edit=True, unlockMainConnection=True)
                except Exception:
                    pass
                try:
                    cmds.outlinerEditor(ed_name, edit=True, mainListConnection="worldList")
                except Exception:
                    pass

    @contextlib.contextmanager
    def _suspend_maya_ui_during_batch(self):
        """一括処理中に不要な選択監視ジョブとビューポート再描画を一時停止する（アウトライナー接続はロックしない）。"""
        prev_batch = bool(getattr(self, "_batch_running", False))
        self._batch_running = True

        editor = getattr(self, "editor", None)
        editor_job_paused = False
        if (
            editor is not None
            and not getattr(editor, "closed_flag", False)
            and getattr(editor, "scriptjob", False)
            and hasattr(editor, "remove_job")
        ):
            try:
                editor.remove_job()
                editor_job_paused = True
            except Exception:
                editor_job_paused = False

        refresh_suspended_here = False
        is_batch_mode = False
        try:
            is_batch_mode = bool(cmds.about(batch=True))
        except Exception:
            is_batch_mode = False

        if (not is_batch_mode) and (not prev_batch):
            try:
                cmds.refresh(suspend=True)
                refresh_suspended_here = True
            except Exception:
                refresh_suspended_here = False

        try:
            yield
        finally:
            if refresh_suspended_here:
                try:
                    cmds.refresh(suspend=False)
                except Exception:
                    pass
                try:
                    cmds.refresh()
                except Exception:
                    pass
            # 旧バージョン実行などで lockedList* が残留していれば worldList へ自動修復する
            self._restore_locked_outliners_if_needed()
            self._batch_running = prev_batch
            if (
                editor_job_paused
                and editor is not None
                and not getattr(editor, "closed_flag", False)
                and getattr(editor, "scriptjob", False)
                and hasattr(editor, "create_job")
            ):
                try:
                    editor.create_job()
                except Exception:
                    pass

    @staticmethod
    def _collect_skeleton_joints_for_meshes(target_meshes):
        """対象メッシュ群のスキンクラスタに紐づくスケルトン全ジョイントを収集する。"""
        seed_joints = []
        seen = set()
        for mesh_long in (target_meshes or []):
            sc = _get_skin_cluster(mesh_long)
            if not sc:
                continue
            infs = cmds.ls(cmds.skinCluster(sc, q=True, inf=True) or [], type="joint", long=True) or []
            for jnt in infs:
                if jnt not in seen and cmds.objExists(jnt):
                    seen.add(jnt)
                    seed_joints.append(jnt)
        if not seed_joints:
            return []

        roots = []
        seen_roots = set()
        for jnt in seed_joints:
            cur = jnt
            while True:
                parents = cmds.listRelatives(cur, parent=True, type="joint", fullPath=True) or []
                if not parents:
                    break
                cur = parents[0]
            if cur not in seen_roots:
                seen_roots.add(cur)
                roots.append(cur)

        all_joints = list(roots)
        seen_all = set(roots)
        for root in roots:
            desc = cmds.listRelatives(root, allDescendents=True, type="joint", fullPath=True) or []
            for child in desc:
                if child not in seen_all and cmds.objExists(child):
                    seen_all.add(child)
                    all_joints.append(child)
        return all_joints

    @classmethod
    def _inspect_skeleton_rotation_state(cls, target_meshes, edit_frame):
        """gotoBindPose 実行前にスケルトンの 0F 回転キー有無と現在の回転値を検査する。"""
        joints = cls._collect_skeleton_joints_for_meshes(target_meshes)
        pre_rot_map = {}
        keyed_at_edit_frame = 0
        non_zero_joints = 0

        for jnt in joints:
            try:
                rot = cmds.getAttr(jnt + ".rotate")[0]
                rot_tuple = (float(rot[0]), float(rot[1]), float(rot[2]))
            except Exception:
                rot_tuple = (0.0, 0.0, 0.0)
            pre_rot_map[jnt] = rot_tuple
            if any(abs(v) > 1e-4 for v in rot_tuple):
                non_zero_joints += 1

            if edit_frame is not None:
                found_key_at_frame = False
                for axis in ("X", "Y", "Z"):
                    attr = "{0}.rotate{1}".format(jnt, axis)
                    t_list = []
                    try:
                        t_list = cmds.keyframe(attr, q=True, timeChange=True) or []
                    except Exception:
                        t_list = []
                    if any(abs(float(t) - float(edit_frame)) <= 1e-4 for t in t_list):
                        found_key_at_frame = True
                        break
                if found_key_at_frame:
                    keyed_at_edit_frame += 1

        return {
            "joints": joints,
            "pre_rot_map": pre_rot_map,
            "keyed_at_edit_frame": keyed_at_edit_frame,
            "all_zero_rot": bool(joints) and (non_zero_joints == 0),
        }

    @staticmethod
    def _sanitize_rotations_after_bind_pose(pre_rot_map):
        """gotoBindPose 後に混入した微小ノイズを 0.0 へ丸め、大きく変化したボーン一覧を返す。"""
        drifted = []
        for jnt, pre_rot in (pre_rot_map or {}).items():
            if not cmds.objExists(jnt):
                continue
            try:
                cur_rot = cmds.getAttr(jnt + ".rotate")[0]
            except Exception:
                continue
            cleaned = []
            changed_small = False
            for val in cur_rot:
                fv = float(val)
                if 0.0 < abs(fv) < 1e-4:
                    cleaned.append(0.0)
                    changed_small = True
                else:
                    cleaned.append(fv)
            if changed_small:
                try:
                    if rig_cleanup_helper._is_attr_editable(jnt, "rotate"):
                        cmds.setAttr(jnt + ".rotate", cleaned[0], cleaned[1], cleaned[2], type="double3")
                except Exception:
                    pass
            # 実行前は (0, 0, 0) だったのに有意な回転が混入したボーンを検知する
            if all(abs(v) <= 1e-4 for v in pre_rot) and any(abs(v) > 1e-4 for v in cleaned):
                drifted.append((jnt.split("|")[-1], cleaned))
        return drifted

    def _confirm_non_hips_saved_joint(self, joints, is_using_cached=False):
        """記憶ジョイントが '[キャラ名]_Hips' でない場合にユーザーへ確認ダイアログを出し、採用ジョイント一覧（または None=中止）を返す。"""
        if not joints or all(_is_hips_named_joint(j) for j in joints):
            return list(joints)

        disp_names = ", ".join(j.split("|")[-1] for j in joints[:5])
        if len(joints) > 5:
            disp_names += " ..."
        hips_candidate = _find_hips_joint_in_skeleton(joints)
        hips_short = hips_candidate.split("|")[-1] if hips_candidate else None

        if is_using_cached:
            base_msg = lang.Lang(
                en="Saved Joint [{0}] does not match '[CharacterName]_Hips'.\nAre you sure you want to start with this joint?",
                ja=u"記憶ジョイント [{0}] は「[キャラ名等]_Hips」になっていません。\nこのまま修正を開始してよろしいですか？",
            ).output().format(disp_names)
        else:
            base_msg = lang.Lang(
                en="Joint to remember [{0}] does not match '[CharacterName]_Hips'.\nDo you want to continue and save this joint?",
                ja=u"記憶ジョイントに登録しようとしている [{0}] は「[キャラ名]_Hips」になっていません。\nこのまま続行してよろしいですか？",
            ).output().format(disp_names)

        if hips_short:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("SIWeightEditor Improve")
            box.setText(
                base_msg
                + lang.Lang(
                    en="\n\nFound Hips joint in the same skeleton: {0}",
                    ja=u"\n\n同じスケルトン内に「{0}」が見つかりました。",
                ).output().format(hips_short)
            )
            use_hips_btn = box.addButton(
                lang.Lang(
                    en="Use {0} & Continue",
                    ja=u"{0} を記憶して続行",
                ).output().format(hips_short),
                QMessageBox.AcceptRole,
            )
            keep_btn = box.addButton(
                lang.Lang(
                    en="Continue As Is",
                    ja=u"このまま続行",
                ).output(),
                QMessageBox.YesRole,
            )
            cancel_btn = box.addButton(
                lang.Lang(en="Cancel", ja=u"キャンセル").output(),
                QMessageBox.RejectRole,
            )
            box.setDefaultButton(use_hips_btn)
            box.exec_() if hasattr(box, "exec_") else box.exec()
            clicked = box.clickedButton()
            if clicked is use_hips_btn:
                return [hips_candidate]
            if clicked is keep_btn:
                return list(joints)
            return None

        ans = QMessageBox.warning(
            self,
            "SIWeightEditor Improve",
            base_msg,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return list(joints) if ans == QMessageBox.Yes else None

    def start_modeling_selected(self):
        """選択メッシュ・ジョイント（または記憶済みジョイント）に紐づくスキニングメッシュを JSON 記録し、解除・フリーズする。"""
        meshes = self._get_selected_polygon_transforms()
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        seed_nodes = list(meshes) + list(sel_joints)
        used_cached_joints = False

        # 未選択時（またはメッシュ・ジョイント以外を選択中）は一時保存されたジョイントを自動使用する
        if not seed_nodes and self._cached_joints:
            resolved_cached = _resolve_cached_joints(self._cached_joints)
            if resolved_cached:
                confirmed_cached = self._confirm_non_hips_saved_joint(resolved_cached, is_using_cached=True)
                if confirmed_cached is None:
                    self._set_status(
                        lang.Lang(
                            en="Cancelled because saved joint is not '[CharacterName]_Hips'.",
                            ja=u"記憶ジョイントが [キャラ名]_Hips ではないため開始を中止しました。",
                        ).output(),
                        error=True,
                    )
                    return
                if confirmed_cached != resolved_cached:
                    self._cached_joints = _save_last_seed_joints(confirmed_cached)
                    self._update_cached_joint_ui()
                seed_nodes = confirmed_cached
                sel_joints = confirmed_cached
                used_cached_joints = True

        if not seed_nodes:
            self._set_status(
                lang.Lang(
                    en="Please select a skinned polygon mesh or a joint.",
                    ja=u"スキニング済みのポリゴンメッシュまたはジョイントを選択してください。",
                ).output(),
                error=True,
            )
            return

        target_meshes = []
        seen = set()
        for m in meshes:
            if _get_skin_cluster(m) and m not in seen:
                seen.add(m)
                target_meshes.append(m)

        if self.include_shared_meshes_chk.isChecked() or (sel_joints and not target_meshes):
            shared = rig_cleanup_helper.find_meshes_sharing_skeleton(seed_nodes)
            for m in shared:
                if _get_skin_cluster(m) and m not in seen:
                    seen.add(m)
                    target_meshes.append(m)

        if not target_meshes:
            self._set_status(
                lang.Lang(
                    en="No skinned meshes found for the current selection or saved joint.",
                    ja=u"選択対象または記憶ジョイントに紐づくスキニング済みメッシュが見つかりませんでした。",
                ).output(),
                error=True,
            )
            return

        # 2 回目以降に未選択でも開始できるよう、今回使用したジョイントを一時保存する
        joints_to_remember = []
        if sel_joints and not used_cached_joints:
            joints_to_remember = list(sel_joints)
        elif not used_cached_joints:
            for mesh_long in target_meshes:
                sc = _get_skin_cluster(mesh_long)
                if sc:
                    infs = cmds.ls(cmds.skinCluster(sc, q=True, inf=True) or [], type="joint", long=True) or []
                    if infs:
                        joints_to_remember = [infs[0]]
                        break
        if joints_to_remember:
            confirmed_remember = self._confirm_non_hips_saved_joint(joints_to_remember, is_using_cached=False)
            if confirmed_remember is None:
                self._set_status(
                    lang.Lang(
                        en="Cancelled because joint to save is not '[CharacterName]_Hips'.",
                        ja=u"記憶ジョイントが [キャラ名]_Hips ではないため開始を中止しました。",
                    ).output(),
                    error=True,
                )
                return
            self._cached_joints = _save_last_seed_joints(confirmed_remember)
            self._update_cached_joint_ui()

        saved_frame = None
        edit_frame = None
        bind_pose_skipped_reason = None
        drifted_bones = []
        saved_paths = []
        started_names = []
        memory_fallback_reason = None
        reused_count = 0
        auto_saved_count = 0
        auto_saved_reasons = []

        self._update_memory_only_checkbox_state()
        use_skip_weight_save = bool(
            hasattr(self, "skip_weight_save_chk")
            and self.skip_weight_save_chk.isChecked()
        )
        use_memory_only = bool(
            (not use_skip_weight_save)
            and hasattr(self, "memory_only_chk")
            and self.memory_only_chk.isEnabled()
            and self.memory_only_chk.isChecked()
        )

        prev_autokey = self._disable_auto_keyframe_temporarily()
        total_meshes = len(target_meshes)
        prog_title = lang.Lang(
            en="Starting Model Edit...",
            ja=u"修正開始を実行中...",
        ).output()
        with progress_dialog.ModelEditProgressDialog(
            title=prog_title,
            total_items=total_meshes,
            parent=self,
        ) as prog:
            with self._suspend_maya_ui_during_batch():
                try:
                    if self.restore_frame_chk.isChecked():
                        prog.update_progress(
                            0.02,
                            message=lang.Lang(
                                en="Switching to reference frame...",
                                ja=u"基準フレームへ移動中...",
                            ).output(),
                            current_item=0,
                            force=True,
                        )
                        try:
                            saved_frame = float(cmds.currentTime(query=True))
                            edit_frame = float(self.edit_frame_spin.value())
                            self._saved_frame = saved_frame
                            if abs(saved_frame - edit_frame) > 1e-6:
                                cmds.currentTime(edit_frame, edit=True)
                        except Exception as exc:
                            print("ModelEdit frame switch warning:", exc)

                    cmds.undoInfo(openChunk=True, chunkName="SIWE_StartModelEdit")
                    try:
                        if self.bind_pose_chk.isChecked():
                            prog.update_progress(
                                0.05,
                                message=lang.Lang(
                                    en="Checking bind pose...",
                                    ja=u"バインドポーズを確認・調整中...",
                                ).output(),
                                current_item=0,
                                force=True,
                            )
                            pose_info = self._inspect_skeleton_rotation_state(target_meshes, edit_frame)
                            # 基準フレームに回転キーがある、または既に全ボーン Rotate=(0,0,0) の場合は古い dagPose による回転汚染を防ぐためスキップする
                            if edit_frame is not None and (pose_info["keyed_at_edit_frame"] > 0 or pose_info["all_zero_rot"]):
                                if pose_info["keyed_at_edit_frame"] > 0:
                                    bind_pose_skipped_reason = lang.Lang(
                                        en="Skipped gotoBindPose (frame {0} has rotation keyframes on {1} joint(s); protected from dagPose drift)",
                                        ja=u"gotoBindPose をスキップ（{0} フレームに回転キー {1} 本を検出：古い dagPose による回転混入を防止）",
                                    ).output().format(_format_frame_value(edit_frame), pose_info["keyed_at_edit_frame"])
                                else:
                                    bind_pose_skipped_reason = lang.Lang(
                                        en="Skipped gotoBindPose (all joints already at Rotate=(0,0,0) on frame {0})",
                                        ja=u"gotoBindPose をスキップ（{0} フレームの全ボーン回転が既に 0,0,0 の A ポーズのため保護）",
                                    ).output().format(_format_frame_value(edit_frame))
                            else:
                                try:
                                    cmds.select(target_meshes, replace=True)
                                    mel.eval("gotoBindPose;")
                                    drifted_bones = self._sanitize_rotations_after_bind_pose(pose_info["pre_rot_map"])
                                except Exception:
                                    pass

                        # メモリ保持モード時は Maya 標準ペイント等での外部ウェイト変更や未保存メッシュが無いか実検証する
                        if use_memory_only:
                            prog.update_progress(
                                0.07,
                                message=lang.Lang(
                                    en="Verifying weights against saved JSON...",
                                    ja=u"保存済み JSON とのウェイト差分を確認中...",
                                ).output(),
                                current_item=0,
                                force=True,
                            )
                            if is_weights_modified() or not has_any_disk_json_backup():
                                use_memory_only = False
                                memory_fallback_reason = lang.Lang(
                                    en="Switched to JSON save (weights modified or no JSON backup yet).",
                                    ja=u"安全のため JSON 保存へ自動切替しました（ウェイト変更あり／JSON 未保存）。",
                                ).output()
                            else:
                                for check_mesh in target_meshes:
                                    changed, reason_code = has_mesh_weights_changed_since_json(check_mesh)
                                    if changed:
                                        use_memory_only = False
                                        mark_weights_modified(reason_code)
                                        c_short = check_mesh.split("|")[-1]
                                        if reason_code == "no_json":
                                            memory_fallback_reason = lang.Lang(
                                                en="Switched to JSON save ({0} has no saved JSON backup yet).",
                                                ja=u"安全のため JSON 保存へ自動切替しました（{0} の JSON が未保存）。",
                                            ).output().format(c_short)
                                        else:
                                            memory_fallback_reason = lang.Lang(
                                                en="Switched to JSON save (detected weight change on {0}).",
                                                ja=u"安全のため JSON 保存へ自動切替しました（{0} のウェイト変更を検出）。",
                                            ).output().format(c_short)
                                        break

                        cmds.selectMode(object=True)
                        for idx, mesh_long in enumerate(target_meshes):
                            short_name = mesh_long.split("|")[-1]
                            start_r = 0.08 + 0.86 * (float(idx) / float(max(1, total_meshes)))
                            mid_r = 0.08 + 0.86 * ((float(idx) + 0.55) / float(max(1, total_meshes)))
                            end_r = 0.08 + 0.86 * ((float(idx) + 1.0) / float(max(1, total_meshes)))

                            if use_skip_weight_save:
                                rec_msg = lang.Lang(
                                    en="[{0}/{1}] {2} : Checking saved JSON weights...",
                                    ja=u"[{0}/{1}] {2} : 保存済み JSON とのウェイト一致を確認中...",
                                ).output().format(idx + 1, total_meshes, short_name)
                            elif use_memory_only:
                                rec_msg = lang.Lang(
                                    en="[{0}/{1}] {2} : Caching weights in memory (RAM)...",
                                    ja=u"[{0}/{1}] {2} : ウェイトをメモリ (RAM) へ退避中...",
                                ).output().format(idx + 1, total_meshes, short_name)
                            else:
                                rec_msg = lang.Lang(
                                    en="[{0}/{1}] {2} : Recording weights to JSON...",
                                    ja=u"[{0}/{1}] {2} : ウェイトを JSON へ記録中...",
                                ).output().format(idx + 1, total_meshes, short_name)

                            prog.update_progress(
                                start_r,
                                message=rec_msg,
                                current_item=idx,
                                force=True,
                            )
                            if use_skip_weight_save:
                                existing_json = find_disk_json_for_mesh(mesh_long)
                                if existing_json:
                                    changed, reason_code = has_mesh_weights_changed_since_json(
                                        mesh_long,
                                        json_path=existing_json,
                                    )
                                else:
                                    changed, reason_code = True, "no_json"

                                if not changed:
                                    # 既存 JSON と一致しているためディスク書き込みを行わず再利用マークのみ付与する
                                    mark_reused_json_editing(
                                        existing_json,
                                        mesh_long=mesh_long,
                                        saved_frame=saved_frame,
                                        edit_frame=edit_frame,
                                    )
                                    save_path = existing_json
                                    try:
                                        vtx_cnt = int(cmds.polyEvaluate(mesh_long, vertex=True) or 0)
                                    except Exception:
                                        vtx_cnt = 0
                                    reused_count += 1
                                    entry_label = "{0}({1}vtx) [{2}]".format(
                                        short_name,
                                        vtx_cnt,
                                        lang.Lang(en="Reuse", ja=u"再利用").output(),
                                    )
                                else:
                                    prog.update_progress(
                                        start_r + (mid_r - start_r) * 0.4,
                                        message=lang.Lang(
                                            en="[{0}/{1}] {2} : Auto-saving weights to JSON...",
                                            ja=u"[{0}/{1}] {2} : 差分・未保存を検出したため JSON へ自動保存中...",
                                        ).output().format(idx + 1, total_meshes, short_name),
                                        current_item=idx,
                                        force=True,
                                    )
                                    save_path, payload = export_mesh_skin_json(
                                        mesh_long,
                                        saved_frame=saved_frame,
                                        edit_frame=edit_frame,
                                    )
                                    unmark_reused_json_editing(save_path)
                                    auto_saved_count += 1
                                    if reason_code == "no_json":
                                        r_txt = lang.Lang(en="no JSON yet", ja=u"JSON 未保存").output()
                                    elif reason_code == "vertex_count_changed":
                                        r_txt = lang.Lang(en="vertex count changed", ja=u"頂点数変更").output()
                                    elif reason_code == "influences_changed":
                                        r_txt = lang.Lang(en="influences changed", ja=u"ボーン構成変更").output()
                                    elif reason_code == "weights_changed":
                                        r_txt = lang.Lang(en="weights changed", ja=u"ウェイト値変更").output()
                                    else:
                                        r_txt = lang.Lang(en="diff detected", ja=u"差分検出").output()
                                    auto_saved_reasons.append("{0} ({1})".format(short_name, r_txt))
                                    entry_label = "{0}({1}vtx) [{2}]".format(
                                        payload["mesh_short"],
                                        payload["vertex_count"],
                                        lang.Lang(en="Auto-saved", ja=u"自動保存").output(),
                                    )
                            elif use_memory_only:
                                save_path, payload = export_mesh_skin_memory(
                                    mesh_long,
                                    saved_frame=saved_frame,
                                    edit_frame=edit_frame,
                                )
                                entry_label = "{0}({1}vtx)".format(payload["mesh_short"], payload["vertex_count"])
                            else:
                                save_path, payload = export_mesh_skin_json(
                                    mesh_long,
                                    saved_frame=saved_frame,
                                    edit_frame=edit_frame,
                                )
                                unmark_reused_json_editing(save_path)
                                entry_label = "{0}({1}vtx)".format(payload["mesh_short"], payload["vertex_count"])
                            prog.update_progress(
                                mid_r,
                                message=lang.Lang(
                                    en="[{0}/{1}] {2} : Unbinding & freezing transforms...",
                                    ja=u"[{0}/{1}] {2} : バインド解除・フリーズ中...",
                                ).output().format(idx + 1, total_meshes, short_name),
                                current_item=idx,
                                force=True,
                            )
                            _detach_and_freeze_for_modeling(mesh_long)
                            saved_paths.append(save_path)
                            started_names.append(entry_label)
                            prog.update_progress(
                                end_r,
                                message=lang.Lang(
                                    en="[{0}/{1}] {2} : Done",
                                    ja=u"[{0}/{1}] {2} : 記録・解除完了",
                                ).output().format(idx + 1, total_meshes, short_name),
                                current_item=idx + 1,
                            )
                        cmds.select(target_meshes, replace=True)
                    except Exception as exc:
                        self._set_status(
                            lang.Lang(en="Error: {0}", ja=u"エラー: {0}").output().format(exc),
                            error=True,
                        )
                        raise
                    finally:
                        cmds.undoInfo(closeChunk=True)
                finally:
                    self._restore_auto_keyframe_state(prev_autokey)

            if (not use_memory_only) and saved_paths and ((not use_skip_weight_save) or auto_saved_count > 0):
                # 今回対象メッシュを JSON へ保存完了したためウェイト変更フラグを解除する
                clear_weights_modified()

            prog.update_progress(
                0.96,
                message=lang.Lang(
                    en="Updating list & applying symmetry settings...",
                    ja=u"一覧更新・シンメトリ設定を適用中...",
                ).output(),
                current_item=total_meshes,
                force=True,
            )
            self.reload_record_list(select_paths=saved_paths)
            sym_applied = self._apply_symmetry_setting_for_start()
            prog.finish_and_close(
                lang.Lang(en="Start completed.", ja=u"修正開始が完了しました。").output()
            )
        if use_skip_weight_save:
            if auto_saved_count == 0:
                short_msg = lang.Lang(
                    en="Ready ({0} mesh(es)): Reused existing JSON (No weight save) & unbound.",
                    ja=u"修正開始（{0} メッシュ）：ウェイト保存なし（既存 JSON 再利用）・解除完了。",
                ).output().format(reused_count)
            elif reused_count == 0:
                short_msg = lang.Lang(
                    en="Ready ({0} mesh(es)): Auto-saved JSON (missing/changed weights) & unbound.",
                    ja=u"修正開始（{0} メッシュ）：未保存・変更検出のため自動 JSON 保存・解除完了。",
                ).output().format(auto_saved_count)
            else:
                short_msg = lang.Lang(
                    en="Ready ({0} mesh(es)): Reused {1} / Auto-saved {2} & unbound.",
                    ja=u"修正開始（{0} メッシュ）：再利用 {1} 件 ／ 自動 JSON 保存 {2} 件・解除完了。",
                ).output().format(len(started_names), reused_count, auto_saved_count)
        elif use_memory_only:
            short_msg = lang.Lang(
                en="Ready ({0} mesh(es)): Cached in RAM (No JSON written) & unbound.",
                ja=u"修正開始（{0} メッシュ）：RAM保持（JSON保存なし）・解除完了。",
            ).output().format(len(started_names))
        else:
            short_msg = lang.Lang(
                en="Ready ({0} mesh(es)): Weights recorded & unbound.",
                ja=u"修正開始（{0} メッシュ）：ウェイト記録・解除完了。",
            ).output().format(len(started_names))
        if used_cached_joints:
            short_msg += lang.Lang(
                en=" | From saved joint",
                ja=u" ｜ 記憶ジョイント使用",
            ).output()
        if saved_frame is not None and edit_frame is not None:
            short_msg += lang.Lang(
                en=" | Frame: {0} -> {1}",
                ja=u" ｜ フレーム: {0} → {1}",
            ).output().format(_format_frame_value(saved_frame), _format_frame_value(edit_frame))
        sym_detail_line = None
        if sym_applied is not None:
            if sym_applied["enabled"]:
                sp_label = (
                    lang.Lang(en="Object", ja=u"オブジェクト").output()
                    if sym_applied["space"] == "object"
                    else lang.Lang(en="World", ja=u"ワールド").output()
                )
                ax_label = sym_applied["axis"].upper()
                short_msg += lang.Lang(
                    en=" | Symmetry: {0} {1}",
                    ja=u" ｜ シンメトリ: {0} {1}",
                ).output().format(sp_label, ax_label)
                sym_detail_line = lang.Lang(
                    en="Symmetry applied: ON ({0} / {1})",
                    ja=u"シンメトリ設定: ON（{0} / {1}）",
                ).output().format(sp_label, ax_label)
            else:
                short_msg += lang.Lang(
                    en=" | Symmetry: OFF",
                    ja=u" ｜ シンメトリ: OFF",
                ).output()
                sym_detail_line = lang.Lang(
                    en="Symmetry applied: OFF",
                    ja=u"シンメトリ設定: OFF",
                ).output()
        detail_lines = []
        if memory_fallback_reason:
            detail_lines.append(memory_fallback_reason)
        if auto_saved_reasons:
            detail_lines.append(
                lang.Lang(
                    en="Auto-saved JSON (safety guard): {0}",
                    ja=u"安全ガードにより自動 JSON 保存したメッシュ: {0}",
                ).output().format(", ".join(auto_saved_reasons))
            )
        if sym_detail_line:
            detail_lines.append(sym_detail_line)
        if used_cached_joints and self._cached_joints:
            detail_lines.append(
                lang.Lang(
                    en="Auto-started from saved joint: {0}",
                    ja=u"記憶ジョイントから自動開始: {0}",
                ).output().format(", ".join(j.split("|")[-1] for j in self._cached_joints[:5]))
            )
        if saved_frame is not None and edit_frame is not None:
            detail_lines.append(
                lang.Lang(
                    en="Frame switched: {0} -> {1} (will restore to {0} on finish)",
                    ja=u"フレーム移動: {0} → {1}（完了後に {0} へ復帰）",
                ).output().format(
                    _format_frame_value(saved_frame), _format_frame_value(edit_frame)
                )
            )
        if bind_pose_skipped_reason:
            detail_lines.append(bind_pose_skipped_reason)
        if drifted_bones:
            detail_lines.append(
                lang.Lang(
                    en="Warning: gotoBindPose changed rotation on {0} joint(s): {1}",
                    ja=u"注意: gotoBindPose により回転が変化したボーン ({0} 本): {1}",
                ).output().format(
                    len(drifted_bones),
                    ", ".join("{0}({1:.2f},{2:.2f},{3:.2f})".format(n, r[0], r[1], r[2]) for n, r in drifted_bones[:8]),
                )
            )
        detail_lines.append(lang.Lang(en="Target meshes:", ja=u"対象メッシュ一覧:").output())
        for item_name in started_names:
            detail_lines.append("  " + item_name)
        detail_msg = "\n".join(detail_lines)
        self._set_status(short_msg, error=False, detail=detail_msg)
        if self.editor is not None and not getattr(self.editor, "closed_flag", False):
            try:
                self.editor.get_set_skin_weight(cycle=True)
            except Exception:
                pass

    def select_recorded_mesh(self):
        """一覧で選択中の記録に対応するシーン内メッシュを選択する。"""
        recs = self._get_selected_records()
        if not recs:
            return
        found = []
        missing = []
        for rec in recs:
            target = _resolve_target_mesh_for_record(rec)
            if target and cmds.objExists(target):
                found.append(target)
            else:
                missing.append(rec["mesh_short"])
        if found:
            cmds.select(found, replace=True)
            self._set_status(
                lang.Lang(en="Selected {0} mesh(es).", ja=u"{0} 件のメッシュを選択しました。").output().format(len(found)),
                error=False,
            )
        else:
            self._set_status(
                lang.Lang(en="Mesh not found in scene: {0}", ja=u"シーン内にメッシュが見つかりません: {0}").output().format(", ".join(missing)),
                error=True,
            )

    def archive_selected_records_to_old(self):
        """一覧で選択中のディスク JSON ファイルを _old フォルダへ移動し一覧を更新する。"""
        recs = self._get_selected_records()
        if not recs:
            self._set_status(
                lang.Lang(
                    en="Select one or more JSON backup entries from the list to move to '_old'.",
                    ja=u"_old へ移動するバックアップを一覧から選択してください。",
                ).output(),
                error=True,
            )
            return

        disk_paths = []
        mem_skipped = 0
        for rec in recs:
            rec_path = rec.get("path") or ""
            if is_memory_record_path(rec_path):
                mem_skipped += 1
                continue
            unmark_reused_json_editing(rec_path)
            if os.path.isfile(rec_path):
                disk_paths.append(rec_path)

        if not disk_paths:
            self._set_status(
                lang.Lang(
                    en="No disk JSON files found in selection (RAM-only records cannot be moved to '_old').",
                    ja=u"移動対象のディスク JSON がありません（RAM 保持レコードは _old 移動対象外です）。",
                ).output(),
                error=True,
            )
            return

        try:
            moved = archive_json_files_to_old(disk_paths)
            self.reload_record_list()
            self._update_memory_only_checkbox_state()
            msg = lang.Lang(
                en="Moved {0} JSON file(s) to '_old'.",
                ja=u"選択した JSON {0} 件を _old フォルダへ移動しました。",
            ).output().format(len(moved))
            if mem_skipped > 0:
                msg += lang.Lang(
                    en=" (Skipped {0} RAM record(s))",
                    ja=u"（RAM 保持 {0} 件はスキップ）",
                ).output().format(mem_skipped)
            detail = "\n".join(
                "{0} -> {1}".format(os.path.basename(src), dst) for src, dst in moved
            )
            self._set_status(msg, error=False, detail=detail)
        except Exception as exc:
            self._set_status(
                lang.Lang(
                    en="Move to _old error: {0}",
                    ja=u"_old への移動エラー: {0}",
                ).output().format(exc),
                error=True,
            )

    def backup_all_json_records(self):
        """保存フォルダ内の全ウェイト JSON を _backups/<現在日時> フォルダへコピー保存する。"""
        try:
            res = backup_json_files_to_timestamp_dir()
            copied = res.get("copied") or []
            backup_dir = res.get("backup_dir")
            if not copied or not backup_dir:
                self._set_status(
                    lang.Lang(
                        en="No disk JSON files found to back up.",
                        ja=u"バックアップ対象となる保存済み JSON ファイルがありません。",
                    ).output(),
                    error=True,
                )
                return

            folder_name = os.path.basename(backup_dir)
            msg = lang.Lang(
                en="Backed up {0} JSON file(s) to '_backups/{1}'.",
                ja=u"JSON {0} 件を _backups/{1} へバックアップしました。",
            ).output().format(len(copied), folder_name)
            detail_lines = [
                lang.Lang(en="Backup Folder: {0}", ja=u"バックアップ先: {0}").output().format(backup_dir)
            ]
            for _src, dst in copied:
                detail_lines.append("  " + os.path.basename(dst))
            self._set_status(msg, error=False, detail="\n".join(detail_lines))
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Backup error: {0}", ja=u"バックアップエラー: {0}").output().format(exc),
                error=True,
            )

    def finish_modeling_selected(self, use_viewport_mesh=False):
        """修正後のメッシュをフリーズ・再バインドし、JSON からウェイトを復元・補間適用する。"""
        pairs = []
        missing_meshes = []

        if use_viewport_mesh:
            recs = self._get_selected_records()
            if not recs:
                self._set_status(
                    lang.Lang(
                        en="Select a recorded backup entry from the list.",
                        ja=u"適用する記録データを一覧から選択してください。",
                    ).output(),
                    error=True,
                )
                return
            meshes = self._get_selected_polygon_transforms()
            if not meshes:
                self._set_status(
                    lang.Lang(en="Select a target mesh in the viewport.", ja=u"適用先のメッシュをビューポートで選択してください。").output(),
                    error=True,
                )
                return
            pairs.append((recs[0], meshes[0]))
        else:
            # 修正完了ボタンでは「修正中」レコードを優先して一括復元する（修正中が 0 件のときだけ全件対象）
            self.reload_record_list()
            if not self._records:
                self._set_status(
                    lang.Lang(
                        en="No recorded JSON backups found.",
                        ja=u"復元可能な JSON バックアップが一覧にありません。",
                    ).output(),
                    error=True,
                )
                return
            editing_records = [r for r in self._records if r["status"] == "editing"]
            target_records = editing_records if editing_records else list(self._records)
            seen_targets = set()
            for rec in target_records:
                resolved_mesh = _resolve_target_mesh_for_record(rec)
                if resolved_mesh:
                    if resolved_mesh not in seen_targets:
                        seen_targets.add(resolved_mesh)
                        pairs.append((rec, resolved_mesh))
                else:
                    missing_meshes.append(rec["mesh_short"])
            if not pairs:
                self._set_status(
                    lang.Lang(
                        en="No recorded meshes exist in the current scene ({0} skipped).",
                        ja=u"現在のシーンに該当するメッシュが見つかりませんでした（未検出: {0} 件）。",
                    ).output().format(len(missing_meshes)),
                    error=True,
                    detail=lang.Lang(en="Missing meshes:\n  ", ja=u"未検出メッシュ:\n  ").output() + "\n  ".join(missing_meshes),
                )
                return

        restore_mode = self.restore_mode_combo.currentData() or "auto"
        smooth_iters = int(self.smooth_spin.value())
        clean_bind_pose = self.clean_bind_pose_chk.isChecked()
        use_frame_restore = self.restore_frame_chk.isChecked()
        edit_frame = float(self.edit_frame_spin.value())

        restored_paths = []
        restored_meshes = []
        failed_meshes = []
        summaries = []
        total_missing_bones = 0
        max_moved_joints = 0
        saved_frame_to_restore = None
        restored_frame_val = None

        prev_autokey = self._disable_auto_keyframe_temporarily()
        total_pairs = len(pairs)
        stage_labels = {
            "detach_freeze": lang.Lang(
                en="Unbinding & freezing transforms...",
                ja=u"既存バインド解除・フリーズ中...",
            ).output(),
            "rebind": lang.Lang(
                en="Rebinding skinCluster...",
                ja=u"スキンクラスタを再バインド中...",
            ).output(),
            "restore_index": lang.Lang(
                en="Restoring weights by vertex index...",
                ja=u"インデックス対応でウェイトを復元中...",
            ).output(),
            "restore_surface": lang.Lang(
                en="Computing weights by surface interpolation...",
                ja=u"サーフェス補間でウェイトを計算中...",
            ).output(),
            "apply_weights": lang.Lang(
                en="Applying weights to all vertices...",
                ja=u"全頂点へウェイトを一括適用中...",
            ).output(),
            "smooth": lang.Lang(
                en="Smoothing modified vertices...",
                ja=u"追加・移動頂点へスムースを適用中...",
            ).output(),
            "done": lang.Lang(
                en="Saving JSON status...",
                ja=u"JSON 状態を更新中...",
            ).output(),
        }
        prog_title = lang.Lang(
            en="Finishing & Restoring Weights...",
            ja=u"修正完了（再バインド＆復元）を実行中...",
        ).output()
        with progress_dialog.ModelEditProgressDialog(
            title=prog_title,
            total_items=total_pairs,
            parent=self,
        ) as prog:
            with self._suspend_maya_ui_during_batch():
                try:
                    # 再バインドは必ず基準（0）フレーム上で実行し、仮ポーズのままバインドされる事故を防ぐ
                    if use_frame_restore:
                        prog.update_progress(
                            0.02,
                            message=lang.Lang(
                                en="Switching to reference frame before rebind...",
                                ja=u"再バインドのため基準フレームへ移動中...",
                            ).output(),
                            current_item=0,
                            force=True,
                        )
                        try:
                            cur_frame = float(cmds.currentTime(query=True))
                            if abs(cur_frame - edit_frame) > 1e-6:
                                cmds.currentTime(edit_frame, edit=True)
                        except Exception as exc:
                            print("ModelEdit pre-restore frame switch warning:", exc)

                    cmds.undoInfo(openChunk=True, chunkName="SIWE_FinishModelEdit")
                    try:
                        cmds.selectMode(object=True)
                        span_r = 0.90 / float(max(1, total_pairs))
                        for idx, (rec, target_mesh) in enumerate(pairs):
                            short_name = target_mesh.split("|")[-1]
                            base_r = 0.04 + span_r * float(idx)
                            prog.update_progress(
                                base_r,
                                message=lang.Lang(
                                    en="[{0}/{1}] {2} : Loading JSON backup...",
                                    ja=u"[{0}/{1}] {2} : JSON バックアップを読み込み中...",
                                ).output().format(idx + 1, total_pairs, short_name),
                                current_item=idx,
                                force=True,
                            )
                            try:
                                payload = load_record_payload(rec["path"])
                                reused_info = get_reused_json_editing_info(rec["path"])
                                if saved_frame_to_restore is None:
                                    if reused_info is not None and reused_info.get("saved_frame") is not None:
                                        saved_frame_to_restore = float(reused_info["saved_frame"])
                                    elif payload.get("saved_frame") is not None:
                                        saved_frame_to_restore = float(payload["saved_frame"])

                                def _on_mesh_progress(sub_ratio, stage_key, _idx=idx, _base_r=base_r, _short=short_name):
                                    st_txt = stage_labels.get(stage_key, stage_key)
                                    prog.update_progress(
                                        _base_r + span_r * float(sub_ratio),
                                        message="[{0}/{1}] {2} : {3}".format(_idx + 1, total_pairs, _short, st_txt),
                                        current_item=_idx,
                                        force=(stage_key != "restore_surface"),
                                    )

                                result = finish_modeling_and_restore(
                                    target_mesh,
                                    payload,
                                    restore_mode=restore_mode,
                                    smooth_iters=smooth_iters,
                                    clean_orphaned_bind_pose=clean_bind_pose,
                                    progress_callback=_on_mesh_progress,
                                )
                                if reused_info is not None:
                                    # 既存 JSON 再利用モードでは状態が既に復元済み＆対象一致ならディスクへ書き戻さない
                                    unmark_reused_json_editing(rec["path"])
                                    if payload.get("status") != "restored" or payload.get("mesh_long") != target_mesh:
                                        payload["status"] = "restored"
                                        payload["mesh_long"] = target_mesh
                                        save_record_payload(rec["path"], payload)
                                else:
                                    payload["status"] = "restored"
                                    payload["mesh_long"] = target_mesh
                                    save_record_payload(rec["path"], payload)

                                restored_paths.append(rec["path"])
                                restored_meshes.append(target_mesh)
                                total_missing_bones += len(result["missing_infs"])
                                max_moved_joints = max(max_moved_joints, int(result.get("moved_joints", 0)))

                                m_tag = u"Idx" if result["method"] == "index" else u"Surf"
                                fb_reason = result.get("auto_fallback_reason")
                                if fb_reason:
                                    m_tag += u"(Auto->Surf)"
                                summaries.append(
                                    "{0} ({1}->{2} / {3})".format(
                                        short_name,
                                        result["orig_vtx_count"],
                                        result["new_vtx_count"],
                                        m_tag,
                                    )
                                )
                                prog.update_progress(
                                    base_r + span_r,
                                    message=lang.Lang(
                                        en="[{0}/{1}] {2} : Restored",
                                        ja=u"[{0}/{1}] {2} : 復元完了",
                                    ).output().format(idx + 1, total_pairs, short_name),
                                    current_item=idx + 1,
                                )
                            except Exception as mesh_exc:
                                # 1 メッシュ失敗しても残りの全メッシュの再バインドを必ず継続する
                                failed_meshes.append((short_name, str(mesh_exc)))
                                print("ModelEdit restore mesh error:", target_mesh, mesh_exc)
                                prog.update_progress(
                                    base_r + span_r,
                                    message=lang.Lang(
                                        en="[{0}/{1}] {2} : Failed (continuing...)",
                                        ja=u"[{0}/{1}] {2} : 失敗（次のメッシュへ続行）",
                                    ).output().format(idx + 1, total_pairs, short_name),
                                    current_item=idx + 1,
                                    force=True,
                                )
                        if restored_meshes:
                            cmds.select(restored_meshes, replace=True)
                    finally:
                        cmds.undoInfo(closeChunk=True)

                    # 全メッシュのウェイト復元完了後、事前に記録した元フレームへ復帰する
                    if use_frame_restore:
                        if saved_frame_to_restore is None:
                            saved_frame_to_restore = self._saved_frame
                        if saved_frame_to_restore is not None:
                            prog.update_progress(
                                0.96,
                                message=lang.Lang(
                                    en="Restoring original timeline frame...",
                                    ja=u"元のフレームへ復帰中...",
                                ).output(),
                                current_item=total_pairs,
                                force=True,
                            )
                            try:
                                cmds.currentTime(saved_frame_to_restore, edit=True)
                                restored_frame_val = saved_frame_to_restore
                            except Exception as exc:
                                print("ModelEdit restore frame warning:", exc)
                finally:
                    self._restore_auto_keyframe_state(prev_autokey)

            prog.update_progress(
                0.98,
                message=lang.Lang(
                    en="Refreshing backup list...",
                    ja=u"バックアップ一覧を更新中...",
                ).output(),
                current_item=total_pairs,
                force=True,
            )
            self.reload_record_list(select_paths=restored_paths)
            prog.finish_and_close(
                lang.Lang(en="Restore completed.", ja=u"再バインド・復元が完了しました。").output()
            )

        short_msg = lang.Lang(
            en="Restored {0} mesh(es)",
            ja=u"復元完了（{0} メッシュ）",
        ).output().format(len(summaries))
        if failed_meshes:
            short_msg += lang.Lang(
                en=" | Failed: {0}",
                ja=u" ｜ 失敗: {0} 件",
            ).output().format(len(failed_meshes))
        if restored_frame_val is not None:
            short_msg += lang.Lang(
                en=" | Frame: {0}",
                ja=u" ｜ フレーム復帰: {0}",
            ).output().format(_format_frame_value(restored_frame_val))
        if max_moved_joints > 0:
            short_msg += lang.Lang(
                en=" | Moved bones: {0}",
                ja=u" ｜ 位置変更ボーン: {0} 本",
            ).output().format(max_moved_joints)
        if missing_meshes:
            short_msg += lang.Lang(
                en=" | Skipped: {0}",
                ja=u" ｜ シーン外スキップ: {0} 件",
            ).output().format(len(missing_meshes))
        if total_missing_bones > 0:
            short_msg += lang.Lang(
                en=" | Missing bones: {0}",
                ja=u" ｜ 未検出ボーン: {0}",
            ).output().format(total_missing_bones)

        detail_lines = []
        if restored_frame_val is not None:
            detail_lines.append(
                lang.Lang(
                    en="Frame restored: {0} -> {1}",
                    ja=u"フレーム復帰: {0} → {1}",
                ).output().format(
                    _format_frame_value(edit_frame), _format_frame_value(restored_frame_val)
                )
            )
        detail_lines.append(
            lang.Lang(
                en="Restored meshes ({0}):",
                ja=u"復元メッシュ一覧 ({0} 件):",
            ).output().format(len(summaries))
        )
        for item in summaries:
            detail_lines.append("  " + item)
        if failed_meshes:
            detail_lines.append(
                lang.Lang(
                    en="Failed meshes ({0}) [kept as Editing]:",
                    ja=u"再バインド失敗メッシュ ({0} 件・修正中のまま保持):",
                ).output().format(len(failed_meshes))
            )
            for name, err_msg in failed_meshes:
                detail_lines.append("  {0}: {1}".format(name, err_msg))
        if missing_meshes:
            detail_lines.append(
                lang.Lang(
                    en="Skipped (not found in scene) ({0}):",
                    ja=u"シーン内に存在しないためスキップ ({0} 件):",
                ).output().format(len(missing_meshes))
            )
            for name in missing_meshes:
                detail_lines.append("  " + name)
        detail_msg = "\n".join(detail_lines)

        has_error = bool(failed_meshes)
        self._set_status(short_msg, error=has_error, detail=detail_msg)
        if self.editor is not None and not getattr(self.editor, "closed_flag", False):
            try:
                self.editor.get_set_skin_weight(cycle=True)
                self.editor.set_message(msg="- " + short_msg + " -", error=has_error)
            except Exception:
                pass

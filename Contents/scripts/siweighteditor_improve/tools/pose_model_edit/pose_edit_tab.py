# -*- coding: utf-8 -*-
"""ポーズモデル修正タブ（ポージング状態でのモデル修正＆Aポーズ逆算復元）の UI とハンドラ。"""

import os

from maya import cmds

from ... import lang
from ... import qt
from ...qt import *
from ..model_edit import core as model_edit_core
from ..model_edit import progress_dialog
from . import core as pose_core
from . import storage as pose_storage


class PoseEditTabMixin(object):
    """ポーズモデル修正タブの UI 構築とイベント処理を提供する Mixin。"""

    def _build_pose_edit_tab(self):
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
                en=(
                    "Modify skinned meshes directly in a posed frame (e.g., 190F) and restore them back to A-pose (0F).\n"
                    "Supports both vertex sculpting and topology changes (add/delete/extrude).\n"
                    "WARNING: Maya may crash during this process. Please save your scene before starting.\n"
                    "Note: Avoid Undo right after Finish / Discard, and avoid FBX export while mid-edit."
                ),
                ja=(
                    u"ポージング状態（例: 190F）のままモデルを修正し、Aポーズ（0F）へ逆算復元・再バインドする専用タブです。\n"
                    u"頂点移動だけでなく、エッジ追加・押し出し・面削除などのトポロジ変更にも対応します。\n"
                    u"【重要】処理中に Maya がクラッシュする可能性があるため、開始前に必ずシーンを保存してください。\n"
                    u"※ 完了 / 破棄直後の Undo は非推奨です（元へ戻す場合は破棄ボタンを使用）。修正中の FBX 書き出しは避けてください。"
                ),
            ).output()
        )
        guide_label.setWordWrap(True)
        qt.change_button_color(guide_label, textColor=[220, 220, 220], bgColor=[50, 52, 58])
        guide_label.setMargin(6)
        layout.addWidget(guide_label)

        prefs = pose_storage.load_pose_edit_prefs()

        # ステップ 1：ポーズ修正開始
        step1_box = QGroupBox(
            lang.Lang(
                en="Step 1 : Start Pose Model Edit (Bake Current Pose Shape -> Unbind)",
                ja=u"ステップ 1：ポーズ修正開始（現在フレームのポーズ形状で固定＆解除）",
            ).output()
        )
        step1_layout = QVBoxLayout(step1_box)
        step1_layout.setSpacing(4)

        frame_row = QHBoxLayout()
        frame_row.setContentsMargins(0, 0, 0, 0)
        frame_row.setSpacing(6)

        base_frame_lbl = QLabel(
            lang.Lang(en="Base A-Pose Frame:", ja=u"基準 Aポーズフレーム:").output()
        )
        frame_row.addWidget(base_frame_lbl)

        self.pose_base_frame_spin = QSpinBox(self)
        self.pose_base_frame_spin.setRange(-100000, 100000)
        self.pose_base_frame_spin.setValue(int(prefs.get("base_frame", 0)))
        self.pose_base_frame_spin.setMaximumWidth(76)
        self.pose_base_frame_spin.setToolTip(
            lang.Lang(
                en="Reference A-pose / bind pose frame to restore back to (default: 0)",
                ja=u"復元先となる Aポーズ / バインドポーズの基準フレーム（デフォルト: 0）",
            ).output()
        )
        self.pose_base_frame_spin.valueChanged.connect(self._on_pose_prefs_changed)
        frame_row.addWidget(self.pose_base_frame_spin)

        self.pose_current_frame_label = QLabel("")
        self.pose_current_frame_label.setStyleSheet("color: #9ec8f0;")
        frame_row.addWidget(self.pose_current_frame_label)
        frame_row.addStretch(1)
        step1_layout.addLayout(frame_row)

        # RAM のみ保持モード（2 層安全ガード付き）
        self.pose_memory_only_chk = QCheckBox(
            lang.Lang(
                en="Keep pose data in memory (RAM) without writing JSON (auto-backed up on scene save)",
                ja=u"JSON を書かずメモリ (RAM) に保持する（高速・シーン保存時のみ自動退避）",
            ).output()
        )
        self._syncing_pose_mem_chk = True
        try:
            self.pose_memory_only_chk.setChecked(bool(prefs.get("memory_only", False)))
        finally:
            self._syncing_pose_mem_chk = False
        self.pose_memory_only_chk.toggled.connect(self._on_pose_memory_only_toggled)
        step1_layout.addWidget(self.pose_memory_only_chk)

        # シンメトリ設定行（非対称ポーズ検出時は開始時に自動 OFF＋警告）
        sym_row = QHBoxLayout()
        sym_row.setContentsMargins(0, 0, 0, 0)
        sym_row.setSpacing(6)

        self.pose_symmetry_chk = QCheckBox(
            lang.Lang(en="Symmetry on start:", ja=u"開始時にシンメトリ ON:").output()
        )
        self.pose_symmetry_chk.setToolTip(
            lang.Lang(
                en="Auto-disabled with warning if the posed mesh is asymmetric along the chosen axis.",
                ja=u"指定軸に対してポーズ形状が非対称な場合は、開始時に自動で OFF へ切り替わります。",
            ).output()
        )
        sym_row.addWidget(self.pose_symmetry_chk)

        self.pose_sym_space_group = QButtonGroup(self)
        self.pose_sym_space_obj_rb = QRadioButton(lang.Lang(en="Object", ja=u"オブジェクト").output())
        self.pose_sym_space_world_rb = QRadioButton(lang.Lang(en="World", ja=u"ワールド").output())
        self.pose_sym_space_group.addButton(self.pose_sym_space_obj_rb)
        self.pose_sym_space_group.addButton(self.pose_sym_space_world_rb)
        sym_row.addWidget(self.pose_sym_space_obj_rb)
        sym_row.addWidget(self.pose_sym_space_world_rb)

        sym_sep = QLabel("|")
        sym_sep.setStyleSheet("color: #777d88;")
        sym_row.addWidget(sym_sep)

        self.pose_sym_axis_group = QButtonGroup(self)
        self.pose_sym_axis_x_rb = QRadioButton("X")
        self.pose_sym_axis_y_rb = QRadioButton("Y")
        self.pose_sym_axis_z_rb = QRadioButton("Z")
        self.pose_sym_axis_group.addButton(self.pose_sym_axis_x_rb)
        self.pose_sym_axis_group.addButton(self.pose_sym_axis_y_rb)
        self.pose_sym_axis_group.addButton(self.pose_sym_axis_z_rb)
        sym_row.addWidget(self.pose_sym_axis_x_rb)
        sym_row.addWidget(self.pose_sym_axis_y_rb)
        sym_row.addWidget(self.pose_sym_axis_z_rb)
        sym_row.addStretch(1)
        step1_layout.addLayout(sym_row)

        self._syncing_pose_sym_ui = True
        try:
            self.pose_symmetry_chk.setChecked(bool(prefs.get("symmetry_enabled", False)))
            if prefs.get("symmetry_space", "world") == "object":
                self.pose_sym_space_obj_rb.setChecked(True)
            else:
                self.pose_sym_space_world_rb.setChecked(True)
            saved_axis = prefs.get("symmetry_axis", "x")
            if saved_axis == "y":
                self.pose_sym_axis_y_rb.setChecked(True)
            elif saved_axis == "z":
                self.pose_sym_axis_z_rb.setChecked(True)
            else:
                self.pose_sym_axis_x_rb.setChecked(True)
        finally:
            self._syncing_pose_sym_ui = False

        self._update_pose_symmetry_radio_enabled()
        self.pose_symmetry_chk.toggled.connect(self._on_pose_symmetry_ui_changed)
        self.pose_sym_space_obj_rb.toggled.connect(self._on_pose_symmetry_ui_changed)
        self.pose_sym_space_world_rb.toggled.connect(self._on_pose_symmetry_ui_changed)
        self.pose_sym_axis_x_rb.toggled.connect(self._on_pose_symmetry_ui_changed)
        self.pose_sym_axis_y_rb.toggled.connect(self._on_pose_symmetry_ui_changed)
        self.pose_sym_axis_z_rb.toggled.connect(self._on_pose_symmetry_ui_changed)

        self.pose_start_but = QPushButton(
            lang.Lang(
                en="Start Pose Edit on Selected Mesh (Bake Current Frame Shape)",
                ja=u"選択メッシュでポーズ修正開始（現在フレームの形状で固定）",
            ).output()
        )
        self.pose_start_but.setMinimumHeight(34)
        qt.change_button_color(self.pose_start_but, textColor=[255, 255, 255], bgColor=[62, 118, 178])
        self.pose_start_but.clicked.connect(self.start_pose_edit_selected)
        step1_layout.addWidget(self.pose_start_but)

        layout.addWidget(step1_box)

        # 記録一覧テーブル
        list_box = QGroupBox(
            lang.Lang(
                en="Pose Edit Records (JSON / RAM)",
                ja=u"ポーズ修正中の記録一覧（JSON / RAM）",
            ).output()
        )
        list_layout = QVBoxLayout(list_box)
        list_layout.setSpacing(4)

        self.pose_table = QTableWidget(0, 6, self)
        self.pose_table.setHorizontalHeaderLabels(
            [
                lang.Lang(en="Mesh", ja=u"メッシュ").output(),
                lang.Lang(en="Status", ja=u"ステータス").output(),
                lang.Lang(en="Frames", ja=u"フレーム").output(),
                lang.Lang(en="Verts", ja=u"頂点数").output(),
                lang.Lang(en="Bones", ja=u"ボーン数").output(),
                lang.Lang(en="Saved At", ja=u"保存日時").output(),
            ]
        )
        self.pose_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.pose_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.pose_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.pose_table.verticalHeader().setVisible(False)
        self.pose_table.horizontalHeader().setStretchLastSection(True)
        self.pose_table.setColumnWidth(0, 130)
        self.pose_table.setColumnWidth(1, 112)
        self.pose_table.setColumnWidth(2, 86)
        self.pose_table.setColumnWidth(3, 56)
        self.pose_table.setColumnWidth(4, 56)
        self.pose_table.setMinimumHeight(130)
        list_layout.addWidget(self.pose_table)

        rec_btn_row1 = QHBoxLayout()
        rec_btn_row1.setSpacing(4)

        self.pose_refresh_but = QPushButton(lang.Lang(en="Refresh", ja=u"一覧を更新").output())
        self.pose_refresh_but.clicked.connect(self.reload_pose_record_list)
        rec_btn_row1.addWidget(self.pose_refresh_but)

        self.pose_select_editing_but = QPushButton(lang.Lang(en="Select Editing", ja=u"修正中を選択").output())
        self.pose_select_editing_but.clicked.connect(self.select_editing_pose_records)
        rec_btn_row1.addWidget(self.pose_select_editing_but)

        self.pose_select_mesh_but = QPushButton(lang.Lang(en="Select Mesh", ja=u"対象メッシュを選択").output())
        self.pose_select_mesh_but.clicked.connect(self.select_pose_record_meshes)
        rec_btn_row1.addWidget(self.pose_select_mesh_but)

        self.pose_open_dir_but = QPushButton(lang.Lang(en="Open JSON Folder", ja=u"JSON フォルダ").output())
        self.pose_open_dir_but.clicked.connect(self.open_pose_storage_folder)
        rec_btn_row1.addWidget(self.pose_open_dir_but)

        list_layout.addLayout(rec_btn_row1)

        rec_btn_row2 = QHBoxLayout()
        rec_btn_row2.setSpacing(4)

        self.pose_discard_but = QPushButton(
            lang.Lang(
                en="Discard Changes & Restore Original A-Pose",
                ja=u"修正を破棄して元の Aポーズへ戻す",
            ).output()
        )
        self.pose_discard_but.setToolTip(
            lang.Lang(
                en="Discards pose modifications and restores the original 0F mesh and skin weights.",
                ja=u"ポーズ空間での修正を破棄し、開始前の 0F 形状・UV・マテリアル・ウェイトへ戻します。",
            ).output()
        )
        qt.change_button_color(self.pose_discard_but, textColor=[255, 220, 175], bgColor=[115, 76, 48])
        self.pose_discard_but.clicked.connect(self.discard_pose_edit_selected)
        rec_btn_row2.addWidget(self.pose_discard_but, 2)

        self.pose_delete_rec_but = QPushButton(lang.Lang(en="Delete Record", ja=u"選択レコード削除").output())
        self.pose_delete_rec_but.clicked.connect(self.delete_selected_pose_records)
        rec_btn_row2.addWidget(self.pose_delete_rec_but, 1)

        list_layout.addLayout(rec_btn_row2)
        layout.addWidget(list_box, 1)

        # ステップ 2：ポーズ修正完了＆Aポーズ逆算復元
        step2_box = QGroupBox(
            lang.Lang(
                en="Step 2 : Finish Pose Edit (Inverse Restore to A-Pose & Rebind)",
                ja=u"ステップ 2：ポーズ修正完了（Aポーズへ逆算復元＆再バインド）",
            ).output()
        )
        step2_layout = QVBoxLayout(step2_box)
        step2_layout.setSpacing(4)

        opt_row = QHBoxLayout()
        opt_row.setContentsMargins(0, 0, 0, 0)
        opt_row.setSpacing(6)

        smooth_lbl = QLabel(
            lang.Lang(en="Weight Smooth (changed verts only):", ja=u"変更頂点ウェイトスムース回数:").output()
        )
        opt_row.addWidget(smooth_lbl)

        self.pose_smooth_spin = QSpinBox(self)
        self.pose_smooth_spin.setRange(0, 5)
        self.pose_smooth_spin.setValue(0)
        self.pose_smooth_spin.setMaximumWidth(56)
        self.pose_smooth_spin.setToolTip(
            lang.Lang(
                en="Smooths weights only on newly added or moved vertices while anchoring unedited vertices.",
                ja=u"新規追加または移動した頂点のみウェイトをスムースします（未移動頂点のウェイトは固定されます）。",
            ).output()
        )
        opt_row.addWidget(self.pose_smooth_spin)

        self.pose_clean_bind_pose_chk = QCheckBox(
            lang.Lang(en="Clean orphaned bindPose", ja=u"孤立 bindPose を整理").output()
        )
        self.pose_clean_bind_pose_chk.setChecked(True)
        opt_row.addWidget(self.pose_clean_bind_pose_chk)
        opt_row.addStretch(1)
        step2_layout.addLayout(opt_row)

        self.pose_return_base_frame_chk = QCheckBox(
            lang.Lang(
                en="Move to A-Pose base frame after finish (Recommended)",
                ja=u"完了後に Aポーズ基準フレームへ移動する（推奨）",
            ).output()
        )
        self.pose_return_base_frame_chk.setChecked(bool(prefs.get("return_to_base_frame", True)))
        self.pose_return_base_frame_chk.setToolTip(
            lang.Lang(
                en="ON: Stays at base A-pose frame (0F).\nOFF: Returns to pose frame if all restored meshes share the same pose frame.",
                ja=u"ON：完了後に基準 Aポーズフレーム（0F）へ留まります。\nOFF：全対象が同一ポーズフレームの場合のみ元のポーズフレームへ戻します。",
            ).output()
        )
        self.pose_return_base_frame_chk.toggled.connect(self._on_pose_prefs_changed)
        step2_layout.addWidget(self.pose_return_base_frame_chk)

        # 完了後に開始フレームへ戻し、「モデル / ボーン修正」の修正開始を自動実行する設定
        self.pose_auto_start_model_edit_chk = QCheckBox(
            lang.Lang(
                en="After finish, move to start pose frame & auto-start 'Model / Bone Edit' (for 0F mirror/edit)",
                ja=u"完了後に開始フレームへ移動し、「モデル / ボーン修正」の修正開始を自動実行（0F ミラー等へ連携）",
            ).output()
        )
        self.pose_auto_start_model_edit_chk.setChecked(bool(prefs.get("auto_start_model_edit", False)))
        self.pose_auto_start_model_edit_chk.setToolTip(
            lang.Lang(
                en=(
                    "After inverse restore and rebind, moves to the pose start frame, selects restored mesh(es),\n"
                    "switches to 'Model / Bone Edit', and automatically runs Start Editing (saves the pose frame,\n"
                    "then moves to 0F A/T-pose for smooth mirroring and returns to the pose frame on finish)."
                ),
                ja=(
                    u"逆算復元・再バインド完了後にポーズ修正を開始したフレームへ移動し、復元メッシュを選択して\n"
                    u"「モデル / ボーン修正」タブの修正開始を自動実行します。\n"
                    u"モデル修正側が元のポーズフレームを記憶したうえで 0F（A/T ポーズ）へ移動・解除するため、\n"
                    u"そのまま 0F でミラー修正を行い、完了後に元のポーズフレームへ戻れます。"
                ),
            ).output()
        )
        self.pose_auto_start_model_edit_chk.toggled.connect(self._on_pose_auto_start_model_edit_toggled)
        step2_layout.addWidget(self.pose_auto_start_model_edit_chk)
        self._update_pose_finish_frame_options()

        finish_btn_row = QHBoxLayout()
        finish_btn_row.setSpacing(6)

        self.pose_finish_all_but = QPushButton(
            lang.Lang(
                en="Finish Pose Edit (Restore All Editing Meshes to A-Pose)",
                ja=u"ポーズ修正完了（全修正中メッシュを Aポーズへ逆算＆再バインド）",
            ).output()
        )
        self.pose_finish_all_but.setMinimumHeight(34)
        self.pose_finish_all_but.setToolTip(
            lang.Lang(
                en="Inverse-transforms all editing meshes back to A-pose and rebinds them.",
                ja=u"修正中の全メッシュを Aポーズへ逆算変換して再バインドします。",
            ).output()
        )
        qt.change_button_color(self.pose_finish_all_but, textColor=[255, 255, 255], bgColor=[54, 138, 86])
        self.pose_finish_all_but.clicked.connect(self.finish_all_pose_edits)
        finish_btn_row.addWidget(self.pose_finish_all_but, 2)

        self.pose_finish_selected_but = QPushButton(
            lang.Lang(en="Apply to Selected", ja=u"選択メッシュへ適用").output()
        )
        self.pose_finish_selected_but.setMinimumHeight(34)
        self.pose_finish_selected_but.setToolTip(
            lang.Lang(
                en="Applies inverse restore only to selected records/meshes, leaving other editing records intact.",
                ja=u"選択したレコードまたはメッシュのみ Aポーズへ逆算復元します（他レコードは修正中のまま維持）。",
            ).output()
        )
        qt.change_button_color(self.pose_finish_selected_but, textColor=[235, 245, 255], bgColor=[66, 98, 132])
        self.pose_finish_selected_but.clicked.connect(self.finish_selected_pose_edits)
        finish_btn_row.addWidget(self.pose_finish_selected_but, 1)

        step2_layout.addLayout(finish_btn_row)
        layout.addWidget(step2_box)

        self._update_pose_current_frame_label()
        self._update_pose_memory_only_checkbox_state()
        return outer

    def _update_pose_current_frame_label(self):
        """現在のタイムラインフレームをラベルへ表示する。"""
        if not hasattr(self, "pose_current_frame_label"):
            return
        try:
            cur_f = model_edit_core._format_frame_value(cmds.currentTime(query=True))
        except Exception:
            cur_f = "?"
        self.pose_current_frame_label.setText(
            lang.Lang(
                en="(Current Frame: {0}F)",
                ja=u"（現在のフレーム: {0}F）",
            ).output().format(cur_f)
        )

    def _update_pose_symmetry_radio_enabled(self):
        enabled = bool(self.pose_symmetry_chk.isChecked())
        for rb in (
            self.pose_sym_space_obj_rb,
            self.pose_sym_space_world_rb,
            self.pose_sym_axis_x_rb,
            self.pose_sym_axis_y_rb,
            self.pose_sym_axis_z_rb,
        ):
            rb.setEnabled(enabled)

    def _get_pose_symmetry_ui_settings(self):
        enabled = bool(self.pose_symmetry_chk.isChecked())
        space = "object" if self.pose_sym_space_obj_rb.isChecked() else "world"
        if self.pose_sym_axis_y_rb.isChecked():
            axis = "y"
        elif self.pose_sym_axis_z_rb.isChecked():
            axis = "z"
        else:
            axis = "x"
        return enabled, space, axis

    def _on_pose_symmetry_ui_changed(self, *_args):
        self._update_pose_symmetry_radio_enabled()
        if getattr(self, "_syncing_pose_sym_ui", False):
            return
        self._on_pose_prefs_changed()

    def _update_pose_finish_frame_options(self):
        """自動連携チェックボックスの状態に応じて完了後フレーム移動チェックの有効状態を更新する。"""
        if not hasattr(self, "pose_return_base_frame_chk") or not hasattr(self, "pose_auto_start_model_edit_chk"):
            return
        auto_on = bool(self.pose_auto_start_model_edit_chk.isChecked())
        self.pose_return_base_frame_chk.setEnabled(not auto_on)
        if auto_on:
            self.pose_return_base_frame_chk.setToolTip(
                lang.Lang(
                    en="Overridden while 'auto-start Model / Bone Edit' is enabled (moves to start pose frame first).",
                    ja=u"「モデル / ボーン修正を自動実行」が ON の間は、開始フレームへ移動して連携する動作が優先されます。",
                ).output()
            )
        else:
            self.pose_return_base_frame_chk.setToolTip(
                lang.Lang(
                    en="ON: Stays at base A-pose frame (0F).\nOFF: Returns to pose frame if all restored meshes share the same pose frame.",
                    ja=u"ON：完了後に基準 Aポーズフレーム（0F）へ留まります。\nOFF：全対象が同一ポーズフレームの場合のみ元のポーズフレームへ戻します。",
                ).output()
            )

    def _on_pose_auto_start_model_edit_toggled(self, *_args):
        self._update_pose_finish_frame_options()
        self._on_pose_prefs_changed()

    def _on_pose_prefs_changed(self, *_args):
        if getattr(self, "_syncing_pose_sym_ui", False) or getattr(self, "_syncing_pose_mem_chk", False):
            return
        enabled, space, axis = self._get_pose_symmetry_ui_settings()
        pose_storage.save_pose_edit_prefs(
            {
                "base_frame": int(self.pose_base_frame_spin.value()),
                "memory_only": bool(self.pose_memory_only_chk.isChecked()),
                "return_to_base_frame": bool(self.pose_return_base_frame_chk.isChecked()),
                "auto_start_model_edit": bool(
                    self.pose_auto_start_model_edit_chk.isChecked()
                    if hasattr(self, "pose_auto_start_model_edit_chk")
                    else False
                ),
                "symmetry_enabled": enabled,
                "symmetry_space": space,
                "symmetry_axis": axis,
            }
        )

    def _on_pose_memory_only_toggled(self, checked):
        if getattr(self, "_syncing_pose_mem_chk", False):
            return
        pose_storage.save_pose_edit_prefs({"memory_only": bool(checked)})

    def _update_pose_memory_only_checkbox_state(self):
        """ポーズ修正用 RAM モードの 2 層安全ガード状態を更新する。"""
        if not hasattr(self, "pose_memory_only_chk"):
            return
        shiboken_mod = getattr(qt, "shiboken", None)
        if shiboken_mod is not None and hasattr(shiboken_mod, "isValid"):
            if (not shiboken_mod.isValid(self)) or (not shiboken_mod.isValid(self.pose_memory_only_chk)):
                return

        # ウェイト変更済みならディスク JSON 走査をスキップして即時無効化する
        w_mod = model_edit_core.is_weights_modified()
        has_disk = True if w_mod else pose_storage.has_any_pose_disk_json()
        can_use_mem = bool(has_disk and (not w_mod))

        self.pose_memory_only_chk.setEnabled(can_use_mem)
        if not can_use_mem:
            if self.pose_memory_only_chk.isChecked():
                self._syncing_pose_mem_chk = True
                try:
                    self.pose_memory_only_chk.setChecked(False)
                finally:
                    self._syncing_pose_mem_chk = False
            if w_mod:
                tip = lang.Lang(
                    en="Disabled because weights were modified. Save JSON once before enabling RAM mode.",
                    ja=u"ウェイトが調整されたため、安全のため次回はディスク JSON 保存へ自動切替されています。",
                ).output()
            else:
                tip = lang.Lang(
                    en="Disabled until at least one pose JSON backup exists on disk.",
                    ja=u"安全のため、初回はディスクへポーズ JSON を保存するまで RAM モードは選択できません。",
                ).output()
            self.pose_memory_only_chk.setToolTip(tip)
        else:
            self.pose_memory_only_chk.setToolTip(
                lang.Lang(
                    en="Keeps pose data in RAM with zero disk writes during normal ops (auto-backed up on scene save).",
                    ja=u"通常操作時はディスク書き込みゼロで RAM 保持します（シーン保存直前のみ自動退避）。",
                ).output()
            )

    def reload_pose_record_list(self, preserve_selection=False):
        """ポーズ修正用 JSON / RAM レコード一覧を実シーン照合付きで再読み込みする。"""
        selected_keys = set()
        if preserve_selection and hasattr(self, "pose_table") and getattr(self, "_pose_records", None):
            for rec in self._get_selected_pose_records():
                key = rec.get("record_id") or pose_storage.normalize_pose_record_key(rec.get("path", ""))
                if key:
                    selected_keys.add(key)

        self._update_pose_current_frame_label()
        self._pose_records = pose_storage.list_all_pose_records()
        self._update_pose_memory_only_checkbox_state()

        if not hasattr(self, "pose_table"):
            return

        self.pose_table.setRowCount(0)
        for row_idx, rec in enumerate(self._pose_records):
            self.pose_table.insertRow(row_idx)
            sync_info = rec.get("sync") or {}
            eff = sync_info.get("effective_status", rec.get("status", "editing"))
            is_mem = bool(rec.get("is_memory", False))

            if eff == "editing":
                status_text = (
                    lang.Lang(en="Editing [RAM]", ja=u"ポーズ修正中 [RAM]").output()
                    if is_mem
                    else lang.Lang(en="Editing", ja=u"ポーズ修正中").output()
                )
                status_color = QColor(255, 200, 110)
            elif eff == "restored":
                status_text = (
                    lang.Lang(en="Restored [RAM]", ja=u"復元済 [RAM]").output()
                    if is_mem
                    else lang.Lang(en="Restored", ja=u"復元済").output()
                )
                status_color = QColor(145, 230, 160)
            elif eff == "undo_start_detected":
                status_text = lang.Lang(en="Start Undone", ja=u"開始Undo検出").output()
                status_color = QColor(255, 145, 110)
            elif eff == "duplicate_id":
                status_text = lang.Lang(en="Duplicate ID", ja=u"ID重複").output()
                status_color = QColor(255, 110, 110)
            else:
                status_text = lang.Lang(en="Missing", ja=u"メッシュ不在").output()
                status_color = QColor(180, 180, 180)

            pf = model_edit_core._format_frame_value(rec.get("pose_frame", 0))
            bf = model_edit_core._format_frame_value(rec.get("base_frame", 0))
            frame_str = "{0}F -> {1}F".format(pf, bf)

            vals = [
                rec.get("mesh_short", ""),
                status_text,
                frame_str,
                str(rec.get("vertex_count", 0)),
                str(rec.get("bone_count", 0)),
                rec.get("saved_at", ""),
            ]
            for col_idx, text in enumerate(vals):
                item = QTableWidgetItem(text)
                if col_idx == 1:
                    item.setForeground(status_color)
                if col_idx in (2, 3, 4):
                    item.setTextAlignment(Qt.AlignCenter)
                self.pose_table.setItem(row_idx, col_idx, item)

            if selected_keys:
                rec_key = rec.get("record_id") or pose_storage.normalize_pose_record_key(rec.get("path", ""))
                if rec_key in selected_keys:
                    self.pose_table.selectRow(row_idx)

        try:
            vp = self.pose_table.viewport()
            if vp is not None:
                vp.update()
        except Exception:
            pass

    def _get_selected_pose_records(self):
        rows = sorted(set(idx.row() for idx in self.pose_table.selectedIndexes()))
        return [self._pose_records[r] for r in rows if 0 <= r < len(self._pose_records)]

    def select_editing_pose_records(self):
        """テーブル内のポーズ修正中レコードをすべて選択する。"""
        self.pose_table.clearSelection()
        selected_cnt = 0
        for row_idx, rec in enumerate(self._pose_records):
            eff = (rec.get("sync") or {}).get("effective_status", rec.get("status", ""))
            if eff == "editing":
                self.pose_table.selectRow(row_idx)
                selected_cnt += 1
        self._set_status(
            lang.Lang(
                en="Selected {0} editing pose record(s).",
                ja=u"ポーズ修正中のレコードを {0} 件選択しました。",
            ).output().format(selected_cnt)
        )

    def select_pose_record_meshes(self):
        """選択中レコードに対応するシーン内メッシュをビューポートで選択する。"""
        recs = self._get_selected_pose_records()
        if not recs:
            self._set_status(
                lang.Lang(en="Select one or more pose records first.", ja=u"先に一覧からレコードを選択してください。").output(),
                error=True,
            )
            return
        targets = []
        for rec in recs:
            mesh_long, _, _ = pose_storage.resolve_target_mesh_for_pose_record(rec)
            if mesh_long and cmds.objExists(mesh_long) and mesh_long not in targets:
                targets.append(mesh_long)
        if not targets:
            self._set_status(
                lang.Lang(en="No matching meshes found in scene.", ja=u"シーン内に対象メッシュが見つかりませんでした。").output(),
                error=True,
            )
            return
        cmds.select(targets, replace=True)
        self._set_status(
            lang.Lang(en="Selected {0} mesh(es) in viewport.", ja=u"対象メッシュを {0} 件選択しました。").output().format(len(targets))
        )

    def open_pose_storage_folder(self):
        """ポーズ修正用 JSON 保存フォルダを OS のファイルエクスプローラで開く。"""
        target_dir = pose_storage.active_pose_storage_dir()
        try:
            os.startfile(target_dir)
            self._set_status(
                lang.Lang(en="Opened pose JSON folder: {0}", ja=u"ポーズ JSON フォルダを開きました: {0}").output().format(target_dir)
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Failed to open folder: {0}", ja=u"フォルダを開けませんでした: {0}").output().format(exc),
                error=True,
            )

    def delete_selected_pose_records(self):
        """選択中のポーズ修正レコード（JSON / RAM および非表示バックアップ）を削除する。"""
        recs = self._get_selected_pose_records()
        if not recs:
            self._set_status(
                lang.Lang(en="Select records to delete.", ja=u"削除するレコードを選択してください。").output(),
                error=True,
            )
            return
        ans = QMessageBox.question(
            self,
            "SIWeightEditor Improve",
            lang.Lang(
                en="Delete {0} selected pose record(s)?\n(Disk JSON / RAM data and hidden 0F backup meshes will be removed.)",
                ja=u"選択した {0} 件のポーズ修正レコードを削除しますか？\n（ディスク JSON / RAM データおよび非表示 0F バックアップも削除されます）",
            ).output().format(len(recs)),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return

        deleted = 0
        for rec in recs:
            rec_path = rec.get("path", "")
            rec_id = rec.get("record_id", "")
            removed_here = False
            if pose_storage.is_pose_memory_path(rec_path):
                if pose_storage.delete_pose_memory_record(rec_path):
                    removed_here = True
            elif rec_path and os.path.isfile(rec_path):
                try:
                    os.remove(rec_path)
                    removed_here = True
                except Exception:
                    pass
            # 自動退避で同一 record_id のディスク JSON または RAM データが両方ある場合も合わせて整理する
            if rec_id:
                pose_storage.delete_pose_memory_record(pose_storage.make_pose_memory_key(rec_id))
                for disk_p in pose_storage.find_pose_disk_json_by_record_id(rec_id):
                    try:
                        if os.path.isfile(disk_p):
                            os.remove(disk_p)
                            removed_here = True
                    except Exception:
                        pass
                pose_storage.remove_backup_mesh_for_record(rec_id)
                mesh_long, _, _ = pose_storage.resolve_target_mesh_for_pose_record(rec)
                if mesh_long:
                    pose_storage.remove_record_id_from_mesh(mesh_long)
            if removed_here:
                deleted += 1

        self.reload_pose_record_list()
        self._set_status(
            lang.Lang(en="Deleted {0} pose record(s).", ja=u"ポーズ修正レコードを {0} 件削除しました。").output().format(deleted)
        )

    def _confirm_scene_save_before_pose_op(self, op_label):
        """ポーズ修正開始前に、未保存シーンの保存を促す確認ダイアログを表示する。"""
        try:
            if cmds.about(batch=True):
                return True
        except Exception:
            pass

        try:
            scene_path = cmds.file(query=True, sceneName=True) or ""
            is_modified = bool(cmds.file(query=True, modified=True))
        except Exception:
            return True

        # 保存済みファイルがあり未保存変更も無い場合はそのまま続行する
        if scene_path and (not is_modified):
            return True

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("SIWeightEditor Improve")

        if scene_path:
            box.setText(
                lang.Lang(
                    en=(
                        "Maya may crash during '{0}'.\n"
                        "Your current scene has unsaved changes:\n{1}\n\n"
                        "It is strongly recommended to save your scene before continuing."
                    ),
                    ja=(
                        u"「{0}」の処理中に Maya がクラッシュする可能性があります。\n"
                        u"現在のシーンに未保存の変更があります：\n{1}\n\n"
                        u"安全のため、続行前にシーンを保存することを強く推奨します。"
                    ),
                ).output().format(op_label, os.path.basename(scene_path))
            )
            save_btn = box.addButton(
                lang.Lang(en="Save Scene & Continue", ja=u"シーンを保存して続行").output(),
                QMessageBox.AcceptRole,
            )
            cont_btn = box.addButton(
                lang.Lang(en="Continue Without Saving", ja=u"保存せず続行").output(),
                QMessageBox.DestructiveRole,
            )
            cancel_btn = box.addButton(
                lang.Lang(en="Cancel", ja=u"キャンセル").output(),
                QMessageBox.RejectRole,
            )
            box.setDefaultButton(save_btn)
        else:
            save_btn = None
            box.setText(
                lang.Lang(
                    en=(
                        "Maya may crash during '{0}'.\n"
                        "This scene has not been saved to a file yet.\n\n"
                        "Please cancel and save the scene via File > Save Scene As first."
                    ),
                    ja=(
                        u"「{0}」の処理中に Maya がクラッシュする可能性があります。\n"
                        u"現在のシーンはまだファイルへ保存されていません。\n\n"
                        u"安全のため一度キャンセルし、Maya から名前を付けて保存してから実行してください。"
                    ),
                ).output().format(op_label)
            )
            cont_btn = box.addButton(
                lang.Lang(en="Continue Without Saving", ja=u"保存せず続行").output(),
                QMessageBox.DestructiveRole,
            )
            cancel_btn = box.addButton(
                lang.Lang(en="Cancel (Save Manually First)", ja=u"キャンセル（先に保存する）").output(),
                QMessageBox.RejectRole,
            )
            box.setDefaultButton(cancel_btn)

        exec_fn = getattr(box, "exec", None) or getattr(box, "exec_")
        exec_fn()
        clicked = box.clickedButton()

        if save_btn is not None and clicked is save_btn:
            try:
                cmds.file(save=True)
                return True
            except Exception as exc:
                self._set_status(
                    lang.Lang(
                        en="Failed to save scene before pose edit: {0}",
                        ja=u"事前シーン保存に失敗したため処理を中止しました: {0}",
                    ).output().format(exc),
                    error=True,
                )
                return False

        if clicked is cont_btn:
            return True

        self._set_status(
            lang.Lang(
                en="Canceled '{0}' so you can save the scene first.",
                ja=u"シーンを先に保存するため「{0}」をキャンセルしました。",
            ).output().format(op_label)
        )
        return False

    def start_pose_edit_selected(self):
        """ステップ 1：選択中のスキニングメッシュを現在ポーズフレーム形状で固定し、ポーズ修正を開始する。"""
        meshes = self._get_selected_polygon_transforms()
        if not meshes:
            self._set_status(
                lang.Lang(
                    en="Select one or more skinned polygon meshes in the viewport.",
                    ja=u"ビューポートでスキニング済みのポリゴンメッシュを選択してください。",
                ).output(),
                error=True,
            )
            return

        # 既存のポーズ修正中レコードとの重複開始を防ぐ
        editing_meshes = set()
        for rec in pose_storage.list_all_pose_records():
            sync_info = rec.get("sync") or {}
            if sync_info.get("effective_status") == "editing" and sync_info.get("target_mesh"):
                editing_meshes.add(sync_info["target_mesh"])

        valid_meshes = []
        skipped_msgs = []
        for m in meshes:
            if m in editing_meshes:
                skipped_msgs.append("{0}: already editing".format(m.split("|")[-1]))
                continue
            sc = model_edit_core._get_skin_cluster(m)
            if not sc:
                skipped_msgs.append("{0}: no skinCluster".format(m.split("|")[-1]))
                continue
            valid_meshes.append(m)

        if not valid_meshes:
            self._set_status(
                lang.Lang(
                    en="No eligible skinned meshes selected.",
                    ja=u"開始可能なスキニング済みメッシュがありません。",
                ).output(),
                error=True,
                detail="\n".join(skipped_msgs) if skipped_msgs else None,
            )
            return

        if not self._confirm_scene_save_before_pose_op(
            lang.Lang(en="Start Pose Model Edit", ja=u"ポーズ修正開始").output()
        ):
            return

        base_frame = float(self.pose_base_frame_spin.value())
        pose_frame = float(cmds.currentTime(query=True))

        # 他デフォーマ事前検出（デフォルト中止）
        deformer_hits = []
        for m in valid_meshes:
            defs = pose_core.detect_other_deformers(m)
            if defs:
                deformer_hits.append((m.split("|")[-1], defs))

        on_other_deformers = "abort"
        if deformer_hits:
            lines = [
                u"- {0}: {1}".format(name, ", ".join("{0} ({1})".format(d[0], d[1]) for d in ds))
                for name, ds in deformer_hits
            ]
            ans = QMessageBox.warning(
                self,
                "SIWeightEditor Improve",
                lang.Lang(
                    en=(
                        "Other deformers (e.g., blendShape) were detected on target mesh(es):\n{0}\n\n"
                        "Continuing will bake and remove these deformers into the pose shape.\n"
                        "Continue anyway?"
                    ),
                    ja=(
                        u"対象メッシュに skinCluster 以外のデフォーマ（blendShape 等）が検出されました：\n{0}\n\n"
                        u"続行すると、これらのデフォーマは現在のポーズ形状へ焼き込まれて削除されます。\n"
                        u"このまま続行しますか？（推奨：いいえ / 中止）"
                    ),
                ).output().format("\n".join(lines)),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                self._set_status(
                    lang.Lang(en="Pose edit start aborted (other deformers).", ja=u"他デフォーマ検出のため開始を中止しました。").output()
                )
                return
            on_other_deformers = "bake_and_remove"

        # バインドポーズ不一致の事前一括検証（描画停止前に 1 回だけ確認ダイアログを出す）
        on_bind_pose_mismatch = "abort"
        bp_hits = pose_core.check_bind_pose_mismatches_for_meshes(valid_meshes, base_frame=base_frame)
        if bp_hits:
            lines = []
            for m_long, mm_list in bp_hits:
                jnames = ", ".join(mm["joint"].split("|")[-1] for mm in mm_list[:5])
                if len(mm_list) > 5:
                    jnames += " ..."
                lines.append(u"- {0}: {1}".format(m_long.split("|")[-1], jnames))
            ans_bp = QMessageBox.warning(
                self,
                "SIWeightEditor Improve",
                lang.Lang(
                    en=(
                        "Bind pose does not match base frame {0}F on:\n{1}\n\n"
                        "Restoring to {0}F may cause pose drift.\nContinue anyway?"
                    ),
                    ja=(
                        u"以下のメッシュでバインドポーズが基準フレーム（{0}F）のボーン姿勢と一致しません：\n{1}\n\n"
                        u"このまま続行すると復元時に形状ズレが発生する恐れがあります。\n"
                        u"続行しますか？（推奨：いいえ / 中止）"
                    ),
                ).output().format(model_edit_core._format_frame_value(base_frame), "\n".join(lines)),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans_bp != QMessageBox.Yes:
                self._set_status(
                    lang.Lang(
                        en="Pose edit start aborted (bind pose mismatch).",
                        ja=u"バインドポーズ不一致のため開始を中止しました。",
                    ).output()
                )
                return
            on_bind_pose_mismatch = "continue"

        use_mem_requested = bool(self.pose_memory_only_chk.isEnabled() and self.pose_memory_only_chk.isChecked())
        use_mem_map = {
            mesh_long: bool(use_mem_requested and pose_storage.find_pose_disk_json_for_mesh(mesh_long))
            for mesh_long in valid_meshes
        }

        total_count = max(1, len(valid_meshes))
        dlg = progress_dialog.ModelEditProgressDialog(
            title=lang.Lang(en="Starting Pose Model Edit...", ja=u"ポーズモデル修正を開始中...").output(),
            total_items=total_count,
            parent=self,
        )
        dlg.open_progress()

        started = []
        errors = []
        sym_warnings = []
        sym_enabled, sym_space, sym_axis = self._get_pose_symmetry_ui_settings()

        def _start_prog_cb(ratio, msg, cur_item=0):
            dlg.update_progress(
                float(ratio),
                message=lang.Lang(
                    en="Recording & baking pose: {0}",
                    ja=u"ポーズ記録＆固定中: {0}",
                ).output().format(msg),
                current_item=max(1, int(cur_item)) if cur_item else 1,
                total_items=total_count,
            )

        try:
            with self._suspend_maya_ui_during_batch():
                cmds.undoInfo(openChunk=True, chunkName="SIWE_StartPoseModelEdit")
                try:
                    cmds.selectMode(object=True)
                    batch_res = pose_core.start_pose_edit_for_meshes(
                        valid_meshes,
                        base_frame=base_frame,
                        use_memory_only_map=use_mem_map,
                        on_other_deformers=on_other_deformers,
                        on_bind_pose_mismatch=on_bind_pose_mismatch,
                        progress_callback=_start_prog_cb,
                    )
                    started = list(batch_res.get("started") or [])
                    errors = list(batch_res.get("errors") or [])
                finally:
                    cmds.undoInfo(closeChunk=True)
        finally:
            dlg.finish_and_close()

        for res in started:
            mesh_l = res["payload"]["mesh_long"]
            if not use_mem_map.get(mesh_l, False):
                model_edit_core.clear_weights_modified()
            if sym_enabled:
                is_sym, max_asym = pose_core.check_pose_symmetry(
                    res["payload"]["pose_points"],
                    axis=sym_axis,
                    bbox_diag=res["payload"].get("bbox_diag"),
                )
                if not is_sym:
                    sym_warnings.append(
                        "{0} (asymmetry={1:.4f})".format(mesh_l.split("|")[-1], max_asym)
                    )

        # シンメトリ設定の適用（非対称ポーズ検出時は自動 OFF）
        if started:
            if sym_enabled and sym_warnings:
                model_edit_core.apply_maya_symmetry_setting(False, sym_space, sym_axis)
            else:
                model_edit_core.apply_maya_symmetry_setting(sym_enabled, sym_space, sym_axis)
            try:
                cmds.select([r["payload"]["mesh_long"] for r in started if cmds.objExists(r["payload"]["mesh_long"])], replace=True)
            except Exception:
                pass

        self.reload_pose_record_list()
        details = []
        if sym_warnings:
            details.append(
                lang.Lang(
                    en="Symmetry auto-disabled due to asymmetric pose: {0}",
                    ja=u"非対称ポーズを検出したためシンメトリを自動で OFF にしました: {0}",
                ).output().format(", ".join(sym_warnings))
            )
        if skipped_msgs:
            details.extend(skipped_msgs)
        if errors:
            details.extend(errors)

        if started:
            self._set_status(
                lang.Lang(
                    en="Started pose edit on {0} mesh(es) at {1}F (base {2}F).",
                    ja=u"{0} 件のメッシュでポーズ修正を開始しました（{1}F → 基準 {2}F）。",
                ).output().format(
                    len(started),
                    model_edit_core._format_frame_value(pose_frame),
                    model_edit_core._format_frame_value(base_frame),
                ),
                error=bool(errors),
                detail="\n".join(details) if details else None,
            )
        else:
            self._set_status(
                lang.Lang(en="Failed to start pose edit.", ja=u"ポーズ修正を開始できませんでした。").output(),
                error=True,
                detail="\n".join(details) if details else None,
            )

    def finish_all_pose_edits(self):
        """ステップ 2：現在ポーズ修正中の全レコードを Aポーズへ逆算復元＆再バインドする。"""
        self.reload_pose_record_list()
        editing_recs = [
            rec
            for rec in self._pose_records
            if (rec.get("sync") or {}).get("effective_status") == "editing"
        ]
        if not editing_recs:
            self._set_status(
                lang.Lang(
                    en="No editing pose records found.",
                    ja=u"ポーズ修正中のレコードがありません。",
                ).output(),
                error=True,
            )
            return
        self._run_finish_pose_records(editing_recs)

    def finish_selected_pose_edits(self):
        """ステップ 2（選択のみ）：テーブル選択レコードまたはビューポート選択メッシュのみ Aポーズへ逆算復元する。"""
        self.reload_pose_record_list(preserve_selection=True)
        selected_recs = self._get_selected_pose_records()
        skipped_notes = []
        if not selected_recs:
            # テーブル未選択時はビューポート選択メッシュから該当レコードを特定する
            vp_meshes = set(self._get_selected_polygon_transforms())
            for rec in self._pose_records:
                sync_info = rec.get("sync") or {}
                if sync_info.get("effective_status") == "editing" and sync_info.get("target_mesh") in vp_meshes:
                    selected_recs.append(rec)
        else:
            # 既に復元済等のレコードが混じっていれば除外して理由を記録する
            filtered = []
            for rec in selected_recs:
                eff = (rec.get("sync") or {}).get("effective_status", rec.get("status", ""))
                if eff == "editing":
                    filtered.append(rec)
                else:
                    skipped_notes.append(
                        "{0}: skipped (status={1})".format(rec.get("mesh_short", "mesh"), eff)
                    )
            selected_recs = filtered

        if not selected_recs:
            self._set_status(
                lang.Lang(
                    en="Select editing pose record(s) in the list or mesh(es) in the viewport.",
                    ja=u"一覧のポーズ修正中レコード、またはビューポートの対象メッシュを選択してください。",
                ).output(),
                error=True,
                detail="\n".join(skipped_notes) if skipped_notes else None,
            )
            return
        self._run_finish_pose_records(selected_recs, initial_notes=skipped_notes)

    def _sync_main_editor_after_pose_op(self):
        """メインの SIWeightEditor ウィンドウが開いていれば最新スキンクラスタへ同期更新する。"""
        editor = getattr(self, "editor", None)
        if editor is not None and not getattr(editor, "closed_flag", False):
            try:
                editor.get_set_skin_weight(cycle=True)
            except Exception:
                pass

    def _run_finish_pose_records(self, target_records, initial_notes=None):
        """指定されたポーズ修正レコード群に対して 2 パス逆算復元・再バインド・任意モデル修正連携を実行する。"""
        smooth_iters = int(self.pose_smooth_spin.value())
        clean_bp = bool(self.pose_clean_bind_pose_chk.isChecked())
        return_to_base = bool(self.pose_return_base_frame_chk.isChecked())
        auto_start_model_edit = bool(
            hasattr(self, "pose_auto_start_model_edit_chk")
            and self.pose_auto_start_model_edit_chk.isChecked()
        )

        # 対象レコードの事前検証とロード
        prepared_entries = []
        notes = list(initial_notes or [])
        errors = []
        for rec in target_records:
            mesh_short = rec.get("mesh_short", "mesh")
            rec_path = rec.get("path", "")
            sync_info = rec.get("sync") or {}
            target_mesh = sync_info.get("target_mesh")
            eff = sync_info.get("effective_status")

            if eff == "duplicate_id":
                errors.append(
                    "{0}: duplicate record ID detected ({1})".format(
                        mesh_short, ", ".join(sync_info.get("candidates") or [])
                    )
                )
                continue
            if eff == "undo_start_detected":
                errors.append("{0}: start was undone (mesh still has skinCluster)".format(mesh_short))
                continue
            if eff != "editing":
                notes.append("{0}: skipped (status={1})".format(mesh_short, eff))
                continue
            if not target_mesh or not cmds.objExists(target_mesh):
                errors.append("{0}: target mesh not found".format(mesh_short))
                continue
            try:
                payload = pose_storage.load_pose_payload(rec_path)
            except Exception as exc:
                errors.append("{0}: failed to load record ({1})".format(mesh_short, exc))
                continue
            prepared_entries.append((rec, payload, target_mesh, mesh_short, rec_path))

        if not prepared_entries:
            self.reload_pose_record_list()
            self._set_status(
                lang.Lang(en="No eligible editing pose records to restore.", ja=u"復元可能なポーズ修正中レコードがありません。").output(),
                error=True,
                detail="\n".join(notes + errors) if (notes or errors) else None,
            )
            return

        total_count = max(1, len(prepared_entries))
        dlg = progress_dialog.ModelEditProgressDialog(
            title=lang.Lang(en="Restoring Pose Edits to A-Pose...", ja=u"Aポーズへ逆算復元＆再バインド中...").output(),
            total_items=total_count,
            parent=self,
        )
        dlg.open_progress()

        restored_results = []
        restored_meshes = []
        cleanup_backup_ids = []
        pose_frames = []
        base_frames = []
        pose_frame_by_time = []
        dq_pending = []

        # 複数メッシュでも 2 件目以降のワールド座標がズレないよう、ポーズ逆算パスと 0F 適用パスを分離する
        try:
            with self._suspend_maya_ui_during_batch():
                with pose_core._suspend_auto_keyframe():
                    cmds.undoInfo(openChunk=True, chunkName="SIWE_FinishPoseModelEdit")
                    try:
                        cmds.selectMode(object=True)

                        # 逆算パス：同一 pose_frame ごとにまとめて計算する
                        entries_by_pose_frame = {}
                        for entry in prepared_entries:
                            pf_val = float(entry[1].get("pose_frame", 0.0))
                            pf_key = round(pf_val, 4)
                            entries_by_pose_frame.setdefault(pf_key, (pf_val, []))[1].append(entry)

                        plans = []
                        prep_idx = 0
                        for _pf_key, (pf_val, group_entries) in entries_by_pose_frame.items():
                            if abs(float(cmds.currentTime(query=True)) - pf_val) > 1e-6:
                                cmds.currentTime(pf_val, edit=True)
                            for rec, payload, target_mesh, mesh_short, rec_path in group_entries:
                                def _prep_cb(sub_ratio, stage_key, _idx=prep_idx, _name=mesh_short):
                                    dlg.update_progress(
                                        (0.55 * (float(_idx) + float(sub_ratio))) / float(total_count),
                                        message=u"{0} [{1}]".format(_name, stage_key),
                                        current_item=_idx + 1,
                                        total_items=total_count,
                                    )
                                try:
                                    plan = pose_core.prepare_pose_inverse_restore(
                                        target_mesh, payload, progress_callback=_prep_cb
                                    )
                                    plans.append((rec, payload, target_mesh, mesh_short, rec_path, plan))
                                except Exception as exc:
                                    errors.append("{0}: {1}".format(mesh_short, exc))
                                prep_idx += 1

                        # 適用パス：base_frame ごとに 1 回だけ移動して頂点更新・再バインド・ウェイト復元する
                        plans_by_base_frame = {}
                        for item in plans:
                            bf_val = float(item[5]["base_frame"])
                            bf_key = round(bf_val, 4)
                            plans_by_base_frame.setdefault(bf_key, (bf_val, []))[1].append(item)

                        commit_idx = 0
                        for _bf_key, (bf_val, group_plans) in plans_by_base_frame.items():
                            if abs(float(cmds.currentTime(query=True)) - bf_val) > 1e-6:
                                cmds.currentTime(bf_val, edit=True)
                            for rec, payload, target_mesh, mesh_short, rec_path, plan in group_plans:
                                def _commit_cb(sub_ratio, stage_key, _idx=commit_idx, _name=mesh_short):
                                    dlg.update_progress(
                                        0.55 + (0.45 * (float(_idx) + float(sub_ratio))) / float(total_count),
                                        message=u"{0} [{1}]".format(_name, stage_key),
                                        current_item=_idx + 1,
                                        total_items=total_count,
                                    )
                                try:
                                    res = pose_core.commit_pose_inverse_restore(
                                        plan,
                                        smooth_iters=smooth_iters,
                                        clean_orphaned_bind_pose=clean_bp,
                                        progress_callback=_commit_cb,
                                        cleanup_backup=False,
                                        switch_frame=False,
                                        evaluate_dq_residual=False,
                                    )
                                except Exception as exc:
                                    errors.append("{0}: {1}".format(mesh_short, exc))
                                    commit_idx += 1
                                    continue

                                payload["status"] = "restored"
                                payload["mesh_long"] = target_mesh
                                payload["mesh_short"] = target_mesh.split("|")[-1]
                                rec_id = payload.get("record_id")
                                try:
                                    pose_storage.save_pose_payload(rec_path, payload)
                                except Exception as exc:
                                    errors.append("{0}: failed to update record status ({1})".format(mesh_short, exc))
                                try:
                                    pose_storage.sync_same_mesh_records_restored(target_mesh, current_record_id=rec_id)
                                except Exception:
                                    pass
                                if rec_id:
                                    cleanup_backup_ids.append(rec_id)

                                if (not plan["is_pattern_a"]) and plan["skinning_method"] in (1, 2):
                                    dq_pending.append((len(notes), target_mesh, plan))

                                restored_results.append((mesh_short, res))
                                restored_meshes.append(target_mesh)
                                pf_saved = float(payload.get("pose_frame", 0.0))
                                pose_frames.append(pf_saved)
                                pose_frame_by_time.append((str(payload.get("saved_at", "")), pf_saved))
                                base_frames.append(bf_val)

                                summary_bits = [
                                    "{0}: {1} (moved={2}/{3})".format(
                                        mesh_short, res["method"], res["moved_count"], res["new_vtx_count"]
                                    )
                                ]
                                if res.get("tikhonov_count", 0) > 0:
                                    summary_bits.append("tikhonov={0}".format(res["tikhonov_count"]))
                                if res.get("clamped_count", 0) > 0:
                                    summary_bits.append("clamped={0}".format(res["clamped_count"]))
                                if res.get("thin_fallback_count", 0) > 0:
                                    summary_bits.append("thin_fallback={0}".format(res["thin_fallback_count"]))
                                if res.get("drifted_base_joints"):
                                    summary_bits.append(
                                        "0F_bone_drift={0}".format(len(res["drifted_base_joints"]))
                                    )
                                notes.append(" | ".join(summary_bits))
                                dlg.update_progress(
                                    0.55 + (0.45 * float(commit_idx + 1) / float(total_count)),
                                    message=mesh_short,
                                    current_item=commit_idx + 1,
                                    total_items=total_count,
                                    force=True,
                                )
                                commit_idx += 1

                        # DQ / Weight Blended のパターン B 残差は全メッシュ適用完了後に計測する
                        for note_idx, target_mesh, plan in dq_pending:
                            try:
                                dq_res = pose_core._evaluate_dq_pattern_b_residual(
                                    target_mesh,
                                    plan["edited_pose_points"],
                                    plan["pose_frame"],
                                    plan["base_frame"],
                                    plan["bbox_diag"],
                                )
                                notes[note_idx] += " | DQ_approx(max_err={0:.5f}, over_tol={1})".format(
                                    dq_res["max_residual"], dq_res["exceeded_count"]
                                )
                            except Exception:
                                pass
                    finally:
                        cmds.undoInfo(closeChunk=True)
        finally:
            dlg.finish_and_close()

        # バッチ解除後にバックアップ削除・状態同期・フレーム移動・任意モデル修正連携を行う
        handoff_started = False
        try:
            if cleanup_backup_ids:
                cmds.undoInfo(openChunk=True, chunkName="SIWE_CleanupPoseBackup")
                try:
                    for rec_id in cleanup_backup_ids:
                        pose_storage.remove_backup_mesh_for_record(rec_id)
                finally:
                    cmds.undoInfo(closeChunk=True)

            if restored_results:
                # トポロジ変更やスムース適用で実際にウェイトが変わった場合のみ変更フラグを立てる
                if any((not r.get("is_pattern_a", True)) for _n, r in restored_results) or smooth_iters > 0:
                    model_edit_core.mark_weights_modified("pose_edit_weights_changed")
                target_base = base_frames[0] if base_frames else float(self.pose_base_frame_spin.value())
                valid_restored_meshes = [m for m in restored_meshes if cmds.objExists(m)]
                unique_pose_frames = sorted(set(round(f, 4) for f in pose_frames))

                if auto_start_model_edit and valid_restored_meshes:
                    if len(unique_pose_frames) == 1:
                        target_pose_frame = pose_frames[0]
                    else:
                        pose_frame_by_time.sort(key=lambda item: item[0])
                        target_pose_frame = pose_frame_by_time[-1][1]
                        notes.append(
                            lang.Lang(
                                en="Multiple pose frames detected ({0}); moved to latest start frame {1}F for Model / Bone Edit.",
                                ja=u"複数レコードでポーズフレームが混在していたため、最新の開始フレーム {1}F へ移動してモデル / ボーン修正へ連携しました。",
                            ).output().format(
                                ", ".join(str(v) for v in unique_pose_frames),
                                model_edit_core._format_frame_value(target_pose_frame),
                            )
                        )
                    cmds.currentTime(target_pose_frame, edit=True)
                    try:
                        cmds.select(valid_restored_meshes, replace=True)
                    except Exception:
                        pass
                    self._sync_main_editor_after_pose_op()
                    self.reload_pose_record_list()
                    if hasattr(self, "jump_to_tab_by_key"):
                        self.jump_to_tab_by_key("model_bone")
                    if hasattr(self, "start_modeling_selected"):
                        try:
                            self.start_modeling_selected()
                            handoff_started = True
                            notes.append(
                                lang.Lang(
                                    en="Auto-started 'Model / Bone Edit' from pose frame {0}F.",
                                    ja=u"開始フレーム {0}F から「モデル / ボーン修正」の修正開始を自動実行しました。",
                                ).output().format(model_edit_core._format_frame_value(target_pose_frame))
                            )
                        except Exception as exc:
                            errors.append("auto_start_model_edit: {0}".format(exc))
                else:
                    if return_to_base:
                        cmds.currentTime(target_base, edit=True)
                    elif len(unique_pose_frames) == 1:
                        cmds.currentTime(pose_frames[0], edit=True)
                    else:
                        cmds.currentTime(target_base, edit=True)
                        notes.append(
                            lang.Lang(
                                en="Multiple pose frames detected ({0}); stayed on base frame {1}F for safety.",
                                ja=u"複数レコードでポーズフレームが混在していたため、安全のため基準フレーム {1}F に留まりました。",
                            ).output().format(
                                ", ".join(str(v) for v in unique_pose_frames),
                                model_edit_core._format_frame_value(target_base),
                            )
                        )
                    try:
                        if valid_restored_meshes:
                            cmds.select(valid_restored_meshes, replace=True)
                    except Exception:
                        pass
                    self._sync_main_editor_after_pose_op()
        finally:
            self.reload_pose_record_list()
            if hasattr(self, "reload_record_list") and (not handoff_started):
                try:
                    self.reload_record_list()
                except Exception:
                    pass

        detail_lines = list(notes) + list(errors)
        if restored_results:
            # 自動連携で start_modeling_selected() が成功した場合はそのステータスを上書きせず、エラー時のみ通知する
            if not handoff_started:
                self._set_status(
                    lang.Lang(
                        en="Restored {0} mesh(es) to A-pose & rebound.",
                        ja=u"{0} 件のメッシュを Aポーズへ逆算復元・再バインドしました。",
                    ).output().format(len(restored_results)),
                    error=bool(errors),
                    detail="\n".join(detail_lines) if detail_lines else None,
                )
            elif errors:
                self._set_status(
                    lang.Lang(
                        en="Restored {0} mesh(es) and started Model / Bone Edit (with warnings).",
                        ja=u"{0} 件を復元し「モデル / ボーン修正」を開始しました（警告あり）。",
                    ).output().format(len(restored_results)),
                    error=True,
                    detail="\n".join(detail_lines),
                )
        else:
            self._set_status(
                lang.Lang(en="Failed to restore pose edits.", ja=u"ポーズ修正の復元に失敗しました。").output(),
                error=True,
                detail="\n".join(detail_lines) if detail_lines else None,
            )

    def discard_pose_edit_selected(self):
        """選択中レコードのポーズ修正を破棄し、バックアップ複製から元の 0F 形状・スキンを復元する（Undo 不可）。"""
        self.reload_pose_record_list(preserve_selection=True)
        recs = self._get_selected_pose_records()
        skipped_notes = []
        if not recs:
            # テーブル未選択時は修正中レコードが 1 件だけあれば対象候補にする
            editing = [
                r for r in self._pose_records
                if (r.get("sync") or {}).get("effective_status") == "editing"
            ]
            if len(editing) == 1:
                recs = editing
        else:
            filtered = []
            for rec in recs:
                eff = (rec.get("sync") or {}).get("effective_status", rec.get("status", ""))
                if eff == "editing":
                    filtered.append(rec)
                else:
                    skipped_notes.append(
                        "{0}: skipped (status={1})".format(rec.get("mesh_short", "mesh"), eff)
                    )
            recs = filtered

        if not recs:
            self._set_status(
                lang.Lang(
                    en="Select one or more editing pose records to discard.",
                    ja=u"破棄して元へ戻すポーズ修正中レコードを一覧から選択してください。",
                ).output(),
                error=True,
                detail="\n".join(skipped_notes) if skipped_notes else None,
            )
            return

        ans = QMessageBox.warning(
            self,
            "SIWeightEditor Improve",
            lang.Lang(
                en=(
                    "Discard pose modifications on {0} mesh(es) and restore original 0F A-pose?\n"
                    "All changes made since Step 1 will be lost. This operation is non-undoable."
                ),
                ja=(
                    u"{0} 件のメッシュに対するポーズ修正を破棄し、開始前の 0F Aポーズへ戻しますか？\n"
                    u"ステップ 1 以降の形状変更はすべて失われ、Undo で元へ戻すことはできません。"
                ),
            ).output().format(len(recs)),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return

        restored_cnt = 0
        errors = []
        with self._suspend_maya_ui_during_batch():
            with pose_core._suspend_auto_keyframe():
                cmds.undoInfo(openChunk=True, chunkName="SIWE_DiscardPoseModelEdit")
                try:
                    cmds.selectMode(object=True)
                    for rec in recs:
                        mesh_short = rec.get("mesh_short", "mesh")
                        rec_path = rec.get("path", "")
                        sync_info = rec.get("sync") or {}
                        target_mesh = sync_info.get("target_mesh")
                        if not target_mesh or not cmds.objExists(target_mesh):
                            errors.append("{0}: target mesh not found".format(mesh_short))
                            continue
                        try:
                            payload = pose_storage.load_pose_payload(rec_path)
                            res = pose_core.discard_pose_edit_and_restore(target_mesh, payload)
                            payload["status"] = "restored"
                            payload["mesh_long"] = res["mesh_long"]
                            payload["mesh_short"] = res["mesh_long"].split("|")[-1]
                            pose_storage.save_pose_payload(rec_path, payload)
                            try:
                                pose_storage.sync_same_mesh_records_restored(
                                    res["mesh_long"], current_record_id=payload.get("record_id")
                                )
                            except Exception:
                                pass
                            restored_cnt += 1
                        except Exception as exc:
                            errors.append("{0}: {1}".format(mesh_short, exc))
                finally:
                    cmds.undoInfo(closeChunk=True)

        if restored_cnt > 0:
            self._sync_main_editor_after_pose_op()

        self.reload_pose_record_list()
        if hasattr(self, "reload_record_list"):
            try:
                self.reload_record_list()
            except Exception:
                pass
        detail_lines = list(skipped_notes) + list(errors)
        if restored_cnt > 0:
            self._set_status(
                lang.Lang(
                    en="Discarded pose edits and restored {0} mesh(es) to original A-pose.",
                    ja=u"{0} 件のメッシュの修正を破棄し、元の Aポーズへ復元しました。",
                ).output().format(restored_cnt),
                error=bool(errors),
                detail="\n".join(detail_lines) if detail_lines else None,
            )
        else:
            self._set_status(
                lang.Lang(en="Failed to discard pose edits.", ja=u"修正の破棄・復元に失敗しました。").output(),
                error=True,
                detail="\n".join(detail_lines) if detail_lines else None,
            )

# -*- coding: utf-8 -*-
"""解析 / 保存ウェイトタブ（リファレンスウェイト JSON 書き出し・フォルダ管理・比較解析・最適ウェイト提案）の UI とハンドラ。"""

import os

from maya import cmds

from ... import lang
from ... import qt
from ...qt import *
from . import analyzer
from . import skeleton_builder
from . import storage


class ReferenceWeightTabMixin(object):
    """ModelEditWindow に「解析 / 保存ウェイト」タブを追加する Mixin。"""

    def _build_weight_analyzer_tab(self):
        outer = QWidget(self)
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(4, 4, 4, 4)
        outer_layout.setSpacing(4)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer_layout.addWidget(scroll, 1)

        content = QWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)
        scroll.setWidget(content)

        self._rw_file_entries = []
        self._rw_last_analysis = None

        # 上部ガイド
        guide = QLabel(
            lang.Lang(
                en=(
                    "Export selected mesh/model weights and bone hierarchy to JSON in a dedicated folder (or any user folder).\n"
                    "Select a saved JSON from the list to compare against your current model and propose optimal weights."
                ),
                ja=(
                    u"選択中のメッシュ／モデルのウェイト値とボーン構造を専用フォルダ（または任意指定フォルダ）へ JSON 書き出しします。\n"
                    u"一覧から保存済み JSON を選んで現在モデルと比較解析し、最適なウェイト値を提案・適用できます。"
                ),
            ).output()
        )
        guide.setWordWrap(True)
        qt.change_button_color(guide, textColor=[220, 224, 232], bgColor=[48, 52, 60])
        guide.setMargin(6)
        layout.addWidget(guide)

        # JSON 保存先フォルダ＆書き出しグループ
        export_box = QGroupBox(
            lang.Lang(
                en="Export Reference Weight & Bones JSON",
                ja=u"ウェイト＆ボーン JSON 書き出し・保存先設定",
            ).output()
        )
        export_layout = QVBoxLayout(export_box)
        export_layout.setSpacing(5)

        prefs = storage.load_reference_weight_prefs()
        active_dir = storage.get_active_reference_weight_dir(prefs.get("custom_dir", ""))

        dir_row = QHBoxLayout()
        dir_row.setSpacing(4)
        dir_row.addWidget(QLabel(lang.Lang(en="Save Folder:", ja=u"保存フォルダ:").output()))
        self.rw_dir_edit = QLineEdit(active_dir, self)
        self.rw_dir_edit.setToolTip(
            lang.Lang(
                en="Folder where reference weight JSON files are saved and listed.",
                ja=u"リファレンスウェイト JSON を保存・一覧表示するフォルダパスです。",
            ).output()
        )
        self.rw_dir_edit.editingFinished.connect(self._on_rw_dir_edited)
        dir_row.addWidget(self.rw_dir_edit, 1)

        self.rw_dir_browse_but = QPushButton(lang.Lang(en="Browse...", ja=u"参照...").output())
        self.rw_dir_browse_but.clicked.connect(self._on_rw_browse_dir)
        dir_row.addWidget(self.rw_dir_browse_but)

        self.rw_dir_open_but = QPushButton(lang.Lang(en="Open", ja=u"開く").output())
        self.rw_dir_open_but.clicked.connect(self._on_rw_open_dir)
        dir_row.addWidget(self.rw_dir_open_but)

        self.rw_dir_reset_but = QPushButton(lang.Lang(en="Default", ja=u"既定").output())
        self.rw_dir_reset_but.setToolTip(
            lang.Lang(en="Reset to default dedicated folder", ja=u"既定の専用フォルダへ戻します").output()
        )
        self.rw_dir_reset_but.clicked.connect(self._on_rw_reset_dir)
        dir_row.addWidget(self.rw_dir_reset_but)
        export_layout.addLayout(dir_row)

        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        name_row.addWidget(QLabel(lang.Lang(en="File Name:", ja=u"保存名:").output()))
        self.rw_name_edit = QLineEdit(prefs.get("last_export_name") or storage.DEFAULT_REF_WEIGHT_NAME, self)
        self.rw_name_edit.setPlaceholderText(storage.DEFAULT_REF_WEIGHT_NAME)
        name_row.addWidget(self.rw_name_edit, 1)
        name_row.addWidget(QLabel(".json"))

        name_row.addWidget(QLabel(lang.Lang(en="Memo:", ja=u"メモ:").output()))
        self.rw_memo_edit = QLineEdit(self)
        self.rw_memo_edit.setPlaceholderText(lang.Lang(en="Optional note", ja=u"任意メモ（例: 基準素体）").output())
        name_row.addWidget(self.rw_memo_edit, 1)
        export_layout.addLayout(name_row)

        exp_act_row = QHBoxLayout()
        self.rw_frame0_chk = QCheckBox(
            lang.Lang(en="Capture on Frame 0 (auto-restore frame)", ja=u"0F 基準で書き出し（完了後に元フレームへ復帰）").output()
        )
        self.rw_frame0_chk.setChecked(True)
        exp_act_row.addWidget(self.rw_frame0_chk)
        exp_act_row.addStretch(1)

        self.rw_export_but = QPushButton(
            lang.Lang(en="Export Selected Weights & Bones to JSON", ja=u"選択モデルのウェイト＆ボーンを JSON 書き出し").output()
        )
        qt.change_button_color(self.rw_export_but, textColor=[255, 255, 255], bgColor=[46, 128, 86])
        self.rw_export_but.setMinimumHeight(28)
        self.rw_export_but.clicked.connect(self._on_rw_export_clicked)
        exp_act_row.addWidget(self.rw_export_but)
        export_layout.addLayout(exp_act_row)
        layout.addWidget(export_box)

        # 保存済み JSON リストグループ
        list_box = QGroupBox(
            lang.Lang(
                en="Saved Reference Weight JSON List",
                ja=u"保存済みリファレンスウェイト JSON 一覧（比較元を選択）",
            ).output()
        )
        list_layout = QVBoxLayout(list_box)
        list_layout.setSpacing(5)

        self.rw_file_table = QTableWidget(0, 5, self)
        self.rw_file_table.setHorizontalHeaderLabels([
            lang.Lang(en="Name", ja=u"保存名").output(),
            lang.Lang(en="Meshes", ja=u"メッシュ").output(),
            lang.Lang(en="Bones", ja=u"ボーン").output(),
            lang.Lang(en="Verts", ja=u"頂点数").output(),
            lang.Lang(en="Saved At", ja=u"保存日時").output(),
        ])
        self.rw_file_table.verticalHeader().setVisible(False)
        self.rw_file_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rw_file_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.rw_file_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.rw_file_table.setMinimumHeight(110)
        self.rw_file_table.setMaximumHeight(160)
        self.rw_file_table.itemSelectionChanged.connect(self._on_rw_file_selection_changed)
        fhdr = self.rw_file_table.horizontalHeader()
        fhdr.setSectionResizeMode(0, QHeaderView.Stretch)
        fhdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        fhdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        fhdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        fhdr.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        list_layout.addWidget(self.rw_file_table)

        list_btn_row = QHBoxLayout()
        self.rw_refresh_but = QPushButton(lang.Lang(en="Refresh List", ja=u"一覧更新").output())
        self.rw_refresh_but.clicked.connect(self.reload_reference_weight_list)
        list_btn_row.addWidget(self.rw_refresh_but)

        self.rw_rename_but = QPushButton(lang.Lang(en="Rename...", ja=u"名前変更...").output())
        self.rw_rename_but.clicked.connect(self._on_rw_rename_clicked)
        list_btn_row.addWidget(self.rw_rename_but)

        self.rw_delete_but = QPushButton(lang.Lang(en="Delete", ja=u"削除").output())
        self.rw_delete_but.clicked.connect(self._on_rw_delete_clicked)
        list_btn_row.addWidget(self.rw_delete_but)
        list_btn_row.addStretch(1)
        list_layout.addLayout(list_btn_row)
        layout.addWidget(list_box)

        # 選択 JSON から補助ボーン付きボーン作成（配置）グループ
        skel_box = QGroupBox(
            lang.Lang(
                en="Create Bones with Helper Bones from Selected JSON (Placement)",
                ja=u"選択 JSON から補助ボーン付きボーンを作成（配置）",
            ).output()
        )
        skel_layout = QVBoxLayout(skel_box)
        skel_layout.setSpacing(5)

        self.rw_skel_info_label = QLabel(
            lang.Lang(
                en="Select a JSON above to inspect its main & helper (EX) bones.",
                ja=u"上のリストで JSON を選択すると、含まれるメイン骨・補助ボーン（EX 等）の内訳を表示します。",
            ).output()
        )
        self.rw_skel_info_label.setWordWrap(True)
        qt.change_button_color(self.rw_skel_info_label, textColor=[210, 224, 236], bgColor=[42, 46, 54])
        self.rw_skel_info_label.setMargin(5)
        skel_layout.addWidget(self.rw_skel_info_label)

        skel_mode_row = QHBoxLayout()
        self.rw_skel_mode_group = QButtonGroup(self)
        self.rw_skel_new_rb = QRadioButton(
            lang.Lang(en="Create New Skeleton (Main + Helper Bones)", ja=u"新規スケルトン一式を作成（メイン骨＋補助ボーン）").output()
        )
        self.rw_skel_add_rb = QRadioButton(
            lang.Lang(en="Add Helper Bones to Existing Skeleton (Auto-Fit)", ja=u"既存スケルトンへ補助ボーンのみ追加（ポーズ・体格自動フィット）").output()
        )
        self.rw_skel_new_rb.setChecked(True)
        self.rw_skel_mode_group.addButton(self.rw_skel_new_rb)
        self.rw_skel_mode_group.addButton(self.rw_skel_add_rb)
        self.rw_skel_new_rb.toggled.connect(self._update_rw_skel_option_states)
        skel_mode_row.addWidget(self.rw_skel_new_rb)
        skel_mode_row.addWidget(self.rw_skel_add_rb)
        skel_mode_row.addStretch(1)
        skel_layout.addLayout(skel_mode_row)

        skel_cfg_row = QHBoxLayout()
        skel_cfg_row.setSpacing(6)
        skel_cfg_row.addWidget(QLabel(lang.Lang(en="Prefix:", ja=u"プレフィックス:").output()))
        self.rw_skel_prefix_edit = QLineEdit(self)
        self.rw_skel_prefix_edit.setPlaceholderText(
            lang.Lang(en="Auto / Keep (e.g. mia_)", ja=u"空欄=自動 / 元名維持（例: mia_）").output()
        )
        skel_cfg_row.addWidget(self.rw_skel_prefix_edit, 1)

        skel_cfg_row.addWidget(QLabel(lang.Lang(en="Scale:", ja=u"スケール:").output()))
        self.rw_skel_scale_spin = QDoubleSpinBox(self)
        self.rw_skel_scale_spin.setRange(0.05, 10.0)
        self.rw_skel_scale_spin.setDecimals(2)
        self.rw_skel_scale_spin.setSingleStep(0.05)
        self.rw_skel_scale_spin.setValue(1.0)
        self.rw_skel_scale_spin.setMaximumWidth(72)
        skel_cfg_row.addWidget(self.rw_skel_scale_spin)
        skel_layout.addLayout(skel_cfg_row)

        skel_chk_row1 = QHBoxLayout()
        self.rw_skel_inc_ex_chk = QCheckBox(lang.Lang(en="Include Helper (EX)", ja=u"補助ボーン (EX等) を含める").output())
        self.rw_skel_inc_ex_chk.setChecked(True)
        skel_chk_row1.addWidget(self.rw_skel_inc_ex_chk)

        self.rw_skel_inc_acc_chk = QCheckBox(lang.Lang(en="Include Accessory (belt etc.)", ja=u"固有骨 (belt等) を含める").output())
        self.rw_skel_inc_acc_chk.setChecked(False)
        skel_chk_row1.addWidget(self.rw_skel_inc_acc_chk)

        self.rw_skel_inc_unused_chk = QCheckBox(lang.Lang(en="Include Unused (0 vtx)", ja=u"未使用 (0頂点) を含める").output())
        self.rw_skel_inc_unused_chk.setChecked(False)
        skel_chk_row1.addWidget(self.rw_skel_inc_unused_chk)
        skel_chk_row1.addStretch(1)
        skel_layout.addLayout(skel_chk_row1)

        skel_chk_row2 = QHBoxLayout()
        self.rw_skel_center_x_chk = QCheckBox(lang.Lang(en="Center Root X to 0", ja=u"ルート X を原点 0 へ揃える").output())
        self.rw_skel_center_x_chk.setChecked(True)
        skel_chk_row2.addWidget(self.rw_skel_center_x_chk)

        self.rw_skel_bind_chk = QCheckBox(
            lang.Lang(en="Also add to skinCluster (Wt 0)", ja=u"既存スキンクラスタへもウェイト 0 で追加").output()
        )
        self.rw_skel_bind_chk.setChecked(False)
        skel_chk_row2.addWidget(self.rw_skel_bind_chk)
        skel_chk_row2.addStretch(1)

        self.rw_skel_create_but = QPushButton(
            lang.Lang(en="Create Bones from Selected JSON (Frame 0)", ja=u"選択 JSON からボーンを作成 (0F 基準)").output()
        )
        qt.change_button_color(self.rw_skel_create_but, textColor=[255, 255, 255], bgColor=[64, 122, 138])
        self.rw_skel_create_but.setMinimumHeight(28)
        self.rw_skel_create_but.clicked.connect(self._on_rw_create_bones_clicked)
        skel_chk_row2.addWidget(self.rw_skel_create_but)
        skel_layout.addLayout(skel_chk_row2)

        layout.addWidget(skel_box)

        # 比較解析＆最適ウェイト提案グループ
        ana_box = QGroupBox(
            lang.Lang(
                en="Compare & Propose Optimal Weights",
                ja=u"比較解析 ＆ 最適ウェイト値の提案・適用",
            ).output()
        )
        ana_layout = QVBoxLayout(ana_box)
        ana_layout.setSpacing(6)

        opt_grid = QGridLayout()
        opt_grid.setSpacing(5)

        opt_grid.addWidget(QLabel(lang.Lang(en="Compare Mode:", ja=u"比較方式:").output()), 0, 0)
        self.rw_compare_mode_combo = QComboBox(self)
        self.rw_compare_mode_combo.addItem(
            lang.Lang(en="Auto (Bone-Local Space / T<->A & Body Fit)", ja=u"自動（ボーンローカル空間優先：T/Aポーズ・体格差対応）").output(),
            "auto",
        )
        self.rw_compare_mode_combo.addItem(
            lang.Lang(en="Bone-Local Space (Best for Different Pose/Body)", ja=u"ボーンローカル正規化空間（別ポーズ・別体格向け）").output(),
            "bone_space",
        )
        self.rw_compare_mode_combo.addItem(
            lang.Lang(en="World Surface (Same Pose Surface Match)", ja=u"ワールドサーフェス補間（同ポーズ向け）").output(),
            "surface",
        )
        self.rw_compare_mode_combo.addItem(
            lang.Lang(en="Vertex Index (Same Topology)", ja=u"頂点番号直接比較（同一トポロジ向け）").output(),
            "index",
        )
        opt_grid.addWidget(self.rw_compare_mode_combo, 0, 1, 1, 3)

        opt_grid.addWidget(QLabel(lang.Lang(en="Region Filter:", ja=u"部位フィルタ:").output()), 1, 0)
        self.rw_region_combo = QComboBox(self)
        self.rw_region_combo.addItem(lang.Lang(en="All Regions", ja=u"すべて（全身）").output(), "all")
        self.rw_region_combo.addItem(lang.Lang(en="Torso / Head", ja=u"胴体・首・頭").output(), "torso_head")
        self.rw_region_combo.addItem(lang.Lang(en="Shoulder / Arm", ja=u"肩・上腕・前腕").output(), "arm_shoulder")
        self.rw_region_combo.addItem(lang.Lang(en="Hand / Fingers", ja=u"手・指").output(), "hand_fingers")
        self.rw_region_combo.addItem(lang.Lang(en="Leg / Foot", ja=u"脚・足").output(), "leg_foot")
        opt_grid.addWidget(self.rw_region_combo, 1, 1)

        opt_grid.addWidget(QLabel(lang.Lang(en="Blend Ratio:", ja=u"反映ブレンド率:").output()), 1, 2)
        self.rw_blend_spin = QSpinBox(self)
        self.rw_blend_spin.setRange(5, 100)
        self.rw_blend_spin.setSingleStep(5)
        self.rw_blend_spin.setSuffix("%")
        self.rw_blend_spin.setValue(100)
        opt_grid.addWidget(self.rw_blend_spin, 1, 3)

        opt_grid.addWidget(QLabel(lang.Lang(en="Max Influences:", ja=u"最大インフルエンス:").output()), 2, 0)
        self.rw_max_inf_spin = QSpinBox(self)
        self.rw_max_inf_spin.setRange(0, 8)
        self.rw_max_inf_spin.setSpecialValueText(lang.Lang(en="Skin Default", ja=u"スキン既定").output())
        self.rw_max_inf_spin.setValue(0)
        opt_grid.addWidget(self.rw_max_inf_spin, 2, 1)

        opt_grid.addWidget(QLabel(lang.Lang(en="Prune < :", ja=u"微小除去しきい値:").output()), 2, 2)
        self.rw_prune_spin = QDoubleSpinBox(self)
        self.rw_prune_spin.setRange(0.0, 0.2)
        self.rw_prune_spin.setDecimals(3)
        self.rw_prune_spin.setSingleStep(0.005)
        self.rw_prune_spin.setValue(0.010)
        opt_grid.addWidget(self.rw_prune_spin, 2, 3)

        opt_grid.addWidget(QLabel(lang.Lang(en="Diff Threshold:", ja=u"大差分しきい値:").output()), 3, 0)
        self.rw_diff_thr_spin = QDoubleSpinBox(self)
        self.rw_diff_thr_spin.setRange(0.01, 1.0)
        self.rw_diff_thr_spin.setDecimals(2)
        self.rw_diff_thr_spin.setSingleStep(0.05)
        self.rw_diff_thr_spin.setValue(0.15)
        opt_grid.addWidget(self.rw_diff_thr_spin, 3, 1)

        opt_grid.addWidget(QLabel(lang.Lang(en="Smooth Iters:", ja=u"境界スムース回数:").output()), 3, 2)
        self.rw_smooth_spin = QSpinBox(self)
        self.rw_smooth_spin.setRange(0, 3)
        self.rw_smooth_spin.setValue(0)
        opt_grid.addWidget(self.rw_smooth_spin, 3, 3)

        ana_layout.addLayout(opt_grid)

        chk_row1 = QHBoxLayout()
        self.rw_rollup_ex_chk = QCheckBox(
            lang.Lang(en="Roll up unmatched EX/helper bones to parent", ja=u"未照合の補助骨（EX等）を親ボーンへ自動集約").output()
        )
        self.rw_rollup_ex_chk.setChecked(True)
        chk_row1.addWidget(self.rw_rollup_ex_chk)

        self.rw_auto_align_chk = QCheckBox(lang.Lang(en="Auto-Align Scale/Pos", ja=u"体格・位置差を自動補正").output())
        self.rw_auto_align_chk.setChecked(True)
        chk_row1.addWidget(self.rw_auto_align_chk)
        chk_row1.addStretch(1)
        ana_layout.addLayout(chk_row1)

        chk_row = QHBoxLayout()
        self.rw_respect_locked_chk = QCheckBox(
            lang.Lang(en="Protect Locked Bones (liw)", ja=u"ロック中ボーンを保護").output()
        )
        self.rw_respect_locked_chk.setChecked(True)
        chk_row.addWidget(self.rw_respect_locked_chk)

        self.rw_selected_verts_only_chk = QCheckBox(
            lang.Lang(en="Analyze Selected Vertices Only (if selected)", ja=u"頂点 / フェース選択時は選択範囲のみ解析").output()
        )
        self.rw_selected_verts_only_chk.setChecked(True)
        chk_row.addWidget(self.rw_selected_verts_only_chk)
        chk_row.addStretch(1)
        ana_layout.addLayout(chk_row)

        self.rw_analyze_but = QPushButton(
            lang.Lang(en="Compare Selected JSON with Current Model & Propose Optimal Weights", ja=u"選択 JSON と現在モデルを比較解析して最適ウェイトを提案").output()
        )
        qt.change_button_color(self.rw_analyze_but, textColor=[255, 255, 255], bgColor=[52, 108, 168])
        self.rw_analyze_but.setMinimumHeight(30)
        self.rw_analyze_but.clicked.connect(self._on_rw_analyze_clicked)
        ana_layout.addWidget(self.rw_analyze_but)

        # 解析サマリー表示
        self.rw_summary_label = QLabel(
            lang.Lang(en="Select a reference JSON above and a skinned mesh in viewport, then click Analyze.", ja=u"上のリストで比較元 JSON を選び、ビューポートで対象メッシュを選択して比較解析を実行してください。").output()
        )
        self.rw_summary_label.setWordWrap(True)
        qt.change_button_color(self.rw_summary_label, textColor=[210, 224, 236], bgColor=[42, 46, 54])
        self.rw_summary_label.setMargin(6)
        ana_layout.addWidget(self.rw_summary_label)

        # 詳細結果サブタブ（ボーン別比較 / 頂点別最適提案 / ボーン照合一覧）
        self.rw_result_tabs = QTabWidget(self)
        self.rw_result_tabs.setMinimumHeight(180)

        self.rw_bone_table = QTableWidget(0, 5, self)
        self.rw_bone_table.setHorizontalHeaderLabels([
            lang.Lang(en="Bone", ja=u"ボーン").output(),
            lang.Lang(en="Cur Verts", ja=u"現在頂点").output(),
            lang.Lang(en="Prop Verts", ja=u"提案頂点").output(),
            lang.Lang(en="Avg Diff", ja=u"平均差分").output(),
            lang.Lang(en="Diagnosis", ja=u"診断").output(),
        ])
        self.rw_bone_table.verticalHeader().setVisible(False)
        self.rw_bone_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rw_bone_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        bhdr = self.rw_bone_table.horizontalHeader()
        bhdr.setSectionResizeMode(0, QHeaderView.Stretch)
        for col_i in (1, 2, 3):
            bhdr.setSectionResizeMode(col_i, QHeaderView.ResizeToContents)
        bhdr.setSectionResizeMode(4, QHeaderView.Stretch)
        self.rw_result_tabs.addTab(self.rw_bone_table, lang.Lang(en="Bone Comparison", ja=u"ボーン別比較").output())

        self.rw_vtx_table = QTableWidget(0, 5, self)
        self.rw_vtx_table.setHorizontalHeaderLabels([
            lang.Lang(en="Vertex", ja=u"頂点").output(),
            lang.Lang(en="Diff", ja=u"差分").output(),
            lang.Lang(en="Current Weights", ja=u"現在ウェイト").output(),
            lang.Lang(en="Proposed Optimal Weights", ja=u"提案最適ウェイト").output(),
            lang.Lang(en="Note", ja=u"理由").output(),
        ])
        self.rw_vtx_table.verticalHeader().setVisible(False)
        self.rw_vtx_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rw_vtx_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.rw_vtx_table.itemClicked.connect(self._on_rw_vtx_row_clicked)
        vhdr = self.rw_vtx_table.horizontalHeader()
        vhdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        vhdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        vhdr.setSectionResizeMode(2, QHeaderView.Stretch)
        vhdr.setSectionResizeMode(3, QHeaderView.Stretch)
        vhdr.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.rw_result_tabs.addTab(self.rw_vtx_table, lang.Lang(en="Vertex Proposals", ja=u"頂点別・最適提案").output())

        self.rw_map_text = QPlainTextEdit(self)
        self.rw_map_text.setReadOnly(True)
        self.rw_result_tabs.addTab(self.rw_map_text, lang.Lang(en="Bone Mapping", ja=u"ボーン照合詳細").output())

        ana_layout.addWidget(self.rw_result_tabs)

        # 適用ボタン行
        apply_row = QHBoxLayout()
        apply_row.setSpacing(5)

        self.rw_sel_diff_but = QPushButton(lang.Lang(en="Select Diff Verts", ja=u"大差分頂点を選択").output())
        self.rw_sel_diff_but.clicked.connect(self._on_rw_select_diff_verts)
        apply_row.addWidget(self.rw_sel_diff_but)

        self.rw_apply_sel_but = QPushButton(lang.Lang(en="Apply to Selected Verts", ja=u"選択頂点へ適用").output())
        self.rw_apply_sel_but.clicked.connect(lambda: self._on_rw_apply_proposal("selected"))
        apply_row.addWidget(self.rw_apply_sel_but)

        self.rw_apply_diff_but = QPushButton(lang.Lang(en="Apply to Diff Verts", ja=u"大差分頂点へ適用").output())
        qt.change_button_color(self.rw_apply_diff_but, textColor=[255, 255, 255], bgColor=[56, 128, 108])
        self.rw_apply_diff_but.clicked.connect(lambda: self._on_rw_apply_proposal("diff_only"))
        apply_row.addWidget(self.rw_apply_diff_but)

        self.rw_apply_all_but = QPushButton(lang.Lang(en="Apply All Proposed", ja=u"対象全体へ適用").output())
        qt.change_button_color(self.rw_apply_all_but, textColor=[255, 255, 255], bgColor=[158, 104, 46])
        self.rw_apply_all_but.clicked.connect(lambda: self._on_rw_apply_proposal("all"))
        apply_row.addWidget(self.rw_apply_all_but)
        ana_layout.addLayout(apply_row)

        layout.addWidget(ana_box)
        layout.addStretch(1)

        self._update_rw_skel_option_states()
        self._update_rw_apply_buttons_enabled()
        self.reload_reference_weight_list()
        return outer

    def _current_rw_dir(self):
        raw = str(self.rw_dir_edit.text() or "").strip() if hasattr(self, "rw_dir_edit") else ""
        return storage.get_active_reference_weight_dir(raw)

    def _on_rw_dir_edited(self):
        raw = str(self.rw_dir_edit.text() or "").strip()
        default_dir = storage.get_default_reference_weight_dir()
        if raw and os.path.normcase(os.path.normpath(raw)) == os.path.normcase(os.path.normpath(default_dir)):
            storage.save_reference_weight_prefs({"custom_dir": ""})
        else:
            storage.save_reference_weight_prefs({"custom_dir": raw})
        self.reload_reference_weight_list()

    def _on_rw_browse_dir(self):
        start_dir = self._current_rw_dir()
        chosen = QFileDialog.getExistingDirectory(
            self,
            lang.Lang(en="Select Reference Weight JSON Folder", ja=u"リファレンスウェイト保存先フォルダを選択").output(),
            start_dir,
        )
        if not chosen:
            return
        norm_path = os.path.normpath(chosen)
        self.rw_dir_edit.setText(norm_path)
        storage.save_reference_weight_prefs({"custom_dir": norm_path})
        self.reload_reference_weight_list()
        self._set_status(u"保存先フォルダを変更しました: {0}".format(norm_path))

    def _on_rw_open_dir(self):
        folder = os.path.normpath(self._current_rw_dir())
        try:
            if hasattr(os, "startfile"):
                os.startfile(folder)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        except Exception as exc:
            self._set_status(u"フォルダを開けませんでした: {0}".format(exc), error=True)

    def _on_rw_reset_dir(self):
        default_dir = storage.get_default_reference_weight_dir()
        self.rw_dir_edit.setText(default_dir)
        storage.save_reference_weight_prefs({"custom_dir": ""})
        self.reload_reference_weight_list()
        self._set_status(u"保存先フォルダを既定の専用フォルダへ戻しました。")

    def reload_reference_weight_list(self, select_path=None):
        """指定フォルダ内の保存済みリファレンスウェイト JSON 一覧を更新する。"""
        if not hasattr(self, "rw_file_table"):
            return
        try:
            entries = storage.list_reference_weight_files(self._current_rw_dir())
        except Exception as exc:
            entries = []
            self._set_status(u"一覧読込エラー: {0}".format(exc), error=True)

        self._rw_file_entries = entries
        self.rw_file_table.setRowCount(len(entries))
        row_to_select = -1
        norm_target = os.path.normcase(os.path.normpath(select_path)) if select_path else ""

        for idx, rec in enumerate(entries):
            name_item = QTableWidgetItem(rec["name"])
            tip = u"ファイル: {0}\n対象メッシュ: {1}".format(rec["path"], ", ".join(rec.get("mesh_names") or []))
            if rec.get("memo"):
                tip += u"\nメモ: {0}".format(rec["memo"])
            name_item.setToolTip(tip)

            m_item = QTableWidgetItem(str(rec["mesh_count"]))
            m_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            b_item = QTableWidgetItem(str(rec["bone_count"]))
            b_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            v_item = QTableWidgetItem(str(rec["total_vertices"]))
            v_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            t_item = QTableWidgetItem(rec["saved_at"])

            self.rw_file_table.setItem(idx, 0, name_item)
            self.rw_file_table.setItem(idx, 1, m_item)
            self.rw_file_table.setItem(idx, 2, b_item)
            self.rw_file_table.setItem(idx, 3, v_item)
            self.rw_file_table.setItem(idx, 4, t_item)

            if norm_target and os.path.normcase(os.path.normpath(rec["path"])) == norm_target:
                row_to_select = idx

        if row_to_select >= 0:
            self.rw_file_table.selectRow(row_to_select)
        elif entries:
            self.rw_file_table.selectRow(0)
        self._on_rw_file_selection_changed()

    def _update_rw_skel_option_states(self):
        if not hasattr(self, "rw_skel_new_rb"):
            return
        is_new = bool(self.rw_skel_new_rb.isChecked())
        self.rw_skel_scale_spin.setEnabled(is_new)
        self.rw_skel_inc_ex_chk.setEnabled(is_new)
        self.rw_skel_inc_unused_chk.setEnabled(is_new)
        self.rw_skel_center_x_chk.setEnabled(is_new)
        self.rw_skel_bind_chk.setEnabled(not is_new)

    def _on_rw_file_selection_changed(self):
        """選択中 JSON のメイン骨格・補助ボーン（EX）・固有骨・未使用骨の内訳をプレビュー表示する。"""
        if not hasattr(self, "rw_skel_info_label"):
            return
        entry = self._get_selected_rw_entry()
        if entry is None:
            self.rw_skel_info_label.setText(
                lang.Lang(
                    en="Select a JSON above to inspect its main & helper (EX) bones.",
                    ja=u"上のリストで JSON を選択すると、含まれるメイン骨・補助ボーン（EX 等）の内訳を表示します。",
                ).output()
            )
            return
        try:
            payload = storage.load_reference_weight_json(entry["path"])
            info = skeleton_builder.inspect_reference_bones(payload)
            ex_names = [b.get("short_name", "") for b in info["helper_ex_bones"]]
            ex_sample = ", ".join(ex_names[:6]) + (" ..." if len(ex_names) > 6 else "")
            self.rw_skel_info_label.setText(
                u"選択中: {0}（元接頭辞: {1}） ｜ メイン骨格: {2} 本 / 補助ボーン(EX): {3} 本 / 固有骨: {4} 本 / 未使用(0頂点): {5} 本\n"
                u"補助ボーン例: {6}".format(
                    entry["name"],
                    info["detected_prefix"] or u"なし",
                    len(info["main_bones"]),
                    len(info["helper_ex_bones"]),
                    len(info["accessory_bones"]),
                    len(info["unused_bones"]),
                    ex_sample or u"なし",
                )
            )
        except Exception as exc:
            self.rw_skel_info_label.setText(u"ボーン構成の読み込みに失敗しました: {0}".format(exc))

    def _on_rw_create_bones_clicked(self):
        """選択中 JSON から補助ボーン付き新規スケルトン作成、または既存スケルトンへ補助ボーン追加を実行する。"""
        entry = self._get_selected_rw_entry()
        if entry is None:
            self._set_status(u"ボーン作成元のリファレンス JSON を一覧から選択してください。", error=True)
            return

        try:
            payload = storage.load_reference_weight_json(entry["path"])
        except Exception as exc:
            self._set_status(u"JSON 読込エラー: {0}".format(exc), error=True)
            return

        prefix_txt = str(self.rw_skel_prefix_edit.text() or "").strip()
        is_new = bool(self.rw_skel_new_rb.isChecked())
        try:
            if is_new:
                res = skeleton_builder.create_skeleton_from_reference_json(
                    ref_payload=payload,
                    target_prefix=prefix_txt,
                    include_helper_ex=bool(self.rw_skel_inc_ex_chk.isChecked()),
                    include_accessory=bool(self.rw_skel_inc_acc_chk.isChecked()),
                    include_unused=bool(self.rw_skel_inc_unused_chk.isChecked()),
                    center_root_x=bool(self.rw_skel_center_x_chk.isChecked()),
                    scale_factor=float(self.rw_skel_scale_spin.value()),
                    move_to_frame_zero=bool(self.rw_frame0_chk.isChecked()),
                    restore_original_frame=True,
                )
                self._set_status(
                    u"補助ボーン付きスケルトンを作成しました: 計 {0} 本（うち補助ボーン {1} 本 / Ctrl+Z で 1 回 Undo 可能）".format(
                        res["created_count"], res["helper_count"]
                    )
                )
            else:
                res = skeleton_builder.add_helper_bones_to_existing_skeleton(
                    ref_payload=payload,
                    seed_nodes=None,
                    target_prefix=prefix_txt,
                    include_accessory=bool(self.rw_skel_inc_acc_chk.isChecked()),
                    bind_to_meshes=bool(self.rw_skel_bind_chk.isChecked()),
                    move_to_frame_zero=bool(self.rw_frame0_chk.isChecked()),
                    restore_original_frame=True,
                )
                self._set_status(
                    u"既存スケルトンへ補助ボーンを追加配置しました: 新規 {0} 本（スキップ {1} 本 / スキン追加 {2} 件 / Ctrl+Z 可能）".format(
                        res["created_count"], res["skipped_count"], res["bound_pairs"]
                    )
                )
        except Exception as exc:
            self._set_status(u"ボーン作成エラー: {0}".format(exc), error=True)

    def _get_selected_rw_entry(self):
        rows = sorted(set(idx.row() for idx in self.rw_file_table.selectedIndexes()))
        if not rows:
            return None
        r = rows[0]
        if 0 <= r < len(self._rw_file_entries):
            return self._rw_file_entries[r]
        return None

    def _on_rw_export_clicked(self):
        raw_name = str(self.rw_name_edit.text() or "").strip() or storage.DEFAULT_REF_WEIGHT_NAME
        safe_name = storage.sanitize_reference_name(raw_name)
        save_dir = self._current_rw_dir()
        target_path = os.path.join(save_dir, safe_name + ".json")

        # 既存ファイルがある場合は非バッチ時のみ上書き確認を出す
        if os.path.exists(target_path):
            is_batch = False
            try:
                is_batch = bool(cmds.about(batch=True))
            except Exception:
                is_batch = False
            if not is_batch:
                ans = QMessageBox.question(
                    self,
                    "SIWeightEditor Improve",
                    u"同名のファイルが既に存在します。\n上書き保存しますか？\n\n{0}".format(target_path),
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.Yes,
                )
                if ans != QMessageBox.Yes:
                    return

        try:
            out_path, payload = storage.export_reference_weight_json(
                meshes=None,
                save_name=safe_name,
                save_dir=save_dir,
                move_to_frame_zero=bool(self.rw_frame0_chk.isChecked()),
                restore_original_frame=True,
                memo=str(self.rw_memo_edit.text() or "").strip(),
                overwrite=True,
            )
        except Exception as exc:
            self._set_status(u"JSON 書き出しエラー: {0}".format(exc), error=True)
            return

        self.rw_name_edit.setText(safe_name)
        storage.save_reference_weight_prefs({"last_export_name": safe_name})
        self.reload_reference_weight_list(select_path=out_path)
        self._set_status(
            u"リファレンスウェイトを書き出しました: {0}.json（メッシュ {1} / ボーン {2} / 頂点 {3}）".format(
                safe_name, payload["mesh_count"], payload["bone_count"], payload["total_vertices"]
            ),
            detail=out_path,
        )

    def _on_rw_rename_clicked(self):
        entry = self._get_selected_rw_entry()
        if entry is None:
            self._set_status(u"名前変更する JSON をリストから選択してください。", error=True)
            return
        new_name, ok = QInputDialog.getText(
            self,
            lang.Lang(en="Rename Reference Weight JSON", ja=u"リファレンスウェイト名の変更").output(),
            lang.Lang(en="New name (without .json):", ja=u"新しい保存名（.json は自動付与）:").output(),
            text=entry["name"],
        )
        if not ok or not str(new_name or "").strip():
            return
        try:
            new_path = storage.rename_reference_weight_file(entry["path"], new_name)
        except Exception as exc:
            self._set_status(u"名前変更エラー: {0}".format(exc), error=True)
            return
        self.reload_reference_weight_list(select_path=new_path)
        self._set_status(u"保存名を変更しました: {0}".format(os.path.basename(new_path)))

    def _on_rw_delete_clicked(self):
        entry = self._get_selected_rw_entry()
        if entry is None:
            self._set_status(u"削除する JSON をリストから選択してください。", error=True)
            return
        is_batch = False
        try:
            is_batch = bool(cmds.about(batch=True))
        except Exception:
            is_batch = False
        if not is_batch:
            ans = QMessageBox.question(
                self,
                "SIWeightEditor Improve",
                u"選択したリファレンスウェイト JSON を削除しますか？\n\n{0}".format(entry["path"]),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                return
        try:
            storage.delete_reference_weight_file(entry["path"])
        except Exception as exc:
            self._set_status(u"削除エラー: {0}".format(exc), error=True)
            return
        self.reload_reference_weight_list()
        self._set_status(u"リファレンスウェイトを削除しました: {0}".format(entry["filename"]))

    def _update_rw_apply_buttons_enabled(self):
        has_res = self._rw_last_analysis is not None
        for attr in ("rw_sel_diff_but", "rw_apply_sel_but", "rw_apply_diff_but", "rw_apply_all_but"):
            if hasattr(self, attr):
                getattr(self, attr).setEnabled(has_res)

    def _on_rw_analyze_clicked(self):
        entry = self._get_selected_rw_entry()
        if entry is None:
            self._set_status(u"比較元のリファレンス JSON を一覧から選択してください。", error=True)
            return

        meshes, vtx_map = storage.collect_skinned_meshes_from_selection()
        if not meshes:
            self._set_status(u"比較対象のスキニング済みメッシュ（または頂点）をビューポートで選択してください。", error=True)
            return

        target_mesh = meshes[0]
        target_vids = None
        if self.rw_selected_verts_only_chk.isChecked() and vtx_map.get(target_mesh):
            target_vids = vtx_map[target_mesh]

        try:
            ref_payload = storage.load_reference_weight_json(entry["path"])
            res = analyzer.analyze_mesh_against_reference(
                ref_payload=ref_payload,
                target_mesh=target_mesh,
                target_vids=target_vids,
                compare_mode=self.rw_compare_mode_combo.currentData() or "auto",
                rollup_unmatched_helpers=bool(self.rw_rollup_ex_chk.isChecked()),
                region_filter=self.rw_region_combo.currentData() or "all",
                blend_ratio=float(self.rw_blend_spin.value()) / 100.0,
                max_influences=int(self.rw_max_inf_spin.value()),
                prune_threshold=float(self.rw_prune_spin.value()),
                diff_threshold=float(self.rw_diff_thr_spin.value()),
                smooth_iters=int(self.rw_smooth_spin.value()),
                auto_align=bool(self.rw_auto_align_chk.isChecked()),
                respect_locked=bool(self.rw_respect_locked_chk.isChecked()),
                move_to_frame_zero=bool(self.rw_frame0_chk.isChecked()),
                restore_original_frame=True,
            )
        except Exception as exc:
            self._set_status(u"比較解析エラー: {0}".format(exc), error=True)
            return

        self._rw_last_analysis = res
        self._populate_rw_analysis_views(entry, res)
        self._update_rw_apply_buttons_enabled()

        self._set_status(
            u"比較解析完了: {0} vs {1} ｜ 一致スコア {2:.1f}% / 大差分 {3} 頂点".format(
                res["mesh_short"], entry["name"], res["match_score"], res["large_diff_count"]
            )
        )

    def _populate_rw_analysis_views(self, ref_entry, res):
        bm = res["bone_mapping"]
        if res["match_mode"] == "index":
            mode_str = u"同一トポロジ直接比較"
        elif res["match_mode"] == "bone_space":
            mode_str = u"ボーンローカル正規化空間（ポーズ/体格差対応）"
        else:
            mode_str = u"ワールドサーフェス重心補間 (スケール比:{0:.2f})".format(res["align_scale"])

        rollup_cnt = len(bm.get("rollup_entries") or [])
        self.rw_summary_label.setText(
            u"対象: {0}（解析 {1} 頂点） vs リファレンス: {2} ｜ 方式: {3}\n"
            u"一致スコア: {4:.1f}% ｜ 平均差分: {5:.3f} ｜ 大差分: {6} ｜ MaxInf超過: {7} ｜ 微小ゴミ: {8} ｜ 照合: {9} 本 (親集約 {10} 本)".format(
                res["mesh_short"],
                len(res["scope_vids"]),
                ref_entry["name"],
                mode_str,
                res["match_score"],
                res["avg_diff"],
                res["large_diff_count"],
                res["over_max_inf_count"],
                res["dust_vtx_count"],
                len(bm["matched_pairs"]),
                rollup_cnt,
            )
        )
        score = float(res["match_score"])
        if score >= 90.0:
            qt.change_button_color(self.rw_summary_label, textColor=[165, 240, 185], bgColor=[38, 52, 44])
        elif score >= 70.0:
            qt.change_button_color(self.rw_summary_label, textColor=[255, 224, 130], bgColor=[58, 52, 38])
        else:
            qt.change_button_color(self.rw_summary_label, textColor=[255, 165, 130], bgColor=[60, 42, 38])

        # ボーン別比較テーブル
        bone_rows = res["bone_rows"]
        self.rw_bone_table.setRowCount(len(bone_rows))
        for idx, br in enumerate(bone_rows):
            name_txt = br["bone_name"] + (u" [Lock]" if br["locked"] else "")
            self.rw_bone_table.setItem(idx, 0, QTableWidgetItem(name_txt))

            c_it = QTableWidgetItem(str(br["cur_vtx_count"]))
            c_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            p_it = QTableWidgetItem(str(br["prop_vtx_count"]))
            p_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            d_it = QTableWidgetItem("{0:.3f}".format(br["avg_abs_diff"]))
            d_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            diag_it = QTableWidgetItem(br["diagnosis"])
            if br["avg_abs_diff"] >= 0.15:
                diag_it.setForeground(QColor(255, 175, 115))
            elif br["diagnosis"] == u"適正":
                diag_it.setForeground(QColor(150, 230, 170))

            self.rw_bone_table.setItem(idx, 1, c_it)
            self.rw_bone_table.setItem(idx, 2, p_it)
            self.rw_bone_table.setItem(idx, 3, d_it)
            self.rw_bone_table.setItem(idx, 4, diag_it)

        # 頂点別・最適ウェイト提案テーブル（上位 300 件）
        v_rows = res["vtx_proposals"][:300]
        self.rw_vtx_table.setRowCount(len(v_rows))
        for idx, vr in enumerate(v_rows):
            v_item = QTableWidgetItem("vtx[{0}]".format(vr["vid"]))
            v_item.setData(Qt.UserRole, int(vr["vid"]))
            d_item = QTableWidgetItem("{0:.3f}".format(vr["diff"]))
            d_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if vr["diff"] >= float(self.rw_diff_thr_spin.value()):
                d_item.setForeground(QColor(255, 170, 110))
            self.rw_vtx_table.setItem(idx, 0, v_item)
            self.rw_vtx_table.setItem(idx, 1, d_item)
            self.rw_vtx_table.setItem(idx, 2, QTableWidgetItem(vr["cur_text"]))
            self.rw_vtx_table.setItem(idx, 3, QTableWidgetItem(vr["prop_text"]))
            self.rw_vtx_table.setItem(idx, 4, QTableWidgetItem(vr["reason"]))

        # ボーン照合詳細テキスト（直接照合 / 親へ自動集約 / 未使用 0 頂点 / 未照合）
        lines = [u"【直接照合済みボーン ({0} 本)】".format(len(bm["matched_pairs"]))]
        for mp in bm["matched_pairs"]:
            lines.append("  {0}  ->  {1}  [{2}]".format(mp["ref_bone"], mp["cur_bone"], mp["method"]))
        if bm.get("rollup_entries"):
            lines.append("")
            lines.append(u"【親ボーンへ自動集約（EX 補助骨・固有骨: {0} 本）】".format(len(bm["rollup_entries"])))
            for re_it in bm["rollup_entries"]:
                lines.append("  {0}  --(親: {1})-->  {2}".format(re_it["ref_bone"], re_it["via_ref_parent"], re_it["cur_bone"]))
        if bm.get("unused_ref"):
            lines.append("")
            lines.append(u"【リファレンス側 未使用 0 頂点ボーン ({0} 本・除外済)】".format(len(bm["unused_ref"])))
            lines.append("  " + ", ".join(bm["unused_ref"]))
        if bm["unmatched_ref"]:
            lines.append("")
            lines.append(u"【リファレンス側 未照合ボーン ({0} 本)】".format(len(bm["unmatched_ref"])))
            lines.append("  " + ", ".join(bm["unmatched_ref"]))
        if bm["unmatched_cur"]:
            lines.append("")
            lines.append(u"【現在モデル側のみ存在 ({0} 本)】".format(len(bm["unmatched_cur"])))
            lines.append("  " + ", ".join(bm["unmatched_cur"]))
        self.rw_map_text.setPlainText("\n".join(lines))

    def _on_rw_vtx_row_clicked(self, item):
        if not self._rw_last_analysis:
            return
        row = item.row()
        v_item = self.rw_vtx_table.item(row, 0)
        if v_item is None:
            return
        vid = v_item.data(Qt.UserRole)
        mesh_long = self._rw_last_analysis.get("mesh_long") or ""
        if vid is not None and mesh_long and cmds.objExists(mesh_long):
            try:
                cmds.select("{0}.vtx[{1}]".format(mesh_long, int(vid)), replace=True)
            except Exception:
                pass

    def _on_rw_select_diff_verts(self):
        if not self._rw_last_analysis:
            return
        mesh_long = self._rw_last_analysis["mesh_long"]
        vids = self._rw_last_analysis.get("large_diff_vids") or []
        if not vids:
            self._set_status(u"しきい値以上の大差分頂点はありません。")
            return
        if not cmds.objExists(mesh_long):
            self._set_status(u"対象メッシュが見つかりません。", error=True)
            return
        comps = ["{0}.vtx[{1}]".format(mesh_long, vid) for vid in vids]
        cmds.select(comps, replace=True)
        self._set_status(u"大差分頂点を {0} 個ビューポートで選択しました。".format(len(vids)))

    def _on_rw_apply_proposal(self, apply_mode):
        if not self._rw_last_analysis:
            self._set_status(u"先に比較解析を実行してください。", error=True)
            return
        try:
            res = analyzer.apply_proposed_weights(self._rw_last_analysis, apply_mode=apply_mode)
        except Exception as exc:
            self._set_status(u"最適ウェイト適用エラー: {0}".format(exc), error=True)
            return
        cnt = int(res.get("applied_count", 0))
        if cnt <= 0:
            self._set_status(u"適用対象の頂点がありません（選択頂点モードの場合は頂点を選択してください）。", error=True)
            return
        self._set_status(
            u"最適ウェイト提案を適用しました: {0}（{1} 頂点 / Ctrl+Z で 1 回 Undo 可能）".format(
                res["mesh_short"], cnt
            )
        )

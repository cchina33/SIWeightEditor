# -*- coding: utf-8 -*-
"""0F 頂点座標チェック（A/T ポーズ基準 JSON 照合・修復）および裏面メッシュ作成タブの UI Mixin。"""

from ... import lang
from ... import qt
from ...qt import *


class VtxCheckBackfaceTabMixin(object):
    """ModelEditWindow に「0F 頂点チェック / 裏面作成」タブを追加する Mixin。"""

    def _build_vtx_check_backface_tab(self):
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
                en="Verify and repair 0F (A/T-pose) vertex coordinates via JSON, and create backface meshes.",
                ja=u"0F（A/T ポーズ）基準の頂点座標 JSON 保存・照合・ズレ修復機能と、裏面メッシュ作成機能をまとめたタブです。",
            ).output()
        )
        guide_label.setWordWrap(True)
        qt.change_button_color(guide_label, textColor=[220, 224, 232], bgColor=[48, 52, 60])
        guide_label.setMargin(6)
        layout.addWidget(guide_label)

        # 0F（A/T ポーズ）頂点座標の保存・照合チェック
        vtx_ref_box = QGroupBox(
            lang.Lang(
                en="0F Vertex Position Check (A/T-Pose Reference JSON)",
                ja=u"0F 頂点座標チェック（A/T ポーズ基準 JSON 保存・照合）",
            ).output()
        )
        vtx_ref_layout = QVBoxLayout(vtx_ref_box)
        vtx_ref_layout.setContentsMargins(8, 6, 8, 6)
        vtx_ref_layout.setSpacing(5)

        vtx_ref_opt_row = QHBoxLayout()
        vtx_ref_opt_row.setContentsMargins(0, 0, 0, 0)
        vtx_ref_opt_row.setSpacing(6)

        vtx_ref_opt_row.addWidget(
            QLabel(lang.Lang(en="Ref Frame:", ja=u"基準フレーム:").output())
        )
        self.vtx_ref_frame_spin = QSpinBox(self)
        self.vtx_ref_frame_spin.setRange(-100000, 100000)
        self.vtx_ref_frame_spin.setValue(0)
        self.vtx_ref_frame_spin.setMaximumWidth(68)
        self.vtx_ref_frame_spin.setToolTip(
            lang.Lang(
                en="A-pose / T-pose reference frame (default: 0)",
                ja=u"A ポーズまたは T ポーズの基準フレーム（既定: 0）",
            ).output()
        )
        vtx_ref_opt_row.addWidget(self.vtx_ref_frame_spin)

        self.vtx_ref_switch_frame_chk = QCheckBox(
            lang.Lang(
                en="Temp move to Ref Frame",
                ja=u"保存・照合時に基準フレームへ一時移動",
            ).output()
        )
        self.vtx_ref_switch_frame_chk.setChecked(True)
        self.vtx_ref_switch_frame_chk.setToolTip(
            lang.Lang(
                en="Temporarily switches to the reference frame to capture/verify A/T-pose coordinates, then returns to the original frame.",
                ja=u"ポージング中のフレームからでも一時的に基準フレーム（0F）へ移動して取得・照合し、終了後に元のフレームへ戻します。",
            ).output()
        )
        vtx_ref_opt_row.addWidget(self.vtx_ref_switch_frame_chk)

        vtx_ref_opt_row.addWidget(
            QLabel(lang.Lang(en="Tol:", ja=u"許容誤差:").output())
        )
        self.vtx_ref_tol_spin = QDoubleSpinBox(self)
        self.vtx_ref_tol_spin.setDecimals(5)
        self.vtx_ref_tol_spin.setRange(0.0, 100.0)
        self.vtx_ref_tol_spin.setSingleStep(0.001)
        self.vtx_ref_tol_spin.setValue(0.001)
        self.vtx_ref_tol_spin.setMaximumWidth(82)
        vtx_ref_opt_row.addWidget(self.vtx_ref_tol_spin)
        vtx_ref_opt_row.addStretch(1)
        vtx_ref_layout.addLayout(vtx_ref_opt_row)

        vtx_ref_btn_row = QHBoxLayout()
        vtx_ref_btn_row.setContentsMargins(0, 0, 0, 0)
        vtx_ref_btn_row.setSpacing(6)

        self.save_vtx_ref_but = QPushButton(
            lang.Lang(
                en="Save 0F Vertex Pos (JSON)",
                ja=u"選択メッシュの頂点座標を JSON 保存",
            ).output()
        )
        self.save_vtx_ref_but.setMinimumHeight(28)
        self.save_vtx_ref_but.setToolTip(
            lang.Lang(
                en="Saves world-space vertex positions of selected mesh(es) at the reference frame (0F) to JSON.",
                ja=u"選択メッシュの基準フレーム（0F）における全頂点ワールド座標を JSON へ保存します。",
            ).output()
        )
        self.save_vtx_ref_but.clicked.connect(self.save_selected_mesh_vertex_positions)
        vtx_ref_btn_row.addWidget(self.save_vtx_ref_but, 2)

        self.verify_vtx_ref_but = QPushButton(
            lang.Lang(
                en="Verify Vertex Pos",
                ja=u"選択メッシュの座標を照合",
            ).output()
        )
        self.verify_vtx_ref_but.setMinimumHeight(28)
        self.verify_vtx_ref_but.setToolTip(
            lang.Lang(
                en="Compares selected mesh(es) against saved 0F vertex position JSON to detect weight loss or pose drift.",
                ja=u"保存済みの 0F 頂点座標 JSON と現在メッシュを照合し、ウェイト消失やポーズ崩れによる座標ズレを検出します。",
            ).output()
        )
        self.verify_vtx_ref_but.clicked.connect(self.verify_selected_mesh_vertex_positions)
        vtx_ref_btn_row.addWidget(self.verify_vtx_ref_but, 2)

        self.select_vtx_mismatch_but = QPushButton(
            lang.Lang(en="Select Mismatched", ja=u"ズレ頂点を選択").output()
        )
        self.select_vtx_mismatch_but.setMinimumHeight(28)
        self.select_vtx_mismatch_but.setEnabled(False)
        self.select_vtx_mismatch_but.clicked.connect(self.select_mismatched_ref_vertices)
        vtx_ref_btn_row.addWidget(self.select_vtx_mismatch_but, 1)

        self.open_vtx_ref_dir_but = QPushButton(
            lang.Lang(en="Folder", ja=u"保存先").output()
        )
        self.open_vtx_ref_dir_but.setMinimumHeight(28)
        self.open_vtx_ref_dir_but.clicked.connect(self.open_vtx_pos_ref_folder)
        vtx_ref_btn_row.addWidget(self.open_vtx_ref_dir_but, 0)
        vtx_ref_layout.addLayout(vtx_ref_btn_row)

        vtx_ref_fix_row = QHBoxLayout()
        vtx_ref_fix_row.setContentsMargins(0, 0, 0, 0)
        vtx_ref_fix_row.setSpacing(6)

        self.vtx_ref_only_sel_chk = QCheckBox(
            lang.Lang(
                en="Selected vertices only",
                ja=u"選択頂点のみ修正",
            ).output()
        )
        self.vtx_ref_only_sel_chk.setChecked(False)
        self.vtx_ref_only_sel_chk.setToolTip(
            lang.Lang(
                en="ON: Restores only the currently selected mismatched vertices.\nOFF: Restores all mismatched vertices on selected mesh(es).",
                ja=u"ON：ビューポートで選択中のズレ頂点のみ 0F 座標へ戻します。\nOFF：選択メッシュのズレ頂点すべてを 0F 座標へ戻します。",
            ).output()
        )
        vtx_ref_fix_row.addWidget(self.vtx_ref_only_sel_chk, 0)

        self.fix_vtx_ref_but = QPushButton(
            lang.Lang(
                en="Fix Mismatched Vertices to 0F Position",
                ja=u"ズレた頂点を 0F 座標へ修正（Undo 対応）",
            ).output()
        )
        self.fix_vtx_ref_but.setMinimumHeight(30)
        self.fix_vtx_ref_but.setToolTip(
            lang.Lang(
                en="Moves mismatched vertices back to their saved 0F world-space coordinates (single Undo chunk, auto re-verifies afterwards).",
                ja=u"保存済み 0F 基準 JSON のワールド座標へズレ頂点を戻します（Ctrl+Z 1 回で復帰可・修正後に自動で再照合します）。",
            ).output()
        )
        qt.change_button_color(self.fix_vtx_ref_but, textColor=[240, 245, 255], bgColor=[64, 102, 142])
        self.fix_vtx_ref_but.clicked.connect(self.fix_mismatched_ref_vertices)
        vtx_ref_fix_row.addWidget(self.fix_vtx_ref_but, 1)
        vtx_ref_layout.addLayout(vtx_ref_fix_row)

        self.fix_and_apply_weights_but = QPushButton(
            lang.Lang(
                en="Repair 0F Positions & Apply Saved Weights (Rebind)",
                ja=u"頂点修正 ＋ 保存ウェイトを適用（0F 修復＆再バインド）",
            ).output()
        )
        self.fix_and_apply_weights_but.setMinimumHeight(32)
        self.fix_and_apply_weights_but.setToolTip(
            lang.Lang(
                en="For meshes stuck in a posed shape after losing weights: moves to 0F, restores saved 0F vertex coordinates, and rebinds with saved weight JSON/RAM backup.",
                ja=u"修正完了後にウェイトが消えてポージング状態で戻らなくなった場合に、0F 基準座標へ頂点を戻してから保存済みウェイトを再バインド適用します。",
            ).output()
        )
        qt.change_button_color(self.fix_and_apply_weights_but, textColor=[245, 255, 245], bgColor=[54, 122, 82])
        self.fix_and_apply_weights_but.clicked.connect(self.fix_positions_and_apply_saved_weights)
        vtx_ref_layout.addWidget(self.fix_and_apply_weights_but)

        self.vtx_ref_result_label = QLabel(
            lang.Lang(
                en="Save 0F (A/T-pose) coordinates first, then verify anytime to catch lost weights or broken rest pose.",
                ja=u"先に 0F（A/T ポーズ）の頂点座標を保存しておくと、ポージング後にウェイトが消えて戻らなくなった場合でも即座に照合できます。",
            ).output()
        )
        self.vtx_ref_result_label.setWordWrap(True)
        qt.change_button_color(self.vtx_ref_result_label, textColor=[195, 205, 220], bgColor=[44, 46, 52])
        self.vtx_ref_result_label.setMargin(4)
        vtx_ref_layout.addWidget(self.vtx_ref_result_label)
        self._last_vtx_ref_mismatch_comps = []

        layout.addWidget(vtx_ref_box)

        # 裏面メッシュ作成ツール
        backface_box = QGroupBox(
            lang.Lang(en="Backface Mesh Tool", ja=u"裏面メッシュ作成").output()
        )
        backface_layout = QVBoxLayout(backface_box)
        backface_layout.setContentsMargins(8, 6, 8, 6)
        backface_layout.setSpacing(6)

        self.open_backface_but = QPushButton(
            lang.Lang(
                en="Create Backface Mesh (Preserve UV / Inner Offset)...",
                ja=u"裏面メッシュ作成（UV 維持・内側オフセット）...",
            ).output()
        )
        self.open_backface_but.setMinimumHeight(30)
        self.open_backface_but.setToolTip(
            lang.Lang(
                en="Create a backface mesh from selected mesh or faces with reversed normals and live inward offset without breaking UVs.",
                ja=u"選択メッシュまたは選択フェースから、元メッシュと UV を壊さずに法線反転＋内側オフセットした裏面メッシュを作成します。",
            ).output()
        )
        self.open_backface_but.clicked.connect(self.open_backface_mesh_window)
        backface_layout.addWidget(self.open_backface_but)

        layout.addWidget(backface_box)
        layout.addStretch(1)
        return outer

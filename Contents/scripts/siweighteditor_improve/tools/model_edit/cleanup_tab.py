# -*- coding: utf-8 -*-
"""メッシュ / シーンクリーンアップタブの UI とハンドラ。"""

from maya import cmds

from ... import lang
from ... import qt
from ...qt import *
from .. import rig_cleanup_helper
from . import mesh_check_helper
from .core import _get_skin_cluster


class CleanupTabMixin(object):
    """メッシュ / シーンクリーンアップタブの UI 構築とイベント処理を提供する Mixin。"""

    def _build_cleanup_tab(self):
        self._poly_scan_report = None
        self._ngon_cursor = -1
        self._sym_check_report = None

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        tab = QWidget(scroll)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        layout.addWidget(self._build_polygon_counter_group())
        layout.addWidget(self._build_symmetry_check_group())
        layout.addWidget(self._build_mesh_cleanup_group())
        layout.addWidget(self._build_scene_cleanup_group())
        layout.addStretch(1)

        scroll.setWidget(tab)
        return scroll

    def _build_polygon_counter_group(self):
        """ポリゴンカウンター＆多角形・不正ジオメトリ検出セクションを構築する。"""
        box = QGroupBox(
            lang.Lang(
                en="Polygon Counter & N-gon / Geometry Inspector (Non-Destructive)",
                ja=u"ポリゴンカウンター＆多角形・不正ジオメトリ検出（非破壊・AriPolygonCounter 参考）",
            ).output()
        )
        v_layout = QVBoxLayout(box)
        v_layout.setSpacing(6)

        # スキャン実行バーと検出設定
        top_row = QHBoxLayout()
        top_row.setSpacing(6)

        self.pc_scan_but = QPushButton(
            lang.Lang(en="Scan Selected Meshes", ja=u"選択メッシュをスキャン").output()
        )
        self.pc_scan_but.setMinimumHeight(30)
        qt.change_button_color(self.pc_scan_but, textColor=[255, 255, 255], bgColor=[54, 114, 166])
        self.pc_scan_but.clicked.connect(self.run_polygon_counter_scan_ui)
        top_row.addWidget(self.pc_scan_but, 2)

        top_row.addWidget(
            QLabel(lang.Lang(en="Non-planar Tol:", ja=u"非平面許容誤差:").output())
        )
        self.pc_nonplanar_spin = QDoubleSpinBox()
        self.pc_nonplanar_spin.setRange(0.0001, 10.0)
        self.pc_nonplanar_spin.setDecimals(4)
        self.pc_nonplanar_spin.setSingleStep(0.0005)
        self.pc_nonplanar_spin.setValue(0.0010)
        self.pc_nonplanar_spin.setFixedWidth(82)
        top_row.addWidget(self.pc_nonplanar_spin)

        self.pc_focus_chk = QCheckBox(
            lang.Lang(en="Focus (viewFit)", ja=u"選択時にカメラフォーカス").output()
        )
        self.pc_focus_chk.setChecked(False)
        top_row.addWidget(self.pc_focus_chk)
        v_layout.addLayout(top_row)

        # スキャン概要ラベル
        self.pc_summary_label = QLabel(
            lang.Lang(
                en="Select polygon mesh(es) or a group and click 'Scan Selected Meshes'.",
                ja=u"ポリゴンメッシュまたはグループを選択して「選択メッシュをスキャン」を実行してください。",
            ).output()
        )
        self.pc_summary_label.setWordWrap(True)
        qt.change_button_color(self.pc_summary_label, textColor=[210, 215, 225], bgColor=[46, 48, 54])
        self.pc_summary_label.setMargin(5)
        v_layout.addWidget(self.pc_summary_label)

        # 多角形（N-gon）強調選択行と内訳ボタン
        ngon_row = QHBoxLayout()
        ngon_row.setSpacing(4)

        self.pc_btn_ngons = QPushButton(
            lang.Lang(en="N-gons (5+ sides): -", ja=u"多角形 (5角形以上): -").output()
        )
        self.pc_btn_ngons.setMinimumHeight(28)
        self.pc_btn_ngons.setEnabled(False)
        self.pc_btn_ngons.clicked.connect(lambda: self.select_polygon_counter_category("ngons"))
        ngon_row.addWidget(self.pc_btn_ngons, 2)

        self.pc_btn_ngon5 = QPushButton(lang.Lang(en="5-gon: -", ja=u"5角: -").output())
        self.pc_btn_ngon5.setMinimumHeight(28)
        self.pc_btn_ngon5.setEnabled(False)
        self.pc_btn_ngon5.clicked.connect(lambda: self.select_polygon_counter_category("ngon_5"))
        ngon_row.addWidget(self.pc_btn_ngon5, 1)

        self.pc_btn_ngon6 = QPushButton(lang.Lang(en="6-gon: -", ja=u"6角: -").output())
        self.pc_btn_ngon6.setMinimumHeight(28)
        self.pc_btn_ngon6.setEnabled(False)
        self.pc_btn_ngon6.clicked.connect(lambda: self.select_polygon_counter_category("ngon_6"))
        ngon_row.addWidget(self.pc_btn_ngon6, 1)

        self.pc_btn_ngon7p = QPushButton(lang.Lang(en="7+ gon: -", ja=u"7角以上: -").output())
        self.pc_btn_ngon7p.setMinimumHeight(28)
        self.pc_btn_ngon7p.setEnabled(False)
        self.pc_btn_ngon7p.clicked.connect(lambda: self.select_polygon_counter_category("ngon_7plus"))
        ngon_row.addWidget(self.pc_btn_ngon7p, 1)
        v_layout.addLayout(ngon_row)

        # 多角形 1 面ずつ巡回バー
        step_row = QHBoxLayout()
        step_row.setSpacing(6)
        step_row.addWidget(
            QLabel(lang.Lang(en="N-gon Step Inspect:", ja=u"多角形 1 面巡回:").output())
        )
        self.pc_ngon_prev_but = QPushButton(
            lang.Lang(en="< Prev N-gon", ja=u"◀ 前の多角形").output()
        )
        self.pc_ngon_prev_but.setEnabled(False)
        self.pc_ngon_prev_but.clicked.connect(lambda: self.step_ngon_selection(-1))
        step_row.addWidget(self.pc_ngon_prev_but, 1)

        self.pc_ngon_pos_label = QLabel("0 / 0")
        self.pc_ngon_pos_label.setAlignment(Qt.AlignCenter)
        self.pc_ngon_pos_label.setFixedWidth(84)
        step_row.addWidget(self.pc_ngon_pos_label)

        self.pc_ngon_next_but = QPushButton(
            lang.Lang(en="Next N-gon >", ja=u"次の多角形 ▶").output()
        )
        self.pc_ngon_next_but.setEnabled(False)
        self.pc_ngon_next_but.clicked.connect(lambda: self.step_ngon_selection(1))
        step_row.addWidget(self.pc_ngon_next_but, 1)
        v_layout.addLayout(step_row)

        # その他カテゴリ別カウント＆ワンクリック選択グリッド（2 列 × 5 行）
        cat_grid = QGridLayout()
        cat_grid.setSpacing(4)

        self._pc_category_defs = [
            ("tris", u"三角形 (3角)", "Triangles (3)", "info"),
            ("quads", u"四角形 (4角)", "Quads (4)", "info"),
            ("concave", u"凹面フェース (Concave)", "Concave Faces", "warn_mid"),
            ("nonplanar", u"非平面フェース (Non-planar)", "Non-planar Faces", "warn_mid"),
            ("lamina", u"ラミナフェース (重なり面)", "Lamina Faces", "warn_high"),
            ("nonmanifold_edges", u"非多様体エッジ", "Non-manifold Edges", "warn_high"),
            ("nonmanifold_verts", u"非多様体頂点", "Non-manifold Verts", "warn_high"),
            ("zero_area_faces", u"面積 0 フェース", "Zero-area Faces", "warn_mid"),
            ("zero_length_edges", u"長さ 0 エッジ", "Zero-length Edges", "warn_mid"),
            ("border_edges", u"境界エッジ (オープンエッジ)", "Border Edges", "info"),
        ]
        self._pc_category_buttons = {}
        for idx, (cat_key, ja_name, en_name, severity) in enumerate(self._pc_category_defs):
            btn = QPushButton(
                lang.Lang(en="{0}: -".format(en_name), ja=u"{0}: -".format(ja_name)).output()
            )
            btn.setMinimumHeight(25)
            btn.setEnabled(False)
            btn.clicked.connect(lambda _=False, k=cat_key: self.select_polygon_counter_category(k))
            self._pc_category_buttons[cat_key] = (btn, ja_name, en_name, severity)
            cat_grid.addWidget(btn, idx // 2, idx % 2)
        v_layout.addLayout(cat_grid)

        # メッシュ別サマリーテーブル
        self.pc_table = QTableWidget(0, 8)
        self.pc_table.setHorizontalHeaderLabels([
            lang.Lang(en="Mesh", ja=u"メッシュ").output(),
            lang.Lang(en="Faces", ja=u"総面数").output(),
            lang.Lang(en="N-gons", ja=u"多角形").output(),
            lang.Lang(en="Tris", ja=u"3角").output(),
            lang.Lang(en="Quads", ja=u"4角").output(),
            lang.Lang(en="Lamina", ja=u"ラミナ").output(),
            lang.Lang(en="NonMani", ja=u"非多様体").output(),
            lang.Lang(en="Border", ja=u"境界").output(),
        ])
        self.pc_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.pc_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.pc_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.pc_table.verticalHeader().setVisible(False)
        self.pc_table.setMinimumHeight(74)
        self.pc_table.setMaximumHeight(135)
        pc_hdr = self.pc_table.horizontalHeader()
        pc_hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        for col_i in range(1, 8):
            pc_hdr.setSectionResizeMode(col_i, QHeaderView.ResizeToContents)
        self.pc_table.cellDoubleClicked.connect(self._on_pc_table_double_clicked)
        v_layout.addWidget(self.pc_table)

        return box

    def _build_symmetry_check_group(self):
        """シンメトリー崩壊チェック（Object 空間 / World 空間）セクションを構築する。"""
        box = QGroupBox(
            lang.Lang(
                en="Symmetry Integrity Check (Object / World Space)",
                ja=u"シンメトリー崩壊チェック（オブジェクト空間 / ワールド空間）",
            ).output()
        )
        v_layout = QVBoxLayout(box)
        v_layout.setSpacing(6)

        # 空間と軸の選択行
        row1 = QHBoxLayout()
        row1.setSpacing(8)
        row1.addWidget(QLabel(lang.Lang(en="Space:", ja=u"判定空間:").output()))

        self.sym_space_group = QButtonGroup(self)
        self.sym_space_world_rb = QRadioButton(
            lang.Lang(en="World Space", ja=u"ワールド空間 (World)").output()
        )
        self.sym_space_obj_rb = QRadioButton(
            lang.Lang(en="Object Space", ja=u"オブジェクト空間 (Object)").output()
        )
        self.sym_space_world_rb.setChecked(True)
        self.sym_space_group.addButton(self.sym_space_world_rb)
        self.sym_space_group.addButton(self.sym_space_obj_rb)
        row1.addWidget(self.sym_space_world_rb)
        row1.addWidget(self.sym_space_obj_rb)

        row1.addStretch(1)
        row1.addWidget(QLabel(lang.Lang(en="Axis:", ja=u"対称軸:").output()))
        self.sym_axis_combo = QComboBox()
        self.sym_axis_combo.addItem(lang.Lang(en="X (YZ Plane)", ja=u"X (YZ 平面)").output(), "X")
        self.sym_axis_combo.addItem(lang.Lang(en="Y (XZ Plane)", ja=u"Y (XZ 平面)").output(), "Y")
        self.sym_axis_combo.addItem(lang.Lang(en="Z (XY Plane)", ja=u"Z (XY 平面)").output(), "Z")
        self.sym_axis_combo.setFixedWidth(110)
        self.sym_axis_combo.currentIndexChanged.connect(self._refresh_sym_fix_direction_items)
        row1.addWidget(self.sym_axis_combo)
        v_layout.addLayout(row1)

        # 許容誤差とトポロジチェック行
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        row2.addWidget(QLabel(lang.Lang(en="Tolerance:", ja=u"許容誤差:").output()))
        self.sym_tol_spin = QDoubleSpinBox()
        self.sym_tol_spin.setRange(0.00001, 10.0)
        self.sym_tol_spin.setDecimals(5)
        self.sym_tol_spin.setSingleStep(0.0005)
        self.sym_tol_spin.setValue(0.00100)
        self.sym_tol_spin.setFixedWidth(92)
        row2.addWidget(self.sym_tol_spin)

        self.sym_topo_chk = QCheckBox(
            lang.Lang(
                en="Check Topology Valence (Connected Edges)",
                ja=u"トポロジ接続数（バレンス）もチェック",
            ).output()
        )
        self.sym_topo_chk.setChecked(True)
        row2.addWidget(self.sym_topo_chk)
        row2.addStretch(1)
        v_layout.addLayout(row2)

        # 実行・問題頂点選択ボタン行
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self.sym_check_but = QPushButton(
            lang.Lang(en="Check Symmetry", ja=u"シンメトリーをチェック").output()
        )
        self.sym_check_but.setMinimumHeight(30)
        qt.change_button_color(self.sym_check_but, textColor=[255, 255, 255], bgColor=[54, 114, 166])
        self.sym_check_but.clicked.connect(lambda _checked=False: self.run_symmetry_check_ui())
        btn_row.addWidget(self.sym_check_but, 2)

        self.sym_select_broken_but = QPushButton(
            lang.Lang(en="Select Broken Verts (0)", ja=u"崩壊頂点を選択 (0)").output()
        )
        self.sym_select_broken_but.setMinimumHeight(30)
        self.sym_select_broken_but.setEnabled(False)
        self.sym_select_broken_but.clicked.connect(lambda: self.select_symmetry_verts("asymmetric"))
        btn_row.addWidget(self.sym_select_broken_but, 1)

        self.sym_select_seam_but = QPushButton(
            lang.Lang(en="Select Seam-Drift (0)", ja=u"中心線ズレ選択 (0)").output()
        )
        self.sym_select_seam_but.setMinimumHeight(30)
        self.sym_select_seam_but.setEnabled(False)
        self.sym_select_seam_but.clicked.connect(lambda: self.select_symmetry_verts("seam_drift"))
        btn_row.addWidget(self.sym_select_seam_but, 1)
        v_layout.addLayout(btn_row)

        # 結果サマリーバナー
        self.sym_summary_label = QLabel(
            lang.Lang(
                en="Select polygon mesh(es) and click 'Check Symmetry' to verify symmetry.",
                ja=u"ポリゴンメッシュを選択して「シンメトリーをチェック」を実行してください。",
            ).output()
        )
        self.sym_summary_label.setWordWrap(True)
        qt.change_button_color(self.sym_summary_label, textColor=[210, 215, 225], bgColor=[46, 48, 54])
        self.sym_summary_label.setMargin(5)
        v_layout.addWidget(self.sym_summary_label)

        # メッシュ別シンメトリー結果テーブル
        self.sym_table = QTableWidget(0, 8)
        self.sym_table.setHorizontalHeaderLabels([
            lang.Lang(en="Mesh", ja=u"メッシュ").output(),
            lang.Lang(en="Result", ja=u"判定").output(),
            lang.Lang(en="Rate", ja=u"対称率").output(),
            lang.Lang(en="Verts", ja=u"総頂点").output(),
            lang.Lang(en="Broken", ja=u"崩壊").output(),
            lang.Lang(en="Seam", ja=u"中心ズレ").output(),
            lang.Lang(en="Topo", ja=u"トポロジ").output(),
            lang.Lang(en="Max Dev", ja=u"最大ズレ").output(),
        ])
        self.sym_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.sym_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.sym_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.sym_table.verticalHeader().setVisible(False)
        self.sym_table.setMinimumHeight(74)
        self.sym_table.setMaximumHeight(135)
        sym_hdr = self.sym_table.horizontalHeader()
        sym_hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        for col_i in range(1, 8):
            sym_hdr.setSectionResizeMode(col_i, QHeaderView.ResizeToContents)
        self.sym_table.cellDoubleClicked.connect(self._on_sym_table_double_clicked)
        v_layout.addWidget(self.sym_table)

        # シンメトリー修正コントロール枠
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setFrameShadow(QFrame.Sunken)
        v_layout.addWidget(sep)

        fix_row1 = QHBoxLayout()
        fix_row1.setSpacing(6)
        fix_row1.addWidget(QLabel(lang.Lang(en="Fix Mode:", ja=u"修正方式:").output()))

        self.sym_fix_mode_combo = QComboBox()
        self.sym_fix_mode_combo.addItem(
            lang.Lang(
                en="Snap Positions (Keep Topology / UV)",
                ja=u"位置スナップ修正（トポロジ・UV 維持）",
            ).output(),
            "snap",
        )
        self.sym_fix_mode_combo.addItem(
            lang.Lang(
                en="Rebuild Half Mirror (Fix Topology)",
                ja=u"片側から反転再構築（トポロジ修正）",
            ).output(),
            "rebuild",
        )
        self.sym_fix_mode_combo.currentIndexChanged.connect(self._refresh_sym_fix_direction_items)
        fix_row1.addWidget(self.sym_fix_mode_combo, 1)

        fix_row1.addWidget(QLabel(lang.Lang(en="Direction:", ja=u"基準方向:").output()))
        self.sym_fix_dir_combo = QComboBox()
        self.sym_fix_dir_combo.currentIndexChanged.connect(self._update_sym_fix_option_states)
        fix_row1.addWidget(self.sym_fix_dir_combo, 1)
        v_layout.addLayout(fix_row1)

        fix_row2 = QHBoxLayout()
        fix_row2.setSpacing(8)
        self.sym_fix_seam_chk = QCheckBox(
            lang.Lang(
                en="Snap Center Seam to 0",
                ja=u"中心線も 0 へスナップ",
            ).output()
        )
        self.sym_fix_seam_chk.setChecked(True)
        fix_row2.addWidget(self.sym_fix_seam_chk)

        self.sym_fix_sel_only_chk = QCheckBox(
            lang.Lang(
                en="Selected Verts Only (Snap)",
                ja=u"選択頂点のみ修正（位置スナップ時）",
            ).output()
        )
        self.sym_fix_sel_only_chk.setChecked(False)
        fix_row2.addWidget(self.sym_fix_sel_only_chk)

        fix_row2.addStretch(1)

        self.sym_fix_exec_but = QPushButton(
            lang.Lang(en="Fix Symmetry", ja=u"シンメトリーを修正").output()
        )
        self.sym_fix_exec_but.setMinimumHeight(30)
        self.sym_fix_exec_but.setMinimumWidth(148)
        qt.change_button_color(self.sym_fix_exec_but, textColor=[255, 255, 255], bgColor=[46, 126, 86])
        self.sym_fix_exec_but.clicked.connect(lambda _checked=False: self.run_symmetry_fix_ui())
        fix_row2.addWidget(self.sym_fix_exec_but)
        v_layout.addLayout(fix_row2)

        self._refresh_sym_fix_direction_items()

        return box

    def _build_mesh_cleanup_group(self):
        """既存のメッシュクリーンアップセクションを構築する。"""
        mesh_box = QGroupBox(
            lang.Lang(
                en="Mesh Cleanup (Fix by Tesselation & Geometry)",
                ja=u"メッシュクリーンアップ（Fix by Tesselation ＆ 不正ジオメトリ）",
            ).output()
        )
        mesh_layout = QVBoxLayout(mesh_box)
        mesh_layout.setSpacing(6)

        mc_cols = QHBoxLayout()
        mc_cols.setSpacing(12)

        # 左列：Fix by Tesselation
        tess_col = QVBoxLayout()
        tess_col.addWidget(
            QLabel(
                lang.Lang(
                    en="<b>Fix by Tesselation</b>",
                    ja=u"<b>テッセレーション修正 (Fix by Tesselation)</b>",
                ).output()
            )
        )
        self.mc_quads_chk = QCheckBox(
            lang.Lang(en="4-sided faces", ja=u"4角形フェース (4-sided faces)").output()
        )
        self.mc_quads_chk.setChecked(False)
        tess_col.addWidget(self.mc_quads_chk)

        self.mc_nsided_chk = QCheckBox(
            lang.Lang(
                en="Faces with more than 4 sides",
                ja=u"5角形以上 (Faces with more than 4 sides)",
            ).output()
        )
        self.mc_nsided_chk.setChecked(True)
        tess_col.addWidget(self.mc_nsided_chk)

        self.mc_concave_chk = QCheckBox(
            lang.Lang(en="Concave faces", ja=u"凹面フェース (Concave faces)").output()
        )
        self.mc_concave_chk.setChecked(True)
        tess_col.addWidget(self.mc_concave_chk)

        self.mc_holed_chk = QCheckBox(
            lang.Lang(en="Faces with holes", ja=u"穴あきフェース (Faces with holes)").output()
        )
        self.mc_holed_chk.setChecked(True)
        tess_col.addWidget(self.mc_holed_chk)

        self.mc_nonplanar_chk = QCheckBox(
            lang.Lang(en="Non-planar faces", ja=u"非平面フェース (Non-planar faces)").output()
        )
        self.mc_nonplanar_chk.setChecked(False)
        tess_col.addWidget(self.mc_nonplanar_chk)
        tess_col.addStretch(1)
        mc_cols.addLayout(tess_col, 1)

        # 右列：Remove Geometry（不正ジオメトリ）
        geo_col = QVBoxLayout()
        geo_col.addWidget(
            QLabel(
                lang.Lang(
                    en="<b>Remove Geometry</b>",
                    ja=u"<b>不正ジオメトリ除去 (Remove Geometry)</b>",
                ).output()
            )
        )
        self.mc_lamina_chk = QCheckBox(
            lang.Lang(en="Lamina faces", ja=u"重なりフェース (Lamina faces)").output()
        )
        self.mc_lamina_chk.setChecked(True)
        geo_col.addWidget(self.mc_lamina_chk)

        self.mc_nonmanifold_chk = QCheckBox(
            lang.Lang(en="Nonmanifold geometry", ja=u"非多様体 (Nonmanifold geometry)").output()
        )
        self.mc_nonmanifold_chk.setChecked(True)
        geo_col.addWidget(self.mc_nonmanifold_chk)

        self.mc_zero_geom_chk = QCheckBox(
            lang.Lang(
                en="Faces with zero geometry area",
                ja=u"面積 0 フェース (Zero geometry area)",
            ).output()
        )
        self.mc_zero_geom_chk.setChecked(False)
        geo_col.addWidget(self.mc_zero_geom_chk)

        self.mc_zero_edge_chk = QCheckBox(
            lang.Lang(
                en="Edges with zero length",
                ja=u"長さ 0 エッジ (Zero length edges)",
            ).output()
        )
        self.mc_zero_edge_chk.setChecked(False)
        geo_col.addWidget(self.mc_zero_edge_chk)
        geo_col.addStretch(1)
        mc_cols.addLayout(geo_col, 1)

        mesh_layout.addLayout(mc_cols)

        mc_btn_row = QHBoxLayout()
        self.mc_detect_but = QPushButton(
            lang.Lang(en="Detect & Select Only", ja=u"問題箇所を検出・選択（非破壊）").output()
        )
        self.mc_detect_but.setMinimumHeight(30)
        self.mc_detect_but.clicked.connect(lambda: self.run_mesh_cleanup_ui(select_only=True))
        mc_btn_row.addWidget(self.mc_detect_but, 1)

        self.mc_fix_but = QPushButton(
            lang.Lang(en="Execute Mesh Cleanup (Fix)", ja=u"Mesh Cleanup を実行（修正）").output()
        )
        self.mc_fix_but.setMinimumHeight(30)
        self.mc_fix_but.clicked.connect(lambda: self.run_mesh_cleanup_ui(select_only=False))
        mc_btn_row.addWidget(self.mc_fix_but, 1)
        mesh_layout.addLayout(mc_btn_row)
        return mesh_box

    def _build_scene_cleanup_group(self):
        """既存のシーンクリーンアップセクションを構築する。"""
        scene_box = QGroupBox(
            lang.Lang(en="Scene Cleanup", ja=u"シーンクリーンアップ（不要ノード・履歴の診断と整理）").output()
        )
        scene_layout = QVBoxLayout(scene_box)
        scene_layout.setSpacing(4)

        self.sc_interm_chk = QCheckBox(
            lang.Lang(
                en="Delete unused intermediate shapes (ShapeOrig)",
                ja=u"未使用の中間シェイプ（ShapeOrig）を削除",
            ).output()
        )
        self.sc_interm_chk.setChecked(True)
        scene_layout.addWidget(self.sc_interm_chk)

        self.sc_bindpose_chk = QCheckBox(
            lang.Lang(
                en="Delete orphaned bindPose (dagPose) nodes",
                ja=u"孤立した bindPose（dagPose）を削除",
            ).output()
        )
        self.sc_bindpose_chk.setChecked(True)
        scene_layout.addWidget(self.sc_bindpose_chk)

        self.sc_unknown_chk = QCheckBox(
            lang.Lang(
                en="Delete unknown / unknownDag nodes",
                ja=u"未知ノード（unknown / unknownDag）を削除",
            ).output()
        )
        self.sc_unknown_chk.setChecked(True)
        scene_layout.addWidget(self.sc_unknown_chk)

        self.sc_empty_grp_chk = QCheckBox(
            lang.Lang(
                en="Delete empty unconnected transform groups",
                ja=u"空の未使用トランスフォームグループを削除",
            ).output()
        )
        self.sc_empty_grp_chk.setChecked(False)
        scene_layout.addWidget(self.sc_empty_grp_chk)

        self.sc_unused_mat_chk = QCheckBox(
            lang.Lang(
                en="Delete unused materials / shading nodes (MLdeleteUnused)",
                ja=u"未使用のマテリアル・シェーディングノードを削除（MLdeleteUnused）",
            ).output()
        )
        self.sc_unused_mat_chk.setChecked(False)
        scene_layout.addWidget(self.sc_unused_mat_chk)

        self.scene_scan_label = QLabel("")
        self.scene_scan_label.setWordWrap(True)
        qt.change_button_color(self.scene_scan_label, textColor=[210, 215, 225], bgColor=[46, 48, 54])
        self.scene_scan_label.setMargin(5)
        scene_layout.addWidget(self.scene_scan_label)

        sc_btn_row = QHBoxLayout()
        self.sc_scan_but = QPushButton(
            lang.Lang(en="Scan Scene (Check Counts)", ja=u"シーン内を診断（件数確認）").output()
        )
        self.sc_scan_but.setMinimumHeight(30)
        self.sc_scan_but.clicked.connect(self.run_scene_scan_ui)
        sc_btn_row.addWidget(self.sc_scan_but, 1)

        self.sc_exec_but = QPushButton(
            lang.Lang(en="Execute Scene Cleanup", ja=u"Scene Cleanup を実行").output()
        )
        self.sc_exec_but.setMinimumHeight(30)
        self.sc_exec_but.clicked.connect(self.run_scene_cleanup_ui)
        sc_btn_row.addWidget(self.sc_exec_but, 1)
        scene_layout.addLayout(sc_btn_row)
        return scene_box

    def _style_counter_button(self, button, count, severity):
        """件数と重要度に応じてポリゴンカウンターボタンの配色と有効状態を更新する。"""
        button.setEnabled(count > 0)
        if count <= 0:
            if severity in ("warn_high", "warn_mid"):
                qt.change_button_color(button, textColor=[150, 220, 160], bgColor=[42, 54, 46])
            else:
                qt.change_button_color(button, textColor=[175, 180, 190], bgColor=[54, 56, 62])
            return

        if severity == "warn_high":
            qt.change_button_color(button, textColor=[255, 240, 235], bgColor=[168, 62, 52])
        elif severity == "warn_mid":
            qt.change_button_color(button, textColor=[255, 245, 225], bgColor=[158, 108, 42])
        else:
            qt.change_button_color(button, textColor=[230, 240, 255], bgColor=[64, 82, 104])

    def _select_components_in_viewport(self, components, focus=False):
        """存在するコンポーネント一覧をビューポートで選択し、必要に応じてカメラフォーカスする。"""
        if not components:
            return 0
        existing = cmds.ls(components) or []
        if not existing:
            return 0
        cmds.select(existing, replace=True)
        if focus:
            try:
                if not cmds.about(batch=True):
                    cmds.viewFit()
            except Exception:
                pass
        return len(existing)

    def run_polygon_counter_scan_ui(self):
        """選択メッシュ（グループ配下含む）のポリゴン構成と多角形・不正ジオメトリをスキャンする。"""
        meshes = mesh_check_helper.collect_polygon_meshes_from_selection()
        if not meshes:
            self._set_status(
                lang.Lang(
                    en="Select one or more polygon meshes (or a group containing meshes).",
                    ja=u"対象のポリゴンメッシュ（またはメッシュを含むグループ）を選択してください。",
                ).output(),
                error=True,
            )
            return

        nonplanar_tol = float(self.pc_nonplanar_spin.value())
        report = mesh_check_helper.inspect_mesh_polygons(meshes, nonplanar_tol=nonplanar_tol)
        self._poly_scan_report = report
        self._ngon_cursor = -1

        totals = report["totals"]
        self.pc_btn_ngons.setText(
            lang.Lang(
                en="N-gons (5+ sides): {0}",
                ja=u"多角形 (5角形以上): {0}",
            ).output().format(totals["ngons"])
        )
        self._style_counter_button(self.pc_btn_ngons, totals["ngons"], "warn_high")

        self.pc_btn_ngon5.setText(
            lang.Lang(en="5-gon: {0}", ja=u"5角: {0}").output().format(totals["ngon_5"])
        )
        self._style_counter_button(self.pc_btn_ngon5, totals["ngon_5"], "warn_high")

        self.pc_btn_ngon6.setText(
            lang.Lang(en="6-gon: {0}", ja=u"6角: {0}").output().format(totals["ngon_6"])
        )
        self._style_counter_button(self.pc_btn_ngon6, totals["ngon_6"], "warn_high")

        self.pc_btn_ngon7p.setText(
            lang.Lang(en="7+ gon: {0}", ja=u"7角以上: {0}").output().format(totals["ngon_7plus"])
        )
        self._style_counter_button(self.pc_btn_ngon7p, totals["ngon_7plus"], "warn_high")

        for cat_key, (btn, ja_name, en_name, severity) in self._pc_category_buttons.items():
            cnt = totals[cat_key]
            btn.setText(
                lang.Lang(
                    en="{0}: {1}",
                    ja=u"{0}: {1}",
                ).output().format(en_name if lang.Lang(en="e", ja="j").output() == "e" else ja_name, cnt)
            )
            self._style_counter_button(btn, cnt, severity)

        ngon_count = totals["ngons"]
        self.pc_ngon_prev_but.setEnabled(ngon_count > 0)
        self.pc_ngon_next_but.setEnabled(ngon_count > 0)
        self.pc_ngon_pos_label.setText("0 / {0}".format(ngon_count))

        # メッシュ別サマリーテーブル更新
        mesh_entries = report["meshes"]
        self.pc_table.setRowCount(len(mesh_entries))
        for row_idx, entry in enumerate(mesh_entries):
            c = entry["counts"]
            vals = [
                entry["short_name"],
                str(c["total_faces"]),
                str(c["ngons"]),
                str(c["tris"]),
                str(c["quads"]),
                str(c["lamina"]),
                str(c["nonmanifold_total"]),
                str(c["border_edges"]),
            ]
            for col_idx, val_text in enumerate(vals):
                item = QTableWidgetItem(val_text)
                if col_idx == 0:
                    item.setData(Qt.UserRole, entry["mesh"])
                else:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col_idx in (2, 5, 6) and int(val_text) > 0:
                    item.setForeground(QColor(255, 130, 110))
                self.pc_table.setItem(row_idx, col_idx, item)

        critical_issues = (
            totals["ngons"]
            + totals["lamina"]
            + totals["nonmanifold_total"]
            + totals["zero_area_faces"]
            + totals["zero_length_edges"]
        )
        summary_text = lang.Lang(
            en="Scanned {0} mesh(es) | Faces: {1} | N-gons: {2} (5:{3} / 6:{4} / 7+:{5}) | Lamina: {6} | NonMani: {7}",
            ja=u"スキャン完了: {0} メッシュ ｜ 総面数: {1} ｜ 多角形: {2}（5角:{3} / 6角:{4} / 7+:{5}）｜ ラミナ: {6} ｜ 非多様体: {7}",
        ).output().format(
            totals["mesh_count"],
            totals["total_faces"],
            totals["ngons"],
            totals["ngon_5"],
            totals["ngon_6"],
            totals["ngon_7plus"],
            totals["lamina"],
            totals["nonmanifold_total"],
        )
        self.pc_summary_label.setText(summary_text)
        if critical_issues > 0:
            qt.change_button_color(self.pc_summary_label, textColor=[255, 195, 150], bgColor=[62, 44, 40])
        else:
            qt.change_button_color(self.pc_summary_label, textColor=[155, 235, 165], bgColor=[40, 52, 44])
        self._set_status(summary_text, error=(critical_issues > 0))

    def select_polygon_counter_category(self, category_key):
        """スキャン結果から指定カテゴリのコンポーネントをビューポートで一括選択する。"""
        if not self._poly_scan_report:
            return
        comps = self._poly_scan_report["components"].get(category_key, [])
        if not comps:
            self._set_status(
                lang.Lang(
                    en="No components found for category: {0}",
                    ja=u"該当するコンポーネントはありません（{0}）。",
                ).output().format(category_key),
                error=False,
            )
            return

        selected_cnt = self._select_components_in_viewport(
            comps, focus=self.pc_focus_chk.isChecked()
        )
        if selected_cnt <= 0:
            self._set_status(
                lang.Lang(
                    en="Target components no longer exist. Please scan again.",
                    ja=u"対象コンポーネントがシーン内に見つかりません。再スキャンしてください。",
                ).output(),
                error=True,
            )
            return

        if category_key == "ngons":
            self._ngon_cursor = -1
            self.pc_ngon_pos_label.setText("ALL / {0}".format(len(comps)))

        self._set_status(
            lang.Lang(
                en="Selected {0} component(s) [{1}].",
                ja=u"{0} 件のコンポーネントを選択しました（{1}）。",
            ).output().format(selected_cnt, category_key),
            error=False,
        )

    def step_ngon_selection(self, delta):
        """検出された多角形（N-gon）を 1 面ずつ前後へ巡回選択する。"""
        if not self._poly_scan_report:
            return
        ngons = self._poly_scan_report["components"].get("ngons", [])
        total = len(ngons)
        if total <= 0:
            return

        if self._ngon_cursor < 0:
            self._ngon_cursor = 0 if delta >= 0 else (total - 1)
        else:
            self._ngon_cursor = (self._ngon_cursor + int(delta)) % total

        target_face = ngons[self._ngon_cursor]
        selected_cnt = self._select_components_in_viewport(
            [target_face], focus=self.pc_focus_chk.isChecked()
        )
        self.pc_ngon_pos_label.setText("{0} / {1}".format(self._ngon_cursor + 1, total))
        if selected_cnt <= 0:
            self._set_status(
                lang.Lang(
                    en="Face no longer exists: {0}. Please scan again.",
                    ja=u"該当フェースが見つかりません（{0}）。再スキャンしてください。",
                ).output().format(target_face),
                error=True,
            )
            return

        self._set_status(
            lang.Lang(
                en="N-gon [{0}/{1}]: {2}",
                ja=u"多角形 [{0}/{1}] を選択: {2}",
            ).output().format(self._ngon_cursor + 1, total, target_face.rsplit("|", 1)[-1]),
            error=False,
        )

    def _on_pc_table_double_clicked(self, row, _col):
        """ポリゴンカウンターテーブルの行をダブルクリックしたとき該当メッシュを選択する。"""
        item = self.pc_table.item(row, 0)
        if item is None:
            return
        mesh_path = item.data(Qt.UserRole)
        if mesh_path and cmds.objExists(mesh_path):
            cmds.select(mesh_path, replace=True)
            self._set_status(
                lang.Lang(
                    en="Selected mesh: {0}",
                    ja=u"メッシュを選択しました: {0}",
                ).output().format(mesh_path.rsplit("|", 1)[-1]),
                error=False,
            )

    def run_symmetry_fix_ui(self, confirm_skinned=True):
        """設定された空間・軸・修正方式に基づきシンメトリーを修正し、自動で再チェックを実行する。"""
        mode = self.sym_fix_mode_combo.currentData() or "snap"
        direction = self.sym_fix_dir_combo.currentData() or "pos_to_neg"
        space = "object" if self.sym_space_obj_rb.isChecked() else "world"
        axis = self.sym_axis_combo.currentData() or "X"
        tolerance = float(self.sym_tol_spin.value())
        snap_seam = True if (mode == "rebuild" or direction == "seam_only") else bool(self.sym_fix_seam_chk.isChecked())
        use_sel_only = (mode == "snap") and bool(self.sym_fix_sel_only_chk.isChecked())

        selected_verts_map = None
        if use_sel_only:
            selected_verts_map = mesh_check_helper.collect_selected_vertices_by_mesh()
            if not selected_verts_map:
                self._set_status(
                    lang.Lang(
                        en="Select target vertices in viewport, or uncheck 'Selected Verts Only'.",
                        ja=u"修正対象の頂点をビューポートで選択するか、「選択頂点のみ修正」のチェックを外してください。",
                    ).output(),
                    error=True,
                )
                return
            meshes = [m for m in selected_verts_map.keys() if cmds.objExists(m)]
        else:
            meshes = mesh_check_helper.collect_polygon_meshes_from_selection()
            if not meshes and self._sym_check_report:
                meshes = [
                    entry["mesh"]
                    for entry in (self._sym_check_report.get("meshes") or [])
                    if entry.get("mesh") and cmds.objExists(entry["mesh"])
                ]

        if not meshes:
            self._set_status(
                lang.Lang(
                    en="Select one or more polygon meshes (or run Check Symmetry first).",
                    ja=u"対象のポリゴンメッシュを選択するか、先に「シンメトリーをチェック」を実行してください。",
                ).output(),
                error=True,
            )
            return

        if confirm_skinned:
            skinned = [m for m in meshes if _get_skin_cluster(m)]
            if skinned:
                if mode == "rebuild":
                    warn_msg = lang.Lang(
                        en="{0} target mesh(es) have a skinCluster.\n'Rebuild Half Mirror' changes vertex count and topology, which can break skin weights.\nIt is strongly recommended to unbind via Tab 1 (Step 1) first.\n\nContinue anyway?",
                        ja=u"対象メッシュのうち {0} 件はスキニング済みです。\n「片側から反転再構築」は頂点数やトポロジを変更するため、バインドしたまま実行するとウェイトが崩れます。\n先に「モデル / ボーン修正」タブのステップ 1 で記録・解除することを推奨します。\n\nこのまま修正を実行しますか？",
                    ).output().format(len(skinned))
                else:
                    warn_msg = lang.Lang(
                        en="{0} target mesh(es) have a skinCluster.\nModifying vertex positions while bound may cause deformation offset.\nIt is recommended to unbind via Tab 1 (Step 1) first.\n\nContinue anyway?",
                        ja=u"対象メッシュのうち {0} 件はスキニング済みです。\nバインドしたまま頂点位置を移動すると変形基準とズレが生じる場合があります。\n先に「モデル / ボーン修正」タブのステップ 1 で記録・解除することを推奨します。\n\nこのまま修正を実行しますか？",
                    ).output().format(len(skinned))
                ans = QMessageBox.warning(
                    self,
                    "SIWeightEditor Improve",
                    warn_msg,
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if ans != QMessageBox.Yes:
                    return

        cmds.undoInfo(openChunk=True, chunkName="SIWE_FixMeshSymmetry")
        try:
            fix_res = mesh_check_helper.fix_mesh_symmetry(
                meshes,
                space=space,
                axis=axis,
                tolerance=tolerance,
                mode=mode,
                direction=direction,
                snap_seam=snap_seam,
                selected_verts_map=selected_verts_map,
            )
            if not use_sel_only:
                existing_meshes = [m for m in meshes if cmds.objExists(m)]
                if existing_meshes:
                    cmds.select(existing_meshes, replace=True)
        except Exception as exc:
            self._set_status(
                lang.Lang(
                    en="Symmetry Fix error: {0}",
                    ja=u"シンメトリー修正エラー: {0}",
                ).output().format(exc),
                error=True,
            )
            raise
        finally:
            cmds.undoInfo(closeChunk=True)

        # 修正直後の状態を即座に再チェックしてテーブル・サマリーバナーへ反映する
        self.run_symmetry_check_ui(target_meshes=meshes)
        post_report = self._sym_check_report or {}
        post_rate = float(post_report.get("symmetry_rate", 0.0))
        post_ok = bool(post_report.get("is_symmetric", False))
        skipped = fix_res.get("skipped") or []

        if skipped and len(skipped) == len(meshes):
            skip_desc = ", ".join("{0}({1})".format(n, r) for n, r in skipped)
            self._set_status(
                lang.Lang(
                    en="Symmetry Fix skipped: {0}",
                    ja=u"シンメトリー修正をスキップしました（基準側のフェースが見つかりません）: {0}",
                ).output().format(skip_desc),
                error=True,
            )
            return

        if mode == "rebuild":
            msg = lang.Lang(
                en="Symmetry Rebuilt ({0} mesh(es)) -> Re-check Rate: {1:.1f}%",
                ja=u"片側からの反転再構築が完了しました（{0} メッシュ）→ 再チェック対称率: {1:.1f}%",
            ).output().format(len(meshes) - len(skipped), post_rate)
        else:
            msg = lang.Lang(
                en="Symmetry Snapped (Moved: {0} verts / Seam: {1}) -> Re-check Rate: {2:.1f}%",
                ja=u"シンメトリー位置スナップ完了（移動: {0} 頂点 / 中心補正: {1}）→ 再チェック対称率: {2:.1f}%",
            ).output().format(
                fix_res["total_moved_verts"],
                fix_res["total_snapped_seam"],
                post_rate,
            )
        self._set_status(msg, error=(not post_ok))

    def _refresh_sym_fix_direction_items(self, *_args):
        """修正方式と選択中の対称軸（X/Y/Z）に合わせて基準方向コンボボックスの項目を更新する。"""
        if not hasattr(self, "sym_fix_dir_combo") or not hasattr(self, "sym_fix_mode_combo"):
            return
        prev_dir = self.sym_fix_dir_combo.currentData() or "pos_to_neg"
        axis = (self.sym_axis_combo.currentData() or "X") if hasattr(self, "sym_axis_combo") else "X"
        mode = self.sym_fix_mode_combo.currentData() or "snap"

        self.sym_fix_dir_combo.blockSignals(True)
        try:
            self.sym_fix_dir_combo.clear()
            if mode == "rebuild":
                items = [
                    (
                        "pos_to_neg",
                        lang.Lang(
                            en="Keep +{0} -> Rebuild -{0}",
                            ja=u"+{0} 側を残して -{0} 側を再構築",
                        ).output().format(axis),
                    ),
                    (
                        "neg_to_pos",
                        lang.Lang(
                            en="Keep -{0} -> Rebuild +{0}",
                            ja=u"-{0} 側を残して +{0} 側を再構築",
                        ).output().format(axis),
                    ),
                ]
            else:
                items = [
                    (
                        "pos_to_neg",
                        lang.Lang(
                            en="+{0} Side -> -{0} Side",
                            ja=u"+{0} 側 → -{0} 側",
                        ).output().format(axis),
                    ),
                    (
                        "neg_to_pos",
                        lang.Lang(
                            en="-{0} Side -> +{0} Side",
                            ja=u"-{0} 側 → +{0} 側",
                        ).output().format(axis),
                    ),
                    (
                        "average",
                        lang.Lang(
                            en="Average (Midpoint)",
                            ja=u"平均（中間へ揃える）",
                        ).output(),
                    ),
                    (
                        "seam_only",
                        lang.Lang(
                            en="Center Seam Only (0.0)",
                            ja=u"中心線のみ 0 へ揃える",
                        ).output(),
                    ),
                ]

            restore_idx = 0
            for idx, (data_key, label_text) in enumerate(items):
                self.sym_fix_dir_combo.addItem(label_text, data_key)
                if data_key == prev_dir:
                    restore_idx = idx
            self.sym_fix_dir_combo.setCurrentIndex(restore_idx)
        finally:
            self.sym_fix_dir_combo.blockSignals(False)

        self._update_sym_fix_option_states()

    def _update_sym_fix_option_states(self, *_args):
        """選択されている修正方式・基準方向に応じて補助チェックボックスの有効状態を制御する。"""
        if not hasattr(self, "sym_fix_mode_combo"):
            return
        mode = self.sym_fix_mode_combo.currentData() or "snap"
        direction = self.sym_fix_dir_combo.currentData() or "pos_to_neg"
        is_snap = (mode == "snap")
        if hasattr(self, "sym_fix_sel_only_chk"):
            self.sym_fix_sel_only_chk.setEnabled(is_snap)
        if hasattr(self, "sym_fix_seam_chk"):
            self.sym_fix_seam_chk.setEnabled(is_snap and (direction != "seam_only"))

    def run_symmetry_check_ui(self, target_meshes=None):
        """選択メッシュのシンメトリー崩壊チェック（Object 空間 / World 空間）を実行する。"""
        if isinstance(target_meshes, bool):
            target_meshes = None
        meshes = (
            [m for m in target_meshes if cmds.objExists(m)]
            if target_meshes is not None
            else mesh_check_helper.collect_polygon_meshes_from_selection()
        )
        if not meshes:
            self._set_status(
                lang.Lang(
                    en="Select one or more polygon meshes (or a group containing meshes).",
                    ja=u"対象のポリゴンメッシュ（またはメッシュを含むグループ）を選択してください。",
                ).output(),
                error=True,
            )
            return

        space = "object" if self.sym_space_obj_rb.isChecked() else "world"
        axis = self.sym_axis_combo.currentData() or "X"
        tolerance = float(self.sym_tol_spin.value())
        check_topology = bool(self.sym_topo_chk.isChecked())

        report = mesh_check_helper.check_mesh_symmetry(
            meshes,
            space=space,
            axis=axis,
            tolerance=tolerance,
            check_topology=check_topology,
        )
        self._sym_check_report = report

        asym_cnt = report["asymmetric_count"]
        seam_cnt = report["seam_drift_count"]
        self.sym_select_broken_but.setText(
            lang.Lang(
                en="Select Broken Verts ({0})",
                ja=u"崩壊頂点を選択 ({0})",
            ).output().format(asym_cnt)
        )
        self._style_counter_button(self.sym_select_broken_but, asym_cnt, "warn_high")

        self.sym_select_seam_but.setText(
            lang.Lang(
                en="Select Seam-Drift ({0})",
                ja=u"中心線ズレ選択 ({0})",
            ).output().format(seam_cnt)
        )
        self._style_counter_button(self.sym_select_seam_but, seam_cnt, "warn_mid")

        # メッシュ別結果テーブル更新
        mesh_entries = report["meshes"]
        self.sym_table.setRowCount(len(mesh_entries))
        for row_idx, entry in enumerate(mesh_entries):
            status_str = "OK" if entry["is_symmetric"] else u"NG (崩壊)"
            vals = [
                entry["short_name"],
                status_str,
                "{0:.1f}%".format(entry["symmetry_rate"]),
                str(entry["total_verts"]),
                str(entry["asymmetric_count"]),
                str(entry["seam_drift_count"]),
                str(entry["topo_mismatch_count"]),
                "{0:.5f}".format(entry["max_deviation"]),
            ]
            for col_idx, val_text in enumerate(vals):
                item = QTableWidgetItem(val_text)
                if col_idx == 0:
                    item.setData(Qt.UserRole, entry["mesh"])
                    item.setData(Qt.UserRole + 1, entry["asymmetric_verts"])
                else:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col_idx == 1:
                    item.setTextAlignment(Qt.AlignCenter)
                    item.setForeground(
                        QColor(145, 235, 160) if entry["is_symmetric"] else QColor(255, 125, 105)
                    )
                elif col_idx in (4, 5, 6) and int(val_text) > 0:
                    item.setForeground(QColor(255, 140, 110))
                self.sym_table.setItem(row_idx, col_idx, item)

        space_ja = u"オブジェクト空間" if space == "object" else u"ワールド空間"
        if report["is_symmetric"]:
            banner = lang.Lang(
                en="[OK] Symmetry Intact ({0} / {1}-axis / Tol={2:.5f}) | Rate: {3:.1f}% | Verts: {4} (Pairs: {5}, Center: {6}) | Max Dev: {7:.5f}",
                ja=u"【OK】シンメトリー正常（{0} / {1}軸 / 許容誤差={2:.5f}）｜ 対称率: {3:.1f}% ｜ 頂点: {4}（ペア: {5}組, 中心: {6}）｜ 最大ズレ: {7:.5f}",
            ).output().format(
                space.upper() if lang.Lang(en="e", ja="j").output() == "e" else space_ja,
                axis,
                tolerance,
                report["symmetry_rate"],
                report["total_verts"],
                report["pair_count"],
                report["center_count"],
                report["max_deviation"],
            )
            qt.change_button_color(self.sym_summary_label, textColor=[155, 235, 165], bgColor=[40, 54, 44])
            self.sym_summary_label.setText(banner)
            self._set_status(banner, error=False)
        else:
            banner = lang.Lang(
                en="[NG] Symmetry Broken ({0} / {1}-axis / Tol={2:.5f}) | Rate: {3:.1f}% | Broken: {4} (Seam-Drift: {5}, Topo: {6}) | Max Dev: {7:.5f}",
                ja=u"【NG】シンメトリー崩壊あり（{0} / {1}軸 / 許容誤差={2:.5f}）｜ 対称率: {3:.1f}% ｜ 崩壊頂点: {4}（中心ズレ: {5}, トポロジ不一致: {6}）｜ 最大ズレ: {7:.5f}",
            ).output().format(
                space.upper() if lang.Lang(en="e", ja="j").output() == "e" else space_ja,
                axis,
                tolerance,
                report["symmetry_rate"],
                asym_cnt,
                seam_cnt,
                report["topo_mismatch_count"],
                report["max_deviation"],
            )
            detail_lines = [banner]
            if report["space_hints"]:
                hint_block = "\n".join(report["space_hints"])
                banner_with_hint = banner + "\n" + hint_block
                detail_lines.append(hint_block)
            else:
                banner_with_hint = banner
            qt.change_button_color(self.sym_summary_label, textColor=[255, 185, 145], bgColor=[68, 42, 38])
            self.sym_summary_label.setText(banner_with_hint)
            self._set_status(banner, error=True, detail="\n".join(detail_lines))

    def select_symmetry_verts(self, mode="asymmetric"):
        """シンメトリーチェックで検出された崩壊頂点または中心線ズレ頂点をビューポートで選択する。"""
        if not self._sym_check_report:
            return
        key = "seam_drift_verts" if mode == "seam_drift" else "asymmetric_verts"
        verts = self._sym_check_report.get(key, [])
        if not verts:
            self._set_status(
                lang.Lang(
                    en="No matching symmetry issue vertices to select.",
                    ja=u"選択対象の頂点はありません。",
                ).output(),
                error=False,
            )
            return

        selected_cnt = self._select_components_in_viewport(
            verts, focus=self.pc_focus_chk.isChecked()
        )
        if selected_cnt <= 0:
            self._set_status(
                lang.Lang(
                    en="Detected vertices no longer exist. Please check symmetry again.",
                    ja=u"検出時の頂点が見つかりません。再度チェックしてください。",
                ).output(),
                error=True,
            )
            return

        label_ja = u"中心線ズレ頂点" if mode == "seam_drift" else u"シンメトリー崩壊頂点"
        label_en = "seam-drift vertices" if mode == "seam_drift" else "asymmetric vertices"
        self._set_status(
            lang.Lang(
                en="Selected {0} {1} in viewport.",
                ja=u"{0} 件の{1}をビューポートで選択しました。",
            ).output().format(
                selected_cnt,
                label_en if lang.Lang(en="e", ja="j").output() == "e" else label_ja,
            ),
            error=False,
        )

    def _on_sym_table_double_clicked(self, row, _col):
        """シンメトリーテーブルの行をダブルクリックしたとき該当メッシュの崩壊頂点（なければメッシュ本体）を選択する。"""
        item = self.sym_table.item(row, 0)
        if item is None:
            return
        mesh_path = item.data(Qt.UserRole)
        asym_verts = item.data(Qt.UserRole + 1) or []
        if asym_verts:
            cnt = self._select_components_in_viewport(
                asym_verts, focus=self.pc_focus_chk.isChecked()
            )
            if cnt > 0:
                self._set_status(
                    lang.Lang(
                        en="Selected {0} broken vertices on {1}.",
                        ja=u"{1} の崩壊頂点 {0} 件を選択しました。",
                    ).output().format(cnt, mesh_path.rsplit("|", 1)[-1]),
                    error=False,
                )
                return
        if mesh_path and cmds.objExists(mesh_path):
            cmds.select(mesh_path, replace=True)
            self._set_status(
                lang.Lang(
                    en="Selected mesh: {0}",
                    ja=u"メッシュを選択しました: {0}",
                ).output().format(mesh_path.rsplit("|", 1)[-1]),
                error=False,
            )

    def run_symmetry_fix_ui(self, confirm_skinned=True):
        """設定された空間・軸・修正方式に基づきシンメトリーを修正し、自動で再チェックを実行する。"""
        mode = self.sym_fix_mode_combo.currentData() or "snap"
        direction = self.sym_fix_dir_combo.currentData() or "pos_to_neg"
        space = "object" if self.sym_space_obj_rb.isChecked() else "world"
        axis = self.sym_axis_combo.currentData() or "X"
        tolerance = float(self.sym_tol_spin.value())
        snap_seam = True if (mode == "rebuild" or direction == "seam_only") else bool(self.sym_fix_seam_chk.isChecked())
        use_sel_only = (mode == "snap") and bool(self.sym_fix_sel_only_chk.isChecked())

        selected_verts_map = None
        if use_sel_only:
            selected_verts_map = mesh_check_helper.collect_selected_vertices_by_mesh()
            if not selected_verts_map:
                self._set_status(
                    lang.Lang(
                        en="Select target vertices in viewport, or uncheck 'Selected Verts Only'.",
                        ja=u"修正対象の頂点をビューポートで選択するか、「選択頂点のみ修正」のチェックを外してください。",
                    ).output(),
                    error=True,
                )
                return
            meshes = [m for m in selected_verts_map.keys() if cmds.objExists(m)]
        else:
            meshes = mesh_check_helper.collect_polygon_meshes_from_selection()
            if not meshes and self._sym_check_report:
                meshes = [
                    entry["mesh"]
                    for entry in (self._sym_check_report.get("meshes") or [])
                    if entry.get("mesh") and cmds.objExists(entry["mesh"])
                ]

        if not meshes:
            self._set_status(
                lang.Lang(
                    en="Select one or more polygon meshes (or run Check Symmetry first).",
                    ja=u"対象のポリゴンメッシュを選択するか、先に「シンメトリーをチェック」を実行してください。",
                ).output(),
                error=True,
            )
            return

        if confirm_skinned:
            skinned = [m for m in meshes if _get_skin_cluster(m)]
            if skinned:
                if mode == "rebuild":
                    warn_msg = lang.Lang(
                        en="{0} target mesh(es) have a skinCluster.\n'Rebuild Half Mirror' changes vertex count and topology, which can break skin weights.\nIt is strongly recommended to unbind via Tab 1 (Step 1) first.\n\nContinue anyway?",
                        ja=u"対象メッシュのうち {0} 件はスキニング済みです。\n「片側から反転再構築」は頂点数やトポロジを変更するため、バインドしたまま実行するとウェイトが崩れます。\n先に「モデル / ボーン修正」タブのステップ 1 で記録・解除することを推奨します。\n\nこのまま修正を実行しますか？",
                    ).output().format(len(skinned))
                else:
                    warn_msg = lang.Lang(
                        en="{0} target mesh(es) have a skinCluster.\nModifying vertex positions while bound may cause deformation offset.\nIt is recommended to unbind via Tab 1 (Step 1) first.\n\nContinue anyway?",
                        ja=u"対象メッシュのうち {0} 件はスキニング済みです。\nバインドしたまま頂点位置を移動すると変形基準とズレが生じる場合があります。\n先に「モデル / ボーン修正」タブのステップ 1 で記録・解除することを推奨します。\n\nこのまま修正を実行しますか？",
                    ).output().format(len(skinned))
                ans = QMessageBox.warning(
                    self,
                    "SIWeightEditor Improve",
                    warn_msg,
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if ans != QMessageBox.Yes:
                    return

        cmds.undoInfo(openChunk=True, chunkName="SIWE_FixMeshSymmetry")
        try:
            fix_res = mesh_check_helper.fix_mesh_symmetry(
                meshes,
                space=space,
                axis=axis,
                tolerance=tolerance,
                mode=mode,
                direction=direction,
                snap_seam=snap_seam,
                selected_verts_map=selected_verts_map,
            )
            if not use_sel_only:
                existing_meshes = [m for m in meshes if cmds.objExists(m)]
                if existing_meshes:
                    cmds.select(existing_meshes, replace=True)
        except Exception as exc:
            self._set_status(
                lang.Lang(
                    en="Symmetry Fix error: {0}",
                    ja=u"シンメトリー修正エラー: {0}",
                ).output().format(exc),
                error=True,
            )
            raise
        finally:
            cmds.undoInfo(closeChunk=True)

        # 修正直後の状態を即座に再チェックしてテーブル・サマリーバナーへ反映する
        self.run_symmetry_check_ui(target_meshes=meshes)
        post_report = self._sym_check_report or {}
        post_rate = float(post_report.get("symmetry_rate", 0.0))
        post_ok = bool(post_report.get("is_symmetric", False))
        skipped = fix_res.get("skipped") or []

        if skipped and len(skipped) == len(meshes):
            skip_desc = ", ".join("{0}({1})".format(n, r) for n, r in skipped)
            self._set_status(
                lang.Lang(
                    en="Symmetry Fix skipped: {0}",
                    ja=u"シンメトリー修正をスキップしました（基準側のフェースが見つかりません）: {0}",
                ).output().format(skip_desc),
                error=True,
            )
            return

        if mode == "rebuild":
            msg = lang.Lang(
                en="Symmetry Rebuilt ({0} mesh(es)) -> Re-check Rate: {1:.1f}%",
                ja=u"片側からの反転再構築が完了しました（{0} メッシュ）→ 再チェック対称率: {1:.1f}%",
            ).output().format(len(meshes) - len(skipped), post_rate)
        else:
            msg = lang.Lang(
                en="Symmetry Snapped (Moved: {0} verts / Seam: {1}) -> Re-check Rate: {2:.1f}%",
                ja=u"シンメトリー位置スナップ完了（移動: {0} 頂点 / 中心補正: {1}）→ 再チェック対称率: {2:.1f}%",
            ).output().format(
                fix_res["total_moved_verts"],
                fix_res["total_snapped_seam"],
                post_rate,
            )
        self._set_status(msg, error=(not post_ok))

    def run_mesh_cleanup_ui(self, select_only=True):
        """選択ポリゴンメッシュに対して Mesh Cleanup（検出選択または自動修正）を実行する。"""
        meshes = self._get_selected_polygon_transforms()
        if not meshes:
            self._set_status(
                lang.Lang(en="Select one or more polygon meshes first.", ja=u"対象のポリゴンメッシュを選択してください。").output(),
                error=True,
            )
            return

        any_checked = any([
            self.mc_quads_chk.isChecked(),
            self.mc_nsided_chk.isChecked(),
            self.mc_concave_chk.isChecked(),
            self.mc_holed_chk.isChecked(),
            self.mc_nonplanar_chk.isChecked(),
            self.mc_lamina_chk.isChecked(),
            self.mc_nonmanifold_chk.isChecked(),
            self.mc_zero_geom_chk.isChecked(),
            self.mc_zero_edge_chk.isChecked(),
        ])
        if not any_checked:
            self._set_status(
                lang.Lang(en="Check at least one Mesh Cleanup option.", ja=u"メッシュクリーンアップの項目を 1 つ以上チェックしてください。").output(),
                error=True,
            )
            return

        if not select_only:
            skinned = [m for m in meshes if _get_skin_cluster(m)]
            if skinned:
                ans = QMessageBox.warning(
                    self,
                    "SIWeightEditor Improve",
                    lang.Lang(
                        en="{0} selected mesh(es) have a skinCluster.\nRunning Mesh Cleanup while bound can change topology and deform weights.\nIt is recommended to unbind via Tab 1 (Step 1) first.\n\nContinue anyway?",
                        ja=u"選択メッシュのうち {0} 件はスキニング済みです。\nバインドしたまま Mesh Cleanup を実行するとトポロジ変化でウェイトが乱れる場合があります。\n先に「モデル / ボーン修正」タブのステップ 1 で記録・解除することを推奨します。\n\nこのまま修正を実行しますか？",
                    ).output().format(len(skinned)),
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if ans != QMessageBox.Yes:
                    return

        cmds.undoInfo(openChunk=True)
        try:
            res = rig_cleanup_helper.run_mesh_cleanup(
                meshes,
                select_only=select_only,
                quads=self.mc_quads_chk.isChecked(),
                nsided=self.mc_nsided_chk.isChecked(),
                concave=self.mc_concave_chk.isChecked(),
                holed=self.mc_holed_chk.isChecked(),
                nonplanar=self.mc_nonplanar_chk.isChecked(),
                zero_geom=self.mc_zero_geom_chk.isChecked(),
                zero_edge=self.mc_zero_edge_chk.isChecked(),
                nonmanifold=self.mc_nonmanifold_chk.isChecked(),
                lamina=self.mc_lamina_chk.isChecked(),
                keep_history=False,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Mesh Cleanup error: {0}", ja=u"Mesh Cleanup エラー: {0}").output().format(exc),
                error=True,
            )
            raise
        finally:
            cmds.undoInfo(closeChunk=True)

        if select_only:
            cnt = res["matched_count"]
            if cnt == 0:
                self._set_status(
                    lang.Lang(
                        en="Mesh check passed: No matching geometry issues found.",
                        ja=u"メッシュ検出完了: 該当する不正フェース・ジオメトリはありませんでした。",
                    ).output(),
                    error=False,
                )
            else:
                self._set_status(
                    lang.Lang(
                        en="Detected & selected {0} problematic component(s) in viewport.",
                        ja=u"問題箇所を {0} 件検出し、ビューポートで選択しました。",
                    ).output().format(cnt),
                    error=True,
                )
        else:
            self._set_status(
                lang.Lang(
                    en="Mesh Cleanup executed on {0} mesh(es).",
                    ja=u"{0} 件のメッシュに対して Mesh Cleanup（修正）を実行しました。",
                ).output().format(len(meshes)),
                error=False,
            )

    def run_scene_scan_ui(self):
        """シーン内の不要ノード件数を診断して表示する。"""
        scan = rig_cleanup_helper.scan_scene_cleanup_targets()
        summary = lang.Lang(
            en="Scan Result | Unused Intermediates: {0} / Orphaned bindPose: {1} / Unknown Nodes: {2} / Empty Groups: {3}",
            ja=u"診断結果 ｜ 未使用中間シェイプ: {0} 件 / 孤立 bindPose: {1} 件 / 未知ノード: {2} 件 / 空グループ: {3} 件",
        ).output().format(
            len(scan["unused_intermediates"]),
            len(scan["orphaned_bind_poses"]),
            len(scan["unknown_nodes"]),
            len(scan["empty_groups"]),
        )
        self.scene_scan_label.setText(summary)
        total = (
            len(scan["unused_intermediates"])
            + len(scan["orphaned_bind_poses"])
            + len(scan["unknown_nodes"])
            + len(scan["empty_groups"])
        )
        self._set_status(summary, error=(total > 0))

    def run_scene_cleanup_ui(self):
        """チェックされているシーンクリーンアップ項目を実行する。"""
        cmds.undoInfo(openChunk=True)
        try:
            report = rig_cleanup_helper.run_scene_cleanup(
                clean_intermediates=self.sc_interm_chk.isChecked(),
                clean_bind_poses=self.sc_bindpose_chk.isChecked(),
                clean_unknown=self.sc_unknown_chk.isChecked(),
                clean_empty_groups=self.sc_empty_grp_chk.isChecked(),
                clean_unused_shading=self.sc_unused_mat_chk.isChecked(),
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Scene Cleanup error: {0}", ja=u"Scene Cleanup エラー: {0}").output().format(exc),
                error=True,
            )
            raise
        finally:
            cmds.undoInfo(closeChunk=True)

        summary = lang.Lang(
            en="Scene Cleanup Done | Intermediates: {0} / bindPose: {1} / Unknown: {2} / Empty Groups: {3} / Unused Shaders: {4}",
            ja=u"シーンクリーンアップ完了 ｜ 中間シェイプ: {0} / 孤立 bindPose: {1} / 未知ノード: {2} / 空グループ: {3} / 未使用シェーダー: {4}",
        ).output().format(
            report["unused_intermediates"],
            report["orphaned_bind_poses"],
            report["unknown_nodes"],
            report["empty_groups"],
            report["unused_shading"],
        )
        self.scene_scan_label.setText(summary)
        self._set_status(summary, error=False)

# -*- coding: utf-8 -*-
"""ウェイト値が無いボーンを調査・一覧表示し、0フレーム復帰＆最大インフルエンス数指定で自動ウェイト割り当てを行う専用ウィンドウ。"""

from maya import cmds

from ...maya_version import MAYA_VER
from ... import lang
from ... import qt
from . import collision_window
from . import core

if MAYA_VER >= 2025:
    from PySide6.QtWidgets import *
    from PySide6.QtGui import *
    from PySide6.QtCore import *
elif 2017 <= MAYA_VER < 2025:
    from PySide2.QtWidgets import *
    from PySide2.QtGui import *
    from PySide2.QtCore import *
else:
    from PySide.QtGui import *
    from PySide.QtCore import *


class UnweightedBoneBindWindow(qt.SubWindow):
    """ウェイト無しボーン一覧の調査・チェーン自動ウェイト割り当て・足めり込み回避設定への連携ウィンドウ。"""

    WINDOW_TITLE = "Unweighted Bone Bind - SIWeightEditor Improve"
    WINDOW_OBJECT_NAME = "SIWeightEditorImproveUnweightedBoneBindWindow"

    def __init__(self, owner_window=None, editor_window=None):
        super(UnweightedBoneBindWindow, self).__init__(parent=qt.get_maya_window())
        self.owner = owner_window
        self.editor = editor_window
        self.collision_window = None

        self.setWindowTitle(
            lang.Lang(
                en="Bind Unweighted Bones & Auto Skirt Weights - SIWeightEditor Improve",
                ja=u"ウェイト無しボーン一覧バインド（スカート自動ウェイト対応） - SIWeightEditor Improve",
            ).output()
        )
        self.setObjectName(self.WINDOW_OBJECT_NAME)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(900, 640)

        self._joint_entries = []
        self._mesh_entries = []
        self._checked_joints = set()
        self._checked_meshes = set()
        self._last_assigned_joints = []
        self._updating_tables = False

        self._init_ui()
        self.refresh_lists(apply_viewport_selection=True)

    def _init_ui(self):
        central = QWidget(self)
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(6)

        guide = QLabel(
            lang.Lang(
                en=(
                    "Scans joints with no skin weights (unbound or all-zero weights) and lists them with chain structure.\n"
                    "Always moves to Frame 0 before binding & computing smooth chain weights (default Max Influences = 3). "
                    "After assigning weights, open 'Leg Collision Rig Setup...' to set up thigh-driven skirt opening nodes."
                ),
                ja=(
                    u"新規追加したボーンなど、ウェイト値が無いボーン（未バインド／全頂点ウェイト 0）を調査してチェーン構造付きで一覧表示します。\n"
                    u"実行時は必ず 0 フレームへ戻してからバインド＆綺麗に開く自動ウェイトを割り当てます（最大インフルエンス数デフォルト: 3）。"
                    u"割り当て後、下部の別ウィンドウボタンから足めり込み回避ノードを導入できます。"
                ),
            ).output()
        )
        guide.setWordWrap(True)
        qt.change_button_color(guide, textColor=[218, 224, 232], bgColor=[46, 50, 58])
        guide.setMargin(6)
        main_layout.addWidget(guide)

        # 上部アクションバー
        top_row = QHBoxLayout()
        top_row.setSpacing(6)

        self.rescan_but = QPushButton(lang.Lang(en="Rescan Scene", ja=u"シーンを再スキャン").output())
        self.rescan_but.clicked.connect(lambda: self.refresh_lists(apply_viewport_selection=False))
        top_row.addWidget(self.rescan_but)

        self.sync_vp_but = QPushButton(
            lang.Lang(en="Sync from Viewport Selection", ja=u"ビューポート選択を反映").output()
        )
        self.sync_vp_but.clicked.connect(self.sync_from_viewport_selection)
        top_row.addWidget(self.sync_vp_but)

        self.include_unbound_chk = QCheckBox(
            lang.Lang(en="Unbound joints", ja=u"未バインドボーン").output()
        )
        self.include_unbound_chk.setChecked(True)
        self.include_unbound_chk.toggled.connect(lambda: self.refresh_lists(apply_viewport_selection=False))
        top_row.addWidget(self.include_unbound_chk)

        self.include_zero_chk = QCheckBox(
            lang.Lang(en="Bound with 0 weight", ja=u"登録済みウェイト 0 ボーン").output()
        )
        self.include_zero_chk.setChecked(True)
        self.include_zero_chk.toggled.connect(lambda: self.refresh_lists(apply_viewport_selection=False))
        top_row.addWidget(self.include_zero_chk)

        top_row.addStretch(1)
        main_layout.addLayout(top_row)

        # 中央スプリッター（左：ウェイト無しボーン一覧 / 右：割り当て先メッシュ一覧）
        splitter = QSplitter(Qt.Horizontal, self)
        main_layout.addWidget(splitter, 1)

        # 左ペイン：ウェイト無しボーン一覧
        left_panel = QWidget(splitter)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 4, 0)
        left_layout.setSpacing(4)

        left_hdr_row = QHBoxLayout()
        self.joint_header_label = QLabel(
            lang.Lang(en="Unweighted Bones (0)", ja=u"ウェイト無しボーン (0 本)").output()
        )
        left_hdr_row.addWidget(self.joint_header_label)
        left_hdr_row.addStretch(1)

        self.check_all_jnt_but = QPushButton(lang.Lang(en="Check All", ja=u"全選択").output())
        self.check_all_jnt_but.setMaximumHeight(22)
        self.check_all_jnt_but.clicked.connect(lambda: self._set_all_visible_joints_checked(True))
        left_hdr_row.addWidget(self.check_all_jnt_but)

        self.uncheck_all_jnt_but = QPushButton(lang.Lang(en="Uncheck All", ja=u"全解除").output())
        self.uncheck_all_jnt_but.setMaximumHeight(22)
        self.uncheck_all_jnt_but.clicked.connect(lambda: self._set_all_visible_joints_checked(False))
        left_hdr_row.addWidget(self.uncheck_all_jnt_but)
        left_layout.addLayout(left_hdr_row)

        self.joint_filter_edit = QLineEdit(self)
        self.joint_filter_edit.setPlaceholderText(
            lang.Lang(en="Filter bones (e.g. skirt, C_1, L_1)...", ja=u"ボーン名で絞り込み（例: skirt, C_1, L_1）...").output()
        )
        self.joint_filter_edit.textChanged.connect(self._populate_joint_table)
        left_layout.addWidget(self.joint_filter_edit)

        self.joint_table = QTableWidget(0, 4, self)
        self.joint_table.setHorizontalHeaderLabels([
            lang.Lang(en="Bone (Hierarchy)", ja=u"ボーン名（階層）").output(),
            lang.Lang(en="Status", ja=u"状態").output(),
            lang.Lang(en="Chain", ja=u"チェーン").output(),
            lang.Lang(en="Parent", ja=u"親ボーン").output(),
        ])
        self.joint_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.joint_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.joint_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.joint_table.setAlternatingRowColors(True)
        self.joint_table.verticalHeader().setVisible(False)
        self.joint_table.verticalHeader().setDefaultSectionSize(22)
        jh = self.joint_table.horizontalHeader()
        j_resize = getattr(jh, "setSectionResizeMode", None) or getattr(jh, "setResizeMode")
        j_resize(0, QHeaderView.Stretch)
        j_resize(1, QHeaderView.ResizeToContents)
        j_resize(2, QHeaderView.ResizeToContents)
        j_resize(3, QHeaderView.ResizeToContents)
        self.joint_table.itemChanged.connect(self._on_joint_item_changed)
        self.joint_table.itemDoubleClicked.connect(self._on_joint_double_clicked)
        left_layout.addWidget(self.joint_table, 1)

        self.chain_sync_chk = QCheckBox(
            lang.Lang(
                en="Toggle entire chain when checking a chain root (e.g. 1_1 -> 1_2, 1_3)",
                ja=u"チェーン付け根（例: 1_1）をチェック時に配下（1_2, 1_3）も連動チェックする",
            ).output()
        )
        self.chain_sync_chk.setChecked(True)
        left_layout.addWidget(self.chain_sync_chk)

        # 右ペイン：割り当て対象メッシュ一覧
        right_panel = QWidget(splitter)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(4, 0, 0, 0)
        right_layout.setSpacing(4)

        right_hdr_row = QHBoxLayout()
        self.mesh_header_label = QLabel(
            lang.Lang(en="Target Mesh(es) (0)", ja=u"割り当て先メッシュ (0 件)").output()
        )
        right_hdr_row.addWidget(self.mesh_header_label)
        right_hdr_row.addStretch(1)

        self.pick_vp_mesh_but = QPushButton(
            lang.Lang(en="Get Selected Mesh", ja=u"ビューポート選択を取得").output()
        )
        self.pick_vp_mesh_but.setMaximumHeight(22)
        self.pick_vp_mesh_but.clicked.connect(self.check_viewport_meshes_in_table)
        right_hdr_row.addWidget(self.pick_vp_mesh_but)
        right_layout.addLayout(right_hdr_row)

        self.mesh_filter_edit = QLineEdit(self)
        self.mesh_filter_edit.setPlaceholderText(
            lang.Lang(en="Filter meshes...", ja=u"メッシュ名で絞り込み...").output()
        )
        self.mesh_filter_edit.textChanged.connect(self._populate_mesh_table)
        right_layout.addWidget(self.mesh_filter_edit)

        self.mesh_table = QTableWidget(0, 3, self)
        self.mesh_table.setHorizontalHeaderLabels([
            lang.Lang(en="Mesh", ja=u"メッシュ名").output(),
            lang.Lang(en="Skin", ja=u"スキン状態").output(),
            lang.Lang(en="Verts", ja=u"頂点数").output(),
        ])
        self.mesh_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.mesh_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.mesh_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.mesh_table.setAlternatingRowColors(True)
        self.mesh_table.verticalHeader().setVisible(False)
        self.mesh_table.verticalHeader().setDefaultSectionSize(22)
        mh = self.mesh_table.horizontalHeader()
        m_resize = getattr(mh, "setSectionResizeMode", None) or getattr(mh, "setResizeMode")
        m_resize(0, QHeaderView.Stretch)
        m_resize(1, QHeaderView.ResizeToContents)
        m_resize(2, QHeaderView.ResizeToContents)
        self.mesh_table.itemChanged.connect(self._on_mesh_item_changed)
        self.mesh_table.itemDoubleClicked.connect(self._on_mesh_double_clicked)
        right_layout.addWidget(self.mesh_table, 1)

        scope_row = QHBoxLayout()
        scope_row.setSpacing(6)
        scope_row.addWidget(QLabel(lang.Lang(en="Target Scope:", ja=u"適用範囲:").output()))
        self.scope_mode_combo = QComboBox(self)
        self.scope_mode_combo.addItem(
            lang.Lang(
                en="Whole Mesh (Best for separate skirt mesh)",
                ja=u"対象メッシュ全体（独立スカートメッシュ向け・推奨）",
            ).output(),
            "whole_mesh",
        )
        self.scope_mode_combo.addItem(
            lang.Lang(
                en="Selected Vertices / Faces Only (Protects other body weights)",
                ja=u"選択中の頂点 / フェースのみ（体と一体メッシュ・他部位保護）",
            ).output(),
            "selected_components",
        )
        self.scope_mode_combo.addItem(
            lang.Lang(
                en="Auto-Detect Near Bones Only (Blends & protects existing weights)",
                ja=u"ボーン近傍領域のみ自動検出（既存ウェイト保護）",
            ).output(),
            "proximity_auto",
        )
        self.scope_mode_combo.currentIndexChanged.connect(self._update_summary)
        scope_row.addWidget(self.scope_mode_combo, 1)
        right_layout.addLayout(scope_row)

        splitter.setSizes([520, 360])

        # 下部：ウェイト割り当てオプション枠
        opt_box = QGroupBox(
            lang.Lang(en="Auto Weight Assignment Settings (Always runs at Frame 0)", ja=u"自動ウェイト割り当て設定（実行時は必ず 0 フレームへ自動復帰）").output()
        )
        opt_layout = QVBoxLayout(opt_box)
        opt_layout.setContentsMargins(8, 6, 8, 6)
        opt_layout.setSpacing(5)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        mode_row.addWidget(QLabel(lang.Lang(en="Assign Mode:", ja=u"割り当て方式:").output()))
        self.assign_mode_combo = QComboBox(self)
        self.assign_mode_combo.addItem(
            lang.Lang(
                en="Smooth Skirt / Chain Auto-Weight (Clean opening, no opposite bleed)",
                ja=u"スカート / チェーン綺麗に開く自動ウェイト（推奨・反対側漏れ防止）",
            ).output(),
            "skirt_chain",
        )
        self.assign_mode_combo.addItem(
            lang.Lang(
                en="Proximity Auto-Weight (General distance inverse-square)",
                ja=u"近傍の距離自動ウェイト（汎用）",
            ).output(),
            "proximity",
        )
        self.assign_mode_combo.addItem(
            lang.Lang(
                en="Rigid 100% to First Checked Bone",
                ja=u"先頭ボーンへ 100% 剛体割り当て",
            ).output(),
            "rigid_single",
        )
        self.assign_mode_combo.addItem(
            lang.Lang(
                en="Add Influence Only (weight = 0)",
                ja=u"インフルエンス登録のみ（ウェイト 0）",
            ).output(),
            "add_zero_only",
        )
        self.assign_mode_combo.currentIndexChanged.connect(self._update_summary)
        mode_row.addWidget(self.assign_mode_combo, 1)

        mode_row.addWidget(QLabel(lang.Lang(en="Max Influences:", ja=u"最大インフルエンス数:").output()))
        self.max_inf_spin = QSpinBox(self)
        self.max_inf_spin.setRange(1, 8)
        self.max_inf_spin.setValue(core.DEFAULT_MAX_INFLUENCES)
        self.max_inf_spin.setMaximumWidth(58)
        self.max_inf_spin.setToolTip(
            lang.Lang(
                en="Maximum number of bone influences per vertex (default: 3)",
                ja=u"1 頂点あたりの最大インフルエンス数（デフォルト: 3）",
            ).output()
        )
        self.max_inf_spin.valueChanged.connect(self._update_summary)
        mode_row.addWidget(self.max_inf_spin)

        mode_row.addWidget(QLabel(lang.Lang(en="Smooth:", ja=u"スムース:").output()))
        self.smooth_spin = QSpinBox(self)
        self.smooth_spin.setRange(0, 5)
        self.smooth_spin.setValue(2)
        self.smooth_spin.setMaximumWidth(52)
        mode_row.addWidget(self.smooth_spin)
        opt_layout.addLayout(mode_row)

        chk_row = QHBoxLayout()
        chk_row.setSpacing(12)

        self.weight_hammer_chk = QCheckBox(
            lang.Lang(
                en="Weight Hammer finish (target bones only)",
                ja=u"仕上げウェイトハンマー（対象ボーン限定）",
            ).output()
        )
        self.weight_hammer_chk.setChecked(True)
        self.weight_hammer_chk.setToolTip(
            lang.Lang(
                en="Smooths sharp transitions / spikes across adjacent target vertices without pulling weights from unrelated bones.",
                ja=u"関係のないボーンのウェイトを混ぜず、対象頂点と選択ボーン内だけで段差や飛び値を綺麗に均します。",
            ).output()
        )
        chk_row.addWidget(self.weight_hammer_chk)

        self.parent_blend_chk = QCheckBox(
            lang.Lang(
                en="Blend top rim above roots into parent bone (e.g. Hips)",
                ja=u"付け根より上側を親ボーン（腰等）へ滑らかにブレンド",
            ).output()
        )
        self.parent_blend_chk.setChecked(False)
        chk_row.addWidget(self.parent_blend_chk)

        self.unlock_inf_chk = QCheckBox(
            lang.Lang(en="Unlock influences", ja=u"ロック解除").output()
        )
        self.unlock_inf_chk.setChecked(True)
        chk_row.addWidget(self.unlock_inf_chk)

        self.restore_frame_chk = QCheckBox(
            lang.Lang(
                en="Return to original frame after Frame 0 execution",
                ja=u"0F 処理後に元のフレームへ戻す",
            ).output()
        )
        self.restore_frame_chk.setChecked(True)
        chk_row.addWidget(self.restore_frame_chk)
        chk_row.addStretch(1)
        opt_layout.addLayout(chk_row)

        main_layout.addWidget(opt_box)

        # 実行前サマリー
        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        self.summary_label.setMargin(6)
        main_layout.addWidget(self.summary_label)

        # アクションボタン行（バインド実行 ＋ 別ウィンドウで足めり込み回避設定）
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self.exec_bind_but = QPushButton(
            lang.Lang(
                en="Bind & Auto-Assign Weights (at Frame 0)",
                ja=u"0F でバインド＆自動ウェイト割り当てを実行",
            ).output()
        )
        self.exec_bind_but.setMinimumHeight(34)
        self.exec_bind_but.clicked.connect(self.execute_bind_and_assign)
        btn_row.addWidget(self.exec_bind_but, 2)

        self.open_collision_but = QPushButton(
            lang.Lang(
                en="Leg Collision Rig Setup (Skirt Open)...",
                ja=u"足めり込み回避ノード設定...",
            ).output()
        )
        self.open_collision_but.setMinimumHeight(34)
        self.open_collision_but.setToolTip(
            lang.Lang(
                en="Open a separate window to select Left & Right UpLeg bones and build thigh-driven skirt collision avoidance nodes.",
                ja=u"別ウィンドウを開き、左右の太ももボーン（UpLeg）を 2 本選択して足めり込み回避ノードを構築・解除します。",
            ).output()
        )
        qt.change_button_color(
            self.open_collision_but,
            textColor=[225, 245, 255],
            bgColor=[48, 74, 96],
            hiColor=[68, 114, 152],
            mode="button",
            hover=True,
            destroy=True,
            dsColor=[118, 168, 210],
        )
        self.open_collision_but.clicked.connect(self.open_collision_setup_window)
        btn_row.addWidget(self.open_collision_but, 1)

        self.close_but = QPushButton(lang.Lang(en="Close", ja=u"閉じる").output())
        self.close_but.setMinimumHeight(34)
        self.close_but.clicked.connect(self.close)
        btn_row.addWidget(self.close_but, 0)
        main_layout.addLayout(btn_row)

        self.status_label = QLabel("")
        self.status_label.setMargin(4)
        self.status_label.setStyleSheet("color: #aeb6c4;")
        main_layout.addWidget(self.status_label)

    def _set_status(self, message, error=False):
        self.status_label.setText(message)
        if error:
            self.status_label.setStyleSheet("color: #ff9c6e;")
        else:
            self.status_label.setStyleSheet("color: #9be8a5;")
        if self.owner is not None and hasattr(self.owner, "_set_status"):
            try:
                self.owner._set_status(message, error=error)
            except Exception:
                pass

    def refresh_lists(self, apply_viewport_selection=False):
        """シーンを再スキャンしてウェイト無しボーン一覧とメッシュ一覧を更新する。"""
        self._mesh_entries = core.list_scene_polygon_meshes(exclude_hidden=True)
        valid_meshes = set(e["mesh_long"] for e in self._mesh_entries)
        self._checked_meshes = set(m for m in self._checked_meshes if m in valid_meshes)

        # シーン内の全スキニングメッシュを通じてウェイトが一切入っていない新規追加ボーンのみを抽出する
        # （他メッシュにウェイトがある手・指・頭等の無関係ボーンが誤混入しないようにする）
        self._joint_entries = core.find_unweighted_joints(
            target_meshes=None,
            include_unbound=self.include_unbound_chk.isChecked(),
            include_zero_weight_bound=self.include_zero_chk.isChecked(),
        )
        valid_joints = set(e["joint_long"] for e in self._joint_entries)
        self._checked_joints = set(j for j in self._checked_joints if j in valid_joints)

        self._populate_joint_table()
        self._populate_mesh_table()

        if apply_viewport_selection:
            self.sync_from_viewport_selection()
        else:
            self._update_summary()

    def _populate_joint_table(self):
        keyword = (self.joint_filter_edit.text() or "").strip().lower()
        filtered = [
            e for e in self._joint_entries
            if not keyword
            or keyword in e["joint_short"].lower()
            or keyword in e["joint_long"].lower()
            or keyword in e.get("chain_root_short", "").lower()
        ]
        chains_all = core.group_joint_chains([e["joint_long"] for e in self._joint_entries])
        self.joint_header_label.setText(
            lang.Lang(
                en="Unweighted Bones ({0} joints / {1} chains)",
                ja=u"ウェイト無しボーン ({0} 本 / {1} チェーン)",
            ).output().format(len(self._joint_entries), len(chains_all))
        )

        self._updating_tables = True
        try:
            self.joint_table.setRowCount(len(filtered))
            for row, entry in enumerate(filtered):
                jp = entry["joint_long"]
                indent = "  " * min(int(entry.get("depth", 0)), 8)
                name_item = QTableWidgetItem(indent + entry["joint_short"])
                name_item.setFlags(name_item.flags() | Qt.ItemIsUserCheckable)
                name_item.setCheckState(Qt.Checked if jp in self._checked_joints else Qt.Unchecked)
                name_item.setData(Qt.UserRole, jp)
                name_item.setToolTip(jp)

                is_unbound = entry["status"] == "unbound"
                st_text = (
                    lang.Lang(en="Unbound", ja=u"未バインド").output()
                    if is_unbound
                    else lang.Lang(en="Weight 0", ja=u"ウェイト 0").output()
                )
                st_item = QTableWidgetItem(st_text)
                st_item.setForeground(QColor(255, 195, 110) if is_unbound else QColor(255, 150, 130))

                c_len = int(entry.get("chain_length", 1))
                c_step = int(entry.get("chain_step", 1))
                c_root = entry.get("chain_root_short", entry["joint_short"])
                chain_text = "{0} [{1}/{2}]".format(c_root, c_step, c_len) if c_len > 1 else "-"
                chain_item = QTableWidgetItem(chain_text)
                if c_len > 1:
                    chain_item.setForeground(QColor(145, 220, 255))

                parent_item = QTableWidgetItem(entry.get("parent_short", ""))

                self.joint_table.setItem(row, 0, name_item)
                self.joint_table.setItem(row, 1, st_item)
                self.joint_table.setItem(row, 2, chain_item)
                self.joint_table.setItem(row, 3, parent_item)
        finally:
            self._updating_tables = False

    def _populate_mesh_table(self):
        keyword = (self.mesh_filter_edit.text() or "").strip().lower()
        filtered = [
            e for e in self._mesh_entries
            if not keyword
            or keyword in e["mesh_short"].lower()
            or keyword in e["mesh_long"].lower()
        ]
        self.mesh_header_label.setText(
            lang.Lang(en="Target Mesh(es) ({0})", ja=u"割り当て先メッシュ ({0} 件)").output().format(
                len(self._mesh_entries)
            )
        )

        self._updating_tables = True
        try:
            self.mesh_table.setRowCount(len(filtered))
            for row, entry in enumerate(filtered):
                mp = entry["mesh_long"]
                name_item = QTableWidgetItem(entry["mesh_short"])
                name_item.setFlags(name_item.flags() | Qt.ItemIsUserCheckable)
                name_item.setCheckState(Qt.Checked if mp in self._checked_meshes else Qt.Unchecked)
                name_item.setData(Qt.UserRole, mp)
                name_item.setToolTip(mp)

                has_skin = bool(entry.get("skin_cluster"))
                skin_item = QTableWidgetItem(
                    lang.Lang(en="Skinned", ja=u"スキニング済").output()
                    if has_skin
                    else lang.Lang(en="Unbound", ja=u"未バインド").output()
                )
                skin_item.setForeground(QColor(150, 225, 160) if has_skin else QColor(255, 200, 110))

                vtx_item = QTableWidgetItem(str(entry["vertex_count"]))
                vtx_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

                self.mesh_table.setItem(row, 0, name_item)
                self.mesh_table.setItem(row, 1, skin_item)
                self.mesh_table.setItem(row, 2, vtx_item)
        finally:
            self._updating_tables = False

    def _set_all_visible_joints_checked(self, checked):
        self._updating_tables = True
        try:
            state = Qt.Checked if checked else Qt.Unchecked
            for row in range(self.joint_table.rowCount()):
                item = self.joint_table.item(row, 0)
                if item is None:
                    continue
                item.setCheckState(state)
                jp = item.data(Qt.UserRole)
                if jp:
                    if checked:
                        self._checked_joints.add(jp)
                    else:
                        self._checked_joints.discard(jp)
        finally:
            self._updating_tables = False
        self._update_summary()

    def _on_joint_item_changed(self, item):
        if self._updating_tables or item is None or item.column() != 0:
            return
        jp = item.data(Qt.UserRole)
        if not jp:
            return
        is_checked = item.checkState() == Qt.Checked
        if is_checked:
            self._checked_joints.add(jp)
        else:
            self._checked_joints.discard(jp)

        # チェーン連動チェックが有効かつチェーン付け根操作時は同一チェーンの他ボーンも連動チェックする
        if self.chain_sync_chk.isChecked():
            entry_map = {e["joint_long"]: e for e in self._joint_entries}
            target_entry = entry_map.get(jp)
            if target_entry and target_entry.get("chain_step") == 1 and int(target_entry.get("chain_length", 1)) > 1:
                c_root = target_entry.get("chain_root")
                members = [e["joint_long"] for e in self._joint_entries if e.get("chain_root") == c_root]
                for m_jp in members:
                    if is_checked:
                        self._checked_joints.add(m_jp)
                    else:
                        self._checked_joints.discard(m_jp)
                self._updating_tables = True
                try:
                    state = Qt.Checked if is_checked else Qt.Unchecked
                    member_set = set(members)
                    for r in range(self.joint_table.rowCount()):
                        r_item = self.joint_table.item(r, 0)
                        if r_item and r_item.data(Qt.UserRole) in member_set:
                            r_item.setCheckState(state)
                finally:
                    self._updating_tables = False

        self._update_summary()

    def _on_mesh_item_changed(self, item):
        if self._updating_tables or item is None or item.column() != 0:
            return
        mp = item.data(Qt.UserRole)
        if not mp:
            return
        if item.checkState() == Qt.Checked:
            self._checked_meshes.add(mp)
        else:
            self._checked_meshes.discard(mp)
        self._update_summary()

    def _on_joint_double_clicked(self, item):
        if item is None:
            return
        row_item = self.joint_table.item(item.row(), 0)
        jp = row_item.data(Qt.UserRole) if row_item else None
        if jp and cmds.objExists(jp):
            cmds.select(jp, replace=True)

    def _on_mesh_double_clicked(self, item):
        if item is None:
            return
        row_item = self.mesh_table.item(item.row(), 0)
        mp = row_item.data(Qt.UserRole) if row_item else None
        if mp and cmds.objExists(mp):
            cmds.select(mp, replace=True)

    def check_viewport_meshes_in_table(self):
        """ビューポート選択中のメッシュ（コンポーネント選択含む）を右ペインでチェック状態にする。"""
        sel = cmds.ls(sl=True, long=True) or []
        mesh_set = set()
        for item in sel:
            base = item.split(".")[0]
            if not cmds.objExists(base):
                continue
            nt = cmds.nodeType(base)
            if nt == "mesh":
                p = cmds.listRelatives(base, parent=True, fullPath=True) or []
                if p:
                    mesh_set.add(p[0])
            elif nt == "transform":
                sh = cmds.listRelatives(base, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
                if sh:
                    mesh_set.add(base)

        valid_meshes = set(e["mesh_long"] for e in self._mesh_entries)
        matched = mesh_set & valid_meshes
        if matched:
            self._checked_meshes = set(matched)
            self._populate_mesh_table()
        self._update_summary()

    def sync_from_viewport_selection(self):
        """ビューポート選択中のジョイント（子階層含む）とメッシュを一覧チェックへ同期する。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        expanded_j = set(sel_joints)
        for j in sel_joints:
            desc = cmds.listRelatives(j, allDescendents=True, type="joint", fullPath=True) or []
            expanded_j.update(desc)
        valid_j = set(e["joint_long"] for e in self._joint_entries)
        matched_j = expanded_j & valid_j
        if matched_j:
            self._checked_joints = set(matched_j)
            self._populate_joint_table()

        # コンポーネント選択中なら適用範囲を自動で「選択中の頂点 / フェースのみ」に合わせる
        sel_raw = cmds.ls(sl=True, long=True) or []
        has_comp = any("." in s for s in sel_raw)
        if has_comp:
            idx = self.scope_mode_combo.findData("selected_components")
            if idx >= 0:
                self.scope_mode_combo.setCurrentIndex(idx)

        self.check_viewport_meshes_in_table()
        self._update_summary()

    def _update_summary(self):
        checked_j = sorted(self._checked_joints)
        checked_m = sorted(self._checked_meshes)
        chains = core.group_joint_chains(checked_j)
        max_inf = int(self.max_inf_spin.value())

        ready = bool(checked_j and checked_m)
        self.exec_bind_but.setEnabled(ready)

        if ready:
            m_names = ", ".join(m.split("|")[-1] for m in checked_m[:4])
            if len(checked_m) > 4:
                m_names += " ..."
            self.summary_label.setText(
                lang.Lang(
                    en="Ready (Runs at Frame 0) | Bones: {0} ({1} chain(s)) -> Mesh(es): {2} | Max Influences: {3}",
                    ja=u"実行準備 OK（必ず 0F で実行） ｜ 対象ボーン: {0} 本（{1} チェーン） → 対象メッシュ: {2} ｜ 最大インフルエンス: {3}",
                ).output().format(len(checked_j), len(chains), m_names, max_inf)
            )
            qt.change_button_color(self.summary_label, textColor=[175, 240, 185], bgColor=[38, 56, 44])
        else:
            self.summary_label.setText(
                lang.Lang(
                    en="Check unweighted bone(s) on the left and target mesh(es) on the right (Max Influences: {0}).",
                    ja=u"左ペインでウェイト無しボーン、右ペインで割り当て先メッシュをチェックしてください（最大インフルエンス: {0}）。",
                ).output().format(max_inf)
            )
            qt.change_button_color(self.summary_label, textColor=[255, 210, 140], bgColor=[58, 48, 38])

    def execute_bind_and_assign(self):
        """選択したウェイト無しボーン群を 0 フレーム上で対象メッシュへバインド＆自動ウェイト割り当てする。"""
        target_joints = sorted(self._checked_joints)
        target_meshes = sorted(self._checked_meshes)
        if not target_joints or not target_meshes:
            self._set_status(
                lang.Lang(
                    en="Select both target bones and target meshes.",
                    ja=u"対象ボーンと対象メッシュの両方を選択してください。",
                ).output(),
                error=True,
            )
            return

        assign_mode = self.assign_mode_combo.currentData() or "skirt_chain"
        scope_mode = self.scope_mode_combo.currentData() or "whole_mesh"
        max_inf = int(self.max_inf_spin.value())
        smooth_iters = int(self.smooth_spin.value())
        apply_hammer = self.weight_hammer_chk.isChecked()
        blend_parent = self.parent_blend_chk.isChecked()
        unlock_inf = self.unlock_inf_chk.isChecked()
        restore_frame = self.restore_frame_chk.isChecked()

        with qt.undo_chunk("SIWE_UnweightedBoneBind"):
            try:
                res = core.bind_and_assign_unweighted_joints(
                    target_joints=target_joints,
                    target_meshes=target_meshes,
                    assign_mode=assign_mode,
                    scope_mode=scope_mode,
                    max_influences=max_inf,
                    smooth_iters=smooth_iters,
                    apply_weight_hammer=apply_hammer,
                    blend_parent_joint=blend_parent,
                    unlock_influences=unlock_inf,
                    restore_original_frame=restore_frame,
                )
            except Exception as exc:
                self._set_status(
                    lang.Lang(en="Bind & auto-weight error: {0}", ja=u"バインド・自動ウェイトエラー: {0}").output().format(exc),
                    error=True,
                )
                return

        self._last_assigned_joints = list(target_joints)
        self.refresh_lists(apply_viewport_selection=False)

        if self.editor is not None and not getattr(self.editor, "closed_flag", False):
            try:
                self.editor.get_set_skin_weight(cycle=True)
            except Exception:
                pass

        self._set_status(
            lang.Lang(
                en="Done at Frame 0 | Bones: {0} ({1} chains) | Weighted Verts: {2} | Max Inf: {3}",
                ja=u"0F バインド＆自動ウェイト完了 ｜ ボーン: {0} 本（{1} チェーン） ｜ 割当頂点: {2} ｜ 最大インフルエンス: {3}",
            ).output().format(
                res["joint_count"],
                res["chain_count"],
                res["weighted_vertices"],
                res["max_influences"],
            ),
            error=False,
        )

    def open_collision_setup_window(self):
        """足めり込み回避ノード設定の別ウィンドウを開く（直前に割り当てたボーンまたはチェック中ボーンを自動連携）。"""
        skirt_joints = list(self._last_assigned_joints) if self._last_assigned_joints else sorted(self._checked_joints)
        if not skirt_joints:
            skirt_joints = cmds.ls(sl=True, type="joint", long=True) or []

        if self.collision_window is not None:
            try:
                if skirt_joints:
                    self.collision_window.set_skirt_joints(skirt_joints)
                self.collision_window.refresh_all(auto_detect_uplegs=False)
                self.collision_window.show()
                self.collision_window.raise_()
                self.collision_window.activateWindow()
                return
            except Exception:
                self.collision_window = None

        self.collision_window = collision_window.SkirtLegCollisionWindow(
            skirt_joints=skirt_joints,
            owner_window=self,
        )
        self.collision_window.show()

    def closeEvent(self, event):
        if self.collision_window is not None:
            try:
                self.collision_window.close()
            except Exception:
                pass
            self.collision_window = None
        if self.owner is not None and getattr(self.owner, "unweighted_bone_bind_window", None) is self:
            self.owner.unweighted_bone_bind_window = None
        super(UnweightedBoneBindWindow, self).closeEvent(event)

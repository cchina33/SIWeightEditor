# -*- coding: utf-8 -*-
"""対象スカートボーンと足ボーン（UpLeg）を 2 カラムのリストから選択し、offsetParentMatrix + smoothStep + parentMatrix + RBF 補正リグを構築・解除する別ウィンドウ。"""

from maya import cmds

from ...maya_version import MAYA_VER
from ... import lang
from ... import qt
from .. import rig_cleanup_helper
from . import collision_rig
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


class SkirtLegCollisionWindow(qt.SubWindow):
    """2 カラム選択（左：スカートボーン / 右：足ボーン）で offsetParentMatrix 駆動のめり込み回避リグを構築・RBF 補正・解除する別ウィンドウ。"""

    WINDOW_TITLE = "Skirt Leg Collision Setup - SIWeightEditor Improve"
    WINDOW_OBJECT_NAME = "SIWeightEditorImproveSkirtLegCollisionWindow"

    def __init__(self, skirt_joints=None, owner_window=None):
        super(SkirtLegCollisionWindow, self).__init__(parent=qt.get_maya_window())
        self.owner = owner_window
        self.setWindowTitle(
            lang.Lang(
                en="Skirt Leg Collision Rig Setup (offsetParentMatrix) - SIWeightEditor Improve",
                ja=u"足めり込み回避ノード設定（offsetParentMatrix / 2カラム） - SIWeightEditor Improve",
            ).output()
        )
        self.setObjectName(self.WINDOW_OBJECT_NAME)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(940, 700)

        self._joint_entries = []
        self._chain_meta = {}
        self._checked_skirts = set()
        self._checked_uplegs = set()
        self._swap_lr = False
        self._updating_tables = False

        for jp in (skirt_joints or []):
            if jp and cmds.objExists(jp):
                found = cmds.ls(jp, type="joint", long=True) or []
                if found:
                    self._checked_skirts.add(found[0])

        self._init_ui()
        self.refresh_all(auto_detect_uplegs=True, auto_detect_skirts=(not bool(self._checked_skirts)))

    def set_skirt_joints(self, skirt_joints):
        """外部（ウェイト無しボーン一覧バインド等）から対象スカートボーンを受け取って左カラムのチェック状態へ反映する。"""
        new_set = set()
        for jp in (skirt_joints or []):
            if jp and cmds.objExists(jp):
                found = cmds.ls(jp, type="joint", long=True) or []
                if found:
                    new_set.add(found[0])
        if new_set:
            self._checked_skirts = new_set
        self._populate_skirt_table()
        self._update_validation_state()

    def _init_ui(self):
        central = QWidget(self)
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(6)

        guide = QLabel(
            lang.Lang(
                en=(
                    "Builds a clean, hierarchy-preserving rig on offsetParentMatrix (no Null groups / no Euler driving):\n"
                    "Thigh vector dot chain outward -> smoothStep -> parentMatrix (both legs) -> optional RBF corrective poses. Sway is separated into an AnimLayer."
                ),
                ja=(
                    u"Null グループやオイラー駆動を使わず、ジョイント階層を保ったまま offsetParentMatrix 上でめり込み回避を構築します（0F 実行）：\n"
                    u"太ももベクトル×チェーン方向の内積 → smoothStep 整形 → parentMatrix で両脚合成。届かない極端ポーズだけ RBF で追加補正でき、揺れは別レイヤー（AnimLayer）へ分離します。"
                ),
            ).output()
        )
        guide.setWordWrap(True)
        qt.change_button_color(guide, textColor=[218, 224, 232], bgColor=[46, 50, 58])
        guide.setMargin(6)
        main_layout.addWidget(guide)

        # 中央 2 カラムスプリッター（左：対象スカートボーン一覧 / 右：足ボーン UpLeg 一覧）
        splitter = QSplitter(Qt.Horizontal, self)
        main_layout.addWidget(splitter, 1)

        # 左カラム：対象スカートボーン選択
        left_panel = QWidget(splitter)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 4, 0)
        left_layout.setSpacing(4)

        self.skirt_header_label = QLabel(
            lang.Lang(en="Target Skirt Bones (0)", ja=u"対象スカートボーン (0 本 / 0 チェーン)").output()
        )
        self.skirt_header_label.setStyleSheet("font-weight: bold;")
        left_layout.addWidget(self.skirt_header_label)

        skirt_btn_row = QHBoxLayout()
        skirt_btn_row.setSpacing(4)

        self.auto_skirt_but = QPushButton(
            lang.Lang(en="Auto-Detect Skirt", ja=u"スカート自動検出").output()
        )
        self.auto_skirt_but.setMaximumHeight(22)
        self.auto_skirt_but.clicked.connect(self.run_auto_detect_skirts)
        skirt_btn_row.addWidget(self.auto_skirt_but)

        self.pick_skirt_vp_but = QPushButton(
            lang.Lang(en="From Viewport", ja=u"選択から取得").output()
        )
        self.pick_skirt_vp_but.setMaximumHeight(22)
        self.pick_skirt_vp_but.clicked.connect(self.load_skirt_joints_from_viewport)
        skirt_btn_row.addWidget(self.pick_skirt_vp_but)

        self.check_all_skirt_but = QPushButton(lang.Lang(en="Check All", ja=u"全選択").output())
        self.check_all_skirt_but.setMaximumHeight(22)
        self.check_all_skirt_but.clicked.connect(lambda: self._set_all_visible_skirts_checked(True))
        skirt_btn_row.addWidget(self.check_all_skirt_but)

        self.uncheck_all_skirt_but = QPushButton(lang.Lang(en="Uncheck All", ja=u"全解除").output())
        self.uncheck_all_skirt_but.setMaximumHeight(22)
        self.uncheck_all_skirt_but.clicked.connect(self.clear_all_skirt_checks)
        skirt_btn_row.addWidget(self.uncheck_all_skirt_but)
        skirt_btn_row.addStretch(1)
        left_layout.addLayout(skirt_btn_row)

        self.skirt_filter_edit = QLineEdit(self)
        self.skirt_filter_edit.setPlaceholderText(
            lang.Lang(
                en="Filter skirt bones (e.g. skirt, C_1, L_1)...",
                ja=u"スカートボーンを絞り込み（例: skirt, C_1, L_1）...",
            ).output()
        )
        self.skirt_filter_edit.textChanged.connect(self._populate_skirt_table)
        left_layout.addWidget(self.skirt_filter_edit)

        self.skirt_table = QTableWidget(0, 3, self)
        self.skirt_table.setHorizontalHeaderLabels([
            lang.Lang(en="Skirt Bone (Hierarchy)", ja=u"スカートボーン（階層）").output(),
            lang.Lang(en="Chain", ja=u"チェーン").output(),
            lang.Lang(en="Parent", ja=u"親ボーン").output(),
        ])
        self.skirt_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.skirt_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.skirt_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.skirt_table.setAlternatingRowColors(True)
        self.skirt_table.verticalHeader().setVisible(False)
        self.skirt_table.verticalHeader().setDefaultSectionSize(22)
        sh = self.skirt_table.horizontalHeader()
        s_resize = getattr(sh, "setSectionResizeMode", None) or getattr(sh, "setResizeMode")
        s_resize(0, QHeaderView.Stretch)
        s_resize(1, QHeaderView.ResizeToContents)
        s_resize(2, QHeaderView.ResizeToContents)
        self.skirt_table.itemChanged.connect(self._on_skirt_item_changed)
        self.skirt_table.itemDoubleClicked.connect(self._on_skirt_double_clicked)
        left_layout.addWidget(self.skirt_table, 1)

        self.skirt_chain_sync_chk = QCheckBox(
            lang.Lang(
                en="Toggle child joints in chain when checking root (1_1 -> 1_2, 1_3)",
                ja=u"チェーン付け根（例: 1_1）チェック時に配下（1_2, 1_3）も連動チェック",
            ).output()
        )
        self.skirt_chain_sync_chk.setChecked(True)
        left_layout.addWidget(self.skirt_chain_sync_chk)

        # 右カラム：足のボーン（Left / Right UpLeg）選択
        right_panel = QWidget(splitter)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(4, 0, 0, 0)
        right_layout.setSpacing(4)

        self.upleg_header_label = QLabel(
            lang.Lang(
                en="Leg / Thigh Bones (Check EXACTLY 2: Left & Right)",
                ja=u"足のボーン（必ず左・右の 2 個をチェック）",
            ).output()
        )
        self.upleg_header_label.setStyleSheet("font-weight: bold;")
        right_layout.addWidget(self.upleg_header_label)

        leg_btn_row = QHBoxLayout()
        leg_btn_row.setSpacing(4)

        self.auto_detect_but = QPushButton(
            lang.Lang(en="Auto-Detect UpLeg", ja=u"左右 UpLeg 自動検索").output()
        )
        self.auto_detect_but.setMaximumHeight(22)
        self.auto_detect_but.clicked.connect(self.run_auto_detect_uplegs)
        leg_btn_row.addWidget(self.auto_detect_but)

        self.rescan_jnt_but = QPushButton(
            lang.Lang(en="Rescan", ja=u"一覧再取得").output()
        )
        self.rescan_jnt_but.setMaximumHeight(22)
        self.rescan_jnt_but.clicked.connect(lambda: self.refresh_all(auto_detect_uplegs=False, auto_detect_skirts=False))
        leg_btn_row.addWidget(self.rescan_jnt_but)

        self.clear_upleg_chk_but = QPushButton(
            lang.Lang(en="Uncheck All", ja=u"全解除").output()
        )
        self.clear_upleg_chk_but.setMaximumHeight(22)
        self.clear_upleg_chk_but.clicked.connect(self.clear_all_upleg_checks)
        leg_btn_row.addWidget(self.clear_upleg_chk_but)

        self.swap_lr_but = QPushButton(
            lang.Lang(en="Swap L <-> R", ja=u"左右入替").output()
        )
        self.swap_lr_but.setMaximumHeight(22)
        self.swap_lr_but.clicked.connect(self.toggle_swap_lr)
        leg_btn_row.addWidget(self.swap_lr_but)
        leg_btn_row.addStretch(1)
        right_layout.addLayout(leg_btn_row)

        self.upleg_filter_edit = QLineEdit(self)
        self.upleg_filter_edit.setPlaceholderText(
            lang.Lang(
                en="Filter leg bones (e.g. UpLeg, Thigh, Left, Right)...",
                ja=u"足のボーンを絞り込み（例: UpLeg, Thigh, Left, Right）...",
            ).output()
        )
        self.upleg_filter_edit.textChanged.connect(self._populate_upleg_table)
        right_layout.addWidget(self.upleg_filter_edit)

        self.upleg_table = QTableWidget(0, 3, self)
        self.upleg_table.setHorizontalHeaderLabels([
            lang.Lang(en="Leg Bone (Check 2: L & R)", ja=u"足のボーン（左・右 2 個チェック）").output(),
            lang.Lang(en="Parent", ja=u"親ボーン").output(),
            lang.Lang(en="Candidate", ja=u"候補判定").output(),
        ])
        self.upleg_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.upleg_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.upleg_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.upleg_table.setAlternatingRowColors(True)
        self.upleg_table.verticalHeader().setVisible(False)
        self.upleg_table.verticalHeader().setDefaultSectionSize(22)
        uh = self.upleg_table.horizontalHeader()
        u_resize = getattr(uh, "setSectionResizeMode", None) or getattr(uh, "setResizeMode")
        u_resize(0, QHeaderView.Stretch)
        u_resize(1, QHeaderView.ResizeToContents)
        u_resize(2, QHeaderView.ResizeToContents)
        self.upleg_table.itemChanged.connect(self._on_upleg_item_changed)
        self.upleg_table.itemDoubleClicked.connect(self._on_upleg_double_clicked)
        right_layout.addWidget(self.upleg_table, 1)

        leg_hint = QLabel(
            lang.Lang(
                en="Tip: Double-click any bone row to select it in the viewport.",
                ja=u"ヒント: どちらのリストも行をダブルクリックするとビューポート上で対象ボーンを選択できます。",
            ).output()
        )
        leg_hint.setStyleSheet("color: #aeb6c4; font-size: 11px;")
        right_layout.addWidget(leg_hint)

        splitter.setSizes([470, 450])

        # 左右選択状態の統合バリデーションバナー
        self.upleg_validation_label = QLabel("")
        self.upleg_validation_label.setWordWrap(True)
        self.upleg_validation_label.setMargin(6)
        main_layout.addWidget(self.upleg_validation_label)

        # 下部 2 列：左＝めり込み回避パラメータ / 右＝届かないポーズ用 RBF 補正
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)

        param_box = QGroupBox(
            lang.Lang(
                en="offsetParentMatrix / smoothStep / parentMatrix Settings",
                ja=u"めり込み回避設定（offsetParentMatrix / smoothStep / parentMatrix）",
            ).output()
        )
        param_grid = QGridLayout(param_box)
        param_grid.setContentsMargins(8, 6, 8, 6)
        param_grid.setSpacing(5)

        param_grid.addWidget(QLabel(lang.Lang(en="Push Strength:", ja=u"押し出し倍率:").output()), 0, 0)
        self.strength_spin = QDoubleSpinBox(self)
        self.strength_spin.setRange(0.1, 3.0)
        self.strength_spin.setSingleStep(0.1)
        self.strength_spin.setDecimals(2)
        self.strength_spin.setValue(1.0)
        param_grid.addWidget(self.strength_spin, 0, 1)

        param_grid.addWidget(QLabel(lang.Lang(en="Max Open (deg):", ja=u"最大開き角 (度):").output()), 0, 2)
        self.max_angle_spin = QDoubleSpinBox(self)
        self.max_angle_spin.setRange(10.0, 120.0)
        self.max_angle_spin.setSingleStep(5.0)
        self.max_angle_spin.setDecimals(1)
        self.max_angle_spin.setValue(65.0)
        param_grid.addWidget(self.max_angle_spin, 0, 3)

        param_grid.addWidget(QLabel(lang.Lang(en="Start Angle (deg):", ja=u"反応開始角 (度):").output()), 1, 0)
        self.start_angle_spin = QDoubleSpinBox(self)
        self.start_angle_spin.setRange(0.0, 45.0)
        self.start_angle_spin.setSingleStep(1.0)
        self.start_angle_spin.setDecimals(1)
        self.start_angle_spin.setValue(5.0)
        param_grid.addWidget(self.start_angle_spin, 1, 1)

        param_grid.addWidget(QLabel(lang.Lang(en="2nd Follow:", ja=u"2段目追従率:").output()), 1, 2)
        self.second_follow_spin = QDoubleSpinBox(self)
        self.second_follow_spin.setRange(-1.0, 1.0)
        self.second_follow_spin.setSingleStep(0.05)
        self.second_follow_spin.setDecimals(2)
        self.second_follow_spin.setValue(0.25)
        param_grid.addWidget(self.second_follow_spin, 1, 3)

        self.create_sway_layer_chk = QCheckBox(
            lang.Lang(
                en="Separate sway into dedicated AnimLayer (siwe_skirtSway_animLayer)",
                ja=u"揺れを別レイヤー（専用 AnimLayer）へ分離作成する",
            ).output()
        )
        self.create_sway_layer_chk.setChecked(True)
        param_grid.addWidget(self.create_sway_layer_chk, 2, 0, 1, 4)

        self.restore_frame_chk = QCheckBox(
            lang.Lang(
                en="Return to original frame after building at frame 0",
                ja=u"0 フレームで構築後、元のフレームへ戻す",
            ).output()
        )
        self.restore_frame_chk.setChecked(True)
        param_grid.addWidget(self.restore_frame_chk, 3, 0, 1, 4)

        bottom_row.addWidget(param_box, 3)

        # 届かないポーズ用の RBF 補正枠
        rbf_box = QGroupBox(
            lang.Lang(
                en="RBF Corrective Poses (Only for extreme poses)",
                ja=u"RBF ポーズ補正（届かない極端ポーズのみ追加）",
            ).output()
        )
        rbf_layout = QVBoxLayout(rbf_box)
        rbf_layout.setContentsMargins(8, 6, 8, 6)
        rbf_layout.setSpacing(4)

        rbf_in_row = QHBoxLayout()
        rbf_in_row.setSpacing(4)
        self.rbf_name_edit = QLineEdit(self)
        self.rbf_name_edit.setPlaceholderText(
            lang.Lang(en="Pose name (e.g. crouch, sit)", ja=u"ポーズ名 (例: crouch, sit)").output()
        )
        rbf_in_row.addWidget(self.rbf_name_edit, 1)

        rbf_in_row.addWidget(QLabel(lang.Lang(en="Radius:", ja=u"半径:").output()))
        self.rbf_radius_spin = QDoubleSpinBox(self)
        self.rbf_radius_spin.setRange(0.10, 1.50)
        self.rbf_radius_spin.setSingleStep(0.05)
        self.rbf_radius_spin.setDecimals(2)
        self.rbf_radius_spin.setValue(0.45)
        self.rbf_radius_spin.setMaximumWidth(64)
        rbf_in_row.addWidget(self.rbf_radius_spin)
        rbf_layout.addLayout(rbf_in_row)

        self.add_rbf_but = QPushButton(
            lang.Lang(
                en="Register Current Pose as RBF Correction",
                ja=u"現在ポーズを RBF 補正として登録",
            ).output()
        )
        self.add_rbf_but.setToolTip(
            lang.Lang(
                en="Pose the legs into an extreme pose, manually rotate skirt joint(s) to the ideal angle, then click to bake an RBF correction onto offsetParentMatrix.",
                ja=u"足を極端なポーズにし、届かないスカートボーンの回転を手動調整した状態で押すと、そのポーズ専用の RBF 補正ノードを追加します。",
            ).output()
        )
        self.add_rbf_but.clicked.connect(self.execute_add_rbf_pose)
        rbf_layout.addWidget(self.add_rbf_but)

        rbf_list_row = QHBoxLayout()
        rbf_list_row.setSpacing(4)
        self.rbf_pose_combo = QComboBox(self)
        rbf_list_row.addWidget(self.rbf_pose_combo, 1)

        self.del_rbf_but = QPushButton(lang.Lang(en="Delete", ja=u"削除").output())
        self.del_rbf_but.setMaximumWidth(64)
        self.del_rbf_but.clicked.connect(self.execute_remove_rbf_pose)
        rbf_list_row.addWidget(self.del_rbf_but)
        rbf_layout.addLayout(rbf_list_row)

        bottom_row.addWidget(rbf_box, 2)
        main_layout.addLayout(bottom_row)

        # メインアクションボタン行
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self.build_but = QPushButton(
            lang.Lang(
                en="Build offsetParentMatrix Collision Rig (at Frame 0)",
                ja=u"0F でめり込み回避ノードを構築（offsetParentMatrix）",
            ).output()
        )
        self.build_but.setMinimumHeight(34)
        self.build_but.clicked.connect(self.execute_build_collision_nodes)
        btn_row.addWidget(self.build_but, 2)

        self.remove_but = QPushButton(
            lang.Lang(
                en="Remove Collision Rig",
                ja=u"構築済みノードを解除（元に戻す）",
            ).output()
        )
        self.remove_but.setMinimumHeight(34)
        self.remove_but.clicked.connect(self.execute_remove_collision_nodes)
        btn_row.addWidget(self.remove_but, 1)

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

    def _rebuild_chain_meta(self):
        """シーン内全ジョイントに対してチェーン構造メタデータを計算しておく。"""
        all_j = [e["joint_long"] for e in self._joint_entries]
        # スカート候補あるいはチェック済みジョイント中心にチェーン構造を解析する
        skirt_scope = set(collision_rig.detect_skirt_joint_candidates(all_joints=all_j)) | set(self._checked_skirts)
        chains = core.group_joint_chains(list(skirt_scope))
        meta = {}
        for ch in chains:
            root_short = ch[0].split("|")[-1]
            c_len = len(ch)
            for idx, jp in enumerate(ch):
                meta[jp] = {
                    "chain_root": ch[0],
                    "chain_root_short": root_short,
                    "chain_step": idx + 1,
                    "chain_length": c_len,
                    "chain_members": list(ch),
                }
        self._chain_meta = meta

    def refresh_all(self, auto_detect_uplegs=False, auto_detect_skirts=False):
        """シーン内全ジョイント一覧を再取得し、左右 2 カラムのテーブルと RBF 状態を更新する。"""
        self._joint_entries = rig_cleanup_helper.list_scene_joints_hierarchy()
        valid_set = set(e["joint_long"] for e in self._joint_entries)
        self._checked_skirts = set(j for j in self._checked_skirts if j in valid_set)
        self._checked_uplegs = set(j for j in self._checked_uplegs if j in valid_set)

        if auto_detect_skirts and not self._checked_skirts:
            self._auto_check_detected_skirts(silent=True)
        if auto_detect_uplegs and not self._checked_uplegs:
            self._auto_check_detected_uplegs(silent=True)

        self._rebuild_chain_meta()
        self._populate_skirt_table()
        self._populate_upleg_table()
        self._update_validation_state()
        self._update_remove_and_rbf_state()

    def _auto_check_detected_skirts(self, silent=False):
        all_j = [e["joint_long"] for e in self._joint_entries]
        detected = collision_rig.detect_skirt_joint_candidates(all_joints=all_j)
        if detected:
            self._checked_skirts = set(detected)
            if not silent:
                chains = core.group_joint_chains(detected)
                self._set_status(
                    lang.Lang(
                        en="Auto-detected {0} skirt joint(s) ({1} chain(s)).",
                        ja=u"スカートボーン {0} 本（{1} チェーン）を自動検出しました。",
                    ).output().format(len(detected), len(chains)),
                    error=False,
                )
        elif not silent:
            self._set_status(
                lang.Lang(
                    en="No skirt-named joints found automatically. Check target bones manually in the left list.",
                    ja=u"スカート名のボーンが自動検出されませんでした。左リストから対象ボーンを手動チェックしてください。",
                ).output(),
                error=True,
            )

    def run_auto_detect_skirts(self):
        self._joint_entries = rig_cleanup_helper.list_scene_joints_hierarchy()
        self._auto_check_detected_skirts(silent=False)
        self._rebuild_chain_meta()
        self._populate_skirt_table()
        self._update_validation_state()

    def _auto_check_detected_uplegs(self, silent=False):
        all_j = [e["joint_long"] for e in self._joint_entries]
        detected = collision_rig.detect_upleg_joint_candidates(all_joints=all_j)
        self._swap_lr = False
        new_checked = set()
        if detected["left"]:
            new_checked.add(detected["left"])
        if detected["right"]:
            new_checked.add(detected["right"])
        self._checked_uplegs = new_checked

        if not silent:
            if len(new_checked) == 2:
                self._set_status(
                    lang.Lang(
                        en="Auto-detected UpLeg bones: L={0}, R={1}",
                        ja=u"左右の足ボーンを自動検出しました: 左={0} ／ 右={1}",
                    ).output().format(
                        detected["left"].split("|")[-1],
                        detected["right"].split("|")[-1],
                    ),
                    error=False,
                )
            else:
                self._set_status(
                    lang.Lang(
                        en="Could not auto-detect both Left & Right UpLeg bones. Check 2 bones manually in the right list.",
                        ja=u"左右 2 本の足ボーンを自動特定できませんでした。右リストから左・右の 2 個を手動チェックしてください。",
                    ).output(),
                    error=True,
                )

    def run_auto_detect_uplegs(self):
        self._joint_entries = rig_cleanup_helper.list_scene_joints_hierarchy()
        self._auto_check_detected_uplegs(silent=False)
        self._populate_upleg_table()
        self._update_validation_state()

    def clear_all_skirt_checks(self):
        self._checked_skirts.clear()
        self._populate_skirt_table()
        self._update_validation_state()

    def clear_all_upleg_checks(self):
        self._checked_uplegs.clear()
        self._swap_lr = False
        self._populate_upleg_table()
        self._update_validation_state()

    def toggle_swap_lr(self):
        self._swap_lr = not self._swap_lr
        self._update_validation_state()

    def _set_all_visible_skirts_checked(self, checked):
        self._updating_tables = True
        try:
            state = Qt.Checked if checked else Qt.Unchecked
            for r in range(self.skirt_table.rowCount()):
                it = self.skirt_table.item(r, 0)
                if it is None:
                    continue
                it.setCheckState(state)
                jp = it.data(Qt.UserRole)
                if jp:
                    if checked:
                        self._checked_skirts.add(jp)
                    else:
                        self._checked_skirts.discard(jp)
        finally:
            self._updating_tables = False
        self._update_validation_state()

    def load_skirt_joints_from_viewport(self):
        sel_j = rig_cleanup_helper.collect_target_joints(include_children=True)
        if not sel_j:
            self._set_status(
                lang.Lang(
                    en="Select skirt joint(s) in the viewport or Outliner first.",
                    ja=u"対象にするスカートジョイントをビューポートまたはアウトライナーで選択してください。",
                ).output(),
                error=True,
            )
            return
        self._checked_skirts = set(sel_j)
        self._rebuild_chain_meta()
        self._populate_skirt_table()
        self._update_validation_state()
        self._set_status(
            lang.Lang(
                en="Checked {0} skirt joint(s) from viewport selection.",
                ja=u"ビューポート選択からスカートボーン {0} 本をチェックしました。",
            ).output().format(len(sel_j)),
            error=False,
        )

    def _populate_skirt_table(self):
        keyword = (self.skirt_filter_edit.text() or "").strip().lower()
        all_j = [e["joint_long"] for e in self._joint_entries]
        skirt_cands = set(collision_rig.detect_skirt_joint_candidates(all_joints=all_j))

        filtered = []
        for entry in self._joint_entries:
            if keyword:
                if (
                    keyword not in entry["joint_short"].lower()
                    and keyword not in entry["joint_long"].lower()
                ):
                    continue
            filtered.append(entry)

        # チェック済みおよびスカート候補を上部に並べて選びやすくする
        def _skirt_priority(entry):
            jp = entry["joint_long"]
            if jp in self._checked_skirts:
                return 0
            if jp in skirt_cands:
                return 1
            return 2

        filtered.sort(key=_skirt_priority)

        self._updating_tables = True
        try:
            self.skirt_table.setRowCount(len(filtered))
            for row, entry in enumerate(filtered):
                jp = entry["joint_long"]
                indent = "  " * min(int(entry.get("depth", 0)), 8)
                name_item = QTableWidgetItem(indent + entry["joint_short"])
                name_item.setFlags(name_item.flags() | Qt.ItemIsUserCheckable)
                name_item.setCheckState(Qt.Checked if jp in self._checked_skirts else Qt.Unchecked)
                name_item.setData(Qt.UserRole, jp)
                name_item.setToolTip(jp)

                c_info = self._chain_meta.get(jp)
                if c_info and int(c_info.get("chain_length", 1)) > 1:
                    c_txt = "{0} [{1}/{2}]".format(
                        c_info["chain_root_short"],
                        c_info["chain_step"],
                        c_info["chain_length"],
                    )
                    c_col = QColor(145, 220, 255)
                elif jp in skirt_cands:
                    c_txt = lang.Lang(en="Skirt", ja=u"スカート候補").output()
                    c_col = QColor(160, 210, 185)
                else:
                    c_txt = "-"
                    c_col = QColor(145, 150, 160)
                chain_item = QTableWidgetItem(c_txt)
                chain_item.setForeground(c_col)

                parent_item = QTableWidgetItem(entry.get("parent_short", ""))

                self.skirt_table.setItem(row, 0, name_item)
                self.skirt_table.setItem(row, 1, chain_item)
                self.skirt_table.setItem(row, 2, parent_item)
        finally:
            self._updating_tables = False

    def _populate_upleg_table(self):
        keyword = (self.upleg_filter_edit.text() or "").strip().lower()
        all_j = [e["joint_long"] for e in self._joint_entries]
        detected = collision_rig.detect_upleg_joint_candidates(all_joints=all_j)
        cand_left = set(detected["left_candidates"])
        cand_right = set(detected["right_candidates"])

        filtered = []
        for entry in self._joint_entries:
            if keyword:
                if (
                    keyword not in entry["joint_short"].lower()
                    and keyword not in entry["joint_long"].lower()
                ):
                    continue
            filtered.append(entry)

        def _row_priority(entry):
            jp = entry["joint_long"]
            if jp in self._checked_uplegs:
                return 0
            if jp in cand_left or jp in cand_right:
                return 1
            return 2

        filtered.sort(key=_row_priority)

        self._updating_tables = True
        try:
            self.upleg_table.setRowCount(len(filtered))
            for row, entry in enumerate(filtered):
                jp = entry["joint_long"]
                indent = "  " * min(int(entry.get("depth", 0)), 8)
                name_item = QTableWidgetItem(indent + entry["joint_short"])
                name_item.setFlags(name_item.flags() | Qt.ItemIsUserCheckable)
                name_item.setCheckState(Qt.Checked if jp in self._checked_uplegs else Qt.Unchecked)
                name_item.setData(Qt.UserRole, jp)
                name_item.setToolTip(jp)

                parent_item = QTableWidgetItem(entry.get("parent_short", ""))

                if jp == detected["left"]:
                    tag_txt = lang.Lang(en="Auto Left UpLeg", ja=u"自動候補 [左]").output()
                    tag_color = QColor(125, 225, 255)
                elif jp == detected["right"]:
                    tag_txt = lang.Lang(en="Auto Right UpLeg", ja=u"自動候補 [右]").output()
                    tag_color = QColor(255, 195, 130)
                elif jp in cand_left:
                    tag_txt = lang.Lang(en="Left Candidate", ja=u"左候補").output()
                    tag_color = QColor(150, 200, 220)
                elif jp in cand_right:
                    tag_txt = lang.Lang(en="Right Candidate", ja=u"右候補").output()
                    tag_color = QColor(225, 185, 150)
                else:
                    tag_txt = ""
                    tag_color = QColor(150, 155, 165)

                cand_item = QTableWidgetItem(tag_txt)
                cand_item.setForeground(tag_color)

                self.upleg_table.setItem(row, 0, name_item)
                self.upleg_table.setItem(row, 1, parent_item)
                self.upleg_table.setItem(row, 2, cand_item)
        finally:
            self._updating_tables = False

    def _on_skirt_item_changed(self, item):
        if self._updating_tables or item is None or item.column() != 0:
            return
        jp = item.data(Qt.UserRole)
        if not jp:
            return
        is_checked = item.checkState() == Qt.Checked
        if is_checked:
            self._checked_skirts.add(jp)
        else:
            self._checked_skirts.discard(jp)

        if self.skirt_chain_sync_chk.isChecked():
            desc = cmds.listRelatives(jp, allDescendents=True, type="joint", fullPath=True) or []
            if desc:
                sync_targets = set(desc)
                for m_jp in sync_targets:
                    if is_checked:
                        self._checked_skirts.add(m_jp)
                    else:
                        self._checked_skirts.discard(m_jp)
                self._updating_tables = True
                try:
                    state = Qt.Checked if is_checked else Qt.Unchecked
                    for r in range(self.skirt_table.rowCount()):
                        r_item = self.skirt_table.item(r, 0)
                        if r_item and r_item.data(Qt.UserRole) in sync_targets:
                            r_item.setCheckState(state)
                finally:
                    self._updating_tables = False

        self._update_validation_state()

    def _on_upleg_item_changed(self, item):
        if self._updating_tables or item is None or item.column() != 0:
            return
        jp = item.data(Qt.UserRole)
        if not jp:
            return
        if item.checkState() == Qt.Checked:
            self._checked_uplegs.add(jp)
        else:
            self._checked_uplegs.discard(jp)
        self._update_validation_state()

    def _on_skirt_double_clicked(self, item):
        if item is None:
            return
        row_item = self.skirt_table.item(item.row(), 0)
        jp = row_item.data(Qt.UserRole) if row_item else None
        if jp and cmds.objExists(jp):
            cmds.select(jp, replace=True)

    def _on_upleg_double_clicked(self, item):
        if item is None:
            return
        row_item = self.upleg_table.item(item.row(), 0)
        jp = row_item.data(Qt.UserRole) if row_item else None
        if jp and cmds.objExists(jp):
            cmds.select(jp, replace=True)

    def _update_validation_state(self):
        chains = core.group_joint_chains(list(self._checked_skirts))
        skirt_cnt = len(self._checked_skirts)
        has_skirt = len(chains) > 0

        self.skirt_header_label.setText(
            lang.Lang(
                en="Target Skirt Bones ({0} joints / {1} chains)",
                ja=u"対象スカートボーン ({0} 本 / {1} チェーン)",
            ).output().format(skirt_cnt, len(chains))
        )

        val = collision_rig.validate_left_right_upleg_selection(
            list(self._checked_uplegs),
            swap_lr=self._swap_lr,
        )

        if val["valid"] and has_skirt:
            l_short = val["left"].split("|")[-1]
            r_short = val["right"].split("|")[-1]
            self.upleg_validation_label.setText(
                lang.Lang(
                    en="Ready (offsetParentMatrix @ Frame 0) | Skirt: {0} bones ({1} chains) | Legs OK -> Left: {2} / Right: {3}",
                    ja=u"構築準備 OK（0F・offsetParentMatrix） ｜ スカート: {0} 本（{1} チェーン） ｜ 足ボーン: 左={2} ／ 右={3}",
                ).output().format(skirt_cnt, len(chains), l_short, r_short)
            )
            qt.change_button_color(self.upleg_validation_label, textColor=[175, 240, 185], bgColor=[38, 56, 44])
            self.swap_lr_but.setEnabled(True)
            self.build_but.setEnabled(True)
        else:
            msgs = []
            if not has_skirt:
                msgs.append(
                    lang.Lang(
                        en="Check target skirt bone(s) in the LEFT list",
                        ja=u"左リストで対象スカートボーンをチェックしてください",
                    ).output()
                )
            if not val["valid"]:
                msgs.append(
                    lang.Lang(
                        en="Check EXACTLY 2 leg bones (Left & Right) in the RIGHT list (currently: {0})",
                        ja=u"右リストで必ず左・右の 2 個をチェックしてください（現在: {0} 個）",
                    ).output().format(int(val.get("count", 0)))
                )
            self.upleg_validation_label.setText(" ｜ ".join(msgs))
            qt.change_button_color(self.upleg_validation_label, textColor=[255, 195, 125], bgColor=[62, 46, 38])
            self.swap_lr_but.setEnabled(bool(val["valid"]))
            self.build_but.setEnabled(False)

    def _update_remove_and_rbf_state(self):
        existing = collision_rig.list_existing_collision_nodes()
        has_rig = len(existing) > 0 or cmds.objExists(collision_rig.SWAY_ANIM_LAYER_NAME)
        self.remove_but.setEnabled(has_rig)
        if has_rig:
            self.remove_but.setText(
                lang.Lang(
                    en="Remove Collision Rig ({0})",
                    ja=u"構築済みノード解除 ({0})",
                ).output().format(len(existing))
            )
        else:
            self.remove_but.setText(
                lang.Lang(
                    en="Remove Collision Rig",
                    ja=u"構築済みノードを解除",
                ).output()
            )

        has_ctrl = cmds.objExists(collision_rig.COLLISION_CTRL_NAME)
        self.add_rbf_but.setEnabled(has_ctrl)

        poses = collision_rig.list_rbf_corrective_poses()
        self.rbf_pose_combo.clear()
        for p in poses:
            label = "{0} ({1} joints)".format(p.get("label", p.get("pose_id")), p.get("joint_count", 0))
            self.rbf_pose_combo.addItem(label, p.get("pose_id"))
        self.del_rbf_but.setEnabled(len(poses) > 0)

    def execute_build_collision_nodes(self):
        """左カラムのスカートボーン群と右カラムの左右足ボーン 2 本から offsetParentMatrix リグを構築する。"""
        val = collision_rig.validate_left_right_upleg_selection(
            list(self._checked_uplegs),
            swap_lr=self._swap_lr,
        )
        if not val["valid"] or not self._checked_skirts:
            self._set_status(
                lang.Lang(
                    en="Check skirt bone(s) on the left and exactly 2 thigh bones (Left & Right) on the right.",
                    ja=u"左リストでスカートボーン、右リストで左・右の 2 本をチェックしてから実行してください。",
                ).output(),
                error=True,
            )
            return

        with qt.undo_chunk("SIWE_BuildSkirtLegCollisionOPM"):
            try:
                res = collision_rig.build_skirt_leg_collision_nodes(
                    skirt_joints=sorted(self._checked_skirts),
                    left_upleg=val["left"],
                    right_upleg=val["right"],
                    push_strength=float(self.strength_spin.value()),
                    max_open_angle=float(self.max_angle_spin.value()),
                    start_angle_deg=float(self.start_angle_spin.value()),
                    second_joint_follow_ratio=float(self.second_follow_spin.value()),
                    create_sway_layer=self.create_sway_layer_chk.isChecked(),
                    replace_existing=True,
                    restore_original_frame=self.restore_frame_chk.isChecked(),
                )
            except Exception as exc:
                self._set_status(
                    lang.Lang(en="Collision rig build error: {0}", ja=u"めり込み回避ノード構築エラー: {0}").output().format(exc),
                    error=True,
                )
                return

        self._update_remove_and_rbf_state()
        sway_info = (" | SwayLayer: " + res["sway_layer"]) if res.get("sway_layer") else ""
        self._set_status(
            lang.Lang(
                en="Built offsetParentMatrix rig @ 0F | Chains: {0} | L: {1} / R: {2}{3}",
                ja=u"0F で offsetParentMatrix リグを構築完了 ｜ チェーン: {0} 本 ｜ 左: {1} ／ 右: {2}{3}",
            ).output().format(
                res["driven_chain_count"],
                res["left_upleg"].split("|")[-1],
                res["right_upleg"].split("|")[-1],
                sway_info,
            ),
            error=False,
        )

    def execute_add_rbf_pose(self):
        """届かない極端ポーズで手動調整したスカート回転をガウス RBF 補正として登録する。"""
        pose_name = (self.rbf_name_edit.text() or "").strip()
        radius = float(self.rbf_radius_spin.value())
        with qt.undo_chunk("SIWE_AddSkirtRbfPose"):
            try:
                entry = collision_rig.add_rbf_corrective_pose(pose_name=pose_name, radius=radius)
            except Exception as exc:
                self._set_status(
                    lang.Lang(en="RBF register error: {0}", ja=u"RBF 補正登録エラー: {0}").output().format(exc),
                    error=True,
                )
                return
        self.rbf_name_edit.clear()
        self._update_remove_and_rbf_state()
        self._set_status(
            lang.Lang(
                en="Registered RBF corrective pose '{0}' ({1} joint(s)).",
                ja=u"RBF 補正ポーズ「{0}」を登録しました（対象ボーン: {1} 本）。",
            ).output().format(entry["label"], entry["joint_count"]),
            error=False,
        )

    def execute_remove_rbf_pose(self):
        """選択中の RBF 補正ポーズを削除する。"""
        pose_id = self.rbf_pose_combo.currentData()
        if not pose_id:
            return
        with qt.undo_chunk("SIWE_RemoveSkirtRbfPose"):
            ok = collision_rig.remove_rbf_corrective_pose(pose_id)
        self._update_remove_and_rbf_state()
        if ok:
            self._set_status(
                lang.Lang(en="Removed RBF pose: {0}", ja=u"RBF 補正ポーズを削除しました: {0}").output().format(pose_id),
                error=False,
            )

    def execute_remove_collision_nodes(self):
        """構築済みのめり込み回避ノード・offsetParentMatrix 接続・RBF 補正・揺れレイヤーを安全に解除する。"""
        with qt.undo_chunk("SIWE_RemoveSkirtLegCollisionOPM"):
            try:
                res = collision_rig.remove_skirt_leg_collision_nodes(
                    restore_original_frame=self.restore_frame_chk.isChecked(),
                    remove_sway_layer=True,
                )
            except Exception as exc:
                self._set_status(
                    lang.Lang(en="Collision rig remove error: {0}", ja=u"解除エラー: {0}").output().format(exc),
                    error=True,
                )
                return

        self._update_remove_and_rbf_state()
        self._set_status(
            lang.Lang(
                en="Removed collision rig | Deleted nodes: {0} | Restored joints: {1}",
                ja=u"めり込み回避ノードを解除しました ｜ 削除ノード: {0} ｜ 復元ジョイント: {1}",
            ).output().format(res["removed_dg_nodes"], res["restored_joints"]),
            error=False,
        )

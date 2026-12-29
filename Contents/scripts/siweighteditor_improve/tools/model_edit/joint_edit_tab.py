# -*- coding: utf-8 -*-
"""ジョイント修正タブ（Radius・LRA リアルタイム修正・Freeze Transformations・単体ミラー・回転フリーズ・Orient Joint）の UI とハンドラ。"""

from maya import cmds
from maya import mel

from ... import lang
from ... import qt
from ...qt import *
from .. import rig_cleanup_helper
from .core import (
    _active_storage_dir as _get_storage_dir,
    _format_frame_value,
)

class JointEditTabMixin(object):
    """ジョイント修正タブの UI 構築とイベント処理を提供する Mixin。"""

    def _build_joint_orient_tab(self):
        outer = QWidget(self)
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        scroll.setWidget(tab)
        outer_layout.addWidget(scroll)

        # モデル / ボーン修正セッション連動状態バー
        session_row = QHBoxLayout()
        session_row.setContentsMargins(0, 0, 0, 0)
        session_row.setSpacing(6)

        self.jnt_session_label = QLabel("")
        self.jnt_session_label.setWordWrap(True)
        self.jnt_session_label.setMargin(5)
        qt.change_button_color(self.jnt_session_label, textColor=[210, 215, 225], bgColor=[46, 48, 54])
        session_row.addWidget(self.jnt_session_label, 1)

        self.jnt_session_jump_but = QPushButton(
            lang.Lang(en="Go to Model / Bone Edit", ja=u"モデル / ボーン修正へ").output()
        )
        self.jnt_session_jump_but.setMinimumHeight(26)
        self.jnt_session_jump_but.setVisible(False)
        self.jnt_session_jump_but.clicked.connect(
            lambda _checked=False: self.jump_to_tab_by_key("model_bone")
        )
        session_row.addWidget(self.jnt_session_jump_but, 0)
        layout.addLayout(session_row)
        self._jnt_session_state = "idle"

        # 対象範囲設定
        scope_row = QHBoxLayout()
        self.jnt_include_children_chk = QCheckBox(
            lang.Lang(
                en="Include child joints in hierarchy (for Inspect / Clean / Local Axes)",
                ja=u"選択ジョイントの子階層も含めて対象にする（診断・値整理・ローカル軸表示）",
            ).output()
        )
        self.jnt_include_children_chk.setChecked(True)
        scope_row.addWidget(self.jnt_include_children_chk)
        layout.addLayout(scope_row)

        # ビューポート選択ジョイントの表示サイズ（Radius）リアルタイム調整
        radius_box = QGroupBox(
            lang.Lang(
                en="Selected Joint Radius (Real-Time)",
                ja=u"選択ジョイントの大きさ調整（Radius リアルタイム反映）",
            ).output()
        )
        radius_layout = QVBoxLayout(radius_box)
        radius_layout.setContentsMargins(8, 6, 8, 6)
        radius_layout.setSpacing(4)

        radius_row = QHBoxLayout()
        radius_row.setSpacing(6)
        radius_row.addWidget(QLabel("Radius:"))

        self.jnt_radius_slider = QSlider(Qt.Horizontal, self)
        self.jnt_radius_slider.setRange(1, 1000)
        self.jnt_radius_slider.setValue(100)
        self.jnt_radius_slider.setToolTip(
            lang.Lang(
                en="Drag to adjust selected joint Radius in real time (0.01 - 10.00)",
                ja=u"ドラッグして選択中ジョイントの Radius をリアルタイム調整（0.01 ～ 10.00）",
            ).output()
        )
        self.jnt_radius_slider.sliderPressed.connect(self._on_radius_slider_pressed)
        self.jnt_radius_slider.valueChanged.connect(self._on_radius_slider_changed)
        self.jnt_radius_slider.sliderReleased.connect(self._on_radius_slider_released)
        radius_row.addWidget(self.jnt_radius_slider, 1)

        self.jnt_radius_spin = QDoubleSpinBox(self)
        self.jnt_radius_spin.setRange(0.01, 1000.0)
        self.jnt_radius_spin.setDecimals(2)
        self.jnt_radius_spin.setSingleStep(0.1)
        self.jnt_radius_spin.setValue(1.0)
        self.jnt_radius_spin.setMinimumWidth(78)
        self.jnt_radius_spin.setToolTip(
            lang.Lang(
                en="Enter exact Radius value for selected joint(s) in real time",
                ja=u"選択中ジョイントの Radius 値を数値入力でリアルタイム反映",
            ).output()
        )
        self.jnt_radius_spin.valueChanged.connect(self._on_radius_spin_changed)
        radius_row.addWidget(self.jnt_radius_spin, 0)

        self.jnt_radius_children_chk = QCheckBox(
            lang.Lang(en="Children", ja=u"子も含める").output()
        )
        self.jnt_radius_children_chk.setChecked(False)
        self.jnt_radius_children_chk.setToolTip(
            lang.Lang(
                en="Also adjust Radius of child joints under the viewport selection",
                ja=u"チェックすると選択ジョイント配下の子ジョイントにも Radius を一括適用します",
            ).output()
        )
        radius_row.addWidget(self.jnt_radius_children_chk, 0)

        self.jnt_radius_sync_but = QPushButton(
            lang.Lang(en="Sync", ja=u"取得").output()
        )
        self.jnt_radius_sync_but.setMaximumWidth(56)
        self.jnt_radius_sync_but.setToolTip(
            lang.Lang(
                en="Read current Radius from selected joint(s)",
                ja=u"現在選択中ジョイントの Radius 値を読み込みます",
            ).output()
        )
        self.jnt_radius_sync_but.clicked.connect(lambda: self._sync_radius_from_selection(show_status=True))
        radius_row.addWidget(self.jnt_radius_sync_but, 0)
        radius_layout.addLayout(radius_row)

        self.jnt_radius_info_label = QLabel(
            lang.Lang(
                en="Viewport Selection: No joint selected",
                ja=u"ビューポート選択: ジョイント未選択",
            ).output()
        )
        self.jnt_radius_info_label.setStyleSheet("color: #aeb6c4; font-size: 11px;")
        radius_layout.addWidget(self.jnt_radius_info_label)
        layout.addWidget(radius_box)

        # 選択ジョイントのローカル回転軸（LRA）リアルタイム修正（子ボーン不動）
        lra_box = QGroupBox(
            lang.Lang(
                en="Local Rotation Axes (LRA) Real-Time Adjustment (Children Fixed)",
                ja=u"選択ジョイントのローカル回転軸（LRA）リアルタイム修正（子ボーン固定）",
            ).output()
        )
        lra_layout = QVBoxLayout(lra_box)
        lra_layout.setContentsMargins(8, 6, 8, 6)
        lra_layout.setSpacing(5)

        lra_info_row = QHBoxLayout()
        lra_info_row.setSpacing(6)
        self.lra_target_label = QLabel(
            lang.Lang(
                en="Selected Joint: None",
                ja=u"対象ジョイント: 未選択",
            ).output()
        )
        self.lra_target_label.setStyleSheet("color: #aeb6c4; font-size: 11px;")
        lra_info_row.addWidget(self.lra_target_label, 1)

        self.lra_auto_show_chk = QCheckBox(
            lang.Lang(
                en="Auto-show LRA",
                ja=u"調整中にローカル軸を表示",
            ).output()
        )
        self.lra_auto_show_chk.setChecked(True)
        self.lra_auto_show_chk.setToolTip(
            lang.Lang(
                en="Automatically turn ON displayLocalAxis on selected joint(s) when adjusting rotation",
                ja=u"スライダーやボタンで調整する際、選択ジョイントのローカル回転軸（LRA）を自動で表示します",
            ).output()
        )
        lra_info_row.addWidget(self.lra_auto_show_chk, 0)
        lra_layout.addLayout(lra_info_row)

        # 現在の jointOrient XYZ 表示・直接入力行
        orient_abs_row = QHBoxLayout()
        orient_abs_row.setSpacing(4)
        orient_abs_row.addWidget(QLabel("Orient:"))
        self.lra_orient_spins = {}
        axis_colors = {"X": "#ff8585", "Y": "#85e885", "Z": "#85b8ff"}
        for ax in ("X", "Y", "Z"):
            ax_lbl = QLabel(ax)
            ax_lbl.setStyleSheet("color: {0}; font-weight: bold;".format(axis_colors[ax]))
            orient_abs_row.addWidget(ax_lbl)
            sp = QDoubleSpinBox(self)
            sp.setRange(-360.0, 360.0)
            sp.setDecimals(2)
            sp.setSingleStep(1.0)
            sp.setValue(0.0)
            sp.setMinimumWidth(68)
            sp.lineEdit().returnPressed.connect(self.apply_lra_direct_orient)
            self.lra_orient_spins[ax] = sp
            orient_abs_row.addWidget(sp)

        self.lra_orient_apply_but = QPushButton(
            lang.Lang(en="Set", ja=u"設定").output()
        )
        self.lra_orient_apply_but.setMaximumWidth(50)
        self.lra_orient_apply_but.setToolTip(
            lang.Lang(
                en="Apply exact jointOrient XYZ values while keeping child bones fixed",
                ja=u"入力した jointOrient XYZ 値を子ボーンの位置・回転を維持したまま反映します",
            ).output()
        )
        self.lra_orient_apply_but.clicked.connect(self.apply_lra_direct_orient)
        orient_abs_row.addWidget(self.lra_orient_apply_but)

        self.lra_orient_zero_but = QPushButton("0")
        self.lra_orient_zero_but.setMaximumWidth(30)
        self.lra_orient_zero_but.setToolTip(
            lang.Lang(
                en="Reset jointOrient to (0, 0, 0) while keeping child bones fixed",
                ja=u"子ボーンの位置・回転を維持したまま jointOrient を (0, 0, 0) に戻します",
            ).output()
        )
        self.lra_orient_zero_but.clicked.connect(self.reset_lra_orient_zero)
        orient_abs_row.addWidget(self.lra_orient_zero_but)
        lra_layout.addLayout(orient_abs_row)

        # X / Y / Z リアルタイム回転スライダー（相対 -180° ～ +180°）＋クイック角度ボタン
        self.lra_sliders = {}
        self.lra_delta_spins = {}
        lra_slider_grid = QGridLayout()
        lra_slider_grid.setSpacing(4)
        for row_idx, ax in enumerate(("X", "Y", "Z")):
            lbl = QLabel(u"{0}:".format(ax))
            lbl.setStyleSheet("color: {0}; font-weight: bold;".format(axis_colors[ax]))
            lra_slider_grid.addWidget(lbl, row_idx, 0)

            sld = QSlider(Qt.Horizontal, self)
            sld.setRange(-1800, 1800)
            sld.setValue(0)
            sld.setTickPosition(QSlider.NoTicks)
            sld.setToolTip(
                lang.Lang(
                    en="Drag to rotate local {0} axis (-180 to +180 deg) without moving or rotating child bones",
                    ja=u"ドラッグでローカル {0} 軸をリアルタイム回転（-180° ～ +180°・子ボーンは不動）",
                ).output().format(ax)
            )
            sld.sliderPressed.connect(self._on_lra_slider_pressed)
            sld.valueChanged.connect(lambda val, a=ax: self._on_lra_slider_changed(a, val))
            sld.sliderReleased.connect(self._on_lra_slider_released)
            self.lra_sliders[ax] = sld
            lra_slider_grid.addWidget(sld, row_idx, 1)

            dsp = QDoubleSpinBox(self)
            dsp.setRange(-360.0, 360.0)
            dsp.setDecimals(1)
            dsp.setSingleStep(5.0)
            dsp.setSuffix(u"°")
            dsp.setValue(0.0)
            dsp.setMinimumWidth(68)
            dsp.setToolTip(
                lang.Lang(
                    en="Enter relative rotation angle around local {0} axis and press Enter (or Apply)",
                    ja=u"ローカル {0} 軸周りの相対回転角を入力して Enter（または角度適用）で反映",
                ).output().format(ax)
            )
            dsp.lineEdit().returnPressed.connect(self.apply_lra_spin_delta)
            self.lra_delta_spins[ax] = dsp
            lra_slider_grid.addWidget(dsp, row_idx, 2)

            for col_offset, deg in enumerate((-90, -45, 45, 90, 180)):
                sign_txt = "+{0}".format(deg) if deg > 0 else str(deg)
                qbtn = QPushButton(u"{0}°".format(sign_txt))
                qbtn.setMaximumWidth(40)
                qbtn.setMaximumHeight(22)
                qbtn.clicked.connect(lambda _=False, a=ax, d=deg: self.run_tweak_orient(a, d))
                lra_slider_grid.addWidget(qbtn, row_idx, 3 + col_offset)
        lra_layout.addLayout(lra_slider_grid)

        # LRA 補助アクション行
        lra_btn_row = QHBoxLayout()
        lra_btn_row.setSpacing(4)

        self.lra_apply_delta_but = QPushButton(
            lang.Lang(en="Apply Angles", ja=u"角度適用").output()
        )
        self.lra_apply_delta_but.setMaximumHeight(26)
        self.lra_apply_delta_but.clicked.connect(self.apply_lra_spin_delta)
        lra_btn_row.addWidget(self.lra_apply_delta_but)

        self.lra_sel_vis_but = QPushButton(
            lang.Lang(en="Toggle Sel LRA", ja=u"選択の LRA 表示").output()
        )
        self.lra_sel_vis_but.setMaximumHeight(26)
        self.lra_sel_vis_but.setToolTip(
            lang.Lang(
                en="Toggle Local Rotation Axes display on selected joint(s) only",
                ja=u"選択中ジョイントのみのローカル回転軸（LRA）表示を切り替えます",
            ).output()
        )
        self.lra_sel_vis_but.clicked.connect(self.run_toggle_selected_lra_only)
        lra_btn_row.addWidget(self.lra_sel_vis_but)

        self.lra_rotate_tool_but = QPushButton(
            lang.Lang(en="LRA Rotate Tool", ja=u"LRA 回転ツール切替").output()
        )
        self.lra_rotate_tool_but.setMaximumHeight(26)
        self.lra_rotate_tool_but.setToolTip(
            lang.Lang(
                en="Toggle Maya Component Mode + Local Rotation Axes + Rotate Tool for direct viewport LRA rotation",
                ja=u"Maya 標準の Local Rotation Axes 選択＋回転ツールへ切り替え、ビューポート上で直接 LRA を回せます（再クリックでオブジェクトモードへ復帰）",
            ).output()
        )
        self.lra_rotate_tool_but.clicked.connect(self.run_toggle_lra_rotate_tool)
        lra_btn_row.addWidget(self.lra_rotate_tool_but)
        lra_layout.addLayout(lra_btn_row)

        # Freeze Transformations（Rotate / Joint orient を選択して子ボーン不動のままフリーズ）
        lra_freeze_row = QHBoxLayout()
        lra_freeze_row.setSpacing(6)
        lra_freeze_row.addWidget(QLabel("Freeze Transformations:"))

        self.lra_freeze_rot_chk = QCheckBox("Rotate")
        self.lra_freeze_rot_chk.setChecked(True)
        self.lra_freeze_rot_chk.setToolTip(
            lang.Lang(
                en="Freeze Rotate / rotateAxis into jointOrient and reset Rotate to (0, 0, 0)",
                ja=u"現在の Rotate および LRA（rotateAxis）を jointOrient へ焼き込んで 0 にします（Joint orient と同時 ON で両方 0 化）",
            ).output()
        )
        lra_freeze_row.addWidget(self.lra_freeze_rot_chk)

        self.lra_freeze_jo_chk = QCheckBox("Joint orient")
        self.lra_freeze_jo_chk.setChecked(False)
        self.lra_freeze_jo_chk.setToolTip(
            lang.Lang(
                en="Freeze jointOrient to (0, 0, 0) while keeping child bones fixed",
                ja=u"子ボーンの位置・回転を保ったまま jointOrient を (0, 0, 0) へフリーズします",
            ).output()
        )
        lra_freeze_row.addWidget(self.lra_freeze_jo_chk)

        self.lra_freeze_exec_but = QPushButton(
            lang.Lang(en="Freeze Transformations", ja=u"Freeze Transformations を実行").output()
        )
        self.lra_freeze_exec_but.setMaximumHeight(26)
        self.lra_freeze_exec_but.clicked.connect(self.run_lra_freeze_transformations)
        lra_freeze_row.addWidget(self.lra_freeze_exec_but, 1)
        lra_layout.addLayout(lra_freeze_row)
        layout.addWidget(lra_box)

        # 選択ボーンのみのミラージョイント（子ボーン非複製・不動）
        mirror_jnt_box = QGroupBox(
            lang.Lang(
                en="Mirror Selected Joint(s) Only (No Child Duplication / Children Fixed)",
                ja=u"選択ボーンのみのミラージョイント（子階層は複製・回転しない）",
            ).output()
        )
        mirror_jnt_layout = QVBoxLayout(mirror_jnt_box)
        mirror_jnt_layout.setContentsMargins(8, 6, 8, 6)
        mirror_jnt_layout.setSpacing(5)

        mj_row1 = QHBoxLayout()
        mj_row1.setSpacing(6)
        mj_row1.addWidget(QLabel(lang.Lang(en="Mirror Across:", ja=u"対称面:").output()))
        self.mj_plane_combo = QComboBox(self)
        self.mj_plane_combo.addItem(lang.Lang(en="YZ (Left <-> Right)", ja=u"YZ（左右 X 反転）").output(), "YZ")
        self.mj_plane_combo.addItem(lang.Lang(en="XY (Front <-> Back)", ja=u"XY（前後 Z 反転）").output(), "XY")
        self.mj_plane_combo.addItem(lang.Lang(en="XZ (Top <-> Bottom)", ja=u"XZ（上下 Y 反転）").output(), "XZ")
        mj_row1.addWidget(self.mj_plane_combo, 1)

        mj_row1.addWidget(QLabel(lang.Lang(en="Function:", ja=u"ミラー方式:").output()))
        self.mj_func_combo = QComboBox(self)
        self.mj_func_combo.addItem(lang.Lang(en="Behavior", ja=u"Behavior（動作ミラー）").output(), "behavior")
        self.mj_func_combo.addItem(lang.Lang(en="Orientation", ja=u"Orientation（向きミラー）").output(), "orientation")
        mj_row1.addWidget(self.mj_func_combo, 1)
        mirror_jnt_layout.addLayout(mj_row1)

        mj_row2 = QHBoxLayout()
        mj_row2.setSpacing(6)
        mj_row2.addWidget(QLabel(lang.Lang(en="Search:", ja=u"検索:").output()))
        self.mj_search_edit = QLineEdit(self)
        self.mj_search_edit.setPlaceholderText(
            lang.Lang(en="Auto (Left/Right, L_/R_)", ja=u"空欄=自動 (Left/Right, L_/R_ 等)").output()
        )
        mj_row2.addWidget(self.mj_search_edit, 1)

        mj_row2.addWidget(QLabel(lang.Lang(en="Replace:", ja=u"置換:").output()))
        self.mj_replace_edit = QLineEdit(self)
        self.mj_replace_edit.setPlaceholderText(
            lang.Lang(en="Auto", ja=u"空欄=自動").output()
        )
        mj_row2.addWidget(self.mj_replace_edit, 1)
        mirror_jnt_layout.addLayout(mj_row2)

        mj_opt_row = QHBoxLayout()
        mj_opt_row.setSpacing(10)
        self.mj_update_existing_chk = QCheckBox(
            lang.Lang(
                en="Update existing opposite bone (keeps children & keyframes)",
                ja=u"既存の反対側ボーンへ反映（子ボーン不動・キー保存＆再書込）",
            ).output()
        )
        self.mj_update_existing_chk.setChecked(True)
        self.mj_update_existing_chk.setToolTip(
            lang.Lang(
                en="If opposite bone already exists, saves its keyframes (and direct children's), updates only that bone without moving children, then writes the keyframes back. If not found, creates a single mirrored joint.",
                ja=u"反対側ボーンが既に存在する場合、設定されているキーフレームを一時保存した上でそのボーンのみミラー更新（子ボーンは不動）し、完了後にキーフレームを再度書き込みます。存在しない場合は単体ボーンを新規作成します。",
            ).output()
        )
        mj_opt_row.addWidget(self.mj_update_existing_chk)

        self.mj_pos_chk = QCheckBox(lang.Lang(en="Position", ja=u"位置").output())
        self.mj_pos_chk.setChecked(True)
        mj_opt_row.addWidget(self.mj_pos_chk)

        self.mj_orient_chk = QCheckBox(lang.Lang(en="Orient", ja=u"回転(Orient)").output())
        self.mj_orient_chk.setChecked(True)
        mj_opt_row.addWidget(self.mj_orient_chk)
        mj_opt_row.addStretch(1)
        mirror_jnt_layout.addLayout(mj_opt_row)

        mj_child_row = QHBoxLayout()
        mj_child_row.setSpacing(6)
        self.mj_children_chk = QCheckBox(
            lang.Lang(
                en="Include child bones (mirror from selected bone down to children)",
                ja=u"子ボーンもミラー対象に含める（選択ボーンから子階層へ）",
            ).output()
        )
        self.mj_children_chk.setChecked(False)
        self.mj_children_chk.setToolTip(
            lang.Lang(
                en="OFF: Mirrors only the selected joint(s). ON: Mirrors the selected joint(s) and all descendant child joints in parent-to-child order.",
                ja=u"OFF：選択しているボーンのみミラーします。ON：選択ボーンを起点に配下の子ボーンすべてを親から子の順で連続ミラージョイントします。",
            ).output()
        )
        self.mj_children_chk.toggled.connect(self._on_mj_children_toggled)
        mj_child_row.addWidget(self.mj_children_chk)
        mj_child_row.addStretch(1)
        mirror_jnt_layout.addLayout(mj_child_row)

        self.exec_mirror_jnt_but = QPushButton(
            lang.Lang(
                en="Mirror Selected Joint(s) Only",
                ja=u"選択ボーンのみミラージョイントを実行",
            ).output()
        )
        self.exec_mirror_jnt_but.setMinimumHeight(28)
        self.exec_mirror_jnt_but.clicked.connect(self.run_mirror_selected_joints_only)
        mirror_jnt_layout.addWidget(self.exec_mirror_jnt_but)
        layout.addWidget(mirror_jnt_box)

        # 選択ボーン回転フリーズ（子ボーン含めキー退避＆書き戻し・0F=0 / 0F以降そのまま復元）
        freeze_rot_box = QGroupBox(
            lang.Lang(
                en="Freeze Selected Bone Rotation (Preserve Keyframes of Selected & Child Bones)",
                ja=u"選択ボーンの回転 XYZ フリーズ（子ボーン含めキー保存＆書き戻し）",
            ).output()
        )
        freeze_rot_layout = QVBoxLayout(freeze_rot_box)
        freeze_rot_layout.setContentsMargins(8, 6, 8, 6)
        freeze_rot_layout.setSpacing(5)

        freeze_rot_guide = QLabel(
            lang.Lang(
                en=(
                    "Bakes current Rotate XYZ of selected bone(s) into jointOrient and resets Rotate to (0, 0, 0).\n"
                    "Saves and restores keyframes of both selected and child bones (Base Frame -> 0, frames after Base Frame kept verbatim)."
                ),
                ja=(
                    u"選択ボーンの現在の回転 XYZ を jointOrient へ焼き込んで 0 へ戻します。\n"
                    u"選択ボーンと子ボーンのキーフレームを退避・書き戻し、基準フレーム（0F）は 0、0F 以降の値はそのまま復元します。"
                ),
            ).output()
        )
        freeze_rot_guide.setWordWrap(True)
        qt.change_button_color(freeze_rot_guide, textColor=[215, 222, 232], bgColor=[48, 50, 56])
        freeze_rot_guide.setMargin(5)
        freeze_rot_layout.addWidget(freeze_rot_guide)

        freeze_rot_opt_row = QHBoxLayout()
        freeze_rot_opt_row.setSpacing(8)
        freeze_rot_opt_row.addWidget(
            QLabel(lang.Lang(en="Base Frame (A-Pose):", ja=u"基準フレーム（Aポーズ）:").output())
        )
        self.freeze_rot_base_frame_spin = QSpinBox(self)
        self.freeze_rot_base_frame_spin.setRange(-100000, 100000)
        self.freeze_rot_base_frame_spin.setValue(0)
        self.freeze_rot_base_frame_spin.setMaximumWidth(72)
        self.freeze_rot_base_frame_spin.setToolTip(
            lang.Lang(
                en="Frame to freeze Rotate XYZ to (0, 0, 0). Keyframes on other frames are restored verbatim.",
                ja=u"回転 XYZ を (0, 0, 0) にフリーズする基準フレーム（デフォルト: 0）。これ以外のフレームのキー値はそのまま復元されます。",
            ).output()
        )
        freeze_rot_opt_row.addWidget(self.freeze_rot_base_frame_spin)

        self.freeze_rot_children_chk = QCheckBox(
            lang.Lang(
                en="Also freeze rotation of child bones (child keyframes are always preserved)",
                ja=u"子ボーンも回転フリーズ対象に含める（OFF でも子キーは常に保存＆復元）",
            ).output()
        )
        self.freeze_rot_children_chk.setChecked(False)
        freeze_rot_opt_row.addWidget(self.freeze_rot_children_chk)
        freeze_rot_opt_row.addStretch(1)
        freeze_rot_layout.addLayout(freeze_rot_opt_row)

        self.exec_freeze_rot_keep_keys_but = QPushButton(
            lang.Lang(
                en="Freeze Selected Bone Rotate -> 0 (Save & Restore Keys)",
                ja=u"選択ボーンの回転をフリーズして 0 に戻す（子含めキー保存＆書き戻し）",
            ).output()
        )
        self.exec_freeze_rot_keep_keys_but.setMinimumHeight(28)
        self.exec_freeze_rot_keep_keys_but.clicked.connect(self.run_freeze_selected_bone_rot_keep_keys)
        freeze_rot_layout.addWidget(self.exec_freeze_rot_keep_keys_but)
        layout.addWidget(freeze_rot_box)

        # Orient Joint Options（画像準拠）
        orient_box = QGroupBox(
            lang.Lang(en="Orient Joint Options", ja=u"Orient Joint 設定（ジョイントの方向付け）").output()
        )
        orient_layout = QVBoxLayout(orient_box)
        orient_layout.setSpacing(5)

        self.oj_world_chk = QCheckBox(
            lang.Lang(en="Orient Joint to World", ja=u"Orient Joint to World（ワールド軸に揃える）").output()
        )
        self.oj_world_chk.setChecked(False)
        self.oj_world_chk.toggled.connect(self._update_orient_controls_enabled)
        orient_layout.addWidget(self.oj_world_chk)

        axis_grid = QGridLayout()
        axis_grid.setSpacing(4)

        # Primary Axis
        axis_grid.addWidget(QLabel(lang.Lang(en="Primary Axis:", ja=u"主軸 (Primary Axis):").output()), 0, 0)
        self.primary_group = QButtonGroup(self)
        self.primary_radios = {}
        for col, ax in enumerate(("X", "Y", "Z"), start=1):
            rb = QRadioButton(ax)
            if ax == "X":
                rb.setChecked(True)
            rb.toggled.connect(self._on_primary_axis_changed)
            self.primary_group.addButton(rb)
            self.primary_radios[ax] = rb
            axis_grid.addWidget(rb, 0, col)

        # Secondary Axis
        axis_grid.addWidget(QLabel(lang.Lang(en="Secondary Axis:", ja=u"副軸 (Secondary Axis):").output()), 1, 0)
        self.secondary_group = QButtonGroup(self)
        self.secondary_radios = {}
        for col, ax in enumerate(("X", "Y", "Z", "None"), start=1):
            label_ax = lang.Lang(en="None", ja=u"なし").output() if ax == "None" else ax
            rb = QRadioButton(label_ax)
            if ax == "Y":
                rb.setChecked(True)
            rb.toggled.connect(self._on_secondary_axis_changed)
            self.secondary_group.addButton(rb)
            self.secondary_radios[ax] = rb
            axis_grid.addWidget(rb, 1, col)

        # Secondary Axis World Orientation
        axis_grid.addWidget(
            QLabel(
                lang.Lang(
                    en="Secondary Axis World Orientation:",
                    ja=u"副軸のワールド方向 (Secondary World):",
                ).output()
            ),
            2,
            0,
        )
        self.world_axis_group = QButtonGroup(self)
        self.world_axis_radios = {}
        for col, ax in enumerate(("X", "Y", "Z"), start=1):
            rb = QRadioButton(ax)
            if ax == "Z":
                rb.setChecked(True)
            self.world_axis_group.addButton(rb)
            self.world_axis_radios[ax] = rb
            axis_grid.addWidget(rb, 2, col)

        self.world_sign_combo = QComboBox(self)
        self.world_sign_combo.addItem("+")
        self.world_sign_combo.addItem("-")
        self.world_sign_combo.setCurrentIndex(1)
        self.world_sign_combo.setMaximumWidth(54)
        axis_grid.addWidget(self.world_sign_combo, 2, 4)

        self._orient_axis_widgets = (
            list(self.primary_radios.values())
            + list(self.secondary_radios.values())
            + list(self.world_axis_radios.values())
            + [self.world_sign_combo]
        )
        orient_layout.addLayout(axis_grid)

        self.oj_children_chk = QCheckBox(
            lang.Lang(
                en="Orient children of selected joints",
                ja=u"子ジョイントも方向付け (Orient children of selected joints)",
            ).output()
        )
        self.oj_children_chk.setChecked(True)
        orient_layout.addWidget(self.oj_children_chk)

        self.oj_scale_chk = QCheckBox(
            lang.Lang(
                en="Reorient the local scale axes",
                ja=u"ローカルスケール軸も再方向付け (Reorient local scale axes)",
            ).output()
        )
        self.oj_scale_chk.setChecked(True)
        orient_layout.addWidget(self.oj_scale_chk)

        self.oj_zero_end_chk = QCheckBox(
            lang.Lang(
                en="Zero jointOrient on end (leaf) joints to match parent",
                ja=u"末端（エンド）ジョイントの jointOrient を 0 に揃える（親の向きに一致）",
            ).output()
        )
        self.oj_zero_end_chk.setChecked(True)
        orient_layout.addWidget(self.oj_zero_end_chk)

        oj_btn_row = QHBoxLayout()
        self.exec_oj_but = QPushButton(
            lang.Lang(en="Apply Orient Joint", ja=u"Orient Joint を実行").output()
        )
        self.exec_oj_but.setMinimumHeight(28)
        self.exec_oj_but.clicked.connect(self.run_orient_joints)
        oj_btn_row.addWidget(self.exec_oj_but, 2)

        self.toggle_lra_but = QPushButton(
            lang.Lang(en="Toggle Local Axes Visibility", ja=u"ローカル軸表示を切替").output()
        )
        self.toggle_lra_but.setMinimumHeight(28)
        self.toggle_lra_but.clicked.connect(self.run_toggle_local_axes)
        oj_btn_row.addWidget(self.toggle_lra_but, 1)
        orient_layout.addLayout(oj_btn_row)
        layout.addWidget(orient_box)

        layout.addStretch(1)
        return outer

    def _install_radius_selection_job(self):
        """ビューポート選択変更時に選択ジョイントの Radius 値を自動同期する scriptJob を登録する。"""
        self._remove_radius_selection_job()
        try:
            self._radius_script_job_id = cmds.scriptJob(
                event=["SelectionChanged", self._on_viewport_selection_changed_for_radius],
                protected=True,
            )
        except Exception:
            self._radius_script_job_id = None

    def _remove_radius_selection_job(self):
        """登録済みの選択監視 scriptJob を安全に解除する。"""
        job_id = getattr(self, "_radius_script_job_id", None)
        if job_id is not None:
            try:
                if cmds.scriptJob(exists=job_id):
                    cmds.scriptJob(kill=job_id, force=True)
            except Exception:
                pass
            self._radius_script_job_id = None

    def _on_viewport_selection_changed_for_radius(self):
        """Maya の SelectionChanged 通知を受けて Radius / LRA UI を現在選択へ同期する。"""
        if getattr(self, "_batch_running", False) or self._radius_undo_open or self._lra_undo_open:
            return
        self._lra_skinned_warned_joints.clear()
        try:
            self._sync_radius_from_selection(show_status=False)
        except Exception:
            pass
        try:
            self._sync_lra_from_selection(show_status=False)
        except Exception:
            pass
        try:
            self._update_joint_session_banner()
        except Exception:
            pass

    def _update_joint_session_banner(self):
        """選択ジョイントのバインド状態とモデル / ボーン修正の修正中状態に応じて上部連動バーを更新する。"""
        if not hasattr(self, "jnt_session_label") or not hasattr(self, "jnt_session_jump_but"):
            return
        shiboken_mod = getattr(qt, "shiboken", None)
        if shiboken_mod is not None and hasattr(shiboken_mod, "isValid"):
            if (not shiboken_mod.isValid(self)) or (not shiboken_mod.isValid(self.jnt_session_label)):
                return

        records = getattr(self, "_records", None) or []
        editing_count = sum(1 for rec in records if rec.get("status") == "editing")
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        active_skins = rig_cleanup_helper.find_skin_clusters_for_joints(sel_joints) if sel_joints else []

        if active_skins:
            self._jnt_session_state = "bound"
            self.jnt_session_label.setText(
                lang.Lang(
                    en="Bound ({0} skinCluster): Recommend unbinding via 'Model / Bone Edit' (Step 1) first.",
                    ja=u"バインド中（{0} スキン接続）：先に「モデル / ボーン修正」のステップ 1 で解除することを推奨します。",
                ).output().format(len(active_skins))
            )
            qt.change_button_color(self.jnt_session_label, textColor=[255, 210, 155], bgColor=[68, 48, 36])
            self.jnt_session_jump_but.setText(
                lang.Lang(en="Open Step 1 (Unbind)", ja=u"モデル / ボーン修正へ移動").output()
            )
            qt.change_button_color(self.jnt_session_jump_but, textColor=[255, 255, 255], bgColor=[168, 104, 46])
            self.jnt_session_jump_but.setVisible(True)
        elif editing_count > 0:
            self._jnt_session_state = "editing"
            self.jnt_session_label.setText(
                lang.Lang(
                    en="Editing ({0} mesh(es) unbound): Adjust joints here, then return to Step 2 to restore weights.",
                    ja=u"修正中（{0} 件解除済）：ジョイント調整後、ステップ 2 で再バインド＆ウェイト復元してください。",
                ).output().format(editing_count)
            )
            qt.change_button_color(self.jnt_session_label, textColor=[170, 225, 255], bgColor=[38, 54, 70])
            self.jnt_session_jump_but.setText(
                lang.Lang(en="Back to Step 2 (Restore)", ja=u"ステップ 2（復元）へ戻る").output()
            )
            qt.change_button_color(self.jnt_session_jump_but, textColor=[255, 255, 255], bgColor=[54, 114, 166])
            self.jnt_session_jump_but.setVisible(True)
        elif sel_joints:
            self._jnt_session_state = "unbound"
            self.jnt_session_label.setText(
                lang.Lang(
                    en="Unbound ({0} joint(s) selected): Ready for direct joint adjustment before skinning.",
                    ja=u"未バインド（{0} 本選択）：スキニング前としてこのままジョイント修正を実行できます。",
                ).output().format(len(sel_joints))
            )
            qt.change_button_color(self.jnt_session_label, textColor=[165, 235, 175], bgColor=[40, 54, 44])
            self.jnt_session_jump_but.setVisible(False)
        else:
            self._jnt_session_state = "idle"
            self.jnt_session_label.setText(
                lang.Lang(
                    en="Select joint(s): Adjust directly before skinning, or link with 'Model / Bone Edit' when bound.",
                    ja=u"ジョイントを選択してください（スキニング前はそのまま修正可／バインド後はモデル / ボーン修正と連携）。",
                ).output()
            )
            qt.change_button_color(self.jnt_session_label, textColor=[205, 210, 220], bgColor=[46, 48, 54])
            self.jnt_session_jump_but.setVisible(False)

    def _get_radius_target_joints(self):
        """Radius 調整の対象となるビューポート選択ジョイント一覧を返す。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            return []
        if hasattr(self, "jnt_radius_children_chk") and self.jnt_radius_children_chk.isChecked():
            return rig_cleanup_helper.collect_target_joints(include_children=True)
        return sel_joints

    def _sync_radius_from_selection(self, show_status=False):
        """現在ビューポートで選択中のジョイントから Radius 値を読み取り UI へ反映する。"""
        if not hasattr(self, "jnt_radius_spin"):
            return
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self.jnt_radius_info_label.setText(
                lang.Lang(
                    en="Viewport Selection: No joint selected",
                    ja=u"ビューポート選択: ジョイント未選択",
                ).output()
            )
            if show_status:
                self._set_status(
                    lang.Lang(
                        en="Select one or more joints in the viewport first.",
                        ja=u"Radius を取得するジョイントをビューポートで選択してください。",
                    ).output(),
                    error=True,
                )
            return

        radii = []
        for jnt in sel_joints:
            if cmds.attributeQuery("radius", node=jnt, exists=True):
                try:
                    radii.append(float(cmds.getAttr(jnt + ".radius")))
                except Exception:
                    pass
        if not radii:
            return

        val = max(0.01, min(1000.0, radii[0]))
        is_mixed = any(abs(r - radii[0]) > 1e-4 for r in radii[1:])

        self._radius_syncing = True
        try:
            self.jnt_radius_spin.setValue(val)
            slider_val = int(round(max(0.01, min(10.0, val)) * 100.0))
            self.jnt_radius_slider.setValue(slider_val)
        finally:
            self._radius_syncing = False

        head = sel_joints[0].split("|")[-1]
        if len(sel_joints) == 1:
            info_txt = lang.Lang(
                en="Viewport Selection: {0} (Radius: {1:.2f})",
                ja=u"ビューポート選択: {0}（Radius: {1:.2f}）",
            ).output().format(head, val)
        else:
            mixed_tag = lang.Lang(en="mixed", ja=u"混在").output() if is_mixed else "{0:.2f}".format(val)
            info_txt = lang.Lang(
                en="Viewport Selection: {0} joints ({1} ... | Radius: {2})",
                ja=u"ビューポート選択: {0} 本（{1} ほか ｜ Radius: {2}）",
            ).output().format(len(sel_joints), head, mixed_tag)
        self.jnt_radius_info_label.setText(info_txt)

        if show_status:
            self._set_status(info_txt, error=False)

    def _apply_radius_to_selection(self, radius_value):
        """指定した Radius 値をビューポート選択ジョイントへリアルタイム反映する。"""
        joints = self._get_radius_target_joints()
        if not joints:
            self.jnt_radius_info_label.setText(
                lang.Lang(
                    en="Viewport Selection: No joint selected",
                    ja=u"ビューポート選択: ジョイント未選択",
                ).output()
            )
            return

        val = max(0.01, float(radius_value))
        updated = 0
        for jnt in joints:
            if not cmds.objExists(jnt):
                continue
            attr = jnt + ".radius"
            try:
                if cmds.getAttr(attr, settable=True):
                    cmds.setAttr(attr, val)
                    updated += 1
            except Exception:
                pass

        head = joints[0].split("|")[-1]
        if len(joints) == 1:
            self.jnt_radius_info_label.setText(
                lang.Lang(
                    en="Adjusted: {0} -> Radius {1:.2f}",
                    ja=u"適用中: {0} → Radius {1:.2f}",
                ).output().format(head, val)
            )
        else:
            self.jnt_radius_info_label.setText(
                lang.Lang(
                    en="Adjusted: {0} joint(s) -> Radius {1:.2f}",
                    ja=u"適用中: {0} 本のジョイント → Radius {1:.2f}",
                ).output().format(updated, val)
            )

    def _on_radius_slider_pressed(self):
        """スライダードラッグ開始時に 1 つの Undo チャンクを開く。"""
        if not self._radius_undo_open:
            try:
                cmds.undoInfo(openChunk=True, chunkName="SIWE_JointRadius")
                self._radius_undo_open = True
            except Exception:
                self._radius_undo_open = False

    def _on_radius_slider_changed(self, int_val):
        """スライダー移動に応じて数値入力とビューポート選択ジョイントの Radius をリアルタイム更新する。"""
        if self._radius_syncing:
            return
        val = max(0.01, float(int_val) / 100.0)
        self._radius_syncing = True
        try:
            self.jnt_radius_spin.setValue(val)
        finally:
            self._radius_syncing = False
        if self._radius_undo_open:
            self._apply_radius_to_selection(val)
        else:
            with qt.undo_chunk("SIWE_JointRadius"):
                self._apply_radius_to_selection(val)

    def _on_radius_slider_released(self):
        """スライダードラッグ終了時に Undo チャンクを閉じる。"""
        if self._radius_undo_open:
            try:
                cmds.undoInfo(closeChunk=True)
            except Exception:
                pass
            self._radius_undo_open = False

    def _on_radius_spin_changed(self, val):
        """数値入力変更に応じてスライダーと選択ジョイントの Radius をリアルタイム更新する。"""
        if self._radius_syncing:
            return
        self._radius_syncing = True
        try:
            slider_val = int(round(max(0.01, min(10.0, float(val))) * 100.0))
            self.jnt_radius_slider.setValue(slider_val)
        finally:
            self._radius_syncing = False

        if self._radius_undo_open:
            self._apply_radius_to_selection(val)
        else:
            cmds.undoInfo(openChunk=True, chunkName="SIWE_JointRadius")
            try:
                self._apply_radius_to_selection(val)
            finally:
                cmds.undoInfo(closeChunk=True)

    def _update_orient_controls_enabled(self, world_checked):
        for widget in self._orient_axis_widgets:
            widget.setEnabled(not world_checked)
        self.oj_zero_end_chk.setEnabled(not world_checked)

    def _get_selected_axis(self, radio_dict, default_val):
        for key, rb in radio_dict.items():
            if rb.isChecked():
                return key
        return default_val

    def _on_primary_axis_changed(self):
        p_ax = self._get_selected_axis(self.primary_radios, "X")
        s_ax = self._get_selected_axis(self.secondary_radios, "Y")
        if p_ax == s_ax:
            # 主軸と副軸が重複しないよう自動で別軸へ切り替える
            for candidate in ("Y", "Z", "X"):
                if candidate != p_ax:
                    self.secondary_radios[candidate].setChecked(True)
                    break

    def _on_secondary_axis_changed(self):
        s_ax = self._get_selected_axis(self.secondary_radios, "Y")
        world_enabled = (not self.oj_world_chk.isChecked()) and (s_ax != "None")
        for rb in self.world_axis_radios.values():
            rb.setEnabled(world_enabled)
        self.world_sign_combo.setEnabled(world_enabled)

        p_ax = self._get_selected_axis(self.primary_radios, "X")
        if s_ax == p_ax and s_ax != "None":
            for candidate in ("X", "Y", "Z"):
                if candidate != s_ax:
                    self.primary_radios[candidate].setChecked(True)
                    break

    def run_orient_joints(self):
        """Orient Joint Options 準拠の設定で選択ジョイントへ方向付けを実行する。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(en="Select one or more joints to orient.", ja=u"Orient Joint を適用するジョイントを選択してください。").output(),
                error=True,
            )
            return

        orient_children = self.oj_children_chk.isChecked()
        check_joints = rig_cleanup_helper.collect_target_joints(include_children=orient_children)
        if not self._confirm_skinned_joints_edit(check_joints):
            return

        world_mode = self.oj_world_chk.isChecked()
        primary = self._get_selected_axis(self.primary_radios, "X")
        secondary = self._get_selected_axis(self.secondary_radios, "Y")
        world_ax = self._get_selected_axis(self.world_axis_radios, "Z")
        world_sign = self.world_sign_combo.currentText() or "-"
        reorient_scale = self.oj_scale_chk.isChecked()
        zero_end = self.oj_zero_end_chk.isChecked()

        cmds.undoInfo(openChunk=True)
        try:
            res = rig_cleanup_helper.execute_orient_joints(
                sel_joints,
                orient_to_world=world_mode,
                primary_axis=primary,
                secondary_axis=secondary,
                secondary_world_axis=world_ax,
                secondary_world_sign=world_sign,
                orient_children=orient_children,
                reorient_scale=reorient_scale,
                zero_end_joints=zero_end,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Orient Joint error: {0}", ja=u"Orient Joint エラー: {0}").output().format(exc),
                error=True,
            )
            raise
        finally:
            cmds.undoInfo(closeChunk=True)

        self._populate_joint_issue_table(rig_cleanup_helper.inspect_joints(check_joints))
        if world_mode:
            mode_desc = "World"
        else:
            mode_desc = "Pri:{0} / Sec:{1} / World:{2}{3}".format(primary, secondary, world_ax, world_sign)

        self._set_status(
            lang.Lang(
                en="Orient Joint applied ({0}): {1} joint(s), end zeroed: {2}.",
                ja=u"Orient Joint 実行完了（{0}）: 対象 {1} 本 / 末端 0 揃え {2} 本",
            ).output().format(mode_desc, res["processed"], res["end_zeroed"]),
            error=False,
        )

    def run_toggle_local_axes(self):
        """選択ジョイントのローカル回転軸表示（displayLocalAxis）をトグルする。"""
        joints = rig_cleanup_helper.collect_target_joints(
            include_children=self.jnt_include_children_chk.isChecked()
        )
        if not joints:
            self._set_status(
                lang.Lang(en="Select one or more joints first.", ja=u"ローカル軸を切り替えるジョイントを選択してください。").output(),
                error=True,
            )
            return

        with qt.undo_chunk("SIWE_ToggleLocalAxes"):
            state = rig_cleanup_helper.toggle_local_axes_visibility(joints)
        label = "ON" if state else "OFF"
        self._set_status(
            lang.Lang(
                en="Local Rotation Axes: {0} ({1} joint(s)).",
                ja=u"ローカル回転軸表示を {0} に切り替えました（{1} 本）",
            ).output().format(label, len(joints)),
            error=False,
        )

    def run_freeze_selected_bone_rot_keep_keys(self):
        """選択ボーンの回転 XYZ を現在値でフリーズして 0 へ戻し、選択ボーンと子ボーンのキーフレームを退避・書き戻す。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(
                    en="Select one or more joints to freeze rotation.",
                    ja=u"回転をフリーズするジョイントを選択してください。",
                ).output(),
                error=True,
            )
            return

        base_frame = float(self.freeze_rot_base_frame_spin.value())
        include_children = self.freeze_rot_children_chk.isChecked()

        with qt.undo_chunk("SIWE_FreezeBoneRotKeepKeys"):
            try:
                res = rig_cleanup_helper.freeze_selected_bone_rotation_preserving_keyframes(
                    selected_joints=sel_joints,
                    base_storage_dir=_get_storage_dir(),
                    base_frame=base_frame,
                    include_children_in_freeze=include_children,
                )
            except Exception as exc:
                self._set_status(
                    lang.Lang(
                        en="Bone Rotation Freeze error: {0}",
                        ja=u"ボーン回転フリーズエラー: {0}",
                    ).output().format(exc),
                    error=True,
                )
                raise

        short_msg = lang.Lang(
            en="Frozen Rotate -> 0 on {0} joint(s) (Base F={1} | Keys restored: {2} keys on {3} joint(s)).",
            ja=u"回転フリーズ完了: {0} 本を 0 へ固定（基準F={1} ｜ キー復元: {3} 本 / {2} キー）",
        ).output().format(
            len(res["frozen_joints"]),
            _format_frame_value(res["base_frame"]),
            res["restored_keys"],
            res["restored_joints"],
        )

        detail_lines = [
            lang.Lang(
                en="Base Frame: {0} (frozen joints set to 0 on base frame, frames after base frame restored verbatim)",
                ja=u"基準フレーム: {0}（フリーズ対象の基準フレーム回転を 0 に固定、それ以降のキー値はそのまま復元）",
            ).output().format(_format_frame_value(res["base_frame"])),
            lang.Lang(
                en="Frozen joints ({0}): {1}",
                ja=u"回転フリーズ対象 ({0} 本): {1}",
            ).output().format(
                len(res["frozen_joints"]),
                ", ".join(j.split("|")[-1] for j in res["frozen_joints"]),
            ),
            lang.Lang(
                en="Child joints keys preserved ({0}): {1}",
                ja=u"キー退避・保護した子ボーン ({0} 本): {1}",
            ).output().format(
                len(res["child_joints"]),
                ", ".join(j.split("|")[-1] for j in res["child_joints"][:20])
                + (u" ..." if len(res["child_joints"]) > 20 else u""),
            ),
            lang.Lang(
                en="Restored keyframes: {0} keys across {1} joint(s) (base-frame zeroed channels: {2})",
                ja=u"書き戻しキー数: {1} 本 / 合計 {0} キー（基準フレーム 0 固定チャネル: {2}）",
            ).output().format(
                res["restored_keys"],
                res["restored_joints"],
                res["zeroed_base_keys"],
            ),
        ]
        if res.get("skipped_joints"):
            detail_lines.append(
                lang.Lang(
                    en="Skipped joints ({0}): {1}",
                    ja=u"スキップしたジョイント ({0} 本): {1}",
                ).output().format(
                    len(res["skipped_joints"]),
                    ", ".join(j.split("|")[-1] for j in res["skipped_joints"]),
                )
            )
        if res.get("backup_path"):
            detail_lines.append(
                lang.Lang(
                    en="Keyframe backup JSON: {0}",
                    ja=u"キーフレーム退避 JSON: {0}",
                ).output().format(res["backup_path"])
            )

        self._set_status(short_msg, error=False, detail="\n".join(detail_lines))

    def _sync_lra_from_selection(self, show_status=False):
        """ビューポートで現在選択中のジョイント名と jointOrient 値を LRA パネルへ同期する。"""
        if not hasattr(self, "lra_orient_spins"):
            return
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self.lra_target_label.setText(
                lang.Lang(
                    en="Selected Joint: None",
                    ja=u"対象ジョイント: 未選択",
                ).output()
            )
            self._lra_syncing = True
            try:
                for ax in ("X", "Y", "Z"):
                    self.lra_orient_spins[ax].setValue(0.0)
            finally:
                self._lra_syncing = False
            return

        head = sel_joints[0]
        try:
            jo = cmds.getAttr(head + ".jointOrient")[0]
            jo_vals = (float(jo[0]), float(jo[1]), float(jo[2]))
        except Exception:
            jo_vals = (0.0, 0.0, 0.0)

        self._lra_syncing = True
        try:
            for ax, val in zip(("X", "Y", "Z"), jo_vals):
                self.lra_orient_spins[ax].setValue(val)
        finally:
            self._lra_syncing = False

        head_short = head.split("|")[-1]
        if len(sel_joints) == 1:
            txt = lang.Lang(
                en="Selected Joint: {0}  (Orient: {1:.1f}, {2:.1f}, {3:.1f})",
                ja=u"対象ジョイント: {0}（Orient: {1:.1f}, {2:.1f}, {3:.1f}）",
            ).output().format(head_short, jo_vals[0], jo_vals[1], jo_vals[2])
        else:
            txt = lang.Lang(
                en="Selected Joints: {0} ({1} ...)",
                ja=u"対象ジョイント: {0} 本（{1} ほか）",
            ).output().format(len(sel_joints), head_short)
        self.lra_target_label.setText(txt)
        if show_status:
            self._set_status(txt, error=False)

    def _reset_lra_delta_controls(self):
        """相対回転スライダーと角度入力欄を 0.0° 基準へ戻す。"""
        self._lra_syncing = True
        try:
            for ax in ("X", "Y", "Z"):
                self.lra_sliders[ax].setValue(0)
                self.lra_delta_spins[ax].setValue(0.0)
        finally:
            self._lra_syncing = False

    def _ensure_lra_auto_visible(self, joints):
        """「調整中にローカル軸を表示」が ON の場合、対象ジョイントの displayLocalAxis を ON にする。"""
        if not hasattr(self, "lra_auto_show_chk") or not self.lra_auto_show_chk.isChecked():
            return
        for jnt in (joints or []):
            if cmds.objExists(jnt):
                try:
                    if not cmds.getAttr(jnt + ".displayLocalAxis"):
                        cmds.setAttr(jnt + ".displayLocalAxis", True)
                except Exception:
                    pass

    def _confirm_lra_skinned_once(self, joints):
        """同一選択に対する連続スライダー操作で警告ダイアログが毎回出ないよう初回のみ確認する。"""
        unconfirmed = [j for j in joints if j not in self._lra_skinned_warned_joints]
        if not unconfirmed:
            return True
        if not self._confirm_skinned_joints_edit(unconfirmed):
            return False
        self._lra_skinned_warned_joints.update(unconfirmed)
        return True

    def _on_lra_slider_pressed(self):
        """LRA スライダードラッグ開始時に基準姿勢スナップショットと単一 Undo チャンクを開始する。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._lra_drag_snapshot = None
            return
        if not self._confirm_lra_skinned_once(sel_joints):
            self._lra_drag_snapshot = None
            self._reset_lra_delta_controls()
            return
        if not self._lra_undo_open:
            try:
                cmds.undoInfo(openChunk=True, chunkName="SIWE_JointLocalAxisRotate")
                self._lra_undo_open = True
            except Exception:
                self._lra_undo_open = False
        self._ensure_lra_auto_visible(sel_joints)
        self._lra_drag_snapshot = rig_cleanup_helper.capture_joint_local_axis_snapshot(sel_joints)

    def _on_lra_slider_changed(self, axis, int_val):
        """LRA スライダー移動に応じて選択ジョイントのみリアルタイム回転し、子ボーンを不動に保つ。"""
        if self._lra_syncing:
            return
        deg = float(int_val) / 10.0
        self._lra_syncing = True
        try:
            self.lra_delta_spins[axis].setValue(deg)
        finally:
            self._lra_syncing = False

        if self._lra_undo_open and self._lra_drag_snapshot is not None:
            rx = float(self.lra_sliders["X"].value()) / 10.0
            ry = float(self.lra_sliders["Y"].value()) / 10.0
            rz = float(self.lra_sliders["Z"].value()) / 10.0
            rig_cleanup_helper.apply_joint_local_axis_delta(self._lra_drag_snapshot, rx, ry, rz)
            self._sync_lra_from_selection(show_status=False)
        else:
            # バーのクリック等で pressed を経由せず値が変わった場合は単発 Undo で反映する
            sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
            if sel_joints and abs(deg) > 1e-6:
                if self._confirm_lra_skinned_once(sel_joints):
                    with qt.undo_chunk("SIWE_JointLocalAxisRotate"):
                        self._ensure_lra_auto_visible(sel_joints)
                        rig_cleanup_helper.tweak_joint_orient_axis(sel_joints, axis, deg)
                    self._sync_lra_from_selection(show_status=False)
            self._reset_lra_delta_controls()

    def _on_lra_slider_released(self):
        """LRA スライダードラッグ終了時に Undo チャンクを閉じ、相対スライダーを 0° へ戻す。"""
        rx = float(self.lra_sliders["X"].value()) / 10.0
        ry = float(self.lra_sliders["Y"].value()) / 10.0
        rz = float(self.lra_sliders["Z"].value()) / 10.0
        count = len(self._lra_drag_snapshot) if self._lra_drag_snapshot else 0

        if self._lra_undo_open:
            try:
                cmds.undoInfo(closeChunk=True)
            except Exception:
                pass
            self._lra_undo_open = False
        self._lra_drag_snapshot = None
        self._reset_lra_delta_controls()
        self._sync_lra_from_selection(show_status=False)

        if count > 0 and (abs(rx) > 1e-6 or abs(ry) > 1e-6 or abs(rz) > 1e-6):
            self._set_status(
                lang.Lang(
                    en="Rotated local axes ({0:+.1f}, {1:+.1f}, {2:+.1f} deg) on {3} joint(s) [children fixed].",
                    ja=u"ローカル軸を回転修正しました（X:{0:+.1f}° Y:{1:+.1f}° Z:{2:+.1f}° ｜ 対象: {3} 本・子ボーン固定）",
                ).output().format(rx, ry, rz, count),
                error=False,
            )

    def apply_lra_spin_delta(self):
        """相対角度入力欄（X/Y/Z）の値を選択ジョイントへ一括適用し、子ボーンを不動に保つ。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(en="Select joint(s) to rotate local axes.", ja=u"ローカル軸を回転するジョイントを選択してください。").output(),
                error=True,
            )
            return
        rx = float(self.lra_delta_spins["X"].value())
        ry = float(self.lra_delta_spins["Y"].value())
        rz = float(self.lra_delta_spins["Z"].value())
        if abs(rx) <= 1e-6 and abs(ry) <= 1e-6 and abs(rz) <= 1e-6:
            return
        if not self._confirm_lra_skinned_once(sel_joints):
            return

        with qt.undo_chunk("SIWE_JointLocalAxisRotate"):
            self._ensure_lra_auto_visible(sel_joints)
            snap = rig_cleanup_helper.capture_joint_local_axis_snapshot(sel_joints)
            updated = rig_cleanup_helper.apply_joint_local_axis_delta(snap, rx, ry, rz)

        self._reset_lra_delta_controls()
        self._sync_lra_from_selection(show_status=False)
        self._set_status(
            lang.Lang(
                en="Rotated local axes ({0:+.1f}, {1:+.1f}, {2:+.1f} deg) on {3} joint(s) [children fixed].",
                ja=u"ローカル軸を回転修正しました（X:{0:+.1f}° Y:{1:+.1f}° Z:{2:+.1f}° ｜ 対象: {3} 本・子ボーン固定）",
            ).output().format(rx, ry, rz, len(updated)),
            error=False,
        )

    def apply_lra_direct_orient(self):
        """Orient XYZ 入力欄の絶対値を選択ジョイントの jointOrient へ反映する（子ボーン固定）。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(en="Select joint(s) to set jointOrient.", ja=u"jointOrient を設定するジョイントを選択してください。").output(),
                error=True,
            )
            return
        if not self._confirm_lra_skinned_once(sel_joints):
            return
        ox = float(self.lra_orient_spins["X"].value())
        oy = float(self.lra_orient_spins["Y"].value())
        oz = float(self.lra_orient_spins["Z"].value())

        with qt.undo_chunk("SIWE_SetJointOrient"):
            self._ensure_lra_auto_visible(sel_joints)
            updated = rig_cleanup_helper.set_joint_orient_keeping_children(sel_joints, (ox, oy, oz))

        self._sync_lra_from_selection(show_status=False)
        self._set_status(
            lang.Lang(
                en="Set jointOrient to ({0:.1f}, {1:.1f}, {2:.1f}) on {3} joint(s) [children fixed].",
                ja=u"jointOrient を ({0:.1f}, {1:.1f}, {2:.1f}) へ設定しました（対象: {3} 本・子ボーン固定）",
            ).output().format(ox, oy, oz, len(updated)),
            error=False,
        )

    def reset_lra_orient_zero(self):
        """選択ジョイントの jointOrient を (0, 0, 0) にリセットする（子ボーン固定）。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(en="Select joint(s) to reset jointOrient.", ja=u"jointOrient をリセットするジョイントを選択してください。").output(),
                error=True,
            )
            return
        if not self._confirm_lra_skinned_once(sel_joints):
            return

        with qt.undo_chunk("SIWE_ResetJointOrient"):
            self._ensure_lra_auto_visible(sel_joints)
            updated = rig_cleanup_helper.set_joint_orient_keeping_children(sel_joints, (0.0, 0.0, 0.0))

        self._sync_lra_from_selection(show_status=False)
        self._set_status(
            lang.Lang(
                en="Reset jointOrient to (0, 0, 0) on {0} joint(s) [children fixed].",
                ja=u"jointOrient を (0, 0, 0) へリセットしました（対象: {0} 本・子ボーン固定）",
            ).output().format(len(updated)),
            error=False,
        )

    def run_toggle_selected_lra_only(self):
        """現在ビューポートで選択中のジョイントのみのローカル回転軸表示を切り替える。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(en="Select one or more joints first.", ja=u"ローカル軸を切り替えるジョイントを選択してください。").output(),
                error=True,
            )
            return
        with qt.undo_chunk("SIWE_ToggleSelectedLRA"):
            state = rig_cleanup_helper.toggle_local_axes_visibility(sel_joints)
        label = "ON" if state else "OFF"
        self._set_status(
            lang.Lang(
                en="Selected Joint LRA: {0} ({1} joint(s)).",
                ja=u"選択ジョイントのローカル軸表示を {0} に切り替えました（{1} 本）",
            ).output().format(label, len(sel_joints)),
            error=False,
        )

    def run_toggle_lra_rotate_tool(self):
        """Maya 標準のコンポーネントモード＋Local Rotation Axes 選択＋回転ツールをトグル切替する。"""
        is_comp = False
        try:
            is_comp = bool(cmds.selectMode(q=True, component=True))
        except Exception:
            is_comp = False

        if is_comp and self._lra_tool_active:
            try:
                cmds.selectMode(object=True)
                cmds.selectType(localRotationAxis=False)
            except Exception:
                pass
            self._lra_tool_active = False
            self._set_status(
                lang.Lang(
                    en="Returned to Object Selection Mode.",
                    ja=u"オブジェクト選択モードへ復帰しました。",
                ).output(),
                error=False,
            )
            return

        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(
                    en="Select one or more joints first to enter LRA Rotate mode.",
                    ja=u"LRA 回転ツールへ切り替えるジョイントを選択してください。",
                ).output(),
                error=True,
            )
            return

        try:
            for jnt in sel_joints:
                if cmds.objExists(jnt):
                    cmds.setAttr(jnt + ".displayLocalAxis", True)
            cmds.selectMode(component=True)
            cmds.selectType(allComponents=False, localRotationAxis=True)
            lra_comps = [j + ".rotateAxis" for j in sel_joints if cmds.objExists(j + ".rotateAxis")]
            if lra_comps:
                cmds.select(lra_comps, replace=True)
            mel.eval("RotateTool;")
            self._lra_tool_active = True
            self._set_status(
                lang.Lang(
                    en="LRA Rotate Mode ON ({0} joint(s)). Rotate in viewport, then run Freeze Transformations.",
                    ja=u"LRA 回転モード ON（{0} 本）。ビューポートで回転後、Freeze Transformations で確定できます。",
                ).output().format(len(sel_joints)),
                error=False,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="LRA Rotate Tool error: {0}", ja=u"LRA 回転ツール切替エラー: {0}").output().format(exc),
                error=True,
            )

    def run_lra_freeze_transformations(self):
        """選択ジョイントに対し、チェックされた Rotate / Joint orient を子ボーン固定のままフリーズする。"""
        freeze_rot = self.lra_freeze_rot_chk.isChecked()
        freeze_jo = self.lra_freeze_jo_chk.isChecked()
        if not freeze_rot and not freeze_jo:
            self._set_status(
                lang.Lang(
                    en="Check at least Rotate or Joint orient to freeze.",
                    ja=u"Rotate または Joint orient のいずれかにチェックを入れてください。",
                ).output(),
                error=True,
            )
            return

        sel_nodes = cmds.ls(sl=True, long=True) or []
        joints = []
        seen = set()
        for item in sel_nodes:
            base = item.split(".")[0]
            if cmds.objExists(base) and cmds.nodeType(base) == "joint" and base not in seen:
                seen.add(base)
                joints.append(base)
        if not joints:
            self._set_status(
                lang.Lang(en="Select joint(s) or LRA handle(s) to freeze.", ja=u"フリーズするジョイント（または LRA）を選択してください。").output(),
                error=True,
            )
            return
        if not self._confirm_lra_skinned_once(joints):
            return

        with qt.undo_chunk("SIWE_JointFreezeTransformations"):
            try:
                cmds.selectMode(object=True)
                cmds.selectType(localRotationAxis=False)
            except Exception:
                pass
            self._lra_tool_active = False
            updated = rig_cleanup_helper.freeze_joint_transformations_keeping_children(
                joints,
                freeze_rotate=freeze_rot,
                freeze_joint_orient=freeze_jo,
            )
            if updated:
                cmds.select(updated, replace=True)

        self._sync_lra_from_selection(show_status=False)
        flags_txt = " + ".join(
            [name for name, on in (("Rotate", freeze_rot), ("Joint orient", freeze_jo)) if on]
        )
        self._set_status(
            lang.Lang(
                en="Freeze Transformations ({0}) done on {1} joint(s) [children fixed].",
                ja=u"Freeze Transformations（{0}）完了: {1} 本（子ボーン固定）",
            ).output().format(flags_txt, len(updated)),
            error=False,
        )

    def _on_mj_children_toggled(self, checked):
        """「子ボーンもミラー対象に含める」チェックに応じて実行ボタン表記を切り替える。"""
        if not hasattr(self, "exec_mirror_jnt_but"):
            return
        if checked:
            self.exec_mirror_jnt_but.setText(
                lang.Lang(
                    en="Mirror Selected Joint(s) + Children",
                    ja=u"選択ボーン＋子ボーンをミラージョイントを実行",
                ).output()
            )
        else:
            self.exec_mirror_jnt_but.setText(
                lang.Lang(
                    en="Mirror Selected Joint(s) Only",
                    ja=u"選択ボーンのみミラージョイントを実行",
                ).output()
            )

    def run_mirror_selected_joints_only(self):
        """選択しているジョイント（チェック時は子孫ボーン含む）をミラージョイントまたは既存反対側ボーンへ反映する。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(
                    en="Select one or more joints to mirror.",
                    ja=u"ミラーするジョイントを選択してください。",
                ).output(),
                error=True,
            )
            return

        plane = self.mj_plane_combo.currentData() or "YZ"
        func_mode = self.mj_func_combo.currentData() or "behavior"
        mirror_behavior = (func_mode == "behavior")
        search_str = self.mj_search_edit.text() or ""
        replace_str = self.mj_replace_edit.text() or ""
        update_existing = self.mj_update_existing_chk.isChecked()
        mirror_pos = self.mj_pos_chk.isChecked()
        mirror_orient = self.mj_orient_chk.isChecked()
        include_children = self.mj_children_chk.isChecked()

        if update_existing and not mirror_pos and not mirror_orient:
            self._set_status(
                lang.Lang(
                    en="Enable at least Position or Orient to mirror.",
                    ja=u"「位置」または「回転(Orient)」のいずれかを有効にしてください。",
                ).output(),
                error=True,
            )
            return

        # 既存反対側ボーンを更新する場合はスキニング接続中か確認する
        if update_existing:
            check_src_joints = rig_cleanup_helper.collect_target_joints(include_children=include_children)
            all_joints = cmds.ls(type="joint", long=True) or []
            existing_targets = []
            seen_targets = set()
            for jnt in check_src_joints:
                _, ex = rig_cleanup_helper._resolve_mirror_target_name_and_existing(
                    jnt, all_joints, search_str=search_str, replace_str=replace_str
                )
                if ex and ex not in seen_targets:
                    seen_targets.add(ex)
                    existing_targets.append(ex)
            if existing_targets and not self._confirm_skinned_joints_edit(existing_targets):
                return

        with qt.undo_chunk("SIWE_MirrorSelectedJointsOnly"):
            try:
                res = rig_cleanup_helper.mirror_selected_joints_only(
                    joints=sel_joints,
                    mirror_plane=plane,
                    mirror_behavior=mirror_behavior,
                    search_str=search_str,
                    replace_str=replace_str,
                    update_existing=update_existing,
                    mirror_position=mirror_pos,
                    mirror_orientation=mirror_orient,
                    include_children=include_children,
                    base_storage_dir=_get_storage_dir(),
                )
            except Exception as exc:
                self._set_status(
                    lang.Lang(en="Mirror Joint error: {0}", ja=u"ミラージョイントエラー: {0}").output().format(exc),
                    error=True,
                )
                raise

        self._sync_lra_from_selection(show_status=False)
        upd_cnt = len(res["updated"])
        cre_cnt = len(res["created"])
        skp_cnt = len(res["skipped"])
        rk_cnt = int(res.get("restored_keys", 0))
        rk_jnts = int(res.get("restored_key_joints", 0))

        mode_label_en = "Selected + Children" if include_children else "Selected Only"
        mode_label_ja = u"選択＋子ボーン" if include_children else u"選択ボーンのみ"
        short_msg = lang.Lang(
            en="Mirror ({0}: {1} / {2}) done: Updated {3}, Created {4}, Skipped {5}",
            ja=u"{0}ミラー完了（{1} / {2}）: 既存更新 {3} 本 / 新規作成 {4} 本 / スキップ {5} 本",
        ).output().format(
            mode_label_en if lang.Lang(en="e", ja="j").output() == "e" else mode_label_ja,
            plane,
            func_mode,
            upd_cnt,
            cre_cnt,
            skp_cnt,
        )
        if rk_cnt > 0:
            short_msg += lang.Lang(
                en=" | Keys restored: {0} ({1} joint(s))",
                ja=u" ｜ キー再書込: {0} キー（{1} 本）",
            ).output().format(rk_cnt, rk_jnts)

        detail_lines = []
        for src_j, dst_j, kind in res["pairs"]:
            tag = lang.Lang(en="Updated", ja=u"更新").output() if kind == "updated" else lang.Lang(en="Created", ja=u"新規作成").output()
            detail_lines.append("  [{0}] {1} -> {2}".format(tag, src_j.split("|")[-1], dst_j.split("|")[-1]))
        if rk_cnt > 0:
            detail_lines.append(
                lang.Lang(
                    en="Restored keyframes: {0} keys across {1} joint(s)",
                    ja=u"一時保存→再書込キー数: {1} 本 / 合計 {0} キー",
                ).output().format(rk_cnt, rk_jnts)
            )
        if res.get("key_backup_path"):
            detail_lines.append(
                lang.Lang(
                    en="Keyframe backup JSON: {0}",
                    ja=u"キーフレーム退避 JSON: {0}",
                ).output().format(res["key_backup_path"])
            )
        if res["skipped"]:
            detail_lines.append(
                lang.Lang(en="Skipped:", ja=u"スキップ:").output()
                + " "
                + ", ".join(j.split("|")[-1] for j in res["skipped"])
            )
        self._set_status(short_msg, error=(upd_cnt == 0 and cre_cnt == 0), detail="\n".join(detail_lines))

    def run_tweak_orient(self, axis, degrees):
        """選択ジョイント自身のローカル軸を子位置・子回転維持で回転微調整する。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(en="Select joint(s) to tweak local axis.", ja=u"軸を微調整したいジョイントを選択してください。").output(),
                error=True,
            )
            return
        if not self._confirm_lra_skinned_once(sel_joints):
            return

        with qt.undo_chunk("SIWE_JointLocalAxisTweak"):
            self._ensure_lra_auto_visible(sel_joints)
            updated = rig_cleanup_helper.tweak_joint_orient_axis(sel_joints, axis, degrees)

        self._sync_lra_from_selection(show_status=False)
        self._set_status(
            lang.Lang(
                en="Tweaked local axis {0} by {1} deg on {2} joint(s) [children fixed].",
                ja=u"ローカル軸 {0} を {1}° 回転補正しました（対象: {2} 本・子ボーン固定）",
            ).output().format(axis, degrees, len(updated)),
            error=False,
        )

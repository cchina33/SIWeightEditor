# -*- coding: utf-8 -*-
"""補助ボーン（肘など）タブの UI とイベント処理を提供する Mixin。"""

from maya import cmds

from ... import lang
from ... import qt
from ...qt import *
from . import elbow_rig


class HelperBoneTabMixin(object):
    """ModelEditWindow に「補助ボーン」タブを追加する Mixin。"""

    def _build_helper_bone_tab(self):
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

        # ガイド表示
        guide = QLabel(
            lang.Lang(
                en=(
                    "Place elbow helper bone(s) and simple NURBS controller(s) on Frame 0 (A-pose) without breaking existing keyframes.\n"
                    "Supports both multDoubleLinear + unitConversion (lightweight) and Maya poseInterpolator (RBF solver)."
                ),
                ja=(
                    u"0F（A ポーズ）基準で肘の補助ボーンと簡易コントローラーを配置し、キーフレームありの状態でも腕の曲がりを調整できます。\n"
                    u"駆動方式は multDoubleLinear ＋ unitConversion（軽量）と poseInterpolator（RBF ソルバー）の 2 種類に対応します。"
                ),
            ).output()
        )
        guide.setWordWrap(True)
        qt.change_button_color(guide, textColor=[220, 224, 232], bgColor=[48, 52, 60])
        guide.setMargin(6)
        layout.addWidget(guide)

        # モデル / ボーン修正セッション連動状態バー
        self.hb_session_label = QLabel("")
        self.hb_session_label.setWordWrap(True)
        self.hb_session_label.setMargin(5)
        layout.addWidget(self.hb_session_label)

        # 対象腕ボーン指定グループ
        arm_box = QGroupBox(
            lang.Lang(
                en="1. Target Arm Bones (_LeftShoulder / _LeftArm / _LeftForeArm)",
                ja=u"対象腕ボーン（_LeftShoulder / _LeftArm / _LeftForeArm 等）",
            ).output()
        )
        arm_layout = QVBoxLayout(arm_box)
        arm_layout.setSpacing(5)

        detect_row = QHBoxLayout()
        self.hb_left_enable_chk = QCheckBox(lang.Lang(en="Left Arm", ja=u"左腕 (Left)").output())
        self.hb_left_enable_chk.setChecked(True)
        detect_row.addWidget(self.hb_left_enable_chk)

        self.hb_right_enable_chk = QCheckBox(lang.Lang(en="Right Arm", ja=u"右腕 (Right)").output())
        self.hb_right_enable_chk.setChecked(True)
        detect_row.addWidget(self.hb_right_enable_chk)

        detect_row.addStretch(1)

        self.hb_detect_but = QPushButton(lang.Lang(en="Auto-Detect Arm Bones", ja=u"腕ボーン自動検出").output())
        self.hb_detect_but.clicked.connect(self._on_hb_auto_detect)
        detect_row.addWidget(self.hb_detect_but)
        arm_layout.addLayout(detect_row)

        arm_grid = QGridLayout()
        arm_grid.setSpacing(4)
        arm_grid.addWidget(QLabel(lang.Lang(en="Side", ja=u"側").output()), 0, 0)
        arm_grid.addWidget(QLabel("Shoulder"), 0, 1)
        arm_grid.addWidget(QLabel("Arm (Upper)"), 0, 2)
        arm_grid.addWidget(QLabel("ForeArm (Elbow)"), 0, 3)
        arm_grid.addWidget(QLabel(""), 0, 4)

        self.hb_joint_fields = {"left": {}, "right": {}}
        for row_idx, (side_key, side_label) in enumerate((("left", u"左 (L)"), ("right", u"右 (R)")), start=1):
            arm_grid.addWidget(QLabel(side_label), row_idx, 0)
            for col_idx, role_key in enumerate(("shoulder", "arm", "forearm"), start=1):
                le = QLineEdit(self)
                le.setPlaceholderText("_{0}{1}".format(
                    "Left" if side_key == "left" else "Right",
                    {"shoulder": "Shoulder", "arm": "Arm", "forearm": "ForeArm"}[role_key],
                ))
                arm_grid.addWidget(le, row_idx, col_idx)
                self.hb_joint_fields[side_key][role_key] = le

            pick_but = QPushButton(lang.Lang(en="From Sel", ja=u"選択取得").output())
            pick_but.setToolTip(
                lang.Lang(
                    en="Select ForeArm (or Shoulder, Arm, ForeArm in order) in viewport to fill this row.",
                    ja=u"ビューポートで ForeArm 1 本（または Shoulder / Arm / ForeArm）を選択して押すと自動入力します。",
                ).output()
            )
            pick_but.clicked.connect(lambda _checked=False, sk=side_key: self._on_hb_pick_side_from_selection(sk))
            arm_grid.addWidget(pick_but, row_idx, 4)

        arm_layout.addLayout(arm_grid)
        layout.addWidget(arm_box)

        # 補助ボーン・簡易コントローラー・駆動設定グループ
        cfg_box = QGroupBox(
            lang.Lang(
                en="Elbow Helper Setup & Driver Settings",
                ja=u"肘補助ボーン・簡易コントローラー・駆動方式設定",
            ).output()
        )
        cfg_layout = QVBoxLayout(cfg_box)
        cfg_layout.setSpacing(6)

        # 駆動方式選択
        drv_row = QHBoxLayout()
        drv_row.addWidget(QLabel(lang.Lang(en="Driver:", ja=u"駆動方式:").output()))
        self.hb_driver_group = QButtonGroup(self)
        self.hb_drv_linear_rb = QRadioButton(
            lang.Lang(
                en="multDoubleLinear + unitConversion (Lightweight)",
                ja=u"multDoubleLinear ＋ unitConversion（軽量・定番）",
            ).output()
        )
        self.hb_drv_rbf_rb = QRadioButton(
            lang.Lang(
                en="poseInterpolator (Maya RBF Solver)",
                ja=u"poseInterpolator（RBF ソルバー）",
            ).output()
        )
        self.hb_drv_linear_rb.setChecked(True)
        self.hb_driver_group.addButton(self.hb_drv_linear_rb)
        self.hb_driver_group.addButton(self.hb_drv_rbf_rb)
        drv_row.addWidget(self.hb_drv_linear_rb)
        drv_row.addWidget(self.hb_drv_rbf_rb)
        drv_row.addStretch(1)
        cfg_layout.addLayout(drv_row)

        # 補助ボーン構成（外側 1 本 / 外側＋内側 2 本）
        cnt_row = QHBoxLayout()
        cnt_row.addWidget(QLabel(lang.Lang(en="Helper Layout:", ja=u"補助ボーン構成:").output()))
        self.hb_include_inner_chk = QCheckBox(
            lang.Lang(
                en="Also add Inner Elbow helper (2 bones: Outer volume + Inner crease)",
                ja=u"肘内側補助ボーンも同時配置する（2 本構成：肘外側＋肘内側）",
            ).output()
        )
        self.hb_include_inner_chk.setChecked(False)
        cnt_row.addWidget(self.hb_include_inner_chk)
        cnt_row.addStretch(1)
        cfg_layout.addLayout(cnt_row)

        # 数値パラメータグリッド
        p_grid = QGridLayout()
        p_grid.setSpacing(5)

        p_grid.addWidget(QLabel(lang.Lang(en="Rot Follow Ratio:", ja=u"回転追従率:").output()), 0, 0)
        self.hb_rot_ratio_spin = QDoubleSpinBox(self)
        self.hb_rot_ratio_spin.setRange(-1.5, 1.5)
        self.hb_rot_ratio_spin.setSingleStep(0.05)
        self.hb_rot_ratio_spin.setValue(0.50)
        p_grid.addWidget(self.hb_rot_ratio_spin, 0, 1)

        p_grid.addWidget(QLabel(lang.Lang(en="Outer Push Ratio:", ja=u"外側押し出し率:").output()), 0, 2)
        self.hb_push_out_spin = QDoubleSpinBox(self)
        self.hb_push_out_spin.setRange(-0.5, 0.5)
        self.hb_push_out_spin.setSingleStep(0.01)
        self.hb_push_out_spin.setValue(0.06)
        self.hb_push_out_spin.setToolTip(
            lang.Lang(
                en="Outward push distance at 90 deg bend as a ratio of upper-arm length.",
                ja=u"肘 90 度曲げ時の外側押し出し距離（上腕の長さに対する比率）。",
            ).output()
        )
        p_grid.addWidget(self.hb_push_out_spin, 0, 3)

        p_grid.addWidget(QLabel(lang.Lang(en="Inner Push Ratio:", ja=u"内側押し出し率:").output()), 1, 0)
        self.hb_push_in_spin = QDoubleSpinBox(self)
        self.hb_push_in_spin.setRange(-0.5, 0.5)
        self.hb_push_in_spin.setSingleStep(0.01)
        self.hb_push_in_spin.setValue(0.04)
        self.hb_push_in_spin.setEnabled(False)
        self.hb_include_inner_chk.toggled.connect(self.hb_push_in_spin.setEnabled)
        p_grid.addWidget(self.hb_push_in_spin, 1, 1)

        p_grid.addWidget(QLabel(lang.Lang(en="Scale Boost:", ja=u"スケール補正:").output()), 1, 2)
        self.hb_scale_boost_spin = QDoubleSpinBox(self)
        self.hb_scale_boost_spin.setRange(-0.5, 1.0)
        self.hb_scale_boost_spin.setSingleStep(0.02)
        self.hb_scale_boost_spin.setValue(0.06)
        p_grid.addWidget(self.hb_scale_boost_spin, 1, 3)

        p_grid.addWidget(QLabel(lang.Lang(en="Controller Size:", ja=u"コントローラー倍率:").output()), 2, 0)
        self.hb_ctrl_size_spin = QDoubleSpinBox(self)
        self.hb_ctrl_size_spin.setRange(0.2, 5.0)
        self.hb_ctrl_size_spin.setSingleStep(0.1)
        self.hb_ctrl_size_spin.setValue(1.0)
        p_grid.addWidget(self.hb_ctrl_size_spin, 2, 1)

        p_grid.addWidget(QLabel(lang.Lang(en="Bend Axis:", ja=u"曲げ回転軸:").output()), 2, 2)
        self.hb_bend_axis_combo = QComboBox(self)
        self.hb_bend_axis_combo.addItem(lang.Lang(en="Auto (Keyframe / A-pose)", ja=u"自動（キー／Aポーズ解析）").output(), "auto")
        for ax_opt in ("+X", "-X", "+Y", "-Y", "+Z", "-Z"):
            self.hb_bend_axis_combo.addItem(ax_opt, ax_opt)
        p_grid.addWidget(self.hb_bend_axis_combo, 2, 3)

        cfg_layout.addLayout(p_grid)

        opt_row = QHBoxLayout()
        self.hb_flip_dir_chk = QCheckBox(lang.Lang(en="Flip Bend Direction", ja=u"曲げ方向を反転").output())
        opt_row.addWidget(self.hb_flip_dir_chk)

        self.hb_bind_meshes_chk = QCheckBox(
            lang.Lang(
                en="Add to skinned mesh(es) with weight 0 (preserves existing weights)",
                ja=u"対象スキンクラスタへウェイト 0 で安全追加（既存ウェイト保護）",
            ).output()
        )
        self.hb_bind_meshes_chk.setChecked(True)
        opt_row.addWidget(self.hb_bind_meshes_chk)
        opt_row.addStretch(1)
        cfg_layout.addLayout(opt_row)

        # 構築・選択・解除ボタン行
        act_row1 = QHBoxLayout()
        self.hb_build_but = QPushButton(
            lang.Lang(
                en="Create Elbow Helper Bones & Controllers (Frame 0)",
                ja=u"肘の補助ボーン＆簡易コントローラーを作成 (0F 基準)",
            ).output()
        )
        qt.change_button_color(self.hb_build_but, textColor=[255, 255, 255], bgColor=[46, 128, 86])
        self.hb_build_but.setMinimumHeight(30)
        self.hb_build_but.clicked.connect(self._on_hb_build_clicked)
        act_row1.addWidget(self.hb_build_but, 2)

        self.hb_remove_but = QPushButton(lang.Lang(en="Remove Elbow Helpers", ja=u"肘補助ボーンを解除").output())
        qt.change_button_color(self.hb_remove_but, textColor=[255, 235, 235], bgColor=[142, 62, 62])
        self.hb_remove_but.setMinimumHeight(30)
        self.hb_remove_but.clicked.connect(self._on_hb_remove_clicked)
        act_row1.addWidget(self.hb_remove_but, 1)
        cfg_layout.addLayout(act_row1)

        act_row2 = QHBoxLayout()
        self.hb_sel_ctrl_but = QPushButton(lang.Lang(en="Select Controllers", ja=u"簡易コントローラーを選択").output())
        self.hb_sel_ctrl_but.clicked.connect(self._on_hb_select_controllers)
        act_row2.addWidget(self.hb_sel_ctrl_but)

        self.hb_sel_jnt_but = QPushButton(lang.Lang(en="Select Helper Joints", ja=u"補助ボーンを選択（ウェイト用）").output())
        self.hb_sel_jnt_but.clicked.connect(self._on_hb_select_helper_joints)
        act_row2.addWidget(self.hb_sel_jnt_but)

        self.hb_bind_add_but = QPushButton(lang.Lang(en="Add to Skin (Wt 0)", ja=u"スキンクラスタへ追加 (Wt 0)").output())
        self.hb_bind_add_but.clicked.connect(self._on_hb_bind_add_clicked)
        act_row2.addWidget(self.hb_bind_add_but)
        cfg_layout.addLayout(act_row2)

        layout.addWidget(cfg_box)

        # 構築済みリグ状態＆poseInterpolator (RBF) ポーズ調整グループ
        rbf_box = QGroupBox(
            lang.Lang(
                en="Active Elbow Helpers & poseInterpolator (RBF) Pose Tuning",
                ja=u"構築済みリグ状態＆poseInterpolator（RBF）ポーズ登録・調整",
            ).output()
        )
        rbf_layout = QVBoxLayout(rbf_box)
        rbf_layout.setSpacing(5)

        status_row = QHBoxLayout()
        self.hb_active_summary_label = QLabel(
            lang.Lang(en="No elbow helper rig built yet.", ja=u"構築済みの肘補助ボーンリグはありません。").output()
        )
        self.hb_active_summary_label.setWordWrap(True)
        status_row.addWidget(self.hb_active_summary_label, 1)

        self.hb_refresh_but = QPushButton(lang.Lang(en="Refresh", ja=u"状態更新").output())
        self.hb_refresh_but.clicked.connect(self.refresh_helper_bone_tab)
        status_row.addWidget(self.hb_refresh_but)
        rbf_layout.addLayout(status_row)

        rbf_add_row = QHBoxLayout()
        rbf_add_row.addWidget(QLabel(lang.Lang(en="Target:", ja=u"対象:").output()))
        self.hb_rbf_rig_combo = QComboBox(self)
        self.hb_rbf_rig_combo.setMinimumWidth(110)
        rbf_add_row.addWidget(self.hb_rbf_rig_combo)

        self.hb_rbf_name_edit = QLineEdit(self)
        self.hb_rbf_name_edit.setPlaceholderText(lang.Lang(en="Pose name (e.g. Bend_135)", ja=u"ポーズ名（例: Bend_135）").output())
        rbf_add_row.addWidget(self.hb_rbf_name_edit, 1)

        rbf_add_row.addWidget(QLabel("Falloff:"))
        self.hb_rbf_falloff_spin = QDoubleSpinBox(self)
        self.hb_rbf_falloff_spin.setRange(15.0, 180.0)
        self.hb_rbf_falloff_spin.setValue(180.0)
        self.hb_rbf_falloff_spin.setMaximumWidth(68)
        rbf_add_row.addWidget(self.hb_rbf_falloff_spin)

        self.hb_rbf_add_but = QPushButton(
            lang.Lang(en="Register Current Pose", ja=u"現在ポーズを RBF 登録").output()
        )
        qt.change_button_color(self.hb_rbf_add_but, textColor=[255, 255, 255], bgColor=[56, 110, 168])
        self.hb_rbf_add_but.clicked.connect(self._on_hb_add_rbf_pose)
        rbf_add_row.addWidget(self.hb_rbf_add_but)
        rbf_layout.addLayout(rbf_add_row)

        self.hb_rbf_table = QTableWidget(0, 4, self)
        self.hb_rbf_table.setHorizontalHeaderLabels([
            lang.Lang(en="Rig", ja=u"リグ").output(),
            lang.Lang(en="Pose Name", ja=u"ポーズ名").output(),
            lang.Lang(en="Type", ja=u"種別").output(),
            lang.Lang(en="Action", ja=u"操作").output(),
        ])
        self.hb_rbf_table.verticalHeader().setVisible(False)
        self.hb_rbf_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.hb_rbf_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.hb_rbf_table.setMaximumHeight(135)
        hdr = self.hb_rbf_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        rbf_layout.addWidget(self.hb_rbf_table)

        layout.addWidget(rbf_box)
        layout.addStretch(1)

        # 初期検出と状態反映
        self._on_hb_auto_detect(silent=True)
        self.refresh_helper_bone_tab()
        return outer

    def _is_model_bone_editing_active(self):
        """モデル / ボーン修正タブに修正中（editing）レコードが存在するか返す。"""
        for rec in getattr(self, "_records", []) or []:
            if rec.get("status") == "editing":
                return True
        return False

    def _update_helper_bone_session_banner(self):
        if not hasattr(self, "hb_session_label"):
            return
        if self._is_model_bone_editing_active():
            self.hb_session_label.setText(
                lang.Lang(
                    en="Model / Bone Edit is ACTIVE: Helper bones created now will be automatically included in Step 2 rebind (with weight 0).",
                    ja=u"現在「モデル / ボーン修正」の修正中です：今作成した補助ボーンはステップ 2 再バインド時に自動でウェイト 0 登録されます。",
                ).output()
            )
            qt.change_button_color(self.hb_session_label, textColor=[255, 226, 130], bgColor=[62, 54, 38])
        else:
            self.hb_session_label.setText(
                lang.Lang(
                    en="Normal Mode (Keyframes / Skinned OK): Creates helper bones on Frame 0 and safely adds them to skinCluster with weight 0.",
                    ja=u"通常モード（キーフレームあり・スキニング済み対応）：0F 基準で配置し、既存スキンクラスタへウェイト 0 で安全追加します。",
                ).output()
            )
            qt.change_button_color(self.hb_session_label, textColor=[165, 232, 185], bgColor=[38, 52, 44])

    def refresh_helper_bone_tab(self):
        """構築済み肘補助ボーンリグ一覧と RBF ポーズ表、セッションバナーを最新化する。"""
        self._update_helper_bone_session_banner()
        if not hasattr(self, "hb_active_summary_label"):
            return

        rigs = elbow_rig.list_existing_elbow_rigs()
        if not rigs:
            self.hb_active_summary_label.setText(
                lang.Lang(en="No elbow helper rig built yet.", ja=u"構築済みの肘補助ボーンリグはありません。").output()
            )
        else:
            parts = []
            for r in rigs:
                side_s = u"左" if r.get("side") == "left" else u"右"
                drv_s = "poseInterpolator(RBF)" if r.get("driver_mode") == elbow_rig.DRIVER_MODE_RBF else "multDoubleLinear+unitConversion"
                sign_s = "+" if float(r.get("bend_sign", 1.0)) >= 0 else "-"
                ax_s = "{0}{1}".format(sign_s, r.get("bend_axis", "Y"))
                j_names = ", ".join(it.get("joint_short", "") for it in (r.get("items") or []))
                parts.append(u"[{0}] {1} / 軸:{2} / 骨: {3}".format(side_s, drv_s, ax_s, j_names))
            self.hb_active_summary_label.setText("\n".join(parts))

        # RBF 対象コンボとポーズ表を更新
        self.hb_rbf_rig_combo.clear()
        rbf_rigs = [r for r in rigs if r.get("driver_mode") == elbow_rig.DRIVER_MODE_RBF]
        for r in rbf_rigs:
            side_s = u"左肘 (Left)" if r.get("side") == "left" else u"右肘 (Right)"
            self.hb_rbf_rig_combo.addItem(side_s, r.get("rig_id"))

        has_rbf = bool(rbf_rigs)
        self.hb_rbf_rig_combo.setEnabled(has_rbf)
        self.hb_rbf_name_edit.setEnabled(has_rbf)
        self.hb_rbf_falloff_spin.setEnabled(has_rbf)
        self.hb_rbf_add_but.setEnabled(has_rbf)

        poses = elbow_rig.list_elbow_rbf_poses()
        self.hb_rbf_table.setRowCount(len(poses))
        for idx, p in enumerate(poses):
            rig_id = p.get("rig_id", "")
            pose_id = p.get("pose_id", "")
            side_s = u"左肘" if p.get("side") == "left" else u"右肘"
            kind_s = u"初期" if p.get("is_preset") else u"追加"

            self.hb_rbf_table.setItem(idx, 0, QTableWidgetItem(side_s))
            self.hb_rbf_table.setItem(idx, 1, QTableWidgetItem(str(p.get("label") or pose_id)))
            self.hb_rbf_table.setItem(idx, 2, QTableWidgetItem(kind_s))

            del_but = QPushButton(lang.Lang(en="Delete", ja=u"削除").output())
            del_but.clicked.connect(
                lambda _checked=False, rid=rig_id, pid=pose_id: self._on_hb_remove_rbf_pose(rid, pid)
            )
            self.hb_rbf_table.setCellWidget(idx, 3, del_but)

    def _on_hb_auto_detect(self, silent=False):
        """シーンから左右の _LeftShoulder / _LeftArm / _LeftForeArm 等を自動検出して欄へ反映する。"""
        detected = elbow_rig.detect_arm_joint_chains()
        found_sides = []
        for side_key in ("left", "right"):
            info = detected.get(side_key) or {}
            fields = self.hb_joint_fields.get(side_key) or {}
            for role_key in ("shoulder", "arm", "forearm"):
                j_path = info.get(role_key) or ""
                short_n = j_path.split("|")[-1] if j_path else ""
                if role_key in fields:
                    fields[role_key].setText(short_n)
                    fields[role_key].setToolTip(j_path)
            if info.get("valid"):
                found_sides.append(side_key)

        if found_sides:
            self.hb_left_enable_chk.setChecked("left" in found_sides)
            self.hb_right_enable_chk.setChecked("right" in found_sides)

        if not silent:
            if found_sides:
                self._set_status(
                    u"腕ボーンを自動検出しました（対象: {0}）。".format(", ".join(found_sides))
                )
            else:
                self._set_status(
                    u"腕ボーンを自動検出できませんでした。ビューポートで選択して「選択取得」を押してください。",
                    error=True,
                )

    def _on_hb_pick_side_from_selection(self, side_key):
        """ビューポート選択から指定側（左/右）の Shoulder / Arm / ForeArm 欄を補完する。"""
        sel = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel:
            self._set_status(u"ジョイントを選択してから「選択取得」を押してください。", error=True)
            return

        shoulder_j = ""
        arm_j = ""
        forearm_j = ""
        if len(sel) >= 3:
            shoulder_j, arm_j, forearm_j = sel[0], sel[1], sel[2]
        elif len(sel) == 2:
            arm_j, forearm_j = sel[0], sel[1]
            ps = cmds.listRelatives(arm_j, parent=True, type="joint", fullPath=True) or []
            if ps:
                shoulder_j = ps[0]
        else:
            forearm_j = sel[0]
            ps1 = cmds.listRelatives(forearm_j, parent=True, type="joint", fullPath=True) or []
            if ps1:
                arm_j = ps1[0]
                ps2 = cmds.listRelatives(arm_j, parent=True, type="joint", fullPath=True) or []
                if ps2:
                    shoulder_j = ps2[0]

        fields = self.hb_joint_fields.get(side_key) or {}
        for role_key, j_p in (("shoulder", shoulder_j), ("arm", arm_j), ("forearm", forearm_j)):
            if role_key in fields:
                fields[role_key].setText(j_p.split("|")[-1] if j_p else "")
                fields[role_key].setToolTip(j_p)

        if side_key == "left":
            self.hb_left_enable_chk.setChecked(True)
        else:
            self.hb_right_enable_chk.setChecked(True)
        self._set_status(u"{0}側の腕ボーンを選択から設定しました。".format(u"左" if side_key == "left" else u"右"))

    def _resolve_hb_joint_text(self, line_edit):
        tip = str(line_edit.toolTip() or "").strip()
        txt = str(line_edit.text() or "").strip()
        if tip and cmds.objExists(tip) and tip.split("|")[-1] == txt:
            return tip
        if txt and cmds.objExists(txt):
            found = cmds.ls(txt, type="joint", long=True) or []
            return found[0] if found else txt
        return ""

    def _on_hb_build_clicked(self):
        """選択された側（左/右）に肘補助ボーン・簡易コントローラー・駆動ノードを構築する。"""
        sides = []
        if self.hb_left_enable_chk.isChecked():
            sides.append("left")
        if self.hb_right_enable_chk.isChecked():
            sides.append("right")
        if not sides:
            self._set_status(u"左腕または右腕の少なくとも一方にチェックを入れてください。", error=True)
            return

        driver_mode = elbow_rig.DRIVER_MODE_RBF if self.hb_drv_rbf_rb.isChecked() else elbow_rig.DRIVER_MODE_LINEAR
        include_inner = bool(self.hb_include_inner_chk.isChecked())
        rot_ratio = float(self.hb_rot_ratio_spin.value())
        push_out = float(self.hb_push_out_spin.value())
        push_in = float(self.hb_push_in_spin.value())
        scale_boost = float(self.hb_scale_boost_spin.value())
        ctrl_scale = float(self.hb_ctrl_size_spin.value())
        bend_axis_ov = self.hb_bend_axis_combo.currentData() or "auto"
        flip_dir = bool(self.hb_flip_dir_chk.isChecked())
        bind_meshes = bool(self.hb_bind_meshes_chk.isChecked())

        built_results = []
        errors = []
        cmds.undoInfo(openChunk=True)
        try:
            for side_key in sides:
                fields = self.hb_joint_fields.get(side_key) or {}
                sh_j = self._resolve_hb_joint_text(fields["shoulder"])
                arm_j = self._resolve_hb_joint_text(fields["arm"])
                fore_j = self._resolve_hb_joint_text(fields["forearm"])
                if not arm_j or not fore_j:
                    errors.append(u"{0}側の Arm / ForeArm が未設定です。".format(u"左" if side_key == "left" else u"右"))
                    continue
                try:
                    res = elbow_rig.build_elbow_helper_rig(
                        arm_joint=arm_j,
                        forearm_joint=fore_j,
                        shoulder_joint=sh_j or None,
                        side=side_key,
                        driver_mode=driver_mode,
                        include_inner=include_inner,
                        rot_follow_ratio=rot_ratio,
                        push_out_ratio=push_out,
                        push_in_ratio=push_in,
                        scale_boost=scale_boost,
                        ctrl_size_scale=ctrl_scale,
                        bend_axis_override=bend_axis_ov,
                        flip_direction=flip_dir,
                        bind_to_meshes=bind_meshes,
                        replace_existing=True,
                        restore_original_frame=True,
                    )
                    built_results.append(res)
                except Exception as exc:
                    errors.append(u"{0}側構築失敗: {1}".format(u"左" if side_key == "left" else u"右", exc))
        finally:
            cmds.undoInfo(closeChunk=True)

        self.refresh_helper_bone_tab()

        if built_results:
            all_ctrls = []
            total_helpers = 0
            total_bound = 0
            for r in built_results:
                all_ctrls.extend(r.get("controllers") or [])
                total_helpers += len(r.get("helper_joints") or [])
                total_bound += int((r.get("bind_info") or {}).get("added_pairs", 0))
            if all_ctrls:
                try:
                    cmds.select(all_ctrls, replace=True)
                except Exception:
                    pass
            mode_label = "poseInterpolator(RBF)" if driver_mode == elbow_rig.DRIVER_MODE_RBF else "multDoubleLinear+unitConversion"
            msg = u"肘補助ボーンを作成しました（{0} / 補助骨 {1} 本 / スキン追加 {2} 件）。".format(
                mode_label, total_helpers, total_bound
            )
            detail = "\n".join(errors) if errors else None
            self._set_status(msg, error=bool(errors), detail=detail)
        else:
            self._set_status(errors[0] if errors else u"肘補助ボーンを作成できませんでした。", error=True, detail="\n".join(errors))

    def _on_hb_remove_clicked(self):
        """構築済みの肘補助ボーン・簡易コントローラー・駆動ノードを一括解除する。"""
        rigs = elbow_rig.list_existing_elbow_rigs()
        if not rigs:
            self._set_status(u"解除対象の肘補助ボーンリグがありません。")
            return
        cmds.undoInfo(openChunk=True)
        try:
            res = elbow_rig.remove_elbow_helper_rig(rig_id=None, remove_from_skin=True, restore_original_frame=True)
        finally:
            cmds.undoInfo(closeChunk=True)
        self.refresh_helper_bone_tab()
        self._set_status(
            u"肘補助ボーンを解除しました（ジョイント {0} 本 / ノード計 {1} 件を削除）。".format(
                res.get("removed_joints", 0), res.get("removed_nodes", 0)
            )
        )

    def _on_hb_select_controllers(self):
        ctrls = []
        for r in elbow_rig.list_existing_elbow_rigs():
            for it in (r.get("items") or []):
                c = it.get("ctrl_long") or it.get("ctrl_short")
                if c and cmds.objExists(c):
                    ctrls.append(c)
        if not ctrls:
            self._set_status(u"選択できる簡易コントローラーがありません。", error=True)
            return
        cmds.select(ctrls, replace=True)
        self._set_status(u"簡易コントローラーを {0} 個選択しました。".format(len(ctrls)))

    def _on_hb_select_helper_joints(self):
        joints = []
        for r in elbow_rig.list_existing_elbow_rigs():
            for it in (r.get("items") or []):
                j = it.get("joint_long") or it.get("joint_short")
                if j and cmds.objExists(j):
                    joints.append(j)
        if not joints:
            self._set_status(u"選択できる肘補助ボーンがありません。", error=True)
            return
        cmds.select(joints, replace=True)
        self._set_status(u"肘補助ボーンを {0} 本選択しました。".format(len(joints)))

    def _on_hb_bind_add_clicked(self):
        rigs = elbow_rig.list_existing_elbow_rigs()
        if not rigs:
            self._set_status(u"先に肘補助ボーンを作成してください。", error=True)
            return
        sel_meshes = self._get_selected_polygon_transforms() if hasattr(self, "_get_selected_polygon_transforms") else []
        total_added = 0
        cmds.undoInfo(openChunk=True)
        try:
            for r in rigs:
                h_jnts = [it.get("joint_long") or it.get("joint_short") for it in (r.get("items") or [])]
                seeds = [r.get("arm_long"), r.get("forearm_long")]
                res = elbow_rig.bind_helper_bones_to_meshes(
                    helper_joints=h_jnts,
                    target_meshes=sel_meshes or None,
                    seed_joints=seeds,
                )
                total_added += int(res.get("added_pairs", 0))
        finally:
            cmds.undoInfo(closeChunk=True)
        self._set_status(u"対象スキンクラスタへ補助ボーンをウェイト 0 で追加しました（新規 {0} 件）。".format(total_added))

    def _on_hb_add_rbf_pose(self):
        rig_id = self.hb_rbf_rig_combo.currentData()
        if not rig_id:
            self._set_status(u"poseInterpolator 方式で構築されたリグがありません。", error=True)
            return
        pose_name = str(self.hb_rbf_name_edit.text() or "").strip()
        falloff = float(self.hb_rbf_falloff_spin.value())
        cmds.undoInfo(openChunk=True)
        try:
            entry = elbow_rig.add_elbow_rbf_pose(rig_id=rig_id, pose_name=pose_name, falloff=falloff)
        except Exception as exc:
            self._set_status(u"RBF ポーズ登録エラー: {0}".format(exc), error=True)
            return
        finally:
            cmds.undoInfo(closeChunk=True)

        self.hb_rbf_name_edit.clear()
        self.refresh_helper_bone_tab()
        self._set_status(u"RBF 補正ポーズを登録しました: {0}".format(entry.get("label")))

    def _on_hb_remove_rbf_pose(self, rig_id, pose_id):
        cmds.undoInfo(openChunk=True)
        try:
            ok = elbow_rig.remove_elbow_rbf_pose(rig_id=rig_id, pose_id=pose_id)
        finally:
            cmds.undoInfo(closeChunk=True)
        self.refresh_helper_bone_tab()
        if ok:
            self._set_status(u"RBF 補正ポーズを削除しました: {0}".format(pose_id))
        else:
            self._set_status(u"指定の RBF 補正ポーズを削除できませんでした。", error=True)

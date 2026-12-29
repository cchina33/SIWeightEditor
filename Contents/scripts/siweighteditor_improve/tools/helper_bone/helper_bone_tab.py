# -*- coding: utf-8 -*-
"""補助ボーンタブ（肘補助ジョイントの 3 ステップ構築・専用 JSON ウェイト管理）の UI とイベント処理 Mixin。"""

import os
import subprocess
import sys

from maya import cmds

from ... import lang
from ... import qt
from ...qt import *
from . import elbow_rig
from . import rig_json_io
from . import weight_backup
from . import wire_controllers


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

        # ガイド表示（初心者向け手順と用語説明）
        guide = QLabel(
            lang.Lang(
                en=(
                    "Follow the 3 steps below on Frame 0 (A-pose) to add elbow helper joints safely without breaking existing weights or keyframes.\n"
                    "Terminology: Joint (single point/node) / Bone (segment between two joints) / Joint Chain (connected series like Shoulder-Arm-ForeArm) / Skeleton (entire character rig)."
                ),
                ja=(
                    u"0F（A ポーズ）基準で、下の 3 ステップを上から順に実行するだけで肘の補助ジョイントを安全に追加できます。\n"
                    u"補助ジョイント導入前のウェイトは専用 JSON で保護されるため、やり直し・削除しても元のウェイトを壊しません。\n"
                    u"用語：ジョイント（最小単位の点・ノード）／ボーン（ジョイント同士を結ぶ区間）／ジョイントチェーン（連なった区間）／スケルトン（全身の集合体）"
                ),
            ).output()
        )
        guide.setWordWrap(True)
        qt.change_button_color(guide, textColor=[220, 224, 232], bgColor=[48, 52, 60])
        guide.setMargin(6)
        layout.addWidget(guide)

        # モデル / ボーン修正セッション連動状態バー＋タブ移動ボタン
        session_row = QHBoxLayout()
        session_row.setContentsMargins(0, 0, 0, 0)
        session_row.setSpacing(6)

        self.hb_session_label = QLabel("")
        self.hb_session_label.setWordWrap(True)
        self.hb_session_label.setMargin(5)
        session_row.addWidget(self.hb_session_label, 1)

        self.hb_jump_model_bone_but = QPushButton(
            lang.Lang(
                en="Open 'Model / Bone Edit' ->",
                ja=u"モデル / ボーン修正タブへ →",
            ).output()
        )
        self.hb_jump_model_bone_but.setMinimumHeight(30)
        self.hb_jump_model_bone_but.setMinimumWidth(190)
        self.hb_jump_model_bone_but.clicked.connect(
            lambda _checked=False: self.jump_to_tab_by_key("model_bone")
        )
        session_row.addWidget(self.hb_jump_model_bone_but, 0)
        layout.addLayout(session_row)

        # 対象ジョイントチェーン指定グループ
        arm_box = QGroupBox(
            lang.Lang(
                en="Target Arm Joint Chain (Shoulder / Arm / ForeArm)",
                ja=u"対象の腕ジョイントチェーン（Shoulder / Arm / ForeArm）",
            ).output()
        )
        self.hb_arm_box = arm_box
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

        self.hb_detect_but = QPushButton(
            lang.Lang(en="Auto-Detect Joint Chain", ja=u"腕ジョイントチェーン自動検出").output()
        )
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
                    en="Select ForeArm joint (or Shoulder, Arm, ForeArm in order) in the viewport to fill this row.",
                    ja=u"ビューポートで ForeArm ジョイント 1 つ（または Shoulder / Arm / ForeArm の順）を選択して押すと自動入力します。",
                ).output()
            )
            pick_but.clicked.connect(lambda _checked=False, sk=side_key: self._on_hb_pick_side_from_selection(sk))
            arm_grid.addWidget(pick_but, row_idx, 4)

        arm_layout.addLayout(arm_grid)
        layout.addWidget(arm_box)

        # 3 ステップ構築＆専用 JSON 管理コンテナ（未実行時は全体ロック）
        cfg_box = QWidget(self)
        self.hb_cfg_box = cfg_box
        cfg_layout = QVBoxLayout(cfg_box)
        cfg_layout.setContentsMargins(0, 0, 0, 0)
        cfg_layout.setSpacing(8)

        self._hb_role_vertex_maps = {"outer": {}, "inner": {}, "lower": {}, "cuff": {}}
        self._hb_cuff_vertex_map = self._hb_role_vertex_maps["cuff"]

        # ステップ：腕の補助ジョイントを作成
        step1_box = QGroupBox(
            lang.Lang(
                en="Step 1: Create Arm / Sleeve Helper Joint(s) (Frame 0 Reference)",
                ja=u"ステップ 1：腕・袖の補助ジョイントを作成 (0F 基準)",
            ).output()
        )
        self.hb_step1_box = step1_box
        step1_layout = QVBoxLayout(step1_box)
        step1_layout.setSpacing(5)

        role_hdr_row = QHBoxLayout()
        role_hdr_row.addWidget(
            QLabel(lang.Lang(en="Helper Joint Roles:", ja=u"作成する補助ジョイント:").output())
        )
        role_hdr_row.addStretch(1)
        self.hb_step1_status_label = QLabel(u"未作成")
        self.hb_step1_status_label.setMargin(3)
        role_hdr_row.addWidget(self.hb_step1_status_label)
        step1_layout.addLayout(role_hdr_row)

        role_grid = QGridLayout()
        role_grid.setSpacing(4)
        self.hb_include_outer_chk = QCheckBox(
            lang.Lang(
                en="Outer Push / Volume (outer)",
                ja=u"外側張り出し用 (outer)",
            ).output()
        )
        self.hb_include_outer_chk.setChecked(True)
        self.hb_include_outer_chk.setToolTip(
            lang.Lang(
                en="Pushes outward and rotates with elbow bend to keep the outer sleeve silhouette.",
                ja=u"肘の曲げ角度に連動して外側へ移動・回転し、袖の外側張り出しを維持します。",
            ).output()
        )
        role_grid.addWidget(self.hb_include_outer_chk, 0, 0)

        self.hb_include_lower_chk = QCheckBox(
            lang.Lang(
                en="Lower Gravity Drape (lower)",
                ja=u"下側たるみ（重力）用 (lower)",
            ).output()
        )
        self.hb_include_lower_chk.setChecked(True)
        self.hb_include_lower_chk.setToolTip(
            lang.Lang(
                en="Translates downward (-Y gravity) and scales with elbow bend for sleeve drape.",
                ja=u"肘の曲げ角度に連動して下方向（重力 -Y）へ移動・スケールし、袖のたるみを表現します。",
            ).output()
        )
        role_grid.addWidget(self.hb_include_lower_chk, 0, 1)

        self.hb_include_cuff_chk = QCheckBox(
            lang.Lang(
                en="Cuff Shape Keeper (cuff)",
                ja=u"カフス形状維持用 (cuff)",
            ).output()
        )
        self.hb_include_cuff_chk.setChecked(True)
        self.hb_include_cuff_chk.setToolTip(
            lang.Lang(
                en="Parented under ForeArm near the wrist to protect folded cuffs from Hand twist distortion.",
                ja=u"前腕（ForeArm）配下の手首付近へ配置し、手首のねじれで折り返しカフスが崩れるのを防ぎます。",
            ).output()
        )
        role_grid.addWidget(self.hb_include_cuff_chk, 1, 0)

        self.hb_include_inner_chk = QCheckBox(
            lang.Lang(
                en="Inner Elbow Crease (inner)",
                ja=u"肘内側くぼみ用 (inner)",
            ).output()
        )
        self.hb_include_inner_chk.setChecked(True)
        self.hb_include_inner_chk.setToolTip(
            lang.Lang(
                en="2-stage helper on the inner crease side; rotates 50% with elbow bend and slides inward to prevent collapse.",
                ja=u"肘内側の折れ込み側へ配置し、50% 回転＋内側スライドで肘内側の潰れ・めり込みを防ぎます。",
            ).output()
        )
        role_grid.addWidget(self.hb_include_inner_chk, 1, 1)
        step1_layout.addLayout(role_grid)

        style_row = QHBoxLayout()
        style_row.addWidget(QLabel(lang.Lang(en="Rig Style:", ja=u"構造スタイル:").output()))
        self.hb_rig_style_combo = QComboBox(self)
        self.hb_rig_style_combo.addItem(
            lang.Lang(
                en="2-Stage (Purple 50% Base + Red Tip Slide)",
                ja=u"2 段構造（記事準拠：紫ベース 50% ＋ 赤先端スライド）",
            ).output(),
            "two_stage",
        )
        self.hb_rig_style_combo.addItem(
            lang.Lang(
                en="Legacy 1-Stage",
                ja=u"従来 1 段構造",
            ).output(),
            "single",
        )
        self.hb_rig_style_combo.setToolTip(
            lang.Lang(
                en="2-Stage places a purple 50% base pivot at the elbow center and offsets a red skinned tip joint to the sleeve surface.",
                ja=u"2 段構造は肘中心の紫ベースジョイントで角度の半分を回転し、その子の赤先端ジョイントを袖表面へオフセットして直線スライドさせます。",
            ).output()
        )
        style_row.addWidget(self.hb_rig_style_combo)

        style_row.addWidget(QLabel(lang.Lang(en="Surface Offset:", ja=u"袖表面オフセット率:").output()))
        self.hb_surface_offset_spin = QDoubleSpinBox(self)
        self.hb_surface_offset_spin.setRange(0.02, 0.45)
        self.hb_surface_offset_spin.setSingleStep(0.02)
        self.hb_surface_offset_spin.setValue(0.18)
        self.hb_surface_offset_spin.setToolTip(
            lang.Lang(
                en="Initial radial offset of the red tip joint from the elbow center as a ratio of upper-arm length (0.18 ~ sleeve surface).",
                ja=u"肘中心から赤先端ジョイントを袖表面方向へ離す初期オフセット率（上腕長に対する比率。0.18 で袖表面付近）。",
            ).output()
        )
        self.hb_rig_style_combo.currentIndexChanged.connect(
            lambda _idx: self.hb_surface_offset_spin.setEnabled(
                (self.hb_rig_style_combo.currentData() or "two_stage") == "two_stage"
            )
        )
        style_row.addWidget(self.hb_surface_offset_spin)
        style_row.addStretch(1)
        step1_layout.addLayout(style_row)

        parent_row = QHBoxLayout()
        parent_row.addWidget(QLabel(lang.Lang(en="Parent (Outer/Lower):", ja=u"親階層（外側・下側）:").output()))
        self.hb_parent_mode_combo = QComboBox(self)
        self.hb_parent_mode_combo.addItem(
            lang.Lang(en="Upper Arm (Arm) - Recommended", ja=u"上腕 (Arm) 配下（推奨）").output(),
            "arm",
        )
        self.hb_parent_mode_combo.addItem(
            lang.Lang(en="ForeArm (Elbow)", ja=u"前腕 (ForeArm) 配下").output(),
            "forearm",
        )
        self.hb_parent_mode_combo.setToolTip(
            lang.Lang(
                en="Choose parent joint for outer/lower/inner helpers. Cuff helper is always parented under ForeArm.",
                ja=u"外側・下側・内側補助ジョイントの親階層を選びます（カフス形状維持用は常に ForeArm 配下です）。",
            ).output()
        )
        parent_row.addWidget(self.hb_parent_mode_combo)

        parent_row.addWidget(QLabel(lang.Lang(en="Cuff Pos Ratio:", ja=u"カフス位置比率:").output()))
        self.hb_cuff_pos_spin = QDoubleSpinBox(self)
        self.hb_cuff_pos_spin.setRange(0.50, 0.98)
        self.hb_cuff_pos_spin.setSingleStep(0.02)
        self.hb_cuff_pos_spin.setValue(0.80)
        self.hb_cuff_pos_spin.setToolTip(
            lang.Lang(
                en="Position ratio along ForeArm -> Hand (0.80 = 80% toward the wrist).",
                ja=u"ForeArm から Hand への配置比率（0.80 で手首寄り 80% 位置）。",
            ).output()
        )
        self.hb_include_cuff_chk.toggled.connect(self.hb_cuff_pos_spin.setEnabled)
        parent_row.addWidget(self.hb_cuff_pos_spin)
        parent_row.addStretch(1)
        step1_layout.addLayout(parent_row)

        axis_row = QHBoxLayout()
        axis_row.addWidget(QLabel(lang.Lang(en="Bend Axis:", ja=u"曲げ回転軸:").output()))
        self.hb_bend_axis_combo = QComboBox(self)
        self.hb_bend_axis_combo.addItem(lang.Lang(en="Auto (Keyframe / A-pose)", ja=u"自動（キー／Aポーズ解析）").output(), "auto")
        for ax_opt in ("+X", "-X", "+Y", "-Y", "+Z", "-Z"):
            self.hb_bend_axis_combo.addItem(ax_opt, ax_opt)
        axis_row.addWidget(self.hb_bend_axis_combo)

        self.hb_flip_dir_chk = QCheckBox(lang.Lang(en="Flip Bend Direction", ja=u"曲げ方向を反転").output())
        axis_row.addWidget(self.hb_flip_dir_chk)
        axis_row.addStretch(1)
        step1_layout.addLayout(axis_row)

        self.hb_step1_joints_but = QPushButton(
            lang.Lang(
                en="Step 1: Create Elbow / Sleeve Helper Joint(s) (Frame 0)",
                ja=u"ステップ 1：腕・袖の補助ジョイントを作成 (0F 基準)",
            ).output()
        )
        qt.change_button_color(self.hb_step1_joints_but, textColor=[255, 255, 255], bgColor=[46, 128, 86])
        self.hb_step1_joints_but.setMinimumHeight(32)
        self.hb_step1_joints_but.clicked.connect(self._on_hb_step1_create_joints)
        step1_layout.addWidget(self.hb_step1_joints_but)
        cfg_layout.addWidget(step1_box)

        # ステップ：コントローラー（NURBS カーブ）を作成＆駆動接続
        step2_box = QGroupBox(
            lang.Lang(
                en="Step 2: Create NURBS Controller(s) & Connect Driver",
                ja=u"ステップ 2：コントローラー（NURBS カーブ）を作成＆駆動接続",
            ).output()
        )
        self.hb_step2_box = step2_box
        step2_layout = QVBoxLayout(step2_box)
        step2_layout.setSpacing(5)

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
        self.hb_step2_status_label = QLabel(u"未接続")
        self.hb_step2_status_label.setMargin(3)
        drv_row.addWidget(self.hb_step2_status_label)
        step2_layout.addLayout(drv_row)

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
        self.hb_push_out_spin.setValue(0.10)
        self.hb_push_out_spin.setToolTip(
            lang.Lang(
                en="Outward push distance at 90 deg bend as a ratio of the upper-arm bone length.",
                ja=u"肘 90 度曲げ時の外側押し出し距離（上腕ボーンの長さに対する比率）。",
            ).output()
        )
        p_grid.addWidget(self.hb_push_out_spin, 0, 3)

        p_grid.addWidget(QLabel(lang.Lang(en="Inner Push Ratio:", ja=u"内側押し出し率:").output()), 1, 0)
        self.hb_push_in_spin = QDoubleSpinBox(self)
        self.hb_push_in_spin.setRange(-0.5, 0.5)
        self.hb_push_in_spin.setSingleStep(0.01)
        self.hb_push_in_spin.setValue(0.06)
        self.hb_push_in_spin.setEnabled(True)
        self.hb_include_inner_chk.toggled.connect(self.hb_push_in_spin.setEnabled)
        p_grid.addWidget(self.hb_push_in_spin, 1, 1)

        p_grid.addWidget(QLabel(lang.Lang(en="Outer Scale Boost:", ja=u"外側スケール補正:").output()), 1, 2)
        self.hb_scale_boost_spin = QDoubleSpinBox(self)
        self.hb_scale_boost_spin.setRange(-0.5, 1.0)
        self.hb_scale_boost_spin.setSingleStep(0.02)
        self.hb_scale_boost_spin.setValue(0.06)
        p_grid.addWidget(self.hb_scale_boost_spin, 1, 3)

        p_grid.addWidget(QLabel(lang.Lang(en="Lower Push (-Y):", ja=u"下側押し出し率:").output()), 2, 0)
        self.hb_push_lower_spin = QDoubleSpinBox(self)
        self.hb_push_lower_spin.setRange(-0.5, 0.5)
        self.hb_push_lower_spin.setSingleStep(0.01)
        self.hb_push_lower_spin.setValue(0.08)
        self.hb_push_lower_spin.setToolTip(
            lang.Lang(
                en="Downward (-Y gravity) push distance at 90 deg bend as a ratio of upper-arm length.",
                ja=u"肘 90 度曲げ時の下方向（重力 -Y）移動量（上腕ボーン長に対する比率）。",
            ).output()
        )
        p_grid.addWidget(self.hb_push_lower_spin, 2, 1)

        p_grid.addWidget(QLabel(lang.Lang(en="Lower Scale Boost:", ja=u"下側スケール補正:").output()), 2, 2)
        self.hb_lower_scale_spin = QDoubleSpinBox(self)
        self.hb_lower_scale_spin.setRange(-0.5, 1.5)
        self.hb_lower_scale_spin.setSingleStep(0.02)
        self.hb_lower_scale_spin.setValue(0.12)
        self.hb_lower_scale_spin.setToolTip(
            lang.Lang(
                en="Volume scale boost at 90 deg bend for the lower sleeve drape helper.",
                ja=u"肘 90 度曲げ時の下側たるみ用スケール増加率（0.12 で 1.12 倍）。",
            ).output()
        )
        p_grid.addWidget(self.hb_lower_scale_spin, 2, 3)

        p_grid.addWidget(QLabel(lang.Lang(en="Lower Rot Follow:", ja=u"下側回転追従率:").output()), 3, 0)
        self.hb_lower_rot_ratio_spin = QDoubleSpinBox(self)
        self.hb_lower_rot_ratio_spin.setRange(-1.5, 1.5)
        self.hb_lower_rot_ratio_spin.setSingleStep(0.05)
        self.hb_lower_rot_ratio_spin.setValue(0.10)
        p_grid.addWidget(self.hb_lower_rot_ratio_spin, 3, 1)

        p_grid.addWidget(QLabel(lang.Lang(en="Controller Size:", ja=u"コントローラー倍率:").output()), 3, 2)
        self.hb_ctrl_size_spin = QDoubleSpinBox(self)
        self.hb_ctrl_size_spin.setRange(0.2, 5.0)
        self.hb_ctrl_size_spin.setSingleStep(0.1)
        self.hb_ctrl_size_spin.setValue(1.0)
        p_grid.addWidget(self.hb_ctrl_size_spin, 3, 3)

        p_grid.addWidget(QLabel(lang.Lang(en="Line Width:", ja=u"線の太さ:").output()), 4, 0)
        self.hb_ctrl_line_width_spin = QDoubleSpinBox(self)
        self.hb_ctrl_line_width_spin.setRange(0.5, 6.0)
        self.hb_ctrl_line_width_spin.setSingleStep(0.5)
        self.hb_ctrl_line_width_spin.setValue(2.0)
        p_grid.addWidget(self.hb_ctrl_line_width_spin, 4, 1)

        p_grid.addWidget(QLabel(lang.Lang(en="Controller Shape:", ja=u"コントローラー形状:").output()), 4, 2)
        self.hb_ctrl_shape_combo = QComboBox(self)
        for s_key, s_en, s_ja in wire_controllers.WIRE_SHAPE_CHOICES:
            self.hb_ctrl_shape_combo.addItem(lang.Lang(en=s_en, ja=s_ja).output(), s_key)
        self.hb_ctrl_shape_combo.setToolTip(
            lang.Lang(
                en="Select a NURBS wire controller shape ported from rig101wireControllers (default: Hexagon).",
                ja=u"rig101wireControllers 由来の NURBS ワイヤーコントローラー形状を選択できます（既定：Hexagon 六角形）。",
            ).output()
        )
        p_grid.addWidget(self.hb_ctrl_shape_combo, 4, 3)

        p_grid.addWidget(QLabel(lang.Lang(en="Scale Mode:", ja=u"スケール方式:").output()), 5, 0)
        self.hb_scale_mode_combo = QComboBox(self)
        self.hb_scale_mode_combo.addItem(
            lang.Lang(
                en="Uniform Scale (XYZ)",
                ja=u"均等スケール (XYZ)",
            ).output(),
            elbow_rig.SCALE_MODE_UNIFORM,
        )
        self.hb_scale_mode_combo.addItem(
            lang.Lang(
                en="Push Axis Only (1-Axis, Sample Style)",
                ja=u"押し出し方向のみ 1 軸",
            ).output(),
            elbow_rig.SCALE_MODE_PUSH_AXIS,
        )
        self.hb_scale_mode_combo.setToolTip(
            lang.Lang(
                en="1-Axis scales strictly along the push direction to avoid unwanted sideways puffing.",
                ja=u"1 軸スケールを選ぶと、押し出し方向のみを伸縮させ、袖の横膨らみを抑えます。",
            ).output()
        )
        p_grid.addWidget(self.hb_scale_mode_combo, 5, 1, 1, 3)
        step2_layout.addLayout(p_grid)

        self.hb_step2_ctrl_but = QPushButton(
            lang.Lang(
                en="Step 2: Create NURBS Controller(s) & Connect Driver",
                ja=u"ステップ 2：コントローラー (NURBS カーブ) を作成＆駆動接続",
            ).output()
        )
        qt.change_button_color(self.hb_step2_ctrl_but, textColor=[255, 255, 255], bgColor=[46, 118, 138])
        self.hb_step2_ctrl_but.setMinimumHeight(32)
        self.hb_step2_ctrl_but.setToolTip(
            lang.Lang(
                en="Requires Step 1 helper joints. Safe to re-run without breaking skin weights.",
                ja=u"ステップ 1 で補助ジョイントを作成した後に実行できます。ウェイトを壊さずに駆動方式やサイズを差し替えられます。",
            ).output()
        )
        self.hb_step2_ctrl_but.clicked.connect(self._on_hb_step2_attach_controllers)
        step2_layout.addWidget(self.hb_step2_ctrl_but)

        self.hb_sync_skeleton_but = QPushButton(
            lang.Lang(
                en="Re-sync Helper Positions & Drivers to Skeleton (Keep Weights)",
                ja=u"骨格位置へ補助ボーン・駆動を再同期（ウェイト・調整値保持）",
            ).output()
        )
        qt.change_button_color(self.hb_sync_skeleton_but, textColor=[215, 240, 232], bgColor=[54, 96, 86])
        self.hb_sync_skeleton_but.setMinimumHeight(28)
        self.hb_sync_skeleton_but.setToolTip(
            lang.Lang(
                en="Recomputes helper pivot/offsets and drivers from the current 0F Arm/ForeArm pose while preserving controller manual adjustments and skin weights.",
                ja=u"モデル／ボーン修正で Arm / ForeArm を動かしたあと、ウェイトやコントローラーの手動調整を保ったまま最新骨格位置へ再同期します。",
            ).output()
        )
        self.hb_sync_skeleton_but.clicked.connect(self._on_hb_sync_to_skeleton)
        step2_layout.addWidget(self.hb_sync_skeleton_but)
        cfg_layout.addWidget(step2_box)

        # 左右ミラーグループ（ステップ 2 とステップ 3 の間に配置）
        mirror_box = QGroupBox(
            lang.Lang(
                en="Mirror Helper Adjustments (Left <-> Right)",
                ja=u"左右ミラー（補助ジョイント / コントローラー調整）",
            ).output()
        )
        self.hb_mirror_box = mirror_box
        mirror_layout = QVBoxLayout(mirror_box)
        mirror_layout.setSpacing(5)

        mirror_opt_row = QHBoxLayout()
        self.hb_mirror_transform_chk = QCheckBox(
            lang.Lang(
                en="Mirror Joint / Controller Transform & Driver Values",
                ja=u"補助ジョイント・コントローラー・駆動値をミラー",
            ).output()
        )
        self.hb_mirror_transform_chk.setChecked(True)
        mirror_opt_row.addWidget(self.hb_mirror_transform_chk)

        self.hb_mirror_weights_chk = QCheckBox(
            lang.Lang(
                en="Also Mirror Helper Weights (Selected Mesh)",
                ja=u"ウェイトもミラー（選択メッシュ優先）",
            ).output()
        )
        self.hb_mirror_weights_chk.setChecked(False)
        mirror_opt_row.addWidget(self.hb_mirror_weights_chk)
        mirror_opt_row.addStretch(1)

        self.hb_mirror_status_label = QLabel(u"両側作成で有効")
        self.hb_mirror_status_label.setMargin(3)
        mirror_opt_row.addWidget(self.hb_mirror_status_label)
        mirror_layout.addLayout(mirror_opt_row)

        mirror_btn_row = QHBoxLayout()
        self.hb_mirror_l2r_but = QPushButton(
            lang.Lang(
                en="Mirror Adjustments (L -> R)",
                ja=u"調整をミラー (L → R)",
            ).output()
        )
        qt.change_button_color(self.hb_mirror_l2r_but, textColor=[255, 255, 255], bgColor=[72, 108, 146])
        self.hb_mirror_l2r_but.setMinimumHeight(30)
        self.hb_mirror_l2r_but.setToolTip(
            lang.Lang(
                en="Mirror left helper joint/controller position, rotation, scale, and driver settings to the right side across the YZ plane.",
                ja=u"左側で調整した補助ジョイント・コントローラーの位置／回転／スケールおよび駆動値を YZ 面対称で右側へミラーします。",
            ).output()
        )
        self.hb_mirror_l2r_but.clicked.connect(lambda _checked=False: self._on_hb_mirror_clicked("l2r"))
        mirror_btn_row.addWidget(self.hb_mirror_l2r_but)

        self.hb_mirror_r2l_but = QPushButton(
            lang.Lang(
                en="Mirror Adjustments (R -> L)",
                ja=u"調整をミラー (R → L)",
            ).output()
        )
        qt.change_button_color(self.hb_mirror_r2l_but, textColor=[255, 255, 255], bgColor=[72, 108, 146])
        self.hb_mirror_r2l_but.setMinimumHeight(30)
        self.hb_mirror_r2l_but.setToolTip(
            lang.Lang(
                en="Mirror right helper joint/controller position, rotation, scale, and driver settings to the left side across the YZ plane.",
                ja=u"右側で調整した補助ジョイント・コントローラーの位置／回転／スケールおよび駆動値を YZ 面対称で左側へミラーします。",
            ).output()
        )
        self.hb_mirror_r2l_but.clicked.connect(lambda _checked=False: self._on_hb_mirror_clicked("r2l"))
        mirror_btn_row.addWidget(self.hb_mirror_r2l_but)
        mirror_layout.addLayout(mirror_btn_row)
        cfg_layout.addWidget(mirror_box)

        # ステップ：インフルエンス追加＆専用 JSON ウェイト管理
        step3_box = QGroupBox(
            lang.Lang(
                en="Step 3: Add Influence & Apply Weights (Dedicated Helper JSON)",
                ja=u"ステップ 3：インフルエンスを追加＆ウェイトを適用（補助ボーン専用 JSON 管理）",
            ).output()
        )
        self.hb_step3_box = step3_box
        step3_layout = QVBoxLayout(step3_box)
        step3_layout.setSpacing(5)

        opt_row = QHBoxLayout()
        self.hb_auto_assign_weights_chk = QCheckBox(
            lang.Lang(
                en="Auto-split sleeve weights by role (outer / inner / lower / cuff; OFF = add weight 0 only)",
                ja=u"役割別（外側／内側／下側／カフス）に袖ウェイトを自動分割・割り当て（OFF でウェイト 0 追加のみ）",
            ).output()
        )
        self.hb_auto_assign_weights_chk.setChecked(True)
        opt_row.addWidget(self.hb_auto_assign_weights_chk, 1)

        # 後方互換用の隠し参照（既存呼び出しが参照してもエラーにならないよう維持）
        self.hb_bind_meshes_chk = self.hb_auto_assign_weights_chk

        self.hb_step3_status_label = QLabel(u"未追加")
        self.hb_step3_status_label.setMargin(3)
        opt_row.addWidget(self.hb_step3_status_label)
        step3_layout.addLayout(opt_row)

        # サンプル実測値ベースのウェイト強さ目安プリセット行
        preset_row = QHBoxLayout()
        preset_row.setSpacing(5)
        preset_row.addWidget(QLabel(lang.Lang(en="Strength Preset:", ja=u"強さ目安:").output()))

        self.hb_weight_preset_mild_but = QPushButton(
            lang.Lang(en="Mild (Default: 0.28 / 0.22)", ja=u"控えめ・衣装維持 (外0.28 / 内0.22)").output()
        )
        self.hb_weight_preset_mild_but.setToolTip(
            lang.Lang(
                en="Default balanced preset for character sleeves (Outer 0.28 / Inner 0.22 / Radius 0.30).",
                ja=u"キャラの袖シルエットを崩しにくい既定目安（外側 0.28 / 内側 0.22 / 影響半径 0.30）。",
            ).output()
        )
        self.hb_weight_preset_mild_but.clicked.connect(
            lambda _checked=False: self._apply_hb_weight_preset(0.28, 0.22, 0.30, 0.70)
        )
        preset_row.addWidget(self.hb_weight_preset_mild_but)

        self.hb_weight_preset_sample_but = QPushButton(
            lang.Lang(en="Sample Ref (0.46 / 0.46)", ja=u"しっかり・サンプル準拠 (外0.46 / 内0.46)").output()
        )
        self.hb_weight_preset_sample_but.setToolTip(
            lang.Lang(
                en="Max 0.467, Avg Inner 0.197 / Outer 0.121",
                ja=u"最大 0.467 / 平均: 内側 0.197・外側 0.121）を基準にしたしっかりめの目安（外側 0.46 / 内側 0.46 / 影響半径 0.35）。",
            ).output()
        )
        self.hb_weight_preset_sample_but.clicked.connect(
            lambda _checked=False: self._apply_hb_weight_preset(0.46, 0.46, 0.35, 0.70)
        )
        preset_row.addWidget(self.hb_weight_preset_sample_but)
        preset_row.addStretch(1)
        step3_layout.addLayout(preset_row)

        # 影響範囲・強さ・境界ぼかしの調整グリッド
        w_grid = QGridLayout()
        w_grid.setSpacing(4)

        w_grid.addWidget(QLabel(lang.Lang(en="Influence Radius (Axial):", ja=u"影響半径率 (軸幅):").output()), 0, 0)
        self.hb_weight_radius_spin = QDoubleSpinBox(self)
        self.hb_weight_radius_spin.setRange(0.08, 1.00)
        self.hb_weight_radius_spin.setSingleStep(0.02)
        self.hb_weight_radius_spin.setValue(0.30)
        self.hb_weight_radius_spin.setToolTip(
            lang.Lang(
                en="Axial influence range along the arm bone as a ratio of upper-arm length (0.30 = tight elbow area).",
                ja=u"肘から骨に沿ってウェイトを割り当てる幅（上腕ボーン長に対する比率。0.30 で肘周りのピンポイント範囲）。",
            ).output()
        )
        w_grid.addWidget(self.hb_weight_radius_spin, 0, 1)

        w_grid.addWidget(QLabel(lang.Lang(en="Outer/Lower Max Wt:", ja=u"外側/下側 最大Wt:").output()), 0, 2)
        self.hb_weight_max_spin = QDoubleSpinBox(self)
        self.hb_weight_max_spin.setRange(0.05, 0.80)
        self.hb_weight_max_spin.setSingleStep(0.02)
        self.hb_weight_max_spin.setValue(0.28)
        self.hb_weight_max_spin.setToolTip(
            lang.Lang(
                en="Peak weight for Outer/Lower elbow helpers (ref: max 0.467, avg 0.121).",
                ja=u"外側・下側補助ジョイントの最大ウェイト値（実測目安: 最大 0.467 / 外側平均 0.121）。",
            ).output()
        )
        w_grid.addWidget(self.hb_weight_max_spin, 0, 3)

        w_grid.addWidget(QLabel(lang.Lang(en="Inner Max Wt:", ja=u"内側 最大Wt:").output()), 1, 0)
        self.hb_inner_weight_max_spin = QDoubleSpinBox(self)
        self.hb_inner_weight_max_spin.setRange(0.05, 0.80)
        self.hb_inner_weight_max_spin.setSingleStep(0.02)
        self.hb_inner_weight_max_spin.setValue(0.22)
        self.hb_inner_weight_max_spin.setToolTip(
            lang.Lang(
                en="Peak weight for Inner elbow crease helper ( ref: max 0.467, avg 0.197).",
                ja=u"肘内側補助ジョイントの最大ウェイト値（実測目安: 最大 0.467 / 内側平均 0.197）。",
            ).output()
        )
        w_grid.addWidget(self.hb_inner_weight_max_spin, 1, 1)

        w_grid.addWidget(QLabel(lang.Lang(en="Cuff Max Wt:", ja=u"カフス 最大Wt:").output()), 1, 2)
        self.hb_cuff_max_spin = QDoubleSpinBox(self)
        self.hb_cuff_max_spin.setRange(0.10, 0.90)
        self.hb_cuff_max_spin.setSingleStep(0.05)
        self.hb_cuff_max_spin.setValue(0.70)
        w_grid.addWidget(self.hb_cuff_max_spin, 1, 3)

        w_grid.addWidget(QLabel(lang.Lang(en="Boundary Smooth:", ja=u"境界ぼかし回数:").output()), 2, 0)
        self.hb_weight_smooth_spin = QSpinBox(self)
        self.hb_weight_smooth_spin.setRange(0, 5)
        self.hb_weight_smooth_spin.setValue(1)
        self.hb_weight_smooth_spin.setToolTip(
            lang.Lang(
                en="Smooths the helper weight boundary inside its allowed region to prevent sharp creases.",
                ja=u"許可範囲の内側限定で補助ウェイトの境界をぼかし、段差や角張りを滑らかにします。",
            ).output()
        )
        w_grid.addWidget(self.hb_weight_smooth_spin, 2, 1)
        step3_layout.addLayout(w_grid)

        # 役割別（外側／下側／カフス）の頂点・フェース選択登録グリッド
        role_reg_grid = QGridLayout()
        role_reg_grid.setSpacing(4)
        self.hb_role_reg_buttons = {}
        self.hb_role_select_buttons = {}
        self.hb_role_clear_buttons = {}
        self.hb_role_status_labels = {}

        role_specs = (
            ("outer", "Outer (outer):", u"外側 (outer):", u"肘外側の頂点またはフェースを選択して登録すると、その範囲内のみへ割り当てます。"),
            ("inner", "Inner (inner):", u"内側 (inner):", u"肘内側の折れ込み側の頂点またはフェースを選択して登録すると、その範囲内のみへ割り当てます。"),
            ("lower", "Lower (lower):", u"下側 (lower):", u"袖下側の頂点またはフェースを選択して登録すると、その範囲内のみへ割り当てます。"),
            ("cuff", "Cuff (cuff):", u"カフス (cuff):", u"折り返しカフス部分の頂点またはフェースを選択して登録すると、最優先で保護します。"),
        )
        for r_idx, (r_key, r_en, r_ja, tip_ja) in enumerate(role_specs):
            role_reg_grid.addWidget(QLabel(lang.Lang(en=r_en, ja=r_ja).output()), r_idx, 0)

            reg_but = QPushButton(lang.Lang(en="Register Sel", ja=u"選択登録").output())
            reg_but.setToolTip(tip_ja)
            reg_but.clicked.connect(lambda _checked=False, rk=r_key: self._on_hb_register_role_selection(rk))
            role_reg_grid.addWidget(reg_but, r_idx, 1)

            sel_but = QPushButton(lang.Lang(en="Select", ja=u"確認").output())
            sel_but.setMaximumWidth(54)
            sel_but.setToolTip(
                lang.Lang(
                    en="Highlight registered vertices in the viewport.",
                    ja=u"登録中の頂点をビューポート上で選択して範囲を確認します。",
                ).output()
            )
            sel_but.clicked.connect(lambda _checked=False, rk=r_key: self._on_hb_select_role_vertices(rk))
            role_reg_grid.addWidget(sel_but, r_idx, 2)

            clr_but = QPushButton(lang.Lang(en="Clear", ja=u"クリア").output())
            clr_but.setMaximumWidth(56)
            clr_but.clicked.connect(lambda _checked=False, rk=r_key: self._on_hb_clear_role_selection(rk))
            role_reg_grid.addWidget(clr_but, r_idx, 3)

            st_lbl = QLabel("")
            st_lbl.setMargin(3)
            role_reg_grid.addWidget(st_lbl, r_idx, 4)

            self.hb_role_reg_buttons[r_key] = reg_but
            self.hb_role_select_buttons[r_key] = sel_but
            self.hb_role_clear_buttons[r_key] = clr_but
            self.hb_role_status_labels[r_key] = st_lbl

        role_reg_grid.setColumnStretch(4, 1)
        step3_layout.addLayout(role_reg_grid)

        # 後方互換エイリアス
        self.hb_reg_cuff_but = self.hb_role_reg_buttons["cuff"]
        self.hb_clear_cuff_but = self.hb_role_clear_buttons["cuff"]
        self.hb_cuff_status_label = self.hb_role_status_labels["cuff"]
        for r_key in ("outer", "inner", "lower", "cuff"):
            self._update_hb_role_status_label(r_key)

        self.hb_reset_from_base_chk = QCheckBox(
            lang.Lang(
                en="Reset from pre-helper base JSON before re-applying (clean retry)",
                ja=u"再適用時は導入前ベース JSON からやり直す（前回の補助ウェイトをクリア）",
            ).output()
        )
        self.hb_reset_from_base_chk.setChecked(True)
        step3_layout.addWidget(self.hb_reset_from_base_chk)

        sleeve_tip = QLabel(
            lang.Lang(
                en="Tip: Select ONLY the sleeve mesh (e.g. blazer) before Step 3 so arm skin meshes (e.g. hand) stay untouched.",
                ja=u"注意：腕の肌メッシュ（hand 等）を歪ませないため、ステップ 3 実行時はビューポートで袖メッシュ（blazer 等）のみを選択してください。",
            ).output()
        )
        sleeve_tip.setWordWrap(True)
        qt.change_button_color(sleeve_tip, textColor=[228, 212, 168], bgColor=[56, 52, 42])
        sleeve_tip.setMargin(4)
        step3_layout.addWidget(sleeve_tip)

        self.hb_step3_weight_but = QPushButton(
            lang.Lang(
                en="Step 3: Backup Original JSON, Add Influence & Apply Weights",
                ja=u"ステップ 3：導入前 JSON 退避＆インフルエンス追加・ウェイト適用",
            ).output()
        )
        qt.change_button_color(self.hb_step3_weight_but, textColor=[255, 255, 255], bgColor=[56, 102, 168])
        self.hb_step3_weight_but.setMinimumHeight(32)
        self.hb_step3_weight_but.setToolTip(
            lang.Lang(
                en="Saves pre-helper weights to dedicated _helper_bone_weights JSON before adding influences.",
                ja=u"インフルエンス追加の直前に導入前ウェイトを _helper_bone_weights フォルダへ自動退避し、安全にウェイトを追加します。",
            ).output()
        )
        self.hb_step3_weight_but.clicked.connect(self._on_hb_step3_apply_weights)
        step3_layout.addWidget(self.hb_step3_weight_but)

        # 専用 JSON 操作ボタン行
        json_row = QHBoxLayout()
        self.hb_save_helper_json_but = QPushButton(
            lang.Lang(en="Save Helper JSON", ja=u"補助ウェイトを JSON 保存").output()
        )
        self.hb_save_helper_json_but.clicked.connect(self._on_hb_save_helper_json)
        json_row.addWidget(self.hb_save_helper_json_but)

        self.hb_load_helper_json_but = QPushButton(
            lang.Lang(en="Restore Helper JSON", ja=u"補助ウェイトを JSON 復元").output()
        )
        self.hb_load_helper_json_but.clicked.connect(self._on_hb_load_helper_json)
        json_row.addWidget(self.hb_load_helper_json_but)

        self.hb_restore_base_json_but = QPushButton(
            lang.Lang(en="Restore Pre-Helper JSON", ja=u"導入前ウェイトへ戻す (JSON)").output()
        )
        qt.change_button_color(self.hb_restore_base_json_but, textColor=[255, 240, 210], bgColor=[132, 92, 46])
        self.hb_restore_base_json_but.clicked.connect(self._on_hb_restore_base_json)
        json_row.addWidget(self.hb_restore_base_json_but)

        self.hb_open_json_dir_but = QPushButton(
            lang.Lang(en="Open JSON Folder", ja=u"専用 JSON フォルダ").output()
        )
        self.hb_open_json_dir_but.clicked.connect(self._on_hb_open_json_dir)
        json_row.addWidget(self.hb_open_json_dir_but)
        step3_layout.addLayout(json_row)

        # 選択・解除ユーティリティ行
        util_row = QHBoxLayout()
        self.hb_sel_ctrl_but = QPushButton(
            lang.Lang(en="Select Controllers", ja=u"コントローラーを選択").output()
        )
        self.hb_sel_ctrl_but.clicked.connect(self._on_hb_select_controllers)
        util_row.addWidget(self.hb_sel_ctrl_but)

        self.hb_sel_jnt_but = QPushButton(
            lang.Lang(en="Select Helper Joints", ja=u"補助ジョイントを選択（ウェイト用）").output()
        )
        self.hb_sel_jnt_but.clicked.connect(self._on_hb_select_helper_joints)
        util_row.addWidget(self.hb_sel_jnt_but)

        self.hb_remove_but = QPushButton(
            lang.Lang(en="Remove (Restore Original Weights)", ja=u"解除（導入前ウェイト復元＆削除）").output()
        )
        qt.change_button_color(self.hb_remove_but, textColor=[255, 235, 235], bgColor=[142, 62, 62])
        self.hb_remove_but.clicked.connect(self._on_hb_remove_clicked)
        util_row.addWidget(self.hb_remove_but)
        step3_layout.addLayout(util_row)

        cfg_layout.addWidget(step3_box)
        layout.addWidget(cfg_box)

        # 補助ボーン構成 JSON の外部書き出し／読み込みグループ（フェーズに関わらず利用可能）
        rig_io_box = QGroupBox(
            lang.Lang(
                en="Helper Rig Config JSON (Export / Import Structure, Driver & Manual Adjustments)",
                ja=u"補助ボーン構成 JSON（構造・駆動パラメータ・手動調整値 TRS / 属性の書き出し＆読み込み）",
            ).output()
        )
        self.hb_rig_io_box = rig_io_box
        rig_io_layout = QHBoxLayout(rig_io_box)
        rig_io_layout.setContentsMargins(6, 5, 6, 5)
        rig_io_layout.setSpacing(6)

        self.hb_export_rig_json_but = QPushButton(
            lang.Lang(en="Export Rig Config JSON...", ja=u"構成を JSON 書き出し...").output()
        )
        qt.change_button_color(self.hb_export_rig_json_but, textColor=[220, 240, 230], bgColor=[50, 92, 74])
        self.hb_export_rig_json_but.setMinimumHeight(28)
        self.hb_export_rig_json_but.setToolTip(
            lang.Lang(
                en="Export current elbow helper rig structure, driver/scale mode, controller manual TRS & attributes, and registered role vertices to an external .json file.",
                ja=u"構築済みの補助ボーン構成（2段/1段・駆動方式・スケール方式・コントローラー手動TRS/属性・登録頂点）を外部 .json ファイルへ書き出します。",
            ).output()
        )
        self.hb_export_rig_json_but.clicked.connect(self._on_hb_export_rig_json)
        rig_io_layout.addWidget(self.hb_export_rig_json_but)

        self.hb_import_rig_json_but = QPushButton(
            lang.Lang(en="Import Rig Config JSON...", ja=u"構成を JSON 読み込み...").output()
        )
        qt.change_button_color(self.hb_import_rig_json_but, textColor=[220, 236, 250], bgColor=[52, 86, 118])
        self.hb_import_rig_json_but.setMinimumHeight(28)
        self.hb_import_rig_json_but.setToolTip(
            lang.Lang(
                en="Rebuild helper joints, controllers, drivers, and manual TRS/attribute adjustments from a saved rig config .json file.",
                ja=u"保存済みの補助ボーン構成 .json から、ジョイント・コントローラー・駆動・手動調整値（TRS/属性）および登録頂点を現在シーンへ復元します。",
            ).output()
        )
        self.hb_import_rig_json_but.clicked.connect(self._on_hb_import_rig_json)
        rig_io_layout.addWidget(self.hb_import_rig_json_but)

        self.hb_open_rig_json_dir_but = QPushButton(
            lang.Lang(en="Open Config Folder", ja=u"構成 JSON フォルダ").output()
        )
        self.hb_open_rig_json_dir_but.setMinimumHeight(28)
        self.hb_open_rig_json_dir_but.clicked.connect(self._on_hb_open_rig_json_dir)
        rig_io_layout.addWidget(self.hb_open_rig_json_dir_but)
        layout.addWidget(rig_io_box)

        # 構築済みリグ状態＆poseInterpolator (RBF) ポーズ調整グループ（折り畳み式）
        rbf_container = QFrame(self)
        rbf_container.setFrameShape(QFrame.StyledPanel)
        rbf_outer_layout = QVBoxLayout(rbf_container)
        rbf_outer_layout.setContentsMargins(4, 4, 4, 4)
        rbf_outer_layout.setSpacing(4)

        self.hb_rbf_toggle_but = QPushButton(self)
        self.hb_rbf_toggle_but.setCheckable(True)
        self.hb_rbf_toggle_but.setChecked(False)
        self.hb_rbf_toggle_but.setMinimumHeight(26)
        self.hb_rbf_toggle_but.setStyleSheet("text-align: left; padding-left: 6px; font-weight: bold;")
        qt.change_button_color(self.hb_rbf_toggle_but, textColor=[215, 224, 236], bgColor=[54, 58, 66])
        self.hb_rbf_toggle_but.toggled.connect(self._on_hb_toggle_rbf_section)
        rbf_outer_layout.addWidget(self.hb_rbf_toggle_but)

        self.hb_rbf_collapsible_body = QWidget(rbf_container)
        rbf_layout = QVBoxLayout(self.hb_rbf_collapsible_body)
        rbf_layout.setContentsMargins(4, 4, 4, 4)
        rbf_layout.setSpacing(5)

        status_row = QHBoxLayout()
        self.hb_active_summary_label = QLabel(
            lang.Lang(en="No elbow helper rig built yet.", ja=u"構築済みの肘補助ジョイントリグはありません。").output()
        )
        self.hb_active_summary_label.setWordWrap(True)
        status_row.addWidget(self.hb_active_summary_label, 1)

        self.hb_refresh_but = QPushButton(lang.Lang(en="Refresh", ja=u"状態更新").output())
        self.hb_refresh_but.clicked.connect(self._on_hb_refresh_clicked)
        status_row.addWidget(self.hb_refresh_but)
        rbf_layout.addLayout(status_row)

        self.hb_rbf_controls_widget = QWidget(self.hb_rbf_collapsible_body)
        rbf_ctrl_layout = QVBoxLayout(self.hb_rbf_controls_widget)
        rbf_ctrl_layout.setContentsMargins(0, 0, 0, 0)
        rbf_ctrl_layout.setSpacing(5)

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
        rbf_ctrl_layout.addLayout(rbf_add_row)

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
        rbf_ctrl_layout.addWidget(self.hb_rbf_table)

        rbf_layout.addWidget(self.hb_rbf_controls_widget)
        rbf_outer_layout.addWidget(self.hb_rbf_collapsible_body)
        self._on_hb_toggle_rbf_section(False)

        layout.addWidget(rbf_container)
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

    def _ensure_model_bone_editing_for_helper_bone(self):
        """このタブのステップ 1 操作の前にモデル / ボーン修正が実行中か検証し、未実行時は案内を表示して中止する。"""
        if self._is_model_bone_editing_active():
            return True
        self._update_helper_bone_session_banner()
        self._set_status(
            lang.Lang(
                en="Model / Bone Edit is not active. Switch to the 'Model / Bone Edit' tab and run 'Start Editing' first.",
                ja=u"モデル / ボーン修正が実行されていません。先に「モデル / ボーン修正」タブへ移動し、「修正開始」を実行してください。",
            ).output(),
            error=True,
        )
        return False

    def _has_active_skin_cluster_for_helper_bone(self, summary=None):
        """対象メッシュ（またはシーン選択メッシュ）に有効なスキンクラスタが存在するか返す。"""
        sel_meshes = self._get_selected_polygon_transforms() if hasattr(self, "_get_selected_polygon_transforms") else []
        if sel_meshes:
            for m in sel_meshes:
                if elbow_rig._get_skin_cluster_for_mesh(m):
                    return True
        st = summary if summary is not None else elbow_rig.get_elbow_rig_summary_status()
        return bool(st.get("has_skin_cluster"))

    def _on_hb_sync_to_skeleton(self):
        """現在の 0F 骨格位置・角度に合わせて補助ボーン・コントローラー・駆動を再同期する。"""
        try:
            res = elbow_rig.sync_elbow_helpers_after_bone_edit(restore_original_frame=True)
            self.refresh_helper_bone_tab()
            synced = int(res.get("synced_rigs", 0))
            if synced <= 0:
                self._set_status(
                    lang.Lang(
                        en="No elbow helper rig found to sync.",
                        ja=u"再同期対象の補助ボーンリグが見つかりませんでした。",
                    ).output(),
                    error=True,
                )
                return
            msg = lang.Lang(
                en="Synced {0} helper rig(s) ({1} joint(s)) to current skeleton.",
                ja=u"補助ボーンリグ {0} 組（{1} ジョイント）を現在の骨格位置へ再同期しました。",
            ).output().format(synced, int(res.get("updated_joints", 0)))
            detail = "\n".join(res.get("warnings") or [])
            self._set_status(msg, error=False, detail=detail or None)
        except Exception as exc:
            self._set_status(
                lang.Lang(
                    en="Helper sync error: {0}",
                    ja=u"補助ボーン再同期エラー: {0}",
                ).output().format(exc),
                error=True,
            )

    def _on_hb_refresh_clicked(self):
        """状態更新ボタン押下時にモデル修正状態とリグ一覧を最新化する。"""
        if hasattr(self, "reload_record_list"):
            try:
                self.reload_record_list()
            except Exception:
                pass
        self.refresh_helper_bone_tab()

    def _update_helper_bone_session_banner(self, summary=None):
        if not hasattr(self, "hb_session_label"):
            return
        st = summary if summary is not None else elbow_rig.get_elbow_rig_summary_status()
        is_editing = self._is_model_bone_editing_active()
        has_joints = bool(st.get("has_joints"))
        has_ctrls = bool(st.get("has_controllers"))
        has_skin = bool(st.get("has_skin_cluster"))
        has_json = bool(st.get("has_base_json") or st.get("has_helper_json"))
        has_existing_rig = has_joints or has_ctrls

        if is_editing:
            if has_skin:
                text_ja = (
                    u"状態：モデル / ボーン修正を実行中\n"
                    u"この「補助ボーン」タブの下にあるステップ 1・2 を実行できます。スキンクラスタがある対象はステップ 3 も実行できます。"
                )
                text_en = (
                    "Status: Model / Bone Edit ACTIVE\n"
                    "You can run Step 1 & Step 2 below in this tab. Step 3 is also available for meshes with a skinCluster."
                )
                btn_ja = u"モデル / ボーン修正へ移動 →"
                btn_en = "Open 'Model / Bone Edit' ->"
                btn_tip_ja = u"「モデル / ボーン修正」タブへ戻ります。"
                btn_tip_en = "Return to the 'Model / Bone Edit' tab."
            else:
                text_ja = (
                    u"状態：モデル / ボーン修正を実行中（一時アンバインド中）\n"
                    u"この「補助ボーン」タブの下にあるステップ 1・2 を実行できます。ステップ 3 は「モデル / ボーン修正」タブで再バインドすると有効になります。"
                )
                text_en = (
                    "Status: Model / Bone Edit ACTIVE (temporarily unbound)\n"
                    "Run Step 1 & Step 2 below in this tab. Step 3 unlocks after rebinding in the 'Model / Bone Edit' tab."
                )
                btn_ja = u"モデル / ボーン修正へ移動 →"
                btn_en = "Open 'Model / Bone Edit' ->"
                btn_tip_ja = u"再バインド操作のため「モデル / ボーン修正」タブへ戻ります。"
                btn_tip_en = "Return to 'Model / Bone Edit' tab to rebind."
            self.hb_session_label.setText(lang.Lang(en=text_en, ja=text_ja).output())
            qt.change_button_color(self.hb_session_label, textColor=[170, 236, 190], bgColor=[38, 54, 44])
            if hasattr(self, "hb_jump_model_bone_but"):
                self.hb_jump_model_bone_but.setText(lang.Lang(en=btn_en, ja=btn_ja).output())
                self.hb_jump_model_bone_but.setToolTip(lang.Lang(en=btn_tip_en, ja=btn_tip_ja).output())
                qt.change_button_color(self.hb_jump_model_bone_but, textColor=[215, 235, 222], bgColor=[48, 86, 66])
        elif has_existing_rig or has_json:
            if has_skin:
                text_ja = (
                    u"状態：ウェイト・調整フェーズ（スキンあり）\n"
                    u"このタブのステップ 1 はロック中です。ステップ 2（再接続）・ステップ 3（ウェイト適用・専用 JSON 管理）・RBF 調整・解除を実行できます。"
                )
                text_en = (
                    "Status: Weight / Tuning Phase (skinCluster ready)\n"
                    "Step 1 in this tab is locked. Step 2 tuning, Step 3 weights & dedicated JSON, RBF tuning, and safe removal are enabled."
                )
            else:
                text_ja = (
                    u"状態：再バインド待ち（スキンクラスタ未検出）\n"
                    u"このタブのステップ 1 はロック中です。先に「モデル / ボーン修正」タブで再バインドを実行すると、ステップ 3 が利用できます。"
                )
                text_en = (
                    "Status: Waiting for Rebind (no skinCluster found)\n"
                    "Step 1 in this tab is locked. Rebind in the 'Model / Bone Edit' tab to unlock Step 3."
                )
            self.hb_session_label.setText(lang.Lang(en=text_en, ja=text_ja).output())
            qt.change_button_color(self.hb_session_label, textColor=[170, 224, 240], bgColor=[36, 56, 66])
            if hasattr(self, "hb_jump_model_bone_but"):
                self.hb_jump_model_bone_but.setText(lang.Lang(en="Open 'Model / Bone Edit' ->", ja=u"モデル / ボーン修正タブへ →").output())
                self.hb_jump_model_bone_but.setToolTip(
                    lang.Lang(
                        en="Switch to the 'Model / Bone Edit' tab.",
                        ja=u"「モデル / ボーン修正」タブへ切り替えます。",
                    ).output()
                )
                qt.change_button_color(self.hb_jump_model_bone_but, textColor=[215, 235, 245], bgColor=[48, 84, 102])
        else:
            self.hb_session_label.setText(
                lang.Lang(
                    en=(
                        "Status: LOCKED (no helper joints yet)\n"
                        "Open the 'Model / Bone Edit' tab from the right button and run 'Start Editing' first."
                    ),
                    ja=(
                        u"状態：ロック中（作成済みの補助ジョイントなし）\n"
                        u"先に右のボタンから「モデル / ボーン修正」タブへ移動し、「修正開始」を実行してください。"
                    ),
                ).output()
            )
            qt.change_button_color(self.hb_session_label, textColor=[255, 195, 130], bgColor=[68, 42, 38])
            if hasattr(self, "hb_jump_model_bone_but"):
                self.hb_jump_model_bone_but.setText(lang.Lang(en="Open 'Model / Bone Edit' ->", ja=u"モデル / ボーン修正タブへ →").output())
                self.hb_jump_model_bone_but.setToolTip(
                    lang.Lang(
                        en="Switch to the 'Model / Bone Edit' tab to run 'Start Editing'.",
                        ja=u"「修正開始」を実行するため「モデル / ボーン修正」タブへ移動します。",
                    ).output()
                )
                qt.change_button_color(self.hb_jump_model_bone_but, textColor=[255, 255, 255], bgColor=[168, 88, 52])

        # フェーズ別のグループ有効化制御（親 hb_cfg_box は有効に保ち、各ステップカードを個別に制御する）
        if hasattr(self, "hb_cfg_box") and self.hb_cfg_box is not None:
            self.hb_cfg_box.setEnabled(True)
        if hasattr(self, "hb_arm_box") and self.hb_arm_box is not None:
            self.hb_arm_box.setEnabled(is_editing)
        if hasattr(self, "hb_step1_box") and self.hb_step1_box is not None:
            self.hb_step1_box.setEnabled(is_editing)
        if hasattr(self, "hb_step2_box") and self.hb_step2_box is not None:
            self.hb_step2_box.setEnabled(has_joints)
        if hasattr(self, "hb_mirror_box") and self.hb_mirror_box is not None:
            rig_sides = {r.get("side") for r in (st.get("rigs") or [])}
            has_both_sides = ("left" in rig_sides) and ("right" in rig_sides)
            self.hb_mirror_box.setEnabled(has_both_sides)
        if hasattr(self, "hb_step3_box") and self.hb_step3_box is not None:
            self.hb_step3_box.setEnabled(has_existing_rig or has_json)
        if hasattr(self, "hb_rbf_controls_widget") and self.hb_rbf_controls_widget is not None:
            has_rbf_rig = any(
                r.get("driver_mode") == elbow_rig.DRIVER_MODE_RBF
                for r in (st.get("rigs") or [])
            )
            self.hb_rbf_controls_widget.setEnabled(has_rbf_rig)

    def _set_step_badge(self, label_widget, done, done_text, pending_text, warn=False):
        if label_widget is None:
            return
        if done:
            label_widget.setText(done_text)
            qt.change_button_color(label_widget, textColor=[175, 240, 195], bgColor=[38, 66, 48])
        elif warn:
            label_widget.setText(pending_text)
            qt.change_button_color(label_widget, textColor=[255, 208, 145], bgColor=[78, 56, 36])
        else:
            label_widget.setText(pending_text)
            qt.change_button_color(label_widget, textColor=[215, 218, 226], bgColor=[56, 60, 68])

    def refresh_helper_bone_tab(self):
        """構築済みリグ状態・3 ステップバッジ・ボタン有効状態・RBF ポーズ表を最新化する。"""
        summary = elbow_rig.get_elbow_rig_summary_status()
        self._update_helper_bone_session_banner(summary=summary)
        if not hasattr(self, "hb_active_summary_label"):
            return

        rigs = summary.get("rigs") or []

        has_joints = bool(summary.get("has_joints"))
        has_ctrls = bool(summary.get("has_controllers"))
        has_skin = bool(summary.get("has_skin_cluster"))
        in_skin = bool(summary.get("in_skin"))
        has_base_json = bool(summary.get("has_base_json"))
        has_helper_json = bool(summary.get("has_helper_json"))

        self._set_step_badge(
            getattr(self, "hb_step1_status_label", None),
            has_joints,
            u"作成済み",
            u"未作成",
        )
        self._set_step_badge(
            getattr(self, "hb_step2_status_label", None),
            has_ctrls,
            u"接続済み",
            u"未接続",
        )
        if in_skin:
            self._set_step_badge(
                getattr(self, "hb_step3_status_label", None),
                True,
                u"スキン登録済み",
                u"未登録",
            )
        elif has_joints and not has_skin:
            self._set_step_badge(
                getattr(self, "hb_step3_status_label", None),
                False,
                u"スキン登録済み",
                u"再バインド待ち",
                warn=True,
            )
        else:
            self._set_step_badge(
                getattr(self, "hb_step3_status_label", None),
                False,
                u"スキン登録済み",
                u"未登録",
            )

        # フェーズと前提条件に応じたボタン有効制御
        rig_sides = {r.get("side") for r in rigs}
        has_both_sides = ("left" in rig_sides) and ("right" in rig_sides)
        self._set_step_badge(
            getattr(self, "hb_mirror_status_label", None),
            has_both_sides,
            u"左右ミラー可",
            u"片側のみ（両側作成で有効）" if has_joints else u"両側作成で有効",
            warn=(has_joints and not has_both_sides),
        )
        if hasattr(self, "hb_mirror_l2r_but"):
            self.hb_mirror_l2r_but.setEnabled(has_both_sides)
        if hasattr(self, "hb_mirror_r2l_but"):
            self.hb_mirror_r2l_but.setEnabled(has_both_sides)
        if hasattr(self, "hb_mirror_weights_chk"):
            self.hb_mirror_weights_chk.setEnabled(has_both_sides and has_skin)
            if not has_skin:
                self.hb_mirror_weights_chk.setChecked(False)

        if hasattr(self, "hb_step2_ctrl_but"):
            self.hb_step2_ctrl_but.setEnabled(has_joints)
        if hasattr(self, "hb_sync_skeleton_but"):
            self.hb_sync_skeleton_but.setEnabled(has_joints)
        if hasattr(self, "hb_step3_weight_but"):
            can_step3 = has_joints and has_skin
            self.hb_step3_weight_but.setEnabled(can_step3)
            if has_joints and not has_skin:
                self.hb_step3_weight_but.setToolTip(
                    lang.Lang(
                        en="No skinCluster found (temporarily unbound). Rebind in the 'Model / Bone Edit' tab first.",
                        ja=u"一時アンバインド中などでスキンクラスタが見つかりません。先に「モデル / ボーン修正」タブで再バインドを実行してください。",
                    ).output()
                )
            else:
                self.hb_step3_weight_but.setToolTip(
                    lang.Lang(
                        en="Saves pre-helper weights to dedicated _helper_bone_weights JSON before adding influences.",
                        ja=u"インフルエンス追加の直前に導入前ウェイトを _helper_bone_weights フォルダへ自動退避し、安全にウェイトを追加します。",
                    ).output()
                )
        if hasattr(self, "hb_sel_ctrl_but"):
            self.hb_sel_ctrl_but.setEnabled(has_ctrls)
        if hasattr(self, "hb_sel_jnt_but"):
            self.hb_sel_jnt_but.setEnabled(has_joints)
        if hasattr(self, "hb_remove_but"):
            self.hb_remove_but.setEnabled(has_joints or has_ctrls)
        if hasattr(self, "hb_save_helper_json_but"):
            self.hb_save_helper_json_but.setEnabled(has_skin)
        if hasattr(self, "hb_load_helper_json_but"):
            self.hb_load_helper_json_but.setEnabled(has_helper_json and has_skin)
        if hasattr(self, "hb_restore_base_json_but"):
            self.hb_restore_base_json_but.setEnabled(has_base_json and has_skin)
        if hasattr(self, "hb_export_rig_json_but"):
            self.hb_export_rig_json_but.setEnabled(has_joints)
        if hasattr(self, "hb_import_rig_json_but"):
            self.hb_import_rig_json_but.setEnabled(True)

        if not rigs:
            self.hb_active_summary_label.setText(
                lang.Lang(
                    en="No elbow helper rig built yet. Start with Step 1.",
                    ja=u"構築済みの肘補助ジョイントリグはありません。ステップ 1 から実行してください。",
                ).output()
            )
        else:
            parts = []
            for r in rigs:
                side_s = u"左" if r.get("side") == "left" else u"右"
                st = r.get("status") or {}
                stage_s = {
                    "joints_only": u"ステップ 1 済（ジョイントのみ）",
                    "rig_ready": u"ステップ 2 済（コントローラー接続済）",
                    "weighted": u"ステップ 3 済（スキン登録済）",
                }.get(st.get("stage"), "")
                drv_mode = r.get("driver_mode") or ""
                if drv_mode == elbow_rig.DRIVER_MODE_RBF:
                    drv_s = "poseInterpolator(RBF)"
                elif drv_mode == elbow_rig.DRIVER_MODE_LINEAR:
                    drv_s = "multDoubleLinear+unitConversion"
                else:
                    drv_s = u"駆動未接続"
                style_s = u"2段" if r.get("rig_style", "single") == "two_stage" else u"1段"
                sign_s = "+" if float(r.get("bend_sign", 1.0)) >= 0 else "-"
                ax_s = "{0}{1}".format(sign_s, r.get("bend_axis", "Y"))
                j_names = ", ".join(it.get("joint_short", "") for it in (r.get("items") or []))
                json_s = u"保護JSON:あり" if st.get("has_base_json") else u"保護JSON:未保存"
                parts.append(u"[{0}/{1}] {2} / {3} / 軸:{4} / {5} / ジョイント: {6}".format(
                    side_s, style_s, stage_s, drv_s, ax_s, json_s, j_names
                ))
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

    def _get_selected_sides(self):
        sides = []
        if self.hb_left_enable_chk.isChecked():
            sides.append("left")
        if self.hb_right_enable_chk.isChecked():
            sides.append("right")
        return sides

    def _on_hb_auto_detect(self, silent=False):
        """シーンから左右の腕ジョイントチェーン（Shoulder / Arm / ForeArm）を自動検出して欄へ反映する。"""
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
                    u"腕ジョイントチェーンを自動検出しました（対象: {0}）。".format(", ".join(found_sides))
                )
            else:
                self._set_status(
                    u"腕ジョイントチェーンを自動検出できませんでした。ビューポートでジョイントを選択して「選択取得」を押してください。",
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
        self._set_status(u"{0}側の腕ジョイントチェーンを選択から設定しました。".format(u"左" if side_key == "left" else u"右"))

    def _resolve_hb_joint_text(self, line_edit):
        tip = str(line_edit.toolTip() or "").strip()
        txt = str(line_edit.text() or "").strip()
        if tip and cmds.objExists(tip) and tip.split("|")[-1] == txt:
            return tip
        if txt and cmds.objExists(txt):
            found = cmds.ls(txt, type="joint", long=True) or []
            return found[0] if found else txt
        return ""

    def _get_hb_role_vertex_map(self, role_key):
        maps = getattr(self, "_hb_role_vertex_maps", None)
        if not isinstance(maps, dict):
            maps = {"outer": {}, "inner": {}, "lower": {}, "cuff": {}}
            self._hb_role_vertex_maps = maps
        if role_key == "cuff" and getattr(self, "_hb_cuff_vertex_map", None):
            if self._hb_cuff_vertex_map is not maps.get("cuff"):
                maps["cuff"] = dict(self._hb_cuff_vertex_map)
        return maps.get(role_key) or {}

    def _collect_registered_role_meshes(self):
        meshes = []
        seen = set()
        for rk in ("outer", "inner", "lower", "cuff"):
            rmap = self._get_hb_role_vertex_map(rk)
            for m in rmap.keys():
                if m not in seen and cmds.objExists(m):
                    seen.add(m)
                    meshes.append(m)
        return meshes

    def _update_hb_role_status_label(self, role_key):
        lbl_map = getattr(self, "hb_role_status_labels", None) or {}
        lbl = lbl_map.get(role_key)
        if lbl is None:
            return
        rmap = self._get_hb_role_vertex_map(role_key)
        total_v = sum(len(v) for v in rmap.values())
        sel_but = (getattr(self, "hb_role_select_buttons", None) or {}).get(role_key)
        if sel_but is not None:
            sel_but.setEnabled(total_v > 0)

        auto_ja = u"未登録（比率で自動推定）" if role_key == "cuff" else u"未登録（半径で自動推定）"
        auto_en = "Auto (wrist ratio)" if role_key == "cuff" else "Auto (radius)"
        if total_v > 0:
            m_names = ", ".join(k.split("|")[-1] for k in rmap.keys())
            lbl.setText(
                lang.Lang(
                    en="Registered: {0} vtx ({1})".format(total_v, m_names),
                    ja=u"登録済: {0} 頂点 ({1})".format(total_v, m_names),
                ).output()
            )
            qt.change_button_color(lbl, textColor=[175, 240, 195], bgColor=[38, 66, 48])
        else:
            lbl.setText(lang.Lang(en=auto_en, ja=auto_ja).output())
            qt.change_button_color(lbl, textColor=[215, 218, 226], bgColor=[56, 60, 68])

    def _on_hb_register_role_selection(self, role_key):
        """現在ビューポートで選択中の頂点・フェースを指定役割の割り当て範囲として登録する。"""
        role_ja = {
            "outer": u"外側 (outer)",
            "inner": u"内側 (inner)",
            "lower": u"下側 (lower)",
            "cuff": u"カフス (cuff)",
        }.get(role_key, role_key)
        vmap = elbow_rig.collect_vertex_indices_from_selection()
        if not vmap:
            self._set_status(
                u"{0} の範囲として登録する頂点またはフェースをビューポートで選択してから押してください。".format(role_ja),
                error=True,
            )
            return
        if not isinstance(getattr(self, "_hb_role_vertex_maps", None), dict):
            self._hb_role_vertex_maps = {"outer": {}, "inner": {}, "lower": {}, "cuff": {}}
        self._hb_role_vertex_maps[role_key] = vmap
        if role_key == "cuff":
            self._hb_cuff_vertex_map = vmap
        self._update_hb_role_status_label(role_key)
        total_v = sum(len(v) for v in vmap.values())
        m_names = ", ".join(k.split("|")[-1] for k in vmap.keys())
        self._set_status(
            u"{0} の割り当て範囲を登録しました（{1} 頂点 / メッシュ: {2}）。ステップ 3 実行時にこの範囲内のみへ割り当てます。".format(
                role_ja, total_v, m_names
            )
        )

    def _on_hb_select_role_vertices(self, role_key):
        """登録済みの指定役割頂点をビューポート上で選択して確認する。"""
        role_ja = {
            "outer": u"外側 (outer)",
            "inner": u"内側 (inner)",
            "lower": u"下側 (lower)",
            "cuff": u"カフス (cuff)",
        }.get(role_key, role_key)
        rmap = self._get_hb_role_vertex_map(role_key)
        comps = []
        for mesh_p, indices in rmap.items():
            if not cmds.objExists(mesh_p):
                continue
            for vi in indices:
                comps.append("{0}.vtx[{1}]".format(mesh_p, int(vi)))
        if not comps:
            self._set_status(u"{0} に登録済みの頂点がありません。".format(role_ja), error=True)
            return
        cmds.select(comps, replace=True)
        self._set_status(u"{0} の登録頂点 {1} 個を選択しました。".format(role_ja, len(comps)))

    def _on_hb_clear_role_selection(self, role_key):
        """登録済みの指定役割範囲をクリアする。"""
        role_ja = {
            "outer": u"外側 (outer)",
            "inner": u"内側 (inner)",
            "lower": u"下側 (lower)",
            "cuff": u"カフス (cuff)",
        }.get(role_key, role_key)
        if not isinstance(getattr(self, "_hb_role_vertex_maps", None), dict):
            self._hb_role_vertex_maps = {"outer": {}, "inner": {}, "lower": {}, "cuff": {}}
        self._hb_role_vertex_maps[role_key] = {}
        if role_key == "cuff":
            self._hb_cuff_vertex_map = {}
        self._update_hb_role_status_label(role_key)
        self._set_status(u"{0} の範囲登録をクリアしました（ステップ 3 では自動推定を使用します）。".format(role_ja))

    def _update_hb_cuff_status_label(self):
        self._update_hb_role_status_label("cuff")

    def _on_hb_register_cuff_selection(self):
        """後方互換ラッパ：現在選択中の頂点・フェースをカフス範囲として登録する。"""
        self._on_hb_register_role_selection("cuff")

    def _on_hb_clear_cuff_selection(self):
        """後方互換ラッパ：登録済みのカフス範囲をクリアする。"""
        self._on_hb_clear_role_selection("cuff")

    def _on_hb_step1_create_joints(self):
        """ステップ実行：0F 基準で腕・袖の補助ジョイントを作成する。"""
        if not self._ensure_model_bone_editing_for_helper_bone():
            return
        sides = self._get_selected_sides()
        if not sides:
            self._set_status(u"左腕または右腕の少なくとも一方にチェックを入れてください。", error=True)
            return

        include_outer = bool(self.hb_include_outer_chk.isChecked())
        include_lower = bool(self.hb_include_lower_chk.isChecked())
        include_cuff = bool(self.hb_include_cuff_chk.isChecked())
        include_inner = bool(self.hb_include_inner_chk.isChecked())
        if not any((include_outer, include_lower, include_cuff, include_inner)):
            self._set_status(u"作成する補助ジョイントを少なくとも 1 種類チェックしてください。", error=True)
            return

        rig_style = self.hb_rig_style_combo.currentData() if hasattr(self, "hb_rig_style_combo") else "two_stage"
        surface_offset_ratio = float(self.hb_surface_offset_spin.value()) if hasattr(self, "hb_surface_offset_spin") else 0.18
        parent_mode = self.hb_parent_mode_combo.currentData() or "arm"
        cuff_pos_ratio = float(self.hb_cuff_pos_spin.value())
        rot_ratio = float(self.hb_rot_ratio_spin.value())
        lower_rot_ratio = float(self.hb_lower_rot_ratio_spin.value())
        push_out = float(self.hb_push_out_spin.value())
        push_lower = float(self.hb_push_lower_spin.value())
        push_in = float(self.hb_push_in_spin.value())
        scale_boost = float(self.hb_scale_boost_spin.value())
        lower_scale_boost = float(self.hb_lower_scale_spin.value())
        bend_axis_ov = self.hb_bend_axis_combo.currentData() or "auto"
        flip_dir = bool(self.hb_flip_dir_chk.isChecked())

        created_joints = []
        errors = []
        cmds.undoInfo(openChunk=True, chunkName="SIWE_HelperBone_Step1")
        try:
            for side_key in sides:
                fields = self.hb_joint_fields.get(side_key) or {}
                sh_j = self._resolve_hb_joint_text(fields["shoulder"])
                arm_j = self._resolve_hb_joint_text(fields["arm"])
                fore_j = self._resolve_hb_joint_text(fields["forearm"])
                if not arm_j or not fore_j:
                    errors.append(u"{0}側の Arm / ForeArm ジョイントが未設定です。".format(u"左" if side_key == "left" else u"右"))
                    continue
                try:
                    res = elbow_rig.create_elbow_helper_joints(
                        arm_joint=arm_j,
                        forearm_joint=fore_j,
                        shoulder_joint=sh_j or None,
                        side=side_key,
                        include_outer=include_outer,
                        include_lower=include_lower,
                        include_cuff=include_cuff,
                        include_inner=include_inner,
                        rig_style=rig_style or "two_stage",
                        surface_offset_ratio=surface_offset_ratio,
                        parent_mode=parent_mode,
                        cuff_pos_ratio=cuff_pos_ratio,
                        rot_follow_ratio=rot_ratio,
                        lower_rot_follow_ratio=lower_rot_ratio,
                        push_out_ratio=push_out,
                        push_lower_ratio=push_lower,
                        push_in_ratio=push_in,
                        scale_boost=scale_boost,
                        lower_scale_boost=lower_scale_boost,
                        bend_axis_override=bend_axis_ov,
                        flip_direction=flip_dir,
                        replace_existing=True,
                        restore_original_frame=True,
                    )
                    created_joints.extend(res.get("helper_joints") or [])
                except Exception as exc:
                    errors.append(u"{0}側の補助ジョイント作成失敗: {1}".format(u"左" if side_key == "left" else u"右", exc))
        finally:
            cmds.undoInfo(closeChunk=True)

        self.refresh_helper_bone_tab()
        if created_joints:
            try:
                cmds.select(created_joints, replace=True)
            except Exception:
                pass
            self._set_status(
                u"ステップ 1 完了：補助ジョイントを {0} 個作成しました。次はステップ 2 でコントローラーを作成してください。".format(len(created_joints)),
                error=bool(errors),
                detail="\n".join(errors) if errors else None,
            )
        else:
            self._set_status(
                errors[0] if errors else u"補助ジョイントを作成できませんでした。",
                error=True,
                detail="\n".join(errors) if errors else None,
            )

    def _apply_hb_weight_preset(self, outer_max, inner_max, radius_ratio, cuff_max):
        """外側・内側・影響半径・カフス最大ウェイトの目安プリセットを UI へ反映する。"""
        if hasattr(self, "hb_weight_max_spin"):
            self.hb_weight_max_spin.setValue(float(outer_max))
        if hasattr(self, "hb_inner_weight_max_spin"):
            self.hb_inner_weight_max_spin.setValue(float(inner_max))
        if hasattr(self, "hb_weight_radius_spin"):
            self.hb_weight_radius_spin.setValue(float(radius_ratio))
        if hasattr(self, "hb_cuff_max_spin"):
            self.hb_cuff_max_spin.setValue(float(cuff_max))
        self._set_status(
            u"ウェイト強さ目安を反映しました（外側 {0:.2f} / 内側 {1:.2f} / 影響半径 {2:.2f} / カフス {3:.2f}）。ステップ 3 を実行すると適用されます。".format(
                float(outer_max), float(inner_max), float(radius_ratio), float(cuff_max)
            )
        )

    def _on_hb_step2_attach_controllers(self):
        """ステップ実行：既存補助ジョイントへ NURBS カーブコントローラーと駆動ノードを接続する。"""
        rigs = elbow_rig.list_existing_elbow_rigs()
        if not rigs:
            self._set_status(u"先に「モデル / ボーン修正」実行中にステップ 1 で腕の補助ジョイントを作成してください。", error=True)
            return

        selected_sides = set(self._get_selected_sides())
        target_rigs = [r for r in rigs if (not selected_sides or r.get("side") in selected_sides)]
        if not target_rigs:
            target_rigs = rigs

        driver_mode = elbow_rig.DRIVER_MODE_RBF if self.hb_drv_rbf_rb.isChecked() else elbow_rig.DRIVER_MODE_LINEAR
        rot_ratio = float(self.hb_rot_ratio_spin.value())
        lower_rot_ratio = float(self.hb_lower_rot_ratio_spin.value())
        push_out = float(self.hb_push_out_spin.value())
        push_lower = float(self.hb_push_lower_spin.value())
        push_in = float(self.hb_push_in_spin.value())
        scale_boost = float(self.hb_scale_boost_spin.value())
        lower_scale_boost = float(self.hb_lower_scale_spin.value())
        scale_mode = (
            self.hb_scale_mode_combo.currentData()
            if hasattr(self, "hb_scale_mode_combo")
            else elbow_rig.SCALE_MODE_UNIFORM
        )
        ctrl_scale = float(self.hb_ctrl_size_spin.value())
        ctrl_shape = self.hb_ctrl_shape_combo.currentData() if hasattr(self, "hb_ctrl_shape_combo") else "hexagon"
        ctrl_line_w = float(self.hb_ctrl_line_width_spin.value()) if hasattr(self, "hb_ctrl_line_width_spin") else 2.0
        bend_axis_ov = self.hb_bend_axis_combo.currentData() or "auto"
        flip_dir = bool(self.hb_flip_dir_chk.isChecked())

        created_ctrls = []
        errors = []
        cmds.undoInfo(openChunk=True, chunkName="SIWE_HelperBone_Step2")
        try:
            for r in target_rigs:
                rid = r.get("rig_id")
                try:
                    res = elbow_rig.attach_elbow_helper_controllers(
                        rig_id=rid,
                        driver_mode=driver_mode,
                        rot_follow_ratio=rot_ratio,
                        lower_rot_follow_ratio=lower_rot_ratio,
                        push_out_ratio=push_out,
                        push_lower_ratio=push_lower,
                        push_in_ratio=push_in,
                        scale_boost=scale_boost,
                        lower_scale_boost=lower_scale_boost,
                        scale_mode=scale_mode,
                        ctrl_size_scale=ctrl_scale,
                        ctrl_shape=ctrl_shape,
                        ctrl_line_width=ctrl_line_w,
                        bend_axis_override=bend_axis_ov,
                        flip_direction=flip_dir,
                        restore_original_frame=True,
                    )
                    created_ctrls.extend(res.get("controllers") or [])
                except Exception as exc:
                    errors.append(u"{0} のコントローラー作成失敗: {1}".format(rid, exc))
        finally:
            cmds.undoInfo(closeChunk=True)

        self.refresh_helper_bone_tab()
        if created_ctrls:
            try:
                cmds.select(created_ctrls, replace=True)
            except Exception:
                pass
            mode_label = "poseInterpolator(RBF)" if driver_mode == elbow_rig.DRIVER_MODE_RBF else "multDoubleLinear+unitConversion"
            self._set_status(
                u"ステップ 2 完了：コントローラーを {0} 個接続しました（{1}）。次はステップ 3 で袖メッシュを選択してウェイトを適用してください。".format(
                    len(created_ctrls), mode_label
                ),
                error=bool(errors),
                detail="\n".join(errors) if errors else None,
            )
        else:
            self._set_status(
                errors[0] if errors else u"コントローラーを作成できませんでした。",
                error=True,
                detail="\n".join(errors) if errors else None,
            )

    def _on_hb_step3_apply_weights(self):
        """ステップ実行：導入前ウェイトを専用 JSON へ退避した上でインフルエンス追加＆役割別ウェイトを適用する。"""
        rigs = elbow_rig.list_existing_elbow_rigs()
        if not rigs:
            self._set_status(u"先にステップ 1 で腕の補助ジョイントを作成してください。", error=True)
            return
        if not self._has_active_skin_cluster_for_helper_bone():
            self._set_status(
                u"対象のスキンクラスタが見つかりません。先に「モデル / ボーン修正」タブで再バインドを実行してください。",
                error=True,
            )
            return

        sel_meshes = self._get_selected_polygon_transforms() if hasattr(self, "_get_selected_polygon_transforms") else []
        outer_map = self._get_hb_role_vertex_map("outer")
        inner_map = self._get_hb_role_vertex_map("inner")
        lower_map = self._get_hb_role_vertex_map("lower")
        cuff_map = self._get_hb_role_vertex_map("cuff")
        if not sel_meshes:
            # 頂点範囲が登録されているメッシュがあれば、未選択時はその袖メッシュのみを対象にする
            sel_meshes = self._collect_registered_role_meshes()

        auto_assign = bool(self.hb_auto_assign_weights_chk.isChecked())
        radius_ratio = float(self.hb_weight_radius_spin.value()) if hasattr(self, "hb_weight_radius_spin") else 0.30
        max_weight = float(self.hb_weight_max_spin.value()) if hasattr(self, "hb_weight_max_spin") else 0.28
        inner_max_w = float(self.hb_inner_weight_max_spin.value()) if hasattr(self, "hb_inner_weight_max_spin") else None
        cuff_max_w = float(self.hb_cuff_max_spin.value()) if hasattr(self, "hb_cuff_max_spin") else 0.70
        smooth_iters = int(self.hb_weight_smooth_spin.value()) if hasattr(self, "hb_weight_smooth_spin") else 1
        reset_from_base = bool(self.hb_reset_from_base_chk.isChecked()) if hasattr(self, "hb_reset_from_base_chk") else True

        cmds.undoInfo(openChunk=True, chunkName="SIWE_HelperBone_Step3")
        try:
            res = elbow_rig.apply_elbow_helper_skin_and_weights(
                rig_id=None,
                target_meshes=sel_meshes or None,
                auto_assign_weights=auto_assign,
                weight_radius_ratio=radius_ratio,
                max_weight=max_weight,
                inner_max_weight=inner_max_w,
                outer_vertex_map=outer_map or None,
                inner_vertex_map=inner_map or None,
                lower_vertex_map=lower_map or None,
                cuff_vertex_map=cuff_map or None,
                cuff_max_weight=cuff_max_w,
                smooth_iters=smooth_iters,
                reset_from_base_before_apply=reset_from_base,
                restore_original_frame=True,
            )
        except Exception as exc:
            self._set_status(u"ステップ 3 失敗: {0}".format(exc), error=True)
            return
        finally:
            cmds.undoInfo(closeChunk=True)

        self.refresh_helper_bone_tab()
        self._set_status(
            u"ステップ 3 完了：新規インフルエンス {0} 件 / 計 {1} 頂点（外側 {2}・内側 {3}・下側 {4}・カフス {5}）/ 保護 JSON {6} 件 / 補助込み JSON {7} 件。".format(
                res.get("added_pairs", 0),
                res.get("assigned_vertices", 0),
                res.get("outer_vertices", 0),
                res.get("inner_vertices", 0),
                res.get("lower_vertices", 0),
                res.get("cuff_vertices", 0),
                len(res.get("saved_base_paths") or []),
                len(res.get("saved_helper_paths") or []),
            )
        )

    def _on_hb_build_clicked(self):
        """後方互換用ハンドラ：モデル修正実行中にステップ 1・2 を連続実行し、スキンがある場合はステップ 3 も実行する。"""
        if not self._ensure_model_bone_editing_for_helper_bone():
            return
        self._on_hb_step1_create_joints()
        if not elbow_rig.list_existing_elbow_rigs():
            return
        self._on_hb_step2_attach_controllers()
        if self.hb_auto_assign_weights_chk.isChecked() and self._has_active_skin_cluster_for_helper_bone():
            self._on_hb_step3_apply_weights()

    def _resolve_hb_target_meshes(self):
        sel_meshes = self._get_selected_polygon_transforms() if hasattr(self, "_get_selected_polygon_transforms") else []
        if sel_meshes:
            return sel_meshes
        summary = elbow_rig.get_elbow_rig_summary_status()
        return list(summary.get("target_meshes") or [])

    def _on_hb_save_helper_json(self):
        """現在の補助ジョイント込みウェイトを専用 JSON へ保存・更新する。"""
        meshes = self._resolve_hb_target_meshes()
        if not meshes or not any(elbow_rig._get_skin_cluster_for_mesh(m) for m in meshes):
            self._set_status(u"保存対象のスキニング済みメッシュ（スキンクラスタ）が見つかりません。", error=True)
            return
        all_helpers = []
        for r in elbow_rig.list_existing_elbow_rigs():
            for it in (r.get("items") or []):
                j = it.get("joint_long") or it.get("joint_short")
                if j and cmds.objExists(j):
                    all_helpers.append(j)
        saved = 0
        errors = []
        for m in meshes:
            try:
                weight_backup.save_helper_weights(m, helper_joints=all_helpers)
                saved += 1
            except Exception as exc:
                errors.append("{0}: {1}".format(m.split("|")[-1], exc))
        self.refresh_helper_bone_tab()
        self._set_status(
            u"補助ジョイント込みウェイトを専用 JSON へ保存しました（{0} メッシュ）。".format(saved),
            error=bool(errors),
            detail="\n".join(errors) if errors else None,
        )

    def _on_hb_load_helper_json(self):
        """専用 JSON から補助ジョイント込みウェイトを復元する。"""
        meshes = self._resolve_hb_target_meshes()
        if not meshes or not any(elbow_rig._get_skin_cluster_for_mesh(m) for m in meshes):
            self._set_status(u"復元対象のスキニング済みメッシュ（スキンクラスタ）が見つかりません。", error=True)
            return
        restored = 0
        errors = []
        cmds.undoInfo(openChunk=True, chunkName="SIWE_HelperBone_RestoreHelperJSON")
        try:
            for m in meshes:
                if not weight_backup.has_helper_weight_backup(m):
                    continue
                try:
                    weight_backup.restore_latest_helper_weights(m)
                    restored += 1
                except Exception as exc:
                    errors.append("{0}: {1}".format(m.split("|")[-1], exc))
        finally:
            cmds.undoInfo(closeChunk=True)
        self.refresh_helper_bone_tab()
        self._set_status(
            u"補助ジョイント込みウェイトを JSON から復元しました（{0} メッシュ）。".format(restored),
            error=bool(errors) or restored == 0,
            detail="\n".join(errors) if errors else None,
        )

    def _on_hb_restore_base_json(self):
        """導入前ベースライン JSON から元のウェイトへ戻す（補助ジョイントの削除は行わない）。"""
        meshes = self._resolve_hb_target_meshes()
        if not meshes or not any(elbow_rig._get_skin_cluster_for_mesh(m) for m in meshes):
            self._set_status(u"復元対象のスキニング済みメッシュ（スキンクラスタ）が見つかりません。", error=True)
            return
        restored = 0
        errors = []
        cmds.undoInfo(openChunk=True, chunkName="SIWE_HelperBone_RestoreBaseJSON")
        try:
            for m in meshes:
                if not weight_backup.has_base_weight_backup(m):
                    continue
                try:
                    weight_backup.restore_base_weights_before_helper(m, remove_helper_influences=False)
                    restored += 1
                except Exception as exc:
                    errors.append("{0}: {1}".format(m.split("|")[-1], exc))
        finally:
            cmds.undoInfo(closeChunk=True)
        self.refresh_helper_bone_tab()
        self._set_status(
            u"補助ジョイント導入前のウェイトを専用 JSON から復元しました（{0} メッシュ）。".format(restored),
            error=bool(errors) or restored == 0,
            detail="\n".join(errors) if errors else None,
        )

    def _on_hb_open_json_dir(self):
        """補助ボーン専用ウェイト JSON フォルダを OS のファイラーで開く。"""
        target_dir = weight_backup.get_helper_weight_dir()
        try:
            if sys.platform.startswith("win"):
                os.startfile(target_dir)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", target_dir])
            else:
                subprocess.Popen(["xdg-open", target_dir])
            self._set_status(u"専用 JSON フォルダを開きました: {0}".format(target_dir))
        except Exception as exc:
            self._set_status(u"フォルダを開けませんでした: {0}".format(exc), error=True)

    def _on_hb_export_rig_json(self):
        """現在の補助ボーン構成・駆動パラメータ・手動調整値を外部 JSON ファイルへ書き出す。"""
        rigs = elbow_rig.list_existing_elbow_rigs()
        if not rigs:
            self._set_status(u"書き出し対象の肘補助ボーンリグがありません。", error=True)
            return
        default_path = rig_json_io.make_default_rig_json_path(rigs=rigs)
        file_path, _flt = QFileDialog.getSaveFileName(
            self,
            lang.Lang(
                en="Export Helper Rig Config JSON",
                ja=u"補助ボーン構成 JSON を保存",
            ).output(),
            default_path,
            "JSON Files (*.json)",
        )
        if not file_path:
            return
        if not file_path.lower().endswith(".json"):
            file_path += ".json"
        try:
            res = rig_json_io.export_helper_rigs_to_json(
                json_path=file_path,
                role_vertex_maps=getattr(self, "_hb_role_vertex_maps", None),
                restore_original_frame=True,
            )
            self._set_status(
                u"補助ボーン構成を JSON へ書き出しました（{0} 組 / 登録役割 {1} 件）: {2}".format(
                    res.get("rig_count", 0),
                    res.get("role_map_count", 0),
                    os.path.basename(res["path"]),
                ),
                error=False,
                detail=res["path"],
            )
        except Exception as exc:
            self._set_status(u"構成 JSON の書き出し失敗: {0}".format(exc), error=True)

    def _on_hb_import_rig_json(self):
        """外部 JSON ファイルから補助ボーン構成・駆動・手動調整値を現在シーンへ復元する。"""
        default_dir = rig_json_io.get_helper_rig_dir()
        file_path, _flt = QFileDialog.getOpenFileName(
            self,
            lang.Lang(
                en="Import Helper Rig Config JSON",
                ja=u"補助ボーン構成 JSON を読み込み",
            ).output(),
            default_dir,
            "JSON Files (*.json)",
        )
        if not file_path:
            return

        ctrl_scale = float(self.hb_ctrl_size_spin.value()) if hasattr(self, "hb_ctrl_size_spin") else 1.0
        ctrl_shape = self.hb_ctrl_shape_combo.currentData() if hasattr(self, "hb_ctrl_shape_combo") else "hexagon"
        ctrl_line_w = float(self.hb_ctrl_line_width_spin.value()) if hasattr(self, "hb_ctrl_line_width_spin") else 2.0

        cmds.undoInfo(openChunk=True, chunkName="SIWE_HelperBone_ImportRigJSON")
        try:
            res = rig_json_io.import_helper_rigs_from_json(
                json_path=file_path,
                restore_controllers=True,
                restore_role_maps=True,
                ctrl_size_scale=ctrl_scale,
                ctrl_shape=ctrl_shape,
                ctrl_line_width=ctrl_line_w,
                restore_original_frame=True,
            )
        except Exception as exc:
            self._set_status(u"構成 JSON の読み込み失敗: {0}".format(exc), error=True)
            return
        finally:
            cmds.undoInfo(closeChunk=True)

        # 読み込んだ構成の設定値と登録頂点マップを UI へ反映する
        src_rigs = res.get("source_rigs") or []
        if src_rigs:
            r0 = src_rigs[0]
            if hasattr(self, "hb_rig_style_combo"):
                s_idx = self.hb_rig_style_combo.findData(r0.get("rig_style") or "two_stage")
                if s_idx >= 0:
                    self.hb_rig_style_combo.setCurrentIndex(s_idx)
            if hasattr(self, "hb_scale_mode_combo"):
                sm_idx = self.hb_scale_mode_combo.findData(r0.get("scale_mode") or elbow_rig.SCALE_MODE_UNIFORM)
                if sm_idx >= 0:
                    self.hb_scale_mode_combo.setCurrentIndex(sm_idx)
            if hasattr(self, "hb_surface_offset_spin"):
                self.hb_surface_offset_spin.setValue(float(r0.get("surface_offset_ratio", 0.18)))
            if hasattr(self, "hb_drv_rbf_rb") and hasattr(self, "hb_drv_linear_rb"):
                if r0.get("driver_mode") == elbow_rig.DRIVER_MODE_RBF:
                    self.hb_drv_rbf_rb.setChecked(True)
                else:
                    self.hb_drv_linear_rb.setChecked(True)

        restored_maps = res.get("restored_role_vertex_maps") or {}
        if restored_maps:
            if not isinstance(getattr(self, "_hb_role_vertex_maps", None), dict):
                self._hb_role_vertex_maps = {"outer": {}, "inner": {}, "lower": {}, "cuff": {}}
            for rk, rmap in restored_maps.items():
                self._hb_role_vertex_maps[rk] = rmap
                if rk == "cuff":
                    self._hb_cuff_vertex_map = rmap
                self._update_hb_role_status_label(rk)

        self.refresh_helper_bone_tab()
        warn_list = res.get("warnings") or []
        self._set_status(
            u"構成 JSON を読み込みました（リグ {0} 組 / コントローラー {1} 個 / 属性 {2} 件復元）。".format(
                res.get("imported_rigs", 0),
                res.get("restored_controllers", 0),
                res.get("restored_attrs", 0),
            ),
            error=bool(warn_list) and res.get("imported_rigs", 0) == 0,
            detail="\n".join(warn_list) if warn_list else file_path,
        )

    def _on_hb_open_rig_json_dir(self):
        """補助ボーン構成 JSON フォルダを OS のファイラーで開く。"""
        target_dir = rig_json_io.get_helper_rig_dir()
        try:
            if sys.platform.startswith("win"):
                os.startfile(target_dir)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", target_dir])
            else:
                subprocess.Popen(["xdg-open", target_dir])
            self._set_status(u"構成 JSON フォルダを開きました: {0}".format(target_dir))
        except Exception as exc:
            self._set_status(u"フォルダを開けませんでした: {0}".format(exc), error=True)

    def _on_hb_remove_clicked(self):
        """導入前ウェイトを復元した上で補助ジョイント・コントローラー・駆動ノードを一括解除する。"""
        rigs = elbow_rig.list_existing_elbow_rigs()
        if not rigs:
            self._set_status(u"解除対象の肘補助ジョイントリグがありません。")
            return
        cmds.undoInfo(openChunk=True, chunkName="SIWE_HelperBone_Remove")
        try:
            res = elbow_rig.remove_elbow_helper_rig(
                rig_id=None,
                remove_from_skin=True,
                restore_original_frame=True,
                restore_base_weights=True,
            )
        finally:
            cmds.undoInfo(closeChunk=True)
        self.refresh_helper_bone_tab()
        restored_cnt = len(res.get("restored_meshes") or [])
        warn_list = res.get("restore_warnings") or []
        self._set_status(
            u"肘補助ジョイントを解除しました（ジョイント {0} 個 / ノード計 {1} 件削除 / 導入前ウェイト復元 {2} メッシュ）。".format(
                res.get("removed_joints", 0), res.get("removed_nodes", 0), restored_cnt
            ),
            error=bool(warn_list),
            detail="\n".join(warn_list) if warn_list else None,
        )

    def _on_hb_select_controllers(self):
        ctrls = []
        for r in elbow_rig.list_existing_elbow_rigs():
            for it in (r.get("items") or []):
                c = it.get("ctrl_long") or it.get("ctrl_short")
                if c and cmds.objExists(c):
                    ctrls.append(c)
        if not ctrls:
            self._set_status(u"選択できるコントローラーがありません。", error=True)
            return
        cmds.select(ctrls, replace=True)
        self._set_status(u"コントローラーを {0} 個選択しました。".format(len(ctrls)))

    def _on_hb_select_helper_joints(self):
        joints = []
        for r in elbow_rig.list_existing_elbow_rigs():
            for it in (r.get("items") or []):
                j = it.get("joint_long") or it.get("joint_short")
                if j and cmds.objExists(j):
                    joints.append(j)
        if not joints:
            self._set_status(u"選択できる肘補助ジョイントがありません。", error=True)
            return
        cmds.select(joints, replace=True)
        self._set_status(u"肘補助ジョイントを {0} 個選択しました。".format(len(joints)))

    def _on_hb_toggle_rbf_section(self, expanded):
        """構築済みリグ状態＆poseInterpolator (RBF) セクションの折り畳み表示を切り替える。"""
        is_open = bool(expanded)
        if hasattr(self, "hb_rbf_collapsible_body") and self.hb_rbf_collapsible_body is not None:
            self.hb_rbf_collapsible_body.setVisible(is_open)
        if hasattr(self, "hb_rbf_toggle_but") and self.hb_rbf_toggle_but is not None:
            arrow = u"▼" if is_open else u"▶"
            title = lang.Lang(
                en="{0} Active Helper Rig Status & poseInterpolator (RBF) Pose Tuning",
                ja=u"{0} 構築済みリグ状態＆poseInterpolator（RBF）ポーズ登録・調整",
            ).output().format(arrow)
            self.hb_rbf_toggle_but.setText(title)

    def _on_hb_mirror_clicked(self, direction="l2r"):
        """補助ジョイント・コントローラーの調整値（および任意でウェイト）を反対側へミラーする。"""
        do_transform = bool(self.hb_mirror_transform_chk.isChecked()) if hasattr(self, "hb_mirror_transform_chk") else True
        do_weights = bool(
            hasattr(self, "hb_mirror_weights_chk")
            and self.hb_mirror_weights_chk.isEnabled()
            and self.hb_mirror_weights_chk.isChecked()
        )
        if not do_transform and not do_weights:
            self._set_status(u"ミラー対象（配置・コントローラー、またはウェイト）に少なくとも 1 つチェックを入れてください。", error=True)
            return

        dir_label = u"L → R" if str(direction).lower() != "r2l" else u"R → L"
        sel_meshes = self._get_selected_polygon_transforms() if hasattr(self, "_get_selected_polygon_transforms") else []
        if not sel_meshes:
            sel_meshes = self._collect_registered_role_meshes()

        msgs = []
        errors = []
        cmds.undoInfo(openChunk=True, chunkName="SIWE_HelperBone_Mirror")
        try:
            if do_transform:
                try:
                    t_res = elbow_rig.mirror_elbow_helper_adjustments(
                        direction=direction,
                        restore_original_frame=True,
                    )
                    msgs.append(
                        u"配置/コントローラー {0} 件・駆動属性 {1} 件".format(
                            t_res.get("mirrored_count", 0),
                            t_res.get("mirrored_attrs", 0),
                        )
                    )
                except Exception as exc:
                    errors.append(u"配置/コントローラーのミラー失敗: {0}".format(exc))

            if do_weights:
                try:
                    w_res = elbow_rig.mirror_elbow_helper_weights(
                        direction=direction,
                        target_meshes=sel_meshes or None,
                        restore_original_frame=True,
                    )
                    msgs.append(
                        u"ウェイト {0} 頂点 ({1} メッシュ)".format(
                            w_res.get("updated_vertices", 0),
                            len(w_res.get("meshes") or []),
                        )
                    )
                except Exception as exc:
                    errors.append(u"ウェイトのミラー失敗: {0}".format(exc))
        finally:
            cmds.undoInfo(closeChunk=True)

        self.refresh_helper_bone_tab()
        if msgs:
            self._set_status(
                u"補助ジョイント調整をミラーしました ({0})：{1}".format(dir_label, u" / ".join(msgs)),
                error=bool(errors),
                detail="\n".join(errors) if errors else None,
            )
        else:
            self._set_status(
                errors[0] if errors else u"ミラーを実行できませんでした。",
                error=True,
                detail="\n".join(errors) if errors else None,
            )

    def _on_hb_add_rbf_pose(self):
        rig_id = self.hb_rbf_rig_combo.currentData()
        if not rig_id:
            self._set_status(u"poseInterpolator 方式で接続されたリグがありません。", error=True)
            return
        pose_name = str(self.hb_rbf_name_edit.text() or "").strip()
        falloff = float(self.hb_rbf_falloff_spin.value())
        cmds.undoInfo(openChunk=True, chunkName="SIWE_HelperBone_AddRBFPose")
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
        cmds.undoInfo(openChunk=True, chunkName="SIWE_HelperBone_RemoveRBFPose")
        try:
            ok = elbow_rig.remove_elbow_rbf_pose(rig_id=rig_id, pose_id=pose_id)
        finally:
            cmds.undoInfo(closeChunk=True)
        self.refresh_helper_bone_tab()
        if ok:
            self._set_status(u"RBF 補正ポーズを削除しました: {0}".format(pose_id))
        else:
            self._set_status(u"指定の RBF 補正ポーズを削除できませんでした。", error=True)

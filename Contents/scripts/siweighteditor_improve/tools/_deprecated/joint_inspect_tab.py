# -*- coding: utf-8 -*-
"""ジョイント診断 / 調整タブ（回転・スケール診断整理および強制フリーズ一括実行）の UI とハンドラ。"""

import os

from maya import cmds

from ... import lang
from ... import qt
from ...qt import *
from .. import rig_cleanup_helper
from ..model_edit.core import _active_storage_dir as _get_storage_dir

class JointInspectTabMixin(object):
    """ジョイント診断 / 調整タブの UI 構築とイベント処理を提供する Mixin。"""

    def _build_joint_inspect_tab(self):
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

        # 対象範囲設定（ジョイント整理タブ側のチェックボックスと相互同期）
        scope_row = QHBoxLayout()
        self.jnt_inspect_include_children_chk = QCheckBox(
            lang.Lang(
                en="Include child joints in hierarchy (for Inspect / Clean / Force Freeze)",
                ja=u"選択ジョイントの子階層も含めて対象にする（診断・値整理・強制フリーズ）",
            ).output()
        )
        self.jnt_inspect_include_children_chk.setChecked(self.jnt_include_children_chk.isChecked())
        self.jnt_inspect_include_children_chk.toggled.connect(self._sync_include_children_from_inspect)
        self.jnt_include_children_chk.toggled.connect(self._sync_include_children_from_orient)
        scope_row.addWidget(self.jnt_inspect_include_children_chk)
        layout.addLayout(scope_row)

        # ジョイント回転・スケール診断と整理
        norm_box = QGroupBox(
            lang.Lang(
                en="Joint Value Inspection & Cleanup (Rotate = 0 / Scale = 1)",
                ja=u"ジョイント回転・スケールの診断と整理（Rotate = 0 / Scale = 1）",
            ).output()
        )
        norm_layout = QVBoxLayout(norm_box)
        norm_layout.setSpacing(4)

        inspect_btn_row = QHBoxLayout()
        self.inspect_jnt_but = QPushButton(lang.Lang(en="Inspect Selected Joints", ja=u"ジョイント状態を診断").output())
        self.inspect_jnt_but.clicked.connect(self.inspect_selected_joints)
        inspect_btn_row.addWidget(self.inspect_jnt_but)

        self.select_issue_jnts_but = QPushButton(
            lang.Lang(en="Select Issue Joints", ja=u"問題ジョイントを選択").output()
        )
        self.select_issue_jnts_but.clicked.connect(self.select_joint_issues)
        inspect_btn_row.addWidget(self.select_issue_jnts_but)
        norm_layout.addLayout(inspect_btn_row)

        self.joint_issue_table = QTableWidget(0, 4, self)
        self.joint_issue_table.setHorizontalHeaderLabels([
            lang.Lang(en="Joint", ja=u"ジョイント").output(),
            lang.Lang(en="Issues", ja=u"検出内容").output(),
            lang.Lang(en="Rotate", ja=u"Rotate").output(),
            lang.Lang(en="Scale", ja=u"Scale").output(),
        ])
        self.joint_issue_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.joint_issue_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.joint_issue_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.joint_issue_table.verticalHeader().setVisible(False)
        self.joint_issue_table.verticalHeader().setDefaultSectionSize(20)
        self.joint_issue_table.setMinimumHeight(140)
        self.joint_issue_table.setMaximumHeight(220)
        self.joint_issue_table.itemClicked.connect(self._on_joint_issue_clicked)

        j_header = self.joint_issue_table.horizontalHeader()
        j_resize = getattr(j_header, "setSectionResizeMode", None) or getattr(j_header, "setResizeMode")
        j_resize(0, QHeaderView.Stretch)
        j_resize(1, QHeaderView.ResizeToContents)
        j_resize(2, QHeaderView.ResizeToContents)
        j_resize(3, QHeaderView.ResizeToContents)
        norm_layout.addWidget(self.joint_issue_table)

        clean_btn_row = QHBoxLayout()
        self.fix_rot_but = QPushButton(
            lang.Lang(en="Rotate -> 0 (Bake Orient)", ja=u"Rotate → 0（Orient へ焼込）").output()
        )
        self.fix_rot_but.clicked.connect(self.run_fix_joint_rotations)
        clean_btn_row.addWidget(self.fix_rot_but)

        self.fix_scl_but = QPushButton(
            lang.Lang(en="Scale -> 1 (Keep Children)", ja=u"Scale → 1（子位置維持）").output()
        )
        self.fix_scl_but.clicked.connect(self.run_fix_joint_scales)
        clean_btn_row.addWidget(self.fix_scl_but)

        self.fix_all_jnt_but = QPushButton(
            lang.Lang(en="Clean Both (Rot=0 & Scl=1)", ja=u"一括整理（Rot=0 / Scl=1）").output()
        )
        self.fix_all_jnt_but.clicked.connect(self.run_fix_joint_all)
        clean_btn_row.addWidget(self.fix_all_jnt_but)
        norm_layout.addLayout(clean_btn_row)
        layout.addWidget(norm_box)

        # 回転等調整 → ポーズ（キーフレーム）書き出し → 接続解除フリーズ → キーフレーム書き戻し一括実行
        freeze_box = QGroupBox(
            lang.Lang(
                en="Adjust Rotation -> Export Pose -> Force Freeze -> Write Back Keyframes",
                ja=u"回転等調整 → ポーズ書き出し → 強制フリーズ → キーフレーム書き戻し（一括実行）",
            ).output()
        )
        freeze_layout = QVBoxLayout(freeze_box)
        freeze_layout.setContentsMargins(8, 6, 8, 6)
        freeze_layout.setSpacing(5)

        fz_adj_row = QHBoxLayout()
        fz_adj_row.setSpacing(6)
        fz_adj_row.addWidget(
            QLabel(lang.Lang(en="Rotate Adjust (deg):", ja=u"回転調整 (度):").output())
        )
        self.fz_rot_adj_spins = {}
        for ax in ("X", "Y", "Z"):
            fz_adj_row.addWidget(QLabel(ax + ":"))
            sp = QDoubleSpinBox(self)
            sp.setRange(-360.0, 360.0)
            sp.setDecimals(2)
            sp.setSingleStep(5.0)
            sp.setValue(0.0)
            sp.setMaximumWidth(74)
            sp.setToolTip(
                lang.Lang(
                    en="Optional relative rotation offset applied before freeze (leave 0 to use current viewport pose).",
                    ja=u"フリーズ前に適用する任意の回転オフセット角度（0 のままなら現在のビューポート調整姿勢をそのまま使用）。",
                ).output()
            )
            self.fz_rot_adj_spins[ax] = sp
            fz_adj_row.addWidget(sp)

        self.fz_rot_adj_reset_but = QPushButton("0")
        self.fz_rot_adj_reset_but.setMaximumWidth(28)
        self.fz_rot_adj_reset_but.setToolTip(
            lang.Lang(en="Reset rotation adjust values to 0", ja=u"回転調整値を 0 にリセット").output()
        )
        self.fz_rot_adj_reset_but.clicked.connect(self._reset_force_freeze_rotate_adjust)
        fz_adj_row.addWidget(self.fz_rot_adj_reset_but)
        fz_adj_row.addStretch(1)
        freeze_layout.addLayout(fz_adj_row)

        fz_ch_row = QHBoxLayout()
        fz_ch_row.setSpacing(10)
        self.fz_rot_chk = QCheckBox("Rotate")
        self.fz_rot_chk.setChecked(True)
        fz_ch_row.addWidget(self.fz_rot_chk)

        self.fz_scl_chk = QCheckBox("Scale")
        self.fz_scl_chk.setChecked(True)
        fz_ch_row.addWidget(self.fz_scl_chk)

        self.fz_trans_chk = QCheckBox("Translate")
        self.fz_trans_chk.setChecked(False)
        self.fz_trans_chk.setToolTip(
            lang.Lang(
                en="Warning: Freezing Translate on joints resets pivot to origin (keep OFF normally).",
                ja=u"注意：ジョイントで Translate をフリーズするとピボットが原点移動するため通常は OFF 推奨です。",
            ).output()
        )
        fz_ch_row.addWidget(self.fz_trans_chk)

        self.fz_clean_anim_chk = QCheckBox(
            lang.Lang(en="Clean orphan animCurves", ja=u"孤立キー削除").output()
        )
        self.fz_clean_anim_chk.setChecked(True)
        fz_ch_row.addWidget(self.fz_clean_anim_chk)

        self.fz_use_frame_chk = QCheckBox(
            lang.Lang(en="Freeze frame:", ja=u"基準フレーム:").output()
        )
        self.fz_use_frame_chk.setChecked(False)
        fz_ch_row.addWidget(self.fz_use_frame_chk)

        self.fz_frame_spin = QSpinBox(self)
        self.fz_frame_spin.setRange(-100000, 100000)
        self.fz_frame_spin.setValue(0)
        self.fz_frame_spin.setMaximumWidth(62)
        self.fz_frame_spin.setEnabled(False)
        self.fz_use_frame_chk.toggled.connect(self.fz_frame_spin.setEnabled)
        fz_ch_row.addWidget(self.fz_frame_spin)
        fz_ch_row.addStretch(1)
        freeze_layout.addLayout(fz_ch_row)

        fz_btn_row = QHBoxLayout()
        fz_btn_row.setSpacing(6)
        self.exec_force_freeze_but = QPushButton(
            lang.Lang(
                en="Adjust -> Export Pose -> Freeze -> Write Back Keyframes",
                ja=u"回転調整 → ポーズ書き出し → フリーズ → キー書き戻し（一括実行）",
            ).output()
        )
        self.exec_force_freeze_but.setMinimumHeight(30)
        self.exec_force_freeze_but.clicked.connect(self.run_force_freeze_joints)
        fz_btn_row.addWidget(self.exec_force_freeze_but, 1)

        self.open_pose_json_dir_but = QPushButton(
            lang.Lang(en="JSON Folder", ja=u"JSON フォルダ").output()
        )
        self.open_pose_json_dir_but.setMinimumHeight(30)
        self.open_pose_json_dir_but.clicked.connect(self.open_pose_backup_folder)
        fz_btn_row.addWidget(self.open_pose_json_dir_but, 0)
        freeze_layout.addLayout(fz_btn_row)
        layout.addWidget(freeze_box)

        layout.addStretch(1)
        return outer

    def _sync_include_children_from_inspect(self, checked):
        """ジョイント診断タブ側の子階層チェック状態をジョイント整理タブ側と同期する。"""
        if hasattr(self, "jnt_include_children_chk") and self.jnt_include_children_chk.isChecked() != checked:
            self.jnt_include_children_chk.blockSignals(True)
            self.jnt_include_children_chk.setChecked(checked)
            self.jnt_include_children_chk.blockSignals(False)

    def _sync_include_children_from_orient(self, checked):
        """ジョイント整理タブ側の子階層チェック状態をジョイント診断タブ側と同期する。"""
        if hasattr(self, "jnt_inspect_include_children_chk") and self.jnt_inspect_include_children_chk.isChecked() != checked:
            self.jnt_inspect_include_children_chk.blockSignals(True)
            self.jnt_inspect_include_children_chk.setChecked(checked)
            self.jnt_inspect_include_children_chk.blockSignals(False)

    def _populate_joint_issue_table(self, issues):
        self._joint_issues = issues
        self.joint_issue_table.setRowCount(len(issues))
        for idx, info in enumerate(issues):
            j_item = QTableWidgetItem(info["short_name"])
            j_item.setToolTip(info["joint"])

            s_item = QTableWidgetItem(info["summary"])
            if info["bad_rot"] or info["bad_scl"] or info["bad_ra"] or info.get("has_conn") or info.get("has_lock"):
                s_item.setForeground(QColor(255, 190, 95))
            else:
                s_item.setForeground(QColor(175, 210, 255))

            r = info["rotate"]
            s = info["scale"]
            r_item = QTableWidgetItem("{0:.2f}, {1:.2f}, {2:.2f}".format(r[0], r[1], r[2]))
            scl_item = QTableWidgetItem("{0:.3f}, {1:.3f}, {2:.3f}".format(s[0], s[1], s[2]))

            self.joint_issue_table.setItem(idx, 0, j_item)
            self.joint_issue_table.setItem(idx, 1, s_item)
            self.joint_issue_table.setItem(idx, 2, r_item)
            self.joint_issue_table.setItem(idx, 3, scl_item)

    def _on_joint_issue_clicked(self, item):
        row = item.row()
        if 0 <= row < len(self._joint_issues):
            jnt = self._joint_issues[row]["joint"]
            if cmds.objExists(jnt):
                cmds.select(jnt, replace=True)

    def inspect_selected_joints(self):
        """選択ジョイント（必要に応じて子階層含む）の Rotate / Scale 等を診断して一覧へ表示する。"""
        joints = rig_cleanup_helper.collect_target_joints(
            include_children=self.jnt_include_children_chk.isChecked()
        )
        if not joints:
            self._set_status(
                lang.Lang(en="Select one or more joints first.", ja=u"診断対象のジョイントを選択してください。").output(),
                error=True,
            )
            return

        issues = rig_cleanup_helper.inspect_joints(joints)
        self._populate_joint_issue_table(issues)

        rot_cnt = sum(1 for i in issues if i["bad_rot"] or i["bad_ra"])
        scl_cnt = sum(1 for i in issues if i["bad_scl"])
        if not issues:
            self._set_status(
                lang.Lang(
                    en="Checked {0} joint(s): All clean (Rotate=0, Scale=1).",
                    ja=u"{0} 本のジョイントを診断: 異常なし（Rotate=0 / Scale=1）",
                ).output().format(len(joints)),
                error=False,
            )
        else:
            self._set_status(
                lang.Lang(
                    en="Checked {0} joint(s): {1} item(s) detected (Rotate/Axis: {2}, Scale: {3}).",
                    ja=u"{0} 本を診断: {1} 件検出（Rotate/Axis 非ゼロ: {2} / Scale 非1: {3}）",
                ).output().format(len(joints), len(issues), rot_cnt, scl_cnt),
                error=True,
            )

    def select_joint_issues(self):
        """診断テーブルで検出された問題ジョイント（または選択行）をシーン内で選択する。"""
        if not self._joint_issues:
            self._set_status(
                lang.Lang(en="No issue joints in list.", ja=u"一覧に検出されたジョイントがありません。").output(),
                error=True,
            )
            return
        rows = sorted(set(idx.row() for idx in self.joint_issue_table.selectedIndexes()))
        if rows:
            targets = [self._joint_issues[r]["joint"] for r in rows if 0 <= r < len(self._joint_issues)]
        else:
            targets = [info["joint"] for info in self._joint_issues]
        targets = [j for j in targets if cmds.objExists(j)]
        if targets:
            cmds.select(targets, replace=True)
            self._set_status(
                lang.Lang(en="Selected {0} joint(s).", ja=u"{0} 本のジョイントを選択しました。").output().format(len(targets)),
                error=False,
            )

    def run_fix_joint_rotations(self):
        """選択ジョイントの Rotate / RotateAxis を jointOrient へ焼き込んで 0 に整理する。"""
        joints = rig_cleanup_helper.collect_target_joints(
            include_children=self.jnt_include_children_chk.isChecked()
        )
        if not joints:
            self._set_status(
                lang.Lang(en="Select one or more joints first.", ja=u"対象のジョイントを選択してください。").output(),
                error=True,
            )
            return
        if not self._confirm_skinned_joints_edit(joints):
            return

        cmds.undoInfo(openChunk=True)
        try:
            fixed, skipped = rig_cleanup_helper.freeze_joint_rotations_to_orient(joints)
        finally:
            cmds.undoInfo(closeChunk=True)

        self._populate_joint_issue_table(rig_cleanup_helper.inspect_joints(joints))
        self._set_status(
            lang.Lang(
                en="Baked Rotate -> jointOrient on {0} joint(s) (skipped/locked: {1}).",
                ja=u"Rotate → 0（Orient 焼込）完了: {0} 本整理（ロック等でスキップ: {1} 本）",
            ).output().format(len(fixed), len(skipped)),
            error=False,
        )

    def run_fix_joint_scales(self):
        """子位置を維持したまま選択ジョイントの Scale を (1, 1, 1) に整理する。"""
        joints = rig_cleanup_helper.collect_target_joints(
            include_children=self.jnt_include_children_chk.isChecked()
        )
        if not joints:
            self._set_status(
                lang.Lang(en="Select one or more joints first.", ja=u"対象のジョイントを選択してください。").output(),
                error=True,
            )
            return
        if not self._confirm_skinned_joints_edit(joints):
            return

        cmds.undoInfo(openChunk=True)
        try:
            fixed, skipped = rig_cleanup_helper.normalize_joint_scales(joints)
        finally:
            cmds.undoInfo(closeChunk=True)

        self._populate_joint_issue_table(rig_cleanup_helper.inspect_joints(joints))
        self._set_status(
            lang.Lang(
                en="Normalized Scale -> (1, 1, 1) on {0} joint(s) (skipped/locked: {1}).",
                ja=u"Scale → 1（子位置維持）完了: {0} 本整理（ロック等でスキップ: {1} 本）",
            ).output().format(len(fixed), len(skipped)),
            error=False,
        )

    def run_fix_joint_all(self):
        """Scale -> 1 と Rotate -> 0（Orient 焼込）を一括で整理する。"""
        joints = rig_cleanup_helper.collect_target_joints(
            include_children=self.jnt_include_children_chk.isChecked()
        )
        if not joints:
            self._set_status(
                lang.Lang(en="Select one or more joints first.", ja=u"対象のジョイントを選択してください。").output(),
                error=True,
            )
            return
        if not self._confirm_skinned_joints_edit(joints):
            return

        cmds.undoInfo(openChunk=True)
        try:
            scl_fixed, scl_skipped = rig_cleanup_helper.normalize_joint_scales(joints)
            rot_fixed, rot_skipped = rig_cleanup_helper.freeze_joint_rotations_to_orient(joints)
        finally:
            cmds.undoInfo(closeChunk=True)

        self._populate_joint_issue_table(rig_cleanup_helper.inspect_joints(joints))
        self._set_status(
            lang.Lang(
                en="Cleaned joints: Scale fixed={0}, Rotate baked={1} (skipped: {2}).",
                ja=u"ジョイント一括整理完了: Scale 修正 {0} 本 / Rotate 焼込 {1} 本（スキップ: {2}）",
            ).output().format(len(scl_fixed), len(rot_fixed), len(scl_skipped) + len(rot_skipped)),
            error=False,
        )

    def _reset_force_freeze_rotate_adjust(self):
        """強制フリーズ前の回転調整スピンボックスをすべて 0 に戻す。"""
        for sp in self.fz_rot_adj_spins.values():
            sp.setValue(0.0)

    def run_force_freeze_joints(self):
        """回転等調整 → ポーズ（キーフレーム）JSON 書き出し → 接続・ロック解除フリーズ → キーフレーム書き戻しを一括実行する。"""
        joints = rig_cleanup_helper.collect_target_joints(
            include_children=self.jnt_include_children_chk.isChecked()
        )
        if not joints:
            self._set_status(
                lang.Lang(
                    en="Select one or more joints to adjust & freeze.",
                    ja=u"回転調整・フリーズするジョイントを選択してください。",
                ).output(),
                error=True,
            )
            return

        do_rot = self.fz_rot_chk.isChecked()
        do_scl = self.fz_scl_chk.isChecked()
        do_trs = self.fz_trans_chk.isChecked()
        if not (do_rot or do_scl or do_trs):
            self._set_status(
                lang.Lang(
                    en="Check at least one channel (Rotate / Scale / Translate).",
                    ja=u"Rotate / Scale / Translate のいずれか 1 つ以上をチェックしてください。",
                ).output(),
                error=True,
            )
            return

        if not self._confirm_skinned_joints_edit(joints):
            return

        rot_adj = (
            float(self.fz_rot_adj_spins["X"].value()),
            float(self.fz_rot_adj_spins["Y"].value()),
            float(self.fz_rot_adj_spins["Z"].value()),
        )
        freeze_frame = float(self.fz_frame_spin.value()) if self.fz_use_frame_chk.isChecked() else None
        clean_anim = self.fz_clean_anim_chk.isChecked()

        cmds.undoInfo(openChunk=True, chunkName="SIWE_AllInOneFreezeJoints")
        try:
            res = rig_cleanup_helper.freeze_joints_with_pose_backup(
                joints,
                _get_storage_dir(),
                freeze_rotate=do_rot,
                freeze_scale=do_scl,
                freeze_translate=do_trs,
                backup_and_restore_pose=True,
                freeze_frame=freeze_frame,
                delete_unused_anim_curves=clean_anim,
                rotate_adjust_deg=rot_adj,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Force Freeze error: {0}", ja=u"一括フリーズエラー: {0}").output().format(exc),
                error=True,
            )
            raise
        finally:
            cmds.undoInfo(closeChunk=True)

        self._populate_joint_issue_table(rig_cleanup_helper.inspect_joints(joints))

        fz = res["freeze"]
        rt = res.get("restore")
        short_msg = lang.Lang(
            en="All-in-One Freeze done | Joints:{0} BrokenConn:{1} Unlocked:{2}",
            ja=u"一括フリーズ完了 ｜ 対象:{0} 本 / 切断:{1} 件 / ロック解除:{2} 件",
        ).output().format(fz["processed"], len(fz["broken"]), fz["unlocked"])
        if rt is not None:
            short_msg += lang.Lang(
                en=" | Keyframes written back: {0} frame(s)",
                ja=u" ｜ キー書き戻し: {0} フレーム",
            ).output().format(rt["restored_frames"])

        detail_lines = []
        if res.get("rotate_adjust_applied"):
            detail_lines.append(
                lang.Lang(
                    en="Rotation Adjust Applied: ({0:.2f}, {1:.2f}, {2:.2f}) deg",
                    ja=u"適用した回転調整: ({0:.2f}, {1:.2f}, {2:.2f})°",
                ).output().format(rot_adj[0], rot_adj[1], rot_adj[2])
            )
        if res.get("pose_json"):
            detail_lines.append(
                lang.Lang(en="Pose JSON: {0}", ja=u"書き出しポーズ JSON: {0}").output().format(res["pose_json"])
            )
        detail_lines.append(
            lang.Lang(
                en="Frozen -> Rotate:{0} / Scale:{1} / Translate:{2} / Removed orphan curves:{3}",
                ja=u"フリーズ結果 → Rotate:{0} / Scale:{1} / Translate:{2} / 孤立カーブ削除:{3}",
            ).output().format(fz["rot_fixed"], fz["scale_fixed"], fz["trans_fixed"], fz["removed_nodes"])
        )
        if fz["broken"]:
            detail_lines.append(lang.Lang(en="Disconnected:", ja=u"切断した入力接続:").output())
            for conn_str in fz["broken"][:40]:
                detail_lines.append("  " + conn_str)
            if len(fz["broken"]) > 40:
                detail_lines.append("  ... (+{0})".format(len(fz["broken"]) - 40))
        if rt is not None and rt.get("missing_joints"):
            detail_lines.append(
                lang.Lang(en="Missing joints on restore:", ja=u"書き戻し時に未検出のジョイント:").output()
                + " "
                + ", ".join(rt["missing_joints"])
            )

        self._set_status(short_msg, error=False, detail="\n".join(detail_lines))

    def open_pose_backup_folder(self):
        """ジョイントポーズ退避用 JSON フォルダを開く。"""
        folder = os.path.normpath(rig_cleanup_helper.get_pose_backup_dir(_get_storage_dir()))
        try:
            if hasattr(os, "startfile"):
                os.startfile(folder)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Folder open error: {0}", ja=u"フォルダを開けませんでした: {0}").output().format(exc),
                error=True,
            )

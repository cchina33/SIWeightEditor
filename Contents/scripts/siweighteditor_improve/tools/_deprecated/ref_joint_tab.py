# -*- coding: utf-8 -*-
"""リファレンス軸上書きタブ（クイック軸方向コピー＆変更・リファレンススケルトン上書き／新規作成）の UI とハンドラ。"""

import os

from maya import cmds

from ... import lang
from ... import qt
from ...qt import *
from . import reference_joint_helper
from .. import rig_cleanup_helper
from ..model_edit.core import (
    _active_storage_dir as _get_storage_dir,
    _get_skin_cluster,
    _resolve_cached_joints,
)

class RefJointTabMixin(object):
    """リファレンス軸上書きタブの UI 構築とイベント処理を提供する Mixin。"""

    def _build_reference_joint_tab(self):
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
        layout.setSpacing(8)
        scroll.setWidget(tab)
        outer_layout.addWidget(scroll)

        # クイック軸方向コピー＆変更（JSON 保存なし・指ボーン等の素早い軸揃え向け）
        quick_box = QGroupBox(
            lang.Lang(
                en="Quick Axis Copy & Apply (No JSON - Fast Finger / Joint Orientation Match)",
                ja=u"クイック軸方向コピー＆変更（JSON 保存なし・指ボーン等の素早い方向修正）",
            ).output()
        )
        quick_layout = QVBoxLayout(quick_box)
        quick_layout.setContentsMargins(8, 6, 8, 6)
        quick_layout.setSpacing(5)

        self.quick_axis_label = QLabel(
            lang.Lang(
                en="Stored Axis Direction: (Not stored yet - select a reference bone and click Store)",
                ja=u"一時保存中の方向: 未保存（手本ボーンを選択して「方向を一時保存」をクリック）",
            ).output()
        )
        self.quick_axis_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.quick_axis_label.setFixedHeight(24)
        qt.change_button_color(self.quick_axis_label, textColor=[190, 235, 200], bgColor=[40, 48, 44])
        self.quick_axis_label.setMargin(4)
        quick_layout.addWidget(self.quick_axis_label)

        quick_btn_row = QHBoxLayout()
        quick_btn_row.setSpacing(6)
        self.quick_axis_copy_but = QPushButton(
            lang.Lang(en="Store Ref Axis (Temp)", ja=u"リファレンス方向を一時保存").output()
        )
        self.quick_axis_copy_but.setMinimumHeight(28)
        self.quick_axis_copy_but.clicked.connect(self.store_quick_axis_reference)
        quick_btn_row.addWidget(self.quick_axis_copy_but, 2)

        self.quick_axis_apply_but = QPushButton(
            lang.Lang(en="Apply Axis to Selected", ja=u"選択ボーンの軸方向を変更").output()
        )
        self.quick_axis_apply_but.setMinimumHeight(28)
        self.quick_axis_apply_but.clicked.connect(self.apply_quick_axis_to_selected)
        quick_btn_row.addWidget(self.quick_axis_apply_but, 2)

        self.quick_axis_lra_but = QPushButton(
            lang.Lang(en="LRA", ja=u"軸表示").output()
        )
        self.quick_axis_lra_but.setMinimumHeight(28)
        self.quick_axis_lra_but.setMaximumWidth(64)
        self.quick_axis_lra_but.setToolTip(
            lang.Lang(
                en="Toggle Local Rotation Axes visibility on selected bone(s)",
                ja=u"選択ボーンのローカル回転軸表示（LRA）を切り替えます",
            ).output()
        )
        self.quick_axis_lra_but.clicked.connect(self.toggle_quick_axis_lra)
        quick_btn_row.addWidget(self.quick_axis_lra_but, 0)
        quick_layout.addLayout(quick_btn_row)

        quick_opt_row = QHBoxLayout()
        quick_opt_row.setSpacing(10)
        self.quick_axis_children_chk = QCheckBox(
            lang.Lang(en="Include children", ja=u"子階層も含める").output()
        )
        self.quick_axis_children_chk.setChecked(False)
        quick_opt_row.addWidget(self.quick_axis_children_chk)

        self.quick_axis_rot_order_chk = QCheckBox(
            lang.Lang(en="Match Rotate Order", ja=u"Rotate Order も合わせる").output()
        )
        self.quick_axis_rot_order_chk.setChecked(True)
        quick_opt_row.addWidget(self.quick_axis_rot_order_chk)

        self.quick_axis_skin_chk = QCheckBox(
            lang.Lang(en="Keep skinned mesh pose (bindPreMatrix)", ja=u"バインド中メッシュ変形防止").output()
        )
        self.quick_axis_skin_chk.setChecked(True)
        self.quick_axis_skin_chk.setToolTip(
            lang.Lang(
                en="Updates skinCluster bindPreMatrix automatically so bound meshes stay undeformed without unbinding.",
                ja=u"ON にするとバインド解除せず skinCluster の bindPreMatrix を即時更新し、メッシュを変形させずに軸だけ差し替えます。",
            ).output()
        )
        quick_opt_row.addWidget(self.quick_axis_skin_chk)
        quick_opt_row.addStretch(1)
        quick_layout.addLayout(quick_opt_row)

        self.quick_freeze_rot_but = QPushButton(
            lang.Lang(
                en="Freeze Rotation of Selected Bone(s) (Keeps Child Hierarchy Unrotated)",
                ja=u"選択ボーンの回転をフリーズ（子階層は回転させない）",
            ).output()
        )
        self.quick_freeze_rot_but.setMinimumHeight(26)
        self.quick_freeze_rot_but.clicked.connect(self.freeze_quick_selected_bone_rotations)
        quick_layout.addWidget(self.quick_freeze_rot_but)
        layout.addWidget(quick_box)

        guide = QLabel(
            lang.Lang(
                en="Save/Load full Reference skeleton as '[CharName]_Hips' JSON for use across scenes. If Current skeleton is registered, overwrites all joints & reapplies weights; if not registered, creates the Reference skeleton in the scene.",
                ja=u"リファレンスボーン全体を「[キャラ名等]_Hips」形式で JSON 保存・読込し、他シーンでも再利用できます。\n現在ジョイントが登録済みなら全ジョイントを上書き＆ウェイト再適用し、未登録の場合はリファレンスボーンを新規作成します。",
            ).output()
        )
        guide.setWordWrap(True)
        qt.change_button_color(guide, textColor=[220, 224, 232], bgColor=[50, 52, 58])
        guide.setMargin(6)
        layout.addWidget(guide)

        # スケルトン登録エリア（常に全階層を対象に変更または新規作成）
        reg_box = QGroupBox(
            lang.Lang(
                en="Step 1 : Register Reference & Current Skeleton (Full Hierarchy)",
                ja=u"ステップ 1：リファレンス ＆ 現在ジョイント登録（全階層対象・他シーン対応）",
            ).output()
        )
        reg_layout = QVBoxLayout(reg_box)
        reg_layout.setSpacing(6)

        cur_row = QHBoxLayout()
        self.ref_cur_label = QLabel(
            lang.Lang(en="Current Skeleton: (Not set -> Create mode)", ja=u"現在のジョイント: 未登録（未登録時はリファレンスを新規作成）").output()
        )
        self.ref_cur_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.ref_cur_label.setFixedHeight(24)
        qt.change_button_color(self.ref_cur_label, textColor=[200, 220, 240], bgColor=[42, 46, 54])
        self.ref_cur_label.setMargin(4)
        cur_row.addWidget(self.ref_cur_label, 1)

        self.set_ref_cur_but = QPushButton(
            lang.Lang(en="Set Current Skeleton", ja=u"現在ジョイント登録").output()
        )
        self.set_ref_cur_but.setFixedHeight(24)
        self.set_ref_cur_but.setMinimumWidth(140)
        self.set_ref_cur_but.clicked.connect(self.register_current_skeleton_for_ref)
        cur_row.addWidget(self.set_ref_cur_but, 0)

        self.clear_ref_cur_but = QPushButton(
            lang.Lang(en="Clear", ja=u"クリア").output()
        )
        self.clear_ref_cur_but.setFixedHeight(24)
        self.clear_ref_cur_but.setMaximumWidth(56)
        self.clear_ref_cur_but.clicked.connect(self.clear_current_skeleton_for_ref)
        cur_row.addWidget(self.clear_ref_cur_but, 0)
        reg_layout.addLayout(cur_row)

        src_row = QHBoxLayout()
        self.ref_src_label = QLabel(
            lang.Lang(en="Reference Skeleton: (Not set)", ja=u"リファレンスジョイント: 未登録").output()
        )
        self.ref_src_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.ref_src_label.setFixedHeight(24)
        qt.change_button_color(self.ref_src_label, textColor=[240, 220, 175], bgColor=[50, 46, 40])
        self.ref_src_label.setMargin(4)
        src_row.addWidget(self.ref_src_label, 1)

        self.set_ref_src_but = QPushButton(
            lang.Lang(en="Set Reference Skeleton", ja=u"リファレンス登録（全階層）").output()
        )
        self.set_ref_src_but.setFixedHeight(24)
        self.set_ref_src_but.setMinimumWidth(202)
        self.set_ref_src_but.clicked.connect(self.register_reference_skeleton)
        src_row.addWidget(self.set_ref_src_but, 0)
        reg_layout.addLayout(src_row)

        json_row = QHBoxLayout()
        self.save_ref_json_but = QPushButton(
            lang.Lang(en="Save Reference JSON", ja=u"リファレンス JSON 保存").output()
        )
        self.save_ref_json_but.clicked.connect(self.save_reference_session_only)
        json_row.addWidget(self.save_ref_json_but, 1)

        self.load_ref_json_but = QPushButton(
            lang.Lang(en="Load Reference JSON...", ja=u"リファレンス JSON 読込...").output()
        )
        self.load_ref_json_but.clicked.connect(self.load_reference_session_from_json)
        json_row.addWidget(self.load_ref_json_but, 1)

        self.open_ref_json_dir_but = QPushButton(
            lang.Lang(en="JSON Folder", ja=u"JSON フォルダ").output()
        )
        self.open_ref_json_dir_but.clicked.connect(self.open_reference_session_folder)
        json_row.addWidget(self.open_ref_json_dir_but, 0)
        reg_layout.addLayout(json_row)
        layout.addWidget(reg_box)

        # 上書きオプション
        opt_box = QGroupBox(
            lang.Lang(en="Step 2 : Overwrite & Weight Reapply Options", ja=u"ステップ 2：上書き＆ウェイト再適用オプション").output()
        )
        opt_layout = QVBoxLayout(opt_box)
        opt_layout.setSpacing(4)

        self.ref_opt_orient_chk = QCheckBox(
            lang.Lang(
                en="Overwrite Local Rotation Axis (jointOrient, keeps child positions)",
                ja=u"Local Rotation Axis（jointOrient）をリファレンスで上書き（子位置維持・HumanIK 軸修正）",
            ).output()
        )
        self.ref_opt_orient_chk.setChecked(True)
        opt_layout.addWidget(self.ref_opt_orient_chk)

        self.ref_opt_rot_order_chk = QCheckBox(
            lang.Lang(
                en="Match Rotate Order to Reference",
                ja=u"回転順序（Rotate Order）もリファレンスに合わせる",
            ).output()
        )
        self.ref_opt_rot_order_chk.setChecked(True)
        opt_layout.addWidget(self.ref_opt_rot_order_chk)

        self.ref_opt_pos_chk = QCheckBox(
            lang.Lang(
                en="Also overwrite joint world positions from Reference",
                ja=u"ジョイントのワールド位置もリファレンスに合わせる",
            ).output()
        )
        self.ref_opt_pos_chk.setChecked(False)
        opt_layout.addWidget(self.ref_opt_pos_chk)

        self.ref_opt_rename_chk = QCheckBox(
            lang.Lang(
                en="Apply joint renames configured in Mapping UI",
                ja=u"調整 UI で設定したジョイント名リネームを適用する",
            ).output()
        )
        self.ref_opt_rename_chk.setChecked(True)
        opt_layout.addWidget(self.ref_opt_rename_chk)

        self.ref_opt_bind_added_chk = QCheckBox(
            lang.Lang(
                en="Include newly added joints when rebinding skinCluster",
                ja=u"構造追加した新規ジョイントも再バインド時のインフルエンスに含める",
            ).output()
        )
        self.ref_opt_bind_added_chk.setChecked(True)
        opt_layout.addWidget(self.ref_opt_bind_added_chk)

        self.ref_opt_auto_dialog_chk = QCheckBox(
            lang.Lang(
                en="Automatically open Rename / Structure UI when names or hierarchy differ",
                ja=u"ジョイント名や構造に差分がある場合は自動でリネーム＆構造調整 UI を開く",
            ).output()
        )
        self.ref_opt_auto_dialog_chk.setChecked(True)
        opt_layout.addWidget(self.ref_opt_auto_dialog_chk)
        layout.addWidget(opt_box)

        # 照合サマリー表示と実行ボタン
        self.ref_summary_label = QLabel(
            lang.Lang(
                en="Register both skeletons to inspect naming / hierarchy differences.",
                ja=u"現在ジョイントとリファレンスジョイントを登録すると差分診断が表示されます。",
            ).output()
        )
        self.ref_summary_label.setWordWrap(True)
        qt.change_button_color(self.ref_summary_label, textColor=[210, 218, 228], bgColor=[44, 46, 52])
        self.ref_summary_label.setMargin(6)
        layout.addWidget(self.ref_summary_label)

        exec_row = QHBoxLayout()
        exec_row.setSpacing(6)
        self.open_ref_map_but = QPushButton(
            lang.Lang(en="Open Rename / Structure UI...", ja=u"リネーム・構造調整 UI を開く...").output()
        )
        self.open_ref_map_but.setMinimumHeight(32)
        self.open_ref_map_but.clicked.connect(self.open_reference_mapping_ui)
        exec_row.addWidget(self.open_ref_map_but, 1)

        self.exec_ref_overwrite_but = QPushButton(
            lang.Lang(
                en="Save JSON & Overwrite / Create Reference Bones",
                ja=u"JSON 保存 ＆ リファレンスで上書き／新規作成",
            ).output()
        )
        self.exec_ref_overwrite_but.setMinimumHeight(32)
        self.exec_ref_overwrite_but.clicked.connect(self.run_reference_joint_overwrite)
        exec_row.addWidget(self.exec_ref_overwrite_but, 2)
        layout.addLayout(exec_row)

        layout.addStretch(1)
        return outer

    def store_quick_axis_reference(self):
        """選択したリファレンスボーン（単体または複数指チェーン）の軸方向を JSON 保存なしでメモリへ一時保存する。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(
                    en="Select a reference joint (or finger chain) in the viewport first.",
                    ja=u"手本にするリファレンスボーンをビューポートで選択してください。",
                ).output(),
                error=True,
            )
            return

        include_children = self.quick_axis_children_chk.isChecked()
        try:
            self._quick_axis_ref = reference_joint_helper.capture_quick_axis_reference(
                sel_joints,
                include_children=include_children,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Axis store error: {0}", ja=u"方向の一時保存エラー: {0}").output().format(exc),
                error=True,
            )
            return

        entries = self._quick_axis_ref.get("entries") or [self._quick_axis_ref]
        name_disp = self._quick_axis_ref["short_name"]
        if len(entries) > 1:
            name_disp = "{0} (+{1})".format(name_disp, len(entries) - 1)
        disp = lang.Lang(
            en="Stored Axis: {0} (RotateOrder: {1})",
            ja=u"一時保存中の方向: {0}（RotateOrder: {1}）",
        ).output().format(name_disp, self._quick_axis_ref["rotateOrderLabel"])
        self.quick_axis_label.setText(disp)
        self.quick_axis_label.setToolTip("\n".join(e["full_path"] for e in entries[:30]))
        self._set_status(
            lang.Lang(
                en="Stored axis direction from {0} ({1} bone(s), no JSON saved).",
                ja=u"{0} のボーン軸方向を一時保存しました（{1} 本・JSON 保存なし）。変更したいボーンを選択してください。",
            ).output().format(self._quick_axis_ref["short_name"], len(entries)),
            error=False,
        )

    def apply_quick_axis_to_selected(self):
        """一時保存したリファレンス方向へ、子階層を回転させずに選択ボーンのローカル回転軸だけを変更する。"""
        if not self._quick_axis_ref:
            self._set_status(
                lang.Lang(
                    en="Store a reference bone axis direction first.",
                    ja=u"先に手本ボーンを選択して「リファレンス方向を一時保存」を押してください。",
                ).output(),
                error=True,
            )
            return

        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(
                    en="Select target joint(s) to change axis direction.",
                    ja=u"軸方向を変更したいボーンをビューポートで選択してください。",
                ).output(),
                error=True,
            )
            return

        include_children = self.quick_axis_children_chk.isChecked()
        match_rot_order = self.quick_axis_rot_order_chk.isChecked()
        update_skin = self.quick_axis_skin_chk.isChecked()

        cmds.undoInfo(openChunk=True, chunkName="SIWE_QuickApplyAxis")
        try:
            res = reference_joint_helper.apply_quick_axis_to_joints(
                sel_joints,
                self._quick_axis_ref,
                include_children=include_children,
                match_rotate_order=match_rot_order,
                update_skin_bind_pre=update_skin,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Quick axis apply error: {0}", ja=u"軸方向の変更エラー: {0}").output().format(exc),
                error=True,
            )
            raise
        finally:
            cmds.undoInfo(closeChunk=True)

        upd_cnt = len(res["updated"])
        skip_cnt = len(res["skipped"])
        skin_cnt = len(res["updated_skins"])
        end_cnt = int(res.get("end_aligned", 0))
        msg = lang.Lang(
            en="Quick Axis Applied ({0}) | Updated:{1} EndAligned:{2} Skipped:{3}",
            ja=u"軸方向を変更しました（基準: {0}） ｜ 変更:{1} 本 / 末端揃え:{2} / スキップ:{3}",
        ).output().format(self._quick_axis_ref["short_name"], upd_cnt, end_cnt, skip_cnt)
        if skin_cnt > 0:
            msg += lang.Lang(
                en=" | Skin bindPreMatrix:{0}",
                ja=u" ｜ スキン補正:{0} 件",
            ).output().format(skin_cnt)
        detail = ""
        if res["skipped"]:
            detail = lang.Lang(
                en="Skipped (locked or connected):\n  ",
                ja=u"ロックまたは入力接続のためスキップ:\n  ",
            ).output() + "\n  ".join(j.split("|")[-1] for j in res["skipped"])
        self._set_status(msg, error=(upd_cnt == 0 and skip_cnt > 0), detail=detail or None)

    def freeze_quick_selected_bone_rotations(self):
        """選択ボーンの回転（Rotate / RotateAxis）を子階層を回転させずに jointOrient へフリーズする。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(
                    en="Select bone(s) to freeze rotation first.",
                    ja=u"回転をフリーズするボーンをビューポートで選択してください。",
                ).output(),
                error=True,
            )
            return

        include_children = self.quick_axis_children_chk.isChecked()
        update_skin = self.quick_axis_skin_chk.isChecked()

        cmds.undoInfo(openChunk=True, chunkName="SIWE_QuickFreezeRotation")
        try:
            res = reference_joint_helper.freeze_quick_selected_rotations(
                sel_joints,
                include_children=include_children,
                update_skin_bind_pre=update_skin,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Freeze rotation error: {0}", ja=u"回転フリーズエラー: {0}").output().format(exc),
                error=True,
            )
            raise
        finally:
            cmds.undoInfo(closeChunk=True)

        fz_cnt = len(res["frozen"])
        skip_cnt = len(res["skipped"])
        skin_cnt = len(res["updated_skins"])
        msg = lang.Lang(
            en="Frozen selected bone rotation | Frozen:{0} Skipped:{1}",
            ja=u"選択ボーンの回転をフリーズしました ｜ フリーズ:{0} 本 / スキップ:{1} 本",
        ).output().format(fz_cnt, skip_cnt)
        if skin_cnt > 0:
            msg += lang.Lang(
                en=" | Skin bindPreMatrix:{0}",
                ja=u" ｜ スキン補正:{0} 件",
            ).output().format(skin_cnt)
        detail = ""
        if res["skipped"]:
            detail = lang.Lang(
                en="Skipped (locked or connected):\n  ",
                ja=u"ロックまたは入力接続のためスキップ:\n  ",
            ).output() + "\n  ".join(j.split("|")[-1] for j in res["skipped"])
        self._set_status(msg, error=(fz_cnt == 0 and skip_cnt > 0), detail=detail or None)

    def toggle_quick_axis_lra(self):
        """クイック軸変更エリアから選択ボーンのローカル回転軸表示（LRA）を切り替える。"""
        joints = rig_cleanup_helper.collect_target_joints(
            include_children=self.quick_axis_children_chk.isChecked()
        )
        if not joints:
            self._set_status(
                lang.Lang(en="Select one or more joints first.", ja=u"軸表示を切り替えるボーンを選択してください。").output(),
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

    def _refresh_reference_mapping_summary(self):
        """現在ジョイントとリファレンスジョイントの照合サマリーを更新する。"""
        if not self._ref_source_records:
            self.ref_summary_label.setText(
                lang.Lang(
                    en="Register or load a Reference skeleton to overwrite or create bones.",
                    ja=u"リファレンスジョイントを登録（または JSON 読込）すると上書き・新規作成できます。",
                ).output()
            )
            return
        if not self._ref_cur_records:
            pfx_info = reference_joint_helper.detect_skeleton_prefix_info(self._ref_source_records)
            self.ref_summary_label.setText(
                lang.Lang(
                    en="Create Mode (No Current Skeleton) | Will create {0} bone(s) from Reference ({1})",
                    ja=u"新規作成モード（現在ジョイント未登録） ｜ リファレンスから {0} 本を新規作成（ルート: {1}）",
                ).output().format(len(self._ref_source_records), pfx_info["root_short"])
            )
            return
        if self._ref_mapping_data is None:
            self._ref_mapping_data = reference_joint_helper.build_auto_mapping(
                self._ref_cur_records, self._ref_source_records
            )
        cur_rows = self._ref_mapping_data.get("current_rows") or []
        extra_rows = self._ref_mapping_data.get("extra_ref_rows") or []
        overwrite_cnt = sum(1 for r in cur_rows if r["action"] == "overwrite")
        del_cnt = sum(1 for r in cur_rows if r["action"] == "delete_merge")
        unmatched_cnt = sum(1 for r in cur_rows if not r.get("ref_full"))
        add_cnt = sum(1 for r in extra_rows if r["action"] == "add")

        self.ref_summary_label.setText(
            lang.Lang(
                en="Overwrite Mode | Match:{0} / Unmatched Current:{1} (Del:{2}) / Extra Ref:{3} (Add:{4}) | Meshes:{5}",
                ja=u"上書きモード ｜ 対応:{0} 本 / 未対応(現在側):{1} 本（削除統合:{2}） / 追加候補:{3} 本（追加:{4}） ｜ 対象メッシュ:{5} 件",
            ).output().format(
                overwrite_cnt, unmatched_cnt, del_cnt, len(extra_rows), add_cnt, len(self._ref_cur_meshes)
            )
        )

    def clear_current_skeleton_for_ref(self):
        """登録済みの現在ジョイントをクリアし、リファレンスボーン新規作成モードへ切り替える。"""
        self._ref_cur_records = []
        self._ref_cur_meshes = []
        self._ref_mapping_data = None
        self.ref_cur_label.setText(
            lang.Lang(
                en="Current Skeleton: (Not set -> Create mode)",
                ja=u"現在のジョイント: 未登録（未登録時はリファレンスを新規作成）",
            ).output()
        )
        self.ref_cur_label.setToolTip("")
        self._refresh_reference_mapping_summary()
        self._set_status(
            lang.Lang(
                en="Cleared Current Skeleton registration (Create mode enabled).",
                ja=u"現在ジョイントの登録をクリアしました（実行時はリファレンスボーンを新規作成します）。",
            ).output(),
            error=False,
        )

    def register_current_skeleton_for_ref(self):
        """選択ジョイント・メッシュ（または記憶ジョイント）から現在のスケルトン全体と対象メッシュを登録する。"""
        meshes = self._get_selected_polygon_transforms()
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []

        seed_nodes = list(meshes) + list(sel_joints)
        if not seed_nodes and self._cached_joints:
            seed_nodes = _resolve_cached_joints(self._cached_joints)
            sel_joints = list(seed_nodes)

        if not seed_nodes:
            self._set_status(
                lang.Lang(
                    en="Select a current joint or bound mesh first.",
                    ja=u"現在のジョイントまたはスキニング済みメッシュを選択してください。",
                ).output(),
                error=True,
            )
            return

        target_meshes = rig_cleanup_helper.find_meshes_sharing_skeleton(seed_nodes)
        for m in meshes:
            if _get_skin_cluster(m) and m not in target_meshes:
                target_meshes.append(m)

        seed_joints = list(sel_joints)
        for m in target_meshes:
            sc = _get_skin_cluster(m)
            if sc:
                infs = cmds.ls(cmds.skinCluster(sc, q=True, inf=True) or [], type="joint", long=True) or []
                seed_joints.extend(infs)

        cur_joints, roots = reference_joint_helper.collect_skeleton_hierarchy(seed_joints)
        if not cur_joints:
            self._set_status(
                lang.Lang(
                    en="No current joints found from selection.",
                    ja=u"選択対象から現在のスケルトン階層を取得できませんでした。",
                ).output(),
                error=True,
            )
            return

        self._ref_cur_records = reference_joint_helper.snapshot_skeleton_info(cur_joints)
        self._ref_cur_meshes = target_meshes
        self._ref_mapping_data = None

        root_disp = roots[0].split("|")[-1] if roots else cur_joints[0].split("|")[-1]
        self.ref_cur_label.setText(
            lang.Lang(
                en="Current: {0} ({1} joints / {2} mesh(es))",
                ja=u"現在: {0}（全 {1} 本 / {2} メッシュ）",
            ).output().format(root_disp, len(self._ref_cur_records), len(target_meshes))
        )
        self.ref_cur_label.setToolTip("\n".join(cur_joints[:40]))
        self._refresh_reference_mapping_summary()
        self._set_status(
            lang.Lang(
                en="Registered current full skeleton: {0} ({1} joints, {2} mesh(es)).",
                ja=u"現在のスケルトン全体を登録しました: {0}（{1} 本 / {2} メッシュ）",
            ).output().format(root_disp, len(self._ref_cur_records), len(target_meshes)),
            error=False,
        )

    def register_reference_skeleton(self):
        """選択ジョイントを含むリファレンススケルトン全体（ルートから全階層）を登録する。"""
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(
                    en="Select a reference joint in Maya first.",
                    ja=u"リファレンスにするジョイントを Maya 上で選択してください。",
                ).output(),
                error=True,
            )
            return

        ref_joints, roots = reference_joint_helper.collect_skeleton_hierarchy(sel_joints)
        if not ref_joints:
            self._set_status(
                lang.Lang(en="No reference joints found.", ja=u"リファレンスジョイントを取得できませんでした。").output(),
                error=True,
            )
            return

        self._ref_source_records = reference_joint_helper.snapshot_skeleton_info(ref_joints)
        self._ref_mapping_data = None
        pfx_info = reference_joint_helper.detect_skeleton_prefix_info(self._ref_source_records)
        root_disp = pfx_info["root_short"] or (roots[0].split("|")[-1] if roots else ref_joints[0].split("|")[-1])
        self.ref_src_label.setText(
            lang.Lang(
                en="Reference: {0} ({1} joints)",
                ja=u"リファレンス: {0}（全 {1} 本）",
            ).output().format(root_disp, len(self._ref_source_records))
        )
        self.ref_src_label.setToolTip("\n".join(ref_joints[:40]))
        self._refresh_reference_mapping_summary()
        self._set_status(
            lang.Lang(
                en="Registered full reference skeleton: {0} ({1} joints).",
                ja=u"リファレンススケルトン全体を登録しました: {0}（{1} 本）",
            ).output().format(root_disp, len(self._ref_source_records)),
            error=False,
        )

    def load_reference_session_from_json(self):
        """他シーンで保存したリファレンスジョイント JSON を読み込み、リファレンスとして登録する。"""
        start_dir = reference_joint_helper.get_session_storage_dir(_get_storage_dir())
        file_res = QFileDialog.getOpenFileName(
            self,
            lang.Lang(en="Load Reference Skeleton JSON", ja=u"リファレンスジョイント JSON を選択").output(),
            start_dir,
            "JSON Files (*.json)",
        )
        json_path = file_res[0] if isinstance(file_res, (tuple, list)) else file_res
        if not json_path or not os.path.exists(json_path):
            return

        try:
            payload = reference_joint_helper.load_reference_session_json(json_path)
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Failed to load Reference JSON: {0}", ja=u"リファレンス JSON 読込エラー: {0}").output().format(exc),
                error=True,
            )
            return

        self._ref_source_records = payload.get("reference_joints") or []
        self._ref_mapping_data = None
        pfx_info = reference_joint_helper.detect_skeleton_prefix_info(self._ref_source_records)
        root_disp = pfx_info["root_short"] or (self._ref_source_records[0]["short_name"] if self._ref_source_records else "-")
        self.ref_src_label.setText(
            lang.Lang(
                en="Reference [JSON]: {0} ({1} joints)",
                ja=u"リファレンス[JSON]: {0}（全 {1} 本）",
            ).output().format(root_disp, len(self._ref_source_records))
        )
        self.ref_src_label.setToolTip(json_path)
        self._refresh_reference_mapping_summary()
        self._set_status(
            lang.Lang(
                en="Loaded Reference skeleton from JSON: {0} ({1} joints).",
                ja=u"JSON からリファレンススケルトンを読み込みました: {0}（{1} 本）",
            ).output().format(root_disp, len(self._ref_source_records)),
            error=False,
            detail=json_path,
        )

    def _prompt_character_prefix_for_reference(self, is_create_mode=False):
        """リファレンスボーンのプレフィックス規則（○○_Hips / _Hips / Hips）に応じてキャラ名を確認・入力させる。"""
        pfx_info = reference_joint_helper.detect_skeleton_prefix_info(self._ref_source_records)
        detected_pfx = pfx_info["prefix"]
        pattern_type = pfx_info["pattern_type"]
        root_base = pfx_info["root_base"] or "Hips"

        # 現在スケルトン側に既存プレフィックスがあれば入力欄の初期候補にする
        default_suggest = ""
        if self._ref_cur_records:
            cur_pfx_info = reference_joint_helper.detect_skeleton_prefix_info(self._ref_cur_records)
            default_suggest = cur_pfx_info["prefix"]

        action_ja = u"新規作成" if is_create_mode else u"変更（上書き）"
        action_en = "create" if is_create_mode else "overwrite/rename"

        if pattern_type == "named_prefix" and detected_pfx:
            ans = QMessageBox.question(
                self,
                "SIWeightEditor Improve",
                lang.Lang(
                    en="Reference skeleton uses character prefix '{0}' (e.g. {0}_{1}).\nDo you want to {2} bones with '{0}'?\n\nClick 'No' to enter a new character name.",
                    ja=u"リファレンスボーンにキャラ名「{0}」（例: {0}_{1}）が設定されています。\n「{0}」のボーンへ{2}しますか？\n\n「いいえ」を選択すると新しいキャラ名を入力できます。",
                ).output().format(detected_pfx, root_base, action_ja if lang.Lang(en="en", ja="ja").output() == "ja" else action_en),
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                QMessageBox.Yes,
            )
            if ans == QMessageBox.Cancel:
                return False, ""
            if ans == QMessageBox.Yes:
                return True, detected_pfx

            # 「いいえ」の場合は新しいキャラ名を入力させる
            new_name, ok = QInputDialog.getText(
                self,
                lang.Lang(en="Enter New Character Name", ja=u"新しいキャラ名を入力").output(),
                lang.Lang(
                    en="Enter new character prefix (e.g. charA -> charA_{0} / leave blank for no prefix):",
                    ja=u"新しいキャラ名を入力してください（例: charA → charA_{0} ／ 空欄でプレフィックスなし）:",
                ).output().format(root_base),
                QLineEdit.Normal,
                default_suggest,
            )
            if not ok:
                return False, ""
            return True, new_name.strip().rstrip("_")

        # "_Hips" または "Hips" の場合はキャラ名を決めるダイアログを表示する
        new_name, ok = QInputDialog.getText(
            self,
            lang.Lang(en="Set Character Name Prefix", ja=u"キャラ名（プレフィックス）を設定").output(),
            lang.Lang(
                en="Reference bone '{0}' has no character name prefix.\nEnter character name (e.g. charA -> charA_{1} / leave blank for '{1}'):",
                ja=u"リファレンスボーン「{0}」にキャラ名が付いていません。\nキャラ名を入力してください（例: charA → charA_{1} ／ 空欄で「{1}」のまま）:",
            ).output().format(pfx_info["root_short"] or root_base, root_base),
            QLineEdit.Normal,
            default_suggest,
        )
        if not ok:
            return False, ""
        return True, new_name.strip().rstrip("_")

    def _apply_target_prefix_to_mapping(self, target_prefix):
        """決定したキャラ名プレフィックスを現在のマッピング辞書（上書き先名・追加名）へ反映する。"""
        if not self._ref_mapping_data:
            return
        prefixed_refs = reference_joint_helper.apply_prefix_to_records(self._ref_source_records, target_prefix=target_prefix)
        ref_new_name_map = {r["full_path"]: r["prefixed_name"] for r in prefixed_refs}

        for row in (self._ref_mapping_data.get("current_rows") or []):
            rfp = row.get("ref_full") or ""
            if rfp and rfp in ref_new_name_map and row.get("action") != "delete_merge":
                desired = ref_new_name_map[rfp]
                if desired != row.get("cur_short"):
                    self._ref_mapping_data["has_diff"] = True
                row["new_name"] = desired

        for row in (self._ref_mapping_data.get("extra_ref_rows") or []):
            rfp = row.get("ref_full") or ""
            if rfp and rfp in ref_new_name_map:
                row["new_name"] = ref_new_name_map[rfp]

    def _ensure_reference_pair_ready(self, require_current=True):
        """実行前にリファレンス（および必要時現在ジョイント）が揃っているか確認する。"""
        if not self._ref_source_records:
            sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
            if sel_joints:
                self.register_reference_skeleton()
        if not self._ref_source_records:
            self._set_status(
                lang.Lang(
                    en="Please register or load a Reference skeleton first.",
                    ja=u"先にリファレンスジョイントを登録（または JSON 読込）してください。",
                ).output(),
                error=True,
            )
            return False

        if not require_current:
            return True

        if not self._ref_cur_records:
            self._set_status(
                lang.Lang(
                    en="Please register Current Skeleton first to open mapping UI.",
                    ja=u"対応調整 UI を開くには現在のジョイントを登録してください。",
                ).output(),
                error=True,
            )
            return False

        cur_set = {r["full_path"] for r in self._ref_cur_records}
        ref_set = {r["full_path"] for r in self._ref_source_records}
        if cur_set & ref_set:
            self._set_status(
                lang.Lang(
                    en="Current skeleton and Reference skeleton overlap. Please select separate skeletons.",
                    ja=u"現在のジョイントとリファレンスジョイントが重複しています。別のスケルトンを登録してください。",
                ).output(),
                error=True,
            )
            return False

        if self._ref_mapping_data is None:
            self._ref_mapping_data = reference_joint_helper.build_auto_mapping(
                self._ref_cur_records, self._ref_source_records
            )
        return True

    def save_reference_session_only(self):
        """リファレンスジョイント（および登録済みなら現在ジョイント）の情報を JSON へ保存する（他シーン再利用向け）。"""
        if not self._ensure_reference_pair_ready(require_current=False):
            return
        try:
            save_path, _ = reference_joint_helper.save_reference_session_json(
                _get_storage_dir(),
                self._ref_cur_records,
                self._ref_source_records,
                self._ref_cur_meshes,
            )
            self._set_status(
                lang.Lang(
                    en="Saved Reference skeleton JSON (reusable in other scenes).",
                    ja=u"リファレンスジョイント情報を JSON 保存しました（他シーンでも読込可能）。",
                ).output(),
                error=False,
                detail=save_path,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="JSON save error: {0}", ja=u"JSON 保存エラー: {0}").output().format(exc),
                error=True,
            )

    def open_reference_session_folder(self):
        """リファレンスジョイント用セッション JSON フォルダを開く。"""
        folder = os.path.normpath(reference_joint_helper.get_session_storage_dir(_get_storage_dir()))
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

    def open_reference_mapping_ui(self):
        """リネーム＆構造調整ダイアログを開いてユーザーによる調整を受け付ける。"""
        if not self._ensure_reference_pair_ready(require_current=True):
            return False
        dialog = reference_joint_helper.ReferenceJointMappingDialog(
            self._ref_cur_records,
            self._ref_source_records,
            self._ref_mapping_data,
            parent=self,
        )
        exec_fn = getattr(dialog, "exec_", None) or getattr(dialog, "exec")
        if exec_fn() == QDialog.Accepted:
            self._ref_mapping_data = dialog.get_result_mapping()
            self._refresh_reference_mapping_summary()
            return True
        return False

    def run_reference_joint_overwrite(self):
        """キャラ名確認を経て、現在ジョイントがあれば全階層上書き＆ウェイト再適用、未登録ならリファレンスボーンを新規作成する。"""
        if not self._ensure_reference_pair_ready(require_current=False):
            return

        is_create_mode = (not self._ref_cur_records)
        ok_pfx, target_prefix = self._prompt_character_prefix_for_reference(is_create_mode=is_create_mode)
        if not ok_pfx:
            self._set_status(
                lang.Lang(en="Operation cancelled.", ja=u"処理をキャンセルしました。").output(),
                error=False,
            )
            return

        # 現在ジョイントが未登録の場合はリファレンスボーン一式をシーンへ新規作成する
        if is_create_mode:
            cmds.undoInfo(openChunk=True, chunkName="SIWE_CreateReferenceBones")
            try:
                save_path, _ = reference_joint_helper.save_reference_session_json(
                    _get_storage_dir(),
                    [],
                    self._ref_source_records,
                    [],
                )
                created_res = reference_joint_helper.create_skeleton_from_reference_records(
                    self._ref_source_records,
                    target_prefix=target_prefix,
                )
            except Exception as exc:
                self._set_status(
                    lang.Lang(en="Reference bone creation error: {0}", ja=u"リファレンスボーン作成エラー: {0}").output().format(exc),
                    error=True,
                )
                raise
            finally:
                cmds.undoInfo(closeChunk=True)

            root_name = created_res["roots"][0].split("|")[-1] if created_res["roots"] else "-"
            short_msg = lang.Lang(
                en="Created Reference skeleton: {0} ({1} bone(s))",
                ja=u"リファレンスボーンを新規作成しました: {0}（{1} 本）",
            ).output().format(root_name, len(created_res["created"]))
            detail_msg = lang.Lang(
                en="Saved Reference JSON: {0}\nRoot: {1}",
                ja=u"保存 JSON: {0}\n作成ルート: {1}",
            ).output().format(save_path, root_name)
            self._set_status(short_msg, error=False, detail=detail_msg)
            return

        # 現在ジョイントが登録されている場合は全階層の上書き・リネーム・構造調整＆ウェイト再適用を実行する
        if not self._ensure_reference_pair_ready(require_current=True):
            return

        self._apply_target_prefix_to_mapping(target_prefix)
        self._refresh_reference_mapping_summary()

        # 名前や構造に差分がある場合は自動でリネーム・構造調整 UI を開いて確認してもらう
        if self.ref_opt_auto_dialog_chk.isChecked() and self._ref_mapping_data.get("has_diff", False):
            accepted = self.open_reference_mapping_ui()
            if not accepted:
                self._set_status(
                    lang.Lang(en="Reference joint overwrite cancelled.", ja=u"リファレンス上書きをキャンセルしました。").output(),
                    error=False,
                )
                return

        cmds.undoInfo(openChunk=True, chunkName="SIWE_ReferenceJointOverwrite")
        try:
            res = reference_joint_helper.execute_reference_joint_overwrite(
                self._ref_cur_records,
                self._ref_source_records,
                self._ref_mapping_data,
                self._ref_cur_meshes,
                _get_storage_dir(),
                overwrite_orient=self.ref_opt_orient_chk.isChecked(),
                overwrite_position=self.ref_opt_pos_chk.isChecked(),
                overwrite_rotate_order=self.ref_opt_rot_order_chk.isChecked(),
                apply_rename=self.ref_opt_rename_chk.isChecked(),
                include_added_in_skin=self.ref_opt_bind_added_chk.isChecked(),
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Reference overwrite error: {0}", ja=u"リファレンス上書きエラー: {0}").output().format(exc),
                error=True,
            )
            raise
        finally:
            cmds.undoInfo(closeChunk=True)

        self.reload_record_list()
        short_msg = lang.Lang(
            en="Overwrite done | Axis:{0} Added:{1} Deleted:{2} Renamed:{3} Meshes:{4}",
            ja=u"リファレンス上書き完了 ｜ 軸上書き:{0} 追加:{1} 削除統合:{2} リネーム:{3} 再バインド:{4} メッシュ",
        ).output().format(
            res["overwritten"],
            res["added"],
            res["deleted"],
            res["renamed"],
            len(res["rebound_meshes"]),
        )
        detail_msg = lang.Lang(
            en="Session JSON: {0}\nRebound Meshes:\n  {1}",
            ja=u"保存 JSON: {0}\nウェイト再適用メッシュ:\n  {1}",
        ).output().format(
            res["session_json"],
            "\n  ".join(m.split("|")[-1] for m in res["rebound_meshes"]) if res["rebound_meshes"] else "-",
        )
        self._set_status(short_msg, error=False, detail=detail_msg)
        if self.editor is not None and not getattr(self.editor, "closed_flag", False):
            try:
                self.editor.get_set_skin_weight(cycle=True)
                self.editor.set_message(msg="- " + short_msg + " -", error=False)
            except Exception:
                pass

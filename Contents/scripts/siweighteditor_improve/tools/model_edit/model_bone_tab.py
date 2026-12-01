# -*- coding: utf-8 -*-
"""モデル / ボーン修正タブ（ウェイト保持・JSON 退避＆再バインド復元）の UI とハンドラ。"""

import json
import os

from maya import cmds
from maya import mel

from ... import lang
from ... import qt
from ...qt import *
from .. import rig_cleanup_helper
from . import core
from .core import (
    LAST_JOINT_CACHE_FILENAME,
    _active_storage_dir as _get_storage_dir,
    _clear_last_seed_joints,
    _detach_and_freeze_for_modeling,
    _find_hips_joint_in_skeleton,
    _format_frame_value,
    _get_skin_cluster,
    _is_hips_named_joint,
    _resolve_cached_joints,
    _resolve_target_mesh_for_record,
    _save_last_seed_joints,
    export_mesh_skin_json,
    finish_modeling_and_restore,
)

class ModelBoneTabMixin(object):
    """モデル / ボーン修正タブの UI 構築とイベント処理を提供する Mixin。"""

    def _build_model_bone_tab(self):
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        guide_label = QLabel(
            lang.Lang(
                en="Safely edit skinned meshes (verts/edges) AND bone positions while preserving weights via JSON.",
                ja=u"メッシュ（頂点移動・エッジ追加/削除）だけでなくボーン位置の変更にも対応します。\nJSON へ記録・解除してから自由にモデルやジョイントを修正し、完了後に新ボーン位置で再バインド＆ウェイト復元を行います。",
            ).output()
        )
        guide_label.setWordWrap(True)
        qt.change_button_color(guide_label, textColor=[220, 220, 220], bgColor=[50, 52, 58])
        guide_label.setMargin(6)
        layout.addWidget(guide_label)

        # ステップ：修正開始
        step1_box = QGroupBox(
            lang.Lang(
                en="Step 1 : Start Editing (Record JSON -> Freeze & Unbind)",
                ja=u"ステップ 1：修正開始（JSON 記録 → フリーズ・ヒストリ削除・バインド解除）",
            ).output()
        )
        step1_layout = QVBoxLayout(step1_box)
        step1_layout.setSpacing(4)

        frame_row = QHBoxLayout()
        frame_row.setContentsMargins(0, 0, 0, 0)
        frame_row.setSpacing(6)

        self.restore_frame_chk = QCheckBox(
            lang.Lang(
                en="Jump to edit frame on start & restore original frame after finish:",
                ja=u"修正開始時に指定フレームへ移動し、完了後に元のフレームへ戻す:",
            ).output()
        )
        self.restore_frame_chk.setChecked(True)
        frame_row.addWidget(self.restore_frame_chk)

        self.edit_frame_spin = QSpinBox(self)
        self.edit_frame_spin.setRange(-100000, 100000)
        self.edit_frame_spin.setValue(0)
        self.edit_frame_spin.setMaximumWidth(72)
        self.edit_frame_spin.setToolTip(
            lang.Lang(
                en="Frame used while editing mesh/bones (default: 0)",
                ja=u"モデリング・ボーン修正時に移動する基準フレーム（デフォルト: 0）",
            ).output()
        )
        self.restore_frame_chk.toggled.connect(self.edit_frame_spin.setEnabled)
        frame_row.addWidget(self.edit_frame_spin)
        frame_row.addWidget(QLabel(lang.Lang(en="f", ja=u"フレーム").output()))
        frame_row.addStretch(1)
        step1_layout.addLayout(frame_row)

        self.bind_pose_chk = QCheckBox(
            lang.Lang(
                en="Go to bind pose before recording weights (Recommended)",
                ja=u"記録前にバインドポーズへ戻す（推奨）",
            ).output()
        )
        self.bind_pose_chk.setChecked(True)
        step1_layout.addWidget(self.bind_pose_chk)

        self.include_shared_meshes_chk = QCheckBox(
            lang.Lang(
                en="Include all meshes sharing the same skeleton (Best when moving bones)",
                ja=u"同じスケルトンを共有する全スキニングメッシュも一括記録・解除（ボーン位置変更時は推奨）",
            ).output()
        )
        self.include_shared_meshes_chk.setChecked(True)
        step1_layout.addWidget(self.include_shared_meshes_chk)

        # 記憶済みジョイント表示行（2 回目以降は未選択でも修正開始可能）
        cached_row = QHBoxLayout()
        cached_row.setContentsMargins(0, 0, 0, 0)
        cached_row.setSpacing(6)

        self.cached_joint_label = QLabel("")
        self.cached_joint_label.setWordWrap(False)
        self.cached_joint_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.cached_joint_label.setFixedHeight(22)
        qt.change_button_color(self.cached_joint_label, textColor=[180, 215, 245], bgColor=[44, 48, 56])
        self.cached_joint_label.setMargin(3)
        cached_row.addWidget(self.cached_joint_label, 1)

        self.clear_cached_joint_but = QPushButton(lang.Lang(en="Clear", ja=u"クリア").output())
        self.clear_cached_joint_but.setFixedHeight(22)
        self.clear_cached_joint_but.setMaximumWidth(64)
        self.clear_cached_joint_but.setToolTip(
            lang.Lang(
                en="Clear temporarily saved joint memory",
                ja=u"一時保存しているジョイント記憶をクリアします",
            ).output()
        )
        self.clear_cached_joint_but.clicked.connect(self.clear_cached_joint_memory)
        cached_row.addWidget(self.clear_cached_joint_but, 0)
        step1_layout.addLayout(cached_row)

        self.start_edit_but = QPushButton(
            lang.Lang(
                en="Record Weights & Start Editing (Selected Mesh / Joint, or Saved Joint)",
                ja=u"選択メッシュ / ジョイント（または記憶ジョイント）で修正開始",
            ).output()
        )
        self.start_edit_but.setMinimumHeight(30)
        self.start_edit_but.clicked.connect(self.start_modeling_selected)
        step1_layout.addWidget(self.start_edit_but)
        layout.addWidget(step1_box)

        # 記録済みバックアップ一覧
        list_box = QGroupBox(
            lang.Lang(en="Recorded Weight Backups (JSON) - Multi-select supported",
                      ja=u"記録済みバックアップ一覧（JSON / 複数選択で一括復元に対応）").output()
        )
        list_layout = QVBoxLayout(list_box)
        list_layout.setSpacing(4)

        self.record_table = QTableWidget(0, 5, self)
        self.record_table.setHorizontalHeaderLabels([
            lang.Lang(en="Mesh", ja=u"メッシュ").output(),
            lang.Lang(en="Status", ja=u"状態").output(),
            lang.Lang(en="Verts", ja=u"元頂点数").output(),
            lang.Lang(en="Bones", ja=u"ボーン数").output(),
            lang.Lang(en="Saved At", ja=u"記録日時").output(),
        ])
        self.record_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.record_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.record_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.record_table.setAlternatingRowColors(True)
        self.record_table.verticalHeader().setVisible(False)
        self.record_table.verticalHeader().setDefaultSectionSize(22)

        header = self.record_table.horizontalHeader()
        resize_fn = getattr(header, "setSectionResizeMode", None) or getattr(header, "setResizeMode")
        resize_fn(0, QHeaderView.Stretch)
        resize_fn(1, QHeaderView.ResizeToContents)
        resize_fn(2, QHeaderView.ResizeToContents)
        resize_fn(3, QHeaderView.ResizeToContents)
        resize_fn(4, QHeaderView.ResizeToContents)
        list_layout.addWidget(self.record_table, 1)

        list_btn_row = QHBoxLayout()
        self.reload_list_but = QPushButton(lang.Lang(en="Refresh", ja=u"一覧更新").output())
        self.reload_list_but.clicked.connect(self.reload_record_list)
        list_btn_row.addWidget(self.reload_list_but)

        self.select_editing_but = QPushButton(lang.Lang(en="Select Editing", ja=u"修正中を全選択").output())
        self.select_editing_but.clicked.connect(self.select_all_editing_records)
        list_btn_row.addWidget(self.select_editing_but)

        self.select_mesh_but = QPushButton(lang.Lang(en="Select Mesh", ja=u"対象メッシュ選択").output())
        self.select_mesh_but.clicked.connect(self.select_recorded_mesh)
        list_btn_row.addWidget(self.select_mesh_but)

        self.open_folder_but = QPushButton(lang.Lang(en="Open JSON Folder", ja=u"JSONフォルダを開く").output())
        self.open_folder_but.clicked.connect(self.open_json_folder)
        list_btn_row.addWidget(self.open_folder_but)

        list_btn_row.addStretch(1)

        self.delete_record_but = QPushButton(lang.Lang(en="Delete JSON", ja=u"選択 JSON 削除").output())
        self.delete_record_but.clicked.connect(self.delete_selected_record)
        list_btn_row.addWidget(self.delete_record_but)
        list_layout.addLayout(list_btn_row)

        layout.addWidget(list_box, 1)

        # ステップ：修正完了
        step2_box = QGroupBox(
            lang.Lang(
                en="Step 2 : Finish Editing (Clean bindPose -> Freeze -> Rebind -> Restore)",
                ja=u"ステップ 2：修正完了（古い bindPose 整理 → フリーズ → 再バインド → ウェイト復元）",
            ).output()
        )
        step2_layout = QVBoxLayout(step2_box)
        step2_layout.setSpacing(6)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(6)
        opt_row.addWidget(QLabel(lang.Lang(en="Restore:", ja=u"復元方式:").output()))
        self.restore_mode_combo = QComboBox(self)
        self.restore_mode_combo.addItem(
            lang.Lang(en="Auto (Index if same count / Surface if changed)",
                      ja=u"自動（頂点数一致はインデックス / 変更時はサーフェス補間）").output(),
            "auto",
        )
        self.restore_mode_combo.addItem(
            lang.Lang(en="Surface Barycentric (Best for add/delete edges)",
                      ja=u"サーフェス重心補間（エッジ追加・削除・移動向け）").output(),
            "surface",
        )
        self.restore_mode_combo.addItem(
            lang.Lang(en="Vertex Index Only (Same topology)",
                      ja=u"インデックス優先（頂点数が同じ場合）").output(),
            "index",
        )
        opt_row.addWidget(self.restore_mode_combo, 1)

        opt_row.addWidget(QLabel(lang.Lang(en="Smooth New:", ja=u"追加頂点スムース:").output()))
        self.smooth_spin = QSpinBox(self)
        self.smooth_spin.setRange(0, 5)
        self.smooth_spin.setValue(0)
        opt_row.addWidget(self.smooth_spin)
        step2_layout.addLayout(opt_row)

        self.clean_bind_pose_chk = QCheckBox(
            lang.Lang(
                en="Clean orphaned bindPose before rebinding (Recommended after moving bones)",
                ja=u"再バインド前に孤立した古い bindPose を整理する（ボーン位置変更時は推奨）",
            ).output()
        )
        self.clean_bind_pose_chk.setChecked(True)
        step2_layout.addWidget(self.clean_bind_pose_chk)

        finish_btn_row = QHBoxLayout()
        finish_btn_row.setSpacing(6)

        self.finish_edit_but = QPushButton(
            lang.Lang(
                en="Finish & Restore All Recorded Meshes",
                ja=u"修正完了（全メッシュを再バインド＆復元）",
            ).output()
        )
        self.finish_edit_but.setMinimumHeight(30)
        self.finish_edit_but.clicked.connect(lambda: self.finish_modeling_selected(use_viewport_mesh=False))
        finish_btn_row.addWidget(self.finish_edit_but, 2)

        self.apply_to_sel_but = QPushButton(
            lang.Lang(en="Restore to Viewport Mesh", ja=u"選択メッシュへ適用").output()
        )
        self.apply_to_sel_but.setMinimumHeight(30)
        self.apply_to_sel_but.clicked.connect(lambda: self.finish_modeling_selected(use_viewport_mesh=True))
        finish_btn_row.addWidget(self.apply_to_sel_but, 1)
        step2_layout.addLayout(finish_btn_row)

        layout.addWidget(step2_box)
        return tab

    def open_json_folder(self):
        """JSON バックアップ保存先フォルダをエクスプローラーで開く。"""
        folder = os.path.normpath(_get_storage_dir())
        try:
            if hasattr(os, "startfile"):
                os.startfile(folder)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
            self._set_status(
                lang.Lang(en="Opened JSON folder.", ja=u"JSON 保存フォルダを開きました。").output(),
                error=False,
                detail=folder,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Folder open error: {0}", ja=u"フォルダを開けませんでした: {0}").output().format(exc),
                error=True,
            )

    def _update_cached_joint_ui(self):
        """一時保存中の記憶ジョイント表示ラベルとクリアボタンの状態を更新する。"""
        if not hasattr(self, "cached_joint_label"):
            return
        cached = self._cached_joints or []
        if not cached:
            self.cached_joint_label.setText(
                lang.Lang(
                    en="Saved Joint: None (Recorded automatically on Step 1)",
                    ja=u"記憶ジョイント: なし（ステップ 1 実行時に自動記憶）",
                ).output()
            )
            self.cached_joint_label.setToolTip("")
            self.clear_cached_joint_but.setEnabled(False)
            return

        short_names = [j.split("|")[-1] for j in cached]
        head = short_names[0]
        if len(short_names) > 1:
            disp = "{0} (+{1})".format(head, len(short_names) - 1)
        else:
            disp = head

        is_hips_ok = all(_is_hips_named_joint(j) for j in cached)
        if is_hips_ok:
            self.cached_joint_label.setText(
                lang.Lang(
                    en="Saved Joint: {0} (auto-used when unselected)",
                    ja=u"記憶ジョイント: {0}（未選択時に自動使用）",
                ).output().format(disp)
            )
            qt.change_button_color(self.cached_joint_label, textColor=[180, 215, 245], bgColor=[44, 48, 56])
        else:
            self.cached_joint_label.setText(
                lang.Lang(
                    en="Saved Joint: {0} (Not [Char]_Hips - will ask confirmation)",
                    ja=u"記憶ジョイント: {0}（[キャラ名]_Hips 以外・開始時に確認）",
                ).output().format(disp)
            )
            qt.change_button_color(self.cached_joint_label, textColor=[255, 200, 120], bgColor=[62, 48, 38])
        self.cached_joint_label.setToolTip("\n".join(cached[:20]))
        self.clear_cached_joint_but.setEnabled(True)

    def clear_cached_joint_memory(self):
        """一時保存していた記憶ジョイント情報をクリアする。"""
        self._cached_joints = []
        _clear_last_seed_joints()
        self._update_cached_joint_ui()
        self._set_status(
            lang.Lang(
                en="Cleared saved joint memory.",
                ja=u"一時保存していたジョイント記憶をクリアしました。",
            ).output(),
            error=False,
        )

    def _get_selected_records(self):
        rows = sorted(set(idx.row() for idx in self.record_table.selectedIndexes()))
        return [self._records[r] for r in rows if 0 <= r < len(self._records)]

    def reload_record_list(self, select_paths=None):
        """保存フォルダ内の JSON バックアップ一覧を読み込んでテーブルへ表示する。"""
        storage_dir = _get_storage_dir()
        records = []
        for fname in sorted(os.listdir(storage_dir)):
            if not fname.lower().endswith(".json") or fname == LAST_JOINT_CACHE_FILENAME:
                continue
            full_path = os.path.join(storage_dir, fname)
            try:
                with open(full_path, "r") as fp:
                    data = json.load(fp)
                if "weights" not in data or "influences" not in data:
                    continue
                records.append({
                    "path": full_path,
                    "mesh_short": data.get("mesh_short", fname),
                    "mesh_long": data.get("mesh_long", ""),
                    "status": data.get("status", "editing"),
                    "vertex_count": int(data.get("vertex_count", 0)),
                    "bone_count": len(data.get("influences") or []),
                    "saved_at": data.get("saved_at", ""),
                })
            except Exception:
                continue

        # 修正中（editing）を上位、同一ステータス内は新しい順に並べる
        records.sort(key=lambda r: r["saved_at"], reverse=True)
        records.sort(key=lambda r: 0 if r["status"] == "editing" else 1)
        self._records = records

        norm_targets = set()
        if select_paths:
            if isinstance(select_paths, (list, tuple, set)):
                norm_targets = set(os.path.normcase(p) for p in select_paths if p)
            else:
                norm_targets = {os.path.normcase(select_paths)}

        self.record_table.setRowCount(len(records))
        rows_to_select = []
        for idx, rec in enumerate(records):
            mesh_item = QTableWidgetItem(rec["mesh_short"])
            mesh_item.setToolTip(rec["mesh_long"])

            is_editing = rec["status"] == "editing"
            status_text = (
                lang.Lang(en="Editing", ja=u"修正中").output()
                if is_editing
                else lang.Lang(en="Restored", ja=u"復元済").output()
            )
            status_item = QTableWidgetItem(status_text)
            status_item.setForeground(QColor(255, 200, 90) if is_editing else QColor(150, 225, 160))

            vtx_item = QTableWidgetItem(str(rec["vertex_count"]))
            vtx_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            bone_item = QTableWidgetItem(str(rec["bone_count"]))
            bone_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            time_item = QTableWidgetItem(rec["saved_at"])

            self.record_table.setItem(idx, 0, mesh_item)
            self.record_table.setItem(idx, 1, status_item)
            self.record_table.setItem(idx, 2, vtx_item)
            self.record_table.setItem(idx, 3, bone_item)
            self.record_table.setItem(idx, 4, time_item)

            if norm_targets and os.path.normcase(rec["path"]) in norm_targets:
                rows_to_select.append(idx)

        self.record_table.clearSelection()
        if rows_to_select:
            sel_model = self.record_table.selectionModel()
            for r in rows_to_select:
                idx_left = self.record_table.model().index(r, 0)
                idx_right = self.record_table.model().index(r, 4)
                sel_model.select(QItemSelection(idx_left, idx_right), QItemSelectionModel.Select)
        elif records:
            self.record_table.selectRow(0)

    def select_all_editing_records(self):
        """一覧の中から「修正中」ステータスのバックアップをすべて選択する。"""
        self.record_table.clearSelection()
        sel_model = self.record_table.selectionModel()
        count = 0
        for idx, rec in enumerate(self._records):
            if rec["status"] == "editing":
                idx_left = self.record_table.model().index(idx, 0)
                idx_right = self.record_table.model().index(idx, 4)
                sel_model.select(QItemSelection(idx_left, idx_right), QItemSelectionModel.Select)
                count += 1
        self._set_status(
            lang.Lang(en="Selected {0} editing backup(s).", ja=u"修正中のバックアップを {0} 件選択しました。").output().format(count),
            error=(count == 0),
        )

    @staticmethod
    def _disable_auto_keyframe_temporarily():
        """処理中の意図しないキー上書きを防ぐためオートキーを一時停止し、元の状態を返す。"""
        try:
            prev_state = bool(cmds.autoKeyframe(query=True, state=True))
            if prev_state:
                cmds.autoKeyframe(state=False)
            return prev_state
        except Exception:
            return None

    @staticmethod
    def _restore_auto_keyframe_state(prev_state):
        """一時停止していたオートキーを元の状態へ戻す。"""
        if prev_state is True:
            try:
                cmds.autoKeyframe(state=True)
            except Exception:
                pass

    @staticmethod
    def _collect_skeleton_joints_for_meshes(target_meshes):
        """対象メッシュ群のスキンクラスタに紐づくスケルトン全ジョイントを収集する。"""
        seed_joints = []
        seen = set()
        for mesh_long in (target_meshes or []):
            sc = _get_skin_cluster(mesh_long)
            if not sc:
                continue
            infs = cmds.ls(cmds.skinCluster(sc, q=True, inf=True) or [], type="joint", long=True) or []
            for jnt in infs:
                if jnt not in seen and cmds.objExists(jnt):
                    seen.add(jnt)
                    seed_joints.append(jnt)
        if not seed_joints:
            return []

        roots = []
        seen_roots = set()
        for jnt in seed_joints:
            cur = jnt
            while True:
                parents = cmds.listRelatives(cur, parent=True, type="joint", fullPath=True) or []
                if not parents:
                    break
                cur = parents[0]
            if cur not in seen_roots:
                seen_roots.add(cur)
                roots.append(cur)

        all_joints = list(roots)
        seen_all = set(roots)
        for root in roots:
            desc = cmds.listRelatives(root, allDescendents=True, type="joint", fullPath=True) or []
            for child in desc:
                if child not in seen_all and cmds.objExists(child):
                    seen_all.add(child)
                    all_joints.append(child)
        return all_joints

    @classmethod
    def _inspect_skeleton_rotation_state(cls, target_meshes, edit_frame):
        """gotoBindPose 実行前にスケルトンの 0F 回転キー有無と現在の回転値を検査する。"""
        joints = cls._collect_skeleton_joints_for_meshes(target_meshes)
        pre_rot_map = {}
        keyed_at_edit_frame = 0
        non_zero_joints = 0

        for jnt in joints:
            try:
                rot = cmds.getAttr(jnt + ".rotate")[0]
                rot_tuple = (float(rot[0]), float(rot[1]), float(rot[2]))
            except Exception:
                rot_tuple = (0.0, 0.0, 0.0)
            pre_rot_map[jnt] = rot_tuple
            if any(abs(v) > 1e-4 for v in rot_tuple):
                non_zero_joints += 1

            if edit_frame is not None:
                found_key_at_frame = False
                for axis in ("X", "Y", "Z"):
                    attr = "{0}.rotate{1}".format(jnt, axis)
                    t_list = []
                    try:
                        t_list = cmds.keyframe(attr, q=True, timeChange=True) or []
                    except Exception:
                        t_list = []
                    if any(abs(float(t) - float(edit_frame)) <= 1e-4 for t in t_list):
                        found_key_at_frame = True
                        break
                if found_key_at_frame:
                    keyed_at_edit_frame += 1

        return {
            "joints": joints,
            "pre_rot_map": pre_rot_map,
            "keyed_at_edit_frame": keyed_at_edit_frame,
            "all_zero_rot": bool(joints) and (non_zero_joints == 0),
        }

    @staticmethod
    def _sanitize_rotations_after_bind_pose(pre_rot_map):
        """gotoBindPose 後に混入した微小ノイズを 0.0 へ丸め、大きく変化したボーン一覧を返す。"""
        drifted = []
        for jnt, pre_rot in (pre_rot_map or {}).items():
            if not cmds.objExists(jnt):
                continue
            try:
                cur_rot = cmds.getAttr(jnt + ".rotate")[0]
            except Exception:
                continue
            cleaned = []
            changed_small = False
            for val in cur_rot:
                fv = float(val)
                if 0.0 < abs(fv) < 1e-4:
                    cleaned.append(0.0)
                    changed_small = True
                else:
                    cleaned.append(fv)
            if changed_small:
                try:
                    if rig_cleanup_helper._is_attr_editable(jnt, "rotate"):
                        cmds.setAttr(jnt + ".rotate", cleaned[0], cleaned[1], cleaned[2], type="double3")
                except Exception:
                    pass
            # 実行前は (0, 0, 0) だったのに有意な回転が混入したボーンを検知する
            if all(abs(v) <= 1e-4 for v in pre_rot) and any(abs(v) > 1e-4 for v in cleaned):
                drifted.append((jnt.split("|")[-1], cleaned))
        return drifted

    def _confirm_non_hips_saved_joint(self, joints, is_using_cached=False):
        """記憶ジョイントが '[キャラ名]_Hips' でない場合にユーザーへ確認ダイアログを出し、採用ジョイント一覧（または None=中止）を返す。"""
        if not joints or all(_is_hips_named_joint(j) for j in joints):
            return list(joints)

        disp_names = ", ".join(j.split("|")[-1] for j in joints[:5])
        if len(joints) > 5:
            disp_names += " ..."
        hips_candidate = _find_hips_joint_in_skeleton(joints)
        hips_short = hips_candidate.split("|")[-1] if hips_candidate else None

        if is_using_cached:
            base_msg = lang.Lang(
                en="Saved Joint [{0}] does not match '[CharacterName]_Hips'.\nAre you sure you want to start with this joint?",
                ja=u"記憶ジョイント [{0}] は「[キャラ名等]_Hips」になっていません。\nこのまま修正を開始してよろしいですか？",
            ).output().format(disp_names)
        else:
            base_msg = lang.Lang(
                en="Joint to remember [{0}] does not match '[CharacterName]_Hips'.\nDo you want to continue and save this joint?",
                ja=u"記憶ジョイントに登録しようとしている [{0}] は「[キャラ名]_Hips」になっていません。\nこのまま続行してよろしいですか？",
            ).output().format(disp_names)

        if hips_short:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("SIWeightEditor Improve")
            box.setText(
                base_msg
                + lang.Lang(
                    en="\n\nFound Hips joint in the same skeleton: {0}",
                    ja=u"\n\n同じスケルトン内に「{0}」が見つかりました。",
                ).output().format(hips_short)
            )
            use_hips_btn = box.addButton(
                lang.Lang(
                    en="Use {0} & Continue",
                    ja=u"{0} を記憶して続行",
                ).output().format(hips_short),
                QMessageBox.AcceptRole,
            )
            keep_btn = box.addButton(
                lang.Lang(
                    en="Continue As Is",
                    ja=u"このまま続行",
                ).output(),
                QMessageBox.YesRole,
            )
            cancel_btn = box.addButton(
                lang.Lang(en="Cancel", ja=u"キャンセル").output(),
                QMessageBox.RejectRole,
            )
            box.setDefaultButton(use_hips_btn)
            box.exec_() if hasattr(box, "exec_") else box.exec()
            clicked = box.clickedButton()
            if clicked is use_hips_btn:
                return [hips_candidate]
            if clicked is keep_btn:
                return list(joints)
            return None

        ans = QMessageBox.warning(
            self,
            "SIWeightEditor Improve",
            base_msg,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return list(joints) if ans == QMessageBox.Yes else None

    def start_modeling_selected(self):
        """選択メッシュ・ジョイント（または記憶済みジョイント）に紐づくスキニングメッシュを JSON 記録し、解除・フリーズする。"""
        meshes = self._get_selected_polygon_transforms()
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        seed_nodes = list(meshes) + list(sel_joints)
        used_cached_joints = False

        # 未選択時（またはメッシュ・ジョイント以外を選択中）は一時保存されたジョイントを自動使用する
        if not seed_nodes and self._cached_joints:
            resolved_cached = _resolve_cached_joints(self._cached_joints)
            if resolved_cached:
                confirmed_cached = self._confirm_non_hips_saved_joint(resolved_cached, is_using_cached=True)
                if confirmed_cached is None:
                    self._set_status(
                        lang.Lang(
                            en="Cancelled because saved joint is not '[CharacterName]_Hips'.",
                            ja=u"記憶ジョイントが [キャラ名]_Hips ではないため開始を中止しました。",
                        ).output(),
                        error=True,
                    )
                    return
                if confirmed_cached != resolved_cached:
                    self._cached_joints = _save_last_seed_joints(confirmed_cached)
                    self._update_cached_joint_ui()
                seed_nodes = confirmed_cached
                sel_joints = confirmed_cached
                used_cached_joints = True

        if not seed_nodes:
            self._set_status(
                lang.Lang(
                    en="Please select a skinned polygon mesh or a joint.",
                    ja=u"スキニング済みのポリゴンメッシュまたはジョイントを選択してください。",
                ).output(),
                error=True,
            )
            return

        target_meshes = []
        seen = set()
        for m in meshes:
            if _get_skin_cluster(m) and m not in seen:
                seen.add(m)
                target_meshes.append(m)

        if self.include_shared_meshes_chk.isChecked() or (sel_joints and not target_meshes):
            shared = rig_cleanup_helper.find_meshes_sharing_skeleton(seed_nodes)
            for m in shared:
                if _get_skin_cluster(m) and m not in seen:
                    seen.add(m)
                    target_meshes.append(m)

        if not target_meshes:
            self._set_status(
                lang.Lang(
                    en="No skinned meshes found for the current selection or saved joint.",
                    ja=u"選択対象または記憶ジョイントに紐づくスキニング済みメッシュが見つかりませんでした。",
                ).output(),
                error=True,
            )
            return

        # 2 回目以降に未選択でも開始できるよう、今回使用したジョイントを一時保存する
        joints_to_remember = []
        if sel_joints and not used_cached_joints:
            joints_to_remember = list(sel_joints)
        elif not used_cached_joints:
            for mesh_long in target_meshes:
                sc = _get_skin_cluster(mesh_long)
                if sc:
                    infs = cmds.ls(cmds.skinCluster(sc, q=True, inf=True) or [], type="joint", long=True) or []
                    if infs:
                        joints_to_remember = [infs[0]]
                        break
        if joints_to_remember:
            confirmed_remember = self._confirm_non_hips_saved_joint(joints_to_remember, is_using_cached=False)
            if confirmed_remember is None:
                self._set_status(
                    lang.Lang(
                        en="Cancelled because joint to save is not '[CharacterName]_Hips'.",
                        ja=u"記憶ジョイントが [キャラ名]_Hips ではないため開始を中止しました。",
                    ).output(),
                    error=True,
                )
                return
            self._cached_joints = _save_last_seed_joints(confirmed_remember)
            self._update_cached_joint_ui()

        saved_frame = None
        edit_frame = None
        bind_pose_skipped_reason = None
        drifted_bones = []
        saved_paths = []
        started_names = []

        prev_autokey = self._disable_auto_keyframe_temporarily()
        try:
            if self.restore_frame_chk.isChecked():
                try:
                    saved_frame = float(cmds.currentTime(query=True))
                    edit_frame = float(self.edit_frame_spin.value())
                    self._saved_frame = saved_frame
                    if abs(saved_frame - edit_frame) > 1e-6:
                        cmds.currentTime(edit_frame, edit=True)
                except Exception as exc:
                    print("ModelEdit frame switch warning:", exc)

            cmds.undoInfo(openChunk=True, chunkName="SIWE_StartModelEdit")
            try:
                if self.bind_pose_chk.isChecked():
                    pose_info = self._inspect_skeleton_rotation_state(target_meshes, edit_frame)
                    # 基準フレームに回転キーがある、または既に全ボーン Rotate=(0,0,0) の場合は古い dagPose による回転汚染を防ぐためスキップする
                    if edit_frame is not None and (pose_info["keyed_at_edit_frame"] > 0 or pose_info["all_zero_rot"]):
                        if pose_info["keyed_at_edit_frame"] > 0:
                            bind_pose_skipped_reason = lang.Lang(
                                en="Skipped gotoBindPose (frame {0} has rotation keyframes on {1} joint(s); protected from dagPose drift)",
                                ja=u"gotoBindPose をスキップ（{0} フレームに回転キー {1} 本を検出：古い dagPose による回転混入を防止）",
                            ).output().format(_format_frame_value(edit_frame), pose_info["keyed_at_edit_frame"])
                        else:
                            bind_pose_skipped_reason = lang.Lang(
                                en="Skipped gotoBindPose (all joints already at Rotate=(0,0,0) on frame {0})",
                                ja=u"gotoBindPose をスキップ（{0} フレームの全ボーン回転が既に 0,0,0 の A ポーズのため保護）",
                            ).output().format(_format_frame_value(edit_frame))
                    else:
                        try:
                            cmds.select(target_meshes, replace=True)
                            mel.eval("gotoBindPose;")
                            drifted_bones = self._sanitize_rotations_after_bind_pose(pose_info["pre_rot_map"])
                        except Exception:
                            pass
                cmds.selectMode(object=True)
                for mesh_long in target_meshes:
                    save_path, payload = export_mesh_skin_json(
                        mesh_long,
                        saved_frame=saved_frame,
                        edit_frame=edit_frame,
                    )
                    _detach_and_freeze_for_modeling(mesh_long)
                    saved_paths.append(save_path)
                    started_names.append("{0}({1}vtx)".format(payload["mesh_short"], payload["vertex_count"]))
                cmds.select(target_meshes, replace=True)
            except Exception as exc:
                self._set_status(
                    lang.Lang(en="Error: {0}", ja=u"エラー: {0}").output().format(exc),
                    error=True,
                )
                raise
            finally:
                cmds.undoInfo(closeChunk=True)
        finally:
            self._restore_auto_keyframe_state(prev_autokey)

        self.reload_record_list(select_paths=saved_paths)
        short_msg = lang.Lang(
            en="Ready ({0} mesh(es)): Weights recorded & unbound.",
            ja=u"修正開始（{0} メッシュ）：ウェイト記録・解除完了。",
        ).output().format(len(started_names))
        if used_cached_joints:
            short_msg += lang.Lang(
                en=" | From saved joint",
                ja=u" ｜ 記憶ジョイント使用",
            ).output()
        if saved_frame is not None and edit_frame is not None:
            short_msg += lang.Lang(
                en=" | Frame: {0} -> {1}",
                ja=u" ｜ フレーム: {0} → {1}",
            ).output().format(_format_frame_value(saved_frame), _format_frame_value(edit_frame))
        detail_lines = []
        if used_cached_joints and self._cached_joints:
            detail_lines.append(
                lang.Lang(
                    en="Auto-started from saved joint: {0}",
                    ja=u"記憶ジョイントから自動開始: {0}",
                ).output().format(", ".join(j.split("|")[-1] for j in self._cached_joints[:5]))
            )
        if saved_frame is not None and edit_frame is not None:
            detail_lines.append(
                lang.Lang(
                    en="Frame switched: {0} -> {1} (will restore to {0} on finish)",
                    ja=u"フレーム移動: {0} → {1}（完了後に {0} へ復帰）",
                ).output().format(
                    _format_frame_value(saved_frame), _format_frame_value(edit_frame)
                )
            )
        if bind_pose_skipped_reason:
            detail_lines.append(bind_pose_skipped_reason)
        if drifted_bones:
            detail_lines.append(
                lang.Lang(
                    en="Warning: gotoBindPose changed rotation on {0} joint(s): {1}",
                    ja=u"注意: gotoBindPose により回転が変化したボーン ({0} 本): {1}",
                ).output().format(
                    len(drifted_bones),
                    ", ".join("{0}({1:.2f},{2:.2f},{3:.2f})".format(n, r[0], r[1], r[2]) for n, r in drifted_bones[:8]),
                )
            )
        detail_lines.append(lang.Lang(en="Target meshes:", ja=u"対象メッシュ一覧:").output())
        for item_name in started_names:
            detail_lines.append("  " + item_name)
        detail_msg = "\n".join(detail_lines)
        self._set_status(short_msg, error=False, detail=detail_msg)
        if self.editor is not None and not getattr(self.editor, "closed_flag", False):
            try:
                self.editor.get_set_skin_weight(cycle=True)
            except Exception:
                pass

    def select_recorded_mesh(self):
        """一覧で選択中の記録に対応するシーン内メッシュを選択する。"""
        recs = self._get_selected_records()
        if not recs:
            return
        found = []
        missing = []
        for rec in recs:
            target = _resolve_target_mesh_for_record(rec)
            if target and cmds.objExists(target):
                found.append(target)
            else:
                missing.append(rec["mesh_short"])
        if found:
            cmds.select(found, replace=True)
            self._set_status(
                lang.Lang(en="Selected {0} mesh(es).", ja=u"{0} 件のメッシュを選択しました。").output().format(len(found)),
                error=False,
            )
        else:
            self._set_status(
                lang.Lang(en="Mesh not found in scene: {0}", ja=u"シーン内にメッシュが見つかりません: {0}").output().format(", ".join(missing)),
                error=True,
            )

    def delete_selected_record(self):
        """一覧で選択中の JSON バックアップファイルを削除する。"""
        recs = self._get_selected_records()
        if not recs:
            return
        deleted = 0
        try:
            for rec in recs:
                if os.path.exists(rec["path"]):
                    os.remove(rec["path"])
                    deleted += 1
            self.reload_record_list()
            self._set_status(
                lang.Lang(en="Deleted {0} backup(s).", ja=u"バックアップを {0} 件削除しました。").output().format(deleted),
                error=False,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Delete error: {0}", ja=u"削除エラー: {0}").output().format(exc),
                error=True,
            )

    def finish_modeling_selected(self, use_viewport_mesh=False):
        """修正後のメッシュをフリーズ・再バインドし、JSON からウェイトを復元・補間適用する。"""
        pairs = []
        missing_meshes = []

        if use_viewport_mesh:
            recs = self._get_selected_records()
            if not recs:
                self._set_status(
                    lang.Lang(
                        en="Select a recorded backup entry from the list.",
                        ja=u"適用する記録データを一覧から選択してください。",
                    ).output(),
                    error=True,
                )
                return
            meshes = self._get_selected_polygon_transforms()
            if not meshes:
                self._set_status(
                    lang.Lang(en="Select a target mesh in the viewport.", ja=u"適用先のメッシュをビューポートで選択してください。").output(),
                    error=True,
                )
                return
            pairs.append((recs[0], meshes[0]))
        else:
            # 修正完了ボタンでは「修正中」レコードを優先して一括復元する（修正中が 0 件のときだけ全件対象）
            self.reload_record_list()
            if not self._records:
                self._set_status(
                    lang.Lang(
                        en="No recorded JSON backups found.",
                        ja=u"復元可能な JSON バックアップが一覧にありません。",
                    ).output(),
                    error=True,
                )
                return
            editing_records = [r for r in self._records if r["status"] == "editing"]
            target_records = editing_records if editing_records else list(self._records)
            seen_targets = set()
            for rec in target_records:
                resolved_mesh = _resolve_target_mesh_for_record(rec)
                if resolved_mesh:
                    if resolved_mesh not in seen_targets:
                        seen_targets.add(resolved_mesh)
                        pairs.append((rec, resolved_mesh))
                else:
                    missing_meshes.append(rec["mesh_short"])
            if not pairs:
                self._set_status(
                    lang.Lang(
                        en="No recorded meshes exist in the current scene ({0} skipped).",
                        ja=u"現在のシーンに該当するメッシュが見つかりませんでした（未検出: {0} 件）。",
                    ).output().format(len(missing_meshes)),
                    error=True,
                    detail=lang.Lang(en="Missing meshes:\n  ", ja=u"未検出メッシュ:\n  ").output() + "\n  ".join(missing_meshes),
                )
                return

        restore_mode = self.restore_mode_combo.currentData() or "auto"
        smooth_iters = int(self.smooth_spin.value())
        clean_bind_pose = self.clean_bind_pose_chk.isChecked()
        use_frame_restore = self.restore_frame_chk.isChecked()
        edit_frame = float(self.edit_frame_spin.value())

        restored_paths = []
        restored_meshes = []
        failed_meshes = []
        summaries = []
        total_missing_bones = 0
        max_moved_joints = 0
        saved_frame_to_restore = None
        restored_frame_val = None

        prev_autokey = self._disable_auto_keyframe_temporarily()
        try:
            # 再バインドは必ず基準（0）フレーム上で実行し、仮ポーズのままバインドされる事故を防ぐ
            if use_frame_restore:
                try:
                    cur_frame = float(cmds.currentTime(query=True))
                    if abs(cur_frame - edit_frame) > 1e-6:
                        cmds.currentTime(edit_frame, edit=True)
                except Exception as exc:
                    print("ModelEdit pre-restore frame switch warning:", exc)

            cmds.undoInfo(openChunk=True, chunkName="SIWE_FinishModelEdit")
            try:
                cmds.selectMode(object=True)
                for rec, target_mesh in pairs:
                    try:
                        with open(rec["path"], "r") as fp:
                            payload = json.load(fp)
                        if saved_frame_to_restore is None and payload.get("saved_frame") is not None:
                            saved_frame_to_restore = float(payload["saved_frame"])
                        result = finish_modeling_and_restore(
                            target_mesh,
                            payload,
                            restore_mode=restore_mode,
                            smooth_iters=smooth_iters,
                            clean_orphaned_bind_pose=clean_bind_pose,
                        )
                        payload["status"] = "restored"
                        payload["mesh_long"] = target_mesh
                        with open(rec["path"], "w") as fp:
                            json.dump(payload, fp)

                        restored_paths.append(rec["path"])
                        restored_meshes.append(target_mesh)
                        total_missing_bones += len(result["missing_infs"])
                        max_moved_joints = max(max_moved_joints, int(result.get("moved_joints", 0)))

                        m_tag = u"Idx" if result["method"] == "index" else u"Surf"
                        summaries.append(
                            "{0} ({1}->{2} / {3})".format(
                                target_mesh.split("|")[-1],
                                result["orig_vtx_count"],
                                result["new_vtx_count"],
                                m_tag,
                            )
                        )
                    except Exception as mesh_exc:
                        # 1 メッシュ失敗しても残りの全メッシュの再バインドを必ず継続する
                        failed_meshes.append((target_mesh.split("|")[-1], str(mesh_exc)))
                        print("ModelEdit restore mesh error:", target_mesh, mesh_exc)
                if restored_meshes:
                    cmds.select(restored_meshes, replace=True)
            finally:
                cmds.undoInfo(closeChunk=True)

            # 全メッシュのウェイト復元完了後、事前に記録した元フレームへ復帰する
            if use_frame_restore:
                if saved_frame_to_restore is None:
                    saved_frame_to_restore = self._saved_frame
                if saved_frame_to_restore is not None:
                    try:
                        cmds.currentTime(saved_frame_to_restore, edit=True)
                        restored_frame_val = saved_frame_to_restore
                    except Exception as exc:
                        print("ModelEdit restore frame warning:", exc)
        finally:
            self._restore_auto_keyframe_state(prev_autokey)

        self.reload_record_list(select_paths=restored_paths)

        short_msg = lang.Lang(
            en="Restored {0} mesh(es)",
            ja=u"復元完了（{0} メッシュ）",
        ).output().format(len(summaries))
        if failed_meshes:
            short_msg += lang.Lang(
                en=" | Failed: {0}",
                ja=u" ｜ 失敗: {0} 件",
            ).output().format(len(failed_meshes))
        if restored_frame_val is not None:
            short_msg += lang.Lang(
                en=" | Frame: {0}",
                ja=u" ｜ フレーム復帰: {0}",
            ).output().format(_format_frame_value(restored_frame_val))
        if max_moved_joints > 0:
            short_msg += lang.Lang(
                en=" | Moved bones: {0}",
                ja=u" ｜ 位置変更ボーン: {0} 本",
            ).output().format(max_moved_joints)
        if missing_meshes:
            short_msg += lang.Lang(
                en=" | Skipped: {0}",
                ja=u" ｜ シーン外スキップ: {0} 件",
            ).output().format(len(missing_meshes))
        if total_missing_bones > 0:
            short_msg += lang.Lang(
                en=" | Missing bones: {0}",
                ja=u" ｜ 未検出ボーン: {0}",
            ).output().format(total_missing_bones)

        detail_lines = []
        if restored_frame_val is not None:
            detail_lines.append(
                lang.Lang(
                    en="Frame restored: {0} -> {1}",
                    ja=u"フレーム復帰: {0} → {1}",
                ).output().format(
                    _format_frame_value(edit_frame), _format_frame_value(restored_frame_val)
                )
            )
        detail_lines.append(
            lang.Lang(
                en="Restored meshes ({0}):",
                ja=u"復元メッシュ一覧 ({0} 件):",
            ).output().format(len(summaries))
        )
        for item in summaries:
            detail_lines.append("  " + item)
        if failed_meshes:
            detail_lines.append(
                lang.Lang(
                    en="Failed meshes ({0}) [kept as Editing]:",
                    ja=u"再バインド失敗メッシュ ({0} 件・修正中のまま保持):",
                ).output().format(len(failed_meshes))
            )
            for name, err_msg in failed_meshes:
                detail_lines.append("  {0}: {1}".format(name, err_msg))
        if missing_meshes:
            detail_lines.append(
                lang.Lang(
                    en="Skipped (not found in scene) ({0}):",
                    ja=u"シーン内に存在しないためスキップ ({0} 件):",
                ).output().format(len(missing_meshes))
            )
            for name in missing_meshes:
                detail_lines.append("  " + name)
        detail_msg = "\n".join(detail_lines)

        has_error = bool(failed_meshes)
        self._set_status(short_msg, error=has_error, detail=detail_msg)
        if self.editor is not None and not getattr(self.editor, "closed_flag", False):
            try:
                self.editor.get_set_skin_weight(cycle=True)
                self.editor.set_message(msg="- " + short_msg + " -", error=has_error)
            except Exception:
                pass

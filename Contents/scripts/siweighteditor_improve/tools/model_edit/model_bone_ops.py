# -*- coding: utf-8 -*-
"""モデル / ボーン修正タブ（ウェイト保持・JSON 退避＆再バインド復元）の モデル修正開始・骨格検査バッチ処理 Mixin。"""

import contextlib
import json
import os

from maya import OpenMayaUI as omui
from maya import cmds
from maya import mel

from ... import lang
from ... import qt
from ...qt import *
from .. import rig_cleanup_helper
from . import backface_window
from . import combine_window
from . import core
from . import progress_dialog
from . import vertex_pos_ref
from .core import (
    LAST_JOINT_CACHE_FILENAME,
    MODEL_EDIT_PREFS_FILENAME,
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
    apply_maya_symmetry_setting,
    archive_json_files_to_old,
    backup_json_files_to_timestamp_dir,
    clear_weights_modified,
    delete_memory_record,
    export_mesh_skin_json,
    export_mesh_skin_memory,
    find_disk_json_for_mesh,
    finish_modeling_and_restore,
    get_memory_records,
    get_reused_json_editing_info,
    has_any_disk_json_backup,
    has_mesh_weights_changed_since_json,
    is_memory_record_path,
    is_weights_modified,
    load_model_edit_prefs,
    load_record_payload,
    mark_reused_json_editing,
    mark_weights_modified,
    normalize_record_key,
    save_model_edit_prefs,
    save_record_payload,
    unmark_reused_json_editing,
)

class ModelBoneOpsMixin(object):
    """モデル修正開始前の骨格状態検査およびバッチ退避処理 Mixin。"""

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
    def _restore_locked_outliners_if_needed():
        """旧処理等で mainListConnection が lockedList* のまま残留したアウトライナーがあれば worldList へ修復する。"""
        try:
            if cmds.about(batch=True):
                return
        except Exception:
            return
        try:
            panels = cmds.getPanel(type="outlinerPanel") or []
        except Exception:
            panels = []
        for panel in panels:
            try:
                ed_name = cmds.outlinerPanel(panel, query=True, outlinerEditor=True)
            except Exception:
                ed_name = None
            if not ed_name:
                continue
            try:
                mlc = cmds.outlinerEditor(ed_name, query=True, mainListConnection=True) or ""
            except Exception:
                mlc = ""
            if str(mlc).startswith("lockedList"):
                try:
                    cmds.outlinerEditor(ed_name, edit=True, unlockMainConnection=True)
                except Exception:
                    pass
                try:
                    cmds.outlinerEditor(ed_name, edit=True, mainListConnection="worldList")
                except Exception:
                    pass

    @contextlib.contextmanager
    def _suspend_maya_ui_during_batch(self):
        """一括処理中に不要な選択監視ジョブとビューポート再描画を一時停止する（アウトライナー接続はロックしない）。"""
        prev_batch = bool(getattr(self, "_batch_running", False))
        self._batch_running = True

        editor = getattr(self, "editor", None)
        editor_job_paused = False
        if (
            editor is not None
            and not getattr(editor, "closed_flag", False)
            and getattr(editor, "scriptjob", False)
            and hasattr(editor, "remove_job")
        ):
            try:
                editor.remove_job()
                editor_job_paused = True
            except Exception:
                editor_job_paused = False

        refresh_suspended_here = False
        is_batch_mode = False
        try:
            is_batch_mode = bool(cmds.about(batch=True))
        except Exception:
            is_batch_mode = False

        if (not is_batch_mode) and (not prev_batch):
            try:
                cmds.refresh(suspend=True)
                refresh_suspended_here = True
            except Exception:
                refresh_suspended_here = False

        try:
            yield
        finally:
            if refresh_suspended_here:
                try:
                    cmds.refresh(suspend=False)
                except Exception:
                    pass
                try:
                    cmds.refresh()
                except Exception:
                    pass
            # 旧バージョン実行などで lockedList* が残留していれば worldList へ自動修復する
            self._restore_locked_outliners_if_needed()
            self._batch_running = prev_batch
            if (
                editor_job_paused
                and editor is not None
                and not getattr(editor, "closed_flag", False)
                and getattr(editor, "scriptjob", False)
                and hasattr(editor, "create_job")
            ):
                try:
                    editor.create_job()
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
        memory_fallback_reason = None
        reused_count = 0
        auto_saved_count = 0
        auto_saved_reasons = []

        self._update_memory_only_checkbox_state()
        use_skip_weight_save = bool(
            hasattr(self, "skip_weight_save_chk")
            and self.skip_weight_save_chk.isChecked()
        )
        use_memory_only = bool(
            (not use_skip_weight_save)
            and hasattr(self, "memory_only_chk")
            and self.memory_only_chk.isEnabled()
            and self.memory_only_chk.isChecked()
        )

        use_save_vtx_pos = bool(
            hasattr(self, "save_vtx_pos_on_start_chk")
            and self.save_vtx_pos_on_start_chk.isChecked()
        )
        vtx_pos_saved_count = 0
        vtx_pos_errors = []

        prev_autokey = self._disable_auto_keyframe_temporarily()
        total_meshes = len(target_meshes)
        prog_title = lang.Lang(
            en="Starting Model Edit...",
            ja=u"修正開始を実行中...",
        ).output()
        with progress_dialog.ModelEditProgressDialog(
            title=prog_title,
            total_items=total_meshes,
            parent=self,
        ) as prog:
            with self._suspend_maya_ui_during_batch():
                try:
                    if self.restore_frame_chk.isChecked():
                        prog.update_progress(
                            0.02,
                            message=lang.Lang(
                                en="Switching to reference frame...",
                                ja=u"基準フレームへ移動中...",
                            ).output(),
                            current_item=0,
                            force=True,
                        )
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
                            prog.update_progress(
                                0.05,
                                message=lang.Lang(
                                    en="Checking bind pose...",
                                    ja=u"バインドポーズを確認・調整中...",
                                ).output(),
                                current_item=0,
                                force=True,
                            )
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

                        # 基準フレーム（0F）切替後に選択に応じて全対象メッシュの頂点座標を JSON 保存する
                        if use_save_vtx_pos:
                            prog.update_progress(
                                0.06,
                                message=lang.Lang(
                                    en="Saving 0F vertex positions to JSON...",
                                    ja=u"0F 基準頂点座標を JSON 保存中...",
                                ).output(),
                                current_item=0,
                                force=True,
                            )
                            ref_frame_val = float(self.edit_frame_spin.value()) if hasattr(self, "edit_frame_spin") else 0.0
                            need_temp_switch = (not self.restore_frame_chk.isChecked())
                            vtx_res = vertex_pos_ref.save_meshes_vertex_positions(
                                target_meshes,
                                ref_frame=ref_frame_val,
                                switch_to_ref_frame=need_temp_switch,
                            )
                            vtx_pos_saved_count = len(vtx_res.get("saved") or [])
                            vtx_pos_errors = list(vtx_res.get("errors") or [])

                        # メモリ保持モード時は Maya 標準ペイント等での外部ウェイト変更や未保存メッシュが無いか実検証する
                        if use_memory_only:
                            prog.update_progress(
                                0.07,
                                message=lang.Lang(
                                    en="Verifying weights against saved JSON...",
                                    ja=u"保存済み JSON とのウェイト差分を確認中...",
                                ).output(),
                                current_item=0,
                                force=True,
                            )
                            if is_weights_modified() or not has_any_disk_json_backup():
                                use_memory_only = False
                                memory_fallback_reason = lang.Lang(
                                    en="Switched to JSON save (weights modified or no JSON backup yet).",
                                    ja=u"安全のため JSON 保存へ自動切替しました（ウェイト変更あり／JSON 未保存）。",
                                ).output()
                            else:
                                for check_mesh in target_meshes:
                                    changed, reason_code = has_mesh_weights_changed_since_json(check_mesh)
                                    if changed:
                                        use_memory_only = False
                                        mark_weights_modified(reason_code)
                                        c_short = check_mesh.split("|")[-1]
                                        if reason_code == "no_json":
                                            memory_fallback_reason = lang.Lang(
                                                en="Switched to JSON save ({0} has no saved JSON backup yet).",
                                                ja=u"安全のため JSON 保存へ自動切替しました（{0} の JSON が未保存）。",
                                            ).output().format(c_short)
                                        else:
                                            memory_fallback_reason = lang.Lang(
                                                en="Switched to JSON save (detected weight change on {0}).",
                                                ja=u"安全のため JSON 保存へ自動切替しました（{0} のウェイト変更を検出）。",
                                            ).output().format(c_short)
                                        break

                        cmds.selectMode(object=True)
                        for idx, mesh_long in enumerate(target_meshes):
                            short_name = mesh_long.split("|")[-1]
                            start_r = 0.08 + 0.86 * (float(idx) / float(max(1, total_meshes)))
                            mid_r = 0.08 + 0.86 * ((float(idx) + 0.55) / float(max(1, total_meshes)))
                            end_r = 0.08 + 0.86 * ((float(idx) + 1.0) / float(max(1, total_meshes)))

                            if use_skip_weight_save:
                                rec_msg = lang.Lang(
                                    en="[{0}/{1}] {2} : Checking saved JSON weights...",
                                    ja=u"[{0}/{1}] {2} : 保存済み JSON とのウェイト一致を確認中...",
                                ).output().format(idx + 1, total_meshes, short_name)
                            elif use_memory_only:
                                rec_msg = lang.Lang(
                                    en="[{0}/{1}] {2} : Caching weights in memory (RAM)...",
                                    ja=u"[{0}/{1}] {2} : ウェイトをメモリ (RAM) へ退避中...",
                                ).output().format(idx + 1, total_meshes, short_name)
                            else:
                                rec_msg = lang.Lang(
                                    en="[{0}/{1}] {2} : Recording weights to JSON...",
                                    ja=u"[{0}/{1}] {2} : ウェイトを JSON へ記録中...",
                                ).output().format(idx + 1, total_meshes, short_name)

                            prog.update_progress(
                                start_r,
                                message=rec_msg,
                                current_item=idx,
                                force=True,
                            )
                            if use_skip_weight_save:
                                existing_json = find_disk_json_for_mesh(mesh_long)
                                if existing_json:
                                    changed, reason_code = has_mesh_weights_changed_since_json(
                                        mesh_long,
                                        json_path=existing_json,
                                    )
                                else:
                                    changed, reason_code = True, "no_json"

                                if not changed:
                                    # 既存 JSON と一致しているためディスク書き込みを行わず再利用マークのみ付与する
                                    mark_reused_json_editing(
                                        existing_json,
                                        mesh_long=mesh_long,
                                        saved_frame=saved_frame,
                                        edit_frame=edit_frame,
                                    )
                                    save_path = existing_json
                                    try:
                                        vtx_cnt = int(cmds.polyEvaluate(mesh_long, vertex=True) or 0)
                                    except Exception:
                                        vtx_cnt = 0
                                    reused_count += 1
                                    entry_label = "{0}({1}vtx) [{2}]".format(
                                        short_name,
                                        vtx_cnt,
                                        lang.Lang(en="Reuse", ja=u"再利用").output(),
                                    )
                                else:
                                    prog.update_progress(
                                        start_r + (mid_r - start_r) * 0.4,
                                        message=lang.Lang(
                                            en="[{0}/{1}] {2} : Auto-saving weights to JSON...",
                                            ja=u"[{0}/{1}] {2} : 差分・未保存を検出したため JSON へ自動保存中...",
                                        ).output().format(idx + 1, total_meshes, short_name),
                                        current_item=idx,
                                        force=True,
                                    )
                                    save_path, payload = export_mesh_skin_json(
                                        mesh_long,
                                        saved_frame=saved_frame,
                                        edit_frame=edit_frame,
                                    )
                                    unmark_reused_json_editing(save_path)
                                    auto_saved_count += 1
                                    if reason_code == "no_json":
                                        r_txt = lang.Lang(en="no JSON yet", ja=u"JSON 未保存").output()
                                    elif reason_code == "vertex_count_changed":
                                        r_txt = lang.Lang(en="vertex count changed", ja=u"頂点数変更").output()
                                    elif reason_code == "influences_changed":
                                        r_txt = lang.Lang(en="influences changed", ja=u"ボーン構成変更").output()
                                    elif reason_code == "weights_changed":
                                        r_txt = lang.Lang(en="weights changed", ja=u"ウェイト値変更").output()
                                    else:
                                        r_txt = lang.Lang(en="diff detected", ja=u"差分検出").output()
                                    auto_saved_reasons.append("{0} ({1})".format(short_name, r_txt))
                                    entry_label = "{0}({1}vtx) [{2}]".format(
                                        payload["mesh_short"],
                                        payload["vertex_count"],
                                        lang.Lang(en="Auto-saved", ja=u"自動保存").output(),
                                    )
                            elif use_memory_only:
                                save_path, payload = export_mesh_skin_memory(
                                    mesh_long,
                                    saved_frame=saved_frame,
                                    edit_frame=edit_frame,
                                )
                                entry_label = "{0}({1}vtx)".format(payload["mesh_short"], payload["vertex_count"])
                            else:
                                save_path, payload = export_mesh_skin_json(
                                    mesh_long,
                                    saved_frame=saved_frame,
                                    edit_frame=edit_frame,
                                )
                                unmark_reused_json_editing(save_path)
                                entry_label = "{0}({1}vtx)".format(payload["mesh_short"], payload["vertex_count"])
                            prog.update_progress(
                                mid_r,
                                message=lang.Lang(
                                    en="[{0}/{1}] {2} : Unbinding & freezing transforms...",
                                    ja=u"[{0}/{1}] {2} : バインド解除・フリーズ中...",
                                ).output().format(idx + 1, total_meshes, short_name),
                                current_item=idx,
                                force=True,
                            )
                            _detach_and_freeze_for_modeling(mesh_long)
                            saved_paths.append(save_path)
                            started_names.append(entry_label)
                            prog.update_progress(
                                end_r,
                                message=lang.Lang(
                                    en="[{0}/{1}] {2} : Done",
                                    ja=u"[{0}/{1}] {2} : 記録・解除完了",
                                ).output().format(idx + 1, total_meshes, short_name),
                                current_item=idx + 1,
                            )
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

            if (not use_memory_only) and saved_paths and ((not use_skip_weight_save) or auto_saved_count > 0):
                # 今回対象メッシュを JSON へ保存完了したためウェイト変更フラグを解除する
                clear_weights_modified()

            prog.update_progress(
                0.96,
                message=lang.Lang(
                    en="Updating list & applying symmetry settings...",
                    ja=u"一覧更新・シンメトリ設定を適用中...",
                ).output(),
                current_item=total_meshes,
                force=True,
            )
            self.reload_record_list(select_paths=saved_paths)
            sym_applied = self._apply_symmetry_setting_for_start()
            prog.finish_and_close(
                lang.Lang(en="Start completed.", ja=u"修正開始が完了しました。").output()
            )
        if use_skip_weight_save:
            if auto_saved_count == 0:
                short_msg = lang.Lang(
                    en="Ready ({0} mesh(es)): Reused existing JSON (No weight save) & unbound.",
                    ja=u"修正開始（{0} メッシュ）：ウェイト保存なし（既存 JSON 再利用）・解除完了。",
                ).output().format(reused_count)
            elif reused_count == 0:
                short_msg = lang.Lang(
                    en="Ready ({0} mesh(es)): Auto-saved JSON (missing/changed weights) & unbound.",
                    ja=u"修正開始（{0} メッシュ）：未保存・変更検出のため自動 JSON 保存・解除完了。",
                ).output().format(auto_saved_count)
            else:
                short_msg = lang.Lang(
                    en="Ready ({0} mesh(es)): Reused {1} / Auto-saved {2} & unbound.",
                    ja=u"修正開始（{0} メッシュ）：再利用 {1} 件 ／ 自動 JSON 保存 {2} 件・解除完了。",
                ).output().format(len(started_names), reused_count, auto_saved_count)
        elif use_memory_only:
            short_msg = lang.Lang(
                en="Ready ({0} mesh(es)): Cached in RAM (No JSON written) & unbound.",
                ja=u"修正開始（{0} メッシュ）：RAM保持（JSON保存なし）・解除完了。",
            ).output().format(len(started_names))
        else:
            short_msg = lang.Lang(
                en="Ready ({0} mesh(es)): Weights recorded & unbound.",
                ja=u"修正開始（{0} メッシュ）：ウェイト記録・解除完了。",
            ).output().format(len(started_names))
        if used_cached_joints:
            short_msg += lang.Lang(
                en=" | From saved joint",
                ja=u" ｜ 記憶ジョイント使用",
            ).output()
        if use_save_vtx_pos:
            short_msg += lang.Lang(
                en=" | 0F Pos Saved: {0}",
                ja=u" ｜ 0F 座標保存: {0} 件",
            ).output().format(vtx_pos_saved_count)
        if saved_frame is not None and edit_frame is not None:
            short_msg += lang.Lang(
                en=" | Frame: {0} -> {1}",
                ja=u" ｜ フレーム: {0} → {1}",
            ).output().format(_format_frame_value(saved_frame), _format_frame_value(edit_frame))
        sym_detail_line = None
        if sym_applied is not None:
            if sym_applied["enabled"]:
                sp_label = (
                    lang.Lang(en="Object", ja=u"オブジェクト").output()
                    if sym_applied["space"] == "object"
                    else lang.Lang(en="World", ja=u"ワールド").output()
                )
                ax_label = sym_applied["axis"].upper()
                short_msg += lang.Lang(
                    en=" | Symmetry: {0} {1}",
                    ja=u" ｜ シンメトリ: {0} {1}",
                ).output().format(sp_label, ax_label)
                sym_detail_line = lang.Lang(
                    en="Symmetry applied: ON ({0} / {1})",
                    ja=u"シンメトリ設定: ON（{0} / {1}）",
                ).output().format(sp_label, ax_label)
            else:
                short_msg += lang.Lang(
                    en=" | Symmetry: OFF",
                    ja=u" ｜ シンメトリ: OFF",
                ).output()
                sym_detail_line = lang.Lang(
                    en="Symmetry applied: OFF",
                    ja=u"シンメトリ設定: OFF",
                ).output()
        detail_lines = []
        if memory_fallback_reason:
            detail_lines.append(memory_fallback_reason)
        if auto_saved_reasons:
            detail_lines.append(
                lang.Lang(
                    en="Auto-saved JSON (safety guard): {0}",
                    ja=u"安全ガードにより自動 JSON 保存したメッシュ: {0}",
                ).output().format(", ".join(auto_saved_reasons))
            )
        if sym_detail_line:
            detail_lines.append(sym_detail_line)
        if used_cached_joints and self._cached_joints:
            detail_lines.append(
                lang.Lang(
                    en="Auto-started from saved joint: {0}",
                    ja=u"記憶ジョイントから自動開始: {0}",
                ).output().format(", ".join(j.split("|")[-1] for j in self._cached_joints[:5]))
            )
        if use_save_vtx_pos:
            short_msg += lang.Lang(
                en=" | 0F Pos Saved: {0}",
                ja=u" ｜ 0F 座標保存: {0} 件",
            ).output().format(vtx_pos_saved_count)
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
        if use_save_vtx_pos:
            ref_f_txt = _format_frame_value(self.edit_frame_spin.value() if hasattr(self, "edit_frame_spin") else 0)
            detail_lines.append(
                lang.Lang(
                    en="0F vertex position JSON saved ({0}F): {1} mesh(es)",
                    ja=u"基準頂点座標 JSON 保存 ({0}F): {1} メッシュ",
                ).output().format(ref_f_txt, vtx_pos_saved_count)
            )
            for err_name, err_msg in vtx_pos_errors:
                detail_lines.append(u"  [座標保存失敗] {0}: {1}".format(err_name, err_msg))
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

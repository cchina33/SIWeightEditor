# -*- coding: utf-8 -*-
"""モデル / ボーン修正タブ（ウェイト保持・JSON 退避＆再バインド復元）の 復元・アーカイブ・バックアップ操作 Mixin。"""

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

class ModelBoneRestoreOpsMixin(object):
    """復元実行・_old 退避・バックアップ作成 Mixin。"""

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

    def archive_selected_records_to_old(self):
        """一覧で選択中のディスク JSON ファイルを _old フォルダへ移動し一覧を更新する。"""
        recs = self._get_selected_records()
        if not recs:
            self._set_status(
                lang.Lang(
                    en="Select one or more JSON backup entries from the list to move to '_old'.",
                    ja=u"_old へ移動するバックアップを一覧から選択してください。",
                ).output(),
                error=True,
            )
            return

        disk_paths = []
        mem_skipped = 0
        for rec in recs:
            rec_path = rec.get("path") or ""
            if is_memory_record_path(rec_path):
                mem_skipped += 1
                continue
            unmark_reused_json_editing(rec_path)
            if os.path.isfile(rec_path):
                disk_paths.append(rec_path)

        if not disk_paths:
            self._set_status(
                lang.Lang(
                    en="No disk JSON files found in selection (RAM-only records cannot be moved to '_old').",
                    ja=u"移動対象のディスク JSON がありません（RAM 保持レコードは _old 移動対象外です）。",
                ).output(),
                error=True,
            )
            return

        try:
            moved = archive_json_files_to_old(disk_paths)
            self.reload_record_list()
            self._update_memory_only_checkbox_state()
            msg = lang.Lang(
                en="Moved {0} JSON file(s) to '_old'.",
                ja=u"選択した JSON {0} 件を _old フォルダへ移動しました。",
            ).output().format(len(moved))
            if mem_skipped > 0:
                msg += lang.Lang(
                    en=" (Skipped {0} RAM record(s))",
                    ja=u"（RAM 保持 {0} 件はスキップ）",
                ).output().format(mem_skipped)
            detail = "\n".join(
                "{0} -> {1}".format(os.path.basename(src), dst) for src, dst in moved
            )
            self._set_status(msg, error=False, detail=detail)
        except Exception as exc:
            self._set_status(
                lang.Lang(
                    en="Move to _old error: {0}",
                    ja=u"_old への移動エラー: {0}",
                ).output().format(exc),
                error=True,
            )

    def backup_all_json_records(self):
        """保存フォルダ内の全ウェイト JSON を _backups/<現在日時> フォルダへコピー保存する。"""
        try:
            res = backup_json_files_to_timestamp_dir()
            copied = res.get("copied") or []
            backup_dir = res.get("backup_dir")
            if not copied or not backup_dir:
                self._set_status(
                    lang.Lang(
                        en="No disk JSON files found to back up.",
                        ja=u"バックアップ対象となる保存済み JSON ファイルがありません。",
                    ).output(),
                    error=True,
                )
                return

            folder_name = os.path.basename(backup_dir)
            msg = lang.Lang(
                en="Backed up {0} JSON file(s) to '_backups/{1}'.",
                ja=u"JSON {0} 件を _backups/{1} へバックアップしました。",
            ).output().format(len(copied), folder_name)
            detail_lines = [
                lang.Lang(en="Backup Folder: {0}", ja=u"バックアップ先: {0}").output().format(backup_dir)
            ]
            for _src, dst in copied:
                detail_lines.append("  " + os.path.basename(dst))
            self._set_status(msg, error=False, detail="\n".join(detail_lines))
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Backup error: {0}", ja=u"バックアップエラー: {0}").output().format(exc),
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
        sync_helper_bones = bool(
            hasattr(self, "sync_helper_bones_chk") and self.sync_helper_bones_chk.isChecked()
        )
        sync_helper_json = bool(
            hasattr(self, "sync_helper_json_chk") and self.sync_helper_json_chk.isChecked()
        )
        add_missing_helpers = bool(
            hasattr(self, "add_missing_helpers_chk") and self.add_missing_helpers_chk.isChecked()
        )

        restored_paths = []
        restored_meshes = []
        failed_meshes = []
        summaries = []
        total_missing_bones = 0
        max_moved_joints = 0
        saved_frame_to_restore = None
        restored_frame_val = None
        hb_sync_res = None
        hb_json_helper_updated = 0
        hb_json_base_updated = 0
        hb_json_warnings = []

        prev_autokey = self._disable_auto_keyframe_temporarily()
        total_pairs = len(pairs)
        stage_labels = {
            "detach_freeze": lang.Lang(
                en="Unbinding & freezing transforms...",
                ja=u"既存バインド解除・フリーズ中...",
            ).output(),
            "rebind": lang.Lang(
                en="Rebinding skinCluster...",
                ja=u"スキンクラスタを再バインド中...",
            ).output(),
            "restore_index": lang.Lang(
                en="Restoring weights by vertex index...",
                ja=u"インデックス対応でウェイトを復元中...",
            ).output(),
            "restore_surface": lang.Lang(
                en="Computing weights by surface interpolation...",
                ja=u"サーフェス補間でウェイトを計算中...",
            ).output(),
            "apply_weights": lang.Lang(
                en="Applying weights to all vertices...",
                ja=u"全頂点へウェイトを一括適用中...",
            ).output(),
            "smooth": lang.Lang(
                en="Smoothing modified vertices...",
                ja=u"追加・移動頂点へスムースを適用中...",
            ).output(),
            "done": lang.Lang(
                en="Saving JSON status...",
                ja=u"JSON 状態を更新中...",
            ).output(),
        }
        prog_title = lang.Lang(
            en="Finishing & Restoring Weights...",
            ja=u"修正完了（再バインド＆復元）を実行中...",
        ).output()
        with progress_dialog.ModelEditProgressDialog(
            title=prog_title,
            total_items=total_pairs,
            parent=self,
        ) as prog:
            with self._suspend_maya_ui_during_batch():
                try:
                    # 再バインドは必ず基準（0）フレーム上で実行し、仮ポーズのままバインドされる事故を防ぐ
                    if use_frame_restore:
                        prog.update_progress(
                            0.02,
                            message=lang.Lang(
                                en="Switching to reference frame before rebind...",
                                ja=u"再バインドのため基準フレームへ移動中...",
                            ).output(),
                            current_item=0,
                            force=True,
                        )
                        try:
                            cur_frame = float(cmds.currentTime(query=True))
                            if abs(cur_frame - edit_frame) > 1e-6:
                                cmds.currentTime(edit_frame, edit=True)
                        except Exception as exc:
                            print("ModelEdit pre-restore frame switch warning:", exc)

                    cmds.undoInfo(openChunk=True, chunkName="SIWE_FinishModelEdit")
                    try:
                        cmds.selectMode(object=True)
                        # 再バインド前に 0F 上で補助ボーンと駆動を最新骨格位置へ同期し、bindPreMatrix のズレを防ぐ
                        if sync_helper_bones:
                            try:
                                from ..helper_bone import elbow_rig as _hb_elbow_rig
                                if _hb_elbow_rig.list_existing_elbow_rigs():
                                    prog.update_progress(
                                        0.03,
                                        message=lang.Lang(
                                            en="Syncing helper bone rigs to updated skeleton...",
                                            ja=u"補助ボーン位置・駆動を最新骨格へ同期中...",
                                        ).output(),
                                        current_item=0,
                                        force=True,
                                    )
                                    hb_sync_res = _hb_elbow_rig.sync_elbow_helpers_after_bone_edit(
                                        restore_original_frame=False
                                    )
                            except Exception as hb_exc:
                                hb_json_warnings.append(u"補助ボーン同期エラー: {0}".format(hb_exc))
                                print("ModelEdit helper bone sync warning:", hb_exc)

                        span_r = 0.90 / float(max(1, total_pairs))
                        for idx, (rec, target_mesh) in enumerate(pairs):
                            short_name = target_mesh.split("|")[-1]
                            base_r = 0.04 + span_r * float(idx)
                            prog.update_progress(
                                base_r,
                                message=lang.Lang(
                                    en="[{0}/{1}] {2} : Loading JSON backup...",
                                    ja=u"[{0}/{1}] {2} : JSON バックアップを読み込み中...",
                                ).output().format(idx + 1, total_pairs, short_name),
                                current_item=idx,
                                force=True,
                            )
                            try:
                                payload = load_record_payload(rec["path"])
                                reused_info = get_reused_json_editing_info(rec["path"])
                                if saved_frame_to_restore is None:
                                    if reused_info is not None and reused_info.get("saved_frame") is not None:
                                        saved_frame_to_restore = float(reused_info["saved_frame"])
                                    elif payload.get("saved_frame") is not None:
                                        saved_frame_to_restore = float(payload["saved_frame"])

                                def _on_mesh_progress(sub_ratio, stage_key, _idx=idx, _base_r=base_r, _short=short_name):
                                    st_txt = stage_labels.get(stage_key, stage_key)
                                    prog.update_progress(
                                        _base_r + span_r * float(sub_ratio),
                                        message="[{0}/{1}] {2} : {3}".format(_idx + 1, total_pairs, _short, st_txt),
                                        current_item=_idx,
                                        force=(stage_key != "restore_surface"),
                                    )

                                result = finish_modeling_and_restore(
                                    target_mesh,
                                    payload,
                                    restore_mode=restore_mode,
                                    smooth_iters=smooth_iters,
                                    clean_orphaned_bind_pose=clean_bind_pose,
                                    auto_add_missing_helpers=add_missing_helpers,
                                    progress_callback=_on_mesh_progress,
                                )
                                if sync_helper_json:
                                    try:
                                        from ..helper_bone import weight_backup as _hb_weight_backup
                                        hb_j_res = _hb_weight_backup.sync_helper_weight_backups_after_model_edit(
                                            target_mesh
                                        )
                                        if hb_j_res.get("helper_updated"):
                                            hb_json_helper_updated += 1
                                        if hb_j_res.get("base_updated"):
                                            hb_json_base_updated += 1
                                    except Exception as hbj_exc:
                                        hb_json_warnings.append(
                                            u"{0} 専用 JSON 更新エラー: {1}".format(short_name, hbj_exc)
                                        )
                                        print("ModelEdit helper JSON sync warning:", target_mesh, hbj_exc)
                                if reused_info is not None:
                                    # 既存 JSON 再利用モードでは状態が既に復元済み＆対象一致ならディスクへ書き戻さない
                                    unmark_reused_json_editing(rec["path"])
                                    if payload.get("status") != "restored" or payload.get("mesh_long") != target_mesh:
                                        payload["status"] = "restored"
                                        payload["mesh_long"] = target_mesh
                                        save_record_payload(rec["path"], payload)
                                else:
                                    payload["status"] = "restored"
                                    payload["mesh_long"] = target_mesh
                                    save_record_payload(rec["path"], payload)

                                restored_paths.append(rec["path"])
                                restored_meshes.append(target_mesh)
                                total_missing_bones += len(result["missing_infs"])
                                max_moved_joints = max(max_moved_joints, int(result.get("moved_joints", 0)))

                                m_tag = u"Idx" if result["method"] == "index" else u"Surf"
                                fb_reason = result.get("auto_fallback_reason")
                                if fb_reason:
                                    m_tag += u"(Auto->Surf)"
                                summaries.append(
                                    "{0} ({1}->{2} / {3})".format(
                                        short_name,
                                        result["orig_vtx_count"],
                                        result["new_vtx_count"],
                                        m_tag,
                                    )
                                )
                                prog.update_progress(
                                    base_r + span_r,
                                    message=lang.Lang(
                                        en="[{0}/{1}] {2} : Restored",
                                        ja=u"[{0}/{1}] {2} : 復元完了",
                                    ).output().format(idx + 1, total_pairs, short_name),
                                    current_item=idx + 1,
                                )
                            except Exception as mesh_exc:
                                # 1 メッシュ失敗しても残りの全メッシュの再バインドを必ず継続する
                                failed_meshes.append((short_name, str(mesh_exc)))
                                print("ModelEdit restore mesh error:", target_mesh, mesh_exc)
                                prog.update_progress(
                                    base_r + span_r,
                                    message=lang.Lang(
                                        en="[{0}/{1}] {2} : Failed (continuing...)",
                                        ja=u"[{0}/{1}] {2} : 失敗（次のメッシュへ続行）",
                                    ).output().format(idx + 1, total_pairs, short_name),
                                    current_item=idx + 1,
                                    force=True,
                                )
                        if restored_meshes:
                            cmds.select(restored_meshes, replace=True)
                    finally:
                        cmds.undoInfo(closeChunk=True)

                    # 全メッシュのウェイト復元完了後、事前に記録した元フレームへ復帰する
                    if use_frame_restore:
                        if saved_frame_to_restore is None:
                            saved_frame_to_restore = self._saved_frame
                        if saved_frame_to_restore is not None:
                            prog.update_progress(
                                0.96,
                                message=lang.Lang(
                                    en="Restoring original timeline frame...",
                                    ja=u"元のフレームへ復帰中...",
                                ).output(),
                                current_item=total_pairs,
                                force=True,
                            )
                            try:
                                cmds.currentTime(saved_frame_to_restore, edit=True)
                                restored_frame_val = saved_frame_to_restore
                            except Exception as exc:
                                print("ModelEdit restore frame warning:", exc)
                finally:
                    self._restore_auto_keyframe_state(prev_autokey)

            prog.update_progress(
                0.98,
                message=lang.Lang(
                    en="Refreshing backup list...",
                    ja=u"バックアップ一覧を更新中...",
                ).output(),
                current_item=total_pairs,
                force=True,
            )
            self.reload_record_list(select_paths=restored_paths)
            if hasattr(self, "refresh_helper_bone_tab"):
                try:
                    self.refresh_helper_bone_tab()
                except Exception:
                    pass
            prog.finish_and_close(
                lang.Lang(en="Restore completed.", ja=u"再バインド・復元が完了しました。").output()
            )

        short_msg = lang.Lang(
            en="Restored {0} mesh(es)",
            ja=u"復元完了（{0} メッシュ）",
        ).output().format(len(summaries))
        if hb_sync_res and hb_sync_res.get("synced_rigs", 0) > 0:
            short_msg += lang.Lang(
                en=" | Helper Sync: {0}",
                ja=u" ｜ 補助同期: {0} 組",
            ).output().format(hb_sync_res["synced_rigs"])
        if hb_json_helper_updated > 0 or hb_json_base_updated > 0:
            short_msg += lang.Lang(
                en=" | Helper JSON: H{0}/B{1}",
                ja=u" ｜ 補助JSON更新: H{0}/B{1}",
            ).output().format(hb_json_helper_updated, hb_json_base_updated)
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
        if hb_sync_res and hb_sync_res.get("synced_rigs", 0) > 0:
            detail_lines.append(
                lang.Lang(
                    en="Helper bone rigs synced: {0} ({1} joint(s))",
                    ja=u"補助ボーン同期: {0} 組（{1} ジョイント）",
                ).output().format(hb_sync_res["synced_rigs"], hb_sync_res.get("updated_joints", 0))
            )
            for hw in (hb_sync_res.get("warnings") or []):
                detail_lines.append("  [補助同期注意] " + str(hw))
        if hb_json_helper_updated > 0 or hb_json_base_updated > 0:
            detail_lines.append(
                lang.Lang(
                    en="Helper weight JSON updated: helper={0}, base={1} (old base archived to _old)",
                    ja=u"補助専用 JSON 更新: 補助込み={0} 件 / 導入前ベース={1} 件（旧ベースは _old へ退避）",
                ).output().format(hb_json_helper_updated, hb_json_base_updated)
            )
        for jw in hb_json_warnings:
            detail_lines.append("  [補助JSON注意] " + str(jw))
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

    def _find_best_weight_record_for_mesh(self, mesh_long):
        """指定メッシュに対応する最新のウェイトバックアップ記録（修正中優先・RAM/ディスク）を返す。"""
        if not mesh_long or not getattr(self, "_records", None):
            return None
        short_name = str(mesh_long).split("|")[-1]
        exact_editing = []
        exact_other = []
        short_editing = []
        short_other = []
        for rec in self._records:
            is_edit = rec.get("status") == "editing"
            if rec.get("mesh_long") == mesh_long:
                (exact_editing if is_edit else exact_other).append(rec)
            elif rec.get("mesh_short") == short_name:
                (short_editing if is_edit else short_other).append(rec)
        for bucket in (exact_editing, exact_other, short_editing, short_other):
            if bucket:
                return bucket[0]
        return None

    def fix_positions_and_apply_saved_weights(self):
        """0F 基準頂点座標の修正と保存済みウェイトバックアップの再バインド復元をまとめて実行する。"""
        self.reload_record_list()
        vp_meshes = self._get_selected_polygon_transforms()
        target_pairs = []
        seen_meshes = set()

        if vp_meshes:
            for m in vp_meshes:
                if m in seen_meshes:
                    continue
                seen_meshes.add(m)
                rec = self._find_best_weight_record_for_mesh(m)
                target_pairs.append((m, rec))
        else:
            sel_recs = self._get_selected_records()
            if not sel_recs:
                sel_recs = [r for r in self._records if r.get("status") == "editing"]
            for rec in sel_recs:
                resolved = _resolve_target_mesh_for_record(rec)
                if resolved and cmds.objExists(resolved) and resolved not in seen_meshes:
                    seen_meshes.add(resolved)
                    target_pairs.append((resolved, rec))

        if not target_pairs:
            self._set_status(
                lang.Lang(
                    en="Select target mesh(es) in viewport or backup entry in the list.",
                    ja=u"ビューポートで対象メッシュを選択するか、一覧からバックアップ記録を選択してください。",
                ).output(),
                error=True,
            )
            return

        ref_frame = float(self.vtx_ref_frame_spin.value()) if hasattr(self, "vtx_ref_frame_spin") else 0.0
        switch_frame = bool(
            self.vtx_ref_switch_frame_chk.isChecked()
            if hasattr(self, "vtx_ref_switch_frame_chk")
            else True
        )
        tol = float(self.vtx_ref_tol_spin.value()) if hasattr(self, "vtx_ref_tol_spin") else 0.001
        restore_mode = (self.restore_mode_combo.currentData() or "auto") if hasattr(self, "restore_mode_combo") else "auto"
        smooth_iters = int(self.smooth_spin.value()) if hasattr(self, "smooth_spin") else 0
        clean_bind_pose = bool(self.clean_bind_pose_chk.isChecked()) if hasattr(self, "clean_bind_pose_chk") else True

        mesh_names_preview = ", ".join(m.split("|")[-1] for m, _r in target_pairs[:5])
        if len(target_pairs) > 5:
            mesh_names_preview += " ..."
        with_weight_cnt = sum(1 for _m, r in target_pairs if r is not None)
        ref_f_txt = _format_frame_value(ref_frame)

        ans = QMessageBox.question(
            self,
            "SIWeightEditor Improve",
            lang.Lang(
                en=(
                    "Repair {0} mesh(es) [{1}] at {2}F?\n"
                    "- Unbinds existing skinCluster if present\n"
                    "- Restores mismatched vertices to saved {2}F JSON coordinates\n"
                    "- Rebinds & restores saved weights ({3} mesh(es) have weight backup)"
                ),
                ja=(
                    u"対象メッシュ {0} 件 [{1}] を {2}F 基準で修復しますか？\n"
                    u"・既存スキンクラスタがあれば安全に解除\n"
                    u"・保存済み {2}F 頂点座標 JSON へズレ頂点を復元\n"
                    u"・保存済みウェイトから再バインド＆復元（ウェイト記録あり: {3} 件）"
                ),
            ).output().format(len(target_pairs), mesh_names_preview, ref_f_txt, with_weight_cnt),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if ans != QMessageBox.Yes:
            self._set_status(
                lang.Lang(
                    en="Canceled vertex position repair & weight restore.",
                    ja=u"頂点修正＆保存ウェイト適用をキャンセルしました。",
                ).output(),
                error=False,
            )
            return

        orig_frame = float(cmds.currentTime(query=True))
        switched_frame = False
        fixed_pos_total = 0
        restored_weight_count = 0
        restored_paths = []
        detail_lines = []
        errors = []
        prev_autokey = self._disable_auto_keyframe_temporarily()
        total_items = len(target_pairs)

        with progress_dialog.ModelEditProgressDialog(
            title=lang.Lang(
                en="Fixing 0F Positions & Restoring Weights...",
                ja=u"0F 頂点修正＆保存ウェイト適用を実行中...",
            ).output(),
            total_items=total_items,
            parent=self,
        ) as prog:
            with self._suspend_maya_ui_during_batch():
                try:
                    if switch_frame and abs(orig_frame - ref_frame) > 1e-6:
                        with qt.suspend_undo():
                            cmds.currentTime(ref_frame, edit=True)
                        switched_frame = True

                    cmds.undoInfo(openChunk=True, chunkName="SIWE_FixPosAndApplyWeights")
                    try:
                        cmds.selectMode(object=True)
                        span_r = 0.92 / float(max(1, total_items))
                        for idx, (mesh_long, rec) in enumerate(target_pairs):
                            short_name = mesh_long.split("|")[-1]
                            base_r = 0.04 + span_r * float(idx)
                            prog.update_progress(
                                base_r,
                                message=u"[{0}/{1}] {2} : 0F 頂点座標を修復中...".format(idx + 1, total_items, short_name),
                                current_item=idx,
                                force=True,
                            )
                            try:
                                # 既存スキンクラスタが付いている場合は先に解除して 0F 座標を安全に修復する
                                _detach_and_freeze_for_modeling(mesh_long)

                                vtx_res = vertex_pos_ref.restore_meshes_vertex_positions(
                                    [mesh_long],
                                    tolerance=tol,
                                    ref_frame=ref_frame,
                                    switch_to_ref_frame=False,
                                    allow_skinned=False,
                                )
                                moved_cnt = int(vtx_res.get("total_moved_vertices", 0))
                                fixed_pos_total += moved_cnt
                                vtx_skipped = vtx_res.get("skipped") or []
                                vtx_note = (
                                    u"座標修正: {0} 頂点".format(moved_cnt)
                                    if not vtx_skipped
                                    else u"座標スキップ ({0})".format(vtx_skipped[0][1])
                                )

                                if rec is not None:
                                    prog.update_progress(
                                        base_r + span_r * 0.45,
                                        message=u"[{0}/{1}] {2} : 保存ウェイトを適用中...".format(idx + 1, total_items, short_name),
                                        current_item=idx,
                                        force=True,
                                    )
                                    payload = load_record_payload(rec["path"])
                                    w_res = finish_modeling_and_restore(
                                        mesh_long,
                                        payload,
                                        restore_mode=restore_mode,
                                        smooth_iters=smooth_iters,
                                        clean_orphaned_bind_pose=clean_bind_pose,
                                    )
                                    unmark_reused_json_editing(rec["path"])
                                    payload["status"] = "restored"
                                    payload["mesh_long"] = mesh_long
                                    save_record_payload(rec["path"], payload)
                                    restored_paths.append(rec["path"])
                                    restored_weight_count += 1
                                    m_tag = u"Idx" if w_res["method"] == "index" else u"Surf"
                                    detail_lines.append(
                                        u"  [修復済] {0} ｜ {1} ｜ ウェイト復元 ({2})".format(short_name, vtx_note, m_tag)
                                    )
                                else:
                                    detail_lines.append(
                                        u"  [座標のみ] {0} ｜ {1} ｜ ウェイト記録なし".format(short_name, vtx_note)
                                    )
                            except Exception as mesh_exc:
                                errors.append((short_name, str(mesh_exc)))
                                detail_lines.append(u"  [失敗] {0}: {1}".format(short_name, mesh_exc))
                            prog.update_progress(
                                base_r + span_r,
                                message=u"[{0}/{1}] {2} : 完了".format(idx + 1, total_items, short_name),
                                current_item=idx + 1,
                            )
                        target_existing = [m for m, _r in target_pairs if cmds.objExists(m)]
                        if target_existing:
                            cmds.select(target_existing, replace=True)
                    finally:
                        cmds.undoInfo(closeChunk=True)
                finally:
                    if switched_frame:
                        try:
                            with qt.suspend_undo():
                                cmds.currentTime(orig_frame, edit=True)
                        except Exception:
                            pass
                    self._restore_auto_keyframe_state(prev_autokey)

            self.reload_record_list(select_paths=restored_paths)
            prog.finish_and_close(
                lang.Lang(en="Repair & restore completed.", ja=u"頂点修正＆ウェイト適用が完了しました。").output()
            )

        # 修復後に自動で座標再照合して結果表示を更新する
        target_mesh_list = [m for m, _r in target_pairs if cmds.objExists(m)]
        post_mismatch = []
        if target_mesh_list:
            post_verify = vertex_pos_ref.verify_meshes_vertex_positions(
                target_mesh_list,
                tolerance=tol,
                ref_frame=ref_frame,
                switch_to_ref_frame=switch_frame,
            )
            post_mismatch = post_verify.get("all_mismatched_components") or []
        self._last_vtx_ref_mismatch_comps = list(post_mismatch)
        if hasattr(self, "select_vtx_mismatch_but"):
            self.select_vtx_mismatch_but.setEnabled(bool(post_mismatch))

        short_msg = u"0F 修復完了（頂点修正: {0} / ウェイト適用: {1} 件）".format(
            fixed_pos_total, restored_weight_count
        )
        if errors:
            short_msg += u" ｜ 失敗: {0} 件".format(len(errors))
        elif post_mismatch:
            short_msg += u" ｜ 残りズレ: {0} 頂点".format(len(post_mismatch))

        if hasattr(self, "vtx_ref_result_label"):
            self.vtx_ref_result_label.setText(short_msg)
            if errors or post_mismatch:
                qt.change_button_color(self.vtx_ref_result_label, textColor=[255, 195, 120], bgColor=[60, 46, 36])
            else:
                qt.change_button_color(self.vtx_ref_result_label, textColor=[155, 235, 165], bgColor=[38, 52, 42])

        self._set_status(short_msg, error=bool(errors), detail="\n".join(detail_lines))
        if self.editor is not None and not getattr(self.editor, "closed_flag", False):
            try:
                self.editor.get_set_skin_weight(cycle=True)
                self.editor.set_message(msg="- " + short_msg + " -", error=bool(errors))
            except Exception:
                pass

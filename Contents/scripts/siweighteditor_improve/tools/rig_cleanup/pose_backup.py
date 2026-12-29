# -*- coding: utf-8 -*-
"""ジョイントのポーズ JSON 退避・復元およびキーフレーム保全ヘルパー。"""

import datetime as dt
import json
import math
import os
import re

from maya import cmds
from maya import mel
import maya.api.OpenMaya as om2
try:
    import maya.api.OpenMayaAnim as oma2
except Exception:
    oma2 = None

from .joint_common import _dag_depth, _euler_xyz_deg_to_mat4, _get_orthonormal_rotation_matrix, _get_parent_rotation_matrix, _mul_mat4, _set_joint_world_rot_to_orient, compute_local_rotate_euler_from_matrices, freeze_joint_rotations_to_orient, normalize_joint_scales

from ...helpers.joint import ensure_attr_unlocked_for_key as _ensure_attr_unlocked_for_key

POSE_BACKUP_SUBDIR = "_joint_pose_backups"


def get_pose_backup_dir(base_storage_dir):
    """ジョイントポーズ退避用 JSON フォルダパスを返す。"""
    path = os.path.join(base_storage_dir, POSE_BACKUP_SUBDIR)
    if not os.path.exists(path):
        os.makedirs(path)
    return path

def _collect_joint_key_times(joints):
    """対象ジョイント群に打たれているキーフレーム時刻（昇順ユニーク）とキー付き属性を集約する。"""
    all_times = set()
    keyed_channels_by_joint = {}
    channel_times_by_joint = {}
    for jnt in joints:
        if not cmds.objExists(jnt):
            continue
        ch_set = set()
        ch_times_map = {}
        for ch in ("translate", "rotate", "scale"):
            this_ch_times = set()
            for axis in ("X", "Y", "Z"):
                attr = "{0}.{1}{2}".format(jnt, ch, axis)
                t_list = []
                try:
                    t_list = cmds.keyframe(attr, q=True, timeChange=True) or []
                except Exception:
                    t_list = []
                if not t_list:
                    # unitConversion やアニメーションレイヤ・ブレンドノード経由の animCurve も検出する
                    try:
                        hist = cmds.listHistory(attr, pruneDagObjects=True) or []
                        curves = cmds.ls(hist, type="animCurve") or []
                        if curves:
                            t_list = cmds.keyframe(curves, q=True, timeChange=True) or []
                    except Exception:
                        t_list = []
                if t_list:
                    for t in t_list:
                        rt = round(float(t), 6)
                        all_times.add(rt)
                        this_ch_times.add(rt)
            if this_ch_times:
                ch_set.add(ch)
                ch_times_map[ch] = sorted(this_ch_times)
        keyed_channels_by_joint[jnt] = sorted(ch_set)
        channel_times_by_joint[jnt] = ch_times_map
    return sorted(all_times), keyed_channels_by_joint, channel_times_by_joint

def export_joints_pose_json(joints, base_storage_dir, extra_frames=None, rotate_adjust_deg=None):
    """対象ジョイント群の現在姿勢と全キーフレームのワールド姿勢・ローカル値を JSON へ保存する。"""
    ordered = sorted(set(j for j in (joints or []) if cmds.objExists(j)), key=_dag_depth)
    if not ordered:
        raise RuntimeError("No valid joints to export pose.")

    orig_time = float(cmds.currentTime(query=True))
    orig_time_r = round(orig_time, 6)
    key_times, keyed_channels_map, channel_times_map = _collect_joint_key_times(ordered)
    has_keys = bool(key_times)

    has_rot_adj = bool(rotate_adjust_deg) and any(abs(float(v)) > 1e-6 for v in rotate_adjust_deg)
    adj_mat = _euler_xyz_deg_to_mat4(rotate_adjust_deg) if has_rot_adj else None

    sample_times = list(key_times)
    if not sample_times:
        sample_times = [orig_time_r]
    elif orig_time_r not in sample_times:
        sample_times.append(orig_time_r)
    for ef in (extra_frames or []):
        ef_r = round(float(ef), 6)
        if ef_r not in sample_times:
            sample_times.append(ef_r)
    sample_times.sort()

    # 元の入力接続情報も参考メタデータとして記録しておく
    connections_meta = {}
    for jnt in ordered:
        c_list = []
        for pfx in ("translate", "rotate", "scale", "jointOrient", "rotateAxis"):
            for suffix in ("", "X", "Y", "Z"):
                dst = "{0}.{1}{2}".format(jnt, pfx, suffix)
                try:
                    srcs = cmds.listConnections(dst, source=True, destination=False, plugs=True) or []
                    for src in srcs:
                        c_list.append({"src": src, "dst": dst})
                except Exception:
                    pass
        if c_list:
            connections_meta[jnt] = c_list

    joint_meta = []
    for jnt in ordered:
        parents = cmds.listRelatives(jnt, parent=True, fullPath=True) or []
        joint_meta.append({
            "full_path": jnt,
            "short_name": jnt.split("|")[-1],
            "parent_full": parents[0] if parents else "",
            "rotateOrder": int(cmds.getAttr(jnt + ".rotateOrder")),
            "keyed_channels": keyed_channels_map.get(jnt, []),
            "channel_key_times": channel_times_map.get(jnt, {}),
        })

    def _capture_current_frame(apply_adj=False):
        j_poses = {}
        for jnt in ordered:
            if not cmds.objExists(jnt):
                continue
            ws_pos = cmds.xform(jnt, q=True, ws=True, t=True)
            ws_rot_mat = _get_orthonormal_rotation_matrix(jnt)
            ws_rot_vals = [float(ws_rot_mat[i]) for i in range(16)]
            if apply_adj and adj_mat is not None:
                ws_rot_vals = _mul_mat4(adj_mat, ws_rot_vals)
            tr = cmds.getAttr(jnt + ".translate")[0]
            rt = cmds.getAttr(jnt + ".rotate")[0]
            sc = cmds.getAttr(jnt + ".scale")[0]
            j_poses[jnt] = {
                "ws_pos": [float(ws_pos[0]), float(ws_pos[1]), float(ws_pos[2])],
                "ws_rot_mat": ws_rot_vals,
                "translate": [float(tr[0]), float(tr[1]), float(tr[2])],
                "rotate": [float(rt[0]), float(rt[1]), float(rt[2])],
                "scale": [float(sc[0]), float(sc[1]), float(sc[2])],
            }
        return j_poses

    # ビューポートで手動調整した直後の未キー姿勢がフレーム移動で消えないよう、現在フレームを最優先で取得する
    captured_by_time = {}
    if orig_time_r in sample_times:
        captured_by_time[orig_time_r] = _capture_current_frame(apply_adj=has_rot_adj)

    try:
        for t in sample_times:
            if t in captured_by_time:
                continue
            if abs(float(cmds.currentTime(query=True)) - t) > 1e-6:
                cmds.currentTime(t, edit=True)
            captured_by_time[t] = _capture_current_frame(apply_adj=False)
    finally:
        if abs(float(cmds.currentTime(query=True)) - orig_time) > 1e-6:
            cmds.currentTime(orig_time, edit=True)

    frames_data = []
    for t in sample_times:
        frames_data.append({
            "time": float(t),
            "is_key_frame": (t in key_times) or (has_rot_adj and t == orig_time_r),
            "joints": captured_by_time.get(t, {}),
        })

    backup_dir = get_pose_backup_dir(base_storage_dir)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    head_name = re.sub(r'[\\/:*?"<>|]+', "_", ordered[0].split("|")[-1]).strip("_") or "joints"
    save_path = os.path.join(backup_dir, "joint_pose_{0}_{1}.json".format(head_name, stamp))

    payload = {
        "version": 1,
        "saved_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "orig_time": orig_time,
        "has_keys": has_keys,
        "key_times": key_times,
        "joint_count": len(ordered),
        "joints": joint_meta,
        "incoming_connections": connections_meta,
        "frames": frames_data,
    }
    with open(save_path, "w") as fp:
        json.dump(payload, fp, indent=2)
    return save_path, payload

def break_and_unlock_joint_attrs(joints, channels=("rotate", "scale", "jointOrient", "rotateAxis"), delete_unused_anim_curves=True):
    """対象ジョイントの指定チャンネルのロック解除と外部入力接続の切断を安全に行う。"""
    unlocked_count = 0
    broken_list = []
    candidate_cleanup_nodes = set()

    for jnt in (joints or []):
        if not cmds.objExists(jnt):
            continue
        for ch in channels:
            attr_names = [
                "{0}.{1}".format(jnt, ch),
                "{0}.{1}X".format(jnt, ch),
                "{0}.{1}Y".format(jnt, ch),
                "{0}.{1}Z".format(jnt, ch),
            ]
            for dst_attr in attr_names:
                if not cmds.objExists(dst_attr):
                    continue
                # ロック解除
                try:
                    if cmds.getAttr(dst_attr, lock=True):
                        cmds.setAttr(dst_attr, lock=False)
                        unlocked_count += 1
                except Exception:
                    pass
                # 外部入力接続を切断（複合属性・個別軸の接続ペアを正確に取得して切断する）
                try:
                    conns = cmds.listConnections(
                        dst_attr,
                        source=True,
                        destination=False,
                        connections=True,
                        plugs=True,
                    ) or []
                    for idx in range(0, len(conns), 2):
                        actual_dst = conns[idx]
                        actual_src = conns[idx + 1]
                        try:
                            src_node = actual_src.split(".")[0]
                            if src_node and cmds.objExists(src_node):
                                candidate_cleanup_nodes.add(src_node)
                                # unitConversion 経由の animCurve も孤立掃除候補に追加しておく
                                try:
                                    if cmds.nodeType(src_node) == "unitConversion":
                                        up_nodes = cmds.listConnections(src_node, source=True, destination=False) or []
                                        for up_n in up_nodes:
                                            if cmds.objExists(up_n):
                                                candidate_cleanup_nodes.add(up_n)
                                except Exception:
                                    pass
                            if cmds.isConnected(actual_src, actual_dst):
                                cmds.disconnectAttr(actual_src, actual_dst)
                                broken_list.append("{0} -> {1}".format(actual_src, actual_dst))
                        except Exception:
                            pass
                except Exception:
                    pass

    removed_nodes = 0
    if delete_unused_anim_curves and candidate_cleanup_nodes:
        # unitConversion を先に消してから孤立した animCurve を消せるよう 2 パスで確認する
        for _ in range(2):
            for node in list(candidate_cleanup_nodes):
                if not cmds.objExists(node):
                    continue
                try:
                    ntype = cmds.nodeType(node)
                    is_anim_or_conv = ntype.startswith("animCurve") or ntype == "unitConversion"
                    if not is_anim_or_conv:
                        continue
                    out_conns = cmds.listConnections(node, source=False, destination=True) or []
                    if not out_conns:
                        cmds.delete(node)
                        removed_nodes += 1
                except Exception:
                    pass

    return {
        "unlocked": unlocked_count,
        "broken": broken_list,
        "removed_nodes": removed_nodes,
    }

def force_freeze_joints(
    joints,
    freeze_rotate=True,
    freeze_scale=True,
    freeze_translate=False,
    delete_unused_anim_curves=True,
    also_break_translate_for_pose_restore=False,
    pre_freeze_overrides=None,
    rotate_adjust_deg=None,
):
    """入力接続・ロックを解除した上でジョイントのフリーズ（Scale=1 / Rotate=0 焼込 / 任意 Translate）を実行する。"""
    ordered = sorted(set(j for j in (joints or []) if cmds.objExists(j)), key=_dag_depth)
    if not ordered:
        return {
            "processed": 0,
            "scale_fixed": 0,
            "rot_fixed": 0,
            "trans_fixed": 0,
            "unlocked": 0,
            "broken": [],
            "removed_nodes": 0,
            "skipped": [],
        }

    channels = []
    if freeze_rotate:
        channels.extend(["rotate", "jointOrient", "rotateAxis"])
    if freeze_scale:
        channels.append("scale")
    if freeze_translate or also_break_translate_for_pose_restore:
        channels.append("translate")

    break_report = break_and_unlock_joint_attrs(
        ordered,
        channels=channels,
        delete_unused_anim_curves=delete_unused_anim_curves,
    )

    # 接続切断やタイムライン移動による DG 再評価で失われやすい未キー入力値（ピンク色）をフリーズ直前に復元する
    if pre_freeze_overrides:
        for jnt in ordered:
            ov = pre_freeze_overrides.get(jnt)
            if not ov or not cmds.objExists(jnt):
                continue
            try:
                if freeze_scale and ov.get("scale") is not None:
                    sc = ov["scale"]
                    cmds.setAttr(jnt + ".scale", float(sc[0]), float(sc[1]), float(sc[2]), type="double3")
                if freeze_rotate and ov.get("rotateAxis") is not None:
                    ra = ov["rotateAxis"]
                    cmds.setAttr(jnt + ".rotateAxis", float(ra[0]), float(ra[1]), float(ra[2]), type="double3")
                if freeze_rotate and ov.get("rotate") is not None:
                    rt = ov["rotate"]
                    cmds.setAttr(jnt + ".rotate", float(rt[0]), float(rt[1]), float(rt[2]), type="double3")
            except Exception:
                pass

    has_rot_adj = bool(rotate_adjust_deg) and any(abs(float(v)) > 1e-6 for v in rotate_adjust_deg)
    if has_rot_adj:
        rx, ry, rz = float(rotate_adjust_deg[0]), float(rotate_adjust_deg[1]), float(rotate_adjust_deg[2])
        for jnt in ordered:
            if not cmds.objExists(jnt):
                continue
            try:
                cmds.rotate(rx, ry, rz, jnt, relative=True, objectSpace=True)
            except Exception:
                pass

    scale_fixed = []
    rot_fixed = []
    trans_fixed = []
    skipped = []

    if freeze_scale:
        s_fix, s_skip = normalize_joint_scales(ordered)
        scale_fixed = s_fix
        skipped.extend(s_skip)

    if freeze_rotate:
        r_fix, r_skip = freeze_joint_rotations_to_orient(ordered)
        rot_fixed = r_fix
        skipped.extend(r_skip)

    if freeze_translate:
        for jnt in ordered:
            if not cmds.objExists(jnt):
                continue
            try:
                cmds.makeIdentity(jnt, apply=True, translate=True, rotate=False, scale=False, normal=False)
                trans_fixed.append(jnt)
            except Exception:
                skipped.append(jnt)

    return {
        "processed": len(ordered),
        "scale_fixed": len(scale_fixed),
        "rot_fixed": len(rot_fixed),
        "trans_fixed": len(trans_fixed),
        "unlocked": break_report["unlocked"],
        "broken": break_report["broken"],
        "removed_nodes": break_report["removed_nodes"],
        "skipped": sorted(set(skipped)),
    }

def _time_in_list(target_t, time_list):
    """指定時刻 target_t が時刻リストに含まれているか（許容誤差 1e-4）を判定する。"""
    for kt in (time_list or []):
        if abs(float(kt) - float(target_t)) <= 1e-4:
            return True
    return False

def import_joints_pose_json(
    payload,
    restore_rotate=True,
    restore_translate=True,
    restore_scale=True,
    scale_was_frozen=False,
    apply_euler_filter=True,
    restore_orig_time=True,
):
    """JSON 退避されたワールド姿勢をフリーズ後の新 jointOrient に合わせて逆算し、XYZ=0 を含め全軸へキーフレームを書き戻す。"""
    joint_metas = payload.get("joints") or []
    frames = payload.get("frames") or []
    has_keys = bool(payload.get("has_keys", False))
    orig_time = payload.get("orig_time")

    if not joint_metas or not frames:
        return {"restored_joints": 0, "restored_frames": 0, "missing_joints": [], "restored_keys": 0}

    # シーン上のジョイントを解決し、親→子順（階層深さ順）に並べる
    resolved_list = []
    missing_joints = []
    for meta in joint_metas:
        fp = meta.get("full_path") or ""
        sn = meta.get("short_name") or fp.split("|")[-1]
        live = None
        if fp and cmds.objExists(fp):
            live = fp
        elif sn and cmds.objExists(sn):
            found = cmds.ls(sn, type="joint", long=True) or []
            live = found[0] if found else None
        if live:
            resolved_list.append((fp, live, meta))
        else:
            missing_joints.append(sn or fp)

    resolved_list.sort(key=lambda item: _dag_depth(item[1]))
    if not resolved_list:
        return {"restored_joints": 0, "restored_frames": 0, "missing_joints": missing_joints, "restored_keys": 0}

    cur_time_backup = float(cmds.currentTime(query=True))
    restored_frame_count = 0
    restored_key_count = 0
    keyed_joints = set()

    # キーがある場合はキーフレーム時刻を書き戻す
    target_frames = [f for f in frames if f.get("is_key_frame")] if has_keys else frames
    if not target_frames:
        target_frames = frames

    try:
        for frame_entry in target_frames:
            t = float(frame_entry["time"])
            if has_keys or len(target_frames) > 1:
                if abs(float(cmds.currentTime(query=True)) - t) > 1e-6:
                    cmds.currentTime(t, edit=True)

            j_poses = frame_entry.get("joints") or {}
            for orig_fp, live_jnt, meta in resolved_list:
                pose = j_poses.get(orig_fp)
                if not pose or not cmds.objExists(live_jnt):
                    continue
                keyed_ch = set(meta.get("keyed_channels") or [])
                ch_times_map = meta.get("channel_key_times") or {}

                # Translate の書き戻し（元々キーがあった場合、またはキー無しで位置補正が必要な場合）
                if restore_translate and ((not has_keys) or ("translate" in keyed_ch)):
                    ws_pos = pose.get("ws_pos")
                    if ws_pos:
                        try:
                            _ensure_attr_unlocked_for_key(live_jnt, "translate")
                            cmds.xform(live_jnt, ws=True, t=ws_pos)
                            tr_times = ch_times_map.get("translate")
                            should_key_tr = has_keys and ("translate" in keyed_ch) and (
                                (not tr_times) or _time_in_list(t, tr_times)
                            )
                            if should_key_tr:
                                cur_tr = cmds.getAttr(live_jnt + ".translate")[0]
                                for ax_attr, val in zip(("translateX", "translateY", "translateZ"), cur_tr):
                                    cmds.setKeyframe(
                                        live_jnt,
                                        attribute=ax_attr,
                                        time=float(t),
                                        value=float(val),
                                    )
                                    restored_key_count += 1
                                keyed_joints.add(live_jnt)
                        except Exception as exc:
                            print("SIWE Pose Restore translate warning:", exc)

                # Scale の書き戻し（元々スケールにキーがあった場合、XYZ=1 でも全軸へ書き戻す）
                if restore_scale and ("scale" in keyed_ch):
                    sc_val = [1.0, 1.0, 1.0] if scale_was_frozen else (pose.get("scale") or [1.0, 1.0, 1.0])
                    try:
                        _ensure_attr_unlocked_for_key(live_jnt, "scale")
                        cmds.setAttr(
                            live_jnt + ".scale",
                            float(sc_val[0]),
                            float(sc_val[1]),
                            float(sc_val[2]),
                            type="double3",
                        )
                        sc_times = ch_times_map.get("scale")
                        should_key_sc = has_keys and ((not sc_times) or _time_in_list(t, sc_times))
                        if should_key_sc:
                            for ax_attr, val in zip(("scaleX", "scaleY", "scaleZ"), sc_val):
                                cmds.setKeyframe(
                                    live_jnt,
                                    attribute=ax_attr,
                                    time=float(t),
                                    value=float(val),
                                )
                                restored_key_count += 1
                            keyed_joints.add(live_jnt)
                    except Exception as exc:
                        print("SIWE Pose Restore scale warning:", exc)

                # Rotate の書き戻し（親の最新姿勢と自身の新しい jointOrient から厳密逆算し、XYZ=0 でも全軸へ書き戻す）
                if restore_rotate and ((not has_keys) or ("rotate" in keyed_ch) or (not keyed_ch)):
                    ws_rot_vals = pose.get("ws_rot_mat")
                    if ws_rot_vals and len(ws_rot_vals) == 16:
                        try:
                            _ensure_attr_unlocked_for_key(live_jnt, "rotate")
                            parent_rot = _get_parent_rotation_matrix(live_jnt)
                            parent_vals = [float(parent_rot[i]) for i in range(16)]
                            jo = cmds.getAttr(live_jnt + ".jointOrient")[0]
                            rot_order = int(cmds.getAttr(live_jnt + ".rotateOrder"))
                            new_deg = compute_local_rotate_euler_from_matrices(
                                ws_rot_vals,
                                parent_vals,
                                jo,
                                rotate_order=rot_order,
                            )
                            cmds.setAttr(
                                live_jnt + ".rotate",
                                float(new_deg[0]),
                                float(new_deg[1]),
                                float(new_deg[2]),
                                type="double3",
                            )
                            rot_times = ch_times_map.get("rotate")
                            should_key_rot = has_keys and (
                                ("rotate" in keyed_ch and ((not rot_times) or _time_in_list(t, rot_times)))
                                or (not keyed_ch)
                            )
                            if should_key_rot:
                                for ax_attr, val in zip(("rotateX", "rotateY", "rotateZ"), new_deg):
                                    cmds.setKeyframe(
                                        live_jnt,
                                        attribute=ax_attr,
                                        time=float(t),
                                        value=float(val),
                                    )
                                    restored_key_count += 1
                                keyed_joints.add(live_jnt)
                        except Exception as exc:
                            print("SIWE Pose Restore rotate warning:", exc)

            restored_frame_count += 1

        # キーフレームが複数ある場合はオイラー角フリップ防止フィルタを適用
        if apply_euler_filter and has_keys and restored_frame_count > 1 and keyed_joints:
            for live_jnt in keyed_joints:
                try:
                    curves = cmds.listConnections(live_jnt, type="animCurveTA", source=True, destination=False) or []
                    if curves:
                        cmds.filterCurve(curves)
                except Exception:
                    pass
    finally:
        target_t = float(orig_time) if (restore_orig_time and orig_time is not None) else cur_time_backup
        if abs(float(cmds.currentTime(query=True)) - target_t) > 1e-6:
            try:
                cmds.currentTime(target_t, edit=True)
            except Exception:
                pass

    return {
        "restored_joints": len(resolved_list),
        "restored_frames": restored_frame_count,
        "restored_keys": restored_key_count,
        "missing_joints": missing_joints,
        "has_keys": has_keys,
    }

def freeze_joints_with_pose_backup(
    joints,
    base_storage_dir,
    freeze_rotate=True,
    freeze_scale=True,
    freeze_translate=False,
    backup_and_restore_pose=True,
    freeze_frame=None,
    delete_unused_anim_curves=True,
    rotate_adjust_deg=None,
):
    """回転等調整 → ポーズ（キーフレーム）JSON 書き出し → 接続・ロック解除＆フリーズ → キーフレーム書き戻しを一括実行する。"""
    ordered = sorted(set(j for j in (joints or []) if cmds.objExists(j)), key=_dag_depth)
    if not ordered:
        raise RuntimeError("No valid joints selected.")

    orig_time = float(cmds.currentTime(query=True))
    orig_time_r = round(orig_time, 6)
    has_rot_adj = bool(rotate_adjust_deg) and any(abs(float(v)) > 1e-6 for v in rotate_adjust_deg)

    def _snapshot_live_trs(jnt_list):
        snap = {}
        for jnt in jnt_list:
            if not cmds.objExists(jnt):
                continue
            try:
                snap[jnt] = {
                    "rotate": list(cmds.getAttr(jnt + ".rotate")[0]),
                    "rotateAxis": list(cmds.getAttr(jnt + ".rotateAxis")[0]),
                    "scale": list(cmds.getAttr(jnt + ".scale")[0]),
                }
            except Exception:
                pass
        return snap

    # タイムライン移動や接続切断の前に、チャネルボックス上の未キー編集値（ピンク色）を含むライブ値を退避する
    live_orig_overrides = _snapshot_live_trs(ordered)

    # 処理中のタイムライン移動や setAttr で Maya の AutoKey が誤作動しないよう一時的に無効化する
    orig_autokey = False
    try:
        orig_autokey = bool(cmds.autoKeyframe(q=True, state=True))
        if orig_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        orig_autokey = False

    try:
        pose_json_path = ""
        pose_payload = None
        if backup_and_restore_pose:
            pose_json_path, pose_payload = export_joints_pose_json(
                ordered,
                base_storage_dir,
                rotate_adjust_deg=rotate_adjust_deg if has_rot_adj else None,
            )

        freeze_time_r = orig_time_r
        if freeze_frame is not None:
            target_f = float(freeze_frame)
            freeze_time_r = round(target_f, 6)
            if abs(float(cmds.currentTime(query=True)) - target_f) > 1e-6:
                cmds.currentTime(target_f, edit=True)

        if abs(freeze_time_r - orig_time_r) <= 1e-6:
            freeze_overrides = live_orig_overrides
        else:
            freeze_overrides = _snapshot_live_trs(ordered)

        freeze_res = force_freeze_joints(
            ordered,
            freeze_rotate=freeze_rotate,
            freeze_scale=freeze_scale,
            freeze_translate=freeze_translate,
            delete_unused_anim_curves=delete_unused_anim_curves,
            also_break_translate_for_pose_restore=bool(backup_and_restore_pose),
            pre_freeze_overrides=freeze_overrides,
            rotate_adjust_deg=rotate_adjust_deg if has_rot_adj else None,
        )

        # フリーズ直後の基準フレーム姿勢を JSON データ側とも同期し、基準フレームが確実に Rotate=(0,0,0) で書き戻るようにする
        if backup_and_restore_pose and pose_payload is not None:
            for f_entry in (pose_payload.get("frames") or []):
                if abs(float(f_entry.get("time", -999999.0)) - freeze_time_r) <= 1e-4:
                    j_poses = f_entry.get("joints") or {}
                    for jnt in ordered:
                        if not cmds.objExists(jnt):
                            continue
                        try:
                            ws_pos = cmds.xform(jnt, q=True, ws=True, t=True)
                            ws_rot_mat = _get_orthonormal_rotation_matrix(jnt)
                            entry_p = j_poses.get(jnt) or {}
                            entry_p["ws_pos"] = [float(ws_pos[0]), float(ws_pos[1]), float(ws_pos[2])]
                            entry_p["ws_rot_mat"] = [float(ws_rot_mat[i]) for i in range(16)]
                            j_poses[jnt] = entry_p
                        except Exception:
                            pass
                    f_entry["joints"] = j_poses
            if pose_json_path:
                try:
                    with open(pose_json_path, "w") as fp:
                        json.dump(pose_payload, fp, indent=2)
                except Exception:
                    pass

        restore_res = None
        if backup_and_restore_pose and pose_payload is not None:
            restore_res = import_joints_pose_json(
                pose_payload,
                restore_rotate=freeze_rotate,
                restore_translate=True,
                restore_scale=True,
                scale_was_frozen=bool(freeze_scale),
                apply_euler_filter=True,
                restore_orig_time=True,
            )
        elif freeze_frame is not None and abs(float(cmds.currentTime(query=True)) - orig_time) > 1e-6:
            try:
                cmds.currentTime(orig_time, edit=True)
            except Exception:
                pass
    finally:
        if orig_autokey:
            try:
                cmds.autoKeyframe(state=True)
            except Exception:
                pass

    return {
        "pose_json": pose_json_path,
        "freeze": freeze_res,
        "restore": restore_res,
        "rotate_adjust_applied": has_rot_adj,
    }


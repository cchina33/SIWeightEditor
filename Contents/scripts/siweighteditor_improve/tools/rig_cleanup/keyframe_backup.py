# -*- coding: utf-8 -*-
"""ジョイント回転アニメーションカーブの保全退避・復元および回転フリーズ処理。"""

import datetime as dt
import json
import os

from maya import cmds
import maya.api.OpenMaya as om2
try:
    import maya.api.OpenMayaAnim as oma2
except Exception:
    oma2 = None

from ...helpers.anim_curve import (
    resolve_attr_anim_curve as _resolve_attr_anim_curve,
    snapshot_single_attr_keyframes as _snapshot_single_attr_keyframes,
    snapshot_joints_keyframes_exact,
    apply_attr_keyframe_snapshot as _apply_attr_keyframe_snapshot,
    restore_joints_keyframes_exact,
)
from .joint_common import _dag_depth, _get_orthonormal_rotation_matrix, _set_joint_world_rot_to_orient
from .pose_backup import POSE_BACKUP_SUBDIR, _ensure_attr_unlocked_for_key, break_and_unlock_joint_attrs, get_pose_backup_dir


def freeze_selected_bone_rotation_preserving_keyframes(
    selected_joints,
    base_storage_dir=None,
    base_frame=0.0,
    include_children_in_freeze=False,
):
    """選択ボーンの回転XYZを現在値で jointOrient へフリーズして 0 へ戻し、選択ボーンと子ボーンのキーフレームを復元する。"""
    sel_ordered = sorted(
        set(j for j in (selected_joints or []) if cmds.objExists(j) and cmds.nodeType(j) == "joint"),
        key=_dag_depth,
    )
    if not sel_ordered:
        raise RuntimeError("フリーズ対象のジョイントが選択されていません。")

    # 選択ボーン配下の全子ボーンを収集する
    child_joints = []
    seen_all = set(sel_ordered)
    for jnt in sel_ordered:
        desc = cmds.listRelatives(jnt, allDescendents=True, type="joint", fullPath=True) or []
        for child in desc:
            if child not in seen_all and cmds.objExists(child):
                seen_all.add(child)
                child_joints.append(child)
    child_joints.sort(key=_dag_depth)

    all_key_joints = sorted(seen_all, key=_dag_depth)
    freeze_targets = list(all_key_joints) if include_children_in_freeze else list(sel_ordered)

    orig_frame = float(cmds.currentTime(q=True))
    orig_sel = cmds.ls(sl=True, long=True) or []
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(q=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    backup_path = None
    frozen_joints = []
    skipped_joints = []
    restore_report = {"restored_joints": 0, "restored_keys": 0, "zeroed_base_keys": 0}

    try:
        # 基準フレーム上にいる場合は、未キーの入力値（チャンネルボックス表示値）も含めてそのまま保持する
        if abs(orig_frame - float(base_frame)) > 1e-6:
            cmds.currentTime(float(base_frame), edit=True)

        # 選択ボーンと全子ボーンのキーフレームを退避する
        key_snapshot = snapshot_joints_keyframes_exact(all_key_joints, channels=("translate", "rotate", "scale"))

        # フリーズ対象ボーンの基準フレームにおける現在回転・回転軸を退避する
        live_rot_map = {}
        for jnt in freeze_targets:
            try:
                rot = cmds.getAttr(jnt + ".rotate")[0]
                ra = cmds.getAttr(jnt + ".rotateAxis")[0]
                live_rot_map[jnt] = {
                    "rotate": [float(rot[0]), float(rot[1]), float(rot[2])],
                    "rotateAxis": [float(ra[0]), float(ra[1]), float(ra[2])],
                }
            except Exception:
                pass

        # 安全のため JSON バックアップを保存する
        if base_storage_dir:
            try:
                backup_dir = get_pose_backup_dir(base_storage_dir)
                stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                backup_path = os.path.join(backup_dir, "freeze_rot_keys_{0}.json".format(stamp))
                with open(backup_path, "w") as fp:
                    json.dump(
                        {
                            "version": 1,
                            "saved_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "base_frame": float(base_frame),
                            "selected_joints": list(sel_ordered),
                            "child_joints": list(child_joints),
                            "freeze_targets": list(freeze_targets),
                            "keyframes": key_snapshot,
                        },
                        fp,
                        indent=2,
                    )
            except Exception:
                backup_path = None

        # フリーズ対象の回転系入力接続を安全に解除してから現在回転を焼き込む
        break_report = break_and_unlock_joint_attrs(
            freeze_targets,
            channels=("rotate", "jointOrient", "rotateAxis"),
            delete_unused_anim_curves=True,
        )

        # 接続切断前のライブ回転値を反映し、親→子順で現在姿勢をそのまま jointOrient へ焼き込む
        for jnt in freeze_targets:
            ov = live_rot_map.get(jnt)
            if ov and cmds.objExists(jnt):
                try:
                    cmds.setAttr(jnt + ".rotateAxis", ov["rotateAxis"][0], ov["rotateAxis"][1], ov["rotateAxis"][2], type="double3")
                    cmds.setAttr(jnt + ".rotate", ov["rotate"][0], ov["rotate"][1], ov["rotate"][2], type="double3")
                except Exception:
                    pass

        for jnt in freeze_targets:
            if not cmds.objExists(jnt):
                continue
            world_rot_mat = _get_orthonormal_rotation_matrix(jnt)
            ok = _set_joint_world_rot_to_orient(jnt, world_rot_mat)
            if ok:
                frozen_joints.append(jnt)
            else:
                skipped_joints.append(jnt)

        # 選択ボーンと子ボーンのキーフレームを書き戻す（フリーズ対象回転の基準Fは 0.0、基準F以外は元の値をそのまま復元）
        restore_report = restore_joints_keyframes_exact(
            key_snapshot,
            frozen_joints=frozen_joints,
            base_frame=base_frame,
        )

        # 基準フレームを再評価し、フリーズ対象の基準F回転が確実に (0, 0, 0) になっている状態へ揃える
        cmds.currentTime(float(base_frame), edit=True)
        for jnt in frozen_joints:
            if not cmds.objExists(jnt):
                continue
            if jnt not in key_snapshot or not any(ch in key_snapshot[jnt] for ch in ("rotateX", "rotateY", "rotateZ")):
                try:
                    cmds.setAttr(jnt + ".rotate", 0.0, 0.0, 0.0, type="double3")
                except Exception:
                    pass

        if abs(orig_frame - float(base_frame)) > 1e-6:
            cmds.currentTime(orig_frame, edit=True)
    finally:
        if prev_autokey is True:
            try:
                cmds.autoKeyframe(state=True)
            except Exception:
                pass
        if orig_sel:
            existing_sel = [n for n in orig_sel if cmds.objExists(n)]
            if existing_sel:
                try:
                    cmds.select(existing_sel, replace=True)
                except Exception:
                    pass

    return {
        "selected_joints": sel_ordered,
        "child_joints": child_joints,
        "freeze_targets": freeze_targets,
        "frozen_joints": frozen_joints,
        "skipped_joints": skipped_joints,
        "base_frame": float(base_frame),
        "backup_path": backup_path,
        "broken_connections": len(break_report.get("broken", [])),
        "restored_joints": restore_report["restored_joints"],
        "restored_keys": restore_report["restored_keys"],
        "zeroed_base_keys": restore_report["zeroed_base_keys"],
    }

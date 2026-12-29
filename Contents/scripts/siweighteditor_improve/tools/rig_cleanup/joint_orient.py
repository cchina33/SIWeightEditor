# -*- coding: utf-8 -*-
"""Joint Orient / LRA 調整・ミラー配置・ローカル軸操作ヘルパー。"""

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

from ...helpers.joint import (
    capture_direct_children_world_state as _capture_direct_children_world_state,
    restore_direct_children_world_state as _restore_direct_children_world_state,
)
from .joint_common import EPSILON_ROT, _dag_depth, _get_orthonormal_rotation_matrix, _get_parent_rotation_matrix, _is_attr_editable, _set_joint_world_rot_to_orient, build_opposite_joint_name_candidates, compute_local_rotate_euler_from_matrices, find_opposite_joint_in_list, freeze_joint_rotations_to_orient
from .pose_backup import _ensure_attr_unlocked_for_key, break_and_unlock_joint_attrs, get_pose_backup_dir
from .keyframe_backup import _apply_attr_keyframe_snapshot, snapshot_joints_keyframes_exact


def execute_orient_joints(
    root_joints,
    orient_to_world=False,
    primary_axis="x",
    secondary_axis="y",
    secondary_world_axis="z",
    secondary_world_sign="-",
    orient_children=True,
    reorient_scale=True,
    zero_end_joints=True,
):
    """Orient Joint Options 準拠の設定でジョイントの方向付けを実行する。"""
    if not root_joints:
        return {"processed": 0, "end_zeroed": 0}

    targets = []
    seen = set()
    for jnt in root_joints:
        if cmds.objExists(jnt) and jnt not in seen:
            seen.add(jnt)
            targets.append(jnt)
    targets.sort(key=_dag_depth)

    # 処理対象となる全ジョイント一覧を先に把握しておく
    all_affected = list(targets)
    if orient_children:
        seen_all = set(all_affected)
        for jnt in targets:
            desc = cmds.listRelatives(jnt, allDescendents=True, type="joint", fullPath=True) or []
            for child in desc:
                if child not in seen_all:
                    seen_all.add(child)
                    all_affected.append(child)

    # 事前に Rotate を 0 へ焼き込んでおくと Orient Joint の挙動が安定する
    freeze_joint_rotations_to_orient(all_affected)

    if orient_to_world:
        for jnt in targets:
            cmds.joint(
                jnt,
                edit=True,
                orientJoint="none",
                children=bool(orient_children),
                zeroScaleOrient=bool(reorient_scale),
            )
    else:
        p_ax = primary_axis.lower()
        s_ax = secondary_axis.lower()
        if s_ax == "none" or s_ax == p_ax:
            default_map = {"x": "xyz", "y": "yzx", "z": "zxy"}
            oj_str = default_map.get(p_ax, "xyz")
            for jnt in targets:
                cmds.joint(
                    jnt,
                    edit=True,
                    orientJoint=oj_str,
                    children=bool(orient_children),
                    zeroScaleOrient=bool(reorient_scale),
                )
        else:
            third_ax = [ax for ax in ("x", "y", "z") if ax not in (p_ax, s_ax)][0]
            oj_str = p_ax + s_ax + third_ax
            sao_str = secondary_world_axis.lower() + ("up" if secondary_world_sign == "+" else "down")
            for jnt in targets:
                cmds.joint(
                    jnt,
                    edit=True,
                    orientJoint=oj_str,
                    secondaryAxisOrient=sao_str,
                    children=bool(orient_children),
                    zeroScaleOrient=bool(reorient_scale),
                )

    # 末端ジョイント（子ジョイントを持たない先端）の jointOrient を 0 に揃えて親と向きを一致させる
    end_zeroed = 0
    if zero_end_joints and not orient_to_world:
        for jnt in all_affected:
            if not cmds.objExists(jnt):
                continue
            child_joints = cmds.listRelatives(jnt, children=True, type="joint") or []
            if child_joints:
                continue
            if _is_attr_editable(jnt, "jointOrient"):
                cmds.setAttr(jnt + ".jointOrient", 0.0, 0.0, 0.0, type="double3")
                if _is_attr_editable(jnt, "rotate"):
                    cmds.setAttr(jnt + ".rotate", 0.0, 0.0, 0.0, type="double3")
                if _is_attr_editable(jnt, "rotateAxis"):
                    cmds.setAttr(jnt + ".rotateAxis", 0.0, 0.0, 0.0, type="double3")
                end_zeroed += 1

    return {"processed": len(all_affected), "end_zeroed": end_zeroed}

def capture_joint_local_axis_snapshot(joints):
    """スライダー等でローカル軸をリアルタイム調整するための基準姿勢と子ノード状態を記録する。"""
    ordered = sorted(
        set(j for j in (joints or []) if cmds.objExists(j) and cmds.nodeType(j) == "joint"),
        key=_dag_depth,
    )
    snapshot = []
    for jnt in ordered:
        if not (_is_attr_editable(jnt, "jointOrient") and _is_attr_editable(jnt, "rotate")):
            continue
        try:
            base_world_rot = _get_orthonormal_rotation_matrix(jnt)
            base_orient = [float(v) for v in cmds.getAttr(jnt + ".jointOrient")[0]]
            children_state = _capture_direct_children_world_state(jnt)
            snapshot.append({
                "joint": jnt,
                "base_world_rot": base_world_rot,
                "base_orient": base_orient,
                "children": children_state,
            })
        except Exception:
            continue
    return snapshot

def apply_joint_local_axis_delta(snapshot, rx_deg=0.0, ry_deg=0.0, rz_deg=0.0):
    """基準スナップショットに対してローカル X/Y/Z 軸の相対回転を適用し、子ノードの位置・回転を不動に保つ。"""
    if not snapshot:
        return []
    delta_mat = om2.MEulerRotation(
        math.radians(float(rx_deg)),
        math.radians(float(ry_deg)),
        math.radians(float(rz_deg)),
        om2.MEulerRotation.kXYZ,
    ).asMatrix()

    updated = []
    for entry in snapshot:
        jnt = entry["joint"]
        if not cmds.objExists(jnt):
            continue
        new_world_rot = delta_mat * entry["base_world_rot"]
        if _set_joint_world_rot_to_orient(jnt, new_world_rot):
            _restore_direct_children_world_state(entry["children"])
            updated.append(jnt)
    return updated

def set_joint_orient_keeping_children(joints, orient_xyz):
    """子ノードのワールド位置・回転を維持したまま、選択ジョイントの jointOrient を指定値（度）へ設定する。"""
    ordered = sorted(
        set(j for j in (joints or []) if cmds.objExists(j) and cmds.nodeType(j) == "joint"),
        key=_dag_depth,
    )
    ox, oy, oz = float(orient_xyz[0]), float(orient_xyz[1]), float(orient_xyz[2])
    ox = 0.0 if abs(ox) < 1e-6 else ox
    oy = 0.0 if abs(oy) < 1e-6 else oy
    oz = 0.0 if abs(oz) < 1e-6 else oz

    updated = []
    for jnt in ordered:
        if not _is_attr_editable(jnt, "jointOrient"):
            continue
        saved_children = _capture_direct_children_world_state(jnt)
        try:
            cmds.setAttr(jnt + ".jointOrient", ox, oy, oz, type="double3")
            if _is_attr_editable(jnt, "rotateAxis"):
                cmds.setAttr(jnt + ".rotateAxis", 0.0, 0.0, 0.0, type="double3")
            _restore_direct_children_world_state(saved_children)
            updated.append(jnt)
        except Exception:
            continue
    return updated

def freeze_joint_transformations_keeping_children(
    joints,
    freeze_rotate=True,
    freeze_joint_orient=False,
):
    """子ノードの位置・回転を維持したまま、選択ジョイントの Rotate / Joint orient をフリーズする。"""
    if not freeze_rotate and not freeze_joint_orient:
        return []
    ordered = sorted(
        set(j for j in (joints or []) if cmds.objExists(j) and cmds.nodeType(j) == "joint"),
        key=_dag_depth,
    )
    updated = []
    for jnt in ordered:
        saved_children = _capture_direct_children_world_state(jnt)
        changed = False
        try:
            if freeze_rotate and freeze_joint_orient:
                # Rotate / RotateAxis / JointOrient をすべて (0, 0, 0) へフリーズする
                if _is_attr_editable(jnt, "jointOrient") and _is_attr_editable(jnt, "rotate"):
                    cmds.setAttr(jnt + ".rotate", 0.0, 0.0, 0.0, type="double3")
                    if _is_attr_editable(jnt, "rotateAxis"):
                        cmds.setAttr(jnt + ".rotateAxis", 0.0, 0.0, 0.0, type="double3")
                    cmds.setAttr(jnt + ".jointOrient", 0.0, 0.0, 0.0, type="double3")
                    changed = True
            elif freeze_rotate:
                # 現在の Rotate / RotateAxis を jointOrient へ焼き込み、Rotate・RotateAxis を 0 にする
                if _is_attr_editable(jnt, "jointOrient") and _is_attr_editable(jnt, "rotate"):
                    world_rot = _get_orthonormal_rotation_matrix(jnt)
                    changed = _set_joint_world_rot_to_orient(jnt, world_rot)
            elif freeze_joint_orient:
                # jointOrient のみを (0, 0, 0) へフリーズする（Rotate は維持）
                if _is_attr_editable(jnt, "jointOrient"):
                    cmds.setAttr(jnt + ".jointOrient", 0.0, 0.0, 0.0, type="double3")
                    changed = True

            if changed:
                _restore_direct_children_world_state(saved_children)
                updated.append(jnt)
        except Exception:
            continue
    return updated

def bake_rotate_axis_to_orient_keeping_children(joints):
    """LRA 回転ツールで変更された rotateAxis を、子ノードの位置・回転を維持したまま jointOrient へ焼き込む。"""
    return freeze_joint_transformations_keeping_children(
        joints,
        freeze_rotate=True,
        freeze_joint_orient=False,
    )

def tweak_joint_orient_axis(joints, axis, degrees):
    """子ジョイントのワールド位置・回転を維持したまま、選択ジョイントのローカル軸を指定角度だけ回す。"""
    axis_l = axis.lower()
    rx = float(degrees) if axis_l == "x" else 0.0
    ry = float(degrees) if axis_l == "y" else 0.0
    rz = float(degrees) if axis_l == "z" else 0.0
    snapshot = capture_joint_local_axis_snapshot(joints)
    return apply_joint_local_axis_delta(snapshot, rx_deg=rx, ry_deg=ry, rz_deg=rz)

def _compute_maya_mirrored_joint_world_xform(src_jnt, mirror_plane="YZ", mirror_behavior=True):
    """単体の一時ジョイントへ Maya 標準 mirrorJoint を適用して正確なミラー後ワールド位置・回転行列を算出する。"""
    src_ws_pos = [float(v) for v in cmds.xform(src_jnt, q=True, ws=True, t=True)]
    src_ws_rot = _get_orthonormal_rotation_matrix(src_jnt)
    src_rot_order = int(cmds.getAttr(src_jnt + ".rotateOrder"))

    prev_undo = cmds.undoInfo(q=True, stateWithoutFlush=True)
    prev_sel = cmds.ls(sl=True, long=True) or []
    cmds.undoInfo(stateWithoutFlush=False)
    tmp_src = None
    tmp_mir = None
    try:
        cmds.select(clear=True)
        tmp_src = cmds.joint(
            name="siweTempMirrorSrc",
            p=(src_ws_pos[0], src_ws_pos[1], src_ws_pos[2]),
        )
        cmds.setAttr(tmp_src + ".rotateOrder", src_rot_order)
        _set_joint_world_rot_to_orient(tmp_src, src_ws_rot)

        plane_u = (mirror_plane or "YZ").upper()
        kwargs = {
            "mirrorBehavior": bool(mirror_behavior),
            "searchReplace": ("siweTempMirrorSrc", "siweTempMirrorDst"),
        }
        if plane_u == "XY":
            kwargs["mirrorXY"] = True
        elif plane_u == "XZ":
            kwargs["mirrorXZ"] = True
        else:
            kwargs["mirrorYZ"] = True

        mir_res = cmds.mirrorJoint(tmp_src, **kwargs) or []
        if not mir_res:
            raise RuntimeError("一時ジョイントの mirrorJoint に失敗しました。")
        tmp_mir = mir_res[0]
        dst_ws_pos = [float(v) for v in cmds.xform(tmp_mir, q=True, ws=True, t=True)]
        dst_ws_rot = _get_orthonormal_rotation_matrix(tmp_mir)
        return dst_ws_pos, dst_ws_rot
    finally:
        for node in (tmp_mir, tmp_src):
            if node and cmds.objExists(node):
                try:
                    cmds.delete(node)
                except Exception:
                    pass
        if prev_sel:
            existing = [n for n in prev_sel if cmds.objExists(n)]
            if existing:
                try:
                    cmds.select(existing, replace=True)
                except Exception:
                    pass
        else:
            try:
                cmds.select(clear=True)
            except Exception:
                pass
        cmds.undoInfo(stateWithoutFlush=prev_undo)

def _resolve_mirror_target_name_and_existing(src_jnt, all_joints, search_str="", replace_str=""):
    """選択ジョイントに対する反対側の目標短縮名と既存ジョイントフルパス（存在すれば）を解決する。"""
    src_short = src_jnt.split("|")[-1]
    s_txt = (search_str or "").strip()
    r_txt = (replace_str or "").strip()

    short_to_paths = {}
    for cand in all_joints:
        if cand == src_jnt:
            continue
        sn = cand.split("|")[-1]
        short_to_paths.setdefault(sn, []).append(cand)

    # 手動の検索・置換文字列が指定されている場合はそれを最優先する
    if s_txt:
        target_short = ""
        if s_txt in src_short:
            target_short = src_short.replace(s_txt, r_txt)
        elif r_txt and r_txt in src_short:
            target_short = src_short.replace(r_txt, s_txt)
        if target_short and target_short != src_short:
            matches = short_to_paths.get(target_short)
            existing = matches[0] if matches else None
            return target_short, existing

    # 自動検出（Left <-> Right / L_ <-> R_ / _L <-> _R 等）
    existing_auto = find_opposite_joint_in_list(src_jnt, all_joints)
    if existing_auto:
        return existing_auto.split("|")[-1], existing_auto

    candidates = build_opposite_joint_name_candidates(src_short)
    if candidates:
        return candidates[0], None

    return src_short + "_mirrored", None

def mirror_selected_joints_only(
    joints,
    mirror_plane="YZ",
    mirror_behavior=True,
    search_str="",
    replace_str="",
    update_existing=True,
    mirror_position=True,
    mirror_orientation=True,
    include_children=False,
    base_storage_dir=None,
):
    """選択しているジョイント（またはその子孫ジョイントを含む階層）をミラージョイントまたは既存反対側ボーンへ反映する。"""
    seed_joints = []
    seen_seed = set()
    for j in (joints or []):
        if cmds.objExists(j) and cmds.nodeType(j) == "joint":
            long_j = (cmds.ls(j, long=True) or [j])[0]
            if long_j not in seen_seed:
                seen_seed.add(long_j)
                seed_joints.append(long_j)

    found_set = set(seed_joints)
    if include_children:
        for jnt in seed_joints:
            desc = cmds.listRelatives(jnt, allDescendents=True, type="joint", fullPath=True) or []
            for child in desc:
                if cmds.objExists(child):
                    found_set.add(child)

    ordered = sorted(found_set, key=_dag_depth)
    if not ordered:
        raise RuntimeError("ミラー対象のジョイントが選択されていません。")

    orig_frame = float(cmds.currentTime(q=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(q=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    updated_joints = []
    created_joints = []
    skipped_joints = []
    pairs = []
    total_restored_keys = 0
    restored_key_joint_set = set()
    all_key_snapshots_for_backup = {}
    key_backup_path = None

    # 親子一括ミラー時に親のキー復元が子ボーンの計算を乱さないよう、既存対象のキーを事前に一括退避・解除する
    existing_dst_set = set()
    key_snapshot = {}
    old_local_tr_map = {}
    if update_existing:
        init_all_joints = cmds.ls(type="joint", long=True) or []
        pre_key_targets = []
        seen_kt = set()
        for src_jnt in ordered:
            if not cmds.objExists(src_jnt):
                continue
            _, pre_dst = _resolve_mirror_target_name_and_existing(
                src_jnt,
                init_all_joints,
                search_str=search_str,
                replace_str=replace_str,
            )
            if pre_dst and cmds.objExists(pre_dst):
                existing_dst_set.add(pre_dst)
                if pre_dst not in seen_kt:
                    seen_kt.add(pre_dst)
                    pre_key_targets.append(pre_dst)
                direct_kids = cmds.listRelatives(pre_dst, children=True, type="joint", fullPath=True) or []
                for kid in direct_kids:
                    if cmds.objExists(kid) and kid not in seen_kt:
                        seen_kt.add(kid)
                        pre_key_targets.append(kid)

        if pre_key_targets:
            key_snapshot = snapshot_joints_keyframes_exact(
                pre_key_targets,
                channels=("translate", "rotate", "scale"),
            )
            for k_jnt in key_snapshot:
                if cmds.objExists(k_jnt):
                    try:
                        old_local_tr_map[k_jnt] = [float(v) for v in cmds.getAttr(k_jnt + ".translate")[0]]
                    except Exception:
                        pass
                all_key_snapshots_for_backup[k_jnt] = key_snapshot[k_jnt]

            for k_jnt in key_snapshot:
                if not cmds.objExists(k_jnt):
                    continue
                if k_jnt in existing_dst_set:
                    dst_break_chs = []
                    if mirror_position:
                        dst_break_chs.append("translate")
                    if mirror_orientation:
                        dst_break_chs.extend(["rotate", "jointOrient", "rotateAxis"])
                    if dst_break_chs:
                        break_and_unlock_joint_attrs(
                            [k_jnt],
                            channels=dst_break_chs,
                            delete_unused_anim_curves=True,
                        )
                else:
                    break_and_unlock_joint_attrs(
                        [k_jnt],
                        channels=("translate", "rotate", "jointOrient", "rotateAxis"),
                        delete_unused_anim_curves=True,
                    )

    try:
        for src_jnt in ordered:
            if not cmds.objExists(src_jnt):
                continue
            all_joints = cmds.ls(type="joint", long=True) or []
            target_short, existing_dst = _resolve_mirror_target_name_and_existing(
                src_jnt,
                all_joints,
                search_str=search_str,
                replace_str=replace_str,
            )

            dst_ws_pos, dst_ws_rot = _compute_maya_mirrored_joint_world_xform(
                src_jnt,
                mirror_plane=mirror_plane,
                mirror_behavior=mirror_behavior,
            )

            if existing_dst and update_existing and cmds.objExists(existing_dst):
                # ミラー対象に含まれない直下の子ノードのみワールド位置・回転を維持する
                saved_children = _capture_direct_children_world_state(existing_dst)
                non_target_children = [
                    item for item in saved_children if item["node"] not in existing_dst_set
                ]
                dst_had_rot_keys = existing_dst in key_snapshot and any(
                    ch in key_snapshot[existing_dst] for ch in ("rotateX", "rotateY", "rotateZ")
                )

                changed = False
                try:
                    if mirror_position and _is_attr_editable(existing_dst, "translate"):
                        cmds.xform(existing_dst, ws=True, t=dst_ws_pos)
                        changed = True
                    if mirror_orientation:
                        cur_rot = cmds.getAttr(existing_dst + ".rotate")[0]
                        had_zero_rot = all(abs(v) <= EPSILON_ROT for v in cur_rot)
                        if (had_zero_rot or dst_had_rot_keys) and _is_attr_editable(existing_dst, "jointOrient") and _is_attr_editable(existing_dst, "rotate"):
                            if _set_joint_world_rot_to_orient(existing_dst, dst_ws_rot):
                                changed = True
                        elif _is_attr_editable(existing_dst, "rotate"):
                            parent_rot = _get_parent_rotation_matrix(existing_dst)
                            jo = cmds.getAttr(existing_dst + ".jointOrient")[0]
                            rot_order = int(cmds.getAttr(existing_dst + ".rotateOrder"))
                            new_deg = compute_local_rotate_euler_from_matrices(
                                [float(dst_ws_rot[i]) for i in range(16)],
                                [float(parent_rot[i]) for i in range(16)],
                                jo,
                                rotate_order=rot_order,
                            )
                            cmds.setAttr(existing_dst + ".rotate", new_deg[0], new_deg[1], new_deg[2], type="double3")
                            changed = True
                    if non_target_children:
                        _restore_direct_children_world_state(non_target_children)
                except Exception:
                    changed = False

                if changed:
                    updated_joints.append(existing_dst)
                    pairs.append((src_jnt, existing_dst, "updated"))
                else:
                    skipped_joints.append(src_jnt)
                continue

            # 新規に単体ジョイントを作成する（include_children=True 時は親→子の順で順次ペアレントされる）
            dst_parent = None
            src_parents = cmds.listRelatives(src_jnt, parent=True, fullPath=True) or []
            if src_parents:
                sp = src_parents[0]
                if cmds.nodeType(sp) == "joint":
                    _, opp_parent = _resolve_mirror_target_name_and_existing(
                        sp,
                        all_joints,
                        search_str=search_str,
                        replace_str=replace_str,
                    )
                    dst_parent = opp_parent if (opp_parent and cmds.objExists(opp_parent)) else sp
                else:
                    dst_parent = sp

            if dst_parent and cmds.objExists(dst_parent):
                cmds.select(dst_parent, replace=True)
            else:
                cmds.select(clear=True)

            create_name = target_short.split(":")[-1]
            cmds.joint(name=create_name)
            created_sel = cmds.ls(sl=True, type="joint", long=True) or []
            if not created_sel:
                skipped_joints.append(src_jnt)
                continue
            new_jnt = created_sel[0]

            # 回転順・半径・Segment Scale Compensate・ローカル軸表示を引き継ぐ
            for attr_name in ("rotateOrder", "radius", "segmentScaleCompensate", "displayLocalAxis"):
                try:
                    if cmds.attributeQuery(attr_name, node=src_jnt, exists=True) and cmds.attributeQuery(attr_name, node=new_jnt, exists=True):
                        cmds.setAttr(new_jnt + "." + attr_name, cmds.getAttr(src_jnt + "." + attr_name))
                except Exception:
                    pass

            try:
                cmds.xform(new_jnt, ws=True, t=dst_ws_pos)
                _set_joint_world_rot_to_orient(new_jnt, dst_ws_rot)
            except Exception:
                pass

            created_joints.append(new_jnt)
            pairs.append((src_jnt, new_jnt, "created"))

        # すべてのミラー反映が完了してから、一時保存しておいたキーフレームを一括で再書込する
        if key_snapshot:
            tr_names = ("translateX", "translateY", "translateZ")
            for k_jnt, j_data in key_snapshot.items():
                if not cmds.objExists(k_jnt):
                    continue
                cur_tr = None
                if k_jnt in old_local_tr_map:
                    try:
                        cur_tr = [float(v) for v in cmds.getAttr(k_jnt + ".translate")[0]]
                    except Exception:
                        cur_tr = None
                for ch_name, curve_data in j_data.items():
                    attr = "{0}.{1}".format(k_jnt, ch_name)
                    if not cmds.objExists(attr):
                        continue
                    prefix = ch_name[:-1]
                    _ensure_attr_unlocked_for_key(k_jnt, prefix)
                    val_offset = 0.0
                    if ch_name in tr_names and cur_tr is not None and k_jnt in old_local_tr_map:
                        ax_idx = tr_names.index(ch_name)
                        delta_v = cur_tr[ax_idx] - old_local_tr_map[k_jnt][ax_idx]
                        if abs(delta_v) > 1e-6:
                            val_offset = delta_v
                    try:
                        written = _apply_attr_keyframe_snapshot(
                            attr,
                            curve_data,
                            zero_at_base_frame=False,
                            value_offset=val_offset,
                        )
                        if written > 0:
                            total_restored_keys += written
                            restored_key_joint_set.add(k_jnt)
                    except Exception:
                        pass

        # キーフレーム退避があった場合は念のため JSON バックアップを保存し、現在フレームを再評価する
        if all_key_snapshots_for_backup and base_storage_dir:
            try:
                backup_dir = get_pose_backup_dir(base_storage_dir)
                stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                key_backup_path = os.path.join(backup_dir, "mirror_joint_keys_{0}.json".format(stamp))
                with open(key_backup_path, "w") as fp:
                    json.dump(
                        {
                            "version": 1,
                            "saved_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "source_joints": list(ordered),
                            "keyframes": all_key_snapshots_for_backup,
                        },
                        fp,
                        indent=2,
                    )
            except Exception:
                key_backup_path = None

        if total_restored_keys > 0:
            try:
                cmds.currentTime(orig_frame, edit=True)
            except Exception:
                pass
    finally:
        if prev_autokey is True:
            try:
                cmds.autoKeyframe(state=True)
            except Exception:
                pass

    result_joints = updated_joints + created_joints
    if result_joints:
        existing_res = [j for j in result_joints if cmds.objExists(j)]
        if existing_res:
            try:
                cmds.select(existing_res, replace=True)
            except Exception:
                pass

    return {
        "updated": updated_joints,
        "created": created_joints,
        "skipped": skipped_joints,
        "pairs": pairs,
        "restored_keys": total_restored_keys,
        "restored_key_joints": len(restored_key_joint_set),
        "key_backup_path": key_backup_path,
    }

def toggle_local_axes_visibility(joints):
    """対象ジョイント群のローカル回転軸（displayLocalAxis）表示をトグルして新しい状態を返す。"""
    valid = [j for j in joints if cmds.objExists(j)]
    if not valid:
        return None
    any_visible = False
    for jnt in valid:
        try:
            if cmds.getAttr(jnt + ".displayLocalAxis"):
                any_visible = True
                break
        except Exception:
            pass

    new_state = not any_visible
    for jnt in valid:
        try:
            cmds.setAttr(jnt + ".displayLocalAxis", new_state)
        except Exception:
            pass
    return new_state

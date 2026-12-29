# -*- coding: utf-8 -*-
"""ジョイント検証・正規化・回転フリーズ・行列計算の共通ヘルパー。"""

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

from ...helpers.dag import dag_depth as _dag_depth
from ...helpers.math_matrix import (
    mul_mat4 as _mul_mat4,
    transpose_rot3_mat4 as _transpose_rot3_mat4,
    euler_xyz_deg_to_mat4 as _euler_xyz_deg_to_mat4,
    compute_local_rotate_euler_from_matrices,
)
from ...helpers.naming import (
    build_opposite_joint_name_candidates,
    find_opposite_joint_in_list,
)
from ...helpers.joint import (
    EPSILON_ROT,
    EPSILON_SCALE,
    EPSILON_TRANS,
    get_orthonormal_rotation_matrix as _get_orthonormal_rotation_matrix,
    get_parent_rotation_matrix as _get_parent_rotation_matrix,
    is_attr_editable as _is_attr_editable,
    has_attr_incoming_connection as _has_attr_incoming_connection,
    has_attr_locked as _has_attr_locked,
    set_joint_world_rot_to_orient as _set_joint_world_rot_to_orient,
)


def collect_target_joints(include_children=True):
    """現在選択中のジョイント（必要に応じて子階層含む）を親から子の順で返す。"""
    sel = cmds.ls(sl=True, type="joint", long=True) or []
    if not sel:
        return []

    found = []
    seen = set()
    for jnt in sel:
        if jnt not in seen:
            seen.add(jnt)
            found.append(jnt)
        if include_children:
            desc = cmds.listRelatives(jnt, allDescendents=True, type="joint", fullPath=True) or []
            for child in desc:
                if child not in seen:
                    seen.add(child)
                    found.append(child)

    found.sort(key=_dag_depth)
    return found

def find_skin_clusters_for_joints(joints):
    """指定ジョイント群に接続されているスキンクラスタ名の一覧を返す。"""
    skins = []
    seen = set()
    for jnt in joints:
        if not cmds.objExists(jnt):
            continue
        conns = cmds.listConnections(jnt, type="skinCluster", source=False, destination=True) or []
        for sc in conns:
            if sc not in seen:
                seen.add(sc)
                skins.append(sc)
    return skins

def find_meshes_sharing_skeleton(seed_nodes):
    """選択メッシュまたはジョイントから同一スケルトンを共有する全スキニングメッシュを収集する。"""
    seed_joints = []
    seen_j = set()

    for node in seed_nodes:
        if not cmds.objExists(node):
            continue
        ntype = cmds.nodeType(node)
        if ntype == "joint":
            if node not in seen_j:
                seen_j.add(node)
                seed_joints.append(node)
        else:
            history = cmds.listHistory(node, pruneDagObjects=True) or []
            skins = cmds.ls(history, type="skinCluster") or []
            if not skins:
                history = cmds.listHistory(node) or []
                skins = cmds.ls(history, type="skinCluster") or []
            for sc in skins:
                infs = cmds.skinCluster(sc, q=True, inf=True) or []
                for inf in cmds.ls(infs, long=True) or []:
                    if cmds.nodeType(inf) == "joint" and inf not in seen_j:
                        seen_j.add(inf)
                        seed_joints.append(inf)

    if not seed_joints:
        return []

    # 各シードジョイントから上位階層を辿り（途中にグループがあっても通過）、最上位のルートジョイントを集める
    roots = []
    seen_roots = set()
    for jnt in seed_joints:
        cur = jnt
        top_joint = jnt
        while True:
            parents = cmds.listRelatives(cur, parent=True, fullPath=True) or []
            if not parents:
                break
            cur = parents[0]
            if cmds.nodeType(cur) == "joint":
                top_joint = cur
        if top_joint not in seen_roots:
            seen_roots.add(top_joint)
            roots.append(top_joint)

    all_joints = list(roots)
    seen_all = set(roots)
    for root in roots:
        desc = cmds.listRelatives(root, allDescendents=True, type="joint", fullPath=True) or []
        for child in desc:
            if child not in seen_all:
                seen_all.add(child)
                all_joints.append(child)

    # スケルトン全体に接続されているスキンクラスタから変形対象メッシュを取得する
    skins = find_skin_clusters_for_joints(all_joints)
    meshes = []
    seen_m = set()
    for sc in skins:
        geos = cmds.skinCluster(sc, q=True, geometry=True) or []
        for geo in cmds.ls(geos, long=True) or []:
            if cmds.nodeType(geo) == "mesh":
                parents = cmds.listRelatives(geo, parent=True, fullPath=True) or []
                if parents and parents[0] not in seen_m:
                    seen_m.add(parents[0])
                    meshes.append(parents[0])
            elif cmds.nodeType(geo) == "transform":
                shapes = cmds.listRelatives(geo, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
                if shapes and geo not in seen_m:
                    seen_m.add(geo)
                    meshes.append(geo)
    return meshes

def snapshot_joints_transform(joint_paths):
    """ジョイント一覧のワールド座標・回転・Joint Orient・スケール情報を辞書化して返す。"""
    snapshot = {}
    for jnt in joint_paths:
        if not cmds.objExists(jnt):
            continue
        try:
            ws_pos = cmds.xform(jnt, q=True, ws=True, t=True)
            rot = cmds.getAttr(jnt + ".rotate")[0]
            jo = cmds.getAttr(jnt + ".jointOrient")[0] if cmds.attributeQuery("jointOrient", node=jnt, exists=True) else (0.0, 0.0, 0.0)
            scl = cmds.getAttr(jnt + ".scale")[0]
            snapshot[jnt] = {
                "ws_pos": [float(ws_pos[0]), float(ws_pos[1]), float(ws_pos[2])],
                "rotate": [float(rot[0]), float(rot[1]), float(rot[2])],
                "jointOrient": [float(jo[0]), float(jo[1]), float(jo[2])],
                "scale": [float(scl[0]), float(scl[1]), float(scl[2])],
            }
        except Exception:
            continue
    return snapshot

def count_moved_joints(saved_snapshot):
    """JSON 記録時のジョイント座標と現在座標を比較し、移動・変更された本数を返す。"""
    if not saved_snapshot:
        return 0
    moved = 0
    for jnt_path, data in saved_snapshot.items():
        target = jnt_path if cmds.objExists(jnt_path) else jnt_path.split("|")[-1]
        if not cmds.objExists(target):
            continue
        try:
            old_p = data.get("ws_pos")
            if not old_p:
                continue
            cur_p = cmds.xform(target, q=True, ws=True, t=True)
            dx = cur_p[0] - old_p[0]
            dy = cur_p[1] - old_p[1]
            dz = cur_p[2] - old_p[2]
            if (dx * dx + dy * dy + dz * dz) > 1e-6:
                moved += 1
        except Exception:
            continue
    return moved

def cleanup_orphaned_bind_poses(joint_paths=None):
    """スキンクラスタに接続されていない孤立した bindPose（dagPose）を削除する。"""
    if joint_paths:
        candidates = []
        seen = set()
        for jnt in joint_paths:
            if not cmds.objExists(jnt):
                continue
            dps = cmds.listConnections(jnt, type="dagPose") or []
            for dp in dps:
                if dp not in seen:
                    seen.add(dp)
                    candidates.append(dp)
    else:
        candidates = cmds.ls(type="dagPose") or []

    removed = []
    for dp in candidates:
        if not cmds.objExists(dp):
            continue
        try:
            is_bind = cmds.getAttr(dp + ".bindPose")
        except Exception:
            is_bind = False
        if not is_bind:
            continue
        # 稼働中のスキンクラスタが参照している bindPose は保護する
        connected_skins = cmds.listConnections(dp + ".message", type="skinCluster", source=False, destination=True) or []
        if connected_skins:
            continue
        try:
            cmds.delete(dp)
            removed.append(dp)
        except Exception:
            pass
    return removed

def inspect_joints(joints):
    """ジョイント群の Rotate / Scale / RotateAxis / Translate / 接続・ロック状態を診断して返す。"""
    issues = []
    for jnt in joints:
        if not cmds.objExists(jnt):
            continue
        rot = cmds.getAttr(jnt + ".rotate")[0]
        scl = cmds.getAttr(jnt + ".scale")[0]
        ra = cmds.getAttr(jnt + ".rotateAxis")[0]
        trans = cmds.getAttr(jnt + ".translate")[0]
        parents = cmds.listRelatives(jnt, parent=True, type="joint", fullPath=True) or []

        bad_rot = any(abs(v) > EPSILON_ROT for v in rot)
        bad_scl = any(abs(v - 1.0) > EPSILON_SCALE for v in scl)
        bad_ra = any(abs(v) > EPSILON_ROT for v in ra)
        # 親がジョイントの場合、主軸（X）以外の平行移動ズレも参考情報として検出する
        bad_ty_tz = bool(parents) and (abs(trans[1]) > EPSILON_TRANS or abs(trans[2]) > EPSILON_TRANS)
        has_conn = any(
            _has_attr_incoming_connection(jnt, pfx)
            for pfx in ("translate", "rotate", "scale", "jointOrient", "rotateAxis")
        )
        has_lock = any(
            _has_attr_locked(jnt, pfx)
            for pfx in ("translate", "rotate", "scale", "jointOrient", "rotateAxis")
        )

        if bad_rot or bad_scl or bad_ra or bad_ty_tz or has_conn or has_lock:
            tags = []
            if bad_rot:
                tags.append("Rotate!=0")
            if bad_scl:
                tags.append("Scale!=1")
            if bad_ra:
                tags.append("RotAxis!=0")
            if bad_ty_tz:
                tags.append("Ty/Tz!=0")
            if has_conn:
                tags.append("Connected")
            if has_lock:
                tags.append("Locked")
            issues.append({
                "joint": jnt,
                "short_name": jnt.split("|")[-1],
                "bad_rot": bad_rot,
                "bad_scl": bad_scl,
                "bad_ra": bad_ra,
                "bad_ty_tz": bad_ty_tz,
                "has_conn": has_conn,
                "has_lock": has_lock,
                "rotate": rot,
                "scale": scl,
                "rotateAxis": ra,
                "translate": trans,
                "summary": ", ".join(tags),
            })
    return issues

def normalize_joint_scales(joints):
    """子ノードのワールド位置・回転を維持したまま、対象ジョイントの Scale を (1, 1, 1) へ整理する。"""
    ordered = sorted(set(joints), key=_dag_depth)
    fixed = []
    skipped = []

    for jnt in ordered:
        if not cmds.objExists(jnt):
            continue
        scl = cmds.getAttr(jnt + ".scale")[0]
        if all(abs(v - 1.0) <= EPSILON_SCALE for v in scl):
            continue
        if not _is_attr_editable(jnt, "scale"):
            skipped.append(jnt)
            continue

        direct_children = cmds.listRelatives(jnt, children=True, type="transform", fullPath=True) or []
        saved_children = []
        for child in direct_children:
            ws_pos = cmds.xform(child, q=True, ws=True, t=True)
            ws_rot_mat = _get_orthonormal_rotation_matrix(child)
            is_jnt = cmds.nodeType(child) == "joint"
            had_zero_rot = False
            if is_jnt:
                c_rot = cmds.getAttr(child + ".rotate")[0]
                had_zero_rot = all(abs(v) <= EPSILON_ROT for v in c_rot)
            saved_children.append((child, ws_pos, ws_rot_mat, is_jnt, had_zero_rot))

        cmds.setAttr(jnt + ".scale", 1.0, 1.0, 1.0, type="double3")

        for child, ws_pos, ws_rot_mat, is_jnt, had_zero_rot in saved_children:
            if not cmds.objExists(child):
                continue
            try:
                if _is_attr_editable(child, "translate"):
                    cmds.xform(child, ws=True, t=ws_pos)
                if is_jnt and had_zero_rot:
                    _set_joint_world_rot_to_orient(child, ws_rot_mat)
            except Exception:
                pass
        fixed.append(jnt)

    return fixed, skipped

def freeze_joint_rotations_to_orient(joints):
    """対象ジョイントの Rotate と RotateAxis を jointOrient へ焼き込み、Rotate = (0, 0, 0) に整理する。"""
    ordered = sorted(set(joints), key=_dag_depth)
    fixed = []
    skipped = []

    for jnt in ordered:
        if not cmds.objExists(jnt):
            continue
        rot = cmds.getAttr(jnt + ".rotate")[0]
        ra = cmds.getAttr(jnt + ".rotateAxis")[0]
        if all(abs(v) <= EPSILON_ROT for v in rot) and all(abs(v) <= EPSILON_ROT for v in ra):
            continue

        world_rot_mat = _get_orthonormal_rotation_matrix(jnt)
        direct_children = cmds.listRelatives(jnt, children=True, type="transform", fullPath=True) or []
        saved_children = []
        for child in direct_children:
            ws_pos = cmds.xform(child, q=True, ws=True, t=True)
            ws_rot_mat = _get_orthonormal_rotation_matrix(child)
            is_jnt = cmds.nodeType(child) == "joint"
            had_zero_rot = False
            if is_jnt:
                c_rot = cmds.getAttr(child + ".rotate")[0]
                had_zero_rot = all(abs(v) <= EPSILON_ROT for v in c_rot)
            saved_children.append((child, ws_pos, ws_rot_mat, is_jnt, had_zero_rot))

        ok = _set_joint_world_rot_to_orient(jnt, world_rot_mat)
        if not ok:
            skipped.append(jnt)
            continue

        for child, ws_pos, ws_rot_mat, is_jnt, had_zero_rot in saved_children:
            if not cmds.objExists(child):
                continue
            try:
                if _is_attr_editable(child, "translate"):
                    cmds.xform(child, ws=True, t=ws_pos)
                if is_jnt and had_zero_rot:
                    _set_joint_world_rot_to_orient(child, ws_rot_mat)
            except Exception:
                pass
        fixed.append(jnt)

    return fixed, skipped

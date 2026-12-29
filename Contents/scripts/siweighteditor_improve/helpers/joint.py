# -*- coding: utf-8 -*-
"""ジョイント属性検査・直交回転取得・子ノード退避復元・骨格収集用低レベルヘルパー（Layer 2）。"""

import math
from collections import deque

from maya import cmds
import maya.api.OpenMaya as om2

from .math_matrix import (
    compute_local_rotate_euler_from_matrices,
    orthonormalize_mat4_list,
)
from .dag import dag_depth
from .naming import natural_sort_key, short_node_name


EPSILON_ROT = 1e-4
EPSILON_SCALE = 1e-4
EPSILON_TRANS = 1e-4


def get_orthonormal_rotation_matrix(node):
    """ノードのワールド変換行列からスケール成分を除いた純粋回転 MMatrix を返す。"""
    mat_list = cmds.xform(node, q=True, ws=True, m=True)
    return orthonormalize_mat4_list(mat_list)


def get_parent_rotation_matrix(node):
    """ノードの親トランスフォームの純粋回転 MMatrix を返す（ルート時は単位行列）。"""
    parents = cmds.listRelatives(node, parent=True, fullPath=True) or []
    if not parents:
        return om2.MMatrix()
    return get_orthonormal_rotation_matrix(parents[0])


def is_attr_editable(node, prefix):
    """指定 XYZ アトリビュート群が編集可能かつ外部入力接続を持たないか確認する。"""
    for axis in ("X", "Y", "Z"):
        attr = "{0}.{1}{2}".format(node, prefix, axis)
        try:
            if not cmds.getAttr(attr, settable=True):
                return False
            if cmds.listConnections(attr, source=True, destination=False):
                return False
        except Exception:
            return False
    return True


def has_attr_incoming_connection(node, prefix):
    """指定トランスフォーム属性（複合または X/Y/Z）に外部入力接続があるか判定する。"""
    attrs = (
        "{0}.{1}".format(node, prefix),
        "{0}.{1}X".format(node, prefix),
        "{0}.{1}Y".format(node, prefix),
        "{0}.{1}Z".format(node, prefix),
    )
    for attr in attrs:
        try:
            if cmds.listConnections(attr, source=True, destination=False):
                return True
        except Exception:
            pass
    return False


def has_attr_locked(node, prefix):
    """指定トランスフォーム属性（複合または X/Y/Z）がロックされているか判定する。"""
    attrs = (
        "{0}.{1}".format(node, prefix),
        "{0}.{1}X".format(node, prefix),
        "{0}.{1}Y".format(node, prefix),
        "{0}.{1}Z".format(node, prefix),
    )
    for attr in attrs:
        try:
            if cmds.getAttr(attr, lock=True):
                return True
        except Exception:
            pass
    return False


def ensure_attr_unlocked_for_key(node, prefix):
    """複合属性および X/Y/Z 各軸のロックを解除する（animCurve 接続は維持）。"""
    for suffix in ("", "X", "Y", "Z"):
        attr = "{0}.{1}{2}".format(node, prefix, suffix)
        if not cmds.objExists(attr):
            continue
        try:
            if cmds.getAttr(attr, lock=True):
                cmds.setAttr(attr, lock=False)
        except Exception:
            pass
    return True


def set_joint_world_rot_to_orient(jnt, target_world_rot_mat):
    """ジョイントのワールド回転行列を jointOrient（XYZ）へ焼き込み、rotate と rotateAxis を 0 にする。"""
    if not (is_attr_editable(jnt, "jointOrient") and is_attr_editable(jnt, "rotate")):
        return False

    parent_rot_mat = get_parent_rotation_matrix(jnt)
    local_rot_mat = target_world_rot_mat * parent_rot_mat.inverse()
    euler = om2.MTransformationMatrix(local_rot_mat).rotation(asQuaternion=False)
    deg_x = math.degrees(euler.x)
    deg_y = math.degrees(euler.y)
    deg_z = math.degrees(euler.z)

    deg_x = 0.0 if abs(deg_x) < 1e-6 else deg_x
    deg_y = 0.0 if abs(deg_y) < 1e-6 else deg_y
    deg_z = 0.0 if abs(deg_z) < 1e-6 else deg_z

    cmds.setAttr(jnt + ".rotate", 0.0, 0.0, 0.0, type="double3")
    if is_attr_editable(jnt, "rotateAxis"):
        cmds.setAttr(jnt + ".rotateAxis", 0.0, 0.0, 0.0, type="double3")
    cmds.setAttr(jnt + ".jointOrient", deg_x, deg_y, deg_z, type="double3")
    return True


def capture_direct_children_world_state(jnt):
    """ジョイント直下の子トランスフォーム（子ジョイント含む）のワールド位置・回転状態を記録する。"""
    direct_children = cmds.listRelatives(jnt, children=True, type="transform", fullPath=True) or []
    saved_children = []
    for child in direct_children:
        if not cmds.objExists(child):
            continue
        try:
            ws_pos = [float(v) for v in cmds.xform(child, q=True, ws=True, t=True)]
            ws_rot_mat = get_orthonormal_rotation_matrix(child)
            is_jnt = cmds.nodeType(child) == "joint"
            had_zero_rot = False
            if is_jnt:
                c_rot = cmds.getAttr(child + ".rotate")[0]
                had_zero_rot = all(abs(v) <= EPSILON_ROT for v in c_rot)
            saved_children.append({
                "node": child,
                "ws_pos": ws_pos,
                "ws_rot_mat": ws_rot_mat,
                "is_jnt": is_jnt,
                "had_zero_rot": had_zero_rot,
            })
        except Exception:
            continue
    return saved_children


def restore_direct_children_world_state(saved_children):
    """退避しておいた直下子ノード群のワールド位置・ワールド回転を復元する。"""
    for item in (saved_children or []):
        child = item["node"]
        if not cmds.objExists(child):
            continue
        ws_pos = item["ws_pos"]
        ws_rot_mat = item["ws_rot_mat"]
        is_jnt = item["is_jnt"]
        had_zero_rot = item["had_zero_rot"]
        try:
            if is_attr_editable(child, "translate"):
                cmds.xform(child, ws=True, t=ws_pos)
            if is_jnt:
                if had_zero_rot and is_attr_editable(child, "jointOrient") and is_attr_editable(child, "rotate"):
                    set_joint_world_rot_to_orient(child, ws_rot_mat)
                elif is_attr_editable(child, "rotate"):
                    parent_rot = get_parent_rotation_matrix(child)
                    jo = cmds.getAttr(child + ".jointOrient")[0]
                    rot_order = int(cmds.getAttr(child + ".rotateOrder"))
                    new_deg = compute_local_rotate_euler_from_matrices(
                        [float(ws_rot_mat[i]) for i in range(16)],
                        [float(parent_rot[i]) for i in range(16)],
                        jo,
                        rotate_order=rot_order,
                    )
                    cmds.setAttr(child + ".rotate", new_deg[0], new_deg[1], new_deg[2], type="double3")
            else:
                if is_attr_editable(child, "rotate"):
                    parent_rot = get_parent_rotation_matrix(child)
                    local_mat = ws_rot_mat * parent_rot.inverse()
                    euler = om2.MTransformationMatrix(local_mat).rotation(asQuaternion=False)
                    try:
                        rot_order = int(cmds.getAttr(child + ".rotateOrder"))
                        euler.reorderIt(rot_order)
                    except Exception:
                        pass
                    dx = math.degrees(euler.x)
                    dy = math.degrees(euler.y)
                    dz = math.degrees(euler.z)
                    dx = 0.0 if abs(dx) < 1e-6 else dx
                    dy = 0.0 if abs(dy) < 1e-6 else dy
                    dz = 0.0 if abs(dz) < 1e-6 else dz
                    cmds.setAttr(child + ".rotate", dx, dy, dz, type="double3")
        except Exception:
            pass


def collect_full_skeleton_joints_from_seeds(seed_joints):
    """シードジョイント群が属するスケルトン全体のジョイント一覧を親から子の順で収集する。"""
    roots = []
    seen_roots = set()
    for jnt in (seed_joints or []):
        if not cmds.objExists(jnt):
            continue
        cur = (cmds.ls(jnt, long=True) or [jnt])[0]
        while True:
            parents = cmds.listRelatives(cur, parent=True, type="joint", fullPath=True) or []
            if not parents:
                break
            cur = parents[0]
        if cur not in seen_roots:
            seen_roots.add(cur)
            roots.append(cur)

    all_joints = []
    seen = set()
    for root in roots:
        if root not in seen:
            seen.add(root)
            all_joints.append(root)
        desc = cmds.listRelatives(root, allDescendents=True, type="joint", fullPath=True) or []
        for j in sorted(desc, key=dag_depth):
            if j not in seen:
                seen.add(j)
                all_joints.append(j)
    return all_joints


def _normalize_dag_path(node_path):
    """DAG パスを先頭パイプ付きのフルパス文字列へ正規化する。"""
    if not node_path:
        return ""
    text = str(node_path)
    if text.startswith("|"):
        return text
    try:
        found = cmds.ls(text, long=True) or []
        if found:
            return found[0]
    except Exception:
        pass
    return text


def is_same_joint_lineage(joint_a, joint_b):
    """2 つのジョイントが親子直系（同一・祖先・子孫）の関係にあるか判定する。"""
    if not joint_a or not joint_b:
        return False
    path_a = _normalize_dag_path(joint_a)
    path_b = _normalize_dag_path(joint_b)
    if not path_a or not path_b:
        return False
    if path_a == path_b:
        return True
    return path_b.startswith(path_a + "|") or path_a.startswith(path_b + "|")


def collect_descendant_joints_bfs(seed_joints, allowed_set=None, exclude_set=None, max_count=1):
    """起点ジョイント群から子方向へ幅優先探索し、(子ジョイント, 親ジョイント) の一覧を最大 max_count 件返す。"""
    limit = max(0, int(max_count or 0))
    if limit <= 0 or not seed_joints:
        return []

    exclude = set(exclude_set or ())
    allowed = set(allowed_set) if allowed_set is not None else None

    queue = deque()
    visited = set()
    for seed in seed_joints:
        if not seed:
            continue
        full_seed = _normalize_dag_path(seed)
        if not full_seed or full_seed in visited:
            continue
        if not cmds.objExists(full_seed):
            continue
        visited.add(full_seed)
        queue.append(full_seed)

    results = []
    added = set()
    while queue and len(results) < limit:
        cur = queue.popleft()
        try:
            children = cmds.listRelatives(cur, children=True, type="joint", fullPath=True) or []
        except Exception:
            children = []
        if not children:
            continue
        children = sorted(children, key=lambda p: natural_sort_key(short_node_name(p)))
        for child in children:
            if child in visited:
                continue
            visited.add(child)
            queue.append(child)
            if child in exclude or child in added:
                continue
            if allowed is not None and child not in allowed:
                continue
            added.add(child)
            results.append((child, cur))
            if len(results) >= limit:
                break
    return results

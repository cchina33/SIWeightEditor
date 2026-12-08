# -*- coding: utf-8 -*-
"""offsetParentMatrix + smoothStep + parentMatrix + RBF補正 + 揺れ別レイヤーによるモダンなスカートめり込み回避リグ構築・解除モジュール。"""

import json
import math
import re

from maya import cmds
import maya.api.OpenMaya as om2

from .. import rig_cleanup_helper
from . import core


COLLISION_TAG_ATTR = "siweSkirtCollisionTag"
COLLISION_ROLE_ATTR = "siweSkirtCollisionRole"
COLLISION_ORIG_PARENT_ATTR = "siweSkirtOrigParent"
COLLISION_ORIG_SNAPSHOT_ATTR = "siweSkirtOrigSnapshot"
COLLISION_ORIG_OPM_ATTR = "siweSkirtOrigOPM"
COLLISION_DRIVEN_JOINTS_ATTR = "siweSkirtDrivenJoints"
COLLISION_META_ATTR = "siweSkirtCollisionMeta"
COLLISION_RBF_LIST_ATTR = "siweSkirtRbfPoses"
COLLISION_RBF_ID_ATTR = "siweSkirtRbfPoseId"
COLLISION_CTRL_NAME = "siwe_skirtCollision_ctrl"
SWAY_ANIM_LAYER_NAME = "siwe_skirtSway_animLayer"


def _vec_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vec_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _vec_scale(v, s):
    return (v[0] * s, v[1] * s, v[2] * s)


def _vec_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _vec_cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _vec_len(v):
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _vec_norm(v, fallback=(0.0, 0.0, 1.0)):
    length = _vec_len(v)
    if length <= 1e-9:
        return fallback
    inv = 1.0 / length
    return (v[0] * inv, v[1] * inv, v[2] * inv)


def _world_matrix_om2(node):
    """ノードのワールド 4x4 MMatrix を返す。"""
    sel = om2.MSelectionList()
    sel.add(node)
    return sel.getDagPath(0).inclusiveMatrix()


def _mat_to_list16(mat):
    """OpenMaya MMatrix を長さ 16 の float リストへ変換する。"""
    return [float(mat.getElement(r, c)) for r in range(4) for c in range(4)]


def _translation_matrix_list16(tx, ty, tz):
    """並進 (tx, ty, tz) の 4x4 行列（行優先 16 要素リスト）を返す。"""
    return [
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        float(tx), float(ty), float(tz), 1.0,
    ]


def _get_offset_parent_matrix_om2(node):
    """ノードの現在の offsetParentMatrix を MMatrix として取得する（未存在時は単位行列）。"""
    if not cmds.attributeQuery("offsetParentMatrix", node=node, exists=True):
        return om2.MMatrix()
    try:
        raw = cmds.getAttr(node + ".offsetParentMatrix")
        if raw and len(raw) == 16:
            return om2.MMatrix([float(v) for v in raw])
    except Exception:
        pass
    return om2.MMatrix()


def _transform_vector_by_mat(vec, mat):
    """3D 方向ベクトルを MMatrix（回転・スケール成分）で変換してタプル (x, y, z) で返す。"""
    v = om2.MVector(vec[0], vec[1], vec[2]) * mat
    return (float(v.x), float(v.y), float(v.z))


def _classify_side_from_name(joint_name):
    """ジョイント名から左右（'left' / 'right' / None）を判定する。"""
    short = str(joint_name or "").split("|")[-1].split(":")[-1]
    low = short.lower()

    if re.search(r"(^|[_\.\-\s])left([_\.\-\sA-Z0-9]|$)", short, re.IGNORECASE) or "left" in low:
        if "right" not in low:
            return "left"
    if re.search(r"(^|[_\.\-\s])right([_\.\-\sA-Z0-9]|$)", short, re.IGNORECASE) or "right" in low:
        if "left" not in low:
            return "right"

    if re.search(r"(^|[_\.\-])l([_\.\-]\d*|$)", low):
        if not re.search(r"(^|[_\.\-])r([_\.\-]\d*|$)", low):
            return "left"
    if re.search(r"(^|[_\.\-])r([_\.\-]\d*|$)", low):
        if not re.search(r"(^|[_\.\-])l([_\.\-]\d*|$)", low):
            return "right"
    return None


def _score_upleg_joint_name(joint_path):
    """ジョイント名と階層構造から太もも（UpLeg）らしさスコアと左右判定 (score, side) を返す。"""
    short = str(joint_path or "").split("|")[-1].split(":")[-1]
    low = short.lower()
    side = _classify_side_from_name(short)

    exclude_tokens = (
        "skirt", "cloth", "foot", "toe", "ankle", "shin", "calf", "knee",
        "lowerleg", "lowleg", "foreleg", "arm", "hand", "finger", "shoulder",
        "clavicle", "spine", "neck", "head", "hair", "ribbon", "cape", "end",
    )
    for tok in exclude_tokens:
        if tok in low:
            return 0, side

    score = 0
    if "upleg" in low or "up_leg" in low or "upperleg" in low or "upper_leg" in low:
        score = 100
    elif "thigh" in low:
        score = 95
    elif "femur" in low or "hipleg" in low:
        score = 85
    elif re.search(r"(^|[_\.\-])(left|right|l|r)[_\.\-]?leg([_\.\-]?(1|01))?$", low) or re.search(
        r"^leg[_\.\-]?(left|right|l|r)([_\.\-]?(1|01))?$", low
    ):
        score = 60

    if score <= 0:
        return 0, side

    if side in ("left", "right"):
        score += 20

    try:
        child_jnts = cmds.listRelatives(joint_path, children=True, type="joint") or []
        if child_jnts:
            score += 5
    except Exception:
        pass

    return score, side


def detect_upleg_joint_candidates(all_joints=None):
    """シーン内ジョイントから左右の太ももボーン（UpLeg / Thigh 等）の有力候補を自動検出して返す。"""
    if all_joints is None:
        all_joints = [e["joint_long"] for e in rig_cleanup_helper.list_scene_joints_hierarchy()]

    left_candidates = []
    right_candidates = []
    neutral_candidates = []

    for jp in all_joints:
        if not jp or not cmds.objExists(jp):
            continue
        score, side = _score_upleg_joint_name(jp)
        if score <= 0:
            continue
        if side == "left":
            left_candidates.append((score, jp))
        elif side == "right":
            right_candidates.append((score, jp))
        else:
            neutral_candidates.append((score, jp))

    left_candidates.sort(key=lambda item: (-item[0], item[1]))
    right_candidates.sort(key=lambda item: (-item[0], item[1]))

    best_left = left_candidates[0][1] if left_candidates else None
    best_right = right_candidates[0][1] if right_candidates else None

    if (best_left is None or best_right is None) and len(neutral_candidates) >= 2:
        neutral_candidates.sort(key=lambda item: (-item[0], item[1]))
        cand_a = neutral_candidates[0][1]
        cand_b = neutral_candidates[1][1]
        try:
            ax = float(cmds.xform(cand_a, q=True, ws=True, t=True)[0])
            bx = float(cmds.xform(cand_b, q=True, ws=True, t=True)[0])
            if ax >= bx:
                best_left = best_left or cand_a
                best_right = best_right or cand_b
            else:
                best_left = best_left or cand_b
                best_right = best_right or cand_a
        except Exception:
            pass

    return {
        "left": best_left,
        "right": best_right,
        "left_candidates": [jp for _, jp in left_candidates],
        "right_candidates": [jp for _, jp in right_candidates],
    }


def detect_skirt_joint_candidates(all_joints=None):
    """シーン内ジョイントからスカート系の候補ジョイント一覧を自動検出して返す。"""
    if all_joints is None:
        all_joints = [e["joint_long"] for e in rig_cleanup_helper.list_scene_joints_hierarchy()]
    matched = []
    for jp in all_joints:
        if not jp or not cmds.objExists(jp):
            continue
        short_low = jp.split("|")[-1].split(":")[-1].lower()
        if any(tok in short_low for tok in ("skirt", "dress", "coat", "frill", "apron")):
            matched.append(jp)
    return matched


def validate_left_right_upleg_selection(selected_joints, swap_lr=False):
    """チェックされた太ももボーンが必ず左 1 本・右 1 本の合計 2 本であることを検証して割り当て結果を返す。"""
    valid = []
    seen = set()
    for jp in (selected_joints or []):
        if not jp or not cmds.objExists(jp):
            continue
        long_j = (cmds.ls(jp, type="joint", long=True) or [None])[0]
        if long_j and long_j not in seen:
            seen.add(long_j)
            valid.append(long_j)

    if len(valid) != 2:
        return {
            "valid": False,
            "left": None,
            "right": None,
            "count": len(valid),
            "reason": "count_mismatch",
        }

    j_a, j_b = valid[0], valid[1]
    side_a = _classify_side_from_name(j_a)
    side_b = _classify_side_from_name(j_b)

    if side_a == "left" and side_b == "right":
        left_j, right_j = j_a, j_b
        method = "name"
    elif side_a == "right" and side_b == "left":
        left_j, right_j = j_b, j_a
        method = "name"
    else:
        try:
            ax = float(cmds.xform(j_a, q=True, ws=True, t=True)[0])
            bx = float(cmds.xform(j_b, q=True, ws=True, t=True)[0])
        except Exception:
            ax, bx = 1.0, -1.0
        if ax >= bx:
            left_j, right_j = j_a, j_b
        else:
            left_j, right_j = j_b, j_a
        method = "position"

    if swap_lr:
        left_j, right_j = right_j, left_j

    return {
        "valid": True,
        "left": left_j,
        "right": right_j,
        "count": 2,
        "method": method,
        "reason": "ok",
    }


def _set_string_attr(node, attr_name, text):
    if not cmds.attributeQuery(attr_name, node=node, exists=True):
        cmds.addAttr(node, longName=attr_name, dataType="string")
    cmds.setAttr("{0}.{1}".format(node, attr_name), str(text), type="string")


def _get_string_attr(node, attr_name, default=""):
    if not node or not cmds.objExists(node) or not cmds.attributeQuery(attr_name, node=node, exists=True):
        return default
    try:
        val = cmds.getAttr("{0}.{1}".format(node, attr_name))
        return str(val) if val is not None else default
    except Exception:
        return default


def _tag_collision_node(node, role="dg", rbf_pose_id=None):
    """作成しためり込み回避用ノードへ管理・一括解除用の識別属性を付与する。"""
    if not node or not cmds.objExists(node):
        return
    try:
        if not cmds.attributeQuery(COLLISION_TAG_ATTR, node=node, exists=True):
            cmds.addAttr(node, longName=COLLISION_TAG_ATTR, attributeType="bool", defaultValue=True)
        cmds.setAttr("{0}.{1}".format(node, COLLISION_TAG_ATTR), True)
    except Exception:
        pass
    try:
        _set_string_attr(node, COLLISION_ROLE_ATTR, role or "dg")
    except Exception:
        pass
    if rbf_pose_id is not None:
        try:
            _set_string_attr(node, COLLISION_RBF_ID_ATTR, rbf_pose_id)
        except Exception:
            pass


def list_existing_collision_nodes():
    """シーン内に存在するめり込み回避リグ用ノード一覧を返す。"""
    found = []
    seen = set()
    for attr_path in (cmds.ls("*." + COLLISION_TAG_ATTR, recursive=True) or []):
        node = attr_path.split(".")[0]
        if node and node not in seen and cmds.objExists(node):
            seen.add(node)
            found.append(node)
    if cmds.objExists(COLLISION_CTRL_NAME) and COLLISION_CTRL_NAME not in seen:
        found.append(COLLISION_CTRL_NAME)
    return found


def _restore_joint_local_snapshot_legacy(joint_long, snap):
    """旧オフセットグループ方式の解除後方互換用：記録済みローカル変換値をジョイントへ復元する。"""
    if not joint_long or not cmds.objExists(joint_long) or not isinstance(snap, dict):
        return
    for attr_name in ("translate", "jointOrient", "rotateAxis", "rotate", "scale"):
        vals = snap.get(attr_name)
        if not vals or len(vals) != 3:
            continue
        for axis, v in zip(("X", "Y", "Z"), vals):
            a_path = "{0}.{1}{2}".format(joint_long, attr_name, axis)
            if not cmds.objExists(a_path):
                continue
            try:
                if cmds.getAttr(a_path, settable=True) and not (cmds.listConnections(a_path, s=True, d=False) or []):
                    cmds.setAttr(a_path, float(v))
            except Exception:
                pass


def _ensure_sway_anim_layer(target_joints):
    """揺れ（セカンダリ）を別レイヤーへ分離するための専用アニメーションレイヤーを作成・設定する。"""
    valid_j = [j for j in (target_joints or []) if j and cmds.objExists(j)]
    if not valid_j:
        return None
    try:
        if not cmds.animLayer(SWAY_ANIM_LAYER_NAME, query=True, exists=True):
            # BaseAnimation の上に加算レイヤーとして作成する
            cmds.animLayer(SWAY_ANIM_LAYER_NAME, override=False)
        attrs = []
        for j in valid_j:
            for ax in ("rotateX", "rotateY", "rotateZ"):
                ap = "{0}.{1}".format(j, ax)
                if cmds.objExists(ap):
                    attrs.append(ap)
        if attrs:
            cmds.animLayer(SWAY_ANIM_LAYER_NAME, edit=True, attribute=attrs)
        _tag_collision_node(SWAY_ANIM_LAYER_NAME, role="sway_layer")
        return SWAY_ANIM_LAYER_NAME
    except Exception as exc:
        print("Skirt collision sway animLayer warning:", exc)
        return None


def _remove_sway_anim_layer():
    """作成した揺れ専用アニメーションレイヤーが存在すれば安全に削除する。"""
    try:
        if cmds.objExists(SWAY_ANIM_LAYER_NAME):
            if cmds.animLayer(SWAY_ANIM_LAYER_NAME, query=True, exists=True):
                cmds.delete(SWAY_ANIM_LAYER_NAME)
                return True
    except Exception:
        pass
    return False


def remove_skirt_leg_collision_nodes(restore_original_frame=True, remove_sway_layer=True):
    """構築済みのめり込み回避ノード（offsetParentMatrix 接続・RBF・揺れレイヤー、および旧オフセット方式）を安全に解除する。"""
    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    nodes = list_existing_collision_nodes()
    has_sway = cmds.objExists(SWAY_ANIM_LAYER_NAME)
    if not nodes and not has_sway:
        return {"removed_dg_nodes": 0, "restored_joints": 0}

    removed_dg = 0
    restored_joints = 0
    drive_groups = []
    align_groups = []
    dg_nodes = []

    try:
        if abs(orig_frame - 0.0) > 1e-6:
            cmds.currentTime(0.0, edit=True)

        if cmds.objExists(COLLISION_CTRL_NAME + ".enable"):
            try:
                cmds.setAttr(COLLISION_CTRL_NAME + ".enable", 0.0)
            except Exception:
                pass

        # offsetParentMatrix 方式で駆動していた全ジョイントの元 offsetParentMatrix を先に復元する
        driven_entries = []
        if cmds.objExists(COLLISION_CTRL_NAME):
            raw_driven = _get_string_attr(COLLISION_CTRL_NAME, COLLISION_DRIVEN_JOINTS_ATTR, "")
            if raw_driven:
                try:
                    driven_entries = json.loads(raw_driven) or []
                except Exception:
                    driven_entries = []

        for entry in driven_entries:
            j_path = entry.get("joint_long") or ""
            j_short = entry.get("joint_short") or ""
            target_j = j_path if (j_path and cmds.objExists(j_path)) else (j_short if (j_short and cmds.objExists(j_short)) else None)
            if not target_j:
                continue
            opm_plug = target_j + ".offsetParentMatrix"
            if cmds.objExists(opm_plug):
                conns = cmds.listConnections(opm_plug, source=True, destination=False, plugs=True) or []
                for src_plug in conns:
                    try:
                        cmds.disconnectAttr(src_plug, opm_plug)
                    except Exception:
                        pass
                orig_opm = entry.get("orig_opm")
                if orig_opm and len(orig_opm) == 16:
                    try:
                        cmds.setAttr(opm_plug, orig_opm, type="matrix")
                    except Exception:
                        pass
                else:
                    try:
                        cmds.setAttr(opm_plug, _mat_to_list16(om2.MMatrix()), type="matrix")
                    except Exception:
                        pass
                restored_joints += 1

        # ノード種別ごとに分類（旧オフセットグループ方式が残っていた場合も後方互換で安全解除する）
        for n in nodes:
            if not cmds.objExists(n):
                continue
            role = _get_string_attr(n, COLLISION_ROLE_ATTR, "dg")
            if role == "sway_layer":
                continue
            if role == "drive_group":
                drive_groups.append(n)
            elif role == "align_group":
                align_groups.append(n)
            elif role == "offset_group":
                short_n = n.split("|")[-1]
                if short_n.endswith("Align"):
                    align_groups.append(n)
                else:
                    drive_groups.append(n)
            else:
                dg_nodes.append(n)

        # タグ付き DG ノードを削除する前に、万が一ジョイントの offsetParentMatrix に繋がっていたら切断＆単位行列へ戻す
        for n in dg_nodes:
            if not cmds.objExists(n):
                continue
            try:
                out_conns = cmds.listConnections(n, source=False, destination=True, plugs=True) or []
                for dst_plug in out_conns:
                    if dst_plug.endswith(".offsetParentMatrix"):
                        dst_node = dst_plug.split(".")[0]
                        in_srcs = cmds.listConnections(dst_plug, source=True, destination=False, plugs=True) or []
                        for src_p in in_srcs:
                            try:
                                cmds.disconnectAttr(src_p, dst_plug)
                            except Exception:
                                pass
                        if cmds.objExists(dst_plug):
                            try:
                                cmds.setAttr(dst_plug, _mat_to_list16(om2.MMatrix()), type="matrix")
                            except Exception:
                                pass
                        if dst_node:
                            restored_joints += 1
            except Exception:
                pass

        for n in dg_nodes:
            if cmds.objExists(n):
                try:
                    cmds.delete(n)
                    removed_dg += 1
                except Exception:
                    pass

        # 旧オフセットグループ方式が残っていた場合のみ階層を復元する
        if drive_groups or align_groups:
            drive_longs = [
                (cmds.ls(g, long=True) or [g])[0] for g in drive_groups if cmds.objExists(g)
            ]
            drive_longs.sort(key=lambda p: p.count("|"), reverse=True)
            for drv_long in drive_longs:
                if not cmds.objExists(drv_long):
                    continue
                try:
                    cmds.setAttr(drv_long + ".rotate", 0.0, 0.0, 0.0, type="double3")
                except Exception:
                    pass
                gp = cmds.listRelatives(drv_long, parent=True, fullPath=True) or []
                parent_dest = gp[0] if gp else ""
                for ch in (cmds.listRelatives(drv_long, children=True, fullPath=True) or []):
                    if cmds.objExists(ch):
                        try:
                            if parent_dest and cmds.objExists(parent_dest):
                                cmds.parent(ch, parent_dest)
                            else:
                                cmds.parent(ch, world=True)
                        except Exception:
                            pass
                try:
                    cmds.delete(drv_long)
                    removed_dg += 1
                except Exception:
                    pass

            align_longs = [
                (cmds.ls(g, long=True) or [g])[0] for g in align_groups if cmds.objExists(g)
            ]
            align_longs.sort(key=lambda p: p.count("|"), reverse=True)
            snaps = []
            for aln_long in align_longs:
                if not cmds.objExists(aln_long):
                    continue
                snap_data = None
                raw_snap = _get_string_attr(aln_long, COLLISION_ORIG_SNAPSHOT_ATTR, "")
                if raw_snap:
                    try:
                        snap_data = json.loads(raw_snap)
                    except Exception:
                        snap_data = None
                gp = cmds.listRelatives(aln_long, parent=True, fullPath=True) or []
                parent_dest = gp[0] if gp else ""
                for ch in (cmds.listRelatives(aln_long, children=True, fullPath=True) or []):
                    if cmds.objExists(ch):
                        try:
                            moved = cmds.parent(ch, parent_dest) if (parent_dest and cmds.objExists(parent_dest)) else cmds.parent(ch, world=True)
                            restored_joints += 1
                            if snap_data and moved:
                                moved_long = (cmds.ls(moved[0], long=True) or [moved[0]])[0]
                                if snap_data.get("joint_short") == moved_long.split("|")[-1]:
                                    snaps.append((moved_long, snap_data))
                        except Exception:
                            pass
                try:
                    cmds.delete(aln_long)
                    removed_dg += 1
                except Exception:
                    pass
            snaps.sort(key=lambda pair: pair[0].count("|"))
            for j_p, s_d in snaps:
                tj = j_p if cmds.objExists(j_p) else (s_d.get("joint_short") or "")
                if tj and cmds.objExists(tj):
                    _restore_joint_local_snapshot_legacy(tj, s_d)

        if remove_sway_layer:
            if _remove_sway_anim_layer():
                removed_dg += 1

        if restore_original_frame and abs(orig_frame - 0.0) > 1e-6:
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

    return {
        "removed_dg_nodes": removed_dg,
        "restored_joints": restored_joints,
    }


def _ensure_required_plugins():
    """クォータニオン・行列ノードに必要な Maya 標準プラグイン（quatNodes 等）を自動ロードする。"""
    for plugin_name in ("quatNodes", "matrixNodes"):
        try:
            if not cmds.pluginInfo(plugin_name, query=True, loaded=True):
                cmds.loadPlugin(plugin_name, quiet=True)
        except Exception:
            pass


def _create_smoothstep_node(input_plug, left_edge, right_edge, node_name, rbf_pose_id=None):
    """Maya 標準 smoothStep ノードで 0.0 ～ 1.0 へ滑らか整形する（非搭載環境のみ remapValue へフォールバック）。"""
    le = float(left_edge)
    re_val = max(le + 1e-4, float(right_edge))
    try:
        ss_node = cmds.createNode("smoothStep", name=node_name, skipSelect=True)
        cmds.setAttr(ss_node + ".leftEdge", le)
        cmds.setAttr(ss_node + ".rightEdge", re_val)
        cmds.connectAttr(input_plug, ss_node + ".input", force=True)
        _tag_collision_node(ss_node, role="dg", rbf_pose_id=rbf_pose_id)
        return ss_node, ss_node + ".output"
    except Exception:
        rm = cmds.createNode("remapValue", name=node_name + "_rm", skipSelect=True)
        cmds.setAttr(rm + ".inputMin", le)
        cmds.setAttr(rm + ".inputMax", re_val)
        cmds.setAttr(rm + ".outputMin", 0.0)
        cmds.setAttr(rm + ".outputMax", 1.0)
        cmds.setAttr(rm + ".value[0].value_Position", 0.0)
        cmds.setAttr(rm + ".value[0].value_FloatValue", 0.0)
        cmds.setAttr(rm + ".value[0].value_Interp", 2)
        cmds.setAttr(rm + ".value[1].value_Position", 1.0)
        cmds.setAttr(rm + ".value[1].value_FloatValue", 1.0)
        cmds.setAttr(rm + ".value[1].value_Interp", 2)
        cmds.connectAttr(input_plug, rm + ".inputValue", force=True)
        _tag_collision_node(rm, role="dg", rbf_pose_id=rbf_pose_id)
        return rm, rm + ".outValue"


def _build_leg_direction_nodes(leg_joint_long, ref_parent_long, side_label):
    """太ももボーンの現在方向ベクトルを基準空間（Hips 空間）で出力する Maya 標準ノード群を作成し (dir_plug, rest_dir_ref) を返す。"""
    leg_pos_w = tuple(float(v) for v in cmds.xform(leg_joint_long, q=True, ws=True, t=True))
    child_jnts = cmds.listRelatives(leg_joint_long, children=True, type="joint", fullPath=True) or []
    if child_jnts:
        child_pos_w = tuple(float(v) for v in cmds.xform(child_jnts[0], q=True, ws=True, t=True))
        rest_dir_w = _vec_norm(_vec_sub(child_pos_w, leg_pos_w), fallback=(0.0, -1.0, 0.0))
    else:
        rest_dir_w = (0.0, -1.0, 0.0)

    leg_inv_wmat = _world_matrix_om2(leg_joint_long).inverse()
    local_leg_dir = _vec_norm(_transform_vector_by_mat(rest_dir_w, leg_inv_wmat), fallback=(0.0, -1.0, 0.0))

    if ref_parent_long and cmds.objExists(ref_parent_long):
        ref_inv_wmat = _world_matrix_om2(ref_parent_long).inverse()
        rest_dir_ref = _vec_norm(_transform_vector_by_mat(rest_dir_w, ref_inv_wmat), fallback=(0.0, -1.0, 0.0))
    else:
        rest_dir_ref = rest_dir_w

    prefix = "siwe_skirtLeg_{0}".format(side_label)
    mm_node = cmds.createNode("multMatrix", name=prefix + "_relMat", skipSelect=True)
    cmds.connectAttr(leg_joint_long + ".worldMatrix[0]", mm_node + ".matrixIn[0]", force=True)
    if ref_parent_long and cmds.objExists(ref_parent_long):
        cmds.connectAttr(ref_parent_long + ".worldInverseMatrix[0]", mm_node + ".matrixIn[1]", force=True)
    _tag_collision_node(mm_node, role="dg")

    vp_dir = cmds.createNode("vectorProduct", name=prefix + "_dirVec", skipSelect=True)
    cmds.setAttr(vp_dir + ".operation", 3)  # Vector Matrix Product
    cmds.setAttr(vp_dir + ".normalizeOutput", True)
    cmds.setAttr(vp_dir + ".input1", local_leg_dir[0], local_leg_dir[1], local_leg_dir[2], type="double3")
    cmds.connectAttr(mm_node + ".matrixSum", vp_dir + ".matrix", force=True)
    _tag_collision_node(vp_dir, role="dg")

    return vp_dir + ".output", rest_dir_ref


def _create_leg_push_weight_plug(
    leg_dir_plug,
    rest_dir_ref,
    outward_ref,
    left_edge,
    right_edge,
    enable_plug,
    side_gain,
    node_prefix,
):
    """太ももベクトルとチェーン外向き方向の内積から押し出し量を作り、smoothStep で整形した 0～1 重みプラグを返す。"""
    vp_dot = cmds.createNode("vectorProduct", name=node_prefix + "_dot", skipSelect=True)
    cmds.setAttr(vp_dot + ".operation", 1)  # Dot Product
    cmds.setAttr(vp_dot + ".normalizeOutput", False)
    cmds.connectAttr(leg_dir_plug, vp_dot + ".input1", force=True)
    cmds.setAttr(vp_dot + ".input2", outward_ref[0], outward_ref[1], outward_ref[2], type="double3")
    _tag_collision_node(vp_dot, role="dg")

    rest_dot = float(_vec_dot(rest_dir_ref, outward_ref))
    pma_delta = cmds.createNode("plusMinusAverage", name=node_prefix + "_delta", skipSelect=True)
    cmds.setAttr(pma_delta + ".operation", 2)  # Subtract
    cmds.connectAttr(vp_dot + ".outputX", pma_delta + ".input1D[0]", force=True)
    cmds.setAttr(pma_delta + ".input1D[1]", rest_dot)
    _tag_collision_node(pma_delta, role="dg")

    _ss_node, ss_out_plug = _create_smoothstep_node(
        pma_delta + ".output1D",
        left_edge=left_edge,
        right_edge=right_edge,
        node_name=node_prefix + "_smoothStep",
    )

    md_w = cmds.createNode("multiplyDivide", name=node_prefix + "_weight", skipSelect=True)
    cmds.setAttr(md_w + ".operation", 1)
    cmds.connectAttr(ss_out_plug, md_w + ".input1X", force=True)
    cmds.connectAttr(enable_plug, md_w + ".input2X", force=True)
    _tag_collision_node(md_w, role="dg")

    if abs(float(side_gain) - 1.0) > 1e-6:
        md_g = cmds.createNode("multiplyDivide", name=node_prefix + "_gain", skipSelect=True)
        cmds.setAttr(md_g + ".operation", 1)
        cmds.connectAttr(md_w + ".outputX", md_g + ".input1X", force=True)
        cmds.setAttr(md_g + ".input2X", float(side_gain))
        _tag_collision_node(md_g, role="dg")
        return md_g + ".outputX"

    return md_w + ".outputX"


def _create_axis_rotation_matrix_plug(
    joint_long,
    open_axis_world,
    angle_plug,
    orig_opm_mat,
    node_prefix,
):
    """オイラー角を使わず axisAngleToQuat -> composeMatrix で純粋クォータニオン回転行列（並進 0）を出力する。"""
    parents = cmds.listRelatives(joint_long, parent=True, fullPath=True) or []
    parent_wmat = _world_matrix_om2(parents[0]) if parents else om2.MMatrix()
    eff_parent_mat = orig_opm_mat * parent_wmat
    eff_inv = eff_parent_mat.inverse()
    open_axis_local = _vec_norm(_transform_vector_by_mat(open_axis_world, eff_inv), fallback=(-1.0, 0.0, 0.0))

    aa2q = cmds.createNode("axisAngleToQuat", name=node_prefix + "_aa2q", skipSelect=True)
    cmds.setAttr(aa2q + ".inputAxis", open_axis_local[0], open_axis_local[1], open_axis_local[2], type="double3")
    cmds.connectAttr(angle_plug, aa2q + ".inputAngle", force=True)
    _tag_collision_node(aa2q, role="dg")

    comp_m = cmds.createNode("composeMatrix", name=node_prefix + "_rotMat", skipSelect=True)
    cmds.setAttr(comp_m + ".useEulerRotation", False)
    cmds.connectAttr(aa2q + ".outputQuat", comp_m + ".inputQuat", force=True)
    _tag_collision_node(comp_m, role="dg")

    return comp_m + ".outputMatrix"


def _connect_joint_offset_parent_matrix_rig(
    joint_long,
    open_axis_world,
    angle_plug,
    left_weight_plug,
    right_weight_plug,
    node_prefix,
):
    """単一ジョイントの offsetParentMatrix 上へ、parentMatrix（両脚純回転合成）-> blendMatrix（RBF 補正）-> ピボット維持 multMatrix を接続する。"""
    orig_opm_mat = _get_offset_parent_matrix_om2(joint_long)
    orig_opm_list = _mat_to_list16(orig_opm_mat)
    ident_list = _mat_to_list16(om2.MMatrix())

    local_t = cmds.getAttr(joint_long + ".translate")[0]
    tx, ty, tz = float(local_t[0]), float(local_t[1]), float(local_t[2])

    rot_mat_plug = _create_axis_rotation_matrix_plug(
        joint_long=joint_long,
        open_axis_world=open_axis_world,
        angle_plug=angle_plug,
        orig_opm_mat=orig_opm_mat,
        node_prefix=node_prefix,
    )

    # parentMatrix で休止回転（単位行列）と左脚・右脚の純回転を合成する（並進 0 の空間で合成するため中間ウェイトでもピボットがズレない）
    pm = cmds.createNode("parentMatrix", name=node_prefix + "_parentMat", skipSelect=True)
    cmds.setAttr(pm + ".inputMatrix", ident_list, type="matrix")

    # Target 0: 左脚押し出し
    cmds.setAttr(pm + ".target[0].enableTarget", True)
    cmds.setAttr(pm + ".target[0].offsetMatrix", ident_list, type="matrix")
    cmds.connectAttr(rot_mat_plug, pm + ".target[0].targetMatrix", force=True)
    cmds.connectAttr(left_weight_plug, pm + ".target[0].weight", force=True)

    # Target 1: 右脚押し出し
    cmds.setAttr(pm + ".target[1].enableTarget", True)
    cmds.setAttr(pm + ".target[1].offsetMatrix", ident_list, type="matrix")
    cmds.connectAttr(rot_mat_plug, pm + ".target[1].targetMatrix", force=True)
    cmds.connectAttr(right_weight_plug, pm + ".target[1].weight", force=True)
    _tag_collision_node(pm, role="dg")

    # 後段に届かないポーズ専用の RBF 補正用 blendMatrix スロットを直列配置する
    bm_rbf = cmds.createNode("blendMatrix", name=node_prefix + "_rbfBlend", skipSelect=True)
    cmds.connectAttr(pm + ".outputMatrix", bm_rbf + ".inputMatrix", force=True)
    _tag_collision_node(bm_rbf, role="dg")

    # 最後に T(-p0) * M_rot * T(+p0) * M_origOPM でジョイント位置 p0 を回転中心に固定し offsetParentMatrix へ流す
    neg_t_list = _translation_matrix_list16(-tx, -ty, -tz)
    pos_t_mat = om2.MMatrix(_translation_matrix_list16(tx, ty, tz)) * orig_opm_mat
    pos_t_list = _mat_to_list16(pos_t_mat)

    mm_piv = cmds.createNode("multMatrix", name=node_prefix + "_pivotMat", skipSelect=True)
    cmds.setAttr(mm_piv + ".matrixIn[0]", neg_t_list, type="matrix")
    cmds.connectAttr(bm_rbf + ".outputMatrix", mm_piv + ".matrixIn[1]", force=True)
    cmds.setAttr(mm_piv + ".matrixIn[2]", pos_t_list, type="matrix")
    _tag_collision_node(mm_piv, role="dg")

    # 既存の offsetParentMatrix 入力があれば切断してから接続する
    opm_plug = joint_long + ".offsetParentMatrix"
    for src_p in (cmds.listConnections(opm_plug, source=True, destination=False, plugs=True) or []):
        try:
            cmds.disconnectAttr(src_p, opm_plug)
        except Exception:
            pass
    cmds.connectAttr(mm_piv + ".matrixSum", opm_plug, force=True)

    return {
        "joint_long": joint_long,
        "joint_short": joint_long.split("|")[-1],
        "orig_opm": orig_opm_list,
        "pivot_t": [tx, ty, tz],
        "parent_matrix_node": pm,
        "rbf_blend_node": bm_rbf,
    }


def build_skirt_leg_collision_nodes(
    skirt_joints,
    left_upleg,
    right_upleg,
    push_strength=1.0,
    max_open_angle=65.0,
    start_angle_deg=5.0,
    max_input_angle_deg=80.0,
    second_joint_follow_ratio=0.25,
    create_sway_layer=True,
    replace_existing=True,
    restore_original_frame=True,
):
    """0F 上で Null グループ・オイラー駆動を使わず offsetParentMatrix + smoothStep + parentMatrix でめり込み回避リグを構築する。"""
    if not left_upleg or not cmds.objExists(left_upleg) or cmds.nodeType(left_upleg) != "joint":
        raise RuntimeError(u"左太ももボーン（LeftUpLeg）が見つかりません。")
    if not right_upleg or not cmds.objExists(right_upleg) or cmds.nodeType(right_upleg) != "joint":
        raise RuntimeError(u"右太ももボーン（RightUpLeg）が見つかりません。")
    if left_upleg == right_upleg:
        raise RuntimeError(u"左右の太ももボーンに異なる 2 本を指定してください。")

    left_long = (cmds.ls(left_upleg, type="joint", long=True) or [left_upleg])[0]
    right_long = (cmds.ls(right_upleg, type="joint", long=True) or [right_upleg])[0]

    chains = core.group_joint_chains(skirt_joints)
    if not chains:
        raise RuntimeError(u"めり込み回避の対象となるスカートボーンが指定されていません。")

    _ensure_required_plugins()

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    try:
        # 必ず 0 フレーム（バインドポーズ基準）へ戻してから構築する
        if abs(orig_frame - 0.0) > 1e-6:
            cmds.currentTime(0.0, edit=True)

        if replace_existing and (list_existing_collision_nodes() or cmds.objExists(SWAY_ANIM_LAYER_NAME)):
            remove_skirt_leg_collision_nodes(restore_original_frame=False, remove_sway_layer=True)
            left_long = (cmds.ls(left_upleg, type="joint", long=True) or [left_long])[0]
            right_long = (cmds.ls(right_upleg, type="joint", long=True) or [right_long])[0]
            chains = core.group_joint_chains(skirt_joints)

        left_parents = cmds.listRelatives(left_long, parent=True, fullPath=True) or []
        right_parents = cmds.listRelatives(right_long, parent=True, fullPath=True) or []
        ref_parent_long = None
        if left_parents and right_parents and left_parents[0] == right_parents[0]:
            ref_parent_long = left_parents[0]
        elif left_parents:
            ref_parent_long = left_parents[0]
        elif right_parents:
            ref_parent_long = right_parents[0]

        ref_inv_mat = _world_matrix_om2(ref_parent_long).inverse() if ref_parent_long else om2.MMatrix()

        # 共通管理コントロールノード（DG の設定・調整ハブ）
        ctrl_node = cmds.createNode("transform", name=COLLISION_CTRL_NAME, skipSelect=True)
        cmds.addAttr(ctrl_node, longName="enable", attributeType="double", min=0.0, max=1.0, defaultValue=1.0, keyable=True)
        cmds.addAttr(ctrl_node, longName="pushStrength", attributeType="double", min=0.0, max=3.0, defaultValue=float(push_strength), keyable=True)
        cmds.addAttr(ctrl_node, longName="maxOpenAngle", attributeType="doubleAngle", defaultValue=0.0, keyable=True)
        cmds.setAttr(ctrl_node + ".maxOpenAngle", float(max_open_angle))
        cmds.addAttr(ctrl_node, longName="startAngleDeg", attributeType="double", min=0.0, max=45.0, defaultValue=float(start_angle_deg), keyable=True)
        cmds.addAttr(ctrl_node, longName="secondFollowRatio", attributeType="double", min=-1.0, max=1.0, defaultValue=float(second_joint_follow_ratio), keyable=True)
        _tag_collision_node(ctrl_node, role="ctrl")

        # 1 段目・2 段目のフル開き角度（doubleAngle * pushStrength）を算出するノード
        md_open_ang = cmds.createNode("multiplyDivide", name="siwe_skirtOpenAngle", skipSelect=True)
        cmds.setAttr(md_open_ang + ".operation", 1)
        cmds.connectAttr(ctrl_node + ".maxOpenAngle", md_open_ang + ".input1X", force=True)
        cmds.connectAttr(ctrl_node + ".pushStrength", md_open_ang + ".input2X", force=True)
        _tag_collision_node(md_open_ang, role="dg")

        md_sec_ang = cmds.createNode("multiplyDivide", name="siwe_skirtSecOpenAngle", skipSelect=True)
        cmds.setAttr(md_sec_ang + ".operation", 1)
        cmds.connectAttr(md_open_ang + ".outputX", md_sec_ang + ".input1X", force=True)
        cmds.connectAttr(ctrl_node + ".secondFollowRatio", md_sec_ang + ".input2X", force=True)
        _tag_collision_node(md_sec_ang, role="dg")

        # 左右太ももの方向ベクトル出力ノードを構築する
        left_dir_plug, left_rest_ref = _build_leg_direction_nodes(left_long, ref_parent_long, "L")
        right_dir_plug, right_rest_ref = _build_leg_direction_nodes(right_long, ref_parent_long, "R")

        root_world_pts = [tuple(float(v) for v in cmds.xform(ch[0], q=True, ws=True, t=True)) for ch in chains]
        n_chains = len(chains)
        skirt_center_w = (
            sum(p[0] for p in root_world_pts) / float(n_chains),
            sum(p[1] for p in root_world_pts) / float(n_chains),
            sum(p[2] for p in root_world_pts) / float(n_chains),
        )
        left_hip_w = tuple(float(v) for v in cmds.xform(left_long, q=True, ws=True, t=True))
        right_hip_w = tuple(float(v) for v in cmds.xform(right_long, q=True, ws=True, t=True))
        hip_center_w = _vec_scale(_vec_add(left_hip_w, right_hip_w), 0.5)
        hip_span = max(1e-3, _vec_len(_vec_sub(left_hip_w, right_hip_w)))
        left_axis_w = _vec_norm(_vec_sub(left_hip_w, right_hip_w), fallback=(1.0, 0.0, 0.0))

        down_candidates = []
        for ch in chains:
            if len(ch) >= 2:
                p0 = tuple(float(v) for v in cmds.xform(ch[0], q=True, ws=True, t=True))
                p1 = tuple(float(v) for v in cmds.xform(ch[-1], q=True, ws=True, t=True))
                down_candidates.append(_vec_norm(_vec_sub(p1, p0), fallback=(0.0, -1.0, 0.0)))
        if down_candidates:
            avg_down = (
                sum(v[0] for v in down_candidates) / float(len(down_candidates)),
                sum(v[1] for v in down_candidates) / float(len(down_candidates)),
                sum(v[2] for v in down_candidates) / float(len(down_candidates)),
            )
            down_axis_w = _vec_norm(avg_down, fallback=(0.0, -1.0, 0.0))
        else:
            down_axis_w = (0.0, -1.0, 0.0)

        left_edge = math.sin(math.radians(max(0.0, min(45.0, float(start_angle_deg)))))
        right_edge = math.sin(math.radians(max(float(start_angle_deg) + 10.0, min(89.0, float(max_input_angle_deg)))))

        driven_chains = []
        driven_joint_records = []
        all_skirt_joints_flat = []

        for idx, ch in enumerate(chains):
            all_skirt_joints_flat.extend(ch)
            root_j = ch[0]
            short_root = root_j.split("|")[-1].split(":")[-1]
            p0 = tuple(float(v) for v in cmds.xform(root_j, q=True, ws=True, t=True))
            if len(ch) >= 2:
                p1 = tuple(float(v) for v in cmds.xform(ch[1], q=True, ws=True, t=True))
                bone_dir_w = _vec_norm(_vec_sub(p1, p0), fallback=down_axis_w)
            else:
                bone_dir_w = down_axis_w

            rel = _vec_sub(p0, skirt_center_w)
            rel_horiz = _vec_sub(rel, _vec_scale(down_axis_w, _vec_dot(rel, down_axis_w)))
            if _vec_len(rel_horiz) <= 1e-4:
                rel_from_hip = _vec_sub(p0, hip_center_w)
                rel_horiz = _vec_sub(rel_from_hip, _vec_scale(down_axis_w, _vec_dot(rel_from_hip, down_axis_w)))
            outward_w = _vec_norm(rel_horiz, fallback=(0.0, 0.0, 1.0))

            open_axis_w = _vec_cross(bone_dir_w, outward_w)
            if _vec_len(open_axis_w) <= 1e-5:
                open_axis_w = _vec_cross(down_axis_w, outward_w)
            open_axis_w = _vec_norm(open_axis_w, fallback=(-1.0, 0.0, 0.0))

            outward_ref = _vec_norm(_transform_vector_by_mat(outward_w, ref_inv_mat), fallback=outward_w)

            # 左右・中央の寄与係数（左チェーンは左脚主導、右チェーンは右脚主導、中央チェーンは両脚 1.0 で parentMatrix 合成）
            side_tag = _classify_side_from_name(short_root)
            is_center_name = bool(re.search(r"(^|[_\.\-])(c|center|mid|front|back)([_\.\-]\d*|$)", short_root.lower()))
            lat_offset = _vec_dot(_vec_sub(p0, hip_center_w), left_axis_w)

            if side_tag == "left":
                driver_mode = "left"
                gain_l, gain_r = 1.0, 0.0
            elif side_tag == "right":
                driver_mode = "right"
                gain_l, gain_r = 0.0, 1.0
            elif is_center_name or abs(lat_offset) <= hip_span * 0.28:
                driver_mode = "both"
                gain_l, gain_r = 1.0, 1.0
            elif lat_offset > 0.0:
                driver_mode = "left"
                gain_l, gain_r = 1.0, 0.0
            else:
                driver_mode = "right"
                gain_l, gain_r = 0.0, 1.0

            c_prefix = "siwe_skirtC{0}_{1}".format(idx, re.sub(r"[^A-Za-z0-9_]+", "_", short_root))

            # 左脚・右脚それぞれについて内積 -> smoothStep で押し出し重みを生成する
            w_l_plug = _create_leg_push_weight_plug(
                leg_dir_plug=left_dir_plug,
                rest_dir_ref=left_rest_ref,
                outward_ref=outward_ref,
                left_edge=left_edge,
                right_edge=right_edge,
                enable_plug=ctrl_node + ".enable",
                side_gain=gain_l,
                node_prefix=c_prefix + "_L",
            )
            w_r_plug = _create_leg_push_weight_plug(
                leg_dir_plug=right_dir_plug,
                rest_dir_ref=right_rest_ref,
                outward_ref=outward_ref,
                left_edge=left_edge,
                right_edge=right_edge,
                enable_plug=ctrl_node + ".enable",
                side_gain=gain_r,
                node_prefix=c_prefix + "_R",
            )

            # 1 段目ジョイントの offsetParentMatrix へ parentMatrix（両脚合成）＋ RBF スロットを直接接続する
            root_rec = _connect_joint_offset_parent_matrix_rig(
                joint_long=root_j,
                open_axis_world=open_axis_w,
                angle_plug=md_open_ang + ".outputX",
                left_weight_plug=w_l_plug,
                right_weight_plug=w_r_plug,
                node_prefix=c_prefix + "_J1",
            )
            driven_joint_records.append(root_rec)

            # 2 段目ジョイントがある場合も Null グループなしで offsetParentMatrix 上へ控えめな追従を接続する
            sec_rec = None
            if len(ch) >= 2 and cmds.objExists(ch[1]):
                sec_rec = _connect_joint_offset_parent_matrix_rig(
                    joint_long=ch[1],
                    open_axis_world=open_axis_w,
                    angle_plug=md_sec_ang + ".outputX",
                    left_weight_plug=w_l_plug,
                    right_weight_plug=w_r_plug,
                    node_prefix=c_prefix + "_J2",
                )
                driven_joint_records.append(sec_rec)

            driven_chains.append({
                "root_short": short_root,
                "root_long": root_j,
                "driver_mode": driver_mode,
                "parent_matrix_node": root_rec["parent_matrix_node"],
                "rbf_blend_node": root_rec["rbf_blend_node"],
                "second_parent_matrix_node": sec_rec["parent_matrix_node"] if sec_rec else None,
                "second_rbf_blend_node": sec_rec["rbf_blend_node"] if sec_rec else None,
            })

        # コントロールノードへ解除・RBF 追加用のメタ情報を JSON 保存する
        meta = {
            "version": 2,
            "left_upleg": left_long,
            "right_upleg": right_long,
            "ref_parent": ref_parent_long or "",
            "left_dir_plug": left_dir_plug,
            "right_dir_plug": right_dir_plug,
            "left_rest_ref": list(left_rest_ref),
            "right_rest_ref": list(right_rest_ref),
        }
        _set_string_attr(ctrl_node, COLLISION_DRIVEN_JOINTS_ATTR, json.dumps(driven_joint_records))
        _set_string_attr(ctrl_node, COLLISION_META_ATTR, json.dumps(meta))
        _set_string_attr(ctrl_node, COLLISION_RBF_LIST_ATTR, json.dumps([]))

        # 揺れ（セカンダリ）用の別アニメーションレイヤーを分離作成する
        sway_layer = _ensure_sway_anim_layer(all_skirt_joints_flat) if create_sway_layer else None

        if restore_original_frame and abs(orig_frame - 0.0) > 1e-6:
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

    return {
        "ctrl_node": ctrl_node,
        "sway_layer": sway_layer,
        "left_upleg": left_long,
        "right_upleg": right_long,
        "ref_parent": ref_parent_long,
        "driven_chain_count": len(driven_chains),
        "driven_chains": driven_chains,
        "driven_joints": driven_joint_records,
        "executed_frame": 0.0,
    }


def _load_collision_meta():
    """構築済みコントロールノードからメタ情報と駆動ジョイント一覧を読み込む。"""
    if not cmds.objExists(COLLISION_CTRL_NAME):
        return None, []
    raw_meta = _get_string_attr(COLLISION_CTRL_NAME, COLLISION_META_ATTR, "")
    raw_driven = _get_string_attr(COLLISION_CTRL_NAME, COLLISION_DRIVEN_JOINTS_ATTR, "")
    if not raw_meta or not raw_driven:
        return None, []
    try:
        return json.loads(raw_meta), json.loads(raw_driven)
    except Exception:
        return None, []


def list_rbf_corrective_poses():
    """登録済みの RBF 補正ポーズ一覧（辞書リスト）を返す。"""
    if not cmds.objExists(COLLISION_CTRL_NAME):
        return []
    raw = _get_string_attr(COLLISION_CTRL_NAME, COLLISION_RBF_LIST_ATTR, "")
    if not raw:
        return []
    try:
        items = json.loads(raw)
        return items if isinstance(items, list) else []
    except Exception:
        return []


def _save_rbf_corrective_poses(items):
    if cmds.objExists(COLLISION_CTRL_NAME):
        _set_string_attr(COLLISION_CTRL_NAME, COLLISION_RBF_LIST_ATTR, json.dumps(list(items or [])))


def add_rbf_corrective_pose(pose_name="", radius=0.45):
    """現在の極端な太ももポーズと手動調整したスカートボーン回転から、届かないポーズ用のガウス RBF 補正ノードを追加する。"""
    meta, driven_records = _load_collision_meta()
    if not meta or not driven_records:
        raise RuntimeError(u"先に offsetParentMatrix めり込み回避ノードを構築してから RBF ポーズを登録してください。")

    left_dir_plug = meta.get("left_dir_plug") or ""
    right_dir_plug = meta.get("right_dir_plug") or ""
    if not cmds.objExists(left_dir_plug) or not cmds.objExists(right_dir_plug):
        raise RuntimeError(u"太もも方向ベクトルノードが見つかりません。めり込み回避ノードを再構築してください。")

    cur_l = tuple(float(v) for v in cmds.getAttr(left_dir_plug)[0])
    cur_r = tuple(float(v) for v in cmds.getAttr(right_dir_plug)[0])
    rest_l = tuple(float(v) for v in (meta.get("left_rest_ref") or [0.0, -1.0, 0.0]))
    rest_r = tuple(float(v) for v in (meta.get("right_rest_ref") or [0.0, -1.0, 0.0]))

    # 休止（0F）ポーズとの距離を確認し、0F と同一姿勢での誤登録を防ぐ
    d_rest_sq = _vec_dot(_vec_sub(cur_l, rest_l), _vec_sub(cur_l, rest_l)) + _vec_dot(
        _vec_sub(cur_r, rest_r), _vec_sub(cur_r, rest_r)
    )
    if d_rest_sq < 1e-3:
        raise RuntimeError(u"0F 休止姿勢と同じポーズです。足を動かしたポーズでスカートを調整してから登録してください。")

    # 手動で rotate が調整されたスカートジョイントを検出する
    adjusted = []
    for rec in driven_records:
        j_long = rec.get("joint_long") or ""
        j_short = rec.get("joint_short") or ""
        target_j = j_long if (j_long and cmds.objExists(j_long)) else (j_short if (j_short and cmds.objExists(j_short)) else None)
        bm_node = rec.get("rbf_blend_node") or ""
        pm_node = rec.get("parent_matrix_node") or ""
        if not target_j or not cmds.objExists(bm_node) or not cmds.objExists(pm_node):
            continue
        rot = cmds.getAttr(target_j + ".rotate")[0]
        if max(abs(float(rot[0])), abs(float(rot[1])), abs(float(rot[2]))) <= 0.05:
            continue

        # 現在の手動 rotate 込みのローカル姿勢を、offsetParentMatrix 上の目標行列へ変換する
        # M_baseOPM（現在ポーズでの parentMatrix 出力）に対し、手動回転による追加分をピボット周り回転として焼き込む
        cur_wmat = _world_matrix_om2(target_j)
        orig_rot = (float(rot[0]), float(rot[1]), float(rot[2]))

        # 手動回転を 0 にしたときのワールド行列と現在ワールド行列から、ピボット空間での目標回転行列を厳密算出する
        # M_OPM_target = M_local_zeroRot^-1 * M_world_with_manual * M_parentWorld^-1
        # M_piv_target = T(+p0) * M_OPM_target * M_origOPM^-1 * T(-p0)
        parents = cmds.listRelatives(target_j, parent=True, fullPath=True) or []
        parent_wmat = _world_matrix_om2(parents[0]) if parents else om2.MMatrix()
        orig_opm_vals = rec.get("orig_opm")
        orig_opm_mat = om2.MMatrix(orig_opm_vals) if (orig_opm_vals and len(orig_opm_vals) == 16) else om2.MMatrix()
        piv_t = rec.get("pivot_t")
        if piv_t and len(piv_t) == 3:
            px, py, pz = float(piv_t[0]), float(piv_t[1]), float(piv_t[2])
        else:
            cur_t = cmds.getAttr(target_j + ".translate")[0]
            px, py, pz = float(cur_t[0]), float(cur_t[1]), float(cur_t[2])
        pos_t_mat = om2.MMatrix(_translation_matrix_list16(px, py, pz))
        neg_t_mat = om2.MMatrix(_translation_matrix_list16(-px, -py, -pz))

        cmds.setAttr(target_j + ".rotate", 0.0, 0.0, 0.0, type="double3")
        try:
            zero_wmat = _world_matrix_om2(target_j)
            cur_opm_mat = _get_offset_parent_matrix_om2(target_j)
            local_zero_mat = zero_wmat * (cur_opm_mat * parent_wmat).inverse()
            target_opm_mat = local_zero_mat.inverse() * cur_wmat * parent_wmat.inverse()
            target_piv_mat = pos_t_mat * target_opm_mat * orig_opm_mat.inverse() * neg_t_mat
            adjusted.append({
                "joint": target_j,
                "joint_short": target_j.split("|")[-1],
                "bm_node": bm_node,
                "target_opm": _mat_to_list16(target_piv_mat),
                "orig_rot": orig_rot,
            })
        except Exception:
            cmds.setAttr(target_j + ".rotate", orig_rot[0], orig_rot[1], orig_rot[2], type="double3")
            raise

    if not adjusted:
        raise RuntimeError(u"手動で回転調整されたスカートボーンが見つかりませんでした。届かないポーズで対象スカートボーンを回してから登録してください。")

    existing_poses = list_rbf_corrective_poses()
    pose_idx = len(existing_poses) + 1
    safe_label = re.sub(r"[^A-Za-z0-9_]+", "_", str(pose_name or "").strip()).strip("_")
    if not safe_label:
        safe_label = "pose{0:02d}".format(pose_idx)
    pose_id = "rbf_{0}_{1}".format(pose_idx, safe_label)
    while any(p.get("pose_id") == pose_id for p in existing_poses):
        pose_idx += 1
        pose_id = "rbf_{0}_{1}".format(pose_idx, safe_label)

    # 0F で影響が 0 に収まるようガウス幅 sigma を安全クランプする
    sigma = max(0.08, min(float(radius), 0.42 * math.sqrt(d_rest_sq)))
    neg_inv_2sigma2 = -1.0 / (2.0 * sigma * sigma)

    prefix = "siwe_skirt_{0}".format(pose_id)

    # 6 次元太ももポーズ空間での距離二乗 D^2 = ||dL - dL*||^2 + ||dR - dR*||^2 を Maya 標準ノードで組む
    pma_dl = cmds.createNode("plusMinusAverage", name=prefix + "_diffL", skipSelect=True)
    cmds.setAttr(pma_dl + ".operation", 2)
    cmds.connectAttr(left_dir_plug, pma_dl + ".input3D[0]", force=True)
    cmds.setAttr(pma_dl + ".input3D[1]", cur_l[0], cur_l[1], cur_l[2], type="double3")
    _tag_collision_node(pma_dl, role="rbf_dg", rbf_pose_id=pose_id)

    vp_dl2 = cmds.createNode("vectorProduct", name=prefix + "_dist2L", skipSelect=True)
    cmds.setAttr(vp_dl2 + ".operation", 1)
    cmds.connectAttr(pma_dl + ".output3D", vp_dl2 + ".input1", force=True)
    cmds.connectAttr(pma_dl + ".output3D", vp_dl2 + ".input2", force=True)
    _tag_collision_node(vp_dl2, role="rbf_dg", rbf_pose_id=pose_id)

    pma_dr = cmds.createNode("plusMinusAverage", name=prefix + "_diffR", skipSelect=True)
    cmds.setAttr(pma_dr + ".operation", 2)
    cmds.connectAttr(right_dir_plug, pma_dr + ".input3D[0]", force=True)
    cmds.setAttr(pma_dr + ".input3D[1]", cur_r[0], cur_r[1], cur_r[2], type="double3")
    _tag_collision_node(pma_dr, role="rbf_dg", rbf_pose_id=pose_id)

    vp_dr2 = cmds.createNode("vectorProduct", name=prefix + "_dist2R", skipSelect=True)
    cmds.setAttr(vp_dr2 + ".operation", 1)
    cmds.connectAttr(pma_dr + ".output3D", vp_dr2 + ".input1", force=True)
    cmds.connectAttr(pma_dr + ".output3D", vp_dr2 + ".input2", force=True)
    _tag_collision_node(vp_dr2, role="rbf_dg", rbf_pose_id=pose_id)

    pma_sum = cmds.createNode("plusMinusAverage", name=prefix + "_dist2Sum", skipSelect=True)
    cmds.setAttr(pma_sum + ".operation", 1)
    cmds.connectAttr(vp_dl2 + ".outputX", pma_sum + ".input1D[0]", force=True)
    cmds.connectAttr(vp_dr2 + ".outputX", pma_sum + ".input1D[1]", force=True)
    _tag_collision_node(pma_sum, role="rbf_dg", rbf_pose_id=pose_id)

    md_exp_in = cmds.createNode("multiplyDivide", name=prefix + "_expArg", skipSelect=True)
    cmds.setAttr(md_exp_in + ".operation", 1)
    cmds.connectAttr(pma_sum + ".output1D", md_exp_in + ".input1X", force=True)
    cmds.setAttr(md_exp_in + ".input2X", neg_inv_2sigma2)
    _tag_collision_node(md_exp_in, role="rbf_dg", rbf_pose_id=pose_id)

    # exp(x) = e^x を multiplyDivide(operation=3: Power) で計算する
    md_gauss = cmds.createNode("multiplyDivide", name=prefix + "_gauss", skipSelect=True)
    cmds.setAttr(md_gauss + ".operation", 3)
    cmds.setAttr(md_gauss + ".input1X", math.e)
    cmds.connectAttr(md_exp_in + ".outputX", md_gauss + ".input2X", force=True)
    _tag_collision_node(md_gauss, role="rbf_dg", rbf_pose_id=pose_id)

    # smoothStep で微小裾野を 0.0 に切り落としつつ登録ポーズで厳密 1.0 に整形する
    _ss_rbf, rbf_ss_plug = _create_smoothstep_node(
        md_gauss + ".outputX",
        left_edge=0.08,
        right_edge=0.98,
        node_name=prefix + "_smoothStep",
        rbf_pose_id=pose_id,
    )

    # コントロールノードへ個別 RBF ウェイト属性を追加し enable と乗算する
    if not cmds.attributeQuery(pose_id, node=COLLISION_CTRL_NAME, exists=True):
        cmds.addAttr(COLLISION_CTRL_NAME, longName=pose_id, attributeType="double", min=0.0, max=1.0, defaultValue=1.0, keyable=True)

    md_en = cmds.createNode("multiplyDivide", name=prefix + "_enableGain", skipSelect=True)
    cmds.setAttr(md_en + ".operation", 1)
    cmds.connectAttr(COLLISION_CTRL_NAME + ".enable", md_en + ".input1X", force=True)
    cmds.connectAttr("{0}.{1}".format(COLLISION_CTRL_NAME, pose_id), md_en + ".input2X", force=True)
    _tag_collision_node(md_en, role="rbf_dg", rbf_pose_id=pose_id)

    md_final = cmds.createNode("multiplyDivide", name=prefix + "_weight", skipSelect=True)
    cmds.setAttr(md_final + ".operation", 1)
    cmds.connectAttr(rbf_ss_plug, md_final + ".input1X", force=True)
    cmds.connectAttr(md_en + ".outputX", md_final + ".input2X", force=True)
    _tag_collision_node(md_final, role="rbf_dg", rbf_pose_id=pose_id)

    # 調整された各ジョイントの RBF 用 blendMatrix へ空きターゲットスロットで追加接続する
    target_links = []
    for item in adjusted:
        bm = item["bm_node"]
        used_indices = cmds.getAttr(bm + ".target", multiIndices=True) or []
        next_idx = (max(used_indices) + 1) if used_indices else 0
        cmds.setAttr("{0}.target[{1}].targetMatrix".format(bm, next_idx), item["target_opm"], type="matrix")
        cmds.setAttr("{0}.target[{1}].useMatrix".format(bm, next_idx), True)
        cmds.connectAttr(md_final + ".outputX", "{0}.target[{1}].weight".format(bm, next_idx), force=True)
        target_links.append({
            "joint_short": item["joint_short"],
            "bm_node": bm,
            "target_index": int(next_idx),
        })

    pose_entry = {
        "pose_id": pose_id,
        "label": str(pose_name or safe_label),
        "sigma": float(sigma),
        "left_dir": list(cur_l),
        "right_dir": list(cur_r),
        "joint_count": len(adjusted),
        "target_links": target_links,
    }
    existing_poses.append(pose_entry)
    _save_rbf_corrective_poses(existing_poses)
    return pose_entry


def remove_rbf_corrective_pose(pose_id):
    """指定 ID の RBF 補正ポーズのターゲット接続と DG ノードのみをクリーン削除する。"""
    if not pose_id or not cmds.objExists(COLLISION_CTRL_NAME):
        return False
    poses = list_rbf_corrective_poses()
    target_entry = None
    remaining = []
    for p in poses:
        if p.get("pose_id") == pose_id:
            target_entry = p
        else:
            remaining.append(p)
    if target_entry is None:
        return False

    for link in (target_entry.get("target_links") or []):
        bm = link.get("bm_node")
        idx = link.get("target_index")
        if bm and cmds.objExists(bm) and idx is not None:
            w_plug = "{0}.target[{1}].weight".format(bm, idx)
            if cmds.objExists(w_plug):
                for src_p in (cmds.listConnections(w_plug, s=True, d=False, plugs=True) or []):
                    try:
                        cmds.disconnectAttr(src_p, w_plug)
                    except Exception:
                        pass
                try:
                    cmds.setAttr(w_plug, 0.0)
                except Exception:
                    pass
            try:
                cmds.setAttr("{0}.target[{1}].useMatrix".format(bm, idx), False)
            except Exception:
                pass

    # 該当 pose_id がタグ付けされた RBF 用 DG ノードを削除する
    for attr_path in (cmds.ls("*." + COLLISION_RBF_ID_ATTR, recursive=True) or []):
        node = attr_path.split(".")[0]
        if cmds.objExists(node) and _get_string_attr(node, COLLISION_RBF_ID_ATTR, "") == pose_id:
            try:
                cmds.delete(node)
            except Exception:
                pass

    if cmds.attributeQuery(pose_id, node=COLLISION_CTRL_NAME, exists=True):
        try:
            cmds.deleteAttr("{0}.{1}".format(COLLISION_CTRL_NAME, pose_id))
        except Exception:
            pass

    _save_rbf_corrective_poses(remaining)
    return True

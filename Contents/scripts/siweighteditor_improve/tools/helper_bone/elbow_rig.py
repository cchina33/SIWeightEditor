# -*- coding: utf-8 -*-
"""肘の補助ボーン配置・簡易コントローラー・駆動ノード（multDoubleLinear/unitConversion および poseInterpolator）構築コア。"""

import json
import math
import re

from maya import cmds
from maya.api import OpenMaya as om2
from maya.api import OpenMayaAnim as om2Anim

from ... import qt
from ...helpers.dag import get_visible_mesh_dag
from ...helpers.skin_weight import (
    DUST_EPS,
    clean_and_normalize_weight_vector,
    set_weights_without_norm_warning,
)
from . import weight_backup
from . import wire_controllers


HELPER_BONE_TAG_ATTR = "siwe_helperBone"
HELPER_PART_ATTR = "siwe_helperPart"
HELPER_SIDE_ATTR = "siwe_helperSide"
HELPER_ROLE_ATTR = "siwe_helperRole"
HELPER_VARIANT_ATTR = "siwe_helperVariant"
HELPER_RIG_ID_ATTR = "siwe_helperRigId"
HELPER_META_ATTR = "siwe_helperMeta"
HELPER_RBF_POSE_ID_ATTR = "siwe_helperRbfPoseId"

DRIVER_MODE_LINEAR = "linear"
DRIVER_MODE_RBF = "rbf"
SCALE_MODE_UNIFORM = "uniform"
SCALE_MODE_PUSH_AXIS = "push_axis"

_AXIS_INDEX = {"X": 0, "Y": 1, "Z": 2}
_INDEX_AXIS = {0: "X", 1: "Y", 2: "Z"}
_RESOLVED_MDL_NODE_TYPE = None


def _resolve_mult_dl_node_type():
    """Maya バージョンに応じて multDL（2026 以降）または multDoubleLinear（2025 以前）を自動選択する。"""
    global _RESOLVED_MDL_NODE_TYPE
    if _RESOLVED_MDL_NODE_TYPE is not None:
        return _RESOLVED_MDL_NODE_TYPE
    try:
        all_types = set(cmds.allNodeTypes() or [])
    except Exception:
        all_types = set()
    if "multDL" in all_types:
        _RESOLVED_MDL_NODE_TYPE = "multDL"
    elif "multDoubleLinear" in all_types:
        _RESOLVED_MDL_NODE_TYPE = "multDoubleLinear"
    else:
        _RESOLVED_MDL_NODE_TYPE = "multDoubleLinear"
    return _RESOLVED_MDL_NODE_TYPE


def _create_mult_dl_node(name):
    """バージョン互換（multDL / multDoubleLinear）の単精度スカラー乗算ノードを警告なしで作成する。"""
    return cmds.createNode(_resolve_mult_dl_node_type(), name=name, skipSelect=True)


from ...helpers.math_vector import (
    vec_add as _vec_add,
    vec_sub as _vec_sub,
    vec_scale as _vec_scale,
    vec_dot as _vec_dot,
    vec_cross as _vec_cross,
    vec_len as _vec_len,
)
from ...helpers.math_vector import vec_norm as _base_vec_norm


def _vec_norm(a, fallback=(0.0, 0.0, 1.0)):
    return _base_vec_norm(a, fallback=fallback, eps=1e-8)


def _world_matrix_om2(node_name):
    vals = cmds.xform(node_name, query=True, worldSpace=True, matrix=True)
    return om2.MMatrix(vals)


def _local_matrix_om2(node_name):
    vals = cmds.getAttr(node_name + ".matrix")
    return om2.MMatrix(vals)


def _get_offset_parent_matrix_om2(node_name):
    plug = node_name + ".offsetParentMatrix"
    if cmds.objExists(plug):
        try:
            return om2.MMatrix(cmds.getAttr(plug))
        except Exception:
            pass
    return om2.MMatrix()


def _mat_to_list16(mat):
    return [float(mat[i]) for i in range(16)]


def _transform_vector_by_mat(vec, mat):
    v = om2.MVector(float(vec[0]), float(vec[1]), float(vec[2])) * mat
    return (float(v.x), float(v.y), float(v.z))


def _set_string_attr(node, attr_name, text_val):
    if not cmds.attributeQuery(attr_name, node=node, exists=True):
        cmds.addAttr(node, longName=attr_name, dataType="string")
    cmds.setAttr(node + "." + attr_name, str(text_val), type="string")


def _get_string_attr(node, attr_name, default_val=""):
    if not cmds.objExists(node) or not cmds.attributeQuery(attr_name, node=node, exists=True):
        return default_val
    try:
        val = cmds.getAttr(node + "." + attr_name)
        return val if val is not None else default_val
    except Exception:
        return default_val


def _tag_helper_node(node, side, role, rig_id, variant="outer", rbf_pose_id=None):
    """補助ボーン関連ノードへ管理・識別用カスタム属性を付与する。"""
    if not node or not cmds.objExists(node):
        return
    if not cmds.attributeQuery(HELPER_BONE_TAG_ATTR, node=node, exists=True):
        cmds.addAttr(node, longName=HELPER_BONE_TAG_ATTR, attributeType="bool", defaultValue=True)
    cmds.setAttr(node + "." + HELPER_BONE_TAG_ATTR, True)
    _set_string_attr(node, HELPER_PART_ATTR, "elbow")
    _set_string_attr(node, HELPER_SIDE_ATTR, str(side or "left"))
    _set_string_attr(node, HELPER_ROLE_ATTR, str(role or "driver_dg"))
    _set_string_attr(node, HELPER_RIG_ID_ATTR, str(rig_id or "elbow_left"))
    _set_string_attr(node, HELPER_VARIANT_ATTR, str(variant or "outer"))
    if rbf_pose_id is not None:
        _set_string_attr(node, HELPER_RBF_POSE_ID_ATTR, str(rbf_pose_id))


def _ensure_helper_plugins(need_pose_interpolator=False):
    """行列・クォータニオン・poseInterpolator プラグインを必要に応じて自動ロードする。"""
    plugins = ["matrixNodes", "quatNodes"]
    if need_pose_interpolator:
        plugins.append("poseInterpolator")
    for p_name in plugins:
        try:
            if not cmds.pluginInfo(p_name, query=True, loaded=True):
                cmds.loadPlugin(p_name, quiet=True)
        except Exception:
            pass


def _short_name(path):
    return str(path or "").split("|")[-1]


def _extract_prefix_from_arm_joint(joint_name, side):
    """_LeftForeArm / _LeftArm 等からキャラクタープレフィックス（例：mia_）を抽出する。"""
    base = _short_name(joint_name).split(":")[-1]
    side_pat = r"(Left|L)" if side == "left" else r"(Right|R)"
    m = re.match(
        r"^(.*?)(?:[_\.\-]?)(" + side_pat + r")(?:[_\.\-]?)(ForeArm|LowerArm|LowArm|Elbow|Arm|UpperArm|UpArm|Shoulder)$",
        base,
        flags=re.IGNORECASE,
    )
    if m:
        raw_pre = m.group(1) or ""
        if raw_pre and not raw_pre.endswith("_"):
            return raw_pre + "_"
        return raw_pre
    return ""


def _unique_name(base_name):
    if not cmds.objExists(base_name):
        return base_name
    idx = 1
    while cmds.objExists("{0}_{1}".format(base_name, idx)):
        idx += 1
    return "{0}_{1}".format(base_name, idx)


def _match_arm_role(short_name):
    """ジョイント短縮名から (side, role, score) を判定する。該当しなければ (None, None, 0)。"""
    name = short_name.split(":")[-1]
    low = name.lower()

    # すでに作成した補助ボーン自身は除外する
    if "helper" in low or "siwe_" in low:
        return None, None, 0

    side = None
    if re.search(r"(^|[_\.\-])left($|[_\.\-]|[a-z])", low) or re.search(r"(^|[_\.\-])l[_\.\-]", low) or re.search(r"[_\.\-]l$", low):
        side = "left"
    elif re.search(r"(^|[_\.\-])right($|[_\.\-]|[a-z])", low) or re.search(r"(^|[_\.\-])r[_\.\-]", low) or re.search(r"[_\.\-]r$", low):
        side = "right"
    if side is None:
        return None, None, 0

    # 前腕（肘）を先に判定（ForeArm が Arm を含むため）
    if re.search(r"(forearm|fore_arm|lowerarm|lower_arm|lowarm|low_arm|elbow)(?:$|[_\.\-\d])", low):
        if "roll" in low or "twist" in low or "hand" in low:
            return None, None, 0
        score = 100 if "forearm" in low else 85
        return side, "forearm", score

    # 肩
    if re.search(r"(shoulder|clavicle)(?:$|[_\.\-\d])", low):
        if "roll" in low or "twist" in low:
            return None, None, 0
        score = 100 if "shoulder" in low else 85
        return side, "shoulder", score

    # 上腕
    if re.search(r"(upperarm|upper_arm|uparm|up_arm|(?:left|right|l|r)[_\.\-]?arm)(?:$|[_\.\-\d])", low):
        if "roll" in low or "twist" in low or "fore" in low:
            return None, None, 0
        score = 100 if re.search(r"(left|right)arm$", low) else 85
        return side, "arm", score

    return None, None, 0


def detect_arm_joint_chains():
    """シーン内ジョイントから左右の腕ボーン（Shoulder / Arm / ForeArm）を自動検出して返す。"""
    all_joints = cmds.ls(type="joint", long=True) or []
    # 作成した補助ボーンは候補リストから除外する
    user_joints = []
    for j in all_joints:
        if cmds.attributeQuery(HELPER_BONE_TAG_ATTR, node=j, exists=True):
            try:
                if cmds.getAttr(j + "." + HELPER_BONE_TAG_ATTR):
                    continue
            except Exception:
                pass
        user_joints.append(j)

    cands = {
        "left": {"shoulder": [], "arm": [], "forearm": []},
        "right": {"shoulder": [], "arm": [], "forearm": []},
    }
    for j in user_joints:
        side, role, score = _match_arm_role(_short_name(j))
        if side and role:
            cands[side][role].append((score, j))

    result = {"left": {}, "right": {}, "all_joints": sorted(user_joints)}
    for side in ("left", "right"):
        best_arm = None
        best_forearm = None
        best_shoulder = None
        best_pair_score = -1

        arm_list = cands[side]["arm"]
        fore_list = cands[side]["forearm"]
        sh_list = cands[side]["shoulder"]

        # 親子関係（arm -> forearm）を優先して最適ペアを選ぶ
        for a_sc, a_j in arm_list:
            for f_sc, f_j in fore_list:
                pair_sc = a_sc + f_sc
                f_parents = cmds.listRelatives(f_j, parent=True, fullPath=True) or []
                if f_parents and f_parents[0] == a_j:
                    pair_sc += 200
                elif a_j + "|" in f_j:
                    pair_sc += 120
                if pair_sc > best_pair_score:
                    best_pair_score = pair_sc
                    best_arm = a_j
                    best_forearm = f_j

        if best_arm is None and arm_list:
            arm_list.sort(key=lambda x: x[0], reverse=True)
            best_arm = arm_list[0][1]
        if best_forearm is None and fore_list:
            fore_list.sort(key=lambda x: x[0], reverse=True)
            best_forearm = fore_list[0][1]

        # ForeArm が見つかって Arm が未検出なら ForeArm の親ジョイントを補完する
        if best_forearm and not best_arm:
            ps = cmds.listRelatives(best_forearm, parent=True, type="joint", fullPath=True) or []
            if ps:
                best_arm = ps[0]

        # Shoulder は Arm の親ジョイントと一致する候補を最優先する
        if best_arm:
            arm_ps = cmds.listRelatives(best_arm, parent=True, type="joint", fullPath=True) or []
            if arm_ps and any(j == arm_ps[0] for _, j in sh_list):
                best_shoulder = arm_ps[0]
            elif sh_list:
                sh_list.sort(key=lambda x: x[0], reverse=True)
                best_shoulder = sh_list[0][1]
            elif arm_ps:
                best_shoulder = arm_ps[0]
        elif sh_list:
            sh_list.sort(key=lambda x: x[0], reverse=True)
            best_shoulder = sh_list[0][1]

        ref_j = best_forearm or best_arm or best_shoulder or ""
        result[side] = {
            "shoulder": best_shoulder or "",
            "arm": best_arm or "",
            "forearm": best_forearm or "",
            "prefix": _extract_prefix_from_arm_joint(ref_j, side) if ref_j else "",
            "valid": bool(best_arm and best_forearm),
        }

    return result


def _detect_bend_axis_from_keyframes(forearm_long, rest_rot_deg):
    """前腕ジョイントに既存キーフレームがある場合、0F からの最大回転変化軸と符号を実測する。"""
    best_axis = None
    best_sign = 1.0
    best_delta = 0.0
    for idx, ax in enumerate(("X", "Y", "Z")):
        plug = forearm_long + ".rotate" + ax
        try:
            times = cmds.keyframe(plug, query=True, timeChange=True) or []
            vals = cmds.keyframe(plug, query=True, valueChange=True) or []
        except Exception:
            times, vals = [], []
        if not vals:
            continue
        r0 = float(rest_rot_deg[idx])
        for v in vals:
            diff = float(v) - r0
            if abs(diff) > best_delta:
                best_delta = abs(diff)
                best_axis = ax
                best_sign = 1.0 if diff >= 0.0 else -1.0
    if best_axis is not None and best_delta >= 5.0:
        return best_axis, best_sign, best_delta
    return None, 1.0, 0.0


def _euler_to_quat_om2(rot_deg, rotate_order_idx):
    """度数オイラー角と rotateOrder インデックスから OpenMaya MQuaternion を生成する。"""
    er = om2.MEulerRotation(
        math.radians(float(rot_deg[0])),
        math.radians(float(rot_deg[1])),
        math.radians(float(rot_deg[2])),
        int(rotate_order_idx),
    )
    return er.asQuaternion()


def _compose_local_trs_matrix(translate_xyz, rotate_deg_xyz, scale_xyz, rotate_order_idx=0):
    """ローカル TRS（並進・オイラー回転・スケール）から 4x4 MMatrix を構築する。"""
    tm = om2.MTransformationMatrix()
    tm.setScale([float(scale_xyz[0]), float(scale_xyz[1]), float(scale_xyz[2])], om2.MSpace.kTransform)
    er = om2.MEulerRotation(
        math.radians(float(rotate_deg_xyz[0])),
        math.radians(float(rotate_deg_xyz[1])),
        math.radians(float(rotate_deg_xyz[2])),
        int(rotate_order_idx),
    )
    tm.setRotation(er)
    tm.setTranslation(
        om2.MVector(float(translate_xyz[0]), float(translate_xyz[1]), float(translate_xyz[2])),
        om2.MSpace.kTransform,
    )
    return tm.asMatrix()


def analyze_elbow_geometry(
    arm_joint,
    forearm_joint,
    shoulder_joint=None,
    bend_axis_override="auto",
    flip_direction=False,
):
    """0F（A ポーズ）における上腕・前腕配置とキーフレームから、主曲げ軸・肘外側方向・肘内側方向を解析する。"""
    arm_long = (cmds.ls(arm_joint, type="joint", long=True) or [arm_joint])[0]
    fore_long = (cmds.ls(forearm_joint, type="joint", long=True) or [forearm_joint])[0]

    pos_arm_w = tuple(float(v) for v in cmds.xform(arm_long, query=True, worldSpace=True, translation=True))
    pos_fore_w = tuple(float(v) for v in cmds.xform(fore_long, query=True, worldSpace=True, translation=True))
    arm_vec_w = _vec_sub(pos_fore_w, pos_arm_w)
    arm_len = max(1e-3, _vec_len(arm_vec_w))
    v_upper_w = _vec_norm(arm_vec_w, fallback=(1.0, 0.0, 0.0))

    # 手首（前腕の最初の子ジョイント）から前腕方向と前腕長を求める
    fore_children = cmds.listRelatives(fore_long, children=True, type="joint", fullPath=True) or []
    # 補助ボーンが紛れ込まないよう除外する
    fore_children = [
        c for c in fore_children
        if not (cmds.attributeQuery(HELPER_BONE_TAG_ATTR, node=c, exists=True) and cmds.getAttr(c + "." + HELPER_BONE_TAG_ATTR))
    ]
    hand_long = ""
    if fore_children:
        hand_long = fore_children[0]
        pos_hand_w = tuple(float(v) for v in cmds.xform(hand_long, query=True, worldSpace=True, translation=True))
        fore_vec_w = _vec_sub(pos_hand_w, pos_fore_w)
        fore_len = max(1e-3, _vec_len(fore_vec_w))
        v_lower_w = _vec_norm(fore_vec_w, fallback=v_upper_w)
    else:
        fore_len = max(1e-3, arm_len * 0.8)
        v_lower_w = v_upper_w
        pos_hand_w = _vec_add(pos_fore_w, _vec_scale(v_lower_w, fore_len))

    fore_wmat = _world_matrix_om2(fore_long)
    fore_inv_wmat = fore_wmat.inverse()
    arm_wmat = _world_matrix_om2(arm_long)
    arm_inv_wmat = arm_wmat.inverse()

    # 前腕ローカルでの骨長手軸（twist axis）を求める
    v_lower_fore = _vec_norm(_transform_vector_by_mat(v_lower_w, fore_inv_wmat), fallback=(1.0, 0.0, 0.0))
    twist_axis_idx = max(range(3), key=lambda i: abs(v_lower_fore[i]))

    rest_rot = cmds.getAttr(fore_long + ".rotate")[0]
    rest_rot_deg = (float(rest_rot[0]), float(rest_rot[1]), float(rest_rot[2]))
    rot_order_idx = int(cmds.getAttr(fore_long + ".rotateOrder"))

    # 主曲げ軸と符号、および 3D 幾何学ベースの肘外側（肘頭）・内側方向を判定する
    override = str(bend_axis_override or "auto").strip().upper()
    bend_axis = None
    bend_sign = 1.0
    source = "anatomical"

    # 0F における上腕・前腕配置から解剖学的な肘曲げヒンジ軸（ワールド空間）を求める
    hinge_w_geom = _vec_cross(v_upper_w, v_lower_w)
    if _vec_len(hinge_w_geom) > 0.15:
        hinge_w_geom = _vec_norm(hinge_w_geom)
        geom_source = "bindpose"
    else:
        # わずかな A ポーズの傾きで誤判定しないよう、肘は体前方 (+Z) へ曲がる解剖学基準へフォールバックする
        hinge_w_geom = _vec_cross(v_upper_w, (0.0, 0.0, 1.0))
        if _vec_len(hinge_w_geom) <= 1e-4:
            hinge_w_geom = (0.0, 1.0, 0.0)
        hinge_w_geom = _vec_norm(hinge_w_geom)
        geom_source = "anatomical"

    if override in ("X", "Y", "Z", "+X", "+Y", "+Z", "-X", "-Y", "-Z"):
        bend_sign = -1.0 if override.startswith("-") else 1.0
        bend_axis = override.lstrip("+-")
        source = "manual"
    else:
        # 大きなオイラー回転や左右非対称 rotateAxis による誤判定を防ぐため、0F 幾何学基準で主曲げ軸を統一する
        hinge_fore = _vec_norm(_transform_vector_by_mat(hinge_w_geom, fore_inv_wmat), fallback=(0.0, 1.0, 0.0))
        cand_axes = [i for i in range(3) if i != twist_axis_idx]
        best_i = max(cand_axes, key=lambda i: abs(hinge_fore[i]))
        bend_axis = _INDEX_AXIS[best_i]
        bend_sign = 1.0 if hinge_fore[best_i] >= 0.0 else -1.0
        source = geom_source

    if flip_direction:
        bend_sign = -bend_sign

    # 押し出し方向はオイラー軸誤差を避けるため、ワールド空間の体前後基準から安定算出する
    if source == "manual":
        axis_vec_fore = [0.0, 0.0, 0.0]
        axis_vec_fore[_AXIS_INDEX[bend_axis]] = bend_sign
        q_probe = om2.MQuaternion(math.radians(30.0), om2.MVector(axis_vec_fore[0], axis_vec_fore[1], axis_vec_fore[2]))
        probe_mat = q_probe.asMatrix()
        v_bent_fore = _vec_norm(_transform_vector_by_mat(v_lower_fore, probe_mat), fallback=v_lower_fore)
        in_dir_fore = _vec_norm(_vec_sub(v_bent_fore, v_lower_fore), fallback=(0.0, 0.0, 1.0))
        out_dir_fore = _vec_scale(in_dir_fore, -1.0)
        out_dir_w = _vec_norm(_transform_vector_by_mat(out_dir_fore, fore_wmat), fallback=(0.0, 0.0, -1.0))
        in_dir_w = _vec_scale(out_dir_w, -1.0)
    else:
        # 体前方 (+Z) を前腕骨軸へ直交投影した方向を肘内側、反対側（体後方 -Z）を肘外側（肘頭）とする
        fwd_w = (0.0, 0.0, 1.0)
        fwd_proj = _vec_dot(fwd_w, v_lower_w)
        fwd_perp = _vec_sub(fwd_w, _vec_scale(v_lower_w, fwd_proj))
        if _vec_len(fwd_perp) > 0.12:
            in_dir_w = _vec_norm(fwd_perp, fallback=fwd_w)
        else:
            alt_in = _vec_cross(hinge_w_geom, v_lower_w)
            if _vec_dot(alt_in, fwd_w) < 0.0:
                alt_in = _vec_scale(alt_in, -1.0)
            in_dir_w = _vec_norm(alt_in, fallback=fwd_w)
        if flip_direction:
            in_dir_w = _vec_scale(in_dir_w, -1.0)
        out_dir_w = _vec_scale(in_dir_w, -1.0)
        in_dir_fore = _vec_norm(_transform_vector_by_mat(in_dir_w, fore_inv_wmat), fallback=(0.0, 0.0, 1.0))
        out_dir_fore = _vec_scale(in_dir_fore, -1.0)

        # 算出された bend_sign が実際に前腕を内側 (in_dir_fore) へ回す符号になっているか整合確認する
        axis_vec_fore = [0.0, 0.0, 0.0]
        axis_vec_fore[_AXIS_INDEX[bend_axis]] = bend_sign
        q_chk = om2.MQuaternion(math.radians(20.0), om2.MVector(axis_vec_fore[0], axis_vec_fore[1], axis_vec_fore[2]))
        v_chk_fore = _vec_norm(_transform_vector_by_mat(v_lower_fore, q_chk.asMatrix()), fallback=v_lower_fore)
        d_chk = _vec_dot(_vec_sub(v_chk_fore, v_lower_fore), in_dir_fore)
        if d_chk < 0.0:
            bend_sign = -bend_sign

    out_dir_arm_local = _vec_norm(_transform_vector_by_mat(out_dir_w, arm_inv_wmat), fallback=(0.0, 0.0, -1.0))
    in_dir_arm_local = _vec_scale(out_dir_arm_local, -1.0)
    v_lower_arm_local = _vec_norm(_transform_vector_by_mat(v_lower_w, arm_inv_wmat), fallback=(1.0, 0.0, 0.0))

    # 重力下方向（ワールド -Y）および前腕軸に直交する下側径方向を算出する
    gravity_w = (0.0, -1.0, 0.0)
    lower_dir_w = gravity_w
    lower_dir_fore = _vec_norm(_transform_vector_by_mat(lower_dir_w, fore_inv_wmat), fallback=(0.0, -1.0, 0.0))
    lower_dir_arm_local = _vec_norm(_transform_vector_by_mat(lower_dir_w, arm_inv_wmat), fallback=(0.0, -1.0, 0.0))

    g_proj = _vec_dot(gravity_w, v_lower_w)
    g_perp = _vec_sub(gravity_w, _vec_scale(v_lower_w, g_proj))
    if _vec_len(g_perp) > 0.12:
        lower_radial_w = _vec_norm(g_perp, fallback=gravity_w)
    else:
        # 腕がほぼ真下向きに垂れている場合は、肘外側と前腕軸に直交する方向をフォールバックにする
        alt_v = _vec_cross(v_lower_w, out_dir_w)
        lower_radial_w = _vec_norm(alt_v, fallback=gravity_w)
    lower_radial_fore = _vec_norm(_transform_vector_by_mat(lower_radial_w, fore_inv_wmat), fallback=lower_dir_fore)

    return {
        "arm_long": arm_long,
        "forearm_long": fore_long,
        "hand_long": hand_long,
        "shoulder_long": (cmds.ls(shoulder_joint, type="joint", long=True) or [""])[0] if shoulder_joint else "",
        "bend_axis": bend_axis,
        "bend_sign": float(bend_sign),
        "twist_axis_idx": int(twist_axis_idx),
        "rest_rot_deg": rest_rot_deg,
        "rotate_order_idx": rot_order_idx,
        "arm_length": float(arm_len),
        "forearm_length": float(fore_len),
        "pos_arm_world": pos_arm_w,
        "pos_fore_world": pos_fore_w,
        "pos_hand_world": pos_hand_w,
        "v_upper_world": v_upper_w,
        "v_lower_world": v_lower_w,
        "v_lower_fore": v_lower_fore,
        "v_lower_arm_local": v_lower_arm_local,
        "out_dir_fore": out_dir_fore,
        "in_dir_fore": in_dir_fore,
        "lower_dir_fore": lower_dir_fore,
        "lower_radial_fore": lower_radial_fore,
        "out_dir_arm_local": out_dir_arm_local,
        "in_dir_arm_local": in_dir_arm_local,
        "lower_dir_arm_local": lower_dir_arm_local,
        "out_dir_world": out_dir_w,
        "in_dir_world": in_dir_w,
        "lower_dir_world": lower_dir_w,
        "lower_radial_world": lower_radial_w,
        "source": source,
    }


def _create_controller_curve(
    ctrl_name,
    variant,
    side,
    radius,
    shape_key=None,
    line_width=2.0,
    align_axis=1,
):
    """補助ジョイント操作用の NURBS ワイヤーコントローラー（rig101 準拠）を作成する。"""
    r = max(0.3, float(radius))
    default_shapes = {
        "outer": "hexagon",
        "lower": "square",
        "cuff": "circle",
        "inner": "rombus",
    }
    if not shape_key or (str(shape_key) == "hexagon" and variant != "outer"):
        resolved_shape = default_shapes.get(variant, "hexagon")
    else:
        resolved_shape = str(shape_key)

    # 複数コントローラーが重なって選択しづらくならないよう役割ごとにサイズ差を付ける
    scale_factors = {
        "outer": 1.0,
        "lower": 0.84,
        "cuff": 0.78,
        "inner": 0.72,
    }
    eff_scale = r * scale_factors.get(variant, 1.0)

    # 視認用のカラー設定（左：水色/緑/青/青緑、右：黄/淡橙/赤系/紫）
    if side == "left":
        color_map = {"outer": 18, "lower": 14, "cuff": 6, "inner": 28}
    else:
        color_map = {"outer": 17, "lower": 21, "cuff": 13, "inner": 9}
    color_idx = color_map.get(variant, 18 if side == "left" else 17)

    return wire_controllers.create_wire_controller(
        shape_key=resolved_shape,
        name=ctrl_name,
        scale=eff_scale,
        color_idx=color_idx,
        line_width=line_width,
        align_axis=align_axis,
    )


def _set_joint_display_color(joint_node, color_idx):
    """ジョイントのビューポート表示色を設定する（紫=9、赤=13、青=6 など）。"""
    if not joint_node or not cmds.objExists(joint_node):
        return
    try:
        cmds.setAttr(joint_node + ".overrideEnabled", True)
        cmds.setAttr(joint_node + ".overrideRGBColors", False)
        cmds.setAttr(joint_node + ".overrideColor", int(color_idx))
    except Exception:
        pass


def _build_bend_angle_clamp_plug(
    forearm_long,
    bend_axis,
    bend_sign,
    rest_rot_deg,
    side,
    variant,
    rig_id,
    node_prefix,
    v_lower_fore=None,
    v_rest_in_arm=None,
    max_bend_deg=120.0,
    return_axis=False,
):
    """3D 実曲げ角（angleBetween）または単軸差分から 0～max_bend_deg のクランプ出力プラグを構築して返す。"""
    bend_max = max(30.0, min(160.0, float(max_bend_deg)))
    axis_plug = None
    if v_lower_fore is not None and v_rest_in_arm is not None:
        vp_dir = cmds.createNode("vectorProduct", name=node_prefix + "_foreDir_vp", skipSelect=True)
        cmds.setAttr(vp_dir + ".operation", 3)
        cmds.setAttr(vp_dir + ".normalizeOutput", True)
        cmds.setAttr(vp_dir + ".input1", float(v_lower_fore[0]), float(v_lower_fore[1]), float(v_lower_fore[2]), type="double3")
        cmds.connectAttr(forearm_long + ".matrix", vp_dir + ".matrix", force=True)
        _tag_helper_node(vp_dir, side, "driver_dg", rig_id, variant)

        ab_node = cmds.createNode("angleBetween", name=node_prefix + "_bendAngle_ab", skipSelect=True)
        cmds.setAttr(ab_node + ".vector1", float(v_rest_in_arm[0]), float(v_rest_in_arm[1]), float(v_rest_in_arm[2]), type="double3")
        cmds.connectAttr(vp_dir + ".output", ab_node + ".vector2", force=True)
        _tag_helper_node(ab_node, side, "driver_dg", rig_id, variant)
        axis_plug = ab_node + ".axis"

        uc_deg = cmds.createNode("unitConversion", name=node_prefix + "_rad2Deg_uc", skipSelect=True)
        cmds.setAttr(uc_deg + ".conversionFactor", 180.0 / math.pi)
        cmds.connectAttr(ab_node + ".angle", uc_deg + ".input", force=True)
        _tag_helper_node(uc_deg, side, "driver_dg", rig_id, variant)

        clp_bend = cmds.createNode("clamp", name=node_prefix + "_bendClamp", skipSelect=True)
        cmds.setAttr(clp_bend + ".minR", 0.0)
        cmds.setAttr(clp_bend + ".maxR", bend_max)
        cmds.connectAttr(uc_deg + ".output", clp_bend + ".inputR", force=True)
        _tag_helper_node(clp_bend, side, "driver_dg", rig_id, variant)
    else:
        axis_idx = _AXIS_INDEX[bend_axis]
        rest_deg = float(rest_rot_deg[axis_idx])
        pma_rel = cmds.createNode("plusMinusAverage", name=node_prefix + "_relBend", skipSelect=True)
        cmds.setAttr(pma_rel + ".operation", 2)
        cmds.connectAttr(forearm_long + ".rotate" + bend_axis, pma_rel + ".input1D[0]", force=True)
        cmds.setAttr(pma_rel + ".input1D[1]", rest_deg)
        _tag_helper_node(pma_rel, side, "driver_dg", rig_id, variant)

        mdl_sign = _create_mult_dl_node(node_prefix + "_bendSign_mdl")
        cmds.connectAttr(pma_rel + ".output1D", mdl_sign + ".input1", force=True)
        cmds.setAttr(mdl_sign + ".input2", float(bend_sign))
        _tag_helper_node(mdl_sign, side, "driver_dg", rig_id, variant)

        clp_bend = cmds.createNode("clamp", name=node_prefix + "_bendClamp", skipSelect=True)
        cmds.setAttr(clp_bend + ".minR", 0.0)
        cmds.setAttr(clp_bend + ".maxR", bend_max)
        cmds.connectAttr(mdl_sign + ".output", clp_bend + ".inputR", force=True)
        _tag_helper_node(clp_bend, side, "driver_dg", rig_id, variant)

    if return_axis:
        return clp_bend + ".outputR", axis_plug
    return clp_bend + ".outputR"


def _split_matrix_rot_and_translate(mat):
    """4x4 MMatrix を、回転・スケール成分のみの行列（平行移動ゼロ）と平行移動のみの行列へ分離する。"""
    rot_mat = om2.MMatrix([
        float(mat[0]), float(mat[1]), float(mat[2]), 0.0,
        float(mat[4]), float(mat[5]), float(mat[6]), 0.0,
        float(mat[8]), float(mat[9]), float(mat[10]), 0.0,
        0.0, 0.0, 0.0, 1.0,
    ])
    tr_mat = om2.MMatrix([
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        float(mat[12]), float(mat[13]), float(mat[14]), 1.0,
    ])
    return rot_mat, tr_mat


def _build_align_frame_matrices(axis_dir):
    """指定方向ベクトルをローカル Y 軸へ一致させる直交行列 (R_align, R_align_inv) を返す。

    行ベクトル規約で (0, 1, 0) * R_align == unit(axis_dir)、
    かつ unit(axis_dir) * R_align_inv == (0, 1, 0) が成り立つ。
    """
    e1 = _vec_norm(axis_dir, fallback=(0.0, 1.0, 0.0))
    ref = (0.0, 0.0, 1.0) if abs(e1[2]) < 0.9 else (1.0, 0.0, 0.0)
    e0 = _vec_norm(_vec_cross(e1, ref), fallback=(1.0, 0.0, 0.0))
    e2 = _vec_norm(_vec_cross(e0, e1), fallback=(0.0, 0.0, 1.0))
    r_align = om2.MMatrix([
        e0[0], e0[1], e0[2], 0.0,
        e1[0], e1[1], e1[2], 0.0,
        e2[0], e2[1], e2[2], 0.0,
        0.0, 0.0, 0.0, 1.0,
    ])
    r_align_inv = om2.MMatrix([
        e0[0], e1[0], e2[0], 0.0,
        e0[1], e1[1], e2[1], 0.0,
        e0[2], e1[2], e2[2], 0.0,
        0.0, 0.0, 0.0, 1.0,
    ])
    return r_align, r_align_inv


def _compose_push_axis_scale_matrix(axis_dir, scale_val):
    """指定方向ベクトルに沿った 1 軸のみのスケール行列（直交方向は 1.0 倍）を返す。"""
    s = float(scale_val)
    if abs(s - 1.0) < 1e-8 or _vec_len(axis_dir) < 1e-8:
        return om2.MMatrix()
    r_align, r_align_inv = _build_align_frame_matrices(axis_dir)
    s_mat = om2.MMatrix([
        1.0, 0.0, 0.0, 0.0,
        0.0, s, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ])
    return r_align_inv * s_mat * r_align


def _build_two_stage_linear_driver(
    base_jnt_long,
    ctrl_long,
    forearm_long,
    base_pivot_mat,
    tip_rest_mat,
    bend_axis,
    bend_sign,
    rest_rot_deg,
    push_dir_fore,
    rot_follow_ratio,
    push_amount,
    scale_boost,
    side,
    variant,
    rig_id,
    node_prefix,
    v_lower_fore=None,
    v_rest_in_arm=None,
    max_bend_deg=120.0,
    parent_role="arm",
    scale_mode=SCALE_MODE_UNIFORM,
):
    """2 段構造（紫 Base の 3D 任意軸クォータニオン二等分回転 → 子 ctrl/赤 Tip の二等分方向スライド＋スケール）の線形駆動を構築する。"""
    _ensure_helper_plugins(need_pose_interpolator=False)

    cmds.addAttr(ctrl_long, longName="autoEnable", attributeType="double", min=0.0, max=1.0, defaultValue=1.0, keyable=True)
    cmds.addAttr(ctrl_long, longName="rotFollowRatio", attributeType="double", min=-1.5, max=1.5, defaultValue=float(rot_follow_ratio), keyable=True)
    cmds.addAttr(ctrl_long, longName="pushOutAmount", attributeType="double", min=-50.0, max=50.0, defaultValue=float(push_amount), keyable=True)
    cmds.addAttr(ctrl_long, longName="scaleBoost", attributeType="double", min=-0.8, max=1.5, defaultValue=float(scale_boost), keyable=True)

    bend_plug, axis_plug = _build_bend_angle_clamp_plug(
        forearm_long=forearm_long,
        bend_axis=bend_axis,
        bend_sign=bend_sign,
        rest_rot_deg=rest_rot_deg,
        side=side,
        variant=variant,
        rig_id=rig_id,
        node_prefix=node_prefix,
        v_lower_fore=v_lower_fore,
        v_rest_in_arm=v_rest_in_arm,
        max_bend_deg=max_bend_deg,
        return_axis=True,
    )

    mdl_en = _create_mult_dl_node(node_prefix + "_enable_mdl")
    cmds.connectAttr(bend_plug, mdl_en + ".input1", force=True)
    cmds.connectAttr(ctrl_long + ".autoEnable", mdl_en + ".input2", force=True)
    _tag_helper_node(mdl_en, side, "driver_dg", rig_id, variant)

    # ベースジョイント（紫）へ曲げ角 × 追従率の回転を接続する
    mdl_rot = _create_mult_dl_node(node_prefix + "_rotFollow_mdl")
    cmds.connectAttr(mdl_en + ".output", mdl_rot + ".input1", force=True)
    cmds.connectAttr(ctrl_long + ".rotFollowRatio", mdl_rot + ".input2", force=True)
    _tag_helper_node(mdl_rot, side, "driver_dg", rig_id, variant)

    if axis_plug is not None:
        # 3D 実曲げ軸（angleBetween.axis）とクォータニオンで多軸曲げ・誤軸判定に依存しない二等分回転を行う
        eff_axis_plug = axis_plug
        if str(parent_role).lower() == "forearm":
            # 親が前腕の場合は上腕空間の回転軸を前腕ローカル空間へ逆変換する
            vp_axis = cmds.createNode("vectorProduct", name=node_prefix + "_axisInFore_vp", skipSelect=True)
            cmds.setAttr(vp_axis + ".operation", 3)
            cmds.setAttr(vp_axis + ".normalizeOutput", True)
            cmds.connectAttr(axis_plug, vp_axis + ".input1", force=True)
            cmds.connectAttr(forearm_long + ".inverseMatrix", vp_axis + ".matrix", force=True)
            _tag_helper_node(vp_axis, side, "driver_dg", rig_id, variant)
            eff_axis_plug = vp_axis + ".output"

        uc_rot = cmds.createNode("unitConversion", name=node_prefix + "_rotDeg2Rad_uc", skipSelect=True)
        cmds.setAttr(uc_rot + ".conversionFactor", math.pi / 180.0)
        cmds.connectAttr(mdl_rot + ".output", uc_rot + ".input", force=True)
        _tag_helper_node(uc_rot, side, "driver_dg", rig_id, variant)

        aa2q = cmds.createNode("axisAngleToQuat", name=node_prefix + "_baseRotQuat", skipSelect=True)
        cmds.connectAttr(eff_axis_plug, aa2q + ".inputAxis", force=True)
        cmds.connectAttr(uc_rot + ".output", aa2q + ".inputAngle", force=True)
        _tag_helper_node(aa2q, side, "driver_dg", rig_id, variant)

        comp_base = cmds.createNode("composeMatrix", name=node_prefix + "_baseRotMat", skipSelect=True)
        cmds.setAttr(comp_base + ".useEulerRotation", False)
        cmds.connectAttr(aa2q + ".outputQuat", comp_base + ".inputQuat", force=True)
        _tag_helper_node(comp_base, side, "driver_dg", rig_id, variant)

        # 肘ピボット位置を保ったまま、親空間の回転軸で二等分回転（R0 * Q_bisector * T_pivot）を合成する
        pivot_rot_mat, pivot_tr_mat = _split_matrix_rot_and_translate(base_pivot_mat)
        mm_base = cmds.createNode("multMatrix", name=node_prefix + "_baseOpmMat", skipSelect=True)
        cmds.setAttr(mm_base + ".matrixIn[0]", _mat_to_list16(pivot_rot_mat), type="matrix")
        cmds.connectAttr(comp_base + ".outputMatrix", mm_base + ".matrixIn[1]", force=True)
        cmds.setAttr(mm_base + ".matrixIn[2]", _mat_to_list16(pivot_tr_mat), type="matrix")
        cmds.connectAttr(mm_base + ".matrixSum", base_jnt_long + ".offsetParentMatrix", force=True)
        _tag_helper_node(mm_base, side, "driver_dg", rig_id, variant)
    else:
        # 方向ベクトル未指定時の単軸フォールバック
        mdl_rot_signed = _create_mult_dl_node(node_prefix + "_rotSigned_mdl")
        cmds.connectAttr(mdl_rot + ".output", mdl_rot_signed + ".input1", force=True)
        cmds.setAttr(mdl_rot_signed + ".input2", float(bend_sign))
        _tag_helper_node(mdl_rot_signed, side, "driver_dg", rig_id, variant)

        uc_rot = cmds.createNode("unitConversion", name=node_prefix + "_rotDeg2Rad_uc", skipSelect=True)
        cmds.setAttr(uc_rot + ".conversionFactor", math.pi / 180.0)
        cmds.connectAttr(mdl_rot_signed + ".output", uc_rot + ".input", force=True)
        _tag_helper_node(uc_rot, side, "driver_dg", rig_id, variant)

        comp_base = cmds.createNode("composeMatrix", name=node_prefix + "_baseRotMat", skipSelect=True)
        cmds.setAttr(comp_base + ".useEulerRotation", True)
        cmds.connectAttr(uc_rot + ".output", comp_base + ".inputRotate" + bend_axis, force=True)
        _tag_helper_node(comp_base, side, "driver_dg", rig_id, variant)

        mm_base = cmds.createNode("multMatrix", name=node_prefix + "_baseOpmMat", skipSelect=True)
        cmds.connectAttr(comp_base + ".outputMatrix", mm_base + ".matrixIn[0]", force=True)
        cmds.setAttr(mm_base + ".matrixIn[1]", _mat_to_list16(base_pivot_mat), type="matrix")
        cmds.connectAttr(mm_base + ".matrixSum", base_jnt_long + ".offsetParentMatrix", force=True)
        _tag_helper_node(mm_base, side, "driver_dg", rig_id, variant)

    # 先端コントローラー（赤ジョイントの親）へ二等分軸方向のスライド押し出しとスケールを接続する
    uc_norm = cmds.createNode("unitConversion", name=node_prefix + "_bendNorm90_uc", skipSelect=True)
    cmds.setAttr(uc_norm + ".conversionFactor", 1.0 / 90.0)
    cmds.connectAttr(mdl_en + ".output", uc_norm + ".input", force=True)
    _tag_helper_node(uc_norm, side, "driver_dg", rig_id, variant)

    mdl_push_amp = _create_mult_dl_node(node_prefix + "_pushAmp_mdl")
    cmds.connectAttr(uc_norm + ".output", mdl_push_amp + ".input1", force=True)
    cmds.connectAttr(ctrl_long + ".pushOutAmount", mdl_push_amp + ".input2", force=True)
    _tag_helper_node(mdl_push_amp, side, "driver_dg", rig_id, variant)

    comp_tip = cmds.createNode("composeMatrix", name=node_prefix + "_tipSlideMat", skipSelect=True)
    cmds.setAttr(comp_tip + ".useEulerRotation", True)
    _tag_helper_node(comp_tip, side, "driver_dg", rig_id, variant)

    mdl_scl = _create_mult_dl_node(node_prefix + "_scaleBoost_mdl")
    cmds.connectAttr(uc_norm + ".output", mdl_scl + ".input1", force=True)
    cmds.connectAttr(ctrl_long + ".scaleBoost", mdl_scl + ".input2", force=True)
    _tag_helper_node(mdl_scl, side, "driver_dg", rig_id, variant)

    pma_scl = cmds.createNode("plusMinusAverage", name=node_prefix + "_scaleAdd", skipSelect=True)
    cmds.setAttr(pma_scl + ".operation", 1)
    cmds.setAttr(pma_scl + ".input1D[0]", 1.0)
    cmds.connectAttr(mdl_scl + ".output", pma_scl + ".input1D[1]", force=True)
    _tag_helper_node(pma_scl, side, "driver_dg", rig_id, variant)

    use_push_axis = (str(scale_mode or SCALE_MODE_UNIFORM).lower() == SCALE_MODE_PUSH_AXIS) and (_vec_len(push_dir_fore) > 1e-8)
    mm_tip = cmds.createNode("multMatrix", name=node_prefix + "_opmMat", skipSelect=True)
    if use_push_axis:
        # 押し出し方向を Y 軸へ揃えた座標系で scaleY と translateY のみを適用し、横幅の膨らみを防ぐ
        r_align, r_align_inv = _build_align_frame_matrices(push_dir_fore)
        cmds.connectAttr(mdl_push_amp + ".output", comp_tip + ".inputTranslateY", force=True)
        cmds.connectAttr(pma_scl + ".output1D", comp_tip + ".inputScaleY", force=True)
        cmds.setAttr(mm_tip + ".matrixIn[0]", _mat_to_list16(r_align_inv), type="matrix")
        cmds.connectAttr(comp_tip + ".outputMatrix", mm_tip + ".matrixIn[1]", force=True)
        cmds.setAttr(mm_tip + ".matrixIn[2]", _mat_to_list16(r_align), type="matrix")
        cmds.setAttr(mm_tip + ".matrixIn[3]", _mat_to_list16(tip_rest_mat), type="matrix")
    else:
        for ax_i, ax_ch in enumerate(("X", "Y", "Z")):
            mdl_p = _create_mult_dl_node("{0}_push{1}_mdl".format(node_prefix, ax_ch))
            cmds.connectAttr(mdl_push_amp + ".output", mdl_p + ".input1", force=True)
            cmds.setAttr(mdl_p + ".input2", float(push_dir_fore[ax_i]))
            cmds.connectAttr(mdl_p + ".output", comp_tip + ".inputTranslate" + ax_ch, force=True)
            _tag_helper_node(mdl_p, side, "driver_dg", rig_id, variant)

        for ax_ch in ("X", "Y", "Z"):
            cmds.connectAttr(pma_scl + ".output1D", comp_tip + ".inputScale" + ax_ch, force=True)

        cmds.connectAttr(comp_tip + ".outputMatrix", mm_tip + ".matrixIn[0]", force=True)
        cmds.setAttr(mm_tip + ".matrixIn[1]", _mat_to_list16(tip_rest_mat), type="matrix")
    cmds.connectAttr(mm_tip + ".matrixSum", ctrl_long + ".offsetParentMatrix", force=True)
    _tag_helper_node(mm_tip, side, "driver_dg", rig_id, variant)

    return {
        "driver_mode": DRIVER_MODE_LINEAR,
        "pose_interpolator": "",
        "blend_matrix": "",
        "base_blend_matrix": "",
        "opm_node": mm_tip,
    }


def _build_two_stage_rbf_driver(
    base_jnt_long,
    ctrl_long,
    pi_shape,
    base_pivot_mat,
    tip_rest_mat,
    bend_axis,
    bend_sign,
    push_dir_fore,
    rot_follow_ratio,
    push_amount,
    scale_boost,
    side,
    variant,
    rig_id,
    node_prefix,
    scale_mode=SCALE_MODE_UNIFORM,
):
    """2 段構造向けの poseInterpolator（RBF）駆動：紫 Base を二等分回転し、子 ctrl でスライド＋スケール補間する。"""
    cmds.addAttr(ctrl_long, longName="autoEnable", attributeType="double", min=0.0, max=1.0, defaultValue=1.0, keyable=True)

    bm_base = cmds.createNode("blendMatrix", name=node_prefix + "_baseRbfBlend", skipSelect=True)
    cmds.setAttr(bm_base + ".inputMatrix", _mat_to_list16(base_pivot_mat), type="matrix")
    cmds.connectAttr(bm_base + ".outputMatrix", base_jnt_long + ".offsetParentMatrix", force=True)
    _tag_helper_node(bm_base, side, "driver_dg", rig_id, variant)

    bm_tip = cmds.createNode("blendMatrix", name=node_prefix + "_rbfBlend", skipSelect=True)
    cmds.setAttr(bm_tip + ".inputMatrix", _mat_to_list16(tip_rest_mat), type="matrix")
    cmds.connectAttr(bm_tip + ".outputMatrix", ctrl_long + ".offsetParentMatrix", force=True)
    _tag_helper_node(bm_tip, side, "driver_dg", rig_id, variant)

    axis_idx = _AXIS_INDEX[bend_axis]
    preset_entries = []
    for p_idx, p_id, deg_val in ((1, "preset_bend_90", 90.0), (2, "preset_bend_120", 120.0)):
        ratio_90 = deg_val / 90.0
        rot_vec = [0.0, 0.0, 0.0]
        rot_vec[axis_idx] = bend_sign * deg_val * float(rot_follow_ratio)
        base_delta = _compose_local_trs_matrix((0.0, 0.0, 0.0), rot_vec, (1.0, 1.0, 1.0))
        base_target_opm = base_delta * base_pivot_mat

        _connect_pose_interpolator_target_to_ctrl(
            pi_shape=pi_shape,
            pose_idx=p_idx,
            bm_node=bm_base,
            bm_target_idx=p_idx - 1,
            target_opm_mat=base_target_opm,
            enable_plug=ctrl_long + ".autoEnable",
            side=side,
            variant=variant,
            rig_id=rig_id,
            node_prefix=node_prefix + "_base",
            rbf_pose_id=p_id,
        )

        tr_vec = _vec_scale(push_dir_fore, float(push_amount) * ratio_90)
        sc_val = max(0.2, 1.0 + float(scale_boost) * ratio_90)
        if str(scale_mode or SCALE_MODE_UNIFORM).lower() == SCALE_MODE_PUSH_AXIS:
            scl_mat = _compose_push_axis_scale_matrix(push_dir_fore, sc_val)
            tr_mat = _compose_local_trs_matrix(tr_vec, (0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
            tip_delta = scl_mat * tr_mat
        else:
            tip_delta = _compose_local_trs_matrix(tr_vec, (0.0, 0.0, 0.0), (sc_val, sc_val, sc_val))
        tip_target_opm = tip_delta * tip_rest_mat

        _connect_pose_interpolator_target_to_ctrl(
            pi_shape=pi_shape,
            pose_idx=p_idx,
            bm_node=bm_tip,
            bm_target_idx=p_idx - 1,
            target_opm_mat=tip_target_opm,
            enable_plug=ctrl_long + ".autoEnable",
            side=side,
            variant=variant,
            rig_id=rig_id,
            node_prefix=node_prefix,
            rbf_pose_id=p_id,
        )
        preset_entries.append({
            "pose_id": p_id,
            "label": "Bend {0} deg".format(int(deg_val)),
            "pose_index": int(p_idx),
            "target_index": int(p_idx - 1),
            "is_preset": True,
        })

    return {
        "driver_mode": DRIVER_MODE_RBF,
        "pose_interpolator": pi_shape,
        "blend_matrix": bm_tip,
        "base_blend_matrix": bm_base,
        "opm_node": bm_tip,
        "preset_entries": preset_entries,
    }


def _build_linear_driver_for_ctrl(
    ctrl_long,
    forearm_long,
    base_rest_mat,
    bend_axis,
    bend_sign,
    rest_rot_deg,
    push_dir_fore,
    rot_follow_ratio,
    push_amount,
    scale_boost,
    side,
    variant,
    rig_id,
    node_prefix,
    v_lower_fore=None,
    v_rest_in_arm=None,
    max_bend_deg=120.0,
    scale_mode=SCALE_MODE_UNIFORM,
):
    """angleBetween（3D 実曲げ角）と multDoubleLinear / unitConversion を用いたジンバルフリーな肘補助ボーン駆動ネットワークを構築する。"""
    # コントローラーに調整用カスタムアトリビュートを追加する
    cmds.addAttr(ctrl_long, longName="autoEnable", attributeType="double", min=0.0, max=1.0, defaultValue=1.0, keyable=True)
    cmds.addAttr(ctrl_long, longName="rotFollowRatio", attributeType="double", min=-1.5, max=1.5, defaultValue=float(rot_follow_ratio), keyable=True)
    cmds.addAttr(ctrl_long, longName="pushOutAmount", attributeType="double", min=-50.0, max=50.0, defaultValue=float(push_amount), keyable=True)
    cmds.addAttr(ctrl_long, longName="scaleBoost", attributeType="double", min=-0.8, max=1.5, defaultValue=float(scale_boost), keyable=True)

    bend_max = max(30.0, min(160.0, float(max_bend_deg)))

    if v_lower_fore is not None and v_rest_in_arm is not None:
        # 上腕空間での前腕ローカル方向ベクトル変化から、オイラー表現・rotateAxis に影響されない 3D 実曲げ角を求める
        vp_dir = cmds.createNode("vectorProduct", name=node_prefix + "_foreDir_vp", skipSelect=True)
        cmds.setAttr(vp_dir + ".operation", 3)  # Vector Matrix Product
        cmds.setAttr(vp_dir + ".normalizeOutput", True)
        cmds.setAttr(vp_dir + ".input1", float(v_lower_fore[0]), float(v_lower_fore[1]), float(v_lower_fore[2]), type="double3")
        cmds.connectAttr(forearm_long + ".matrix", vp_dir + ".matrix", force=True)
        _tag_helper_node(vp_dir, side, "driver_dg", rig_id, variant)

        ab_node = cmds.createNode("angleBetween", name=node_prefix + "_bendAngle_ab", skipSelect=True)
        cmds.setAttr(ab_node + ".vector1", float(v_rest_in_arm[0]), float(v_rest_in_arm[1]), float(v_rest_in_arm[2]), type="double3")
        cmds.connectAttr(vp_dir + ".output", ab_node + ".vector2", force=True)
        _tag_helper_node(ab_node, side, "driver_dg", rig_id, variant)

        # angleBetween.angle（内部ラジアン）を度数へ変換してから安全上限（既定 120°）でクランプする
        uc_deg = cmds.createNode("unitConversion", name=node_prefix + "_rad2Deg_uc", skipSelect=True)
        cmds.setAttr(uc_deg + ".conversionFactor", 180.0 / math.pi)
        cmds.connectAttr(ab_node + ".angle", uc_deg + ".input", force=True)
        _tag_helper_node(uc_deg, side, "driver_dg", rig_id, variant)

        clp_bend = cmds.createNode("clamp", name=node_prefix + "_bendClamp", skipSelect=True)
        cmds.setAttr(clp_bend + ".minR", 0.0)
        cmds.setAttr(clp_bend + ".maxR", bend_max)
        cmds.connectAttr(uc_deg + ".output", clp_bend + ".inputR", force=True)
        _tag_helper_node(clp_bend, side, "driver_dg", rig_id, variant)
    else:
        # 方向ベクトル未指定時のフォールバック（従来の単一軸差分計算）
        axis_idx = _AXIS_INDEX[bend_axis]
        rest_deg = float(rest_rot_deg[axis_idx])
        pma_rel = cmds.createNode("plusMinusAverage", name=node_prefix + "_relBend", skipSelect=True)
        cmds.setAttr(pma_rel + ".operation", 2)  # Subtract
        cmds.connectAttr(forearm_long + ".rotate" + bend_axis, pma_rel + ".input1D[0]", force=True)
        cmds.setAttr(pma_rel + ".input1D[1]", rest_deg)
        _tag_helper_node(pma_rel, side, "driver_dg", rig_id, variant)

        mdl_sign = _create_mult_dl_node(node_prefix + "_bendSign_mdl")
        cmds.connectAttr(pma_rel + ".output1D", mdl_sign + ".input1", force=True)
        cmds.setAttr(mdl_sign + ".input2", float(bend_sign))
        _tag_helper_node(mdl_sign, side, "driver_dg", rig_id, variant)

        clp_bend = cmds.createNode("clamp", name=node_prefix + "_bendClamp", skipSelect=True)
        cmds.setAttr(clp_bend + ".minR", 0.0)
        cmds.setAttr(clp_bend + ".maxR", bend_max)
        cmds.connectAttr(mdl_sign + ".output", clp_bend + ".inputR", force=True)
        _tag_helper_node(clp_bend, side, "driver_dg", rig_id, variant)

    # autoEnable（0～1）を multDoubleLinear / multDL で乗算する
    mdl_en = _create_mult_dl_node(node_prefix + "_enable_mdl")
    cmds.connectAttr(clp_bend + ".outputR", mdl_en + ".input1", force=True)
    cmds.connectAttr(ctrl_long + ".autoEnable", mdl_en + ".input2", force=True)
    _tag_helper_node(mdl_en, side, "driver_dg", rig_id, variant)

    # 回転追従量：有効曲げ角 * rotFollowRatio * bend_sign -> unitConversion(度→ラジアン) -> composeMatrix.inputRotate
    mdl_rot = _create_mult_dl_node(node_prefix + "_rotFollow_mdl")
    cmds.connectAttr(mdl_en + ".output", mdl_rot + ".input1", force=True)
    cmds.connectAttr(ctrl_long + ".rotFollowRatio", mdl_rot + ".input2", force=True)
    _tag_helper_node(mdl_rot, side, "driver_dg", rig_id, variant)

    mdl_rot_signed = _create_mult_dl_node(node_prefix + "_rotSigned_mdl")
    cmds.connectAttr(mdl_rot + ".output", mdl_rot_signed + ".input1", force=True)
    cmds.setAttr(mdl_rot_signed + ".input2", float(bend_sign))
    _tag_helper_node(mdl_rot_signed, side, "driver_dg", rig_id, variant)

    uc_rot = cmds.createNode("unitConversion", name=node_prefix + "_rotDeg2Rad_uc", skipSelect=True)
    cmds.setAttr(uc_rot + ".conversionFactor", math.pi / 180.0)
    cmds.connectAttr(mdl_rot_signed + ".output", uc_rot + ".input", force=True)
    _tag_helper_node(uc_rot, side, "driver_dg", rig_id, variant)

    # 90 度曲げで 1.0 となる正規化係数（unitConversion で 1/90 倍）
    uc_norm = cmds.createNode("unitConversion", name=node_prefix + "_bendNorm90_uc", skipSelect=True)
    cmds.setAttr(uc_norm + ".conversionFactor", 1.0 / 90.0)
    cmds.connectAttr(mdl_en + ".output", uc_norm + ".input", force=True)
    _tag_helper_node(uc_norm, side, "driver_dg", rig_id, variant)

    # 押し出し移動量：正規化係数 * pushOutAmount * push_dir_fore[X/Y/Z]
    mdl_push_amp = _create_mult_dl_node(node_prefix + "_pushAmp_mdl")
    cmds.connectAttr(uc_norm + ".output", mdl_push_amp + ".input1", force=True)
    cmds.connectAttr(ctrl_long + ".pushOutAmount", mdl_push_amp + ".input2", force=True)
    _tag_helper_node(mdl_push_amp, side, "driver_dg", rig_id, variant)

    comp_m = cmds.createNode("composeMatrix", name=node_prefix + "_deltaMat", skipSelect=True)
    cmds.setAttr(comp_m + ".useEulerRotation", True)
    cmds.connectAttr(uc_rot + ".output", comp_m + ".inputRotate" + bend_axis, force=True)
    _tag_helper_node(comp_m, side, "driver_dg", rig_id, variant)

    for ax_i, ax_ch in enumerate(("X", "Y", "Z")):
        mdl_p = _create_mult_dl_node("{0}_push{1}_mdl".format(node_prefix, ax_ch))
        cmds.connectAttr(mdl_push_amp + ".output", mdl_p + ".input1", force=True)
        cmds.setAttr(mdl_p + ".input2", float(push_dir_fore[ax_i]))
        cmds.connectAttr(mdl_p + ".output", comp_m + ".inputTranslate" + ax_ch, force=True)
        _tag_helper_node(mdl_p, side, "driver_dg", rig_id, variant)

    # ボリューム維持スケール補正：1.0 + (正規化係数 * scaleBoost)
    mdl_scl = _create_mult_dl_node(node_prefix + "_scaleBoost_mdl")
    cmds.connectAttr(uc_norm + ".output", mdl_scl + ".input1", force=True)
    cmds.connectAttr(ctrl_long + ".scaleBoost", mdl_scl + ".input2", force=True)
    _tag_helper_node(mdl_scl, side, "driver_dg", rig_id, variant)

    pma_scl = cmds.createNode("plusMinusAverage", name=node_prefix + "_scaleAdd", skipSelect=True)
    cmds.setAttr(pma_scl + ".operation", 1)
    cmds.setAttr(pma_scl + ".input1D[0]", 1.0)
    cmds.connectAttr(mdl_scl + ".output", pma_scl + ".input1D[1]", force=True)
    _tag_helper_node(pma_scl, side, "driver_dg", rig_id, variant)

    use_push_axis = (str(scale_mode or SCALE_MODE_UNIFORM).lower() == SCALE_MODE_PUSH_AXIS) and (_vec_len(push_dir_fore) > 1e-8)
    mm_opm = cmds.createNode("multMatrix", name=node_prefix + "_opmMat", skipSelect=True)
    if use_push_axis:
        r_align, r_align_inv = _build_align_frame_matrices(push_dir_fore)
        comp_s = cmds.createNode("composeMatrix", name=node_prefix + "_pushAxisScaleMat", skipSelect=True)
        cmds.connectAttr(pma_scl + ".output1D", comp_s + ".inputScaleY", force=True)
        _tag_helper_node(comp_s, side, "driver_dg", rig_id, variant)
        cmds.setAttr(mm_opm + ".matrixIn[0]", _mat_to_list16(r_align_inv), type="matrix")
        cmds.connectAttr(comp_s + ".outputMatrix", mm_opm + ".matrixIn[1]", force=True)
        cmds.setAttr(mm_opm + ".matrixIn[2]", _mat_to_list16(r_align), type="matrix")
        cmds.connectAttr(comp_m + ".outputMatrix", mm_opm + ".matrixIn[3]", force=True)
        cmds.setAttr(mm_opm + ".matrixIn[4]", _mat_to_list16(base_rest_mat), type="matrix")
    else:
        for ax_ch in ("X", "Y", "Z"):
            cmds.connectAttr(pma_scl + ".output1D", comp_m + ".inputScale" + ax_ch, force=True)

        # M_delta * M_base_rest -> ctrl.offsetParentMatrix（ctrl のローカル TRS は常にフリー）
        cmds.connectAttr(comp_m + ".outputMatrix", mm_opm + ".matrixIn[0]", force=True)
        cmds.setAttr(mm_opm + ".matrixIn[1]", _mat_to_list16(base_rest_mat), type="matrix")
    cmds.connectAttr(mm_opm + ".matrixSum", ctrl_long + ".offsetParentMatrix", force=True)
    _tag_helper_node(mm_opm, side, "driver_dg", rig_id, variant)

    return {
        "driver_mode": DRIVER_MODE_LINEAR,
        "pose_interpolator": "",
        "blend_matrix": "",
        "opm_node": mm_opm,
    }


def _create_elbow_pose_interpolator(forearm_long, arm_long, geo_info, side, rig_id, node_prefix):
    """Maya 標準 poseInterpolator（RBF ソルバー）ノードを作成し、0F ニュートラル＋90°/120° 初期ポーズを構成する。"""
    _ensure_helper_plugins(need_pose_interpolator=True)

    pi_xf = cmds.createNode("transform", name=_unique_name(node_prefix + "_poseInterp"), parent=arm_long, skipSelect=True)
    pi_shape = cmds.createNode("poseInterpolator", name=pi_xf + "Shape", parent=pi_xf, skipSelect=True)
    _tag_helper_node(pi_xf, side, "pose_interpolator", rig_id, "shared")
    _tag_helper_node(pi_shape, side, "pose_interpolator", rig_id, "shared")

    # ビューポート上で邪魔にならないよう非表示（ノード評価は常に有効）
    try:
        cmds.setAttr(pi_xf + ".visibility", False)
    except Exception:
        pass

    # ドライバー接続：前腕ローカル変換（arm 空間基準なので上腕や体の動きに無影響）
    cmds.connectAttr(forearm_long + ".matrix", pi_shape + ".driver[0].driverMatrix", force=True)
    cmds.connectAttr(forearm_long + ".jointOrient", pi_shape + ".driver[0].driverOrient", force=True)
    cmds.connectAttr(forearm_long + ".rotateAxis", pi_shape + ".driver[0].driverRotateAxis", force=True)
    cmds.connectAttr(forearm_long + ".rotateOrder", pi_shape + ".driver[0].driverRotateOrder", force=True)
    cmds.setAttr(pi_shape + ".driver[0].driverTwistAxis", int(geo_info["twist_axis_idx"]))

    # RBF ソルバー設定（ガウス補間・回転駆動）
    cmds.setAttr(pi_shape + ".interpolation", 1)  # Gaussian
    cmds.setAttr(pi_shape + ".regularization", 0.0)
    cmds.setAttr(pi_shape + ".outputSmoothing", 0.0)
    cmds.setAttr(pi_shape + ".enableRotation", True)
    cmds.setAttr(pi_shape + ".enableTranslation", False)

    rest_rot_deg = geo_info["rest_rot_deg"]
    rot_order_idx = int(geo_info["rotate_order_idx"])
    bend_axis = geo_info["bend_axis"]
    bend_sign = float(geo_info["bend_sign"])
    axis_idx = _AXIS_INDEX[bend_axis]

    # Pose 0: ニュートラル（0F A ポーズ基準）
    q0 = _euler_to_quat_om2(rest_rot_deg, rot_order_idx)
    cmds.setAttr(pi_shape + ".pose[0].poseName", "neutral", type="string")
    cmds.setAttr(pi_shape + ".pose[0].poseRotation[0]", [q0.x, q0.y, q0.z, q0.w], type="doubleArray")
    cmds.setAttr(pi_shape + ".pose[0].poseTranslation[0]", [0.0, 0.0, 0.0], type="doubleArray")
    cmds.setAttr(pi_shape + ".pose[0].poseType", 0)
    cmds.setAttr(pi_shape + ".pose[0].poseRotationFalloff", 180.0)
    cmds.setAttr(pi_shape + ".pose[0].poseFalloff", 1.0)
    cmds.setAttr(pi_shape + ".pose[0].isEnabled", True)
    cmds.setAttr(pi_shape + ".pose[0].isIndependent", False)

    # Pose 1 (90 度曲げ) & Pose 2 (120 度深曲げ) の初期プリセットポーズを登録する
    preset_specs = [
        (1, "bend_90", 90.0),
        (2, "bend_120", 120.0),
    ]
    for p_idx, p_name, deg_val in preset_specs:
        r_vec = list(rest_rot_deg)
        r_vec[axis_idx] = r_vec[axis_idx] + (bend_sign * deg_val)
        qp = _euler_to_quat_om2(r_vec, rot_order_idx)
        cmds.setAttr("{0}.pose[{1}].poseName".format(pi_shape, p_idx), p_name, type="string")
        cmds.setAttr("{0}.pose[{1}].poseRotation[0]".format(pi_shape, p_idx), [qp.x, qp.y, qp.z, qp.w], type="doubleArray")
        cmds.setAttr("{0}.pose[{1}].poseTranslation[0]".format(pi_shape, p_idx), [0.0, 0.0, 0.0], type="doubleArray")
        cmds.setAttr("{0}.pose[{1}].poseType".format(pi_shape, p_idx), 0)
        cmds.setAttr("{0}.pose[{1}].poseRotationFalloff".format(pi_shape, p_idx), 180.0)
        cmds.setAttr("{0}.pose[{1}].poseFalloff".format(pi_shape, p_idx), 1.0)
        cmds.setAttr("{0}.pose[{1}].isEnabled".format(pi_shape, p_idx), True)
        cmds.setAttr("{0}.pose[{1}].isIndependent".format(pi_shape, p_idx), False)

    return pi_xf, pi_shape


def _connect_pose_interpolator_target_to_ctrl(
    pi_shape,
    pose_idx,
    bm_node,
    bm_target_idx,
    target_opm_mat,
    enable_plug,
    side,
    variant,
    rig_id,
    node_prefix,
    rbf_pose_id=None,
):
    """poseInterpolator.output[pose_idx] を 0～1 クランプ＋autoEnable 乗算して blendMatrix.target へ接続する。"""
    clp = cmds.createNode("clamp", name="{0}_p{1}_clp".format(node_prefix, pose_idx), skipSelect=True)
    cmds.setAttr(clp + ".minR", 0.0)
    cmds.setAttr(clp + ".maxR", 1.0)
    cmds.connectAttr("{0}.output[{1}]".format(pi_shape, pose_idx), clp + ".inputR", force=True)
    _tag_helper_node(clp, side, "rbf_dg", rig_id, variant, rbf_pose_id=rbf_pose_id)

    mdl = _create_mult_dl_node("{0}_p{1}_en_mdl".format(node_prefix, pose_idx))
    cmds.connectAttr(clp + ".outputR", mdl + ".input1", force=True)
    cmds.connectAttr(enable_plug, mdl + ".input2", force=True)
    _tag_helper_node(mdl, side, "rbf_dg", rig_id, variant, rbf_pose_id=rbf_pose_id)

    cmds.setAttr("{0}.target[{1}].targetMatrix".format(bm_node, bm_target_idx), _mat_to_list16(target_opm_mat), type="matrix")
    cmds.setAttr("{0}.target[{1}].useMatrix".format(bm_node, bm_target_idx), True)
    cmds.connectAttr(mdl + ".output", "{0}.target[{1}].weight".format(bm_node, bm_target_idx), force=True)


def _build_rbf_driver_for_ctrl(
    ctrl_long,
    pi_shape,
    base_rest_mat,
    bend_axis,
    bend_sign,
    push_dir_fore,
    rot_follow_ratio,
    push_amount,
    scale_boost,
    side,
    variant,
    rig_id,
    node_prefix,
    scale_mode=SCALE_MODE_UNIFORM,
):
    """poseInterpolator（RBF ソルバー）出力で blendMatrix 経由の offsetParentMatrix 駆動を構築する。"""
    cmds.addAttr(ctrl_long, longName="autoEnable", attributeType="double", min=0.0, max=1.0, defaultValue=1.0, keyable=True)

    bm = cmds.createNode("blendMatrix", name=node_prefix + "_rbfBlend", skipSelect=True)
    cmds.setAttr(bm + ".inputMatrix", _mat_to_list16(base_rest_mat), type="matrix")
    cmds.connectAttr(bm + ".outputMatrix", ctrl_long + ".offsetParentMatrix", force=True)
    _tag_helper_node(bm, side, "driver_dg", rig_id, variant)

    # 初期プリセット（Pose 1: 90°曲げ、Pose 2: 120°深曲げ）の目標 offsetParentMatrix を構築接続する
    axis_idx = _AXIS_INDEX[bend_axis]
    preset_entries = []
    for p_idx, p_id, deg_val in ((1, "preset_bend_90", 90.0), (2, "preset_bend_120", 120.0)):
        ratio_90 = deg_val / 90.0
        rot_vec = [0.0, 0.0, 0.0]
        rot_vec[axis_idx] = bend_sign * deg_val * float(rot_follow_ratio)
        tr_vec = _vec_scale(push_dir_fore, float(push_amount) * ratio_90)
        sc_val = max(0.2, 1.0 + float(scale_boost) * ratio_90)
        if str(scale_mode or SCALE_MODE_UNIFORM).lower() == SCALE_MODE_PUSH_AXIS:
            scl_mat = _compose_push_axis_scale_matrix(push_dir_fore, sc_val)
            tr_mat = _compose_local_trs_matrix(tr_vec, rot_vec, (1.0, 1.0, 1.0))
            delta_mat = scl_mat * tr_mat
        else:
            delta_mat = _compose_local_trs_matrix(tr_vec, rot_vec, (sc_val, sc_val, sc_val))
        target_opm = delta_mat * base_rest_mat

        _connect_pose_interpolator_target_to_ctrl(
            pi_shape=pi_shape,
            pose_idx=p_idx,
            bm_node=bm,
            bm_target_idx=p_idx - 1,
            target_opm_mat=target_opm,
            enable_plug=ctrl_long + ".autoEnable",
            side=side,
            variant=variant,
            rig_id=rig_id,
            node_prefix=node_prefix,
            rbf_pose_id=p_id,
        )
        preset_entries.append({
            "pose_id": p_id,
            "label": "Bend {0} deg".format(int(deg_val)),
            "pose_index": int(p_idx),
            "target_index": int(p_idx - 1),
            "is_preset": True,
        })

    return {
        "driver_mode": DRIVER_MODE_RBF,
        "pose_interpolator": pi_shape,
        "blend_matrix": bm,
        "opm_node": bm,
        "preset_entries": preset_entries,
    }


def _find_skinned_meshes_for_joints(seed_joints):
    """指定ジョイント（または同一スケルトン）がバインドされているメッシュ transform の一覧を返す。"""
    valid_seeds = set()
    for j in (seed_joints or []):
        if j and cmds.objExists(j):
            valid_seeds.add((cmds.ls(j, long=True) or [j])[0])
    if not valid_seeds:
        return []

    meshes = []
    seen = set()
    for sc in (cmds.ls(type="skinCluster") or []):
        try:
            infs = cmds.skinCluster(sc, query=True, influence=True) or []
            inf_longs = set((cmds.ls(x, long=True) or [x])[0] for x in infs if cmds.objExists(x))
            if not (valid_seeds & inf_longs):
                continue
            geos = cmds.skinCluster(sc, query=True, geometry=True) or []
            for g in geos:
                if not cmds.objExists(g):
                    continue
                if cmds.nodeType(g) == "mesh":
                    ps = cmds.listRelatives(g, parent=True, fullPath=True) or []
                    if ps and ps[0] not in seen:
                        seen.add(ps[0])
                        meshes.append(ps[0])
                else:
                    gl = (cmds.ls(g, long=True) or [g])[0]
                    if gl not in seen:
                        seen.add(gl)
                        meshes.append(gl)
        except Exception:
            continue
    return meshes


def _get_skin_cluster_for_mesh(mesh_path):
    if not mesh_path or not cmds.objExists(mesh_path):
        return None
    shapes = cmds.listRelatives(mesh_path, shapes=True, noIntermediate=True, fullPath=True) or []
    targets = shapes if shapes else [mesh_path]
    for tgt in targets:
        hist = cmds.listHistory(tgt, pruneDagObjects=True) or []
        scs = cmds.ls(hist, type="skinCluster") or []
        if scs:
            return scs[0]
    return None


def bind_helper_bones_to_meshes(helper_joints, target_meshes=None, seed_joints=None):
    """補助ボーンを対象メッシュの skinCluster へウェイト 0 で既存ウェイト無傷のまま安全追加する。"""
    valid_helpers = []
    for h in (helper_joints or []):
        if h and cmds.objExists(h) and cmds.nodeType(h) == "joint":
            valid_helpers.append((cmds.ls(h, long=True) or [h])[0])
    if not valid_helpers:
        return {"added_pairs": 0, "meshes": []}

    if target_meshes:
        meshes = [(cmds.ls(m, long=True) or [m])[0] for m in target_meshes if m and cmds.objExists(m)]
    else:
        meshes = _find_skinned_meshes_for_joints(seed_joints or valid_helpers)

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    added_pairs = 0
    touched_meshes = []
    try:
        if abs(orig_frame - 0.0) > 1e-6:
            cmds.currentTime(0.0, edit=True)

        for mesh_p in meshes:
            sc = _get_skin_cluster_for_mesh(mesh_p)
            if not sc:
                continue
            cur_infs = cmds.skinCluster(sc, query=True, influence=True) or []
            cur_inf_longs = set((cmds.ls(x, long=True) or [x])[0] for x in cur_infs if cmds.objExists(x))
            mesh_added = False
            for hj in valid_helpers:
                if hj in cur_inf_longs:
                    continue
                try:
                    cmds.skinCluster(sc, edit=True, addInfluence=hj, weight=0.0, lockWeights=False)
                    added_pairs += 1
                    mesh_added = True
                except Exception as exc:
                    print("Helper bone addInfluence warning:", sc, hj, exc)
            if mesh_added:
                touched_meshes.append(mesh_p)

        if abs(orig_frame - 0.0) > 1e-6:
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
        "added_pairs": added_pairs,
        "meshes": touched_meshes,
    }


def find_helper_joints_for_skeleton(seed_joints):
    """指定スケルトン（seed_joints）と同一ルート階層に属する全 siwe_helperBone ジョイントのフルパス一覧を返す。"""
    roots = set()
    for j in (seed_joints or []):
        if not j or not cmds.objExists(j):
            continue
        long_p = (cmds.ls(j, long=True) or [j])[0]
        parts = [p for p in long_p.split("|") if p]
        if parts:
            roots.add("|" + parts[0])
    if not roots:
        return []

    found = []
    seen = set()
    for attr_p in (cmds.ls("*." + HELPER_BONE_TAG_ATTR, recursive=True) or []):
        node = attr_p.split(".")[0]
        if not cmds.objExists(node) or cmds.nodeType(node) != "joint":
            continue
        try:
            if not cmds.getAttr(attr_p):
                continue
        except Exception:
            continue
        if _get_string_attr(node, HELPER_ROLE_ATTR, "") != "helper_joint":
            continue
        long_n = (cmds.ls(node, long=True) or [node])[0]
        parts = [p for p in long_n.split("|") if p]
        if parts and ("|" + parts[0]) in roots and long_n not in seen:
            seen.add(long_n)
            found.append(long_n)
    return sorted(found)


def list_existing_elbow_rigs():
    """シーン内に構築済みの肘補助ボーンリグ一覧（メタ情報辞書リスト）を返す。"""
    rigs = []
    seen_ids = set()
    for attr_p in (cmds.ls("*." + HELPER_META_ATTR, recursive=True) or []):
        node = attr_p.split(".")[0]
        if not cmds.objExists(node):
            continue
        raw = _get_string_attr(node, HELPER_META_ATTR, "")
        if not raw:
            continue
        try:
            meta = json.loads(raw)
        except Exception:
            continue
        if not isinstance(meta, dict):
            continue
        rig_id = meta.get("rig_id") or ""
        if not rig_id or rig_id in seen_ids:
            continue
        seen_ids.add(rig_id)
        meta["meta_node"] = (cmds.ls(node, long=True) or [node])[0]
        rigs.append(meta)
    rigs.sort(key=lambda r: (0 if r.get("side") == "left" else 1, r.get("rig_id", "")))
    return rigs


def _save_rig_meta(meta):
    meta_node = meta.get("meta_node")
    if meta_node and cmds.objExists(meta_node):
        to_store = dict(meta)
        to_store.pop("meta_node", None)
        _set_string_attr(meta_node, HELPER_META_ATTR, json.dumps(to_store))


def _clear_rig_meta_attr(node):
    if node and cmds.objExists(node) and cmds.attributeQuery(HELPER_META_ATTR, node=node, exists=True):
        try:
            cmds.setAttr(node + "." + HELPER_META_ATTR, "", type="string")
        except Exception:
            pass


def _resolve_rig_stage(meta):
    """現在のシーン状態からリグの進行段階（joints_only / rig_ready / weighted）と詳細フラグを返す。"""
    items = list(meta.get("items") or [])
    helper_joints = []
    ctrls = []
    for it in items:
        hj = it.get("joint_long") or it.get("joint_short") or ""
        if hj and cmds.objExists(hj):
            helper_joints.append((cmds.ls(hj, long=True) or [hj])[0])
        cp = it.get("ctrl_long") or it.get("ctrl_short") or ""
        if cp and cmds.objExists(cp):
            ctrls.append((cmds.ls(cp, long=True) or [cp])[0])

    arm_l = meta.get("arm_long") or ""
    fore_l = meta.get("forearm_long") or ""
    seed_jnts = [j for j in (arm_l, fore_l) if j and cmds.objExists(j)]
    meshes = _find_skinned_meshes_for_joints(seed_jnts) if seed_jnts else []

    hj_set = set(helper_joints)
    in_skin = False
    for m in meshes:
        sc = _get_skin_cluster_for_mesh(m)
        if not sc:
            continue
        infs = cmds.skinCluster(sc, query=True, influence=True) or []
        inf_longs = set((cmds.ls(x, long=True) or [x])[0] for x in infs if cmds.objExists(x))
        if hj_set & inf_longs:
            in_skin = True
            break

    has_base_json = any(weight_backup.has_base_weight_backup(m) for m in meshes)
    has_helper_json = any(weight_backup.has_helper_weight_backup(m) for m in meshes)
    has_ctrls = bool(ctrls)
    if in_skin:
        stage = "weighted"
    elif has_ctrls:
        stage = "rig_ready"
    else:
        stage = "joints_only"

    return {
        "stage": stage,
        "has_joints": bool(helper_joints),
        "has_controllers": has_ctrls,
        "in_skin": in_skin,
        "has_base_json": has_base_json,
        "has_helper_json": has_helper_json,
        "helper_joints": helper_joints,
        "controllers": ctrls,
        "target_meshes": meshes,
    }


def get_elbow_rig_summary_status():
    """全肘補助リグの状態サマリ（ステップ進捗判定用）を返す。"""
    rigs = list_existing_elbow_rigs()
    if not rigs:
        return {
            "rig_count": 0,
            "has_joints": False,
            "has_controllers": False,
            "has_skin_cluster": False,
            "in_skin": False,
            "has_base_json": False,
            "has_helper_json": False,
            "target_meshes": [],
            "rigs": [],
        }

    has_joints = False
    has_ctrls = False
    in_skin = False
    has_base_json = False
    has_helper_json = False
    meshes = []
    seen_m = set()
    enriched = []
    for r in rigs:
        st = _resolve_rig_stage(r)
        has_joints = has_joints or st["has_joints"]
        has_ctrls = has_ctrls or st["has_controllers"]
        in_skin = in_skin or st["in_skin"]
        has_base_json = has_base_json or st["has_base_json"]
        has_helper_json = has_helper_json or st["has_helper_json"]
        for m in st["target_meshes"]:
            if m not in seen_m:
                seen_m.add(m)
                meshes.append(m)
        row = dict(r)
        row["status"] = st
        enriched.append(row)

    has_skin_cluster = any(bool(_get_skin_cluster_for_mesh(m)) for m in meshes)
    return {
        "rig_count": len(rigs),
        "has_joints": has_joints,
        "has_controllers": has_ctrls,
        "has_skin_cluster": has_skin_cluster,
        "in_skin": in_skin,
        "has_base_json": has_base_json,
        "has_helper_json": has_helper_json,
        "target_meshes": meshes,
        "rigs": enriched,
    }


def _detach_controllers_and_drivers_for_rig(rig_id, arm_long, parent_map=None):
    """補助ジョイントとスキンウェイトを保持したまま、既存コントローラーと駆動ノードだけを取り外し、退避先マップを返す。"""
    tagged_nodes = []
    for attr_p in (cmds.ls("*." + HELPER_BONE_TAG_ATTR, recursive=True) or []):
        node = attr_p.split(".")[0]
        if not cmds.objExists(node):
            continue
        try:
            if not cmds.getAttr(attr_p):
                continue
        except Exception:
            continue
        if _get_string_attr(node, HELPER_PART_ATTR, "") != "elbow":
            continue
        if _get_string_attr(node, HELPER_RIG_ID_ATTR, "") != rig_id:
            continue
        tagged_nodes.append(node)

    ctrls = []
    base_joints = []
    other_nodes = []
    for n in tagged_nodes:
        role = _get_string_attr(n, HELPER_ROLE_ATTR, "")
        if role == "ctrl":
            ctrls.append((cmds.ls(n, long=True) or [n])[0])
        elif role == "helper_base":
            base_joints.append((cmds.ls(n, long=True) or [n])[0])
        elif role != "helper_joint":
            other_nodes.append(n)

    # 既存コントローラー配下の補助ジョイントを所定の親（2 段構造時は Base ジョイント）直下へ一時退避する
    reparented_map = {}
    p_map = parent_map or {}
    base_by_variant = {}
    for bj in base_joints:
        if cmds.objExists(bj):
            vk_b = _get_string_attr(bj, HELPER_VARIANT_ATTR, "")
            if vk_b:
                base_by_variant[vk_b] = bj

    for c in ctrls:
        if not cmds.objExists(c):
            continue
        children = cmds.listRelatives(c, children=True, type="joint", fullPath=True) or []
        for ch in children:
            if cmds.objExists(ch) and _get_string_attr(ch, HELPER_ROLE_ATTR, "") == "helper_joint":
                old_long = ch
                old_short = _short_name(ch)
                var_k = _get_string_attr(ch, HELPER_VARIANT_ATTR, "")
                dest_parent = base_by_variant.get(var_k) or p_map.get(var_k) or arm_long
                try:
                    _clear_rig_meta_attr(c)
                    if dest_parent and cmds.objExists(dest_parent):
                        new_node = cmds.parent(ch, dest_parent)[0]
                    else:
                        new_node = cmds.parent(ch, world=True)[0]
                    new_long = (cmds.ls(new_node, long=True) or [new_node])[0]
                    reparented_map[old_long] = new_long
                    reparented_map[old_short] = new_long
                    if var_k:
                        reparented_map["__variant__:" + var_k] = new_long
                except Exception:
                    pass

    # Base ジョイントへの offsetParentMatrix 駆動接続を解除してから駆動 DG ノードを削除する
    for bj in base_joints:
        if cmds.objExists(bj):
            opm_plug = bj + ".offsetParentMatrix"
            for src_p in (cmds.listConnections(opm_plug, source=True, destination=False, plugs=True) or []):
                try:
                    cmds.disconnectAttr(src_p, opm_plug)
                except Exception:
                    pass

    for n in other_nodes:
        if cmds.objExists(n):
            try:
                cmds.delete(n)
            except Exception:
                pass

    for c in sorted(ctrls, key=lambda p: p.count("|"), reverse=True):
        if cmds.objExists(c):
            try:
                cmds.delete(c)
            except Exception:
                pass

    return reparented_map


def remove_elbow_helper_rig(
    rig_id=None,
    remove_from_skin=True,
    restore_original_frame=True,
    restore_base_weights=True,
):
    """構築済みの肘補助ジョイント・コントローラー・駆動ノードを解除する（任意で導入前ウェイトを復元）。"""
    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    tagged_nodes = []
    for attr_p in (cmds.ls("*." + HELPER_BONE_TAG_ATTR, recursive=True) or []):
        node = attr_p.split(".")[0]
        if not cmds.objExists(node):
            continue
        try:
            if not cmds.getAttr(attr_p):
                continue
        except Exception:
            continue
        if _get_string_attr(node, HELPER_PART_ATTR, "") != "elbow":
            continue
        if rig_id and _get_string_attr(node, HELPER_RIG_ID_ATTR, "") != rig_id:
            continue
        tagged_nodes.append(node)

    if not tagged_nodes:
        return {"removed_nodes": 0, "removed_joints": 0, "restored_meshes": []}

    removed_nodes = 0
    removed_joints = 0
    restored_meshes = []
    restore_warnings = []
    try:
        if abs(orig_frame - 0.0) > 1e-6:
            with qt.suspend_undo():
                cmds.currentTime(0.0, edit=True)

        helper_joints = []
        base_joints = []
        ctrls = []
        other_nodes = []
        for n in tagged_nodes:
            if not cmds.objExists(n):
                continue
            role = _get_string_attr(n, HELPER_ROLE_ATTR, "")
            if role == "helper_joint":
                helper_joints.append((cmds.ls(n, long=True) or [n])[0])
            elif role == "helper_base":
                base_joints.append((cmds.ls(n, long=True) or [n])[0])
            elif role == "ctrl":
                ctrls.append((cmds.ls(n, long=True) or [n])[0])
            else:
                other_nodes.append(n)

        # スキンクラスタ解除の前に、専用ベースライン JSON があれば導入前ウェイトを復元する
        if restore_base_weights and helper_joints:
            hj_set = set(helper_joints)
            touched_meshes = _find_skinned_meshes_for_joints(helper_joints)
            for mesh_p in touched_meshes:
                if not weight_backup.has_base_weight_backup(mesh_p):
                    continue
                try:
                    weight_backup.restore_base_weights_before_helper(
                        mesh_p,
                        remove_helper_influences=False,
                        helper_joints=list(hj_set),
                    )
                    restored_meshes.append(mesh_p)
                except Exception as exc:
                    restore_warnings.append(str(exc))

        # スキンクラスタから補助ジョイントを安全に解除する
        if remove_from_skin and helper_joints:
            hj_set = set(helper_joints)
            for sc in (cmds.ls(type="skinCluster") or []):
                try:
                    infs = cmds.skinCluster(sc, query=True, influence=True) or []
                    for inf in infs:
                        inf_l = (cmds.ls(inf, long=True) or [inf])[0]
                        if inf_l in hj_set:
                            try:
                                cmds.skinCluster(sc, edit=True, removeInfluence=inf_l)
                            except Exception:
                                pass
                except Exception:
                    continue

        # 駆動 DG ノード・poseInterpolator を削除する
        for n in other_nodes:
            if cmds.objExists(n):
                try:
                    cmds.delete(n)
                    removed_nodes += 1
                except Exception:
                    pass

        # 補助ジョイントを削除する
        for hj in sorted(helper_joints, key=lambda p: p.count("|"), reverse=True):
            if cmds.objExists(hj):
                try:
                    cmds.delete(hj)
                    removed_joints += 1
                    removed_nodes += 1
                except Exception:
                    pass

        # コントローラーとベースジョイントを削除する
        for c in sorted(ctrls + base_joints, key=lambda p: p.count("|"), reverse=True):
            if cmds.objExists(c):
                try:
                    cmds.delete(c)
                    removed_nodes += 1
                except Exception:
                    pass

        if restore_original_frame and abs(orig_frame - 0.0) > 1e-6:
            try:
                with qt.suspend_undo():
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
        "removed_nodes": removed_nodes,
        "removed_joints": removed_joints,
        "restored_meshes": restored_meshes,
        "restore_warnings": restore_warnings,
    }


def create_elbow_helper_joints(
    arm_joint,
    forearm_joint,
    shoulder_joint=None,
    side="left",
    include_outer=True,
    include_lower=True,
    include_cuff=True,
    include_inner=False,
    rig_style="two_stage",
    surface_offset_ratio=0.18,
    parent_mode="arm",
    cuff_pos_ratio=0.80,
    rot_follow_ratio=0.5,
    lower_rot_follow_ratio=0.10,
    push_out_ratio=0.10,
    push_lower_ratio=0.08,
    push_in_ratio=0.06,
    scale_boost=0.06,
    lower_scale_boost=0.12,
    bend_axis_override="auto",
    flip_direction=False,
    replace_existing=True,
    restore_original_frame=True,
):
    """ステップ実行用：0F（A ポーズ）基準で肘・袖用の補助ジョイント（2 段構造：紫ベース＋赤先端／従来 1 段構造）を作成する。"""
    if not arm_joint or not cmds.objExists(arm_joint) or cmds.nodeType(arm_joint) != "joint":
        raise RuntimeError(u"上腕ジョイント（Arm）が見つかりません。")
    if not forearm_joint or not cmds.objExists(forearm_joint) or cmds.nodeType(forearm_joint) != "joint":
        raise RuntimeError(u"前腕ジョイント（ForeArm）が見つかりません。")
    if arm_joint == forearm_joint:
        raise RuntimeError(u"上腕ジョイントと前腕ジョイントには異なるジョイントを指定してください。")
    if not any((include_outer, include_lower, include_cuff, include_inner)):
        raise RuntimeError(u"作成する補助ジョイントを少なくとも 1 種類選択してください。")

    side_norm = "right" if str(side).lower().startswith("r") else "left"
    rig_id = "elbow_{0}".format(side_norm)
    style_norm = "single" if str(rig_style or "two_stage").lower() == "single" else "two_stage"
    surf_off = max(0.02, min(0.45, float(surface_offset_ratio)))
    p_mode = "forearm" if str(parent_mode or "arm").lower() == "forearm" else "arm"
    cuff_ratio = max(0.50, min(0.98, float(cuff_pos_ratio)))

    arm_long = (cmds.ls(arm_joint, type="joint", long=True) or [arm_joint])[0]
    fore_long = (cmds.ls(forearm_joint, type="joint", long=True) or [forearm_joint])[0]

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    try:
        if abs(orig_frame - 0.0) > 1e-6:
            with qt.suspend_undo():
                cmds.currentTime(0.0, edit=True)

        if replace_existing:
            remove_elbow_helper_rig(
                rig_id=rig_id,
                remove_from_skin=True,
                restore_original_frame=False,
                restore_base_weights=True,
            )
            arm_long = (cmds.ls(arm_joint, type="joint", long=True) or [arm_long])[0]
            fore_long = (cmds.ls(forearm_joint, type="joint", long=True) or [fore_long])[0]

        geo = analyze_elbow_geometry(
            arm_joint=arm_long,
            forearm_joint=fore_long,
            shoulder_joint=shoulder_joint,
            bend_axis_override=bend_axis_override,
            flip_direction=flip_direction,
        )

        prefix = _extract_prefix_from_arm_joint(fore_long, side_norm)
        side_cap = "Left" if side_norm == "left" else "Right"
        arm_len = geo["arm_length"]
        fore_len = geo["forearm_length"]
        tip_radius = max(0.15, arm_len * 0.045)
        base_radius = max(0.20, arm_len * 0.065)

        arm_inv_wmat = _world_matrix_om2(arm_long).inverse()
        fore_in_arm_mat = _world_matrix_om2(fore_long) * arm_inv_wmat

        # 従来 1 段構造と 2 段構造（記事準拠：袖表面へオフセット）で初期オフセットを調整する
        eff_surf = surf_off if style_norm == "two_stage" else min(surf_off, 0.04)

        variants = []
        if include_outer:
            variants.append({
                "variant": "outer",
                "joint_name": "{0}{1}ElbowHelper".format(prefix, side_cap),
                "parent_role": p_mode,
                "is_driven": True,
                "use_two_stage": (style_norm == "two_stage"),
                "init_offset_fore": _vec_scale(geo["out_dir_fore"], arm_len * eff_surf),
                "push_dir_fore": geo["out_dir_fore"],
                "rot_ratio": float(rot_follow_ratio),
                "push_amount": arm_len * float(push_out_ratio),
                "scale_boost": float(scale_boost),
            })
        if include_inner:
            variants.append({
                "variant": "inner",
                "joint_name": "{0}{1}ElbowInHelper".format(prefix, side_cap),
                "parent_role": p_mode,
                "is_driven": True,
                "use_two_stage": (style_norm == "two_stage"),
                "init_offset_fore": _vec_scale(geo["in_dir_fore"], arm_len * eff_surf),
                "push_dir_fore": geo["in_dir_fore"],
                "rot_ratio": float(rot_follow_ratio),
                "push_amount": arm_len * float(push_in_ratio),
                "scale_boost": float(scale_boost) * 0.5,
            })
        if include_lower:
            lower_off_fore = _vec_add(
                _vec_scale(geo["lower_radial_fore"], arm_len * max(0.04, eff_surf * 0.85)),
                _vec_scale(geo["v_lower_fore"], fore_len * 0.12),
            )
            variants.append({
                "variant": "lower",
                "joint_name": "{0}{1}ElbowLowerHelper".format(prefix, side_cap),
                "parent_role": p_mode,
                "is_driven": True,
                "use_two_stage": (style_norm == "two_stage"),
                "init_offset_fore": lower_off_fore,
                "push_dir_fore": geo["lower_dir_fore"],
                "rot_ratio": float(lower_rot_follow_ratio),
                "push_amount": arm_len * float(push_lower_ratio),
                "scale_boost": float(lower_scale_boost),
            })
        if include_cuff:
            cuff_off_fore = _vec_scale(geo["v_lower_fore"], fore_len * cuff_ratio)
            variants.append({
                "variant": "cuff",
                "joint_name": "{0}{1}CuffHelper".format(prefix, side_cap),
                "parent_role": "forearm",
                "is_driven": False,
                "use_two_stage": False,
                "init_offset_fore": cuff_off_fore,
                "push_dir_fore": (0.0, 0.0, 0.0),
                "rot_ratio": 0.0,
                "push_amount": 0.0,
                "scale_boost": 0.0,
            })

        built_items = []
        created_helpers = []
        for spec in variants:
            var_key = spec["variant"]
            j_base_name = _unique_name(spec["joint_name"])
            parent_role = spec["parent_role"]
            parent_long = fore_long if parent_role == "forearm" else arm_long
            use_two_stage = bool(spec["use_two_stage"])

            off_v = spec["init_offset_fore"]
            off_mat = _compose_local_trs_matrix(off_v, (0.0, 0.0, 0.0), (1.0, 1.0, 1.0))

            base_jnt_long = ""
            base_pivot_mat_list = []

            if use_two_stage:
                # 紫ベースジョイント（肘中心・50% 二等分回転ピボット）を作成し、その子へ赤先端ジョイントを配置する
                base_pivot_mat = om2.MMatrix() if parent_role == "forearm" else fore_in_arm_mat
                base_pivot_mat_list = _mat_to_list16(base_pivot_mat)
                base_name = _unique_name(spec["joint_name"] + "Base")

                with qt.suspend_undo():
                    cmds.select(clear=True)
                bj = cmds.joint(name=base_name, position=(0.0, 0.0, 0.0))
                bj_parented = cmds.parent(bj, parent_long)[0]
                base_jnt_long = (cmds.ls(bj_parented, long=True) or [bj_parented])[0]
                cmds.setAttr(base_jnt_long + ".translate", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(base_jnt_long + ".rotate", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(base_jnt_long + ".jointOrient", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(base_jnt_long + ".offsetParentMatrix", base_pivot_mat_list, type="matrix")
                try:
                    cmds.setAttr(base_jnt_long + ".radius", base_radius)
                except Exception:
                    pass
                _set_joint_display_color(base_jnt_long, 9)  # 紫（記事準拠）
                _tag_helper_node(base_jnt_long, side_norm, "helper_base", rig_id, var_key)

                # 先端（スキニング用・赤）はベース直下に袖表面オフセットで配置する
                tip_rest_mat = off_mat
                with qt.suspend_undo():
                    cmds.select(clear=True)
                hj = cmds.joint(name=j_base_name, position=(0.0, 0.0, 0.0))
                hj_parented = cmds.parent(hj, base_jnt_long)[0]
                hj_long = (cmds.ls(hj_parented, long=True) or [hj_parented])[0]
                cmds.setAttr(hj_long + ".translate", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(hj_long + ".rotate", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(hj_long + ".jointOrient", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(hj_long + ".offsetParentMatrix", _mat_to_list16(tip_rest_mat), type="matrix")
                try:
                    cmds.setAttr(hj_long + ".radius", tip_radius)
                except Exception:
                    pass
                _set_joint_display_color(hj_long, 13)  # 赤（記事準拠）
                _tag_helper_node(hj_long, side_norm, "helper_joint", rig_id, var_key)
                base_rest_mat = tip_rest_mat
            else:
                base_rest_mat = off_mat if parent_role == "forearm" else (off_mat * fore_in_arm_mat)
                with qt.suspend_undo():
                    cmds.select(clear=True)
                hj = cmds.joint(name=j_base_name, position=(0.0, 0.0, 0.0))
                hj_parented = cmds.parent(hj, parent_long)[0]
                hj_long = (cmds.ls(hj_parented, long=True) or [hj_parented])[0]
                cmds.setAttr(hj_long + ".translate", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(hj_long + ".rotate", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(hj_long + ".jointOrient", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(hj_long + ".offsetParentMatrix", _mat_to_list16(base_rest_mat), type="matrix")
                try:
                    cmds.setAttr(hj_long + ".radius", tip_radius)
                except Exception:
                    pass
                _set_joint_display_color(hj_long, 6 if var_key == "cuff" else 13)
                _tag_helper_node(hj_long, side_norm, "helper_joint", rig_id, var_key)

            created_helpers.append(hj_long)
            built_items.append({
                "variant": var_key,
                "parent_role": parent_role,
                "parent_long": parent_long,
                "is_driven": bool(spec["is_driven"]),
                "use_two_stage": use_two_stage,
                "base_joint_long": base_jnt_long,
                "base_joint_short": _short_name(base_jnt_long) if base_jnt_long else "",
                "base_pivot_mat": base_pivot_mat_list,
                "joint_long": hj_long,
                "joint_short": _short_name(hj_long),
                "ctrl_long": "",
                "ctrl_short": "",
                "blend_matrix": "",
                "base_blend_matrix": "",
                "base_rest_mat": _mat_to_list16(base_rest_mat),
                "push_dir_fore": [float(v) for v in spec["push_dir_fore"]],
                "rot_follow_ratio": float(spec["rot_ratio"]),
                "push_amount": float(spec["push_amount"]),
                "scale_boost": float(spec["scale_boost"]),
            })

        # コントローラー未作成の間は先頭補助ジョイントへメタ情報を保存する
        meta_node = created_helpers[0]
        meta = {
            "version": 4,
            "stage": "joints_only",
            "rig_id": rig_id,
            "part": "elbow",
            "side": side_norm,
            "rig_style": style_norm,
            "surface_offset_ratio": float(surf_off),
            "driver_mode": "",
            "parent_mode": p_mode,
            "cuff_pos_ratio": float(cuff_ratio),
            "shoulder_long": geo["shoulder_long"],
            "arm_long": arm_long,
            "forearm_long": fore_long,
            "hand_long": geo["hand_long"],
            "arm_length": float(arm_len),
            "forearm_length": float(fore_len),
            "bend_axis": geo["bend_axis"],
            "bend_sign": geo["bend_sign"],
            "twist_axis_idx": geo["twist_axis_idx"],
            "rotate_order_idx": geo["rotate_order_idx"],
            "rest_rot_deg": list(geo["rest_rot_deg"]),
            "axis_source": geo["source"],
            "pose_interpolator_xf": "",
            "pose_interpolator": "",
            "items": built_items,
            "rbf_poses": [],
        }
        _set_string_attr(meta_node, HELPER_META_ATTR, json.dumps(meta))

        if restore_original_frame and abs(orig_frame - 0.0) > 1e-6:
            try:
                with qt.suspend_undo():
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
        "rig_id": rig_id,
        "side": side_norm,
        "rig_style": style_norm,
        "stage": "joints_only",
        "helper_joints": created_helpers,
        "controllers": [],
        "bend_axis": geo["bend_axis"],
        "bend_sign": geo["bend_sign"],
        "axis_source": geo["source"],
        "executed_frame": 0.0,
    }


def attach_elbow_helper_controllers(
    rig_id,
    driver_mode=DRIVER_MODE_LINEAR,
    rot_follow_ratio=None,
    lower_rot_follow_ratio=None,
    push_out_ratio=None,
    push_lower_ratio=None,
    push_in_ratio=None,
    scale_boost=None,
    lower_scale_boost=None,
    scale_mode=None,
    ctrl_size_scale=1.0,
    ctrl_shape=None,
    ctrl_line_width=2.0,
    bend_axis_override="auto",
    flip_direction=False,
    restore_original_frame=True,
):
    """既存ステップ作成済みの肘補助ジョイントへ NURBS コントローラーと駆動ノードを接続する。"""
    target_rig = None
    for r in list_existing_elbow_rigs():
        if r.get("rig_id") == rig_id:
            target_rig = r
            break
    if target_rig is None:
        raise RuntimeError(u"対象の補助ジョイントが見つかりません。先にステップを実行して補助ジョイントを作成してください。")

    side_norm = target_rig.get("side", "left")
    mode_norm = DRIVER_MODE_RBF if str(driver_mode).lower() == DRIVER_MODE_RBF else DRIVER_MODE_LINEAR
    raw_scale_mode = scale_mode if scale_mode is not None else target_rig.get("scale_mode", SCALE_MODE_UNIFORM)
    scale_mode_norm = SCALE_MODE_PUSH_AXIS if str(raw_scale_mode).lower() == SCALE_MODE_PUSH_AXIS else SCALE_MODE_UNIFORM
    _ensure_helper_plugins(need_pose_interpolator=(mode_norm == DRIVER_MODE_RBF))

    arm_long = target_rig.get("arm_long") or ""
    fore_long = target_rig.get("forearm_long") or ""
    shoulder_long = target_rig.get("shoulder_long") or ""
    if not arm_long or not cmds.objExists(arm_long):
        raise RuntimeError(u"上腕ジョイント（Arm）が見つかりません。")
    if not fore_long or not cmds.objExists(fore_long):
        raise RuntimeError(u"前腕ジョイント（ForeArm）が見つかりません。")

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    try:
        if abs(orig_frame - 0.0) > 1e-6:
            with qt.suspend_undo():
                cmds.currentTime(0.0, edit=True)

        # 各バリアントの親マップを構築してから既存コントローラーを取り外す
        parent_map = {}
        for it in (target_rig.get("items") or []):
            vk = it.get("variant") or "outer"
            p_role = it.get("parent_role") or ("forearm" if vk == "cuff" else "arm")
            parent_map[vk] = fore_long if p_role == "forearm" else arm_long

        old_meta_node = target_rig.get("meta_node")
        reparented_map = _detach_controllers_and_drivers_for_rig(rig_id, arm_long, parent_map=parent_map)
        if old_meta_node and cmds.objExists(old_meta_node):
            _clear_rig_meta_attr(old_meta_node)

        geo = analyze_elbow_geometry(
            arm_joint=arm_long,
            forearm_joint=fore_long,
            shoulder_joint=shoulder_long or None,
            bend_axis_override=bend_axis_override,
            flip_direction=flip_direction,
        )

        prefix = _extract_prefix_from_arm_joint(fore_long, side_norm)
        side_cap = "Left" if side_norm == "left" else "Right"
        arm_len = geo["arm_length"]
        fore_len = geo["forearm_length"]
        # 袖の輪郭へちょうど収まり、かつ掴みやすいスリムサイズを既定とする
        ctrl_radius = max(0.5, arm_len * 0.24 * max(0.2, float(ctrl_size_scale)))

        pi_xf = ""
        pi_shape = ""
        if mode_norm == DRIVER_MODE_RBF:
            pi_xf, pi_shape = _create_elbow_pose_interpolator(
                forearm_long=fore_long,
                arm_long=arm_long,
                geo_info=geo,
                side=side_norm,
                rig_id=rig_id,
                node_prefix="siwe_{0}{1}Elbow".format(prefix, side_cap),
            )

        updated_items = []
        created_ctrls = []
        created_helpers = []
        initial_rbf_poses = []

        for item in (target_rig.get("items") or []):
            old_long = item.get("joint_long") or ""
            old_short = item.get("joint_short") or ""
            var_key = item.get("variant") or "outer"
            parent_role = item.get("parent_role") or ("forearm" if var_key == "cuff" else "arm")
            parent_long = fore_long if parent_role == "forearm" else arm_long
            is_driven = bool(item.get("is_driven", var_key != "cuff"))
            use_two_stage = bool(item.get("use_two_stage", False))
            base_jnt_ref = item.get("base_joint_long") or item.get("base_joint_short") or ""
            base_jnt_long = ""
            if use_two_stage and base_jnt_ref and cmds.objExists(base_jnt_ref):
                base_jnt_long = (cmds.ls(base_jnt_ref, type="joint", long=True) or [base_jnt_ref])[0]
            else:
                use_two_stage = False

            hj_ref = (
                reparented_map.get(old_long)
                or reparented_map.get(old_short)
                or reparented_map.get("__variant__:" + var_key)
                or old_long
                or old_short
            )
            if not hj_ref or not cmds.objExists(hj_ref):
                continue
            hj_long_before = (cmds.ls(hj_ref, type="joint", long=True) or [hj_ref])[0]
            j_short = _short_name(hj_long_before)

            ctrl_parent_long = base_jnt_long if use_two_stage else parent_long
            base_pivot_mat = None
            if use_two_stage:
                bp_vals = item.get("base_pivot_mat")
                if isinstance(bp_vals, list) and len(bp_vals) == 16:
                    base_pivot_mat = om2.MMatrix(bp_vals)
                else:
                    p_inv = _world_matrix_om2(parent_long).inverse()
                    base_pivot_mat = _world_matrix_om2(base_jnt_long) * p_inv
                cmds.setAttr(base_jnt_long + ".translate", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(base_jnt_long + ".rotate", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(base_jnt_long + ".jointOrient", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(base_jnt_long + ".offsetParentMatrix", _mat_to_list16(base_pivot_mat), type="matrix")

            base_vals = item.get("base_rest_mat")
            if isinstance(base_vals, list) and len(base_vals) == 16:
                base_rest_mat = om2.MMatrix(base_vals)
            else:
                parent_inv = _world_matrix_om2(ctrl_parent_long).inverse()
                base_rest_mat = _world_matrix_om2(hj_long_before) * parent_inv

            if var_key == "inner":
                push_dir = list(geo["in_dir_fore"])
                p_amt = (arm_len * float(push_in_ratio)) if push_in_ratio is not None else float(item.get("push_amount", arm_len * 0.06))
                sc_b = (float(scale_boost) * 0.5) if scale_boost is not None else float(item.get("scale_boost", 0.03))
                r_ratio = float(rot_follow_ratio) if rot_follow_ratio is not None else float(item.get("rot_follow_ratio", 0.5))
            elif var_key == "lower":
                push_dir = list(geo["lower_dir_fore"])
                p_amt = (arm_len * float(push_lower_ratio)) if push_lower_ratio is not None else float(item.get("push_amount", arm_len * 0.08))
                sc_b = float(lower_scale_boost) if lower_scale_boost is not None else float(item.get("scale_boost", 0.12))
                r_ratio = float(lower_rot_follow_ratio) if lower_rot_follow_ratio is not None else float(item.get("rot_follow_ratio", 0.10))
            elif var_key == "cuff":
                push_dir = [0.0, 0.0, 0.0]
                p_amt = 0.0
                sc_b = 0.0
                r_ratio = 0.0
            else:
                push_dir = list(geo["out_dir_fore"])
                p_amt = (arm_len * float(push_out_ratio)) if push_out_ratio is not None else float(item.get("push_amount", arm_len * 0.10))
                sc_b = float(scale_boost) if scale_boost is not None else float(item.get("scale_boost", 0.06))
                r_ratio = float(rot_follow_ratio) if rot_follow_ratio is not None else float(item.get("rot_follow_ratio", 0.5))

            # 親が ForeArm の場合、すでに ForeArm 回転に 100% 追従しているため差分比へ変換して同一姿勢を保つ
            eff_rot_ratio = (r_ratio - 1.0) if (is_driven and parent_role == "forearm") else r_ratio

            c_base_name = _unique_name(j_short + "_ctrl")
            ctrl_node = _create_controller_curve(
                c_base_name,
                var_key,
                side_norm,
                ctrl_radius,
                shape_key=ctrl_shape,
                line_width=ctrl_line_width,
                align_axis=geo.get("twist_axis_idx", 1),
            )
            ctrl_parented = cmds.parent(ctrl_node, ctrl_parent_long)[0]
            ctrl_long = (cmds.ls(ctrl_parented, long=True) or [ctrl_parented])[0]
            cmds.setAttr(ctrl_long + ".translate", 0.0, 0.0, 0.0, type="double3")
            cmds.setAttr(ctrl_long + ".rotate", 0.0, 0.0, 0.0, type="double3")
            cmds.setAttr(ctrl_long + ".scale", 1.0, 1.0, 1.0, type="double3")
            cmds.setAttr(ctrl_long + ".offsetParentMatrix", _mat_to_list16(base_rest_mat), type="matrix")
            _tag_helper_node(ctrl_long, side_norm, "ctrl", rig_id, var_key)

            # 既存補助ジョイントをコントローラー直下へ移し、ローカル TRS と offsetParentMatrix を単位値に揃える
            hj_parented = cmds.parent(hj_long_before, ctrl_long)[0]
            hj_long = (cmds.ls(hj_parented, long=True) or [hj_parented])[0]
            cmds.setAttr(hj_long + ".translate", 0.0, 0.0, 0.0, type="double3")
            cmds.setAttr(hj_long + ".rotate", 0.0, 0.0, 0.0, type="double3")
            cmds.setAttr(hj_long + ".jointOrient", 0.0, 0.0, 0.0, type="double3")
            cmds.setAttr(hj_long + ".scale", 1.0, 1.0, 1.0, type="double3")
            cmds.setAttr(hj_long + ".offsetParentMatrix", _mat_to_list16(om2.MMatrix()), type="matrix")
            _clear_rig_meta_attr(hj_long)

            node_prefix = "siwe_{0}".format(re.sub(r"[^A-Za-z0-9_]+", "_", j_short))
            if mode_norm == DRIVER_MODE_RBF:
                if use_two_stage and is_driven:
                    drv_info = _build_two_stage_rbf_driver(
                        base_jnt_long=base_jnt_long,
                        ctrl_long=ctrl_long,
                        pi_shape=pi_shape,
                        base_pivot_mat=base_pivot_mat,
                        tip_rest_mat=base_rest_mat,
                        bend_axis=geo["bend_axis"],
                        bend_sign=geo["bend_sign"],
                        push_dir_fore=push_dir,
                        rot_follow_ratio=eff_rot_ratio,
                        push_amount=p_amt,
                        scale_boost=sc_b,
                        side=side_norm,
                        variant=var_key,
                        rig_id=rig_id,
                        node_prefix=node_prefix,
                        scale_mode=scale_mode_norm,
                    )
                else:
                    drv_info = _build_rbf_driver_for_ctrl(
                        ctrl_long=ctrl_long,
                        pi_shape=pi_shape,
                        base_rest_mat=base_rest_mat,
                        bend_axis=geo["bend_axis"],
                        bend_sign=geo["bend_sign"],
                        push_dir_fore=push_dir,
                        rot_follow_ratio=eff_rot_ratio if is_driven else 0.0,
                        push_amount=p_amt if is_driven else 0.0,
                        scale_boost=sc_b if is_driven else 0.0,
                        side=side_norm,
                        variant=var_key,
                        rig_id=rig_id,
                        node_prefix=node_prefix,
                        scale_mode=scale_mode_norm,
                    )
                if not initial_rbf_poses:
                    initial_rbf_poses = list(drv_info.get("preset_entries") or [])
            elif is_driven:
                if use_two_stage:
                    drv_info = _build_two_stage_linear_driver(
                        base_jnt_long=base_jnt_long,
                        ctrl_long=ctrl_long,
                        forearm_long=fore_long,
                        base_pivot_mat=base_pivot_mat,
                        tip_rest_mat=base_rest_mat,
                        bend_axis=geo["bend_axis"],
                        bend_sign=geo["bend_sign"],
                        rest_rot_deg=geo["rest_rot_deg"],
                        push_dir_fore=push_dir,
                        rot_follow_ratio=eff_rot_ratio,
                        push_amount=p_amt,
                        scale_boost=sc_b,
                        side=side_norm,
                        variant=var_key,
                        rig_id=rig_id,
                        node_prefix=node_prefix,
                        v_lower_fore=geo.get("v_lower_fore"),
                        v_rest_in_arm=geo.get("v_lower_arm_local"),
                        max_bend_deg=120.0,
                        parent_role=parent_role,
                        scale_mode=scale_mode_norm,
                    )
                else:
                    drv_info = _build_linear_driver_for_ctrl(
                        ctrl_long=ctrl_long,
                        forearm_long=fore_long,
                        base_rest_mat=base_rest_mat,
                        bend_axis=geo["bend_axis"],
                        bend_sign=geo["bend_sign"],
                        rest_rot_deg=geo["rest_rot_deg"],
                        push_dir_fore=push_dir,
                        rot_follow_ratio=eff_rot_ratio,
                        push_amount=p_amt,
                        scale_boost=sc_b,
                        side=side_norm,
                        variant=var_key,
                        rig_id=rig_id,
                        node_prefix=node_prefix,
                        v_lower_fore=geo.get("v_lower_fore"),
                        v_rest_in_arm=geo.get("v_lower_arm_local"),
                        max_bend_deg=120.0,
                        scale_mode=scale_mode_norm,
                    )
            else:
                # カフス形状維持用は ForeArm 親の静止オフセットとして機能し、ローカル TRS は手動微調整用に開放する
                drv_info = {
                    "driver_mode": DRIVER_MODE_LINEAR,
                    "pose_interpolator": "",
                    "blend_matrix": "",
                    "base_blend_matrix": "",
                    "opm_node": "",
                }

            created_ctrls.append(ctrl_long)
            created_helpers.append(hj_long)
            updated_items.append({
                "variant": var_key,
                "parent_role": parent_role,
                "parent_long": parent_long,
                "is_driven": is_driven,
                "use_two_stage": use_two_stage,
                "base_joint_long": base_jnt_long,
                "base_joint_short": _short_name(base_jnt_long) if base_jnt_long else "",
                "base_pivot_mat": _mat_to_list16(base_pivot_mat) if base_pivot_mat is not None else [],
                "joint_long": hj_long,
                "joint_short": _short_name(hj_long),
                "ctrl_long": ctrl_long,
                "ctrl_short": _short_name(ctrl_long),
                "blend_matrix": drv_info.get("blend_matrix") or "",
                "base_blend_matrix": drv_info.get("base_blend_matrix") or "",
                "base_rest_mat": _mat_to_list16(base_rest_mat),
                "push_dir_fore": [float(v) for v in push_dir],
                "rot_follow_ratio": float(r_ratio),
                "push_amount": float(p_amt),
                "scale_boost": float(sc_b),
            })

        if not updated_items:
            raise RuntimeError(u"接続対象の補助ジョイントが見つかりませんでした。")

        meta_node = created_ctrls[0]
        meta = {
            "version": 4,
            "stage": "rig_ready",
            "rig_id": rig_id,
            "part": "elbow",
            "side": side_norm,
            "rig_style": target_rig.get("rig_style", "two_stage"),
            "surface_offset_ratio": float(target_rig.get("surface_offset_ratio", 0.18)),
            "driver_mode": mode_norm,
            "scale_mode": scale_mode_norm,
            "parent_mode": target_rig.get("parent_mode", "arm"),
            "cuff_pos_ratio": float(target_rig.get("cuff_pos_ratio", 0.80)),
            "shoulder_long": geo["shoulder_long"],
            "arm_long": arm_long,
            "forearm_long": fore_long,
            "hand_long": geo["hand_long"],
            "arm_length": float(arm_len),
            "forearm_length": float(fore_len),
            "bend_axis": geo["bend_axis"],
            "bend_sign": geo["bend_sign"],
            "twist_axis_idx": geo["twist_axis_idx"],
            "rotate_order_idx": geo["rotate_order_idx"],
            "rest_rot_deg": list(geo["rest_rot_deg"]),
            "axis_source": geo["source"],
            "pose_interpolator_xf": pi_xf,
            "pose_interpolator": pi_shape,
            "items": updated_items,
            "rbf_poses": initial_rbf_poses,
        }
        _set_string_attr(meta_node, HELPER_META_ATTR, json.dumps(meta))

        if restore_original_frame and abs(orig_frame - 0.0) > 1e-6:
            try:
                with qt.suspend_undo():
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
        "rig_id": rig_id,
        "side": side_norm,
        "driver_mode": mode_norm,
        "helper_joints": created_helpers,
        "controllers": created_ctrls,
        "pose_interpolator": pi_shape,
        "bend_axis": geo["bend_axis"],
        "bend_sign": geo["bend_sign"],
        "axis_source": geo["source"],
        "executed_frame": 0.0,
    }


def collect_vertex_indices_from_selection():
    """現在の Maya 選択（頂点・フェース・エッジ）を頂点へ変換し、メッシュごとの頂点インデックス一覧辞書を返す。"""
    sel = cmds.ls(selection=True, flatten=False) or []
    if not sel:
        return {}
    try:
        vtx_comps = cmds.polyListComponentConversion(sel, toVertex=True) or []
    except Exception:
        return {}
    if not vtx_comps:
        return {}

    flat_vtx = cmds.ls(vtx_comps, flatten=True, long=True) or []
    result = {}
    for item in flat_vtx:
        m = re.match(r"^(.*)\.vtx\[(\d+)\]$", str(item))
        if not m:
            continue
        node_p = m.group(1)
        v_idx = int(m.group(2))
        if cmds.objExists(node_p) and cmds.nodeType(node_p) == "mesh":
            ps = cmds.listRelatives(node_p, parent=True, fullPath=True) or []
            if ps:
                node_p = ps[0]
        else:
            node_p = (cmds.ls(node_p, long=True) or [node_p])[0]
        result.setdefault(node_p, set()).add(v_idx)

    return {k: sorted(v) for k, v in result.items()}


def _smoothstep01(t):
    t_c = max(0.0, min(1.0, float(t)))
    return t_c * t_c * (3.0 - 2.0 * t_c)


def _build_vertex_neighbors(mesh_fn, num_verts):
    """ポリゴン接続から各頂点の隣接頂点インデックス集合リストを構築する。"""
    neighbors = [set() for _ in range(num_verts)]
    try:
        poly_counts, poly_verts = mesh_fn.getVertices()
        cursor = 0
        for cnt in poly_counts:
            c = int(cnt)
            ring = [int(poly_verts[cursor + i]) for i in range(c)]
            cursor += c
            for i in range(c):
                a = ring[i]
                b = ring[(i + 1) % c]
                if a != b and 0 <= a < num_verts and 0 <= b < num_verts:
                    neighbors[a].add(b)
                    neighbors[b].add(a)
    except Exception:
        pass
    return neighbors


def _compute_role_selection_falloff_map(user_set, valid_arm_verts, pts_xyz):
    """ユーザー選択頂点集合内で、中心から縁へ滑らかに減衰する係数マップを返す。"""
    active = [vi for vi in user_set if vi in valid_arm_verts]
    if not active:
        return {}
    if len(active) == 1:
        return {active[0]: 1.0}
    cx = sum(pts_xyz[vi][0] for vi in active) / float(len(active))
    cy = sum(pts_xyz[vi][1] for vi in active) / float(len(active))
    cz = sum(pts_xyz[vi][2] for vi in active) / float(len(active))
    dists = {
        vi: math.sqrt((pts_xyz[vi][0] - cx) ** 2 + (pts_xyz[vi][1] - cy) ** 2 + (pts_xyz[vi][2] - cz) ** 2)
        for vi in active
    }
    max_d = max(dists.values())
    if max_d < 1e-5:
        return {vi: 1.0 for vi in active}
    denom = max_d * 1.15
    return {
        vi: (0.35 + 0.65 * _smoothstep01(1.0 - (d / denom)))
        for vi, d in dists.items()
    }


def assign_initial_elbow_weights(
    mesh_path,
    helper_joints,
    arm_joint,
    forearm_joint,
    hand_joint=None,
    radius_ratio=0.30,
    max_weight=0.28,
    inner_max_weight=None,
    outer_vertex_indices=None,
    inner_vertex_indices=None,
    lower_vertex_indices=None,
    cuff_vertex_indices=None,
    cuff_pos_ratio=0.80,
    cuff_max_weight=0.70,
    smooth_iters=1,
    bend_axis_override="auto",
    flip_direction=False,
):
    """袖メッシュの領域（外側／内側／下側／カフス）ごとに役割分離した補助ウェイトを割り当て、合計 1.0 を保って正規化する。"""
    if not mesh_path or not cmds.objExists(mesh_path):
        return {"assigned_vertices": 0, "cuff_vertices": 0, "outer_vertices": 0, "inner_vertices": 0, "lower_vertices": 0, "skipped": True}
    sc = _get_skin_cluster_for_mesh(mesh_path)
    if not sc:
        return {"assigned_vertices": 0, "cuff_vertices": 0, "outer_vertices": 0, "inner_vertices": 0, "lower_vertices": 0, "skipped": True}

    shape_dag = get_visible_mesh_dag(mesh_path)
    if shape_dag is None:
        return {"assigned_vertices": 0, "cuff_vertices": 0, "outer_vertices": 0, "inner_vertices": 0, "lower_vertices": 0, "skipped": True}

    valid_helpers = []
    for hj in (helper_joints or []):
        if hj and cmds.objExists(hj):
            valid_helpers.append((cmds.ls(hj, long=True) or [hj])[0])
    if not valid_helpers:
        return {"assigned_vertices": 0, "cuff_vertices": 0, "outer_vertices": 0, "inner_vertices": 0, "lower_vertices": 0, "skipped": True}

    geo = analyze_elbow_geometry(
        arm_joint=arm_joint,
        forearm_joint=forearm_joint,
        bend_axis_override=bend_axis_override,
        flip_direction=flip_direction,
    )
    pos_fore = geo["pos_fore_world"]
    v_upper_w = geo["v_upper_world"]
    v_lower_w = geo["v_lower_world"]
    out_dir_w = geo["out_dir_world"]
    in_dir_w = geo["in_dir_world"]
    lower_rad_w = geo["lower_radial_world"]
    arm_len = geo["arm_length"]
    fore_len = geo["forearm_length"]
    resolved_hand = hand_joint or geo.get("hand_long") or ""

    # 袖の太さに左右されないよう、肘からの骨軸方向半径を主減衰として扱う
    axial_radius = max(1e-3, arm_len * max(0.08, float(radius_ratio)))
    radial_limit = max(arm_len * 0.55, axial_radius * 1.6)
    peak_outer = max(0.01, min(0.80, float(max_weight)))
    peak_lower = max(0.01, min(0.80, peak_outer * 1.15))
    peak_inner = max(0.01, min(0.80, float(inner_max_weight) if inner_max_weight is not None else (peak_outer * 0.80)))
    peak_cuff = max(0.10, min(0.90, float(cuff_max_weight)))
    smooth_count = max(0, min(5, int(smooth_iters)))

    sel = om2.MSelectionList()
    sel.add(sc)
    skin_fn = om2Anim.MFnSkinCluster(sel.getDependNode(0))
    inf_dags = skin_fn.influenceObjects()
    inf_longs = [d.fullPathName() for d in inf_dags]
    inf_count = len(inf_longs)
    inf_idx_map = {lp: idx for idx, lp in enumerate(inf_longs)}

    # 各補助ジョイントの役割（outer / lower / cuff / inner）を属性から判別して整理する
    variant_entries = {}
    helper_idx_set = set()
    for hj in valid_helpers:
        if hj not in inf_idx_map:
            continue
        var_k = _get_string_attr(hj, HELPER_VARIANT_ATTR, "") or "outer"
        h_pos = tuple(float(v) for v in cmds.xform(hj, query=True, worldSpace=True, translation=True))
        idx_i = inf_idx_map[hj]
        variant_entries[var_k] = (idx_i, h_pos)
        helper_idx_set.add(idx_i)
    if not variant_entries:
        return {"assigned_vertices": 0, "cuff_vertices": 0, "outer_vertices": 0, "lower_vertices": 0, "skipped": True}

    arm_idx = inf_idx_map.get((cmds.ls(arm_joint, long=True) or [arm_joint])[0])
    fore_idx = inf_idx_map.get((cmds.ls(forearm_joint, long=True) or [forearm_joint])[0])
    hand_idx = None
    if resolved_hand and cmds.objExists(resolved_hand):
        hand_idx = inf_idx_map.get((cmds.ls(resolved_hand, long=True) or [resolved_hand])[0])

    # 手首配下（指など）のインフルエンス一覧（カフス部分のねじれ・指巻き込み抑制に使用）
    hand_desc_indices = set()
    if resolved_hand and cmds.objExists(resolved_hand):
        if hand_idx is not None:
            hand_desc_indices.add(hand_idx)
        for ch in (cmds.listRelatives(resolved_hand, allDescendents=True, type="joint", fullPath=True) or []):
            ch_idx = inf_idx_map.get(ch)
            if ch_idx is not None:
                hand_desc_indices.add(ch_idx)

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = int(mesh_fn.numVertices)
    pts = mesh_fn.getPoints(om2.MSpace.kWorld)
    pts_xyz = [(float(pts[i].x), float(pts[i].y), float(pts[i].z)) for i in range(num_verts)]

    comp_fn = om2.MFnSingleIndexedComponent()
    vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
    comp_fn.addElements(list(range(num_verts)))
    raw_weights, stride = skin_fn.getWeights(shape_dag, vtx_comp)
    stride = int(stride) if stride else inf_count

    max_inf = 0
    try:
        if cmds.getAttr(sc + ".maintainMaxInfluences"):
            max_inf = int(cmds.getAttr(sc + ".maxInfluences"))
    except Exception:
        max_inf = 0

    user_outer_set = set(int(i) for i in outer_vertex_indices) if outer_vertex_indices else None
    user_inner_set = set(int(i) for i in inner_vertex_indices) if inner_vertex_indices else None
    user_lower_set = set(int(i) for i in lower_vertex_indices) if lower_vertex_indices else None
    user_cuff_set = set(int(i) for i in cuff_vertex_indices) if cuff_vertex_indices else None
    has_outer = "outer" in variant_entries
    has_lower = "lower" in variant_entries
    has_cuff = "cuff" in variant_entries
    has_inner = "inner" in variant_entries
    cuff_start_t = max(0.55, float(cuff_pos_ratio) - 0.14)

    # この側の腕に属する頂点集合を事前抽出し、選択登録頂点の滑らかな減衰係数を計算する
    arm_fore_verts = set()
    for vi in range(num_verts):
        off = vi * stride
        wa = float(raw_weights[off + arm_idx]) if arm_idx is not None else 0.0
        wf = float(raw_weights[off + fore_idx]) if fore_idx is not None else 0.0
        if (wa + wf) >= 0.05:
            arm_fore_verts.add(vi)

    outer_sel_falloff = _compute_role_selection_falloff_map(user_outer_set, arm_fore_verts, pts_xyz) if user_outer_set is not None else {}
    inner_sel_falloff = _compute_role_selection_falloff_map(user_inner_set, arm_fore_verts, pts_xyz) if user_inner_set is not None else {}
    lower_sel_falloff = _compute_role_selection_falloff_map(user_lower_set, arm_fore_verts, pts_xyz) if user_lower_set is not None else {}

    out_rows = []
    assigned_flags = [False] * num_verts
    cuff_flags = [False] * num_verts
    outer_allowed = set()
    lower_allowed = set()
    inner_allowed = set()
    cuff_count = 0

    for v_idx in range(num_verts):
        off = v_idx * stride
        vec = [float(raw_weights[off + j]) for j in range(inf_count)]

        w_arm = vec[arm_idx] if arm_idx is not None else 0.0
        w_fore = vec[fore_idx] if fore_idx is not None else 0.0
        w_hand_group = sum(vec[j] for j in hand_desc_indices)
        arm_fore_sum = w_arm + w_fore
        fore_hand_sum = w_fore + w_hand_group

        # 胴体・反対腕など無関係な頂点は一切変更しない
        if (arm_fore_sum + w_hand_group) < 0.05:
            out_rows.append(vec)
            continue

        p_xyz = pts_xyz[v_idx]
        rel_fore = _vec_sub(p_xyz, pos_fore)

        # カフス領域の判定（ユーザー登録範囲を最優先し、未登録時は前腕→手首の比率で推定）
        cuff_factor = 0.0
        if has_cuff:
            if user_cuff_set is not None:
                if (v_idx in user_cuff_set) and (fore_hand_sum >= 0.05):
                    cuff_factor = 1.0
            else:
                t_fh = _vec_dot(rel_fore, v_lower_w) / fore_len
                r_fh = _vec_len(_vec_sub(rel_fore, _vec_scale(v_lower_w, t_fh * fore_len)))
                if (cuff_start_t <= t_fh <= 1.08) and (r_fh <= fore_len * 0.65) and (fore_hand_sum >= 0.10):
                    cuff_factor = _smoothstep01((t_fh - cuff_start_t) / 0.10)

        modified = False
        if cuff_factor > 0.01:
            # カフス領域は CuffHelper と ForeArm 主体に寄せ、手首ねじれによる崩れを防ぐ
            cuff_idx = variant_entries["cuff"][0]
            w_cuff_new = peak_cuff * cuff_factor

            out_vec = list(vec)
            for hk in helper_idx_set:
                out_vec[hk] = 0.0

            damp_hand = max(0.15, 1.0 - 0.85 * cuff_factor)
            for h_desc_i in hand_desc_indices:
                out_vec[h_desc_i] *= damp_hand

            remain = max(0.0, 1.0 - w_cuff_new)
            non_helper_sum = sum(out_vec[j] for j in range(inf_count) if j not in helper_idx_set)
            if non_helper_sum > DUST_EPS:
                scale_r = remain / non_helper_sum
                for j in range(inf_count):
                    if j not in helper_idx_set:
                        out_vec[j] *= scale_r
            elif fore_idx is not None:
                out_vec[fore_idx] = remain

            out_vec[cuff_idx] = w_cuff_new
            vec = clean_and_normalize_weight_vector(out_vec, max_influences=max_inf)
            modified = True
            cuff_flags[v_idx] = True
            cuff_count += 1

        # カフス以外の袖エリアへ外側・下側・内側を役割別（ユーザー選択登録を最優先）で割り当てる
        non_cuff_weight = 1.0 - cuff_factor
        if (non_cuff_weight > 0.05) and (arm_fore_sum >= 0.05) and (has_outer or has_lower or has_inner):
            along_u = _vec_dot(rel_fore, v_upper_w)
            along_l = _vec_dot(rel_fore, v_lower_w)
            axis_v = v_upper_w if along_u < 0.0 else v_lower_w
            along_a = _vec_dot(rel_fore, axis_v)
            radial_v = _vec_sub(rel_fore, _vec_scale(axis_v, along_a))
            radial_len = _vec_len(radial_v)
            radial_dir = _vec_norm(radial_v, fallback=out_dir_w) if radial_len > 1e-4 else (0.0, 0.0, 0.0)

            cos_out = _vec_dot(radial_dir, out_dir_w) if radial_len > 1e-4 else 0.0
            cos_low = _vec_dot(radial_dir, lower_rad_w) if radial_len > 1e-4 else 0.0
            cos_in = _vec_dot(radial_dir, in_dir_w) if radial_len > 1e-4 else 0.0

            s_out = _smoothstep01((cos_out - 0.05) / 0.95) if cos_out > 0.05 else 0.0
            s_low = _smoothstep01((cos_low - 0.05) / 0.95) if cos_low > 0.05 else 0.0
            if has_outer and has_lower and (user_outer_set is None) and (user_lower_set is None) and s_out > 0.0 and s_low > 0.0:
                denom = (s_out * s_out) + (s_low * s_low) + 1e-8
                s_out = s_out * ((s_out * s_out) / denom)
                s_low = s_low * ((s_low * s_low) / denom)

            add_map = {}
            total_add = 0.0

            if has_outer:
                h_idx, _h_pos = variant_entries["outer"]
                if user_outer_set is not None:
                    if v_idx in outer_sel_falloff:
                        w_add = peak_outer * outer_sel_falloff[v_idx] * non_cuff_weight
                        if w_add > DUST_EPS:
                            add_map[h_idx] = w_add
                            total_add += w_add
                            outer_allowed.add(v_idx)
                elif (s_out > DUST_EPS) and (radial_len <= radial_limit):
                    axial_d = abs(along_a)
                    if axial_d < axial_radius:
                        f_axial = _smoothstep01(1.0 - (axial_d / axial_radius))
                        w_add = peak_outer * f_axial * s_out * non_cuff_weight
                        if w_add > DUST_EPS:
                            add_map[h_idx] = w_add
                            total_add += w_add
                            outer_allowed.add(v_idx)

            if has_lower:
                h_idx, _h_pos = variant_entries["lower"]
                if user_lower_set is not None:
                    if v_idx in lower_sel_falloff:
                        w_add = peak_lower * lower_sel_falloff[v_idx] * non_cuff_weight
                        if w_add > DUST_EPS:
                            add_map[h_idx] = w_add
                            total_add += w_add
                            lower_allowed.add(v_idx)
                elif (s_low > DUST_EPS) and (radial_len <= radial_limit):
                    lower_center_along = fore_len * 0.12
                    lower_axial_r = axial_radius * 1.05
                    axial_d = abs(along_l - lower_center_along) if along_u >= 0.0 else abs(along_a - lower_center_along)
                    if axial_d < lower_axial_r:
                        f_axial = _smoothstep01(1.0 - (axial_d / lower_axial_r))
                        w_add = peak_lower * f_axial * s_low * non_cuff_weight
                        if w_add > DUST_EPS:
                            add_map[h_idx] = w_add
                            total_add += w_add
                            lower_allowed.add(v_idx)

            if has_inner:
                h_idx, _h_pos = variant_entries["inner"]
                if user_inner_set is not None:
                    if v_idx in inner_sel_falloff:
                        w_add = peak_inner * inner_sel_falloff[v_idx] * non_cuff_weight
                        if w_add > DUST_EPS:
                            add_map[h_idx] = w_add
                            total_add += w_add
                            inner_allowed.add(v_idx)
                elif (cos_in > 0.15) and (radial_len <= radial_limit):
                    inner_axial_r = axial_radius * 0.85
                    axial_d = abs(along_a)
                    if axial_d < inner_axial_r:
                        f_axial = _smoothstep01(1.0 - (axial_d / inner_axial_r))
                        s_in = _smoothstep01((cos_in - 0.15) / 0.85)
                        w_add = peak_inner * f_axial * s_in * non_cuff_weight
                        if w_add > DUST_EPS:
                            add_map[h_idx] = w_add
                            total_add += w_add
                            inner_allowed.add(v_idx)

            if total_add > DUST_EPS:
                cuff_keep = vec[variant_entries["cuff"][0]] if has_cuff else 0.0
                cap = max(0.0, min(0.75, peak_lower * 1.25) - cuff_keep)
                if total_add > cap and cap > DUST_EPS:
                    scale_k = cap / total_add
                    add_map = {k: v * scale_k for k, v in add_map.items()}
                    total_add = cap

                remain_scale = max(0.0, 1.0 - total_add - cuff_keep)
                existing_non_helper = sum(vec[j] for j in range(inf_count) if j not in helper_idx_set)
                if existing_non_helper > DUST_EPS:
                    out_vec = []
                    cuff_idx_opt = variant_entries["cuff"][0] if has_cuff else -1
                    for j in range(inf_count):
                        if j == cuff_idx_opt:
                            out_vec.append(cuff_keep)
                        elif j in helper_idx_set:
                            out_vec.append(add_map.get(j, 0.0))
                        else:
                            out_vec.append(vec[j] * (remain_scale / existing_non_helper))
                    vec = clean_and_normalize_weight_vector(out_vec, max_influences=max_inf)
                    modified = True

        if modified:
            assigned_flags[v_idx] = True
        out_rows.append(vec)

    # 許可領域の内部限定で境界スムージングを掛け、範囲外への漏れを防ぎつつ角張りを滑らかにする
    if smooth_count > 0 and (outer_allowed or lower_allowed or inner_allowed):
        neighbors = _build_vertex_neighbors(mesh_fn, num_verts)
        role_smooth_specs = []
        if has_outer and outer_allowed:
            role_smooth_specs.append((variant_entries["outer"][0], outer_allowed))
        if has_lower and lower_allowed:
            role_smooth_specs.append((variant_entries["lower"][0], lower_allowed))
        if has_inner and inner_allowed:
            role_smooth_specs.append((variant_entries["inner"][0], inner_allowed))

        cuff_idx_opt = variant_entries["cuff"][0] if has_cuff else -1
        for _iter in range(smooth_count):
            new_role_vals = {}
            for h_idx, allowed_set in role_smooth_specs:
                vals = {}
                for vi in allowed_set:
                    if cuff_flags[vi]:
                        continue
                    nbs = neighbors[vi]
                    if not nbs:
                        vals[vi] = out_rows[vi][h_idx]
                        continue
                    nb_avg = sum(out_rows[nb][h_idx] for nb in nbs) / float(len(nbs))
                    vals[vi] = (out_rows[vi][h_idx] * 0.55) + (nb_avg * 0.45)
                new_role_vals[h_idx] = vals

            touched_vs = set()
            for vals in new_role_vals.values():
                touched_vs.update(vals.keys())

            for vi in touched_vs:
                vec = out_rows[vi]
                cuff_keep = vec[cuff_idx_opt] if cuff_idx_opt >= 0 else 0.0
                helper_new_map = {}
                total_h = 0.0
                for h_idx, _allowed_set in role_smooth_specs:
                    w_val = new_role_vals[h_idx].get(vi, vec[h_idx])
                    if w_val > DUST_EPS:
                        helper_new_map[h_idx] = w_val
                        total_h += w_val

                remain = max(0.0, 1.0 - total_h - cuff_keep)
                non_h_sum = sum(vec[j] for j in range(inf_count) if j not in helper_idx_set)
                if non_h_sum > DUST_EPS:
                    scale_r = remain / non_h_sum
                    out_vec = []
                    for j in range(inf_count):
                        if j == cuff_idx_opt:
                            out_vec.append(cuff_keep)
                        elif j in helper_idx_set:
                            out_vec.append(helper_new_map.get(j, 0.0))
                        else:
                            out_vec.append(vec[j] * scale_r)
                    out_rows[vi] = clean_and_normalize_weight_vector(out_vec, max_influences=max_inf)

    assigned_count = sum(1 for f in assigned_flags if f)
    if assigned_count > 0:
        new_flat = om2.MDoubleArray(num_verts * inf_count, 0.0)
        for vi in range(num_verts):
            dst_off = vi * inf_count
            row = out_rows[vi]
            for j in range(inf_count):
                new_flat[dst_off + j] = row[j]
        inf_indices = om2.MIntArray(list(range(inf_count)))
        set_weights_without_norm_warning(skin_fn, shape_dag, vtx_comp, inf_indices, new_flat)

    return {
        "assigned_vertices": assigned_count,
        "cuff_vertices": cuff_count,
        "outer_vertices": len(outer_allowed),
        "inner_vertices": len(inner_allowed),
        "lower_vertices": len(lower_allowed),
        "skipped": False,
    }


def apply_elbow_helper_skin_and_weights(
    rig_id=None,
    target_meshes=None,
    auto_assign_weights=True,
    weight_radius_ratio=0.30,
    max_weight=0.28,
    inner_max_weight=None,
    outer_vertex_map=None,
    inner_vertex_map=None,
    lower_vertex_map=None,
    cuff_vertex_map=None,
    cuff_max_weight=0.70,
    smooth_iters=1,
    reset_from_base_before_apply=True,
    restore_original_frame=True,
):
    """補助ジョイントをスキンクラスタへ追加し、導入前ベース JSON 退避・初期ウェイト適用・補助込み JSON 保存を行う。"""
    rigs = [r for r in list_existing_elbow_rigs() if (not rig_id or r.get("rig_id") == rig_id)]
    if not rigs:
        raise RuntimeError(u"対象の補助ジョイントが見つかりません。先にステップを実行して補助ジョイントを作成してください。")

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    total_added = 0
    total_assigned_verts = 0
    total_outer_verts = 0
    total_inner_verts = 0
    total_lower_verts = 0
    total_cuff_verts = 0
    saved_base_paths = []
    saved_helper_paths = []
    touched_meshes = []
    seen_meshes = set()

    def _normalize_vtx_map(raw_map):
        out = {}
        if isinstance(raw_map, dict):
            for mk, idx_list in raw_map.items():
                if not mk or not idx_list:
                    continue
                m_long = (cmds.ls(mk, long=True) or [mk])[0] if cmds.objExists(mk) else mk
                out[m_long] = list(idx_list)
        return out

    norm_outer_map = _normalize_vtx_map(outer_vertex_map)
    norm_inner_map = _normalize_vtx_map(inner_vertex_map)
    norm_lower_map = _normalize_vtx_map(lower_vertex_map)
    norm_cuff_map = _normalize_vtx_map(cuff_vertex_map)

    try:
        if abs(orig_frame - 0.0) > 1e-6:
            with qt.suspend_undo():
                cmds.currentTime(0.0, edit=True)

        # 全リグの対象メッシュと既存補助ジョイントを集める
        all_helper_jnts = []
        rig_targets = []
        for r in rigs:
            h_jnts = [it.get("joint_long") or it.get("joint_short") for it in (r.get("items") or [])]
            h_jnts = [(cmds.ls(j, long=True) or [j])[0] for j in h_jnts if j and cmds.objExists(j)]
            all_helper_jnts.extend(h_jnts)
            arm_l = r.get("arm_long") or ""
            fore_l = r.get("forearm_long") or ""
            seeds = [j for j in (arm_l, fore_l) if j and cmds.objExists(j)]
            if target_meshes:
                meshes = [(cmds.ls(m, long=True) or [m])[0] for m in target_meshes if m and cmds.objExists(m)]
            else:
                meshes = _find_skinned_meshes_for_joints(seeds + h_jnts)
            rig_targets.append((r, h_jnts, meshes))
            for m in meshes:
                if m not in seen_meshes:
                    seen_meshes.add(m)
                    touched_meshes.append(m)

        # スキンクラスタが存在しない場合（一時アンバインド中など）は明確に案内して中止する
        skinned_meshes = [m for m in touched_meshes if _get_skin_cluster_for_mesh(m)]
        if not skinned_meshes:
            raise RuntimeError(
                u"対象のスキンクラスタが見つかりません。先に「モデル / ボーン修正」タブで再バインドを実行してください。"
            )

        # インフルエンス追加前に導入前ベースライン JSON を保存（既存があれば上書きせず保護）
        for m in skinned_meshes:
            b_res = weight_backup.save_base_weights_if_missing(m, exclude_joints=all_helper_jnts)
            if b_res.get("saved"):
                saved_base_paths.append(b_res["path"])
            elif reset_from_base_before_apply and auto_assign_weights and weight_backup.has_base_weight_backup(m):
                # 再適用時は導入前ベースからやり直し、前回の補助ウェイト残骸を確実に消去する
                try:
                    weight_backup.restore_base_weights_before_helper(
                        m,
                        remove_helper_influences=False,
                        helper_joints=all_helper_jnts,
                    )
                except Exception as exc:
                    print("Helper bone base reset warning:", m, exc)

        # スキンクラスタへウェイト 0 で追加し、任意で役割別ウェイトを割り当てる
        for r, h_jnts, meshes in rig_targets:
            if not h_jnts or not meshes:
                continue
            bind_res = bind_helper_bones_to_meshes(
                helper_joints=h_jnts,
                target_meshes=meshes,
                seed_joints=[r.get("arm_long"), r.get("forearm_long")],
            )
            total_added += int(bind_res.get("added_pairs", 0))

            if auto_assign_weights:
                arm_l = r.get("arm_long") or ""
                fore_l = r.get("forearm_long") or ""
                hand_l = r.get("hand_long") or ""
                cuff_r = float(r.get("cuff_pos_ratio", 0.80))
                b_axis = r.get("bend_axis")
                b_sign = float(r.get("bend_sign", 1.0))
                axis_ov = ("{0}{1}".format("+" if b_sign >= 0.0 else "-", b_axis)) if b_axis else "auto"
                if arm_l and fore_l and cmds.objExists(arm_l) and cmds.objExists(fore_l):
                    for m in meshes:
                        w_res = assign_initial_elbow_weights(
                            mesh_path=m,
                            helper_joints=h_jnts,
                            arm_joint=arm_l,
                            forearm_joint=fore_l,
                            hand_joint=hand_l or None,
                            radius_ratio=weight_radius_ratio,
                            max_weight=max_weight,
                            inner_max_weight=inner_max_weight,
                            outer_vertex_indices=norm_outer_map.get(m),
                            inner_vertex_indices=norm_inner_map.get(m),
                            lower_vertex_indices=norm_lower_map.get(m),
                            cuff_vertex_indices=norm_cuff_map.get(m),
                            cuff_pos_ratio=cuff_r,
                            cuff_max_weight=cuff_max_weight,
                            smooth_iters=smooth_iters,
                            bend_axis_override=axis_ov,
                            flip_direction=False,
                        )
                        total_assigned_verts += int(w_res.get("assigned_vertices", 0))
                        total_outer_verts += int(w_res.get("outer_vertices", 0))
                        total_inner_verts += int(w_res.get("inner_vertices", 0))
                        total_lower_verts += int(w_res.get("lower_vertices", 0))
                        total_cuff_verts += int(w_res.get("cuff_vertices", 0))

            r["stage"] = "weighted"
            _save_rig_meta(r)

        # 補助ジョイント込みの最新ウェイトを専用 JSON へ保存する
        for m in touched_meshes:
            sc = _get_skin_cluster_for_mesh(m)
            if not sc:
                continue
            h_res = weight_backup.save_helper_weights(m, helper_joints=all_helper_jnts)
            if h_res.get("saved"):
                saved_helper_paths.append(h_res["path"])

        if restore_original_frame and abs(orig_frame - 0.0) > 1e-6:
            try:
                with qt.suspend_undo():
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
        "added_pairs": total_added,
        "assigned_vertices": total_assigned_verts,
        "outer_vertices": total_outer_verts,
        "inner_vertices": total_inner_verts,
        "lower_vertices": total_lower_verts,
        "cuff_vertices": total_cuff_verts,
        "meshes": touched_meshes,
        "saved_base_paths": saved_base_paths,
        "saved_helper_paths": saved_helper_paths,
    }


def build_elbow_helper_rig(
    arm_joint,
    forearm_joint,
    shoulder_joint=None,
    side="left",
    driver_mode=DRIVER_MODE_LINEAR,
    include_outer=True,
    include_lower=True,
    include_cuff=True,
    include_inner=False,
    rig_style="two_stage",
    surface_offset_ratio=0.18,
    parent_mode="arm",
    cuff_pos_ratio=0.80,
    rot_follow_ratio=0.5,
    lower_rot_follow_ratio=0.10,
    push_out_ratio=0.10,
    push_lower_ratio=0.08,
    push_in_ratio=0.06,
    scale_boost=0.06,
    lower_scale_boost=0.12,
    ctrl_size_scale=1.0,
    ctrl_shape=None,
    ctrl_line_width=2.0,
    bend_axis_override="auto",
    flip_direction=False,
    bind_to_meshes=True,
    target_meshes=None,
    replace_existing=True,
    restore_original_frame=True,
):
    """後方互換 API：0F 基準で補助ジョイント作成・コントローラー接続・任意スキン追加を一括実行する。"""
    step1 = create_elbow_helper_joints(
        arm_joint=arm_joint,
        forearm_joint=forearm_joint,
        shoulder_joint=shoulder_joint,
        side=side,
        include_outer=include_outer,
        include_lower=include_lower,
        include_cuff=include_cuff,
        include_inner=include_inner,
        rig_style=rig_style,
        surface_offset_ratio=surface_offset_ratio,
        parent_mode=parent_mode,
        cuff_pos_ratio=cuff_pos_ratio,
        rot_follow_ratio=rot_follow_ratio,
        lower_rot_follow_ratio=lower_rot_follow_ratio,
        push_out_ratio=push_out_ratio,
        push_lower_ratio=push_lower_ratio,
        push_in_ratio=push_in_ratio,
        scale_boost=scale_boost,
        lower_scale_boost=lower_scale_boost,
        bend_axis_override=bend_axis_override,
        flip_direction=flip_direction,
        replace_existing=replace_existing,
        restore_original_frame=False,
    )
    step2 = attach_elbow_helper_controllers(
        rig_id=step1["rig_id"],
        driver_mode=driver_mode,
        rot_follow_ratio=rot_follow_ratio,
        lower_rot_follow_ratio=lower_rot_follow_ratio,
        push_out_ratio=push_out_ratio,
        push_lower_ratio=push_lower_ratio,
        push_in_ratio=push_in_ratio,
        scale_boost=scale_boost,
        lower_scale_boost=lower_scale_boost,
        ctrl_size_scale=ctrl_size_scale,
        ctrl_shape=ctrl_shape,
        ctrl_line_width=ctrl_line_width,
        bend_axis_override=bend_axis_override,
        flip_direction=flip_direction,
        restore_original_frame=False,
    )
    bind_info = {"added_pairs": 0, "meshes": []}
    if bind_to_meshes:
        bind_info = apply_elbow_helper_skin_and_weights(
            rig_id=step1["rig_id"],
            target_meshes=target_meshes,
            auto_assign_weights=False,
            restore_original_frame=restore_original_frame,
        )
    elif restore_original_frame:
        try:
            with qt.suspend_undo():
                cmds.currentTime(0.0, edit=True)
        except Exception:
            pass

    return {
        "rig_id": step2["rig_id"],
        "side": step2["side"],
        "driver_mode": step2["driver_mode"],
        "helper_joints": step2["helper_joints"],
        "controllers": step2["controllers"],
        "pose_interpolator": step2["pose_interpolator"],
        "bend_axis": step2["bend_axis"],
        "bend_sign": step2["bend_sign"],
        "axis_source": step2["axis_source"],
        "bind_info": bind_info,
        "executed_frame": 0.0,
    }


def list_elbow_rbf_poses(rig_id=None):
    """構築済み肘リグ（poseInterpolator モード）の RBF ポーズ一覧を返す。"""
    poses = []
    for rig in list_existing_elbow_rigs():
        if rig_id and rig.get("rig_id") != rig_id:
            continue
        if rig.get("driver_mode") != DRIVER_MODE_RBF:
            continue
        for entry in (rig.get("rbf_poses") or []):
            row = dict(entry)
            row["rig_id"] = rig.get("rig_id")
            row["side"] = rig.get("side")
            poses.append(row)
    return poses


def add_elbow_rbf_pose(rig_id, pose_name="", falloff=180.0):
    """poseInterpolator モード時、現在の肘ポーズと簡易コントローラー手動調整値から新規 RBF ポーズを登録する。"""
    target_rig = None
    for rig in list_existing_elbow_rigs():
        if rig.get("rig_id") == rig_id:
            target_rig = rig
            break
    if target_rig is None:
        raise RuntimeError(u"対象の肘補助ボーンリグが見つかりません。先に作成してください。")
    if target_rig.get("driver_mode") != DRIVER_MODE_RBF:
        raise RuntimeError(u"RBF ポーズ登録は poseInterpolator（RBF ソルバー）方式で構築したリグのみ対応しています。")

    pi_shape = target_rig.get("pose_interpolator") or ""
    fore_long = target_rig.get("forearm_long") or ""
    if not pi_shape or not cmds.objExists(pi_shape):
        raise RuntimeError(u"poseInterpolator ノードが見つかりません。")
    if not fore_long or not cmds.objExists(fore_long):
        raise RuntimeError(u"前腕ボーン（ForeArm）が見つかりません。")

    # 現在フレームの前腕回転と 0F ニュートラルの差を確認する
    cur_rot = cmds.getAttr(fore_long + ".rotate")[0]
    cur_rot_deg = (float(cur_rot[0]), float(cur_rot[1]), float(cur_rot[2]))
    rest_rot_deg = tuple(float(v) for v in (target_rig.get("rest_rot_deg") or [0.0, 0.0, 0.0]))
    rot_diff = max(abs(cur_rot_deg[i] - rest_rot_deg[i]) for i in range(3))
    if rot_diff < 2.0:
        raise RuntimeError(u"0F 基準姿勢とほぼ同じ角度です。腕を曲げたフレームでコントローラーを調整してから登録してください。")

    rot_order_idx = int(target_rig.get("rotate_order_idx", cmds.getAttr(fore_long + ".rotateOrder")))
    q_cur = _euler_to_quat_om2(cur_rot_deg, rot_order_idx)

    # 既存 pose インデックスの空きスロットを決定する
    used_pose_indices = cmds.getAttr(pi_shape + ".pose", multiIndices=True) or [0]
    next_pose_idx = max(used_pose_indices) + 1

    existing_poses = list(target_rig.get("rbf_poses") or [])
    safe_label = re.sub(r"[^A-Za-z0-9_]+", "_", str(pose_name or "").strip()).strip("_")
    if not safe_label:
        safe_label = "pose_f{0}".format(int(round(float(cmds.currentTime(query=True)))))
    pose_id = "rbf_{0}_{1}".format(next_pose_idx, safe_label)
    while any(p.get("pose_id") == pose_id for p in existing_poses):
        pose_id = pose_id + "_x"

    # 各コントローラーの現在合成後 offsetParentMatrix（手動調整込み）を算出する
    item_targets = []
    for item in (target_rig.get("items") or []):
        ctrl_p = item.get("ctrl_long") or item.get("ctrl_short") or ""
        bm_node = item.get("blend_matrix") or ""
        if not ctrl_p or not cmds.objExists(ctrl_p) or not bm_node or not cmds.objExists(bm_node):
            continue
        cur_ctrl_local = _local_matrix_om2(ctrl_p)
        cur_opm = _get_offset_parent_matrix_om2(ctrl_p)
        # M_ctrl_local * M_cur_opm が、ローカル TRS を 0/0/1 に戻したときの厳密な目標 offsetParentMatrix
        target_opm = cur_ctrl_local * cur_opm
        used_bm_indices = cmds.getAttr(bm_node + ".target", multiIndices=True) or []
        next_bm_idx = (max(used_bm_indices) + 1) if used_bm_indices else 0
        item_targets.append({
            "item": item,
            "ctrl_p": ctrl_p,
            "bm_node": bm_node,
            "bm_idx": int(next_bm_idx),
            "target_opm": target_opm,
        })

    if not item_targets:
        raise RuntimeError(u"調整対象のコントローラーが見つかりません。")

    # poseInterpolator へ新規ポーズを追加する
    cmds.setAttr("{0}.pose[{1}].poseName".format(pi_shape, next_pose_idx), pose_id, type="string")
    cmds.setAttr("{0}.pose[{1}].poseRotation[0]".format(pi_shape, next_pose_idx), [q_cur.x, q_cur.y, q_cur.z, q_cur.w], type="doubleArray")
    cmds.setAttr("{0}.pose[{1}].poseTranslation[0]".format(pi_shape, next_pose_idx), [0.0, 0.0, 0.0], type="doubleArray")
    cmds.setAttr("{0}.pose[{1}].poseType".format(pi_shape, next_pose_idx), 0)
    cmds.setAttr("{0}.pose[{1}].poseRotationFalloff".format(pi_shape, next_pose_idx), max(10.0, min(180.0, float(falloff))))
    cmds.setAttr("{0}.pose[{1}].poseFalloff".format(pi_shape, next_pose_idx), 1.0)
    cmds.setAttr("{0}.pose[{1}].isEnabled".format(pi_shape, next_pose_idx), True)
    cmds.setAttr("{0}.pose[{1}].isIndependent".format(pi_shape, next_pose_idx), False)

    # 各コントローラーの blendMatrix へ接続し、コントローラーのローカル TRS をクリーン 0 へ戻す
    side_norm = target_rig.get("side", "left")
    target_links = []
    for rec in item_targets:
        ctrl_p = rec["ctrl_p"]
        bm_node = rec["bm_node"]
        bm_idx = rec["bm_idx"]
        var_key = rec["item"].get("variant", "outer")
        j_short = rec["item"].get("joint_short", "ElbowHelper")
        node_prefix = "siwe_{0}".format(re.sub(r"[^A-Za-z0-9_]+", "_", j_short))

        _connect_pose_interpolator_target_to_ctrl(
            pi_shape=pi_shape,
            pose_idx=next_pose_idx,
            bm_node=bm_node,
            bm_target_idx=bm_idx,
            target_opm_mat=rec["target_opm"],
            enable_plug=ctrl_p + ".autoEnable",
            side=side_norm,
            variant=var_key,
            rig_id=rig_id,
            node_prefix=node_prefix,
            rbf_pose_id=pose_id,
        )

        # コントローラーのローカル値をリセット（キー接続がない場合のみ安全にリセット）
        try:
            cmds.setAttr(ctrl_p + ".translate", 0.0, 0.0, 0.0, type="double3")
            cmds.setAttr(ctrl_p + ".rotate", 0.0, 0.0, 0.0, type="double3")
            cmds.setAttr(ctrl_p + ".scale", 1.0, 1.0, 1.0, type="double3")
        except Exception:
            pass

        target_links.append({
            "bm_node": bm_node,
            "target_index": bm_idx,
            "ctrl_short": _short_name(ctrl_p),
        })

    pose_entry = {
        "pose_id": pose_id,
        "label": str(pose_name or safe_label),
        "pose_index": int(next_pose_idx),
        "frame": float(cmds.currentTime(query=True)),
        "is_preset": False,
        "target_links": target_links,
    }
    existing_poses.append(pose_entry)
    target_rig["rbf_poses"] = existing_poses
    _save_rig_meta(target_rig)
    return pose_entry


def remove_elbow_rbf_pose(rig_id, pose_id):
    """指定 ID の肘 RBF ポーズを poseInterpolator と blendMatrix からクリーン削除する。"""
    target_rig = None
    for rig in list_existing_elbow_rigs():
        if rig.get("rig_id") == rig_id:
            target_rig = rig
            break
    if target_rig is None:
        return False

    poses = list(target_rig.get("rbf_poses") or [])
    removed_entry = None
    remaining = []
    for p in poses:
        if p.get("pose_id") == pose_id:
            removed_entry = p
        else:
            remaining.append(p)
    if removed_entry is None:
        return False

    pi_shape = target_rig.get("pose_interpolator") or ""
    p_idx = removed_entry.get("pose_index")

    # poseInterpolator 上の該当ポーズを無効化・削除する
    if pi_shape and cmds.objExists(pi_shape) and p_idx is not None:
        try:
            cmds.setAttr("{0}.pose[{1}].isEnabled".format(pi_shape, p_idx), False)
        except Exception:
            pass

    # blendMatrix 側のターゲット接続を解除する
    links = removed_entry.get("target_links")
    if not links:
        # 初期プリセットの場合は全 item の target_index を使う
        t_idx = removed_entry.get("target_index")
        links = [
            {"bm_node": it.get("blend_matrix"), "target_index": t_idx}
            for it in (target_rig.get("items") or [])
            if it.get("blend_matrix") and t_idx is not None
        ]
    for lk in links:
        bm = lk.get("bm_node")
        idx = lk.get("target_index")
        if bm and cmds.objExists(bm) and idx is not None:
            w_plug = "{0}.target[{1}].weight".format(bm, idx)
            if cmds.objExists(w_plug):
                for src in (cmds.listConnections(w_plug, source=True, destination=False, plugs=True) or []):
                    try:
                        cmds.disconnectAttr(src, w_plug)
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

    # 該当 pose_id タグ付き RBF DG ノードを削除する
    for attr_p in (cmds.ls("*." + HELPER_RBF_POSE_ID_ATTR, recursive=True) or []):
        node = attr_p.split(".")[0]
        if cmds.objExists(node) and _get_string_attr(node, HELPER_RBF_POSE_ID_ATTR, "") == pose_id:
            if _get_string_attr(node, HELPER_RIG_ID_ATTR, "") == rig_id:
                try:
                    cmds.delete(node)
                except Exception:
                    pass

    target_rig["rbf_poses"] = remaining
    _save_rig_meta(target_rig)
    return True


def _extract_pure_rotation_mat(mat):
    """4x4 MMatrix の上 3x3 から各行を正規化した純粋な回転行列（4x4）を抽出する。"""
    rows = []
    for r in range(3):
        vx, vy, vz = float(mat[r * 4 + 0]), float(mat[r * 4 + 1]), float(mat[r * 4 + 2])
        ln = math.sqrt(vx * vx + vy * vy + vz * vz)
        if ln > 1e-8:
            rows.append((vx / ln, vy / ln, vz / ln))
        else:
            rows.append((1.0 if r == 0 else 0.0, 1.0 if r == 1 else 0.0, 1.0 if r == 2 else 0.0))
    return om2.MMatrix([
        rows[0][0], rows[0][1], rows[0][2], 0.0,
        rows[1][0], rows[1][1], rows[1][2], 0.0,
        rows[2][0], rows[2][1], rows[2][2], 0.0,
        0.0, 0.0, 0.0, 1.0,
    ])


def _mirror_yz_matrix():
    """YZ 平面（X 符号反転）の鏡映 4x4 行列を返す。"""
    return om2.MMatrix([
        -1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ])


def _node_base_world_matrix(node_path):
    """ノードのローカル TRS が単位値（0/0/1）のときのワールド行列（opm * parentWorld）を返す。"""
    opm = _get_offset_parent_matrix_om2(node_path)
    parents = cmds.listRelatives(node_path, parent=True, fullPath=True) or []
    if parents and cmds.objExists(parents[0]):
        parent_w = _world_matrix_om2(parents[0])
        return opm * parent_w
    return opm


def _is_attr_writable(node_path, attr_name):
    plug = "{0}.{1}".format(node_path, attr_name)
    if not cmds.objExists(plug):
        return False
    try:
        if cmds.getAttr(plug, lock=True):
            return False
        if cmds.listConnections(plug, source=True, destination=False):
            return False
    except Exception:
        return False
    return True


def _resolve_lr_rig_pair(direction="l2r"):
    """direction（'l2r' / 'r2l'）に応じて (src_rig, dst_rig) のタプルを返す。"""
    rigs_by_side = {}
    for r in list_existing_elbow_rigs():
        sk = r.get("side")
        if sk in ("left", "right") and sk not in rigs_by_side:
            rigs_by_side[sk] = r
    if "left" not in rigs_by_side or "right" not in rigs_by_side:
        raise RuntimeError(u"左右両方の補助ジョイントリグが必要です。先に左腕・右腕の両方を作成してください。")
    is_r2l = str(direction or "l2r").lower() in ("r2l", "right_to_left", "right")
    if is_r2l:
        return rigs_by_side["right"], rigs_by_side["left"]
    return rigs_by_side["left"], rigs_by_side["right"]


def mirror_elbow_helper_adjustments(direction="l2r", restore_original_frame=True):
    """片側で調整した補助ジョイント・コントローラーの位置／回転／スケールおよび駆動属性を YZ 平面基準で反対側へミラーする。"""
    src_rig, dst_rig = _resolve_lr_rig_pair(direction=direction)

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    mirrored_count = 0
    mirrored_variants = []
    mirrored_attrs = 0
    dst_meta_dirty = False
    src_meta_dirty = False
    flip_yz = _mirror_yz_matrix()

    try:
        if abs(orig_frame - 0.0) > 1e-6:
            with qt.suspend_undo():
                cmds.currentTime(0.0, edit=True)

        src_items = {it.get("variant"): it for it in (src_rig.get("items") or []) if it.get("variant")}
        dst_items_list = list(dst_rig.get("items") or [])
        dst_items = {it.get("variant"): it for it in dst_items_list if it.get("variant")}

        for var_key, s_it in src_items.items():
            d_it = dst_items.get(var_key)
            if d_it is None:
                continue

            s_ctrl = s_it.get("ctrl_long") or s_it.get("ctrl_short") or ""
            d_ctrl = d_it.get("ctrl_long") or d_it.get("ctrl_short") or ""
            s_jnt = s_it.get("joint_long") or s_it.get("joint_short") or ""
            d_jnt = d_it.get("joint_long") or d_it.get("joint_short") or ""
            s_base = s_it.get("base_joint_long") or s_it.get("base_joint_short") or ""
            d_base = d_it.get("base_joint_long") or d_it.get("base_joint_short") or ""

            has_ctrls = bool(s_ctrl and cmds.objExists(s_ctrl) and d_ctrl and cmds.objExists(d_ctrl))
            has_bases = bool(s_base and cmds.objExists(s_base) and d_base and cmds.objExists(d_base))

            # 2 段構造で紫ベースジョイント（肘ピボット）が手動調整されている場合は先にベースをミラーする
            if has_bases:
                s_base_l = (cmds.ls(s_base, long=True) or [s_base])[0]
                d_base_l = (cmds.ls(d_base, long=True) or [d_base])[0]
                s_bt = cmds.getAttr(s_base_l + ".translate")[0]
                s_br = cmds.getAttr(s_base_l + ".rotate")[0]
                base_moved = (max(abs(v) for v in s_bt) > 1e-5) or (max(abs(v) for v in s_br) > 1e-4)
                if base_moved:
                    sb_wmat = _world_matrix_om2(s_base_l)
                    tb_pos_w = om2.MPoint(-float(sb_wmat[12]), float(sb_wmat[13]), float(sb_wmat[14]))
                    sb_base_w = _node_base_world_matrix(s_base_l)
                    db_base_w = _node_base_world_matrix(d_base_l)
                    r_sb_base = _extract_pure_rotation_mat(sb_base_w)
                    r_sb_cur = _extract_pure_rotation_mat(sb_wmat)
                    db_delta_w = flip_yz * (r_sb_base.inverse() * r_sb_cur) * flip_yz
                    r_db_base = _extract_pure_rotation_mat(db_base_w)
                    if has_ctrls:
                        local_b_pt = tb_pos_w * db_base_w.inverse()
                        r_db_local = r_db_base * db_delta_w * r_db_base.inverse()
                        db_ro = int(cmds.getAttr(d_base_l + ".rotateOrder"))
                        e_db = om2.MTransformationMatrix(r_db_local).rotation(asQuaternion=False)
                        e_db.reorderIt(db_ro)
                        if all(_is_attr_writable(d_base_l, "translate" + ch) for ch in ("X", "Y", "Z")):
                            cmds.setAttr(d_base_l + ".translate", float(local_b_pt.x), float(local_b_pt.y), float(local_b_pt.z), type="double3")
                        if all(_is_attr_writable(d_base_l, "rotate" + ch) for ch in ("X", "Y", "Z")):
                            cmds.setAttr(d_base_l + ".rotate", math.degrees(e_db.x), math.degrees(e_db.y), math.degrees(e_db.z), type="double3")
                    else:
                        sb_parents = cmds.listRelatives(s_base_l, parent=True, fullPath=True) or []
                        db_parents = cmds.listRelatives(d_base_l, parent=True, fullPath=True) or []
                        db_parent_w = _world_matrix_om2(db_parents[0]) if (db_parents and cmds.objExists(db_parents[0])) else om2.MMatrix()
                        r_db_target_w = r_db_base * db_delta_w
                        target_b_wmat = om2.MMatrix([
                            r_db_target_w[0], r_db_target_w[1], r_db_target_w[2], 0.0,
                            r_db_target_w[4], r_db_target_w[5], r_db_target_w[6], 0.0,
                            r_db_target_w[8], r_db_target_w[9], r_db_target_w[10], 0.0,
                            float(tb_pos_w.x), float(tb_pos_w.y), float(tb_pos_w.z), 1.0,
                        ])
                        new_db_opm = target_b_wmat * db_parent_w.inverse()
                        cmds.setAttr(d_base_l + ".translate", 0.0, 0.0, 0.0, type="double3")
                        cmds.setAttr(d_base_l + ".rotate", 0.0, 0.0, 0.0, type="double3")
                        cmds.setAttr(d_base_l + ".jointOrient", 0.0, 0.0, 0.0, type="double3")
                        cmds.setAttr(d_base_l + ".offsetParentMatrix", _mat_to_list16(new_db_opm), type="matrix")
                        d_it["base_pivot_mat"] = _mat_to_list16(new_db_opm)
                        dst_meta_dirty = True
                        if sb_parents and cmds.objExists(sb_parents[0]):
                            sb_parent_w = _world_matrix_om2(sb_parents[0])
                            s_it["base_pivot_mat"] = _mat_to_list16(sb_wmat * sb_parent_w.inverse())
                            src_meta_dirty = True

            if has_ctrls:
                src_node = (cmds.ls(s_ctrl, long=True) or [s_ctrl])[0]
                dst_node = (cmds.ls(d_ctrl, long=True) or [d_ctrl])[0]
            elif s_jnt and cmds.objExists(s_jnt) and d_jnt and cmds.objExists(d_jnt):
                src_node = (cmds.ls(s_jnt, long=True) or [s_jnt])[0]
                dst_node = (cmds.ls(d_jnt, long=True) or [d_jnt])[0]
            else:
                continue

            # ワールド位置を YZ 平面（X 符号反転）でミラーし、ターゲット基準空間へ逆変換する
            s_wmat = _world_matrix_om2(src_node)
            s_pos_w = (float(s_wmat[12]), float(s_wmat[13]), float(s_wmat[14]))
            target_pos_w = om2.MPoint(-s_pos_w[0], s_pos_w[1], s_pos_w[2])

            s_base_w = _node_base_world_matrix(src_node)
            d_base_w = _node_base_world_matrix(dst_node)
            d_base_inv = d_base_w.inverse()

            # ワールド差分回転を YZ 鏡映共役変換（F * dR * F）して純粋な右手系回転を算出する
            r_s_base = _extract_pure_rotation_mat(s_base_w)
            r_s_cur = _extract_pure_rotation_mat(s_wmat)
            delta_r_world = r_s_base.inverse() * r_s_cur
            mirrored_delta_world = flip_yz * delta_r_world * flip_yz

            r_d_base = _extract_pure_rotation_mat(d_base_w)
            r_d_local = r_d_base * mirrored_delta_world * r_d_base.inverse()

            d_rot_order = int(cmds.getAttr(dst_node + ".rotateOrder"))
            tm_rot = om2.MTransformationMatrix(r_d_local)
            e_rot = tm_rot.rotation(asQuaternion=False)
            e_rot.reorderIt(d_rot_order)
            rot_deg = (math.degrees(e_rot.x), math.degrees(e_rot.y), math.degrees(e_rot.z))

            s_scale = cmds.getAttr(src_node + ".scale")[0]

            if has_ctrls:
                local_pt = target_pos_w * d_base_inv
                if all(_is_attr_writable(dst_node, "translate" + ch) for ch in ("X", "Y", "Z")):
                    cmds.setAttr(dst_node + ".translate", float(local_pt.x), float(local_pt.y), float(local_pt.z), type="double3")
                if all(_is_attr_writable(dst_node, "rotate" + ch) for ch in ("X", "Y", "Z")):
                    cmds.setAttr(dst_node + ".rotate", float(rot_deg[0]), float(rot_deg[1]), float(rot_deg[2]), type="double3")
                if all(_is_attr_writable(dst_node, "scale" + ch) for ch in ("X", "Y", "Z")):
                    cmds.setAttr(dst_node + ".scale", float(s_scale[0]), float(s_scale[1]), float(s_scale[2]), type="double3")

                # 駆動パラメータ属性（Linear モード等）も反対側コントローラーへコピーする
                for attr_n in ("autoEnable", "rotFollowRatio", "pushOutAmount", "scaleBoost"):
                    s_plug = "{0}.{1}".format(src_node, attr_n)
                    d_plug = "{0}.{1}".format(dst_node, attr_n)
                    if cmds.objExists(s_plug) and cmds.objExists(d_plug) and _is_attr_writable(dst_node, attr_n):
                        try:
                            cmds.setAttr(d_plug, float(cmds.getAttr(s_plug)))
                            mirrored_attrs += 1
                        except Exception:
                            pass
            else:
                # ステップ 1 直後（コントローラー未作成）は offsetParentMatrix と base_rest_mat へ反映しステップ 2 後も位置維持する
                s_parents = cmds.listRelatives(src_node, parent=True, fullPath=True) or []
                d_parents = cmds.listRelatives(dst_node, parent=True, fullPath=True) or []
                d_parent_w = _world_matrix_om2(d_parents[0]) if (d_parents and cmds.objExists(d_parents[0])) else om2.MMatrix()

                r_d_target_w = r_d_base * mirrored_delta_world
                target_wmat = om2.MMatrix([
                    r_d_target_w[0], r_d_target_w[1], r_d_target_w[2], 0.0,
                    r_d_target_w[4], r_d_target_w[5], r_d_target_w[6], 0.0,
                    r_d_target_w[8], r_d_target_w[9], r_d_target_w[10], 0.0,
                    float(target_pos_w.x), float(target_pos_w.y), float(target_pos_w.z), 1.0,
                ])
                new_d_opm = target_wmat * d_parent_w.inverse()
                cmds.setAttr(dst_node + ".translate", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(dst_node + ".rotate", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(dst_node + ".jointOrient", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(dst_node + ".offsetParentMatrix", _mat_to_list16(new_d_opm), type="matrix")
                if all(_is_attr_writable(dst_node, "scale" + ch) for ch in ("X", "Y", "Z")):
                    cmds.setAttr(dst_node + ".scale", float(s_scale[0]), float(s_scale[1]), float(s_scale[2]), type="double3")
                d_it["base_rest_mat"] = _mat_to_list16(new_d_opm)
                dst_meta_dirty = True

                # ソース側ジョイントも移動分を base_rest_mat へ同期しておく
                if s_parents and cmds.objExists(s_parents[0]):
                    s_parent_w = _world_matrix_om2(s_parents[0])
                    s_new_opm = s_wmat * s_parent_w.inverse()
                    s_it["base_rest_mat"] = _mat_to_list16(s_new_opm)
                    src_meta_dirty = True

            mirrored_count += 1
            mirrored_variants.append(var_key)

        if dst_meta_dirty:
            _save_rig_meta(dst_rig)
        if src_meta_dirty:
            _save_rig_meta(src_rig)

        if restore_original_frame and abs(orig_frame - 0.0) > 1e-6:
            try:
                with qt.suspend_undo():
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
        "direction": "r2l" if src_rig.get("side") == "right" else "l2r",
        "mirrored_count": mirrored_count,
        "mirrored_variants": mirrored_variants,
        "mirrored_attrs": mirrored_attrs,
    }


def mirror_elbow_helper_weights(direction="l2r", target_meshes=None, restore_original_frame=True):
    """片側の補助ジョイントウェイトを YZ 平面反転の最近傍頂点と反対側補助ジョイントへミラーコピーする。"""
    src_rig, dst_rig = _resolve_lr_rig_pair(direction=direction)

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    total_updated_verts = 0
    touched_meshes = []

    try:
        if abs(orig_frame - 0.0) > 1e-6:
            with qt.suspend_undo():
                cmds.currentTime(0.0, edit=True)

        src_items = {it.get("variant"): it for it in (src_rig.get("items") or []) if it.get("variant")}
        dst_items = {it.get("variant"): it for it in (dst_rig.get("items") or []) if it.get("variant")}

        joint_pairs = []
        all_helpers = []
        for var_key, s_it in src_items.items():
            d_it = dst_items.get(var_key)
            if d_it is None:
                continue
            sj = s_it.get("joint_long") or s_it.get("joint_short") or ""
            dj = d_it.get("joint_long") or d_it.get("joint_short") or ""
            if sj and cmds.objExists(sj) and dj and cmds.objExists(dj):
                sj_l = (cmds.ls(sj, long=True) or [sj])[0]
                dj_l = (cmds.ls(dj, long=True) or [dj])[0]
                joint_pairs.append((var_key, sj_l, dj_l))
                all_helpers.extend([sj_l, dj_l])

        if not joint_pairs:
            raise RuntimeError(u"左右で対応する補助ジョイントペアが見つかりません。")

        if target_meshes:
            meshes = [(cmds.ls(m, long=True) or [m])[0] for m in target_meshes if m and cmds.objExists(m)]
        else:
            meshes = _find_skinned_meshes_for_joints(all_helpers)

        skinned_meshes = [m for m in meshes if _get_skin_cluster_for_mesh(m)]
        if not skinned_meshes:
            raise RuntimeError(u"補助ジョイントウェイトをミラーするスキンクラスタが見つかりません。")

        # ソース腕のワールド X 符号で左右どちらの半空間かを判定する
        src_arm = src_rig.get("arm_long") or ""
        dst_arm = dst_rig.get("arm_long") or ""
        src_arm_x = float(cmds.xform(src_arm, query=True, worldSpace=True, translation=True)[0]) if (src_arm and cmds.objExists(src_arm)) else 1.0
        dst_arm_x = float(cmds.xform(dst_arm, query=True, worldSpace=True, translation=True)[0]) if (dst_arm and cmds.objExists(dst_arm)) else -src_arm_x
        dst_sign = 1.0 if dst_arm_x >= 0.0 else -1.0
        arm_len = max(1.0, float(src_rig.get("arm_length", 10.0)))
        max_match_dist = max(1.0, arm_len * 0.25)
        max_match_dist_sq = max_match_dist * max_match_dist
        cell_size = max(0.5, arm_len * 0.12)

        for mesh_path in skinned_meshes:
            sc = _get_skin_cluster_for_mesh(mesh_path)
            shape_dag = get_visible_mesh_dag(mesh_path)
            if not sc or shape_dag is None:
                continue

            sel = om2.MSelectionList()
            sel.add(sc)
            skin_fn = om2Anim.MFnSkinCluster(sel.getDependNode(0))
            inf_dags = skin_fn.influenceObjects()
            inf_longs = [d.fullPathName() for d in inf_dags]
            inf_count = len(inf_longs)
            inf_idx_map = {lp: idx for idx, lp in enumerate(inf_longs)}

            idx_pairs = []
            for _vk, sj_l, dj_l in joint_pairs:
                if sj_l in inf_idx_map and dj_l in inf_idx_map:
                    idx_pairs.append((inf_idx_map[sj_l], inf_idx_map[dj_l]))
            if not idx_pairs:
                continue

            src_h_indices = {sp for sp, _dp in idx_pairs}
            dst_h_indices = {dp for _sp, dp in idx_pairs}

            mesh_fn = om2.MFnMesh(shape_dag)
            num_verts = int(mesh_fn.numVertices)
            pts = mesh_fn.getPoints(om2.MSpace.kWorld)
            pts_xyz = [(float(pts[i].x), float(pts[i].y), float(pts[i].z)) for i in range(num_verts)]

            comp_fn = om2.MFnSingleIndexedComponent()
            vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
            comp_fn.addElements(list(range(num_verts)))
            raw_weights, stride = skin_fn.getWeights(shape_dag, vtx_comp)
            stride = int(stride) if stride else inf_count

            max_inf = 0
            try:
                if cmds.getAttr(sc + ".maintainMaxInfluences"):
                    max_inf = int(cmds.getAttr(sc + ".maxInfluences"))
            except Exception:
                max_inf = 0

            # 空間ハッシュグリッドへ全頂点を登録して最近傍ミラー頂点を高速探索する
            grid = {}
            for vi, p in enumerate(pts_xyz):
                key = (
                    int(math.floor(p[0] / cell_size)),
                    int(math.floor(p[1] / cell_size)),
                    int(math.floor(p[2] / cell_size)),
                )
                grid.setdefault(key, []).append(vi)

            def _find_nearest_vtx(mx, my, mz):
                cx = int(math.floor(mx / cell_size))
                cy = int(math.floor(my / cell_size))
                cz = int(math.floor(mz / cell_size))
                best_vi = -1
                best_d2 = max_match_dist_sq
                for rad in (1, 2):
                    for dx in range(-rad, rad + 1):
                        for dy in range(-rad, rad + 1):
                            for dz in range(-rad, rad + 1):
                                if rad == 2 and max(abs(dx), abs(dy), abs(dz)) < 2:
                                    continue
                                bucket = grid.get((cx + dx, cy + dy, cz + dz))
                                if not bucket:
                                    continue
                                for cand in bucket:
                                    cp = pts_xyz[cand]
                                    d2 = (cp[0] - mx) ** 2 + (cp[1] - my) ** 2 + (cp[2] - mz) ** 2
                                    if d2 < best_d2:
                                        best_d2 = d2
                                        best_vi = cand
                    if best_vi >= 0:
                        return best_vi
                return best_vi

            new_flat = om2.MDoubleArray(num_verts * inf_count, 0.0)
            mesh_updated = 0

            for vi in range(num_verts):
                off = vi * stride
                vec = [float(raw_weights[off + j]) for j in range(inf_count)]
                px, py, pz = pts_xyz[vi]

                # ターゲット側半空間の頂点のみミラー更新対象にする（元側・反対半空間は触らない）
                in_dst_half = (px * dst_sign) >= -0.05
                if in_dst_half:
                    src_vi = _find_nearest_vtx(-px, py, pz)
                    if src_vi >= 0:
                        s_off = src_vi * stride
                        mirrored_map = {}
                        src_h_sum = 0.0
                        for sp, dp in idx_pairs:
                            sw = float(raw_weights[s_off + sp])
                            if sw > DUST_EPS:
                                mirrored_map[dp] = sw
                                src_h_sum += sw

                        cur_dst_h_sum = sum(vec[dp] for dp in dst_h_indices)
                        if src_h_sum > DUST_EPS or cur_dst_h_sum > DUST_EPS:
                            cap = min(0.95, src_h_sum)
                            if src_h_sum > cap and src_h_sum > DUST_EPS:
                                k = cap / src_h_sum
                                mirrored_map = {dp: w * k for dp, w in mirrored_map.items()}
                                src_h_sum = cap

                            remain = max(0.0, 1.0 - src_h_sum)
                            non_dst_h_sum = sum(vec[j] for j in range(inf_count) if j not in dst_h_indices)
                            out_vec = []
                            if non_dst_h_sum > DUST_EPS:
                                scale_r = remain / non_dst_h_sum
                                for j in range(inf_count):
                                    if j in dst_h_indices:
                                        out_vec.append(mirrored_map.get(j, 0.0))
                                    else:
                                        out_vec.append(vec[j] * scale_r)
                            else:
                                for j in range(inf_count):
                                    out_vec.append(mirrored_map.get(j, 0.0))
                            vec = clean_and_normalize_weight_vector(out_vec, max_influences=max_inf)
                            mesh_updated += 1

                dst_off = vi * inf_count
                for j in range(inf_count):
                    new_flat[dst_off + j] = vec[j]

            if mesh_updated > 0:
                inf_indices = om2.MIntArray(list(range(inf_count)))
                set_weights_without_norm_warning(skin_fn, shape_dag, vtx_comp, inf_indices, new_flat)
                weight_backup.save_helper_weights(mesh_path, helper_joints=all_helpers)
                total_updated_verts += mesh_updated
                touched_meshes.append(mesh_path)

        if restore_original_frame and abs(orig_frame - 0.0) > 1e-6:
            try:
                with qt.suspend_undo():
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
        "direction": "r2l" if src_rig.get("side") == "right" else "l2r",
        "updated_vertices": total_updated_verts,
        "meshes": touched_meshes,
    }


def _compute_variant_rest_offset_fore(var_key, geo, arm_len, fore_len, style_norm, surf_off, cuff_ratio):
    """現在の骨格解析結果と設定から、各補助バリアントの 0F 前腕ローカル基準オフセットを算出する。"""
    eff_surf = surf_off if style_norm == "two_stage" else min(surf_off, 0.04)
    if var_key == "outer":
        return _vec_scale(geo["out_dir_fore"], arm_len * eff_surf)
    if var_key == "inner":
        return _vec_scale(geo["in_dir_fore"], arm_len * eff_surf)
    if var_key == "lower":
        return _vec_add(
            _vec_scale(geo["lower_radial_fore"], arm_len * max(0.04, eff_surf * 0.85)),
            _vec_scale(geo["v_lower_fore"], fore_len * 0.12),
        )
    if var_key == "cuff":
        return _vec_scale(geo["v_lower_fore"], fore_len * cuff_ratio)
    return (0.0, 0.0, 0.0)


def sync_elbow_helpers_after_bone_edit(rig_id=None, restore_original_frame=True):
    """骨格位置・角度変更後に、ウェイトとコントローラー手動調整を保って補助ジョイント・駆動を最新位置へ再同期する。"""
    rigs = [r for r in list_existing_elbow_rigs() if (not rig_id or r.get("rig_id") == rig_id)]
    if not rigs:
        return {
            "synced_rigs": 0,
            "rig_ids": [],
            "reattached_rigs": 0,
            "updated_joints": 0,
            "warnings": [],
        }

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    synced_ids = []
    reattached_count = 0
    updated_joints = 0
    warnings = []

    try:
        if abs(orig_frame - 0.0) > 1e-6:
            with qt.suspend_undo():
                cmds.currentTime(0.0, edit=True)

        for r in rigs:
            r_id = r.get("rig_id") or ""
            side_norm = r.get("side", "left")
            arm_long = r.get("arm_long") or ""
            fore_long = r.get("forearm_long") or ""
            shoulder_long = r.get("shoulder_long") or ""
            if arm_long and not cmds.objExists(arm_long):
                found_a = cmds.ls(_short_name(arm_long), type="joint", long=True) or []
                arm_long = found_a[0] if found_a else ""
            if fore_long and not cmds.objExists(fore_long):
                found_f = cmds.ls(_short_name(fore_long), type="joint", long=True) or []
                fore_long = found_f[0] if found_f else ""
            if not arm_long or not fore_long:
                warnings.append(u"[{0}] 上腕または前腕ジョイントが見つからないためスキップしました。".format(r_id))
                continue

            if shoulder_long and not cmds.objExists(shoulder_long):
                found_s = cmds.ls(_short_name(shoulder_long), type="joint", long=True) or []
                shoulder_long = found_s[0] if found_s else ""

            geo = analyze_elbow_geometry(
                arm_joint=arm_long,
                forearm_joint=fore_long,
                shoulder_joint=shoulder_long or None,
                bend_axis_override="auto",
                flip_direction=False,
            )

            style_norm = "single" if str(r.get("rig_style", "two_stage")).lower() == "single" else "two_stage"
            surf_off = max(0.02, min(0.45, float(r.get("surface_offset_ratio", 0.18))))
            cuff_ratio = max(0.50, min(0.98, float(r.get("cuff_pos_ratio", 0.80))))
            old_arm_len = max(1e-3, float(r.get("arm_length", geo["arm_length"])))
            new_arm_len = float(geo["arm_length"])
            new_fore_len = float(geo["forearm_length"])
            len_ratio = new_arm_len / old_arm_len

            arm_inv_wmat = _world_matrix_om2(arm_long).inverse()
            fore_in_arm_mat = _world_matrix_om2(fore_long) * arm_inv_wmat

            # 再接続前に各コントローラー／ベースジョイントの手動調整値と駆動属性を退避する
            saved_ctrl_state = {}
            saved_base_state = {}
            has_controllers = False
            items = list(r.get("items") or [])
            for it in items:
                vk = it.get("variant") or "outer"
                c_ref = it.get("ctrl_long") or it.get("ctrl_short") or ""
                if c_ref and cmds.objExists(c_ref):
                    has_controllers = True
                    c_l = (cmds.ls(c_ref, long=True) or [c_ref])[0]
                    attrs = {}
                    for an in ("autoEnable", "rotFollowRatio", "pushOutAmount", "scaleBoost"):
                        plug = "{0}.{1}".format(c_l, an)
                        if cmds.objExists(plug):
                            try:
                                attrs[an] = float(cmds.getAttr(plug))
                            except Exception:
                                pass
                    try:
                        saved_ctrl_state[vk] = {
                            "translate": tuple(float(v) for v in cmds.getAttr(c_l + ".translate")[0]),
                            "rotate": tuple(float(v) for v in cmds.getAttr(c_l + ".rotate")[0]),
                            "scale": tuple(float(v) for v in cmds.getAttr(c_l + ".scale")[0]),
                            "attrs": attrs,
                        }
                    except Exception:
                        pass

                b_ref = it.get("base_joint_long") or it.get("base_joint_short") or ""
                if b_ref and cmds.objExists(b_ref):
                    b_l = (cmds.ls(b_ref, long=True) or [b_ref])[0]
                    try:
                        saved_base_state[vk] = {
                            "translate": tuple(float(v) for v in cmds.getAttr(b_l + ".translate")[0]),
                            "rotate": tuple(float(v) for v in cmds.getAttr(b_l + ".rotate")[0]),
                        }
                    except Exception:
                        pass

            # 最新骨格のオフセット・ピボット行列をアイテム辞書へ反映する
            r["arm_long"] = arm_long
            r["forearm_long"] = fore_long
            r["shoulder_long"] = geo["shoulder_long"]
            r["hand_long"] = geo["hand_long"]
            r["arm_length"] = new_arm_len
            r["forearm_length"] = new_fore_len
            r["bend_axis"] = geo["bend_axis"]
            r["bend_sign"] = geo["bend_sign"]
            r["twist_axis_idx"] = geo["twist_axis_idx"]
            r["rotate_order_idx"] = geo["rotate_order_idx"]
            r["rest_rot_deg"] = list(geo["rest_rot_deg"])
            r["axis_source"] = geo["source"]

            # 駆動 DG 接続を一時的に切り離してからオフセットを再設定し、再接続で新骨格へ一致させる
            old_driver_mode = r.get("driver_mode") or DRIVER_MODE_LINEAR
            had_rbf_custom = any(not p.get("is_preset", False) for p in (r.get("rbf_poses") or []))

            for it in items:
                vk = it.get("variant") or "outer"
                p_role = it.get("parent_role") or ("forearm" if vk == "cuff" else "arm")
                use_two_stage = bool(it.get("use_two_stage", False))
                off_v = _compute_variant_rest_offset_fore(
                    vk, geo, new_arm_len, new_fore_len, style_norm, surf_off, cuff_ratio
                )
                off_mat = _compose_local_trs_matrix(off_v, (0.0, 0.0, 0.0), (1.0, 1.0, 1.0))

                if use_two_stage:
                    new_pivot_mat = om2.MMatrix() if p_role == "forearm" else fore_in_arm_mat
                    it["base_pivot_mat"] = _mat_to_list16(new_pivot_mat)
                    it["base_rest_mat"] = _mat_to_list16(off_mat)
                    b_ref = it.get("base_joint_long") or it.get("base_joint_short") or ""
                    if b_ref and cmds.objExists(b_ref) and not has_controllers:
                        b_l = (cmds.ls(b_ref, long=True) or [b_ref])[0]
                        opm_plug = b_l + ".offsetParentMatrix"
                        for src_p in (cmds.listConnections(opm_plug, source=True, destination=False, plugs=True) or []):
                            try:
                                cmds.disconnectAttr(src_p, opm_plug)
                            except Exception:
                                pass
                        cmds.setAttr(opm_plug, _mat_to_list16(new_pivot_mat), type="matrix")
                else:
                    new_rest_mat = off_mat if p_role == "forearm" else (off_mat * fore_in_arm_mat)
                    it["base_rest_mat"] = _mat_to_list16(new_rest_mat)

                if vk == "outer":
                    it["push_dir_fore"] = list(geo["out_dir_fore"])
                elif vk == "inner":
                    it["push_dir_fore"] = list(geo["in_dir_fore"])
                elif vk == "lower":
                    it["push_dir_fore"] = list(geo["lower_dir_fore"])
                if abs(len_ratio - 1.0) > 1e-4 and it.get("is_driven", vk != "cuff"):
                    it["push_amount"] = float(it.get("push_amount", 0.0)) * len_ratio

                # ステップ 1 のみの場合はジョイントの offsetParentMatrix を直接更新する
                if not has_controllers:
                    hj_ref = it.get("joint_long") or it.get("joint_short") or ""
                    if hj_ref and cmds.objExists(hj_ref):
                        hj_l = (cmds.ls(hj_ref, long=True) or [hj_ref])[0]
                        cmds.setAttr(hj_l + ".offsetParentMatrix", it["base_rest_mat"], type="matrix")
                        updated_joints += 1

            r["items"] = items
            _save_rig_meta(r)

            if has_controllers:
                attach_elbow_helper_controllers(
                    rig_id=r_id,
                    driver_mode=old_driver_mode,
                    scale_mode=r.get("scale_mode", SCALE_MODE_UNIFORM),
                    bend_axis_override="auto",
                    flip_direction=False,
                    restore_original_frame=False,
                )
                reattached_count += 1

                # 再接続された最新リグへ手動調整値とカスタム属性を復元する
                refreshed_rig = None
                for cand in list_existing_elbow_rigs():
                    if cand.get("rig_id") == r_id:
                        refreshed_rig = cand
                        break
                if refreshed_rig is not None:
                    for it in (refreshed_rig.get("items") or []):
                        vk = it.get("variant") or "outer"
                        c_l = it.get("ctrl_long") or ""
                        st_c = saved_ctrl_state.get(vk)
                        if c_l and cmds.objExists(c_l) and st_c:
                            for attr_n in ("translate", "rotate", "scale"):
                                if all(_is_attr_writable(c_l, attr_n + ch) for ch in ("X", "Y", "Z")):
                                    vals = st_c[attr_n]
                                    try:
                                        cmds.setAttr(c_l + "." + attr_n, vals[0], vals[1], vals[2], type="double3")
                                    except Exception:
                                        pass
                            for an, av in (st_c.get("attrs") or {}).items():
                                if _is_attr_writable(c_l, an):
                                    val_out = (av * len_ratio) if (an == "pushOutAmount" and abs(len_ratio - 1.0) > 1e-4) else av
                                    try:
                                        cmds.setAttr("{0}.{1}".format(c_l, an), float(val_out))
                                    except Exception:
                                        pass
                        b_l = it.get("base_joint_long") or ""
                        st_b = saved_base_state.get(vk)
                        if b_l and cmds.objExists(b_l) and st_b:
                            for attr_n in ("translate", "rotate"):
                                if all(_is_attr_writable(b_l, attr_n + ch) for ch in ("X", "Y", "Z")):
                                    vals = st_b[attr_n]
                                    try:
                                        cmds.setAttr(b_l + "." + attr_n, vals[0], vals[1], vals[2], type="double3")
                                    except Exception:
                                        pass
                        updated_joints += 1
                    if had_rbf_custom:
                        warnings.append(
                            u"[{0}] RBF カスタムポーズがある場合は再同期後にポーズを再登録してください。".format(
                                u"左" if side_norm == "left" else u"右"
                            )
                        )

            synced_ids.append(r_id)

        if restore_original_frame and abs(orig_frame - 0.0) > 1e-6:
            try:
                with qt.suspend_undo():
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
        "synced_rigs": len(synced_ids),
        "rig_ids": synced_ids,
        "reattached_rigs": reattached_count,
        "updated_joints": updated_joints,
        "warnings": warnings,
    }

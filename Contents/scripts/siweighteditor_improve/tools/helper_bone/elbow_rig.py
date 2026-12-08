# -*- coding: utf-8 -*-
"""肘の補助ボーン配置・簡易コントローラー・駆動ノード（multDoubleLinear/unitConversion および poseInterpolator）構築コア。"""

import json
import math
import re

from maya import cmds
from maya.api import OpenMaya as om2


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


def _vec_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _vec_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vec_scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def _vec_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _vec_cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _vec_len(a):
    return math.sqrt(max(0.0, _vec_dot(a, a)))


def _vec_norm(a, fallback=(0.0, 0.0, 1.0)):
    ln = _vec_len(a)
    if ln <= 1e-8:
        return fallback
    return (a[0] / ln, a[1] / ln, a[2] / ln)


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

    # 手首（前腕の最初の子ジョイント）から前腕方向を求める
    fore_children = cmds.listRelatives(fore_long, children=True, type="joint", fullPath=True) or []
    # 補助ボーンが紛れ込まないよう除外する
    fore_children = [
        c for c in fore_children
        if not (cmds.attributeQuery(HELPER_BONE_TAG_ATTR, node=c, exists=True) and cmds.getAttr(c + "." + HELPER_BONE_TAG_ATTR))
    ]
    if fore_children:
        pos_hand_w = tuple(float(v) for v in cmds.xform(fore_children[0], query=True, worldSpace=True, translation=True))
        v_lower_w = _vec_norm(_vec_sub(pos_hand_w, pos_fore_w), fallback=v_upper_w)
    else:
        v_lower_w = v_upper_w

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

    # 主曲げ軸と符号を判定する
    override = str(bend_axis_override or "auto").strip().upper()
    bend_axis = None
    bend_sign = 1.0
    source = "anatomical"

    if override in ("X", "Y", "Z", "+X", "+Y", "+Z", "-X", "-Y", "-Z"):
        bend_sign = -1.0 if override.startswith("-") else 1.0
        bend_axis = override.lstrip("+-")
        source = "manual"
    else:
        # 既存キーフレームがあれば実測から主曲げ軸と符号を最優先で特定する
        kf_axis, kf_sign, _kf_delta = _detect_bend_axis_from_keyframes(fore_long, rest_rot_deg)
        if kf_axis is not None:
            bend_axis = kf_axis
            bend_sign = kf_sign
            source = "keyframe"
        else:
            # 0F のわずかな肘曲がり（外積）または解剖学的な前方曲げ（体前方 +Z）から回転軸を推定する
            hinge_w = _vec_cross(v_upper_w, v_lower_w)
            if _vec_len(hinge_w) > 0.03:
                hinge_w = _vec_norm(hinge_w)
                source = "bindpose"
            else:
                # 肘は体前方 (+Z) へ曲がるため、v_upper x (+Z) が曲げ回転軸の目安になる
                hinge_w = _vec_cross(v_upper_w, (0.0, 0.0, 1.0))
                if _vec_len(hinge_w) <= 1e-4:
                    hinge_w = (0.0, 1.0, 0.0)
                hinge_w = _vec_norm(hinge_w)
                source = "anatomical"

            hinge_fore = _vec_norm(_transform_vector_by_mat(hinge_w, fore_inv_wmat), fallback=(0.0, 1.0, 0.0))
            cand_axes = [i for i in range(3) if i != twist_axis_idx]
            best_i = max(cand_axes, key=lambda i: abs(hinge_fore[i]))
            bend_axis = _INDEX_AXIS[best_i]
            bend_sign = 1.0 if hinge_fore[best_i] >= 0.0 else -1.0

    if flip_direction:
        bend_sign = -bend_sign

    # 仮想的に主曲げ軸へ +30 度曲げたときの前腕方向から、内側・外側（肘頭）方向を厳密算出する
    axis_vec_fore = [0.0, 0.0, 0.0]
    axis_vec_fore[_AXIS_INDEX[bend_axis]] = bend_sign
    q_probe = om2.MQuaternion(math.radians(30.0), om2.MVector(axis_vec_fore[0], axis_vec_fore[1], axis_vec_fore[2]))
    probe_mat = q_probe.asMatrix()

    # 前腕ローカル空間での骨方向を仮想回転し、上腕（または前腕基準）での押し出し方向を求める
    v_bent_fore = _vec_norm(_transform_vector_by_mat(v_lower_fore, probe_mat), fallback=v_lower_fore)
    # 曲げたときに前腕が進む側＝肘内側、反対側＝肘外側（肘頭）
    in_dir_fore = _vec_norm(_vec_sub(v_bent_fore, v_lower_fore), fallback=(0.0, 0.0, 1.0))
    out_dir_fore = _vec_scale(in_dir_fore, -1.0)

    out_dir_w = _vec_norm(_transform_vector_by_mat(out_dir_fore, fore_wmat), fallback=(0.0, 0.0, -1.0))
    in_dir_w = _vec_scale(out_dir_w, -1.0)

    out_dir_arm_local = _vec_norm(_transform_vector_by_mat(out_dir_w, arm_inv_wmat), fallback=(0.0, 0.0, -1.0))
    in_dir_arm_local = _vec_scale(out_dir_arm_local, -1.0)

    return {
        "arm_long": arm_long,
        "forearm_long": fore_long,
        "shoulder_long": (cmds.ls(shoulder_joint, type="joint", long=True) or [""])[0] if shoulder_joint else "",
        "bend_axis": bend_axis,
        "bend_sign": float(bend_sign),
        "twist_axis_idx": int(twist_axis_idx),
        "rest_rot_deg": rest_rot_deg,
        "rotate_order_idx": rot_order_idx,
        "arm_length": float(arm_len),
        "out_dir_fore": out_dir_fore,
        "in_dir_fore": in_dir_fore,
        "out_dir_arm_local": out_dir_arm_local,
        "in_dir_arm_local": in_dir_arm_local,
        "out_dir_world": out_dir_w,
        "in_dir_world": in_dir_w,
        "source": source,
    }


def _create_controller_curve(ctrl_name, variant, side, radius):
    """補助ボーン操作用の簡易 NURBS カーブコントローラー（transform）を作成する。"""
    r = max(0.3, float(radius))
    if variant == "inner":
        # 内側用：少しコンパクトな菱形リング
        pts = [
            (0.0, r * 0.75, 0.0),
            (0.0, 0.0, r * 0.75),
            (0.0, -r * 0.75, 0.0),
            (0.0, 0.0, -r * 0.75),
            (0.0, r * 0.75, 0.0),
            (r * 0.55, 0.0, 0.0),
            (0.0, -r * 0.75, 0.0),
            (-r * 0.55, 0.0, 0.0),
            (0.0, r * 0.75, 0.0),
        ]
    else:
        # 外側用：視認しやすい八角ダイヤ＋十字シルエット
        d = r * 0.7071
        pts = [
            (0.0, r, 0.0),
            (0.0, d, d),
            (0.0, 0.0, r),
            (0.0, -d, d),
            (0.0, -r, 0.0),
            (0.0, -d, -d),
            (0.0, 0.0, -r),
            (0.0, d, -d),
            (0.0, r, 0.0),
            (r * 0.7, 0.0, 0.0),
            (0.0, -r, 0.0),
            (-r * 0.7, 0.0, 0.0),
            (0.0, r, 0.0),
        ]

    crv = cmds.curve(degree=1, point=pts, name=ctrl_name)
    shapes = cmds.listRelatives(crv, shapes=True, fullPath=True) or []
    # 視認用のカラー設定（左：シアン／青、右：オレンジ／黄）
    if side == "left":
        color_idx = 18 if variant == "outer" else 14  # 水色 / 緑
    else:
        color_idx = 17 if variant == "outer" else 21  # 黄 / 淡橙

    for sh in shapes:
        try:
            cmds.rename(sh, crv + "Shape")
            sh_now = crv + "|" + crv + "Shape"
            if cmds.objExists(sh_now):
                cmds.setAttr(sh_now + ".overrideEnabled", True)
                cmds.setAttr(sh_now + ".overrideColor", color_idx)
        except Exception:
            pass
    return crv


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
):
    """multDoubleLinear と unitConversion を用いた軽量・主流の肘補助ボーン駆動ネットワークを構築する。"""
    # コントローラーに調整用カスタムアトリビュートを追加する
    cmds.addAttr(ctrl_long, longName="autoEnable", attributeType="double", min=0.0, max=1.0, defaultValue=1.0, keyable=True)
    cmds.addAttr(ctrl_long, longName="rotFollowRatio", attributeType="double", min=-1.5, max=1.5, defaultValue=float(rot_follow_ratio), keyable=True)
    cmds.addAttr(ctrl_long, longName="pushOutAmount", attributeType="double", min=-50.0, max=50.0, defaultValue=float(push_amount), keyable=True)
    cmds.addAttr(ctrl_long, longName="scaleBoost", attributeType="double", min=-0.8, max=1.5, defaultValue=float(scale_boost), keyable=True)

    axis_idx = _AXIS_INDEX[bend_axis]
    rest_deg = float(rest_rot_deg[axis_idx])

    # 前腕の主曲げ軸角度から 0F 基準角を引く（doubleAngle -> plusMinusAverage で度数差を得る）
    pma_rel = cmds.createNode("plusMinusAverage", name=node_prefix + "_relBend", skipSelect=True)
    cmds.setAttr(pma_rel + ".operation", 2)  # Subtract
    cmds.connectAttr(forearm_long + ".rotate" + bend_axis, pma_rel + ".input1D[0]", force=True)
    cmds.setAttr(pma_rel + ".input1D[1]", rest_deg)
    _tag_helper_node(pma_rel, side, "driver_dg", rig_id, variant)

    # 曲げ方向符号を multDoubleLinear / multDL で正規化（曲げるほど正の度数）
    mdl_sign = _create_mult_dl_node(node_prefix + "_bendSign_mdl")
    cmds.connectAttr(pma_rel + ".output1D", mdl_sign + ".input1", force=True)
    cmds.setAttr(mdl_sign + ".input2", float(bend_sign))
    _tag_helper_node(mdl_sign, side, "driver_dg", rig_id, variant)

    # 逆反り方向への不要な動きを防ぐため 0～180 度へクランプする
    clp_bend = cmds.createNode("clamp", name=node_prefix + "_bendClamp", skipSelect=True)
    cmds.setAttr(clp_bend + ".minR", 0.0)
    cmds.setAttr(clp_bend + ".maxR", 180.0)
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

    for ax_ch in ("X", "Y", "Z"):
        cmds.connectAttr(pma_scl + ".output1D", comp_m + ".inputScale" + ax_ch, force=True)

    # M_delta * M_base_rest -> ctrl.offsetParentMatrix（ctrl のローカル TRS は常にフリー）
    mm_opm = cmds.createNode("multMatrix", name=node_prefix + "_opmMat", skipSelect=True)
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


def remove_elbow_helper_rig(rig_id=None, remove_from_skin=True, restore_original_frame=True):
    """構築済みの肘補助ボーン・簡易コントローラー・駆動ノードを一括でクリーン解除する。"""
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
        return {"removed_nodes": 0, "removed_joints": 0}

    removed_nodes = 0
    removed_joints = 0
    try:
        if abs(orig_frame - 0.0) > 1e-6:
            cmds.currentTime(0.0, edit=True)

        helper_joints = []
        ctrls = []
        other_nodes = []
        for n in tagged_nodes:
            if not cmds.objExists(n):
                continue
            role = _get_string_attr(n, HELPER_ROLE_ATTR, "")
            if role == "helper_joint":
                helper_joints.append((cmds.ls(n, long=True) or [n])[0])
            elif role == "ctrl":
                ctrls.append((cmds.ls(n, long=True) or [n])[0])
            else:
                other_nodes.append(n)

        # スキンクラスタから補助ボーンを安全に解除する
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

        # 簡易コントローラーを削除する
        for c in sorted(ctrls, key=lambda p: p.count("|"), reverse=True):
            if cmds.objExists(c):
                try:
                    cmds.delete(c)
                    removed_nodes += 1
                except Exception:
                    pass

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
        "removed_nodes": removed_nodes,
        "removed_joints": removed_joints,
    }


def build_elbow_helper_rig(
    arm_joint,
    forearm_joint,
    shoulder_joint=None,
    side="left",
    driver_mode=DRIVER_MODE_LINEAR,
    include_inner=False,
    rot_follow_ratio=0.5,
    push_out_ratio=0.06,
    push_in_ratio=0.04,
    scale_boost=0.06,
    ctrl_size_scale=1.0,
    bend_axis_override="auto",
    flip_direction=False,
    bind_to_meshes=True,
    target_meshes=None,
    replace_existing=True,
    restore_original_frame=True,
):
    """0F（A ポーズ）基準で肘補助ボーン・簡易コントローラー・駆動ノードを構築する（既存キーフレーム無破壊）。"""
    if not arm_joint or not cmds.objExists(arm_joint) or cmds.nodeType(arm_joint) != "joint":
        raise RuntimeError(u"上腕ボーン（Arm）が見つかりません。")
    if not forearm_joint or not cmds.objExists(forearm_joint) or cmds.nodeType(forearm_joint) != "joint":
        raise RuntimeError(u"前腕ボーン（ForeArm）が見つかりません。")
    if arm_joint == forearm_joint:
        raise RuntimeError(u"上腕ボーンと前腕ボーンには異なるジョイントを指定してください。")

    side_norm = "right" if str(side).lower().startswith("r") else "left"
    mode_norm = DRIVER_MODE_RBF if str(driver_mode).lower() == DRIVER_MODE_RBF else DRIVER_MODE_LINEAR
    rig_id = "elbow_{0}".format(side_norm)

    _ensure_helper_plugins(need_pose_interpolator=(mode_norm == DRIVER_MODE_RBF))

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
        # 必ず 0F（A ポーズ基準）へ移動してから解析・構築する
        if abs(orig_frame - 0.0) > 1e-6:
            cmds.currentTime(0.0, edit=True)

        if replace_existing:
            remove_elbow_helper_rig(rig_id=rig_id, remove_from_skin=True, restore_original_frame=False)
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
        ctrl_radius = max(0.3, arm_len * 0.14 * max(0.2, float(ctrl_size_scale)))
        jnt_radius = max(0.15, arm_len * 0.05)

        # 前腕の 0F における上腕ローカル姿勢行列 M_fore_in_arm
        arm_inv_wmat = _world_matrix_om2(arm_long).inverse()
        fore_in_arm_mat = _world_matrix_om2(fore_long) * arm_inv_wmat

        # RBF モードの場合は左右片腕につき 1 つの poseInterpolator を作成し、外側・内側で共有する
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

        variants = [
            {
                "variant": "outer",
                "joint_name": "{0}{1}ElbowHelper".format(prefix, side_cap),
                "init_offset_fore": _vec_scale(geo["out_dir_fore"], arm_len * 0.03),
                "push_dir_fore": geo["out_dir_fore"],
                "rot_ratio": float(rot_follow_ratio),
                "push_amount": arm_len * float(push_out_ratio),
                "scale_boost": float(scale_boost),
            }
        ]
        if include_inner:
            variants.append({
                "variant": "inner",
                "joint_name": "{0}{1}ElbowInHelper".format(prefix, side_cap),
                "init_offset_fore": _vec_scale(geo["in_dir_fore"], arm_len * 0.03),
                "push_dir_fore": geo["in_dir_fore"],
                "rot_ratio": float(rot_follow_ratio),
                "push_amount": arm_len * float(push_in_ratio),
                "scale_boost": float(scale_boost) * 0.5,
            })

        built_items = []
        created_helpers = []
        created_ctrls = []
        initial_rbf_poses = []

        for spec in variants:
            var_key = spec["variant"]
            j_base_name = _unique_name(spec["joint_name"])
            c_base_name = _unique_name(j_base_name + "_ctrl")

            # 0F の初期配置行列（前腕ローカルでわずかに外側/内側へオフセットした位置）
            off_v = spec["init_offset_fore"]
            off_mat = _compose_local_trs_matrix(off_v, (0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
            base_rest_mat = off_mat * fore_in_arm_mat

            # 簡易コントローラーを上腕配下へ作成し、ローカル TRS はクリーン 0 のまま offsetParentMatrix に初期行列を設定
            ctrl_node = _create_controller_curve(c_base_name, var_key, side_norm, ctrl_radius)
            ctrl_parented = cmds.parent(ctrl_node, arm_long)[0]
            ctrl_long = (cmds.ls(ctrl_parented, long=True) or [ctrl_parented])[0]
            cmds.setAttr(ctrl_long + ".translate", 0.0, 0.0, 0.0, type="double3")
            cmds.setAttr(ctrl_long + ".rotate", 0.0, 0.0, 0.0, type="double3")
            cmds.setAttr(ctrl_long + ".scale", 1.0, 1.0, 1.0, type="double3")
            cmds.setAttr(ctrl_long + ".offsetParentMatrix", _mat_to_list16(base_rest_mat), type="matrix")
            _tag_helper_node(ctrl_long, side_norm, "ctrl", rig_id, var_key)

            # 補助ボーン（joint）を簡易コントローラー直下にローカル 0 で作成する
            cmds.select(clear=True)
            hj = cmds.joint(name=j_base_name, position=(0.0, 0.0, 0.0))
            hj_parented = cmds.parent(hj, ctrl_long)[0]
            hj_long = (cmds.ls(hj_parented, long=True) or [hj_parented])[0]
            cmds.setAttr(hj_long + ".translate", 0.0, 0.0, 0.0, type="double3")
            cmds.setAttr(hj_long + ".rotate", 0.0, 0.0, 0.0, type="double3")
            cmds.setAttr(hj_long + ".jointOrient", 0.0, 0.0, 0.0, type="double3")
            try:
                cmds.setAttr(hj_long + ".radius", jnt_radius)
            except Exception:
                pass
            _tag_helper_node(hj_long, side_norm, "helper_joint", rig_id, var_key)

            node_prefix = "siwe_{0}".format(re.sub(r"[^A-Za-z0-9_]+", "_", j_base_name))
            if mode_norm == DRIVER_MODE_RBF:
                drv_info = _build_rbf_driver_for_ctrl(
                    ctrl_long=ctrl_long,
                    pi_shape=pi_shape,
                    base_rest_mat=base_rest_mat,
                    bend_axis=geo["bend_axis"],
                    bend_sign=geo["bend_sign"],
                    push_dir_fore=spec["push_dir_fore"],
                    rot_follow_ratio=spec["rot_ratio"],
                    push_amount=spec["push_amount"],
                    scale_boost=spec["scale_boost"],
                    side=side_norm,
                    variant=var_key,
                    rig_id=rig_id,
                    node_prefix=node_prefix,
                )
                if not initial_rbf_poses:
                    initial_rbf_poses = list(drv_info.get("preset_entries") or [])
            else:
                drv_info = _build_linear_driver_for_ctrl(
                    ctrl_long=ctrl_long,
                    forearm_long=fore_long,
                    base_rest_mat=base_rest_mat,
                    bend_axis=geo["bend_axis"],
                    bend_sign=geo["bend_sign"],
                    rest_rot_deg=geo["rest_rot_deg"],
                    push_dir_fore=spec["push_dir_fore"],
                    rot_follow_ratio=spec["rot_ratio"],
                    push_amount=spec["push_amount"],
                    scale_boost=spec["scale_boost"],
                    side=side_norm,
                    variant=var_key,
                    rig_id=rig_id,
                    node_prefix=node_prefix,
                )

            created_helpers.append(hj_long)
            created_ctrls.append(ctrl_long)
            built_items.append({
                "variant": var_key,
                "joint_long": hj_long,
                "joint_short": _short_name(hj_long),
                "ctrl_long": ctrl_long,
                "ctrl_short": _short_name(ctrl_long),
                "blend_matrix": drv_info.get("blend_matrix") or "",
                "base_rest_mat": _mat_to_list16(base_rest_mat),
            })

        # 外側コントローラー（先頭）へリグ全体のメタ情報を JSON 保存する
        meta_node = created_ctrls[0]
        meta = {
            "version": 1,
            "rig_id": rig_id,
            "part": "elbow",
            "side": side_norm,
            "driver_mode": mode_norm,
            "shoulder_long": geo["shoulder_long"],
            "arm_long": arm_long,
            "forearm_long": fore_long,
            "bend_axis": geo["bend_axis"],
            "bend_sign": geo["bend_sign"],
            "rotate_order_idx": geo["rotate_order_idx"],
            "rest_rot_deg": list(geo["rest_rot_deg"]),
            "axis_source": geo["source"],
            "pose_interpolator_xf": pi_xf,
            "pose_interpolator": pi_shape,
            "items": built_items,
            "rbf_poses": initial_rbf_poses,
        }
        _set_string_attr(meta_node, HELPER_META_ATTR, json.dumps(meta))

        # 必要に応じて対象スキンクラスタへウェイト 0 で既存ウェイト無傷のまま追加する
        bind_info = {"added_pairs": 0, "meshes": []}
        if bind_to_meshes:
            bind_info = bind_helper_bones_to_meshes(
                helper_joints=created_helpers,
                target_meshes=target_meshes,
                seed_joints=[arm_long, fore_long],
            )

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
        "rig_id": rig_id,
        "side": side_norm,
        "driver_mode": mode_norm,
        "helper_joints": created_helpers,
        "controllers": created_ctrls,
        "pose_interpolator": pi_shape,
        "bend_axis": geo["bend_axis"],
        "bend_sign": geo["bend_sign"],
        "axis_source": geo["source"],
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

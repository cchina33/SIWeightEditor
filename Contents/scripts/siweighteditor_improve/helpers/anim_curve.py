# -*- coding: utf-8 -*-
"""animCurve 解決およびキーフレームの厳密スナップショット・復元用低レベルヘルパー（Layer 2）。"""

from maya import cmds

from .dag import dag_depth


def _unlock_attr_for_key(node, prefix):
    """キーフレーム復元前に複合属性および X/Y/Z 各軸のロックを解除する。"""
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


def resolve_attr_anim_curve(attr):
    """属性に接続された animCurve ノード（unitConversion 経由も含む）を返す。"""
    try:
        conns = cmds.listConnections(attr, source=True, destination=False) or []
    except Exception:
        conns = []
    for src in conns:
        if not cmds.objExists(src):
            continue
        try:
            ntype = cmds.nodeType(src)
        except Exception:
            continue
        if ntype.startswith("animCurve"):
            return src
        if ntype == "unitConversion":
            try:
                up = cmds.listConnections(src, source=True, destination=False) or []
            except Exception:
                up = []
            for up_node in up:
                if cmds.objExists(up_node):
                    try:
                        if cmds.nodeType(up_node).startswith("animCurve"):
                            return up_node
                    except Exception:
                        pass
    return None


def snapshot_single_attr_keyframes(attr):
    """単一チャネル属性のキーフレーム時刻・値・タンジェント・インフィニティ設定をそのまま退避する。"""
    if not cmds.objExists(attr):
        return None
    curve = resolve_attr_anim_curve(attr)
    times = []
    values = []
    query_target = attr
    try:
        times = cmds.keyframe(attr, q=True, timeChange=True) or []
        values = cmds.keyframe(attr, q=True, valueChange=True) or []
    except Exception:
        times = []
        values = []

    if (not times or len(times) != len(values)) and curve:
        try:
            times = cmds.keyframe(curve, q=True, timeChange=True) or []
            values = cmds.keyframe(curve, q=True, valueChange=True) or []
            query_target = curve
        except Exception:
            times = []
            values = []

    if not times or len(times) != len(values):
        return None

    weighted_tangents = False
    try:
        wt_res = cmds.keyTangent(query_target, q=True, weightedTangents=True)
        if wt_res:
            weighted_tangents = bool(wt_res[0])
    except Exception:
        weighted_tangents = False

    pre_inf = None
    post_inf = None
    if curve and cmds.objExists(curve):
        try:
            pre_inf = int(cmds.getAttr(curve + ".preInfinity"))
            post_inf = int(cmds.getAttr(curve + ".postInfinity"))
        except Exception:
            pre_inf = None
            post_inf = None

    keys = []
    for t_val, v_val in zip(times, values):
        t_f = float(t_val)
        v_f = float(v_val)
        t_range = (t_f, t_f)
        k_entry = {
            "time": t_f,
            "value": v_f,
            "inTangentType": None,
            "outTangentType": None,
            "inAngle": None,
            "outAngle": None,
            "inWeight": None,
            "outWeight": None,
            "lock": None,
            "weightLock": None,
        }
        try:
            itt = cmds.keyTangent(query_target, q=True, time=t_range, inTangentType=True)
            ott = cmds.keyTangent(query_target, q=True, time=t_range, outTangentType=True)
            ia = cmds.keyTangent(query_target, q=True, time=t_range, inAngle=True)
            oa = cmds.keyTangent(query_target, q=True, time=t_range, outAngle=True)
            iw = cmds.keyTangent(query_target, q=True, time=t_range, inWeight=True)
            ow = cmds.keyTangent(query_target, q=True, time=t_range, outWeight=True)
            lk = cmds.keyTangent(query_target, q=True, time=t_range, lock=True)
            wlk = cmds.keyTangent(query_target, q=True, time=t_range, weightLock=True)
            if itt:
                k_entry["inTangentType"] = str(itt[0])
            if ott:
                k_entry["outTangentType"] = str(ott[0])
            if ia:
                k_entry["inAngle"] = float(ia[0])
            if oa:
                k_entry["outAngle"] = float(oa[0])
            if iw:
                k_entry["inWeight"] = float(iw[0])
            if ow:
                k_entry["outWeight"] = float(ow[0])
            if lk is not None and len(lk) > 0:
                k_entry["lock"] = bool(lk[0])
            if wlk is not None and len(wlk) > 0:
                k_entry["weightLock"] = bool(wlk[0])
        except Exception:
            pass
        keys.append(k_entry)

    return {
        "weightedTangents": weighted_tangents,
        "preInfinity": pre_inf,
        "postInfinity": post_inf,
        "keys": keys,
    }


def snapshot_joints_keyframes_exact(joints, channels=("translate", "rotate", "scale")):
    """ジョイント群の全キーフレーム（値・時刻・タンジェント）をそのまま辞書へ退避する。"""
    ordered = sorted(set(j for j in (joints or []) if cmds.objExists(j)), key=dag_depth)
    snapshot = {}
    for jnt in ordered:
        j_data = {}
        for ch in channels:
            for axis in ("X", "Y", "Z"):
                ch_name = "{0}{1}".format(ch, axis)
                attr = "{0}.{1}".format(jnt, ch_name)
                curve_data = snapshot_single_attr_keyframes(attr)
                if curve_data:
                    j_data[ch_name] = curve_data
        if j_data:
            snapshot[jnt] = j_data
    return snapshot


def apply_attr_keyframe_snapshot(
    attr,
    curve_data,
    zero_at_base_frame=False,
    base_frame=0.0,
    value_offset=0.0,
):
    """退避済みキーフレームを属性へ書き戻す（必要時のみ基準フレーム固定・オフセット加算）。"""
    keys = list(curve_data.get("keys") or [])
    if not keys:
        return 0

    has_base_key = False
    written = 0
    off = float(value_offset or 0.0)
    for k in keys:
        t_f = float(k["time"])
        is_base = abs(t_f - float(base_frame)) <= 1e-4
        if is_base:
            has_base_key = True
        val = 0.0 if (zero_at_base_frame and is_base) else (float(k["value"]) + off)
        cmds.setKeyframe(attr, time=(t_f,), value=val)
        written += 1

    if zero_at_base_frame and not has_base_key:
        cmds.setKeyframe(attr, time=(float(base_frame),), value=0.0)
        written += 1

    if curve_data.get("weightedTangents"):
        try:
            cmds.keyTangent(attr, edit=True, weightedTangents=True)
        except Exception:
            pass

    for k in keys:
        t_f = float(k["time"])
        t_range = (t_f, t_f)
        itt = k.get("inTangentType")
        ott = k.get("outTangentType")
        try:
            if itt and ott:
                cmds.keyTangent(attr, edit=True, time=t_range, inTangentType=itt, outTangentType=ott)
            if k.get("lock") is not None:
                cmds.keyTangent(attr, edit=True, time=t_range, lock=bool(k["lock"]))
            if k.get("weightLock") is not None:
                cmds.keyTangent(attr, edit=True, time=t_range, weightLock=bool(k["weightLock"]))
            if itt == "fixed" and k.get("inAngle") is not None:
                cmds.keyTangent(attr, edit=True, time=t_range, inAngle=float(k["inAngle"]))
            if ott == "fixed" and k.get("outAngle") is not None:
                cmds.keyTangent(attr, edit=True, time=t_range, outAngle=float(k["outAngle"]))
            if curve_data.get("weightedTangents"):
                if k.get("inWeight") is not None:
                    cmds.keyTangent(attr, edit=True, time=t_range, inWeight=float(k["inWeight"]))
                if k.get("outWeight") is not None:
                    cmds.keyTangent(attr, edit=True, time=t_range, outWeight=float(k["outWeight"]))
        except Exception:
            pass

    new_curve = resolve_attr_anim_curve(attr)
    if new_curve and cmds.objExists(new_curve):
        if curve_data.get("preInfinity") is not None:
            try:
                cmds.setAttr(new_curve + ".preInfinity", int(curve_data["preInfinity"]))
            except Exception:
                pass
        if curve_data.get("postInfinity") is not None:
            try:
                cmds.setAttr(new_curve + ".postInfinity", int(curve_data["postInfinity"]))
            except Exception:
                pass

    return written


def restore_joints_keyframes_exact(snapshot, frozen_joints, base_frame=0.0):
    """退避したキーフレーム群を書き戻す（フリーズ対象の回転は基準F=0、それ以外は元値を復元）。"""
    frozen_set = set(frozen_joints or [])
    rot_channels = ("rotateX", "rotateY", "rotateZ")
    restored_joints = 0
    restored_keys = 0
    zeroed_base_keys = 0

    for jnt, j_data in (snapshot or {}).items():
        if not cmds.objExists(jnt):
            continue
        is_frozen = jnt in frozen_set
        had_any_rot_key = any(ch in j_data for ch in rot_channels)
        joint_touched = False

        for ch_name, curve_data in j_data.items():
            attr = "{0}.{1}".format(jnt, ch_name)
            if not cmds.objExists(attr):
                continue
            prefix = ch_name[:-1]
            _unlock_attr_for_key(jnt, prefix)
            zero_base = is_frozen and (ch_name in rot_channels)
            try:
                count = apply_attr_keyframe_snapshot(
                    attr,
                    curve_data,
                    zero_at_base_frame=zero_base,
                    base_frame=base_frame,
                )
                if count > 0:
                    restored_keys += count
                    joint_touched = True
                    if zero_base:
                        zeroed_base_keys += 1
            except Exception:
                pass

        if is_frozen and had_any_rot_key:
            for ch_name in rot_channels:
                if ch_name in j_data:
                    continue
                attr = "{0}.{1}".format(jnt, ch_name)
                if not cmds.objExists(attr):
                    continue
                _unlock_attr_for_key(jnt, "rotate")
                try:
                    cmds.setKeyframe(attr, time=(float(base_frame),), value=0.0)
                    restored_keys += 1
                    zeroed_base_keys += 1
                    joint_touched = True
                except Exception:
                    pass

        if joint_touched:
            restored_joints += 1

    return {
        "restored_joints": restored_joints,
        "restored_keys": restored_keys,
        "zeroed_base_keys": zeroed_base_keys,
    }

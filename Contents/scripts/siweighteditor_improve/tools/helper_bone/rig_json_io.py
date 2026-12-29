# -*- coding: utf-8 -*-
"""補助ボーンの構成・駆動パラメータ・手動調整値（TRS / カスタム属性）の外部 JSON 書き出し・読み込みモジュール。"""

import datetime as dt
import os
import re

from maya import cmds

from ... import qt
from ...helpers.dag import get_visible_mesh_dag
from ...helpers.file_io import (
    ensure_dir,
    read_json_file,
    write_json_file,
)
from ..model_edit.storage import _active_storage_dir
from . import elbow_rig


HELPER_RIG_DIR_NAME = "_helper_bone_rigs"
EXPORT_TYPE_RIG_CONFIG = "helper_bone_rig_config"
RIG_JSON_SCHEMA_VERSION = 1

_CTRL_CUSTOM_ATTRS = ("autoEnable", "rotFollowRatio", "pushOutAmount", "scaleBoost")


def get_helper_rig_dir(storage_dir=None):
    """補助ボーン構成 JSON の保存ディレクトリ（_helper_bone_rigs）を返す。"""
    base_dir = storage_dir if storage_dir is not None else _active_storage_dir()
    target_dir = os.path.join(base_dir, HELPER_RIG_DIR_NAME)
    return ensure_dir(target_dir)


def _short_name(path):
    return str(path or "").split("|")[-1]


def _resolve_joint_in_scene(long_path, short_name):
    """フルパス優先・短縮名フォールバックで現在シーンのジョイントを解決する。"""
    if long_path and cmds.objExists(long_path) and cmds.nodeType(long_path) == "joint":
        return (cmds.ls(long_path, type="joint", long=True) or [long_path])[0]
    sn = short_name or _short_name(long_path)
    if sn:
        found = cmds.ls(sn, type="joint", long=True) or []
        if found:
            return found[0]
        # ネームスペース付きシーンでも末尾名で解決を試みる
        bare = sn.split(":")[-1]
        if bare and bare != sn:
            found_ns = cmds.ls("*:" + bare, type="joint", long=True) or []
            if found_ns:
                return found_ns[0]
    return ""


def _resolve_mesh_in_scene(long_path, short_name):
    """フルパス優先・短縮名フォールバックで現在シーンのポリゴンメッシュ transform を解決する。"""
    if long_path and cmds.objExists(long_path) and get_visible_mesh_dag(long_path) is not None:
        return (cmds.ls(long_path, long=True) or [long_path])[0]
    sn = short_name or _short_name(long_path)
    if sn:
        for cand in (cmds.ls(sn, type="transform", long=True) or []):
            if get_visible_mesh_dag(cand) is not None:
                return cand
    return ""


def make_default_rig_json_path(rigs=None, storage_dir=None):
    """現在の補助ボーンリグのプレフィックスから既定の書き出し JSON ファイルパスを生成する。"""
    target_dir = get_helper_rig_dir(storage_dir=storage_dir)
    rig_list = rigs if rigs is not None else elbow_rig.list_existing_elbow_rigs()
    prefix = ""
    for r in (rig_list or []):
        fore = r.get("forearm_long") or ""
        side = r.get("side") or "left"
        if fore:
            prefix = elbow_rig._extract_prefix_from_arm_joint(fore, side)
            if prefix:
                break
    safe_pre = re.sub(r"[^A-Za-z0-9_]+", "_", prefix).strip("_")
    fname = "{0}_elbow_helper_rig.json".format(safe_pre) if safe_pre else "elbow_helper_rig.json"
    return os.path.join(target_dir, fname)


def _read_vec3_attr(node, attr_name, default_val):
    if not node or not cmds.objExists(node):
        return list(default_val)
    plug = "{0}.{1}".format(node, attr_name)
    if not cmds.objExists(plug):
        return list(default_val)
    try:
        vals = cmds.getAttr(plug)[0]
        return [float(vals[0]), float(vals[1]), float(vals[2])]
    except Exception:
        return list(default_val)


def _read_ctrl_custom_attrs(ctrl_node):
    out = {}
    if not ctrl_node or not cmds.objExists(ctrl_node):
        return out
    for attr_n in _CTRL_CUSTOM_ATTRS:
        plug = "{0}.{1}".format(ctrl_node, attr_n)
        if cmds.objExists(plug):
            try:
                out[attr_n] = float(cmds.getAttr(plug))
            except Exception:
                pass
    return out


def _serialize_role_vertex_maps(role_vertex_maps):
    """UI の役割別登録頂点マップをシーン跨ぎ復元可能な形式へ変換する。"""
    serialized = {}
    if not isinstance(role_vertex_maps, dict):
        return serialized
    for role_key in ("outer", "inner", "lower", "cuff"):
        rmap = role_vertex_maps.get(role_key)
        if not isinstance(rmap, dict) or not rmap:
            continue
        entries = []
        for mesh_p, indices in rmap.items():
            if not mesh_p or not indices:
                continue
            v_cnt = 0
            if cmds.objExists(mesh_p):
                try:
                    v_cnt = int(cmds.polyEvaluate(mesh_p, vertex=True) or 0)
                except Exception:
                    v_cnt = 0
            entries.append({
                "mesh_long": str(mesh_p),
                "mesh_short": _short_name(mesh_p),
                "vertex_count": v_cnt,
                "indices": sorted(set(int(i) for i in indices)),
            })
        if entries:
            serialized[role_key] = entries
    return serialized


def export_helper_rigs_to_json(
    json_path=None,
    rig_ids=None,
    role_vertex_maps=None,
    storage_dir=None,
    restore_original_frame=True,
):
    """現在シーンの補助ボーン構成・駆動パラメータ・手動調整値を外部 JSON ファイルへ書き出す。"""
    all_rigs = elbow_rig.list_existing_elbow_rigs()
    id_filter = set(rig_ids) if rig_ids else None
    target_rigs = [r for r in all_rigs if (id_filter is None or r.get("rig_id") in id_filter)]
    if not target_rigs:
        raise RuntimeError(u"書き出し対象の肘補助ボーンリグがシーンに見つかりません。")

    out_path = json_path or make_default_rig_json_path(rigs=target_rigs, storage_dir=storage_dir)
    out_dir = os.path.dirname(os.path.abspath(out_path))
    if out_dir:
        ensure_dir(out_dir)

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    exported_rigs = []
    try:
        if abs(orig_frame - 0.0) > 1e-6:
            with qt.suspend_undo():
                cmds.currentTime(0.0, edit=True)

        for r in target_rigs:
            items_out = []
            has_controllers = False
            for it in (r.get("items") or []):
                c_ref = it.get("ctrl_long") or it.get("ctrl_short") or ""
                b_ref = it.get("base_joint_long") or it.get("base_joint_short") or ""
                j_ref = it.get("joint_long") or it.get("joint_short") or ""

                c_exists = bool(c_ref and cmds.objExists(c_ref))
                b_exists = bool(b_ref and cmds.objExists(b_ref))
                j_exists = bool(j_ref and cmds.objExists(j_ref))
                if c_exists:
                    has_controllers = True

                items_out.append({
                    "variant": it.get("variant") or "outer",
                    "parent_role": it.get("parent_role") or "arm",
                    "is_driven": bool(it.get("is_driven", True)),
                    "use_two_stage": bool(it.get("use_two_stage", False)),
                    "joint_short": it.get("joint_short") or _short_name(j_ref),
                    "base_joint_short": it.get("base_joint_short") or _short_name(b_ref),
                    "ctrl_short": it.get("ctrl_short") or _short_name(c_ref),
                    "base_pivot_mat": list(it.get("base_pivot_mat") or []),
                    "base_rest_mat": list(it.get("base_rest_mat") or []),
                    "push_dir_fore": list(it.get("push_dir_fore") or [0.0, 0.0, 0.0]),
                    "rot_follow_ratio": float(it.get("rot_follow_ratio", 0.5)),
                    "push_amount": float(it.get("push_amount", 0.0)),
                    "scale_boost": float(it.get("scale_boost", 0.0)),
                    "base_manual_trs": {
                        "translate": _read_vec3_attr(b_ref, "translate", [0.0, 0.0, 0.0]) if b_exists else [0.0, 0.0, 0.0],
                        "rotate": _read_vec3_attr(b_ref, "rotate", [0.0, 0.0, 0.0]) if b_exists else [0.0, 0.0, 0.0],
                    },
                    "ctrl_manual_trs": {
                        "translate": _read_vec3_attr(c_ref, "translate", [0.0, 0.0, 0.0]) if c_exists else [0.0, 0.0, 0.0],
                        "rotate": _read_vec3_attr(c_ref, "rotate", [0.0, 0.0, 0.0]) if c_exists else [0.0, 0.0, 0.0],
                        "scale": _read_vec3_attr(c_ref, "scale", [1.0, 1.0, 1.0]) if c_exists else [1.0, 1.0, 1.0],
                    },
                    "ctrl_attrs": _read_ctrl_custom_attrs(c_ref) if c_exists else {},
                    "joint_manual_trs": {
                        "translate": _read_vec3_attr(j_ref, "translate", [0.0, 0.0, 0.0]) if j_exists else [0.0, 0.0, 0.0],
                        "rotate": _read_vec3_attr(j_ref, "rotate", [0.0, 0.0, 0.0]) if j_exists else [0.0, 0.0, 0.0],
                        "scale": _read_vec3_attr(j_ref, "scale", [1.0, 1.0, 1.0]) if j_exists else [1.0, 1.0, 1.0],
                    },
                })

            rbf_summary = []
            for p in (r.get("rbf_poses") or []):
                rbf_summary.append({
                    "pose_id": p.get("pose_id", ""),
                    "label": p.get("label", ""),
                    "pose_index": int(p.get("pose_index", 0)),
                    "falloff": float(p.get("falloff", 180.0)),
                    "is_preset": bool(p.get("is_preset", False)),
                })

            exported_rigs.append({
                "rig_id": r.get("rig_id") or "",
                "side": r.get("side") or "left",
                "rig_style": r.get("rig_style") or "two_stage",
                "surface_offset_ratio": float(r.get("surface_offset_ratio", 0.18)),
                "driver_mode": r.get("driver_mode") or elbow_rig.DRIVER_MODE_LINEAR,
                "scale_mode": r.get("scale_mode") or elbow_rig.SCALE_MODE_UNIFORM,
                "parent_mode": r.get("parent_mode") or "arm",
                "cuff_pos_ratio": float(r.get("cuff_pos_ratio", 0.80)),
                "bend_axis": r.get("bend_axis") or "Y",
                "bend_sign": float(r.get("bend_sign", 1.0)),
                "axis_source": r.get("axis_source") or "anatomical",
                "has_controllers": has_controllers,
                "joints": {
                    "shoulder_long": r.get("shoulder_long") or "",
                    "shoulder_short": _short_name(r.get("shoulder_long") or ""),
                    "arm_long": r.get("arm_long") or "",
                    "arm_short": _short_name(r.get("arm_long") or ""),
                    "forearm_long": r.get("forearm_long") or "",
                    "forearm_short": _short_name(r.get("forearm_long") or ""),
                    "hand_long": r.get("hand_long") or "",
                    "hand_short": _short_name(r.get("hand_long") or ""),
                    "arm_length": float(r.get("arm_length", 10.0)),
                    "forearm_length": float(r.get("forearm_length", 10.0)),
                },
                "items": items_out,
                "rbf_poses": rbf_summary,
            })

        payload = {
            "schema_version": RIG_JSON_SCHEMA_VERSION,
            "export_type": EXPORT_TYPE_RIG_CONFIG,
            "saved_at": dt.datetime.now().isoformat(timespec="seconds"),
            "rig_count": len(exported_rigs),
            "rigs": exported_rigs,
            "role_vertex_maps": _serialize_role_vertex_maps(role_vertex_maps),
        }
        write_json_file(out_path, payload, indent=2)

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
        "path": out_path,
        "rig_count": len(exported_rigs),
        "rig_ids": [r["rig_id"] for r in exported_rigs],
        "role_map_count": len(payload.get("role_vertex_maps") or {}),
    }


def _apply_vec3_if_writable(node, attr_name, values):
    if not node or not cmds.objExists(node) or not isinstance(values, (list, tuple)) or len(values) < 3:
        return False
    if not all(elbow_rig._is_attr_writable(node, attr_name + ch) for ch in ("X", "Y", "Z")):
        return False
    try:
        cmds.setAttr(
            "{0}.{1}".format(node, attr_name),
            float(values[0]),
            float(values[1]),
            float(values[2]),
            type="double3",
        )
        return True
    except Exception:
        return False


def import_helper_rigs_from_json(
    json_path,
    restore_controllers=True,
    restore_role_maps=True,
    ctrl_size_scale=1.0,
    ctrl_shape=None,
    ctrl_line_width=2.0,
    restore_original_frame=True,
):
    """外部 JSON ファイルから補助ボーン構成・駆動パラメータ・手動調整値を現在シーンへ復元する。"""
    if not json_path or not os.path.isfile(json_path):
        raise RuntimeError(u"補助ボーン構成 JSON ファイルが見つかりません: {0}".format(json_path))

    payload = read_json_file(json_path)
    if not isinstance(payload, dict) or payload.get("export_type") != EXPORT_TYPE_RIG_CONFIG:
        raise RuntimeError(u"補助ボーン構成 JSON の形式が一致しません: {0}".format(json_path))

    rig_entries = list(payload.get("rigs") or [])
    if not rig_entries:
        raise RuntimeError(u"JSON 内にリグ構成データが含まれていません。")

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    imported_ids = []
    restored_ctrls = 0
    restored_attrs = 0
    warnings = []
    restored_role_maps = {}

    try:
        if abs(orig_frame - 0.0) > 1e-6:
            with qt.suspend_undo():
                cmds.currentTime(0.0, edit=True)

        for r_data in rig_entries:
            side_norm = "right" if str(r_data.get("side", "left")).lower().startswith("r") else "left"
            j_info = r_data.get("joints") or {}
            arm_l = _resolve_joint_in_scene(j_info.get("arm_long"), j_info.get("arm_short"))
            fore_l = _resolve_joint_in_scene(j_info.get("forearm_long"), j_info.get("forearm_short"))
            sh_l = _resolve_joint_in_scene(j_info.get("shoulder_long"), j_info.get("shoulder_short"))

            if not arm_l or not fore_l:
                warnings.append(
                    u"[{0}] 対象の Arm / ForeArm ジョイントが見つからないためスキップしました（{1} / {2}）。".format(
                        u"左" if side_norm == "left" else u"右",
                        j_info.get("arm_short") or "?",
                        j_info.get("forearm_short") or "?",
                    )
                )
                continue

            saved_items = {it.get("variant"): it for it in (r_data.get("items") or []) if it.get("variant")}
            include_outer = "outer" in saved_items
            include_inner = "inner" in saved_items
            include_lower = "lower" in saved_items
            include_cuff = "cuff" in saved_items
            if not any((include_outer, include_inner, include_lower, include_cuff)):
                warnings.append(u"[{0}] 有効な役割アイテムがないためスキップしました。".format(r_data.get("rig_id") or side_norm))
                continue

            saved_arm_len = max(1e-3, float(j_info.get("arm_length", 10.0)))
            rot_ratio = float(
                (saved_items.get("outer") or saved_items.get("inner") or {}).get("rot_follow_ratio", 0.5)
            )
            lower_rot_ratio = float((saved_items.get("lower") or {}).get("rot_follow_ratio", 0.10))
            push_out_ratio = float((saved_items.get("outer") or {}).get("push_amount", saved_arm_len * 0.10)) / saved_arm_len
            push_in_ratio = float((saved_items.get("inner") or {}).get("push_amount", saved_arm_len * 0.06)) / saved_arm_len
            push_lower_ratio = float((saved_items.get("lower") or {}).get("push_amount", saved_arm_len * 0.08)) / saved_arm_len
            scale_boost = float((saved_items.get("outer") or {}).get("scale_boost", 0.06))
            lower_scale_boost = float((saved_items.get("lower") or {}).get("scale_boost", 0.12))

            axis_ov = "auto"
            if str(r_data.get("axis_source", "")).lower() == "manual" and r_data.get("bend_axis"):
                sign_ch = "+" if float(r_data.get("bend_sign", 1.0)) >= 0.0 else "-"
                axis_ov = "{0}{1}".format(sign_ch, r_data.get("bend_axis"))

            step1_res = elbow_rig.create_elbow_helper_joints(
                arm_joint=arm_l,
                forearm_joint=fore_l,
                shoulder_joint=sh_l or None,
                side=side_norm,
                include_outer=include_outer,
                include_lower=include_lower,
                include_cuff=include_cuff,
                include_inner=include_inner,
                rig_style=r_data.get("rig_style") or "two_stage",
                surface_offset_ratio=float(r_data.get("surface_offset_ratio", 0.18)),
                parent_mode=r_data.get("parent_mode") or "arm",
                cuff_pos_ratio=float(r_data.get("cuff_pos_ratio", 0.80)),
                rot_follow_ratio=rot_ratio,
                lower_rot_follow_ratio=lower_rot_ratio,
                push_out_ratio=push_out_ratio,
                push_lower_ratio=push_lower_ratio,
                push_in_ratio=push_in_ratio,
                scale_boost=scale_boost,
                lower_scale_boost=lower_scale_boost,
                bend_axis_override=axis_ov,
                flip_direction=False,
                replace_existing=True,
                restore_original_frame=False,
            )
            new_rig_id = step1_res["rig_id"]

            want_ctrls = bool(restore_controllers and r_data.get("has_controllers", True))
            if want_ctrls:
                elbow_rig.attach_elbow_helper_controllers(
                    rig_id=new_rig_id,
                    driver_mode=r_data.get("driver_mode") or elbow_rig.DRIVER_MODE_LINEAR,
                    rot_follow_ratio=rot_ratio,
                    lower_rot_follow_ratio=lower_rot_ratio,
                    push_out_ratio=push_out_ratio,
                    push_lower_ratio=push_lower_ratio,
                    push_in_ratio=push_in_ratio,
                    scale_boost=scale_boost,
                    lower_scale_boost=lower_scale_boost,
                    scale_mode=r_data.get("scale_mode") or elbow_rig.SCALE_MODE_UNIFORM,
                    ctrl_size_scale=ctrl_size_scale,
                    ctrl_shape=ctrl_shape,
                    ctrl_line_width=ctrl_line_width,
                    bend_axis_override=axis_ov,
                    flip_direction=False,
                    restore_original_frame=False,
                )

            # 構築されたリグへ手動調整値（Base TRS / コントローラー TRS / カスタム属性）を復元する
            built_rig = None
            for cand in elbow_rig.list_existing_elbow_rigs():
                if cand.get("rig_id") == new_rig_id:
                    built_rig = cand
                    break

            if built_rig is not None:
                cur_arm_len = max(1e-3, float(built_rig.get("arm_length", saved_arm_len)))
                len_scale = cur_arm_len / saved_arm_len
                for b_it in (built_rig.get("items") or []):
                    vk = b_it.get("variant")
                    s_it = saved_items.get(vk)
                    if not s_it:
                        continue

                    base_l = b_it.get("base_joint_long") or ""
                    b_trs = s_it.get("base_manual_trs") or {}
                    if base_l and cmds.objExists(base_l):
                        _apply_vec3_if_writable(base_l, "translate", b_trs.get("translate"))
                        _apply_vec3_if_writable(base_l, "rotate", b_trs.get("rotate"))

                    if want_ctrls:
                        ctrl_l = b_it.get("ctrl_long") or ""
                        if ctrl_l and cmds.objExists(ctrl_l):
                            c_trs = s_it.get("ctrl_manual_trs") or {}
                            _apply_vec3_if_writable(ctrl_l, "translate", c_trs.get("translate"))
                            _apply_vec3_if_writable(ctrl_l, "rotate", c_trs.get("rotate"))
                            _apply_vec3_if_writable(ctrl_l, "scale", c_trs.get("scale"))
                            restored_ctrls += 1

                            for attr_n, attr_v in (s_it.get("ctrl_attrs") or {}).items():
                                if elbow_rig._is_attr_writable(ctrl_l, attr_n):
                                    val_out = float(attr_v)
                                    if attr_n == "pushOutAmount" and abs(len_scale - 1.0) > 1e-3:
                                        val_out *= len_scale
                                    try:
                                        cmds.setAttr("{0}.{1}".format(ctrl_l, attr_n), val_out)
                                        restored_attrs += 1
                                    except Exception:
                                        pass
                    else:
                        hj_l = b_it.get("joint_long") or ""
                        if hj_l and cmds.objExists(hj_l):
                            j_trs = s_it.get("joint_manual_trs") or {}
                            _apply_vec3_if_writable(hj_l, "translate", j_trs.get("translate"))
                            _apply_vec3_if_writable(hj_l, "rotate", j_trs.get("rotate"))
                            _apply_vec3_if_writable(hj_l, "scale", j_trs.get("scale"))

            has_custom_rbf = any(not p.get("is_preset", False) for p in (r_data.get("rbf_poses") or []))
            if has_custom_rbf:
                warnings.append(
                    u"[{0}] RBF カスタムポーズは必要に応じて再登録してください。".format(
                        u"左" if side_norm == "left" else u"右"
                    )
                )
            imported_ids.append(new_rig_id)

        # 役割別の登録頂点マップを現在シーンのメッシュへ照合・復元する
        if restore_role_maps:
            raw_role_maps = payload.get("role_vertex_maps") or {}
            for role_key in ("outer", "inner", "lower", "cuff"):
                entries = raw_role_maps.get(role_key) or []
                out_map = {}
                for ent in entries:
                    m_long = _resolve_mesh_in_scene(ent.get("mesh_long"), ent.get("mesh_short"))
                    if not m_long:
                        continue
                    saved_vc = int(ent.get("vertex_count", 0))
                    try:
                        cur_vc = int(cmds.polyEvaluate(m_long, vertex=True) or 0)
                    except Exception:
                        cur_vc = 0
                    if saved_vc > 0 and cur_vc > 0 and saved_vc != cur_vc:
                        warnings.append(
                            u"役割 '{0}' の登録頂点（{1}）は頂点数が異なるためスキップしました（JSON:{2} / 現在:{3}）。".format(
                                role_key, _short_name(m_long), saved_vc, cur_vc
                            )
                        )
                        continue
                    valid_idx = [int(i) for i in (ent.get("indices") or []) if 0 <= int(i) < cur_vc]
                    if valid_idx:
                        out_map[m_long] = sorted(set(valid_idx))
                if out_map:
                    restored_role_maps[role_key] = out_map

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
        "json_path": json_path,
        "imported_rigs": len(imported_ids),
        "rig_ids": imported_ids,
        "restored_controllers": restored_ctrls,
        "restored_attrs": restored_attrs,
        "restored_role_vertex_maps": restored_role_maps,
        "warnings": warnings,
        "source_rigs": rig_entries,
    }

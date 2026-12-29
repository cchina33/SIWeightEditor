# -*- coding: utf-8 -*-
"""基準フレーム（0F・A/Tポーズ）の頂点ワールド座標 JSON 保存・照合モジュール。"""

import datetime as dt
import math
import os

from maya import cmds
import maya.api.OpenMaya as om2

from ... import qt
from ...helpers.dag import (
    get_skin_cluster_for_mesh,
    get_visible_mesh_dag,
)
from ...helpers.file_io import (
    ensure_dir,
    make_legacy_safe_json_filename,
    make_safe_json_filename,
    read_json_file,
    write_json_file,
)
from .storage import _active_storage_dir


VTX_POS_REF_DIR_NAME = "_vtx_pos_refs"
VTX_POS_REF_TYPE = "vertex_position_ref"


def get_vtx_pos_ref_dir(storage_dir=None):
    """基準頂点座標 JSON の保存ディレクトリ（_vtx_pos_refs）を返す。"""
    base_dir = storage_dir if storage_dir is not None else _active_storage_dir()
    ref_dir = os.path.join(base_dir, VTX_POS_REF_DIR_NAME)
    return ensure_dir(ref_dir)


def get_vtx_pos_ref_path(mesh_long, storage_dir=None):
    """対象メッシュに対応する基準頂点座標 JSON のフルパスを返す。"""
    ref_dir = get_vtx_pos_ref_dir(storage_dir=storage_dir)
    return os.path.join(ref_dir, make_safe_json_filename(mesh_long))


def find_vtx_pos_ref_for_mesh(mesh_long, storage_dir=None):
    """指定メッシュに対応する基準頂点座標 JSON パスを探して返す（未保存なら None）。"""
    ref_dir = get_vtx_pos_ref_dir(storage_dir=storage_dir)
    if not ref_dir or not os.path.isdir(ref_dir):
        return None

    short_name = str(mesh_long or "").split("|")[-1]
    direct_candidates = [
        os.path.join(ref_dir, make_safe_json_filename(mesh_long)),
        os.path.join(ref_dir, make_legacy_safe_json_filename(mesh_long)),
    ]
    for cand in direct_candidates:
        if os.path.isfile(cand):
            data = read_json_file(cand)
            if isinstance(data, dict) and isinstance(data.get("points"), list):
                if data.get("mesh_long") == mesh_long or data.get("mesh_short") == short_name:
                    return cand

    best_exact = None
    best_exact_time = ""
    best_short = None
    best_short_time = ""
    for fname in sorted(os.listdir(ref_dir)):
        if not fname.lower().endswith(".json"):
            continue
        full_p = os.path.join(ref_dir, fname)
        if not os.path.isfile(full_p):
            continue
        data = read_json_file(full_p)
        if not isinstance(data, dict) or not isinstance(data.get("points"), list):
            continue
        saved_at = str(data.get("saved_at", ""))
        if data.get("mesh_long") == mesh_long:
            if best_exact is None or saved_at >= best_exact_time:
                best_exact = full_p
                best_exact_time = saved_at
        elif data.get("mesh_short") == short_name:
            if best_short is None or saved_at >= best_short_time:
                best_short = full_p
                best_short_time = saved_at
    return best_exact or best_short


def capture_mesh_world_points(mesh_long):
    """対象メッシュの全頂点ワールド座標・バウンディングボックス対角長・スキン有無を取得する。"""
    if not mesh_long or not cmds.objExists(mesh_long):
        raise RuntimeError("Mesh does not exist: {0}".format(mesh_long))

    shape_dag = get_visible_mesh_dag(mesh_long)
    if shape_dag is None:
        raise RuntimeError("No visible mesh shape found: {0}".format(mesh_long))

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = int(mesh_fn.numVertices)
    if num_verts <= 0:
        raise RuntimeError("Mesh has zero vertices: {0}".format(mesh_long))

    om_pts = mesh_fn.getPoints(om2.MSpace.kWorld)
    points = []
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    for pt in om_pts:
        x, y, z = float(pt.x), float(pt.y), float(pt.z)
        points.append([x, y, z])
        if x < min_x:
            min_x = x
        if x > max_x:
            max_x = x
        if y < min_y:
            min_y = y
        if y > max_y:
            max_y = y
        if z < min_z:
            min_z = z
        if z > max_z:
            max_z = z

    dx = max_x - min_x
    dy = max_y - min_y
    dz = max_z - min_z
    bbox_diag = math.sqrt(dx * dx + dy * dy + dz * dz)
    skin_cluster = get_skin_cluster_for_mesh(mesh_long)

    return {
        "vertex_count": num_verts,
        "points": points,
        "bbox_diag": bbox_diag,
        "has_skin": bool(skin_cluster),
        "skin_cluster": skin_cluster or "",
    }


def _save_single_mesh_ref_at_current_frame(mesh_long, ref_frame, storage_dir=None):
    """現在のフレーム状態のまま単一メッシュの基準頂点座標を JSON へ書き出す。"""
    cap = capture_mesh_world_points(mesh_long)
    short_name = str(mesh_long).split("|")[-1]
    payload = {
        "version": 1,
        "type": VTX_POS_REF_TYPE,
        "mesh_short": short_name,
        "mesh_long": mesh_long,
        "saved_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "ref_frame": float(ref_frame),
        "space": "world",
        "vertex_count": cap["vertex_count"],
        "has_skin": cap["has_skin"],
        "bbox_diag": cap["bbox_diag"],
        "points": cap["points"],
    }
    save_path = get_vtx_pos_ref_path(mesh_long, storage_dir=storage_dir)
    write_json_file(save_path, payload, indent=None)
    return {
        "mesh_long": mesh_long,
        "mesh_short": short_name,
        "save_path": save_path,
        "vertex_count": cap["vertex_count"],
        "ref_frame": float(ref_frame),
        "has_skin": cap["has_skin"],
    }


def save_meshes_vertex_positions(
    target_meshes,
    ref_frame=0.0,
    switch_to_ref_frame=True,
    storage_dir=None,
):
    """選択メッシュ群の基準フレーム（既定 0F）頂点ワールド座標を一括で JSON 保存する。"""
    meshes = [m for m in (target_meshes or []) if m and cmds.objExists(m)]
    if not meshes:
        return {"saved": [], "errors": [], "ref_frame": float(ref_frame), "switched_frame": False}

    orig_frame = float(cmds.currentTime(query=True))
    target_frame = float(ref_frame) if switch_to_ref_frame else orig_frame
    switched = False
    saved = []
    errors = []

    try:
        if switch_to_ref_frame and abs(orig_frame - target_frame) > 1e-6:
            with qt.suspend_undo():
                cmds.currentTime(target_frame, edit=True)
            switched = True

        for mesh_long in meshes:
            try:
                saved.append(
                    _save_single_mesh_ref_at_current_frame(
                        mesh_long,
                        ref_frame=target_frame,
                        storage_dir=storage_dir,
                    )
                )
            except Exception as exc:
                errors.append((str(mesh_long).split("|")[-1], str(exc)))
    finally:
        if switched:
            try:
                with qt.suspend_undo():
                    cmds.currentTime(orig_frame, edit=True)
            except Exception:
                pass

    return {
        "saved": saved,
        "errors": errors,
        "ref_frame": target_frame,
        "orig_frame": orig_frame,
        "switched_frame": switched,
    }


def _compare_single_mesh_at_current_frame(mesh_long, ref_path, ref_data, tolerance):
    """現在のフレーム状態のまま単一メッシュと参照 JSON の全頂点ワールド座標を照合する。"""
    short_name = str(mesh_long).split("|")[-1]
    cap = capture_mesh_world_points(mesh_long)
    cur_points = cap["points"]
    ref_points = ref_data.get("points") or []
    cur_count = len(cur_points)
    ref_count = len(ref_points)

    if cur_count != ref_count:
        return {
            "mesh_long": mesh_long,
            "mesh_short": short_name,
            "ref_path": ref_path,
            "status": "vertex_count_mismatch",
            "ref_frame": float(ref_data.get("ref_frame", 0.0)),
            "ref_vertex_count": ref_count,
            "cur_vertex_count": cur_count,
            "matched_count": 0,
            "mismatched_count": 0,
            "max_error": 0.0,
            "avg_error": 0.0,
            "mismatched_indices": [],
            "mismatched_components": [],
            "has_skin": cap["has_skin"],
        }

    tol = max(0.0, float(tolerance))
    tol_sq = tol * tol
    mismatched_indices = []
    max_err = 0.0
    sum_err = 0.0

    for vid in range(cur_count):
        cp = cur_points[vid]
        rp = ref_points[vid]
        dx = float(cp[0]) - float(rp[0])
        dy = float(cp[1]) - float(rp[1])
        dz = float(cp[2]) - float(rp[2])
        d_sq = dx * dx + dy * dy + dz * dz
        if d_sq > 0.0:
            d = math.sqrt(d_sq)
            sum_err += d
            if d > max_err:
                max_err = d
        if d_sq > tol_sq:
            mismatched_indices.append(vid)

    avg_err = (sum_err / float(cur_count)) if cur_count > 0 else 0.0
    mismatched_count = len(mismatched_indices)
    matched_count = cur_count - mismatched_count
    status = "matched" if mismatched_count == 0 else "mismatch"
    mismatched_components = ["{0}.vtx[{1}]".format(mesh_long, vid) for vid in mismatched_indices]

    return {
        "mesh_long": mesh_long,
        "mesh_short": short_name,
        "ref_path": ref_path,
        "status": status,
        "ref_frame": float(ref_data.get("ref_frame", 0.0)),
        "ref_vertex_count": ref_count,
        "cur_vertex_count": cur_count,
        "matched_count": matched_count,
        "mismatched_count": mismatched_count,
        "max_error": max_err,
        "avg_error": avg_err,
        "mismatched_indices": mismatched_indices,
        "mismatched_components": mismatched_components,
        "has_skin": cap["has_skin"],
    }


def verify_meshes_vertex_positions(
    target_meshes,
    tolerance=0.001,
    ref_frame=None,
    switch_to_ref_frame=True,
    storage_dir=None,
):
    """選択メッシュ群の頂点ワールド座標を保存済み基準 JSON と一括照合して結果一覧を返す。"""
    meshes = [m for m in (target_meshes or []) if m]
    if not meshes:
        return {"results": [], "all_mismatched_components": [], "checked_frame": None}

    orig_frame = float(cmds.currentTime(query=True))
    # 事前に各メッシュの参照 JSON と照合先フレームを解決しておく
    prepared = []
    frame_groups = {}
    immediate_results = []

    for mesh_long in meshes:
        short_name = str(mesh_long).split("|")[-1]
        if not cmds.objExists(mesh_long):
            immediate_results.append({
                "mesh_long": mesh_long,
                "mesh_short": short_name,
                "ref_path": None,
                "status": "missing_mesh",
                "ref_frame": float(ref_frame) if ref_frame is not None else 0.0,
                "ref_vertex_count": 0,
                "cur_vertex_count": 0,
                "matched_count": 0,
                "mismatched_count": 0,
                "max_error": 0.0,
                "avg_error": 0.0,
                "mismatched_indices": [],
                "mismatched_components": [],
                "has_skin": False,
            })
            continue

        ref_path = find_vtx_pos_ref_for_mesh(mesh_long, storage_dir=storage_dir)
        ref_data = read_json_file(ref_path) if ref_path else None
        if not isinstance(ref_data, dict) or not isinstance(ref_data.get("points"), list):
            immediate_results.append({
                "mesh_long": mesh_long,
                "mesh_short": short_name,
                "ref_path": None,
                "status": "no_reference",
                "ref_frame": float(ref_frame) if ref_frame is not None else 0.0,
                "ref_vertex_count": 0,
                "cur_vertex_count": 0,
                "matched_count": 0,
                "mismatched_count": 0,
                "max_error": 0.0,
                "avg_error": 0.0,
                "mismatched_indices": [],
                "mismatched_components": [],
                "has_skin": bool(get_skin_cluster_for_mesh(mesh_long)),
            })
            continue

        use_frame = (
            float(ref_frame)
            if ref_frame is not None
            else float(ref_data.get("ref_frame", 0.0))
        )
        eval_frame = use_frame if switch_to_ref_frame else orig_frame
        prepared.append((mesh_long, ref_path, ref_data, eval_frame))
        frame_groups.setdefault(eval_frame, []).append((mesh_long, ref_path, ref_data))

    results_by_mesh = {}
    switched = False
    try:
        for eval_frame, group_items in frame_groups.items():
            if switch_to_ref_frame and abs(float(cmds.currentTime(query=True)) - eval_frame) > 1e-6:
                with qt.suspend_undo():
                    cmds.currentTime(eval_frame, edit=True)
                switched = True
            for mesh_long, ref_path, ref_data in group_items:
                res = _compare_single_mesh_at_current_frame(
                    mesh_long,
                    ref_path=ref_path,
                    ref_data=ref_data,
                    tolerance=tolerance,
                )
                res["checked_frame"] = eval_frame
                results_by_mesh[mesh_long] = res
    finally:
        if switched:
            try:
                with qt.suspend_undo():
                    cmds.currentTime(orig_frame, edit=True)
            except Exception:
                pass

    imm_map = {r["mesh_long"]: r for r in immediate_results}
    ordered_results = []
    all_mismatched_components = []
    for mesh_long in meshes:
        entry = results_by_mesh.get(mesh_long) or imm_map.get(mesh_long)
        if entry is not None:
            ordered_results.append(entry)
            all_mismatched_components.extend(entry.get("mismatched_components") or [])

    return {
        "results": ordered_results,
        "all_mismatched_components": all_mismatched_components,
        "orig_frame": orig_frame,
        "switched_frame": switched,
    }


def collect_selected_vertex_indices_by_mesh():
    """現在のビューポート選択（頂点・エッジ・フェース）から {mesh_long: set(vtx_id)} を返す。"""
    sel = cmds.ls(sl=True, long=True) or []
    comp_sel = [s for s in sel if "." in s]
    if not comp_sel:
        return {}

    try:
        vtx_list = cmds.polyListComponentConversion(comp_sel, toVertex=True) or []
        flat_vtx = cmds.ls(vtx_list, flatten=True, long=True) or []
    except Exception:
        flat_vtx = []

    by_mesh = {}
    for item in flat_vtx:
        if ".vtx[" not in item or not item.endswith("]"):
            continue
        node_part, idx_part = item.split(".vtx[", 1)
        idx_str = idx_part[:-1]
        if not idx_str.isdigit():
            continue
        vid = int(idx_str)
        if not cmds.objExists(node_part):
            continue
        ntype = cmds.nodeType(node_part)
        if ntype == "mesh":
            parents = cmds.listRelatives(node_part, parent=True, fullPath=True) or []
            mesh_long = parents[0] if parents else node_part
        else:
            mesh_long = node_part
        by_mesh.setdefault(mesh_long, set()).add(vid)
    return by_mesh


def restore_meshes_vertex_positions(
    target_meshes,
    tolerance=0.001,
    ref_frame=None,
    switch_to_ref_frame=True,
    selected_vtx_map=None,
    allow_skinned=False,
    storage_dir=None,
):
    """ズレが検出された頂点を保存済み 0F 基準 JSON のワールド座標へ Undo 可能に戻す。"""
    meshes = [m for m in (target_meshes or []) if m]
    if not meshes:
        return {
            "restored": [],
            "skipped": [],
            "total_moved_vertices": 0,
            "orig_frame": float(cmds.currentTime(query=True)),
            "switched_frame": False,
        }

    orig_frame = float(cmds.currentTime(query=True))
    orig_sel = cmds.ls(sl=True, long=True) or []
    verify_res = verify_meshes_vertex_positions(
        meshes,
        tolerance=tolerance,
        ref_frame=ref_frame,
        switch_to_ref_frame=switch_to_ref_frame,
        storage_dir=storage_dir,
    )

    frame_groups = {}
    skipped = []
    for entry in verify_res.get("results") or []:
        st = entry["status"]
        mesh_long = entry["mesh_long"]
        mesh_short = entry["mesh_short"]
        if st == "matched":
            continue
        if st != "mismatch":
            skipped.append((mesh_short, st))
            continue
        if entry.get("has_skin") and not allow_skinned:
            skipped.append((mesh_short, "has_skin"))
            continue

        mismatched_ids = list(entry.get("mismatched_indices") or [])
        if selected_vtx_map is not None:
            allowed_ids = selected_vtx_map.get(mesh_long)
            if not allowed_ids:
                continue
            target_ids = [vid for vid in mismatched_ids if vid in allowed_ids]
        else:
            target_ids = mismatched_ids

        if not target_ids:
            continue

        use_frame = float(entry.get("checked_frame", orig_frame))
        frame_groups.setdefault(use_frame, []).append((entry, target_ids))

    restored = []
    total_moved = 0
    switched = False

    if frame_groups:
        # 一時的なフレーム移動は Undo 履歴に残さないようにし、Ctrl+Z 1 回で頂点修正そのものを戻せるようにする
        try:
            for eval_frame, group_items in frame_groups.items():
                if switch_to_ref_frame and abs(float(cmds.currentTime(query=True)) - eval_frame) > 1e-6:
                    with qt.suspend_undo():
                        cmds.currentTime(eval_frame, edit=True)
                    switched = True

                cmds.undoInfo(openChunk=True, chunkName="SIWE_RestoreVtxPosRef")
                try:
                    for entry, target_ids in group_items:
                        mesh_long = entry["mesh_long"]
                        ref_data = read_json_file(entry["ref_path"])
                        ref_points = (ref_data or {}).get("points") or []
                        moved_here = 0
                        for vid in target_ids:
                            if vid < 0 or vid >= len(ref_points):
                                continue
                            rp = ref_points[vid]
                            comp = "{0}.vtx[{1}]".format(mesh_long, vid)
                            cmds.xform(comp, ws=True, t=(float(rp[0]), float(rp[1]), float(rp[2])))
                            moved_here += 1

                        if moved_here > 0:
                            try:
                                shape_dag = get_visible_mesh_dag(mesh_long)
                                if shape_dag is not None:
                                    cmds.dgdirty(shape_dag.fullPathName())
                            except Exception:
                                pass
                            total_moved += moved_here
                            restored.append({
                                "mesh_long": mesh_long,
                                "mesh_short": entry["mesh_short"],
                                "moved_count": moved_here,
                                "checked_frame": eval_frame,
                                "has_skin": bool(entry.get("has_skin")),
                            })
                finally:
                    cmds.undoInfo(closeChunk=True)
        finally:
            if switched:
                try:
                    with qt.suspend_undo():
                        cmds.currentTime(orig_frame, edit=True)
                except Exception:
                    pass
            if orig_sel:
                existing_sel = [n for n in orig_sel if cmds.objExists(n.split(".")[0])]
                if existing_sel:
                    try:
                        with qt.suspend_undo():
                            cmds.select(existing_sel, replace=True)
                    except Exception:
                        pass

    return {
        "restored": restored,
        "skipped": skipped,
        "total_moved_vertices": total_moved,
        "orig_frame": orig_frame,
        "switched_frame": switched,
    }

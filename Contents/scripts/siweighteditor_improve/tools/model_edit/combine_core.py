# -*- coding: utf-8 -*-
"""モデル＆ボーン修正中の複数メッシュ Combine 結合およびウェイト統合処理。"""

import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import sys

from maya import cmds
import maya.api.OpenMaya as om2
import maya.api.OpenMayaAnim as oma2
import maya.api.OpenMayaRender as omr

from ... import common
from ...helpers.dag import get_visible_mesh_dag as _get_visible_mesh_dag
from .. import rig_cleanup_helper

from .restore_core import _cleanup_unused_intermediate_shapes, _compute_restored_weights_by_surface, _resolve_target_mesh_for_record, _safe_freeze_transform
from .storage import COMBINE_SUFFIX, WEIGHT_EPSILON, _active_storage_dir, _get_skin_cluster, _make_safe_filename, archive_json_files_to_old, delete_memory_record, is_memory_record_path, load_record_payload, make_memory_record_key, normalize_record_key, record_exists, set_memory_payload


def make_combined_object_name(base_mesh_name):
    """基準メッシュ名から末尾に _Combine を付けた結合後オブジェクト名を返す。"""
    short_name = str(base_mesh_name or "").split("|")[-1].split(":")[-1].strip()
    if not short_name:
        short_name = "mesh"
    if short_name.endswith(COMBINE_SUFFIX):
        return short_name
    return short_name + COMBINE_SUFFIX

def make_combined_json_filename(combined_mesh_long, storage_dir=None):
    """結合後メッシュ名に一致する JSON ファイル名を返す（別フルパス衝突時のみハッシュ付与）。"""
    short_name = str(combined_mesh_long or "").split("|")[-1]
    safe = re.sub(r'[\\/:*?"<>|]+', "_", short_name).strip("_") or ("mesh" + COMBINE_SUFFIX)
    preferred = safe + ".json"
    target_dir = storage_dir if storage_dir is not None else _active_storage_dir()
    preferred_path = os.path.join(target_dir, preferred)
    if os.path.exists(preferred_path):
        try:
            with open(preferred_path, "r") as fp:
                existing = json.load(fp)
            existing_long = existing.get("mesh_long") or ""
            if existing_long and existing_long != combined_mesh_long:
                return _make_safe_filename(combined_mesh_long)
        except Exception:
            pass
    return preferred

def _get_mesh_shading_engines(mesh_node):
    """メッシュの可視シェイプへ接続されている shadingEngine 名を重複なく返す。"""
    shapes = cmds.listRelatives(mesh_node, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
    sgs = []
    seen = set()
    for shape in shapes:
        conns = cmds.listConnections(shape, type="shadingEngine") or []
        for sg in conns:
            if sg and sg not in seen:
                seen.add(sg)
                sgs.append(sg)
    return sgs

def _get_mesh_object_sets(mesh_node):
    """メッシュが所属する通常の objectSet 名一覧を返す。"""
    found = []
    seen = set()
    try:
        all_sets = cmds.listSets(object=mesh_node) or []
    except Exception:
        all_sets = []
    for s_name in all_sets:
        if not s_name or s_name in seen or not cmds.objExists(s_name):
            continue
        try:
            if cmds.nodeType(s_name) != "objectSet":
                continue
        except Exception:
            continue
        seen.add(s_name)
        found.append(s_name)
    return found

def _get_outliner_sibling_index(node_long, exclude_nodes=None):
    """親配下（またはワールド直下）におけるアウトライナー並び順インデックスを返す。"""
    parents = cmds.listRelatives(node_long, parent=True, fullPath=True) or []
    if parents:
        siblings = cmds.listRelatives(parents[0], children=True, fullPath=True) or []
    else:
        siblings = cmds.ls(assemblies=True, long=True) or []
    excluded = set(exclude_nodes or [])
    pos = 0
    for sib in siblings:
        if sib == node_long:
            return pos
        if sib not in excluded:
            pos += 1
    return -1

def _resolve_non_combined_parent(node_long, combined_set):
    """結合対象メッシュ群に含まれない最も近い親トランスフォーム（フルパス）を返す。"""
    cur = node_long
    while True:
        parents = cmds.listRelatives(cur, parent=True, fullPath=True) or []
        if not parents:
            return None
        parent_long = parents[0]
        if parent_long not in combined_set:
            return parent_long
        cur = parent_long

def combine_meshes_preserving_info(
    mesh_longs,
    base_mesh_long=None,
    merge_threshold=0.001,
    target_name=None,
):
    """複数メッシュを結合し、頂点マージ・トランスフォームリセット・ピボット原点移動・_Combine リネームを行う。"""
    unique_meshes = []
    seen = set()
    for item in (mesh_longs or []):
        if not item or not cmds.objExists(item):
            continue
        found = cmds.ls(item, long=True) or []
        if not found:
            continue
        full_p = found[0]
        if full_p in seen:
            continue
        if _get_visible_mesh_dag(full_p) is None:
            continue
        seen.add(full_p)
        unique_meshes.append(full_p)

    if len(unique_meshes) < 2:
        raise RuntimeError("At least 2 valid polygon meshes are required to combine.")

    base_mesh = base_mesh_long if (base_mesh_long in seen) else unique_meshes[-1]
    desired_name = target_name.strip() if (isinstance(target_name, str) and target_name.strip()) else make_combined_object_name(base_mesh)

    # 基準オブジェクトの親階層・アウトライナー順・所属 objectSet・マテリアル構成を事前に控える
    parent_long = _resolve_non_combined_parent(base_mesh, seen)
    sibling_idx = _get_outliner_sibling_index(base_mesh, exclude_nodes=seen)
    member_sets = _get_mesh_object_sets(base_mesh)

    all_sgs = []
    seen_sgs = set()
    for m_path in unique_meshes:
        for sg in _get_mesh_shading_engines(m_path):
            if sg not in seen_sgs:
                seen_sgs.add(sg)
                all_sgs.append(sg)
    single_sg = all_sgs[0] if len(all_sgs) == 1 else None

    # 反転法線（opposite フラグ）を持つシェイプを結合前に正規化する
    for m_path in unique_meshes:
        shapes = cmds.listRelatives(m_path, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
        for shape in shapes:
            try:
                if cmds.getAttr(shape + ".opposite"):
                    cmds.polyNormal(m_path, normalMode=0, userNormalMode=0, constructionHistory=False)
                    cmds.setAttr(shape + ".opposite", False)
            except Exception:
                pass
        try:
            cmds.delete(m_path, constructionHistory=True)
        except Exception:
            pass

    # polyUnite で結合メッシュを生成する
    unite_res = cmds.polyUnite(unique_meshes, constructionHistory=True, mergeUVSets=True)
    if not unite_res:
        raise RuntimeError("polyUnite returned no result.")
    comb_candidates = cmds.ls(unite_res[0], long=True) or []
    if not comb_candidates:
        raise RuntimeError("Combined mesh node not found after polyUnite.")
    comb_node = comb_candidates[0]

    # 全対象が単一マテリアルの場合はオブジェクト単位でクリーンに再割り当てする
    if single_sg and cmds.objExists(single_sg):
        comb_shapes = cmds.listRelatives(comb_node, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
        if comb_shapes:
            try:
                cmds.sets(comb_shapes[0], edit=True, forceElement=single_sg)
            except Exception as exc:
                print("ModelEdit combine material assign warning:", exc)

    # 結合ヒストリを削除して不要な元ノード残骸を取り除く
    try:
        cmds.delete(comb_node, constructionHistory=True)
    except Exception:
        pass

    # 境界などの重複頂点をマージする
    threshold = max(0.0, float(merge_threshold))
    vtx_before_merge = int(cmds.polyEvaluate(comb_node, vertex=True) or 0)
    try:
        cmds.polyMergeVertex(
            comb_node,
            distance=threshold,
            alwaysMergeTwoVertices=False,
            constructionHistory=False,
        )
    except Exception as exc:
        print("ModelEdit combine polyMergeVertex warning:", exc)
    try:
        cmds.delete(comb_node, constructionHistory=True)
    except Exception:
        pass
    vtx_after_merge = int(cmds.polyEvaluate(comb_node, vertex=True) or 0)

    # 基準オブジェクトの親グループとアウトライナー並び順を復元する
    if parent_long and cmds.objExists(parent_long):
        try:
            parented = cmds.parent(comb_node, parent_long)
            if parented:
                comb_node = (cmds.ls(parented[0], long=True) or [comb_node])[0]
        except Exception as exc:
            print("ModelEdit combine reparent warning:", exc)

    if sibling_idx >= 0:
        try:
            cur_idx = _get_outliner_sibling_index(comb_node)
            if cur_idx >= 0 and cur_idx != sibling_idx:
                cmds.reorder(comb_node, relative=(sibling_idx - cur_idx))
        except Exception:
            pass

    # ピボットを原点 (0, 0, 0) へ移動し、トランスフォーム（移動・回転・スケール）をリセットする
    try:
        cmds.move(
            0.0,
            0.0,
            0.0,
            comb_node + ".scalePivot",
            comb_node + ".rotatePivot",
            rotatePivotRelative=True,
        )
    except Exception as exc:
        print("ModelEdit combine pre-pivot move warning:", exc)

    _safe_freeze_transform(comb_node)

    # 親階層にトランスフォームがある場合も含め、リセット後に原点 (0, 0, 0) ピボットを保証する
    try:
        cmds.move(
            0.0,
            0.0,
            0.0,
            comb_node + ".scalePivot",
            comb_node + ".rotatePivot",
            rotatePivotRelative=True,
        )
    except Exception as exc:
        print("ModelEdit combine pivot move warning:", exc)

    _cleanup_unused_intermediate_shapes(comb_node)

    # 末尾に _Combine を付けた名前へリネームする
    renamed = cmds.rename(comb_node, desired_name)
    comb_long = (cmds.ls(renamed, long=True) or [renamed])[0]
    comb_short = comb_long.split("|")[-1]

    # 基準オブジェクトが所属していた objectSet へ再登録する
    for s_name in member_sets:
        if cmds.objExists(s_name):
            try:
                cmds.sets(comb_long, edit=True, forceElement=s_name)
            except Exception:
                pass

    return {
        "combined_long": comb_long,
        "combined_short": comb_short,
        "vtx_before_merge": vtx_before_merge,
        "vtx_after_merge": vtx_after_merge,
        "merged_vtx_count": max(0, vtx_before_merge - vtx_after_merge),
        "parent_long": parent_long,
        "single_sg": single_sg,
    }

def build_combined_skin_payload(combined_mesh_long, source_payloads, base_payload=None):
    """複数メッシュの修正中 JSON を統合し、結合後メッシュの実頂点に合わせた結合 JSON ペイロードを生成する。"""
    if not source_payloads or len(source_payloads) < 2:
        raise RuntimeError("At least 2 source payloads are required to build a combined payload.")

    shape_dag = _get_visible_mesh_dag(combined_mesh_long)
    if shape_dag is None:
        raise RuntimeError("No visible mesh shape found on combined mesh: {0}".format(combined_mesh_long))

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = mesh_fn.numVertices
    if num_verts <= 0:
        raise RuntimeError("Combined mesh has no vertices: {0}".format(combined_mesh_long))

    new_points = mesh_fn.getPoints(om2.MSpace.kWorld)
    new_points_list = [[float(p.x), float(p.y), float(p.z)] for p in new_points]
    new_poly_counts, new_poly_connects = mesh_fn.getVertices()

    # インフルエンス一覧・ジョイントスナップショット・スキン設定を統合する
    merged_influences = []
    inf_to_idx = {}
    merged_joint_snapshot = {}

    ref_points = []
    ref_poly_counts = []
    ref_poly_connects = []
    ref_weights = []
    vtx_offset = 0

    for src in source_payloads:
        src_infs = src.get("influences") or []
        local_map = {}
        for old_idx, inf_name in enumerate(src_infs):
            if inf_name not in inf_to_idx:
                inf_to_idx[inf_name] = len(merged_influences)
                merged_influences.append(inf_name)
            local_map[old_idx] = inf_to_idx[inf_name]

        src_snap = src.get("joint_snapshot") or {}
        if isinstance(src_snap, dict):
            for j_key, j_val in src_snap.items():
                if j_key not in merged_joint_snapshot:
                    merged_joint_snapshot[j_key] = j_val

        src_points = src.get("points") or []
        src_counts = src.get("poly_counts") or []
        src_connects = src.get("poly_connects") or []
        src_weights = src.get("weights") or []

        ref_points.extend(src_points)
        ref_poly_counts.extend(int(c) for c in src_counts)
        ref_poly_connects.extend(int(i) + vtx_offset for i in src_connects)

        for vid in range(len(src_points)):
            entries = src_weights[vid] if vid < len(src_weights) else []
            remapped = []
            for old_inf_idx, w_val in entries:
                mapped_idx = local_map.get(old_inf_idx)
                if mapped_idx is not None and float(w_val) > WEIGHT_EPSILON:
                    remapped.append([mapped_idx, float(w_val)])
            ref_weights.append(remapped)

        vtx_offset += len(src_points)

    if not merged_influences:
        raise RuntimeError("No influences found across source JSON payloads.")
    if not ref_points or not ref_poly_counts:
        raise RuntimeError("Source JSON payloads have no polygon geometry to sample weights from.")

    primary = base_payload if (base_payload in source_payloads) else source_payloads[-1]
    base_params = dict(primary.get("skin_params") or {})
    max_infs_all = max(
        max(1, int((src.get("skin_params") or {}).get("maxInfluences", 4)))
        for src in source_payloads
    )
    skin_params = {
        "skinningMethod": int(base_params.get("skinningMethod", 0)),
        "dropoffRate": float(base_params.get("dropoffRate", 4.0)),
        "maintainMaxInfluences": bool(base_params.get("maintainMaxInfluences", False)),
        "maxInfluences": max_infs_all,
        "bindMethod": int(base_params.get("bindMethod", 0)),
        "normalizeWeights": int(base_params.get("normalizeWeights", 1)),
    }

    saved_frame = primary.get("saved_frame")
    edit_frame = primary.get("edit_frame")
    for src in source_payloads:
        if saved_frame is None and src.get("saved_frame") is not None:
            saved_frame = src.get("saved_frame")
        if edit_frame is None and src.get("edit_frame") is not None:
            edit_frame = src.get("edit_frame")

    # 統合した仮想サーフェスから結合・頂点マージ後の実頂点へウェイトをマッピングする
    ref_payload = {
        "points": ref_points,
        "poly_counts": ref_poly_counts,
        "poly_connects": ref_poly_connects,
        "weights": ref_weights,
    }
    identity_inf_map = {idx: idx for idx in range(len(merged_influences))}
    sampled_per_vtx, _ = _compute_restored_weights_by_surface(
        new_points,
        ref_payload,
        identity_inf_map,
        skin_params["maintainMaxInfluences"],
        skin_params["maxInfluences"],
    )

    sparse_weights = []
    for w_dict in sampled_per_vtx:
        if not w_dict:
            sparse_weights.append([[0, 1.0]])
        else:
            entries = sorted(
                ([int(inf_idx), float(w_val)] for inf_idx, w_val in w_dict.items() if w_val > WEIGHT_EPSILON),
                key=lambda pair: pair[0],
            )
            sparse_weights.append(entries if entries else [[0, 1.0]])

    return {
        "version": 2,
        "mesh_short": combined_mesh_long.split("|")[-1],
        "mesh_long": combined_mesh_long,
        "saved_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "editing",
        "saved_frame": float(saved_frame) if saved_frame is not None else None,
        "edit_frame": float(edit_frame) if edit_frame is not None else None,
        "vertex_count": num_verts,
        "influences": merged_influences,
        "joint_snapshot": merged_joint_snapshot,
        "skin_params": skin_params,
        "points": new_points_list,
        "poly_counts": [int(c) for c in new_poly_counts],
        "poly_connects": [int(i) for i in new_poly_connects],
        "weights": sparse_weights,
        "combined_from": [src.get("mesh_short", "") for src in source_payloads],
    }

def combine_editing_meshes_and_json(
    source_records,
    base_record=None,
    merge_threshold=0.001,
    target_name=None,
):
    """修正中レコード群の対象メッシュを結合し、結合後データ（JSON またはメモリ）を保存して元データを整理する。"""
    if not source_records or len(source_records) < 2:
        raise RuntimeError("At least 2 editing records are required to combine.")

    resolved_items = []
    seen_paths = set()
    seen_meshes = set()
    for rec in source_records:
        rec_path = rec.get("path") or ""
        if not rec_path or not record_exists(rec_path):
            raise RuntimeError("Record does not exist: {0}".format(rec_path))
        norm_p = normalize_record_key(rec_path)
        if norm_p in seen_paths:
            continue
        seen_paths.add(norm_p)

        payload = load_record_payload(rec_path)

        if payload.get("status", "editing") != "editing":
            raise RuntimeError(
                "Only records in 'editing' status (after Step 1) can be combined: {0}".format(
                    rec.get("mesh_short", os.path.basename(rec_path))
                )
            )

        target_mesh = _resolve_target_mesh_for_record(payload)
        if not target_mesh or not cmds.objExists(target_mesh):
            raise RuntimeError(
                "Mesh not found in scene: {0}".format(payload.get("mesh_short", rec.get("mesh_short", "")))
            )
        if _get_skin_cluster(target_mesh):
            raise RuntimeError(
                "Mesh is still skinned (run Step 1 first): {0}".format(target_mesh.split("|")[-1])
            )
        if target_mesh in seen_meshes:
            continue
        seen_meshes.add(target_mesh)
        resolved_items.append((rec, payload, target_mesh))

    if len(resolved_items) < 2:
        raise RuntimeError("At least 2 distinct editing meshes in the scene are required.")

    base_path_norm = (
        normalize_record_key(base_record["path"])
        if (base_record and base_record.get("path"))
        else None
    )
    base_mesh_long = None
    base_payload = None
    for rec, payload, target_mesh in resolved_items:
        if base_path_norm and normalize_record_key(rec["path"]) == base_path_norm:
            base_mesh_long = target_mesh
            base_payload = payload
            break
    if base_mesh_long is None:
        base_mesh_long = resolved_items[-1][2]
        base_payload = resolved_items[-1][1]

    mesh_longs = [item[2] for item in resolved_items]
    source_payloads = [item[1] for item in resolved_items]
    source_paths = [item[0]["path"] for item in resolved_items]

    # メッシュ結合・頂点マージ・トランスフォームリセット・ピボット原点移動・リネームを実行する
    combine_info = combine_meshes_preserving_info(
        mesh_longs=mesh_longs,
        base_mesh_long=base_mesh_long,
        merge_threshold=merge_threshold,
        target_name=target_name,
    )
    combined_long = combine_info["combined_long"]
    combined_short = combine_info["combined_short"]

    # 結合後の最終メッシュ形状に合わせて統合ウェイトペイロードを構築する
    combined_payload = build_combined_skin_payload(
        combined_mesh_long=combined_long,
        source_payloads=source_payloads,
        base_payload=base_payload,
    )

    all_memory_sources = all(is_memory_record_path(p) for p in source_paths)
    archived_files = []
    if all_memory_sources:
        combined_payload["storage"] = "memory"
        json_path = make_memory_record_key(combined_long)
        set_memory_payload(json_path, combined_payload)
        json_filename = "{0} [RAM]".format(combined_short)
        for src_p in source_paths:
            if src_p != json_path:
                delete_memory_record(src_p)
    else:
        combined_payload["storage"] = "disk"
        storage_dir = _active_storage_dir()
        json_filename = make_combined_json_filename(combined_long, storage_dir=storage_dir)
        json_path = os.path.join(storage_dir, json_filename)
        with open(json_path, "w") as fp:
            json.dump(combined_payload, fp)

        norm_new_json = normalize_record_key(json_path)
        disk_paths_to_archive = []
        for src_p in source_paths:
            if is_memory_record_path(src_p):
                delete_memory_record(src_p)
            elif normalize_record_key(src_p) != norm_new_json:
                disk_paths_to_archive.append(src_p)
        archived_files = archive_json_files_to_old(disk_paths_to_archive, storage_dir=storage_dir)

    return {
        "combined_long": combined_long,
        "combined_short": combined_short,
        "json_path": json_path,
        "json_filename": json_filename if all_memory_sources else os.path.basename(json_path),
        "is_memory": all_memory_sources,
        "archived_files": archived_files,
        "vtx_before_merge": combine_info["vtx_before_merge"],
        "vtx_after_merge": combine_info["vtx_after_merge"],
        "merged_vtx_count": combine_info["merged_vtx_count"],
        "influence_count": len(combined_payload["influences"]),
        "source_count": len(resolved_items),
        "parent_long": combine_info["parent_long"],
        "single_sg": combine_info["single_sg"],
    }

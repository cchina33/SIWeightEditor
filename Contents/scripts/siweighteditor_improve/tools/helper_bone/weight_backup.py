# -*- coding: utf-8 -*-
"""補助ボーン専用のウェイト JSON 保存・復元モジュール（導入前保護ベースライン＋補助込みスナップショット）。"""

import datetime as dt
import os
import shutil

from maya import cmds
import maya.api.OpenMaya as om2
import maya.api.OpenMayaAnim as om2Anim

from ...helpers.dag import (
    get_skin_cluster_for_mesh,
    get_visible_mesh_dag,
)
from ...helpers.file_io import (
    ensure_dir,
    make_safe_json_filename,
    read_json_file,
    write_json_file,
)
from ...helpers.skin_weight import (
    DUST_EPS,
    clean_and_normalize_weight_vector,
    ensure_influences_on_skin,
    set_weights_without_norm_warning,
)
from ..model_edit.storage import _active_storage_dir


HELPER_WEIGHT_DIR_NAME = "_helper_bone_weights"
BACKUP_TYPE_BASE = "helper_bone_base_weights"
BACKUP_TYPE_HELPER = "helper_bone_latest_weights"


def get_helper_weight_dir(storage_dir=None):
    """補助ボーン専用ウェイト JSON の保存ディレクトリ（_helper_bone_weights）を返す。"""
    base_dir = storage_dir if storage_dir is not None else _active_storage_dir()
    target_dir = os.path.join(base_dir, HELPER_WEIGHT_DIR_NAME)
    return ensure_dir(target_dir)


def _make_typed_json_path(mesh_long, suffix_tag, storage_dir=None):
    base_name = make_safe_json_filename(mesh_long)
    stem, ext = os.path.splitext(base_name)
    file_name = "{0}__{1}{2}".format(stem, suffix_tag, ext or ".json")
    return os.path.join(get_helper_weight_dir(storage_dir=storage_dir), file_name)


def get_base_weight_path(mesh_long, storage_dir=None):
    """補助ジョイント導入前のベースラインウェイト JSON パスを返す。"""
    return _make_typed_json_path(mesh_long, "base", storage_dir=storage_dir)


def get_helper_weight_path(mesh_long, storage_dir=None):
    """補助ジョイント込みウェイト JSON パスを返す。"""
    return _make_typed_json_path(mesh_long, "helper", storage_dir=storage_dir)


def has_base_weight_backup(mesh_long, storage_dir=None):
    """指定メッシュの導入前ベースライン JSON が存在するか返す。"""
    path = get_base_weight_path(mesh_long, storage_dir=storage_dir)
    return bool(path and os.path.isfile(path))


def has_helper_weight_backup(mesh_long, storage_dir=None):
    """指定メッシュの補助ジョイント込み JSON が存在するか返す。"""
    path = get_helper_weight_path(mesh_long, storage_dir=storage_dir)
    return bool(path and os.path.isfile(path))


def _resolve_long_name(node_name):
    if not node_name:
        return ""
    if cmds.objExists(node_name):
        found = cmds.ls(node_name, long=True) or []
        return found[0] if found else str(node_name)
    return str(node_name)


def _get_skin_fn(skin_cluster):
    sel = om2.MSelectionList()
    sel.add(skin_cluster)
    return om2Anim.MFnSkinCluster(sel.getDependNode(0))


def _capture_skin_payload(mesh_long, backup_type, exclude_joints=None, helper_joints=None):
    """スキンクラスタの全頂点ウェイトを疎形式（sparse）で辞書化する。"""
    mesh_resolved = _resolve_long_name(mesh_long)
    if not mesh_resolved or not cmds.objExists(mesh_resolved):
        raise RuntimeError(u"対象メッシュが見つかりません: {0}".format(mesh_long))

    sc = get_skin_cluster_for_mesh(mesh_resolved)
    if not sc:
        raise RuntimeError(u"スキンクラスタが見つかりません: {0}".format(mesh_resolved))

    shape_dag = get_visible_mesh_dag(mesh_resolved)
    if shape_dag is None:
        raise RuntimeError(u"可視メッシュシェイプが見つかりません: {0}".format(mesh_resolved))

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = int(mesh_fn.numVertices)
    if num_verts <= 0:
        raise RuntimeError(u"頂点数が 0 のメッシュです: {0}".format(mesh_resolved))

    skin_fn = _get_skin_fn(sc)
    inf_dags = skin_fn.influenceObjects()
    inf_longs = [d.fullPathName() for d in inf_dags]
    inf_shorts = [p.split("|")[-1] for p in inf_longs]
    inf_count = len(inf_longs)

    exclude_set = set(_resolve_long_name(j) for j in (exclude_joints or []) if j)
    exclude_shorts = set(str(j).split("|")[-1] for j in (exclude_joints or []) if j)

    # 除外対象インフルエンスが含まれる場合は、その影響値を省いて正規化する
    kept_indices = []
    out_inf_longs = []
    out_inf_shorts = []
    for idx, (lp, sp) in enumerate(zip(inf_longs, inf_shorts)):
        if lp in exclude_set or sp in exclude_shorts:
            continue
        kept_indices.append(idx)
        out_inf_longs.append(lp)
        out_inf_shorts.append(sp)

    if not kept_indices:
        raise RuntimeError(u"保存対象のインフルエンスがありません: {0}".format(mesh_resolved))

    comp_fn = om2.MFnSingleIndexedComponent()
    vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
    comp_fn.addElements(list(range(num_verts)))

    raw_weights, stride = skin_fn.getWeights(shape_dag, vtx_comp)
    stride = int(stride) if stride else inf_count

    max_inf = 0
    maintain_max = False
    try:
        maintain_max = bool(cmds.getAttr(sc + ".maintainMaxInfluences"))
        if maintain_max:
            max_inf = int(cmds.getAttr(sc + ".maxInfluences"))
    except Exception:
        maintain_max = False
        max_inf = 0

    sparse_rows = []
    need_remap = len(kept_indices) != inf_count
    for v_idx in range(num_verts):
        base_off = v_idx * stride
        if need_remap:
            vec = [float(raw_weights[base_off + orig_i]) for orig_i in kept_indices]
            if sum(vec) > DUST_EPS:
                vec = clean_and_normalize_weight_vector(vec, max_influences=max_inf if maintain_max else 0)
            row = [[new_i, round(w, 8)] for new_i, w in enumerate(vec) if w > DUST_EPS]
        else:
            row = []
            for j_idx in range(inf_count):
                w = float(raw_weights[base_off + j_idx])
                if w > DUST_EPS:
                    row.append([j_idx, round(w, 8)])
        sparse_rows.append(row)

    helper_longs = [_resolve_long_name(j) for j in (helper_joints or []) if j]
    return {
        "version": 1,
        "backup_type": backup_type,
        "saved_at": dt.datetime.now().isoformat(timespec="seconds"),
        "mesh_long": mesh_resolved,
        "mesh_short": mesh_resolved.split("|")[-1],
        "skin_cluster": sc,
        "vertex_count": num_verts,
        "max_influences": max_inf,
        "maintain_max_influences": maintain_max,
        "influences_long": out_inf_longs,
        "influences_short": out_inf_shorts,
        "helper_joints": helper_longs,
        "weights_sparse": sparse_rows,
    }


def save_base_weights_if_missing(mesh_long, storage_dir=None, force_overwrite=False, exclude_joints=None):
    """補助ジョイント導入前のベースラインウェイト JSON を保存する（既存ファイルは上書きせず保護）。"""
    mesh_resolved = _resolve_long_name(mesh_long)
    out_path = get_base_weight_path(mesh_resolved, storage_dir=storage_dir)
    if os.path.isfile(out_path) and not force_overwrite:
        return {
            "saved": False,
            "existed": True,
            "path": out_path,
            "mesh_long": mesh_resolved,
        }

    payload = _capture_skin_payload(
        mesh_resolved,
        backup_type=BACKUP_TYPE_BASE,
        exclude_joints=exclude_joints,
        helper_joints=[],
    )
    write_json_file(out_path, payload, indent=2)
    return {
        "saved": True,
        "existed": False,
        "path": out_path,
        "mesh_long": mesh_resolved,
        "vertex_count": payload["vertex_count"],
        "influence_count": len(payload["influences_long"]),
    }


def save_helper_weights(mesh_long, storage_dir=None, helper_joints=None):
    """補助ジョイント込みの現在ウェイトを専用 JSON へ保存・更新する。"""
    mesh_resolved = _resolve_long_name(mesh_long)
    out_path = get_helper_weight_path(mesh_resolved, storage_dir=storage_dir)
    payload = _capture_skin_payload(
        mesh_resolved,
        backup_type=BACKUP_TYPE_HELPER,
        exclude_joints=None,
        helper_joints=helper_joints,
    )
    write_json_file(out_path, payload, indent=2)
    return {
        "saved": True,
        "path": out_path,
        "mesh_long": mesh_resolved,
        "vertex_count": payload["vertex_count"],
        "influence_count": len(payload["influences_long"]),
    }


def _match_influence_index(saved_long, saved_short, cur_long_map, cur_short_map):
    if saved_long in cur_long_map:
        return cur_long_map[saved_long]
    if saved_short in cur_short_map:
        return cur_short_map[saved_short]
    return None


def _apply_payload_weights(mesh_long, payload, ensure_missing_influences=False, remove_joints=None):
    """保存済み JSON ペイロードのウェイトを現在のスキンクラスタへ適用する。"""
    mesh_resolved = _resolve_long_name(mesh_long)
    if not mesh_resolved or not cmds.objExists(mesh_resolved):
        raise RuntimeError(u"復元対象メッシュが見つかりません: {0}".format(mesh_long))

    sc = get_skin_cluster_for_mesh(mesh_resolved)
    if not sc:
        raise RuntimeError(u"スキンクラスタが見つかりません: {0}".format(mesh_resolved))

    shape_dag = get_visible_mesh_dag(mesh_resolved)
    if shape_dag is None:
        raise RuntimeError(u"可視メッシュシェイプが見つかりません: {0}".format(mesh_resolved))

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = int(mesh_fn.numVertices)
    saved_vcount = int(payload.get("vertex_count", -1))
    if saved_vcount != num_verts:
        raise RuntimeError(
            u"頂点数が一致しないため復元を中止しました（JSON: {0} / 現在: {1}）: {2}".format(
                saved_vcount, num_verts, mesh_resolved.split("|")[-1]
            )
        )

    saved_longs = list(payload.get("influences_long") or [])
    saved_shorts = list(payload.get("influences_short") or [p.split("|")[-1] for p in saved_longs])
    sparse_rows = list(payload.get("weights_sparse") or [])

    if ensure_missing_influences:
        req_joints = []
        for lp, sp in zip(saved_longs, saved_shorts):
            if lp and cmds.objExists(lp):
                req_joints.append(_resolve_long_name(lp))
            elif sp and cmds.objExists(sp):
                req_joints.append(_resolve_long_name(sp))
        if req_joints:
            ensure_influences_on_skin(sc, req_joints, unlock_added=True)

    skin_fn = _get_skin_fn(sc)
    inf_dags = skin_fn.influenceObjects()
    cur_inf_longs = [d.fullPathName() for d in inf_dags]
    cur_inf_count = len(cur_inf_longs)
    cur_long_map = {lp: idx for idx, lp in enumerate(cur_inf_longs)}
    cur_short_map = {}
    for idx, lp in enumerate(cur_inf_longs):
        cur_short_map.setdefault(lp.split("|")[-1], idx)

    # ロック状態を一時的に控えて外す（全インフルエンスへ安全に書込）
    prev_locks = {}
    for lp in cur_inf_longs:
        liw_plug = lp + ".liw"
        if cmds.objExists(liw_plug):
            try:
                prev_locks[liw_plug] = bool(cmds.getAttr(liw_plug))
                if prev_locks[liw_plug]:
                    cmds.setAttr(liw_plug, False)
            except Exception:
                pass

    remap = []
    missing_infs = []
    for lp, sp in zip(saved_longs, saved_shorts):
        target_idx = _match_influence_index(lp, sp, cur_long_map, cur_short_map)
        remap.append(target_idx)
        if target_idx is None:
            missing_infs.append(sp or lp)

    flat_weights = om2.MDoubleArray(num_verts * cur_inf_count, 0.0)
    for v_idx in range(num_verts):
        row = sparse_rows[v_idx] if v_idx < len(sparse_rows) else []
        dst_vec = [0.0] * cur_inf_count
        for pair in row:
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            s_idx = int(pair[0])
            w_val = float(pair[1])
            if 0 <= s_idx < len(remap):
                t_idx = remap[s_idx]
                if t_idx is not None and w_val > 0.0:
                    dst_vec[t_idx] += w_val
        if sum(dst_vec) > DUST_EPS:
            dst_vec = clean_and_normalize_weight_vector(dst_vec)
        off = v_idx * cur_inf_count
        for j_idx, w_val in enumerate(dst_vec):
            if w_val > 0.0:
                flat_weights[off + j_idx] = w_val

    comp_fn = om2.MFnSingleIndexedComponent()
    vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
    comp_fn.addElements(list(range(num_verts)))
    inf_indices = om2.MIntArray(list(range(cur_inf_count)))

    try:
        set_weights_without_norm_warning(skin_fn, shape_dag, vtx_comp, inf_indices, flat_weights)
    finally:
        for liw_plug, was_locked in prev_locks.items():
            if was_locked and cmds.objExists(liw_plug):
                try:
                    cmds.setAttr(liw_plug, True)
                except Exception:
                    pass

    removed_infs = []
    if remove_joints:
        rm_set = set(_resolve_long_name(j) for j in remove_joints if j)
        for lp in cur_inf_longs:
            if lp in rm_set and cmds.objExists(lp):
                try:
                    cmds.skinCluster(sc, edit=True, removeInfluence=lp)
                    removed_infs.append(lp)
                except Exception:
                    pass

    return {
        "mesh_long": mesh_resolved,
        "skin_cluster": sc,
        "vertex_count": num_verts,
        "missing_influences": missing_infs,
        "removed_influences": removed_infs,
    }


def restore_base_weights_before_helper(
    mesh_long,
    storage_dir=None,
    remove_helper_influences=False,
    helper_joints=None,
):
    """導入前ベースライン JSON からウェイトを復元する（任意で補助ジョイントのインフルエンスも外す）。"""
    mesh_resolved = _resolve_long_name(mesh_long)
    json_path = get_base_weight_path(mesh_resolved, storage_dir=storage_dir)
    if not os.path.isfile(json_path):
        raise RuntimeError(
            u"導入前ベースライン JSON が見つかりません: {0}".format(mesh_resolved.split("|")[-1])
        )
    payload = read_json_file(json_path)
    if not isinstance(payload, dict) or not isinstance(payload.get("weights_sparse"), list):
        raise RuntimeError(u"導入前ベースライン JSON の形式が不正です: {0}".format(json_path))

    res = _apply_payload_weights(
        mesh_resolved,
        payload,
        ensure_missing_influences=False,
        remove_joints=helper_joints if remove_helper_influences else None,
    )
    res["json_path"] = json_path
    return res


def restore_latest_helper_weights(mesh_long, storage_dir=None):
    """補助ジョイント込み JSON からウェイトを復元する（不足インフルエンスは自動追加）。"""
    mesh_resolved = _resolve_long_name(mesh_long)
    json_path = get_helper_weight_path(mesh_resolved, storage_dir=storage_dir)
    if not os.path.isfile(json_path):
        raise RuntimeError(
            u"補助ジョイント込み JSON が見つかりません: {0}".format(mesh_resolved.split("|")[-1])
        )
    payload = read_json_file(json_path)
    if not isinstance(payload, dict) or not isinstance(payload.get("weights_sparse"), list):
        raise RuntimeError(u"補助ジョイント込み JSON の形式が不正です: {0}".format(json_path))

    res = _apply_payload_weights(
        mesh_resolved,
        payload,
        ensure_missing_influences=True,
        remove_joints=None,
    )
    res["json_path"] = json_path
    return res


def list_helper_weight_backups(storage_dir=None):
    """専用ディレクトリ内の補助ボーン用 JSON 一覧を返す。"""
    target_dir = get_helper_weight_dir(storage_dir=storage_dir)
    rows = []
    if not target_dir or not os.path.isdir(target_dir):
        return rows
    for fname in sorted(os.listdir(target_dir)):
        if not fname.lower().endswith(".json"):
            continue
        full_p = os.path.join(target_dir, fname)
        data = read_json_file(full_p)
        if not isinstance(data, dict):
            continue
        rows.append({
            "path": full_p,
            "file_name": fname,
            "backup_type": data.get("backup_type", ""),
            "mesh_long": data.get("mesh_long", ""),
            "mesh_short": data.get("mesh_short", ""),
            "vertex_count": int(data.get("vertex_count", 0)),
            "saved_at": data.get("saved_at", ""),
        })
    return rows


def _archive_helper_json_to_old(json_path, storage_dir=None):
    """既存 JSON ファイルを _helper_bone_weights/_old へ日時付きで安全退避し、退避先パスを返す。"""
    if not json_path or not os.path.isfile(json_path):
        return ""
    old_dir = ensure_dir(os.path.join(get_helper_weight_dir(storage_dir=storage_dir), "_old"))
    stem, ext = os.path.splitext(os.path.basename(json_path))
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    dst_path = os.path.join(old_dir, "{0}__{1}{2}".format(stem, stamp, ext or ".json"))
    idx = 1
    while os.path.exists(dst_path):
        dst_path = os.path.join(old_dir, "{0}__{1}_{2}{3}".format(stem, stamp, idx, ext or ".json"))
        idx += 1
    shutil.move(json_path, dst_path)
    return dst_path


def sync_helper_weight_backups_after_model_edit(mesh_long, helper_joints=None, storage_dir=None):
    """モデル修正後の最新スキンクラスタに合わせて補助ボーン専用 JSON を追従更新する。

    頂点数が変わっていた場合は既存の導入前 __base.json を _old へ退避した上で、
    補助ジョイントを除外・正規化した新しい __base.json を安全に再生成する。
    """
    mesh_resolved = _resolve_long_name(mesh_long)
    if not mesh_resolved or not cmds.objExists(mesh_resolved):
        return {"skipped": True, "helper_updated": False, "base_updated": False, "archived_base": ""}

    sc = get_skin_cluster_for_mesh(mesh_resolved)
    shape_dag = get_visible_mesh_dag(mesh_resolved)
    if not sc or shape_dag is None:
        return {"skipped": True, "helper_updated": False, "base_updated": False, "archived_base": ""}

    cur_infs = cmds.skinCluster(sc, query=True, influence=True) or []
    cur_inf_longs = [_resolve_long_name(j) for j in cur_infs if j]
    cur_inf_set = set(cur_inf_longs)

    helper_set = set(_resolve_long_name(j) for j in (helper_joints or []) if j)
    if not helper_set:
        # 補助ジョイント引数未指定時はノード属性から自動判別する
        for lp in cur_inf_longs:
            if lp and cmds.objExists(lp) and cmds.attributeQuery("siwe_helperBone", node=lp, exists=True):
                try:
                    if cmds.getAttr(lp + ".siwe_helperBone"):
                        helper_set.add(lp)
                except Exception:
                    pass

    bound_helpers = sorted(cur_inf_set & helper_set)
    base_path = get_base_weight_path(mesh_resolved, storage_dir=storage_dir)
    helper_path = get_helper_weight_path(mesh_resolved, storage_dir=storage_dir)
    has_base = os.path.isfile(base_path)
    has_helper = os.path.isfile(helper_path)

    # 補助ジョイントも既存補助専用 JSON も無い無関係メッシュは対象外にする
    if not bound_helpers and not has_base and not has_helper:
        return {"skipped": True, "helper_updated": False, "base_updated": False, "archived_base": ""}

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = int(mesh_fn.numVertices)
    helper_updated = False
    base_updated = False
    archived_base = ""

    if bound_helpers or has_helper:
        save_helper_weights(mesh_resolved, storage_dir=storage_dir, helper_joints=bound_helpers)
        helper_updated = True

    if has_base:
        old_base = read_json_file(base_path)
        old_vcount = int(old_base.get("vertex_count", -1)) if isinstance(old_base, dict) else -1
        if old_vcount != num_verts:
            archived_base = _archive_helper_json_to_old(base_path, storage_dir=storage_dir)
            save_base_weights_if_missing(
                mesh_resolved,
                storage_dir=storage_dir,
                force_overwrite=True,
                exclude_joints=bound_helpers,
            )
            base_updated = True
    elif bound_helpers:
        save_base_weights_if_missing(
            mesh_resolved,
            storage_dir=storage_dir,
            force_overwrite=False,
            exclude_joints=bound_helpers,
        )
        base_updated = True

    return {
        "skipped": False,
        "helper_updated": helper_updated,
        "base_updated": base_updated,
        "archived_base": archived_base,
        "vertex_count": num_verts,
        "bound_helper_count": len(bound_helpers),
    }

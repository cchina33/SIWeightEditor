# -*- coding: utf-8 -*-
"""モデル＆ボーン修正のウェイト退避・フリーズ解除・復元・サーフェス補間処理。"""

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

from .storage import WEIGHT_EPSILON, _active_storage_dir, _get_skin_cluster, _make_legacy_safe_filename, _make_safe_filename, delete_memory_record, make_memory_record_key, set_memory_payload


def _safe_freeze_transform(node):
    """ロック・接続済みチャンネルを避けて安全にフリーズトランスフォームを実行する。"""
    def _can_freeze(prefix):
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

    can_t = _can_freeze("translate")
    can_r = _can_freeze("rotate")
    can_s = _can_freeze("scale")
    if can_t or can_r or can_s:
        try:
            cmds.makeIdentity(
                node,
                apply=True,
                translate=can_t,
                rotate=can_r,
                scale=can_s,
                normal=False,
                preserveNormals=True,
            )
        except Exception as exc:
            print("ModelEdit freeze skipped/warning:", node, exc)

def _cleanup_unused_intermediate_shapes(mesh_node):
    """不要になった中間メッシュシェイプを削除する。"""
    shapes = cmds.listRelatives(mesh_node, shapes=True, fullPath=True, type="mesh") or []
    for shape in shapes:
        try:
            if cmds.getAttr(shape + ".intermediateObject"):
                conns = cmds.listConnections(shape, source=True, destination=True) or []
                if not conns:
                    cmds.delete(shape)
        except Exception:
            pass

def _compute_barycentric_weights(pt, a, b, c):
    """点 pt の三角形 (a, b, c) 上における重心座標 (wa, wb, wc) を安全に算出する。"""
    v0x, v0y, v0z = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    v1x, v1y, v1z = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    v2x, v2y, v2z = pt[0] - a[0], pt[1] - a[1], pt[2] - a[2]

    d00 = v0x * v0x + v0y * v0y + v0z * v0z
    d01 = v0x * v1x + v0y * v1y + v0z * v1z
    d11 = v1x * v1x + v1y * v1y + v1z * v1z
    d20 = v2x * v0x + v2y * v0y + v2z * v0z
    d21 = v2x * v1x + v2y * v1y + v2z * v1z

    denom = d00 * d11 - d01 * d01
    if abs(denom) > 1e-12:
        vb = (d11 * d20 - d01 * d21) / denom
        vc = (d00 * d21 - d01 * d20) / denom
        va = 1.0 - vb - vc
        # 数値誤差によるわずかな負値をクランプして正規化する
        va = max(0.0, va)
        vb = max(0.0, vb)
        vc = max(0.0, vc)
        total = va + vb + vc
        if total > 1e-12:
            inv = 1.0 / total
            return va * inv, vb * inv, vc * inv

    # 面積がほぼ 0 の縮退三角形では 3 頂点への逆距離加重へフォールバックする
    dists = []
    for vert in (a, b, c):
        dx = pt[0] - vert[0]
        dy = pt[1] - vert[1]
        dz = pt[2] - vert[2]
        d = math.sqrt(dx * dx + dy * dy + dz * dz)
        if d < 1e-9:
            return (1.0, 0.0, 0.0) if vert is a else ((0.0, 1.0, 0.0) if vert is b else (0.0, 0.0, 1.0))
        dists.append(1.0 / d)
    inv = 1.0 / sum(dists)
    return dists[0] * inv, dists[1] * inv, dists[2] * inv

def _normalize_and_limit_weights(weight_dict, maintain_max, max_infs):
    """ウェイト辞書を最大インフルエンス数制限および合計 1.0 正規化して返す。"""
    items = [(idx, w) for idx, w in weight_dict.items() if w > WEIGHT_EPSILON]
    if not items:
        return {}
    if maintain_max and max_infs > 0 and len(items) > max_infs:
        items.sort(key=lambda pair: pair[1], reverse=True)
        items = items[:max_infs]
    total = sum(w for _, w in items)
    if total <= WEIGHT_EPSILON:
        return {}
    inv = 1.0 / total
    return {idx: w * inv for idx, w in items}

def _format_frame_value(frame_val):
    """フレーム数値を整数なら小数なし、端数があれば小数表記で返す。"""
    fval = float(frame_val)
    if abs(fval - round(fval)) < 1e-6:
        return str(int(round(fval)))
    return "{0:.2f}".format(fval)

def capture_mesh_skin_payload(mesh_long, saved_frame=None, edit_frame=None):
    """対象メッシュの全頂点ウェイト・形状・スキン設定・ボーン情報・フレーム情報を辞書として取得する。"""
    skin_cluster = _get_skin_cluster(mesh_long)
    if not skin_cluster:
        raise RuntimeError("No skinCluster found on: {0}".format(mesh_long))

    shape_dag = _get_visible_mesh_dag(mesh_long)
    if shape_dag is None:
        raise RuntimeError("No visible mesh shape found on: {0}".format(mesh_long))

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = mesh_fn.numVertices
    if num_verts <= 0:
        raise RuntimeError("Mesh has no vertices: {0}".format(mesh_long))

    points = mesh_fn.getPoints(om2.MSpace.kWorld)
    points_list = [[float(p.x), float(p.y), float(p.z)] for p in points]
    poly_counts, poly_connects = mesh_fn.getVertices()

    skin_sel = om2.MGlobal.getSelectionListByName(skin_cluster)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    inf_dags = skin_fn.influenceObjects()
    inf_count = len(inf_dags)
    if inf_count == 0:
        raise RuntimeError("SkinCluster has no influences: {0}".format(skin_cluster))

    influences = [inf_dags[i].fullPathName() for i in range(inf_count)]
    joint_snapshot = rig_cleanup_helper.snapshot_joints_transform(influences)

    comp_fn = om2.MFnSingleIndexedComponent()
    vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
    comp_fn.setCompleteData(num_verts)
    flat_weights, _ = skin_fn.getWeights(shape_dag, vtx_comp)

    # スパース形式で保持してサイズと処理時間を抑える
    sparse_weights = []
    for vid in range(num_verts):
        base = vid * inf_count
        entries = []
        for inf_idx in range(inf_count):
            w = float(flat_weights[base + inf_idx])
            if w > WEIGHT_EPSILON:
                entries.append([inf_idx, w])
        sparse_weights.append(entries)

    skin_params = {
        "skinningMethod": int(cmds.getAttr(skin_cluster + ".skinningMethod")),
        "dropoffRate": float(cmds.getAttr(skin_cluster + ".dropoffRate")),
        "maintainMaxInfluences": bool(cmds.getAttr(skin_cluster + ".maintainMaxInfluences")),
        "maxInfluences": int(cmds.getAttr(skin_cluster + ".maxInfluences")),
        "bindMethod": int(cmds.getAttr(skin_cluster + ".bindMethod")),
        "normalizeWeights": int(cmds.getAttr(skin_cluster + ".normalizeWeights")),
    }

    return {
        "version": 2,
        "mesh_short": mesh_long.split("|")[-1],
        "mesh_long": mesh_long,
        "saved_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "editing",
        "saved_frame": float(saved_frame) if saved_frame is not None else None,
        "edit_frame": float(edit_frame) if edit_frame is not None else None,
        "vertex_count": num_verts,
        "influences": influences,
        "joint_snapshot": joint_snapshot,
        "skin_params": skin_params,
        "points": points_list,
        "poly_counts": [int(c) for c in poly_counts],
        "poly_connects": [int(i) for i in poly_connects],
        "weights": sparse_weights,
    }

def export_mesh_skin_memory(mesh_long, saved_frame=None, edit_frame=None):
    """対象メッシュのウェイト情報をディスクへ書き込まずメモリ (RAM) へ保持して (キー, ペイロード) を返す。"""
    payload = capture_mesh_skin_payload(mesh_long, saved_frame=saved_frame, edit_frame=edit_frame)
    payload["storage"] = "memory"
    mem_key = make_memory_record_key(mesh_long)
    set_memory_payload(mem_key, payload)
    return mem_key, payload

def export_mesh_skin_json(mesh_long, saved_frame=None, edit_frame=None):
    """対象メッシュの全頂点ウェイト・形状・スキン設定・ボーン情報・フレーム情報を JSON ファイルへ保存する。"""
    payload = capture_mesh_skin_payload(mesh_long, saved_frame=saved_frame, edit_frame=edit_frame)
    payload["storage"] = "disk"

    storage_dir = _active_storage_dir()
    save_path = os.path.join(storage_dir, _make_safe_filename(mesh_long))
    with open(save_path, "w") as fp:
        json.dump(payload, fp)

    # 同一フルパスの古いメモリ保持レコードが残っていれば重複復元防止のため整理する
    delete_memory_record(make_memory_record_key(mesh_long))

    # 同一フルパスを指す旧形式 JSON（ハッシュなし）が残っていれば重複復元防止のため整理する
    legacy_path = os.path.join(storage_dir, _make_legacy_safe_filename(mesh_long))
    if os.path.normcase(legacy_path) != os.path.normcase(save_path) and os.path.exists(legacy_path):
        try:
            with open(legacy_path, "r") as lfp:
                legacy_data = json.load(lfp)
            if legacy_data.get("mesh_long") == mesh_long:
                os.remove(legacy_path)
        except Exception:
            pass
    return save_path, payload

def _resolve_existing_influences(saved_influences):
    """JSON 内のボーン名リストを現在シーンの存在するフルパス一覧へ重複なく解決する。"""
    resolved = []
    seen = set()
    missing = []
    for saved_inf in saved_influences:
        cand = None
        if cmds.objExists(saved_inf):
            found = cmds.ls(saved_inf, type="joint", long=True) or cmds.ls(saved_inf, long=True) or [saved_inf]
            cand = found[0]
        else:
            short_name = saved_inf.split("|")[-1]
            found = cmds.ls(short_name, type="joint", long=True) or []
            if found:
                cand = found[0]
        if cand:
            if cand not in seen:
                seen.add(cand)
                resolved.append(cand)
        else:
            missing.append(saved_inf)
    return resolved, missing

def _resolve_target_mesh_for_record(rec):
    """JSON 記録から現在シーンの復元先ポリゴンメッシュ（フルパス）を正確に解決する。"""
    mesh_long = rec.get("mesh_long") or ""
    mesh_short = rec.get("mesh_short") or mesh_long.split("|")[-1]

    # フルパスが一致し、かつ可視ポリゴンシェイプを持つトランスフォームを最優先する
    if mesh_long and cmds.objExists(mesh_long):
        if _get_visible_mesh_dag(mesh_long) is not None:
            return mesh_long

    if not mesh_short:
        return None

    # 短縮名フォールバックではグループやジョイントを除外し、ポリゴンメッシュのみを候補にする
    raw_candidates = cmds.ls(mesh_short, type="transform", long=True) or []
    mesh_candidates = []
    seen = set()
    for cand in raw_candidates:
        if cand in seen:
            continue
        shape_dag = _get_visible_mesh_dag(cand)
        if shape_dag is None:
            continue
        seen.add(cand)
        is_vis = rig_cleanup_helper._is_dag_visible(cand, shape_dag=shape_dag)
        # 元のフルパスとの親階層一致数をスコア化して最も近いメッシュを選ぶ
        orig_parts = [p for p in mesh_long.split("|") if p]
        cand_parts = [p for p in cand.split("|") if p]
        common_suffix = 0
        for op, cp in zip(reversed(orig_parts), reversed(cand_parts)):
            if op == cp:
                common_suffix += 1
            else:
                break
        mesh_candidates.append((1 if is_vis else 0, common_suffix, cand))

    if not mesh_candidates:
        return None

    mesh_candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return mesh_candidates[0][2]

def _has_reparentable_children(mesh_long):
    """メッシュ直下に TemporaryReparent 退避が必要な子トランスフォーム／ジョイントが存在するか返す。"""
    children = cmds.listRelatives(mesh_long, children=True, fullPath=True) or []
    reparent_types = set(getattr(common.TemporaryReparent, "node_list", ("transform", "joint")))
    for child in children:
        try:
            if cmds.nodeType(child) in reparent_types:
                return True
        except Exception:
            pass
    return False

def _detach_and_freeze_for_modeling(mesh_long):
    """バインド解除・ヒストリ削除・安全フリーズを実行して修正可能状態にする。"""
    need_reparent = _has_reparentable_children(mesh_long)
    dummy = common.TemporaryReparent().main(mode="create") if need_reparent else None
    try:
        if need_reparent and dummy is not None:
            common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="cut")

        skin_cluster = _get_skin_cluster(mesh_long)
        if skin_cluster and cmds.objExists(skin_cluster):
            try:
                cmds.skinCluster(skin_cluster, e=True, unbind=True)
            except Exception:
                pass

        try:
            cmds.delete(mesh_long, constructionHistory=True)
        except Exception:
            pass

        _cleanup_unused_intermediate_shapes(mesh_long)
        _safe_freeze_transform(mesh_long)
    finally:
        if need_reparent and dummy is not None:
            try:
                common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="parent")
            except Exception:
                pass
            try:
                common.TemporaryReparent().main(dummyParent=dummy, mode="delete")
            except Exception:
                pass

def _compute_restored_weights_by_surface(
    new_points,
    payload,
    old_to_new_inf_map,
    maintain_max,
    max_infs,
    progress_callback=None,
):
    """元メッシュ形状の三角形サーフェスから重心座標補間で全頂点ウェイトを算出する。"""
    orig_points = payload["points"]
    orig_weights = payload["weights"]
    poly_counts = payload["poly_counts"]
    poly_connects = payload["poly_connects"]

    # JSON 内の元ポリゴン形状を一時メッシュとして構築し、MMeshIntersector で高速補間する
    prev_undo = cmds.undoInfo(query=True, stateWithoutFlush=True)
    cmds.undoInfo(stateWithoutFlush=False)
    temp_xform = None
    try:
        temp_xform = cmds.createNode("transform", name="siweModelEditTempRef", skipSelect=True)
        sel = om2.MSelectionList()
        sel.add(temp_xform)
        parent_obj = sel.getDependNode(0)

        om_pts = om2.MPointArray([om2.MPoint(p[0], p[1], p[2]) for p in orig_points])
        temp_mesh_fn = om2.MFnMesh()
        temp_mesh_obj = temp_mesh_fn.create(om_pts, poly_counts, poly_connects, parent=parent_obj)

        intersector = om2.MMeshIntersector()
        intersector.create(temp_mesh_obj)

        restored_per_vtx = []
        changed_vids = []
        total_pts = len(new_points)
        report_step = max(1, min(250, total_pts // 20)) if total_pts > 0 else 1

        for vid, pt in enumerate(new_points):
            om_pt = om2.MPoint(pt.x, pt.y, pt.z)
            pom = intersector.getClosestPoint(om_pt)
            tri_vids = temp_mesh_fn.getPolygonTriangleVertices(pom.face, pom.triangle)
            v0, v1, v2 = int(tri_vids[0]), int(tri_vids[1]), int(tri_vids[2])

            closest = pom.point
            closest_xyz = (float(closest.x), float(closest.y), float(closest.z))
            wa, wb, wc = _compute_barycentric_weights(
                closest_xyz, orig_points[v0], orig_points[v1], orig_points[v2]
            )

            # 元頂点とほぼ一致していない新規・移動頂点を記録する
            dx = pt.x - closest_xyz[0]
            dy = pt.y - closest_xyz[1]
            dz = pt.z - closest_xyz[2]
            dist_sq = dx * dx + dy * dy + dz * dz
            is_exact_orig = (dist_sq < 1e-8) and (max(wa, wb, wc) > 0.9999)
            if not is_exact_orig:
                changed_vids.append(vid)

            merged = {}
            for src_vid, coeff in ((v0, wa), (v1, wb), (v2, wc)):
                if coeff <= WEIGHT_EPSILON or src_vid >= len(orig_weights):
                    continue
                for old_inf_idx, orig_w in orig_weights[src_vid]:
                    new_inf_idx = old_to_new_inf_map.get(old_inf_idx)
                    if new_inf_idx is not None:
                        merged[new_inf_idx] = merged.get(new_inf_idx, 0.0) + orig_w * coeff

            restored_per_vtx.append(_normalize_and_limit_weights(merged, maintain_max, max_infs))

            if progress_callback is not None and (
                ((vid + 1) % report_step == 0) or ((vid + 1) == total_pts)
            ):
                try:
                    progress_callback(float(vid + 1) / float(max(1, total_pts)))
                except Exception:
                    pass

        return restored_per_vtx, changed_vids
    finally:
        if temp_xform and cmds.objExists(temp_xform):
            try:
                cmds.delete(temp_xform)
            except Exception:
                pass
        cmds.undoInfo(stateWithoutFlush=prev_undo)

def _should_use_index_mode_for_auto(new_points, payload):
    """Auto 復元時にインデックス方式を維持して安全か判定し、(採用可否, 理由) を返す。

    ミラーや分離・再結合により頂点数が元と同じまま頂点番号順だけ入れ替わった場合、
    そのままインデックス復元すると左右や別部位のウェイトが誤割り当てされるため、
    座標対応ズレを検知してサーフェス重心補間へ自動フォールバックする。
    """
    orig_points = payload.get("points") or []
    n = len(new_points)
    if n == 0 or len(orig_points) != n:
        return False, "vertex_count_changed"

    # 元メッシュのバウンディングボックスと対角長を算出する
    min_x = max_x = float(orig_points[0][0])
    min_y = max_y = float(orig_points[0][1])
    min_z = max_z = float(orig_points[0][2])
    for op in orig_points:
        ox, oy, oz = float(op[0]), float(op[1]), float(op[2])
        if ox < min_x:
            min_x = ox
        elif ox > max_x:
            max_x = ox
        if oy < min_y:
            min_y = oy
        elif oy > max_y:
            max_y = oy
        if oz < min_z:
            min_z = oz
        elif oz > max_z:
            max_z = oz

    x_span = max_x - min_x
    y_span = max_y - min_y
    z_span = max_z - min_z
    diag = math.sqrt(x_span * x_span + y_span * y_span + z_span * z_span)

    # 左右ミラー等で X 符号が反転している頂点が一定以上あれば即サーフェス補間へ切り替える
    x_tol = max(0.5, x_span * 0.02)
    x_flipped = 0
    move_thresh = max(1.0, diag * 0.08)
    large_moved = []

    for vid in range(n):
        op = orig_points[vid]
        np = new_points[vid]
        ox, oy, oz = float(op[0]), float(op[1]), float(op[2])
        nx, ny, nz = float(np.x), float(np.y), float(np.z)
        if abs(ox) > x_tol and abs(nx) > x_tol and (ox * nx < 0.0):
            x_flipped += 1
        dx = nx - ox
        dy = ny - oy
        dz = nz - oz
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        if dist > move_thresh:
            large_moved.append((vid, dist, nx, ny, nz))

    if x_flipped >= max(3, int(n * 0.02)):
        return False, "mirror_or_x_flip"

    # 同側内での頂点番号シャッフル（分離再結合や片側ミラー等）を検知する
    if len(large_moved) >= max(6, int(n * 0.15)):
        sample_count = min(64, len(large_moved))
        step = max(1, len(large_moved) // sample_count)
        samples = large_moved[::step][:sample_count]

        # 大きく移動した頂点が元メッシュ上の別頂点とほぼ重なっていれば番号入れ替えと判定する
        reordered_hits = 0
        for _vid, dist_idx, nx, ny, nz in samples:
            min_d_sq = None
            for op in orig_points:
                ddx = nx - float(op[0])
                ddy = ny - float(op[1])
                ddz = nz - float(op[2])
                d_sq = ddx * ddx + ddy * ddy + ddz * ddz
                if min_d_sq is None or d_sq < min_d_sq:
                    min_d_sq = d_sq
                    if min_d_sq < 1e-6:
                        break
            if min_d_sq is not None and math.sqrt(min_d_sq) < dist_idx * 0.35:
                reordered_hits += 1

        if reordered_hits >= max(3, int(len(samples) * 0.5)):
            return False, "vertex_order_changed"

    return True, "index_matched"

def finish_modeling_and_restore(
    mesh_long,
    payload,
    restore_mode="auto",
    smooth_iters=0,
    clean_orphaned_bind_pose=True,
    auto_add_missing_helpers=False,
    progress_callback=None,
):
    """修正後メッシュをフリーズ・ヒストリ削除・再バインドし、JSON からウェイトを復元する。"""
    def _notify(sub_ratio, stage_key):
        if progress_callback is not None:
            try:
                progress_callback(float(sub_ratio), stage_key)
            except Exception:
                pass

    if not cmds.objExists(mesh_long):
        raise RuntimeError("Target mesh does not exist: {0}".format(mesh_long))

    # 既存スキンクラスタが残っていれば先に解除してから綺麗にフリーズ・ヒストリ削除する
    _notify(0.05, "detach_freeze")
    _detach_and_freeze_for_modeling(mesh_long)

    shape_dag = _get_visible_mesh_dag(mesh_long)
    if shape_dag is None:
        raise RuntimeError("No visible mesh shape found: {0}".format(mesh_long))

    mesh_fn = om2.MFnMesh(shape_dag)
    new_vtx_count = mesh_fn.numVertices
    if new_vtx_count <= 0:
        raise RuntimeError("Mesh has zero vertices: {0}".format(mesh_long))

    saved_infs = payload.get("influences") or []
    resolved_infs, missing_infs = _resolve_existing_influences(saved_infs)
    if not resolved_infs:
        raise RuntimeError("None of the recorded influences exist in the scene.")

    # 既存インフルエンスに含まれる補助ジョイントは維持し、未登録メッシュへの自動混入は明示指定時のみ行う
    if auto_add_missing_helpers:
        try:
            from ..helper_bone import elbow_rig as _helper_elbow_rig
            extra_helpers = _helper_elbow_rig.find_helper_joints_for_skeleton(resolved_infs)
            existing_long_set = set((cmds.ls(x, long=True) or [x])[0] for x in resolved_infs if cmds.objExists(x))
            for hj in extra_helpers:
                if hj not in existing_long_set:
                    resolved_infs.append(hj)
                    existing_long_set.add(hj)
        except Exception:
            pass

    # ボーン位置変更後に古い孤立 bindPose が残っていると不整合になるため整理する
    cleaned_poses = 0
    if clean_orphaned_bind_pose:
        cleaned_poses = len(rig_cleanup_helper.cleanup_orphaned_bind_poses(resolved_infs))

    moved_joints = rig_cleanup_helper.count_moved_joints(payload.get("joint_snapshot"))

    skin_params = payload.get("skin_params") or {}
    maintain_max = bool(skin_params.get("maintainMaxInfluences", False))
    max_infs = max(1, int(skin_params.get("maxInfluences", 4)))
    dropoff_rate = max(0.1, min(10.0, float(skin_params.get("dropoffRate", 4.0))))
    skinning_method = int(skin_params.get("skinningMethod", 0))
    if skinning_method not in (0, 1, 2):
        skinning_method = 0
    bind_method = int(skin_params.get("bindMethod", 0))
    if bind_method not in (0, 1, 2, 3):
        bind_method = 0
    normalize_weights = int(skin_params.get("normalizeWeights", 1))
    if normalize_weights not in (0, 1, 2):
        normalize_weights = 1

    # 子ノードが存在する場合のみ一時退避して安全に再バインドする
    _notify(0.20, "rebind")
    need_reparent = _has_reparentable_children(mesh_long)
    dummy = common.TemporaryReparent().main(mode="create") if need_reparent else None
    try:
        if need_reparent and dummy is not None:
            common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="cut")
        try:
            skin_clusters = cmds.skinCluster(
                resolved_infs,
                mesh_long,
                toSelectedBones=True,
                bindMethod=bind_method,
                obeyMaxInfluences=maintain_max,
                maximumInfluences=max_infs,
                dropoffRate=dropoff_rate,
                skinMethod=skinning_method,
                normalizeWeights=normalize_weights,
            )
        except Exception as bind_exc:
            # 詳細フラグとの競合時は最小安全オプションで再試行し、後から主要設定を反映する
            print("ModelEdit skinCluster retry with safe flags:", mesh_long, bind_exc)
            skin_clusters = cmds.skinCluster(
                resolved_infs,
                mesh_long,
                toSelectedBones=True,
                bindMethod=0,
                normalizeWeights=1,
            )
            if skin_clusters:
                sc_retry = skin_clusters[0]
                for attr_name, attr_val in (
                    ("skinningMethod", skinning_method),
                    ("maintainMaxInfluences", maintain_max),
                    ("maxInfluences", max_infs),
                    ("dropoffRate", dropoff_rate),
                    ("normalizeWeights", normalize_weights),
                ):
                    try:
                        cmds.setAttr(sc_retry + "." + attr_name, attr_val)
                    except Exception:
                        pass
        if not skin_clusters or not cmds.objExists(skin_clusters[0]):
            raise RuntimeError("Failed to create skinCluster on: {0}".format(mesh_long))
        skin_cluster = skin_clusters[0]
    finally:
        if need_reparent and dummy is not None:
            try:
                common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="parent")
            except Exception:
                pass
            try:
                common.TemporaryReparent().main(dummyParent=dummy, mode="delete")
            except Exception:
                pass

    # 再バインド後の実インフルエンス順序と JSON 側のインフルエンス番号を対応付ける
    skin_sel = om2.MGlobal.getSelectionListByName(skin_cluster)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    new_inf_dags = skin_fn.influenceObjects()
    new_inf_count = len(new_inf_dags)
    new_inf_by_long = {}
    new_inf_by_short = {}
    for idx in range(new_inf_count):
        full_p = new_inf_dags[idx].fullPathName()
        new_inf_by_long[full_p] = idx
        new_inf_by_short[full_p.split("|")[-1]] = idx

    old_to_new_inf_map = {}
    for old_idx, saved_inf in enumerate(saved_infs):
        if saved_inf in new_inf_by_long:
            old_to_new_inf_map[old_idx] = new_inf_by_long[saved_inf]
        else:
            short_n = saved_inf.split("|")[-1]
            if short_n in new_inf_by_short:
                old_to_new_inf_map[old_idx] = new_inf_by_short[short_n]

    orig_vtx_count = int(payload.get("vertex_count", 0))
    preloaded_new_points = None
    auto_fallback_reason = None
    if restore_mode == "index" and new_vtx_count == orig_vtx_count:
        use_index_mode = True
    elif restore_mode == "auto" and new_vtx_count == orig_vtx_count:
        shape_dag = _get_visible_mesh_dag(mesh_long)
        new_mesh_fn = om2.MFnMesh(shape_dag)
        preloaded_new_points = new_mesh_fn.getPoints(om2.MSpace.kWorld)
        use_index_mode, check_reason = _should_use_index_mode_for_auto(preloaded_new_points, payload)
        if not use_index_mode:
            auto_fallback_reason = check_reason
    else:
        use_index_mode = False

    changed_vids = []
    if use_index_mode:
        used_method = "index"
        _notify(0.45, "restore_index")
        orig_weights = payload["weights"]
        restored_per_vtx = []
        for vid in range(new_vtx_count):
            merged = {}
            for old_inf_idx, w in orig_weights[vid]:
                new_idx = old_to_new_inf_map.get(old_inf_idx)
                if new_idx is not None:
                    merged[new_idx] = merged.get(new_idx, 0.0) + w
            restored_per_vtx.append(_normalize_and_limit_weights(merged, maintain_max, max_infs))
    else:
        used_method = "surface"
        _notify(0.42, "restore_surface")
        if preloaded_new_points is not None:
            new_points = preloaded_new_points
        else:
            shape_dag = _get_visible_mesh_dag(mesh_long)
            new_mesh_fn = om2.MFnMesh(shape_dag)
            new_points = new_mesh_fn.getPoints(om2.MSpace.kWorld)
        surf_cb = (lambda r: _notify(0.42 + 0.42 * r, "restore_surface")) if progress_callback is not None else None
        restored_per_vtx, changed_vids = _compute_restored_weights_by_surface(
            new_points,
            payload,
            old_to_new_inf_map,
            maintain_max,
            max_infs,
            progress_callback=surf_cb,
        )

    # OpenMaya API 2.0 で全頂点のウェイトを一括設定する
    _notify(0.86, "apply_weights")
    shape_dag = _get_visible_mesh_dag(mesh_long)
    inf_indices = om2.MIntArray(list(range(new_inf_count)))
    comp_fn = om2.MFnSingleIndexedComponent()
    vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
    comp_fn.setCompleteData(new_vtx_count)

    flat_weights = om2.MDoubleArray(new_vtx_count * new_inf_count, 0.0)
    for vid, w_dict in enumerate(restored_per_vtx):
        base = vid * new_inf_count
        if not w_dict:
            flat_weights[base] = 1.0
        else:
            for inf_idx, w_val in w_dict.items():
                flat_weights[base + inf_idx] = w_val

    rig_cleanup_helper._set_weights_without_norm_warning(
        skin_fn, shape_dag, vtx_comp, inf_indices, flat_weights
    )

    # 新規・移動頂点への任意スムース適用（トポロジ変更時のみ）
    if smooth_iters > 0 and changed_vids:
        _notify(0.94, "smooth")
        try:
            prev_sel = cmds.ls(sl=True, l=True) or []
            vtx_names = ["{0}.vtx[{1}]".format(mesh_long, vid) for vid in changed_vids]
            cmds.select(vtx_names, replace=True)
            cmds.skinCluster(skin_cluster, e=True, smoothWeights=0.0, smoothWeightsMaxIterations=int(smooth_iters))
            cmds.skinCluster(skin_cluster, e=True, forceNormalizeWeights=True)
            if maintain_max:
                cmds.setAttr(skin_cluster + ".maintainMaxInfluences", True)
            if prev_sel:
                cmds.select(prev_sel, replace=True)
            else:
                cmds.select(mesh_long, replace=True)
        except Exception as exc:
            print("ModelEdit smooth warning:", exc)

    # Viewport 2.0 の描画・ピッキングキャッシュを同期する
    try:
        omr.MRenderer.setGeometryDrawDirty(shape_dag.node())
        cmds.dgdirty(shape_dag.fullPathName())
    except Exception:
        pass

    # 再バインド後にスキンクラスタが対象メッシュへ確実に接続されているか実確認する
    verified_sc = _get_skin_cluster(mesh_long)
    if not verified_sc or not cmds.objExists(verified_sc):
        raise RuntimeError("SkinCluster verification failed after rebind: {0}".format(mesh_long))

    _notify(1.0, "done")
    return {
        "skin_cluster": verified_sc,
        "orig_vtx_count": orig_vtx_count,
        "new_vtx_count": new_vtx_count,
        "method": used_method,
        "auto_fallback_reason": auto_fallback_reason,
        "changed_count": len(changed_vids),
        "missing_infs": missing_infs,
        "moved_joints": moved_joints,
        "cleaned_poses": cleaned_poses,
    }

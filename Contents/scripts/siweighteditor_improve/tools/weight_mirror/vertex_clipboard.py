# -*- coding: utf-8 -*-
"""選択頂点ウェイトの一時保存・座標変換貼り付けクリップボード処理。"""

import datetime as dt
import math
import re
import sys
from collections import defaultdict

from maya import cmds
import maya.api.OpenMaya as om2
try:
    import maya.api.OpenMayaAnim as oma2
except Exception:
    oma2 = None

from .. import rig_cleanup_helper

from .skeleton_remap import _collect_skeleton_graph, _collect_target_skeleton_for_mesh, _extract_active_joint_chains, auto_resolve_clipboard_joint_map
from .surface_sampler import DUST_EPS, _clean_and_normalize_weight_vector, _collect_full_skeleton_joints_from_seeds, _collect_selection_components_by_mesh, _dist_sq, _dot3, _ensure_influences_on_skin, _read_mesh_geometry_and_weights

_VERTEX_CLIPBOARD_SYS_ATTR = "_siwe_vertex_weight_clipboard"
_COMP_INDEX_RE = re.compile(r"\[(\d+)\]")


def get_vertex_weight_clipboard():
    """プロセス内共有の選択頂点ウェイト一時保存データを返す（未保存時は None）。"""
    data = getattr(sys, _VERTEX_CLIPBOARD_SYS_ATTR, None)
    return data if isinstance(data, dict) else None

def set_vertex_weight_clipboard(payload):
    """選択頂点ウェイト一時保存データをプロセス内共有領域へ格納する。"""
    setattr(sys, _VERTEX_CLIPBOARD_SYS_ATTR, payload)

def clear_vertex_weight_clipboard():
    """選択頂点ウェイト一時保存データをクリアする。"""
    setattr(sys, _VERTEX_CLIPBOARD_SYS_ATTR, None)

def _collect_ordered_selected_vertices():
    """現在の選択（頂点・エッジ・フェース）からメッシュごとの順序付き頂点 ID 一覧を返す。"""
    raw_items = cmds.ls(orderedSelection=True, flatten=True, long=True) or []
    if not raw_items:
        raw_items = cmds.ls(sl=True, flatten=True, long=True) or []

    by_mesh = {}
    seen_by_mesh = defaultdict(set)

    def _resolve_mesh_xform(node_str):
        if not node_str or not cmds.objExists(node_str):
            return None
        long_list = cmds.ls(node_str, long=True) or [node_str]
        node_long = long_list[0]
        ntype = cmds.nodeType(node_long)
        if ntype == "mesh":
            parents = cmds.listRelatives(node_long, parent=True, fullPath=True) or []
            return parents[0] if parents else node_long
        if ntype == "transform":
            shapes = cmds.listRelatives(node_long, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
            if shapes:
                return node_long
        return None

    for item in raw_items:
        s_item = str(item)
        if ".vtx[" in s_item:
            node_part = s_item.split(".", 1)[0]
            m = _COMP_INDEX_RE.search(s_item)
            if not m:
                continue
            mesh_xform = _resolve_mesh_xform(node_part)
            if not mesh_xform:
                continue
            vid = int(m.group(1))
            if vid not in seen_by_mesh[mesh_xform]:
                seen_by_mesh[mesh_xform].add(vid)
                by_mesh.setdefault(mesh_xform, []).append(vid)
        elif ".e[" in s_item or ".f[" in s_item:
            try:
                conv = cmds.polyListComponentConversion(s_item, toVertex=True) or []
                flat_v = cmds.ls(conv, flatten=True, long=True) or []
            except Exception:
                flat_v = []
            for fv in flat_v:
                s_fv = str(fv)
                if ".vtx[" not in s_fv:
                    continue
                node_part = s_fv.split(".", 1)[0]
                m = _COMP_INDEX_RE.search(s_fv)
                if not m:
                    continue
                mesh_xform = _resolve_mesh_xform(node_part)
                if not mesh_xform:
                    continue
                vid = int(m.group(1))
                if vid not in seen_by_mesh[mesh_xform]:
                    seen_by_mesh[mesh_xform].add(vid)
                    by_mesh.setdefault(mesh_xform, []).append(vid)

    # orderedSelection で拾い切れないコンポーネント形式は OpenMaya 側へフォールバックする
    if not by_mesh:
        fallback_map = _collect_selection_components_by_mesh()
        for mesh_xform, vids in fallback_map.items():
            if vids:
                by_mesh[mesh_xform] = list(vids)

    return by_mesh

def _cross3(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )

def _norm3(v):
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if length <= 1e-12:
        return (0.0, 0.0, 0.0), 0.0
    return (v[0] / length, v[1] / length, v[2] / length), length

def _build_bone_orthonormal_frame(origin, tip, mirror_x=False):
    """ボーン位置と先端位置から正規直交基底 (e1, e2, e3) とボーン長を返す。"""
    if mirror_x:
        origin = (-origin[0], origin[1], origin[2])
        tip = (-tip[0], tip[1], tip[2])
    raw_dir = (tip[0] - origin[0], tip[1] - origin[1], tip[2] - origin[2])
    e1, bone_len = _norm3(raw_dir)
    if bone_len <= 1e-6:
        return origin, ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), 0.0

    up_ref = (0.0, 1.0, 0.0) if abs(e1[1]) < 0.92 else (0.0, 0.0, 1.0)
    e2_raw = _cross3(up_ref, e1)
    e2, _ = _norm3(e2_raw)
    e3_raw = _cross3(e1, e2)
    e3, _ = _norm3(e3_raw)
    return origin, (e1, e2, e3), bone_len

def _warp_source_positions_to_target(clipboard, joint_map, dst_vtx_positions, dst_graph):
    """コピー元頂点群を元ボーン→先ボーンの局所座標変換（ウェイト加重）で貼り付け先空間へフィットさせる。"""
    src_positions = clipboard.get("positions") or []
    src_weights = clipboard.get("weights") or []
    active_joints = clipboard.get("active_joints") or []
    joint_meta = clipboard.get("joint_meta") or {}

    if not src_positions or not dst_vtx_positions:
        return list(src_positions)

    # 同一ボーン・同一箇所なら元座標をそのまま返す
    all_same_bone = all(joint_map.get(sj, sj) == sj for sj in active_joints)
    src_centroid = clipboard.get("centroid") or (0.0, 0.0, 0.0)
    dst_centroid = (
        sum(p[0] for p in dst_vtx_positions) / float(len(dst_vtx_positions)),
        sum(p[1] for p in dst_vtx_positions) / float(len(dst_vtx_positions)),
        sum(p[2] for p in dst_vtx_positions) / float(len(dst_vtx_positions)),
    )
    if all_same_bone and math.sqrt(_dist_sq(src_centroid, dst_centroid)) < 1e-2:
        return list(src_positions)

    # 左右反対側へのコピーかどうかをボーン重心 X の符号反転から自動判定する
    src_xs = [(joint_meta.get(sj) or {}).get("pos", (0.0, 0.0, 0.0))[0] for sj in active_joints]
    dst_xs = [dst_graph["pos"].get(joint_map.get(sj, sj), (0.0, 0.0, 0.0))[0] for sj in active_joints]
    avg_sx = sum(src_xs) / float(len(src_xs)) if src_xs else 0.0
    avg_dx = sum(dst_xs) / float(len(dst_xs)) if dst_xs else 0.0
    mirror_x = (avg_sx * avg_dx) < -1.0

    # 各コピー元ボーンに対応する元→先ローカル変換データを作成する
    bone_transforms = []
    valid_frame_count = 0
    for sj in active_joints:
        dj = joint_map.get(sj, sj)
        s_meta = joint_meta.get(sj) or {}
        s_pos = s_meta.get("pos")
        s_tip = s_meta.get("tip_pos")
        d_pos = dst_graph["pos"].get(dj)
        d_tip = dst_graph["tip"].get(dj)
        if s_pos is None or d_pos is None:
            bone_transforms.append(None)
            continue
        if s_tip is None:
            s_tip = s_pos
        if d_tip is None:
            d_tip = d_pos
        so, s_basis, s_len = _build_bone_orthonormal_frame(s_pos, s_tip, mirror_x=mirror_x)
        do, d_basis, d_len = _build_bone_orthonormal_frame(d_pos, d_tip, mirror_x=False)
        if s_len > 1e-5 and d_len > 1e-5:
            axis_scale = max(0.25, min(4.0, d_len / s_len))
            valid_frame_count += 1
        else:
            axis_scale = 1.0
        bone_transforms.append((so, s_basis, do, d_basis, axis_scale))

    # 有効なボーン軸が 1 つも得られない場合のみ重心平行移動へフォールバックする
    if valid_frame_count == 0:
        dx = dst_centroid[0] - (-src_centroid[0] if mirror_x else src_centroid[0])
        dy = dst_centroid[1] - src_centroid[1]
        dz = dst_centroid[2] - src_centroid[2]
        out_pts = []
        for p in src_positions:
            px = -p[0] if mirror_x else p[0]
            out_pts.append((px + dx, p[1] + dy, p[2] + dz))
        return out_pts

    warped = []
    for pt, w_row in zip(src_positions, src_weights):
        px = -pt[0] if mirror_x else pt[0]
        py = pt[1]
        pz = pt[2]
        acc_x = 0.0
        acc_y = 0.0
        acc_z = 0.0
        w_used = 0.0
        for b_idx, w_val in enumerate(w_row):
            if w_val <= 1e-6:
                continue
            tf = bone_transforms[b_idx]
            if tf is None:
                continue
            so, (se1, se2, se3), do, (de1, de2, de3), axis_scale = tf
            rel = (px - so[0], py - so[1], pz - so[2])
            c1 = _dot3(rel, se1) * axis_scale
            c2 = _dot3(rel, se2)
            c3 = _dot3(rel, se3)
            tx = do[0] + c1 * de1[0] + c2 * de2[0] + c3 * de3[0]
            ty = do[1] + c1 * de1[1] + c2 * de2[1] + c3 * de3[1]
            tz = do[2] + c1 * de1[2] + c2 * de2[2] + c3 * de3[2]
            acc_x += tx * w_val
            acc_y += ty * w_val
            acc_z += tz * w_val
            w_used += w_val
        if w_used > 1e-6:
            warped.append((acc_x / w_used, acc_y / w_used, acc_z / w_used))
        else:
            warped.append((px, py, pz))
    return warped

def capture_selected_vertex_weights_clipboard():
    """現在選択中の頂点群（エッジ・フェース展開対応）のウェイト・座標・使用ジョイントを一時保存する。"""
    vtx_map = _collect_ordered_selected_vertices()
    if not vtx_map:
        raise RuntimeError("一時保存する頂点（またはエッジ・フェース）をビューポートで選択してください。")

    src_mesh = next(iter(vtx_map.keys()))
    vtx_ids = vtx_map[src_mesh]
    if not vtx_ids:
        raise RuntimeError("一時保存する頂点が見つかりませんでした。")

    src_sc = rig_cleanup_helper._get_skin_cluster_for_mesh_bind(src_mesh)
    if not src_sc:
        raise RuntimeError("選択メッシュにスキンクラスタがありません: {0}".format(src_mesh.split("|")[-1]))

    mdata = _read_mesh_geometry_and_weights(src_mesh, src_sc)
    inf_paths = mdata["inf_paths"]
    all_weights = mdata["all_weights"]
    vtx_positions = mdata["vtx_positions"]
    num_verts = mdata["num_verts"]

    valid_vids = [v for v in vtx_ids if 0 <= v < num_verts]
    if not valid_vids:
        raise RuntimeError("有効な頂点番号を取得できませんでした。")

    # 選択頂点群で実際にウェイトが 0 より大きいジョイントのみを抽出する
    inf_count = len(inf_paths)
    sum_w = [0.0] * inf_count
    max_w = [0.0] * inf_count
    for vid in valid_vids:
        row = all_weights[vid]
        for idx, val in enumerate(row):
            if val > DUST_EPS:
                sum_w[idx] += val
                if val > max_w[idx]:
                    max_w[idx] = val

    active_indices = [idx for idx in range(inf_count) if max_w[idx] > DUST_EPS]
    if not active_indices:
        raise RuntimeError("選択頂点に有効なウェイトが見つかりませんでした。")

    # 合計ウェイト降順で並べて見やすくする
    active_indices.sort(key=lambda idx: (sum_w[idx], max_w[idx]), reverse=True)
    active_joints = [inf_paths[idx] for idx in active_indices]

    full_skel = _collect_full_skeleton_joints_from_seeds(inf_paths)
    skel_graph = _collect_skeleton_graph(full_skel or inf_paths)

    sel_positions = [vtx_positions[vid] for vid in valid_vids]
    centroid = (
        sum(p[0] for p in sel_positions) / float(len(sel_positions)),
        sum(p[1] for p in sel_positions) / float(len(sel_positions)),
        sum(p[2] for p in sel_positions) / float(len(sel_positions)),
    )

    compact_weights = []
    for vid in valid_vids:
        row = all_weights[vid]
        c_row = [row[idx] for idx in active_indices]
        compact_weights.append(_clean_and_normalize_weight_vector(c_row))

    avg_weights = [
        sum(row[i] for row in compact_weights) / float(len(compact_weights))
        for i in range(len(active_joints))
    ]
    avg_weights = _clean_and_normalize_weight_vector(avg_weights)

    joint_meta = {}
    for pos_i, orig_idx in enumerate(active_indices):
        jp = inf_paths[orig_idx]
        w_cx = w_cy = w_cz = 0.0
        w_tot = 0.0
        for pt, c_row in zip(sel_positions, compact_weights):
            wv = c_row[pos_i]
            if wv > DUST_EPS:
                w_cx += pt[0] * wv
                w_cy += pt[1] * wv
                w_cz += pt[2] * wv
                w_tot += wv
        w_cent = (w_cx / w_tot, w_cy / w_tot, w_cz / w_tot) if w_tot > 1e-9 else centroid
        joint_meta[jp] = {
            "short_name": jp.split("|")[-1],
            "parent": skel_graph["parent"].get(jp),
            "children": list(skel_graph["children"].get(jp, ())),
            "is_leaf": len(skel_graph["children"].get(jp, ())) == 0,
            "pos": skel_graph["pos"].get(jp, centroid),
            "tip_pos": skel_graph["tip"].get(jp, skel_graph["pos"].get(jp, centroid)),
            "max_weight": float(max_w[orig_idx]),
            "avg_weight": float(avg_weights[pos_i]),
            "weight_centroid": w_cent,
        }

    chains = _extract_active_joint_chains(active_joints, joint_meta)
    payload = {
        "source_mesh": src_mesh,
        "source_short": src_mesh.split("|")[-1],
        "saved_at": dt.datetime.now().strftime("%H:%M:%S"),
        "vertex_ids": valid_vids,
        "positions": sel_positions,
        "centroid": centroid,
        "active_joints": active_joints,
        "joint_meta": joint_meta,
        "chains": chains,
        "weights": compact_weights,
        "avg_weights": avg_weights,
    }
    set_vertex_weight_clipboard(payload)
    return payload

def paste_vertex_weights_clipboard(
    remap_mode="auto",
    paste_mode="auto",
    manual_map=None,
    auto_add_influences=True,
    plane="YZ",
):
    """一時保存した選択頂点ウェイトを、ジョイント変換と位置合わせを行って選択先頂点へ貼り付ける。"""
    clipboard = get_vertex_weight_clipboard()
    if not clipboard or not clipboard.get("weights"):
        raise RuntimeError("一時保存されたウェイトがありません。先にコピー元の頂点を選択して一時保存してください。")

    dst_vtx_map = _collect_ordered_selected_vertices()
    if not dst_vtx_map:
        raise RuntimeError("貼り付け先の頂点（またはエッジ・フェース）をビューポートで選択してください。")

    orig_sel = cmds.ls(sl=True, long=True) or []
    active_joints = clipboard["active_joints"]
    src_weights = clipboard["weights"]
    avg_weights = clipboard["avg_weights"]

    result = {
        "meshes": [],
        "pasted_vertices": 0,
        "added_influences": [],
        "newly_bound_meshes": [],
        "joint_map": {},
        "remap_mode": remap_mode,
        "paste_mode": paste_mode,
    }

    try:
        for dst_mesh, dst_vids in dst_vtx_map.items():
            if not dst_vids or not cmds.objExists(dst_mesh):
                continue

            shape_dag = rig_cleanup_helper._get_visible_mesh_shape_dag_for_bind(dst_mesh)
            if shape_dag is None:
                continue
            mesh_fn = om2.MFnMesh(shape_dag)
            pts = mesh_fn.getPoints(om2.MSpace.kWorld)
            num_dst_v = len(pts)
            valid_dst_vids = [v for v in dst_vids if 0 <= v < num_dst_v]
            if not valid_dst_vids:
                continue
            dst_sel_positions = [
                (float(pts[v].x), float(pts[v].y), float(pts[v].z)) for v in valid_dst_vids
            ]

            joint_map, resolve_info = auto_resolve_clipboard_joint_map(
                clipboard=clipboard,
                dst_mesh=dst_mesh,
                dst_vtx_positions=dst_sel_positions,
                remap_mode=remap_mode,
                manual_map=manual_map,
                plane=plane,
            )
            dst_graph = resolve_info.get("dst_graph") or _collect_skeleton_graph(_collect_target_skeleton_for_mesh(dst_mesh))
            required_dst_joints = list(
                dict.fromkeys(
                    j for j in joint_map.values() if j and cmds.objExists(j) and cmds.nodeType(j) == "joint"
                )
            )
            if not required_dst_joints:
                raise RuntimeError("貼り付け先に対応する有効なジョイントが見つかりませんでした。")

            dst_sc = rig_cleanup_helper._get_skin_cluster_for_mesh_bind(dst_mesh)
            if not dst_sc:
                if not auto_add_influences:
                    raise RuntimeError("貼り付け先メッシュがバインドされていません: {0}".format(dst_mesh.split("|")[-1]))
                dst_sc = cmds.skinCluster(
                    required_dst_joints,
                    dst_mesh,
                    toSelectedBones=True,
                    normalizeWeights=1,
                )[0]
                result["newly_bound_meshes"].append(dst_mesh)
            elif auto_add_influences:
                added = _ensure_influences_on_skin(dst_sc, required_dst_joints, unlock_added=True)
                for mj in added:
                    if mj not in result["added_influences"]:
                        result["added_influences"].append(mj)

            dst_data = _read_mesh_geometry_and_weights(dst_mesh, dst_sc)
            dst_inf_paths = dst_data["inf_paths"]
            dst_inf_count = dst_data["inf_count"]
            dst_inf_index = {p: i for i, p in enumerate(dst_inf_paths)}

            src_to_dst_idx = {}
            for s_i, sj in enumerate(active_joints):
                dj = joint_map.get(sj, sj)
                d_i = dst_inf_index.get(dj)
                if d_i is None and dj:
                    short_dj = dj.split("|")[-1]
                    for dp, idx in dst_inf_index.items():
                        if dp.split("|")[-1] == short_dj:
                            d_i = idx
                            break
                if d_i is not None:
                    src_to_dst_idx[s_i] = d_i

            if not src_to_dst_idx:
                raise RuntimeError(
                    "貼り付け先のスキンクラスタに変換後ジョイントが存在しません。「不足ボーン自動追加」を ON にしてお試しください。"
                )

            use_single_avg = (paste_mode == "average") or (len(src_weights) == 1)
            warped_src_pts = None
            if (not use_single_avg) and paste_mode != "order":
                warped_src_pts = _warp_source_positions_to_target(
                    clipboard, joint_map, dst_sel_positions, dst_graph
                )

            changed_vids = []
            new_list = []
            org_list = []
            dst_all_weights = dst_data["all_weights"]
            max_inf = dst_data["max_influences"]

            for local_i, vid in enumerate(valid_dst_vids):
                org_w = dst_all_weights[vid]
                if use_single_avg:
                    picked_src_w = avg_weights
                elif paste_mode == "order":
                    src_idx = min(local_i, len(src_weights) - 1)
                    picked_src_w = src_weights[src_idx]
                else:
                    # ボーン座標合わせ済みのコピー元点群から最近傍 / 上位 3 点逆距離二乗補間を行う
                    q_pt = dst_sel_positions[local_i]
                    scored = [(_dist_sq(q_pt, sp), s_v) for s_v, sp in enumerate(warped_src_pts)]
                    scored.sort(key=lambda item: item[0])
                    if scored[0][0] <= 1e-8 or len(scored) == 1:
                        picked_src_w = src_weights[scored[0][1]]
                    else:
                        top_k = scored[: min(3, len(scored))]
                        inv_terms = [(s_v, 1.0 / (d2 + 1e-10)) for d2, s_v in top_k]
                        inv_sum = sum(coeff for _, coeff in inv_terms)
                        blended = [0.0] * len(active_joints)
                        for s_v, coeff in inv_terms:
                            norm_c = coeff / inv_sum
                            sw = src_weights[s_v]
                            for j_i, wv in enumerate(sw):
                                if wv > 0.0:
                                    blended[j_i] += wv * norm_c
                        picked_src_w = blended

                new_w = [0.0] * dst_inf_count
                for s_i, w_val in enumerate(picked_src_w):
                    if w_val > 0.0:
                        d_i = src_to_dst_idx.get(s_i)
                        if d_i is not None:
                            new_w[d_i] += w_val

                if sum(new_w) <= 1e-12:
                    continue
                new_w = _clean_and_normalize_weight_vector(new_w, max_influences=max_inf)
                if any(abs(a - b) > 1e-8 for a, b in zip(new_w, org_w)):
                    changed_vids.append(vid)
                    new_list.append(new_w)
                    org_list.append(list(org_w))

            if changed_vids:
                rig_cleanup_helper._apply_vertex_weights_undoable(
                    dst_mesh,
                    dst_data["skin_fn"],
                    changed_vids,
                    new_list,
                    org_list,
                    dst_inf_count,
                )
                result["pasted_vertices"] += len(changed_vids)
            result["meshes"].append(dst_mesh)
            result["joint_map"].update(joint_map)
    finally:
        if orig_sel:
            existing = [n for n in orig_sel if cmds.objExists(n)]
            if existing:
                try:
                    cmds.select(existing, replace=True)
                except Exception:
                    pass

    return result

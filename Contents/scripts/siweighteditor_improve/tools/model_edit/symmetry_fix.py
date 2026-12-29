# -*- coding: utf-8 -*-
"""ポリゴンメッシュのシンメトリー位置スナップ・片側反転再構築修正用ヘルパー。"""

from collections import deque
import math
import re

from maya import cmds
import maya.api.OpenMaya as om2

from ...helpers.component import collect_selected_vertices_by_mesh
from .mesh_inspect import _COMP_INDEX_RE, _get_mesh_dag_path, _short_name
from .symmetry_check import _axis_to_index, _normalize_space


def _mirror_xyz(coord, axis_idx):
    """指定軸インデックス（0=X, 1=Y, 2=Z）に対して鏡像反転した座標タプルを返す。"""
    if axis_idx == 0:
        return (-coord[0], coord[1], coord[2])
    if axis_idx == 1:
        return (coord[0], -coord[1], coord[2])
    return (coord[0], coord[1], -coord[2])

def _is_identity_matrix(mat, eps=1e-7):
    """4x4 MMatrix が単位行列に近いかを判定する。"""
    ident = (
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    )
    for idx, expected in enumerate(ident):
        if abs(float(mat[idx]) - expected) > eps:
            return False
    return True

def _apply_vertex_targets_undoable(mesh_long, dag_path, space_key, cur_coords, target_map, move_eps=1e-7):
    """目標座標辞書 {vid: (tx, ty, tz)} をワールド相対移動 cmds.move で適用し移動頂点数を返す。"""
    if not target_map:
        return 0

    world_mat = dag_path.inclusiveMatrix()
    use_obj_matrix = (space_key == "object") and (not _is_identity_matrix(world_mat))
    eps_sq = move_eps * move_eps
    moved_count = 0

    for vid in sorted(target_map.keys()):
        tx, ty, tz = target_map[vid]
        cx, cy, cz = cur_coords[vid]
        ddx = tx - cx
        ddy = ty - cy
        ddz = tz - cz
        if (ddx * ddx + ddy * ddy + ddz * ddz) <= eps_sq:
            continue

        if use_obj_matrix:
            cur_w = om2.MPoint(cx, cy, cz) * world_mat
            tgt_w = om2.MPoint(tx, ty, tz) * world_mat
            dw_x = float(tgt_w.x - cur_w.x)
            dw_y = float(tgt_w.y - cur_w.y)
            dw_z = float(tgt_w.z - cur_w.z)
        else:
            dw_x, dw_y, dw_z = float(ddx), float(ddy), float(ddz)

        if (dw_x * dw_x + dw_y * dw_y + dw_z * dw_z) <= eps_sq:
            continue

        cmds.move(
            dw_x,
            dw_y,
            dw_z,
            "{0}.vtx[{1}]".format(mesh_long, vid),
            relative=True,
            worldSpace=True,
        )
        moved_count += 1

    return moved_count

def _fix_single_mesh_symmetry_snap(
    mesh_transform,
    space="world",
    axis="X",
    tolerance=1e-3,
    direction="pos_to_neg",
    snap_seam=True,
    only_vert_indices=None,
):
    """トポロジ・頂点番号・UV を維持したまま鏡像ペアリングと中心線スナップで頂点座標を対称修正する。"""
    dag_path = _get_mesh_dag_path(mesh_transform)
    if dag_path is None:
        return None

    mesh_long = (cmds.ls(mesh_transform, long=True) or [mesh_transform])[0]
    space_key, om_space = _normalize_space(space)
    axis_idx, axis_name = _axis_to_index(axis)
    tol = max(1e-7, float(tolerance))
    tol_sq = tol * tol
    dir_key = str(direction or "pos_to_neg").strip().lower()
    if dir_key not in ("pos_to_neg", "neg_to_pos", "average", "seam_only"):
        dir_key = "pos_to_neg"
    if dir_key == "seam_only":
        snap_seam = True

    fn_mesh = om2.MFnMesh(dag_path)
    pts_array = fn_mesh.getPoints(om_space)
    num_verts = len(pts_array)
    if num_verts == 0:
        return {
            "mesh": mesh_long,
            "short_name": _short_name(mesh_long),
            "mode": "snap",
            "moved_verts": 0,
            "snapped_seam_verts": 0,
            "paired_fixes": 0,
            "unmatched_verts": 0,
            "skipped_reason": "",
        }

    coords = [(float(p.x), float(p.y), float(p.z)) for p in pts_array]
    xs = [c[0] for c in coords]
    ys = [c[1] for c in coords]
    zs = [c[2] for c in coords]
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    span_z = max(zs) - min(zs)
    diag = math.sqrt(span_x * span_x + span_y * span_y + span_z * span_z)
    axis_span = (span_x, span_y, span_z)[axis_idx]

    seam_band = max(tol * 25.0, 0.05)
    if axis_span > 0.0:
        seam_band = min(seam_band, max(tol * 2.0, axis_span * 0.1))

    # 頂点隣接リストとバレンスを取得（トポロジ伝播対応付けに使用）
    adj = [[] for _ in range(num_verts)]
    valences = [0] * num_verts
    vtx_it = om2.MItMeshVertex(dag_path)
    while not vtx_it.isDone():
        vid = int(vtx_it.index())
        nbrs = [int(n) for n in vtx_it.getConnectedVertices()]
        adj[vid] = nbrs
        valences[vid] = int(vtx_it.numConnectedEdges())
        vtx_it.next()

    # 初期近傍探索用の空間ハッシュグリッド構築
    cell_size = max(tol * 2.0, 1e-4)
    inv_cell = 1.0 / cell_size
    grid = {}
    for idx, (x, y, z) in enumerate(coords):
        key = (
            int(math.floor(x * inv_cell)),
            int(math.floor(y * inv_cell)),
            int(math.floor(z * inv_cell)),
        )
        grid.setdefault(key, []).append(idx)

    def _find_near(target_xyz, radius_cells=1):
        gx = int(math.floor(target_xyz[0] * inv_cell))
        gy = int(math.floor(target_xyz[1] * inv_cell))
        gz = int(math.floor(target_xyz[2] * inv_cell))
        tx, ty, tz = target_xyz
        found = []
        for dx in range(-radius_cells, radius_cells + 1):
            for dy in range(-radius_cells, radius_cells + 1):
                for dz in range(-radius_cells, radius_cells + 1):
                    bucket = grid.get((gx + dx, gy + dy, gz + dz))
                    if not bucket:
                        continue
                    for cand_idx in bucket:
                        cx, cy, cz = coords[cand_idx]
                        ddx = cx - tx
                        ddy = cy - ty
                        ddz = cz - tz
                        found.append((ddx * ddx + ddy * ddy + ddz * ddz, cand_idx))
        return found

    center_indices = set()
    initial_candidates = []
    for idx, c in enumerate(coords):
        mc = _mirror_xyz(c, axis_idx)
        near = _find_near(mc, radius_cells=1)
        valid_others = [(d_sq, j) for (d_sq, j) in near if j != idx and d_sq <= tol_sq]
        if abs(c[axis_idx]) <= tol:
            has_opposite = any(
                (c[axis_idx] * coords[j][axis_idx]) < 0.0 and abs(coords[j][axis_idx]) > (tol * 0.25)
                for _, j in valid_others
            )
            if not has_opposite:
                center_indices.add(idx)
                continue
        for d_sq, j in valid_others:
            if idx < j and valences[idx] == valences[j]:
                initial_candidates.append((d_sq, idx, j))

    initial_candidates.sort(key=lambda item: item[0])
    matched = set(center_indices)
    paired_map = {}
    for _d_sq, i, j in initial_candidates:
        if i in matched or j in matched:
            continue
        matched.add(i)
        matched.add(j)
        paired_map[i] = j
        paired_map[j] = i

    # トポロジ隣接 BFS で許容誤差を超えて大きくズレた左右対称頂点ペアを追跡する
    max_bfs_dist = max(tol * 150.0, diag * 0.4, 0.5)
    max_bfs_dist_sq = max_bfs_dist * max_bfs_dist
    bfs_queue = deque()
    for cid in sorted(center_indices):
        bfs_queue.append((cid, cid))
    for i, j in sorted(paired_map.items()):
        if i < j:
            bfs_queue.append((i, j))

    while bfs_queue:
        u, u_mir = bfs_queue.popleft()
        unmatched_u = [n for n in adj[u] if n not in matched]
        if not unmatched_u:
            continue
        unmatched_m = [n for n in adj[u_mir] if n not in matched]

        # 中心シード同士の隣接から中心線ズレ頂点を伝播検出する
        if u == u_mir:
            for nu in list(unmatched_u):
                if nu in matched:
                    continue
                if abs(coords[nu][axis_idx]) <= seam_band:
                    mc_nu = _mirror_xyz(coords[nu], axis_idx)
                    has_mirror_nbr = False
                    for nm in unmatched_m:
                        if nm == nu or nm in matched:
                            continue
                        if (coords[nu][axis_idx] * coords[nm][axis_idx]) < 0.0 and valences[nu] == valences[nm]:
                            ddx = coords[nm][0] - mc_nu[0]
                            ddy = coords[nm][1] - mc_nu[1]
                            ddz = coords[nm][2] - mc_nu[2]
                            if (ddx * ddx + ddy * ddy + ddz * ddz) <= (seam_band * seam_band * 4.0):
                                has_mirror_nbr = True
                                break
                    if not has_mirror_nbr:
                        matched.add(nu)
                        center_indices.add(nu)
                        bfs_queue.append((nu, nu))

            unmatched_u = [n for n in adj[u] if n not in matched]
            unmatched_m = [n for n in adj[u_mir] if n not in matched]

        if not unmatched_u or not unmatched_m:
            continue

        cand_pairs = []
        for nu in unmatched_u:
            if valences[nu] <= 0:
                continue
            mc_nu = _mirror_xyz(coords[nu], axis_idx)
            a_nu = coords[nu][axis_idx]
            for nm in unmatched_m:
                if nu == nm or valences[nu] != valences[nm]:
                    continue
                a_nm = coords[nm][axis_idx]
                # 対称面を挟んで同じ側に両方大きく偏っている組は誤対応を防ぐため除外する
                if (a_nu > seam_band and a_nm > seam_band) or (a_nu < -seam_band and a_nm < -seam_band):
                    continue
                ddx = coords[nm][0] - mc_nu[0]
                ddy = coords[nm][1] - mc_nu[1]
                ddz = coords[nm][2] - mc_nu[2]
                d_sq = ddx * ddx + ddy * ddy + ddz * ddz
                if d_sq <= max_bfs_dist_sq:
                    cand_pairs.append((d_sq, nu, nm))

        cand_pairs.sort(key=lambda item: item[0])
        for _d_sq, nu, nm in cand_pairs:
            if nu in matched or nm in matched:
                continue
            matched.add(nu)
            matched.add(nm)
            paired_map[nu] = nm
            paired_map[nm] = nu
            bfs_queue.append((nu, nm))

    # 分離パーツ（独立アイランド）等の残り未マッチ頂点を中心線または広域近傍で対応付ける
    remaining = [i for i in range(num_verts) if i not in matched]
    if remaining:
        # まず明確な反対側候補がない中心帯域内の頂点を中心頂点として救済
        rem_set = set(remaining)
        for idx in list(remaining):
            if idx not in rem_set:
                continue
            if abs(coords[idx][axis_idx]) <= seam_band:
                mc = _mirror_xyz(coords[idx], axis_idx)
                has_opp = False
                for other in rem_set:
                    if other == idx:
                        continue
                    if (coords[idx][axis_idx] * coords[other][axis_idx]) < 0.0:
                        ddx = coords[other][0] - mc[0]
                        ddy = coords[other][1] - mc[1]
                        ddz = coords[other][2] - mc[2]
                        if (ddx * ddx + ddy * ddy + ddz * ddz) <= (seam_band * seam_band * 4.0):
                            has_opp = True
                            break
                if not has_opp:
                    matched.add(idx)
                    center_indices.add(idx)
                    rem_set.remove(idx)

        # 残った左右頂点同士を広域半径で 1 対 1 最近傍マッチング（バレンス一致を優先）
        remaining = sorted(rem_set)
        if len(remaining) >= 2:
            wide_rad = max(tol * 60.0, diag * 0.2, seam_band * 2.0)
            wide_rad_sq = wide_rad * wide_rad
            wide_cands = []
            for pos_i in range(len(remaining)):
                u = remaining[pos_i]
                mc_u = _mirror_xyz(coords[u], axis_idx)
                au = coords[u][axis_idx]
                for pos_j in range(pos_i + 1, len(remaining)):
                    v = remaining[pos_j]
                    av = coords[v][axis_idx]
                    if (au > seam_band and av > seam_band) or (au < -seam_band and av < -seam_band):
                        continue
                    ddx = coords[v][0] - mc_u[0]
                    ddy = coords[v][1] - mc_u[1]
                    ddz = coords[v][2] - mc_u[2]
                    d_sq = ddx * ddx + ddy * ddy + ddz * ddz
                    if d_sq <= wide_rad_sq:
                        valence_penalty = 0 if valences[u] == valences[v] else 1
                        wide_cands.append((valence_penalty, d_sq, u, v))
            wide_cands.sort(key=lambda item: (item[0], item[1]))
            for _pen, _d_sq, u, v in wide_cands:
                if u in matched or v in matched:
                    continue
                matched.add(u)
                matched.add(v)
                paired_map[u] = v
                paired_map[v] = u

    target_filter = set(only_vert_indices) if only_vert_indices is not None else None
    target_map = {}
    snapped_seam_count = 0
    paired_fix_count = 0

    # 中心線頂点の 0.0 スナップ目標を設定
    if snap_seam:
        for cid in sorted(center_indices):
            if target_filter is not None and cid not in target_filter:
                continue
            cx, cy, cz = coords[cid]
            if abs((cx, cy, cz)[axis_idx]) > 1e-7:
                tgt = [cx, cy, cz]
                tgt[axis_idx] = 0.0
                target_map[cid] = (tgt[0], tgt[1], tgt[2])
                snapped_seam_count += 1

    # 左右ペアの鏡像スナップ目標を設定
    if dir_key != "seam_only":
        visited_pairs = set()
        for i, j in sorted(paired_map.items()):
            pair_key = (min(i, j), max(i, j))
            if pair_key in visited_pairs:
                continue
            visited_pairs.add(pair_key)

            if target_filter is not None and (i not in target_filter) and (j not in target_filter):
                continue

            if coords[i][axis_idx] >= coords[j][axis_idx]:
                v_pos, v_neg = i, j
            else:
                v_pos, v_neg = j, i

            c_pos = coords[v_pos]
            c_neg = coords[v_neg]

            if dir_key == "pos_to_neg":
                if target_filter is None or (v_neg in target_filter) or (v_pos in target_filter):
                    tgt_neg = _mirror_xyz(c_pos, axis_idx)
                    ddx = tgt_neg[0] - c_neg[0]
                    ddy = tgt_neg[1] - c_neg[1]
                    ddz = tgt_neg[2] - c_neg[2]
                    if (ddx * ddx + ddy * ddy + ddz * ddz) > 1e-14:
                        target_map[v_neg] = tgt_neg
                        paired_fix_count += 1
            elif dir_key == "neg_to_pos":
                if target_filter is None or (v_pos in target_filter) or (v_neg in target_filter):
                    tgt_pos = _mirror_xyz(c_neg, axis_idx)
                    ddx = tgt_pos[0] - c_pos[0]
                    ddy = tgt_pos[1] - c_pos[1]
                    ddz = tgt_pos[2] - c_pos[2]
                    if (ddx * ddx + ddy * ddy + ddz * ddz) > 1e-14:
                        target_map[v_pos] = tgt_pos
                        paired_fix_count += 1
            elif dir_key == "average":
                m_neg = _mirror_xyz(c_neg, axis_idx)
                avg = [
                    (c_pos[0] + m_neg[0]) * 0.5,
                    (c_pos[1] + m_neg[1]) * 0.5,
                    (c_pos[2] + m_neg[2]) * 0.5,
                ]
                if avg[axis_idx] < 0.0:
                    avg[axis_idx] = 0.0
                tgt_pos = (avg[0], avg[1], avg[2])
                tgt_neg = _mirror_xyz(tgt_pos, axis_idx)
                pair_changed = False
                if target_filter is None or v_pos in target_filter:
                    ddx = tgt_pos[0] - c_pos[0]
                    ddy = tgt_pos[1] - c_pos[1]
                    ddz = tgt_pos[2] - c_pos[2]
                    if (ddx * ddx + ddy * ddy + ddz * ddz) > 1e-14:
                        target_map[v_pos] = tgt_pos
                        pair_changed = True
                if target_filter is None or v_neg in target_filter:
                    ddx = tgt_neg[0] - c_neg[0]
                    ddy = tgt_neg[1] - c_neg[1]
                    ddz = tgt_neg[2] - c_neg[2]
                    if (ddx * ddx + ddy * ddy + ddz * ddz) > 1e-14:
                        target_map[v_neg] = tgt_neg
                        pair_changed = True
                if pair_changed:
                    paired_fix_count += 1

    moved_verts = _apply_vertex_targets_undoable(
        mesh_long, dag_path, space_key, coords, target_map
    )
    unmatched_count = num_verts - len(matched)

    return {
        "mesh": mesh_long,
        "short_name": _short_name(mesh_long),
        "mode": "snap",
        "moved_verts": moved_verts,
        "snapped_seam_verts": snapped_seam_count,
        "paired_fixes": paired_fix_count,
        "unmatched_verts": unmatched_count,
        "skipped_reason": "",
    }

def _cut_plane_rotation_for_axis(axis_idx):
    """cmds.polyCut の基準平面（初期法線 +Z）を指定対称軸の平面へ向ける回転角を返す。"""
    if axis_idx == 0:
        return (0.0, 90.0, 0.0)
    if axis_idx == 1:
        return (-90.0, 0.0, 0.0)
    return (0.0, 0.0, 0.0)

def _fix_single_mesh_symmetry_rebuild(
    mesh_transform,
    space="world",
    axis="X",
    tolerance=1e-3,
    direction="pos_to_neg",
):
    """基準側半分を残して反対側を鏡像複製・法線反転・中心マージで再構築し、トポロジ崩壊も修正する。"""
    dag_path = _get_mesh_dag_path(mesh_transform)
    if dag_path is None:
        return None

    mesh_long = (cmds.ls(mesh_transform, long=True) or [mesh_transform])[0]
    space_key, om_space = _normalize_space(space)
    axis_idx, axis_name = _axis_to_index(axis)
    tol = max(1e-5, float(tolerance))
    keep_positive = (str(direction or "pos_to_neg").strip().lower() != "neg_to_pos")

    fn_mesh = om2.MFnMesh(dag_path)
    if fn_mesh.numPolygons == 0 or fn_mesh.numVertices == 0:
        return {
            "mesh": mesh_long,
            "short_name": _short_name(mesh_long),
            "mode": "rebuild",
            "moved_verts": 0,
            "snapped_seam_verts": 0,
            "paired_fixes": 0,
            "unmatched_verts": 0,
            "skipped_reason": "empty_mesh",
        }

    # 中心面を跨いでいるフェースがある場合のみ polyCut で対称面に沿って分割する
    pts_init = fn_mesh.getPoints(om_space)
    coords_init = [(float(p.x), float(p.y), float(p.z)) for p in pts_init]
    cut_eps = max(1e-5, tol * 0.25)
    has_crossing_face = False
    poly_it = om2.MItMeshPolygon(dag_path)
    while not poly_it.isDone():
        vids = poly_it.getVertices()
        has_pos = any(coords_init[int(v)][axis_idx] > cut_eps for v in vids)
        has_neg = any(coords_init[int(v)][axis_idx] < -cut_eps for v in vids)
        if has_pos and has_neg:
            has_crossing_face = True
            break
        poly_it.next()

    if has_crossing_face:
        cut_ro = _cut_plane_rotation_for_axis(axis_idx)
        cmds.polyCut(
            mesh_long,
            worldSpace=(space_key == "world"),
            cutPlaneCenter=(0.0, 0.0, 0.0),
            cutPlaneRotate=cut_ro,
            deleteFaces=False,
            constructionHistory=False,
        )
        dag_path = _get_mesh_dag_path(mesh_long)
        fn_mesh = om2.MFnMesh(dag_path)

    # 基準側と反対側のフェースを判定し、基準側が空にならないことを確認してから反対側を削除する
    pts_after_cut = fn_mesh.getPoints(om_space)
    coords_cut = [(float(p.x), float(p.y), float(p.z)) for p in pts_after_cut]
    delete_face_indices = []
    keep_face_count = 0
    face_center_eps = max(1e-6, tol * 0.1)

    poly_it = om2.MItMeshPolygon(dag_path)
    while not poly_it.isDone():
        f_idx = int(poly_it.index())
        vids = poly_it.getVertices()
        if len(vids) > 0:
            avg_a = sum(coords_cut[int(v)][axis_idx] for v in vids) / float(len(vids))
        else:
            avg_a = 0.0
        if keep_positive:
            if avg_a < -face_center_eps:
                delete_face_indices.append(f_idx)
            else:
                keep_face_count += 1
        else:
            if avg_a > face_center_eps:
                delete_face_indices.append(f_idx)
            else:
                keep_face_count += 1
        poly_it.next()

    if keep_face_count <= 0:
        return {
            "mesh": mesh_long,
            "short_name": _short_name(mesh_long),
            "mode": "rebuild",
            "moved_verts": 0,
            "snapped_seam_verts": 0,
            "paired_fixes": 0,
            "unmatched_verts": 0,
            "skipped_reason": "no_source_side_faces",
        }

    if delete_face_indices:
        del_comps = ["{0}.f[{1}]".format(mesh_long, i) for i in delete_face_indices]
        cmds.delete(del_comps)

    # 残った基準側メッシュの中心面付近の頂点を厳密に 0.0 へスナップして境界の隙間をなくす
    dag_path = _get_mesh_dag_path(mesh_long)
    fn_mesh = om2.MFnMesh(dag_path)
    pts_half = fn_mesh.getPoints(om_space)
    coords_half = [(float(p.x), float(p.y), float(p.z)) for p in pts_half]
    seam_snap_tol = max(tol * 2.0, 1e-4)

    # 境界エッジ上の頂点を優先して中心スナップ対象にする
    boundary_verts = set()
    edge_it = om2.MItMeshEdge(dag_path)
    while not edge_it.isDone():
        if edge_it.onBoundary():
            boundary_verts.add(int(edge_it.vertexId(0)))
            boundary_verts.add(int(edge_it.vertexId(1)))
        edge_it.next()

    seam_targets = {}
    for vid, c in enumerate(coords_half):
        lim = seam_snap_tol if (vid in boundary_verts) else tol
        if abs(c[axis_idx]) <= lim:
            tgt = [c[0], c[1], c[2]]
            tgt[axis_idx] = 0.0
            seam_targets[vid] = (tgt[0], tgt[1], tgt[2])

    snapped_seam = _apply_vertex_targets_undoable(
        mesh_long, dag_path, space_key, coords_half, seam_targets
    )

    # 同一メッシュ内で基準側フェースを複製し、反対側へ鏡像反転・法線反転・中心頂点マージを行う
    dag_path = _get_mesh_dag_path(mesh_long)
    fn_mesh = om2.MFnMesh(dag_path)
    half_face_count = int(fn_mesh.numPolygons)
    half_vtx_count = int(fn_mesh.numVertices)
    if half_face_count <= 0 or half_vtx_count <= 0:
        return {
            "mesh": mesh_long,
            "short_name": _short_name(mesh_long),
            "mode": "rebuild",
            "moved_verts": 0,
            "snapped_seam_verts": snapped_seam,
            "paired_fixes": 0,
            "unmatched_verts": 0,
            "skipped_reason": "empty_after_cut",
        }

    cmds.polyChipOff(
        "{0}.f[0:{1}]".format(mesh_long, half_face_count - 1),
        duplicate=True,
        keepFacesTogether=True,
        offset=0.0,
        localTranslateZ=0.0,
        constructionHistory=False,
    )

    dag_path = _get_mesh_dag_path(mesh_long)
    fn_mesh = om2.MFnMesh(dag_path)
    new_vtx_count = int(fn_mesh.numVertices)
    new_face_count = int(fn_mesh.numPolygons)

    if new_vtx_count > half_vtx_count:
        world_mat = dag_path.inclusiveMatrix()
        can_fast_world_scale = (space_key == "world") or _is_identity_matrix(world_mat)
        if can_fast_world_scale:
            scale_vec = [-1.0, 1.0, 1.0] if axis_idx == 0 else ([1.0, -1.0, 1.0] if axis_idx == 1 else [1.0, 1.0, -1.0])
            cmds.scale(
                scale_vec[0],
                scale_vec[1],
                scale_vec[2],
                "{0}.vtx[{1}:{2}]".format(mesh_long, half_vtx_count, new_vtx_count - 1),
                pivot=(0.0, 0.0, 0.0),
                worldSpace=True,
                relative=True,
            )
        else:
            pts_dup = fn_mesh.getPoints(om_space)
            coords_dup = [(float(p.x), float(p.y), float(p.z)) for p in pts_dup]
            mirror_targets = {
                vid: _mirror_xyz(coords_dup[vid], axis_idx)
                for vid in range(half_vtx_count, new_vtx_count)
            }
            _apply_vertex_targets_undoable(
                mesh_long, dag_path, space_key, coords_dup, mirror_targets, move_eps=1e-9
            )

    if new_face_count > half_face_count:
        cmds.polyNormal(
            "{0}.f[{1}:{2}]".format(mesh_long, half_face_count, new_face_count - 1),
            normalMode=0,
            userNormalMode=0,
            constructionHistory=False,
        )

    # 中心面付近の頂点のみを対象にマージして誤マージを防ぎつつ境界を結合する
    dag_path = _get_mesh_dag_path(mesh_long)
    fn_mesh = om2.MFnMesh(dag_path)
    pts_merged_cand = fn_mesh.getPoints(om_space)
    merge_dist = max(tol, 1e-4)
    center_merge_verts = [
        "{0}.vtx[{1}]".format(mesh_long, vid)
        for vid, pt in enumerate(pts_merged_cand)
        if abs((float(pt.x), float(pt.y), float(pt.z))[axis_idx]) <= (merge_dist * 1.5)
    ]
    if len(center_merge_verts) >= 2:
        cmds.polyMergeVertex(
            center_merge_verts,
            distance=merge_dist,
            alwaysMergeTwoVertices=False,
            constructionHistory=False,
        )

    try:
        cmds.bakePartialHistory(mesh_long, prePostDeformers=True)
    except Exception:
        pass

    return {
        "mesh": mesh_long,
        "short_name": _short_name(mesh_long),
        "mode": "rebuild",
        "moved_verts": max(0, new_vtx_count - half_vtx_count),
        "snapped_seam_verts": snapped_seam,
        "paired_fixes": half_face_count,
        "unmatched_verts": 0,
        "skipped_reason": "",
    }

def fix_mesh_symmetry(
    meshes,
    space="world",
    axis="X",
    tolerance=1e-3,
    mode="snap",
    direction="pos_to_neg",
    snap_seam=True,
    selected_verts_map=None,
):
    """選択メッシュ群に対してシンメトリー修正（位置スナップまたは片側反転再構築）を一括実行する。"""
    space_key, _ = _normalize_space(space)
    _, axis_name = _axis_to_index(axis)
    tol = max(1e-7, float(tolerance))
    mode_key = str(mode or "snap").strip().lower()
    if mode_key not in ("snap", "rebuild"):
        mode_key = "snap"

    per_mesh = []
    total_moved = 0
    total_seam = 0
    total_pairs = 0
    skipped = []

    for mesh in meshes or []:
        if not cmds.objExists(mesh):
            continue
        mesh_long = (cmds.ls(mesh, long=True) or [mesh])[0]
        if mode_key == "rebuild":
            res = _fix_single_mesh_symmetry_rebuild(
                mesh_long,
                space=space_key,
                axis=axis_name,
                tolerance=tol,
                direction=direction,
            )
        else:
            only_vids = None
            if selected_verts_map and mesh_long in selected_verts_map:
                only_vids = selected_verts_map[mesh_long]
            res = _fix_single_mesh_symmetry_snap(
                mesh_long,
                space=space_key,
                axis=axis_name,
                tolerance=tol,
                direction=direction,
                snap_seam=bool(snap_seam),
                only_vert_indices=only_vids,
            )
        if res is None:
            continue
        per_mesh.append(res)
        if res.get("skipped_reason"):
            skipped.append((res["short_name"], res["skipped_reason"]))
        else:
            total_moved += int(res.get("moved_verts", 0))
            total_seam += int(res.get("snapped_seam_verts", 0))
            total_pairs += int(res.get("paired_fixes", 0))

    return {
        "meshes": per_mesh,
        "mode": mode_key,
        "space": space_key,
        "axis": axis_name,
        "tolerance": tol,
        "direction": direction,
        "total_moved_verts": total_moved,
        "total_snapped_seam": total_seam,
        "total_paired_fixes": total_pairs,
        "skipped": skipped,
    }

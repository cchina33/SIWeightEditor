# -*- coding: utf-8 -*-
"""ポリゴンメッシュのシンメトリー崩壊診断用ヘルパー。"""

import math

from maya import cmds
import maya.api.OpenMaya as om2

from .mesh_inspect import _get_mesh_dag_path, _short_name


def _axis_to_index(axis):
    """軸名（'X' / 'Y' / 'Z'）を座標インデックス（0 / 1 / 2）へ変換する。"""
    key = str(axis or "X").strip().upper()
    if key == "Y":
        return 1, "Y"
    if key == "Z":
        return 2, "Z"
    return 0, "X"

def _normalize_space(space):
    """空間指定文字列を 'object' または 'world' へ正規化する。"""
    key = str(space or "world").strip().lower()
    if key in ("object", "local", "obj"):
        return "object", om2.MSpace.kObject
    return "world", om2.MSpace.kWorld

def _check_single_mesh_symmetry(
    mesh_transform,
    space="world",
    axis="X",
    tolerance=1e-3,
    check_topology=True,
    include_cross_hint=True,
):
    """単一メッシュの頂点対称性（位置・中心線ズレ・トポロジ接続数）を検査する。"""
    dag_path = _get_mesh_dag_path(mesh_transform)
    if dag_path is None:
        return None

    mesh_long = (cmds.ls(mesh_transform, long=True) or [mesh_transform])[0]
    space_key, om_space = _normalize_space(space)
    axis_idx, axis_name = _axis_to_index(axis)
    tol = max(1e-7, float(tolerance))
    tol_sq = tol * tol

    fn_mesh = om2.MFnMesh(dag_path)
    pts_array = fn_mesh.getPoints(om_space)
    num_verts = len(pts_array)

    if num_verts == 0:
        return {
            "mesh": mesh_long,
            "short_name": _short_name(mesh_long),
            "space": space_key,
            "axis": axis_name,
            "tolerance": tol,
            "is_symmetric": True,
            "symmetry_rate": 100.0,
            "total_verts": 0,
            "center_count": 0,
            "pair_count": 0,
            "asymmetric_count": 0,
            "seam_drift_count": 0,
            "topo_mismatch_count": 0,
            "max_deviation": 0.0,
            "space_hint": "",
            "asymmetric_verts": [],
            "seam_drift_verts": [],
            "topo_mismatch_verts": [],
        }

    # 座標タプル化と軸方向バウンディング幅の算出
    coords = [(float(p.x), float(p.y), float(p.z)) for p in pts_array]
    axis_vals = [c[axis_idx] for c in coords]
    axis_span = max(axis_vals) - min(axis_vals)

    # トポロジ対称性検査用の接続エッジ数（バレンス）取得
    valences = None
    if check_topology:
        valences = [0] * num_verts
        vtx_it = om2.MItMeshVertex(dag_path)
        while not vtx_it.isDone():
            valences[int(vtx_it.index())] = int(vtx_it.numConnectedEdges())
            vtx_it.next()

    # 空間ハッシュグリッド構築（セル幅は許容誤差の 2 倍以上）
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

    def _mirror_coord(c):
        if axis_idx == 0:
            return (-c[0], c[1], c[2])
        if axis_idx == 1:
            return (c[0], -c[1], c[2])
        return (c[0], c[1], -c[2])

    def _find_candidates(target_xyz, search_radius_cells=1):
        gx = int(math.floor(target_xyz[0] * inv_cell))
        gy = int(math.floor(target_xyz[1] * inv_cell))
        gz = int(math.floor(target_xyz[2] * inv_cell))
        tx, ty, tz = target_xyz
        found = []
        r = search_radius_cells
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                for dz in range(-r, r + 1):
                    bucket = grid.get((gx + dx, gy + dy, gz + dz))
                    if not bucket:
                        continue
                    for cand_idx in bucket:
                        cx, cy, cz = coords[cand_idx]
                        ddx = cx - tx
                        ddy = cy - ty
                        ddz = cz - tz
                        d_sq = ddx * ddx + ddy * ddy + ddz * ddz
                        found.append((d_sq, cand_idx))
        return found

    center_indices = set()
    # 各頂点に対してミラー座標近傍の候補（許容誤差内）を集める
    pair_candidates = []
    for idx, c in enumerate(coords):
        mc = _mirror_coord(c)
        near = _find_candidates(mc, search_radius_cells=1)
        valid_others = [(d_sq, j) for (d_sq, j) in near if j != idx and d_sq <= tol_sq]

        # 中心面（abs(axis) <= tol）上の頂点は、別側の明確な対称相手がなければ中心頂点として確定する
        if abs(c[axis_idx]) <= tol:
            has_opposite_partner = False
            for d_sq, j in valid_others:
                if (c[axis_idx] * coords[j][axis_idx]) < 0.0 and abs(coords[j][axis_idx]) > (tol * 0.25):
                    has_opposite_partner = True
                    break
            if not has_opposite_partner:
                center_indices.add(idx)
                continue

        for d_sq, j in valid_others:
            if idx < j:
                pair_candidates.append((d_sq, idx, j))

    # 距離の近い順に対称ペアを 1 対 1 で確定する
    pair_candidates.sort(key=lambda item: item[0])
    matched = set(center_indices)
    sym_pairs = []
    topo_mismatch_set = set()
    max_deviation = 0.0

    for d_sq, i, j in pair_candidates:
        if i in matched or j in matched:
            continue
        matched.add(i)
        matched.add(j)
        dist = math.sqrt(d_sq)
        if dist > max_deviation:
            max_deviation = dist
        if valences is not None and valences[i] != valences[j]:
            topo_mismatch_set.add(i)
            topo_mismatch_set.add(j)
        else:
            sym_pairs.append((i, j))

    # 未マッチ頂点およびトポロジ不一致頂点を非対称（崩壊）頂点として集計する
    unmatched_indices = [i for i in range(num_verts) if i not in matched]
    asymmetric_set = set(unmatched_indices)
    asymmetric_set.update(topo_mismatch_set)

    # 未マッチ頂点について近傍探索範囲を少し広げ、参照用のズレ距離を測る
    for idx in unmatched_indices:
        mc = _mirror_coord(coords[idx])
        near_wide = _find_candidates(mc, search_radius_cells=3)
        best_d_sq = None
        for d_sq, j in near_wide:
            if j == idx:
                continue
            if best_d_sq is None or d_sq < best_d_sq:
                best_d_sq = d_sq
        if best_d_sq is not None:
            d_val = math.sqrt(best_d_sq)
            if d_val > max_deviation:
                max_deviation = d_val

    # 中心面付近（許容誤差超〜中心ズレ帯域内）で相方が見つからない頂点を「中心線ズレ頂点」として抽出
    seam_band = max(tol * 25.0, 0.05)
    if axis_span > 0.0:
        seam_band = min(seam_band, max(tol * 2.0, axis_span * 0.1))
    seam_drift_indices = sorted(
        i for i in unmatched_indices if tol < abs(coords[i][axis_idx]) <= seam_band
    )

    asymmetric_sorted = sorted(asymmetric_set)
    topo_mismatch_sorted = sorted(topo_mismatch_set)
    ok_verts = len(center_indices) + (len(sym_pairs) * 2)
    symmetry_rate = (float(ok_verts) / float(num_verts)) * 100.0
    is_symmetric = len(asymmetric_sorted) == 0

    # クロス空間診断ヒント：現在の空間で崩壊している場合、別空間での対称性も確認して原因を案内する
    space_hint = ""
    if include_cross_hint and not is_symmetric:
        alt_space = "object" if space_key == "world" else "world"
        alt_res = _check_single_mesh_symmetry(
            mesh_long,
            space=alt_space,
            axis=axis_name,
            tolerance=tol,
            check_topology=check_topology,
            include_cross_hint=False,
        )
        if alt_res is not None:
            alt_ok = alt_res["is_symmetric"] or (
                alt_res["symmetry_rate"] >= 95.0 and (alt_res["symmetry_rate"] - symmetry_rate) >= 20.0
            )
            if alt_ok:
                if space_key == "world":
                    space_hint = (
                        u"オブジェクト空間では対称（{0:.1f}%）ですが、ワールド空間でズレています。"
                        u"オブジェクトの移動・回転・ピボット位置がワールド原点からズレている可能性があります。"
                    ).format(alt_res["symmetry_rate"])
                else:
                    space_hint = (
                        u"ワールド空間では対称（{0:.1f}%）ですが、オブジェクト空間でズレています。"
                        u"ローカル軸やピボット、またはトランスフォームのズレが原因の可能性があります。"
                    ).format(alt_res["symmetry_rate"])

    return {
        "mesh": mesh_long,
        "short_name": _short_name(mesh_long),
        "space": space_key,
        "axis": axis_name,
        "tolerance": tol,
        "is_symmetric": is_symmetric,
        "symmetry_rate": symmetry_rate,
        "total_verts": num_verts,
        "center_count": len(center_indices),
        "pair_count": len(sym_pairs),
        "asymmetric_count": len(asymmetric_sorted),
        "seam_drift_count": len(seam_drift_indices),
        "topo_mismatch_count": len(topo_mismatch_sorted),
        "max_deviation": max_deviation,
        "space_hint": space_hint,
        "asymmetric_verts": ["{0}.vtx[{1}]".format(mesh_long, i) for i in asymmetric_sorted],
        "seam_drift_verts": ["{0}.vtx[{1}]".format(mesh_long, i) for i in seam_drift_indices],
        "topo_mismatch_verts": ["{0}.vtx[{1}]".format(mesh_long, i) for i in topo_mismatch_sorted],
    }

def check_mesh_symmetry(
    meshes,
    space="world",
    axis="X",
    tolerance=1e-3,
    check_topology=True,
):
    """選択メッシュ群のシンメトリー崩壊チェック（Object 空間 / World 空間）を一括実行する。"""
    space_key, _ = _normalize_space(space)
    _, axis_name = _axis_to_index(axis)
    tol = max(1e-7, float(tolerance))

    per_mesh = []
    all_asym = []
    all_seam = []
    all_topo = []
    hints = []

    total_verts = 0
    total_center = 0
    total_pairs = 0
    total_asym = 0
    total_seam = 0
    total_topo = 0
    max_dev = 0.0

    for mesh in meshes or []:
        res = _check_single_mesh_symmetry(
            mesh,
            space=space_key,
            axis=axis_name,
            tolerance=tol,
            check_topology=check_topology,
            include_cross_hint=True,
        )
        if res is None:
            continue
        per_mesh.append(res)
        total_verts += res["total_verts"]
        total_center += res["center_count"]
        total_pairs += res["pair_count"]
        total_asym += res["asymmetric_count"]
        total_seam += res["seam_drift_count"]
        total_topo += res["topo_mismatch_count"]
        if res["max_deviation"] > max_dev:
            max_dev = res["max_deviation"]
        all_asym.extend(res["asymmetric_verts"])
        all_seam.extend(res["seam_drift_verts"])
        all_topo.extend(res["topo_mismatch_verts"])
        if res["space_hint"]:
            hints.append(u"[{0}] {1}".format(res["short_name"], res["space_hint"]))

    if total_verts > 0:
        ok_verts = total_center + (total_pairs * 2)
        overall_rate = (float(ok_verts) / float(total_verts)) * 100.0
    else:
        overall_rate = 100.0

    overall_ok = (len(per_mesh) > 0) and (total_asym == 0)

    return {
        "meshes": per_mesh,
        "space": space_key,
        "axis": axis_name,
        "tolerance": tol,
        "check_topology": bool(check_topology),
        "is_symmetric": overall_ok,
        "symmetry_rate": overall_rate,
        "total_verts": total_verts,
        "center_count": total_center,
        "pair_count": total_pairs,
        "asymmetric_count": total_asym,
        "seam_drift_count": total_seam,
        "topo_mismatch_count": total_topo,
        "max_deviation": max_dev,
        "space_hints": hints,
        "asymmetric_verts": all_asym,
        "seam_drift_verts": all_seam,
        "topo_mismatch_verts": all_topo,
    }

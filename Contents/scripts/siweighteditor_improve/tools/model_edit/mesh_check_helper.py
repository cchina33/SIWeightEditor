# -*- coding: utf-8 -*-
"""ポリゴンカウンター（多角形・不正ジオメトリ検出）および Object / World シンメトリー検査モジュール。"""

import math
import re

from maya import cmds
from maya.api import OpenMaya as om2


_COMP_INDEX_RE = re.compile(r"\.(?:f|e|vtx)\[(\d+)\]$")


def _is_intermediate_shape(shape_path):
    """対象シェイプが中間オブジェクト（ShapeOrig 等）かどうかを返す。"""
    try:
        return bool(cmds.getAttr(shape_path + ".intermediateObject"))
    except Exception:
        return False


def _get_visible_mesh_shape(transform_path):
    """トランスフォーム直下の非中間ポリゴンメッシュシェイプ（フルパス）を返す。"""
    shapes = cmds.listRelatives(transform_path, shapes=True, type="mesh", fullPath=True) or []
    for shp in shapes:
        if not _is_intermediate_shape(shp):
            return shp
    return None


def _get_mesh_dag_path(transform_or_shape):
    """トランスフォームまたはメッシュシェイプから非中間メッシュの MDagPath を取得する。"""
    if not cmds.objExists(transform_or_shape):
        return None
    node_type = cmds.nodeType(transform_or_shape)
    shape_path = None
    if node_type == "mesh":
        if not _is_intermediate_shape(transform_or_shape):
            shape_path = (cmds.ls(transform_or_shape, long=True) or [transform_or_shape])[0]
    elif node_type == "transform":
        shape_path = _get_visible_mesh_shape(transform_or_shape)
    if not shape_path:
        return None

    sel = om2.MSelectionList()
    try:
        sel.add(shape_path)
        return sel.getDagPath(0)
    except Exception:
        return None


def collect_polygon_meshes_from_selection(selection=None, include_descendants=True):
    """選択ノード（オブジェクト・コンポーネント・グループ）から対象ポリゴンメッシュのトランスフォーム一覧を収集する。"""
    raw_sel = list(selection) if selection is not None else (cmds.ls(sl=True, long=True) or [])
    result = []
    seen = set()

    def _add_transform(xform_long):
        if xform_long and xform_long not in seen:
            seen.add(xform_long)
            result.append(xform_long)

    for item in raw_sel:
        node = str(item).split(".")[0]
        if not node or not cmds.objExists(node):
            continue
        long_list = cmds.ls(node, long=True) or []
        if not long_list:
            continue
        node_long = long_list[0]
        node_type = cmds.nodeType(node_long)

        if node_type == "mesh":
            if _is_intermediate_shape(node_long):
                continue
            parents = cmds.listRelatives(node_long, parent=True, fullPath=True) or []
            if parents:
                _add_transform(parents[0])
        elif node_type == "transform":
            direct_shape = _get_visible_mesh_shape(node_long)
            if direct_shape:
                _add_transform(node_long)
            if include_descendants:
                desc_meshes = cmds.listRelatives(
                    node_long, allDescendents=True, type="mesh", fullPath=True
                ) or []
                # 子孫リストは深い順で返るため反転して階層の上から順へ並べる
                for shp in reversed(desc_meshes):
                    if _is_intermediate_shape(shp):
                        continue
                    parents = cmds.listRelatives(shp, parent=True, fullPath=True) or []
                    if parents:
                        _add_transform(parents[0])

    return result


def _short_name(full_path):
    """フルパスから末尾の短いオブジェクト名を取り出す。"""
    return str(full_path).rsplit("|", 1)[-1]


def _parse_poly_info_indices(raw_items):
    """cmds.polyInfo の返り値（範囲表記を含む場合あり）からコンポーネント番号の集合を抽出する。"""
    if not raw_items:
        return set()
    flattened = cmds.ls(raw_items, flatten=True) or []
    indices = set()
    for entry in flattened:
        m = _COMP_INDEX_RE.search(str(entry))
        if m:
            indices.add(int(m.group(1)))
    return indices


def _is_face_nonplanar(poly_it, nonplanar_tol):
    """4角形以上のフェースが指定許容誤差を超えて非平面になっているかを判定する。"""
    pts = poly_it.getPoints(om2.MSpace.kObject)
    if len(pts) < 4:
        return False
    normal = poly_it.getNormal(om2.MSpace.kObject)
    n_len = normal.length()
    if n_len <= 1e-12:
        return False
    nx = normal.x / n_len
    ny = normal.y / n_len
    nz = normal.z / n_len

    # 各頂点の平均位置を基準平面の通過点とし、法線方向の最大乖離を測る
    inv_cnt = 1.0 / float(len(pts))
    cx = sum(p.x for p in pts) * inv_cnt
    cy = sum(p.y for p in pts) * inv_cnt
    cz = sum(p.z for p in pts) * inv_cnt

    for p in pts:
        dist = abs((p.x - cx) * nx + (p.y - cy) * ny + (p.z - cz) * nz)
        if dist > nonplanar_tol:
            return True
    return False


def _inspect_single_mesh_polygons(mesh_transform, nonplanar_tol=1e-3, area_tol=1e-6, edge_tol=1e-6):
    """単一メッシュに対して OpenMaya API 2.0 と polyInfo でポリゴン構成・不正ジオメトリを検査する。"""
    dag_path = _get_mesh_dag_path(mesh_transform)
    if dag_path is None:
        return None

    mesh_long = (cmds.ls(mesh_transform, long=True) or [mesh_transform])[0]
    fn_mesh = om2.MFnMesh(dag_path)
    total_faces = int(fn_mesh.numPolygons)
    total_edges = int(fn_mesh.numEdges)
    total_verts = int(fn_mesh.numVertices)

    tris_idx = []
    quads_idx = []
    ngons_idx = []
    ngon5_idx = []
    ngon6_idx = []
    ngon7p_idx = []
    concave_idx = []
    nonplanar_idx = []
    lamina_set = set()
    zero_area_idx = []

    # 同一頂点集合を共有する重なりフェース（ラミナフェース）を漏れなく検出するための辞書
    vtx_set_map = {}

    poly_it = om2.MItMeshPolygon(dag_path)
    while not poly_it.isDone():
        f_idx = int(poly_it.index())
        vtx_count = int(poly_it.polygonVertexCount())
        vtx_ids = poly_it.getVertices()

        if vtx_count == 3:
            tris_idx.append(f_idx)
        elif vtx_count == 4:
            quads_idx.append(f_idx)
        elif vtx_count >= 5:
            ngons_idx.append(f_idx)
            if vtx_count == 5:
                ngon5_idx.append(f_idx)
            elif vtx_count == 6:
                ngon6_idx.append(f_idx)
            else:
                ngon7p_idx.append(f_idx)

        # 面積 0 フェース判定
        area = 0.0
        try:
            area = float(poly_it.getArea(om2.MSpace.kObject))
        except Exception:
            area = 0.0
        is_zero_area = area <= area_tol
        if is_zero_area:
            zero_area_idx.append(f_idx)

        # 凹面・非平面判定（4角形以上が対象）
        if vtx_count >= 4:
            if not is_zero_area:
                try:
                    if not poly_it.isConvex():
                        concave_idx.append(f_idx)
                except Exception:
                    pass
                if _is_face_nonplanar(poly_it, nonplanar_tol):
                    nonplanar_idx.append(f_idx)

        # ラミナフェース判定（OpenMaya 判定と同一頂点集合ハッシュを併用）
        try:
            if poly_it.isLamina():
                lamina_set.add(f_idx)
        except Exception:
            pass
        vtx_key = tuple(sorted(int(v) for v in vtx_ids))
        vtx_set_map.setdefault(vtx_key, []).append(f_idx)

        poly_it.next()

    for face_group in vtx_set_map.values():
        if len(face_group) >= 2:
            for f_idx in face_group:
                lamina_set.add(f_idx)
    lamina_idx = sorted(lamina_set)

    # エッジ走査（境界エッジ・長さ 0 エッジ・3面以上共有の非多様体エッジ）
    border_edges_idx = []
    zero_len_edges_idx = []
    nonmanifold_edges_set = set()

    edge_it = om2.MItMeshEdge(dag_path)
    while not edge_it.isDone():
        e_idx = int(edge_it.index())
        if edge_it.onBoundary():
            border_edges_idx.append(e_idx)
        try:
            e_len = float(edge_it.length(om2.MSpace.kObject))
            if e_len <= edge_tol:
                zero_len_edges_idx.append(e_idx)
        except Exception:
            pass
        try:
            if int(edge_it.numConnectedFaces()) > 2:
                nonmanifold_edges_set.add(e_idx)
        except Exception:
            pass
        edge_it.next()

    # polyInfo で法線反転共有エッジやボウタイ頂点などすべての非多様体要素を補完する
    try:
        raw_nme = cmds.polyInfo(mesh_long, nonManifoldEdges=True) or []
        nonmanifold_edges_set.update(_parse_poly_info_indices(raw_nme))
    except Exception:
        pass
    nonmanifold_verts_set = set()
    try:
        raw_nmv = cmds.polyInfo(mesh_long, nonManifoldVertices=True) or []
        nonmanifold_verts_set.update(_parse_poly_info_indices(raw_nmv))
    except Exception:
        pass

    nonmanifold_edges_idx = sorted(nonmanifold_edges_set)
    nonmanifold_verts_idx = sorted(nonmanifold_verts_set)

    def _fmt_faces(idx_list):
        return ["{0}.f[{1}]".format(mesh_long, i) for i in idx_list]

    def _fmt_edges(idx_list):
        return ["{0}.e[{1}]".format(mesh_long, i) for i in idx_list]

    def _fmt_verts(idx_list):
        return ["{0}.vtx[{1}]".format(mesh_long, i) for i in idx_list]

    nme_comps = _fmt_edges(nonmanifold_edges_idx)
    nmv_comps = _fmt_verts(nonmanifold_verts_idx)

    comps = {
        "ngons": _fmt_faces(ngons_idx),
        "ngon_5": _fmt_faces(ngon5_idx),
        "ngon_6": _fmt_faces(ngon6_idx),
        "ngon_7plus": _fmt_faces(ngon7p_idx),
        "tris": _fmt_faces(tris_idx),
        "quads": _fmt_faces(quads_idx),
        "concave": _fmt_faces(concave_idx),
        "nonplanar": _fmt_faces(nonplanar_idx),
        "lamina": _fmt_faces(lamina_idx),
        "nonmanifold_edges": nme_comps,
        "nonmanifold_verts": nmv_comps,
        "nonmanifold_all": nme_comps + nmv_comps,
        "zero_area_faces": _fmt_faces(zero_area_idx),
        "zero_length_edges": _fmt_edges(zero_len_edges_idx),
        "border_edges": _fmt_edges(border_edges_idx),
    }

    counts = {
        "total_faces": total_faces,
        "total_edges": total_edges,
        "total_verts": total_verts,
        "ngons": len(ngons_idx),
        "ngon_5": len(ngon5_idx),
        "ngon_6": len(ngon6_idx),
        "ngon_7plus": len(ngon7p_idx),
        "tris": len(tris_idx),
        "quads": len(quads_idx),
        "concave": len(concave_idx),
        "nonplanar": len(nonplanar_idx),
        "lamina": len(lamina_idx),
        "nonmanifold_edges": len(nonmanifold_edges_idx),
        "nonmanifold_verts": len(nonmanifold_verts_idx),
        "nonmanifold_total": len(nonmanifold_edges_idx) + len(nonmanifold_verts_idx),
        "zero_area_faces": len(zero_area_idx),
        "zero_length_edges": len(zero_len_edges_idx),
        "border_edges": len(border_edges_idx),
    }

    return {
        "mesh": mesh_long,
        "short_name": _short_name(mesh_long),
        "counts": counts,
        "components": comps,
    }


def inspect_mesh_polygons(meshes, nonplanar_tol=1e-3, area_tol=1e-6, edge_tol=1e-6):
    """複数メッシュのポリゴン構成（多角形・三角形・四角形・各種不正ジオメトリ）を一括集計する。"""
    nonplanar_tol = max(1e-7, float(nonplanar_tol))
    area_tol = max(1e-12, float(area_tol))
    edge_tol = max(1e-12, float(edge_tol))

    comp_keys = [
        "ngons",
        "ngon_5",
        "ngon_6",
        "ngon_7plus",
        "tris",
        "quads",
        "concave",
        "nonplanar",
        "lamina",
        "nonmanifold_edges",
        "nonmanifold_verts",
        "nonmanifold_all",
        "zero_area_faces",
        "zero_length_edges",
        "border_edges",
    ]
    total_keys = [
        "total_faces",
        "total_edges",
        "total_verts",
        "ngons",
        "ngon_5",
        "ngon_6",
        "ngon_7plus",
        "tris",
        "quads",
        "concave",
        "nonplanar",
        "lamina",
        "nonmanifold_edges",
        "nonmanifold_verts",
        "nonmanifold_total",
        "zero_area_faces",
        "zero_length_edges",
        "border_edges",
    ]

    totals = {k: 0 for k in total_keys}
    totals["mesh_count"] = 0
    all_comps = {k: [] for k in comp_keys}
    per_mesh = []

    for mesh in meshes or []:
        entry = _inspect_single_mesh_polygons(
            mesh,
            nonplanar_tol=nonplanar_tol,
            area_tol=area_tol,
            edge_tol=edge_tol,
        )
        if entry is None:
            continue
        per_mesh.append(entry)
        totals["mesh_count"] += 1
        for k in total_keys:
            totals[k] += entry["counts"][k]
        for k in comp_keys:
            all_comps[k].extend(entry["components"][k])

    return {
        "meshes": per_mesh,
        "totals": totals,
        "components": all_comps,
        "settings": {
            "nonplanar_tol": nonplanar_tol,
            "area_tol": area_tol,
            "edge_tol": edge_tol,
        },
    }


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

# -*- coding: utf-8 -*-
"""ポリゴンカウンター（多角形・不正ジオメトリ検出）および Object / World シンメトリー検査モジュール。"""

from collections import deque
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


def collect_selected_vertices_by_mesh(selection=None):
    """現在の選択に頂点コンポーネントが含まれる場合、{メッシュフルパス: set(頂点番号)} を返す。"""
    raw_sel = list(selection) if selection is not None else (cmds.ls(sl=True, long=True) or [])
    vtx_items = [item for item in raw_sel if ".vtx[" in str(item)]
    if not vtx_items:
        return {}
    flattened = cmds.ls(vtx_items, flatten=True, long=True) or []
    by_mesh = {}
    for entry in flattened:
        node_part = str(entry).split(".")[0]
        m = _COMP_INDEX_RE.search(str(entry))
        if not node_part or not m or not cmds.objExists(node_part):
            continue
        node_long = (cmds.ls(node_part, long=True) or [node_part])[0]
        if cmds.nodeType(node_long) == "mesh":
            parents = cmds.listRelatives(node_long, parent=True, fullPath=True) or []
            if parents:
                node_long = parents[0]
        by_mesh.setdefault(node_long, set()).add(int(m.group(1)))
    return by_mesh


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

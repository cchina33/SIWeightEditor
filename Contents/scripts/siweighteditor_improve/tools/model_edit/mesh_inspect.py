# -*- coding: utf-8 -*-
"""ポリゴン品質診断（N-gon / 三角面 / 非平面 / 非多様体等）用ヘルパー。"""

import math
import re

from maya import cmds
import maya.api.OpenMaya as om2


from ...helpers.dag import (
    is_intermediate_shape as _is_intermediate_shape,
    get_visible_mesh_shape as _get_visible_mesh_shape,
)
from ...helpers.naming import short_node_name as _short_name
from ...helpers.component import (
    COMP_INDEX_RE as _COMP_INDEX_RE,
    parse_component_indices as _parse_poly_info_indices,
)
from ...helpers.geometry import is_face_nonplanar as _is_face_nonplanar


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

# -*- coding: utf-8 -*-
"""サーフェス最近傍・重心座標補間およびスキンウェイト読み書き基盤。"""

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

from ...helpers.math_vector import (
    mirror_point as _mirror_point,
    mirror_normal as _mirror_normal,
    vec_dot as _dot3,
    dist_sq as _dist_sq,
)
from ...helpers.geometry import (
    SNAP_TOL_DEFAULT,
    closest_point_barycentric_on_triangle as _closest_point_barycentric_on_triangle,
    sample_polygon_barycentric_weights,
)
from ...helpers.skin_weight import (
    DUST_EPS,
    clean_and_normalize_weight_vector as _clean_and_normalize_weight_vector,
    blend_weights_from_terms as _blend_weights_from_terms,
    ensure_influences_on_skin as _ensure_influences_on_skin,
)
from ...helpers.joint import (
    collect_full_skeleton_joints_from_seeds as _collect_full_skeleton_joints_from_seeds,
)
from ...helpers.component import (
    collect_selection_components_by_mesh as _collect_selection_components_by_mesh,
)
from ...helpers.dag import (
    get_selected_polygon_transforms as _get_selected_polygon_transforms,
)
from .. import rig_cleanup_helper

WEIGHT_EPS = 1e-4
SEAM_TOL_DEFAULT = 1e-3

PLANE_AXIS_MAP = {
    "YZ": 0,
    "XZ": 1,
    "XY": 2,
}


def _read_mesh_geometry_and_weights(mesh_node, skin_cluster):
    """メッシュの全頂点ワールド座標・ポリゴン参照関数・全ウェイト配列を OpenMaya API 2.0 で取得する。"""
    if oma2 is None:
        raise RuntimeError("maya.api.OpenMayaAnim を読み込めませんでした。")
    shape_dag = rig_cleanup_helper._get_visible_mesh_shape_dag_for_bind(mesh_node)
    if shape_dag is None:
        raise RuntimeError("可視メッシュシェイプを取得できません: {0}".format(mesh_node))

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = mesh_fn.numVertices
    pts = mesh_fn.getPoints(om2.MSpace.kWorld)
    vtx_positions = [(float(pt.x), float(pt.y), float(pt.z)) for pt in pts]
    vtx_normals = []
    try:
        raw_normals = mesh_fn.getVertexNormals(False, om2.MSpace.kWorld)
        for n in raw_normals:
            nl = math.sqrt(n.x * n.x + n.y * n.y + n.z * n.z)
            if nl > 1e-9:
                vtx_normals.append((float(n.x / nl), float(n.y / nl), float(n.z / nl)))
            else:
                vtx_normals.append((0.0, 0.0, 0.0))
    except Exception:
        vtx_normals = [(0.0, 0.0, 0.0)] * num_verts

    skin_sel = om2.MGlobal.getSelectionListByName(skin_cluster)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    inf_dags = skin_fn.influenceObjects()
    inf_paths = [inf_dags[i].fullPathName() for i in range(len(inf_dags))]
    inf_count = len(inf_paths)

    single_comp = om2.MFnSingleIndexedComponent()
    all_vtx_comp = single_comp.create(om2.MFn.kMeshVertComponent)
    single_comp.addElements(list(range(num_verts)))
    flat_weights, _ = skin_fn.getWeights(shape_dag, all_vtx_comp)
    all_weights = [
        [float(flat_weights[v * inf_count + c]) for c in range(inf_count)]
        for v in range(num_verts)
    ]

    max_inf = 0
    try:
        if cmds.getAttr(skin_cluster + ".maintainMaxInfluences"):
            max_inf = int(cmds.getAttr(skin_cluster + ".maxInfluences"))
    except Exception:
        max_inf = 0

    return {
        "shape_dag": shape_dag,
        "mesh_fn": mesh_fn,
        "num_verts": num_verts,
        "vtx_positions": vtx_positions,
        "vtx_normals": vtx_normals,
        "skin_fn": skin_fn,
        "inf_paths": inf_paths,
        "inf_count": inf_count,
        "all_weights": all_weights,
        "max_influences": max_inf,
    }

def _make_surface_sampler(
    mesh_fn,
    vtx_positions,
    sample_mode="auto",
    snap_tol=SNAP_TOL_DEFAULT,
    vtx_normals=None,
):
    """OpenMaya MFnMesh.getClosestPoint に法線向き判別を加えた高速サーフェス補間サンプラーを生成する。"""
    poly_verts_cache = {}
    poly_normal_cache = {}
    spatial_cache = {}

    def _get_poly_verts(poly_id):
        vids = poly_verts_cache.get(poly_id)
        if vids is None:
            vids = list(mesh_fn.getPolygonVertices(poly_id))
            poly_verts_cache[poly_id] = vids
        return vids

    def _get_poly_normal(poly_id):
        nrm = poly_normal_cache.get(poly_id)
        if nrm is None:
            try:
                nv = mesh_fn.getPolygonNormal(poly_id, om2.MSpace.kWorld)
                nl = math.sqrt(nv.x * nv.x + nv.y * nv.y + nv.z * nv.z)
                nrm = (float(nv.x / nl), float(nv.y / nl), float(nv.z / nl)) if nl > 1e-9 else (0.0, 0.0, 0.0)
            except Exception:
                nrm = (0.0, 0.0, 0.0)
            poly_normal_cache[poly_id] = nrm
        return nrm

    def _ensure_spatial_index():
        """表裏密着部の法線反転を検出した際のみ、同側探索用の空間ハッシュと隣接面表を遅延構築する。"""
        if spatial_cache:
            return spatial_cache
        num_v = len(vtx_positions)
        if num_v > 0:
            xs = [p[0] for p in vtx_positions]
            ys = [p[1] for p in vtx_positions]
            zs = [p[2] for p in vtx_positions]
            diag = math.sqrt(
                (max(xs) - min(xs)) ** 2
                + (max(ys) - min(ys)) ** 2
                + (max(zs) - min(zs)) ** 2
            )
            cell_size = max(0.5, diag / 40.0)
        else:
            cell_size = 1.0
        inv_cell = 1.0 / cell_size

        grid = defaultdict(list)
        for vid, pt in enumerate(vtx_positions):
            key = (
                int(math.floor(pt[0] * inv_cell)),
                int(math.floor(pt[1] * inv_cell)),
                int(math.floor(pt[2] * inv_cell)),
            )
            grid[key].append(vid)

        vtx_to_polys = defaultdict(list)
        num_polys = mesh_fn.numPolygons
        for pid in range(num_polys):
            for vid in _get_poly_verts(pid):
                vtx_to_polys[vid].append(pid)

        spatial_cache["inv_cell"] = inv_cell
        spatial_cache["grid"] = grid
        spatial_cache["vtx_to_polys"] = vtx_to_polys
        return spatial_cache

    def _find_same_side_sample(query_pt, query_normal):
        """法線向きが一致する側（表または裏）から最も近い頂点・ポリゴンを探索して補間係数を返す。"""
        sc = _ensure_spatial_index()
        inv_cell = sc["inv_cell"]
        grid = sc["grid"]
        vtx_to_polys = sc["vtx_to_polys"]

        cx = int(math.floor(query_pt[0] * inv_cell))
        cy = int(math.floor(query_pt[1] * inv_cell))
        cz = int(math.floor(query_pt[2] * inv_cell))

        best_v = None
        best_v_d2 = float("inf")
        # まず周囲 3x3x3 セル内で法線向きが一致する最寄り頂点を探す
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for vid in grid.get((cx + dx, cy + dy, cz + dz), ()):
                        if vtx_normals and vid < len(vtx_normals):
                            vn = vtx_normals[vid]
                            if (vn[0] != 0.0 or vn[1] != 0.0 or vn[2] != 0.0) and _dot3(vn, query_normal) < -0.05:
                                continue
                        d2 = _dist_sq(query_pt, vtx_positions[vid])
                        if d2 < best_v_d2:
                            best_v_d2 = d2
                            best_v = vid

        # 近傍セルに見つからない場合のみ全頂点へフォールバックする
        if best_v is None:
            for vid, pt in enumerate(vtx_positions):
                if vtx_normals and vid < len(vtx_normals):
                    vn = vtx_normals[vid]
                    if (vn[0] != 0.0 or vn[1] != 0.0 or vn[2] != 0.0) and _dot3(vn, query_normal) < -0.05:
                        continue
                d2 = _dist_sq(query_pt, pt)
                if d2 < best_v_d2:
                    best_v_d2 = d2
                    best_v = vid

        if best_v is None:
            return []

        if sample_mode == "nearest" or (sample_mode == "auto" and best_v_d2 <= (snap_tol * snap_tol)):
            return [(best_v, 1.0)]

        # 見つかった同側頂点に隣接するポリゴン群から、法線が一致し距離最小の三角形を補間する
        cand_polys = vtx_to_polys.get(best_v, ())
        best_poly_d2 = float("inf")
        best_terms = [(best_v, 1.0)]
        for pid in cand_polys:
            pn = _get_poly_normal(pid)
            if (pn[0] != 0.0 or pn[1] != 0.0 or pn[2] != 0.0) and _dot3(pn, query_normal) < -0.05:
                continue
            pvids = _get_poly_verts(pid)
            if len(pvids) < 3:
                continue
            v0 = pvids[0]
            p0 = vtx_positions[v0]
            for idx in range(1, len(pvids) - 1):
                v1 = pvids[idx]
                v2 = pvids[idx + 1]
                d2, (u, v, w) = _closest_point_barycentric_on_triangle(
                    query_pt, p0, vtx_positions[v1], vtx_positions[v2]
                )
                if d2 < best_poly_d2:
                    best_poly_d2 = d2
                    terms = []
                    if u > 1e-9:
                        terms.append((v0, u))
                    if v > 1e-9:
                        terms.append((v1, v))
                    if w > 1e-9:
                        terms.append((v2, w))
                    if terms:
                        best_terms = terms
        return best_terms

    def _sampler(query_pt, query_normal=None):
        try:
            _, poly_id = mesh_fn.getClosestPoint(
                om2.MPoint(query_pt[0], query_pt[1], query_pt[2]),
                om2.MSpace.kWorld,
            )
            poly_vids = _get_poly_verts(poly_id)
            has_q_nrm = (
                query_normal is not None
                and vtx_normals is not None
                and (query_normal[0] != 0.0 or query_normal[1] != 0.0 or query_normal[2] != 0.0)
            )
            if has_q_nrm:
                # 取得した面が反対向き（表裏の取り違え）であれば同側の面を再探索する
                pn = _get_poly_normal(poly_id)
                if (pn[0] != 0.0 or pn[1] != 0.0 or pn[2] != 0.0) and _dot3(pn, query_normal) < -0.05:
                    same_terms = _find_same_side_sample(query_pt, query_normal)
                    if same_terms:
                        return same_terms

            terms = sample_polygon_barycentric_weights(
                query_pt,
                poly_vids,
                vtx_positions,
                sample_mode=sample_mode,
                snap_tol=snap_tol,
            )
            if has_q_nrm and len(terms) == 1:
                # 同一座標に表裏頂点が重なっている場合、法線向きが逆なら同側頂点を採用する
                sv = terms[0][0]
                if sv < len(vtx_normals):
                    vn = vtx_normals[sv]
                    if (vn[0] != 0.0 or vn[1] != 0.0 or vn[2] != 0.0) and _dot3(vn, query_normal) < -0.05:
                        same_terms = _find_same_side_sample(query_pt, query_normal)
                        if same_terms:
                            return same_terms
            return terms
        except Exception:
            return []

    _sampler._accepts_normal = True
    return _sampler

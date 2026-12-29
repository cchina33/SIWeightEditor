# -*- coding: utf-8 -*-
"""三角形重心座標・最近傍点補間・フェース非平面判定用ジオメトリヘルパー（Layer 1）。"""

try:
    import maya.api.OpenMaya as om2
except Exception:
    om2 = None

from .math_vector import dist_sq


SNAP_TOL_DEFAULT = 1e-3


def closest_point_barycentric_on_triangle(p, a, b, c):
    """点 p から三角形 (a, b, c) 上の最近傍点を求め、(距離二乗, (u, v, w)) を返す。"""
    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    ap = (p[0] - a[0], p[1] - a[1], p[2] - a[2])

    d1 = ab[0] * ap[0] + ab[1] * ap[1] + ab[2] * ap[2]
    d2 = ac[0] * ap[0] + ac[1] * ap[1] + ac[2] * ap[2]
    if d1 <= 0.0 and d2 <= 0.0:
        return dist_sq(p, a), (1.0, 0.0, 0.0)

    bp = (p[0] - b[0], p[1] - b[1], p[2] - b[2])
    d3 = ab[0] * bp[0] + ab[1] * bp[1] + ab[2] * bp[2]
    d4 = ac[0] * bp[0] + ac[1] * bp[1] + ac[2] * bp[2]
    if d3 >= 0.0 and d4 <= d3:
        return dist_sq(p, b), (0.0, 1.0, 0.0)

    vc = d1 * d4 - d3 * d2
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        denom = d1 - d3
        v = (d1 / denom) if abs(denom) > 1e-12 else 0.0
        q = (a[0] + v * ab[0], a[1] + v * ab[1], a[2] + v * ab[2])
        return dist_sq(p, q), (1.0 - v, v, 0.0)

    cp = (p[0] - c[0], p[1] - c[1], p[2] - c[2])
    d5 = ab[0] * cp[0] + ab[1] * cp[1] + ab[2] * cp[2]
    d6 = ac[0] * cp[0] + ac[1] * cp[1] + ac[2] * cp[2]
    if d6 >= 0.0 and d5 <= d6:
        return dist_sq(p, c), (0.0, 0.0, 1.0)

    vb = d5 * d2 - d1 * d6
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        denom = d2 - d6
        w = (d2 / denom) if abs(denom) > 1e-12 else 0.0
        q = (a[0] + w * ac[0], a[1] + w * ac[1], a[2] + w * ac[2])
        return dist_sq(p, q), (1.0 - w, 0.0, w)

    va = d3 * d6 - d5 * d4
    if va <= 0.0 and (d4 - d3) >= 0.0 and (d5 - d6) >= 0.0:
        denom = (d4 - d3) + (d5 - d6)
        w = ((d4 - d3) / denom) if abs(denom) > 1e-12 else 0.0
        q = (
            b[0] + w * (c[0] - b[0]),
            b[1] + w * (c[1] - b[1]),
            b[2] + w * (c[2] - b[2]),
        )
        return dist_sq(p, q), (0.0, 1.0 - w, w)

    denom = va + vb + vc
    if abs(denom) <= 1e-12:
        return dist_sq(p, a), (1.0, 0.0, 0.0)
    inv_d = 1.0 / denom
    v = vb * inv_d
    w = vc * inv_d
    u = 1.0 - v - w
    q = (
        u * a[0] + v * b[0] + w * c[0],
        u * a[1] + v * b[1] + w * c[1],
        u * a[2] + v * b[2] + w * c[2],
    )
    return dist_sq(p, q), (u, v, w)


def sample_polygon_barycentric_weights(query_pt, poly_vids, vtx_positions, sample_mode="auto", snap_tol=SNAP_TOL_DEFAULT):
    """対象ポリゴン上の最近傍点から (頂点ID, 補間係数) リストを算出する。"""
    if not poly_vids:
        return []

    best_v = poly_vids[0]
    best_v_d2 = float("inf")
    for vid in poly_vids:
        d2 = dist_sq(query_pt, vtx_positions[vid])
        if d2 < best_v_d2:
            best_v_d2 = d2
            best_v = vid

    if sample_mode == "nearest" or len(poly_vids) < 3:
        return [(best_v, 1.0)]

    if sample_mode == "auto" and best_v_d2 <= (snap_tol * snap_tol):
        return [(best_v, 1.0)]

    v0 = poly_vids[0]
    p0 = vtx_positions[v0]
    best_tri_d2 = float("inf")
    best_terms = [(best_v, 1.0)]
    for idx in range(1, len(poly_vids) - 1):
        v1 = poly_vids[idx]
        v2 = poly_vids[idx + 1]
        d2, (u, v, w) = closest_point_barycentric_on_triangle(
            query_pt, p0, vtx_positions[v1], vtx_positions[v2]
        )
        if d2 < best_tri_d2:
            best_tri_d2 = d2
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


def is_face_nonplanar(poly_it, nonplanar_tol):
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

    inv_n = 1.0 / float(len(pts))
    cx = sum(p.x for p in pts) * inv_n
    cy = sum(p.y for p in pts) * inv_n
    cz = sum(p.z for p in pts) * inv_n

    max_dev = 0.0
    for p in pts:
        dev = abs((p.x - cx) * nx + (p.y - cy) * ny + (p.z - cz) * nz)
        if dev > max_dev:
            max_dev = dev
    return max_dev > nonplanar_tol

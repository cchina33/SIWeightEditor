# -*- coding: utf-8 -*-
"""ポーズモデル修正用の 3x3 条件数切替逆行列・法線変換・空間ハッシュ・近接サーフェス探索ユーティリティ。"""

import math
import maya.api.OpenMaya as om2


FLOAT32_EPS = 1.1920929e-7
CONDITION_NUMBER_LIMIT = 50.0
MIN_SIGMA_RATIO = 0.05
TIKHONOV_ALPHA = 0.05
MAX_OFFSET_AMPLIFICATION = 10.0


def compute_bbox_diagonal(points):
    """頂点座標リストからバウンディングボックス対角長（内部 cm 単位）を返す。"""
    if not points:
        return 1.0
    min_x = max_x = float(points[0][0])
    min_y = max_y = float(points[0][1])
    min_z = max_z = float(points[0][2])
    for pt in points[1:]:
        x, y, z = float(pt[0]), float(pt[1]), float(pt[2])
        if x < min_x:
            min_x = x
        elif x > max_x:
            max_x = x
        if y < min_y:
            min_y = y
        elif y > max_y:
            max_y = y
        if z < min_z:
            min_z = z
        elif z > max_z:
            max_z = z
    dx = max_x - min_x
    dy = max_y - min_y
    dz = max_z - min_z
    diag = math.sqrt(dx * dx + dy * dy + dz * dz)
    return diag if diag > 1e-6 else 1.0


def compute_unmoved_epsilon(pt, bbox_diag):
    """float32 ULP とバウンディングボックス対角長に基づく未移動判定しきい値を返す。"""
    coord_mag = max(abs(float(pt[0])), abs(float(pt[1])), abs(float(pt[2])))
    return max(1e-7, 1e-6 * float(bbox_diag), 8.0 * FLOAT32_EPS * coord_mag)


def vec_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def vec_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def vec_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def vec_cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def vec_len(v):
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def vec_normalize(v):
    length = vec_len(v)
    if length <= 1e-12:
        return (0.0, 1.0, 0.0)
    inv = 1.0 / length
    return (v[0] * inv, v[1] * inv, v[2] * inv)


def mat3_mul(a, b):
    """3x3 行列同士の積 A * B を返す。"""
    return [
        [
            a[r][0] * b[0][c] + a[r][1] * b[1][c] + a[r][2] * b[2][c]
            for c in range(3)
        ]
        for r in range(3)
    ]


def mat3_transpose(m):
    """3x3 行列の転置 M^T を返す。"""
    return [
        [m[0][0], m[1][0], m[2][0]],
        [m[0][1], m[1][1], m[2][1]],
        [m[0][2], m[1][2], m[2][2]],
    ]


def row_vec_mul_mat3(v, m):
    """Maya 行ベクトル表現 v * M を計算する。"""
    return (
        v[0] * m[0][0] + v[1] * m[1][0] + v[2] * m[2][0],
        v[0] * m[0][1] + v[1] * m[1][1] + v[2] * m[2][1],
        v[0] * m[0][2] + v[1] * m[1][2] + v[2] * m[2][2],
    )


def mat3_det(m):
    """3x3 行列の行列式を返す。"""
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )


def mat3_inverse(m):
    """3x3 行列の厳密逆行列を返す（特異行列時は None）。"""
    det = mat3_det(m)
    if abs(det) <= 1e-15:
        return None
    inv_d = 1.0 / det
    return [
        [
            (m[1][1] * m[2][2] - m[1][2] * m[2][1]) * inv_d,
            (m[0][2] * m[2][1] - m[0][1] * m[2][2]) * inv_d,
            (m[0][1] * m[1][2] - m[0][2] * m[1][1]) * inv_d,
        ],
        [
            (m[1][2] * m[2][0] - m[1][0] * m[2][2]) * inv_d,
            (m[0][0] * m[2][2] - m[0][2] * m[2][0]) * inv_d,
            (m[0][2] * m[1][0] - m[0][0] * m[1][2]) * inv_d,
        ],
        [
            (m[1][0] * m[2][1] - m[1][1] * m[2][0]) * inv_d,
            (m[0][1] * m[2][0] - m[0][0] * m[2][1]) * inv_d,
            (m[0][0] * m[1][1] - m[0][1] * m[1][0]) * inv_d,
        ],
    ]


def compute_mat3_singular_values(m):
    """3x3 行列の特異値 (sigma_max, sigma_mid, sigma_min) をヤコビ法で算出する。"""
    mt = mat3_transpose(m)
    s = mat3_mul(m, mt)
    # 対称化してからヤコビ回転で固有値（特異値の二乗）を求める
    a = [
        [s[0][0], 0.5 * (s[0][1] + s[1][0]), 0.5 * (s[0][2] + s[2][0])],
        [0.5 * (s[0][1] + s[1][0]), s[1][1], 0.5 * (s[1][2] + s[2][1])],
        [0.5 * (s[0][2] + s[2][0]), 0.5 * (s[1][2] + s[2][1]), s[2][2]],
    ]
    for _ in range(24):
        p, q = 0, 1
        max_off = abs(a[0][1])
        if abs(a[0][2]) > max_off:
            p, q = 0, 2
            max_off = abs(a[0][2])
        if abs(a[1][2]) > max_off:
            p, q = 1, 2
            max_off = abs(a[1][2])
        if max_off <= 1e-14:
            break
        diff = a[q][q] - a[p][p]
        if abs(diff) <= 1e-15:
            theta = 0.25 * math.pi if a[p][q] >= 0.0 else -0.25 * math.pi
        else:
            theta = 0.5 * math.atan2(2.0 * a[p][q], diff)
        c = math.cos(theta)
        sn = math.sin(theta)
        app = a[p][p]
        aqq = a[q][q]
        apq = a[p][q]
        a[p][p] = c * c * app - 2.0 * sn * c * apq + sn * sn * aqq
        a[q][q] = sn * sn * app + 2.0 * sn * c * apq + c * c * aqq
        a[p][q] = 0.0
        a[q][p] = 0.0
        r = 3 - p - q
        arp = a[r][p]
        arq = a[r][q]
        a[r][p] = a[p][r] = c * arp - sn * arq
        a[r][q] = a[q][r] = sn * arp + c * arq

    vals = sorted((max(0.0, a[0][0]), max(0.0, a[1][1]), max(0.0, a[2][2])), reverse=True)
    return (math.sqrt(vals[0]), math.sqrt(vals[1]), math.sqrt(vals[2]))


def compute_relative_skin_linear_mat3(weight_entries, rel_mat3_list):
    """頂点ウェイトと各ボーンの相対 3x3 行列から合成スキニング線形部 L_skin を返す。"""
    m = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
    w_sum = 0.0
    for inf_idx, w_val in weight_entries:
        if inf_idx < 0 or inf_idx >= len(rel_mat3_list) or w_val <= 1e-12:
            continue
        rm = rel_mat3_list[inf_idx]
        w_sum += w_val
        for r in range(3):
            m[r][0] += w_val * rm[r][0]
            m[r][1] += w_val * rm[r][1]
            m[r][2] += w_val * rm[r][2]
    if w_sum <= 1e-12:
        return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    return m


def invert_skin_linear_mat3(l_mat):
    """条件数に応じて厳密逆行列または Tikhonov 正則化擬似逆行列を返し、(inv_mat, used_tikhonov, sigma_max, sigma_min) を返す。"""
    s_max, _s_mid, s_min = compute_mat3_singular_values(l_mat)
    kappa = s_max / max(s_min, 1e-12)
    is_well_conditioned = (
        s_max > 1e-8
        and kappa <= CONDITION_NUMBER_LIMIT
        and s_min >= (MIN_SIGMA_RATIO * s_max)
    )
    if is_well_conditioned:
        inv_exact = mat3_inverse(l_mat)
        if inv_exact is not None:
            return inv_exact, False, s_max, s_min

    # 悪条件時のみ Tikhonov 正則化擬似逆行列 L^T (L L^T + lambda^2 I)^-1 へ切り替える
    lam = TIKHONOV_ALPHA * max(s_max, 1e-3)
    lam2 = lam * lam
    lt = mat3_transpose(l_mat)
    llt = mat3_mul(l_mat, lt)
    llt[0][0] += lam2
    llt[1][1] += lam2
    llt[2][2] += lam2
    inv_llt = mat3_inverse(llt)
    if inv_llt is None:
        return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], True, s_max, s_min
    return mat3_mul(lt, inv_llt), True, s_max, s_min


def transform_pose_offset_to_base(delta_pose, l_mat):
    """ポーズ空間オフセットを 0F 空間へ逆変換し、(delta_base, used_tikhonov, was_clamped) を返す。"""
    pose_len = vec_len(delta_pose)
    if pose_len <= 1e-15:
        return (0.0, 0.0, 0.0), False, False
    inv_mat, used_tikhonov, s_max, _s_min = invert_skin_linear_mat3(l_mat)
    delta_base = row_vec_mul_mat3(delta_pose, inv_mat)
    base_len = vec_len(delta_base)
    max_amp = MAX_OFFSET_AMPLIFICATION / max(s_max, 1e-3)
    ratio = base_len / max(pose_len, 1e-12)
    was_clamped = False
    if ratio > max_amp and base_len > 1e-12:
        scale = (max_amp * pose_len) / base_len
        delta_base = (delta_base[0] * scale, delta_base[1] * scale, delta_base[2] * scale)
        was_clamped = True
    return delta_base, used_tikhonov, was_clamped


def transform_pose_normal_to_base(normal_pose, l_mat):
    """位置変換 p_pose = p_base * L に対する逆方向法線変換 n_base = normalize(n_pose * L^T) を計算する。"""
    lt = mat3_transpose(l_mat)
    n_base = row_vec_mul_mat3(normal_pose, lt)
    return vec_normalize(n_base)


def extract_mat3_from_flat16(flat16):
    """4x4 行列（長さ 16 のフラット配列）から左上 3x3 線形部を取り出す。"""
    return [
        [float(flat16[0]), float(flat16[1]), float(flat16[2])],
        [float(flat16[4]), float(flat16[5]), float(flat16[6])],
        [float(flat16[8]), float(flat16[9]), float(flat16[10])],
    ]


def compute_relative_mat4_list(base_mat16_list, pose_mat16_list):
    """各ボーンの W_base^-1 * W_pose 相対 3x3 行列一覧を OpenMaya MMatrix で計算する。"""
    rel_mat3_list = []
    for base_flat, pose_flat in zip(base_mat16_list, pose_mat16_list):
        m_base = om2.MMatrix(base_flat)
        m_pose = om2.MMatrix(pose_flat)
        m_rel = m_base.inverse() * m_pose
        rel_mat3_list.append([
            [float(m_rel.getElement(0, 0)), float(m_rel.getElement(0, 1)), float(m_rel.getElement(0, 2))],
            [float(m_rel.getElement(1, 0)), float(m_rel.getElement(1, 1)), float(m_rel.getElement(1, 2))],
            [float(m_rel.getElement(2, 0)), float(m_rel.getElement(2, 1)), float(m_rel.getElement(2, 2))],
        ])
    return rel_mat3_list


def closest_point_on_triangle(p, a, b, c):
    """点 p から三角形 (a, b, c) 上への厳密な最近傍点と重心座標 (closest_pt, (wa, wb, wc), dist_sq) を返す。"""
    ab = vec_sub(b, a)
    ac = vec_sub(c, a)
    ap = vec_sub(p, a)
    d1 = vec_dot(ab, ap)
    d2 = vec_dot(ac, ap)
    if d1 <= 0.0 and d2 <= 0.0:
        diff = vec_sub(p, a)
        return a, (1.0, 0.0, 0.0), vec_dot(diff, diff)

    bp = vec_sub(p, b)
    d3 = vec_dot(ab, bp)
    d4 = vec_dot(ac, bp)
    if d3 >= 0.0 and d4 <= d3:
        diff = vec_sub(p, b)
        return b, (0.0, 1.0, 0.0), vec_dot(diff, diff)

    vc = d1 * d4 - d3 * d2
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        v = d1 / max(d1 - d3, 1e-15)
        q = (a[0] + v * ab[0], a[1] + v * ab[1], a[2] + v * ab[2])
        diff = vec_sub(p, q)
        return q, (1.0 - v, v, 0.0), vec_dot(diff, diff)

    cp = vec_sub(p, c)
    d5 = vec_dot(ab, cp)
    d6 = vec_dot(ac, cp)
    if d6 >= 0.0 and d5 <= d6:
        diff = vec_sub(p, c)
        return c, (0.0, 0.0, 1.0), vec_dot(diff, diff)

    vb = d5 * d2 - d1 * d6
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        w = d2 / max(d2 - d6, 1e-15)
        q = (a[0] + w * ac[0], a[1] + w * ac[1], a[2] + w * ac[2])
        diff = vec_sub(p, q)
        return q, (1.0 - w, 0.0, w), vec_dot(diff, diff)

    va = d3 * d6 - d5 * d4
    if va <= 0.0 and (d4 - d3) >= 0.0 and (d5 - d6) >= 0.0:
        w = (d4 - d3) / max((d4 - d3) + (d5 - d6), 1e-15)
        bc = vec_sub(c, b)
        q = (b[0] + w * bc[0], b[1] + w * bc[1], b[2] + w * bc[2])
        diff = vec_sub(p, q)
        return q, (0.0, 1.0 - w, w), vec_dot(diff, diff)

    denom = 1.0 / max(va + vb + vc, 1e-15)
    v = vb * denom
    w = vc * denom
    u = 1.0 - v - w
    q = (
        u * a[0] + v * b[0] + w * c[0],
        u * a[1] + v * b[1] + w * c[1],
        u * a[2] + v * b[2] + w * c[2],
    )
    diff = vec_sub(p, q)
    return q, (u, v, w), vec_dot(diff, diff)


class SpatialVertexHash(object):
    """既存頂点の厳密一致保護を行う 3D 空間ハッシュ（UV シーム重複頂点の法線・インデックスタイブレーク対応）。"""

    def __init__(self, points, normals, bbox_diag):
        self.points = points
        self.normals = normals
        self.bbox_diag = float(bbox_diag)
        self.cell_size = max(1e-3, 2e-3 * self.bbox_diag)
        self.inv_cell = 1.0 / self.cell_size
        self.grid = {}
        for vid, pt in enumerate(points):
            key = self._cell_key(pt)
            bucket = self.grid.get(key)
            if bucket is None:
                self.grid[key] = [vid]
            else:
                bucket.append(vid)

    def _cell_key(self, pt):
        return (
            int(math.floor(pt[0] * self.inv_cell)),
            int(math.floor(pt[1] * self.inv_cell)),
            int(math.floor(pt[2] * self.inv_cell)),
        )

    def find_exact_match(self, query_pt, query_normal=None, query_vid=0):
        """未移動しきい値以内で一致する元頂点インデックスを返す（該当なしは None）。"""
        eps = compute_unmoved_epsilon(query_pt, self.bbox_diag)
        eps_sq = eps * eps
        cx, cy, cz = self._cell_key(query_pt)
        matches = []
        for ox in (-1, 0, 1):
            for oy in (-1, 0, 1):
                for oz in (-1, 0, 1):
                    bucket = self.grid.get((cx + ox, cy + oy, cz + oz))
                    if not bucket:
                        continue
                    for vid in bucket:
                        p = self.points[vid]
                        dx = query_pt[0] - p[0]
                        dy = query_pt[1] - p[1]
                        dz = query_pt[2] - p[2]
                        d2 = dx * dx + dy * dy + dz * dz
                        if d2 <= eps_sq:
                            matches.append((vid, d2))
        if not matches:
            return None
        if len(matches) == 1:
            return matches[0][0]

        # UV シーム等の重複頂点は法線内積優先、同点（差 < 1e-4）は元インデックス近接優先で選ぶ
        qn = vec_normalize(query_normal) if query_normal is not None else None
        best_vid = matches[0][0]
        best_dot = -2.0
        best_idx_diff = 1 << 30
        for vid, _d2 in matches:
            if qn is not None and self.normals and vid < len(self.normals):
                ndot = vec_dot(qn, self.normals[vid])
            else:
                ndot = 0.0
            idx_diff = abs(vid - int(query_vid))
            if (ndot - best_dot) > 1e-4:
                best_dot = ndot
                best_idx_diff = idx_diff
                best_vid = vid
            elif abs(ndot - best_dot) <= 1e-4 and idx_diff < best_idx_diff:
                best_idx_diff = idx_diff
                best_vid = vid
        return best_vid


class PoseSurfaceMatcher(object):
    """近接サーフェス誤吸着防止（複数候補スコアリング＋法線整合優先＋薄板フォールバック）対応の参照サーフェス探索器。"""

    def __init__(self, temp_mesh_fn, temp_mesh_obj, pose_points, bbox_diag):
        self.mesh_fn = temp_mesh_fn
        self.pose_points = pose_points
        self.bbox_diag = float(bbox_diag)
        # インメモリ kMeshData は親 DAG を持たないため kObject 空間でレイ交差する
        self.ray_space = (
            om2.MSpace.kObject if temp_mesh_obj.hasFn(om2.MFn.kMeshData) else om2.MSpace.kWorld
        )
        self.intersector = om2.MMeshIntersector()
        self.intersector.create(temp_mesh_obj)

        # 全三角形の頂点インデックス・法線・3D 空間グリッドを構築する
        self.triangles = []
        self.tri_normals = []
        self.face_tri_map = {}

        tri_counts, tri_verts = temp_mesh_fn.getTriangles()
        offset = 0
        for face_id, t_cnt in enumerate(tri_counts):
            t_indices = []
            for local_t in range(int(t_cnt)):
                v0 = int(tri_verts[offset])
                v1 = int(tri_verts[offset + 1])
                v2 = int(tri_verts[offset + 2])
                offset += 3
                p0 = pose_points[v0]
                p1 = pose_points[v1]
                p2 = pose_points[v2]
                tri_n = vec_normalize(vec_cross(vec_sub(p1, p0), vec_sub(p2, p0)))
                tri_id = len(self.triangles)
                self.triangles.append((v0, v1, v2))
                self.tri_normals.append(tri_n)
                t_indices.append(tri_id)
            self.face_tri_map[face_id] = t_indices

        # 三角形 AABB を 3D ボクセルグリッドへ登録（最大セル展開数を抑えるため適度なセル幅に設定）
        self.cell_size = max(1e-2, 0.04 * self.bbox_diag)
        self.inv_cell = 1.0 / self.cell_size
        self.grid = {}
        for tri_id, (v0, v1, v2) in enumerate(self.triangles):
            p0, p1, p2 = pose_points[v0], pose_points[v1], pose_points[v2]
            ix0 = int(math.floor(min(p0[0], p1[0], p2[0]) * self.inv_cell))
            iy0 = int(math.floor(min(p0[1], p1[1], p2[1]) * self.inv_cell))
            iz0 = int(math.floor(min(p0[2], p1[2], p2[2]) * self.inv_cell))
            ix1 = int(math.floor(max(p0[0], p1[0], p2[0]) * self.inv_cell))
            iy1 = int(math.floor(max(p0[1], p1[1], p2[1]) * self.inv_cell))
            iz1 = int(math.floor(max(p0[2], p1[2], p2[2]) * self.inv_cell))
            # 巨大三角形によるメモリ爆発を防ぐため最大 4 セル幅にクランプする
            if (ix1 - ix0) > 4:
                ix0 = ix1 = int(math.floor(((p0[0] + p1[0] + p2[0]) / 3.0) * self.inv_cell))
            if (iy1 - iy0) > 4:
                iy0 = iy1 = int(math.floor(((p0[1] + p1[1] + p2[1]) / 3.0) * self.inv_cell))
            if (iz1 - iz0) > 4:
                iz0 = iz1 = int(math.floor(((p0[2] + p1[2] + p2[2]) / 3.0) * self.inv_cell))
            for ix in range(ix0, ix1 + 1):
                for iy in range(iy0, iy1 + 1):
                    for iz in range(iz0, iz1 + 1):
                        key = (ix, iy, iz)
                        bucket = self.grid.get(key)
                        if bucket is None:
                            self.grid[key] = [tri_id]
                        else:
                            bucket.append(tri_id)

        try:
            self.accel_params = temp_mesh_fn.autoUniformGridParams()
        except Exception:
            self.accel_params = None

    def _collect_ray_candidate_tris(self, pt, normal_vec, max_dist):
        """法線方向（±n）へのレイキャストから交差フェース配下の三角形 ID 集合を返す。"""
        hit_tris = set()
        if normal_vec is None:
            return hit_tris
        src = om2.MFloatPoint(pt[0], pt[1], pt[2])
        for sign in (1.0, -1.0):
            ray_dir = om2.MFloatVector(
                normal_vec[0] * sign,
                normal_vec[1] * sign,
                normal_vec[2] * sign,
            )
            try:
                res = self.mesh_fn.allIntersections(
                    src,
                    ray_dir,
                    self.ray_space,
                    float(max_dist),
                    False,
                    accelParams=self.accel_params,
                )
                hit_faces = res[2] if res and len(res) >= 3 else []
                for fid in hit_faces:
                    for tid in self.face_tri_map.get(int(fid), ()):
                        hit_tris.add(tid)
            except Exception:
                pass
        return hit_tris

    def match_point(self, query_pt, query_normal=None):
        """法線整合性を優先して元サーフェス上の最適三角形・最近傍点・重心座標を返す。"""
        om_pt = om2.MPoint(query_pt[0], query_pt[1], query_pt[2])
        pom = self.intersector.getClosestPoint(om_pt)
        base_face = int(pom.face)
        base_local_tri = int(pom.triangle)
        tri_vids = self.mesh_fn.getPolygonTriangleVertices(base_face, base_local_tri)
        v0, v1, v2 = int(tri_vids[0]), int(tri_vids[1]), int(tri_vids[2])
        c_pt = (float(pom.point.x), float(pom.point.y), float(pom.point.z))
        _, base_bary, base_d2 = closest_point_on_triangle(
            query_pt, self.pose_points[v0], self.pose_points[v1], self.pose_points[v2]
        )
        base_dist = math.sqrt(base_d2)

        if query_normal is None:
            return (v0, v1, v2), c_pt, base_bary, False

        qn = vec_normalize(query_normal)
        base_tri_n = vec_normalize(
            vec_cross(
                vec_sub(self.pose_points[v1], self.pose_points[v0]),
                vec_sub(self.pose_points[v2], self.pose_points[v0]),
            )
        )
        # 最短候補がすでに表向き整合（dot > 0.15）であればそのまま採用して高速化する
        if vec_dot(qn, base_tri_n) > 0.15:
            return (v0, v1, v2), c_pt, base_bary, False

        # 最短候補の法線が逆向き（肘の内側等で反対側面に吸着した疑い）の場合は複数候補を評価する
        search_r = max(base_dist * 3.0, 0.06 * self.bbox_diag)
        span = max(1, min(3, int(math.ceil(search_r * self.inv_cell))))
        cx = int(math.floor(query_pt[0] * self.inv_cell))
        cy = int(math.floor(query_pt[1] * self.inv_cell))
        cz = int(math.floor(query_pt[2] * self.inv_cell))

        cand_tris = self._collect_ray_candidate_tris(query_pt, qn, search_r)
        for ox in range(-span, span + 1):
            for oy in range(-span, span + 1):
                for oz in range(-span, span + 1):
                    bucket = self.grid.get((cx + ox, cy + oy, cz + oz))
                    if bucket:
                        for tid in bucket:
                            cand_tris.add(tid)

        max_accept_dist = max(base_dist * 4.0, 0.15 * self.bbox_diag)
        max_accept_d2 = max_accept_dist * max_accept_dist
        best_aligned = None
        best_aligned_d2 = float("inf")

        for tid in cand_tris:
            tn = self.tri_normals[tid]
            if vec_dot(qn, tn) <= 0.05:
                continue
            tv0, tv1, tv2 = self.triangles[tid]
            q_pt, bary, d2 = closest_point_on_triangle(
                query_pt, self.pose_points[tv0], self.pose_points[tv1], self.pose_points[tv2]
            )
            if d2 <= max_accept_d2 and d2 < best_aligned_d2:
                best_aligned_d2 = d2
                best_aligned = ((tv0, tv1, tv2), q_pt, bary)

        if best_aligned is not None:
            return best_aligned[0], best_aligned[1], best_aligned[2], False

        # 全候補が法線不整合（薄板両面ポリゴン等）の場合は最短距離候補へフォールバックする
        return (v0, v1, v2), c_pt, base_bary, True

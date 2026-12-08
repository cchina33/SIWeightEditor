# -*- coding: utf-8 -*-
"""ウェイト無しボーンの調査・チェーン解析・0フレーム自動復帰・綺麗に開くスカート自動ウェイト計算コア。"""

import math
import re

from maya import cmds
import maya.api.OpenMaya as om2

try:
    import maya.api.OpenMayaAnim as oma2
except Exception:
    oma2 = None

from ... import common
from .. import rig_cleanup_helper


WEIGHT_EPSILON = 1e-5
DEFAULT_MAX_INFLUENCES = 3


def _dag_depth(dag_path):
    """DAG フルパスの階層深さを返す。"""
    return str(dag_path or "").count("|")


def _natural_sort_key(text):
    """英数字混在のボーン名を自然な数値順で並べ替えるソートキーを返す。"""
    parts = re.split(r"(\d+)", str(text or "").lower())
    key = []
    for part in parts:
        if part.isdigit():
            key.append((0, int(part), ""))
        else:
            key.append((1, 0, part))
    return key


def _vec_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vec_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _vec_scale(v, s):
    return (v[0] * s, v[1] * s, v[2] * s)


def _vec_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _vec_len(v):
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _vec_norm(v, fallback=(0.0, -1.0, 0.0)):
    length = _vec_len(v)
    if length <= 1e-9:
        return fallback
    inv = 1.0 / length
    return (v[0] * inv, v[1] * inv, v[2] * inv)


def _smoothstep(t):
    """0.0 ～ 1.0 の入力に対して滑らかな S 字補間値を返す。"""
    u = max(0.0, min(1.0, float(t)))
    return u * u * (3.0 - 2.0 * u)


def _closest_point_on_segment(pt, seg_a, seg_b):
    """点 pt から線分 seg_a -> seg_b 上の最近接点を求め、(距離, パラメータ t in [0,1], 最近接点) を返す。"""
    ab = _vec_sub(seg_b, seg_a)
    ab_len2 = _vec_dot(ab, ab)
    if ab_len2 <= 1e-12:
        diff = _vec_sub(pt, seg_a)
        return _vec_len(diff), 0.0, seg_a
    ap = _vec_sub(pt, seg_a)
    t = max(0.0, min(1.0, _vec_dot(ap, ab) / ab_len2))
    closest = _vec_add(seg_a, _vec_scale(ab, t))
    dist = _vec_len(_vec_sub(pt, closest))
    return dist, t, closest


def list_scene_polygon_meshes(exclude_hidden=True):
    """シーン内の可視ポリゴンメッシュ（トランスフォームフルパス）一覧を返す。"""
    shapes = cmds.ls(type="mesh", noIntermediate=True, long=True) or []
    seen = set()
    entries = []
    for sh in shapes:
        if not cmds.objExists(sh):
            continue
        parents = cmds.listRelatives(sh, parent=True, fullPath=True) or []
        if not parents:
            continue
        mesh_long = parents[0]
        if mesh_long in seen or not cmds.objExists(mesh_long):
            continue
        seen.add(mesh_long)
        shape_dag = rig_cleanup_helper._get_visible_mesh_dag_for_unweighted(mesh_long)
        if shape_dag is None:
            continue
        if exclude_hidden and not rig_cleanup_helper._is_dag_visible(mesh_long, shape_dag=shape_dag):
            continue
        try:
            vtx_cnt = int(om2.MFnMesh(shape_dag).numVertices)
        except Exception:
            vtx_cnt = 0
        if vtx_cnt <= 0:
            continue
        sc = rig_cleanup_helper._get_skin_cluster_for_mesh_bind(mesh_long)
        entries.append({
            "mesh_long": mesh_long,
            "mesh_short": mesh_long.split("|")[-1],
            "vertex_count": vtx_cnt,
            "skin_cluster": sc,
        })
    entries.sort(key=lambda e: _natural_sort_key(e["mesh_short"]))
    return entries


def _collect_joint_max_weights_for_meshes(target_meshes=None):
    """指定メッシュ群（未指定時はシーン全スキニング済みメッシュ）における各ジョイントの登録状態と最大ウェイトを集計する。"""
    if target_meshes:
        meshes = []
        seen_m = set()
        for m in target_meshes:
            if m and cmds.objExists(m):
                long_m = (cmds.ls(m, long=True) or [m])[0]
                if long_m not in seen_m:
                    seen_m.add(long_m)
                    meshes.append(long_m)
    else:
        meshes = [e["mesh_long"] for e in list_scene_polygon_meshes(exclude_hidden=False)]

    bound_joints = set()
    max_weight_by_joint = {}
    scanned_skin_count = 0

    for mesh_long in meshes:
        sc = rig_cleanup_helper._get_skin_cluster_for_mesh_bind(mesh_long)
        if not sc or not cmds.objExists(sc):
            continue
        shape_dag = rig_cleanup_helper._get_visible_mesh_dag_for_unweighted(mesh_long)
        if shape_dag is None:
            continue
        try:
            vtx_count = int(om2.MFnMesh(shape_dag).numVertices)
        except Exception:
            vtx_count = 0
        if vtx_count <= 0:
            continue

        scanned_skin_count += 1
        if oma2 is None:
            infs = cmds.ls(cmds.skinCluster(sc, q=True, inf=True) or [], type="joint", long=True) or []
            for j in infs:
                bound_joints.add(j)
                max_weight_by_joint.setdefault(j, 0.0)
            continue

        try:
            skin_sel = om2.MGlobal.getSelectionListByName(sc)
            skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
            inf_dags = skin_fn.influenceObjects()
            inf_count = len(inf_dags)
            if inf_count == 0:
                continue
            inf_paths = [inf_dags[i].fullPathName() for i in range(inf_count)]
            for jp in inf_paths:
                bound_joints.add(jp)
                max_weight_by_joint.setdefault(jp, 0.0)

            comp_fn = om2.MFnSingleIndexedComponent()
            vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
            comp_fn.setCompleteData(vtx_count)
            flat_w, _ = skin_fn.getWeights(shape_dag, vtx_comp)
            if len(flat_w) >= vtx_count * inf_count:
                for inf_idx, jp in enumerate(inf_paths):
                    local_max = max(flat_w[inf_idx::inf_count]) if vtx_count > 0 else 0.0
                    if local_max > max_weight_by_joint.get(jp, 0.0):
                        max_weight_by_joint[jp] = float(local_max)
        except Exception:
            infs = cmds.ls(cmds.skinCluster(sc, q=True, inf=True) or [], type="joint", long=True) or []
            for j in infs:
                bound_joints.add(j)
                max_weight_by_joint.setdefault(j, 0.0)

    return bound_joints, max_weight_by_joint, scanned_skin_count


def group_joint_chains(joints):
    """ジョイント一覧から親子関係を辿ってチェーン配列 [[root, child1, child2, ...], ...] を構築する。"""
    valid = []
    seen = set()
    for j in (joints or []):
        if not j or not cmds.objExists(j):
            continue
        long_j = (cmds.ls(j, type="joint", long=True) or [None])[0]
        if long_j and long_j not in seen:
            seen.add(long_j)
            valid.append(long_j)

    if not valid:
        return []

    valid_set = set(valid)
    children_map = {j: [] for j in valid}
    roots = []

    for j in valid:
        parents = cmds.listRelatives(j, parent=True, type="joint", fullPath=True) or []
        parent_in_set = parents[0] if (parents and parents[0] in valid_set) else None
        if parent_in_set is None:
            roots.append(j)
        else:
            children_map[parent_in_set].append(j)

    roots.sort(key=lambda p: _natural_sort_key(p.split("|")[-1]))
    for k in children_map:
        children_map[k].sort(key=lambda p: _natural_sort_key(p.split("|")[-1]))

    chains = []

    def _trace_chain(start_joint):
        chain = [start_joint]
        cur = start_joint
        while True:
            ch_list = children_map.get(cur) or []
            if len(ch_list) == 1:
                nxt = ch_list[0]
                chain.append(nxt)
                cur = nxt
            elif len(ch_list) > 1:
                # 分岐している場合は最初の枝を本チェーンとし、残りの枝は独立チェーンとして記録する
                nxt = ch_list[0]
                chain.append(nxt)
                for branch in ch_list[1:]:
                    _trace_chain(branch)
                cur = nxt
            else:
                break
        chains.append(chain)

    for root in roots:
        _trace_chain(root)

    chains.sort(key=lambda ch: _natural_sort_key(ch[0].split("|")[-1]))
    return chains


def find_unweighted_joints(
    target_meshes=None,
    include_unbound=True,
    include_zero_weight_bound=True,
    weight_eps=WEIGHT_EPSILON,
):
    """対象メッシュ（またはシーン全体）に対してウェイト値が無いジョイントを調査し、チェーン情報付きで返す。"""
    all_hierarchy = rig_cleanup_helper.list_scene_joints_hierarchy()
    if not all_hierarchy:
        return []

    bound_joints, max_weight_by_joint, _ = _collect_joint_max_weights_for_meshes(target_meshes=target_meshes)

    matched_entries = []
    for item in all_hierarchy:
        j_long = item["joint_long"]
        is_bound = j_long in bound_joints
        max_w = float(max_weight_by_joint.get(j_long, 0.0))

        if not is_bound:
            if not include_unbound:
                continue
            status = "unbound"
        elif max_w <= float(weight_eps):
            if not include_zero_weight_bound:
                continue
            status = "zero_weight"
        else:
            continue

        entry = dict(item)
        entry["status"] = status
        entry["max_weight"] = max_w
        matched_entries.append(entry)

    # 検出されたウェイト無しジョイント群の親子チェーンを解析してメタデータを付与する
    matched_paths = [e["joint_long"] for e in matched_entries]
    chains = group_joint_chains(matched_paths)
    chain_meta = {}
    for chain_idx, chain in enumerate(chains):
        root_short = chain[0].split("|")[-1]
        c_len = len(chain)
        for pos_idx, jp in enumerate(chain):
            chain_meta[jp] = {
                "chain_index": chain_idx,
                "chain_root": chain[0],
                "chain_root_short": root_short,
                "chain_step": pos_idx + 1,
                "chain_length": c_len,
            }

    for entry in matched_entries:
        meta = chain_meta.get(entry["joint_long"])
        if meta:
            entry.update(meta)
        else:
            entry["chain_index"] = -1
            entry["chain_root"] = entry["joint_long"]
            entry["chain_root_short"] = entry["joint_short"]
            entry["chain_step"] = 1
            entry["chain_length"] = 1

    return matched_entries


def _build_vertex_neighbors(mesh_fn):
    """OpenMaya MFnMesh から頂点隣接リスト（set の配列）を構築する。"""
    num_verts = int(mesh_fn.numVertices)
    neighbors = [set() for _ in range(num_verts)]
    poly_counts, poly_connects = mesh_fn.getVertices()
    offset = 0
    for cnt in poly_counts:
        c_int = int(cnt)
        ring = [int(poly_connects[offset + k]) for k in range(c_int)]
        for k in range(c_int):
            va = ring[k]
            vb = ring[(k + 1) % c_int]
            neighbors[va].add(vb)
            neighbors[vb].add(va)
        offset += c_int
    return neighbors


def _prune_and_normalize_weight_dict(weight_dict, max_influences):
    """ウェイト辞書を上位 max_influences 本に絞り込み、合計 1.0 へ正規化して返す。"""
    cleaned = {int(k): float(v) for k, v in (weight_dict or {}).items() if float(v) > WEIGHT_EPSILON}
    if not cleaned:
        return {}
    limit = max(1, int(max_influences))
    if len(cleaned) > limit:
        top_items = sorted(cleaned.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        cleaned = dict(top_items)
    total = sum(cleaned.values())
    if total <= 1e-12:
        return {}
    inv = 1.0 / total
    return {k: v * inv for k, v in cleaned.items()}


def _find_common_parent_joint(chains):
    """複数チェーンの付け根ジョイントに共通する親ジョイントがあればそのフルパスを返す。"""
    parent_counts = {}
    for ch in (chains or []):
        if not ch:
            continue
        parents = cmds.listRelatives(ch[0], parent=True, type="joint", fullPath=True) or []
        if parents:
            p = parents[0]
            parent_counts[p] = parent_counts.get(p, 0) + 1
    if not parent_counts:
        return None
    best_parent = max(parent_counts.items(), key=lambda kv: kv[1])[0]
    return best_parent


def _extract_selected_vertex_indices_for_mesh(mesh_long, num_verts):
    """現在のビューポート選択から指定メッシュの選択頂点インデックス一覧（昇順）を取得する。"""
    sel = cmds.ls(sl=True, long=True) or []
    if not sel:
        return []
    mesh_short = mesh_long.split("|")[-1]
    related_comps = []
    for item in sel:
        if "." not in item:
            continue
        base = item.split(".")[0]
        if base == mesh_long or base.split("|")[-1] == mesh_short:
            related_comps.append(item)
    if not related_comps:
        return []
    conv = cmds.polyListComponentConversion(related_comps, toVertex=True) or []
    expanded = cmds.filterExpand(conv, selectionMask=31, expand=True) or []
    indices = set()
    vtx_re = re.compile(r"\.vtx\[(\d+)\]$")
    for v_str in expanded:
        m = vtx_re.search(v_str)
        if m:
            vid = int(m.group(1))
            if 0 <= vid < num_verts:
                indices.add(vid)
    return sorted(indices)


def compute_skirt_chain_weights(
    vtx_positions,
    target_vids,
    chains,
    joint_pos_map,
    joint_to_inf_idx,
    max_influences=DEFAULT_MAX_INFLUENCES,
    smooth_iters=2,
    poly_neighbors=None,
    parent_inf_idx=None,
    parent_blend_enabled=False,
    circumferential_sharpness=2.2,
    vertical_blend_ratio=0.70,
):
    """スカートやリボン等の多段チェーンボーンが綺麗に開く滑らかなウェイト分布を計算して {vid: {inf_idx: w}} を返す。"""
    if not target_vids or not chains:
        return {}

    max_inf = max(1, int(max_influences))
    chain_infos = []
    root_pts = []
    tip_pts = []

    for ch in chains:
        pts = [joint_pos_map[j] for j in ch if j in joint_pos_map]
        inf_ids = [joint_to_inf_idx.get(j) for j in ch if j in joint_pos_map]
        if not pts or any(idx is None for idx in inf_ids):
            continue

        # 各ボーンの線分配列を構築（末端ボーンは前セグメント方向へ仮想延長して裾先端も安定追従させる）
        seg_lengths = []
        for k in range(len(pts) - 1):
            seg_lengths.append(_vec_len(_vec_sub(pts[k + 1], pts[k])))
        avg_seg_len = (sum(seg_lengths) / float(len(seg_lengths))) if seg_lengths else 10.0
        if avg_seg_len <= 1e-4:
            avg_seg_len = 10.0

        if len(pts) >= 2:
            last_dir = _vec_norm(_vec_sub(pts[-1], pts[-2]), fallback=(0.0, -1.0, 0.0))
            tip_ext_len = max(seg_lengths[-1], avg_seg_len) * 1.15
        else:
            last_dir = (0.0, -1.0, 0.0)
            tip_ext_len = avg_seg_len
        virtual_tip = _vec_add(pts[-1], _vec_scale(last_dir, tip_ext_len))

        poly_pts = list(pts) + [virtual_tip]
        segments = []
        for k in range(len(pts)):
            segments.append((poly_pts[k], poly_pts[k + 1]))

        mid_pt = pts[len(pts) // 2]
        root_pts.append(pts[0])
        tip_pts.append(virtual_tip)

        chain_infos.append({
            "joints": list(ch),
            "inf_ids": inf_ids,
            "points": pts,
            "virtual_tip": virtual_tip,
            "segments": segments,
            "avg_seg_len": avg_seg_len,
            "mid_pt": mid_pt,
        })

    if not chain_infos:
        return {}

    # チェーン群の中心軸（付け根重心 -> 先端重心）と各チェーンの水平外向きベクトルを求める
    n_chains = len(chain_infos)
    root_center = (
        sum(p[0] for p in root_pts) / float(n_chains),
        sum(p[1] for p in root_pts) / float(n_chains),
        sum(p[2] for p in root_pts) / float(n_chains),
    )
    tip_center = (
        sum(p[0] for p in tip_pts) / float(n_chains),
        sum(p[1] for p in tip_pts) / float(n_chains),
        sum(p[2] for p in tip_pts) / float(n_chains),
    )
    axis_vec = _vec_sub(tip_center, root_center)
    axis_down = _vec_norm(axis_vec, fallback=(0.0, -1.0, 0.0))

    # 3本以上のチェーンが円周状に配置されているか判定する
    radial_dirs = []
    radial_radii = []
    for info in chain_infos:
        rel = _vec_sub(info["mid_pt"], root_center)
        proj = _vec_dot(rel, axis_down)
        radial = _vec_sub(rel, _vec_scale(axis_down, proj))
        r_len = _vec_len(radial)
        radial_radii.append(r_len)
        radial_dirs.append(_vec_norm(radial, fallback=(1.0, 0.0, 0.0)))
        info["radial_dir"] = radial_dirs[-1]
        info["radial_len"] = r_len
        info["root_axis_h"] = _vec_dot(_vec_sub(info["points"][0], root_center), axis_down)

    is_ring_layout = (n_chains >= 3) and (max(radial_radii) > 1e-3)
    all_avg_seg = sum(c["avg_seg_len"] for c in chain_infos) / float(n_chains)
    # 隣接チェーン間の平均弦長から適切な距離スケールを自動算出する
    if is_ring_layout:
        avg_radius = sum(radial_radii) / float(n_chains)
        chord_est = max(1e-3, 2.0 * avg_radius * math.sin(math.pi / float(max(3, n_chains))))
        dist_sigma = max(all_avg_seg * 0.45, chord_est * 0.75)
    else:
        dist_sigma = max(1e-3, all_avg_seg * 0.85)
    inv_2sigma2 = 1.0 / (2.0 * dist_sigma * dist_sigma)
    sharpness = max(0.5, float(circumferential_sharpness))
    v_blend = max(0.05, min(1.0, float(vertical_blend_ratio)))

    raw_weights = {}
    for vid in target_vids:
        pt = vtx_positions[vid]
        rel_v = _vec_sub(pt, root_center)
        h_v = _vec_dot(rel_v, axis_down)
        rad_v = _vec_sub(rel_v, _vec_scale(axis_down, h_v))
        rad_v_len = _vec_len(rad_v)
        rad_v_dir = _vec_norm(rad_v, fallback=(0.0, 0.0, 0.0)) if rad_v_len > 1e-5 else None

        # 各チェーンに対する最近接線分距離・チェーン内連続パラメータ・周方向整合度を評価する
        chain_scores = []
        for c_idx, info in enumerate(chain_infos):
            best_dist = float("inf")
            best_u = 0.0
            for seg_i, (sa, sb) in enumerate(info["segments"]):
                d, t_seg, _ = _closest_point_on_segment(pt, sa, sb)
                if d < best_dist:
                    best_dist = d
                    best_u = float(seg_i) + t_seg

            # 距離スコア（ガウス減衰＋遠距離フォールバック用の逆二乗）
            dist_score = math.exp(-(best_dist * best_dist) * inv_2sigma2) + 1e-6 / (best_dist * best_dist + 1e-4)

            # 円周配置では反対側（90°超）のチェーンへのウェイト漏れを防ぐ
            ang_weight = 1.0
            if is_ring_layout and rad_v_dir is not None:
                cos_ang = _vec_dot(rad_v_dir, info["radial_dir"])
                if cos_ang <= 0.0:
                    ang_weight = 0.0
                else:
                    ang_weight = math.pow(cos_ang, sharpness)

            total_score = dist_score * ang_weight
            chain_scores.append((total_score, dist_score, c_idx, best_u, best_dist))

        # すべて角度重み 0 の場合（中心軸直上など）は純粋距離スコアでフォールバックする
        if max(s[0] for s in chain_scores) <= 1e-12:
            chain_scores = [(s[1], s[1], s[2], s[3], s[4]) for s in chain_scores]

        chain_scores.sort(key=lambda item: item[0], reverse=True)
        # 最大インフルエンス数 3 で縦横とも綺麗に滑らかになるよう、上位 2 チェーンを滑らかに補間する
        keep_chains = min(len(chain_scores), 2 if max_inf <= 4 else 3)
        selected_chains = chain_scores[:keep_chains]
        sum_chain_score = sum(item[0] for item in selected_chains)
        if sum_chain_score <= 1e-15:
            selected_chains = [(1.0, 1.0, chain_scores[0][2], chain_scores[0][3], chain_scores[0][4])]
            sum_chain_score = 1.0

        v_weights = {}
        for c_score, _d_score, c_idx, best_u, _best_d in selected_chains:
            cw = c_score / sum_chain_score
            if cw <= 1e-6:
                continue
            info = chain_infos[c_idx]
            inf_ids = info["inf_ids"]
            m_joints = len(inf_ids)

            if m_joints == 1:
                v_weights[inf_ids[0]] = v_weights.get(inf_ids[0], 0.0) + cw
                continue

            # 縦方向（付け根 0 -> 中段 1 -> 下段 2 -> 裾先端）を Smoothstep で滑らかに配分する
            # 各ジョイント k はセグメント k 上で中心位置を持ち、隣接ジョイントと滑らかに切り替わる
            if best_u <= 0.0:
                v_weights[inf_ids[0]] = v_weights.get(inf_ids[0], 0.0) + cw
            elif best_u >= float(m_joints - 1):
                # 最下段ジョイントから仮想先端までは最下段へ 100% 追従（裾が折れず綺麗に開く）
                v_weights[inf_ids[-1]] = v_weights.get(inf_ids[-1], 0.0) + cw
            else:
                k0 = int(math.floor(best_u))
                k0 = max(0, min(m_joints - 2, k0))
                local_t = best_u - float(k0)
                # ブレンド帯域幅に応じて中心付近で滑らかに S 字遷移させる
                half_w = 0.5 * v_blend
                lo = 0.5 - half_w
                hi = 0.5 + half_w
                if local_t <= lo:
                    blend_next = 0.0
                elif local_t >= hi:
                    blend_next = 1.0
                else:
                    blend_next = _smoothstep((local_t - lo) / max(1e-6, hi - lo))
                w0 = cw * (1.0 - blend_next)
                w1 = cw * blend_next
                if w0 > 1e-6:
                    v_weights[inf_ids[k0]] = v_weights.get(inf_ids[k0], 0.0) + w0
                if w1 > 1e-6:
                    v_weights[inf_ids[k0 + 1]] = v_weights.get(inf_ids[k0 + 1], 0.0) + w1

        # 付け根より上にある頂点を親ボーン（腰等）へ滑らかにブレンドするオプション
        if parent_blend_enabled and parent_inf_idx is not None:
            top_chain = chain_infos[selected_chains[0][2]]
            above_dist = top_chain["root_axis_h"] - h_v
            if above_dist > 0.0:
                blend_span = max(1e-3, top_chain["avg_seg_len"] * 0.75)
                p_ratio = _smoothstep(min(1.0, above_dist / blend_span))
                if p_ratio > 1e-5:
                    remain = 1.0 - p_ratio
                    scaled = {k: v * remain for k, v in v_weights.items()}
                    scaled[parent_inf_idx] = scaled.get(parent_inf_idx, 0.0) + p_ratio
                    v_weights = scaled

        raw_weights[vid] = _prune_and_normalize_weight_dict(v_weights, max_inf)

    # トポロジーベースのラプラシアンスムースで隣接頂点間のグラデーションをさらに整える
    iters = max(0, int(smooth_iters))
    if iters > 0 and poly_neighbors is not None:
        target_set = set(target_vids)
        for _ in range(iters):
            next_weights = {}
            for vid in target_vids:
                nbs = [nb for nb in poly_neighbors[vid] if nb in target_set]
                if not nbs:
                    next_weights[vid] = raw_weights[vid]
                    continue
                acc = {}
                # 自身 0.5 + 隣接平均 0.5 の安定スムース
                for k, v in raw_weights[vid].items():
                    acc[k] = acc.get(k, 0.0) + v * 0.5
                nb_coeff = 0.5 / float(len(nbs))
                for nb in nbs:
                    for k, v in raw_weights[nb].items():
                        acc[k] = acc.get(k, 0.0) + v * nb_coeff
                next_weights[vid] = _prune_and_normalize_weight_dict(acc, max_inf)
            raw_weights = next_weights

    return raw_weights


def _compute_proximity_weights_for_targets(
    vtx_positions,
    target_vids,
    joint_paths,
    joint_pos_map,
    joint_to_inf_idx,
    max_influences=DEFAULT_MAX_INFLUENCES,
):
    """通常の距離逆二乗による近傍ウェイト分布を計算して {vid: {inf_idx: w}} を返す。"""
    entries = []
    for jp in joint_paths:
        idx = joint_to_inf_idx.get(jp)
        pos = joint_pos_map.get(jp)
        if idx is not None and pos is not None:
            entries.append((idx, pos))
    if not entries:
        return {}

    max_inf = max(1, int(max_influences))
    result = {}
    for vid in target_vids:
        pt = vtx_positions[vid]
        scored = []
        for idx, jp in entries:
            dx = pt[0] - jp[0]
            dy = pt[1] - jp[1]
            dz = pt[2] - jp[2]
            scored.append((dx * dx + dy * dy + dz * dz, idx))
        scored.sort(key=lambda item: item[0])
        top_k = scored[: min(max_inf, len(scored))]
        if top_k[0][0] < 1e-10:
            w_dict = {top_k[0][1]: 1.0}
        else:
            w_dict = {idx: 1.0 / (d2 + 1e-5) for d2, idx in top_k}
        result[vid] = _prune_and_normalize_weight_dict(w_dict, max_inf)
    return result


def _compute_proximity_mask_ratios(vtx_positions, chains, joint_pos_map, radius_scale=1.65):
    """近傍自動保護モード用：各頂点がチェーン群からどれだけ近いかのブレンド係数（0.0 ～ 1.0）を算出する。"""
    segments = []
    seg_lens = []
    for ch in chains:
        pts = [joint_pos_map[j] for j in ch if j in joint_pos_map]
        if not pts:
            continue
        for k in range(len(pts) - 1):
            segments.append((pts[k], pts[k + 1]))
            seg_lens.append(_vec_len(_vec_sub(pts[k + 1], pts[k])))
        if len(pts) >= 2:
            last_dir = _vec_norm(_vec_sub(pts[-1], pts[-2]), fallback=(0.0, -1.0, 0.0))
            ext = max(seg_lens[-1], 1.0) * 1.15
            segments.append((pts[-1], _vec_add(pts[-1], _vec_scale(last_dir, ext))))
        else:
            segments.append((pts[0], pts[0]))
            seg_lens.append(10.0)
    if not segments:
        return {}

    avg_len = (sum(seg_lens) / float(len(seg_lens))) if seg_lens else 10.0
    if avg_len <= 1e-4:
        avg_len = 10.0
    inner_r = avg_len * 0.75 * float(radius_scale)
    outer_r = avg_len * 1.45 * float(radius_scale)

    ratios = {}
    for vid, pt in enumerate(vtx_positions):
        min_d = float("inf")
        for sa, sb in segments:
            d, _, _ = _closest_point_on_segment(pt, sa, sb)
            if d < min_d:
                min_d = d
        if min_d <= inner_r:
            ratios[vid] = 1.0
        elif min_d < outer_r:
            t = (outer_r - min_d) / max(1e-6, outer_r - inner_r)
            ratios[vid] = _smoothstep(t)
    return ratios


def _apply_safe_weight_hammer(weight_map, target_vids, poly_neighbors, max_influences, allowed_inf_set=None):
    """対象頂点群に対して周囲隣接頂点との段差・飛び値を均す安全なウェイトハンマー整形を適用する（無関係ボーン混入なし・最大インフルエンス厳守）。"""
    if not weight_map or not target_vids or poly_neighbors is None:
        return weight_map

    max_inf = max(1, int(max_influences))
    target_set = set(target_vids)
    result = dict(weight_map)

    for vid in target_vids:
        cur_w = weight_map.get(vid)
        if not cur_w:
            continue
        nbs = [nb for nb in poly_neighbors[vid] if nb in target_set and nb in weight_map]
        if not nbs:
            continue

        # 隣接頂点の平均ウェイト分布を算出する
        nb_avg = {}
        inv_n = 1.0 / float(len(nbs))
        for nb in nbs:
            for k, v in weight_map[nb].items():
                if allowed_inf_set is not None and k not in allowed_inf_set:
                    continue
                nb_avg[k] = nb_avg.get(k, 0.0) + float(v) * inv_n
        if not nb_avg:
            continue

        # 現在頂点と隣接平均との L1 乖離度を測り、乖離が大きい頂点ほど強く周囲平均へ引き寄せる
        all_keys = set(cur_w.keys()) | set(nb_avg.keys())
        l1_diff = sum(abs(cur_w.get(k, 0.0) - nb_avg.get(k, 0.0)) for k in all_keys)
        if l1_diff > 0.35:
            # 飛び値・段差頂点は周囲平均へ強くハンマー整形する
            hammer_blend = 0.85
        elif l1_diff > 0.12:
            # 軽い段差は滑らかに馴染ませる
            hammer_blend = 0.45
        else:
            continue

        merged = {}
        for k in all_keys:
            if allowed_inf_set is not None and k not in allowed_inf_set:
                continue
            val = cur_w.get(k, 0.0) * (1.0 - hammer_blend) + nb_avg.get(k, 0.0) * hammer_blend
            if val > WEIGHT_EPSILON:
                merged[k] = val
        pruned = _prune_and_normalize_weight_dict(merged, max_inf)
        if pruned:
            result[vid] = pruned

    return result


def bind_and_assign_unweighted_joints(
    target_joints,
    target_meshes,
    assign_mode="skirt_chain",
    scope_mode="whole_mesh",
    max_influences=DEFAULT_MAX_INFLUENCES,
    smooth_iters=2,
    apply_weight_hammer=True,
    blend_parent_joint=False,
    unlock_influences=True,
    restore_original_frame=True,
):
    """必ず 0 フレームへ戻してから、選択したウェイト無しボーン群を対象メッシュへバインド＆自動ウェイト割り当てする。"""
    joints = []
    seen_j = set()
    for j in (target_joints or []):
        if not j or not cmds.objExists(j):
            continue
        long_j = (cmds.ls(j, type="joint", long=True) or [None])[0]
        if long_j and long_j not in seen_j:
            seen_j.add(long_j)
            joints.append(long_j)
    if not joints:
        raise RuntimeError(u"割り当て対象のジョイントが選択されていません。")

    meshes = []
    seen_m = set()
    for m in (target_meshes or []):
        if not m or not cmds.objExists(m):
            continue
        long_m = (cmds.ls(m, long=True) or [None])[0]
        if long_m and long_m not in seen_m:
            seen_m.add(long_m)
            meshes.append(long_m)
    if not meshes:
        raise RuntimeError(u"割り当て先のメッシュが指定されていません。")

    max_inf = max(1, min(8, int(max_influences)))
    chains = group_joint_chains(joints)
    common_parent_joint = _find_common_parent_joint(chains) if blend_parent_joint else None

    orig_frame = float(cmds.currentTime(query=True))
    orig_sel = cmds.ls(sl=True, long=True) or []
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    # 選択頂点・フェースのみモード用に、0F 移動・選択変更前に選択頂点インデックスをメッシュごとに確保する
    selected_vids_by_mesh = {}
    if scope_mode == "selected_components":
        for mesh_long in meshes:
            shape_dag = rig_cleanup_helper._get_visible_mesh_dag_for_unweighted(mesh_long)
            if shape_dag is None:
                continue
            v_cnt = int(om2.MFnMesh(shape_dag).numVertices)
            selected_vids_by_mesh[mesh_long] = _extract_selected_vertex_indices_for_mesh(mesh_long, v_cnt)

    report = {
        "orig_frame": orig_frame,
        "executed_frame": 0.0,
        "max_influences": max_inf,
        "assign_mode": assign_mode,
        "scope_mode": scope_mode,
        "chain_count": len(chains),
        "chains": chains,
        "joint_count": len(joints),
        "parent_blend_joint": common_parent_joint,
        "newly_bound_meshes": [],
        "updated_meshes": [],
        "added_influences": [],
        "weighted_vertices": 0,
        "mesh_summaries": [],
    }

    try:
        # 実行時は必ず 0 フレーム（バインドポーズ基準）へ戻してから処理する
        if abs(orig_frame - 0.0) > 1e-6:
            cmds.currentTime(0.0, edit=True)
        report["executed_frame"] = float(cmds.currentTime(query=True))

        # 0 フレーム時点での全ジョイントのワールド座標を取得する
        joint_pos_map = {}
        all_pos_joints = list(joints)
        if common_parent_joint and common_parent_joint not in seen_j:
            all_pos_joints.append(common_parent_joint)
        for jnt in all_pos_joints:
            try:
                p = cmds.xform(jnt, query=True, worldSpace=True, translation=True)
                joint_pos_map[jnt] = (float(p[0]), float(p[1]), float(p[2]))
            except Exception:
                joint_pos_map[jnt] = (0.0, 0.0, 0.0)

        for mesh_long in meshes:
            shape_dag = rig_cleanup_helper._get_visible_mesh_dag_for_unweighted(mesh_long)
            if shape_dag is None:
                continue
            mesh_fn = om2.MFnMesh(shape_dag)
            num_verts = int(mesh_fn.numVertices)
            if num_verts <= 0:
                continue

            if scope_mode == "selected_components":
                target_vids = selected_vids_by_mesh.get(mesh_long) or []
                if not target_vids:
                    continue
            else:
                target_vids = list(range(num_verts))

            bind_joints = list(joints)
            if common_parent_joint and common_parent_joint not in seen_j:
                bind_joints.append(common_parent_joint)

            sc = rig_cleanup_helper._get_skin_cluster_for_mesh_bind(mesh_long)
            was_unbound = not bool(sc)

            if was_unbound:
                # 親子メッシュ巻き込み防止のため一時退避して新規スキンクラスタを作成する
                for sh in (cmds.listRelatives(mesh_long, shapes=True, fullPath=True, type="mesh") or []):
                    try:
                        if cmds.getAttr(sh + ".intermediateObject"):
                            if not (cmds.listConnections(sh, source=True, destination=True) or []):
                                cmds.delete(sh)
                    except Exception:
                        pass
                dummy = common.TemporaryReparent().main(mode="create")
                try:
                    common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="cut")
                    sc_list = cmds.skinCluster(
                        bind_joints,
                        mesh_long,
                        toSelectedBones=True,
                        bindMethod=0,
                        normalizeWeights=1,
                        maximumInfluences=max_inf,
                        obeyMaxInfluences=True,
                    )
                    sc = sc_list[0] if sc_list else None
                finally:
                    try:
                        common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="parent")
                    except Exception:
                        pass
                    try:
                        common.TemporaryReparent().main(dummyParent=dummy, mode="delete")
                    except Exception:
                        pass
                verified_sc = rig_cleanup_helper._get_skin_cluster_for_mesh_bind(mesh_long)
                if not verified_sc:
                    raise RuntimeError(u"スキンクラスタ作成の確認に失敗しました: {0}".format(mesh_long))
                sc = verified_sc
                report["newly_bound_meshes"].append(mesh_long)
                report["added_influences"].extend(bind_joints)
            else:
                existing_infs = cmds.ls(cmds.skinCluster(sc, query=True, influence=True) or [], long=True) or []
                existing_set = set(existing_infs)
                missing = [j for j in bind_joints if j not in existing_set]
                if missing:
                    cmds.skinCluster(
                        sc,
                        edit=True,
                        addInfluence=missing,
                        lockWeights=True,
                        useGeometry=False,
                        weight=0.0,
                        polySmoothness=0.0,
                    )
                    report["added_influences"].extend(missing)
                report["updated_meshes"].append(mesh_long)

            # 最大インフルエンス数設定をスキンクラスタ側にも反映する
            try:
                if cmds.getAttr(sc + ".maxInfluences", settable=True):
                    cmds.setAttr(sc + ".maxInfluences", max_inf)
            except Exception:
                pass

            if unlock_influences:
                for jnt in bind_joints:
                    attr = jnt + ".liw"
                    if cmds.objExists(attr):
                        try:
                            if cmds.getAttr(attr, settable=True):
                                cmds.setAttr(attr, False)
                        except Exception:
                            pass

            if assign_mode == "add_zero_only" or oma2 is None:
                report["mesh_summaries"].append({
                    "mesh_short": mesh_long.split("|")[-1],
                    "weighted_vtx": 0,
                    "total_vtx": num_verts,
                })
                continue

            # OpenMaya API 2.0 で現在ウェイト・頂点座標・インフルエンス索引を取得する
            shape_dag = rig_cleanup_helper._get_visible_mesh_dag_for_unweighted(mesh_long)
            mesh_fn = om2.MFnMesh(shape_dag)
            skin_sel = om2.MGlobal.getSelectionListByName(sc)
            skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
            inf_dags = skin_fn.influenceObjects()
            inf_count = len(inf_dags)
            if inf_count == 0:
                continue

            joint_to_inf_idx = {}
            for idx in range(inf_count):
                fp = inf_dags[idx].fullPathName()
                joint_to_inf_idx[fp] = idx
                joint_to_inf_idx[fp.split("|")[-1]] = idx

            def _resolve_inf_idx(jp):
                if not jp:
                    return None
                idx = joint_to_inf_idx.get(jp)
                if idx is None:
                    idx = joint_to_inf_idx.get(jp.split("|")[-1])
                return idx

            resolved_map = {}
            for jp in bind_joints:
                r_idx = _resolve_inf_idx(jp)
                if r_idx is not None:
                    resolved_map[jp] = r_idx

            parent_inf_idx = _resolve_inf_idx(common_parent_joint) if common_parent_joint else None

            om_pts = mesh_fn.getPoints(om2.MSpace.kWorld)
            vtx_positions = [(float(p.x), float(p.y), float(p.z)) for p in om_pts]

            comp_fn = om2.MFnSingleIndexedComponent()
            all_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
            comp_fn.setCompleteData(num_verts)
            org_flat, _ = skin_fn.getWeights(shape_dag, all_comp)
            org_weights = [
                [float(org_flat[v * inf_count + c]) for c in range(inf_count)]
                for v in range(num_verts)
            ]

            prox_ratios = None
            if scope_mode == "proximity_auto" and (not was_unbound):
                prox_ratios = _compute_proximity_mask_ratios(vtx_positions, chains, joint_pos_map)
                target_vids = sorted(prox_ratios.keys())
                if not target_vids:
                    report["mesh_summaries"].append({
                        "mesh_short": mesh_long.split("|")[-1],
                        "weighted_vtx": 0,
                        "total_vtx": num_verts,
                    })
                    continue

            poly_neighbors = _build_vertex_neighbors(mesh_fn) if (smooth_iters > 0 or apply_weight_hammer) else None
            allowed_inf_set = set(resolved_map.values())
            if blend_parent_joint and parent_inf_idx is not None:
                allowed_inf_set.add(parent_inf_idx)

            if assign_mode == "skirt_chain":
                computed_map = compute_skirt_chain_weights(
                    vtx_positions=vtx_positions,
                    target_vids=target_vids,
                    chains=chains,
                    joint_pos_map=joint_pos_map,
                    joint_to_inf_idx=resolved_map,
                    max_influences=max_inf,
                    smooth_iters=smooth_iters,
                    poly_neighbors=poly_neighbors,
                    parent_inf_idx=parent_inf_idx,
                    parent_blend_enabled=bool(blend_parent_joint and parent_inf_idx is not None),
                )
            elif assign_mode == "rigid_single":
                first_idx = resolved_map.get(joints[0])
                computed_map = {vid: {first_idx: 1.0} for vid in target_vids} if first_idx is not None else {}
            else:
                computed_map = _compute_proximity_weights_for_targets(
                    vtx_positions=vtx_positions,
                    target_vids=target_vids,
                    joint_paths=joints,
                    joint_pos_map=joint_pos_map,
                    joint_to_inf_idx=resolved_map,
                    max_influences=max_inf,
                )
                # 汎用近傍モードでも指定回数のトポロジースムースを適用する
                if smooth_iters > 0 and poly_neighbors is not None and computed_map:
                    target_set_p = set(target_vids)
                    for _ in range(max(0, int(smooth_iters))):
                        nxt_map = {}
                        for vid in target_vids:
                            cur_d = computed_map.get(vid)
                            if not cur_d:
                                continue
                            nbs = [nb for nb in poly_neighbors[vid] if nb in target_set_p and nb in computed_map]
                            if not nbs:
                                nxt_map[vid] = cur_d
                                continue
                            acc = {}
                            for k, v in cur_d.items():
                                acc[k] = acc.get(k, 0.0) + v * 0.5
                            c_nb = 0.5 / float(len(nbs))
                            for nb in nbs:
                                for k, v in computed_map[nb].items():
                                    acc[k] = acc.get(k, 0.0) + v * c_nb
                            nxt_map[vid] = _prune_and_normalize_weight_dict(acc, max_inf)
                        computed_map = nxt_map

            # 仕上げウェイトハンマー（対象頂点・対象ボーン限定＆最大インフルエンス数厳守で飛び値・段差を均す）
            if apply_weight_hammer and assign_mode != "rigid_single" and poly_neighbors is not None and computed_map:
                computed_map = _apply_safe_weight_hammer(
                    computed_map,
                    target_vids=target_vids,
                    poly_neighbors=poly_neighbors,
                    max_influences=max_inf,
                    allowed_inf_set=allowed_inf_set,
                )

            changed_vids = []
            new_rows = []
            org_rows = []
            for vid in target_vids:
                w_dict = computed_map.get(vid)
                if not w_dict:
                    continue
                org_row = org_weights[vid]
                if prox_ratios is not None:
                    alpha = float(prox_ratios.get(vid, 0.0))
                    if alpha <= 1e-5:
                        continue
                    blended = {}
                    for c_i, ow in enumerate(org_row):
                        if ow > WEIGHT_EPSILON:
                            blended[c_i] = blended.get(c_i, 0.0) + ow * (1.0 - alpha)
                    for c_i, nw in w_dict.items():
                        blended[c_i] = blended.get(c_i, 0.0) + nw * alpha
                    w_dict = _prune_and_normalize_weight_dict(blended, max_inf)
                else:
                    w_dict = _prune_and_normalize_weight_dict(w_dict, max_inf)

                new_row = [0.0] * inf_count
                for c_i, val in w_dict.items():
                    if 0 <= c_i < inf_count:
                        new_row[c_i] = float(val)

                changed_vids.append(vid)
                new_rows.append(new_row)
                org_rows.append(list(org_row))

            if changed_vids:
                rig_cleanup_helper._apply_vertex_weights_undoable(
                    mesh_long,
                    skin_fn,
                    changed_vids,
                    new_rows,
                    org_rows,
                    inf_count,
                )
                try:
                    cmds.dgdirty(mesh_long)
                except Exception:
                    pass
                report["weighted_vertices"] += len(changed_vids)

            report["mesh_summaries"].append({
                "mesh_short": mesh_long.split("|")[-1],
                "weighted_vtx": len(changed_vids),
                "total_vtx": num_verts,
            })

        if scope_mode == "selected_components" and report["weighted_vertices"] == 0 and assign_mode != "add_zero_only":
            raise RuntimeError(u"対象メッシュ上に選択中の頂点・エッジ・フェースが見つかりませんでした。")

        if restore_original_frame and abs(orig_frame - 0.0) > 1e-6:
            try:
                cmds.currentTime(orig_frame, edit=True)
            except Exception:
                pass
    finally:
        if prev_autokey is True:
            try:
                cmds.autoKeyframe(state=True)
            except Exception:
                pass
        if orig_sel:
            existing_sel = [n for n in orig_sel if cmds.objExists(n)]
            if existing_sel:
                try:
                    cmds.select(existing_sel, replace=True)
                except Exception:
                    pass

    return report

# -*- coding: utf-8 -*-
"""スケルトングラフ解析とクリップボード用ボーン自動対応推論。"""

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

from .mirror_copy_ops import build_hybrid_mirror_joint_map
from .surface_sampler import _collect_full_skeleton_joints_from_seeds, _dist_sq


def _detect_common_char_prefix(joint_names):
    """ジョイント短縮名一覧から共通するキャラ名接頭辞（例: 'mia_' や 'char:'）を検出する。"""
    shorts = [str(j).split("|")[-1] for j in (joint_names or []) if j]
    if len(shorts) < 2:
        return ""

    # ネームスペース付きが過半数ならネームスペースを優先する
    ns_counts = defaultdict(int)
    for sn in shorts:
        if ":" in sn:
            ns_counts[sn.rsplit(":", 1)[0] + ":"] += 1
    if ns_counts:
        top_ns, cnt = max(ns_counts.items(), key=lambda item: item[1])
        if cnt >= max(2, int(len(shorts) * 0.5)):
            return top_ns

    # 先頭の 'キャラ名_' トークンが過半数のジョイントで共通しているかを調べる
    pfx_counts = defaultdict(int)
    for sn in shorts:
        bare = sn.rsplit(":", 1)[-1]
        if "_" in bare:
            head = bare.split("_", 1)[0]
            # L_ / R_ 等の左右記号自体はキャラ名接頭辞とみなさない
            if head and head.lower() not in ("l", "r", "c", "left", "right", "center", "jnt", "bn", "joint"):
                pfx_counts[head + "_"] += 1
    if pfx_counts:
        top_pfx, cnt = max(pfx_counts.items(), key=lambda item: item[1])
        if cnt >= max(2, int(len(shorts) * 0.5)):
            return top_pfx
    return ""

def _strip_char_prefix(short_name, prefix=""):
    """短縮名からネームスペースおよびキャラ名接頭辞を剥がした部位名部分を返す。"""
    sn = str(short_name).split("|")[-1]
    if prefix and sn.startswith(prefix):
        return sn[len(prefix):]
    if ":" in sn:
        return sn.rsplit(":", 1)[-1]
    return sn

def _point_to_segment_dist_sq(pt, seg_a, seg_b):
    """3D 点 pt から線分 (seg_a -> seg_b) 上の最近傍点までの距離の二乗を返す。"""
    vx = seg_b[0] - seg_a[0]
    vy = seg_b[1] - seg_a[1]
    vz = seg_b[2] - seg_a[2]
    wx = pt[0] - seg_a[0]
    wy = pt[1] - seg_a[1]
    wz = pt[2] - seg_a[2]
    seg_len_sq = vx * vx + vy * vy + vz * vz
    if seg_len_sq <= 1e-12:
        return wx * wx + wy * wy + wz * wz
    t = (wx * vx + wy * vy + wz * vz) / seg_len_sq
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    qx = seg_a[0] + t * vx
    qy = seg_a[1] + t * vy
    qz = seg_a[2] + t * vz
    return _dist_sq(pt, (qx, qy, qz))

def _collect_skeleton_graph(joints):
    """ジョイント一覧からワールド座標・親子関係・線分・葉判定をまとめたグラフ辞書を構築する。"""
    unique_j = []
    seen = set()
    for j in (joints or []):
        if j and cmds.objExists(j) and cmds.nodeType(j) == "joint":
            lj = (cmds.ls(j, long=True) or [j])[0]
            if lj not in seen:
                seen.add(lj)
                unique_j.append(lj)

    j_set = set(unique_j)
    pos_map = {}
    parent_map = {}
    children_map = {j: [] for j in unique_j}

    for j in unique_j:
        try:
            p = cmds.xform(j, q=True, ws=True, t=True)
            pos_map[j] = (float(p[0]), float(p[1]), float(p[2]))
        except Exception:
            pos_map[j] = (0.0, 0.0, 0.0)
        parents = cmds.listRelatives(j, parent=True, type="joint", fullPath=True) or []
        p_jnt = parents[0] if (parents and parents[0] in j_set) else None
        parent_map[j] = p_jnt
        if p_jnt is not None:
            children_map[p_jnt].append(j)

    # 子が 1 本のボーンはその子へ、分岐ハブや末端は点または親からの延長を仮想先端とする
    tip_map = {}
    seg_map = {}
    for j in unique_j:
        pj = pos_map[j]
        ch = children_map[j]
        if len(ch) == 1:
            tip = pos_map[ch[0]]
            tip_map[j] = tip
            seg_map[j] = (pj, tip)
        elif len(ch) > 1:
            # 複数子を持つ分岐ハブ（例: LeftHand）は子平均を向き参考にしつつ、距離判定は関節点を使う
            avg_x = sum(pos_map[c][0] for c in ch) / float(len(ch))
            avg_y = sum(pos_map[c][1] for c in ch) / float(len(ch))
            avg_z = sum(pos_map[c][2] for c in ch) / float(len(ch))
            tip_map[j] = (avg_x, avg_y, avg_z)
            seg_map[j] = (pj, pj)
        else:
            par = parent_map[j]
            if par is not None:
                pp = pos_map[par]
                tip_map[j] = (
                    pj[0] + (pj[0] - pp[0]) * 0.5,
                    pj[1] + (pj[1] - pp[1]) * 0.5,
                    pj[2] + (pj[2] - pp[2]) * 0.5,
                )
            else:
                tip_map[j] = pj
            seg_map[j] = (pj, pj)

    return {
        "joints": unique_j,
        "pos": pos_map,
        "parent": parent_map,
        "children": children_map,
        "tip": tip_map,
        "segment": seg_map,
        "char_prefix": _detect_common_char_prefix(unique_j),
    }

def _extract_active_joint_chains(active_joints, joint_meta):
    """保存した使用ジョイント群から親子連続チェーンを抽出し、長さ・ウェイト合計降順で返す。"""
    active_set = set(active_joints)
    in_parent = {}
    in_children = defaultdict(list)
    for j in active_joints:
        p = (joint_meta.get(j) or {}).get("parent")
        if p in active_set:
            in_parent[j] = p
            in_children[p].append(j)
        else:
            in_parent[j] = None

    roots = [j for j in active_joints if in_parent[j] is None]
    paths = []

    def _dfs(node, cur_path):
        kids = in_children.get(node) or []
        if not kids:
            paths.append(list(cur_path))
            return
        for k in kids:
            cur_path.append(k)
            _dfs(k, cur_path)
            cur_path.pop()

    for r in roots:
        _dfs(r, [r])

    def _path_score(path):
        w_sum = sum(float((joint_meta.get(j) or {}).get("avg_weight", 0.0)) for j in path)
        return (len(path), w_sum)

    paths.sort(key=_path_score, reverse=True)
    return paths

def _enumerate_skeleton_paths_of_length(skel_graph, length):
    """スケルトングラフから指定長さの親子連続ジョイントパスをすべて列挙する。"""
    if length <= 0:
        return []
    joints = skel_graph["joints"]
    if length == 1:
        return [[j] for j in joints]

    children_map = skel_graph["children"]
    result = []

    def _walk(node, cur):
        if len(cur) == length:
            result.append(list(cur))
            return
        for ch in children_map.get(node, ()):
            cur.append(ch)
            _walk(ch, cur)
            cur.pop()

    for j in joints:
        _walk(j, [j])
    return result

def _extract_name_diff_rule(src_short, dst_short):
    """2 つのジョイント短縮名から共通前後を除いた最小置換ルール (old_sub, new_sub) を抽出する。"""
    if not src_short or not dst_short or src_short == dst_short:
        return None
    s_len = len(src_short)
    d_len = len(dst_short)
    pfx = 0
    while pfx < s_len and pfx < d_len and src_short[pfx] == dst_short[pfx]:
        pfx += 1
    sfx = 0
    while (
        sfx < (s_len - pfx)
        and sfx < (d_len - pfx)
        and src_short[s_len - 1 - sfx] == dst_short[d_len - 1 - sfx]
    ):
        sfx += 1
    old_sub = src_short[pfx : s_len - sfx]
    new_sub = dst_short[pfx : d_len - sfx]
    if not old_sub:
        return None
    return (old_sub, new_sub)

def _find_joint_by_short_name(short_name, candidate_joints):
    """短縮名（厳密一致またはネームスペース除去後）に該当するジョイントフルパスを返す。"""
    if not short_name:
        return None
    bare_target = short_name.rsplit(":", 1)[-1]
    exact = None
    bare_hit = None
    for j in candidate_joints:
        sn = j.split("|")[-1]
        if sn == short_name:
            exact = j
            break
        if bare_hit is None and sn.rsplit(":", 1)[-1] == bare_target:
            bare_hit = j
    return exact or bare_hit

def infer_joint_remap_from_anchor(src_joints, anchor_src, anchor_dst, dst_skeleton_joints, src_joint_meta=None):
    """1 組の基準ペア（例: mia_LeftHandIndex1 -> mia_LeftHandMiddle1）から他のボーン対応も一括推論する。"""
    dst_joints = list(dst_skeleton_joints or [])
    if not dst_joints:
        dst_joints = cmds.ls(type="joint", long=True) or []
    dst_graph = _collect_skeleton_graph(dst_joints)
    dst_all = dst_graph["joints"]
    dst_set = set(dst_all)

    src_prefix = _detect_common_char_prefix(src_joints)
    dst_prefix = dst_graph["char_prefix"]

    resolved = {}
    if anchor_src in src_joints and anchor_dst in dst_set:
        resolved[anchor_src] = anchor_dst

    # 基準ボーンから子孫・親階層を辿って同深度のジョイントを連鎖対応付ける
    src_parent_map = {}
    src_children_map = defaultdict(list)
    for j in src_joints:
        p = None
        if src_joint_meta and j in src_joint_meta:
            p = src_joint_meta[j].get("parent")
        elif cmds.objExists(j):
            ps = cmds.listRelatives(j, parent=True, type="joint", fullPath=True) or []
            p = ps[0] if ps else None
        src_parent_map[j] = p
        if p:
            src_children_map[p].append(j)

    # 下方向（子・孫・曾孫）の連鎖対応
    queue = [(anchor_src, anchor_dst)]
    visited_src = {anchor_src}
    while queue:
        cur_s, cur_d = queue.pop(0)
        s_kids = [k for k in src_children_map.get(cur_s, ()) if k not in visited_src]
        d_kids = list(dst_graph["children"].get(cur_d, ()))
        if len(s_kids) == 1 and len(d_kids) == 1:
            resolved[s_kids[0]] = d_kids[0]
            visited_src.add(s_kids[0])
            queue.append((s_kids[0], d_kids[0]))
        elif s_kids and d_kids:
            # 複数子がある場合は名前差分ルールで一致する子を優先する
            diff_rule = _extract_name_diff_rule(cur_s.split("|")[-1], cur_d.split("|")[-1])
            for sk in s_kids:
                sk_sn = sk.split("|")[-1]
                matched_dk = None
                if diff_rule and diff_rule[0] in sk_sn:
                    cand_sn = sk_sn.replace(diff_rule[0], diff_rule[1], 1)
                    matched_dk = _find_joint_by_short_name(cand_sn, d_kids)
                if matched_dk:
                    resolved[sk] = matched_dk
                    visited_src.add(sk)
                    queue.append((sk, matched_dk))

    # 上方向（親・先祖）の連鎖対応
    cur_s, cur_d = anchor_src, anchor_dst
    for _ in range(8):
        ps = src_parent_map.get(cur_s)
        pd = dst_graph["parent"].get(cur_d)
        if not ps or not pd:
            break
        if ps in src_joints and ps not in resolved:
            resolved[ps] = pd
        cur_s, cur_d = ps, pd

    # 名前差分置換（Index -> Middle、Left -> Right、キャラ接頭辞変換）で残りの未解決ボーンを補完する
    s_anchor_sn = anchor_src.split("|")[-1]
    d_anchor_sn = anchor_dst.split("|")[-1]
    s_anchor_body = _strip_char_prefix(s_anchor_sn, src_prefix)
    d_anchor_body = _strip_char_prefix(d_anchor_sn, dst_prefix)

    diff_full = _extract_name_diff_rule(s_anchor_sn, d_anchor_sn)
    diff_body = _extract_name_diff_rule(s_anchor_body, d_anchor_body)

    # 左右反転も含まれているか判定（例: LeftHandIndex1 -> RightHandMiddle1）
    side_pairs = (("Left", "Right"), ("Right", "Left"), ("_L_", "_R_"), ("_R_", "_L_"))
    active_side_swap = None
    for s_tok, d_tok in side_pairs:
        if s_tok in s_anchor_body and d_tok in d_anchor_body:
            active_side_swap = (s_tok, d_tok)
            break

    for sj in src_joints:
        if sj in resolved:
            continue
        sn = sj.split("|")[-1]
        body = _strip_char_prefix(sn, src_prefix)
        candidates = []

        if diff_full and diff_full[0] in sn:
            candidates.append(sn.replace(diff_full[0], diff_full[1], 1))
        if diff_body and diff_body[0] in body:
            rep_body = body.replace(diff_body[0], diff_body[1], 1)
            candidates.append((dst_prefix + rep_body) if dst_prefix else rep_body)
            candidates.append(rep_body)
        if active_side_swap and active_side_swap[0] in body:
            swapped = body.replace(active_side_swap[0], active_side_swap[1])
            candidates.append((dst_prefix + swapped) if dst_prefix else swapped)
            candidates.append(swapped)
        # キャラ接頭辞のみ異なる同名ボーン（例: mia_LeftHand -> yuki_LeftHand）
        if dst_prefix:
            candidates.append(dst_prefix + body)
        candidates.append(sn)
        candidates.append(body)

        hit = None
        for cand_sn in candidates:
            hit = _find_joint_by_short_name(cand_sn, dst_all)
            if hit:
                break
        resolved[sj] = hit or (sj if sj in dst_set else anchor_dst)

    return resolved

def _collect_target_skeleton_for_mesh(dst_mesh):
    """貼り付け先メッシュに関連するスケルトン全ジョイントを収集する（未バインド時はシーン全ジョイント）。"""
    sc = rig_cleanup_helper._get_skin_cluster_for_mesh_bind(dst_mesh) if dst_mesh else None
    if sc:
        infs = cmds.ls(cmds.skinCluster(sc, q=True, inf=True) or [], long=True) or []
        full_skel = _collect_full_skeleton_joints_from_seeds(infs)
        if full_skel:
            return full_skel
        if infs:
            return infs
    return cmds.ls(type="joint", long=True) or []

def auto_resolve_clipboard_joint_map(
    clipboard,
    dst_mesh,
    dst_vtx_positions,
    remap_mode="auto",
    manual_map=None,
    plane="YZ",
):
    """クリップボードのコピー元ボーン群を、貼り付け先頂点位置とスケルトン構造から対応ボーン辞書へ解決する。"""
    active_joints = list(clipboard.get("active_joints") or [])
    if not active_joints:
        return {}, {"reason": "empty"}

    joint_meta = clipboard.get("joint_meta") or {}
    dst_skel_joints = _collect_target_skeleton_for_mesh(dst_mesh)
    dst_graph = _collect_skeleton_graph(dst_skel_joints)
    dst_all = dst_graph["joints"]
    dst_set = set(dst_all)
    src_prefix = _detect_common_char_prefix(active_joints)
    dst_prefix = dst_graph["char_prefix"]

    if remap_mode == "manual" and manual_map:
        out_map = {}
        for sj in active_joints:
            chosen = manual_map.get(sj)
            if chosen and cmds.objExists(chosen):
                out_map[sj] = (cmds.ls(chosen, long=True) or [chosen])[0]
            else:
                out_map[sj] = sj
        return out_map, {"reason": "manual", "dst_graph": dst_graph}

    if remap_mode == "none":
        out_map = {}
        for sj in active_joints:
            if sj in dst_set:
                out_map[sj] = sj
            else:
                body = _strip_char_prefix(sj, src_prefix)
                hit = (
                    _find_joint_by_short_name(dst_prefix + body, dst_all)
                    if dst_prefix
                    else None
                ) or _find_joint_by_short_name(sj.split("|")[-1], dst_all)
                out_map[sj] = hit or sj
        return out_map, {"reason": "none", "dst_graph": dst_graph}

    if remap_mode == "mirror":
        seed_all = list(dict.fromkeys(dst_all + [j for j in active_joints if cmds.objExists(j)]))
        mirror_map, _ = build_hybrid_mirror_joint_map(seed_all, plane=plane, use_position_fallback=True)
        out_map = {}
        for sj in active_joints:
            opp = mirror_map.get(sj, sj)
            if opp in dst_set:
                out_map[sj] = opp
            else:
                body = _strip_char_prefix(opp, src_prefix)
                hit = (
                    _find_joint_by_short_name(dst_prefix + body, dst_all)
                    if dst_prefix
                    else None
                ) or _find_joint_by_short_name(opp.split("|")[-1], dst_all)
                out_map[sj] = hit or opp
        return out_map, {"reason": "mirror", "dst_graph": dst_graph}

    # 自動判定モード：貼り付け先頂点群の 3D 位置とボーン階層トポロジから自動推定する
    if not dst_all or not dst_vtx_positions:
        return {sj: sj for sj in active_joints}, {"reason": "fallback_same", "dst_graph": dst_graph}

    src_positions = clipboard.get("positions") or []
    src_centroid = clipboard.get("centroid") or (0.0, 0.0, 0.0)
    dst_centroid = (
        sum(p[0] for p in dst_vtx_positions) / float(len(dst_vtx_positions)),
        sum(p[1] for p in dst_vtx_positions) / float(len(dst_vtx_positions)),
        sum(p[2] for p in dst_vtx_positions) / float(len(dst_vtx_positions)),
    )

    # 頂点数が非常に多い場合でも高速に距離評価するため代表サンプルを最大 64 点に間引く
    if len(dst_vtx_positions) > 64:
        step = max(1, len(dst_vtx_positions) // 64)
        sample_dst_pts = dst_vtx_positions[::step][:64]
    else:
        sample_dst_pts = dst_vtx_positions

    # 各候補ジョイントの線分に対する最寄り頂点距離を事前計算する
    joint_min_vtx_dist = {}
    for dj in dst_all:
        seg_a, seg_b = dst_graph["segment"][dj]
        mid_pt = (
            0.5 * (seg_a[0] + seg_b[0]),
            0.5 * (seg_a[1] + seg_b[1]),
            0.5 * (seg_a[2] + seg_b[2]),
        )
        best_d2 = float("inf")
        for pt in sample_dst_pts:
            d2 = _point_to_segment_dist_sq(pt, seg_a, seg_b)
            if d2 < best_d2:
                best_d2 = d2
        mid_d2 = min(_dist_sq(mid_pt, pt) for pt in sample_dst_pts)
        joint_min_vtx_dist[dj] = 0.7 * math.sqrt(best_d2) + 0.3 * math.sqrt(mid_d2)

    # コピー元と同一座標・同一スケルトン位置への貼り付けかを最初に判定する
    src_diag = 0.0
    if len(src_positions) >= 2:
        xs = [p[0] for p in src_positions]
        ys = [p[1] for p in src_positions]
        zs = [p[2] for p in src_positions]
        src_diag = math.sqrt((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2 + (max(zs) - min(zs)) ** 2)
    centroid_move = math.sqrt(_dist_sq(src_centroid, dst_centroid))
    same_place_tol = max(0.25, src_diag * 0.15)
    if centroid_move <= same_place_tol and all(sj in dst_set for sj in active_joints):
        return {sj: sj for sj in active_joints}, {"reason": "same_location", "dst_graph": dst_graph}

    # コピー元の連結チェーン一覧を取得し、最主要チェーンから最適対応パスを探索する
    src_chains = clipboard.get("chains") or _extract_active_joint_chains(active_joints, joint_meta)
    main_chain = src_chains[0] if src_chains else [active_joints[0]]
    chain_len = len(main_chain)

    src_chain_weights = [max(1e-3, float((joint_meta.get(j) or {}).get("avg_weight", 0.01))) for j in main_chain]
    w_total = sum(src_chain_weights)
    src_chain_weights = [w / w_total for w in src_chain_weights]

    src_chain_len_3d = 0.0
    for idx in range(chain_len - 1):
        p1 = (joint_meta.get(main_chain[idx]) or {}).get("pos", (0.0, 0.0, 0.0))
        p2 = (joint_meta.get(main_chain[idx + 1]) or {}).get("pos", (0.0, 0.0, 0.0))
        src_chain_len_3d += math.sqrt(_dist_sq(p1, p2))
    src_tail_is_leaf = bool((joint_meta.get(main_chain[-1]) or {}).get("is_leaf", False))

    cand_paths = _enumerate_skeleton_paths_of_length(dst_graph, chain_len)
    if not cand_paths and chain_len > 1:
        for alt_len in range(chain_len - 1, 0, -1):
            cand_paths = _enumerate_skeleton_paths_of_length(dst_graph, alt_len)
            if cand_paths:
                break

    best_path = None
    best_cost = float("inf")

    for path in cand_paths:
        plen = len(path)
        # 頂点被覆コスト: 貼り付け先頂点群の各点から、このパス全体への最小距離平均
        cover_sum = 0.0
        for pt in sample_dst_pts:
            min_d2 = float("inf")
            for dj in path:
                seg_a, seg_b = dst_graph["segment"][dj]
                d2 = _point_to_segment_dist_sq(pt, seg_a, seg_b)
                if d2 < min_d2:
                    min_d2 = d2
            cover_sum += math.sqrt(min_d2)
        cover_cost = cover_sum / float(len(sample_dst_pts))

        # ボーン密着コスト: コピー元ウェイト比重に応じて、各ボーンが貼り付け先頂点群に密着しているか評価
        fit_cost = 0.0
        for idx in range(plen):
            w_i = src_chain_weights[idx] if idx < len(src_chain_weights) else (1.0 / float(plen))
            fit_cost += w_i * joint_min_vtx_dist[path[idx]]

        # 構造・長さ整合ペナルティ（指の葉チェーンに対して背骨や途中区間が誤選定されるのを防止）
        struct_penalty = 0.0
        dst_tail_is_leaf = (len(dst_graph["children"].get(path[-1], ())) == 0)
        if chain_len >= 2 and src_tail_is_leaf and not dst_tail_is_leaf:
            struct_penalty += max(0.35, cover_cost * 0.25)

        if src_chain_len_3d > 1e-4 and plen >= 2:
            dst_chain_len_3d = 0.0
            for idx in range(plen - 1):
                dst_chain_len_3d += math.sqrt(_dist_sq(dst_graph["pos"][path[idx]], dst_graph["pos"][path[idx + 1]]))
            if dst_chain_len_3d > 1e-4:
                ratio = max(dst_chain_len_3d / src_chain_len_3d, src_chain_len_3d / dst_chain_len_3d)
                if ratio > 2.2:
                    struct_penalty += (ratio - 2.2) * 0.5

        total_cost = cover_cost * 0.55 + fit_cost * 0.45 + struct_penalty
        if total_cost < best_cost:
            best_cost = total_cost
            best_path = path

    resolved = {}
    if best_path:
        pair_count = min(len(main_chain), len(best_path))
        for idx in range(pair_count):
            resolved[main_chain[idx]] = best_path[idx]

        # 残りのボーン（共通親・別枝・補助ボーン）を基準ペア推論＋空間近傍で解決する
        if len(resolved) < len(active_joints):
            anchor_s = main_chain[0]
            anchor_d = best_path[0]
            if (
                pair_count >= 2
                and len(dst_graph["children"].get(best_path[0], ())) > 1
            ):
                anchor_s = main_chain[1]
                anchor_d = best_path[1]

            inferred = infer_joint_remap_from_anchor(
                active_joints,
                anchor_s,
                anchor_d,
                dst_all,
                src_joint_meta=joint_meta,
            )
            for sj in active_joints:
                if sj not in resolved:
                    resolved[sj] = inferred.get(sj, best_path[0])
    else:
        for sj in active_joints:
            resolved[sj] = sj

    return resolved, {
        "reason": "auto_spatial_chain",
        "main_src_chain": main_chain,
        "main_dst_chain": best_path or [],
        "cost": best_cost,
        "dst_graph": dst_graph,
    }

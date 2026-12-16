# -*- coding: utf-8 -*-
"""リファレンスウェイト JSON と現在モデルの比較解析（ボーンローカル正規化空間・親集約・サーフェス補間）・最適ウェイト提案モジュール。"""

import math
from collections import defaultdict

from maya import cmds
from maya.api import OpenMaya as om2
from maya.api import OpenMayaAnim as oma2

from .. import rig_cleanup_helper
from .. import weight_mirror_copy_helper
from . import storage


WEIGHT_EPS = 1e-6

# 主要人型骨格の正統な親子チェーン（補助ボーンやアクセサリ枝分かれに惑わされず軸方向を決定するため）
_CANONICAL_PRIMARY_CHILDREN = {
    "hips": ("spine", "spine1", "spine2"),
    "spine": ("spine1", "spine2", "neck"),
    "spine1": ("spine2", "spine3", "neck"),
    "spine2": ("spine3", "neck", "head"),
    "spine3": ("neck", "head"),
    "neck": ("neck1", "head"),
    "neck1": ("head",),
    "shoulder": ("upperarm",),
    "upperarm": ("forearm",),
    "forearm": ("hand",),
    "hand": ("middle1", "index1", "ring1"),
    "thumb1": ("thumb2",),
    "thumb2": ("thumb3",),
    "index1": ("index2",),
    "index2": ("index3",),
    "middle1": ("middle2",),
    "middle2": ("middle3",),
    "ring1": ("ring2",),
    "ring2": ("ring3",),
    "pinky1": ("pinky2",),
    "pinky2": ("pinky3",),
    "upleg": ("leg",),
    "leg": ("foot",),
    "foot": ("toe",),
}

_FOOT_LIKE_CANONICALS = ("foot", "toe")


def _vec_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _vec_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vec_scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def _dist_sq(a, b):
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    dz = a[2] - b[2]
    return dx * dx + dy * dy + dz * dz


def _dist(a, b):
    return math.sqrt(max(0.0, _dist_sq(a, b)))


def _vec_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _vec_cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _vec_len(a):
    return math.sqrt(max(0.0, _vec_dot(a, a)))


def _vec_norm(a, fallback=(0.0, 1.0, 0.0)):
    ln = _vec_len(a)
    if ln <= 1e-9:
        return fallback
    return (a[0] / ln, a[1] / ln, a[2] / ln)


def _median(values, default_val=1.0):
    if not values:
        return default_val
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return float(s[mid])
    return 0.5 * (float(s[mid - 1]) + float(s[mid]))


def _compute_bounds_and_norm_coords(pos_map):
    """座標辞書 {key: (x, y, z)} のバウンディングボックス中心と対角長から正規化座標を算出する。"""
    if not pos_map:
        return {}, (0.0, 0.0, 0.0), 1.0
    xs = [p[0] for p in pos_map.values()]
    ys = [p[1] for p in pos_map.values()]
    zs = [p[2] for p in pos_map.values()]
    cx = 0.5 * (min(xs) + max(xs))
    cy = 0.5 * (min(ys) + max(ys))
    cz = 0.5 * (min(zs) + max(zs))
    span = math.sqrt((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2 + (max(zs) - min(zs)) ** 2)
    scale = max(1e-4, span)
    norm_map = {}
    for k, p in pos_map.items():
        norm_map[k] = ((p[0] - cx) / scale, (p[1] - cy) / scale, (p[2] - cz) / scale)
    return norm_map, (cx, cy, cz), scale


def _collect_ref_used_bone_set(ref_meshes):
    """リファレンス JSON 内のメッシュで 1 頂点以上のウェイトを持つボーン名集合を返す。"""
    used = set()
    for rm in (ref_meshes or []):
        stats = rm.get("bone_stats") or {}
        if stats:
            for b_name, st in stats.items():
                if int(st.get("vertex_count", 0)) > 0:
                    used.add(b_name)
        else:
            infs = rm.get("influences") or []
            for row in (rm.get("weights") or []):
                for inf_i, w_val in row:
                    if float(w_val) > WEIGHT_EPS and 0 <= int(inf_i) < len(infs):
                        used.add(infs[int(inf_i)])
    return used


def build_bone_mapping(
    ref_bones_list,
    cur_influences_full,
    ref_used_bones=None,
    rollup_unmatched_helpers=True,
):
    """リファレンスボーンと現在モデルのインフルエンスを 4 段階自動照合し、未照合の補助骨等は親へ自動集約する。"""
    ref_info_by_short = {}
    ref_pos_map = {}
    ref_parent_map = {}

    for b in (ref_bones_list or []):
        sn = str(b.get("short_name") or "").strip()
        if not sn:
            continue
        side = b.get("side")
        canonical = b.get("canonical")
        body_tok = b.get("body_token")
        if not side or not canonical:
            side, canonical, body_tok = storage.detect_bone_side_and_canonical(sn)
        wp = b.get("world_pos") or [0.0, 0.0, 0.0]
        bv = b.get("bone_vec") or [0.0, 0.0, 0.0]
        parent_s = str(b.get("parent_short") or "").strip()
        ref_parent_map[sn] = parent_s
        ref_info_by_short[sn] = {
            "short_name": sn,
            "parent_short": parent_s,
            "side": side,
            "canonical": canonical,
            "body_token": body_tok,
            "region": storage.classify_bone_region(canonical),
            "is_ex": storage.is_helper_ex_bone(sn),
            "world_pos": (float(wp[0]), float(wp[1]), float(wp[2])),
            "bone_vec": (float(bv[0]), float(bv[1]), float(bv[2])),
            "bone_length": float(b.get("bone_length", 0.0) or 0.0),
        }
        ref_pos_map[sn] = (float(wp[0]), float(wp[1]), float(wp[2]))

    # ウェイト 0 の未使用ボーン（例: muffler*）を識別し、直接照合ノイズから分離する
    unused_ref_set = set()
    if ref_used_bones is not None:
        for sn in ref_info_by_short:
            if sn not in ref_used_bones:
                unused_ref_set.add(sn)

    cur_info_list = []
    cur_pos_map = {}
    cur_short_to_idx = {}
    for idx, full_p in enumerate(cur_influences_full):
        sn = full_p.split("|")[-1]
        side, canonical, body_tok = storage.detect_bone_side_and_canonical(sn)
        try:
            wp = tuple(float(v) for v in cmds.xform(full_p, query=True, worldSpace=True, translation=True))
        except Exception:
            wp = (0.0, 0.0, 0.0)
        ps = cmds.listRelatives(full_p, parent=True, type="joint", fullPath=True) or []
        parent_s = ps[0].split("|")[-1] if ps else ""
        ch = cmds.listRelatives(full_p, children=True, type="joint", fullPath=True) or []
        if ch:
            cp = tuple(float(v) for v in cmds.xform(ch[0], query=True, worldSpace=True, translation=True))
            bv = _vec_sub(cp, wp)
            blen = _vec_len(bv)
        else:
            bv = (0.0, 0.0, 0.0)
            blen = 0.0
        info = {
            "index": idx,
            "short_name": sn,
            "full_path": full_p,
            "parent_short": parent_s,
            "side": side,
            "canonical": canonical,
            "body_token": body_tok,
            "region": storage.classify_bone_region(canonical),
            "is_ex": storage.is_helper_ex_bone(sn),
            "world_pos": wp,
            "bone_vec": bv,
            "bone_length": blen,
        }
        cur_info_list.append(info)
        cur_pos_map[idx] = wp
        cur_short_to_idx[sn] = idx

    cur_by_lower = {c["short_name"].lower(): c for c in cur_info_list}
    cur_by_side_tok = defaultdict(list)
    cur_by_side_canon = defaultdict(list)
    for c in cur_info_list:
        cur_by_side_tok[(c["side"], c["body_token"])].append(c)
        cur_by_side_canon[(c["side"], c["canonical"])].append(c)

    # 正規化空間はウェイト使用ボーン中心で算出して未使用アクセサリの影響を除外する
    active_ref_pos = {k: v for k, v in ref_pos_map.items() if k not in unused_ref_set} or ref_pos_map
    ref_norm, _rc, _rs = _compute_bounds_and_norm_coords(active_ref_pos)
    cur_norm, _cc, _cs = _compute_bounds_and_norm_coords(cur_pos_map)

    ref_to_cur_idx = {}
    match_methods = {}
    used_cur_indices = set()
    active_ref_names = [sn for sn in ref_info_by_short if sn not in unused_ref_set]

    # 短縮名の直接一致（大文字小文字無視）
    for r_short in active_ref_names:
        hit = cur_by_lower.get(r_short.lower())
        if hit is not None and hit["index"] not in used_cur_indices:
            ref_to_cur_idx[r_short] = hit["index"]
            match_methods[r_short] = "exact"
            used_cur_indices.add(hit["index"])

    # キャラ接頭辞除去後のトークン＋左右一致
    for r_short in active_ref_names:
        if r_short in ref_to_cur_idx:
            continue
        r_info = ref_info_by_short[r_short]
        key = (r_info["side"], r_info["body_token"])
        cands = [c for c in cur_by_side_tok.get(key, []) if c["index"] not in used_cur_indices]
        if len(cands) == 1:
            ref_to_cur_idx[r_short] = cands[0]["index"]
            match_methods[r_short] = "token"
            used_cur_indices.add(cands[0]["index"])
        elif len(cands) > 1 and r_short in ref_norm:
            cands.sort(key=lambda c: _dist_sq(ref_norm[r_short], cur_norm.get(c["index"], (0, 0, 0))))
            ref_to_cur_idx[r_short] = cands[0]["index"]
            match_methods[r_short] = "token_pos"
            used_cur_indices.add(cands[0]["index"])

    # 標準人型エイリアス＋左右一致
    for r_short in active_ref_names:
        if r_short in ref_to_cur_idx:
            continue
        r_info = ref_info_by_short[r_short]
        key = (r_info["side"], r_info["canonical"])
        cands = [c for c in cur_by_side_canon.get(key, []) if c["index"] not in used_cur_indices]
        if len(cands) == 1:
            ref_to_cur_idx[r_short] = cands[0]["index"]
            match_methods[r_short] = "alias"
            used_cur_indices.add(cands[0]["index"])
        elif len(cands) > 1 and r_short in ref_norm:
            cands.sort(key=lambda c: _dist_sq(ref_norm[r_short], cur_norm.get(c["index"], (0, 0, 0))))
            ref_to_cur_idx[r_short] = cands[0]["index"]
            match_methods[r_short] = "alias_pos"
            used_cur_indices.add(cands[0]["index"])

    # 0F 正規化空間での最近傍ボーン一致（EX 補助骨を別メイン骨へ誤照合しないよう補助骨以外のみ対象）
    for r_short in active_ref_names:
        if r_short in ref_to_cur_idx or r_short not in ref_norm:
            continue
        r_info = ref_info_by_short[r_short]
        if r_info["is_ex"]:
            continue
        rp = ref_norm[r_short]
        best_c = None
        best_d2 = 0.07 * 0.07
        for c in cur_info_list:
            if c["index"] in used_cur_indices:
                continue
            if r_info["side"] != "center" and c["side"] != "center" and r_info["side"] != c["side"]:
                continue
            d2 = _dist_sq(rp, cur_norm.get(c["index"], (0.0, 0.0, 0.0)))
            if d2 < best_d2:
                best_d2 = d2
                best_c = c
        if best_c is not None:
            ref_to_cur_idx[r_short] = best_c["index"]
            match_methods[r_short] = "spatial"
            used_cur_indices.add(best_c["index"])

    # 未照合の補助ボーン（*_EX 等）および固有ボーン（belt 等）を親チェーン沿いに照合済み親ボーンへ自動集約（ロールアップ）する
    direct_ref_to_cur = dict(ref_to_cur_idx)
    rollup_entries = []
    if rollup_unmatched_helpers:
        for r_short in active_ref_names:
            if r_short in ref_to_cur_idx:
                continue
            visited = {r_short}
            cur_anc = ref_parent_map.get(r_short, "")
            found_anc = None
            while cur_anc and cur_anc not in visited:
                visited.add(cur_anc)
                if cur_anc in direct_ref_to_cur:
                    found_anc = cur_anc
                    break
                cur_anc = ref_parent_map.get(cur_anc, "")
            if found_anc is not None:
                tgt_idx = direct_ref_to_cur[found_anc]
                ref_to_cur_idx[r_short] = tgt_idx
                match_methods[r_short] = "rollup"
                rollup_entries.append({
                    "ref_bone": r_short,
                    "via_ref_parent": found_anc,
                    "cur_bone": cur_info_list[tgt_idx]["short_name"],
                    "cur_index": tgt_idx,
                })

    matched_pairs = []
    for r_short, c_idx in direct_ref_to_cur.items():
        matched_pairs.append({
            "ref_bone": r_short,
            "cur_bone": cur_info_list[c_idx]["short_name"],
            "cur_index": c_idx,
            "method": match_methods.get(r_short, "exact"),
            "ref_pos": ref_pos_map.get(r_short, (0.0, 0.0, 0.0)),
            "cur_pos": cur_pos_map.get(c_idx, (0.0, 0.0, 0.0)),
            "side": cur_info_list[c_idx]["side"],
            "canonical": cur_info_list[c_idx]["canonical"],
            "region": cur_info_list[c_idx]["region"],
        })

    unmatched_ref = [r for r in active_ref_names if r not in ref_to_cur_idx]
    unmatched_cur = [c["short_name"] for c in cur_info_list if c["index"] not in used_cur_indices]

    return {
        "ref_to_cur_idx": ref_to_cur_idx,
        "direct_ref_to_cur": direct_ref_to_cur,
        "matched_pairs": matched_pairs,
        "rollup_entries": rollup_entries,
        "unused_ref": sorted(unused_ref_set),
        "unmatched_ref": sorted(unmatched_ref),
        "unmatched_cur": sorted(unmatched_cur),
        "ref_info_by_short": ref_info_by_short,
        "cur_info_list": cur_info_list,
    }


def _estimate_character_axes(info_list):
    """骨格情報リストからキャラクター全体の (up_axis, forward_axis, left_axis) を推定する。"""
    up_axis = (0.0, 1.0, 0.0)
    by_sc = {(b["side"], b["canonical"]): b["world_pos"] for b in info_list}

    l_arm = by_sc.get(("left", "upperarm")) or by_sc.get(("left", "shoulder")) or by_sc.get(("left", "upleg"))
    r_arm = by_sc.get(("right", "upperarm")) or by_sc.get(("right", "shoulder")) or by_sc.get(("right", "upleg"))
    if l_arm and r_arm and _dist(l_arm, r_arm) > 1e-3:
        left_axis = _vec_norm(_vec_sub(l_arm, r_arm), fallback=(1.0, 0.0, 0.0))
        # 水平面へ投影して Y 傾きを除去する
        left_axis = _vec_norm(_vec_sub(left_axis, _vec_scale(up_axis, _vec_dot(left_axis, up_axis))), fallback=(1.0, 0.0, 0.0))
    else:
        left_axis = (1.0, 0.0, 0.0)

    fwd_axis = _vec_norm(_vec_cross(left_axis, up_axis), fallback=(0.0, 0.0, 1.0))
    # 足先（foot -> toe）があれば前方符号を照合する
    foot_p = by_sc.get(("left", "foot")) or by_sc.get(("right", "foot"))
    toe_p = by_sc.get(("left", "toe")) or by_sc.get(("right", "toe"))
    if foot_p and toe_p:
        ft_vec = _vec_sub(toe_p, foot_p)
        if _vec_dot(ft_vec, fwd_axis) < 0.0:
            fwd_axis = _vec_scale(fwd_axis, -1.0)
    elif fwd_axis[2] < 0.0:
        fwd_axis = _vec_scale(fwd_axis, -1.0)
    return up_axis, fwd_axis, left_axis


def _build_bone_segment_frames(info_by_key, parent_key_map, char_axes):
    """各ボーンキーに対し、ポーズ差（T/A ポーズ）に不変な正規直交セグメント基底を構築する。"""
    up_axis, fwd_axis, _left_axis = char_axes
    by_side_canon = defaultdict(list)
    children_map = defaultdict(list)
    for k, inf in info_by_key.items():
        by_side_canon[(inf["side"], inf["canonical"])].append(k)
        pk = parent_key_map.get(k)
        if pk is not None and pk in info_by_key:
            children_map[pk].append(k)

    # まず各ボーンの始点・終点・長手方向を正統チェーン優先で決定する
    prelim = {}
    for k, inf in info_by_key.items():
        p0 = inf["world_pos"]
        canon = inf["canonical"]
        side = inf["side"]
        p1 = None

        # 主要人型チェーンの正統な次ボーンを最優先で探す（muffler や HandEX 枝分かれを回避）
        for next_c in _CANONICAL_PRIMARY_CHILDREN.get(canon, ()):
            cands = by_side_canon.get((side, next_c)) or (by_side_canon.get(("center", next_c)) if side == "center" else [])
            if cands:
                # 最も近い候補（hand -> middle1 等）を採用
                cands_sorted = sorted(cands, key=lambda ck: _dist_sq(p0, info_by_key[ck]["world_pos"]))
                cand_p = info_by_key[cands_sorted[0]]["world_pos"]
                if _dist(p0, cand_p) > 1e-3:
                    p1 = cand_p
                    break

        # 手のひら（hand）で複数指付け根がある場合は指付け根の平均点を終点にする
        if p1 is None and canon == "hand":
            f_pts = []
            for fc in ("index1", "middle1", "ring1", "pinky1"):
                for ck in by_side_canon.get((side, fc), []):
                    f_pts.append(info_by_key[ck]["world_pos"])
            if f_pts:
                n = float(len(f_pts))
                avg_p = (
                    sum(p[0] for p in f_pts) / n,
                    sum(p[1] for p in f_pts) / n,
                    sum(p[2] for p in f_pts) / n,
                )
                if _dist(p0, avg_p) > 1e-3:
                    p1 = avg_p

        # 次点：直接の非 EX 子ボーンの平均位置
        if p1 is None:
            ch_keys = [ck for ck in children_map.get(k, []) if not info_by_key[ck].get("is_ex")]
            if not ch_keys:
                ch_keys = children_map.get(k, [])
            if ch_keys:
                n = float(len(ch_keys))
                avg_p = (
                    sum(info_by_key[ck]["world_pos"][0] for ck in ch_keys) / n,
                    sum(info_by_key[ck]["world_pos"][1] for ck in ch_keys) / n,
                    sum(info_by_key[ck]["world_pos"][2] for ck in ch_keys) / n,
                )
                if _dist(p0, avg_p) > 1e-3:
                    p1 = avg_p

        # 末端ボーン：自身の bone_vec（長さ > 0.5）を使用
        if p1 is None and inf.get("bone_length", 0.0) > 0.5:
            bv = inf.get("bone_vec") or (0.0, 0.0, 0.0)
            p1 = _vec_add(p0, bv)

        prelim[k] = (p0, p1)

    # 終点がまだ無い末端ボーンは親ボーンの方向を延長して補完する
    frames = {}
    for k, inf in info_by_key.items():
        p0, p1 = prelim[k]
        if p1 is None:
            pk = parent_key_map.get(k)
            if pk in prelim and prelim[pk][1] is not None:
                p_vec = _vec_sub(prelim[pk][1], prelim[pk][0])
                p_len = max(1.0, _vec_len(p_vec))
                p_dir = _vec_norm(p_vec, fallback=up_axis)
                ext_len = p_len * (0.9 if inf["canonical"] == "head" else 0.5)
                p1 = _vec_add(p0, _vec_scale(p_dir, ext_len))
            else:
                p1 = _vec_add(p0, _vec_scale(up_axis, 10.0))

        seg_vec = _vec_sub(p1, p0)
        seg_len = max(1e-3, _vec_len(seg_vec))
        ey = _vec_scale(seg_vec, 1.0 / seg_len)

        # 足・つま先は上方 (+Y)、それ以外（胴体・頭・腕・指・脚）は前方 (+Z) を基準軸にして T/A ポーズ間で基底を統一する
        ref_vec = up_axis if inf["canonical"] in _FOOT_LIKE_CANONICALS else fwd_axis
        ez_raw = _vec_sub(ref_vec, _vec_scale(ey, _vec_dot(ref_vec, ey)))
        if _vec_len(ez_raw) < 1e-3:
            alt_ref = fwd_axis if ref_vec is up_axis else up_axis
            ez_raw = _vec_sub(alt_ref, _vec_scale(ey, _vec_dot(alt_ref, ey)))
        ez = _vec_norm(ez_raw, fallback=(0.0, 0.0, 1.0))
        ex = _vec_norm(_vec_cross(ey, ez), fallback=(1.0, 0.0, 0.0))

        frames[k] = {
            "p0": p0,
            "p1": p1,
            "length": seg_len,
            "ex": ex,
            "ey": ey,
            "ez": ez,
            "radius": max(0.5, seg_len * 0.25),
            "canonical": inf["canonical"],
            "side": inf["side"],
            "region": inf["region"],
        }
    return frames


def _project_pt_to_frame(pt, frame):
    """ワールド座標をボーンセグメント基底 (x_raw, y_raw, z_raw, t, radial_dist, seg_real_dist) へ射影する。"""
    rel = _vec_sub(pt, frame["p0"])
    x = _vec_dot(rel, frame["ex"])
    y = _vec_dot(rel, frame["ey"])
    z = _vec_dot(rel, frame["ez"])
    ln = frame["length"]
    t = y / ln
    radial = math.sqrt(x * x + z * z)
    if y < 0.0:
        axial_out = -y
    elif y > ln:
        axial_out = y - ln
    else:
        axial_out = 0.0
    seg_dist = math.sqrt(radial * radial + axial_out * axial_out)
    return x, y, z, t, radial, seg_dist


def _project_normal_to_frame(nrm, frame):
    return (
        _vec_dot(nrm, frame["ex"]),
        _vec_dot(nrm, frame["ey"]),
        _vec_dot(nrm, frame["ez"]),
    )


class _BoneLocalSpaceSampler(object):
    """ボーンローカル正規化空間（長手 t・軸周り方向・断面半径比）で T/A ポーズ差・体格差を超えてウェイトを補間するサンプラー。"""

    def __init__(self, ref_meshes, bone_map_info, cur_pts, cur_normals):
        self.cur_frames = {}
        self.ref_frames = {}
        self.buckets = defaultdict(list)  # cur_idx -> list of (norm_pt, local_nrm, w_dict)
        self.bucket_grids = {}            # cur_idx -> {(gx,gy,gz): [entry_idx]}
        self.cell_size = 0.35

        ref_info = bone_map_info["ref_info_by_short"]
        cur_info_list = bone_map_info["cur_info_list"]
        ref_to_cur_idx = bone_map_info["ref_to_cur_idx"]
        direct_ref_to_cur = bone_map_info["direct_ref_to_cur"]

        # 直接照合できた主要ボーン（cur_idx を共通キー）について、リファレンス側・現在側の双方で基底を構築する
        ref_by_cid = {}
        cur_by_cid = {}
        ref_parent_by_cid = {}
        cur_parent_by_cid = {}
        cur_short_to_cid = {c["short_name"]: c["index"] for c in cur_info_list}

        for r_short, cid in direct_ref_to_cur.items():
            if r_short in ref_info and 0 <= cid < len(cur_info_list):
                ref_by_cid[cid] = ref_info[r_short]
                cur_by_cid[cid] = cur_info_list[cid]

        for r_short, cid in direct_ref_to_cur.items():
            if cid not in ref_by_cid:
                continue
            p_short = ref_info[r_short].get("parent_short", "")
            if p_short in direct_ref_to_cur:
                ref_parent_by_cid[cid] = direct_ref_to_cur[p_short]
            cp_short = cur_info_list[cid].get("parent_short", "")
            if cp_short in cur_short_to_cid and cur_short_to_cid[cp_short] in cur_by_cid:
                cur_parent_by_cid[cid] = cur_short_to_cid[cp_short]

        if not ref_by_cid:
            return

        ref_axes = _estimate_character_axes(list(ref_by_cid.values()))
        cur_axes = _estimate_character_axes(list(cur_by_cid.values()))
        self.ref_frames = _build_bone_segment_frames(ref_by_cid, ref_parent_by_cid, ref_axes)
        self.cur_frames = _build_bone_segment_frames(cur_by_cid, cur_parent_by_cid, cur_axes)

        # リファレンス側の全頂点ウェイトを（ロールアップ込みで）cur_idx 辞書へ写像し、各ボーンの断面半径 R_ref を実測する
        ref_verts_mapped = []
        ref_rad_samples = defaultdict(list)
        for rm in ref_meshes:
            r_infs = rm.get("influences") or []
            r_i_to_cid = {}
            for r_i, r_name in enumerate(r_infs):
                if r_name in ref_to_cur_idx:
                    r_i_to_cid[r_i] = ref_to_cur_idx[r_name]

            r_verts = rm.get("vertices") or []
            r_norms = rm.get("normals") or []
            r_weights = rm.get("weights") or []

            for vid, pt in enumerate(r_verts):
                w_dict = {}
                if vid < len(r_weights):
                    for r_inf_i, w_val in r_weights[vid]:
                        cid = r_i_to_cid.get(int(r_inf_i))
                        if cid is not None and float(w_val) > WEIGHT_EPS:
                            w_dict[cid] = w_dict.get(cid, 0.0) + float(w_val)
                tot = sum(w_dict.values())
                if tot <= WEIGHT_EPS:
                    continue
                inv = 1.0 / tot
                w_dict = {k: v * inv for k, v in w_dict.items()}
                wp = (float(pt[0]), float(pt[1]), float(pt[2]))
                wn = (
                    (float(r_norms[vid][0]), float(r_norms[vid][1]), float(r_norms[vid][2]))
                    if vid < len(r_norms)
                    else (0.0, 1.0, 0.0)
                )
                ref_verts_mapped.append((wp, wn, w_dict))

                # 主影響ボーン（最大ウェイト）の断面半径サンプルを収集する
                dom_cid = max(w_dict.items(), key=lambda pair: pair[1])[0]
                if dom_cid in self.ref_frames:
                    _x, _y, _z, t_val, rad, _sd = _project_pt_to_frame(wp, self.ref_frames[dom_cid])
                    if -0.25 <= t_val <= 1.25 and rad > 1e-3:
                        ref_rad_samples[dom_cid].append(rad)

        for cid, fr in self.ref_frames.items():
            if ref_rad_samples.get(cid):
                fr["radius"] = max(0.3, _median(ref_rad_samples[cid], default_val=fr["radius"]))

        # 現在モデル側の各ボーンの断面半径 R_cur も幾何学的な最寄りセグメント割り当てから実測する
        cur_rad_samples = defaultdict(list)
        all_cids = list(self.cur_frames.keys())
        for pt in cur_pts:
            best_cid = None
            best_d = float("inf")
            for cid in all_cids:
                _x, _y, _z, t_val, rad, sd = _project_pt_to_frame(pt, self.cur_frames[cid])
                if sd < best_d:
                    best_d = sd
                    best_cid = cid
            if best_cid is not None:
                _x, _y, _z, t_val, rad, _sd = _project_pt_to_frame(pt, self.cur_frames[best_cid])
                if -0.25 <= t_val <= 1.25 and rad > 1e-3:
                    cur_rad_samples[best_cid].append(rad)

        for cid, fr in self.cur_frames.items():
            if cur_rad_samples.get(cid):
                fr["radius"] = max(0.3, _median(cur_rad_samples[cid], default_val=fr["radius"]))
            elif cid in self.ref_frames:
                # 頂点が直接割り当たらなかったボーンはボーン長比から半径を推定する
                l_ratio = fr["length"] / max(1e-3, self.ref_frames[cid]["length"])
                fr["radius"] = max(0.3, self.ref_frames[cid]["radius"] * l_ratio)

        # リファレンス頂点を寄与度 >= 0.12 の各ボーンバケットへ正規化座標＋ローカル法線で登録する
        for wp, wn, w_dict in ref_verts_mapped:
            for cid, w_val in w_dict.items():
                if w_val < 0.12 or cid not in self.ref_frames:
                    continue
                fr = self.ref_frames[cid]
                x, _y, z, t_val, _rad, _sd = _project_pt_to_frame(wp, fr)
                inv_r = 1.0 / max(1e-3, fr["radius"])
                n_pt = (x * inv_r, t_val, z * inv_r)
                l_nrm = _project_normal_to_frame(wn, fr)
                self.buckets[cid].append((n_pt, l_nrm, w_dict))

        # 各ボーンバケットに高速空間ハッシュを構築する
        inv_c = 1.0 / self.cell_size
        for cid, entries in self.buckets.items():
            grid = defaultdict(list)
            for e_idx, (n_pt, _ln, _wd) in enumerate(entries):
                key = (
                    int(math.floor(n_pt[0] * inv_c)),
                    int(math.floor(n_pt[1] * inv_c)),
                    int(math.floor(n_pt[2] * inv_c)),
                )
                grid[key].append(e_idx)
            self.bucket_grids[cid] = grid

    def is_ready(self):
        return bool(self.cur_frames and self.buckets)

    def _query_bucket(self, cid, norm_pt, local_nrm, k_neighbors=4):
        entries = self.buckets.get(cid)
        if not entries:
            return {}, float("inf")
        grid = self.bucket_grids.get(cid)
        inv_c = 1.0 / self.cell_size
        gx = int(math.floor(norm_pt[0] * inv_c))
        gy = int(math.floor(norm_pt[1] * inv_c))
        gz = int(math.floor(norm_pt[2] * inv_c))

        cand_indices = []
        for rad in range(0, 4):
            for dx in range(-rad, rad + 1):
                for dy in range(-rad, rad + 1):
                    for dz in range(-rad, rad + 1):
                        if rad > 0 and max(abs(dx), abs(dy), abs(dz)) != rad:
                            continue
                        bkt = grid.get((gx + dx, gy + dy, gz + dz))
                        if bkt:
                            cand_indices.extend(bkt)
            if len(cand_indices) >= 16 and rad >= 1:
                break

        if not cand_indices:
            cand_indices = list(range(len(entries)))

        front_cands = []
        any_cands = []
        for e_idx in cand_indices:
            r_npt, r_lnrm, r_wd = entries[e_idx]
            # 長手方向 (t) のズレをやや重視して関節境界をシャープに保つ
            dx = norm_pt[0] - r_npt[0]
            dy = (norm_pt[1] - r_npt[1]) * 1.4
            dz = norm_pt[2] - r_npt[2]
            d2 = dx * dx + dy * dy + dz * dz
            any_cands.append((d2, r_wd))
            if _vec_dot(local_nrm, r_lnrm) >= 0.05:
                front_cands.append((d2, r_wd))

        use_list = front_cands if len(front_cands) >= 2 else any_cands
        use_list.sort(key=lambda pair: pair[0])
        top = use_list[:k_neighbors]
        if not top:
            return {}, float("inf")

        best_d = math.sqrt(max(0.0, top[0][0]))
        merged = {}
        w_sum = 0.0
        for d2, wd in top:
            inv_w = 1.0 / (d2 + 1e-4)
            w_sum += inv_w
            for inf_i, wv in wd.items():
                merged[inf_i] = merged.get(inf_i, 0.0) + wv * inv_w

        tot = sum(merged.values())
        if tot > WEIGHT_EPS:
            inv = 1.0 / tot
            merged = {k: v * inv for k, v in merged.items()}
        return merged, best_d

    def sample(self, cur_pt, cur_normal):
        """現在モデルの頂点を最寄りボーンセグメントの正規化ローカル空間へ写像し、リファレンスウェイトを補間する。"""
        if not self.cur_frames:
            return {}, float("inf")

        # 幾何学的に最も近い上位 3 ボーンセグメントを候補に選ぶ
        seg_cands = []
        for cid, fr in self.cur_frames.items():
            if cid not in self.buckets:
                continue
            x, _y, z, t_val, rad, sd = _project_pt_to_frame(cur_pt, fr)
            # 実距離に軸外ペナルティを加えたスコアで候補を絞る
            axial_pen = 0.0
            if t_val < -0.15:
                axial_pen = (-0.15 - t_val) * fr["length"] * 0.8
            elif t_val > 1.15:
                axial_pen = (t_val - 1.15) * fr["length"] * 0.8
            seg_cands.append((sd + axial_pen, cid, x, t_val, z))

        if not seg_cands:
            return {}, float("inf")
        seg_cands.sort(key=lambda item: item[0])
        top_segs = seg_cands[:3]

        best_w = {}
        best_score = float("inf")
        for seg_score, cid, x, t_val, z in top_segs:
            fr = self.cur_frames[cid]
            inv_r = 1.0 / max(1e-3, fr["radius"])
            norm_pt = (x * inv_r, t_val, z * inv_r)
            local_nrm = _project_normal_to_frame(cur_normal, fr)
            wd, norm_dist = self._query_bucket(cid, norm_pt, local_nrm, k_neighbors=4)
            if not wd:
                continue
            # セグメント近接度と正規化表皮一致度の総合スコアで最適セグメントを選ぶ
            combined = norm_dist + (seg_score / max(1.0, fr["length"])) * 0.65
            if combined < best_score:
                best_score = combined
                best_w = wd

        return best_w, best_score


def _compute_alignment_transform(matched_pairs, cur_bbox, ref_bbox, auto_align=True):
    """現在モデル座標 -> リファレンス空間座標への等方スケール＆平行移動アライメント (cur_center, ref_center, scale) を返す。"""
    if not auto_align:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 1.0

    if len(matched_pairs) >= 2:
        n = float(len(matched_pairs))
        c_cur = (
            sum(p["cur_pos"][0] for p in matched_pairs) / n,
            sum(p["cur_pos"][1] for p in matched_pairs) / n,
            sum(p["cur_pos"][2] for p in matched_pairs) / n,
        )
        c_ref = (
            sum(p["ref_pos"][0] for p in matched_pairs) / n,
            sum(p["ref_pos"][1] for p in matched_pairs) / n,
            sum(p["ref_pos"][2] for p in matched_pairs) / n,
        )
        rms_cur = math.sqrt(sum(_dist_sq(p["cur_pos"], c_cur) for p in matched_pairs) / n)
        rms_ref = math.sqrt(sum(_dist_sq(p["ref_pos"], c_ref) for p in matched_pairs) / n)
        if rms_cur > 1e-4 and rms_ref > 1e-4:
            scale = rms_ref / rms_cur
            if abs(scale - 1.0) < 1e-3 and _dist(c_cur, c_ref) < 1e-2:
                return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 1.0
            return c_cur, c_ref, scale

    if cur_bbox and ref_bbox:
        c_cur = tuple(0.5 * (cur_bbox[0][i] + cur_bbox[1][i]) for i in range(3))
        c_ref = tuple(0.5 * (ref_bbox[0][i] + ref_bbox[1][i]) for i in range(3))
        d_cur = _dist(cur_bbox[0], cur_bbox[1])
        d_ref = _dist(ref_bbox[0], ref_bbox[1])
        if d_cur > 1e-4 and d_ref > 1e-4:
            scale = d_ref / d_cur
            if abs(scale - 1.0) < 1e-3 and _dist(c_cur, c_ref) < 1e-2:
                return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 1.0
            return c_cur, c_ref, scale

    return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 1.0


def _apply_align_pt(pt, c_cur, c_ref, scale):
    if scale == 1.0 and c_cur == (0.0, 0.0, 0.0) and c_ref == (0.0, 0.0, 0.0):
        return pt
    return (
        (pt[0] - c_cur[0]) * scale + c_ref[0],
        (pt[1] - c_cur[1]) * scale + c_ref[1],
        (pt[2] - c_cur[2]) * scale + c_ref[2],
    )


class _ReferenceSurfaceSampler(object):
    """リファレンス JSON の三角形群を空間グリッドへ登録し、法線整合優先の重心補間で高速サンプリングする。"""

    def __init__(self, ref_meshes, ref_to_cur_idx):
        self.verts = []
        self.vtx_weights = []
        self.tris = []
        self.tri_normals = []
        self.grid = defaultdict(list)

        for rm in ref_meshes:
            v_offset = len(self.verts)
            r_infs = rm.get("influences") or []
            r_idx_to_cur = {}
            for r_i, r_name in enumerate(r_infs):
                if r_name in ref_to_cur_idx:
                    r_idx_to_cur[r_i] = ref_to_cur_idx[r_name]

            r_verts = rm.get("vertices") or []
            r_weights = rm.get("weights") or []
            for local_vid, pt in enumerate(r_verts):
                self.verts.append((float(pt[0]), float(pt[1]), float(pt[2])))
                w_dict = {}
                if local_vid < len(r_weights):
                    for r_inf_i, w_val in r_weights[local_vid]:
                        c_i = r_idx_to_cur.get(int(r_inf_i))
                        if c_i is not None and float(w_val) > WEIGHT_EPS:
                            w_dict[c_i] = w_dict.get(c_i, 0.0) + float(w_val)
                tot = sum(w_dict.values())
                if tot > WEIGHT_EPS:
                    inv = 1.0 / tot
                    w_dict = {k: v * inv for k, v in w_dict.items()}
                self.vtx_weights.append(w_dict)

            for tri in (rm.get("triangles") or []):
                i0, i1, i2 = int(tri[0]) + v_offset, int(tri[1]) + v_offset, int(tri[2]) + v_offset
                if i0 >= len(self.verts) or i1 >= len(self.verts) or i2 >= len(self.verts):
                    continue
                a, b, c = self.verts[i0], self.verts[i1], self.verts[i2]
                ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
                ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
                nrm = _vec_norm(_vec_cross(ab, ac))
                self.tris.append((i0, i1, i2))
                self.tri_normals.append(nrm)

        if self.verts:
            xs = [p[0] for p in self.verts]
            ys = [p[1] for p in self.verts]
            zs = [p[2] for p in self.verts]
            self.bbox = ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))
            diag = _dist(self.bbox[0], self.bbox[1])
            target_div = max(8.0, min(32.0, math.pow(max(1, len(self.tris)), 1.0 / 3.0) * 1.5))
            self.cell_size = max(1e-3, diag / target_div)
        else:
            self.bbox = None
            self.cell_size = 1.0

        inv_cell = 1.0 / self.cell_size
        for t_idx, (i0, i1, i2) in enumerate(self.tris):
            a, b, c = self.verts[i0], self.verts[i1], self.verts[i2]
            cx = (a[0] + b[0] + c[0]) / 3.0
            cy = (a[1] + b[1] + c[1]) / 3.0
            cz = (a[2] + b[2] + c[2]) / 3.0
            key = (int(math.floor(cx * inv_cell)), int(math.floor(cy * inv_cell)), int(math.floor(cz * inv_cell)))
            self.grid[key].append(t_idx)

    def sample(self, query_pt, query_normal=None):
        """指定座標・法線に最も適合するリファレンス三角形から重心補間ウェイト辞書と距離を返す。"""
        if not self.tris:
            return {}, float("inf")

        inv_cell = 1.0 / self.cell_size
        gx = int(math.floor(query_pt[0] * inv_cell))
        gy = int(math.floor(query_pt[1] * inv_cell))
        gz = int(math.floor(query_pt[2] * inv_cell))

        cand_tris = []
        for rad in range(0, 6):
            for dx in range(-rad, rad + 1):
                for dy in range(-rad, rad + 1):
                    for dz in range(-rad, rad + 1):
                        if rad > 0 and max(abs(dx), abs(dy), abs(dz)) != rad:
                            continue
                        bucket = self.grid.get((gx + dx, gy + dy, gz + dz))
                        if bucket:
                            cand_tris.extend(bucket)
            if len(cand_tris) >= 12 and rad >= 1:
                break

        if not cand_tris:
            cand_tris = list(range(len(self.tris)))

        best_front = None
        best_any = None

        for t_idx in cand_tris:
            i0, i1, i2 = self.tris[t_idx]
            d2, bary = weight_mirror_copy_helper._closest_point_barycentric_on_triangle(
                query_pt, self.verts[i0], self.verts[i1], self.verts[i2]
            )
            if best_any is None or d2 < best_any[0]:
                best_any = (d2, t_idx, bary)
            if query_normal is not None:
                nd = _vec_dot(query_normal, self.tri_normals[t_idx])
                if nd >= 0.1:
                    if best_front is None or d2 < best_front[0]:
                        best_front = (d2, t_idx, bary)

        chosen = best_any
        if best_front is not None and best_any is not None:
            if best_front[0] <= max(best_any[0] * 4.0, (self.cell_size * 0.5) ** 2):
                chosen = best_front

        if chosen is None:
            return {}, float("inf")

        d2, t_idx, (u, v, w) = chosen
        i0, i1, i2 = self.tris[t_idx]
        merged = {}
        for vid, coef in ((i0, u), (i1, v), (i2, w)):
            if coef <= 1e-8:
                continue
            for inf_i, w_val in self.vtx_weights[vid].items():
                merged[inf_i] = merged.get(inf_i, 0.0) + w_val * coef
        tot = sum(merged.values())
        if tot > WEIGHT_EPS:
            inv = 1.0 / tot
            merged = {k: val * inv for k, val in merged.items()}
        return merged, math.sqrt(max(0.0, d2))


def _normalize_proposal(weight_dict, cur_dict, locked_indices, max_influences, prune_threshold, respect_locked=True):
    """ロックボーン保護・微小ゴミウェイト除去・最大インフルエンス数制限・合計 1.0 正規化を適用する。"""
    locked_map = {}
    locked_sum = 0.0
    if respect_locked and locked_indices:
        for li in locked_indices:
            v = float(cur_dict.get(li, 0.0))
            if v > WEIGHT_EPS:
                locked_map[li] = v
                locked_sum += v
    if locked_sum >= 1.0 - WEIGHT_EPS:
        inv = 1.0 / max(WEIGHT_EPS, locked_sum)
        return {k: v * inv for k, v in locked_map.items()}

    free_budget = max(0.0, 1.0 - locked_sum)
    free_items = []
    for k, v in weight_dict.items():
        if respect_locked and k in locked_indices:
            continue
        vf = float(v)
        if vf >= float(prune_threshold):
            free_items.append((k, vf))

    if not free_items:
        fallback_items = [
            (k, float(v)) for k, v in weight_dict.items()
            if (not (respect_locked and k in locked_indices)) and float(v) > WEIGHT_EPS
        ]
        if fallback_items:
            fallback_items.sort(key=lambda pair: pair[1], reverse=True)
            free_items = [fallback_items[0]]

    allow_free_slots = max(1, int(max_influences) - len(locked_map)) if max_influences > 0 else len(free_items)
    if max_influences > 0 and len(free_items) > allow_free_slots:
        free_items.sort(key=lambda pair: pair[1], reverse=True)
        free_items = free_items[:allow_free_slots]

    out = dict(locked_map)
    free_sum = sum(v for _, v in free_items)
    if free_sum > WEIGHT_EPS and free_budget > WEIGHT_EPS:
        scale = free_budget / free_sum
        for k, v in free_items:
            out[k] = v * scale
    elif locked_map:
        inv = 1.0 / max(WEIGHT_EPS, sum(locked_map.values()))
        out = {k: v * inv for k, v in locked_map.items()}
    return out


def _build_vertex_adjacency(shape_dag, num_verts):
    """メッシュのエッジ接続から頂点隣接リスト {vid: [neighbor_vids]} を構築する。"""
    mesh_fn = om2.MFnMesh(shape_dag)
    _counts, tri_vids = mesh_fn.getTriangles()
    adj = [set() for _ in range(num_verts)]
    for i in range(0, len(tri_vids), 3):
        a, b, c = int(tri_vids[i]), int(tri_vids[i + 1]), int(tri_vids[i + 2])
        adj[a].add(b)
        adj[a].add(c)
        adj[b].add(a)
        adj[b].add(c)
        adj[c].add(a)
        adj[c].add(b)
    return adj


def _format_weight_summary(weight_dict, inf_short_names, top_n=3):
    items = [(inf_short_names[k], v) for k, v in weight_dict.items() if v > 1e-4 and 0 <= k < len(inf_short_names)]
    items.sort(key=lambda pair: pair[1], reverse=True)
    return ", ".join("{0}:{1:.2f}".format(n, w) for n, w in items[:top_n])


def analyze_mesh_against_reference(
    ref_payload,
    target_mesh,
    target_vids=None,
    compare_mode="auto",
    rollup_unmatched_helpers=True,
    region_filter="all",
    blend_ratio=1.0,
    max_influences=0,
    prune_threshold=0.01,
    diff_threshold=0.15,
    smooth_iters=0,
    auto_align=True,
    respect_locked=True,
    move_to_frame_zero=True,
    restore_original_frame=True,
):
    """保存済みリファレンス JSON と現在作業中メッシュを比較解析し、診断結果と最適ウェイト提案を返す。"""
    if not target_mesh or not cmds.objExists(target_mesh):
        raise RuntimeError(u"解析対象のメッシュが見つかりません。")
    mesh_long = (cmds.ls(target_mesh, long=True) or [target_mesh])[0]
    sc = storage.get_skin_cluster_for_mesh(mesh_long)
    if not sc:
        raise RuntimeError(u"対象メッシュにスキンクラスタが見つかりません: {0}".format(mesh_long.split("|")[-1]))
    shape_dag = storage.get_visible_mesh_dag(mesh_long)
    if shape_dag is None:
        raise RuntimeError(u"可視ポリゴンメッシュが見つかりません: {0}".format(mesh_long))

    ref_meshes_all = ref_payload.get("meshes") or []
    if not ref_meshes_all:
        raise RuntimeError(u"リファレンス JSON 内にメッシュデータがありません。")

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    try:
        if move_to_frame_zero and abs(orig_frame - 0.0) > 1e-6:
            cmds.currentTime(0.0, edit=True)

        mesh_fn = om2.MFnMesh(shape_dag)
        num_verts = mesh_fn.numVertices
        pts_om = mesh_fn.getPoints(om2.MSpace.kWorld)
        cur_pts = [(float(p.x), float(p.y), float(p.z)) for p in pts_om]
        cur_normals = []
        for vid in range(num_verts):
            try:
                n = mesh_fn.getVertexNormal(vid, True, om2.MSpace.kWorld)
                cur_normals.append((float(n.x), float(n.y), float(n.z)))
            except Exception:
                cur_normals.append((0.0, 1.0, 0.0))

        xs = [p[0] for p in cur_pts]
        ys = [p[1] for p in cur_pts]
        zs = [p[2] for p in cur_pts]
        cur_bbox = ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))

        skin_sel = om2.MGlobal.getSelectionListByName(sc)
        skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
        inf_dags = skin_fn.influenceObjects()
        inf_count = len(inf_dags)
        infs_full = [d.fullPathName() for d in inf_dags]
        infs_short = [p.split("|")[-1] for p in infs_full]

        locked_indices = set()
        for i, fp in enumerate(infs_full):
            try:
                if cmds.attributeQuery("liw", node=fp, exists=True) and cmds.getAttr(fp + ".liw"):
                    locked_indices.add(i)
            except Exception:
                pass

        sc_max_infs = int(cmds.getAttr(sc + ".maxInfluences")) if cmds.objExists(sc + ".maxInfluences") else 4
        eff_max_infs = int(max_influences) if int(max_influences or 0) > 0 else sc_max_infs

        comp_fn = om2.MFnSingleIndexedComponent()
        vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
        comp_fn.setCompleteData(num_verts)
        flat_weights, _ = skin_fn.getWeights(shape_dag, vtx_comp)

        cur_weights_all = []
        for vid in range(num_verts):
            base = vid * inf_count
            w_d = {}
            for i in range(inf_count):
                w = float(flat_weights[base + i])
                if w > WEIGHT_EPS:
                    w_d[i] = w
            cur_weights_all.append(w_d)

        # リファレンス側の使用ボーン集合とボーンメタ情報を整備して 4 段階照合＋親自動集約を実行する
        ref_used_set = _collect_ref_used_bone_set(ref_meshes_all)
        ref_bones = list(ref_payload.get("bones") or [])
        known_ref_names = {b.get("short_name") for b in ref_bones}
        for rm in ref_meshes_all:
            for inf_n in (rm.get("influences") or []):
                if inf_n not in known_ref_names:
                    known_ref_names.add(inf_n)
                    ref_bones.append({"short_name": inf_n, "world_pos": [0.0, 0.0, 0.0]})

        bone_map_info = build_bone_mapping(
            ref_bones_list=ref_bones,
            cur_influences_full=infs_full,
            ref_used_bones=ref_used_set,
            rollup_unmatched_helpers=bool(rollup_unmatched_helpers),
        )
        ref_to_cur_idx = bone_map_info["ref_to_cur_idx"]
        cur_info_list = bone_map_info["cur_info_list"]

        # 同一トポロジ直接比較が可能か判定する
        cur_short = mesh_long.split("|")[-1]
        same_topo_ref = None
        for rm in ref_meshes_all:
            if int(rm.get("vertex_count", -1)) == num_verts:
                if rm.get("mesh_short") == cur_short:
                    same_topo_ref = rm
                    break
                if same_topo_ref is None and len(ref_meshes_all) == 1:
                    same_topo_ref = rm

        is_same_topo = False
        if same_topo_ref is not None:
            r_verts = same_topo_ref.get("vertices") or []
            if len(r_verts) == num_verts:
                sample_step = max(1, num_verts // 64)
                avg_v_dist = sum(
                    _dist(cur_pts[i], r_verts[i]) for i in range(0, num_verts, sample_step)
                ) / float(len(range(0, num_verts, sample_step)))
                if avg_v_dist < 1e-2:
                    is_same_topo = True

        mode_req = str(compare_mode or "auto").strip().lower()
        scope_vids = sorted(set(v for v in target_vids if 0 <= v < num_verts)) if target_vids else list(range(num_verts))

        raw_ref_weights = {}
        align_info = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 1.0)
        chosen_ref_meshes = [rm for rm in ref_meshes_all if rm.get("mesh_short") == cur_short] or ref_meshes_all

        if (mode_req == "index" and same_topo_ref is not None) or (mode_req == "auto" and is_same_topo):
            match_mode = "index"
            r_infs = same_topo_ref.get("influences") or []
            r_idx_to_cur = {i: ref_to_cur_idx[n] for i, n in enumerate(r_infs) if n in ref_to_cur_idx}
            r_w_list = same_topo_ref.get("weights") or []
            for vid in scope_vids:
                w_d = {}
                for r_inf_i, w_val in (r_w_list[vid] if vid < len(r_w_list) else []):
                    c_i = r_idx_to_cur.get(int(r_inf_i))
                    if c_i is not None and float(w_val) > WEIGHT_EPS:
                        w_d[c_i] = w_d.get(c_i, 0.0) + float(w_val)
                tot = sum(w_d.values())
                if tot > WEIGHT_EPS:
                    inv = 1.0 / tot
                    w_d = {k: v * inv for k, v in w_d.items()}
                raw_ref_weights[vid] = w_d
        else:
            # auto または bone_space 時は T/A ポーズ差・体格差に強いボーンローカル正規化空間を優先使用する
            use_bone_space = False
            bone_sampler = None
            if mode_req in ("auto", "bone_space") and len(bone_map_info["matched_pairs"]) >= 2:
                bone_sampler = _BoneLocalSpaceSampler(chosen_ref_meshes, bone_map_info, cur_pts, cur_normals)
                if bone_sampler.is_ready():
                    use_bone_space = True

            if use_bone_space:
                match_mode = "bone_space"
                # 全体スケール目安（UI 表示用）も算出しておく
                c_cur, c_ref, scale = _compute_alignment_transform(
                    bone_map_info["matched_pairs"], cur_bbox, None, auto_align=True
                )
                align_info = (c_cur, c_ref, scale)
                for vid in scope_vids:
                    w_d, _s_dist = bone_sampler.sample(cur_pts[vid], cur_normals[vid])
                    raw_ref_weights[vid] = w_d
            else:
                match_mode = "surface"
                sampler = _ReferenceSurfaceSampler(chosen_ref_meshes, ref_to_cur_idx)
                c_cur, c_ref, scale = _compute_alignment_transform(
                    bone_map_info["matched_pairs"], cur_bbox, sampler.bbox, auto_align=auto_align
                )
                align_info = (c_cur, c_ref, scale)
                for vid in scope_vids:
                    q_pt = _apply_align_pt(cur_pts[vid], c_cur, c_ref, scale)
                    w_d, _s_dist = sampler.sample(q_pt, query_normal=cur_normals[vid])
                    raw_ref_weights[vid] = w_d

        # 部位フィルタ（torso_head / arm_shoulder / hand_fingers / leg_foot）が指定されている場合、対象頂点を絞り込む
        reg_f = str(region_filter or "all").strip().lower()
        if reg_f and reg_f != "all":
            filtered_vids = []
            for vid in scope_vids:
                ref_d = raw_ref_weights.get(vid) or {}
                cur_d = cur_weights_all[vid]
                dom_src = ref_d if ref_d else cur_d
                if not dom_src:
                    continue
                dom_cid = max(dom_src.items(), key=lambda pair: pair[1])[0]
                if 0 <= dom_cid < len(cur_info_list) and cur_info_list[dom_cid]["region"] == reg_f:
                    filtered_vids.append(vid)
            scope_vids = filtered_vids

        blend_f = max(0.0, min(1.0, float(blend_ratio)))
        prune_f = max(0.0, float(prune_threshold))
        proposed_map = {}
        unmapped_vtx_count = 0

        for vid in scope_vids:
            cur_d = cur_weights_all[vid]
            ref_d = raw_ref_weights.get(vid) or {}
            if not ref_d:
                unmapped_vtx_count += 1
                proposed_map[vid] = _normalize_proposal(
                    cur_d, cur_d, locked_indices, eff_max_infs, prune_f, respect_locked=respect_locked
                )
                continue

            blended = {}
            all_keys = set(cur_d.keys()) | set(ref_d.keys())
            for k in all_keys:
                val = (1.0 - blend_f) * cur_d.get(k, 0.0) + blend_f * ref_d.get(k, 0.0)
                if val > WEIGHT_EPS:
                    blended[k] = val
            proposed_map[vid] = _normalize_proposal(
                blended, cur_d, locked_indices, eff_max_infs, prune_f, respect_locked=respect_locked
            )

        if int(smooth_iters or 0) > 0 and scope_vids:
            adj = _build_vertex_adjacency(shape_dag, num_verts)
            work_all = [dict(w) for w in cur_weights_all]
            for vid, pw in proposed_map.items():
                work_all[vid] = dict(pw)

            for _ in range(int(smooth_iters)):
                next_map = {}
                for vid in scope_vids:
                    nbs = adj[vid]
                    if not nbs:
                        next_map[vid] = dict(work_all[vid])
                        continue
                    acc = {}
                    for k, v in work_all[vid].items():
                        acc[k] = acc.get(k, 0.0) + 0.5 * v
                    nb_coef = 0.5 / float(len(nbs))
                    for nb in nbs:
                        for k, v in work_all[nb].items():
                            acc[k] = acc.get(k, 0.0) + nb_coef * v
                    next_map[vid] = _normalize_proposal(
                        acc, cur_weights_all[vid], locked_indices, eff_max_infs, prune_f, respect_locked=respect_locked
                    )
                for vid, pw in next_map.items():
                    work_all[vid] = pw
            for vid in scope_vids:
                proposed_map[vid] = work_all[vid]

        diff_thr = max(0.0, float(diff_threshold))
        total_diff = 0.0
        max_diff = 0.0
        large_diff_vids = []
        over_max_inf_count = 0
        dust_vtx_count = 0
        vtx_proposals = []

        bone_cur_cnt = [0] * inf_count
        bone_prop_cnt = [0] * inf_count
        bone_signed_diff_sum = [0.0] * inf_count
        bone_abs_diff_sum = [0.0] * inf_count
        bone_dust_cnt = [0] * inf_count

        for vid in scope_vids:
            cur_d = cur_weights_all[vid]
            prop_d = proposed_map[vid]
            keys = set(cur_d.keys()) | set(prop_d.keys())
            l1 = 0.0
            for k in keys:
                cw = cur_d.get(k, 0.0)
                pw = prop_d.get(k, 0.0)
                l1 += abs(cw - pw)
                if cw > WEIGHT_EPS:
                    bone_cur_cnt[k] += 1
                    if cw < prune_f:
                        bone_dust_cnt[k] += 1
                if pw > WEIGHT_EPS:
                    bone_prop_cnt[k] += 1
                bone_signed_diff_sum[k] += (cw - pw)
                bone_abs_diff_sum[k] += abs(cw - pw)

            v_diff = 0.5 * l1
            total_diff += v_diff
            if v_diff > max_diff:
                max_diff = v_diff

            reasons = []
            if len(cur_d) > eff_max_infs:
                over_max_inf_count += 1
                reasons.append(u"影響ボーン過多({0}>{1})".format(len(cur_d), eff_max_infs))
            if any(w < prune_f for w in cur_d.values()):
                dust_vtx_count += 1
                reasons.append(u"微小ウェイト")
            if not (raw_ref_weights.get(vid) or {}):
                reasons.append(u"対応ボーン未照合")
            elif v_diff >= diff_thr:
                large_diff_vids.append((v_diff, vid))
                reasons.append(u"リファレンスと大差分")

            vtx_proposals.append({
                "vid": vid,
                "diff": v_diff,
                "cur_text": _format_weight_summary(cur_d, infs_short),
                "prop_text": _format_weight_summary(prop_d, infs_short),
                "reason": u" / ".join(reasons) if reasons else u"軽微な微調整",
            })

        large_diff_vids.sort(key=lambda pair: pair[0], reverse=True)
        vtx_proposals.sort(key=lambda r: r["diff"], reverse=True)

        avg_diff = total_diff / float(max(1, len(scope_vids)))
        match_score = max(0.0, min(100.0, (1.0 - avg_diff) * 100.0))

        bone_rows = []
        for idx in range(inf_count):
            c_cnt = bone_cur_cnt[idx]
            p_cnt = bone_prop_cnt[idx]
            if c_cnt == 0 and p_cnt == 0:
                continue
            denom = float(max(1, max(c_cnt, p_cnt)))
            avg_signed = bone_signed_diff_sum[idx] / denom
            avg_abs = bone_abs_diff_sum[idx] / denom
            if avg_abs < 0.03 and bone_dust_cnt[idx] == 0:
                diag = u"適正"
            elif avg_signed > 0.05:
                diag = u"ウェイト過多 (+{0:.2f})".format(avg_signed)
            elif avg_signed < -0.05:
                diag = u"ウェイト不足 ({0:.2f})".format(avg_signed)
            elif bone_dust_cnt[idx] > 0:
                diag = u"微小ゴミあり ({0} 頂点)".format(bone_dust_cnt[idx])
            else:
                diag = u"境界バランス調整推奨"
            bone_rows.append({
                "inf_index": idx,
                "bone_name": infs_short[idx],
                "region": cur_info_list[idx]["region"] if idx < len(cur_info_list) else "other",
                "cur_vtx_count": c_cnt,
                "prop_vtx_count": p_cnt,
                "avg_abs_diff": avg_abs,
                "avg_signed_diff": avg_signed,
                "dust_count": bone_dust_cnt[idx],
                "diagnosis": diag,
                "locked": idx in locked_indices,
            })
        bone_rows.sort(key=lambda r: r["avg_abs_diff"], reverse=True)

        if restore_original_frame and move_to_frame_zero and abs(orig_frame - 0.0) > 1e-6:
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

    return {
        "mesh_long": mesh_long,
        "mesh_short": mesh_long.split("|")[-1],
        "skin_cluster": sc,
        "influences_full": infs_full,
        "influences_short": infs_short,
        "inf_count": inf_count,
        "scope_vids": scope_vids,
        "match_mode": match_mode,
        "region_filter": reg_f,
        "align_scale": float(align_info[2]),
        "match_score": round(match_score, 2),
        "avg_diff": round(avg_diff, 4),
        "max_diff": round(max_diff, 4),
        "large_diff_vids": [vid for _, vid in large_diff_vids],
        "large_diff_count": len(large_diff_vids),
        "over_max_inf_count": over_max_inf_count,
        "dust_vtx_count": dust_vtx_count,
        "unmapped_vtx_count": unmapped_vtx_count,
        "eff_max_infs": eff_max_infs,
        "bone_mapping": bone_map_info,
        "bone_rows": bone_rows,
        "vtx_proposals": vtx_proposals,
        "proposed_weights_map": proposed_map,
        "cur_weights_map": {vid: cur_weights_all[vid] for vid in scope_vids},
    }


def apply_proposed_weights(analysis_result, apply_mode="all", selected_vids=None):
    """解析結果の最適ウェイト提案を対象メッシュへ 1 回 Undo 可能かつ安全に書き込む。"""
    if not analysis_result:
        raise RuntimeError(u"適用する解析結果がありません。先に比較解析を実行してください。")

    mesh_long = analysis_result["mesh_long"]
    if not cmds.objExists(mesh_long):
        raise RuntimeError(u"対象メッシュが見つかりません: {0}".format(mesh_long))
    sc = storage.get_skin_cluster_for_mesh(mesh_long)
    if not sc:
        raise RuntimeError(u"対象メッシュのスキンクラスタが見つかりません。")

    skin_sel = om2.MGlobal.getSelectionListByName(sc)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    inf_dags = skin_fn.influenceObjects()
    inf_count = len(inf_dags)
    if inf_count != int(analysis_result["inf_count"]):
        raise RuntimeError(u"解析後にスキンクラスタのインフルエンス構成が変更されています。再度比較解析を実行してください。")

    proposed_map = analysis_result["proposed_weights_map"]
    cur_map = analysis_result["cur_weights_map"]

    if apply_mode == "diff_only":
        target_vids = list(analysis_result.get("large_diff_vids") or [])
    elif apply_mode == "selected":
        if selected_vids is None:
            _, vtx_map = storage.collect_skinned_meshes_from_selection()
            selected_vids = vtx_map.get(mesh_long) or []
        target_vids = [vid for vid in selected_vids if vid in proposed_map]
    else:
        target_vids = list(analysis_result.get("scope_vids") or [])

    if not target_vids:
        return {"applied_count": 0, "mesh_short": analysis_result["mesh_short"]}

    new_rows = []
    org_rows = []
    for vid in target_vids:
        pw = proposed_map[vid]
        cw = cur_map.get(vid, {})
        n_row = [0.0] * inf_count
        o_row = [0.0] * inf_count
        for k, v in pw.items():
            if 0 <= k < inf_count:
                n_row[k] = float(v)
        for k, v in cw.items():
            if 0 <= k < inf_count:
                o_row[k] = float(v)
        new_rows.append(n_row)
        org_rows.append(o_row)

    cmds.undoInfo(openChunk=True, chunkName="SIWE_ApplyReferenceWeightProposal")
    try:
        rig_cleanup_helper._apply_vertex_weights_undoable(
            mesh_long, skin_fn, target_vids, new_rows, org_rows, inf_count
        )
    finally:
        cmds.undoInfo(closeChunk=True)

    return {
        "applied_count": len(target_vids),
        "mesh_short": analysis_result["mesh_short"],
    }

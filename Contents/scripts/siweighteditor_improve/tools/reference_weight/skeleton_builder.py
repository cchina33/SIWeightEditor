# -*- coding: utf-8 -*-
"""選択したリファレンスウェイト JSON から補助ボーン付きスケルトン新規作成・既存スケルトンへの補助ボーン自動フィット追加を行うモジュール。"""

from collections import Counter
from collections import defaultdict
import math
import re

from maya import cmds
from maya.api import OpenMaya as om2

from . import analyzer
from . import storage


def detect_common_bone_prefix(bone_names):
    """ジョイント名一覧から共通のキャラクター接頭辞（例: joseph_ / mia_）を推定して返す。"""
    counts = Counter()
    for bn in (bone_names or []):
        short = str(bn or "").split("|")[-1].split(":")[-1].strip()
        if "_" not in short:
            continue
        head = short.split("_", 1)[0]
        if head and head.lower() not in ("left", "right", "l", "r", "center", "c"):
            counts[head + "_"] += 1
    if not counts:
        return ""
    top_pfx, top_cnt = counts.most_common(1)[0]
    if top_cnt >= max(2, int(len(bone_names) * 0.35)):
        return top_pfx
    return ""


def _normalize_target_prefix(raw_prefix):
    txt = str(raw_prefix or "").strip()
    if not txt:
        return ""
    txt = re.sub(r"[^A-Za-z0-9_]+", "_", txt).strip("_")
    return (txt + "_") if txt else ""


def _make_target_bone_name(src_short, src_prefix, target_prefix, keep_original_when_empty=True):
    """元ボーン名からプレフィックスを差し替えた作成用ボーン名を返す。"""
    base = str(src_short or "").split("|")[-1].split(":")[-1].strip()
    if not target_prefix:
        if keep_original_when_empty:
            return base
        return base
    if src_prefix and base.lower().startswith(src_prefix.lower()):
        stripped = base[len(src_prefix):]
    else:
        stripped = base
    return target_prefix + stripped


def _unique_joint_name(base_name):
    if not cmds.objExists(base_name):
        return base_name
    idx = 1
    while cmds.objExists("{0}_{1}".format(base_name, idx)):
        idx += 1
    return "{0}_{1}".format(base_name, idx)


def inspect_reference_bones(ref_payload):
    """リファレンス JSON 内のボーン群を メイン骨格 / 補助ボーン(EX) / 固有骨 / 未使用(0頂点) へ分類して返す。"""
    bones = list(ref_payload.get("bones") or [])
    meshes = list(ref_payload.get("meshes") or [])
    used_set = analyzer._collect_ref_used_bone_set(meshes)

    main_bones = []
    helper_ex_bones = []
    accessory_bones = []
    unused_bones = []

    for b in bones:
        sn = str(b.get("short_name") or "").strip()
        if not sn:
            continue
        side = b.get("side")
        canonical = b.get("canonical")
        if not side or not canonical:
            side, canonical, _ = storage.detect_bone_side_and_canonical(sn)
        region = storage.classify_bone_region(canonical)
        is_ex = storage.is_helper_ex_bone(sn)

        if used_set and (sn not in used_set):
            unused_bones.append(b)
        elif is_ex:
            helper_ex_bones.append(b)
        elif region == "other":
            accessory_bones.append(b)
        else:
            main_bones.append(b)

    all_names = [str(b.get("short_name") or "") for b in bones if b.get("short_name")]
    return {
        "total_count": len(bones),
        "main_bones": main_bones,
        "helper_ex_bones": helper_ex_bones,
        "accessory_bones": accessory_bones,
        "unused_bones": unused_bones,
        "detected_prefix": detect_common_bone_prefix(all_names),
    }


def _topological_sort_bones(bone_dicts, allowed_set):
    """親 -> 子の順で安定ソートしたボーン辞書リストと、有効親マップを返す。"""
    by_name = {}
    for b in bone_dicts:
        sn = str(b.get("short_name") or "").strip()
        if sn:
            by_name[sn] = b

    # 親が除外されている場合は先祖を辿って allowed_set 内の最寄り親を解決する
    eff_parent = {}
    for sn in allowed_set:
        cur_p = str((by_name.get(sn) or {}).get("parent_short") or "").strip()
        visited = {sn}
        resolved = ""
        while cur_p and cur_p not in visited:
            visited.add(cur_p)
            if cur_p in allowed_set:
                resolved = cur_p
                break
            cur_p = str((by_name.get(cur_p) or {}).get("parent_short") or "").strip()
        eff_parent[sn] = resolved

    depth_cache = {}

    def _depth(sn):
        if sn in depth_cache:
            return depth_cache[sn]
        d = 0
        cur = eff_parent.get(sn, "")
        seen = {sn}
        while cur and cur not in seen:
            seen.add(cur)
            d += 1
            cur = eff_parent.get(cur, "")
        depth_cache[sn] = d
        return d

    ordered_names = sorted(allowed_set, key=lambda s: (_depth(s), s))
    return [by_name[sn] for sn in ordered_names if sn in by_name], eff_parent


def create_skeleton_from_reference_json(
    ref_payload,
    target_prefix="",
    include_helper_ex=True,
    include_accessory=False,
    include_unused=False,
    center_root_x=True,
    scale_factor=1.0,
    joint_radius=1.0,
    move_to_frame_zero=True,
    restore_original_frame=True,
):
    """選択 JSON から補助ボーン（EX 等）付きのスケルトン一式を 0F 基準・1 回 Undo 対応で新規作成する。"""
    info = inspect_reference_bones(ref_payload)
    selected_dicts = list(info["main_bones"])
    if include_helper_ex:
        selected_dicts.extend(info["helper_ex_bones"])
    if include_accessory:
        selected_dicts.extend(info["accessory_bones"])
    if include_unused:
        selected_dicts.extend(info["unused_bones"])

    if not selected_dicts:
        raise RuntimeError(u"JSON 内に作成対象となるボーンが見つかりませんでした。")

    allowed_names = {str(b["short_name"]) for b in selected_dicts if b.get("short_name")}
    all_bones = list(ref_payload.get("bones") or [])
    ordered_bones, eff_parent = _topological_sort_bones(all_bones, allowed_names)

    src_prefix = info["detected_prefix"]
    norm_tgt_prefix = _normalize_target_prefix(target_prefix)
    scl = max(0.05, float(scale_factor or 1.0))

    # ルート X 原点揃え（joseph_Hips の横ズレ等を原点 X=0 へセンタリングする）
    x_offset = 0.0
    if center_root_x:
        hips_bone = None
        for b in ordered_bones:
            _sd, canon, _ = storage.detect_bone_side_and_canonical(b.get("short_name", ""))
            if canon == "hips":
                hips_bone = b
                break
        ref_root = hips_bone if hips_bone is not None else ordered_bones[0]
        wp0 = ref_root.get("world_pos") or [0.0, 0.0, 0.0]
        x_offset = float(wp0[0])

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    created_joints = []
    created_map = {}  # src_short -> created_long
    helper_created = []
    target_positions = {}

    cmds.undoInfo(openChunk=True, chunkName="SIWE_CreateRefSkeletonWithHelpers")
    try:
        if move_to_frame_zero and abs(orig_frame - 0.0) > 1e-6:
            cmds.currentTime(0.0, edit=True)

        # 親 -> 子の順でジョイント階層を作成し jointOrient を設定する
        for b in ordered_bones:
            src_sn = str(b["short_name"])
            wp = b.get("world_pos") or [0.0, 0.0, 0.0]
            pos = (
                (float(wp[0]) - x_offset) * scl,
                float(wp[1]) * scl,
                float(wp[2]) * scl,
            )
            jo = b.get("joint_orient") or [0.0, 0.0, 0.0]
            is_ex = storage.is_helper_ex_bone(src_sn)

            want_name = _make_target_bone_name(src_sn, src_prefix, norm_tgt_prefix, keep_original_when_empty=True)
            j_name = _unique_joint_name(want_name)

            cmds.select(clear=True)
            jnt = cmds.joint(name=j_name, position=(0.0, 0.0, 0.0))
            p_src = eff_parent.get(src_sn, "")
            if p_src and p_src in created_map and cmds.objExists(created_map[p_src]):
                jnt = cmds.parent(jnt, created_map[p_src])[0]
            j_long = (cmds.ls(jnt, long=True) or [jnt])[0]

            try:
                cmds.setAttr(j_long + ".jointOrient", float(jo[0]), float(jo[1]), float(jo[2]), type="double3")
                cmds.setAttr(j_long + ".rotate", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(j_long + ".scale", 1.0, 1.0, 1.0, type="double3")
                rad_val = max(0.15, float(joint_radius) * (0.75 if is_ex else 1.0) * scl)
                cmds.setAttr(j_long + ".radius", rad_val)
            except Exception:
                pass

            created_map[src_sn] = j_long
            target_positions[src_sn] = pos
            created_joints.append(j_long)
            if is_ex:
                helper_created.append(j_long)

        # 親 -> 子の順で全ジョイントのワールド座標を厳密適用する（親 jointOrient 適用後の子ズレを防止）
        for b in ordered_bones:
            src_sn = str(b["short_name"])
            j_long = created_map.get(src_sn)
            pos = target_positions.get(src_sn)
            if j_long and pos and cmds.objExists(j_long):
                cmds.xform(j_long, worldSpace=True, translation=pos)
                try:
                    cmds.setAttr(j_long + ".rotate", 0.0, 0.0, 0.0, type="double3")
                except Exception:
                    pass

        if created_joints:
            try:
                cmds.select(created_joints[0], replace=True)
            except Exception:
                pass

        if restore_original_frame and move_to_frame_zero and abs(orig_frame - 0.0) > 1e-6:
            try:
                cmds.currentTime(orig_frame, edit=True)
            except Exception:
                pass
    finally:
        cmds.undoInfo(closeChunk=True)
        if prev_autokey is True:
            try:
                cmds.autoKeyframe(state=True)
            except Exception:
                pass

    return {
        "mode": "new_skeleton",
        "created_joints": created_joints,
        "helper_joints": helper_created,
        "root_joint": created_joints[0] if created_joints else "",
        "created_count": len(created_joints),
        "helper_count": len(helper_created),
    }


def _collect_existing_skeleton_from_selection(seed_nodes=None):
    """選択中のジョイントまたはスキニング済みメッシュから既存スケルトン全ジョイントと関連メッシュを収集する。"""
    sel = list(seed_nodes) if seed_nodes is not None else (cmds.ls(sl=True, long=True) or [])
    seed_joints = []
    seen_seeds = set()
    meshes = []

    for item in sel:
        node = item.split(".")[0]
        if not cmds.objExists(node):
            continue
        ntype = cmds.nodeType(node)
        if ntype == "joint":
            jl = (cmds.ls(node, long=True) or [node])[0]
            if jl not in seen_seeds:
                seen_seeds.add(jl)
                seed_joints.append(jl)

    sel_meshes, _ = storage.collect_skinned_meshes_from_selection(sel)
    meshes.extend(sel_meshes)
    for mp in sel_meshes:
        sc = storage.get_skin_cluster_for_mesh(mp)
        if sc:
            for inf in (cmds.skinCluster(sc, query=True, influence=True) or []):
                if cmds.objExists(inf) and cmds.nodeType(inf) == "joint":
                    jl = (cmds.ls(inf, long=True) or [inf])[0]
                    if jl not in seen_seeds:
                        seen_seeds.add(jl)
                        seed_joints.append(jl)

    if not seed_joints:
        return [], meshes

    # 見つかったジョイント群の最上位ジョイントまで遡り、配下の全ジョイントを収集する
    top_roots = set()
    for sj in seed_joints:
        cur = sj
        while True:
            ps = cmds.listRelatives(cur, parent=True, type="joint", fullPath=True) or []
            if not ps:
                break
            cur = ps[0]
        top_roots.add(cur)

    all_joints = []
    seen_all = set()
    for r in sorted(top_roots):
        if r not in seen_all:
            seen_all.add(r)
            all_joints.append(r)
        for desc in (cmds.listRelatives(r, allDescendents=True, type="joint", fullPath=True) or []):
            if desc not in seen_all:
                seen_all.add(desc)
                all_joints.append(desc)

    return all_joints, meshes


def add_helper_bones_to_existing_skeleton(
    ref_payload,
    seed_nodes=None,
    target_prefix="",
    include_accessory=False,
    bind_to_meshes=False,
    joint_radius=0.8,
    move_to_frame_zero=True,
    restore_original_frame=True,
):
    """既存スケルトンへ JSON 内の補助ボーン（*_EX 等）を T/A ポーズ・体格差に自動フィットして追加配置する。"""
    cur_joints, related_meshes = _collect_existing_skeleton_from_selection(seed_nodes)
    if not cur_joints:
        raise RuntimeError(u"追加先の既存スケルトンが見つかりません。作業中モデルのジョイントまたはスキニング済みメッシュを選択してください。")

    info = inspect_reference_bones(ref_payload)
    cand_helpers = list(info["helper_ex_bones"])
    if include_accessory:
        cand_helpers.extend(info["accessory_bones"])
    if not cand_helpers:
        raise RuntimeError(u"選択した JSON 内に追加対象となる補助ボーン（EX 等）が見つかりませんでした。")

    orig_frame = float(cmds.currentTime(query=True))
    prev_autokey = None
    try:
        prev_autokey = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_autokey:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_autokey = None

    created_helpers = []
    skipped_helpers = []
    bound_pairs = 0

    cmds.undoInfo(openChunk=True, chunkName="SIWE_AddRefHelperBones")
    try:
        if move_to_frame_zero and abs(orig_frame - 0.0) > 1e-6:
            cmds.currentTime(0.0, edit=True)

        ref_bones = list(ref_payload.get("bones") or [])
        ref_meshes = list(ref_payload.get("meshes") or [])
        ref_used_set = analyzer._collect_ref_used_bone_set(ref_meshes)

        # 直接照合のみ実行して、既存スケルトンと JSON メイン骨格の対応・ローカル基底を構築する
        bone_map = analyzer.build_bone_mapping(
            ref_bones_list=ref_bones,
            cur_influences_full=cur_joints,
            ref_used_bones=ref_used_set,
            rollup_unmatched_helpers=False,
        )
        direct_map = bone_map["direct_ref_to_cur"]
        ref_info_by_short = bone_map["ref_info_by_short"]
        cur_info_list = bone_map["cur_info_list"]

        if not direct_map:
            raise RuntimeError(u"既存スケルトンとリファレンス JSON の間で一致する基準ボーンが見つかりませんでした。")

        # 両スケルトンのボーンセグメント基底を構築する（T/A ポーズ差・体格差を吸収）
        ref_by_cid = {}
        cur_by_cid = {}
        ref_parent_by_cid = {}
        cur_parent_by_cid = {}
        cur_short_to_cid = {c["short_name"]: c["index"] for c in cur_info_list}
        for r_sn, cid in direct_map.items():
            if r_sn in ref_info_by_short and 0 <= cid < len(cur_info_list):
                ref_by_cid[cid] = ref_info_by_short[r_sn]
                cur_by_cid[cid] = cur_info_list[cid]
        for r_sn, cid in direct_map.items():
            if cid not in ref_by_cid:
                continue
            rp = ref_info_by_short[r_sn].get("parent_short", "")
            if rp in direct_map:
                ref_parent_by_cid[cid] = direct_map[rp]
            cp = cur_info_list[cid].get("parent_short", "")
            if cp in cur_short_to_cid and cur_short_to_cid[cp] in cur_by_cid:
                cur_parent_by_cid[cid] = cur_short_to_cid[cp]

        ref_axes = analyzer._estimate_character_axes(list(ref_by_cid.values()))
        cur_axes = analyzer._estimate_character_axes(list(cur_by_cid.values()))
        ref_frames = analyzer._build_bone_segment_frames(ref_by_cid, ref_parent_by_cid, ref_axes)
        cur_frames = analyzer._build_bone_segment_frames(cur_by_cid, cur_parent_by_cid, cur_axes)

        # リファレンスのメッシュがあれば各ボーンの実断面半径を反映する
        ref_rad_samples = defaultdict(list)
        for rm in ref_meshes:
            r_infs = rm.get("influences") or []
            r_verts = rm.get("vertices") or []
            r_weights = rm.get("weights") or []
            for vid, pt in enumerate(r_verts):
                if vid >= len(r_weights) or not r_weights[vid]:
                    continue
                dom_i, _ = max(r_weights[vid], key=lambda pair: pair[1])
                if 0 <= int(dom_i) < len(r_infs):
                    r_name = r_infs[int(dom_i)]
                    cid = direct_map.get(r_name)
                    if cid in ref_frames:
                        wp = (float(pt[0]), float(pt[1]), float(pt[2]))
                        _x, _y, _z, t_v, rad, _sd = analyzer._project_pt_to_frame(wp, ref_frames[cid])
                        if -0.25 <= t_v <= 1.25 and rad > 1e-3:
                            ref_rad_samples[cid].append(rad)
        for cid, fr in ref_frames.items():
            if ref_rad_samples.get(cid):
                fr["radius"] = max(0.3, analyzer._median(ref_rad_samples[cid], default_val=fr["radius"]))

        # 作業モデル側の各ボーン半径はメッシュがあれば実測、無ければボーン長比で安全スケールする
        cur_pts_all = []
        for mp in related_meshes:
            dag = storage.get_visible_mesh_dag(mp)
            if dag is not None:
                mfn = om2.MFnMesh(dag)
                for p in mfn.getPoints(om2.MSpace.kWorld):
                    cur_pts_all.append((float(p.x), float(p.y), float(p.z)))
        cur_rad_samples = defaultdict(list)
        if cur_pts_all:
            cids_list = list(cur_frames.keys())
            for pt in cur_pts_all:
                best_cid = None
                best_sd = float("inf")
                for cid in cids_list:
                    _x, _y, _z, _tv, _r, sd = analyzer._project_pt_to_frame(pt, cur_frames[cid])
                    if sd < best_sd:
                        best_sd = sd
                        best_cid = cid
                if best_cid is not None:
                    _x, _y, _z, t_v, rad, _sd = analyzer._project_pt_to_frame(pt, cur_frames[best_cid])
                    if -0.25 <= t_v <= 1.25 and rad > 1e-3:
                        cur_rad_samples[best_cid].append(rad)
        for cid, fr in cur_frames.items():
            if cur_rad_samples.get(cid):
                fr["radius"] = max(0.3, analyzer._median(cur_rad_samples[cid], default_val=fr["radius"]))
            elif cid in ref_frames:
                l_ratio = fr["length"] / max(1e-3, ref_frames[cid]["length"])
                fr["radius"] = max(0.3, ref_frames[cid]["radius"] * l_ratio)

        # 既存スケルトンからプレフィックスを自動検出し、target_prefix 未指定なら継承する
        cur_short_names = [c["short_name"] for c in cur_info_list]
        existing_lower_set = {n.lower() for n in cur_short_names}
        src_prefix = info["detected_prefix"]
        norm_tgt_prefix = _normalize_target_prefix(target_prefix) or detect_common_bone_prefix(cur_short_names)

        ref_parent_map = {str(b.get("short_name", "")): str(b.get("parent_short", "")) for b in ref_bones}
        cand_names = {str(b["short_name"]) for b in cand_helpers if b.get("short_name")}
        ordered_helpers, _ = _topological_sort_bones(ref_bones, cand_names)

        created_by_ref = {}  # ref_short -> created_long
        for hb in ordered_helpers:
            r_sn = str(hb["short_name"])
            # 既に直接照合済み（既存スケルトンに同名/同部位の補助骨が存在）ならスキップ
            if r_sn in direct_map:
                skipped_helpers.append(r_sn)
                continue

            want_name = _make_target_bone_name(r_sn, src_prefix, norm_tgt_prefix, keep_original_when_empty=True)
            if want_name.lower() in existing_lower_set:
                skipped_helpers.append(r_sn)
                continue

            # 親ボーンを辿って、配置先となる親ジョイント（先に作成した補助骨または既存メイン骨）と基準基底 cid を特定する
            p_cur = ref_parent_map.get(r_sn, "")
            visited = {r_sn}
            parent_long = ""
            anchor_cid = None
            while p_cur and p_cur not in visited:
                visited.add(p_cur)
                if not parent_long and p_cur in created_by_ref:
                    parent_long = created_by_ref[p_cur]
                if p_cur in direct_map:
                    anchor_cid = direct_map[p_cur]
                    if not parent_long:
                        parent_long = cur_info_list[anchor_cid]["full_path"]
                    break
                p_cur = ref_parent_map.get(p_cur, "")

            if not parent_long or anchor_cid is None or anchor_cid not in ref_frames or anchor_cid not in cur_frames:
                skipped_helpers.append(r_sn)
                continue

            # ボーンローカル正規化空間を使って、T/A ポーズ差・体格差にフィットした 0F ワールド位置を算出する
            r_fr = ref_frames[anchor_cid]
            c_fr = cur_frames[anchor_cid]
            l_ratio = c_fr["length"] / max(1e-3, r_fr["length"])
            r_wp = hb.get("world_pos") or [0.0, 0.0, 0.0]
            r_pt = (float(r_wp[0]), float(r_wp[1]), float(r_wp[2]))

            if analyzer._dist(r_pt, r_fr["p0"]) < 1e-2:
                target_pt = c_fr["p0"]
            else:
                x_r, _y_r, z_r, t_r, _rad_r, _sd_r = analyzer._project_pt_to_frame(r_pt, r_fr)
                r_scale = c_fr["radius"] / max(1e-3, r_fr["radius"])
                # 極端な体格差でも飛び出さないよう半径スケールをボーン長比近傍へ安全クランプする
                r_scale = max(l_ratio * 0.45, min(l_ratio * 1.85, r_scale))
                target_pt = analyzer._vec_add(
                    c_fr["p0"],
                    analyzer._vec_add(
                        analyzer._vec_scale(c_fr["ex"], x_r * r_scale),
                        analyzer._vec_add(
                            analyzer._vec_scale(c_fr["ey"], t_r * c_fr["length"]),
                            analyzer._vec_scale(c_fr["ez"], z_r * r_scale),
                        ),
                    ),
                )

            j_name = _unique_joint_name(want_name)
            cmds.select(clear=True)
            jnt = cmds.joint(name=j_name, position=(0.0, 0.0, 0.0))
            jnt = cmds.parent(jnt, parent_long)[0]
            j_long = (cmds.ls(jnt, long=True) or [jnt])[0]
            cmds.xform(j_long, worldSpace=True, translation=target_pt)
            try:
                cmds.setAttr(j_long + ".rotate", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(j_long + ".jointOrient", 0.0, 0.0, 0.0, type="double3")
                cmds.setAttr(j_long + ".scale", 1.0, 1.0, 1.0, type="double3")
                cmds.setAttr(j_long + ".radius", max(0.15, float(joint_radius) * max(0.3, l_ratio)))
            except Exception:
                pass

            created_by_ref[r_sn] = j_long
            created_helpers.append(j_long)
            existing_lower_set.add(j_name.lower())

        # 任意オプション：対象スキンクラスタへウェイト 0 で安全追加する
        if bind_to_meshes and created_helpers and related_meshes:
            for mp in related_meshes:
                sc = storage.get_skin_cluster_for_mesh(mp)
                if not sc:
                    continue
                cur_infs = cmds.skinCluster(sc, query=True, influence=True) or []
                cur_inf_set = set((cmds.ls(x, long=True) or [x])[0] for x in cur_infs if cmds.objExists(x))
                for hj in created_helpers:
                    if hj in cur_inf_set:
                        continue
                    try:
                        cmds.skinCluster(sc, edit=True, addInfluence=hj, weight=0.0, lockWeights=False)
                        bound_pairs += 1
                    except Exception as exc:
                        print("Reference helper addInfluence warning:", sc, hj, exc)

        if created_helpers:
            try:
                cmds.select(created_helpers, replace=True)
            except Exception:
                pass

        if restore_original_frame and move_to_frame_zero and abs(orig_frame - 0.0) > 1e-6:
            try:
                cmds.currentTime(orig_frame, edit=True)
            except Exception:
                pass
    finally:
        cmds.undoInfo(closeChunk=True)
        if prev_autokey is True:
            try:
                cmds.autoKeyframe(state=True)
            except Exception:
                pass

    return {
        "mode": "add_helpers",
        "created_joints": created_helpers,
        "helper_joints": created_helpers,
        "skipped_helpers": skipped_helpers,
        "created_count": len(created_helpers),
        "skipped_count": len(skipped_helpers),
        "bound_pairs": bound_pairs,
    }

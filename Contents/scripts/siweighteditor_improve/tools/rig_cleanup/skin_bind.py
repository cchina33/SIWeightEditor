# -*- coding: utf-8 -*-
"""対称ウェイト自動バインドおよび未ウェイトメッシュバインド用ヘルパー。"""

import datetime as dt
import json
import math
import os
import re

from maya import cmds
from maya import mel
import maya.api.OpenMaya as om2
try:
    import maya.api.OpenMayaAnim as oma2
except Exception:
    oma2 = None

from .joint_common import _dag_depth, find_meshes_sharing_skeleton, find_opposite_joint_in_list


from ...helpers.dag import (
    get_visible_mesh_dag as _get_visible_mesh_shape_dag_for_bind,
    get_skin_cluster_for_mesh as _get_skin_cluster_for_mesh_bind,
)
from ...helpers.skin_weight import (
    set_weights_without_norm_warning as _set_weights_without_norm_warning,
)


def _apply_vertex_weights_undoable(mesh_node, skin_fn, vtx_indices, new_weights_per_vtx, org_weights_per_vtx, inf_count):
    """Undo 可能な bakeSkinWeightImprove コマンド経由で指定頂点群のウェイトを書き込む。"""
    if not vtx_indices:
        return

    from ...editor import state as editor_state

    bake_node_id_dict = {mesh_node: om2.MIntArray(vtx_indices)}
    flat_new = []
    flat_org = []
    for nw, ow in zip(new_weights_per_vtx, org_weights_per_vtx):
        flat_new.extend(nw)
        flat_org.extend(ow)
    bake_node_weight_dict = {mesh_node: om2.MDoubleArray(flat_new)}
    org_node_weight_dict = {mesh_node: om2.MDoubleArray(flat_org)}
    bake_node_inf_dict = {mesh_node: om2.MIntArray(list(range(inf_count)))}
    node_skinFn_dict = {mesh_node: skin_fn}
    undo_node_weight_dict = {mesh_node: [list(ow) for ow in org_weights_per_vtx]}
    redo_node_weight_dict = {mesh_node: [list(nw) for nw in new_weights_per_vtx]}

    try:
        if not hasattr(cmds, "bakeSkinWeightImprove"):
            editor_state.load_bundled_plugin(editor_state.BAKE_PLUGIN_NAME, autoload=False)
        editor_state.set_current_data(
            bake_node_id_dict,
            bake_node_weight_dict,
            bake_node_inf_dict,
            node_skinFn_dict,
            undo_node_weight_dict,
            redo_node_weight_dict,
            org_node_weight_dict,
        )
        cmds.bakeSkinWeightImprove(rb=True, iu=False)
        try:
            from ..model_edit import core as model_edit_core
            model_edit_core.mark_weights_modified("WeightTool")
        except Exception:
            pass
        return
    except Exception:
        pass

    # プラグインコマンドが使えない場合のみ OpenMaya 直接書き込みへフォールバックする
    shape_dag = _get_visible_mesh_shape_dag_for_bind(mesh_node)
    if shape_dag is None:
        return
    single_comp = om2.MFnSingleIndexedComponent()
    vtx_comp = single_comp.create(om2.MFn.kMeshVertComponent)
    single_comp.addElements(vtx_indices)
    _set_weights_without_norm_warning(
        skin_fn,
        shape_dag,
        vtx_comp,
        om2.MIntArray(list(range(inf_count))),
        om2.MDoubleArray(flat_new),
    )
    try:
        from ..model_edit import core as model_edit_core
        model_edit_core.mark_weights_modified("WeightTool")
    except Exception:
        pass

def compute_mirrored_weights_for_targets(
    vtx_positions,
    all_weights,
    target_to_src_inf_map,
    full_mirror_inf_map,
    mirror_center_x=0.0,
    target_side_sign=1.0,
    nearest_vertex_fn=None,
    weight_eps=1e-4,
):
    """反対側ボーンにウェイトがある領域だけをターゲット側へミラー転写するウェイト差分を算出する。"""
    if not target_to_src_inf_map or not vtx_positions or not all_weights:
        return [], [], []

    inf_count = len(all_weights[0])
    src_inf_set = set(target_to_src_inf_map.values())
    target_inf_set = set(target_to_src_inf_map.keys())
    src_to_target_map = {s_idx: t_idx for t_idx, s_idx in target_to_src_inf_map.items()}

    if nearest_vertex_fn is None:
        def nearest_vertex_fn(mx, my, mz):
            best_idx = 0
            best_dist = float("inf")
            for idx, (vx, vy, vz) in enumerate(vtx_positions):
                dx = vx - mx
                dy = vy - my
                dz = vz - mz
                d2 = dx * dx + dy * dy + dz * dz
                if d2 < best_dist:
                    best_dist = d2
                    best_idx = idx
            return best_idx

    changed_vids = []
    new_list = []
    org_list = []

    for v_dst, (px, py, pz) in enumerate(vtx_positions):
        signed_dist = (px - mirror_center_x) * target_side_sign
        # ソース側（例：左脚側）の頂点は一切変更せずそのまま保護する
        if signed_dist < -1e-4:
            continue

        mx = 2.0 * mirror_center_x - px
        v_src = nearest_vertex_fn(mx, py, pz)
        if v_src is None or v_src < 0 or v_src >= len(all_weights):
            continue

        src_w = all_weights[v_src]
        # 反対側の対象ボーン群にウェイトが無い領域（腕・胴・頭など）は触らない
        if not any(src_w[s_idx] > weight_eps for s_idx in src_inf_set):
            continue

        org_w = all_weights[v_dst]

        if abs(signed_dist) <= 1e-4 and v_dst == v_src:
            # 対称面ちょうど上の頂点はソース側ウェイトを左右半分ずつ分配してバランスを保つ
            mir_w = list(org_w)
            for s_idx in src_inf_set:
                w_s = mir_w[s_idx]
                if w_s > weight_eps:
                    t_idx = src_to_target_map[s_idx]
                    half_w = w_s * 0.5
                    mir_w[s_idx] = half_w
                    mir_w[t_idx] += half_w
        else:
            mir_w = [0.0] * inf_count
            for idx, w_val in enumerate(src_w):
                if w_val > 0.0:
                    mapped_idx = full_mirror_inf_map.get(idx, idx)
                    mir_w[mapped_idx] += w_val

        total_w = sum(mir_w)
        if total_w <= 1e-12:
            continue
        if abs(total_w - 1.0) > 1e-9:
            inv_total = 1.0 / total_w
            mir_w = [w * inv_total for w in mir_w]

        # 対象ボーン側に変化があり、元ウェイトと異なる頂点だけ書き込み対象にする
        if any(mir_w[t_idx] > weight_eps for t_idx in target_inf_set) and any(
            abs(a - b) > 1e-9 for a, b in zip(mir_w, org_w)
        ):
            changed_vids.append(v_dst)
            new_list.append(mir_w)
            org_list.append(list(org_w))

    return changed_vids, new_list, org_list

def _mirror_weights_from_opposite_bones(mesh_node, skin_cluster, target_joints):
    """既存スキンクラスタ上で反対側ボーンから選択ボーン群へミラー転写を実行する。"""
    if oma2 is None:
        return 0, []

    shape_dag = _get_visible_mesh_shape_dag_for_bind(mesh_node)
    if shape_dag is None:
        return 0, []

    skin_sel = om2.MGlobal.getSelectionListByName(skin_cluster)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    inf_dags = skin_fn.influenceObjects()
    inf_paths = [inf_dags[i].fullPathName() for i in range(len(inf_dags))]
    inf_count = len(inf_paths)
    if inf_count == 0:
        return 0, []

    inf_index_map = {p: idx for idx, p in enumerate(inf_paths)}

    # 対象ジョイントそれぞれについてスキンクラスタ内の反対側ボーンを照合する
    target_to_src_map = {}
    matched_pairs = []
    target_xs = []
    src_xs = []
    for t_jnt in target_joints:
        t_idx = inf_index_map.get(t_jnt)
        if t_idx is None:
            continue
        opp_jnt = find_opposite_joint_in_list(t_jnt, inf_paths)
        if opp_jnt and opp_jnt in inf_index_map:
            s_idx = inf_index_map[opp_jnt]
            if s_idx != t_idx:
                target_to_src_map[t_idx] = s_idx
                matched_pairs.append((opp_jnt, t_jnt))
                try:
                    t_pos = cmds.xform(t_jnt, q=True, ws=True, t=True)
                    s_pos = cmds.xform(opp_jnt, q=True, ws=True, t=True)
                    target_xs.append(float(t_pos[0]))
                    src_xs.append(float(s_pos[0]))
                except Exception:
                    pass

    if not target_to_src_map:
        return 0, []

    # 全インフルエンスの左右対応マップを構築（中央ボーンは自分自身へマップ）
    full_mirror_map = {}
    for idx, j_path in enumerate(inf_paths):
        opp = find_opposite_joint_in_list(j_path, inf_paths)
        if opp and opp in inf_index_map:
            full_mirror_map[idx] = inf_index_map[opp]
        else:
            full_mirror_map[idx] = idx

    # 対称面の X 座標とターゲット側の符号をジョイント座標から自動算出する
    if target_xs and src_xs:
        avg_tx = sum(target_xs) / float(len(target_xs))
        avg_sx = sum(src_xs) / float(len(src_xs))
        center_x = (avg_tx + avg_sx) * 0.5
        if abs(center_x) < 1e-3:
            center_x = 0.0
        side_sign = 1.0 if (avg_tx - avg_sx) >= 0.0 else -1.0
    else:
        center_x = 0.0
        side_sign = 1.0

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = mesh_fn.numVertices
    if num_verts <= 0:
        return 0, matched_pairs

    points = mesh_fn.getPoints(om2.MSpace.kWorld)
    vtx_positions = [(float(pt.x), float(pt.y), float(pt.z)) for pt in points]

    single_comp = om2.MFnSingleIndexedComponent()
    all_vtx_comp = single_comp.create(om2.MFn.kMeshVertComponent)
    single_comp.addElements(list(range(num_verts)))
    flat_weights, _ = skin_fn.getWeights(shape_dag, all_vtx_comp)
    all_weights = [
        [float(flat_weights[v * inf_count + c]) for c in range(inf_count)]
        for v in range(num_verts)
    ]

    poly_verts_cache = {}

    def _nearest_vtx_via_mesh(mx, my, mz):
        try:
            _, poly_id = mesh_fn.getClosestPoint(om2.MPoint(mx, my, mz), om2.MSpace.kWorld)
            poly_vids = poly_verts_cache.get(poly_id)
            if poly_vids is None:
                poly_vids = list(mesh_fn.getPolygonVertices(poly_id))
                poly_verts_cache[poly_id] = poly_vids
            best_v = poly_vids[0]
            best_d2 = float("inf")
            for vid in poly_vids:
                vx, vy, vz = vtx_positions[vid]
                dx = vx - mx
                dy = vy - my
                dz = vz - mz
                d2 = dx * dx + dy * dy + dz * dz
                if d2 < best_d2:
                    best_d2 = d2
                    best_v = vid
            return best_v
        except Exception:
            return None

    changed_vids, new_list, org_list = compute_mirrored_weights_for_targets(
        vtx_positions=vtx_positions,
        all_weights=all_weights,
        target_to_src_inf_map=target_to_src_map,
        full_mirror_inf_map=full_mirror_map,
        mirror_center_x=center_x,
        target_side_sign=side_sign,
        nearest_vertex_fn=_nearest_vtx_via_mesh,
    )

    if changed_vids:
        _apply_vertex_weights_undoable(mesh_node, skin_fn, changed_vids, new_list, org_list, inf_count)

    return len(changed_vids), matched_pairs

def _auto_bind_new_weights_preserving_existing(mesh_node, skin_cluster, target_joints):
    """一時複製メッシュの距離ベース自動バインドから対象ジョイント分のみ抽出し、既存ウェイトを保護しつつ合成する。"""
    if oma2 is None:
        return 0

    shape_dag = _get_visible_mesh_shape_dag_for_bind(mesh_node)
    if shape_dag is None:
        return 0

    skin_sel = om2.MGlobal.getSelectionListByName(skin_cluster)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    inf_dags = skin_fn.influenceObjects()
    inf_paths = [inf_dags[i].fullPathName() for i in range(len(inf_dags))]
    inf_count = len(inf_paths)
    if inf_count == 0:
        return 0

    inf_index_map = {p: idx for idx, p in enumerate(inf_paths)}
    target_indices = {inf_index_map[j] for j in target_joints if j in inf_index_map}
    if not target_indices:
        return 0

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = mesh_fn.numVertices
    if num_verts <= 0:
        return 0

    single_comp = om2.MFnSingleIndexedComponent()
    all_vtx_comp = single_comp.create(om2.MFn.kMeshVertComponent)
    single_comp.addElements(list(range(num_verts)))
    org_flat, _ = skin_fn.getWeights(shape_dag, all_vtx_comp)
    org_weights = [
        [float(org_flat[v * inf_count + c]) for c in range(inf_count)]
        for v in range(num_verts)
    ]

    max_inf = 4
    obey_max = False
    try:
        max_inf = int(cmds.getAttr(skin_cluster + ".maxInfluences"))
        obey_max = bool(cmds.getAttr(skin_cluster + ".maintainMaxInfluences"))
    except Exception:
        pass

    dup_node = None
    dup_skin = None
    try:
        dup_res = cmds.duplicate(mesh_node, returnRootsOnly=True) or []
        if not dup_res:
            return 0
        dup_node = cmds.ls(dup_res[0], long=True)[0]
        # 複製に付随した子トランスフォームがあれば削除してクリーンにする
        dup_children = cmds.listRelatives(dup_node, children=True, type="transform", fullPath=True) or []
        if dup_children:
            cmds.delete(dup_children)

        dup_skin = cmds.skinCluster(
            inf_paths,
            dup_node,
            toSelectedBones=True,
            bindMethod=0,
            normalizeWeights=1,
            maximumInfluences=max(1, max_inf),
            obeyMaxInfluences=obey_max,
        )[0]

        dup_dag = _get_visible_mesh_shape_dag_for_bind(dup_node)
        dup_skin_sel = om2.MGlobal.getSelectionListByName(dup_skin)
        dup_skin_fn = oma2.MFnSkinCluster(dup_skin_sel.getDependNode(0))
        dup_inf_dags = dup_skin_fn.influenceObjects()
        dup_inf_paths = [dup_inf_dags[i].fullPathName() for i in range(len(dup_inf_dags))]
        dup_inf_cnt = len(dup_inf_paths)

        dup_to_org = {}
        for d_idx, dp in enumerate(dup_inf_paths):
            if dp in inf_index_map:
                dup_to_org[d_idx] = inf_index_map[dp]

        dup_comp_fn = om2.MFnSingleIndexedComponent()
        dup_vtx_comp = dup_comp_fn.create(om2.MFn.kMeshVertComponent)
        dup_comp_fn.addElements(list(range(num_verts)))
        dup_flat, _ = dup_skin_fn.getWeights(dup_dag, dup_vtx_comp)
    finally:
        if dup_node and cmds.objExists(dup_node):
            try:
                cmds.delete(dup_node)
            except Exception:
                pass

    changed_vids = []
    new_list = []
    org_list = []

    for v in range(num_verts):
        base = v * dup_inf_cnt
        added_map = {}
        added_sum = 0.0
        for d_idx, o_idx in dup_to_org.items():
            if o_idx in target_indices:
                w = float(dup_flat[base + d_idx])
                if w > 1e-4:
                    added_map[o_idx] = w
                    added_sum += w

        if added_sum <= 1e-4:
            continue

        org_w = org_weights[v]
        new_w = list(org_w)
        other_sum = sum(org_w[i] for i in range(inf_count) if i not in target_indices)

        if added_sum >= 1.0 or other_sum <= 1e-9:
            inv_add = 1.0 / added_sum
            for i in range(inf_count):
                new_w[i] = added_map.get(i, 0.0) * inv_add
        else:
            remain = 1.0 - added_sum
            scale_other = remain / other_sum
            for i in range(inf_count):
                if i in target_indices:
                    new_w[i] = added_map.get(i, 0.0)
                else:
                    new_w[i] = org_w[i] * scale_other

        if any(abs(a - b) > 1e-9 for a, b in zip(new_w, org_w)):
            changed_vids.append(v)
            new_list.append(new_w)
            org_list.append(list(org_w))

    if changed_vids:
        _apply_vertex_weights_undoable(mesh_node, skin_fn, changed_vids, new_list, org_list, inf_count)

    return len(changed_vids)

def safe_bind_joints_to_meshes(
    target_joints,
    target_meshes=None,
    mode="mirror_opposite",
    unlock_added=True,
):
    """選択ジョイント（子階層含む）を既存ウェイトを保護しながら対象メッシュへ安全にバインドする。"""
    joints = []
    seen_j = set()
    for jnt in (target_joints or []):
        if cmds.objExists(jnt) and cmds.nodeType(jnt) == "joint":
            long_j = (cmds.ls(jnt, long=True) or [jnt])[0]
            if long_j not in seen_j:
                seen_j.add(long_j)
                joints.append(long_j)
    if not joints:
        raise RuntimeError("バインド対象のジョイントが見つかりません。")

    meshes = []
    seen_m = set()
    for mesh in (target_meshes or []):
        if cmds.objExists(mesh):
            long_m = (cmds.ls(mesh, long=True) or [mesh])[0]
            if long_m not in seen_m:
                seen_m.add(long_m)
                meshes.append(long_m)

    # メッシュ未選択時は同一スケルトンを共有するスキニング済みメッシュを自動検出する
    if not meshes:
        meshes = find_meshes_sharing_skeleton(joints)
    if not meshes:
        raise RuntimeError("対象メッシュが見つかりません。ジョイントと一緒にメッシュを選択して実行してください。")

    orig_sel = cmds.ls(sl=True, long=True) or []
    result = {
        "meshes": list(meshes),
        "target_joints": list(joints),
        "newly_bound_meshes": [],
        "added_influences": [],
        "already_bound_count": 0,
        "weighted_vertices": 0,
        "matched_pairs": [],
        "mode": mode,
    }

    try:
        for mesh_node in meshes:
            skin_cluster = _get_skin_cluster_for_mesh_bind(mesh_node)
            if not skin_cluster:
                # 未バインドメッシュは通常バインドを実行する
                cmds.skinCluster(joints, mesh_node, toSelectedBones=True, normalizeWeights=1)
                result["newly_bound_meshes"].append(mesh_node)
                continue

            existing_infs = cmds.ls(cmds.skinCluster(skin_cluster, q=True, inf=True) or [], long=True) or []
            existing_set = set(existing_infs)
            missing_joints = [j for j in joints if j not in existing_set]
            result["already_bound_count"] += len(joints) - len(missing_joints)

            if missing_joints:
                # 既存ウェイトを崩さないよう lockWeights=True, weight=0.0 で安全にインフルエンス追加する
                cmds.skinCluster(
                    skin_cluster,
                    edit=True,
                    addInfluence=missing_joints,
                    lockWeights=True,
                    useGeometry=False,
                    weight=0.0,
                    polySmoothness=0.0,
                )
                result["added_influences"].extend(missing_joints)

            if unlock_added:
                for jnt in joints:
                    attr = jnt + ".liw"
                    if cmds.objExists(attr):
                        try:
                            if cmds.getAttr(attr, settable=True):
                                cmds.setAttr(attr, False)
                        except Exception:
                            pass

            if mode == "mirror_opposite":
                vtx_cnt, pairs = _mirror_weights_from_opposite_bones(mesh_node, skin_cluster, joints)
                result["weighted_vertices"] += vtx_cnt
                for pair in pairs:
                    if pair not in result["matched_pairs"]:
                        result["matched_pairs"].append(pair)
            elif mode == "auto_bind_new":
                vtx_cnt = _auto_bind_new_weights_preserving_existing(mesh_node, skin_cluster, joints)
                result["weighted_vertices"] += vtx_cnt
            # add_zero_only の場合は wt=0 追加のみ実行して終了する
    finally:
        if orig_sel:
            existing_orig = [n for n in orig_sel if cmds.objExists(n)]
            if existing_orig:
                try:
                    cmds.select(existing_orig, replace=True)
                except Exception:
                    pass

    return result


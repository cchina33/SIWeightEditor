# -*- coding: utf-8 -*-
"""未ウェイトメッシュ検出・ジョイント階層取得・一括バインド処理。"""

import datetime as dt
import json
import os

from maya import cmds
import maya.api.OpenMaya as om2
try:
    import maya.api.OpenMayaAnim as oma2
except Exception:
    oma2 = None

from ...helpers.dag import (
    get_visible_mesh_dag as _get_visible_mesh_dag_for_unweighted,
    is_dag_visible as _is_dag_visible,
)
from .joint_common import _dag_depth
from .skin_bind import _get_skin_cluster_for_mesh_bind, _set_weights_without_norm_warning


def find_unweighted_meshes(include_zero_weight_skinned=True, exclude_hidden=True):
    """シーン内でウェイトが一つも入っていないポリゴンメッシュ一覧を返す。"""
    shapes = cmds.ls(type="mesh", noIntermediate=True, long=True) or []
    seen_transforms = set()
    results = []

    for shape in shapes:
        if not cmds.objExists(shape):
            continue
        parents = cmds.listRelatives(shape, parent=True, fullPath=True) or []
        if not parents:
            continue
        mesh_long = parents[0]
        if mesh_long in seen_transforms or not cmds.objExists(mesh_long):
            continue
        seen_transforms.add(mesh_long)

        shape_dag = _get_visible_mesh_dag_for_unweighted(mesh_long)
        if shape_dag is None:
            continue
        if exclude_hidden and not _is_dag_visible(mesh_long, shape_dag=shape_dag):
            continue
        try:
            vtx_count = int(om2.MFnMesh(shape_dag).numVertices)
        except Exception:
            vtx_count = 0
        if vtx_count <= 0:
            continue

        sc = _get_skin_cluster_for_mesh_bind(mesh_long)
        if not sc:
            results.append({
                "mesh_long": mesh_long,
                "mesh_short": mesh_long.split("|")[-1],
                "status": "unbound",
                "vertex_count": vtx_count,
                "skin_cluster": None,
            })
            continue

        if not include_zero_weight_skinned or oma2 is None:
            continue

        # スキンクラスタが存在する場合でも、全頂点ウェイト最大値がほぼ 0 ならウェイト無しとして検出する
        try:
            skin_sel = om2.MGlobal.getSelectionListByName(sc)
            skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
            infs = skin_fn.influenceObjects()
            if len(infs) == 0:
                is_all_zero = True
            else:
                comp_fn = om2.MFnSingleIndexedComponent()
                vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
                comp_fn.setCompleteData(vtx_count)
                flat_w, _ = skin_fn.getWeights(shape_dag, vtx_comp)
                is_all_zero = (len(flat_w) == 0) or (max(flat_w) <= 1e-6)
        except Exception:
            is_all_zero = False

        if is_all_zero:
            results.append({
                "mesh_long": mesh_long,
                "mesh_short": mesh_long.split("|")[-1],
                "status": "zero_weight",
                "vertex_count": vtx_count,
                "skin_cluster": sc,
            })

    results.sort(key=lambda item: (0 if item["status"] == "unbound" else 1, item["mesh_short"].lower()))
    return results

def list_scene_joints_hierarchy():
    """シーン内の全ジョイントを階層順（親→子・深さ付き）で返す。"""
    all_joints = cmds.ls(type="joint", long=True) or []
    if not all_joints:
        return []
    joint_set = set(all_joints)
    children_map = {}
    roots = []

    for jnt in all_joints:
        parents = cmds.listRelatives(jnt, parent=True, type="joint", fullPath=True) or []
        parent_jnt = parents[0] if (parents and parents[0] in joint_set) else None
        if parent_jnt is None:
            roots.append(jnt)
        else:
            children_map.setdefault(parent_jnt, []).append(jnt)

    roots.sort(key=lambda p: p.split("|")[-1].lower())
    for k in children_map:
        children_map[k].sort(key=lambda p: p.split("|")[-1].lower())

    ordered = []

    def _walk(node, depth, parent_short):
        short_name = node.split("|")[-1]
        ordered.append({
            "joint_long": node,
            "joint_short": short_name,
            "parent_short": parent_short or "",
            "depth": depth,
        })
        for child in children_map.get(node, []):
            _walk(child, depth + 1, short_name)

    for root in roots:
        _walk(root, 0, "")

    return ordered

def bind_unweighted_meshes_to_joints(
    target_meshes,
    target_joints,
    assign_mode="rigid_single",
    include_children=False,
    unlock_influences=True,
):
    """ウェイトが入っていないメッシュ群を指定ボーン群へ安全にバインド・ウェイト割り当てする。"""
    meshes = []
    seen_m = set()
    for m in (target_meshes or []):
        if m and cmds.objExists(m) and m not in seen_m:
            seen_m.add(m)
            meshes.append(m)
    if not meshes:
        raise RuntimeError("バインド対象のメッシュが指定されていません。")

    joints = []
    seen_j = set()
    for j in (target_joints or []):
        if not j or not cmds.objExists(j) or cmds.nodeType(j) != "joint":
            continue
        if j not in seen_j:
            seen_j.add(j)
            joints.append(j)
        if include_children:
            desc = cmds.listRelatives(j, allDescendents=True, type="joint", fullPath=True) or []
            for child in desc:
                if child not in seen_j and cmds.objExists(child):
                    seen_j.add(child)
                    joints.append(child)
    joints.sort(key=_dag_depth)
    if not joints:
        raise RuntimeError("割り当て先のジョイントが指定されていません。")

    orig_sel = cmds.ls(sl=True, long=True) or []
    joint_pos_map = {}
    for jnt in joints:
        try:
            pos = cmds.xform(jnt, q=True, ws=True, t=True)
            joint_pos_map[jnt] = (float(pos[0]), float(pos[1]), float(pos[2]))
        except Exception:
            joint_pos_map[jnt] = (0.0, 0.0, 0.0)

    newly_bound = []
    updated_meshes = []
    total_vertices = 0

    try:
        for mesh_long in meshes:
            shape_dag = _get_visible_mesh_dag_for_unweighted(mesh_long)
            if shape_dag is None:
                continue
            mesh_fn = om2.MFnMesh(shape_dag)
            vtx_count = int(mesh_fn.numVertices)
            if vtx_count <= 0:
                continue

            sc = _get_skin_cluster_for_mesh_bind(mesh_long)
            was_unbound = not bool(sc)

            if was_unbound:
                # 親子メッシュ同士が単一スキンクラスタへ巻き込まれないよう直下の子ノードを一時退避する
                from ... import common as _common
                # 未使用の中間メッシュシェイプがあれば事前に整理する
                for sh in (cmds.listRelatives(mesh_long, shapes=True, fullPath=True, type="mesh") or []):
                    try:
                        if cmds.getAttr(sh + ".intermediateObject"):
                            if not (cmds.listConnections(sh, source=True, destination=True) or []):
                                cmds.delete(sh)
                    except Exception:
                        pass
                dummy = _common.TemporaryReparent().main(mode="create")
                try:
                    _common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="cut")
                    sc_list = cmds.skinCluster(
                        joints,
                        mesh_long,
                        toSelectedBones=True,
                        bindMethod=0,
                        normalizeWeights=1,
                    )
                    sc = sc_list[0] if sc_list else None
                finally:
                    try:
                        _common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="parent")
                    except Exception:
                        pass
                    try:
                        _common.TemporaryReparent().main(dummyParent=dummy, mode="delete")
                    except Exception:
                        pass
                verified_sc = _get_skin_cluster_for_mesh_bind(mesh_long)
                if not verified_sc:
                    raise RuntimeError("スキンクラスタの作成確認に失敗しました: {0}".format(mesh_long))
                sc = verified_sc
                newly_bound.append(mesh_long)
            else:
                existing_infs = cmds.ls(cmds.skinCluster(sc, q=True, inf=True) or [], long=True) or []
                existing_set = set(existing_infs)
                missing = [j for j in joints if j not in existing_set]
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
                updated_meshes.append(mesh_long)

            if unlock_influences:
                for jnt in joints:
                    attr = jnt + ".liw"
                    if cmds.objExists(attr):
                        try:
                            if cmds.getAttr(attr, settable=True):
                                cmds.setAttr(attr, False)
                        except Exception:
                            pass

            # 割り当て方式に応じて OpenMaya API 2.0 でウェイトを一括設定する
            if assign_mode in ("rigid_single", "auto_bind") and oma2 is not None:
                # 新規バインド＋auto_bind の場合は Maya の近接バインド結果をそのまま活かす
                need_manual_weights = (assign_mode == "rigid_single") or (not was_unbound)
                if need_manual_weights:
                    skin_sel = om2.MGlobal.getSelectionListByName(sc)
                    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
                    inf_dags = skin_fn.influenceObjects()
                    inf_count = len(inf_dags)
                    inf_index_map = {}
                    for idx in range(inf_count):
                        full_p = inf_dags[idx].fullPathName()
                        inf_index_map[full_p] = idx
                        inf_index_map[full_p.split("|")[-1]] = idx

                    target_inf_entries = []
                    for jnt in joints:
                        idx = inf_index_map.get(jnt)
                        if idx is None:
                            idx = inf_index_map.get(jnt.split("|")[-1])
                        if idx is not None:
                            target_inf_entries.append((idx, joint_pos_map[jnt]))

                    if target_inf_entries:
                        shape_dag = _get_visible_mesh_dag_for_unweighted(mesh_long)
                        mesh_pts = om2.MFnMesh(shape_dag).getPoints(om2.MSpace.kWorld)
                        inf_indices = om2.MIntArray(list(range(inf_count)))
                        comp_fn = om2.MFnSingleIndexedComponent()
                        vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
                        comp_fn.setCompleteData(vtx_count)

                        flat_weights = om2.MDoubleArray(vtx_count * inf_count, 0.0)
                        if assign_mode == "rigid_single" and len(target_inf_entries) == 1:
                            only_idx = target_inf_entries[0][0]
                            for vid in range(vtx_count):
                                flat_weights[vid * inf_count + only_idx] = 1.0
                        elif assign_mode == "rigid_single":
                            for vid in range(vtx_count):
                                pt = mesh_pts[vid]
                                best_idx = target_inf_entries[0][0]
                                best_d2 = float("inf")
                                for idx, jp in target_inf_entries:
                                    dx = pt.x - jp[0]
                                    dy = pt.y - jp[1]
                                    dz = pt.z - jp[2]
                                    d2 = dx * dx + dy * dy + dz * dz
                                    if d2 < best_d2:
                                        best_d2 = d2
                                        best_idx = idx
                                flat_weights[vid * inf_count + best_idx] = 1.0
                        else:
                            # 既存ウェイト 0 スキンへの auto_bind は最寄り最大 4 本への距離逆二乗加重で滑らかに割り当てる
                            for vid in range(vtx_count):
                                pt = mesh_pts[vid]
                                scored = []
                                for idx, jp in target_inf_entries:
                                    dx = pt.x - jp[0]
                                    dy = pt.y - jp[1]
                                    dz = pt.z - jp[2]
                                    d2 = dx * dx + dy * dy + dz * dz
                                    scored.append((d2, idx))
                                scored.sort(key=lambda item: item[0])
                                top_k = scored[: min(4, len(scored))]
                                base = vid * inf_count
                                if top_k[0][0] < 1e-10:
                                    flat_weights[base + top_k[0][1]] = 1.0
                                else:
                                    inv_list = [(idx, 1.0 / (d2 + 1e-6)) for d2, idx in top_k]
                                    total_inv = sum(w for _, w in inv_list)
                                    for idx, w in inv_list:
                                        flat_weights[base + idx] = w / total_inv

                        _set_weights_without_norm_warning(
                            skin_fn, shape_dag, vtx_comp, inf_indices, flat_weights
                        )

            try:
                cmds.dgdirty(mesh_long)
            except Exception:
                pass
            total_vertices += vtx_count
    finally:
        if orig_sel:
            existing_sel = [n for n in orig_sel if cmds.objExists(n)]
            if existing_sel:
                try:
                    cmds.select(existing_sel, replace=True)
                except Exception:
                    pass

    return {
        "newly_bound_meshes": newly_bound,
        "updated_meshes": updated_meshes,
        "target_joints": joints,
        "total_vertices": total_vertices,
        "assign_mode": assign_mode,
    }

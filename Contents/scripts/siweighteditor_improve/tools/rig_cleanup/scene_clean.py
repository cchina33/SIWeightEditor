# -*- coding: utf-8 -*-
"""メッシュおよびシーン全体のクリーンアップ実行ヘルパー。"""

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

from .joint_common import _dag_depth, cleanup_orphaned_bind_poses


def run_mesh_cleanup(
    meshes,
    select_only=True,
    quads=False,
    nsided=True,
    concave=True,
    holed=True,
    nonplanar=False,
    zero_geom=False,
    zero_edge=False,
    nonmanifold=True,
    lamina=True,
    keep_history=False,
):
    """Maya 標準の polyCleanupArgList 4 を用いてメッシュの検出またはテッセレーション修正を行う。"""
    if not meshes:
        return {"matched_count": 0, "matched_items": []}

    args = [
        "0",                               # 選択メッシュのみ対象
        "1" if select_only else "0",       # 1=検出選択のみ / 0=自動修正
        "1" if keep_history else "0",      # コンストラクションヒストリ保持
        "1" if quads else "0",             # 4-sided faces
        "1" if nsided else "0",            # Faces with more than 4 sides
        "1" if concave else "0",           # Concave faces
        "1" if holed else "0",             # Faces with holes
        "1" if nonplanar else "0",         # Non-planar faces
        "1" if zero_geom else "0",         # Faces with zero geometry area
        "1e-05",                           # zeroGeomTol
        "1" if zero_edge else "0",         # Edges with zero length
        "1e-05",                           # zeroEdgeTol
        "0",                               # Faces with zero map area
        "1e-05",                           # zeroMapTol
        "0",                               # sharedUVs
        "1" if nonmanifold else "0",       # Nonmanifold geometry（法線・ジオメトリ修正）
        "1" if lamina else "0",            # Lamina faces
    ]

    mel_arg_str = ", ".join('"{0}"'.format(a) for a in args)
    mel_cmd = "polyCleanupArgList 4 {{ {0} }};".format(mel_arg_str)

    cmds.select(meshes, replace=True)
    mel.eval(mel_cmd)

    if select_only:
        matched = cmds.ls(sl=True, flatten=True) or []
        # 対象コンポーネントが 0 件のときはオブジェクト自体が残る場合があるため除外して数える
        comp_matched = [m for m in matched if "." in m]
        return {"matched_count": len(comp_matched), "matched_items": comp_matched}

    cmds.select(meshes, replace=True)
    return {"matched_count": 0, "matched_items": []}

def scan_scene_cleanup_targets():
    """シーン内のクリーンアップ候補（未使用中間シェイプ・孤立 bindPose・未知ノード・空グループ）を診断する。"""
    unused_intermediates = []
    for shape in cmds.ls(type="mesh", long=True) or []:
        try:
            if cmds.getAttr(shape + ".intermediateObject"):
                conns = cmds.listConnections(shape, source=True, destination=True) or []
                if not conns:
                    unused_intermediates.append(shape)
        except Exception:
            pass

    orphaned_bind_poses = []
    for dp in cmds.ls(type="dagPose") or []:
        try:
            if not cmds.getAttr(dp + ".bindPose"):
                continue
            skins = cmds.listConnections(dp + ".message", type="skinCluster", source=False, destination=True) or []
            if not skins:
                orphaned_bind_poses.append(dp)
        except Exception:
            pass

    unknown_nodes = []
    for utype in ("unknown", "unknownDag"):
        found = cmds.ls(type=utype) or []
        for node in found:
            if not cmds.referenceQuery(node, isNodeReferenced=True):
                unknown_nodes.append(node)

    default_cameras = {"|persp", "|top", "|front", "|side"}
    empty_groups = []
    for xf in cmds.ls(type="transform", long=True) or []:
        if xf in default_cameras:
            continue
        try:
            if cmds.referenceQuery(xf, isNodeReferenced=True):
                continue
            children = cmds.listRelatives(xf, children=True) or []
            if children:
                continue
            conns = cmds.listConnections(xf, source=True, destination=True) or []
            if conns:
                continue
            empty_groups.append(xf)
        except Exception:
            pass

    return {
        "unused_intermediates": unused_intermediates,
        "orphaned_bind_poses": orphaned_bind_poses,
        "unknown_nodes": unknown_nodes,
        "empty_groups": empty_groups,
    }

def run_scene_cleanup(
    clean_intermediates=True,
    clean_bind_poses=True,
    clean_unknown=True,
    clean_empty_groups=False,
    clean_unused_shading=False,
):
    """選択された項目についてシーンクリーンアップを実行し、削除件数レポートを返す。"""
    scan = scan_scene_cleanup_targets()
    report = {
        "unused_intermediates": 0,
        "orphaned_bind_poses": 0,
        "unknown_nodes": 0,
        "empty_groups": 0,
        "unused_shading": 0,
    }

    if clean_intermediates:
        for node in scan["unused_intermediates"]:
            if cmds.objExists(node):
                try:
                    cmds.delete(node)
                    report["unused_intermediates"] += 1
                except Exception:
                    pass

    if clean_bind_poses:
        removed = cleanup_orphaned_bind_poses()
        report["orphaned_bind_poses"] = len(removed)

    if clean_unknown:
        for node in scan["unknown_nodes"]:
            if cmds.objExists(node):
                try:
                    cmds.lockNode(node, lock=False)
                except Exception:
                    pass
                try:
                    cmds.delete(node)
                    report["unknown_nodes"] += 1
                except Exception:
                    pass

    if clean_empty_groups:
        # 深い階層から順に削除する
        groups = sorted(scan["empty_groups"], key=_dag_depth, reverse=True)
        for grp in groups:
            if cmds.objExists(grp):
                try:
                    children = cmds.listRelatives(grp, children=True) or []
                    if not children:
                        cmds.delete(grp)
                        report["empty_groups"] += 1
                except Exception:
                    pass

    if clean_unused_shading:
        try:
            res = mel.eval("MLdeleteUnused;")
            report["unused_shading"] = int(res) if res is not None else 0
        except Exception:
            pass

    return report

# -*- coding: utf-8 -*-
"""ポリゴンコンポーネント変換・インデックス解析・選択頂点収集ヘルパー（Layer 1）。"""

from collections import defaultdict
import re

from maya import cmds
import maya.api.OpenMaya as om2

from .dag import get_visible_mesh_dag


COMP_INDEX_RE = re.compile(r"\.(?:f|e|vtx)\[(\d+)\]$")


def conv_comp(obj, mode=""):
    """指定種別（edge / face / vtx / uv / vf）へポリゴンコンポーネントを変換して展開する。"""
    comp = None
    if mode == "edge":
        comp = cmds.polyListComponentConversion(obj, te=True)
        comp = cmds.filterExpand(comp, sm=32)
    elif mode == "face":
        comp = cmds.polyListComponentConversion(obj, tf=True)
        comp = cmds.filterExpand(comp, sm=34)
    elif mode == "vtx":
        comp = cmds.polyListComponentConversion(obj, tv=True)
        comp = cmds.filterExpand(comp, sm=31)
    elif mode == "uv":
        comp = cmds.polyListComponentConversion(obj, tuv=True)
        comp = cmds.filterExpand(comp, sm=35)
    elif mode == "vf":
        comp = cmds.polyListComponentConversion(obj, tvf=True)
        comp = cmds.filterExpand(comp, sm=70)
    return comp


def parse_component_indices(raw_items):
    """polyInfo 等の返り値からコンポーネント番号の集合を抽出する。"""
    if not raw_items:
        return set()
    flattened = cmds.ls(raw_items, flatten=True) or []
    indices = set()
    for entry in flattened:
        m = COMP_INDEX_RE.search(str(entry))
        if m:
            indices.add(int(m.group(1)))
    return indices


def has_viewport_component_selection():
    """現在のビューポート選択に頂点・エッジ・フェースが含まれるかを返す。"""
    try:
        selection = cmds.ls(sl=True, l=True) or []
    except Exception:
        return False
    for item in selection:
        if any(token in item for token in (".vtx[", ".e[", ".f[")):
            return True
    return False


def collect_selected_vertices_by_mesh(selection=None):
    """選択中の頂点コンポーネントから {メッシュフルパス: set(頂点番号)} を返す。"""
    raw_sel = list(selection) if selection is not None else (cmds.ls(sl=True, long=True) or [])
    vtx_items = [item for item in raw_sel if ".vtx[" in str(item)]
    if not vtx_items:
        return {}
    flattened = cmds.ls(vtx_items, flatten=True, long=True) or []
    by_mesh = {}
    for entry in flattened:
        s = str(entry)
        m = COMP_INDEX_RE.search(s)
        if not m:
            continue
        mesh_part = s.split(".", 1)[0]
        if cmds.objExists(mesh_part) and cmds.nodeType(mesh_part) == "mesh":
            parents = cmds.listRelatives(mesh_part, parent=True, fullPath=True) or []
            if parents:
                mesh_part = parents[0]
        by_mesh.setdefault(mesh_part, set()).add(int(m.group(1)))
    return by_mesh


def collect_selection_components_by_mesh():
    """現在の Maya 選択（頂点・エッジ・フェース）から {メッシュフルパス: ソート済み頂点ID一覧} を返す。"""
    slist = om2.MGlobal.getActiveSelectionList()
    it = om2.MItSelectionList(slist)
    mesh_vtx_map = defaultdict(set)

    while not it.isDone():
        try:
            dag, comp = it.getComponent()
        except Exception:
            it.next()
            continue
        if comp.isNull():
            it.next()
            continue

        shape_dag = om2.MDagPath(dag)
        if not shape_dag.node().hasFn(om2.MFn.kMesh):
            shape_dag = get_visible_mesh_dag(dag.fullPathName())
            if shape_dag is None:
                it.next()
                continue

        parents = cmds.listRelatives(shape_dag.fullPathName(), parent=True, fullPath=True) or []
        mesh_xform = parents[0] if parents else shape_dag.fullPathName()

        vids = []
        try:
            if comp.hasFn(om2.MFn.kMeshVertComponent):
                vids = list(om2.MFnSingleIndexedComponent(comp).getElements())
            elif comp.hasFn(om2.MFn.kMeshEdgeComponent):
                edge_it = om2.MItMeshEdge(shape_dag, comp)
                while not edge_it.isDone():
                    vids.append(int(edge_it.vertexId(0)))
                    vids.append(int(edge_it.vertexId(1)))
                    edge_it.next()
            elif comp.hasFn(om2.MFn.kMeshPolygonComponent):
                poly_it = om2.MItMeshPolygon(shape_dag, comp)
                while not poly_it.isDone():
                    for v in poly_it.getVertices():
                        vids.append(int(v))
                    poly_it.next()
        except Exception:
            vids = []

        if vids:
            mesh_vtx_map[mesh_xform].update(int(v) for v in vids)
        it.next()

    return {m: sorted(vs) for m, vs in mesh_vtx_map.items() if vs}

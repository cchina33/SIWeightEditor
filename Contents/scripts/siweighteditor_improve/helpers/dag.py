# -*- coding: utf-8 -*-
"""Maya DAG 階層解決・可視性判定・メッシュシェイプおよびスキンクラスタ取得ヘルパー（Layer 1）。"""

from maya import cmds
import maya.api.OpenMaya as om2


def dag_depth(dag_path):
    """DAG フルパスの階層深さを返す。"""
    return str(dag_path or "").count("|")


def resolve_long_name_cached(node_name, cache):
    """ノード名のフルパスをキャッシュ併用で解決する。"""
    cached = cache.get(node_name)
    if cached is not None:
        return cached
    if node_name.startswith("|"):
        cache[node_name] = node_name
        return node_name
    try:
        found = cmds.ls(node_name, long=True) or []
        resolved = found[0] if found else node_name
    except Exception:
        resolved = node_name
    cache[node_name] = resolved
    return resolved


def is_intermediate_shape(shape_path):
    """対象シェイプが中間オブジェクト（ShapeOrig 等）かどうかを返す。"""
    try:
        return bool(cmds.getAttr(shape_path + ".intermediateObject"))
    except Exception:
        return False


def get_visible_mesh_shape(transform_path):
    """トランスフォーム直下の非中間ポリゴンメッシュシェイプ（フルパス）を返す。"""
    shapes = cmds.listRelatives(transform_path, shapes=True, type="mesh", fullPath=True) or []
    for shp in shapes:
        if not is_intermediate_shape(shp):
            return shp
    return None


def get_visible_mesh_dag(mesh_path):
    """トランスフォームまたはメッシュ名から中間オブジェクト以外の可視メッシュ DAG を返す。"""
    try:
        sel = om2.MSelectionList()
        sel.add(mesh_path)
        dag_path = sel.getDagPath(0)
    except Exception:
        return None

    if dag_path.node().hasFn(om2.MFn.kMesh):
        return dag_path

    shape_count = dag_path.numberOfShapesDirectlyBelow()
    fallback_dag = None
    for idx in range(shape_count):
        shape_dag = om2.MDagPath(dag_path)
        try:
            shape_dag.extendToShape(idx)
        except Exception:
            continue
        if not shape_dag.node().hasFn(om2.MFn.kMesh):
            continue
        try:
            if om2.MFnDagNode(shape_dag).isIntermediateObject:
                continue
        except Exception:
            pass
        if fallback_dag is None:
            fallback_dag = shape_dag
        try:
            if om2.MFnDagNode(shape_dag).isVisible():
                return shape_dag
        except Exception:
            return shape_dag
    return fallback_dag


def is_dag_visible(mesh_long, shape_dag=None):
    """対象メッシュがビューポート上で表示状態か判定する（自身・シェイプ・親階層・描画オーバーライド含む）。"""
    if shape_dag is not None and hasattr(shape_dag, "isVisible"):
        try:
            if not shape_dag.isVisible():
                return False
        except Exception:
            pass

    check_nodes = []
    parts = [p for p in str(mesh_long).split("|") if p]
    cur_path = ""
    for part in parts:
        cur_path += "|" + part
        check_nodes.append(cur_path)

    if shape_dag is not None:
        try:
            sh_path = shape_dag.fullPathName()
            if sh_path and sh_path not in check_nodes:
                check_nodes.append(sh_path)
        except Exception:
            pass

    for node in check_nodes:
        if not cmds.objExists(node):
            continue
        vis_attr = node + ".visibility"
        if cmds.objExists(vis_attr):
            try:
                if not cmds.getAttr(vis_attr):
                    return False
            except Exception:
                pass
        ov_en_attr = node + ".overrideEnabled"
        ov_vis_attr = node + ".overrideVisibility"
        if cmds.objExists(ov_en_attr) and cmds.objExists(ov_vis_attr):
            try:
                if cmds.getAttr(ov_en_attr) and not cmds.getAttr(ov_vis_attr):
                    return False
            except Exception:
                pass
    return True


def get_skin_cluster_for_mesh(mesh_node):
    """指定メッシュに接続されているスキンクラスタ名を返す（未バインド時は None）。"""
    if not mesh_node or not cmds.objExists(mesh_node):
        return None
    for prune in (True, False):
        try:
            hist = cmds.listHistory(mesh_node, pruneDagObjects=prune) or []
            skins = cmds.ls(hist, type="skinCluster") or []
            if skins:
                return skins[0]
        except Exception:
            continue
    return None


def get_selected_polygon_transforms(include_components=False):
    """現在の選択からポリゴンメッシュのトランスフォーム一覧を選択順で返す。"""
    sel = cmds.ls(sl=True, long=True) or []
    meshes = []
    for item in sel:
        if "." in item:
            if not include_components:
                continue
            node = item.split(".")[0]
        else:
            node = item
        if not cmds.objExists(node):
            continue
        ntype = cmds.nodeType(node)
        if ntype == "mesh":
            parents = cmds.listRelatives(node, parent=True, fullPath=True) or []
            if parents and parents[0] not in meshes:
                meshes.append(parents[0])
        elif ntype == "transform":
            shapes = cmds.listRelatives(node, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
            if shapes and node not in meshes:
                meshes.append(node)
    return meshes


def search_polygon_mesh(objects, search_children=False, full_path=False, mesh=True, nurbs=False):
    """渡されたノード群（任意で子階層含む）からポリゴンメッシュ／NURBS を持つトランスフォーム一覧を返す。"""
    nodes = list(objects) if isinstance(objects, list) else [objects]
    if search_children:
        for node in list(nodes):
            try:
                children = cmds.listRelatives(node, ad=True, c=True, typ="transform", fullPath=full_path, s=False)
            except Exception:
                children = None
            if children:
                nodes = nodes + children

    found = []
    for node in nodes:
        if mesh:
            try:
                if cmds.listRelatives(node, s=True, pa=True, type="mesh", fullPath=True):
                    found.append(node)
            except Exception:
                pass
        if nurbs:
            try:
                if cmds.listRelatives(node, s=True, pa=True, type="nurbsSurface", fullPath=True):
                    found.append(node)
            except Exception:
                pass
    return found

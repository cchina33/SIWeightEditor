# -*- coding: utf-8 -*-
"""ポーズモデル修正コア：2姿勢スナップショット・事前検証・ハイブリッド逆スキニング変換・Aポーズ復元・修正破棄。"""

import contextlib
import datetime as dt
import math
import os

from maya import cmds
import maya.api.OpenMaya as om2
import maya.api.OpenMayaAnim as oma2
import maya.api.OpenMayaRender as omr

from ... import common
from .. import rig_cleanup_helper
from ..model_edit import core as model_edit_core
from . import math_utils
from . import storage


WEIGHT_EPSILON = 1e-6
IGNORED_HISTORY_TYPES = {
    "mesh",
    "transform",
    "skinCluster",
    "tweak",
    "groupParts",
    "groupId",
    "objectSet",
    "shadingEngine",
    "dagPose",
    "materialInfo",
    "nodeGraphEditorInfo",
    "displayLayer",
    "renderLayer",
    "componentTag",
}


def _get_dag_path_om2(node_path):
    """ノード名から OpenMaya API 2.0 の MDagPath を返す。"""
    sel = om2.MSelectionList()
    sel.add(node_path)
    return sel.getDagPath(0)


@contextlib.contextmanager
def _suspend_auto_keyframe():
    """一時的なフレーム移動や形状操作中に autoKeyframe を停止し、終了後に元状態へ戻す。"""
    prev_state = None
    try:
        prev_state = bool(cmds.autoKeyframe(query=True, state=True))
        if prev_state:
            cmds.autoKeyframe(state=False)
    except Exception:
        prev_state = None
    try:
        yield
    finally:
        if prev_state is True:
            try:
                cmds.autoKeyframe(state=True)
            except Exception:
                pass


def _matrix_to_flat16(m):
    """OpenMaya MMatrix を長さ 16 の float リストへ変換する。"""
    return [float(m.getElement(r, c)) for r in range(4) for c in range(4)]


def get_joint_world_matrix_flat16_om2(joint_path):
    """ジョイントのワールド変換行列（内部 cm 単位）を OpenMaya で取得し 16 要素リストで返す。"""
    dag = _get_dag_path_om2(joint_path)
    return _matrix_to_flat16(dag.inclusiveMatrix())


def get_mesh_geometry_om2(mesh_long):
    """OpenMaya API 2.0（内部 cm / MSpace.kWorld）で頂点座標・頂点法線・ポリゴン接続を取得する。"""
    shape_dag = model_edit_core._get_visible_mesh_dag(mesh_long)
    if shape_dag is None:
        raise RuntimeError("No visible mesh shape found: {0}".format(mesh_long))
    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = mesh_fn.numVertices
    if num_verts <= 0:
        raise RuntimeError("Mesh has zero vertices: {0}".format(mesh_long))
    om_pts = mesh_fn.getPoints(om2.MSpace.kWorld)
    points = [[float(p.x), float(p.y), float(p.z)] for p in om_pts]
    om_norms = mesh_fn.getVertexNormals(True, om2.MSpace.kWorld)
    normals = [list(math_utils.vec_normalize((float(n.x), float(n.y), float(n.z)))) for n in om_norms]
    poly_counts, poly_connects = mesh_fn.getVertices()
    return {
        "shape_dag": shape_dag,
        "mesh_fn": mesh_fn,
        "vertex_count": int(num_verts),
        "points": points,
        "normals": normals,
        "poly_counts": [int(c) for c in poly_counts],
        "poly_connects": [int(i) for i in poly_connects],
    }


def _get_skin_bind_pre_matrices_om2(skin_fn, inf_dags):
    """skinCluster.bindPreMatrix から各インフルエンスの 4x4 バインド逆行列を OpenMaya で取得する。"""
    bp_array_plug = skin_fn.findPlug("bindPreMatrix", False)
    result = []
    for inf_dag in inf_dags:
        log_idx = int(skin_fn.indexForInfluenceObject(inf_dag))
        elem_plug = bp_array_plug.elementByLogicalIndex(log_idx)
        m_obj = elem_plug.asMObject()
        m_mat = om2.MFnMatrixData(m_obj).matrix()
        result.append(m_mat)
    return result


def _matrix_diff_pos_and_rot_deg(mat_a, mat_b):
    """2 つの 4x4 MMatrix 間の並進距離（cm）と回転角差（度）を返す。"""
    dx = float(mat_a.getElement(3, 0)) - float(mat_b.getElement(3, 0))
    dy = float(mat_a.getElement(3, 1)) - float(mat_b.getElement(3, 1))
    dz = float(mat_a.getElement(3, 2)) - float(mat_b.getElement(3, 2))
    pos_diff = math.sqrt(dx * dx + dy * dy + dz * dz)

    # 純粋回転成分の相対トレースから回転角差を求める
    ra = om2.MTransformationMatrix(mat_a).rotation(asQuaternion=True)
    rb = om2.MTransformationMatrix(mat_b).rotation(asQuaternion=True)
    q_rel = ra.inverse() * rb
    w_clamped = max(-1.0, min(1.0, abs(float(q_rel.w))))
    rot_deg = math.degrees(2.0 * math.acos(w_clamped))
    return pos_diff, rot_deg


def detect_other_deformers(mesh_long):
    """skinCluster / tweak 以外のデフォーマ（blendShape, cluster, ffd 等）を検出して [(node, type), ...] を返す。"""
    found = []
    seen = set()
    try:
        hist = cmds.listHistory(mesh_long, pruneDagObjects=True) or []
    except Exception:
        hist = []
    for node in hist:
        if not node or node in seen or not cmds.objExists(node):
            continue
        seen.add(node)
        try:
            ntype = cmds.nodeType(node)
        except Exception:
            continue
        if ntype in IGNORED_HISTORY_TYPES:
            continue
        try:
            inherited = cmds.nodeType(node, inherited=True) or []
        except Exception:
            inherited = []
        if "geometryFilter" in inherited:
            found.append((node, ntype))
    return found


def check_bind_pose_mismatch(skin_fn, inf_dags, current_base_matrices_flat16, bbox_diag=1.0):
    """bindPreMatrix の逆行列と現在 0F ボーン行列を比較し、不一致ボーン一覧を返す。"""
    bp_mats = _get_skin_bind_pre_matrices_om2(skin_fn, inf_dags)
    pos_tol = max(1e-2, 2e-3 * float(bbox_diag))
    rot_tol_deg = 0.5
    mismatches = []
    for idx, inf_dag in enumerate(inf_dags):
        bind_world = bp_mats[idx].inverse()
        cur_world = om2.MMatrix(current_base_matrices_flat16[idx])
        pos_diff, rot_deg = _matrix_diff_pos_and_rot_deg(bind_world, cur_world)
        if pos_diff > pos_tol or rot_deg > rot_tol_deg:
            mismatches.append({
                "joint": inf_dag.fullPathName(),
                "pos_diff": pos_diff,
                "rot_deg": rot_deg,
            })
    return mismatches


def check_bind_pose_mismatches_for_meshes(mesh_longs, base_frame=0.0):
    """複数メッシュのバインドポーズ不一致を基準フレームへの最小移動で一括検証する。"""
    entries = []
    for mesh_long in (mesh_longs or []):
        if not mesh_long or not cmds.objExists(mesh_long):
            continue
        sc = model_edit_core._get_skin_cluster(mesh_long)
        if not sc:
            continue
        try:
            geo = get_mesh_geometry_om2(mesh_long)
            bbox_diag = math_utils.compute_bbox_diagonal(geo["points"])
            skin_sel = om2.MGlobal.getSelectionListByName(sc)
            skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
            inf_dags = skin_fn.influenceObjects()
            influences = [inf_dags[i].fullPathName() for i in range(len(inf_dags))]
            entries.append((mesh_long, skin_fn, inf_dags, influences, bbox_diag))
        except Exception:
            continue

    if not entries:
        return []

    prev_frame = float(cmds.currentTime(query=True))
    base_frame_f = float(base_frame)
    results = []
    with _suspend_auto_keyframe():
        try:
            if abs(prev_frame - base_frame_f) > 1e-6:
                cmds.currentTime(base_frame_f, edit=True)
            for mesh_long, skin_fn, inf_dags, influences, bbox_diag in entries:
                try:
                    cur_mats = [get_joint_world_matrix_flat16_om2(j) for j in influences]
                    mismatches = check_bind_pose_mismatch(skin_fn, inf_dags, cur_mats, bbox_diag=bbox_diag)
                    if mismatches:
                        results.append((mesh_long, mismatches))
                except Exception:
                    continue
        finally:
            if abs(float(cmds.currentTime(query=True)) - prev_frame) > 1e-6:
                cmds.currentTime(prev_frame, edit=True)
    return results


def check_base_joint_pose_drift(saved_influences, saved_base_mat16_list, bbox_diag=1.0):
    """開始時に記録した 0F ボーン行列と現在の 0F ボーン行列を比較し、ずれのあるボーン一覧を返す。"""
    pos_tol = max(1e-2, 2e-3 * float(bbox_diag))
    rot_tol_deg = 0.5
    drifted = []
    for idx, jnt in enumerate(saved_influences):
        if idx >= len(saved_base_mat16_list):
            break
        target_j = jnt if cmds.objExists(jnt) else None
        if target_j is None:
            short_n = jnt.split("|")[-1]
            found = cmds.ls(short_n, type="joint", long=True) or []
            target_j = found[0] if found else None
        if not target_j:
            continue
        saved_m = om2.MMatrix(saved_base_mat16_list[idx])
        cur_m = om2.MMatrix(get_joint_world_matrix_flat16_om2(target_j))
        pos_diff, rot_deg = _matrix_diff_pos_and_rot_deg(saved_m, cur_m)
        if pos_diff > pos_tol or rot_deg > rot_tol_deg:
            drifted.append({
                "joint": target_j,
                "pos_diff": pos_diff,
                "rot_deg": rot_deg,
            })
    return drifted


def check_pose_symmetry(points, axis="x", bbox_diag=1.0):
    """ポーズ空間の頂点群が指定軸に対して左右対称かどうかを簡易判定し (is_symmetric, median_err) を返す。"""
    if not points or len(points) < 4:
        return True, 0.0
    ax_idx = {"x": 0, "y": 1, "z": 2}.get(str(axis or "x").lower(), 0)
    # 中心座標（バウンディングボックス中心）を基準に反転点を照合する
    coords_ax = [p[ax_idx] for p in points]
    center = 0.5 * (min(coords_ax) + max(coords_ax))
    tol = max(0.05, 0.02 * float(bbox_diag))

    # 高速判定のため最大 256 点を均等サンプリングして全点に対する最短距離を測る
    step = max(1, len(points) // 256)
    samples = points[::step]
    dists = []
    for sp in samples:
        mir = [sp[0], sp[1], sp[2]]
        mir[ax_idx] = 2.0 * center - sp[ax_idx]
        best_d2 = float("inf")
        for tp in points:
            dx = mir[0] - tp[0]
            dy = mir[1] - tp[1]
            dz = mir[2] - tp[2]
            d2 = dx * dx + dy * dy + dz * dz
            if d2 < best_d2:
                best_d2 = d2
        dists.append(math.sqrt(best_d2))
    dists.sort()
    p90 = dists[int(0.9 * (len(dists) - 1))]
    return (p90 <= tol), p90


def _capture_locked_face_vertex_normals_om2(mesh_long):
    """メッシュ上のロックされたフェース頂点法線を {(face_id, vtx_id): [nx, ny, nz]} で取得する。"""
    shape_dag = model_edit_core._get_visible_mesh_dag(mesh_long)
    if shape_dag is None:
        return {}
    mesh_fn = om2.MFnMesh(shape_dag)
    locked = {}
    poly_counts, poly_connects = mesh_fn.getVertices()
    offset = 0
    for face_id, cnt in enumerate(poly_counts):
        for local_i in range(int(cnt)):
            vtx_id = int(poly_connects[offset + local_i])
            try:
                norm_id = mesh_fn.getFaceVertexNormalId(face_id, vtx_id)
                if mesh_fn.isNormalLocked(norm_id):
                    n_vec = mesh_fn.getFaceVertexNormal(face_id, vtx_id, om2.MSpace.kWorld)
                    locked[(face_id, vtx_id)] = [float(n_vec.x), float(n_vec.y), float(n_vec.z)]
            except Exception:
                pass
        offset += int(cnt)
    return locked


def _apply_locked_normals_after_base_update(
    mesh_long,
    is_pattern_a,
    deform_user_normals,
    moved_vids_set,
    vtx_l_mats,
    backup_mesh_long=None,
    exact_match_vids_set=None,
    pre_locked_normals=None,
):
    """0F 頂点更新後にロック法線（deformUserNormals 分岐・未修正はバックアップ復元・移動は L^T・新規は解除）を適用する。"""
    shape_dag = model_edit_core._get_visible_mesh_dag(mesh_long)
    if shape_dag is None:
        return
    mesh_fn = om2.MFnMesh(shape_dag)
    pre_locked = pre_locked_normals if pre_locked_normals is not None else {}

    if not pre_locked:
        return

    # deformUserNormals が OFF ならスキニングで法線は変形されないため既存ロック法線をそのまま維持する
    if not deform_user_normals:
        if not is_pattern_a and exact_match_vids_set is not None:
            # パターン B の新規頂点のみ法線ロックを解除して自動再計算させる
            new_vids = [v for v in range(mesh_fn.numVertices) if v not in exact_match_vids_set]
            if new_vids:
                try:
                    mesh_fn.unlockVertexNormals(om2.MIntArray(new_vids))
                except Exception:
                    pass
        return

    bak_locked = {}
    if backup_mesh_long and cmds.objExists(backup_mesh_long):
        bak_locked = _capture_locked_face_vertex_normals_om2(backup_mesh_long)

    # パターン B で新規生成された頂点は元ロック法線がないためロックを解除する
    if not is_pattern_a and exact_match_vids_set is not None:
        new_vids = [v for v in range(mesh_fn.numVertices) if v not in exact_match_vids_set]
        if new_vids:
            try:
                mesh_fn.unlockVertexNormals(om2.MIntArray(new_vids))
            except Exception:
                pass

    target_normals = om2.MVectorArray()
    target_faces = om2.MIntArray()
    target_verts = om2.MIntArray()

    for (face_id, vtx_id), pose_n in pre_locked.items():
        if not is_pattern_a and exact_match_vids_set is not None and (vtx_id not in exact_match_vids_set):
            continue
        if is_pattern_a and (vtx_id not in moved_vids_set) and ((face_id, vtx_id) in bak_locked):
            # 未移動頂点は 0F バックアップ複製のロック法線をそのまま復元する
            bn = bak_locked[(face_id, vtx_id)]
            n_out = math_utils.vec_normalize((bn[0], bn[1], bn[2]))
        else:
            # 移動頂点は転置行列 L^T で 0F 空間へ逆回転変換する
            l_mat = vtx_l_mats[vtx_id] if vtx_id < len(vtx_l_mats) else [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
            n_out = math_utils.transform_pose_normal_to_base((pose_n[0], pose_n[1], pose_n[2]), l_mat)
        target_normals.append(om2.MVector(n_out[0], n_out[1], n_out[2]))
        target_faces.append(int(face_id))
        target_verts.append(int(vtx_id))

    if len(target_faces) > 0:
        try:
            mesh_fn.setFaceVertexNormals(target_normals, target_faces, target_verts, om2.MSpace.kWorld)
        except Exception as exc:
            print("PoseEdit locked normal restore warning:", exc)


def ensure_invert_shape_loaded():
    """Maya 標準同梱の invertShape プラグインを必要時のみロードし、コマンド利用可否を返す。"""
    if hasattr(cmds, "invertShape"):
        return True
    try:
        if not cmds.pluginInfo("invertShape", query=True, loaded=True):
            cmds.loadPlugin("invertShape", quiet=True)
    except Exception:
        pass
    return hasattr(cmds, "invertShape")


def _create_skin_cluster_for_restore(resolved_infs, mesh_long, skin_params):
    """ウェイト上書き復元用のスキンクラスタを軽量かつ安全に生成し、元の設定属性を反映して返す。

    Heat Map (bindMethod=2) や Geodesic Voxel (bindMethod=3) を生成時に直接指定すると、
    直後に全頂点ウェイトを上書きするにもかかわらずオフスクリーン OpenGL バッファ生成や
    重いボクセル計算が走りエラーやフリーズの原因となるため、生成時は bindMethod=0 を用いる。
    """
    params = skin_params or {}
    skinning_method = int(params.get("skinningMethod", 0))
    if skinning_method not in (0, 1, 2):
        skinning_method = 0
    bind_method = int(params.get("bindMethod", 0))
    if bind_method not in (0, 1, 2, 3):
        bind_method = 0
    maintain_max = bool(params.get("maintainMaxInfluences", False))
    max_infs = max(1, int(params.get("maxInfluences", 4)))
    dropoff_rate = max(0.1, min(10.0, float(params.get("dropoffRate", 4.0))))
    normalize_weights = int(params.get("normalizeWeights", 1))
    if normalize_weights not in (0, 1, 2):
        normalize_weights = 1

    try:
        skin_clusters = cmds.skinCluster(
            resolved_infs,
            mesh_long,
            toSelectedBones=True,
            bindMethod=0,
            obeyMaxInfluences=maintain_max,
            maximumInfluences=max_infs,
            dropoffRate=dropoff_rate,
            skinMethod=skinning_method,
            normalizeWeights=normalize_weights,
        )
    except Exception:
        skin_clusters = cmds.skinCluster(
            resolved_infs,
            mesh_long,
            toSelectedBones=True,
            bindMethod=0,
            normalizeWeights=1,
        )

    if not skin_clusters or not cmds.objExists(skin_clusters[0]):
        raise RuntimeError("Failed to create skinCluster on: {0}".format(mesh_long))

    sc = skin_clusters[0]
    for attr_name, attr_val in (
        ("skinningMethod", skinning_method),
        ("bindMethod", bind_method),
        ("maintainMaxInfluences", maintain_max),
        ("maxInfluences", max_infs),
        ("dropoffRate", dropoff_rate),
        ("normalizeWeights", normalize_weights),
    ):
        try:
            cmds.setAttr(sc + "." + attr_name, attr_val)
        except Exception:
            pass
    return sc


def _try_invert_shape_for_pattern_a(
    mesh_long,
    payload,
    base_frame,
    pose_frame,
    resolved_infs,
):
    """Dual Quaternion / Weight Blended のパターン A で Maya 標準 cmds.invertShape を試行して 0F 座標を返す。"""
    if not ensure_invert_shape_loaded():
        return None

    bak_mesh = storage.find_backup_mesh_for_record(payload.get("record_id"))
    if not bak_mesh or not cmds.objExists(bak_mesh):
        return None

    temp_base = None
    temp_sculpt = None
    inv_node = None
    prev_time = float(cmds.currentTime(query=True))
    with _suspend_auto_keyframe():
        try:
            # 0F で一時ベースメッシュを複製して元設定・元ウェイトでスキニングする
            cmds.currentTime(float(base_frame), edit=True)
            temp_base = (cmds.ls(cmds.duplicate(bak_mesh, name="siwePoseInvBaseTmp", returnRootsOnly=True)[0], long=True) or [None])[0]
            if not temp_base:
                return None
            try:
                cmds.parent(temp_base, world=True)
            except Exception:
                pass
            temp_base = (cmds.ls(temp_base.split("|")[-1], long=True) or [temp_base])[0]
            try:
                cmds.setAttr(temp_base + ".visibility", True)
            except Exception:
                pass

            skin_params = payload.get("skin_params") or {}
            sc = _create_skin_cluster_for_restore(resolved_infs, temp_base, skin_params)

            _write_skin_weights_and_blend_om2(temp_base, sc, payload, payload.get("weights") or [], payload.get("blend_weights"))

            # ポーズフレームへ移動して修正後のポーズ形状と invertShape を実行する
            cmds.currentTime(float(pose_frame), edit=True)
            temp_sculpt = (cmds.ls(cmds.duplicate(mesh_long, name="siwePoseInvSculptTmp", returnRootsOnly=True)[0], long=True) or [None])[0]
            if not temp_sculpt:
                return None
            try:
                cmds.delete(temp_sculpt, constructionHistory=True)
            except Exception:
                pass

            inv_res = cmds.invertShape(temp_base, temp_sculpt)
            inv_name = inv_res[0] if isinstance(inv_res, (list, tuple)) else inv_res
            if not inv_name or not cmds.objExists(inv_name):
                return None
            inv_node = (cmds.ls(inv_name, long=True) or [inv_name])[0]
            inv_geo = get_mesh_geometry_om2(inv_node)
            if inv_geo["vertex_count"] != int(payload.get("vertex_count", 0)):
                return None
            return inv_geo["points"]
        except Exception as exc:
            print("PoseEdit invertShape fallback:", exc)
            return None
        finally:
            for tmp in (inv_node, temp_sculpt, temp_base):
                if tmp and cmds.objExists(tmp):
                    try:
                        cmds.delete(tmp)
                    except Exception:
                        pass
            try:
                if abs(float(cmds.currentTime(query=True)) - prev_time) > 1e-6:
                    cmds.currentTime(prev_time, edit=True)
            except Exception:
                pass


def _write_skin_weights_and_blend_om2(mesh_long, skin_cluster, payload, sparse_weights_per_vtx, blend_weights=None):
    """OpenMaya API 2.0 でスキンクラスタへ全頂点ウェイトおよび Weight Blended の blendWeights を一括適用する。"""
    shape_dag = model_edit_core._get_visible_mesh_dag(mesh_long)
    if shape_dag is None:
        raise RuntimeError("No visible mesh shape for weight write: {0}".format(mesh_long))

    skin_sel = om2.MGlobal.getSelectionListByName(skin_cluster)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    new_inf_dags = skin_fn.influenceObjects()
    new_inf_count = len(new_inf_dags)
    saved_infs = payload.get("influences") or []

    new_inf_by_long = {}
    new_inf_by_short = {}
    for idx in range(new_inf_count):
        full_p = new_inf_dags[idx].fullPathName()
        new_inf_by_long[full_p] = idx
        new_inf_by_short[full_p.split("|")[-1]] = idx

    old_to_new = {}
    for old_idx, s_inf in enumerate(saved_infs):
        if s_inf in new_inf_by_long:
            old_to_new[old_idx] = new_inf_by_long[s_inf]
        else:
            short_n = s_inf.split("|")[-1]
            if short_n in new_inf_by_short:
                old_to_new[old_idx] = new_inf_by_short[short_n]

    skin_params = payload.get("skin_params") or {}
    maintain_max = bool(skin_params.get("maintainMaxInfluences", False))
    max_infs = max(1, int(skin_params.get("maxInfluences", 4)))

    num_verts = len(sparse_weights_per_vtx)
    inf_indices = om2.MIntArray(list(range(new_inf_count)))
    comp_fn = om2.MFnSingleIndexedComponent()
    vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
    comp_fn.setCompleteData(num_verts)

    flat_weights = om2.MDoubleArray(num_verts * new_inf_count, 0.0)
    for vid, entries in enumerate(sparse_weights_per_vtx):
        merged = {}
        for old_inf_idx, w_val in entries:
            new_idx = old_to_new.get(int(old_inf_idx))
            if new_idx is not None:
                merged[new_idx] = merged.get(new_idx, 0.0) + float(w_val)
        cleaned = model_edit_core._normalize_and_limit_weights(merged, maintain_max, max_infs)
        base = vid * new_inf_count
        if not cleaned:
            flat_weights[base] = 1.0
        else:
            for inf_idx, w_val in cleaned.items():
                flat_weights[base + inf_idx] = w_val

    rig_cleanup_helper._set_weights_without_norm_warning(
        skin_fn, shape_dag, vtx_comp, inf_indices, flat_weights
    )

    # Weight Blended (skinningMethod == 2) の頂点ごと blendWeights を復元する
    if int(skin_params.get("skinningMethod", 0)) == 2 and blend_weights and len(blend_weights) == num_verts:
        try:
            bw_arr = om2.MDoubleArray([max(0.0, min(1.0, float(v))) for v in blend_weights])
            skin_fn.setBlendWeights(shape_dag, vtx_comp, bw_arr)
        except Exception as exc:
            print("PoseEdit setBlendWeights warning:", exc)

    # envelope / deformUserNormals / 各ボーンの liw ロック状態を復元する
    for attr_name, key_name in (
        ("envelope", "envelope"),
        ("deformUserNormals", "deformUserNormals"),
    ):
        if key_name in skin_params:
            try:
                cmds.setAttr(skin_cluster + "." + attr_name, skin_params[key_name])
            except Exception:
                pass

    lock_map = payload.get("lock_weights") or {}
    if isinstance(lock_map, dict):
        for idx in range(new_inf_count):
            full_p = new_inf_dags[idx].fullPathName()
            short_n = full_p.split("|")[-1]
            if full_p in lock_map:
                locked_val = bool(lock_map[full_p])
            elif short_n in lock_map:
                locked_val = bool(lock_map[short_n])
            else:
                continue
            try:
                if cmds.attributeQuery("liw", node=full_p, exists=True):
                    cmds.setAttr(full_p + ".liw", locked_val)
            except Exception:
                pass

    return skin_fn, new_inf_count


def _apply_smooth_on_changed_vertices(mesh_long, skin_cluster, changed_vids, smooth_iters, maintain_max, max_infs):
    """移動・追加頂点のウェイトのみをスムースし（未移動頂点は固定アンカー）、maxInfluences 刈り込み＆正規化を行う。"""
    if smooth_iters <= 0 or not changed_vids:
        return
    shape_dag = model_edit_core._get_visible_mesh_dag(mesh_long)
    if shape_dag is None:
        return

    skin_sel = om2.MGlobal.getSelectionListByName(skin_cluster)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = mesh_fn.numVertices
    inf_count = len(skin_fn.influenceObjects())
    if num_verts <= 0 or inf_count <= 0:
        return

    comp_fn = om2.MFnSingleIndexedComponent()
    all_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
    comp_fn.setCompleteData(num_verts)
    flat_w, _ = skin_fn.getWeights(shape_dag, all_comp)

    cur_weights = [
        [float(flat_w[vid * inf_count + i]) for i in range(inf_count)]
        for vid in range(num_verts)
    ]

    # 頂点隣接リストを OpenMaya ポリゴン接続から構築する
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

    changed_list = [int(v) for v in changed_vids if 0 <= int(v) < num_verts]
    for _ in range(int(smooth_iters)):
        next_map = {}
        for vid in changed_list:
            nbs = neighbors[vid]
            if not nbs:
                continue
            acc = list(cur_weights[vid])
            denom = 1.0 + float(len(nbs))
            for nb in nbs:
                nb_w = cur_weights[nb]
                for i in range(inf_count):
                    acc[i] += nb_w[i]
            inv_d = 1.0 / denom
            next_map[vid] = [val * inv_d for val in acc]
        for vid, new_vec in next_map.items():
            cur_weights[vid] = new_vec

    # 処理順：スムース → maxInfluences 刈り込み → 合計 1.0 正規化（未移動頂点は不変）
    out_flat = om2.MDoubleArray(num_verts * inf_count, 0.0)
    for vid in range(num_verts):
        if vid in set(changed_list):
            w_dict = {i: cur_weights[vid][i] for i in range(inf_count) if cur_weights[vid][i] > WEIGHT_EPSILON}
            cleaned = model_edit_core._normalize_and_limit_weights(w_dict, maintain_max, max_infs)
            base = vid * inf_count
            if not cleaned:
                out_flat[base] = 1.0
            else:
                for i, wv in cleaned.items():
                    out_flat[base + i] = wv
        else:
            base = vid * inf_count
            for i in range(inf_count):
                out_flat[base + i] = cur_weights[vid][i]

    inf_indices = om2.MIntArray(list(range(inf_count)))
    rig_cleanup_helper._set_weights_without_norm_warning(
        skin_fn, shape_dag, all_comp, inf_indices, out_flat
    )


def _capture_mesh_pose_snapshot(mesh_long, on_other_deformers="abort"):
    """現在フレームのポーズ形状・法線・ボーン行列・ウェイト・スキン属性を採取する。"""
    if not mesh_long or not cmds.objExists(mesh_long):
        raise RuntimeError("Target mesh does not exist: {0}".format(mesh_long))

    skin_cluster = model_edit_core._get_skin_cluster(mesh_long)
    if not skin_cluster:
        raise RuntimeError("No skinCluster found on: {0}".format(mesh_long))

    other_deformers = detect_other_deformers(mesh_long)
    if other_deformers and on_other_deformers != "bake_and_remove":
        names = ", ".join("{0}({1})".format(n, t) for n, t in other_deformers)
        raise RuntimeError("Other deformers detected (aborted): {0}".format(names))

    pose_geo = get_mesh_geometry_om2(mesh_long)
    bbox_diag = math_utils.compute_bbox_diagonal(pose_geo["points"])

    skin_sel = om2.MGlobal.getSelectionListByName(skin_cluster)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    inf_dags = skin_fn.influenceObjects()
    inf_count = len(inf_dags)
    if inf_count == 0:
        raise RuntimeError("SkinCluster has no influences: {0}".format(skin_cluster))

    influences = [inf_dags[i].fullPathName() for i in range(inf_count)]
    pose_joint_matrices = [get_joint_world_matrix_flat16_om2(j) for j in influences]

    comp_fn = om2.MFnSingleIndexedComponent()
    vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
    comp_fn.setCompleteData(pose_geo["vertex_count"])
    flat_weights, _ = skin_fn.getWeights(pose_geo["shape_dag"], vtx_comp)

    sparse_weights = []
    for vid in range(pose_geo["vertex_count"]):
        base = vid * inf_count
        entries = []
        for inf_idx in range(inf_count):
            w = float(flat_weights[base + inf_idx])
            if w > WEIGHT_EPSILON:
                entries.append([inf_idx, w])
        sparse_weights.append(entries)

    skinning_method = int(cmds.getAttr(skin_cluster + ".skinningMethod"))
    blend_weights = None
    if skinning_method == 2:
        try:
            bw_arr = skin_fn.getBlendWeights(pose_geo["shape_dag"], vtx_comp)
            blend_weights = [float(v) for v in bw_arr]
        except Exception:
            blend_weights = None

    deform_user_normals = True
    try:
        deform_user_normals = bool(cmds.getAttr(skin_cluster + ".deformUserNormals"))
    except Exception:
        deform_user_normals = True

    envelope_val = 1.0
    try:
        envelope_val = float(cmds.getAttr(skin_cluster + ".envelope"))
    except Exception:
        envelope_val = 1.0

    lock_weights = {}
    for j in influences:
        try:
            if cmds.attributeQuery("liw", node=j, exists=True):
                lock_weights[j] = bool(cmds.getAttr(j + ".liw"))
        except Exception:
            pass

    skin_params = {
        "skinningMethod": skinning_method,
        "dropoffRate": float(cmds.getAttr(skin_cluster + ".dropoffRate")),
        "maintainMaxInfluences": bool(cmds.getAttr(skin_cluster + ".maintainMaxInfluences")),
        "maxInfluences": int(cmds.getAttr(skin_cluster + ".maxInfluences")),
        "bindMethod": int(cmds.getAttr(skin_cluster + ".bindMethod")),
        "normalizeWeights": int(cmds.getAttr(skin_cluster + ".normalizeWeights")),
        "envelope": envelope_val,
        "deformUserNormals": deform_user_normals,
    }

    return {
        "mesh_long": mesh_long,
        "skin_cluster": skin_cluster,
        "skin_fn": skin_fn,
        "inf_dags": inf_dags,
        "influences": influences,
        "pose_geo": pose_geo,
        "bbox_diag": bbox_diag,
        "pose_joint_matrices": pose_joint_matrices,
        "sparse_weights": sparse_weights,
        "blend_weights": blend_weights,
        "lock_weights": lock_weights,
        "skin_params": skin_params,
        "other_deformers": other_deformers,
    }


def _bake_and_record_pose_mesh(snap, base_data, pose_frame, base_frame, use_memory_only):
    """対象メッシュの記録保存を先に完了してから現在ポーズ形状で固定・解除する（失敗時ロールバック付き）。"""
    mesh_long = snap["mesh_long"]
    record_id = base_data["record_id"]
    backup_mesh_long = base_data["backup_mesh_long"]
    tagged = False
    save_path = None
    try:
        pose_geo = snap["pose_geo"]
        payload = {
            "version": 1,
            "record_id": record_id,
            "mesh_short": mesh_long.split("|")[-1],
            "mesh_long": mesh_long,
            "saved_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "status": "editing",
            "storage": "memory" if use_memory_only else "disk",
            "pose_frame": float(pose_frame),
            "base_frame": float(base_frame),
            "bbox_diag": float(snap["bbox_diag"]),
            "vertex_count": int(pose_geo["vertex_count"]),
            "influences": snap["influences"],
            "skin_params": snap["skin_params"],
            "lock_weights": snap["lock_weights"],
            "blend_weights": snap["blend_weights"],
            "pose_points": pose_geo["points"],
            "pose_normals": pose_geo["normals"],
            "base_points": base_data["base_geo"]["points"],
            "poly_counts": pose_geo["poly_counts"],
            "poly_connects": pose_geo["poly_connects"],
            "pose_joint_matrices": snap["pose_joint_matrices"],
            "base_joint_matrices": base_data["base_joint_matrices"],
            "weights": snap["sparse_weights"],
        }

        # ディスク書き込み失敗時に元スキンクラスタを壊さないよう、記録保存をヒストリ削除より先に行う
        if use_memory_only:
            save_path = storage.make_pose_memory_key(record_id)
            storage.set_pose_memory_payload(save_path, payload)
        else:
            storage_dir = storage.active_pose_storage_dir()
            save_path = os.path.join(
                storage_dir, storage.make_pose_json_filename(mesh_long, record_id=record_id)
            )
            storage.save_pose_payload(save_path, payload)

        need_reparent = model_edit_core._has_reparentable_children(mesh_long)
        dummy = common.TemporaryReparent().main(mode="create") if need_reparent else None
        try:
            if need_reparent and dummy is not None:
                common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="cut")

            cmds.select(clear=True)
            cmds.delete(mesh_long, constructionHistory=True)
            model_edit_core._cleanup_unused_intermediate_shapes(mesh_long)
            model_edit_core._safe_freeze_transform(mesh_long)
        finally:
            if need_reparent and dummy is not None:
                try:
                    common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="parent")
                except Exception:
                    pass
                try:
                    common.TemporaryReparent().main(dummyParent=dummy, mode="delete")
                except Exception:
                    pass

        storage.tag_mesh_with_record_id(mesh_long, record_id)
        tagged = True

        # 同一メッシュの古い RAM レコードが残っていれば整理し、重複・ステータス不整合を防ぐ
        storage.cleanup_stale_memory_records_for_mesh(mesh_long, keep_record_id=record_id)

        return {
            "save_path": save_path,
            "payload": payload,
            "backup_mesh": backup_mesh_long,
            "other_deformers": snap["other_deformers"],
            "bind_pose_mismatches": base_data["bind_pose_mismatches"],
        }
    except Exception:
        # 途中失敗時は孤児バックアップ・一時属性・未完了レコードを確実にクリーンアップする
        if tagged:
            storage.remove_record_id_from_mesh(mesh_long)
        if save_path:
            if storage.is_pose_memory_path(save_path):
                storage.delete_pose_memory_record(save_path)
            elif os.path.isfile(save_path):
                try:
                    os.remove(save_path)
                except Exception:
                    pass
        if backup_mesh_long:
            storage.remove_backup_mesh_for_record(record_id)
        raise


def start_pose_edit_for_meshes(
    mesh_longs,
    base_frame=0.0,
    use_memory_only_map=None,
    on_other_deformers="abort",
    on_bind_pose_mismatch="abort",
    progress_callback=None,
):
    """複数メッシュの 2 姿勢退避・バックアップを最小フレーム移動（1 往復）で一括実行する。"""
    def _notify(ratio, msg, cur_item=0):
        if progress_callback is not None:
            try:
                progress_callback(float(ratio), msg, int(cur_item))
            except Exception:
                pass

    targets = [m for m in (mesh_longs or []) if m]
    if not targets:
        return {"started": [], "errors": []}

    pose_frame = float(cmds.currentTime(query=True))
    base_frame_f = float(base_frame)
    mem_map = use_memory_only_map if isinstance(use_memory_only_map, dict) else {}
    total_cnt = len(targets)
    started = []
    errors = []

    with _suspend_auto_keyframe():
        # ポーズフレーム上で全対象メッシュのスナップショットを一括取得する
        snaps = []
        for idx, mesh_long in enumerate(targets):
            short_n = mesh_long.split("|")[-1]
            _notify(0.30 * (float(idx) / float(total_cnt)), short_n, idx + 1)
            try:
                snaps.append(_capture_mesh_pose_snapshot(mesh_long, on_other_deformers=on_other_deformers))
            except Exception as exc:
                errors.append("{0}: {1}".format(short_n, exc))

        if not snaps:
            return {"started": [], "errors": errors}

        # 基準フレーム（0F）へ 1 回だけ移動して全対象メッシュの基準姿勢とバックアップを取得する
        base_entries = []
        try:
            if abs(pose_frame - base_frame_f) > 1e-6:
                cmds.currentTime(base_frame_f, edit=True)

            snap_total = len(snaps)
            for idx, snap in enumerate(snaps):
                mesh_long = snap["mesh_long"]
                short_n = mesh_long.split("|")[-1]
                _notify(0.30 + 0.35 * (float(idx) / float(snap_total)), short_n, idx + 1)
                record_id = storage.make_pose_record_id()
                backup_mesh_long = None
                try:
                    base_geo = get_mesh_geometry_om2(mesh_long)
                    if base_geo["vertex_count"] != snap["pose_geo"]["vertex_count"]:
                        raise RuntimeError("Vertex count differs between pose frame and base frame.")
                    base_joint_matrices = [get_joint_world_matrix_flat16_om2(j) for j in snap["influences"]]

                    bind_pose_mismatches = check_bind_pose_mismatch(
                        snap["skin_fn"],
                        snap["inf_dags"],
                        base_joint_matrices,
                        bbox_diag=snap["bbox_diag"],
                    )
                    if bind_pose_mismatches and on_bind_pose_mismatch == "abort":
                        jnames = ", ".join(m["joint"].split("|")[-1] for m in bind_pose_mismatches[:5])
                        raise RuntimeError(
                            "Bind pose does not match base frame {0}: {1}".format(base_frame_f, jnames)
                        )

                    backup_mesh_long = storage.create_backup_mesh_for_record(mesh_long, record_id)
                    base_entries.append((
                        snap,
                        {
                            "record_id": record_id,
                            "base_geo": base_geo,
                            "base_joint_matrices": base_joint_matrices,
                            "bind_pose_mismatches": bind_pose_mismatches,
                            "backup_mesh_long": backup_mesh_long,
                        },
                    ))
                except Exception as exc:
                    if backup_mesh_long:
                        storage.remove_backup_mesh_for_record(record_id)
                    errors.append("{0}: {1}".format(short_n, exc))
        finally:
            if abs(float(cmds.currentTime(query=True)) - pose_frame) > 1e-6:
                cmds.currentTime(pose_frame, edit=True)

        # ポーズフレームへ戻った状態で全成功候補を固定・記録する
        entry_total = max(1, len(base_entries))
        for idx, (snap, base_data) in enumerate(base_entries):
            mesh_long = snap["mesh_long"]
            short_n = mesh_long.split("|")[-1]
            _notify(0.65 + 0.35 * (float(idx) / float(entry_total)), short_n, idx + 1)
            use_mem = bool(mem_map.get(mesh_long, False))
            try:
                res = _bake_and_record_pose_mesh(
                    snap, base_data, pose_frame, base_frame_f, use_mem
                )
                started.append(res)
            except Exception as exc:
                errors.append("{0}: {1}".format(short_n, exc))
            _notify(0.65 + 0.35 * (float(idx + 1) / float(entry_total)), short_n, idx + 1)

    return {"started": started, "errors": errors}


def start_pose_edit_for_mesh(
    mesh_long,
    base_frame=0.0,
    use_memory_only=False,
    on_other_deformers="abort",
    on_bind_pose_mismatch="abort",
):
    """対象メッシュの 2 姿勢（現在ポーズ＆基準 Aポーズ）を退避し、現在フレームのポーズ形状で固定解除する。"""
    batch_res = start_pose_edit_for_meshes(
        [mesh_long],
        base_frame=base_frame,
        use_memory_only_map={mesh_long: bool(use_memory_only)},
        on_other_deformers=on_other_deformers,
        on_bind_pose_mismatch=on_bind_pose_mismatch,
    )
    if batch_res["started"]:
        return batch_res["started"][0]
    err_msg = batch_res["errors"][0] if batch_res["errors"] else "Failed to start pose edit: {0}".format(mesh_long)
    raise RuntimeError(err_msg)


def _evaluate_dq_pattern_b_residual(mesh_long, edited_pose_points, pose_frame, base_frame, bbox_diag):
    """DQ / Weight Blended のパターン B 完了後にポーズフレームで順方向再評価し、残差統計を返す。"""
    prev_time = float(cmds.currentTime(query=True))
    tol = max(5e-4, 1e-3 * float(bbox_diag))
    exceeded_count = 0
    max_residual = 0.0
    with _suspend_auto_keyframe():
        try:
            cmds.currentTime(float(pose_frame), edit=True)
            eval_geo = get_mesh_geometry_om2(mesh_long)
            if eval_geo["vertex_count"] == len(edited_pose_points):
                for p_eval, p_edit in zip(eval_geo["points"], edited_pose_points):
                    d = math_utils.vec_len(math_utils.vec_sub(p_eval, p_edit))
                    if d > max_residual:
                        max_residual = d
                    if d > tol:
                        exceeded_count += 1
        finally:
            restore_t = float(base_frame if abs(prev_time - float(base_frame)) < 1e-6 else prev_time)
            if abs(float(cmds.currentTime(query=True)) - restore_t) > 1e-6:
                cmds.currentTime(restore_t, edit=True)
    return {
        "tolerance": tol,
        "exceeded_count": exceeded_count,
        "max_residual": max_residual,
    }


def prepare_pose_inverse_restore(mesh_long, payload, progress_callback=None):
    """ポーズフレーム上で形状・法線を採取し、0F 基準座標への逆算計算のみを完了した plan 辞書を返す。"""
    def _notify(sub_ratio, stage_key):
        if progress_callback is not None:
            try:
                progress_callback(float(sub_ratio), stage_key)
            except Exception:
                pass

    if not cmds.objExists(mesh_long):
        raise RuntimeError("Target mesh does not exist: {0}".format(mesh_long))

    _notify(0.05, "analyze_topology")
    # 修正後メッシュのヒストリを削除して現在のポーズ空間頂点座標・法線・ロック法線を OpenMaya で取得する
    try:
        cmds.delete(mesh_long, constructionHistory=True)
    except Exception:
        pass
    model_edit_core._cleanup_unused_intermediate_shapes(mesh_long)

    pre_locked_normals = _capture_locked_face_vertex_normals_om2(mesh_long)
    cur_geo = get_mesh_geometry_om2(mesh_long)
    new_vtx_count = cur_geo["vertex_count"]
    edited_pose_points = cur_geo["points"]
    edited_pose_normals = cur_geo["normals"]

    orig_vtx_count = int(payload.get("vertex_count", 0))
    orig_poly_counts = payload.get("poly_counts") or []
    orig_poly_connects = payload.get("poly_connects") or []
    is_pattern_a = (
        new_vtx_count == orig_vtx_count
        and cur_geo["poly_counts"] == orig_poly_counts
        and cur_geo["poly_connects"] == orig_poly_connects
    )

    saved_infs = payload.get("influences") or []
    resolved_infs, missing_infs = model_edit_core._resolve_existing_influences(saved_infs)
    if not resolved_infs:
        raise RuntimeError("None of the recorded influences exist in the scene.")

    base_frame = float(payload.get("base_frame", 0.0))
    pose_frame = float(payload.get("pose_frame", 0.0))
    bbox_diag = float(payload.get("bbox_diag") or math_utils.compute_bbox_diagonal(payload.get("pose_points") or []))
    skin_params = payload.get("skin_params") or {}
    skinning_method = int(skin_params.get("skinningMethod", 0))
    maintain_max = bool(skin_params.get("maintainMaxInfluences", False))
    max_infs = max(1, int(skin_params.get("maxInfluences", 4)))
    deform_user_normals = bool(skin_params.get("deformUserNormals", True))

    rel_mat3_list = math_utils.compute_relative_mat4_list(
        payload.get("base_joint_matrices") or [],
        payload.get("pose_joint_matrices") or [],
    )
    orig_pose_points = payload["pose_points"]
    orig_pose_normals = payload.get("pose_normals") or []
    orig_base_points = payload["base_points"]
    orig_weights = payload["weights"]
    orig_blend_weights = payload.get("blend_weights")

    computed_base_points = []
    out_sparse_weights = []
    out_blend_weights = [] if (skinning_method == 2 and orig_blend_weights) else None
    vtx_l_mats = []
    moved_vids = []
    exact_match_vids = set()
    tikhonov_count = 0
    clamped_count = 0
    thin_fallback_count = 0
    used_invert_shape = False

    if is_pattern_a:
        _notify(0.20, "inverse_pattern_a")
        invert_shape_pts = None
        if skinning_method in (1, 2):
            invert_shape_pts = _try_invert_shape_for_pattern_a(
                mesh_long, payload, base_frame, pose_frame, resolved_infs
            )
            if invert_shape_pts is not None:
                used_invert_shape = True

        for vid in range(new_vtx_count):
            p_cur = edited_pose_points[vid]
            p_orig = orig_pose_points[vid]
            eps = math_utils.compute_unmoved_epsilon(p_orig, bbox_diag)
            delta_pose = math_utils.vec_sub(p_cur, p_orig)
            l_mat = math_utils.compute_relative_skin_linear_mat3(orig_weights[vid], rel_mat3_list)
            vtx_l_mats.append(l_mat)

            if math_utils.vec_len(delta_pose) <= eps:
                computed_base_points.append(list(orig_base_points[vid]))
                exact_match_vids.add(vid)
            else:
                moved_vids.append(vid)
                if invert_shape_pts is not None:
                    computed_base_points.append(list(invert_shape_pts[vid]))
                else:
                    delta_base, used_tik, was_clamped = math_utils.transform_pose_offset_to_base(delta_pose, l_mat)
                    if used_tik:
                        tikhonov_count += 1
                    if was_clamped:
                        clamped_count += 1
                    b0 = orig_base_points[vid]
                    computed_base_points.append([
                        b0[0] + delta_base[0],
                        b0[1] + delta_base[1],
                        b0[2] + delta_base[2],
                    ])
            out_sparse_weights.append(orig_weights[vid])
            if out_blend_weights is not None:
                out_blend_weights.append(float(orig_blend_weights[vid]))
        used_method = "pattern_a_invert_shape" if used_invert_shape else "pattern_a_exact_inverse"
    else:
        _notify(0.18, "inverse_pattern_b")
        used_method = "pattern_b_surface_inverse"
        spatial_hash = math_utils.SpatialVertexHash(orig_pose_points, orig_pose_normals, bbox_diag)

        # 元ポーズポリゴン形状を DAG や Outliner を汚さないインメモリ MFnMeshData で構築する
        mesh_data_obj = om2.MFnMeshData().create()
        om_ref_pts = om2.MPointArray([om2.MPoint(p[0], p[1], p[2]) for p in orig_pose_points])
        ref_mesh_fn = om2.MFnMesh()
        ref_mesh_obj = ref_mesh_fn.create(om_ref_pts, orig_poly_counts, orig_poly_connects, parent=mesh_data_obj)

        matcher = math_utils.PoseSurfaceMatcher(ref_mesh_fn, ref_mesh_obj, orig_pose_points, bbox_diag)
        report_step = max(1, min(200, new_vtx_count // 20))

        for vid in range(new_vtx_count):
            p_cur = edited_pose_points[vid]
            n_cur = edited_pose_normals[vid] if vid < len(edited_pose_normals) else None

            # まず空間ハッシュで既存頂点の厳密一致保護を試みる
            matched_orig_vid = spatial_hash.find_exact_match(p_cur, query_normal=n_cur, query_vid=vid)
            if matched_orig_vid is not None:
                exact_match_vids.add(vid)
                w_entries = orig_weights[matched_orig_vid]
                l_mat = math_utils.compute_relative_skin_linear_mat3(w_entries, rel_mat3_list)
                vtx_l_mats.append(l_mat)
                computed_base_points.append(list(orig_base_points[matched_orig_vid]))
                out_sparse_weights.append(w_entries)
                if out_blend_weights is not None:
                    out_blend_weights.append(float(orig_blend_weights[matched_orig_vid]))
            else:
                moved_vids.append(vid)
                (v0, v1, v2), c_pose, (wa, wb, wc), used_thin_fb = matcher.match_point(p_cur, query_normal=n_cur)
                if used_thin_fb:
                    thin_fallback_count += 1

                # 重心座標から補間ウェイトを算出し maxInfluences 刈り込み＆合計 1.0 正規化する
                merged_w = {}
                for src_vid, coeff in ((v0, wa), (v1, wb), (v2, wc)):
                    if coeff <= WEIGHT_EPSILON or src_vid >= len(orig_weights):
                        continue
                    for old_inf_idx, ow in orig_weights[src_vid]:
                        merged_w[old_inf_idx] = merged_w.get(old_inf_idx, 0.0) + float(ow) * coeff
                pruned = model_edit_core._normalize_and_limit_weights(merged_w, maintain_max, max_infs)
                if not pruned:
                    w_entries = [[0, 1.0]]
                else:
                    w_entries = sorted(([int(k), float(v)] for k, v in pruned.items()), key=lambda pair: pair[0])

                if out_blend_weights is not None:
                    bw_val = (
                        wa * float(orig_blend_weights[v0])
                        + wb * float(orig_blend_weights[v1])
                        + wc * float(orig_blend_weights[v2])
                    )
                    out_blend_weights.append(max(0.0, min(1.0, bw_val)))

                l_mat = math_utils.compute_relative_skin_linear_mat3(w_entries, rel_mat3_list)
                vtx_l_mats.append(l_mat)

                # 対応する 0F 基準サーフェス位置 c_base とオフセット逆変換を合算する
                b0, b1, b2 = orig_base_points[v0], orig_base_points[v1], orig_base_points[v2]
                c_base = (
                    wa * b0[0] + wb * b1[0] + wc * b2[0],
                    wa * b0[1] + wb * b1[1] + wc * b2[1],
                    wa * b0[2] + wb * b1[2] + wc * b2[2],
                )
                delta_pose = math_utils.vec_sub(p_cur, c_pose)
                delta_base, used_tik, was_clamped = math_utils.transform_pose_offset_to_base(delta_pose, l_mat)
                if used_tik:
                    tikhonov_count += 1
                if was_clamped:
                    clamped_count += 1

                computed_base_points.append([
                    c_base[0] + delta_base[0],
                    c_base[1] + delta_base[1],
                    c_base[2] + delta_base[2],
                ])
                out_sparse_weights.append(w_entries)

            if ((vid + 1) % report_step == 0) or ((vid + 1) == new_vtx_count):
                _notify(0.18 + 0.44 * (float(vid + 1) / float(max(1, new_vtx_count))), "inverse_pattern_b")

    # 非 NaN / 非 Inf 座標チェック
    for vid, pt in enumerate(computed_base_points):
        if any((not math.isfinite(c)) for c in pt):
            raise RuntimeError("Non-finite coordinate generated at vertex {0}".format(vid))

    return {
        "mesh_long": mesh_long,
        "payload": payload,
        "saved_infs": saved_infs,
        "resolved_infs": resolved_infs,
        "missing_infs": missing_infs,
        "base_frame": base_frame,
        "pose_frame": pose_frame,
        "bbox_diag": bbox_diag,
        "skin_params": skin_params,
        "skinning_method": skinning_method,
        "maintain_max": maintain_max,
        "max_infs": max_infs,
        "deform_user_normals": deform_user_normals,
        "orig_vtx_count": orig_vtx_count,
        "new_vtx_count": new_vtx_count,
        "is_pattern_a": is_pattern_a,
        "used_method": used_method,
        "edited_pose_points": edited_pose_points,
        "computed_base_points": computed_base_points,
        "out_sparse_weights": out_sparse_weights,
        "out_blend_weights": out_blend_weights,
        "pre_locked_normals": pre_locked_normals,
        "vtx_l_mats": vtx_l_mats,
        "moved_vids": moved_vids,
        "exact_match_vids": exact_match_vids,
        "tikhonov_count": tikhonov_count,
        "clamped_count": clamped_count,
        "thin_fallback_count": thin_fallback_count,
    }


def commit_pose_inverse_restore(
    plan,
    smooth_iters=0,
    clean_orphaned_bind_pose=True,
    progress_callback=None,
    cleanup_backup=True,
    switch_frame=True,
    evaluate_dq_residual=True,
):
    """事前計算済み plan を 0F 基準メッシュへ適用し、再バインド・ウェイト復元・整合検証を行う。"""
    def _notify(sub_ratio, stage_key):
        if progress_callback is not None:
            try:
                progress_callback(float(sub_ratio), stage_key)
            except Exception:
                pass

    mesh_long = plan["mesh_long"]
    payload = plan["payload"]
    base_frame = plan["base_frame"]
    pose_frame = plan["pose_frame"]
    bbox_diag = plan["bbox_diag"]
    resolved_infs = plan["resolved_infs"]
    saved_infs = plan["saved_infs"]
    skin_params = plan["skin_params"]
    skinning_method = plan["skinning_method"]
    new_vtx_count = plan["new_vtx_count"]
    moved_vids = plan["moved_vids"]
    is_pattern_a = plan["is_pattern_a"]

    if not cmds.objExists(mesh_long):
        raise RuntimeError("Target mesh does not exist: {0}".format(mesh_long))

    with _suspend_auto_keyframe():
        if switch_frame:
            _notify(0.65, "switch_base_frame")
            if abs(float(cmds.currentTime(query=True)) - float(base_frame)) > 1e-6:
                cmds.currentTime(base_frame, edit=True)

        drifted_base_joints = check_base_joint_pose_drift(
            saved_infs, payload.get("base_joint_matrices") or [], bbox_diag=bbox_diag
        )

        # 対象メッシュの頂点座標を OpenMaya MSpace.kWorld でインプレース更新する（UV・マテリアル・カラーセット保持）
        _notify(0.72, "apply_base_geometry")
        shape_dag = model_edit_core._get_visible_mesh_dag(mesh_long)
        mesh_fn = om2.MFnMesh(shape_dag)
        om_base_pts = om2.MPointArray([om2.MPoint(p[0], p[1], p[2]) for p in plan["computed_base_points"]])
        mesh_fn.setPoints(om_base_pts, om2.MSpace.kWorld)

        # ロック法線を復元・逆変換する
        backup_mesh_long = storage.find_backup_mesh_for_record(payload.get("record_id"))
        _apply_locked_normals_after_base_update(
            mesh_long=mesh_long,
            is_pattern_a=is_pattern_a,
            deform_user_normals=plan["deform_user_normals"],
            moved_vids_set=set(moved_vids),
            vtx_l_mats=plan["vtx_l_mats"],
            backup_mesh_long=backup_mesh_long,
            exact_match_vids_set=plan["exact_match_vids"],
            pre_locked_normals=plan["pre_locked_normals"],
        )
        model_edit_core._safe_freeze_transform(mesh_long)

        # 他メッシュ使用中の bindPose は残しつつ真に孤立した bindPose のみ整理する
        cleaned_poses = 0
        if clean_orphaned_bind_pose:
            cleaned_poses = len(rig_cleanup_helper.cleanup_orphaned_bind_poses(resolved_infs))

        # 基準フレーム（Aポーズ）で再バインドする
        _notify(0.80, "rebind")
        need_reparent = model_edit_core._has_reparentable_children(mesh_long)
        dummy = common.TemporaryReparent().main(mode="create") if need_reparent else None
        try:
            if need_reparent and dummy is not None:
                common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="cut")
            cmds.select(clear=True)
            skin_cluster = _create_skin_cluster_for_restore(resolved_infs, mesh_long, skin_params)
        finally:
            if need_reparent and dummy is not None:
                try:
                    common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="parent")
                except Exception:
                    pass
                try:
                    common.TemporaryReparent().main(dummyParent=dummy, mode="delete")
                except Exception:
                    pass

        # ウェイト・Weight Blended blendWeights・envelope・deformUserNormals・liw ロックを一括復元する
        _notify(0.88, "apply_weights")
        _write_skin_weights_and_blend_om2(
            mesh_long, skin_cluster, payload, plan["out_sparse_weights"], plan["out_blend_weights"]
        )

        if smooth_iters > 0 and moved_vids:
            _notify(0.92, "smooth")
            _apply_smooth_on_changed_vertices(
                mesh_long, skin_cluster, moved_vids, smooth_iters, plan["maintain_max"], plan["max_infs"]
            )

        # DQ / Weight Blended のパターン B 時は順方向再評価で近似残差を計測する
        dq_residual_info = None
        if evaluate_dq_residual and (not is_pattern_a) and skinning_method in (1, 2):
            _notify(0.95, "dq_residual_check")
            dq_residual_info = _evaluate_dq_pattern_b_residual(
                mesh_long, plan["edited_pose_points"], pose_frame, base_frame, bbox_diag
            )

        # Viewport 2.0 同期＆完了時の整合検証
        try:
            final_shape_dag = model_edit_core._get_visible_mesh_dag(mesh_long)
            omr.MRenderer.setGeometryDrawDirty(final_shape_dag.node())
            cmds.dgdirty(final_shape_dag.fullPathName())
        except Exception:
            pass

        verified_sc = model_edit_core._get_skin_cluster(mesh_long)
        if not verified_sc or not cmds.objExists(verified_sc):
            raise RuntimeError("SkinCluster verification failed after pose restore: {0}".format(mesh_long))
        final_geo = get_mesh_geometry_om2(mesh_long)
        if final_geo["vertex_count"] != new_vtx_count:
            raise RuntimeError("Vertex count mismatch after pose restore: {0}".format(mesh_long))

        # 一時識別属性を削除し、必要なら非表示バックアップ複製もここで削除する
        storage.remove_record_id_from_mesh(mesh_long)
        if cleanup_backup:
            storage.remove_backup_mesh_for_record(payload.get("record_id"))

    _notify(1.0, "done")
    return {
        "skin_cluster": verified_sc,
        "orig_vtx_count": plan["orig_vtx_count"],
        "new_vtx_count": new_vtx_count,
        "method": plan["used_method"],
        "is_pattern_a": is_pattern_a,
        "moved_count": len(moved_vids),
        "exact_protected_count": len(plan["exact_match_vids"]),
        "tikhonov_count": plan["tikhonov_count"],
        "clamped_count": plan["clamped_count"],
        "thin_fallback_count": plan["thin_fallback_count"],
        "missing_infs": plan["missing_infs"],
        "cleaned_poses": cleaned_poses,
        "drifted_base_joints": drifted_base_joints,
        "dq_residual_info": dq_residual_info,
    }


def finish_pose_edit_and_restore(
    mesh_long,
    payload,
    smooth_iters=0,
    clean_orphaned_bind_pose=True,
    progress_callback=None,
    cleanup_backup=True,
):
    """ポーズ空間で修正されたメッシュを Aポーズ（0F）へハイブリッド逆スキニング変換し、再バインド＆属性復元を行う。"""
    plan = prepare_pose_inverse_restore(mesh_long, payload, progress_callback=progress_callback)
    return commit_pose_inverse_restore(
        plan,
        smooth_iters=smooth_iters,
        clean_orphaned_bind_pose=clean_orphaned_bind_pose,
        progress_callback=progress_callback,
        cleanup_backup=cleanup_backup,
        switch_frame=True,
        evaluate_dq_residual=True,
    )


def discard_pose_edit_and_restore(mesh_long, payload):
    """ポーズ修正を破棄し、非表示バックアップ複製（UV・マテリアル・法線・カラー完備）から元の 0F 状態＆スキンを復元する。"""
    if not cmds.objExists(mesh_long):
        raise RuntimeError("Target mesh does not exist: {0}".format(mesh_long))

    base_frame = float(payload.get("base_frame", 0.0))
    saved_infs = payload.get("influences") or []
    resolved_infs, missing_infs = model_edit_core._resolve_existing_influences(saved_infs)
    if not resolved_infs:
        raise RuntimeError("None of the recorded influences exist in the scene.")

    record_id = payload.get("record_id") or ""
    with _suspend_auto_keyframe():
        if abs(float(cmds.currentTime(query=True)) - base_frame) > 1e-6:
            cmds.currentTime(base_frame, edit=True)

        bak_mesh = storage.find_backup_mesh_for_record(record_id)
        restored_from_backup = False

        if bak_mesh and cmds.objExists(bak_mesh):
            # 親グループ・アウトライナー順・オブジェクト名を維持したままバックアップ複製でジオメトリを丸ごと復元する
            parents = cmds.listRelatives(mesh_long, parent=True, fullPath=True) or []
            parent_long = parents[0] if parents else None
            sib_idx = model_edit_core._get_outliner_sibling_index(mesh_long)
            orig_short = mesh_long.split("|")[-1]
            member_sets = model_edit_core._get_mesh_object_sets(mesh_long)

            # 元メッシュの子ノードがあれば一時退避する
            children = cmds.listRelatives(mesh_long, children=True, type=("transform", "joint"), fullPath=True) or []
            temp_child_grp = None
            if children:
                temp_child_grp = cmds.group(empty=True, name="siwePoseDiscardChildTmp")
                for ch in children:
                    try:
                        cmds.parent(ch, temp_child_grp)
                    except Exception:
                        pass

            cmds.delete(mesh_long)
            if parent_long and cmds.objExists(parent_long):
                moved = cmds.parent(bak_mesh, parent_long)[0]
            else:
                moved = cmds.parent(bak_mesh, world=True)[0]
            restored_node = cmds.rename(moved, orig_short)
            mesh_long = (cmds.ls(restored_node, long=True) or [restored_node])[0]
            try:
                vis_shapes = cmds.listRelatives(mesh_long, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
                if vis_shapes:
                    target_sh_name = orig_short.split(":")[-1] + "Shape"
                    if vis_shapes[0].split("|")[-1] != target_sh_name:
                        cmds.rename(vis_shapes[0], target_sh_name)
            except Exception:
                pass
            try:
                cmds.setAttr(mesh_long + ".visibility", True)
            except Exception:
                pass
            if cmds.attributeQuery(storage.BACKUP_FOR_ID_ATTR, node=mesh_long, exists=True):
                try:
                    cmds.deleteAttr("{0}.{1}".format(mesh_long, storage.BACKUP_FOR_ID_ATTR))
                except Exception:
                    pass
            if sib_idx >= 0:
                try:
                    cur_idx = model_edit_core._get_outliner_sibling_index(mesh_long)
                    if cur_idx >= 0 and cur_idx != sib_idx:
                        cmds.reorder(mesh_long, relative=(sib_idx - cur_idx))
                except Exception:
                    pass
            if temp_child_grp and cmds.objExists(temp_child_grp):
                saved_ch = cmds.listRelatives(temp_child_grp, children=True, fullPath=True) or []
                for ch in saved_ch:
                    try:
                        cmds.parent(ch, mesh_long)
                    except Exception:
                        pass
                try:
                    cmds.delete(temp_child_grp)
                except Exception:
                    pass
            for s_name in member_sets:
                if cmds.objExists(s_name):
                    try:
                        cmds.sets(mesh_long, edit=True, forceElement=s_name)
                    except Exception:
                        pass
            storage._cleanup_empty_backup_group()
            restored_from_backup = True
        else:
            # バックアップが無い場合のみ 0F 頂点座標・トポロジから再構築するフォールバック
            try:
                cmds.delete(mesh_long, constructionHistory=True)
            except Exception:
                pass
            cur_geo = get_mesh_geometry_om2(mesh_long)
            if cur_geo["vertex_count"] == int(payload.get("vertex_count", 0)):
                om_pts = om2.MPointArray([om2.MPoint(p[0], p[1], p[2]) for p in payload["base_points"]])
                cur_geo["mesh_fn"].setPoints(om_pts, om2.MSpace.kWorld)
            else:
                parents = cmds.listRelatives(mesh_long, parent=True, fullPath=True) or []
                orig_short = mesh_long.split("|")[-1]
                cmds.delete(mesh_long)
                new_xform = cmds.createNode("transform", name=orig_short, parent=parents[0] if parents else None)
                sel = om2.MSelectionList()
                sel.add(new_xform)
                om_pts = om2.MPointArray([om2.MPoint(p[0], p[1], p[2]) for p in payload["base_points"]])
                om2.MFnMesh().create(om_pts, payload["poly_counts"], payload["poly_connects"], parent=sel.getDependNode(0))
                mesh_long = (cmds.ls(new_xform, long=True) or [new_xform])[0]

        # 元の 0F スキン設定とウェイトを再バインド復元する
        skin_params = payload.get("skin_params") or {}
        need_reparent = model_edit_core._has_reparentable_children(mesh_long)
        dummy = common.TemporaryReparent().main(mode="create") if need_reparent else None
        try:
            if need_reparent and dummy is not None:
                common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="cut")
            cmds.select(clear=True)
            sc = _create_skin_cluster_for_restore(resolved_infs, mesh_long, skin_params)
        finally:
            if need_reparent and dummy is not None:
                try:
                    common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="parent")
                except Exception:
                    pass
                try:
                    common.TemporaryReparent().main(dummyParent=dummy, mode="delete")
                except Exception:
                    pass
        _write_skin_weights_and_blend_om2(
            mesh_long, sc, payload, payload.get("weights") or [], payload.get("blend_weights")
        )
        try:
            final_shape_dag = model_edit_core._get_visible_mesh_dag(mesh_long)
            if final_shape_dag is not None:
                omr.MRenderer.setGeometryDrawDirty(final_shape_dag.node())
                cmds.dgdirty(final_shape_dag.fullPathName())
        except Exception:
            pass
        storage.remove_record_id_from_mesh(mesh_long)

    return {
        "mesh_long": mesh_long,
        "skin_cluster": sc,
        "restored_from_backup": restored_from_backup,
        "missing_infs": missing_infs,
    }

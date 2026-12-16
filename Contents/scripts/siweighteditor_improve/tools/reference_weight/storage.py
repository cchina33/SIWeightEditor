# -*- coding: utf-8 -*-
"""リファレンスウェイト＆ボーン構造 JSON の書き出し・読込・フォルダ管理モジュール。"""

import datetime as dt
import json
import math
import os
import re

from maya import cmds
from maya.api import OpenMaya as om2
from maya.api import OpenMayaAnim as oma2


REF_WEIGHT_DIR_NAME = "siweighteditor_improve_reference_weights"
REF_WEIGHT_PREFS_FILENAME = "_reference_weight_prefs.json"
DEFAULT_REF_WEIGHT_NAME = "reference_weight"
REF_WEIGHT_SCHEMA = "siwe_reference_weight"
REF_WEIGHT_SCHEMA_VERSION = 1
WEIGHT_EPSILON = 1e-6

# ボーン名照合時にキャラ固有の接頭辞・共通リグ接頭辞を剥がすための標準語群
_COMMON_RIG_PREFIXES = (
    "mixamorig",
    "character1",
    "valvebiped",
    "valve_biped",
    "bip001",
    "bip01",
    "hik",
    "def",
    "jnt",
    "bn",
    "sk",
    "rig",
    "ctrl",
    "drv",
)

# 人型リグ間の標準部位エイリアス辞書
_CANONICAL_ALIASES = {
    "hips": "hips",
    "pelvis": "hips",
    "cog": "hips",
    "root": "root",
    "spine": "spine",
    "spine1": "spine1",
    "spine2": "spine2",
    "spine3": "spine3",
    "chest": "spine2",
    "upperchest": "spine3",
    "neck": "neck",
    "neck1": "neck1",
    "head": "head",
    "shoulder": "shoulder",
    "clavicle": "shoulder",
    "collar": "shoulder",
    "arm": "upperarm",
    "upperarm": "upperarm",
    "uparm": "upperarm",
    "forearm": "forearm",
    "lowerarm": "forearm",
    "lowarm": "forearm",
    "elbow": "forearm",
    "hand": "hand",
    "wrist": "hand",
    "upleg": "upleg",
    "upperleg": "upleg",
    "thigh": "upleg",
    "leg": "leg",
    "lowerleg": "leg",
    "lowleg": "leg",
    "calf": "leg",
    "shin": "leg",
    "knee": "leg",
    "foot": "foot",
    "ankle": "foot",
    "toebase": "toe",
    "toe": "toe",
    "thumb1": "thumb1",
    "thumb2": "thumb2",
    "thumb3": "thumb3",
    "index1": "index1",
    "index2": "index2",
    "index3": "index3",
    "middle1": "middle1",
    "middle2": "middle2",
    "middle3": "middle3",
    "ring1": "ring1",
    "ring2": "ring2",
    "ring3": "ring3",
    "pinky1": "pinky1",
    "pinky2": "pinky2",
    "pinky3": "pinky3",
}


def get_default_reference_weight_dir():
    """既定のリファレンスウェイト専用フォルダ（モデル修正用とは別フォルダ）を返す。"""
    base_dir = os.getenv("MAYA_APP_DIR") or os.path.expanduser("~")
    path = os.path.join(base_dir, "Scripting_Files", REF_WEIGHT_DIR_NAME)
    if not os.path.exists(path):
        os.makedirs(path)
    return path


def _get_prefs_path():
    return os.path.join(get_default_reference_weight_dir(), REF_WEIGHT_PREFS_FILENAME)


def load_reference_weight_prefs():
    """リファレンスウェイトタブの保存先フォルダや前回設定を読み込む。"""
    defaults = {
        "custom_dir": "",
        "last_export_name": DEFAULT_REF_WEIGHT_NAME,
    }
    prefs_path = _get_prefs_path()
    if not os.path.exists(prefs_path):
        return defaults
    try:
        with open(prefs_path, "r", encoding="utf-8") as fp:
            data = json.load(fp)
        if not isinstance(data, dict):
            return defaults
        return {
            "custom_dir": str(data.get("custom_dir", "") or "").strip(),
            "last_export_name": str(data.get("last_export_name", DEFAULT_REF_WEIGHT_NAME) or DEFAULT_REF_WEIGHT_NAME).strip(),
        }
    except Exception:
        return defaults


def save_reference_weight_prefs(updates):
    """リファレンスウェイトタブのユーザー設定を保存する。"""
    data = load_reference_weight_prefs()
    if isinstance(updates, dict):
        if "custom_dir" in updates:
            data["custom_dir"] = str(updates["custom_dir"] or "").strip()
        if "last_export_name" in updates:
            val = str(updates["last_export_name"] or "").strip()
            data["last_export_name"] = val or DEFAULT_REF_WEIGHT_NAME
    try:
        with open(_get_prefs_path(), "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return data


def get_active_reference_weight_dir(custom_dir=None):
    """現在有効な保存先フォルダ（ユーザー指定フォルダ優先、未指定時は既定フォルダ）を返す。"""
    raw = custom_dir if custom_dir is not None else load_reference_weight_prefs().get("custom_dir", "")
    raw = str(raw or "").strip()
    target = os.path.normpath(raw) if raw else get_default_reference_weight_dir()
    if not os.path.exists(target):
        os.makedirs(target)
    return target


def sanitize_reference_name(raw_name):
    """保存用ファイル名（拡張子なし）を安全な文字列へ整形する。"""
    text = str(raw_name or "").strip()
    if text.lower().endswith(".json"):
        text = text[:-5].strip()
    text = re.sub(r'[\\/:*?"<>|]+', "_", text).strip(" ._")
    if not text:
        return DEFAULT_REF_WEIGHT_NAME
    return text


def detect_bone_side_and_canonical(bone_name):
    """ボーン名から (side: 'left'|'right'|'center', canonical_part, stripped_body) を推定する。"""
    short = str(bone_name or "").split("|")[-1].split(":")[-1].strip()
    low = short.lower()

    # よくあるリグ接頭辞を先頭から除去
    for pfx in _COMMON_RIG_PREFIXES:
        if low.startswith(pfx + "_"):
            low = low[len(pfx) + 1:]
            break
        if low.startswith(pfx) and len(low) > len(pfx) and low[len(pfx)].isalpha():
            low = low[len(pfx):]
            break

    # キャラ名プレフィックス（例: mia_LeftArm -> leftarm, hero_hips -> hips）の除去
    if "_" in low:
        head, tail = low.split("_", 1)
        if tail and (
            tail.startswith("left")
            or tail.startswith("right")
            or tail.startswith("l_")
            or tail.startswith("r_")
            or tail in _CANONICAL_ALIASES
            or any(k in tail for k in ("hips", "spine", "neck", "head", "arm", "leg", "hand", "foot", "shoulder", "skirt", "hair"))
        ):
            low = tail

    # 左右判定
    side = "center"
    body = low
    if re.search(r"(^|[_\.\-])left(?=[a-z0-9_\.\-]|$)", body):
        side = "left"
        body = re.sub(r"(^|[_\.\-])left([_\.\-]?)", r"\1", body, count=1)
    elif re.search(r"(^|[_\.\-])right(?=[a-z0-9_\.\-]|$)", body):
        side = "right"
        body = re.sub(r"(^|[_\.\-])right([_\.\-]?)", r"\1", body, count=1)
    elif re.search(r"(^|[_\.\-])l([_\.\-])", body):
        side = "left"
        body = re.sub(r"(^|[_\.\-])l[_\.\-]", r"\1", body, count=1)
    elif re.search(r"(^|[_\.\-])r([_\.\-])", body):
        side = "right"
        body = re.sub(r"(^|[_\.\-])r[_\.\-]", r"\1", body, count=1)
    elif re.search(r"[_\.\-]l$", body):
        side = "left"
        body = re.sub(r"[_\.\-]l$", "", body)
    elif re.search(r"[_\.\-]r$", body):
        side = "right"
        body = re.sub(r"[_\.\-]r$", "", body)

    body_compact = re.sub(r"[^a-z0-9]+", "", body).strip()
    # 指の HandThumb1 -> thumb1 等を吸収
    hand_finger_m = re.match(r"^hand(thumb|index|middle|ring|pinky)(\d+)$", body_compact)
    if hand_finger_m:
        body_compact = hand_finger_m.group(1) + hand_finger_m.group(2)

    canonical = _CANONICAL_ALIASES.get(body_compact, body_compact)
    return side, canonical, body_compact


def is_helper_ex_bone(bone_name):
    """補助ボーン（*_EX / *_EX1 / *_EX2 / *Helper / *Roll / *Twist 等）かどうかを判定する（Index 等の誤判定を除外）。"""
    short = str(bone_name or "").split("|")[-1].split(":")[-1].strip()
    low = short.lower()
    if any(k in low for k in ("helper", "roll", "twist", "corrective", "ribbon")):
        return True
    if re.search(r"ex\d*$", low) and not re.search(r"(index|flex|apex|vertex|complex|convex)\d*$", low):
        return True
    return False


def classify_bone_region(canonical_name):
    """正規化部位名から大分類（torso_head / arm_shoulder / hand_fingers / leg_foot / other）を返す。"""
    c = str(canonical_name or "").lower()
    if c in ("root", "hips", "spine", "spine1", "spine2", "spine3", "neck", "neck1", "head"):
        return "torso_head"
    if c in ("shoulder", "upperarm", "forearm"):
        return "arm_shoulder"
    if c == "hand" or re.match(r"^(thumb|index|middle|ring|pinky)\d*$", c):
        return "hand_fingers"
    if c in ("upleg", "leg", "foot", "toe"):
        return "leg_foot"
    return "other"


def get_skin_cluster_for_mesh(mesh_node):
    """対象ポリゴンメッシュに接続されている skinCluster 名を返す。"""
    if not mesh_node or not cmds.objExists(mesh_node):
        return None
    try:
        shapes = cmds.listRelatives(mesh_node, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
        targets = shapes if shapes else [mesh_node]
        for tgt in targets:
            hist = cmds.listHistory(tgt, pruneDagObjects=True) or []
            scs = cmds.ls(hist, type="skinCluster") or []
            if scs:
                return scs[0]
            hist_all = cmds.listHistory(tgt) or []
            scs_all = cmds.ls(hist_all, type="skinCluster") or []
            if scs_all:
                return scs_all[0]
    except Exception:
        return None
    return None


def get_visible_mesh_dag(mesh_transform):
    """トランスフォーム配下の可視ポリゴンメッシュシェイプ MDagPath を返す。"""
    shapes = cmds.listRelatives(mesh_transform, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
    for sh in shapes:
        try:
            if cmds.getAttr(sh + ".intermediateObject"):
                continue
        except Exception:
            pass
        sel = om2.MGlobal.getSelectionListByName(sh)
        return sel.getDagPath(0)
    return None


def collect_skinned_meshes_from_selection(selection=None):
    """現在の選択（メッシュ・グループ・コンポーネント）から対象スキニング済みメッシュ一覧と選択頂点マップを返す。"""
    sel_items = list(selection) if selection is not None else (cmds.ls(sl=True, long=True) or [])
    meshes = []
    seen = set()
    selected_vtx_map = {}

    # 頂点／エッジ／フェース選択があれば頂点へ変換してメッシュ単位で集約する
    comp_items = [s for s in sel_items if "." in s]
    if comp_items:
        try:
            vtx_converted = cmds.polyListComponentConversion(comp_items, toVertex=True) or []
            vtx_expanded = cmds.ls(vtx_converted, flatten=True, long=True) or []
            for vp in vtx_expanded:
                m = re.match(r"^(.*)\.vtx\[(\d+)\]$", vp)
                if not m:
                    continue
                node_p = m.group(1)
                vid = int(m.group(2))
                if cmds.nodeType(node_p) == "mesh":
                    ps = cmds.listRelatives(node_p, parent=True, fullPath=True) or []
                    node_p = ps[0] if ps else node_p
                selected_vtx_map.setdefault(node_p, set()).add(vid)
        except Exception:
            pass

    def _register_mesh_xf(xf_long):
        if not xf_long or xf_long in seen or not cmds.objExists(xf_long):
            return
        if get_skin_cluster_for_mesh(xf_long):
            seen.add(xf_long)
            meshes.append(xf_long)

    for item in sel_items:
        node = item.split(".")[0]
        if not cmds.objExists(node):
            continue
        ntype = cmds.nodeType(node)
        if ntype == "mesh":
            ps = cmds.listRelatives(node, parent=True, fullPath=True) or []
            if ps:
                _register_mesh_xf(ps[0])
        elif ntype == "transform":
            direct_shapes = cmds.listRelatives(node, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
            if direct_shapes:
                _register_mesh_xf(node)
            else:
                # グループ選択時は配下のスキニング済みメッシュをすべて収集する
                desc_meshes = cmds.listRelatives(node, allDescendents=True, type="mesh", fullPath=True) or []
                for sh in desc_meshes:
                    try:
                        if cmds.getAttr(sh + ".intermediateObject"):
                            continue
                    except Exception:
                        pass
                    ps = cmds.listRelatives(sh, parent=True, fullPath=True) or []
                    if ps:
                        _register_mesh_xf(ps[0])

    # 選択頂点マップの集合をソート済みリストへ変換する
    vtx_map_sorted = {k: sorted(v) for k, v in selected_vtx_map.items() if k in seen}
    return meshes, vtx_map_sorted


def _capture_bone_record(joint_long):
    """単一ジョイントの 0F 構造情報（位置・親・向き・ボーン長・正規化部位名）を収集する。"""
    short_n = joint_long.split("|")[-1]
    parents = cmds.listRelatives(joint_long, parent=True, type="joint", fullPath=True) or []
    parent_short = parents[0].split("|")[-1] if parents else ""

    pos = tuple(float(v) for v in cmds.xform(joint_long, query=True, worldSpace=True, translation=True))
    try:
        jo = tuple(float(v) for v in cmds.getAttr(joint_long + ".jointOrient")[0])
    except Exception:
        jo = (0.0, 0.0, 0.0)

    children = cmds.listRelatives(joint_long, children=True, type="joint", fullPath=True) or []
    if children:
        c_pos = tuple(float(v) for v in cmds.xform(children[0], query=True, worldSpace=True, translation=True))
        vec = (c_pos[0] - pos[0], c_pos[1] - pos[1], c_pos[2] - pos[2])
        blen = math.sqrt(vec[0] * vec[0] + vec[1] * vec[1] + vec[2] * vec[2])
    else:
        vec = (0.0, 0.0, 0.0)
        blen = 0.0

    side, canonical, body_compact = detect_bone_side_and_canonical(short_n)
    return {
        "short_name": short_n,
        "full_path": joint_long,
        "parent_short": parent_short,
        "world_pos": [round(pos[0], 6), round(pos[1], 6), round(pos[2], 6)],
        "joint_orient": [round(jo[0], 4), round(jo[1], 4), round(jo[2], 4)],
        "bone_vec": [round(vec[0], 6), round(vec[1], 6), round(vec[2], 6)],
        "bone_length": round(blen, 6),
        "side": side,
        "canonical": canonical,
        "body_token": body_compact,
    }


def _capture_single_mesh_reference(mesh_long):
    """単一スキニング済みメッシュの形状・法線・三角形・全頂点スパースウェイト・統計を取得する。"""
    sc = get_skin_cluster_for_mesh(mesh_long)
    if not sc:
        raise RuntimeError(u"スキンクラスタが見つかりません: {0}".format(mesh_long))
    shape_dag = get_visible_mesh_dag(mesh_long)
    if shape_dag is None:
        raise RuntimeError(u"可視ポリゴンシェイプが見つかりません: {0}".format(mesh_long))

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = mesh_fn.numVertices
    if num_verts <= 0:
        raise RuntimeError(u"頂点数が 0 のメッシュです: {0}".format(mesh_long))

    # OpenMaya API 2.0（内部 cm 基準）でワールド頂点座標・頂点法線・三角形を取得する
    pts = mesh_fn.getPoints(om2.MSpace.kWorld)
    verts_list = []
    bb_min = [float("inf"), float("inf"), float("inf")]
    bb_max = [float("-inf"), float("-inf"), float("-inf")]
    for p in pts:
        x, y, z = float(p.x), float(p.y), float(p.z)
        verts_list.append([round(x, 6), round(y, 6), round(z, 6)])
        if x < bb_min[0]:
            bb_min[0] = x
        if y < bb_min[1]:
            bb_min[1] = y
        if z < bb_min[2]:
            bb_min[2] = z
        if x > bb_max[0]:
            bb_max[0] = x
        if y > bb_max[1]:
            bb_max[1] = y
        if z > bb_max[2]:
            bb_max[2] = z

    normals_list = []
    for vid in range(num_verts):
        try:
            n = mesh_fn.getVertexNormal(vid, True, om2.MSpace.kWorld)
            normals_list.append([round(float(n.x), 5), round(float(n.y), 5), round(float(n.z), 5)])
        except Exception:
            normals_list.append([0.0, 1.0, 0.0])

    _tri_counts, tri_vids = mesh_fn.getTriangles()
    tris_list = []
    for i in range(0, len(tri_vids), 3):
        tris_list.append([int(tri_vids[i]), int(tri_vids[i + 1]), int(tri_vids[i + 2])])

    skin_sel = om2.MGlobal.getSelectionListByName(sc)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    inf_dags = skin_fn.influenceObjects()
    inf_count = len(inf_dags)
    infs_full = [d.fullPathName() for d in inf_dags]
    infs_short = [p.split("|")[-1] for p in infs_full]

    comp_fn = om2.MFnSingleIndexedComponent()
    vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
    comp_fn.setCompleteData(num_verts)
    flat_weights, _ = skin_fn.getWeights(shape_dag, vtx_comp)

    sparse_weights = []
    inf_vtx_cnt = [0] * inf_count
    inf_sum = [0.0] * inf_count
    inf_max = [0.0] * inf_count
    max_inf_used = 0

    for vid in range(num_verts):
        base = vid * inf_count
        row = []
        for idx in range(inf_count):
            w = float(flat_weights[base + idx])
            if w > WEIGHT_EPSILON:
                row.append([idx, round(w, 6)])
                inf_vtx_cnt[idx] += 1
                inf_sum[idx] += w
                if w > inf_max[idx]:
                    inf_max[idx] = w
        if len(row) > max_inf_used:
            max_inf_used = len(row)
        sparse_weights.append(row)

    bone_stats = {}
    for idx, s_name in enumerate(infs_short):
        cnt = inf_vtx_cnt[idx]
        bone_stats[s_name] = {
            "vertex_count": cnt,
            "avg_weight": round(inf_sum[idx] / float(cnt), 5) if cnt > 0 else 0.0,
            "max_weight": round(inf_max[idx], 5),
        }

    skin_params = {
        "maxInfluences": int(cmds.getAttr(sc + ".maxInfluences")) if cmds.objExists(sc + ".maxInfluences") else 4,
        "maintainMaxInfluences": bool(cmds.getAttr(sc + ".maintainMaxInfluences")) if cmds.objExists(sc + ".maintainMaxInfluences") else False,
        "skinningMethod": int(cmds.getAttr(sc + ".skinningMethod")) if cmds.objExists(sc + ".skinningMethod") else 0,
        "normalizeWeights": int(cmds.getAttr(sc + ".normalizeWeights")) if cmds.objExists(sc + ".normalizeWeights") else 1,
        "observedMaxInfluences": int(max_inf_used),
    }

    return {
        "mesh_short": mesh_long.split("|")[-1],
        "mesh_long": mesh_long,
        "vertex_count": int(num_verts),
        "triangle_count": len(tris_list),
        "influences": infs_short,
        "influences_full": infs_full,
        "skin_params": skin_params,
        "bbox_min": [round(v, 6) for v in bb_min],
        "bbox_max": [round(v, 6) for v in bb_max],
        "vertices": verts_list,
        "normals": normals_list,
        "triangles": tris_list,
        "weights": sparse_weights,
        "bone_stats": bone_stats,
    }, infs_full


def export_reference_weight_json(
    meshes=None,
    save_name=DEFAULT_REF_WEIGHT_NAME,
    save_dir=None,
    move_to_frame_zero=True,
    restore_original_frame=True,
    memo="",
    overwrite=True,
):
    """選択中（または指定）メッシュ群のウェイトとボーン構造を 0F 基準で JSON 書き出しする。"""
    if meshes:
        target_meshes = []
        seen = set()
        for m in meshes:
            if m and cmds.objExists(m):
                ml = (cmds.ls(m, long=True) or [m])[0]
                if ml not in seen and get_skin_cluster_for_mesh(ml):
                    seen.add(ml)
                    target_meshes.append(ml)
    else:
        target_meshes, _ = collect_skinned_meshes_from_selection()

    if not target_meshes:
        raise RuntimeError(u"書き出し対象のスキニング済みメッシュが見つかりません。メッシュまたはモデルを選択してください。")

    safe_name = sanitize_reference_name(save_name)
    out_dir = get_active_reference_weight_dir(save_dir)
    out_path = os.path.join(out_dir, safe_name + ".json")
    if (not overwrite) and os.path.exists(out_path):
        raise FileExistsError(u"同名のファイルが既に存在します: {0}".format(out_path))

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

        mesh_records = []
        all_bone_paths = []
        seen_bones = set()
        total_verts = 0

        for mesh_long in target_meshes:
            m_rec, infs_full = _capture_single_mesh_reference(mesh_long)
            mesh_records.append(m_rec)
            total_verts += int(m_rec["vertex_count"])
            for bp in infs_full:
                if bp not in seen_bones and cmds.objExists(bp):
                    seen_bones.add(bp)
                    all_bone_paths.append(bp)

        # インフルエンスの親ジョイント階層も参照用に補助登録する
        extra_parents = []
        for bp in list(all_bone_paths):
            cur = bp
            while True:
                ps = cmds.listRelatives(cur, parent=True, type="joint", fullPath=True) or []
                if not ps:
                    break
                cur = ps[0]
                if cur not in seen_bones:
                    seen_bones.add(cur)
                    extra_parents.append(cur)
        all_bone_paths = extra_parents + all_bone_paths
        bone_records = [_capture_bone_record(bp) for bp in all_bone_paths if cmds.objExists(bp)]

        payload = {
            "schema": REF_WEIGHT_SCHEMA,
            "version": REF_WEIGHT_SCHEMA_VERSION,
            "name": safe_name,
            "saved_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "captured_frame": float(cmds.currentTime(query=True)),
            "memo": str(memo or "").strip(),
            "mesh_count": len(mesh_records),
            "bone_count": len(bone_records),
            "total_vertices": int(total_verts),
            "bones": bone_records,
            "meshes": mesh_records,
        }

        with open(out_path, "w", encoding="utf-8") as fp:
            json.dump(payload, fp, ensure_ascii=False)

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

    return out_path, payload


def list_reference_weight_files(target_dir=None):
    """指定フォルダ内のリファレンスウェイト JSON 一覧（メタ情報辞書リスト）を返す。"""
    folder = get_active_reference_weight_dir(target_dir)
    if not os.path.isdir(folder):
        return []

    entries = []
    for fname in sorted(os.listdir(folder)):
        if not fname.lower().endswith(".json") or fname == REF_WEIGHT_PREFS_FILENAME:
            continue
        full_path = os.path.join(folder, fname)
        if not os.path.isfile(full_path):
            continue
        try:
            with open(full_path, "r", encoding="utf-8") as fp:
                data = json.load(fp)
            if not isinstance(data, dict):
                continue
            if data.get("schema") != REF_WEIGHT_SCHEMA and ("meshes" not in data or "bones" not in data):
                continue
            meshes = data.get("meshes") or []
            bones = data.get("bones") or []
            entries.append({
                "path": full_path,
                "filename": fname,
                "name": str(data.get("name") or os.path.splitext(fname)[0]),
                "saved_at": str(data.get("saved_at") or ""),
                "memo": str(data.get("memo") or ""),
                "mesh_count": int(data.get("mesh_count", len(meshes))),
                "bone_count": int(data.get("bone_count", len(bones))),
                "total_vertices": int(data.get("total_vertices", sum(int(m.get("vertex_count", 0)) for m in meshes))),
                "mesh_names": [str(m.get("mesh_short", "")) for m in meshes],
            })
        except Exception:
            continue

    entries.sort(key=lambda e: (e.get("saved_at", ""), e.get("name", "")), reverse=True)
    return entries


def load_reference_weight_json(file_path):
    """指定パスのリファレンスウェイト JSON を読み込んで辞書で返す。"""
    if not file_path or not os.path.isfile(file_path):
        raise RuntimeError(u"指定された JSON ファイルが見つかりません: {0}".format(file_path))
    with open(file_path, "r", encoding="utf-8") as fp:
        data = json.load(fp)
    if not isinstance(data, dict) or "meshes" not in data:
        raise RuntimeError(u"有効なリファレンスウェイト JSON ではありません: {0}".format(file_path))
    return data


def rename_reference_weight_file(file_path, new_name):
    """保存済みリファレンスウェイト JSON のファイル名と内部 name を安全に変更する。"""
    if not file_path or not os.path.isfile(file_path):
        raise RuntimeError(u"対象ファイルが見つかりません。")
    safe_new = sanitize_reference_name(new_name)
    folder = os.path.dirname(file_path)
    new_path = os.path.join(folder, safe_new + ".json")
    if os.path.normcase(new_path) == os.path.normcase(file_path):
        return file_path
    if os.path.exists(new_path):
        raise FileExistsError(u"変更先と同名のファイルが既に存在します: {0}".format(safe_new + ".json"))

    data = load_reference_weight_json(file_path)
    data["name"] = safe_new
    with open(new_path, "w", encoding="utf-8") as fp:
        json.dump(data, fp, ensure_ascii=False)
    try:
        os.remove(file_path)
    except Exception:
        pass
    return new_path


def delete_reference_weight_file(file_path):
    """保存済みリファレンスウェイト JSON を削除する。"""
    if file_path and os.path.isfile(file_path):
        os.remove(file_path)
        return True
    return False

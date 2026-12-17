# -*- coding: utf-8 -*-
"""モデル＆ボーン修正用の JSON 退避・復元・補間・記憶ジョイント管理コア処理。"""

import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import sys

from maya import cmds
import maya.api.OpenMaya as om2
import maya.api.OpenMayaAnim as oma2
import maya.api.OpenMayaRender as omr

from ... import common
from .. import rig_cleanup_helper


WEIGHT_EPSILON = 1e-6
DATA_DIR_NAME = "siweighteditor_improve_model_edit"
LAST_JOINT_CACHE_FILENAME = "_last_joint_cache.json"
MODEL_EDIT_PREFS_FILENAME = "_model_edit_prefs.json"
OLD_JSON_DIR_NAME = "_old"
BACKUP_DIR_NAME = "_backups"
COMBINE_SUFFIX = "_Combine"
MEMORY_RECORD_PREFIX = "memory://"


def _get_memory_store():
    """リロードやウィンドウ再生成でも消えない Maya プロセス内メモリ保持辞書を返す。"""
    store = getattr(sys, "_siwe_model_edit_memory_records", None)
    if not isinstance(store, dict):
        store = {}
        setattr(sys, "_siwe_model_edit_memory_records", store)
    return store


def _get_weight_dirty_state():
    """ウェイト変更検知フラグのプロセス内共有状態を返す。"""
    st = getattr(sys, "_siwe_model_edit_weight_dirty_state", None)
    if not isinstance(st, dict):
        st = {"dirty": False, "reason": ""}
        setattr(sys, "_siwe_model_edit_weight_dirty_state", st)
    return st


def _get_weight_modified_listeners():
    """ウェイト変更通知を受け取る UI リスナー一覧を返す。"""
    listeners = getattr(sys, "_siwe_model_edit_weight_listeners", None)
    if not isinstance(listeners, list):
        listeners = []
        setattr(sys, "_siwe_model_edit_weight_listeners", listeners)
    return listeners


def is_memory_record_path(path):
    """指定パスがメモリ保持レコード（memory://...）かどうかを判定する。"""
    return isinstance(path, str) and path.startswith(MEMORY_RECORD_PREFIX)


def normalize_record_key(path):
    """レコード識別子（メモリキーまたはファイルパス）を比較用に正規化して返す。"""
    if not path:
        return ""
    if is_memory_record_path(path):
        return str(path)
    return os.path.normcase(os.path.abspath(path))


def make_memory_record_key(mesh_long):
    """メッシュフルパスからメモリ保持レコード用キーを生成する。"""
    return MEMORY_RECORD_PREFIX + str(mesh_long or "")


def get_memory_records():
    """現在メモリ上に保持されている全レコード辞書（キー -> ペイロード）のコピーを返す。"""
    return dict(_get_memory_store())


def get_memory_payload(mem_key):
    """指定キーのメモリ保持ペイロードを返す（存在しなければ None）。"""
    return _get_memory_store().get(mem_key)


def set_memory_payload(mem_key, payload):
    """指定キーへメモリ保持ペイロードを格納する。"""
    _get_memory_store()[mem_key] = payload
    return mem_key


def delete_memory_record(mem_key):
    """指定キーのメモリ保持レコードを削除する。"""
    store = _get_memory_store()
    if mem_key in store:
        del store[mem_key]
        return True
    return False


def clear_memory_records():
    """メモリ上に保持している全レコードをクリアする。"""
    _get_memory_store().clear()


def _get_reused_json_store():
    """既存ディスク JSON を書き換えずに修正中として扱う軽量状態辞書を返す。"""
    store = getattr(sys, "_siwe_model_edit_reused_json_editing", None)
    if not isinstance(store, dict):
        store = {}
        setattr(sys, "_siwe_model_edit_reused_json_editing", store)
    return store


def mark_reused_json_editing(json_path, mesh_long=None, saved_frame=None, edit_frame=None):
    """既存ディスク JSON を書き換えずに修正中（再利用）として登録する。"""
    key = normalize_record_key(json_path)
    if not key:
        return None
    short_name = str(mesh_long or "").split("|")[-1] if mesh_long else ""
    info = {
        "path": json_path,
        "mesh_long": mesh_long or "",
        "mesh_short": short_name,
        "saved_frame": saved_frame,
        "edit_frame": edit_frame,
    }
    _get_reused_json_store()[key] = info
    return info


def unmark_reused_json_editing(json_path):
    """既存ディスク JSON の修正中（再利用）登録を解除する。"""
    key = normalize_record_key(json_path)
    store = _get_reused_json_store()
    if key in store:
        del store[key]
        return True
    return False


def get_reused_json_editing_info(json_path):
    """指定 JSON パスが再利用で修正中であればその付帯情報辞書を返す（未登録なら None）。"""
    key = normalize_record_key(json_path)
    if not key:
        return None
    return _get_reused_json_store().get(key)


def clear_reused_json_editing():
    """すべての再利用修正中マークをクリアする。"""
    _get_reused_json_store().clear()


def record_exists(rec_path):
    """メモリレコードまたはディスク JSON ファイルが存在するか返す。"""
    if not rec_path:
        return False
    if is_memory_record_path(rec_path):
        return rec_path in _get_memory_store()
    return os.path.exists(rec_path)


def load_record_payload(rec_path):
    """メモリレコードまたはディスク JSON ファイルからペイロード辞書を読み込んで返す。"""
    if is_memory_record_path(rec_path):
        data = get_memory_payload(rec_path)
        if data is None:
            raise RuntimeError("Memory record does not exist: {0}".format(rec_path))
        return data
    with open(rec_path, "r") as fp:
        return json.load(fp)


def save_record_payload(rec_path, payload):
    """メモリレコードまたはディスク JSON ファイルへペイロード辞書を保存する。"""
    if is_memory_record_path(rec_path):
        set_memory_payload(rec_path, payload)
        return rec_path
    with open(rec_path, "w") as fp:
        json.dump(payload, fp)
    return rec_path


def _is_callback_owner_alive(callback):
    """コールバックの所有オブジェクトが破棄済み Qt ウィジェットでないか判定する。"""
    owner = getattr(callback, "__self__", None)
    if owner is None:
        return True
    try:
        from ... import qt
        shiboken_mod = getattr(qt, "shiboken", None)
        if shiboken_mod is not None and hasattr(shiboken_mod, "isValid"):
            # Qt ラッパーオブジェクトのみ生存チェックする（通常 Python オブジェクトは対象外）
            if hasattr(owner, "metaObject") or hasattr(owner, "objectName"):
                return bool(shiboken_mod.isValid(owner))
    except Exception:
        pass
    return True


def _notify_weight_modified_listeners():
    """登録済みの UI リスナーへウェイト変更状態の変化を安全に通知する。"""
    listeners = _get_weight_modified_listeners()
    alive = []
    for cb in list(listeners):
        if not _is_callback_owner_alive(cb):
            continue
        try:
            cb()
            alive.append(cb)
        except Exception:
            pass
    listeners[:] = alive


def register_weight_modified_listener(callback):
    """ウェイト変更通知を受け取るコールバックを登録する。"""
    if not callable(callback):
        return
    listeners = _get_weight_modified_listeners()
    # 既に破棄済みの古いリスナーがあれば登録時に掃除する
    listeners[:] = [cb for cb in listeners if _is_callback_owner_alive(cb)]
    if callback not in listeners:
        listeners.append(callback)


def unregister_weight_modified_listener(callback):
    """登録済みのウェイト変更通知コールバックを解除する。"""
    listeners = _get_weight_modified_listeners()
    listeners[:] = [cb for cb in listeners if cb is not callback]


def mark_weights_modified(reason=""):
    """ウェイト値が調整されたことを記録し、状態変化時のみ UI リスナーへ通知する。"""
    st = _get_weight_dirty_state()
    was_dirty = bool(st.get("dirty", False))
    st["dirty"] = True
    st["reason"] = str(reason or "")
    # 既に dirty 状態なら毎回通知してディスク確認・UI 再描画を繰り返さない
    if not was_dirty:
        _notify_weight_modified_listeners()


def clear_weights_modified():
    """JSON 保存完了後にウェイト変更フラグをクリアして UI 状態を更新する。"""
    st = _get_weight_dirty_state()
    st["dirty"] = False
    st["reason"] = ""
    _notify_weight_modified_listeners()


def is_weights_modified():
    """前回 JSON 保存以降にウェイト値が調整されたかどうかを返す。"""
    return bool(_get_weight_dirty_state().get("dirty", False))


def get_weights_modified_reason():
    """ウェイト変更フラグが立った理由ラベルを返す。"""
    return str(_get_weight_dirty_state().get("reason", ""))


def list_disk_json_backup_paths(storage_dir=None):
    """保存フォルダ直下に存在する有効なウェイトバックアップ JSON パス一覧を返す。"""
    target_dir = storage_dir if storage_dir is not None else _active_storage_dir()
    if not target_dir or not os.path.isdir(target_dir):
        return []
    result = []
    for fname in sorted(os.listdir(target_dir)):
        if (
            not fname.lower().endswith(".json")
            or fname == LAST_JOINT_CACHE_FILENAME
            or fname == MODEL_EDIT_PREFS_FILENAME
        ):
            continue
        full_p = os.path.join(target_dir, fname)
        if not os.path.isfile(full_p):
            continue
        try:
            with open(full_p, "r") as fp:
                data = json.load(fp)
            if isinstance(data, dict) and ("weights" in data) and ("influences" in data):
                result.append(full_p)
        except Exception:
            continue
    return result


def has_any_disk_json_backup(storage_dir=None):
    """有効なディスク JSON バックアップが 1 件以上保存されているか返す（1 件見つけた時点で即終了）。"""
    target_dir = storage_dir if storage_dir is not None else _active_storage_dir()
    if not target_dir or not os.path.isdir(target_dir):
        return False
    for fname in sorted(os.listdir(target_dir)):
        if (
            not fname.lower().endswith(".json")
            or fname == LAST_JOINT_CACHE_FILENAME
            or fname == MODEL_EDIT_PREFS_FILENAME
        ):
            continue
        full_p = os.path.join(target_dir, fname)
        if not os.path.isfile(full_p):
            continue
        try:
            with open(full_p, "r") as fp:
                data = json.load(fp)
            if isinstance(data, dict) and ("weights" in data) and ("influences" in data):
                return True
        except Exception:
            continue
    return False


def find_disk_json_for_mesh(mesh_long, storage_dir=None):
    """指定メッシュに対応する最新のディスク JSON ファイルパスを探して返す（未保存なら None）。"""
    target_dir = storage_dir if storage_dir is not None else _active_storage_dir()
    if not target_dir or not os.path.isdir(target_dir):
        return None

    direct_candidates = [
        os.path.join(target_dir, _make_safe_filename(mesh_long)),
        os.path.join(target_dir, _make_legacy_safe_filename(mesh_long)),
    ]
    for cand in direct_candidates:
        if os.path.isfile(cand):
            try:
                with open(cand, "r") as fp:
                    data = json.load(fp)
                if isinstance(data, dict) and ("weights" in data) and ("influences" in data):
                    if data.get("mesh_long") == mesh_long or data.get("mesh_short") == mesh_long.split("|")[-1]:
                        return cand
            except Exception:
                pass

    short_name = str(mesh_long or "").split("|")[-1]
    fallback_match = None
    fallback_time = ""
    for full_p in list_disk_json_backup_paths(storage_dir=target_dir):
        try:
            with open(full_p, "r") as fp:
                data = json.load(fp)
            if data.get("mesh_long") == mesh_long:
                return full_p
            if data.get("mesh_short") == short_name:
                saved_at = str(data.get("saved_at", ""))
                if fallback_match is None or saved_at >= fallback_time:
                    fallback_match = full_p
                    fallback_time = saved_at
        except Exception:
            continue
    return fallback_match


def has_mesh_weights_changed_since_json(mesh_long, json_path=None, tol=1e-5, storage_dir=None):
    """現在シーンのメッシュウェイトと保存済みディスク JSON を実比較し、(変更ありか, 理由) を返す。"""
    target_json = json_path if json_path else find_disk_json_for_mesh(mesh_long, storage_dir=storage_dir)
    if not target_json or not os.path.isfile(target_json):
        return True, "no_json"

    try:
        with open(target_json, "r") as fp:
            saved = json.load(fp)
    except Exception:
        return True, "json_read_error"

    skin_cluster = _get_skin_cluster(mesh_long)
    shape_dag = _get_visible_mesh_dag(mesh_long)
    if not skin_cluster or shape_dag is None:
        return True, "no_skin"

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = mesh_fn.numVertices
    saved_vtx_count = int(saved.get("vertex_count", -1))
    saved_weights = saved.get("weights") or []
    if num_verts != saved_vtx_count or len(saved_weights) != num_verts:
        return True, "vertex_count_changed"

    skin_sel = om2.MGlobal.getSelectionListByName(skin_cluster)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    cur_inf_dags = skin_fn.influenceObjects()
    cur_inf_count = len(cur_inf_dags)
    if cur_inf_count == 0:
        return True, "no_influences"

    saved_infs = saved.get("influences") or []
    cur_long_to_idx = {}
    cur_short_to_idx = {}
    for idx in range(cur_inf_count):
        full_p = cur_inf_dags[idx].fullPathName()
        cur_long_to_idx[full_p] = idx
        cur_short_to_idx[full_p.split("|")[-1]] = idx

    saved_to_cur_idx = {}
    for old_idx, s_inf in enumerate(saved_infs):
        if s_inf in cur_long_to_idx:
            saved_to_cur_idx[old_idx] = cur_long_to_idx[s_inf]
        else:
            s_short = s_inf.split("|")[-1]
            if s_short in cur_short_to_idx:
                saved_to_cur_idx[old_idx] = cur_short_to_idx[s_short]

    comp_fn = om2.MFnSingleIndexedComponent()
    vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
    comp_fn.setCompleteData(num_verts)
    flat_weights, _ = skin_fn.getWeights(shape_dag, vtx_comp)

    tol_f = float(tol)
    for vid in range(num_verts):
        base = vid * cur_inf_count
        saved_map = {}
        for old_inf_idx, w_val in saved_weights[vid]:
            w_f = float(w_val)
            if w_f <= WEIGHT_EPSILON:
                continue
            cur_idx = saved_to_cur_idx.get(old_inf_idx)
            if cur_idx is None:
                return True, "influences_changed"
            saved_map[cur_idx] = saved_map.get(cur_idx, 0.0) + w_f

        for cur_idx in range(cur_inf_count):
            cur_w = float(flat_weights[base + cur_idx])
            exp_w = saved_map.get(cur_idx, 0.0)
            if abs(cur_w - exp_w) > tol_f:
                return True, "weights_changed"

    return False, "unchanged"


def _active_storage_dir():
    """ファサード側の _get_storage_dir 差し替えにも対応しつつ保存先ディレクトリを返す。"""
    facade = sys.modules.get("siweighteditor_improve.tools.model_edit_window")
    if facade is not None:
        override = getattr(facade, "_get_storage_dir", None)
        if callable(override) and override is not _get_storage_dir:
            return override()
    return _get_storage_dir()


def _get_storage_dir():
    """モデリング修正用 JSON バックアップの保存ディレクトリを返す。"""
    base_dir = os.getenv("MAYA_APP_DIR") or os.path.expanduser("~")
    path = os.path.join(base_dir, "Scripting_Files", DATA_DIR_NAME)
    if not os.path.exists(path):
        os.makedirs(path)
    return path


def _get_last_joint_cache_path():
    """修正開始時の記憶ジョイントを一時保存するキャッシュ JSON パスを返す。"""
    return os.path.join(_active_storage_dir(), LAST_JOINT_CACHE_FILENAME)


def _get_model_edit_prefs_path():
    """モデル修正ウィンドウの UI 設定（シンメトリ等）を保存する JSON パスを返す。"""
    return os.path.join(_active_storage_dir(), MODEL_EDIT_PREFS_FILENAME)


def load_model_edit_prefs():
    """保存済みのモデル修正 UI 設定を読み込んで返す（未保存時は初期値）。"""
    defaults = {
        "symmetry_enabled": False,
        "symmetry_space": "world",
        "symmetry_axis": "x",
        "memory_only": False,
        "skip_weight_save": False,
        "dockable": False,
        "tab_visibility": {},
        "tab_order": [],
    }
    prefs_path = _get_model_edit_prefs_path()
    if not os.path.exists(prefs_path):
        return defaults
    try:
        with open(prefs_path, "r") as fp:
            data = json.load(fp)
        if not isinstance(data, dict):
            return defaults
        space = str(data.get("symmetry_space", "world")).lower()
        if space not in ("object", "world"):
            space = "world"
        axis = str(data.get("symmetry_axis", "x")).lower()
        if axis not in ("x", "y", "z"):
            axis = "x"
        raw_tab_vis = data.get("tab_visibility")
        tab_vis = {}
        if isinstance(raw_tab_vis, dict):
            for tab_k, tab_v in raw_tab_vis.items():
                tab_vis[str(tab_k)] = bool(tab_v)
        raw_tab_order = data.get("tab_order")
        tab_order = []
        if isinstance(raw_tab_order, list):
            seen_order = set()
            for tab_k in raw_tab_order:
                key_str = str(tab_k)
                if key_str and key_str not in seen_order:
                    seen_order.add(key_str)
                    tab_order.append(key_str)
        return {
            "symmetry_enabled": bool(data.get("symmetry_enabled", False)),
            "symmetry_space": space,
            "symmetry_axis": axis,
            "memory_only": bool(data.get("memory_only", False)),
            "skip_weight_save": bool(data.get("skip_weight_save", False)),
            "dockable": bool(data.get("dockable", False)),
            "tab_visibility": tab_vis,
            "tab_order": tab_order,
        }
    except Exception:
        return defaults


def save_model_edit_prefs(prefs):
    """モデル修正 UI 設定（シンメトリ・メモリ保持・ウェイト保存スキップ・ドッキング・タブ表示設定など）を JSON へ保存する。"""
    data = load_model_edit_prefs()
    if isinstance(prefs, dict):
        if "symmetry_enabled" in prefs:
            data["symmetry_enabled"] = bool(prefs["symmetry_enabled"])
        if "symmetry_space" in prefs:
            sp = str(prefs["symmetry_space"]).lower()
            if sp in ("object", "world"):
                data["symmetry_space"] = sp
        if "symmetry_axis" in prefs:
            ax = str(prefs["symmetry_axis"]).lower()
            if ax in ("x", "y", "z"):
                data["symmetry_axis"] = ax
        if "memory_only" in prefs:
            data["memory_only"] = bool(prefs["memory_only"])
        if "skip_weight_save" in prefs:
            data["skip_weight_save"] = bool(prefs["skip_weight_save"])
        if "dockable" in prefs:
            data["dockable"] = bool(prefs["dockable"])
        if "tab_visibility" in prefs and isinstance(prefs["tab_visibility"], dict):
            cleaned_tv = {}
            for tab_k, tab_v in prefs["tab_visibility"].items():
                cleaned_tv[str(tab_k)] = bool(tab_v)
            data["tab_visibility"] = cleaned_tv
        if "tab_order" in prefs and isinstance(prefs["tab_order"], (list, tuple)):
            cleaned_order = []
            seen_order = set()
            for tab_k in prefs["tab_order"]:
                key_str = str(tab_k)
                if key_str and key_str not in seen_order:
                    seen_order.add(key_str)
                    cleaned_order.append(key_str)
            data["tab_order"] = cleaned_order
    try:
        with open(_get_model_edit_prefs_path(), "w") as fp:
            json.dump(data, fp)
    except Exception:
        pass
    return data


def apply_maya_symmetry_setting(enabled, space="world", axis="x"):
    """Maya のシンメトリ（symmetricModelling）を指定した ON/OFF・空間・軸で設定する。"""
    about_val = str(space or "world").lower()
    if about_val not in ("object", "world"):
        about_val = "world"
    axis_val = str(axis or "x").lower()
    if axis_val not in ("x", "y", "z"):
        axis_val = "x"

    if bool(enabled):
        cmds.symmetricModelling(edit=True, symmetry=True, about=about_val, axis=axis_val)
    else:
        cmds.symmetricModelling(edit=True, symmetry=False)

    return {
        "enabled": bool(enabled),
        "space": about_val,
        "axis": axis_val,
    }


def _save_last_seed_joints(joint_paths):
    """使用したジョイント名一覧を一時キャッシュ JSON へ保存する。"""
    unique_joints = []
    seen = set()
    for jnt in (joint_paths or []):
        if jnt and jnt not in seen:
            seen.add(jnt)
            unique_joints.append(jnt)
    if not unique_joints:
        return []
    payload = {
        "saved_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "joints": unique_joints,
    }
    try:
        with open(_get_last_joint_cache_path(), "w") as fp:
            json.dump(payload, fp)
    except Exception:
        pass
    return unique_joints


def _load_last_seed_joints():
    """一時キャッシュ JSON から記憶済みのジョイント名一覧を読み込む。"""
    cache_path = _get_last_joint_cache_path()
    if not os.path.exists(cache_path):
        return []
    try:
        with open(cache_path, "r") as fp:
            data = json.load(fp)
        joints = data.get("joints") or []
        return [j for j in joints if isinstance(j, str) and j]
    except Exception:
        return []


def _clear_last_seed_joints():
    """記憶済みジョイントの一時キャッシュを削除する。"""
    cache_path = _get_last_joint_cache_path()
    try:
        if os.path.exists(cache_path):
            os.remove(cache_path)
    except Exception:
        pass


def _resolve_cached_joints(cached_joints):
    """記憶済みジョイント一覧を現在シーンに存在するジョイントフルパス一覧へ解決する。"""
    resolved = []
    seen = set()
    for jnt in (cached_joints or []):
        if cmds.objExists(jnt):
            found = cmds.ls(jnt, type="joint", long=True) or []
            for item in found:
                if item not in seen:
                    seen.add(item)
                    resolved.append(item)
            continue
        short_name = jnt.split("|")[-1]
        found = cmds.ls(short_name, type="joint", long=True) or []
        if found and found[0] not in seen:
            seen.add(found[0])
            resolved.append(found[0])
    return resolved


def _is_hips_named_joint(joint_path):
    """ジョイント名（ネームスペース除外）が '[キャラ名]_Hips' 形式かどうかを判定する。"""
    if not joint_path:
        return False
    short_name = str(joint_path).split("|")[-1]
    base_name = short_name.split(":")[-1]
    return bool(re.match(r"^.+_Hips$", base_name, re.IGNORECASE))


def _find_hips_joint_in_skeleton(seed_joints):
    """指定ジョイント群と同一スケルトン内に存在する '[キャラ名]_Hips' ジョイントを探索して返す。"""
    roots = []
    seen_roots = set()
    for jnt in (seed_joints or []):
        if not jnt or not cmds.objExists(jnt):
            continue
        cur = jnt
        while True:
            parents = cmds.listRelatives(cur, parent=True, type="joint", fullPath=True) or []
            if not parents:
                break
            cur = parents[0]
        if cur not in seen_roots:
            seen_roots.add(cur)
            roots.append(cur)

    for root in roots:
        if _is_hips_named_joint(root):
            return root
        desc = cmds.listRelatives(root, allDescendents=True, type="joint", fullPath=True) or []
        for child in desc:
            if _is_hips_named_joint(child):
                return child
    return None


def _make_safe_filename(mesh_name):
    """メッシュフルパスから重複衝突しない安全な JSON ファイル名を生成する。"""
    full_path = str(mesh_name or "")
    short_name = full_path.split("|")[-1]
    safe = re.sub(r'[\\/:*?"<>|]+', "_", short_name).strip("_") or "mesh"
    # 別グループ配下の同名メッシュ同士が上書き衝突しないようフルパス由来の短縮ハッシュを付与する
    if "|" in full_path:
        path_hash = hashlib.md5(full_path.encode("utf-8")).hexdigest()[:8]
        return "{0}__{1}.json".format(safe, path_hash)
    return safe + ".json"


def _make_legacy_safe_filename(mesh_name):
    """旧形式（短縮名のみ）の JSON ファイル名を返す。"""
    short_name = str(mesh_name or "").split("|")[-1]
    safe = re.sub(r'[\\/:*?"<>|]+', "_", short_name).strip("_") or "mesh"
    return safe + ".json"


def _get_visible_mesh_dag(node_path):
    """メッシュトランスフォームまたはシェイプから中間オブジェクト以外の可視メッシュ DAG を返す。"""
    try:
        sel = om2.MSelectionList()
        sel.add(node_path)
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
        if fallback_dag is None:
            fallback_dag = shape_dag
        try:
            if not om2.MFnDagNode(shape_dag).isIntermediateObject:
                return shape_dag
        except Exception:
            return shape_dag
    return fallback_dag


def _get_skin_cluster(mesh_node):
    """メッシュに接続されているスキンクラスタ名を返す。"""
    try:
        history = cmds.listHistory(mesh_node, pruneDagObjects=True) or []
        skins = cmds.ls(history, type="skinCluster") or []
        if skins:
            return skins[0]
        # pruneDagObjects で拾えない構成にもフォールバックする
        history = cmds.listHistory(mesh_node) or []
        skins = cmds.ls(history, type="skinCluster") or []
        return skins[0] if skins else None
    except Exception:
        return None


def _safe_freeze_transform(node):
    """ロック・接続済みチャンネルを避けて安全にフリーズトランスフォームを実行する。"""
    def _can_freeze(prefix):
        for axis in ("X", "Y", "Z"):
            attr = "{0}.{1}{2}".format(node, prefix, axis)
            try:
                if not cmds.getAttr(attr, settable=True):
                    return False
                if cmds.listConnections(attr, source=True, destination=False):
                    return False
            except Exception:
                return False
        return True

    can_t = _can_freeze("translate")
    can_r = _can_freeze("rotate")
    can_s = _can_freeze("scale")
    if can_t or can_r or can_s:
        try:
            cmds.makeIdentity(
                node,
                apply=True,
                translate=can_t,
                rotate=can_r,
                scale=can_s,
                normal=False,
                preserveNormals=True,
            )
        except Exception as exc:
            print("ModelEdit freeze skipped/warning:", node, exc)


def _cleanup_unused_intermediate_shapes(mesh_node):
    """不要になった中間メッシュシェイプを削除する。"""
    shapes = cmds.listRelatives(mesh_node, shapes=True, fullPath=True, type="mesh") or []
    for shape in shapes:
        try:
            if cmds.getAttr(shape + ".intermediateObject"):
                conns = cmds.listConnections(shape, source=True, destination=True) or []
                if not conns:
                    cmds.delete(shape)
        except Exception:
            pass


def _compute_barycentric_weights(pt, a, b, c):
    """点 pt の三角形 (a, b, c) 上における重心座標 (wa, wb, wc) を安全に算出する。"""
    v0x, v0y, v0z = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    v1x, v1y, v1z = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    v2x, v2y, v2z = pt[0] - a[0], pt[1] - a[1], pt[2] - a[2]

    d00 = v0x * v0x + v0y * v0y + v0z * v0z
    d01 = v0x * v1x + v0y * v1y + v0z * v1z
    d11 = v1x * v1x + v1y * v1y + v1z * v1z
    d20 = v2x * v0x + v2y * v0y + v2z * v0z
    d21 = v2x * v1x + v2y * v1y + v2z * v1z

    denom = d00 * d11 - d01 * d01
    if abs(denom) > 1e-12:
        vb = (d11 * d20 - d01 * d21) / denom
        vc = (d00 * d21 - d01 * d20) / denom
        va = 1.0 - vb - vc
        # 数値誤差によるわずかな負値をクランプして正規化する
        va = max(0.0, va)
        vb = max(0.0, vb)
        vc = max(0.0, vc)
        total = va + vb + vc
        if total > 1e-12:
            inv = 1.0 / total
            return va * inv, vb * inv, vc * inv

    # 面積がほぼ 0 の縮退三角形では 3 頂点への逆距離加重へフォールバックする
    dists = []
    for vert in (a, b, c):
        dx = pt[0] - vert[0]
        dy = pt[1] - vert[1]
        dz = pt[2] - vert[2]
        d = math.sqrt(dx * dx + dy * dy + dz * dz)
        if d < 1e-9:
            return (1.0, 0.0, 0.0) if vert is a else ((0.0, 1.0, 0.0) if vert is b else (0.0, 0.0, 1.0))
        dists.append(1.0 / d)
    inv = 1.0 / sum(dists)
    return dists[0] * inv, dists[1] * inv, dists[2] * inv


def _normalize_and_limit_weights(weight_dict, maintain_max, max_infs):
    """ウェイト辞書を最大インフルエンス数制限および合計 1.0 正規化して返す。"""
    items = [(idx, w) for idx, w in weight_dict.items() if w > WEIGHT_EPSILON]
    if not items:
        return {}
    if maintain_max and max_infs > 0 and len(items) > max_infs:
        items.sort(key=lambda pair: pair[1], reverse=True)
        items = items[:max_infs]
    total = sum(w for _, w in items)
    if total <= WEIGHT_EPSILON:
        return {}
    inv = 1.0 / total
    return {idx: w * inv for idx, w in items}


def _format_frame_value(frame_val):
    """フレーム数値を整数なら小数なし、端数があれば小数表記で返す。"""
    fval = float(frame_val)
    if abs(fval - round(fval)) < 1e-6:
        return str(int(round(fval)))
    return "{0:.2f}".format(fval)


def capture_mesh_skin_payload(mesh_long, saved_frame=None, edit_frame=None):
    """対象メッシュの全頂点ウェイト・形状・スキン設定・ボーン情報・フレーム情報を辞書として取得する。"""
    skin_cluster = _get_skin_cluster(mesh_long)
    if not skin_cluster:
        raise RuntimeError("No skinCluster found on: {0}".format(mesh_long))

    shape_dag = _get_visible_mesh_dag(mesh_long)
    if shape_dag is None:
        raise RuntimeError("No visible mesh shape found on: {0}".format(mesh_long))

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = mesh_fn.numVertices
    if num_verts <= 0:
        raise RuntimeError("Mesh has no vertices: {0}".format(mesh_long))

    points = mesh_fn.getPoints(om2.MSpace.kWorld)
    points_list = [[float(p.x), float(p.y), float(p.z)] for p in points]
    poly_counts, poly_connects = mesh_fn.getVertices()

    skin_sel = om2.MGlobal.getSelectionListByName(skin_cluster)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    inf_dags = skin_fn.influenceObjects()
    inf_count = len(inf_dags)
    if inf_count == 0:
        raise RuntimeError("SkinCluster has no influences: {0}".format(skin_cluster))

    influences = [inf_dags[i].fullPathName() for i in range(inf_count)]
    joint_snapshot = rig_cleanup_helper.snapshot_joints_transform(influences)

    comp_fn = om2.MFnSingleIndexedComponent()
    vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
    comp_fn.setCompleteData(num_verts)
    flat_weights, _ = skin_fn.getWeights(shape_dag, vtx_comp)

    # スパース形式で保持してサイズと処理時間を抑える
    sparse_weights = []
    for vid in range(num_verts):
        base = vid * inf_count
        entries = []
        for inf_idx in range(inf_count):
            w = float(flat_weights[base + inf_idx])
            if w > WEIGHT_EPSILON:
                entries.append([inf_idx, w])
        sparse_weights.append(entries)

    skin_params = {
        "skinningMethod": int(cmds.getAttr(skin_cluster + ".skinningMethod")),
        "dropoffRate": float(cmds.getAttr(skin_cluster + ".dropoffRate")),
        "maintainMaxInfluences": bool(cmds.getAttr(skin_cluster + ".maintainMaxInfluences")),
        "maxInfluences": int(cmds.getAttr(skin_cluster + ".maxInfluences")),
        "bindMethod": int(cmds.getAttr(skin_cluster + ".bindMethod")),
        "normalizeWeights": int(cmds.getAttr(skin_cluster + ".normalizeWeights")),
    }

    return {
        "version": 2,
        "mesh_short": mesh_long.split("|")[-1],
        "mesh_long": mesh_long,
        "saved_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "editing",
        "saved_frame": float(saved_frame) if saved_frame is not None else None,
        "edit_frame": float(edit_frame) if edit_frame is not None else None,
        "vertex_count": num_verts,
        "influences": influences,
        "joint_snapshot": joint_snapshot,
        "skin_params": skin_params,
        "points": points_list,
        "poly_counts": [int(c) for c in poly_counts],
        "poly_connects": [int(i) for i in poly_connects],
        "weights": sparse_weights,
    }


def export_mesh_skin_memory(mesh_long, saved_frame=None, edit_frame=None):
    """対象メッシュのウェイト情報をディスクへ書き込まずメモリ (RAM) へ保持して (キー, ペイロード) を返す。"""
    payload = capture_mesh_skin_payload(mesh_long, saved_frame=saved_frame, edit_frame=edit_frame)
    payload["storage"] = "memory"
    mem_key = make_memory_record_key(mesh_long)
    set_memory_payload(mem_key, payload)
    return mem_key, payload


def export_mesh_skin_json(mesh_long, saved_frame=None, edit_frame=None):
    """対象メッシュの全頂点ウェイト・形状・スキン設定・ボーン情報・フレーム情報を JSON ファイルへ保存する。"""
    payload = capture_mesh_skin_payload(mesh_long, saved_frame=saved_frame, edit_frame=edit_frame)
    payload["storage"] = "disk"

    storage_dir = _active_storage_dir()
    save_path = os.path.join(storage_dir, _make_safe_filename(mesh_long))
    with open(save_path, "w") as fp:
        json.dump(payload, fp)

    # 同一フルパスの古いメモリ保持レコードが残っていれば重複復元防止のため整理する
    delete_memory_record(make_memory_record_key(mesh_long))

    # 同一フルパスを指す旧形式 JSON（ハッシュなし）が残っていれば重複復元防止のため整理する
    legacy_path = os.path.join(storage_dir, _make_legacy_safe_filename(mesh_long))
    if os.path.normcase(legacy_path) != os.path.normcase(save_path) and os.path.exists(legacy_path):
        try:
            with open(legacy_path, "r") as lfp:
                legacy_data = json.load(lfp)
            if legacy_data.get("mesh_long") == mesh_long:
                os.remove(legacy_path)
        except Exception:
            pass
    return save_path, payload


def _resolve_existing_influences(saved_influences):
    """JSON 内のボーン名リストを現在シーンの存在するフルパス一覧へ重複なく解決する。"""
    resolved = []
    seen = set()
    missing = []
    for saved_inf in saved_influences:
        cand = None
        if cmds.objExists(saved_inf):
            found = cmds.ls(saved_inf, type="joint", long=True) or cmds.ls(saved_inf, long=True) or [saved_inf]
            cand = found[0]
        else:
            short_name = saved_inf.split("|")[-1]
            found = cmds.ls(short_name, type="joint", long=True) or []
            if found:
                cand = found[0]
        if cand:
            if cand not in seen:
                seen.add(cand)
                resolved.append(cand)
        else:
            missing.append(saved_inf)
    return resolved, missing


def _resolve_target_mesh_for_record(rec):
    """JSON 記録から現在シーンの復元先ポリゴンメッシュ（フルパス）を正確に解決する。"""
    mesh_long = rec.get("mesh_long") or ""
    mesh_short = rec.get("mesh_short") or mesh_long.split("|")[-1]

    # フルパスが一致し、かつ可視ポリゴンシェイプを持つトランスフォームを最優先する
    if mesh_long and cmds.objExists(mesh_long):
        if _get_visible_mesh_dag(mesh_long) is not None:
            return mesh_long

    if not mesh_short:
        return None

    # 短縮名フォールバックではグループやジョイントを除外し、ポリゴンメッシュのみを候補にする
    raw_candidates = cmds.ls(mesh_short, type="transform", long=True) or []
    mesh_candidates = []
    seen = set()
    for cand in raw_candidates:
        if cand in seen:
            continue
        shape_dag = _get_visible_mesh_dag(cand)
        if shape_dag is None:
            continue
        seen.add(cand)
        is_vis = rig_cleanup_helper._is_dag_visible(cand, shape_dag=shape_dag)
        # 元のフルパスとの親階層一致数をスコア化して最も近いメッシュを選ぶ
        orig_parts = [p for p in mesh_long.split("|") if p]
        cand_parts = [p for p in cand.split("|") if p]
        common_suffix = 0
        for op, cp in zip(reversed(orig_parts), reversed(cand_parts)):
            if op == cp:
                common_suffix += 1
            else:
                break
        mesh_candidates.append((1 if is_vis else 0, common_suffix, cand))

    if not mesh_candidates:
        return None

    mesh_candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return mesh_candidates[0][2]


def _has_reparentable_children(mesh_long):
    """メッシュ直下に TemporaryReparent 退避が必要な子トランスフォーム／ジョイントが存在するか返す。"""
    children = cmds.listRelatives(mesh_long, children=True, fullPath=True) or []
    reparent_types = set(getattr(common.TemporaryReparent, "node_list", ("transform", "joint")))
    for child in children:
        try:
            if cmds.nodeType(child) in reparent_types:
                return True
        except Exception:
            pass
    return False


def _detach_and_freeze_for_modeling(mesh_long):
    """バインド解除・ヒストリ削除・安全フリーズを実行して修正可能状態にする。"""
    need_reparent = _has_reparentable_children(mesh_long)
    dummy = common.TemporaryReparent().main(mode="create") if need_reparent else None
    try:
        if need_reparent and dummy is not None:
            common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="cut")

        skin_cluster = _get_skin_cluster(mesh_long)
        if skin_cluster and cmds.objExists(skin_cluster):
            try:
                cmds.skinCluster(skin_cluster, e=True, unbind=True)
            except Exception:
                pass

        try:
            cmds.delete(mesh_long, constructionHistory=True)
        except Exception:
            pass

        _cleanup_unused_intermediate_shapes(mesh_long)
        _safe_freeze_transform(mesh_long)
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


def _compute_restored_weights_by_surface(
    new_points,
    payload,
    old_to_new_inf_map,
    maintain_max,
    max_infs,
    progress_callback=None,
):
    """元メッシュ形状の三角形サーフェスから重心座標補間で全頂点ウェイトを算出する。"""
    orig_points = payload["points"]
    orig_weights = payload["weights"]
    poly_counts = payload["poly_counts"]
    poly_connects = payload["poly_connects"]

    # JSON 内の元ポリゴン形状を一時メッシュとして構築し、MMeshIntersector で高速補間する
    prev_undo = cmds.undoInfo(query=True, stateWithoutFlush=True)
    cmds.undoInfo(stateWithoutFlush=False)
    temp_xform = None
    try:
        temp_xform = cmds.createNode("transform", name="siweModelEditTempRef", skipSelect=True)
        sel = om2.MSelectionList()
        sel.add(temp_xform)
        parent_obj = sel.getDependNode(0)

        om_pts = om2.MPointArray([om2.MPoint(p[0], p[1], p[2]) for p in orig_points])
        temp_mesh_fn = om2.MFnMesh()
        temp_mesh_obj = temp_mesh_fn.create(om_pts, poly_counts, poly_connects, parent=parent_obj)

        intersector = om2.MMeshIntersector()
        intersector.create(temp_mesh_obj)

        restored_per_vtx = []
        changed_vids = []
        total_pts = len(new_points)
        report_step = max(1, min(250, total_pts // 20)) if total_pts > 0 else 1

        for vid, pt in enumerate(new_points):
            om_pt = om2.MPoint(pt.x, pt.y, pt.z)
            pom = intersector.getClosestPoint(om_pt)
            tri_vids = temp_mesh_fn.getPolygonTriangleVertices(pom.face, pom.triangle)
            v0, v1, v2 = int(tri_vids[0]), int(tri_vids[1]), int(tri_vids[2])

            closest = pom.point
            closest_xyz = (float(closest.x), float(closest.y), float(closest.z))
            wa, wb, wc = _compute_barycentric_weights(
                closest_xyz, orig_points[v0], orig_points[v1], orig_points[v2]
            )

            # 元頂点とほぼ一致していない新規・移動頂点を記録する
            dx = pt.x - closest_xyz[0]
            dy = pt.y - closest_xyz[1]
            dz = pt.z - closest_xyz[2]
            dist_sq = dx * dx + dy * dy + dz * dz
            is_exact_orig = (dist_sq < 1e-8) and (max(wa, wb, wc) > 0.9999)
            if not is_exact_orig:
                changed_vids.append(vid)

            merged = {}
            for src_vid, coeff in ((v0, wa), (v1, wb), (v2, wc)):
                if coeff <= WEIGHT_EPSILON or src_vid >= len(orig_weights):
                    continue
                for old_inf_idx, orig_w in orig_weights[src_vid]:
                    new_inf_idx = old_to_new_inf_map.get(old_inf_idx)
                    if new_inf_idx is not None:
                        merged[new_inf_idx] = merged.get(new_inf_idx, 0.0) + orig_w * coeff

            restored_per_vtx.append(_normalize_and_limit_weights(merged, maintain_max, max_infs))

            if progress_callback is not None and (
                ((vid + 1) % report_step == 0) or ((vid + 1) == total_pts)
            ):
                try:
                    progress_callback(float(vid + 1) / float(max(1, total_pts)))
                except Exception:
                    pass

        return restored_per_vtx, changed_vids
    finally:
        if temp_xform and cmds.objExists(temp_xform):
            try:
                cmds.delete(temp_xform)
            except Exception:
                pass
        cmds.undoInfo(stateWithoutFlush=prev_undo)


def _should_use_index_mode_for_auto(new_points, payload):
    """Auto 復元時にインデックス方式を維持して安全か判定し、(採用可否, 理由) を返す。

    ミラーや分離・再結合により頂点数が元と同じまま頂点番号順だけ入れ替わった場合、
    そのままインデックス復元すると左右や別部位のウェイトが誤割り当てされるため、
    座標対応ズレを検知してサーフェス重心補間へ自動フォールバックする。
    """
    orig_points = payload.get("points") or []
    n = len(new_points)
    if n == 0 or len(orig_points) != n:
        return False, "vertex_count_changed"

    # 元メッシュのバウンディングボックスと対角長を算出する
    min_x = max_x = float(orig_points[0][0])
    min_y = max_y = float(orig_points[0][1])
    min_z = max_z = float(orig_points[0][2])
    for op in orig_points:
        ox, oy, oz = float(op[0]), float(op[1]), float(op[2])
        if ox < min_x:
            min_x = ox
        elif ox > max_x:
            max_x = ox
        if oy < min_y:
            min_y = oy
        elif oy > max_y:
            max_y = oy
        if oz < min_z:
            min_z = oz
        elif oz > max_z:
            max_z = oz

    x_span = max_x - min_x
    y_span = max_y - min_y
    z_span = max_z - min_z
    diag = math.sqrt(x_span * x_span + y_span * y_span + z_span * z_span)

    # 左右ミラー等で X 符号が反転している頂点が一定以上あれば即サーフェス補間へ切り替える
    x_tol = max(0.5, x_span * 0.02)
    x_flipped = 0
    move_thresh = max(1.0, diag * 0.08)
    large_moved = []

    for vid in range(n):
        op = orig_points[vid]
        np = new_points[vid]
        ox, oy, oz = float(op[0]), float(op[1]), float(op[2])
        nx, ny, nz = float(np.x), float(np.y), float(np.z)
        if abs(ox) > x_tol and abs(nx) > x_tol and (ox * nx < 0.0):
            x_flipped += 1
        dx = nx - ox
        dy = ny - oy
        dz = nz - oz
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        if dist > move_thresh:
            large_moved.append((vid, dist, nx, ny, nz))

    if x_flipped >= max(3, int(n * 0.02)):
        return False, "mirror_or_x_flip"

    # 同側内での頂点番号シャッフル（分離再結合や片側ミラー等）を検知する
    if len(large_moved) >= max(6, int(n * 0.15)):
        sample_count = min(64, len(large_moved))
        step = max(1, len(large_moved) // sample_count)
        samples = large_moved[::step][:sample_count]

        # 大きく移動した頂点が元メッシュ上の別頂点とほぼ重なっていれば番号入れ替えと判定する
        reordered_hits = 0
        for _vid, dist_idx, nx, ny, nz in samples:
            min_d_sq = None
            for op in orig_points:
                ddx = nx - float(op[0])
                ddy = ny - float(op[1])
                ddz = nz - float(op[2])
                d_sq = ddx * ddx + ddy * ddy + ddz * ddz
                if min_d_sq is None or d_sq < min_d_sq:
                    min_d_sq = d_sq
                    if min_d_sq < 1e-6:
                        break
            if min_d_sq is not None and math.sqrt(min_d_sq) < dist_idx * 0.35:
                reordered_hits += 1

        if reordered_hits >= max(3, int(len(samples) * 0.5)):
            return False, "vertex_order_changed"

    return True, "index_matched"


def finish_modeling_and_restore(
    mesh_long,
    payload,
    restore_mode="auto",
    smooth_iters=0,
    clean_orphaned_bind_pose=True,
    progress_callback=None,
):
    """修正後メッシュをフリーズ・ヒストリ削除・再バインドし、JSON からウェイトを復元する。"""
    def _notify(sub_ratio, stage_key):
        if progress_callback is not None:
            try:
                progress_callback(float(sub_ratio), stage_key)
            except Exception:
                pass

    if not cmds.objExists(mesh_long):
        raise RuntimeError("Target mesh does not exist: {0}".format(mesh_long))

    # 既存スキンクラスタが残っていれば先に解除してから綺麗にフリーズ・ヒストリ削除する
    _notify(0.05, "detach_freeze")
    _detach_and_freeze_for_modeling(mesh_long)

    shape_dag = _get_visible_mesh_dag(mesh_long)
    if shape_dag is None:
        raise RuntimeError("No visible mesh shape found: {0}".format(mesh_long))

    mesh_fn = om2.MFnMesh(shape_dag)
    new_vtx_count = mesh_fn.numVertices
    if new_vtx_count <= 0:
        raise RuntimeError("Mesh has zero vertices: {0}".format(mesh_long))

    saved_infs = payload.get("influences") or []
    resolved_infs, missing_infs = _resolve_existing_influences(saved_infs)
    if not resolved_infs:
        raise RuntimeError("None of the recorded influences exist in the scene.")

    # モデル / ボーン修正中に新規配置された補助ボーンがあれば同一スケルトンとしてウェイト 0 で同時バインドする
    try:
        from ..helper_bone import elbow_rig as _helper_elbow_rig
        extra_helpers = _helper_elbow_rig.find_helper_joints_for_skeleton(resolved_infs)
        existing_long_set = set((cmds.ls(x, long=True) or [x])[0] for x in resolved_infs if cmds.objExists(x))
        for hj in extra_helpers:
            if hj not in existing_long_set:
                resolved_infs.append(hj)
                existing_long_set.add(hj)
    except Exception:
        pass

    # ボーン位置変更後に古い孤立 bindPose が残っていると不整合になるため整理する
    cleaned_poses = 0
    if clean_orphaned_bind_pose:
        cleaned_poses = len(rig_cleanup_helper.cleanup_orphaned_bind_poses(resolved_infs))

    moved_joints = rig_cleanup_helper.count_moved_joints(payload.get("joint_snapshot"))

    skin_params = payload.get("skin_params") or {}
    maintain_max = bool(skin_params.get("maintainMaxInfluences", False))
    max_infs = max(1, int(skin_params.get("maxInfluences", 4)))
    dropoff_rate = max(0.1, min(10.0, float(skin_params.get("dropoffRate", 4.0))))
    skinning_method = int(skin_params.get("skinningMethod", 0))
    if skinning_method not in (0, 1, 2):
        skinning_method = 0
    bind_method = int(skin_params.get("bindMethod", 0))
    if bind_method not in (0, 1, 2, 3):
        bind_method = 0
    normalize_weights = int(skin_params.get("normalizeWeights", 1))
    if normalize_weights not in (0, 1, 2):
        normalize_weights = 1

    # 子ノードが存在する場合のみ一時退避して安全に再バインドする
    _notify(0.20, "rebind")
    need_reparent = _has_reparentable_children(mesh_long)
    dummy = common.TemporaryReparent().main(mode="create") if need_reparent else None
    try:
        if need_reparent and dummy is not None:
            common.TemporaryReparent().main(mesh_long, dummyParent=dummy, mode="cut")
        try:
            skin_clusters = cmds.skinCluster(
                resolved_infs,
                mesh_long,
                toSelectedBones=True,
                bindMethod=bind_method,
                obeyMaxInfluences=maintain_max,
                maximumInfluences=max_infs,
                dropoffRate=dropoff_rate,
                skinMethod=skinning_method,
                normalizeWeights=normalize_weights,
            )
        except Exception as bind_exc:
            # 詳細フラグとの競合時は最小安全オプションで再試行し、後から主要設定を反映する
            print("ModelEdit skinCluster retry with safe flags:", mesh_long, bind_exc)
            skin_clusters = cmds.skinCluster(
                resolved_infs,
                mesh_long,
                toSelectedBones=True,
                bindMethod=0,
                normalizeWeights=1,
            )
            if skin_clusters:
                sc_retry = skin_clusters[0]
                for attr_name, attr_val in (
                    ("skinningMethod", skinning_method),
                    ("maintainMaxInfluences", maintain_max),
                    ("maxInfluences", max_infs),
                    ("dropoffRate", dropoff_rate),
                    ("normalizeWeights", normalize_weights),
                ):
                    try:
                        cmds.setAttr(sc_retry + "." + attr_name, attr_val)
                    except Exception:
                        pass
        if not skin_clusters or not cmds.objExists(skin_clusters[0]):
            raise RuntimeError("Failed to create skinCluster on: {0}".format(mesh_long))
        skin_cluster = skin_clusters[0]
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

    # 再バインド後の実インフルエンス順序と JSON 側のインフルエンス番号を対応付ける
    skin_sel = om2.MGlobal.getSelectionListByName(skin_cluster)
    skin_fn = oma2.MFnSkinCluster(skin_sel.getDependNode(0))
    new_inf_dags = skin_fn.influenceObjects()
    new_inf_count = len(new_inf_dags)
    new_inf_by_long = {}
    new_inf_by_short = {}
    for idx in range(new_inf_count):
        full_p = new_inf_dags[idx].fullPathName()
        new_inf_by_long[full_p] = idx
        new_inf_by_short[full_p.split("|")[-1]] = idx

    old_to_new_inf_map = {}
    for old_idx, saved_inf in enumerate(saved_infs):
        if saved_inf in new_inf_by_long:
            old_to_new_inf_map[old_idx] = new_inf_by_long[saved_inf]
        else:
            short_n = saved_inf.split("|")[-1]
            if short_n in new_inf_by_short:
                old_to_new_inf_map[old_idx] = new_inf_by_short[short_n]

    orig_vtx_count = int(payload.get("vertex_count", 0))
    preloaded_new_points = None
    auto_fallback_reason = None
    if restore_mode == "index" and new_vtx_count == orig_vtx_count:
        use_index_mode = True
    elif restore_mode == "auto" and new_vtx_count == orig_vtx_count:
        shape_dag = _get_visible_mesh_dag(mesh_long)
        new_mesh_fn = om2.MFnMesh(shape_dag)
        preloaded_new_points = new_mesh_fn.getPoints(om2.MSpace.kWorld)
        use_index_mode, check_reason = _should_use_index_mode_for_auto(preloaded_new_points, payload)
        if not use_index_mode:
            auto_fallback_reason = check_reason
    else:
        use_index_mode = False

    changed_vids = []
    if use_index_mode:
        used_method = "index"
        _notify(0.45, "restore_index")
        orig_weights = payload["weights"]
        restored_per_vtx = []
        for vid in range(new_vtx_count):
            merged = {}
            for old_inf_idx, w in orig_weights[vid]:
                new_idx = old_to_new_inf_map.get(old_inf_idx)
                if new_idx is not None:
                    merged[new_idx] = merged.get(new_idx, 0.0) + w
            restored_per_vtx.append(_normalize_and_limit_weights(merged, maintain_max, max_infs))
    else:
        used_method = "surface"
        _notify(0.42, "restore_surface")
        if preloaded_new_points is not None:
            new_points = preloaded_new_points
        else:
            shape_dag = _get_visible_mesh_dag(mesh_long)
            new_mesh_fn = om2.MFnMesh(shape_dag)
            new_points = new_mesh_fn.getPoints(om2.MSpace.kWorld)
        surf_cb = (lambda r: _notify(0.42 + 0.42 * r, "restore_surface")) if progress_callback is not None else None
        restored_per_vtx, changed_vids = _compute_restored_weights_by_surface(
            new_points,
            payload,
            old_to_new_inf_map,
            maintain_max,
            max_infs,
            progress_callback=surf_cb,
        )

    # OpenMaya API 2.0 で全頂点のウェイトを一括設定する
    _notify(0.86, "apply_weights")
    shape_dag = _get_visible_mesh_dag(mesh_long)
    inf_indices = om2.MIntArray(list(range(new_inf_count)))
    comp_fn = om2.MFnSingleIndexedComponent()
    vtx_comp = comp_fn.create(om2.MFn.kMeshVertComponent)
    comp_fn.setCompleteData(new_vtx_count)

    flat_weights = om2.MDoubleArray(new_vtx_count * new_inf_count, 0.0)
    for vid, w_dict in enumerate(restored_per_vtx):
        base = vid * new_inf_count
        if not w_dict:
            flat_weights[base] = 1.0
        else:
            for inf_idx, w_val in w_dict.items():
                flat_weights[base + inf_idx] = w_val

    rig_cleanup_helper._set_weights_without_norm_warning(
        skin_fn, shape_dag, vtx_comp, inf_indices, flat_weights
    )

    # 新規・移動頂点への任意スムース適用（トポロジ変更時のみ）
    if smooth_iters > 0 and changed_vids:
        _notify(0.94, "smooth")
        try:
            prev_sel = cmds.ls(sl=True, l=True) or []
            vtx_names = ["{0}.vtx[{1}]".format(mesh_long, vid) for vid in changed_vids]
            cmds.select(vtx_names, replace=True)
            cmds.skinCluster(skin_cluster, e=True, smoothWeights=0.0, smoothWeightsMaxIterations=int(smooth_iters))
            cmds.skinCluster(skin_cluster, e=True, forceNormalizeWeights=True)
            if maintain_max:
                cmds.setAttr(skin_cluster + ".maintainMaxInfluences", True)
            if prev_sel:
                cmds.select(prev_sel, replace=True)
            else:
                cmds.select(mesh_long, replace=True)
        except Exception as exc:
            print("ModelEdit smooth warning:", exc)

    # Viewport 2.0 の描画・ピッキングキャッシュを同期する
    try:
        omr.MRenderer.setGeometryDrawDirty(shape_dag.node())
        cmds.dgdirty(shape_dag.fullPathName())
    except Exception:
        pass

    # 再バインド後にスキンクラスタが対象メッシュへ確実に接続されているか実確認する
    verified_sc = _get_skin_cluster(mesh_long)
    if not verified_sc or not cmds.objExists(verified_sc):
        raise RuntimeError("SkinCluster verification failed after rebind: {0}".format(mesh_long))

    _notify(1.0, "done")
    return {
        "skin_cluster": verified_sc,
        "orig_vtx_count": orig_vtx_count,
        "new_vtx_count": new_vtx_count,
        "method": used_method,
        "auto_fallback_reason": auto_fallback_reason,
        "changed_count": len(changed_vids),
        "missing_infs": missing_infs,
        "moved_joints": moved_joints,
        "cleaned_poses": cleaned_poses,
    }


def make_combined_object_name(base_mesh_name):
    """基準メッシュ名から末尾に _Combine を付けた結合後オブジェクト名を返す。"""
    short_name = str(base_mesh_name or "").split("|")[-1].split(":")[-1].strip()
    if not short_name:
        short_name = "mesh"
    if short_name.endswith(COMBINE_SUFFIX):
        return short_name
    return short_name + COMBINE_SUFFIX


def make_combined_json_filename(combined_mesh_long, storage_dir=None):
    """結合後メッシュ名に一致する JSON ファイル名を返す（別フルパス衝突時のみハッシュ付与）。"""
    short_name = str(combined_mesh_long or "").split("|")[-1]
    safe = re.sub(r'[\\/:*?"<>|]+', "_", short_name).strip("_") or ("mesh" + COMBINE_SUFFIX)
    preferred = safe + ".json"
    target_dir = storage_dir if storage_dir is not None else _active_storage_dir()
    preferred_path = os.path.join(target_dir, preferred)
    if os.path.exists(preferred_path):
        try:
            with open(preferred_path, "r") as fp:
                existing = json.load(fp)
            existing_long = existing.get("mesh_long") or ""
            if existing_long and existing_long != combined_mesh_long:
                return _make_safe_filename(combined_mesh_long)
        except Exception:
            pass
    return preferred


def _get_mesh_shading_engines(mesh_node):
    """メッシュの可視シェイプへ接続されている shadingEngine 名を重複なく返す。"""
    shapes = cmds.listRelatives(mesh_node, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
    sgs = []
    seen = set()
    for shape in shapes:
        conns = cmds.listConnections(shape, type="shadingEngine") or []
        for sg in conns:
            if sg and sg not in seen:
                seen.add(sg)
                sgs.append(sg)
    return sgs


def _get_mesh_object_sets(mesh_node):
    """メッシュが所属する通常の objectSet 名一覧を返す。"""
    found = []
    seen = set()
    try:
        all_sets = cmds.listSets(object=mesh_node) or []
    except Exception:
        all_sets = []
    for s_name in all_sets:
        if not s_name or s_name in seen or not cmds.objExists(s_name):
            continue
        try:
            if cmds.nodeType(s_name) != "objectSet":
                continue
        except Exception:
            continue
        seen.add(s_name)
        found.append(s_name)
    return found


def _get_outliner_sibling_index(node_long, exclude_nodes=None):
    """親配下（またはワールド直下）におけるアウトライナー並び順インデックスを返す。"""
    parents = cmds.listRelatives(node_long, parent=True, fullPath=True) or []
    if parents:
        siblings = cmds.listRelatives(parents[0], children=True, fullPath=True) or []
    else:
        siblings = cmds.ls(assemblies=True, long=True) or []
    excluded = set(exclude_nodes or [])
    pos = 0
    for sib in siblings:
        if sib == node_long:
            return pos
        if sib not in excluded:
            pos += 1
    return -1


def _resolve_non_combined_parent(node_long, combined_set):
    """結合対象メッシュ群に含まれない最も近い親トランスフォーム（フルパス）を返す。"""
    cur = node_long
    while True:
        parents = cmds.listRelatives(cur, parent=True, fullPath=True) or []
        if not parents:
            return None
        parent_long = parents[0]
        if parent_long not in combined_set:
            return parent_long
        cur = parent_long


def combine_meshes_preserving_info(
    mesh_longs,
    base_mesh_long=None,
    merge_threshold=0.001,
    target_name=None,
):
    """複数メッシュを結合し、頂点マージ・トランスフォームリセット・ピボット原点移動・_Combine リネームを行う。"""
    unique_meshes = []
    seen = set()
    for item in (mesh_longs or []):
        if not item or not cmds.objExists(item):
            continue
        found = cmds.ls(item, long=True) or []
        if not found:
            continue
        full_p = found[0]
        if full_p in seen:
            continue
        if _get_visible_mesh_dag(full_p) is None:
            continue
        seen.add(full_p)
        unique_meshes.append(full_p)

    if len(unique_meshes) < 2:
        raise RuntimeError("At least 2 valid polygon meshes are required to combine.")

    base_mesh = base_mesh_long if (base_mesh_long in seen) else unique_meshes[-1]
    desired_name = target_name.strip() if (isinstance(target_name, str) and target_name.strip()) else make_combined_object_name(base_mesh)

    # 基準オブジェクトの親階層・アウトライナー順・所属 objectSet・マテリアル構成を事前に控える
    parent_long = _resolve_non_combined_parent(base_mesh, seen)
    sibling_idx = _get_outliner_sibling_index(base_mesh, exclude_nodes=seen)
    member_sets = _get_mesh_object_sets(base_mesh)

    all_sgs = []
    seen_sgs = set()
    for m_path in unique_meshes:
        for sg in _get_mesh_shading_engines(m_path):
            if sg not in seen_sgs:
                seen_sgs.add(sg)
                all_sgs.append(sg)
    single_sg = all_sgs[0] if len(all_sgs) == 1 else None

    # 反転法線（opposite フラグ）を持つシェイプを結合前に正規化する
    for m_path in unique_meshes:
        shapes = cmds.listRelatives(m_path, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
        for shape in shapes:
            try:
                if cmds.getAttr(shape + ".opposite"):
                    cmds.polyNormal(m_path, normalMode=0, userNormalMode=0, constructionHistory=False)
                    cmds.setAttr(shape + ".opposite", False)
            except Exception:
                pass
        try:
            cmds.delete(m_path, constructionHistory=True)
        except Exception:
            pass

    # polyUnite で結合メッシュを生成する
    unite_res = cmds.polyUnite(unique_meshes, constructionHistory=True, mergeUVSets=True)
    if not unite_res:
        raise RuntimeError("polyUnite returned no result.")
    comb_candidates = cmds.ls(unite_res[0], long=True) or []
    if not comb_candidates:
        raise RuntimeError("Combined mesh node not found after polyUnite.")
    comb_node = comb_candidates[0]

    # 全対象が単一マテリアルの場合はオブジェクト単位でクリーンに再割り当てする
    if single_sg and cmds.objExists(single_sg):
        comb_shapes = cmds.listRelatives(comb_node, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
        if comb_shapes:
            try:
                cmds.sets(comb_shapes[0], edit=True, forceElement=single_sg)
            except Exception as exc:
                print("ModelEdit combine material assign warning:", exc)

    # 結合ヒストリを削除して不要な元ノード残骸を取り除く
    try:
        cmds.delete(comb_node, constructionHistory=True)
    except Exception:
        pass

    # 境界などの重複頂点をマージする
    threshold = max(0.0, float(merge_threshold))
    vtx_before_merge = int(cmds.polyEvaluate(comb_node, vertex=True) or 0)
    try:
        cmds.polyMergeVertex(
            comb_node,
            distance=threshold,
            alwaysMergeTwoVertices=False,
            constructionHistory=False,
        )
    except Exception as exc:
        print("ModelEdit combine polyMergeVertex warning:", exc)
    try:
        cmds.delete(comb_node, constructionHistory=True)
    except Exception:
        pass
    vtx_after_merge = int(cmds.polyEvaluate(comb_node, vertex=True) or 0)

    # 基準オブジェクトの親グループとアウトライナー並び順を復元する
    if parent_long and cmds.objExists(parent_long):
        try:
            parented = cmds.parent(comb_node, parent_long)
            if parented:
                comb_node = (cmds.ls(parented[0], long=True) or [comb_node])[0]
        except Exception as exc:
            print("ModelEdit combine reparent warning:", exc)

    if sibling_idx >= 0:
        try:
            cur_idx = _get_outliner_sibling_index(comb_node)
            if cur_idx >= 0 and cur_idx != sibling_idx:
                cmds.reorder(comb_node, relative=(sibling_idx - cur_idx))
        except Exception:
            pass

    # ピボットを原点 (0, 0, 0) へ移動し、トランスフォーム（移動・回転・スケール）をリセットする
    try:
        cmds.move(
            0.0,
            0.0,
            0.0,
            comb_node + ".scalePivot",
            comb_node + ".rotatePivot",
            rotatePivotRelative=True,
        )
    except Exception as exc:
        print("ModelEdit combine pre-pivot move warning:", exc)

    _safe_freeze_transform(comb_node)

    # 親階層にトランスフォームがある場合も含め、リセット後に原点 (0, 0, 0) ピボットを保証する
    try:
        cmds.move(
            0.0,
            0.0,
            0.0,
            comb_node + ".scalePivot",
            comb_node + ".rotatePivot",
            rotatePivotRelative=True,
        )
    except Exception as exc:
        print("ModelEdit combine pivot move warning:", exc)

    _cleanup_unused_intermediate_shapes(comb_node)

    # 末尾に _Combine を付けた名前へリネームする
    renamed = cmds.rename(comb_node, desired_name)
    comb_long = (cmds.ls(renamed, long=True) or [renamed])[0]
    comb_short = comb_long.split("|")[-1]

    # 基準オブジェクトが所属していた objectSet へ再登録する
    for s_name in member_sets:
        if cmds.objExists(s_name):
            try:
                cmds.sets(comb_long, edit=True, forceElement=s_name)
            except Exception:
                pass

    return {
        "combined_long": comb_long,
        "combined_short": comb_short,
        "vtx_before_merge": vtx_before_merge,
        "vtx_after_merge": vtx_after_merge,
        "merged_vtx_count": max(0, vtx_before_merge - vtx_after_merge),
        "parent_long": parent_long,
        "single_sg": single_sg,
    }


def build_combined_skin_payload(combined_mesh_long, source_payloads, base_payload=None):
    """複数メッシュの修正中 JSON を統合し、結合後メッシュの実頂点に合わせた結合 JSON ペイロードを生成する。"""
    if not source_payloads or len(source_payloads) < 2:
        raise RuntimeError("At least 2 source payloads are required to build a combined payload.")

    shape_dag = _get_visible_mesh_dag(combined_mesh_long)
    if shape_dag is None:
        raise RuntimeError("No visible mesh shape found on combined mesh: {0}".format(combined_mesh_long))

    mesh_fn = om2.MFnMesh(shape_dag)
    num_verts = mesh_fn.numVertices
    if num_verts <= 0:
        raise RuntimeError("Combined mesh has no vertices: {0}".format(combined_mesh_long))

    new_points = mesh_fn.getPoints(om2.MSpace.kWorld)
    new_points_list = [[float(p.x), float(p.y), float(p.z)] for p in new_points]
    new_poly_counts, new_poly_connects = mesh_fn.getVertices()

    # インフルエンス一覧・ジョイントスナップショット・スキン設定を統合する
    merged_influences = []
    inf_to_idx = {}
    merged_joint_snapshot = {}

    ref_points = []
    ref_poly_counts = []
    ref_poly_connects = []
    ref_weights = []
    vtx_offset = 0

    for src in source_payloads:
        src_infs = src.get("influences") or []
        local_map = {}
        for old_idx, inf_name in enumerate(src_infs):
            if inf_name not in inf_to_idx:
                inf_to_idx[inf_name] = len(merged_influences)
                merged_influences.append(inf_name)
            local_map[old_idx] = inf_to_idx[inf_name]

        src_snap = src.get("joint_snapshot") or {}
        if isinstance(src_snap, dict):
            for j_key, j_val in src_snap.items():
                if j_key not in merged_joint_snapshot:
                    merged_joint_snapshot[j_key] = j_val

        src_points = src.get("points") or []
        src_counts = src.get("poly_counts") or []
        src_connects = src.get("poly_connects") or []
        src_weights = src.get("weights") or []

        ref_points.extend(src_points)
        ref_poly_counts.extend(int(c) for c in src_counts)
        ref_poly_connects.extend(int(i) + vtx_offset for i in src_connects)

        for vid in range(len(src_points)):
            entries = src_weights[vid] if vid < len(src_weights) else []
            remapped = []
            for old_inf_idx, w_val in entries:
                mapped_idx = local_map.get(old_inf_idx)
                if mapped_idx is not None and float(w_val) > WEIGHT_EPSILON:
                    remapped.append([mapped_idx, float(w_val)])
            ref_weights.append(remapped)

        vtx_offset += len(src_points)

    if not merged_influences:
        raise RuntimeError("No influences found across source JSON payloads.")
    if not ref_points or not ref_poly_counts:
        raise RuntimeError("Source JSON payloads have no polygon geometry to sample weights from.")

    primary = base_payload if (base_payload in source_payloads) else source_payloads[-1]
    base_params = dict(primary.get("skin_params") or {})
    max_infs_all = max(
        max(1, int((src.get("skin_params") or {}).get("maxInfluences", 4)))
        for src in source_payloads
    )
    skin_params = {
        "skinningMethod": int(base_params.get("skinningMethod", 0)),
        "dropoffRate": float(base_params.get("dropoffRate", 4.0)),
        "maintainMaxInfluences": bool(base_params.get("maintainMaxInfluences", False)),
        "maxInfluences": max_infs_all,
        "bindMethod": int(base_params.get("bindMethod", 0)),
        "normalizeWeights": int(base_params.get("normalizeWeights", 1)),
    }

    saved_frame = primary.get("saved_frame")
    edit_frame = primary.get("edit_frame")
    for src in source_payloads:
        if saved_frame is None and src.get("saved_frame") is not None:
            saved_frame = src.get("saved_frame")
        if edit_frame is None and src.get("edit_frame") is not None:
            edit_frame = src.get("edit_frame")

    # 統合した仮想サーフェスから結合・頂点マージ後の実頂点へウェイトをマッピングする
    ref_payload = {
        "points": ref_points,
        "poly_counts": ref_poly_counts,
        "poly_connects": ref_poly_connects,
        "weights": ref_weights,
    }
    identity_inf_map = {idx: idx for idx in range(len(merged_influences))}
    sampled_per_vtx, _ = _compute_restored_weights_by_surface(
        new_points,
        ref_payload,
        identity_inf_map,
        skin_params["maintainMaxInfluences"],
        skin_params["maxInfluences"],
    )

    sparse_weights = []
    for w_dict in sampled_per_vtx:
        if not w_dict:
            sparse_weights.append([[0, 1.0]])
        else:
            entries = sorted(
                ([int(inf_idx), float(w_val)] for inf_idx, w_val in w_dict.items() if w_val > WEIGHT_EPSILON),
                key=lambda pair: pair[0],
            )
            sparse_weights.append(entries if entries else [[0, 1.0]])

    return {
        "version": 2,
        "mesh_short": combined_mesh_long.split("|")[-1],
        "mesh_long": combined_mesh_long,
        "saved_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "editing",
        "saved_frame": float(saved_frame) if saved_frame is not None else None,
        "edit_frame": float(edit_frame) if edit_frame is not None else None,
        "vertex_count": num_verts,
        "influences": merged_influences,
        "joint_snapshot": merged_joint_snapshot,
        "skin_params": skin_params,
        "points": new_points_list,
        "poly_counts": [int(c) for c in new_poly_counts],
        "poly_connects": [int(i) for i in new_poly_connects],
        "weights": sparse_weights,
        "combined_from": [src.get("mesh_short", "") for src in source_payloads],
    }


def archive_json_files_to_old(json_paths, storage_dir=None):
    """不要になった結合元 JSON ファイルを _old フォルダへ移動する（衝突時は日時を付与）。"""
    target_dir = storage_dir if storage_dir is not None else _active_storage_dir()
    old_dir = os.path.join(target_dir, OLD_JSON_DIR_NAME)
    if not os.path.exists(old_dir):
        os.makedirs(old_dir)

    moved = []
    seen = set()
    for src_path in (json_paths or []):
        if not src_path:
            continue
        norm_src = os.path.normcase(os.path.abspath(src_path))
        if norm_src in seen:
            continue
        seen.add(norm_src)
        if not os.path.exists(src_path):
            continue

        base_name = os.path.basename(src_path)
        dst_path = os.path.join(old_dir, base_name)
        if os.path.exists(dst_path):
            stem, ext = os.path.splitext(base_name)
            stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            cand = os.path.join(old_dir, "{0}_{1}{2}".format(stem, stamp, ext))
            seq = 1
            while os.path.exists(cand):
                cand = os.path.join(old_dir, "{0}_{1}_{2}{3}".format(stem, stamp, seq, ext))
                seq += 1
            dst_path = cand

        shutil.move(src_path, dst_path)
        moved.append((src_path, dst_path))
    return moved


def backup_json_files_to_timestamp_dir(json_paths=None, storage_dir=None, timestamp_str=None):
    """ウェイト JSON ファイルを _backups/<現在日時> フォルダへコピー保存する。"""
    target_dir = storage_dir if storage_dir is not None else _active_storage_dir()
    if json_paths is None:
        src_list = list_disk_json_backup_paths(target_dir)
    else:
        src_list = [p for p in json_paths if p and os.path.isfile(p)]

    # 重複パスを除外して存在ファイルのみ対象にする
    unique_srcs = []
    seen = set()
    for p in src_list:
        norm_p = os.path.normcase(os.path.abspath(p))
        if norm_p in seen:
            continue
        seen.add(norm_p)
        unique_srcs.append(p)

    if not unique_srcs:
        return {"backup_dir": None, "copied": []}

    backups_root = os.path.join(target_dir, BACKUP_DIR_NAME)
    if not os.path.exists(backups_root):
        os.makedirs(backups_root)

    stamp = (timestamp_str or dt.datetime.now().strftime("%Y%m%d_%H%M%S")).strip()
    dest_dir = os.path.join(backups_root, stamp)
    seq = 1
    while os.path.exists(dest_dir):
        dest_dir = os.path.join(backups_root, "{0}_{1}".format(stamp, seq))
        seq += 1
    os.makedirs(dest_dir)

    copied = []
    for src_path in unique_srcs:
        dst_path = os.path.join(dest_dir, os.path.basename(src_path))
        shutil.copy2(src_path, dst_path)
        copied.append((src_path, dst_path))

    return {"backup_dir": dest_dir, "copied": copied}


def reset_restored_records_to_editing(storage_dir=None):
    """復元済み (restored) 状態のレコードを修正中 (editing) へ戻す（シーン開き直し時の再作業向け）。"""
    updated = 0
    for json_path in list_disk_json_backup_paths(storage_dir=storage_dir):
        try:
            with open(json_path, "r") as fp:
                data = json.load(fp)
            if not isinstance(data, dict):
                continue
            if data.get("status") != "editing":
                data["status"] = "editing"
                with open(json_path, "w") as fp:
                    json.dump(data, fp)
                updated += 1
        except Exception:
            continue

    mem_store = _get_memory_store()
    for mem_key, data in list(mem_store.items()):
        if not isinstance(data, dict):
            continue
        if data.get("status") != "editing":
            data["status"] = "editing"
            updated += 1
    return updated


def _get_scene_callback_id_store():
    """登録済みの MSceneMessage コールバック ID 一覧をリロード耐性のある sys 属性で保持する。"""
    ids = getattr(sys, "_siwe_model_edit_scene_cb_ids", None)
    if not isinstance(ids, list):
        ids = []
        setattr(sys, "_siwe_model_edit_scene_cb_ids", ids)
    return ids


def unregister_model_edit_scene_callbacks():
    """登録済みのモデル修正用シーン監視コールバックを安全にすべて解除する。"""
    ids = _get_scene_callback_id_store()
    for cb_id in list(ids):
        try:
            om2.MMessage.removeCallback(cb_id)
        except Exception:
            pass
    ids[:] = []


def register_model_edit_scene_callbacks(on_scene_opened=None):
    """シーン開き直し（kAfterOpen）時に復元済みレコードを修正中へ戻すコールバックを登録する。"""
    unregister_model_edit_scene_callbacks()

    def _on_after_scene_open(*_args):
        updated = 0
        try:
            updated = reset_restored_records_to_editing()
        except Exception as exc:
            print("ModelEdit kAfterOpen reset warning:", exc)
        if callable(on_scene_opened):
            try:
                on_scene_opened(updated)
            except Exception:
                pass

    try:
        cb_id = om2.MSceneMessage.addCallback(om2.MSceneMessage.kAfterOpen, _on_after_scene_open)
        _get_scene_callback_id_store().append(cb_id)
        return cb_id
    except Exception:
        return None


def combine_editing_meshes_and_json(
    source_records,
    base_record=None,
    merge_threshold=0.001,
    target_name=None,
):
    """修正中レコード群の対象メッシュを結合し、結合後データ（JSON またはメモリ）を保存して元データを整理する。"""
    if not source_records or len(source_records) < 2:
        raise RuntimeError("At least 2 editing records are required to combine.")

    resolved_items = []
    seen_paths = set()
    seen_meshes = set()
    for rec in source_records:
        rec_path = rec.get("path") or ""
        if not rec_path or not record_exists(rec_path):
            raise RuntimeError("Record does not exist: {0}".format(rec_path))
        norm_p = normalize_record_key(rec_path)
        if norm_p in seen_paths:
            continue
        seen_paths.add(norm_p)

        payload = load_record_payload(rec_path)

        if payload.get("status", "editing") != "editing":
            raise RuntimeError(
                "Only records in 'editing' status (after Step 1) can be combined: {0}".format(
                    rec.get("mesh_short", os.path.basename(rec_path))
                )
            )

        target_mesh = _resolve_target_mesh_for_record(payload)
        if not target_mesh or not cmds.objExists(target_mesh):
            raise RuntimeError(
                "Mesh not found in scene: {0}".format(payload.get("mesh_short", rec.get("mesh_short", "")))
            )
        if _get_skin_cluster(target_mesh):
            raise RuntimeError(
                "Mesh is still skinned (run Step 1 first): {0}".format(target_mesh.split("|")[-1])
            )
        if target_mesh in seen_meshes:
            continue
        seen_meshes.add(target_mesh)
        resolved_items.append((rec, payload, target_mesh))

    if len(resolved_items) < 2:
        raise RuntimeError("At least 2 distinct editing meshes in the scene are required.")

    base_path_norm = (
        normalize_record_key(base_record["path"])
        if (base_record and base_record.get("path"))
        else None
    )
    base_mesh_long = None
    base_payload = None
    for rec, payload, target_mesh in resolved_items:
        if base_path_norm and normalize_record_key(rec["path"]) == base_path_norm:
            base_mesh_long = target_mesh
            base_payload = payload
            break
    if base_mesh_long is None:
        base_mesh_long = resolved_items[-1][2]
        base_payload = resolved_items[-1][1]

    mesh_longs = [item[2] for item in resolved_items]
    source_payloads = [item[1] for item in resolved_items]
    source_paths = [item[0]["path"] for item in resolved_items]

    # メッシュ結合・頂点マージ・トランスフォームリセット・ピボット原点移動・リネームを実行する
    combine_info = combine_meshes_preserving_info(
        mesh_longs=mesh_longs,
        base_mesh_long=base_mesh_long,
        merge_threshold=merge_threshold,
        target_name=target_name,
    )
    combined_long = combine_info["combined_long"]
    combined_short = combine_info["combined_short"]

    # 結合後の最終メッシュ形状に合わせて統合ウェイトペイロードを構築する
    combined_payload = build_combined_skin_payload(
        combined_mesh_long=combined_long,
        source_payloads=source_payloads,
        base_payload=base_payload,
    )

    all_memory_sources = all(is_memory_record_path(p) for p in source_paths)
    archived_files = []
    if all_memory_sources:
        combined_payload["storage"] = "memory"
        json_path = make_memory_record_key(combined_long)
        set_memory_payload(json_path, combined_payload)
        json_filename = "{0} [RAM]".format(combined_short)
        for src_p in source_paths:
            if src_p != json_path:
                delete_memory_record(src_p)
    else:
        combined_payload["storage"] = "disk"
        storage_dir = _active_storage_dir()
        json_filename = make_combined_json_filename(combined_long, storage_dir=storage_dir)
        json_path = os.path.join(storage_dir, json_filename)
        with open(json_path, "w") as fp:
            json.dump(combined_payload, fp)

        norm_new_json = normalize_record_key(json_path)
        disk_paths_to_archive = []
        for src_p in source_paths:
            if is_memory_record_path(src_p):
                delete_memory_record(src_p)
            elif normalize_record_key(src_p) != norm_new_json:
                disk_paths_to_archive.append(src_p)
        archived_files = archive_json_files_to_old(disk_paths_to_archive, storage_dir=storage_dir)

    return {
        "combined_long": combined_long,
        "combined_short": combined_short,
        "json_path": json_path,
        "json_filename": json_filename if all_memory_sources else os.path.basename(json_path),
        "is_memory": all_memory_sources,
        "archived_files": archived_files,
        "vtx_before_merge": combine_info["vtx_before_merge"],
        "vtx_after_merge": combine_info["vtx_after_merge"],
        "merged_vtx_count": combine_info["merged_vtx_count"],
        "influence_count": len(combined_payload["influences"]),
        "source_count": len(resolved_items),
        "parent_long": combine_info["parent_long"],
        "single_sg": combine_info["single_sg"],
    }

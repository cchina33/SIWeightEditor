# -*- coding: utf-8 -*-
"""モデル＆ボーン修正用の JSON/メモリ保持・設定・バックアップ・コールバック管理。"""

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
from ...helpers.dag import (
    get_visible_mesh_dag as _get_visible_mesh_dag,
    get_skin_cluster_for_mesh as _get_skin_cluster,
)
from ...helpers.file_io import (
    make_safe_json_filename as _make_safe_filename,
    make_legacy_safe_json_filename as _make_legacy_safe_filename,
    move_files_with_timestamp_collision as _move_files_with_timestamp_collision,
)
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
        "save_vtx_pos_on_start": True,
        "dockable": False,
        "tab_visibility": {},
        "tab_order": [],
        "work_phase": "all",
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
        work_phase = str(data.get("work_phase", "all")).lower()
        if work_phase not in ("all", "model_rig", "weight"):
            work_phase = "all"
        return {
            "symmetry_enabled": bool(data.get("symmetry_enabled", False)),
            "symmetry_space": space,
            "symmetry_axis": axis,
            "memory_only": bool(data.get("memory_only", False)),
            "skip_weight_save": bool(data.get("skip_weight_save", False)),
            "save_vtx_pos_on_start": bool(data.get("save_vtx_pos_on_start", True)),
            "dockable": bool(data.get("dockable", False)),
            "tab_visibility": tab_vis,
            "tab_order": tab_order,
            "work_phase": work_phase,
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
        if "save_vtx_pos_on_start" in prefs:
            data["save_vtx_pos_on_start"] = bool(prefs["save_vtx_pos_on_start"])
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
        if "work_phase" in prefs:
            wp = str(prefs["work_phase"]).lower()
            if wp in ("all", "model_rig", "weight"):
                data["work_phase"] = wp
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

def archive_json_files_to_old(json_paths, storage_dir=None):
    """不要になった結合元 JSON ファイルを _old フォルダへ移動する（衝突時は日時を付与）。"""
    target_dir = storage_dir if storage_dir is not None else _active_storage_dir()
    old_dir = os.path.join(target_dir, OLD_JSON_DIR_NAME)
    return _move_files_with_timestamp_collision(json_paths, old_dir)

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
    """シーン開き直し時に実シーンの skinCluster 有無へ合わせてレコード状態を同期する。

    対象メッシュが未バインド状態（またはシーン外）であれば editing（修正中）へ戻し、
    既にバインド済みであれば restored（復元済）を維持する。
    """
    from .restore_core import _resolve_target_mesh_for_record

    def _desired_status_for_record(rec_data, rec_key):
        if get_reused_json_editing_info(rec_key) is not None:
            return "editing"
        resolved = _resolve_target_mesh_for_record(rec_data)
        if resolved and cmds.objExists(resolved) and _get_skin_cluster(resolved) is not None:
            return "restored"
        return "editing"

    updated = 0
    for json_path in list_disk_json_backup_paths(storage_dir=storage_dir):
        try:
            with open(json_path, "r") as fp:
                data = json.load(fp)
            if not isinstance(data, dict):
                continue
            target_status = _desired_status_for_record(data, json_path)
            if data.get("status") != target_status:
                data["status"] = target_status
                with open(json_path, "w") as fp:
                    json.dump(data, fp)
                updated += 1
        except Exception:
            continue

    mem_store = _get_memory_store()
    for mem_key, data in list(mem_store.items()):
        if not isinstance(data, dict):
            continue
        target_status = _desired_status_for_record(data, mem_key)
        if data.get("status") != target_status:
            data["status"] = target_status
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

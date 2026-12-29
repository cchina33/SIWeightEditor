# -*- coding: utf-8 -*-
"""ポーズモデル修正用の JSON / RAM 保存、シーン内非表示バックアップ、ノード ID 紐付け、コールバック管理。"""

import hashlib
import json
import os
import re
import sys
import uuid

from maya import cmds
import maya.api.OpenMaya as om2

from ..model_edit import core as model_edit_core


POSE_DATA_DIR_NAME = "siweighteditor_improve_pose_edit"
POSE_PREFS_FILENAME = "_pose_edit_prefs.json"
POSE_MEMORY_PREFIX = "pose_memory://"
RECORD_ID_ATTR = "siwePoseRecordId"
BACKUP_FOR_ID_ATTR = "siwePoseBackupForId"
BACKUP_GROUP_NAME = "_siwe_pose_edit_backup_grp"


def _get_pose_storage_dir():
    """ポーズモデル修正用 JSON の保存ディレクトリを返す。"""
    base_dir = os.getenv("MAYA_APP_DIR") or os.path.expanduser("~")
    path = os.path.join(base_dir, "Scripting_Files", POSE_DATA_DIR_NAME)
    if not os.path.exists(path):
        os.makedirs(path)
    return path


def active_pose_storage_dir():
    """ファサード側の _get_pose_storage_dir 差し替えにも対応しつつ保存先ディレクトリを返す。"""
    facade = sys.modules.get("siweighteditor_improve.tools.model_edit_window")
    if facade is not None:
        override = getattr(facade, "_get_pose_storage_dir", None)
        if callable(override) and override is not _get_pose_storage_dir:
            return override()
    return _get_pose_storage_dir()


def _get_pose_memory_store():
    """リロードやウィンドウ再生成でも消えないポーズ修正用メモリ保持辞書を返す。"""
    store = getattr(sys, "_siwe_pose_model_edit_memory_records", None)
    if not isinstance(store, dict):
        store = {}
        setattr(sys, "_siwe_pose_model_edit_memory_records", store)
    return store


def _get_callback_id_store():
    """MSceneMessage 等のコールバック ID をプロセス内で一元管理するリストを返す。"""
    ids = getattr(sys, "_siwe_pose_edit_callback_ids", None)
    if not isinstance(ids, list):
        ids = []
        setattr(sys, "_siwe_pose_edit_callback_ids", ids)
    return ids


def is_pose_memory_path(path):
    """指定パスがポーズ修正用メモリ保持レコードかどうかを返す。"""
    return isinstance(path, str) and path.startswith(POSE_MEMORY_PREFIX)


def normalize_pose_record_key(path):
    """レコード識別子（メモリキーまたはファイルパス）を比較用に正規化して返す。"""
    if not path:
        return ""
    if is_pose_memory_path(path):
        return str(path)
    return os.path.normcase(os.path.abspath(path))


def make_pose_record_id():
    """レコード一意識別子（UUID4 短縮文字列）を生成する。"""
    return uuid.uuid4().hex


def make_pose_memory_key(record_id):
    """レコード ID からメモリ保持キーを生成する。"""
    return POSE_MEMORY_PREFIX + str(record_id)


def make_pose_json_filename(mesh_long, record_id=None):
    """メッシュ名とパスハッシュから衝突しないポーズ修正 JSON ファイル名を返す。"""
    full_path = str(mesh_long or "")
    short_name = full_path.split("|")[-1]
    safe = re.sub(r'[\\/:*?"<>|]+', "_", short_name).strip("_") or "mesh"
    seed = full_path if "|" in full_path else (record_id or short_name)
    path_hash = hashlib.md5(seed.encode("utf-8")).hexdigest()[:8]
    return "{0}__pose_{1}.json".format(safe, path_hash)


def get_pose_memory_records():
    """現在メモリ上に保持しているポーズ修正レコード辞書のコピーを返す。"""
    return dict(_get_pose_memory_store())


def set_pose_memory_payload(mem_key, payload):
    """指定キーへメモリ保持ペイロードを格納する。"""
    _get_pose_memory_store()[mem_key] = payload
    return mem_key


def delete_pose_memory_record(mem_key):
    """指定キーのメモリ保持レコードを削除する。"""
    store = _get_pose_memory_store()
    if mem_key in store:
        del store[mem_key]
        return True
    return False


def cleanup_stale_memory_records_for_mesh(mesh_long, keep_record_id=None):
    """同一メッシュの古いポーズ修正 RAM レコード（別 record_id）を整理する。"""
    if not mesh_long:
        return 0
    store = _get_pose_memory_store()
    removed = 0
    keep_id_str = str(keep_record_id or "")
    for mem_key, data in list(store.items()):
        if not isinstance(data, dict):
            continue
        if data.get("mesh_long") != mesh_long:
            continue
        rid = str(data.get("record_id", ""))
        if keep_id_str and rid == keep_id_str:
            continue
        del store[mem_key]
        removed += 1
    return removed


def _write_json_atomic(file_path, payload):
    """UTF-8 で一時ファイルへ書き出してから os.replace で安全に置換保存する。"""
    storage_dir = os.path.dirname(os.path.abspath(file_path))
    if storage_dir and not os.path.exists(storage_dir):
        os.makedirs(storage_dir)
    tmp_path = "{0}.{1}.tmp".format(file_path, uuid.uuid4().hex[:8])
    try:
        with open(tmp_path, "w", encoding="utf-8") as fp:
            json.dump(payload, fp, ensure_ascii=False)
        os.replace(tmp_path, file_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
    return file_path


def _read_json_utf8(file_path):
    """UTF-8（従来 ASCII 互換）で JSON ファイルを読み込む。"""
    with open(file_path, "r", encoding="utf-8") as fp:
        return json.load(fp)


def sync_same_mesh_records_restored(mesh_long, current_record_id=None, storage_dir=None):
    """復元済みになったメッシュを指す古い editing 状態の残骸レコードを restored へ整合更新する。"""
    if not mesh_long:
        return 0
    updated = 0
    cur_id_str = str(current_record_id or "")
    short_name = str(mesh_long).split("|")[-1]

    store = _get_pose_memory_store()
    for _mk, data in list(store.items()):
        if not isinstance(data, dict):
            continue
        rid = str(data.get("record_id", ""))
        if cur_id_str and rid == cur_id_str:
            continue
        if data.get("status") == "editing" and (
            data.get("mesh_long") == mesh_long or data.get("mesh_short") == short_name
        ):
            data["status"] = "restored"
            updated += 1

    for full_p in list_pose_disk_json_paths(storage_dir=storage_dir):
        try:
            data = _read_json_utf8(full_p)
            if not isinstance(data, dict):
                continue
            rid = str(data.get("record_id", ""))
            if cur_id_str and rid == cur_id_str:
                continue
            if data.get("status") == "editing" and (
                data.get("mesh_long") == mesh_long or data.get("mesh_short") == short_name
            ):
                data["status"] = "restored"
                _write_json_atomic(full_p, data)
                updated += 1
        except Exception:
            continue
    return updated


def clear_pose_memory_records():
    """メモリ上に保持している全ポーズ修正レコードをクリアする。"""
    _get_pose_memory_store().clear()


def pose_record_exists(rec_path):
    """メモリレコードまたはディスク JSON が存在するか返す。"""
    if not rec_path:
        return False
    if is_pose_memory_path(rec_path):
        return rec_path in _get_pose_memory_store()
    return os.path.isfile(rec_path)


def load_pose_payload(rec_path):
    """メモリレコードまたはディスク JSON からペイロード辞書を読み込む。"""
    if is_pose_memory_path(rec_path):
        data = _get_pose_memory_store().get(rec_path)
        if data is None:
            raise RuntimeError("Pose memory record not found: {0}".format(rec_path))
        return data
    return _read_json_utf8(rec_path)


def find_pose_disk_json_by_record_id(record_id, storage_dir=None):
    """指定 record_id を持つポーズ修正ディスク JSON パス一覧を返す。"""
    if not record_id:
        return []
    matches = []
    for full_p in list_pose_disk_json_paths(storage_dir=storage_dir):
        try:
            data = _read_json_utf8(full_p)
            if isinstance(data, dict) and str(data.get("record_id", "")) == str(record_id):
                matches.append(full_p)
        except Exception:
            continue
    return matches


def save_pose_payload(rec_path, payload):
    """メモリレコードまたはディスク JSON へペイロード辞書を安全に保存する。

    シーン保存時の自動退避で同一 record_id がディスクと RAM の両方に存在する場合も、
    状態（restored 等）が食い違わないよう双方を同期更新する。
    """
    rec_id = payload.get("record_id") if isinstance(payload, dict) else None
    if is_pose_memory_path(rec_path):
        set_pose_memory_payload(rec_path, payload)
        if rec_id:
            for disk_p in find_pose_disk_json_by_record_id(rec_id):
                try:
                    disk_copy = dict(payload)
                    disk_copy["storage"] = "disk"
                    _write_json_atomic(disk_p, disk_copy)
                except Exception:
                    pass
        return rec_path
    _write_json_atomic(rec_path, payload)
    if rec_id:
        mem_key = make_pose_memory_key(rec_id)
        store = _get_pose_memory_store()
        if mem_key in store:
            mem_copy = dict(payload)
            mem_copy["storage"] = "memory"
            store[mem_key] = mem_copy
    return rec_path


def list_pose_disk_json_paths(storage_dir=None):
    """保存フォルダ直下に存在する有効なポーズ修正 JSON ファイル一覧を返す。"""
    target_dir = storage_dir if storage_dir is not None else active_pose_storage_dir()
    if not target_dir or not os.path.isdir(target_dir):
        return []
    result = []
    for fname in sorted(os.listdir(target_dir)):
        if not fname.lower().endswith(".json") or fname == POSE_PREFS_FILENAME:
            continue
        full_p = os.path.join(target_dir, fname)
        if not os.path.isfile(full_p):
            continue
        try:
            data = _read_json_utf8(full_p)
            if isinstance(data, dict) and ("pose_points" in data) and ("base_points" in data) and ("weights" in data):
                result.append(full_p)
        except Exception:
            continue
    return result


def has_any_pose_disk_json(storage_dir=None):
    """有効なポーズ修正 JSON が 1 件以上ディスクへ保存されているか返す（1 件見つけた時点で即終了）。"""
    target_dir = storage_dir if storage_dir is not None else active_pose_storage_dir()
    if not target_dir or not os.path.isdir(target_dir):
        return False
    for fname in sorted(os.listdir(target_dir)):
        if not fname.lower().endswith(".json") or fname == POSE_PREFS_FILENAME:
            continue
        full_p = os.path.join(target_dir, fname)
        if not os.path.isfile(full_p):
            continue
        try:
            data = _read_json_utf8(full_p)
            if isinstance(data, dict) and ("pose_points" in data) and ("base_points" in data) and ("weights" in data):
                return True
        except Exception:
            continue
    return False


def find_pose_disk_json_for_mesh(mesh_long, storage_dir=None):
    """指定メッシュに対応する最新のポーズ修正ディスク JSON パスを返す（未保存なら None）。"""
    target_dir = storage_dir if storage_dir is not None else active_pose_storage_dir()
    if not target_dir or not os.path.isdir(target_dir):
        return None
    short_name = str(mesh_long or "").split("|")[-1]
    best_exact = None
    best_exact_time = ""
    best_short = None
    best_short_time = ""
    for full_p in list_pose_disk_json_paths(storage_dir=target_dir):
        try:
            data = _read_json_utf8(full_p)
            saved_at = str(data.get("saved_at", ""))
            if data.get("mesh_long") == mesh_long:
                if best_exact is None or saved_at >= best_exact_time:
                    best_exact = full_p
                    best_exact_time = saved_at
            elif data.get("mesh_short") == short_name:
                if best_short is None or saved_at >= best_short_time:
                    best_short = full_p
                    best_short_time = saved_at
        except Exception:
            continue
    return best_exact or best_short


def load_pose_edit_prefs():
    """ポーズモデル修正タブの UI 設定を JSON から読み込む。"""
    defaults = {
        "base_frame": 0,
        "memory_only": False,
        "return_to_base_frame": True,
        "auto_start_model_edit": False,
        "symmetry_enabled": False,
        "symmetry_space": "world",
        "symmetry_axis": "x",
    }
    prefs_path = os.path.join(active_pose_storage_dir(), POSE_PREFS_FILENAME)
    if not os.path.isfile(prefs_path):
        return defaults
    try:
        data = _read_json_utf8(prefs_path)
        if not isinstance(data, dict):
            return defaults
        space = str(data.get("symmetry_space", "world")).lower()
        if space not in ("object", "world"):
            space = "world"
        axis = str(data.get("symmetry_axis", "x")).lower()
        if axis not in ("x", "y", "z"):
            axis = "x"
        return {
            "base_frame": int(data.get("base_frame", 0)),
            "memory_only": bool(data.get("memory_only", False)),
            "return_to_base_frame": bool(data.get("return_to_base_frame", True)),
            "auto_start_model_edit": bool(data.get("auto_start_model_edit", False)),
            "symmetry_enabled": bool(data.get("symmetry_enabled", False)),
            "symmetry_space": space,
            "symmetry_axis": axis,
        }
    except Exception:
        return defaults


def save_pose_edit_prefs(prefs):
    """ポーズモデル修正タブの UI 設定を JSON へ保存する。"""
    data = load_pose_edit_prefs()
    if isinstance(prefs, dict):
        if "base_frame" in prefs:
            data["base_frame"] = int(prefs["base_frame"])
        if "memory_only" in prefs:
            data["memory_only"] = bool(prefs["memory_only"])
        if "return_to_base_frame" in prefs:
            data["return_to_base_frame"] = bool(prefs["return_to_base_frame"])
        if "auto_start_model_edit" in prefs:
            data["auto_start_model_edit"] = bool(prefs["auto_start_model_edit"])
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
    try:
        _write_json_atomic(os.path.join(active_pose_storage_dir(), POSE_PREFS_FILENAME), data)
    except Exception:
        pass
    return data


def persist_editing_memory_records_to_disk():
    """シーン保存直前（kBeforeSave）に RAM 上の修正中レコードをディスク JSON へ自動退避する。"""
    store = _get_pose_memory_store()
    saved_paths = []
    storage_dir = active_pose_storage_dir()
    for mem_key, payload in list(store.items()):
        if not isinstance(payload, dict):
            continue
        if payload.get("status", "editing") != "editing":
            continue
        try:
            rec_id = payload.get("record_id") or make_pose_record_id()
            mesh_long = payload.get("mesh_long") or ""
            fname = make_pose_json_filename(mesh_long, record_id=rec_id)
            out_path = os.path.join(storage_dir, fname)
            copy_payload = dict(payload)
            copy_payload["storage"] = "disk"
            save_pose_payload(out_path, copy_payload)
            saved_paths.append(out_path)
        except Exception as exc:
            print("PoseEdit kBeforeSave backup warning:", exc)
    return saved_paths


def _on_before_scene_save(*_args):
    """MSceneMessage.kBeforeSave コールバック本体。"""
    try:
        persist_editing_memory_records_to_disk()
    except Exception:
        pass


def unregister_scene_callbacks():
    """登録済みの MSceneMessage コールバックをすべて安全に解除する（二重登録防止）。"""
    ids = _get_callback_id_store()
    for cb_id in list(ids):
        try:
            om2.MMessage.removeCallback(cb_id)
        except Exception:
            pass
    ids[:] = []


def register_scene_callbacks(on_scene_changed=None):
    """シーン保存前自動退避およびシーン切替時の再読込コールバックを重複なく登録する。"""
    unregister_scene_callbacks()
    registered = []
    try:
        cb_save = om2.MSceneMessage.addCallback(om2.MSceneMessage.kBeforeSave, _on_before_scene_save)
        registered.append(cb_save)
    except Exception:
        pass

    if callable(on_scene_changed):
        def _on_after_scene_change(*_args):
            try:
                on_scene_changed()
            except Exception:
                pass

        for ev in (om2.MSceneMessage.kAfterOpen, om2.MSceneMessage.kAfterNew):
            try:
                cb_ev = om2.MSceneMessage.addCallback(ev, _on_after_scene_change)
                registered.append(cb_ev)
            except Exception:
                pass

    _get_callback_id_store().extend(registered)
    return registered[0] if registered else None


def tag_mesh_with_record_id(mesh_long, record_id):
    """対象メッシュへリネーム・親子移動追跡用の一時識別属性 siwePoseRecordId を設定する。"""
    if not mesh_long or not cmds.objExists(mesh_long):
        return
    if not cmds.attributeQuery(RECORD_ID_ATTR, node=mesh_long, exists=True):
        cmds.addAttr(mesh_long, longName=RECORD_ID_ATTR, dataType="string", hidden=True)
    cmds.setAttr("{0}.{1}".format(mesh_long, RECORD_ID_ATTR), str(record_id), type="string")


def remove_record_id_from_mesh(mesh_long):
    """対象メッシュから一時識別属性 siwePoseRecordId を確実に削除する。"""
    if not mesh_long or not cmds.objExists(mesh_long):
        return
    if cmds.attributeQuery(RECORD_ID_ATTR, node=mesh_long, exists=True):
        try:
            cmds.setAttr("{0}.{1}".format(mesh_long, RECORD_ID_ATTR), lock=False)
        except Exception:
            pass
        try:
            cmds.deleteAttr("{0}.{1}".format(mesh_long, RECORD_ID_ATTR))
        except Exception:
            pass


def _ensure_backup_group():
    """非表示バックアップ保護グループ |_siwe_pose_edit_backup_grp を取得または作成して返す。"""
    grp_long = "|" + BACKUP_GROUP_NAME
    if cmds.objExists(grp_long):
        try:
            cmds.setAttr(grp_long + ".visibility", False)
        except Exception:
            pass
        return grp_long
    created = cmds.group(empty=True, name=BACKUP_GROUP_NAME)
    full_p = (cmds.ls(created, long=True) or [created])[0]
    try:
        cmds.setAttr(full_p + ".visibility", False)
    except Exception:
        pass
    return full_p


def _cleanup_empty_backup_group():
    """配下にバックアップが無くなった非表示保護グループを自動削除する。"""
    grp_long = "|" + BACKUP_GROUP_NAME
    if not cmds.objExists(grp_long):
        return
    children = cmds.listRelatives(grp_long, children=True, fullPath=True) or []
    if not children:
        try:
            cmds.delete(grp_long)
        except Exception:
            pass


def find_backup_mesh_for_record(record_id):
    """指定レコード ID に紐づくシーン内非表示バックアップメッシュ（フルパス）を返す。"""
    if not record_id:
        return None
    grp_long = "|" + BACKUP_GROUP_NAME
    if not cmds.objExists(grp_long):
        return None
    children = cmds.listRelatives(grp_long, children=True, type="transform", fullPath=True) or []
    for child in children:
        if cmds.attributeQuery(BACKUP_FOR_ID_ATTR, node=child, exists=True):
            try:
                val = cmds.getAttr("{0}.{1}".format(child, BACKUP_FOR_ID_ATTR))
                if str(val) == str(record_id):
                    return child
            except Exception:
                continue
    return None


def create_backup_mesh_for_record(mesh_long, record_id):
    """0F（Aポーズ）状態のクリーンな複製メッシュ（UV・マテリアル・ロック法線・カラー保持）を非表示退避する。"""
    remove_backup_mesh_for_record(record_id)
    grp_long = _ensure_backup_group()
    short_name = mesh_long.split("|")[-1]
    dup_name = "{0}_poseBak_{1}".format(short_name, str(record_id)[:8])
    dup = cmds.duplicate(mesh_long, name=dup_name, returnRootsOnly=True)[0]
    dup_long = (cmds.ls(dup, long=True) or [dup])[0]

    # 複製側に残った子ノード・ヒストリ・中間シェイプ・本体 ID 属性を掃除する
    sub_children = cmds.listRelatives(dup_long, children=True, type=("transform", "joint"), fullPath=True) or []
    if sub_children:
        try:
            cmds.delete(sub_children)
        except Exception:
            pass
    try:
        cmds.delete(dup_long, constructionHistory=True)
    except Exception:
        pass
    model_edit_core._cleanup_unused_intermediate_shapes(dup_long)
    remove_record_id_from_mesh(dup_long)

    parented = cmds.parent(dup_long, grp_long)
    bak_long = (cmds.ls(parented[0], long=True) or [dup_long])[0]
    try:
        cmds.setAttr(bak_long + ".visibility", False)
    except Exception:
        pass
    if not cmds.attributeQuery(BACKUP_FOR_ID_ATTR, node=bak_long, exists=True):
        cmds.addAttr(bak_long, longName=BACKUP_FOR_ID_ATTR, dataType="string", hidden=True)
    cmds.setAttr("{0}.{1}".format(bak_long, BACKUP_FOR_ID_ATTR), str(record_id), type="string")
    return bak_long


def remove_backup_mesh_for_record(record_id):
    """指定レコード ID の非表示バックアップメッシュを削除し、グループが空ならグループも削除する。"""
    bak = find_backup_mesh_for_record(record_id)
    if bak and cmds.objExists(bak):
        try:
            cmds.delete(bak)
        except Exception:
            pass
    _cleanup_empty_backup_group()


def find_meshes_with_record_id(record_id):
    """シーン内で指定 siwePoseRecordId を持つ可視ポリゴンメッシュ一覧を返す（バックアップノード除外）。"""
    if not record_id:
        return []
    matches = []
    seen = set()
    for node in (cmds.ls(type="transform", long=True) or []):
        if node in seen:
            continue
        if ("|" + BACKUP_GROUP_NAME + "|") in node:
            continue
        if not cmds.attributeQuery(RECORD_ID_ATTR, node=node, exists=True):
            continue
        try:
            val = cmds.getAttr("{0}.{1}".format(node, RECORD_ID_ATTR))
        except Exception:
            continue
        if str(val) != str(record_id):
            continue
        if model_edit_core._get_visible_mesh_dag(node) is None:
            continue
        seen.add(node)
        matches.append(node)
    return matches


def resolve_target_mesh_for_pose_record(rec):
    """レコードから対象メッシュを解決し、(mesh_long_or_None, status_code, candidates) を返す。"""
    rec_id = rec.get("record_id") or ""
    mesh_long = rec.get("mesh_long") or ""

    if rec_id:
        id_matches = find_meshes_with_record_id(rec_id)
        if len(id_matches) == 1:
            return id_matches[0], "ok_by_id", id_matches
        if len(id_matches) > 1:
            # 複製により ID が重複した場合は元のフルパスと一致するノードを優先し、曖昧ならエラーにする
            if mesh_long in id_matches:
                return mesh_long, "ok_by_id_exact_path", id_matches
            return None, "duplicate_id", id_matches

    fallback = model_edit_core._resolve_target_mesh_for_record(rec)
    if fallback and cmds.objExists(fallback):
        # フォールバック先のメッシュが別の稼働中ポーズ修正レコード ID に紐づいている場合は誤紐付けを防ぐ
        if rec_id and cmds.attributeQuery(RECORD_ID_ATTR, node=fallback, exists=True):
            try:
                owner_id = str(cmds.getAttr("{0}.{1}".format(fallback, RECORD_ID_ATTR)) or "")
                if owner_id and owner_id != str(rec_id):
                    return None, "owned_by_other_record", []
            except Exception:
                pass
        return fallback, "ok_by_path", [fallback]
    return None, "missing", []


def sync_pose_record_with_scene(rec):
    """記録ステータスと実シーンの skinCluster 有無を照合し、不整合を自己同期した状態辞書を返す。"""
    recorded_status = rec.get("status", "editing")
    target_mesh, resolve_code, candidates = resolve_target_mesh_for_pose_record(rec)

    if resolve_code == "duplicate_id":
        return {
            "target_mesh": None,
            "resolve_code": resolve_code,
            "candidates": candidates,
            "has_skin": False,
            "effective_status": "duplicate_id",
        }
    if resolve_code == "owned_by_other_record":
        return {
            "target_mesh": None,
            "resolve_code": resolve_code,
            "candidates": [],
            "has_skin": False,
            "effective_status": recorded_status,
        }
    if not target_mesh or not cmds.objExists(target_mesh):
        return {
            "target_mesh": None,
            "resolve_code": "missing",
            "candidates": [],
            "has_skin": False,
            "effective_status": "missing",
        }

    has_skin = bool(model_edit_core._get_skin_cluster(target_mesh))
    if recorded_status == "editing" and has_skin:
        # 開始処理が Undo されてスキン付きに戻った状態を検知
        eff = "undo_start_detected"
    elif (
        recorded_status == "restored"
        and (not has_skin)
        and resolve_code in ("ok_by_id", "ok_by_id_exact_path")
    ):
        # まだ siwePoseRecordId が残っている場合のみ復元後のバインド外れとみなす（後続のモデル修正アンバインドと区別）
        eff = "editing"
    else:
        eff = recorded_status

    return {
        "target_mesh": target_mesh,
        "resolve_code": resolve_code,
        "candidates": candidates,
        "has_skin": has_skin,
        "effective_status": eff,
    }


def list_all_pose_records(storage_dir=None):
    """ディスク JSON とメモリ保持レコードを統合し、実シーン照合済みのサマリー一覧を返す。"""
    records = []
    mem_records = get_pose_memory_records()
    mem_record_ids = set()
    for _mk, m_data in mem_records.items():
        if isinstance(m_data, dict) and ("pose_points" in m_data):
            rid = m_data.get("record_id", "")
            if rid:
                mem_record_ids.add(str(rid))

    for full_p in list_pose_disk_json_paths(storage_dir=storage_dir):
        try:
            data = _read_json_utf8(full_p)
            rec_id = data.get("record_id", "")
            # シーン保存（kBeforeSave）で退避された同一 record_id が RAM 上で稼働中なら重複表示を防ぐ
            if rec_id and str(rec_id) in mem_record_ids:
                continue
            rec = {
                "path": full_p,
                "is_memory": False,
                "record_id": rec_id,
                "mesh_short": data.get("mesh_short", os.path.basename(full_p)),
                "mesh_long": data.get("mesh_long", ""),
                "status": data.get("status", "editing"),
                "pose_frame": data.get("pose_frame"),
                "base_frame": data.get("base_frame", 0.0),
                "vertex_count": int(data.get("vertex_count", 0)),
                "bone_count": len(data.get("influences") or []),
                "saved_at": data.get("saved_at", ""),
            }
            rec["sync"] = sync_pose_record_with_scene(rec)
            records.append(rec)
        except Exception:
            continue

    for mem_key, data in mem_records.items():
        if not isinstance(data, dict) or ("pose_points" not in data):
            continue
        rec = {
            "path": mem_key,
            "is_memory": True,
            "record_id": data.get("record_id", ""),
            "mesh_short": data.get("mesh_short", mem_key),
            "mesh_long": data.get("mesh_long", ""),
            "status": data.get("status", "editing"),
            "pose_frame": data.get("pose_frame"),
            "base_frame": data.get("base_frame", 0.0),
            "vertex_count": int(data.get("vertex_count", 0)),
            "bone_count": len(data.get("influences") or []),
            "saved_at": data.get("saved_at", ""),
        }
        rec["sync"] = sync_pose_record_with_scene(rec)
        records.append(rec)

    records.sort(key=lambda r: r["saved_at"], reverse=True)
    records.sort(key=lambda r: 0 if r["sync"]["effective_status"] == "editing" else 1)
    return records

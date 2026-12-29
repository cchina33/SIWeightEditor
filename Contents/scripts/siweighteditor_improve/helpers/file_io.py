# -*- coding: utf-8 -*-
"""安全なファイル名生成・JSON 読み書き・ファイル退避用ヘルパー（Layer 0）。"""

import datetime as dt
import hashlib
import json
import os
import re
import shutil


def make_safe_json_filename(node_path):
    """フルパスから重複衝突しない安全な JSON ファイル名を生成する。"""
    full_path = str(node_path or "")
    short_name = full_path.split("|")[-1]
    safe = re.sub(r'[\\/:*?"<>|]+', "_", short_name).strip("_") or "mesh"
    if "|" in full_path:
        path_hash = hashlib.md5(full_path.encode("utf-8")).hexdigest()[:8]
        return "{0}__{1}.json".format(safe, path_hash)
    return safe + ".json"


def make_legacy_safe_json_filename(node_path):
    """旧形式（短縮名のみ）の安全な JSON ファイル名を返す。"""
    short_name = str(node_path or "").split("|")[-1]
    safe = re.sub(r'[\\/:*?"<>|]+', "_", short_name).strip("_") or "mesh"
    return safe + ".json"


def ensure_dir(dir_path):
    """ディレクトリが存在しなければ作成して返す。"""
    if dir_path and not os.path.exists(dir_path):
        os.makedirs(dir_path)
    return dir_path


def read_json_file(file_path, default=None):
    """UTF-8 JSON ファイルを安全に読み込む。失敗時は default を返す。"""
    if not file_path or not os.path.exists(file_path):
        return default
    try:
        with open(file_path, "r", encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:
        return default


def write_json_file(file_path, payload, indent=2):
    """UTF-8 JSON ファイルへ整形して書き込む。"""
    parent = os.path.dirname(os.path.abspath(file_path))
    ensure_dir(parent)
    with open(file_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, indent=indent)
    return file_path


def move_files_with_timestamp_collision(file_paths, dest_dir):
    """ファイル群を指定ディレクトリへ安全に移動する（同名衝突時は日時サフィックス付与）。"""
    ensure_dir(dest_dir)
    moved = []
    seen = set()
    for src_path in (file_paths or []):
        if not src_path:
            continue
        norm_src = os.path.normcase(os.path.abspath(src_path))
        if norm_src in seen:
            continue
        seen.add(norm_src)
        if not os.path.exists(src_path):
            continue

        base_name = os.path.basename(src_path)
        dst_path = os.path.join(dest_dir, base_name)
        if os.path.exists(dst_path):
            stem, ext = os.path.splitext(base_name)
            stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            cand = os.path.join(dest_dir, "{0}_{1}{2}".format(stem, stamp, ext))
            seq = 1
            while os.path.exists(cand):
                cand = os.path.join(dest_dir, "{0}_{1}_{2}{3}".format(stem, stamp, seq, ext))
                seq += 1
            dst_path = cand

        shutil.move(src_path, dst_path)
        moved.append((src_path, dst_path))
    return moved

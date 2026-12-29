# -*- coding: utf-8 -*-
"""ボーン名・ノード短縮名・左右判定・反対側ボーン名解決・自然順ソート用ヘルパー（Layer 0）。"""

import re


def short_node_name(node_path):
    """フルパスから末尾の短縮ノード名を取り出す。"""
    return str(node_path or "").rsplit("|", 1)[-1]


def bare_node_name(node_path):
    """フルパスおよびネームスペースを除いたローカル名を返す。"""
    return short_node_name(node_path).split(":")[-1]


def natural_sort_key(text):
    """数値の大小を考慮した自然順ソートキーを返す。"""
    parts = re.split(r"(\d+)", str(text or ""))
    key = []
    for part in parts:
        if part.isdigit():
            key.append((0, int(part), ""))
        else:
            key.append((1, 0, part))
    return key


def detect_bone_side(short_name):
    """ボーン名から左右・中央（L / R / C）を判定する（Left / Right・略記・数字付き対応）。"""
    base = bare_node_name(short_name)
    upper = base.upper()

    has_left = bool(re.search(r"(?:^|[^A-Z])LEFT(?:[^A-Z]|$)|(?<=[a-z0-9_])Left(?=[A-Z0-9_.]|$)|^Left(?=[A-Z0-9_.]|$)", base))
    has_right = bool(re.search(r"(?:^|[^A-Z])RIGHT(?:[^A-Z]|$)|(?<=[a-z0-9_])Right(?=[A-Z0-9_.]|$)|^Right(?=[A-Z0-9_.]|$)", base))
    if has_left and not has_right:
        return "L"
    if has_right and not has_left:
        return "R"

    if re.search(r"(?:^|[_\.\-])L(?:[_\.\-]|[0-9]+$|$)", upper):
        return "L"
    if re.search(r"(?:^|[_\.\-])R(?:[_\.\-]|[0-9]+$|$)", upper):
        return "R"
    if re.search(r"(?<=[a-z])L(?:[0-9]*)$", base):
        return "L"
    if re.search(r"(?<=[a-z])R(?:[0-9]*)$", base):
        return "R"
    return "C"


def build_opposite_joint_name_candidates(short_name):
    """ジョイント短縮名から左右反転した反対側ボーン名候補一覧を生成する。"""
    if not short_name:
        return []
    base = short_node_name(short_name)
    ns = ""
    local = base
    if ":" in base:
        ns, local = base.rsplit(":", 1)
        ns = ns + ":"

    candidates = []

    def _add(name):
        if name and name != local:
            full_c = ns + name
            if full_c not in candidates:
                candidates.append(full_c)

    word_pairs = (
        ("Left", "Right"),
        ("Right", "Left"),
        ("left", "right"),
        ("right", "left"),
        ("LEFT", "RIGHT"),
        ("RIGHT", "LEFT"),
    )
    for src_tok, dst_tok in word_pairs:
        if src_tok in local:
            _add(local.replace(src_tok, dst_tok))

    regex_pairs = (
        (r"^L([_\.\-])", r"R\1"),
        (r"^R([_\.\-])", r"L\1"),
        (r"^l([_\.\-])", r"r\1"),
        (r"^r([_\.\-])", r"l\1"),
        (r"([_\.\-])L([_\.\-])", r"\1R\2"),
        (r"([_\.\-])R([_\.\-])", r"\1L\2"),
        (r"([_\.\-])l([_\.\-])", r"\1r\2"),
        (r"([_\.\-])r([_\.\-])", r"\1l\2"),
        (r"([_\.\-])L([0-9]*)$", r"\1R\2"),
        (r"([_\.\-])R([0-9]*)$", r"\1L\2"),
        (r"([_\.\-])l([0-9]*)$", r"\1r\2"),
        (r"([_\.\-])r([0-9]*)$", r"\1l\2"),
    )
    for pattern, repl in regex_pairs:
        replaced = re.sub(pattern, repl, local)
        if replaced != local:
            _add(replaced)

    return candidates


def find_opposite_joint_in_list(joint_path, candidate_joints):
    """候補ジョイント一覧から指定ジョイントの左右反対側ボーンを解決して返す。"""
    if not joint_path or not candidate_joints:
        return None
    short_name = short_node_name(joint_path)
    opp_candidates = build_opposite_joint_name_candidates(short_name)
    if not opp_candidates:
        return None

    short_to_paths = {}
    bare_to_paths = {}
    for cand in candidate_joints:
        if cand == joint_path:
            continue
        sn = short_node_name(cand)
        short_to_paths.setdefault(sn, []).append(cand)
        bare = sn.split(":")[-1]
        bare_to_paths.setdefault(bare, []).append(cand)

    for opp in opp_candidates:
        matches = short_to_paths.get(opp)
        if matches:
            return matches[0]

    for opp in opp_candidates:
        bare_opp = opp.split(":")[-1]
        matches = bare_to_paths.get(bare_opp)
        if matches:
            return matches[0]

    return None

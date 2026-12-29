# -*- coding: utf-8 -*-
"""スキンウェイト正規化・補間合成・インフルエンス追加・低レベル OpenMaya 書込ヘルパー（Layer 2）。"""

from maya import cmds


DUST_EPS = 1e-6


def clean_and_normalize_weight_vector(weights, max_influences=0, dust_eps=DUST_EPS):
    """微小ノイズの除去・最大インフルエンス数制限・合計 1.0 正規化を行う。"""
    cleaned = [w if w > dust_eps else 0.0 for w in weights]
    if max_influences and max_influences > 0:
        non_zero = [(idx, w) for idx, w in enumerate(cleaned) if w > 0.0]
        if len(non_zero) > max_influences:
            non_zero.sort(key=lambda item: item[1], reverse=True)
            keep_ids = {idx for idx, _ in non_zero[:max_influences]}
            cleaned = [w if idx in keep_ids else 0.0 for idx, w in enumerate(cleaned)]

    total = sum(cleaned)
    if total <= 1e-12:
        return list(weights)
    if abs(total - 1.0) > 1e-9:
        inv_t = 1.0 / total
        cleaned = [w * inv_t for w in cleaned]
    return cleaned


def blend_weights_from_terms(src_weights, terms, inf_count):
    """(頂点ID, 補間係数) リストから補間済みウェイトベクトルを合成する。"""
    if not terms:
        return None
    if len(terms) == 1 and abs(terms[0][1] - 1.0) < 1e-9:
        return list(src_weights[terms[0][0]])
    out = [0.0] * inf_count
    for vid, coeff in terms:
        sw = src_weights[vid]
        for idx in range(inf_count):
            w = sw[idx]
            if w > 0.0:
                out[idx] += w * coeff
    return out


def set_weights_without_norm_warning(skin_fn, shape_dag, vtx_comp, inf_indices, weights):
    """正規化警告を抑止しつつ OpenMaya 経由でスキンクラスタへウェイトを書き込む。"""
    nw_plug = None
    prev_nw = None
    nw_switched = False
    try:
        plug = skin_fn.findPlug("normalizeWeights", False)
        is_null = plug.isNull() if callable(plug.isNull) else bool(plug.isNull)
        if not is_null:
            is_locked = plug.isLocked() if callable(plug.isLocked) else bool(plug.isLocked)
            is_conn = plug.isConnected() if callable(plug.isConnected) else bool(plug.isConnected)
            if not is_locked and not is_conn:
                prev_nw = plug.asShort()
                nw_plug = plug
                if prev_nw != 0:
                    plug.setShort(0)
                nw_switched = True
    except Exception:
        nw_plug = None
        prev_nw = None
        nw_switched = False

    prev_suppress = None
    if not nw_switched:
        try:
            prev_suppress = bool(cmds.scriptEditorInfo(query=True, suppressWarnings=True))
            if not prev_suppress:
                cmds.scriptEditorInfo(suppressWarnings=True)
        except Exception:
            prev_suppress = None

    try:
        skin_fn.setWeights(shape_dag, vtx_comp, inf_indices, weights, False)
    finally:
        if nw_plug is not None and prev_nw is not None and prev_nw != 0:
            try:
                nw_plug.setShort(prev_nw)
            except Exception:
                pass
        if prev_suppress is False:
            try:
                cmds.scriptEditorInfo(suppressWarnings=False)
            except Exception:
                pass


def ensure_influences_on_skin(skin_cluster, required_joints, unlock_added=True):
    """スキンクラスタへ未登録のジョイントを wt=0 で安全に追加し、追加した一覧を返す。"""
    existing = set(cmds.ls(cmds.skinCluster(skin_cluster, q=True, inf=True) or [], long=True) or [])
    missing = [
        j for j in required_joints
        if j not in existing and cmds.objExists(j) and cmds.nodeType(j) == "joint"
    ]
    if missing:
        cmds.skinCluster(
            skin_cluster,
            edit=True,
            addInfluence=missing,
            lockWeights=True,
            useGeometry=False,
            weight=0.0,
            polySmoothness=0.0,
        )
        if unlock_added:
            for j in missing:
                attr = j + ".liw"
                if cmds.objExists(attr):
                    try:
                        if cmds.getAttr(attr, settable=True):
                            cmds.setAttr(attr, False)
                    except Exception:
                        pass
    return missing

# -*- coding: utf-8 -*-
"""3D ベクトル演算・距離計算・数値丸め・補間用の純粋数学ヘルパー（Layer 0）。"""

from decimal import Decimal, ROUND_HALF_UP
import math


def vec_add(a, b):
    """2 つの 3D ベクトルの和を返す。"""
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def vec_sub(a, b):
    """2 つの 3D ベクトルの差 (a - b) を返す。"""
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def vec_scale(v, s):
    """3D ベクトルをスカラー倍して返す。"""
    return (v[0] * s, v[1] * s, v[2] * s)


def vec_dot(a, b):
    """2 つの 3D ベクトルの内積を返す。"""
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def vec_cross(a, b):
    """2 つの 3D ベクトルの外積を返す。"""
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def vec_len(v):
    """3D ベクトルの長さを返す。"""
    return math.sqrt(max(0.0, vec_dot(v, v)))


def dist_sq(a, b):
    """2 点間のユークリッド距離の二乗を返す。"""
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    dz = a[2] - b[2]
    return dx * dx + dy * dy + dz * dz


def dist(a, b):
    """2 点間のユークリッド距離を返す。"""
    return math.sqrt(max(0.0, dist_sq(a, b)))


def vec_norm(v, fallback=(0.0, 0.0, 0.0), eps=1e-9):
    """単位化した 3D ベクトルを返す（長さ eps 以下では fallback を返す）。"""
    ln = vec_len(v)
    if ln <= eps:
        return fallback
    return (v[0] / ln, v[1] / ln, v[2] / ln)


def mirror_point(pt, axis_idx, center_val=0.0):
    """指定軸について対称面 center_val で反転した 3D 座標タプルを返す。"""
    coords = [float(pt[0]), float(pt[1]), float(pt[2])]
    coords[axis_idx] = 2.0 * float(center_val) - coords[axis_idx]
    return (coords[0], coords[1], coords[2])


def mirror_normal(nrm, axis_idx):
    """指定軸について対称面で反転した法線ベクトルタプルを返す。"""
    coords = [float(nrm[0]), float(nrm[1]), float(nrm[2])]
    coords[axis_idx] = -coords[axis_idx]
    return (coords[0], coords[1], coords[2])


def smoothstep(t):
    """0.0 ～ 1.0 の入力に対して滑らかな S 字補間値を返す。"""
    u = max(0.0, min(1.0, float(t)))
    return u * u * (3.0 - 2.0 * u)


def round_half_up(number, ndigits=0):
    """Python 2 系の四捨五入挙動と一致する丸め値を返す。"""
    return float(Decimal(str(number)).quantize(Decimal("0.1") ** ndigits, rounding=ROUND_HALF_UP))

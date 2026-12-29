# -*- coding: utf-8 -*-
"""4x4 行列積・転置・Euler XYZ 変換・直交化などの行列演算ヘルパー（Layer 0）。"""

import math

try:
    import maya.api.OpenMaya as om2
except Exception:
    om2 = None


def mul_mat4(a, b):
    """行優先の 4x4 行列（16要素リスト）同士の積 a * b を返す。"""
    out = [0.0] * 16
    for r in range(4):
        r4 = r * 4
        a0, a1, a2, a3 = a[r4], a[r4 + 1], a[r4 + 2], a[r4 + 3]
        for c in range(4):
            out[r4 + c] = a0 * b[c] + a1 * b[4 + c] + a2 * b[8 + c] + a3 * b[12 + c]
    return out


def transpose_rot3_mat4(m):
    """純粋回転 4x4 行列の逆行列（左上 3x3 の転置）を返す。"""
    return [
        m[0], m[4], m[8], 0.0,
        m[1], m[5], m[9], 0.0,
        m[2], m[6], m[10], 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]


def euler_xyz_deg_to_mat4(deg_xyz):
    """XYZ 順オイラー角（度）を Maya 行ベクトル規約の 4x4 回転行列（16要素）へ変換する。"""
    rx = math.radians(float(deg_xyz[0]))
    ry = math.radians(float(deg_xyz[1]))
    rz = math.radians(float(deg_xyz[2]))
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)

    mx = [
        1.0, 0.0, 0.0, 0.0,
        0.0, cx, sx, 0.0,
        0.0, -sx, cx, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]
    my = [
        cy, 0.0, -sy, 0.0,
        0.0, 1.0, 0.0, 0.0,
        sy, 0.0, cy, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]
    mz = [
        cz, sz, 0.0, 0.0,
        -sz, cz, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]
    return mul_mat4(mul_mat4(mx, my), mz)


def orthonormalize_mat4_list(mat_list):
    """16要素ワールド変換行列からスケール成分を除いた純粋回転 MMatrix を返す。"""
    x_vec = om2.MVector(mat_list[0], mat_list[1], mat_list[2])
    y_vec = om2.MVector(mat_list[4], mat_list[5], mat_list[6])

    if x_vec.length() > 1e-9:
        x_vec.normalize()
    else:
        x_vec = om2.MVector(1.0, 0.0, 0.0)

    # グラム・シュミット直交化で非均一スケールやせん断の影響を取り除く
    y_vec = y_vec - x_vec * (y_vec * x_vec)
    if y_vec.length() > 1e-9:
        y_vec.normalize()
    else:
        fallback = om2.MVector(0.0, 1.0, 0.0) if abs(x_vec.y) < 0.9 else om2.MVector(0.0, 0.0, 1.0)
        y_vec = (fallback - x_vec * (fallback * x_vec)).normal()

    z_ortho = x_vec ^ y_vec
    if z_ortho.length() > 1e-9:
        z_ortho.normalize()
    else:
        z_ortho = om2.MVector(0.0, 0.0, 1.0)

    return om2.MMatrix([
        x_vec.x, x_vec.y, x_vec.z, 0.0,
        y_vec.x, y_vec.y, y_vec.z, 0.0,
        z_ortho.x, z_ortho.y, z_ortho.z, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ])


def compute_local_rotate_euler_from_matrices(
    target_world_rot_mat,
    parent_world_rot_mat,
    joint_orient_deg,
    rotate_order=0,
):
    """目標ワールド回転・親ワールド回転・新 jointOrient からローカル回転オイラー角（度）を逆算する。"""
    jo_mat = euler_xyz_deg_to_mat4(joint_orient_deg)
    jo_parent = mul_mat4(jo_mat, parent_world_rot_mat)
    local_rot_mat = mul_mat4(target_world_rot_mat, transpose_rot3_mat4(jo_parent))

    m = om2.MMatrix(local_rot_mat)
    euler = om2.MTransformationMatrix(m).rotation(asQuaternion=False)
    try:
        euler.reorderIt(int(rotate_order))
    except Exception:
        pass
    dx = math.degrees(euler.x)
    dy = math.degrees(euler.y)
    dz = math.degrees(euler.z)
    dx = 0.0 if abs(dx) < 1e-6 else dx
    dy = 0.0 if abs(dy) < 1e-6 else dy
    dz = 0.0 if abs(dz) < 1e-6 else dz
    return [dx, dy, dz]

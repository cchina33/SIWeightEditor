# -*- coding: utf-8 -*-
"""ポリゴン数診断・シンメトリー崩壊チェック・修正用ヘルパー（ファサード）。"""

try:
    from importlib import reload as _reload
except ImportError:
    from imp import reload as _reload

from . import mesh_inspect
from . import symmetry_check
from . import symmetry_fix

_reload(mesh_inspect)
_reload(symmetry_check)
_reload(symmetry_fix)

from .mesh_inspect import (
    _COMP_INDEX_RE, _is_intermediate_shape, _get_visible_mesh_shape, _get_mesh_dag_path, collect_polygon_meshes_from_selection, _short_name, _parse_poly_info_indices, _is_face_nonplanar, _inspect_single_mesh_polygons, inspect_mesh_polygons,
)
from .symmetry_check import (
    _axis_to_index, _normalize_space, _check_single_mesh_symmetry, check_mesh_symmetry,
)
from .symmetry_fix import (
    collect_selected_vertices_by_mesh, _mirror_xyz, _is_identity_matrix, _apply_vertex_targets_undoable, _fix_single_mesh_symmetry_snap, _cut_plane_rotation_for_axis, _fix_single_mesh_symmetry_rebuild, fix_mesh_symmetry,
)

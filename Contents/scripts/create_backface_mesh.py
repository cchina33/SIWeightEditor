# -*- coding: utf-8 -*-
"""裏面メッシュ作成ウィンドウ（SIWeightEditor Improve 内蔵ツール）の単体起動用ラッパー。

スクリプトエディタやシェルフから従来どおり以下で起動できます:
    import create_backface_mesh
    create_backface_mesh.show()
"""

from siweighteditor_improve.tools.model_edit.backface_window import (
    BackfaceMeshDialog,
    BackfaceMeshWindow,
    _get_non_intermediate_mesh_shape,
    apply_normal_offset,
    bake_backface_history,
    create_backface_mesh,
    resolve_target_selection,
    show,
)

__all__ = [
    "BackfaceMeshDialog",
    "BackfaceMeshWindow",
    "apply_normal_offset",
    "bake_backface_history",
    "create_backface_mesh",
    "resolve_target_selection",
    "show",
]

if __name__ == "__main__":
    show()

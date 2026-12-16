# -*- coding: utf-8 -*-
"""選択メッシュまたは選択フェースから UV を維持したまま裏面メッシュを作成する専用ウィンドウ。

元のメッシュやスキンウェイトには一切変更を加えず、複製側で法線反転と
Maya 標準の polyMoveVertex（法線方向オフセット）により内側移動をリアルタイムに調整できます。
"""

import re
import sys

from maya import cmds

from ... import lang
from ... import qt
from ...qt import *


_WINDOW_INSTANCE = None


def _compress_index_ranges(node_path, component_prefix, indices):
    """連続するコンポーネント番号を Maya のレンジ表記リストへまとめる。"""
    if not indices:
        return []
    sorted_indices = sorted(set(indices))
    ranges = []
    start = sorted_indices[0]
    prev = sorted_indices[0]

    for idx in sorted_indices[1:]:
        if idx == prev + 1:
            prev = idx
            continue
        if start == prev:
            ranges.append("{0}.{1}[{2}]".format(node_path, component_prefix, start))
        else:
            ranges.append("{0}.{1}[{2}:{3}]".format(node_path, component_prefix, start, prev))
        start = idx
        prev = idx

    if start == prev:
        ranges.append("{0}.{1}[{2}]".format(node_path, component_prefix, start))
    else:
        ranges.append("{0}.{1}[{2}:{3}]".format(node_path, component_prefix, start, prev))
    return ranges


def _get_non_intermediate_mesh_shape(transform_path):
    """トランスフォーム直下から有効なメッシュシェイプ（フルパス）を取得する。"""
    shapes = (
        cmds.listRelatives(
            transform_path,
            shapes=True,
            noIntermediate=True,
            fullPath=True,
            type="mesh",
        )
        or []
    )
    return shapes[0] if shapes else None


def resolve_target_selection():
    """現在の Maya 選択から対象メッシュのトランスフォームと対象フェース番号を解決する。

    戻り値:
        tuple: (transform_full_path, shape_full_path, face_indices_or_none, total_face_count)
    """
    face_components = cmds.filterExpand(selectionMask=34, expand=True) or []
    if face_components:
        grouped_faces = {}
        for comp in face_components:
            if ".f[" not in comp:
                continue
            node_part, idx_part = comp.split(".f[", 1)
            long_nodes = cmds.ls(node_part, long=True) or []
            if not long_nodes:
                continue
            node_long = long_nodes[0]
            if cmds.nodeType(node_long) == "mesh":
                parents = cmds.listRelatives(node_long, parent=True, fullPath=True) or []
                if not parents:
                    continue
                transform_long = parents[0]
            else:
                transform_long = node_long

            match = re.match(r"^(\d+)", idx_part)
            if not match:
                continue
            grouped_faces.setdefault(transform_long, set()).add(int(match.group(1)))

        if len(grouped_faces) > 1:
            raise RuntimeError(
                lang.Lang(
                    en="Faces from multiple meshes are selected. Please select faces on a single mesh.",
                    ja=u"複数のメッシュのフェースが同時に選択されています。1 つのメッシュに絞って選択してください。",
                ).output()
            )
        if not grouped_faces:
            raise RuntimeError(
                lang.Lang(
                    en="No valid polygon faces are selected.",
                    ja=u"有効なポリゴンフェースが選択されていません。",
                ).output()
            )

        transform_path, face_set = next(iter(grouped_faces.items()))
        shape_path = _get_non_intermediate_mesh_shape(transform_path)
        if not shape_path:
            raise RuntimeError(
                lang.Lang(
                    en="Mesh shape not found: {0}",
                    ja=u"メッシュシェイプが見つかりません: {0}",
                ).output().format(transform_path)
            )
        total_faces = int(cmds.polyEvaluate(shape_path, face=True) or 0)
        return transform_path, shape_path, sorted(face_set), total_faces

    selected_nodes = cmds.ls(selection=True, long=True) or []
    if not selected_nodes:
        raise RuntimeError(
            lang.Lang(
                en="Select a polygon mesh (transform) or faces.",
                ja=u"メッシュ（トランスフォーム）またはフェースを選択してください。",
            ).output()
        )

    mesh_transforms = []
    seen = set()
    for node_path in selected_nodes:
        if "." in node_path:
            node_path = node_path.split(".", 1)[0]
            resolved = cmds.ls(node_path, long=True) or []
            if not resolved:
                continue
            node_path = resolved[0]

        node_type = cmds.nodeType(node_path)
        if node_type == "mesh":
            parents = cmds.listRelatives(node_path, parent=True, fullPath=True) or []
            if parents and parents[0] not in seen:
                seen.add(parents[0])
                mesh_transforms.append(parents[0])
        elif node_type == "transform":
            shape_path = _get_non_intermediate_mesh_shape(node_path)
            if shape_path and node_path not in seen:
                seen.add(node_path)
                mesh_transforms.append(node_path)

    if not mesh_transforms:
        raise RuntimeError(
            lang.Lang(
                en="No valid polygon mesh found in selection.",
                ja=u"選択対象の中に有効なポリゴンメッシュが見つかりません。",
            ).output()
        )
    if len(mesh_transforms) > 1:
        raise RuntimeError(
            lang.Lang(
                en="Multiple meshes are selected. Please select a single target mesh.",
                ja=u"複数のメッシュが選択されています。対象となる 1 つのメッシュを選択してください。",
            ).output()
        )

    transform_path = mesh_transforms[0]
    shape_path = _get_non_intermediate_mesh_shape(transform_path)
    total_faces = int(cmds.polyEvaluate(shape_path, face=True) or 0)
    return transform_path, shape_path, None, total_faces


def _to_local_translate_z(offset, reverse_normals):
    """UI のオフセット量（マイナス＝内側）を polyMoveVertex.localTranslateZ 値へ変換する。"""
    val = float(offset)
    # 法線反転後は法線が内側を向くため、符号を反転してマイナス値＝内側移動に揃える
    return -val if reverse_normals else val


def apply_normal_offset(move_node, offset, reverse_normals=True):
    """polyMoveVertex ノードの localTranslateZ を更新してオフセット位置を反映する。"""
    if not move_node or not cmds.objExists(move_node):
        raise RuntimeError(
            lang.Lang(
                en="Live polyMoveVertex node not found.",
                ja=u"調整用の polyMoveVertex ノードが見つかりません。",
            ).output()
        )
    ltz = _to_local_translate_z(offset, reverse_normals)
    cmds.setAttr("{0}.localTranslateZ".format(move_node), ltz)


def bake_backface_history(back_transform):
    """裏面メッシュのコンストラクションヒストリを焼き込んでクリーンな状態にする。"""
    if back_transform and cmds.objExists(back_transform):
        cmds.delete(back_transform, constructionHistory=True)


def _cleanup_duplicated_mesh(dup_root):
    """複製したメッシュから不要な子ノード・中間シェイプ・ヒストリ・参照ロックを整理する。"""
    child_transforms = (
        cmds.listRelatives(dup_root, children=True, fullPath=True, type="transform") or []
    )
    if child_transforms:
        cmds.delete(child_transforms)

    all_shapes = cmds.listRelatives(dup_root, shapes=True, fullPath=True) or []
    for shp in all_shapes:
        if cmds.getAttr("{0}.intermediateObject".format(shp)):
            cmds.delete(shp)
        elif cmds.nodeType(shp) != "mesh":
            cmds.delete(shp)

    cmds.delete(dup_root, constructionHistory=True)

    # 非参照化（元メッシュがリファレンス表示設定でも複製側は操作可能にする）
    shape_path = _get_non_intermediate_mesh_shape(dup_root)
    if not shape_path:
        raise RuntimeError(
            lang.Lang(
                en="No valid mesh shape remained on duplicated object.",
                ja=u"複製メッシュに有効なシェイプが残っていません。",
            ).output()
        )

    if cmds.getAttr("{0}.overrideEnabled".format(shape_path)):
        disp_type = cmds.getAttr("{0}.overrideDisplayType".format(shape_path))
        if disp_type != 0:
            cmds.setAttr("{0}.overrideDisplayType".format(shape_path), 0)

    return shape_path


def create_backface_mesh(
    offset=-0.05,
    reverse_normals=True,
    suffix="_back",
    target_info=None,
    keep_live_node=True,
):
    """選択中のメッシュまたはフェースから UV を維持したまま裏面メッシュを作成する。

    引数:
        offset (float): 元の外向き法線に対する移動量（マイナスで内側、プラスで外側）。
        reverse_normals (bool): True の場合は複製メッシュの法線を反転する。
        suffix (str): 出力メッシュ名の末尾に付与する接尾辞。
        target_info (tuple | None): resolve_target_selection() の戻り値（省略時は自動取得）。
        keep_live_node (bool): True の場合はライブ調整用の polyMoveVertex ノードを保持する。

    戻り値:
        dict: 生成されたメッシュ情報とライブ調整用ノード情報。
    """
    if target_info is None:
        target_info = resolve_target_selection()

    src_transform, _src_shape, selected_faces, total_faces = target_info
    src_short = src_transform.rsplit("|", 1)[-1]
    clean_suffix = (suffix or "_back").strip() or "_back"
    requested_name = "{0}{1}".format(src_short, clean_suffix)

    cmds.undoInfo(openChunk=True, chunkName="SIWE_CreateBackfaceMesh")
    try:
        dup_nodes = cmds.duplicate(src_transform, name=requested_name, returnRootsOnly=True)
        if not dup_nodes:
            raise RuntimeError(
                lang.Lang(
                    en="Failed to duplicate target mesh.",
                    ja=u"メッシュの複製に失敗しました。",
                ).output()
            )
        dup_root = cmds.ls(dup_nodes[0], long=True)[0]

        dup_shape = _cleanup_duplicated_mesh(dup_root)

        # フェース部分選択時は、複製側で非選択フェースのみを削除して UV と元メッシュを無傷で保つ
        if selected_faces is not None and len(selected_faces) < total_faces:
            dup_face_count = int(cmds.polyEvaluate(dup_root, face=True) or 0)
            remove_indices = sorted(set(range(dup_face_count)) - set(selected_faces))
            if remove_indices:
                remove_ranges = _compress_index_ranges(dup_root, "f", remove_indices)
                cmds.delete(remove_ranges)
                cmds.delete(dup_root, constructionHistory=True)

            remain_faces = int(cmds.polyEvaluate(dup_root, face=True) or 0)
            if remain_faces <= 0:
                cmds.delete(dup_root)
                raise RuntimeError(
                    lang.Lang(
                        en="No faces remained after extracting selection.",
                        ja=u"複製後に残るフェースがありませんでした。",
                    ).output()
                )
            dup_shape = _get_non_intermediate_mesh_shape(dup_root)

        if reverse_normals:
            cmds.polyNormal(
                dup_root,
                normalMode=0,
                userNormalMode=0,
                constructionHistory=False,
            )

        # Maya 標準の polyMoveVertex を用いて .pnts(tweak) の影響を受けずに法線方向オフセットを行う
        ltz = _to_local_translate_z(offset, reverse_normals)
        move_nodes = (
            cmds.polyMoveVertex(
                "{0}.vtx[*]".format(dup_root),
                localTranslateZ=ltz,
                constructionHistory=True,
            )
            or []
        )
        move_node = move_nodes[0] if move_nodes else None

        if not keep_live_node:
            bake_backface_history(dup_root)
            move_node = None

        dup_shape = _get_non_intermediate_mesh_shape(dup_root)
        cmds.select(dup_root, replace=True)
    finally:
        cmds.undoInfo(closeChunk=True)

    return {
        "source_transform": src_transform,
        "back_transform": dup_root,
        "back_shape": dup_shape,
        "move_node": move_node,
        "face_count": int(cmds.polyEvaluate(dup_root, face=True) or 0),
        "vertex_count": int(cmds.polyEvaluate(dup_root, vertex=True) or 0),
        "reverse_normals": bool(reverse_normals),
        "offset": float(offset),
    }


class BackfaceMeshWindow(qt.SubWindow):
    """UV 維持型の裏面メッシュ作成およびリアルタイム内側オフセット調整ウィンドウ。"""

    WINDOW_OBJECT_NAME = "SIWeightEditorImproveBackfaceMeshWindow"
    _SLIDER_SCALE = 1000.0
    _MIN_OFFSET = -5.0
    _MAX_OFFSET = 5.0

    def __init__(self, owner_window=None, parent=None):
        super(BackfaceMeshWindow, self).__init__(parent=parent if parent is not None else qt.get_maya_window())
        self.owner = owner_window
        self.setObjectName(self.WINDOW_OBJECT_NAME)
        self.setWindowTitle(
            lang.Lang(
                en="Create Backface Mesh (Preserve UV / Non-Destructive) - SIWeightEditor Improve",
                ja=u"裏面メッシュ作成（UV 維持・非破壊） - SIWeightEditor Improve",
            ).output()
        )
        # Qt6 / Windows 環境でもタイトルバーの閉じるボタンを確実に有効にする
        self.setWindowFlag(Qt.Window, True)
        self.setWindowFlag(Qt.WindowTitleHint, True)
        self.setWindowFlag(Qt.WindowSystemMenuHint, True)
        self.setWindowFlag(Qt.WindowCloseButtonHint, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setMinimumWidth(440)

        self._active_result = None
        self._syncing_controls = False
        self._slider_undo_open = False

        self._build_ui()
        self.refresh_selection_preview()
        self._update_action_states()

    def _build_ui(self):
        central = QWidget(self)
        self.setCentralWidget(central)

        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(10)

        # 対象選択情報グループ
        src_box = QGroupBox(
            lang.Lang(en="Target (Current Selection)", ja=u"作成対象（現在の選択）").output()
        )
        src_layout = QHBoxLayout(src_box)
        src_layout.setSpacing(8)

        self.target_label = QLabel(lang.Lang(en="Not loaded", ja=u"未取得").output())
        self.target_label.setWordWrap(True)
        src_layout.addWidget(self.target_label, 1)

        self.refresh_btn = QPushButton(
            lang.Lang(en="Refresh Selection", ja=u"選択を更新").output()
        )
        self.refresh_btn.clicked.connect(self.refresh_selection_preview)
        src_layout.addWidget(self.refresh_btn)
        root_layout.addWidget(src_box)

        # 生成オプション・オフセット調整グループ
        opt_box = QGroupBox(
            lang.Lang(
                en="Backface Settings & Normal Offset",
                ja=u"裏面設定・法線方向オフセット",
            ).output()
        )
        opt_layout = QVBoxLayout(opt_box)
        opt_layout.setSpacing(8)

        row_top = QHBoxLayout()
        row_top.setSpacing(8)

        self.reverse_chk = QCheckBox(
            lang.Lang(en="Reverse Normals (Backface)", ja=u"法線を反転する（裏面化）").output()
        )
        self.reverse_chk.setChecked(True)
        row_top.addWidget(self.reverse_chk)
        row_top.addStretch(1)

        row_top.addWidget(QLabel(lang.Lang(en="Suffix:", ja=u"接尾辞:").output()))
        self.suffix_edit = QLineEdit("_back")
        self.suffix_edit.setFixedWidth(90)
        row_top.addWidget(self.suffix_edit)
        opt_layout.addLayout(row_top)

        offset_row = QHBoxLayout()
        offset_row.setSpacing(8)
        offset_row.addWidget(
            QLabel(
                lang.Lang(
                    en="Offset (Negative = Inward):",
                    ja=u"オフセット量（マイナス＝内側）:",
                ).output()
            )
        )

        self.offset_spin = QDoubleSpinBox()
        self.offset_spin.setRange(self._MIN_OFFSET, self._MAX_OFFSET)
        self.offset_spin.setDecimals(3)
        self.offset_spin.setSingleStep(0.01)
        self.offset_spin.setValue(-0.050)
        self.offset_spin.setFixedWidth(92)
        self.offset_spin.valueChanged.connect(self._on_spin_changed)
        offset_row.addWidget(self.offset_spin)
        opt_layout.addLayout(offset_row)

        self.offset_slider = QSlider(Qt.Horizontal)
        self.offset_slider.setRange(
            int(self._MIN_OFFSET * self._SLIDER_SCALE),
            int(self._MAX_OFFSET * self._SLIDER_SCALE),
        )
        self.offset_slider.setValue(int(-0.050 * self._SLIDER_SCALE))
        self.offset_slider.sliderPressed.connect(self._on_slider_pressed)
        self.offset_slider.sliderReleased.connect(self._on_slider_released)
        self.offset_slider.valueChanged.connect(self._on_slider_changed)
        opt_layout.addWidget(self.offset_slider)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        preset_row.addWidget(QLabel(lang.Lang(en="Presets:", ja=u"プリセット:").output()))
        for label_en, label_ja, val in (
            ("In -0.02", u"内側 -0.02", -0.02),
            ("In -0.05", u"内側 -0.05", -0.05),
            ("In -0.10", u"内側 -0.10", -0.10),
            ("In -0.20", u"内側 -0.20", -0.20),
            ("0.00", u"0.00", 0.0),
        ):
            btn = QPushButton(lang.Lang(en=label_en, ja=label_ja).output())
            btn.clicked.connect(lambda _checked=False, v=val: self.set_offset_value(v))
            preset_row.addWidget(btn)
        opt_layout.addLayout(preset_row)

        root_layout.addWidget(opt_box)

        # 実行ボタン行
        action_row = QHBoxLayout()
        action_row.setSpacing(8)

        self.create_btn = QPushButton(
            lang.Lang(en="Create Backface", ja=u"裏面を作成").output()
        )
        self.create_btn.setMinimumHeight(34)
        qt.change_button_color(self.create_btn, textColor=[255, 255, 255], bgColor=[47, 111, 159])
        self.create_btn.clicked.connect(self.run_create)
        action_row.addWidget(self.create_btn, 2)

        self.discard_btn = QPushButton(
            lang.Lang(en="Delete & Retry", ja=u"削除してやり直す").output()
        )
        self.discard_btn.setMinimumHeight(34)
        self.discard_btn.clicked.connect(self.discard_active_backface)
        action_row.addWidget(self.discard_btn, 1)

        self.commit_btn = QPushButton(
            lang.Lang(en="Commit", ja=u"確定").output()
        )
        self.commit_btn.setMinimumHeight(34)
        self.commit_btn.clicked.connect(self.commit_active_backface)
        action_row.addWidget(self.commit_btn, 1)

        root_layout.addLayout(action_row)

        # ステータス・フッター行
        footer_row = QHBoxLayout()
        footer_row.setSpacing(8)

        self.status_label = QLabel(
            lang.Lang(
                en="Select a mesh or faces and click 'Create Backface'. Adjust offset live with the slider.",
                ja=u"メッシュまたはフェースを選択し「裏面を作成」を押してください。作成後はスライダーで位置を調整できます。",
            ).output()
        )
        self.status_label.setWordWrap(True)
        footer_row.addWidget(self.status_label, 1)

        self.close_btn = QPushButton(lang.Lang(en="Close", ja=u"閉じる").output())
        self.close_btn.setMinimumWidth(78)
        self.close_btn.setMinimumHeight(28)
        self.close_btn.clicked.connect(self.close)
        footer_row.addWidget(self.close_btn, 0, Qt.AlignBottom)

        root_layout.addLayout(footer_row)

    def refresh_selection_preview(self):
        """現在のビューポート選択を読み取って対象ラベルを更新する。"""
        try:
            transform_path, _shape, faces, total_faces = resolve_target_selection()
            short_name = transform_path.rsplit("|", 1)[-1]
            if faces is None:
                self.target_label.setText(
                    lang.Lang(
                        en="{0} (All faces: {1})",
                        ja=u"{0}（全フェース: {1} 面）",
                    ).output().format(short_name, total_faces)
                )
            else:
                self.target_label.setText(
                    lang.Lang(
                        en="{0} (Selected faces: {1} / {2})",
                        ja=u"{0}（選択フェース: {1} / {2} 面）",
                    ).output().format(short_name, len(faces), total_faces)
                )
        except Exception as exc:
            self.target_label.setText(
                lang.Lang(
                    en="No target ({0})",
                    ja=u"未選択 / 対象外（{0}）",
                ).output().format(exc)
            )

    def _update_action_states(self):
        has_active = (
            self._active_result is not None
            and cmds.objExists(self._active_result.get("back_transform", ""))
        )
        self.discard_btn.setEnabled(has_active)
        self.commit_btn.setEnabled(has_active)

    def _on_slider_pressed(self):
        if self._active_result is not None and not self._slider_undo_open:
            cmds.undoInfo(openChunk=True, chunkName="SIWE_BackfaceOffsetDrag")
            self._slider_undo_open = True

    def _on_slider_released(self):
        if self._slider_undo_open:
            cmds.undoInfo(closeChunk=True)
            self._slider_undo_open = False

    def set_offset_value(self, value):
        """数値スピンボックス・スライダー・ライブメッシュを同期更新する。"""
        clamped = max(self._MIN_OFFSET, min(self._MAX_OFFSET, float(value)))
        self._syncing_controls = True
        try:
            self.offset_spin.setValue(clamped)
            self.offset_slider.setValue(int(round(clamped * self._SLIDER_SCALE)))
        finally:
            self._syncing_controls = False
        self._apply_live_offset(clamped)

    def _on_spin_changed(self, value):
        if self._syncing_controls:
            return
        self._syncing_controls = True
        try:
            self.offset_slider.setValue(int(round(float(value) * self._SLIDER_SCALE)))
        finally:
            self._syncing_controls = False
        self._apply_live_offset(value)

    def _on_slider_changed(self, int_val):
        if self._syncing_controls:
            return
        float_val = float(int_val) / self._SLIDER_SCALE
        self._syncing_controls = True
        try:
            self.offset_spin.setValue(float_val)
        finally:
            self._syncing_controls = False
        self._apply_live_offset(float_val)

    def _apply_live_offset(self, offset_val):
        if self._active_result is None:
            return
        move_node = self._active_result.get("move_node")
        if not move_node or not cmds.objExists(move_node):
            self._active_result = None
            self._update_action_states()
            return
        try:
            apply_normal_offset(
                move_node,
                offset_val,
                reverse_normals=self._active_result.get("reverse_normals", True),
            )
            self._active_result["offset"] = float(offset_val)
        except Exception as exc:
            self.status_label.setText(
                lang.Lang(
                    en="Offset update error: {0}",
                    ja=u"オフセット更新エラー: {0}",
                ).output().format(exc)
            )

    def run_create(self):
        """現在の設定で裏面メッシュを生成し、ライブ調整対象へ登録する。"""
        # すでに調整中の裏面がある場合は先にヒストリを焼き込んで確定する
        if self._active_result is not None:
            bake_backface_history(self._active_result.get("back_transform"))
            self._active_result = None

        try:
            target_info = resolve_target_selection()
            result = create_backface_mesh(
                offset=self.offset_spin.value(),
                reverse_normals=self.reverse_chk.isChecked(),
                suffix=self.suffix_edit.text(),
                target_info=target_info,
                keep_live_node=True,
            )
        except Exception as exc:
            self.status_label.setText(
                lang.Lang(en="Create error: {0}", ja=u"作成エラー: {0}").output().format(exc)
            )
            QMessageBox.warning(
                self,
                lang.Lang(en="Create Backface Mesh", ja=u"裏面メッシュ作成").output(),
                str(exc),
            )
            return

        self._active_result = result
        self.refresh_selection_preview()
        self._update_action_states()

        back_short = result["back_transform"].rsplit("|", 1)[-1]
        self.status_label.setText(
            lang.Lang(
                en="Created: {0} ({1} faces / {2} verts). Adjust offset and click 'Commit' when done.",
                ja=u"作成完了: {0}（{1} 面 / {2} 頂点）。スライダーや数値入力で調整し、完了したら「確定」を押してください。",
            ).output().format(back_short, result["face_count"], result["vertex_count"])
        )

    def discard_active_backface(self):
        """現在調整中の裏面メッシュを削除し、元メッシュを選択し直す。"""
        if self._active_result is None:
            return
        back_transform = self._active_result.get("back_transform")
        src_transform = self._active_result.get("source_transform")
        if back_transform and cmds.objExists(back_transform):
            cmds.delete(back_transform)
        if src_transform and cmds.objExists(src_transform):
            cmds.select(src_transform, replace=True)
        self._active_result = None
        self.refresh_selection_preview()
        self._update_action_states()
        self.status_label.setText(
            lang.Lang(
                en="Deleted created backface mesh. Source mesh was not modified.",
                ja=u"作成した裏面を削除しました。元メッシュは変更されていません。",
            ).output()
        )

    def commit_active_backface(self):
        """現在調整中の裏面メッシュのヒストリを焼き込んで確定する。"""
        if self._active_result is None:
            return
        back_transform = self._active_result.get("back_transform")
        back_short = (back_transform or "").rsplit("|", 1)[-1]
        offset_val = self._active_result.get("offset", 0.0)
        bake_backface_history(back_transform)
        self._active_result = None
        self._update_action_states()
        self.status_label.setText(
            lang.Lang(
                en="Committed: {0} (offset {1:.3f}, history baked).",
                ja=u"確定しました: {0}（オフセット {1:.3f}・ヒストリ削除済み）。",
            ).output().format(back_short, offset_val)
        )

    def closeEvent(self, event):
        global _WINDOW_INSTANCE
        if self._slider_undo_open:
            try:
                cmds.undoInfo(closeChunk=True)
            except Exception:
                pass
            self._slider_undo_open = False
        if self._active_result is not None:
            try:
                bake_backface_history(self._active_result.get("back_transform"))
            except Exception:
                pass
            self._active_result = None
        if self.owner is not None and getattr(self.owner, "backface_window", None) is self:
            self.owner.backface_window = None
        if _WINDOW_INSTANCE is self:
            _WINDOW_INSTANCE = None
        super(BackfaceMeshWindow, self).closeEvent(event)


# 旧クラス名との互換エイリアス
BackfaceMeshDialog = BackfaceMeshWindow


def show(owner_window=None):
    """裏面メッシュ作成ウィンドウを表示する（既存表示中なら前面へ表示）。"""
    global _WINDOW_INSTANCE
    if _WINDOW_INSTANCE is not None:
        try:
            if hasattr(qt, "shiboken") and not qt.shiboken.isValid(_WINDOW_INSTANCE):
                _WINDOW_INSTANCE = None
            else:
                if owner_window is not None:
                    _WINDOW_INSTANCE.owner = owner_window
                _WINDOW_INSTANCE.refresh_selection_preview()
                _WINDOW_INSTANCE.show()
                _WINDOW_INSTANCE.raise_()
                _WINDOW_INSTANCE.activateWindow()
                return _WINDOW_INSTANCE
        except Exception:
            _WINDOW_INSTANCE = None

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    win = BackfaceMeshWindow(owner_window=owner_window)
    _WINDOW_INSTANCE = win
    win.show()
    win.raise_()
    win.activateWindow()
    return win

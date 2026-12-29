# -*- coding: utf-8 -*-
"""Anim Picker 風の図柄（人型ボディ＆ハンド図柄 / 実スケルトン 2D 投影マップ）でボーンを選択・検索追加・3D ハイライトする専用ウィンドウ。"""

try:
    from importlib import reload as _reload
except ImportError:
    from imp import reload as _reload

from maya import cmds

from ..maya_version import MAYA_VER
from .. import lang
from .. import qt
from ..qt import *
from ..editor import state as editor_state
from ..viewport import joint_display_helper
from . import bone_picker_canvas

_reload(bone_picker_canvas)

from .bone_picker_canvas import (
    HUMANOID_SLOT_DEFS,
    HUMANOID_CONNECT_PAIRS,
    detect_bone_side,
    classify_humanoid_slot,
    HumanoidPickerCanvas,
    Skeleton2DCanvas,
)


class BonePickerWindow(qt.SubWindow):
    """Anim Picker 風の図柄でボーン選択・検索追加・3D ビューポート強調を行う非モーダルウィンドウ。"""

    WINDOW_OBJECT_NAME = "SIWeightEditorImproveBonePickerWindow"

    def __init__(self, editor_window, parent=None):
        super(BonePickerWindow, self).__init__(parent=parent or qt.get_maya_window())
        self.editor = editor_window
        self.setObjectName(self.WINDOW_OBJECT_NAME)
        self.setWindowTitle(
            lang.Lang(
                en="Bone Picker - SIWeightEditor Improve",
                ja=u"ボーンピッカー - SIWeightEditor Improve",
            ).output()
        )
        self.setWindowFlag(Qt.Window, True)
        self.resize(450, 680)

        self._influences = []
        self._weight_stats = {}
        self._selected_bones = set()
        self._side_filter = "all"
        self._syncing_detail = False

        self._init_ui()

    def _init_ui(self):
        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # 上部：左右フィルタ行（L/Left, R/Right 対応）
        side_row = QHBoxLayout()
        side_row.setSpacing(4)
        self.side_all_but = QPushButton(lang.Lang(en="All Sides", ja=u"左右すべて").output())
        self.side_l_but = QPushButton(lang.Lang(en="L / Left", ja=u"左 (L/Left)").output())
        self.side_r_but = QPushButton(lang.Lang(en="R / Right", ja=u"右 (R/Right)").output())
        self.side_c_but = QPushButton(lang.Lang(en="Center", ja=u"中央").output())
        for but in (self.side_all_but, self.side_l_but, self.side_r_but, self.side_c_but):
            but.setCheckable(True)
            side_row.addWidget(but)
        self.side_all_but.setChecked(True)
        layout.addLayout(side_row)

        # 中央：2 モード切替タブ（Humanoid Picker / Skeleton 2D Map）
        self.tabs = QTabWidget(self)

        self.humanoid_canvas = HumanoidPickerCanvas(self)
        self.tabs.addTab(
            self.humanoid_canvas,
            lang.Lang(en="Humanoid Picker", ja=u"人型ピッカー").output(),
        )

        # Skeleton 2D タブ（投影切替バー付き）
        skel_tab = QWidget(self)
        skel_layout = QVBoxLayout(skel_tab)
        skel_layout.setContentsMargins(4, 4, 4, 4)
        skel_layout.setSpacing(4)

        proj_row = QHBoxLayout()
        proj_row.setSpacing(4)
        self.proj_front_but = QPushButton(lang.Lang(en="Front (XY)", ja=u"正面 (XY)").output())
        self.proj_side_but = QPushButton(lang.Lang(en="Side (ZY)", ja=u"側面 (ZY)").output())
        self.proj_top_but = QPushButton(lang.Lang(en="Top (XZ)", ja=u"上面 (XZ)").output())
        self.proj_fit_but = QPushButton(lang.Lang(en="Reset View", ja=u"表示リセット").output())
        for but in (self.proj_front_but, self.proj_side_but, self.proj_top_but):
            but.setCheckable(True)
            proj_row.addWidget(but)
        self.proj_front_but.setChecked(True)
        proj_row.addStretch()
        proj_row.addWidget(self.proj_fit_but)
        skel_layout.addLayout(proj_row)

        self.skeleton_canvas = Skeleton2DCanvas(self)
        skel_layout.addWidget(self.skeleton_canvas, 1)
        self.tabs.addTab(
            skel_tab,
            lang.Lang(en="Skeleton 2D Map", ja=u"実スケルトン 2D").output(),
        )
        layout.addWidget(self.tabs, 3)

        # 選択中ボーン一覧（複数ボーンが属する部位の個別確認・調整用）
        detail_label = QLabel(
            lang.Lang(
                en="Selected Bones in Picker (Click / Drag on canvas, Ctrl/Shift to multi-select):",
                ja=u"ピッカーで選択中のボーン（図柄クリック / ドラッグ囲み / Ctrl・Shift 複数選択）:",
            ).output()
        )
        layout.addWidget(detail_label)

        self.detail_list = QListWidget(self)
        self.detail_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.detail_list.setMaximumHeight(110)
        layout.addWidget(self.detail_list)

        # 連動オプション行
        opt_row = QHBoxLayout()
        opt_row.setSpacing(8)
        self.auto_apply_chk = QCheckBox(lang.Lang(en="Auto Search", ja=u"検索へ自動反映").output())
        self.auto_apply_chk.setChecked(False)
        self.auto_apply_chk.setToolTip(
            lang.Lang(
                en="Automatically update the main search bar whenever picker selection changes",
                ja=u"図柄でボーンを選ぶと同時にメイン画面の検索欄へ自動反映します",
            ).output()
        )
        self.exact_chk = QCheckBox(lang.Lang(en="Exact (=)", ja=u"厳密一致 (=)").output())
        self.exact_chk.setChecked(True)
        self.highlight_3d_chk = QCheckBox(lang.Lang(en="3D Highlight", ja=u"3D ハイライト").output())
        self.highlight_3d_chk.setChecked(True)
        self.highlight_3d_chk.setToolTip(
            lang.Lang(
                en="Highlight picker-selected bones in cyan inside the Maya 3D viewport",
                ja=u"ピッカーで選択中のボーンを Maya の 3D ビューポート上でシアン色に強調表示します",
            ).output()
        )
        opt_row.addWidget(self.auto_apply_chk)
        opt_row.addWidget(self.exact_chk)
        opt_row.addWidget(self.highlight_3d_chk)
        opt_row.addStretch()
        layout.addLayout(opt_row)

        # 操作ボタン行（置換 / 追加 / 3D選択 / クリア / 更新）
        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        self.replace_but = QPushButton(lang.Lang(en="Replace Search", ja=u"検索を置換").output())
        self.add_but = QPushButton(lang.Lang(en="Add to Search", ja=u"検索へ追加").output())
        self.select_scene_but = QPushButton(lang.Lang(en="Select in Maya", ja=u"Maya で選択").output())
        self.clear_but = QPushButton(lang.Lang(en="Clear", ja=u"解除").output())
        self.refresh_but = QPushButton(lang.Lang(en="Refresh", ja=u"更新").output())
        btn_row.addWidget(self.replace_but)
        btn_row.addWidget(self.add_but)
        btn_row.addWidget(self.select_scene_but)
        btn_row.addWidget(self.clear_but)
        btn_row.addWidget(self.refresh_but)
        layout.addLayout(btn_row)

        # シグナル接続
        self.side_all_but.clicked.connect(lambda: self._set_side_filter("all"))
        self.side_l_but.clicked.connect(lambda: self._set_side_filter("L"))
        self.side_r_but.clicked.connect(lambda: self._set_side_filter("R"))
        self.side_c_but.clicked.connect(lambda: self._set_side_filter("C"))

        self.proj_front_but.clicked.connect(lambda: self._set_projection("front"))
        self.proj_side_but.clicked.connect(lambda: self._set_projection("side"))
        self.proj_top_but.clicked.connect(lambda: self._set_projection("top"))
        self.proj_fit_but.clicked.connect(self.skeleton_canvas.reset_view)

        self.humanoid_canvas.selectionChanged.connect(self._on_canvas_selection_changed)
        self.humanoid_canvas.slotDoubleClicked.connect(self._on_canvas_double_clicked)
        self.skeleton_canvas.selectionChanged.connect(self._on_canvas_selection_changed)
        self.skeleton_canvas.boneDoubleClicked.connect(self._on_canvas_double_clicked)
        self.detail_list.itemChanged.connect(self._on_detail_item_changed)

        self.highlight_3d_chk.toggled.connect(self._apply_3d_highlight)
        self.replace_but.clicked.connect(self.apply_replace_to_search)
        self.add_but.clicked.connect(self.apply_add_to_search)
        self.select_scene_but.clicked.connect(self.select_bones_in_maya)
        self.clear_but.clicked.connect(self.clear_selection)
        self.refresh_but.clicked.connect(lambda: self.refresh_from_editor(refresh_positions=True))

    def _set_side_filter(self, side):
        self._side_filter = side
        self.side_all_but.setChecked(side == "all")
        self.side_l_but.setChecked(side == "L")
        self.side_r_but.setChecked(side == "R")
        self.side_c_but.setChecked(side == "C")
        self._sync_canvases(refresh_positions=False)

    def _set_projection(self, proj):
        self.proj_front_but.setChecked(proj == "front")
        self.proj_side_but.setChecked(proj == "side")
        self.proj_top_but.setChecked(proj == "top")
        self.skeleton_canvas.set_projection(proj)

    def _sync_canvases(self, refresh_positions=False):
        self.humanoid_canvas.set_data(
            self._influences,
            self._weight_stats,
            self._selected_bones,
            side_filter=self._side_filter,
        )
        self.skeleton_canvas.set_data(
            self._influences,
            self._weight_stats,
            self._selected_bones,
            side_filter=self._side_filter,
            refresh_positions=refresh_positions,
        )

    def _rebuild_detail_list(self):
        self._syncing_detail = True
        try:
            self.detail_list.clear()
            max_wt = editor_state.MAXIMUM_WEIGHT
            fmt = editor_state.FLOAT_FORMAT
            for b in sorted(self._selected_bones, key=lambda s: s.split("|")[-1].upper()):
                sn = b.split("|")[-1]
                st = self._weight_stats.get(b)
                if st and st.get("count", 0) > 0:
                    label = "{0}   [Max: {1} / {2}vtx]".format(sn, fmt.format(st["max"] * max_wt), st["count"])
                else:
                    label = sn
                item = QListWidgetItem(label)
                item.setData(Qt.UserRole, b)
                item.setToolTip(b)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked)
                self.detail_list.addItem(item)
        finally:
            self._syncing_detail = False

    def _on_detail_item_changed(self, item):
        if self._syncing_detail:
            return
        bone_path = item.data(Qt.UserRole)
        if not bone_path:
            return
        if item.checkState() == Qt.Checked:
            self._selected_bones.add(bone_path)
        else:
            self._selected_bones.discard(bone_path)
        self._sync_canvases(refresh_positions=False)
        self._apply_3d_highlight()
        if self.auto_apply_chk.isChecked():
            self.apply_replace_to_search()

    def _on_canvas_selection_changed(self, bone_paths):
        self._selected_bones = set(bone_paths or [])
        self._sync_canvases(refresh_positions=False)
        self._rebuild_detail_list()
        self._apply_3d_highlight()
        if self.auto_apply_chk.isChecked():
            self.apply_replace_to_search()

    def _on_canvas_double_clicked(self, bone_paths):
        self._selected_bones = set(bone_paths or [])
        self._sync_canvases(refresh_positions=False)
        self._rebuild_detail_list()
        self._apply_3d_highlight()
        self.apply_replace_to_search()

    def _format_tokens(self):
        short_names = sorted(set(b.split("|")[-1] for b in self._selected_bones), key=lambda s: s.upper())
        if self.exact_chk.isChecked():
            return ["=" + name for name in short_names]
        return short_names

    def apply_replace_to_search(self):
        if self.editor is not None and hasattr(self.editor, "set_joint_names_to_search"):
            self.editor.set_joint_names_to_search(self._format_tokens())

    def apply_add_to_search(self):
        tokens = self._format_tokens()
        if tokens and self.editor is not None and hasattr(self.editor, "append_joint_names_to_search"):
            self.editor.append_joint_names_to_search(tokens)

    def select_bones_in_maya(self):
        existing = [b for b in sorted(self._selected_bones) if cmds.objExists(b)]
        if existing:
            cmds.select(existing, replace=True)

    def clear_selection(self):
        self._selected_bones.clear()
        self._sync_canvases(refresh_positions=False)
        self._rebuild_detail_list()
        self._apply_3d_highlight()
        if self.auto_apply_chk.isChecked():
            self.apply_replace_to_search()

    def _apply_3d_highlight(self, *args):
        if self.highlight_3d_chk.isChecked() and self._selected_bones:
            joint_display_helper.set_picker_highlight_joints(
                self._selected_bones,
                window=self.editor,
                maya_ver=MAYA_VER,
            )
        else:
            joint_display_helper.clear_picker_highlight_joints(
                window=self.editor,
                maya_ver=MAYA_VER,
            )

    def refresh_from_editor(self, refresh_positions=False):
        """メインウィンドウの最新インフルエンス・ウェイト統計からピッカー表示を更新する。"""
        if self.editor is None or getattr(self.editor, "closed_flag", False):
            return
        influences = self.editor._collect_bound_influences() if hasattr(self.editor, "_collect_bound_influences") else []
        weight_stats = self.editor.get_influence_weight_stats() if hasattr(self.editor, "get_influence_weight_stats") else {}
        self._influences = list(influences or [])
        self._weight_stats = weight_stats or {}
        valid_set = set(self._influences)
        self._selected_bones = self._selected_bones & valid_set
        self._sync_canvases(refresh_positions=refresh_positions)
        self._rebuild_detail_list()

    def closeEvent(self, event):
        joint_display_helper.clear_picker_highlight_joints(
            window=self.editor,
            maya_ver=MAYA_VER,
        )
        if self.editor is not None and getattr(self.editor, "bone_picker_window", None) is self:
            self.editor.bone_picker_window = None
        super(BonePickerWindow, self).closeEvent(event)

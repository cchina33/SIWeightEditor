# -*- coding: utf-8 -*-
"""SIWeightEditor Improve のビューポート連動＆ヘッダー操作 Mixin。"""

import copy
import fnmatch
import re
from collections import defaultdict

from maya import cmds

from ..maya_version import MAYA_VER
from .. import common
from .. import lang
from .. import qt
from ..viewport import bone_visualizer
from ..viewport import joint_display_helper
from ..tools import bone_picker_window
from ..tools import bone_remap_window
from ..tools import model_edit_window
from ..qt import *
from . import state
from .state import debug_log, timer
from .widgets import JointSearchDialog, TableModel, set_table_header_width

if state.PYTHON_VER >= 3:
    round = common.round_half_up


class EditorViewportSyncMixin(object):
    """ビューポート強調・ビジュアライザ・ヘッダーボーン操作 Mixin。"""

    joint_tool = 0
    pre_tool = None
    header_selection = None
    pre_comp_mode = None
    target_tool_list = (None, 'scaleSuperContext', 'RotateSuperContext', 'moveSuperContext')

    @timer
    def hilite_vertices(self):
        with qt.suspend_undo():
            self.counter.reset()

            vertices = []
            selected_item = self.sel_model.currentIndex()
            if not selected_item:
                return

            rows = sorted(set([item.row() for item in self.selected_items if item.row() in self.vtx_row_dict]))
            if rows:
                # 高速選択するために頂点番号の連続範囲を vtx[a:b] 形式へ圧縮する
                pre_vid = None
                pre_node = None
                vtx_connection = []
                for r in rows:
                    node = self.vtx_row_dict[r][6]
                    vid = self.vtx_row_dict[r][0]
                    if pre_node is None:
                        pre_node = node
                        pre_vid = vid
                        vtx_connection = [vid]
                        continue
                    if pre_node == node and pre_vid == vid - 1:
                        pre_vid = vid
                        vtx_connection.append(vid)
                        continue
                    vertices.append('{0}.vtx[{1}:{2}]'.format(pre_node, vtx_connection[0], vtx_connection[-1]))
                    pre_node = node
                    pre_vid = vid
                    vtx_connection = [vid]
                if pre_node is not None and vtx_connection:
                    vertices.append('{0}.vtx[{1}:{2}]'.format(pre_node, vtx_connection[0], vtx_connection[-1]))

            self.counter.count(string='get cell vtx :')

            orig_sel = self.original_selection or []
            def _do_hilite_select():
                if not vertices:
                    if orig_sel:
                        cmds.select(orig_sel, r=True)
                else:
                    if cmds.selectMode(q=True, o=True):
                        cmds.select(vertices + orig_sel, r=True)
                    else:
                        cmds.select(vertices, r=True)
            self._run_internal_selection(_do_hilite_select)

            self.counter.count(string='select vtx :')
            self.counter.lap_print(print_flag=state.COUNTER_PRINT)

    def reset_hilite(self, force_reset=False):
        with qt.suspend_undo():
            if not self.highlite_but.isChecked() or force_reset:
                def _do_reset_select():
                    cmds.select(cl=True)
                    if self.original_selection:
                        cmds.select(self.original_selection, r=True)
                self._run_internal_selection(_do_reset_select)
            else:
                self.cell_changed(self.selected_items, None)

    def hilite_joints(self):
        """Joint Hilite を最新状態へ更新する。"""
        joint_display_helper.update_joint_hilite(self, maya_ver=MAYA_VER)

    def reset_joint_hl(self):
        """Joint Hilite ボタンの ON/OFF に応じてボーン色を更新または復元する（Remap ハイライトは維持）。"""
        self.joint_hilite = self.joint_hl_but.isChecked()
        joint_display_helper.update_joint_hilite(self, maya_ver=MAYA_VER)

    def disable_joint_override(self):
        """退避していた元のジョイントカラー設定をすべて復元する。"""
        joint_display_helper.restore_joint_colors(keep_remap=True)

    def _set_joint_hilite_mode(self, mode):
        """Joint Hilite の表示モードを切り替える。"""
        self.joint_hilite_mode = mode
        if self.joint_hl_but.isChecked():
            joint_display_helper.update_joint_hilite(self, maya_ver=MAYA_VER)

    def pop_joint_hilite_menu(self):
        """Joint Hilite ボタン右クリック時のモード切替メニューを表示する。"""
        menu = QMenu(self)
        mode_group = QActionGroup(menu)
        mode_group.setExclusive(True)
        current_mode = getattr(self, 'joint_hilite_mode', 'heatmap')

        heat_act = menu.addAction(
            lang.Lang(en='Mode: Vertex Weight Heatmap', ja=u'モード：頂点ウェイト・ヒートマップ').output()
        )
        heat_act.setCheckable(True)
        heat_act.setChecked(current_mode != 'selected')
        heat_act.triggered.connect(lambda: self._set_joint_hilite_mode('heatmap'))
        mode_group.addAction(heat_act)

        sel_act = menu.addAction(
            lang.Lang(en='Mode: Selected Column Only', ja=u'モード：選択列のボーンのみ強調').output()
        )
        sel_act.setCheckable(True)
        sel_act.setChecked(current_mode == 'selected')
        sel_act.triggered.connect(lambda: self._set_joint_hilite_mode('selected'))
        mode_group.addAction(sel_act)

        exec_func = getattr(menu, 'exec_', None) or getattr(menu, 'exec')
        exec_func(QCursor.pos())

    def restore_used_joint_visibility(self):
        """退避していたジョイントの drawStyle 設定をすべて復元する。"""
        joint_display_helper.restore_used_joints()

    def update_used_joint_visibility(self):
        """Used Joints（.drawStyle ピンポイント表示）を最新状態へ更新する。"""
        self.used_joints = self.used_joint_vis_but.isChecked()
        joint_display_helper.update_used_joints(self)

    def _set_used_joints_mode(self, mode):
        """Used Joints の表示範囲モードを切り替える。"""
        self.used_joints_mode = mode
        if self.used_joint_vis_but.isChecked():
            joint_display_helper.update_used_joints(self)

    def pop_used_joints_menu(self):
        """Used Joints ボタン右クリック時の表示範囲切替メニューを表示する。"""
        menu = QMenu(self)
        mode_group = QActionGroup(menu)
        mode_group.setExclusive(True)
        current_mode = getattr(self, 'used_joints_mode', 'exact')

        exact_act = menu.addAction(
            lang.Lang(en='Show: Used Bones Only', ja=u'表示範囲：使用ボーンのみ').output()
        )
        exact_act.setCheckable(True)
        exact_act.setChecked(current_mode != 'with_children')
        exact_act.triggered.connect(lambda: self._set_used_joints_mode('exact'))
        mode_group.addAction(exact_act)

        child_act = menu.addAction(
            lang.Lang(en='Show: Keep Bone Shape (+Direct Children)', ja=u'表示範囲：骨形状維持（直下の子1階層を含む）').output()
        )
        child_act.setCheckable(True)
        child_act.setChecked(current_mode == 'with_children')
        child_act.triggered.connect(lambda: self._set_used_joints_mode('with_children'))
        mode_group.addAction(child_act)

        exec_func = getattr(menu, 'exec_', None) or getattr(menu, 'exec')
        exec_func(QCursor.pos())

    def toggle_bone_visualizer(self):
        """3D ビューポート上のウェイトボーン視覚化の ON/OFF を切り替える。"""
        self.bone_vis = self.bone_vis_but.isChecked()
        self.update_bone_visualizer()

    def _append_bone_vis_name_toggle_action(self, menu, with_prefix=False):
        """Bone Vis のボーン名表示／非表示およびラベル位置切替項目をメニューへ追加する。"""
        labels_enabled = bool(getattr(self, 'bone_vis_labels', True))
        if with_prefix:
            label = lang.Lang(
                en='Bone Vis: Show Bone Names (Off: Weight Only)',
                ja=u'Bone Vis: ボーン名を表示（オフでウェイト値のみ）',
            ).output()
        else:
            label = lang.Lang(
                en='Show Bone Names (Off: Weight Only)',
                ja=u'ボーン名を表示（オフでウェイト値のみ）',
            ).output()
        names_act = menu.addAction(label)
        names_act.setCheckable(True)
        names_act.setChecked(getattr(self, 'bone_vis_names', True))
        names_act.setEnabled(labels_enabled)
        names_act.triggered.connect(lambda checked: self._set_bone_vis_option('bone_vis_names', checked))

        pos_group = QActionGroup(menu)
        pos_group.setExclusive(True)
        cur_pos = getattr(self, 'bone_vis_label_pos', 'bone')
        if with_prefix:
            bone_txt = lang.Lang(en='Bone Vis: Label at Bone Root', ja=u'Bone Vis: ラベル位置＝ボーンの根元').output()
            vtx_txt = lang.Lang(en='Bone Vis: Label near Vertex', ja=u'Bone Vis: ラベル位置＝頂点の近く').output()
        else:
            bone_txt = lang.Lang(en='Label Position: Bone Root', ja=u'ラベル位置：ボーンの根元').output()
            vtx_txt = lang.Lang(en='Label Position: Near Vertex', ja=u'ラベル位置：頂点の近く').output()

        bone_pos_act = menu.addAction(bone_txt)
        bone_pos_act.setCheckable(True)
        bone_pos_act.setChecked(cur_pos != 'vertex')
        bone_pos_act.setEnabled(labels_enabled)
        bone_pos_act.triggered.connect(lambda: self._set_bone_vis_option('bone_vis_label_pos', 'bone'))
        pos_group.addAction(bone_pos_act)

        vtx_pos_act = menu.addAction(vtx_txt)
        vtx_pos_act.setCheckable(True)
        vtx_pos_act.setChecked(cur_pos == 'vertex')
        vtx_pos_act.setEnabled(labels_enabled)
        vtx_pos_act.triggered.connect(lambda: self._set_bone_vis_option('bone_vis_label_pos', 'vertex'))
        pos_group.addAction(vtx_pos_act)
        return names_act

    def _set_bone_vis_option(self, key, value):
        """ボーン視覚化の表示オプションを更新し、設定を保存して即座に再描画する。"""
        setattr(self, key, value)
        bone_visualizer.set_options(
            show_lines=getattr(self, 'bone_vis_lines', True),
            show_labels=getattr(self, 'bone_vis_labels', True),
            show_bone_names=getattr(self, 'bone_vis_names', True),
            label_position=getattr(self, 'bone_vis_label_pos', 'bone'),
            dashed_tiny=getattr(self, 'bone_vis_dashed_tiny', True),
            aggregate_mode=getattr(self, 'bone_vis_mode', 'avg'),
            show_child_bones=getattr(self, 'show_child_bones', False),
            child_bone_count=getattr(self, 'child_bone_count', 1),
        )
        if hasattr(self, '_save_ui_prefs_now'):
            self._save_ui_prefs_now()
        self.update_bone_visualizer()

    def pop_bone_vis_menu(self):
        """Bone Vis ボタン右クリック時のオプションメニューを表示する。"""
        menu = QMenu(self)

        lines_act = menu.addAction(lang.Lang(en='Show Lines', ja=u'接続ラインを表示').output())
        lines_act.setCheckable(True)
        lines_act.setChecked(getattr(self, 'bone_vis_lines', True))
        lines_act.triggered.connect(lambda checked: self._set_bone_vis_option('bone_vis_lines', checked))

        labels_act = menu.addAction(lang.Lang(en='Show Labels', ja=u'ボーン名・ウェイト値ラベルを表示').output())
        labels_act.setCheckable(True)
        labels_act.setChecked(getattr(self, 'bone_vis_labels', True))
        labels_act.triggered.connect(lambda checked: self._set_bone_vis_option('bone_vis_labels', checked))

        self._append_bone_vis_name_toggle_action(menu, with_prefix=False)

        tiny_act = menu.addAction(lang.Lang(en='Dashed Tiny Weights (<5%)', ja=u'微小ウェイト（5%未満）を破線で強調').output())
        tiny_act.setCheckable(True)
        tiny_act.setChecked(getattr(self, 'bone_vis_dashed_tiny', True))
        tiny_act.triggered.connect(lambda checked: self._set_bone_vis_option('bone_vis_dashed_tiny', checked))

        menu.addSeparator()

        mode_group = QActionGroup(menu)
        mode_group.setExclusive(True)
        current_mode = getattr(self, 'bone_vis_mode', 'avg')

        avg_act = menu.addAction(lang.Lang(en='Multi-Vertex Mode: Average', ja=u'複数頂点時：平均ウェイト').output())
        avg_act.setCheckable(True)
        avg_act.setChecked(current_mode != 'max')
        avg_act.triggered.connect(lambda: self._set_bone_vis_option('bone_vis_mode', 'avg'))
        mode_group.addAction(avg_act)

        max_act = menu.addAction(lang.Lang(en='Multi-Vertex Mode: Max', ja=u'複数頂点時：最大ウェイト').output())
        max_act.setCheckable(True)
        max_act.setChecked(current_mode == 'max')
        max_act.triggered.connect(lambda: self._set_bone_vis_option('bone_vis_mode', 'max'))
        mode_group.addAction(max_act)

        exec_func = getattr(menu, 'exec_', None) or getattr(menu, 'exec')
        exec_func(QCursor.pos())

    def update_bone_visualizer(self, clear=False):
        """現在の頂点選択・セル選択・ウェイト値をもとに 3D ボーン視覚化を更新する。"""
        if not hasattr(self, 'bone_vis_but'):
            return
        if clear:
            bone_visualizer.clear_state(delete_node=not self.bone_vis_but.isChecked())
            return
        bone_visualizer.set_options(
            show_lines=getattr(self, 'bone_vis_lines', True),
            show_labels=getattr(self, 'bone_vis_labels', True),
            show_bone_names=getattr(self, 'bone_vis_names', True),
            label_position=getattr(self, 'bone_vis_label_pos', 'bone'),
            dashed_tiny=getattr(self, 'bone_vis_dashed_tiny', True),
            aggregate_mode=getattr(self, 'bone_vis_mode', 'avg'),
            show_child_bones=getattr(self, 'show_child_bones', False),
            child_bone_count=getattr(self, 'child_bone_count', 1),
        )
        bone_visualizer.update_from_window(
            self,
            max_weight=state.MAXIMUM_WEIGHT,
            decimals=state.FLOAT_DECIMALS,
        )

    def open_bone_remap_window(self):
        """ボーン付け替え（ウェイト移動）専用ウィンドウを開く。"""
        win = getattr(self, 'bone_remap_window', None)
        if win is not None:
            try:
                if win.isVisible():
                    win.refresh_from_editor(max_weight=state.MAXIMUM_WEIGHT, decimals=state.FLOAT_DECIMALS)
                    win.raise_()
                    win.activateWindow()
                    return
            except Exception:
                self.bone_remap_window = None

        self.bone_remap_window = bone_remap_window.BoneRemapWindow(self)
        self.bone_remap_window.refresh_from_editor(max_weight=state.MAXIMUM_WEIGHT, decimals=state.FLOAT_DECIMALS)
        self.bone_remap_window.show()
        self.bone_remap_window.raise_()
        self.bone_remap_window.activateWindow()

    def update_bone_remap_window(self):
        """ボーン付け替えウィンドウが開いている場合に表示をリアルタイム更新する。"""
        win = getattr(self, 'bone_remap_window', None)
        if win is None:
            return
        try:
            if win.isVisible():
                win.refresh_from_editor(max_weight=state.MAXIMUM_WEIGHT, decimals=state.FLOAT_DECIMALS)
        except Exception:
            self.bone_remap_window = None

    def open_model_edit_window(self):
        """簡易モデリング修正（ウェイト保護・補間復元）ウィンドウを開く。"""
        win = model_edit_window.get_active_model_edit_window() or getattr(self, 'model_edit_window', None)
        if win is not None:
            try:
                is_alive = (not hasattr(qt, 'shiboken')) or qt.shiboken.isValid(win)
                if is_alive and (not getattr(win, '_closed_flag', False)):
                    win.editor = self
                    self.model_edit_window = win
                    win.reload_record_list()
                    if hasattr(win, 'reload_pose_record_list'):
                        win.reload_pose_record_list()
                    ws_ctrl = getattr(win, 'WORKSPACE_CONTROL_NAME', '')
                    if getattr(win, '_is_workspace_docked', False) and ws_ctrl and cmds.workspaceControl(ws_ctrl, exists=True):
                        cmds.workspaceControl(ws_ctrl, edit=True, restore=True)
                    else:
                        win.show()
                    win.raise_()
                    win.activateWindow()
                    return
            except Exception:
                self.model_edit_window = None

        splash = None
        try:
            splash_cls = getattr(model_edit_window, 'ToolboxStartupSplash', None)
            if splash_cls is not None:
                splash = splash_cls(parent=self)
                splash.open_splash(
                    lang.Lang(
                        en='Loading toolbox modules...',
                        ja=u'モジュールを読み込み中...',
                    ).output()
                )
                splash.update_step(0.08)
        except Exception:
            splash = None

        try:
            try:
                try:
                    from importlib import reload as _reload
                except ImportError:
                    from imp import reload as _reload
                _reload(model_edit_window)
            except Exception:
                pass

            if splash is not None:
                splash.update_step(
                    0.18,
                    lang.Lang(
                        en='Initializing toolbox window...',
                        ja=u'ウィンドウを準備中...',
                    ).output(),
                )

            self.model_edit_window = model_edit_window.show_model_edit_window(
                editor_window=self,
                startup_splash=splash,
            )
        finally:
            if splash is not None:
                try:
                    splash.finish_and_close()
                except Exception:
                    pass

    def change_joint_tool_mode(self, id):
        self.joint_tool = id

    def _select_influence_in_viewport(self, influence):
        """指定インフルエンスをビューポートで選択し、設定されたマニピュレータへ切り替える。"""
        if not influence or not cmds.objExists(influence):
            return
        with qt.suspend_undo():
            self.pre_tool = cmds.currentCtx()  # ツールを復旧するために取得
            self.header_selection = list(self.original_selection) if self.original_selection else []
            self.pre_comp_mode = cmds.selectMode(q=True, co=True)
            def _do_inf_select():
                cmds.select(influence)
                if self.target_tool_list[self.joint_tool]:
                    cmds.setToolTo(self.target_tool_list[self.joint_tool])
            self._run_internal_selection(_do_inf_select)

    def _select_opposite_joint_from_header(self, influence):
        """ヘッダー対象ボーンの反対側（L⇔R）ジョイントを探してビューポートで選択する。"""
        from ..tools import rig_cleanup_helper
        candidates = rig_cleanup_helper.build_opposite_joint_name_candidates(influence) or []
        short_orig = influence.split('|')[-1]
        for cand in candidates:
            if not cand or cand == short_orig:
                continue
            found = cmds.ls(cand, type='joint', long=True) or []
            if found:
                self._select_influence_in_viewport(found[0])
                return
        self.set_message(
            msg=lang.Lang(
                en='- Opposite joint not found for : {0} -',
                ja=u'- 反対側ジョイントが見つかりませんでした : {0} -',
            ).output().format(short_orig),
            error=True,
        )

    def pop_header_bone_menu(self, column):
        """ボーン名ヘッダーの Shift / Ctrl 右クリック時にボーン名コピー・ロック操作メニューを表示する。"""
        all_infs = getattr(self, 'all_influences', None) or []
        if column < 0 or column >= len(all_infs):
            return
        influence = all_infs[column]
        short_name = influence.split('|')[-1]

        menu = QMenu(self)
        copy_act = menu.addAction(
            lang.Lang(
                en='Copy Bone Name ({0})',
                ja=u'ボーン名をコピー ({0})',
            ).output().format(short_name)
        )
        copy_act.triggered.connect(
            lambda _=False, jp=influence: self.copy_bone_names_to_clipboard([jp], full_path=False)
        )

        # 複数列が選択中なら選択ボーン名の一括コピーも提供する
        sel_infs = []
        seen_cols = set()
        for item in (getattr(self, 'selected_items', None) or []):
            col = item.column()
            if col not in seen_cols and 0 <= col < len(all_infs):
                seen_cols.add(col)
                sel_infs.append(all_infs[col])
        if len(sel_infs) > 1:
            copy_all_act = menu.addAction(
                lang.Lang(
                    en='Copy All Selected Bone Names ({0})',
                    ja=u'選択中のボーン名をすべてコピー ({0}本)',
                ).output().format(len(sel_infs))
            )
            copy_all_act.triggered.connect(
                lambda _=False, jps=list(sel_infs): self.copy_bone_names_to_clipboard(jps, full_path=False)
            )

        copy_path_act = menu.addAction(
            lang.Lang(
                en='Copy Bone Full Path',
                ja=u'ボーンのフルパスをコピー',
            ).output()
        )
        copy_path_act.triggered.connect(
            lambda _=False, jp=influence: self.copy_bone_names_to_clipboard([jp], full_path=True)
        )

        menu.addSeparator()
        sel_act = menu.addAction(
            lang.Lang(
                en='Select Joint ({0})',
                ja=u'ジョイントを選択 ({0})',
            ).output().format(short_name)
        )
        sel_act.triggered.connect(lambda _=False, jp=influence: self._select_influence_in_viewport(jp))

        opp_act = menu.addAction(
            lang.Lang(
                en='Select Opposite Joint (L<->R)',
                ja=u'反対側ジョイントを選択 (L⇔R)',
            ).output()
        )
        opp_act.triggered.connect(lambda _=False, jp=influence: self._select_opposite_joint_from_header(jp))

        menu.addSeparator()
        solo_act = menu.addAction(
            lang.Lang(
                en='Solo Lock (Lock All Except This Column)',
                ja=u'Solo Lock（この列以外をすべてロック）',
            ).output()
        )
        solo_act.triggered.connect(lambda _=False, col=column: self.solo_lock_column(col))

        lock_col_act = menu.addAction(
            lang.Lang(
                en='Lock Column Cells',
                ja=u'この列をすべてロック',
            ).output()
        )
        lock_col_act.triggered.connect(
            lambda _=False, col=column: self._toggle_column_lock_explicit(col, add=True)
        )

        unlock_col_act = menu.addAction(
            lang.Lang(
                en='Unlock Column Cells',
                ja=u'この列のロックを解除',
            ).output()
        )
        unlock_col_act.triggered.connect(
            lambda _=False, col=column: self._toggle_column_lock_explicit(col, add=False)
        )

        unlock_all_act = menu.addAction(
            lang.Lang(
                en='Unlock All Cells in Table',
                ja=u'表示中の全セルをロック解除',
            ).output()
        )
        unlock_all_act.triggered.connect(self.clear_lock_weight)

        menu.addSeparator()
        self._append_bone_vis_name_toggle_action(menu, with_prefix=True)

        exec_func = getattr(menu, 'exec_', None) or getattr(menu, 'exec')
        exec_func(QCursor.pos())

    def _toggle_column_lock_explicit(self, column, add=True):
        """指定列の全セルを一括でロックまたはアンロックする。"""
        rows = sorted(getattr(self, 'all_editable_rows', set()))
        if not rows:
            return
        indexes = [[r, column] for r in rows]
        if add:
            self.lock_weight(all_lock=True, section_ids=[column], indexes=indexes)
        else:
            self.unlock_weight(all_lock=True, section_ids=[column], indexes=indexes)
        self.refresh_table_view()

    def select_joint_from_header(self):
        if not getattr(self, 'all_influences', None):
            return
        v_header = self.view_widget.verticalHeader()
        v_header_width = v_header.sizeHint().width()
        pos = self.view_widget.mapFromGlobal(QCursor.pos())
        pos_x = pos.x() - v_header_width - 2  # 誤差補正
        column = self.view_widget.columnAt(pos_x)
        if column < 0 or column >= len(self.all_influences):
            return
        shift_mod = qt.check_key_modifiers(Qt.ShiftModifier)
        ctrl_mod = qt.check_key_modifiers(Qt.ControlModifier)
        if shift_mod or ctrl_mod:
            self.pop_header_bone_menu(column)
            return
        influence = self.all_influences[column]
        self._select_influence_in_viewport(influence)

    def select_vertex_from_cells(self):
        rows = list(set([item.row() for item in self.selected_items if item.row() in self.vtx_row_dict]))
        vertices = [self.vtx_row_dict[r][5] for r in rows]
        if vertices:
            with qt.undo_chunk('SIWE_SelectVertexFromCells'):
                cmds.selectMode(co=True)
                cmds.select(vertices, r=True)

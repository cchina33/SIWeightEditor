# -*- coding: utf-8 -*-
"""SIWeightEditor Improve のウェイト編集・計算統合 Mixin。"""

import copy
import itertools
from collections import defaultdict

from maya import cmds
import maya.OpenMaya as om
import maya.api.OpenMaya as om2

from ..maya_version import MAYA_VER
from .. import common
from .. import freeze
from .. import joint_rule_editor
from .. import lang
from .. import qt
from .. import smooth_setting_editor
from .. import weight
from ..qt import *
from . import state
from .state import timer
from .widgets import PopInputBox, set_table_header_width

if state.PYTHON_VER >= 3:
    round = common.round_half_up


try:
    from importlib import reload as _reload
except ImportError:
    from imp import reload as _reload

from . import weight_lock_ops
from . import weight_clipboard_ops
from . import weight_bake_ops

_reload(weight_lock_ops)
_reload(weight_clipboard_ops)
_reload(weight_bake_ops)

from .weight_lock_ops import EditorLockOpsMixin
from .weight_clipboard_ops import EditorClipboardOpsMixin
from .weight_bake_ops import EditorBakeOpsMixin


class EditorWeightOpsMixin(EditorLockOpsMixin, EditorClipboardOpsMixin, EditorBakeOpsMixin):
    """ウェイトの数値計算・スムース・ショートカット・ロック／コピペ／焼き込み統合 Mixin。"""

    numeric_list = ('0', '1', '2', '3', '4', '5', '6', '7', '8', '9', '-', '.')
    static_input_list = (0.0, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0)
    static_input_list_int = (0, 10, 25, 50, 75, 90, 100)
    add_mode = 0
    key_pressed = False
    _applying_spinbox = False
    pre_new_value = 0.0
    selected_items = None
    select_change_flag = True
    from_spinbox = False
    caluc_times = 0
    editing_count = 0
    _in_calc_cell_value = False

    def open_joint_rule_editor(self):
        joint_rule_editor.Option()

    def add_remove_influences(self, mode=''):
        add_remove_inf_list = []
        for id, inf in enumerate(self.all_influences):
            is_active = self.headerView.check_section_is_active(id)
            if is_active:
                add_remove_inf_list.append(inf)

        sel_joints = cmds.ls(sl=True, type='joint', l=True) or []
        add_remove_inf_list = list(set(add_remove_inf_list + sel_joints))

        with qt.undo_chunk('SIWE_AddRemoveInfluences'):
            for node in self.hl_nodes:
                srcSkinCluster = cmds.ls(cmds.listHistory(node) or [], type='skinCluster') or []
                if not srcSkinCluster:
                    continue
                srcSkinCluster = srcSkinCluster[0]
                influences = cmds.skinCluster(srcSkinCluster, q=True, inf=True) or []
                influences = cmds.ls(influences, l=True) or []
                if mode == 'add':
                    sub_influences = list(set(add_remove_inf_list) - set(influences))
                    if sub_influences:
                        cmds.skinCluster(srcSkinCluster, e=True, ai=sub_influences, lw=True, ug=False, wt=0, ps=0)
                elif mode == 'remove':
                    if len(influences) <= 1:
                        continue
                    sub_influences = list(set(add_remove_inf_list) & set(influences))
                    if sub_influences:
                        cmds.skinCluster(srcSkinCluster, e=True, ri=sub_influences)

            if self.original_selection:
                cmds.select(self.original_selection, r=True)
        self.get_set_skin_weight()

    def remove_unused_influences(self):
        with qt.undo_chunk('SIWE_RemoveUnusedInfluences'):
            for node in self.hl_nodes:
                srcSkinCluster = cmds.ls(cmds.listHistory(node) or [], type='skinCluster') or []
                if not srcSkinCluster:
                    continue
                srcSkinCluster = srcSkinCluster[0]
                all_influences = cmds.skinCluster(srcSkinCluster, q=True, inf=True) or []
                weighted_influences = cmds.skinCluster(srcSkinCluster, q=True, wi=True) or []
                sub_influences = list(set(all_influences) - set(weighted_influences))
                if sub_influences and len(sub_influences) < len(all_influences):
                    cmds.skinCluster(srcSkinCluster, e=True, ri=sub_influences)
        self.get_set_skin_weight()

    def freeze(self):
        freeze.freeze()

    def freeze_m(self):
        freeze.main(pop_zero_poly=True)

    def open_smooth_setting_editor(self):
        smooth_setting_editor.Option()

    def hammer_weight(self,  keep_zero=False, blend=False):
        #パラメータ決め打ちでスムースする
        self.weight_smoothing(keep_zero=keep_zero, blend=blend)

    def smooth_weight(self,  keep_zero=False, blend=False):
        save_data = smooth_setting_editor.SubWindow.load_data()
        #print('smooth setting :', save_data)
        sw = save_data['weight_difference']
        swi = save_data['smoothing_iterations']
        omi = save_data['obey_max_inf']
        self.weight_smoothing(keep_zero=keep_zero, sw=sw, swi=swi, omi=omi, blend=blend)

    def _read_current_vertex_weights(self, node, vtx_indices):
        """OpenMaya API 2.0 経由で対象ノードの指定頂点ウェイトを高速取得する。"""
        skin_fn = self.node_skinFn_dict.get(node)
        if skin_fn is None or not vtx_indices:
            return None
        try:
            sel = om2.MSelectionList()
            sel.add(node)
            dag = sel.getDagPath(0)
            shape_dag = None
            if dag.node().hasFn(om2.MFn.kMesh):
                shape_dag = dag
            else:
                shape_count = dag.numberOfShapesDirectlyBelow()
                for idx in range(shape_count):
                    cand = om2.MDagPath(dag)
                    try:
                        cand.extendToShape(idx)
                    except Exception:
                        continue
                    if not cand.node().hasFn(om2.MFn.kMesh):
                        continue
                    if shape_dag is None:
                        shape_dag = cand
                    if not om2.MFnDagNode(cand).isIntermediateObject:
                        shape_dag = cand
                        break
            if shape_dag is None:
                return None

            single_comp = om2.MFnSingleIndexedComponent()
            vtx_comp = single_comp.create(om2.MFn.kMeshVertComponent)
            single_comp.addElements(vtx_indices)
            flat_weights, inf_count = skin_fn.getWeights(shape_dag, vtx_comp)
            if inf_count <= 0:
                return None
            result = {}
            for idx, vid in enumerate(vtx_indices):
                start = idx * inf_count
                result[vid] = [flat_weights[start + c] for c in range(inf_count)]
            return result
        except Exception:
            return None

    def weight_smoothing(self, keep_zero=False, sw=0, swi=5, omi=2, nrm=True, blend=False):
        """選択セル（未選択時は全表示頂点）に対しスムースを実行し、ロック保護とセル選択維持を行う。"""
        # 選択情報を整理
        self.setup_update_row_data()
        if not self.update_rows:
            return

        mesh_vert_dict = defaultdict(lambda: [])
        mesh_row_dict = defaultdict(lambda: [])
        vertex_org_weight_dict = {}
        for row in sorted(self.update_rows):
            if row not in self.vtx_row_dict:
                continue
            node = self.vtx_row_dict[row][6]
            row_vtx = self.vtx_row_dict[row][5]
            mesh_vert_dict[node].append(row_vtx)
            mesh_row_dict[node].append(row)
            vertex_org_weight_dict[row] = self._data[row][:]

        if not mesh_vert_dict:
            return

        # Maya 側のスムース計算のみを Undo 履歴外で実行し、最終結果は焼き込みプラグイン経由で 1 回にまとめる
        with qt.suspend_undo():
            for node, mesh_vertices in mesh_vert_dict.items():
                self.hilite_flag = True
                cmds.select(mesh_vertices, r=True)
                skin_cluster = self.all_skin_clusters[node]
                try:
                    mmi = None
                    if self.keep_mmi_but.isChecked():
                        mmi = cmds.getAttr(skin_cluster + '.maintainMaxInfluences')

                    cmds.skinCluster(skin_cluster, e=True, sw=sw, swi=swi, omi=omi)
                    if nrm:
                        cmds.skinCluster(skin_cluster, e=True, fnw=True)

                    if self.keep_mmi_but.isChecked() and mmi is not None:
                        cmds.setAttr(skin_cluster + '.maintainMaxInfluences', mmi)
                except Exception:
                    pass
            if self.original_selection:
                self.hilite_flag = True
                cmds.select(self.original_selection, r=True)
            else:
                self.hilite_flag = False

        # スムース直後のウェイトを OpenMaya 2.0 で取得し、テーブルモデルを再構築せずに反映する
        ratio = (self.smooth_ratio_box.value() / 100.0) if blend else 1.0
        updated_any = False
        for node, rows in mesh_row_dict.items():
            vtx_indices = [self.vtx_row_dict[r][0] for r in rows]
            smoothed_map = self._read_current_vertex_weights(node, vtx_indices)
            if not smoothed_map:
                continue
            for row in rows:
                vid = self.vtx_row_dict[row][0]
                vtx_name = self.vtx_row_dict[row][5]
                org_weights = vertex_org_weight_dict[row]
                new_weights = smoothed_map.get(vid)
                if new_weights is None or len(new_weights) != len(org_weights):
                    continue

                # ゼロ値維持オプションが有効なら元が 0.0 のインフルエンスを 0.0 に戻す
                if keep_zero:
                    for i, ow in enumerate(org_weights):
                        if ow == 0.0:
                            new_weights[i] = 0.0

                # 適用率ブレンド（右クリック実行時）
                if blend:
                    for i, (ow, nw) in enumerate(zip(org_weights, new_weights)):
                        new_weights[i] = ow * (1.0 - ratio) + nw * ratio

                # ロックされているインフルエンスのウェイトを実行前の元の値へ確実に復元する
                locked_ids = self.vtx_lock_data_dict.get(vtx_name)
                if locked_ids:
                    for locked_idx in locked_ids:
                        if 0 <= locked_idx < len(org_weights):
                            new_weights[locked_idx] = org_weights[locked_idx]

                # 参照中の行データ配列へ書き込み
                target_weights = self._data[row]
                for i, w in enumerate(new_weights):
                    target_weights[i] = w
                updated_any = True

        if not updated_any:
            self.get_set_skin_weight(node_vtx_dict=self.node_vtx_dict)
            return

        # ロック済みセルを保護しつつアンロック済みボーン間で正規化し、焼き込みプラグイン経由で一括反映する
        enforce_flag = -1 if (nrm and not self.no_limit_but.isChecked()) else 0
        self.precalculate_bake_weights(enforce=enforce_flag)

        # スライダー・スピンボックス表示もスムース後の現在値へ同期する（セル選択は維持）
        if getattr(self, 'selected_items', None):
            self.change_add_mode(self.add_mode, change_only=True)
                    
        '''
        #直接ウェイトハンマーのmel呼び出し版
        cmds.undoInfo(swf=False)
        self.hilite_flag = True
        cmds.select(target_vertices, r=True)
        cmds.undoInfo(swf=True)
        
        mel.eval('weightHammerVerts;')
        
        cmds.undoInfo(swf=False)
        self.hilite_flag = True
        cmds.select(current_selection, r=True)
        cmds.undoInfo(swf=True)
        '''

    def handle_table_shortcut(self, action):
        """テーブル上の 1 打鍵・コピペショートカットを実行する。"""
        if action == 'zero':
            if not getattr(self, 'selected_items', None):
                return
            self.apply_static_value(0.0)
        elif action == 'cell_copy':
            self.cell_copy()
        elif action == 'cell_paste':
            self.cell_paste()
        elif action == 'vertex_copy':
            self.vertex_copy()
        elif action == 'vertex_paste':
            self.vertex_paste()

    def direct_cell_input(self, string):
        if not self.sel_model.selectedIndexes():
            return
        # Ctrl / Alt 押下中はショートカットとの競合を防ぐため直接入力小窓を開かない
        if qt.check_key_modifiers(Qt.ControlModifier) or qt.check_key_modifiers(Qt.AltModifier):
            return
        if string in self.numeric_list:
            self.view_widget.ignore_key_input = True#一時的にテーブルへのキー入力無効
            self.input_box = PopInputBox(value=string, 
                                        mode=self.mode_but_group.checkedId(),
                                        direct=True)
            self.input_box.closed.connect(lambda : self.apply_input_box_value(direct=True))

    def setup_update_row_data(self):
        self.update_rows = set()
        if not  self.selected_items:
            self.update_rows = self.all_editable_rows
        else:
            for cell_id in self.selected_items:
                row = cell_id.row()
                self.update_rows.add(row)
        self.row_column_dict = {}
        #行に対するカラムの選択はないことにする
        for row in self.update_rows:
            self.row_column_dict[row] = []

    def enforce_limit_and_normalize(self, force_norm=False):
        if not force_norm:#エンフォース
            limit = self.limit_box.value()
            if limit == 0:
                return
        else:#強制正規化
            limit = -1
        self.setup_update_row_data()#焼きこみ対象の行を設定する
        self.precalculate_bake_weights(enforce=limit)

    def round_off(self):
        id = self.max_value_but_group.checkedId()
        offset =  id * 2
        round_digit = self.round_box.value()+offset
        self.setup_update_row_data()#焼きこみ対象の行を設定する
        self.precalculate_bake_weights(round_digit=round_digit)

    def keep_no_limit_flag(self):
        self.no_limit = self.no_limit_but.isChecked()

    def toggle_no_limit_but_enable(self):
        if self.norm_but.isChecked():
            self.no_limit_but.setDisabled(True)#無効化
            self.no_limit_but.setChecked(False)
            qt.change_button_color(self.no_limit_but, textColor=128, bgColor=68, hiColor=68, hiText=128, hiBg=64, dsColor=160,
                                        mode='button', toggle=False, hover=False, destroy=True, dsWidth=1)
        else:
            self.no_limit_but.setDisabled(False)
            self.no_limit_but.setChecked(self.no_limit)
            qt.change_button_color(self.no_limit_but, textColor=200, bgColor=68, hiColor=120, hiText=200, hiBg=120, dsColor=160,
                                        mode='button', toggle=True, hover=False, destroy=True, dsWidth=1)

    def change_max_decimal_digit(self, id):
        if self.pre_max_id == id:
            return
        self.pre_max_id = id
        offset = (1 - id) * 2
        value = self.digit_box.value()
        if id == 0:
            self.digit_box.setRange(offset , 9)
            self.digit_box.setValue(value + 2 )
            self.round_box.setRange(offset , 9)
            self.round_box.setValue(value + 2 )
        else:
            self.digit_box.setRange(offset , 7)
            self.digit_box.setValue(value- 2 )
            self.round_box.setRange(offset , 7)
            self.round_box.setValue(value- 2 )

    def change_decimal_digits(self):
        state.FLOAT_DECIMALS = self.digit_box.value()
        state.set_float_decimals(state.FLOAT_DECIMALS)
        
        self.weight_input.setDecimals(state.FLOAT_DECIMALS)
        max_slider_val = int(round((10 ** state.FLOAT_DECIMALS) * state.MAXIMUM_WEIGHT))
        if self.add_mode == 0:
            self.weight_input.setRange(0, state.MAXIMUM_WEIGHT)
            self.weight_input_sld.setRange(0, max_slider_val)
        else:
            self.weight_input.setRange(-1 * state.MAXIMUM_WEIGHT, state.MAXIMUM_WEIGHT)
            self.weight_input_sld.setRange(-1 * max_slider_val, max_slider_val)
        
        # テーブルビューでゼロ埋めするためのフォーマットを作っておく
        state.FLOAT_FORMAT = '{:.'+str(state.FLOAT_DECIMALS)+'f}'
        try:
            set_table_header_width(self.view_widget, self.weight_model, add=(state.FLOAT_DECIMALS-2)*7-10)
            self.refresh_table_view()
            if self.add_mode == 0 and getattr(self, 'selected_items', None):
                self.change_add_mode(0, change_only=True)
        except Exception:
            pass

    def change_maximum_weight(self, id):
        if id == 0:
            state.MAXIMUM_WEIGHT = 1.0
            self.max_wt = 1.0
        else:
            state.MAXIMUM_WEIGHT = 100.0
            self.max_wt = 100.0
        state.set_maximum_weight(state.MAXIMUM_WEIGHT)
        max_slider_val = int(round((10 ** state.FLOAT_DECIMALS) * state.MAXIMUM_WEIGHT))
        if self.add_mode == 0:
            self.weight_input.setRange(0, state.MAXIMUM_WEIGHT)
            self.weight_input_sld.setRange(0, max_slider_val)
        else:
            self.weight_input.setRange(-1 * state.MAXIMUM_WEIGHT, state.MAXIMUM_WEIGHT)
            self.weight_input_sld.setRange(-1 * max_slider_val, max_slider_val)
        self.refresh_table_view()
        self.change_static_text()
        if self.add_mode == 0 and getattr(self, 'selected_items', None):
            self.change_add_mode(0, change_only=True)
        self.update_bone_visualizer()
        self.update_bone_remap_window()

    @timer
    def change_limit(self, e):
        state.MAXIMUM_INFLUENCE_COUNT = self.limit_box.value()
        state.set_maximum_influence_count(state.MAXIMUM_INFLUENCE_COUNT)
        self.refresh_table_view()

    def change_limit_box_color(self):
        if self.limit_box.value() == 0:
            qt.change_widget_color(self.limit_box, textColor=42, hitxColor=42, hibgColor=42)
        else:
            qt.change_widget_color(self.limit_box, textColor=200, hitxColor=255)

    def clean_bad_rows(self):
        """不良ウェイト行（Under/Over/Influence 超過）を一括検出し、制限適用と正規化でまとめて修正する。"""
        self.get_set_skin_weight(show_all=True, scan_only=True)
        under_rows = set(self.under_weight_rows) if self.under_wt_but.isChecked() else set()
        over_rows = set(self.over_weight_rows) if self.over_wt_but.isChecked() else set()
        inf_rows = set(self.over_influence_limit_rows) if self.over_inf_but.isChecked() else set()
        rows = under_rows | over_rows | inf_rows
        if not rows:
            self.set_message(
                msg=lang.Lang(
                    en='- No bad vertices found to clean -',
                    ja=u'- 修正対象の不良頂点は見つかりませんでした -',
                ).output(),
                error=False,
            )
            return

        limit_val = self.limit_box.value() if self.over_inf_but.isChecked() else 0
        with qt.undo_chunk('SIWE_CleanBadRows'):
            if inf_rows and limit_val > 0:
                self.update_rows = set(inf_rows)
                self.row_column_dict = {r: [] for r in self.update_rows}
                self.precalculate_bake_weights(enforce=limit_val)
            norm_rows = under_rows | over_rows | inf_rows
            if norm_rows:
                self.update_rows = set(norm_rows)
                self.row_column_dict = {r: [] for r in self.update_rows}
                self.precalculate_bake_weights(enforce=-1)

        self.get_set_skin_weight(cycle=True)
        self.set_message(
            msg=lang.Lang(
                en='- Cleaned {0} bad vertex row(s) -',
                ja=u'- {0} 行の不良頂点ウェイトを一括クリーンしました -',
            ).output().format(len(rows)),
            error=False,
        )

    def get_clicke_item_value(self):
        shift_mod = qt.check_key_modifiers(Qt.ShiftModifier)
        ctrl_mod = qt.check_key_modifiers(Qt.ControlModifier)
        # ヘッダーの幅を取得してカラム位置をオフセットする
        v_header = self.view_widget.verticalHeader()
        v_header_width = v_header.sizeHint().width()
        h_header = self.view_widget.horizontalHeader()
        h_header_height = h_header.sizeHint().height()
        
        pos = self.view_widget.mapFromGlobal(QCursor.pos())
        pos_x = pos.x() - v_header_width - 2  # 誤差補正
        pos_y = pos.y() - h_header_height - 2  # 誤差補正
        row = self.view_widget.rowAt(pos_y)
        column = self.view_widget.columnAt(pos_x)
        if row < 0 or column < 0:
            self.pop_copy_menu(column=column if column >= 0 else None)
            return
        text = self.weight_model.get_data(row=row, column=column)
        if text is None or shift_mod or ctrl_mod:
            self.pop_copy_menu(column=column)
            return
        else:
            text = text*state.MAXIMUM_WEIGHT
        value = float(text)
        self.input_box = PopInputBox(value=value, mode=self.mode_but_group.checkedId())
        self.input_box.menuRequested.connect(lambda _col=column: self.pop_copy_menu(column=_col))
        self.input_box.closed.connect(self.apply_input_box_value)

    def apply_input_box_value(self, direct=True):
        cancelled = bool(getattr(self.input_box, 'was_canceled', False))
        if not cancelled:
            if direct:
                try:
                    self.input_box_value = float(self.input_box.input.text())
                except Exception:
                    cancelled = True
            else:
                self.input_box_value = self.input_box.input.value()
        if not cancelled:
            self.calc_cell_value(from_spinbox=False, from_input_box=True)
        
        # フォーカスを戻してテーブル側のキー入力受付を復旧する
        self.activateWindow()
        self.raise_()
        self.view_widget.setFocus()
        self.weight_input.clearFocus()
        self.view_widget.ignore_key_input = False

    def change_static_text(self, reserve_mod=False):
        if reserve_mod:
            shift_mod = self.shift_isPressed
            ctrl_mod = self.ctrl_isPressed
        else:
            shift_mod = qt.check_key_modifiers(Qt.ShiftModifier)
            ctrl_mod = qt.check_key_modifiers(Qt.ControlModifier)
        
        if state.MAXIMUM_WEIGHT == 100:
            static_input_list  = self.static_input_list_int
        else:
            static_input_list  = self.static_input_list
        
        if shift_mod:
            static_input_list = map(lambda  x : '+' + str(x), static_input_list)
        elif ctrl_mod:
            static_input_list = map(lambda  x : '-' + str(x), static_input_list)
        else:
            static_input_list = map(lambda  x :  str(x), static_input_list)
            
        for but, text in zip(self.static_input_buttons, static_input_list):
            but.setText(text)

    def apply_static_value(self, value):
        pre_add_mode = self.add_mode
        pre_maximum = state.MAXIMUM_WEIGHT
        state.MAXIMUM_WEIGHT = 1.0
        state.set_maximum_weight(state.MAXIMUM_WEIGHT)
        try:
            shift_mod = qt.check_key_modifiers(Qt.ShiftModifier)
            ctrl_mod = qt.check_key_modifiers(Qt.ControlModifier)

            if shift_mod or ctrl_mod:
                self.add_mode = 1
            else:
                self.add_mode = 0

            if ctrl_mod:
                value *= -1

            self.input_box_value = value
            self.calc_cell_value(from_spinbox=False, from_input_box=True)
        finally:
            self.add_mode = pre_add_mode
            state.MAXIMUM_WEIGHT = pre_maximum
            state.set_maximum_weight(state.MAXIMUM_WEIGHT)
        if self.add_mode == 0 and getattr(self, 'selected_items', None):
            self.change_add_mode(0, change_only=True)
        else:
            self._set_slider_and_spinbox_silent(0.0)

    def change_from_sld(self):
        div_num = 10.0 ** state.FLOAT_DECIMALS
        self.weight_input.blockSignals(True)
        try:
            self.weight_input.setValue(self.weight_input_sld.value() / div_num)
        finally:
            self.weight_input.blockSignals(False)

    def _on_weight_slider_value_changed(self, _value=None):
        """スライダー値変更時の名前付きスロット（PySide6 の lambda 経由クラッシュを防止）。"""
        if getattr(self, 'closed_flag', False):
            return
        self.change_from_sld()
        self.calc_cell_value(from_slider=True)

    def change_from_spinbox(self):
        mul_num = 10.0 ** state.FLOAT_DECIMALS
        self.weight_input_sld.blockSignals(True)
        try:
            self.weight_input_sld.setValue(int(round(self.weight_input.value() * mul_num)))
        finally:
            self.weight_input_sld.blockSignals(False)

    def _set_slider_and_spinbox_silent(self, display_value):
        """シグナルを発火させずに数値ボックスとスライダーの表示値を同期する。"""
        scale = 10 ** state.FLOAT_DECIMALS
        rounded_val = round(display_value, state.FLOAT_DECIMALS)
        self.weight_input.blockSignals(True)
        self.weight_input_sld.blockSignals(True)
        try:
            self.weight_input.setValue(rounded_val)
            self.weight_input_sld.setValue(int(round(rounded_val * scale)))
        finally:
            self.weight_input.blockSignals(False)
            self.weight_input_sld.blockSignals(False)

    def _calc_selected_cells_stat_value(self):
        """選択中セルの有効値から平均または中央値を算出する。"""
        values = []
        for item in self.selected_items:
            sel_value = self.weight_model.get_data(item)
            if sel_value is not None:
                values.append(float(sel_value))
        if not values:
            return None

        if getattr(self, 'slider_stat_mode', 'avg') == 'median':
            values.sort()
            mid = len(values) // 2
            if len(values) % 2 == 1:
                return values[mid]
            return (values[mid - 1] + values[mid]) * 0.5
        return sum(values) / float(len(values))

    def _set_slider_stat_mode(self, mode):
        """複数セル選択時のスライダー基準値モード（平均 / 中央値）を切り替える。"""
        self.slider_stat_mode = mode
        if self.add_mode == 0:
            self.change_add_mode(0, change_only=True)

    def pop_slider_stat_menu(self, *args):
        """複数セル選択時のスライダー基準値（平均 / 中央値）を切り替える右クリックメニュー。"""
        menu = QMenu(self)
        mode_group = QActionGroup(menu)
        mode_group.setExclusive(True)
        current_mode = getattr(self, 'slider_stat_mode', 'avg')

        avg_act = menu.addAction(
            lang.Lang(en='Multi-Cell Slider Value: Average', ja=u'複数セル選択時のスライダー値：平均').output()
        )
        avg_act.setCheckable(True)
        avg_act.setChecked(current_mode != 'median')
        avg_act.triggered.connect(lambda: self._set_slider_stat_mode('avg'))
        mode_group.addAction(avg_act)

        med_act = menu.addAction(
            lang.Lang(en='Multi-Cell Slider Value: Median', ja=u'複数セル選択時のスライダー値：中央値').output()
        )
        med_act.setCheckable(True)
        med_act.setChecked(current_mode == 'median')
        med_act.triggered.connect(lambda: self._set_slider_stat_mode('median'))
        mode_group.addAction(med_act)

        exec_func = getattr(menu, 'exec_', None) or getattr(menu, 'exec')
        exec_func(QCursor.pos())

    def change_add_mode(self, id, change_only=False):
        #モード変更があった場合はレンジを変更する
        if id != self.add_mode:
            max_slider_val = int(round((10 ** state.FLOAT_DECIMALS) * state.MAXIMUM_WEIGHT))
            if id == 0:
                self.weight_input.setRange(0, state.MAXIMUM_WEIGHT)
                self.weight_input.setDecimals(state.FLOAT_DECIMALS)
                self.weight_input_sld.setRange(0, max_slider_val)
            if id == 2 or id == 1:
                self.weight_input.setRange(-1 * state.MAXIMUM_WEIGHT, state.MAXIMUM_WEIGHT)
                self.weight_input.setDecimals(3)
                self.weight_input_sld.setRange(-1 * max_slider_val, max_slider_val)
                self._set_slider_and_spinbox_silent(0.0)
        
        self.add_mode = id
        if id == 0:
            if not self.selected_items:
                self.pre_add_value = 0.0
                self._set_slider_and_spinbox_silent(0.0)
                return
            stat_value = self._calc_selected_cells_stat_value()
            if stat_value is not None:
                self.pre_add_value = 0.0
                self._set_slider_and_spinbox_silent(stat_value * state.MAXIMUM_WEIGHT)
                return
        self.pre_add_value = 0.0
        self._set_slider_and_spinbox_silent(0.0)

    def store_keypress(self, pressed):
        self.key_pressed = bool(pressed)
        self.editing_count = 0

    @timer
    def calc_cell_value(self, from_spinbox=False, from_input_box=False, from_slider=False):
        if getattr(self, '_in_calc_cell_value', False):
            return
        self.from_spinbox = from_spinbox
        wheel_flag = bool(getattr(self.weight_input, 'wheel_flag', False))

        if self.closed_flag:
            return

        # ドラッグ以外のスライダー単発操作（バークリック・矢印キー・ホイール）を検出する
        one_shot_slider = False
        if from_slider and not self.change_flag:
            consume_fn = getattr(self.weight_input_sld, 'consume_one_shot', None)
            if callable(consume_fn):
                one_shot_slider = bool(consume_fn())
            if not one_shot_slider and not wheel_flag:
                self.from_spinbox = False
                return

        if from_spinbox:
            self.from_spinbox = False
            if getattr(self, '_applying_spinbox', False):
                return
            if not self.weight_input.hasFocus() and not wheel_flag and not self.key_pressed:
                return

        if not self.selected_items:
            self.from_spinbox = False
            return

        if from_spinbox:
            self._applying_spinbox = True
            self.key_pressed = False

        self._in_calc_cell_value = True
        try:
            self.counter.reset()
            self.text_value_list = []
            self.locked_cells = self.weight_model.weight_lock_cells

            if state.MAXIMUM_WEIGHT == 100.0 or self.add_mode == 2:
                if not from_input_box:
                    new_value = self.weight_input.value() / 100.0
                else:
                    new_value = self.input_box_value / 100.0
            else:
                if not from_input_box:
                    new_value = self.weight_input.value()
                else:
                    new_value = self.input_box_value

            self.caluc_times += 1
            self.update_rows = set()
            self.row_column_dict = defaultdict(lambda: [])

            is_slider_drag = bool(self.change_flag and from_slider)
            press_start = getattr(self, 'press_start_data', None) if is_slider_drag else None

            if self.add_mode == 0:  # Abs
                new_value = max(0.0, min(new_value, 1.0))
                for cell_id in self.selected_items:
                    row = cell_id.row()
                    column = cell_id.column()
                    if (row, column) in self.locked_cells or row not in self.vtx_row_dict:
                        continue
                    node = self.vtx_row_dict[row][6]
                    inf_id_list = self.node_influence_id_list_dict.get(node)
                    if not inf_id_list or column >= len(inf_id_list):
                        continue
                    local_column = inf_id_list[column]
                    if local_column is None:
                        continue
                    weight_list = self._data[row]
                    weight_list[local_column] = new_value
                    self.update_rows.add(row)
                    self.row_column_dict[row].append(column)
                after_value = new_value
            else:
                # 単発の加算入力で 0 なら変化なしのためスキップする（ドラッグ中は 0 へ戻せるよう計算を通す）
                if not is_slider_drag and new_value == 0.0:
                    return
                for cell_id in self.selected_items:
                    row = cell_id.row()
                    column = cell_id.column()
                    if (row, column) in self.locked_cells or row not in self.vtx_row_dict:
                        continue
                    node = self.vtx_row_dict[row][6]
                    inf_id_list = self.node_influence_id_list_dict.get(node)
                    if not inf_id_list or column >= len(inf_id_list):
                        continue
                    local_column = inf_id_list[column]
                    if local_column is None:
                        continue

                    if press_start is not None and row < len(press_start) and local_column < len(press_start[row]):
                        base_value = press_start[row][local_column]
                    else:
                        base_value = self.weight_model.get_data(row=row, column=column)
                    if base_value is None:
                        continue

                    self.update_rows.add(row)
                    self.row_column_dict[row].append(column)

                    if self.add_mode == 1:  # Add
                        added_value = base_value + new_value
                    elif self.add_mode == 2:  # Add%
                        added_value = base_value * (1.0 + new_value)
                    else:
                        added_value = base_value

                    if not self.no_limit_but.isChecked():
                        if added_value > 1.0:
                            added_value = 1.0
                    if added_value < 0.0:
                        added_value = 0.0

                    weight_list = self._data[row]
                    weight_list[local_column] = added_value

                # ドラッグ中のみ現在オフセットを表示維持し、単発入力時は 0 へ戻す
                if is_slider_drag:
                    self.pre_new_value = new_value
                    after_value = new_value
                else:
                    after_value = 0.0
                    self.pre_new_value = 0.0

            self.counter.count(string='Cell Value Calculation :')

            if not self.update_rows:
                return

            # スライダードラッグ中は Undo キューを汚さない軽量プレビューとして焼き込む
            self.precalculate_bake_weights(realbake=True, ignoreundo=is_slider_drag)

            if is_slider_drag:
                self._slider_drag_modified = True
                self._slider_last_update_rows.update(self.update_rows)

            # シグナル再入を防ぎつつ数値ボックスとスライダーの表示を同期する
            if not is_slider_drag:
                self._set_slider_and_spinbox_silent(after_value * state.MAXIMUM_WEIGHT)

            self.counter.count(string='Refresh UI :')
            self.counter.lap_print(print_flag=state.COUNTER_PRINT, window=self)
        finally:
            self._in_calc_cell_value = False
            if from_spinbox:
                self._applying_spinbox = False

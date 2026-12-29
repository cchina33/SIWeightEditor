# -*- coding: utf-8 -*-
"""SIWeightEditor Improve のウェイトコピー＆ペースト管理 Mixin。"""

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


class EditorClipboardOpsMixin(object):
    """頂点・セルウェイトのコピー／ペーストおよびメニュー制御 Mixin。"""

    move_inf_list = None
    copy_weights_list = None
    copy_influences_list = None
    copy_cell_list = None
    copy_value_list = None
    copy_relative_pos_list = None

    def copy_move_influences(self):
        self.move_inf_list = []
        for id, inf in enumerate(self.all_influences):
            is_active = self.headerView.check_section_is_active(id)
            if is_active:
                self.move_inf_list.append(inf)

    def paste_move_influences(self):
        if not self.move_inf_list:
            return
        self.counter.reset()
        self.update_rows = set()
        self.row_column_dict = defaultdict(lambda : [])
        for cell_id in self.selected_items:
            row = cell_id.row()
            column = cell_id.column() 
            self.update_rows.add(row)
            self.row_column_dict[row].append(column)#行に対応する選択カラムを記録する
        #コピー元インフルエンスのノード毎IDを事前に辞書化する
        self.node_copy_id_dict = {}
        for node in self.hl_nodes:
            influences = self.influences_dict[node]
            copy_id_set = {influences.index(inf) for inf in self.move_inf_list if inf in influences}
            self.node_copy_id_dict[node] = copy_id_set
        
        self.precalculate_bake_weights(move_weight=True)
        self.counter.lap_print(print_flag=state.COUNTER_PRINT, window=self)

    def vertex_copy(self):
        self.copy_vtx_rows = list(set([item.row() for item in self.selected_items]))
        #row = max(rows)
        #vertex = self.vtx_row_dict[row][5]
        #skin_cluster = self.vtx_row_dict[row][1]
        self.copy_weights_list = []
        self.copy_influences_list = []
        for row in self.copy_vtx_rows:
            self.copy_weights_list.append(self._data[row])
            self.copy_influences_list.append(self.vtx_row_dict[row][2])
        #print('copy vertices :', vertex)
        #print('copy nfluences :', self.copy_influences_list)
        #print('copy weights :', self.copy_weights_list)
        #モデルのコピー対象リストを更新
        self.weight_model.copy_vertex_rows = self.copy_vtx_rows
        self.sel_model.clearSelection()
        self.refresh_table_view()
        self.change_static_text()#右クリック時リフレッシュされない対策

    def vertex_paste(self):
        if not self.copy_weights_list or not self.selected_items:
            self.change_static_text()#右クリック時リフレッシュされない対策
            return
        self.update_rows = set()
        self.row_column_dict = defaultdict(lambda : [])
        self.locked_cells = self.weight_model.weight_lock_cells#ロック情報を取得
        rows = [item.row() for item in self.selected_items]
        # 重複排除しつつ元の順序を保持する
        rows = list(dict.fromkeys(r for r in rows if r in self.vtx_row_dict))
        if not rows:
            self.change_static_text()
            return
        target_vtx_names = [self.vtx_row_dict[r][5] for r in rows]
        mesh_list = []
        mesh_inflences_list = []
        
        #メッシュに足りないインフルエンスを追加する
        for row in rows:
            node = self.vtx_row_dict[row][6]
            if node in mesh_list:
                continue
            mesh_list.append(node)
            mesh_inflences_list.append(self.vtx_row_dict[row][2])
        copy_influences  = []
        for influences in self.copy_influences_list:
            if not influences in copy_influences:
                copy_influences.append(influences)
        #コピー元のインフルエンス
        all_copy_influences = []
        for influences in copy_influences:
            all_copy_influences += influences
        all_copy_influences = list(set(all_copy_influences))
        # なければ対象スキンクラスタへ不足インフルエンスを追加し、ウェイト焼き込みと同一チャンクでまとめる
        with qt.undo_chunk('SIWE_VertexPaste'):
            add_inf_flag = False
            for mesh_inflences, node in zip(mesh_inflences_list, mesh_list):
                sub_influences = list(set(all_copy_influences) - set(mesh_inflences))
                if sub_influences:
                    skin_clusters = cmds.ls(
                        cmds.listHistory(node, pruneDagObjects=True) or [],
                        type='skinCluster',
                    ) or []
                    target_skin = skin_clusters[0] if skin_clusters else node
                    add_inf_flag = True
                    cmds.skinCluster(target_skin, e=True, ai=sub_influences, lw=True, ug=False, wt=0, ps=0)
            # 追加が発生したらテーブルを再構築し、頂点名から最新の行番号を取り直す
            if add_inf_flag:
                self.get_set_skin_weight(cycle=True)
                self.weight_model.copy_vertex_rows = self.copy_vtx_rows
                self.weight_model.copy_cell_list = self.copy_cell_list
                vtx_to_row = {
                    data[5]: r for r, data in self.vtx_row_dict.items()
                }
                rows = [vtx_to_row[vn] for vn in target_vtx_names if vn in vtx_to_row]

            # 選択行にペースト
            copy_row_count = len(self.copy_influences_list)
            for i, row in enumerate(rows):
                paste_weights = self._data[row]
                paste_influences = self.vtx_row_dict[row][2]

                copy_id = i % copy_row_count
                copy_influences = self.copy_influences_list[copy_id]
                copy_weights = self.copy_weights_list[copy_id]

                for j, (pw, pinf) in enumerate(zip(paste_weights, paste_influences)):
                    if pinf in copy_influences:
                        try:
                            inf_id = copy_influences.index(pinf)
                            cw = copy_weights[inf_id]
                            paste_weights[j] = cw
                        except Exception:
                            paste_weights[j] = 0.0
                    else:
                        paste_weights[j] = 0.0
                self.update_rows.add(row)

            # ベイク計算に入る
            self.precalculate_bake_weights()
        self.change_static_text()#右クリック時リフレッシュされない対策

    @timer
    def cell_copy(self):
        self.copy_cell_list = self.selected_items
        #print('copy cells :', self.copy_cell_list)
        self.weight_model.copy_cell_list = self.copy_cell_list
        self.sel_model.clearSelection()
        self.refresh_table_view()
        
        #コピーした値をリストにしておく
        self.copy_value_list = []
        self.copy_relative_pos_list = []#開始位置からの相対位置リスト
        
        if not self.copy_cell_list:
            return
            
        pivot_row = self.copy_cell_list[0].row()
        pivot_column = self.copy_cell_list[0].column()
        for cell_id in self.copy_cell_list:
            row = cell_id.row()
            column = cell_id.column() 
            sub_row = row - pivot_row
            sub_column = column - pivot_column
            self.copy_relative_pos_list.append([sub_row, sub_column])
            value = self.weight_model.get_data(row=row, column=column)#もとの値
            self.copy_value_list.append(value)
        #コピー・ペーストのバウンディングサイズ
        min_row = min(self.copy_relative_pos_list, key=lambda x: x[0])[0]
        max_row = max(self.copy_relative_pos_list, key=lambda x: x[0])[0]
        min_column = min(self.copy_relative_pos_list, key=lambda x: x[1])[1]
        max_column = max(self.copy_relative_pos_list, key=lambda x: x[1])[1]
        self.cell_row_length = max_row - min_row + 1
        self.cell_column_length = max_column - min_column + 1
        #print('length :', self.cell_row_length, self.cell_column_length)
        #print('copied values :', self.copy_value_list)
        self.change_static_text()#右クリック時リフレッシュされない対策

    @timer
    def cell_paste(self):
        self.paste_cell_list = self.selected_items
        if not self.paste_cell_list or not self.copy_value_list:
            self.change_static_text()#右クリック時リフレッシュされない対策
            return
        
        #繰り返し可能回数を判定
        start_cell = self.paste_cell_list[0]
        start_row = start_cell.row()
        start_column = start_cell.column()
        start_pos_list = [[start_row, start_column]]#繰り返しスタートセルのリスト
        ignore_list = self.get_ignore_for_start_pos(start_row, start_column, self.cell_row_length, self.cell_column_length )
        for cell_id in self.paste_cell_list[1:]:
            row = cell_id.row()
            column = cell_id.column() 
            index = [row, column]
            if index in ignore_list:
                continue
            start_pos_list.append(index)
            ignore_list += self.get_ignore_for_start_pos(row, column, self.cell_row_length, self.cell_column_length )
        
        #開始位置を基準にペースト処理
        self.update_rows = set()
        self.row_column_dict = defaultdict(lambda : [])
        self.locked_cells = self.weight_model.weight_lock_cells#ロック情報を取得
        for [start_row, start_column] in start_pos_list:
            for value, pos in zip(self.copy_value_list,  self.copy_relative_pos_list):
                #新規行列位置
                row = start_row + pos[0]
                column = start_column + pos[1]
                #ロックされてたらスキップ
                if (row, column) in self.locked_cells:
                    continue
                try:
                #参照リストを直接書き換える
                    weight_list = self._data[row]
                    node = self.vtx_row_dict[row][6]
                    inf_id_list = self.node_influence_id_list_dict[node]
                    local_column = inf_id_list[column]#空白セルを考慮したローカルカラム取得
                    weight_list[local_column] = value
                    #焼き込みようリストを更新しておく
                    self.update_rows.add(row)
                    self.row_column_dict[row].append(column)#行に対応する選択カラムを記録する
                except Exception:
                    pass
        #ベイク計算に入る
        self.precalculate_bake_weights()
        self.change_static_text()#右クリック時リフレッシュされない対策

    def get_ignore_for_start_pos(self, row, column, row_length, column_length):
        ignore_list = []
        for add_row, add_column in itertools.product(range(row_length), range(column_length)):
            ignore_list.append([row + add_row, column + add_column])
        return ignore_list

    def weight_copy(self, method='index', engin='maya', saveName='simple.copypaste'):
        selection = cmds.ls(sl=True)
        skin_meshes = common.search_polygon_mesh(selection, serchChildeNode=True)
        if skin_meshes is not None:
            weight.WeightCopyPaste().main(skin_meshes, 
                                            mode = 'copy', 
                                            saveName = saveName, 
                                            engine = engin,
                                            viewmsg = True)

    def weight_paste(self, method='index', threshold=0.2, engin='maya', saveName='simple.copypaste'):
        selection = cmds.ls(sl=True)
        skin_meshes = common.search_polygon_mesh(selection, serchChildeNode=True)
        if skin_meshes is not None:
            weight.WeightCopyPaste().main(skin_meshes, 
                                            mode = 'paste', 
                                            saveName = saveName, 
                                            method = method, 
                                            threshold = threshold,
                                            engine = engin,
                                            viewmsg = True)

    def weight_transfer_copy(self):
        msg = state.WEIGHT_TRANSFER_MULTIPLE.stock_copy_mesh()
        print(msg)
        self.set_message(msg=msg, error=False)

    def weight_transfer_paste(self):
        msg = state.WEIGHT_TRANSFER_MULTIPLE.transfer_weight_multiple()

        def _safe_notify():
            if getattr(self, 'closed_flag', False):
                return
            shiboken_mod = getattr(qt, 'shiboken', None)
            if shiboken_mod is not None and hasattr(shiboken_mod, 'isValid'):
                if not shiboken_mod.isValid(self):
                    return
            self.set_message(msg=msg, error=False)

        cmds.evalDeferred(_safe_notify)

    def copy_bone_names_to_clipboard(self, joint_paths, full_path=False):
        """指定されたボーン名（またはフルパス）をクリップボードへコピーして通知する。"""
        names = []
        seen = set()
        for jp in (joint_paths or []):
            if not jp:
                continue
            val = str(jp) if full_path else str(jp).split('|')[-1]
            if val and val not in seen:
                seen.add(val)
                names.append(val)
        if not names:
            return
        text = '\n'.join(names)
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
        disp = names[0] if len(names) == 1 else '{0} (+{1})'.format(names[0], len(names) - 1)
        msg = lang.Lang(
            en='- Copied Bone Name : {0} -',
            ja=u'- ボーン名をコピーしました : {0} -',
        ).output().format(disp)
        if hasattr(self, 'set_message'):
            self.set_message(msg=msg, error=False)

    def pop_copy_menu(self, column=None):
        copy_menus = QMenu(self)
        action = copy_menus.addAction(
            lang.Lang(en='Copy Vertex Weights', ja=u'頂点ウェイトをコピー').output()
        )
        action.triggered.connect(self.vertex_copy)
        action = copy_menus.addAction(
            lang.Lang(en='Paste Vertex Weights', ja=u'頂点ウェイトをペースト').output()
        )
        action.triggered.connect(self.vertex_paste)
        copy_menus.addSeparator()
        action = copy_menus.addAction(
            lang.Lang(en='Copy Cell Values', ja=u'セルの数値をコピー').output()
        )
        action.triggered.connect(self.cell_copy)
        action = copy_menus.addAction(
            lang.Lang(en='Paste Cell Values', ja=u'セルの数値をペースト').output()
        )
        action.triggered.connect(self.cell_paste)

        all_infs = getattr(self, 'all_influences', None) or []
        clicked_inf = None
        if column is not None and 0 <= column < len(all_infs):
            clicked_inf = all_infs[column]

        sel_infs = []
        seen_cols = set()
        for item in (getattr(self, 'selected_items', None) or []):
            col = item.column()
            if col not in seen_cols and 0 <= col < len(all_infs):
                seen_cols.add(col)
                sel_infs.append(all_infs[col])

        if clicked_inf or sel_infs:
            copy_menus.addSeparator()
            primary_inf = clicked_inf or sel_infs[0]
            primary_short = primary_inf.split('|')[-1]
            copy_one_act = copy_menus.addAction(
                lang.Lang(
                    en='Copy Bone Name ({0})',
                    ja=u'ボーン名をコピー ({0})',
                ).output().format(primary_short)
            )
            copy_one_act.triggered.connect(
                lambda _=False, jp=primary_inf: self.copy_bone_names_to_clipboard([jp], full_path=False)
            )

            if len(sel_infs) > 1:
                copy_all_act = copy_menus.addAction(
                    lang.Lang(
                        en='Copy All Selected Bone Names ({0})',
                        ja=u'選択中のボーン名をすべてコピー ({0}本)',
                    ).output().format(len(sel_infs))
                )
                copy_all_act.triggered.connect(
                    lambda _=False, jps=list(sel_infs): self.copy_bone_names_to_clipboard(jps, full_path=False)
                )

            path_targets = sel_infs if len(sel_infs) > 1 else [primary_inf]
            copy_path_act = copy_menus.addAction(
                lang.Lang(
                    en='Copy Bone Full Path',
                    ja=u'ボーンのフルパスをコピー',
                ).output()
            )
            copy_path_act.triggered.connect(
                lambda _=False, jps=list(path_targets): self.copy_bone_names_to_clipboard(jps, full_path=True)
            )

        if hasattr(self, '_append_bone_vis_name_toggle_action'):
            copy_menus.addSeparator()
            self._append_bone_vis_name_toggle_action(copy_menus, with_prefix=True)

        cursor = QCursor.pos()
        exec_func = getattr(copy_menus, 'exec_', None) or getattr(copy_menus, 'exec')
        exec_func(cursor)

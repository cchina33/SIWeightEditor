# -*- coding: utf-8 -*-
"""SIWeightEditor Improve のウェイトロック管理 Mixin。"""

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


class EditorLockOpsMixin(object):
    """セル単位およびボーン列単位のウェイトロック管理 Mixin。"""

    lock_attr_name = 'SI_Weight_Lock_Data'
    spliter = '-|-'

    @Slot(int)
    def toggle_lock_weight(self,section_id):
        for lock_data in self.weight_lock_data:
            if lock_data[1] == section_id:
                #print('unlock wt')
                self.unlock_weight(all_lock=True, section_ids=[section_id])
                break
        else:
            #print('lock wt')
            self.lock_weight(all_lock=True, section_ids=[section_id])
        self.sel_model.clearSelection()

    def lock_all_vtx_weight(self, section_ids=[], add=True):
        with qt.undo_chunk('SIWE_LockAllVtxWeight'):
            for node in self.hl_nodes:
                skin_cluster = self.all_skin_clusters[node]
                vertices = self.node_vtx_dict[node]
                lock_influences = [self.all_influences[section_id] for section_id in section_ids]
                lock_influences = [inf for inf in lock_influences if inf in self.influences_dict[node]]
                pre_lock_data_dict = self.decode_lock_data(skin_cluster)
                for vtx in vertices:
                    try:
                        pre_lock_influences = pre_lock_data_dict[vtx]
                    except Exception:
                        pre_lock_influences = []
                    if add:
                        after_lock_influences = list(set(pre_lock_influences + lock_influences))
                    else:
                        after_lock_influences = list(set(pre_lock_influences) - set(lock_influences))
                    pre_lock_data_dict[vtx] = after_lock_influences
                new_lock_data_list = self.encode_lock_data(pre_lock_data_dict)
                if not new_lock_data_list:
                    if cmds.attributeQuery(self.lock_attr_name, node=skin_cluster, exists=True):
                        try:
                            cmds.deleteAttr(skin_cluster + '.' + self.lock_attr_name)
                        except Exception as e:
                            print('clear lock error :', skin_cluster, '{}'.format(e))
                else:
                    self._ensure_lock_attr(skin_cluster)
                    cmds.setAttr(
                        skin_cluster + '.' + self.lock_attr_name,
                        type='stringArray',
                        *([len(new_lock_data_list)] + new_lock_data_list)
                    )

    def _is_column_selected(self, index, selected_item):
        """Maya 2022 以降の PySide2/PySide6 と旧バージョン双方で列選択状態を判定する。"""
        if MAYA_VER >= 2022:
            return self.sel_model.columnIntersectsSelection(index)
        return self.sel_model.columnIntersectsSelection(index, selected_item)

    def lock_all_rows(self, lock=True):
        column_count = self.weight_model.columnCount()
        selected_item = self.sel_model.currentIndex()
        new_indexes = []
        section_ids = []
        for index in range(column_count):
            if self._is_column_selected(index, selected_item):
                section_ids.append(index)
                column_indexes = [[row, index] for row in self.all_editable_rows]
                new_indexes += column_indexes
        if not section_ids:
            return
        if lock:
            self.lock_weight(all_lock=True, section_ids=section_ids, indexes=new_indexes)
        else:
            self.unlock_weight(all_lock=True, section_ids=section_ids, indexes=new_indexes)
        self.refresh_table_view()

    def solo_lock_column(self, column):
        """指定列（または選択中の列群）のみロック解除し、それ以外の有効列をすべてロックする。"""
        if not hasattr(self, 'weight_model') or self.weight_model is None:
            return
        col_count = self.weight_model.columnCount()
        if column < 0 or column >= col_count or not self.all_editable_rows:
            return

        keep_cols = {column}
        selected_cols = {
            item.column()
            for item in (getattr(self, 'selected_items', None) or [])
            if 0 <= item.column() < col_count
        }
        if column in selected_cols and len(selected_cols) > 1:
            keep_cols = selected_cols

        lock_cols = [c for c in range(col_count) if c not in keep_cols]
        unlock_cols = sorted(keep_cols)
        rows = sorted(self.all_editable_rows)

        if lock_cols:
            lock_indexes = [[r, c] for r in rows for c in lock_cols]
            self.lock_weight(all_lock=True, section_ids=lock_cols, indexes=lock_indexes)
        if unlock_cols:
            unlock_indexes = [[r, c] for r in rows for c in unlock_cols]
            self.unlock_weight(all_lock=True, section_ids=unlock_cols, indexes=unlock_indexes)

        self.refresh_table_view()
        all_infs = getattr(self, 'all_influences', None) or []
        solo_name = all_infs[column].split('|')[-1] if column < len(all_infs) else str(column)
        if len(unlock_cols) > 1:
            solo_name = u'{0} (+{1})'.format(solo_name, len(unlock_cols) - 1)
        if hasattr(self, 'set_message'):
            self.set_message(
                msg=lang.Lang(
                    en='- Solo Locked all except : {0} -',
                    ja=u'- Solo Lock 適用（解除対象: {0}） -',
                ).output().format(solo_name),
                error=False,
            )

    def unlock_all_rows(self):
        column_count = self.weight_model.columnCount()
        selected_item = self.sel_model.currentIndex()
        new_indexes = []
        section_ids = []
        for index in range(column_count):
            if self._is_column_selected(index, selected_item):
                section_ids.append(index)
                column_indexes = [[row, index] for row in self.all_editable_rows]
                new_indexes += column_indexes
        if not section_ids:
            return
        self.unlock_weight(all_lock=False, section_ids=section_ids, indexes=new_indexes)
        self.refresh_table_view()

    def _resolve_cell_lock_info(self, row, column):
        """行・列からセルロック対象の頂点情報・インフルエンス番号・名前を安全に取得する。"""
        row_data = self.vtx_row_dict.get(row)
        if not row_data:
            return None
        vtx = row_data[0]
        skin_cluster = row_data[1]
        influences = row_data[2]
        vtx_name = row_data[5]
        node = row_data[6]
        node_influence_id_list = self.node_influence_id_list_dict.get(node) or []
        if not (0 <= column < len(node_influence_id_list)):
            return None
        rock_id = node_influence_id_list[column]
        if rock_id is None or not (0 <= rock_id < len(influences)):
            return None
        return (vtx, skin_cluster, vtx_name, rock_id, influences[rock_id])

    @timer
    def lock_weight(self, all_lock=False, section_ids=None, indexes=None):
        self.counter.reset()
        
        skin_vtx_dict = defaultdict(lambda : [])
        vtx_lock_dict = defaultdict(lambda : [])
        target_cells = self.selected_items if not indexes else indexes
        for cell_id in target_cells:
            if not indexes:
                row = cell_id.row()
                column = cell_id.column()
            else:
                row = cell_id[0]
                column = cell_id[1]
            info = self._resolve_cell_lock_info(row, column)
            if info is None:
                continue
            vtx, skin_cluster, vtx_name, rock_id, rock_influence = info

            index = (row, column)
            self.weight_lock_data.add(index)
            self.weight_model.weight_lock_cells.add(index)
            self.vtx_lock_data_dict[vtx_name].add(rock_id)
            
            skin_vtx_dict[skin_cluster] += [vtx]
            vtx_lock_dict[skin_cluster+str(vtx)] += [rock_influence]
            
        self.counter.count(string='lock cell :')
        
        if all_lock:
            self.lock_all_vtx_weight(section_ids=section_ids, add=True)
        else:
            # ロック情報を文字配列としてスキンクラスタのカスタムアトリビュートに単一チャンクで格納する
            with qt.undo_chunk('SIWE_LockWeight'):
                for skin_cluster, vertices in skin_vtx_dict.items():
                    pre_lock_data_dict = self.decode_lock_data(skin_cluster)
                    for vtx in vertices:
                        lock_influences = vtx_lock_dict[skin_cluster + str(vtx)]
                        try:
                            pre_lock_influences = pre_lock_data_dict[vtx]
                            lock_influences = list(set(lock_influences + pre_lock_influences))
                        except Exception:
                            pass
                        pre_lock_data_dict[vtx] = lock_influences
                    new_lock_data_list = self.encode_lock_data(pre_lock_data_dict)
                    self._ensure_lock_attr(skin_cluster)
                    cmds.setAttr(
                        skin_cluster + '.' + self.lock_attr_name,
                        type='stringArray',
                        *([len(new_lock_data_list)] + new_lock_data_list)
                    )
                
        self.counter.count(string='set lock attr to skin_node :')
        self.counter.lap_print(print_flag=state.COUNTER_PRINT)

    @timer
    def unlock_weight(self, all_lock=False, section_ids=None, indexes=None):
        skin_vtx_dict = defaultdict(lambda : [])
        vtx_lock_dict = defaultdict(lambda : [])
        target_cells = self.selected_items if not indexes else indexes
        for cell_id in target_cells:
            if not indexes:
                row = cell_id.row()
                column = cell_id.column()
            else:
                row = cell_id[0]
                column = cell_id[1]
            info = self._resolve_cell_lock_info(row, column)
            if info is None:
                continue
            vtx, skin_cluster, vtx_name, rock_id, rock_influence = info

            index = (row, column)
            self.weight_lock_data.discard(index)
            self.weight_model.weight_lock_cells.discard(index)
            if vtx_name in self.vtx_lock_data_dict:
                self.vtx_lock_data_dict[vtx_name].discard(rock_id)

            skin_vtx_dict[skin_cluster] += [vtx]
            vtx_lock_dict[skin_cluster+str(vtx)] += [rock_influence]
        if all_lock:
            self.lock_all_vtx_weight(section_ids=section_ids, add=False)
        else:
            # ロック情報を文字配列としてスキンクラスタのカスタムアトリビュートに単一チャンクで更新する
            with qt.undo_chunk('SIWE_UnlockWeight'):
                for skin_cluster, vertices in skin_vtx_dict.items():
                    pre_lock_data_dict = self.decode_lock_data(skin_cluster)
                    for vtx in vertices:
                        lock_influences = vtx_lock_dict[skin_cluster + str(vtx)]
                        try:
                            pre_lock_influences = pre_lock_data_dict[vtx]
                            lock_influences = list(set(pre_lock_influences) - set(lock_influences))
                        except Exception:
                            pass
                        pre_lock_data_dict[vtx] = lock_influences
                    new_lock_data_list = self.encode_lock_data(pre_lock_data_dict)
                    if not new_lock_data_list:
                        if cmds.attributeQuery(self.lock_attr_name, node=skin_cluster, exists=True):
                            try:
                                cmds.deleteAttr(skin_cluster + '.' + self.lock_attr_name)
                            except Exception as e:
                                print('clear lock error :', skin_cluster, '{}'.format(e))
                    else:
                        self._ensure_lock_attr(skin_cluster)
                        cmds.setAttr(
                            skin_cluster + '.' + self.lock_attr_name,
                            type='stringArray',
                            *([len(new_lock_data_list)] + new_lock_data_list)
                        )

    def encode_lock_data(self, lock_dict):
        return [str(v) + self.spliter + ','.join(influences) for v, influences in lock_dict.items() if len(influences) != 0]

    def _ensure_lock_attr(self, skin_cluster):
        """書き込み時のみスキンクラスタへロック用カスタムアトリビュートを追加する。"""
        if not cmds.attributeQuery(self.lock_attr_name, node=skin_cluster, exists=True):
            cmds.addAttr(skin_cluster, longName=self.lock_attr_name, dataType='stringArray')

    def decode_lock_data(self, skin_cluster):
        try:
            lock_data_dict = {}
            if not cmds.attributeQuery(self.lock_attr_name, node=skin_cluster, exists=True):
                return lock_data_dict
            lock_list = cmds.getAttr(skin_cluster + '.' + self.lock_attr_name) or []
            for lock_data in lock_list:
                split_lock_data = lock_data.split(self.spliter)
                if len(split_lock_data) < 2:
                    continue
                lock_inf_str = split_lock_data[1]
                if lock_inf_str:
                    lock_data_dict[int(split_lock_data[0])] = lock_inf_str.split(',')
            return lock_data_dict
        except Exception as e:
            print('decode locke data error :', '{}'.format(e))
            return {}

    def clear_lock_weight(self):
        self.vtx_lock_data_dict = defaultdict(lambda: set())
        self.weight_model.weight_lock_cells = set()
        self.weight_lock_data = set()
        self.refresh_table_view()
        with qt.undo_chunk('SIWE_ClearLockWeight'):
            for skin_cluster in self.all_skin_clusters.values():
                if cmds.attributeQuery(self.lock_attr_name, node=skin_cluster, exists=True):
                    try:
                        cmds.deleteAttr(skin_cluster + '.' + self.lock_attr_name)
                    except Exception as e:
                        print('clear lock error :', skin_cluster, '{}'.format(e))

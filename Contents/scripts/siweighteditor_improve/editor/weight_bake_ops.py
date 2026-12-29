# -*- coding: utf-8 -*-
"""SIWeightEditor Improve のスライダー＆焼き込み計算 Mixin。"""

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


class EditorBakeOpsMixin(object):
    """スライダードラッグ制御および OpenMaya/プラグイン一括焼き込み Mixin。"""

    change_flag = False
    press_start_data = None
    _slider_start_node_weights = None
    _slider_drag_modified = False
    _slider_last_update_rows = None

    @timer
    def precalculate_bake_weights(
        self,
        realbake=True,
        ignoreundo=False,
        enforce=0,
        round_digit=None,
        move_weight=False,
        skip_normalize=False,
        org_override_dict=None,
    ):
        # enforce=-1 は強制正規化フラグ扱い
        if round_digit:
            norm_flag = False
        else:
            norm_flag = self.norm_but.isChecked()
        new_data = self.weight_model._data
        if MAYA_VER >= 2016:
            self.bake_node_id_dict = defaultdict(lambda: om2.MIntArray())
            self.bake_node_weight_dict = defaultdict(lambda: om2.MDoubleArray())
            self.bake_node_inf_dict = defaultdict(lambda: om2.MIntArray())
            self.org_node_weight_dict = defaultdict(lambda: om2.MDoubleArray())
        else:
            self.bake_node_id_dict = defaultdict(lambda: om.MIntArray())
            self.bake_node_weight_dict = defaultdict(lambda: om.MDoubleArray())
            self.bake_node_inf_dict = defaultdict(lambda: om.MIntArray())
            self.org_node_weight_dict = defaultdict(lambda: om.MDoubleArray())
        self.undo_node_weight_dict = defaultdict(lambda: [])
        self.redo_node_weight_dict = defaultdict(lambda: [])
        node_weight_list = []
        org_node_weight_list = []
        pre_node = None
        pre_row_inf_id_list = None
        self.update_rows = sorted(list(self.update_rows))
        if not self.update_rows:
            return
        for row in self.update_rows:
            force_norm_flag = False
            bake_weight_flag = True
            row_data = self.vtx_row_dict[row]
            vtx = row_data[0]
            influences = row_data[2]
            all_influences_count = len(influences)
            row_inf_id_list = row_data[4]
            vtx_name = row_data[5]
            node = row_data[6]
            node_influence_id_list = self.node_influence_id_list_dict[node]

            # アンドゥと不正計算防止のために元の値を取得（スライダー確定時は開始前スナップショットを優先）
            if org_override_dict is not None and (node, vtx) in org_override_dict:
                org_weight = list(org_override_dict[(node, vtx)])
            else:
                org_weight = list(self.node_weight_dict[node][vtx])

            new_weight = list(new_data[row])

            # ロックされたセル情報からロックインフルエンスのIDリストを作る
            locked_inf_id_list = self.vtx_lock_data_dict[vtx_name]

            # ウェイト移動を実行
            if move_weight:
                copy_id_set = self.node_copy_id_dict[node]
                locked_inf_id_set = set(locked_inf_id_list)
                move_sum = 0.0
                copy_column_id_set = copy_id_set - locked_inf_id_set
                for id in copy_column_id_set:
                    move_sum += new_weight[id]
                    new_weight[id] = 0.0
                node_influence_id_dict = self.node_influence_id_dict_dict[node]
                selected_inf_ids = [node_influence_id_dict[self.all_influences[column]] for column in self.row_column_dict[row]]
                paste_column_id_set = set(selected_inf_ids) - locked_inf_id_set
                paste_count = len(paste_column_id_set)
                if paste_count:
                    paste_value = move_sum / paste_count
                    for id in paste_column_id_set:
                        new_weight[id] += paste_value

            # エンフォースリミットを実行
            if enforce >= 1:
                lock_sign_count = 0
                if locked_inf_id_list:
                    org_weight_list = new_weight[:]
                    for i in locked_inf_id_list:
                        if new_weight[i]:
                            lock_sign_count += 1
                            new_weight[i] = float('inf')
                if enforce <= lock_sign_count:
                    temp_enforce = lock_sign_count + 1
                else:
                    temp_enforce = enforce
                influence_count = all_influences_count - new_weight.count(0.0)
                if influence_count <= temp_enforce:
                    new_weight = org_weight[:]
                else:
                    enforce_list = sorted([[i, w] for i, w in enumerate(new_weight)], key=lambda x: x[1], reverse=True)
                    enforce_list = [iw if i < temp_enforce else [iw[0], 0.0] for i, iw in enumerate(enforce_list)]
                    new_weight = [iw[1] for iw in sorted(enforce_list, key=lambda x: x[0])]
                    for i in locked_inf_id_list:
                        new_weight[i] = org_weight_list[i]
                    self.row_column_dict[row] = []
                    force_norm_flag = True
            # 桁数丸めを実行
            elif round_digit is not None:
                pre_round_sum = round(sum(new_weight), 10)
                round_weight = list(map(lambda w: round(w, round_digit), new_weight))
                after_round_sum = round(sum(round_weight), 10)
                sub_value = pre_round_sum - after_round_sum
                if sub_value == 0.0:
                    new_weight = round_weight
                else:
                    for i, w in enumerate(round_weight):
                        if w > abs(sub_value):
                            round_weight[i] = round(w + sub_value, round_digit)
                            break
                    new_weight = round_weight
                force_norm_flag = False
                norm_flag = False
            elif enforce == 0:
                force_norm_flag = False
            else:
                force_norm_flag = True

            all_weight_sum = sum(new_weight)
            if all_weight_sum > 1.0 and not self.no_limit_but.isChecked():
                force_norm_flag = True
            elif force_norm_flag is True:
                pass
            else:
                force_norm_flag = False

            # ウェイト正規化処理
            if (norm_flag or force_norm_flag) and not move_weight and not skip_normalize:
                norm_weight = []
                locked_sum = sum([new_weight[i] for i in locked_inf_id_list])
                if locked_sum >= 1.0:
                    for i, w in enumerate(new_weight):
                        if i in locked_inf_id_list:
                            norm_weight.append(w)
                        else:
                            norm_weight.append(0.0)
                else:
                    column_list = self.row_column_dict[row]
                    column_inf_id_list = [
                        node_influence_id_list[i]
                        for i in column_list
                        if 0 <= i < len(node_influence_id_list) and node_influence_id_list[i] is not None
                    ]

                    # スライダ中は値が振り切っても戻せるように選択外の値はプレス直後のコピーを使う
                    if self.change_flag and getattr(self, 'press_start_data', None) and row < len(self.press_start_data):
                        pressed_weight = list(self.press_start_data[row])
                        for inf_id in column_inf_id_list:
                            if 0 <= inf_id < len(pressed_weight):
                                pressed_weight[inf_id] = new_weight[inf_id]
                        new_weight = pressed_weight

                    select_sum = sum([new_weight[i] for i in column_inf_id_list])
                    other_inf_id_list = list(set(row_inf_id_list) - set(column_inf_id_list))
                    other_sum = sum([new_weight[i] for i in other_inf_id_list if i not in locked_inf_id_list])

                    # ロックセル以外の合計が 0.0 の場合は正規化できないので変更前の値に戻す
                    if other_sum + select_sum == 0.0:
                        new_weight = org_weight[:]
                        select_sum = sum([new_weight[i] for i in column_inf_id_list])
                    if select_sum + locked_sum >= 1.0:
                        for i, w in enumerate(new_weight):
                            if i in locked_inf_id_list:
                                norm_weight.append(w)
                            elif i in column_inf_id_list:
                                norm_weight.append(w / select_sum * (1.0 - locked_sum))
                            else:
                                norm_weight.append(0.0)
                    elif select_sum < 1.0:
                        all_sum = select_sum + locked_sum
                        if all_sum >= 1.0 or other_sum == 0.0:
                            if other_sum == select_sum == 0.0:
                                if not enforce:
                                    bake_weight_flag = False
                            other_ratio = 0.0
                            if select_sum != 0.0:
                                ratio = (1.0 - locked_sum) / select_sum
                            else:
                                ratio = 0.0
                        else:
                            new_other_sum = 1.0 - all_sum
                            other_ratio = new_other_sum / other_sum
                            ratio = 1.0
                        for i, w in enumerate(new_weight):
                            if i in locked_inf_id_list:
                                norm_weight.append(w)
                            elif i in column_inf_id_list:
                                norm_weight.append(new_weight[i] * ratio)
                            else:
                                norm_weight.append(new_weight[i] * other_ratio)
                new_weight = norm_weight[:]

            if bake_weight_flag:
                if node != pre_node and pre_node is not None and node_weight_list:
                    self.bake_node_weight_dict[pre_node] += node_weight_list
                    self.org_node_weight_dict[pre_node] += org_node_weight_list
                    if MAYA_VER >= 2016:
                        self.bake_node_inf_dict[pre_node] = om2.MIntArray() + pre_row_inf_id_list
                    else:
                        self.bake_node_inf_dict[pre_node] = om.MIntArray() + pre_row_inf_id_list
                    node_weight_list = []
                    org_node_weight_list = []

                node_weight_list += new_weight
                org_node_weight_list += org_weight
                self.bake_node_id_dict[node] += [vtx]
                self.redo_node_weight_dict[node].append(list(new_weight))
                self.undo_node_weight_dict[node].append(list(org_weight))
                pre_node = node
                pre_row_inf_id_list = row_inf_id_list

            # テーブルモデルが参照している行リストおよびキャッシュ辞書へ最終値を同期する
            if norm_flag or force_norm_flag or round_digit is not None or move_weight:
                weight_list = self.vtx_weight_dict[vtx_name]
                for i, w in enumerate(new_weight):
                    weight_list[i] = w
            if bake_weight_flag and node in self.node_weight_dict and 0 <= vtx < len(self.node_weight_dict[node]):
                self.node_weight_dict[node][vtx] = list(new_weight)

            # 表示切替のためにテーブルの不正ウェイトセットを更新する
            after_weight_sum = round(sum(new_weight), 10)
            if after_weight_sum < 1.0:
                self.weight_model.under_weight_rows.add(row)
                self.weight_model.over_weight_rows.discard(row)
            elif after_weight_sum > 1.0:
                self.weight_model.over_weight_rows.add(row)
                self.weight_model.under_weight_rows.discard(row)
            else:
                self.weight_model.under_weight_rows.discard(row)
                self.weight_model.over_weight_rows.discard(row)
            influence_count = all_influences_count - list(new_weight).count(0.0)
            self.weight_model.over_influence_limit_dict[row] = influence_count

        # ループ終了時に最後のノードへ蓄積されたウェイト分を確実にフラッシュする
        if pre_node is not None and node_weight_list:
            self.bake_node_weight_dict[pre_node] += node_weight_list
            self.org_node_weight_dict[pre_node] += org_node_weight_list
            if MAYA_VER >= 2016:
                self.bake_node_inf_dict[pre_node] = om2.MIntArray() + pre_row_inf_id_list
            else:
                self.bake_node_inf_dict[pre_node] = om.MIntArray() + pre_row_inf_id_list

        self.counter.count(string='Weight Calculation :')
        if not self.bake_node_id_dict:
            self.refresh_table_view()
            return

        # 実際の焼き込み（引数の realbake / ignoreundo をそのまま適用する）
        try:
            self.om_bake_skin_weight(realbake=realbake, ignoreundo=ignoreundo)
        except Exception as e:
            try:
                print('Bake Skin Weight Failure :', '{}'.format(e))
                state.load_bundled_plugin(state.BAKE_PLUGIN_NAME, autoload=False)
                self.om_bake_skin_weight(realbake=realbake, ignoreundo=ignoreundo)
            except Exception:
                msg = lang.Lang(
                    en='Failed to write weights. Please check the plugin manager\n' + state.BAKE_PLUGIN_NAME,
                    ja='書き込みに失敗しました。プラグインマネージャを確認してください\n' + state.BAKE_PLUGIN_NAME,
                ).output()
                self.set_message(msg=msg, error=True)

        self.counter.count(string='Bake Skin Weight :')

        # 最後に表示状態の更新
        self.refresh_table_view()

    def om_bake_skin_weight(self, realbake=True, ignoreundo=False):
        # 焼き込みデータをグローバルに展開
        state.set_current_data(
            self.bake_node_id_dict,
            self.bake_node_weight_dict,
            self.bake_node_inf_dict,
            self.node_skinFn_dict,
            self.undo_node_weight_dict,
            self.redo_node_weight_dict,
            self.org_node_weight_dict,
        )
        # 焼き込みコマンド実行
        cmds.bakeSkinWeightImprove(rb=realbake, iu=ignoreundo)
        if realbake:
            try:
                from ..tools.model_edit import core as model_edit_core
                model_edit_core.mark_weights_modified("SIWeightEditor")
            except Exception:
                pass

    def _reset_slider_drag_state(self):
        """スライダードラッグ用の一時状態とスナップショットを安全に初期化する。"""
        self.change_flag = False
        self.press_start_data = None
        self._slider_start_node_weights = None
        self._slider_drag_modified = False
        self._slider_last_update_rows = set()
        self.pre_new_value = 0.0

    def sld_pressed(self):
        """ドラッグ開始時の基準ウェイトを退避し、プレビューモード（Undo 履歴非登録）を開始する。"""
        if self.closed_flag or not getattr(self, 'selected_items', None) or not hasattr(self, 'weight_model'):
            self._reset_slider_drag_state()
            return
        self.press_start_data = copy.deepcopy(self.weight_model._data)
        start_node_weights = {}
        for cell_id in self.selected_items:
            row = cell_id.row()
            row_data = self.vtx_row_dict.get(row)
            if not row_data:
                continue
            vtx = row_data[0]
            node = row_data[6]
            key = (node, vtx)
            if key not in start_node_weights and node in self.node_weight_dict:
                start_node_weights[key] = list(self.node_weight_dict[node][vtx])
        self._slider_start_node_weights = start_node_weights
        self._slider_drag_modified = False
        self._slider_last_update_rows = set()
        self.pre_new_value = 0.0
        self.change_flag = True

    def _commit_slider_drag_undo(self):
        """ドラッグ開始前の元ウェイトから最終ウェイトへの差分を 1 回の Undo コマンドとして確定する。"""
        start_weights = getattr(self, '_slider_start_node_weights', None) or {}
        candidate_rows = sorted(getattr(self, '_slider_last_update_rows', None) or [])
        if not start_weights or not candidate_rows:
            return

        changed_rows = set()
        for row in candidate_rows:
            row_data = self.vtx_row_dict.get(row)
            if not row_data or row >= len(self.weight_model._data):
                continue
            vtx = row_data[0]
            node = row_data[6]
            org_list = start_weights.get((node, vtx))
            cur_list = self.weight_model._data[row]
            if org_list is None or len(org_list) != len(cur_list):
                changed_rows.add(row)
                continue
            if any(abs(a - b) > 1e-12 for a, b in zip(org_list, cur_list)):
                changed_rows.add(row)

        if not changed_rows:
            self.refresh_table_view()
            return

        self.update_rows = changed_rows
        self.row_column_dict = {r: [] for r in changed_rows}
        self.precalculate_bake_weights(
            realbake=True,
            ignoreundo=False,
            skip_normalize=True,
            org_override_dict=start_weights,
        )

    def sld_released(self):
        """ドラッグ終了時に最終差分だけを 1 回の Undo として確定し、Add / Add% 表示を 0 へ戻す。"""
        if not self.change_flag:
            self._reset_slider_drag_state()
            return
        self.change_flag = False
        try:
            if self._slider_drag_modified:
                self._commit_slider_drag_undo()
        finally:
            if self.add_mode in (1, 2):
                self._set_slider_and_spinbox_silent(0.0)
            self._reset_slider_drag_state()

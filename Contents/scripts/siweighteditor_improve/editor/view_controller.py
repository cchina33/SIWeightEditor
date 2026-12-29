# -*- coding: utf-8 -*-
"""SIWeightEditor Improve のデータ読込・テーブル更新・選択連動統合 Mixin。"""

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


try:
    from importlib import reload as _reload
except ImportError:
    from imp import reload as _reload

from . import view_search_filter
from . import view_viewport_sync

_reload(view_search_filter)
_reload(view_viewport_sync)

from .view_search_filter import EditorSearchFilterMixin
from .view_viewport_sync import EditorViewportSyncMixin


class EditorViewControllerMixin(EditorSearchFilterMixin, EditorViewportSyncMixin):
    """スキンデータ読み込み・テーブル選択連動・表示行更新統合 Mixin。"""

    weight_list = None
    pre_hl_nodes = None
    hl_nodes = None
    pre_sel = None
    pre_vtx_id_list = None
    temp_vf_face_dict = None
    temp_vf_vtx_dict = None
    node_vertex_dict_dict = None
    pre_node_vtx_dict = None
    pre_show_dict = None
    hilite_flag = False
    all_influences = None
    pre_current_vtx_dict = None

    def focus_vertex_from_header(self, pos):
        v_header = self.view_widget.verticalHeader()
        row = v_header.logicalIndexAt(pos)
        if row >= 0 and hasattr(self, 'vtx_row_dict') and row in self.vtx_row_dict:
            vtx_name = self.vtx_row_dict[row][5]
            cmds.viewFit(vtx_name, fitFactor=0.8)

    def clear_selection(self):
        self.last_selected_influences = []
        self.sel_model.clearSelection()
        self._set_slider_and_spinbox_silent(0.0)
        self.update_quick_bind_button()

    def zero_cell_darken(self):
        state.ZERO_CELL_DARKEN = 210 - self.zero_darken.value()
        state.set_zero_cell_darken(state.ZERO_CELL_DARKEN)
        self.refresh_table_view()

    def set_message(self, msg='', error=True):
        self.msg_label.setText(msg)
        if error:
            qt.change_button_color(self.msg_label, textColor=[250, 128, 64])
        else:
            qt.change_button_color(self.msg_label, textColor=200)

    def reset_message(self):
        self.msg_label.setText('')

    def selection_has_polygon_target(self):
        selection = cmds.ls(sl=True, l=True) or []
        debug_log('selection_has_polygon_target selection_count={0} selection={1}'.format(len(selection), selection[:5]))
        if not selection:
            debug_log('selection_has_polygon_target result=True empty')
            return True
        for sel in selection:
            node = sel.split('.')[0]
            if any([token in sel for token in ['.vtx[', '.e[', '.f[']]):
                debug_log('selection_has_polygon_target result=True component={0}'.format(sel))
                return True
            try:
                node_type = cmds.nodeType(node)
            except Exception:
                continue
            if node_type == 'mesh':
                debug_log('selection_has_polygon_target result=True mesh={0}'.format(node))
                return True
            if node_type == 'transform':
                shapes = cmds.listRelatives(node, s=True, ni=True, f=True) or []
                for shape in shapes:
                    try:
                        if cmds.nodeType(shape) == 'mesh':
                            debug_log('selection_has_polygon_target result=True mesh_transform={0}'.format(node))
                            return True
                    except Exception:
                        pass
        debug_log('selection_has_polygon_target result=False')
        return False

    def _capture_current_selected_cell_keys(self):
        """テーブル再構築前の選択セルを (ノード名, 頂点ID, インフルエンス名) リストとして取得する。"""
        keys = []
        sel_items = getattr(self, 'selected_items', None) or []
        vtx_row_dict = getattr(self, 'vtx_row_dict', None) or {}
        all_infs = getattr(self, 'all_influences', None) or []
        for idx in sel_items:
            try:
                row = idx.row()
                col = idx.column()
            except Exception:
                continue
            row_info = vtx_row_dict.get(row)
            if row_info is None or not (0 <= col < len(all_infs)):
                continue
            keys.append((row_info[6], row_info[0], all_infs[col]))
        return keys

    def _restore_selected_cell_keys_on_view(self, cell_keys):
        """列フィルタ再構築後に残っているセルの選択状態を復元する。"""
        if not cell_keys or not hasattr(self, 'sel_model') or not hasattr(self, 'weight_model'):
            return False
        node_vid_to_row = {
            (row_info[6], row_info[0]): row
            for row, row_info in (getattr(self, 'vtx_row_dict', None) or {}).items()
        }
        inf_col_dict = getattr(self, 'inf_column_dict', None) or {}
        selection = QItemSelection()
        first_index = None
        for node, vid, inf_name in cell_keys:
            row = node_vid_to_row.get((node, vid))
            col = inf_col_dict.get(inf_name)
            if row is None or col is None:
                continue
            model_idx = self.weight_model.index(row, col)
            if not model_idx.isValid():
                continue
            selection.select(model_idx, model_idx)
            if first_index is None:
                first_index = model_idx
        if selection.isEmpty() or first_index is None:
            return False
        self._restoring_bone_selection = True
        try:
            self.sel_model.setCurrentIndex(first_index, QItemSelectionModel.NoUpdate)
            self.sel_model.select(selection, QItemSelectionModel.ClearAndSelect)
        finally:
            self._restoring_bone_selection = False
        return True

    def check_unlock(self):
        if not self.lock_but.isChecked():
            self.get_set_skin_weight()

    def get_set_skin_weight(self, node_vtx_dict=None, cycle=False, clear=False, filter=False, 
                                        show_dict=None, show_all=False, show_bad=False, undo=False,
                                        from_filter_button=False, scan_only=False):
        if self.closed_flag:
            debug_log('get_set_skin_weight skip closed window')
            return
        if node_vtx_dict is None:
            node_vtx_dict = {}
        if show_dict is None:
            show_dict = {}
        is_explicit_action = any([
            bool(node_vtx_dict), cycle, clear, filter,
            bool(show_dict), show_all, show_bad, undo, from_filter_button,
        ])
        debug_log('get_set_skin_weight start flags node_vtx={0} cycle={1} clear={2} filter={3} show_dict={4} show_all={5} show_bad={6} undo={7}'.format(
            bool(node_vtx_dict), cycle, clear, filter, bool(show_dict), show_all, show_bad, undo))
        if not is_explicit_action:
            if not self.selection_has_polygon_target():
                debug_log('get_set_skin_weight skip non polygon selection')
                return
        self.reset_message()#メッセージ初期化
        try:
            is_comp_mode = cmds.selectMode(q=True, co=True)
        except Exception as e:
            debug_log('get_set_skin_weight return selectMode exception {0}'.format(e))
            return
        if not is_explicit_action and is_comp_mode and not self.focus_but.isChecked():
            debug_log('get_set_skin_weight return component mode focus off')
            return
        if self.hilite_flag:
            self.hilite_flag = False
            if not is_explicit_action:
                debug_log('get_set_skin_weight return hilite_flag')
                return

        reuse_cached_view = bool(
            filter
            and getattr(self, 'pre_node_vtx_dict', None)
            and getattr(self, 'hl_nodes', None)
            and getattr(self, 'store_skin_weight', None) is not None
            and hasattr(self.store_skin_weight, 'all_influences')
        )
        prev_selected_cell_keys = self._capture_current_selected_cell_keys() if reuse_cached_view else []
        had_cell_selection_before_filter = bool(prev_selected_cell_keys)

        self.node_vtx_dict = node_vtx_dict
        
        self.counter.reset()
        self.it_counter.reset()
        
        if not reuse_cached_view and not undo:
            self.original_selection = cmds.ls(sl=True, l=True)#ハイライトの時にまとめて選択する元の選択
        self.show_dict = show_dict
        
        # クリアボタン押されたときは全部初期化
        if clear:
            self.last_selected_influences = []
            self.hl_nodes = []
            self.node_vtx_dict = {}
            self.pre_node_vtx_dict = {}
            self.pre_current_vtx_dict = {}
            self.show_dict = defaultdict(lambda : [])
            self.show_dict['clear'] = []#クリア用に初期値を与えたデフォルトディクトを作る
            self.pre_show_dict = self.show_dict
            
        # インフルエンスフィルター・検索更新の時は表示中の頂点集合と絞り込み状態を維持する
        elif reuse_cached_view:
            self.node_vtx_dict = self.pre_node_vtx_dict
            if not self.show_dict:
                self.show_dict = self.pre_show_dict if getattr(self, 'pre_show_dict', None) else self.store_skin_weight.show_dict
            # Filter ON/OFF いずれの再評価でも常に全バインドインフルエンス母集団から再フィルタする
            self.all_influences = copy.copy(self.store_skin_weight.all_influences)
                
        #ロックボタンが押されているときの挙動
        elif self.lock_but.isChecked()  and self.pre_hl_nodes and not cycle and not show_bad:
            self.hl_nodes = self.pre_hl_nodes
            if cmds.selectMode(q=True, o=True):
                return
            else:
                self.node_vtx_dict = {node : self.store_skin_weight.om_selected_mesh_vertex(node) for node in self.pre_hl_nodes}
                if not any(self.node_vtx_dict.values()):#全てのリストが空だったら何もせず戻る
                    return
        else:#ロックされてないとき
            pass
        
        self.counter.count(string='get mesh vtx :')
        
        #頂点ID、ウェイト、インフルエンスを格納したインスタンスから各種データをとりだしておく
        if not self.node_vtx_dict and not clear:
            debug_log('get_set_skin_weight before run_store')
            self.store_skin_weight.run_store()
            debug_log('get_set_skin_weight after run_store meshes={0} influences={1}'.format(
                len(getattr(self.store_skin_weight, 'mesh_node_list', [])),
                len(getattr(self.store_skin_weight, 'all_influences', []))))
            self.hl_nodes = list(set(self.store_skin_weight.mesh_node_list))
            self.all_influences = copy.copy(self.store_skin_weight.all_influences)
            self.all_skin_clusters = self.store_skin_weight.all_skin_clusters#ロック全解除のためにスキンクラスタ全部入りリスト作っておく
            self.influences_dict  = self.store_skin_weight.influences_dict#メッシュごとのインフルエンス一覧
            self.node_vtx_dict  = self.store_skin_weight.node_vtx_dict#メッシュごとの頂点ID一覧
            self.node_weight_dict  = self.store_skin_weight.node_weight_dict#メッシュごとのウェイト一覧
            self.node_skinFn_dict = self.store_skin_weight.node_skinFn_dict
        else:
            pass

        if not self.show_dict:
            self.show_dict = self.store_skin_weight.show_dict
        self.pre_show_dict = self.show_dict
        
        self.pre_node_vtx_dict = self.node_vtx_dict#選択状態を保持するために前回分を取っておく
                    
        self.counter.count(string='get vtx weight :')
        
        #ジョイント選択機能が働いていたらツールを戻す
        if self.pre_tool:
            cmds.setToolTo(self.pre_tool)
            self.pre_tool = None
        
        self.header_selection = []#ヘッダーからのジョイント選択復元リストを初期化
        self.all_rows = 0#右クリックウィンドウ補正用サイズを出すため全行の桁数を数える
        self.v_header_list = []#縦ヘッダーの表示リスト
        self._data = []#全体のテーブルデータを格納する
        self.mesh_rows = []#メッシュ表示している行リスト
        self.vtx_row_dict = {}#行と頂点の対応辞書
        self.under_weight_rows = set()#ウェイト合計が1.0未満の行
        self.over_weight_rows = set()#ウェイト合計が1.0より大きい行
        self.over_influence_limit_dict = {}#行と使用中のインフルエンス数の対応辞書,model内で表示を変えるときに参照する
        self.over_influence_limit_rows = set()#インフルエンス数がオーバーしている行
        self.all_editable_rows = set()#編集可能な行のIDを格納
        self.weight_lock_data = set()#テーブルモデルに追加するようのロック状態格納セット
        self.vtx_lock_data_dict = defaultdict(lambda : set())#頂点のロックインフルエンスIDを格納する
        self.node_id_dict = {}#ノード名からノードIDを引く辞書
        self.mesh_model_items_dict = {}#後でメッシュ行に空セルを設定するための辞書
        self.filter_weight_dict = defaultdict(lambda : 0.0)#ウェイト0のインフルエンスの表示、非表示切り替えのためのすべての合計値辞書
        self.vtx_weight_dict = {}#焼きこみ時、正規化ウェイトをUIに反映するための辞書
        self.lock_data_dict = {}#ロック情報を格納する。全頂点捜査後、インフルエンスとセルのロック情報対応を作るための事前データ。
        self.node_influence_id_dict_dict = {}
        
        #self.it_counter.count(string='initalize :')
        for node_id, node in enumerate(self.hl_nodes):
            self.node_id_dict[node] = node_id
            skin_cluster = self.all_skin_clusters[node]
            influences = self.influences_dict[node]
            
            node_influence_id_dict =  {inf:influences.index(inf)  for inf in influences}#インフルエンスとウェイトIDの対応辞書
            self.node_influence_id_dict_dict[node] = node_influence_id_dict
            
            all_influences_count = len(influences)#インフルエンスの総数
            inf_id_list = range(len( influences))#インフルエンスの連番IDリスト
            
            #ロック情報を取得する
            lock_data_dict = self.decode_lock_data(skin_cluster)
            
            self.v_header_list.append(node.split('|')[-1].split(':')[-1])
            self.mesh_rows.append(self.all_rows)
            self.all_rows += 1
            
            #self.it_counter.count(string='000 :')
            
            #メッシュ行にアイテムを設定、とりあえずメッシュ名だけ入れる
            #他の空セルは後ほどゼロカラム計算後に入れる
            items = defaultdict(lambda: None)
            self.mesh_model_items_dict[node] = items
            items[0] = node.split('|')[-1]
            self._data.append(items)
            
            #self.it_counter.count(string='005 :')
            
            if show_all:#全照会するときはノード全体のIDリストを取りに行く
                current_vtx = self.node_vtx_dict[node]
            elif undo or reuse_cached_view:
                current_vtx = self.pre_current_vtx_dict.get(node, [])
            else:#通常取得
                #選択ノード数が多いとここがめっちゃ重い※重さ解消済み
                current_vtx = self.store_skin_weight.om_selected_mesh_vertex(node, show_bad=show_bad)#表示用頂点
            self.pre_current_vtx_dict[node] = current_vtx
            if not current_vtx:#現在の頂点がなければ次へ
                continue
            
            #self.it_counter.count(string='008 :')
                
            filter_vtx = self.show_dict[node]
            target_vertices = sorted(list(set(current_vtx) & set(filter_vtx)))
            
            #self.it_counter.count(string='010 :')
            
            if target_vertices:
                vertex_dict = self.node_vtx_dict[node]
                node_weight_list = self.node_weight_dict[node]
                sel_weight_list = []#選択頂点のリストをまとめる
                
                items = []#各行のカラムを格納するアイテムリスト
                for v in target_vertices:
                    vtx_name = "{0:}.vtx[{1:}]".format(node, v)#IDを頂点名に変換しておく
                    #頂点のロック情報を取得しておく
                    # try:#if v in keys比較が重いので例外処理で高速化
                        # self.lock_data_dict[self.all_rows] = [vtx_name, lock_data_dict[v]]
                    # except:
                        # pass
                        
                    #if v in lock_data_dict.keys():#比較遅い
                        #self.lock_data_dict[self.all_rows] = [vtx_name, lock_data_dict[v]]
                        
                    #例外補足とあまり変わらないかちょっと早い
                    lock_data = lock_data_dict.get(v, None)
                    if lock_data:
                        self.lock_data_dict[self.all_rows] = [vtx_name, lock_data]
                        
                    self.all_editable_rows.add(self.all_rows)
                    self.v_header_list.append(v)
                    
                    weight_list = node_weight_list[v][:]#頂点ウェイトを取得、アンドゥできるように参照ではなくコピー
                    sel_weight_list.append(weight_list)
                    self.vtx_weight_dict[vtx_name] = weight_list#UI更新用
                    self._data.append(weight_list)#モデル用データに入れておく
                    
                    #ウェイトの合計、使用インフルエンス数が不正かどうかを格納しておく
                    weight_sum = round(sum(weight_list), 12)#合計値
                    #print('sum weights :', weight_sum)
                    influence_count = all_influences_count - weight_list.count(0.0)
                    self.over_influence_limit_dict[self.all_rows] = influence_count
                    if weight_sum < 1.0:
                        self.under_weight_rows.add(self.all_rows)
                    if weight_sum > 1.0:
                        self.over_weight_rows.add(self.all_rows)
                    if influence_count > state.MAXIMUM_INFLUENCE_COUNT > 0:
                        self.over_influence_limit_rows.add(self.all_rows)
                        
                    #データ編集用に行をキーに頂点とスキンクラスタを格納しておく
                    self.vtx_row_dict[self.all_rows] = [v, skin_cluster, influences, [], 
                                                                    inf_id_list, vtx_name, node, node_id]
                    self.all_rows += 1#全体の行数を数えておく
                    
                #0フィルター用にインフルエンスごとのウェイト合計値を出す
                if self.filter_but.isChecked():
                    rot_weight_list = map(list, zip(*sel_weight_list))
                    for j, inf_weight in enumerate(rot_weight_list):
                        inf_weight_sum = sum(abs(w) for w in inf_weight)
                        self.filter_weight_dict[influences[j]] += inf_weight_sum
                        
            #self.it_counter.count(string='020 :')
    
        self.mesh_rows.append(self.all_rows)#最後のメッシュの末尾探索のためにもう一個分メッシュ行を追加しておく
        
        self.counter.count('adjust weight data :')

        self.child_bone_influences = set()
        self.leak_cell_keys = set()
        leak_mode_active = bool(
            getattr(self, 'leak_filter', False)
            and hasattr(self, 'leak_filter_but')
            and self.leak_filter_but.isChecked()
            and not clear
            and not scan_only
        )
        leak_summary = None

        if leak_mode_active:
            leak_rows, leak_infs, leak_cell_keys = self._detect_unwanted_weight_cells()
            self.leak_cell_keys = leak_cell_keys

            new_data = []
            new_v_header = []
            new_mesh_rows = []
            new_vtx_row_dict = {}
            new_all_editable = set()
            new_under = set()
            new_over = set()
            new_inf_lim_dict = {}
            new_inf_lim_rows = set()
            new_lock_data_dict = {}
            row_idx = 0

            for m_pos in range(len(self.mesh_rows) - 1):
                m_start = self.mesh_rows[m_pos]
                m_end = self.mesh_rows[m_pos + 1]
                kept_vtx_rows = [r for r in range(m_start + 1, m_end) if r in leak_rows]
                if not kept_vtx_rows:
                    continue
                new_mesh_rows.append(row_idx)
                new_data.append(self._data[m_start])
                new_v_header.append(self.v_header_list[m_start])
                row_idx += 1
                for old_r in kept_vtx_rows:
                    new_data.append(self._data[old_r])
                    new_v_header.append(self.v_header_list[old_r])
                    new_vtx_row_dict[row_idx] = self.vtx_row_dict[old_r]
                    new_all_editable.add(row_idx)
                    if old_r in self.under_weight_rows:
                        new_under.add(row_idx)
                    if old_r in self.over_weight_rows:
                        new_over.add(row_idx)
                    if old_r in self.over_influence_limit_dict:
                        new_inf_lim_dict[row_idx] = self.over_influence_limit_dict[old_r]
                    if old_r in self.over_influence_limit_rows:
                        new_inf_lim_rows.add(row_idx)
                    if old_r in self.lock_data_dict:
                        new_lock_data_dict[row_idx] = self.lock_data_dict[old_r]
                    row_idx += 1

            new_mesh_rows.append(row_idx)
            self._data = new_data
            self.v_header_list = new_v_header
            self.mesh_rows = new_mesh_rows
            self.vtx_row_dict = new_vtx_row_dict
            self.all_editable_rows = new_all_editable
            self.under_weight_rows = new_under
            self.over_weight_rows = new_over
            self.over_influence_limit_dict = new_inf_lim_dict
            self.over_influence_limit_rows = new_inf_lim_rows
            self.lock_data_dict = new_lock_data_dict
            self.all_rows = row_idx
            self.all_influences = sorted(leak_infs)

            # サーチ文字・左右チップが併用されている場合は不要ボーン列に対しても絞り込みを適用する
            if self.search_joint_list and self.search_but_group.checkedId() == 0:
                self.all_influences = [
                    inf for inf in self.all_influences
                    if self._match_influence_search(inf, self.search_joint_list, require_positive=False)
                ]
            side_filter = getattr(self, 'search_side_filter', 'ALL')
            if side_filter in ('L', 'R', 'C') and self.all_influences:
                from ..helpers.naming import detect_bone_side
                self.all_influences = [
                    inf for inf in self.all_influences
                    if detect_bone_side(inf) == side_filter
                ]
            leak_summary = (len(self.all_editable_rows), len(self.all_influences))
        else:
            # 明示的に Filter ボタンを ON へ切り替えたときは、現在ウェイトが 0 の記憶ボーンを整理して 0 ウェイト列が隠れるようにする
            if from_filter_button and self.filter_but.isChecked():
                prev_kept = getattr(self, 'last_selected_influences', None) or []
                if prev_kept:
                    self.last_selected_influences = [
                        inf for inf in prev_kept
                        if self.filter_weight_dict.get(inf, 0.0) > 1e-12
                    ]

            # Keep Bone が有効なら記憶中のボーンがバインド済みである限り列候補へ残す
            keep_bone_enabled = hasattr(self, 'keep_bone_but') and self.keep_bone_but.isChecked()
            kept_inf_set = set(getattr(self, 'last_selected_influences', [])) if keep_bone_enabled else set()
            bound_infs = set()
            if hasattr(self, 'influences_dict') and self.hl_nodes:
                for node in self.hl_nodes:
                    bound_infs.update(self.influences_dict.get(node, []))
            if kept_inf_set and bound_infs:
                for inf in kept_inf_set:
                    if inf in bound_infs and inf not in self.all_influences:
                        self.all_influences.append(inf)
                self.all_influences.sort()

            # 表示中のインフルエンスの合計が0ならフィルターする（別メッシュ専属の未集計ボーンや丸め誤差も除外する）
            if self.filter_but.isChecked():
                use_add_search = bool(self.search_joint_list and self.search_but_group.checkedId() == 1)
                filtered_influences = []
                for inf in self.all_influences:
                    if inf in kept_inf_set:
                        filtered_influences.append(inf)
                        continue
                    # フィルター対象でも Add 検索条件に一致する場合は表示を残す
                    if use_add_search and self._match_influence_search(inf, self.search_joint_list, require_positive=True):
                        filtered_influences.append(inf)
                        continue
                    if self.filter_weight_dict.get(inf, 0.0) > 1e-12:
                        filtered_influences.append(inf)
                self.all_influences = filtered_influences
                            
            # サーチ文字リストがあれば拡張クエリでフィルタする（Refine モード）
            if self.search_joint_list and self.search_but_group.checkedId() == 0:
                self.all_influences = [
                    inf for inf in self.all_influences
                    if self._match_influence_search(inf, self.search_joint_list, require_positive=False)
                ]

            # 左右サイドチップ（All / L / R / C）が選択されている場合は対象サイドのボーンのみ表示する
            side_filter = getattr(self, 'search_side_filter', 'ALL')
            if side_filter in ('L', 'R', 'C') and self.all_influences:
                from ..helpers.naming import detect_bone_side
                self.all_influences = [
                    inf for inf in self.all_influences
                    if detect_bone_side(inf) == side_filter
                ]

            # 子ボーン控えめ表示が有効なら、調整中ボーンの子孫を指定個数ぶん補助列として右端へ追加する
            if (
                getattr(self, 'show_child_bones', False)
                and not clear
                and not scan_only
                and bound_infs
            ):
                weight_sums = dict(self.filter_weight_dict)
                if not weight_sums and self.vtx_row_dict:
                    for row_i, r_info in self.vtx_row_dict.items():
                        if row_i >= len(self._data):
                            continue
                        for inf_name, w_val in zip(r_info[2], self._data[row_i]):
                            if w_val > 1e-12:
                                weight_sums[inf_name] = weight_sums.get(inf_name, 0.0) + float(w_val)

                weighted_seeds = [
                    inf for inf, total_w in sorted(weight_sums.items(), key=lambda kv: kv[1], reverse=True)
                    if total_w > 1e-12 and inf in bound_infs
                ]
                seed_infs = []
                for inf in (getattr(self, 'last_selected_influences', None) or []):
                    if inf in bound_infs and inf not in seed_infs:
                        seed_infs.append(inf)
                for inf in weighted_seeds:
                    if inf not in seed_infs:
                        seed_infs.append(inf)

                child_pairs = self._collect_display_child_bones(seed_infs, bound_infs, set(self.all_influences))
                for child_inf, _parent_inf in child_pairs:
                    self.all_influences.append(child_inf)
                    self.child_bone_influences.add(child_inf)
        
        self.node_influence_id_list_dict = {}#カラム抜けを回避するためのノードごとのリスト辞書
        for node in self.hl_nodes:          
            #未バインドのカラム抜け対策のためインフルエンスとカラムの対応リストを作っておく
            influences = self.influences_dict[node]
            node_influence_id_list = [influences.index(inf)  if inf in influences else None for inf in self.all_influences]       
            self.node_influence_id_list_dict[node] = node_influence_id_list
            
            #メッシュ行にフィルタリング後のインフルエンス数分の空データを設定しておく
            items = self.mesh_model_items_dict[node]
            for inf in self.all_influences:
                items[inf] = None
                
        #インフルエンスのカラーを取得してモデルに渡す
        self.inf_color_list = [cmds.getAttr(j+'.objectColor') for j in self.all_influences]
        #インフルエンス名とカラムの対応辞書を作る
        self.inf_column_dict = {inf:i for i,inf in enumerate(self.all_influences)}
        
        #事前に集めたロック情報をもとにロック設定する
        inf_column_dict_keys = self.inf_column_dict.keys()
        for row, lock_data in self.lock_data_dict.items():
            node = self.vtx_row_dict[row][6]
            node_influence_id_dict = self.node_influence_id_dict_dict[node]
            
            vtx_name = lock_data[0]
            lock_influences = lock_data[1]
            for influence in lock_influences:
                if influence in inf_column_dict_keys:
                    column = self.inf_column_dict[influence]
                    self.weight_lock_data.add((row, column))
                #ロックされているインフルエンスIDをすべて格納する
                try:
                    self.vtx_lock_data_dict[vtx_name].add(node_influence_id_dict[influence])
                except Exception as e:
                    print('lock setting error :', '{}'.format(e))
                    pass
        
        try:#都度メモリをきれいに
            del self.weight_model._data
            self.weight_model._data = {}
        except Exception as e:
            pass
            #print('{}'.format(e), 'in get set' )
        if scan_only:
            return
        try:#都度メモリをきれいに
            self.weight_model.deleteLater()
            del self.weight_model
        except Exception as e:
            pass
            #print('{}'.format(e), 'in get set' )
        try:
            self.sel_model.deleteLater()
            del self.sel_model
        except Exception as e:
            pass
            #print('{}'.format(e), 'in get set' )
        try:
            debug_log('get_set_skin_weight before TableModel rows={0} influences={1}'.format(len(self._data), len(self.all_influences)))
            self.weight_model = TableModel(self._data, self.view_widget, self.mesh_rows, 
                                            self.all_influences, self.v_header_list, self.inf_color_list)
        except Exception:
            debug_log('get_set_skin_weight TableModel exception')
            return
        self.weight_model.over_influence_limit_dict = self.over_influence_limit_dict
        self.weight_model.under_weight_rows = self.under_weight_rows
        self.weight_model.over_weight_rows = self.over_weight_rows
        self.weight_model.over_influence_limit_rows = self.over_influence_limit_rows
        self.weight_model.norm = self.norm_but.isChecked()#ノーマル状態かどうかを渡しておく
        self.weight_model.weight_lock_cells = self.weight_lock_data#ロック状態を渡す
        self.weight_model.child_bone_columns = {
            self.inf_column_dict[inf]
            for inf in (getattr(self, 'child_bone_influences', None) or ())
            if inf in self.inf_column_dict
        }
        leak_cells = set()
        if leak_mode_active and self.leak_cell_keys:
            for r_idx, r_info in self.vtx_row_dict.items():
                r_node = r_info[6]
                r_vid = r_info[0]
                for inf_name, col_idx in self.inf_column_dict.items():
                    if (r_node, r_vid, inf_name) in self.leak_cell_keys:
                        leak_cells.add((r_idx, col_idx))
        self.weight_model.leak_cells = leak_cells
        
        self.counter.count('setup ui model :')
            
        self.sel_model = QItemSelectionModel(self.weight_model)#選択モデルをつくる
        self.sel_model.selectionChanged.connect(self.cell_changed)#シグナルをつなげておく
        self.view_widget.setModel(self.weight_model)#表示用モデル設定
        self.view_widget.setSelectionModel(self.sel_model)#選択用モデルを設定
        self.selected_items = []
        
        if not self.show_flag:
            self.show_flag = True
            self.show()
        
        self.counter.count('ui data finalaize :')
        
        #前回の選択を格納
        self.pre_hl_nodes = self.hl_nodes
        
        #ヘッダーのサイズを整える
        set_table_header_width(self.view_widget, self.weight_model, add=(state.FLOAT_DECIMALS-2)*7-10)
        
        self.counter.count('ui create model list dict :')
        
        self.counter.lap_print(print_flag=state.COUNTER_PRINT, window=self)
        #self.it_counter.integration_print(print_flag=state.COUNTER_PRINT, window=self)
        debug_log('get_set_skin_weight end rows={0} influences={1}'.format(len(self._data), len(self.all_influences)))
        if reuse_cached_view and had_cell_selection_before_filter:
            restored_sel = self._restore_selected_cell_keys_on_view(prev_selected_cell_keys)
        elif reuse_cached_view and from_filter_button:
            restored_sel = False
        else:
            restored_sel = self.restore_kept_bone_selection()
        self.update_quick_bind_button()
        if not restored_sel:
            if hasattr(self, 'joint_hl_but') and self.joint_hl_but.isChecked():
                self.hilite_joints()
            if hasattr(self, 'used_joint_vis_but') and self.used_joint_vis_but.isChecked():
                self.update_used_joint_visibility()
            self.update_bone_visualizer(clear=clear)
            self.update_bone_remap_window()
        self.update_joint_search_dialog()
        self.update_bone_picker_window()
        if leak_summary is not None:
            v_cnt, b_cnt = leak_summary
            if v_cnt > 0 and b_cnt > 0:
                self.set_message(
                    msg=lang.Lang(
                        en='- Leaked Weights : {0} verts / {1} bones ({2} cells) -',
                        ja=u'- 不要ウェイト検出 : {0} 頂点 / {1} ボーン ({2} セル) -',
                    ).output().format(v_cnt, b_cnt, len(leak_cells)),
                    error=True,
                )
            else:
                self.set_message(
                    msg=lang.Lang(
                        en='- No unwanted / leaked weights found -',
                        ja=u'- 選択頂点に不要（巻き込み）ウェイトは見つかりませんでした -',
                    ).output(),
                    error=False,
                )

    def _clear_hilite_flag(self):
        """遅延イベント処理後に残存した内部選択ガードフラグを安全に解除する。"""
        self.hilite_flag = False

    def _run_internal_selection(self, select_fn):
        """内部の cmds.select 実行時、選択が実際に変化し自動更新ジョブが稼働中の場合のみ 1 回ガードする。"""
        before_sel = cmds.ls(sl=True, l=True) or []
        self.hilite_flag = True
        try:
            select_fn()
        finally:
            after_sel = cmds.ls(sl=True, l=True) or []
            is_batch = False
            try:
                is_batch = bool(cmds.about(batch=True))
            except Exception:
                is_batch = False
            job_active = bool(getattr(self, 'scriptjob', True)) and bool(getattr(self, 'select_job_id', None))
            if is_batch or (not job_active) or (before_sel == after_sel):
                self.hilite_flag = False
            else:
                try:
                    cmds.evalDeferred(self._clear_hilite_flag, lowestPriority=True)
                except Exception:
                    self.hilite_flag = False

    def cell_changed(self, selected, deselected):
        if self.closed_flag:
            debug_log('cell_changed skip closed window')
            return
        debug_log('cell_changed start joint_hl={0}'.format(self.joint_hl_but.isChecked()))
            
        self.reset_message()#メッセージ初期化
        if self.pre_tool:
            def _restore_from_header_sel():
                if self.pre_comp_mode:
                    cmds.selectMode(co=True)
                else:
                    cmds.selectMode(o=True)
                if self.pre_tool:
                    cmds.setToolTo(self.pre_tool)
                if self.header_selection:
                    cmds.hilite(self.hl_nodes, r=True)
                    cmds.select(self.header_selection, r=True)
            self._run_internal_selection(_restore_from_header_sel)
            self.pre_tool = None
            self.header_selection = None
        self.select_change_flag = True
        #ここめっちゃ重い↓対応要件等
        debug_log('cell_changed before selectedIndexes')
        self.selected_items =  self.sel_model.selectedIndexes()
        debug_log('cell_changed after selectedIndexes count={0}'.format(len(self.selected_items)))
        #self.selected_items =  []
        
        if not self.selected_items:
            if not getattr(self, '_restoring_bone_selection', False):
                self.last_selected_influences = []
                self.update_quick_bind_button()
            self._set_slider_and_spinbox_silent(0.0)
        else:
            # 選択されたボーン列を記憶し、次の頂点選択時にも引き継げるようにする
            if not getattr(self, '_restoring_bone_selection', False):
                sel_cols = sorted(set(item.column() for item in self.selected_items))
                kept = [
                    self.all_influences[c]
                    for c in sel_cols
                    if 0 <= c < len(self.all_influences)
                ]
                if kept:
                    self.last_selected_influences = kept
                    self.update_quick_bind_button()
            self.change_add_mode(self.add_mode, change_only=True)#スピンボックスの値を更新するためにAddMode関数にいく
        self.pre_add_value = 0.0#加算量を初期化
        self.sel_rows = list(set([item.row() for item in self.selected_items]))
        
        if self.highlite_but.isChecked() and not getattr(self, '_restoring_bone_selection', False):
            debug_log('cell_changed before hilite_vertices')
            self.hilite_vertices()
            debug_log('cell_changed after hilite_vertices')

        if hasattr(self, 'joint_hl_but') and self.joint_hl_but.isChecked():
            self.hilite_joints()

        if hasattr(self, 'used_joint_vis_but') and self.used_joint_vis_but.isChecked():
            self.update_used_joint_visibility()

        self.update_bone_visualizer()
        self.update_bone_remap_window()
        self.update_joint_search_dialog()
        self.update_bone_picker_window()
        debug_log('cell_changed end')

    def show_selected_cells(self):
        rows = list(set([item.row() for item in self.selected_items]))
        self.show_dict = defaultdict(lambda : [])
        self.show_dict['clear'] = []#何も選択されてなかったときのために初期値与える
        for r in rows:
            vtx_row_dict = self.vtx_row_dict[r]
            node = vtx_row_dict[6]
            self.show_dict[node]  += [vtx_row_dict[0]]
        self.get_set_skin_weight(show_dict=self.show_dict)

    def show_all_cells(self):
        self.get_set_skin_weight(cycle=True, show_all=True)

    def show_bad_rows(self):
        self.get_set_skin_weight(show_all=True, scan_only=True)
        rows = set()
        self.show_dict = defaultdict(lambda : [])
        self.show_dict['clear'] = []#何も見つからなかった時のために初期値与える
        if self.under_wt_but.isChecked():
            rows = rows | self.under_weight_rows
        if self.over_wt_but.isChecked():
            rows = rows | self.over_weight_rows
        if self.over_inf_but.isChecked():
            rows = rows | self.over_influence_limit_rows
        for r in rows:
            vtx_row_dict = self.vtx_row_dict[r]
            node = vtx_row_dict[6]
            self.show_dict[node]  += [vtx_row_dict[0]]
        self.get_set_skin_weight(show_dict=self.show_dict, show_bad=True)

    def refresh_table_view(self):
        is_slider_drag = bool(getattr(self, 'change_flag', False))
        # 不要セルを 0.0 へ消去した場合は即座に強調背景を解除する
        if hasattr(self, 'weight_model') and getattr(self.weight_model, 'leak_cells', None):
            remaining = set()
            for r_idx, c_idx in self.weight_model.leak_cells:
                val = self.weight_model.get_data(row=r_idx, column=c_idx)
                if val is not None and val > 1e-6:
                    remaining.add((r_idx, c_idx))
            self.weight_model.leak_cells = remaining
        try:
            vp = self.view_widget.viewport()
            if vp is not None:
                vp.update()
        except Exception:
            pass
        header = self.view_widget.verticalHeader()
        for i in range(header.count()):
            header.updateSection(i)
        if not is_slider_drag:
            if hasattr(self, 'joint_hl_but') and self.joint_hl_but.isChecked():
                self.hilite_joints()
            if hasattr(self, 'used_joint_vis_but') and self.used_joint_vis_but.isChecked():
                self.update_used_joint_visibility()
            self.update_bone_visualizer()
            self.update_bone_remap_window()
            self.update_joint_search_dialog()
            self.update_bone_picker_window()

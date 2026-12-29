# -*- coding: utf-8 -*-
"""SIWeightEditor Improve のボーン検索・サイドフィルタ・Keep Bone Mixin。"""

import copy
import fnmatch
import re
from collections import defaultdict

from maya import cmds

from ..maya_version import MAYA_VER
from .. import common
from .. import lang
from .. import qt
from ..helpers.joint import collect_descendant_joints_bfs, is_same_joint_lineage
from ..helpers.naming import detect_bone_side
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


class EditorSearchFilterMixin(object):
    """ボーン検索・左右チップフィルタ・Keep Bone・ピッカー連携 Mixin。"""

    search_joint_list = None

    def search_joint(self, as_interractive=False):
        debug_log('search_joint start interactive={0} text="{1}"'.format(as_interractive, self.search_line.text()))
        if not self.interactive_but.isChecked() and as_interractive:
            debug_log('search_joint skip interactive off')
            return
        if self.interactive_but.isChecked() and not as_interractive:
            debug_log('search_joint skip waiting interactive')
            return
        if len(self.search_line.text().strip()) == 0:
            self.search_joint_list = []
        else:
            self.search_joint_list = [name for name in self.search_line.text().split(' ') if name != '']
        self._refresh_column_filter()

    def on_filter_button_clicked(self):
        """Filter ボタン切替時に現在の表示頂点を維持したまま列フィルタを再適用する。"""
        self._refresh_column_filter(from_filter_button=True)

    def _refresh_column_filter(self, from_filter_button=False):
        """既に表示中の頂点データがあれば頂点構成を保ったままインフルエンス列のみ再構築する。"""
        if getattr(self, 'pre_node_vtx_dict', None) and getattr(self, 'hl_nodes', None):
            self.get_set_skin_weight(filter=True, from_filter_button=from_filter_button)
        else:
            self.get_set_skin_weight(cycle=True, from_filter_button=from_filter_button)

    @staticmethod
    def _match_single_search_token(short_name, pattern):
        """単一検索パターンとボーンのショートネームを照合する（=厳密一致・*ワイルドカード・部分一致対応）。"""
        if not pattern:
            return False
        base_name = short_name.split(':')[-1]
        short_upper = short_name.upper()
        base_upper = base_name.upper()

        # = またはダブルクォート囲みは厳密一致
        exact = False
        inner = pattern
        if inner.startswith('='):
            exact = True
            inner = inner[1:]
        elif len(inner) >= 2 and inner[0] == '"' and inner[-1] == '"':
            exact = True
            inner = inner[1:-1]
        if not inner:
            return False

        inner_upper = inner.upper()
        if exact:
            return short_upper == inner_upper or base_upper == inner_upper
        if '*' in inner_upper or '?' in inner_upper:
            return fnmatch.fnmatchcase(short_upper, inner_upper) or fnmatch.fnmatchcase(base_upper, inner_upper)
        return inner_upper in short_upper

    def _match_influence_search(self, inf, query_tokens, require_positive=False):
        """拡張検索クエリ（通常OR / +AND / -!除外 / =厳密一致 / *ワイルドカード）でインフルエンスを判定する。"""
        if not query_tokens:
            return not require_positive
        short_name = inf.split('|')[-1]
        or_tokens = []
        and_tokens = []
        not_tokens = []

        for raw in query_tokens:
            if not raw:
                continue
            if len(raw) > 1 and raw[0] in ('-', '!'):
                not_tokens.append(raw[1:])
            elif len(raw) > 1 and raw[0] == '+':
                and_tokens.append(raw[1:])
            else:
                or_tokens.append(raw)

        # 除外条件に該当すれば即対象外
        for tok in not_tokens:
            if self._match_single_search_token(short_name, tok):
                return False

        # 必須（AND）条件をすべて満たす必要がある
        for tok in and_tokens:
            if not self._match_single_search_token(short_name, tok):
                return False

        # Add モードでは除外条件だけのときに全ボーンが加算されないよう肯定条件を要求する
        if require_positive and not or_tokens and not and_tokens:
            return False

        if or_tokens:
            return any(self._match_single_search_token(short_name, tok) for tok in or_tokens)
        return True

    @staticmethod
    def _flip_lr_in_token(token):
        """検索トークン内の接頭辞（= / + / - / !）を保ったまま左右表記（L/R, Left/Right）を反転する。"""
        prefix = ''
        body = token
        while body and body[0] in ('=', '+', '-', '!'):
            prefix += body[0]
            body = body[1:]
        quote_wrapped = len(body) >= 2 and body[0] == '"' and body[-1] == '"'
        if quote_wrapped:
            body = body[1:-1]
        if not body:
            return token

        # 単語境界や区切り文字単位で L⇔R / Left⇔Right を一時プレースホルダ経由で安全に反転
        def _swap_word(match):
            word = match.group(0)
            lower = word.lower()
            if lower == 'left':
                if word.isupper():
                    return 'RIGHT'
                if word[0].isupper():
                    return 'Right'
                return 'right'
            if lower == 'right':
                if word.isupper():
                    return 'LEFT'
                if word[0].isupper():
                    return 'Left'
                return 'left'
            if lower == 'l':
                return 'R' if word.isupper() else 'r'
            if lower == 'r':
                return 'L' if word.isupper() else 'l'
            return word

        # キャメルケース含む Left⇔Right と区切り付き L⇔R を安全に反転
        pattern = re.compile(
            r'(?<=[a-z0-9_])(Left|Right)(?=[A-Z0-9_.]|$)'
            r'|^(Left|Right)(?=[A-Z0-9_.]|$)'
            r'|(?<![A-Za-z])(Left|Right|LEFT|RIGHT|left|right|L|R|l|r)(?![A-Za-z])'
        )
        flipped = pattern.sub(_swap_word, body)
        if quote_wrapped:
            flipped = '"' + flipped + '"'
        return prefix + flipped

    def flip_search_lr(self):
        """検索欄の左右表記（L ⇔ R / Left ⇔ Right）をワンクリックで反転して再検索する。"""
        raw_text = self.search_line.text().strip()
        if not raw_text:
            return
        tokens = [t for t in raw_text.split(' ') if t]
        flipped_tokens = [self._flip_lr_in_token(t) for t in tokens]
        new_text = ' '.join(flipped_tokens)
        if new_text == raw_text:
            return
        self.search_line.blockSignals(True)
        self.search_line.setText(new_text)
        self.search_line.blockSignals(False)
        self.search_joint_list = flipped_tokens
        self._refresh_column_filter()

    def set_search_side_filter(self, side):
        """検索バーの All / L / R / C サイドフィルタを 1 クリックで切り替える。"""
        side_key = str(side or 'ALL').upper()
        if side_key not in ('ALL', 'L', 'R', 'C'):
            side_key = 'ALL'
        self.search_side_filter = side_key
        btn_map = {
            'ALL': getattr(self, 'search_side_all_but', None),
            'L': getattr(self, 'search_side_l_but', None),
            'R': getattr(self, 'search_side_r_but', None),
            'C': getattr(self, 'search_side_c_but', None),
        }
        for key, btn in btn_map.items():
            if btn is not None:
                btn.blockSignals(True)
                btn.setChecked(key == side_key)
                btn.blockSignals(False)
        self._refresh_column_filter()

    def get_influence_weight_stats(self):
        """現在表示中の頂点データからインフルエンスごとの最大ウェイト値と影響頂点数を集計する。"""
        stats = {}
        if not hasattr(self, 'vtx_row_dict') or not hasattr(self, '_data'):
            return stats
        for row, row_data in self.vtx_row_dict.items():
            if row >= len(self._data):
                continue
            influences = row_data[2]
            weights = self._data[row]
            for inf, w in zip(influences, weights):
                if w > 0.00001:
                    entry = stats.get(inf)
                    if entry is None:
                        stats[inf] = {'max': float(w), 'count': 1}
                    else:
                        if w > entry['max']:
                            entry['max'] = float(w)
                        entry['count'] += 1
        return stats

    def _collect_bound_influences(self):
        """現在対象となっているメッシュの全バインド済みインフルエンス一覧を返す。"""
        if hasattr(self.store_skin_weight, 'all_influences') and self.store_skin_weight.all_influences:
            return copy.copy(self.store_skin_weight.all_influences)
        if self.all_influences:
            return copy.copy(self.all_influences)
        return []

    def open_joint_search_dialog(self):
        """非モーダルの Joints 検索ダイアログを開く（開いている場合は前面化して最新化）。"""
        debug_log('open_joint_search_dialog start')
        influences = self._collect_bound_influences()
        if not influences:
            self.get_set_skin_weight()
            influences = self._collect_bound_influences()
        if not influences:
            debug_log('open_joint_search_dialog no influences')
            self.set_message(msg='- No bound joints found -', error=True)
            return

        current_names = [name for name in self.search_line.text().split(' ') if name != '']
        nearby_names = self.get_selected_joint_short_names()
        weight_stats = self.get_influence_weight_stats()

        win = getattr(self, 'joint_search_dialog', None)
        if win is not None:
            try:
                if win.isVisible():
                    win.update_data(
                        influences,
                        selected_names=current_names,
                        nearby_names=nearby_names,
                        weight_stats=weight_stats,
                        preserve_selection=False,
                    )
                    win.raise_()
                    win.activateWindow()
                    return
            except Exception:
                self.joint_search_dialog = None

        debug_log('open_joint_search_dialog show influences={0} nearby={1}'.format(len(influences), len(nearby_names)))
        self.joint_search_dialog = JointSearchDialog(
            influences,
            selected_names=current_names,
            nearby_names=nearby_names,
            weight_stats=weight_stats,
            parent=self,
        )
        self.joint_search_dialog.show()
        self.joint_search_dialog.raise_()
        self.joint_search_dialog.activateWindow()

    def update_joint_search_dialog(self, force=False):
        """Joints 検索ダイアログが開いている場合に一覧とウェイト統計をリアルタイム更新する。"""
        win = getattr(self, 'joint_search_dialog', None)
        if win is None:
            return
        try:
            if not force and not win.isVisible():
                return
            influences = self._collect_bound_influences()
            nearby_names = self.get_selected_joint_short_names()
            weight_stats = self.get_influence_weight_stats()
            win.update_data(
                influences,
                nearby_names=nearby_names,
                weight_stats=weight_stats,
                preserve_selection=True,
            )
        except Exception:
            self.joint_search_dialog = None

    def open_bone_picker_window(self):
        """Anim Picker 風のボーンピッカー別ウィンドウを開く（開いていれば前面化して最新化）。"""
        influences = self._collect_bound_influences()
        if not influences:
            self.get_set_skin_weight()
            influences = self._collect_bound_influences()
        if not influences:
            self.set_message(msg='- No bound joints found -', error=True)
            return

        win = getattr(self, 'bone_picker_window', None)
        if win is not None:
            try:
                if win.isVisible():
                    win.refresh_from_editor(refresh_positions=True)
                    win.raise_()
                    win.activateWindow()
                    return
            except Exception:
                self.bone_picker_window = None

        self.bone_picker_window = bone_picker_window.BonePickerWindow(self, parent=qt.get_maya_window())
        self.bone_picker_window.refresh_from_editor(refresh_positions=True)
        self.bone_picker_window.show()
        self.bone_picker_window.raise_()
        self.bone_picker_window.activateWindow()

    def update_bone_picker_window(self):
        """ボーンピッカーが開いている場合に最新ウェイト統計・一覧へリアルタイム同期する。"""
        win = getattr(self, 'bone_picker_window', None)
        if win is None:
            return
        try:
            if win.isVisible():
                win.refresh_from_editor(refresh_positions=False)
        except Exception:
            self.bone_picker_window = None

    def get_selected_joint_short_names(self):
        if not hasattr(self, 'selected_items') or not self.selected_items:
            debug_log('get_selected_joint_short_names skip no selected_items')
            return []
        if not hasattr(self, 'vtx_row_dict') or not hasattr(self, 'weight_model'):
            debug_log('get_selected_joint_short_names skip missing data')
            return []
        
        joint_names = set()
        selected_cells = [(item.row(), item.column()) for item in self.selected_items]
        debug_log('get_selected_joint_short_names selected_cells={0}'.format(len(selected_cells)))
        if len(set([row for row, column in selected_cells])) > 100:
            debug_log('get_selected_joint_short_names skip over 100 rows')
            return []
        
        for row, column in selected_cells:
            if column is not None and 0 <= column < len(self.all_influences):
                joint_names.add(self.all_influences[column].split('|')[-1])
            if row not in self.vtx_row_dict:
                continue
            
            row_data = self.vtx_row_dict[row]
            influences = row_data[2]
            if not hasattr(self.weight_model, '_data') or row >= len(self.weight_model._data):
                continue
            weight_list = self.weight_model._data[row]
            for inf_id, weight_value in enumerate(weight_list):
                if weight_value > 0.0001 and inf_id < len(influences):
                    joint_names.add(influences[inf_id].split('|')[-1])
        
        debug_log('get_selected_joint_short_names result={0}'.format(len(joint_names)))
        return sorted(joint_names, key=lambda name: name.upper())

    def set_joint_names_to_search(self, joint_tokens):
        """検索欄を指定ボーン一覧で上書きして即座にテーブルへ反映する。"""
        tokens = [t for t in (joint_tokens or []) if t]
        self.search_line.blockSignals(True)
        self.search_line.setText(' '.join(tokens))
        self.search_line.blockSignals(False)
        self.search_joint_list = tokens
        self._refresh_column_filter()

    def append_joint_names_to_search(self, joint_names):
        debug_log('append_joint_names_to_search count={0}'.format(len(joint_names)))
        if not joint_names:
            return
        current_names = [name for name in self.search_line.text().split(' ') if name != '']
        for name in joint_names:
            if name not in current_names:
                current_names.append(name)
        self.search_line.blockSignals(True)
        self.search_line.setText(' '.join(current_names))
        self.search_line.blockSignals(False)
        self.search_joint_list = current_names
        self._refresh_column_filter()

    def clear_search(self):
        self.search_line.blockSignals(True)
        self.search_line.setText('')
        self.search_line.blockSignals(False)
        self.search_joint_list = []
        self._refresh_column_filter()

    def toggle_keep_bone(self):
        """Keep Bone の ON/OFF 切替時に記憶状態と表示を更新する。"""
        self.keep_bone = self.keep_bone_but.isChecked()
        if not self.keep_bone:
            self.last_selected_influences = []
            self.update_quick_bind_button()
            if self.filter_but.isChecked():
                self.get_set_skin_weight(filter=True)
        else:
            if getattr(self, 'selected_items', None):
                sel_cols = sorted(set(item.column() for item in self.selected_items))
                self.last_selected_influences = [
                    self.all_influences[c]
                    for c in sel_cols
                    if 0 <= c < len(self.all_influences)
                ]
            self.update_quick_bind_button()

    def restore_kept_bone_selection(self):
        """直前に選択していたボーン列を新しい頂点行に対して自動選択する。"""
        if not hasattr(self, 'keep_bone_but') or not self.keep_bone_but.isChecked():
            return False
        kept_infs = getattr(self, 'last_selected_influences', None) or []
        if not kept_infs or not getattr(self, 'all_editable_rows', None):
            return False
        if not hasattr(self, 'inf_column_dict') or not hasattr(self, 'sel_model'):
            return False

        target_cols = [
            self.inf_column_dict[inf]
            for inf in kept_infs
            if inf in self.inf_column_dict
        ]
        if not target_cols:
            return False

        editable_rows = sorted(self.all_editable_rows)
        selection = QItemSelection()
        first_valid_index = None

        for col in target_cols:
            # 連続する行範囲ごとにまとめて QItemSelection へ追加して高速化する
            range_start = None
            range_end = None
            for row in editable_rows:
                node = self.vtx_row_dict[row][6]
                inf_id_list = self.node_influence_id_list_dict.get(node)
                if not inf_id_list or col >= len(inf_id_list) or inf_id_list[col] is None:
                    if range_start is not None:
                        top_idx = self.weight_model.index(range_start, col)
                        bot_idx = self.weight_model.index(range_end, col)
                        selection.select(top_idx, bot_idx)
                        if first_valid_index is None:
                            first_valid_index = top_idx
                        range_start = None
                        range_end = None
                    continue
                if range_start is None:
                    range_start = row
                    range_end = row
                elif row == range_end + 1:
                    range_end = row
                else:
                    top_idx = self.weight_model.index(range_start, col)
                    bot_idx = self.weight_model.index(range_end, col)
                    selection.select(top_idx, bot_idx)
                    if first_valid_index is None:
                        first_valid_index = top_idx
                    range_start = row
                    range_end = row
            if range_start is not None:
                top_idx = self.weight_model.index(range_start, col)
                bot_idx = self.weight_model.index(range_end, col)
                selection.select(top_idx, bot_idx)
                if first_valid_index is None:
                    first_valid_index = top_idx

        if selection.isEmpty() or first_valid_index is None:
            return False

        self._restoring_bone_selection = True
        try:
            self.sel_model.setCurrentIndex(first_valid_index, QItemSelectionModel.NoUpdate)
            self.sel_model.select(selection, QItemSelectionModel.ClearAndSelect)
        finally:
            self._restoring_bone_selection = False
        return True

    def _get_missing_kept_influences(self):
        """記憶中ボーンのうち現在の対象メッシュに未バインドのものを返す。"""
        if not hasattr(self, 'keep_bone_but') or not self.keep_bone_but.isChecked():
            return []
        kept_infs = getattr(self, 'last_selected_influences', None) or []
        hl_nodes = getattr(self, 'hl_nodes', None) or []
        influences_dict = getattr(self, 'influences_dict', None) or {}
        if not kept_infs or not hl_nodes:
            return []

        missing = []
        for inf in kept_infs:
            if not cmds.objExists(inf):
                continue
            for node in hl_nodes:
                if inf not in influences_dict.get(node, []):
                    missing.append(inf)
                    break
        return missing

    def update_quick_bind_button(self):
        """未バインドの記憶ボーンがあるときだけワンクリック追加ボタンを表示する。"""
        if not hasattr(self, 'quick_bind_but'):
            return
        missing = self._get_missing_kept_influences()
        if not missing:
            self.quick_bind_but.setVisible(False)
            return

        short_names = [inf.split('|')[-1].split(':')[-1] for inf in missing]
        if len(short_names) == 1:
            label = '+ Bind: ' + short_names[0]
        else:
            label = '+ Bind: {0} (+{1})'.format(short_names[0], len(short_names) - 1)
        self.quick_bind_but.setText(label)
        self.quick_bind_but.setVisible(True)

    def quick_bind_kept_influences(self):
        """記憶中の未バインドボーンを現在の対象メッシュへ追加し、即座にセル選択する。"""
        missing = self._get_missing_kept_influences()
        hl_nodes = getattr(self, 'hl_nodes', None) or []
        if not missing or not hl_nodes:
            return

        added_any = False
        for node in hl_nodes:
            skin_clusters = cmds.ls(cmds.listHistory(node), type='skinCluster') or []
            if not skin_clusters:
                continue
            current_infs = cmds.ls(cmds.skinCluster(skin_clusters[0], q=True, inf=True) or [], l=True) or []
            to_add = [inf for inf in missing if inf not in current_infs and cmds.objExists(inf)]
            if to_add:
                cmds.skinCluster(skin_clusters[0], e=True, ai=to_add, lw=True, ug=False, wt=0, ps=0)
                added_any = True

        if added_any:
            self.get_set_skin_weight(cycle=True)
            names = ', '.join(inf.split('|')[-1].split(':')[-1] for inf in missing)
            self.set_message(msg='- Bound & Selected : {0} -'.format(names), error=False)

    def _update_child_bone_count_box_style(self):
        """子ボーン表示の有効 / 無効に応じて個数スピンボックスの見た目を切り替える。"""
        if not hasattr(self, 'child_bone_count_box'):
            return
        enabled = bool(getattr(self, 'show_child_bones', False))
        self.child_bone_count_box.setEnabled(enabled)
        if enabled:
            qt.change_widget_color(self.child_bone_count_box, textColor=215, hitxColor=255)
        else:
            qt.change_widget_color(self.child_bone_count_box, textColor=95, hitxColor=95, hibgColor=42)

    def toggle_child_bones(self):
        """子ボーン控えめ表示の ON / OFF を切り替える。"""
        self.show_child_bones = bool(self.child_bone_but.isChecked())
        self._update_child_bone_count_box_style()
        bone_visualizer.set_options(
            show_child_bones=self.show_child_bones,
            child_bone_count=int(getattr(self, 'child_bone_count', 1)),
        )
        self._refresh_column_filter()
        self.update_bone_visualizer()

    def on_child_bone_count_changed(self, value=None):
        """子ボーンの表示個数変更時にテーブル列と 3D Bone Vis を即座に更新する。"""
        if value is None and hasattr(self, 'child_bone_count_box'):
            value = self.child_bone_count_box.value()
        self.child_bone_count = max(1, min(10, int(value or 1)))
        bone_visualizer.set_options(
            show_child_bones=bool(getattr(self, 'show_child_bones', False)),
            child_bone_count=self.child_bone_count,
        )
        if getattr(self, 'show_child_bones', False):
            self._refresh_column_filter()
            self.update_bone_visualizer()

    def _collect_display_child_bones(self, seed_infs, bound_infs, existing_infs):
        """調整中ボーン群からバインド済みかつ未表示の子ボーンを指定個数ぶん収集する。"""
        count = max(1, min(10, int(getattr(self, 'child_bone_count', 1))))
        if not seed_infs or not bound_infs:
            return []
        return collect_descendant_joints_bfs(
            seed_infs,
            allowed_set=bound_infs,
            exclude_set=existing_infs,
            max_count=count,
        )

    def _set_leak_option(self, key, value):
        """不要ウェイト絞り込みの判定オプションを更新し、設定保存と再表示を行う。"""
        setattr(self, key, value)
        if hasattr(self, '_save_ui_prefs_now'):
            self._save_ui_prefs_now()
        if getattr(self, 'leak_filter', False):
            self._refresh_column_filter()

    def toggle_leak_filter(self):
        """不要（巻き込み）ウェイト絞り込みの ON / OFF を切り替える。"""
        enabled = bool(self.leak_filter_but.isChecked())
        self.leak_filter = enabled
        if enabled:
            # 選択列ボーン系統モード用に、現在選択中のボーン列を基準として記憶する
            sel_cols = sorted(set(item.column() for item in (getattr(self, 'selected_items', None) or [])))
            all_infs = getattr(self, 'all_influences', None) or []
            picked = [all_infs[c] for c in sel_cols if 0 <= c < len(all_infs)]
            if picked:
                self.leak_ref_influences = picked
            elif getattr(self, 'last_selected_influences', None):
                self.leak_ref_influences = list(self.last_selected_influences)
        self._refresh_column_filter()

    def select_all_leak_cells(self):
        """テーブル上に絞り込まれている不要（巻き込み）セルをすべて選択する。"""
        if not hasattr(self, 'weight_model') or not hasattr(self, 'sel_model'):
            return
        leak_cells = getattr(self.weight_model, 'leak_cells', None) or set()
        if not leak_cells:
            self.set_message(
                msg=lang.Lang(
                    en='- No leaked weight cells to select -',
                    ja=u'- 選択できる不要ウェイトセルがありません -',
                ).output(),
                error=False,
            )
            return
        selection = QItemSelection()
        first_idx = None
        for row, col in sorted(leak_cells):
            model_idx = self.weight_model.index(row, col)
            if not model_idx.isValid():
                continue
            selection.select(model_idx, model_idx)
            if first_idx is None:
                first_idx = model_idx
        if selection.isEmpty() or first_idx is None:
            return
        self.sel_model.setCurrentIndex(first_idx, QItemSelectionModel.NoUpdate)
        self.sel_model.select(selection, QItemSelectionModel.ClearAndSelect)
        self.set_message(
            msg=lang.Lang(
                en='- Selected {0} leaked cell(s) (Press Delete to set 0.0) -',
                ja=u'- 不要ウェイトセルを {0} 件選択しました（Delete キーで即 0.0 にできます） -',
            ).output().format(len(leak_cells)),
            error=False,
        )

    def pop_leak_filter_menu(self):
        """Leak Wt ボタン右クリック時に不要ウェイト判定条件・しきい値・一括選択メニューを表示する。"""
        menu = QMenu(self)

        branch_act = menu.addAction(
            lang.Lang(
                en='Detect Different Branch Bones (e.g. Neighbor Finger)',
                ja=u'別分岐ボーンを検出（隣の指・別パーツなど親子系統外）',
            ).output()
        )
        branch_act.setCheckable(True)
        branch_act.setChecked(bool(getattr(self, 'leak_check_branch', True)))
        branch_act.triggered.connect(lambda checked: self._set_leak_option('leak_check_branch', checked))

        opp_act = menu.addAction(
            lang.Lang(
                en='Detect Opposite Side Bones (L <-> R)',
                ja=u'反対側ボーンを検出（L ⇔ R 混入）',
            ).output()
        )
        opp_act.setCheckable(True)
        opp_act.setChecked(bool(getattr(self, 'leak_check_opposite', True)))
        opp_act.triggered.connect(lambda checked: self._set_leak_option('leak_check_opposite', checked))

        tiny_act = menu.addAction(
            lang.Lang(
                en='Detect Tiny Weights (< Threshold)',
                ja=u'微小ウェイトを検出（しきい値未満）',
            ).output()
        )
        tiny_act.setCheckable(True)
        tiny_act.setChecked(bool(getattr(self, 'leak_check_tiny', True)))
        tiny_act.triggered.connect(lambda checked: self._set_leak_option('leak_check_tiny', checked))

        th_menu = menu.addMenu(
            lang.Lang(
                en='Tiny Weight Threshold ({0:.0f}%)',
                ja=u'微小ウェイトしきい値（現在 {0:.0f}%）',
            ).output().format(float(getattr(self, 'leak_tiny_threshold', 0.05)) * 100.0)
        )
        th_group = QActionGroup(th_menu)
        th_group.setExclusive(True)
        cur_th = float(getattr(self, 'leak_tiny_threshold', 0.05))
        for th_val, th_lbl in (
            (0.01, '0.01 (1%)'),
            (0.03, '0.03 (3%)'),
            (0.05, '0.05 (5%)'),
            (0.10, '0.10 (10%)'),
        ):
            act = th_menu.addAction(th_lbl)
            act.setCheckable(True)
            act.setChecked(abs(cur_th - th_val) < 1e-6)
            act.triggered.connect(lambda _=False, v=th_val: self._set_leak_option('leak_tiny_threshold', v))
            th_group.addAction(act)

        menu.addSeparator()

        ref_act = menu.addAction(
            lang.Lang(
                en='Strict Mode: Anything Outside Selected Bone Lineage',
                ja=u'厳密モード：選択ボーン（およびその親子）以外をすべて不要とする',
            ).output()
        )
        ref_act.setCheckable(True)
        ref_act.setChecked(bool(getattr(self, 'leak_ref_mode', False)))
        ref_act.triggered.connect(lambda checked: self._set_leak_option('leak_ref_mode', checked))

        menu.addSeparator()

        sel_all_act = menu.addAction(
            lang.Lang(
                en='Select All Detected Leak Cells',
                ja=u'検出された不要セルをすべて選択',
            ).output()
        )
        has_leaks = bool(
            hasattr(self, 'weight_model')
            and getattr(self.weight_model, 'leak_cells', None)
        )
        sel_all_act.setEnabled(has_leaks)
        sel_all_act.triggered.connect(self.select_all_leak_cells)

        exec_func = getattr(menu, 'exec_', None) or getattr(menu, 'exec')
        exec_func(QCursor.pos())

    def _detect_unwanted_weight_cells(self):
        """現在の表示頂点から不要（巻き込み）ウェイトを持つ行・ボーン・セル集合を検出する。"""
        check_branch = bool(getattr(self, 'leak_check_branch', True))
        check_opposite = bool(getattr(self, 'leak_check_opposite', True))
        check_tiny = bool(getattr(self, 'leak_check_tiny', True))
        tiny_threshold = float(getattr(self, 'leak_tiny_threshold', 0.05))
        use_ref_mode = bool(getattr(self, 'leak_ref_mode', False))
        ref_bones = list(getattr(self, 'leak_ref_influences', None) or [])

        eps = 1e-6
        side_cache = {}

        def _get_side(inf_path):
            side = side_cache.get(inf_path)
            if side is None:
                side = detect_bone_side(inf_path)
                side_cache[inf_path] = side
            return side

        leak_rows = set()
        leak_infs = set()
        leak_cell_keys = set()

        for row, row_data in (getattr(self, 'vtx_row_dict', None) or {}).items():
            if row >= len(self._data):
                continue
            vtx_id = row_data[0]
            influences = row_data[2]
            node = row_data[6]
            weights = self._data[row]

            nonzero = []
            for inf, w in zip(influences, weights):
                if w > eps:
                    nonzero.append((inf, float(w)))
            if not nonzero:
                continue

            if use_ref_mode and ref_bones:
                for inf, w in nonzero:
                    if not any(is_same_joint_lineage(ref_b, inf) for ref_b in ref_bones):
                        leak_rows.add(row)
                        leak_infs.add(inf)
                        leak_cell_keys.add((node, vtx_id, inf))
                continue

            if len(nonzero) < 2:
                continue

            # 各頂点で最もウェイトが大きいボーンを主ボーンとして判定する
            primary_inf, _primary_w = max(nonzero, key=lambda pair: pair[1])
            primary_side = _get_side(primary_inf)

            for inf, w in nonzero:
                if inf == primary_inf:
                    continue
                is_unwanted = False
                if check_branch and (not is_same_joint_lineage(primary_inf, inf)):
                    is_unwanted = True
                if (not is_unwanted) and check_opposite:
                    inf_side = _get_side(inf)
                    if primary_side in ('L', 'R') and inf_side in ('L', 'R') and primary_side != inf_side:
                        is_unwanted = True
                if (not is_unwanted) and check_tiny and w < tiny_threshold:
                    is_unwanted = True

                if is_unwanted:
                    leak_rows.add(row)
                    leak_infs.add(inf)
                    leak_cell_keys.add((node, vtx_id, inf))

        return leak_rows, leak_infs, leak_cell_keys

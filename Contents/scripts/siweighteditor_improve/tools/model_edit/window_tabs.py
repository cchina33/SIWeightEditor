# -*- coding: utf-8 -*-
"""ツールボックスのログウィンドウ・タブ表示／順序／作業フェーズ管理 Mixin。"""

from ... import lang
from ... import qt
from ...qt import *
from .core import load_model_edit_prefs, save_model_edit_prefs

# 各タブの表示・非表示設定（True: 表示 / False: 非表示）
TAB_VISIBILITY = {
    "model_bone": True,
    "pose_edit": True,
    "cleanup": True,
    "joint_orient": True,
    "helper_bone": True,
    "vtx_check_backface": True,
    "bind_skin": True,
    "bind_mirror": True,
    "weight_analyzer": False,
}

# 各タブの所属作業フェーズ（model_rig: モデル・リグ修正 / weight: ウェイト作業）
TAB_PHASE_MAP = {
    "model_bone": "model_rig",
    "pose_edit": "model_rig",
    "cleanup": "model_rig",
    "joint_orient": "model_rig",
    "helper_bone": "model_rig",
    "vtx_check_backface": "model_rig",
    "bind_skin": "weight",
    "bind_mirror": "weight",
    "weight_analyzer": "weight",
}


class ModelEditLogWindow(qt.SubWindow):
    """モデリング・ボーン修正およびクリーンアップの詳細履歴を表示する専用ログウィンドウ。"""

    WINDOW_TITLE = "Model Edit Log - SIWeightEditor Improve"
    WINDOW_OBJECT_NAME = "SIWeightEditorImproveModelEditLogWindow"

    def __init__(self, owner_window):
        super(ModelEditLogWindow, self).__init__(parent=qt.get_maya_window())
        self.owner = owner_window
        self.setWindowTitle(
            lang.Lang(
                en="Model Edit Log - SIWeightEditor Improve",
                ja=u"モデル修正ログ - SIWeightEditor Improve",
            ).output()
        )
        self.setObjectName(self.WINDOW_OBJECT_NAME)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(620, 380)

        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.log_text = QPlainTextEdit(self)
        self.log_text.setReadOnly(True)
        self.log_text.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.log_text.setStyleSheet(
            "QPlainTextEdit { background-color: #24262b; color: #dcdcdc; border: 1px solid #3c4048; }"
        )
        layout.addWidget(self.log_text, 1)

        btn_row = QHBoxLayout()
        self.clear_but = QPushButton(lang.Lang(en="Clear Log", ja=u"ログをクリア").output())
        self.clear_but.clicked.connect(self._on_clear_clicked)
        btn_row.addWidget(self.clear_but)

        btn_row.addStretch(1)

        self.close_but = QPushButton(lang.Lang(en="Close", ja=u"閉じる").output())
        self.close_but.clicked.connect(self.close)
        btn_row.addWidget(self.close_but)
        layout.addLayout(btn_row)

    def set_entries(self, entries):
        self.log_text.setPlainText("\n\n".join(entries))
        sb = self.log_text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def append_entry(self, entry_text):
        if self.log_text.toPlainText():
            self.log_text.appendPlainText("")
        self.log_text.appendPlainText(entry_text)
        sb = self.log_text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _on_clear_clicked(self):
        self.log_text.clear()
        if self.owner is not None:
            self.owner.clear_log_entries()

    def closeEvent(self, event):
        if self.owner is not None and getattr(self.owner, "log_window", None) is self:
            self.owner.log_window = None
        super(ModelEditLogWindow, self).closeEvent(event)


def _notify_startup_splash(splash, ratio, message=""):
    """起動画面インスタンスが渡されている場合に進捗率とステップ文言を安全に更新する。"""
    if splash is None:
        return
    try:
        if hasattr(splash, "update_step"):
            splash.update_step(ratio, message)
    except Exception:
        pass



class ModelEditTabManagerMixin(object):
    """作業フェーズ切替・タブ順序保存・タブ表示/非表示制御 Mixin。"""

    def get_current_tab_key(self):
        """現在アクティブなタブのキー名を返す。"""
        if not hasattr(self, "tabs"):
            return None
        cur_w = self.tabs.currentWidget()
        for key, entry in self._tab_entries.items():
            if entry.get("widget") is cur_w:
                return key
        return None

    def select_tab_by_key(self, tab_key):
        """指定したキー名のタブが表示中であればアクティブにする。"""
        if not tab_key or tab_key not in self._tab_entries:
            return
        widget = self._tab_entries[tab_key]["widget"]
        idx = self.tabs.indexOf(widget)
        if idx >= 0:
            if (not hasattr(self.tabs, "isTabVisible")) or self.tabs.isTabVisible(idx):
                self.tabs.setCurrentIndex(idx)

    def jump_to_tab_by_key(self, tab_key):
        """指定したタブへ切り替える（フェーズ外・非表示設定だった場合は自動で表示状態へ切り替えてアクティブ化）。"""
        if not tab_key or tab_key not in self._tab_entries:
            return False
        target_phase = TAB_PHASE_MAP.get(tab_key, "model_rig")
        if self._work_phase != "all" and self._work_phase != target_phase:
            self.set_work_phase(target_phase, save_pref=True, show_status=False)
        if not bool(self._tab_visibility.get(tab_key, True)):
            self.set_user_tab_visible(tab_key, True)
        self.select_tab_by_key(tab_key)
        return self.get_current_tab_key() == tab_key

    def _update_phase_bar_ui(self):
        """上部作業フェーズ切替バーのトグル配色と件数表示ラベルを最新状態へ更新する。"""
        if not hasattr(self, "_phase_buttons"):
            return
        cur = self._work_phase
        for key, btn in self._phase_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(key == cur)
            btn.blockSignals(False)

        if cur == "all":
            qt.change_button_color(self.phase_all_but, textColor=[255, 255, 255], bgColor=[78, 88, 110])
        else:
            qt.change_button_color(self.phase_all_but, textColor=[200, 206, 216], bgColor=[54, 58, 66])

        if cur == "model_rig":
            qt.change_button_color(self.phase_model_but, textColor=[255, 255, 255], bgColor=[46, 98, 152])
        else:
            qt.change_button_color(self.phase_model_but, textColor=[155, 206, 255], bgColor=[46, 56, 70])

        if cur == "weight":
            qt.change_button_color(self.phase_weight_but, textColor=[255, 255, 255], bgColor=[44, 114, 78])
        else:
            qt.change_button_color(self.phase_weight_but, textColor=[148, 228, 182], bgColor=[44, 60, 52])

        if hasattr(self, "phase_info_label"):
            eff_keys = self.get_effective_visible_tab_keys()
            m_cnt = sum(1 for k in eff_keys if TAB_PHASE_MAP.get(k) == "model_rig")
            w_cnt = sum(1 for k in eff_keys if TAB_PHASE_MAP.get(k) == "weight")
            if cur == "model_rig":
                self.phase_info_label.setText(
                    lang.Lang(
                        en="Model / Rig tabs ({0})",
                        ja=u"モデル・リグ修正タブのみ表示 ({0})",
                    ).output().format(m_cnt)
                )
            elif cur == "weight":
                self.phase_info_label.setText(
                    lang.Lang(
                        en="Weight Work tabs ({0})",
                        ja=u"ウェイト作業タブのみ表示 ({0})",
                    ).output().format(w_cnt)
                )
            else:
                self.phase_info_label.setText(
                    lang.Lang(
                        en="Blue: Model/Rig ({0}) | Green: Weight ({1})",
                        ja=u"青:モデル・リグ({0}) / 緑:ウェイト({1})",
                    ).output().format(m_cnt, w_cnt)
                )

    def _apply_tab_phase_styles(self):
        """各タブ見出しの文字色とツールチップを所属作業フェーズに応じて色分け適用する。"""
        if not hasattr(self, "tabs"):
            return
        tab_bar = self.tabs.tabBar()
        model_color = QColor(145, 204, 255)
        weight_color = QColor(140, 232, 180)
        for key, entry in self._tab_entries.items():
            widget = entry.get("widget")
            idx = self.tabs.indexOf(widget)
            if idx < 0:
                continue
            phase = entry.get("phase") or TAB_PHASE_MAP.get(key, "model_rig")
            if phase == "weight":
                tab_bar.setTabTextColor(idx, weight_color)
                tip = lang.Lang(
                    en="[Weight Work] {0}",
                    ja=u"【ウェイト作業】{0}",
                ).output().format(entry["label"])
            else:
                tab_bar.setTabTextColor(idx, model_color)
                tip = lang.Lang(
                    en="[Model / Rig Edit] {0}",
                    ja=u"【モデル・リグ修正】{0}",
                ).output().format(entry["label"])
            self.tabs.setTabToolTip(idx, tip)

    def get_effective_visible_tab_keys(self):
        """ユーザー表示設定と現在の作業フェーズの両方を反映した実表示タブキー一覧を返す。"""
        phase = getattr(self, "_work_phase", "all")
        phase_keys = [
            k for k in self._tab_order
            if phase == "all" or TAB_PHASE_MAP.get(k, "model_rig") == phase
        ]
        eff = [k for k in phase_keys if bool(self._tab_visibility.get(k, True))]
        # 選択中フェーズ内のタブがすべてユーザー非表示だった場合は先頭 1 タブを保護表示する
        if not eff and phase_keys:
            eff = [phase_keys[0]]
        return eff

    def set_work_phase(self, phase, save_pref=True, show_status=True):
        """作業フェーズ（all / model_rig / weight）を切り替え、該当タブ群の表示と配色を更新する。"""
        phase_key = str(phase or "all").lower()
        if phase_key not in ("all", "model_rig", "weight"):
            phase_key = "all"
        self._work_phase = phase_key
        if save_pref:
            save_model_edit_prefs({"work_phase": phase_key})
        self._apply_effective_tab_visibility()
        self._update_phase_bar_ui()
        if show_status:
            phase_labels = {
                "all": lang.Lang(en="All Tabs", ja=u"すべて表示").output(),
                "model_rig": lang.Lang(en="Model / Rig Edit", ja=u"モデル・リグ修正").output(),
                "weight": lang.Lang(en="Weight Work", ja=u"ウェイト作業").output(),
            }
            self._set_status(
                lang.Lang(
                    en="Work Phase switched to: {0}",
                    ja=u"作業フェーズを「{0}」へ切り替えました。",
                ).output().format(phase_labels.get(phase_key, phase_key)),
                error=False,
            )

    def _resolve_initial_tab_order(self, default_keys):
        """保存済みタブ順序と既定タブ一覧を安全にマージし、欠落・重複のない順序を返す。"""
        valid_set = set(default_keys)
        saved_order = load_model_edit_prefs().get("tab_order") or []
        merged = []
        seen = set()
        if isinstance(saved_order, (list, tuple)):
            for key in saved_order:
                key_str = str(key)
                if key_str in valid_set and key_str not in seen:
                    seen.add(key_str)
                    merged.append(key_str)
        for key in default_keys:
            if key not in seen:
                seen.add(key)
                merged.append(key)
        return merged

    def _sync_tab_order_from_widget(self):
        """QTabWidget 上の現在のタブ配置から _tab_order を最新状態へ同期する。"""
        if not hasattr(self, "tabs"):
            return list(self._tab_order)
        widget_to_key = {
            entry["widget"]: key
            for key, entry in self._tab_entries.items()
            if entry.get("widget") is not None
        }
        present_order = []
        for idx in range(self.tabs.count()):
            w = self.tabs.widget(idx)
            key = widget_to_key.get(w)
            if key and key not in present_order:
                present_order.append(key)

        # PySide2 互換フォールバック等で一時的に外れている非表示タブがあれば順序を補完する
        for key in self._tab_order:
            if key not in present_order and key in self._tab_entries:
                present_order.append(key)
        for key in self._default_tab_order:
            if key not in present_order and key in self._tab_entries:
                present_order.append(key)

        self._tab_order = present_order
        return list(self._tab_order)

    def _on_tab_moved(self, _from_index, _to_index):
        """ユーザーがタブ見出しをドラッグ＆ドロップで並べ替えたときに順序を自動保存する。"""
        if getattr(self, "_reordering_tabs", False):
            return
        new_order = self._sync_tab_order_from_widget()
        save_model_edit_prefs({"tab_order": new_order})
        self._apply_tab_phase_styles()
        self._set_status(
            lang.Lang(
                en="Tab order updated (saved).",
                ja=u"タブの並び順を変更しました（設定を保存済み）。",
            ).output(),
            error=False,
        )

    def apply_tab_order(self, order_keys):
        """指定したキー順序へタブ配置を再整列し、アクティブタブと表示状態を維持する。"""
        if not hasattr(self, "tabs"):
            return
        valid_set = set(self._tab_entries.keys())
        target_order = []
        seen = set()
        for key in (order_keys or []):
            key_str = str(key)
            if key_str in valid_set and key_str not in seen:
                seen.add(key_str)
                target_order.append(key_str)
        for key in self._default_tab_order:
            if key in valid_set and key not in seen:
                seen.add(key)
                target_order.append(key)

        cur_tab_key = self.get_current_tab_key()
        tab_bar = self.tabs.tabBar()
        self._reordering_tabs = True
        try:
            target_idx = 0
            for key in target_order:
                widget = self._tab_entries[key]["widget"]
                cur_idx = self.tabs.indexOf(widget)
                if cur_idx < 0:
                    continue
                if cur_idx != target_idx:
                    tab_bar.moveTab(cur_idx, target_idx)
                target_idx += 1
            self._tab_order = list(target_order)
        finally:
            self._reordering_tabs = False

        self.apply_tab_visibility(self._tab_visibility)
        if cur_tab_key:
            self.select_tab_by_key(cur_tab_key)

    def reset_user_tab_order(self):
        """タブの並び順を既定順序へ戻して設定ファイルへ保存する。"""
        self.apply_tab_order(self._default_tab_order)
        save_model_edit_prefs({"tab_order": []})
        self._set_status(
            lang.Lang(
                en="Tab order restored to default.",
                ja=u"タブの並び順を既定の順序へ戻しました。",
            ).output(),
            error=False,
        )

    def _resolve_initial_tab_visibility(self):
        """コード側の TAB_VISIBILITY と保存済みユーザー設定を合成し、最低 1 タブ表示を保証する。"""
        merged = {}
        for key in self._tab_order:
            merged[key] = bool(TAB_VISIBILITY.get(key, True))

        saved_tv = load_model_edit_prefs().get("tab_visibility") or {}
        if isinstance(saved_tv, dict):
            for key in self._tab_order:
                if key in saved_tv:
                    merged[key] = bool(saved_tv[key])

        if self._tab_order and not any(merged.get(k, False) for k in self._tab_order):
            for key in self._tab_order:
                merged[key] = bool(TAB_VISIBILITY.get(key, True))
            if not any(merged.get(k, False) for k in self._tab_order):
                merged[self._tab_order[0]] = True
        return merged

    def get_visible_tab_keys(self):
        """現在表示状態になっているタブキー一覧を登録順で返す。"""
        return [k for k in self._tab_order if bool(self._tab_visibility.get(k, True))]

    def _ensure_active_tab_visible(self):
        """現在選択中のタブが非表示になっている場合、最初の表示中タブへアクティブを切り替える。"""
        if not hasattr(self, "tabs"):
            return
        if hasattr(self.tabs, "isTabVisible"):
            cur_idx = self.tabs.currentIndex()
            if cur_idx < 0 or not self.tabs.isTabVisible(cur_idx):
                for i in range(self.tabs.count()):
                    if self.tabs.isTabVisible(i):
                        self.tabs.setCurrentIndex(i)
                        break

    def _update_tab_visibility_button_label(self):
        """下部の「タブ表示」ボタン表記と配色を現在の表示タブ数に合わせて更新する。"""
        if not hasattr(self, "tab_visibility_but"):
            return
        total = len(self._tab_order)
        visible_cnt = len(self.get_visible_tab_keys())
        if visible_cnt < total:
            self.tab_visibility_but.setText(
                lang.Lang(
                    en="Tabs ({0}/{1})",
                    ja=u"タブ表示 ({0}/{1})",
                ).output().format(visible_cnt, total)
            )
            qt.change_button_color(self.tab_visibility_but, textColor=[255, 255, 255], bgColor=[78, 96, 134])
        else:
            self.tab_visibility_but.setText(
                lang.Lang(en="Tabs", ja=u"タブ表示").output()
            )
            qt.change_button_color(self.tab_visibility_but, textColor=[210, 214, 222], bgColor=[66, 70, 78])

    def _build_tab_visibility_menu(self, clicked_tab_key=None):
        """タブの表示・非表示を切り替えるポップアップメニューを構築して返す。"""
        menu = QMenu(self)
        visible_keys = self.get_visible_tab_keys()
        only_one_visible = len(visible_keys) <= 1

        if clicked_tab_key and clicked_tab_key in self._tab_entries:
            if bool(self._tab_visibility.get(clicked_tab_key, True)):
                label = self._tab_entries[clicked_tab_key]["label"]
                hide_act = menu.addAction(
                    lang.Lang(
                        en="Hide '{0}'",
                        ja=u"このタブを非表示（{0}）",
                    ).output().format(label)
                )
                hide_act.setEnabled(not only_one_visible)
                hide_act.triggered.connect(
                    lambda _=False, k=clicked_tab_key: self.set_user_tab_visible(k, False)
                )
                menu.addSeparator()

        # カテゴリ（作業フェーズ）ごとに区切ってタブ一覧を表示する
        phase_sections = [
            (
                "model_rig",
                lang.Lang(en="--- Model / Rig Edit ---", ja=u"--- モデル・リグ修正 ---").output(),
            ),
            (
                "weight",
                lang.Lang(en="--- Weight Work ---", ja=u"--- ウェイト作業 ---").output(),
            ),
        ]
        for p_key, p_header in phase_sections:
            sec_keys = [k for k in self._tab_order if TAB_PHASE_MAP.get(k, "model_rig") == p_key]
            if not sec_keys:
                continue
            hdr_act = menu.addAction(p_header)
            hdr_act.setEnabled(False)
            for key in sec_keys:
                entry = self._tab_entries[key]
                is_vis = bool(self._tab_visibility.get(key, True))
                act = menu.addAction(entry["label"])
                act.setCheckable(True)
                act.setChecked(is_vis)
                if is_vis and only_one_visible:
                    act.setEnabled(False)
                act.toggled.connect(
                    lambda checked, k=key: self.set_user_tab_visible(k, checked)
                )

        menu.addSeparator()
        if getattr(self, "_work_phase", "all") != "all":
            show_all_phase_act = menu.addAction(
                lang.Lang(
                    en="Switch Work Phase to 'All'",
                    ja=u"作業フェーズを「すべて」へ戻す",
                ).output()
            )
            show_all_phase_act.triggered.connect(lambda _=False: self.set_work_phase("all", save_pref=True, show_status=True))

        reset_order_act = menu.addAction(
            lang.Lang(
                en="Reset Tab Order to Default",
                ja=u"並び順を既定へ戻す",
            ).output()
        )
        reset_order_act.setEnabled(list(self._tab_order) != list(self._default_tab_order))
        reset_order_act.triggered.connect(lambda _=False: self.reset_user_tab_order())

        reset_act = menu.addAction(
            lang.Lang(
                en="Show All Tabs (Reset Default)",
                ja=u"すべて表示（既定へ戻す）",
            ).output()
        )
        reset_act.triggered.connect(lambda _=False: self.reset_user_tab_visibility())
        return menu

    def _exec_popup_menu(self, menu, global_pos):
        """PySide6 / PySide2 互換でポップアップメニューを実行する。"""
        exec_fn = getattr(menu, "exec", None) or getattr(menu, "exec_", None)
        if exec_fn is not None:
            exec_fn(global_pos)

    def _show_tab_visibility_menu(self):
        """下部の「タブ表示」ボタンの上側へタブ表示設定メニューを開く。"""
        menu = self._build_tab_visibility_menu(clicked_tab_key=None)
        hint_h = menu.sizeHint().height()
        pos = self.tab_visibility_but.mapToGlobal(QPoint(0, -hint_h))
        self._exec_popup_menu(menu, pos)

    def _on_tab_bar_context_menu(self, pos):
        """タブ見出し上で右クリックされたときに非表示・再表示コンテキストメニューを開く。"""
        tab_bar = self.tabs.tabBar()
        tab_idx = tab_bar.tabAt(pos)
        clicked_key = None
        if tab_idx >= 0:
            widget = self.tabs.widget(tab_idx)
            for key, entry in self._tab_entries.items():
                if entry.get("widget") is widget:
                    clicked_key = key
                    break
        menu = self._build_tab_visibility_menu(clicked_tab_key=clicked_key)
        self._exec_popup_menu(menu, tab_bar.mapToGlobal(pos))

    def set_user_tab_visible(self, tab_key, visible):
        """ユーザー操作によるタブ表示・非表示を適用し、安全ガード付きで設定ファイルへ保存する。"""
        if tab_key not in self._tab_entries:
            raise KeyError("Unknown tab key: {0} (valid: {1})".format(tab_key, ", ".join(self._tab_order)))
        target_vis = bool(visible)
        visible_keys = self.get_visible_tab_keys()
        if (not target_vis) and (tab_key in visible_keys) and (len(visible_keys) <= 1):
            self._set_status(
                lang.Lang(
                    en="At least one tab must remain visible.",
                    ja=u"最低 1 つのタブは表示状態のままにする必要があります。",
                ).output(),
                error=True,
            )
            return False

        self.set_tab_visible(tab_key, target_vis)
        self._ensure_active_tab_visible()
        save_model_edit_prefs({"tab_visibility": dict(self._tab_visibility)})
        self._update_tab_visibility_button_label()

        label = self._tab_entries[tab_key]["label"]
        if target_vis:
            self._set_status(
                lang.Lang(
                    en="Tab '{0}' is now visible (saved).",
                    ja=u"タブ「{0}」を表示しました（設定を保存済み）。",
                ).output().format(label),
                error=False,
            )
        else:
            self._set_status(
                lang.Lang(
                    en="Tab '{0}' hidden. Restore anytime from the 'Tabs' button.",
                    ja=u"タブ「{0}」を非表示にしました（下部の「タブ表示」ボタンからいつでも戻せます）。",
                ).output().format(label),
                error=False,
            )
        return True

    def reset_user_tab_visibility(self):
        """ユーザーによるタブ非表示設定を解除し、既定（全表示）へ戻して保存する。"""
        default_map = {}
        for key in self._tab_order:
            default_map[key] = bool(TAB_VISIBILITY.get(key, True))
        if self._tab_order and not any(default_map.values()):
            default_map[self._tab_order[0]] = True

        self.apply_tab_visibility(default_map)
        save_model_edit_prefs({"tab_visibility": {}})
        self._update_tab_visibility_button_label()
        self._set_status(
            lang.Lang(
                en="All tabs restored to default visibility.",
                ja=u"すべてのタブを既定の表示状態へ戻しました。",
            ).output(),
            error=False,
        )

    def _apply_effective_tab_visibility(self):
        """ユーザー表示設定と作業フェーズを合成し、QTabWidget 上の表示状態・色分けを一括反映する。"""
        if not hasattr(self, "tabs"):
            return
        eff_set = set(self.get_effective_visible_tab_keys())
        for key in self._tab_order:
            entry = self._tab_entries[key]
            widget = entry["widget"]
            should_show = key in eff_set
            if hasattr(self.tabs, "setTabVisible"):
                idx = self.tabs.indexOf(widget)
                if idx >= 0:
                    self.tabs.setTabVisible(idx, should_show)
            else:
                idx = self.tabs.indexOf(widget)
                if should_show and idx < 0:
                    insert_pos = 0
                    for k in self._tab_order:
                        if k == key:
                            break
                        if self.tabs.indexOf(self._tab_entries[k]["widget"]) >= 0:
                            insert_pos += 1
                    self.tabs.insertTab(insert_pos, widget, entry["label"])
                elif (not should_show) and idx >= 0:
                    self.tabs.removeTab(idx)

        self._apply_tab_phase_styles()
        self._ensure_active_tab_visible()
        self._update_tab_visibility_button_label()
        self._update_phase_bar_ui()

    def set_tab_visible(self, tab_key, visible):
        """指定したキーのタブの表示・非表示を Python から切り替える。"""
        if tab_key not in self._tab_entries:
            raise KeyError("Unknown tab key: {0} (valid: {1})".format(tab_key, ", ".join(self._tab_order)))
        self._tab_visibility[tab_key] = bool(visible)
        self._apply_effective_tab_visibility()

    def apply_tab_visibility(self, visibility_map=None):
        """辞書（TAB_VISIBILITY 形式）に基づいて全タブの表示・非表示を一括適用する。"""
        target_map = visibility_map if visibility_map is not None else TAB_VISIBILITY
        for key in self._tab_order:
            if key in target_map:
                self._tab_visibility[key] = bool(target_map[key])
        self._apply_effective_tab_visibility()

# -*- coding: utf-8 -*-
"""モデル修正の開始・完了時に処理内容・％・残り時間・プログレスバーを表示し自動クローズする進捗ウィンドウ。"""

import math
import time

from ... import lang
from ... import qt
from ...qt import *


def format_duration_mmss(seconds):
    """秒数を MM:SS（1 時間以上は H:MM:SS）形式の文字列へ整形して返す。"""
    if seconds is None:
        return "--:--"
    sec_int = max(0, int(math.ceil(float(seconds))))
    hours, rem = divmod(sec_int, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return "{0}:{1:02d}:{2:02d}".format(hours, minutes, secs)
    return "{0:02d}:{1:02d}".format(minutes, secs)


def estimate_remaining_seconds(elapsed_sec, ratio):
    """経過時間と進捗率（0.0〜1.0）から推定残り秒数を算出する（算出不可時は None）。"""
    r = float(ratio)
    elapsed = max(0.0, float(elapsed_sec))
    if r >= 0.9999:
        return 0.0
    if r <= 0.005 or elapsed < 0.05:
        return None
    return max(0.0, elapsed * (1.0 - r) / r)


class ModelEditProgressDialog(QDialog):
    """処理内容・進捗％・経過／残り時間・プログレスバーを表示し、完了時に自動で閉じる進捗ウィンドウ。"""

    def __init__(self, title, total_items=1, parent=None):
        host_parent = parent if parent is not None else qt.get_maya_window()
        super(ModelEditProgressDialog, self).__init__(host_parent)
        self._owner_widget = parent
        self._total_items = max(0, int(total_items))
        self._start_time = time.perf_counter()
        self._last_pump_time = 0.0
        self._last_ratio = 0.0
        self._last_message = ""
        self._closed = False

        self.setWindowTitle(title)
        self.setObjectName("SIWeightEditorImproveModelEditProgressDialog")
        self.setWindowFlags(
            (self.windowFlags() | Qt.Dialog | Qt.WindowTitleHint | Qt.CustomizeWindowHint)
            & ~Qt.WindowCloseButtonHint
            & ~Qt.WindowContextHelpButtonHint
        )
        self.setWindowModality(Qt.NonModal)
        self.setMinimumWidth(440)
        self.setMaximumWidth(560)
        self.setAttribute(Qt.WA_DeleteOnClose, True)

        self._init_ui(title)

    def _init_ui(self, title):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        self.header_label = QLabel(title, self)
        self.header_label.setStyleSheet("font-weight: bold; font-size: 13px; color: #e8eef6;")
        layout.addWidget(self.header_label)

        self.step_label = QLabel(
            lang.Lang(en="Preparing...", ja=u"処理を準備しています...").output(),
            self,
        )
        self.step_label.setWordWrap(True)
        self.step_label.setMinimumHeight(32)
        self.step_label.setStyleSheet("color: #cfd8e3;")
        layout.addWidget(self.step_label)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setFixedHeight(22)
        self.progress_bar.setStyleSheet(
            "QProgressBar {"
            "  border: 1px solid #4c5666;"
            "  border-radius: 3px;"
            "  background-color: #252930;"
            "  color: #f0f4f8;"
            "  text-align: center;"
            "  font-weight: bold;"
            "}"
            "QProgressBar::chunk {"
            "  background-color: #4b8fe2;"
            "  border-radius: 2px;"
            "}"
        )
        layout.addWidget(self.progress_bar)

        info_row = QHBoxLayout()
        info_row.setContentsMargins(0, 0, 0, 0)
        info_row.setSpacing(8)

        self.percent_count_label = QLabel("0%", self)
        self.percent_count_label.setStyleSheet("color: #a9d1ff; font-weight: bold;")
        info_row.addWidget(self.percent_count_label, 1)

        self.time_label = QLabel("", self)
        self.time_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.time_label.setStyleSheet("color: #c2cad6;")
        info_row.addWidget(self.time_label, 1)
        layout.addLayout(info_row)

        self.adjustSize()

    def _center_on_parent(self):
        """親ウィンドウ（未指定時は Maya 本体）の中央へウィンドウを配置する。"""
        ref_widget = self._owner_widget if self._owner_widget is not None else qt.get_maya_window()
        if ref_widget is None:
            return
        try:
            ref_geo = ref_widget.frameGeometry()
            if ref_geo.isValid() and ref_geo.width() > 0 and ref_geo.height() > 0:
                my_geo = self.frameGeometry()
                my_geo.moveCenter(ref_geo.center())
                self.move(my_geo.topLeft())
        except Exception:
            pass

    def showEvent(self, event):
        super(ModelEditProgressDialog, self).showEvent(event)
        try:
            qt.attach_maya_window_owner(self)
        except Exception:
            pass
        self._center_on_parent()

    def open_progress(self):
        """進捗ウィンドウを表示して初回描画を確定させる。"""
        self._start_time = time.perf_counter()
        self._last_pump_time = 0.0
        self._last_ratio = 0.0
        self.show()
        self.raise_()
        self._pump_events()

    def _pump_events(self):
        """処理中の誤クリックを遮断しつつ Qt の再描画イベントを安全に反映する。"""
        app = QApplication.instance()
        if app is not None:
            try:
                app.processEvents(QEventLoop.ExcludeUserInputEvents)
            except Exception:
                try:
                    app.processEvents()
                except Exception:
                    pass

    def update_progress(
        self,
        ratio,
        message="",
        current_item=None,
        total_items=None,
        force=False,
    ):
        """進捗率・処理内容・件数・経過／推定残り時間を更新して画面へ反映する。"""
        if self._closed:
            return
        clamped = max(0.0, min(1.0, float(ratio)))
        if clamped < self._last_ratio:
            clamped = self._last_ratio
        self._last_ratio = clamped

        if total_items is not None:
            self._total_items = max(0, int(total_items))

        now = time.perf_counter()
        msg_str = str(message or "")
        msg_changed = (msg_str != self._last_message)
        if (not force) and (not msg_changed) and ((now - self._last_pump_time) < 0.04) and (clamped < 1.0):
            return

        self._last_message = msg_str
        self._last_pump_time = now

        bar_val = int(round(clamped * 1000.0))
        pct_int = int(round(clamped * 100.0))
        self.progress_bar.setValue(bar_val)
        if msg_str:
            self.step_label.setText(msg_str)

        if self._total_items > 0 and current_item is not None:
            cur_idx = max(0, min(self._total_items, int(current_item)))
            self.percent_count_label.setText(
                lang.Lang(
                    en="{0}%  ({1} / {2} meshes)",
                    ja=u"{0}% （{1} / {2} メッシュ）",
                ).output().format(pct_int, cur_idx, self._total_items)
            )
        else:
            self.percent_count_label.setText("{0}%".format(pct_int))

        elapsed = max(0.0, now - self._start_time)
        elapsed_str = format_duration_mmss(elapsed)
        rem_sec = estimate_remaining_seconds(elapsed, clamped)
        if clamped >= 0.9999:
            rem_str = lang.Lang(en="Done", ja=u"完了").output()
        elif rem_sec is None:
            rem_str = lang.Lang(en="Calculating...", ja=u"計算中...").output()
        else:
            rem_str = lang.Lang(en="~{0}", ja=u"約 {0}").output().format(format_duration_mmss(rem_sec))

        self.time_label.setText(
            lang.Lang(
                en="Elapsed: {0}  |  Remaining: {1}",
                ja=u"経過: {0} ｜ 残り: {1}",
            ).output().format(elapsed_str, rem_str)
        )
        self._pump_events()

    def finish_and_close(self, final_message=None):
        """進捗を 100% へ更新してから進捗ウィンドウを自動で閉じる。"""
        if self._closed:
            return
        try:
            if final_message:
                self.update_progress(
                    1.0,
                    message=final_message,
                    current_item=self._total_items if self._total_items > 0 else None,
                    force=True,
                )
        except Exception:
            pass
        self._closed = True
        try:
            self.hide()
            self.close()
        except Exception:
            pass
        self._pump_events()

    def __enter__(self):
        self.open_progress()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.finish_and_close()
        return False


class ToolboxStartupSplash(QDialog):
    """リグ＆モデル ツールボックス起動時に読み込み状況を段階表示し自動クローズする起動画面。"""

    def __init__(self, parent=None, title=None):
        host_parent = parent if parent is not None else qt.get_maya_window()
        super(ToolboxStartupSplash, self).__init__(host_parent)
        self._owner_widget = parent
        self._last_ratio = 0.0
        self._closed = False

        disp_title = title or lang.Lang(
            en="Rig & Model Toolbox",
            ja=u"リグ＆モデル ツールボックス",
        ).output()

        self.setWindowTitle(disp_title)
        self.setObjectName("SIWeightEditorImproveToolboxStartupSplash")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setWindowModality(Qt.NonModal)
        self.setFixedWidth(430)
        self.setAttribute(Qt.WA_DeleteOnClose, True)

        self._init_ui(disp_title)

    def _init_ui(self, disp_title):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        card = QFrame(self)
        card.setObjectName("SIWEToolboxSplashCard")
        card.setStyleSheet(
            "QFrame#SIWEToolboxSplashCard {"
            "  background-color: #1f232a;"
            "  border: 1px solid #4b8fe2;"
            "  border-radius: 5px;"
            "}"
        )
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(8)

        self.title_label = QLabel(disp_title, card)
        self.title_label.setStyleSheet("font-weight: bold; font-size: 14px; color: #eef3fa; border: none;")
        top_row.addWidget(self.title_label, 1)

        self.brand_label = QLabel("SIWeightEditor Improve", card)
        self.brand_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.brand_label.setStyleSheet("font-size: 11px; color: #8cb8f6; font-weight: bold; border: none;")
        top_row.addWidget(self.brand_label, 0)
        layout.addLayout(top_row)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(8)

        self.step_label = QLabel(
            lang.Lang(en="Starting up...", ja=u"起動準備中...").output(),
            card,
        )
        self.step_label.setStyleSheet("font-size: 12px; color: #cad3df; border: none;")
        status_row.addWidget(self.step_label, 1)

        self.pct_label = QLabel("0%", card)
        self.pct_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.pct_label.setStyleSheet("font-size: 12px; font-weight: bold; color: #a9d1ff; border: none;")
        status_row.addWidget(self.pct_label, 0)
        layout.addLayout(status_row)

        self.progress_bar = QProgressBar(card)
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setStyleSheet(
            "QProgressBar {"
            "  border: 1px solid #3c4656;"
            "  border-radius: 3px;"
            "  background-color: #15181d;"
            "}"
            "QProgressBar::chunk {"
            "  background-color: #4b8fe2;"
            "  border-radius: 2px;"
            "}"
        )
        layout.addWidget(self.progress_bar)
        self.adjustSize()

    def _center_on_parent(self):
        ref_widget = self._owner_widget if self._owner_widget is not None else qt.get_maya_window()
        if ref_widget is None:
            return
        try:
            ref_geo = ref_widget.frameGeometry()
            if ref_geo.isValid() and ref_geo.width() > 0 and ref_geo.height() > 0:
                my_geo = self.frameGeometry()
                my_geo.moveCenter(ref_geo.center())
                self.move(my_geo.topLeft())
        except Exception:
            pass

    def showEvent(self, event):
        super(ToolboxStartupSplash, self).showEvent(event)
        try:
            qt.attach_maya_window_owner(self)
        except Exception:
            pass
        self._center_on_parent()

    def _pump_events(self):
        app = QApplication.instance()
        if app is not None:
            try:
                app.processEvents(QEventLoop.ExcludeUserInputEvents)
            except Exception:
                try:
                    app.processEvents()
                except Exception:
                    pass

    def open_splash(self, initial_message=None):
        """起動画面を表示して初回描画を即座に反映する。"""
        if self._closed:
            return self
        if initial_message:
            self.step_label.setText(str(initial_message))
        self.show()
        self.raise_()
        self._pump_events()
        return self

    def update_step(self, ratio, message=""):
        """進捗率（0.0〜1.0）と現在の読み込みステップ文言を更新して再描画する。"""
        if self._closed:
            return
        clamped = max(0.0, min(1.0, float(ratio)))
        if clamped < self._last_ratio:
            clamped = self._last_ratio
        self._last_ratio = clamped

        self.progress_bar.setValue(int(round(clamped * 1000.0)))
        self.pct_label.setText("{0}%".format(int(round(clamped * 100.0))))
        if message:
            self.step_label.setText(str(message))
        self._pump_events()

    def finish_and_close(self):
        """進捗を 100% にしてから起動画面を安全に閉じる。"""
        if self._closed:
            return
        try:
            self.update_step(
                1.0,
                lang.Lang(en="Ready", ja=u"起動完了").output(),
            )
        except Exception:
            pass
        self._closed = True
        try:
            self.hide()
            self.close()
        except Exception:
            pass
        self._pump_events()

    def __enter__(self):
        self.open_splash()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.finish_and_close()
        return False

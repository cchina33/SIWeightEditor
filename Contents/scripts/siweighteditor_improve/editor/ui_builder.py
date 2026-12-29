# -*- coding: utf-8 -*-
"""SIWeightEditor Improve のメイン UI 構築および動的ボタン再配置 Mixin。"""

import webbrowser

from maya import cmds
from maya import mel

from ..maya_version import MAYA_VER
from ..viewport import bone_visualizer
from .. import common
from .. import go
from .. import lang
from .. import modeling
from .. import prof
from .. import qt
from .. import symmetrize
from .. import weight
from .. import weight_transfer_multiple
from ..qt import *
from . import state
from .widgets import (
    EditorDoubleSpinbox,
    EditorLineEdit,
    EditorSpinbox,
    MyHeaderView,
    RightClickTableView,
    WeightSlider,
)

if state.PYTHON_VER >= 3:
    round = common.round_half_up


try:
    from importlib import reload as _reload
except ImportError:
    from imp import reload as _reload

from . import ui_toolbar_builder
_reload(ui_toolbar_builder)
from .ui_toolbar_builder import EditorToolbarBuilderMixin


class EditorUIBuilderMixin(EditorToolbarBuilderMixin):
    """メインウィンドウの UI ウィジェット構築・動的レイアウト・イベント処理を提供する Mixin。"""

    show_flag = False

    def _init_ui(self, job_create=True):
        if state.WEIGHT_TRANSFER_MULTIPLE is None:
            state.WEIGHT_TRANSFER_MULTIPLE = weight_transfer_multiple.WeightTransferMultiple()
        
        self.counter = prof.LapCounter()#ラップタイム計測クラス
        self.it_counter = prof.IntegrationCounter()#積算カウンタークラス
        self.init_flag=True
        sq_widget = QScrollArea(self)
        sq_widget.setWidgetResizable(True)#リサイズに中身が追従するかどうか
        sq_widget.setFocusPolicy(Qt.NoFocus)#スクロールエリアをフォーカスできるかどうか
        sq_widget.setMinimumHeight(1)#ウィンドウの最小サイズ
        #self.setWindowTitle(u'- SI Weight Editor / ver_'+state.VERSION+' -')
        self.setWindowTitle(state.TITLE)
        self.setObjectName(state.WINDOW_OBJECT_NAME)
        
        self.setCentralWidget(sq_widget)
        
        self.main_layout = QVBoxLayout()
        sq_widget.setLayout(self.main_layout)
        
        self.unique_layout = QGridLayout()
        self.unique_layout.setSpacing(0)#ウェジェットどうしの間隔を設定する
        self.main_layout.addLayout(self.unique_layout)
        
        self.but_list = []
        
        self.ui_color = 68
        self.hilite = 114
        self.lock_col = [180, 60, 60]
        self.red = [150, 60, 60]
        self.orange = [150,96,32]
        self.yellow = [150,125,20]
        self.higreen = [95, 237, 152]
        self.hired = [237, 103, 95]
        but_h = state.BUTTON_HEIGHT
        
        self._init_palette_and_top_row()
        self._init_sub_tools_row()
        self._init_calc_and_lock_row()
        self._init_slider_search_and_table()
        self._init_status_bar_and_jobs()

    def _init_calc_and_lock_row(self):
        but_h = state.BUTTON_HEIGHT

        self.unique_layout2 = QGridLayout()
        self.unique_layout2.setSpacing(0)#ウェジェットどうしの間隔を設定する
        self.main_layout.addLayout(self.unique_layout2)
        self.but_list2 = []
        
        # 計算モードボタンをはめる
        mode_widget = QWidget()
        mode_layout = QHBoxLayout()
        mode_layout.setContentsMargins(2, 2, 4, 2)
        mode_widget.setLayout(mode_layout)
        mode_layout.setSpacing(0)
        abs_w = 36
        add_w = 38
        add_par_w = 46
        norm_w = 74
        unlim_w = 72
        length = abs_w + add_w + add_par_w + norm_w + unlim_w + 10
        mode_widget.setMinimumWidth(length)
        mode_widget.setMaximumWidth(length)
        mode_widget.setMaximumHeight(state.WIDGET_HEIGHT+5)
        
        self.mode_but_group = QButtonGroup()
        tip = lang.Lang(
            en='Values entered represent absolute values\nRight click to switch multi-cell slider mode (Average / Median)',
            ja=u'絶対値で再入力\n右クリックで複数セル選択時のスライダー基準値（平均 / 中央値）を切替'
        ).output()
        self.abs_but = qt.make_flat_btton(name='Abs', bg=self.hilite, border_col=180, w_max=abs_w, w_min=abs_w, h_max=but_h, h_min=but_h, 
                                                            flat=True, hover=True, checkable=True, destroy_flag=True, tip=tip)
        self.abs_but.rightClicked.connect(self.pop_slider_stat_menu)
        tip = lang.Lang(en='Values entered are added to exisiting values', ja=u'既存値への加算入力').output()
        self.add_but = qt.make_flat_btton(name='Add', bg=self.hilite, border_col=180, w_max=add_w, w_min=add_w, h_max=but_h, h_min=but_h, 
                                                            flat=True, hover=True, checkable=True, destroy_flag=True, tip=tip)
        tip = lang.Lang(en='Values entered are percentages added to exisiting values', ja=u'既存値への率加算入力').output()
        self.add_par_but = qt.make_flat_btton(name='Add%', bg=self.hilite, border_col=180, w_max=add_par_w, w_min=add_par_w, h_max=but_h, h_min=but_h, 
                                                                flat=True, hover=True, checkable=True, destroy_flag=True, tip=tip)
        tip = lang.Lang(en='Normalize new weights\n\nRight-click forced normalization execution\n*If you execute without selecting a cell, it will be applied to all cells', 
                                ja=u'新規ウェイトの正規化\n\n右クリックで強制正規化実行\n※セルを選択せずに実行すると全てのセルに適用されます').output()
        self.norm_but = qt.make_flat_btton(name='Normalize', bg=self.hilite, border_col=180, w_max=norm_w, w_min=norm_w, h_max=but_h, h_min=but_h, 
                                                            flat=True, hover=True, checkable=True, destroy_flag=True, tip=tip)
        tip = lang.Lang(en='Accept weight values ​​greater than 1.0 or 100 in total', ja=u'合計1.0もしくは100以上のウェイト値を許容する').output()
        self.no_limit_but = qt.make_flat_btton(name='Unlimited', bg=self.hilite, border_col=180, w_max=unlim_w, w_min=unlim_w, h_max=but_h, h_min=but_h, 
                                                            flat=True, hover=True, checkable=True, destroy_flag=True, tip=tip)
        self.norm_but.clicked.connect(self.toggle_no_limit_but_enable)
        self.norm_but.clicked.connect(self._save_ui_prefs_now)
        self.norm_but.rightClicked.connect(lambda : self.enforce_limit_and_normalize(force_norm=True))
        self.no_limit_but.clicked.connect(self.keep_no_limit_flag)
        self.no_limit_but.clicked.connect(self._save_ui_prefs_now)
        if MAYA_VER >= 2025:
            self.mode_but_group.idClicked.connect(self.change_add_mode)
            self.mode_but_group.idClicked.connect(lambda _id: self._save_ui_prefs_now())
        else:
            self.mode_but_group.buttonClicked[int].connect(self.change_add_mode)
            self.mode_but_group.buttonClicked[int].connect(lambda _id: self._save_ui_prefs_now())

        self.norm_but.setChecked(self.norm)
        self.no_limit_but.setChecked(self.no_limit)
        self.toggle_no_limit_but_enable()
        
        self.mode_but_group.addButton(self.abs_but, 0)
        self.mode_but_group.addButton(self.add_but, 1)
        self.mode_but_group.addButton(self.add_par_but, 2)
        if self.mode < 0:
            self.mode = 0
        self.mode_but_group.button(self.mode).setChecked(True)
        mode_layout.addWidget(self.abs_but)
        mode_layout.addWidget(self.add_but)
        mode_layout.addWidget(self.add_par_but)
        mode_layout.addWidget(self.norm_but)
        mode_layout.addWidget(self.no_limit_but)
        #self.main_layout.addWidget(mode_widget)
        
        # 固定入力ボタン
        static_input_widget = QWidget()
        static_input_layout = QHBoxLayout()
        static_input_layout.setContentsMargins(2, 2, 4, 2)
        static_input_widget.setLayout(static_input_layout)
        static_input_layout.setSpacing(0)
        but_w = 34
        length = but_w * 7 + 10
        static_input_widget.setMinimumWidth(length)
        static_input_widget.setMaximumWidth(length)
        static_input_widget.setMaximumHeight(state.WIDGET_HEIGHT+5)
        
        #固定値ボタン
        tip = lang.Lang(en='Fixed value input \n Left click -> absolute value input \n Shift + left click -> addition \n Ctrl + left click -> subtraction', 
                                    ja=u'・固定数値入力 \n左クリックで絶対値入力\nShift + 左クリックで加算\nCtrl + 左クリックで減算').output()
        self.n00_but = qt.make_flat_btton(name='0.0', bg=self.hilite, border_col=180, w_max=but_w, w_min=but_w, h_max=but_h, h_min=but_h, 
                                                            flat=True, hover=True, checkable=False, destroy_flag=True, tip=tip)
        static_input_layout.addWidget(self.n00_but)
        self.n01_but = qt.make_flat_btton(name='0.1', bg=self.hilite, border_col=180, w_max=but_w, w_min=but_w, h_max=but_h, h_min=but_h, 
                                                            flat=True, hover=True, checkable=False, destroy_flag=True, tip=tip)
        static_input_layout.addWidget(self.n01_but)
        self.n025_but = qt.make_flat_btton(name='0.25', bg=self.hilite, border_col=180, w_max=but_w, w_min=but_w, h_max=but_h, h_min=but_h, 
                                                            flat=True, hover=True, checkable=False, destroy_flag=True, tip=tip)
        static_input_layout.addWidget(self.n025_but)
        self.n05_but = qt.make_flat_btton(name='0.5', bg=self.hilite, border_col=180, w_max=but_w, w_min=but_w, h_max=but_h, h_min=but_h, 
                                                            flat=True, hover=True, checkable=False, destroy_flag=True, tip=tip)
        static_input_layout.addWidget(self.n05_but)
        self.n075_but = qt.make_flat_btton(name='0.75', bg=self.hilite, border_col=180, w_max=but_w, w_min=but_w, h_max=but_h, h_min=but_h, 
                                                            flat=True, hover=True, checkable=False, destroy_flag=True, tip=tip)
        static_input_layout.addWidget(self.n075_but)
        self.n09_but = qt.make_flat_btton(name='0.9', bg=self.hilite, border_col=180, w_max=but_w, w_min=but_w, h_max=but_h, h_min=but_h, 
                                                            flat=True, hover=True, checkable=False, destroy_flag=True, tip=tip)
        static_input_layout.addWidget(self.n09_but)
        self.n10_but = qt.make_flat_btton(name='1.0', bg=self.hilite, border_col=180, w_max=but_w, w_min=but_w, h_max=but_h, h_min=but_h, 
                                                            flat=True, hover=True, checkable=False, destroy_flag=True, tip=tip)
        static_input_layout.addWidget(self.n10_but)
        
        #文字替えのためにリストにしておく
        self.static_input_buttons = [self.n00_but, self.n01_but, self.n025_but, self.n05_but, self.n075_but, self.n09_but, self.n10_but]
        
        self.n00_but.clicked.connect(lambda : self.apply_static_value(0.0))
        self.n01_but.clicked.connect(lambda : self.apply_static_value(0.1))
        self.n025_but.clicked.connect(lambda : self.apply_static_value(0.25))
        self.n05_but.clicked.connect(lambda : self.apply_static_value(0.5))
        self.n075_but.clicked.connect(lambda : self.apply_static_value(0.75))
        self.n09_but.clicked.connect(lambda : self.apply_static_value(0.9))
        self.n10_but.clicked.connect(lambda : self.apply_static_value(1.0))
        
        static_input_layout.addStretch(0)
        
        # Weight ロックボタン
        lock_widget = QWidget()
        lock_layout = QHBoxLayout()
        lock_layout.setContentsMargins(2, 2, 4, 2)
        lock_layout.setSpacing(0)
        lock_widget.setLayout(lock_layout)
        lock_w_list = (64, 76, 78)
        lock_total_w = sum(lock_w_list) + 10
        lock_widget.setMinimumWidth(lock_total_w)
        lock_widget.setMaximumWidth(lock_total_w)
        lock_widget.setMaximumHeight(state.WIDGET_HEIGHT+5)
        tip = lang.Lang(en='Lock selected weights\nRight click to lock influence of all vertices', 
                                ja=u'選択ウェイトのロック\n右クリックで全頂点のインフルエンスロック').output()
        self.weight_lock_but = qt.make_flat_btton(name='Lock Wt', bg=self.hilite, border_col=180, w_max=lock_w_list[0], w_min=lock_w_list[0], h_max=but_h, h_min=but_h, 
                                                                flat=True, hover=True, checkable=False, destroy_flag=True, tip=tip)
        tip = lang.Lang(en='Unlock selected weights\nRight click to unlock influence of all vertices',  
                                ja=u'選択ウェイトのロック解除\n右クリックで全頂点のインフルエンスアンロック').output()
        self.weight_unlock_but = qt.make_flat_btton(name='Unlock Wt', bg=self.hilite, border_col=180, w_max=lock_w_list[1], w_min=lock_w_list[1], h_max=but_h, h_min=but_h, 
                                                                flat=True, hover=True, checkable=False, destroy_flag=True, tip=tip)
        tip = lang.Lang(en='Unlock selected weights',  
                                ja=u'すべてのウェイトロックの解除').output()
        self.weight_lock_clear_but = qt.make_flat_btton(name='Clear locks', bg=self.hilite, border_col=180, w_max=lock_w_list[2], w_min=lock_w_list[2], h_max=but_h, h_min=but_h, 
                                                                flat=True, hover=True, checkable=False, destroy_flag=True, tip=tip)
        self.weight_lock_but.clicked.connect(self.lock_weight)
        self.weight_lock_but.rightClicked.connect(self.lock_all_rows)
        self.weight_unlock_but.clicked.connect(self.unlock_weight)
        self.weight_unlock_but.rightClicked.connect(lambda : self.lock_all_rows(lock=False))
        self.weight_lock_clear_but.clicked.connect(self.clear_lock_weight)
        lock_layout.addWidget(self.weight_lock_but)
        lock_layout.addWidget(self.weight_unlock_but)
        lock_layout.addWidget(self.weight_lock_clear_but)
        
        self.but_list2.append(lock_widget)
        self.but_list2.append(mode_widget)
        self.but_list2.append(static_input_widget)
        
        self.set_column_stretch(self.but_list2, self.unique_layout2)#ボタン間隔が伸びないようにする
        
        self.main_layout.addWidget(qt.make_h_line())

    def _init_slider_search_and_table(self):
        #スライダー作成
        sld_layout = QHBoxLayout()
        self.main_layout.addLayout(sld_layout)
        self.weight_input = EditorDoubleSpinbox()#スピンボックス
        self.weight_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.weight_input.setRange(0, 255)
        self.weight_input.setValue(0.0)#値を設定
        self.weight_input.setDecimals(1)#値を設定
        self.weight_input.setContextMenuPolicy(Qt.CustomContextMenu)
        self.weight_input.customContextMenuRequested.connect(self.pop_slider_stat_menu)
        sld_layout.addWidget(self.weight_input)
        #スライダバーを設定
        self.weight_input_sld = WeightSlider(Qt.Horizontal)
        self.weight_input_sld.setRange(0, 255)
        self.weight_input_sld.setContextMenuPolicy(Qt.CustomContextMenu)
        self.weight_input_sld.customContextMenuRequested.connect(self.pop_slider_stat_menu)
        sld_layout.addWidget(self.weight_input_sld)
        #スライダーとボックスの値をコネクト。連動するように設定。
        self.weight_input.valueChanged.connect(self.change_from_spinbox)
        self.weight_input.wheeled.connect(lambda : self.store_keypress(True))
        self.weight_input.wheeled.connect(lambda : self.calc_cell_value(from_spinbox=True))
        self.weight_input.editingFinished.connect(lambda : self.calc_cell_value(from_spinbox=True))
        self.weight_input.focused.connect(lambda : self.store_keypress(False))
        self.weight_input.keypressed.connect(lambda : self.store_keypress(True))
        self.weight_input_sld.sliderPressed.connect(self.sld_pressed)
        self.weight_input_sld.valueChanged.connect(self._on_weight_slider_value_changed)
        self.weight_input_sld.sliderReleased.connect(self.sld_released)
        
        tip = lang.Lang(en='Clear cell selection and spin box value', 
                            ja=u'セル選択とスピンボックスの値をクリア').output()
        self.clear_selection_but = qt.make_flat_btton(name='C', bg=self.hilite, border_col=180, w_max=18, w_min=18, h_max=18, h_min=18, 
                                                            flat=True, hover=True, checkable=False, destroy_flag=True, icon=None, tip=tip)
        self.clear_selection_but.clicked.connect(self.clear_selection)
        sld_layout.addWidget(self.clear_selection_but)
        
        self.main_layout.addWidget(qt.make_h_line())
        #-------------------------------------------------------------------------------------------
        seach_layout = QHBoxLayout()
        self.main_layout.addLayout(seach_layout)
        
        label = QLabel('Search: ')
        seach_layout.addWidget(label)
        seach_layout.setSpacing(0)#ウェジェットどうしの間隔を設定する
        
        self.search_but_group = QButtonGroup()
        tip = lang.Lang(en='Refine joints search by specified character string', 
                            ja=u'表示中のジョイントを指定文字列で絞り込み検索').output()
        self.refine_but = qt.make_flat_btton(name='Refine', bg=self.hilite, border_col=180, w_max=45, w_min=45, h_max=18, h_min=18, 
                                                            flat=True, hover=True, checkable=True, destroy_flag=True, tip=tip)
        tip = lang.Lang(en='Add the joint containing the specified character string to the current display', 
                            ja=u'指定文字列を含むジョイントを現在の表示に加える').output()
        self.search_add_but = qt.make_flat_btton(name='Add', bg=self.hilite, border_col=180, w_max=35, w_min=35, h_max=18, h_min=18, 
                                                            flat=True, hover=True, checkable=True, destroy_flag=True, tip=tip)
        self.search_but_group.addButton(self.refine_but , 0)
        self.search_but_group.addButton(self.search_add_but , 1)
        #print('search  mode :', self.search_mode)
        if self.search_mode < 0:
            self.search_mode = 0
        self.search_but_group.button(self.search_mode).setChecked(True)
        self.search_but_group.buttonClicked.connect(lambda *args: self._refresh_column_filter())
        seach_layout.addWidget(self.refine_but)
        seach_layout.addWidget(self.search_add_but)
        
        seach_layout.addWidget(QLabel(' '))
        
        tip = lang.Lang(en='Clear Search Window', 
                            ja=u'検索窓をクリア').output()
        self.clear_search_but = qt.make_flat_btton(name='C', bg=self.hilite, border_col=180, w_max=18, w_min=18, h_max=18, h_min=18, 
                                                            flat=True, hover=True, checkable=False, destroy_flag=True, icon=None, tip=tip)
        self.clear_search_but.clicked.connect(self.clear_search)
        seach_layout.addWidget(self.clear_search_but)
        
        seach_layout.addWidget(QLabel(' '))
        
        self.search_line = EditorLineEdit()
        search_tip = lang.Lang(
            en='Search joints (space-separated):\n'
               '  arm leg     : partial match (OR)\n'
               '  +arm +_L    : must match all (AND)\n'
               '  -twist      : exclude matching joints\n'
               '  =Arm_L      : exact name match\n'
               '  Arm_*_L     : wildcard match',
            ja=u'ジョイント検索（スペース区切り）:\n'
               u'  arm leg     : いずれかに部分一致（OR）\n'
               u'  +arm +_L    : すべて含む（AND）\n'
               u'  -twist      : 該当ボーンを除外（!も可）\n'
               u'  =Arm_L      : ボーン名の厳密一致\n'
               u'  Arm_*_L     : ワイルドカード一致'
        ).output()
        self.search_line.setToolTip(search_tip)
        self.search_line.modifired.connect(self.change_static_text)
        self.search_line.editingFinished.connect(lambda : self.search_joint(as_interractive=False))
        self.search_line.textChanged.connect(lambda : self.search_joint(as_interractive=True))
        seach_layout.addWidget(self.search_line)

        tip = lang.Lang(
            en='Flip L / R naming in search bar (L <-> R, Left <-> Right)',
            ja=u'検索欄の左右表記（L ⇔ R / Left ⇔ Right）をワンクリックで反転'
        ).output()
        self.search_flip_lr_but = qt.make_flat_btton(
            name='L<>R', bg=self.hilite, border_col=180, w_max=38, w_min=38, h_max=18, h_min=18,
            flat=True, hover=True, checkable=False, destroy_flag=True, icon=None, tip=tip
        )
        self.search_flip_lr_but.clicked.connect(self.flip_search_lr)
        seach_layout.addWidget(self.search_flip_lr_but)

        # 左右サイド別の 1 クリックフィルタチップ
        side_defs = (
            ("search_side_all_but", "All", "ALL", u"すべてのボーンを表示"),
            ("search_side_l_but", "L", "L", u"左側（L / Left）ボーンのみ表示"),
            ("search_side_r_but", "R", "R", u"右側（R / Right）ボーンのみ表示"),
            ("search_side_c_but", "C", "C", u"中央（Center）ボーンのみ表示"),
        )
        for attr_name, lbl, side_key, side_tip in side_defs:
            chip = qt.make_flat_btton(
                name=lbl, bg=self.hilite, border_col=180,
                w_max=22 if lbl != "All" else 28, w_min=20, h_max=18, h_min=18,
                flat=True, hover=True, checkable=True, destroy_flag=True, tip=side_tip
            )
            chip.setChecked(side_key == getattr(self, "search_side_filter", "ALL"))
            chip.clicked.connect(lambda _=False, sk=side_key: self.set_search_side_filter(sk))
            setattr(self, attr_name, chip)
            seach_layout.addWidget(chip)
        
        tip = lang.Lang(en='Open non-modal Joints search window', 
                            ja=u'非モーダルのジョイント検索ウィンドウを開く').output()
        self.joint_list_but = qt.make_flat_btton(name='Joints...', bg=self.hilite, border_col=180, w_max=58, w_min=58, h_max=18, h_min=18, 
                                                            flat=True, hover=True, checkable=False, destroy_flag=True, icon=None, tip=tip)
        self.joint_list_but.clicked.connect(self.open_joint_search_dialog)
        seach_layout.addWidget(self.joint_list_but)
        
        seach_layout.addWidget(QLabel(' '))
        
        tip = lang.Lang(en='Incremental search', 
                            ja=u'インクリメンタルサーチ').output()
        self.interactive_but = qt.make_flat_btton(name='', bg=self.hilite, border_col=180, w_max=18, w_min=18, h_max=18, h_min=18, 
                                                            flat=True, hover=True, checkable=True, destroy_flag=True, icon=self.icon_path+'i.png', tip=tip)
        seach_layout.addWidget(self.interactive_but)
        self.interactive_but.setChecked(self.interactive)
        self.interactive_but.clicked.connect(self._save_ui_prefs_now)

        # Keep Bone 中に対象メッシュへ未バインドのボーンがあるときだけ表示されるワンクリック追加ボタン
        self.quick_bind_but = qt.make_flat_btton(
            name='+ Bind', bg=[70, 125, 90], border_col=180, h_max=18, h_min=18,
            flat=True, hover=True, checkable=False, destroy_flag=True,
            tip=lang.Lang(
                en='Bind the kept bone(s) to the current mesh and select them',
                ja=u'記憶中の未バインドボーンを現在のメッシュへ追加してセル選択します'
            ).output()
        )
        self.quick_bind_but.clicked.connect(qt.Callback(self.quick_bind_kept_influences))
        self.quick_bind_but.setVisible(False)
        seach_layout.addWidget(self.quick_bind_but)
        
        #----------------------------------------------------------------------------------------------------
        
        #HorizontalHeaderを縦書きにするカスタムクラス
        self.headerView = MyHeaderView()
        self.headerView.doubleClicked.connect(self.toggle_lock_weight)
        self.headerView.rightClicked.connect(self.select_joint_from_header)
        
        #テーブル作成
        self.view_widget = RightClickTableView(self)
        self.view_widget.setHorizontalHeader(self.headerView)
        self.view_widget.verticalHeader().setDefaultSectionSize(20)
        self.view_widget.verticalHeader().setContextMenuPolicy(Qt.CustomContextMenu)
        self.view_widget.verticalHeader().customContextMenuRequested.connect(self.focus_vertex_from_header)
        self.view_widget.rightClicked.connect(self.get_clicke_item_value)
        self.view_widget.setEditTriggers(QAbstractItemView.NoEditTriggers)#編集スタート不可能にする
        self.view_widget.setAlternatingRowColors(True)
        #self.view_widget.setEditTriggers(QAbstractItemView.AllEditTriggers)#全ての方式で編集スタート可能にする
        self.view_widget.keyPressed .connect(self.direct_cell_input)
        self.view_widget.shortcutAction.connect(self.handle_table_shortcut)
        self.main_layout.addWidget(self.view_widget)
        

    def _init_status_bar_and_jobs(self):
        but_h = state.BUTTON_HEIGHT

        msg_layout = QHBoxLayout()
        
        tip = lang.Lang(en='Set the brightness of the cell character whose value is zero', 
                            ja=u'値がゼロのセル文字の明るさを設定').output()
        label = QLabel('')
        label.setPixmap(QPixmap(self.icon_path+'value.png'))
        label.setToolTip(tip)
        label.setMaximumWidth(20)
        label.setMinimumWidth(20)
        msg_layout.addWidget(label)
        self.zero_darken = EditorDoubleSpinbox()#スピンボックス
        self.zero_darken.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.zero_darken.setRange(0, 999)
        self.zero_darken.setValue(self.darken_value)#値を設定
        self.zero_darken.setDecimals(0)#値を設定
        self.zero_darken.editingFinished.connect(self.zero_cell_darken)#値を設定
        self.zero_darken.setToolTip(tip)
        self.zero_darken.setMaximumWidth(42)
        self.zero_darken.setMinimumWidth(42)
        msg_layout.addWidget(self.zero_darken)
        
        
        but_w = 92
        tip = lang.Lang(
            en=(
                "Toggle docking to Maya UI (Default: OFF)\n"
                "ON: Drag the window to dock it into Maya's UI\n"
                "OFF: Floating window only (prevents unintended docking)"
            ),
            ja=(
                u"Maya UI へのドッキング有効 / 無効を切替（既定: OFF）\n"
                u"ON：ドラッグして Maya UI へドッキング可能\n"
                u"OFF：通常ウィンドウ表示（意図しないドッキングを防止）"
            ),
        ).output()
        self.docking_but = qt.make_flat_btton(name='Dock Enable', bg=self.hilite, border_col=180, w_max=but_w, w_min=but_w, h_max=but_h, h_min=but_h, 
                                                                flat=True, hover=True, checkable=True, destroy_flag=True, tip=tip)
        self.docking_but.clicked.connect(self.change_dockable)
        self.docking_but.setChecked(self.dockable)
        msg_layout.addWidget(self.docking_but)
        
        msg_layout.addWidget(qt.make_v_line())
        
        tip = lang.Lang(en='Show latest release page', ja=u'最新リリースページを表示').output()
        self.release_but = qt.make_flat_btton(name='', bg=self.hilite, border_col=180, w_max=state.BUTTON_HEIGHT, w_min=state.BUTTON_HEIGHT, h_max=but_h, h_min=but_h, 
                                                    flat=True, hover=True, checkable=False, destroy_flag=True, icon=self.icon_path+'release.png', tip=tip)
        self.release_but.clicked.connect(lambda : webbrowser.open(state.REREASE_PATH))
        msg_layout.addWidget(self.release_but)
        
        tip = lang.Lang(en='Display help page', ja=u'ヘルプページの表示').output()
        self.help_but = qt.make_flat_btton(name='', bg=self.hilite, border_col=180, w_max=state.BUTTON_HEIGHT, w_min=state.BUTTON_HEIGHT, h_max=but_h, h_min=but_h, 
                                                    flat=True, hover=True, checkable=False, destroy_flag=True, icon=self.icon_path+'help.png', tip=tip)
        self.help_but.clicked.connect(lambda : webbrowser.open(state.HELP_PATH))
        msg_layout.addWidget(self.help_but)
        
        label = QLabel(state.VERSION)
        msg_layout.addWidget(label)
        
        msg_layout.addWidget(qt.make_v_line())
        
        #実行時間のお知らせ
        self.main_layout.addLayout(msg_layout)
        self.time_label = QLabel('- Calculation Time - 0.00000 sec')
        self.time_label.setMaximumWidth(180)
        self.time_label.setMinimumWidth(165)
        msg_layout.addWidget(self.time_label)
        
        msg_layout.addWidget(qt.make_v_line())

        but_w = 65

        tip = lang.Lang(en='Live Updating', ja=u'リスト更新中').output()
        self.scriptjob_but = qt.make_flat_btton(name='', bg=self.higreen, border_col=180, w_max=state.BUTTON_HEIGHT+104, w_min=state.BUTTON_HEIGHT+104, h_max=but_h, h_min=but_h, 
                                                    flat=True, hover=True, checkable=True, destroy_flag=True, icon=self.icon_path+'power-off.png', tip=tip)
        self.scriptjob_but.clicked.connect(self.switch_scriptjob)
        self.scriptjob_but.setChecked(self.scriptjob)
        msg_layout.addWidget(self.scriptjob_but)

        self.scriptjob_label = QLabel('run')
        self.scriptjob_label.setMaximumWidth(160)
        self.scriptjob_label.setMinimumWidth(160)
        # msg_layout.addWidget(self.scriptjob_label)

        self.update_scriptjob_state()

        msg_layout.addWidget(qt.make_v_line())

        #ウェイトエディタからの通知
        self.msg_label = QLabel('')
        msg_layout.addWidget(self.msg_label)
        
        msg_layout.setSpacing(6)#ウェジェットどうしの間隔を設定する
        msg_layout.addStretch(0)
        
        self.create_job()
        #self.change_add_mode(id=self.mode)
        self.change_decimal_digits()
        self.zero_cell_darken()
        self.get_set_skin_weight()
        self.change_add_mode(id=self.mode)
        
        self.installEventFilter(self)
        if getattr(self, '_needs_defaults_save', False):
            self._needs_defaults_save = False
            try:
                self.save_window_data(display=False)
            except Exception:
                pass
        

    # PySide2 以降でモディファイア状態を正確に追うため自前フラグ管理する
    shift_isPressed = False
    ctrl_isPressed = False
    def eventFilter(self, obj, event):
        etype = event.type()
        if etype == QEvent.KeyPress:
            if event.key() == Qt.Key_Shift:
                self.shift_isPressed = True
            elif event.key() == Qt.Key_Control:
                self.ctrl_isPressed = True
            self.change_static_text(reserve_mod=True)
        elif etype == QEvent.KeyRelease:
            if event.key() == Qt.Key_Shift:
                self.shift_isPressed = False
            elif event.key() == Qt.Key_Control:
                self.ctrl_isPressed = False
            self.change_static_text(reserve_mod=True)
        elif etype in (QEvent.WindowDeactivate, QEvent.FocusOut):
            if self.shift_isPressed or self.ctrl_isPressed:
                self.shift_isPressed = False
                self.ctrl_isPressed = False
                self.change_static_text(reserve_mod=True)
        return False
    
    
    def switch_scriptjob(self):
        
        self.scriptjob = self.scriptjob_but.isChecked()
        if self.scriptjob:
            self.create_job()
        else:
            self.remove_job()
        
        self.update_scriptjob_state()
        self._save_ui_prefs_now()
            
    def update_scriptjob_state(self):
        if self.scriptjob:
            self.scriptjob_but.setText("Live Updating")
            tip = lang.Lang(en='Enable loading of weights', ja=u'ウェイトリストの更新が有効です。').output()
            self.scriptjob_but.setToolTip(tip)
            qt.change_button_color(self.scriptjob_but, textColor=60, bgColor=self.higreen, mode='button', destroy=True, dsColor=180)
        else:
            self.scriptjob_but.setText("Update Paused")
            tip = lang.Lang(en='Disable loading of weights', ja=u'ウェイトリストの更新が無効です。').output()
            self.scriptjob_but.setToolTip(tip)
            qt.change_button_color(self.scriptjob_but, textColor=60, bgColor=self.hired, mode='button', destroy=True, dsColor=180)
        
        styleSheet = self.scriptjob_but.styleSheet()
        if not "text-align:left" in styleSheet:
            self.scriptjob_but.setStyleSheet(styleSheet.replace("QPushButton{", "QPushButton{text-align:left;"))
        
        # self.lock_col = [180, 60, 60]
        # self.red = [150, 60, 60]
        # self.orange = [150,96,32]
    
    # Maya UI へのドッキング有効 / 無効を切り替える
    def change_dockable(self):
        self.dockable = bool(self.docking_but.isChecked())
        if MAYA_VER <= 2016:
            if self.dockable:
                self.show(
                    dockable=True,
                    area=None,
                    floating=True,
                    width=self.width(),
                    height=self.height(),
                )
            else:
                from .. import siweighteditor
                siweighteditor.OptionWindow(offset=True)
            return

        # 新しいドッキング設定を保存し、クリックイベント終了後に安全にウィンドウを再構築する
        self.save_window_data()

        def _reopen_main():
            from .. import siweighteditor
            siweighteditor.Option()

        is_batch = False
        try:
            is_batch = bool(cmds.about(batch=True))
        except Exception:
            is_batch = False

        if is_batch:
            _reopen_main()
        else:
            cmds.evalDeferred(_reopen_main)

    #ボタンが左詰めになるように調整
    def set_column_stretch(self, but_list, layout):
        self.def_but_width_list = self.init_but_width_list(but_list)
        for i in range(self.def_but_width_list[-1]):
            layout.setColumnStretch(i, 0)
        layout.setColumnStretch(i + 1, 1)
        
    def init_but_width_list(self, but_list):
        but_width_list = [0]
        sum_width = 0
        for but in but_list:
            sum_width += max(but.width(), but.minimumWidth())
            but_width_list.append(sum_width)
        return but_width_list
        
    def resizeEvent(self, event):
        if self.init_flag:
            return
        win_x = event.size().width()
        self.re_arrangement_but(win_x=win_x, grid_v=0, but_list=self.but_list, loop=0, layout=self.unique_layout)
        self.re_arrangement_but(win_x=win_x, grid_v=0, but_list=self.but_list3, loop=0, layout=self.unique_layout3)
        self.re_arrangement_but(win_x=win_x, grid_v=0, but_list=self.but_list2, loop=0, layout=self.unique_layout2)
        
        
    pre_row_count = 0
    def re_arrangement_but(self, win_x, grid_v, but_list, loop, layout):
        if loop > 100 or not but_list:
            return
        but_width_list = self.init_but_width_list(but_list)
        fitted_idx = None
        for i, but_width in enumerate(but_width_list[::-1][:-1]):
            if win_x > but_width + 16:
                fitted_idx = i
                set_but_list = but_list[:-i] if i != 0 else but_list[:]
                for j, but in enumerate(set_but_list):
                    layout.addWidget(but, grid_v, but_width_list[j], 1, max(but.width(), but.minimumWidth()))
                break
        if fitted_idx is None:
            # ウィンドウ幅が先頭ボタンより狭い場合でも最低 1 個ずつ配置して無限再帰を防ぐ
            set_but = but_list[0]
            layout.addWidget(set_but, grid_v, 0, 1, max(set_but.width(), set_but.minimumWidth()))
            new_but_list = but_list[1:]
        else:
            but_num = len(but_list) - fitted_idx
            new_but_list = but_list[but_num:]
        self.re_arrangement_but(win_x=win_x, grid_v=grid_v+1, but_list=new_but_list, loop=loop+1, layout=layout)

# -*- coding: utf-8 -*-
import contextlib
import ctypes
import sys
from maya import OpenMayaUI, cmds
from maya.app.general.mayaMixin import MayaQWidgetDockableMixin

from .maya_version import MAYA_VER

#PySide6、PySide2、PySide全対応
if MAYA_VER >= 2025:
    from PySide6.QtWidgets import *
    from PySide6.QtGui import *
    from PySide6.QtCore import *
    import shiboken6 as shiboken
elif 2017 <= MAYA_VER < 2025:
    from PySide2.QtWidgets import *
    from PySide2.QtGui import *
    from PySide2.QtCore import *
    import shiboken2 as shiboken
else:
    from PySide.QtGui import *
    from PySide.QtCore import *
    import shiboken

MAYA_API_VER = int(cmds.about(api=True))

try:
    # Python 3対応
    if sys.version_info[0] == 3:
        MAYA_WIDNOW = shiboken.wrapInstance(int(OpenMayaUI.MQtUtil.mainWindow()), QWidget)
    else:
        MAYA_WIDNOW = shiboken.wrapInstance(long(OpenMayaUI.MQtUtil.mainWindow()), QWidget)
except Exception:
    MAYA_WIDNOW = None
    
#MayaWindow単独取得関数
def get_maya_window():
    try:
        # Python 3対応
        if sys.version_info[0] == 3:
            return shiboken.wrapInstance(int(OpenMayaUI.MQtUtil.mainWindow()), QWidget)
        return shiboken.wrapInstance(long(OpenMayaUI.MQtUtil.mainWindow()), QWidget)
    except Exception:
        return None


def attach_maya_window_owner(widget):
    """非ドッキングウィンドウが Maya 本体より後ろへ回らないよう OS / Qt レベルでオーナー関係を設定する。"""
    if widget is None:
        return False
    if getattr(widget, "_is_workspace_docked", False):
        return False
    maya_win = get_maya_window()
    if maya_win is None or widget is maya_win:
        return False
    try:
        if hasattr(widget, "isDockable") and widget.isDockable():
            return False
    except Exception:
        pass

    attached = False
    try:
        w_handle = widget.windowHandle()
        m_handle = maya_win.windowHandle()
        if w_handle is not None and m_handle is not None:
            if w_handle.transientParent() is not m_handle:
                w_handle.setTransientParent(m_handle)
            attached = True
    except Exception:
        pass

    # Windows 環境では Win32 のオーナー HWND（GWLP_HWNDPARENT）も合わせて保証する
    if sys.platform.startswith("win"):
        try:
            w_hwnd = int(widget.winId())
            m_hwnd = int(maya_win.winId())
            if w_hwnd and m_hwnd and w_hwnd != m_hwnd:
                user32 = ctypes.windll.user32
                is_64bit = sys.maxsize > 2**32
                get_fn = user32.GetWindowLongPtrW if is_64bit else user32.GetWindowLongW
                set_fn = user32.SetWindowLongPtrW if is_64bit else user32.SetWindowLongW
                get_fn.argtypes = [ctypes.c_void_p, ctypes.c_int]
                get_fn.restype = ctypes.c_void_p
                set_fn.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
                set_fn.restype = ctypes.c_void_p
                gwlp_hwndparent = -8
                cur_owner = get_fn(ctypes.c_void_p(w_hwnd), gwlp_hwndparent)
                if cur_owner != m_hwnd:
                    set_fn(ctypes.c_void_p(w_hwnd), gwlp_hwndparent, ctypes.c_void_p(m_hwnd))
                attached = True
        except Exception:
            pass
    return attached


class MainWindow(QMainWindow):
    def __init__(self, parent=None):
        if parent is None:
            parent = get_maya_window()
        super(MainWindow, self).__init__(parent)
        self.setWindowFlag(Qt.Window, True)

    def showEvent(self, event):
        super(MainWindow, self).showEvent(event)
        attach_maya_window_owner(self)


class SubWindow(QMainWindow):
    def __init__(self, parent=None):
        if parent is None:
            parent = get_maya_window()
        super(SubWindow, self).__init__(parent)
        self.setWindowFlag(Qt.Window, True)

    def showEvent(self, event):
        super(SubWindow, self).showEvent(event)
        attach_maya_window_owner(self)


class DockWindow(MayaQWidgetDockableMixin, QMainWindow):
    def __init__(self, *args, **kwargs):
        if not args and "parent" not in kwargs:
            kwargs["parent"] = get_maya_window()
        elif args and args[0] is None:
            args = (get_maya_window(),) + tuple(args[1:])
        elif kwargs.get("parent") is None and "parent" in kwargs:
            kwargs["parent"] = get_maya_window()
        super(DockWindow, self).__init__(*args, **kwargs)

    def showEvent(self, event):
        super(DockWindow, self).showEvent(event)
        attach_maya_window_owner(self)


def _add_widget_to_maya_parent_ptr(widget, parent_ptr):
    """対象ウィジェットを Qt.Widget 化し、Maya 公式 MQtUtil.addWidgetToMayaLayout で安全に埋め込む。"""
    widget._is_workspace_docked = True
    # workspaceControl 側が破棄を管理するため WA_DeleteOnClose を外し二重解放を防ぐ
    widget.setAttribute(Qt.WA_DeleteOnClose, False)
    # QMainWindow の Qt.Window フラグを外さないと独立ウィンドウとして 2 窓に分裂する
    widget.setWindowFlags(Qt.Widget)
    widget_ptr = int(shiboken.getCppPointer(widget)[0])
    OpenMayaUI.MQtUtil.addWidgetToMayaLayout(widget_ptr, int(parent_ptr))
    QWidget.show(widget)


def attach_widget_to_current_workspace_control(widget):
    """Maya ワークスペース復元（uiScript）実行中の現在の workspaceControl へウィジェットを埋め込む。"""
    curr_parent = OpenMayaUI.MQtUtil.getCurrentParent()
    if not curr_parent:
        return False
    _add_widget_to_maya_parent_ptr(widget, curr_parent)
    return True


def embed_widget_in_workspace_control(
    widget,
    workspace_control_name,
    label,
    width=None,
    height=None,
    ui_script=None,
    close_callback=None,
):
    """workspaceControl を作成し、MQtUtil.addWidgetToMayaLayout で 1 ウィンドウとして埋め込む。"""
    try:
        if cmds.workspaceControl(workspace_control_name, exists=True):
            cmds.deleteUI(workspace_control_name)
    except Exception:
        pass

    init_w = int(width) if width is not None else max(320, int(widget.width()))
    init_h = int(height) if height is not None else max(240, int(widget.height()))

    cmds.workspaceControl(
        workspace_control_name,
        label=label,
        retain=False,
        loadImmediately=True,
        floating=True,
        initialWidth=init_w,
        widthProperty="free",
        initialHeight=init_h,
        heightProperty="free",
    )

    parent_ptr = OpenMayaUI.MQtUtil.getCurrentParent()
    if not parent_ptr:
        parent_ptr = OpenMayaUI.MQtUtil.findControl(workspace_control_name)
    if not parent_ptr:
        raise RuntimeError("Failed to find created workspaceControl: {0}".format(workspace_control_name))
    _add_widget_to_maya_parent_ptr(widget, parent_ptr)

    if ui_script:
        try:
            cmds.workspaceControl(workspace_control_name, edit=True, uiScript=ui_script)
        except Exception:
            pass
    if close_callback:
        try:
            cmds.workspaceControl(workspace_control_name, edit=True, closeCommand=close_callback)
        except Exception:
            pass

    try:
        cmds.workspaceControl(workspace_control_name, edit=True, restore=True)
    except Exception:
        pass
    return workspace_control_name
    
@contextlib.contextmanager
def undo_chunk(chunk_name=None):
    """Maya の Undo チャンクを安全に開閉するコンテキストマネージャ。"""
    if chunk_name:
        cmds.undoInfo(openChunk=True, chunkName=chunk_name)
    else:
        cmds.undoInfo(openChunk=True)
    try:
        yield
    finally:
        cmds.undoInfo(closeChunk=True)


@contextlib.contextmanager
def suspend_undo():
    """元の stateWithoutFlush を退避・復元しながら Undo 記録を一時停止する。"""
    prev_state = True
    try:
        prev_state = bool(cmds.undoInfo(query=True, stateWithoutFlush=True))
    except Exception:
        prev_state = True
    cmds.undoInfo(stateWithoutFlush=False)
    try:
        yield
    finally:
        try:
            cmds.undoInfo(stateWithoutFlush=prev_state)
        except Exception:
            pass


class Callback(object):
    """Qt シグナルから Maya 操作を単一の Undo チャンクで実行するラッパー。"""

    def __init__(self, func, *args, **kwargs):
        self.__func = func
        self.__args = args
        self.__kwargs = kwargs
        func_name = getattr(func, "__name__", "")
        if func_name and func_name != "<lambda>":
            self.__chunk_name = "SIWE_" + func_name
        else:
            self.__chunk_name = "SIWE_Action"

    def __call__(self, *args, **kwargs):
        with undo_chunk(self.__chunk_name):
            return self.__func(*self.__args, **self.__kwargs)
            
#右クリックボタンクラスの作成
class RightClickButton(QPushButton):
    rightClicked = Signal()
    def mouseReleaseEvent(self, e):
        if e.button() == Qt.RightButton:
            self.rightClicked.emit()
        else:
            super(self.__class__, self).mouseReleaseEvent(e)
            
class RightClickToolButton(QToolButton):
    rightClicked = Signal()
    def mouseReleaseEvent(self, e):
        if e.button() == Qt.RightButton:
            self.rightClicked.emit()
        else:
            super(self.__class__, self).mouseReleaseEvent(e)

#ctrl,shiftでフォーカスが飛ばないカスタムラインエディット
class LineEdit(QLineEdit):
    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Control or key == Qt.Key.Key_Shift:
            return
        else:
            super(self.__class__, self).keyPressEvent(event)
        
class EditorDoubleSpinbox(QDoubleSpinBox):
    wheeled = Signal()
    focused = Signal()
    keypressed = Signal()
    mousepressed = Signal()
    
    def __init__(self, parent=None):
        super(self.__class__, self).__init__(parent)
        self.installEventFilter(self)
        
    #ホイールイベントをのっとる
    def wheelEvent(self,e):
        pass
        
    def eventFilter(self, obj, event):
        if event.type() == QEvent.FocusIn:
            self.sel_all_input()
            self.focused.emit()
        if event.type() == QEvent.Wheel:
            raw_delta = event.angleDelta().y() if hasattr(event, 'angleDelta') else event.delta()
            if raw_delta != 0:
                delta = raw_delta / abs(raw_delta)
                shift_mod = self.check_shift_modifiers()
                ctrl_mod = self.check_ctrl_modifiers()
                if shift_mod:
                    self.setValue(self.value() + delta / 10.0)
                elif ctrl_mod:
                    self.setValue(self.value() + delta * 10.0)
                else:
                    self.setValue(self.value() + delta)
                cmds.evalDeferred(self.emit_wheel_event)
        if event.type() == QEvent.KeyPress:
            self.keypressed.emit()
        if event.type() == QEvent.MouseButtonPress:
            self.mousepressed.emit()
        return False
        
    def emit_wheel_event(self):
        self.wheeled.emit()
    #ウェイト入力窓を選択するジョブ
    def sel_all_input(self):
        cmds.evalDeferred(self.select_box_all)
    #スピンボックスの数値を全選択する
    def select_box_all(self):
        try:
            self.selectAll()
        except Exception:
            pass
            
    def check_shift_modifiers(self):
        mods = QApplication.keyboardModifiers()
        isShiftPressed =  mods & Qt.ShiftModifier
        shift_mod = bool(isShiftPressed)
        return shift_mod
        
    def check_ctrl_modifiers(self):
        mods = QApplication.keyboardModifiers()
        isCtrlPressed =  mods & Qt.ControlModifier
        ctrl_mod = bool(isCtrlPressed)
        return ctrl_mod
        
#フラットボタンを作って返す
def make_flat_btton(icon=None, name='', text=200, bg=[54, 51, 51], ui_color=68, border_col=180, checkable=True, w_max=None, w_min=None, push_col=120, 
                                h_max=None, h_min=None, policy=None, icon_size=None, tip=None, flat=True, hover=True, destroy_flag=False, context=None):
    button = RightClickButton()
    button.setText(name)
    if checkable:
        button.setCheckable(True)#チェックボタンに
    if icon:
        button.setIcon(QIcon(icon))
    if flat:
        button.setFlat(True)#ボタンをフラットに
        change_button_color(button, textColor=text, bgColor=ui_color, hiColor=bg, mode='button', hover=hover, destroy=destroy_flag, dsColor=border_col)
        button.toggled.connect(lambda : change_button_color(button, textColor=text, bgColor=ui_color, hiColor=bg, mode='button', toggle=True, hover=hover, destroy=destroy_flag, dsColor=border_col))
    else:
        button.setFlat(False)
        change_button_color(button, textColor=text, bgColor=bg, hiColor=push_col, mode='button', hover=hover, destroy=destroy_flag, dsColor=border_col)
    if w_max:
        button.setMaximumWidth(w_max)
    if w_min:
        button.setMinimumWidth(w_min)
    if h_max:
        button.setMaximumHeight(h_max)
    if h_min:
        button.setMinimumHeight(h_min)
    if icon_size:
        button.setIconSize(QSize(*icon_size))
    if policy:#拡大縮小するようにポリシー設定
        button.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Expanding)
    if tip:
        button.setToolTip(tip)
    if context:#コンテキストメニュー設定
        button.setContextMenuPolicy(Qt.CustomContextMenu)
        button.customContextMenuRequested.connect(context)
    return button
    
#ウィジェットカラーを変更する関数
def change_widget_color(widget, 
                                        hibgColor = [100, 140, 180],
                                        hitxColor = 255,
                                        textColor=200, 
                                        bgColor=68,
                                        baseColor=42,
                                        windowText=None):
    '''引数
    widget 色を変えたいウィジェットオブジェクト
    bgColor 背景色をRGBのリストか0～255のグレースケールで指定、省略可能。
    '''
    #リスト型でなかったらリスト変換、グレースケールが指定ができるように。
    if not isinstance(hibgColor, list):
        hibgColor = [hibgColor, hibgColor, hibgColor]
    if not isinstance(hitxColor, list):
        hitxColor = [hitxColor, hitxColor, hitxColor]
    if not isinstance(textColor, list):
        textColor = [textColor, textColor, textColor]
    if not isinstance(bgColor, list):
        bgColor = [bgColor, bgColor, bgColor]
    if not isinstance(baseColor, list):
        baseColor = [baseColor, baseColor, baseColor]
        
    #色指定
    bgColor = QColor(*bgColor)
    textColor = QColor(*textColor)
    hibgColor = QColor(*hibgColor)
    hitxColor = QColor(*hitxColor)
    baseColor = QColor(*baseColor)
    #ウィジェットのカラー変更
    palette = QPalette()
    palette.setColor(QPalette.Button, bgColor)
    if MAYA_VER >= 2025:
        palette.setColor(QPalette.Window, bgColor)
    else:
        palette.setColor(QPalette.Background, bgColor)
    palette.setColor(QPalette.Base, baseColor)
    palette.setColor(QPalette.Text, textColor)
    
    palette.setColor(QPalette.ButtonText, textColor)
    palette.setColor(QPalette.Highlight, hibgColor)
    palette.setColor(QPalette.HighlightedText, hitxColor)
    
    #ウィンドウテキストの特殊処理
    if windowText is not None:
        if not isinstance(windowText, list):
            windowText = [windowText, windowText, windowText]
        windowTextColor = QColor(*windowText)
        #print(windowText)
        palette.setColor(QPalette.WindowText, windowTextColor)
    # ウィジェットにパレットを設定
    widget.setAutoFillBackground(True)
    widget.setPalette(palette)
    
'''
パレットを使って指定する色は次のものがある。
WindowText
Button
Light
Midlight
Dark
Mid
Text
BrightText
ButtonText
Base
Window
Shadow
Highlight
HighlightedText
Link
LinkVisited
AlternateBase
NoRole
ToolTipBase
ToolTipText
NColorRoles = ToolTipText + 1
Foreground = WindowText
Background = Window // ### Qt 5: remove
'''
def change_border_style(button):
    button. setStyleSheet('QPushButton{border-style:solid; border-width: 2px; border-color: red ; border-radius: 1px;}' +\
                                    'QPushButton:hover{border-style:solid; border-width: 2px; border-color: red ; border-radius: 1px;}'+\
                                    'QPushButton:pressed{border-style:solid; border-width: 2px; border-color: red ; border-radius: 1px;}')

#ボタンカラーを変更する関数
def change_button_color(button, textColor=200, bgColor=68, hiColor=68, hiText=255, hiBg=[97, 132, 167], dsColor=[255, 128, 128],
                                        mode='common', toggle=False, hover=True, destroy=False, dsWidth=1):
    '''引数
    button 色を変えたいウィジェットオブジェクト
    textColor ボタンのテキストカラーをRGBのリストか0～255のグレースケールで指定、省略可能。
    bgColor 背景色をRGBのリストか0～255のグレースケールで指定、省略可能。
    '''
    #リスト型でなかったらリスト変換、一ケタでグレー指定ができるように。
    textColor = to_3_list(textColor)
    bgColor = to_3_list(bgColor)
    hiColor = to_3_list(hiColor)
    hiText = to_3_list(hiText)
    hiBg = to_3_list(hiBg)
    dsColor = to_3_list(dsColor)
    #ボタンをハイライトカラーにする
    if toggle and button.isChecked():
        bgColor = hiColor
    #ホバー設定なら明るめの色を作る
    if hover:
        hvColor = map(lambda a:a+20, bgColor)
    else:
        hvColor = bgColor
    #RGBをスタイルシートの16進数表記に変換
    textHex =  convert_2_hex(textColor)
    bgHex = convert_2_hex(bgColor)
    hvHex = convert_2_hex(hvColor)
    hiHex = convert_2_hex(hiColor)
    htHex = convert_2_hex(hiText)
    hbHex = convert_2_hex(hiBg)
    dsHex = convert_2_hex(dsColor)
    
    #destroy=True
    #ボタンはスタイルシートで色変更、色は16進数かスタイルシートの色名で設定するので注意
    if mode == 'common':
        button.setStyleSheet('color: '+textHex+' ; background-color: '+bgHex)
    if mode == 'button':
        if not destroy:
            button. setStyleSheet('QPushButton{background-color: '+bgHex+'; color:  '+textHex+' ; border: black 0px}' +\
                                            'QPushButton:hover{background-color: '+hvHex+'; color:  '+textHex+' ; border: black 0px}'+\
                                            'QPushButton:pressed{background-color: '+hiHex+'; color: '+textHex+'; border: black 2px}')
        if destroy:
            button. setStyleSheet('QPushButton{background-color: '+bgHex+'; color:  '+textHex+'; border-style:solid; border-width: '+str(dsWidth)+'px; border-color:'+dsHex+'; border-radius: 0px;}' +\
                                            'QPushButton:hover{background-color: '+hvHex+'; color:  '+textHex+'; border-style:solid; border-width: '+str(dsWidth)+'px; border-color:'+dsHex+'; border-radius: 0px;}'+\
                                            'QPushButton:pressed{background-color: '+hiHex+'; color: '+textHex+'; border-style:solid; border-width: '+str(dsWidth)+'px; border-color:'+dsHex+'; border-radius: 0px;}')
    if mode == 'window':
        button. setStyleSheet('color: '+textHex+';'+\
                        'background-color: '+bgHex+';'+\
                        'selection-color: '+htHex+';'+\
                        'selection-background-color: '+hbHex+';')
 
    '''
    ## 最終的に設定する変数
    style = ''
    ## 枠線の色と太さ
    # border = 'border: 2px solid gray;'
    border = 'border-style:solid; border-width: 1px; border-color:gray;'
    ## 枠線の丸み
    borderRadius = 'border-radius: %spx;' % (30/2)
    ## ボタンのスタイルを作成
    buttonStyle = 'QPushButton{%s %s}' % (border, borderRadius)
    ## ボタンのスタイルを追加 
    style += buttonStyle
    ## 上記のパラメータを設定
    button.setStyleSheet(style)
    '''
    
    '''
    #スタイルシート参考
    button. setStyleSheet('QPushButton{background-color: cyan; color: black; border: black 2px} +\
                                    QPushButton:hover{background-color: green; color: black; border: black 2px} +\
                                    QPushButton:pressed{background-color: red; color: black; border: black 2px}')
    '''
def to_3_list(item):
    if not isinstance(item, list):
        item = [item]*3
    return item
    
#16真数に変換する
def convert_2_hex(color):
    hex = '#'
    for var in color:
        #format(10進数, 'x')で16進数変換
        var = format(var, 'x')
        if  len(var) == 1:
            #桁数合わせのため文字列置換
            hex = hex+'0'+str(var)
        else:
            hex = hex+str(var)
    return hex

#垂直分割線を追加する関数
def make_v_line():
    vline = QFrame()
    vline.setFrameShape(QFrame.VLine)
    vline.setFrameShadow(QFrame.Sunken)
    return vline
    
#水平分割線を追加する関数
def make_h_line():
    hline = QFrame()
    hline.setFrameShape(QFrame.HLine)
    hline.setFrameShadow(QFrame.Sunken)
    return hline
    
# index :Noneの場合全列処理
def set_header_width(widget, index=None, space=0, min=200):

    if hasattr(widget.header(), 'setResizeMode'):
        # PySide
        resize_mode = widget.header().setResizeMode
    else:
        # PySide2
        resize_mode = widget.header().setSectionResizeMode

    def resize_main(index):
        resize_mode(index, QHeaderView.ResizeToContents)
        width = widget.columnWidth(index) + space
        widget.setColumnWidth(index, width)
        resize_mode(index, QHeaderView.Interactive)
        if width < 200 and index == 0:
            widget.setColumnWidth(0,min)
            return

    if index is None:
        count = widget.columnCount()
        for i in range(count):
            resize_main(i)
    else:
        resize_main(index)
        
#-------------------------------------------------------------
#Shift,Ctrlなどのモディファイヤが押されてるかどうかを判定する関数            
def check_key_modifiers(modifire):
    mods = QApplication.keyboardModifiers()
    isPressed =  mods & modifire
    return bool(isPressed)
    
    
    
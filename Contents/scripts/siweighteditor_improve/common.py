# -*- coding: utf-8 -*-
import functools
import datetime as dt
import maya.cmds as cmds

from .helpers.math_vector import round_half_up
from .helpers.component import conv_comp
from .helpers.dag import search_polygon_mesh as _search_polygon_mesh
    
DEBUG_TIMER = False


def timer(func):
    """処理時間計測用のデバッグデコレータ（通常時は素通しする）。"""
    if not DEBUG_TIMER:
        return func

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        start = dt.datetime.today()
        result = func(*args, **kwargs)
        end = dt.datetime.today()
        print('----------------------------------')
        print('end:', end)
        print('start:', start)
        print('running:', end - start, func)
        print('-------------------------------------------------------------')
        return result
    return wrapper

class LapCounter():
    def __init__(self):
        self.lap_times = 0
        self.lap_list = []
        self.start = dt.datetime.today()
    def count(self):
        self.end = dt.datetime.today()
        lap_str = 'lap_time :', self.lap_times, ':', self.end - self.start
        self.lap_list.append(lap_str)
        self.lap_times += 1
        self.start = dt.datetime.today()
    def lap_print(self):
        print('----------------------------------')
        for lap_time in self.lap_list:
            print(lap_time)
        
def search_polygon_mesh(object, serchChildeNode=False, fullPath=False, mesh=True, nurbs=False):
    """選択対象からポリゴンメッシュ／NURBS を探索する互換ラッパー。"""
    return _search_polygon_mesh(
        object,
        search_children=serchChildeNode,
        full_path=fullPath,
        mesh=mesh,
        nurbs=nurbs,
    )
        
class TemporaryReparent():
    '''
    一時的に子供のノードをダミーロケータの子供に退避、再親子付けする関数。
    ウェイト操作、UVSet操作など親子付けがあると処理が破たんする場合に利用
    parent→カットしてダミーに親子付けするか、ダミーから再親子付けするか 'cut'or'reparent'or'create'or'delete'
    createした場合はダミーペアレントを戻り値として返す
    objects→カット、リペアレントする対象親ノード
    dummyParent→リペアレントする場合は作成したダミーペアレントのノードを渡す。
    '''
    DEFAULT_NODE_TYPES = ('transform', 'joint', 'KTG_ModelRoot', 'KTG_SSCTransform')

    def main(self, objects=None, dummyParent=None, srtDummyParent=None, mode='cut', preSelection=None):
        self.node_list = list(self.DEFAULT_NODE_TYPES)
        self.objects = objects
        self.dummyParent = dummyParent
        self.srtDummyParent = srtDummyParent
        self.preSelection = preSelection
        # リストタイプじゃなかったらリストに変換する
        if not isinstance(self.objects, list):
            temp = self.objects
            self.objects = []
            self.objects.append(temp)
        for self.node in self.objects:
            if mode == 'create':
                self.dummyParent = cmds.spaceLocator(name='dummyLocatorForParent')
                return self.dummyParent
            elif mode == 'delete':
                cmds.delete(self.dummyParent)
                return
            elif mode == 'cut':
                self.cutChildNode()
                return
            elif mode == 'custom_cut':
                self.customCutChildNode()
                return
            elif mode == 'parent':
                self.reparentNode()
                return

    def cutChildNode(self):
        # 処理ノードの親子を取得しておく
        nodeChildren = cmds.listRelatives(self.node, children=True, fullPath=True) or []
        for child in nodeChildren:
            # 子のノードがトランスフォームならダミーに親子付けして退避
            if cmds.nodeType(child) in self.node_list:
                cmds.parent(child, self.dummyParent)
                
    #フリーズトランスフォーム用に場合分け親子付け関数を用意
    #子を含むマルチ選択状態の場合は別のダミー親につけてフリーズ後のSRT状態を調整する
    def customCutChildNode(self):
        nodeChildren = cmds.listRelatives(self.node, children=True, fullPath=True) or []
        for child in nodeChildren:
            if cmds.nodeType(child) in self.node_list:
                if child in self.preSelection:
                    #print('parent to dummy')
                    cmds.parent(child, self.dummyParent)
                else:
                    #print('parent to srt dummy')
                    cmds.parent(child, self.srtDummyParent)

    def reparentNode(self):
        dummyChildren = cmds.listRelatives(self.dummyParent, children=True, fullPath=True) or []
        for child in dummyChildren:
            if cmds.nodeType(child) in self.node_list:
                cmds.parent(child, self.node)
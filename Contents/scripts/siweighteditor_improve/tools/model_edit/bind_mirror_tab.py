# -*- coding: utf-8 -*-
"""バインド / ミラー＆コピー タブの UI とハンドラ。"""

from maya import cmds
import maya.api.OpenMaya as om2

from ... import lang
from ... import qt
from ...qt import *
from .. import rig_cleanup_helper
from .. import unweighted_bind_window
from .. import unweighted_bone_bind
from .. import weight_mirror_copy_helper
from .core import _get_skin_cluster

class BindMirrorTabMixin(object):
    """バインド / ミラー＆コピー タブの UI 構築とイベント処理を提供する Mixin。"""

    def _build_bind_skin_tab(self):
        """バインド専用タブ（安全バインド・ウェイト無しメッシュ一覧・ウェイト無しボーン一覧）を構築する。"""
        outer = QWidget(self)
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        scroll.setWidget(tab)
        outer_layout.addWidget(scroll)

        bind_intro = QLabel(
            lang.Lang(
                en="Weight Phase - Bind tools: safely add joints while keeping existing weights, or batch-bind unweighted meshes and bones.",
                ja=u"【ウェイト作業】既存ウェイトを保ったままの安全なジョイント追加バインド、およびウェイト無しメッシュ／ボーンの一括割り当てを行います。",
            ).output()
        )
        bind_intro.setWordWrap(True)
        qt.change_button_color(bind_intro, textColor=[200, 240, 220], bgColor=[38, 56, 48])
        bind_intro.setMargin(5)
        layout.addWidget(bind_intro)

        # ボーンの安全バインド（既存ウェイト維持）
        bind_box = QGroupBox(
            lang.Lang(
                en="Safe Bind Skin for Selected Joints (Preserves Existing Weights)",
                ja=u"ボーンの安全バインド（既存ウェイトを維持して選択ジョイント・子をバインド）",
            ).output()
        )
        bind_layout = QVBoxLayout(bind_box)
        bind_layout.setContentsMargins(8, 6, 8, 6)
        bind_layout.setSpacing(5)

        bind_mode_row = QHBoxLayout()
        bind_mode_row.setSpacing(6)
        bind_mode_row.addWidget(
            QLabel(lang.Lang(en="Weight Mode:", ja=u"ウェイト割当:").output())
        )
        self.safe_bind_mode_combo = QComboBox(self)
        self.safe_bind_mode_combo.addItem(
            lang.Lang(
                en="Mirror from Opposite Bone (e.g. Left -> Right, keeps existing)",
                ja=u"反対側ボーンからミラー転写（例: Left → Right・既存ウェイト保護）",
            ).output(),
            "mirror_opposite",
        )
        self.safe_bind_mode_combo.addItem(
            lang.Lang(
                en="Auto-Bind Nearby Vertices (blends new bone, keeps existing)",
                ja=u"近傍の自動バインドで初期ウェイト割当（既存ウェイト保護）",
            ).output(),
            "auto_bind_new",
        )
        self.safe_bind_mode_combo.addItem(
            lang.Lang(
                en="Add Influence Only (weight = 0.0, untouched existing)",
                ja=u"インフルエンス追加のみ（ウェイト 0・既存ウェイト維持）",
            ).output(),
            "add_zero_only",
        )
        self.safe_bind_mode_combo.setToolTip(
            lang.Lang(
                en="Select target joint(s) only (auto-detects shared skinned mesh) or select joints + mesh together.\nExisting weights on other bones/sides remain untouched.",
                ja=u"ジョイントだけ選択すれば同一スケルトンのスキニング済みメッシュを自動検出します（メッシュ同時選択も可）。\n他のボーンや反対側の既存ウェイトを壊さずに安全にバインドします。",
            ).output()
        )
        bind_mode_row.addWidget(self.safe_bind_mode_combo, 1)
        bind_layout.addLayout(bind_mode_row)

        bind_opt_row = QHBoxLayout()
        bind_opt_row.setSpacing(10)
        self.safe_bind_children_chk = QCheckBox(
            lang.Lang(en="Include child joints", ja=u"選択ジョイントの子階層も含める").output()
        )
        self.safe_bind_children_chk.setChecked(True)
        bind_opt_row.addWidget(self.safe_bind_children_chk)

        self.safe_bind_unlock_chk = QCheckBox(
            lang.Lang(
                en="Unlock added influences (ready to adjust)",
                ja=u"追加後にインフルエンスロックを解除",
            ).output()
        )
        self.safe_bind_unlock_chk.setChecked(True)
        bind_opt_row.addWidget(self.safe_bind_unlock_chk)
        bind_opt_row.addStretch(1)
        bind_layout.addLayout(bind_opt_row)

        bind_btn_row = QHBoxLayout()
        bind_btn_row.setSpacing(6)
        self.exec_safe_bind_but = QPushButton(
            lang.Lang(
                en="Safe Bind Selected Joint(s) to Skin (Keep Existing Weights)",
                ja=u"選択ジョイントを安全にバインド（既存ウェイト維持）",
            ).output()
        )
        self.exec_safe_bind_but.setMinimumHeight(28)
        self.exec_safe_bind_but.setToolTip(
            lang.Lang(
                en="Run at bind pose (frame 0) for cleanest deformation. Supports 1-click Undo (Ctrl+Z).",
                ja=u"バインドポーズ（基準フレーム）での実行を推奨します。Ctrl+Z 1 回で元に戻せます。",
            ).output()
        )
        self.exec_safe_bind_but.clicked.connect(self.run_safe_bind_selected_joints)
        bind_btn_row.addWidget(self.exec_safe_bind_but, 1)
        bind_layout.addLayout(bind_btn_row)

        list_bind_row = QHBoxLayout()
        list_bind_row.setSpacing(6)

        self.open_unweighted_bind_but = QPushButton(
            lang.Lang(
                en="Bind Unweighted Meshes...",
                ja=u"ウェイト無しメッシュ一覧バインド...",
            ).output()
        )
        self.open_unweighted_bind_but.setMinimumHeight(28)
        self.open_unweighted_bind_but.setToolTip(
            lang.Lang(
                en="Open a list window showing meshes with no weights and destination bones so you can pick and bind them at a glance.",
                ja=u"ウェイトが 1 つも入っていないメッシュと割り当て先ボーンを一覧ウィンドウで選択・確認してバインドできます。",
            ).output()
        )
        qt.change_button_color(
            self.open_unweighted_bind_but,
            textColor=[235, 230, 255],
            bgColor=[66, 56, 86],
            hiColor=[114, 92, 160],
            mode="button",
            hover=True,
            destroy=True,
            dsColor=[152, 134, 198],
        )
        self.open_unweighted_bind_but.clicked.connect(self.open_unweighted_bind_window)
        list_bind_row.addWidget(self.open_unweighted_bind_but, 1)

        self.open_unweighted_bone_bind_but = QPushButton(
            lang.Lang(
                en="Bind Unweighted Bones (Skirt / Chain)...",
                ja=u"ウェイト無しボーン一覧バインド...",
            ).output()
        )
        self.open_unweighted_bone_bind_but.setMinimumHeight(28)
        self.open_unweighted_bone_bind_but.setToolTip(
            lang.Lang(
                en="Scan joints without weights (e.g. newly added skirt chains), auto-assign clean opening weights at Frame 0, and configure leg collision nodes.",
                ja=u"新規追加したスカートボーン等のウェイト無しボーンを調査・一覧表示し、0F で綺麗に開く自動ウェイト割り当てや足めり込み回避ノード設定を行います。",
            ).output()
        )
        qt.change_button_color(
            self.open_unweighted_bone_bind_but,
            textColor=[225, 245, 255],
            bgColor=[48, 72, 92],
            hiColor=[72, 114, 150],
            mode="button",
            hover=True,
            destroy=True,
            dsColor=[124, 174, 214],
        )
        self.open_unweighted_bone_bind_but.clicked.connect(self.open_unweighted_bone_bind_window)
        list_bind_row.addWidget(self.open_unweighted_bone_bind_but, 1)
        bind_layout.addLayout(list_bind_row)
        layout.addWidget(bind_box)

        layout.addStretch(1)
        return outer

    def _build_bind_mirror_tab(self):
        """ミラー / コピー / 頂点貼付タブ（高精度ウェイトミラー・安全コピー・選択頂点クリップボード）を構築する。"""
        outer = QWidget(self)
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        scroll.setWidget(tab)
        outer_layout.addWidget(scroll)

        # 高精度スキンウェイト・ミラー（ボーン / メッシュ / 頂点すべて対応）
        mirror_box = QGroupBox(
            lang.Lang(
                en="Precision Skin Weight Mirror (Works with Bones / Meshes / Vertices)",
                ja=u"高精度スキンウェイト・ミラー（ボーン / メッシュ / 頂点すべて対応）",
            ).output()
        )
        mirror_layout = QVBoxLayout(mirror_box)
        mirror_layout.setContentsMargins(8, 6, 8, 6)
        mirror_layout.setSpacing(5)

        mirror_guide = QLabel(
            lang.Lang(
                en="Works with Bones (auto-detects mesh & weighted side), 1 Mesh (whole mirror), 2+ Meshes (1st -> 2nd mirror), or Vertices only.",
                ja=u"ボーン選択（共有メッシュ＆ウェイト側を自動判定）・1 メッシュ全体・2 メッシュ間（1番目→2番目）・選択頂点のみのどれでも動作します。",
            ).output()
        )
        mirror_guide.setWordWrap(True)
        qt.change_button_color(mirror_guide, textColor=[215, 222, 232], bgColor=[48, 50, 56])
        mirror_guide.setMargin(5)
        mirror_layout.addWidget(mirror_guide)

        mir_dir_row = QHBoxLayout()
        mir_dir_row.setSpacing(6)
        mir_dir_row.addWidget(QLabel(lang.Lang(en="Direction:", ja=u"ミラー方向:").output()))
        self.mirror_dir_combo = QComboBox(self)
        self.mirror_dir_combo.addItem(
            lang.Lang(
                en="Auto (From weighted bone / +X -> -X for mesh)",
                ja=u"自動判定（ボーン選択時はウェイト側から自動 / メッシュは +X → -X）",
            ).output(),
            "auto",
        )
        self.mirror_dir_combo.addItem(
            lang.Lang(en="+X -> -X (Character Left -> Right)", ja=u"+X → -X（キャラ左 → 右）").output(),
            "pos_to_neg",
        )
        self.mirror_dir_combo.addItem(
            lang.Lang(en="-X -> +X (Character Right -> Left)", ja=u"-X → +X（キャラ右 → 左）").output(),
            "neg_to_pos",
        )
        mir_dir_row.addWidget(self.mirror_dir_combo, 2)

        mir_dir_row.addWidget(QLabel(lang.Lang(en="Plane:", ja=u"対称面:").output()))
        self.mirror_plane_combo = QComboBox(self)
        self.mirror_plane_combo.addItem("YZ (X)", "YZ")
        self.mirror_plane_combo.addItem("XZ (Y)", "XZ")
        self.mirror_plane_combo.addItem("XY (Z)", "XY")
        self.mirror_plane_combo.setMaximumWidth(86)
        mir_dir_row.addWidget(self.mirror_plane_combo, 0)
        mirror_layout.addLayout(mir_dir_row)

        mir_sample_row = QHBoxLayout()
        mir_sample_row.setSpacing(6)
        mir_sample_row.addWidget(QLabel(lang.Lang(en="Sampling:", ja=u"補間方式:").output()))
        self.mirror_sample_combo = QComboBox(self)
        self.mirror_sample_combo.addItem(
            lang.Lang(
                en="Auto (Exact vertex snap + Surface Barycentric for offsets)",
                ja=u"自動（一致頂点はそのまま / ズレはサーフェス重心補間）",
            ).output(),
            "auto",
        )
        self.mirror_sample_combo.addItem(
            lang.Lang(
                en="Surface Barycentric (Smooth across different topology)",
                ja=u"サーフェス重心補間（トポロジ違い・非対称向け）",
            ).output(),
            "surface",
        )
        self.mirror_sample_combo.addItem(
            lang.Lang(en="Nearest Vertex", ja=u"最寄り頂点").output(),
            "nearest",
        )
        mir_sample_row.addWidget(self.mirror_sample_combo, 1)
        mirror_layout.addLayout(mir_sample_row)

        mir_opt_grid = QGridLayout()
        mir_opt_grid.setSpacing(4)
        self.mirror_children_chk = QCheckBox(
            lang.Lang(en="Include child bones (on bone selection)", ja=u"子ボーンも含める（ボーン選択時）").output()
        )
        self.mirror_children_chk.setChecked(True)
        mir_opt_grid.addWidget(self.mirror_children_chk, 0, 0)

        self.mirror_auto_add_chk = QCheckBox(
            lang.Lang(en="Auto-add missing opposite bones", ja=u"未登録の反対側ボーンを自動追加").output()
        )
        self.mirror_auto_add_chk.setChecked(True)
        mir_opt_grid.addWidget(self.mirror_auto_add_chk, 0, 1)

        self.mirror_center_eq_chk = QCheckBox(
            lang.Lang(en="Equalize center seam weights", ja=u"中央シームの左右ウェイトを均等化").output()
        )
        self.mirror_center_eq_chk.setChecked(True)
        mir_opt_grid.addWidget(self.mirror_center_eq_chk, 1, 0)

        self.mirror_pos_fallback_chk = QCheckBox(
            lang.Lang(en="Position fallback matching", ja=u"位置フォールバック照合（命名外対応）").output()
        )
        self.mirror_pos_fallback_chk.setChecked(True)
        mir_opt_grid.addWidget(self.mirror_pos_fallback_chk, 1, 1)
        mirror_layout.addLayout(mir_opt_grid)

        mir_btn_row = QHBoxLayout()
        mir_btn_row.setSpacing(6)
        self.exec_precision_mirror_but = QPushButton(
            lang.Lang(en="Execute Precision Weight Mirror", ja=u"高精度ウェイトミラーを実行").output()
        )
        self.exec_precision_mirror_but.setMinimumHeight(30)
        self.exec_precision_mirror_but.clicked.connect(self.run_precision_weight_mirror)
        mir_btn_row.addWidget(self.exec_precision_mirror_but, 2)

        self.diag_mirror_but = QPushButton(
            lang.Lang(en="Check Pairs (Preview)", ja=u"対応ボーン診断").output()
        )
        self.diag_mirror_but.setMinimumHeight(30)
        self.diag_mirror_but.clicked.connect(self.run_diagnose_weight_mirror)
        mir_btn_row.addWidget(self.diag_mirror_but, 1)
        mirror_layout.addLayout(mir_btn_row)
        layout.addWidget(mirror_box)

        # 安全・高精度ウェイトコピー（別メッシュ / 頂点部分コピー / 左右反転コピー対応）
        copy_box = QGroupBox(
            lang.Lang(
                en="Safe & Accurate Weight Copy (Mesh -> Mesh / Vertices / Mirrored Part)",
                ja=u"安全・高精度ウェイトコピー（別メッシュ / 頂点部分 / 左右パーツ反転対応）",
            ).output()
        )
        copy_layout = QVBoxLayout(copy_box)
        copy_layout.setContentsMargins(8, 6, 8, 6)
        copy_layout.setSpacing(5)

        src_row = QHBoxLayout()
        src_row.setSpacing(6)
        self.copy_src_label = QLabel(
            lang.Lang(
                en="Source Mesh: (Not set - or select Source -> Target meshes directly)",
                ja=u"コピー元: 未登録（または コピー元 → コピー先 の順に 2 メッシュ直接選択でも可）",
            ).output()
        )
        self.copy_src_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.copy_src_label.setFixedHeight(24)
        qt.change_button_color(self.copy_src_label, textColor=[200, 225, 245], bgColor=[42, 46, 54])
        self.copy_src_label.setMargin(4)
        src_row.addWidget(self.copy_src_label, 1)

        self.set_copy_src_but = QPushButton(
            lang.Lang(en="Set Source", ja=u"コピー元登録").output()
        )
        self.set_copy_src_but.setFixedHeight(24)
        self.set_copy_src_but.clicked.connect(self.register_weight_copy_source)
        src_row.addWidget(self.set_copy_src_but, 0)

        self.clear_copy_src_but = QPushButton(
            lang.Lang(en="Clear", ja=u"クリア").output()
        )
        self.clear_copy_src_but.setFixedHeight(24)
        self.clear_copy_src_but.setMaximumWidth(56)
        self.clear_copy_src_but.clicked.connect(self.clear_weight_copy_source)
        src_row.addWidget(self.clear_copy_src_but, 0)
        copy_layout.addLayout(src_row)

        copy_mode_row = QHBoxLayout()
        copy_mode_row.setSpacing(6)
        copy_mode_row.addWidget(QLabel(lang.Lang(en="Transfer:", ja=u"転送方式:").output()))
        self.copy_mode_combo = QComboBox(self)
        self.copy_mode_combo.addItem(
            lang.Lang(
                en="Auto (Index if matching / Surface Barycentric otherwise)",
                ja=u"自動（頂点一致はインデックス / 異なる場合はサーフェス重心補間）",
            ).output(),
            "auto",
        )
        self.copy_mode_combo.addItem(
            lang.Lang(
                en="Surface Barycentric (Best for clothing / different topology)",
                ja=u"サーフェス重心補間（衣装・別トポロジ向け）",
            ).output(),
            "surface",
        )
        self.copy_mode_combo.addItem(
            lang.Lang(en="Nearest Vertex", ja=u"最寄り頂点").output(),
            "nearest",
        )
        self.copy_mode_combo.addItem(
            lang.Lang(en="Vertex Index Only (Same topology)", ja=u"頂点インデックス（同一トポロジ専用）").output(),
            "index",
        )
        copy_mode_row.addWidget(self.copy_mode_combo, 1)
        copy_layout.addLayout(copy_mode_row)

        copy_opt_row = QHBoxLayout()
        copy_opt_row.setSpacing(10)
        self.copy_mirror_chk = QCheckBox(
            lang.Lang(en="Mirror L <-> R while copying", ja=u"左右反転（ミラー）してコピー").output()
        )
        self.copy_mirror_chk.setChecked(False)
        copy_opt_row.addWidget(self.copy_mirror_chk)

        self.copy_auto_bind_chk = QCheckBox(
            lang.Lang(en="Auto-bind / add missing bones", ja=u"未バインド自動バインド＆不足ボーン追加").output()
        )
        self.copy_auto_bind_chk.setChecked(True)
        copy_opt_row.addWidget(self.copy_auto_bind_chk)
        copy_opt_row.addStretch(1)
        copy_layout.addLayout(copy_opt_row)

        self.exec_safe_copy_but = QPushButton(
            lang.Lang(
                en="Copy Weights Safely to Selected Mesh(es) / Vertices",
                ja=u"選択メッシュ / 頂点へ安全にウェイトをコピー",
            ).output()
        )
        self.exec_safe_copy_but.setMinimumHeight(30)
        self.exec_safe_copy_but.clicked.connect(self.run_safe_weight_copy)
        copy_layout.addWidget(self.exec_safe_copy_but)
        layout.addWidget(copy_box)

        # 選択頂点のウェイト一時保存 ＆ ウェイト・ジョイント変換貼り付け
        clip_box = QGroupBox(
            lang.Lang(
                en="Selected Vertex Weight Clipboard (Save & Paste with Joint Remap)",
                ja=u"選択頂点のウェイト一時保存 ＆ ウェイト・ジョイント変換貼り付け",
            ).output()
        )
        clip_layout = QVBoxLayout(clip_box)
        clip_layout.setContentsMargins(8, 6, 8, 6)
        clip_layout.setSpacing(5)

        clip_guide = QLabel(
            lang.Lang(
                en="Simple flow: Select Verts -> Save -> Select Target Verts -> Paste. Auto-maps multi-joint chains (e.g. Index1..4 -> Middle1..4).",
                ja=u"「頂点選択 → 一時保存 → 貼り付け先頂点選択 → 貼り付け実行」だけで、複数ボーン（例: Index1〜4 → Middle1〜4）を自動判定して転写します。",
            ).output()
        )
        clip_guide.setWordWrap(True)
        qt.change_button_color(clip_guide, textColor=[215, 222, 232], bgColor=[48, 50, 56])
        clip_guide.setMargin(5)
        clip_layout.addWidget(clip_guide)

        # 一時保存・貼り付け実行のメイン操作ボタン行
        clip_btn_row = QHBoxLayout()
        clip_btn_row.setSpacing(6)

        self.clip_save_but = QPushButton(
            lang.Lang(en="Save Selected Verts", ja=u"選択頂点を一時保存").output()
        )
        self.clip_save_but.setMinimumHeight(30)
        qt.change_button_color(
            self.clip_save_but,
            textColor=[230, 244, 255],
            bgColor=[52, 74, 96],
            hiColor=[74, 110, 146],
            mode="button",
            hover=True,
        )
        self.clip_save_but.clicked.connect(lambda _checked=False: self.run_save_vertex_weight_clipboard())
        clip_btn_row.addWidget(self.clip_save_but, 2)

        self.clip_paste_but = QPushButton(
            lang.Lang(en="Paste to Selected Verts", ja=u"貼り付け実行").output()
        )
        self.clip_paste_but.setMinimumHeight(30)
        qt.change_button_color(
            self.clip_paste_but,
            textColor=[236, 255, 240],
            bgColor=[46, 94, 68],
            hiColor=[66, 134, 96],
            mode="button",
            hover=True,
        )
        self.clip_paste_but.clicked.connect(lambda _checked=False: self.run_paste_vertex_weight_clipboard())
        clip_btn_row.addWidget(self.clip_paste_but, 2)

        self.clip_clear_but = QPushButton(
            lang.Lang(en="Clear", ja=u"クリア").output()
        )
        self.clip_clear_but.setMinimumHeight(30)
        self.clip_clear_but.setMaximumWidth(58)
        self.clip_clear_but.clicked.connect(lambda _checked=False: self.clear_vertex_weight_clipboard_ui())
        clip_btn_row.addWidget(self.clip_clear_but, 0)
        clip_layout.addLayout(clip_btn_row)

        # 保存中データの 1 行サマリー
        self.clip_status_label = QLabel(
            lang.Lang(
                en="Saved Data: None (Select source vertices and click Save)",
                ja=u"保存データ: なし（コピー元の頂点を選択して「選択頂点を一時保存」を押してください）",
            ).output()
        )
        self.clip_status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.clip_status_label.setFixedHeight(24)
        qt.change_button_color(self.clip_status_label, textColor=[200, 225, 245], bgColor=[42, 46, 54])
        self.clip_status_label.setMargin(4)
        clip_layout.addWidget(self.clip_status_label)

        # ジョイント変換・貼り付け方式オプション行
        clip_opt_row1 = QHBoxLayout()
        clip_opt_row1.setSpacing(6)
        clip_opt_row1.addWidget(QLabel(lang.Lang(en="Joint Remap:", ja=u"ジョイント変換:").output()))
        self.clip_remap_combo = QComboBox(self)
        self.clip_remap_combo.addItem(
            lang.Lang(
                en="Auto (Detect from target vertices)",
                ja=u"自動判定（貼り付け先頂点から自動推定）",
            ).output(),
            "auto",
        )
        self.clip_remap_combo.addItem(
            lang.Lang(en="Keep Original Names", ja=u"変換しない（元のジョイント名のまま）").output(),
            "none",
        )
        self.clip_remap_combo.addItem(
            lang.Lang(en="Mirror L <-> R", ja=u"左右反転（L <-> R）").output(),
            "mirror",
        )
        self.clip_remap_combo.addItem(
            lang.Lang(en="Use Manual Mapping Table", ja=u"手動指定テーブルを使用").output(),
            "manual",
        )
        clip_opt_row1.addWidget(self.clip_remap_combo, 1)

        self.clip_auto_add_chk = QCheckBox(
            lang.Lang(en="Auto-add missing bones", ja=u"不足ボーン自動追加").output()
        )
        self.clip_auto_add_chk.setChecked(True)
        clip_opt_row1.addWidget(self.clip_auto_add_chk, 0)
        clip_layout.addLayout(clip_opt_row1)

        clip_opt_row2 = QHBoxLayout()
        clip_opt_row2.setSpacing(6)
        clip_opt_row2.addWidget(QLabel(lang.Lang(en="Paste Mode:", ja=u"貼り付け方式:").output()))
        self.clip_paste_mode_combo = QComboBox(self)
        self.clip_paste_mode_combo.addItem(
            lang.Lang(
                en="Auto (1 vert = Uniform / Multi = Bone-aligned transfer)",
                ja=u"自動（1頂点=一括 / 複数=ボーン位置合わせ転写）",
            ).output(),
            "auto",
        )
        self.clip_paste_mode_combo.addItem(
            lang.Lang(en="Apply Average Weight to All", ja=u"平均ウェイトを全選択頂点へ適用").output(),
            "average",
        )
        self.clip_paste_mode_combo.addItem(
            lang.Lang(en="Selection Order (1-to-1)", ja=u"選択順 1 対 1").output(),
            "order",
        )
        clip_opt_row2.addWidget(self.clip_paste_mode_combo, 1)
        clip_layout.addLayout(clip_opt_row2)

        # 必要時のみ展開できる詳細・手動変換パネル（既定は折りたたみ）
        self.clip_detail_toggle_but = QPushButton(
            lang.Lang(
                en="> Joint Remap Details / Manual Override (Optional)",
                ja=u"▶ ジョイント変換の確認・手動指定（必要な場合のみ）",
            ).output()
        )
        self.clip_detail_toggle_but.setCheckable(True)
        self.clip_detail_toggle_but.setChecked(False)
        self.clip_detail_toggle_but.setFixedHeight(22)
        self.clip_detail_toggle_but.setStyleSheet("QPushButton { text-align: left; padding-left: 6px; }")
        self.clip_detail_toggle_but.toggled.connect(self._on_clip_detail_toggled)
        clip_layout.addWidget(self.clip_detail_toggle_but)

        self.clip_detail_panel = QWidget(self)
        detail_v = QVBoxLayout(self.clip_detail_panel)
        detail_v.setContentsMargins(2, 2, 2, 2)
        detail_v.setSpacing(4)

        detail_btn_row = QHBoxLayout()
        detail_btn_row.setSpacing(4)

        self.clip_preview_auto_but = QPushButton(
            lang.Lang(en="Preview Auto from Target Verts", ja=u"選択頂点から自動推定プレビュー").output()
        )
        self.clip_preview_auto_but.setFixedHeight(24)
        self.clip_preview_auto_but.clicked.connect(lambda _checked=False: self.preview_clipboard_auto_remap())
        detail_btn_row.addWidget(self.clip_preview_auto_but, 1)

        self.clip_infer_anchor_but = QPushButton(
            lang.Lang(en="Chain-Infer from Selected Bone", ja=u"選択ボーン基準で連鎖設定").output()
        )
        self.clip_infer_anchor_but.setFixedHeight(24)
        self.clip_infer_anchor_but.clicked.connect(lambda _checked=False: self.infer_clipboard_remap_from_selected_bone())
        detail_btn_row.addWidget(self.clip_infer_anchor_but, 1)

        self.clip_assign_row_but = QPushButton(
            lang.Lang(en="Assign Bone to Row", ja=u"選択行へセット").output()
        )
        self.clip_assign_row_but.setFixedHeight(24)
        self.clip_assign_row_but.clicked.connect(lambda _checked=False: self.assign_selected_bone_to_clip_row())
        detail_btn_row.addWidget(self.clip_assign_row_but, 0)
        detail_v.addLayout(detail_btn_row)

        self.clip_map_table = QTableWidget(0, 3, self)
        self.clip_map_table.setHorizontalHeaderLabels([
            lang.Lang(en="Source Joint", ja=u"コピー元ボーン").output(),
            lang.Lang(en="Max Wt", ja=u"最大Wt").output(),
            lang.Lang(en="Target Joint", ja=u"貼り付け先ボーン").output(),
        ])
        self.clip_map_table.verticalHeader().setVisible(False)
        self.clip_map_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.clip_map_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.clip_map_table.setMinimumHeight(110)
        self.clip_map_table.setMaximumHeight(160)
        hh = self.clip_map_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        detail_v.addWidget(self.clip_map_table)

        self.clip_detail_panel.setVisible(False)
        clip_layout.addWidget(self.clip_detail_panel)
        layout.addWidget(clip_box)

        self._clip_manual_map = {}
        self._refresh_vertex_clipboard_ui()

        layout.addStretch(1)
        return outer

    def open_unweighted_bind_window(self):
        """ウェイトが入っていないメッシュ一覧と割り当て先ボーン一覧の専用ウィンドウを開く。"""
        if self.unweighted_bind_window is not None:
            try:
                self.unweighted_bind_window.refresh_lists(apply_viewport_selection=True)
                self.unweighted_bind_window.show()
                self.unweighted_bind_window.raise_()
                self.unweighted_bind_window.activateWindow()
                return
            except Exception:
                self.unweighted_bind_window = None

        self.unweighted_bind_window = unweighted_bind_window.UnweightedMeshBindWindow(
            owner_window=self,
            editor_window=self.editor,
        )
        self.unweighted_bind_window.show()

    def open_unweighted_bone_bind_window(self):
        """ウェイト値が無いボーン一覧と自動ウェイト割り当て・足めり込み回避設定の専用ウィンドウを開く。"""
        win = getattr(self, "unweighted_bone_bind_window", None)
        if win is not None:
            try:
                win.refresh_lists(apply_viewport_selection=True)
                win.show()
                win.raise_()
                win.activateWindow()
                return
            except Exception:
                self.unweighted_bone_bind_window = None

        self.unweighted_bone_bind_window = unweighted_bone_bind.window.UnweightedBoneBindWindow(
            owner_window=self,
            editor_window=self.editor,
        )
        self.unweighted_bone_bind_window.show()

    def run_safe_bind_selected_joints(self):
        """選択ジョイント（必要に応じて子階層含む）を既存ウェイトを維持したまま安全にバインドする。"""
        include_children = self.safe_bind_children_chk.isChecked()
        target_joints = rig_cleanup_helper.collect_target_joints(include_children=include_children)
        if not target_joints:
            self._set_status(
                lang.Lang(
                    en="Select one or more joints to bind (mesh selection is optional).",
                    ja=u"バインドするジョイントをビューポートまたはアウトライナーで選択してください（メッシュは未選択でも自動検出されます）。",
                ).output(),
                error=True,
            )
            return

        selected_meshes = self._get_selected_polygon_transforms()
        mode = self.safe_bind_mode_combo.currentData() or "mirror_opposite"
        unlock_added = self.safe_bind_unlock_chk.isChecked()

        with qt.undo_chunk("SIWE_SafeBindJoints"):
            try:
                res = rig_cleanup_helper.safe_bind_joints_to_meshes(
                    target_joints=target_joints,
                    target_meshes=selected_meshes or None,
                    mode=mode,
                    unlock_added=unlock_added,
                )
            except Exception as exc:
                self._set_status(
                    lang.Lang(en="Safe Bind error: {0}", ja=u"安全バインドエラー: {0}").output().format(exc),
                    error=True,
                )
                return

        added_cnt = len(res["added_influences"])
        vtx_cnt = int(res["weighted_vertices"])
        mesh_cnt = len(res["meshes"])
        pair_cnt = len(res["matched_pairs"])
        new_mesh_cnt = len(res["newly_bound_meshes"])

        if new_mesh_cnt > 0 and added_cnt == 0 and vtx_cnt == 0:
            short_msg = lang.Lang(
                en="Bound {0} joint(s) to {1} unbound mesh(es).",
                ja=u"新規バインド完了 ｜ ジョイント:{0} 本 / メッシュ:{1} 件",
            ).output().format(len(res["target_joints"]), new_mesh_cnt)
        elif mode == "mirror_opposite":
            short_msg = lang.Lang(
                en="Safe Bind (Mirror) done | Meshes:{0} AddedInf:{1} Pairs:{2} MirroredVtx:{3}",
                ja=u"安全バインド（ミラー）完了 ｜ メッシュ:{0} / 追加:{1} 本 / 左右対:{2} / 転写頂点:{3}",
            ).output().format(mesh_cnt, added_cnt, pair_cnt, vtx_cnt)
        elif mode == "auto_bind_new":
            short_msg = lang.Lang(
                en="Safe Bind (Auto) done | Meshes:{0} AddedInf:{1} WeightedVtx:{2}",
                ja=u"安全バインド（近傍自動）完了 ｜ メッシュ:{0} / 追加:{1} 本 / 割当頂点:{2}",
            ).output().format(mesh_cnt, added_cnt, vtx_cnt)
        else:
            short_msg = lang.Lang(
                en="Safe Add Influence done | Meshes:{0} AddedInf:{1} (weight=0)",
                ja=u"安全インフルエンス追加完了 ｜ メッシュ:{0} / 追加:{1} 本（既存ウェイト維持）",
            ).output().format(mesh_cnt, added_cnt)

        detail_lines = [
            lang.Lang(en="Target Joints ({0}):", ja=u"対象ジョイント ({0} 本):").output().format(len(res["target_joints"])),
            "  " + ", ".join(j.split("|")[-1] for j in res["target_joints"][:30]),
            lang.Lang(en="Target Meshes ({0}):", ja=u"対象メッシュ ({0} 件):").output().format(mesh_cnt),
            "  " + ", ".join(m.split("|")[-1] for m in res["meshes"]),
        ]
        if res["matched_pairs"]:
            detail_lines.append(
                lang.Lang(en="Matched Opposite Pairs:", ja=u"検出した左右対応ペア:").output()
            )
            for src_j, dst_j in res["matched_pairs"][:30]:
                detail_lines.append("  {0} -> {1}".format(src_j.split("|")[-1], dst_j.split("|")[-1]))
        elif mode == "mirror_opposite" and new_mesh_cnt == 0:
            detail_lines.append(
                lang.Lang(
                    en="Note: No weighted opposite bone found. Added influence with weight 0.0 (existing weights untouched). Try 'Auto-Bind Nearby Vertices' if the bone is not symmetric.",
                    ja=u"補足：対応する反対側ボーン（ウェイトあり）が見つからなかったため、インフルエンス追加（wt=0）のみ行いました。左右非対称ボーンの場合は「近傍の自動バインド」モードをお試しください。",
                ).output()
            )

        self._set_status(short_msg, error=False, detail="\n".join(detail_lines))

        # SIWeightEditor 本体の表示も最新状態へ同期する
        if self.editor is not None and not getattr(self.editor, "closed_flag", False):
            try:
                self.editor.get_set_skin_weight(cycle=True)
                self.editor.set_message(msg="- " + short_msg + " -", error=False)
            except Exception:
                pass

    def _run_mirror_common(self, dry_run=False):
        """高精度スキンウェイト・ミラーの実行または診断プレビューを共通処理する。"""
        direction = self.mirror_dir_combo.currentData() or "auto"
        plane = self.mirror_plane_combo.currentData() or "YZ"
        sample_mode = self.mirror_sample_combo.currentData() or "auto"
        include_children = self.mirror_children_chk.isChecked()
        auto_add = self.mirror_auto_add_chk.isChecked()
        equalize_center = self.mirror_center_eq_chk.isChecked()
        pos_fallback = self.mirror_pos_fallback_chk.isChecked()

        try:
            if dry_run:
                res = weight_mirror_copy_helper.execute_precision_weight_mirror(
                    direction=direction,
                    plane=plane,
                    sample_mode=sample_mode,
                    include_children=include_children,
                    auto_add_opposite=auto_add,
                    equalize_center=equalize_center,
                    use_position_fallback=pos_fallback,
                    dry_run=True,
                )
            else:
                with qt.undo_chunk("SIWE_PrecisionWeightMirror"):
                    res = weight_mirror_copy_helper.execute_precision_weight_mirror(
                        direction=direction,
                        plane=plane,
                        sample_mode=sample_mode,
                        include_children=include_children,
                        auto_add_opposite=auto_add,
                        equalize_center=equalize_center,
                        use_position_fallback=pos_fallback,
                        dry_run=False,
                    )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Weight Mirror error: {0}", ja=u"ウェイトミラーエラー: {0}").output().format(exc),
                error=True,
            )
            return

        mode_labels = {
            "bone_mirror": lang.Lang(en="Bone", ja=u"ボーン指定").output(),
            "single_mesh_mirror": lang.Lang(en="Mesh", ja=u"メッシュ全体").output(),
            "multi_mesh_mirror": lang.Lang(en="Multi-Mesh", ja=u"別メッシュ間").output(),
            "component_mirror": lang.Lang(en="Vertices", ja=u"選択頂点").output(),
        }
        mode_txt = mode_labels.get(res["mode"], res["mode"])
        name_cnt = len(res["name_pairs"])
        pos_cnt = len(res["pos_pairs"])
        added_cnt = len(res["added_influences"])
        unm_cnt = len(res["unmatched_sided"])

        if dry_run:
            short_msg = lang.Lang(
                en="Mirror Check [{0}] | Meshes:{1} NamePairs:{2} PosPairs:{3} AutoAdd:{4} Unmatched:{5}",
                ja=u"ミラー診断 [{0}] ｜ メッシュ:{1} / 名前対:{2} / 位置対:{3} / 自動追加予定:{4} / 未対:{5}",
            ).output().format(mode_txt, len(res["meshes"]), name_cnt, pos_cnt, added_cnt, unm_cnt)
        else:
            short_msg = lang.Lang(
                en="Mirror Done [{0}] | Meshes:{1} MirroredVtx:{2} AddedInf:{3}",
                ja=u"高精度ミラー完了 [{0}] ｜ メッシュ:{1} / 転写頂点:{2} / 追加ボーン:{3}",
            ).output().format(mode_txt, len(res["meshes"]), res["mirrored_vertices"], added_cnt)

        detail_lines = [
            lang.Lang(en="Mode: {0} / Plane: {1}", ja=u"モード: {0} / 対称面: {1}").output().format(mode_txt, plane),
            lang.Lang(en="Meshes ({0}):", ja=u"対象メッシュ ({0} 件):").output().format(len(res["meshes"])),
            "  " + ", ".join(m.split("|")[-1] for m in res["meshes"]),
        ]
        if res.get("source_bones") and res.get("target_bones"):
            detail_lines.append(
                lang.Lang(en="Bone Mirror Direction:", ja=u"ボーン転写方向:").output()
            )
            for sj, tj in zip(res["source_bones"][:20], res["target_bones"][:20]):
                detail_lines.append("  {0} -> {1}".format(sj.split("|")[-1], tj.split("|")[-1]))
        if res["pos_pairs"]:
            detail_lines.append(
                lang.Lang(en="Matched by Position ({0}):", ja=u"3D 座標フォールバック照合 ({0} 組):").output().format(pos_cnt)
            )
            for j1, j2 in res["pos_pairs"][:20]:
                detail_lines.append("  {0} <-> {1}".format(j1.split("|")[-1], j2.split("|")[-1]))
        if res["added_influences"]:
            detail_lines.append(
                lang.Lang(en="Added Opposite Bones ({0}):", ja=u"自動追加ボーン ({0} 本):").output().format(added_cnt)
            )
            detail_lines.append("  " + ", ".join(j.split("|")[-1] for j in res["added_influences"][:30]))
        if res["unmatched_sided"]:
            detail_lines.append(
                lang.Lang(en="Unmatched Sided Bones ({0}):", ja=u"反対側が見つからなかった非中央ボーン ({0} 本):").output().format(unm_cnt)
            )
            detail_lines.append("  " + ", ".join(j.split("|")[-1] for j in res["unmatched_sided"][:30]))

        self._set_status(short_msg, error=False, detail="\n".join(detail_lines))
        if not dry_run and self.editor is not None and not getattr(self.editor, "closed_flag", False):
            try:
                self.editor.get_set_skin_weight(cycle=True)
                self.editor.set_message(msg="- " + short_msg + " -", error=False)
            except Exception:
                pass

    def run_precision_weight_mirror(self):
        """高精度スキンウェイト・ミラーを実行する。"""
        self._run_mirror_common(dry_run=False)

    def run_diagnose_weight_mirror(self):
        """ミラー実行前に対応ボーンペアや自動追加予定ボーンを非破壊で診断する。"""
        self._run_mirror_common(dry_run=True)

    def register_weight_copy_source(self):
        """選択中のスキニング済みメッシュをウェイトコピー元として登録する。"""
        meshes = self._get_selected_polygon_transforms()
        if not meshes:
            self._set_status(
                lang.Lang(
                    en="Select a skinned polygon mesh to register as Copy Source.",
                    ja=u"コピー元にするスキニング済みポリゴンメッシュを 1 つ選択してください。",
                ).output(),
                error=True,
            )
            return

        src_mesh = meshes[0]
        if not _get_skin_cluster(src_mesh):
            self._set_status(
                lang.Lang(
                    en="Selected mesh has no skinCluster: {0}",
                    ja=u"選択メッシュにスキンクラスタがありません: {0}",
                ).output().format(src_mesh.split("|")[-1]),
                error=True,
            )
            return

        self._weight_copy_src_mesh = src_mesh
        short_n = src_mesh.split("|")[-1]
        self.copy_src_label.setText(
            lang.Lang(en="Source Mesh: {0}", ja=u"コピー元: {0}").output().format(short_n)
        )
        self.copy_src_label.setToolTip(src_mesh)
        self._set_status(
            lang.Lang(
                en="Registered weight copy source: {0}",
                ja=u"ウェイトコピー元を登録しました: {0}（コピー先のメッシュまたは頂点を選んで実行してください）",
            ).output().format(short_n),
            error=False,
        )

    def clear_weight_copy_source(self):
        """登録中のウェイトコピー元メッシュをクリアする。"""
        self._weight_copy_src_mesh = None
        self.copy_src_label.setText(
            lang.Lang(
                en="Source Mesh: (Not set - or select Source -> Target meshes directly)",
                ja=u"コピー元: 未登録（または コピー元 → コピー先 の順に 2 メッシュ直接選択でも可）",
            ).output()
        )
        self.copy_src_label.setToolTip("")
        self._set_status(
            lang.Lang(en="Cleared weight copy source.", ja=u"ウェイトコピー元の登録をクリアしました。").output(),
            error=False,
        )

    def run_safe_weight_copy(self):
        """コピー元メッシュから選択メッシュ（または選択頂点群）へ安全かつ高精度にウェイトをコピーする。"""
        sel_meshes = self._get_selected_polygon_transforms()
        comp_vtx_map = weight_mirror_copy_helper._collect_selection_components_by_mesh()

        src_mesh = self._weight_copy_src_mesh
        if src_mesh and not cmds.objExists(src_mesh):
            src_mesh = None
            self.clear_weight_copy_source()

        dst_meshes = []
        dst_vtx_map = None

        if src_mesh:
            if comp_vtx_map:
                dst_vtx_map = comp_vtx_map
            else:
                dst_meshes = [m for m in sel_meshes if m != src_mesh]
        else:
            if len(sel_meshes) >= 2:
                src_mesh = sel_meshes[0]
                dst_meshes = sel_meshes[1:]
            else:
                self._set_status(
                    lang.Lang(
                        en="Register a Source Mesh first, or select Source -> Target meshes (2+) together.",
                        ja=u"先にコピー元を登録するか、「コピー元 → コピー先」の順に 2 つ以上のメッシュを選択してください。",
                    ).output(),
                    error=True,
                )
                return

        if not dst_meshes and not dst_vtx_map:
            self._set_status(
                lang.Lang(
                    en="Select target mesh(es) or target vertices to copy weights to.",
                    ja=u"コピー先のメッシュまたは頂点を選択してください。",
                ).output(),
                error=True,
            )
            return

        copy_mode = self.copy_mode_combo.currentData() or "auto"
        mirror = self.copy_mirror_chk.isChecked()
        plane = self.mirror_plane_combo.currentData() or "YZ"
        auto_bind = self.copy_auto_bind_chk.isChecked()
        pos_fallback = self.mirror_pos_fallback_chk.isChecked()

        with qt.undo_chunk("SIWE_SafeWeightCopy"):
            try:
                res = weight_mirror_copy_helper.execute_safe_weight_copy(
                    src_mesh=src_mesh,
                    dst_meshes=dst_meshes,
                    dst_vtx_map=dst_vtx_map,
                    copy_mode=copy_mode,
                    mirror=mirror,
                    plane=plane,
                    auto_bind=auto_bind,
                    use_position_fallback=pos_fallback,
                )
            except Exception as exc:
                self._set_status(
                    lang.Lang(en="Weight Copy error: {0}", ja=u"ウェイトコピーエラー: {0}").output().format(exc),
                    error=True,
                )
                return

        tag = lang.Lang(en="Mirrored Copy", ja=u"ミラーコピー").output() if mirror else lang.Lang(en="Copy", ja=u"コピー").output()
        short_msg = lang.Lang(
            en="Weight {0} Done | Src:{1} -> Dst:{2} mesh(es) | Verts:{3} | Bound:{4} AddedInf:{5}",
            ja=u"ウェイト{0}完了 ｜ {1} → {2} メッシュ / 転写頂点:{3} / 新規バインド:{4} / 追加ボーン:{5}",
        ).output().format(
            tag,
            src_mesh.split("|")[-1],
            len(res["dst_meshes"]),
            res["copied_vertices"],
            len(res["newly_bound_meshes"]),
            len(res["added_influences"]),
        )
        detail_lines = [
            lang.Lang(en="Source: {0}", ja=u"コピー元: {0}").output().format(src_mesh.split("|")[-1]),
            lang.Lang(en="Targets ({0}):", ja=u"コピー先 ({0} 件):").output().format(len(res["dst_meshes"])),
            "  " + ", ".join(m.split("|")[-1] for m in res["dst_meshes"]),
        ]
        if res["newly_bound_meshes"]:
            detail_lines.append(
                lang.Lang(en="Auto-bound meshes:", ja=u"自動バインドしたメッシュ:").output()
                + " "
                + ", ".join(m.split("|")[-1] for m in res["newly_bound_meshes"])
            )
        if res["added_influences"]:
            detail_lines.append(
                lang.Lang(en="Added influences ({0}):", ja=u"自動追加したボーン ({0} 本):").output().format(len(res["added_influences"]))
            )
            detail_lines.append("  " + ", ".join(j.split("|")[-1] for j in res["added_influences"][:30]))

        self._set_status(short_msg, error=False, detail="\n".join(detail_lines))
        if self.editor is not None and not getattr(self.editor, "closed_flag", False):
            try:
                self.editor.get_set_skin_weight(cycle=True)
                self.editor.set_message(msg="- " + short_msg + " -", error=False)
            except Exception:
                pass

    def _on_clip_detail_toggled(self, checked):
        """ジョイント変換の詳細・手動指定パネルの表示を折り畳み切替する。"""
        if hasattr(self, "clip_detail_panel"):
            self.clip_detail_panel.setVisible(bool(checked))
        if hasattr(self, "clip_detail_toggle_but"):
            if checked:
                self.clip_detail_toggle_but.setText(
                    lang.Lang(
                        en="v Joint Remap Details / Manual Override (Optional)",
                        ja=u"▼ ジョイント変換の確認・手動指定（必要な場合のみ）",
                    ).output()
                )
            else:
                self.clip_detail_toggle_but.setText(
                    lang.Lang(
                        en="> Joint Remap Details / Manual Override (Optional)",
                        ja=u"▶ ジョイント変換の確認・手動指定（必要な場合のみ）",
                    ).output()
                )

    def _collect_scene_joint_choices(self):
        """変換テーブルのコンボボックス候補となるシーン内ジョイント一覧を返す。"""
        joints = cmds.ls(type="joint", long=True) or []
        joints.sort(key=lambda j: j.split("|")[-1].lower())
        return joints

    def _refresh_vertex_clipboard_ui(self, display_map=None):
        """現在の一時保存クリップボード内容をサマリーラベルおよび変換テーブルへ反映する。"""
        if not hasattr(self, "clip_status_label"):
            return
        clip = weight_mirror_copy_helper.get_vertex_weight_clipboard()
        if not clip or not clip.get("active_joints"):
            self.clip_status_label.setText(
                lang.Lang(
                    en="Saved Data: None (Select source vertices and click Save)",
                    ja=u"保存データ: なし（コピー元の頂点を選択して「選択頂点を一時保存」を押してください）",
                ).output()
            )
            self.clip_status_label.setToolTip("")
            if hasattr(self, "clip_map_table"):
                self.clip_map_table.setRowCount(0)
            return

        active_joints = clip["active_joints"]
        joint_meta = clip.get("joint_meta") or {}
        vtx_cnt = len(clip.get("vertex_ids") or [])
        src_short = clip.get("source_short") or ""
        joint_preview = ", ".join(j.split("|")[-1] for j in active_joints[:5])
        if len(active_joints) > 5:
            joint_preview += " ..."
        summary_txt = lang.Lang(
            en="Saved: {0} | {1} verts | {2} bone(s): {3}",
            ja=u"保存済: {0} ｜ {1} 頂点 ｜ ボーン {2} 本 ({3})",
        ).output().format(src_short, vtx_cnt, len(active_joints), joint_preview)
        self.clip_status_label.setText(summary_txt)
        self.clip_status_label.setToolTip(
            "\n".join(
                "{0} (max={1:.3f}, avg={2:.3f})".format(
                    j.split("|")[-1],
                    float((joint_meta.get(j) or {}).get("max_weight", 0.0)),
                    float((joint_meta.get(j) or {}).get("avg_weight", 0.0)),
                )
                for j in active_joints
            )
        )

        if not hasattr(self, "clip_map_table"):
            return
        scene_joints = self._collect_scene_joint_choices()
        target_map = display_map if isinstance(display_map, dict) else self._clip_manual_map
        self.clip_map_table.setRowCount(len(active_joints))
        for row_idx, sj in enumerate(active_joints):
            src_sn = sj.split("|")[-1]
            src_item = QTableWidgetItem(src_sn)
            src_item.setFlags(src_item.flags() & ~Qt.ItemIsEditable)
            src_item.setData(Qt.UserRole, sj)
            src_item.setToolTip(sj)
            self.clip_map_table.setItem(row_idx, 0, src_item)

            max_w = float((joint_meta.get(sj) or {}).get("max_weight", 0.0))
            w_item = QTableWidgetItem("{0:.3f}".format(max_w))
            w_item.setFlags(w_item.flags() & ~Qt.ItemIsEditable)
            w_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.clip_map_table.setItem(row_idx, 1, w_item)

            combo = QComboBox(self.clip_map_table)
            combo.setEditable(True)
            chosen_dj = target_map.get(sj, sj)
            seen_j = set()
            for j in scene_joints:
                combo.addItem(j.split("|")[-1], j)
                seen_j.add(j)
            if chosen_dj and chosen_dj not in seen_j:
                combo.insertItem(0, chosen_dj.split("|")[-1], chosen_dj)

            # 現在の対応先を選択状態にする
            sel_idx = combo.findData(chosen_dj)
            if sel_idx < 0 and chosen_dj:
                sel_idx = combo.findText(chosen_dj.split("|")[-1])
            if sel_idx >= 0:
                combo.setCurrentIndex(sel_idx)
            elif chosen_dj:
                combo.setEditText(chosen_dj.split("|")[-1])
            self.clip_map_table.setCellWidget(row_idx, 2, combo)

    def _read_manual_map_from_table(self):
        """変換テーブルの現在値から {コピー元ボーンフルパス: 貼り付け先ボーン} 辞書を構築する。"""
        out = {}
        if not hasattr(self, "clip_map_table"):
            return out
        for row_idx in range(self.clip_map_table.rowCount()):
            src_item = self.clip_map_table.item(row_idx, 0)
            if src_item is None:
                continue
            sj = src_item.data(Qt.UserRole)
            combo = self.clip_map_table.cellWidget(row_idx, 2)
            if combo is None:
                continue
            cur_text = (combo.currentText() or "").strip()
            cur_idx = combo.currentIndex()
            dj = None
            if cur_idx >= 0 and combo.itemText(cur_idx) == cur_text:
                dj = combo.itemData(cur_idx)
            if not dj and cur_text:
                if cmds.objExists(cur_text):
                    dj = (cmds.ls(cur_text, long=True) or [cur_text])[0]
                else:
                    dj = cur_text
            if sj and dj:
                out[sj] = dj
        self._clip_manual_map = dict(out)
        return out

    def run_save_vertex_weight_clipboard(self):
        """現在選択中の頂点群（複数ジョイント対応）のウェイトとジョイント名を一時保存する。"""
        try:
            payload = weight_mirror_copy_helper.capture_selected_vertex_weights_clipboard()
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Save Vertex Weights error: {0}", ja=u"頂点ウェイト一時保存エラー: {0}").output().format(exc),
                error=True,
            )
            return

        self._clip_manual_map = {j: j for j in payload["active_joints"]}
        self._refresh_vertex_clipboard_ui(display_map=self._clip_manual_map)

        short_msg = lang.Lang(
            en="Saved {0} vert(s) from {1} ({2} bone(s)). Select target verts and click Paste.",
            ja=u"一時保存完了 ｜ {1}（{0} 頂点 / 使用ボーン {2} 本）→ 貼り付け先頂点を選んで「貼り付け実行」を押してください",
        ).output().format(
            len(payload["vertex_ids"]),
            payload["source_short"],
            len(payload["active_joints"]),
        )
        detail_lines = [
            lang.Lang(en="Source Mesh: {0}", ja=u"コピー元メッシュ: {0}").output().format(payload["source_short"]),
            lang.Lang(en="Saved Vertices: {0}", ja=u"保存頂点数: {0}").output().format(len(payload["vertex_ids"])),
            lang.Lang(en="Active Joints ({0}):", ja=u"使用ボーン ({0} 本):").output().format(len(payload["active_joints"])),
        ]
        meta = payload.get("joint_meta") or {}
        for j in payload["active_joints"]:
            jm = meta.get(j) or {}
            detail_lines.append(
                "  {0}  (max={1:.3f}, avg={2:.3f})".format(
                    j.split("|")[-1],
                    float(jm.get("max_weight", 0.0)),
                    float(jm.get("avg_weight", 0.0)),
                )
            )
        self._set_status(short_msg, error=False, detail="\n".join(detail_lines))

    def clear_vertex_weight_clipboard_ui(self):
        """一時保存データをクリアして UI 表示を初期状態へ戻す。"""
        weight_mirror_copy_helper.clear_vertex_weight_clipboard()
        self._clip_manual_map = {}
        self._refresh_vertex_clipboard_ui()
        self._set_status(
            lang.Lang(en="Cleared saved vertex weight clipboard.", ja=u"頂点ウェイトの一時保存データをクリアしました。").output(),
            error=False,
        )

    def preview_clipboard_auto_remap(self):
        """現在選択している貼り付け先頂点に対して自動判定されるボーン対応をテーブルへ反映する。"""
        clip = weight_mirror_copy_helper.get_vertex_weight_clipboard()
        if not clip or not clip.get("active_joints"):
            self._set_status(
                lang.Lang(en="Save source vertices first.", ja=u"先にコピー元の頂点を一時保存してください。").output(),
                error=True,
            )
            return

        dst_map = weight_mirror_copy_helper._collect_ordered_selected_vertices()
        if not dst_map:
            self._set_status(
                lang.Lang(en="Select target vertices to preview auto joint mapping.", ja=u"自動推定を確認する貼り付け先頂点を選択してください。").output(),
                error=True,
            )
            return

        dst_mesh = next(iter(dst_map.keys()))
        dst_vids = dst_map[dst_mesh]
        shape_dag = rig_cleanup_helper._get_visible_mesh_shape_dag_for_bind(dst_mesh)
        if shape_dag is None:
            return
        pts = om2.MFnMesh(shape_dag).getPoints(om2.MSpace.kWorld)
        dst_pts = [(float(pts[v].x), float(pts[v].y), float(pts[v].z)) for v in dst_vids if 0 <= v < len(pts)]
        resolved, _ = weight_mirror_copy_helper.auto_resolve_clipboard_joint_map(
            clipboard=clip,
            dst_mesh=dst_mesh,
            dst_vtx_positions=dst_pts,
            remap_mode="auto",
            plane=self.mirror_plane_combo.currentData() or "YZ",
        )
        self._clip_manual_map = dict(resolved)
        self._refresh_vertex_clipboard_ui(display_map=self._clip_manual_map)
        lines = ["  {0} -> {1}".format(s.split("|")[-1], d.split("|")[-1]) for s, d in resolved.items()]
        self._set_status(
            lang.Lang(
                en="Previewed auto joint remap ({0} bone(s)).",
                ja=u"貼り付け先頂点からボーン変換を自動推定しました（{0} 本）。",
            ).output().format(len(resolved)),
            error=False,
            detail="\n".join(lines),
        )

    def infer_clipboard_remap_from_selected_bone(self):
        """ビューポートで選択した 1 本の貼り付け先ボーンを基準に、保存ボーン群すべてを連鎖設定する。"""
        clip = weight_mirror_copy_helper.get_vertex_weight_clipboard()
        if not clip or not clip.get("active_joints"):
            self._set_status(
                lang.Lang(en="Save source vertices first.", ja=u"先にコピー元の頂点を一時保存してください。").output(),
                error=True,
            )
            return
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(en="Select a target bone in the viewport first.", ja=u"基準にする貼り付け先ボーンをビューポートで 1 本選択してください。").output(),
                error=True,
            )
            return

        anchor_dst = sel_joints[0]
        active_joints = clip["active_joints"]
        # テーブルで選択中の行があればその行の元ボーンを基準に、未選択時は主要チェーンの先頭ボーンを基準にする
        cur_row = self.clip_map_table.currentRow() if hasattr(self, "clip_map_table") else -1
        if 0 <= cur_row < len(active_joints):
            anchor_src = active_joints[cur_row]
        else:
            chains = clip.get("chains") or []
            anchor_src = chains[0][0] if (chains and chains[0]) else active_joints[0]

        full_skel = weight_mirror_copy_helper._collect_full_skeleton_joints_from_seeds([anchor_dst])
        inferred = weight_mirror_copy_helper.infer_joint_remap_from_anchor(
            src_joints=active_joints,
            anchor_src=anchor_src,
            anchor_dst=anchor_dst,
            dst_skeleton_joints=full_skel or (cmds.ls(type="joint", long=True) or []),
            src_joint_meta=clip.get("joint_meta"),
        )
        self._clip_manual_map = dict(inferred)
        self._refresh_vertex_clipboard_ui(display_map=self._clip_manual_map)
        # 手動指定モードへ自動で切り替えてそのまま貼り付けできるようにする
        manual_idx = self.clip_remap_combo.findData("manual")
        if manual_idx >= 0:
            self.clip_remap_combo.setCurrentIndex(manual_idx)

        lines = ["  {0} -> {1}".format(s.split("|")[-1], d.split("|")[-1]) for s, d in inferred.items()]
        self._set_status(
            lang.Lang(
                en="Inferred remap from {0} -> {1} ({2} bone(s), switched to Manual).",
                ja=u"{0} → {1} 基準で {2} 本のボーン変換を連鎖設定しました（手動指定へ切替済）。",
            ).output().format(anchor_src.split("|")[-1], anchor_dst.split("|")[-1], len(inferred)),
            error=False,
            detail="\n".join(lines),
        )

    def assign_selected_bone_to_clip_row(self):
        """現在ビューポートで選択中のジョイントを変換テーブルの選択行へ割り当てる。"""
        if not hasattr(self, "clip_map_table") or self.clip_map_table.rowCount() == 0:
            return
        row = self.clip_map_table.currentRow()
        if row < 0:
            row = 0
        sel_joints = cmds.ls(sl=True, type="joint", long=True) or []
        if not sel_joints:
            self._set_status(
                lang.Lang(en="Select a joint in the viewport first.", ja=u"割り当てるジョイントをビューポートで選択してください。").output(),
                error=True,
            )
            return
        dj = sel_joints[0]
        combo = self.clip_map_table.cellWidget(row, 2)
        if combo is not None:
            idx = combo.findData(dj)
            if idx < 0:
                combo.insertItem(0, dj.split("|")[-1], dj)
                idx = 0
            combo.setCurrentIndex(idx)
        self._read_manual_map_from_table()
        manual_idx = self.clip_remap_combo.findData("manual")
        if manual_idx >= 0:
            self.clip_remap_combo.setCurrentIndex(manual_idx)
        self._set_status(
            lang.Lang(
                en="Assigned {0} to row {1} (switched to Manual).",
                ja=u"{1} 行目の貼り付け先を {0} に設定しました（手動指定へ切替済）。",
            ).output().format(dj.split("|")[-1], row + 1),
            error=False,
        )

    def run_paste_vertex_weight_clipboard(self):
        """一時保存した頂点ウェイトを、ジョイント自動変換＆位置合わせを行って選択頂点へ貼り付ける。"""
        remap_mode = self.clip_remap_combo.currentData() or "auto"
        paste_mode = self.clip_paste_mode_combo.currentData() or "auto"
        auto_add = self.clip_auto_add_chk.isChecked()
        plane = self.mirror_plane_combo.currentData() or "YZ"
        manual_map = self._read_manual_map_from_table() if remap_mode == "manual" else None

        with qt.undo_chunk("SIWE_PasteVertexWeightClipboard"):
            try:
                res = weight_mirror_copy_helper.paste_vertex_weights_clipboard(
                    remap_mode=remap_mode,
                    paste_mode=paste_mode,
                    manual_map=manual_map,
                    auto_add_influences=auto_add,
                    plane=plane,
                )
            except Exception as exc:
                self._set_status(
                    lang.Lang(en="Paste Vertex Weights error: {0}", ja=u"頂点ウェイト貼り付けエラー: {0}").output().format(exc),
                    error=True,
                )
                return

        # 実際に適用された変換結果をテーブルにも同期して確認しやすくする
        if res.get("joint_map"):
            self._clip_manual_map = dict(res["joint_map"])
            self._refresh_vertex_clipboard_ui(display_map=self._clip_manual_map)

        jmap = res.get("joint_map") or {}
        pair_preview = ", ".join(
            "{0}->{1}".format(s.split("|")[-1], d.split("|")[-1])
            for s, d in list(jmap.items())[:3]
        )
        if len(jmap) > 3:
            pair_preview += " ..."
        short_msg = lang.Lang(
            en="Pasted {0} vert(s) | AddedInf:{1} | {2}",
            ja=u"頂点ウェイト貼り付け完了 ｜ 適用頂点:{0} / 追加ボーン:{1} ｜ {2}",
        ).output().format(
            res["pasted_vertices"],
            len(res["added_influences"]),
            pair_preview,
        )
        detail_lines = [
            lang.Lang(en="Target Meshes ({0}):", ja=u"貼り付け先メッシュ ({0} 件):").output().format(len(res["meshes"])),
            "  " + ", ".join(m.split("|")[-1] for m in res["meshes"]),
            lang.Lang(en="Pasted Vertices: {0}", ja=u"適用頂点数: {0}").output().format(res["pasted_vertices"]),
            lang.Lang(en="Joint Mapping ({0}):", ja=u"適用したジョイント変換 ({0} 本):").output().format(len(jmap)),
        ]
        for sj, dj in jmap.items():
            detail_lines.append("  {0} -> {1}".format(sj.split("|")[-1], dj.split("|")[-1]))
        if res["added_influences"]:
            detail_lines.append(
                lang.Lang(en="Auto-added bones ({0}):", ja=u"自動追加したボーン ({0} 本):").output().format(len(res["added_influences"]))
            )
            detail_lines.append("  " + ", ".join(j.split("|")[-1] for j in res["added_influences"]))

        self._set_status(short_msg, error=False, detail="\n".join(detail_lines))
        if self.editor is not None and not getattr(self.editor, "closed_flag", False):
            try:
                self.editor.get_set_skin_weight(cycle=True)
                self.editor.set_message(msg="- " + short_msg + " -", error=False)
            except Exception:
                pass

# -*- coding: utf-8 -*-
"""バインド / ミラー＆コピー タブの UI とハンドラ。"""

from maya import cmds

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

    def _build_bind_mirror_tab(self):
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

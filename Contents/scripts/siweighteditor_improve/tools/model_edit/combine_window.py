# -*- coding: utf-8 -*-
"""修正中メッシュを結合し、結合後オブジェクト名・JSON 名を事前確認して統合 JSON を作成する専用ウィンドウ。"""

import os

from maya import cmds

from ... import lang
from ... import qt
from ...qt import *
from . import core


class CombineModelEditWindow(qt.SubWindow):
    """修正中（ステップ 1 済み）の複数メッシュを一覧・ビューポート選択から結合し統合 JSON を作成するウィンドウ。"""

    WINDOW_TITLE = "Combine Editing Meshes & Create JSON - SIWeightEditor Improve"
    WINDOW_OBJECT_NAME = "SIWeightEditorImproveCombineModelEditWindow"

    def __init__(self, owner_window):
        super(CombineModelEditWindow, self).__init__(parent=qt.get_maya_window())
        self.owner = owner_window
        self.setWindowTitle(
            lang.Lang(
                en="Combine Editing Meshes & Create JSON - SIWeightEditor Improve",
                ja=u"メッシュ結合＋JSON作成 (Combine) - SIWeightEditor Improve",
            ).output()
        )
        self.setObjectName(self.WINDOW_OBJECT_NAME)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(680, 560)

        self._entries = []
        self._checked_paths = []
        self._preferred_base_path = None
        self._updating_ui = False

        self._init_ui()
        self.refresh_entries(sync_initial_selection=True)

    def _init_ui(self):
        central = QWidget(self)
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(6)

        # 上部ガイド説明
        guide = QLabel(
            lang.Lang(
                en=(
                    "Combines 2 or more meshes currently in 'Editing' state (after Step 1) and creates a merged weight JSON.\n"
                    "Automatically merges overlapping vertices, resets transforms (T=0, R=0, S=1), moves pivot to (0, 0, 0), and archives old JSONs into '_old'.\n"
                    "After combining, click 'Finish & Restore' in the main window to rebind and restore weights."
                ),
                ja=(
                    u"ステップ 1（修正開始）を実行済みの「修正中」メッシュを 2 個以上結合し、統合ウェイト JSON を作成します。\n"
                    u"結合時に頂点マージ・トランスフォームリセット・ピボット原点 (0, 0, 0) 移動を行い、不要になった元 JSON は _old フォルダへ退避します。\n"
                    u"結合完了後はメイン画面の「修正完了」ボタンで再バインド＆ウェイト復元を実行してください。"
                ),
            ).output()
        )
        guide.setWordWrap(True)
        qt.change_button_color(guide, textColor=[218, 224, 232], bgColor=[46, 50, 58])
        guide.setMargin(6)
        main_layout.addWidget(guide)

        # 上部操作バー
        top_row = QHBoxLayout()
        top_row.setSpacing(6)

        self.refresh_but = QPushButton(lang.Lang(en="Refresh List", ja=u"一覧更新").output())
        self.refresh_but.clicked.connect(lambda: self.refresh_entries(sync_initial_selection=False))
        top_row.addWidget(self.refresh_but)

        self.sync_vp_but = QPushButton(
            lang.Lang(en="Sync from Viewport Selection", ja=u"ビューポート選択を反映").output()
        )
        self.sync_vp_but.clicked.connect(self.sync_from_viewport_selection)
        top_row.addWidget(self.sync_vp_but)

        self.check_all_but = QPushButton(lang.Lang(en="Check All", ja=u"全選択").output())
        self.check_all_but.clicked.connect(lambda: self._set_all_checked(True))
        top_row.addWidget(self.check_all_but)

        self.uncheck_all_but = QPushButton(lang.Lang(en="Uncheck All", ja=u"全解除").output())
        self.uncheck_all_but.clicked.connect(lambda: self._set_all_checked(False))
        top_row.addWidget(self.uncheck_all_but)

        top_row.addStretch(1)

        self.count_label = QLabel("")
        top_row.addWidget(self.count_label)
        main_layout.addLayout(top_row)

        # 修正中メッシュ一覧テーブル
        self.mesh_table = QTableWidget(0, 5, self)
        self.mesh_table.setHorizontalHeaderLabels([
            lang.Lang(en="Target Mesh (Editing JSON)", ja=u"対象メッシュ（修正中 JSON）").output(),
            lang.Lang(en="Scene Status", ja=u"シーン状態").output(),
            lang.Lang(en="Viewport", ja=u"ビューポート").output(),
            lang.Lang(en="Verts", ja=u"元頂点数").output(),
            lang.Lang(en="Bones", ja=u"ボーン数").output(),
        ])
        self.mesh_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.mesh_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.mesh_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.mesh_table.setAlternatingRowColors(True)
        self.mesh_table.verticalHeader().setVisible(False)
        self.mesh_table.verticalHeader().setDefaultSectionSize(23)

        header = self.mesh_table.horizontalHeader()
        resize_fn = getattr(header, "setSectionResizeMode", None) or getattr(header, "setResizeMode")
        resize_fn(0, QHeaderView.Stretch)
        resize_fn(1, QHeaderView.ResizeToContents)
        resize_fn(2, QHeaderView.ResizeToContents)
        resize_fn(3, QHeaderView.ResizeToContents)
        resize_fn(4, QHeaderView.ResizeToContents)

        self.mesh_table.itemChanged.connect(self._on_table_item_changed)
        self.mesh_table.itemDoubleClicked.connect(self._on_table_double_clicked)
        main_layout.addWidget(self.mesh_table, 1)

        hint_label = QLabel(
            lang.Lang(
                en="Tip: Check 2 or more meshes to combine. Double-click a row to select the mesh in the viewport.",
                ja=u"ヒント: 結合したいメッシュを 2 個以上チェックしてください。行をダブルクリックするとビューポートで選択確認できます。",
            ).output()
        )
        hint_label.setStyleSheet("color: #aeb6c4; font-size: 11px;")
        main_layout.addWidget(hint_label)

        # 結合結果の事前プレビュー＆設定エリア
        preview_box = QGroupBox(
            lang.Lang(
                en="Combine Preview & Options (Confirm before executing)",
                ja=u"結合結果の事前確認 ＆ 仕上げ設定",
            ).output()
        )
        preview_layout = QGridLayout(preview_box)
        preview_layout.setContentsMargins(8, 8, 8, 8)
        preview_layout.setHorizontalSpacing(8)
        preview_layout.setVerticalSpacing(5)

        preview_layout.addWidget(
            QLabel(lang.Lang(en="Base Object:", ja=u"基準オブジェクト:").output()),
            0,
            0,
        )
        self.base_combo = QComboBox(self)
        self.base_combo.setToolTip(
            lang.Lang(
                en="Parent group, Outliner order, objectSets, and the '_Combine' name are derived from this object.",
                ja=u"親グループ・アウトライナー順・所属セット・結合後のオブジェクト名の基準になるメッシュです。",
            ).output()
        )
        self.base_combo.currentIndexChanged.connect(self._on_base_combo_changed)
        preview_layout.addWidget(self.base_combo, 0, 1, 1, 3)

        preview_layout.addWidget(
            QLabel(lang.Lang(en="Combined Object Name:", ja=u"結合後のオブジェクト名:").output()),
            1,
            0,
        )
        self.preview_obj_label = QLabel("-")
        self.preview_obj_label.setMargin(4)
        qt.change_button_color(self.preview_obj_label, textColor=[165, 235, 255], bgColor=[36, 46, 56])
        preview_layout.addWidget(self.preview_obj_label, 1, 1, 1, 3)

        preview_layout.addWidget(
            QLabel(lang.Lang(en="Output JSON File:", ja=u"作成される JSON 名:").output()),
            2,
            0,
        )
        self.preview_json_label = QLabel("-")
        self.preview_json_label.setMargin(4)
        qt.change_button_color(self.preview_json_label, textColor=[175, 235, 175], bgColor=[38, 48, 42])
        preview_layout.addWidget(self.preview_json_label, 2, 1, 1, 3)

        preview_layout.addWidget(
            QLabel(lang.Lang(en="Archive Source JSON:", ja=u"元 JSON の退避先:").output()),
            3,
            0,
        )
        self.preview_archive_label = QLabel("-")
        self.preview_archive_label.setStyleSheet("color: #cfd6e0;")
        preview_layout.addWidget(self.preview_archive_label, 3, 1, 1, 3)

        preview_layout.addWidget(
            QLabel(lang.Lang(en="Vertex Merge Threshold:", ja=u"頂点マージ距離しきい値:").output()),
            4,
            0,
        )
        self.merge_threshold_spin = QDoubleSpinBox(self)
        self.merge_threshold_spin.setRange(0.0, 10.0)
        self.merge_threshold_spin.setDecimals(4)
        self.merge_threshold_spin.setSingleStep(0.001)
        self.merge_threshold_spin.setValue(0.001)
        self.merge_threshold_spin.setMaximumWidth(110)
        preview_layout.addWidget(self.merge_threshold_spin, 4, 1)

        finish_info = QLabel(
            lang.Lang(
                en="Auto-applied: Merge Vertices + Reset Transform (T=0, R=0, S=1) + Pivot to (0, 0, 0)",
                ja=u"自動実行：頂点マージ ＋ トランスフォームリセット ＋ ピボット原点 (0, 0, 0) 移動",
            ).output()
        )
        finish_info.setStyleSheet("color: #c8d2e0; font-size: 11px;")
        preview_layout.addWidget(finish_info, 4, 2, 1, 2)

        preview_layout.setColumnStretch(1, 0)
        preview_layout.setColumnStretch(2, 1)
        preview_layout.setColumnStretch(3, 1)
        main_layout.addWidget(preview_box)

        # 実行・閉じるボタン行
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self.exec_but = QPushButton(
            lang.Lang(
                en="Combine Meshes & Create JSON",
                ja=u"メッシュ結合＋JSON作成を実行",
            ).output()
        )
        self.exec_but.setMinimumHeight(32)
        self.exec_but.clicked.connect(self.execute_combine)
        btn_row.addWidget(self.exec_but, 2)

        self.close_but = QPushButton(lang.Lang(en="Close", ja=u"閉じる").output())
        self.close_but.setMinimumHeight(32)
        self.close_but.clicked.connect(self.close)
        btn_row.addWidget(self.close_but, 1)
        main_layout.addLayout(btn_row)

        # 下部 1 行ステータス表示
        self.status_label = QLabel("")
        self.status_label.setWordWrap(False)
        self.status_label.setFixedHeight(24)
        self.status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.status_label.setMargin(4)
        qt.change_button_color(self.status_label, textColor=[155, 235, 165], bgColor=[40, 48, 42])
        main_layout.addWidget(self.status_label)

    def closeEvent(self, event):
        if self.owner is not None and getattr(self.owner, "combine_window", None) is self:
            self.owner.combine_window = None
        super(CombineModelEditWindow, self).closeEvent(event)

    def _set_local_status(self, message, error=False):
        single = str(message or "").replace("\r", " ").replace("\n", " ")
        self.status_label.setText(single)
        self.status_label.setToolTip(str(message or ""))
        if error:
            qt.change_button_color(self.status_label, textColor=[255, 145, 95], bgColor=[54, 40, 38])
        else:
            qt.change_button_color(self.status_label, textColor=[155, 235, 165], bgColor=[40, 48, 42])

    def _get_viewport_selected_meshes(self):
        if self.owner is not None and hasattr(self.owner, "_get_selected_polygon_transforms"):
            return self.owner._get_selected_polygon_transforms()
        selection = cmds.ls(sl=True, long=True) or []
        meshes = []
        for item in selection:
            node = item.split(".")[0]
            if not cmds.objExists(node):
                continue
            node_type = cmds.nodeType(node)
            if node_type == "mesh":
                parents = cmds.listRelatives(node, parent=True, fullPath=True) or []
                if parents and parents[0] not in meshes:
                    meshes.append(parents[0])
            elif node_type == "transform":
                shapes = cmds.listRelatives(node, shapes=True, noIntermediate=True, type="mesh", fullPath=True) or []
                if shapes and node not in meshes:
                    meshes.append(node)
        return meshes

    def _entry_by_path(self, path):
        norm = core.normalize_record_key(path) if path else ""
        for ent in self._entries:
            if ent["norm_path"] == norm:
                return ent
        return None

    def refresh_entries(self, sync_initial_selection=False):
        """メインウィンドウの修正中レコードとシーン状態を読み直して一覧を更新する。"""
        if self.owner is not None and hasattr(self.owner, "reload_record_list"):
            self.owner.reload_record_list()

        records = list(getattr(self.owner, "_records", []) or []) if self.owner is not None else []
        editing_records = [r for r in records if r.get("status") == "editing"]
        vp_meshes = self._get_viewport_selected_meshes()
        vp_set = set(vp_meshes)

        entries = []
        for rec in editing_records:
            resolved = core._resolve_target_mesh_for_record(rec)
            exists = bool(resolved and cmds.objExists(resolved))
            has_skin = bool(exists and core._get_skin_cluster(resolved))
            can_combine = bool(exists and (not has_skin))
            in_vp = bool(exists and resolved in vp_set)
            entries.append({
                "record": rec,
                "path": rec["path"],
                "norm_path": core.normalize_record_key(rec["path"]),
                "is_memory": core.is_memory_record_path(rec["path"]),
                "mesh_short": rec.get("mesh_short") or os.path.basename(rec["path"]),
                "mesh_long": resolved or rec.get("mesh_long") or "",
                "vertex_count": int(rec.get("vertex_count", 0)),
                "bone_count": int(rec.get("bone_count", 0)),
                "exists": exists,
                "has_skin": has_skin,
                "can_combine": can_combine,
                "in_viewport": in_vp,
            })

        self._entries = entries
        valid_norm_set = {e["norm_path"] for e in entries if e["can_combine"]}

        if sync_initial_selection:
            self._checked_paths = []
            self._preferred_base_path = None
            # ビューポートで選択中の修正中メッシュがあれば優先してチェック（選択順を保持）
            mesh_to_entry = {e["mesh_long"]: e for e in entries if e["can_combine"]}
            matched_vp = []
            for vp_m in vp_meshes:
                ent = mesh_to_entry.get(vp_m)
                if ent and ent["path"] not in matched_vp:
                    matched_vp.append(ent["path"])
            if matched_vp:
                self._checked_paths = matched_vp
                self._preferred_base_path = matched_vp[-1]
            elif self.owner is not None and hasattr(self.owner, "_get_selected_records"):
                # ビューポート未一致時はメインテーブル選択中の修正中レコードを引き継ぐ
                for rec in self.owner._get_selected_records():
                    norm_p = core.normalize_record_key(rec["path"])
                    if norm_p in valid_norm_set and rec["path"] not in self._checked_paths:
                        self._checked_paths.append(rec["path"])
                if self._checked_paths:
                    self._preferred_base_path = self._checked_paths[-1]
        else:
            # 既存のチェック状態を可能な範囲で維持する
            kept = []
            for p in self._checked_paths:
                norm_p = core.normalize_record_key(p)
                if norm_p in valid_norm_set:
                    kept.append(p)
            self._checked_paths = kept
            if self._preferred_base_path:
                if core.normalize_record_key(self._preferred_base_path) not in valid_norm_set:
                    self._preferred_base_path = kept[-1] if kept else None

        self._populate_table()
        self._update_preview_ui()

        if not entries:
            self._set_local_status(
                lang.Lang(
                    en="No 'Editing' records found. Run Step 1 (Start Editing) first.",
                    ja=u"修正中（ステップ 1 済み）のレコードがありません。先にステップ 1 で修正開始してください。",
                ).output(),
                error=True,
            )
        elif len([e for e in entries if e["can_combine"]]) < 2:
            self._set_local_status(
                lang.Lang(
                    en="At least 2 combinable 'Editing' meshes are required.",
                    ja=u"結合可能な修正中メッシュが 2 件以上必要です。",
                ).output(),
                error=True,
            )
        else:
            self._set_local_status(
                lang.Lang(
                    en="Loaded {0} editing mesh(es). Select 2 or more to preview & combine.",
                    ja=u"修正中メッシュ {0} 件を読み込みました。2 個以上チェックして結合名を確認してください。",
                ).output().format(len(entries)),
                error=False,
            )

    def sync_from_viewport_selection(self):
        """ビューポートで現在選択中のメッシュをリストのチェック状態と基準オブジェクトへ反映する。"""
        self.refresh_entries(sync_initial_selection=False)
        vp_meshes = self._get_viewport_selected_meshes()
        if not vp_meshes:
            self._set_local_status(
                lang.Lang(
                    en="Select 2 or more polygon meshes in the viewport.",
                    ja=u"ビューポートで結合したいポリゴンメッシュを選択してください。",
                ).output(),
                error=True,
            )
            return

        mesh_to_entry = {e["mesh_long"]: e for e in self._entries if e["can_combine"]}
        matched_paths = []
        unmatched_names = []
        for vp_m in vp_meshes:
            ent = mesh_to_entry.get(vp_m)
            if ent:
                if ent["path"] not in matched_paths:
                    matched_paths.append(ent["path"])
            else:
                unmatched_names.append(vp_m.split("|")[-1])

        self._checked_paths = matched_paths
        self._preferred_base_path = matched_paths[-1] if matched_paths else None
        self._populate_table()
        self._update_preview_ui()

        if matched_paths and not unmatched_names:
            self._set_local_status(
                lang.Lang(
                    en="Synced {0} mesh(es) from viewport selection.",
                    ja=u"ビューポート選択から {0} 件のメッシュを反映しました。",
                ).output().format(len(matched_paths)),
                error=(len(matched_paths) < 2),
            )
        elif matched_paths and unmatched_names:
            self._set_local_status(
                lang.Lang(
                    en="Synced {0} editing mesh(es). Skipped {1} non-editing/skinned mesh(es): {2}",
                    ja=u"{0} 件反映しました（修正中以外の {1} 件は除外: {2}）。",
                ).output().format(len(matched_paths), len(unmatched_names), ", ".join(unmatched_names[:4])),
                error=True,
            )
        else:
            self._set_local_status(
                lang.Lang(
                    en="Selected viewport meshes are not in 'Editing' state (run Step 1 first).",
                    ja=u"ビューポート選択中のメッシュは「修正中」状態ではありません（先にステップ 1 を実行してください）。",
                ).output(),
                error=True,
            )

    def _populate_table(self):
        self._updating_ui = True
        try:
            checked_norms = {core.normalize_record_key(p) for p in self._checked_paths}
            self.mesh_table.setRowCount(len(self._entries))
            for row, ent in enumerate(self._entries):
                name_item = QTableWidgetItem(ent["mesh_short"])
                name_item.setToolTip(ent["mesh_long"])
                name_item.setData(Qt.UserRole, ent["path"])
                if ent["can_combine"]:
                    name_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                    name_item.setCheckState(Qt.Checked if ent["norm_path"] in checked_norms else Qt.Unchecked)
                else:
                    name_item.setFlags(Qt.ItemIsSelectable)
                    name_item.setCheckState(Qt.Unchecked)

                if ent["can_combine"]:
                    st_text = lang.Lang(en="Ready", ja=u"結合可").output()
                    st_color = QColor(150, 225, 160)
                elif ent["has_skin"]:
                    st_text = lang.Lang(en="Skinned (Skip)", ja=u"バインド中（対象外）").output()
                    st_color = QColor(255, 190, 95)
                else:
                    st_text = lang.Lang(en="Missing in Scene", ja=u"シーン未検出").output()
                    st_color = QColor(255, 130, 110)
                st_item = QTableWidgetItem(st_text)
                st_item.setForeground(st_color)

                vp_text = (
                    lang.Lang(en="Selected", ja=u"選択中").output()
                    if ent["in_viewport"]
                    else "-"
                )
                vp_item = QTableWidgetItem(vp_text)
                vp_item.setTextAlignment(Qt.AlignCenter)
                if ent["in_viewport"]:
                    vp_item.setForeground(QColor(150, 210, 255))

                vtx_item = QTableWidgetItem(str(ent["vertex_count"]))
                vtx_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                bone_item = QTableWidgetItem(str(ent["bone_count"]))
                bone_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

                self.mesh_table.setItem(row, 0, name_item)
                self.mesh_table.setItem(row, 1, st_item)
                self.mesh_table.setItem(row, 2, vp_item)
                self.mesh_table.setItem(row, 3, vtx_item)
                self.mesh_table.setItem(row, 4, bone_item)
        finally:
            self._updating_ui = False

    def _set_all_checked(self, checked):
        if checked:
            self._checked_paths = [e["path"] for e in self._entries if e["can_combine"]]
            self._preferred_base_path = self._checked_paths[-1] if self._checked_paths else None
        else:
            self._checked_paths = []
            self._preferred_base_path = None
        self._populate_table()
        self._update_preview_ui()

    def _on_table_item_changed(self, item):
        if self._updating_ui or item is None or item.column() != 0:
            return
        path = item.data(Qt.UserRole)
        if not path:
            return
        norm_p = core.normalize_record_key(path)
        if item.checkState() == Qt.Checked:
            if all(core.normalize_record_key(p) != norm_p for p in self._checked_paths):
                self._checked_paths.append(path)
            if not self._preferred_base_path:
                self._preferred_base_path = path
        else:
            self._checked_paths = [
                p for p in self._checked_paths
                if core.normalize_record_key(p) != norm_p
            ]
            if self._preferred_base_path and core.normalize_record_key(self._preferred_base_path) == norm_p:
                self._preferred_base_path = self._checked_paths[-1] if self._checked_paths else None
        self._update_preview_ui()

    def _on_table_double_clicked(self, item):
        if item is None:
            return
        row = item.row()
        if 0 <= row < len(self._entries):
            ent = self._entries[row]
            if ent["exists"] and cmds.objExists(ent["mesh_long"]):
                cmds.select(ent["mesh_long"], replace=True)
                self._set_local_status(
                    lang.Lang(en="Selected in viewport: {0}", ja=u"ビューポートで選択: {0}").output().format(
                        ent["mesh_short"]
                    ),
                    error=False,
                )

    def _get_checked_entries(self):
        result = []
        seen = set()
        for p in self._checked_paths:
            ent = self._entry_by_path(p)
            if ent and ent["can_combine"] and ent["norm_path"] not in seen:
                seen.add(ent["norm_path"])
                result.append(ent)
        return result

    def _on_base_combo_changed(self, idx):
        if self._updating_ui or idx < 0:
            return
        self._preferred_base_path = self.base_combo.itemData(idx)
        self._update_preview_labels()

    def _update_preview_ui(self):
        checked_entries = self._get_checked_entries()
        combinable_total = len([e for e in self._entries if e["can_combine"]])
        self.count_label.setText(
            lang.Lang(
                en="Checked: {0} / {1} (need 2+)",
                ja=u"結合対象: {0} / {1} 件（2 件以上必要）",
            ).output().format(len(checked_entries), combinable_total)
        )

        self._updating_ui = True
        try:
            self.base_combo.clear()
            selected_idx = -1
            pref_norm = (
                core.normalize_record_key(self._preferred_base_path)
                if self._preferred_base_path
                else ""
            )
            for idx, ent in enumerate(checked_entries):
                self.base_combo.addItem(ent["mesh_short"], ent["path"])
                if pref_norm and ent["norm_path"] == pref_norm:
                    selected_idx = idx
            if checked_entries:
                if selected_idx < 0:
                    selected_idx = len(checked_entries) - 1
                self.base_combo.setCurrentIndex(selected_idx)
                self._preferred_base_path = checked_entries[selected_idx]["path"]
            else:
                self._preferred_base_path = None
        finally:
            self._updating_ui = False

        self.base_combo.setEnabled(len(checked_entries) >= 2)
        self.exec_but.setEnabled(len(checked_entries) >= 2)
        self._update_preview_labels()

    def _update_preview_labels(self):
        checked_entries = self._get_checked_entries()
        if len(checked_entries) < 2:
            self.preview_obj_label.setText(
                lang.Lang(
                    en="(Select 2 or more editing meshes to preview)",
                    ja=u"（結合対象を 2 個以上チェックすると結合後オブジェクト名が表示されます）",
                ).output()
            )
            self.preview_json_label.setText("-")
            self.preview_archive_label.setText("-")
            return

        base_ent = self._entry_by_path(self._preferred_base_path) if self._preferred_base_path else checked_entries[-1]
        if base_ent is None:
            base_ent = checked_entries[-1]

        combined_name = core.make_combined_object_name(base_ent["mesh_short"])
        checked_longs = {e["mesh_long"] for e in checked_entries}
        parent_long = core._resolve_non_combined_parent(base_ent["mesh_long"], checked_longs)
        expected_long = "{0}|{1}".format(parent_long, combined_name) if parent_long else ("|" + combined_name)

        # 同名の別オブジェクトが既にシーンにある場合は注意表示を添える
        collision_note = ""
        if cmds.objExists(expected_long) and expected_long not in checked_longs:
            collision_note = lang.Lang(
                en="  (Note: same name exists; Maya will auto-number)",
                ja=u"  （※同名オブジェクトが存在するため自動連番になります）",
            ).output()

        self.preview_obj_label.setText(combined_name + collision_note)
        all_mem = all(e.get("is_memory", False) for e in checked_entries)
        if all_mem:
            self.preview_json_label.setText(
                lang.Lang(
                    en="{0} [RAM] (No JSON written to disk)",
                    ja=u"{0} [RAM]（メモリ保持・JSON 保存なし）",
                ).output().format(combined_name)
            )
            self.preview_archive_label.setText(
                lang.Lang(
                    en="{0} source RAM record(s) will be cleaned up automatically (No disk write)",
                    ja=u"元メモリデータ {0} 件を自動整理（ディスク書き込みなし）",
                ).output().format(len(checked_entries))
            )
        else:
            expected_json = core.make_combined_json_filename(expected_long)
            self.preview_json_label.setText(expected_json)

            old_dir_name = core.OLD_JSON_DIR_NAME
            disk_names = [os.path.basename(e["path"]) for e in checked_entries if not e.get("is_memory", False)]
            preview_list = ", ".join(disk_names[:3])
            if len(disk_names) > 3:
                preview_list += " ..."
            self.preview_archive_label.setText(
                lang.Lang(
                    en="{0} source JSON(s) -> {1}/ (adds timestamp on name conflict): {2}",
                    ja=u"元 JSON {0} 件 → {1}/ へ移動（衝突時は日時付与）: {2}",
                ).output().format(len(disk_names), old_dir_name, preview_list)
            )

    def execute_combine(self):
        """チェックされた 2 個以上の修正中メッシュを結合し、統合 JSON 作成と元 JSON の _old 退避を実行する。"""
        checked_entries = self._get_checked_entries()
        if len(checked_entries) < 2:
            self._set_local_status(
                lang.Lang(
                    en="Check at least 2 editing meshes to combine.",
                    ja=u"結合するには 2 個以上の修正中メッシュをチェックしてください。",
                ).output(),
                error=True,
            )
            return

        base_ent = self._entry_by_path(self._preferred_base_path) if self._preferred_base_path else checked_entries[-1]
        if base_ent is None:
            base_ent = checked_entries[-1]

        source_records = [e["record"] for e in checked_entries]
        merge_threshold = float(self.merge_threshold_spin.value())

        cmds.undoInfo(openChunk=True, chunkName="SIWE_CombineModelEditMeshes")
        try:
            cmds.selectMode(object=True)
            result = core.combine_editing_meshes_and_json(
                source_records=source_records,
                base_record=base_ent["record"],
                merge_threshold=merge_threshold,
            )
            if cmds.objExists(result["combined_long"]):
                cmds.select(result["combined_long"], replace=True)
        except Exception as exc:
            err_msg = lang.Lang(
                en="Combine failed: {0}",
                ja=u"メッシュ結合エラー: {0}",
            ).output().format(exc)
            self._set_local_status(err_msg, error=True)
            if self.owner is not None and hasattr(self.owner, "_set_status"):
                self.owner._set_status(err_msg, error=True)
            return
        finally:
            cmds.undoInfo(closeChunk=True)

        # メインウィンドウの一覧を更新し、新しく作成した結合 JSON を選択状態にする
        if self.owner is not None and hasattr(self.owner, "reload_record_list"):
            self.owner.reload_record_list(select_paths=[result["json_path"]])

        short_msg = lang.Lang(
            en="Combined {0} mesh(es) -> {1} (Verts: {2}->{3}, JSON: {4}). Click 'Finish' to rebind.",
            ja=u"{0} メッシュを結合 → {1}（頂点: {2}→{3} / JSON: {4}）。完了は「修正完了」を押してください。",
        ).output().format(
            result["source_count"],
            result["combined_short"],
            result["vtx_before_merge"],
            result["vtx_after_merge"],
            result["json_filename"],
        )

        detail_lines = [
            lang.Lang(
                en="Combined Object: {0}",
                ja=u"結合後オブジェクト: {0}",
            ).output().format(result["combined_long"]),
            lang.Lang(
                en="Output JSON: {0}",
                ja=u"作成 JSON: {0}",
            ).output().format(result["json_path"]),
            lang.Lang(
                en="Vertices: {0} -> {1} (merged {2}, threshold={3:.4f})",
                ja=u"頂点数: {0} → {1}（マージ減少: {2} / しきい値: {3:.4f}）",
            ).output().format(
                result["vtx_before_merge"],
                result["vtx_after_merge"],
                result["merged_vtx_count"],
                merge_threshold,
            ),
            lang.Lang(
                en="Influences: {0} | Transform reset & Pivot moved to (0, 0, 0)",
                ja=u"統合ボーン数: {0} ｜ トランスフォームリセット＆ピボット原点 (0, 0, 0) 移動済み",
            ).output().format(result["influence_count"]),
        ]
        if result["archived_files"]:
            detail_lines.append(
                lang.Lang(
                    en="Archived source JSON(s) to _old/ ({0}):",
                    ja=u"_old/ へ退避した元 JSON ({0} 件):",
                ).output().format(len(result["archived_files"]))
            )
            for src_p, dst_p in result["archived_files"]:
                detail_lines.append("  {0} -> {1}".format(os.path.basename(src_p), os.path.basename(dst_p)))
        detail_msg = "\n".join(detail_lines)

        if self.owner is not None and hasattr(self.owner, "_set_status"):
            self.owner._set_status(short_msg, error=False, detail=detail_msg)

        # ウィンドウ側の一覧も更新（残りの修正中メッシュを続けて結合可能）
        self._checked_paths = []
        self._preferred_base_path = None
        self.refresh_entries(sync_initial_selection=False)
        self._set_local_status(short_msg, error=False)

# -*- coding: utf-8 -*-
"""メッシュ / シーンクリーンアップタブの UI とハンドラ。"""

from maya import cmds

from ... import lang
from ... import qt
from ...qt import *
from .. import rig_cleanup_helper
from .core import _get_skin_cluster

class CleanupTabMixin(object):
    """メッシュ / シーンクリーンアップタブの UI 構築とイベント処理を提供する Mixin。"""

    def _build_cleanup_tab(self):
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # メッシュクリーンアップ（画像準拠）
        mesh_box = QGroupBox(
            lang.Lang(
                en="Mesh Cleanup (Fix by Tesselation & Geometry)",
                ja=u"メッシュクリーンアップ（Fix by Tesselation ＆ 不正ジオメトリ）",
            ).output()
        )
        mesh_layout = QVBoxLayout(mesh_box)
        mesh_layout.setSpacing(6)

        mc_cols = QHBoxLayout()
        mc_cols.setSpacing(12)

        # 左列：Fix by Tesselation
        tess_col = QVBoxLayout()
        tess_col.addWidget(
            QLabel(
                lang.Lang(
                    en="<b>Fix by Tesselation</b>",
                    ja=u"<b>テッセレーション修正 (Fix by Tesselation)</b>",
                ).output()
            )
        )
        self.mc_quads_chk = QCheckBox(
            lang.Lang(en="4-sided faces", ja=u"4角形フェース (4-sided faces)").output()
        )
        self.mc_quads_chk.setChecked(False)
        tess_col.addWidget(self.mc_quads_chk)

        self.mc_nsided_chk = QCheckBox(
            lang.Lang(
                en="Faces with more than 4 sides",
                ja=u"5角形以上 (Faces with more than 4 sides)",
            ).output()
        )
        self.mc_nsided_chk.setChecked(True)
        tess_col.addWidget(self.mc_nsided_chk)

        self.mc_concave_chk = QCheckBox(
            lang.Lang(en="Concave faces", ja=u"凹面フェース (Concave faces)").output()
        )
        self.mc_concave_chk.setChecked(True)
        tess_col.addWidget(self.mc_concave_chk)

        self.mc_holed_chk = QCheckBox(
            lang.Lang(en="Faces with holes", ja=u"穴あきフェース (Faces with holes)").output()
        )
        self.mc_holed_chk.setChecked(True)
        tess_col.addWidget(self.mc_holed_chk)

        self.mc_nonplanar_chk = QCheckBox(
            lang.Lang(en="Non-planar faces", ja=u"非平面フェース (Non-planar faces)").output()
        )
        self.mc_nonplanar_chk.setChecked(False)
        tess_col.addWidget(self.mc_nonplanar_chk)
        tess_col.addStretch(1)
        mc_cols.addLayout(tess_col, 1)

        # 右列：Remove Geometry（不正ジオメトリ）
        geo_col = QVBoxLayout()
        geo_col.addWidget(
            QLabel(
                lang.Lang(
                    en="<b>Remove Geometry</b>",
                    ja=u"<b>不正ジオメトリ除去 (Remove Geometry)</b>",
                ).output()
            )
        )
        self.mc_lamina_chk = QCheckBox(
            lang.Lang(en="Lamina faces", ja=u"重なりフェース (Lamina faces)").output()
        )
        self.mc_lamina_chk.setChecked(True)
        geo_col.addWidget(self.mc_lamina_chk)

        self.mc_nonmanifold_chk = QCheckBox(
            lang.Lang(en="Nonmanifold geometry", ja=u"非多様体 (Nonmanifold geometry)").output()
        )
        self.mc_nonmanifold_chk.setChecked(True)
        geo_col.addWidget(self.mc_nonmanifold_chk)

        self.mc_zero_geom_chk = QCheckBox(
            lang.Lang(
                en="Faces with zero geometry area",
                ja=u"面積 0 フェース (Zero geometry area)",
            ).output()
        )
        self.mc_zero_geom_chk.setChecked(False)
        geo_col.addWidget(self.mc_zero_geom_chk)

        self.mc_zero_edge_chk = QCheckBox(
            lang.Lang(
                en="Edges with zero length",
                ja=u"長さ 0 エッジ (Zero length edges)",
            ).output()
        )
        self.mc_zero_edge_chk.setChecked(False)
        geo_col.addWidget(self.mc_zero_edge_chk)
        geo_col.addStretch(1)
        mc_cols.addLayout(geo_col, 1)

        mesh_layout.addLayout(mc_cols)

        mc_btn_row = QHBoxLayout()
        self.mc_detect_but = QPushButton(
            lang.Lang(en="Detect & Select Only", ja=u"問題箇所を検出・選択（非破壊）").output()
        )
        self.mc_detect_but.setMinimumHeight(30)
        self.mc_detect_but.clicked.connect(lambda: self.run_mesh_cleanup_ui(select_only=True))
        mc_btn_row.addWidget(self.mc_detect_but, 1)

        self.mc_fix_but = QPushButton(
            lang.Lang(en="Execute Mesh Cleanup (Fix)", ja=u"Mesh Cleanup を実行（修正）").output()
        )
        self.mc_fix_but.setMinimumHeight(30)
        self.mc_fix_but.clicked.connect(lambda: self.run_mesh_cleanup_ui(select_only=False))
        mc_btn_row.addWidget(self.mc_fix_but, 1)
        mesh_layout.addLayout(mc_btn_row)
        layout.addWidget(mesh_box)

        # シーンクリーンアップ
        scene_box = QGroupBox(
            lang.Lang(en="Scene Cleanup", ja=u"シーンクリーンアップ（不要ノード・履歴の診断と整理）").output()
        )
        scene_layout = QVBoxLayout(scene_box)
        scene_layout.setSpacing(4)

        self.sc_interm_chk = QCheckBox(
            lang.Lang(en="Delete unused intermediate shapes (ShapeOrig)",
                      ja=u"未使用の中間シェイプ（ShapeOrig）を削除").output()
        )
        self.sc_interm_chk.setChecked(True)
        scene_layout.addWidget(self.sc_interm_chk)

        self.sc_bindpose_chk = QCheckBox(
            lang.Lang(en="Delete orphaned bindPose (dagPose) nodes",
                      ja=u"孤立した bindPose（dagPose）を削除").output()
        )
        self.sc_bindpose_chk.setChecked(True)
        scene_layout.addWidget(self.sc_bindpose_chk)

        self.sc_unknown_chk = QCheckBox(
            lang.Lang(en="Delete unknown / unknownDag nodes",
                      ja=u"未知ノード（unknown / unknownDag）を削除").output()
        )
        self.sc_unknown_chk.setChecked(True)
        scene_layout.addWidget(self.sc_unknown_chk)

        self.sc_empty_grp_chk = QCheckBox(
            lang.Lang(en="Delete empty unconnected transform groups",
                      ja=u"空の未使用トランスフォームグループを削除").output()
        )
        self.sc_empty_grp_chk.setChecked(False)
        scene_layout.addWidget(self.sc_empty_grp_chk)

        self.sc_unused_mat_chk = QCheckBox(
            lang.Lang(en="Delete unused materials / shading nodes (MLdeleteUnused)",
                      ja=u"未使用のマテリアル・シェーディングノードを削除（MLdeleteUnused）").output()
        )
        self.sc_unused_mat_chk.setChecked(False)
        scene_layout.addWidget(self.sc_unused_mat_chk)

        self.scene_scan_label = QLabel("")
        self.scene_scan_label.setWordWrap(True)
        qt.change_button_color(self.scene_scan_label, textColor=[210, 215, 225], bgColor=[46, 48, 54])
        self.scene_scan_label.setMargin(5)
        scene_layout.addWidget(self.scene_scan_label)

        sc_btn_row = QHBoxLayout()
        self.sc_scan_but = QPushButton(
            lang.Lang(en="Scan Scene (Check Counts)", ja=u"シーン内を診断（件数確認）").output()
        )
        self.sc_scan_but.setMinimumHeight(30)
        self.sc_scan_but.clicked.connect(self.run_scene_scan_ui)
        sc_btn_row.addWidget(self.sc_scan_but, 1)

        self.sc_exec_but = QPushButton(
            lang.Lang(en="Execute Scene Cleanup", ja=u"Scene Cleanup を実行").output()
        )
        self.sc_exec_but.setMinimumHeight(30)
        self.sc_exec_but.clicked.connect(self.run_scene_cleanup_ui)
        sc_btn_row.addWidget(self.sc_exec_but, 1)
        scene_layout.addLayout(sc_btn_row)
        layout.addWidget(scene_box)

        layout.addStretch(1)
        return tab

    def run_mesh_cleanup_ui(self, select_only=True):
        """選択ポリゴンメッシュに対して Mesh Cleanup（検出選択または自動修正）を実行する。"""
        meshes = self._get_selected_polygon_transforms()
        if not meshes:
            self._set_status(
                lang.Lang(en="Select one or more polygon meshes first.", ja=u"対象のポリゴンメッシュを選択してください。").output(),
                error=True,
            )
            return

        any_checked = any([
            self.mc_quads_chk.isChecked(),
            self.mc_nsided_chk.isChecked(),
            self.mc_concave_chk.isChecked(),
            self.mc_holed_chk.isChecked(),
            self.mc_nonplanar_chk.isChecked(),
            self.mc_lamina_chk.isChecked(),
            self.mc_nonmanifold_chk.isChecked(),
            self.mc_zero_geom_chk.isChecked(),
            self.mc_zero_edge_chk.isChecked(),
        ])
        if not any_checked:
            self._set_status(
                lang.Lang(en="Check at least one Mesh Cleanup option.", ja=u"メッシュクリーンアップの項目を 1 つ以上チェックしてください。").output(),
                error=True,
            )
            return

        if not select_only:
            skinned = [m for m in meshes if _get_skin_cluster(m)]
            if skinned:
                ans = QMessageBox.warning(
                    self,
                    "SIWeightEditor Improve",
                    lang.Lang(
                        en="{0} selected mesh(es) have a skinCluster.\nRunning Mesh Cleanup while bound can change topology and deform weights.\nIt is recommended to unbind via Tab 1 (Step 1) first.\n\nContinue anyway?",
                        ja=u"選択メッシュのうち {0} 件はスキニング済みです。\nバインドしたまま Mesh Cleanup を実行するとトポロジ変化でウェイトが乱れる場合があります。\n先に「モデル / ボーン修正」タブのステップ 1 で記録・解除することを推奨します。\n\nこのまま修正を実行しますか？",
                    ).output().format(len(skinned)),
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if ans != QMessageBox.Yes:
                    return

        cmds.undoInfo(openChunk=True)
        try:
            res = rig_cleanup_helper.run_mesh_cleanup(
                meshes,
                select_only=select_only,
                quads=self.mc_quads_chk.isChecked(),
                nsided=self.mc_nsided_chk.isChecked(),
                concave=self.mc_concave_chk.isChecked(),
                holed=self.mc_holed_chk.isChecked(),
                nonplanar=self.mc_nonplanar_chk.isChecked(),
                zero_geom=self.mc_zero_geom_chk.isChecked(),
                zero_edge=self.mc_zero_edge_chk.isChecked(),
                nonmanifold=self.mc_nonmanifold_chk.isChecked(),
                lamina=self.mc_lamina_chk.isChecked(),
                keep_history=False,
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Mesh Cleanup error: {0}", ja=u"Mesh Cleanup エラー: {0}").output().format(exc),
                error=True,
            )
            raise
        finally:
            cmds.undoInfo(closeChunk=True)

        if select_only:
            cnt = res["matched_count"]
            if cnt == 0:
                self._set_status(
                    lang.Lang(
                        en="Mesh check passed: No matching geometry issues found.",
                        ja=u"メッシュ検出完了: 該当する不正フェース・ジオメトリはありませんでした。",
                    ).output(),
                    error=False,
                )
            else:
                self._set_status(
                    lang.Lang(
                        en="Detected & selected {0} problematic component(s) in viewport.",
                        ja=u"問題箇所を {0} 件検出し、ビューポートで選択しました。",
                    ).output().format(cnt),
                    error=True,
                )
        else:
            self._set_status(
                lang.Lang(
                    en="Mesh Cleanup executed on {0} mesh(es).",
                    ja=u"{0} 件のメッシュに対して Mesh Cleanup（修正）を実行しました。",
                ).output().format(len(meshes)),
                error=False,
            )

    def run_scene_scan_ui(self):
        """シーン内の不要ノード件数を診断して表示する。"""
        scan = rig_cleanup_helper.scan_scene_cleanup_targets()
        summary = lang.Lang(
            en="Scan Result | Unused Intermediates: {0} / Orphaned bindPose: {1} / Unknown Nodes: {2} / Empty Groups: {3}",
            ja=u"診断結果 ｜ 未使用中間シェイプ: {0} 件 / 孤立 bindPose: {1} 件 / 未知ノード: {2} 件 / 空グループ: {3} 件",
        ).output().format(
            len(scan["unused_intermediates"]),
            len(scan["orphaned_bind_poses"]),
            len(scan["unknown_nodes"]),
            len(scan["empty_groups"]),
        )
        self.scene_scan_label.setText(summary)
        total = (
            len(scan["unused_intermediates"])
            + len(scan["orphaned_bind_poses"])
            + len(scan["unknown_nodes"])
            + len(scan["empty_groups"])
        )
        self._set_status(summary, error=(total > 0))

    def run_scene_cleanup_ui(self):
        """チェックされているシーンクリーンアップ項目を実行する。"""
        cmds.undoInfo(openChunk=True)
        try:
            report = rig_cleanup_helper.run_scene_cleanup(
                clean_intermediates=self.sc_interm_chk.isChecked(),
                clean_bind_poses=self.sc_bindpose_chk.isChecked(),
                clean_unknown=self.sc_unknown_chk.isChecked(),
                clean_empty_groups=self.sc_empty_grp_chk.isChecked(),
                clean_unused_shading=self.sc_unused_mat_chk.isChecked(),
            )
        except Exception as exc:
            self._set_status(
                lang.Lang(en="Scene Cleanup error: {0}", ja=u"Scene Cleanup エラー: {0}").output().format(exc),
                error=True,
            )
            raise
        finally:
            cmds.undoInfo(closeChunk=True)

        summary = lang.Lang(
            en="Scene Cleanup Done | Intermediates: {0} / bindPose: {1} / Unknown: {2} / Empty Groups: {3} / Unused Shaders: {4}",
            ja=u"シーンクリーンアップ完了 ｜ 中間シェイプ: {0} / 孤立 bindPose: {1} / 未知ノード: {2} / 空グループ: {3} / 未使用シェーダー: {4}",
        ).output().format(
            report["unused_intermediates"],
            report["orphaned_bind_poses"],
            report["unknown_nodes"],
            report["empty_groups"],
            report["unused_shading"],
        )
        self.scene_scan_label.setText(summary)
        self._set_status(summary, error=False)

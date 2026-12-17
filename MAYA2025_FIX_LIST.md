# Maya 2025〜2027 互換性チェック・修正リスト

## AIネイティブ開発 (AI-Powered Development)

本フォークは、**最先端AIアシスタント（Antigravity / Gemini / Claude）とのペアプログラミング**により改良されています。

---

`README.md` に記載されている全機能を対象に、**Maya 2025〜2027（Python 3.11〜3.13 / PySide6・Qt6 / Maya 2022+ デフォーマ仕様）** での互換性・不具合を検証し、実施した修正および機能拡張の内容をまとめた一覧です。

### マルチバージョン検証環境（全 59 スクリプト構文＆警告ゼロ確認済み）

| Maya バージョン | Python   | PySide6 / Qt6 | 構文エラー / 警告 | 備考                                                                                                                                                                                                                                                        |
| :-------------- | :------- | :------------ | :---------------: | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Maya 2025**   | `3.11.4` | `6.5.3`       |     **0 / 0**     | 全 59 `.py` ファイル確認済み・実機自動テスト（モデル修正 8 件・LRA／Freeze／単体ミラー 7 件・ポーズモデル修正 19 件・スキップ保存＆アウトライナー修復 6 件・ウェイト無しボーン＆スカート 7 件・補助ボーン 5 件・スライダー負荷対策・分割整合性監査）全 PASS |
| **Maya 2026**   | `3.11.9` | `6.5.3`       |     **0 / 0**     | 全 59 `.py` ファイル確認済み・スキップ保存＆アウトライナー修復 6 件・ウェイト無しボーン＆スカート 7 件・ポーズモデル修正 19 件・補助ボーン 5 件テスト全 PASS                                                                                                |
| **Maya 2027**   | `3.13.9` | `6.8.3`       |     **0 / 0**     | 全 59 `.py` ファイル構文・スキップ保存＆アウトライナー修復 6 件・ウェイト無しボーン＆スカート 7 件・ポーズモデル修正 19 件・補助ボーン 5 件テスト全 PASS・フォーク元共存起動確認済み                                                                        |

---

## README 機能別 修正サマリー

| README の機能項目                                        | 修正前の問題                                                                                                                     | 対応状況 |
| :------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------- | :------: |
| **インストール（ApplicationPlugins / 起動）**            | `PackageContents.xml` の `<Components>` が `win64` のみ／Qt6 非推奨属性 `AA_EnableHighDpiScaling` 呼び出し                       |  修正済  |
| **基本 UI 表示 2（0-1 / 0-100）**                        | `QButtonGroup.button(int)` へ `float` を渡していた                                                                               |  修正済  |
| **ジョイント選択（ヘッダー右クリック）**                 | `original_selection` の `None` 参照・列外クリック時の範囲外アクセス                                                              |  修正済  |
| **入力方法 4 種類（スピンボックス / スライダー等）**     | Qt6 廃止済み `QApplication.setActiveWindow()`・`QWheelEvent.delta()` 呼び出しでクラッシュ                                        |  修正済  |
| **入力モード / 検索 UI**                                 | `self.add_but`・`self.clear_search_but` の属性名重複上書き                                                                       |  修正済  |
| **ウェイトロック（Lock Wt / Unlock Wt 右クリック）**     | Maya 2022+ の `columnIntersectsSelection` 引数仕様変更未対応で全頂点ロックが機能しない                                           |  修正済  |
| **スムース設定ウィンドウ（SS ボタン）**                  | `QSlider.setValue(float)` で起動時に `TypeError` クラッシュ＋ホイール操作でクラッシュ                                            |  修正済  |
| **Freeze / Freeze_M**                                    | Maya 2022+ クラスター（`componentTags`）で `IndexError`、子無しノードで `TypeError`、未スキニング時のシェイプ誤削除リスク        |  修正済  |
| **Simple Weight Copy / Paste**                           | アトリビュート名に余計な半角スペース（`' .skm'` 等）、`protect_pat` タイポ、`xml_name` 未定義リスク                              |  修正済  |
| **Transfer Weight Multiple**                             | コンポーネント選択が頂点（`float3`）のみ対象、`cmds.skinCluster` にトランスフォーム渡し、`WINDOW` 未チェック                     |  修正済  |
| **Vertex Weight Copy / Paste**                           | `cmds.skinCluster` にトランスフォーム渡し、右クリックメニューが `exec_()` でクラッシュ                                           |  修正済  |
| **Excel like Cell Copy / Paste（右クリックメニュー）**   | PySide6 廃止済み `QMenu.exec_()` 呼び出しで確実にクラッシュ                                                                      |  修正済  |
| **Weight_Symmetrize / Auto_Symmetry / 命名規則エディタ** | 未使用の `import imp` による Python 3.12+ 起動エラー、`_R` 末尾リネームのタイポ、ブレンドシェイプ併用時の `skinCluster` 取得失敗 |  修正済  |
| **Mesh Marge with Skinning**                             | フルパス記号（パイプ記号）付きで `cmds.rename` して `RuntimeError`、`qt.Callback` 呼び出しミスで Undo チャンク無効               |  修正済  |
| **Toggle Mute Skinning**                                 | 子無しメッシュ選択時に `cmds.ls(None, type='transform')` でシーン全メッシュがミュートされる                                      |  修正済  |
| **Go Maya Export / Import**                              | `.json` ファイルを `.ma` として読み込もうとして確実にエラー                                                                      |  修正済  |
| **Add / Remove / Remove Unused Influences**              | `weighted_influences` が `None` で `TypeError`、`cmds.skinCluster` へのノード直接渡し                                            |  修正済  |

---

## 修正詳細リスト（深刻度別）

### 深刻度：高（クラッシュ・致命的誤動作）

- **セル右クリックメニューの PySide6 対応**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/weight_ops.py`
  - 内容：`copy_menus.exec_(cursor)` を `getattr(copy_menus, 'exec_', None) or getattr(copy_menus, 'exec')` に変更し、PySide6（Qt6）での `AttributeError` を解消。

- **スムース設定ウィンドウの `QSlider.setValue` 型エラーおよびホイール操作エラー修正**
  - 対象：`Contents/scripts/siweighteditor_improve/smooth_setting_editor.py`、`Contents/scripts/siweighteditor_improve/qt.py`
  - 内容：`tolerance_sld.setValue(...)` への引数を `int(round(...))` へ明示変換。`qt.EditorDoubleSpinbox` の `event.delta()` を `event.angleDelta().y()`（旧バージョンフォールバック・0 除算ガード付き）へ修正。

- **ウェイト計算時の廃止済み `QApplication.setActiveWindow` を置換**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/weight_ops.py`
  - 内容：Qt6 で削除された `QApplication.setActiveWindow(self)` を `self.activateWindow()` へ変更。

- **Lock Wt / Unlock Wt 右クリック（全頂点インフルエンスロック・アンロック）修正**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/weight_ops.py`
  - 内容：`_is_column_selected()` を追加し、Maya 2022 以降では `columnIntersectsSelection(index)`（1 引数）を使用するよう統一。`unlock_all_rows()` で `section_ids` に整数を渡していた不整合も解消。

- **Mesh Marge with Skinning のリネームエラーおよび Undo チャンク修正**
  - 対象：`Contents/scripts/siweighteditor_improve/modeling.py`
  - 内容：`cmds.rename(target_mesh, objects[0].split('|')[-1])` へ変更しフルパス記号 `|` による `RuntimeError` を解消。`qt.Callback(self.marge_run())` を `qt.Callback(self.marge_run)()` に修正し Undo チャンクを有効化。

- **Freeze / Freeze_M の Maya 2022+ `componentTags` 対応およびシェイプ保護**
  - 対象：`Contents/scripts/siweighteditor_improve/modeling.py`、`Contents/scripts/siweighteditor_improve/freeze.py`
  - 内容：
    - `ClusterCopy` で `objectSet` が存在しない Maya 2022+ の `componentTags` ベースクラスターに対し、`cmds.deformer(cls, q=True, components=True)` および頂点ウェイト走査フォールバックを追加。
    - `freeze()` の `cmds.listRelatives(sel, ad=True) or []` に `None` ガードを追加。
    - `deleteZeroShape()` で唯一の可視シェイプを削除しないよう保護し、未スキニングメッシュへの `Freeze_M` 実行時の消失を防止。
    - `store_blend_shape()` / `set_blend_shape()` / `repareDagSetMember()` に `None`・未初期化変数ガードを追加。

- **Toggle Mute Skinning のシーン全体ミュート誤動作修正**
  - 対象：`Contents/scripts/siweighteditor_improve/weight.py`
  - 内容：`cmds.listRelatives(node, ad=True, f=True) or []` が空のときは `cmds.ls` を呼ばないよう修正し、選択メッシュのみを正しくトグルするよう改善。

- **Go Maya Import の `.json` 誤読込エラー修正**
  - 対象：`Contents/scripts/siweighteditor_improve/go.py`
  - 内容：インポート対象を `.ma` 拡張子のファイルのみに絞り込み、空フォルダ時の判定およびマテリアルリネーム時の例外保護を追加。

- **Maya 2026 以降（Python 3.12+）向けの `imp` モジュール削除対応**
  - 対象：`Contents/scripts/siweighteditor_improve/joint_rule_editor.py`
  - 内容：Python 3.12 で廃止された未使用の `import imp` を削除し、`load_data()` の `dict_keys` / `dict_values` を `list` 化。

---

### 深刻度：中（条件付きエラー・一部機能の不具合）

- **PySide6 向けの `int` 明示キャスト追加**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/ui_builder.py`、`Contents/scripts/siweighteditor_improve/editor/widgets.py`
  - 内容：`self.pre_max_id`、`MyHeaderView.paintSection()` の `drawText` 座標、および `MyHeaderView.sizeHint()` の高さをすべて `int(...)` に変換。

- **Simple Weight Copy / Paste・Transfer Weight のアトリビュート名修正と保護強化**
  - 対象：`Contents/scripts/siweighteditor_improve/weight.py`
  - 内容：`srcSkinCluster + ' .skm'` 等の不要スペースを削除、`self.protect_pat` を `self.protect_path` へ修正、`weightPaste()` の `xml_name` 未定義対策と `skinCluster` 直接指定を追加。

- **Symmetry 機能のリネームタイポ修正とスキンクラスタ取得改善**
  - 対象：`Contents/scripts/siweighteditor_improve/symmetrize.py`、`Contents/scripts/siweighteditor_improve/weight.py`
  - 内容：`renameLR()` の `startswith('_R')` を `endswith('_R')` へ修正。`symmetry_weight()` の `dstSkinCluster` 取得を `cmds.listHistory(dstNode)` 経由に変更し、ブレンドシェイプ併用時でも動作するよう改善。`WeightSymmetrize` に空頂点ガードを追加。

- **インフルエンス操作・Transfer Weight Multiple の安定化**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/weight_ops.py`、`Contents/scripts/siweighteditor_improve/weight_transfer_multiple.py`
  - 内容：`cmds.skinCluster` へトランスフォーム名ではなく `skinCluster` ノード名を渡すよう統一。`remove_unused_influences()` の `None` ガードと全インフルエンス誤削除防止を追加。`Transfer Weight Multiple` でエッジ・フェース選択もコンポーネント転送対象として認識できるよう拡張。

- **ヘッダー右クリック（ジョイント選択）の境界チェック追加**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/view_controller.py`
  - 内容：`original_selection` の `None` ガード、列外クリック（`column < 0` 等）およびノード存在チェックを追加。

- **その他ユーティリティのバグ修正**
  - 対象：`Contents/scripts/siweighteditor_improve/modeling.py`、`Contents/scripts/siweighteditor_improve/common.py`
  - 内容：`duplicate_with_skin()` の未定義クラス `SimpleWeightCopyPaste` を `WeightCopyPaste` へ修正。`search_polygon_mesh()` の `nodes` 未初期化エラーを解消。

---

### 深刻度：低（非推奨 API・軽微な整理）

- **Qt6 非推奨属性のバージョン分岐**
  - 対象：`Contents/scripts/siweighteditor_improve/siweighteditor.py`
  - 内容：`AA_EnableHighDpiScaling` の設定を `MAYA_VER < 2025` のみ実行するよう分岐。

- **`TableModel.setData` のシグナル引数修正**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/widgets.py`
  - 内容：`dataChanged.emit` にタプルではなく `QModelIndex` を渡すよう修正。

- **UI 属性名重複およびタイポの整理**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/ui_builder.py`、`Contents/scripts/siweighteditor_improve/editor/weight_ops.py`
  - 内容：検索側の `self.add_but` を `self.search_add_but`、スライダー側の `self.clear_search_but` を `self.clear_selection_but` に分離。`precalculate_bake_weights()` の `round is not None` を `round_digit is not None` に修正。

- **PackageContents.xml の OS 指定統一**
  - 対象：`PackageContents.xml`
  - 内容：`<Components>` の `OS` 属性を `win64|macOS|linux` に統一。

---

## Improve 版 機能拡張・不具合修正の詳細リスト

Maya 2025 互換化に続き、実務運用で発生した不具合の解消および操作性・安全性向上のために実施した追加機能・改修の詳細です。

### サマリー一覧

| カテゴリ                                           | 主な対応内容                                                                                                                                                                                                                                                            | 対象ファイル                                                                                                                         |
| :------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------- |
| **ウィンドウ制御・起動安定化**                     | Maya 背面潜り込み防止（Qt + Win32 オーナー固定）、起動時の二重開閉・チラつき解消、`ApplicationPlugins` 配置互換＆二重初期化ガード、Windows メニュー空サブメニュー防止・自動再構築                                                                                       | `qt.py`, `editor/state.py`, `editor/widgets.py`, `siweighteditor.py`, `userSetup.py`, `startup.py`                                   |
| **Undo / スライダー刷新**                          | 1 ドラッグ = 1 Undo 化、`Add`/`Add%` 基準計算修正、Undo 破壊・閉鎖後エラー・履歴汚染・Undo 無効化リーク解消                                                                                                                                                             | `bake_skin_weight_improve.py`, `qt.py`, `siweighteditor.py`, `editor/*`, `modeling.py`, `weight_transfer_multiple.py`                |
| **正規化警告の抑止**                               | `Specified weights required modification for normalization.` の警告出力を Undo 非汚染で抑止                                                                                                                                                                             | `bake_skin_weight_improve.py`, `tools/rig_cleanup_helper.py`, `tools/model_edit_window.py`                                           |
| **モデル修正タブの安全性向上**                     | 0 フレームの回転 XYZ 不正値混入バグ修正、記憶ジョイントの `[キャラ名]_Hips` 確認、同名メッシュ JSON 衝突解消・修正中優先＆エラー継続・復元先厳密解決・`skinCluster` 再バインド堅牢化＆検証                                                                              | `tools/model_edit_window.py`, `tools/rig_cleanup_helper.py`                                                                          |
| **選択ボーン回転フリーズ**                         | 現在回転を `jointOrient` へ焼き込んで 0F = 0 に固定、選択ボーンと全子ボーンのキー退避＆書き戻し（0F 以降は元の値をそのまま復元）                                                                                                                                        | `tools/rig_cleanup_helper.py`, `tools/model_edit_window.py`                                                                          |
| **バインド / ミラー＆コピー新設**                  | ボーンの安全バインド、高精度ミラー＆コピー、ウェイト無しメッシュ一覧バインド専用ウィンドウ（非表示オブジェクト除外）                                                                                                                                                    | `tools/rig_cleanup_helper.py`, `tools/weight_mirror_copy_helper.py`, `tools/unweighted_bind_window.py`, `tools/model_edit_window.py` |
| **ジョイント検索 / ピッカー**                      | 非モーダル検索ウィンドウ（リアルタイム絞り込み・範囲／左右フィルタ・統計表示・厳密一致・シーン選択同期）および人型／実スケルトン 2D ボーンピッカー連携                                                                                                                  | `editor/widgets.py`, `editor/view_controller.py`, `tools/bone_picker_window.py`                                                      |
| **Bone Vis 改良 ＆ メニュー／コピー**              | ウェイト 0 選択ボーンのラベル・マーカー視覚化（接続ライン非表示）、Shift/Ctrl 右クリックメニュー日本語化、数値セル／ボーン名ヘッダーからのボーン名コピー                                                                                                                | `viewport/bone_visualizer.py`, `siwe_bone_visualizer.py`, `editor/weight_ops.py`, `editor/view_controller.py`                        |
| **ツールバー / Remap UI 改善**                     | 追加機能ボタンを `+View`（表示系）と `+Win`（ウィンドウ系）へ分離・色分け、Bone Weight Remap 上部ガイド追加                                                                                                                                                             | `editor/ui_builder.py`, `tools/bone_remap_window.py`                                                                                 |
| **ジョイント修正タブ拡張**                         | タブ名を「ジョイント修正」へ改称、LRA リアルタイム修正（子ボーン固定）、`Freeze Transformations`（`Rotate` / `Joint orient` 選択式）、選択ボーンのみミラージョイント（既存反対側ボーンのキー退避＆再書込対応）                                                          | `tools/rig_cleanup_helper.py`, `tools/model_edit/joint_edit_tab.py`                                                                  |
| **Model Edit モジュール分割**                      | 約 6,358 行の `model_edit_window.py` を `tools/model_edit/` パッケージ（コア＋6 タブ Mixin）＋ファサードへ分割し保守性を向上                                                                                                                                            | `tools/model_edit_window.py`, `tools/model_edit/*`                                                                                   |
| **ポーズモデル修正タブ新設**                       | ポージング状態（例：190F）のまま頂点・トポロジを修正して Aポーズ（0F）へハイブリッド逆算復元＆再バインドする専用タブおよびパッケージを新設（Maya 2025〜2027 全 19 項目テスト PASS）                                                                                     | `tools/pose_model_edit/*`, `tools/model_edit_window.py`, `editor/view_controller.py`                                                 |
| **スライダー高負荷・クラッシュ修正**               | モデル修正＆再バインド後にウェイト調整スライダーが重くなり大きく動かすとクラッシュする不具合（毎ティック JSON 全件読込＋PySide6 `lambda` 接続）を解消                                                                                                                   | `tools/model_edit/core.py`, `tools/model_edit/model_bone_tab.py`, `tools/pose_model_edit/*`, `editor/*`                              |
| **ウェイト無しボーン一覧バインド＆足めり込み回避** | 全スキニングメッシュ基準でウェイト 0 ボーンを抽出する専用ウィンドウ、スカート／チェーン綺麗な自動ウェイト（最大インフルエンス 3・セーフウェイトハンマー付き）、2 カラム選択 UI ＆ `offsetParentMatrix` / `smoothStep` / `parentMatrix` / RBF / 揺れ別レイヤー構成を実装 | `tools/unweighted_bone_bind/*`, `tools/model_edit/bind_mirror_tab.py`, `tools/model_edit_window.py`                                  |
| **アウトライナー消失・ロック残留バグ修正**         | `_suspend_maya_ui_during_batch()` 内の `outlinerEditor(lockMainConnection=True)` による `lockedList1` 固定・オブジェクト全非表示バグと `cmds.refresh(query=True, suspend=True)` 無効フラグを解消し、`worldList` 自己修復ガードを追加                                    | `tools/model_edit/model_bone_tab.py`                                                                                                 |
| **既存 JSON 再利用・ドッキング安定化**             | ウェイト保存スキップ（既存 JSON 再利用＋自動保存安全ガード）を追加し、`workspaceControl` 埋め込み二重破棄防止と `Dock Enable`（既定 OFF）再起動安定化を実施                                                                                                             | `tools/model_edit/*`, `tools/model_edit_window.py`, `qt.py`, `siweighteditor.py`, `editor/ui_builder.py`                             |
| **補助ボーンタブ表示 ＆ 旧試験タブ分離**           | 「補助ボーン（`helper_bone`）」タブを表示有効化し、今後削除予定の旧試験タブ（`joint_inspect` / `ref_joint`）をウィンドウから分離して `tools/_deprecated/` へ一時退避                                                                                                    | `tools/helper_bone/*`, `tools/_deprecated/*`, `tools/model_edit_window.py`, `siweighteditor.py`                                      |
| **多角形・シンメトリー検査 ＆ タブ表示設定**       | 5角形以上の多角形・不正ポリゴン一括検出＆巡回確認、ワールド／オブジェクト空間シンメトリー崩壊チェック、UI からのタブ表示／非表示カスタマイズ＆自動保存を実装                                                                                                             | `tools/model_edit/mesh_check_helper.py`, `tools/model_edit/cleanup_tab.py`, `tools/model_edit_window.py`                             |
| **モデル修正安全強化 ＆ 裏面メッシュ作成**         | `Auto` 復元時のミラー／頂点番号入替検知フォールバック、シーン開き直し時の「修正中」自動復帰、選択 JSON の `_old` 退避＆ `_backups` バックアップ、全 7 タブ縦スクロール統一、UV 維持・内側オフセット対応の裏面メッシュ作成機能を追加                                      | `tools/model_edit/core.py`, `tools/model_edit/model_bone_tab.py`, `tools/model_edit/backface_window.py`, `create_backface_mesh.py`   |
| **ポーズ修正安定化・起動画面 ＆ `Filter` 修正**    | ポーズ修正の `bindMethod=2, 3` 再バインド OpenGL エラー解消＆RAM 退避時の重複分裂防止、ツールボックス起動画面（`ToolboxStartupSplash`）追加、メイン画面 `Filter`・列検索の 5 不具合修正（`Focus` OFF・`hilite_flag` 残存・頂点保持・複数メッシュ除外・`Keep Bone` 連携） | `tools/pose_model_edit/*`, `tools/model_edit/progress_dialog.py`, `tools/model_edit_window.py`, `editor/*`                           |
| **シンメトリー修正・タブ並び替え・状態連動 ＆ 高精度ミラー改善** | シンメトリー崩壊チェックへの位置スナップ＆反転再構築修正＆ボタン `bool` 引数エラー解消、タブドラッグ並び替え＆既定配列変更（解析タブ既定非表示）、ジョイント修正 4 状態連動バー＆相互ジャンプ連携、高精度ウェイトミラーの表裏法線判別＆中心ズレ・シーム均等化バグ修正 | `tools/model_edit/*`, `tools/model_edit_window.py`, `tools/weight_mirror_copy_helper.py`                                             |

---

### 1. ウィンドウ背面潜り込み防止・1 回起動化・`ApplicationPlugins` 配置互換

- **Maya 本体より後ろへ潜り込む現象の解消**
  - 対象：`Contents/scripts/siweighteditor_improve/qt.py`、`Contents/scripts/siweighteditor_improve/editor/state.py`、`Contents/scripts/siweighteditor_improve/editor/widgets.py`
  - 原因：
    - `qt.SubWindow` / `qt.MainWindow` が引数 `parent` を無視し、モジュール読み込み時にキャッシュした `MAYA_WIDNOW` を使っていたため、初期化タイミング次第で親なしトップレベルウィンドウになっていた。
    - Windows + Maya 2025（PySide6 / Qt6）では、`MayaQWidgetDockableMixin.show(dockable=False)` 等の処理経由で OS 上のオーナー関係が外れ、Maya クリック時にウィンドウが背面へ回ることがあった。
  - 修正内容：
    - `qt.attach_maya_window_owner(widget)` を新設。Qt の `windowHandle().setTransientParent(maya_win.windowHandle())` に加え、Windows 環境では `ctypes` 経由で 64bit 安全に Win32 `SetWindowLongPtrW(..., GWLP_HWNDPARENT, maya_hwnd)` を適用（非ドッキング時のみ）。他アプリ切替時は自然に背面へ回りつつ、Maya より後ろには潜り込まない動作を保証。
    - `MainWindow` / `SubWindow` / `DockWindow` / `JointSearchDialog` がコンストラクタで毎回動的に `get_maya_window()` を親として取得し、`showEvent()` で自動的にオーナー固定を適用するよう統一（メインウィンドウ・`Model Edit`・`Remap`・`ウェイト無し一覧バインド`・`Smooth Setting`・`Joint Rules`・`Joints Search` など全ウィンドウへ適用）。
    - `state.ensure_maya_owned_floating_window()` からウィンドウ再生成を伴う `setParent()` → `show()` を廃止し、`qt.attach_maya_window_owner()` のみを行うよう変更。

- **起動時の 2 回以上の開閉・チラつき解消**
  - 対象：`Contents/scripts/siweighteditor_improve/siweighteditor.py`
  - 原因：
    - `Option()` が `dockable` 設定を読むためだけに `make_ui()` でメインウィンドウを丸ごと 1 回生成し、`dockable=False` を確認した直後に `close()` で破棄してから `OptionWindow()` で 2 回目を生成していた。
    - `OptionWindow()` 内でも 16 回連続のリサイズループ（`range(0, 800, 50)`）と `show()` 後の `setParent()` 再表示を行っていた。
  - 修正内容：
    - ウィンドウ生成前に設定 JSON から `dockable` フラグだけを読む `_load_saved_dockable_flag()` と既存ウィンドウをまとめて閉じる `_close_existing_windows()` を追加。
    - 非ドッキング時はダミーウィンドウを生成せず `OptionWindow()` を 1 回のみ実行。`show()` 前に位置・サイズ・ボタン再配置を 1 回だけ済ませ、`QMainWindow.show(WINDOW)` を直接 1 回だけ呼ぶ構成へ刷新。

- **従来の `C:\Program Files\Autodesk\ApplicationPlugins` 配置方式の維持と安定化**
  - 対象：`PackageContents.xml`、`Contents/scripts/userSetup.py`、`Contents/scripts/siweighteditor_improve/startup.py`
  - 内容：
    - `PackageContents.xml`（`SupportPath="./Contents"` / `ComponentEntry ModuleName="./scripts/userSetup.py"`）による従来の `ApplicationPlugins` 配置方式をそのまま維持。
    - `PackageContents.xml` と `PYTHONPATH` 経由で `userSetup.py` が二重に呼ばれるケースに備え、`SIWE_IMPROVE_USERSETUP_REGISTERED` 環境変数ガードおよび `startup._STARTUP_EXECUTED` フラグによる二重初期化防止を追加。
    - `startup.jpn()` を Python 3 で例外を起こさない実装へ整理。
    - 設定ファイル・バックアップ JSON・ログの書き込み先がすべて `MAYA_APP_DIR` / `TEMP` 配下であり、読み取り専用の `C:\Program Files` 配下へ書き込まないことを確認済み。

---

### 2. Undo 機能・スライダー調整アーキテクチャの全面改修

- **スライダードラッグの「ライブプレビュー＋リリース時 1 回確定」化**
  - 対象：`Contents/plug-ins/bake_skin_weight_improve.py`、`Contents/scripts/siweighteditor_improve/editor/widgets.py`、`Contents/scripts/siweighteditor_improve/editor/weight_ops.py`、`Contents/scripts/siweighteditor_improve/editor/ui_builder.py`
  - 内容：
    - `BakeSkinWeightClass.isUndoable()` が `ignore_undo` フラグを正しく反映するよう修正し、ドラッグ中は `ignore_undo=True` でライブプレビュー、リリース時のみドラッグ開始前スナップショットを基準に 1 回だけ Undo 登録する設計へ刷新。
    - ドラッグ中に値が変わらなかった場合は Undo 履歴を積まないよう最適化し、ドラッグ中の未閉鎖 Undo チャンク残留も解消。
    - `Add` / `Add%` モードをドラッグ開始時のウェイト基準で計算する方式へ修正し、`Add%` の指数的暴走・リリース時二重適用・振り切り復帰時の値劣化を解消。
    - カスタム `WeightSlider` を追加し、バークリックや矢印キーによる単発操作も正確に 1 Undo として確定するよう対応。

- **Undo 関連バグ・履歴汚染の解消**
  - 対象：`Contents/plug-ins/bake_skin_weight_improve.py`、`Contents/scripts/siweighteditor_improve/qt.py`、`Contents/scripts/siweighteditor_improve/siweighteditor.py`、`Contents/scripts/siweighteditor_improve/editor/view_controller.py`、`Contents/scripts/siweighteditor_improve/editor/weight_ops.py`、`Contents/scripts/siweighteditor_improve/modeling.py`、`Contents/scripts/siweighteditor_improve/weight_transfer_multiple.py`
  - 内容：
    - `reverse_dict()` が複数メッシュ／頂点リストを上書き破壊していたバグを修正。
    - ウィンドウ閉鎖後に Undo/Redo してもエラーにならないよう安全ガードを追加し、開いている場合は `Focus` OFF 時も含めてテーブルとセル選択を復元。
    - `qt.undo_chunk()` / `qt.suspend_undo()` を整備し、選択時の `addAttr` 読み取り（`decode_lock_data()` の読み取り専用化）による履歴汚染や、`hilite_vertices` での Undo 無効化リークを解消。

---

### 3. ウェイト正規化警告（`Specified weights required modification for normalization.`）の抑止

- 対象：`Contents/plug-ins/bake_skin_weight_improve.py`、`Contents/scripts/siweighteditor_improve/tools/rig_cleanup_helper.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
- 原因：正規化済みウェイトを `MFnSkinCluster.setWeights(..., normalize=False)` で設定しても、浮動小数点の微小誤差に対して Maya の `skinCluster.normalizeWeights` が自動補正を走らせ、スクリプトエディタへ毎回警告を出力していた。
- 修正内容：`_set_weights_without_norm_warning()` を導入し、`setWeights` 実行直前のみ OpenMaya `MPlug` で `normalizeWeights` を一時的に `0`（Undo 非汚染）へ切り替え、`finally` で元の値へ復元（ロック／接続時は `scriptEditorInfo(suppressWarnings=True)` へフォールバック）。

---

### 4. モデル / ボーン修正の 0 フレーム回転混入バグ修正 ＆ `[キャラ名]_Hips` 記憶ジョイント確認

- **0 フレーム（A ポーズ）への不正回転 XYZ 混入バグ修正**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 原因：ステップ 1（`start_modeling_selected()`）で 0 フレームへ移動した直後に `mel.eval("gotoBindPose;")` を無条件実行しており、古い `dagPose`（バインドポーズノード）由来の回転ズレが 0 フレームの A ポーズ（Rotate = `0, 0, 0`）へ強制書き込みされていた。また `autoKeyframe` が停止されておらず、0 フレームのキー自体を上書きするケースもあった。
  - 修正内容：
    - `start_modeling_selected()` / `finish_modeling_selected()` の処理中は `cmds.autoKeyframe` を `try / finally` で一時停止。
    - `gotoBindPose` 実行前にスケルトンを検査（`_inspect_skeleton_rotation_state()`）し、基準フレーム（0F）に回転キーがある、または全ボーンが既に Rotate = `(0, 0, 0)` の A ポーズである場合は `gotoBindPose` をスキップ（理由を詳細ログへ記録）。
    - `gotoBindPose` 実行時にも微小誤差（`< 1e-4`）を `0.0` へ整え、意図しない回転変化があれば詳細ログへ警告出力。

- **記憶ジョイントの `[キャラ名]_Hips` 確認機能**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - `_is_hips_named_joint()`（ネームスペース除外・`^.+_Hips$` 判定）および同一スケルトン内 Hips 探索 `_find_hips_joint_in_skeleton()` を追加。
    - 記憶ジョイント表示欄で `[キャラ名]_Hips` 以外が記憶されている場合はオレンジ系の注意表示へ切り替え。
    - ステップ 1 開始時（記憶ジョイント使用時・新規登録時の両方）に `[キャラ名]_Hips` でない場合は確認ダイアログを表示。同一スケルトン内に `[キャラ名]_Hips` が見つかった場合は「`[キャラ名]_Hips` を記憶して続行 / このまま続行 / キャンセル」を選択可能。

---

### 5. 選択ボーンの回転 XYZ フリーズ（子ボーン含むキー退避＆書き戻し）

- 対象：`Contents/scripts/siweighteditor_improve/tools/rig_cleanup_helper.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
- 実装機能：
  - `snapshot_joints_keyframes_exact()` / `restore_joints_keyframes_exact()` / `freeze_selected_bone_rotation_preserving_keyframes()` を追加し、「ジョイント整理 / Orient」タブに専用 UI セクションを配置。
  - 処理中は `autoKeyframe` を一時停止し、選択ボーンと配下の **全子ボーン** の全チャネル（`translate` / `rotate` / `scale`）のキー時刻・値・タンジェント種別・角度・ウェイト・インフィニティ設定をそのまま退避（JSON バックアップも保存）。
  - 選択ボーンの基準フレーム（デフォルト `0F`）における現在回転（未キー値含む）を `jointOrient` へ焼き込んで `Rotate = (0, 0, 0)`・`RotateAxis = (0, 0, 0)` へフリーズ（ワールド姿勢を変えないため子ボーンの位置・向きもズレない）。
  - 書き戻し時、フリーズ対象ボーンの回転は **基準フレーム（0F）を `0.0` に固定し、0F 以外のフレーム（0 以降の値）は元の値・タンジェントを加工せずそのまま復元**。非フリーズの子ボーンのキーも全フレームそのまま復元（単一 Undo チャンク `SIWE_FreezeBoneRotKeepKeys` 対応）。

---

### 6. バインド / ミラー＆コピー専用タブ ＆ ウェイト無しメッシュ一覧バインドウィンドウ

- **専用タブ新設（`TAB_VISIBILITY["bind_mirror"] = True`）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/rig_cleanup_helper.py`、`Contents/scripts/siweighteditor_improve/tools/weight_mirror_copy_helper.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - 「ボーンの安全バインド」を専用タブへ移動（反対側ボーンからミラー転写 / 近傍の自動バインド / インフルエンス追加のみの 3 モード・既存ウェイト保護・1 回 Undo）。
    - 高精度スキンウェイトミラー＆安全コピー（`weight_mirror_copy_helper.py`）を新規実装。ボーン選択・1 メッシュ全体・2 メッシュ間・頂点部分選択すべてに対応し、名前＋位置ハイブリッド照合および三角形サーフェス重心座標補間で高精度に転写。

- **ウェイト無しメッシュ一覧バインド専用ウィンドウ（`UnweightedMeshBindWindow`）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/unweighted_bind_window.py`（新規）、`Contents/scripts/siweighteditor_improve/tools/rig_cleanup_helper.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`、`Contents/scripts/siweighteditor_improve/siweighteditor.py`
  - 内容：
    - シーン内の「未バインド」または「スキンクラスタはあるが全頂点ウェイト 0」のポリゴンメッシュを自動検出し、左ペイン（メッシュ一覧・チェックボックス・状態・頂点数・フィルタ・ダブルクリックでビューポート選択確認）と右ペイン（階層順ボーン一覧・複数選択・子階層含めるオプション・ビューポート選択取得）を並べて表示。
    - `_is_dag_visible()` により、**非表示オブジェクト（自身の `visibility=False`、シェイプ非表示、親グループ非表示、`MDagPath.isVisible()`／ディスプレイレイヤー／`overrideVisibility` 非表示）は一覧から自動除外**。
    - 割り当て方式として「選択ボーンへ 100% 割り当て（単一ボーンなら全頂点 1.0、複数ボーン選択時は各頂点から最寄りボーンへ 1.0 を振り分け）」「近傍の自動バインド」「バインド / 登録のみ」を提供し、実行前サマリー確認と 1 回 Undo（`SIWE_BindUnweightedMeshes`）に対応。

---

### 7. ジョイント検索ウィンドウ（`JointSearchDialog`）＆ ボーンピッカー（`BonePickerWindow`）

- **非モーダル ジョイント検索ウィンドウ（`JointSearchDialog`）**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/widgets.py`、`Contents/scripts/siweighteditor_improve/editor/view_controller.py`
  - 内容：
    - メイン画面の `Joints...` ボタンから非モーダル表示で開き、テーブル編集や 3D ビュー操作と並行して利用可能。`showEvent()` で `qt.attach_maya_window_owner()` を適用しており、Maya 本体より後ろへ潜り込まない。
    - **リアルタイム絞り込み**：スペース区切りの複数キーワード AND 検索、および `-` / `!` 接頭辞による除外検索に対応。
    - **範囲フィルタ**：`すべて (All)` / `ウェイトあり (Weighted)` / `選択関連 (Selected)`（現在選択中の頂点に関係するボーンのみ）をワンクリック切替。
    - **左右フィルタ**：`左右すべて` / `左 (L/Left)` / `右 (R/Right)` / `中央 (Center)` を切替可能。`_detect_bone_side()` によりキャメルケース（`Left`/`Right`）、区切り文字（`_L`/`_R`）、末尾数字付きなど多様な命名規則を自動判別。
    - **ウェイト統計表示＆選択維持**：各ボーン項目に `[Max: 最大ウェイト / 影響頂点数vtx]` を併記してウェイト有無を色分け表示し、フィルタを切り替えても選択済みボーン（`selected_names`）を保持。
    - **メイン検索欄への反映＆シーン連動**：`厳密一致 (=)` チェック（デフォルト ON・`=ボーン名` 形式で派生ボーンの誤巻き込みを防止）に対応し、`置換 (Replace)`・`追加 (Add)`・行ダブルクリックで即座に検索欄へ反映。`シーン選択 (From Scene)` で 3D ビュー／アウトライナ選択ジョイントを一覧へ取り込み、`再読込 (Refresh)` で最新状態へ同期。

- **ボーンピッカー連携（`BonePickerWindow`）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/bone_picker_window.py`
  - 内容：
    - ジョイント検索ウィンドウの `ボーンピッカー...` ボタンから非モーダル起動できる視覚的ボーン選択ウィンドウ。
    - **2 モード切替タブ**：体幹・手足・5 本指・補助ボーンを配置した `人型ピッカー (Humanoid Picker)` と、実スケルトンの 3D 座標を投影する `実スケルトン 2D (Skeleton 2D Map)`（正面 XY / 側面 ZY / 上面 XZ 切替・パン＆ズーム・矩形囲み選択対応）を搭載。
    - 左右フィルタ、`検索へ自動反映 (Auto Search)`、`厳密一致 (=)`、およびピッカー選択中のボーンを Maya 3D ビューポート上でシアン色強調する `3D ハイライト` に対応。

---

### 8. UI / 操作性の改善

- **ツールバー追加機能ボタンのグループ分離・視覚識別化**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/ui_builder.py`
  - 内容：
    - 標準の `n / s / r / t` アイコン群から追加機能を分離し、ツールバー後半に以下の 2 グループとして配置：
      - **`+View`（表示・選択補助系・ティール系配色）**：`Joint Hilite` → `Used Joints` → `Bone Vis` → `Keep Bone`
      - **`+Win`（ウィンドウ起動系・インディゴ系配色）**：`Remap` → `Model Edit`
    - 各タグおよび 6 ボタンのツールチップ先頭に `[Improve 追加機能 / 表示系]`・`[Improve 追加機能 / ウィンドウ]` を明記。

- **Bone Weight Remap の UI 上部ガイド追加**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/bone_remap_window.py`
  - 内容：ウィンドウ最上部にウェイト移動・ボーン追加・「対象を固定」の使い方をまとめた日英対応の説明パネルを追加し、初期ウィンドウ高さを `520` → `585` に調整。

---

### 9. Bone Vis のウェイト 0 表示改良・Shift/Ctrl メニュー日本語化・ボーン名コピー

- **Bone Vis（3D ビューポート透視表示）のウェイト 0 表示改良**
  - 対象：`Contents/scripts/siweighteditor_improve/viewport/bone_visualizer.py`、`Contents/plug-ins/siwe_bone_visualizer.py`
  - 内容：
    - `update_from_window()` で、テーブル上で選択しているボーン列（`selected_joints`）のウェイトが `0`（`<= WEIGHT_EPSILON`）だった場合も `is_zero=True` として描画リストへ追加するよう拡張（対象頂点の影響ボーンが 0 本の場合も選択ボーンがあれば表示を維持）。
    - `BoneVisualizerDrawOverride.addUIDrawables()` において、**ウェイト 0（`is_zero` または `weight <= 1e-6`）のボーンには接続ラインを描画しない** よう分岐を追加。
    - ウェイト 0 ボーンのマーカーは視認しやすい青灰系（選択時は白アウトライン）、ラベルは淡い水色白（`ボーン名: 0.0%` 等）で表示し、ウェイト `> 0` の通常ボーンおよび微小ウェイト（`< 5%`・破線強調）と明確に区別可能にした。

- **ウェイト数値セルの Shift / Ctrl 右クリックメニュー日本語化 ＆ ボーン名コピー**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/weight_ops.py`、`Contents/scripts/siweighteditor_improve/editor/view_controller.py`
  - 内容：
    - `pop_copy_menu()` の英語固定表記を `lang.Lang` による日英切替へ変更（`頂点ウェイトをコピー` / `頂点ウェイトをペースト` / `セルの数値をコピー` / `セルの数値をペースト`）。
    - `copy_bone_names_to_clipboard()` を追加し、**ウェイト数値セルの `Shift` / `Ctrl` 右クリックメニュー** および **ボーン名ヘッダー（縦書きボーン名セル）の `Shift` / `Ctrl` 右クリックメニュー（`pop_header_bone_menu()`）** の両方から、ボーン名（ショートネーム）・選択中の複数ボーン名一括・ボーンのフルパスをクリップボードへコピーできるよう拡張（通常のヘッダー右クリックによるジョイント選択＆ツール切替はそのまま維持）。コピー時はウィンドウ下部のメッセージ欄へ通知を表示。

---

### 10. Windows メニュー起動不可（空サブメニュー）修正 ＆ モデル修正の再バインド漏れ防止

- **Windows メニュー（`SiWeightEditor Improve`）が空サブメニューになり起動できない不具合の修正**
  - 対象：`Contents/scripts/siweighteditor_improve/startup.py`
  - 原因：
    - `menu_setup()` が `cmds.menuItem(..., subMenu=True)` の戻り値（フルパス）を子項目の `parent` へ渡しておらず、起動タイミングや直前の親メニュー状態によって子項目 `SiWeightEditor Improve` が別の親へぶら下がり、空のサブメニューだけが `Windows` メニューに残ることがあった。
    - `remove_menu()` が `cmds.deleteUI("siweighteditor_improve")` のみで失敗時に残骸を消し切れず、`_STARTUP_EXECUTED = True` により以降の再実行もスキップされていた。
  - 修正内容：
    - `remove_menu()` で `Windows` メニュー直下の `siweighteditor_improve_*` 関連項目をフルパスで確実に削除するよう改善。
    - `menu_setup()` で `subMenu=True` の戻り値（`folder_menu`）を子 `menuItem` の `parent` へ明示指定し、`cmds.setParent("..", menu=True)` で親メニュー状態を復元。
    - `_is_menu_ready()` を新設してメニューの存在と子項目数を検証し、空サブメニューになっている場合は自動再構築するよう改善（`execute(force=True)` にも対応）。

- **ウェイト無しメッシュ一覧バインド → モデル / ボーン修正（修正開始 → 修正完了）で再バインドされない不具合の修正**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`、`Contents/scripts/siweighteditor_improve/tools/rig_cleanup_helper.py`
  - 原因：
    - `_make_safe_filename()` が短縮名のみで JSON を保存していたため、別グループ配下に同名メッシュがあるとステップ 1 で JSON が上書き衝突し、ステップ 2 で片方がバインドされなかった。
    - `finish_modeling_selected()` が保存フォルダ内の過去「復元済」JSON も含めて一括処理し、1 件のエラーでループ全体が即中断していた。また短縮名フォールバック（`cmds.ls(mesh_short)`）がポリゴンメッシュ以外の同名グループや非表示バックアップを誤って取得するケースがあった。
    - `finish_modeling_and_restore()` で `bindMethod` の明示引き継ぎ・パラメータ範囲安全化・再バインド後の実在検証が不足しており、`bind_unweighted_meshes_to_joints()` では親子構造のメッシュが単一スキンクラスタへ巻き込まれるケースがあった。
    - `find_meshes_sharing_skeleton()` がジョイント階層の途中に挟まる非ジョイント `transform`（グループ）を越えてルートジョイントまで遡れなかった。
  - 修正内容：
    - `_make_safe_filename()` にフルパス由来の 8 桁ハッシュ（例：`ribbon_03__xxxxxxxx.json`）を付与して同名メッシュの衝突を解消し、同一フルパスの旧形式 JSON は自動整理。
    - `_resolve_target_mesh_for_record()` を新設し、ポリゴンメッシュシェイプを持つトランスフォームのみを対象に「フルパス一致 ＞ 表示中メッシュ ＞ 親階層類似度」の順で厳密解決。
    - `finish_modeling_selected()` で「修正中（`editing`）」レコードがある場合は修正中のみを対象とし、メッシュ単位の `try/except` により 1 件失敗しても残りの全メッシュの再バインドを継続（失敗分は `editing` のまま保持し、ステータス＆ログ表示へ原因を明示）。
    - `finish_modeling_and_restore()` に `bindMethod` 引き継ぎ・`dropoffRate`（0.1〜10.0）／`maxInfluences`（1 以上）安全クランプ・重複インフルエンス除去・安全フラグ自動リトライ・終了前の `_get_skin_cluster()` 実在検証を追加。
    - `bind_unweighted_meshes_to_joints()` で未使用中間シェイプ整理・子トランスフォーム一時退避（`TemporaryReparent`）・作成後の実在検証を追加し、`find_meshes_sharing_skeleton()` が途中の非ジョイントグループを通過して最上位ジョイントまで遡れるよう改善（Maya 2025 実機 8 テスト全 PASS 確認済み）。

---

### 11. ジョイント修正タブ機能拡張（LRA リアルタイム修正・Freeze Transformations・単体ミラー）＆ `model_edit_window.py` 分割

- **タブ名称の変更 ＆ ローカル回転軸（LRA）リアルタイム修正（子ボーン固定）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/rig_cleanup_helper.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/joint_edit_tab.py`
  - 内容：
    - 従来の「ジョイント整理 / Orient」タブの表示名を **「ジョイント修正」**（英語：`Joint Edit`）へ変更。
    - `_capture_direct_children_world_state()` / `_restore_direct_children_world_state()` を整備し、親ジョイントのローカル軸回転時に直下の子ノード（`rotate=0` の子ジョイント・`rotate!=0` の子ジョイント・非ジョイント子トランスフォームすべて）のワールド位置・ワールド回転を厳密維持するよう強化。
    - `capture_joint_local_axis_snapshot()` / `apply_joint_local_axis_delta()` を追加。ドラッグ開始時の基準姿勢から毎回厳密計算する方式により往復ドラッグでも丸め誤差が蓄積せず、**X / Y / Z リアルタイム回転スライダー（`-180° ～ +180°`）・角度入力・クイック角度ボタン（`-90° / -45° / +45° / +90° / 180°`）** を単一 Undo チャンクで操作可能にした。
    - 選択ジョイントの `jointOrient` 現在値表示・直接設定／0 リセット（`set_joint_orient_keeping_children()`）、調整中 LRA 自動表示・選択 LRA 表示切替、および Maya 標準のコンポーネント＋Local Rotation Axes＋回転ツールへのワンクリック切替を実装。

- **`Freeze Transformations`（`Rotate` / `Joint orient` 選択式・子ボーン固定）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/rig_cleanup_helper.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/joint_edit_tab.py`
  - 内容：
    - `freeze_joint_transformations_keeping_children()` を新設し、Maya 標準の `Freeze Transformations Options` に準じた **`Rotate` チェック（初期 ON）**・**`Joint orient` チェック（初期 OFF）**・実行ボタンを LRA パネルへ配置。
    - `Rotate` のみ ON（`rotate` / `rotateAxis` を `jointOrient` へ焼き込み）、`Joint orient` のみ ON（`jointOrient` を `0` 化・`rotate` 維持）、両方 ON（`rotate` / `rotateAxis` / `jointOrient` すべて `0` 化）の 3 パターンすべてを子ボーン不動・単一 Undo チャンクで実行可能にした。

- **選択ボーンのみのミラージョイント（子階層非複製・既存キーフレーム一時保存＆再書込）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/rig_cleanup_helper.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/joint_edit_tab.py`
  - 内容：
    - `mirror_selected_joints_only()` を新設。単体の一時ジョイントへ Maya 標準 `cmds.mirrorJoint` を適用（Undo 非汚染）して正確なミラー後ワールド位置・回転行列を算出し、対称面（`YZ / XY / XZ`）× ミラー方式（`Behavior / Orientation`）の全 6 モードで Maya 標準と行列一致する動作を実現。
    - 反対側ボーンが未作成の場合は **子階層を複製せず単体ジョイントのみ新規作成**（対応する反対側親ボーンへ自動ペアレント）。
    - 反対側ボーンが **既に存在する場合**（「既存の反対側ボーンへ反映」ON 時）は、`autoKeyframe` を一時停止した上でミラー先ボーンおよび直下子ジョイントのキーフレーム（`translate` / `rotate` / `scale` の時刻・値・タンジェント・インフィニティ設定）を `snapshot_joints_keyframes_exact()` で一時保存（JSON バックアップも保存）し、ミラー反映＆子ボーン不動復元を実行してからキーフレームをそのまま再書込（`translate` キーは移動差分を反映して座標巻き戻りを防止）してポージングを保護（単一 Undo 対応）。

- **`model_edit_window.py` のモジュール分割リファクタリング（保守性向上）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/`（新規 8 ファイル）
  - 内容：
    - 約 6,358 行まで肥大化していた `tools/model_edit_window.py` を、`editor/` と同じ **Mixin ＋ ファサード構成** へ分割（既存公開関数 23 件・`ModelEditWindow` メソッド 104 件・ホットリロード・外部テスト互換をそのまま維持）：
      - `tools/model_edit_window.py`（439 行）：既存互換ファサード（`TAB_VISIBILITY`・`ModelEditLogWindow`・`ModelEditWindow` 共通ライフサイクル／ログ／タブ表示切替・サブモジュールリロード・コア関数再エクスポート）
      - `tools/model_edit/core.py`（790 行）：JSON 退避・復元・補間・記憶ジョイントキャッシュ・メッシュ／スキンクラスタ解決・再バインドコア処理
      - `tools/model_edit/model_bone_tab.py`（1,118 行）：`ModelBoneTabMixin`（モデル / ボーン修正タブ）
      - `tools/model_edit/bind_mirror_tab.py`（739 行）：`BindMirrorTabMixin`（バインド / ミラー＆コピー タブ）
      - `tools/model_edit/joint_edit_tab.py`（1,528 行）：`JointEditTabMixin`（ジョイント修正タブ）
      - `tools/model_edit/joint_inspect_tab.py`（537 行）：`JointInspectTabMixin`（ジョイント診断 / 調整タブ）
      - `tools/model_edit/ref_joint_tab.py`（1,007 行）：`RefJointTabMixin`（リファレンス軸上書きタブ）
      - `tools/model_edit/cleanup_tab.py`（356 行）：`CleanupTabMixin`（メッシュ / シーンクリーンアップタブ）
    - 分割後に Maya 2025 実機テスト（シンボル欠落ゼロ・2 回連続リロード・AST 未定義グローバルゼロ・モデル修正 8 件・LRA／Freeze／単体ミラー 7 件）および Maya 2025 / 2026 / 2027 全 46 ファイル構文チェック（エラー 0 / 警告 0）をすべて通過確認済み。

---

### 12. モデル修正 Combine・シンメトリ自動設定・進捗プログレスウィンドウ ＆ メイン画面初期設定・永続化改善

- **メッシュ結合＋JSON 作成 (Combine) 機能の実装**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/core.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/combine_window.py`（新規）、`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - ステップ 1（修正開始）を 1 度以上実行し「修正中（`editing`）」レコードが存在する場合のみ「メッシュ結合＋JSON作成 (Combine)」ボタンを有効化（バインド解除済みメッシュのみ対象とすることで結合時のバインド解除→再バインド工程を排除）。
    - 専用事前確認ウィンドウ（`CombineModelEditWindow`、`qt.SubWindow` 継承・Maya オーナー固定）を新設し、修正中メッシュの一覧チェック・ビューポート選択の自動反映／再同期・基準オブジェクト切替・**結合後オブジェクト名（`<基準名>_Combine`、二重付与防止）および作成 JSON 名の事前プレビュー**・頂点マージ距離しきい値（既定 `0.0010`）を提供。
    - `combine_meshes_preserving_info()` により、基準オブジェクトの親グループ・アウトライナー並び順（結合対象が消える分を除外した残存兄弟基準で正確に復元）・所属 `objectSet`・単一マテリアル割り当てを保持して `polyUnite` を実行し、**頂点マージ（`polyMergeVertex`）→ トランスフォームリセット（`makeIdentity`）→ ピボット原点 `(0, 0, 0)` 移動（`move -rpr 0 0 0` 同等）→ `_Combine` リネーム** を単一 Undo チャンクで自動実行。
    - `build_combined_skin_payload()` で結合・頂点マージ・リセット後の最終形状へ元 JSON 群のインフルエンスおよびウェイトをマッピングして `<結合名>.json`（`status = "editing"`）を保存し、`archive_json_files_to_old()` で不要になった元 JSON を `_old/` フォルダへ移動（同名衝突時は `_YYYYMMDD_HHMMSS`、同秒衝突時は連番を自動付与）。結合後は既存の「修正完了」ボタンから再バインド＆ウェイト復元可能（Maya 2025 実機 4 テスト全 PASS 確認済み）。

- **修正開始（ステップ 1）時のシンメトリ自動設定＆永続化・フレーム移動ラベル改善**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/core.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - ステップ 1 グループ内に「修正開始時にシンメトリを ON:」チェックボックス（初期状態 OFF）および空間（`オブジェクト` / `ワールド`）・軸（`X` / `Y` / `Z`）のラジオボタンを追加。
    - `apply_maya_symmetry_setting()` により、修正開始実行時にチェック ON なら指定した空間・軸で `cmds.symmetricModelling(..., symmetry=True)` を適用、チェック OFF なら `symmetry=False` でシンメトリを OFF に設定。
    - `load_model_edit_prefs()` / `save_model_edit_prefs()` により設定を `_model_edit_prefs.json` へ自動記録し、次回ウィンドウ起動時に前回設定を引き継ぐよう対応（バックアップ一覧読み込みからは自動除外）。
    - フレーム移動チェックボックスの文言を `修正時は [ 0 ] フレームへ移動（完了後に元のフレームへ戻す）` へ改善し、数値と説明が一文で読めるよう整理。

- **修正開始・修正完了時の進捗プログレスウィンドウ**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/progress_dialog.py`（新規）、`Contents/scripts/siweighteditor_improve/tools/model_edit/core.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - `ModelEditProgressDialog`（Maya オーナー固定・親ウィンドウ中央配置・処理中誤操作防止の `ExcludeUserInputEvents` 対応）を新設。現在の処理内容・対象メッシュ名・プログレスバー（`0〜1000` 段階）・進捗％・処理件数・経過時間・推定残り時間（`format_duration_mmss` / `estimate_remaining_seconds`）をリアルタイム表示し、コンテキストマネージャにより完了時・例外発生時ともに自動でクローズ。
    - `finish_modeling_and_restore()` および `_compute_restored_weights_by_surface()` に任意の `progress_callback=None` 引数を追加し、フリーズ・再バインド・サーフェス補間の頂点ループ・ウェイト適用・スムースの各段階で滑らかに進捗を通知（Maya 2025 実機 3 テスト全 PASS 確認済み）。

- **メイン画面ボタン初期設定変更・即時永続化・リンク先更新**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/state.py`、`Contents/scripts/siweighteditor_improve/editor/ui_builder.py`、`Contents/scripts/siweighteditor_improve/siweighteditor.py`
  - 内容：
    - 初期設定を **0.0〜1.0 表示（`0-1` / `max_wt = 1` / 小数・丸め桁 `3`）** および **`Focus` / `Filter` / `Highlite` / `Bone Vis` / `Keep Bone` = ON** へ変更。
    - `UI_DEFAULTS_VERSION = 2` を導入し、既存ユーザー環境（旧設定 JSON）からはウィンドウ位置・サイズを保ったまま初回 1 回だけ新デフォルトへ移行しつつ、各トグル・表示単位の切り替え時に `_save_ui_prefs_now()` で即座に保存して次回起動時に前回設定を確実に引き継げるよう強化（Maya 2025 実機 5 テスト全 PASS 確認済み）。
    - `HELP_PATH` / `REREASE_PATH` を本リポジトリ（`https://github.com/cchina33/SIWeightEditor` 系）へ更新。

- **修正開始・修正完了時のアウトライナー点滅防止 ＆ 不要ダミーロケータ抑止**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/joint_edit_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/core.py`
  - 原因：修正完了・開始中の `cmds.skinCluster` や `TemporaryReparent`（ダミーロケータ作成・削除）による選択変化が、プログレスウィンドウの `QApplication.processEvents()` 経由で毎回アウトライナーや `SelectionChanged` 監視へ流れ、ジョイントハイライトが点滅していた。
  - 修正内容：
    - `_suspend_maya_ui_during_batch()` コンテキストマネージャを新設し、一括処理中は全アウトライナーパネルの `outlinerEditor(..., lockMainConnection=True)` および Qt `setUpdatesEnabled(False)`、`cmds.refresh(suspend=True)`、`SIWeightEditor` 本体および `ModelEditWindow` 自身の `SelectionChanged` 監視を一時停止（正常終了・例外発生時とも `finally` で確実に復元＆再描画）。プログレスウィンドウのみ滑らかに更新しつつアウトライナー点滅を解消。
    - `_has_reparentable_children()` を追加し、子トランスフォーム／ジョイントを持たないメッシュでは `TemporaryReparent`（ダミーロケータ生成・削除）自体をスキップして高速化＆ノード増減を抑止（面・頂点削除後の自動サーフェス復元を含む Maya 2025 実機 4 テスト全 PASS 確認済み）。

- **メモリ（RAM）保持モード（JSON 非保存・SSD/M.2 負担軽減）＆ 2 層の安全ガード**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/core.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/combine_window.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`、`Contents/scripts/siweighteditor_improve/editor/weight_ops.py`、`Contents/scripts/siweighteditor_improve/tools/rig_cleanup_helper.py`
  - 内容：
    - `capture_mesh_skin_payload()` / `export_mesh_skin_memory()` / `load_record_payload()` / `save_record_payload()` / `delete_memory_record()` を実装し、ステップ 1 の「JSON を保存せずメモリ (RAM) に保持する」チェック ON 時はディスク書き込み 0 バイトで高速退避・復元・メモリ同士の Combine を実行可能にした（Maya プロセス内辞書へ保持し、ウィンドウ再起動やモジュール `reload` 後も Maya 終了まで維持。一覧では `修正中 [RAM]` / `復元済 [RAM]` として識別表示）。
    - **安全ガード ①（JSON 未保存時）**：`has_any_disk_json_backup()` により有効なウェイト JSON が 1 件も保存されていない場合はチェックを自動 OFF ＆ 無効化。
    - **安全ガード ②（ウェイト 1 箇所でも調整時）**：`om_bake_skin_weight()`（メインエディタ全ウェイト編集・Remap）および `_apply_vertex_weights_undoable()`（ミラー・コピー・安全バインド・ウェイト無しバインド）から `mark_weights_modified()` を即時通知して開いているウィンドウのチェックを自動 OFF ＆ 無効化。さらに Maya 標準ペイントツール等の外部変更や未保存メッシュに備え、開始直前に `has_mesh_weights_changed_since_json()` で OpenMaya 実値比較（許容誤差 `1e-5`）を行い、1 頂点でも差分があれば自動で JSON 保存へフォールバック（次回 JSON 保存完了時に `clear_weights_modified()` で再有効化）。
    - Maya 2025 実機 4 テスト（ディスク書き込みゼロ検証・メモリ Combine・1 頂点外部変更検知・二重リロード維持）および全 46 ファイルの Maya 2025（Python 3.11.4）/ Maya 2026（Python 3.11.9）/ Maya 2027（Python 3.13.9）構文エラー 0・警告 0 を確認済み。

---

### 13. ポーズモデル修正タブ新設（Aポーズ逆算復元）＆ スライダー高負荷・クラッシュ修正

- **ポーズモデル修正専用パッケージ＆新規タブ（`TAB_VISIBILITY["pose_edit"] = True`）の実装**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/pose_model_edit/`（`__init__.py`、`math_utils.py`、`storage.py`、`core.py`、`pose_edit_tab.py` 新規）、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`、`Contents/scripts/siweighteditor_improve/editor/view_controller.py`
  - 内容：
    - ポージング状態（例：190 フレーム）のままスキニング済みモデルを修正し、基準 Aポーズフレーム（デフォルト `0F`）へ直接逆算復元＆再バインドできる新規タブ **「ポーズモデル修正（Pose Model Edit）」** を専用パッケージ構成で実装。
    - **数理・探索コア（`math_utils.py`）**：
      - 3×3 Jacobi SVD による条件数判定付きハイブリッド逆変換（正常な肘内側 $\sigma_{\min} \in [0.2, 0.5]$ は厳密逆行列 $\mathbf{L}^{-1}$ で拡大クランプせず高精度復元、180°折り畳み特異点のみ Tikhonov 正則化＋拡大率上限クランプ $R_{\max} = 10.0 / \max(\sigma_{\max}, 10^{-3})$ へ自動切替）。
      - float32 ULP 基準の未移動判定（遠方微小メッシュ対応）、UV シーム重複頂点の法線内積→インデックス近接タイブレーク付き空間ハッシュ、および近接対向サーフェス誤吸着防止（法線整合優先＋両面薄板フォールバック）を備えた `PoseSurfaceMatcher` を実装。
    - **保存・バックアップ・追跡（`storage.py`）**：
      - 専用保存ディレクトリ（`siweighteditor_improve_pose_edit`）、RAM 保持（`pose_memory://`）、シーン保存直前の自動退避（`MSceneMessage.kBeforeSave`・モジュールリロード時の二重登録防止付き）、シーン内非表示 0F バックアップグループ（`|_siwe_pose_edit_backup_grp`）、リネーム・親子移動追跡属性（`siwePoseRecordId`・複製による ID 重複検出）、および開始後 Undo を検知する自己同期（`sync_pose_record_with_scene`）を実装。
    - **ハイブリッド逆スキニング・属性復元コア（`core.py`）**：
      - すべての座標・法線・行列・`bindPreMatrix` 読み書きを OpenMaya API 2.0（内部 cm 統一）へ統一し、シーン単位変更（cm / m）による誤差ゼロを実現。
      - パターン A（厳密トポロジ一致）では LBS の厳密逆変換に加え、Dual Quaternion / Weight Blended に対して Maya 標準 `cmds.invertShape`（`ensure_invert_shape_loaded()` で未ロード時のみ `invertShape` プラグインを自動ロード）を実行。
      - パターン B（押し出し・エッジ追加・面削除・同頂点数エッジフリップ）では DAG・Outliner を一切汚さない純粋インメモリ `om2.MFnMeshData` 上で近接サーフェス探索＆重心座標補間＋`maxInfluences` 刈り込み＆合計 1.0 正規化を実行し、DQ / Weight Blended 時は順方向再評価で近似残差を計測・ログ通知。
      - UV・複数マテリアル・カラーセット・ロック法線（`deformUserNormals` ON 時は未修正頂点をバックアップから直送・移動頂点は転置 $\mathbf{L}^T$ 逆変換・新規頂点は解除）・Weight Blended `blendWeights`・`envelope`・ジョイント `liw` ロックを復元し、変更頂点のみのウェイトスムースおよび破棄復元（`discard_pose_edit_and_restore`）に対応。
    - **実機クラッシュ対策・UX 安全性（`pose_edit_tab.py` / `view_controller.py`）**：
      - Maya 2025 の複数 Outliner 環境で `SharedUI.dll TdagOutliner::useThisObject` クラッシュを誘発していた `cmds.flushUndo()` を廃止し、単一 Undo チャンク化・`cmds.selectMode(object=True)`・インメモリ `MFnMeshData` 化・Outliner ロック解除後のバックアップ削除へ改善。
      - ステップ 1「選択メッシュでポーズ修正開始」実行前に、未保存変更がある（または未命名の）シーンでは事前保存を促す確認ダイアログ（`シーンを保存して続行 / 保存せず続行 / キャンセル`）を表示するよう実装。
      - `open_model_edit_window()` で新規にモデル修正ウィンドウを開く際の自動モジュールリロードを追加。
    - **検証結果**：全 50 `.py` ファイルの構文＆禁止語監査 PASS、および **Maya 2025（Python 3.11.4）・Maya 2026（Python 3.11.9）・Maya 2027（Python 3.13.9）** 全 3 バージョンで自動テスト 19 項目（テスト 0〜18）**19 / 19 PASSED**（LBS・DQ パターン A 往復誤差 `4.92e-07`）を確認済み。

- **モデル修正・再バインド後のウェイト調整スライダー高負荷＆クラッシュ（`ACCESS_VIOLATION`）の修正**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/core.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`、`Contents/scripts/siweighteditor_improve/tools/pose_model_edit/storage.py`、`Contents/scripts/siweighteditor_improve/tools/pose_model_edit/pose_edit_tab.py`、`Contents/scripts/siweighteditor_improve/editor/ui_builder.py`、`Contents/scripts/siweighteditor_improve/editor/weight_ops.py`、`Contents/scripts/siweighteditor_improve/editor/view_controller.py`
  - 原因：
    - スライダー 1 刻みごとに `om_bake_skin_weight()` → `mark_weights_modified()` が無条件でリスナーを発火し、`has_any_disk_json_backup()` / `has_any_pose_disk_json()` が保存フォルダ内の全巨大ウェイト JSON ファイルを毎ティック `json.load()` していたため、モデル修正・バインド後に極端に重くなっていた。
    - さらに `weight_input_sld.valueChanged` へのインライン `lambda` 接続とドラッグ中 `refresh_table_view()` での `setFocus()` / `clearFocus()` 連打が重なり、大きくドラッグした際に `QAbstractSlider::setValue` → `PySide::SignalManager` → `python311.dll (_PyObject_MakeTpCall)` で `ACCESS_VIOLATION (0xFFFFFFFF)` クラッシュが発生していた。
  - 修正内容：
    - `mark_weights_modified()` を状態変化時（初回 `False → True`）のみ通知する設計へ変更し、`_notify_weight_modified_listeners()` に破棄済み Qt オブジェクト（`shiboken.isValid`）の自動スキップ＆除去ガードを追加。
    - `_update_memory_only_checkbox_state()` / `_update_pose_memory_only_checkbox_state()` で `is_weights_modified()` が `True` の場合はディスク走査を一切行わず即時無効化するよう変更し、`has_any_disk_json_backup()` / `has_any_pose_disk_json()` も 1 件目の有効ファイル確認で即終了するよう高速化。
    - `weight_input_sld.valueChanged` をインライン `lambda` から名前付きスロット `_on_weight_slider_value_changed(self, _value=None)` へ統合し、`calc_cell_value()` に再入防止ガードを追加。スライダードラッグ中の `refresh_table_view()` はフォーカスを奪わず `viewport().update()` のみで軽量再描画するよう改善（Maya 2025 実機検証：大容量 JSON 5 件配置下で 500 回連続 `mark_weights_modified()` が `0.101 ms`・通知 1 回のみを確認済み）。

---

### 14. ウェイト無しボーン一覧バインド・アウトライナー消失バグ修正・既存 JSON 再利用モード

- **ウェイト無しボーン一覧バインド ＆ スカート足めり込み回避ノード（`tools/unweighted_bone_bind/`）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/unweighted_bone_bind/`（`__init__.py`、`core.py`、`window.py`、`collision_rig.py`、`collision_window.py` 新規）、`Contents/scripts/siweighteditor_improve/tools/model_edit/bind_mirror_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - **ウェイト無しボーン一覧調査＆スカート自動ウェイト（`core.py` / `window.py`）**：`target_meshes=None` でシーン内の全スキニング済みメッシュを走査するため、ジャンパースカート等の一部メッシュだけを選択しても体側にウェイトがある指ボーン（例：`mia_LeftHandThumb1`）等が一覧へ誤混入しないよう保護。親子階層から任意本数・段数のチェーン（例：8 チェーン × 3 段）を自動グループ化し、0F 自動復帰、ボーン線分距離＋方位角クロスフェード（反対側漏れ防止）、最大インフルエンス数制限（既定 `3`）、独立メッシュ／選択頂点のみ保護モード、および選択範囲・対象ボーン限定で飛び値を均す `_apply_safe_weight_hammer()`（既定 ON）を実装。
    - **足めり込み回避ノード次世代構成＆2 カラム UI（`collision_rig.py` / `collision_window.py`）**：左カラム＝対象スカートボーン一覧（チェーン連動チェック・検索・自動検出・ビューポート同期）、右カラム＝足ボーン一覧（左右 2 本必須チェック・自動検出・検索・左右入替）の 2 カラム UI へ刷新。付け根ごとの Null オフセットグループおよびオイラー駆動を廃止し、必要プラグイン（`quatNodes` / `matrixNodes`）自動ロードのうえ `offsetParentMatrix` 上で「太ももベクトルとチェーン外向き方向の内積 → Maya 標準 `smoothStep` 整形 → `axisAngleToQuat` ＋ `composeMatrix(useEulerRotation=False)` 純回転 → `parentMatrix` 両脚合成 → 直列 `blendMatrix`（届かないポーズ専用のガウス RBF 補正登録・削除）→ ピボット維持 `multMatrix`（$T(-p_0) \cdot M \cdot T(+p_0) \cdot M_{\text{origOPM}}$）」を構築。揺れは `rotateX/Y/Z` 専用の加算アニメーションレイヤー（`siwe_skirtSway_animLayer`）へ分離し、解除時は全 DG ノード・揺れレイヤー削除および元 `offsetParentMatrix`（旧オフセットグループ方式の互換解除含む）を厳密復元。

- **アウトライナー上のオブジェクト全非表示バグの根本原因修正**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`
  - 原因：`_suspend_maya_ui_during_batch()` 内で `cmds.outlinerEditor(ed_name, edit=True, lockMainConnection=True)` を呼んだ結果、`mainListConnection` が `lockedList1` に切り替わったまま復元時にも無効な `lockMainConnection=False` や `cmds.refresh(query=True, suspend=True)`（`TypeError: Invalid flag 'query'`）で解除に失敗し、すべてのアウトライナーパネルが `lockedList1` 固定になってシーン内オブジェクトが一切表示されなくなっていた。
  - 修正内容：`_suspend_maya_ui_during_batch()` から `lockMainConnection` 操作および Outliner への `setUpdatesEnabled(False)` を撤廃して選択監視ジョブ停止と `cmds.refresh(suspend=True / False)` のみを正しく行うよう修正し、さらに過去にロックされた状態のアウトライナーが残っていても処理後に `unlockMainConnection=True` ＋ `mainListConnection="worldList"` へ自動修復する `_restore_locked_outliners_if_needed()` を実装。

- **ウェイト値保存スキップ（既存 JSON 再利用）モード ＆ ウィンドウ安定化・試験タブ収録**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/core.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`、`Contents/scripts/siweighteditor_improve/qt.py`、`Contents/scripts/siweighteditor_improve/siweighteditor.py`、`Contents/scripts/siweighteditor_improve/editor/ui_builder.py`、`Contents/scripts/siweighteditor_improve/tools/helper_bone/*`
  - 内容：
    - **既存 JSON 再利用モード（`skip_weight_save_chk`）**：`find_disk_json_for_mesh()` と `has_mesh_weights_changed_since_json()` により、ディスク JSON と現ウェイトが一致するメッシュは保存をスキップして既存 JSON を再利用（未保存またはウェイト変更ありの場合は安全のため自動で JSON 保存）。
    - **ドッキング・`workspaceControl` 安定化**：`embed_widget_in_workspace_control()` を新設し、ドッキング時は Qt 側の二重 `deleteLater()` を抑止して C++ クラッシュを防止、`Dock Enable`（既定 OFF）切替時の再構築手順を安全化。
    - **補助ボーン作成タブ（`tools/helper_bone/`）の新設・初期表示有効化 ＆ 旧試験タブの分離退避（`tools/_deprecated/`）**：
      - 対象：`Contents/scripts/siweighteditor_improve/tools/helper_bone/`（`__init__.py`、`elbow_rig.py`、`helper_bone_tab.py` 新規）、`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
      - **肘補助ボーン自動配置＆簡易 NURBS コントローラー（`elbow_rig.py` / `helper_bone_tab.py`）**：
        - `_LeftShoulder` / `_LeftArm` / `_LeftForeArm`（左右対応）の腕ボーンを自動検出・手動指定でき、0F（A ポーズ）基準で肘の補助ボーン（外側 1 本構成／外側＋内側 2 本構成）と手動微調整用の簡易 NURBS コントローラーを既存キーフレームを壊さずに自動配置。
        - 駆動方式は 2 種類から選択可能：
          - **軽量リニア方式**：`_resolve_mult_dl_node_type()` により Maya 2026 以降は `multDL`、Maya 2025 以前は `multDoubleLinear` を警告なしで自動選択し、`unitConversion` と組み合わせて肘曲げ角度に応じた追従回転・オフセット移動を駆動。
          - **RBF ソルバー方式**：Maya 標準 `poseInterpolator` プラグインを用いて任意フレーム・任意ポーズの追加・削除・形状補正に対応。
        - 「モデル / ボーン修正」セッションとの連動（修正中状態の検知および Step 2 再バインド時の補助ボーン自動取り込み）、既存スキンクラスタへのウェイト 0 インフルエンス追加、および構築済みリグの一覧管理・コントローラー選択・全関連ノードのクリーン解除を実装し、`TAB_VISIBILITY["helper_bone"] = True` として初期表示を有効化。
      - **旧試験タブの分離退避**：今後削除予定の旧試験機能 `joint_inspect`（ジョイント診断 / 調整）と `ref_joint`（リファレンス軸上書き）を `ModelEditWindow`（継承 Mixin・タブ登録・状態変数）および `siweighteditor.py` から分離し、`joint_inspect_tab.py` / `ref_joint_tab.py` / `reference_joint_helper.py` の 3 ファイルを `Contents/scripts/siweighteditor_improve/tools/_deprecated/` へ一時退避。
    - **マルチバージョン検証**：スキップ保存＆アウトライナー修復テスト（6 件）・ウェイト無しボーン＆足めり込み回避テスト（7 件）・補助ボーンテスト（5 件）・全 59 ファイル構文＆禁止語監査を **Maya 2025 / 2026 / 2027** すべてで実行し全 PASS 確認済み。

---

### 15. 多角形・不正ポリゴン一括検出、シンメトリー崩壊チェック ＆ ユーザーによるタブ表示カスタマイズ

- **多角形・不正ポリゴン一括検出機能（ポリゴンカウンター／AriPolygonCounter 参考・非破壊）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/mesh_check_helper.py`（新規）、`Contents/scripts/siweighteditor_improve/tools/model_edit/cleanup_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - `collect_polygon_meshes_from_selection()` で選択メッシュ・コンポーネントに加え、トランスフォームグループ配下の非中間ポリゴンメッシュを自動展開して一括スキャン可能にした。
    - `inspect_mesh_polygons()` において OpenMaya API 2.0（`MItMeshPolygon` / `MItMeshEdge`）と `cmds.polyInfo(nonManifoldEdges=True, nonManifoldVertices=True)` を併用し、**5角形以上の多角形（5角・6角・7角以上の内訳）**・三角形・四角形・凹面・非平面（許容誤差調整可）・ラミナフェース（`isLamina()` と同一頂点集合ハッシュを併用）・非多様体エッジ / 頂点・面積 0 フェース・長さ 0 エッジ・境界エッジを高精度かつ非破壊で一括集計。
    - `cleanup_tab.py` 全体を `QScrollArea` 化し、色分けされたカテゴリ別ワンクリック選択ボタン、**多角形 1 面巡回バー（`◀ 前の多角形` / `次の多角形 ▶`・任意 `viewFit` フォーカス対応）**、およびメッシュ別集計テーブル（行ダブルクリックでメッシュ選択）を追加。

- **シンメトリー崩壊チェック機能（オブジェクト空間 / ワールド空間）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/mesh_check_helper.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/cleanup_tab.py`
  - 内容：
    - `check_mesh_symmetry()` を新設し、空間ハッシュグリッド（$O(N)$ 近傍探索）により **ワールド空間（`MSpace.kWorld`）** または **オブジェクト空間（`MSpace.kObject`）** での X / Y / Z 軸ミラー対称性を高速検証。
    - 許容誤差内の 1 対 1 距離昇順ペアリングに加え、頂点バレンス（`MItMeshVertex.numConnectedEdges()`）によるトポロジ対称性チェック、中心面付近の **中心線ズレ頂点（Seam-Drift）** の分離検出、およびクロス空間診断ヒント（例：オブジェクト空間では対称だがワールド空間で移動・回転・ピボットによりズレている場合の案内）を実装。
    - UI 上に OK / NG サマリーバナー・メッシュ別結果テーブル（行ダブルクリックで崩壊頂点を選択）・「崩壊頂点を選択」「中心線ズレ選択」ボタンを配置。

- **ユーザーによるタブ表示 / 非表示カスタマイズ機能（UI 切替 ＆ 自動保存）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/core.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - `load_model_edit_prefs()` / `save_model_edit_prefs()` に `tab_visibility`（`{タブキー: bool}`）を追加し、ユーザーのタブ表示設定を `model_edit_prefs.json` へ永続保存（起動時・ドッキング切替時に自動復元）。
    - 下部共通バーに **「タブ表示」ボタン**（非表示タブがある場合は `タブ表示 (表示数/総数)` 表記と配色変化で識別）を追加し、上方向へ展開するチェック付きポップアップメニューから各タブの ON / OFF と「すべて表示（既定へ戻す）」を操作可能にした。
    - タブバー見出しの **右クリックメニュー**（`CustomContextMenu`）に対応し、「このタブを非表示（`<タブ名>`）」・全タブチェック一覧・「すべて表示」を直接操作可能にした。
    - 最後の 1 タブを非表示にできない安全ガード（メニュー無効化＋ブロック通知）、現在選択中タブ非表示時の別タブ自動切替、および全タブ非表示状態の破損設定ファイルからの自動回復を実装。

- **マルチバージョン検証結果**
  - ポリゴンカウンター＆シンメトリー崩壊チェック（4 ケース）およびユーザーによるタブ表示カスタマイズ（5 ケース）、ならびに全 65 `.py` ファイルの AST 構文解析＆規約監査を **Maya 2025 / Maya 2026 / Maya 2027** の全 3 バージョンで実行し、全項目 **PASS** を確認済み。

---

### 16. モデル修正の安全性強化（ミラー検知・状態自動復帰・`_old` / `_backups` 管理）・ウィンドウ改善 ＆ おまけ機能（裏面メッシュ作成）

- **`Auto` 復元モードのミラー・頂点番号入替検知と安全ガード**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/core.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`
  - 原因：ミラー等により「頂点数は元と同じだが頂点番号順が左右・部位単位で入れ替わった」メッシュに対し、`Auto` モードが頂点数一致のみを根拠にインデックス優先復元を実行し、左右ボーンのウェイトが逆転・破綻するケースがあった。
  - 修正内容：`_should_use_index_mode_for_auto()` を追加し、`Auto` かつ頂点数一致の場合でも元座標と現在座標の対応ズレ（X 符号反転や頂点番号シャッフル）を自動検査して、入れ替えを検知した場合は自動で **サーフェス重心補間（`surface`）** へ切り替えるよう修正（通常のスカルプト移動では `index` を維持、自動切替時はサマリーへ `Surf(Auto->Surf)` を表示）。

- **シーン開き直し時の「修正中」自動復帰 ＆ 事故防止 JSON 管理（削除廃止・`_old` 移動・`_backups` バックアップ）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/core.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - `register_model_edit_scene_callbacks()`（`MSceneMessage.kAfterOpen` 監視）および `reset_restored_records_to_editing()` を実装し、修正完了後にシーンを開き直した際も復元済み（`restored`）レコードを自動で「修正中（`editing`）」へ戻して一覧を更新するよう改善（一覧更新時に対象メッシュが未バインドだった場合も自動復帰）。
    - 事故防止のため一覧下の **「選択 JSON 削除」ボタンを廃止** し、代わりに **「選択 JSON を `_old` へ移動」ボタン**（`archive_selected_records_to_old()`：`_old` フォルダ自動作成＆退避＋一覧自動更新）を配置。
    - `backup_json_files_to_timestamp_dir()` による **「JSON バックアップ (`_backups`)」ボタン** を追加し、`_backups/YYYYMMDD_HHMMSS/` フォルダを作成して保存フォルダ内の全ウェイト JSON を一括コピー保存できるようにした（同秒重複時は連番付与で非上書き）。

- **ウィンドウタイトル刷新 ＆ 全 7 タブ縦スクロール統一**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`、`Contents/scripts/siweighteditor_improve/tools/pose_model_edit/pose_edit_tab.py`
  - 内容：`ModelEditWindow` の表示タイトルを **「リグ＆モデル ツールボックス - SIWeightEditor Improve」**（英語：`Rig & Model Toolbox - SIWeightEditor Improve`）へ改称し、未対応だった `model_bone` / `pose_edit` タブも `QScrollArea` 化して全 7 タブすべてを縦スクロール対応に統一。

- **おまけ機能：裏面メッシュ作成（UV 維持・内側オフセット）**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/backface_window.py`（新規）、`Contents/scripts/create_backface_mesh.py`（単体起動ラッパー）、`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - 「モデル / ボーン修正」タブ最下部のおまけ機能枠から起動できる `BackfaceMeshWindow`（`qt.SubWindow` 継承・`WindowCloseButtonHint` 明示およびフッター「閉じる」ボタンによるクローズ対応）を追加。
    - 選択メッシュ全体・フェース部分選択の両方に対応し、元メッシュと UV（`map1` 等）を壊さずに複製・不要中間シェイプ整理・法線反転を行い、Maya 標準 `polyMoveVertex`（`localTranslateZ`）方式により `.pnts`（tweak）残存メッシュでも頂点位置が崩れないリアルタイム内側オフセット調整・やり直し削除・ヒストリ焼き込み確定を提供（従来の `import create_backface_mesh; create_backface_mesh.show()` 単体起動とも互換維持）。

- **Maya 2025 実機検証結果**
  - 上記変更に対する Maya 2025（`mayapy.exe`）実機自動テスト計 9 項目（モデル修正安全強化・シーン開き直し・`_old` / `_backups` 4 件 ＋ 裏面メッシュ作成・`.pnts` 回帰・ウィンドウ統合・全 7 タブ縦スクロール 5 件）を実行し、全項目 **PASS** を確認済み。

---

### 17. ポーズモデル修正の安定化・ツールボックス起動画面追加 ＆ メイン画面 `Filter` 機能の不具合修正

- **ポーズモデル修正タブの再バインド OpenGL エラー解消 ＆ RAM 退避時の重複分裂修正**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/pose_model_edit/core.py`、`Contents/scripts/siweighteditor_improve/tools/pose_model_edit/storage.py`、`Contents/scripts/siweighteditor_improve/tools/pose_model_edit/pose_edit_tab.py`
  - 原因：
    - `discard_pose_edit_and_restore()`（修正破棄して元の Aポーズへ戻す）の再バインド処理で元の `bindMethod` を直接 `cmds.skinCluster` へ渡していたため、`Heat Map`（`bindMethod=2`）や `Geodesic Voxel`（`bindMethod=3`）のメッシュで `RuntimeError: Unable to create an offscreen OpenGL buffer.` や重いボクセル計算が発生していた。
    - RAM 保持モード中にシーン保存（`MSceneMessage.kBeforeSave`）が走ってディスク JSON へ自動退避されると、`list_all_pose_records()` が RAM 側とディスク側の同一 `record_id` を両方列挙して一覧が 2 行に分裂し、完了後も退避 JSON 側が `editing` のまま残っていた。
  - 修正内容：
    - `finish_pose_edit_and_restore()` と `discard_pose_edit_and_restore()` の再バインド生成を `_create_skin_cluster_for_restore()`（生成時は軽量な `bindMethod=0` を用い、直後に元の `skinningMethod` / `bindMethod` / `dropoffRate` / `maxInfluences` 等を属性復元する方式）へ統一。
    - `list_all_pose_records()` で RAM 上に同一 `record_id` が存在する場合は退避ディスク JSON の重複列挙を抑止し、修正完了・破棄時のステータス更新で RAM と退避ディスク JSON の双方を同期更新するよう修正。

- **リグ＆モデル ツールボックスの起動画面（`ToolboxStartupSplash`）追加**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/progress_dialog.py`、`Contents/scripts/siweighteditor_improve/editor/view_controller.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - フレームレスのダークカード型ローディング画面 `ToolboxStartupSplash`（タイトル・現在の読み込みステップ・進捗％・プログレスバー・親ウィンドウ中央配置・`ExcludeUserInputEvents` 描画更新・コンテキストマネージャ対応）を新設。
    - `open_model_edit_window()` で新規起動ボタン押下直後（サブモジュール群の `reload` 開始前）に起動画面を即時表示し（既存ウィンドウの前面化時は非表示）、`ModelEditWindow` の全 7 タブ 1 タブずつの段階 UI 構築・ウェイトバックアップ一覧読込・ポーズ修正レコード読込・ジョイント／選択同期の各フェーズを進捗通知して、表示完了時（および例外発生時の `finally`）に自動で閉じるよう組み込み（あわせて `ModelEditLogWindow` 内の重複メソッドも整理）。

- **メインウィンドウ `Filter` 機能および連動ボーン検索の不具合修正**
  - 対象：`Contents/scripts/siweighteditor_improve/editor/view_controller.py`、`Contents/scripts/siweighteditor_improve/editor/ui_builder.py`、`Contents/scripts/siweighteditor_improve/editor/weight_ops.py`
  - 原因：
    - `Focus` OFF 時（コンポーネント選択モード中）の早期リターンガードが、ビューポートの自動選択更新だけでなく `Filter` ボタン押下や `Show` / `Show All` / `Cycle` 等の明示ボタン操作までブロックしていた。
    - `Highlite` ON で同一頂点の別セルをクリックした際や `Update Paused` 中に内部フラグ `hilite_flag = True` が残存し、直後の `Filter` クリックや次の頂点選択を 1 回無効化してボタンの表示状態と実テーブル状態を逆転させていた。
    - `filter=True`（および `Search` 操作）実行時に現在の Maya シーン選択を再取得していたため、`Highlite` 単一セル選択後やジョイント選択中に `Filter` を押すと表示頂点が 1 頂点に潰れる・全消失する・`Show` 絞り込みがリセットされる問題があった。
    - `filter=True` 時の `all_influences` 母集団リセットが `Filter` OFF 時のみに限定されており、また 0 ウェイト除外ループが `filter_weight_dict.items()` のみを走査していたため、複数メッシュ表示時の別メッシュ専属ボーン（未集計キー）や極小の浮動小数点丸め誤差（`1e-16` 等）が除外されなかった。
    - `Keep Bone`（標準 ON）で記憶されたボーン列がセル選択解除後や明示的な `Filter` ON 切替時にも残り続け、0 ウェイト列が隠れないケースがあった。
  - 修正内容：
    - `Focus` OFF ガードおよび `hilite_flag` スキップを自動選択イベント時のみに限定し、さらに `_run_internal_selection()` を導入して実際に選択が変化し自動監視ジョブが稼働中のときのみ 1 回ガード（`evalDeferred` による自動クリア付き）するよう改善。
    - `on_filter_button_clicked()` / `_refresh_column_filter()` を新設し、表示データ保持中の `Filter` 切替および `Search`（入力・`Refine`/`Add` 切替・クリア・`L<>R`・検索ダイアログ反映）では、表示頂点（`pre_current_vtx_dict`）・絞り込み範囲（`pre_show_dict`）・有効列の個別セル選択を維持したまま全ボーン母集団から列フィルタのみ再構築するよう統一。
    - 0 ウェイト判定を `self.all_influences` 全体に対する走査（`filter_weight_dict.get(inf, 0.0) > 1e-12`）へ改め、別メッシュ専属の未集計ボーンと丸め誤差を確実に除外。
    - `Keep Bone` の頂点切替時の列維持はそのまま保ちつつ、明示的に `Filter` ボタンを ON へ切り替えた際およびセル選択を解除した際は 0 ウェイトの記憶ボーンを整理するよう改善し、`precalculate_bake_weights()` でも `node_weight_dict` を常時最新値へ同期。

- **Maya 2025 実機検証結果**
  - Maya 2025（`mayapy.exe`）にて、ポーズモデル修正総合検証テスト（11 項目）、ツールボックス起動画面ライフサイクル＆リロード跨ぎ全 14 段階進捗通知テスト（2 項目）、およびメイン画面 `Filter` 動作・回帰テスト（`Focus` OFF / `hilite_flag` 残存・`Highlite` 単一セル＆ジョイント選択保持・複数メッシュ＆`Show` 絞り込み・`Keep Bone` 連携・`Search` 母集団復帰＆編集後即フィルタの全 6 シナリオ）を実行し、全項目 **PASS** を確認済み。

---

### 18. シンメトリー修正・タブ並び替え／既定配列・状態連動バー ＆ 高精度ウェイトミラーの表裏／中心精度向上

- **シンメトリー崩壊チェックへの「シンメトリー修正機能」追加 ＆ `bool` 引数型エラー解消**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/mesh_check_helper.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/cleanup_tab.py`
  - 原因：検査後の修正を実行する機能が未実装だったほか、`QPushButton.clicked` シグナルの `checked: bool` 引数がそのまま `run_symmetry_check_ui(target_meshes=None)` の第 1 引数へ渡り、`TypeError: 'bool' object is not iterable` が発生していた。
  - 修正内容：
    - `fix_mesh_symmetry()`・`_fix_single_mesh_symmetry_snap()`・`_fix_single_mesh_symmetry_rebuild()`・`collect_selected_vertices_by_mesh()` を実装し、トポロジと UV を維持した鏡像ペア位置スナップ（中心線 `0.0` 揃え／`+ -> -` / `- -> +` / 平均 / 選択頂点のみ対応）および片側から反転再構築（`polyCut` / `polyChipOff` / 反転 / 法線反転 / 中心マージ）＋自動再チェック＋1 回 Undo チャンクを提供。
    - ボタン接続を `lambda _checked=False:` へ改めるとともに `run_symmetry_check_ui()` 冒頭で `isinstance(target_meshes, bool)` ガードを追加し、`TypeError` を根本解消。

- **タブのドラッグ＆ドロップ並べ替え・永続保存・リセット ＆ 既定配列変更**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/core.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - `load_model_edit_prefs()` / `save_model_edit_prefs()` に `tab_order`（順序リスト）を追加し、`self.tabs.setMovable(True)` と `_on_tab_moved()` でユーザーのドラッグ＆ドロップ並び替え結果を `model_edit_prefs.json` へ自動保存するよう実装（`apply_tab_order()`・`reset_user_tab_order()` による既定順リセット対応）。
    - `_default_tab_order` を `model_bone → pose_edit → cleanup → bind_mirror → joint_orient → helper_bone → weight_analyzer` の順に変更し、`TAB_VISIBILITY["weight_analyzer"] = False` として「解析 / 保存ウェイト」タブを既定非表示・最後尾へ変更。

- **「ジョイント修正」タブの 4 状態連動バー ＆「モデル / ボーン修正」相互ジャンプ連携**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/model_edit/joint_edit_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit/model_bone_tab.py`、`Contents/scripts/siweighteditor_improve/tools/model_edit_window.py`
  - 内容：
    - スキニング前の調整とモデル修正セッション中のジョイント調整の両運用を迷わず扱えるよう、`joint_edit_tab.py` 最上部に `_update_joint_session_banner()` を新設し、現在の状態に応じて **バインド中（警告・Step 1 推奨）／修正中（ステップ 2 案内）／未バインド（スキニング前として直接修正可）／待機** の 4 状態をリアルタイム表示。
    - `ModelEditWindow.jump_to_tab_by_key()`（非表示設定だった対象タブの自動再表示付きアクティブ化）を実装し、「ジョイント修正」タブ連動ボタンと「モデル / ボーン修正」タブの `open_joint_edit_tab_but` から相互に行き来できるように統合。

- **高精度ウェイトミラーの表裏密着対応・対称面中心ズレ修正 ＆ 潜在バグ解消**
  - 対象：`Contents/scripts/siweighteditor_improve/tools/weight_mirror_copy_helper.py`
  - 原因：
    - 単一メッシュ内の表裏結合メッシュ（例：ジャケットやスカート等の衣装裏地）に対し、`_make_surface_sampler()` が法線向きを考慮せず `MFnMesh.getClosestPoint()` のみで最寄りポリゴンを選んでいたため、表裏が近い箇所で反対面を拾うリスクがあった。
    - `_compute_mirror_center_from_pairs()` が全左右ボーン中点の算術平均を使っていたため、スケルトン上半身のわずかな傾き（例：0.7〜0.9 mm 程度のズレ）で `center_val` が `0.0` からずれ、厳密対称なメッシュでも反対側探索点が外れて重心補間誤差（最大約 0.089）が発生していた。
    - `build_hybrid_mirror_joint_map()` の中央ボーン判定幅が固定値 `1e-3` だったため、微傾斜リグの中央ボーンが「非中央（未対）」として警告ログに並んでいた。
    - `compute_precision_mirror_weights()` の中央シーム均等化ループが全インフルエンスを走査しながら両側を毎回上書きし、後半ループで前半計算が消えるバグおよび `execute_safe_weight_copy()` の `dst_vtx_map` ショートネームキー未解決があった。
  - 修正内容：
    - `_read_mesh_geometry_and_weights()` でワールド頂点法線を取得し、`_make_surface_sampler()` に反転法線と向きが一致する同側ポリゴン・頂点を空間ハッシュ経由で再探索する判別ロジックを追加（オフセット 0 で表裏が重なるメッシュでも表裏混在ゼロを保証）。
    - `_compute_mirror_center_from_pairs()` を中央値＋スケルトン幅ベースの原点スナップへ改め、単一メッシュ／頂点ミラー時は `_compute_mesh_mirror_center()` によりメッシュ自身の対称中心を優先採用するよう改善。
    - `build_hybrid_mirror_joint_map()` の中央判定幅 `center_eps` をスケルトン対角長に応じた適正幅（`max(0.02, skel_diag * 0.004)`）へ自動調整し、微傾斜リグでも中央ボーンを正しく認識。
    - `compute_precision_mirror_weights()` の中央シーム均等化を `handled` セットによる左右ペア 1 回計算（対称平均）へ修正し、`execute_safe_weight_copy()` の `dst_vtx_map` フルパスキー正規化と `required_infs` 空ガードを追加。

- **Maya 2025 実機検証結果**
  - Maya 2025（`mayapy.exe`）にて、シンメトリー崩壊チェック＆位置スナップ／反転再構築／`bool` ガード（`test_symmetry_fix.py`）、タブ並び替え＆永続保存＆既定配列リセット（`test_tab_reorder.py`）、4 状態連動バー＆相互ジャンプ（`test_joint_session_banner.py`）、および高精度ウェイトミラー（微傾斜リグ＋オフセット 0 表裏結合メッシュ／シーム均等化順非依存／ショートネーム `dst_vtx_map`／X=100 オフセット原点キャラの全 4 項目：`test_weight_mirror_precision.py`）を実行し、全項目 **PASS** を確認済み。

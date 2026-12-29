# Maya 2025〜2027 互換性チェック・修正＆機能拡張リスト

## AIネイティブ開発 (AI-Powered Development)

本フォークは、**最先端AIアシスタント（Antigravity / Gemini / Claude）とのペアプログラミング**により改良されています。

---

`README.md` に記載されている全機能を対象に、**Maya 2025〜2027（Python 3.11〜3.13 / PySide6・Qt6 / Maya 2022+ デフォーマ仕様）** での互換性修正および実務向け機能拡張を実施した一覧です。  
全体を **「第 1 部：オリジナル版からの互換性修正」** と **「第 2 部：Improve 版 機能拡張・改善（6 分野別）」** に整理しています。

## マルチバージョン検証環境

| Maya バージョン | Python   | PySide6 / Qt6 | 構文エラー / 警告 | 主な実機テスト実績 |
| :-------------- | :------- | :------------ | :---------------: | :----------------- |
| **Maya 2025**   | `3.11.4` | `6.5.3`       |     **0 / 0**     | 全 115 ファイル厳格コンパイル・相対インポート監査（552 件・破損 0）・モデル修正・LRA／ミラー・ポーズモデル修正（19 件）・ウェイト無しボーン＆スカート（7 件）・補助ボーン拡張テスト群（全 10 スイート：2 段構造＆3D 二等分線・袖 3 部位・1 軸スケール＆プリセット・編集後同期・外部 JSON 入出力ほか）・`Filter`（6 シナリオ）・高精度ミラー（4 件）・選択頂点一時保存＆貼付（5 件）・作業フェーズ切替＆タブ分割（6 件）・`helpers/` 循環ゼロ検証・クリック削減 UI ＆ `Bone Vis` 拡張テストほか全 PASS |
| **Maya 2026**   | `3.11.9` | `6.5.3`       |     **0 / 0**     | 全 115 ファイル厳格コンパイル・相対インポート監査（552 件・破損 0）・補助ボーン拡張テスト群（全 10 スイート）・ポーズモデル修正（19 件）・スキップ保存＆アウトライナー修復（6 件）・ウェイト無しボーン＆スカート（7 件）・ポリゴン＆シンメトリーチェック・連続ミラージョイント（4 件）ほか全 PASS |
| **Maya 2027**   | `3.13.9` | `6.8.3`       |     **0 / 0**     | 全 115 ファイル厳格コンパイル・相対インポート監査（552 件・破損 0）・補助ボーン拡張テスト群（全 10 スイート）・ポーズモデル修正（19 件）・連続ミラージョイント（4 件）・フォーク元共存起動確認済み |

---

## 目次

- [第 1 部：オリジナル版の Maya 2025〜2027 互換性修正](#第-1-部オリジナル版の-maya-20252027-互換性修正)
- [第 2 部：Improve 版 機能拡張・改善一覧（分野別）](#第-2-部improve-版-機能拡張改善一覧分野別)
  - [1. メイン画面・UI / Undo / Filter / 検索・表示機能](#1-メイン画面ui--undo--filter--検索表示機能)
  - [2. リグ＆モデル ツールボックス全体 UI ＆ 共通基盤](#2-リグモデル-ツールボックス全体-ui--共通基盤)
  - [3. モデル / ボーン修正 ＆ ポーズモデル修正](#3-モデル--ボーン修正--ポーズモデル修正)
  - [4. ジョイント修正 ＆ 補助ボーン](#4-ジョイント修正--補助ボーン)
  - [5. ウェイト作業（バインド / ミラー / コピー / 頂点貼付）](#5-ウェイト作業バインド--ミラー--コピー--頂点貼付)
  - [6. メッシュ / シーンクリーンアップ](#6-メッシュ--シーンクリーンアップ)

---

## 第 1 部：オリジナル版の Maya 2025〜2027 互換性修正

### README 機能別 修正サマリー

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

<details>
<summary>第 1 部：深刻度別の修正詳細（高・中・低）を開く</summary>

#### 深刻度：高（クラッシュ・致命的誤動作）
- **セル右クリックメニューの PySide6 対応**（`editor/weight_ops.py`）：`getattr(copy_menus, 'exec_', None) or getattr(copy_menus, 'exec')` へ変更。
- **スムース設定ウィンドウの型・ホイールエラー修正**（`smooth_setting_editor.py`, `qt.py`）：`tolerance_sld.setValue(int(round(...)))` キャストと `angleDelta().y()` 対応。
- **廃止済み `QApplication.setActiveWindow` 置換**（`editor/weight_ops.py`）：`self.activateWindow()` へ変更。
- **全頂点インフルエンスロック・アンロック修正**（`editor/weight_ops.py`）：`_is_column_selected()` で Maya 2022+ の `columnIntersectsSelection(index)`（1 引数）仕様へ対応し、`unlock_all_rows()` の引数不整合を解消。
- **Mesh Marge with Skinning 修正**（`modeling.py`）：`objects[0].split('|')[-1]` でリネームし、`qt.Callback(self.marge_run)()` で Undo チャンクを有効化。
- **Freeze / Freeze_M の `componentTags` 対応＆シェイプ保護**（`modeling.py`, `freeze.py`）：`cmds.deformer(cls, q=True, components=True)` フォールバック、`listRelatives` `None` ガード、唯一シェイプの保護、ブレンドシェイプ変数ガードを追加。
- **Toggle Mute Skinning 誤動作修正**（`weight.py`）：対象が空のとき `cmds.ls` を呼ばないようガード。
- **Go Maya Import の `.json` 誤読込修正**（`go.py`）：`.ma` のみに絞り込み、空フォルダ・例外保護を追加。
- **Python 3.12+ 向け `imp` 削除対応**（`joint_rule_editor.py`）：未使用 `import imp` を削除し `dict_keys` / `dict_values` を `list` 化。

#### 深刻度：中（条件付きエラー・一部機能の不具合）
- **PySide6 向け `int` 明示キャスト**（`editor/ui_builder.py`, `editor/widgets.py`）：`pre_max_id`、`MyHeaderView.paintSection()`、`sizeHint()` を `int(...)` 化。
- **Simple Weight Copy / Paste・Transfer Weight 整理**（`weight.py`）：不要スペース削除、`self.protect_path` タイポ修正、`xml_name` 未定義対策。
- **Symmetry 機能タイポ修正＆履歴解決改善**（`symmetrize.py`, `weight.py`）：`endswith('_R')` 修正、`cmds.listHistory(dstNode)` 経由の `skinCluster` 取得、空頂点ガード追加。
- **インフルエンス操作・Transfer Weight Multiple 安定化**（`editor/weight_ops.py`, `weight_transfer_multiple.py`）：`skinCluster` 名渡し統一、全削除防止、エッジ／フェース選択対応。
- **ヘッダー右クリック境界チェック**（`editor/view_controller.py`）：`original_selection` の `None` ガード・列範囲・存在チェック追加。
- **ユーティリティバグ修正**（`modeling.py`, `common.py`）：`WeightCopyPaste` クラス名修正、`nodes` 未初期化解消。

#### 深刻度：低（非推奨 API・整理）
- **Qt6 非推奨属性の分岐**（`siweighteditor.py`）：`AA_EnableHighDpiScaling` を `MAYA_VER < 2025` 限定に分離。
- **`TableModel.setData` シグナル修正**（`editor/widgets.py`）：`QModelIndex` 渡しへ変更。
- **UI 属性名重複＆タイポ整理**（`editor/ui_builder.py`, `editor/weight_ops.py`）：`search_add_but` / `clear_selection_but` 分離、`round_digit is not None` 修正。
- **`PackageContents.xml` OS 指定統一**：`<Components OS="win64|macOS|linux">` へ統一。

</details>

---

## 第 2 部：Improve 版 機能拡張・改善一覧（分野別）

### 1. メイン画面・UI / Undo / Filter / 検索・表示機能

| 項目 | 概要 | 主な対象ファイル |
| :--- | :--- | :--- |
| **ウィンドウ制御・1 回起動・配置互換** | Maya 背面潜り込み防止（Qt + Win32 オーナー固定）、起動時チラつき解消、`ApplicationPlugins` 互換＆二重初期化防止、Windows メニュー空サブメニュー自動修復 | `qt.py`, `editor/state.py`, `editor/widgets.py`, `siweighteditor.py`, `userSetup.py`, `startup.py`, `PackageContents.xml` |
| **Undo / スライダー刷新 ＆ 負荷対策** | 1 ドラッグ = 1 Undo、`Add`/`Add%` 基準計算修正、`WeightSlider` 対応、正規化警告抑止、JSON 全件走査の排除とドラッグ中軽量再描画によるクラッシュ解消 | `bake_skin_weight_improve.py`, `editor/*`, `modeling.py`, `weight_transfer_multiple.py` |
| **`Filter` ＆ 列検索 5 不具合修正** | `Focus` OFF 時や `Highlite` 単一セル選択・ジョイント選択・複数メッシュ・`Keep Bone` ON 時の 0 列残存や頂点潰れを解消 | `editor/view_controller.py`, `editor/ui_builder.py`, `editor/weight_ops.py` |
| **初期設定変更・ボタン配置分離** | `0-1` 表示および `Focus` / `Filter` / `Highlite` / `Bone Vis` / `Keep Bone` を初期 ON ＆即時保存、`+View` / `+Win` 分離、`Remap` 上部ガイド・リンク先更新 | `editor/state.py`, `editor/ui_builder.py`, `tools/bone_remap_window.py`, `siweighteditor.py` |
| **ジョイント検索 ＆ ボーンピッカー** | 非モーダル検索窓（`Joints...`、AND / 除外 / 範囲 / 左右フィルタ / 統計 / 厳密 `=`）と `BonePickerWindow`（人型＋実スケルトン 2D 投影・3D 強調） | `editor/widgets.py`, `editor/view_controller.py`, `tools/bone_picker_window.py` |
| **Bone Vis 改良 ＆ 日本語右クリック** | ウェイト 0 選択ボーンのラベル表示（接続線なし）、**ボーン名の表示／非表示切替（オフでウェイト値のみ）**、**ラベル位置切替（ボーンの根元 / 頂点の近く・`text2d` 縦積み重なり防止）**、セル `Shift`/`Ctrl` 右クリック日本語化＆ボーン名／フルパスコピー | `viewport/bone_visualizer.py`, `siwe_bone_visualizer.py`, `editor/view_viewport_sync.py`, `editor/weight_clipboard_ops.py`, `editor/ui_toolbar_builder.py`, `siweighteditor.py` |
| **クリック削減 UI ＆ 安定性バグ修正** | `Delete`/`Backspace` 即 `0.0`・`Ctrl+C/V`・`Ctrl+Shift+C/V`、`PopInputBox` クイック値バー＆`Esc` キャンセル、ヘッダー `Solo Lock` / 列ロック / 反対側選択、`Show Bad` 右クリック一括クリーン、`All\|L\|R\|C` チップ＋インクリメンタルサーチ初期 ON、ロック整合性・頂点ペースト再マップ・`show_bad_rows` 2 重生成・`re_arrangement_but`・`eventFilter`・設定即時保存・`weight_transfer_multiple.py` 参照・可変クラス属性を修正 | `editor/*`, `siweighteditor.py`, `store_skin_weight_om2.py`, `weight_transfer_multiple.py`, `qt.py` |

<details>
<summary>1. メイン画面・UI / Undo / Filter の技術詳細を開く</summary>

- **背面潜り込み＆チラつき防止**：`qt.attach_maya_window_owner()`（`setTransientParent` + Windows `SetWindowLongPtrW(..., GWLP_HWNDPARENT)`）を全ウィンドウへ統一。`_load_saved_dockable_flag()` で起動前判定し `OptionWindow()` を 1 回のみ実行。
- **Windows メニュー空サブメニュー修正（`startup.py`）**：`cmds.menuItem(..., subMenu=True)` の戻り値フルパスを子項目の `parent` へ明示指定し、`_is_menu_ready()` で空サブメニュー検知時に自動再構築。
- **Undo＆スライダー高速化**：`BakeSkinWeightClass.isUndoable()` 修正、ドラッグ中 `ignore_undo=True`＋リリース時確定。`mark_weights_modified()` は初回状態遷移時のみ通知し `has_any_disk_json_backup()` の都度走査を排除。`weight_input_sld.valueChanged` の名前付きスロット `_on_weight_slider_value_changed()` 化により `ACCESS_VIOLATION` クラッシュを解消（500 回連続通知 `0.101 ms`）。
- **正規化警告抑止**：`_set_weights_without_norm_warning()` で `setWeights` 直前のみ `MPlug` 経由（Undo 非汚染）で `normalizeWeights=0` 化。
- **`Filter` 5 不具合修正**：`_run_internal_selection()` と `on_filter_button_clicked()` / `_refresh_column_filter()` を新設し、表示頂点・`Show` 絞り込み・個別セル選択を保ったまま `self.all_influences` 全体に対して `> 1e-12` 判定を実施（Maya 2025 全 6 シナリオ PASS）。
- **初期設定永続化**：`UI_DEFAULTS_VERSION = 2` で初回移行し、ボタン操作ごとに `_save_ui_prefs_now()` で保存。
- **Bone Vis ボーン名非表示 ＆ ラベル位置切替**：`STATE` に `"show_bone_names"` / `"label_position"`（`"bone"` / `"vertex"`）を追加し、`bone_vis_names` / `bone_vis_label_pos` を JSON 永続化。`"vertex"` 時は `MFrameContext.kViewProjMtx` と `getViewportDimensions()` で頂点重心をスクリーン座標へ投影し、`drawManager.text2d` で 18px 間隔に縦積み表示（`Bone Vis` 右クリック＋セル／ヘッダー `Ctrl+右クリック` メニュー共通ヘルパー `_append_bone_vis_name_toggle_action()` で提供）。
- **クリック削減 UI ＆ 主要バグ修正**：`RightClickTableView.shortcutAction` による 1 打鍵編集、`PopInputBox` のクイック値バー（`0` / `.25` / `.5` / `1` / `-5%` / `+5%` / `...`）・`was_canceled`（`Esc`）、`TableModel.setData()` の不正インデックス時 `False` 返却、`_resolve_cell_lock_info()` によるロック前検証、`vertex_paste` の頂点名再マップ、`show_bad_rows()` の `scan_only=True`、`re_arrangement_but` 狭幅安全進行、`eventFilter` フォーカス喪失リセット、`_init_editor_runtime_state()` でのインスタンスコンテナ分離、`weight_transfer_multiple.py` の `editor_state` 参照修正を実施（Maya 2025 `mayapy.exe` ヘッドレステスト全項目 PASS）。

</details>

---

### 2. リグ＆モデル ツールボックス全体 UI ＆ 共通基盤

| 項目 | 概要 | 主な対象ファイル |
| :--- | :--- | :--- |
| **作業フェーズ切替バー ＆ タブ色分け（新設）** | ウィンドウ最上部に **`[すべて]` / `[モデル・リグ修正]` / `[ウェイト作業]`** の切替バーを追加（`_model_edit_prefs.json` 保存）。タブ見出しを **青系（モデル・リグ）**／**緑系（ウェイト作業）** に色分け | `tools/model_edit_window.py`, `tools/model_edit/core.py` |
| **タブ分割 ＆ 既定配列整理（最新）** | 従来の「バインド / ミラー＆コピー」を **`バインド`（`bind_skin`）** と **`ミラー / コピー / 頂点貼付`（`bind_mirror`）** へ分割し、前半＝モデル・リグ 5 タブ、後半＝ウェイト 3 タブ（`weight_analyzer` は既定非表示）へ統一 | `tools/model_edit_window.py`, `tools/model_edit/bind_mirror_tab.py` |
| **起動画面（`ToolboxStartupSplash`）** | 新規起動時にモジュール再読込〜全 8 タブ構築〜記録読込の進捗を表示し完了後に自動クローズ | `tools/model_edit/progress_dialog.py`, `tools/model_edit_window.py`, `editor/view_controller.py` |
| **タブ並び替え・表示/非表示・スクロール** | タブドラッグ＆ドロップ並び替え＋既定順リセット、下部「タブ表示」ボタン＆見出し右クリックメニュー（カテゴリ区切り付き）、最低 1 タブ保護ガード、全タブ縦スクロール統一 | `tools/model_edit/core.py`, `tools/model_edit_window.py` |
| **ウィンドウタイトル ＆ モジュール分割** | 「リグ＆モデル ツールボックス - SIWeightEditor Improve」へ改称。巨大単一ファイルをファサード互換を維持してドメイン分割し、旧試験タブ `tools/_deprecated/` は未使用確認後に削除 | `tools/model_edit_window.py`, `tools/model_edit/*`, `tools/rig_cleanup/*`, `tools/weight_mirror/*`, `editor/*`, `tools/bone_picker_canvas.py` |
| **ドメイン別 3 層 `helpers/` パッケージ新設** | 「何でも屋排除・ビジネスロジック分離・循環インポートゼロ」を基準に 10 モジュール 3 層構成（Layer 0: `math_vector`/`math_matrix`/`naming`/`file_io`、Layer 1: `dag`/`component`/`geometry`、Layer 2: `joint`/`anim_curve`/`skin_weight`）へ共通低レベル処理を集約し、旧 `utils/` を廃止・`common.py` を互換ファサード化 | `helpers/*`, `common.py`, `tools/rig_cleanup/*`, `tools/weight_mirror/*`, `tools/model_edit/*`, `viewport/*` |

<details>
<summary>2. ツールボックス全体 UI の詳細・検証結果を開く</summary>

- **作業フェーズ切替バー ＆ 色分け（`model_edit_window.py`, `core.py`）**：
  - `TAB_PHASE_MAP` により全 8 タブを `model_rig`（青：`QColor(145, 204, 255)`）と `weight`（緑：`QColor(140, 232, 180)`）へ分類。
  - `set_work_phase()` でフィルタ適用し、`_work_phase` を `_model_edit_prefs.json` に永続保存。
  - `jump_to_tab_by_key()` で他フェーズ／非表示状態のタブへ移動する場合は自動でフェーズ切替＋再表示を実施。
  - **Maya 2025 実機検証（`test_ui_phase_bar.py`）**：既定順・青緑色分け・分割ウィジェット所属・3 フェーズ切替・カテゴリメニュー・フェーズ跨ぎジャンプ・設定永続化＆保護ガードの全 6 項目 PASS。
- **起動画面 ＆ タブカスタム**：
  - `load_model_edit_prefs()` / `save_model_edit_prefs()` により `tab_order` と `tab_visibility` を管理（`_on_tab_moved()`・`apply_tab_order()`・`reset_user_tab_order()`）。
- **巨大ファイル分割 ＆ `helpers/` 3 層化（保守性改修）**：
  - 1,000 行超えファイル数を **22 本（最大 3,749 行）→ 11 本（最大 1,671 行）** へ半減（`rig_cleanup/` 7 分割・`weight_mirror/` 4 分割・`model_edit/` コア／検査／タブ分割・`editor/` Mixin 分割・`bone_picker_canvas.py` 分離）。
  - `helpers/` 配下に逆依存（`editor/`・`tools/`・`viewport/` 等への参照）および循環インポートが 0 件であることを AST 検査スクリプトで検証済み（全 106 `.py` ファイル `py_compile` エラー 0 件、Maya 2025 `mayapy.exe` で 24 モジュール 2 連続 `reload` および統合テスト合格）。
  - `cleanup_tab.py` の `run_symmetry_fix_ui` 重複定義および `common.py` の `timer` 重複定義を解消し、参照ゼロの `tools/_deprecated/` を削除。

</details>

---

### 3. モデル / ボーン修正 ＆ ポーズモデル修正

| 項目 | 概要 | 主な対象ファイル |
| :--- | :--- | :--- |
| **モデル / ボーン修正の安全性強化** | フルパスハッシュ付 JSON（同名衝突解消）、`_resolve_target_mesh_for_record()`、メッシュ単位エラー継続、`bindMethod` 引き継ぎ・再バインド検証、0F 回転混入バグ修正、`[キャラ名]_Hips` 確認 | `tools/model_edit/core.py`, `tools/model_edit/model_bone_tab.py` |
| **ミラー後復元安全対策 ＆ JSON 管理** | `Auto` 復元時の左右 X 反転・頂点番号入替検知による自動サーフェス切替、シーン開き直し時の「修正中」自動復帰、削除廃止→`_old` 移動＆`_backups/<日時>` 一括バックアップ | `tools/model_edit/core.py`, `tools/model_edit/model_bone_tab.py` |
| **メッシュ結合 (`Combine`) ＆ おまけ機能** | 修正中メッシュの事前確認ウィンドウ付結合（親・順序・Set・UV 維持＋頂点マージ＋リセット＋`_Combine` JSON 統合）、シンメトリ自動設定、UV 維持裏面メッシュ作成ウィンドウ（`BackfaceMeshWindow` / `create_backface_mesh.py`） | `tools/model_edit/combine_window.py`, `tools/model_edit/backface_window.py`, `create_backface_mesh.py` |
| **進捗ダイアログ・アウトライナー修復・省ディスク** | 処理進捗ダイアログ、`_suspend_maya_ui_during_batch()` の `lockedList1` 消失バグ修正＆`worldList` 自動修復、RAM 保持モード＆既存 JSON 再利用モード（変更検知 2 層安全ガード付） | `tools/model_edit/progress_dialog.py`, `tools/model_edit/model_bone_tab.py`, `tools/model_edit/core.py` |
| **ポーズモデル修正（専用タブ新設）** | ポーズ状態（例：190F）のまま頂点・トポロジを修正し A ポーズ（0F）へハイブリッド逆算復元（LBS SVD / `invertShape` / 純メモリ近接サーフェス補間）。OpenGL / `bindMethod=2,3` 回避・RAM 重複抑止・未保存シーン確認・破棄復元・修正後自動モデル修正連携対応 | `tools/pose_model_edit/*`, `editor/view_controller.py` |
| **モデル修正 × 補助ボーン連携（新設）** | 補助ボーン導入後のモデル／ボーン修正完了時に、再バインド前の補助リグ自動追従・再バインド後の補助ウェイト JSON 同期を実行。未導入メッシュ（手・ブラウス等）への不要な補助ジョイント混入も既定 OFF で防止 | `tools/model_edit/model_bone_tab.py`, `tools/model_edit/model_bone_restore_ops.py`, `tools/model_edit/restore_core.py`, `tools/helper_bone/weight_backup.py` |

<details>
<summary>3. モデル / ボーン修正・ポーズモデル修正の詳細・検証結果を開く</summary>

- **モデル / ボーン修正の主要関数（`core.py`, `model_bone_tab.py`）**：`_should_use_index_mode_for_auto()`、`_inspect_skeleton_rotation_state()`、`_is_hips_named_joint()`、`reset_restored_records_to_editing()`、`archive_json_files_to_old()`、`backup_json_files_to_timestamp_dir()`、`combine_meshes_preserving_info()`、`capture_mesh_skin_payload()`、`has_mesh_weights_changed_since_json()`、`_restore_locked_outliners_if_needed()`。
- **ポーズモデル修正（`tools/pose_model_edit/`）**：
  - `math_utils.py`：3×3 Jacobi SVD 条件数切替逆変換＋`PoseSurfaceMatcher`。
  - `storage.py`：`siwePoseRecordId` 追跡・`MSceneMessage.kBeforeSave` RAM 退避・`list_all_pose_records()` 同一 ID 重複表示抑止。
  - `core.py`：`_create_skin_cluster_for_restore()` による `bindMethod=0` 生成＋元パラメータ復元で `Heat Map` / `Geodesic Voxel` のオフスクリーン OpenGL エラーを解消。Maya 2025 / 2026 / 2027 全 19 項目テスト PASS（LBS・DQ 往復誤差 `4.92e-07`）。

</details>

---

### 4. ジョイント修正 ＆ 補助ボーン

| 項目 | 概要 | 主な対象ファイル |
| :--- | :--- | :--- |
| **4 状態連動バー ＆ モデル修正連携（新設）** | ジョイント修正タブ上部に **バインド中／修正中／未バインド／待機** の 4 状態を自動判定表示し、「モデル / ボーン修正」タブと相互にワンクリック移動可能（非表示・別フェーズ時も自動復元） | `tools/model_edit/joint_edit_tab.py`, `tools/model_edit/model_bone_tab.py`, `tools/model_edit_window.py` |
| **Radius ＆ LRA リアルタイム修正・Freeze** | ビューポート選択追従 Radius スライダー、LRA リアルタイム回転（`-180° ～ +180°`・クイック角度・1 ドラッグ 1 Undo・子ボーン不動）、`Freeze Transformations`（`Rotate` / `Joint orient` 選択式・子ボーン不動） | `tools/rig_cleanup_helper.py`, `tools/model_edit/joint_edit_tab.py` |
| **ミラージョイント（単体 / 子階層連続切替）** | 既定は選択ボーンのみ（子非複製・既存反対側キー保存＆再書込）。`mj_children_chk` ON で子孫階層を親 → 子順で連続作成・更新（分岐子・キー保護、1 回 Undo） | `tools/rig_cleanup_helper.py`, `tools/model_edit/joint_edit_tab.py` |
| **選択ボーン回転 XYZ フリーズ** | 現在回転を `jointOrient` へ焼き込み 0F=0 化（選択ボーン＋全子ボーンの全キー・タンジェントを退避＆そのまま書き戻し） | `tools/rig_cleanup_helper.py`, `tools/model_edit/joint_edit_tab.py` |
| **補助ボーン（`helper_bone`）** | 0F 基準で 2 段構造（Base + Helper）／従来 1 段の肘補助ジョイント（外側 / 内側 / 下側 / カフス）＋`rig101` 由来 NURBS コントローラーを 3 ステップ構築。3D 任意軸クォータニオン二等分線回転、均等／押し出し 1 軸スケール、選択頂点登録＆左右ミラー、外側／内側ウェイト強さ目安プリセット、編集後自動同期、構成・手動調整値の外部 JSON 書き出し／読み込みに対応 | `tools/helper_bone/*` |

<details>
<summary>4. ジョイント修正・補助ボーンの詳細・検証結果を開く</summary>

- **状態連動バー（`_update_joint_session_banner`）**：バインド中のジョイント選択時は警告＋「モデル / ボーン修正へ移動（Step 1）」、修正中（解除済み）なら「ステップ 2（復元）へ戻る」、未バインドなら「そのまま修正可」を表示。
- **LRA ＆ ミラージョイント（`rig_cleanup_helper.py`）**：`capture_joint_local_axis_snapshot()` / `apply_joint_local_axis_delta()`、`freeze_joint_transformations_keeping_children()`、`mirror_selected_joints_only(..., include_children=...)`（Maya 2025 / 2026 / 2027 全 4 ケース PASS）。
- **補助ボーン（`tools/helper_bone/`）**：
  - `_resolve_mult_dl_node_type()` により Maya 2026 以降は `multDL` へ自動切替し警告ゼロで構築・解除。
  - 2 段構造の Linear 駆動を `angleBetween.axis` → `axisAngleToQuat` → `composeMatrix` による 3D 任意軸クォータニオン二等分線回転へ刷新（ピボットずれ 0・ねじり分離・前腕親モード対応）。
  - 袖用 4 役割（`outer` / `inner` / `lower` / `cuff`）、役割別選択頂点登録、ステップ 1/2/3 各段階の左右ミラー、均等／押し出し 1 軸スケール切替（`scale_mode`）、外側・内側ウェイト強さ目安プリセット（控えめ／標準強め）、スケルトン変更後ワンクリック同期（`sync_elbow_helpers_after_bone_edit()`）を追加。
  - `rig_json_io.py` により、構成・駆動設定・Base/コントローラー手動 TRS・カスタム属性（`autoEnable` / `rotFollowRatio` / `pushOutAmount` / `scaleBoost`）・役割別登録頂点マップを `_helper_bone_rigs/*.json` へ書き出し／再構築可能（Maya 2025 / 2026 / 2027 全 10 スイート PASS）。

</details>

---

### 5. ウェイト作業（バインド / ミラー / コピー / 頂点貼付）

| 項目 | 概要 | 主な対象ファイル |
| :--- | :--- | :--- |
| **`バインド` タブ（`bind_skin`・分離独立）** | 選択ジョイントの安全バインド（3 モード・既存ウェイト維持）、ウェイト無しメッシュ一覧バインド（非表示除外・親子巻き込み防止）、ウェイト無しボーン一覧バインド＆足めり込み回避ノード設定 | `tools/model_edit/bind_mirror_tab.py`, `tools/rig_cleanup_helper.py`, `tools/unweighted_bind_window.py`, `tools/unweighted_bone_bind/*` |
| **`ミラー / コピー / 頂点貼付` タブ（`bind_mirror`）** | 高精度スキンウェイトミラー、安全ウェイトコピー、および **選択頂点のウェイト一時保存＆ジョイント変換貼り付け（新設）** を搭載 | `tools/model_edit/bind_mirror_tab.py`, `tools/weight_mirror_copy_helper.py` |
| **選択頂点ウェイト一時保存 ＆ 貼付（新設）** | **「頂点選択 → 一時保存 → 貼り付け先頂点選択 → 貼り付け実行」** だけで、複数ボーン（例：`mia_LeftHandIndex1`〜`4`＋`mia_LeftHand`）を貼り付け先頂点位置＆階層構造から自動変換（例：`mia_LeftHandMiddle1`〜`4`、左右 `L↔R`、別キャラ接頭辞）＆ボーン座標位置合わせ転写 | `tools/weight_mirror_copy_helper.py`, `tools/model_edit/bind_mirror_tab.py` |
| **高精度ウェイトミラーの表裏・中心精度強化** | 単一メッシュ内の表裏結合メッシュ対応（法線向き考慮のサーフェス探索）、リグ微傾斜に強い中央値＋メッシュ対称中心採用、対角長に応じた中央ボーン判定幅、中央シーム均等化のボーン順非依存化、コピーキー正規化 | `tools/weight_mirror_copy_helper.py` |

<details>
<summary>5. ウェイト作業の技術詳細・検証結果を開く</summary>

- **選択頂点のウェイト一時保存 ＆ ジョイント変換貼り付け（`weight_mirror_copy_helper.py`, `bind_mirror_tab.py`）**：
  - `capture_selected_vertex_weights_clipboard()` で選択頂点（エッジ／フェース選択の展開含む）の使用ボーン（`> DUST_EPS` のみ抽出）・ウェイト配列・頂点座標・ボーン親子チェーン構造を保存。
  - `auto_resolve_clipboard_joint_map()` / `infer_joint_remap_from_anchor()` により、貼り付け先頂点群を貫通するスケルトンボーン線分との距離およびチェーン構造を評価して対応ボーン群を自動特定（左右別側・別キャラ接頭辞 `mia_` にも対応）。
  - `_warp_source_positions_to_target()` が元／先ボーンの正規直交基底・ボーン長比率でコピー元頂点座標をフィットさせ、`paste_vertex_weights_clipboard()` が近傍補間・平均一括・選択順 1 対 1 で適用（`wt=0` 不足ボーン自動追加・1 回 Undo 対応、UI に折りたたみ式の手動変換テーブルも併設）。
  - **Maya 2025 実機検証（`test_vertex_weight_clipboard.py`）**：4 連指ボーン（`mia_LeftHandIndex1..4`＋`mia_LeftHand` → `mia_LeftHandMiddle1..4`・ボーン未選択自動判定）・Undo 復元・左右別指＋自動追加・`mia_ -> yuki_` 別キャラ接頭辞・1 頂点一括貼付・UI 実ボタン連携の全 5 項目 PASS。
- **高精度ウェイトミラー精度強化（`weight_mirror_copy_helper.py`）**：
  - `_make_surface_sampler()` に頂点・ポリゴン法線向き判別＋遅延空間ハッシュによる同側再探索を追加。`_compute_mirror_center_from_pairs()` / `_compute_mesh_mirror_center()` / `build_hybrid_mirror_joint_map()` / `compute_precision_mirror_weights()`（`handled` セット化）を改善し、**Maya 2025 実機検証（`test_weight_mirror_precision.py`）** の 4 項目（オフセット 0 表裏結合＋微傾斜リグで誤差 `0.00e+00`、シーム順非依存、ショートネームコピー、X=100 キャラ）全 PASS。
- **ウェイト無しボーン一覧 ＆ 足めり込み回避（`tools/unweighted_bone_bind/`）**：
  - 全スキニング済みメッシュ走査、スカート自動ウェイト（最大インフルエンス 3・`_apply_safe_weight_hammer()`）、`offsetParentMatrix`＋`smoothStep`＋`parentMatrix` 両脚合成＋任意ガウス RBF 補正＋揺れ別アニメーションレイヤー構成、2 カラム UI（Maya 2025〜2027 全 7 件テスト PASS）。

</details>

---

### 6. メッシュ / シーンクリーンアップ

| 項目 | 概要 | 主な対象ファイル |
| :--- | :--- | :--- |
| **多角形・不正ポリゴン一括検出** | OpenMaya API 2.0 ＋ `polyInfo` で 5角以上（5/6/7角以上内訳）・凹面・非平面・ラミナ・非多様体・面積 0・長さ 0・境界エッジを色分け集計＆選択・1 面ずつ巡回確認 | `tools/model_edit/mesh_check_helper.py`, `tools/model_edit/cleanup_tab.py` |
| **シンメトリー崩壊チェック ＆ 修正機能** | Object / World 空間の高速ミラー照合、崩壊／中心線ズレ選択、クロス空間診断ヒント、トポロジ維持スナップ＆片側反転再構築修正（`bool` 引数 `TypeError` 解消含む） | `tools/model_edit/mesh_check_helper.py`, `tools/model_edit/cleanup_tab.py` |
| **シーン・ジオメトリ整理** | 不正ジオメトリ検出・修正、未使用中間シェイプ・孤立 `bindPose`・未知ノード整理 | `tools/rig_cleanup_helper.py`, `tools/model_edit/cleanup_tab.py` |

<details>
<summary>6. メッシュ / シーンクリーンアップの技術詳細・検証結果を開く</summary>

- **多角形検出（`inspect_mesh_polygons`）**：グループ自動展開（`collect_polygon_meshes_from_selection()`）と `◀ 前の多角形` / `次の多角形 ▶`（任意 `viewFit`）に対応。
- **シンメトリーチェック＆修正（`check_mesh_symmetry`, `fix_mesh_symmetry`）**：
  - バレンス＋空間ハッシュ探索に加え、`_fix_single_mesh_symmetry_snap()`（鏡像ペア位置スナップ＋中心線 `0.0` 揃え／選択頂点限定対応）および `_fix_single_mesh_symmetry_rebuild()`（`polyCut` / `polyChipOff` / 反転 / 法線反転 / 中心マージ＋自動再チェック＋1 回 Undo）を実装。
  - ボタン接続の `lambda _checked=False:` 化と `isinstance(target_meshes, bool)` ガードにより `run_symmetry_check_ui()` の `TypeError: 'bool' object is not iterable` を解消（Maya 2025 `test_symmetry_fix.py` 全項目 PASS）。

</details>

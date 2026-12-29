# SIWeightEditor Improve ファイルマップ（全 Python モジュール一覧）

本ドキュメントは、配布パッケージ内に含まれる **全 Python（`.py`）ファイル** の役割を端的にまとめたガイドです。  
構造の理解・カスタマイズ・不具合調査の入口として活用してください。

> [!NOTE]
> このドキュメントは AI アシスタントによって生成された技術解説です。

> 関連ドキュメント：[MAYA2025_FIX_LIST.md](MAYA2025_FIX_LIST.md)（修正履歴） ／ [TECHNICAL_GUIDE.md](TECHNICAL_GUIDE.md)（PySide6・ウェイト保存・逆算計算の解説）

---

## 1. 全体アーキテクチャ図

```mermaid
flowchart TD
    BOOT["起動層<br/>siweighteditor_loader.py / userSetup.py / startup.py"] --> MAIN["メインエディタ<br/>siweighteditor.py + editor/"]
    BOOT --> PLUG["Maya プラグイン<br/>bake_skin_weight_improve.py / siwe_bone_visualizer.py"]
    MAIN --> VP["ビューポート表示<br/>viewport/"]
    MAIN --> TB["リグ＆モデル ツールボックス<br/>tools/model_edit_window.py"]
    MAIN --> WIN["単体ウィンドウ群<br/>bone_remap / bone_picker / unweighted_bind"]
    TB --> ME["モデル修正・クリーンアップ<br/>tools/model_edit/"]
    TB --> PME["ポーズモデル修正<br/>tools/pose_model_edit/"]
    TB --> HB["補助ボーン<br/>tools/helper_bone/"]
    TB --> WM["ミラー・コピー・頂点貼付<br/>tools/weight_mirror/"]
    TB --> UBB["未割り当てボーン・スカート回避<br/>tools/unweighted_bone_bind/"]
    TB --> RW["解析・保存ウェイト<br/>tools/reference_weight/"]
    TB --> RC["リグ整理ヘルパー<br/>tools/rig_cleanup/"]
    MAIN --> CORE["共通基盤<br/>qt.py / lang.py / store_skin_weight_om2.py"]
    ME --> HELP["3層共通ヘルパー<br/>helpers/"]
    PME --> HELP
    HB --> HELP
    WM --> HELP
    RC --> HELP
```

---

## 2. 起動フローと主要データの流れ

```mermaid
sequenceDiagram
    participant M as Maya 起動
    participant U as userSetup.py / loader
    participant S as startup.py
    participant E as siweighteditor.py
    participant P as bake_skin_weight_improve.py
    M->>U: プラグイン / スクリプト読込
    U->>S: メニュー「SiWeightEditor Improve」登録
    S->>E: メインウィンドウ起動
    E->>P: 高速ウェイト書込プラグインをロード
    E-->>M: テーブル編集・Bone Vis・ツールボックスを利用可能
```

---

## 3. 目的別・早見表（どこを見ればよいか）

| やりたいこと・調べたいこと                         | 主に見るファイル                                                                                    |
| :------------------------------------------------- | :-------------------------------------------------------------------------------------------------- |
| Maya のメニュー登録や起動を変更したい              | `Contents/scripts/siweighteditor_improve/startup.py`, `userSetup.py`                                |
| PySide6 / PySide2 互換や Undo・ウィンドウ挙動      | `Contents/scripts/siweighteditor_improve/qt.py`                                                     |
| メイン画面のボタン配置・テーブル操作・スライダー   | `editor/ui_builder.py`, `editor/ui_toolbar_builder.py`, `editor/widgets.py`, `editor/weight_ops.py` |
| `Bone Vis` の透視描画・ラベル位置・ボーン名切替    | `Contents/plug-ins/siwe_bone_visualizer.py`, `viewport/bone_visualizer.py`                          |
| モデル修正（JSON / RAM / 再利用・結合・0F 座標）   | `tools/model_edit/model_bone_*.py`, `storage.py`, `restore_core.py`, `vertex_pos_ref.py`            |
| ポーズモデル修正の逆算ロジック・2 パス処理         | `tools/pose_model_edit/math_utils.py`, `core.py`, `storage.py`, `pose_edit_tab.py`                  |
| 補助ボーン 3 ステップ構築・JSON 入出力・`rig101` コントローラー | `tools/helper_bone/elbow_rig.py`, `rig_json_io.py`, `wire_controllers.py`, `weight_backup.py`, `helper_bone_tab.py` |
| 高精度ミラー・選択頂点の変換貼り付け               | `tools/weight_mirror/mirror_copy_ops.py`, `vertex_clipboard.py`, `skeleton_remap.py`                |
| タブの順番・表示 / 非表示の既定設定                | `tools/model_edit/window_tabs.py`, `tools/model_edit_window.py`                                     |
| 数学・行列・命名・JSON などの低レベル処理          | `helpers/`                                                                                          |

---

## 4. `helpers/` 3 層依存図（循環インポートゼロ）

低レベル処理は「何に対する処理か」で 3 層に分離され、**上層から下層への一方向** で依存します。

```mermaid
flowchart LR
    L2["Layer 2: Maya 複合処理<br/>anim_curve.py / joint.py / skin_weight.py"] --> L1["Layer 1: Maya 基本・形状<br/>dag.py / component.py / geometry.py"]
    L1 --> L0["Layer 0: 純粋データ・数学<br/>file_io.py / math_vector.py / math_matrix.py / naming.py"]
```

---

## 5. 全 Python ファイル役割一覧

パスは `SIWeightEditor-master_improve/` を基準としています。

### 5-1. 起動・Maya プラグイン・ルートスクリプト（5 本）

| ファイル                                        | 役割（端的な説明）                                                                             |
| :---------------------------------------------- | :--------------------------------------------------------------------------------------------- |
| `siweighteditor_loader.py`                      | `plug-ins` フォルダから本プラグインを読み込んで起動するランチャー。                            |
| `Contents/plug-ins/bake_skin_weight_improve.py` | OpenMaya API 2.0 でウェイトを一括書込する Maya コマンドプラグイン（正規化警告抑止付き）。      |
| `Contents/plug-ins/siwe_bone_visualizer.py`     | 選択頂点の影響ボーンとウェイトを Viewport 2.0 に X-Ray 描画するプラグイン（`Bone Vis` 本体）。 |
| `Contents/scripts/create_backface_mesh.py`      | 裏面メッシュ作成ウィンドウを単体で開くためのラッパー。                                         |
| `Contents/scripts/userSetup.py`                 | Maya 起動時にメニュー登録を行う初期化スクリプト（二重実行ガード付き）。                        |

### 5-2. コアモジュール `Contents/scripts/siweighteditor_improve/`（18 本）

| ファイル                      | 役割（端的な説明）                                                                                |
| :---------------------------- | :------------------------------------------------------------------------------------------------ |
| `__init__.py`                 | パッケージ初期化ファイル。                                                                        |
| `common.py`                   | 計測タイマー・ラップカウンタ・メッシュ探索などの共通ユーティリティ。                              |
| `freeze.py`                   | デフォーマやブレンドシェイプを保護しながらヒストリをベイク整理する処理。                          |
| `go.py`                       | 選択メッシュの簡易エクスポート / インポート補助。                                                 |
| `joint_rule_editor.py`        | ジョイント表示・整理ルール編集用のサブウィンドウ。                                                |
| `lang.py`                     | OS 表示言語を自動判定し、日本語 / 英語テキストを切り替えるヘルパー。                              |
| `maya_version.py`             | 実行中 Maya のバージョン番号を取得する定数モジュール。                                            |
| `modeling.py`                 | ソフトエッジ設定・フェース抽出などの簡易モデリング処理。                                          |
| `prof.py`                     | 関数の実行時間計測・プロファイリング補助。                                                        |
| `qt.py`                       | `PySide6` / `PySide2` / `PySide` 互換層、背面化防止、`workspaceControl` 埋め込み、Undo ラッパー。 |
| `siweighteditor.py`           | メインウィンドウのエントリポイント（ファサード・起動／終了管理）。                                |
| `smooth_setting_editor.py`    | ウェイトスムース適用率などを調整する設定サブウィンドウ（`SS`）。                                  |
| `startup.py`                  | Maya メインメニューへの項目登録・削除・自動修復処理。                                             |
| `store_skin_weight.py`        | 旧 OpenMaya API 1.0 ベースのウェイト取得モジュール（互換用）。                                    |
| `store_skin_weight_om2.py`    | OpenMaya API 2.0 ベースで選択頂点・エッジ・フェースのウェイトを高速取得するモジュール。           |
| `symmetrize.py`               | メッシュ反転コピーを使ったウェイト対称化補助。                                                    |
| `weight.py`                   | 一時ファイル経由のシンプルウェイトコピー / ペースト（インデックス / 座標）。                      |
| `weight_transfer_multiple.py` | 複数メッシュ間のウェイト転写ウィンドウ（`Transfer Weight Multiple`）。                            |

### 5-3. メインエディタ本体 `.../siweighteditor_improve/editor/`（12 本）

| ファイル                  | 役割（端的な説明）                                                                 |
| :------------------------ | :--------------------------------------------------------------------------------- |
| `__init__.py`             | メインエディタ内部サブパッケージ定義。                                             |
| `state.py`                | 定数・共有状態・デバッグログ・プラグインロード・ウィンドウ位置補助。               |
| `ui_builder.py`           | メイン画面レイアウト構築と動的ボタン再配置（Mixin）。                              |
| `ui_toolbar_builder.py`   | ツールバー（`+View` / `+Win` / 検索・フィルタ等）の構築（Mixin）。                 |
| `view_controller.py`      | データ読込・テーブル更新・選択連動の統合制御（Mixin）。                            |
| `view_search_filter.py`   | ボーン名検索・`All/L/R/C` サイドフィルタ・`Keep Bone`・巻き込み絞り込み（Mixin）。 |
| `view_viewport_sync.py`   | ビューポート選択同期・ボーンヘッダー右クリック操作（Mixin）。                      |
| `weight_bake_ops.py`      | スライダー移動プレビューと確定時のウェイト焼き込み計算（Mixin）。                  |
| `weight_clipboard_ops.py` | セル／頂点ウェイトのコピー＆ペースト処理（Mixin）。                                |
| `weight_lock_ops.py`      | セルロック・列ロック・`Solo Lock`・全解除処理（Mixin）。                           |
| `weight_ops.py`           | ウェイト値の直接入力・正規化・丸め・不良頂点修正の統合処理（Mixin）。              |
| `widgets.py`              | 右クリック入力小窓（`PopInputBox`）・テーブル・モデル等のカスタム Qt 部品群。      |

### 5-4. ビューポート視覚化 `.../siweighteditor_improve/viewport/`（3 本）

| ファイル                  | 役割（端的な説明）                                                                  |
| :------------------------ | :---------------------------------------------------------------------------------- |
| `__init__.py`             | ビューポート視覚化サブパッケージ定義。                                              |
| `bone_visualizer.py`      | `Bone Vis` のデータ構築・プラグイン連携（ラベル位置・ボーン名・子ボーン表示制御）。 |
| `joint_display_helper.py` | `Joint Hilite`・`Used Joints`・`Remap` 先の強調表示制御。                           |

### 5-5. 共通ヘルパー 3 層 `.../siweighteditor_improve/helpers/`（11 本）

| ファイル         |   層    | 役割（端的な説明）                                           |
| :--------------- | :-----: | :----------------------------------------------------------- |
| `__init__.py`    |    -    | ヘルパーパッケージ定義。                                     |
| `file_io.py`     | Layer 0 | 安全な JSON ファイル名生成・読み書き・退避移動。             |
| `math_vector.py` | Layer 0 | 3D ベクトル演算・距離計算・数値丸め・補間。                  |
| `math_matrix.py` | Layer 0 | 4x4 行列積・転置・Euler 変換・直交化。                       |
| `naming.py`      | Layer 0 | 短縮名・左右判定・反対側ボーン名解決・自然順ソート。         |
| `dag.py`         | Layer 1 | DAG 階層解決・可視性判定・スキンクラスタ取得。               |
| `component.py`   | Layer 1 | コンポーネント変換・頂点インデックス解析。                   |
| `geometry.py`    | Layer 1 | 三角形重心座標・最近傍補間・非平面判定。                     |
| `anim_curve.py`  | Layer 2 | `animCurve` 解決とキーフレーム退避・復元。                   |
| `joint.py`       | Layer 2 | ジョイント検査・子ノード退避復元・骨格収集。                 |
| `skin_weight.py` | Layer 2 | ウェイト正規化・補間合成・インフルエンス追加・警告抑止書込。 |

### 5-6. ツールボックス共通・単体ウィンドウ `.../siweighteditor_improve/tools/`（8 本）

| ファイル                       | 役割（端的な説明）                                                            |
| :----------------------------- | :---------------------------------------------------------------------------- |
| `__init__.py`                  | ツール群サブパッケージ定義。                                                  |
| `bone_picker_canvas.py`        | ボーンピッカー用の人型・ハンド図柄および実スケルトン 2D 投影描画。            |
| `bone_picker_window.py`        | 図柄からボーンを選択・検索追加・ハイライトする専用ウィンドウ。                |
| `bone_remap_window.py`         | 選択頂点のウェイトを別ボーンへリアルタイム付け替えするウィンドウ（`Remap`）。 |
| `model_edit_window.py`         | リグ＆モデル ツールボックスのメインウィンドウ（全タブ統合ファサード）。       |
| `rig_cleanup_helper.py`        | `tools/rig_cleanup/` 群をまとめて公開するファサード。                         |
| `unweighted_bind_window.py`    | ウェイト無しメッシュの一覧表示・一括バインド専用ウィンドウ。                  |
| `weight_mirror_copy_helper.py` | `tools/weight_mirror/` 群をまとめて公開するファサード。                       |

### 5-7. モデル / ボーン修正・クリーンアップ `.../tools/model_edit/`（21 本）

ツールボックスの主要タブ構成図：

```mermaid
flowchart LR
    T1["モデル / ボーン修正"] --> T2["ポーズモデル修正"]
    T2 --> T3["クリーンアップ"]
    T3 --> T4["ジョイント修正"]
    T4 --> T5["補助ボーン"]
    T5 --> T6["0F 頂点チェック / 裏面作成"]
    T6 --> T7["バインド"]
    T7 --> T8["ミラー / コピー / 頂点貼付"]
```

| ファイル                    | 役割（端的な説明）                                                           |
| :-------------------------- | :--------------------------------------------------------------------------- |
| `__init__.py`               | モデル修正サブパッケージ定義。                                               |
| `window_tabs.py`            | ログウィンドウ・タブ表示/非表示・ドラッグ並び替え・作業フェーズ切替管理。    |
| `progress_dialog.py`        | 処理進捗ダイアログおよびツールボックス起動画面（スプラッシュ）。             |
| `core.py`                   | `storage.py` / `restore_core.py` / `combine_core.py` をまとめるファサード。  |
| `storage.py`                | モデル修正用の JSON / RAM 保持・既存 JSON 再利用・設定・退避・コールバック。 |
| `restore_core.py`           | ウェイト退避・フリーズ解除・再バインド・サーフェス補間復元処理。             |
| `combine_core.py`           | 修正中メッシュの Combine 結合とウェイト統合 JSON 作成処理。                  |
| `combine_window.py`         | 結合対象と生成名の事前プレビューを行う専用ウィンドウ。                       |
| `model_bone_tab.py`         | 「モデル / ボーン修正」タブの UI と強調ボタン制御。                          |
| `model_bone_ops.py`         | 修正開始・骨格検査・0F 座標取得を含むバッチ処理（Mixin）。                   |
| `model_bone_restore_ops.py` | 修正完了・選択適用・`_old` 移動・`_backups` 保存操作（Mixin）。              |
| `vertex_pos_ref.py`         | 0F（A/T ポーズ）頂点ワールド座標 JSON の保存・照合・修復処理。               |
| `vtx_check_backface_tab.py` | 「0F 頂点チェック / 裏面作成」タブの UI（Mixin）。                           |
| `backface_window.py`        | UV 維持・内側オフセット付き裏面メッシュ作成専用ウィンドウ。                  |
| `joint_edit_tab.py`         | 「ジョイント修正」タブ（状態連動バー・Radius・LRA・ミラー・回転フリーズ）。  |
| `bind_mirror_tab.py`        | 「バインド」および「ミラー / コピー / 頂点貼付」タブの UI。                  |
| `cleanup_tab.py`            | 「メッシュ / シーンクリーンアップ」タブの UI。                               |
| `mesh_check_helper.py`      | `mesh_inspect` / `symmetry_check` / `symmetry_fix` をまとめるファサード。    |
| `mesh_inspect.py`           | 多角形（N-gon）・三角形・非平面・非多様体などのポリゴン品質診断。            |
| `symmetry_check.py`         | 空間ハッシュによるシンメトリー崩壊診断。                                     |
| `symmetry_fix.py`           | シンメトリー位置スナップ・片側反転再構築による修正処理。                     |

### 5-8. ポーズモデル修正 `.../tools/pose_model_edit/`（5 本）

| ファイル           | 役割（端的な説明）                                                            |
| :----------------- | :---------------------------------------------------------------------------- |
| `__init__.py`      | ポーズモデル修正サブパッケージ定義。                                          |
| `math_utils.py`    | 条件数切替 3x3 逆行列（Tikhonov）・法線逆変換・空間ハッシュ・近接探索。       |
| `storage.py`       | アトミック JSON / RAM 保存、非表示 0F バックアップ、`siwePoseRecordId` 管理。 |
| `core.py`          | 2 パス一括開始・2 パス逆算復元・`invertShape` 連携・破棄復元コア。            |
| `pose_edit_tab.py` | 「ポーズモデル修正」タブ UI（複数メッシュ対応・自動モデル修正連携）。         |

### 5-9. 補助ボーン `.../tools/helper_bone/`（6 本）

| ファイル              | 役割（端的な説明）                                                                                                        |
| :-------------------- | :------------------------------------------------------------------------------------------------------------------------ |
| `__init__.py`         | 補助ボーンサブパッケージ定義。                                                                                            |
| `wire_controllers.py` | `rig101wireControllers.mel` 由来 18 形状の NURBS コントローラー生成。                                                     |
| `weight_backup.py`    | 専用フォルダ `_helper_bone_weights/` での導入前・補助込み二重 JSON 管理およびモデル編集後同期。                           |
| `rig_json_io.py`      | 補助ボーンの構成・駆動パラメータ・手動調整値（TRS / カスタム属性）・役割別登録頂点マップの外部 JSON 書き出し／読み込み。  |
| `elbow_rig.py`        | 2 段／1 段肘補助ジョイント配置、3D 任意軸二等分線 Linear / RBF 駆動、1 軸スケール、編集後同期、初期ウェイト適用・安全解除。 |
| `helper_bone_tab.py`  | 「補助ボーン」タブ UI（3 ステップ構築・左右ミラー・頂点登録・強さ目安プリセット・外部 JSON 入出力・フェーズ別ロック）。   |

### 5-10. 解析 / 保存ウェイト `.../tools/reference_weight/`（5 本）

| ファイル                  | 役割（端的な説明）                                                   |
| :------------------------ | :------------------------------------------------------------------- |
| `__init__.py`             | リファレンスウェイト解析サブパッケージ定義。                         |
| `storage.py`              | リファレンスウェイト＆ボーン構造 JSON の書出・読込・フォルダ管理。   |
| `analyzer.py`             | 保存ウェイトと現在モデルの比較解析・最適ウェイト提案計算。           |
| `skeleton_builder.py`     | リファレンス JSON からの補助ボーン付きスケルトン構築・自動フィット。 |
| `reference_weight_tab.py` | 「解析 / 保存ウェイト」タブ UI（既定非表示）。                       |

### 5-11. リグ・ジョイント整理 `.../tools/rig_cleanup/`（8 本）

| ファイル             | 役割（端的な説明）                                                |
| :------------------- | :---------------------------------------------------------------- |
| `__init__.py`        | リグ整理ヘルパーパッケージ定義。                                  |
| `joint_common.py`    | ジョイント検証・正規化・回転フリーズ・行列計算の共通基盤。        |
| `joint_orient.py`    | `Joint Orient` / LRA 調整・ミラー配置・ローカル軸操作。           |
| `keyframe_backup.py` | 回転アニメーションカーブの退避・復元および回転フリーズ。          |
| `pose_backup.py`     | ジョイントのポーズ JSON 退避・復元とキー保全。                    |
| `scene_clean.py`     | 未使用中間シェイプ・孤立 `bindPose`・未知ノードのクリーンアップ。 |
| `skin_bind.py`       | 対称ウェイト自動バインド・未ウェイトメッシュバインド補助。        |
| `unweighted_bind.py` | 未ウェイトメッシュ検出・ジョイント階層取得・一括バインド処理。    |

### 5-12. ウェイト無しボーン・スカート回避 `.../tools/unweighted_bone_bind/`（5 本）

| ファイル              | 役割（端的な説明）                                                               |
| :-------------------- | :------------------------------------------------------------------------------- |
| `__init__.py`         | 未割り当てボーン・スカート回避パッケージ定義。                                   |
| `core.py`             | ウェイト無しボーンのチェーン解析とスカート自動ウェイト計算コア。                 |
| `window.py`           | 未割り当てボーン一覧表示・一括ウェイト割り当てウィンドウ。                       |
| `collision_rig.py`    | `offsetParentMatrix`＋`smoothStep`＋RBF 補正による足めり込み回避リグ構築・解除。 |
| `collision_window.py` | 対象スカートボーンと太ももボーンを選ぶ 2 カラム設定ウィンドウ。                  |

### 5-13. 高精度ミラー・コピー・クリップボード `.../tools/weight_mirror/`（5 本）

| ファイル              | 役割（端的な説明）                                                 |
| :-------------------- | :----------------------------------------------------------------- |
| `__init__.py`         | ミラー＆コピーサブパッケージ定義。                                 |
| `surface_sampler.py`  | 法線考慮のサーフェス最近傍・重心座標補間とウェイト読み書き基盤。   |
| `mirror_copy_ops.py`  | 安全・高精度スキンウェイトミラーおよびメッシュ間コピー処理。       |
| `skeleton_remap.py`   | スケルトングラフ解析とボーン自動対応推論（指・左右・接頭辞変換）。 |
| `vertex_clipboard.py` | 選択頂点ウェイトの一時保存と座標変換貼り付け処理。                 |

---

> **保守のヒント**：本ファイルに新しい `.py` ファイルを追加・削除した際は、同フォルダの [README.md](../README.md) や [TECHNICAL_GUIDE.md](TECHNICAL_GUIDE.md) とあわせて一覧を更新してください。

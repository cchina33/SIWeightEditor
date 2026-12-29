# SIWeightEditor Improve 技術解説（AI作成）

> [!NOTE]
> このドキュメントは AI アシスタントによって生成された技術解説です。実装コードの最新状態（Maya 2025 / PySide6 対応・OpenMaya API 2.0・ポーズモデル修正ハイブリッド逆スキニング・各種 JSON 保護）に基づいてまとめています。

本ドキュメントでは、`SIWeightEditor Improve` プラグインで採用している **PySide6（Qt）互換設計**、**スキンウェイトの取得・保存・保護の仕組み**、および **ポーズモデル修正の逆算計算（ハイブリッド逆スキニング）** について分かりやすく解説します。

---

## 1. 全体構成と設計方針

プラグイン本体の Python パッケージは `Contents/scripts/siweighteditor_improve/` 配下に配置されています。主なモジュール構成は以下のとおりです。

```mermaid
flowchart TD
    UI["UI 層 (qt.py / editor/ / tools/*_tab.py)"] --> CORE["機能コア層 (store_skin_weight_om2.py / tools/*/core.py)"]
    CORE --> STORE["保存・バックアップ層 (tools/*/storage.py / weight_backup.py / vertex_pos_ref.py)"]
    CORE --> MATH["数値計算・探索層 (pose_model_edit/math_utils.py)"]
    UI --> HELP["共通ヘルパー層 (helpers/)"]
    CORE --> HELP
    STORE --> HELP
```

- **共通ヘルパー分離（`helpers/`）**：「何に対する処理か（ドメイン・データ型）」でファイルを分割し、循環インポートを防ぎつつ再利用性を高めています。
- **OpenMaya API 2.0（`om2` / `oma2`）の積極活用**：MEL / `cmds` ベースの頂点ループ処理を避け、頂点座標・法線・スキンウェイト・行列の読み書きを C++ に近い速度と精度（内部 cm 単位・倍精度）で処理します。
- **安全な Undo と描画保護**：フレーム一時移動や補助ノード作成時に Undo 履歴やキーフレームが汚れないよう、`suspend_undo()` や `autoKeyframe` の一時停止を組み合わせています。

---

## 2. PySide6（Qt）互換層と UI 設計

実装ファイル：`Contents/scripts/siweighteditor_improve/qt.py`

### バージョン自動切替（PySide6 / PySide2 / PySide）

Maya 2025 以降では Qt 6 系の **PySide6** が標準搭載されています。`qt.py` は `maya_version.MAYA_VER` を参照して自動でインポート元を切り替えます。

| Maya バージョン | 使用される Qt バインディング | ポインタ変換ライブラリ |
| :--- | :--- | :--- |
| Maya 2025 以降 | `PySide6`（QtWidgets / QtGui / QtCore） | `shiboken6` |
| Maya 2017 〜 2024 | `PySide2`（QtWidgets / QtGui / QtCore） | `shiboken2` |
| Maya 2016 以前 | `PySide`（QtGui / QtCore） | `shiboken` |

各画面モジュールは `from .qt import *` を通してウィジェットを扱うため、コード側でバージョン分岐を乱立させずに複数バージョンの Maya へ対応できます。

### Maya 本体ウィンドウとのオーナー関係（背面化防止）

非ドッキングウィンドウがクリック時に Maya 本体の後ろへ潜ってしまう現象を防ぐため、`attach_maya_window_owner()` で次の 2 段階の紐付けを行っています。

1. **Qt レベル**：`windowHandle().setTransientParent(maya_window_handle)` を設定します。
2. **Windows OS レベル**：`ctypes` 経由で Win32 API（`SetWindowLongPtrW` / `GWLP_HWNDPARENT`）を呼び出し、Maya の HWND（ウィンドウハンドル）をオーナーとして登録します。

`MainWindow` / `SubWindow` / `DockWindow` の `showEvent` から自動的に呼び出されます。

### `workspaceControl` へのドッキング埋め込み

Maya 標準の `workspaceControl` へウィンドウを埋め込む際は、`MQtUtil.addWidgetToMayaLayout()` を使用しています。このとき以下の 2 点が重要です。

- **`Qt.WA_DeleteOnClose` を `False` にする**：破棄管理を Maya の `workspaceControl` 側に委ね、C++ オブジェクトの二重解放（クラッシュ原因）を防ぎます。
- **`Qt.Window` フラグを外して `Qt.Widget` にする**：`QMainWindow` のまま埋め込むと独立ウィンドウとして 2 窓に分裂してしまうため、子ウィジェットとして扱わせます。

### Undo チャンク管理と `Callback` ラッパー

UI 操作から `cmds` を複数回呼ぶと、`Ctrl+Z` 1 回で処理前の状態へ戻せなくなります。そのため `qt.py` に 3 つの仕組みを用意しています。

- **`undo_chunk(chunk_name)`**：`cmds.undoInfo(openChunk=True)` / `closeChunk=True` を `with` 文で開閉し、例外時でもチャンクが閉じ忘れられないようにします。
- **`suspend_undo()`**：元の `stateWithoutFlush`（Undo 有効状態）を退避・復元しながら一時的に Undo 記録を停止します（基準フレームへの一時移動など、ユーザー操作履歴に入れたくない処理で使用）。
- **`Callback` クラス**：Qt の `clicked` などのシグナルへ渡すラッパーで、呼び出し全体を自動的に単一の Undo チャンク（`SIWE_<関数名>`）にまとめます。

---

## 3. ウェイト取得・保存・保護の仕組み

用途ごとにデータの性質とリスクが異なるため、保存方式と保存フォルダを明確に分けています。

### OpenMaya API 2.0 による高速ウェイト取得

実装ファイル：`Contents/scripts/siweighteditor_improve/store_skin_weight_om2.py`

- `om2.MGlobal.getActiveSelectionList()` と `om2.MItSelectionList` で選択中のオブジェクト・グループ・頂点・エッジ・フェースを解析します。
- エッジ選択時は `om2.MItMeshEdge`、フェース選択時は `om2.MItMeshPolygon` を用いて構成頂点 ID 配列へ変換します。
- `oma2.MFnSkinCluster.getWeights()` を通して対象メッシュのウェイト値を配列で一括取得し、中間オブジェクト（`ShapeOrig` など `isIntermediateObject == True` のシェイプ）を除外して可視シェイプだけを扱います。

### 保存データの分類と保存場所

保存先はすべて `MAYA_APP_DIR/Scripting_Files/` 配下に作成されます。

| 機能 | 保存フォルダ / キー | ファイル名・形式 | 特徴・安全機構 |
| :--- | :--- | :--- | :--- |
| **モデル / ボーン修正** | `siweighteditor_improve_model_edit/` または `memory://...` | `<メッシュ名>[__<ハッシュ>].json`（疎形式ウェイト＋メタ情報） | ディスク JSON / 高速 RAM 保持 / 既存 JSON 再利用の 3 モードに対応 |
| **0F 頂点座標参照** | `siweighteditor_improve_model_edit/_vtx_pos_refs/` | `<メッシュ名>[__<ハッシュ>].json`（ワールド座標配列） | A/T ポーズ（0F）の頂点座標を保持し、ウェイト消失・崩れを照合・修復 |
| **補助ボーン専用ウェイト** | `siweighteditor_improve_model_edit/_helper_bone_weights/` | `<stem>__base.json` / `<stem>__helper.json` | 導入前ベースライン（上書き禁止で保護）と補助込みスナップショットを分離 |
| **ポーズモデル修正** | `siweighteditor_improve_pose_edit/` または `pose_memory://...` | `<メッシュ名>__pose_<ハッシュ>.json` | UTF-8 ＋アトミック保存、`kBeforeSave` 自動退避、シーン内非表示 0F バックアップ併用 |

※ `_vtx_pos_refs/` および `_helper_bone_weights/` はサブフォルダに隔離されているため、「モデル / ボーン修正」タブのトップレベル JSON 一覧へ混入しません。

### モデル / ボーン修正の 3 モード（`tools/model_edit/storage.py`）

1. **通常 JSON 保存モード**：全頂点ウェイトをディスク JSON へ記録します。シーンを閉じても復元できます。
2. **メモリ（RAM）保持モード**：プロセス内辞書（`sys._siwe_model_edit_memory_records`）に保持し、SSD 書き込みを省いて高速化します。初回未保存時やウェイト変更検知時は、安全のため自動でディスク JSON 保存へ切り替わります。
3. **既存 JSON 再利用モード**：ディスク上の既存 JSON と現在のウェイト値が一致している場合だけ保存をスキップし、不一致や未保存なら自動で JSON 保存へフォールバックします。

### ポーズモデル修正のアトミック保存と自動退避（`tools/pose_model_edit/storage.py`）

ポーズモデル修正では、保存途中のクラッシュ等で JSON ファイルが破損するのを防ぐため **アトミック書き込み（原子的置換）** を採用しています。

1. 同じフォルダ内に一時ファイル（`<元ファイル名>.<ランダムID>.tmp`）を UTF-8 で書き出します。
2. 書き込みが正常終了してから `os.replace(tmp_path, file_path)` で本番ファイルへ一気に置き換えます。
3. `finally` 節で残存一時ファイルを掃除します。

さらに `memory_only` 使用中であっても、Maya のシーン保存直前コールバック（`MSceneMessage.kBeforeSave`）で「ポーズ修正中（`editing`）」の RAM レコードを自動でディスク JSON へ退避します。また、各メッシュには追跡用の隠し属性 `siwePoseRecordId` を一時付与し、リネームや親子階層の移動後も対象を見失わない設計になっています（完了・破棄時に削除）。

### 補助ボーン専用の 2 種類 JSON 保護（`tools/helper_bone/weight_backup.py`）

補助ジョイントを追加・削除・やり直ししても導入前のウェイトを壊さないよう、2 種類の JSON を独立管理します。

- **`__base.json`（導入前ベースライン）**：ステップ 3 のインフルエンス追加**直前**に 1 度だけ保存します。既に存在する場合は上書きしないため、手順をやり直しても元のウェイトが失われません。万が一すでに補助ジョイントが入っていた場合も、`exclude_joints` で除外した上で合計 `1.0` に正規化して退避します。
- **`__helper.json`（補助ジョイント込み）**：初期ウェイト適用後や手動保存ボタン押下時に保存・更新します。

保存データには微小値（`1e-6` 以下）を省いた **疎形式（`weights_sparse`: `[[ジョイント番号, ウェイト], ...]`）** を使い、ファイル容量を抑えています。

---

## 4. ポーズモデル修正の逆算計算（ハイブリッド逆スキニング）

実装ファイル：
- 数値計算・空間探索：`Contents/scripts/siweighteditor_improve/tools/pose_model_edit/math_utils.py`
- 処理制御・適用：`Contents/scripts/siweighteditor_improve/tools/pose_model_edit/core.py`

ポージング状態（例：50F や 190F）でスカルプトやエッジ追加を行ったメッシュを、A/T ポーズ（基準フレーム：0F）へ戻して再バインドするための計算フローです。

### 全体フロー（2 パス一括処理）

複数メッシュを同時選択した際に親グループのアニメーション等で座標がズレないよう、開始・完了の両方を **フレーム移動を最小化する 2 パス構造** で処理しています。

```mermaid
flowchart LR
    S1["開始パス1: ポーズフレームで全メッシュの頂点・法線・ウェイト・ボーン行列を採取"] --> S2["開始パス2: 基準フレーム(0F)へ1回移動し、0F座標・ボーン行列・非表示バックアップを取得"]
    S2 --> S3["開始パス3: ポーズフレームへ復帰し、記録保存を先に済ませてから固定・解除"]
    S3 --> E["ユーザーがポーズ状態で自由修正 (頂点移動 / トポロジ変更)"]
    E --> F1["完了パス1: 各 pose_frame で逆算計算のみ実行 (plan 辞書を作成)"]
    F1 --> F2["完了パス2: 基準フレーム(0F)へ1回移動し、座標適用・法線復元・再バインド・ウェイト書込"]
```

開始時は **「記録保存を完了してからヒストリ削除（アンバインド）」** の順序を守っているため、万が一ディスク書き込みが失敗しても元のスキンクラスタを壊さず、孤児バックアップや一時属性をロールバック削除します。

### 1. 各ボーンの相対 3x3 行列と合成線形行列 $L_{\text{skin}}$

Maya のワールド変換行列は **行ベクトル表現**（$p' = p \cdot M$）です。各インフルエンス（ジョイント） $i$ の基準フレーム（0F）ワールド行列を $W_{\text{base}, i}$、ポーズフレームのワールド行列を $W_{\text{pose}, i}$ とすると、相対変換行列は次の式になります。

$$M_{\text{rel}, i} = W_{\text{base}, i}^{-1} \cdot W_{\text{pose}, i}$$

この $M_{\text{rel}, i}$ の左上 $3 \times 3$ 線形部分（回転・スケール・シアー成分）を $R_i$ とし、ある頂点のウェイト $w_i$ で線形ブレンド（LBS：Linear Blend Skinning）した合成線形行列を $L_{\text{skin}}$ として計算します。

$$L_{\text{skin}} = \sum_i w_i \, R_i$$

この行列 $L_{\text{skin}}$ が、**「0F 空間での微小な変位 $\Delta p_{\text{base}}$ が、ポーズ空間でどんな変位 $\Delta p_{\text{pose}}$ として現れるか」** を近似します。

$$\Delta p_{\text{pose}} \approx \Delta p_{\text{base}} \cdot L_{\text{skin}}$$

### 2. 条件数切替による安全な逆行列（Tikhonov 正則化）

単純に逆行列 $L_{\text{skin}}^{-1}$ を掛けると、肘や肩を深く折り曲げたときのようにボーン同士が打ち消し合って **行列が潰れ（特異行列に近い悪条件）**、小さな頂点移動が何十倍・何百倍ものスパイク（爆発）に増幅されてしまいます。

これを防ぐため、`math_utils.py` の `invert_skin_linear_mat3()` では次の手順で逆行列を切り替えます。

1. $L_{\text{skin}} L_{\text{skin}}^T$ の固有値をヤコビ法で求め、特異値 $\sigma_{\max} \ge \sigma_{\text{mid}} \ge \sigma_{\min}$ を算出します。
2. 条件数 $\kappa = \sigma_{\max} / \max(\sigma_{\min}, 10^{-12})$ を調べます。
   - **良条件（$\sigma_{\max} > 10^{-8}$ かつ $\kappa \le 50$ かつ $\sigma_{\min} \ge 0.05\,\sigma_{\max}$）**：厳密逆行列 $L_{\text{skin}}^{-1}$ を使用します。
   - **悪条件（潰れかけている関節部など）**：**Tikhonov 正則化擬似逆行列**（減衰付き最小二乗逆行列）へ自動で切り替えます。

$$L_{\text{pinv}} = L_{\text{skin}}^T \left( L_{\text{skin}} L_{\text{skin}}^T + \lambda^2 I \right)^{-1}, \qquad \lambda = 0.05 \cdot \max(\sigma_{\max}, 10^{-3})$$

3. さらに `transform_pose_offset_to_base()` では、逆変換後のオフセット長さが過剰に膨張した場合、最大増幅率（`10.0 / max(sigma_max, 1e-3)`）でクランプしてスパイクを抑え込みます。最後に全頂点が有限値（非 `NaN` / 非 `Inf`）であることを検証します。

### 3. パターン A（トポロジ不変）とパターン B（トポロジ変更）

`prepare_pose_inverse_restore()` は頂点数とポリゴン接続（`poly_counts` / `poly_connects`）を比較し、2 つの経路を自動で選びます。

#### パターン A：トポロジ不変（頂点移動・スカルプトのみ）
- 未移動しきい値 $\varepsilon$（float32 誤差とバウンディングボックス対角長に基づく動的しきい値）以下の頂点は、**開始時の 0F 座標をそのまま採用**して数値誤差の蓄積を防ぎます。
- 移動した頂点について：
  - **Classic Linear（LBS）**：$\Delta p_{\text{base}} = \Delta p_{\text{pose}} \cdot L_{\text{skin}}^{-1}$（悪条件時は Tikhonov）を元の 0F 座標へ加算します。
  - **Dual Quaternion / Weight Blended**：Maya 標準プラグインの `cmds.invertShape` を一時メッシュ上で試行し、成功した場合はより厳密な逆算座標を採用します（失敗時は行列逆変換へフォールバック）。
- スキンウェイトおよび Weight Blended の `blendWeights` は元の値をそのまま保持します。

#### パターン B：トポロジ変更（エッジ追加・押し出し・面削除など）
- 元ポーズメッシュの形状を、シーン（Outliner / DAG）を汚さない **インメモリ `MFnMeshData`** として再構築します。
- 各頂点について次の 2 段階で対応付けます。
  1. **`SpatialVertexHash`（3D 空間ハッシュ）**：未移動しきい値以内で一致する既存頂点があれば、**0F 座標とウェイトをそのまま保護**します。UV シーム等の重複頂点がある場合は、法線内積 → 元頂点インデックスの近接順で選びます。
  2. **`PoseSurfaceMatcher`（サーフェス最近傍＋法線整合探索）**：新規・移動頂点については `MMeshIntersector.getClosestPoint()` で最近傍三角形を求め、法線向きが逆転している場合（肘の内側や薄い衣装の反対面への誤吸着の疑い）は、法線方向のレイ交差＋3D ボクセルグリッドから複数候補を評価して表向きの最適三角形を選びます（両面薄板等で候補が無い場合のみ最短距離へフォールバック）。
- 選ばれた三角形の重心座標 $(w_a, w_b, w_c)$ を使い、ウェイト・`blendWeights`・基準 0F 座標 $c_{\text{base}}$ を補間し、サーフェスからのオフセット $\Delta p_{\text{pose}} = p_{\text{cur}} - c_{\text{pose}}$ を $L_{\text{skin}}^{-1}$（または Tikhonov）で逆変換して合算します。
- DQ / Weight Blended のパターン B 時は、全メッシュ適用後にポーズフレームで順方向再評価を行い、最大残差としきい値超過頂点数を計測してログへ記録します。

### 4. ロック法線（ユーザー法線）の逆変換

`deformUserNormals` が有効なメッシュでは、0F 頂点更新後にロック法線を次のように復元・逆変換します。

- **未移動頂点（パターン A）**：開始時に退避した非表示 0F バックアップ複製のロック法線をそのまま復元します。
- **移動頂点**：位置の線形変換 $p_{\text{pose}} = p_{\text{base}} \cdot L$ に対する転置逆変換を用い、正規化して設定します。

$$n_{\text{base}} = \mathrm{normalize}\!\left(n_{\text{pose}} \cdot L_{\text{skin}}^T\right)$$

- **パターン B の新規頂点**：元のロック法線が存在しないため法線ロックを解除し、自動再計算に委ねます。

### 5. 再バインド時の最適化と整合チェック

ウェイト復元用の `skinCluster` を再生成する `_create_skin_cluster_for_restore()` では、直後に全頂点ウェイトを上書きするため、生成時は軽量な `bindMethod=0`（Closest Distance）を指定して Heat Map / Geodesic Voxel 計算によるフリーズやエラーを回避し、生成完了後に元の `skinningMethod` / `bindMethod` / `maintainMaxInfluences` / `maxInfluences` / `dropoffRate` / `normalizeWeights` / `envelope` / `deformUserNormals` およびジョイントごとの `liw`（ウェイトロック）を復元します。

---

## 5. 関連ファイル対応表

| 役割 | ファイルパス（`Contents/scripts/siweighteditor_improve/` 基準） |
| :--- | :--- |
| PySide6 / PySide2 / PySide 互換・Undo 制御 | `qt.py` |
| OpenMaya API 2.0 ウェイト取得 | `store_skin_weight_om2.py` |
| モデル / ボーン修正の保存・RAM・再利用 | `tools/model_edit/storage.py` |
| 0F 基準頂点座標の保存・照合・修復 | `tools/model_edit/vertex_pos_ref.py` |
| 補助ボーン専用の 2 種類 JSON 保護 | `tools/helper_bone/weight_backup.py` |
| ポーズモデル修正の保存・コールバック・バックアップ | `tools/pose_model_edit/storage.py` |
| ポーズモデル修正の逆算数学・空間ハッシュ | `tools/pose_model_edit/math_utils.py` |
| ポーズモデル修正の開始・完了・破棄コア | `tools/pose_model_edit/core.py` |
| ポーズモデル修正タブ UI・自動モデル修正連携 | `tools/pose_model_edit/pose_edit_tab.py` |

---

## 6. 運用上の注意点

- ポーズモデル修正はジオメトリ固定・ヒストリ削除・再バインドを伴うため、**開始前に必ず Maya シーンを保存**してください（未保存時は確認ダイアログが表示されます）。
- ポーズモデル修正の **完了 / 破棄直後の Undo** は非推奨です。元の 0F 状態へ戻したい場合は、一覧の「修正を破棄して元の Aポーズへ戻す」ボタンを使用してください。
- 0F でミラー等の仕上げ作業を続けて行う場合は、ポーズモデル修正タブのステップ 2 にある **「完了後に開始フレームへ移動し、『モデル / ボーン修正』の修正開始を自動実行」** を ON にするとスムーズに連携できます。

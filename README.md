# SIWeightEditor Improve (Maya 2025+ 対応・拡張版フォーク)

> [!NOTE]
> 本リポジトリは [ShikouYamaue/SIWeightEditor](https://github.com/ShikouYamaue/SIWeightEditor) をベースに、**Maya 2025〜2027（Python 3.11〜3.13 / PySide6・Qt6 / Viewport 2.0 / Maya 2022+ デフォーマ仕様）** での動作対応および機能拡張を行ったフォーク版（**SIWeightEditor Improve**）です。
> パッケージ名・プラグイン名・メニュー項目を分離（`siweighteditor_improve` / `bake_skin_weight_improve.py`）しているため、オリジナル版と共存できます。

### 主な改修・追加機能（Improve 版）

- **Maya 2025〜2027 / Python 3.11〜3.13 互換性対応**：PySide6（Qt6）廃止 API・型チェック厳格化・Maya 2022+ `componentTags` 仕様などへの対応を実施（Maya 2025 / 2026 / 2027 にて全スクリプト構文＆警告ゼロ検証済み）。詳細は [MAYA2025_FIX_LIST.md](MAYA2025_FIX_LIST.md) を参照してください。
- **Undo 機能・スライダー調整の大幅強化**：
  - スライダードラッグを「移動中ライブプレビュー（Undo 履歴非登録）＋リリース時 1 回確定」へ刷新し、1 ドラッグ = 1 Undo を安定化（変化なし時は履歴を積まず、ドラッグ中の Undo チャンク開きっぱなしも防止）。
  - `Add` / `Add%` モードをドラッグ開始基準の計算へ修正（`Add%` の指数暴走・リリース時二重適用・振り切り復帰時の劣化を解消）、バークリック／矢印キーでの単発更新およびスピンボックス連続確定を安定化。
  - Undo 時の `node_weight_dict` 破壊バグ・ウィンドウ閉鎖後の Undo/Redo エラー・`Focus` OFF 時の表示未更新・選択時 `addAttr` による Undo 履歴汚染・`hilite_vertices` での Undo 無効化リークを修正し、ロック／インフルエンス操作／各種サブツールを単一 Undo チャンクへ統一。
  - **モデル修正・再バインド後のスライダー高速化＆クラッシュ対策**：ウェイト変更リスナーの状態遷移時のみ通知・`dirty` 時のディスク JSON 走査スキップ・破棄済み Qt リスナー自動除去に加え、スライダー `valueChanged` の名前付きスロット化とドラッグ中軽量再描画により、大きく動かした際のクラッシュ（`ACCESS_VIOLATION`）と高負荷を解消。
- **Bone Vis（3D ビューポート透視表示）**：選択頂点に影響しているボーンを Viewport 2.0 上に X-Ray 表示し、接続ライン・ボーン名・ウェイト値・微小ウェイトを視覚化。ウェイトが 0 の選択ボーンも接続ラインなしでボーン名・ウェイト値・マーカーを視覚化。
  <p align="center">
    <img src="image/bone_vis.png" alt="Bone Vis" width="80%"><br>
    <sub>ビューポート画面 - Bone Vis（3D ビューポート透視表示）</sub>
  </p>
- **Remap（ボーン付け替えウィンドウ）**：選択頂点のウェイトを別ボーンへリアルタイムに移動・追加（ターゲットボーンのビューポート強調表示、ウィンドウ上部の操作ガイド表示に対応）。
- **Keep Bone**：別の頂点へ選択を切り替えても直前に選んでいたボーン列の選択状態を維持し、未バインドボーンのワンクリック追加にも対応。
- **Joint Hilite / Used Joints 強化**：ヒートマップ／選択列モード切替、および `.drawStyle` を用いた使用ボーンのピンポイント表示（終了・保存時に元の表示を自動復元）。
- **検索・操作性の強化**：
  - 複数セル選択時のスライダー基準値（平均 / 中央値）切替、ウェイトスムース／ハンマー実行時のロック保護＆セル選択維持、拡張検索（AND / OR / 除外 / 厳密一致 / ワイルドカード、`L<>R` ワンクリック反転）。
  - **メイン画面 `Filter` 機能・列検索の安定化**：`Focus` OFF 時や `Highlite` による単一セル選択後・ジョイント選択中でも、表示中の頂点一覧や `Show` 絞り込み状態・個別セル選択を壊さずに `Filter` / `Search` が作動するよう修正。複数メッシュ同時表示時の別メッシュ専属 0 ウェイトボーン除外、内部選択フラグ（`hilite_flag`）残存による操作スキップ解消、および `Keep Bone` ON 時の頂点切替列維持と明示的 `Filter` ON 時の 0 ウェイト列整理を両立。
  - **右クリックメニュー日本語化 ＆ ボーン名コピー**：ウェイト数値セルの `Shift` / `Ctrl` 右クリックメニュー（頂点ウェイト／セル数値のコピペ）を日本語化し、数値セルおよびボーン名ヘッダー（`Shift` / `Ctrl` 右クリック）からボーン名・複数選択ボーン名・フルパスをワンクリックでクリップボードへコピー可能。
  - **ジョイント検索ウィンドウ（`Joints...`）**：メイン画面と同時に操作できる非モーダル検索ウィンドウ。リアルタイム絞り込み（スペース区切り・`-` 除外）、範囲フィルタ（すべて / ウェイトあり / 選択関連）、左右フィルタ（L・Left / R・Right / 中央）、各ボーンの最大ウェイト＆影響頂点数表示、厳密一致（`=`）での置換／追加、シーン選択同期、および図柄・2D 投影で選べる **ボーンピッカー** 連携に対応。
- **Model Edit（リグ＆モデル ツールボックス - 簡易モデリング修正・リグ整理ウィンドウ）**：
  - **起動画面（`ToolboxStartupSplash`）**：新規起動時にモジュール読み込み・全 7 タブの段階 UI 構築・ウェイト／ポーズ記録読み込みの進捗をリアルタイム表示し、ウィンドウ表示完了と同時に自動で閉じるカード型ローディング画面を搭載（既に開いているウィンドウの前面化時は非表示）。
  - **モデル / ボーン修正（`model_bone`）**：
    - JSON へのウェイト退避・解除・フリーズ・再バインド＆近傍補間復元、共有スケルトン一括復元（途中グループ挟み階層にも対応）、同名メッシュ（別グループ配下）の JSON 衝突回避、修正中レコード優先＆メッシュ単位の復元継続、再バインド後のスキンクラスタ実在検証、タイムラインのフレーム自動退避／復帰（分かりやすいラベル表記へ改善）、記憶ジョイントの `[キャラ名]_Hips` 確認、0 フレームの回転 XYZ 保護。
    - **ミラー等への安全対策 ＆ JSON 退避・バックアップ管理**：`Auto` 復元時に頂点数一致でも左右 X 反転や頂点番号シャッフルを検知すると自動でサーフェス補間へ切り替え（ミラー後のウェイト崩れ防止）。修正完了後にシーンを開き直した際は自動で「修正中」状態へ復帰し、事故防止のため「選択 JSON 削除」を廃止して **「選択 JSON を `_old` へ移動」** および **`_backups/<現在日時>` への一括バックアップ** に対応（全 7 タブ縦スクロール統一）。
    - **おまけ機能（裏面メッシュ作成）**：タブ下部の補助ツールボタン（または単体 `create_backface_mesh.show()`）から起動し、選択メッシュ／選択フェースの元データと UV を壊さずに法線反転＋スライダーでリアルタイムに内側オフセット調整した裏面メッシュを作成可能。
    - **メッシュ結合＋JSON作成 (Combine)**：ステップ 1（修正開始）実行済みで「修正中」メッシュがある場合のみ有効化（結合時のバインド解除→再バインド不要）。専用の事前確認ウィンドウでリスト表示・ビューポート選択反映・基準オブジェクト切替・結合後オブジェクト名（`<基準名>_Combine`）および作成 JSON 名の事前プレビューに対応。親グループ・アウトライナー順・所属 `objectSet`・単一マテリアル割り当てを保持したまま結合し、**頂点マージ（距離しきい値調整可）・トランスフォームリセット（`T=0, R=0, S=1`）・ピボット原点 `(0, 0, 0)` 移動** を自動実行。不要になった元 JSON は `_old` フォルダへ移動（同名衝突時は日時 `_YYYYMMDD_HHMMSS` を自動付与）し、そのまま既存の「修正完了」ボタンで再バインド＆ウェイト復元可能。
    - **修正開始時のシンメトリ自動設定 ＆ 状態保存**：ステップ 1 にシンメトリ ON/OFF チェックボックス（初期 OFF）および空間（`オブジェクト / ワールド`）・軸（`X / Y / Z`）ラジオボタンを追加。ON 時は指定の空間・軸で Maya のシンメトリ（`symmetricModelling`）を ON、OFF 時はシンメトリを OFF に設定し、設定を自動保存して次回起動時に引き継ぎ。
    - **修正開始・修正完了時の進捗プログレスウィンドウ ＆ アウトライナー点滅防止・消失バグ修正**：処理中の対象メッシュ名・処理内容・プログレスバー・進捗％・処理件数・経過時間および推定残り時間をリアルタイム表示（サーフェス補間中の頂点計算でも滑らかに更新）し、処理終了時（エラー時含む）に自動でクローズ。あわせて一括処理中は不要な選択監視とビューポート再描画を一時停止してジョイントハイライトの点滅を解消しつつ、`outlinerEditor(..., lockMainConnection=True)` による `lockedList1` 固定でアウトライナーの表示対象がすべて消える不具合を修正（万一ロック状態が残っていた場合に `worldList` へ自動修復する安全ガード付き）。
    - **メモリ（RAM）保持モード ＆ 既存 JSON 再利用モード（SSD 負担軽減＆安全ガード）**：ステップ 1 に「JSON を保存せずメモリ (RAM) に保持する」チェック（`修正中 [RAM]` / `復元済 [RAM]` 表示）および「ウェイト値を保存せずにモデルを修正する（既存 JSON を再利用）」チェック（`修正中 [再利用]` 表示）を追加。いずれも事故防止のため、JSON 未保存時やウェイト値に変更がある場合は自動で JSON 保存へフォールバック。
    - **「ジョイント修正」タブとの相互連携ボタン**：「ジョイント修正タブを開く（LRA / ミラー / 回転フリーズ） →」ボタンから「ジョイント修正」タブへワンクリックで移動可能（非表示タブの場合は自動再表示）。
  - **ポーズモデル修正（`pose_edit`・新規専用タブ）**：
    - ポージング状態（例：190 フレーム）のままスキニング済みモデルを修正し、Aポーズ基準フレーム（デフォルト `0F`）へ逆算復元＆再バインドできる専用タブ（専用パッケージ `tools/pose_model_edit/`）。
    - **ハイブリッド逆スキニング復元**：頂点移動・スカルプト（トポロジ維持＝パターン A：Classic Linear は条件数切替付き厳密逆行列＋特異点 Tikhonov 正則化、Dual Quaternion / Weight Blended は Maya 標準 `cmds.invertShape` 連携）だけでなく、エッジ追加・押し出し・面削除・エッジフリップなどのトポロジ変更（パターン B：空間ハッシュによる既存頂点保護＋法線整合＆薄板フォールバック付き近接サーフェス探索）にも対応。
    - **属性・スキン詳細保持＆破棄復元**：UV・複数マテリアル・カラーセット・ロック法線（`deformUserNormals` ON/OFF 対応）・Weight Blended `blendWeights`・`envelope`・ジョイントウェイトロック（`liw`）を保持し、変更頂点のみのウェイトスムースや「修正を破棄して元の Aポーズへ戻す」（シーン内非表示バックアップからの復元）にも対応。
    - **安全対策**：ステップ 1 開始前の未保存シーン保存確認ダイアログ、他デフォーマ（`blendShape` 等）＆バインドポーズ不一致の事前警告、非対称ポーズ検出時のシンメトリ自動 OFF、`Heat Map` / `Geodesic Voxel`（`bindMethod=2, 3`）メッシュでの再バインド・破棄復元時のオフスクリーン OpenGL エラー回避、RAM 保持モード（シーン保存直前の `MSceneMessage.kBeforeSave` 自動退避および同一 `record_id` 重複表示防止・ステータス同期付き）、および再表示時の自動モジュールリロードに対応。
  - **バインド / ミラー＆コピー（`bind_mirror`）**：
    - 既存ウェイトを保持したボーンの安全バインド、高精度ウェイトミラー＆コピー、ウェイト無しメッシュ一覧バインド専用ウィンドウ（非表示オブジェクトは自動除外・親子メッシュ巻き込み防止対応）。
    - **高精度ウェイトミラー ＆ 安全コピーの精度強化**：表裏が 1 メッシュに結合された衣装・薄板メッシュでも表裏を取り違えないよう **法線の向きを考慮したサーフェス近傍探索** を実装。さらにメッシュ自身の対称中心優先採用と中央値ベースの中心算出（微傾斜リグ対策）、対角長に応じた中央ボーン判定幅の改善、中央シーム均等化のボーン順非依存化、部分頂点コピー時のフルパスキー正規化に対応。
    - **ウェイト無しボーン一覧バインド ＆ 足めり込み回避ノード設定（`tools/unweighted_bone_bind/`）**：全スキニング済みメッシュを走査して未割り当て・全頂点ウェイト 0 のボーンをチェーン階層付きで一覧表示し、0F 基準でスカート／チェーン用の綺麗な自動ウェイト（最大インフルエンス数既定 3・反対側漏れ防止・選択頂点のみ保護・対象ボーン限定セーフウェイトハンマー）を一括割り当て。別ウィンドウ（左＝対象スカートボーン／右＝左右太ももボーン 2 カラム選択 UI）から、Null グループやオイラー駆動を使わず `offsetParentMatrix`＋`smoothStep`＋`parentMatrix` 両脚合成＋任意ガウス RBF 補正＋揺れ別アニメーションレイヤーによる足めり込み回避ノードの構築・クリーン解除にも対応。
  - **補助ボーン（`helper_bone`）**：
    - 0F（A ポーズ）基準で肘の補助ボーン（外側 1 本構成／外側＋内側 2 本構成）と操作用簡易コントローラー（NURBS カーブ）を自動配置（`_LeftShoulder` / `_LeftArm` / `_LeftForeArm` 等の左右自動検出・手動指定、および既存キーフレーム無破壊に対応）。
    - 駆動方式は軽量な `multDoubleLinear`（Maya 2026 以降は `multDL` へ自動切替）＋ `unitConversion` 方式と、Maya 標準 `poseInterpolator`（RBF ソルバー・任意ポーズの追加・削除対応）方式の 2 種類に対応。モデル / ボーン修正中の追加（Step 2 再バインド自動取り込み）、既存スキンクラスタへのウェイト 0 追加、構築済みリグの一覧管理・コントローラー選択・クリーン解除にも対応。
  - **ジョイント修正（`joint_orient`）**：
    - **状態連動バー ＆ モデル修正タブ連携**：タブ最上部に「バインド中（警告・Step 1 推奨）」「修正中（ステップ 2 案内）」「未バインド（スキニング前として直接修正可）」「待機（ジョイント未選択）」の 4 状態連動バーを表示し、必要に応じてワンクリックで「モデル / ボーン修正」タブへ移動可能（非表示時は自動再表示）。
    - 選択ジョイントの `Radius` リアルタイム調整スライダー（ビューポート選択追従）。
    - **ローカル回転軸（LRA）リアルタイム修正（子ボーン固定）**：選択ジョイントの `jointOrient` 現在値表示・直接設定／0 リセット、X/Y/Z リアルタイム回転スライダー（`-180° ～ +180°`）・角度入力・クイック角度ボタン（`-90° / -45° / +45° / +90° / 180°`・子ボーンの位置・回転は不動・1 ドラッグ = 1 Undo）、調整中 LRA 自動表示・選択 LRA 表示切替、Maya 標準の LRA 回転ツール切替、および **`Freeze Transformations`（`Rotate` / `Joint orient` 選択式・子ボーン固定）**。
    - **選択ボーンのみのミラージョイント（子階層非複製・不動）**：対称面（`YZ / XY / XZ`）・ミラー方式（`Behavior / Orientation`）・検索置換（自動判別対応）・位置／回転個別指定に対応。既存の反対側ボーンがある場合は設定済みキーフレーム（直下子ボーン含む）を一時保存してミラー反映後にそのまま再書込しポージングを保護、存在しない場合は単体ボーンのみ新規作成（1 回 Undo 対応）。
    - 選択ボーンの回転 XYZ フリーズ（子ボーン含めキー退避＆書き戻し・0F 以降そのまま復元）、Orient Joint Options、ローカル軸表示（LRA）切替。
  - **メッシュ / シーンクリーンアップ（`cleanup`）**：
    - **多角形・不正ポリゴン一括検出（ポリゴンカウンター／AriPolygonCounter 参考・非破壊）**：OpenMaya API 2.0 と `polyInfo` で選択メッシュ（グループ配下の自動展開にも対応）を一括走査し、**5角形以上の多角形（5角 / 6角 / 7角以上の内訳付き）**・三角形・四角形・凹面・非平面・ラミナフェース・非多様体（エッジ / 頂点）・面積 0 フェース・長さ 0 エッジ・境界エッジを色分け集計＆ワンクリック選択。多角形は `◀ 前の多角形` / `次の多角形 ▶` による 1 面ずつの巡回確認（任意でカメラフォーカス `viewFit`）にも対応。
    - **シンメトリー崩壊チェック ＆ 修正（オブジェクト空間 / ワールド空間）**：空間ハッシュによる高速ミラー照合で、指定空間（`World` / `Object`）・対称軸（`X / Y / Z`）・許容誤差・トポロジ接続数（バレンス）に基づきシンメトリーの正常 / 崩壊・対称率・最大ズレ距離を判定。「崩壊頂点を選択」「中心線ズレ選択」ボタン、クロス空間ヒント表示に加え、**シンメトリー修正機能**（トポロジ維持の位置スナップ＋中心線 0 揃え／選択頂点限定対応、および片側から反転再構築＋自動再チェック＋1 回 Undo 対応）を搭載。
    - **メッシュ / シーンクリーンアップ**：不正ジオメトリ検出・修正、未使用中間シェイプ・孤立 `bindPose`・未知ノード等の整理。
  - **ユーザーによるタブ並び替え・表示 / 非表示カスタマイズ ＆ コード側設定**：
    - **タブ見出しのドラッグ＆ドロップ並び替え** に対応し、変更後の順序を `model_edit_prefs.json` へ自動保存して次回起動時も復元（メニューの「並び順を既定へ戻す」で初期化可能）。
    - ウィンドウ下部の **「タブ表示」ボタン**（非表示タブがある場合は `タブ表示 (表示数/総数)` 表示）または **各タブ見出しの右クリックメニュー** から、不要なタブを UI 上で自由に非表示・再表示でき、`model_edit_prefs.json` へ自動保存（次回起動・ドッキング切替時も維持）。最低 1 タブは常に表示する安全ガードおよび「すべて表示（既定へ戻す）」リセットにも対応。
    - 既定のタブ配列は「モデル / ボーン修正 → ポーズモデル修正 → メッシュ / シーンクリーンアップ → バインド / ミラー＆コピー → ジョイント修正 → 補助ボーン → 解析 / 保存ウェイト（既定非表示）」の順になります。
    - ※ 旧試験タブの **ジョイント診断 / 調整（`joint_inspect`）** と **リファレンス軸上書き（`ref_joint`）** は今後削除するため `ModelEditWindow` から分離し、`Contents/scripts/siweighteditor_improve/tools/_deprecated/` へ一時退避しました。コード側の初期表示は `Contents/scripts/siweighteditor_improve/tools/model_edit_window.py` 内の `TAB_VISIBILITY` でも切り替えできます：
    ```python
    TAB_VISIBILITY = {
        "model_bone": True,       # モデル / ボーン修正
        "pose_edit": True,        # ポーズモデル修正
        "cleanup": True,          # メッシュ / シーンクリーンアップ
        "bind_mirror": True,      # バインド / ミラー＆コピー
        "joint_orient": True,     # ジョイント修正
        "helper_bone": True,      # 補助ボーン
        "weight_analyzer": False, # 解析 / 保存ウェイト
    }
    ```
- **選択対応・UI 安定性・配置互換性**：
  - **メイン画面の初期設定改善 ＆ ON/OFF 永続化・リンク先更新**：ウェイト表示の初期設定を **0.0～1.0（`0-1`）**、および **`Focus` / `Filter` / `Highlite` / `Bone Vis` / `Keep Bone` を初期 ON** に変更（旧設定 JSON からの初回自動移行対応）。各ボタン切り替え時に設定を即座に保存し、次回起動時も前回の ON/OFF を引き継げるよう強化。ヘルプ／リリースボタンのリンク先（`HELP_PATH` / `REREASE_PATH`）も本リポジトリ（`cchina33/SIWeightEditor`）へ更新。
  - ツールバーの追加機能ボタンを表示・選択補助系（`+View`：`Joint Hilite / Used Joints / Bone Vis / Keep Bone`）とウィンドウ起動系（`+Win`：`Remap / Model Edit`）へ視覚的に分離。
  - メイン／全サブウィンドウに OS・Qt レベルの Maya オーナー固定を適用し、Maya 本体より後ろへ潜り込む現象を解消。あわせて起動時の二重生成・再表示チラつきを解消し 1 回でスムーズに起動するよう改善。
  - ウェイト適用時にスクリプトエディタへ繰り返し出力される正規化警告（`Specified weights required modification for normalization.`）を抑止。
  - 従来の `C:\Program Files\Autodesk\ApplicationPlugins` へフォルダごと配置する方式（`PackageContents.xml`）をそのまま維持しつつ、設定・バックアップ・ログはすべてユーザーフォルダ（`MAYA_APP_DIR` / `TEMP`）へ保存し、二重初期化ガードおよび Windows メニュー（`SiWeightEditor Improve`）の空サブメニュー防止・自動修復にも対応。

---

## AIネイティブ開発 (AI-Powered Development)

本フォークは、**最先端AIアシスタント（Antigravity / Gemini / Claude）とのペアプログラミング**により改良されています。

---

# SIWeightEditor（オリジナル README）

SoftimageにあったWeightEditorをリスペクトして作成したMaya用SkinWeight編集プラグインです。

![image](https://user-images.githubusercontent.com/28256498/41656611-8d04f67a-74cb-11e8-856d-c365d2957ed6.png)

## インストール

Clone or download > Download ZIP もしくは  
release > Source code (zip) からZIPファイルをダウンロードしてください。

### Windows

解凍したSiWeightEditorフォルダを C:\Program Files\Autodesk\ApplicationPlugins へコピーしてください。  
ディレクトリ構成などは変更せず解凍フォルダごとそのまま設置します。

![image](https://user-images.githubusercontent.com/28256498/41656276-639ab2d0-74ca-11e8-8be2-3c26f8a17927.png)

MayaをCドライブ以外にインストールしている場合でも  
C:\Program Files\Autodesk\ApplicationPlugins  
に置く必要があるようです。

ApplicationPluginsフォルダが存在しない場合は作成してください。

動作確認はMaya2015～2018で行っています。

### Mac

解凍したSiWeightEditorフォルダを /Users/Shared/Autodesk/ApplicationAddins へコピーしてください。  
ディレクトリ構成などは変更せず解凍フォルダごとそのまま設置します。

![image](https://user-images.githubusercontent.com/19793611/148190558-7bac925e-37ce-43c4-b68d-a37d950a4de4.png)

ApplicationAddinsフォルダが存在しない場合は作成してください。

### 確認

インストールに成功するとウィンドウ以下に項目が追加されます。

![image](https://user-images.githubusercontent.com/28256498/41663300-0ba78a1c-74de-11e8-82b6-fcc5f1435931.png)

## 主な機能・UI

### 基本UI表示1

![image](https://user-images.githubusercontent.com/28256498/41656766-14a74cae-74cc-11e8-8226-e19d64a98ae2.png)

・Show → 選択したテーブルセルに表示をフォーカスする。  
・Show All → オブジェクトのウェイトを全表示する  
・Focus　→ コンポーネント選択をセル表示に反映する  
・Filter → 表示されているインフルエンスのうちウェイト合計が0のものを非表示にする  
・Highlite → セル選択された頂点をビューポート上でハイライトする

![siweighteditor1](https://user-images.githubusercontent.com/28256498/41657246-b371c3e0-74cd-11e8-8dbd-5a5b3828902c.gif)

### 基本UI表示2

![image](https://user-images.githubusercontent.com/28256498/41657474-6d59d6d0-74ce-11e8-964c-095097aeb6a3.png)

・鍵マーク　→ メッシュ選択変更のUIへの反映をロックします。一時的にウェイトエディタ表示の更新を止めたい場合に  
・サイクルマーク　→ 現在の選択をUIに反映します。鍵マークでロックがかかっていても強制的に反映  
・Cマーク　→ 表示のクリア  
・⇄マーク　→ セル上の選択頂点を実際に選択し、UI表示も絞り込みます。  
・0-1　→ ウェイトを0.0～1.0で表示します（Maya仕様）  
・0-100　→ ウェイトを0.0～100.0で表示します（SI仕様）

![siweighteditor2](https://user-images.githubusercontent.com/28256498/41657833-95a15ab8-74cf-11e8-883c-27eb48edcd21.gif)

### 不正な頂点ウェイトの絞り込み

![image](https://user-images.githubusercontent.com/28256498/41658281-dcc32786-74d0-11e8-8d9e-b0eccb5785b3.png)

本エディタでは不正なウェイト値に色付けして表示します。  
合計1.0以下 → 赤  
合計1.0以上 → オレンジ  
指定インフルエンス数以上の使用 →　黄色  
上図ボタンから不正頂点ウェイトの絞り込み表示ができます。

![siweighteditor3](https://user-images.githubusercontent.com/28256498/41658498-78b4f0f2-74d1-11e8-9ea2-7762382a7ee6.gif)

### 小数点表示桁数と丸め、インフルエンス数の修正

![image](https://user-images.githubusercontent.com/28256498/41657816-8c1e1706-74cf-11e8-8a4d-5c54bbbdb838.png)

・Enforce Limit →　ここで指定した数以上のインフルエンスを使用している頂点を黄色く表示。
Enforceボタンを押すと自動的に指定数にウェイトを修正します。  
何も選択せずに実行すると全ての頂点に対して修正を実行します。

・Displayd Digit → 小数点以下の表示桁数を指定

・Round Off →　指定桁数以下の端数を四捨五入します。  
何も選択せずに実行すると全ての頂点に対して実行します。

![siweighteditor4](https://user-images.githubusercontent.com/28256498/41664495-d59099d4-74e0-11e8-9f81-c24f26e335ea.gif)

### ジョイントハイライト、ジョイント選択機能

![image](https://user-images.githubusercontent.com/28256498/41717078-7f75d1dc-7593-11e8-90ed-0b91ae8c8591.png)

nsrt各ボタン　→　UIのジョイントカラム右クリックするとジョイント選択、その時に適用するSRTマニピュレータを指定します。  
・n → 変更なし  
・s　→　スケール  
・r　→　ローテーション  
・t　→　トランスレーション  
・Joint Hilite →　UI上で選択されているセルに対応するジョイントをハイライト表示します。

![siweighteditor5](https://user-images.githubusercontent.com/28256498/41659884-732f4480-74d5-11e8-9fd4-677436ad6170.gif)

## 主な機能・入力

### 入力方法4種類

・スピンボックス　→　ボックス入力、ホイール可能  
・スライダーバー → スライダーバーで値を指定  
・右クリック入力　→　セルを右クリックして小窓に入力、絶対値の場合はクリックしたセルの値を拾います。  
・直接入力　→　セル選択した状態で数値入力を始めるとそのまま小窓入力できます。

![siweighteditor6](https://user-images.githubusercontent.com/28256498/41660292-a08124e8-74d6-11e8-8182-08b739b68564.gif)

### 入力モード3種類と正規化設定

![image](https://user-images.githubusercontent.com/28256498/41660048-eac2e02e-74d5-11e8-88c2-96a875f6fa80.png)

・Abs　→　絶対値入力、指定した値がそのまま入ります。  
・Add　→　加算入力、現在の値に入力値を加算（減算）します。  
・Add%　→　率加算、現在の値に対して指定比率加算します。例)50に50を指定すると50%の25が加算されて75になります。  
・Normalize　→　入力後の値を正規化するかどうかの設定、有効にすると自動的に合計1.0（100）に正規化されます。  
右クリックで選択セル（何も選択がない場合はすべてのセル）を強制的に正規化します。  
・Unlimited　→　合計1.0（100）以上の値を許容するかどうか。有効にすると入力上限がなくなります。

![siweighteditor7](https://user-images.githubusercontent.com/28256498/41660848-33edc672-74d8-11e8-98f4-463b333cae0f.gif)

### 固定値入力ボタン

よく使う特定の値を決め打ちで入力するボタンを追加しました  
左クリック → 絶対値入力  
Shift + 左クリック → 加算  
Ctrl + 左クリック → 減算

![weight_static_value](https://user-images.githubusercontent.com/28256498/55289010-736e0e80-53fb-11e9-8596-8591d924d92d.gif)

### ウェイトロック機能

![image](https://user-images.githubusercontent.com/28256498/41660533-49fe4320-74d7-11e8-9b4e-308fdc654916.png)

・Lock Wt　→　選択したセルのウェイト値をロックします。  
・Unlock Wt　→　選択したセルのウェイト値をアンロックします。  
・Clear locks　→　すべてのウェイトロックを解除します。  
またカラムをダブルクリックすることで列ごとのロック、アンロックを一括トグルできます。

![siweighteditor8](https://user-images.githubusercontent.com/28256498/41661699-3fc866b2-74da-11e8-969c-1da1644da3a7.gif)

Lock/Unlockボタン右クリックで選択セルのインフルエンスの全頂点ロック機能を追加  
選択状態、表示状態によらずメッシュ全体でインフルエンスロックがかけられます。

![siweighteditor22](https://user-images.githubusercontent.com/28256498/43036231-481ae026-8d38-11e8-857b-5279265829b2.gif)

## サブツール

ウェイト調整で重宝する機能をサブツール群としてまとめました

![image](https://user-images.githubusercontent.com/28256498/42167306-9cad957e-7e48-11e8-891e-6db4277ead3a.png)

### ウェイトハンマーとの連携

![image](https://user-images.githubusercontent.com/28256498/41798593-30aaaa52-76a9-11e8-9d23-394b1315fd41.png)

Maya標準機能のウェイトハンマーを選択したセル頂点に対して実行します。

![siweighteditor11](https://user-images.githubusercontent.com/28256498/41798700-9dc21404-76a9-11e8-9431-b7b69175238e.gif)

### ウェイト値0.0のセルを変更しないウェイトハンマーとスムース

![weight_smooth](https://user-images.githubusercontent.com/28256498/54880859-16b7a480-4e8d-11e9-8ece-db6e44f59fc3.png)

標準機能のスムースをUI上から実行できるようになりました。

また元のウェイト値が0.0の箇所は値が変わらないカスタムウィトハンマー、ウェイトスムース機能も追加。  
元から使用しているインフルエンスのみでスムージングしたい場合に。  
スムースボタン右クリックでスムース設定ウィンドウを開きます。

![weight_Hammer_Smooth](https://user-images.githubusercontent.com/28256498/54880725-72812e00-4e8b-11e9-8e3a-23e22faad107.gif)

### ウェイトハンマー、スムースの適用率を変える

元の値とスムース後の値の混ぜ率を変更できる機能をつけました  
数値が小さいほどスムース適用率が低くなります  
100の場合は通常スムースと同じ挙動

![weight_smooth_ratio](https://user-images.githubusercontent.com/28256498/55289071-6c93cb80-53fc-11e9-91e4-6561ecb19cbc.gif)

### スムース設定ウィンドウ

スムースボタンの右クリックから専用ボタンに変更しました

SSボタンで設定ウィンドウを開きます

![weight_smooth_option2](https://user-images.githubusercontent.com/28256498/55289072-74537000-53fc-11e9-9d64-d6f1c55965e0.gif)

### Freeze / Freeze_M

![image](https://user-images.githubusercontent.com/28256498/42168224-5c725550-7e4b-11e8-8cfc-988251d9cfb1.png)

・Freeze  
選択オブジェクトのヒストリを全ベイクしたあとデフォーマクラスタとブレンドシェイプを書き戻します。  
デフォーマクラスタ、ブレンドシェイプを保護しつつヒストリをきれいにしたいときに。

・freeze_M  
選択オブジェクトのヒストリを全ベイクしたあとスキニング、デフォーマクラスタ、ブレンドシェイプを書き戻します。  
スキニング後、頂点追加やラティス変形した場合にかけておくと安心です。

![siweighteditor14](https://user-images.githubusercontent.com/28256498/42168248-6ed9c12e-7e4b-11e8-8d0a-a8ea541cc9ef.gif)

### Simple Weight Copy / Paste

![image](https://user-images.githubusercontent.com/28256498/42168321-a14d7ede-7e4b-11e8-9e13-f689ce1d01b4.png)

・Simple Weight Copy  
選択オブジェクトのウェイトデータをオブジェクトごとに一時ファイルとして書き出します。  
前回出力分は上書きされます。

・Simple Weight Paste (Name Index)  
コピーしたウェイトをオブジェクト名と頂点番号で書き戻します。  
バインド情報も書き戻すので事前バインド不要です。

・Simple Weight Paste (Name Position)※Maya2016以降  
同じくオブジェクト名と頂点座標で書き戻します。  
頂点番号が変わった場合はこちらをご利用ください。

![siweighteditor15](https://user-images.githubusercontent.com/28256498/42168767-dec8b5c0-7e4c-11e8-938c-0e5731ea7b87.gif)

ウェイトコピー元が1つだけなら名前が違っていてもペーストできるように拡張しました。  
複製メッシュにインデックスペーストしたり、近い形状のものにポジションペーストしたりと使い方が広がります。

![siweighteditor20](https://user-images.githubusercontent.com/28256498/42734004-24f52860-8877-11e8-87cb-f34ea67bf0f9.gif)

### Transfer Weight Multiple

SIのGatorライクなウェイト転写機能です。

![image](https://user-images.githubusercontent.com/28256498/42168742-d151a078-7e4c-11e8-87ec-103cfbd36e42.png)

・Transfer Weight / Copy  
転送元のメッシュ情報をコピーします。  
複数メッシュ指定可能です。

・Transfer Weight / Paste  
転送元のメッシュからウェイト情報を転写してきます。  
複数メッシュとコンポーネント単位の指定可能です。

![siweighteditor13](https://user-images.githubusercontent.com/28256498/42169047-a406172e-7e4d-11e8-8f0f-9cfeb50493d2.gif)

### Move Influence Weight

インフルエンスに割り振られているウェイトを他のインフルエンスに分配する機能です。

![image](https://user-images.githubusercontent.com/28256498/45917719-c39d6e80-beb6-11e8-979d-2b99b94d502c.png)

使わなくなったジョイントのウェイトを他のジョイントに分配したり、追加したジョイントに振り分けたりなど。

複数インフルエンスから複数インフルエンスの移動にも対応しています。

![weight3](https://user-images.githubusercontent.com/28256498/45917665-014dc780-beb6-11e8-8b7c-f1342be82107.gif)

### Vertex Weight Copy / Paste

![weight_vtx_cp](https://user-images.githubusercontent.com/28256498/54880877-3e0e7180-4e8d-11e9-8ade-e456ebb1f537.png)

頂点単位でのウェイト移植機能です。

標準機能と違い、複数の頂点コピー→複数の頂点ペーストに対応しています。  
ペースト頂点がコピー頂点より多い場合は最初の値に戻って繰り返しペーストされます。  
ウェイトロック機能とは併用不可です。

またペースト先にインフルエンスが設定されていない場合は自動追加されます。

![weight_vtx_copy](https://user-images.githubusercontent.com/28256498/54880762-081cbd80-4e8c-11e9-8930-395ca1e04faf.gif)

### Excel like Cell Copy / Paste

![weight_cell_cp](https://user-images.githubusercontent.com/28256498/54880884-5c746d00-4e8d-11e9-8448-5c5ee79c8b4d.png)

エクセルライクな範囲セルのコピー/ペースト機能です。

指定範囲をコピーして、インフルエンスの違いにかかわらず範囲ペーストができます。  
矩形だけでなく飛び地選択でのコピーペーストも可能。  
ペースト範囲がコピー範囲より大きい場合は繰り返しペーストされます。
ウェイトロックとの併用も可能です。

![weight_cell_copy](https://user-images.githubusercontent.com/28256498/54880791-634eb000-4e8c-11e9-8652-28c6f5d973a0.gif)

こちらの機能は右クリックメニューからも呼び出し可能です。  
セルの範囲内では ctrl or shift + 右クリックで呼び出しです。(右クリック入力とかぶるため)  
セルの範囲外は直接右クリックでOK。

![weight_cell_copy_menu](https://user-images.githubusercontent.com/28256498/54880830-bfb1cf80-4e8c-11e9-8d60-240699a2e092.gif)

### Symmetry機能

よく使うミラーリング系ツール

![image](https://user-images.githubusercontent.com/28256498/42169176-eeb59ccc-7e4d-11e8-9e1a-e503f51a2b18.png)

・Weight_Symmetrize  
選択した頂点ウェイトを反転命名規則に従ってジョイントラベルを設定しミラーリングします。  
対象メッシュがバインドされていなくても自動バインドするので事前設定不要です。  
メッシュ単位、コンポーネント単位どちらでも実行できます。  
右クリックで命名規則ウィンドウが開きます。

選択メッシュが1つの時→ +X ⇄ -X どちらに転送するかウィンドウが開きます  
選択メッシュが複数の時→　最初に選択したメッシュのウェイト情報を残りに反転転写します。  
選択コンポーネントの時→　反対のグローバル座標のコンポーネントから反転してきます。

・Auto_Symmetry  
メッシュ反転からウェイトミラーまで自動。  
こちらもジョイントラベリング、バインド、ミラーまで一括です。  
右クリックで命名規則ウィンドウが開きます。

スキンメッシュだけでなく、ジョイントやロケータ等なんでも反転できます。

・Mesh Marge with Skinning  
スキニングを保ったままメッシュを結合します。  
機能でもできなくないですが、スキンクラスタを共有するのでノンデフォーマヒストリ削除後のアンドゥなどが非常に不安定なので独自機能として実装しています。  
Auto_Symmetry後に簡単に左右結合ができたりします。

![siweighteditor16](https://user-images.githubusercontent.com/28256498/42170172-ba98a044-7e50-11e8-90ee-2802d230c857.gif)

・ジョイント左右命名規則エディタの使い方  
右クリックで設定ウィンドウを開きラベリングルールを設定します。  
左右対になるようにPrefix, Suffix, middle_nameを設定します。  
正規表現検索するのでワイルドカードは . (ピリオド)で指定できます。

例）\_L01　⇄ \_R01 を対にしたい場合はそれぞれ  
\_L01 →　\_L..  
\_R01 → \_R..  
と記入します。

![image](https://user-images.githubusercontent.com/28256498/42170704-43509d6e-7e52-11e8-91a6-edeb28609531.png)

### Toggle Mute Skinning / Go to Bind Pose

![image](https://user-images.githubusercontent.com/28256498/42170017-575c39a0-7e50-11e8-996a-87293e8053bb.png)

・Toggle Mute Skinning
選択したメッシュのスキニングのミュートを一括トグル。
何も選択せずに実行でシーン内のメッシュに全適用。

・Go to Bind Pose
標準機能のバインドポーズに戻るを実行します。

![siweighteditor18](https://user-images.githubusercontent.com/28256498/42170480-96990840-7e51-11e8-8319-881e7e91305d.gif)

### Go Maya Export / Import

Mayaシーン間でのオブジェクトの受け渡し補助ツールです。  
毎回場所を指定して出力したり読み込むのがめんどくさいので。
スキンメッシュはデタッチしないとジョイント階層がついてくるのでFreezeとSimple Weight Copy/Pasteを併用すると便利です。

![image](https://user-images.githubusercontent.com/28256498/42170072-7523953c-7e50-11e8-9887-317a9c11cdd1.png)

・Go Maya Export  
所定の場所に選択オブジェクトを書き出します。
前回出力分は上書きされます。

・Go Maya Import  
GoMayaExportで出力したオブジェクトを読み込みます。

![siweighteditor19](https://user-images.githubusercontent.com/28256498/42170922-d80072fe-7e52-11e8-965d-80fc76fcb114.gif)

### Add Influence / Remove Influence

UI上の選択からスキンに対してインフルエンスの追加削除ができます。  
ジョイントとメッシュを直接選択した状態でも実行可能です。

![weight1](https://user-images.githubusercontent.com/28256498/45583890-04204980-b905-11e8-8719-2dda7bbcafc4.png)

### Remove Unused Influences

![weight_rem_unuse_inf](https://user-images.githubusercontent.com/28256498/54880904-96457380-4e8d-11e9-96de-4a046d8d4a6d.png)

使用していないインフルエンスの削除。標準機能の呼び出しです。

![weight_remove_unuse_inf](https://user-images.githubusercontent.com/28256498/54880893-7ada6880-4e8d-11e9-8044-3f4d3204d88b.gif)

## オプション機能

### 0セルの明るさ指定、インフルエンスサーチ

![image](https://user-images.githubusercontent.com/28256498/41661612-12c4e19a-74da-11e8-8a9f-61b90b04f617.png)

・☀マーク　→　値がゼロのカラムの文字色の明るさを指定します。  
・Search →　インフルエンスを絞り込んだり、非表示になっているものを一時的に表示したりします。  
・入力文字で検索、スペースで＆検索、大文字小文字区別なし  
・Refine →　絞り込み検索、現在表示中のインフルエンスから探します。  
・Add → 加算検索、現在非表示のインフルエンスから検索にかかったものを加えて表示します。Filterでゼロカラム非表示状態で使用するととても便利です。オヌヌメ。  
・i マーク →　検索をインタラクティブに行うかどうか。有効にすると文字入力に合わせてリアルタイム検索します。

![siweighteditor9](https://user-images.githubusercontent.com/28256498/41662504-47b089fc-74dc-11e8-9bd5-aa5294c20491.gif)

## 「最大インフルエンスの保持」アトリビュートの保持オプション

![97ccfc1b80774e31c0b06c305cf0a4df471b9d444243764eb47a14e1d91074ce](https://user-images.githubusercontent.com/49356195/163508929-602aa800-8dc0-48fb-882f-af919d92172a.png)

SIWE内のハンマー機能を使用した際、処理対象のSkinClusterの最大インフルエンス数の保持アトリビュートがFalseでも強制的にTrueになってしまうため、ハンマー処理前のフラグの状態を処理後に保持するオプション。

ウェイト調整中は制限をかけず、最後に最大インフルエンス数に丸める派の人向けの機能。

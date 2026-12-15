# Picon v1.01 コードレビュー報告書

- **レビュー実施日**: 2026-12-10
- **対象リポジトリ**: `p2hacks2026/pre-05`
- **対象ブランチ・リビジョン**: `main`（基準 `ba93201` 〜 `HEAD` `6d3e1e5` ＋ 作業ツリーの未コミット変更）
- **準拠規約・基準資料**: [`GEMINI.md`](../../../GEMINI.md)、[`AGENTS.md`](../../../AGENTS.md)、[`backend/AGENTS.md`](../../../backend/AGENTS.md)、[`docs/v1.01/dictionary.md`](../dictionary.md)、[`docs/architecture/v1.0-as-is.md`](../../architecture/v1.0-as-is.md)、[`docs/v1.0/audio-poc.md`](../../v1.0/audio-poc.md)、[`docs/v1.0/picon-for-devloper-v1.0.md`](../../v1.0/picon-for-devloper-v1.0.md)

---

## 1. レビュー対象範囲と検証結果サマリ

### 1.1 レビュー対象範囲

- **基準リビジョン（v1.0相当）**: `ba93201`（`docs: ドキュメントディレクトリの構造を再編`）
- **v1.01 コミット差分（`ba93201..HEAD`）**:
  - `91b5f70`（`refactor: 語彙辞書を外部TOMLファイルへ分離`）: [`backend/.dockerignore`](../../../backend/.dockerignore)、[`backend/audio/turn_taking/classifier.py`](../../../backend/audio/turn_taking/classifier.py)、[`backend/audio/turn_taking/vocabulary.py`](../../../backend/audio/turn_taking/vocabulary.py)、[`backend/audio/turn_taking/vocabulary.toml`](../../../backend/audio/turn_taking/vocabulary.toml)、[`backend/tests/audio/test_vocabulary.py`](../../../backend/tests/audio/test_vocabulary.py)
  - `6d3e1e5`（`feat: 語彙判定辞書の検知対象を拡充` / `HEAD`）: [`backend/audio/turn_taking/vocabulary.toml`](../../../backend/audio/turn_taking/vocabulary.toml)、[`backend/tests/audio/test_classifier.py`](../../../backend/tests/audio/test_classifier.py)、[`backend/audio/README.md`](../../../backend/audio/README.md)
- **作業ツリーの未ステージ変更**:
  - [`backend/config.toml`](../../../backend/config.toml)（v1.01以前からの実機用ローカル変更が残存）
  - [`docs/v1.01/dictionary.md`](../dictionary.md)（`ba93201` では0バイト空ファイルとしてコミット、本文264行が未コミット）
- **関連既存コード・テスト**: `backend/audio/`、`backend/app/`、`backend/tests/`、[`backend/Dockerfile`](../../../backend/Dockerfile)、[`.github/smoke-container.sh`](../../../.github/smoke-container.sh)

### 1.2 実行したテストおよび静的解析の結果

| 検証項目 | 実行コマンド・方法 | 結果 |
|---|---|---|
| 依存関係の整合性 | `uv pip check` | **成功**（68パッケージ整合、新規依存追加なし） |
| 静的解析（Lint） | `uv run --locked --no-sync ruff check .` | **成功**（エラー0件） |
| フォーマット検査 | `uv run --locked --no-sync ruff format --check .` | **成功**（全64ファイル整形済み） |
| 単体・統合テスト（現作業ツリー） | `uv run --locked --no-sync pytest` | **失敗（184 passed, 5 failed）** — 未コミットの [`backend/config.toml`](../../../backend/config.toml#L11-L92) が原因（`[H-01]`） |
| 単体・統合テスト（`HEAD` 標準設定） | `HEAD:backend/config.toml` をインメモリ適用して全件実行 | **成功（189 passed）** — [`vocabulary.py`](../../../backend/audio/turn_taking/vocabulary.py) 行カバレッジ 100%、[`detector.py`](../../../backend/audio/turn_taking/detector.py) 100% |
| Phase 1 語彙移行の完全一致検証 | `ba93201` のAST抽出集合と `91b5f70` のTOML読込結果をPythonで全件突合 | **成功**（全8カテゴリ・計69語が完全一致） |
| SudachiPy 実形態素解析・スコア検証 | SplitMode A/B/C で既存語彙・追加語彙・境界ケースを実測 | **完了**（`[M-03]`〜`[M-05]` および参考事項の根拠を確認） |

### 1.3 未検証事項とその理由

1. **Dockerイメージのビルドおよびコンテナスモークテスト（[`.github/smoke-container.sh`](../../../.github/smoke-container.sh)）**:
   - **理由**: 実行環境上で Docker デーモンが稼働しておらず（`docker info` が失敗）、コンテナビルドおよび起動を実行できないため（[`backend/Dockerfile`](../../../backend/Dockerfile#L19-L20) と [`backend/.dockerignore`](../../../backend/.dockerignore#L1-L9) の静的照合のみ実施）。
2. **実マイク・Faster Whisper・実機ESP32を用いたE2E応答時間およびクールダウン適用後の制御コマンド発行比較**:
   - **理由**: レビュー環境に物理マイク入力・実会話音声データ・ESP32実機が接続されていないため（模擬入力＋実Uvicorn＋WebSocket統合テスト [`backend/tests/test_control_integration.py`](../../../backend/tests/test_control_integration.py#L17-L122) までは実行確認済み）。

---

## 2. 観点別レビュー評価（項目 1〜7）

1. **変更範囲の遵守**:
   - コミット `91b5f70`・`6d3e1e5` のコード変更は `audio/turn_taking/` 配下の辞書外部化・語彙追加・テスト・READMEに限定されており、ASR、VAD、話者分離、並行処理、Fusion、Decision、ESP32 WebSocket通信仕様、[`backend/pyproject.toml`](../../../backend/pyproject.toml) の依存関係には一切変更がないことを確認した。
   - 一方、現作業ツリーには標準テストを失敗させクールダウン値を30秒に変える未コミットの [`backend/config.toml`](../../../backend/config.toml#L11-L92) と未コミットの [`docs/v1.01/dictionary.md`](../dictionary.md) が残存している（`[H-01]`）。また保護対象である [`backend/.dockerignore`](../../../backend/.dockerignore#L8-L9) の変更に対する手順書上の例外明記が不足している（`[L-01]`）。
2. **語彙辞書の外部ファイル化**:
   - v1.0（`ba93201`）でモジュール定数として定義されていた全8カテゴリ・計69語は、`91b5f70` で過不足なく [`vocabulary.toml`](../../../backend/audio/turn_taking/vocabulary.toml) に移行され、`frozenset[str]` 型および分類判定順序も維持されている。
   - ただし、[`classifier.py` L111](../../../backend/audio/turn_taking/classifier.py#L111) に関数ローカルのハードコード語彙集合（6語）が残存している点（`[M-03]`）、および既存Pydantic設定管理（`extra="forbid"`）と異なり未知キー（タイポ）や前後空白付き語彙を許容してしまう点（`[M-02]`）に改善が必要である。
3. **辞書読み込み処理**:
   - 標準ライブラリ `tomllib` と `Path(__file__).with_suffix(".toml")` を使用しており、カレントディレクトリ非依存かつ音声イベントごとのファイルI/Oは発生しない。異常時のエラーログ出力と例外再送出（フォールバック禁止）も実装されている。
   - ただし、読み込みが `AudioService.start()` の初期化段階ではなく **[`classifier.py` L22](../../../backend/audio/turn_taking/classifier.py#L22) のモジュール import 時**に実行されており、`turn_taking.enabled = false` 時にもI/Oが走るほか、`UtteranceClassifier` に任意辞書を注入できない構造になっている（`[M-01]`）。
4. **語彙拡充の妥当性**:
   - 既存の単一形態素照合アルゴリズムを無断変更せず、単一トークン語彙（`どなた`、`何方`、`ふうん`、`へえ` の4語）に絞った判断自体は変更禁止事項に適合している。
   - しかし、SudachiPy で実測した結果、`へえ` を `backchannel_normalized` ではなく `backchannel_surfaces` に追加したため表記揺れ（`へぇ`、`へえー`）を取りこぼし、既存の `へー`（正規化形 `へえ`）と意味的に重複している。また `何方`（「どちら」の読みも持つ漢字）を追加しながら平仮名の単一トークン `どちら`・`どっち` が未追加である（`[M-04]`）。
5. **回帰・性能への影響**:
   - Phase 1（外部化のみ）では v1.0 と同一の `frozenset[str]` が構築されるため判定結果は完全に一致する。語彙拡充後も全8カテゴリの合計は73語であり、`frozenset` の $O(1)$ ハッシュ照合のためメモリ消費・計算量・応答時間への悪影響は無視できる水準である。`AudioEvent` → `EventDispatcher` → `fuse_audio` → `DecisionService` → `ControlTransport` の制御経路とクールダウン実装も変更されていない。
6. **テストの妥当性**:
   - 既存171件のテストは期待値の不当な変更なく維持され、新規18件（計189件）が追加されている。
   - ただし、追加されたネガティブテスト `"どなたでも参加できます"` は末尾が `"の"` でないため疑問詞判定分岐自体を通っておらず、実際に `"どなたでも参加できるの"` を入力すると `FEATURE_QUESTION` が誤検出される。また `TurnTakingDetector` を通したスコア・候補化テストが欠落しており、比較実験（手作業12文）も入力文が非公開で再現できず、追加4語に合わせた同語反復的な構成になっている（`[M-05]`）。
7. **ドキュメントとの整合性**:
   - [`backend/audio/README.md` L64-L91](../../../backend/audio/README.md#L64-L91) に配置・書式・起動時検証・追加語彙・比較結果が追記されているが、「配列を編集して語彙を削除できる」という記述が Sudachi 品詞判定優先の実装（`終助詞`・`フィラー`）および残存ハードコード集合と矛盾しており、また「Sudachi SplitMode C の単一トークン単位でしか一致しない」という編集上の必須制約が記載されていない（`[M-03]`）。さらに手順書 [`docs/v1.01/dictionary.md`](../dictionary.md) 自体が Git 上0バイトのまま未コミットである（`[H-01]`）。

---

## 3. 指摘事項一覧（重要度順）

| 重要度 | 件数 | 内訳 |
|---|---:|---|
| **Critical** | 0件 | — |
| **High** | 1件 | `[H-01]` |
| **Medium** | 5件 | `[M-01]`, `[M-02]`, `[M-03]`, `[M-04]`, `[M-05]` |
| **Low** | 1件 | `[L-01]` |

---

### [H-01] 作業ツリーの未コミット変更による標準 `pytest` 5件の失敗・変更禁止パラメータの混入、および `docs/v1.01/dictionary.md` の空ファイル放置

- **重要度**: **High**
- **対象ファイルおよび行番号**:
  - [`backend/config.toml` L11-L14](../../../backend/config.toml#L11-L14)、[L70-L72](../../../backend/config.toml#L70-L72)、[L82-L92](../../../backend/config.toml#L82-L92)
  - [`docs/v1.01/dictionary.md` L1-L264](../dictionary.md#L1-L264)
- **問題の概要**:
  レビュー対象の作業ツリーにおいて、[`backend/config.toml`](../../../backend/config.toml) に実機試験用の未コミット変更（各 `enabled = true`、`log_transcription = true`、`cooldown_ms = 30000`）が残存しており、[`backend/AGENTS.md` L71](../../../backend/AGENTS.md#L71) の標準テスト手順を実行すると5件が失敗する。また、v1.01実装手順書 [`docs/v1.01/dictionary.md`](../dictionary.md) が `HEAD`（`origin/main`）上では0バイトの空ファイルのままとなっており、本文がコミットされていない。
- **問題と判断した根拠（実装・テスト実行による確認事実）**:
  - ※切り分け事実として、[`v1.0-as-is.md` L16](../../architecture/v1.0-as-is.md#L16) の記録どおり [`backend/config.toml`](../../../backend/config.toml) の差分（blob `4565758`）はv1.01コミット前から作業ツリーに存在していたものであり、コミット済み `HEAD`（`6d3e1e5`）の `config.toml` では全189件のテストが成功することを確認した。
  - しかし、現作業ツリーで `uv run --locked pytest` を実行すると、`DEFAULT_CONFIG_PATH` を直接読み込む5件（[`test_audio_config.py` L16](../../../backend/tests/audio/test_audio_config.py#L16)、[`test_audio_integration.py` L128](../../../backend/tests/audio/test_audio_integration.py#L128)、[`test_audio_api.py`](../../../backend/tests/test_audio_api.py) の `test_audio_api_before_lifespan`、[`test_control_api.py`](../../../backend/tests/test_control_api.py) の `test_control_disabled_by_default`、[`test_health.py` L18](../../../backend/tests/test_health.py#L18)）が確定で **FAIL** した。
  - さらに [`backend/config.toml` L88](../../../backend/config.toml#L88) の `cooldown_ms = 30000`（既定 `3000` から10倍に変更）は [`dictionary.md` L44](../dictionary.md#L44) の変更禁止事項（クールダウン仕様）に抵触し、[`backend/config.toml` L72](../../../backend/config.toml#L72) の `log_transcription = true` は誤コミット時に会話文字起こしの既定ログ出力禁止仕様（[`audio-poc.md` L770](../../v1.0/audio-poc.md#L770)）に違反する。
  - また `git show HEAD:docs/v1.01/dictionary.md` は空（0バイト、`ba93201` で空ファイル登録）であり、手順書本文がリポジトリ履歴に反映されていない。
- **想定される影響**:
  - 作業ツリー上での標準テスト失敗、未モックテスト実行時の実マイク・ASRサブプロセス誤起動リスク、誤コミット時のクールダウン挙動変化および会話ログ露出、ならびにGit上のv1.01仕様資料欠落。
- **推奨修正方針**:
  - [`backend/config.toml`](../../../backend/config.toml) の未コミット変更を `HEAD` の既定値へ戻す（実機設定はコミット対象外で管理する）。
  - [`docs/v1.01/dictionary.md`](../dictionary.md)（末尾改行を含む）を適切にコミットする。

---

### [M-01] `classifier.py` のモジュール import 時における辞書ファイルI/O実行とグローバル定数への密結合

- **重要度**: **Medium**
- **対象ファイルおよび行番号**:
  - [`backend/audio/turn_taking/classifier.py` L20-L30](../../../backend/audio/turn_taking/classifier.py#L20-L30)、[L171-L175](../../../backend/audio/turn_taking/classifier.py#L171-L175)
  - [`backend/audio/turn_taking/detector.py` L58-L69](../../../backend/audio/turn_taking/detector.py#L58-L69)
  - [`backend/audio/service.py` L15](../../../backend/audio/service.py#L15)、[L80-L85](../../../backend/audio/service.py#L80-L85)
- **問題の概要**:
  `load_vocabulary()` が `UtteranceClassifier` や `TurnTakingDetector` の初期化時ではなく、[`classifier.py` L22](../../../backend/audio/turn_taking/classifier.py#L22) のモジュールトップレベル（import 時）で実行されており、かつ `UtteranceClassifier` に辞書データやパスを注入できない。
- **問題と判断した根拠（実装による確認事実）**:
  1. [`audio/service.py` L15](../../../backend/audio/service.py#L15) がトップレベルで `TurnTakingDetector` → `UtteranceClassifier` を import しているため、`audio.enabled = true` かつ **`audio.turn_taking.enabled = false`** に設定していても、`_create_audio_service()` の import 時点で辞書ファイルI/Oが強制実行され、[`audio/service.py` L82](../../../backend/audio/service.py#L82) の `if turn_taking.enabled:` 分岐および `AudioService.start()` の初期化例外ハンドラ（[L90-L92](../../../backend/audio/service.py#L90-L92)）の外側で例外が発生する。
  2. [`test_health.py` L9](../../../backend/tests/test_health.py#L9) や [`conftest.py` L9](../../../backend/tests/conftest.py#L9) のように `_build_app()`（`logging.basicConfig()` 呼び出し箇所）より前に `audio.service` を import する経路では、ログ設定完了前に `load_vocabulary()` が実行される。
  3. [`vocabulary.py` L19-L20](../../../backend/audio/turn_taking/vocabulary.py#L19-L20) の `load_vocabulary(path)` は引数 `path` を受け取れるにもかかわらず、`UtteranceClassifier` がモジュールグローバル定数8個を直接参照するため、テストや比較実験（[`dictionary.md` L11](../dictionary.md#L11)）で異なるTOML辞書を持つ分類器インスタンスを生成できない。
- **想定される影響**:
  - `turn_taking` 無効化時の不要な起動失敗、import 順序に依存したログ出力欠落、および辞書差し替えテスト・比較実験の保守性低下。
- **推奨修正方針**:
  - モジュール import 時の `load_vocabulary()` 実行を廃止し、`@functools.lru_cache(maxsize=1)` 等でデフォルトパス読み込みをキャッシュしたうえで、`UtteranceClassifier.__init__(self, vocabulary: Mapping[str, frozenset[str]] | None = None)`（または `vocabulary_path: Path = DEFAULT_VOCABULARY_PATH`）でインスタンス初期化時に保持・参照する形にする（既存の引数なし `UtteranceClassifier()` 呼び出しとの後方互換性も完全に維持でき、プロセス内でのファイルI/Oも1回に保たれる）。

---

### [M-02] 辞書ローダ（`vocabulary.py`）における未知キー（タイポ）の黙殺と前後空白付き語彙の未検出

- **重要度**: **Medium**
- **対象ファイルおよび行番号**:
  - [`backend/audio/turn_taking/vocabulary.py` L25-L44](../../../backend/audio/turn_taking/vocabulary.py#L25-L44)
  - 対比箇所: [`backend/app/config.py` L14](../../../backend/app/config.py#L14)、[`backend/audio/config.py` L17](../../../backend/audio/config.py#L17)
- **問題の概要**:
  既存の設定管理（Pydantic `ConfigDict(strict=True, extra="forbid")`）では未知のテーブル・キーを厳格にエラーとする一方、`load_vocabulary()` は未知キーを一切検査せず無視する。また、前後に空白を含む語彙（例: `" ふうん"`、`"ふうん "`）がそのまま登録され、重複検査をすり抜けたうえで実行時に永久に一致しない。
- **問題と判断した根拠（実装による確認事実）**:
  1. [`vocabulary.py` L30](../../../backend/audio/turn_taking/vocabulary.py#L30) は `for category in REQUIRED_CATEGORIES:` のみを走査しているため、編集者がキー名を誤記して追記した場合（例: `interrogative_word = ["どっち"]` やトップレベルの別テーブル追記）、例外も警告も出ずに無視される。これは既存設定管理方針（[`audio-poc.md` L580-L582](../../v1.0/audio-poc.md#L580-L582)「未知の設定項目を検出する」）と不整合である。
  2. [`vocabulary.py` L35-L40](../../../backend/audio/turn_taking/vocabulary.py#L35-L40) は `not term.strip()` で空白のみの文字列を弾くが、`unique_terms = frozenset(terms)` には `strip()` 前の生文字列を格納する。そのため `["ね", " ね"]` は重複エラーにならず、`MorphologicalAnalyzer`（[`analyzer.py` L75](../../../backend/audio/turn_taking/analyzer.py#L75)）が空白トークンを除外する仕様上、前後空白付きの語彙はどのトークンとも一致しない死蔵エントリとなる。
- **想定される影響**:
  - 人手で [`vocabulary.toml`](../../../backend/audio/turn_taking/vocabulary.toml) を編集する際の設定ミス・タイポが起動時に検知されず、意図した語彙がサイレントに無効化される。
- **推奨修正方針**:
  - `set(data) != {"vocabulary"}` および `unknown = set(categories) - set(REQUIRED_CATEGORIES)` を検査し、未知キー存在時に `ValueError` を送出する。
  - 各要素について `term != term.strip()` の場合も `ValueError` とする（または空白混入不可を検証する）。

---

### [M-03] `classifier.py` 内のハードコード語彙集合の残存と `backend/audio/README.md` の編集仕様記述の矛盾

- **重要度**: **Medium**
- **対象ファイルおよび行番号**:
  - [`backend/audio/turn_taking/classifier.py` L110-L115](../../../backend/audio/turn_taking/classifier.py#L110-L115)（関連: [L34-L39](../../../backend/audio/turn_taking/classifier.py#L34-L39)、[L74](../../../backend/audio/turn_taking/classifier.py#L74)、[L101-L109](../../../backend/audio/turn_taking/classifier.py#L101-L109)、[L227](../../../backend/audio/turn_taking/classifier.py#L227)）
  - [`backend/audio/README.md` L66-L72](../../../backend/audio/README.md#L66-L72)
- **問題の概要**:
  `_is_final_particle()` 内に口語終助詞6語のハードコード集合が残存しており、辞書参照元が完全に一元化されていない。また [`backend/audio/README.md` L72](../../../backend/audio/README.md#L72) の「配列を編集して語彙を追加・削除できる」という説明が、Sudachi品詞判定優先の実装および単一形態素照合の制約と矛盾している。
- **問題と判断した根拠（実装・SudachiPy実行による確認事実）**:
  1. [`classifier.py` L111](../../../backend/audio/turn_taking/classifier.py#L111) に `if tok.surface in {"ねー", "ねえ", "よー", "なあ", "なー", "よね"} and tok.pos in ("助詞", "感動詞"):` というハードコード集合が残っている。この6語はすべて `vocabulary.toml` の `final_particle_surfaces` と重複しており、TOML側から削除してもコード内の集合で一致し続ける。逆に Sudachi が単独出現時に `感動詞-一般` と解析する語（実測で `"なあ"`、`"ねえ"` 等が該当）の仲間を TOML の `final_particle_surfaces` に追加しても、[L103](../../../backend/audio/turn_taking/classifier.py#L103) が `tok.pos == "助詞"` に限定されているため `感動詞` ケースでは反映されない。
  2. さらに [`classifier.py` L101](../../../backend/audio/turn_taking/classifier.py#L101)（`助詞-終助詞` なら無条件 `True`）および [L34](../../../backend/audio/turn_taking/classifier.py#L34)（`感動詞-フィラー` なら無条件 `True`）が辞書参照より先に評価されるため、`vocabulary.toml` から `"ね"` や `"えー"` を削除しても終助詞・フィラー判定は解除されない。
  3. また Sudachi SplitMode C で複数トークンに分割される表現（例: `"どう思う"`、`"いいかな"`、`"そうですね"`）を `vocabulary.toml` に追加しても単一トークン照合では一切一致しないが、[`backend/audio/README.md` L66-L72](../../../backend/audio/README.md#L66-L72) にはこれらの制約が記載されていない。
- **想定される影響**:
  - ドキュメントに従って [`vocabulary.toml`](../../../backend/audio/turn_taking/vocabulary.toml) から語彙を削除、または複合フレーズを追加した開発者が、想定どおりに動作が変わらない原因を特定しづらくなる。
- **推奨修正方針**:
  - [`classifier.py` L111](../../../backend/audio/turn_taking/classifier.py#L111) の口語終助詞集合も `vocabulary.toml` 管理下に移す（または `FINAL_PARTICLE_SURFACES` との積集合をとることでTOMLからの削除が反映されるようにする）。
  - [`backend/audio/README.md` L66-L72](../../../backend/audio/README.md#L66-L72) に、(a) 各語彙は Sudachi SplitMode C における**単一トークン**である必要があること、(b) `final_particle_*` と `filler_*` は Sudachi の品詞判定（`終助詞`・`フィラー`）を補完する辞書であり、Sudachi 自身が該当品詞と判定する語は辞書から削除しても検出されることを明記する。

---

### [M-04] 追加語彙 `へえ` のカテゴリ選択不整合（表記揺れ取りこぼし・重複）および `何方` に対する平仮名表記の欠落

- **重要度**: **Medium**
- **対象ファイルおよび行番号**:
  - [`backend/audio/turn_taking/vocabulary.toml` L5-L8](../../../backend/audio/turn_taking/vocabulary.toml#L5-L8)
  - [`backend/audio/turn_taking/classifier.py` L43-L48](../../../backend/audio/turn_taking/classifier.py#L43-L48)
- **問題の概要**:
  Phase 4（`6d3e1e5`）で追加された4語（`どなた`、`何方`、`ふうん`、`へえ`）のうち、`へえ` が正規化辞書 `backchannel_normalized` ではなく表層辞書 `backchannel_surfaces` に登録されたため、表記揺れ `へぇ`・`へえー` を検知できず、既存の `へー` と意味的に重複している。また `何方` を追加しながら、同じ漢字が表す単一トークン疑問詞 `どちら`・`どっち` が漏れている。
- **問題と判断した根拠（SudachiPy実行による確認事実）**:
  1. SudachiPy（SplitMode A/B/C 共通）で解析すると、`"へー"`、`"へえ"`、`"へぇ"`、`"へえー"` はすべて単一トークン `pos="感動詞"` かつ **`normalized_form="へえ"`** となる。
  2. `_is_backchannel_token()`（[`classifier.py` L46](../../../backend/audio/turn_taking/classifier.py#L46)）には `tok.normalized_form in BACKCHANNEL_NORMALIZED and tok.pos in ("感動詞", "副詞")` の仕組みが既にあるにもかかわらず、`backchannel_surfaces` に `"へえ"` のみを足したため、実測で `"へぇ"` および `"へえー"` は `features=['UNKNOWN'], is_backchannel=False` となり取りこぼされる一方、`backchannel_surfaces` 内の `"へー"` と `"へえ"` が同一正規化形を重複保持している。
  3. `interrogative_words` に追加された `"何方"` は、[`backend/audio/README.md` L76](../../../backend/audio/README.md#L76) 自身も「漢字表記は別の読みを含む」と記すとおり日本語で「どなた」「どちら」双方の表記であるが、実際の音声認識（Faster Whisper）で圧倒的に出現頻度の高い平仮名・口語の単一トークン代名詞 `"どちら"`・`"どっち"`（いずれも Sudachi で1トークン `代名詞` であることを実測確認済み）が未登録のままになっている。
- **想定される影響**:
  - ASR出力で頻出する相づち表記揺れ（`へぇ`、`へえー`）や選択疑問詞（`どちら`、`どっち`）の検知漏れ。
- **推奨修正方針**:
  - `backchannel_normalized` に `"へえ"` を追加する（これにより `"へー"`・`"へえ"`・`"へぇ"`・`"へえー"` が一元的に相づち判定される）。
  - `interrogative_words` に単一トークン疑問詞 `"どちら"`、`"どっち"`（必要に応じて相づち単一トークン `"そうそう"` 等も検討）を追加し、漢字 `"何方"` との非対称性を解消する。

---

### [M-05] ネガティブテストの分岐未到達、`TurnTakingDetector` 経由テストの欠落、および比較実験の再現性・指標妥当性の不足

- **重要度**: **Medium**
- **対象ファイルおよび行番号**:
  - [`backend/tests/audio/test_classifier.py` L220-L241](../../../backend/tests/audio/test_classifier.py#L220-L241)
  - [`backend/tests/audio/test_vocabulary.py` L13-L65](../../../backend/tests/audio/test_vocabulary.py#L13-L65)
  - [`backend/audio/README.md` L79-L90](../../../backend/audio/README.md#L79-L90)
- **問題の概要**:
  追加語彙のネガティブテストが疑問詞判定ロジックの実行条件（文末終助詞 `"の"`）を満たしておらず誤検知耐性を検証できていない。また `TurnTakingDetector` を通したスコア・候補判定テストが追加されておらず、[`backend/audio/README.md`](../../../backend/audio/README.md#L79-L90) の比較実験も入力12文が非公開かつ追加4語に合わせた構成のため、再現性とターン終了候補判定としての評価妥当性を欠く。
- **問題と判断した根拠（実装・テスト実行による確認事実）**:
  1. **ネガティブテストの条件不備**: [`test_classifier.py` L235](../../../backend/tests/audio/test_classifier.py#L235) の `"どなたでも参加できます"` は末尾が助動詞 `"ます"` で終助詞を持たないため、[`classifier.py` L244-L257](../../../backend/audio/turn_taking/classifier.py#L244-L257) の `if trailing_particles:` ブロックにすら入らず `_has_interrogative_word()` が呼ばれていない。実際に説明の終助詞 `"の"` で終わる不定表現・埋め込み節（`"どなたでも参加できるの"`、`"どなたが来たのかわからないの"`）を SudachiPy＋`UtteranceClassifier` に渡すと、`FEATURE_QUESTION` が**誤検出される**ことを確認した。（なお [L222, L229, L238](../../../backend/tests/audio/test_classifier.py#L222) では既存の `analyzer`/`classifier` module fixture を使わず毎回 `MorphologicalAnalyzer()` を再初期化している。）
  2. **`TurnTakingDetector` 評価の欠落と実スコア**: 追加テストおよび比較実験は `UtteranceClassifier`（`FEATURE_QUESTION` または `is_backchannel`）のみを評価しており、[`test_detector.py`](../../../backend/tests/audio/test_detector.py) に追加語彙のテストがない。実際に `TurnTakingDetector(TurnConfig()).detect()` で [`test_classifier.py` L220](../../../backend/tests/audio/test_classifier.py#L220) の陽性例 `"どなたが担当なの"`・`"何方が担当なの"` を評価すると、`turn_score = 0.50`（閾値 `0.60` 未満）で **`is_turn_candidate = False`**（制御層の閾値 `0.70` も未満）となる。
  3. **比較実験の再現性とサンプル設計**: 実音声データ不在により E2E 応答時間とクールダウン後コマンド数を「未実施」と明記した点（[`README.md` L89](../../../backend/audio/README.md#L89)）は手順書（[`dictionary.md` L217, L246](../dictionary.md#L217)）に誠実に従っている。しかし、報告されたテキスト比較（陽性6件・陰性6件）は、陽性6件中4件を追加4語から手作業で作成したため `C: Precision 1.00 / Recall 1.00 / F1 1.00` という同語反復的な数値になっており、かつ12文の内訳・計測スクリプトがリポジトリに存在せず第三者が再現できない（また分類時間の `2.48 µs → 1.99 µs` も `frozenset` 要素追加で高速化する理論的根拠はなく測定誤差の範囲）。
  4. **辞書単体テストの網羅漏れ**: [`test_vocabulary.py`](../../../backend/tests/audio/test_vocabulary.py) に、[`README.md` L66](../../../backend/audio/README.md#L66) で明文化された「複数カテゴリ間の同一語登録許容」の明示的テストおよび `[M-02]` の未知キー・前後空白テストがない。
- **想定される影響**:
  - 分類器単体の `FEATURE_QUESTION` 付与をもって「ESP32起動につながるターン終了候補が検知されるようになった」と誤認するリスク、および今後の語彙調整時における比較ベースラインの再現不能。
- **推奨修正方針**:
  - [`test_classifier.py`](../../../backend/tests/audio/test_classifier.py) で module fixture を利用し、既知の限界（`"どなたでも参加できるの"` 等の挙動）と正常なネガティブケースを正確に切り分けたテストにするほか、[`test_detector.py`](../../../backend/tests/audio/test_detector.py) に相づち除外（`"ふうん"`, `"へえ"` → `is_turn_candidate is False`）等の `TurnTakingDetector` テストを追加する。
  - [`backend/audio/README.md` L79-L90](../../../backend/audio/README.md#L79-L90) に比較実験で使用した全12文と判定基準（`UtteranceClassifier` レベルの特徴検知であり、`TurnTakingDetector` の `is_turn_candidate` 発火件数とは異なること）を明記し、再現可能にする。

---

### [L-01] `backend/AGENTS.md` 保護対象ファイル（`.dockerignore`）変更に対する手順書上の例外明記欠落および `main` 直接コミット

- **重要度**: **Low**
- **対象ファイルおよび行番号**:
  - [`backend/.dockerignore` L8-L9](../../../backend/.dockerignore#L8-L9)
  - [`backend/AGENTS.md` L50-L58](../../../backend/AGENTS.md#L50-L58)
  - [`AGENTS.md` L42-L47](../../../AGENTS.md#L42-L47)
  - [`docs/v1.01/dictionary.md` L25-L47](../dictionary.md#L25-L47)、[L264](../dictionary.md#L264)
- **問題の概要**:
  [`backend/AGENTS.md` L55](../../../backend/AGENTS.md#L55) で明示的指示なき変更が禁止されている保護対象 [`backend/.dockerignore`](../../../backend/.dockerignore) が変更されているが、[`docs/v1.01/dictionary.md`](../dictionary.md) 側に例外許可の明記がない。また機能追加コミットが `dev/*` ブランチではなく `main` に直接コミットされている。
- **問題と判断した根拠（Git履歴・規約照合による確認事実）**:
  - [`backend/.dockerignore`](../../../backend/.dockerignore#L1-L9) は `*` で全除外したうえで `!audio/**/*.py` のみを許可するホワイトリスト構成であるため、`!audio/turn_taking/vocabulary.toml` の1行追加自体は Docker コンテナ内への辞書同梱（[`Dockerfile` L20](../../../backend/Dockerfile#L20) の `COPY audio/ audio/`）に技術上必須である。
  - ただし v1.0 時の [`audio-poc.md` L726](../../v1.0/audio-poc.md#L726) と異なり、[`dictionary.md`](../dictionary.md) には保護規則の例外承認が記載されておらず、かつ `91b5f70`・`6d3e1e5` が統合ブランチ `main` へ直接 push されている。
- **想定される影響**:
  - 実行時の不具合はない（むしろ `.dockerignore` の変更を取り消すと Docker 環境で `FileNotFoundError` となる）が、開発規約・変更管理上のトレーサビリティが損なわれる。
- **推奨修正方針**:
  - `.dockerignore` の変更自体は維持し、[`docs/v1.01/dictionary.md`](../dictionary.md) をコミットする際に「Docker同梱のため `backend/.dockerignore` への `vocabulary.toml` 追加を例外として許可する」旨を追記する。以降の修正作業は `fix/*` または `dev/*` ブランチで実施する。

---

## 4. 実装手順書（`docs/v1.01/dictionary.md` 第5章）完了条件の判定

| # | 完了条件（[`dictionary.md` L237-L247](../dictionary.md#L237-L247)） | 判定 | 根拠・備考 |
|---:|---|---|---|
| 1 | 語彙辞書が外部ファイルで一元管理されている。 | **未達成（一部残存）** | 8カテゴリは [`vocabulary.toml`](../../../backend/audio/turn_taking/vocabulary.toml) へ移行済みだが、[`classifier.py` L111](../../../backend/audio/turn_taking/classifier.py#L111) に口語終助詞6語のハードコード集合が残存（`[M-03]`）。 |
| 2 | 既存の語彙がすべて移行されている。 | **達成** | `ba93201` の全8カテゴリ・69語が `91b5f70` へ100%一致で移行されたことをAST突合で確認。 |
| 3 | 外部ファイル化のみでは既存挙動が変化していない。 | **達成** | `91b5f70` 時点で同一の `frozenset[str]` が生成され、既存テスト全件で同一判定結果を確認。 |
| 4 | 語彙辞書が拡充されている。 | **達成（要改善）** | 4語追加済みだが、`へえ` の配置カテゴリ不整合による表記揺れ漏れと `何方` に対する `どちら`/`どっち` 欠落あり（`[M-04]`）。 |
| 5 | 辞書の異常系処理が実装されている。 | **達成（要改善）** | 不在・読込失敗・構文エラー・必須キー欠落・型不正・空白のみ・重複の検出とログ出力・起動中断を確認。未知キーと前後空白の検出のみ追加推奨（`[M-02]`）。 |
| 6 | 音声イベントごとの辞書ファイルI/Oが発生しない。 | **達成** | プロセス内で1回のみ読み込み、発話ごとの `classify()` ではメモリ上の `frozenset` を参照（ただし読み込みタイミングは `[M-01]` 参照）。 |
| 7 | 既存テストおよび追加テストが成功している。 | **未達成（作業ツリー）** | `HEAD` 単体では189件全件成功するが、現作業ツリーでは未コミットの [`backend/config.toml`](../../../backend/config.toml) により5件失敗（`[H-01]`）。またネガティブテスト条件に不備あり（`[M-05]`）。 |
| 8 | 既存のE2E処理が正常に動作する。 | **未検証（模擬統合は達成）** | Uvicorn＋WebSocket統合テスト（[`test_control_integration.py`](../../../backend/tests/test_control_integration.py)）および音声パイプライン統合テスト（[`test_audio_integration.py`](../../../backend/tests/audio/test_audio_integration.py)）は成功。実マイク＋ESP32実機のE2E動作およびDockerコンテナ起動は環境制約により未検証。 |
| 9 | 既存アーキテクチャおよび通信仕様が維持されている。 | **達成** | コミット差分において音声処理構造、Fusion、Decision、WebSocket/REST API仕様への変更なし（作業ツリーの `config.toml` のみ `[H-01]` で要復元）。 |
| 10 | 比較実験の結果、または未実施理由が記録されている。 | **達成（要改善）** | [`backend/audio/README.md` L79-L90](../../../backend/audio/README.md#L79-L90) に結果と実音声E2E未実施理由が記録されているが、評価文12件が非公開で再現不能（`[M-05]`）。 |
| 11 | 関連するドキュメントが更新されている。 | **未達成** | [`backend/audio/README.md`](../../../backend/audio/README.md) の削除仕様記述に実装との矛盾があり（`[M-03]`）、かつ [`docs/v1.01/dictionary.md`](../dictionary.md) が未コミット（Git上0バイト、`[H-01]`）。 |

---

## 5. 参考事項（v1.1検討・本変更対象外の設計課題）

以下は v1.0 からの既存アルゴリズム・設計に起因する事項であり、v1.01 の変更禁止事項（[`dictionary.md` L35-L47, L154](../dictionary.md#L35-L47)「既存の判定アルゴリズムの変更によって対応しないこと」）に従い v1.01 の実装不備とは明確に区別して記録する。

1. **「疑問詞＋終助詞『の』」構文が既定閾値下でターン終了候補（`is_turn_candidate`）にならない既存スコアリング構造**:
   - [`classifier.py` L254](../../../backend/audio/turn_taking/classifier.py#L254) で `interrogative_words` が作用するのは文末が終助詞 `"の"` で疑問符 `?` が付かない発話（例: `"どうするの"`、`"誰が担当なの"`、`"どなたが担当なの"`）のみであるが、日本語文法上 `"の"` の直前の述語・助動詞は**連体形**（`連体形-一般`）となるため、[`classifier.py` L148-L166](../../../backend/audio/turn_taking/classifier.py#L148-L166) の終止形判定（`終止形*`）に一致せず基礎スコアが `0.0` になる。結果として `FINAL_PARTICLE (0.20) + QUESTION (0.30) = 0.50` に留まり、`audio.turn_taking.threshold = 0.60` および `decision.turn_score_threshold = 0.70` を下回る。v1.1 で疑問発話による帽子起動を強化する場合は、連体形＋疑問終助詞の基礎スコア扱い、および `"〜かな"`・不定表現（`"誰か〜"` / `"どなたでも〜"`）の文脈判定をアルゴリズム側で見直す必要がある。
2. **単一形態素照合による複合フレーズ非対応**:
   - [`dictionary.md` L158-L164](../dictionary.md#L158-L164) に例示された `"他には"`（`UNKNOWN`, score `0.0`）や `"大丈夫かな"`（`形状詞`＋`か`＋`な`, score `0.20`）のような複数形態素からなる発言促進・確認フレーズは、現行の単一トークン集合照合では扱えない。v1.1 でフレーズ辞書や連語パターン照合を導入する場合に対応対象となる。
3. **実機用設定とリポジトリ既定設定の分離機構、および `pytest` カバレッジ対象**:
   - [`v1.0-final-reviewed.md` L39-L59](../../v1.0/review/v1.0-final-reviewed.md#L39-L59) でも指摘されているとおり、環境変数等でローカル設定ファイルを切り替える仕組みがないことが `[H-01]` の再発要因となっている。また [`pyproject.toml` L41](../../../backend/pyproject.toml#L41) の既定カバレッジ対象が `--cov=app` のみで `--cov=audio` が含まれていない。

---

## 6. 総合判定

**判定: `REQUEST CHANGES`**

- コミット済みの辞書外部化ロジック自体は簡潔で、v1.0 のアーキテクチャ・責務分離・通信仕様を一切破壊しておらず Critical な回帰はない。
- ただし、① 現作業ツリーの未コミット状態（[`backend/config.toml`](../../../backend/config.toml) による標準 `pytest` 5件失敗と [`docs/v1.01/dictionary.md`](../dictionary.md) の未コミット：`[H-01]`）、② import 時I/Oと辞書注入不可構造（`[M-01]`）、③ `vocabulary.py` の未知キー・前後空白バリデーション不足（`[M-02]`）、④ 残存ハードコード語彙6語と README の削除・単一トークン仕様説明の乖離（`[M-03]`）、⑤ 追加語彙 `へえ` の正規化カテゴリ配置とネガティブテスト／比較実験の再現性不足（`[M-04]`、`[M-05]`）を修正したうえでの統合を求める。いずれも局所的かつ小規模な修正で解消可能である。

# バックエンド・音声処理・マルチセンサ基盤 単体テスト手順書

- バージョン：v0.1
- 作成日：2026-12-08
- プロジェクト：P2HACKS2026 チーム hardies（`pre-05`）
- 対象範囲：
  - バックエンド共通基盤（`backend/app/`）
  - マルチセンサ並行処理基盤・音声イベントAPI（`EventDispatcher`、`SensorStateStore`、`lifecycle`、`REST / WebSocket`）
  - 音声処理パイプライン（`backend/audio/`：Silero VAD、WeSpeaker、Faster Whisper Small INT8、SudachiPy ターン終了候補判定）

---

## 1. 目的とテスト区分

本手順書は、画像認識（Vision）・IMU・センサーフュージョン・ESP32実機との全体結合テストに進む前段階（v0.1）として、現在のバックエンド実装を単体で検証するための標準手順を定義する。

テストは以下の4区分で構成する。

| 区分 | 目的 | 実マイク・外部通信 |
|---|---|---|
| **手順1：静的解析・依存整合性検査** | ロックファイル整合・型/構文/フォーマット規約違反の検出 | 不要 |
| **手順2：自動単体・コンポーネントテスト** | `pytest` による各モジュール・異常系・バックプレッシャー・TCP WebSocket の自動検証（全133件） | 不要（オフライン実行可） |
| **手順3：既定設定（音声無効）起動テスト** | マイク・モデル非存在環境での安全なサーバー起動および無効時API応答の確認 | 不要 |
| **手順4：Docker コンテナスモークテスト** | 本番用コンテナイメージのビルドと `/health` 応答の確認 | 不要 |
| **手順5：実マイク単体動作テスト** | ホストOS＋実マイク入力による VAD・話者識別・ASR・ターン判定・REST/WS 配信の単体確認 | **必要**（初回のみモデルDL要） |

> **注意**：手順1〜手順4はマイク非搭載環境・CI環境・DevContainer（Docker実行を除く）でも実行可能である。手順5のみホストOS上で実マイクを接続して実施する。

---

## 2. 前提条件と事前準備

### 2.1 必須ツール

- Python 3.13（`>=3.13,<3.14`）
- `uv`
- Docker（手順4を実施する場合）
- PortAudio ランタイムおよび 16 kHz・モノラル入力対応マイク（手順5を実施する場合。Ubuntu/Debian では `sudo apt-get install -y libportaudio2`）

### 2.2 依存関係の同期

リポジトリルートから `backend/` へ移動し、ロックファイルに従って仮想環境を同期する。

```bash
cd backend
uv sync --locked
```

---

## 3. 手順1：静的解析・依存関係整合性検査

`backend/` ディレクトリ内で以下を順に実行する。

```bash
uv lock --locked 2>/dev/null || uv lock --check
uv pip check
uv run --locked ruff check .
uv run --locked ruff format --check .
```

### 合格基準

- `uv lock --check`：終了コード `0`（`pyproject.toml` と `uv.lock` に差分がないこと）
- `uv pip check`：`All installed packages are compatible` と表示されること
- `ruff check .`：`All checks passed!` と表示され、警告・エラーが `0` 件であること
- `ruff format --check .`：全ファイルがフォーマット済み（差分なし）であること

---

## 4. 手順2：自動単体・コンポーネントテスト（pytest）

### 4.1 全テスト一括実行

`backend/` ディレクトリ内で以下を実行する。

```bash
uv run --locked pytest -v
```

`audio/` パッケージも含めたカバレッジを確認する場合は以下を実行する。

```bash
uv run --locked pytest --cov=app --cov=audio --cov-report=term-missing
```

### 4.2 領域別の単体テスト実行コマンド

開発・デバッグ時に対象領域のみを個別実行する場合は以下を使用する。

```bash
# 1) バックエンド共通基盤のみ（設定・ヘルスチェック・帽子状態管理・OpenCV/MediaPipe依存）
uv run --locked pytest tests/test_config.py tests/test_health.py tests/test_state.py tests/test_smoke.py -v

# 2) マルチセンサ並行処理基盤・音声REST/WebSocket APIのみ
uv run --locked pytest tests/test_dispatcher.py tests/test_sensor_state.py tests/test_lifecycle.py tests/test_audio_api.py tests/test_sensor_integration.py -v

# 3) 音声処理パイプライン単体テストのみ（設定・VAD・形態素解析・特徴分類・ターン判定・ASRワーカー・AudioService）
uv run --locked pytest tests/audio/ -v
```

### 4.3 自動テスト対象一覧（全17ファイル・133ケース）

| 領域 | テストファイル | 主な検証内容 |
|---|---|---|
| 共通基盤 | `tests/test_config.py` | TOML読込、Pydantic厳格検証、不正値拒否、カレントディレクトリ非依存性 |
| 共通基盤 | `tests/test_health.py` | `GET /health`、OpenAPI (`/docs`, `/redoc`, `/openapi.json`)、ログレベル設定 |
| 共通基盤 | `tests/test_state.py` | `HatStateStore` の登録・取得・更新・削除、タイムゾーン正規化、防御的コピー |
| 共通基盤 | `tests/test_smoke.py` | `opencv-contrib-python` / `mediapipe` インポート整合性、最小ヘルスチェック |
| マルチセンサ基盤 | `tests/test_dispatcher.py` | `SensorEvent` 不変性検査、ファンアウト配送、ソースフィルタ、ソース別有界キュー破棄、ラウンドロビン取り出し |
| マルチセンサ基盤 | `tests/test_sensor_state.py` | `SensorStateStore` の非破壊取得、`(source, sensor_id)` 分離、古い `occurred_at` による巻き戻り防止、`waiting` / `stopped` 区別 |
| マルチセンサ基盤 | `tests/test_lifecycle.py` | イベントループ外での `start()` / `stop()` 実行、起動途中失敗時のクリーンアップ、停止失敗時の非同期リソース解放 |
| マルチセンサAPI | `tests/test_audio_api.py` | `/audio/status`、`/audio/latest`（200 / 204 / 503・非破壊性）、異常停止検知（`error` 遷移）、`lifespan` 前状態、**実 `uvicorn.Server` TCP WebSocket 配信** |
| マルチセンサ統合 | `tests/test_sensor_integration.py` | Audio(2Hz)・Vision(30Hz)・IMU(100Hz) 同時発行下でのマルチセンサ購読（低頻度Audio保護）・低速WS隔離・ピア切断競合・残存タスクゼロ |
| 音声処理 | `tests/audio/test_audio_config.py` | `[audio]` 設定の後方互換性、既定値（`enabled = false`）、重み上書き、不正設定値拒否 |
| 音声処理 | `tests/audio/test_vad.py` | `VadSegmenter` の Pre-roll・Tail保持、無音/極短発話破棄、`max_duration` 強制分割、フレーム欠落時リシンク |
| 音声処理 | `tests/audio/test_analyzer.py` | SudachiPy 形態素解析、終止形判定、空文字・記号のみ入力、疑問符・句読点検出 |
| 音声処理 | `tests/audio/test_classifier.py` | 10種類の言語的特徴（体言止め・終止形・丁寧・終助詞・疑問・継続・相づち・フィラー等）の分類規則 |
| 音声処理 | `tests/audio/test_detector.py` | 基礎スコア最大値採用（重複加算防止）、`[0.0, 1.0]` クランプ、候補判定・無効発話除外 |
| 音声処理 | `tests/audio/test_audio_worker.py` | 独立プロセスASRワーカーの異常終了（exit code）検知、リクエストキュー満杯時の即時拒否と破棄計上 |
| 音声処理 | `tests/audio/test_audio_service.py` | イベントキュー満杯時の最古破棄、ASR失敗時および `max_duration` 分割時のターン候補除外 |
| 音声処理 | `tests/audio/test_audio_integration.py` | 音声無効時の初期化スキップ、疑似マイク→VAD→話者識別→ASR→Sudachi→WS/REST 一貫パイプライン、マイク初期化失敗時の解放、非ブロッキングフレーム破棄 |

### 合格基準

- 全 **133 passed**（失敗 `0` 件・エラー `0` 件）で完了すること。

---

## 5. 手順3：既定設定（音声無効）でのサーバー単体起動テスト

コミット対象の既定設定（`backend/config.toml` の `[audio] enabled = false`）のまま、マイクやモデルに一切アクセスせずバックエンドが起動し、各APIが仕様どおり応答することを確認する。

### 5.1 サーバーの起動（ターミナル1）

```bash
cd backend
uv run --locked uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

### 5.2 API・WebSocket 応答確認（ターミナル2）

```bash
# 1) ヘルスチェック -> HTTP 200 {"status":"ok"}
curl -i http://127.0.0.1:8000/health

# 2) 音声ステータス -> HTTP 200 {"enabled":false,"running":false,"status":"disabled","events_published":0,"events_dropped":0}
curl -i http://127.0.0.1:8000/audio/status

# 3) 最新音声イベント -> HTTP 503 {"detail":"Audio is disabled"}
curl -i http://127.0.0.1:8000/audio/latest

# 4) WebSocket 接続拒否確認 -> ハンドシェイクが拒否（InvalidStatus / HTTP 403 等）されること
cd backend
uv run --locked python -c '
import asyncio
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, ConnectionClosed

async def main():
    try:
        async with connect("ws://127.0.0.1:8000/ws/audio", proxy=None):
            raise SystemExit("NG: 音声無効時にWebSocket接続が許可されました")
    except (InvalidStatus, ConnectionClosed) as e:
        print("OK: 音声無効時のWebSocket拒否を確認 ->", type(e).__name__, e)

asyncio.run(main())
'
```

確認後、ターミナル1で `Ctrl+C` を押してサーバーを停止する。

---

## 6. 手順4：Docker コンテナスモークテスト

**リポジトリルート**（`pre-05/`）で以下を実行し、本番用 Dockerfile でのイメージビルドおよび既存 CI と同一のスモークテストを検証する。

```bash
docker build -t p2hacks-backend:smoke backend
bash .github/smoke-container.sh p2hacks-backend:smoke
```

### 合格基準

- `docker build` がエラーなく完了すること。
- `.github/smoke-container.sh` が `{"status":"ok"}` を出力し、終了コード `0` で終了すること。

---

## 7. 手順5：実マイクを用いた音声処理・API単体実機テスト（ホストOS）

ホストOSに接続された実マイクから日本語音声を入力し、音声処理パイプラインおよび REST / WebSocket 配信が単体で正常稼働することを確認する。

### 7.1 マイク入力デバイスの確認

`backend/` ディレクトリ内で利用可能な入力デバイス一覧を確認する。

```bash
cd backend
uv run --locked python -m sounddevice
```

- 入力チャンネル（`in`）を持つデバイスが存在することを確認する。
- OS既定の入力デバイスを使う場合は `device` 設定は不要。特定のデバイス番号を使う場合のみ、`backend/config.toml` の `[audio.microphone]` に `device = <番号>` を追記する。

### 7.2 `backend/config.toml` の一時変更

実機テスト中のみ、`backend/config.toml` の以下2箇所を変更する（文字起こし内容をターミナルログでも目視したい場合は `log_transcription = true` にする）。

```toml
[audio]
enabled = true
```

```toml
[audio.debug]
log_events = true
log_transcription = true
```

> **重要**：テスト終了後は必ず `enabled = false`、`log_events = false`、`log_transcription = false`（および追加した `device` 指定）を元に戻すこと。

### 7.3 バックエンドの起動（ターミナル1）

NumPy (OpenBLAS) の暗黙的なスレッド過剰生成を抑止するため、`OPENBLAS_NUM_THREADS=1` を付与し、`--reload` を付けずに単一ワーカーで起動する。

```bash
cd backend
OPENBLAS_NUM_THREADS=1 uv run --locked uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

#### 起動時の確認ポイント

- 初回起動時は Hugging Face Hub から Faster Whisper Small（`Systran/faster-whisper-small`）および WeSpeaker（`onnx-community/wespeaker-voxceleb-resnet34-LM`）が `~/.cache/huggingface/hub` に自動取得される。
- 以下の初期化完了ログが順に出力され、エラーなく起動完了すること：
  - `ASR small ready (load ...s, warmup ...s)`
  - `Silero VAD ready`
  - `WeSpeaker ready`
  - `Sudachi turn-taking detector ready`
  - `Microphone connected`
  - `Audio service started`
  - `Application started`

### 7.4 発話前の待機状態確認（ターミナル2）

マイクに向かって話す前に以下を実行する。

```bash
# status が "waiting"、enabled: true, running: true であること
curl -s http://127.0.0.1:8000/audio/status

# 初回発話前は HTTP 204 No Content が返ること
curl -i http://127.0.0.1:8000/audio/latest
```

### 7.5 WebSocket リアルタイム受信クライアントの起動（ターミナル2）

ターミナル2で以下の受信スクリプトを起動したままにし、リアルタイム配信を観測する。

```bash
cd backend
uv run --locked python -c '
import asyncio, json
from websockets.asyncio.client import connect

async def main():
    async with connect("ws://127.0.0.1:8000/ws/audio", proxy=None) as ws:
        print("Connected to ws://127.0.0.1:8000/ws/audio (Ctrl+C to stop)")
        async for message in ws:
            ev = json.loads(message)
            p = ev["payload"]
            print(
                f"[{ev[\"event_id\"][:8]}] speaker={p[\"speaker_id\"]}({p[\"cluster_key\"]}) "
                f"text={p[\"text\"]!r} features={p[\"features\"]} "
                f"score={p[\"turn_score\"]:.2f} candidate={p[\"is_turn_candidate\"]} "
                f"latency={p[\"latency_ms\"]:.1f}ms (endpoint={p[\"endpoint_delay_ms\"]:.1f}ms, asr={p[\"asr_latency_ms\"]:.1f}ms)"
            )

asyncio.run(main())
'
```

### 7.6 発話シナリオ別の動作確認

マイクに向かって以下の4パターンを発話し、ターミナル2（WebSocket出力）およびターミナル1（サーバーログ）を確認する。

| # | テスト発話例 | 期待される確認結果 |
|---|---|---|
| 1 | **「今日は大学に行きます」**（発話後に0.3秒以上無音にする） | `is_valid=True`、`POLITE_END` 等の特徴が抽出され、`turn_score >= 0.60`、`is_turn_candidate=True` となること。 |
| 2 | **「うん」** または **「えーと」** | `is_backchannel=True` または `is_filler=True` と判定され、`is_turn_candidate=False`（ターン終了候補から除外）となること。 |
| 3 | **「それを実装して」** または **「面白いけど」** | `CONTINUATION` が抽出され、`turn_score < 0.60`、`is_turn_candidate=False` となること。 |
| 4 | **異なる2名の話者**（または声の高さを変えて2パターン）で交互に1秒以上発話 | `cluster_key`（`c1`, `c2`）が分離され、`speaker_id`（`person1`, `person2`）が付与されること。 |

あわせて、各発話の遅延指標（`latency_ms`、`endpoint_delay_ms`、`asr_latency_ms`）を確認する：
- `endpoint_delay_ms` が概ね数百ms前後、`latency_ms` が数百ms〜数秒の自然な範囲にあること（数万msなどの異常値になっていないこと）。
- 発話中も別ターミナルから `curl -s http://127.0.0.1:8000/health` が遅延なく `{"status":"ok"}` を返すこと。

### 7.7 REST API 非破壊取得の確認（ターミナル3 または WS停止後）

発話イベントが1件以上生成された状態で以下を実行する。

```bash
# 2回連続で呼び出し、同じ最新イベント（HTTP 200）が消費されずに返ること
curl -s http://127.0.0.1:8000/audio/latest
curl -s http://127.0.0.1:8000/audio/latest

# status が "running" に遷移し、events_published >= 1 となっていること
curl -s http://127.0.0.1:8000/audio/status
```

### 7.8 停止・リソース解放確認と設定ファイルの復元

1. ターミナル2の WebSocket クライアントを `Ctrl+C` で停止し、ターミナル1に `Audio WebSocket disconnected (0 subscribers)` が出力されることを確認する。
2. ターミナル1の Uvicorn を `Ctrl+C` で停止し、`Audio service stopped` → `Event dispatcher stopped` → `Application stopped` が順に出力されてプロセスが終了することを確認する。
3. **設定ファイルの復元（必須）**：`backend/config.toml` の変更を元に戻し、`git diff backend/config.toml` で意図しない有効化が残っていないことを確認する。
   - `[audio]`：`enabled = false`
   - `[audio.debug]`：`log_events = false`、`log_transcription = false`

---

## 8. v0.1 単体テスト合否チェックリスト

- [ ] 手順1：`uv lock --check`、`uv pip check`、`ruff check .`、`ruff format --check .` がすべて成功した
- [ ] 手順2：`uv run --locked pytest -v` で全133件が PASS した
- [ ] 手順3：既定設定（`audio.enabled = false`）でサーバーが起動し、`/health` (200)・`/audio/status` (`disabled`)・`/audio/latest` (503)・`/ws/audio` (接続拒否) が仕様どおり動作した
- [ ] 手順4：Docker イメージビルドおよび `.github/smoke-container.sh` が成功した
- [ ] 手順5（実機環境）：実マイク発話から `WS /ws/audio` 配信および `GET /audio/latest` 非破壊取得が確認できた
- [ ] 手順5（実機環境）：ターン終了候補・相づち/フィラー除外・継続表現除外・2話者識別・正常な遅延計測値が確認できた
- [ ] 手順5（実機環境）：終了時にマイクとASRワーカープロセスが正常解放され、`backend/config.toml` を `enabled = false` に戻した

---

## 9. トラブルシューティング

| 症状 | 主な原因と対処 |
|---|---|
| `OSError: PortAudio library not found` | ホストOSに PortAudio が未導入。Ubuntu/Debian では `sudo apt-get update && sudo apt-get install -y libportaudio2` を実行する。 |
| マイク接続時に `Invalid sample rate` / `Invalid number of channels` | ALSA の `hw:X,Y` を直接番号指定すると 16kHz モノラル非対応のマイクで失敗する場合がある。`device` 指定を外して OS 既定（PipeWire / PulseAudio 経由の `default`）を使用するか、リサンプリング対応デバイスを選択する。 |
| 初回起動時にモデルロードエラー／タイムアウト | 初回のみ Hugging Face Hub への通信が必要。ネットワーク接続を確認するか、キャッシュ取得済み環境では `HF_HOME` / `HF_HUB_CACHE` のパスを確認する（取得済みなら `HF_HUB_OFFLINE=1` でオフライン起動可能）。 |
| `latency_ms` や `endpoint_delay_ms` が数万ms以上に跳ねる | 選択したマイクデバイスのドライバ／ホストAPIが PortAudio の `inputBufferAdcTime` を `0.0` で返している可能性がある。`device` 指定を外して既定の ALSA `default` デバイスに切り替えて再確認する。 |
| CPU使用率やスレッド数が想定より高い | 起動コマンドに `OPENBLAS_NUM_THREADS=1` が付いているか、`--workers 1` になっているか、`--reload` を外しているかを確認する。 |

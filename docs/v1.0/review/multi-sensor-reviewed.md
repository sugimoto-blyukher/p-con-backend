# コードレビュー報告：マルチセンサ並行処理基盤およびAPI実装

- レビュー実施日：2026-12-08
- 対象ブランチ：`dev/audio-poc`（未コミット変更一式を含む）
- 準拠規約・仕様：`AGENTS.md`、`backend/AGENTS.md`、`GEMINI.md`、`docs/multi-sensor.md`、`docs/backend-base.md`、`docs/audio-poc.md`

---

## 概要

`EventDispatcher`・`SensorStateStore`・`_bridge_audio` の非同期設計およびライフサイクル管理の骨格は明快かつ簡潔に実装されていますが、以下の統合を阻害する重大な問題（P1）が2件確認されたため、最終判定は **FAIL** とします。

1. **実Uvicornサーバー上で WebSocket (`WS /ws/audio`) が HTTP 404 となり一切接続できない依存関係欠落（[P1-1]）**
2. **`backend/config.toml` の `audio.enabled = true` への変更および既存テスト3件の検証条件緩和（[P1-2]）**

---

## 1. 指摘事項（静的解析および非破壊再現で確認された確定不具合・重要度順）

### [P1-1] WebSocketプロトコル依存ライブラリ未導入により、実Uvicornサーバー上で `WS /ws/audio` が一切接続できない

- **Severity**: P1 — High
- **問題の概要**: `backend/pyproject.toml` / `backend/uv.lock` に Uvicorn 用の WebSocket プロトコル実装（`websockets` または `wsproto`）が含まれていないため、実 Uvicorn サーバー起動時に `WS /ws/audio` へのすべての接続が `Unsupported upgrade request`（HTTP 404 Not Found）で拒否される。
- **ファイルパスおよび行番号**:
  - `backend/pyproject.toml`（L5-L20）
  - `backend/app/api/audio.py`（L71-L95）
  - `backend/tests/test_audio_api.py`（L30-L35）
  - `backend/tests/test_sensor_integration.py`（L42-L55）
- **問題が発生する条件**:
  - `uv run uvicorn app.main:app`、`uv run python -m app.main`、または Docker コンテナ上でサーバーを起動し、実際の WebSocket クライアントから `ws://localhost:8000/ws/audio` へ接続した場合（100%再現）。
- **技術的根拠**:
  - `backend/pyproject.toml` では素の `"uvicorn"` のみが指定されており、`websockets` も `wsproto` も導入されていないため、`uvicorn.config.Config.ws_protocol_class` が `None` となる。
  - Uvicorn の `H11Protocol._should_upgrade_to_ws()` は `self.ws_protocol_class is None` のとき `False` を返し、Upgrade 要求を通常の HTTP リクエスト（`scope["type"] = "http"`）として扱うため、`@router.websocket("/ws/audio")` に到達せず HTTP 404 を返す。
  - 実際に `uvicorn.Server` をローカルポートで起動して TCP ソケット経由で WebSocket ハンドシェイクを送信したところ、以下の警告とともに `HTTP/1.1 404 Not Found` が返ることを実測確認した。
    ```text
    WARNING:  Unsupported upgrade request.
    WARNING:  No supported WebSocket library detected. Please use "pip install 'uvicorn[standard]'", or install 'websockets' or 'wsproto' manually.
    ```
  - 既存の自動テストは `TestClient.websocket_connect()` および直接 ASGI `app({"type": "websocket", ...})` を呼び出しており、Uvicorn の HTTP Upgrade プロトコル層をバイパスするためこの不具合を検知できていない。
- **影響範囲**:
  - 本タスクの主要要件である `WS /ws/audio`（`docs/multi-sensor.md` 14節、`backend/README.md` L39）がローカル実環境および Docker 環境で完全に動作不能となる。
- **最小限の修正方針**:
  - `backend/` で `uv add websockets`（または `wsproto`）を実行して依存関係と `uv.lock` を更新し、実 `uvicorn.Server`（または `ws_protocol_class is not None`）を経由した WebSocket 接続テストを1件追加する。

---

### [P1-2] `config.toml` の `audio.enabled` が `true` に変更され、既存テスト3件の検証条件が緩和されている

- **Severity**: P1 — High
- **問題の概要**: `backend/config.toml` の `audio.enabled` が `false` から `true` に変更されており、それに伴う既定設定での起動テスト失敗を回避するために既存テスト3ファイルの検証条件が緩和・書き換えられている。
- **ファイルパスおよび行番号**:
  - `backend/config.toml`（L11-L12）
  - `backend/tests/audio/test_audio_config.py`（L16-L17）
  - `backend/tests/test_health.py`（L11-L17, L63-L73）
  - `backend/tests/audio/test_audio_integration.py`（L120-L134）
- **問題が発生する条件**:
  - `.devcontainer` 環境（`.devcontainer/Dockerfile` には `libportaudio2` 未導入・マイクデバイスなし）、CI 環境、またはマイク非接続／推論モデル未キャッシュの他担当者の開発機で、標準コマンド（`uv run uvicorn app.main:app` 等）によりバックエンドを起動した場合。
- **技術的根拠**:
  - `docs/multi-sensor.md` 12節（L396）「`audio.enabled = false` の既存デフォルトを変更しない」、`docs/audio-poc.md` 10.1節（L586-L588）、および `AGENTS.md`「既存テストの検証条件を不当に緩和しない」に違反している。
  - `backend/tests/audio/test_audio_config.py`（L16-L17）では `assert load_config(DEFAULT_CONFIG_PATH).audio == AudioConfig()` が `AudioConfig(enabled=configured.enabled)` という `enabled` に関する恒真式へ緩和されている。
  - `backend/tests/test_health.py`（L15-L17, L71-L73）および `backend/tests/audio/test_audio_integration.py`（L128-L130）では引数なしの `create_app()` が空の一時 TOML ファイル指定へ差し替えられており、リポジトリ既定の `backend/config.toml` を用いた起動安全性検証が無効化されている。
- **影響範囲**:
  - DevContainer や他開発者（画像認識・IMU・フロントエンド担当）の環境でバックエンドを起動した瞬間に、PortAudio 未導入エラー・マイク接続エラー・約270MBの初回モデルダウンロード待機／失敗によりサーバー全体が起動不能となる。
- **最小限の修正方針**:
  - `backend/config.toml`（L12）を `enabled = false` に戻し、`backend/tests/audio/test_audio_config.py`、`backend/tests/test_health.py`（`/openapi.json` のパス追加分を除く）、`backend/tests/audio/test_audio_integration.py`（L120-L134）の `create_app()` デフォルト設定検証を元に戻す。

---

### [P2-1] 複数センサ購読時に共有FIFOキュー上で高頻度センサ（IMU/Vision）が低頻度センサ（Audio）を押し出して消失させる

- **Severity**: P2 — Medium
- **問題の概要**: `Subscription` が購読対象の全センサ種別を単一の共有 FIFO `asyncio.Queue` に格納して単純な `drop_oldest` を行うため、`dispatcher.subscribe()`（`sources=None` 等）を用いるマルチセンサ購読者（将来の Sensor Fusion 等）が約0.5秒遅延しただけで、100Hz IMU / 30Hz Vision が 2Hz 以下の Audio イベントを完全に押し出して消失させる。また統合テストにマルチセンサ購読者が存在せず、この圧迫挙動が検証されていない。
- **ファイルパスおよび行番号**:
  - `backend/app/core/dispatcher.py`（L22-L58）
  - `backend/tests/test_sensor_integration.py`（L64-L129）
- **問題が発生する条件**:
  - 複数の `SensorSource`（例：`sources=None` や `{AUDIO, VISION, IMU}`）を単一 `Subscription` で購読するコンシューマ（`docs/multi-sensor.md` 4節の `Fusion Queue`）が存在し、その処理が一時的に滞留（既定 `subscriber_queue_size = 64` で `64 / (100 + 30) ≈ 0.49秒` 以上）した場合。
- **技術的根拠**:
  - 単一センサ専用購読（`/ws/audio` の `{SensorSource.AUDIO}`）では発行時にソースフィルタリングされるため圧迫は起きない。
  - 一方、複数センサ購読では `Subscription._deliver()` が `SensorSource` を区別せず `self._queue.get_nowait()` で先頭要素を破棄する。発話終了イベント（数秒に1件のターン終了候補判定）の直後に IMU(100Hz)＋Vision(30Hz) が約492ms流入するだけで64枠すべてが高頻度センサで埋まり、Audio イベントが0件になる。
  - さらに `backend/tests/test_sensor_integration.py`（L108-L118）では Audio(2Hz)・Vision(30Hz)・IMU(100Hz) の計159件を発行しているが、購読者が `/ws/audio`（Audio専用）の2接続しか存在せず（`delivered=6`、Vision/IMU の購読者は0）、マルチセンサ購読下での圧迫耐性（`docs/multi-sensor.md` 16.5節）が検証されていない。
- **影響範囲**:
  - 将来 Sensor Fusion が `backend/README.md`（L50）の案内どおり `dispatcher.subscribe()` で複数センサを購読した際、わずかな負荷スパイクで音声ターン終了候補イベントを取りこぼす。
- **最小限の修正方針**:
  - `Subscription` 内部を `SensorSource` 別の有界 `deque`＋ラウンドロビン取り出し（または満杯時に同一 `event.source`／最多数ソースから最古を破棄する構造）にして高頻度センサが他センサの未読イベントを駆逐しないようにするか、複数センサ利用時はソース別に `subscribe({source})` を分離する設計へ統一する。あわせて `test_sensor_integration.py` にマルチセンサ購読者の検証を追加する。

---

### [P2-2] `SensorEvent` の実行時不変性検査 `_is_immutable()` が厳格すぎて標準的な不変型を拒否し統合障害を招く

- **Severity**: P2 — Medium
- **問題の概要**: `SensorEvent.__post_init__` の `_is_immutable()` が `type(value) in (...)` の厳密型一致と `not hasattr(value, "__dict__")` を強制しているため、`slots=True` なしの `@dataclass(frozen=True)`、`Enum` / `StrEnum`、OpenCV / MediaPipe / NumPy の数値スカラー（`np.float32` 等）を含む正当な不変ペイロードがすべて `TypeError` で実行時クラッシュする。
- **ファイルパスおよび行番号**:
  - `backend/app/core/events.py`（L11-L38）
- **問題が発生する条件**:
  - 画像認識（MediaPipe / OpenCV / NumPy）や IMU のイベントペイロードを `dispatcher.publish()` で発行する際、上記いずれかの型がフィールドに含まれていた場合。
- **技術的根拠**:
  - 実環境で以下がいずれも `TypeError: Sensor event payload must be immutable` で拒否されることを確認した：
    1. `@dataclass(frozen=True)`（`slots=True` 省略時は Python 標準仕様で `__dict__` を持つため L19 の `not hasattr(value, "__dict__")` が `False` となる。既存コードの `backend/audio/turn_taking/models.py` L67 `TokenInfo` もこの形式である）。
    2. `StrEnum` / `Enum`（サブクラスのため L12 の `type(value) in (..., str, ...)` が `False` となる）。
    3. `np.float32` / `np.int64` / `np.bool_`（MediaPipe や NumPy 演算が返す不変スカラー）。
    4. `datetime`、`UUID`、Pydantic の `ConfigDict(frozen=True)` モデル。
  - さらに IMU 100Hz＋Vision 30Hz 稼働時には毎秒130回以上 `fields()` / `getattr()` の再帰走査がイベントループ上で実行されるオーバーヘッドも生じる。
- **影響範囲**:
  - Vision / IMU モジュール統合時に正当な不変データモデルが実行時例外で弾かれ、統合およびトラブルシューティングを阻害する。
- **最小限の修正方針**:
  - `isinstance` ベースで `Enum`、`np.generic`、`datetime`、`UUID` 等を許容し frozen dataclass の `not hasattr(value, "__dict__")` 条件を外す（または型アノテーションと浅い検査にとどめ、毎イベントの深層リフレクションを簡素化する）。

---

### [P3-1] WebSocket送信と切断が同時競合した際に `WebSocketDisconnected(RuntimeError)` が未捕捉となる可能性

- **Severity**: P3 — Low
- **問題の概要**: クライアント切断とイベント送信が同一イベントループターンで競合した際、Starlette / Uvicorn が送出する `RuntimeError`（`WebSocketDisconnected` 等）が `except (WebSocketDisconnect, OSError, asyncio.QueueShutDown):` に捕捉されず ASGI 例外ログが出力され得る。
- **ファイルパスおよび行番号**:
  - `backend/app/api/audio.py`（L95-L100）
- **問題が発生する条件**:
  - イベント配信中にクライアントが突然切断し、`receiver` タスクの `websocket.disconnect` 受信直後（タスクキャンセル反映前）に `sender` タスクが `websocket.send_json()` を呼んだ場合。
- **技術的根拠**:
  - Starlette の `WebSocketDisconnected` は `WebSocketDisconnect` ではなく `RuntimeError` のサブクラスであり、Uvicorn の `websockets_impl.py`（L360）もクローズ後の送信に対して `RuntimeError` を送出する。
  - `finally:` ブロック（購読解除・タスクキャンセル・`gather`）は確実に実行されるためリソースリークは起きないが、Uvicorn に不要な `ERROR: Exception in ASGI application` トレースバックが出力される。
- **影響範囲**:
  - 切断競合時の不要なエラーログ出力のみ（リソース解放は正常）。
- **最小限の修正方針**:
  - `starlette.websockets.WebSocketDisconnected` を捕捉対象に追加するか、クライアント切断済み状態（`websocket.client_state is WebSocketState.DISCONNECTED`）での `RuntimeError` を無視する。

---

### [P3-2] `app.state.sensor_store` / `dispatcher` が `_build_app()` で初期化されておらず、`lifespan` 未実行時に `/audio/*` が HTTP 500 になる

- **Severity**: P3 — Low
- **問題の概要**: `hat_store` と異なり `sensor_store` と `dispatcher` が `lifespan()` 突入時まで `app.state` に設定されないため、`lifespan` を伴わない `httpx.ASGITransport(app=create_app())` 等から `/audio/status` や `/audio/latest` を呼ぶと `AttributeError`（HTTP 500）になる。
- **ファイルパスおよび行番号**:
  - `backend/app/main.py`（L25-L31）
  - `backend/app/core/lifecycle.py`（L76-L80）
  - `backend/app/api/dependencies.py`（L16-L24）
- **問題が発生する条件**:
  - `backend/tests/test_smoke.py`（L19）や `backend/tests/test_health.py`（L42）と同様に、`lifespan_context` を通さずに `create_app()` インスタンスへリクエストを送った場合。
- **技術的根拠**:
  - `docs/backend-base.md` 7.1節（L222）では、`Lifespan` 実行前でもアプリインスタンス単位で独立した状態検証を行えるよう状態管理インスタンスの生成と `app.state` 格納を `create_app()`（`_build_app()`）内で完了させる方針としている。
- **影響範囲**:
  - 本番 Uvicorn 起動時は `lifespan` が先に実行されるため実害はないが、基盤設計方針との一貫性およびテスト容易性に影響する。
- **最小限の修正方針**:
  - `_build_app()` 内で初期 `SensorStateStore`（`_AUDIO` 登録済み）と `EventDispatcher` を生成して `application.state` に格納する。

---

## 2. 重点検証観点の評価（問題なしと確認した項目）

- **スレッド安全性・デッドロック・イベントループ非ブロッキング**:
  - `AudioService` の生成・`start()`・`stop()` はすべて `asyncio.to_thread()` でイベントループ外へオフロードされ、`backend/app/core/lifecycle.py`（L30-L37）の `_run_audio_operation` で `asyncio.shield` によりキャンセル時の起動・停止競合も防止されている。
  - `backend/audio/service.py`（L119-L129）の `poll_event()` もロック保持区間が `deque.popleft()` のみに短縮され、`_bridge_audio` は `max_batch_size=32` の上限付きポーリング＋`asyncio.sleep(0.01)` で動作するため、ビジーループ・デッドロック・イベントループ阻害はない。
  - なお将来 Vision / IMU 担当者が誤ってワーカースレッドから直接 `dispatcher.publish()` を呼ぶミスを早期検知するため、`EventDispatcher` にイベントループスレッド検証（不一致時の即時 `RuntimeError`）を追加しておくとより安全である。
- **イベント消費競合・配送漏れ・重複配送・タイムスタンプ整合性**:
  - `AudioService.poll_event()` の呼び出し元は `_bridge_audio` のみに一元化され、`GET /audio/latest` は `SensorStateStore` のスナップショットを非破壊参照するため消費競合は発生しない。
  - `occurred_at = event.speech_end_t` と `published_at = perf_counter()` が明確に分離され、ASR完了順が発話順と前後しても `SensorStateStore.record()` は `event.occurred_at >= latest.occurred_at` により最新状態の巻き戻りを防ぎつつ、購読キューには全イベントを配送する。
  - `AudioService` 異常停止時も `_bridge_audio` は残存キューを吸い上げてから `SensorStatus.ERROR` (`audio_service_stopped`) に遷移し、起動失敗・停止失敗時も `finally` でブリッジタスクと全購読キューが確実に解放される。
- **外部入力APIの不要性**:
  - エッジサーバー上での直接取得・処理構成に合致しており、不要な外部音声・映像入力APIは追加されていない。

---

## 3. 実機検証が必要な事項（静的解析・モック検証との区別）

以下はコードおよび自動テストのみでは確定できず、実機での検証が必要な項目です。

1. **実マイク・実推論ワーカー稼働下での `_bridge_audio` 配信遅延と WebSocket ストリーミング（[P1-1] 修正後）**:
   - 実マイク入力 → VAD → WeSpeaker → Faster Whisper → `_bridge_audio`（10ms周期）→ `WS /ws/audio` クライアント受信までのエンドツーエンド遅延および連続発話時の安定性確認。
2. **PortAudio `time_info` タイムスタンプの実機確認**:
   - `backend/audio/microphone.py`（L28-L29）の `time_info.currentTime - time_info.inputBufferAdcTime` について、実機で特に `PulseAudio` ホストAPI配下のマイク番号を指定した際、`occurred_at`（`speech_end_t`）が起動時刻付近に巻き戻って `GET /audio/latest` の更新判定や `latency_ms` が異常値にならないかの実測確認。
3. **Docker ビルドおよびコンテナスモークテスト**:
   - [P1-1]・[P1-2] 修正後に `docker build -t p2hacks-backend:smoke backend` および `bash .github/smoke-container.sh p2hacks-backend:smoke` が成功することの確認。
4. **Vision（30Hz）・IMU（100Hz）実処理統合時の 8コア16スレッド CPU 負荷**:
   - OpenBLAS 等の暗黙的スレッド生成（`OPENBLAS_NUM_THREADS=1` の有無）を含め、実推論並列稼働時に音声処理キュー滞留やイベントループ遅延が起きないことの実測確認。

---

## 4. レビューサマリー・最終判定

### レビュー対象範囲
- **変更ファイル（13件）**:
  - `backend/README.md`
  - `backend/app/api/dependencies.py`
  - `backend/app/api/router.py`
  - `backend/app/config.py`
  - `backend/app/main.py`
  - `backend/audio/README.md`
  - `backend/audio/config.py`
  - `backend/audio/service.py`
  - `backend/config.toml`
  - `backend/tests/audio/test_audio_config.py`
  - `backend/tests/audio/test_audio_integration.py`
  - `backend/tests/test_config.py`
  - `backend/tests/test_health.py`
- **新規ファイル（12件）**:
  - `backend/app/api/audio.py`
  - `backend/app/core/dispatcher.py`
  - `backend/app/core/events.py`
  - `backend/app/core/lifecycle.py`
  - `backend/app/core/sensor_state.py`
  - `backend/tests/conftest.py`
  - `backend/tests/test_audio_api.py`
  - `backend/tests/test_dispatcher.py`
  - `backend/tests/test_lifecycle.py`
  - `backend/tests/test_sensor_integration.py`
  - `backend/tests/test_sensor_state.py`
  - `docs/multi-sensor.md`
- **参照した既存コード**:
  - `backend/app/core/state.py`, `backend/app/core/models.py`, `backend/audio/*`, `backend/pyproject.toml`, `backend/Dockerfile`, `.devcontainer/Dockerfile`, `.github/workflows/ci.yml`

### 実行したテストとその結果

| 検証項目 | 実行内容 | 結果 |
|---|---|---|
| 依存関係互換性検証 | `uv pip check` | **成功**（67 packages compatible） |
| Linter静的解析 | `ruff check --no-cache .` | **成功**（違反0件） |
| フォーマット検査 | `ruff format --no-cache --check .` | **成功**（51 files already formatted） |
| 自動単体・統合テスト | `pytest -p no:cacheprovider --no-cov -v` | **成功**（全127件 PASS / 3.03s） |
| OpenAPIスキーマ生成検証 | `app.openapi()` による `/audio/status`, `/audio/latest` スキーマ生成確認 | **成功** |
| 実Uvicorn TCP WebSocket検証 | `uvicorn.Server` 起動＋TCPソケットからの `GET /ws/audio` Upgrade要求送信 | **失敗（不具合再現）**：`No supported WebSocket library detected` により `HTTP/1.1 404 Not Found`（[P1-1]） |
| `SensorEvent` ペイロード型検証 | `slots` なし frozen dataclass・`StrEnum`・`np.float32` での `SensorEvent` 生成検証 | **失敗（問題再現）**：すべて `TypeError` で拒否（[P2-2]） |

### 未検証事項
- 実マイク入力を用いた音声イベント生成から REST / WebSocket 配信までの実機E2E動作確認（上記「3. 実機検証が必要な事項」参照）。
- Docker コンテナの実ビルドおよび `.github/smoke-container.sh` の実行。
- 実画像認識・実IMUプロセス同時接続時の高負荷長時間稼働テスト。

### 重要度別の指摘件数
- **P0 — Critical**: 0件
- **P1 — High**: 2件（[P1-1], [P1-2]）
- **P2 — Medium**: 2件（[P2-1], [P2-2]）
- **P3 — Low**: 2件（[P3-1], [P3-2]）

### 最終判定
**FAIL**

- 統合（および実サーバーでの WebSocket 利用・他メンバー環境での起動）前に、最低限 **[P1-1]**（WebSocketライブラリの依存追加と実Uvicorn Upgrade確認）および **[P1-2]**（`config.toml` の `audio.enabled = false` 復元と緩和された既存テスト3件の復元）の修正が必須です。あわせて将来の Sensor Fusion / Vision / IMU 統合時の障害を防ぐため、**[P2-1]**・**[P2-2]** の対処を強く推奨します。

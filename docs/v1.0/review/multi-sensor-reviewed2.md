# マルチセンサ並行処理基盤 修正後の再レビュー報告

- レビュー実施日：2026-12-08
- 対象ブランチ：`dev/audio-poc`（修正後の未コミット変更一式を含む）
- 前回レビュー記録：`docs/review/multi-sensor-reviewed.md`
- 準拠規約・仕様：`AGENTS.md`、`backend/AGENTS.md`、`GEMINI.md`、`docs/multi-sensor.md`、`docs/backend-base.md`、`docs/audio-poc.md`

---

## A. 前回指摘事項の対応状況

| ID | 前回の重要度 | 対応状況 | 検証根拠 | 残存リスク |
|---|---|---|---|---|
| **P1-1** | P1 — High | **RESOLVED** | `backend/pyproject.toml`（L20）に `websockets>=17.4` が追加され、`backend/uv.lock` と完全整合（`uv lock --check` / `uv pip check` 成功）。Uvicorn が `WebSocketsSansIOProtocol` を自動認識することをローカル環境およびビルド済み Docker コンテナ内の双方で確認。さらに `TestClient` ではなく実 `uvicorn.Server`＋TCPソケットを用いる回帰テスト `test_audio_websocket_over_uvicorn`（`backend/tests/test_audio_api.py` L128-L161）が追加され、音声有効時の HTTP Upgrade・JSONイベント受信・終了後の購読解除（`subscribers == 0`）、および音声無効時の実TCPハンドシェイク拒否（HTTP 403）を実測確認した。 | なし |
| **P1-2** | P1 — High | **RESOLVED** | `backend/config.toml`（L11-L12）が `enabled = false` に復元され、緩和されていた3つの既存テスト（`backend/tests/audio/test_audio_config.py` L16、`backend/tests/test_health.py` L11-L14、`backend/tests/audio/test_audio_integration.py` L120-L131）もすべて引数なしの `create_app()`／`DEFAULT_CONFIG_PATH` を厳密検証する元の条件へ完全に復元されている。さらに `sounddevice`・`faster_whisper`・`torch`・`onnxruntime` 等を `sys.modules` 上で遮断し `HF_HUB_OFFLINE=1`・`HF_HOME=/nonexistent` とした擬似ヘッドレス環境でも実 `uvicorn.Server` が正常起動し `/health` (200)・`/audio/status` (`disabled`)・`/audio/latest` (503) が応答することを確認した。 | なし |
| **P2-1** | P2 — Medium | **RESOLVED** | `backend/app/core/dispatcher.py`（L23-L85）の `Subscription` が `SensorSource` ごとの独立した有界リングバッファ `deque(maxlen=queue_size)`＋ラウンドロビン `_ready_sources` 方式に刷新された。これにより ① メモリ上限は `len(sources) * queue_size`（全3種購読時でも `3 * 64 = 192` 件）に厳密に有界、② 高頻度センサ飽和時の破棄は同一 `SensorSource` 内のみで発生し他センサを一切圧迫しない、③ 同一センサ内のFIFO順序は厳密保持されつつ、バックログ発生時も新着の低頻度イベントが高々 `|SensorSource|`（最大3）回の `get()` 以内に取り出され Head-of-Line 飢餓が起きない。統合テスト `backend/tests/test_sensor_integration.py`（L69-L143）に全ソース購読 `fusion`（`queue_size=1` で Audio 2Hz / Vision 30Hz / IMU 100Hz 飽和後に3センサすべての最新イベントが残存することを検証）およびラウンドロビン順序テスト（`backend/tests/test_dispatcher.py` L124-L137）が追加されている。さらに独立検証として 2Hz/30Hz/100Hz 並行発行中にコンシューマを600ms×2回停止させる遅延負荷試験を実施し、Vision/IMU が164件破棄される中でも Audio 全4件が欠落・順序逆転・重複なく配送されることを確認した。 | 複数センサ混合購読時はイベント到着順ではなくアクティブなセンサ種別間のラウンドロビン順で取り出されるため、将来の Sensor Fusion 実装時は（`backend/README.md` L50 に明記のとおり）各イベントの `occurred_at` を基準に時刻窓統合を行うこと。 |
| **P2-2** | P2 — Medium | **RESOLVED** | `backend/app/core/events.py`（L17-L56）で `@lru_cache(maxsize=128)` 付きの `_frozen_fields()` と拡張 `_is_immutable()` が実装された。`slots=True` の有無を問わず `@dataclass(frozen=True)`、凍結 Pydantic `BaseModel`（ただし可変な `PrivateAttr` や `model_extra` を持つ個体は拒否）、不変値を持つ `Enum` / `StrEnum`、`np.float32` / `np.int64` / `np.bool_` 等の NumPy スカラー（親配列を書き換え可能な構造化スカラー `np.void` および `dtype.hasobject` は厳密に拒否）、`datetime` / `UUID` / `tuple` / `frozenset` を受け入れる一方、`list`・`dict`・`np.ndarray`・非凍結モデル・可変値を持つ `Enum` 等13パターンの可変オブジェクト混入をすべて `TypeError` で確実に拒否することを検証した。処理コストも10,000回発行ベンチマークで **14.19 μs/event**（132Hz稼働時で1コアの約 **0.19%**）と極めて軽量である。 | なし |
| **P3-1** | P3 — Low | **RESOLVED** | `backend/app/api/audio.py`（L69-L83）の `_send_events()` および `stream_audio()` で `WebSocketDisconnected` の捕捉と、切断状態（`WebSocketState.DISCONNECTED`）確認付きの `RuntimeError` ハンドリングが追加された（接続中の異常な `RuntimeError` は握り潰さず再送出する適切な実装）。回帰テスト `test_websocket_send_after_peer_close_releases_subscription`（`backend/tests/test_sensor_integration.py` L159-L172）も追加されている。 | なし |
| **P3-2** | P3 — Low | **RESOLVED** | `backend/app/core/lifecycle.py`（L73-L88）に `initialize_sensor_runtime()` が切り出され、`backend/app/main.py`（L29）の `_build_app()` 時点で `sensor_store` と `dispatcher` が初期化されるようになった（`lifespan` 開始前は音声有効なら `STOPPED`、無効なら `DISABLED`、`lifespan` 起動完了後に `WAITING` へ遷移し、同一アプリでの `lifespan` 再突入時も再初期化される）。回帰テスト `test_audio_api_before_lifespan`（`backend/tests/test_audio_api.py` L100-L125）で検証済み。 | なし |

---

## B. 新規指摘事項

今回の修正差分および関連する既存コードに対する回帰レビューの結果、**新規の不具合および回帰（P0〜P3）は検出されませんでした（0件）**。

特に以下の回帰リスク箇所を重点確認し、いずれも問題がないことを確認しています。

- **`Subscription.get()` と `_close()` の競合安全性**: `_close()` が `_queues.clear()` → `_ready_sources.clear()` → `_closed.set()` → `_ready.set()` の順で実行され、`get()` は `await self._ready.wait()` 復帰後に `while not self._ready_sources:` ループ先頭で `self._closed.is_set()` を再評価して `asyncio.QueueShutDown` を送出するため、待機中クローズ時のデッドロックや空 `deque` からの `IndexError` / `KeyError` は発生しない。
- **`_ready_sources` の重複登録防止不変条件**: `event.source` の `_ready_sources` への追加は `not queue`（空→1件遷移時）と `get()` で取り出した後に `if queue:`（残存あり時）の2箇所のみであり、単一イベントループ上で同一ソースが重複登録されることはない。
- **購読容量変更の整合性**: `subscriber_queue_size` が「購読者ごと・センサ種別ごとの容量」となったことに伴い、`Subscription.stats.capacity`（`len(self._queues) * queue_size`）および `backend/README.md`（L43）の仕様記述が一貫して更新されている。

---

## C. テスト結果

### 実行した検証コマンドと結果

| 検証項目 | 実行コマンド / 方法 | 結果 | 実行時間 |
|---|---|---|---|
| ロックファイル整合性 | `cd backend && uv lock --check` | **成功**（72 packages resolved） | < 0.1s |
| 依存関係互換性検査 | `cd backend && uv pip check` | **成功**（68 packages compatible） | < 0.1s |
| Linter静的解析 | `cd backend && .venv/bin/ruff check --no-cache .` | **成功**（違反 0件） | < 0.2s |
| フォーマット検査 | `cd backend && .venv/bin/ruff format --no-cache --check .` | **成功**（51 files formatted） | < 0.2s |
| 全自動テスト（pytest） | `cd backend && PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -p no:cacheprovider --no-cov -v` | **成功**（**133件すべて PASS / 失敗 0件**） | 3.01s |
| 実Uvicorn TCP WebSocket検証 | `uvicorn.Server` 実起動＋`websockets` クライアントによる有効時イベント受信（`test_audio_websocket_over_uvicorn`）および無効時ハンドシェイク拒否（HTTP 403）検証 | **成功** | 0.4s |
| 混合購読・消費者遅延負荷検証 | Audio 2Hz / Vision 30Hz / IMU 100Hz 並行発行＋全センサ購読者の 600ms×2回 処理遅延シミュレーション（`queue_size=16`） | **成功**（Vision/IMU 164件破棄下で Audio 全4件無欠落・順序保持） | 1.3s |
| `SensorEvent` 不変性・性能検証 | 可変オブジェクト混入13種の拒否検証および 10,000件連続 `publish()` ベンチマーク | **成功**（全13種 `TypeError` 拒否、14.19 μs/件 = 132Hz時CPU 0.19%） | 0.2s |
| デバイス・モデル非存在起動検証 | 音声/ML系6モジュール遮断＋`HF_HUB_OFFLINE=1` 下での実 `uvicorn.Server` 起動および `/health`, `/audio/status`, `/audio/latest` 応答確認 | **成功** | 0.3s |
| Dockerビルド＆スモークテスト | `docker build -t p2hacks-backend:smoke backend`、`bash .github/smoke-container.sh p2hacks-backend:smoke`、およびコンテナ内 `ws_protocol_class` 確認 | **成功**（`/health` `{"status":"ok"}` 応答・`WebSocketsSansIOProtocol` 有効） | 5m22s |

### 未検証事項（実機検証が必要な項目）

以下はモックや合成イベントではなく、物理デバイスを接続した実機環境でのみ最終確認できる事項です。

1. **実マイク入力から WebSocket / REST 配信までの実機 E2E 動作確認**:
   - `audio.enabled = true` に切り替えた実機環境での実マイク音声キャプチャ → Silero VAD → WeSpeaker → Faster Whisper Small INT8 → `_bridge_audio` → `GET /audio/latest` および `WS /ws/audio` 受信の一連の動作と遅延確認。
   - 初回 `audio-poc` 統合レビューで後回しとした `backend/audio/microphone.py`（L28-L29）の PortAudio `time_info` 補正（`PulseAudio` ホストAPI系デバイス番号を個別指定した際に `latency_ms` や `occurred_at` が異常値にならないか）および起動時の `OPENBLAS_NUM_THREADS=1` 付与によるスレッド抑制についても、この実機テスト時にあわせてログ確認することを推奨します。
2. **実カメラ（Vision 30Hz）・実ESP32（IMU 100Hz）統合後の同時実負荷検証**:
   - 画像認識・IMU 実装が接続された段階でのデモ用ノートPC上のCPU使用率・発熱・推論遅延ジッタの実測。

---

## D. 最終判定

### 判定：**PASS**

### 実機統合テストへの移行可否と判断根拠

- **実機統合テストへの移行：可（移行準備完了）**
- **判断根拠**:
  1. 前回 FAIL の要因であった **P1-1（実Uvicorn WebSocket依存欠落）** および **P1-2（`config.toml` の既定値変更と既存テスト条件緩和）** が完全に解消され、実 Uvicorn TCP ソケットおよび Docker コンテナスモークテストの双方で正常動作が実証された。
  2. 今後の Vision / IMU / Sensor Fusion 統合の阻害要因であった **P2-1（高頻度センサによる低頻度 Audio イベントの圧迫・消失）** および **P2-2（`SensorEvent` の不変型拒否・検証コスト）**、ならびに **P3-1・P3-2** まで含めて全6件が根本解決されており、修正に伴う新規バグや回帰も認められない。
  3. なお、本判定は「マルチセンサ並行処理基盤および音声APIが設計仕様を満たし、実機統合テストおよび他センサ接続へ安全に進める状態にあること」を示すものであり、実マイク・実カメラ・実IMUを用いた実環境での最終動作保証については上記「未検証事項」の実機統合テストにて確認してください。

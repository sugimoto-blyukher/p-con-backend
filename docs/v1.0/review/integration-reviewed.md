# コードレビュー報告：センサーフュージョン層・動作判定層・ESP32向け制御通信層

- レビュー実施日：2026-12-08
- 対象ブランチ：`dev/audio-poc`（未コミット変更・新規追加ファイル一式を含む）
- 準拠規約・仕様：`AGENTS.md`、`backend/AGENTS.md`、`GEMINI.md`、`docs/intergaration.md`、`docs/esp32-downlink.md`、`docs/multi-sensor.md`、`docs/backend-base.md`

---

## 概要

音声イベント購読からセンサーフュージョン（`app/fusion/`）、動作判定（`app/decision/`）、ESP32向けWebSocket制御通信（`app/transport/websocket.py`, `app/api/control.py`）に至るE2E経路のコア設計および非同期分離自体は、簡潔かつ堅牢に実装されています。

一方で、`backend/config.toml` の `[audio].enabled` が `true` に変更され、それに伴う失敗を回避するために既存テスト3件の検証条件が緩和されているうえ、`tests/test_health.py` がモックなしで実マイクおよびASRサブプロセスを起動する状態となっており、CI 環境およびマイク・モデル非搭載環境で確定的に失敗します（**[指摘 1：High]**）。このため総合判定は **FAIL** とします。

---

## 1. 重点レビュー項目の評価（問題なしと確認した事項）

1. **アーキテクチャ・責務分離**
   - 既存の音声処理パッケージ（`backend/audio/`）は無変更のまま維持され、`EventDispatcher` の購読機構のみを介して疎結合に接続されている。
   - `fuse_audio`（`SensorEvent` → `FusionResult`）、`DecisionService`（`FusionResult` → `ControlCommand | None`）、`ControlTransport`（`hat_id` 別 WebSocket 配信）は相互の内部実装に依存しておらず、循環依存・不要な外部ライブラリ追加・過剰な抽象化はない。将来 Vision / IMU を追加する際も、`DecisionService` や `ControlTransport` を変更せず `app/fusion/` と `lifecycle.py` の購読対象拡張のみで対応できる。
2. **非同期処理・並行処理・初期化順序**
   - `lifespan` において `ControlTransport` 生成 → `fusion_subscription` 購読登録 → `AudioService.start()` / `_bridge_audio` 起動 → リクエスト受付開始（`yield`）の順で初期化されており、購読開始前のイベント取りこぼしは発生しない（`backend/app/core/lifecycle.py` L119-L149）。
   - `ControlTransport.enqueue()` は `asyncio.Queue(maxsize=1)` に対する `get_nowait()` / `put_nowait()` のみで完結し、実送信は接続ごとの `_send_commands` タスクへ分離かつ2秒タイムアウト（`_IO_TIMEOUT_S = 2`）が設定されているため、低速・切断クライアントが音声認識や他デバイスの送信を阻害しない。
3. **センサーフュージョン・動作判定**
   - 音声イベント単体で即時動作し、未接続センサーを待機しない。
   - 無効発話（`is_valid == False`）、相づち（`is_backchannel`）、フィラー（`is_filler`）、非ターン終了候補（`not is_turn_candidate`）、閾値未満（`turn_score < threshold`）、重複 `event_id`、クールダウン中の除外条件がすべて正しく判定・ログ記録されている。
   - 時間差計算には単調時計（`time.perf_counter`）が使用され、重複排除履歴も上限1024件（FIFO破棄）に有界化されている。また、話者IDから帽子IDを根拠なく推定せず、`[control].target_hat_id` のみを制御対象としている。
4. **ESP32向け通信**
   - 同一 `hat_id` の重複接続時は旧接続をコード `4001` で閉じて新接続へ原子的に切り替え、`finally` では `if self._connections.get(hat_id) is connection:` の同一性比較を行っているため、旧接続の終了処理が新接続を誤削除する競合は発生しない（`backend/app/transport/websocket.py` L115-L120, L137-L139）。
   - 未接続デバイスへの送信時の破棄（`reason=not_connected`）、切断中の非蓄積・非再送、送信待ち上限1件での古い未送信指令破棄（`reason=newer_command`）、JSON形式（`command_id`, `hat_id`, `action: "activate"`）、およびサーバー送信成功ログと実機実行成功の区別（`docs/esp32-downlink.md` L35）も仕様と一致している。

---

## 2. 指摘事項（重要度順）

### [指摘 1] `config.toml` の `[audio].enabled = true` 変更による CI・他環境でのテスト失敗および既存テスト3件の検証条件緩和

- **重要度**：High（P1）
- **該当ファイルおよび行番号**：
  - `backend/config.toml`（L11-L12）
  - `backend/tests/test_health.py`（L11-L32, L59-L68）
  - `backend/tests/audio/test_audio_config.py`（L14-L19）
  - `backend/tests/audio/test_audio_integration.py`（L121-L131）
  - `backend/tests/test_audio_api.py`（L95-L121）
- **問題の内容**：
  コミット対象である `backend/config.toml` の `[audio].enabled` が既定値の `false` から `true` に変更されており、それに伴う失敗を回避するため既存の既定設定検証テスト3件の検証条件が緩和・差し替えられている。さらにモックを使用しない `backend/tests/test_health.py` が既定設定で `lifespan` を起動するため、`pytest` 実行中に実マイクのオープンと ASR 推論ワーカープロセス起動が実際に走る状態になっている。
- **発生条件**：
  1. GitHub Actions CI（`.github/workflows/ci.yml` L66-L70）、DevContainer（`.devcontainer/Dockerfile` L12-L42）、または物理マイク非接続／HuggingFaceモデル未キャッシュの開発機で `uv run --locked pytest` を実行した場合（100%再現）。
  2. マイクや `libportaudio2` を持たない他担当者の開発環境で既定の `config.toml` を用いてバックエンドを起動した場合。
- **想定される影響**：
  - CI 環境および DevContainer には `libportaudio2`・物理マイク・モデルキャッシュが存在しないため、`tests/test_health.py` の2テストが確定で失敗し、ブランチ統合を阻害する。
  - 実マイク・モデルキャッシュがある環境でも、`pytest` のたびに実マイクの確保と ASR サブプロセス初期化が2回走る（実測で `test_health.py` 単体に 7.05秒を消費）ほか、実機テストでバックエンド稼働中に別ターミナルで `pytest` を実行するとマイクデバイス競合を引き起こす。
  - `AGENTS.md`（「既存テストの検証条件を不当に緩和しない」）、`backend/AGENTS.md`（L74）、`docs/multi-sensor.md`（L396「`audio.enabled = false` の既存デフォルトを変更しない」）、`docs/intergaration.md`（L388）に違反する。
- **技術的根拠**：
  - `HF_HOME=/nonexistent HF_HUB_OFFLINE=1 uv run --locked pytest -p no:cacheprovider --no-cov tests/test_health.py` を実行したところ、`test_health_without_devices` と `test_configured_logging_level` が `backend/app/core/lifecycle.py` L139 → `backend/audio/service.py` L64 で `RuntimeError: ASR initialization failed` によりクラッシュすることを実測確認した。
  - `backend/tests/audio/test_audio_config.py` L17-L19 は `DEFAULT_CONFIG_PATH` から読んだ `enabled` をそのまま期待値 `AudioConfig(enabled=enabled)` に入れる恒真式へ変更されており、`backend/tests/audio/test_audio_integration.py` L121-L130 と `backend/tests/test_audio_api.py` L95-L100 は引数なし `create_app()` から一時空TOML（`disabled_audio_app`）へ差し替えられている。
- **最小限の修正案**：
  - `backend/config.toml` L12 を `enabled = false` に戻す（実機統合テスト時のみ `[audio]`, `[fusion]`, `[decision]`, `[control]` を有効化する運用は `docs/esp32-downlink.md` L29 の記載とも一致する）。
  - `test_audio_config.py`、`test_audio_integration.py`、`test_audio_api.py`（`test_audio_api_before_lifespan`）の既定設定検証を元の `AudioConfig()` / `create_app()` に復元する。

---

### [指摘 2] `_consume_audio_for_control` における単発例外での制御タスク恒久停止と購読キューのリーク

- **重要度**：Medium（P2）
- **該当ファイルおよび行番号**：
  - `backend/app/core/lifecycle.py`（L76-L93, L132-L136）
- **問題の内容**：
  `audio-fusion` タスク（`_consume_audio_for_control`）の `try ... except Exception:` が `while True:` ループの外側に配置されており、かつ異常終了時に `fusion_subscription` の `unsubscribe` が実行されない。
- **発生条件**：
  `fuse_audio()`（Pydantic `ValidationError` のみ捕捉）、`decision.decide()`、または `transport.enqueue()` 内で `ValidationError` 以外の予期しない `Exception` が1度でも送出された場合（将来 Vision / IMU フュージョン処理を追加した際の境界値例外などを含む）。
- **想定される影響**：
  1. 1件の例外で `audio-fusion` タスクが終了し、プロセス再起動まで ESP32 への制御指令送信が恒久的に停止する。その間も `/health` は `200`、`/audio/status` は `running: true` を返し続けるため障害が潜在化する。
  2. `lifespan` 終了まで `fusion_subscription` が `EventDispatcher` に残存し続けるため、読み手のいない購読キューが64件で飽和した後は、音声イベント発行のたびに `SensorState.delivery_dropped`（`GET /audio/status` の `events_dropped`）が加算され続ける。
- **技術的根拠**：
  - `backend/app/core/lifecycle.py` L81-L92 では `while True:` 全体が1つの `try` で囲まれており、`except Exception:` でログ出力後そのまま関数が終了する。
  - `backend/app/core/dispatcher.py` L138-L144 は未解除の `Subscription` に対してイベント配送と満杯時 `record_delivery_drop()` を継続する仕様である。
- **最小限の修正案**：
  - `event = await subscription.get()` は `asyncio.QueueShutDown` でループ脱出させ、その後の1イベント処理（`fuse_audio` → `decision.decide` → `transport.enqueue`）をループ内部の `try ... except Exception:` で保護して次イベントの処理を継続する。またタスク終了時の `finally:` で `dispatcher.unsubscribe(subscription.id)` を呼び出す。

---

### [指摘 3] 機能フラグ（`audio` / `fusion` / `decision` / `control`）の不整合な組み合わせに対する無警告とログ欠落

- **重要度**：Medium（P2）
- **該当ファイルおよび行番号**：
  - `backend/app/core/lifecycle.py`（L84-L89, L119-L137）
  - `backend/config.toml`（L82-L92）
- **問題の内容**：
  E2E制御経路が4つの個別 `enabled` フラグ（`audio`, `fusion`, `decision`, `control`）に分割されているが、一部のみを有効化した不整合状態でも起動時に一切警告が出ない。また `fusion.enabled = true, decision.enabled = true, control.enabled = false` の場合、`Control command generated` が INFO 出力された直後に無ログで指令が破棄される。
- **発生条件**：
  1. 実機統合テストの準備で `config.toml` を編集する際、`[control]` や `[decision]` を `true` にしたものの `[fusion].enabled = false`（既定値）のまま起動した場合。
  2. `[fusion]` と `[decision]` のみ `true` にし、`[control].enabled = false`（既定値）のまま発話イベントが入力された場合。
- **想定される影響**：
  - 条件1では、ESP32 の `/ws/control/{hat_id}` 接続が成功し、`/audio/status` も `running: true`、`/ws/audio` でも音声イベントが見えるのに、`DecisionService` が起動すらしておらず制御ログが一切出ないため、実機テスト現場でのトラブルシューティングを阻害する。
  - 条件2では、`Control command generated` のみがログに残り送信・破棄結果が出力されないため、ログ追跡要件（`docs/intergaration.md` L275-L279）の `command_id` 追跡が途切れる。
- **技術的根拠**：
  - `backend/app/core/lifecycle.py` L126-L131 で `DecisionService` の生成が `if config.fusion.enabled:` の内側にネストされているため、`fusion.enabled = false` では `decision.enabled = true` が完全に無視される。
  - `backend/app/core/lifecycle.py` L86-L88 で `if command is not None and transport is not None:` としており、`transport is None` 時の破棄ログ分岐がない。
- **最小限の修正案**：
  - `lifespan` 起動時に設定の組み合わせ（`decision.enabled and not fusion.enabled`、`fusion.enabled and not audio.enabled`、`decision.enabled and not control.enabled` 等）を検査し、不整合時に `logger.warning(...)` を出力する。
  - `command is not None and transport is None` の場合に `Control discarded ... reason=control_disabled` をログ出力する。

---

### [指摘 4] E2E統合テスト（`test_control_integration.py`）における `_bridge_audio` バイパスと `cooldown_ms = 0` によるクールダウン挙動の未検証

- **重要度**：Medium（P2）
- **該当ファイルおよび行番号**：
  - `backend/tests/test_control_integration.py`（L22-L28, L55-L70）
  - `backend/app/decision/service.py`（L40-L42）
- **問題の内容**：
  E2E統合テスト `test_audio_event_to_target_device_over_uvicorn` に以下2点の検証不足がある。
  1. `FakeAudioService.send()` でキューに投入したイベントを直後に `fake_audio.poll_event()` で抜き取り、`app.state.dispatcher.publish(...)` を直接呼び出しているため、`AudioService.poll_event()` → `_bridge_audio` → `EventDispatcher` のブリッジ経路を通っていない。
  2. `cooldown_ms = 0` に設定されているため、E2E経路での連続起動抑制が検証されておらず、かつ実設定（`cooldown_ms = 3000`）で発生する「ESP32未接続中の発話でも指令生成時点でクールダウンが開始され、直後に接続してもクールダウン満了まで新規発話が抑制される」挙動がテスト上で隠蔽されている。
- **発生条件**：
  - 自動統合テスト実行時、および実機テストで ESP32 接続・再接続の直前（3秒以内）に発話イベントが発生した場合。
- **想定される影響**：
  - `_bridge_audio` と `fuse_audio` 間のイベントID・タイムスタンプ引き渡しに関する回帰をE2Eテストで検出できない。
  - 単体テスト（`test_decision.py`）ではクールダウンが検証されているものの、実通信を含むE2E経路でのクールダウン抑制が担保されない。
- **技術的根拠**：
  - `backend/tests/test_control_integration.py` L58-L69 では L58 `publish(audio, "offline")` で指令生成（クールダウン開始）させた数ミリ秒後に WebSocket 接続して L69 `publish(audio, "eligible")` を送信しており、`cooldown_ms > 0` の実設定では L69 が `reason=cooldown` で棄却される構成になっている。
  - `backend/tests/test_audio_api.py` L145 では `fake_audio.send()` から `_bridge_audio` 経由で実 `uvicorn.Server` WebSocket まで遅延なくテストできている。
- **最小限の修正案**：
  - `test_control_integration.py` でも `fake_audio.send(...)` を `_bridge_audio` にポーリングさせる実経路に統一する。
  - 短い正の `cooldown_ms`（例：`150` ms）を設定した検証ケース（または同一テスト内での連続発話投入）を追加し、クールダウン中の2発目が ESP32 に届かないことを確認する。

---

### [指摘 5] `ControlTransport.close()` がアクティブ接続タスクの完了を待機せず、`lifespan` 単独終了直後に状態が残存する

- **重要度**：Low（P3）
- **該当ファイルおよび行番号**：
  - `backend/app/transport/websocket.py`（L137-L156）
  - `backend/app/core/lifecycle.py`（L151-L154）
  - `backend/tests/test_control_api.py`（L191-L200）
- **問題の内容**：
  `ControlTransport.close()` は同期的に `connection.closed.set()` を呼ぶのみで、各接続の `serve()` タスクによる Close フレーム（`1012`）送信および `HatStateStore.remove(hat_id)` の完了を待機しない。
- **発生条件**：
  - `audio.enabled = false` かつ `fusion.enabled = false`（`lifespan` の `finally:` 内に `await` が存在しない構成）で `lifespan_context` を終了した直後、または同一 `FastAPI` インスタンスで `lifespan` を再実行した場合。（※ 通常の単発 `uvicorn.Server` 終了時は Uvicorn が先に全 ASGI WebSocket タスクの終了を待ってから `lifespan` 終了へ進むため、実機テストでは顕在化しにくい。）
- **想定される影響**：
  - `Application stopped` ログ出力時点で実際には `serve()` の終了処理が未完了であり、`app.state.hat_store` に `connected=True` のエントリが残る。同一 `app` インスタンスで `lifespan` を再起動した場合、遅延実行された旧 `serve()` の `self._hat_store.remove(hat_id)` が新セッションの `HatState` を削除し得る。
- **技術的根拠**：
  - `[control] enabled = true` のみの `app` で接続確立後に `lifespan_context` を抜けた直後の状態を実測した結果、`Application stopped` 出力直後で `app.state.hat_store.list_all()` に `connected=True` の `HatState` が残り、`serve` タスクが `done() == False` であることを確認した（`backend/tests/test_control_api.py` L198-L199 は L198 `await messages.get()` でイベントループに制御を譲った後に L199 を評価しているため通過している）。
- **最小限の修正案**：
  - `ControlTransport` 内で実行中の `serve()` タスク集合（または完了イベント）を追跡し、`async def aclose(self) -> None` で `close()` 後にタイムアウト付きで完了を `await` する。

---

### [指摘 6] `app/api/control.py` の依存性注入規約からの逸脱、および通信仕様書における2段階閾値・Keepalive Ping の補足不足

- **重要度**：Low（P3）
- **該当ファイルおよび行番号**：
  - `backend/app/api/control.py`（L9-L17）、`backend/app/api/dependencies.py`（L12-L24）、`backend/app/main.py`（L25-L30）
  - `docs/esp32-downlink.md`（L25-L34, L93）
- **問題の内容**：
  1. **依存性注入の一貫性**: `docs/backend-base.md` 5.1節・7.1節では「エンドポイントから `app.state` を直接参照せず `api/dependencies.py` を経由して取得する」「`_build_app()` で初期属性を格納する」と定めているが、`control.py` は `_build_app()` で `control_transport = None` を初期化せず `getattr(websocket.app.state, "control_transport", None)` を直接参照している。
  2. **実機統合テスト時の設定・通信上の補足不足**:
     - `DecisionService` は `is_turn_candidate == True` と `turn_score >= decision.turn_score_threshold`（既定 `0.7`）の両方を要求するが、`is_turn_candidate` は上流の音声層で `[audio.turn_taking].threshold`（既定 `0.60`）により判定される（`backend/audio/turn_taking/detector.py` L52）。そのため実機テストで `decision.turn_score_threshold` を `0.60` 未満へ下げて感度調整する場合、`audio.turn_taking.threshold` も同時に下げなければ `reason=not_turn_candidate` で棄却され続ける。
     - アプリ層独自のハートビートはないものの、Uvicorn（`WebSocketsSansIOProtocol`）の既定動作として **20秒間隔で RFC 6455 Ping フレームが送信され、20秒以内に Pong が返らないとコード `1011` で切断**される（`ws_ping_interval=20.0`, `ws_ping_timeout=20.0` を確認済み）。
- **発生条件**：
  - 実機テスト中に `decision.turn_score_threshold` を `0.60` 未満へ下げた場合、または ESP32 側ファームウェアがサーボ動作中に `delay()` 等で20秒以上 WebSocket 受信ループをブロック／Ping フレームを無視した場合。
- **想定される影響**：
  - コード動作自体は正常だが、実機調整時に「閾値を下げたのに反応しない」「約40秒無発話またはサーボ動作後に切断される」といった現場混乱を招く恐れがある。
- **技術的根拠**：
  - `backend/app/decision/service.py` L61-L64 および `uvicorn.Config("app.main:app")` の既定値（`ws_ping_interval=20.0, ws_ping_timeout=20.0`）により確認。
- **最小限の修正案**：
  - `_build_app()` で `application.state.control_transport = None` を初期化し、`dependencies.py` に `get_control_transport` を定義して `Depends` 経由で取得する。
  - `docs/esp32-downlink.md` に、`0.60` 未満へ閾値を下げる際は `[audio.turn_taking].threshold` も変更する旨と、ESP32 側で RFC 6455 Ping への Pong 応答を妨げない（長時間 `delay()` でループを止めない）旨を1〜2行追記する。

---

## 3. レビュー対象範囲・未検証事項

### レビュー対象範囲

- **変更ファイル（10件）**：
  - `backend/app/api/router.py`
  - `backend/app/config.py`
  - `backend/app/core/lifecycle.py`
  - `backend/app/core/models.py`
  - `backend/config.toml`
  - `backend/tests/audio/test_audio_config.py`
  - `backend/tests/audio/test_audio_integration.py`
  - `backend/tests/conftest.py`
  - `backend/tests/test_audio_api.py`
  - `backend/tests/test_config.py`
- **新規ファイル（14件）**：
  - `backend/app/api/control.py`
  - `backend/app/decision/__init__.py`
  - `backend/app/decision/service.py`
  - `backend/app/fusion/__init__.py`
  - `backend/app/fusion/models.py`
  - `backend/app/fusion/service.py`
  - `backend/app/transport/websocket.py`
  - `backend/tests/test_control_api.py`
  - `backend/tests/test_control_integration.py`
  - `backend/tests/test_decision.py`
  - `backend/tests/test_fusion.py`
  - `docs/control-cooldown-after-send.md`
  - `docs/esp32-downlink.md`
  - `docs/intergaration.md`
- **確認した関連既存コード**：
  - `backend/app/main.py`、`backend/app/api/audio.py`、`backend/app/api/dependencies.py`、`backend/app/core/events.py`、`backend/app/core/dispatcher.py`、`backend/app/core/sensor_state.py`、`backend/app/core/state.py`、`backend/audio/*`、`backend/tests/*`、`backend/pyproject.toml`、`backend/Dockerfile`、`.devcontainer/*`、`.github/workflows/*`

### 未検証事項（実機環境での確認が必要な事項）

- 実マイク入力 → Faster Whisper 推論 → `_bridge_audio` → `DecisionService` → LAN 経由の ESP32 WebSocket 受信・サーボ駆動までの実効レイテンシおよび連続会話時の体感応答性。
- ESP32 のサーボ駆動時の電源電圧降下（ブラウンアウト再起動）や Wi-Fi 電波断が発生した際の、再接続（`4001` 置換）およびクールダウン（生成時点開始の現行A案で支障がないか、`docs/control-cooldown-after-send.md` のB案が必要か）の実機挙動。
- Docker コンテナの実ビルドおよび `.github/smoke-container.sh` の実行（`Dockerfile` は `config.toml` をコピーせず `AppConfig()` 既定値へフォールバックするため `[指摘 1]` の影響は受けないことをコード上で確認済み）。

---

## 4. まとめ

### 1. 重大度別の指摘件数

| 重要度 | 件数 | 内訳 |
|---|---:|---|
| **Critical（P0）** | 0件 | — |
| **High（P1）** | 1件 | [指摘 1] `config.toml` の `audio.enabled = true` 変更による CI 失敗・実マイク起動と既存テスト3件の条件緩和 |
| **Medium（P2）** | 3件 | [指摘 2] `_consume_audio_for_control` 例外時の恒久停止・購読リーク、[指摘 3] 機能フラグ不整合時の無警告・ログ欠落、[指摘 4] E2Eテストの `_bridge_audio` バイパスとクールダウン未検証 |
| **Low（P3）** | 2件 | [指摘 5] `ControlTransport.close()` の非同期待機欠如、[指摘 6] `control.py` の DI 規約統一および仕様書補足 |

### 2. テスト実行結果

| 検証項目 | 実行コマンド | 結果 |
|---|---|---|
| ロックファイル整合性 | `uv --directory backend lock --check` | **成功**（72 packages resolved） |
| 依存関係互換性検査 | `cd backend && uv pip check` | **成功**（68 packages compatible） |
| Ruff 静的解析 | `cd backend && uv run --locked ruff check .` | **成功**（違反 0件） |
| Ruff フォーマット検査 | `cd backend && uv run --locked ruff format --check .` | **成功**（62 files already formatted） |
| 全自動テスト（ホスト環境） | `cd backend && uv run --locked pytest -v` | **159 passed（11.45s）** ※ホスト上の実マイクとモデルキャッシュを使用して通過（カバレッジ 95%） |
| モデル未キャッシュ／CI模擬環境テスト | `cd backend && HF_HOME=/nonexistent HF_HUB_OFFLINE=1 uv run --locked pytest -p no:cacheprovider --no-cov tests/test_health.py -v` | **2 failed, 1 passed**（`test_health_without_devices`, `test_configured_logging_level` が `AudioService` 実起動により失敗することを再現確認） |

### 3. 実機統合テスト前に必ず修正すべき事項

1. **[指摘 1]（必須・最優先）**：`backend/config.toml`（L12）の `[audio].enabled` を `false` に戻し、緩和された既存テスト3件（`test_audio_config.py`, `test_audio_integration.py`, `test_audio_api.py`）を復元すること（実機テスト実行時のみ設定を有効化する）。
2. **[指摘 2]・[指摘 3]（実機テストの安定運用・現場切り分けのため強く推奨）**：`_consume_audio_for_control` のループ内例外保護＋終了時 `unsubscribe`、および4機能フラグ（`audio` / `fusion` / `decision` / `control`）の不整合設定に対する起動時 `WARNING` ログ追加。

### 4. 実機統合テスト後に修正してもよい事項

- **[指摘 4]**：`backend/tests/test_control_integration.py` を `_bridge_audio` 経由に統一し、非ゼロ `cooldown_ms` での連続発話抑制アサーションを追加する改善。
- **[指摘 5]**：`ControlTransport` シャットダウン時のアクティブ接続終了待機（`aclose()`）。
- **[指摘 6]**：`backend/app/api/control.py` の `Depends` 経由への統一、および `docs/esp32-downlink.md` への補足追記（2段階閾値と RFC 6455 Ping 応答については実機テスト時に運用上注意すれば足りる）。

### 5. 総合判定

**FAIL**

- **判定理由**：新規追加されたセンサーフュージョン層・動作判定層・ESP32向けWebSocket制御通信層のコア設計および非同期分離自体は簡潔かつ堅牢に成立していますが、**[指摘 1]** により CI およびマイク・モデル非搭載環境で `pytest` とサーバー起動が確実に失敗し、かつ規約で禁じられている既存テストの検証条件緩和が含まれているため、現状のままではブランチ統合不可（FAIL）と判定します。[指摘 1]（および最小限の [指摘 2]・[指摘 3]）を修正すれば、翌日の実機統合テストへ安全に移行できる状態です。

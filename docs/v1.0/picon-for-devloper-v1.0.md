# Picon 開発者向け実装仕様書 v1.0

- 調査日 2026年12月9日（JST）
- 基準コミット `0d5fcb8a719859598e221d14dcb55eeadfa2bdd7`

Piconは、エッジPCのマイクに入った日本語の発話からターン終了候補を判定し、条件を満たしたときにESP32へサーボの起動指令を送る。基準コミットでは音声処理と制御は無効で起動する。発話からサーボまでをつなぐには、[実機試験の設定](#起動と設定)を使用する。

## 全体構成と処理の流れ

```mermaid
flowchart LR
    mic[マイク] --> vad
    subgraph pc[エッジPC]
        vad[Silero VAD] --> speaker[話者割り当て]
        speaker --> asr[Faster Whisper]
        asr --> turn[SudachiPyとターン終了候補判定]
        turn --> bridge[音声ブリッジとDispatcher]
        bridge --> api[音声RESTとWebSocket]
        bridge --> fusion[音声イベントをFusionResultに変換]
        fusion --> decision[制御判定]
    end
    decision -->|制御WebSocket| esp[ESP32-S3]
    esp -->|PWM| servo[サーボ]
    button[ボタン] --> esp
```

1. `AudioService` はマイクの16 kHz・モノラル入力を512サンプルずつ取り込み、Silero VADで発話区間を確定する。発話ごとにWeSpeakerで話者クラスタを割り当て、別プロセスのFaster Whisper Small（CPU INT8）で日本語を文字起こしする。`speaker_id` は公開時点の表示ラベルで、`cluster_key` は同一稼働中のクラスタID。話者分離が無効の場合などは `null` になる。 [音声サービス](../backend/audio/service.py)・[マイク入力](../backend/audio/microphone.py)・[音声処理README](../backend/audio/README.md)
2. `TurnTakingDetector` はSudachiPyで発話末尾を解析し、終止形などの基本特徴の最大重みに、疑問・終助詞・継続などの重みを加えて0〜1のスコアを求める。既定ではスコアが `0.60` 以上の有効な発話を候補とし、フィラー・相づちは除外する。最大長で区切った発話は配信されるが、候補フラグは `false` になる。 [ターン終了候補判定](../backend/audio/turn_taking/detector.py)・[AudioService._finish](../backend/audio/service.py)
3. `_bridge_audio` は既定で10 ms間隔、最大32件ずつ音声出力キューを取り出し、FastAPIのイベントループで `SensorEvent` として発行する。Dispatcherが最新状態を更新し、音声WebSocketと制御用の購読へ配信する。`fuse_audio` は音声のスコアや候補フラグを `FusionResult` に写し、`DecisionService` が制御指令を生成する。 [ライフサイクル](../backend/app/core/lifecycle.py)・[Dispatcher](../backend/app/core/dispatcher.py)・[統合処理](../backend/app/fusion/service.py)
4. 共通基盤には `SensorSource.VISION` と `SensorSource.IMU` があり、イベントループから不変なペイロードを `EventDispatcher.publish` で発行できる。現行の起動処理が接続する入力は音声で、制御用の購読も音声のみ。画像認識、IMUの取得と融合、話者と帽子の自動対応付けは未実装。 [イベントモデル](../backend/app/core/events.py)・[lifespan](../backend/app/core/lifecycle.py)・[画像認識・IMUの接続手順](../backend/README.md#画像認識imu-の接続)

## APIと通信契約

| 接続先 | 利用条件と応答 | データ形式・根拠 |
| --- | --- | --- |
| `GET /health` | サーバー稼働時に `200`。各機能フラグの状態に依存しない | `{"status":"ok"}`。[health](../backend/app/api/health.py) |
| `GET /audio/status` | 音声が無効でも `200`。`status` は `disabled`、`waiting`、`running`、`stopped`、`error`。`running` フィールドは `waiting` と `running` で `true` | `enabled`、`running`、`status`、`events_published`、`events_dropped`。[AudioStatus](../backend/app/api/audio.py)・[SensorState](../backend/app/core/sensor_state.py) |
| `GET /audio/latest` | 音声有効かつイベント受信済みなら `200`。未受信は本文なしの `204`、音声無効は `503` と `{"detail":"Audio is disabled"}` | 取得を繰り返しても保持される音声イベント。[latest_audio](../backend/app/api/audio.py) |
| `WS /ws/audio` | 音声有効時に接続し、購読開始以降のイベントを受信する。音声無効時は受理前のクローズでUvicornが `403` を返す | 音声イベントのJSONテキスト。[stream_audio](../backend/app/api/audio.py)・[実TCPテスト](../backend/tests/test_audio_api.py) |
| `WS /ws/control/{hat_id}` | 制御有効時に接続可能。`hat_id` は空白と `/` を含まない1文字以上のID。制御無効時は受理前のクローズでUvicornが `403` を返す | 接続先ID宛ての制御指令をJSONテキストで送る。[stream_control](../backend/app/api/control.py)・[HatIdとControlCommand](../backend/app/core/models.py)・[接続レビュー](review/conn-reviewed.md) |

標準構成の通信は `http://`・`ws://` で、各APIにアプリ独自の認証はない。`/ws/control/{hat_id}` はURLのIDで接続を管理し、接続メッセージとACKは不要。現行ファームウェアの接続先は `/ws/control/hat-01`。 [ルート登録](../backend/app/api/router.py)・[制御通信仕様](esp32-downlink.md)・[ファームウェアのsetup](../hardware/src/main.cpp)

### 音声イベント

`GET /audio/latest` の `200` と `WS /ws/audio` は同じ形式を使用する。以下は全フィールドを含む例。 [SensorEvent](../backend/app/core/events.py)・[AudioEvent](../backend/audio/models.py)

```json
{
  "event_id": "utterance-001",
  "source": "audio",
  "sensor_id": "microphone",
  "occurred_at": 101.0,
  "published_at": 101.25,
  "payload": {
    "utterance_id": "utterance-001",
    "timestamp": 101.0,
    "speech_start_t": 100.0,
    "speech_end_t": 101.0,
    "detected_at": 101.242,
    "speaker_id": "person1",
    "cluster_key": "c1",
    "text": "準備ができました。",
    "features": ["polite_end"],
    "turn_score": 0.8,
    "is_turn_candidate": true,
    "is_valid": true,
    "is_backchannel": false,
    "is_filler": false,
    "end_reason": "silence",
    "endpoint_delay_ms": 150.0,
    "asr_latency_ms": 80.0,
    "queue_wait_ms": 10.0,
    "latency_ms": 242.0
  }
}
```

- `event_id` と `payload.utterance_id` は同一。`occurred_at`、`timestamp`、`speech_end_t` は発話終了、`detected_at` は音声サービスでの判定完了、`published_at` はDispatcherでの発行時刻。時刻はエッジPCの単調時計の秒値で、`*_ms` はミリ秒単位の経過時間。 [音声ブリッジ](../backend/app/core/lifecycle.py)・[AudioService._finish](../backend/audio/service.py)
- RESTは発話終了時刻が最大のイベントを返し、同時刻なら後から発行されたイベントを保持する。WebSocketは発行順で配信し、接続前に発行したイベントの再送はない。待ち行列は購読者・センサ種別ごとに独立し、既定64件で満杯になると同じ種別の最古の未読イベントを破棄する。 [SensorStateStore.record](../backend/app/core/sensor_state.py)・[Subscription](../backend/app/core/dispatcher.py)
- `events_published` はDispatcherの受付数。`events_dropped` は音声出力キューと各購読キューの容量超過による破棄数の合計。同じイベントが複数のキューで落ちると購読ごとに数える。マイクフレーム、ASR投入時の破棄と終了時の破棄はこの値に含まれない。 [SensorState.events_dropped](../backend/app/core/sensor_state.py)・[音声ブリッジ](../backend/app/core/lifecycle.py)・[キュー仕様](../backend/README.md#音声イベント-api)

### 制御指令と切断時の動作

```json
{"command_id":"52b3d776d88b412bb0dab047abb0f1ec","hat_id":"hat-01","action":"activate"}
```

- `DecisionService` は有効な発話で、相づち・フィラーに当たらず、ターン終了候補で、制御側の閾値 `0.70` 以上であることを確認する。直近に指令を生成した最大1024件の `event_id` の重複と、既定3秒のクールダウンでも抑制する。クールダウンは指令を**生成した時点**から単調時計で計測し、制御無効、未接続、送信失敗で指令が届かなかった場合も継続する。 [DecisionService.decide](../backend/app/decision/service.py)・[設定モデル](../backend/app/config.py)
- `ControlTransport` は `[control].target_hat_id` の接続にのみ送る。同一IDの新規接続は旧接続を `4001` で置き換える。各接続の送信待ちは1件で、新着が待機中の古い指令を押し出す。未接続時の指令と切断した接続の送信待ち指令は破棄し、再接続後は新しい指令を待つ。送信は2秒でタイムアウトし、送信失敗時は接続のクローズを試みる。 [ControlTransport.enqueue／serve](../backend/app/transport/websocket.py)
- `handleCommand` はテキストメッセージのJSONを解析し、空でない `command_id`、自身と一致する `hat_id`、`activate` を満たすとサーボを180°に設定する。2秒後に0°へ戻し、保持中の再受信で2秒を数え直す。ボタン押下はその時点の角度を切り替えてタイマーを解除する。ボタンと復帰を専用タスクで処理するため、通信待ち中も動作する。初期位置は0°、サーボはGPIO13の50 Hz PWM、ボタンはGPIO14のプルアップ入力でデバウンスは30 ms。 [handleCommand／updateServo／buttonTask](../hardware/src/main.cpp)
- ESP32はWi-Fiの自動再接続を有効にし、IPを取得してからWebSocketを開始する。Wi-Fi切断やIP喪失を検出するとWebSocketを切断し、Wi-Fi復旧後に同じURLで開始する。Wi-Fi接続中のWebSocket再接続間隔は3秒で、クライアント側のハートビートは15秒間隔、応答待ちは3秒、連続2回のタイムアウトを設定する。 [startWifi／updateConnection／startWebSocket](../hardware/src/main.cpp)

## 起動と設定

バックエンドはPython 3.13とuvを使用する。デバイス接続と最新イベントはプロセス内に保持するため、Uvicornは1ワーカーで起動する。 [依存関係](../backend/pyproject.toml)・[バックエンドの起動手順](../backend/README.md#起動)

| 起動経路 | 設定ファイルと待受先 |
| --- | --- |
| `uv run --locked python -m app.main` | `backend/config.toml` を読み、`[server]` の待受を使用する。ファイルがない場合は起動エラー |
| `uv run --locked uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --workers 1` | 同じTOMLを読み、待受はCLIで指定する。ファイルがない場合は起動エラー |
| Dockerの既定コマンド | `app.main:app` が `/app/config.toml` を探す。標準イメージにはTOMLが含まれず、ファイルがないときは `AppConfig()` の既定値を使う。待受はDockerfileのCLI指定で `0.0.0.0:8000`。試験用設定は `/app/config.toml` にマウントする |

[create_app／モジュール起動](../backend/app/main.py)・[Dockerfile](../backend/Dockerfile)

| 設定キー | コード内の既定値 | 基準コミットのTOML | 発話からサーボまでの実機試験 |
| --- | --- | --- | --- |
| `[server].host`／`port` | `0.0.0.0`／`8000` | 同左 | `0.0.0.0`／`8000` |
| `[audio].enabled` | `false` | `false` | `true`。マイクと推論モデルを初期化する |
| `[fusion].enabled` | `false` | `false` | `true`。音声イベントを購読する |
| `[decision].enabled` | `false` | `false` | `true`。融合が有効なとき判定処理を作る |
| `[control].enabled` | `false` | `false` | `true`。制御WebSocketを有効にする |
| `[audio.turn_taking].enabled`／`threshold` | `true`／`0.60` | 同左 | `true`／`0.60` |
| `[decision].turn_score_threshold`／`cooldown_ms` | `0.70`／`3000` | 同左 | `0.70`／`3000` |
| `[control].target_hat_id` | `hat-01` | `hat-01` | ファームウェア固定の `hat-01` |

[既定値の定義](../backend/app/config.py)・[音声の既定値](../backend/audio/config.py)・[設定ファイル](../backend/config.toml)・[機能フラグの警告](../backend/app/core/lifecycle.py)

作業ツリーで音声・統合・判定・制御を有効にしている場合、それは実機用のローカル構成に当たる。基準値は `git show 0d5fcb8:backend/config.toml` で確認できる。音声APIのみの利用は `[audio]` を有効にすればよい。制御接続だけが有効でもWebSocketは開くが、音声入力、融合、判定の経路を有効にするまでは発話による指令は流れない。 [lifespan](../backend/app/core/lifecycle.py)

### 実機での準備と切り分け

1. エッジPCでPortAudio、16 kHzモノラルに対応する入力、ASRと話者分離のモデルを準備する。上表の実機設定を反映し、`backend/` で `uv sync --locked` の後に `uv run --locked python -m app.main` を実行する。初回のモデル準備とマイク選択は [音声処理README](../backend/audio/README.md#起動)を参照する。
2. エッジPCの2.4 GHz・WPA2のAPにESP32を接続する。[設定例](../hardware/include/secrets.example.h)を `hardware/include/secrets.h` にコピーし、APの認証情報と `BACKEND_HOST` にAP側のIPを設定する。手順のIP例は `10.42.0.1`。`hardware/` で `pio run`、`pio run -t upload`、`pio device monitor -b 115200` を実行する。対象はESP32-S3-DevKitC-1、Arduino、`espressif32@7.0.1`。 `secrets.h` がないとビルドはエラーになる。 [PlatformIO設定](../hardware/platformio.ini)・[ESP32制御の接続手順](implementation/conn.md)
3. 同じAPの端末から `/health` が `200`、`/audio/status` が `running: true` であることを確認する。ESP32では `[WiFi] AP associated`、`[WiFi] DHCP`、`[WS] connected` の順に見る。TCPが届かなければAP側IPと待受ポートを、制御WebSocketが `403` なら `[control].enabled` と読み込まれた設定を確認する。 [ESP32制御の接続手順](implementation/conn.md)・[制御API](../backend/app/api/control.py)
4. 発話後に `/audio/latest` または `/ws/audio` で `event_id` と発話フラグを確認する。サーバーログの `Control rejected` には判定理由、`reason=not_connected` には未接続で破棄された指令が出る。`Control command generated` と `Control sent to WebSocket` は `event_id` と `command_id` で照合する。 `Control sent to WebSocket` が示すのはサーバーの送信処理の完了まで。受信・駆動はESP32側で同じ `command_id` の `[CMD] received`、`[SERVO] PWM set`、続く `[SERVO] returned PWM` と実際の動作を確認する。 [DecisionService](../backend/app/decision/service.py)・[制御通信層](../backend/app/transport/websocket.py)・[ESP32のログ出力](../hardware/src/main.cpp)
5. クールダウンが既定値の3秒なら、前回の指令生成から3秒以上空けて再度発話する。APやバックエンドを再起動した場合は、`[WS] connected` の再出力、切断中の指令が再送されないこと、クールダウン経過後の新規発話でサーボが動くことを確認する。 [実機の送受信確認](implementation/conn.md#送受信を確認する)

## 検証状況と既存資料との差分

基準コミットの `backend/` を一時ディレクトリに展開し、既存のPython 3.13.13の仮想環境を使用した。コマンドは展開先の `backend/` で実行した。 `--no-sync` は既存環境をそのまま使う指定。

| 確認項目 | 根拠・確認方法 | 結果 |
| --- | --- | --- |
| 依存関係と整形 | `uv pip check --python <既存仮想環境のPython>`、`uv run --locked --no-sync ruff check .`、`uv run --locked --no-sync ruff format --check .` | 68パッケージの整合性、Ruffの静的検査と62ファイルの整形を確認 |
| バックエンドの自動テスト | `uv run --locked --no-sync pytest`。[音声APIテスト](../backend/tests/test_audio_api.py)・[制御APIテスト](../backend/tests/test_control_api.py)・[センサ統合テスト](../backend/tests/test_sensor_integration.py) | 171件すべて成功（4.31秒）。`app` のカバレッジは95% |
| 実Uvicorn上の制御経路 | [制御統合テスト](../backend/tests/test_control_integration.py) は `FakeAudioService` から作成済みの音声イベントを投入し、音声ブリッジ、判定、Uvicorn、ループバックTCPとWebSocketを通す。判定の時計をテストが制御し、ESP32の代わりにPythonクライアントが受信する | 対象IDだけへの配信、未接続時の破棄、再接続直後のクールダウンと経過後の配信を確認 |
| ESP32のビルド・書き込みとサーボ、APの切断・復旧 | ファームウェアの分岐、タイマー、GPIO、設定を静的確認。[既存の接続レビュー](review/conn-reviewed.md) では実ビルド・書き込み・AP条件を未検証としている | 今回も実機は未確認。環境にPlatformIO CLIがなく、ビルド未実施 |
| 実マイクと推論モデル、発話からサーボまでの総合試験 | [単体テスト手順書](implementation/unit-test-procedure-v0.1.md) と [実機接続手順](implementation/conn.md) に確認手順がある | 基準コミットに対応する実測記録を確認できず、今回の実機試験も未実施 |

- [送信成功時にクールダウンを始める案](control-cooldown-after-send.md) は未適用。現行では、切断中に作った指令のクールダウンが再接続直後に残る場合がある。 [判定処理](../backend/app/decision/service.py)・[制御統合テスト](../backend/tests/test_control_integration.py)
- [制御通信仕様の `/ws/audio` 疎通手順](esp32-downlink.md#音声イベントの疎通確認) は音声購読用のクライアントを用いる手順。標準ESP32ファームウェアは `/ws/control/hat-01` に接続する。音声購読の疎通には `/ws/audio` を開く別クライアントを用いる。 [ファームウェアのsetup](../hardware/src/main.cpp)
- [接続レビュー](review/conn-reviewed.md) には設定ヘッダー省略時の代替値、5秒ごとのWi-Fi再接続、サーボ自動復帰の欠如について記録がある。基準コミットでは設定ヘッダーをビルド時に必須とし、Wi-Fiの再接続はArduinoの自動再接続に任せ、サーボは専用タスクで自動復帰する。 [現行ファームウェア](../hardware/src/main.cpp)

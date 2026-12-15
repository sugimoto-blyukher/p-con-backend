# ESP32向け通信仕様（バックエンドからの下り）

ESP32はバックエンドPCの制御WebSocketに接続し、帽子の起動指令を受信します。制御の疎通確認には、以下の接続先と設定を使用します。

## ESP32の制御接続

| 項目 | 設定・仕様 |
| --- | --- |
| 接続先 | `ws://<バックエンドPCのIP>:8000/ws/control/{hat_id}` |
| 接続例 | `ws://192.168.1.100:8000/ws/control/hat-01` |
| デバイスID | 帽子ごとに固有のIDを固定し、再接続でも同じIDを使う。空文字、空白、`/` は不可 |
| 制御対象 | `[control].target_hat_id` に一致する接続。複数台の同時接続が可能で、今回の自動判定対象は設定で指定した1台 |
| 受信形式 | WebSocketのJSONテキストメッセージ1件につき指令1件 |

```json
{
  "command_id": "52b3d776d88b412bb0dab047abb0f1ec",
  "hat_id": "hat-01",
  "action": "activate"
}
```

`command_id` は指令ごとに生成される一意な文字列です。ESP32は `hat_id` が自身のIDと一致し、`action` が `activate` の場合に、帽子の起動シーケンスを1回実行します。疎通確認では、この処理をシリアルログへの出力で代用できます。サーボ角度、GPIO、動作時間、復帰動作はESP32側で定義します。接続後の登録メッセージやACKは不要です。

同一IDで接続が重なった場合は新しい接続が有効になり、古い接続はコード `4001` で閉じます。ESP32は切断後に同じURLへ新規接続し、その接続に対する新しい指令を待ちます。未接続時の指令や、切断した接続の送信待ち指令は破棄されます。接続ごとの送信待ち枠は1件で、新しい指令が入ると待機中の古い指令を破棄します。送信タイムアウトは2秒です。

Uvicornの既定設定ではWebSocketのPing間隔とPongの待ち時間はそれぞれ20秒です。ESP32はRFC 6455のPingにPongを返せるよう、サーボ動作中も長い `delay()` などでWebSocketライブラリの処理を止めないでください。

## 実機統合テスト

1. バックエンドPCとESP32を同じ信頼できるLANへ接続します。`backend/config.toml` で `[audio]`、`[fusion]`、`[decision]`、`[control]` の `enabled` を `true` にし、`[control].target_hat_id` をESP32の固定IDに合わせます。`turn_score_threshold` は `0.7`、`cooldown_ms` は `3000` から始めます。4機能は既定で無効です。設定変更後はバックエンドを再起動します。
2. `backend/` で `uv sync --locked` を実行し、マイクとモデルを準備して `uv run --locked python -m app.main` で起動します。別端末から `/health` が `200` を返し、`/audio/status` で `running: true` になることを確認します。[音声処理の起動手順](../backend/audio/README.md#起動)
3. ESP32を制御WebSocketに接続します。マイクに向かって文末まで発話し、少し間を空けます。ESP32のシリアルログで `activate`、`command_id`、自分の `hat_id` を確認し、実機の動作を観察します。別のIDの端末を同時接続した場合は、その端末に指令が届かないことも確認します。
4. ESP32を一度切断し、同じIDで再接続します。切断中の指令が再送されず、クールダウン経過後の新しい発話で受信できることを確認します。クールダウンはバックエンドが指令を生成した時点から始まります。
5. 届かない場合は、起動時の機能設定に関する警告と、`event_id`、`command_id`、`hat_id` を含むログを確認します。`Control rejected` の `reason` で判定の棄却理由、`reason=not_connected` で未接続時の破棄、`reason=control_disabled` で制御無効時の破棄を確認できます。イベント受信・統合結果のログは `[logging].level = "DEBUG"` で表示されます。

起動判定には、音声側の `[audio.turn_taking].threshold`（既定 `0.60`）でターン終了候補になり、制御側の `[decision].turn_score_threshold`（既定 `0.70`）も満たす必要があります。制御側を `0.60` 未満に下げてその範囲の発話も拾う場合は、音声側の閾値もあわせて下げます。

マイクやESP32を使わず制御経路を確認する場合は、`backend/` で `uv run --locked pytest tests/test_control_integration.py` を実行します。制御WebSocketは平文の `ws://` を用い、アプリ認証なしで接続を受け付けます。`Control sent to WebSocket` はサーバーの送信結果を示します。ESP32の受信・実行は実機側で確認します。

## 音声イベント配信用の接続先

音声処理はバックエンドPCのマイクを使います。ESP32を受信テストに使う場合は、ESP32からバックエンドPCにWebSocket接続します。バックエンドは接続中の購読クライアントに同じ音声イベントを配信します。

| 接続先 | 用途 |
| --- | --- |
| `ws://<バックエンドPCのIP>:8000/ws/audio` | 音声イベントをJSONテキストメッセージで受信 |
| `GET http://<バックエンドPCのIP>:8000/health` | HTTP到達確認。成功時は `200` と `{"status":"ok"}` |
| `GET http://<バックエンドPCのIP>:8000/audio/status` | 音声サービスの稼働状態を確認 |
| `GET http://<バックエンドPCのIP>:8000/audio/latest` | 発話終了時刻が最新の音声イベントを同じJSON形式で取得。イベント未受信時は `204`、音声無効時は `503` |

待受設定は `0.0.0.0:8000` です。ESP32には、実際に到達できるバックエンドPCのIPアドレスと設定済みポートを指定します。音声の配信には `[audio].enabled = true` が必要です。現行の音声WebSocketにアプリ独自の認証や登録メッセージはありません。[待受・音声設定](../backend/config.toml)・[既定値](../backend/audio/config.py)・[ルーティング](../backend/app/api/router.py)・[音声API](../backend/app/api/audio.py)

## 受信データの例

以下は実装の全フィールドを含む**音声イベント**の例です。

```json
{
  "event_id": "sample-utterance",
  "source": "audio",
  "sensor_id": "microphone",
  "occurred_at": 101.0,
  "published_at": 101.02,
  "payload": {
    "utterance_id": "sample-utterance",
    "timestamp": 101.0,
    "speech_start_t": 100.0,
    "speech_end_t": 101.0,
    "detected_at": 101.006,
    "speaker_id": "person1",
    "cluster_key": "c1",
    "text": "こんにちは",
    "features": ["noun_end"],
    "turn_score": 0.8,
    "is_turn_candidate": true,
    "is_valid": true,
    "is_backchannel": false,
    "is_filler": false,
    "end_reason": "silence",
    "endpoint_delay_ms": 1,
    "asr_latency_ms": 2,
    "queue_wait_ms": 3,
    "latency_ms": 6
  }
}
```

- `event_id` は `payload.utterance_id` と一致します。音声の `source` は `audio`、`sensor_id` は `microphone` です。`speaker_id` と `cluster_key` は `null` の場合があります。
- `occurred_at` は発話終了時刻、`published_at` はサーバーでの発行時刻です。時刻はバックエンドPCの単調時計の秒値で、`*_ms` はミリ秒単位の所要時間です。
- `is_turn_candidate` は発話ターン終了の候補判定です。制御側では、有効性、相づち・フィラー、スコア、クールダウン、重複も判定します。[イベント構造](../backend/app/core/events.py)・[音声データ構造](../backend/audio/models.py)・[制御判定](../backend/app/decision/service.py)

## ESP32側の処理と接続の扱い

- **疎通確認時の処理** — WebSocketクライアントで接続し、受信したテキストメッセージを1件ずつJSONとして解析します。シリアルログで `source`、`event_id`、`payload.is_turn_candidate` を確認できます。音声イベントの受信にESP32からのアプリデータやACKは不要です。
- **実装済みの配信動作** — バックエンドは購読開始後に発行されたイベントを発行順に送信します。接続ごとの待ち行列が上限（設定値64件）に達して新着が来ると、最も古い未送信イベントを破棄します。音声が無効な場合は接続を受理しません。
- **接続維持・切断・再接続** — イベントがない間、アプリは配信を待ちます。サーバーは切断を検知すると購読を解除します。再接続はESP32から新規接続し、その時点以降のイベントを受信します。切断中のイベントは再送されません。アプリ独自のハートビートやアイドルタイムアウト、再接続の間隔・回数は定義されていません。[WebSocket処理](../backend/app/api/audio.py)・[配信キュー](../backend/app/core/dispatcher.py)・[キュー設定](../backend/config.toml)

## 音声イベントの疎通確認

1. バックエンドPCでマイクとモデルを準備し、`[audio].enabled = true` を確認します。`backend/` で `uv sync --locked` を実行し、`uv run --locked python -m app.main` で起動します。[音声処理の起動手順](../backend/audio/README.md#起動)
2. ESP32と同じネットワークにある端末から `/health` が `200` を返し、`/audio/status` が `enabled: true` と `running: true` を返すことを確認します。`status` が `waiting` なら初回イベント待ちです。
3. ESP32から `/ws/audio` に接続し、マイクに向けて発話してから間を空けます。ESP32のログでJSONを受信できることと、`event_id` が `payload.utterance_id` と一致することを確認します。
4. ESP32から一度切断して再接続し、新たに発話して再び受信できることを確認します。マイクなしでバックエンド側のWebSocket配信を試す場合は、`backend/` で `uv run --locked pytest tests/test_audio_api.py::test_audio_websocket_over_uvicorn` を実行できます。[模擬音声イベントによる通信テスト](../backend/tests/test_audio_api.py)

## 今回の範囲外

| 状態 | 項目 |
| --- | --- |
| 未実装 | 画像認識・IMUなどの入力を加える融合処理、話者IDと帽子IDの自動対応付け |
| ESP32側の実装対象 | アクチュエータの動作・復帰、切断時のローカル動作、再接続間隔 |
| 未実装 | 認証、受信ACK、実行結果通知 |

[現行のセンサー接続](../backend/app/core/lifecycle.py)・[マルチセンサー基盤の設計](multi-sensor.md)・[APIの登録状況](../backend/app/api/router.py)・[制御WebSocket通信層](../backend/app/transport/websocket.py)・[既存設計資料](backend-base.md)

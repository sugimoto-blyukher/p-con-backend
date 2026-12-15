# バックエンド

Python 3.13 と uv を使用します。以下のコマンドは `backend/` で実行します。

## 起動

```bash
uv sync --locked
uv run --locked python -m app.main
```

`config.toml` で待受ホスト、ポート、ログレベル、協調動作フラグを設定します。
既定の待受先は `0.0.0.0:8000` です。状態はプロセス内で保持するため、Uvicorn は単一ワーカーで起動します。

開発時は Uvicorn のファクトリと CLI オプションで待受先を指定できます。

```bash
uv run --locked uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --workers 1
```

既存の Docker イメージでは `app.main:app` を使います。現行のイメージには TOML が含まれないため、互換エントリーポイントは既定値で起動します。設定を渡す場合は、コンテナの `/app/config.toml` にマウントします。待受先は Docker の Uvicorn コマンドで指定します。

## 起動確認

- `curl http://localhost:8000/health` は `{"status":"ok"}` を返します。
- Swagger UI は `http://localhost:8000/docs`、ReDoc は `http://localhost:8000/redoc`、OpenAPI 定義は `http://localhost:8000/openapi.json` にあります。

## 音声イベント API

音声処理を使用する場合は `[audio]` の `enabled = true` を設定して再起動します。マイクとモデルの準備は [音声処理 README](audio/README.md) を参照してください。設定を省略した場合は無効です。

```bash
curl http://localhost:8000/audio/status
curl -i http://localhost:8000/audio/latest
```

- `GET /audio/status` は `enabled`、`running`、`status`、`events_published`、`events_dropped` を返します。`waiting` はサービスが稼働中で初回イベントを待っている状態です。受信後は `running`、異常停止時は `error`、停止時は `stopped`、無効時は `disabled` です。
- `GET /audio/latest` は発話終了時刻が最新のイベントを返します。繰り返し取得できます。未受信なら HTTP 204、音声無効なら HTTP 503 です。
- `ws://localhost:8000/ws/audio` に接続すると、接続後に発行された音声イベントを順次受信します。無効時はハンドシェイクを拒否します。WebSocket ごとに独立した有界キューがあり、満杯時は最も古いイベントを破棄します。

REST と WebSocket は `event_id`、`source`、`sensor_id`、`occurred_at`、`published_at`、`payload` を持つ同一形式です。音声の `sensor_id` は `microphone`、`event_id` は `payload.utterance_id` と同じ値です。`payload` には文字起こし、話者、判定、遅延など [`AudioEvent`](audio/models.py) の全項目が含まれます。時刻はサーバーの単調増加時計の秒値です。`occurred_at` は発話終了、`published_at` は Dispatcher による受付時刻です。ASR 結果が発話順と前後しても、WebSocket には発行順に配信します。

`events_published` は Dispatcher の受付数です。`events_dropped` は音声サービスの出力キューと各購読キューでの容量超過による破棄回数の合計です。同じイベントを複数の購読者が取りこぼした場合は購読者ごとに数えます。マイクフレーム、ASR 入力、終了時のキュー破棄は別扱いです。`[dispatcher]` の `subscriber_queue_size` は購読者ごと・センサ種別ごとの容量です。`[dispatcher.audio_bridge]` でポーリング間隔と最大バッチを調整できます。Dispatcher と Subscription の `stats` で発行数、配送数、購読者数、滞留数、破棄数、購読キューから取り出すまでの遅延を確認できます。WebSocket の接続と切断は INFO、購読終了時の詳細は DEBUG に記録します。

## 画像認識・IMU の接続

1. センサごとに固有 ID と不変なペイロードを定義します。中身も不変なタプル、`@dataclass(frozen=True)`、Pydantic の凍結モデルを使えます。NumPy の数値スカラーはそのまま使えます。配列は必要な値を不変型に変換して渡します。
2. センサごとに処理単位と入力キューを用意します。スレッドやプロセスから受け渡す場合はセンサ専用の有界キューを作り、FastAPI のイベントループ上でバッチ上限付きのブリッジを動かします。重い推論は独立したワーカーで実行し、画像認識の推論スレッド数はそのワーカーの設定で調整します。
3. イベントループ上から `dispatcher.publish(SensorSource.VISION, sensor_id, payload, occurred_at=received_at)` の形で発行します。IMU は `SensorSource.IMU` を使用します。外部デバイスはバックエンドで受信した時点の `time.perf_counter()` を使い、デバイス時計は必要に応じてペイロードの別項目に格納します。
4. サービスとブリッジの起動・停止を `app/core/lifecycle.py` に組み込みます。別処理でイベントを使う場合は `dispatcher.subscribe(...)` で専用キューを取得し、終了時に `unsubscribe(subscription.id)` を呼びます。複数種別を購読すると、未読イベントのある種別から順番に1件ずつ取り出します。容量超過時の破棄は同じ種別内で起こります。確実な配送が必要な制御コマンドには別経路を使います。

## 検証

```bash
uv pip check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
```

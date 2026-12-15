# ESP32制御の接続手順

## エッジPCを準備する

1. エッジPCのホットスポットを 2.4 GHz・WPA2 に設定し、`ip -4 addr show` で AP 側の IP が `10.42.0.1` であることを確認します。ESP32 と疎通確認用の端末をこの AP に接続します。
2. 実機試験前の `backend/config.toml` を控えます。試験用の設定では `[server]` を `host = "0.0.0.0"`、`port = 8000` とし、`[audio]`、`[fusion]`、`[decision]`、`[control]` をすべて `enabled = true` にします。`[control].target_hat_id` は ESP32 の固定 ID `"hat-01"` に合わせます。
3. エッジPCでマイクと音声認識モデルを準備し、リポジトリのルートから起動します。[音声処理の起動手順](../../backend/audio/README.md#起動)

   ```bash
   cd backend
   uv sync --locked
   OPENBLAS_NUM_THREADS=1 uv run --locked python -m app.main
   ```

   Docker で実施する場合は `-p 8000:8000` を指定し、実機試験用の TOML を `/app/config.toml` に読み取り専用でマウントします。音声の統合試験にはコンテナから利用できるマイクとモデルも必要です。

4. `ss -ltn 'sport = :8000'` で `0.0.0.0:8000` の待受を確認します。同じ AP に接続した端末から `http://10.42.0.1:8000/health` が `200`、`http://10.42.0.1:8000/audio/status` が `running: true` を返すことを確認します。WebSocket クライアントで単体確認する場合、`ws://10.42.0.1:8000/ws/control/hat-01` のハンドシェイクは制御有効時に `101`、既定の無効設定で `403` になります。同じ ID の接続は置き換わるため、単体確認は ESP32 を接続する前に行います。

## ESP32 を書き込む

1. `hardware/include/secrets.example.h` を `hardware/include/secrets.h` にコピーし、AP の SSID とパスワードを設定します。`BACKEND_HOST` は AP 側の IP に合わせます。`secrets.h` は Git 管理外で、未作成の場合はビルドが止まります。
2. ESP32-S3-DevKitC-1 の `UART` ポートに USB ケーブルを接続します。リポジトリのルートから次のコマンドを実行します。複数ポートがある場合は `pio device list` で UART ポートを特定し、書き込みとモニターにそれぞれ `--upload-port` と `--port` で指定します。

   ```bash
   cd hardware
   pio run
   pio run -t upload
   pio device monitor -b 115200
   ```

3. モニターで `[BOOT]` の接続先、`[WiFi] AP associated`、`[WiFi] DHCP` の IP・ゲートウェイ、`[WS] connected` の順に確認します。`/health` が応答しても WebSocket が `403` の場合は制御の有効化と設定ファイルの読み込みを確認します。TCP が接続できない場合は AP 側の IP と待受を確認します。

## 指令を受け取る

バックエンドは1指令につき1件のJSONテキストメッセージを送ります。

```json
{"command_id":"cmd-001","hat_id":"hat-01","action":"activate"}
```

ESP32 は `command_id` が空でない文字列で、`hat_id` が自身の ID と一致し、`action` が `activate` のときにサーボを 180° に動かし、2 秒後に 0° に戻します。保持中の再受信で期限が延び、ボタンを押すとタイマーを解除して角度が切り替わります。登録メッセージや ACK は不要です。切断後は同じ URL に自動で再接続し、新しい指令を待ちます。

## 送受信を確認する

1. マイクに向かって発話し、文末で少し間を空けます。バックエンドの `Control sent to WebSocket` と ESP32 の `command_id` を照合し、`[SERVO] PWM set` と `[SERVO] returned PWM`、実際のサーボ動作を確認します。前回の指令から 3 秒以上空け、同じ動作をもう一度確認します。
2. デモ前に AP とバックエンドを別々に再起動し、接続を復旧するたびに `[WS] connected` が出て、新しい発話でサーボが動くことを確認します。切断中に生成した指令は再送されません。
3. 試験が終わったらバックエンドを停止し、`backend/config.toml` を試験前の内容へ戻します。

[詳しい通信仕様とトラブルシューティング](../esp32-downlink.md)

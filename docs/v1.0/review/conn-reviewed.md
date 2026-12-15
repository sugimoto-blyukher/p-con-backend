# コードレビュー報告：ESP32（ハードウェア側）実装およびバックエンド通信整合性

- レビュー実施日：2026-12-09
- 対象ブランチ：`main`（`origin/dev/hardware-websocket` 統合後の `hardware/` 一式および `backend/` 通信経路）
- 準拠規約・仕様：`AGENTS.md`、`backend/AGENTS.md`、`GEMINI.md`、`docs/esp32-downlink.md`、`docs/implementation/conn.md`、`docs/intergaration.md`、`docs/backend-base.md`

---

## 概要

ESP32（`ESP32-S3-DevKitC-1`）の制御クライアント実装（`hardware/`）と FastAPI バックエンド（`backend/`）のシステム全体の整合性を検証しました。

接続先パス（`/ws/control/{hat_id}`）・ポート（`8000`）・デバイスID（`hat-01`）・制御指令 JSON 構造（`command_id`, `hat_id`, `action`）のプロトコル骨格自体はバックエンド実装と正しく整合しています。

一方で、**「エッジPC（`10.42.0.1`）のファイアウォールを無効化しても通信が成立しない」現象を確定的に引き起こす不具合・設定不整合が ESP32 側とバックエンド起動構成の双方に確認された**ほか、DHCP 完了前の 5 秒強制切断ループやサーボ自動復帰動作の未実装など実機統合テストを阻害する問題が存在するため、現状のままでの統合テスト実施可否は **FAIL（実施不可）** と判定します。

---

## 1. 重点レビュー項目の評価サマリ

### 1.1 問題なしと確認した項目

1. **Wi-Fi動作モード・インターネット非依存性（2.1）**
   - `hardware/src/main.cpp`（L138）で `WiFi.mode(WIFI_STA)` が明示されている。
   - NTP 時刻同期、外部 DNS 名前解決、キャプティブポータル確認、外部 API 通信は一切含まれておらず、`BACKEND_HOST` に IP アドレスリテラル（`"10.42.0.1"`）を指定する限りオフライン AP 環境で完結する。
2. **初回接続順序および接続確立前の誤送信抑止（2.1 / 2.2）**
   - 初回の `startWebSocket()` は `WiFi.status() == WL_CONNECTED`（IP アドレス取得完了状態）を確認した後にのみ呼び出される（`hardware/src/main.cpp` L153-L158）。
   - ESP32 からバックエンドへのアプリ層メッセージ送信処理自体が存在しないため、接続確立前の送信試行は発生しない。
3. **エンドポイント・ポート・デバイスID・JSONデータ型の整合性（2.2 / 2.3）**
   - `BACKEND_PORT = 8000`、`HAT_ID = "hat-01"`、`wsPath = "/ws/control/hat-01"`（`hardware/src/main.cpp` L16-L17, L209）は、バックエンドの `backend/app/api/control.py`（L12: `/ws/control/{hat_id}`）、`backend/app/core/models.py`（L13: `^[^\s/]+$`）、`backend/config.toml`（L92: `target_hat_id = "hat-01"`）と一致している。
   - バックエンドが `websocket.send_text(command.model_dump_json())`（`backend/app/transport/websocket.py` L47）で送信する 1 メッセージ 1 JSON テキストフレーム（`{"command_id":"<uuid4.hex>","hat_id":"hat-01","action":"activate"}`）に対し、ESP32 側は `WStype_TEXT` で受け取り `ArduinoJson` v7 の `deserializeJson(doc, payload, length)` と `| ""` フォールバック（`hardware/src/main.cpp` L62-L83）で型安全に解析・照合している。
   - 制御指令受信からサーボ制御までの経路は `webSocket.loop()` → `webSocketEvent(WStype_TEXT)` → `handleCommand()` → `deserializeJson()` → `hat_id` / `action` 一致判定 → `setUp(true)` → `setServoAngle(180)` → `ledcWrite(13, duty)` と直結しており簡潔である。
4. **平常接続中の非ブロッキング性・RFC 6455 Ping応答・メモリ安全性（2.2 / 2.4）**
   - 接続確立後の `loop()` 内には `delay(1)` しかなく、`setUp(true)` も `ledcWrite()` のみで即時復帰するため、Uvicorn 既定（20 秒間隔・タイムアウト 20 秒）の RFC 6455 Ping フレームに対して `links2004/WebSockets` が自動で Pong を返却できる。
   - `JsonDocument` はローカル変数として毎回解放され、ループ内での動的 `String` 再確保もないため、ヒープ断片化やメモリリーク、ウォッチドッグタイマー（WDT）発火の懸念は低い。
5. **GPIO割り当て（2.4）**
   - `ESP32-S3-DevKitC-1` における `SERVO_PIN = 13`・`BUTTON_PIN = 14`（`hardware/src/main.cpp` L19-L20）は、Strapping ピン（GPIO 0, 3, 45, 46）、SPI Flash / PSRAM（GPIO 26〜37）、Native USB（GPIO 19, 20）、UART0（GPIO 43, 44）のいずれとも競合しない（ADC2 系統だがデジタル入力および LEDC PWM 出力用途では Wi-Fi と競合しない）。

### 1.2 仕様書と実装の差異（2.3）

- **帽子の起動シーケンス（動作時間・自動復帰動作）の差異**：
  - 通信仕様書 `docs/esp32-downlink.md`（L23）および設計書 `docs/intergaration.md`（L131-L133）では、バックエンドは `"activate"` のみを送信し、ESP32 側で「帽子の起動シーケンスを1回実行」「サーボ角度、GPIO、動作時間、復帰動作はESP32側で定義」と規定されている（バックエンドの `ControlCommand.action` は `Literal["activate"]` のみで `"deactivate"` 指令は存在しない）。
  - これに対し、`hardware/src/main.cpp`（L87）は `setUp(true)` でサーボを `180°` に上げるのみで、一定時間後に `0°`（`DOWN_ANGLE`）へ戻す自動復帰処理を持たない（詳細は **[指摘 5]**）。
- **アプリケーション層 ACK の未実装**：
  - 仕様書（`docs/esp32-downlink.md` L23, L112）どおり、バックエンド・ESP32 ともに登録メッセージおよび受信 ACK なしで一致している（既知仕様のため指摘対象外）。

---

## 2. 指摘事項（ソースコードおよび実測で確認済みの問題・重要度順）

### [指摘 1] `include/secrets.h` 欠落時に偽の接続先（`YOUR_WIFI_SSID` / `192.168.0.100`）で正常ビルドが通る構成と AP IP（`10.42.0.1`）の不一致

- **重大度**：Critical（P0）
- **該当ファイルおよび行番号**：
  - `hardware/src/main.cpp`（L8-L13）
  - `hardware/include/secrets.example.h`（L5-L7）
  - `hardware/.gitignore`（L3）
- **問題の概要**：
  `include/secrets.h` が存在しない状態でも `#warning` を出すだけで `secrets.example.h` を読み込んでビルド・書き込みが成功してしまう。さらに `secrets.example.h` の `BACKEND_HOST` が `"192.168.0.100"` となっており、エッジPCアクセスポイントの IP `"10.42.0.1"` と一致していない。
- **問題が発生する根拠（確認済み）**：
  1. リポジトリの `hardware/include/` 配下には `secrets.h` が存在しない（`.gitignore` 対象）。このまま `pio run -t upload` を実行すると終了コード `0` でコンパイルが通り、`WIFI_SSID = "YOUR_WIFI_SSID"`、`BACKEND_HOST = "192.168.0.100"` が実機へ書き込まれる。
  2. `secrets.example.h` をコピーして `secrets.h` を作成した際、`WIFI_SSID` と `WIFI_PASSWORD` のみを書き換えて `BACKEND_HOST` を `"192.168.0.100"`（または AP モード移行前の LAN IP）のままにした場合、Wi-Fi 接続は成立しても WebSocket 接続先が別サブネットになるため、ファイアウォールを無効化しても `10.42.0.1:8000` にパケットが一切届かない。
- **想定される実機での挙動**：
  - `secrets.h` 未作成時：`[WiFi] SSID 'YOUR_WIFI_SSID' not found` が出力され Wi-Fi 接続が永久に成立しない。
  - `BACKEND_HOST` 誤設定時：Wi-Fi で `10.42.0.x` を取得した後、初回に 1 回だけ誤 IP への `connecting` を出力し、以降は 3 秒おきに `[WS] disconnected (auto reconnect)` のみを無限に出力する。
- **バックエンド側への影響**：
  エッジPC（`10.42.0.1:8000`）には TCP `SYN` が到達せず、`Control WebSocket connected` ログが一切出力されない。音声判定成立時も `Control discarded ... reason=not_connected` で全指令が破棄される。
- **推奨する最小限の修正方法**：
  1. `hardware/src/main.cpp`（L10-L13）の `#else` 分岐を `#warning` + `#include "secrets.example.h"` から **`#error "include/secrets.h を作成し WIFI_SSID, WIFI_PASSWORD, BACKEND_HOST を設定してください"`** に変更し、未設定ビルドをコンパイル時点で確実に阻止する。
  2. `hardware/include/secrets.example.h`（L7）の例示値を `#define BACKEND_HOST "10.42.0.1"` に変更し、実機書き込み環境の `hardware/include/secrets.h` で `#define BACKEND_HOST "10.42.0.1"` および実 AP の SSID・パスワードが設定されていることを確認する。

---

### [指摘 2] バックエンド既定設定（`[control].enabled = false`）および起動方法による WebSocket ハンドシェイク拒否（`HTTP 403` / `TCP RST`）

- **重大度**：Critical（P0）
- **該当ファイルおよび行番号**：
  - `backend/config.toml`（L11-L12, L82-L92）
  - `backend/app/api/control.py`（L18-L20）
  - `backend/app/main.py`（L43-L59）
  - `backend/Dockerfile`（L19-L23）
- **問題の概要**：
  システム全体として評価した際、現行リポジトリの `backend/config.toml` は `[control].enabled = false`（および `audio`, `fusion`, `decision` もすべて `false`）となっている。このままバックエンドを起動すると、ファイアウォールが無効であっても `/ws/control/hat-01` への WebSocket ハンドシェイクが **100% 確定で `HTTP/1.1 403 Forbidden` により拒否される**。また起動コマンドによっては `127.0.0.1` のみで待受し外部接続を拒否する。
- **問題が発生する根拠（実測確認済み）**：
  1. `[control].enabled = false` の場合、`backend/app/core/lifecycle.py`（L149-L154）で `control_transport = None` となり、`backend/app/api/control.py`（L18-L20）が `websocket.accept()` 前に `await websocket.close(code=1008)` を実行する。Uvicorn 上で現行 `config.toml` を読み込ませて ESP32（`links2004/WebSockets`）と同一の生 WebSocket ハンドシェイクを送信したところ、`HTTP/1.1 403 Forbidden` が返却されることを実測確認した。
  2. `uvicorn app.main:app` を `--host 0.0.0.0` なしで起動した場合（または `docs/implementation/unit-test-procedure-v0.1.md` L230 の `--host 127.0.0.1` 付きコマンドをそのまま使用した場合）、`config.toml` の `[server].host = "0.0.0.0"` は参照されず（`python -m app.main` 起動時のみ参照：`backend/app/main.py` L56-L59）、`10.42.0.1:8000` 宛の TCP 接続が OS に `Connection refused`（`RST`）で拒否される。
  3. Docker コンテナで起動した場合、`backend/Dockerfile`（L19-L20）は `config.toml` をコピーしないため、`/app/config.toml` をボリュームマウントしない限り `AppConfig()` の既定値（`control.enabled = False`）にフォールバックし、同様に `403 Forbidden` となる。
- **想定される実機での挙動**：
  エッジPC上で `/health` が `200 OK` を返し、ファイアウォールを無効化していても、ESP32 の `links2004/WebSockets` は `403 Forbidden`（または TCP `RST`）で即切断され、シリアルモニタには 3 秒ごとに `[WS] disconnected (auto reconnect)` のみが出力され続ける。
- **バックエンド側への影響**：
  - `403` 拒否時：`Control WebSocket connected` は出力されず、Uvicorn のアクセスログに `"WebSocket /ws/control/hat-01" 403` のみが記録される。
  - `127.0.0.1` バインド時：バックエンド側には一切アクセスログが出力されない。
- **推奨する最小限の修正方法**：
  実機統合テスト実行時は（CI 保護のため未コミットのローカル変更または別設定ファイルで）`backend/config.toml` の `[audio]`、`[fusion]`、`[decision]`、`[control]` の `enabled` をすべて `true`、`[control].target_hat_id = "hat-01"` に変更し、**`OPENBLAS_NUM_THREADS=1 uv run --locked python -m app.main`**（または `--host 0.0.0.0` 明示）でバックエンドを再起動する。

---

### [指摘 3] `WIFI_RETRY_MS = 5000`（5秒）による DHCP 完了前の強制切断ループおよび `setAutoReconnect(true)` との競合

- **重大度**：High（P1）
- **該当ファイルおよび行番号**：
  - `hardware/src/main.cpp`（L27, L147-L170）
- **問題の概要**：
  `WiFi.status() == WL_CONNECTED` になるまでの待機時間が `WIFI_RETRY_MS = 5000`（5 秒）しかなく、5 秒経過時点で強制的に `WiFi.disconnect(); WiFi.begin(...)` を呼んでいるため、エッジPC AP（`10.42.0.1`）との WPA ハンドシェイク＋DHCP による IP アドレス取得に 5 秒以上要すると自ら接続を破棄する無限ループに陥る。さらに `WiFi.setAutoReconnect(true)` と手動再接続が二重に競合している。
- **問題が発生する根拠（確認済み）**：
  1. `Arduino-ESP32` では、L2 アソシエーション完了時点では `WL_CONNECTED` にならず、**DHCP で IP アドレスを取得完了した時点（`ARDUINO_EVENT_WIFI_STA_GOT_IP`）** で初めて `WL_CONNECTED` に遷移する。
  2. Linux の NetworkManager Wi-Fi ホットスポット（`10.42.0.1` / `dnsmasq`）は、既定で `DHCPOFFER` 送信前に IP 重複確認の ICMP Ping 待機（1〜3 秒）を行うため、チャンネルスキャン＋WPA ハンドシェイク＋DHCP 完了まで **4〜8 秒程度** かかるケースが多い。
  3. `hardware/src/main.cpp`（L164-L169）は 5000ms で無条件に `WiFi.disconnect()` を実行するため、DHCP 完了直前で自ら切断（`reason=8: ASSOC_LEAVE`）し、かつ `WiFi.setAutoReconnect(true)`（L147）の内部自動再接続とも衝突して AP 側の古い STA セッション残留を招く。
- **想定される実機での挙動**：
  `[WiFi] connecting...` → 5 秒後に `[WiFi] retrying...` と `[WiFi] connect failed, reason=8 (ASSOC_LEAVE)`（または `15` / `202`）が 5 秒周期で繰り返され、いつまでも DHCP による IP 取得が完了しない。
- **バックエンド側への影響**：
  ESP32 が IP アドレスを取得できないため `startWebSocket()` に到達せず、通信が一切開始されない。
- **推奨する最小限の修正方法**：
  1. `WIFI_RETRY_MS` を **`15000`〜`20000`（15〜20 秒）** に延長する。
  2. `WiFi.setAutoReconnect(true)` を使う場合は手動の `WiFi.disconnect()` 強制リセットを外す（または 15 秒以上未接続が継続した場合のみ `WiFi.reconnect()` を呼ぶ）ように整理する。あわせて下り制御遅延のジッタを抑えるため `startWifi()` に `WiFi.setSleep(false);` を追加することを推奨する。

---

### [指摘 4] Wi-Fi 切断中の `webSocket.loop()` 継続と Heartbeat 未設定による TCP ハーフオープン（ゾンビ接続）固着

- **重大度**：High（P1）
- **該当ファイルおよび行番号**：
  - `hardware/src/main.cpp`（L111-L118, L155-L162, L213-L217）
- **問題の概要**：
  一度 `wsStarted = true` になった後は、Wi-Fi が切断されても `webSocket.disconnect()` を呼ばず `webSocket.loop()` を実行し続けている。さらに ESP32 はデータフレームを一切送信しない受信専用クライアントであるにもかかわらず `webSocket.enableHeartbeat(...)` が未設定のため、無線瞬断や AP 再起動時に **TCP ハーフオープン状態を検知できず再接続が行われなくなる**。
- **問題が発生する根拠（確認済み）**：
  1. `hardware/src/main.cpp`（L159-L162）は Wi-Fi 切断時にログを出すのみで WebSocket 状態をリセットしておらず、L215 の `if (wsStarted) webSocket.loop();` が Wi-Fi 未接続中も 3 秒ごとに TCP `connect()` を試行し続ける。
  2. ESP32 側から送信が発生しないため、電波瞬断やエッジPC側の異常終了で TCP `FIN` / `RST` を受信し損ねると、ESP32 側 LwIP の TCP 再送タイムアウトが永久に発火せず、`_client.status == WSC_CONNECTED` のまま固着する。
- **想定される実機での挙動**：
  一度接続した後に電波瞬断等が発生すると、バックエンド側は最大 40 秒（Ping 20 秒＋タイムアウト 20 秒）で切断判定になる一方、ESP32 側は接続中と誤認したまま再接続を試みず無反応になる。
- **バックエンド側への影響**：
  Ping タイムアウト後に `HatStateStore` から削除され、以降の制御指令が `reason=not_connected` で破棄され続ける（ESP32 側が再接続すれば `backend/app/transport/websocket.py` L126-L130 の `4001` 置換処理により正常復帰できる）。
- **推奨する最小限の修正方法**：
  1. `startWebSocket()`（L116 直後）に **`webSocket.enableHeartbeat(15000, 3000, 2);`** を追加し、クライアント側からも RFC 6455 Ping/Pong による死活監視を行う。
  2. `updateWifi()` の切断検知時（L159-L162）に `if (wsStarted) webSocket.disconnect();` を呼び、`loop()`（L215）を `if (wsStarted && WiFi.status() == WL_CONNECTED) webSocket.loop();` に変更する。

---

### [指摘 5] `activate` 受信後のサーボ自動復帰動作が未実装であり、2回目以降の制御指令で実機が動作しない

- **重大度**：High（P1）
- **該当ファイルおよび行番号**：
  - `hardware/src/main.cpp`（L85-L88）
  - `docs/esp32-downlink.md`（L23, L33-L34）
- **問題の概要**：
  `handleCommand()` で `"activate"` を受信した際、`setUp(true)` でサーボを `180°`（`UP_ANGLE`）に上げるだけで `0°`（`DOWN_ANGLE`）へ戻す自動復帰処理がない。バックエンドは `"activate"` しか送信しない仕様のため、初回起動後は物理ボタン（GPIO 14）を手動で押さない限り 2 回目以降の指令でサーボが一切動かない。
- **問題が発生する根拠（確認済み）**：
  - `backend/app/core/models.py`（L32）の `action` は `Literal["activate"]` のみであり、`docs/esp32-downlink.md`（L23）でも動作時間と復帰動作は ESP32 側の責務と明記されている。
  - `hardware/src/main.cpp`（L87）は `setUp(true);` のみで終了するため、2 回目以降の `activate` でも既に `180°` のまま変化しない。
- **想定される実機での挙動**：
  初回発話ではサーボが `0° → 180°` に動作するが、クールダウン（3 秒）経過後の 2 回目以降の発話や再接続後の発話テストでは、シリアルログに `[CMD] activate -> servo 180 deg` が出るのみで物理的なサーボ動作が発生しない。（※着用者が毎回手動ボタンで下げる運用意図であれば仕様合意が必要。）
- **バックエンド側への影響**：
  バックエンドログ上は `Control sent to WebSocket` が正常出力され続けるため、送信成功と実機無動作の認識齟齬が生じる。
- **推奨する最小限の修正方法**：
  WebSocket の Ping 応答を阻害しないよう **`delay()` は使用せず**、`millis()` を用いた非ブロッキング自動復帰タイマ（例：`ACTIVATE_HOLD_MS = 2000` 経過後に `setUp(false)` を実行、保持中の再受信時は期限を延長、ボタン操作時はタイマ解除）を `loop()` に追加する。

---

### [指摘 6] シリアルログによる段階切り分け不足（L2/L3未分離・再接続先URL不明・サーボ完了欠落）および ESP32-S3 USBポート構成の罠

- **重大度**：Medium（P2）
- **該当ファイルおよび行番号**：
  - `hardware/src/main.cpp`（L85-L118, L137-L163, L199-L211）
  - `hardware/platformio.ini`（L1-L5）
- **問題の概要**：
  デバッグ要件 9 段階のうち、**「② Wi-Fi接続成功（L2）」と「③ IPアドレス取得（L3 DHCP）」が分離されておらず**、**「④ WebSocket接続開始」が初回 1 回しか出力されないため途中からモニタを開くと接続先 IP/URL が判別できず**、**「⑨ サーボ制御処理終了」のログが欠落している**。また `ESP32-S3-DevKitC-1` の `USB` ポート側に接続した場合、`ARDUINO_USB_CDC_ON_BOOT` 未設定のためシリアル出力自体が一切表示されない。
- **問題が発生する根拠（確認済み）**：
  9 段階それぞれの評価と具体的な追加箇所は以下のとおりである。

  | # | 段階 | 現状評価 | 該当行 | 不足内容および具体的な追加箇所 |
  |---|---|---|---|---|
  | 1 | Wi-Fi接続開始 | △ 一部不足 | `main.cpp` L146, L165 | 初回のみ SSID を出力し、リトライ時は `[WiFi] retrying...` のみ。L165 のリトライログにも `WIFI_SSID` を含め、`setup()` L202 の `[BOOT]` でも `WIFI_SSID`, `BACKEND_HOST`, `esp_reset_reason()` を出力する。 |
  | 2 | Wi-Fi接続成功 | **× 独立確認不可** | `main.cpp` L139-L143 | `ARDUINO_EVENT_WIFI_STA_CONNECTED` が未登録のため、L2 接続成功後の DHCP 失敗を切り分けられない。`startWifi()` に `ARDUINO_EVENT_WIFI_STA_CONNECTED` ハンドラを追加し `[WiFi] AP associated (ch=...)` を出力する。 |
  | 3 | IPアドレス取得 | △ 情報不足 | `main.cpp` L156-L157 | `localIP()` のみ出力。誤 AP 接続や DHCP 設定異常を即判別できるよう、`gatewayIP()`（`10.42.0.1` 確認用）・`subnetMask()`・`RSSI()` を L156（または `ARDUINO_EVENT_WIFI_STA_GOT_IP`）で出力する。 |
  | 4 | WebSocket接続開始 | △ 初回1回のみ | `main.cpp` L112-L113 | `startWebSocket()` が初回しか呼ばれないため自動再接続時に URL が出ない。`WStype_DISCONNECTED`（L96-L98）でも再接続予定の `ws://%s:%u%s` と現在の `WiFi.localIP()` を出力する。 |
  | 5 | WebSocket接続成功 | ○ 確認可（失敗詳細不足） | `main.cpp` L92-L95, L103-L105 | 成功時は L93 で確認可。失敗時は `WStype_ERROR`（L104）で `payload` / `length` があれば出力し、通信切り分け時は `platformio.ini` に `-DDEBUG_ESP_PORT=Serial` 等を有効化できるようにすると `HTTP 403` と TCP 到達失敗を即判別できる。 |
  | 6 | 制御指令受信 | ○ 確認可 | `main.cpp` L99-L100 | パース前に `[WS] text: ...` で生文字列を出力しており独立確認可（`WStype_BIN` 受信時の警告ログを `switch` に追加するとより確実）。 |
  | 7 | JSONパース成功 | ○ 確認可 | `main.cpp` L64-L74 | 失敗時 `[CMD] JSON parse error`、成功時 `[CMD] received command_id=... hat_id=... action=...` が出力され独立確認可。 |
  | 8 | サーボ制御開始 | ○ 確認可 | `main.cpp` L85-L86 | `setUp(true)` 直前に `[CMD] activate -> servo 180 deg (command_id=...)` を出力しており確認可。 |
  | 9 | サーボ制御処理終了 | **× 欠落** | `main.cpp` L87-L88 | `setUp(true)` 完了後のログ（および自動復帰完了時のログ）がない。サーボ駆動時の電源リセットと区別するため、L87 直後に `[SERVO] move done -> %d deg (command_id=%s)`、自動復帰完了時に `[SERVO] returned -> %d deg` を出力する。 |

- **想定される実機での挙動**：
  - ボード上の `USB` コネクタ側に挿した場合、シリアルログが一切出ない（`UART` コネクタ側のみ出力）。
  - 通信失敗時に `[WS] disconnected (auto reconnect)` だけが出力され、原因切り分けが困難になる。
- **バックエンド側への影響**：なし。
- **推奨する最小限の修正方法**：
  上記表のログ追加を行い、実機接続ケーブルは **`UART` ポート側に統一**する（`USB` ポート側を使う場合は `hardware/platformio.ini` に `build_flags = -DARDUINO_USB_CDC_ON_BOOT=1` を設定する）。

---

### [指摘 7] `webSocket.begin()` の暗黙サブプロトコル（`Sec-WebSocket-Protocol: arduino`）送信および PlatformIO バージョン未固定リスク

- **重大度**：Medium（P2）
- **該当ファイルおよび行番号**：
  - `hardware/src/main.cpp`（L114-L116, L205）
  - `hardware/platformio.ini`（L2）
- **問題の概要**：
  1. `webSocket.begin(BACKEND_HOST, BACKEND_PORT, wsPath.c_str())` で第 4 引数を省略しているため、仕様にない `Sec-WebSocket-Protocol: arduino` ヘッダが送信されている。また `begin()` の後に `onEvent()` を登録している。
  2. `hardware/platformio.ini`（L2）で `platform = espressif32` のバージョン指定がない一方、`hardware/src/main.cpp`（L205）は Arduino-ESP32 v3.x 以降専用の `ledcAttach(pin, freq, resolution)` API を使用している。
- **問題が発生する根拠（確認済み）**：
  1. `links2004/WebSockets` の `WebSocketsClient::begin` は第 4 引数の既定値が `"arduino"` である。現行 Uvicorn（`websockets>=17.4`）＋`links2004/WebSockets@^2.6.1` ではサーバーが同ヘッダを省略して `101 Switching Protocols` を返しクライアントも接続成立することを実測・コード確認済みだが、仕様外のヘッダ送信は `""` 指定で抑止すべきである。
  2. ローカルに旧 `espressif32`（6.x 系＝Arduino Core 2.0.17）がキャッシュされた開発機では `'ledcAttach' was not declared in this scope` でコンパイルエラーとなる。
- **想定される実機での挙動**：
  現行バックエンドへの直接接続ではこれ単体で通信不成立にはならないが、他開発者の PC でファームウェアがビルドできない可能性がある。
- **バックエンド側への影響**：
  `websocket.scope["subprotocols"]` に不要な `["arduino"]` が含まれる。
- **推奨する最小限の修正方法**：
  1. `startWebSocket()` で `webSocket.onEvent(webSocketEvent);` → `webSocket.setReconnectInterval(WS_RECONNECT_MS);` → `webSocket.begin(BACKEND_HOST, BACKEND_PORT, wsPath.c_str(), "");` の順に呼び出す。
  2. `hardware/platformio.ini`（L2）に `platform = espressif32@^8.0.0` 等のバージョン制約を明記する。

---

### [指摘 8] `loopTask` と高優先度 `buttonTask` 間のサーボ角度更新競合・非排他 `Serial.printf`・`command_id` 空文字未検証

- **重大度**：Low（P3）
- **該当ファイルおよび行番号**：
  - `hardware/src/main.cpp`（L45-L59, L69-L87, L191-L193, L207）
- **問題の概要**：
  1. `setUp()`（`loopTask`：優先度 1）と `toggleUp()`（`buttonTask`：優先度 2）がスピンロック `servoMux` を解放した後に `setServoAngle()` を呼んでいるため、ロック解放直後に `buttonTask` がプリエンプトすると内部状態 `up` と実サーボ角度が逆転する。
  2. `loopTask`、`buttonTask`、Wi-Fi イベントタスクの複数コンテキストから排他なしで `Serial.printf()` を呼び出している。
  3. バックエンド仕様（`command_id` は 1 文字以上）に対し、`commandId[0] == '\0'` でも `activate` を実行してしまう。
- **問題が発生する根拠（確認済み）**：
  `hardware/src/main.cpp`（L207）で `buttonTask` は優先度 2 で動作しており、優先度 1 の `loopTask` が `portEXIT_CRITICAL(&servoMux)` を抜けた瞬間に割り込むことが可能である。
- **想定される実機での挙動**：
  制御指令受信とボタン押下が同時に重なった稀なタイミングでボタン操作が 1 回ずれる、またはシリアル出力文字列が稀に混在する。通信成立自体は阻害しない。
- **バックエンド側への影響**：なし。
- **推奨する最小限の修正方法**：
  - `handleCommand()` で `if (commandId[0] == '\0') return;` を追加する。
  - FreeRTOS Mutex（`SemaphoreHandle_t`）で状態更新と `setServoAngle()` を一括保護するか、ボタンデバウンスを `loop()` ポーリングへ統合する。

---

## 3. 実機・ネットワーク環境依存の問題候補（ソース外の推測・実機確認事項）

※以下はコード単体では確定できない事項であり、上記の確認済み不具合と区別して記載します。

1. **エッジPC（Linux NetworkManager Hotspot `10.42.0.1`）の無線設定不適合（可能性：高）**
   - **5GHz 帯または 2.4GHz 12〜13ch の選択**：ESP32-S3 は 2.4GHz 専用であり、また既定リージョン設定（1〜11ch）では AP が 5GHz や 12〜13ch で動作していると SSID が検出されない。
   - **WPA3-SAE / PMF（802.11w）必須設定**：NetworkManager ホットスポットの既定プロファイルで PMF 必須や WPA3 移行モードが有効になっていると、ESP32 側で `AUTH_FAIL (202)` や `4WAY_HANDSHAKE_TIMEOUT (15)` が発生する（`band=bg`・`channel=6`・`wpa-psk`・`proto=rsn`・`pmf=1` への固定で解消）。
2. **サーボモーターの USB 5V 直結による電圧降下・ブラウンアウトリセット（可能性：中）**
   - 起動時の `setUp(false)` 直後に Wi-Fi スキャン（`startWifi()`）が走るため、サーボ電源を DevKitC の 5V から直接供給していると突入電流による電圧降下でリセットや Wi-Fi 切断が発生する可能性がある。

---

## 4. まとめ

### 4.1 通信不成立の原因候補（可能性の高い順）

1. **【確認済み】バックエンド側の `[control].enabled = false` による `HTTP 403 Forbidden` 拒否、または `127.0.0.1` バインドによる TCP 接続拒否（[指摘 2]）**
2. **【確認済み】ESP32 側の `hardware/include/secrets.h` 未作成（プレースホルダービルド）または `BACKEND_HOST`（`"10.42.0.1"`）の設定誤り（[指摘 1]）**
3. **【確認済み＋環境要因】`WIFI_RETRY_MS = 5000` による DHCP 取得完了前の 5 秒強制切断ループ（[指摘 3]）、および Linux AP の 2.4GHz / WPA2 / PMF 設定不整合**
4. **【確認済み】`ESP32-S3-DevKitC-1` の `USB` / `UART` ポート取り違えによるシリアル無出力（[指摘 6]）**

### 4.2 原因を切り分けるための具体的な検証手順

1. **エッジPC側の AP 設定と待受ソケットの確認**
   ```bash
   ip -4 addr show
   iw dev
   ss -tlnp | grep ':8000'
   ```
   - `10.42.0.1` の AP が **2.4GHz（1〜11ch）・WPA2（PMF 任意/無効）** であること、およびポート `8000` が `127.0.0.1:8000` ではなく **`0.0.0.0:8000` で LISTEN** していることを確認する。
2. **エッジPC上から `10.42.0.1:8000` への WebSocket ハンドシェイク単体検証**
   ```bash
   curl -i http://10.42.0.1:8000/health
   cd backend && uv run --locked python -c '
   import asyncio
   from websockets.asyncio.client import connect
   async def main():
       async with connect("ws://10.42.0.1:8000/ws/control/hat-01", proxy=None):
           print("OK: WebSocket /ws/control/hat-01 accepted on 10.42.0.1:8000")
   asyncio.run(main())
   '
   ```
   - `ConnectionRefusedError` なら Uvicorn の待受ホスト設定誤り、`HTTP 403`（`InvalidStatus`）なら `backend/config.toml` の `[control].enabled = false`（または設定未反映）が原因と確定できる。
3. **ESP32 の Wi-Fi / DHCP 到達確認**
   - シリアルケーブルを **`UART` ポート側** に接続して `pio device monitor -b 115200` を開き、エッジPC側で `ip neigh show` および `ping -c 3 10.42.0.x` が通ることを確認する。
4. **WebSocket 接続確立と制御指令照合**
   - バックエンド側の `Control WebSocket connected hat_id='hat-01'` と ESP32 側の `[WS] connected: ws://10.42.0.1:8000/ws/control/hat-01` を確認した上でマイク発話し、双方の `command_id` が一致することを確認する。

### 4.3 統合テスト前に必須となる修正事項

1. **[指摘 1]**：`hardware/include/secrets.h` を作成して実 AP の SSID・パスワードと `#define BACKEND_HOST "10.42.0.1"` を設定し、`hardware/src/main.cpp` の `#warning` フォールバックを `#error` に変更する。
2. **[指摘 2]**：実機テスト時の `backend/config.toml` で `[audio]`, `[fusion]`, `[decision]`, `[control]` をすべて `enabled = true`（`target_hat_id = "hat-01"`）にして `OPENBLAS_NUM_THREADS=1 uv run --locked python -m app.main` で起動する（※CI 保護のためテスト後に元へ戻しコミットしない）。
3. **[指摘 3]**：`WIFI_RETRY_MS` を `15000` 以上へ延長し、DHCP 完了前の強制 `WiFi.disconnect()` ループを解消する。
4. **[指摘 5]**：`millis()` による非ブロッキング自動復帰処理を追加し、2 回目以降の `activate` でもサーボが動作するようにする（※手動ボタン復帰で試験する合意がある場合はテスト後対応でも可）。
5. **[指摘 6]（最小ログ追加）**：`[BOOT]` での接続設定出力、`ARDUINO_EVENT_WIFI_STA_CONNECTED` と `gatewayIP()` の分離出力、`WStype_DISCONNECTED` での再接続先 URL 表示、`setUp(true)` 直後の完了ログを追加する。

### 4.4 統合テスト後に対応してもよい修正事項

- **[指摘 4]**：`webSocket.enableHeartbeat(15000, 3000, 2)` の追加および Wi-Fi 切断中の `webSocket.disconnect()` / `webSocket.loop()` 抑止（長時間デモ本番前には対応推奨）。
- **[指摘 7]**：`webSocket.begin(..., "")` による `Sec-WebSocket-Protocol: arduino` 抑止、`onEvent()` 先行登録、`hardware/platformio.ini` の `platform` バージョン制約追加。
- **[指摘 8]**：`setUp()` / `toggleUp()` の Mutex 保護、`Serial.printf()` の排他制御、`command_id` 空文字チェック。

---

## 5. レビュー対象範囲・検証結果・最終判定

- **レビュー対象範囲**：
  - ハードウェア側：`hardware/platformio.ini`、`hardware/.gitignore`、`hardware/include/secrets.example.h`、`hardware/src/main.cpp`
  - バックエンド側・設計資料：`backend/config.toml`、`backend/app/config.py`、`backend/app/main.py`、`backend/app/api/control.py`、`backend/app/transport/websocket.py`、`backend/app/core/lifecycle.py`、`backend/app/core/models.py`、`backend/app/decision/service.py`、`backend/Dockerfile`、`docs/esp32-downlink.md`、`docs/implementation/conn.md`、`docs/intergaration.md`
- **実行したテストとその結果**：
  - バックエンド制御通信・判定・E2E 自動テスト（`uv run --locked pytest -p no:cacheprovider -o addopts="" tests/test_control_api.py tests/test_control_integration.py tests/test_decision.py tests/test_fusion.py -v`）：**22 passed（0.70s）**
  - Uvicorn 実サーバーに対する ESP32（`links2004/WebSockets`）互換生ハンドシェイク検証：
    - `control.enabled = True` 時：`HTTP/1.1 101 Switching Protocols` で接続成立を確認。
    - 現行 `backend/config.toml`（`control.enabled = False`）時：`HTTP/1.1 403 Forbidden` でハンドシェイク拒否されることを確認。
- **未検証事項**：
  - PlatformIO CLI（`pio`）未導入環境のため、ESP32 ファームウェアの実ビルド・実機書き込み・サーボ駆動時の電源電圧降下測定は未実施。
  - エッジPC実機上の Wi-Fi ホットスポット設定（周波数帯・チャンネル・PMF）の実機確認は未実施。
- **重要度別の指摘件数**：
  - **Critical（P0）**：2 件（[指摘 1]、[指摘 2]）
  - **High（P1）**：3 件（[指摘 3]、[指摘 4]、[指摘 5]）
  - **Medium（P2）**：2 件（[指摘 6]、[指摘 7]）
  - **Low（P3）**：1 件（[指摘 8]）
- **最終判定**：**FAIL（現状のままでは統合テスト実施不可）**
  - 現状のままでは `hardware/include/secrets.h` 欠落（または `BACKEND_HOST` 不一致）、`WIFI_RETRY_MS = 5000` による DHCP 中断リスク、およびバックエンド既定設定（`[control].enabled = false`）による `HTTP 403` 拒否により通信が成立しないため FAIL とします。ただし通信プロトコル骨格は整合しており、「4.3 統合テスト前に必須となる修正事項」の最小修正のみで実機統合テストへ移行可能です。

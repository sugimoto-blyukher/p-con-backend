# マルチセンサ処理基盤およびAPI実装指示書

## 1. 実装目的

P2HACKS2026 `pre-05` のバックエンドにおいて、音声認識・画像認識・IMUなどの複数のセンサ処理を並行稼働させるための共通基盤を実装する。

以下の問題を事前に防止すること。

- CPUおよびスレッドリソースの競合
- イベントキューの消費競合
- センサ処理による他のセンサ処理の阻害
- FastAPIのイベントループのブロッキング
- 共有状態への競合アクセス
- センサ間のタイムスタンプの不整合
- 処理速度の差によるイベントの滞留
- 起動・終了時のリソースリーク

## 2. 実装前の確認事項

対象リポジトリは `p2hacks2026/pre-05` とする。

既存の `dev/audio-poc` ブランチの実装を基準とする。

実装開始前に以下を確認すること。

- `AGENTS.md`
- `backend/AGENTS.md`
- `backend/app/main.py`
- `backend/app/config.py`
- `backend/app/core/models.py`
- `backend/app/core/state.py`
- `backend/app/api/`
- `backend/audio/service.py`
- `backend/audio/models.py`
- `backend/audio/config.py`
- `backend/config.toml`
- `backend/pyproject.toml`
- `backend/tests/`
- `docs/audio-poc.md`

既存の実装・設定・テストを尊重し、必要性のない変更を行ってはならない。

## 3. 技術スタック

既存の技術スタックを維持する。

| 項目 | 使用技術 |
|---|---|
| 言語 | Python 3.13 |
| API | FastAPI |
| パッケージ管理 | uv |
| 非同期処理 | asyncio |
| スレッド処理 | threading |
| プロセス処理 | multiprocessing |
| 設定管理 | TOML / Pydantic |
| Linter・Formatter | Ruff |
| テスト | pytest |

原則として、新規外部ライブラリを追加してはならない。

## 4. アーキテクチャ

以下のデータフローを実現する。

```mermaid
flowchart TD
    A[AudioService] --> AQ[Audio Queue]
    V[VisionService] --> VQ[Vision Queue]
    I[IMU Receiver] --> IQ[IMU Queue]

    AQ --> D[Event Dispatcher]
    VQ --> D
    IQ --> D

    D --> S[Sensor State Store]
    D --> FQ[Fusion Queue]
    D --> WQ[WebSocket Subscriber Queue]

    S --> REST[REST API]
    WQ --> WS[WebSocket API]
    FQ --> F[Sensor Fusion]
    F --> H[Hat Controller]
```

画像認識、IMU受信、センサーフュージョン、帽子制御は将来的な接続先であり、本指示書ではそれらの具体的処理を実装しない。

### 4.1 設計原則

- 各センサ処理は独立した実行単位を持つ。
- センサ間で入力キューを共有しない。
- イベントの消費元を一元化する。
- 複数の購読者が同一イベントを受信できるようにする。
- センサ処理とAPI層を分離する。
- モジュール間通信にHTTPを使用しない。
- 低速な購読者が他の購読者やセンサ処理を阻害しないようにする。
- 既存の音声処理パイプラインを可能な限り維持する。

## 5. ディレクトリ構成

以下を目安とする。

```text
backend/
├── app/
│   ├── main.py
│   ├── config.py
│   ├── api/
│   │   ├── dependencies.py
│   │   ├── router.py
│   │   ├── health.py
│   │   └── audio.py
│   ├── core/
│   │   ├── models.py
│   │   ├── state.py
│   │   ├── events.py
│   │   ├── dispatcher.py
│   │   ├── sensor_state.py
│   │   └── lifecycle.py
│   └── transport/
├── audio/
│   └── 既存実装
├── tests/
│   ├── audio/
│   ├── test_dispatcher.py
│   ├── test_sensor_state.py
│   ├── test_lifecycle.py
│   ├── test_audio_api.py
│   └── test_sensor_integration.py
├── config.toml
└── pyproject.toml
```

既存の `HatStateStore` は維持し、センサ状態管理と混同してはならない。

実装上の必要性がない場合、ファイルを機械的に分割する必要はない。

## 6. 共通イベントモデル

`app/core/events.py` に共通イベントモデルを実装する。

各センサ固有のイベントを、共通メタデータで包む構造とする。

```python
@dataclass(frozen=True, slots=True)
class SensorEvent[T]:
    event_id: str
    source: SensorSource
    sensor_id: str
    occurred_at: float
    published_at: float
    payload: T
```

`SensorSource` は以下の種類を定義する。

```python
class SensorSource(StrEnum):
    AUDIO = "audio"
    VISION = "vision"
    IMU = "imu"
```

### 要求事項

- イベントは発行後に変更できない構造とする。
- payloadも不変性を維持する。
- センサ固有のデータモデルを共通イベントモデルへ無理に統合しない。
- 型安全性を維持する。
- 既存の `AudioEvent` を維持する。
- 共通イベントモデルから個別センサモジュールへの依存を生じさせない。

### タイムスタンプ

バックエンド内部の時刻比較には `time.perf_counter()` を使用する。

- `occurred_at`：センサイベントが発生した時刻
- `published_at`：Dispatcherに発行された時刻

音声イベントの発生時刻には既存の `speech_end_t` を使用する。

ESP32等の外部デバイスの時刻を、そのままバックエンド内部の単調増加時計と比較してはならない。

外部デバイスについては、バックエンドでの受信時刻を基準とし、デバイス側の計測時刻は必要に応じて別フィールドとして保持する。

## 7. Event Dispatcher

`app/core/dispatcher.py` にイベント配送機構を実装する。

### 7.1 必須機能

- イベント発行
- 購読登録
- 購読解除
- センサ種別によるフィルタリング
- 複数購読者へのイベント配送
- 購読者ごとの有界キュー
- キュー滞留時のイベント破棄
- 発行数・配送数・破棄数の計測

インターフェース例：

```python
class EventDispatcher:
    def publish(self, event: SensorEvent) -> None:
        ...

    def subscribe(
        self,
        sources: set[SensorSource] | None = None,
    ) -> Subscription:
        ...

    def unsubscribe(self, subscription_id: str) -> None:
        ...
```

上記は概念的なインターフェースであり、スレッド安全性および型検査上の必要性に応じて調整してよい。

### 7.2 配送方式

各購読者に独立したキューを割り当てる。

単一のキューを複数の購読者に直接消費させてはならない。

音声・画像・IMUのイベントに対して、購読者ごとのキューへの配送を実施する。

### 7.3 バックプレッシャー

すべてのイベント配送用キューを有界とする。

キューが満杯の場合は原則として最も古いイベントを破棄し、最新イベントを保持する。

ただし、本配送機構はリアルタイムセンサ観測用であり、確実な配送が必要な帽子制御コマンド等には流用しないこと。

禁止事項：

- 無制限キュー
- 購読者の処理完了を待つ同期配送
- 低速なWebSocketクライアントによる全体処理の停止
- ロック保持中の長時間処理
- 無制限のタスク生成

### 7.4 スレッド安全性

Dispatcher内部の状態は原則としてFastAPIのイベントループ上で管理する。

別スレッドから直接 `asyncio.Queue` を操作してはならない。

センサスレッドと非同期処理の境界には、安全なブリッジを設けること。

`asyncio.Queue` に格納される前のイベントも無制限に蓄積しない設計とする。

## 8. Sensor State Store

`app/core/sensor_state.py` にセンサ状態管理機構を実装する。

各センサの最新状態および最新イベントを保持する。

管理項目：

- センサ種別
- センサID
- 有効・無効
- 稼働状態
- 最新イベント
- 最終更新時刻
- イベント発行数
- イベント破棄数
- エラー状態

### 要求事項

- 最新状態の取得は非破壊的な操作とする。
- 状態はセンサ種別およびセンサIDで識別する。
- APIからイベントキューを直接消費してはならない。
- 古い発生時刻のイベントが遅れて到着した場合、最新状態を巻き戻さない。
- 古いイベントも必要に応じて購読者へ配送する。
- 未受信状態と停止状態を区別する。
- センサ状態の外部変更を防止する。

## 9. 既存AudioServiceとの統合

既存の `AudioService` を再実装してはならない。

以下の既存機能を維持する。

- マイク入力
- Silero VAD
- faster-whisper
- 話者識別
- ターンテイキング判定
- ASRワーカープロセス
- イベントキュー
- 既存設定
- 既存テスト

現在の `AudioService.poll_event()` はイベントを破壊的に取得する。

そのため、音声イベントを取得する専用のブリッジタスクを実装し、このタスクのみが `poll_event()` を呼び出す構成とする。

```mermaid
flowchart LR
    A[AudioService] --> Q[Audio Event Queue]
    Q --> B[Audio Event Bridge]
    B --> D[Dispatcher]
    D --> S[State Store]
    D --> W[WebSocket]
    D --> F[Fusion Subscriber]
```

### 要求事項

- ビジーループを発生させない。
- イベント取得のために毎回新規スレッドを生成しない。
- 1回の処理で無制限のイベントを消費しない。
- 音声処理の失敗や停止を検知可能にする。
- 音声処理が無効の場合、ブリッジを起動しない。
- イベント発生時刻と発行時刻を混同しない。
- ASR結果の到着順序と発話順序が異なる場合を考慮する。

## 10. ライフサイクル管理

FastAPIの既存のlifespanを拡張する。

### 起動順序

1. 設定の読み込み
2. State Storeの初期化
3. Dispatcherの初期化
4. 有効なセンササービスの起動
5. イベントブリッジの起動
6. APIによるリクエスト受付

### 終了順序

1. 新規イベント発行・購読の受付停止
2. センササービスへの停止要求
3. ブリッジおよび購読タスクの終了
4. 残存キューの破棄または期限内での処理
5. Dispatcherの終了
6. リソース解放

途中で起動に失敗した場合も、初期化済みのリソースを確実に解放する。

ブロッキングするセンササービスの起動・終了処理は、FastAPIのイベントループ上で直接実行しない。

Uvicornのワーカー数は1を維持する。

## 11. CPU・スレッドリソース管理

デモ用PCは8コア16論理スレッドを想定する。

暫定的な推論スレッド予算を以下とする。

| 処理 | スレッド予算 |
|---|---:|
| faster-whisper | 6 |
| 話者識別 | 2 |
| 画像認識 | 2 |
| 合計 | 10 |

残りの計算資源はVAD、FastAPI、通信処理、OSなどに使用する。

この数値は推論ライブラリに対する設定上の予算であり、プロセス全体の実スレッド数やCPU使用率の上限を保証するものではない。

### 要求事項

- 既存の音声処理のスレッド設定を維持する。
- 将来的に画像認識側のスレッド設定を独立して変更できるようにする。
- 推論ライブラリによる内部スレッド生成を考慮する。
- 既存設定と重複するスレッド設定を追加しない。
- CPUアフィニティやOS固有の強制制限は導入しない。
- 実際の負荷測定によって後から調整可能な構造とする。

## 12. 設定ファイル

`backend/config.toml` に必要最小限のDispatcher関連設定を追加する。

設定例：

```toml
[dispatcher]
subscriber_queue_size = 64
overflow_policy = "drop_oldest"

[dispatcher.audio_bridge]
poll_interval_ms = 10
max_batch_size = 32
```

設定値は既存のPydantic設定管理へ統合する。

- 設定値の範囲を検証する。
- 不正な値を暗黙的に補正しない。
- 既存設定ファイルとの後方互換性を維持する。
- `audio.enabled = false` の既存デフォルトを変更しない。
- 設定されていない機能を勝手に有効化しない。
- 未実装のセンサに関する大量の設定項目を追加しない。

## 13. REST API

`backend/app/api/audio.py` を追加する。

既存の `APIRouter` および依存性注入の構造を使用する。

### 13.1 GET /audio/status

音声処理の稼働状態を取得する。

レスポンス例：

```json
{
  "enabled": true,
  "running": true,
  "status": "running",
  "events_published": 128,
  "events_dropped": 0
}
```

実際に取得できる値を返し、未計測の値を0として偽装してはならない。

### 13.2 GET /audio/latest

最新の音声イベントを取得する。

既存の `AudioEvent` に含まれる以下の情報を取得可能にする。

- utterance_id
- speaker_id
- cluster_key
- text
- features
- turn_score
- is_turn_candidate
- is_valid
- is_backchannel
- is_filler
- end_reason
- endpoint_delay_ms
- asr_latency_ms
- queue_wait_ms
- latency_ms
- 各種タイムスタンプ

イベントがまだ存在しない場合はHTTP 204を返す。

音声処理が無効の場合はHTTP 503を返す。

同一エンドポイントを複数回呼び出しても、イベントが消費されないこと。

## 14. WebSocket API

### WS /ws/audio

音声イベントをリアルタイムに配信する。

### 要求事項

- 接続ごとに独立した購読キューを割り当てる。
- 音声イベントのみを配送する。
- 複数クライアントが同一イベントを取得可能とする。
- クライアントの切断時に購読を解除する。
- イベントが存在しない場合も切断を検知可能とする。
- 低速なクライアントに対するキュー上限を設ける。
- 送信エラー時にリソースを解放する。
- JSONシリアライズ処理をAPI層に限定する。
- 音声処理が無効の場合は接続を適切に拒否する。

自動的なサービス起動・停止は実装しない。

## 15. ロギングおよび観測可能性

以下を確認できるようにする。

- センササービスの起動・終了
- センササービスの異常停止
- イベント発行数
- 購読者数
- 購読者ごとのキュー滞留数
- イベント破棄数
- WebSocketの接続・切断
- イベント配送遅延

毎イベントのログ出力をデフォルトで有効化しない。

既存の文字起こしログ設定を尊重し、会話内容を無条件にログへ出力してはならない。

## 16. テスト要件

### 16.1 Dispatcher

- 単一イベントの正常配送
- 複数購読者への同一イベントの配送
- センサ種別によるフィルタリング
- 購読解除
- キュー満杯時の破棄
- 破棄数の正確な計測
- 低速な購読者による他の購読者への影響がないこと

### 16.2 Sensor State Store

- 最新イベントの保持
- 非破壊的な状態取得
- 複数センサの状態管理
- 複数センサIDの状態管理
- 古いイベントによる状態の巻き戻り防止

### 16.3 ライフサイクル

- 正常起動
- 正常終了
- 起動途中での例外
- 無効なセンサの初期化回避
- タスクおよびリソースの解放

### 16.4 API

- `/health` の既存動作
- `/audio/status` の正常動作
- `/audio/latest` の正常動作
- イベント未受信時の動作
- 音声処理無効時の動作
- 最新イベント取得の非破壊性
- WebSocketの複数接続
- WebSocket切断時の購読解除

### 16.5 マルチセンサ統合テスト

画像認識およびIMUのモックイベント生成器をテストコード内に作成する。

以下の条件で同時にイベントを生成する。

| センサ | 暫定的な模擬発行頻度 |
|---|---:|
| Audio | 2 Hz |
| Vision | 30 Hz |
| IMU | 100 Hz |

次の条件を検証する。

- すべてのセンサのイベントが独立して処理される。
- 高頻度なIMUイベントが音声イベントを継続的に阻害しない。
- 低速なWebSocket購読者が他の購読者を阻害しない。
- キュー上限を超過しない。
- FastAPIがリクエストに応答できる。
- 終了後にバックグラウンドタスクが残存しない。

モックを使用するため、CI上で物理センサ、マイク、カメラ、モデルのダウンロードを必要としないこと。

固定時間のsleepに過度に依存した不安定なテストは避ける。

## 17. 実装対象外

以下の実装を禁止する。

- センサーフュージョンの具体的な判定アルゴリズム
- 画像認識モデルの実装
- IMUの実機通信処理
- 帽子の起動判定ロジック
- フロントエンド
- Redis
- Kafka
- MQTTブローカー
- データベース
- 分散処理基盤
- 汎用プラグインシステム
- 既存AudioServiceの全面的な再設計
- 不要なCI/CDの変更

## 18. 実装順序

Phase 1：共通イベントモデル

Phase 2：Event Dispatcher

Phase 3：Sensor State Store

Phase 4：Audio Event Bridge

Phase 5：ライフサイクル統合

Phase 6：REST API・WebSocket API

Phase 7：マルチセンサ統合テスト

Phase 8：ドキュメント更新および最終検証

各Phaseの実装後に関連テストを実行する。

## 19. 完了条件

以下の条件をすべて満たした場合のみ、実装完了とする。

- 既存テストがすべて成功する。
- 新規テストがすべて成功する。
- Ruffによる検査が成功する。
- 音声処理の既存機能を損なっていない。
- イベントの消費競合が発生しない。
- 各購読者が独立してイベントを受信できる。
- FastAPIのイベントループをブロックしない。
- キューの無制限な肥大化が発生しない。
- APIから音声処理状態と最新イベントを取得できる。
- 将来的に画像認識およびIMUを接続可能である。
- 実装内容およびAPIの利用方法が文書化されている。

最低限、以下を実行すること。

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

既存のCI定義に追加の検査項目がある場合は、それらも実行する。

## 20. 実装完了報告

以下を報告すること。

1. 実装した機能
2. 追加・変更したファイル
3. 主要な設計判断とその理由
4. 既存AudioServiceへの変更内容
5. テスト結果
6. 既知の制約
7. 実機検証が必要な項目
8. 画像認識・IMUを接続する際の手順

実行していないテストを成功したと報告してはならない。

不明点を推測で埋めることなく、既存実装と矛盾する要求が存在する場合は、その内容と採用した解決策を明示すること。

ユーザーの明示的な許可なくコミット、push、マージを行ってはならない。
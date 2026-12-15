# audio-poc バックエンド統合実装指示書

## 1. 目的

既存の音声処理技術検証リポジトリ `audio-poc` から、本番動作に必要な処理のみを抽出し、P2HACKS2026チームhardiesの開発リポジトリ `pre-05` のバックエンドに統合する。

今回のタスクの目的は、音声処理アルゴリズムの改善ではなく、既存実装の再利用によるバックエンドへの組み込みである。

FastAPIの起動に伴って音声処理サービスが起動し、マイク入力から発話区間検出、話者識別、文字起こし、言語的特徴抽出、ターン終了候補判定までを連続的に実行し、他のバックエンドモジュールが利用可能な形式で結果を出力することを目標とする。

## 2. 対象リポジトリ

### 移植元

- Repository: https://github.com/sugimoto-blyukher/audio-poc
- Branch: `master`

### 移植先

- Repository: https://github.com/p2hacks2026/pre-05
- Target directory: `backend/audio/`

作業開始前に両リポジトリの実装を確認すること。

移植元のコミットハッシュを記録し、移植対象のコードを特定できるようにすること。

移植元のリポジトリには変更を加えないこと。

既に移植先の作業ツリーに未コミットの変更が存在する場合、それを破壊、上書き、削除してはならない。

## 3. 最重要実装原則

以下を厳守すること。

1. 既存のaudio-pocの処理ロジックを最大限再利用する。
2. 検証済みアルゴリズムを独自判断で変更しない。
3. 不要なベンチマーク処理を移植しない。
4. 過剰な抽象化、汎用化、設計パターンの導入を行わない。
5. 音声処理をFastAPIのイベントループ上で直接実行しない。
6. 音声処理と他のバックエンド処理を疎結合にする。
7. 既存のバックエンド基盤およびCI/CDを破壊しない。
8. Python 3.13、uv、Ruff、pytestを維持する。
9. 既存の `AGENTS.md` および `backend/AGENTS.md` に従う。
10. 明示的な指示なしにコミット、push、PR作成、マージ、ブランチ操作を行わない。

本指示書に記載されていない機能は実装しないこと。

## 4. 実装スコープ

### 4.1 実装対象

- マイクからのリアルタイム音声入力
- Silero VADによる発話検出
- 発話区間の切り出し
- Faster Whisperによる日本語文字起こし
- WeSpeakerによるオンライン話者識別
- SudachiPyによる形態素解析
- 発話末尾の言語的特徴分類
- ターン終了候補スコアの算出
- 音声処理結果のイベント化
- キューによるイベント受け渡し
- FastAPIとのライフサイクル統合
- TOMLによるパラメータ設定
- 最低限の実行状態・処理遅延の計測
- 単体テストおよび統合テスト

### 4.2 実装対象外

- 発話終了前の予測
- ストリーミング部分文字起こしの新規実装
- 音声認識モデルの追加
- 新しいVADアルゴリズム
- 音声認識精度の改善
- 話者識別アルゴリズムの改善
- センサーフュージョン
- 表情認識処理
- IMU処理
- 帽子の起動判定および制御
- 話者IDと帽子IDの対応付け
- フロントエンド
- データベース
- 新規HTTP・WebSocket API
- ベンチマークダッシュボード
- 設定ファイルのホットリロード

今回のターン終了候補判定は、VADによる発話区間確定後に実行する既存方式を維持すること。

## 5. ディレクトリ構成

以下の構成を基本とする。

```text
pre-05/
└── backend/
    ├── app/
    │   ├── api/
    │   ├── core/
    │   ├── transport/
    │   ├── config.py
    │   └── main.py
    │
    ├── audio/
    │   ├── __init__.py
    │   ├── README.md
    │   ├── service.py
    │   ├── config.py
    │   ├── models.py
    │   ├── microphone.py
    │   ├── vad.py
    │   ├── asr.py
    │   ├── diarizer.py
    │   └── turn_taking/
    │       ├── __init__.py
    │       ├── analyzer.py
    │       ├── classifier.py
    │       ├── detector.py
    │       ├── config.py
    │       └── models.py
    │
    ├── tests/
    │   └── audio/
    │       ├── test_config.py
    │       ├── test_vad.py
    │       ├── test_analyzer.py
    │       ├── test_classifier.py
    │       ├── test_detector.py
    │       ├── test_service.py
    │       └── test_integration.py
    │
    ├── config.toml
    ├── pyproject.toml
    ├── uv.lock
    └── Dockerfile
```

`backend/app/audio/` には配置しない。

既存の `backend/app/` はアプリケーション基盤として維持し、`backend/audio/` は独立した音声処理パッケージとして実装する。

`sys.path` の書き換えによるモジュール探索は行わないこと。

## 6. 移植対象の定義

| 移植元 | 移植先 | 方針 |
|---|---|---|
| `realtime_benchmark.py` のマイク入力処理 | `microphone.py` | 必要部分のみ抽出 |
| `SileroVadBackend` | `vad.py` | ロジック維持 |
| `VadConfig` | `vad.py` | 必要な設定を維持 |
| `VadFrameStatus` | `vad.py` | 維持 |
| `SpeechSegment` | `vad.py` | 維持 |
| `VadSegmenter` | `vad.py` | ステートマシン維持 |
| `asr_core.py` の `FasterWhisperRunner` | `asr.py` | ロジック維持 |
| `_asr_worker_main` | `asr.py` | ベンチマーク処理を除去 |
| `AsrWorkerClient` | `asr.py` | 常駐処理向けに適応 |
| `diarizer.py` | `diarizer.py` | オンライン識別部分を移植 |
| `turn_taking/analyzer.py` | 同名ファイル | 維持 |
| `turn_taking/classifier.py` | 同名ファイル | 維持 |
| `turn_taking/detector.py` | 同名ファイル | 判定ロジック維持 |
| `turn_taking/config.py` | 同名ファイル | 必要部分のみ維持 |
| `turn_taking/models.py` | 同名ファイル | 必要な型を維持 |
| `run_live_mode()` | `service.py` | 実行制御部分のみ抽出 |

元のコードの関数名、クラス名、処理順序は合理的な理由がない限り維持すること。

インポートパス、依存関係、ライフサイクル、エラー処理に関する修正は許可する。

移植に際して削除・変更した機能については、その理由を完了報告に記載すること。

### 6.1 移植しないファイル・機能

- `benchmark.py`
- `benchmark_lab/`
- `dashboard/`
- `results/`
- `datasets/`
- `audio-poc` のサンプル音声
- `main.py` のVAD比較機能
- `turn_taking/reporter.py`
- `turn_taking/metrics.py` の実験・評価処理
- CER計測
- ピークメモリ計測用の監視処理
- 複数ASRモデル比較
- 発話単位のWAVファイル保存
- CSV・JSONL・Markdownレポート生成
- 台本読み上げモード
- ファイル再生モード
- セッション再現実験

`turn_taking/__init__.py` は削除対象モジュールへの参照が残らないよう修正すること。

元のモデルファイル、音声データ、実験結果、仮想環境、Git管理情報を移植先にコピーしてはならない。

## 7. システムアーキテクチャ

```mermaid
flowchart TD
    MIC[Microphone]
    FRAME[Bounded Frame Queue]
    VAD[Silero VAD]
    SEG[Speech Segmenter]
    DIA[Online Speaker Tracker]
    ASR[Faster Whisper Worker]
    MORPH[SudachiPy]
    CLASS[Utterance Classifier]
    TURN[Turn Taking Detector]
    EVENT[AudioEvent]
    QUEUE[Bounded Event Queue]
    CONSUMER[Future Sensor Fusion]

    MIC --> FRAME
    FRAME --> VAD
    VAD --> SEG
    SEG --> DIA
    DIA --> ASR
    ASR --> MORPH
    MORPH --> CLASS
    CLASS --> TURN
    TURN --> EVENT
    EVENT --> QUEUE
    QUEUE -.-> CONSUMER
```

上記の処理順序を初期実装として採用する。

センサーフュージョンは将来的な接続先であり、今回実装してはならない。

各音声処理結果について、同一発話区間に対応する話者識別結果と文字起こし結果が正しく関連付けられること。

## 8. モジュール仕様

### 8.1 microphone.py

責務：

- マイクデバイスの初期化
- 音声フレームの取得
- フレームキューへの投入
- マイクデバイスの解放

入力仕様：

| 項目 | 値 |
|---|---|
| サンプリング周波数 | 16000 Hz |
| チャンネル数 | 1 |
| 入力データ型 | int16 PCM |
| Silero VADフレーム長 | 512 samples |
| 1フレームの時間 | 32ms |

`audio-poc` の `sounddevice.RawInputStream` を利用した既存方式を再利用すること。

マイクコールバック内では以下の処理を禁止する。

- ASR推論
- VAD推論
- 話者識別
- 形態素解析
- ファイル書き込み
- ブロッキングするキュー操作

コールバック内では音声データ、取得時刻、オーバーフロー情報をキューへ投入するだけとする。

### 8.2 vad.py

以下の既存実装を移植する。

- `SileroVadBackend`
- `VadSegmenter`
- `VadConfig`
- `VadFrameStatus`
- `SpeechSegment`

Silero VADは既存のONNX実行方式を維持する。

発話区間切り出しに関する以下の処理を維持すること。

- Pre-roll
- 最小発話時間
- Hangover
- 最小発話区間長
- 最大発話時間
- 無音判定
- 発話開始・終了時刻の取得
- オーバーフローの検出
- 発話区間確定理由

ASRへ渡す音声データは、既存実装と同様に16kHz、mono、float32のNumPy配列とする。

フレーム欠落が発生した場合は、その区間を正常な発話として扱わないこと。既存のオーバーフロー処理を活用し、必要に応じてVADの状態をリセットする。

### 8.3 asr.py

`FasterWhisperRunner` および既存の独立プロセス型ASRワーカーを移植する。

使用モデルは以下に限定する。

| 項目 | 値 |
|---|---|
| ASRエンジン | faster-whisper |
| モデル | small |
| Device | CPU |
| Compute type | INT8 |
| CPU threads | 6 |
| Language | ja |
| Beam size | 5 |
| 内部VAD | 無効 |
| Temperature | 0.0 |
| Condition on previous text | false |

ASRモデルはサービス起動時に一度だけロードし、既存のウォームアップ処理を再利用すること。

発話ごとにモデルをロードしてはならない。

音声データは `transcribe_array()` を用いてメモリ上で処理し、一時WAVファイルの生成を要求してはならない。

以下の処理を削除する。

- CER評価
- 参照文章との比較
- 他モデルへの切り替え
- CUDA向けベンチマーク同期処理
- ベンチマーク用メモリ監視
- 実験結果ファイル出力

ワーカーの初期化成功・失敗を親プロセスに通知すること。

推論中の例外およびワーカーの異常終了を検出可能にすること。キュー待機やワーカー終了処理が無期限にブロックしてはならない。

### 8.4 diarizer.py

以下の既存実装を再利用する。

- `SpeakerEmbedder`
- `OnlineSpeakerTracker`
- `SpeakerAssignment`
- `SpeakerProfile`
- `AcousticSignature`
- 話者埋め込み生成処理
- F0抽出処理
- スペクトル重心抽出処理
- 話者類似度計算処理

WeSpeaker ONNXモデルを使用する。

初期設定では2人会話を想定する。

話者識別は既存のオンライン処理方式を使用し、オフラインクラスタリングは今回の実行経路に含めない。

`person1`、`person2` 等の表示用ラベルとは別に、内部識別子である `cluster_key` を維持する。

F0によるラベルの並べ替えが発生する可能性があるため、表示用ラベルのみを恒久的な識別子として使用してはならない。

ただし、`cluster_key` についてもセッションをまたいだ個人識別や、識別精度そのものを保証するものではない。

### 8.5 turn_taking/

既存の形態素解析、言語的特徴分類、スコアリング処理を移植する。

以下の特徴分類を維持する。

- 体言止め
- 動詞終止形
- 形容詞終止形
- 助動詞終止形
- 丁寧表現
- 終助詞
- 疑問表現
- 継続表現
- 相づち
- フィラー

`compute_turn_score()` および `decide_turn_candidate()` の判定規則を変更してはならない。

`TurnTakingDetector.detect()` を利用して判定すること。

形態素解析器および判定器は初期化後に再利用する。

最大発話時間による強制分割は自然な発話終了とみなさない。audio-pocの統合ベンチマークに存在する同等の除外規則を適用すること。

### 8.6 models.py

外部モジュールへの出力形式として `AudioEvent` を定義する。

最低限、以下の情報を保持すること。

```python
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AudioEvent:
    utterance_id: str

    timestamp: float
    speech_start_t: float
    speech_end_t: float
    detected_at: float

    speaker_id: str | None
    cluster_key: str | None

    text: str
    features: tuple[str, ...]

    turn_score: float
    is_turn_candidate: bool
    is_valid: bool

    is_backchannel: bool
    is_filler: bool

    end_reason: str

    endpoint_delay_ms: float
    asr_latency_ms: float
    queue_wait_ms: float
    latency_ms: float
```

各時刻は、同一ホスト上の単調増加時計を基準とした秒単位の値とする。

`timestamp` は発話終了時刻とする。

`detected_at` は判定結果確定時刻とする。

`latency_ms` は発話終了からターン終了候補判定の完了までの時間とする。

`turn_score` は0.0〜1.0のヒューリスティックスコアであり、統計的に校正された確率ではない。

無効な発話や文字起こしに失敗した発話を、有効なターン終了候補として通知してはならない。

### 8.7 service.py

音声処理全体の実行制御を担当する `AudioService` を実装する。

最低限、以下の公開インターフェースを提供する。

```python
class AudioService:
    def start(self) -> None:
        ...

    def stop(self) -> None:
        ...

    def poll_event(self) -> AudioEvent | None:
        ...

    @property
    def is_running(self) -> bool:
        ...
```

具体的なコンストラクタの引数は既存の設定構造に合わせること。

責務：

- マイクの初期化
- VADモデルの初期化
- ASRワーカーの起動
- 話者識別モデルの初期化
- ターン終了候補判定器の初期化
- 音声処理パイプラインの実行
- 音声イベントの生成
- イベントキューの管理
- エラー処理
- 処理の停止
- リソースの解放

推論処理は専用の処理スレッドおよび既存のASRワーカープロセスを使用する。

FastAPIのイベントループ上でCPU負荷の高い同期処理を実行してはならない。

多重起動を禁止すること。

停止処理は複数回呼び出されても安全であること。

初期化途中に失敗した場合にも、既に確保したリソースを解放すること。

## 9. キュー管理

以下のキューを用いる。

| キュー | 用途 | 初期上限 |
|---|---|---:|
| Frame Queue | マイク入力フレーム | 128 |
| ASR Request Queue | 推論待ち発話 | 8 |
| Audio Event Queue | 判定済みイベント | 64 |

無制限キューは禁止する。

マイク入力コールバックをキュー操作によってブロックしてはならない。

Frame Queueの上限到達時にはフレーム欠落を記録し、影響を受けた発話を無効として扱うこと。

ASR Request Queueが満杯の場合は、新規リクエストの投入を拒否し、破棄数を記録すること。処理済みとして扱ってはならない。

Audio Event Queueが満杯の場合は、最も古いイベントを破棄して最新のイベントを保持すること。

キュー容量、投入数、破棄数、滞留時間をデバッグ可能な状態にする。

通常運転中にキューが無制限に増加する設計は禁止する。

## 10. 設定ファイル

既存の `backend/config.toml` に音声処理設定を追加する。

既存の `[server]`、`[logging]`、`[coordination]` は変更しない。

```toml
[audio]
enabled = false
sample_rate = 16000
channels = 1

[audio.microphone]
frame_queue_size = 128

[audio.asr]
model = "small"
device = "cpu"
compute_type = "int8"
cpu_threads = 6
language = "ja"
beam_size = 5
temperature = 0.0
condition_on_previous_text = false
vad_filter = false
queue_size = 8

[audio.vad]
backend = "silero"
threshold = 0.50
pre_roll_ms = 300
min_speech_ms = 150
hangover_ms = 150
min_utterance_ms = 400
max_utterance_s = 30.0
tail_keep_ms = 150

[audio.diarization]
enabled = true
num_speakers = 2
similarity_threshold = 0.45
label_order = "f0-asc"
cpu_threads = 2

[audio.turn_taking]
enabled = true
threshold = 0.60
exclude_fillers = true
exclude_backchannels = true
split_mode = "C"

[audio.turn_taking.weights]
noun_end = 0.60
verb_end = 0.70
adjective_end = 0.70
auxiliary_end = 0.70
polite_end = 0.80
final_particle = 0.20
question = 0.30
continuation = -0.40
backchannel = -0.50
filler = -0.60

[audio.events]
queue_size = 64

[audio.debug]
log_events = true
log_transcription = false
```

### 10.1 設定に関する規則

- 設定値を処理コード内に分散させない。
- 音声処理設定は `backend/config.toml` に集約する。
- audio-pocの設定値との対応関係を明記する。
- `app/config.py` の既存の厳格なPydantic設定検証方式を維持する。
- 音声処理の設定クラスは `audio/config.py` に配置する。
- 不正な型、不正な数値、未知の設定項目を検出する。
- 設定ファイルが存在しない場合の既存フォールバック動作を維持する。
- 設定変更は再起動時に反映する。

`audio.enabled` のデフォルト値は必ず `false` とする。

これはCI/CD、Dockerスモークテスト、マイク非搭載環境において、音声処理が既存バックエンドの起動を妨げないようにするためである。

マイクのデバイス番号を指定する機能を既存実装から移植する場合、未指定時はOSのデフォルト入力デバイスを使用する。

## 11. CPUリソース管理

想定実行環境は8コア16スレッドのCPU搭載PCとする。

音声・画像処理を含むバックエンド全体について、計算負荷の高い処理の並列度を概ね10スレッド以内に抑えることを設計目標とする。

初期配分：

| 処理 | 設定上の並列度 |
|---|---:|
| Faster Whisper | 6 |
| Silero VAD | 1 |
| WeSpeaker ONNX | 2 |

上記はライブラリの推論並列度の設定であり、OSから観測される実スレッド総数を保証するものではない。

既存実装に存在するPyTorch、ONNX Runtime等のスレッド数設定を維持・確認すること。

OpenMP、BLAS等の暗黙的な並列化による過剰なCPU消費にも注意すること。

画像認識処理側の設定を独自判断で変更してはならない。

実際のCPU負荷およびスレッド数は、音声処理単体と他モジュールとの同時動作時に別途確認する。

## 12. FastAPIとの統合

`backend/app/main.py` の既存の `lifespan` を利用する。

概念的には以下の処理を行う。

```mermaid
sequenceDiagram
    participant F as FastAPI
    participant A as AudioService
    participant W as ASR Worker

    F->>F: Load configuration

    alt audio.enabled == true
        F->>A: Start service outside event loop
        A->>W: Initialize and warmup
        W-->>A: Ready
        A->>A: Start microphone capture
        A-->>F: Ready
    else audio.enabled == false
        F->>F: Skip audio initialization
    end

    F->>F: Serve requests

    opt Audio enabled
        A->>A: Process audio
        A->>A: Publish AudioEvent
    end

    F->>A: Stop service if initialized
    A->>W: Shutdown
    A->>A: Release resources
```

`AudioService` のインスタンスは `application.state.audio_service` から参照できるようにする。

音声処理が無効の場合は `None` とする。

起動・停止時の同期処理は `asyncio.to_thread()` 等を用いてイベントループ外で実行する。

音声処理無効時には以下を実行してはならない。

- マイクへのアクセス
- 推論モデルのロード
- モデルファイルのダウンロード
- 音声処理ワーカーの起動

音声処理有効時に初期化に失敗した場合は、理由を明示して起動に失敗させること。黙って正常動作を装ってはならない。

稼働中に音声処理が異常終了した場合は、`is_running` の状態およびエラーログに反映すること。

既存の `/health` のレスポンス仕様は変更しない。

音声処理モジュールは `HatStateStore` を直接操作してはならない。

## 13. 依存関係

`backend/pyproject.toml` に必要な依存関係のみを追加する。

想定する追加ライブラリ：

- `faster-whisper`
- `silero-vad[onnx-cpu]`
- `sounddevice`
- `scipy`
- `onnxruntime`
- `huggingface-hub`
- `sudachipy`
- `sudachidict-core`
- `torch`：既存Silero実装が直接必要とするため

NumPyは既存依存関係を利用する。

実際の追加対象は移植コードのインポート関係を確認して決定すること。

音声ファイル保存を廃止するため、`soundfile` は移植後に必要性が残らない限り追加しないこと。

以下の比較・評価用ライブラリは追加しない。

- `openai-whisper`
- `transformers`
- `accelerate`
- `jiwer`
- `psutil`
- `pandas`
- `streamlit`
- `plotly`
- `webrtcvad-wheels`

依存関係の追加には `uv add` を使用し、`uv.lock` を手動編集しないこと。

audio-pocの依存関係のバージョンをそのまま一括コピーしてはならない。

MediaPipe、OpenCV、NumPyおよびPython 3.13との互換性を確認すること。

依存関係の解決に失敗した場合、既存の画像認識系ライブラリを独自判断で削除・ダウングレードしてはならない。

## 14. Docker・CI/CDとの整合性

現行の `backend/Dockerfile` は `app/` のみをコンテナにコピーする構成となっている。

今回の `backend/audio/` の追加に伴い、以下の最小変更のみを許可する。

```dockerfile
COPY app/ app/
COPY audio/ audio/
```

この変更は `backend/AGENTS.md` におけるDockerfile保護規則に対する、本タスク限定の明示的な例外とする。

それ以外のDockerfile変更は、必要性が判明した場合に報告すること。

特に以下は変更しない。

- `.devcontainer/`
- `.github/workflows/`
- `.github/smoke-container.sh`
- Pythonのバージョン
- Dockerのベースイメージ
- Uvicornのワーカー数
- 既存の品質管理設定

今回はホストOS上での実マイク入力による動作検証を優先する。

Docker環境におけるマイクデバイスのパススルーやPortAudioの実行環境整備は対象外とする。

マイク関連のネイティブ依存関係は、音声処理が無効な環境で不要なインポートエラーを発生させないよう管理する。

既存のDockerビルドとスモークテストが引き続き成功すること。

## 15. ログ仕様

Python標準の `logging` を使用する。

以下の項目を記録可能にする。

- サービス起動・停止
- モデルロード成功・失敗
- マイク接続成功・失敗
- 発話区間ID
- 話者ラベル
- 言語的特徴
- ターン終了候補スコア
- ターン終了候補判定
- 発話終了から判定までの遅延
- ASR推論時間
- キュー待機時間
- キュー破棄数
- 処理エラー

音声データそのものをログに出力してはならない。

文字起こし結果はデフォルトではログ出力しない。

`audio.debug.log_transcription = true` の場合のみ、動作検証用として文字起こし結果のログ出力を許可する。

音声データ、話者埋め込み、文字起こし結果の永続化は行わない。

## 16. テスト仕様

### 16.1 単体テスト

以下を検証する。

- 音声処理設定の読み込み
- 不正な設定値の拒否
- 既存設定ファイルとの後方互換性
- VADによる発話区間生成
- 無音入力
- 最短発話時間の処理
- 最大発話時間の処理
- フレーム欠落時の無効化
- 形態素解析
- 言語的特徴分類
- ターン終了候補スコア算出
- 相づち・フィラーの除外
- 最大発話時間による強制分割の除外
- AudioEvent生成
- キュー上限の動作
- AudioServiceの起動・停止
- 二重起動の防止
- 初期化失敗時のリソース解放

audio-pocの既存テストを可能な限り再利用する。

### 16.2 自動統合テスト

マイク、外部モデル、ネットワークアクセスを必要としないテストを実装する。

ASR、VAD、話者識別等はテストダブルに置換し、音声処理パイプラインの接続およびイベント生成を検証する。

以下を確認する。

- FastAPIの起動
- 音声処理無効時にモデルがロードされないこと
- 音声処理有効時のサービス起動
- 疑似音声入力からのAudioEvent生成
- 発話区間IDと話者識別結果の対応
- 音声処理中の `/health` への応答
- FastAPI終了時のサービス停止
- ASRワーカーの異常終了検知
- リソースの解放

通常のCIで推論モデルのダウンロードを発生させてはならない。

### 16.3 実機動作検証

ホストOS上で以下を実施する。

1. 音声処理を有効化する。
2. FastAPIを起動する。
3. マイクから日本語の発話を入力する。
4. 発話区間が正しく確定されることを確認する。
5. Faster Whisperによる文字起こしを確認する。
6. 話者識別結果を確認する。
7. 言語的特徴とターン終了候補判定を確認する。
8. AudioEventが生成されることを確認する。
9. 処理遅延とキュー滞留を確認する。
10. FastAPIを終了し、マイクとワーカーが解放されることを確認する。

実機テストを実行できない環境では、未実施として報告すること。

テストダブルを用いた検証を実マイクによる動作確認と混同してはならない。

## 17. 実行方法

バックエンドの依存関係を同期する。

```bash
cd backend
uv sync --locked
```

音声処理を有効化する。

```toml
[audio]
enabled = true
```

FastAPIを起動する。

```bash
uv run --locked uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --workers 1
```

実機検証時には `--reload` を使用しないこと。

動作確認時のみ必要に応じて文字起こしログを有効にする。

```toml
[audio.debug]
log_events = true
log_transcription = true
```

ヘルスチェック：

```bash
curl http://localhost:8000/health
```

期待するレスポンス：

```json
{"status":"ok"}
```

モデルファイルの初回取得方法、キャッシュの場所、マイクの前提条件、必要なOS側の依存関係については `backend/audio/README.md` に記載する。

## 18. 実装手順

### Phase 1：既存実装の確認

- 両リポジトリの構成を確認する。
- 移植元のコミットハッシュを記録する。
- `AGENTS.md` を確認する。
- 移植対象のクラスと依存関係を特定する。
- 既存のバックエンドへの影響範囲を特定する。

### Phase 2：音声処理コードの抽出

- `backend/audio/` を作成する。
- VADと発話区間切り出しを移植する。
- Faster WhisperとASRワーカーを移植する。
- オンライン話者識別処理を移植する。
- ターン終了候補判定処理を移植する。
- 不要な評価・レポート生成処理を除去する。
- インポート関係を修正する。

### Phase 3：設定と依存関係の統合

- `pyproject.toml` に必要な依存関係を追加する。
- `uv.lock` を更新する。
- 音声処理設定クラスを実装する。
- `config.toml` に設定を追加する。
- `AppConfig` と統合する。

### Phase 4：音声処理サービスの実装

- `AudioEvent` を定義する。
- `AudioService` を実装する。
- マイク入力処理を接続する。
- 各音声処理モジュールを接続する。
- キューを接続する。
- 起動・停止・異常終了処理を実装する。
- イベント生成を確認する。

### Phase 5：FastAPIへの統合

- 既存の `lifespan` と接続する。
- `application.state.audio_service` を追加する。
- 音声処理無効時の挙動を確認する。
- Dockerfileに必要なコピー処理を追加する。
- 既存バックエンド機能への影響を確認する。

### Phase 6：検証

- Ruffによる静的検査
- 既存テストの実行
- 追加テストの実行
- Dockerビルド
- 既存スモークテスト
- 実行環境が利用可能な場合の実機音声入力検証

### Phase 7：ドキュメント整備

- モジュール構成
- 起動方法
- 使用モデル
- 設定項目
- イベント形式
- 移植元コミット
- 既知の制限事項
- トラブルシューティング

以上を `backend/audio/README.md` に記載する。

## 19. 品質検証コマンド

以下を `backend/` 内で実行すること。

```bash
uv sync --locked
uv pip check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
```

可能な環境では、リポジトリルートで以下も実行する。

```bash
docker build \
    -t p2hacks-backend:smoke \
    backend

bash .github/smoke-container.sh \
    p2hacks-backend:smoke
```

既存コードの品質管理設定を緩和してテストを通過させることは禁止する。

無関係なファイルの一括フォーマットも禁止する。

## 20. 完了条件（Definition of Done）

### 実装完了条件

- [ ] `backend/audio/` に必要なコードが移植されている。
- [ ] ベンチマーク処理が本番実行経路から除外されている。
- [ ] Silero VADが利用できる。
- [ ] Faster Whisper Small INT8が利用できる。
- [ ] オンライン話者識別が利用できる。
- [ ] SudachiPyによる形態素解析が利用できる。
- [ ] 既存のターン終了候補判定が維持されている。
- [ ] AudioEventが定義されている。
- [ ] 音声イベントを他モジュールから取得できる。
- [ ] FastAPIの起動・停止と連動する。
- [ ] CPU負荷の高い処理がイベントループをブロックしない。
- [ ] キューの上限が設定されている。
- [ ] 異常終了およびリソース解放が考慮されている。
- [ ] TOMLからパラメータを変更できる。
- [ ] 音声処理無効時に既存バックエンドが正常起動する。
- [ ] 既存の `/health` の仕様が維持されている。
- [ ] Ruffおよびpytestが成功している。
- [ ] Dockerスモークテストが成功している。
- [ ] READMEが整備されている。

### 実機統合完了条件

- [ ] 実マイクによる音声入力が成功する。
- [ ] 発話区間が確定される。
- [ ] 文字起こし結果が得られる。
- [ ] 話者識別結果が得られる。
- [ ] ターン終了候補判定結果が得られる。
- [ ] AudioEventが生成される。
- [ ] 音声処理中もFastAPIが応答する。
- [ ] 停止時にマイクとワーカーが解放される。

実装完了と実機統合完了は区別して報告すること。

## 21. 禁止事項

- audio-pocの全面的な書き直し
- リポジトリ全体のリファクタリング
- Gitサブモジュールによるリポジトリ全体の組み込み
- ベンチマーク環境の丸ごと移植
- ASRモデルの独自変更
- VADパラメータの根拠のない変更
- ターン終了候補判定ロジックの独自変更
- 推論精度向上を目的とした追加開発
- 実行環境の独自変更
- 他担当者の実装への無断変更
- 不要な外部サービスの利用
- テスト結果の捏造
- 未実装機能の完成報告
- テストを通過させるための検証条件の緩和
- 要求されていない追加機能の実装

## 22. 完了報告

実装終了後、以下の形式で日本語による報告を行うこと。

### 実装概要

実装した内容を簡潔に説明する。

### 移植元

- リポジトリ
- コミットハッシュ
- 移植したクラス・関数
- 削除した機能

### 変更ファイル

追加・変更したファイルと、それぞれの変更理由を記載する。

### 設計上の判断

既存実装から変更した部分と、その理由を記載する。

### 検証結果

| 検証項目 | 結果 |
|---|---|
| uv sync | |
| uv pip check | |
| Ruff check | |
| Ruff format | |
| 既存pytest | |
| 追加pytest | |
| Docker build | |
| Docker smoke test | |
| 実マイク入力 | |
| 実ASR推論 | |
| 話者識別 | |
| AudioEvent生成 | |
| サービス終了 | |

結果には「成功」「失敗」「未実施」のいずれかを記載すること。

### 未解決事項

- 残存する問題
- 未検証事項
- 環境依存の制限事項
- 今後のセンサーフュージョン統合に必要な作業

以上。

今回の作業では、既存の音声処理をバックエンドの一機能として稼働させることを最優先とする。

設計の美しさ、汎用性、将来的な拡張性を理由に、今回の実装範囲を拡大してはならない。
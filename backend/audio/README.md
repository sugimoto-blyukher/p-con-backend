# バックエンドの音声処理

FastAPI の起動時に、マイクから日本語の発話を取得する。Silero VAD で区間を確定し、WeSpeaker で話者を割り当て、Faster Whisper で文字起こしする。SudachiPy で発話末尾を解析し、ターン終了候補を `AudioEvent` として公開する。

## 起動

ホストOSに PortAudio と、16 kHz・モノラル入力を開けるマイクが必要。Debian/Ubuntu では PortAudio の実行時パッケージは `libportaudio2`。既定ではOSの入力デバイスを開く。入力デバイスは `uv run --locked python -m sounddevice` で確認でき、`[audio.microphone]` の `device` で番号を指定できる。

```bash
cd backend
uv sync --locked
```

`backend/config.toml` の `[audio]` で `enabled = true` に設定し、単一ワーカーで起動する。

```bash
OPENBLAS_NUM_THREADS=1 uv run --locked uvicorn app.main:app \
    --host 0.0.0.0 --port 8000 --workers 1
```

`OPENBLAS_NUM_THREADS=1` は NumPy の暗黙的な並列化を抑えたい場合の起動例。モデルの既定の推論並列度は ASR 6、Silero 1、WeSpeaker 2。本番の総スレッド数やCPU負荷は画像処理を含めた運転条件で確認する。実マイクでの確認には `--reload` を付けない。

```bash
curl http://localhost:8000/health
```

`/health` は従来どおり `{"status":"ok"}` を返す。音声の稼働状況は `GET /audio/status` とログで確認する。既定の `enabled = false` ではマイクと推論ワーカーは起動しない。標準の Docker 構成もこの設定で稼働する。

## モデルとキャッシュ

- Faster Whisper Small は `Systran/faster-whisper-small` を CPU INT8 で実行する。起動時に専用プロセスがモデルをロードし、1秒の無音波形でウォームアップする。
- Silero はインストール済み `silero-vad` パッケージに同梱の ONNX モデルを使用する。
- WeSpeaker は `onnx-community/wespeaker-voxceleb-resnet34-LM` の `onnx/model.onnx` を使用する。
- SudachiPy の辞書は `sudachidict-core` として依存関係の同期時にインストールされる。

ASR と WeSpeaker は音声有効時の初回起動で Hugging Face Hub から不足するモデルを取得する。キャッシュの既定値は `~/.cache/huggingface/hub` で、`HF_HOME` または `HF_HUB_CACHE` で変更できる。キャッシュ取得済みのホストでは `HF_HUB_OFFLINE=1` でネットワークアクセスを省略できる。

## 設定と移植元

[移植元 audio-poc の master](https://github.com/sugimoto-blyukher/audio-poc/tree/677d97a04546431b720be760d69cdce2144aa56b) のコミット `677d97a04546431b720be760d69cdce2144aa56b` を使用した。

| 設定 | 移植元・用途 |
| --- | --- |
| `audio.microphone` | `realtime_benchmark.py` の RawInputStream。VADのフレーム長は固定の512サンプル。 |
| `audio.vad` | `VadConfig` と `configs/vad.toml` のパラメータ。hangover は統合仕様の150 ms。最大長と無音確定には統合ベンチマークの厳格な区間確定を使用。 |
| `audio.asr` | `configs/asr.toml` の Faster Whisper Small INT8 と `asr_core.py` のデコード・ウォームアップ。 |
| `audio.diarization` | `diarizer.py` のオンライン設定。初期値は最大2話者、類似度しきい値0.45、F0昇順。 |
| `audio.turn_taking`・`weights` | `turn_config.toml` の `detector`、`linguistics`、`weights`。 |
| `audio.events`・`audio.debug` | イベントキュー容量とログ設定。 |

設定の変更は再起動時に反映する。`microphone.py`、`vad.py`、`diarizer.py`、`asr.py`、`turn_taking/` は各処理を担当し、`service.py` が処理スレッド・ワーカー・イベントを管理する。ベンチマーク、評価・レポート、WAV保存、話者プロファイルの永続化は移植対象外。

## イベント利用と異常時の挙動

FastAPI 上では音声ブリッジが `AudioService.poll_event()` を呼び、Dispatcher へイベントを発行する。アプリ内の処理では専用キューを購読し、外部クライアントでは `GET /audio/latest` や `WS /ws/audio` を利用する。設定と利用方法は [バックエンド README](../README.md#音声イベント-api) を参照。

- `utterance_id` は発話区間を識別する。`speaker_id` は公開時点の表示ラベルで、F0順の再割り当てで変わる。`cluster_key` は稼働セッション内のクラスタを識別する。
- `timestamp`、`speech_start_t`、`speech_end_t`、`detected_at` は同一ホストの単調時計（秒）。`timestamp` は `speech_end_t` と同値。`endpoint_delay_ms` は発話終了から区間確定まで、`queue_wait_ms` はASR投入から推論開始まで、`asr_latency_ms` は推論時間、`latency_ms` は発話終了から判定完了まで。
- `text`、`features`、`is_backchannel`、`is_filler` に解析結果を保持する。`turn_score` は0〜1のヒューリスティックスコア。`max_duration` で分割した区間と、`is_valid = false` のイベントはターン終了候補から除外される。
- フレーム欠落時は進行中の区間を無効化し、無音を確認してから再開する。ASRキュー満杯時は新着の要求を破棄し、イベントキュー満杯時は最古のイベントを破棄する。サービス停止時は未処理の要求を打ち切る。

モデルロードエラー時はネットワークまたはキャッシュを確認する。マイク接続エラー時は PortAudio、既定デバイス、入力権限、サンプリング周波数を確認する。キューの件数・破棄数・滞留を確認するには `[logging]` を `DEBUG` にする。文字起こしログは明示的に `audio.debug.log_transcription = true` にした場合に出力される。音声、埋め込み、文字起こし結果はメモリ上で処理する。

## 語彙辞書（v1.01）

`audio/turn_taking/vocabulary.toml` の `[vocabulary]` に9カテゴリを定義します。全カテゴリが必須で、値は文字列配列です。空配列とカテゴリをまたぐ同じ語の登録が可能です。同一カテゴリ内の重複、空文字、前後空白、未知のキーはエラーになります。

- `final_particle_surfaces` と `colloquial_final_particle_surfaces` は品詞による終助詞判定を補います。後者は「ねえ」など口語表現の表層形を照合します。両方に登録された語の辞書による検出を外すときは、両方を確認してください。
- `question_particles` と `interrogative_words` は疑問の終助詞と疑問詞です。疑問詞は表層形、辞書形、正規化形を照合し、文末の終助詞「の」と組み合わせます。`clause_conjunction_surfaces` は継続表現の判定に使います。
- `backchannel_surfaces`、`backchannel_normalized`、`filler_surfaces`、`filler_normalized` は相づちとフィラーの表層形と正規化形です。

追加する語が既定の Sudachi SplitMode C で単一トークンになることを確認してください。複数トークンに分かれる「どう思う」などは配列への追加では検出できません。Sudachi 自身が終助詞・フィラーと解析する語は、辞書から削除しても品詞判定で検出されます。

辞書はターンテイキング有効時の分類器初期化でプロセスごとに一度読み込みます。不在、読み取り失敗、構文エラー、必須キー欠落、型不正などがあればパスと原因をログに記録し、起動を中断します。編集を反映するにはバックエンドを再起動します。Docker では辞書をイメージに同梱するため再ビルドも必要です。

| 語彙 | 変更理由 | 検出上の注意 |
| --- | --- | --- |
| どなた、何方、どちら、どっち | 人や選択肢を尋ねる表記を拾う | 不定表現や埋め込み節も文末の「の」で疑問扱いになる場合がある |
| ふうん、へえ | 単独の相づちを拾う。「へえ」は「へー」「へぇ」「へえー」と同じ正規化形 | 驚きや聞き返しの単独発話も相づち扱いになる場合がある |

### 比較実験

陽性ラベルは発話全体が疑問または相づちの例です。予測陽性は分類器が `QUESTION` を付けるか、発話全体を相づちに分類した例です。候補件数は検出器の既定閾値による別の集計です。

リポジトリルートで、依存関係を同期済みの環境から以下を実行してください。Python と Sudachi のバージョンを揃え、分類時間は事前に解析した全例を1,000周する計測の5試行中央値を使います。

```bash
backend/.venv/bin/python - <<'PYTHON'
from pathlib import Path
from subprocess import check_output
from tempfile import TemporaryDirectory
from io import BytesIO
import os
import subprocess
import sys
import tarfile

cases = {
    True: [
        "誰が担当なの", "本当ですか", "どなたが担当なの", "何方に連絡するの",
        "どちらにするの", "どっちが先なの", "どちらを選ぶの", "どっちを使うの",
        "うん", "なるほど", "ふうん", "へー", "へえ", "へぇ", "へえー",
    ],
    False: [
        "みんなで参加できるの", "どなたでも参加できるの",
        "どなたが来たのかわからないの", "ふうんと言った",
        "へえ、資料を見ました", "それで", "えーと",
    ],
}
runner = """
from importlib.metadata import version
from statistics import median
from timeit import repeat
from audio.turn_taking.config import TurnConfig
from audio.turn_taking.detector import TurnTakingDetector
from audio.turn_taking.models import FEATURE_QUESTION, Utterance

detector = TurnTakingDetector(TurnConfig())
tp = fp = fn = candidates = 0
analyses = []
for label, texts in cases.items():
    for text in texts:
        result = detector.detect(Utterance(text, None, None, 0, 1, text, "test", True))
        classification = result.classification
        positive = FEATURE_QUESTION in classification.features or classification.is_backchannel
        tp += label and positive
        fp += not label and positive
        fn += label and not positive
        candidates += result.is_turn_candidate
        analyses.append(result.analysis)
        print(repr(text), label, positive, result.score, result.is_turn_candidate)

def classify_all():
    for analysis in analyses:
        detector.classifier.classify(analysis)

timing = median(repeat(classify_all, number=1000, repeat=5)) * 1e3 / len(analyses)
print("Sudachi:", version("sudachipy"), version("sudachidict-core"))
print(f"検知={tp + fp} TP/FP/FN={tp}/{fp}/{fn} "
      f"Precision={tp/(tp+fp):.3f} Recall={tp/(tp+fn):.3f} "
      f"F1={2*tp/(2*tp+fp+fn):.3f} 候補={candidates} µs/発話={timing:.2f}")
"""
with TemporaryDirectory() as temp:
    for ref in ("ba93201", "91b5f70", None):
        if ref:
            destination = Path(temp) / ref
            archive = check_output(["git", "archive", ref, "backend/audio"])
            with tarfile.open(fileobj=BytesIO(archive)) as contents:
                contents.extractall(destination, filter="data")
            backend = destination / "backend"
        else:
            backend = Path("backend").resolve()
        print(ref or "修正後", flush=True)
        subprocess.run(
            [sys.executable, "-c", f"cases = {cases!r}\n" + runner],
            cwd=backend,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            check=True,
        )
PYTHON
```

Python 3.13.13、SudachiPy 0.7.0、sudachidict-core 20261015 での実測結果です。

| 条件 | 検知 | TP / FP / FN | Precision | Recall | F1 | ターン終了候補 | 分類時間（µs/発話） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A v1.0 | 5 | 5 / 0 / 10 | 1.000 | 0.333 | 0.500 | 3 | 3.66 |
| B 辞書外部化のみ | 5 | 5 / 0 / 10 | 1.000 | 0.333 | 0.500 | 3 | 3.54 |
| C 修正後 | 15 | 13 / 2 / 2 | 0.867 | 0.867 | 0.867 | 3 | 1.67 |

修正後の偽陽性は「どなたでも参加できるの」と「どなたが来たのかわからないの」です。偽陰性の「どちらを選ぶの」と「どっちを使うの」では、Sudachi が末尾の「の」を準体助詞と解析します。追加疑問詞で特徴が付いた例のスコアは 0.50 で、検出器の既定閾値 0.60 を下回りました。分類時間はこの合成テキストによる計測値です。共通のラベル付き音声と ESP32 実機がないため、実音声の応答時間とクールダウン適用後の制御コマンド件数の比較は未実施です。

標準設定を配置した検証用コピーでは、音声イベント配信、WebSocket 制御、クールダウンを含む全211テストが成功しました。Docker イメージのビルドとスモークテストは、Docker デーモンに接続できなかったため未実施です。

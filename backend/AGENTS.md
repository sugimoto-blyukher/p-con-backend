# AGENTS.md

## 適用範囲

本ファイルは `backend/` 配下に適用する。
共通の開発規則についてはルートの `AGENTS.md` に従う。

## 技術スタック

- Python 3.13 / uv
- FastAPI / Uvicorn
- OpenCV（opencv-contrib-python）
- MediaPipe / NumPy
- Ruff / pytest / HTTPX

依存関係および各種設定は `pyproject.toml`、`uv.lock` を正とする。

## 実装規則

### Python・FastAPI

- 関数の引数と戻り値には型ヒントを付与する。
- 既存のRuff設定に従う。
- API処理、画像処理、特徴量抽出、評価処理の責務を分離する。
- リクエストとレスポンスの型を明確にし、外部入力を検証する。
- CPU負荷の高い同期処理でイベントループをブロックしない。
- 例外を握り潰さず、障害の原因を追跡できるようにする。
- 暫定実装と実際の処理結果を明確に区別する。
- 内部エラーの詳細をクライアントに公開しない。

### OpenCV・MediaPipe

- 画像の形状、データ型、色空間を明確に扱う。
- BGRとRGBの変換に注意する。
- 顔が検出されない場合や複数の顔が検出される場合を考慮する。
- カメラやモデルのリソースを適切に管理する。
- 中間データを観測できる実装とする。
- 評価アルゴリズムや閾値を根拠なく決定しない。
- 表情の特徴量を実際の感情と同一視しない。
- 明示的な要件がない限り、顔画像を保存・ログ出力しない。

## 依存関係

- 依存関係の管理にはuvを使用する。
- 依存関係の追加には `uv add` を使用する。
- `uv.lock` を手動編集しない。
- `opencv-contrib-python` と競合するOpenCVパッケージを追加しない。
- モデルファイルなどの実行時リソースを追加する場合は、Docker環境との互換性を確認する。

## 保護対象

明示的な指示がない限り、以下を変更しない。

- `backend/Dockerfile`：本番コンテナ
- `backend/.dockerignore`：ビルドコンテキスト
- `backend/.python-version`：Pythonバージョン
- `backend/pyproject.toml`：Pythonバージョン制約・品質管理設定
- `backend/app/main.py` の `GET /health`：CI/CDのスモークテスト用API

ヘルスチェックはHTTP 200および `{"status":"ok"}` を維持する。

## 検証

以下のコマンドを `backend/` 内で実行する。

```bash
uv sync --locked
uv pip check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
```

カメラや外部サービスを必要とするテストは、通常のCIで実行するテストから分離する。

## アプリケーション起動

```bash
uv run --locked uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

## コードレビュー

バックエンドのレビューでは以下を重点的に確認する。

- API仕様と実装の整合性
- 非同期処理の誤用
- 画像データの型・形状・色空間の不整合
- メモリおよびリソース管理
- エラーハンドリング
- テストの不足
- Docker環境との互換性

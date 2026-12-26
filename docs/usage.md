# Server Pulse

> ローカルで動く、小さなサーバー監視ツール。外部サービスや管理権限は不要です。

[トップに戻る](../README.md) · [MITライセンス](../LICENSE)

## 概要

Windows / Linux 上で CPU（処理装置）・メモリ・ディスク・ネットワーク・稼働時間・選択した実行処理の物理メモリ（RSS）・接続確認を一画面で確認します。履歴は端末内のメモリだけに保持し、Web UI は IPv4 ループバック専用です。

**公開デモは架空データです。** 実在の端末から情報を取得することはありません。

- 15分 / 1時間 / 6時間 / 24時間の表示期間切り替え、CPU・メモリ・ディスクの個別表示
- 設定可能な注意 / 要確認の注意基準、監視データの未取得・更新停止表示
- 任意の最大8プロセス、および最大8ローカルヘルスチェック
- ファイル保存なし、有限の履歴、JSON API、依存ライブラリは psutil のみ
- 再起動・停止・シェル操作、ログ閲覧、設定の書き換え機能はありません

## 動かす

Python 3.10 以上（3.11で検証）を用意し、プロジェクト内で実行してください。

### Windows（PowerShell）

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe server_pulse.py --fixture

### Linux

    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python server_pulse.py --fixture

ブラウザで **http://127.0.0.1:8788/** を開きます。終了は Ctrl+C。模擬モードは実際のリソースを読み取らず、架空の値のみ返します。

### 実環境

    python server_pulse.py --port 8788 --interval 5 --history 720

必要に応じて指定します（PIDとポートは自分の環境に合わせて変更）。

    python server_pulse.py --disk C:\ --process 実行処理=1234 --check 確認先=http://127.0.0.1:8080/health
    python server_pulse.py --disk / --check データベース=tcp://127.0.0.1:5432
    python server_pulse.py --once

| オプション | 内容 |
|---|---|
| --port | 既定8788。0は空きポートを選択 |
| --interval | 収集後の待機秒数、2〜60 |
| --history | メモリ内のサンプル数、12〜3600（既定720） |
| --disk | ローカルファイルシステムのパス |
| --process | 表示名=PID。起動時のプロセスに紐付け、PID再利用を判別 |
| --check | 表示名=tcp://127.0.0.1:PORT または 表示名=http://127.0.0.1:PORT/health |
| --warn / --critical | 既定80 / 95。CPU・RAM・ディスク共通 |
| --fixture | 模擬データ。プロセス、チェック先の指定は不可 |
| --once | 1回分のスナップショット、HTTPサーバーを起動しない |

HTTPの確認先は /health、/healthz、/ready、/readyz、/api/health、/status のみ。認証・リダイレクト・任意の外部URL・クエリ文字列は使用できません。応答本文は保存しません。

## API（プログラム用の情報取得口）

同じ端末内から、読み取り専用で使用します。

    curl http://127.0.0.1:8788/api/health
    curl "http://127.0.0.1:8788/api/snapshot?minutes=60"

- health: 収集データが新鮮なら200、未取得や停止なら503。監視対象すべての健康を保証しません。
- snapshot: schema=1、mode、thresholds、stale、snapshot、history を返します。minutes=1〜1440。保有している履歴より長い期間は復元できません。
- CPU・ネットワークは初回測定で未取得になる場合があります。測定失敗時の値は null で、不明な状態を0として扱いません。
- 使用メモリは total − available。RSS は共有ページを含みます。複数プロセスの単純合計は端末全体の消費とは限りません。
- ネットワークは全インターフェースの差分速度で、特定サービスの通信量ではありません。
- 閾値は最新一時点の判定であり、長期異常予測ではありません。

## 安全性と設置上の注意

- リスン先は変更できない 127.0.0.1。管理者権限も、SSH・パスワード・トークンも不要。
- 正確な Host 検査、Origin / Fetch Metadata 検査、CORS なし、固定静的ファイル一覧、読み取り専用 API。
- 有限履歴、接続数制限、チェック先と名前の入力制限。公開・転送・プロキシ接続を想定しません。
- 指標と操作者指定のラベルのみ公開し、プロセスID・コマンドライン・環境変数・端末名・実IPを API に含めません。
- ループバックは同じOS上の別プロセスとの分離を保証しません。外部URLやポート転送、トンネル、公開サーバーには配置しないでください。
- 実データは端末を推測できる場合があります。公開ログ・チケット・スクリーンショットに貼り付けないでください。
- ローカルのHTTP確認先は副作用のないヘルスチェックかを管理者が確認してください。

## テスト

    python -B -m unittest discover -s tests -v
    node --test tests/demo.test.js
    node --check app.js

CI は Windows / Ubuntu で Python のテストを実行し、JavaScript のテストと構文チェックを行います。

MITライセンス / 著作権：2026 Unify-BOT。

※ APIの英数字キーや状態コードは、他のプログラムとの互換性を保つ識別子です。エラーの message は日本語で表示されます。

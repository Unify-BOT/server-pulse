# Server Pulse

**サーバーの状態を、ひと目で。**

Windows・Linuxで動く、軽量・読み取り専用の監視画面。操作権限や外部サービスは不要です。

[公開デモ](https://unify-bot.github.io/server-pulse/) · [詳しい使い方](docs/usage.md)

![Server Pulse — 架空データによる公開デモ画面](docs/screenshot.webp)

> 画面はすべて架空データです。実際の端末・サーバー情報は含めていません。

## 主な機能

| 機能 | 内容 |
|---|---|
| リソース監視 | CPU（処理装置）・メモリ・ディスク・通信速度・稼働時間 |
| 推移 | 15分・1時間・6時間・24時間、指標を選択 |
| サービス | 接続確認・処理ごとの物理メモリ（RSS）・注意表示 |
| 安全性 | 127.0.0.1専用、履歴はメモリ内のみ、外部送信・操作なし |

![スマートフォンでも読みやすい画面](docs/screenshot-mobile.webp)

## すぐに試す

Python 3.10+ を使用。フォルダ内で実行します。

    python -m pip install -r requirements.txt
    python server_pulse.py --fixture

ブラウザで **http://127.0.0.1:8788/** を開きます（模擬モード）。実際の監視は --fixture を外します。終了は Ctrl+C。

共有端末やインターネットへの公開を想定していません。詳細は [設置・API・安全性](docs/usage.md#安全性と設置上の注意)。

## 1.1 の改善

- 小さな画面でも見やすい情報階層、キーボード操作、色と線種による比較。
- 履歴の日時変換を収集時に1回だけ実行。ヘルスチェックを履歴数に依存しない処理へ変更。
- 非表示タブの再取得を停止し、再描画を最小化。

合成3,600サンプルのローカル測定（Windows / Python 3.11、5回中央値、HTTP通信・JSON化を除く）：

| 履歴取得 | 旧版 | 1.1 |
|---|---:|---:|
| 1分 | 365.67 µs | 41.69 µs |
| 15分 | 372.78 µs | 49.06 µs |
| 全期間 | 534.23 µs | 198.28 µs |

性能は環境により変動します。再測定は python -B tools/benchmark.py。

## 動作確認と利用条件

    python -B -m unittest discover -s tests -v
    node --test tests/demo.test.js

[MITライセンス](LICENSE)（利用・改変・再配布が可能。原文の表示条件に従ってください）

著作権：2026 Unify-BOT

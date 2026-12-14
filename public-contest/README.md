# 黒歴史アラーム（AI Alarm Pro）

全国情報コンテスト提出企画の実装です。黒歴史アラームは、アラームを止めたあとに二度寝してしまう問題に取り組むWebアプリです。起床時に計算問題を出し、正解から3分後にもう一度確認します。2回とも確認できた日は記録に残り、キャラクター「ニドネール」が成長します。

LINEを連携した利用者は、自分で登録したLINEグループへ、起床確認に失敗したときに「黒歴史」風の短文を送る設定もできます。Geminiの設定があれば、登録したプロフィール項目を使って短文を生成します。Geminiが未設定の場合や生成に失敗した場合は定型文を使います。

## ローカルで起動する

Python 3.12と `uv` を用意し、このフォルダで次のコマンドを実行します。

```text
uv sync --locked
uv run --locked python main.py
```

ブラウザーで `http://127.0.0.1:5000` を開いて新規登録します。初回アクセス時に空のSQLiteデータベースが作成されます。外部サービスの設定がなくても、登録・ログイン、ホーム、記録、設定の各画面を確認できます。起床アラームの予約にはQStashが必要です。

## 外部サービスを使う場合

`.env.example` を同じフォルダの `.env` にコピーし、使う連携の設定値を入力します。公開環境では `SECRET_KEY` に十分長いランダムな値を設定してください。ローカルで省略すると、起動ごとに新しい値が生成され、再起動前のログインセッションは失効します。

| 機能 | 設定項目 |
| --- | --- |
| 起床アラームの予約 | `QSTASH_TOKEN` とQStashから到達できる `APP_BASE_URL` |
| LINE公式アカウント | `LINE_CHANNEL_ACCESS_TOKEN`、`LINE_CHANNEL_SECRET`。友だち追加リンクを表示する場合は `LINE_ADD_FRIEND_URL` |
| LINEグループへの通知 | `LINE_WORKER_TOKEN`、`QSTASH_CURRENT_SIGNING_KEY`、`QSTASH_NEXT_SIGNING_KEY` |
| 短文の生成 | `GOOGLE_API_KEY` |
| Web Push | `VAPID_PUBLIC_KEY`、`VAPID_PRIVATE_KEY`、`VAPID_SUBJECT` |
| Turso/libSQL | `DATABASE_URL` と `TURSO_AUTH_TOKEN`。省略するとSQLiteを使用 |

### MacroDroidで端末のアラームを鳴らす

1. 設定画面からマクロをダウンロードし、AndroidのMacroDroidに取り込みます。
2. マクロの「ウェブサイトを開く」アクションにある `https://example.com/` を、自分で公開したアプリのURLに変更します。
3. MacroDroid側のWebhook URLをアプリの設定画面に登録します。

就寝リマインダーのブラウザー表示には、ホーム画面を開いておく必要があります。

### LINEグループに通知する

1. LINE Developersでグループトークへの参加を許可し、アプリの `/webhook/line` をWebhook URLとして登録します。
2. アプリで発行した連携コードを公式アカウントとの1対1トークに送り、個人アカウントを連携します。
3. 公式アカウントを通知先のグループに招待します。アプリの「LINE通知先」で登録コードを発行し、本人のLINEからグループに `通知先登録 <コード>` と送ります。

配信ジョブの登録失敗や中断から自動復旧するには、QStashで `/webhook/line-deliveries` に15分ごとに `POST` するスケジュールを追加します。本文は `{}` とし、`Authorization: Bearer <LINE_WORKER_TOKENの値>` を配信先に転送します。

## 構成

- `main.py` は開発用サーバーの起動とWSGIの入口です。
- `alarm_app/` にはFlaskのルート、SQLite対応のデータモデル、起床確認や外部連携の処理があります。
- `templates/` と `static/` にはJinjaテンプレートとブラウザー用のCSS、JavaScript、画像があります。
- `tests/` にはPythonとJavaScriptの回帰テストがあります。

回帰テストを実行する場合は、依存関係の準備後に以下を実行します。JavaScriptのテストにはNode.jsが必要です。

```text
uv run --locked python -m unittest discover -s tests -p "test_*.py"
node tests/test_alarm_sync.cjs
node tests/test_alarm_challenge.cjs
node tests/test_nidoneeru.cjs
```

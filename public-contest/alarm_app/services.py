"""External service integrations used by the Flask routes."""

import os
import time
import requests
import json

from .main import (
    Group, LineAccount, PushSubscription, client, db, log_http_failure, log_request_exception, logger,
)


def send_web_push(user, title, body, url='/'):
    vapid_private_key = os.getenv('VAPID_PRIVATE_KEY')
    vapid_public_key = os.getenv('VAPID_PUBLIC_KEY')
    vapid_subject = os.getenv('VAPID_SUBJECT', 'mailto:admin@example.com')
    if not vapid_private_key or not vapid_public_key:
        logger.error('[Web Push] 送信できません: category=missing_configuration')
        return False
    try:
        from pywebpush import WebPushException, webpush
        from py_vapid import Vapid

        vapid_private_key = vapid_private_key.replace('\\n', '\n').strip()
        if '-----BEGIN' in vapid_private_key:
            vapid_private_key = Vapid.from_pem(vapid_private_key.encode('utf-8'))
        subscriptions = PushSubscription.query.filter_by(user_id=user.id).all()
        if not subscriptions:
            logger.warning('[Web Push] 送信先の購読がありません: user_id=%s', user.id)
            return False
        sent = False
        for record in subscriptions:
            try:
                webpush(
                    subscription_info=json.loads(record.subscription_json),
                    data=json.dumps({'title': title, 'body': body, 'url': url}),
                    vapid_private_key=vapid_private_key,
                    vapid_claims={'sub': vapid_subject},
                )
                sent = True
                logger.info('[Web Push] 送信成功: user_id=%s', user.id)
            except WebPushException as exc:
                status = getattr(getattr(exc, 'response', None), 'status_code', None)
                if status in (404, 410):
                    db.session.delete(record)
                logger.warning('[Web Push] 送信に失敗しました: user_id=%s status=%s', user.id, status)
        db.session.commit()
        return sent
    except Exception:
        logger.exception('[Web Push] 送信処理に失敗しました: user_id=%s', user.id)
        return False


def send_line_message(line_user_id, text):
    token = os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
    if not token:
        logger.error("[LINE push] 送信できません: category=missing_configuration setting=LINE_CHANNEL_ACCESS_TOKEN")
        return False

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }
    url = "https://api.line.me/v2/bot/message/push"
    payload = {"to": line_user_id, "messages": [{"type": "text", "text": text}]}

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=15)
        if response.status_code >= 400:
            log_http_failure("LINE push", response)
            return False
        logger.info("[LINE push] 送信成功: status=%s", response.status_code)
        return True
    except requests.RequestException as e:
        log_request_exception("LINE push", e)
        return False
    except Exception:
        logger.exception("[LINE push] 予期しないエラーが発生しました")
        return False


def send_line_reply(reply_token, text):
    token = os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
    if not token:
        logger.error("[LINE reply] 返信できません: category=missing_configuration setting=LINE_CHANNEL_ACCESS_TOKEN")
        return False

    try:
        response = requests.post(
            "https://api.line.me/v2/bot/message/reply",
            headers={"Authorization": f"Bearer {token}"},
            json={"replyToken": reply_token, "messages": [{"type": "text", "text": text}]},
            timeout=15
        )
        if response.status_code >= 400:
            log_http_failure("LINE reply", response)
            return False
        logger.info("[LINE reply] 返信成功: status=%s", response.status_code)
        return True
    except requests.RequestException as e:
        log_request_exception("LINE reply", e)
        return False
    except Exception:
        logger.exception("[LINE reply] 予期しないエラーが発生しました")
        return False


def generate_shame_text(user):
    """
    黒歴史テキストを生成してLINEに送信する共通関数
    一時的なAPIエラー時はリトライし、失敗時はフォールバック文章を使用
    """
    if client is None:
        return f'ふふ、{user.username}、また二度寝？ 自動ドアに「開け」って手をかざしてた…とかね。次は起きようね？'[:150]

    logger.info("[Gemini] 文章生成を開始します: user_id=%s", user.id)
    
    # 愛嬌のある小悪魔の見た目に合わせ、いたずらっぽく親しみのある口調にする
    prompt = (
        "あなたは「寝坊の悪魔ニドネール」です。紫の角と小さな羽、丸い体を持つ、愛嬌のある小悪魔です。\n"
        "性格は、少し生意気でいたずら好き。相手の反応を楽しみながら、こっそり秘密を見つけたようにからかいます。\n"
        f"起きる約束をしたのに二度寝した人（名前: {user.username}、年齢: {user.age}、職業: {user.occupation}、性別: {user.gender}）について、グループのLINEへ送る短いメッセージを作成してください。\n"
        "【口調】\n"
        "・一人称は「ぼく」、相手への呼びかけは「きみ」または名前。自然でくだけた日本語を使う。\n"
        "・「ふふ、また二度寝？」「あれ、起きる約束は？」のように、寝坊を見つけて少し得意げに話し始める。冒頭は毎回変えてよい。\n"
        "・語尾は「〜だね」「〜しちゃったんだ？」「〜とかね」など。幼児語や過剰な甘え口調にはしない。\n"
        "・「わっはっは」「我輩」「ニドネール様」「お前」「愚か者」「晒してやる」など、威圧的な魔王口調や罵倒は使わない。\n"
        "【内容】\n"
        "・対象者の名前を入れ、二度寝への一言、架空の黒歴史を1つ、いたずらっぽい一言の順でまとめる。長い名乗りや契約違反の説明は不要。\n"
        "・黒歴史は、背伸びした言動や空回りした格好つけなど、思い出すとむずがゆくなる具体的なエピソードにする。属性は自然に合う場面づくりに使い、すべてを列挙しない。\n"
        "・深刻な中傷ではなく、友達同士で笑える軽い恥ずかしさにする。\n"
        "・締めは「次は起きようね？」「みんなには内緒…もう遅いか」など、少しからかう短い一言。\n"
        "・名前・句読点・改行も含め、メッセージ全体で150文字以内。解説や見出し、Markdownは付けず、送信する本文だけを出力する。"
    )

    shame_text = None

    # 503エラーなどの一時的な障害に備えて最大3回リトライ
    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
            )
            if response and response.text:
                shame_text = response.text.strip()
                logger.info("[Gemini] 文章生成に成功しました: user_id=%s attempt=%s", user.id, attempt + 1)
                break
            logger.warning("[Gemini] 文章が空でした: user_id=%s attempt=%s", user.id, attempt + 1)
        except Exception as e:
            logger.exception(
                "[Gemini] API呼び出しに失敗しました: user_id=%s attempt=%s exception=%s",
                user.id, attempt + 1, type(e).__name__
            )
            time.sleep(2)

    # リトライしても失敗した場合は同じ小悪魔口調の代替文を使用
    if not shame_text:
        logger.warning("[Gemini] 3回の試行後も文章を取得できず、代替文を使用します: user_id=%s", user.id)
        shame_text = (
            f"ふふ、{user.username}、また二度寝？ ぼくが黒歴史をひとつ。\n"
            "自動ドアに向かってこっそり『開け』って手をかざしたのに、反応しなくて二回やり直してた…とかね。次は起きようね？"
        )

    return shame_text[:150]


def generate_and_send_shame(user):
    # Legacy manual notification path is disabled.
    return False


def trigger_device_alarm(user_id, macrodroid_url):
    if not macrodroid_url:
        logger.warning("[MacroDroid] Webhook URLが未設定です: user_id=%s", user_id)
        return
    # A timeout does not tell us whether the device already accepted this call.
    try:
        response = requests.get(macrodroid_url, timeout=10)
        if response.status_code >= 400:
            log_http_failure("MacroDroid", response, context=f"user_id={user_id}")
        else:
            logger.info("[MacroDroid] Webhook呼び出し成功: user_id=%s", user_id)
    except requests.RequestException as error:
        log_request_exception("MacroDroid", error, context=f"user_id={user_id}")


def schedule_qstash(endpoint_path, user_id, delay_seconds, expected_deadline=None, expected_timestamp=None,
                    expected_version=None, *, failure=None, job_payload=None):
    token = os.getenv("QSTASH_TOKEN")
    base_url = os.getenv("APP_BASE_URL")
    qstash_base_url = os.getenv("QSTASH_URL", "https://qstash.upstash.io").rstrip('/')

    if not token or not base_url:
        missing = [name for name, value in (("QSTASH_TOKEN", token), ("APP_BASE_URL", base_url)) if not value]
        logger.error("[QStash] ジョブを登録できません: category=missing_configuration settings=%s", ",".join(missing))
        if failure is not None:
            failure['category'] = 'missing_configuration'
        return False

    destination_url = f"{base_url.rstrip('/')}{endpoint_path}"
    qstash_api_url = f"{qstash_base_url}/v2/publish/{destination_url}"

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Upstash-Delay": f"{delay_seconds}s"
    }
    if endpoint_path == '/webhook/line-deliveries':
        worker_token = os.getenv('LINE_WORKER_TOKEN')
        if not worker_token:
            logger.error('[QStash] 通知ジョブを登録できません: setting=LINE_WORKER_TOKEN')
            return False
        headers['Upstash-Forward-Authorization'] = f'Bearer {worker_token}'
    payload = dict(job_payload) if job_payload is not None else {"user_id": user_id}
    if expected_deadline is not None:
        payload['expected_deadline'] = int(expected_deadline)
    if expected_timestamp is not None:
        payload['expected_timestamp'] = int(expected_timestamp)
    if expected_version is not None:
        payload['expected_version'] = int(expected_version)

    category = 'unexpected'
    for attempt in range(3):
        try:
            response = requests.post(qstash_api_url, headers=headers, json=payload, timeout=15)
            if response.status_code not in (200, 201, 202):
                log_http_failure("QStash publish", response, attempt=attempt + 1, context=f"endpoint={endpoint_path}")
                if failure is not None:
                    status = response.status_code
                    category = {401: 'authentication', 403: 'authentication', 429: 'rate_limit'}.get(
                        status, 'unavailable' if status >= 500 else 'request_rejected',
                    )
                    failure.update(category=category, status=status)
                return False
            logger.info("[QStash] ジョブ登録成功: endpoint=%s status=%s attempt=%s", endpoint_path, response.status_code, attempt + 1)
            return True
        except requests.RequestException as e:
            category = 'connection'
            log_request_exception("QStash publish", e, attempt=attempt + 1, context=f"endpoint={endpoint_path}")
            time.sleep(2)
        except Exception:
            category = 'unexpected'
            logger.exception("[QStash] 登録中に予期しないエラーが発生しました: endpoint=%s attempt=%s", endpoint_path, attempt + 1)
            time.sleep(2)

    logger.error("[QStash] 3回の試行後もジョブを登録できませんでした: endpoint=%s", endpoint_path)
    if failure is not None:
        failure['category'] = category
    return False

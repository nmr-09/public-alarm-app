"""Webhook processing actions."""

import base64
import hashlib
import hmac
import os
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import jsonify, request
from flask_login import current_user

from ..main import LineAccount, User, db, logger
from ..services import generate_and_send_shame, schedule_qstash, send_line_reply, send_web_push
from . import alarm_cycle, recovery

def verify_line_signature(body, signature, channel_secret):
    digest = hmac.new(channel_secret.encode('utf-8'), body, hashlib.sha256).digest()
    expected_signature = base64.b64encode(digest).decode('ascii')
    return hmac.compare_digest(signature or '', expected_signature)



def process_line_link_event(event):
    if event.get('source', {}).get('type') != 'user':
        return
    message = event.get('message', {})
    if event.get('type') != 'message' or message.get('type') != 'text':
        return

    parts = message.get('text', '').strip().split()
    if len(parts) != 2 or parts[0].lower() not in ('連携', 'link'):
        return

    reply_token = event.get('replyToken')
    line_user_id = event.get('source', {}).get('userId')
    if not reply_token or not line_user_id:
        return

    line_account = LineAccount.query.filter_by(link_code=parts[1]).first()
    if (
        line_account is None
        or line_account.link_code_expires_at is None
        or line_account.link_code_expires_at <= datetime.utcnow()
    ):
        logger.warning("[LINE連携] コードを拒否しました: category=invalid_or_expired_code")
        send_line_reply(reply_token, '連携コードが無効か、有効期限が切れています。アプリから新しいコードを発行してください。')
        return

    existing_account = LineAccount.query.filter_by(line_user_id=line_user_id).first()
    if existing_account and existing_account.id != line_account.id:
        logger.warning("[LINE連携] 連携を拒否しました: category=line_account_already_linked")
        send_line_reply(reply_token, 'このLINEアカウントは別のアプリユーザーに連携済みです。')
        return

    # Consume the code conditionally so a concurrent password reset can revoke it.
    previous_line_id = line_account.line_user_id
    consumed = LineAccount.query.filter_by(id=line_account.id, link_code=parts[1]).filter(
        LineAccount.link_code_expires_at > datetime.utcnow()).update({
            'line_user_id': line_user_id, 'link_code': None, 'link_code_expires_at': None,
        })
    if not consumed:
        db.session.rollback()
        return
    if previous_line_id != line_user_id:
        from ..line_models import UserLineDestination, LineDelivery, LineRecovery
        LineRecovery.query.filter_by(user_id=line_account.user_id).filter(
            LineRecovery.state.in_(('answered', 'verified'))).update({'state': 'cancelled'})
        for binding in UserLineDestination.query.filter_by(user_id=line_account.user_id).all():
            binding.enabled = False
            binding.event_at = int(time.time() * 1000)
            LineDelivery.query.filter_by(binding_id=binding.id, state='pending').update({'state': 'cancelled'})
    db.session.commit()
    logger.info("[LINE連携] アカウント連携に成功しました: user_id=%s", line_account.user_id)
    send_line_reply(reply_token, '個人LINEの連携が完了しました。アプリの「LINE通知先」で通知先登録コードを発行してください。')



def process_line_webhook():
    channel_secret = os.getenv('LINE_CHANNEL_SECRET')
    if not channel_secret:
        logger.error('[LINE webhook] 処理できません: category=missing_configuration setting=LINE_CHANNEL_SECRET')
        return jsonify({"error": "LINE webhook is not configured"}), 503

    body = request.get_data(cache=True)
    signature = request.headers.get('X-Line-Signature')
    if not verify_line_signature(body, signature, channel_secret):
        logger.warning('[LINE webhook] 署名検証に失敗しました: category=invalid_signature')
        return jsonify({"error": "Invalid LINE signature"}), 401

    payload = request.get_json(silent=True) or {}
    events = payload.get('events')
    if not isinstance(events, list):
        logger.warning('[LINE webhook] リクエスト形式が不正です: category=invalid_payload field=events')
        return jsonify({"error": "Invalid LINE webhook payload"}), 400
    logger.info('[LINE webhook] 署名検証成功: event_count=%s', len(events))
    for event in events:
        if not isinstance(event, dict):
            logger.warning('[LINE webhook] イベントをスキップしました: category=invalid_event_format')
            continue
        from .line_notifications import group_event
        group_event(event)
        recovery.process_recovery_event(event)
        process_line_link_event(event)
    return jsonify({"success": True}), 200



def _wake_job(action, *, allow_legacy_deadline=False):
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or type(data.get('user_id')) is not int:
        return jsonify({'error': 'Invalid wake-up job'}), 400
    version = data.get('expected_version')
    timestamp = data.get('expected_timestamp')
    deadline = data.get('expected_deadline')
    if version is not None and (type(version) is not int or not 0 < version <= 2**52):
        return jsonify({'error': 'Invalid wake-up job version'}), 400
    if version is None and not allow_legacy_deadline:
        return jsonify({'success': True, 'message': 'Legacy wake-up job ignored'}), 200
    if (version is not None and type(timestamp) is not int
            or allow_legacy_deadline and type(deadline) is not int):
        return jsonify({'error': 'Invalid wake-up job timing'}), 400
    user_id = data['user_id']
    if not 0 < user_id < 2**63:
        return jsonify({'error': 'Invalid wake-up job'}), 400
    user = db.session.get(User, user_id)
    if not user or not user.is_alarm_active or user.alarm_schedule_version != version:
        return jsonify({'success': True, 'message': 'Stale wake-up job'}), 200
    args = (timestamp, deadline) if allow_legacy_deadline else (timestamp,)
    result, status = action(user, version, *args)
    return jsonify(result), status


def process_alarm_trigger_webhook():
    return _wake_job(alarm_cycle.begin_initial)


def trigger_checkin_webhook():
    return _wake_job(alarm_cycle.begin_checkin)


def trigger_bedtime_webhook():
    data = request.get_json(silent=True) or {}
    user_id = data.get('user_id')
    expected_timestamp = data.get('expected_timestamp')
    expected_version = data.get('expected_version')
    if not isinstance(user_id, int) or not isinstance(expected_timestamp, int) or not isinstance(expected_version, int):
        return jsonify({"error": "Invalid bedtime schedule"}), 400
    user = db.session.get(User, user_id)
    if user:
        db.session.refresh(user)
    if (
        not user
        or not user.is_bedtime_active
        or not user.bedtime_time
        or user.bedtime_next_trigger_at != expected_timestamp
        or user.bedtime_schedule_version != expected_version
    ):
        logger.info('[Bedtime] 古い予約をスキップしました: user_id=%s', user_id)
        return jsonify({"message": "Bedtime schedule is no longer active"}), 200

    send_web_push(user, '就寝リマインダー', '設定した就寝時刻です。スマートフォンを置いて、明日の準備をしましょう。', '/')

    hour, minute = map(int, user.bedtime_time.split(':'))
    now = datetime.now(ZoneInfo('Asia/Tokyo'))
    next_target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if next_target <= now:
        next_target += timedelta(days=1)
    next_timestamp = int(next_target.timestamp())
    user.bedtime_schedule_version += 1
    user.bedtime_next_trigger_at = next_timestamp
    db.session.commit()
    scheduled = schedule_qstash(
        '/webhook/trigger_bedtime', user.id,
        max(1, next_timestamp - int(time.time())),
        expected_timestamp=next_timestamp,
        expected_version=user.bedtime_schedule_version,
    )
    if not scheduled and user.bedtime_next_trigger_at == next_timestamp:
        user.bedtime_next_trigger_at = None
        db.session.commit()
    logger.info('[Bedtime] リマインダーを送信し、次回分を%sしました: user_id=%s', '予約' if scheduled else '予約失敗', user.id)
    return jsonify({"success": True, "notification_sent": True, "next_scheduled": scheduled}), 200


def execute_alarm_penalty():
    return _wake_job(alarm_cycle.expire_challenge, allow_legacy_deadline=True)


def request_shame_generation():
    try:
        success = generate_and_send_shame(current_user)
        return jsonify({"success": success})
    except Exception as e:
        logger.exception(
            "[通知API] 予期しないエラーが発生しました: user_id=%s exception=%s",
            current_user.id, type(e).__name__
        )
        return jsonify({"success": False, "error": "通知処理に失敗しました"}), 500




"""LINE group registration and durable delivery. Never uses legacy groups."""
import hashlib
import base64
import hmac
import os
import secrets
import time
import uuid

import requests
import jwt
from flask import abort, flash, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from ..main import app, db, LineAccount, User, logger
from ..line_models import (LineDestination, UserLineDestination, LineDestinationCode,
                           LineEvent, ShameNotification, LineDelivery)


def now():
    return int(time.time())


def csrf():
    token = session.setdefault('line_csrf', secrets.token_urlsafe(32))
    if request.method == 'POST' and not hmac.compare_digest(
            request.form.get('csrf', ''), token):
        abort(400)
    return token


def page():
    token = csrf()
    rows = db.session.query(UserLineDestination, LineDestination).join(
        LineDestination, UserLineDestination.destination_id == LineDestination.id
    ).filter(UserLineDestination.user_id == current_user.id).all()
    deliveries = LineDelivery.query.join(UserLineDestination, LineDelivery.binding_id == UserLineDestination.id).filter(
        UserLineDestination.user_id == current_user.id).order_by(LineDelivery.id.desc()).limit(10).all()
    return render_template('line_destinations.html', user=current_user, rows=rows, deliveries=deliveries,
                           csrf=token, code=session.pop('line_destination_code', None))


@app.route('/line/destinations/code', methods=['POST'])
@login_required
def destination_code():
    csrf()
    account = LineAccount.query.filter_by(user_id=current_user.id).first()
    if not account or not account.line_user_id:
        flash('先に設定画面で個人LINEを連携してください。')
    else:
        code = secrets.token_urlsafe(18)
        record = db.session.get(LineDestinationCode, current_user.id)
        if record is None:
            record = LineDestinationCode(user_id=current_user.id)
            db.session.add(record)
        record.digest = hashlib.sha256(code.encode()).hexdigest()
        record.expires = now() + 600
        db.session.commit()
        session['line_destination_code'] = code
    return redirect(url_for('groups'))


@app.route('/line/destinations/<int:binding_id>/<action>', methods=['POST'])
@login_required
def edit_destination(binding_id, action):
    csrf()
    binding = UserLineDestination.query.filter_by(id=binding_id, user_id=current_user.id).first_or_404()
    if action not in ('disable', 'enable', 'unlink'):
        abort(404)
    # Enabling requires a new command in the LINE group: do not revive stale membership.
    if action == 'enable':
        flash('再度コードを発行し、LINEグループで登録してください。')
    else:
        binding.enabled = False
        binding.event_at = now() * 1000
        LineDelivery.query.filter_by(binding_id=binding.id, state='pending').update({'state': 'cancelled'})
        db.session.commit()
    return redirect(url_for('groups'))


def group_event(event):
    source = event.get('source') or {}
    if source.get('type') != 'group' or not source.get('groupId'):
        return
    event_id = event.get('webhookEventId')
    timestamp = event.get('timestamp')
    if not isinstance(event_id, str) or type(timestamp) is not int:
        return
    if db.session.get(LineEvent, event_id):
        return
    from ..services import send_line_reply
    reply = None
    try:
        db.session.add(LineEvent(id=event_id))
        db.session.flush()
        dest = LineDestination.query.filter_by(group_id=source['groupId']).first()
        if dest is None:
            dest = LineDestination(group_id=source['groupId'], event_at=0)
            db.session.add(dest)
            db.session.flush()
        if timestamp < dest.event_at:
            db.session.commit()
            return
        kind = event.get('type')
        if kind in ('join', 'leave'):
            dest.active = kind == 'join'
            dest.event_at = timestamp
            bindings = UserLineDestination.query.filter_by(destination_id=dest.id).all()
            for binding in bindings:
                if timestamp >= binding.event_at:
                    binding.enabled = False
                    binding.event_at = timestamp
                    LineDelivery.query.filter_by(binding_id=binding.id, state='pending').update({'state': 'cancelled'})
            if kind == 'join':
                reply = 'アプリの「LINE通知先」でコードを発行し、このグループに「通知先登録 <コード>」を送ってください。'
        elif kind == 'memberLeft':
            ids = [m.get('userId') for m in (event.get('left') or {}).get('members', [])]
            users = [a.user_id for a in LineAccount.query.filter(LineAccount.line_user_id.in_(ids)).all()]
            for binding in UserLineDestination.query.filter(
                    UserLineDestination.destination_id == dest.id,
                    UserLineDestination.user_id.in_(users)).all():
                if timestamp >= binding.event_at:
                    binding.enabled = False
                    binding.event_at = timestamp
                    LineDelivery.query.filter_by(binding_id=binding.id, state='pending').update({'state': 'cancelled'})
        elif kind == 'message':
            message = event.get('message') or {}
            parts = message.get('text', '').split() if message.get('type') == 'text' else []
            if len(parts) == 2 and parts[0] == '通知先登録':
                account = LineAccount.query.filter_by(line_user_id=source.get('userId')).first() if source.get('userId') else None
                code = LineDestinationCode.query.filter_by(digest=hashlib.sha256(parts[1].encode()).hexdigest()).first()
                if not account or not code or code.user_id != account.user_id or code.expires <= now() or not dest.active:
                    reply = '登録できません。本人のアプリで新しいコードを発行してください。'
                else:
                    binding = UserLineDestination.query.filter_by(user_id=account.user_id, destination_id=dest.id).first()
                    if binding is None or timestamp >= binding.event_at:
                        consumed = LineDestinationCode.query.filter_by(user_id=code.user_id, digest=code.digest).delete()
                        if consumed:
                            if binding is None:
                                binding = UserLineDestination(user_id=account.user_id, destination_id=dest.id)
                                db.session.add(binding)
                            binding.enabled = True
                            binding.event_at = timestamp
                            dest.event_at = timestamp
                            reply = '登録完了。この方が起床に失敗すると、このグループに架空の黒歴史を投稿します。'
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return
    if reply and event.get('replyToken'):
        send_line_reply(event['replyToken'], reply)
    if dest.active and reply and reply.startswith('登録完了'):
        try:
            response = requests.get(f'https://api.line.me/v2/bot/group/{dest.group_id}/summary',
                headers={'Authorization': 'Bearer ' + os.getenv('LINE_CHANNEL_ACCESS_TOKEN', '')}, timeout=10)
            if response.status_code == 200:
                dest.name = str(response.json().get('groupName') or 'LINEグループ')[:255]
                db.session.commit()
        except (requests.RequestException, ValueError):
            db.session.rollback()


def enqueue_failure(user, identity):
    bindings = db.session.query(UserLineDestination).join(
        LineDestination, UserLineDestination.destination_id == LineDestination.id
    ).filter(UserLineDestination.user_id == user.id, UserLineDestination.enabled.is_(True),
             LineDestination.active.is_(True)).all()
    if not bindings or ShameNotification.query.filter_by(identity=identity).first():
        return
    notification = ShameNotification(identity=identity, user_id=user.id)
    db.session.add(notification)
    db.session.flush()
    for binding in bindings:
        db.session.add(LineDelivery(notification_id=notification.id, binding_id=binding.id,
                                   retry_key=str(uuid.uuid4()), due=now(), created=now()))
    return notification.id


def schedule_notification(notification_id, delay_seconds=0):
    """Publish only after the outbox transaction commits; recovery covers failures."""
    from ..services import schedule_qstash
    scheduled = schedule_qstash('/webhook/line-deliveries', None, max(0, delay_seconds),
                                job_payload={'notification_id': notification_id})
    if not scheduled:
        logger.warning('[LINE group] ジョブ登録失敗、定期回収を待ちます: notification_id=%s', notification_id)
    return scheduled


def worker_authorized():
    token = os.getenv('LINE_WORKER_TOKEN', '')
    if not token or not hmac.compare_digest(request.headers.get('Authorization', ''), 'Bearer ' + token):
        return False
    signature = request.headers.get('Upstash-Signature', '')
    expected_url = os.getenv('APP_BASE_URL', '').rstrip('/') + '/webhook/line-deliveries'
    body_digest = base64.urlsafe_b64encode(hashlib.sha256(request.get_data()).digest()).decode().rstrip('=')
    for setting in ('QSTASH_CURRENT_SIGNING_KEY', 'QSTASH_NEXT_SIGNING_KEY'):
        key = os.getenv(setting)
        if not key:
            continue
        try:
            claims = jwt.decode(signature, key, algorithms=['HS256'], issuer='Upstash',
                                options={'require': ['exp', 'nbf', 'iss', 'sub', 'body']})
            if claims['sub'] == expected_url and hmac.compare_digest(str(claims['body']).rstrip('='), body_digest):
                return True
        except jwt.InvalidTokenError:
            pass
    return False


@app.route('/webhook/line-deliveries', methods=['POST'])
def delivery_worker():
    # Targeted event jobs and a less frequent recovery schedule share authentication.
    if not worker_authorized():
        abort(401)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        # Existing empty-body schedules remain compatible.
        if request.get_data():
            abort(400)
        payload = {}
    if 'notification_id' in payload:
        notification_id = payload['notification_id']
        if type(notification_id) is not int or not 0 < notification_id < 2**63:
            abort(400)
        process_notification(notification_id)
        return jsonify(success=True)
    due_ids = [r.notification_id for r in LineDelivery.query.filter_by(state='pending').filter(
        LineDelivery.due <= now()).limit(50).all()]
    for notification_id in set(due_ids):
        process_notification(notification_id)
    return jsonify(success=True)


def process_notification(notification_id):
    from ..services import generate_shame_text
    claimed = ShameNotification.query.filter_by(id=notification_id).filter(
        ShameNotification.lease_until < now()).update({'lease_until': now() + 600})
    db.session.commit()
    if not claimed:
        return
    try:
        notification = db.session.get(ShameNotification, notification_id)
        if not notification.text:
            user = db.session.get(User, notification.user_id)
            if not user:
                LineDelivery.query.filter_by(notification_id=notification_id, state='pending').update({'state': 'cancelled'})
                db.session.commit()
                return
            notification.text = generate_shame_text(user)
            db.session.commit()
        for delivery in LineDelivery.query.filter_by(notification_id=notification_id, state='pending').filter(LineDelivery.due <= now()).all():
            binding = db.session.get(UserLineDestination, delivery.binding_id)
            dest = db.session.get(LineDestination, binding.destination_id) if binding else None
            if not binding or not binding.enabled or not dest or not dest.active:
                delivery.state = 'cancelled'
            elif now() - delivery.created >= 3600 or delivery.attempts >= 5:
                delivery.state = 'failed'
                delivery.error = 'retry_limit'
            else:
                deliver(delivery, binding, dest, notification.text)
            db.session.commit()
    finally:
        db.session.rollback()
        ShameNotification.query.filter_by(id=notification_id).update({'lease_until': 0})
        db.session.commit()
    pending = LineDelivery.query.filter_by(notification_id=notification_id, state='pending').order_by(
        LineDelivery.due).first()
    if pending:
        delay = max(1, pending.due - now())
        # No DB read transaction should be held while publishing the retry job.
        db.session.rollback()
        schedule_notification(notification_id, delay)


def deliver(delivery, binding, dest, text):
    token = os.getenv('LINE_CHANNEL_ACCESS_TOKEN')
    account = LineAccount.query.filter_by(user_id=binding.user_id).first()
    delivery.attempts += 1
    delivery.due = now() + min(900, 60 * 2 ** delivery.attempts)
    db.session.commit()  # Persist retry identity and budget before any network request.
    if not token or not account or not account.line_user_id:
        delivery.state, delivery.error = 'failed', 'missing_configuration_or_account'
        return
    try:
        member = requests.get(f'https://api.line.me/v2/bot/group/{dest.group_id}/member/{account.line_user_id}',
                              headers={'Authorization': f'Bearer {token}'}, timeout=15)
        if member.status_code == 404:
            binding.enabled = False
            delivery.state, delivery.error = 'cancelled', 'membership_unavailable'
            return
        if member.status_code != 200:
            delivery.error = f'membership_http_{member.status_code}'
            if member.status_code in (400, 401, 403):
                delivery.state = 'failed'
            return
        # Recheck local revocation after the membership network call.
        db.session.expire_all()
        if not binding.enabled or not dest.active or delivery.state != 'pending':
            delivery.state = 'cancelled'
            return
        response = requests.post('https://api.line.me/v2/bot/message/push',
            headers={'Authorization': f'Bearer {token}', 'X-Line-Retry-Key': delivery.retry_key},
            json={'to': dest.group_id, 'messages': [{'type': 'text', 'text': text}]}, timeout=15)
        if response.status_code == 200 or (response.status_code == 409 and response.headers.get('x-line-accepted-request-id')):
            delivery.state, delivery.error = 'accepted', None
        else:
            delivery.error = f'push_http_{response.status_code}'
            if response.status_code not in (429, 500, 502, 503, 504):
                delivery.state = 'failed'
    except requests.RequestException:
        delivery.error = 'connection'
        logger.warning('[LINE group] 一時的な通信障害: delivery_id=%s', delivery.id)

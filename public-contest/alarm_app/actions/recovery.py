"""Recover an existing account through its linked LINE one-to-one chat."""
import hashlib
import hmac
import secrets
import time

from flask import abort, current_app, flash, make_response, redirect, render_template, request, session, url_for
from flask_login import logout_user
from sqlalchemy import exists
from werkzeug.security import generate_password_hash

from ..line_models import LineRecovery
from ..main import LineAccount, User, db
from ..services import send_line_reply
from .accounts import PASSWORD_FORM, PASSWORD_LENGTH_LABEL, valid_password_length

LIFETIME = 600
MAX_ATTEMPTS = 5


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def recovery_page():
    browser = session.setdefault('recovery_browser', secrets.token_urlsafe(32))
    csrf = session.setdefault('recovery_csrf', secrets.token_urlsafe(32))
    browser_digest = digest(browser)
    active = LineRecovery.query.filter_by(id=session.get('recovery_id'), browser_digest=browser_digest).first()
    now = int(time.time())
    code = None
    if request.method == 'POST':
        if not hmac.compare_digest(digest(request.form.get('csrf', '')), digest(csrf)):
            abort(400)
        action = request.form.get('action')
        if action == 'start':
            active, code = start_recovery(browser_digest, now)
        elif action in ('confirm', 'reset'):
            if not active or active.expires_at <= now:
                flash('復旧の期限が切れました。最初からやり直してください。')
            elif action == 'confirm':
                confirm_recovery(active, now)
            elif reset_password(active, browser_digest):
                logout_user()
                for key in ('recovery_browser', 'recovery_csrf', 'recovery_id'):
                    session.pop(key, None)
                flash('パスワードを再設定しました。新しいパスワードでログインしてください。', 'success')
                return redirect(url_for('login'))
            return redirect(url_for('line_recovery'))
        else:
            abort(400)
    if active and (active.expires_at <= now or active.state in ('used', 'cancelled')):
        active = None
    user = None
    if active and active.state == 'verified':
        user = User.query.filter_by(id=active.user_id, auth_version=active.auth_version).filter(
            linked_account(active)).first()
        if not user:
            active = None
    response = make_response(render_template('recovery.html', recovery=active, code=code, csrf=csrf, recovered=user,
                                             **PASSWORD_FORM))
    response.headers['Cache-Control'] = 'no-store'
    return response


def start_recovery(browser_digest, now):
    origin = hmac.new(current_app.secret_key.encode(), (request.remote_addr or '').encode(), 'sha256').hexdigest()
    # Cleanup also bounds retention. The write serializes issuance and rate checks on SQLite/libSQL.
    LineRecovery.query.filter(LineRecovery.expires_at < now - 86400).delete()
    recent = LineRecovery.query.filter(LineRecovery.expires_at > now)
    if recent.filter_by(browser_digest=browser_digest).count() >= 5 or recent.filter_by(origin_digest=origin).count() >= 60:
        db.session.rollback()
        abort(429)
    recent.filter_by(browser_digest=browser_digest).filter(LineRecovery.state != 'used').update({'state': 'cancelled'})
    code = secrets.token_urlsafe(16)
    recovery = LineRecovery(request_digest=digest(code), browser_digest=browser_digest,
                            origin_digest=origin, expires_at=now + LIFETIME)
    db.session.add(recovery)
    db.session.commit()
    session['recovery_id'] = recovery.id
    return recovery, code


def process_recovery_event(event):
    source, message = event.get('source'), event.get('message')
    if (event.get('type') != 'message' or not isinstance(source, dict) or source.get('type') != 'user'
            or not isinstance(message, dict) or message.get('type') != 'text'
            or not isinstance(message.get('text'), str)):
        return
    parts = message['text'].split()
    reply_token, line_user_id = event.get('replyToken'), source.get('userId')
    if len(parts) != 2 or parts[0] != '復旧' or not reply_token or not line_user_id:
        return
    account = LineAccount.query.filter_by(line_user_id=line_user_id).first()
    user = db.session.get(User, account.user_id) if account else None
    if user:
        confirmation = secrets.token_urlsafe(12)
        updated = LineRecovery.query.filter_by(request_digest=digest(parts[1]), state='issued').filter(
            LineRecovery.expires_at > int(time.time()),
            exists().where(LineAccount.user_id == user.id, LineAccount.line_user_id == line_user_id),
        ).update({'state': 'answered', 'confirmation_digest': digest(confirmation),
                  'user_id': user.id, 'line_user_id': line_user_id, 'auth_version': user.auth_version},
                 synchronize_session=False)
        db.session.commit()
        if updated:
            send_line_reply(reply_token, f'確認コード: {confirmation}\n復旧を開始した画面だけに入力し、他人に渡さないでください。')
            return
    send_line_reply(reply_token, '復旧を続けられません。すでに確認コードが届いている場合はそのコードを使い、それ以外はアプリから復旧をやり直してください。')


def linked_account(recovery):
    return exists().where(LineAccount.user_id == recovery.user_id, LineAccount.line_user_id == recovery.line_user_id)


def confirm_recovery(recovery, now):
    eligible = LineRecovery.query.filter_by(id=recovery.id, state='answered').filter(
        LineRecovery.expires_at > now, LineRecovery.attempts < MAX_ATTEMPTS)
    verified = eligible.filter_by(confirmation_digest=digest(request.form.get('confirmation', '').strip())).update(
        {'state': 'verified', 'confirmation_digest': None})
    if not verified:
        eligible.update({'attempts': LineRecovery.attempts + 1})
        flash('確認コードを使えません。コードを確認するか、最初からやり直してください。')
    db.session.commit()


def reset_password(recovery, browser_digest):
    password = request.form.get('password', '')
    if not valid_password_length(password) or password != request.form.get('password_confirmation'):
        flash(f'同じパスワードを2回入力してください。パスワードは{PASSWORD_LENGTH_LABEL}です。')
        return False
    if recovery.state != 'verified':
        return False
    password_hash = generate_password_hash(password, method='pbkdf2:sha256')
    # Claim this request first. All state changes roll back together if the account changed.
    claimed = LineRecovery.query.filter_by(id=recovery.id, browser_digest=browser_digest, state='verified').filter(
        LineRecovery.expires_at > int(time.time())).update({'state': 'used'})
    updated = claimed and User.query.filter_by(id=recovery.user_id, auth_version=recovery.auth_version).filter(
        linked_account(recovery)).update({'password': password_hash, 'auth_version': User.auth_version + 1},
                                         synchronize_session=False)
    if not updated:
        db.session.rollback()
        flash('復旧を続けられません。最初からやり直してください。')
        return False
    LineRecovery.query.filter_by(user_id=recovery.user_id).filter(LineRecovery.id != recovery.id).update({'state': 'cancelled'})
    LineAccount.query.filter_by(user_id=recovery.user_id).update({'link_code': None, 'link_code_expires_at': None})
    db.session.commit()
    return True

"""Account and profile actions used by the HTTP routes."""

import secrets
from datetime import datetime, timedelta

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash

from ..main import LineAccount, PushSubscription, User, db

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
PASSWORD_LENGTH_LABEL = f'{PASSWORD_MIN_LENGTH}〜{PASSWORD_MAX_LENGTH}文字'
PASSWORD_FORM = dict(password_min=PASSWORD_MIN_LENGTH, password_max=PASSWORD_MAX_LENGTH,
                     password_length_label=PASSWORD_LENGTH_LABEL)


def valid_password_length(password):
    # Match how HTML password fields measure minlength and maxlength.
    length = len(password.encode('utf-16-le')) // 2
    return PASSWORD_MIN_LENGTH <= length <= PASSWORD_MAX_LENGTH


def register_user():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password', '')
        if not valid_password_length(password):
            flash(f'パスワードは{PASSWORD_LENGTH_LABEL}で入力してください。')
            return redirect(url_for('signup'))
        if User.query.filter_by(username=username).first():
            flash('そのユーザー名は既に使用されています。')
            return redirect(url_for('signup'))

        new_user = User(
            username=username,
            password=generate_password_hash(password, method='pbkdf2:sha256'),
            age=request.form.get('age'),
            occupation=request.form.get('occupation'),
            gender=request.form.get('gender'),
            grace_period=int(request.form.get('grace_period', 3)),
            macrodroid_webhook_url=request.form.get('macrodroid_webhook_url')
        )
        db.session.add(new_user)
        db.session.commit()
        return redirect(url_for('login'))
    return render_template('signup.html', **PASSWORD_FORM)


def authenticate_user():
    if request.method == 'POST':
        user = User.query.filter_by(username=request.form.get('username')).first()
        if user and check_password_hash(user.password, request.form.get('password')):
            login_user(user, remember=True)
            return redirect(url_for('index'))
        flash('ユーザー名またはパスワードが正しくありません。')
    return render_template('login.html')


def sign_out_user():
    logout_user()
    return redirect(url_for('login'))


def update_profile_settings():
    if request.method == 'POST':
        grace_period = request.form.get('grace_period')
        if grace_period is not None:
            if grace_period not in ('1', '3', '5', '10'):
                abort(400)
            current_user.grace_period = int(grace_period)
        for field in ('age', 'occupation', 'gender', 'macrodroid_webhook_url'):
            if field in request.form:
                setattr(current_user, field, request.form[field])
        db.session.commit()
        return redirect(url_for('settings'))
    line_account = LineAccount.query.filter_by(user_id=current_user.id).first()
    push_registered = PushSubscription.query.filter_by(user_id=current_user.id).first() is not None
    return render_template(
        'settings.html', user=current_user, line_account=line_account,
        push_registered=push_registered,
    )


def issue_line_link_code():
    # Serialize issuance against password recovery and reject an invalidated session.
    if not User.query.filter_by(id=current_user.id, auth_version=current_user.auth_version).update(
            {User.auth_version: User.auth_version}, synchronize_session=False):
        db.session.rollback()
        abort(401)
    line_account = LineAccount.query.filter_by(user_id=current_user.id).first()
    if line_account is None:
        line_account = LineAccount(user_id=current_user.id)
        db.session.add(line_account)

    link_code = secrets.token_urlsafe(9)
    line_account.link_code = link_code
    line_account.link_code_expires_at = datetime.utcnow() + timedelta(minutes=10)
    db.session.commit()
    flash(f'LINE公式アカウントに「連携 {link_code}」と送信してください。このコードは10分間有効です。')
    return redirect(url_for('settings'))


"""HTTP routes and webhook handlers for the alarm application."""

import json
import os
from flask import jsonify, render_template, request, send_from_directory
from flask_login import current_user, login_required

from .main import app, db, PushSubscription

from .actions.accounts import (
    authenticate_user,
    issue_line_link_code,
    register_user,
    sign_out_user,
    update_profile_settings,
)
from .actions.dashboard import render_home_page, render_records_page
from .actions.recovery import recovery_page
from .actions.alarms import (
    clear_bedtime,
    configure_alarm,
    configure_bedtime,
    get_alarm_status,
    stop_alarm,
    toggle_line_notifications,
)
from .actions.groups import (
    create_user_group,
    join_group_with_invite_code,
    leave_user_group,
    regenerate_group_invite_code,
    remove_user_from_group,
    render_groups_page,
)
from .actions.webhooks import (
    execute_alarm_penalty,
    process_alarm_trigger_webhook,
    process_line_webhook,
    request_shame_generation,
    trigger_checkin_webhook,
    trigger_bedtime_webhook,
)


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(429)
@app.errorhandler(500)
def render_page_error(error):
    response = error.get_response()
    browser_paths = ('/', '/login', '/signup', '/login/recovery', '/settings', '/records', '/groups',
                     '/line/link-code', '/line/destinations/code')
    if (request.path.startswith(('/webhook/', '/push/', '/static/')) or
            not (request.path in browser_paths or request.path.startswith('/line/destinations/') or
                 (request.endpoint is None and request.method in ('GET', 'HEAD')))):
        return response
    messages = {
        400: ('操作を完了できませんでした', '画面を開き直して、もう一度お試しください。'),
        401: ('ログインが必要です', 'ログインしてから、もう一度お試しください。'),
        403: ('このページを開けません', 'アクセスできるページへ戻ってください。'),
        404: ('ページが見つかりません', 'URLを確認するか、ホームへ戻ってください。'),
        405: ('この操作は利用できません', '画面を開き直して、もう一度お試しください。'),
        429: ('操作の回数が上限に達しました', 'しばらく待ってから、もう一度お試しください。'),
        500: ('一時的なエラーが発生しました', '時間をおいて、もう一度お試しください。'),
    }
    title, message = messages[error.code]
    if request.path == '/login/recovery':
        back = ('line_recovery', '復旧画面へ戻る')
    elif error.code == 401:
        back = ('login', 'ログイン画面へ戻る')
    else:
        back = ('index', 'ホームへ戻る')
    response.set_data(render_template('error.html', error_title=title, message=message, back=back))
    response.headers['Cache-Control'] = 'no-store'
    return response

@app.route('/service-worker.js')
def service_worker():
    response = send_from_directory(app.static_folder, 'service-worker.js')
    response.headers['Service-Worker-Allowed'] = '/'
    response.headers['Cache-Control'] = 'no-cache'
    return response

@app.route('/push/vapid-public-key')
@login_required
def push_vapid_public_key():
    key = os.getenv('VAPID_PUBLIC_KEY')
    if not key:
        return jsonify({"error": "Push is not configured"}), 503
    return jsonify({"public_key": key})

@app.route('/push/subscribe', methods=['POST'])
@login_required
def push_subscribe():
    payload = request.get_json(silent=True) or {}
    endpoint = payload.get('endpoint')
    if not isinstance(endpoint, str) or not endpoint.startswith('https://') or not isinstance(payload.get('keys'), dict):
        return jsonify({"error": "Invalid subscription"}), 400
    record = PushSubscription.query.filter_by(endpoint=endpoint).first()
    if not record:
        record = PushSubscription(user_id=current_user.id, endpoint=endpoint, subscription_json=json.dumps(payload))
        db.session.add(record)
    else:
        # A browser push endpoint belongs to the browser profile, so allow the
        # currently authenticated account to take over its existing endpoint.
        record.user_id = current_user.id
        record.subscription_json = json.dumps(payload)
    db.session.commit()
    return jsonify({"success": True})

@app.route('/push/unsubscribe', methods=['POST'])
@login_required
def push_unsubscribe():
    payload = request.get_json(silent=True) or {}
    endpoint = payload.get('endpoint')
    if endpoint:
        PushSubscription.query.filter_by(user_id=current_user.id, endpoint=endpoint).delete()
        db.session.commit()
    return jsonify({"success": True})
@app.route('/')
@login_required
def index():
    return render_home_page()

@app.route('/records')
@login_required
def records():
    return render_records_page()

@app.route('/signup', methods=['GET', 'POST'])
def signup():
    return register_user()

@app.route('/login', methods=['GET', 'POST'])
def login():
    return authenticate_user()


@app.route('/login/recovery', methods=['GET', 'POST'])
def line_recovery():
    return recovery_page()

@app.route('/logout')
@login_required
def logout():
    return sign_out_user()

@app.route('/settings', methods=['GET', 'POST'])
@login_required
def settings():
    return update_profile_settings()

@app.route('/line/link-code', methods=['POST'])
@login_required
def create_line_link_code():
    return issue_line_link_code()

@app.route('/groups', methods=['GET'])
@login_required
def groups():
    from .actions.line_notifications import page
    return page()

@app.route('/groups/create', methods=['POST'])
@login_required
def create_group():
    return jsonify(error='旧機能は廃止されました。LINE通知先画面をご利用ください。'), 410

@app.route('/groups/join', methods=['POST'])
@login_required
def join_group():
    return jsonify(error='旧機能は廃止されました。LINE通知先画面をご利用ください。'), 410

@app.route('/groups/<int:group_id>/invite-code/rotate', methods=['POST'])
@login_required
def rotate_group_invite_code(group_id):
    return jsonify(error='旧機能は廃止されました。LINE通知先画面をご利用ください。'), 410

@app.route('/groups/<int:group_id>/members/<int:member_id>/remove', methods=['POST'])
@login_required
def remove_group_member(group_id, member_id):
    return jsonify(error='旧機能は廃止されました。LINE通知先画面をご利用ください。'), 410

@app.route('/groups/leave/<int:group_id>', methods=['POST'])
@login_required
def leave_group(group_id):
    return jsonify(error='旧機能は廃止されました。LINE通知先画面をご利用ください。'), 410

@app.route('/set', methods=['POST'])
@login_required
def set_alarm():
    return configure_alarm()

@app.route('/reset', methods=['POST'])
@login_required
def reset_alarm():
    return stop_alarm()

@app.route('/alarm/status', methods=['GET'])
@login_required
def alarm_status():
    return get_alarm_status()

@app.route('/set_bedtime', methods=['POST'])
@login_required
def set_bedtime():
    return configure_bedtime()

@app.route('/reset_bedtime', methods=['POST'])
@login_required
def reset_bedtime():
    return clear_bedtime()

@app.route('/toggle_line', methods=['POST'])
@login_required
def toggle_line():
    return jsonify(error='旧機能は廃止されました。LINE通知先画面をご利用ください。'), 410

@app.route('/webhook/line', methods=['POST'])
def webhook_line():
    return process_line_webhook()

@app.route('/webhook/trigger_alarm', methods=['POST'])
def webhook_trigger_alarm():
    return process_alarm_trigger_webhook()

@app.route('/webhook/execute_penalty', methods=['POST'])
def webhook_execute_penalty():
    return execute_alarm_penalty()

@app.route('/webhook/trigger_checkin', methods=['POST'])
def webhook_trigger_checkin():
    return trigger_checkin_webhook()

@app.route('/webhook/trigger_bedtime', methods=['POST'])
def webhook_trigger_bedtime():
    return trigger_bedtime_webhook()

@app.route('/generate_shame', methods=['POST'])
@login_required
def generate_shame():
    return jsonify(error='旧機能は廃止されました。LINE通知先画面をご利用ください。'), 410


from .actions import line_notifications  # register destination and worker routes

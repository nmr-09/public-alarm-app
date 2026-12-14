"""Alarm and notification preference actions."""

import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import jsonify, redirect, request, url_for
from flask_login import current_user

from ..main import db, logger, NidoneeruState
from ..nidoneeru import describe_growth
from ..services import schedule_qstash
from . import alarm_cycle
from .records import get_today_result

TOKYO = ZoneInfo('Asia/Tokyo')


def _schedule_next_bedtime_notification(user):
    if not user.bedtime_time or not user.is_bedtime_active:
        user.bedtime_next_trigger_at = None
        db.session.commit()
        return False
    try:
        hour, minute = map(int, user.bedtime_time.split(':'))
        now = datetime.now(TOKYO)
        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
    except (TypeError, ValueError):
        logger.warning('[Bedtime] 時刻が不正なため通知予約を作成できません: user_id=%s', user.id)
        user.bedtime_next_trigger_at = None
        db.session.commit()
        return False

    target_timestamp = int(target.timestamp())
    user.bedtime_schedule_version = (user.bedtime_schedule_version or 0) + 1
    user.bedtime_next_trigger_at = target_timestamp
    db.session.commit()
    scheduled = schedule_qstash(
        '/webhook/trigger_bedtime', user.id,
        max(1, target_timestamp - int(time.time())),
        expected_timestamp=target_timestamp,
        expected_version=user.bedtime_schedule_version,
    )
    if not scheduled and user.bedtime_next_trigger_at == target_timestamp:
        user.bedtime_next_trigger_at = None
        db.session.commit()
    return scheduled

def configure_alarm():
    toggle = request.form.get('toggle_alarm')
    if request.form.get('disable_alarm') or (toggle and current_user.is_alarm_active):
        result, status = alarm_cycle.cancel_alarm(current_user)
        return jsonify(result), status

    enable = request.form.get('enable_alarm') or toggle
    save_time = request.form.get('save_time')
    if enable and current_user.is_alarm_active and not alarm_cycle.needs_reschedule(current_user):
        return jsonify({'success': True, 'is_active': True, 'alarm_time': current_user.alarm_time})

    alarm_time = current_user.alarm_time if enable else request.form.get('alarm_time')
    hours_later = request.form.get('hours_later')
    delay_minutes = request.form.get('delay_minutes')
    now = datetime.now(TOKYO)
    try:
        if hours_later or delay_minutes:
            delay = int(float(hours_later or delay_minutes) * (3600 if hours_later else 60))
            if delay <= 0:
                raise ValueError
            target = int(now.timestamp()) + delay
            alarm_time = alarm_time or f"{delay // 3600}h after"
        elif alarm_time:
            hour, minute = map(int, alarm_time.split(':'))
            target_time = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target_time <= now:
                target_time += timedelta(days=1)
            target = int(target_time.timestamp())
            alarm_time = target_time.strftime('%H:%M')
        elif enable or save_time:
            return jsonify({'success': False, 'error': 'alarm_time_required'}), 400
        else:
            return redirect(url_for('index'))
    except (ValueError, OverflowError):
        return jsonify({'success': False, 'error': 'invalid_alarm_time'}), 400

    if save_time and not current_user.is_alarm_active:
        result, status = alarm_cycle.save_alarm_time(current_user, alarm_time)
        return jsonify(result), status
    result, status = alarm_cycle.reserve_alarm(current_user, alarm_time, target)
    if save_time and result.get('error') == 'alarm_reservation_failed':
        # The desired time was saved even though it could not be activated.
        return jsonify({'success': True, 'alarm_time': result['alarm_time'],
                        'is_active': False, 'reservation_failed': True,
                        'reservation_failure': result['reservation_failure']})
    return jsonify(result), status


def stop_alarm():
    raw_version = request.form.get('expected_version')
    try:
        version = int(raw_version) if raw_version else None
    except ValueError:
        return jsonify({'success': False, 'stale': True}), 409
    result, status = alarm_cycle.submit_answer(current_user, version, request.form.get('expected_phase'))
    if status == 200 and request.mimetype != 'application/x-www-form-urlencoded':
        return redirect(url_for('index'))
    return jsonify(result), status


def get_alarm_status():
    return jsonify({
        "is_active": current_user.is_alarm_active,
        "alarm_time": current_user.alarm_time,
        "alarm_started_at": current_user.alarm_started_at,
        "alarm_deadline_at": current_user.alarm_deadline_at,
        "alarm_phase": current_user.alarm_phase,
        "alarm_schedule_version": current_user.alarm_schedule_version,
        "needs_reschedule": alarm_cycle.needs_reschedule(current_user),
        "checkin_deadline_at": current_user.checkin_deadline_at,
        "today_result": get_today_result(current_user.id),
        "nidoneeru": describe_growth(db.session.get(NidoneeruState, current_user.id)),
        "server_now": int(time.time())
    })


def configure_bedtime():
    if request.form.get('toggle_bedtime'):
        current_user.is_bedtime_active = not current_user.is_bedtime_active
        if current_user.is_bedtime_active:
            scheduled = _schedule_next_bedtime_notification(current_user)
        else:
            current_user.bedtime_schedule_version = (current_user.bedtime_schedule_version or 0) + 1
            current_user.bedtime_next_trigger_at = None
            db.session.commit()
            scheduled = False
        return jsonify({"success": True, "is_active": current_user.is_bedtime_active, "notification_scheduled": scheduled})
    bedtime_time = request.form.get('bedtime_time')
    if bedtime_time:
        current_user.bedtime_time = bedtime_time
        current_user.is_bedtime_active = True
        db.session.commit()
        scheduled = _schedule_next_bedtime_notification(current_user)
        return jsonify({"success": True, "bedtime_time": bedtime_time, "notification_scheduled": scheduled})
    return redirect(url_for('index'))


def clear_bedtime():
    current_user.bedtime_time = None
    current_user.is_bedtime_active = False
    current_user.bedtime_schedule_version = (current_user.bedtime_schedule_version or 0) + 1
    current_user.bedtime_next_trigger_at = None
    db.session.commit()
    return jsonify({"success": True}) if request.headers.get('Content-Type') == 'application/x-www-form-urlencoded' else redirect(url_for('index'))


def toggle_line_notifications():
    current_user.send_line_enabled = not current_user.send_line_enabled
    logger.info("[LINE設定] 通知設定を変更しました: user_id=%s enabled=%s", current_user.id, current_user.send_line_enabled)
    db.session.commit()
    return redirect(url_for('groups'))

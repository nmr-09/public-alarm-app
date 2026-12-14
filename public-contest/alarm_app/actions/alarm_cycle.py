"""State transitions for one wake-up alarm, including its second check-in."""

import secrets
import time

from ..main import NidoneeruState, User, db, logger
from ..nidoneeru import describe_growth
from ..services import generate_and_send_shame, schedule_qstash, send_web_push, trigger_device_alarm
from .records import EXPERIENCE_PER_SUCCESS, save_daily_result

SCHEDULED = 'scheduled'
INITIAL = 'initial'
CHECKIN_PENDING = 'checkin_pending'
CHECKIN = 'checkin'
CHALLENGES = (INITIAL, CHECKIN)
CHECKIN_DELAY = 180
DEVICE_LEAD = 60

IDLE = dict(
    is_alarm_active=False, alarm_schedule_version=None, alarm_phase=None,
    alarm_started_at=None, alarm_deadline_at=None, alarm_penalty_scheduled=False,
    checkin_started_at=None, checkin_deadline_at=None,
)


def _transition(user, **changes):
    """Only the request that still sees this alarm and phase can advance it."""
    updated = User.query.filter_by(
        id=user.id, alarm_schedule_version=user.alarm_schedule_version,
        is_alarm_active=user.is_alarm_active, alarm_phase=user.alarm_phase,
    ).update(changes, synchronize_session=False)
    if not updated:
        db.session.rollback()
    return bool(updated)


def _retire_if_current(user_id, version, phase):
    user = db.session.get(User, user_id, populate_existing=True)
    if user.alarm_schedule_version == version and user.alarm_phase == phase:
        if _transition(user, **IDLE):
            db.session.commit()
            return True
    return False


def cancel_alarm(user):
    if not _transition(user, **IDLE):
        return {'success': False}, 409
    db.session.commit()
    return {'success': True, 'is_active': False}, 200


def save_alarm_time(user, alarm_time):
    if not _transition(user, **IDLE, alarm_time=alarm_time):
        return {'success': False}, 409
    db.session.commit()
    return {'success': True, 'alarm_time': alarm_time, 'is_active': False}, 200


def reserve_alarm(user, alarm_time, target):
    user_id = user.id
    # Fits exactly in a JavaScript number and also distinguishes identical times.
    version = secrets.randbits(52) + 1
    changes = dict(IDLE, is_alarm_active=True, alarm_time=alarm_time,
                   alarm_schedule_version=version, alarm_phase=SCHEDULED,
                   alarm_started_at=target)
    if not _transition(user, **changes):
        return {'success': False}, 409
    db.session.commit()

    now = int(time.time())
    failure = {}
    scheduled = schedule_qstash(
        '/webhook/trigger_alarm', user_id, max(1, target - now - DEVICE_LEAD),
        expected_timestamp=target, expected_version=version, failure=failure,
    )
    if not scheduled:
        if _retire_if_current(user_id, version, SCHEDULED):
            return {'success': False, 'alarm_time': alarm_time, 'is_active': False,
                    'error': 'alarm_reservation_failed', 'reservation_failure': failure}, 503
        # An accepted delivery can advance the alarm before the publish call returns.
        user = db.session.get(User, user_id, populate_existing=True)
        if user.alarm_schedule_version != version or not user.is_alarm_active:
            return {'success': False}, 409
    return {'success': True, 'alarm_time': alarm_time, 'is_active': True,
            'delay_seconds': max(0, target - now)}, 200


def needs_reschedule(user):
    return (user.is_alarm_active and user.alarm_schedule_version is None
            and user.alarm_phase not in CHALLENGES)


def _queue_penalty(user, version, phase, started_at, deadline):
    # A repeat delivery can recover a failed enqueue, without repeating the alert.
    user_id = user.id
    user = db.session.get(User, user_id, populate_existing=True)
    if (user.alarm_schedule_version != version or user.alarm_phase != phase
            or user.alarm_penalty_scheduled):
        return True
    db.session.rollback()  # Release the read transaction during the network call.
    if not schedule_qstash(
        '/webhook/execute_penalty', user_id, max(1, deadline - int(time.time())),
        expected_deadline=deadline, expected_timestamp=started_at, expected_version=version,
    ):
        return False
    user = db.session.get(User, user_id, populate_existing=True)
    if (user.alarm_schedule_version == version and user.alarm_phase == phase
            and not user.alarm_penalty_scheduled
            and _transition(user, alarm_penalty_scheduled=True)):
        db.session.commit()
    return True


def _start_challenge(user, phase, started_at):
    if phase == INITIAL:
        device_url = user.macrodroid_webhook_url
    user_id = user.id
    version = user.alarm_schedule_version
    deadline = started_at + max(1, user.grace_period * 60)
    changes = dict(alarm_phase=phase, alarm_started_at=started_at, alarm_deadline_at=deadline,
                   alarm_penalty_scheduled=False)
    if phase == CHECKIN:
        changes['checkin_deadline_at'] = deadline
    if not _transition(user, **changes):
        # The winning callback is responsible for the first enqueue attempt.
        return {'success': True}, 200
    db.session.commit()

    user = db.session.get(User, user_id, populate_existing=True)
    if user.alarm_schedule_version != version or user.alarm_phase != phase:
        return {'success': True}, 200
    db.session.rollback()
    if phase == INITIAL:
        trigger_device_alarm(user_id, device_url)
    else:
        send_web_push(user, '起床チェックイン', '問題に回答してチェックインを完了してください。', '/')
    return _challenge_response(user, version, phase, started_at, deadline)


def _challenge_response(user, version, phase, started_at, deadline):
    if not _queue_penalty(user, version, phase, started_at, deadline):
        return {'success': False, 'error': 'Could not schedule the deadline job'}, 503
    return {'success': True, 'alarm_started_at': started_at, 'alarm_deadline_at': deadline}, 200


def begin_initial(user, version, target):
    if user.alarm_phase == INITIAL:
        return _challenge_response(user, version, INITIAL, user.alarm_started_at, user.alarm_deadline_at)
    if user.alarm_phase != SCHEDULED or target != user.alarm_started_at:
        return {'success': True}, 200
    now = int(time.time())
    if now < target - DEVICE_LEAD:
        return {'success': False, 'error': 'Wake-up job arrived early'}, 503
    return _start_challenge(user, INITIAL, max(now, target))


def begin_checkin(user, version, target):
    if user.checkin_started_at is None or target != user.checkin_started_at + CHECKIN_DELAY:
        return {'success': True}, 200
    if user.alarm_phase == CHECKIN:
        return _challenge_response(user, version, CHECKIN, user.alarm_started_at, user.alarm_deadline_at)
    if user.alarm_phase != CHECKIN_PENDING:
        return {'success': True}, 200
    now = int(time.time())
    if now < target:
        return {'success': False, 'error': 'Check-in job arrived early'}, 503
    return _start_challenge(user, CHECKIN, now)


def submit_answer(user, version, phase):
    current_phase = user.alarm_phase
    if (not user.is_alarm_active or current_phase not in CHALLENGES
            or user.alarm_schedule_version != version
            or (phase != current_phase and not (version is None and phase is None))
            or user.alarm_started_at is None or user.alarm_deadline_at is None):
        return {'success': False, 'stale': True}, 409
    now = int(time.time())
    if now < user.alarm_started_at:
        return {'success': False, 'not_started': True}, 409
    if now >= user.alarm_deadline_at:
        return {'success': False, 'expired': True}, 409

    user_id = user.id
    if current_phase == CHECKIN:
        if not _transition(user, **IDLE):
            return {'success': False, 'stale': True}, 409
        before = describe_growth(db.session.get(NidoneeruState, user_id))
        awarded = save_daily_result(user_id, 'success')
        db.session.flush()
        growth = describe_growth(db.session.get(NidoneeruState, user_id))
        db.session.commit()
        return {
            'success': True, 'completed': True, 'nidoneeru': growth,
            'experience_gained': EXPERIENCE_PER_SUCCESS if awarded else 0,
            'leveled_up': growth['level'] > before['level'],
            'evolved': growth['stage'] > before['stage'],
        }, 200

    # A legacy challenge already in progress can complete and acquire a new ID.
    version = version or (secrets.randbits(52) + 1)
    if not _transition(user, alarm_phase=CHECKIN_PENDING, alarm_schedule_version=version,
                       alarm_started_at=None, alarm_deadline_at=None, alarm_penalty_scheduled=False,
                       checkin_started_at=now, checkin_deadline_at=None):
        return {'success': False, 'stale': True}, 409
    db.session.commit()
    target = now + CHECKIN_DELAY
    scheduled = schedule_qstash(
        '/webhook/trigger_checkin', user_id, max(1, target - int(time.time())),
        expected_timestamp=target, expected_version=version,
    )
    if not scheduled:
        logger.error('[Check-in] 予約できませんでした: user_id=%s', user_id)
        _retire_if_current(user_id, version, CHECKIN_PENDING)
    return {'success': True, 'checkin_scheduled': scheduled}, 200


def expire_challenge(user, version, started_at, deadline):
    if (user.alarm_phase not in CHALLENGES or deadline != user.alarm_deadline_at
            or not isinstance(deadline, int)
            or (version is not None and started_at != user.alarm_started_at)):
        return {'success': True}, 200
    if int(time.time()) < deadline:
        return {'success': False, 'error': 'Deadline job arrived early'}, 503
    user_id = user.id
    if not _transition(user, **IDLE):
        return {'success': True}, 200
    save_daily_result(user_id, 'failure')
    from .line_notifications import enqueue_failure, schedule_notification
    notification_id = enqueue_failure(user, f'{user_id}:{version}:{started_at}:{deadline}')
    db.session.commit()
    if notification_id is not None:
        schedule_notification(notification_id)
    return {'success': True}, 200

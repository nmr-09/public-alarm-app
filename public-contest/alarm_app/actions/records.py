"""Daily alarm result persistence."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ..main import AlarmDailyRecord, NidoneeruState, db

EXPERIENCE_PER_SUCCESS = 10
EXPERIENCE_PER_LEVEL = 100
ONE_DAY = timedelta(days=1)
WEEKDAYS = '月火水木金土日'


def get_today_result(user_id):
    today = datetime.now(ZoneInfo('Asia/Tokyo')).date().isoformat()
    record = AlarmDailyRecord.query.filter_by(user_id=user_id, record_date=today).first()
    return record.result if record else None


def get_wake_history(user_id, today):
    """Return all recorded results in date order, including earlier months."""
    rows = db.session.query(AlarmDailyRecord.record_date, AlarmDailyRecord.result).filter(
        AlarmDailyRecord.user_id == user_id,
        AlarmDailyRecord.record_date <= today.isoformat(),
    ).order_by(AlarmDailyRecord.record_date)
    return dict(rows)


def summarize_streaks(results, today):
    today_result = results.get(today.isoformat())
    streak_end = today - ONE_DAY if today_result is None else today
    previous_success = None
    run = longest = 0
    # History is chronological. A gap in successful dates ends the streak.
    for iso_day, result in results.items():
        if result != 'success':
            continue
        day = date.fromisoformat(iso_day)
        run = run + 1 if previous_success == day - ONE_DAY else 1
        longest = max(longest, run)
        previous_success = day
    current = run if previous_success == streak_end else 0

    recent_days = []
    for offset in range(6, -1, -1):
        day = today - offset * ONE_DAY
        result = results.get(day.isoformat())
        recent_days.append({
            'date': day.isoformat(),
            'label': f'{day.month}/{day.day}',
            'weekday': WEEKDAYS[day.weekday()],
            'result': result,
            'today': day == today,
            'in_streak': result == 'success' and 0 <= (streak_end - day).days < current,
        })
    return dict(current=current, longest=longest, today_result=today_result, recent_days=recent_days)


def save_daily_result(user_id, result):
    """Stage one final result per Tokyo calendar day in the caller's transaction."""
    record_date = datetime.now(ZoneInfo('Asia/Tokyo')).date().isoformat()
    record = AlarmDailyRecord.query.filter_by(user_id=user_id, record_date=record_date).first()
    if record is not None:
        # A day's settled result is immutable; retries must not award twice.
        return False

    db.session.add(AlarmDailyRecord(user_id=user_id, record_date=record_date, result=result))
    if result == 'success':
        state = db.session.get(NidoneeruState, user_id)
        if state is None:
            state = NidoneeruState(user_id=user_id, level=1, experience=0)
            db.session.add(state)
        state.experience += EXPERIENCE_PER_SUCCESS
        while state.experience >= EXPERIENCE_PER_LEVEL:
            state.experience -= EXPERIENCE_PER_LEVEL
            state.level += 1
    return True

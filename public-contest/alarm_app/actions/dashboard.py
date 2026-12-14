"""View data for the home and wake-up history pages."""

from calendar import monthrange
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import render_template
from flask_login import current_user

from ..main import NidoneeruState, db
from ..nidoneeru import describe_growth
from .records import get_today_result, get_wake_history, summarize_streaks


def render_home_page():
    from ..line_models import LineDestination, UserLineDestination
    line_ready = db.session.query(UserLineDestination).join(LineDestination,
        UserLineDestination.destination_id == LineDestination.id).filter(
        UserLineDestination.user_id == current_user.id, UserLineDestination.enabled.is_(True),
        LineDestination.active.is_(True)).first() is not None
    return render_template(
        'index.html', user=current_user, line_ready=line_ready,
        growth=describe_growth(db.session.get(NidoneeruState, current_user.id)),
        today_result=get_today_result(current_user.id),
    )


def render_records_page():
    today = datetime.now(ZoneInfo('Asia/Tokyo')).date()
    first = today.replace(day=1)
    month_length = monthrange(today.year, today.month)[1]
    results = get_wake_history(current_user.id, today)
    days = [None] * first.weekday()
    for day in range(1, month_length + 1):
        record_date = first.replace(day=day).isoformat()
        days.append(dict(day=day, result=results.get(record_date), future=day > today.day))
    days.extend([None] * (-len(days) % 7))
    return render_template(
        'records.html', user=current_user, days=days,
        month_label=f'{today.year}年{today.month}月',
        streak=summarize_streaks(results, today),
        growth=describe_growth(db.session.get(NidoneeruState, current_user.id)),
    )

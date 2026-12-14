/** Present the current alarm and the latest result on the home page. */

import { hasSavedAlarmTime, state } from './state.js';

const tokyoClock = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Tokyo', hourCycle: 'h23', hour: '2-digit', minute: '2-digit'
});
const badgeLabels = {
    initial: '起床確認中',
    checkin_pending: '二度寝確認待ち',
    checkin: '二度寝確認中',
    expired: '通知処理中',
    reschedule: '再設定が必要'
};

export function updateHomeAlarmView(phase = null) {
    const hasTime = state.alarmTarget !== '未設定';
    const alarmSwitch = document.getElementById('alarm-toggle-btn');
    const day = document.getElementById('alarm-day');
    const badge = document.getElementById('alarm-badge');

    document.getElementById('alarm-time-display').textContent = hasTime ? state.alarmTarget : '–:–';
    document.getElementById('alarm-edit-label').textContent = hasTime ? '時刻を変更' : '時刻を設定';
    alarmSwitch.setAttribute('aria-checked', String(state.isAlarmOn));
    document.getElementById('alarm-switch-state').textContent = state.isAlarmOn ? 'オン' : 'オフ';
    updateAlarmSwitchAvailability();
    badge.textContent = badgeLabels[phase] || (state.isAlarmOn ? '設定済み' : hasTime ? 'オフ' : '未設定');

    day.hidden = Boolean(phase) || !state.isAlarmOn || !hasSavedAlarmTime();
    if (!day.hidden) {
        const now = tokyoClock.format(Date.now() + state.serverClockOffsetMs);
        const isTomorrow = state.alarmTarget <= now;
        day.textContent = isTomorrow
            ? (state.alarmTarget < '12:00' ? '明日の朝' : '明日')
            : (state.alarmTarget < '12:00' ? '今日の朝' : '今日');
    } else if (phase === 'reschedule') {
        day.textContent = '時刻を変更から、起床時刻を設定し直してください';
        day.hidden = false;
    } else if (phase === 'checkin_pending') {
        day.textContent = '起床確認の3分後にお知らせします';
        day.hidden = false;
    }
}

export function updateAlarmSwitchAvailability() {
    const alarmSwitch = document.getElementById('alarm-toggle-btn');
    alarmSwitch.disabled = state.expiredAlarmDeadlineMs !== null
        || alarmSwitch.hasAttribute('aria-busy')
        || (!state.isAlarmOn && !hasSavedAlarmTime());
}

export function updateTodayResult(result) {
    const container = document.getElementById('today-result');
    if (container.dataset.result === (result || '')) return;
    container.dataset.result = result || '';
    document.getElementById('today-result-icon').textContent = result === 'success' ? '✓' : result === 'failure' ? '×' : '·';
    document.getElementById('today-result-label').textContent = result === 'success' ? '起床確認 完了'
        : result === 'failure' ? '起床確認 期限切れ' : 'まだ記録はありません';
}

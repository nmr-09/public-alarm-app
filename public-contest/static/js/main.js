/** Initialize the home page's JavaScript features. */

import { initializeAlarmChallenge } from './alarm-challenge.js';
import { initializeAlarmClock } from './alarm-clock.js';
import { initializeAlarmControls, showAlarmMessage, showReservationFailure } from './alarm-controls.js';
import { initializeAlarmSync } from './alarm-sync.js';
import { hideBottomSheet } from './alarm-ui.js';
import { updateHomeAlarmView } from './home-alarm-view.js';
import { state, stopAlarmSound } from './state.js';
import { initializeTimePicker, postTimeSetting } from './time-picker.js';

function updateLocalAlarm(isActive, time) {
    state.isAlarmOn = isActive;
    window.isAlarmActive = isActive;
    state.alarmTarget = time;
    state.currentAlarmDeadlineMs = null;
    state.currentAlarmChallenge = null;
    state.expiredAlarmDeadlineMs = null;
    clearInterval(state.countdownInterval);
    state.countdownInterval = null;
    stopAlarmSound();
    hideBottomSheet();
    updateHomeAlarmView();
}

async function changeAlarmSettings(fields) {
    state.alarmSettingsSaving = true;
    state.alarmStatusRevision += 1;
    try {
        const result = await postTimeSetting('/set', fields);
        updateLocalAlarm(result.is_active, result.alarm_time || state.alarmTarget);
        return result;
    } finally {
        state.alarmSettingsSaving = false;
    }
}

initializeTimePicker({
    buttonId: 'alarm-time-picker-btn',
    title: 'アラーム時刻を設定',
    currentTime: () => state.alarmTarget,
    async save(time) {
        showAlarmMessage('');
        const result = await changeAlarmSettings({ alarm_time: time, save_time: 1 });
        if (result.reservation_failed) {
            showReservationFailure(result.reservation_failure);
        } else if (!result.is_active) {
            showAlarmMessage('時刻を保存しました。鳴らすには起床アラームをオンにしてください。');
        }
    }
});
initializeAlarmControls(changeAlarmSettings);
initializeAlarmClock();
initializeAlarmChallenge(initializeAlarmSync());
updateHomeAlarmView();

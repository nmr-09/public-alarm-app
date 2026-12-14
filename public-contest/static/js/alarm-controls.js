/** Alarm on/off switch on the home page. */

import { updateAlarmSwitchAvailability } from './home-alarm-view.js';
import { elements, state } from './state.js';

export function showAlarmMessage(message) {
    const error = document.getElementById('alarm-control-error');
    error.textContent = message;
    error.hidden = !message;
}

export function showReservationFailure(details) {
    const causes = {
        missing_configuration: 'サーバーに予約サービスの設定がありません。',
        authentication: '予約サービスの認証に失敗しました。',
        rate_limit: '予約サービスの利用上限に達しました。',
        request_rejected: '予約サービスがリクエストを拒否しました。',
        unavailable: '予約サービスで障害が発生しました。',
        connection: '予約サービスに接続できませんでした。'
    };
    const reason = causes[details?.category] || 'アラームを予約できませんでした。';
    const status = details?.status ? `（HTTP ${details.status}）` : '';
    showAlarmMessage(`${reason}${status} 時刻は保存済みです。`);
}

export function initializeAlarmControls(changeAlarmSettings) {
    const button = elements.alarmToggleBtn;
    button.addEventListener('click', async () => {
        const turningOn = !state.isAlarmOn;
        button.disabled = true;
        button.setAttribute('aria-busy', 'true');
        showAlarmMessage('');
        try {
            await changeAlarmSettings(turningOn ? { enable_alarm: 1 } : { disable_alarm: 1 });
        } catch (error) {
            if (error.code === 'alarm_reservation_failed') {
                showReservationFailure(error.reservationFailure);
            } else {
                const action = turningOn ? 'オン' : 'オフ';
                showAlarmMessage(`アラームを${action}にできませんでした。もう一度お試しください。`);
            }
        } finally {
            button.removeAttribute('aria-busy');
            updateAlarmSwitchAvailability();
        }
    });
}

import { initializePushNotifications } from './push-notifications.js';
import { initializeTheme } from './theme.js';
import { initializeTimePicker, postTimeSetting } from './time-picker.js';

const toggle = document.getElementById('bedtime-toggle-btn');
const display = document.getElementById('bedtime-time-display');
const message = document.getElementById('bedtime-control-error');
let bedtime = window.bedtimeTime;

function updateBedtime(active, deliveryScheduled) {
    toggle.setAttribute('aria-checked', String(active));
    display.textContent = bedtime || '未設定';
    message.textContent = 'バックグラウンド通知を予約できませんでした。';
    message.hidden = !active || deliveryScheduled;
}

const openBedtimePicker = initializeTimePicker({
    buttonId: 'bedtime-time-picker-btn',
    title: '就寝時刻を設定',
    currentTime: () => bedtime || '',
    async save(time) {
        const result = await postTimeSetting('/set_bedtime', { bedtime_time: time });
        bedtime = result.bedtime_time;
        updateBedtime(true, result.notification_scheduled);
    }
});

toggle.addEventListener('click', async () => {
    if (!bedtime && toggle.getAttribute('aria-checked') === 'false') {
        openBedtimePicker();
        return;
    }
    toggle.disabled = true;
    try {
        const result = await postTimeSetting('/set_bedtime', { toggle_bedtime: 1 });
        updateBedtime(result.is_active, result.notification_scheduled);
    } catch {
        message.textContent = '就寝リマインダーを変更できませんでした。';
        message.hidden = false;
    } finally {
        toggle.disabled = false;
    }
});

function openLinkedSetting() {
    if (location.hash === '#line-settings') document.getElementById('line-settings').open = true;
}
window.addEventListener('hashchange', openLinkedSetting);
openLinkedSetting();
initializeTheme();
initializePushNotifications();
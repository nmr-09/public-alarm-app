/** Local bedtime reminder fallback. */

import { elements, state, stopAlarmSound } from './state.js';

export function initializeAlarmClock() {
    const reminder = document.getElementById('bedtime-reminder');
    const wakeChallenge = document.getElementById('bottom-sheet');
    reminder.addEventListener('close', stopAlarmSound);
    let hasPushSubscription = false;
    if ('serviceWorker' in navigator && 'PushManager' in window) {
        navigator.serviceWorker.ready
            .then((registration) => registration.pushManager.getSubscription())
            .then((subscription) => { hasPushSubscription = Boolean(subscription); })
            .catch(() => {});
    }

    setInterval(() => {
        const now = new Date();
        const timeString = now.toTimeString().split(' ')[0];
        const currentHourMinute = timeString.substring(0, 5);

        if (
            state.isBedtimeOn
            && state.bedtimeTarget
            && state.bedtimeTarget !== '未設定'
            && currentHourMinute === state.bedtimeTarget
            && !state.isBedtimeNotified
        ) {
            if (hasPushSubscription) {
                state.isBedtimeNotified = true;
            } else if (wakeChallenge.inert && !document.querySelector('dialog[open]')) {
                reminder.showModal();
                state.isBedtimeNotified = true;
                if (elements.audio) elements.audio.play().catch(() => {});
            }
        }

        if (currentHourMinute !== state.bedtimeTarget) {
            state.isBedtimeNotified = false;
        }
    }, 1000);
}

/** Shared page state and common alarm utilities. */

export const state = {
    alarmTarget: window.alarmTime || "未設定",
    isAlarmOn: window.isAlarmActive || false,
    bedtimeTarget: window.bedtimeTime || "未設定",
    isBedtimeOn: window.isBedtimeActive || false,
    isBedtimeNotified: false,
    countdownInterval: null,
    currentAlarmDeadlineMs: null,
    currentAlarmChallenge: null,
    expiredAlarmDeadlineMs: null,
    alarmStatusRequestInProgress: false,
    alarmSettingsSaving: false,
    alarmStatusRevision: 0,
    serverClockOffsetMs: 0,
};

export function hasSavedAlarmTime() {
    return /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(state.alarmTarget);
}

export const elements = {
    audio: document.getElementById('snd'),
    alarmToggleBtn: document.getElementById('alarm-toggle-btn'),
    bedtimeToggleBtn: document.getElementById('bedtime-toggle-btn'),
};

export function stopAlarmSound() {
    if (!elements.audio) return;
    elements.audio.pause();
    elements.audio.currentTime = 0;
}

export function unlockAudio() {
    if (!elements.audio) return;
    elements.audio.volume = 1;
    elements.audio.muted = false;
    elements.audio.loop = true;
}

document.addEventListener('pointerdown', unlockAudio, { once: true });
document.addEventListener('keydown', unlockAudio, { once: true });
document.addEventListener('touchstart', unlockAudio, { once: true });

export function formatTime(seconds) {
    const minutes = Math.floor(seconds / 60).toString().padStart(2, '0');
    const remainingSeconds = (seconds % 60).toString().padStart(2, '0');
    return `${minutes}:${remainingSeconds}`;
}

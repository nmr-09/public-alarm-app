/** Synchronize alarm state and deadline countdown with the server. */

import { updateGrowth } from './nidoneeru.js';

import { formatTime, state, stopAlarmSound } from './state.js';
import { hideBottomSheet, showBottomSheet } from './alarm-ui.js';
import { updateHomeAlarmView, updateTodayResult } from './home-alarm-view.js';

function closeAlarmUiAtDeadline(deadlineMs) {
    if (state.expiredAlarmDeadlineMs === deadlineMs) return;

    state.expiredAlarmDeadlineMs = deadlineMs;
    if (state.countdownInterval) {
        clearInterval(state.countdownInterval);
        state.countdownInterval = null;
    }

    document.getElementById('countdown').textContent = '00:00';
    stopAlarmSound();
    state.isAlarmOn = true;
    window.isAlarmActive = true;
    updateHomeAlarmView('expired');
    hideBottomSheet();
}

function updateCountdownFromDeadline(deadlineMs) {
    const serverNowMs = Date.now() + state.serverClockOffsetMs;
    const remainingSeconds = Math.max(0, Math.ceil((deadlineMs - serverNowMs) / 1000));
    document.getElementById('countdown').textContent = formatTime(remainingSeconds);

    if (remainingSeconds === 0) closeAlarmUiAtDeadline(deadlineMs);
}

async function syncAlarmStatus() {
    if (state.alarmSettingsSaving || state.alarmStatusRequestInProgress) return;
    state.alarmStatusRequestInProgress = true;
    const revision = state.alarmStatusRevision;
    const requestStartedAt = Date.now();

    try {
        const response = await fetch('/alarm/status', { cache: 'no-store' });
        if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) return;

        const status = await response.json();
        if (revision !== state.alarmStatusRevision) return;
        if (status.nidoneeru) updateGrowth(status.nidoneeru);
        const responseReceivedAt = Date.now();
        if (Number.isFinite(Number(status.server_now))) {
            const requestMidpoint = (requestStartedAt + responseReceivedAt) / 2;
            state.serverClockOffsetMs = Number(status.server_now) * 1000 - requestMidpoint;
        }
        state.isAlarmOn = status.is_active;
        window.isAlarmActive = state.isAlarmOn;
        state.alarmTarget = status.alarm_time || '未設定';
        updateTodayResult(status.today_result);

        if (!status.is_active) {
            state.currentAlarmDeadlineMs = null;
            state.currentAlarmChallenge = null;
            state.expiredAlarmDeadlineMs = null;
            if (state.countdownInterval) {
                clearInterval(state.countdownInterval);
                state.countdownInterval = null;
            }
            hideBottomSheet();
            updateHomeAlarmView();
            return;
        }

        const startsInFuture = status.alarm_started_at != null
            && Number(status.alarm_started_at) * 1000 > Date.now() + state.serverClockOffsetMs;
        if (status.alarm_deadline_at == null || startsInFuture) {
            const waiting = status.alarm_phase === 'checkin_pending' ? 'checkin_pending' : null;
            state.currentAlarmDeadlineMs = null;
            state.currentAlarmChallenge = null;
            state.expiredAlarmDeadlineMs = null;
            if (state.countdownInterval) {
                clearInterval(state.countdownInterval);
                state.countdownInterval = null;
            }
            hideBottomSheet();
            updateHomeAlarmView(status.needs_reschedule ? 'reschedule' : waiting);
            return;
        }

        const deadlineMs = Number(status.alarm_deadline_at) * 1000;
        if (!Number.isFinite(deadlineMs)) return;

        const phase = status.alarm_phase || 'initial';
        const version = status.alarm_schedule_version ?? null;
        const current = state.currentAlarmChallenge;
        const isNewChallenge = state.currentAlarmDeadlineMs !== deadlineMs
            || current?.phase !== phase || current?.version !== version;
        if (isNewChallenge) {
            state.currentAlarmDeadlineMs = deadlineMs;
            state.currentAlarmChallenge = { phase, version };
            state.expiredAlarmDeadlineMs = null;
        }

        if (deadlineMs <= Date.now() + state.serverClockOffsetMs) {
            closeAlarmUiAtDeadline(deadlineMs);
            return;
        }

        updateHomeAlarmView(phase);
        if (isNewChallenge) {
            showBottomSheet(phase);
            stopAlarmSound();
            if (state.countdownInterval) clearInterval(state.countdownInterval);
            state.countdownInterval = setInterval(() => updateCountdownFromDeadline(deadlineMs), 1000);
        }
        updateCountdownFromDeadline(deadlineMs);
    } catch (error) {
        console.error('Error syncing alarm status:', error);
    } finally {
        state.alarmStatusRequestInProgress = false;
    }
}

export function initializeAlarmSync() {
    setInterval(syncAlarmStatus, 5000);
    document.addEventListener('visibilitychange', () => {
        if (!document.hidden) syncAlarmStatus();
    });
    window.addEventListener('focus', syncAlarmStatus);
    syncAlarmStatus();

    return closeAlarmUiAtDeadline;
}

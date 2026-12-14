/** Math challenge and alarm stop behavior. */

import { showGrowthResult } from './nidoneeru.js';

import { state, stopAlarmSound } from './state.js';
import { hideBottomSheet } from './alarm-ui.js';
import { updateHomeAlarmView } from './home-alarm-view.js';

export function initializeAlarmChallenge(closeAlarmUiAtDeadline) {
    const stopAlarmButton = document.getElementById('stop-alarm-btn');
    const mathChallenge = document.getElementById('math-challenge');
    const mathQuestion = document.getElementById('math-question');
    const mathAnswerForm = document.getElementById('math-answer-form');
    const mathAnswerInput = document.getElementById('math-answer');
    const mathFeedback = document.getElementById('math-feedback');
    let currentMathAnswer = null;
    let submitting = false;

    async function disableAlarmState() {
        const challenge = state.currentAlarmChallenge;
        if (!challenge) return false;
        try {
            const body = new URLSearchParams({ expected_phase: challenge.phase });
            if (challenge.version !== null) body.set('expected_version', String(challenge.version));
            const response = await fetch('/reset', {
                method: 'POST',
                headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
                body
            });
            const result = await response.json();
            if (challenge !== state.currentAlarmChallenge) return false;
            if (response.status === 409) {
                if (result.expired) closeAlarmUiAtDeadline(state.currentAlarmDeadlineMs);
                return false;
            }
            if (!response.ok) throw new Error('Failed to reset alarm state');

            if (!result.success) throw new Error('Reset was rejected');
            state.alarmStatusRevision += 1;
            stopAlarmSound();
            state.isAlarmOn = Boolean(result.checkin_scheduled);
            window.isAlarmActive = state.isAlarmOn;
            updateHomeAlarmView(state.isAlarmOn ? 'checkin_pending' : null);

            if (state.countdownInterval) {
                clearInterval(state.countdownInterval);
                state.countdownInterval = null;
            }
            state.currentAlarmDeadlineMs = null;
            state.currentAlarmChallenge = null;
            state.expiredAlarmDeadlineMs = null;
            hideBottomSheet();
            showGrowthResult(result);
            return true;
        } catch (error) {
            console.error('Error resetting alarm:', error);
            return false;
        }
    }

    stopAlarmButton.addEventListener('click', () => {
        stopAlarmButton.hidden = true;
        mathChallenge.hidden = false;
        mathFeedback.textContent = '';

        const firstNumber = Math.floor(Math.random() * 41) + 10;
        const secondNumber = Math.floor(Math.random() * 41) + 10;
        const useAddition = Math.random() < 0.5;
        const left = useAddition ? firstNumber : Math.max(firstNumber, secondNumber);
        const right = useAddition ? secondNumber : Math.min(firstNumber, secondNumber);
        mathQuestion.textContent = `${left} ${useAddition ? '+' : '−'} ${right} = ?`;
        currentMathAnswer = useAddition ? left + right : left - right;
        mathAnswerInput.value = '';
        mathAnswerInput.focus();
    });

    mathAnswerForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (submitting || mathAnswerInput.value.trim() === '') return;

        if (Number(mathAnswerInput.value) === currentMathAnswer) {
            mathFeedback.textContent = '正解！アラーム判定を終了します。';
            submitting = true;
            const submitButton = document.getElementById('math-submit-btn');
            submitButton.disabled = true;
            const stopped = await disableAlarmState();
            submitting = false;
            submitButton.disabled = false;
            if (!stopped) {
                mathFeedback.textContent = '停止できませんでした。通信を確認して、もう一度お試しください。';
            }
            return;
        }

        mathFeedback.textContent = '不正解！もう一度、同じ問題に挑戦してください。';
        mathAnswerInput.value = '';
        mathAnswerInput.focus();
    });
}

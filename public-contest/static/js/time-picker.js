/** Time editor shared by the home and settings pages. */

export async function postTimeSetting(endpoint, fields) {
    const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: new URLSearchParams(fields)
    });
    if (!response.headers.get('content-type')?.includes('application/json')) {
        throw new Error('Could not save time setting');
    }
    const result = await response.json();
    if (!response.ok || !result.success) {
        const error = new Error('Time setting was rejected');
        error.code = result.error;
        error.reservationFailure = result.reservation_failure;
        throw error;
    }
    return result;
}

export function initializeTimePicker({ buttonId, title, currentTime, save }) {
    const dialog = document.getElementById('time-picker-modal');
    const input = document.getElementById('time-input');
    const form = document.getElementById('time-picker-form');
    const error = document.getElementById('time-picker-error');
    const submit = document.getElementById('modal-confirm-btn');
    const cancel = document.getElementById('modal-cancel-btn');

    function open() {
        document.getElementById('modal-title').textContent = title;
        input.value = currentTime();
        error.hidden = true;
        if (!dialog.open) dialog.showModal();
    }

    document.getElementById(buttonId).addEventListener('click', open);
    cancel.addEventListener('click', () => dialog.close());
    dialog.addEventListener('cancel', (event) => {
        if (submit.disabled) event.preventDefault();
    });
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        submit.disabled = true;
        cancel.disabled = true;
        error.hidden = true;
        try {
            await save(input.value);
            dialog.close();
        } catch {
            error.textContent = '時刻を保存できませんでした。もう一度お試しください。';
            error.hidden = false;
        } finally {
            submit.disabled = false;
            cancel.disabled = false;
        }
    });
    return open;
}

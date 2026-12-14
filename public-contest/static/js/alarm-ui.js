/** Bottom sheet presentation for the alarm challenge. */

const bottomSheet = document.getElementById('bottom-sheet');
const stopAlarmButton = document.getElementById('stop-alarm-btn');
const mathChallenge = document.getElementById('math-challenge');
const mathQuestion = document.getElementById('math-question');
const mathAnswerInput = document.getElementById('math-answer');
const mathFeedback = document.getElementById('math-feedback');
const mathTitle = document.getElementById('math-challenge-title');
const mathInstruction = document.querySelector('.challenge-instruction');
const countdownLabel = document.querySelector('.countdown-label');

export function showBottomSheet(phase = 'initial') {
    // A previous result must not cover the next timed challenge.
    const growthResult = document.getElementById('growth-result');
    if (growthResult?.open) growthResult.close();
    const bedtimeReminder = document.getElementById('bedtime-reminder');
    if (bedtimeReminder?.open) bedtimeReminder.close();
    const isCheckin = phase === 'checkin';
    mathTitle.textContent = isCheckin ? '二度寝確認の問題' : '起床確認の問題';
    mathInstruction.textContent = isCheckin
        ? 'もう一度正解すると、今日の起床確認は完了です。'
        : '正解すると、3分後の二度寝確認を予約します。';
    countdownLabel.textContent = isCheckin
        ? '二度寝確認の期限まで'
        : '起床確認の期限まで';
    stopAlarmButton.textContent = isCheckin
        ? '二度寝確認の問題に挑戦する'
        : '起床確認の問題に挑戦する';
    stopAlarmButton.hidden = false;
    mathChallenge.hidden = true;
    mathQuestion.textContent = '';
    mathAnswerInput.value = '';
    mathFeedback.textContent = '';
    bottomSheet.classList.add('active');
    bottomSheet.inert = false;
}

export function hideBottomSheet() {
    bottomSheet.classList.remove('active');
    bottomSheet.inert = true;
}

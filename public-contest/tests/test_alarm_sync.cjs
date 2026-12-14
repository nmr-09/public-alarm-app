// Exercise the real synchronization code with a simulated server and page.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(`${__dirname}/../static/js/alarm-sync.js`, 'utf8')
    .replace(/^import .*;\r?\n/gm, '').replace('export function', 'function');
let now = 1000000;
let shown = 0;
let hidden = 0;
let phase = null;
let todayResult = null;
const countdown = { textContent: '' };
const state = { serverClockOffsetMs: 0 };
const status = { is_active: true, server_now: 1000, alarm_started_at: 1060,
    alarm_deadline_at: 1360, alarm_phase: 'initial', alarm_schedule_version: 12 };
const context = vm.createContext({ state, console, window: {},
    Date: { now: () => now }, elements: { alarmToggleBtn: {} },
    document: { getElementById: () => countdown },
    fetch: async () => ({ ok: true, headers: { get: () => 'application/json' },
        json: async () => status }),
    hideBottomSheet: () => hidden++, showBottomSheet: () => shown++,
    updateHomeAlarmView: value => { phase = value; },
    updateTodayResult: value => { todayResult = value; },
    stopAlarmSound: () => {}, formatTime: seconds => String(seconds),
    setInterval: () => 1, clearInterval: () => {},
});
vm.runInContext(source, context);
(async () => {
    await vm.runInContext('syncAlarmStatus()', context);
    assert.equal(shown, 0);
    assert.equal(hidden, 1);
    assert.equal(state.currentAlarmDeadlineMs, null);
    assert.equal(countdown.textContent, '');
    now = 1060000;
    status.server_now = 1060;
    await vm.runInContext('syncAlarmStatus()', context);
    assert.equal(shown, 1);
    assert.equal(countdown.textContent, '300');
    await vm.runInContext('syncAlarmStatus()', context);
    assert.equal(shown, 1, 'polling must not reset an open challenge');
    now = 1360000;
    status.server_now = 1360;
    await vm.runInContext('syncAlarmStatus()', context);
    assert.equal(hidden, 2);
    assert.equal(countdown.textContent, '00:00');
    assert.equal(phase, 'expired');
    status.alarm_started_at = 1360;
    status.alarm_deadline_at = 1660;
    status.alarm_schedule_version = 13;
    await vm.runInContext('syncAlarmStatus()', context);
    assert.equal(shown, 2);
    assert.equal(state.currentAlarmChallenge.version, 13);
    status.is_active = false;
    status.today_result = 'failure';
    await vm.runInContext('syncAlarmStatus()', context);
    assert.equal(todayResult, 'failure');
    console.log('Alarm UI: hidden before wake-up, full grace at wake-up, closed at deadline.');
})().catch(error => { console.error(error); process.exitCode = 1; });

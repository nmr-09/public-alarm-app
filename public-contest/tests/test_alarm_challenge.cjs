// Exercise the actual submit handler with server responses; no network or audio.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
async function run(result, ok = true) {
    const nodes = new Map();
    function node(id) {
        if (!nodes.has(id)) nodes.set(id, { value:'', textContent:'', focus(){},
            addEventListener(event, fn){ this[event] = fn; } });
        return nodes.get(id);
    }
    const state = { currentAlarmDeadlineMs: 1000, alarmStatusRevision: 0,
        currentAlarmChallenge: { phase: 'initial', version: 17 } };
    let displayed = null, stopped = 0;
    const context = vm.createContext({document:{getElementById:node}, window:{}, state, URLSearchParams,
        elements:{alarmToggleBtn:{}}, console:{error(){}}, Math:Object.assign(Object.create(Math), {random:()=>0}),
        clearInterval(){}, stopAlarmSound(){stopped++;}, hideBottomSheet(){},
        updateHomeAlarmView(){},
        showGrowthResult(r){displayed=r;},
        fetch:async(_url, options)=>{
            assert.equal(options.body.get('expected_version'), '17');
            assert.equal(options.body.get('expected_phase'), 'initial');
            return {ok,status:ok?200:500,json:async()=>result};
        }});
    vm.runInContext(fs.readFileSync('static/js/alarm-challenge.js','utf8')
        .replace(/^import .*;\r?\n/gm,'').replace('export function','function'),context);
    vm.runInContext('initializeAlarmChallenge(()=>{})',context);
    node('stop-alarm-btn').click();
    node('math-answer').value = '20';
    await node('math-answer-form').submit({preventDefault(){}});
    assert.equal(node('math-submit-btn').disabled,false);
    return {state,displayed,stopped};
}
(async()=>{
    const pending = await run({success:true,checkin_scheduled:true});
    assert.equal(pending.state.isAlarmOn,true);
    assert.equal(pending.displayed.checkin_scheduled,true);
    const complete = await run({success:true,completed:true,experience_gained:10});
    assert.equal(complete.state.isAlarmOn,false);
    assert.equal(complete.stopped,1);
    const failed = await run(null,false);
    assert.equal(failed.displayed,null);
    assert.equal(failed.stopped,0);
    console.log('Alarm challenge: pending, completed and network failure passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});

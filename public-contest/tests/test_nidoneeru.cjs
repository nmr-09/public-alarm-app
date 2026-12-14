const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const nodes = new Map();
const get = key => { if (!nodes.has(key)) nodes.set(key, {textContent:'', classList:{toggle(){}}, showModal(){this.open=true;}}); return nodes.get(key); };
let animations = 0;
const context = vm.createContext({ document: {
    getElementById: key => key === 'nidoneeru-state' ? null : get(key),
    querySelectorAll: key => [get(key)],
}});
const src = fs.readFileSync('static/js/nidoneeru.js','utf8').replace(/export /g,'');
get('[data-growth-image]').getAttribute = () => '';
vm.runInContext(src, context);
context.growth = {level:2,experience:0,stage:2,name:'成長',image:'/stage2.png',next_evolution_level:4};
vm.runInContext('updateGrowth(growth)', context);
assert.equal(get('[data-growth-level]').textContent,2);
context.older = {...context.growth,level:1,experience:90};
vm.runInContext('updateGrowth(older)', context);
assert.equal(get('[data-growth-level]').textContent,2, 'stale polling cannot revert level');
assert.ok(!get('growth-result').open, 'polling does not open celebration');
context.result = {nidoneeru:context.growth,completed:true,evolved:true,experience_gained:10};
vm.runInContext('showGrowthResult(result)',context);
assert.equal(get('growth-result-title').textContent,'にどねーるが進化した！');
assert.equal(get('growth-result-message').textContent,'+10 EXP');
assert.ok(get('growth-result').open);
context.result = {checkin_scheduled:false};
vm.runInContext('showGrowthResult(result)',context);
assert.equal(get('growth-result-title').textContent,'確認を予約できませんでした');
console.log('Evolution UI: stale responses, passive sync, completion and reservation failure passed.');

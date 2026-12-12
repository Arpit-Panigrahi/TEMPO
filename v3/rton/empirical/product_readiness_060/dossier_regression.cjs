const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const matches = fs.readFileSync(path.join(__dirname, '../../../../app/static/matches.js'), 'utf8');
const start = matches.indexOf("    const exportBtn = $('#exportReportBtn');");
const end = matches.indexOf("    $$('.overlay [data-close]')", start);
assert(start >= 0 && end > start);
let click;
let dossier;
vm.runInNewContext(matches.slice(start, end), {
  $: () => ({addEventListener: (_event, handler) => { click = handler; }}),
  state: {
    data: {episode_id: 'synthetic-episode'},
    activeScenario: {scenario_id: 'scn_synthetic', horizon_frames: 125},
  },
  Blob: function (parts) { dossier = JSON.parse(parts[0]); },
  URL: {createObjectURL: () => 'blob:synthetic', revokeObjectURL() {}},
  document: {createElement: () => ({click() {}})},
  toast() {},
});
click();
assert.equal(dossier.active_scenario.scenario_id, 'scn_synthetic');
assert.equal(dossier.active_scenario.horizon_frames, 125);
console.log('Dossier retains the API scenario identity and horizon.');

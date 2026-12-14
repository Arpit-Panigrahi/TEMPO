// node --test v3/rton/empirical/product_readiness_064/ui/overlay_regression.cjs
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const O = require('./option_overlay.js');

const MATCH = {
  teams: { home: 'Reds', away: 'Blues' },
  ball_col: 5,
  players: [
    { team: 'home', shirt: '9' }, { team: 'home', shirt: '7' }, { team: 'home', shirt: '4' },
    { team: 'away', shirt: '1' }, { team: 'home', shirt: '11' }
  ]
};
const MOMENT = {
  n: 3, period: 1, clock_s: 61.5, carrier: 0, team: 'home', direction: 'left_to_right',
  labels: { 1: 'robust', 2: 'fragile', 4: 'closed' },
  snap: [[3, 500, 340], [0, 400, 300], [5, 405, 300], [1, 600, 100], [2, 200, 500], [4, 700, 600]]
};
const identity = (x, y) => [x, y];

test('every status has a distinct colour and a distinct shape', () => {
  const all = [O.STATUS.robust, O.STATUS.fragile, O.STATUS.closed, O.UNASSESSED];
  assert.deepEqual(all.map(s => s.key), ['safe', 'risky', 'closed', 'unassessed']);
  assert.equal(new Set(all.map(s => s.shape)).size, 4);
  assert.equal(new Set(all.map(s => s.color)).size, 4);
  assert.deepEqual([O.statusFor('robust').shape, O.statusFor('fragile').shape, O.statusFor('closed').shape],
    ['circle', 'triangle', 'square']);
  assert.equal(O.statusFor(null), O.UNASSESSED);
  assert.equal(O.statusFor('__proto__'), O.UNASSESSED);
  assert.equal(O.statusFor('robust').text, 'Safe');
  assert.equal(O.statusFor('fragile').text, 'Risky');
  assert.equal(O.statusFor('closed').text, 'Closed');
});

test('counts and their plain-language line', () => {
  const c = O.countOptions({ a: 'robust', b: 'robust', c: 'robust', d: 'robust', e: 'fragile', f: 'fragile',
    g: 'closed', h: 'closed', i: 'closed', j: 'closed' });
  assert.deepEqual(c, { safe: 4, risky: 2, closed: 4, unassessed: 0 });
  assert.equal(O.countsText(c), '4 safe · 2 risky · 4 closed');
  assert.equal(O.countsText(O.countOptions({ a: null, b: 'closed' })),
    '0 safe · 0 risky · 1 closed · 1 not assessed');
  assert.deepEqual(O.countOptions({}), { safe: 0, risky: 0, closed: 0, unassessed: 0 });
});

test('ball-loss badge text, level and explanation', () => {
  const pre = 'Chance of losing the ball around this pass (up to ~3 s after this moment \u00b7 approximate timing): ';
  assert.equal(O.riskText(0.0923), pre + '9%');
  assert.equal(O.riskText(0.004), pre + '<1%');
  assert.equal(O.riskText(0.996), pre + '>99%');
  assert.equal(O.riskText(null), pre + 'unavailable');
  assert.doesNotMatch(O.RISK_LABEL + O.RISK_SUB, /next 3 s|within 3 s/);   // finding 3: not strictly future
  assert.equal(O.riskLevel(0.25, 0.14), 'high');
  assert.equal(O.riskLevel(0.05, 0.14), 'low');
  assert.equal(O.riskLevel(0.14, 0.14), 'typical');
  const held = O.riskExplanation({ kind: 'held_out', trained_on: new Array(8).fill('m'), base_rate: 0.1406 });
  assert.match(held, /other 8 matches and never saw this one/);
  assert.match(held, /Typical rate in the matches the model was fitted on: 14%/);
  assert.match(held, /position and speed/);                                // finding 4: speed is an input
  assert.doesNotMatch(held, /only (from )?where/);
  assert.match(held, /approximate clock/);
  assert.match(O.riskExplanation({ kind: 'development', trained_on: new Array(9).fill('m'), base_rate: 0.14 }),
    /Development match/);
  assert.match(O.riskExplanation(null), /No risk model/);
});

test('finding 2: badge level and typical rate come only from the model\'s training base rate', () => {
  // Same risk, two folds with different training-only rates: the class follows the fold, and there
  // is no hidden pooled default (a missing rate leaves the badge neutral).
  assert.equal(O.riskLevel(0.21, 0.1352), 'high');
  assert.equal(O.riskLevel(0.21, 0.1458), 'typical');
  assert.equal(O.riskLevel(0.085, 0.1458), 'low');
  assert.equal(O.riskLevel(0.085, 0.1352), 'typical');
  assert.equal(O.riskLevel(0.5, null), 'typical');
  assert.equal(O.riskLevel(0.01, undefined), 'typical');
  assert.doesNotMatch(O.riskExplanation({ kind: 'held_out', trained_on: ['a'], base_rate: null }), /Typical rate/);
  assert.match(O.riskExplanation({ kind: 'held_out', trained_on: ['a'], base_rate: 0.1458 }), /fitted on: 15%/);
  const src = fs.readFileSync(path.join(__dirname, 'option_overlay.js'), 'utf8');
  assert.doesNotMatch(src, /0\.14\b/, 'no hard-coded pooled rate');
});

test('finding 4: default pane says the pass time was found after the fact', () => {
  assert.equal(O.momentMeta(MATCH, MOMENT),
    'Reds on the ball, attacking \u2192. Pass detected ~0.2 s later (found from ball movement after the fact).');
});

test('finding 5: screen-reader summary of the current moment', () => {
  const m = { ...MOMENT, n: 11, risk: 0.0923 };
  assert.equal(O.momentSummary(m, 640, MATCH),
    'Moment 12 of 640: 1 safe, 1 risky, 1 closed; estimated risk 9%; options: #4 risky, #7 safe, #11 closed.');
  assert.match(O.momentSummary({ ...m, labels: { 1: null } }, 2, MATCH), /0 closed, 1 not assessed; .*#7 not assessed/);
  assert.equal(O.momentSummary(null, 3, MATCH), '');
});

test('overlay: teammates by status, opponents neutral, carrier and ball on top, decimetres to metres', () => {
  const prims = O.buildOverlay(MOMENT, MATCH, identity);
  assert.deepEqual(prims.map(p => p.kind), ['opponent', 'teammate', 'teammate', 'teammate', 'carrier', 'ball']);
  const byCol = Object.fromEntries(prims.map(p => [p.col, p]));
  assert.equal(byCol[1].status, 'safe');
  assert.equal(byCol[1].shape, 'circle');
  assert.equal(byCol[2].status, 'risky');
  assert.equal(byCol[2].shape, 'triangle');
  assert.equal(byCol[4].status, 'closed');
  assert.equal(byCol[4].shape, 'square');
  assert.equal(byCol[3].kind, 'opponent');
  assert.equal(byCol[3].status, undefined);
  assert.equal(byCol[0].kind, 'carrier');
  assert.equal(byCol[0].label, '9');
  assert.deepEqual([byCol[1].x, byCol[1].y], [60, 10]);
  assert.deepEqual([byCol[5].x, byCol[5].y], [40.5, 30]);
});

test('overlay: a teammate with no label is drawn as not assessed', () => {
  const m = { ...MOMENT, labels: { 1: 'robust' } };
  const prims = O.buildOverlay(m, MATCH, identity);
  const p2 = prims.find(p => p.col === 2);
  assert.equal(p2.status, 'unassessed');
  assert.equal(p2.shape, 'ring');
});

test('overlay switches sides with the team in possession', () => {
  const away = { ...MOMENT, carrier: 3, team: 'away', labels: {} };
  const prims = O.buildOverlay(away, MATCH, identity);
  assert.equal(prims.filter(p => p.kind === 'opponent').length, 4);
  assert.equal(prims.find(p => p.col === 3).kind, 'carrier');
});

test('attacking direction arrows, horizontal and rotated pitch', () => {
  assert.equal(O.arrowFor('left_to_right'), '→');
  assert.equal(O.arrowFor('right_to_left'), '←');
  assert.equal(O.arrowFor('left_to_right', true), '↑');
  assert.equal(O.arrowFor('right_to_left', true), '↓');
  assert.equal(O.arrowFor('unknown'), '');
  assert.equal(O.directionText(MATCH, 'away', 'right_to_left'), 'Blues on the ball, attacking ←');
});

test('match clock continues across halves', () => {
  assert.equal(O.fmtClock(1, 61.5), '01:01');
  assert.equal(O.fmtClock(2, 0), '45:00');
  assert.equal(O.fmtClock(2, 125), '47:05');
});

test('after-the-fact sentences', () => {
  const t = O.afterText({ receiver: 2, receiver_shirt: '4', receiver_label_at_tstar: 'fragile', outcome: 'complete',
    turnover_3s: 0 }, MATCH);
  assert.equal(t.choice, 'Passed to #4 (rated risky before the pass).');
  assert.equal(t.result, 'The pass was completed.');
  assert.equal(t.turnover, 'No turnover within 3 s.');
  const u = O.afterText({ receiver: null, outcome: 'incomplete', turnover_3s: 1, loss_after_tstar_s: 1.24 }, MATCH);
  assert.match(u.choice, /does not record/);
  assert.equal(u.turnover, 'Turnover: the ball was lost within 3 s (after 1.2 s).');
  assert.equal(O.afterText({ receiver: 1, receiver_shirt: '7', receiver_label_at_tstar: null, outcome: 'unknown',
    turnover_3s: null }).turnover, 'Turnover within 3 s could not be determined.');
  assert.equal(O.afterText({ receiver: 1, receiver_shirt: '7', receiver_label_at_tstar: null, outcome: 'complete',
    turnover_3s: 1, loss_after_tstar_s: null }).turnover, 'Turnover: the ball was lost within 3 s.');
});

test('finding 3: a loss stamped before t* is described as around the pass, not as a future turnover', () => {
  // e.g. Koeln v Bayern moment 19: loss_after_tstar_s = -0.92
  const t = O.afterText({ receiver: null, outcome: 'incomplete', turnover_3s: 1, loss_after_tstar_s: -0.92 }, MATCH);
  assert.equal(t.turnover,
    'Ball lost around the pass (clock shows 0.9 s before this moment; event timing is approximate).');
  assert.doesNotMatch(t.turnover, /within 3 s/);
  assert.equal(O.afterText({ receiver: null, outcome: 'incomplete', turnover_3s: 1, loss_after_tstar_s: 0 }).turnover,
    'Turnover: the ball was lost within 3 s (after 0.0 s).');
});

test('finding 1: post-t* layers are drawn only while "After the pass" is open and loaded', () => {
  const after = { receiver: 2, end_xy: [50, 30] };
  assert.equal(O.showAfterLayers(true, after), true);
  assert.equal(O.showAfterLayers(false, after), false);   // closed again: back to the pre-pass view
  assert.equal(O.showAfterLayers(true, undefined), false);
  assert.equal(O.showAfterLayers(false, undefined), false); // default view
  // The default draw list is built from the moment alone and carries no outcome field.
  const prims = O.buildOverlay({ ...MOMENT, after }, MATCH, identity);
  for (const p of prims) for (const k of Object.keys(p)) assert.ok(!/receiver|outcome|turnover|end_xy/.test(k), k);
  // The controller repaints on every toggle (open or close) and gates post-t* drawing on this check.
  const ctl = fs.readFileSync(path.join(__dirname, 'match_center.js'), 'utf8');
  const loadAfter = ctl.slice(ctl.indexOf('function loadAfter'), ctl.indexOf('// ----', ctl.indexOf('function loadAfter')));
  assert.match(loadAfter, /renderAfter\(\); draw\(\);\s*\n\s*if \(!mo \|\| !ui\.after\.open/);
  assert.equal((ctl.match(/\bdrawAfter\(ctx, m, state/g) || []).length, 1);
  assert.match(ctl, /var showAfter = O\.showAfterLayers\(ui\.after\.open, state\.after\[m\.n\]\);\s*\n\s*if \(showAfter\) drawAfter/);
});

test('keyboard: arrows and N/P step moments, Space toggles, form fields and modifiers are ignored', () => {
  const ev = (key, extra) => ({ key, target: { tagName: 'BODY' }, ...extra });
  assert.equal(O.keyAction(ev('ArrowRight')), 'next');
  assert.equal(O.keyAction(ev('n')), 'next');
  assert.equal(O.keyAction(ev('ArrowLeft')), 'prev');
  assert.equal(O.keyAction(ev('P')), 'prev');
  assert.equal(O.keyAction(ev(' ')), 'toggle');
  assert.equal(O.keyAction(ev('k')), 'toggle');
  assert.equal(O.keyAction(ev('ArrowRight', { target: { tagName: 'SELECT' } })), null);
  assert.equal(O.keyAction(ev('ArrowRight', { target: { tagName: 'input' } })), null);
  assert.equal(O.keyAction(ev(' ', { target: { tagName: 'BUTTON' } })), null);
  // finding 5: Space on the "After the pass" disclosure toggles it, never playback
  assert.equal(O.keyAction(ev(' ', { target: { tagName: 'SUMMARY' } })), null);
  assert.equal(O.keyAction(ev('Enter', { target: { tagName: 'SUMMARY' } })), null);
  // the timeline slider owns its arrow keys
  const slider = { tagName: 'DIV', getAttribute: (a) => (a === 'role' ? 'slider' : null) };
  assert.equal(O.keyAction(ev('ArrowRight', { target: slider })), null);
  assert.equal(O.keyAction(ev(' ', { target: slider })), null);
  assert.equal(O.keyAction(ev('ArrowRight', { ctrlKey: true })), null);
  assert.equal(O.keyAction(ev('x')), null);
  assert.equal(O.keyAction(null), null);
});

test('stepping between moments from a moment or from the replay position', () => {
  const ms = [{ period: 1, clock_s: 10 }, { period: 1, clock_s: 50 }, { period: 2, clock_s: 5 }];
  assert.equal(O.stepMoment(ms, 0, 1), 1);
  assert.equal(O.stepMoment(ms, 2, 1), 2);
  assert.equal(O.stepMoment(ms, 0, -1), 0);
  assert.equal(O.stepMoment(ms, null, 1, 1, 30), 1);
  assert.equal(O.stepMoment(ms, null, -1, 1, 30), 0);
  assert.equal(O.stepMoment(ms, null, 1, 1, 2000), 2);
  assert.equal(O.stepMoment(ms, null, -1, 2, 0), 1);
  assert.equal(O.stepMoment([], null, 1, 1, 0), -1);
});

test('timeline clicks snap to the nearest moment within tolerance only', () => {
  const ms = [{ period: 1, clock_s: 10 }, { period: 1, clock_s: 50 }, { period: 2, clock_s: 11 }];
  assert.equal(O.nearestMoment(ms, 1, 12, 5), 0);
  assert.equal(O.nearestMoment(ms, 1, 30, 5), -1);
  assert.equal(O.nearestMoment(ms, 2, 10, 5), 2);
});

test('finding 5: timeline slider keys seek across halves, Home/End go to the ends', () => {
  const ps = [{ period: 2, duration_s: 100 }, { period: 1, duration_s: 50 }];
  assert.equal(O.totalDuration(ps), 150);
  assert.equal(O.globalPos(ps, 2, 10), 60);
  assert.deepEqual(O.fromGlobal(ps, 60), { period: 2, clock: 10 });
  assert.deepEqual(O.sliderKey('ArrowRight', ps, 1, 47), { period: 2, clock: 2 });
  assert.deepEqual(O.sliderKey('ArrowLeft', ps, 2, 2), { period: 1, clock: 47 });
  assert.deepEqual(O.sliderKey('ArrowLeft', ps, 1, 1), { period: 1, clock: 0 });
  assert.deepEqual(O.sliderKey('PageUp', ps, 2, 90), { period: 2, clock: 100 });
  assert.deepEqual(O.sliderKey('Home', ps, 2, 90), { period: 1, clock: 0 });
  assert.deepEqual(O.sliderKey('End', ps, 1, 3), { period: 2, clock: 100 });
  assert.equal(O.sliderKey('x', ps, 1, 3), null);
  const html = fs.readFileSync(path.join(__dirname, 'match_center.html'), 'utf8');
  assert.match(html, /id="timeline" role="slider" tabindex="0"/);
  assert.match(html, /id="liveSummary" class="sr-only" aria-live="polite"/);
});

test('finding 7: a stale failed chunk request never evicts the new match\'s entry', async () => {
  const pending = [];
  const cache = O.createChunkCache((m, p, c) => new Promise((res, rej) => pending.push({ m, p, c, res, rej })));
  cache.reset('A');
  const a = cache.load(1, 0);
  await Promise.resolve(); await Promise.resolve();
  cache.reset('B');                                   // user switches match while A's request is in flight
  const b = cache.load(1, 0);                         // same period/chunk, new match
  await Promise.resolve(); await Promise.resolve();
  assert.deepEqual(pending.map(x => x.m), ['A', 'B']);
  pending[0].rej(new Error('A failed late'));
  await assert.rejects(a);
  assert.ok(cache.has(1, 0), 'B entry survives A\'s failure');
  pending[1].res({ n: 1, who: 'B' });
  assert.deepEqual(await b, { n: 1, who: 'B' });
  assert.deepEqual(cache.get(1, 0), { n: 1, who: 'B' });
  // A late SUCCESS from an old generation is not stored under the new match either.
  const c2 = O.createChunkCache((m) => new Promise((res) => pending.push({ m, res })));
  c2.reset('A'); const late = c2.load(1, 1); await Promise.resolve(); await Promise.resolve();
  c2.reset('B');
  pending[pending.length - 1].res({ n: 1, who: 'A' }); await late;
  assert.equal(c2.get(1, 1), null);
  assert.equal(c2.has(1, 1), false);
  // A failure for the current match drops only its own entry so it can be retried.
  const c3 = O.createChunkCache(() => Promise.reject(new Error('boom')));
  c3.reset('C');
  await assert.rejects(c3.load(2, 3));
  assert.equal(c3.has(2, 3), false);
});

test('replay never steps before kick-off (no negative chunk requests)', () => {
  const ctl = fs.readFileSync(path.join(__dirname, 'match_center.js'), 'utf8');
  assert.match(ctl, /var dt = Math\.max\(0, Math\.min\(0\.1, \(now - last\) \/ 1000\)\);/);
  assert.match(ctl, /if \(!\(chunk >= 0\)\) return Promise\.reject/);
});

test('re-check 1: a held old-match frame request that fails after a match switch shows no error', async () => {
  // Same wiring as the controller's seek(): chunk cache + view guard + whenCurrent -> status line.
  const held = [];
  const cache = O.createChunkCache((m, p, c) => new Promise((res, rej) => held.push({ m, res, rej })));
  const guard = O.createViewGuard();
  let status = '';
  const seek = (p, c) => {
    status = 'Loading replay...';
    const ticket = guard.next();
    return O.whenCurrent(guard, ticket, cache.load(p, c), () => { status = ''; }, (e) => { status = e.message; });
  };
  guard.next('A'); cache.reset('A');
  const oldSeek = seek(1, 3);                          // request for match A is held
  await Promise.resolve(); await Promise.resolve();
  guard.next('B'); cache.reset('B');                  // user switches to match B
  status = '';                                        // B loaded fine
  held[0].rej(new Error('A frames failed'));          // A's request now fails
  await oldSeek;
  assert.equal(status, '', 'no error from match A on match B');
  // A superseded seek in the same match is dropped too; the current one still reports.
  const s1 = seek(1, 4); const s2 = seek(1, 5);
  await Promise.resolve(); await Promise.resolve();
  held[1].rej(new Error('first seek failed')); await s1;
  assert.equal(status, 'Loading replay...');
  held[2].rej(new Error('second seek failed')); await s2;
  assert.equal(status, 'second seek failed');
  // The controller routes every async status/overlay/panel update through the guard.
  const ctl = fs.readFileSync(path.join(__dirname, 'match_center.js'), 'utf8');
  const seekSrc = ctl.slice(ctl.indexOf('function seek('), ctl.indexOf('function stop('));
  assert.match(seekSrc, /var ticket = newTicket\(\);\s*\n\s*O\.whenCurrent\(state\.view, ticket, loadChunk/);
  assert.doesNotMatch(seekSrc, /loadChunk\([^)]*\)\)?\.(then|catch)/);
  assert.match(ctl, /O\.whenCurrent\(state\.view, ticket, loadChunk\(state\.period/);
  assert.match(ctl, /token !== state\.loadToken \|\| !state\.view\.current\(ticket\)/);
});

test('re-check 2: dense or touch timelines seek; only isolated ticks are picked on desktop', () => {
  const ms = [{ n: 0, period: 1, clock_s: 100 }, { n: 1, period: 1, clock_s: 104 }, { n: 2, period: 1, clock_s: 400 },
    { n: 3, period: 2, clock_s: 100 }];
  // 1 px per s: moments 0 and 1 are 4 px apart (dense) -> seek; moment 2 is isolated -> pick.
  assert.equal(O.timelinePick(ms, 1, 101, 1, false), -1);
  assert.equal(O.timelinePick(ms, 1, 403, 1, false), 2);
  assert.equal(O.timelinePick(ms, 1, 410, 1, false), -1);        // more than 6 px away: seek
  assert.equal(O.timelinePick(ms, 1, 400, 1, true), -1);         // touch: always seek
  assert.equal(O.timelinePick(ms, 1, 100, 2.9, false), -1);      // neighbour 11.6 px away: too dense
  assert.equal(O.timelinePick(ms, 1, 100, 3, false), 0);         // exactly 12 px from its neighbour: allowed
  assert.equal(O.timelinePick(ms, 2, 100, 1, false), 3);         // other period's moments do not crowd it
  assert.equal(O.timelinePick(ms, 1, 400, 0, false), -1);
  assert.equal(O.MIN_TICK_GAP_PX, 12);
  const c = O.nearestChip(ms, 1, 395);
  assert.deepEqual([c.index, c.n], [2, 2]);
  assert.equal(c.text, 'Nearest moment: 3 \u00b7 06:40 (5.0 s later)');
  assert.equal(O.nearestChip(ms, 1, 130).text, 'Nearest moment: 2 \u00b7 01:44 (26 s earlier)');
  assert.equal(O.nearestChip(ms, 2, 100).text, 'Nearest moment: 4 \u00b7 46:40 (here)');
  assert.equal(O.nearestChip([], 1, 0), null);
  const ctl = fs.readFileSync(path.join(__dirname, 'match_center.js'), 'utf8');
  assert.match(ctl, /O\.timelinePick\(state\.data\.moments, p\.period, clock, rect\.width \/ p\.duration_s, coarse\)/);
  assert.doesNotMatch(ctl, /\(coarse \? 14 : 7\)/);
});

test('frame payload decoding: base64 little-endian int16, negatives included', () => {
  const vals = [0, 1, -1, 1050, -9999, 32767, -32768];
  const buf = Buffer.alloc(vals.length * 2);
  vals.forEach((v, i) => buf.writeInt16LE(v, i * 2));
  assert.deepEqual(Array.from(O.decodeI16(buf.toString('base64'))), vals);
});

function fakeCtx() {
  const calls = [];
  const ctx = new Proxy({}, {
    get(target, prop) {
      if (prop === 'calls') return calls;
      if (prop in target) return target[prop];
      return (...args) => calls.push([prop, ...args]);
    },
    set(target, prop, value) { calls.push(['set:' + String(prop), value]); target[prop] = value; return true; }
  });
  return ctx;
}

test('canvas drawing uses the status shape and fill colour', () => {
  for (const [label, op] of [['robust', 'arc'], ['fragile', 'lineTo'], ['closed', 'rect']]) {
    const st = O.statusFor(label);
    const ctx = fakeCtx();
    O.drawPrimitive(ctx, { kind: 'teammate', x: 50, y: 50, shape: st.shape, color: st.color, ink: st.ink,
      label: '10' }, 10);
    const names = ctx.calls.map(c => c[0]);
    assert.ok(names.includes(op), label + ' uses ' + op);
    assert.ok(ctx.calls.some(c => c[0] === 'set:fillStyle' && c[1] === st.color));
    assert.ok(ctx.calls.some(c => c[0] === 'fillText' && c[1] === '10'));
  }
  const tri = fakeCtx();
  O.shapePath(tri, 'triangle', 0, 0, 10);
  assert.equal(tri.calls.filter(c => c[0] === 'lineTo').length, 2);
  const ring = fakeCtx();
  O.drawPrimitive(ring, { kind: 'teammate', x: 1, y: 1, shape: 'ring', color: '#888', ink: '#000', label: '' }, 8);
  assert.ok(ring.calls.some(c => c[0] === 'setLineDash' && c[1].length === 2));
});

test('UI scripts are ASCII and do not reach outside the origin', () => {
  for (const f of ['option_overlay.js', 'match_center.js', 'match_center.html', 'match_center.css']) {
    const src = fs.readFileSync(path.join(__dirname, f), 'utf8');
    if (f.endsWith('.js')) assert.ok(/^[\x00-\x7F]*$/.test(src), f + ' is ASCII');
    assert.ok(!/https?:\/\/(?!www\.w3\.org\/2000\/svg)/.test(src), f + ' has no absolute URLs');
  }
});

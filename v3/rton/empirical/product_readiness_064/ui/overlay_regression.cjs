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

test('turnover risk badge text, level and explanation', () => {
  assert.equal(O.riskText(0.0923), 'Turnover risk next 3 s: 9%');
  assert.equal(O.riskText(0.004), 'Turnover risk next 3 s: <1%');
  assert.equal(O.riskText(0.996), 'Turnover risk next 3 s: >99%');
  assert.equal(O.riskText(null), 'Turnover risk next 3 s: unavailable');
  assert.equal(O.riskLevel(0.25, 0.14), 'high');
  assert.equal(O.riskLevel(0.05, 0.14), 'low');
  assert.equal(O.riskLevel(0.14, 0.14), 'typical');
  const held = O.riskExplanation({ kind: 'held_out', trained_on: new Array(8).fill('m'), base_rate: 0.1406 });
  assert.match(held, /other 8 matches and never saw this one/);
  assert.match(held, /Typical rate: 14%/);
  assert.match(O.riskExplanation({ kind: 'development', trained_on: new Array(9).fill('m'), base_rate: 0.14 }),
    /Development match/);
  assert.match(O.riskExplanation(null), /No risk model/);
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
    turnover_3s: 1, loss_after_tstar_s: -0.4 }).turnover, 'Turnover: the ball was lost within 3 s.');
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

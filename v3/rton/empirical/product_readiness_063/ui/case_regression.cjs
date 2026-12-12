// TDD regression suite for Stage A RTON Evidence Explorer (ui/case.html).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const uiDir = __dirname;
const htmlPath = path.join(uiDir, 'case.html');

const tick = () => new Promise((resolve) => setImmediate(resolve));

function eventTarget() {
  const handlers = new Map();
  return {
    addEventListener(name, fn) {
      handlers.set(name, [...(handlers.get(name) || []), fn]);
    },
    async fire(name, event = {}) {
      return Promise.all((handlers.get(name) || []).map((fn) => fn(event)));
    },
  };
}

function createMockElement(tagName = 'div') {
  return {
    ...eventTarget(),
    tagName: String(tagName).toUpperCase(),
    style: { display: '' },
    children: [],
    className: '',
    classList: {
      tokens: new Set(),
      add(...cls) { cls.forEach((c) => this.tokens.add(c)); },
      remove(...cls) { cls.forEach((c) => this.tokens.delete(c)); },
      toggle(c, force) {
        if (force === undefined) {
          if (this.tokens.has(c)) this.tokens.delete(c);
          else this.tokens.add(c);
        } else if (force) {
          this.tokens.add(c);
        } else {
          this.tokens.delete(c);
        }
      },
      contains(c) { return this.tokens.has(c); },
    },
    disabled: false,
    hidden: false,
    attributes: new Map(),
    text: '',
    parent: null,
    get textContent() {
      return this.text + this.children.map((c) => c.textContent).join('');
    },
    set textContent(val) {
      this.text = val == null ? '' : String(val);
      this.replaceChildren();
    },
    setAttribute(name, value) { this.attributes.set(name, String(value)); },
    getAttribute(name) { return this.attributes.get(name) ?? null; },
    removeAttribute(name) { this.attributes.delete(name); },
    appendChild(child) { this.append(child); return child; },
    append(...children) {
      for (const child of children) {
        const node = typeof child === 'string'
          ? Object.assign(createMockElement('#text'), { text: child })
          : child;
        node.remove();
        node.parent = this;
        this.children.push(node);
      }
    },
    replaceChildren(...children) {
      for (const child of this.children) child.parent = null;
      this.children.length = 0;
      this.append(...children);
    },
    remove() {
      if (this.parent) {
        const idx = this.parent.children.indexOf(this);
        if (idx >= 0) this.parent.children.splice(idx, 1);
      }
      this.parent = null;
    },
  };
}

function mountCasePage(search = '') {
  const html = fs.readFileSync(htmlPath, 'utf8');
  const scriptMatch = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].at(-1);
  assert(scriptMatch, 'Expected inline <script> in ui/case.html');

  const ids = [
    'mainContent',
    'caseTitle',
    'caseSummary',
    'caseStatusBanner',
    'caseErrorBanner',
    'caseErrorText',
    'caseRetryBtn',
    'caseRefreshBtn',
    'unavailableState',
    'unavailableRetryBtn',
    'horizonsSection',
    'horizonList',
    'semanticsNote',
  ];
  const elements = Object.fromEntries(ids.map((id) => [id, createMockElement()]));
  elements.caseErrorBanner.hidden = true;
  elements.unavailableState.hidden = true;

  const pending = [];
  const requests = [];

  const document = {
    ...eventTarget(),
    body: createMockElement('body'),
    createElement: (tag) => createMockElement(tag),
    getElementById: (id) => elements[id] || null,
    querySelectorAll: () => [],
  };

  const window = {
    location: { pathname: '/rton-case', search },
  };

  function fetch(url, options = {}) {
    requests.push({ url, options });
    return new Promise((resolve, reject) => {
      pending.push({ url, options, resolve, reject });
    });
  }

  function respondNext(payload, status = 200, idx = 0) {
    assert(pending.length > idx, `No pending request at index ${idx}`);
    const req = pending.splice(idx, 1)[0];
    req.resolve({
      ok: status >= 200 && status < 300,
      status,
      json: async () => payload,
    });
  }

  function rejectNext(err, idx = 0) {
    assert(pending.length > idx, `No pending request at index ${idx}`);
    const req = pending.splice(idx, 1)[0];
    req.reject(err);
  }

  const ctx = vm.createContext({
    document,
    window,
    AbortController,
    fetch,
    Number,
    Array,
    Object,
    String,
    Error,
    console: { error() {} },
  });

  const coverageSource = process.env.TEMPO_RTON_CASE_COVERAGE_SOURCE;
  if (coverageSource) {
    fs.writeFileSync(coverageSource, scriptMatch[1], 'utf8');
  }
  vm.runInContext(scriptMatch[1], ctx, {
    filename: coverageSource ? path.resolve(coverageSource) : path.join(uiDir, 'case.inline.js'),
  });

  return { html, elements, requests, pending, respondNext, rejectNext, window, ctx, document };
}

test('ui/case.html exists as self-contained accessible HTML with navigation back to workstation', () => {
  assert(fs.existsSync(htmlPath), 'ui/case.html must exist');
  const html = fs.readFileSync(htmlPath, 'utf8');
  assert.match(html, /<html\s+lang="en"/i);
  assert.match(html, /href="#mainContent"/);
  assert.match(html, /<main[^>]+id="mainContent"/);
  assert.match(html, /<nav[^>]+aria-label=/);
  for (const route of ['/', '/matches', '/structure', '/warroom', '/coach']) {
    assert(html.includes(`href="${route}"`), `Missing workstation back-link to ${route}`);
  }
  assert.match(html, /href="\/rton-case"[^>]+aria-current="page"|aria-current="page"[^>]+href="\/rton-case"/);
  // Self-contained inline assets: no external http(s) or /static/ requests
  assert(!/https?:\/\//i.test(html), 'HTML must not reference external URLs');
  assert(!/\/static\//i.test(html), 'HTML must use inline assets without unmapped /static/ routes');
});

test('fetches /api/rton-case without any horizon or episode parameters even when URL has query params', async () => {
  const h = mountCasePage('?episode=ep_99&horizon=0.8');
  await h.document.fire('DOMContentLoaded');
  assert.equal(h.requests.length, 1);
  assert.equal(h.requests[0].url, '/api/rton-case');

  h.respondNext({
    case_label: 'Synthetic Case Alpha',
    summary: 'Aggregated across nine modeled worlds.',
    horizons: [
      { seconds: 0.4, evaluated: 0, possible: 0, robust: 0, unknown_anchors: 2 },
      { seconds: 0.8, evaluated: 10, possible: 6, robust: 3, unknown_anchors: 1 },
    ],
  });
  await tick();

  const state = h.window.TempoRtonCase.getState();
  assert.equal(state.loading, false);
  assert.equal(state.caseData.case_label, 'Synthetic Case Alpha');
  assert.equal(h.elements.caseTitle.textContent, 'Synthetic Case Alpha');
  assert.equal(h.elements.caseSummary.textContent, 'Aggregated across nine modeled worlds.');
  assert.equal(h.elements.caseErrorBanner.hidden, true);
  assert.equal(h.elements.unavailableState.hidden, true);
  assert.equal(h.elements.horizonList.children.length, 2);

  const firstCardText = h.elements.horizonList.children[0].textContent;
  assert.match(firstCardText, /0\.4\s*s/);
  assert.match(firstCardText, /No eligible plans/i);
  assert(!/\bunavailable\b/i.test(firstCardText), 'evaluated=0 row must not be labeled unavailable');
  assert(!/\bfailed\b/i.test(firstCardText), 'evaluated=0 row must not be labeled failed');
  assert.match(firstCardText, /Works in at least one modeled case/);
  assert.match(firstCardText, /Works in all nine/);
  assert.match(firstCardText, /Unresolved anchors/);
  assert.match(firstCardText, /2/);

  const secondCardText = h.elements.horizonList.children[1].textContent;
  assert.match(secondCardText, /0\.8\s*s/);
  assert.match(secondCardText, /10/);
  assert.match(secondCardText, /6/);
  assert.match(secondCardText, /3/);
  assert.match(secondCardText, /1/);
});

test('labels existential E as Works in at least one modeled case (not nominal), robust as Works in all nine, and unknown_anchors as unresolved anchors (not plans)', async () => {
  const h = mountCasePage();
  await h.document.fire('DOMContentLoaded');
  h.respondNext({
    case_label: 'Semantics Check',
    summary: 'Non-exclusive plan categories.',
    horizons: [
      { seconds: 1.2, evaluated: 8, possible: 5, robust: 2, unknown_anchors: 3 },
    ],
  });
  await tick();

  const fullText = [
    h.html,
    h.elements.semanticsNote.textContent,
    h.elements.horizonList.textContent,
  ].join('\n');
  assert(!/\bnominal\b/i.test(fullText), 'UI must not use "nominal" for existential E');
  assert.match(fullText, /Works in at least one modeled case/);
  assert.match(fullText, /Works in all nine/);
  assert.match(fullText, /not plans/i);
  assert.match(fullText, /non-exclusive|not mutually exclusive/i);
  assert.match(fullText, /not probabilities/i);
});

test('treats empty horizons array as unavailable state with retry button', async () => {
  const h = mountCasePage();
  await h.document.fire('DOMContentLoaded');
  h.respondNext({
    case_label: 'Empty Horizons Case',
    summary: 'No horizons computed.',
    horizons: [],
  });
  await tick();

  assert.equal(h.elements.caseErrorBanner.hidden, true);
  assert.equal(h.elements.unavailableState.hidden, false);
  assert.equal(h.elements.horizonsSection.hidden, true);
  assert.equal(h.elements.horizonList.children.length, 0);
  assert.match(h.elements.caseStatusBanner.textContent, /unavailable/i);

  const retryPromise = h.elements.unavailableRetryBtn.fire('click');
  assert.equal(h.requests.length, 2);
  assert.equal(h.requests[1].url, '/api/rton-case');
  h.respondNext({
    case_label: 'Now Available Case',
    summary: 'Populated after retry.',
    horizons: [{ seconds: 0.4, evaluated: 0, possible: 0, robust: 0, unknown_anchors: 0 }],
  });
  await retryPromise;
  assert.equal(h.elements.unavailableState.hidden, true);
  assert.equal(h.elements.horizonsSection.hidden, false);
  assert.equal(h.elements.horizonList.children.length, 1);
});

test('surfaces HTTP 503 error in alert banner and recovers cleanly on retry', async () => {
  const h = mountCasePage();
  await h.document.fire('DOMContentLoaded');
  h.respondNext({ detail: 'Service unavailable' }, 503);
  await tick();

  assert.equal(h.elements.caseErrorBanner.hidden, false);
  assert.match(h.elements.caseErrorText.textContent, /503/);
  assert.equal(h.elements.unavailableState.hidden, true);

  const retryPromise = h.elements.caseRetryBtn.fire('click');
  assert.equal(h.requests.length, 2);
  h.respondNext({
    case_label: 'Recovered Case',
    summary: 'Recovered summary.',
    horizons: [{ seconds: 0.4, evaluated: 0, possible: 0, robust: 0, unknown_anchors: 0 }],
  });
  await retryPromise;

  assert.equal(h.elements.caseErrorBanner.hidden, true);
  assert.equal(h.elements.caseTitle.textContent, 'Recovered Case');
  assert.equal(h.elements.horizonList.children.length, 1);
});

test('latest request wins across out-of-order responses and aborts superseded requests', async () => {
  const h = mountCasePage();
  const first = h.window.TempoRtonCase.loadRtonCase();
  const second = h.window.TempoRtonCase.loadRtonCase();
  assert.equal(h.requests.length, 2);
  assert.equal(h.requests[0].options.signal.aborted, true);
  assert.equal(h.requests[1].options.signal.aborted, false);

  // Resolve newer (#2) first
  h.respondNext({
    case_label: 'Newer Case',
    summary: 'Fresh summary',
    horizons: [{ seconds: 0.8, evaluated: 4, possible: 2, robust: 1, unknown_anchors: 0 }],
  }, 200, 1);
  await second;

  // Reject older (#1) late — must be ignored
  h.rejectNext(new Error('Stale failure'), 0);
  await first;

  assert.equal(h.elements.caseErrorBanner.hidden, true);
  assert.equal(h.elements.caseTitle.textContent, 'Newer Case');

  // Also check AbortError directly is silently ignored even if no newer request ran
  const third = h.window.TempoRtonCase.loadRtonCase();
  const abortErr = new Error('Aborted');
  abortErr.name = 'AbortError';
  h.rejectNext(abortErr, 0);
  await third;
  assert.equal(h.elements.caseErrorBanner.hidden, true);
});

test('rejects malformed payloads safely and escapes text without HTML injection', async () => {
  const h = mountCasePage();
  const { parseRtonCasePayload } = h.window.TempoRtonCase;

  assert.throws(() => parseRtonCasePayload(null), /Invalid/);
  assert.throws(() => parseRtonCasePayload([]), /Invalid/);
  assert.throws(() => parseRtonCasePayload({ case_label: 123, horizons: [], summary: 'ok' }), /case_label/);
  assert.throws(() => parseRtonCasePayload({ case_label: 'x', horizons: 'bad', summary: 'ok' }), /horizons/);
  assert.throws(() => parseRtonCasePayload({ case_label: 'x', horizons: [], summary: 5 }), /summary/);
  assert.throws(() => parseRtonCasePayload({
    case_label: 'x',
    summary: 's',
    horizons: [{ seconds: -1, evaluated: 0, possible: 0, robust: 0, unknown_anchors: 0 }],
  }), /horizon/i);
  assert.throws(() => parseRtonCasePayload({
    case_label: 'x',
    summary: 's',
    horizons: [null],
  }), /horizon/i);

  await h.document.fire('DOMContentLoaded');
  h.respondNext({
    case_label: '<img src=x onerror=alert(1)>',
    summary: '',
    horizons: [{ seconds: 0.4, evaluated: 0, possible: 0, robust: 0, unknown_anchors: 1 }],
  });
  await tick();
  assert.equal(h.elements.caseTitle.textContent, '<img src=x onerror=alert(1)>');
  assert.equal(h.elements.caseSummary.textContent, 'No summary provided for this case.');

  // Refresh with malformed payload surfaces error banner
  const refreshPromise = h.elements.caseRefreshBtn.fire('click');
  h.respondNext({ case_label: 'Missing horizons' }, 200);
  await refreshPromise;
  assert.equal(h.elements.caseErrorBanner.hidden, false);
  assert.match(h.elements.caseErrorText.textContent, /horizons/i);
});

// Behavioral checks of the shipped controller, with synthetic DOM, fetch and clock.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const source = readFileSync(require('node:path').join(__dirname, '../static/js/payment-wait.js'), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));

async function page({form = true, storage = new Map(), handler} = {}) {
  let now = 0;
  let serial = 0;
  const timers = new Map();
  const calls = [];
  const redirects = [];
  const events = {};
  const element = () => ({dataset: {}, hidden: false, disabled: false, textContent: '',
    attributes: {}, listeners: {}, setAttribute(k, v) { this.attributes[k] = v; },
    addEventListener(k, fn) { this.listeners[k] = fn; }});
  const card = element();
  card.classList = {add() {}};
  const panel = element();
  panel.dataset = {statusUrl: '/status/', resultUrl: '/result/', attemptId: 'synthetic',
    slowMessage: 'Please do not pay again yet.', errorMessage: 'Unable to check. Do not pay again.'};
  panel.closest = () => card;
  const message = element();
  const button = element(); button.hidden = true;
  const captureForm = form ? element() : null;
  if (captureForm) {
    captureForm.action = '/capture/';
    captureForm.requestSubmit = () => captureForm.listeners.submit({preventDefault() {}});
  }
  const context = {document: {getElementById: id => ({'payment-wait': panel, 'payment-status': message,
      'payment-check': button, 'paypal-processing': captureForm})[id]},
    Date: {now: () => now}, Set, AbortController, FormData: class {},
    sessionStorage: {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value)},
    setTimeout: (fn, delay) => { const id = ++serial; timers.set(id, {fn, at: now + delay}); return id; },
    clearTimeout: id => timers.delete(id),
    window: {location: {replace: url => redirects.push(url)}, addEventListener: (key, fn) => { events[key] = fn; }},
    fetch: async (url, options) => {
      calls.push({url, options});
      const value = handler ? await handler(url, options) : {state: 'pending'};
      return {ok: true, json: async () => value};
    }};
  vm.runInNewContext(source, context);
  await flush();
  const advance = async ms => {
    const end = now + ms;
    for (;;) {
      const next = [...timers].filter(([, value]) => value.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
      if (!next) break;
      now = next[1].at; timers.delete(next[0]); next[1].fn(); await flush();
    }
    now = end; await flush();
  };
  return {calls, redirects, captureForm, button, message, card, events, storage, advance,
    posts: () => calls.filter(call => call.options.method === 'POST')};
}

test('PayPal captures once after reading Pending, using same-origin fetch without navigation', async () => {
  const p = await page();
  assert.equal(p.calls[0].url, '/status/');
  assert.equal(p.posts().length, 1);
  p.captureForm.requestSubmit(); p.captureForm.requestSubmit(); await flush();
  assert.equal(p.posts().length, 1);
  assert.equal(p.posts()[0].options.credentials, 'same-origin');
  assert.equal(p.posts()[0].options.headers.Accept, 'application/json');
  assert.deepEqual(p.redirects, []);
});

test('Stripe return only polls GET and navigates only when server reports confirmed', async () => {
  let state = 'pending';
  const p = await page({form: false, handler: async () => ({state})});
  assert.equal(p.posts().length, 0); assert.deepEqual(p.redirects, []);
  state = 'confirmed'; await p.advance(5000);
  assert.deepEqual(p.redirects, ['/result/']);
  await p.advance(100000); assert.equal(p.calls.length, 2);
});

test('90 second deadline stops polling and manual double-click only reads status once', async () => {
  const p = await page();
  await p.advance(90000);
  assert.equal(p.message.textContent, 'Please do not pay again yet.');
  assert.equal(p.button.hidden, false);
  assert.equal(p.card.attributes['aria-busy'], 'false');
  const count = p.calls.length;
  await p.advance(90000); assert.equal(p.calls.length, count);
  p.button.listeners.click(); p.button.listeners.click(); await flush();
  assert.equal(p.calls.length, count + 1); assert.equal(p.posts().length, 1);
});

test('reload recovers persisted status without automatically resending capture', async () => {
  const first = await page();
  const second = await page({storage: first.storage});
  assert.equal(first.posts().length, 1); assert.equal(second.posts().length, 0);
  await second.advance(90000); second.button.listeners.click(); await flush();
  assert.equal(second.posts().length, 0);
});

test('connection failure exposes safe GET recovery and never automatically captures', async () => {
  let fail = true;
  const p = await page({handler: async () => { if (fail) throw new Error('offline'); return {state: 'confirmed'}; }});
  assert.equal(p.button.hidden, false); assert.equal(p.button.disabled, false);
  assert.equal(p.posts().length, 0); assert.match(p.message.textContent, /Do not pay again/);
  fail = false; p.button.listeners.click(); await flush();
  assert.deepEqual(p.redirects, ['/result/']); assert.equal(p.posts().length, 0);
});

test('request timeout aborts hanging GET and restores safe controls', async () => {
  const p = await page({handler: (url, options) => new Promise((resolve, reject) => {
    options.signal.addEventListener('abort', () => reject(new Error('timeout')));
  })});
  await p.advance(8000);
  assert.equal(p.button.hidden, false); assert.equal(p.button.disabled, false);
  assert.equal(p.posts().length, 0);
});

test('lost capture response does not authorize another POST on repeated submit or reload', async () => {
  const p = await page({handler: async (url) => { if (url === '/capture/') throw new Error('lost response'); return {state: 'pending'}; }});
  p.captureForm.requestSubmit(); await flush(); assert.equal(p.posts().length, 1);
  assert.equal(p.button.hidden, false);
  p.button.listeners.click(); await flush(); assert.equal(p.posts().length, 1);
  const next = await page({storage: p.storage}); assert.equal(next.posts().length, 0);
});

test('terminal failed/cancelled/review/expired/refunded/superseded states never start a capture', async () => {
  for (const state of ['failed', 'cancelled', 'review', 'expired', 'refunded', 'superseded']) {
    const p = await page({handler: async () => ({state})});
    assert.equal(p.posts().length, 0); assert.deepEqual(p.redirects, ['/result/']);
  }
});

test('back-forward cache restoration performs GET only', async () => {
  const p = await page();
  p.events.pagehide(); p.events.pageshow({persisted: true}); await flush();
  assert.equal(p.posts().length, 1);
  assert.equal(p.calls.at(-1).url, '/status/');
});

test('unknown server state never displays a fabricated success', async () => {
  const p = await page({handler: async () => ({state: 'unexpected'})});
  assert.deepEqual(p.redirects, []); assert.equal(p.posts().length, 0);
  assert.equal(p.button.hidden, false);
});

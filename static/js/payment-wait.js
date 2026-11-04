(() => {
  const panel = document.getElementById('payment-wait');
  if (!panel || panel.dataset.initialized) return;
  panel.dataset.initialized = '1';
  const message = document.getElementById('payment-status');
  const button = document.getElementById('payment-check');
  const form = document.getElementById('paypal-processing');
  const card = panel.closest('section');
  const deadline = Date.now() + 90000;
  const terminal = new Set(['confirmed', 'failed', 'cancelled', 'review', 'expired', 'refunded', 'superseded']);
  let timer;
  let checks = 0;
  let errors = 0;
  let checking = false;
  let stopped = false;
  let finished = false;
  let submitted = false;
  const storageKey = `ks-payment-capture:${panel.dataset.attemptId}`;
  card.setAttribute('aria-busy', 'true');

  const pause = (text) => {
    stopped = true;
    clearTimeout(timer);
    card.classList.add('is-settled');
    card.setAttribute('aria-busy', 'false');
    message.textContent = text;
    button.hidden = false;
  };
  const request = async (url, options = {}, timeout = 8000) => {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), timeout);
    try {
      const response = await fetch(url, {credentials: 'same-origin', cache: 'no-store',
        redirect: 'error', ...options, signal: controller.signal});
      if (!response.ok) throw new Error('Payment status unavailable');
      return await response.json();
    } finally {
      clearTimeout(timeoutId);
    }
  };
  const apply = (data) => {
    if (!data || (data.state !== 'pending' && !terminal.has(data.state))) {
      throw new Error('Unknown payment status');
    }
    if (terminal.has(data.state)) {
      finished = true;
      stopped = true;
      clearTimeout(timer);
      // The destination comes from the rendered owner-only page, never a provider/query string.
      window.location.replace(panel.dataset.resultUrl);
    }
    return data.state;
  };
  const capture = async () => {
    if (!form || submitted || finished) return;
    submitted = true;
    try {
      if (sessionStorage.getItem(storageKey)) return;
      sessionStorage.setItem(storageKey, 'submitted');
    } catch (error) { /* Backend locking and idempotency also protect storage-disabled browsers. */ }
    try {
      const body = new FormData(form);
      const data = await request(form.action, {method: 'POST', body,
        headers: {'Accept': 'application/json'}}, 45000);
      apply(data);
    } catch (error) {
      if (!finished) pause(panel.dataset.errorMessage);
    }
  };
  if (form) form.addEventListener('submit', (event) => {
    event.preventDefault();
    capture();
  });

  const check = async (manual = false, initial = false) => {
    if (checking || finished) return;
    if (!manual && (stopped || checks >= 18 || Date.now() >= deadline)) {
      if (!finished) pause(panel.dataset.slowMessage);
      return;
    }
    checking = true;
    button.disabled = true;
    checks += 1;
    try {
      const state = apply(await request(panel.dataset.statusUrl, {headers: {'Accept': 'application/json'}}));
      errors = 0;
      if (state === 'pending') {
        if (initial && form) form.requestSubmit();
        if (manual) message.textContent = panel.dataset.slowMessage;
      }
    } catch (error) {
      errors += 1;
      message.textContent = panel.dataset.errorMessage;
      button.hidden = false;
      if (errors >= 3 || manual || initial) pause(panel.dataset.errorMessage);
    } finally {
      checking = false;
      button.disabled = false;
      if (!stopped && !finished && !manual) timer = setTimeout(check, 5000);
    }
  };
  button.addEventListener('click', () => check(true));
  window.addEventListener('pagehide', () => { stopped = true; clearTimeout(timer); });
  window.addEventListener('pageshow', (event) => { if (event.persisted) check(true); });
  setTimeout(() => { if (!finished && !stopped) pause(panel.dataset.slowMessage); }, 90000);
  check(false, true);
})();

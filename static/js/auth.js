(() => {
  const form = document.querySelector('[data-auth-form]');
  if (!form) return;
  const errors = document.querySelector('.ks-auth-errors');
  if (errors) errors.focus();
  const reveal = form.querySelector('[data-reveal-password]');
  reveal?.addEventListener('click', () => {
    const showing = reveal.getAttribute('aria-pressed') !== 'true';
    form.querySelectorAll('input[autocomplete$="password"]').forEach(input => {
      input.type = showing ? 'text' : 'password';
    });
    reveal.setAttribute('aria-pressed', String(showing));
    reveal.textContent = showing ? reveal.dataset.hide : reveal.dataset.show;
  });
  const submit = form.querySelector('[type="submit"]');
  const label = submit?.textContent;
  const restore = () => {
    form.removeAttribute('aria-busy');
    if (submit) { submit.disabled = false; submit.textContent = label; }
  };
  form.addEventListener('submit', () => {
    form.setAttribute('aria-busy', 'true');
    if (submit) { submit.disabled = true; submit.textContent = submit.dataset.pending; }
    window.setTimeout(restore, 15000);
  });
  window.addEventListener('pageshow', () => {
    restore();
  });
})();

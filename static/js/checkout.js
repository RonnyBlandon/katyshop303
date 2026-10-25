(() => {
  const form = document.getElementById('ks-checkout-form');
  if (!form) return;

  const country = document.getElementById('select-country');
  const state = document.getElementById('select-state');
  const stateField = document.querySelector('.div-select-state');
  const cityLabel = document.getElementById('label-city');
  const updateCountry = () => {
    if (!country || !state || !stateField || !cityLabel) return;
    const us = country.value === 'United States';
    stateField.hidden = !us;
    state.required = us;
    cityLabel.textContent = country.value === 'Puerto Rico'
      ? cityLabel.dataset.municipalityLabel : cityLabel.dataset.cityLabel;
  };
  country?.addEventListener('change', updateCountry);
  updateCountry();

  const selected = document.getElementById('ks-selected-method');
  const updateMethod = () => {
    const choice = form.querySelector('input[name="payment_method"]:checked');
    if (choice && selected) selected.textContent = choice.closest('label')?.textContent.trim() || choice.value;
  };
  form.querySelectorAll('input[name="payment_method"]').forEach((choice) => {
    choice.addEventListener('change', updateMethod);
  });
  updateMethod();

  const csrf = form.querySelector('input[name="csrfmiddlewaretoken"]')?.value;
  const message = document.getElementById('ks-points-message');
  const saved = sessionStorage.getItem('ks-checkout-discount-updated');
  if (saved && message) {
    sessionStorage.removeItem('ks-checkout-discount-updated');
    message.textContent = message.dataset.updatedMessage;
    message.classList.add('is-success');
    message.hidden = false;
  }
  const report = (text) => {
    if (!message) return;
    message.textContent = text;
    message.classList.remove('is-success');
    message.hidden = false;
  };
  const requestDiscount = async (url, button) => {
    if (!csrf || button.dataset.busy === 'true') return;
    button.dataset.busy = 'true';
    button.disabled = true;
    let response;
    try {
      response = await fetch(url, {method: 'POST', credentials: 'same-origin',
        headers: {'X-CSRFToken': csrf, 'Accept': 'application/json'}});
    } catch (error) {
      report(message.dataset.networkMessage);
      button.dataset.busy = 'false';
      button.disabled = false;
      return;
    }
    try {
      const data = await response.json().catch(() => null);
      if (!response.ok || !data || data.error) {
        report(message.dataset.serverMessage);
        return;
      }
      sessionStorage.setItem('ks-checkout-discount-updated', 'true');
      window.location.reload();
    } finally {
      button.dataset.busy = 'false';
      button.disabled = false;
    }
  };

  const panel = document.getElementById('ks-points-panel');
  const toggle = document.getElementById('btn-apply-points');
  toggle?.addEventListener('click', () => {
    panel.hidden = !panel.hidden;
    toggle.setAttribute('aria-expanded', String(!panel.hidden));
    if (!panel.hidden) document.getElementById('redemption-points')?.focus();
  });
  document.querySelector('.btn-cancel-points')?.addEventListener('click', () => {
    panel.hidden = true;
    toggle.setAttribute('aria-expanded', 'false');
    toggle.focus();
  });
  const apply = document.querySelector('.btn-make-discount');
  apply?.addEventListener('click', () => {
    const input = document.getElementById('redemption-points');
    const points = Number(input.value);
    if (!Number.isSafeInteger(points) || points < Number(input.min) || points > Number(input.max)) {
      report(message.dataset.invalidMessage);
      input.focus();
      return;
    }
    requestDiscount(apply.dataset.urlTemplate.replace('999999999', String(points)), apply);
  });
  const remove = document.getElementById('remove-discount');
  remove?.addEventListener('click', () => requestDiscount(remove.dataset.url, remove));

  form.addEventListener('submit', (event) => {
    if (!form.checkValidity()) return;
    if (form.dataset.submitted === 'true') {
      event.preventDefault();
      return;
    }
    form.dataset.submitted = 'true';
    const button = form.querySelector('.ks-checkout-pay');
    if (button) {
      button.setAttribute('aria-disabled', 'true');
      button.textContent = button.dataset.processingLabel;
    }
  });
})();

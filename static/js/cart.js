(() => {
  const csrf = document.querySelector('#cart-csrf input[name="csrfmiddlewaretoken"]')?.value;
  const status = document.getElementById('cart-update-message');
  const savedMessage = sessionStorage.getItem('ks-cart-updated');
  if (savedMessage) {
    sessionStorage.removeItem('ks-cart-updated');
    if (status) {
      status.textContent = savedMessage;
      status.classList.add('is-success');
      status.hidden = false;
    }
  }
  const report = (message) => {
    if (!status) return;
    status.textContent = message;
    status.classList.remove('is-success');
    status.hidden = false;
    status.scrollIntoView({block: 'nearest'});
  };
  document.querySelectorAll('.ks-cart-quantity').forEach((controls) => {
    const input = controls.querySelector('.amount-product');
    controls.querySelectorAll('button[data-url-increase], button[data-url-decrease]').forEach((button) => {
      button.addEventListener('click', async () => {
        if (controls.dataset.busy === 'true' || !csrf) return;
        const url = button.dataset.urlIncrease || button.dataset.urlDecrease;
        controls.dataset.busy = 'true';
        controls.querySelectorAll('button').forEach((control) => { control.disabled = true; });
        let response;
        try {
          response = await fetch(url, {method: 'POST', credentials: 'same-origin',
            headers: {'X-CSRFToken': csrf, 'Accept': 'application/json'}});
        } catch (error) {
          report(controls.dataset.networkMessage);
          controls.dataset.busy = 'false';
          controls.querySelectorAll('button').forEach((control) => { control.disabled = false; });
          controls.querySelector('.decrease-product').disabled = Number(input.value) <= 1;
          controls.querySelector('.increase-product').disabled = Number(input.value) >= Number(input.max);
          return;
        }
        try {
          const data = await response.json().catch(() => null);
          if (!response.ok || !data?.success) {
            report(data?.error || controls.dataset.errorMessage);
            return;
          }
          sessionStorage.setItem('ks-cart-updated', controls.dataset.successMessage);
          window.location.reload();
        } finally {
          controls.dataset.busy = 'false';
          const value = Number(input.value);
          controls.querySelector('.decrease-product').disabled = value <= 1;
          controls.querySelector('.increase-product').disabled = value >= Number(input.max);
        }
      });
    });
  });
})();

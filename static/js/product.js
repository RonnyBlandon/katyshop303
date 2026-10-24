(() => {
  const mainImage = document.getElementById('ks-product-main-image');
  const thumbnails = document.querySelectorAll('.ks-product-thumb');
  thumbnails.forEach((button) => {
    button.addEventListener('click', () => {
      if (!mainImage) return;
      mainImage.src = button.dataset.imageUrl;
      mainImage.alt = button.dataset.imageAlt;
      thumbnails.forEach((thumb) => {
        const selected = thumb === button;
        thumb.classList.toggle('is-active', selected);
        thumb.setAttribute('aria-pressed', String(selected));
      });
    });
  });

  const quantity = document.getElementById('ks-product-quantity');
  document.querySelectorAll('[data-quantity-change]').forEach((button) => {
    button.addEventListener('click', () => {
      if (!quantity) return;
      const min = Number(quantity.min) || 1;
      const max = Number(quantity.max) || min;
      const current = Number.isInteger(Number(quantity.value)) ? Number(quantity.value) : min;
      quantity.value = String(Math.min(max, Math.max(min, current + Number(button.dataset.quantityChange))));
    });
  });

  const form = document.getElementById('ks-product-form');
  form?.addEventListener('submit', (event) => {
    if (!form.checkValidity()) return;
    if (form.dataset.submitted === 'true') {
      event.preventDefault();
      return;
    }
    form.dataset.submitted = 'true';
    const submit = form.querySelector('button[type="submit"]');
    if (submit) submit.setAttribute('aria-disabled', 'true');
  });
})();

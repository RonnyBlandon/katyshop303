(() => {
  const path = window.location.pathname.replace(/^\/(?:es|en)(?=\/)/, '');
  const activeId = path === '/' ? 'start'
    : /^\/(store|category|product)\//.test(path) ? 'store'
    : path === '/contact/' ? 'contact'
    : path === '/points-rules/' ? 'points-rules' : null;
  if (activeId) {
    const link = document.getElementById(activeId);
    if (link) {
      link.classList.add('active');
      link.setAttribute('aria-current', 'page');
    }
  }

  const menuButton = document.querySelector('.ks-menu-toggle');
  const menu = document.getElementById('ks-primary-nav');
  const closeMenu = () => {
    menu?.classList.remove('is-open');
    menuButton?.setAttribute('aria-expanded', 'false');
  };
  menuButton?.addEventListener('click', () => {
    const opened = menu.classList.toggle('is-open');
    menuButton.setAttribute('aria-expanded', String(opened));
  });

  const miniCart = document.getElementById('mini-cart');
  const cartButton = document.querySelector('.cart');
  const closeButton = miniCart?.querySelector('.mini-cart-close');
  let returnFocus = null;
  if (miniCart) miniCart.inert = true;
  const closeCart = () => {
    miniCart?.classList.remove('mini-cart-show');
    miniCart?.setAttribute('aria-hidden', 'true');
    if (miniCart) miniCart.inert = true;
    document.body.style.overflow = '';
    cartButton?.setAttribute('aria-expanded', 'false');
    returnFocus?.focus();
  };
  cartButton?.addEventListener('click', () => {
    if (miniCart?.classList.contains('mini-cart-show')) {
      closeCart();
      return;
    }
    closeMenu();
    returnFocus = document.activeElement;
    miniCart?.classList.add('mini-cart-show');
    miniCart?.setAttribute('aria-hidden', 'false');
    if (miniCart) miniCart.inert = false;
    document.body.style.overflow = 'hidden';
    cartButton.setAttribute('aria-expanded', 'true');
    closeButton?.focus();
  });
  closeButton?.addEventListener('click', closeCart);
  miniCart?.querySelector('.ks-mini-cart-backdrop')?.addEventListener('click', closeCart);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      if (miniCart?.classList.contains('mini-cart-show')) closeCart();
      closeMenu();
    } else if (event.key === 'Tab' && miniCart?.classList.contains('mini-cart-show')) {
      const focusable = [...miniCart.querySelectorAll('a, button:not(:disabled)')];
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    }
  });

  miniCart?.querySelectorAll('.product-remove').forEach((button) => {
    button.addEventListener('click', async () => {
      const token = document.querySelector('#cart-csrf input[name=csrfmiddlewaretoken]')?.value;
      if (!token) return;
      button.disabled = true;
      try {
        const response = await fetch(button.dataset.productId, {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'X-CSRFToken': token },
        });
        const result = await response.json();
        if (!response.ok || !result.delete_product) throw new Error('Cart update failed');
        window.location.reload();
      } catch {
        button.disabled = false;
      }
    });
  });
})();

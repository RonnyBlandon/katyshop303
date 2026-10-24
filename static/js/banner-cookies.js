(() => {
  const background = document.getElementById('background-cookies');
  const banner = document.getElementById('banner-cookies');
  const accept = document.getElementById('btn-accept-cookies');
  const minimize = banner?.querySelector('.arrow-hide');
  if (!background || !banner || !accept || !minimize) return;

  window.dataLayer = window.dataLayer || [];
  if (localStorage.getItem('cookies-accepted')) {
    window.dataLayer.push({event: 'cookies-accepted'});
  } else {
    background.classList.add('active');
    if (sessionStorage.getItem('cookies-minimized') === 'true') {
      background.classList.add('is-minimized');
      banner.classList.add('is-minimized');
      minimize.setAttribute('aria-expanded', 'false');
      minimize.setAttribute('aria-label', minimize.dataset.expandLabel);
    }
  }

  accept.addEventListener('click', () => {
    localStorage.setItem('cookies-accepted', 'true');
    sessionStorage.removeItem('cookies-minimized');
    background.classList.remove('active', 'is-minimized');
    window.dataLayer.push({event: 'cookies-accepted'});
  });

  minimize.addEventListener('click', () => {
    const collapsed = banner.classList.toggle('is-minimized');
    background.classList.toggle('is-minimized', collapsed);
    sessionStorage.setItem('cookies-minimized', String(collapsed));
    minimize.setAttribute('aria-expanded', String(!collapsed));
    minimize.setAttribute('aria-label', collapsed
      ? minimize.dataset.expandLabel : minimize.dataset.minimizeLabel);
  });
})();

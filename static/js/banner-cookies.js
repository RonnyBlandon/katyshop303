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
  }

  accept.addEventListener('click', () => {
    localStorage.setItem('cookies-accepted', 'true');
    background.classList.remove('active');
    window.dataLayer.push({event: 'cookies-accepted'});
  });

  minimize.addEventListener('click', () => {
    const collapsed = banner.classList.toggle('is-minimized');
    minimize.setAttribute('aria-expanded', String(!collapsed));
    minimize.setAttribute('aria-label', collapsed
      ? minimize.dataset.expandLabel : minimize.dataset.minimizeLabel);
  });
})();

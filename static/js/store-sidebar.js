(() => {
  const filter = document.querySelector('.ks-category-filter');
  const input = document.querySelector('.ks-category-search');
  if (!filter || !input) return;

  const mobile = window.matchMedia('(max-width: 900px)');
  if (mobile.matches) filter.open = false;
  mobile.addEventListener('change', (event) => { filter.open = !event.matches; });
  filter.querySelector('summary')?.addEventListener('click', (event) => {
    if (!mobile.matches) event.preventDefault();
  });

  const categories = [...filter.querySelectorAll('.ks-category-list-items li')];
  const noMatch = filter.querySelector('.ks-category-no-match');
  input.addEventListener('input', () => {
    const term = input.value.trim().toLocaleLowerCase();
    let visible = 0;
    for (const item of categories) {
      const match = item.textContent.toLocaleLowerCase().includes(term);
      item.hidden = !match;
      if (match) visible++;
    }
    if (noMatch) noMatch.hidden = visible !== 0;
  });
})();

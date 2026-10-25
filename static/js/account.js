(() => {
  const country = document.getElementById('select-country');
  const state = document.getElementById('select-state');
  const stateField = document.getElementById('account-state-field');
  const optional = document.getElementById('account-state-optional');
  const city = document.getElementById('label-city');
  if (!country || !state || !stateField || !city) return;
  function updateAddressFields() {
    const puertoRico = country.value === 'Puerto Rico';
    const requiredState = country.value === 'United States';
    stateField.hidden = puertoRico;
    state.required = requiredState;
    if (optional) optional.hidden = requiredState;
    city.textContent = puertoRico ? city.dataset.municipality : city.dataset.city;
  }
  country.addEventListener('change', updateAddressFields);
  updateAddressFields();
})();

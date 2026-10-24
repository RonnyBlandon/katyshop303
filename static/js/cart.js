const csrfToken = document.querySelector('#cart-csrf input[name=csrfmiddlewaretoken]')?.value;

async function updateCart(url, amountInput, change) {
    const response = await fetch(url, {
        method: 'POST',
        headers: {'X-CSRFToken': csrfToken},
        credentials: 'same-origin'
    });
    const data = await response.json();
    if (!response.ok || !data.success) {
        window.alert(data.error || 'Unable to update cart.');
        return;
    }
    amountInput.value = data.item_amount;
    const row = amountInput.closest('.list-cart');
    row.querySelector('.subtotal-product').textContent = '$' + data.item_subtotal;
    document.querySelector('.quantity-items').textContent = data.quantity_items;
    document.querySelector('.proceed-to-pay-quantity').textContent = data.quantity_items;
    document.getElementById('subtotal').textContent = '$' + data.cart_subtotal;
    document.getElementById('total').textContent = '$' + data.cart_total;
    const discount = document.querySelector('.discount');
    if (discount) discount.textContent = '$' + data.cart_discount;
}

document.querySelectorAll('.increase-product[data-url-increase]').forEach(button => {
    button.addEventListener('click', () => {
        const input = button.previousElementSibling;
        if (Number(input.value) < Number(input.max || 10)) {
            updateCart(button.dataset.urlIncrease, input, 1);
        }
    });
});

document.querySelectorAll('.decrease-product[data-url-decrease]').forEach(button => {
    button.addEventListener('click', () => {
        const input = button.nextElementSibling;
        if (Number(input.value) > 1) {
            updateCart(button.dataset.urlDecrease, input, -1);
        }
    });
});

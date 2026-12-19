let exotelTimer;
let exotelLoading = false;

function stopExotel() {
    clearInterval(exotelTimer);
    $('exotelCard').classList.add('hidden');
}

async function refreshExotel() {
    if (exotelLoading) return;
    exotelLoading = true;
    const button = $('exotelRefresh');
    const status = $('exotelStatus');
    const rows = $('exotelRows');
    button.disabled = true;
    rows.replaceChildren();
    status.textContent = 'Checking Exotel balances…';

    try {
        const connections = await api('GET', '/admin/exotel');
        for (const account of connections) {
            const row = rows.insertRow();
            const display = value => value === null ? '—' : value + ' ' + account.currency;
            for (const value of [account.name, account.phones.join(', ') || account.phones_status, display(account.balance),
                display(account.threshold), account.status]) {
                row.insertCell().textContent = value;
            }
            if (['Negative balance', 'Low balance'].includes(account.status)) {
                row.cells[4].className = 'badge badge-red';
            }
        }
        status.textContent = connections.length
            ? 'Last checked ' + new Date().toLocaleTimeString() + '. Refreshes every 5 minutes.'
            : 'No Exotel accounts are configured yet.';
    } catch {
        status.textContent = 'Could not refresh Exotel balances. Try again.';
    } finally {
        exotelLoading = false;
        button.disabled = false;
    }
}

const $ = id => document.getElementById(id);
let exotelLoading = false;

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
        const token = localStorage.getItem('adoptima_token');
        if (!token) {
            window.location.replace('/');
            return;
        }
        const response = await fetch('/api/exotel/balances', {
            headers: {Authorization: 'Bearer ' + token},
            cache: 'no-store'
        });
        if (response.status === 401 || response.status === 403) {
            window.location.replace('/');
            return;
        }
        if (!response.ok) throw new Error('Balance lookup failed');
        const connections = await response.json();
        for (const account of connections) {
            const row = rows.insertRow();
            const display = value => value === null ? '—' : new Intl.NumberFormat('en-IN', { style: 'currency', currency: account.currency }).format(value);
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

refreshExotel();
setInterval(refreshExotel, 300000);

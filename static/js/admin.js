const state = { requests: [], activities: [], filter: 'all' };
const $ = (id) => document.getElementById(id);

function esc(text) {
    return String(text ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
}

function toast(msg, isError = false) {
    const el = document.createElement('div');
    el.className = `toast ${isError ? 'error' : ''}`;
    el.textContent = msg;
    $('toastContainer')?.appendChild(el);
    setTimeout(() => el.remove(), 3000);
}

document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('[data-admin-filter]').forEach((btn) => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('[data-admin-filter]').forEach((b) => b.classList.remove('active'));
            btn.classList.add('active');
            state.filter = btn.dataset.adminFilter;
            renderRequests();
        });
    });

    $('adminRefreshBtn')?.addEventListener('click', loadAll);
    loadAll();
    setInterval(() => { if (!document.hidden) loadAll(); }, 15000);
});

async function loadAll() {
    await Promise.all([loadRequests(), loadActivities()]);
}

async function loadRequests() {
    try {
        const res = await fetch('/api/admin/reports');
        if (res.status === 401 || res.status === 403) { state.requests = []; state.activities = []; $('adminRequestsContainer').textContent = ''; $('adminActivitiesContainer').textContent = ''; location.replace('/admin'); return; }
        if (!res.ok) throw new Error(`Failed to load emergency requests (${res.status})`);
        state.requests = await res.json();
        $('adminStatTotal').textContent = state.requests.length;
        $('adminStatPending').textContent = state.requests.filter((r) => r.status === 'pending').length;
        $('adminStatActive').textContent = state.requests.filter((r) => r.status === 'in_progress').length;
        $('adminStatResolved').textContent = state.requests.filter((r) => r.status === 'resolved').length;
        renderRequests();
    } catch (err) {
        console.error('Failed to load emergency requests:', err);
        toast(err.message || 'Failed to load emergency requests', true);
    }
}

function renderRequests() {
    const list = state.requests.filter((r) => state.filter === 'all' || r.status === state.filter);
    $('adminRequestsContainer').innerHTML = list.length ? list.map((r) => `
        <div class="list-item">
            <div class="item-top">
                <span class="item-title">#${esc(r.id)} &mdash; ${esc((r.emergency_type || '').toUpperCase())}</span>
                <span class="badge badge-${esc(r.status || 'pending')}">${esc((r.status || 'pending').replace('_', ' ').toUpperCase())}</span>
            </div>
            <div class="item-sub">${esc(r.description)}</div>
            <div class="item-bottom">
                <span>${esc(r.address)} &middot; ${esc(r.username || 'Citizen')} (${esc(r.contact_phone || r.phone || '')})</span>
                <div class="btn-group">
                    <button type="button" class="btn btn-outline btn-sm" data-id="${r.id}" data-status="in_progress" ${r.status !== 'pending' ? 'disabled' : ''}>Assign</button>
                    <button type="button" class="btn btn-dark btn-sm" data-id="${r.id}" data-status="resolved" ${r.status !== 'in_progress' ? 'disabled' : ''}>Resolve</button>
                </div>
            </div>
        </div>
    `).join('') : '<div class="empty-box">No emergency requests found.</div>';

    $('adminRequestsContainer').querySelectorAll('[data-id]').forEach((btn) => {
        btn.addEventListener('click', async () => {
            try {
                const res = await fetch(`/api/emergency/${btn.dataset.id}`, {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ status: btn.dataset.status })
                });
                const result = await res.json();
                if (!res.ok) throw new Error(result.error || `Failed to update report (${res.status})`);
                toast(`Report #${btn.dataset.id} -> ${btn.dataset.status}`);
                loadAll();
            } catch (err) {
                console.error('Failed to update emergency request:', err);
                toast(err.message || 'Failed to update emergency request', true);
            }
        });
    });
}

async function loadActivities() {
    try {
        const res = await fetch('/api/activities');
        if (!res.ok) throw new Error(`Failed to load activity log (${res.status})`);
        state.activities = await res.json();
        $('adminActivitiesContainer').innerHTML = state.activities.length ? state.activities.map((a) => `
            <div class="list-item">
                <div class="item-top">
                    <span class="item-title">${esc(a.username)} (${esc(a.phone)})</span>
                    <span class="badge badge-resolved">${esc(a.activity_type)}</span>
                </div>
                <div class="item-bottom">
                    <span>User ID: ${esc(a.user_id ?? '-')}</span>
                    <span>${esc(a.timestamp)}</span>
                </div>
            </div>
        `).join('') : '<div class="empty-box">No activity recorded yet.</div>';
        } catch (err) {
            console.error('Failed to load activity log:', err);
            toast(err.message || 'Failed to load activity log', true);
        }
}

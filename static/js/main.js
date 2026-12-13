const CATEGORY_NAMES = {
    medical: 'Medical Emergency',
    fire: 'Fire Emergency',
    police: 'Police Assistance',
    accident: 'Road Accident',
    mechanic: 'Rescue Assistance',
    other: 'Other Emergency'
};

const state = {
    user: null,
    authMode: null,
    category: 'medical',
    lat: 12.9716,
    lng: 77.5946,
    map: null,
    marker: null,
    reportMarkers: new Map(),
    liveSocket: null,
    reconnectTimer: null,
    services: [],
    serviceStatus: 'idle',
    serviceRequest: 0,
    serviceFilter: 'all',
    reports: [],
    reportFilter: 'all'
};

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
    setTimeout(() => el.remove(), 3500);
}

function trackAction(action) { /* No client-side location tracking. */ }

// Start App
document.addEventListener('DOMContentLoaded', async () => {
    await checkSavedSession();
    setupCategories();
    setupMap();
    setupLiveUpdates();
    setupForm();
    setupFilters();
    setupAuthModal();
    loadServices();
    if (state.user) loadReports();
    trackAction('page_visit');

    if (new URLSearchParams(location.search).has('signin') && !state.user) openAuthModal();

});

// Categories
function setupCategories() {
    document.querySelectorAll('.category-card').forEach((btn) => {
        btn.addEventListener('click', () => setCategory(btn.dataset.category));
    });
    $('emergencyTypeSelect')?.addEventListener('change', (e) => setCategory(e.target.value));
}

function setCategory(cat) {
    state.category = cat;
    document.querySelectorAll('.category-card').forEach((button) => {
        button.classList.toggle('selected', button.dataset.category === cat);
    });
    if ($('emergencyTypeSelect')) $('emergencyTypeSelect').value = cat;
    if ($('selectedCategoryText')) {
        $('selectedCategoryText').textContent =
            document.querySelector(`.category-card[data-category="${cat}"]`)?.dataset.label || cat;
    }
    trackAction(`category_selected:${cat}`);
}

// Map & Location
function setupMap() {
    $('useCurrentLocationBtn')?.addEventListener('click', detectGPS);
    $('heroDetectGpsBtn')?.addEventListener('click', detectGPS);
    $('searchAddressBtn')?.addEventListener('click', searchAddress);
    if (!window.L || !$('emergencyMap')) {
        $('mapStatusMessage').textContent = 'Map unavailable. Enter address or coordinates manually.';
        return;
    }
    const map = L.map('emergencyMap').setView([state.lat, state.lng], 13);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19,
        attribution: '&copy; OpenStreetMap'
    }).addTo(map);
    state.map = map;
    state.marker = L.marker([state.lat, state.lng]).addTo(map);

    map.on('click', (e) => {
        setCoords(e.latlng.lat, e.latlng.lng, 'Map pin selected');
        reverseLookup(e.latlng.lat, e.latlng.lng);
    });

    $('recenterMapBtn')?.addEventListener('click', () => map.setView([state.lat, state.lng], 14));
}

function setCoords(lat, lng, statusMsg) {
    state.lat = Number(Number(lat).toFixed(6));
    state.lng = Number(Number(lng).toFixed(6));
    $('latitudeInput').value = state.lat;
    $('longitudeInput').value = state.lng;
    $('coordDisplay').textContent = `${state.lat.toFixed(4)}, ${state.lng.toFixed(4)}`;
    $('mapStatusMessage').textContent = statusMsg;
    $('heroLocStatusText').textContent = statusMsg;

    if (state.map) {
        if (!state.marker) state.marker = L.marker([state.lat, state.lng]).addTo(state.map);
        else state.marker.setLatLng([state.lat, state.lng]);
        state.map.setView([state.lat, state.lng], 15);
    }

    trackAction(`location_updated:${state.lat},${state.lng}`);
    loadServices();
}

function detectGPS() {
    if (!navigator.geolocation) return toast('Geolocation not supported', true);
    $('mapStatusMessage').textContent = 'Detecting GPS...';
    navigator.geolocation.getCurrentPosition(
        (pos) => {
            setCoords(pos.coords.latitude, pos.coords.longitude, 'Live GPS Locked');
            reverseLookup(pos.coords.latitude, pos.coords.longitude);
        },
        () => toast('Allow location or click the map', true),
        { enableHighAccuracy: true, timeout: 8000 }
    );
}

async function reverseLookup(lat, lng) {
    try {
        const res = await fetch(`https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=${lat}&lon=${lng}`);
        const data = await res.json();
        if (data?.display_name) $('addressInput').value = data.display_name;
    } catch {}
}

async function searchAddress() {
    const q = $('mapAddressSearchInput').value.trim();
    if (!q) return;
    try {
        const res = await fetch(`https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&q=${encodeURIComponent(q)}`);
        const hits = await res.json();
        if (hits.length > 0) {
            $('addressInput').value = hits[0].display_name;
            setCoords(hits[0].lat, hits[0].lon, 'Location found');
        } else {
            toast('Address not found. Select coordinates manually.', true);
        }
    } catch {
        toast('Address search unavailable. Select coordinates manually.', true);
    }
}

// Single Simple Emergency Form
function setupForm() {
    for (const id of ['latitudeInput', 'longitudeInput']) {
        $(id)?.addEventListener('change', () => {
            const coords = readServiceCoords();
            if (coords) setCoords(coords.lat, coords.lng, 'Manual coordinates selected');
            else loadServices();
        });
    }
    $('emergencyForm')?.addEventListener('submit', async (e) => {
        e.preventDefault();
        const address = $('addressInput').value.trim();
        const desc = $('descriptionInput').value.trim();
        const name = $('reporterNameInput').value.trim();
        const phone = $('contactPhoneInput').value.trim();

        if (!address || !desc || !name || !phone || !readServiceCoords()) {
            return toast('Please fill in all required fields', true);
        }

        $('submitEmergencyBtn').disabled = true;
        try {
            if (!state.user) {
                $('authUsername').value = name;
                $('authPhone').value = phone;
                openAuthModal();
                return toast('Verify OTP, then submit the report again');
            }
            const userId = state.user.id;

            const res = await fetch('/api/emergency', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    user_id: userId,
                    emergency_type: $('emergencyTypeSelect').value,
                    severity: $('severitySelect').value,
                    location_lat: Number($('latitudeInput').value),
                    location_lng: Number($('longitudeInput').value),
                    address,
                    description: desc,
                    contact_phone: phone
                })
            });
            const result = await res.json();
            if (!res.ok) throw new Error(result.error || 'Failed to save report');

            toast(`Report #${result.id} saved (prototype only)`);
            $('descriptionInput').value = '';
            loadReports();
            loadServices();
        } catch (err) {
            toast(err.message, true);
        } finally {
            $('submitEmergencyBtn').disabled = false;
        }
    });
}

// Nearby Services & Reports
function setupFilters() {
    $('serviceFilters')?.querySelectorAll('.chip').forEach((btn) => {
        btn.addEventListener('click', () => {
            $('serviceFilters').querySelectorAll('.chip').forEach((b) => b.classList.remove('active'));
            btn.classList.add('active');
            state.serviceFilter = btn.dataset.serviceFilter;
            renderServices();
        });
    });

    $('reportFilters')?.querySelectorAll('.chip').forEach((btn) => {
        btn.addEventListener('click', () => {
            $('reportFilters').querySelectorAll('.chip').forEach((b) => b.classList.remove('active'));
            btn.classList.add('active');
            state.reportFilter = btn.dataset.reportFilter;
            renderReports();
        });
    });

    $('refreshNearbyBtn')?.addEventListener('click', loadServices);
    $('refreshReportsBtn')?.addEventListener('click', loadReports);
}

function readServiceCoords() {
    if (!$('latitudeInput').value.trim() || !$('longitudeInput').value.trim()) return null;
    const lat = Number($('latitudeInput').value);
    const lng = Number($('longitudeInput').value);
    return Number.isFinite(lat) && Number.isFinite(lng) && Math.abs(lat) <= 90 && Math.abs(lng) <= 180 ? {lat, lng} : null;
}

async function loadServices() {
    const requestId = ++state.serviceRequest;
    const coords = readServiceCoords();
    state.services = [];
    $('statNearbyCount').textContent = '0';
    state.serviceStatus = coords ? 'loading' : 'invalid_location';
    renderServices();
    if (!coords) return;
    try {
        const res = await fetch(`/api/nearby-services?lat=${coords.lat}&lng=${coords.lng}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (requestId !== state.serviceRequest) return;
        state.services = data.services || [];
        state.serviceStatus = data.status || (state.services.length ? 'ok' : 'empty');
        $('statNearbyCount').textContent = state.services.length;
        renderServices();
    } catch (err) {
        if (requestId !== state.serviceRequest) return;
        state.serviceStatus = 'unavailable';
        console.error('Nearby services:', err);
        renderServices();
    }
}

function renderServices() {
    const items = state.services.filter((s) =>
        state.serviceFilter === 'all' || (s.type || '').toLowerCase().includes(state.serviceFilter.toLowerCase())
    );
    const messages = {
        loading: 'Searching OpenStreetMap within 5 km. This may take a few seconds...',
        invalid_location: 'Use GPS, select a map pin, or enter latitude and longitude to find services.',
        unavailable: 'The online map directory is unavailable. Check your internet and press Refresh.',
        empty: 'No mapped emergency services found within 5 km.',
        ok: 'No mapped services match this category within 5 km.'
    };
    let html = items.length ? items.map((s) => `
        <div class="list-item">
            <div class="item-top">
                <span class="item-title">${esc(s.name)}</span>
                ${s.phone ? `<a href="tel:${esc(s.phone)}" class="btn btn-outline btn-sm">${esc(s.phone)}</a>` : `<span>Phone not listed</span>`}
            </div>
            <div class="item-sub">${esc(s.address)}</div>
            <div class="item-bottom">
                <span>${esc(s.type)}</span>
                <span>${esc(s.distance)} km (straight line)</span>
                ${Number.isFinite(s.lat) && Number.isFinite(s.lng) ? `<a href="https://www.google.com/maps/search/?api=1&amp;query=${s.lat}%2C${s.lng}" target="_blank" rel="noopener noreferrer">View on map</a>` : ''}
            </div>
        </div>
    `).join('') : `<div class="empty-box">${esc(messages[state.serviceStatus] || messages.empty)}</div>`;
    const coords = readServiceCoords();
    if (coords && state.serviceStatus !== 'loading') {
        const types = [['Hospital', 'hospital'], ['Police', 'police station'], ['Fire', 'fire station']];
        html += `<div class="empty-box">Search Google Maps manually:<br>${types.map(([label, query]) => `<a class="btn btn-outline btn-sm" target="_blank" rel="noopener noreferrer" href="https://www.google.com/maps/search/?api=1&amp;query=${encodeURIComponent(query + ' near ' + coords.lat + ',' + coords.lng)}">${label}</a>`).join(' ')}<br><small>Map data may be incomplete. Do not rely on this directory for emergencies.</small></div>`;
    }
    $('nearbyServicesContainer').innerHTML = html;
}

async function loadReports() {
    if (!state.user) return;
    const currentId = state.user.id;
    try {
        const res = await fetch('/api/emergency-requests');
        if (state.user?.id !== currentId) return;
        if (res.status === 401) { clearSessionUI(); return; }
        if (!res.ok) throw new Error(`Failed to load emergency reports (${res.status})`);
        const records = await res.json();
        if (state.user?.id !== currentId) return;
        state.reports = records;
        $('statActiveReports').textContent = state.reports.filter((r) => r.status !== 'resolved').length;
        $('statResolvedReports').textContent = state.reports.filter((r) => r.status === 'resolved').length;
        renderReports();
        syncReportMarkers();
    } catch (err) {
        console.error('Failed to load emergency reports:', err);
    }
}

function renderReports() {
    const items = state.reports.filter((r) => {
        return state.reportFilter === 'all' || r.status === state.reportFilter;
    });

    $('reportsListContainer').innerHTML = items.length ? items.map((r) => `
        <div class="list-item">
            <div class="item-top">
                <span class="item-title">#${esc(r.id)} &mdash; ${esc(CATEGORY_NAMES[r.emergency_type] || r.emergency_type)}</span>
                <span class="badge badge-${esc(r.status || 'pending')}">${esc((r.status || 'pending').replace('_', ' ').toUpperCase())}</span>
            </div>
            <div class="item-sub">${esc(r.description)}</div>
            <div class="item-bottom">
                <span>${esc(r.address)}</span>
                <span>${esc(r.username || 'Citizen')}</span>
            </div>
        </div>
    `).join('') : '<div class="empty-box">No emergency reports yet.</div>';
}

function syncReportMarkers() {
    if (!state.map) return;

    const currentIds = new Set();
    state.reports.forEach((report) => {
        if (report.location_lat == null || report.location_lng == null) return;
        const lat = Number(report.location_lat);
        const lng = Number(report.location_lng);
        if (!Number.isFinite(lat) || !Number.isFinite(lng) || Math.abs(lat) > 90 || Math.abs(lng) > 180) return;

        const id = String(report.id);
        currentIds.add(id);
        const category = CATEGORY_NAMES[report.emergency_type] || report.emergency_type;
        const status = (report.status || 'pending').replace('_', ' ');
        const popup = `<strong>#${esc(id)} — ${esc(category)}</strong><br>${esc(status.toUpperCase())}`;
        let marker = state.reportMarkers.get(id);
        if (!marker) {
            marker = L.marker([lat, lng]).addTo(state.map);
            state.reportMarkers.set(id, marker);
        } else {
            marker.setLatLng([lat, lng]);
        }
        marker.bindPopup(popup);
    });

    state.reportMarkers.forEach((marker, id) => {
        if (!currentIds.has(id)) {
            state.map.removeLayer(marker);
            state.reportMarkers.delete(id);
        }
    });
}

function setupLiveUpdates() {
    $('liveUpdatesStatus').textContent = 'Status updates every 15 seconds';
    setInterval(() => { if (!document.hidden && state.user) loadReports(); }, 15000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshSession(); });
    window.addEventListener('pageshow', (e) => { if (e.persisted) refreshSession(); });
}

// Session & OTP Login
async function getServerSession() {
    const res = await fetch('/api/session', {credentials: 'same-origin', cache: 'no-store'});
    if (!res.ok) throw new Error('Could not check login. Please retry.');
    const data = await res.json();
    state.authMode = data.verification;
    return data.authenticated ? data.user : null;
}
function clearSessionUI() {
    state.user = null;
    state.reports = [];
    $('statActiveReports').textContent = '0';
    $('statResolvedReports').textContent = '0';
    $('reporterNameInput').value = '';
    $('contactPhoneInput').value = '';
    $('descriptionInput').value = '';
    renderReports(); syncReportMarkers(); renderUserUI();
}
async function checkSavedSession() {
    try { state.user = await getServerSession(); }
    catch { state.user = null; }
    try { localStorage.removeItem('seva_user'); } catch {}
    renderUserUI();
}
async function refreshSession() {
    try {
        const user = await getServerSession();
        if (!user) { if (state.user) clearSessionUI(); return; }
        if (state.user?.id !== user.id) clearSessionUI();
        state.user = user; renderUserUI(); loadReports();
    } catch { clearSessionUI(); }
}
function renderUserUI() {
    const loggedIn = Boolean(state.user);
    $('guestAuthArea')?.classList.toggle('hidden', loggedIn);
    $('userProfileArea')?.classList.toggle('hidden', !loggedIn);
    $('adminNavLink')?.classList.toggle('hidden', state.user?.role !== 'admin');
    if (loggedIn) {
        $('navUsername').textContent = state.user.username + (state.user.role === 'admin' ? ' (Admin)' : '');
        if (!$('reporterNameInput').value) $('reporterNameInput').value = state.user.username;
        if (!$('contactPhoneInput').value) $('contactPhoneInput').value = state.user.phone || '';
    }
}

function openAuthModal() {
    $('authModal')?.classList.remove('hidden');
    $('loginStepForm')?.classList.toggle('hidden', state.authMode !== 'local-test');
    $('firebaseLoginForm')?.classList.toggle('hidden', state.authMode !== 'firebase');
    if (state.authMode === 'firebase') initFirebaseForm();
    if (!state.authMode) toast('Could not check sign-in mode. Refresh and retry.', true);
    $('otpStepForm')?.classList.add('hidden');
    $('authStep1Error')?.classList.add('hidden');
    $('authStep2Error')?.classList.add('hidden');
}


let firebaseSetup;
function initFirebaseForm() {
    if (!firebaseSetup) {
        firebaseSetup = import('/static/js/firebase-login.js').then(m => m.setupFirebase({
            onSession: async (data) => {
                const verifiedUser = await getServerSession();
                if (!verifiedUser || verifiedUser.id !== data.user.id) throw new Error('Browser did not retain the session. Allow cookies and try again.');
                clearSessionUI(); state.user = verifiedUser;
                renderUserUI();
                $('authModal').classList.add('hidden');
                toast('Signed in successfully');
                if (state.user.role === 'admin' && new URLSearchParams(location.search).get('next') === 'admin') { location.assign('/admin'); return; }
                loadReports();
            }
        })).catch(() => {
            firebaseSetup = null;
            $('firebaseMessage').textContent = 'Authentication could not load. Close this dialog and reopen it to retry.';
        });
    }
}

function setupAuthModal() {
    $('openAuthModalBtn')?.addEventListener('click', openAuthModal);
    $('closeAuthModalBtn')?.addEventListener('click', () => $('authModal')?.classList.add('hidden'));
    $('backToLoginStepBtn')?.addEventListener('click', () => {
        $('otpStepForm')?.classList.add('hidden');
        $('loginStepForm')?.classList.remove('hidden');
    });

    $('loginStepForm')?.addEventListener('submit', async (e) => {
        e.preventDefault();
        const error = $('authStep1Error');
        const submitButton = $('loginStepForm').querySelector('[type="submit"]');
        error.classList.add('hidden');
        submitButton.disabled = true;
        try {
            const res = await fetch('/api/send-otp', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    username: $('authUsername').value.trim(),
                    phone: $('authPhone').value.trim(),
                    email: $('authEmail').value.trim()
                })
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.error || 'Could not send OTP');
            $('loginStepForm').classList.add('hidden');
            $('otpStepForm').classList.remove('hidden');
            $('authOtpInput').focus();
            $('otpStepForm').querySelector('.otp-hint').textContent = data.message;
            toast(data.message);
        } catch (err) {
            error.textContent = err.message || 'Could not send OTP. Please try again.';
            error.classList.remove('hidden');
        } finally {
            submitButton.disabled = false;
        }
    });

    $('otpStepForm')?.addEventListener('submit', async (e) => {
        e.preventDefault();
        const error = $('authStep2Error');
        const submitButton = $('otpStepForm').querySelector('[type="submit"]');
        error.classList.add('hidden');
        submitButton.disabled = true;
        try {
            const res = await fetch('/api/verify-otp', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ otp: $('authOtpInput').value.trim() })
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.error || 'Invalid OTP');

            const verifiedUser = await getServerSession();
            if (!verifiedUser || verifiedUser.id !== data.user.id) {
                clearSessionUI();
                $('otpStepForm').classList.add('hidden');
                $('loginStepForm').classList.remove('hidden');
                $('authStep1Error').textContent = 'Browser did not retain the session. Allow cookies for localhost and request a new OTP.';
                $('authStep1Error').classList.remove('hidden');
                return;
            }
            clearSessionUI(); state.user = verifiedUser;
            renderUserUI();
            $('authModal').classList.add('hidden');
            toast(`Welcome, ${state.user.username}`);
            if (state.user.role === 'admin' && new URLSearchParams(location.search).get('next') === 'admin') { location.assign('/admin'); return; }
            loadReports();
        } catch (err) {
            error.textContent = err.message || 'Could not verify OTP. Please try again.';
            error.classList.remove('hidden');
        } finally {
            submitButton.disabled = false;
        }
    });

    $('logoutBtn')?.addEventListener('click', async () => {
        if (state.user?.id) {
            const res = await fetch('/api/logout', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({})
            });
            if (!res.ok) return toast('Logout failed. Please retry.', true);
        }
        state.user = null;
        state.reports = []; renderReports(); syncReportMarkers();
        $('statActiveReports').textContent = '0'; $('statResolvedReports').textContent = '0';
        $('reporterNameInput').value = ''; $('contactPhoneInput').value = ''; $('descriptionInput').value = '';
        try { localStorage.removeItem('seva_user'); } catch {}
        renderUserUI();
        toast('Logged out');
    });
}

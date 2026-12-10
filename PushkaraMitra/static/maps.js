/* Live complaint map.
   1) Uses Leaflet (street map) when it can be loaded: local copy first, then CDN.
   2) If Leaflet is unavailable (offline / blocked) it draws a simple built-in plot of the complaints,
      so the page never ends up blank. */
let pmMap = null, pmMarkers = [], tileWarned = false;
const LEAFLET_SOURCES = [
  { js: '/static/vendor/leaflet/leaflet.js', css: '/static/vendor/leaflet/leaflet.css' },
  { js: 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.js', css: 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.css' }
];

function loadScript(src, ms = 6000) {
  return new Promise((ok, no) => {
    const s = document.createElement('script'), t = setTimeout(() => { s.remove(); no(new Error('timeout')); }, ms);
    s.src = src; s.onload = () => { clearTimeout(t); ok(); }; s.onerror = () => { clearTimeout(t); s.remove(); no(new Error('failed')); };
    document.head.appendChild(s);
  });
}
function loadCss(href) { if (document.querySelector(`link[href="${href}"]`)) return; const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = href; document.head.appendChild(l); }
async function ensureLeaflet() {
  if (window.L) return true;
  for (const src of LEAFLET_SOURCES) {
    try { await loadScript(src.js); if (window.L) { loadCss(src.css); return true; } } catch (e) { /* try next source */ }
  }
  return false;
}

const pinColor = c => ['Resolved', 'Closed'].includes(c.status) ? '#12b76a' : (c.priority === 'Critical' || c.priority === 'High') ? '#d92d20' : '#f79009';
const popupHtml = c => `<b>${esc(c.id)}</b><br>${esc(tm('catMap', c.category))}<br>${esc(tm('status', c.status))} · ${esc(tm('prioMap', c.priority))}<br>${esc(c.location || '')}`;
function setNote(text, cls) { const n = document.getElementById('mapmsg'); if (n) { n.textContent = text || ''; n.className = cls || ''; } }

async function loadComplaintMap() {
  const el = document.getElementById('complaintMap');
  if (!el) return;
  setNote('');
  let items = [];
  try {
    const r = await fetch('/api/map-points');
    if (!r.ok) throw new Error('bad response');
    items = (await r.json()).items || [];
  } catch (e) {
    setNote(t('mapLoadFail'), 'err');
    return;
  }
  if (await ensureLeaflet()) drawLeaflet(el, items); else drawFallback(el, items);
}

/* ---------- Leaflet (street map) ---------- */
function drawLeaflet(el, items) {
  if (!pmMap) {
    el.innerHTML = '';
    pmMap = L.map(el).setView([16.52, 80.63], 12);
    const tiles = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '&copy; OpenStreetMap contributors', maxZoom: 19 }).addTo(pmMap);
    tiles.on('tileerror', () => { if (!tileWarned) { tileWarned = true; setNote(t('mapNoTiles'), 'warning'); } });
    tiles.on('tileload', () => { if (tileWarned) { tileWarned = false; setNote(''); } });
  }
  pmMarkers.forEach(m => m.remove()); pmMarkers = [];
  const bounds = [];
  items.forEach(c => {
    const color = pinColor(c);
    const m = L.circleMarker([c.latitude, c.longitude], { radius: 9, color, fillColor: color, fillOpacity: .7 }).addTo(pmMap);
    m.bindPopup(popupHtml(c)); // esc() (from app.js) keeps user-supplied text from becoming HTML
    pmMarkers.push(m); bounds.push([c.latitude, c.longitude]);
  });
  if (bounds.length) pmMap.fitBounds(bounds, { padding: [30, 30], maxZoom: 15 });
  setTimeout(() => pmMap.invalidateSize(), 150);
}

/* ---------- built-in fallback plot (no libraries, no internet) ---------- */
function drawFallback(el, items) {
  pmMap = null; // so Leaflet is used again as soon as it becomes available
  el.innerHTML = '';
  if (!items.length) { el.innerHTML = '<p style="padding:20px">' + esc(t('mapNoGps')) + '</p>'; setNote(t('mapFallback'), 'warning'); return; }
  const W = 900, H = 520, pad = 50;
  let minLat = Math.min(...items.map(c => c.latitude)), maxLat = Math.max(...items.map(c => c.latitude));
  let minLon = Math.min(...items.map(c => c.longitude)), maxLon = Math.max(...items.map(c => c.longitude));
  if (maxLat - minLat < 0.002) { minLat -= 0.001; maxLat += 0.001; }
  if (maxLon - minLon < 0.002) { minLon -= 0.001; maxLon += 0.001; }
  const k = Math.cos(((minLat + maxLat) / 2) * Math.PI / 180);            // keep real-world proportions
  const spanX = (maxLon - minLon) * k, spanY = maxLat - minLat;
  const scale = Math.min((W - 2 * pad) / spanX, (H - 2 * pad) / spanY);
  const offX = (W - spanX * scale) / 2, offY = (H - spanY * scale) / 2;
  const X = lon => offX + (lon - minLon) * k * scale, Y = lat => H - offY - (lat - minLat) * scale;
  let g = '';
  for (let i = 0; i <= 4; i++) {
    const lat = minLat + spanY * i / 4, lon = minLon + (maxLon - minLon) * i / 4;
    g += `<line x1="${offX}" x2="${W - offX}" y1="${Y(lat)}" y2="${Y(lat)}" stroke="#d9e5e0"/><text x="6" y="${Y(lat) + 4}" font-size="13" fill="#84928d">${lat.toFixed(3)}°N</text>`;
    g += `<line y1="${offY}" y2="${H - offY}" x1="${X(lon)}" x2="${X(lon)}" stroke="#d9e5e0"/><text x="${X(lon)}" y="${H - 8}" font-size="13" fill="#84928d" text-anchor="middle">${lon.toFixed(3)}°E</text>`;
  }
  const dots = items.map((c, i) => `<circle data-i="${i}" cx="${X(c.longitude).toFixed(1)}" cy="${Y(c.latitude).toFixed(1)}" r="9" fill="${pinColor(c)}" fill-opacity=".7" stroke="${pinColor(c)}" stroke-width="2" tabindex="0" role="button" aria-label="${esc(c.id)} ${esc(c.category)}" style="cursor:pointer"><title>${esc(c.id)} · ${esc(tm('catMap', c.category))} · ${esc(tm('status', c.status))}</title></circle>`).join('');
  el.style.height = 'auto';
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%" style="display:block;background:#f3f8f5" role="img" aria-label="Plot of complaint locations">${g}${dots}</svg><div id="mapdetail" style="padding:14px 18px;background:white;border-top:1px solid var(--line);min-height:70px;font-size:16px">${esc(t('mapSelect'))}</div>`;
  const show = d => { document.getElementById('mapdetail').innerHTML = popupHtml(items[+d.dataset.i]); };
  el.querySelectorAll('circle').forEach(d => { d.onclick = () => show(d); d.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); show(d); } }; });
  setNote(t('mapFallback'), 'warning');
}

window.complaintMapRefresh = () => { if (document.getElementById('map').classList.contains('active')) loadComplaintMap(); };

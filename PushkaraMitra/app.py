"""Pushkara Mitra - Flask backend (hackathon prototype, hardened).

Run:  python app.py            (see README.md for setup)
"""
import argparse
import hmac
import json
import os
import random
import io
import secrets
import socket
import sqlite3
import threading
import time
import uuid
import zipfile
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

BASE = Path(__file__).resolve().parent


def load_env_file():
    """Tiny .env loader (no extra dependency). Real environment variables win."""
    p = BASE / '.env'
    if not p.is_file():
        return
    for line in p.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


load_env_file()  # must run before the modules below read the environment

from flask import Flask, render_template, request, jsonify, send_from_directory, send_file, session  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402
from ai_verification import verify_image  # noqa: E402
from duplicate_detection import find_possible_duplicate  # noqa: E402

app = Flask(__name__)
UP = BASE / 'uploads'
UP.mkdir(exist_ok=True)
DB = BASE / 'civicwatch.db'

app.config.update(
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,
    SECRET_KEY=os.getenv('CW_SECRET_KEY') or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.getenv('CW_HTTPS', '') == '1',
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)
Image.MAX_IMAGE_PIXELS = 50_000_000

if os.getenv('CW_BEHIND_PROXY', '') == '1':
    # Running behind a tunnel / reverse proxy (ngrok, Cloudflare Tunnel, nginx...): trust its forwarded headers
    # so client IPs (rate limiting) and https:// links are correct.
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

ADMIN_PASSWORD = os.getenv('CW_ADMIN_PASSWORD', '').strip()
PASSWORD_WAS_GENERATED = False
if not ADMIN_PASSWORD:
    ADMIN_PASSWORD = secrets.token_urlsafe(9)
    PASSWORD_WAS_GENERATED = True

ROUTES = {
    'Road damage': 'Roads & Transport', 'Streetlight / electricity': 'Electricity',
    'Water leakage': 'Water Supply', 'Garbage / sanitation': 'Sanitation',
    'Damaged public toilet': 'Public Facilities', 'Blocked footpath': 'Roads & Transport',
    'Waterlogging / flooding': 'Disaster Response', 'Damaged sign / signal': 'Traffic Police',
    'Other public issue': 'General Grievance'}
STATUSES = {'Received', 'Needs review', 'Verified', 'Assigned', 'In Progress', 'Resolved', 'Closed'}
REPORTERS = {'Citizen', 'Volunteer', 'Help-desk operator'}
FORMATS = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}
# Fields any visitor may see. Descriptions, photos, reporter type and AI output are staff-only.
PUBLIC_FIELDS = ('id', 'category', 'location', 'latitude', 'longitude', 'status',
                 'department', 'priority', 'created_at')


# ------------------------------------------------------------------ database
@contextmanager
def db():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def init_db():
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('''CREATE TABLE IF NOT EXISTS complaints(
            id TEXT PRIMARY KEY, category TEXT NOT NULL, description TEXT NOT NULL, location TEXT DEFAULT '',
            latitude REAL, longitude REAL, reporter_type TEXT DEFAULT 'Citizen', image TEXT DEFAULT '',
            status TEXT DEFAULT 'Received', department TEXT NOT NULL, created_at TEXT NOT NULL,
            ai_status TEXT DEFAULT 'not_run', ai_result TEXT DEFAULT '', possible_duplicate_of TEXT DEFAULT '',
            priority TEXT DEFAULT 'Medium', client_ref TEXT DEFAULT '')''')
        existing = {r['name'] for r in c.execute('PRAGMA table_info(complaints)')}
        for name, typ in {'ai_status': "TEXT DEFAULT 'not_run'", 'ai_result': "TEXT DEFAULT ''",
                          'possible_duplicate_of': "TEXT DEFAULT ''", 'priority': "TEXT DEFAULT 'Medium'",
                          'client_ref': "TEXT DEFAULT ''"}.items():
            if name not in existing:
                c.execute(f'ALTER TABLE complaints ADD COLUMN {name} {typ}')
        c.execute('''CREATE TABLE IF NOT EXISTS status_history(
            id INTEGER PRIMARY KEY AUTOINCREMENT, complaint_id TEXT NOT NULL, status TEXT NOT NULL,
            changed_at TEXT NOT NULL, changed_by TEXT NOT NULL)''')
        c.execute('CREATE INDEX IF NOT EXISTS idx_history_complaint ON status_history(complaint_id)')
        c.execute('CREATE INDEX IF NOT EXISTS idx_complaints_created ON complaints(created_at DESC)')
        c.execute('CREATE INDEX IF NOT EXISTS idx_complaints_category ON complaints(category)')
        c.execute('CREATE INDEX IF NOT EXISTS idx_complaints_status ON complaints(status)')
        c.execute('CREATE INDEX IF NOT EXISTS idx_complaints_location ON complaints(latitude,longitude)')
        # Makes offline-queue retries idempotent: the same queued report is never inserted twice.
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_complaints_client_ref ON complaints(client_ref) WHERE client_ref<>''")


init_db()


# ------------------------------------------------------------------ helpers
def now_iso():
    return datetime.now(timezone.utc).isoformat()


def priority_for(category, desc):
    text = (category + ' ' + desc).lower()
    if any(k in text for k in ['electric shock', 'live wire', 'fire', 'collapse', 'dangerous', 'injury', 'sparking']):
        return 'Critical'
    if category in ['Road damage', 'Waterlogging / flooding', 'Streetlight / electricity']:
        return 'High'
    if category in ['Garbage / sanitation', 'Water leakage', 'Damaged public toilet']:
        return 'Medium'
    return 'Low'


_hits = defaultdict(deque)
_hits_lock = threading.Lock()


def rate_limited(key, limit, window_s):
    now = time.time()
    with _hits_lock:
        q = _hits[key]
        while q and now - q[0] > window_s:
            q.popleft()
        if len(q) >= limit:
            return True
        q.append(now)
        return False


def is_admin():
    return bool(session.get('admin'))


def admin_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not is_admin():
            return jsonify(error='Staff sign-in required.'), 401
        return fn(*a, **kw)
    return wrapper


def shape(row, admin):
    d = dict(row)
    d.pop('client_ref', None)
    return d if admin else {k: d[k] for k in PUBLIC_FIELDS}


def parse_coords(form):
    la, lo = form.get('latitude', '').strip(), form.get('longitude', '').strip()
    if not la and not lo:
        return None, None
    lat, lon = float(la), float(lo)  # ValueError if either is missing/non-numeric
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError('out of range')
    return lat, lon


def save_image(file, cid):
    """Validate the upload is a real image, strip metadata (EXIF/GPS), cap size, save."""
    try:
        Image.open(file.stream).verify()
        file.stream.seek(0)
        img = Image.open(file.stream)
        fmt = img.format
        if fmt not in FORMATS:
            raise ValueError('format')
        img = ImageOps.exif_transpose(img)
        img.load()
    except Exception:
        raise ValueError('The photo could not be read. Use a valid JPG, PNG or WEBP image.')
    img.thumbnail((2000, 2000))
    if fmt == 'JPEG' and img.mode != 'RGB':
        img = img.convert('RGB')
    name = f'{cid}.{FORMATS[fmt]}'
    opts = {'quality': 85} if fmt in ('JPEG', 'WEBP') else {}
    img.save(UP / name, fmt, **opts)
    return name


def escape_like(s):
    return s.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


# ------------------------------------------------------------------ pages
@app.route('/')
def home():
    return render_template('index.html')


@app.route('/sw.js')
def service_worker():
    # Served from the site root so the worker controls "/" (a worker under /static/ could not).
    r = send_from_directory(app.static_folder, 'sw.js', mimetype='application/javascript')
    r.headers['Service-Worker-Allowed'] = '/'
    r.headers['Cache-Control'] = 'no-cache'
    return r


@app.route('/api/health')
def health():
    mp = os.getenv('CW_MODEL_PATH', '').strip()
    return jsonify(ok=True, database=DB.name, ai_model_configured=bool(mp and Path(mp).is_file()))


# ------------------------------------------------------------------ admin auth
@app.route('/api/admin/login', methods=['POST'])
def admin_login():
    if rate_limited('login:' + (request.remote_addr or '?'), 8, 300):
        return jsonify(error='Too many attempts. Wait a few minutes and try again.'), 429
    pw = str((request.get_json(silent=True) or {}).get('password', ''))
    if not hmac.compare_digest(pw.encode(), ADMIN_PASSWORD.encode()):
        return jsonify(error='Incorrect password.'), 401
    session.clear()
    session['admin'] = True
    session.permanent = True
    return jsonify(admin=True)


@app.route('/api/admin/logout', methods=['POST'])
def admin_logout():
    session.clear()
    return jsonify(admin=False)


@app.route('/api/admin/me')
def admin_me():
    return jsonify(admin=is_admin())


# ------------------------------------------------------------------ complaints
@app.route('/api/complaints', methods=['GET', 'POST'])
def complaints():
    if request.method == 'GET':
        page = max(1, request.args.get('page', 1, type=int))
        per_page = min(100, max(1, request.args.get('per_page', 50, type=int)))
        q = request.args.get('q', '').strip()[:100]
        status = request.args.get('status', '').strip()
        admin = is_admin()
        where, params = [], []
        if q:
            cols = ['id', 'category', 'location'] + (['description'] if admin else [])
            where.append('(' + ' OR '.join(f"{col} LIKE ? ESCAPE '\\'" for col in cols) + ')')
            params += [f'%{escape_like(q)}%'] * len(cols)
        if status:
            where.append('status=?')
            params.append(status)
        clause = (' WHERE ' + ' AND '.join(where)) if where else ''
        with db() as c:
            total = c.execute('SELECT COUNT(*) FROM complaints' + clause, params).fetchone()[0]
            rows = c.execute('SELECT * FROM complaints' + clause + ' ORDER BY created_at DESC LIMIT ? OFFSET ?',
                             params + [per_page, (page - 1) * per_page]).fetchall()
        return jsonify(items=[shape(r, admin) for r in rows], total=total, page=page, per_page=per_page,
                       pages=max(1, (total + per_page - 1) // per_page))

    # ---- POST: new complaint
    if rate_limited('submit:' + (request.remote_addr or '?'), 60, 600):
        return jsonify(error='Too many submissions from this network. Please try again shortly.'), 429
    f = request.form
    cat = f.get('category', '').strip()
    desc = f.get('description', '').strip()
    reporter = f.get('reporter_type', 'Citizen').strip()
    location = f.get('location', '').strip()[:200]
    client_ref = f.get('client_ref', '').strip()[:64]
    if cat not in ROUTES or not desc:
        return jsonify(error='Select a valid category and enter a description.'), 400
    if len(desc) > 2000:
        return jsonify(error='Description is too long (maximum 2000 characters).'), 400
    if reporter not in REPORTERS:
        reporter = 'Citizen'
    try:
        lat, lon = parse_coords(f)
    except (ValueError, TypeError):
        return jsonify(error='Invalid GPS coordinates.'), 400

    if client_ref:  # retry of a report that already reached the server -> return it, don't duplicate
        with db() as c:
            old = c.execute('SELECT * FROM complaints WHERE client_ref=?', (client_ref,)).fetchone()
        if old:
            try:
                ai = json.loads(old['ai_result'] or '{}')
            except ValueError:
                ai = {}
            return jsonify(id=old['id'], status=old['status'], department=old['department'],
                           priority=old['priority'], ai=ai, possible_duplicate=None, repeat=True), 200

    cid = 'PM-' + uuid.uuid4().hex[:10].upper()
    photo = request.files.get('photo')
    img_name = ''
    ai = {'enabled': False, 'status': 'not_run', 'message': 'No photo supplied.', 'detections': []}
    if photo and photo.filename:
        try:
            img_name = save_image(photo, cid)
        except ValueError as e:
            return jsonify(error=str(e)), 400
        ai = verify_image(str(UP / img_name), cat)

    department = ROUTES[cat]
    priority = priority_for(cat, desc)
    status = 'Needs review' if img_name else 'Received'
    try:
        with db() as c:
            duplicate = find_possible_duplicate(c, cat, lat, lon)
            c.execute('''INSERT INTO complaints(id,category,description,location,latitude,longitude,reporter_type,image,
                status,department,created_at,ai_status,ai_result,possible_duplicate_of,priority,client_ref)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                      (cid, cat, desc, location, lat, lon, reporter, img_name, status, department, now_iso(),
                       ai.get('status', 'not_run'), json.dumps(ai), duplicate['id'] if duplicate else '',
                       priority, client_ref))
            c.execute('INSERT INTO status_history(complaint_id,status,changed_at,changed_by) VALUES(?,?,?,?)',
                      (cid, status, now_iso(), 'system'))
    except Exception:
        if img_name:
            (UP / img_name).unlink(missing_ok=True)
        raise
    return jsonify(id=cid, status=status, department=department, priority=priority, ai=ai,
                   possible_duplicate=duplicate), 201


@app.route('/api/complaints/<cid>')
def one_complaint(cid):
    cid = cid.strip().upper()
    with db() as c:
        row = c.execute('SELECT * FROM complaints WHERE id=?', (cid,)).fetchone()
        hist = c.execute('SELECT status,changed_at FROM status_history WHERE complaint_id=? ORDER BY id',
                         (cid,)).fetchall()
    if not row:
        return jsonify(error='Complaint not found'), 404
    out = shape(row, is_admin())
    out['history'] = [dict(h) for h in hist]
    return jsonify(out)


@app.route('/api/complaints/<cid>/status', methods=['PATCH'])
@admin_required
def update_status(cid):
    s = (request.get_json(silent=True) or {}).get('status', '')
    if s not in STATUSES:
        return jsonify(error='Invalid status'), 400
    with db() as c:
        cur = c.execute('UPDATE complaints SET status=? WHERE id=?', (s, cid))
        if not cur.rowcount:
            return jsonify(error='Not found'), 404
        c.execute('INSERT INTO status_history(complaint_id,status,changed_at,changed_by) VALUES(?,?,?,?)',
                  (cid, s, now_iso(), 'staff'))
    return jsonify(id=cid, status=s)


@app.route('/api/stats')
def stats():
    with db() as c:
        total = c.execute('SELECT COUNT(*) FROM complaints').fetchone()[0]
        statuses = {r['status']: r['n'] for r in c.execute('SELECT status,COUNT(*) n FROM complaints GROUP BY status')}
        cats = [dict(r) for r in c.execute('SELECT category,COUNT(*) n FROM complaints GROUP BY category ORDER BY n DESC')]
        pri = {r['priority']: r['n'] for r in c.execute('SELECT priority,COUNT(*) n FROM complaints GROUP BY priority')}
    return jsonify(total=total, statuses=statuses, categories=cats, priorities=pri,
                   in_progress=statuses.get('Assigned', 0) + statuses.get('In Progress', 0),
                   resolved=statuses.get('Resolved', 0) + statuses.get('Closed', 0))


@app.route('/api/map-points')
def map_points():
    """Lightweight public feed for the map (no descriptions/photos). Newest 2000 with GPS."""
    with db() as c:
        rows = c.execute('''SELECT id,category,status,priority,location,latitude,longitude FROM complaints
                            WHERE latitude IS NOT NULL AND longitude IS NOT NULL
                            ORDER BY created_at DESC LIMIT 2000''').fetchall()
    return jsonify(items=[dict(r) for r in rows])


@app.route('/api/admin/export-photos')
@admin_required
def export_photos():
    """ZIP of staff-confirmed complaint photos (+ manifest.csv) to start an AI training set.
    Only complaints a human moved past 'Received'/'Needs review' are included. Photos are already
    stripped of EXIF/GPS, but check for faces / personal data before sharing or labelling them."""
    with db() as c:
        rows = c.execute("""SELECT id,category,image,status FROM complaints
                            WHERE image<>'' AND status NOT IN ('Received','Needs review')
                            ORDER BY created_at DESC LIMIT 5000""").fetchall()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        manifest = ['image,category,status']
        for r in rows:
            f = UP / r['image']
            if f.is_file():
                z.write(f, 'images/' + r['image'])
                manifest.append(f"{r['image']},\"{r['category']}\",{r['status']}")
        z.writestr('manifest.csv', '\n'.join(manifest))
    buf.seek(0)
    return send_file(buf, mimetype='application/zip', as_attachment=True, download_name='pushkara_mitra_training_photos.zip')


@app.route('/uploads/<path:name>')
@admin_required
def uploads(name):
    return send_from_directory(UP, name)  # photos may show people: staff only


# ------------------------------------------------------------------ errors
@app.errorhandler(413)
def too_large(_):
    return jsonify(error='Photo exceeds the 8 MB upload limit.'), 413


@app.errorhandler(404)
def not_found(_):
    if request.path.startswith('/api/'):
        return jsonify(error='Not found'), 404
    return 'Not found', 404


@app.errorhandler(500)
def server_error(_):
    return jsonify(error='Server error. Please try again.'), 500


# ------------------------------------------------------------------ demo data
def seed_demo(count):
    cats = list(ROUTES)
    rows = []
    for i in range(count):
        cat = random.choice(cats)
        created = (datetime.now(timezone.utc) - timedelta(minutes=random.randint(0, 60 * 24 * 30))).isoformat()
        rows.append(('PM-DEMO-' + uuid.uuid4().hex[:9].upper(), cat, 'Demonstration record: ' + cat,
                     'Demo location ' + str(i % 25 + 1), 16.50 + random.random() * .12, 80.60 + random.random() * .12,
                     'Demo data', '', random.choice(['Received', 'Needs review', 'Assigned', 'In Progress', 'Resolved']),
                     ROUTES[cat], created, random.choice(['Low', 'Medium', 'High', 'Critical'])))
    with db() as c:
        c.executemany('''INSERT INTO complaints(id,category,description,location,latitude,longitude,reporter_type,image,
            status,department,created_at,priority) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''', rows)
    print(f'Inserted {count} demo records. These are not real complaints.')


def clear_demo():
    with db() as c:
        n = c.execute("DELETE FROM complaints WHERE id LIKE 'PM-DEMO-%' OR id LIKE 'CW-DEMO-%'").rowcount
    print(f'Removed {n} demo records.')


def lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect(('10.255.255.255', 1))
            return sk.getsockname()[0]
    except OSError:
        return '127.0.0.1'


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', type=int, default=0, help='insert N fictional demo complaints')
    ap.add_argument('--clear-demo', action='store_true', help='delete all demo complaints')
    ap.add_argument('--host', default=os.getenv('CW_HOST', '127.0.0.1'))
    ap.add_argument('--port', type=int, default=int(os.getenv('CW_PORT', '5000')))
    ap.add_argument('--https', action='store_true', help='serve over HTTPS with a temporary self-signed certificate (needs: pip install cryptography)')
    ap.add_argument('--cert', default=os.getenv('CW_CERT', ''), help='path to a real/mkcert certificate (.pem); use with --key')
    ap.add_argument('--key', default=os.getenv('CW_KEY', ''), help='path to the certificate private key (.pem)')
    args = ap.parse_args()
    if args.clear_demo:
        clear_demo()
    if args.seed > 0:
        seed_demo(args.seed)
    if PASSWORD_WAS_GENERATED:
        print(f'\n  Staff password for this run: {ADMIN_PASSWORD}\n  (set CW_ADMIN_PASSWORD in .env to choose your own)\n')
    ssl_ctx = None
    if args.cert and args.key:
        ssl_ctx = (args.cert, args.key)
    elif args.https:
        try:
            import cryptography  # noqa: F401  (needed by Werkzeug to make the temporary certificate)
        except ImportError:
            raise SystemExit('HTTPS needs one extra package. Run:  pip install cryptography')
        ssl_ctx = 'adhoc'
    if ssl_ctx:
        app.config['SESSION_COOKIE_SECURE'] = True
    scheme = 'https' if ssl_ctx else 'http'
    shown = lan_ip() if args.host in ('0.0.0.0', '::') else args.host
    print(f'  Open: {scheme}://{shown}:{args.port}')
    if ssl_ctx == 'adhoc':
        print('  Self-signed certificate: the browser will warn once. Choose Advanced > Proceed. (GPS works; installing the app needs a trusted certificate - see README.)')
    app.run(host=args.host, port=args.port, debug=False, ssl_context=ssl_ctx)

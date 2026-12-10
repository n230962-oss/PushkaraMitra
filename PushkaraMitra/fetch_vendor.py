"""Download Leaflet into static/vendor/leaflet/ so the map library no longer depends on a CDN.
Run once while online:  python fetch_vendor.py
(Map *tiles* always need internet; without them the app still shows your complaint markers.)
"""
import urllib.request
from pathlib import Path

BASE = 'https://unpkg.com/leaflet@1.9.4/dist/'
FILES = ['leaflet.js', 'leaflet.css', 'images/layers.png', 'images/layers-2x.png', 'images/marker-icon.png',
         'images/marker-icon-2x.png', 'images/marker-shadow.png']
out = Path(__file__).resolve().parent / 'static' / 'vendor' / 'leaflet'
for name in FILES:
    dest = out / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(BASE + name, timeout=30) as r:
            dest.write_bytes(r.read())
        print('downloaded', name)
    except Exception as exc:
        print('FAILED', name, '-', exc)
print('Done. Restart the app; the map will now load Leaflet from /static/vendor/leaflet/.')

import math


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dp = math.radians(float(lat2) - float(lat1))
    dl = math.radians(float(lon2) - float(lon1))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def find_possible_duplicate(conn, category, lat, lon, radius_m=100):
    """Closest open complaint of the same category within radius_m metres, or None.

    Only a *hint* for staff: nothing is merged or deleted. Resolved/Closed reports are ignored,
    because a new report next to an old fixed one is probably a new problem.
    """
    if lat is None or lon is None:  # 0 is a valid coordinate, so test for None explicitly
        return None
    # Cheap bounding-box pre-filter (uses the lat/lon index), then exact distance.
    dlat = radius_m / 111320.0 * 1.5
    dlon = dlat / max(0.1, math.cos(math.radians(lat)))
    rows = conn.execute(
        """SELECT id,latitude,longitude,status FROM complaints
           WHERE category=? AND status NOT IN ('Resolved','Closed')
             AND latitude BETWEEN ? AND ? AND longitude BETWEEN ? AND ? LIMIT 300""",
        (category, lat - dlat, lat + dlat, lon - dlon, lon + dlon)).fetchall()
    best = None
    for row in rows:
        try:
            d = haversine_m(lat, lon, row['latitude'], row['longitude'])
        except (TypeError, ValueError):
            continue
        if d <= radius_m and (best is None or d < best['distance_m']):
            best = {'id': row['id'], 'distance_m': round(d), 'status': row['status']}
    return best

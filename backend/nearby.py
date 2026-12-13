import math, time, requests, threading

def distance_km(lat1, lon1, lat2, lon2):
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    return round(6371.0 * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0, 1 - a))), 2)


NEARBY_ENDPOINTS = (
    'https://overpass-api.de/api/interpreter',
    'https://overpass.private.coffee/api/interpreter',
)
ASIA_ENDPOINT = 'https://ovp.dresel.systems/api-as/interpreter'
nearby_cache = {}
cache_lock = threading.Lock()


def lookup_nearby(lat, lng):
    try:
        flat, flng = float(lat), float(lng)
        if not (-90 <= flat <= 90 and -180 <= flng <= 180):
            raise ValueError()
    except (TypeError, ValueError):
        return {'services': [], 'status': 'invalid_location'}
    # Round search coordinates (~100 m) before sending them to public map providers.
    flat, flng = round(flat, 3), round(flng, 3)
    key = (flat, flng)
    with cache_lock:
        cached = nearby_cache.get(key)
        if cached and time.monotonic() - cached[0] < (30 if cached[1]['status'] == 'unavailable' else 300):
            return cached[1]
    query = (f'[out:json][timeout:8][maxsize:16777216];('
             f'nwr["amenity"~"^(hospital|police|fire_station)$"](around:5000,{flat},{flng});'
             f'nwr["healthcare"="hospital"](around:5000,{flat},{flng});'
             ');out center;')
    # Regional provider covers India; global providers remain available elsewhere.
    endpoints = (ASIA_ENDPOINT, *NEARBY_ENDPOINTS) if 6 <= flat <= 38 and 68 <= flng <= 98 else NEARBY_ENDPOINTS
    for endpoint in endpoints:
        try:
            response = requests.post(endpoint, data={'data': query}, timeout=(3, 10),
                                     headers={'User-Agent': 'SevaPrototype/2.1 (https://seva-emergency-assistance.vercel.app)', 'Accept': 'application/json'})
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or payload.get('remark') or not isinstance(payload.get('elements'), list):
                raise ValueError('Incomplete map response')
            services = []
            for element in payload['elements']:
                if not isinstance(element, dict): continue
                tags = element.get('tags', {})
                if not isinstance(tags, dict): continue
                amenity = tags.get('amenity')
                if amenity not in ('hospital', 'police', 'fire_station'):
                    if tags.get('healthcare') != 'hospital':
                        continue
                    amenity = 'hospital'
                point = element.get('center', element)
                try:
                    slat, slng = float(point['lat']), float(point['lon'])
                    if not (-90 <= slat <= 90 and -180 <= slng <= 180):
                        continue
                except (KeyError, TypeError, ValueError):
                    continue
                dist = distance_km(flat, flng, slat, slng)
                if dist > 5: continue
                kind = amenity.replace('_', ' ').title()
                name = tags.get('name:en') or tags.get('name') or f'Unnamed {kind} (OSM)'
                address = ', '.join(dict.fromkeys(v for v in (tags.get('addr:housenumber'), tags.get('addr:street'), tags.get('addr:suburb'), tags.get('addr:city')) if v))
                services.append({'name': name, 'type': kind,
                                 'address': tags.get('addr:full') or address or 'Address not listed in OpenStreetMap',
                                 'phone': tags.get('phone') or tags.get('contact:phone') or '',
                                 'distance': dist,
                                 'lat': slat, 'lng': slng})
            services.sort(key=lambda x: x['distance'])
            selected, seen, counts = [], set(), {}
            for service in services:
                kind = service['type']
                identity = (kind, service['name'].casefold(), round(service['lat'], 4), round(service['lng'], 4))
                if identity in seen or counts.get(kind, 0) >= 5:
                    continue
                seen.add(identity)
                counts[kind] = counts.get(kind, 0) + 1
                selected.append(service)
            result = {'services': selected, 'status': 'ok' if selected else 'empty', 'radius_km': 5}
            with cache_lock:
                if len(nearby_cache) >= 128:
                    nearby_cache.clear()
                nearby_cache[key] = (time.monotonic(), result)
            print(f'[NEARBY] {len(selected)} results from {endpoint}', flush=True)
            return result
        except (requests.RequestException, ValueError, TypeError) as error:
            print(f'[NEARBY] {endpoint}: {type(error).__name__}', flush=True)
    result = {'services': [], 'status': 'unavailable', 'radius_km': 5}
    with cache_lock:
        if len(nearby_cache) >= 128: nearby_cache.clear()
        nearby_cache[key] = (time.monotonic(), result)
    return result


def fetch_nearby_services(lat=None, lng=None):
    return lookup_nearby(lat, lng)['services']



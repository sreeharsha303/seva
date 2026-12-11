import math, time, requests

def distance_km(lat1, lon1, lat2, lon2):
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    return round(6371.0 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 2)


NEARBY_ENDPOINTS = (
    'https://overpass-api.de/api/interpreter',
    'https://overpass.private.coffee/api/interpreter',
)
nearby_cache = {}


def lookup_nearby(lat, lng):
    try:
        flat, flng = float(lat), float(lng)
        if not (-90 <= flat <= 90 and -180 <= flng <= 180):
            raise ValueError()
    except (TypeError, ValueError):
        return {'services': [], 'status': 'invalid_location'}
    key = (round(flat, 5), round(flng, 5))
    cached = nearby_cache.get(key)
    if cached and time.monotonic() - cached[0] < 90:
        return cached[1]
    query = (f'[out:json][timeout:12];('
             f'nwr["amenity"~"^(hospital|police|fire_station)$"](around:5000,{flat},{flng});'
             f'nwr["healthcare"="hospital"](around:5000,{flat},{flng});'
             ');out center;')
    for endpoint in NEARBY_ENDPOINTS:
        try:
            response = requests.post(endpoint, data={'data': query}, timeout=(4, 18),
                                     headers={'User-Agent': 'SevaPrototype/2.0'})
            response.raise_for_status()
            payload = response.json()
            if payload.get('remark') or not isinstance(payload.get('elements'), list):
                raise ValueError('Incomplete map response')
            services = []
            for element in payload['elements']:
                tags = element.get('tags', {})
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
                kind = amenity.replace('_', ' ').title()
                name = tags.get('name:en') or tags.get('name') or f'Unnamed {kind} (OSM)'
                address = ', '.join(dict.fromkeys(v for v in (tags.get('addr:housenumber'), tags.get('addr:street'), tags.get('addr:suburb'), tags.get('addr:city')) if v))
                services.append({'name': name, 'type': kind,
                                 'address': tags.get('addr:full') or address or 'Address not listed in OpenStreetMap',
                                 'phone': tags.get('phone') or tags.get('contact:phone') or '',
                                 'distance': distance_km(flat, flng, slat, slng),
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
            if len(nearby_cache) >= 128:
                nearby_cache.clear()
            nearby_cache[key] = (time.monotonic(), result)
            print(f'[NEARBY] {len(selected)} results from {endpoint}', flush=True)
            return result
        except (requests.RequestException, ValueError, TypeError) as error:
            print(f'[NEARBY] {endpoint}: {error}', flush=True)
    return {'services': [], 'status': 'unavailable', 'radius_km': 5}


def fetch_nearby_services(lat=None, lng=None):
    return lookup_nearby(lat, lng)['services']



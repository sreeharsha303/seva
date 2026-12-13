"""Verify Firebase ID tokens using Google's published signing certificates."""
import time, threading, re
import requests
import jwt
from cryptography import x509

CERT_URL = 'https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com'
_lock = threading.Lock()
_keys = {}
_until = 0.0

class TokenRejected(Exception): pass
class ProviderUnavailable(Exception): pass

def signing_keys():
    global _keys, _until
    with _lock:
        if time.monotonic() >= _until:
            try:
                res = requests.get(CERT_URL, timeout=(3, 5))
                res.raise_for_status()
                values = res.json()
                if not isinstance(values, dict) or not values: raise ValueError('Missing certificates')
                keys = {kid: x509.load_pem_x509_certificate(pem.encode()).public_key() for kid, pem in values.items()}
                age = re.search(r'max-age=(\d+)', res.headers.get('Cache-Control', ''))
                _keys = keys
                _until = time.monotonic() + max(1, min(3600, int(age.group(1)) if age else 60))
            except Exception as exc:
                raise ProviderUnavailable() from exc
        return _keys

def verify_identity(raw, project):
    try:
        header = jwt.get_unverified_header(raw)
        kid = header.get('kid')
        if header.get('alg') != 'RS256' or not isinstance(kid, str) or not kid: raise TokenRejected()
        key = signing_keys().get(kid)
        if key is None: raise TokenRejected()
        claims = jwt.decode(raw, key, algorithms=['RS256'], audience=project,
            issuer='https://securetoken.google.com/' + project,
            options={'require': ['exp','iat','aud','iss','sub','auth_time','email','email_verified']})
        uid = claims['sub']
        email = claims['email']
        auth_time = claims['auth_time']
        provider = claims.get('firebase', {}).get('sign_in_provider')
        now = int(time.time())
        if not isinstance(uid, str) or not 1 <= len(uid) <= 128: raise TokenRejected()
        if not isinstance(email, str) or len(email) > 254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email): raise TokenRejected()
        if claims['email_verified'] is not True or provider not in ('google.com','password'): raise TokenRejected()
        if type(auth_time) is not int or not 0 <= now-auth_time <= 300: raise TokenRejected()
        return claims
    except (ProviderUnavailable, TokenRejected):
        raise
    except (jwt.PyJWTError, ValueError, TypeError, AttributeError, KeyError) as exc:
        raise TokenRejected() from exc

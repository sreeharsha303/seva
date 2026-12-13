"""Seva: verified-email, role-scoped emergency workflow prototype."""
import os, re, time, secrets, hashlib, hmac, sqlite3, logging, json
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import urlsplit
import requests
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse, FileResponse, RedirectResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict
from backend.nearby import lookup_nearby
from backend.firebase_auth import verify_identity, TokenRejected, ProviderUnavailable

ROOT=Path(__file__).resolve().parent
DB_URL=os.getenv('DATABASE_URL','')
CLOUD=bool(os.getenv('VERCEL') or os.getenv('SEVA_PRODUCTION')=='1')
DEV=os.getenv('SEVA_DEV_OTP')=='1' and not CLOUD
SECRET=os.getenv('SEVA_SECRET','')
ORIGIN=os.getenv('SEVA_ORIGIN','').rstrip('/')
ADMIN_EMAILS={x.strip().lower() for x in os.getenv('SEVA_ADMIN_EMAILS','').split(',') if x.strip()}
if not SECRET and DEV: SECRET=secrets.token_hex(32)
FIREBASE_PROJECT=os.getenv('FIREBASE_PROJECT_ID','')
FIREBASE_CONFIG=json.loads(os.getenv('FIREBASE_WEB_CONFIG','{}'))
if CLOUD and (not DB_URL or len(SECRET)<32 or not ORIGIN.startswith('https://')):
    raise RuntimeError('Cloud configuration incomplete: DATABASE_URL, SEVA_SECRET, SEVA_ORIGIN required')
if len(SECRET)<32: raise RuntimeError('Set SEVA_SECRET (at least 32 characters), or explicit local SEVA_DEV_OTP=1')
if not DEV and (not FIREBASE_PROJECT or FIREBASE_CONFIG.get('projectId')!=FIREBASE_PROJECT or not FIREBASE_CONFIG.get('apiKey') or not FIREBASE_CONFIG.get('authDomain')):
    raise RuntimeError('Firebase authentication configuration required')
SCHEMA=[
'''CREATE TABLE IF NOT EXISTS seva_users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, username TEXT NOT NULL, phone TEXT NOT NULL, verified_at BIGINT NOT NULL)''',
'''CREATE TABLE IF NOT EXISTS seva_challenges (id TEXT PRIMARY KEY, email TEXT NOT NULL, username TEXT NOT NULL, phone TEXT NOT NULL, digest TEXT NOT NULL, expires BIGINT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0)''',
'''CREATE TABLE IF NOT EXISTS seva_sessions (id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES seva_users(id), expires BIGINT NOT NULL)''',
'''CREATE TABLE IF NOT EXISTS seva_limits (id TEXT PRIMARY KEY, count INTEGER NOT NULL, expires BIGINT NOT NULL)''',
'''CREATE TABLE IF NOT EXISTS seva_reports (id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES seva_users(id), emergency_type TEXT NOT NULL, severity TEXT NOT NULL, location_lat DOUBLE PRECISION NOT NULL, location_lng DOUBLE PRECISION NOT NULL, address TEXT NOT NULL, description TEXT NOT NULL, contact_phone TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL)''',
'''CREATE TABLE IF NOT EXISTS seva_audit (id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES seva_users(id), activity_type TEXT NOT NULL, timestamp TEXT NOT NULL)''',
'CREATE INDEX IF NOT EXISTS seva_reports_owner ON seva_reports(user_id,created_at)',
'CREATE INDEX IF NOT EXISTS seva_sessions_expiry ON seva_sessions(expires)']

@contextmanager
def db():
    if DB_URL:
        import psycopg
        from psycopg.rows import dict_row
        conn=psycopg.connect(DB_URL, row_factory=dict_row, connect_timeout=8)
    else:
        conn=sqlite3.connect(os.getenv('SEVA_SQLITE_PATH',str(ROOT/'database'/'secure.sqlite3')), timeout=10)
        conn.row_factory=sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON'); conn.execute('BEGIN IMMEDIATE')
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback(); raise
    finally: conn.close()

def q(c, sql, args=()): return c.execute(sql if DB_URL else sql.replace('%s','?'),args)
def one(c, sql, args=()):
    r=q(c,sql,args).fetchone(); return dict(r) if r else None
def many(c,sql,args=()): return [dict(x) for x in q(c,sql,args).fetchall()]
def init():
    with db() as c:
        # Serialize first-time DDL across cloud instances.
        if DB_URL: q(c,'SELECT pg_advisory_xact_lock(62480621)')
        for sql in SCHEMA: q(c,sql)

def digest(value): return hmac.new(SECRET.encode(),value.encode(),hashlib.sha256).hexdigest()
def timestamp(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def token(): return secrets.token_urlsafe(32)
def audit(c,uid,action): q(c,'INSERT INTO seva_audit VALUES (%s,%s,%s,%s)',(token(),uid,action,timestamp()))
def rate(c,key,limit,window):
    now=int(time.time()); bucket=now//window
    k=digest('rate:'+key+':'+str(bucket)+':'+str(window))
    r=q(c,'INSERT INTO seva_limits (id,count,expires) VALUES (%s,1,%s) ON CONFLICT(id) DO UPDATE SET count=seva_limits.count+1 RETURNING count',(k,(bucket+1)*window)).fetchone()
    return r['count']<=limit

def cleanup(c,now):
    for table in ('seva_challenges','seva_sessions','seva_limits'): q(c,f'DELETE FROM {table} WHERE expires<=%s',(now,))

def role(email): return 'admin' if email in ADMIN_EMAILS else 'citizen'
def user(r):
    raw=r.cookies.get('seva_session','')
    if not raw or len(raw)>128: return None
    with db() as c:
        u=one(c,'SELECT u.id,u.username,u.email,u.phone FROM seva_sessions s JOIN seva_users u ON u.id=s.user_id WHERE s.id=%s AND s.expires>%s',(digest('session:'+raw),int(time.time())))
    if u: u['role']=role(u['email'])
    return u

def require(r,admin=False):
    u=user(r)
    if not u: raise HTTPException(401,'Sign in first')
    if admin and u['role']!='admin': raise HTTPException(403,'Admin access required')
    return u

def cookie(res,name,value,age): res.set_cookie(name,value,max_age=age,httponly=True,secure=CLOUD,samesite='lax',path='/')

def send_email(email,code):
    if not DEV: raise RuntimeError('Local OTP is disabled')
    print('LOCAL TEST OTP: '+code,flush=True)

class Input(BaseModel): model_config=ConfigDict(extra='ignore',str_strip_whitespace=True)
class Login(Input):
    username:str=Field(min_length=1,max_length=100)
    email:str=Field(min_length=3,max_length=254)
    phone:str=Field(default='',max_length=30)
class Verify(Input): otp:str=Field(pattern=r'^\d{6}$')
class FirebaseLogin(Input): id_token:str=Field(min_length=20,max_length=12000)
class Report(Input):
    emergency_type:str; severity:str
    location_lat:float=Field(ge=-90,le=90); location_lng:float=Field(ge=-180,le=180)
    address:str=Field(min_length=1,max_length=500); description:str=Field(min_length=1,max_length=2000)
    contact_phone:str=Field(min_length=3,max_length=30)
class Status(Input): status:str

app=FastAPI(title='Seva',docs_url=None,redoc_url=None,openapi_url=None)
init()
@app.middleware('http')
async def security(r:Request,call_next):
    # Mutations are JSON and must come from the configured same-origin page.
    if r.method in ('POST','PUT','PATCH','DELETE'):
        allowed=ORIGIN or 'http://127.0.0.1:8001'
        local={'http://localhost:8001','http://127.0.0.1:8001'} if not CLOUD else set()
        if r.headers.get('origin') not in ({allowed}|local): return JSONResponse({'error':'Origin rejected'},403)
        if r.headers.get('content-type','').split(';')[0]!='application/json': return JSONResponse({'error':'JSON required'},415)
        try:
            if int(r.headers.get('content-length','0'))>16384: return JSONResponse({'error':'Request too large'},413)
        except ValueError: return JSONResponse({'error':'Invalid length'},400)
    try: res=await call_next(r)
    except Exception:
        logging.error('Seva request failed'); res=JSONResponse({'error':'Service temporarily unavailable'},503)
    res.headers['Cache-Control']='no-store'
    res.headers['X-Content-Type-Options']='nosniff'; res.headers['X-Frame-Options']='DENY'; res.headers['Referrer-Policy']='strict-origin-when-cross-origin'
    res.headers['Permissions-Policy']='geolocation=(self), camera=(), microphone=()'
    res.headers['Content-Security-Policy']="default-src 'self'; script-src 'self' https://unpkg.com https://www.gstatic.com https://apis.google.com https://accounts.google.com; style-src 'self' 'unsafe-inline' https://unpkg.com https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: https://*.tile.openstreetmap.org https://unpkg.com; connect-src 'self' https://nominatim.openstreetmap.org https://*.googleapis.com https://www.gstatic.com https://apis.google.com https://accounts.google.com https://*.firebaseapp.com; frame-src https://*.firebaseapp.com https://accounts.google.com https://apis.google.com; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    if CLOUD: res.headers['Cross-Origin-Opener-Policy']='same-origin-allow-popups'
    if CLOUD: res.headers['Strict-Transport-Security']='max-age=31536000'
    return res
@app.exception_handler(HTTPException)
async def http_error(r,e): return JSONResponse({'error':str(e.detail)},e.status_code)
from fastapi.exceptions import RequestValidationError
@app.exception_handler(RequestValidationError)
async def validation_error(r,e): return JSONResponse({'error':'Invalid or missing form fields'},422)

@app.get('/')
def home(): return FileResponse(ROOT/'templates/index.html')
@app.get('/admin')
def admin(r:Request):
    u=user(r)
    if not u: return RedirectResponse('/?signin=1&next=admin',303)
    if u['role']!='admin':
        return HTMLResponse('''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>SEVA — Admin access</title><link rel="stylesheet" href="/static/css/style.css"><main class="container"><h1>Admin access required</h1><p>Your current account is not an authorized administrator. Return to SEVA, log out, and sign in with your authorized admin email.</p><a class="btn btn-dark" href="/">Return to SEVA</a></main></html>''',status_code=403)
    return FileResponse(ROOT/'templates/admin.html')
@app.get('/api/health')
def health():
    with db() as c: q(c,'SELECT 1').fetchone()
    return {'status':'ok','mode':'local-test' if DEV else 'firebase'}
@app.get('/api/session')
def session(r:Request):
    u=user(r); return {'authenticated':bool(u),'user':u,'verification':'local-test' if DEV else 'firebase'}
@app.get('/api/firebase-config')
def firebase_config():
    if DEV: raise HTTPException(404,'Firebase disabled in local test mode')
    return {k:FIREBASE_CONFIG[k] for k in ('apiKey','authDomain','projectId','appId','messagingSenderId','storageBucket') if k in FIREBASE_CONFIG}
@app.post('/api/send-otp')
def send(data:Login,r:Request):
    if not DEV: raise HTTPException(404,'Local OTP disabled')
    email=data.email.lower()
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email): raise HTTPException(400,'Enter a valid email')
    if data.phone and not re.fullmatch(r'[+\d ()-]{3,30}',data.phone): raise HTTPException(400,'Invalid contact number')
    now=int(time.time()); challenge=token(); code=f'{secrets.randbelow(1000000):06d}'
    # Use provider edge IP only on Vercel; otherwise direct peer.
    ip=(r.headers.get('x-vercel-forwarded-for','').split(',')[0].strip() if os.getenv('VERCEL') else '') or (r.client.host if r.client else 'unknown')
    with db() as c:
        cleanup(c,now)
        a=rate(c,'email:'+email,3,900); b=rate(c,'ip:'+ip,15,900); g=rate(c,'global-otp',120,3600)
        allowed=a and b and g
        if allowed:
            old=r.cookies.get('seva_challenge','')
            if old: q(c,'DELETE FROM seva_challenges WHERE id=%s',(digest('challenge:'+old),))
            q(c,'INSERT INTO seva_challenges VALUES (%s,%s,%s,%s,%s,%s,0)',(digest('challenge:'+challenge),email,data.username,data.phone,digest('otp:'+challenge+':'+code),now+300))
    if not allowed: raise HTTPException(429,'Too many codes requested. Try again later.')
    try: send_email(email,code)
    except Exception:
        with db() as c: q(c,'DELETE FROM seva_challenges WHERE id=%s',(digest('challenge:'+challenge),))
        raise HTTPException(503,'Email could not be delivered. Try again later.')
    res=JSONResponse({'message':'Code printed in local terminal' if DEV else 'Check your email for the verification code','verification':'local-test' if DEV else 'email'})
    cookie(res,'seva_challenge',challenge,300); return res
@app.post('/api/verify-otp')
def verify(data:Verify,r:Request):
    if not DEV: raise HTTPException(404,'Local OTP disabled')
    challenge=r.cookies.get('seva_challenge',''); now=int(time.time()); raw=token(); u=None
    if not challenge or len(challenge)>128: raise HTTPException(400,'Request a new code')
    cid=digest('challenge:'+challenge)
    with db() as c:
        # Atomic attempt update locks this challenge across concurrent workers.
        row=q(c,'UPDATE seva_challenges SET attempts=attempts+1 WHERE id=%s AND expires>%s AND attempts<5 RETURNING *',(cid,now)).fetchone()
        if row and hmac.compare_digest(row['digest'],digest('otp:'+challenge+':'+data.otp)):
            q(c,'DELETE FROM seva_challenges WHERE id=%s',(cid,))
            q(c,'INSERT INTO seva_users VALUES (%s,%s,%s,%s,%s) ON CONFLICT(email) DO UPDATE SET username=excluded.username,phone=excluded.phone,verified_at=excluded.verified_at',(token(),row['email'],row['username'],row['phone'],now))
            u=one(c,'SELECT id,email,username,phone FROM seva_users WHERE email=%s',(row['email'],)); u['role']=role(u['email'])
            old=r.cookies.get('seva_session','')
            if old: q(c,'DELETE FROM seva_sessions WHERE id=%s',(digest('session:'+old),))
            q(c,'INSERT INTO seva_sessions VALUES (%s,%s,%s)',(digest('session:'+raw),u['id'],now+43200)); audit(c,u['id'],'signed_in')
    if not u: raise HTTPException(400,'Invalid or expired code. Request a new code after five attempts.')
    res=JSONResponse({'user':u}); cookie(res,'seva_session',raw,43200); res.delete_cookie('seva_challenge',path='/'); return res
@app.post('/api/firebase-login')
def firebase_login(data:FirebaseLogin,r:Request):
    if DEV: raise HTTPException(404,'Firebase disabled in local test mode')
    now=int(time.time())
    ip=(r.headers.get('x-vercel-forwarded-for','').split(',')[0].strip() if os.getenv('VERCEL') else '') or (r.client.host if r.client else 'unknown')
    with db() as c:
        cleanup(c,now)
        allowed=rate(c,'firebase-ip:'+ip,30,300) and rate(c,'firebase-global',300,300)
    if not allowed: raise HTTPException(429,'Too many login attempts. Try again later.')
    try: claims=verify_identity(data.id_token,FIREBASE_PROJECT)
    except TokenRejected: raise HTTPException(401,'Sign in again with a verified email.')
    except ProviderUnavailable: raise HTTPException(503,'Identity service unavailable. Try again later.')
    email=claims['email'].lower()
    uid='fb:'+hashlib.sha256((FIREBASE_PROJECT+':'+claims['sub']).encode()).hexdigest()
    name=str(claims.get('name') or email.split('@')[0]).strip()[:100] or 'Citizen'
    raw=token()
    age=max(1,min(3600,int(claims['exp'])-now))
    with db() as c:
        existing=one(c,'SELECT id,email FROM seva_users WHERE email=%s OR id=%s',(email,uid))
        if existing and (existing['id']!=uid or existing['email']!=email):
            raise HTTPException(409,'Account identity changed. Contact the administrator.')
        q(c,'INSERT INTO seva_users VALUES (%s,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET username=excluded.username,verified_at=excluded.verified_at',(uid,email,name,'',now))
        u=one(c,'SELECT id,email,username,phone FROM seva_users WHERE id=%s',(uid,))
        u['role']=role(u['email'])
        old=r.cookies.get('seva_session','')
        if old: q(c,'DELETE FROM seva_sessions WHERE id=%s',(digest('session:'+old),))
        q(c,'INSERT INTO seva_sessions VALUES (%s,%s,%s)',(digest('session:'+raw),uid,now+age))
        audit(c,uid,'signed_in')
    res=JSONResponse({'user':u})
    cookie(res,'seva_session',raw,age)
    return res

@app.post('/api/logout')
def logout(r:Request):
    with db() as c: q(c,'DELETE FROM seva_sessions WHERE id=%s',(digest('session:'+r.cookies.get('seva_session','')),))
    res=JSONResponse({'message':'Signed out'}); res.delete_cookie('seva_session',path='/'); return res
@app.post('/api/track-action')
def track(): return {'message':'Client tracking disabled for privacy'}
@app.get('/api/emergency-requests')
def reports(r:Request):
    u=require(r); base='SELECT r.*,u.username FROM seva_reports r JOIN seva_users u ON r.user_id=u.id'
    with db() as c:
        return many(c,base+('' if u['role']=='admin' else ' WHERE r.user_id=%s')+' ORDER BY r.created_at DESC LIMIT 200',() if u['role']=='admin' else (u['id'],))
@app.get('/api/admin/reports')
def admin_reports(r:Request):
    require(r,True)
    with db() as c: return many(c,'SELECT r.*,u.username FROM seva_reports r JOIN seva_users u ON r.user_id=u.id ORDER BY r.created_at DESC LIMIT 200')
@app.post('/api/emergency',status_code=201)
def create(data:Report,r:Request):
    u=require(r)
    if data.emergency_type not in {'medical','fire','police','accident','mechanic','other'} or data.severity not in {'moderate','high','critical'}: raise HTTPException(400,'Invalid category or severity')
    if not re.fullmatch(r'[+\d ()-]{3,30}',data.contact_phone): raise HTTPException(400,'Invalid contact number')
    rid=secrets.token_hex(8)
    with db() as c:
        allowed=rate(c,'report:'+u['id'],20,3600)
        if allowed:
            q(c,'INSERT INTO seva_reports VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(rid,u['id'],data.emergency_type,data.severity,data.location_lat,data.location_lng,data.address,data.description,data.contact_phone,'pending',timestamp())); audit(c,u['id'],'report_created:'+rid)
    if not allowed: raise HTTPException(429,'Report limit reached')
    return {'id':rid,'message':'Prototype report saved. No responder contacted.'}
@app.put('/api/emergency/{rid}')
def update(rid:str,data:Status,r:Request):
    u=require(r,True)
    previous={'in_progress':'pending','resolved':'in_progress'}.get(data.status)
    if not previous: raise HTTPException(400,'Invalid status transition')
    with db() as c:
        changed=q(c,'UPDATE seva_reports SET status=%s WHERE id=%s AND status=%s',(data.status,rid,previous)).rowcount
        if changed!=1: raise HTTPException(409,'Report missing or status already changed')
        audit(c,u['id'],'status:'+rid+':'+data.status)
    return {'status':data.status,'message':'Updated prototype status'}
@app.get('/api/activities')
def activities(r:Request):
    require(r,True)
    with db() as c: return many(c,'SELECT a.*,u.username,u.phone FROM seva_audit a JOIN seva_users u ON a.user_id=u.id ORDER BY a.timestamp DESC LIMIT 100')
@app.get('/api/nearby-services')
def nearby(r:Request,lat:float,lng:float):
    if not (-90<=lat<=90 and -180<=lng<=180): raise HTTPException(400,'Invalid location')
    ip=(r.headers.get('x-vercel-forwarded-for','').split(',')[0].strip() if os.getenv('VERCEL') else '') or (r.client.host if r.client else 'unknown')
    with db() as c: allowed=rate(c,'map:'+ip,30,300) and rate(c,'global-map',200,300)
    if not allowed: raise HTTPException(429,'Map search limit reached')
    return lookup_nearby(lat,lng)
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')

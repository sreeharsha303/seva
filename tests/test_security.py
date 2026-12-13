import os, tempfile, unittest
from unittest.mock import patch
from pathlib import Path
from fastapi.testclient import TestClient
folder=tempfile.TemporaryDirectory()
os.environ.update(SEVA_DEV_OTP='1', SEVA_SECRET='test-secret-not-for-use-'+'x'*32,SEVA_SQLITE_PATH=str(Path(folder.name)/'test.sqlite3'),SEVA_ADMIN_EMAILS='admin@example.test')
import app as a
ORIGIN={'Origin':'http://localhost:8001'}

def client(): return TestClient(a.app,base_url='http://localhost:8001',headers=ORIGIN)
def login(c,email,phone='1234567890'):
    with patch.object(a,'send_email') as sender:
        r=c.post('/api/send-otp',json={'username':email.split('@')[0],'email':email,'phone':phone}); assert r.status_code==200,r.text
        code=sender.call_args.args[1]
    r=c.post('/api/verify-otp',json={'otp':code}); assert r.status_code==200,r.text
    return r.json()['user']

def report(**kw): return dict(dict(emergency_type='medical',severity='high',location_lat=12.9,location_lng=77.6,address='Fictional address',description='Test only',contact_phone='1234567890'),**kw)

class SecurityTests(unittest.TestCase):
    def setUp(self):
        with a.db() as d: a.q(d,"DELETE FROM seva_limits")
    def test_01_pages_and_anonymous(self):
        c=client(); self.assertEqual(c.get('/').status_code,200); self.assertEqual(c.get('/admin',follow_redirects=False).status_code,303); self.assertEqual(c.get('/api/emergency-requests').status_code,401); self.assertEqual(c.post('/api/emergency',json=report()).status_code,401); self.assertEqual(c.get('/api/activities').status_code,401)
    def test_02_email_validation_and_origin(self):
        c=client(); self.assertEqual(c.post('/api/send-otp',json={'username':'X','email':'invalid'}).status_code,400); self.assertEqual(c.post('/api/send-otp',json={'username':'X','email':'x@example.test'},headers={'Origin':'https://evil.example'}).status_code,403)
    def test_03_login_session_and_logout(self):
        c=client(); u=login(c,'first@example.test'); self.assertEqual(u['role'],'citizen'); self.assertTrue(c.get('/api/session').json()['authenticated']); self.assertEqual(c.get('/admin').status_code,403); self.assertEqual(c.get('/api/activities').status_code,403); self.assertEqual(c.post('/api/logout',json={}).status_code,200); self.assertFalse(c.get('/api/session').json()['authenticated'])
    def test_04_wrong_expired_replayed_codes(self):
        c=client()
        with patch.object(a,'send_email') as m:
            c.post('/api/send-otp',json={'username':'X','email':'second@example.test'}); code=m.call_args.args[1]
        wrong='111111' if code!='111111' else '222222'
        for _ in range(5): self.assertEqual(c.post('/api/verify-otp',json={'otp':wrong}).status_code,400)
        self.assertEqual(c.post('/api/verify-otp',json={'otp':code}).status_code,400)
        with patch.object(a,'send_email') as m:
            c.post('/api/send-otp',json={'username':'X','email':'third@example.test'}); code=m.call_args.args[1]
        with a.db() as d: a.q(d,'UPDATE seva_challenges SET expires=0')
        self.assertEqual(c.post('/api/verify-otp',json={'otp':code}).status_code,400)
        with patch.object(a,'send_email') as m:
            c.post('/api/send-otp',json={'username':'X','email':'fourth@example.test'}); code=m.call_args.args[1]
        raw=c.cookies.get('seva_challenge'); self.assertEqual(c.post('/api/verify-otp',json={'otp':code}).status_code,200)
        c.cookies.set('seva_challenge',raw); self.assertEqual(c.post('/api/verify-otp',json={'otp':code}).status_code,400)
    def test_05_citizen_isolation_and_admin_workflow(self):
        c,d,z=client(),client(),client(); u=login(c,'owner@example.test'); v=login(d,'other@example.test'); login(z,'admin@example.test');
        r=c.post('/api/emergency',json=report(user_id=v['id'])); self.assertEqual(r.status_code,201,r.text); rid=r.json()['id']; self.assertEqual(c.get('/api/emergency-requests').json()[0]['user_id'],u['id']); self.assertEqual(d.get('/api/emergency-requests').json(),[]); self.assertEqual(d.put('/api/emergency/'+rid,json={'status':'in_progress'}).status_code,403); self.assertEqual(z.get('/admin').status_code,200); self.assertEqual(z.put('/api/emergency/'+rid,json={'status':'resolved'}).status_code,409); self.assertEqual(z.put('/api/emergency/'+rid,json={'status':'in_progress'}).status_code,200); self.assertEqual(z.put('/api/emergency/'+rid,json={'status':'resolved'}).status_code,200); self.assertEqual(c.get('/api/emergency-requests').json()[0]['status'],'resolved'); self.assertTrue(z.get('/api/activities').json())
    def test_06_categories_and_validation(self):
        c=client(); login(c,'categories@example.test');
        for cat in ('medical','fire','police','accident','mechanic','other'):
            for severity in ('moderate','high','critical'): self.assertEqual(c.post('/api/emergency',json=report(emergency_type=cat,severity=severity)).status_code,201)
        for bad in [dict(location_lat=91),dict(address=''),dict(emergency_type='wrong'),dict(severity='bad')]: self.assertIn(c.post('/api/emergency',json=report(**bad)).status_code,(400,422))
    def test_07_nearby_and_fallback(self):
        c=client()
        with patch.object(a,'lookup_nearby',return_value={'status':'unavailable','services':[],'radius_km':5}): self.assertEqual(c.get('/api/nearby-services?lat=12.9&lng=77.6').json()['status'],'unavailable')
        self.assertEqual(c.get('/api/nearby-services?lat=91&lng=0').status_code,400)
    def test_08_rate_limit(self):
        c=client()
        with patch.object(a,'send_email'):
            for _ in range(3): self.assertEqual(c.post('/api/send-otp',json={'username':'X','email':'limit@example.test'}).status_code,200)
            self.assertEqual(c.post('/api/send-otp',json={'username':'X','email':'limit@example.test'}).status_code,429)
    def test_09_persistence_and_headers(self):
        c=client(); self.assertEqual(c.get('/api/health').json()['status'],'ok'); self.assertEqual(c.get('/').headers['x-frame-options'],'DENY'); a.init();
        with a.db() as d: self.assertGreaterEqual(a.one(d,'SELECT COUNT(*) AS n FROM seva_reports')['n'],19)
    def test_10_email_failure_no_challenge(self):
        c=client()
        # Different peer to avoid sharing the earlier IP rate bucket.
        with a.db() as d: a.q(d,'DELETE FROM seva_limits')
        with patch.object(a,'send_email',side_effect=RuntimeError('provider unavailable')):
            self.assertEqual(c.post('/api/send-otp',json={'username':'X','email':'fail@example.test'}).status_code,503)
        self.assertIsNone(c.cookies.get('seva_challenge'))
    def test_11_admin_cookie_and_navigation(self):
        c=client()
        with patch.object(a,'send_email') as m:
            sent=c.post('/api/send-otp',json={'username':'SEVA Admin','email':'admin@example.test'})
            code=m.call_args.args[1]
        self.assertIn('samesite=lax',sent.headers['set-cookie'].lower())
        verified=c.post('/api/verify-otp',json={'otp':code})
        self.assertEqual(verified.status_code,200)
        self.assertIn('samesite=lax',verified.headers['set-cookie'].lower())
        self.assertIn('httponly',verified.headers['set-cookie'].lower())
        self.assertEqual(c.get('/api/session').json()['user']['role'],'admin')
        self.assertEqual(c.get('/admin',headers={'Sec-Fetch-Site':'cross-site'}).status_code,200)
        self.assertEqual(c.get('/api/admin/reports').status_code,200)
    def test_12_admin_name_does_not_grant_permission(self):
        c=client()
        with patch.object(a,'send_email') as m:
            c.post('/api/send-otp',json={'username':'SEVA Admin','email':'notadmin@example.test'})
            code=m.call_args.args[1]
        self.assertEqual(c.post('/api/verify-otp',json={'otp':code}).json()['user']['role'],'citizen')
        self.assertEqual(c.get('/api/admin/reports').status_code,403)
        denied=c.get('/admin'); self.assertEqual(denied.status_code,403)
        self.assertIn('Return to SEVA',denied.text)
    def test_13_missing_cookie_and_admin_redirect(self):
        c=client(); login(c,'admin@example.test'); c.cookies.clear()
        self.assertFalse(c.get('/api/session').json()['authenticated'])
        r=c.get('/admin',follow_redirects=False)
        self.assertEqual(r.status_code,303); self.assertEqual(r.headers['location'],'/?signin=1&next=admin')
        self.assertEqual(c.get('/api/admin/reports').status_code,401)
    def test_14_cookie_does_not_weaken_origin_validation(self):
        c=client(); login(c,'admin@example.test')
        self.assertEqual(c.post('/api/logout',json={},headers={'Origin':'https://external.example'}).status_code,403)
        self.assertTrue(c.get('/api/session').json()['authenticated'])
if __name__=='__main__': unittest.main()

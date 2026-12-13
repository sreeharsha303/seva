import time
import unittest
from unittest.mock import patch
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from backend import firebase_auth as f
from test_security import a, client, report

PROJECT = 'test-project'

class FirebaseTokenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.other = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def claims(self, **kwargs):
        now = int(time.time())
        return dict(dict(iss='https://securetoken.google.com/'+PROJECT, aud=PROJECT,
            sub='test-user', iat=now, exp=now+600, auth_time=now-2,
            email='citizen@example.test', email_verified=True,
            firebase={'sign_in_provider':'password'}), **kwargs)

    def signed(self, claims, key=None, kid='test'):
        return jwt.encode(claims, key or self.key, algorithm='RS256', headers={'kid':kid})

    def test_valid_token(self):
        with patch.object(f,'signing_keys',return_value={'test':self.key.public_key()}):
            self.assertEqual(f.verify_identity(self.signed(self.claims()), PROJECT)['sub'],'test-user')

    def test_invalid_tokens(self):
        now=int(time.time())
        bad=[self.signed(self.claims(email_verified=False)),
             self.signed(self.claims(aud='other-project')),
             self.signed(self.claims(iss='https://invalid.example')),
             self.signed(self.claims(exp=now-1)),
             self.signed(self.claims(auth_time=now-600)),
             self.signed(self.claims(firebase={'sign_in_provider':'anonymous'})),
             self.signed(self.claims(),key=self.other),
             self.signed(self.claims(),kid='unknown'),
             jwt.encode(self.claims(),'not-a-public-key',algorithm='HS256',headers={'kid':'test'})]
        with patch.object(f,'signing_keys',return_value={'test':self.key.public_key()}):
            for token in bad:
                with self.subTest(token_type=token[:25]):
                    with self.assertRaises(f.TokenRejected): f.verify_identity(token, PROJECT)

    def test_endpoint_roles_privacy_and_otp_disabled(self):
        with a.db() as d: a.q(d,'DELETE FROM seva_limits')
        with patch.object(a,'DEV',False), patch.object(a,'FIREBASE_PROJECT',PROJECT), patch.object(f,'signing_keys',return_value={'test':self.key.public_key()}):
            citizen,other,admin=client(),client(),client()
            def login(c,**kwargs):
                return c.post('/api/firebase-login',json={'id_token':self.signed(self.claims(**kwargs))})
            self.assertEqual(citizen.post('/api/send-otp',json={'username':'Test','email':'someone@example.test'}).status_code,404)
            self.assertEqual(citizen.post('/api/verify-otp',json={'otp':'123456'}).status_code,404)
            self.assertEqual(login(citizen,email_verified=False).status_code,401)
            self.assertEqual(login(citizen,sub='firebase-citizen',email='firebase-citizen@example.test').json()['user']['role'],'citizen')
            self.assertEqual(login(other,sub='firebase-other',email='firebase-other@example.test').status_code,200)
            self.assertEqual(login(admin,sub='firebase-admin',email='firebase-admin@example.test').json()['user']['role'],'citizen')
            self.assertEqual(admin.get('/api/admin/reports').status_code,403)
            # Use a distinct configured administrator address; do not link legacy test users.
            with patch.object(a,'ADMIN_EMAILS',{'firebase-admin@example.test'}):
                self.assertEqual(admin.get('/api/admin/reports').status_code,200)
                self.assertEqual(citizen.get('/api/admin/reports').status_code,403)
                result=citizen.post('/api/emergency',json=report())
                self.assertEqual(result.status_code,201,result.text)
                rid=result.json()['id']
                self.assertEqual(other.get('/api/emergency-requests').json(),[])
                self.assertEqual(admin.put('/api/emergency/'+rid,json={'status':'in_progress'}).status_code,200)
                self.assertEqual(admin.put('/api/emergency/'+rid,json={'status':'resolved'}).status_code,200)
                self.assertEqual(citizen.get('/api/emergency-requests').json()[0]['status'],'resolved')
            self.assertEqual(citizen.post('/api/logout',json={}).status_code,200)
            self.assertFalse(citizen.get('/api/session').json()['authenticated'])

if __name__=='__main__': unittest.main()

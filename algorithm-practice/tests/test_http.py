import http.client,json,os,sys,tempfile,threading,unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import server,authgate

class Handler(server.Handler):
 def log_message(self,*args):pass
class HTTPTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory()
  cls.env=patch.dict(os.environ,{'PRACTICE_STATE_DIR':cls.tmp.name,'COURSE_PASSWORD_SALT':'01'*16,'COURSE_PASSWORD_HASH':authgate.password_digest('test-password','01'*16),'COURSE_SESSION_KEY':'02'*32},clear=True);cls.env.start()
  cls.http=ThreadingHTTPServer(('127.0.0.1',0),Handler);cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True);cls.thread.start()
 @classmethod
 def tearDownClass(cls):cls.http.shutdown();cls.http.server_close();cls.env.stop();cls.tmp.cleanup()
 def req(self,method,path,body=None,headers=None):
  c=http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=10);c.request(method,path,body,headers or {});r=c.getresponse();data=r.read();v=(r.status,dict(r.getheaders()),data);c.close();return v
 def test_login_and_private_api(self):
  self.assertEqual(self.req('GET','/api/problems')[0],401)
  self.assertEqual(self.req('GET','/')[0],303)
  self.assertEqual(self.req('POST','/login','password=test-password',{'Origin':'https://bad.example'})[0],403)
  st,h,_=self.req('POST','/login','password=test-password',{'Origin':'http://127.0.0.1:18910','Content-Type':'application/x-www-form-urlencoded'});self.assertEqual(st,303)
  cookie=h['Set-Cookie'];self.assertIn('Secure',cookie);self.assertIn('HttpOnly',cookie);self.assertIn('SameSite=Strict',cookie)
  self.assertEqual(self.req('GET','/api/problems',headers={'Cookie':cookie.split(';')[0]})[0],200)

 def test_pass_reset_and_reopen(self):
  origin={'Origin':'http://127.0.0.1:18910','Content-Type':'application/x-www-form-urlencoded'}
  st,h,_=self.req('POST','/login','password=test-password',origin);self.assertEqual(st,303)
  headers={'Origin':'http://127.0.0.1:18910','Content-Type':'application/json','Cookie':h['Set-Cookie'].split(';')[0]}
  with patch.object(server,'run_go',return_value={'status':'passed','message':'ok'}):
   st,_,_=self.req('POST','/api/run',json.dumps({'id':1,'code':'package main'}),headers);self.assertEqual(st,200)
  self.assertEqual(json.loads(self.req('GET','/api/progress',headers=headers)[2])['passed'],[1])
  with patch.object(server,'run_go',return_value={'status':'failed','message':'wrong'}):self.req('POST','/api/run',json.dumps({'id':1,'code':'package main'}),headers)
  self.assertEqual(json.loads(self.req('GET','/api/progress',headers=headers)[2])['passed'],[1])
  self.assertEqual(self.req('POST','/api/progress',json.dumps({'id':1,'passed':False}),headers)[0],200)
  self.assertEqual(json.loads(self.req('GET','/api/progress',headers=headers)[2])['passed'],[])
  self.assertEqual(self.req('POST','/api/progress',json.dumps({'id':1,'passed':True}),headers)[0],400)

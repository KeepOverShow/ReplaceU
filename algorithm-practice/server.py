#!/usr/bin/env python3
"""Local API for the practice site. Code execution requires an isolated Docker runner."""
import json, os, pathlib, re, secrets, sqlite3, subprocess, tempfile, threading, time
from http.cookies import SimpleCookie
from urllib.parse import parse_qs
import authgate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
ROOT=pathlib.Path(__file__).resolve().parent
CATALOG=json.loads((ROOT/'problems/catalog.json').read_text())['problems']
READY={int(p.stem):json.loads(p.read_text()) for p in (ROOT/'problems/ready').glob('*.json') if p.stem.isdigit()}
GATE=threading.BoundedSemaphore(1)
ORIGINS=set(os.environ.get('PRACTICE_ORIGINS','http://127.0.0.1:18910').split(','))
IMAGE=os.environ.get('PRACTICE_GO_IMAGE','public.ecr.aws/docker/library/golang:1.23-bookworm')
FAILURES=[]
LOGIN_LOCK=threading.Lock()

def progress_db():
    folder=pathlib.Path(os.environ.get('PRACTICE_STATE_DIR',str(ROOT/'data')))
    folder.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(str(folder/'progress.sqlite3'),timeout=10)
    db.execute('CREATE TABLE IF NOT EXISTS passed (id INTEGER PRIMARY KEY)')
    return db

def passed_ids():
    with progress_db() as db:return [row[0] for row in db.execute('SELECT id FROM passed ORDER BY id')]

def set_passed(pid,passed):
    with progress_db() as db:
        if passed:db.execute('INSERT OR IGNORE INTO passed(id) VALUES(?)',(pid,))
        else:db.execute('DELETE FROM passed WHERE id=?',(pid,))

def run_go(pid, code):
    if not GATE.acquire(False): return {'status':'busy','message':'当前有任务正在运行，请稍后重试。'}
    name='practice-'+secrets.token_hex(12)
    try:
        with tempfile.TemporaryDirectory(prefix='practice-go-') as tmp:
            os.chmod(tmp,0o755)
            for file,data in [('solution.go',code),('solution_test.go',READY[pid]['go_test'])]:
                p=pathlib.Path(tmp)/file;p.write_text(data);p.chmod(0o644)
            cmd=['docker','run','--rm','--name',name,'--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--pids-limit','64','--memory','768m','--cpus','1','--user','65534:65534','--tmpfs','/work:rw,exec,nosuid,nodev,size=320m,mode=1777','--mount',f'type=bind,src={tmp},dst=/src,readonly','--workdir','/src','--env','HOME=/work','--env','GOCACHE=/work/cache','--env','GOTMPDIR=/work','--env','GOPROXY=off','--env','GO111MODULE=off','--env','GOTOOLCHAIN=local','--env','CGO_ENABLED=0',IMAGE,'go','test','-timeout','8s','-v']
            try:
                proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
                output=bytearray(); exceeded=threading.Event()
                def collect():
                    while True:
                        chunk=proc.stdout.read(4096)
                        if not chunk: break
                        if len(output)+len(chunk)>12000:
                            output.extend(chunk[:max(0,12000-len(output))]);exceeded.set();proc.kill();break
                        output.extend(chunk)
                reader=threading.Thread(target=collect,daemon=True);reader.start()
                try: code_result=proc.wait(timeout=100)
                except subprocess.TimeoutExpired:
                    proc.kill();proc.wait();reader.join(2);return {'status':'timeout','message':'运行超时。'}
                reader.join(2);message=output.decode('utf-8','replace')
                if exceeded.is_set():return {'status':'failed','message':'输出超出限制，运行已终止。\n'+message}
                return {'status':'passed' if code_result==0 else 'failed','message':message or '运行失败。'}
            except FileNotFoundError:return {'status':'unavailable','message':'隔离运行环境不可用。'}
    finally:
        try:subprocess.run(['docker','rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
        except (FileNotFoundError,subprocess.TimeoutExpired):pass
        GATE.release()

class Handler(BaseHTTPRequestHandler):
    def reply(self,status,obj,kind='application/json; charset=utf-8'):
        data=(json.dumps(obj,ensure_ascii=False).encode() if kind.startswith('application/json') else obj)
        self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data)
    def authorized(self):
        try:
            cookies=SimpleCookie();cookies.load(self.headers.get('Cookie',''))
            return 'practice_session' in cookies and authgate.valid_session(cookies['practice_session'].value)
        except Exception:return False
    def require_auth(self):
        if not authgate.configured():self.reply(503,{'error':'认证配置不可用'});return False
        if self.authorized():return True
        if self.path.startswith('/api/'):self.reply(401,{'error':'请先登录'});return False
        self.send_response(303);self.send_header('Location','/algorithms/login');self.send_header('Content-Length','0');self.end_headers();return False
    def login_page(self,error=''):
        message='<p style="color:#ad3030">密码不正确，请重试。</p>' if error else ''
        html=('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>算法练习登录</title><style>body{font:16px system-ui;background:#f3f6f7;color:#17303d}main{max-width:360px;margin:12vh auto;background:white;padding:24px;border-radius:12px}input,button{box-sizing:border-box;width:100%;font-size:16px;padding:12px;margin-top:12px}button{background:#087968;color:white;border:0;border-radius:7px}</style><main><h1>算法练习</h1><p>请输入课程访问密码。</p>'+message+'<form method="post" action="/algorithms/login"><label>访问密码<input name="password" type="password" required></label><button>进入</button></form></main></html>')
        return self.reply(200,html.encode(),'text/html; charset=utf-8')
    def login(self):
        if not authgate.configured():return self.reply(503,{'error':'认证配置不可用'})
        if self.headers.get('Origin') not in ORIGINS:return self.reply(403,{'error':'来源不受信任'})
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<=4096:raise ValueError()
            fields=parse_qs(self.rfile.read(length).decode(),max_num_fields=3);password=fields.get('password',[''])[0]
        except (ValueError,UnicodeError):return self.reply(400,{'error':'请求格式不正确'})
        with LOGIN_LOCK:
            now=time.monotonic();FAILURES[:]=[x for x in FAILURES if now-x<60]
            if len(FAILURES)>=10:return self.reply(429,{'error':'尝试次数过多，请稍后重试'})
            if not authgate.verify_password(password):FAILURES.append(now);return self.login_page(True)
            FAILURES.clear()
        self.send_response(303);self.send_header('Location','/algorithms/');self.send_header('Set-Cookie','practice_session='+authgate.make_session()+'; Path=/algorithms/; Max-Age='+str(authgate.SESSION_SECONDS)+'; Secure; HttpOnly; SameSite=Strict');self.send_header('Content-Length','0');self.end_headers()
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=='/login':return self.login_page()
        if not self.require_auth():return
        if path in ('/','/index.html'):
            return self.reply(200,(ROOT/'static/index.html').read_bytes(),'text/html; charset=utf-8')
        if path=='/api/progress':
            try:return self.reply(200,{'passed':passed_ids()})
            except (OSError,sqlite3.Error):return self.reply(503,{'error':'进度暂时不可用'})
        if path=='/api/problems':return self.reply(200,[{**p,'ready':p['id'] in READY} for p in CATALOG])
        m=re.fullmatch(r'/api/problems/(\d+)',path)
        if m and int(m.group(1)) in READY:
            return self.reply(200,{k:v for k,v in READY[int(m.group(1))].items() if k!='go_test'})
        return self.reply(404,{'error':'题目不存在或尚未完成。'})
    def do_POST(self):
        if urlsplit(self.path).path=='/login':return self.login()
        if not self.require_auth():return
        path=urlsplit(self.path).path
        if path not in ('/api/run','/api/progress'):return self.reply(404,{'error':'not found'})
        if self.headers.get('Origin') not in ORIGINS:return self.reply(403,{'error':'来源不受信任'})
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length<1 or length>40000:raise ValueError()
            request=json.loads(self.rfile.read(length));pid=int(request['id'])
            if pid not in READY:raise ValueError()
            if path=='/api/run':
                code=request['code']
                if not isinstance(code,str) or not code.strip() or len(code.encode())>32000:raise ValueError()
            elif request.get('passed') is not False:raise ValueError()
        except (ValueError,KeyError,TypeError,UnicodeDecodeError,json.JSONDecodeError):return self.reply(400,{'error':'请求格式不正确'})
        if path=='/api/progress':
            try:set_passed(pid,False);return self.reply(200,{'passed':passed_ids()})
            except (OSError,sqlite3.Error):return self.reply(503,{'error':'无法保存进度，请重试'})
        result=run_go(pid,code)
        if result['status']=='passed':
            try:set_passed(pid,True)
            except (OSError,sqlite3.Error):result['progress_error']='测试通过，但进度保存失败。'
        return self.reply(200,result)
if __name__=='__main__':ThreadingHTTPServer(('127.0.0.1',int(os.getenv('PRACTICE_PORT','18910'))),Handler).serve_forever()

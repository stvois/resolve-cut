"""Separate HTTPS review surface. No local-control routes or filesystem paths are exposed."""
import hmac
import json
import re
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from . import lan_security as security
from . import scene_ids
from .web_catalog import approve

ASSETS=Path(__file__).with_name('web_assets')


def public_catalog(catalog):
    project=catalog['project'];rows=[]
    for row in catalog['scenes']:
        result={k:row[k] for k in ('number','name','status','revision','approved','approved_asset','confirmation_version','review_requested','review_request_version','review_busy','review_available','review_request')}
        for group in ('sources','finals'):
            result[group]=[{**{k:a[k] for k in ('id','name','format')},'duration_seconds':a.get('duration_seconds')} for a in row[group]]
        event=row.get('last_confirmation')
        result['last_confirmation']={k:event[k] for k in ('actor','approved','created')} if event else None
        result['job_phase']=row['job']['phase'] if row['job'] else None
        job=row.get('job')
        result['work']=({k:job.get(k) for k in ('phase','actor','progress','elapsed_seconds','failure_summary','paused','pause_requested','pause_reason')} if job else None)
        if result['work'] and not result['work']['actor']:result['work']['actor']=(row.get('team_job') or {}).get('actor')
        result['failed']=bool(row.get('failed'))
        result['assignee']=row.get('assignee')
        rows.append(result)
    return dict(project=dict(id=project['id'],name=project['name']),scenes=rows)


class Sharing:
    def __init__(self,app):
        self.app=app;self.store=app.store;security.init_schema(self.store)
        self.server=None;self.thread=None;self.fingerprint='';self.error='';self.ips=[];self.failures={};self.auth_lock=threading.Lock()

    def state(self):
        config=self.store.query('SELECT enabled,port FROM lan_settings WHERE id=1',one=True)
        return dict(enabled=bool(config['enabled']),running=self.server is not None,port=config['port'],
                    urls=[f'https://{ip}:{config["port"]}' for ip in self.ips],fingerprint=self.fingerprint,error=self.error,
                    users=security.users(self.store))

    def configure(self,enabled,port=8971):
        if type(enabled) is not bool or type(port) is not int or not 1024<=port<=65535:
            raise ValueError('공유 상태와 포트(1024~65535)를 확인하세요.')
        if enabled:
            if self.server and self.server.server_port==port:return self.state()
            self.stop()
            self.start(port)
            self.store.query('UPDATE lan_settings SET enabled=1,port=? WHERE id=1',(port,))
        else:
            self.store.query('UPDATE lan_settings SET enabled=0 WHERE id=1')
            self.store.query('DELETE FROM lan_sessions');self.stop()
        return self.state()

    def restore(self):
        config=self.store.query('SELECT * FROM lan_settings WHERE id=1',one=True)
        if config['enabled']:
            try:self.start(config['port'])
            except Exception as exc:self.error=str(exc)

    def start(self,port):
        self.ips=security.addresses()
        if not self.ips:raise ValueError('공유할 사설 IPv4 주소를 찾지 못했습니다. 내부 네트워크 연결을 확인하세요.')
        context,self.fingerprint=security.certificate(self.store.directory/'lan',self.ips)
        server=ThreadingHTTPServer(('0.0.0.0',port),make_handler(self))
        try:
            server.socket=context.wrap_socket(server.socket,server_side=True,do_handshake_on_connect=False)
            self.server=server;self.error=''
            self.thread=threading.Thread(target=server.serve_forever,daemon=True);self.thread.start()
        except Exception:server.server_close();raise

    def stop(self):
        if self.server:
            self.server.shutdown();self.server.server_close();self.thread.join(timeout=3)
            self.server=None;self.thread=None

    def login(self,ip,username,password):
        now=time.monotonic();key=(ip,str(username).strip().casefold()[:40])
        with self.auth_lock:
            # Bound both attempt storage and password-derivation concurrency.
            self.failures={k:[t for t in values if now-t<60] for k,values in self.failures.items() if values and now-values[-1]<60}
            attempts=self.failures.setdefault(key,[])
            ip_count=sum(len(v) for k,v in self.failures.items() if k[0]==ip)
            if len(attempts)>=8 or ip_count>=40:return None,429
            result=security.login(self.store,username,password)
            if result:self.failures.pop(key,None);return result,200
            attempts.append(now);return None,401


def make_handler(sharing):
    app=sharing.app
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(15);super().setup()

        def log_message(self,*args):pass

        def send(self,status,body,kind='application/json; charset=utf-8',cookie=None):
            if isinstance(body,(dict,list)):body=json.dumps(body,ensure_ascii=False).encode()
            if isinstance(body,str):body=body.encode()
            self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            if cookie:self.send_header('Set-Cookie',cookie)
            self.end_headers();self.wfile.write(body)

        def guard(self):
            if not security.private_address(self.client_address[0]):raise PermissionError('내부 네트워크에서만 접속할 수 있습니다.')
            host=self.headers.get('Host','')
            allowed={f'{ip}:{self.server.server_port}' for ip in [*sharing.ips,'127.0.0.1']}
            if host not in allowed:raise PermissionError('공유 화면에 표시된 IP 주소로 접속하세요.')
            origin=self.headers.get('Origin')
            if origin and origin!='https://'+host:raise PermissionError('다른 사이트의 요청은 허용하지 않습니다.')

        def token(self):
            try:
                cookie=SimpleCookie();cookie.load(self.headers.get('Cookie',''))
                return cookie['rc_lan'].value if 'rc_lan' in cookie else ''
            except Exception:return ''

        def user(self,write=False):
            user=security.session(sharing.store,self.token())
            if not user:raise PermissionError('로그인이 필요합니다.')
            if write and not hmac.compare_digest(self.headers.get('X-CSRF-Token',''),user['csrf']):
                raise PermissionError('로그인을 새로 확인하세요.')
            return user

        def authorized(self,user,project_id):
            if project_id not in user['projects']:raise PermissionError('이 프로젝트에 접근할 권한이 없습니다.')
            return app.store.project(project_id)

        def do_GET(self):
            try:
                self.guard();path=urlsplit(self.path).path
                if path=='/':self.send(200,(ASSETS/'share.html').read_bytes(),'text/html; charset=utf-8');return
                if path in ('/share.js','/app.css','/theme.js'):
                    self.send(200,(ASSETS/path[1:]).read_bytes(),'text/javascript; charset=utf-8' if path.endswith('.js') else 'text/css; charset=utf-8');return
                if path=='/health':self.send(200,dict(app='Resolve Cut LAN',version='0.17.0'));return
                user=self.user()
                if path=='/api/session':self.send(200,{k:user[k] for k in ('username','role','csrf')})
                elif path=='/api/projects':self.send(200,dict(projects=[dict(id=p['id'],name=p['name']) for p in app.store.projects() if p['id'] in user['projects']]))
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/state',path):
                    self.authorized(user,match[1]);self.send(200,public_catalog(app.catalog(match[1])))
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/thumb/([a-f0-9]{64})',path):
                    self.authorized(user,match[1]);self.send(200,app.thumbnail(match[1],match[2]),'image/jpeg')
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/audit',path):
                    self.authorized(user,match[1])
                    rows=app.store.query('SELECT scene,actor,approved,created FROM approval_events WHERE project_id=? ORDER BY id DESC LIMIT 100',(match[1],))
                    from . import team_sync
                    shared=team_sync.audit(app.store,match[1])
                    if shared is not None:
                        rows=[{k:e[k] for k in ('scene','actor','approved','created')} for e in shared]
                    self.send(200,dict(events=rows))
                else:self.send(404,dict(error='공유 화면에서 지원하지 않는 요청입니다.'))
            except PermissionError as exc:self.send(401 if str(exc)=='로그인이 필요합니다.' else 403,dict(error=str(exc)))
            except Exception:self.send(400,dict(error='요청한 상태를 확인할 수 없습니다. 작업 PC에서 확인하세요.'))

        def do_POST(self):
            try:
                self.guard();length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=8192 or self.headers.get_content_type()!='application/json':raise ValueError()
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict):raise ValueError()
                path=urlsplit(self.path).path
                if path=='/api/login':
                    result,status=sharing.login(self.client_address[0],body.get('username'),body.get('password'))
                    if not result:self.send(status,dict(error='로그인 정보를 확인하세요.' if status==401 else '잠시 후 다시 시도하세요.'));return
                    cookie='rc_lan='+result.pop('token')+'; Path=/; Max-Age=28800; Secure; HttpOnly; SameSite=Strict'
                    self.send(200,result,cookie=cookie);return
                user=self.user(write=True)
                if path=='/api/logout':
                    security.logout(app.store,self.token());self.send(200,dict(ok=True),cookie='rc_lan=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Strict')
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/scenes/([0-9]+[A-Za-z0-9_]*)/approve',path):
                    if user['role']!='reviewer':raise PermissionError('컨펌 변경 권한이 없습니다.')
                    with app.lock:
                        user=self.user(write=True);self.authorized(user,match[1])
                        if user['role']!='reviewer':raise PermissionError('컨펌 변경 권한이 없습니다.')
                        if type(body.get('approved')) is not bool or type(body.get('expected_version')) not in (int,float):raise ValueError()
                        try:
                            approve(app.store,match[1],scene_ids.require(match[2]),body.get('asset_id'),body.get('revision'),body['approved'],
                                    actor=user['username'],expected_version=body['expected_version'],expected_request_version=body.get('review_version'))
                        except ValueError:
                            self.send(409,dict(error='컨펌 요청·작업 상태 또는 4K 파일을 확인하세요. 새로고침 후 컨펌 요청된 결과만 컨펌할 수 있습니다.'));return
                        app.cache.pop(match[1],None)
                    self.send(200,dict(ok=True))
                else:self.send(404,dict(error='공유 화면에서 지원하지 않는 요청입니다.'))
            except PermissionError as exc:self.send(401 if str(exc)=='로그인이 필요합니다.' else 403,dict(error=str(exc)))
            except Exception:self.send(400,dict(error='요청을 처리할 수 없습니다. 입력을 확인하세요.'))
    return Handler

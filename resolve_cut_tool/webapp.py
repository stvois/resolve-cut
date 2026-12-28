"""Loopback owner application with a separately authenticated HTTPS LAN review surface."""
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from .core import program
from .web_catalog import Store, scan, choose_source, approve, ACTIVE, asset
from .web_jobs import coordinate, exclusive, providers, provider_command
from . import web_startup

ASSETS = Path(__file__).with_name('web_assets')


class Application:
    def __init__(self, directory=None):
        self.store = Store(directory)
        from . import preview
        preview.init(self.store)
        self.token = secrets.token_urlsafe(32)
        self.cache = {}; self.lock = threading.RLock()
        from .web_start_lock import StartLock
        self.start_lock=StartLock()
        self.thumbs = threading.Semaphore(2)
        self.stop = threading.Event()
        from .lan_share import Sharing
        self.sharing=Sharing(self)
        from .scene_chat import Chats
        self.chats=Chats(self)
        from .project_delete_lock import DeleteLock
        self.delete_lock=DeleteLock()
        from .demo import Demos
        self.demos=Demos(self)

    def catalog(self, key, fresh=False):
        with self.lock:
            old = self.cache.get(key)
            if fresh or not old or time.monotonic()-old[0] > 5:
                value = scan(self.store,key); self.cache[key] = (time.monotonic(),value)
            from .web_metadata import decorate
            from .web_progress import decorate as progress
            value=progress(decorate(self.store,self.cache[key][1]))
            from .web_state import result_folder
            for row in value['scenes']:
                if 'result_folder_available' not in row:row['result_folder_available']=bool(result_folder(value,row['number']))
            from . import lut_profiles
            value['luts']=lut_profiles.catalog(value['project']['root'])
            from . import preview
            value=preview.decorate(self.store,self.start_lock.decorate(self.store,value))
            if value['project'].get('demo'):
                value['demo']=self.demos.view(key)
            return value

    def scene_for_start(self,key,number):
        catalog=self.catalog(key,fresh=True)
        row=next((r for r in catalog["scenes"] if r["number"]==number),None)
        if not row:raise ValueError("등록된 씬이 아닙니다.")
        return catalog,row

    def thumbnail(self, project_id, asset_id):
        catalog = self.catalog(project_id)
        item = next((a for row in catalog['scenes'] for a in row['sources']+row['finals'] if a['id']==asset_id),None)
        if not item: raise ValueError('등록된 영상이 아닙니다.')
        current = asset(Path(item['path']),Path(catalog['project']['root']).resolve())
        folder = self.store.directory/'thumbnails'; folder.mkdir(exist_ok=True)
        target = folder/(current['id']+'-'+current['revision']+'.jpg')
        with self.thumbs:
            if not target.exists():
                # Decode a quarter-second in, then fall back to frame zero for short clips.
                for position in ('0.25','0'):
                    result = subprocess.run([program('ffmpeg'),'-v','error','-nostdin','-ss',position,'-i',current['path'],
                        '-frames:v','1','-vf','scale=384:216:force_original_aspect_ratio=decrease,pad=384:216:(ow-iw)/2:(oh-ih)/2',
                        '-threads','1','-f','image2pipe','-vcodec','mjpeg','pipe:1'],capture_output=True,timeout=25,
                        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    if result.returncode == 0 and result.stdout:
                        target.write_bytes(result.stdout); break
                if not target.exists(): raise ValueError('썸네일을 만들 수 없는 영상입니다.')
        return target.read_bytes()


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass

        def send(self,status,body,kind='application/json; charset=utf-8',disposition=None):
            if isinstance(body,(dict,list)):body=json.dumps(body,ensure_ascii=False).encode('utf-8')
            if isinstance(body,str):body=body.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            if disposition:self.send_header('Content-Disposition',disposition)
            self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            self.end_headers(); self.wfile.write(body)

        def guard(self, token=True):
            port=self.server.server_port
            allowed={f'127.0.0.1:{port}',f'localhost:{port}'}
            if self.headers.get('Host') not in allowed: raise PermissionError('로컬 호스트만 허용합니다.')
            origin=self.headers.get('Origin')
            if origin and origin not in {'http://'+host for host in allowed}: raise PermissionError('다른 사이트의 요청은 허용하지 않습니다.')
            supplied=self.headers.get('X-ResolveCut-Token') or parse_qs(urlsplit(self.path).query).get('token',[''])[0]
            if token and not hmac.compare_digest(supplied,app.token): raise PermissionError('웹앱을 다시 열어 주세요.')

        def do_GET(self):
            try:
                path=urlsplit(self.path).path
                self.guard(token=path not in ('/','/app.js','/chat.js','/demo.js','/monitor.js','/app.css','/theme.js','/health','/manual','/manual.html','/manual.css','/manual.js','/manual-download'))
                if path=='/':
                    self.send(200,(ASSETS/'index.html').read_text(encoding='utf-8').replace('__TOKEN__',app.token),'text/html; charset=utf-8')
                elif path in ('/manual','/manual.html'):
                    self.send(200,(ASSETS/'manual.html').read_bytes(),'text/html; charset=utf-8')
                elif path=='/manual-download':
                    from .manual_document import render,DOWNLOAD_NAME
                    from urllib.parse import quote
                    self.send(200,render(),'text/html; charset=utf-8',disposition="attachment; filename=ResolveCut_Manual.html; filename*=UTF-8''"+quote(DOWNLOAD_NAME))
                elif path in ('/app.js','/chat.js','/demo.js','/monitor.js','/app.css','/theme.js','/manual.css','/manual.js'):
                    self.send(200,(ASSETS/path[1:]).read_bytes(),'text/javascript; charset=utf-8' if path.endswith('.js') else 'text/css; charset=utf-8')
                elif path=='/health':self.send(200,dict(app='Resolve Cut',version='0.35.0'))
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/demo',path):
                    self.send(200,app.demos.view(match[1]))
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/demo-media/(claude|resolve)',path):
                    from .flow import stream
                    stream(self,app.demos.media(*match.groups()))
                elif match:=re.fullmatch(r'/api/jobs/([a-f0-9]{32})/monitor',path):
                    from .work_monitor import status
                    self.send(200,status(app.store,match[1]))
                elif match:=re.fullmatch(r'/api/jobs/([a-f0-9]{32})/monitor/([a-f0-9]{32})/(image|source|scopes)',path):
                    from .work_monitor import content
                    data,kind=content(app.store,*match.groups());self.send(200,data,kind)
                elif match:=re.fullmatch(r'/api/chats/([a-f0-9]{32})',path):
                    self.send(200,app.chats.view(match[1]))
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/flow',path):
                    from .flow import manifest
                    self.send(200,manifest(app.catalog(match[1],fresh=True)))
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/preview-stream/([a-f0-9]{64})',path):
                    from .flow import stream,media
                    item=media(app.catalog(match[1],fresh=True),match[2],parse_qs(urlsplit(self.path).query).get('revision',[''])[0])
                    stream(self,item)
                elif path=='/api/lan':self.send(200,app.sharing.state())
                elif path=='/api/startup':self.send(200,web_startup.status())
                elif path=='/api/projects':self.send(200,dict(projects=app.store.projects(),providers=providers()))
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/state',path):
                    self.send(200,app.catalog(match[1],fresh='refresh' in parse_qs(urlsplit(self.path).query)))
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/thumb/([a-f0-9]{64})',path):
                    self.send(200,app.thumbnail(match[1],match[2]),'image/jpeg')
                else:self.send(404,dict(error='없는 경로입니다.'))
            except PermissionError as exc:self.send(403,dict(error=str(exc)))
            except Exception as exc:self.send(400,dict(error=str(exc)))

        def do_POST(self):
            try:
                self.guard()
                length=int(self.headers.get('Content-Length','0'))
                if length<1 or length>65536 or self.headers.get_content_type()!='application/json':
                    raise ValueError('JSON 요청 형식을 확인하세요.')
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict):raise ValueError('요청 형식을 확인하세요.')
                path=urlsplit(self.path).path
                if match:=re.fullmatch(r'/api/chats/([a-f0-9]{32})/(send|cancel|execute|unlock)',path):
                    chat_id,action=match[1],match[2]
                    if action=='send':self.send(202,app.chats.send(chat_id,body.get('text'),body))
                    elif action=='cancel':self.send(200,app.chats.cancel(chat_id))
                    elif action=='execute':self.send(202,app.chats.execute(chat_id,body.get('message_id'),body.get('lock_revision')))
                    else:
                        from . import scene_ids
                        with app.lock:
                            chat=app.chats.session(chat_id);_,row=app.scene_for_start(chat['project_id'],scene_ids.require(chat['scene']))
                            from .scene_actions import require as require_action
                            require_action(row,'grade')
                            app.start_lock.change(chat['project_id'],row,row['start_lock'],False,body.get('lock_revision'))
                        self.send(200,app.chats.view(chat_id))
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/demo',path):
                    with app.lock:
                        if body.get('action')=='prepare':result=app.demos.prepare(match[1])
                        else:result=app.demos.save(match[1],body)
                    self.send(200,result)
                elif path=='/api/projects':
                    if body.get('mode','normal') not in ('normal','demo'):raise ValueError('프로젝트 종류를 확인하세요.')
                    if body.get('mode')=='demo':
                        from .demo import create
                        project=create(app.store,body.get('name'),body.get('root',''),body.get('scene_count',0),body.get('demo_fps',30))
                    else:project=app.store.add_project(body.get('name'),body.get('root',''),body.get('scene_count',0))
                    self.send(201,project)
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/members',path):
                    from . import staffing
                    with app.lock:
                        staffing.save_members(app.store,match[1],body.get('members'),body.get('expected_version'))
                        app.cache.pop(match[1],None)
                    self.send(200,dict(ok=True))
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/(team|team-release)',path):
                    if app.store.project(match[1]).get('demo'):raise ValueError('시연용 프로젝트는 실제 팀 작업과 분리되며 공유 상태를 전송하지 않습니다.')
                    from . import team_sync
                    with app.lock:
                        if match[2]=='team':
                            result=team_sync.configure(app.store,match[1],body.get('enabled'),body.get('actor'))
                        else:
                            team_sync.release(app.store,match[1],body.get('job_id'));result=dict(ok=True)
                        app.cache.pop(match[1],None)
                    self.send(200,result)
                elif path=='/api/lan':
                    with app.lock:self.send(200,app.sharing.configure(body.get('enabled'),body.get('port',8971)))
                elif path=='/api/lan/users':
                    from . import lan_security
                    with app.lock:
                        result=lan_security.save_user(app.store,body.get('username'),body.get('password'),body.get('role'),body.get('projects'))
                    self.send(200,result)
                elif path=='/api/lan/users/revoke':
                    from . import lan_security
                    with app.lock:lan_security.revoke(app.store,body.get('username'))
                    self.send(200,dict(ok=True))
                elif path=='/api/lan/firewall':
                    from .lan_security import firewall_script
                    path=firewall_script(app.store.directory/'lan',sys.executable,app.sharing.state()['port'])
                    self.send(200,dict(path=str(path),command="& '"+str(path).replace("'","''")+"'",administrator_required=True))
                elif path=='/api/startup':
                    if type(body.get('enabled')) is not bool:raise ValueError('자동 시작 상태를 확인하세요.')
                    self.send(200,web_startup.enable(app.store.directory,self.server.server_port) if body['enabled'] else web_startup.disable())
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/(update|delete|delete-lock)',path):
                    with app.lock:
                        from . import preview
                        project=app.store.project(match[1])
                        relocking=match[2]=='delete-lock' and body.get('locked') is True
                        if not relocking and app.demos.busy(match[1]):raise ValueError('시연 영상 준비 중에는 프로젝트 등록을 수정·삭제할 수 없습니다.')
                        if match[2]=='delete':app.delete_lock.consume(project,body.get('unlock_token'))
                        if not relocking and any(j['phase'] in preview.ACTIVE for j in preview.jobs(app.store,match[1])):raise ValueError('프리뷰 대기·변환 중에는 프로젝트 등록을 수정·삭제할 수 없습니다.')
                        if match[2] in ('delete','delete-lock') and not relocking:
                            if any(j['phase'] in ACTIVE for j in app.store.jobs(match[1])):raise ValueError('대기·진행 중인 작업이 있어 등록 삭제를 해제하거나 실행할 수 없습니다.')
                            if app.store.query("SELECT id FROM scene_chats WHERE project_id=? AND status='thinking' LIMIT 1",(match[1],),one=True):raise ValueError('에이전트 응답 중에는 등록 삭제를 해제하거나 실행할 수 없습니다.')
                        if match[2]=='delete-lock':
                            result=app.delete_lock.change(project,body.get('locked'),body.get('unlock_token'))
                        elif match[2]=='update':
                            result=app.store.edit_project(match[1],body.get('name'),body.get('root',''),body.get('scene_count',0))
                            app.demos.states.pop(match[1],None)
                        else:
                            app.store.delete_project(match[1]);result=dict(ok=True)
                        app.cache.pop(match[1],None)
                    self.send(200,result)
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/flow/play',path):
                    from .flow import launch
                    self.send(202,launch(app.catalog(match[1],fresh=True),body.get('selection')))
                elif match:=re.fullmatch(r'/api/preview-jobs/([a-f0-9]+)/cancel',path):
                    from .preview import cancel_job
                    self.send(200,cancel_job(app.store,match[1]))
                elif match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/scenes/([0-9]+[A-Za-z0-9_]*)/(rework|cancel-rework|chat|run|approve|reset|open-result|pause|compare|ai-lock|preview|assignee|review-request)',path):
                    from . import scene_ids
                    key,number,action=match[1],scene_ids.require(match[2]),match[3]
                    if action in ('rework','cancel-rework'):
                        from .review_requests import return_to_work,cancel_rework
                        with app.lock:
                            transition=cancel_rework if action=='cancel-rework' else return_to_work
                            result=transition(app.store,key,number,body.get('revision'),body.get('expected_version'),body.get('work_revision'))
                            app.cache.pop(key,None)
                        self.send(200,result)
                    elif action=='chat':
                        self.send(200,app.chats.open(key,number,body.get('engine')))
                    elif action=='review-request':
                        from .review_requests import request
                        with app.lock:
                            result=request(app.store,key,number,body.get('revision'),body.get('expected_version'),body.get('requested'),body.get('work_revision'))
                            app.cache.pop(key,None)
                        self.send(200,result)
                    elif action=='assignee':
                        from . import staffing
                        with app.lock:
                            app.scene_for_start(key,number)
                            staffing.assign(app.store,key,number,body.get('member_id'),body.get('expected_version'))
                            app.cache.pop(key,None)
                        self.send(200,dict(ok=True))
                    elif action=='preview':
                        from .preview import enqueue
                        with app.lock:self.send(202,enqueue(app.store,app.catalog(key,fresh=True),number,body))
                    elif action=='compare':
                        from .comparison import open_scene
                        with app.lock:
                            from .scene_actions import enforce
                            enforce(app.store,key,number,'compare')
                            result=open_scene(app.store,key,number,body)
                        self.send(202,result)
                    elif action=='open-result':
                        from .web_state import open_result
                        from .scene_actions import enforce
                        enforce(app.store,key,number,'reset')
                        self.send(200,open_result(app.store,key,number))
                    elif action=='pause':
                        from .web_control import request
                        self.send(200,request(app.store,key,number,body.get('job_id'),body.get('paused')))
                        app.cache.pop(key,None)
                    elif action=='reset':
                        from .web_state import reset
                        with app.lock:
                            from .scene_actions import enforce
                            enforce(app.store,key,number,'reset')
                            result=reset(app.store,key,number,body.get('expected_version'))
                            app.cache.pop(key,None)
                        self.send(200,result)
                    elif action=='ai-lock':
                        with app.lock:
                            catalog,row=app.scene_for_start(key,number)
                            if body.get('locked') is False:
                                from .scene_actions import require as require_action
                                require_action(row,'grade')
                            app.start_lock.change(key,row,row['start_lock'],body.get('locked'),body.get('expected_revision'))
                            result=app.catalog(key,fresh=True)
                        self.send(200,dict(ok=True,start_lock=next(r for r in result['scenes'] if r['number']==number)['start_lock']))
                    elif action=='run':
                        if app.store.project(key).get('demo'):raise ValueError('시연용 프로젝트에서는 실제 Resolve 작업을 실행하지 않습니다.')
                        with app.lock:
                            catalog,row=app.scene_for_start(key,number)
                            from .scene_actions import require as require_action
                            require_action(row,'grade')
                            source=choose_source(catalog,number,body.get('source_id'))
                            if body.get('compatibility',False) is not False:
                                raise ValueError('21.0 호환 모드가 제거되었습니다. 웹을 새로고침하고 지원되는 네이티브 작업을 선택하세요.')
                            app.start_lock.authorize(row['start_lock'],body.get('lock_revision'))
                            if body.get('engine')!='local':provider_command(body.get('engine'))
                            job=app.store.enqueue(key,number,source,body['engine'],body.get('level',1),lut=dict(id=body.get('lut_id','default'),revision=body.get('lut_revision')),recovery_method=body.get('recovery_method','balanced'))
                            app.start_lock.consume(key,number)
                            app.cache.pop(key,None)
                        self.send(202,job)
                    else:
                        if type(body.get('approved')) is not bool:raise ValueError('컨펌 상태를 확인하세요.')
                        with app.lock:
                            approve(app.store,key,number,body.get('asset_id'),body.get('revision'),body['approved'],expected_version=body.get('expected_version'),expected_request_version=body.get('review_version'))
                            app.cache.pop(key,None)
                        self.send(200,dict(ok=True))
                elif path=='/api/shutdown':
                    if app.demos.busy():raise ValueError('시연 영상 준비 중입니다. 시연 창에서 준비를 중지한 뒤 종료하세요.')
                    from . import preview
                    if app.chats.busy():raise ValueError('에이전트 응답 중입니다. 완료하거나 채팅에서 중지한 후 종료하세요.')
                    if any(j['phase'] in preview.ACTIVE for j in preview.jobs(app.store)):raise ValueError('프리뷰 대기·변환 중입니다. 완료하거나 취소한 후 종료하세요.')
                    if any(job['phase'] in ACTIVE for job in app.store.jobs()):raise ValueError('대기·진행 중인 작업이 있어 종료하지 않았습니다.')
                    self.send(200,dict(ok=True));threading.Thread(target=self.server.shutdown,daemon=True).start()
                else:self.send(404,dict(error='없는 경로입니다.'))
            except PermissionError as exc:self.send(403,dict(error=str(exc)))
            except Exception as exc:self.send(400,dict(error=str(exc)))

        def do_HEAD(self):
            try:
                self.guard();path=urlsplit(self.path).path
                if match:=re.fullmatch(r'/api/projects/([a-f0-9]+)/demo-media/(claude|resolve)',path):
                    from .flow import stream
                    stream(self,app.demos.media(*match.groups()),head=True);return
                match=re.fullmatch(r'/api/projects/([a-f0-9]+)/preview-stream/([a-f0-9]{64})',path)
                if not match:self.send(404,b'');return
                from .flow import media,stream
                stream(self,media(app.catalog(match[1],fresh=True),match[2],parse_qs(urlsplit(self.path).query).get('revision',[''])[0]),head=True)
            except PermissionError as exc:self.send(403,b'')
            except Exception as exc:self.send(400,b'')
    return Handler


def serve(port=8970, directory=None, open_browser=False):
    app=Application(directory)
    try:
        with exclusive(app.store.directory/'server.lock'):
            app.chats.recover()
            from .preview import recover
            recover(app.store)
            server=ThreadingHTTPServer(('127.0.0.1',port),make_handler(app))
            url=f'http://127.0.0.1:{server.server_port}'
            (app.store.directory/'server.json').write_text(json.dumps(dict(url=url,pid=os.getpid())),encoding='utf-8')
            thread=threading.Thread(target=coordinate,args=(app.store,app.stop),daemon=True);thread.start()
            from .preview import coordinate as preview_coordinate
            preview_thread=threading.Thread(target=preview_coordinate,args=(app.store,app.stop),daemon=True);preview_thread.start()
            app.sharing.restore()
            if sys.stdout:print('Resolve Cut 웹앱: '+url,flush=True)
            if open_browser:webbrowser.open(url)
            try:server.serve_forever(poll_interval=.3)
            except KeyboardInterrupt:pass
            finally:
                app.stop.set();app.sharing.stop();server.server_close()
                preview_thread.join(timeout=15)
                from .web_metadata import close
                close()
    except RuntimeError:
        if not open_browser:raise
        info=json.loads((app.store.directory/'server.json').read_text(encoding='utf-8'))
        parsed=urlsplit(info['url'])
        if parsed.hostname!='127.0.0.1' or parsed.scheme!='http':raise ValueError('로컬 서버 주소가 잘못되었습니다.')
        webbrowser.open(info['url'])

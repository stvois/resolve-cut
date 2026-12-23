"""Ordered fin MP4 review; web streaming and optional native Main10 playback."""
import os
import re
import subprocess
import uuid
from pathlib import Path
from . import scene_ids


def manifest(catalog):
    rows=sorted(catalog['scenes'],key=lambda r:scene_ids.sort_key(r['number']))
    items=[dict(scene=r['number'],name=r['name'],videos=r.get('preview_videos',[])) for r in rows if r.get('preview_videos')]
    return dict(items=items,missing=[r['name'] for r in rows if not r.get('preview_videos')],scene_count=len(rows))


def selected(catalog,selection=None):
    from .web_catalog import asset
    root=Path(catalog['project']['root']).resolve();items=manifest(catalog)['items']
    if selection is None:selection=[dict(scene=r['scene'],asset_id=r['videos'][0]['id'],revision=r['videos'][0]['revision']) for r in items]
    if not isinstance(selection,list) or len(selection)>10000:raise ValueError('이어 볼 씬 목록을 확인하세요.')
    chosen=[];seen=set()
    for entry in selection:
        number=scene_ids.require(entry.get('scene'));row=next((r for r in items if r['scene']==number),None)
        video=next((v for v in (row or {}).get('videos',[]) if v['id']==entry.get('asset_id')),None)
        if not video or number in seen:raise ValueError('씬마다 fin MP4를 하나씩 선택하세요.')
        current=asset(Path(video['path']),root)
        if current['revision']!=entry.get('revision'):raise ValueError('MP4가 변경됐습니다. 목록을 새로고침하세요.')
        seen.add(number);chosen.append({**current,'scene':number,'name':row['name'],'filename':current['name']})
    if not chosen:raise ValueError('fin 폴더에 이어 볼 MP4가 없습니다.')
    return sorted(chosen,key=lambda x:scene_ids.sort_key(x['scene']))


def launch(catalog,selection=None):
    videos=selected(catalog,selection)
    from .comparison_player import ensure_player,find_mpv,USER_DATA_DIR
    ensure_player();folder=USER_DATA_DIR/'flow-playlists';folder.mkdir(parents=True,exist_ok=True)
    playlist=folder/(uuid.uuid4().hex+'.m3u8');lines=['#EXTM3U']
    for video in videos:
        if any(c in video['path'] for c in '\r\n'):raise ValueError('영상 경로에 줄바꿈을 사용할 수 없습니다.')
        lines+=['#EXTINF:-1,'+video['name'],video['path']]
    playlist.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    args=[str(find_mpv()),'--no-config','--load-scripts=no','--resume-playback=no','--save-position-on-quit=no',
          '--vo=gpu-next','--gpu-api=d3d11','--d3d11-output-format=rgb10_a2','--target-colorspace-hint=yes',
          '--keep-open=yes','--playlist='+str(playlist)]
    process=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    return dict(pid=process.pid,scenes=len(videos),requested_bits=10,physical_output_verified=False)


def media(catalog,identifier,revision):
    from .web_catalog import asset
    item=next((v for r in catalog['scenes'] for v in r.get('preview_videos',[]) if v['id']==identifier),None)
    if not item:raise ValueError('등록된 fin MP4가 없습니다.')
    current=asset(Path(item['path']),Path(catalog['project']['root']).resolve())
    if not revision or current['revision']!=revision:raise ValueError('MP4가 변경됐습니다. 목록을 새로고침하세요.')
    return current


def byte_range(value,size):
    if not value:return 0,size-1,200
    match=re.fullmatch(r'bytes=([0-9]*)-([0-9]*)',value)
    if not match or not any(match.groups()):raise ValueError('Invalid range')
    if not match[1]:start=max(0,size-int(match[2]));end=size-1
    else:start=int(match[1]);end=min(size-1,int(match[2])) if match[2] else size-1
    if start>=size or start<0 or end<start or size<=0:raise ValueError('Unsatisfiable range')
    return start,end,206


def stream(handler,item,head=False):
    with Path(item['path']).open('rb') as source:
        import hashlib
        stat=os.fstat(source.fileno());size=stat.st_size
        actual=hashlib.sha256(f"{Path(item['path']).resolve()}\0{size}\0{stat.st_mtime_ns}".encode()).hexdigest()
        if actual!=item['revision']:raise ValueError('MP4가 변경됐습니다. 목록을 새로고침하세요.')
        try:start,end,status=byte_range(handler.headers.get('Range'),size)
        except ValueError:
            handler.send_response(416);handler.send_header('Content-Range',f'bytes */{size}')
            handler.send_header('Content-Length','0');handler.end_headers();return
        handler.send_response(status);handler.send_header('Content-Type','video/mp4')
        handler.send_header('Content-Length',str(end-start+1));handler.send_header('Accept-Ranges','bytes')
        handler.send_header('ETag','"'+item['revision']+'"');handler.send_header('Cache-Control','private, no-store')
        handler.send_header('X-Content-Type-Options','nosniff');handler.send_header('Referrer-Policy','no-referrer')
        if status==206:handler.send_header('Content-Range',f'bytes {start}-{end}/{size}')
        handler.end_headers()
        if head:return
        source.seek(start);remaining=end-start+1
        try:
            while remaining:
                block=source.read(min(256*1024,remaining))
                if not block:break
                handler.wfile.write(block);remaining-=len(block)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass

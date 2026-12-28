"""Local, sampled work previews. Never polls Resolve or sends images to an agent."""
import io
import json
import os
import time
import uuid
from pathlib import Path
from .web_jobs import alive,process_token
from .web_progress import metrics,STAGES


def snapshot_index(folder):
    path=folder/'snapshots.json'
    if not path.exists():return []
    values=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(values,list) or len(values)>10000:raise ValueError('스냅샷 목록 형식을 확인하세요.')
    cuts=set()
    for item in values:
        if not isinstance(item,dict):raise ValueError('스냅샷 정보를 확인하세요.')
        revision=item.get('revision');cut=item.get('cut')
        if not isinstance(revision,str) or len(revision)!=32 or any(c not in '0123456789abcdef' for c in revision):raise ValueError('스냅샷 revision을 확인하세요.')
        if type(cut) is not int or cut<1 or cut in cuts or item.get('stage') not in ('final','cut_complete','manual_final'):raise ValueError('스냅샷 컷 정보를 확인하세요.')
        cuts.add(cut)
    return sorted(values,key=lambda item:item['cut'])


def atomic_json(folder,name,value):
    pending=folder/(name+'.next');pending.write_text(json.dumps(value,separators=(',',':')),encoding='utf-8')
    os.replace(pending,folder/(name+'.json'))


def scopes(image):
    im=image.convert('RGB');im.thumbnail((128,72))
    width,height=im.size;hist=[[0]*256 for _ in range(3)];wave=[0]*(128*128);parade=[[0]*(64*128) for _ in range(3)]
    pixels=im.tobytes()
    for i in range(0,len(pixels),3):
        pixel=pixels[i:i+3];x=(i//3)%width;wx=min(127,x*128//width);px=min(63,x*64//width)
        y=round(.2126*pixel[0]+.7152*pixel[1]+.0722*pixel[2]);wave[(127-y//2)*128+wx]+=1
        for c,v in enumerate(pixel):hist[c][v]+=1;parade[c][(127-v//2)*64+px]+=1
    return dict(histogram=hist,waveform=wave,parade=parade,width=128,height=128,
                measurement='8-bit RGB preview; Rec.709 weighted luma; not Resolve native scopes')


class Writer:
    def __init__(self,directory,interval=1.):
        self.folder=Path(directory)/'monitor';self.folder.mkdir(parents=True,exist_ok=True)
        self.interval=interval;self.last=-float('inf')

    def write(self,png,meta):
        now=time.monotonic();stage=meta.get('stage','candidate')
        if stage not in ('final','cut_complete','manual_final') and now-self.last<self.interval:return
        from PIL import Image
        if not isinstance(png,bytes) or len(png)>32*1024*1024:raise ValueError('미리보기 PNG 크기를 확인하세요.')
        with Image.open(io.BytesIO(png)) as source:
            source.load();image=source.convert('RGB');shape=image.size
        reference=None;rgb=meta.get('source_rgb')
        if isinstance(rgb,bytes) and len(rgb)==shape[0]*shape[1]*3:reference=Image.frombytes('RGB',shape,rgb)
        revision=uuid.uuid4().hex
        image.thumbnail((640,360));image.save(self.folder/(revision+'.png'))
        if reference:
            reference.thumbnail((640,360));reference.save(self.folder/(revision+'-source.png'))
        (self.folder/(revision+'.json')).write_text(json.dumps(scopes(image),separators=(',',':')),encoding='utf-8')
        values={k:v for k,v in meta.items() if k in ('cut','frame','frames_rendered','auto_strength','curve','hue_ui') and type(v) in (int,float)}
        info=dict(revision=revision,updated=time.time(),stage=stage,source_available=reference is not None,**values)
        snapshots=snapshot_index(self.folder)
        if stage in ('final','cut_complete','manual_final') and type(info.get('cut')) is int and info['cut']>0:
            snapshots=[v for v in snapshots if v['cut']!=info['cut']]+[info]
            snapshots.sort(key=lambda item:item['cut']);atomic_json(self.folder,'snapshots',snapshots)
        atomic_json(self.folder,'latest',info)
        self.last=now
        # Retain the previous generation too, so an in-flight browser can finish it.
        revisions=sorted(self.folder.glob('*.png'),key=lambda p:p.stat().st_mtime,reverse=True)
        keep={revision}
        for path in revisions:
            stem=path.stem.removesuffix('-source')
            if len(keep)<2:keep.add(stem)
        keep.update(v['revision'] for v in snapshots)
        for path in self.folder.iterdir():
            stem=path.stem.removesuffix('-source')
            if len(stem)==32 and all(c in '0123456789abcdef' for c in stem) and stem not in keep:
                try:path.unlink()
                except OSError:pass


def folder(store,job_id):
    if not isinstance(job_id,str) or len(job_id)!=32 or any(c not in '0123456789abcdef' for c in job_id):raise ValueError('작업 ID를 확인하세요.')
    store.job(job_id)
    return store.directory/'jobs'/job_id/'monitor'


def status(store,job_id):
    job=store.job(job_id);details=job['details'];values=metrics(job);path=folder(store,job_id)/'latest.json'
    frame=None
    if path.is_file():
        try:frame=json.loads(path.read_text(encoding='utf-8'))
        except (OSError,ValueError):pass
    snapshots=[];snapshot_error=None
    try:
        snapshots=snapshot_index(path.parent)
        if any(not (path.parent/(v['revision']+'.png')).is_file() or not (path.parent/(v['revision']+'.json')).is_file() or v.get('source_available') and not (path.parent/(v['revision']+'-source.png')).is_file() for v in snapshots):
            snapshot_error='일부 컷 스냅샷 파일이 없습니다. 누락된 표본은 표시하지 않습니다.'
            snapshots=[v for v in snapshots if (path.parent/(v['revision']+'.png')).is_file() and (path.parent/(v['revision']+'.json')).is_file() and (not v.get('source_available') or (path.parent/(v['revision']+'-source.png')).is_file())]
    except (OSError,ValueError):snapshot_error='저장된 컷 스냅샷 목록을 읽지 못했습니다.'
    running=bool(job['phase'] in ('agent','running','project_created') and alive(job['pid']) and details.get('worker_birth') and process_token(job['pid'])==details['worker_birth'])
    return dict(id=job_id,scene=job['scene'],engine=job['engine'],phase=job['phase'],progress=values['progress'],
                elapsed_seconds=values['elapsed_seconds'],paused=values['paused'],pause_requested=values['pause_requested'],
                process_alive=running,frame=frame,snapshots=snapshots,snapshot_error=snapshot_error,warnings=details.get('warnings'),error=details.get('error'),
                monitor_error=details.get('monitor_error'),log_tail=details.get('log','')[-3000:],stages=STAGES)


def content(store,job_id,revision,kind):
    if len(revision)!=32 or any(c not in '0123456789abcdef' for c in revision):raise ValueError('미리보기 revision을 확인하세요.')
    if kind not in ('image','source','scopes'):raise ValueError('미리보기 종류를 확인하세요.')
    suffix={'image':'.png','source':'-source.png','scopes':'.json'}[kind]
    path=folder(store,job_id)/(revision+suffix)
    if not path.is_file():raise ValueError('새 미리보기 표본으로 갱신하세요.')
    return path.read_bytes(),'application/json; charset=utf-8' if kind=='scopes' else 'image/png'

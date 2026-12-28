"""Explicit AVC previews and HEVC Main10 MP4 jobs with validated replacement."""
import json
import math
import os
import subprocess
import time
import uuid
import hashlib
from pathlib import Path
from .core import program
from .fin_media import signature

ACTIVE=('queued','running')
HIDDEN=getattr(subprocess,'CREATE_NO_WINDOW',0)


def init(store):
    store.query('''CREATE TABLE IF NOT EXISTS preview_jobs(id TEXT PRIMARY KEY,project_id TEXT,scene INTEGER,
      source TEXT,source_revision TEXT,options TEXT,phase TEXT,created REAL,updated REAL,details TEXT)''')
    store.query("CREATE UNIQUE INDEX IF NOT EXISTS one_preview_source ON preview_jobs(source) WHERE phase IN ('queued','running')")


def jobs(store,key=None):
    rows=store.query('SELECT * FROM preview_jobs'+(' WHERE project_id=?' if key else '')+' ORDER BY created DESC',(key,) if key else ())
    for row in rows:
        row['details']=json.loads(row['details']);row['options']=json.loads(row['options'])
        row['elapsed_seconds']=max(0,round((time.time() if row['phase'] in ACTIVE else row['updated'])-row['created']))
    return rows


def update(store,key,phase=None,**details):
    with store.lock:
        row=store.query('SELECT * FROM preview_jobs WHERE id=?',(key,),one=True)
        if not row:raise ValueError('프리뷰 작업이 없습니다.')
        merged=json.loads(row['details']);merged.update(details)
        store.query('UPDATE preview_jobs SET phase=?,updated=?,details=? WHERE id=?',
                    (phase or row['phase'],time.time(),json.dumps(merged,ensure_ascii=False),key))


def options(max_edge=2048,crf=22,mode='preview',overwrite=True):
    if type(max_edge) is not int or max_edge not in (0,2048):raise ValueError('프리뷰 해상도는 2048 또는 원본(0)을 선택하세요.')
    if type(crf) is not int or crf not in (18,22,26):raise ValueError('프리뷰 화질은 CRF 18/22/26 중 선택하세요.')
    if mode not in ('both','preview','original'):raise ValueError('변환 대상을 선택하세요.')
    if type(overwrite) is not bool:raise ValueError('MP4 덮어쓰기 옵션을 확인하세요.')
    return dict(max_edge=max_edge,crf=crf,mode=mode,overwrite=overwrite,preset='slow',codec='h264' if max_edge else 'hevc',
                pixel_format='yuv420p' if max_edge else 'yuv420p10le',effective_crf=crf-2 if max_edge else crf)


def probe(path):
    result=subprocess.run([program('ffprobe'),'-v','error','-show_streams','-show_format','-of','json',str(path)],
                          capture_output=True,timeout=30,creationflags=HIDDEN)
    if result.returncode:raise ValueError('프리뷰 영상 정보를 읽을 수 없습니다.')
    value=json.loads(result.stdout);video=next((v for v in value['streams'] if v['codec_type']=='video'),None)
    if not video:raise ValueError('비디오 스트림이 없습니다.')
    try:duration=float(video.get('duration') or value['format'].get('duration') or 0)
    except (TypeError,ValueError):duration=0
    if not math.isfinite(duration) or duration<=0:raise ValueError('영상 길이를 확인할 수 없습니다.')
    audio=next((s for s in value['streams'] if s['codec_type']=='audio'),None)
    return dict(video=video,duration=duration,audio=bool(audio),audio_channels=(audio or {}).get('channels',2))


def command(source,target,progress,info,settings):
    filters=("scale=w='min(iw,2048)':h='min(ih,2048)':force_original_aspect_ratio=decrease:force_divisible_by=2"
             if settings['max_edge'] else 'scale=trunc(iw/2)*2:trunc(ih/2)*2')
    web=bool(settings['max_edge']);hdr=info['video'].get('color_transfer') in ('smpte2084','arib-std-b67')
    tone_map=web and hdr
    if tone_map:filters='zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,'+filters
    matrix='bt709' if tone_map else {'bt709':'bt709','bt470bg':'bt601','smpte170m':'bt601','smpte240m':'smpte240m','bt2020nc':'bt2020'}.get(info['video'].get('color_space'))
    if matrix:filters+=':in_color_matrix='+matrix+':out_color_matrix='+matrix
    if tone_map:filters+=':out_range=limited'
    elif info['video'].get('color_range') in ('tv','pc'):filters+=':out_range='+('full' if info['video']['color_range']=='pc' else 'limited')
    colors=({'color_range':'tv','color_space':'bt709','color_transfer':'bt709','color_primaries':'bt709'} if tone_map else info['video'])
    frame_tags=[]
    for name,flag in (('color_space','colorspace'),('color_transfer','color_trc'),('color_primaries','color_primaries')):
        value=colors.get(name)
        if value and value not in ('unknown','unspecified','reserved'):frame_tags.append(flag+'='+value)
    if colors.get('color_range') in ('tv','pc'):frame_tags.append('range='+('limited' if colors['color_range']=='tv' else 'full'))
    if frame_tags:filters+=',setparams='+':'.join(frame_tags)
    x265=f'pools={min(8,max(1,(os.cpu_count() or 2)//2))}:frame-threads=2:log-level=error'
    from fractions import Fraction
    for side in info['video'].get('side_data_list',[]):
        if side.get('side_data_type')=='Mastering display metadata':
            def chroma(k):return round(float(Fraction(side[k]))*50000)
            try:
                display='G({},{})B({},{})R({},{})WP({},{})L({},{})'.format(*[chroma(k) for k in ('green_x','green_y','blue_x','blue_y','red_x','red_y','white_point_x','white_point_y')],round(float(Fraction(side['max_luminance']))*10000),round(float(Fraction(side['min_luminance']))*10000))
                x265+=':master-display='+display
            except (ValueError,KeyError,ZeroDivisionError):raise ValueError('HDR 마스터링 메타데이터를 읽을 수 없습니다.')
        if side.get('side_data_type')=='Content light level metadata':x265+=f":max-cll={int(side['max_content'])},{int(side['max_average'])}"
    if info['video'].get('color_transfer')=='smpte2084':x265+=':hdr10=1'
    args=[program('ffmpeg'),'-v','error','-nostdin','-n','-threads','2','-filter_threads','2','-i',str(source),
          '-map','0:v:0','-map','0:a:0?','-sn','-dn','-map_metadata','0','-vf',filters,'-fps_mode','passthrough',
          '-c:v','libx264' if web else 'libx265','-preset','slow','-crf',str(settings['effective_crf']),
          '-pix_fmt',settings['pixel_format'],'-tag:v','avc1' if web else 'hvc1',
          '-c:a','aac','-b:a',str(min(512,max(160,64*int(info.get('audio_channels') or 2))))+'k','-movflags','+faststart']
    if not web:args+=['-x265-params',x265]
    else:
        from fractions import Fraction
        try:fps=float(Fraction(info['video'].get('avg_frame_rate') or '24'))
        except (ValueError,ZeroDivisionError):fps=24
        args+=['-profile:v','high','-g',str(max(1,round(fps*2)))]
    for name in ('color_range','color_space','color_transfer','color_primaries'):
        value=({'color_range':'tv','color_space':'bt709','color_transfer':'bt709','color_primaries':'bt709'} if tone_map else info['video']).get(name)
        if value and value not in ('unknown','unspecified','reserved'):
            args+=['-'+('colorspace' if name=='color_space' else 'color_trc' if name=='color_transfer' else name),value]
    return args+['-progress',str(progress),'-stats_period','0.5',str(target)]


def progress_info(path,duration):
    try:
        with Path(path).open('rb') as stream:
            stream.seek(max(0,Path(path).stat().st_size-16384));text=stream.read().decode('utf-8','replace')
        values=dict(line.split('=',1) for line in text.splitlines() if '=' in line)
        seconds=max(0,float(values.get('out_time_us',0))/1e6)
        return dict(percent=min(99,round(seconds/duration*100,1)),encoded_seconds=seconds,
                    frame=int(values.get('frame',0)),speed=values.get('speed',''))
    except (OSError,ValueError):return {}


def encode(source,work,settings=None,report=lambda **kw:None,cancel=lambda:False):
    source=Path(source).resolve(strict=True);work=Path(work);work.mkdir(parents=True,exist_ok=True)
    if source.parent.name.casefold()!='fin' or source.suffix.lower()!='.mov':raise ValueError('fin 폴더의 MOV만 프리뷰로 변환합니다.')
    settings=options(**{k:v for k,v in (settings or {}).items() if k in ('max_edge','crf','mode','overwrite')})
    destination=source.with_name(source.stem+('_preview' if settings['max_edge'] else '')+'.mp4')
    if destination.is_symlink() or (destination.exists() and not destination.is_file()):raise ValueError('MP4 저장 위치가 일반 파일 경로가 아닙니다.')
    if not settings['overwrite'] and not settings['max_edge'] and source.with_suffix('.mp4').exists():
        return dict(output=str(source.with_suffix('.mp4')),status='skipped_existing',message='같은 이름 MP4가 있어 원본 해상도 변환을 건너뛰었습니다.')
    before=signature(source);meta=probe(source);identifier=uuid.uuid4().hex
    stage=source.parent/('.resolve-cut-'+identifier+'.part.mp4');progress=work/(identifier+'.progress');log=work/(identifier+'.log')
    from .web_jobs import exclusive
    lock=source.parent/('.resolve-cut-preview-'+hashlib.sha256(source.name.casefold().encode()).hexdigest()[:20]+'.lock')
    process=None
    try:
        with exclusive(lock),log.open('wb') as errors:
            previous_destination=signature(destination) if destination.exists() else None
            if cancel():raise InterruptedError('프리뷰 변환을 취소했습니다.')
            process=subprocess.Popen(command(source,stage,progress,meta,settings),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=errors,creationflags=HIDDEN)
            while process.poll() is None:
                if cancel():raise InterruptedError('프리뷰 변환을 취소했습니다.')
                report(**progress_info(progress,meta['duration']));time.sleep(.25)
            if process.returncode:raise RuntimeError('MP4 변환 실패: '+log.read_text(encoding='utf-8',errors='replace')[-1600:])
            if cancel():raise InterruptedError('프리뷰 변환을 취소했습니다.')
            if signature(source)!=before:raise ValueError('변환 중 MOV가 변경되어 결과를 게시하지 않았습니다.')
            after=probe(stage);video=after['video']
            if video.get('codec_name')!=settings['codec'] or video.get('pix_fmt')!=settings['pixel_format']:raise ValueError('MP4 코덱·비트 심도 검증 실패')
            from fractions import Fraction
            try:fps=float(Fraction(meta['video'].get('avg_frame_rate') or '24'))
            except (ValueError,ZeroDivisionError):fps=24
            if abs(after['duration']-meta['duration'])>max(.12,2/max(1,fps)):
                raise ValueError('프리뷰 영상 길이가 원본과 맞지 않습니다.')
            if meta['audio'] and not after['audio']:raise ValueError('프리뷰 오디오가 누락됐습니다.')
            tone_map=bool(settings['max_edge'] and meta['video'].get('color_transfer') in ('smpte2084','arib-std-b67'))
            expected_colors={'color_range':'tv','color_space':'bt709','color_transfer':'bt709','color_primaries':'bt709'} if tone_map else meta['video']
            for name in ('color_range','color_space','color_transfer','color_primaries'):
                expected=expected_colors.get(name)
                # AVC without a VUI full-range flag uses limited range by default.
                if name=='color_range' and expected=='tv' and settings['codec']=='h264' and video.get(name) in (None,'unknown','unspecified'):continue
                if expected and expected not in ('unknown','unspecified','reserved') and video.get(name)!=expected:raise ValueError('MP4 색 정보 검증 실패: '+name)
            count=meta['video'].get('nb_frames');written=video.get('nb_frames')
            if str(count).isdigit() and str(written).isdigit() and int(count)!=int(written):raise ValueError('MP4 프레임 수 검증 실패')
            for suffix in ('',*(f'_{n}' for n in range(2,10000))):
                target=source.with_name(source.stem+('_preview'+suffix if settings['max_edge'] else '')+'.mp4')
                if target.is_symlink() or target.resolve()==source:raise ValueError('MP4 대상 경로가 원본 또는 다른 파일을 가리킵니다.')
                if target.with_suffix('.resolve-cut.json').is_symlink():raise ValueError('MP4 정보 파일이 다른 경로를 가리킵니다.')
                if cancel():raise InterruptedError('MP4 교체 전에 변환을 취소했습니다.')
                if signature(source)!=before:raise ValueError('검증 중 MOV가 변경되어 기존 MP4를 보존했습니다.')
                try:
                    if settings['overwrite']:
                        # The old file stays intact until the new encode passes validation.
                        current_destination=signature(target) if target.exists() else None
                        if current_destination!=previous_destination:raise ValueError('변환 중 다른 작업이 MP4를 변경해 교체하지 않았습니다. 새로 확인한 뒤 다시 요청하세요.')
                        try:os.replace(stage,target)
                        except PermissionError as exc:raise PermissionError('MP4를 재생 중이거나 쓰기 권한이 없어 교체할 수 없습니다. 기존 파일은 보존했습니다.') from exc
                    elif os.name=='nt':os.rename(stage,target)
                    else:os.link(stage,target);stage.unlink()
                    break
                except FileExistsError:
                    if not settings['max_edge']:return dict(output=str(target),status='skipped_existing',message='다른 작업이 같은 이름 MP4를 생성해 보존했습니다.')
                    continue
            else:raise ValueError('새 프리뷰 파일명을 정할 수 없습니다.')
            record=dict(schema=1,source=before,output=target.name,options=settings,created=time.time(),duration=after['duration'],
                        replaced=bool(settings['overwrite'] and previous_destination),
                        width=video['width'],height=video['height'],codec=settings['codec'],pixel_format=settings['pixel_format'],
                        hdr_to_sdr=bool(settings['max_edge'] and meta['video'].get('color_transfer') in ('smpte2084','arib-std-b67')),
                        source_bytes=before['bytes'],output_bytes=target.stat().st_size)
            sidecar=target.with_suffix('.resolve-cut.json')
            metadata_stage=target.parent/('.resolve-cut-'+identifier+'.json.tmp')
            try:
                with metadata_stage.open('x',encoding='utf-8') as stream:
                    json.dump(record,stream,ensure_ascii=False,indent=2);stream.flush();os.fsync(stream.fileno())
                os.replace(metadata_stage,sidecar)
            except OSError as exc:
                # The validated MP4 was already committed; report that outcome truthfully.
                record['warning']='MP4 저장 완료, 정보 파일 갱신 실패: '+str(exc)
            finally:metadata_stage.unlink(missing_ok=True)
            report(percent=100,output=str(target),result=record)
            return {**record,'output':str(target)}
    except RuntimeError as exc:
        if '로컬 저장소' in str(exc):raise RuntimeError('이 MOV를 다른 작업 또는 다른 PC에서 프리뷰 변환 중입니다.') from exc
        raise
    finally:
        if process and process.poll() is None:
            process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
        stage.unlink(missing_ok=True)


def enqueue(store,catalog,number,body):
    from .web_catalog import asset
    from .scene_actions import require as require_action
    row=next((r for r in catalog['scenes'] if r['number']==number),None)
    require_action(row,'preview')
    item=next((a for a in (row or {}).get('fin_movies',[]) if a['id']==body.get('asset_id')),None)
    if not item or item['revision']!=body.get('revision'):raise ValueError('변환할 fin MOV를 선택하고 새로고침하세요.')
    current=asset(Path(item['path']),Path(catalog['project']['root']).resolve())
    if current['revision']!=item['revision']:raise ValueError('MOV 파일이 변경됐습니다.')
    setting=options(body.get('max_edge',2048),body.get('crf',22),body.get('mode','preview'),body.get('overwrite',True));now=time.time();key=uuid.uuid4().hex
    import sqlite3
    try:store.query('INSERT INTO preview_jobs VALUES(?,?,?,?,?,?,?,?,?,?)',(key,catalog['project']['id'],number,item['path'],item['revision'],json.dumps(setting),'queued',now,now,'{}'))
    except sqlite3.IntegrityError:raise ValueError('이 MOV는 이미 프리뷰 대기 또는 변환 중입니다.') from None
    return next(j for j in jobs(store) if j['id']==key)


def cancel_job(store,key):
    row=store.query('SELECT * FROM preview_jobs WHERE id=?',(key,),one=True)
    if not row:raise ValueError('프리뷰 작업이 없습니다.')
    update(store,key,'cancelled' if row['phase']=='queued' else None,cancel_requested=True)
    return dict(ok=True)


def coordinate(store,stop):
    from .web_jobs import exclusive
    with exclusive(store.directory/'preview-queue.lock'):
        while not stop.is_set():
            pending=next((j for j in reversed(jobs(store)) if j['phase']=='queued'),None)
            if not pending:stop.wait(.5);continue
            key=pending['id']
            with store.lock:
                current=store.query('SELECT phase FROM preview_jobs WHERE id=?',(key,),one=True)
                if current['phase']!='queued':continue
                update(store,key,'running')
            try:
                from .scene_actions import enforce
                enforce(store,pending['project_id'],pending['scene'],'preview')
                from .web_catalog import asset
                root=Path(store.project(pending['project_id'])['root']).resolve()
                if asset(Path(pending['source']),root)['revision']!=pending['source_revision']:raise ValueError('대기 중 MOV 파일이 변경됐습니다.')
                modes=([2048,0] if pending['options']['mode']=='both' else [0] if pending['options']['mode']=='original' else [2048])
                results=[]
                for index,edge in enumerate(modes):
                    if asset(Path(pending['source']),root)['revision']!=pending['source_revision']:raise ValueError('MOV가 변경되어 나머지 변환을 중단했습니다.')
                    update(store,key,rendition='H.264 프리뷰 2048px' if edge else 'H.265 10비트 원본 해상도 MP4',rendition_index=index+1,rendition_total=len(modes),percent=round(index/len(modes)*100))
                    result=encode(pending['source'],store.directory/'preview-logs',{**pending['options'],'max_edge':edge},
                                  report=lambda **kw:update(store,key,**{**kw,'percent':round((index*100+kw.get('percent',0))/len(modes),1)}),
                                  cancel=lambda:stop.is_set() or json.loads(store.query('SELECT details FROM preview_jobs WHERE id=?',(key,),one=True)['details']).get('cancel_requested',False))
                    results.append(result);update(store,key,results=list(results))
                update(store,key,'complete',results=results,output=results[-1]['output'],percent=100)
            except InterruptedError as exc:update(store,key,'cancelled',error=str(exc))
            except Exception as exc:update(store,key,'failed',error=str(exc))


def decorate(store,catalog):
    current=jobs(store,catalog['project']['id'])
    for row in catalog['scenes']:row['preview_job']=next((j for j in current if j['scene']==row['number']),None)
    return catalog


def recover(store):
    for job in jobs(store):
        if job['phase'] in ACTIVE:update(store,job['id'],'interrupted',error='서버가 재시작되어 MP4 작업을 중단 처리했습니다. 필요하면 다시 요청하세요.')


def convert(source,work,mode='preview',crf=22,overwrite=True):
    setting=options(crf=crf,mode=mode,overwrite=overwrite);before=signature(Path(source))
    results=[]
    for edge in ([2048,0] if mode=='both' else [0] if mode=='original' else [2048]):
        if signature(Path(source))!=before:raise ValueError('MOV가 변경되어 나머지 변환을 중단했습니다.')
        results.append(encode(source,work,{**setting,'max_edge':edge}))
    return dict(results=results)

"""Small cached ffprobe reads, scheduled after catalog discovery without blocking it."""
import json
import math
import subprocess
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from .core import program

POOL=ThreadPoolExecutor(max_workers=2,thread_name_prefix='resolve-metadata')
PENDING=set()
LOCK=threading.Lock()


def init_schema(store):
    store.query('CREATE TABLE IF NOT EXISTS media_metadata(asset_id TEXT,revision TEXT,seconds REAL,error TEXT,updated REAL,PRIMARY KEY(asset_id,revision))')


def read_duration(path):
    result=subprocess.run([program('ffprobe'),'-v','error','-select_streams','v:0',
        '-show_entries','stream=duration,nb_frames,avg_frame_rate:format=duration','-of','json',str(path)],
        capture_output=True,timeout=5,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise ValueError('영상 길이를 읽지 못했습니다.')
    value=json.loads(result.stdout);video=(value.get('streams') or [{}])[0]
    candidates=[video.get('duration')]
    try:
        from fractions import Fraction
        candidates.append(int(video['nb_frames'])/float(Fraction(video['avg_frame_rate'])))
    except (KeyError,ValueError,TypeError,ZeroDivisionError):pass
    candidates.append(value.get('format',{}).get('duration'))
    for candidate in candidates:
        try:seconds=float(candidate)
        except (TypeError,ValueError):continue
        if math.isfinite(seconds) and seconds>0:return seconds
    raise ValueError('영상 길이 정보가 없습니다.')


def measure(store,item,root):
    from pathlib import Path
    from .web_catalog import asset
    before=asset(Path(item['path']),Path(root).resolve())
    if before['revision']!=item['revision']:return
    try:seconds=read_duration(item['path']);error=None
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):seconds=None;error='길이 확인 불가'
    after=asset(Path(item['path']),Path(root).resolve())
    if after['revision']!=before['revision']:return
    store.query('INSERT OR REPLACE INTO media_metadata VALUES(?,?,?,?,?)',
                (item['id'],item['revision'],seconds,error,time.time()))


def decorate(store,catalog):
    cached={(r['asset_id'],r['revision']):r for r in store.query('SELECT * FROM media_metadata')}
    for row in catalog['scenes']:
        for item in {a['id']:a for group in ('sources','fin_movies','preview_videos') for a in row.get(group,[])}.values():
            value=cached.get((item['id'],item['revision']))
            item['duration_seconds']=value['seconds'] if value else None
            item['duration_error']=value['error'] if value else None
            key=(str(store.path),item['id'],item['revision'])
            with LOCK:
                if (value and (not value['error'] or time.time()-value['updated']<60)) or key in PENDING:continue
                PENDING.add(key)
            def work(item=item,key=key):
                try:measure(store,item,catalog['project']['root'])
                except (OSError,ValueError,sqlite3.Error):pass
                finally:
                    with LOCK:PENDING.discard(key)
            POOL.submit(work)
    return catalog


def close():
    POOL.shutdown(wait=False,cancel_futures=True)

"""Bounded-memory cut detection with per-video calibration and temporal checks.

The full frame and an inner region are compared so fixed borders do not dilute
every cut. Short extreme exposures are removed only when the surrounding
images match. This is a hard-cut heuristic, not semantic shot recognition.
"""
from collections import deque
from fractions import Fraction
import subprocess
import tempfile
import numpy as np


def region(frame):
    height,width=frame.shape[:2]
    return frame[round(height*.1):round(height*.9),round(width*.2):round(width*.8)]


def difference(first,second):
    delta=np.abs(first.astype(np.float32)-second.astype(np.float32))/255.
    return max(float(delta.mean()),float(region(delta).mean()))


def similarity(first,second):
    a=region(first).astype(np.float32).ravel();b=region(second).astype(np.float32).ravel()
    a-=a.mean();b-=b.mean()
    norm=float(np.linalg.norm(a)*np.linalg.norm(b))
    if norm<1e-6:return float(difference(first,second)<.01)
    return float(np.dot(a,b)/norm)


def scan_frames(frames,fps,minimum=12,manual_candidates=None):
    rate=float(Fraction(fps))
    window=max(2,min(12,round(rate*.25)))
    flash_limit=max(1,min(12,round(rate*.2)))
    ring=deque(maxlen=max(8,flash_limit+3));scores=[];persistence=[]
    suppressed=set();flashes=[];bridges={};exposure_transitions=[]
    extreme_start=None;extreme_before=None;extreme_kind=None
    shape=None
    for index,frame in enumerate(frames):
        if shape is None:shape=frame.shape
        if frame.shape!=shape:raise RuntimeError('컷 분석 중 프레임 크기가 변경되었습니다.')
        scores.append(difference(ring[-1][1],frame) if ring else 0.)
        persistence.append(float('nan'))
        ring.append((index,frame))
        if index>=3:
            n=index-2;before=max(0,n-2)
            earlier=next(image for number,image in ring if number==before)
            persistence[n]=difference(earlier,frame)
        brightness=float(frame.mean())/255
        kind='dark' if brightness<4/255 else ('bright' if brightness>251/255 else None)
        if extreme_start is not None and kind!=extreme_kind:
            duration=index-extreme_start
            if extreme_before is not None and duration<=flash_limit:
                bridge=difference(extreme_before,frame)
                jump=max(scores[extreme_start],scores[index])
                correlation=similarity(extreme_before,frame)
                same=bridge<=.08 and bridge<=jump*.25 and correlation>=.85
                if same:
                    suppressed.update(range(extreme_start,index+1))
                    flashes.append(dict(start=extreme_start,end=index,kind=extreme_kind,
                                        bridge_score=bridge,return_similarity=correlation))
                else:
                    bridges[extreme_start]=bridge;bridges[index]=bridge
                    exposure_transitions.append(dict(start=extreme_start,end=index,bridge_score=bridge,
                                                      return_similarity=correlation))
            extreme_start=None;extreme_before=None
        if kind is not None and extreme_start is None:
            extreme_start=index;extreme_kind=kind
            extreme_before=ring[-2][1] if len(ring)>1 else None
    count=len(scores)
    if not count:raise RuntimeError('분석할 영상 프레임이 없습니다.')
    tail=dict(ring)
    for n in range(max(1,count-2),count):
        persistence[n]=difference(tail[max(0,n-2)],tail[count-1])
    values=np.asarray(scores,dtype=np.float64)
    noise=values[1:].copy()
    for index in suppressed:
        if 0<index<count:noise[index-1]=0
    median=float(np.median(noise)) if len(noise) else 0.
    percentile90=float(np.percentile(noise,90)) if len(noise) else 0.
    floor=max(.02,min(.15,3*percentile90+median))
    required_ratio=3.5
    candidates=[];reviews=[];rejected_motion=0
    requested=None if manual_candidates is None else set(manual_candidates)
    for n in range(1,count):
        if n in suppressed:continue
        score=scores[n]
        neighbors=scores[max(1,n-window):n]+scores[n+1:min(count,n+window+1)]
        background=max(.005,sum(neighbors)/len(neighbors)) if neighbors else .005
        ratio=score/background
        persistent=persistence[n]>=score*.55 or bridges.get(n,0)>=floor
        qualifies=(score>=floor and ratio>=required_ratio) if requested is None else n in requested
        if qualifies and persistent:
            candidates.append(dict(frame=n,content_score=score,adaptive_ratio=ratio,
                                   persistence_score=persistence[n],exposure_bridge_score=bridges.get(n),
                                   review_needed=bool(score<floor*1.5 or ratio<5)))
        elif (requested is not None and n in requested) or (score>=floor*.5 and ratio>=required_ratio):
            if len(reviews)<500:
                reviews.append(dict(frame=n,content_score=score,adaptive_ratio=ratio,
                                    reason='transient_change' if not persistent else 'below_video_floor'))
        elif score>=floor:
            rejected_motion+=1
    # Prefer the stronger candidate if two changes violate the minimum shot length.
    chosen=[];short=[]
    for candidate in sorted(candidates,key=lambda c:(-c['adaptive_ratio'],-c['content_score'],c['frame'])):
        n=candidate['frame']
        if n<minimum or count-n<minimum or any(abs(n-other['frame'])<minimum for other in chosen):
            short.append(n)
        else:chosen.append(candidate)
    chosen.sort(key=lambda c:c['frame']);cuts=[0]+[c['frame'] for c in chosen]
    report=dict(method='adaptive_content_v1' if requested is None else 'ffmpeg_scene_temporally_validated_v1',
                frame_count=count,automatic=bool(requested is None),calibrated_content_floor=floor,
                motion_percentile90=percentile90,adaptive_ratio_minimum=required_ratio,
                neighbor_window_frames=window,minimum_frames=minimum,flash_maximum_frames=flash_limit,
                suppressed_flashes=flashes,exposure_transitions=exposure_transitions,accepted=chosen,review_candidates=reviews,
                minimum_length_rejections=sorted(short),rejected_motion_frames=rejected_motion,
                review_candidate_limit=500,validation='full/center content; local motion ratio; before/after persistence; short exposure return check',
                limitations='Heuristic hard-cut detection. Review candidates and editorial transitions; no guarantee for every shot.')
    return list(zip(cuts,cuts[1:]+[count])),report


def scan_video(ffmpeg,source,meta,minimum=12,manual_candidates=None):
    width=min(192,int(meta['width']))
    height=max(8,2*round(width*int(meta['height'])/int(meta['width'])/2))
    frame_size=width*height*3
    args=[ffmpeg,'-v','error','-nostdin','-noautorotate','-i',str(source),'-map','0:v:0',
          '-vf',f'scale={width}:{height}','-an','-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','-']
    with tempfile.TemporaryFile() as errors:
        process=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=errors,
                                 creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        def decoded():
            while True:
                data=process.stdout.read(frame_size)
                if not data:break
                if len(data)!=frame_size:raise RuntimeError('컷 분석 프레임 디코딩이 중간에 종료되었습니다.')
                yield np.frombuffer(data,dtype=np.uint8).reshape(height,width,3)
        try:
            ranges,report=scan_frames(decoded(),meta['fps'],minimum,manual_candidates)
            code=process.wait()
            if code:
                errors.seek(0);raise RuntimeError(errors.read().decode('utf-8','replace')[-4000:])
            if report['frame_count']!=meta['frames']:raise RuntimeError('컷 분석 프레임 수가 원본과 일치하지 않습니다.')
            report['sample_resolution']=[width,height]
            return ranges,report
        finally:
            if process.poll() is None:process.kill();process.wait()
            process.stdout.close()

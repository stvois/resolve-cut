"""Version 2 recovery. Standard library, fixed per cut, actual-render candidates.

PNG-derived D65/sRGB Lab is an approximate output-space measurement, not scene
linear, calibrated-monitor Lab, or a promise of recovering lost source data.
"""
import math
import time

MAX_NEUTRAL_AB=2.0
MAX_SKIN_HUE=3.0
MAX_SKIN_SATURATION_FRACTION=.20
MAX_SLOPE_SPREAD=.04
MAX_OFFSET_SPREAD=.02
MIN_CONTRAST_RATIO=.80
NEUTRAL_CHROMA=12.0
MIN_NEUTRAL_SAMPLES=64
MIN_BAND_SAMPLES=24
MAX_COLOR_SAMPLES=2048
RENDER_BUDGET={1:24,2:36,3:48}
SCORE_WEIGHTS=dict(recovery=.70,contrast=.20,color=.10)
SCORE_TIE=.005
COARSE=(.01,.04,.08,.16,.24,.32,.40)
_LINEAR=[v/255/12.92 if v/255<=.04045 else ((v/255+.055)/1.055)**2.4 for v in range(256)]


def lab(rgb):
    r,g,b=(_LINEAR[v] for v in rgb)
    x=(.4124564*r+.3575761*g+.1804375*b)/.95047
    y=.2126729*r+.7151522*g+.072175*b
    z=(.0193339*r+.119192*g+.9503041*b)/1.08883
    def f(v):return v**(1/3) if v>216/24389 else (24389/27*v+16)/116
    x,y,z=map(f,(x,y,z));return 116*y-16,500*(x-y),200*(y-z)


def cdl(amounts):
    return dict(NodeIndex='2',Slope=' '.join(f'{1-lo-hi:.8f}' for lo,hi in amounts),
                Offset=' '.join(f'{lo:.8f}' for lo,hi in amounts),Power='1 1 1',Saturation='1')


def quantile(values,p):
    if not values:return None
    values=sorted(values);return values[round((len(values)-1)*p)]


def context(source,auto,skin=None,skin_masks=None,skin_reason='not_measured'):
    if len(source)!=len(auto) or not source:raise ValueError('색 균형 표본 개수 불일치')
    refs=[];clipped=[];mid=[]
    stride=max(1,math.ceil(sum(len(im)//3 for im in auto)/MAX_COLOR_SAMPLES))
    for frame,(s,a) in enumerate(zip(source,auto)):
        if len(s)!=len(a) or len(a)%3:raise ValueError('색 균형 표본 크기 불일치')
        for i in range(0,len(a),3*stride):
            original=s[i:i+3];before=a[i:i+3]
            if not all(8<=v<=247 for v in original):continue
            old=lab(before);original_lab=lab(original)
            if min(before)<=1 or max(before)>=254:
                if math.hypot(*original_lab[1:])>=8:clipped.append((frame,i,original_lab))
                continue
            if 20<=old[0]<=85:mid.append((frame,i,old[0]))
            if math.hypot(*old[1:])<=NEUTRAL_CHROMA:
                refs.append((frame,i,old,original_lab,'shadows' if old[0]<35 else 'midtones' if old[0]<70 else 'highlights'))
    masks=skin_masks or [[] for _ in auto]
    measured=skin.measure(auto,masks) if skin else None
    return dict(source=source,auto=auto,refs=refs,clipped=clipped,mid=mid,
                skin=skin,skin_masks=masks,skin_before=measured,skin_reason=skin_reason)


def color_check(ctx,images,amounts):
    if len(images)!=len(ctx['auto']) or any(len(a)!=len(b) for a,b in zip(images,ctx['auto'])):raise ValueError('색 균형 출력 표본 크기 불일치')
    groups={name:[] for name in ('shadows','midtones','highlights')};source_deltas=[];auto_source=[]
    for f,i,old,original,band in ctx['refs']:
        after=lab(images[f][i:i+3]);groups[band].append(math.hypot(after[1]-old[1],after[2]-old[2]))
        source_deltas.append(math.hypot(after[1]-original[1],after[2]-original[2]))
        auto_source.append(math.hypot(old[1]-original[1],old[2]-original[2]))
    bands={name:dict(samples=len(v),mean_ab=sum(v)/len(v) if v else None,measured=len(v)>=MIN_BAND_SAMPLES) for name,v in groups.items()}
    failures=[f'neutral_{name}' for name,v in bands.items() if v['measured'] and v['mean_ab']>MAX_NEUTRAL_AB]
    measured=sum(len(v) for v in groups.values())>=MIN_NEUTRAL_SAMPLES and any(v['measured'] for v in bands.values())
    slope=[1-lo-hi for lo,hi in amounts];offset=[lo for lo,hi in amounts]
    spreads=dict(slope=max(slope)-min(slope),offset=max(offset)-min(offset))
    if not measured:
        if spreads['slope']>MAX_SLOPE_SPREAD+1e-9:failures.append('unmeasured_slope_spread')
        if spreads['offset']>MAX_OFFSET_SPREAD+1e-9:failures.append('unmeasured_offset_spread')
    old_l=[v for _,_,v in ctx['mid']];new_l=[lab(images[f][i:i+3])[0] for f,i,_ in ctx['mid']]
    old_contrast=(quantile(old_l,.9)-quantile(old_l,.1)) if old_l else None
    ratio=(quantile(new_l,.9)-quantile(new_l,.1))/old_contrast if old_contrast is not None and old_contrast>=4 else None
    if ratio is not None and ratio<MIN_CONTRAST_RATIO:failures.append('midtone_contrast')
    skin_result=dict(status='unmeasured',reason=ctx['skin_reason'],hue_shift_degrees=None,saturation_fraction=None)
    if ctx['skin_before']:
        after=ctx['skin'].measure(images,ctx['skin_masks'])
        if after:
            hue=abs(ctx['skin'].angle_delta(after['angle_degrees'],ctx['skin_before']['angle_degrees']))
            def saturation(ims):
                vals=[math.hypot(*ctx['skin'].chroma(im[i:i+3])) for im,mask in zip(ims,ctx['skin_masks']) for i in mask]
                return sum(vals)/len(vals) if vals else 0
            base_sat=saturation(ctx['auto']);delta=abs(saturation(images)-base_sat)/base_sat if base_sat else None
            skin_result=dict(status='measured',hue_shift_degrees=hue,saturation_fraction=delta)
            if hue>MAX_SKIN_HUE:failures.append('skin_hue')
            if delta is not None and delta>MAX_SKIN_SATURATION_FRACTION:failures.append('skin_saturation')
        else:
            skin_result['reason']='candidate_skin_measurement_lost';failures.append('skin_measurement_lost')
    direction=[]
    for f,i,original in ctx['clipped']:
        after=lab(images[f][i:i+3])
        if math.hypot(*after[1:])>=5:
            direction.append(abs((math.degrees(math.atan2(after[2],after[1])-math.atan2(original[2],original[1]))+180)%360-180))
    means=[v['mean_ab'] for v in bands.values() if v['measured']]
    color_penalty=max(means,default=0)/MAX_NEUTRAL_AB if measured else max(spreads['slope']/MAX_SLOPE_SPREAD,spreads['offset']/MAX_OFFSET_SPREAD)
    if skin_result['hue_shift_degrees'] is not None:color_penalty=max(color_penalty,skin_result['hue_shift_degrees']/MAX_SKIN_HUE)
    return dict(status='measured' if measured else 'unmeasured_guarded',neutral_bands=bands,
                missing_bands=[k for k,v in bands.items() if not v['measured']],channel_spread=spreads,
                source_mean_ab=sum(source_deltas)/len(source_deltas) if source_deltas else None,
                auto_source_mean_ab=sum(auto_source)/len(auto_source) if auto_source else None,
                restored_source_hue_error_degrees=sum(direction)/len(direction) if direction else None,
                skin=skin_result,midtone_contrast_ratio=ratio,color_penalty=min(1.,color_penalty),failures=failures,
                measurement='288px 8-bit exported PNG; approximate D65/sRGB Lab')


def recover(clip,level,source,auto,render,metrics,ctx=None):
    started=time.monotonic();ctx=ctx or context(source,auto)
    masks=metrics.clipping_masks(source,auto);before=metrics.counts(masks);threshold=metrics.sample_threshold(source)
    active=[[n>=threshold for n in channel] for channel in before]
    limit=RENDER_BUDGET[level];trials=[];cache={};brackets=[];stops=[];renders=0
    neutral=[[0.,0.] for _ in range(3)]
    def key(a):return tuple(round(v,6) for row in a for v in row)
    def evaluate(amounts,branch,direction=None):
        nonlocal renders
        amounts=[[round(v,6) for v in row] for row in amounts];k=key(amounts)
        if k in cache:return cache[k]
        if renders>=limit:return None
        if k==key(neutral):images=auto
        else:
            if not clip.SetCDL(cdl(amounts)):raise RuntimeError('버전2 RGB CDL 적용 실패')
            images=render();renders+=1
        quality=metrics.quality(auto,images,source);balance=color_check(ctx,images,amounts)
        failures=[f'quality_{"RGB"[c]}' for c in metrics.quality_failures(quality,threshold)]+balance['failures']
        after=metrics.clipping_counts(images,masks)
        significant_before=sum(before[c][s] for c in range(3) for s in range(2) if active[c][s])
        residual=sum(after[c][s] for c in range(3) for s in range(2) if active[c][s])
        recovery=max(0.,1-residual/significant_before) if significant_before else 0.
        contrast=balance['midtone_contrast_ratio'];contrast=1. if contrast is None else min(1.,contrast)
        score=SCORE_WEIGHTS['recovery']*recovery+SCORE_WEIGHTS['contrast']*contrast-SCORE_WEIGHTS['color']*balance['color_penalty']
        row=dict(values=amounts,branch=branch,direction=direction,quality=quality,color_balance=balance,after=after,
                 recovered_fraction=recovery,score=score,magnitude=sum(lo+hi+lo for lo,hi in amounts)/3,
                 accepted=not failures,rejection_reasons=failures)
        cache[k]=(row,images);trials.append(row);return cache[k]
    initial=evaluate(neutral,'neutral');best=initial
    def better(a,b):
        if not a or not a[0]['accepted']:return b
        if not b or not b[0]['accepted']:return a
        delta=a[0]['score']-b[0]['score']
        return a if delta>SCORE_TIE or abs(delta)<=SCORE_TIE and a[0]['magnitude']<b[0]['magnitude']-1e-9 else b
    def walk(start,directions,budget,branch):
        nonlocal best
        candidate=start;count=0;blocked=set();last=[0.]*len(directions)
        origin=[v.copy() for v in start[0]['values']]
        for amount in COARSE:
            for index,(channels,side) in enumerate(directions):
                if index in blocked:continue
                if count>=budget or renders>=limit-3:return candidate
                anchor=[v.copy() for v in candidate[0]['values']]
                for c in channels:anchor[c][side]=origin[c][side]
                proposed=[v.copy() for v in anchor]
                for channel in channels:proposed[channel][side]=min((.16 if side==0 else .40),origin[channel][side]+amount)
                if key(proposed)==key(candidate[0]['values']):continue
                trial=evaluate(proposed,branch,dict(channels=''.join('RGB'[c] for c in channels),region=('shadows','highlights')[side]))
                if trial is None:return candidate
                count+=1;best=better(trial,best)
                if not trial[0]['accepted']:
                    stops.append(dict(branch=branch,direction=trial[0]['direction'],amount=amount,reasons=trial[0]['rejection_reasons']))
                    brackets.append((anchor,channels,side,last[index],amount));blocked.add(index);continue
                last[index]=amount;candidate=better(trial,candidate)
                if all(trial[0]['after'][c][side]<=max(4,before[c][side]*.1) for c in channels if active[c][side]):blocked.add(index)
        return candidate
    if any(any(row) for row in active):
        common_dirs=[([0,1,2],s) for s in range(2) if any(active[c][s] for c in range(3))]
        common=walk(initial,common_dirs,8,'common')
        directions=[([c],s) for c in range(3) for s in range(2) if active[c][s]]
        directions.sort(key=lambda v:-before[v[0][0]][v[1]])
        walk(initial,directions,max(len(directions),(limit-8)//3),'independent')
        walk(common,directions,max(0,limit-renders-3),'common_plus_channel')
        for anchor,channels,side,lo,hi in brackets:
            if renders>=limit-1:break
            for _ in range(2):
                if renders>=limit-1 or hi-lo<.002:break
                mid=(lo+hi)/2;proposed=[v.copy() for v in anchor]
                for c in channels:proposed[c][side]=min(.16 if side==0 else .4,anchor[c][side]+mid)
                trial=evaluate(proposed,'refine',dict(channels=''.join('RGB'[c] for c in channels),region=('shadows','highlights')[side]))
                if trial is None:break
                best=better(trial,best)
                if trial[0]['accepted']:lo=mid
                else:hi=mid
        # A safe shadow-only and a safe highlight-only fit can complement each
        # other. Test their joint value rather than discarding one on a greedy
        # path. This is still subject to every existing and new guard.
        common_safe=[t['values'][0] for t in trials if t['accepted'] and
                     all(row==t['values'][0] for row in t['values'])]
        lo=max((row[0] for row in common_safe),default=0.)
        hi=max((row[1] for row in common_safe),default=0.)
        if lo and hi:best=better(evaluate([[lo,hi] for _ in range(3)],'common_joint'),best)
    best=best if best and best[0]['accepted'] else initial
    values=best[0]['values'] if best and best[0]['accepted'] else neutral
    if not clip.SetCDL(cdl(values)):raise RuntimeError('버전2 최종 RGB CDL 복구 실패')
    images=best[1] if best else auto;after=metrics.clipping_counts(images,masks)
    applied=key(values)!=key(neutral)
    warning='' if applied else '버전2: 보호 기준 내 유효한 계조 개선을 찾지 못해 2번 RGB를 중립으로 유지했습니다.' if any(any(row) for row in active) else ''
    check=best[0]['color_balance'] if best else color_check(ctx,auto,neutral)
    if check['status']!='measured':warning+=' 무채색 표본 부족: 채널 차이 제한을 적용했습니다. 수동 색 확인이 필요합니다.'
    groups=metrics.detail_groups(source,auto,images,masks)
    if applied and not any(g['detail_recovered'] for g in groups):warning+=' 실제 계조 증가가 확인되지 않았습니다.'
    return dict(status='applied' if applied else 'neutral',method='balanced',slope=[1-lo-hi for lo,hi in values],offset=[lo for lo,hi in values],
                before=before,after=after,groups=groups,cdl=clip.GetCDL(2),warning=warning.strip(),search_trials=trials,
                guard_limited_channels=sorted({c for stop in stops for c in stop['direction']['channels']}),
                color_balance=check,search_stops=stops,selected_branch=best[0]['branch'] if best else 'neutral',
                performance=dict(candidate_render_batches=renders,candidate_frame_exports=renders*len(source),cache_entries=len(cache),
                                 render_budget=limit,fit_seconds=time.monotonic()-started),
                score_weights=SCORE_WEIGHTS.copy(),limits=dict(neutral_ab=MAX_NEUTRAL_AB,skin_hue_degrees=MAX_SKIN_HUE,
                skin_saturation_fraction=MAX_SKIN_SATURATION_FRACTION,slope_spread=MAX_SLOPE_SPREAD,offset_spread=MAX_OFFSET_SPREAD,
                min_contrast_ratio=MIN_CONTRAST_RATIO,shadow_offset=.16,highlight_reduction=.40),_context=ctx)

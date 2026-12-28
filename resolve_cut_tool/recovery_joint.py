"""Local next iteration of version 2; no GUI, network, or Resolve connection on import."""
import hashlib
import importlib.util
import math
import struct
import time
import base64
from pathlib import Path

STRENGTHS=(1.,.75,.5)
CURVES=(0.,.35,.65)
KEY_OUTPUT_GAIN=0x0C30001D
SCORE_WEIGHTS=dict(recovery=.70,contrast=.20,color=.10,auto_reduction=.015)
CONTRAST_TARGET=(.90,1.05)
MAX_CONTRAST_RATIO=1.10
LABELS=('Auto Balance','RGB 계조 복원','명암비·균형 정리','Temperature','Lift·Gamma·Gain·Offset',
        '화이트 밸런스 Temp-Tint','Contrast-Saturation','Secondary balance','Secondary Color','look')


def codec():
    spec=importlib.util.spec_from_file_location('resolve_cut_joint_codec',Path(__file__).with_name('drx_native.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def layout():
    return [(i+1,100+180*(i if i<5 else 9-i),100 if i<5 else 300) for i in range(10)]


def compose(xml):
    d=codec();root=d.load(xml);originals=d.nodes(root);sources=[n for n in originals if d.auto_data(n)]
    if len(sources)!=1:raise ValueError('Auto Balance 데이터가 한 개여야 합니다.')
    start=d.get(originals[0],1);made=[]
    for i,label in enumerate(LABELS):
        node=list(originals[0]);_,x,y=layout()[i]
        for f,w,v in ((1,0,start+i),(2,0,i+1),(4,0,2*x),(5,0,2*y),(6,2,label.encode('utf-8')),(7,0,1)):
            node=d.put(node,f,w,v)
        node=d.put(node,9,2,d.get(sources[0],9) if i==0 else d.pack([(2,2,bytes((3,4,5,6,18)))]))
        made.append(node)
    graph=[f for f in d.fields(d.get(root,1)) if f[0] not in (7,8)]
    graph=d.put(graph,1,0,start+9)
    for marker,target in ((9,start),(10,start+9)):
        outer=d.fields(d.get(graph,marker));conn=d.put(d.fields(d.get(outer,3)),4,0,target)
        graph=d.put(graph,marker,2,d.pack(d.put(outer,3,2,d.pack(conn))))
    graph += [(7,2,d.pack(n)) for n in made]
    graph += [(8,2,d.pack([(1,0,start+i),(3,0,start+i+1),(5,0,64),(6,0,64),(7,0,i+3)])) for i in range(9)]
    return d.save(xml,d.put(root,1,2,d.pack(graph)))


def with_auto_strength(xml,amount):
    """Set native node-1 Key Output Gain. Keep Auto Color payload byte-identical.

    ct9 / 0x0C30001D layout reference: samuelgursky/davinci-resolve-mcp,
    resolve-advanced/vendor/drx-parameters/parameter-ids.js (KEY_PALETTE).
    Resolve render + exported DRX readback are required to validate this format.
    """
    if not 0<=amount<=1:raise ValueError('Auto Balance 강도 범위는 0~1입니다.')
    d=codec();root=d.load(xml);graph=d.fields(d.get(root,1));changed=[]
    for f,w,v in graph:
        if f==7:
            node=d.fields(v)
            if d.get(node,2)==1:
                correctors=d.fields(d.get(node,9));blocks=[d.fields(val) for num,wire,val in correctors if num==1 and d.get(d.fields(val),1)==9]
                if len(blocks)>1:raise ValueError('Key 출력 블록이 중복되었습니다.')
                block=blocks[0] if blocks else [(1,0,9),(3,0,1),(6,2,d.pack([(2,2,d.pack([(1,0,1)]))]))]
                outer=d.fields(d.get(block,6));inner=d.fields(d.get(outer,2))
                inner=[a for a in inner if not (a[0]==3 and d.get(d.fields(a[2]),1)==KEY_OUTPUT_GAIN)]
                inner.append((3,2,d.pack([(1,0,KEY_OUTPUT_GAIN),(2,2,d.pack([(1,5,struct.pack('<f',amount))]))])))
                block=d.put(block,6,2,d.pack(d.put(outer,2,2,d.pack(inner))))
                correctors=[a for a in correctors if not (a[0]==1 and d.get(d.fields(a[2]),1)==9)]
                correctors.append((1,2,d.pack(block)));node=d.put(node,9,2,d.pack(correctors));v=d.pack(node)
        changed.append((f,w,v))
    return d.save(xml,d.put(root,1,2,d.pack(changed)))


def auto_strength(xml):
    d=codec();node=next(n for n in d.nodes(d.load(xml)) if d.get(n,2)==1)
    for f,w,v in d.fields(d.get(node,9)):
        if f!=1:continue
        block=d.fields(v)
        if d.get(block,1)!=9:continue
        for num,wire,val in d.fields(d.get(d.fields(d.get(block,6)),2)):
            if num==3:
                entry=d.fields(val)
                if d.get(entry,1)==KEY_OUTPUT_GAIN:return struct.unpack('<f',d.get(d.fields(d.get(entry,2)),1))[0]
    return 1.


def tone(x,amount):
    if amount==0:return x
    if not 0<amount<1:raise ValueError('S 곡선 강도는 0~1 사이여야 합니다.')
    margin=2/255;slope=(1-2*margin)*(1-amount)
    if x<0:return margin*math.exp(max(-700,slope*x/margin))
    if x>1:return 1-margin*math.exp(max(-700,-slope*(x-1)/margin))
    return margin+(1-2*margin)*(x+amount*x*(1-x)*(2*x-1))


def curve_text(amount,size=8192):
    if amount not in CURVES[1:]:raise ValueError('지원하지 않는 S 곡선입니다.')
    header=f'TITLE "ResolveCut neutral S curve {amount:.2f}"\nLUT_1D_SIZE {size}\nLUT_1D_INPUT_RANGE -0.5 1.5\n'
    return header+''.join(' '.join([f'{tone(-.5+2*i/(size-1),amount):.10f}']*3)+'\n' for i in range(size))


def install_curves(directory=None):
    if directory is None:
        import os
        directory=Path(os.environ.get('PROGRAMDATA',r'C:\ProgramData'))/'Blackmagic Design/DaVinci Resolve/Support/LUT'
    root=Path(directory).resolve();result={}
    for amount in CURVES[1:]:
        data=curve_text(amount).encode('ascii');digest=hashlib.sha256(data).hexdigest()[:12]
        path=root/'ResolveCut'/'Recovery2'/f'S{round(amount*100):02d}_{digest}.cube'
        if not path.resolve().is_relative_to(root):raise ValueError('S 곡선 경로가 LUT 루트 밖입니다.')
        path.parent.mkdir(parents=True,exist_ok=True)
        try:
            with path.open('xb') as file:file.write(data)
        except FileExistsError:
            if path.read_bytes()!=data:raise ValueError('동일 이름의 S 곡선 파일 내용이 다릅니다.')
        result[amount]=path
    return result


def curve_seeds(rows,limit=3):
    """Reserve one slot for contrast-only failures that an S curve can repair.

    All other guards remain mandatory, and every resulting final curve candidate
    must pass the complete set of guards.
    """
    key=lambda row:(-round(row['score']/.005),row['magnitude'])
    safe=sorted((r for r in rows if r['accepted']),key=key)
    repairable=sorted((r for r in rows if set(r['rejection_reasons'])=={'midtone_contrast'}),key=key)
    return sorted(safe[:limit-1]+repairable[:1],key=key) if repairable else safe[:limit]


def optimize(clip,base_xml,work,n,level=1):
    """Compare joint candidates; pilot frames prune, all finalists get five frames.

    The curve cannot earn recovery points by merely hiding clipping: recovery
    credit is bounded by the render BEFORE the curve as well as after it.
    """
    spec=importlib.util.spec_from_file_location('resolve_cut_joint_quality',Path(__file__).with_name('balanced_recovery.py'))
    b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
    started=time.monotonic();work=Path(work);work.mkdir(parents=True,exist_ok=True)
    curves=install_curves()
    if len(codec().nodes(codec().load(base_xml)))!=10:raise ValueError('버전2는 10노드 작업 그래프가 필요합니다.')
    frames=sorted({min(int(clip.GetDuration())-1,int(clip.GetDuration()*p)) for p in (.1,.25,.5,.75,.9)})
    pilots=sorted({min(int(clip.GetDuration())-1,int(clip.GetDuration()*p)) for p in (.25,.75)})
    # Export LUT files are discovered by the caller before fitting.
    variants={};cache={};pngs={};last=None;exports=0;hits=0;trials=[];original={}
    neutral=((0.,0.),)*3
    def state(strength,values=neutral,curve=0.,hue=50.):
        return (strength,tuple(tuple(round(x,6) for x in row) for row in values),curve,hue)
    def apply(s):
        nonlocal last
        strength,values,curve,hue=s
        reset=last is None or last[0]!=strength or last[3]!=hue or curve==0 and last[2]!=0
        if reset:
            if (strength,hue) not in variants:
                xml=with_auto_strength(base_xml,strength)
                if hue!=50:xml=n.drx.with_node_hue(xml,2,hue)
                path=work/f'auto_{strength:.2f}_hue_{hue:.3f}.drx';path.write_text(xml,encoding='utf-8');variants[strength,hue]=path
            if not clip.GetNodeGraph().ApplyGradeFromDRX(str(variants[strength,hue]),0):raise RuntimeError('버전2 강도 DRX 적용 실패')
        if reset or last[1]!=values:
            if not clip.SetCDL(b.cdl(values)):raise RuntimeError('버전2 RGB 후보 적용 실패')
        graph=clip.GetNodeGraph()
        if curve:
            if reset or last[2]!=curve:
                if not graph.SetLUT(3,str(curves[curve])):raise RuntimeError('버전2 S 곡선 LUT 적용 실패. LUT 목록을 갱신하세요.')
        if not graph.SetNodeEnabled(3,True):raise RuntimeError('버전2 명암비 노드 활성 실패')
        last=s
    def read(s,positions):
        nonlocal exports,hits
        missing=[f for f in positions if (s,f) not in cache]
        if missing:
            apply(s)
            for f in missing:
                result=clip.ExportFrame(f,{'outputType':'encodedString','encodedImageFormat':'png','maxDimension':288})
                if not result or not result.get('success'):raise RuntimeError('버전2 후보 프레임 렌더 실패')
                png=base64.b64decode(result['data']);cache[s,f]=n.png_rgb(png);pngs[s,f]=png;exports+=1
                notify=getattr(n,'on_preview',None)
                if notify:notify(png,dict(frame=f,source_rgb=original.get(f),stage='candidate',frames_rendered=exports,auto_strength=s[0],curve=s[2],hue_ui=s[3]))
        hits+=len(positions)-len(missing)
        return [cache[s,f] for f in positions]
    full=state(1.);auto100=read(full,frames)
    apply(full);graph=clip.GetNodeGraph()
    if not graph.SetNodeEnabled(1,False):raise RuntimeError('버전2 원본 참조 우회 실패')
    try:
        source=n.render_samples(clip,frames);exports+=len(frames)
    finally:
        if not graph.SetNodeEnabled(1,True):raise RuntimeError('버전2 Auto Balance 활성 복구 실패')
        last=None
    original=dict(zip(frames,source));all_auto={1.:dict(zip(frames,auto100))}
    boxes_by_frame={};skin_reason='no_reliable_face_skin'
    skin_frames=[f for f in frames if f in {min(int(clip.GetDuration())-1,int(clip.GetDuration()*p)) for p in n.processing.settings(level)['skin_positions']}]
    try:boxes_by_frame=dict(zip(skin_frames,n.skin.detect_faces([pngs[full,f] for f in skin_frames])))
    except (OSError,ValueError,RuntimeError,TimeoutError):skin_reason='face_detector_unavailable'
    contexts={}
    def context(strength,positions):
        key=(strength,tuple(positions))
        if key not in contexts:
            ims=read(state(strength),positions);all_auto.setdefault(strength,{}).update(zip(positions,ims))
            masks=[n.skin.skin_indices(im,*n.skin.dimensions(pngs[state(strength),f]),boxes_by_frame.get(f,[])) for im,f in zip(ims,positions)]
            contexts[key]=b.context([original[f] for f in positions],ims,n.skin,masks,skin_reason)
        return contexts[key]
    def assess(s,positions,phase):
        strength,values,curve,hue=s;ims=read(s,positions);ctx=context(strength,positions)
        src=[original[f] for f in positions];global_auto=[all_auto[1.][f] for f in positions]
        q=n.metrics.quality(ctx['auto'],ims,src);threshold=n.metrics.sample_threshold(src)
        balance=b.color_check(ctx,ims,values)
        reasons=[f'quality_{"RGB"[c]}' for c in n.metrics.quality_failures(q,threshold)]+balance['failures']
        ratio=balance['midtone_contrast_ratio']
        if ratio is not None and ratio>MAX_CONTRAST_RATIO:reasons.append('contrast_above_target')
        masks=n.metrics.clipping_masks(src,global_auto);before=n.metrics.counts(masks);total=sum(map(sum,before))
        after=n.metrics.clipping_counts(ims,masks)
        rgb_only=read(state(strength,values,0.,hue),positions) if curve else ims
        after_rgb=n.metrics.clipping_counts(rgb_only,masks)
        recovery=max(0.,1-max(sum(map(sum,after)),sum(map(sum,after_rgb)))/total) if total else 0.
        contrast=1. if ratio is None or CONTRAST_TARGET[0]<=ratio<=CONTRAST_TARGET[1] else max(0.,1-min(abs(ratio-v) for v in CONTRAST_TARGET)/.25)
        color=balance['color_penalty'];skin_measure=n.skin.measure(ims,ctx['skin_masks'])
        if skin_measure:color=max(color,min(1.,abs(skin_measure['error_degrees'])/35))
        # A small absolute-chroma penalty on the same global neutral regions
        # prevents low Auto strength from winning only by retaining a colour cast.
        global_ctx=context(1.,positions)
        chroma=[math.hypot(*b.lab(ims[f][i:i+3])[1:]) for f,i,*_ in global_ctx['refs']]
        if len(chroma)>=b.MIN_NEUTRAL_SAMPLES:color=max(color,min(1.,sum(chroma)/len(chroma)/12))
        score=SCORE_WEIGHTS['recovery']*recovery+SCORE_WEIGHTS['contrast']*contrast-SCORE_WEIGHTS['color']*color-SCORE_WEIGHTS['auto_reduction']*(1-strength)
        row=dict(phase=phase,auto_strength=strength,values=[list(v) for v in values],curve=curve,hue_ui=hue,
                 accepted=not reasons,rejection_reasons=reasons,score=score,recovered_fraction=recovery,
                 recovered_without_curve=1-sum(map(sum,after_rgb))/total if total else 0.,
                 contrast_ratio=ratio,color_balance=balance,quality=q,
                 magnitude=sum(2*lo+hi for lo,hi in values)/3+curve*.01+(1-strength)*.01)
        trials.append(row);return row
    def order(row):return (-round(row['score']/.005),row['magnitude'])
    bases=[]
    for strength in STRENGTHS:
        ctx=context(strength,pilots);auto=ctx['auto'];mask=n.metrics.clipping_masks([original[f] for f in pilots],auto)
        counts=n.metrics.counts(mask);threshold=n.metrics.sample_threshold([original[f] for f in pilots])
        shadows=any(c[0]>=threshold for c in counts);highlights=any(c[1]>=threshold for c in counts)
        proposals=[neutral]
        for lo,hi in ((.02,.02),(.04,.08),(.08,.16)):
            values=tuple((lo if shadows else 0.,hi if highlights else 0.) for _ in range(3))
            if values not in proposals:proposals.append(values)
        for values in proposals:bases.append(assess(state(strength,values),pilots,'pilot_rgb'))
    # Shortlist globally, then spend renders on tone curves. No per-frame grade.
    for strength in STRENGTHS:
        safe=sorted((row for row in bases if row['accepted'] and row['auto_strength']==strength),key=order)
        if not safe:continue
        best=safe[0];values=[list(v) for v in best['values']]
        src=[original[f] for f in pilots];global_auto=[all_auto[1.][f] for f in pilots]
        masks=n.metrics.clipping_masks(src,global_auto)
        left=n.metrics.clipping_counts(read(state(strength,values),pilots),masks)
        channel,side=max(((c,s) for c in range(3) for s in range(2)),key=lambda pair:left[pair[0]][pair[1]])
        if left[channel][side]<n.metrics.sample_threshold(src):continue
        values[channel][side]=min(.16 if side==0 else .40,values[channel][side]+(.01 if side==0 else .02))
        extra=assess(state(strength,values),pilots,'pilot_channel')
        bases.append(extra)
    for row in curve_seeds(bases):
        for curve in CURVES[1:]:assess(state(row['auto_strength'],row['values'],curve),pilots,'pilot_curve')
    ranked=sorted((row for row in trials if row['accepted']),key=order)
    selected=None
    for row in ranked[:3]:
        s=state(row['auto_strength'],row['values'],row['curve']);checked=assess(s,frames,'final_five_samples')
        if checked['accepted']:selected=checked;break
    if selected is None:
        selected=assess(full,frames,'neutral_fallback')
        if not selected['accepted']:raise RuntimeError('버전2 중립 복귀의 품질 검증 실패')
    chosen=state(selected['auto_strength'],selected['values'],selected['curve'])
    ctx=context(selected['auto_strength'],frames);skin_result=dict(status='skipped',target_degrees=n.skin.TARGET_DEGREES,
        hue_ui=50.,scope='global',reason='no_reliable_skin',warning='',measurement_method='unmeasured')
    skin_before=n.skin.measure(read(chosen,frames),ctx['skin_masks'])
    if skin_before:
        skin_result.update(reason='already_within_tolerance',before=skin_before,measurement_method='face')
        if chosen[1]==neutral and chosen[2]==0:skin_result['reason']='neutral_recovery_keep_hue_neutral'
        elif abs(skin_before['error_degrees'])>n.skin.TOLERANCE_DEGREES:
            for ui in (49.5,50.5):
                probe=assess(state(*chosen[:3],ui),pilots,'pilot_hue')
                if not probe['accepted']:continue
                measured=n.skin.measure(read(state(*chosen[:3],ui),pilots),context(chosen[0],pilots)['skin_masks'])
                if measured and abs(measured['error_degrees'])<abs(skin_before['error_degrees'])-.5:
                    check=assess(state(*chosen[:3],ui),frames,'final_hue_five_samples')
                    if check['accepted']:
                        chosen=state(*chosen[:3],ui);selected=check
                        skin_result.update(status='applied',hue_ui=ui,reason='joint_final_verified',after=measured)
                        break
    apply(chosen);final=read(chosen,frames);chosen_auto=read(state(chosen[0]),frames);apply(chosen)
    audit=n.metrics.audit(source,chosen_auto,final);audit['sample_frames']=frames
    audit['quality_limited_channels']=['RGB'[c] for c in n.metrics.quality_failures(audit['quality'],audit['threshold'])]
    if audit['quality_limited_channels'] or selected['color_balance']['failures']:raise RuntimeError('버전2 최종 5표본 품질·색 균형 실패')
    notify=getattr(n,'on_preview',None)
    if notify:
        middle=frames[len(frames)//2]
        notify(pngs[chosen,middle],dict(frame=middle,source_rgb=original[middle],stage='final',frames_rendered=exports,auto_strength=chosen[0],curve=chosen[2],hue_ui=chosen[3]))
    neutral_selected=chosen[1]==neutral and chosen[2]==0 and chosen[3]==50
    warning='최종 출력의 일부 클리핑이 남습니다.' if audit['unresolved'] else ''
    if selected['color_balance']['status']!='measured':warning+=' 무채색 표본 부족: 채널 차이 제한으로 검토가 필요합니다.'
    if neutral_selected:warning+=' 계조·명암비 노드는 중립입니다. 추가 복원으로 표시하지 않습니다.'
    audit.update(warning=warning.strip(),color_balance=selected['color_balance'])
    cdl=clip.GetCDL(2)
    result=dict(status='neutral' if neutral_selected else 'applied',method='balanced_joint',sample_frames=frames,
        auto_strength=chosen[0],slope=list(map(float,cdl['Slope'].split())),offset=list(map(float,cdl['Offset'].split())),cdl=cdl,
        before=audit['before'],after=audit['after'],groups=audit['groups'],warning=warning.strip(),search_trials=trials,
        guard_limited_channels=[],final_color_balance=selected['color_balance'],color_balance=selected['color_balance'],
        performance=dict(frame_exports=exports,cache_hits=hits,seconds=time.monotonic()-started,pilot_positions=pilots,
                         pilot_rgb_candidates=len(bases),pilot_curve_candidates=sum(t['phase']=='pilot_curve' for t in trials)),
        tone_curve=dict(amount=chosen[2],file=str(curves[chosen[2]]) if chosen[2] else None,target_contrast_ratio=[.90,1.05],
                        node=3,reference='selected Auto Balance before RGB/tone'),
        selected_values=selected,limits=dict(neutral_ab=2.,skin_hue_degrees=3.,min_contrast=.80,max_contrast=1.10),
        score_weights=SCORE_WEIGHTS.copy(),
        auto100_comparison=n.metrics.audit(source,auto100,final),
        raw_original=source,raw_auto100=auto100,raw_final=final)
    return result,skin_result,audit

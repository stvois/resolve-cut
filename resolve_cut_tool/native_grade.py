"""Resolve Auto Balance, adaptive RGB recovery, and seven neutral correctors.

Standard library only, so the copied console workflow works with Resolve's Python.
"""
import base64
import hashlib
import importlib.util
from pathlib import Path
from datetime import datetime
import struct
import zlib

spec = importlib.util.spec_from_file_location('resolve_cut_drx_native', Path(__file__).with_name('drx_native.py'))
drx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drx)
spec = importlib.util.spec_from_file_location('resolve_cut_skin_tone', Path(__file__).with_name('skin_tone.py'))
skin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(skin)
spec = importlib.util.spec_from_file_location('resolve_cut_color_metrics', Path(__file__).with_name('color_metrics.py'))
metrics = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metrics)
spec = importlib.util.spec_from_file_location('resolve_cut_processing', Path(__file__).with_name('processing.py'))
processing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(processing)
spec = importlib.util.spec_from_file_location('resolve_cut_capabilities', Path(__file__).with_name('resolve_capabilities.py'))
capabilities = importlib.util.module_from_spec(spec)
spec.loader.exec_module(capabilities)


def frame_timecode(frame, fps):
    nominal = round(float(fps))
    seconds, ff = divmod(int(round(frame)), nominal)
    minutes, ss = divmod(seconds,60); hh, mm = divmod(minutes,60)
    return f'{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}'


def png_rgb(data):
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('Expected PNG frame')
    pos=8; compressed=bytearray(); header=None
    while pos<len(data):
        size=struct.unpack('>I',data[pos:pos+4])[0]; tag=data[pos+4:pos+8]; value=data[pos+8:pos+8+size];pos+=size+12
        if tag==b'IHDR':
            header=struct.unpack('>IIBBBBB',value)
        elif tag==b'IDAT':
            compressed+=value
        elif tag==b'IEND':
            break
    width,height,depth,color,compression,filtering,interlace=header
    if depth not in (8,16) or color not in (2,6) or interlace:
        raise ValueError('Unsupported Resolve PNG encoding')
    channels=3 if color==2 else 4; size=depth//8; bpp=channels*size; stride=width*bpp
    raw=zlib.decompress(compressed); output=bytearray(); previous=bytearray(stride); pos=0
    def paeth(a,b,c):
        p=a+b-c; da,db,dc=abs(p-a),abs(p-b),abs(p-c)
        return a if da<=db and da<=dc else b if db<=dc else c
    for _ in range(height):
        method=raw[pos];row=bytearray(raw[pos+1:pos+1+stride]);pos+=stride+1
        for i in range(stride):
            a=row[i-bpp] if i>=bpp else 0; b=previous[i]; c=previous[i-bpp] if i>=bpp else 0
            delta=(0,a,b,(a+b)//2,paeth(a,b,c))[method]
            row[i]=(row[i]+delta)&255
        for i in range(0,stride,bpp):
            output.extend((row[i],row[i+size],row[i+2*size]))
        previous=row
    return bytes(output)


def thumbnail(timeline,on_preview=None):
    # Gallery thumbnails may be cached across node toggles. ExportFrame renders
    # the actual graded clip and is independent of the current UI selection.
    clip=timeline.GetCurrentVideoItem()
    result=clip.ExportFrame(int(clip.GetDuration()//2),
                            {'outputType':'encodedString','encodedImageFormat':'png','maxDimension':288})
    if not result or not result.get('success'):
        raise RuntimeError('Resolve 보정 프레임 렌더링 실패: '+str(result))
    png=base64.b64decode(result['data'])
    if on_preview:on_preview(png)
    return png_rgb(png)


def difference(a,b):
    if len(a) != len(b):
        raise RuntimeError('검증 중 썸네일 크기가 변경되었습니다.')
    return sum(abs(x-y) for x,y in zip(a,b))/len(a)


def render_samples(clip, frames):
    result=[]
    for frame in frames:
        data=clip.ExportFrame(frame,{'outputType':'encodedString','encodedImageFormat':'png','maxDimension':288})
        if not data or not data.get('success'):
            raise RuntimeError('계조 분석 프레임 렌더링 실패')
        result.append(png_rgb(base64.b64decode(data['data'])))
    return result


def render_skin_samples(clip,frames):
    pngs=[]
    for frame in frames:
        data=clip.ExportFrame(frame,{'outputType':'encodedString','encodedImageFormat':'png','maxDimension':480})
        if not data or not data.get('success'):raise RuntimeError('스킨톤 표본 렌더링 실패')
        pngs.append(base64.b64decode(data['data']))
    return pngs


def align_skin_hue(clip,base_xml,path,processing_level=3):
    config=processing.settings(processing_level)
    frames=sorted({min(int(clip.GetDuration())-1,int(clip.GetDuration()*p)) for p in config['skin_positions']})
    result=dict(status='skipped',target_degrees=skin.TARGET_DEGREES,hue_ui=50.,
                scope='global',sample_frames=frames,warning='',detector='Windows.Media.FaceAnalysis.FaceDetector')
    baseline_pngs=render_skin_samples(clip,frames)
    try:boxes=skin.detect_faces(baseline_pngs)
    except (OSError,ValueError,RuntimeError,TimeoutError) as exc:
        result.update(reason='face_detector_unavailable',warning='얼굴 검출을 사용할 수 없어 스킨톤 Hue 회전을 건너뛰었습니다.')
        return result
    result['face_counts']=[len(b) for b in boxes]
    images=[png_rgb(png) for png in baseline_pngs]
    sizes=[skin.dimensions(png) for png in baseline_pngs]
    masks=[skin.skin_indices(rgb,*size,rects) for rgb,size,rects in zip(images,sizes,boxes)]
    before=skin.measure(images,masks)
    result['measurement_method']='face'
    if before is None and config['body_fallback']:
        masks,before,evidence=skin.body_skin_masks(images,sizes)
        result['body_skin_evidence']=evidence
        result['measurement_method']='body_skin_color_fallback' if before is not None else 'unmeasured'
    if before is None and config['profile_fallback']:
        masks,before,evidence=skin.profile_skin_masks(images,sizes)
        result['profile_skin_evidence']=evidence
        result['measurement_method']='profile_skin_color_fallback' if before is not None else 'unmeasured'
    if before is None:
        result['measurement_method']='unmeasured'
        result['fallback_policy']=dict(body=config['body_fallback'],profile=config['profile_fallback'])
        result.update(reason='insufficient_or_inconsistent_skin' if any(boxes) else 'no_reliable_skin',
                      warning='피부 표본이 부족하거나 색조가 일관되지 않아 Hue 회전을 건너뛰었습니다.' if any(boxes) else '')
        return result
    result['before']=before
    if result['measurement_method']=='body_skin_color_fallback':
        result['warning']='얼굴 대신 몸 피부색 후보로 측정했습니다. 피부·배경 오검출 여부를 검토해 주세요.'
    elif result['measurement_method']=='profile_skin_color_fallback':
        result['warning']='측면·작은 얼굴 등에 해당할 수 있는 피부색 내부 후보로 측정했습니다. 피부·배경 오검출 여부를 검토해 주세요.'
    baseline_cdl=clip.GetCDL(2)
    if abs(before['error_degrees'])<=skin.TOLERANCE_DEGREES:
        result.update(status='aligned',reason='already_within_tolerance',after=before)
        return result
    # Body-color evidence is less certain than facial evidence. In addition to
    # the local Hue guard, bound the combined recovery+Hue against native Auto
    # at the SAME resolution used by the final audit, so two safe deltas cannot
    # accumulate into an unsafe final grade.
    body_reference=reference_samples(clip,frames) if result['measurement_method']!='face' else None
    def apply_hue(value):
        path.write_text(drx.with_node_hue(base_xml,2,value),encoding='utf-8')
        if not clip.GetNodeGraph().ApplyGradeFromDRX(str(path),0):raise RuntimeError('스킨톤 Hue DRX 적용 실패')
    def evaluate(value):
        apply_hue(value)
        # Try black-preserving attenuation first. A small offset is allowed only
        # when the rendered neutral-black lift stays within two 8-bit codes.
        for scale,headroom in config['headroom_trials']:
            values=dict(NodeIndex='2',Slope=' '.join(f'{scale*float(v):.8f}' for v in baseline_cdl['Slope'].split()),
                        Offset=' '.join(f'{scale*float(v)+headroom:.8f}' for v in baseline_cdl['Offset'].split()),
                        Power=baseline_cdl['Power'],Saturation=baseline_cdl['Saturation'])
            if not clip.SetCDL(values):raise RuntimeError('Hue 후 RGB 헤드룸 보정 실패')
            pngs=render_skin_samples(clip,frames)
            if [skin.dimensions(p) for p in pngs]!=sizes:raise RuntimeError('스킨톤 표본 크기가 변경되었습니다.')
            output=[png_rgb(p) for p in pngs]
            quality=metrics.quality(images,output)
            new_clips=sum(quality['new_clipped_channels'])
            allowed=max(24,sum(len(im) for im in images)//6000)
            safe=new_clips<=allowed and not metrics.quality_failures(quality,allowed)
            if safe and body_reference:
                source,auto=body_reference
                combined=metrics.quality(auto,render_samples(clip,frames),source)
                safe=not metrics.quality_failures(combined,metrics.sample_threshold(source))
            if safe:break
        else:
            result.setdefault('rejected_attempts',[]).append(dict(hue_ui=value,reason='gamut_or_black_guard',
                                                                new_clipped_samples=new_clips,quality=quality))
            return None
        measured=skin.measure(output,masks)
        if measured is not None:
            measured.update(new_clipped_channel_samples=new_clips,additional_rgb_headroom=headroom,
                            neutral_gain=scale,quality=quality)
        return measured
    try:
        ui,after,attempts=skin.fit_hue(evaluate,before,**({'max_iterations':config['hue_iterations']} if processing_level!=3 else {}))
        result['attempts']=attempts
        # Preserve recovery exactly when fitting cannot reduce the error by 0.5 degrees.
        if abs(before['error_degrees'])-abs(after['error_degrees'])<.5:
            ui=50.;after=before
        if ui==50.:
            path.write_text(base_xml,encoding='utf-8')
            if not clip.GetNodeGraph().ApplyGradeFromDRX(str(path),0):raise RuntimeError('기존 RGB 계조 보정 복구 실패')
            result.update(reason='no_safe_improvement',after=before,
                          warning='안전한 스킨톤 Hue 개선을 확인하지 못해 RGB 계조 보정만 유지했습니다.')
        else:
            # Reapply the measured best candidate, rather than leaving the last probe.
            confirmed=evaluate(ui)
            if confirmed is None or abs(confirmed['error_degrees'])>abs(before['error_degrees'])-.5:
                raise RuntimeError('최종 스킨톤 Hue 렌더 검증 실패')
            result.update(status='applied',hue_ui=ui,after=confirmed,
                          reason='aligned' if abs(confirmed['error_degrees'])<=skin.TOLERANCE_DEGREES else 'bounded_improvement')
            if result['reason']!='aligned':result['warning']+=' 검정·색역 보호 한도로 스킨톤 기준선 오차가 남습니다. 수동 검토가 필요합니다.'
        return result
    except Exception:
        path.write_text(base_xml,encoding='utf-8')
        if not clip.GetNodeGraph().ApplyGradeFromDRX(str(path),0):raise RuntimeError('스킨톤 오류 후 RGB 계조 보정 복구 실패')
        raise


clipping_masks=metrics.clipping_masks
clipping_counts=metrics.clipping_counts


def reference_samples(clip,frames):
    graph=clip.GetNodeGraph()
    if not graph.SetNodeEnabled(2,False):raise RuntimeError('RGB 보정 우회 실패')
    try:
        auto=render_samples(clip,frames)
        if not graph.SetNodeEnabled(1,False):raise RuntimeError('Auto Balance 우회 실패')
        try:source=render_samples(clip,frames)
        finally:
            if not graph.SetNodeEnabled(1,True):raise RuntimeError('Auto Balance 복구 실패')
    finally:
        if not graph.SetNodeEnabled(2,True):raise RuntimeError('RGB 보정 복구 실패')
    return source,auto


def recover_tones(clip,processing_level=3):
    """Fit bounded, per-channel CDL headroom on node 2 using actual renders.

    Fixed values per cut avoid temporal pumping. This restores over-range
    floating-point values when they survive node 1, not missing source data.
    """
    frames=sorted({min(int(clip.GetDuration())-1,int(clip.GetDuration()*p)) for p in (.1,.25,.5,.75,.9)})
    source,auto=reference_samples(clip,frames)
    masks=clipping_masks(source,auto)
    before=[[len(group) for group in channel] for channel in masks]
    threshold=metrics.sample_threshold(source)
    active=[[n>=threshold for n in channel] for channel in before]
    amounts=[[0.,0.] for _ in range(3)];after=before;images=auto;cdl=None
    best_score=metrics.residual(after,before,active);blocked=set();trials=[]
    def values(proposed):
        return {'NodeIndex':'2','Slope':' '.join(f'{1-lo-hi:.8f}' for lo,hi in proposed),
                'Offset':' '.join(f'{lo:.8f}' for lo,hi in proposed),'Power':'1 1 1','Saturation':'1'}
    for amount in processing.settings(processing_level)['rgb_steps']:
        proposed=[channel.copy() for channel in amounts]
        changed=False
        for channel in range(3):
            if channel in blocked:continue
            for side in range(2):
                if active[channel][side] and after[channel][side]>max(4,before[channel][side]*.1):
                    candidate=min(amount,.16 if side==0 else .40)
                    if candidate>proposed[channel][side]:proposed[channel][side]=candidate;changed=True
        if not changed:break
        candidate_cdl=values(proposed)
        if not clip.SetCDL(candidate_cdl):raise RuntimeError('RGB 계조 복원 노드 보정 실패')
        candidate_images=render_samples(clip,frames)
        quality=metrics.quality(auto,candidate_images,source)
        failed=metrics.quality_failures(quality,threshold)
        trials.append(dict(amount=amount,quality=quality,guard_limited_channels=['RGB'[c] for c in failed]))
        if failed:
            blocked.update(failed)
            for c in failed:proposed[c]=amounts[c].copy()
            candidate_cdl=values(proposed)
            if not clip.SetCDL(candidate_cdl):raise RuntimeError('RGB 품질 보호 복구 실패')
            candidate_images=render_samples(clip,frames)
            if metrics.quality_failures(metrics.quality(auto,candidate_images,source),threshold):
                blocked.update(c for c in range(3) if proposed[c]!=amounts[c])
                continue
        candidate_after=clipping_counts(candidate_images,masks)
        score=metrics.residual(candidate_after,before,active)
        if score<best_score-1e-6:
            amounts=proposed;cdl=candidate_cdl;images=candidate_images;after=candidate_after;best_score=score
    if trials:
        if not clip.SetCDL(cdl or values([[0.,0.]]*3)):raise RuntimeError('최적 RGB 보정 재적용 실패')
    groups=metrics.detail_groups(source,auto,images,masks)
    warning=''
    if any(active[c][s] and after[c][s]>max(4,before[c][s]*.1) for c in range(3) for s in range(2)):
        warning='보정 한도에서 일부 RGB 클리핑이 남습니다. 수동 검토가 필요합니다.'
    if cdl and not any(g['detail_recovered'] for g in groups):
        warning+=' 실제 계조 증가가 확인되지 않았습니다. 후단 보정으로 복원할 수 없는 손실일 수 있습니다.'
    return dict(status='applied' if cdl else 'neutral',sample_frames=frames,
                slope=[1-lo-hi for lo,hi in amounts],offset=[lo for lo,hi in amounts],
                before=before,after=after,groups=groups,cdl=clip.GetCDL(2),warning=warning,
                search_trials=trials,guard_limited_channels=['RGB'[c] for c in sorted(blocked)],
                limits=dict(shadow_offset=.16,highlight_reduction=.40,midtone_channel_delta=20,black_lift=2),
                method='adaptive RGB CDL search; rendered clipping, midtone, black and new-clipping guards; fixed per cut')


def audit_final_color(clip,recovery):
    frames=sorted({min(int(clip.GetDuration())-1,int(clip.GetDuration()*p)) for p in (.1,.25,.5,.75,.9)})
    final=render_samples(clip,frames);source,auto=reference_samples(clip,frames)
    result=metrics.audit(source,auto,final);result['sample_frames']=frames
    result['quality_limited_channels']=['RGB'[c] for c in metrics.quality_failures(result['quality'],result['threshold'])]
    result['fit_warning']=recovery['warning']
    warning=''
    if result['unresolved']:
        warning='최종 출력의 일부 RGB 클리핑이 남습니다. 수동 검토가 필요합니다.'
        if recovery.get('guard_limited_channels'):
            warning+=' 중간톤·검정 또는 새 클리핑 보호 한도로 보정을 제한했습니다.'
    if recovery['status']=='applied' and not any(g['detail_recovered'] for g in result['groups']):
        warning+=' 실제 계조 증가가 확인되지 않았습니다.'
    if result['quality_limited_channels']:
        warning+=' 최종 중간톤·검정 또는 새 클리핑 품질 기준을 벗어난 표본이 있습니다.'
    result['warning']=warning.strip()
    return result


def audit_with_hue_guard(clip,recovery,skin_tone,recovery_xml,working):
    result=audit_final_color(clip,recovery)
    if result['quality_limited_channels']:
        skin_tone['attempted_after']=skin_tone.pop('after',None)
        skin_tone.update(status='skipped',hue_ui=50.,reason='final_quality_guard',
                         warning='최종 5표본 품질 한도로 Hue를 복구하고 RGB 보정만 유지했습니다.')
        working.write_text(recovery_xml,encoding='utf-8')
        if not clip.GetNodeGraph().ApplyGradeFromDRX(str(working),0):raise RuntimeError('최종 품질 보호 후 RGB 보정 복구 실패')
        recovery['cdl']=clip.GetCDL(2)
        recovery['slope']=[float(v) for v in recovery['cdl']['Slope'].split()]
        recovery['offset']=[float(v) for v in recovery['cdl']['Offset'].split()]
        result=audit_final_color(clip,recovery)
        if result['quality_limited_channels']:raise RuntimeError('최종 RGB 품질 기준을 벗어나 DRT 완료 처리를 중단했습니다.')
    return result


def balanced_module():
    spec=importlib.util.spec_from_file_location('resolve_cut_balanced',Path(__file__).with_name('balanced_recovery.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def recover_balanced(clip,processing_level=1):
    frames=sorted({min(int(clip.GetDuration())-1,int(clip.GetDuration()*p)) for p in (.1,.25,.5,.75,.9)})
    graph=clip.GetNodeGraph()
    if not graph.SetNodeEnabled(2,False):raise RuntimeError('버전2 RGB 우회 실패')
    try:
        pngs=[]
        for frame in frames:
            result=clip.ExportFrame(frame,{'outputType':'encodedString','encodedImageFormat':'png','maxDimension':288})
            if not result or not result.get('success'):raise RuntimeError('버전2 기준 프레임 렌더 실패')
            pngs.append(base64.b64decode(result['data']))
        auto=[png_rgb(png) for png in pngs]
        if not graph.SetNodeEnabled(1,False):raise RuntimeError('버전2 Auto Color 우회 실패')
        try:source=render_samples(clip,frames)
        finally:
            if not graph.SetNodeEnabled(1,True):raise RuntimeError('버전2 Auto Color 복구 실패')
    finally:
        if not graph.SetNodeEnabled(2,True):raise RuntimeError('버전2 RGB 활성 복구 실패')
    masks=[[] for _ in auto];reason='no_reliable_face_skin'
    try:
        boxes=skin.detect_faces(pngs)
        masks=[skin.skin_indices(im,*skin.dimensions(png),face) for im,png,face in zip(auto,pngs,boxes)]
    except (OSError,ValueError,RuntimeError,TimeoutError):reason='face_detector_unavailable'
    module=balanced_module();ctx=module.context(source,auto,skin,masks,reason)
    result=module.recover(clip,processing_level,source,auto,lambda:render_samples(clip,frames),metrics,ctx)
    result['sample_frames']=frames
    return result


def audit_balanced_final(clip,recovery,skin_tone,recovery_xml,working,ctx,result):
    module=balanced_module();frames=recovery['sample_frames']
    def check():
        read=clip.GetCDL(2);lo=list(map(float,read['Offset'].split()));sl=list(map(float,read['Slope'].split()))
        return module.color_check(ctx,render_samples(clip,frames),[[l,1-l-s] for l,s in zip(lo,sl)])
    measured=check();attempted=None
    if measured['failures']:
        attempted=measured
        skin_tone['attempted_after']=skin_tone.pop('after',None)
        working.write_text(recovery_xml,encoding='utf-8')
        if not clip.GetNodeGraph().ApplyGradeFromDRX(str(working),0):raise RuntimeError('버전2 최종 색 균형 복구 실패')
        skin_tone.update(status='skipped',hue_ui=50.,reason='balanced_final_color_guard',
                         warning='버전2 최종 색 균형 한도로 Hue를 취소하고 RGB 복원 상태를 유지했습니다.')
        result=audit_final_color(clip,recovery);measured=check()
        if measured['failures'] or result['quality_limited_channels']:raise RuntimeError('버전2 최종 색 균형·RGB 품질 한도를 벗어나 완료를 중단했습니다.')
    recovery['cdl']=clip.GetCDL(2)
    recovery['slope']=list(map(float,recovery['cdl']['Slope'].split()));recovery['offset']=list(map(float,recovery['cdl']['Offset'].split()))
    recovery['final_color_balance']=measured
    if attempted:recovery['rejected_final_color_balance']=attempted
    result['color_balance']=measured
    extra=recovery.get('warning','')
    if extra:result['warning']=' '.join(filter(None,(result['warning'],extra)))
    return result


def apply_nodes(resolve, project, timeline, clips, shots, folder, template, metadata, report, save,processing_level=3,on_progress=None,on_checkpoint=None,recovery_method="current",on_preview=None):
    joint=None
    if recovery_method=='balanced':
        spec=importlib.util.spec_from_file_location('resolve_cut_joint',Path(__file__).with_name('recovery_joint.py'))
        joint=importlib.util.module_from_spec(spec);spec.loader.exec_module(joint)
    count=10 if joint else 9
    labels=list(joint.LABELS if joint else drx.WORKFLOW_LABELS)
    config=processing.settings(processing_level)
    report['processing_settings']=config
    from fractions import Fraction
    for clip in clips:
        capabilities.required(clip,'ApplyAutoColor','TimelineItem.ApplyAutoColor()')
        graph=capabilities.invoke(clip,'GetNodeGraph','TimelineItem.GetNodeGraph()')
        if joint:
            for name in ('SetLUT','GetLUT'):capabilities.required(graph,name,'Graph.'+name+'()')
        for method in ('ApplyGradeFromDRX','GetNumNodes','GetNodeEnabled','SetNodeEnabled','GetToolsInNode'):
            capabilities.required(graph,method,'Graph.'+method+'()')
    if joint:
        capabilities.required(project,'RefreshLUTList','Project.RefreshLUTList()')
        joint.install_curves()
        if not project.RefreshLUTList():raise RuntimeError('버전2 S 곡선 LUT 목록 갱신 실패')
    gallery = project.GetGallery(); previous_album = gallery.GetCurrentStillAlbum()
    album = gallery.CreateGalleryStillAlbum()
    if not album or not gallery.SetAlbumName(album, timeline.GetName()+'_Native') or not gallery.SetCurrentStillAlbum(album):
        raise RuntimeError('Native 보정 검증용 Gallery 앨범 생성 실패')
    folder = Path(folder) / ('native_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    folder.mkdir()
    raw_folder = folder / 'native_work'; raw_folder.mkdir()
    final_folder = folder / 'cut_grades'; final_folder.mkdir()
    report['native_output'] = str(folder)
    report['mode'] = 'resolve_native_auto_10_nodes_joint_recovery' if joint else 'resolve_native_auto_9_nodes_recovery_skin_hue'
    report['layout_method'] = 'native_cleanup_template'
    report['native_cleanup_template_version'] = 'Resolve 21.2 / 2026-12-14'
    report['native_cleanup_executed'] = False
    report['node_labels'] = labels
    report['clip_node_count']=count
    report['resolve_version'] = resolve.GetVersionString()
    def export_still(prefix, destination):
        still = timeline.GrabStill()
        if not still or not album.SetLabel(still,prefix) or not album.ExportStills([still],str(destination),prefix,'png'):
            raise RuntimeError('Resolve 스틸/DRX 내보내기 실패: '+prefix)
        paths = list(destination.glob(prefix+'*.drx'))
        if len(paths) != 1:
            raise RuntimeError('DRX 파일 이름 충돌: '+prefix)
        return paths[0]
    try:
        if on_progress:on_progress(dict(stage='grading',done=0,total=len(shots)))
        for clip, shot in zip(clips,shots):
            if on_checkpoint:
                on_checkpoint(project,timeline)
                if not gallery.SetCurrentStillAlbum(album):raise RuntimeError('재개 후 작업 Gallery 앨범을 선택할 수 없습니다.')
                if not resolve.OpenPage('color'):raise RuntimeError('재개 후 컬러 페이지를 열 수 없습니다.')
            index = shot['index']; prefix = f'cut_{index:03d}'
            assert timeline.SetCurrentTimecode(frame_timecode(clip.GetStart()+(clip.GetDuration()//2), Fraction(metadata['fps'])))
            if timeline.GetCurrentVideoItem().GetUniqueId() != clip.GetUniqueId():
                raise RuntimeError('현재 컬러 페이지 컷 불일치')
            if not clip.GetNodeGraph().ApplyGradeFromDRX(str(template),0):
                raise RuntimeError('중립 노드 임포트 실패')
            if not capabilities.invoke(clip,'ApplyAutoColor','TimelineItem.ApplyAutoColor()'):
                raise RuntimeError(f'컷 {index}: Resolve 자체 Auto Color 실패: TimelineItem.ApplyAutoColor()')
            native_path = export_still(prefix+'_auto_source',raw_folder)
            preview_png={}
            actual_auto = thumbnail(timeline,lambda png:preview_png.update(auto=png)) if on_preview else thumbnail(timeline)
            if on_preview:on_preview(preview_png['auto'],dict(cut=index,frame=int(clip.GetDuration()//2),stage='auto'))
            native_xml = native_path.read_text(encoding='utf-8')
            original_nodes = drx.nodes(drx.load(native_xml))
            payloads = [drx.auto_data(n) for n in original_nodes if drx.auto_data(n)]
            if len(payloads) != 1:
                raise RuntimeError('Resolve 자체 Auto Color 보정 데이터가 없습니다.')
            working = raw_folder / (prefix+'_working.drx')
            working.write_text((joint.compose(native_xml) if joint else drx.compose_workflow(native_xml)),encoding='utf-8')
            if not clip.GetNodeGraph().ApplyGradeFromDRX(str(working),0):
                raise RuntimeError(f'{count}노드 작업 구조 DRX 임포트 실패')
            final_image=thumbnail(timeline)
            preservation_error = difference(actual_auto,final_image)
            if preservation_error > .25:
                raise RuntimeError(f'컷 {index}: 원본 Auto Color 출력 보존 검증 실패 ({preservation_error})')
            graph=clip.GetNodeGraph()
            if graph.GetNumNodes()!=count or not all(graph.GetNodeEnabled(i) for i in range(1,count+1)):
                raise RuntimeError('노드 수/활성화 검증 실패')
            neutral_readback=[]
            for node in range(3,count+1):
                values=clip.GetCDL(node)
                for key,expected in [('Slope',1.),('Offset',0.),('Power',1.)]:
                    if any(abs(float(x)-expected)>1e-6 for x in values[key].split()):
                        raise RuntimeError(f'{node}번 노드의 기본 보정값이 변경되었습니다.')
                if abs(float(values['Saturation'])-1.)>1e-6 or graph.GetToolsInNode(node):
                    raise RuntimeError(f'{node}번 노드는 보정 없는 기본 상태여야 합니다.')
                if not joint or node>=4:neutral_readback.append(values)
                graph.SetNodeEnabled(node,False)
            only_auto=thumbnail(timeline)
            neutral_error=difference(final_image,only_auto)
            for node in range(3,count+1):
                graph.SetNodeEnabled(node,True)
            if neutral_error>.25:
                raise RuntimeError(f'초기 중립 노드 3~{count}번이 영상에 보정을 적용하고 있습니다.')
            graph.SetNodeEnabled(1,False); no_auto=thumbnail(timeline); graph.SetNodeEnabled(1,True)
            if joint:
                from types import SimpleNamespace
                helpers=SimpleNamespace(drx=drx,metrics=metrics,skin=skin,processing=processing,png_rgb=png_rgb,render_samples=render_samples)
                if on_preview:
                    def joint_preview(png,values):
                        if values.get('stage')=='final':preview_png.update(final=png,final_meta=dict(values))
                        on_preview(png,dict(values,cut=index))
                    helpers.on_preview=joint_preview
                recovery,skin_tone,final_color=joint.optimize(clip,working.read_text(encoding='utf-8'),raw_folder/(prefix+'_joint'),helpers,processing_level)
                for key in ('raw_original','raw_auto100','raw_final'):recovery.pop(key,None)
                export_still(prefix+'_recovery',raw_folder)
            else:
                recovery=recover_tones(clip,processing_level)
                balance_context=recovery.pop('_context',None)
                recovery_path=export_still(prefix+'_recovery',raw_folder)
                recovery_xml=recovery_path.read_text(encoding='utf-8')
                skin_tone=align_skin_hue(clip,recovery_xml,working,processing_level)
                recovery['pre_skin_hue_cdl']=recovery['cdl']
                recovery['cdl']=clip.GetCDL(2)
                recovery['slope']=[float(v) for v in recovery['cdl']['Slope'].split()]
                recovery['offset']=[float(v) for v in recovery['cdl']['Offset'].split()]
                recovery['clipping_measurement_stage']='before_skin_hue; final new clipping is in skin_tone.after'
                final_color=audit_with_hue_guard(clip,recovery,skin_tone,recovery_xml,working)
                if balance_context is not None:
                    final_color=audit_balanced_final(clip,recovery,skin_tone,recovery_xml,working,balance_context,final_color)
            recovery['fit_before']=recovery['before'];recovery['fit_after']=recovery['after']
            recovery['fit_groups']=recovery['groups'];recovery['groups']=final_color['groups']
            recovery['before']=final_color['before'];recovery['after']=final_color['after']
            recovery['warning']=final_color['warning'];recovery['clipping_measurement_stage']=final_color['stage']
            final_image=thumbnail(timeline,lambda png:preview_png.update(final=png)) if on_preview and not joint else thumbnail(timeline)
            final_path=export_still(prefix,final_folder)
            readback=drx.inspect(final_path.read_text(encoding='utf-8'))
            if len(readback)!=count or readback[0]['auto_payload']!=payloads[0].hex() or any(n['auto_payload'] for n in readback[1:]):
                raise RuntimeError('Native Auto Color가 1번 노드에 보존되지 않았습니다.')
            if any(n['temperature'] != 0 for n in readback) or [n['label'] for n in readback] != labels:
                raise RuntimeError('노드 이름 또는 기본 Temperature 검증 실패')
            if abs(readback[1]['hue_ui']-skin_tone['hue_ui'])>.001 or any(abs(n['hue_ui']-50)>.001 for n in readback[:1]+readback[2:]):
                raise RuntimeError('2번 노드 스킨톤 Hue 읽기 검증 실패')
            if joint:
                if abs(joint.auto_strength(final_path.read_text(encoding='utf-8'))-recovery['auto_strength'])>1e-6:raise RuntimeError('버전2 Auto Balance 강도 읽기 검증 실패')
                if recovery['tone_curve']['amount'] and not clip.GetNodeGraph().GetLUT(3):raise RuntimeError('버전2 명암비 S 곡선 읽기 검증 실패')
                for node in range(4,11):
                    if clip.GetNodeGraph().GetToolsInNode(node):raise RuntimeError('버전2 작업 노드의 중립 상태 검증 실패')
            connections=drx.serial_connections(final_path.read_text(encoding='utf-8'))
            if sorted(connections)!=[(i,i+1) for i in range(1,count)]:
                raise RuntimeError(f'{count}노드 직렬 연결 검증 실패')
            layout=drx.layout_info(final_path.read_text(encoding='utf-8'))
            if layout['positions']!=(joint.layout() if joint else drx.cleanup_positions()) or layout['input_node']!=1 or layout['output_node']!=count:
                raise RuntimeError(f'입력 → 1~{count}번 → 출력의 정렬 검증 실패')
            warning=' '.join(w for w in (shot.get('cut_warning',''),recovery['warning'],skin_tone['warning']) if w)
            entry=dict(index=index,status='applied',temperature=0.,warning=warning,recovery=recovery,skin_tone=skin_tone,
                       final_color=final_color,
                       cut_warning=shot.get('cut_warning',''),
                       native_auto_sha256=hashlib.sha256(payloads[0]).hexdigest(),
                       auto_preservation_pixel_error=preservation_error,
                       auto_node_pixel_delta=difference(actual_auto,no_auto),
                       final_grade_pixel_delta=difference(final_image,no_auto),
                       neutral_nodes_pixel_error=neutral_error,neutral_nodes_cdl=neutral_readback,
                       connections=connections,layout=layout,drx=str(final_path),readback=readback)
            entry['auto_color_api_verified']=True
            entry['recovery_method']=recovery_method
            report['clips'].append(entry);save()
            if on_preview and not joint:
                on_preview(preview_png['final'],dict(cut=index,frame=int(clip.GetDuration()//2),source_rgb=no_auto,stage='cut_complete'))
            elif on_preview and preview_png.get('final'):
                on_preview(preview_png['final'],dict(preview_png['final_meta'],cut=index,stage='cut_complete'))
            if on_progress:on_progress(dict(stage='grading',done=len(report['clips']),total=len(shots)))
            print(f'Auto Balance + 계조·색 균형 · {count}노드: {index}/{len(shots)}',flush=True)
            if warning:print(f"컷 {index}: {warning}",flush=True)
        report['skin_coverage']={method:[c['index'] for c in report['clips']
            if c['skin_tone'].get('measurement_method','unmeasured')==method]
            for method in ('face','body_skin_color_fallback','profile_skin_color_fallback','unmeasured')}
        report['api_validation']=dict(policy='runtime_api',version_gate=False,
                                      auto_color_verified_clips=len(report['clips']))
        save()
    finally:
        gallery.SetCurrentStillAlbum(previous_album)

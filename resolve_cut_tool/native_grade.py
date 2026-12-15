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


def thumbnail(timeline):
    # Gallery thumbnails may be cached across node toggles. ExportFrame renders
    # the actual graded clip and is independent of the current UI selection.
    clip=timeline.GetCurrentVideoItem()
    result=clip.ExportFrame(int(clip.GetDuration()//2),
                            {'outputType':'encodedString','encodedImageFormat':'png','maxDimension':288})
    if not result or not result.get('success'):
        raise RuntimeError('Resolve 보정 프레임 렌더링 실패: '+str(result))
    return png_rgb(base64.b64decode(result['data']))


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


def align_skin_hue(clip,base_xml,path):
    frames=sorted({min(int(clip.GetDuration())-1,int(clip.GetDuration()*p)) for p in (.25,.5,.75)})
    result=dict(status='skipped',target_degrees=skin.TARGET_DEGREES,hue_ui=50.,
                scope='global',sample_frames=frames,warning='',detector='Windows.Media.FaceAnalysis.FaceDetector')
    baseline_pngs=render_skin_samples(clip,frames)
    try:boxes=skin.detect_faces(baseline_pngs)
    except (OSError,ValueError,RuntimeError,TimeoutError) as exc:
        result.update(reason='face_detector_unavailable',warning='얼굴 검출을 사용할 수 없어 스킨톤 Hue 회전을 건너뛰었습니다.')
        return result
    result['face_counts']=[len(b) for b in boxes]
    if not any(boxes):result['reason']='no_face';return result
    images=[png_rgb(png) for png in baseline_pngs]
    sizes=[skin.dimensions(png) for png in baseline_pngs]
    masks=[skin.skin_indices(rgb,*size,rects) for rgb,size,rects in zip(images,sizes,boxes)]
    before=skin.measure(images,masks)
    if before is None:
        result.update(reason='insufficient_or_inconsistent_skin',warning='피부 표본이 부족하거나 색조가 일관되지 않아 Hue 회전을 건너뛰었습니다.')
        return result
    result['before']=before
    baseline_cdl=clip.GetCDL(2)
    if abs(before['error_degrees'])<=skin.TOLERANCE_DEGREES:
        result.update(status='aligned',reason='already_within_tolerance',after=before)
        return result
    def apply_hue(value):
        path.write_text(drx.with_node_hue(base_xml,2,value),encoding='utf-8')
        if not clip.GetNodeGraph().ApplyGradeFromDRX(str(path),0):raise RuntimeError('스킨톤 Hue DRX 적용 실패')
    def evaluate(value):
        apply_hue(value)
        # Keep node 2's existing RGB recovery and add only neutral headroom if
        # native Hue creates new clipping. Equal channel scaling/offset avoids
        # introducing another skin color cast or a saturation adjustment.
        for headroom in (0.,.005,.01,.02,.04):
            if headroom:
                scale=1-2*headroom
                values=dict(NodeIndex='2',Slope=' '.join(f'{scale*float(v):.8f}' for v in baseline_cdl['Slope'].split()),
                            Offset=' '.join(f'{scale*float(v)+headroom:.8f}' for v in baseline_cdl['Offset'].split()),
                            Power=baseline_cdl['Power'],Saturation=baseline_cdl['Saturation'])
                if not clip.SetCDL(values):raise RuntimeError('Hue 후 RGB 헤드룸 보정 실패')
            pngs=render_skin_samples(clip,frames)
            if [skin.dimensions(p) for p in pngs]!=sizes:raise RuntimeError('스킨톤 표본 크기가 변경되었습니다.')
            output=[png_rgb(p) for p in pngs]
            new_clips=skin.introduced_clipping(images,output)
            if new_clips<=max(24,sum(len(im) for im in images)//6000):break
        else:
            result.setdefault('rejected_attempts',[]).append(dict(hue_ui=value,reason='new_clipping',samples=new_clips))
            return None
        measured=skin.measure(output,masks)
        if measured is not None:
            measured.update(new_clipped_channel_samples=new_clips,additional_rgb_headroom=headroom)
        return measured
    try:
        ui,after,attempts=skin.fit_hue(evaluate,before)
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
            if result['reason']!='aligned':result['warning']='안전한 Hue 회전 범위에서 스킨톤 기준선 오차가 남습니다. 수동 검토가 필요합니다.'
        return result
    except Exception:
        path.write_text(base_xml,encoding='utf-8')
        if not clip.GetNodeGraph().ApplyGradeFromDRX(str(path),0):raise RuntimeError('스킨톤 오류 후 RGB 계조 보정 복구 실패')
        raise


def clipping_masks(source, auto):
    """Track only newly clipped RGB samples; source black/white is excluded.

    The 8-code-value margin avoids treating letterbox bars, source clipping,
    and near-boundary quantization as recoverable scene detail.
    """
    masks=[[[],[]] for _ in range(3)]
    for frame,(original,graded) in enumerate(zip(source,auto)):
        if len(original)!=len(graded):
            raise RuntimeError('계조 비교 프레임 크기 불일치')
        for i,(before,after) in enumerate(zip(original,graded)):
            if 8<=before<=247:
                if after<=1:masks[i%3][0].append((frame,i))
                elif after>=254:masks[i%3][1].append((frame,i))
    return masks


def clipping_counts(images,masks):
    return [[sum(images[f][i]<=1 if side==0 else images[f][i]>=254 for f,i in group)
             for side,group in enumerate(channel)] for channel in masks]


def recover_tones(clip):
    """Fit bounded, per-channel CDL headroom on node 2 using actual renders.

    Fixed values per cut avoid temporal pumping. This restores over-range
    floating-point values when they survive node 1, not missing source data.
    """
    graph=clip.GetNodeGraph()
    frames=sorted({min(int(clip.GetDuration())-1,int(clip.GetDuration()*p)) for p in (.25,.5,.75)})
    graph.SetNodeEnabled(2,False)
    try:
        auto=render_samples(clip,frames)
        if not graph.SetNodeEnabled(1,False):raise RuntimeError('Auto Balance 우회 실패')
        try:source=render_samples(clip,frames)
        finally:graph.SetNodeEnabled(1,True)
    finally:graph.SetNodeEnabled(2,True)
    masks=clipping_masks(source,auto)
    before=[[len(group) for group in channel] for channel in masks]
    threshold=max(24,sum(len(im) for im in source)//3//1000)
    active=[[n>=threshold for n in channel] for channel in before]
    amounts=[[0.,0.] for _ in range(3)];after=before;images=auto;cdl=None
    for amount in (.005,.01,.02,.04,.08,.12,.16):
        changed=False
        for channel in range(3):
            for side in range(2):
                if active[channel][side] and after[channel][side]>max(4,before[channel][side]*.1):
                    amounts[channel][side]=amount;changed=True
        if not changed:break
        cdl={'NodeIndex':'2','Slope':' '.join(f'{1-lo-hi:.8f}' for lo,hi in amounts),
             'Offset':' '.join(f'{lo:.8f}' for lo,hi in amounts),'Power':'1 1 1','Saturation':'1'}
        if not clip.SetCDL(cdl):raise RuntimeError('RGB 계조 복원 노드 보정 실패')
        images=render_samples(clip,frames);after=clipping_counts(images,masks)
    groups=[]
    for channel in range(3):
        for side in range(2):
            pairs=masks[channel][side]
            # Check detail within exact same auto output code (not merely a
            # lifted black/gray patch); recovered variation must be >=3 codes.
            detail=False
            for code in ((0,1) if side==0 else (254,255)):
                ids=[(f,i) for f,i in pairs if auto[f][i]==code]
                if len(ids)<8:continue
                src=[source[f][i] for f,i in ids];out=[images[f][i] for f,i in ids]
                if max(src)-min(src)>=4 and max(out)-min(out)>=3:detail=True
            groups.append(dict(channel='RGB'[channel],region=('shadows','highlights')[side],
                               before=before[channel][side],after=after[channel][side],detail_recovered=detail))
    warning=''
    if any(active[c][s] and after[c][s]>max(4,before[c][s]*.1) for c in range(3) for s in range(2)):
        warning='보정 한도에서 일부 RGB 클리핑이 남습니다. 수동 검토가 필요합니다.'
    if cdl and not any(g['detail_recovered'] for g in groups):
        warning+=' 실제 계조 증가가 확인되지 않았습니다. 후단 보정으로 복원할 수 없는 손실일 수 있습니다.'
    return dict(status='applied' if cdl else 'neutral',sample_frames=frames,
                slope=[1-lo-hi for lo,hi in amounts],offset=[lo for lo,hi in amounts],
                before=before,after=after,groups=groups,cdl=clip.GetCDL(2),warning=warning,
                method='bounded RGB CDL headroom; three rendered samples; fixed values per cut')


def apply_nodes(resolve, project, timeline, clips, shots, folder, template, metadata, report, save):
    from fractions import Fraction
    version = resolve.GetVersion()
    if tuple(version[:2]) < (21,2):
        raise RuntimeError('Resolve 자체 Auto Color 자동화에는 Resolve 21.2 이상이 필요합니다.')
    gallery = project.GetGallery(); previous_album = gallery.GetCurrentStillAlbum()
    album = gallery.CreateGalleryStillAlbum()
    if not album or not gallery.SetAlbumName(album, timeline.GetName()+'_Native') or not gallery.SetCurrentStillAlbum(album):
        raise RuntimeError('Native 보정 검증용 Gallery 앨범 생성 실패')
    folder = Path(folder) / ('native_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    folder.mkdir()
    raw_folder = folder / 'native_work'; raw_folder.mkdir()
    final_folder = folder / 'cut_grades'; final_folder.mkdir()
    report['native_output'] = str(folder)
    report['mode'] = 'resolve_native_auto_9_nodes_recovery_skin_hue'
    report['layout_method'] = 'native_cleanup_template'
    report['native_cleanup_template_version'] = 'Resolve 21.2 / 2026-12-14'
    report['native_cleanup_executed'] = False
    report['node_labels'] = list(drx.WORKFLOW_LABELS)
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
        for clip, shot in zip(clips,shots):
            index = shot['index']; prefix = f'cut_{index:03d}'
            assert timeline.SetCurrentTimecode(frame_timecode(clip.GetStart()+(clip.GetDuration()//2), Fraction(metadata['fps'])))
            if timeline.GetCurrentVideoItem().GetUniqueId() != clip.GetUniqueId():
                raise RuntimeError('현재 컬러 페이지 컷 불일치')
            if not clip.GetNodeGraph().ApplyGradeFromDRX(str(template),0):
                raise RuntimeError('중립 노드 임포트 실패')
            if not clip.ApplyAutoColor():
                raise RuntimeError(f'컷 {index}: Resolve 자체 Auto Color 실패')
            native_path = export_still(prefix+'_auto_source',raw_folder)
            actual_auto = thumbnail(timeline)
            native_xml = native_path.read_text(encoding='utf-8')
            original_nodes = drx.nodes(drx.load(native_xml))
            payloads = [drx.auto_data(n) for n in original_nodes if drx.auto_data(n)]
            if len(payloads) != 1:
                raise RuntimeError('Resolve 자체 Auto Color 보정 데이터가 없습니다.')
            working = raw_folder / (prefix+'_working.drx')
            working.write_text(drx.compose_workflow(native_xml),encoding='utf-8')
            if not clip.GetNodeGraph().ApplyGradeFromDRX(str(working),0):
                raise RuntimeError('9노드 작업 구조 DRX 임포트 실패')
            final_image=thumbnail(timeline)
            preservation_error = difference(actual_auto,final_image)
            if preservation_error > .25:
                raise RuntimeError(f'컷 {index}: 원본 Auto Color 출력 보존 검증 실패 ({preservation_error})')
            graph=clip.GetNodeGraph()
            if graph.GetNumNodes()!=9 or not all(graph.GetNodeEnabled(i) for i in range(1,10)):
                raise RuntimeError('노드 수/활성화 검증 실패')
            neutral_readback=[]
            for node in range(3,10):
                values=clip.GetCDL(node)
                for key,expected in [('Slope',1.),('Offset',0.),('Power',1.)]:
                    if any(abs(float(x)-expected)>1e-6 for x in values[key].split()):
                        raise RuntimeError(f'{node}번 노드의 기본 보정값이 변경되었습니다.')
                if abs(float(values['Saturation'])-1.)>1e-6 or graph.GetToolsInNode(node):
                    raise RuntimeError(f'{node}번 노드는 보정 없는 기본 상태여야 합니다.')
                neutral_readback.append(values)
                graph.SetNodeEnabled(node,False)
            only_auto=thumbnail(timeline)
            neutral_error=difference(final_image,only_auto)
            for node in range(3,10):
                graph.SetNodeEnabled(node,True)
            if neutral_error>.25:
                raise RuntimeError('3~9번 노드가 영상에 보정을 적용하고 있습니다.')
            graph.SetNodeEnabled(1,False); no_auto=thumbnail(timeline); graph.SetNodeEnabled(1,True)
            recovery=recover_tones(clip)
            recovery_path=export_still(prefix+'_recovery',raw_folder)
            recovery_xml=recovery_path.read_text(encoding='utf-8')
            skin_tone=align_skin_hue(clip,recovery_xml,working)
            recovery['pre_skin_hue_cdl']=recovery['cdl']
            recovery['cdl']=clip.GetCDL(2)
            recovery['slope']=[float(v) for v in recovery['cdl']['Slope'].split()]
            recovery['offset']=[float(v) for v in recovery['cdl']['Offset'].split()]
            recovery['clipping_measurement_stage']='before_skin_hue; final new clipping is in skin_tone.after'
            final_image=thumbnail(timeline)
            final_path=export_still(prefix,final_folder)
            readback=drx.inspect(final_path.read_text(encoding='utf-8'))
            if len(readback)!=9 or readback[0]['auto_payload']!=payloads[0].hex() or any(n['auto_payload'] for n in readback[1:]):
                raise RuntimeError('Native Auto Color가 1번 노드에 보존되지 않았습니다.')
            if any(n['temperature'] != 0 for n in readback) or [n['label'] for n in readback] != list(drx.WORKFLOW_LABELS):
                raise RuntimeError('노드 이름 또는 기본 Temperature 검증 실패')
            if abs(readback[1]['hue_ui']-skin_tone['hue_ui'])>.001 or any(abs(n['hue_ui']-50)>.001 for n in readback[:1]+readback[2:]):
                raise RuntimeError('2번 노드 스킨톤 Hue 읽기 검증 실패')
            connections=drx.serial_connections(final_path.read_text(encoding='utf-8'))
            if sorted(connections)!=[(i,i+1) for i in range(1,9)]:
                raise RuntimeError('9노드 직렬 연결 검증 실패')
            layout=drx.layout_info(final_path.read_text(encoding='utf-8'))
            if layout['positions']!=drx.cleanup_positions() or layout['input_node']!=1 or layout['output_node']!=9:
                raise RuntimeError('입력 → 1~9번 → 출력의 정렬 검증 실패')
            warning=' '.join(w for w in (shot.get('cut_warning',''),recovery['warning'],skin_tone['warning']) if w)
            entry=dict(index=index,status='applied',temperature=0.,warning=warning,recovery=recovery,skin_tone=skin_tone,
                       cut_warning=shot.get('cut_warning',''),
                       native_auto_sha256=hashlib.sha256(payloads[0]).hexdigest(),
                       auto_preservation_pixel_error=preservation_error,
                       auto_node_pixel_delta=difference(final_image,no_auto),
                       neutral_nodes_pixel_error=neutral_error,neutral_nodes_cdl=neutral_readback,
                       connections=connections,layout=layout,drx=str(final_path),readback=readback)
            report['clips'].append(entry);save()
            print(f'Auto Balance + RGB 계조 복원·스킨톤 Hue + 중립 7노드: {index}/{len(shots)}',flush=True)
            if warning:print(f"컷 {index}: {warning}",flush=True)
    finally:
        gallery.SetCurrentStillAlbum(previous_album)

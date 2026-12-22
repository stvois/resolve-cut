from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from datetime import datetime
from fractions import Fraction
from pathlib import Path
import xml.etree.ElementTree as ET

ASSET_ROOT = Path(__file__).resolve().parent.parent
ROOT = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else ASSET_ROOT
if (ROOT / '.color_tool_deps').exists():
    sys.path.insert(0, str(ROOT / '.color_tool_deps'))
import numpy as np
from .processing import require_level


def program(name):
    if getattr(sys, 'frozen', False):
        bundled = ASSET_ROOT / 'bin' / (name + '.exe')
        if bundled.is_file():
            return str(bundled)
    found = shutil.which(name)
    if found:
        return found
    for folder in (ROOT / 'bin', ROOT / '_video_upscaler_tools', ROOT / 'build/compressor-assets'):
        if folder.exists():
            found = next(folder.rglob(name + '.exe'), None)
            if found:
                return str(found)
    raise RuntimeError(f'{name}.exe가 필요합니다. bin 폴더 또는 PATH에 설치하세요.')


def run(args):
    p = subprocess.run(args, capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if p.returncode:
        raise RuntimeError(p.stderr.decode('utf-8', 'replace')[-4000:])
    return p.stdout.decode('utf-8', 'replace')


def probe(source):
    data = json.loads(run([program('ffprobe'), '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(source)]))
    streams = [s for s in data['streams'] if s['codec_type'] == 'video' and not s.get('disposition', {}).get('attached_pic')]
    if len(streams) != 1:
        raise ValueError('첫 버전은 비디오 스트림 1개인 파일을 지원합니다.')
    v = streams[0]
    fps = Fraction(v['r_frame_rate'])
    if fps not in [Fraction(n) for n in (24, 25, 30, 48, 50, 60)] + [Fraction(n, 1001) for n in (24000, 30000, 60000)]:
        raise ValueError(f'지원하지 않는 프레임레이트: {fps}')
    if v.get('color_transfer') in ('smpte2084', 'arib-std-b67'):
        raise ValueError('HDR은 첫 버전 보정 대상이 아닙니다. SDR Rec.709로 변환하세요.')
    if v.get('field_order', 'unknown') not in ('progressive', 'unknown'):
        raise ValueError('인터레이스 영상은 먼저 디인터레이스하세요.')
    if int(v.get('tags', {}).get('rotate', 0)) or any(int(x.get('rotation', 0)) for x in v.get('side_data_list', [])):
        raise ValueError('회전 메타데이터가 있는 영상은 먼저 회전을 영상에 적용하세요.')
    if v.get('sample_aspect_ratio', '1:1') not in ('1:1', 'N/A'):
        raise ValueError('첫 버전은 정사각형 픽셀 영상만 지원합니다.')
    # Inspect actual presentation timestamps, rather than trusting avg_frame_rate.
    raw = run([program('ffprobe'), '-v', 'error', '-select_streams', str(v['index']),
               '-show_entries', 'frame=best_effort_timestamp_time', '-of', 'csv=p=0', str(source)])
    times = []
    for line in raw.splitlines():
        try:
            times.append(float(line.split(',')[0]))
        except ValueError:
            continue
    if not times:
        raise ValueError('프레임 타임스탬프를 읽을 수 없습니다.')
    ticks = np.asarray(times) - times[0]
    if np.max(np.abs(ticks * float(fps) - np.arange(len(times)))) > .12:
        raise ValueError('가변 프레임레이트(VFR)/타임스탬프 불연속 감지. CFR로 변환 후 사용하세요.')
    audio = [s for s in data['streams'] if s['codec_type'] == 'audio']
    # Audio with a separate start offset needs resampling/conforming, not a silent sync guess.
    if len(audio) > 1:
        raise ValueError('첫 버전은 오디오 스트림 최대 1개를 지원합니다.')
    if audio and abs(float(audio[0].get('start_time', times[0])) - times[0]) > .5 / float(fps):
        raise ValueError('영상/오디오 시작 오프셋이 다릅니다. 먼저 동기화된 중간 파일로 변환하세요.')
    return dict(source=str(source), fps=str(fps), frames=len(times), width=v['width'], height=v['height'],
                first_pts=times[0], audio_channels=audio[0]['channels'] if audio else 0,
                sample_rate=int(audio[0].get('sample_rate', 48000)) if audio else 48000,
                color_space=v.get('color_space', 'unknown'), color_transfer=v.get('color_transfer', 'unknown'))


def parse_threshold(value):
    if value is None or str(value).strip().lower()=='auto':return None
    number=float(value)
    if not 0<number<1:raise ValueError('임계값은 auto 또는 0~1 사이 숫자여야 합니다.')
    return number


def detect(source, meta, threshold=None, minimum=12, report=None):
    threshold=parse_threshold(threshold)
    if minimum < 1:
        raise ValueError('감지 임계값은 0~1 사이, 최소 컷 길이는 1프레임 이상이어야 합니다.')
    from .cut_detection import scan_video
    if threshold is None:
        ranges,diagnostics=scan_video(program('ffmpeg'),source,meta,minimum)
        if report is not None:report.update(diagnostics,requested_threshold='auto')
        return ranges
    # showinfo timestamps are relative to the first decoded frame without -copyts.
    p = subprocess.run([program('ffmpeg'), '-hide_banner', '-nostdin', '-i', str(source), '-map', '0:v:0',
                        '-vf', f"select='gt(scene,{threshold})',showinfo", '-an', '-fps_mode', 'vfr',
                        '-f', 'null', '-'], capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    log = p.stderr.decode('utf-8', 'replace')
    if p.returncode:
        raise RuntimeError(log[-4000:])
    candidates = sorted(set(round(float(t) * float(Fraction(meta['fps'])))
                            for t in re.findall(r'\bpts_time:([\d.eE+\-]+)', log)))
    ranges,diagnostics=scan_video(program('ffmpeg'),source,meta,minimum,candidates)
    if report is not None:report.update(diagnostics,requested_threshold=threshold)
    return ranges


def correction(pixels, strength=.65):
    """Display-referred SDR estimates, never a camera illuminant/Kelvin measurement."""
    p = np.asarray(pixels, dtype=np.float64).reshape(-1, 3) / 255.
    luma = p @ np.array([.2126, .7152, .0722])
    low, high = np.percentile(luma, [2, 98])
    span = max(high - low, .1)
    slope = float(np.clip(.90 / span, .85, 1.25))
    offset = float(np.clip(.03 - low * slope, -.06, .06))
    slope = 1 + strength * (slope - 1)
    offset *= strength
    balanced = np.clip(p * slope + offset, 0, 1)
    bmax, bmin = balanced.max(axis=1), balanced.min(axis=1)
    mask = (bmax > .15) & (bmax < .92) & ((bmax-bmin) / np.maximum(bmax, .001) < .18)
    fraction = float(mask.mean())
    warning = ''
    gains = np.ones(3)
    if fraction >= .025:
        neutral = np.median(balanced[mask], axis=0)
        # Conservative neutral-channel equalization, retaining part of the lighting mood.
        gains = np.clip(np.mean(neutral) / np.maximum(neutral, .01), .90, 1.10)
        gains = 1 + strength * (gains - 1)
    else:
        warning = '중립색 근거 부족: 화이트밸런스를 유지했습니다. 수동 검토 필요.'
    return dict(auto=dict(slope=[slope]*3, offset=[offset]*3, power=[1.]*3, saturation=1.),
                white_balance=dict(slope=gains.tolist(), offset=[0.]*3, power=[1.]*3, saturation=1.),
                neutral_fraction=fraction, warning=warning)


def analyze(source, ranges, strength=.65):
    samples = {}
    for i, (start, end) in enumerate(ranges):
        for frac in (.25, .5, .75):
            n = min(end-1, start + int((end-start) * frac))
            samples.setdefault(n, []).append(i)
    # FFmpeg's expression parser has a recursion limit. A long left-associated
    # sum fails even for ~40 shots; balance the tree to keep depth logarithmic.
    def selection(numbers):
        if len(numbers) == 1:
            return f'eq(n,{numbers[0]})'
        middle = len(numbers)//2
        return '(' + selection(numbers[:middle]) + '+' + selection(numbers[middle:]) + ')'
    if not samples:
        raise ValueError('분석할 컷이 없습니다.')
    expression = selection(sorted(samples))
    args = [program('ffmpeg'), '-v', 'error', '-nostdin', '-noautorotate', '-i', str(source), '-map', '0:v:0',
            '-vf', f"select='{expression}',scale=160:90", '-an', '-fps_mode', 'vfr', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-']
    import tempfile
    collected = [[] for _ in ranges]
    with tempfile.TemporaryFile() as errors:
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=errors,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            for n in sorted(samples):
                frame = p.stdout.read(160*90*3)
                if len(frame) != 160*90*3:
                    p.wait()
                    errors.seek(0)
                    detail = errors.read().decode('utf-8', 'replace')[-4000:]
                    raise RuntimeError('대표 프레임 디코딩이 중간에 종료되었습니다. ' + detail)
                values = np.frombuffer(frame, dtype=np.uint8).reshape(-1, 3).copy()
                for i in set(samples[n]):
                    collected[i].append(values)
            # Ensure decoder exits normally; never leave a pipe producer blocked.
            rest = p.stdout.read()
            if p.wait() or rest:
                errors.seek(0)
                raise RuntimeError(errors.read().decode('utf-8', 'replace')[-4000:] or '대표 프레임 개수 불일치')
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdout.close()
    return [dict(index=i+1, start=a, end=b, **correction(np.concatenate(collected[i]), strength))
            for i, (a, b) in enumerate(ranges)]


def elem(parent, name, value=None, **attrs):
    e = ET.SubElement(parent, name, attrs)
    if value is not None:
        e.text = str(value)
    return e


def rate(parent, fps):
    r = elem(parent, 'rate')
    elem(r, 'timebase', round(float(Fraction(fps))))
    elem(r, 'ntsc', 'TRUE' if Fraction(fps).denominator == 1001 else 'FALSE')


def write_xml(meta, shots, path, name):
    root = ET.Element('xmeml', version='5')
    seq = elem(root, 'sequence', id='sequence-1')
    elem(seq, 'name', name)
    elem(seq, 'duration', meta['frames'])
    rate(seq, meta['fps'])
    tc = elem(seq, 'timecode'); rate(tc, meta['fps'])
    elem(tc, 'string', '00:00:00:00'); elem(tc, 'frame', 0); elem(tc, 'displayformat', 'NDF')
    media = elem(seq, 'media'); video = elem(media, 'video')
    fmt = elem(elem(video, 'format'), 'samplecharacteristics')
    rate(fmt, meta['fps'])
    for k, v in [('width', meta['width']), ('height', meta['height']), ('anamorphic', 'FALSE'),
                 ('pixelaspectratio', 'square'), ('fielddominance', 'none')]:
        elem(fmt, k, v)
    tracks = [('video', 1, elem(video, 'track'))]
    if meta['audio_channels']:
        audio = elem(media, 'audio')
        for ch in range(1, meta['audio_channels']+1):
            track = elem(audio, 'track'); elem(track, 'outputchannelindex', ch)
            tracks.append(('audio', ch, track))
    first = True
    for kind, channel, track in tracks:
        for shot in shots:
            i, a, b = shot['index'], shot['start'], shot['end']
            clip = elem(track, 'clipitem', id=f'{kind}-{channel}-{i}')
            elem(clip, 'name', f'{Path(meta["source"]).stem}_cut_{i:04d}')
            elem(clip, 'enabled', 'TRUE'); elem(clip, 'duration', meta['frames']); rate(clip, meta['fps'])
            for key, value in [('start', a), ('end', b), ('in', a), ('out', b)]:
                elem(clip, key, value)
            f = elem(clip, 'file', id='file-1')
            if first:
                elem(f, 'name', Path(meta['source']).name)
                elem(f, 'pathurl', Path(meta['source']).resolve().as_uri())
                rate(f, meta['fps']); elem(f, 'duration', meta['frames'])
                ftc = elem(f, 'timecode'); rate(ftc, meta['fps'])
                elem(ftc, 'string', '00:00:00:00'); elem(ftc, 'frame', 0); elem(ftc, 'displayformat', 'NDF')
                fm = elem(f, 'media'); fv = elem(elem(fm, 'video'), 'samplecharacteristics')
                rate(fv, meta['fps'])
                elem(fv, 'width', meta['width']); elem(fv, 'height', meta['height'])
                if meta['audio_channels']:
                    fa = elem(fm, 'audio'); ac = elem(fa, 'samplecharacteristics')
                    elem(ac, 'depth', 16); elem(ac, 'samplerate', meta['sample_rate'])
                    elem(fa, 'channelcount', meta['audio_channels'])
                first = False
            if kind == 'audio':
                st = elem(clip, 'sourcetrack'); elem(st, 'mediatype', 'audio'); elem(st, 'trackindex', channel)
            for lk, lc, _ in tracks:
                link = elem(clip, 'link')
                elem(link, 'linkclipref', f'{lk}-{lc}-{i}'); elem(link, 'mediatype', lk)
                elem(link, 'trackindex', lc); elem(link, 'clipindex', i)
    ET.indent(root)
    Path(path).write_bytes(b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + ET.tostring(root, encoding='utf-8'))


def export(source, output=None, threshold=None, minimum=12, strength=.65, log=print, grade_mode='resolve_native_9', processing_level=None,cut_detector=None,compatibility=False):
    processing_level=require_level(processing_level)
    source = Path(source).resolve()
    if source.suffix.lower() not in ('.mp4', '.mov') or not source.is_file():
        raise ValueError('존재하는 MOV/MP4 파일을 선택하세요.')
    if not 0 <= strength <= 1:
        raise ValueError('보정 강도는 0~1 사이여야 합니다.')
    from . import timeline_grade
    timeline_grade.validate_config()
    log('프레임레이트와 타임스탬프 확인 중…')
    meta = probe(source)
    meta['strength'] = strength
    log('컷 경계 분석 중…')
    detection={}
    if cut_detector is None:
        ranges = detect(source, meta, threshold, minimum,report=detection)
    else:
        ranges,detection = cut_detector(meta)
    log(f"컷 경계 검증: {detection['method']} / 깜빡임 {len(detection['suppressed_flashes'])}구간 제외 / 검토 후보 {len(detection['review_candidates'])}개")
    if grade_mode in ('resolve_native','resolve_native_8','resolve_native_9'):
        log(f'{len(ranges)}개 컷 감지 완료. '+('호환 모드: 1번 중립 (Auto Color 미실행)' if compatibility else 'Auto Balance')+' + RGB 계조·스킨톤 Hue + 중립 7노드를 만듭니다.')
        shots = [dict(index=i+1,start=a,end=b,warning='') for i,(a,b) in enumerate(ranges)]
    else:
        log(f'{len(ranges)}개 컷의 대표 프레임·보정값 분석 중…')
        shots = analyze(source, ranges, strength)
    uncertain={c['frame'] for c in detection['accepted'] if c['review_needed']}
    native=detection['method']=='resolve_detect_scene_cuts'
    if native:uncertain.update(c['frame'] for c in detection['review_candidates'])
    for shot in shots:
        shot['cut_warning']=('Resolve 장면 컷 감지의 짧은 구간입니다. 수동 검토가 필요합니다.' if native else
                             '자동 컷 경계의 근거가 약해 수동 검토가 필요합니다.') if shot['start'] in uncertain else ''
    base = (source.parent / 'drt' if output is None or not str(output).strip() else Path(output).resolve())
    base.mkdir(parents=True, exist_ok=True)
    folder = base / (source.stem + '_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    folder.mkdir()
    name = folder.name
    write_xml(meta, shots, folder / 'timeline.xml', name)
    manifest = dict(schema=1, timeline_name=name, metadata=meta, shots=shots, grade_mode=grade_mode,cut_detection=detection,processing_level=processing_level,
                    assumptions='SDR Rec.709; native Auto Balance on node 1; node 2 recovers RGB headroom and aligns face-guided skin hue globally; nodes 3-9 are named factory-neutral serial correctors')
    manifest['timeline_grade']=timeline_grade.snapshot(folder)
    if compatibility:
        manifest['execution_mode']='compatibility'
        manifest['assumptions']='SDR Rec.709; explicit FFmpeg cuts; node 1 neutral, no Auto Color; node 2 RGB/skin hue; nodes 3-9 neutral'
    (folder / 'analysis.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    (folder / 'cut_detection.json').write_text(json.dumps(detection,ensure_ascii=False,indent=2),encoding='utf-8')
    shutil.copy2(Path(__file__).with_name('resolve_bridge.py'), folder / 'apply_in_resolve.py')
    for module in ('native_grade.py','drx_native.py','skin_tone.py','color_metrics.py','processing.py','timeline_grade.py','resolve_capabilities.py'):
        shutil.copy2(Path(__file__).with_name(module), folder / module)
    shutil.copy2(ASSET_ROOT / 'bin/libzstd.dll', folder / 'libzstd.dll')
    shutil.copy2(ASSET_ROOT / 'bin/libzstd.LICENSE.txt', folder / 'libzstd.LICENSE.txt')
    log(f'완료: {folder}')
    return folder


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description='MOV/MP4 → 컷별 Resolve XML + Auto Balance 및 9노드 구조')
    cli.add_argument('source'); cli.add_argument('--output', help='저장 위치; 생략하면 각 원본 영상 폴더의 drt')
    cli.add_argument('--threshold', type=parse_threshold, help='기본 auto: 영상별 자동 보정·검증. 숫자: FFmpeg scene 기준 + 경계 검증')
    cli.add_argument('--minimum', type=int, default=12)
    cli.add_argument('--strength', type=float, default=.65)
    cli.add_argument('--level',type=int,choices=(1,2,3),default=1)
    a = cli.parse_args()
    export(a.source, a.output, a.threshold, a.minimum, a.strength,processing_level=a.level)

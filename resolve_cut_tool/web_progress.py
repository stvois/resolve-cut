"""Allowlisted work telemetry. Raw exceptions, paths and CLI output stay local."""
import math
import time

ACTIVE=('queued','agent','running','project_created')
STAGES={'preparing':'원본 확인','agent':'AI 요청 확인','scene_detection':'Resolve 장면 컷 감지',
        'grading':'컷별 보정·검증','saving':'DRT 저장','complete':'완료'}
ERRORS={
    'removed_mode':'제거된 호환 모드 작업입니다. 지원되는 네이티브 작업을 새로 요청하세요.',
    'neutral_nodes':'3~9번 노드의 중립 상태 검증에 실패했습니다.',
    'node_validation':'노드 수·연결 또는 보정값 검증에 실패했습니다.',
    'auto_color':'Resolve Auto Color 실행·보존 검증에 실패했습니다.',
    'rgb_quality':'RGB 보정 결과가 품질 한도를 벗어나 중단했습니다.',
    'cancelled':'장면 컷 감지가 취소되거나 실행되지 않았습니다.',
    'scene_detection':'Resolve 장면 컷 감지 또는 편집점 검증에 실패했습니다.',
    'target_changed':'작업 중 Resolve 프로젝트 또는 타임라인이 변경됐습니다.',
    'resolve_version':'Resolve 공식 API 지원·응답과 설치 에디션·연결을 확인해야 합니다.',
    'resolve_connection':'Resolve 공식 API 연결을 확인하지 못했습니다.',
    'permission':'파일 또는 폴더 접근 권한을 확인해야 합니다.',
    'source_changed':'실행 중 원본 파일 또는 등록 경로가 변경됐습니다.',
    'ai_dispatch':'AI CLI 요청 확인에 실패했습니다. 설치·로그인·응답 형식을 확인하세요.',
    'ai_cli_compat':'AI CLI 버전과 실행 인수의 호환성을 확인해야 합니다.',
    'ai_auth':'AI CLI 인증·로그인에 실패했습니다.',
    'ai_limit':'AI 서비스의 사용량·요청 한도 오류입니다.',
    'media':'원본 영상 또는 FFmpeg/ffprobe 사전 검사에 실패했습니다.',
    'drt':'DRT 저장 또는 완료 결과 검증에 실패했습니다.',
    'interrupted':'작업 프로세스가 종료되거나 중단된 것으로 확인됐습니다.',
    'unknown':'원인이 분류되지 않은 오류입니다. 실행 PC의 상세 기록을 확인하세요.'}


def failure_code(error):
    value=str(error or '').casefold()
    rules=[('removed_mode',('제거된 21.0 호환','21.0 호환 모드가 제거')),
           ('neutral_nodes',('3~9번 노드','기본 보정값이 변경','보정 없는 기본 상태')),
           ('target_changed',('프로젝트가 바뀌','프로젝트가 변경','타임라인이 변경','현재 컬러 페이지 컷 불일치')),
           ('cancelled',('장면 컷 감지가 취소','cancelled')),
           ('resolve_version',('21.2 이상','지원하지 않는 resolve','resolve 버전','공식 api 지원 확인 실패')),
           ('permission',('permission denied','access is denied','winerror 5','액세스가 거부','권한 오류')),
           ('ai_cli_compat',('unknown option','unrecognized argument','unexpected argument','no such option')),
           ('ai_auth',('unauthorized','authentication_error','invalid api key','login required','로그인')),
           ('ai_limit',('rate limit','usage limit','quota exceeded')),
           ('ai_dispatch',('요청 확인 실패','ai가 원본','응답 형식','login required','로그인','실행 파일을 찾지 못')),
           ('source_changed',('원본이 변경','원본 파일이 변경','원본 영상이 이동','프로젝트 루트가 변경')),
           ('resolve_connection',('resolve 연결','scripting','resolve를 실행')),
           ('scene_detection',('장면 컷 감지','프레임 범위','누락 또는 겹치는')),
           ('auto_color',('auto color','auto balance 보존')),
           ('node_validation',('노드 수','노드 연결','cdl 읽기','drx 임포트','중립 노드')),
           ('rgb_quality',('최종 rgb 품질','품질 기준','품질 한도')),
           ('media',('ffprobe','ffmpeg','프레임레이트','타임스탬프','vfr','hdr','인터레이스','비디오 스트림')),
           ('drt',('drt','프로젝트 저장','타임라인 저장'))]
    return next((code for code,terms in rules if any(term in value for term in terms)),'unknown')


def clean_progress(value):
    if not isinstance(value,dict):return None
    stage=value.get('stage')
    if stage not in STAGES:return None
    result=dict(stage=stage)
    for key in ('done','total'):
        number=value.get(key)
        if type(number) is int and 0<=number<=1000000:result[key]=number
    if 'done' in result and 'total' in result and result['done']>result['total']:return None
    number=value.get('percent')
    if type(number) in (int,float) and math.isfinite(number) and 0<=number<=100:result['percent']=number
    return result


def metrics(job):
    details=job.get('details',{});progress=clean_progress(details.get('progress'))
    if progress is None and job['phase']=='complete' and type(details.get('cuts')) is int:
        progress=clean_progress(dict(stage='complete',done=details['cuts'],total=details['cuts']))
    end=time.time() if job['phase'] in ACTIVE else job.get('updated')
    start=job.get('created');elapsed=None
    if type(start) in (int,float) and type(end) in (int,float) and math.isfinite(start) and math.isfinite(end):
        elapsed=max(0,end-start)
    code=('interrupted' if job['phase']=='interrupted' else failure_code(details.get('error'))) if job['phase'] in ('failed','interrupted') else None
    control=job.get('control',{}) if job['phase'] in ACTIVE else {}
    return dict(progress=progress,elapsed_seconds=elapsed,failure_code=code,
                paused=bool(control.get('paused')),pause_requested=bool(control.get('requested')),
                pause_reason='target_changed' if control.get('reason')=='target_changed' else None)


def decorate(catalog):
    for row in catalog['scenes']:
        job=row.get('job')
        if job:
            if not job.get('shared'):job.update(metrics(job))
            else:
                job['progress']=clean_progress(job.get('progress'))
                elapsed=job.get('elapsed_seconds')
                if type(elapsed) not in (int,float) or not math.isfinite(elapsed) or elapsed<0:job['elapsed_seconds']=None
            code=job.get('failure_code')
            job['failure_summary']=ERRORS.get(code,ERRORS['unknown']) if job['phase'] in ('failed','interrupted') else None
        row['failed']=bool(job and job['phase'] in ('failed','interrupted'))
    return catalog

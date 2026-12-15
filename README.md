# Resolve Cut — Auto Balance + 9노드 작업 구조

MOV/MP4 하드컷 분석 → Resolve XML → 컷마다 직렬 노드 9개를 만듭니다. **1번 Auto Balance → 2번 RGB 계조 복원 → 3~9번 이름만 붙인 기본값 노드입니다.**

| 번호 | 노드 이름 | 자동 처리 |
|---|---|---|
| 1 | Auto Balance | Resolve 자체 Auto Color 실행 |
| 2 | RGB 계조 복원 | 원본 대비 새 RGB 클리핑을 줄이는 컷별 보정 |
| 3 | Temperature | 기본값 유지 |
| 4 | Lift·Gamma·Gain·Offset | 기본값 유지 |
| 5 | 화이트 밸런스 Temp-Tint | 기본값 유지 |
| 6 | Contrast-Saturation | 기본값 유지 |
| 7 | Secondary balance | 기본값 유지 |
| 8 | Secondary Color | 기본값 유지 |
| 9 | look | 기본값 유지 |

## 다른 컴퓨터에서 CLI 설치

이 도구의 CLI는 `ResolveCutCLI.exe` 또는 `python -m resolve_cut_tool`입니다.
Resolve 자체를 종료 상태로 돌리는 headless CLI가 아닙니다. **보정과 DRT 생성에는
Resolve 앱이 실행 중이고 대상 프로젝트가 열려 있어야 합니다.** 앱 화면은 사용자가
준비하며, 에이전트는 화면·마우스·키보드를 조작하지 않습니다.

### 준비 사항

- Windows 10/11 64비트. 다른 운영체제는 이 배포본에서 검증하지 않았습니다.
- 외부 Python 스크립팅을 지원하는 **DaVinci Resolve Studio 21.2 이상**.
  무료판의 외부 연결 가능 여부를 가정하지 않습니다. 설치된 공식 SDK와 `doctor`로 확인하세요.
- 사용자가 Resolve를 설치·활성화하고 최초 실행을 끝냅니다. Preferences → System → General의
  **External scripting을 Local**로 직접 설정합니다. 이미 설정돼 있으면 다시 변경하지 않습니다.
  Network로 열 필요는 없습니다. 설정 변경 후 설치된 버전의 안내에 따라 재시작하세요.
- 사용자가 대상 **SDR Rec.709 프로젝트를 직접 열어둡니다**. 확인용으로 별도 프로젝트 사용을 권합니다.
- 소스 실행은 64비트 Python 3.10 이상(3.11 권장), NumPy, FFmpeg/ffprobe와 `libzstd.dll`이 필요합니다.
  GUI를 빌드하려면 Tkinter를 포함한 Python 설치가 필요합니다.

### 소스 설치 — 새 PC 권장 순서

공개 소스 저장소는 [stvois/resolve-cut](https://github.com/stvois/resolve-cut)입니다.
아래 명령으로 설치합니다. 소스 ZIP을 다운로드했다면 압축을 푼 폴더에서
가상 환경 생성부터 시작하세요.

```powershell
git clone https://github.com/stvois/resolve-cut.git
Set-Location resolve-cut
py -3.11 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements-resolve-cut.txt
```

가상 환경 활성화는 필요 없습니다. 이 방식은 PowerShell 실행 정책 변경도 필요하지 않습니다.
이 저장소의 `bin/libzstd.dll`과 `bin/libzstd.LICENSE.txt`를 함께 유지하세요.
소스 Git에는 큰 FFmpeg 실행 파일이 포함되지 않습니다. [FFmpeg 공식 다운로드 안내](https://ffmpeg.org/download.html)에서
Windows용 같은 빌드의 **ffmpeg.exe와 ffprobe.exe 둘 다** 준비해 저장소의 `bin` 폴더에 넣거나
PATH에 등록하세요. FFmpeg만 있으면 검사/처리가 완료되지 않습니다.

```powershell
# 저장소 루트에서 실행. python.exe가 없으면 Python/가상 환경 설치를 확인하세요.
& .\.venv\Scripts\python.exe -m resolve_cut_tool --help
& .\.venv\Scripts\python.exe -m resolve_cut_tool doctor
# 이후 아래 래퍼도 사용할 수 있습니다.
.\resolve_cut.cmd doctor
```

`resolve_cut.cmd`는 `RESOLVE_CUT_PYTHON`에 지정한 실행 파일 → 저장소의 `.venv` → 폴더형 CLI 배포본
→ PATH의 `python` 순서로 실행합니다. 특정 사용자 폴더의 Python에 의존하지 않습니다.
다른 가상 환경을 쓰려면 현재 셸에 `$env:RESOLVE_CUT_PYTHON = 'C:\path\python.exe'`로 지정하세요.
소스 업데이트 후에는 `.venv` 경로로 실행해 예전 배포 EXE를 사용하지 않게 하세요.

### Resolve SDK 연결과 확인

기본 SDK 위치는 아래와 같습니다. Blackmagic SDK 파일은 저장소에 재배포하지 않으며
Resolve 설치본에서 읽습니다.

```text
C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting
```

비표준 설치에서는 실제 `Modules/DaVinciResolveScript.py`가 들어 있는 SDK의 상위 폴더를 지정합니다.
아래 예시는 **해당 경로가 실제로 존재할 때만** 사용하세요.

```powershell
$env:RESOLVE_SCRIPT_API = 'C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting'
# 표준 설치 경로를 SDK가 찾지 못할 때만, 실제 존재하는 DLL 경로를 지정합니다.
$env:RESOLVE_SCRIPT_LIB = 'C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll'
.\resolve_cut.cmd doctor
```

`doctor` 출력의 FFmpeg/ffprobe 경로, `template_exists: true`, `resolve_version`, **project 이름**을 확인합니다.
버전이 21.2 미만이면 자체 Auto Color 자동화를 진행하지 않습니다. doctor는 DLL 로딩·실제 보정·DRT
재임포트 전체를 검사하지 않으므로, 처음에는 짧은 샘플로 `run`하고 결과를 확인하세요.

### 실제 처리

```powershell
# Resolve 없이 컷 XML만 생성
.\resolve_cut.cmd analyze 'D:\media\input.mp4' --output 'D:\exports'
# 현재 열린 Resolve 프로젝트에 새 타임라인과 9노드를 만들고 DRT 저장
.\resolve_cut.cmd run 'D:\media\input.mp4' --output 'D:\exports'
# 기존 분석 폴더를 다시 적용: 기존 타임라인을 덮어쓰지 않고 새 타임라인 생성
.\resolve_cut.cmd apply 'D:\exports\input_날짜_시간'
```

마지막 출력의 DRT 경로와 `resolve_result.json`의 `status: complete`를 확인하세요. 원본 파일 자체는
DRT에 포함되지 않습니다. 다른 PC로 옮기면 원본 영상도 접근 가능해야 하며 미디어 재연결이 필요할 수 있습니다.
분석 중 프로젝트를 바꾸지 마세요. 오류가 나면 결과 폴더와 로그를 보존하고 무작정 반복 적용하지 않습니다.

### 에이전트에게 요청하기

이 저장소 폴더를 Codex 등의 작업 폴더로 연 뒤 아래처럼 시작할 수 있습니다.

> 리졸브 CLI로 작업해줘.
> 원본 영상: `D:\media\input.mp4`
> 결과 폴더: `D:\exports`

에이전트는 `AGENTS.md`를 읽고 설치·연결을 확인한 다음 진행합니다. 파일 경로가 없으면 요청합니다.
화면 조작은 하지 않으며, 공식 API로 제공되지 않는 작업은 먼저 설명합니다.
**실제 Cleanup Node Graph 메뉴 실행과 기존 타임라인용 Cleanup 버튼은 현재 CLI 기능이 아닙니다.**
새 타임라인의 9노드에는 저장된 정리 배치만 적용합니다. 스킨톤 자동 보정도 구현돼 있지 않습니다.
원격으로 Resolve를 제어하는 데는 공식 API만 사용하며, DRX 구성 자체는 별도의 로컬 파일 변환입니다.

### 폴더형 CLI 배포본을 받은 경우

`ResolveCut8` 폴더의 `ResolveCutCLI.exe`와 `_internal` 등 **폴더 전체**를 함께 복사하세요.
Python·NumPy·FFmpeg·ffprobe·DRX 템플릿·zstd DLL은 빌드 배포본에 포함되며,
Resolve Studio 설치·Local 설정·프로젝트 열기는 여전히 필요합니다.
단일 GUI EXE만 복사한 것은 CLI 설치가 아닙니다. Git 소스 다운로드에는 빌드 EXE가 포함되지 않습니다.

## GUI 실행 (사용자가 직접 실행할 때)

GUI: **`dist/ResolveCut-8Nodes.exe`**를 더블클릭합니다. 이 EXE 하나만 복사하거나 이동해도 실행됩니다. Python·FFmpeg·ffprobe·기본 DRX·DRX 처리 DLL이 포함되며 시작 시 내부 파일을 임시 폴더에 자동으로 풉니다. 기존 실행 중인 EXE는 덮어쓰지 않았습니다.

1. Resolve에서 적용할 대상 프로젝트를 먼저 엽니다.
2. MOV/MP4 파일 하나를 창에 드래그하고 결과 폴더를 정합니다.
3. **컷 분석 + DRT 자동 만들기**를 한 번 누르면 컷 분석 → 9노드 생성 → `timeline.drt` 저장까지 자동 진행합니다. 분석 후 두 번째 버튼을 누를 필요가 없습니다.
4. **현재 열린 프로젝트 안에 새 타임라인·미디어 참조·Gallery 스틸이 추가됩니다.** 기존 편집 타임라인의 컷이나 보정을 교체하지 않습니다. 분석 도중 프로젝트가 바뀌면 자동 적용을 중단하며, 저장된 분석 결과는 남깁니다. 오른쪽 **9노드 DRT 만들기** 버튼은 기존 분석으로 다시 생성할 때 사용합니다.
5. 다른 프로젝트에 가져올 때는 결과 폴더의 **`timeline.drt`**를 파일 → 가져오기 → 타임라인으로 가져옵니다. 컷·9노드·이름·연결·오토밸런스가 함께 들어옵니다. 영상 파일 자체는 포함하지 않으므로 원본 경로를 유지하거나 재연결해야 합니다.

프로젝트 자체를 새 파일로 덮어쓰지는 않지만, 현재 프로젝트 내부에는 위 항목들이 추가됩니다. 별도 작업으로 분리하려면 Resolve에서 별도 프로젝트를 열고 적용하세요.

외부 스크립팅 연결 대신 **Resolve 콘솔 명령 복사** → Workspace → Console → Python에서 실행할 수도 있습니다. 실행 시 대상 프로젝트가 열려 있어야 합니다. XML은 중간 편집점 파일이고, 노드까지 포함한 최종 가져오기 파일은 DRT입니다. 같은 결과를 다시 처리하면 `timeline_2.drt`처럼 별도 파일로 저장합니다.

## CLI

작업 폴더의 PowerShell에서:

```powershell
.\resolve_cut.cmd doctor
.\resolve_cut.cmd analyze "D:\media\input.mov" --output "D:\exports"
.\resolve_cut.cmd run "D:\media\input.mp4" --output "D:\exports" --threshold .32 --minimum 12
.\resolve_cut.cmd apply "D:\exports\input_날짜_시간"
.\resolve_cut.cmd gui
```

새 CLI 배포본은 `dist/ResolveCut8/ResolveCutCLI.exe`입니다. CLI를 이동할 때는 `dist/ResolveCut8` 폴더 전체를 함께 보관해야 합니다. GUI 단일 EXE와는 별개입니다. 기존 `resolve_cut.cmd`는 새 CLI를 우선 사용합니다. Python 환경에서는 `python -m resolve_cut_tool`로도 실행할 수 있습니다.

`analyze`는 Resolve 실행 없이 컷 XML을 만듭니다. `run`은 분석과 적용을 모두 수행합니다. `apply`는 기존 분석 폴더를 사용합니다. 이전 호환용 `--strength` 인수는 받을 수 있으나 9노드 모드의 RGB 복원 강도에는 영향을 주지 않습니다. 2번은 아래의 별도 계조 분석으로 결정됩니다.

## 보정과 검증

Resolve **21.2 이상**이 필요합니다. `TimelineItem.ApplyAutoColor()`가 생성한 실제 네이티브 보정 데이터를 변경 없이 1번 노드에 배치합니다. 2번은 RGB CDL 보정을 적용하고, 3~9번은 보정 없는 기본 Corrector로 둡니다. Temperature는 3번으로 이동하며 값은 0입니다.

2번 RGB 계조 복원은 컷의 25%·50%·75% 위치를 실제 렌더링해 원본과 Auto Balance 결과를 비교합니다. 원본에 남아 있던 채널값이 Auto Balance 후 검정(0~1) 또는 흰색(254~255)으로 몰린 경우에만 작동합니다. 원본의 검정·흰색과 경계 8단계는 제외하며, 작은 픽셀 수의 변화는 무시합니다. 필요 없는 컷은 2번도 기본값으로 유지합니다.

RGB별 Slope와 Offset을 조절해 출력 범위 안으로 들어오도록 제한된 보정을 찾습니다. Power·Saturation은 1을 유지합니다. 프레임마다 보정값을 바꾸지 않고 컷 전체에 같은 값을 적용합니다. 검정 레벨·대비·색감도 일부 달라질 수 있으며, 원본에서 이미 사라졌거나 1번에서 실제로 소실된 정보는 후단 노드로 복원할 수 없습니다. 288픽셀 폭의 세 프레임 표본 분석이므로 컷의 모든 프레임에 대한 복원을 보장하지 않습니다. 한도에서 남은 클리핑과 실제 계조 증가 확인 결과를 보고서에 기록합니다.

실제 Resolve에서 3개 컷의 노드 수 9개, 요청한 이름, 직렬 연결, 활성 상태를 확인했습니다. 3~9번은 변경된 도구가 없고 CDL 값이 기본값임을 읽어 확인했습니다. 3~9번을 모두 우회해도 렌더 픽셀 차이가 0이며, 2번을 우회한 결과에서 원본 Auto Color 출력이 보존됩니다. 각 최종 DRX를 다시 내보내 이 구조를 검증합니다.

노드 배치는 Resolve 21.2에서 실제 **Cleanup Node Graph**를 실행하고 내보낸 좌표를 템플릿으로 사용합니다(윗줄 1~6번, 아랫줄 7~9번). DRX 좌표의 signed/zigzag 인코딩 오류를 수정했습니다. 보고서의 `layout_method: native_cleanup_template`은 이 배치를 적용했다는 뜻이며, `native_cleanup_executed: false`는 매 실행마다 화면 메뉴를 조작하지는 않는다는 뜻입니다. 실제 명령 실행 기록은 `templates/native_cleanup_layout.json`에 있습니다.

별도 테스트 프로젝트의 47개 컷 DRT를 재임포트해 모든 컷의 위치·이름·연결과 Auto Color 데이터 보존을 확인했습니다. 처음·중간·마지막 컷의 렌더 픽셀도 동일했습니다. 같은 그래프를 재적용하면 기존 배치가 남는 경우가 있어, 기존 배치를 수정할 때는 복제 그래프를 다시 구성한 뒤 검증합니다.

새 분석에는 `grade_mode: resolve_native_9`이 기록됩니다. 이전 결과 폴더에 동봉된 스크립트는 당시 기능이 저장되어 있으므로 새 도구로 다시 분석해 사용하세요. 이전 CDL 결과는 읽기 호환을 유지합니다.

현재 프로젝트의 색 관리는 SDR Rec.709를 전제로 합니다. Log·RAW·HDR·ACES/DWG 입력은 별도 색 공간 처리 없이 사용하지 마세요. 태그 없는 영상의 색 공간을 자동 판단하지 않습니다.

## 결과와 지원 범위

결과 폴더에 `timeline.xml`, `analysis.json`, `apply_in_resolve.py`, `native_grade.py`, `drx_native.py`, `libzstd.dll`이 생성됩니다. 콘솔 적용에는 동봉 파일을 유지하세요. NumPy/Pillow를 Resolve 콘솔에 별도로 설치할 필요는 없습니다.

적용 후 `native_날짜_시간/cut_grades`에 컷별 DRX와 PNG가 생성됩니다. `resolve_result.json`에는 노드 이름, 네이티브 보정 보존 해시, 3~9번 기본값, 2번 RGB 보정값·복원 전후 픽셀 수·계조 변화, 직렬 연결, 렌더 비교 결과가 기록됩니다. 매번 새 타임라인을 만듭니다. 중단 시 새 타임라인은 부분 적용 상태로 남으며 자동 재시도하지 않습니다.

CFR 24/25/30/48/50/60 및 24000/1001·30000/1001·60000/1001 fps, 정사각형 픽셀, 프로그레시브 비디오 스트림 1개와 오디오 스트림 0~1개를 지원합니다. VFR·회전 메타데이터·HDR PQ/HLG·인터레이스·상이한 영상/오디오 시작 시점은 안내 후 중단합니다. 플래시·빠른 움직임은 오검출, 디졸브·와이프는 경계 오차가 있을 수 있습니다. 원본 경로를 유지해야 합니다.

빌드: `build_resolve_cut.py`는 CLI 폴더형 배포, `build_resolve_cut_onefile.py`는 새 단일 GUI를 만듭니다. 기본 검사는 `python -m unittest resolve_cut_tool.test_tool resolve_cut_tool.test_workflow resolve_cut_tool.test_layout resolve_cut_tool.test_recovery -v`입니다. 테스트 의존성은 `requirements-resolve-cut-dev.txt`로 설치합니다. GUI를 실행하는 검증은 CLI 전용 모드에서 하지 않으며, 별도 허용된 환경에서만 진행합니다.

GUI 빌드가 성공하면 바탕화면의 `ResolveCut.exe - 바로 가기.lnk`도 방금 배포한 EXE에 자동 연결하고 저장된 대상을 검증합니다. 파일 이름이 바뀌어도 빌드 결과를 직접 전달하므로 이전 EXE를 선택하지 않습니다. 바로 가기 갱신이 실패하면 빌드 명령도 오류를 보고합니다. 수동 재연결: `python resolve_cut_release.py "dist/ResolveCut-8Nodes.exe"`.

기존 EXE가 실행 중이어서 덮어쓸 수 없으면 날짜가 붙은 새 단일 EXE를 저장하고, 바로 가기를 그 파일에 연결합니다. `dist/resolve_cut_latest.json`에 정확한 최신 경로를 기록하며 실행 스크립트도 이 경로를 우선 사용합니다.

## 참고

- 설치된 Blackmagic 공식 SDK: `C:/ProgramData/Blackmagic Design/DaVinci Resolve/Support/Developer/Scripting/DaVinciResolveScript.pyi`.
- [Apple FCP XML](https://developer.apple.com/library/archive/documentation/AppleApplications/Reference/FinalCutPro_XML/Elements/Elements.html)
- [DRX 구조 참고 소스](https://github.com/samuelgursky/davinci-resolve-mcp/tree/main/resolve-advanced/vendor/drx-codec). 실제 수용 여부는 로컬 Resolve로 검증합니다.

## GitHub 업데이트 규칙

GitHub 대상은 사용자 지정 **stvois/resolve-cut 공개 저장소**입니다. 유지보수 에이전트는 코드와 문서를
함께 검증하고 필요한 파일만 커밋·push합니다. 원본 영상, 생성 결과, Resolve 프로젝트, 인증 정보와
개인 작업 경로는 올리지 않습니다. 공개 저장소에는 합성 테스트 자산과 중립 DRX만 포함합니다.

여러 도구가 섞인 원래 작업 폴더에서는 먼저 다음 명령으로 독립 소스를 준비합니다.

```powershell
python prepare_resolve_cut_repo.py
# 생성된 publish/resolve-cut 폴더에서만 전용 Git 기록을 관리합니다.
```

독립 저장소에서 직접 수정할 때는 별도 내보내기 없이 해당 checkout을 사용합니다.
처음 게시할 때는 사용자가 직접 `gh auth login --hostname github.com --git-protocol https --web`으로
인증해야 합니다. 에이전트에게 비밀번호·토큰을 전달하지 마세요. 원격이 없으면 이름과 공개 여부를
사용자 요청과 대조하고 `gh repo create stvois/resolve-cut --public --source . --remote origin --push`로
게시할 수 있습니다. 이미 존재하면 새로 만들거나 덮어쓰지 않고 기존 저장소를 확인합니다.

다른 컴퓨터에서 업데이트할 때는 변경을 보관한 뒤 `git pull --ff-only`와 가상 환경의
`python -m pip install -r requirements-resolve-cut.txt`를 실행합니다. 이전 배포 EXE가 새 소스를
자동 반영하지는 않습니다. 새 소스로 실행하거나 별도로 새 배포본을 받아야 합니다.

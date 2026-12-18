# Resolve Cut — Auto Balance + 9노드 작업 구조

GUI·웹·CLI `run`은 **Resolve 자체 장면 컷 감지 → 컷별 보정 → DRT 저장** 순서로 실행합니다. 컷마다 직렬 노드 9개를 만듭니다. **1번 Auto Balance → 2번 RGB 계조 복원·스킨톤 Hue → 3~9번 이름만 붙인 기본값 노드입니다.**

| 번호 | 노드 이름 | 자동 처리 |
|---|---|---|
| 1 | Auto Balance | Resolve 자체 Auto Color 실행 |
| 2 | RGB 계조 복원 | RGB 클리핑 보완 + 검출한 피부 기준 전체 Hue 회전 |
| 3 | Temperature | 기본값 유지 |
| 4 | Lift·Gamma·Gain·Offset | 기본값 유지 |
| 5 | 화이트 밸런스 Temp-Tint | 기본값 유지 |
| 6 | Contrast-Saturation | 기본값 유지 |
| 7 | Secondary balance | 기본값 유지 |
| 8 | Secondary Color | 기본값 유지 |
| 9 | look | 기본값 유지 |

## 컷 분할 — Resolve 자체 장면 컷 감지 (v0.14.0)

자동 DRT 생성은 설치된 Resolve 21.2 이상 공식 API `Timeline.DetectSceneCuts()`로 새 타임라인을 직접 분할합니다.
공식 `Project.GetDetectSceneCutsStatus()`로 완료를 기다리고, 컷의 연속성·전체 길이를 검증한 뒤 같은 타임라인에 9노드를 적용합니다.
화면·메뉴 조작은 사용하지 않습니다. 기존 사용자 타임라인은 분할하지 않고 영상별 새 프로젝트에 새 타임라인을 만듭니다.

Resolve의 결과를 그대로 사용하므로 기존 분석기의 임계값·최소 컷 길이·플래시 제외 규칙은 적용하지 않습니다.
12프레임 미만 구간은 삭제하지 않고 검토 후보로 기록합니다. 실제 합성 테스트에서도 추가로 잘린 짧은 구간이 있어 수동 검토가 필요합니다.
감지 실패·취소·연결 변경 때는 중단하고 다른 감지기로 자동 대체하지 않습니다. 중단한 Resolve 분석의 자동 취소는 수행하지 않습니다.
`cut_detection.json`에 방식·버전·감지된 구간·프로젝트/타임라인 ID와 검토 후보를 기록합니다.

Resolve 없이 XML만 만드는 CLI `analyze`는 기존 FFmpeg 기반 분석을 유지합니다. 그 명령의 `--threshold`와 `--minimum`은
자동 DRT 생성 `run`의 Resolve 감지 설정이 아닙니다. 기존 분석 폴더를 `apply`하면 해당 폴더에 저장된 편집점을 그대로 사용합니다.

## 웹앱 모드 — v0.15.0

GUI의 **웹앱 열기 · 프로젝트 / 씬 / 4K 컨펌** 버튼을 누르거나, CLI 폴더에서 실행합니다.

```powershell
.\ResolveCutCLI.exe web --open
# 브라우저를 자동으로 열지 않을 때:
.\ResolveCutCLI.exe web
```

관리 주소는 **http://127.0.0.1:8970** 입니다. 같은 PC에서만 관리·작업 실행이 가능하고,
내부망 리뷰는 별도의 HTTPS 공유 화면을 사용합니다. 외부 서버에 영상을 업로드하지 않습니다. CLI·GUI 기존 모드도 유지합니다.

1. **프로젝트 등록**에서 이름과 영상 루트의 절대 경로를 입력합니다. 전체 씬 수는 선택 사항입니다.
   발견한 최대 번호 또는 지정한 전체 수까지 목록을 만들고, 영상이 없는 씬은 **미정**으로 표시합니다.
2. `S12_2D_2K.mov`, `S012_2D_2K.mp4`처럼 정확히 맞는 이름만 원본으로 찾습니다(대소문자 구분 없음).
   `_draft`, `_v2` 같은 접미사가 있는 파일은 제외합니다. 원본이 있으면 썸네일·MOV/MP4 표시와 **작업 대기** 상태가 나옵니다.
   한 씬에 원본이 여러 개면 사용할 파일을 선택해야 합니다. `drt`·`drx`·렌더·캐시 폴더는 원본 검색에서 제외합니다.
   `S#12` 같은 씬 폴더도 지원합니다. 루트 바로 아래에 씬 폴더들이 있으면 그 폴더들만 검색하여
   날짜별 과거 작업 폴더를 섞지 않습니다. `old`·`_old`·`archive`도 제외하며, 파일명 자체는 숫자 씬 형식을 유지합니다.
3. **Claude로 시작 / Codex로 시작**을 누르면 선택한 로컬 AI CLI가 원본 경로와 처리 단계를 확인하고,
   웹앱의 작업 실행기가 기존 Resolve Cut CLI 워크플로를 수행합니다. 두 버튼은 같은 색보정 엔진을 사용하며,
   AI가 영상 내용을 직접 보거나 별도의 색보정 알고리즘을 적용하는 기능은 아닙니다.
   선택한 AI에 경로·요청 정보가 전달되며 해당 CLI의 사용량이 발생할 수 있습니다.
4. Claude Code 또는 Codex CLI는 사용자가 별도로 설치·로그인하고 실행 경로가 검색 가능해야 합니다.
   설치된 실행기를 찾지 못하면 해당 버튼이 비활성화됩니다. 로그인·모델·CLI 호환 오류는 작업 기록에 표시하고,
   AI 실패 후 임의로 보정을 시작하지 않습니다. 기본 1단계이며 웹앱의 단계 선택란에서 2·3단계도 지정할 수 있습니다.
5. 실행 중 Resolve가 실제 새 프로젝트 이름·고유 ID를 반환하면 **프로젝트 작업중**으로 바뀝니다.
   실행 종료 후에는 유효한 완료 DRT가 실제로 있어야 작업중 상태를 유지합니다. 폴더·DRT가 없어지거나 0바이트면 다시 작업 대기로 표시합니다.
   작업은 대기열에서 한 번에 하나씩 실행합니다. 기존 결과의 `analysis.json`과 `resolve_result.json`이 일치하는
   프로젝트 생성 기록도 읽습니다. 상태는 생성 기록 기준이며, 외부에서 프로젝트를 삭제했는지 실시간 조회하지는 않습니다.
6. 원본 옆 `fin` 폴더에 같은 씬 번호의 `S12_2D_4K.mov/mp4`가 있으면 **4K DI 작업완료 · 컨펌전**입니다.
   원본 자체가 `fin` 안에 있으면 같은 폴더를 확인합니다. 형식·2K/4K 판정은 파일명·확장자 기준이며
   모든 파일의 실제 해상도나 렌더 완료 여부를 검사하는 것은 아닙니다.
7. **컨펌완료로 변경** 버튼으로 승인하고, 같은 버튼으로 **컨펌전**으로 되돌릴 수 있습니다.
   4K 후보가 여러 개면 컨펌할 파일을 선택합니다. 파일 추가·경로·크기·수정 시각 변경을 감지하면 다시 컨펌전이 됩니다.
   컨펌은 영상에 쓰지 않고 로컬 DB에만 기록합니다.

프로젝트 루트·컨펌·작업 기록·썸네일은 기본 `%LOCALAPPDATA%/ResolveCut/webapp`에 저장합니다.
`RESOLVE_CUT_WEB_DATA` 또는 `web --data-dir <폴더>`로 별도 저장소를 쓸 수 있습니다. 개인 경로·DB는 공개하지 마세요.
관리 화면은 루프백만 수신하며 외부 Origin·Host와 토큰 없는 변경 요청을 차단합니다.
내부망 공유 화면은 로그인·프로젝트별 권한으로 분리합니다. 공개 인터넷용 서버로 배포하지 마세요.
브라우저 탭을 닫아도 서버는 유지됩니다. **웹앱 종료** 버튼은 대기·진행 중 작업이 없을 때 서버를 종료합니다.
재시작 시 중단된 작업의 프로젝트를 삭제하거나 자동 재처리하지 않고 기록을 보존합니다.

### 원본 길이와 작업 상태 정리 — v0.15.0

원본 아래에 **시:분:초** 길이를 표시합니다. MOV·MP4가 함께 있으면 각 후보의 길이를 표시하고 선택한 영상의 길이를 보여 줍니다.
FFprobe로 영상 길이를 뒤에서 읽고 로컬에 캐시하므로 첫 화면을 기다리게 하지 않습니다. 처음에는 ‘길이 확인 중’이 표시될 수 있습니다.
파일 크기·수정 시각이 바뀌면 다시 측정합니다. 측정 실패는 0초로 표시하지 않고 ‘길이 확인 불가’로 표시합니다.

실행이 끝난 작업은 프로젝트 생성 기록만으로 작업중으로 남기지 않습니다. 원본에 대응하는 유효한 DRT가 모두 사라지면
**작업 대기**로 돌아갑니다. 마지막 실행의 실패·결과 없음 메시지와 상세 기록은 남깁니다. 실행·대기 중 상태는 유지합니다.
DRT 존재 검사는 파일 존재·크기·완료 기록 기반이며 Resolve 프로젝트 DB의 삭제나 DRT 전체의 재생 가능성을 검증하지 않습니다.

씬의 **작업 상태 초기화**는 이전 작업 표시와 기존 결과 연결을 정리합니다. 원본·DRT·Resolve 프로젝트·4K 파일·컨펌을 지우지 않습니다.
이전 작업과 초기화 이력은 보관하고, 기존 결과 폴더를 계속 읽어 작업중으로 되돌아오는 것을 막습니다. 새 실행 결과는 다시 표시합니다.
4K/컨펌 상태는 유지되므로 4K가 있으면 컨펌전·컨펌완료 표시를 우선합니다.
실행·대기 중 작업, 공유 연결 오류, 다른 사용자의 동시 변경이 있으면 초기화를 거절합니다. 중단 예약은 먼저 담당자 확인 후 해제하세요.

공유 폴더를 연결한 팀은 초기화가 다른 PC에도 반영됩니다. **모든 작업 PC를 v0.15.0 이상으로 업데이트**해야 새 초기화 규칙을 동일하게 적용합니다.
보기/컨펌용 HTTPS 리뷰 화면에는 길이를 표시하되 작업 상태 초기화 권한은 제공하지 않습니다.

### 각자 자기 PC에서 작업하고 상태만 공유하기 — 권장

같은 서버/NAS의 영상 폴더를 쓰는 팀은 **공유 폴더 연결**을 사용하세요.
각자 자기 PC의 **http://127.0.0.1:8970** 으로 접속하고, 작업 실행은 버튼을 누른 PC의 Resolve에서만 수행합니다.
다른 PC에 접속할 주소·웹 담당자 계정·인증서·추가 방화벽 등록은 필요 없습니다. 기존 서버 폴더 접근 권한을 사용합니다.

1. 각 PC에 최신 Resolve Cut을 설치하고 로컬 웹앱을 실행합니다.
2. 같은 서버의 **같은 영상 루트 폴더**를 프로젝트로 등록합니다. 드라이브 문자가 달라도 실제 공유 폴더가 같아야 합니다.
3. 프로젝트의 **공유 폴더 연결**을 한 번 누르고 기록에 표시할 담당자 이름을 입력합니다.
4. 이후에는 평소처럼 자기 로컬 웹에서 작업합니다. 다른 PC의 작업 단계·담당자·프로젝트 생성 기록과 컨펌 변경이 수 초 간격으로 반영됩니다.

서버 루트의 `.resolve-cut-team`에 작은 JSON 상태·컨펌 이력과 잠금 파일만 보관합니다. 등록 DB·실행 로그·인증 정보는 각 PC에 남으며,
영상이나 Resolve 프로젝트 DB를 동기화하지 않습니다. Resolve 프로젝트가 상대 PC에 자동으로 열리는 기능은 아닙니다.
상대 PC가 꺼져도 서버가 켜져 있으면 마지막 공유 기록을 볼 수 있습니다. 각 PC의 자동 시작은 기존 설정을 유지합니다.
공유 사용자는 이 폴더의 읽기·쓰기 권한이 필요합니다. 담당자 이름은 기록용 표시 이름이며 로그인 신원 인증은 아닙니다.
팀 내 접근 제어는 Windows/서버 공유 권한으로 관리하세요. 별도 보기 전용 웹 계정이 필요하면 아래 선택 기능을 이용합니다.

동시 컨펌은 버전을 비교하고, 같은 씬은 작업 예약을 공유하여 중복 실행을 막습니다. 다른 씬은 각 PC에서 병렬 작업할 수 있습니다.
응답이 2분 이상 끊긴 예약은 자동 삭제하지 않습니다. 실제 담당자에게 작업 중단을 확인한 뒤 **중단 확인 후 해제**를 누르세요.
살아 있는 작업의 파일 잠금이 확인되면 해제하지 않습니다. 네트워크 단절·서버 재시작 등에서는 담당자와 확인이 필요합니다.
공유 연결 오류 때는 경고를 표시하고 새 공유 작업·컨펌 저장을 중단합니다. 연결 오류를 저장 성공으로 표시하지 않습니다.

첫 연결에서 새 공유 기록을 만들 때만 기존 유효 컨펌을 옮깁니다. 이미 공유 기록이 있으면 그것을 기준으로 합니다.
**공유 연결 해제**는 이 PC만 해제하고 현재 컨펌을 로컬에 보존합니다. 다른 PC의 연결·공유 이력은 지우지 않습니다.
공유 폴더를 삭제하거나 수동 편집하지 마세요. SMB 파일 잠금을 지원하는 서버에서 사용하며 클라우드 파일 동기화 폴더용은 아닙니다.
현재 실시간 진행 공유는 **로컬 웹에서 실행한 작업**에 적용됩니다. 별도로 직접 실행한 CLI 작업은 실시간 단계 공유 대상이 아니며,
공유 폴더의 완료 결과와 4K 파일을 통한 상태 확인은 기존대로 수행합니다.

### 내부 네트워크 공유 · 담당자 컨펌 — 브라우저 리뷰 전용 선택 기능

작업 PC 한 대를 호스트로 사용하며, 다른 사용자는 브라우저만 있으면 됩니다. 리뷰용 PC에는 Resolve·CLI 설치가 필요 없습니다.
원본은 로컬 또는 호스트가 읽을 수 있는 NAS/공유 폴더에 두고, 프로젝트 DB는 호스트의 로컬 AppData에 유지합니다.
서버 공유 폴더에 EXE를 놓는 것만으로 웹앱이 서버 장비에서 실행되지는 않습니다. 호스트 PC와 영상 서버가 켜져 있어야 합니다.

1. 관리 화면 왼쪽 아래 **브라우저 리뷰 공유 · 선택**을 엽니다.
2. 기본 포트 **8971**로 공유를 켭니다. 화면에 `https://<작업PC의 사설IP>:8971` 주소와 인증서 지문이 표시됩니다.
3. **방화벽 설정 파일** 버튼으로 만든 파일을 관리자 PowerShell에서 한 번 실행합니다.
   호스트 실행 파일·해당 TCP 포트·개인 네트워크·LocalSubnet만 허용합니다. 전체 방화벽을 끄거나 공유기 포트 포워딩을 하지 않습니다.
   수동 CLI/GUI 등 호스트 실행 파일이나 포트를 바꿨다면 방화벽 파일을 다시 생성하세요.
   다른 사내 서브넷/VLAN의 사용자라면 네트워크 관리자가 필요한 대역을 별도로 검토해야 합니다.
4. 담당자 아이디, 권한(**보기만 / 조회+컨펌**), 공유할 프로젝트를 선택해 계정을 만듭니다.
   비밀번호를 비우면 임의의 강한 비밀번호를 생성해 한 번 보여 줍니다. 담당자에게 주소·아이디·비밀번호를 따로 전달하세요.
   초기 계정·기본 비밀번호·자동으로 공유되는 프로젝트는 없습니다.
5. 담당자는 HTTPS 주소로 접속해 로그인합니다. 자체 서명 인증서이므로 첫 접속 시 관리 화면의 SHA-256 지문과 확인해야 합니다.
   브라우저의 인증서 검사를 전체적으로 끄지 마세요. IP 변경·인증서 갱신 시 다시 확인합니다.
6. 상태·썸네일은 4초 간격으로 다시 확인합니다. 컨펌 변경은 같은 DB에 기록되어 작업 PC 화면에도 반영됩니다.
   누가 언제 컨펌을 바꿨는지 기록하고, 다른 사용자가 먼저 변경했거나 4K 파일이 바뀌면 오래된 화면의 변경을 거절합니다.

공유 화면에는 원본의 절대 경로, 작업 로그, 보정 실행, 프로젝트 등록·수정·삭제, 자동 시작 관리 기능이 없습니다.
허용한 프로젝트의 상태·파일명·썸네일·컨펌만 제공합니다. 전체 원본/4K 재생·파일 다운로드·각 PC의 독립 작업 DB 통합 기능은 아닙니다.
계정을 중지하거나 같은 아이디의 비밀번호·권한을 재설정하면 기존 로그인이 해제됩니다. 세션은 최대 8시간입니다.
공유 설정은 기본 꺼짐이며, 켜 둔 호스트는 기존 자동 시작 시 공유 화면도 다시 실행합니다.
비밀번호 해시·세션·컨펌 기록·TLS 개인 키는 호스트에만 보관하고 GitHub에 올리지 않습니다.
브라우저·다른 PC의 실제 접속 확인은 각 환경에서 별도로 수행하세요.

### Windows 자동 시작 — GUI를 열지 않고 접속

웹앱 왼쪽 아래 **로그인 시 자동 시작 켜기**로 등록하고, 같은 버튼으로 해제할 수 있습니다.
CLI에서도 실행할 수 있습니다.

```powershell
.\ResolveCutCLI.exe web-startup enable --start-now
.\ResolveCutCLI.exe web-startup status
.\ResolveCutCLI.exe web-startup disable
```

현재 Windows 사용자 계정의 로그인 자동 시작 항목(`HKCU`의 `ResolveCutWeb`)만 사용하므로 관리자 권한은 필요 없습니다.
PC 재부팅 후 **Windows 로그인 시** 창 없는 서버가 시작됩니다. GUI 창·브라우저·Resolve는 자동으로 열지 않으며,
서버가 준비되면 **http://127.0.0.1:8970** 으로 접속합니다. 로그인 전 시스템 서비스는 아닙니다.
CLI ZIP의 `ResolveCutWeb.exe`와 `_internal`을 포함한 폴더 전체를 유지하세요. 설치 파일을 옮겼으면 다시 등록합니다.
다른 PC에는 자동 등록하지 않습니다. 각 사용자가 원할 때 해당 PC에서 한 번 켭니다.
해제는 다음 로그인부터 적용되며 현재 서버는 계속 실행됩니다. 서버를 종료해도 등록 자체는 해제되지 않습니다.
Windows 시작 앱 설정이나 조직 정책이 차단한 경우 해당 설정을 사용자가 확인해야 합니다.

자동 시작 명령과 경로는 `%LOCALAPPDATA%/ResolveCut/web-startup.json`에 기록합니다.
자동 시작은 서버만 띄우며, 재시작 전에 남은 대기 작업은 중단 기록으로 남기고 자동으로 실행하지 않습니다.
다시 처리할 씬은 사용자가 실행 버튼을 눌러야 합니다. 다른 자동 시작 항목은 수정하지 않습니다.

### 프로젝트 수정·등록 삭제

프로젝트를 선택하면 오른쪽 위에 **프로젝트 수정**, **등록 삭제** 버튼이 표시됩니다.

- **수정:** 이름·영상 루트·전체 씬 수를 변경합니다. 이름·씬 수만 바꾸면 컨펌은 유지하고,
  루트가 바뀌면 기존 컨펌을 초기화합니다. 이전 루트의 작업 기록을 새 영상의 프로젝트 생성 근거로 재사용하지 않습니다.
- **등록 삭제:** 웹앱의 프로젝트 등록만 제거합니다. 원본 영상·`fin`·DRT·Resolve 프로젝트를 삭제하지 않습니다.
  작업·컨펌 기록은 로컬 DB에 보관하며 같은 루트를 다시 등록하면 새 등록으로 시작합니다.
- 대기·진행 중인 작업이 있으면 수정·삭제를 차단합니다. 모든 변경은 등록된 로컬 DB에만 적용됩니다.

AI 연동은 공식 [Codex 비대화형 실행](https://learn.chatgpt.com/docs/non-interactive-mode)과
[Claude Code 비대화형 실행](https://code.claude.com/docs/en/headless)의 구조화된 응답을 사용합니다.
AI에 화면·셸 작업을 맡기지 않으며 Resolve 제어는 기존 Blackmagic 공식 API 워크플로만 사용합니다.

## 처리 단계 — v0.9.0부터 기본 1단계

GUI와 CLI 모두 특별한 요청이 없으면 **1단계 빠르게**로 진행합니다. 필요할 때 2·3단계로 변경할 수 있습니다.

| 단계 | 피부 측정·탐색 | 추천 |
|---|---|---|
| 1단계 빠르게 | 세 표본, 얼굴 중심, RGB·Hue 반복 탐색 축소 | 일정한 색감·광원, 기존 검출로 충분했던 씬 |
| 2단계 밸런스 | 세 표본, 얼굴 실패 시 손·팔 등 피부색 후보까지 | 일부 역광·가림·색 변화가 있는 씬 |
| 3단계 꼼꼼히 | 다섯 표본, 작은 피부색 내부 후보까지, 전체 반복 탐색 | 색과 조명이 크게 달라지는 어려운 씬 |

RGB 탐색 횟수 / 최대 Hue 후보 수 / 후보별 헤드룸 검사 수는 각각 **7/4/3, 10/8/5, 14/12/8**입니다.
1·2단계는 무조건 강하게 보정하는 대신 탐색량을 줄입니다. 실제 시간 차이는 영상과 PC에 따라 달라집니다.
컷 감지·9노드·Auto Color 보존·RGB 한도와 최종 다섯 표본 검사는 모든 단계에서 유지합니다.
최종 검사에서 Hue가 품질 한도를 넘으면 RGB 상태로 복구해 재검사하고, 그 상태도 실패하면 완료하지 않습니다.

GUI: 처음에 **1단계 빠르게**가 선택되어 있습니다. 영상 입력 후 바로 시작하거나 2·3단계로 바꿉니다.
CLI: `analyze`, `run`, `apply`에 `--level 1`, `--level 2`, `--level 3` 중 하나를 지정합니다.
생략하면 대화형 터미널과 자동 실행 모두 기본 1단계입니다. 일괄 처리에도 선택한 한 단계를 적용합니다.
분석 폴더의 `analysis.json.processing_level`과 최종 보고서의 `processing_level`, `processing_settings`에 실제 단계를 기록합니다.
CLI `apply`에서는 다시 지정할 수 있습니다. GUI가 복사한 콘솔 명령에도 선택한 단계가 포함됩니다.

AI에게도 단계를 말하지 않으면 **1단계로 바로 진행**하도록 요청할 수 있습니다. 에이전트는 선택 질문 없이
`--level 1`을 전달합니다. 2·3단계를 요청하면 해당 작업에 적용하며, 별도 후속 작업의 기본은 다시 1단계입니다.

```powershell
.\ResolveCutCLI.exe run 'D:\media\input.mp4' --level 1
.\ResolveCutCLI.exe run 'D:\media\input.mp4' --level 2
.\ResolveCutCLI.exe run 'D:\media\input.mp4' --level 3
```

## 포터블 다운로드 — Python 설치 없이 실행

[최신 GitHub Release](https://github.com/stvois/resolve-cut/releases/latest)의 **Assets**에서 받으세요.
`Code → Download ZIP`과 Releases의 `Source code (zip)`은 소스 코드이며 포터블 실행 파일이 아닙니다.

| 사용 방식 | 다운로드 | 실행 방법 |
|---|---|---|
| GUI | [ResolveCut-GUI-Windows-x64.exe](https://github.com/stvois/resolve-cut/releases/latest/download/ResolveCut-GUI-Windows-x64.exe) | EXE 하나를 원하는 폴더에 저장한 뒤 더블클릭 |
| CLI | [ResolveCut-CLI-Windows-x64.zip](https://github.com/stvois/resolve-cut/releases/latest/download/ResolveCut-CLI-Windows-x64.zip) | ZIP을 **폴더 전체로 압축 해제**한 뒤 아래 명령 실행 |

두 배포본은 Windows x64용이며 Python·NumPy·FFmpeg·ffprobe·기본 DRX·zstd DLL을 포함합니다.
Python이나 FFmpeg를 별도로 설치하지 않아도 됩니다. **Resolve Studio 21.2 이상은 기존 설치본을 사용**합니다.
Resolve에서 External scripting = Local을 확인하세요. 영상명 기반의 새 프로젝트를 영상마다 자동 생성합니다.

CLI는 압축 해제한 `ResolveCut-CLI-Windows-x64` 폴더에서 PowerShell을 열어 실행합니다.

```powershell
.\ResolveCutCLI.exe --help
.\ResolveCutCLI.exe doctor
.\ResolveCutCLI.exe run 'D:\media\input.mp4' --output 'D:\exports'
```

CLI의 `ResolveCutCLI.exe`만 빼내지 말고 `ResolveCutWeb.exe`·`_internal` 폴더와 함께 유지하세요.
GUI EXE는 하나만 이동해도 되며, 실행 시 내부 파일을 임시 폴더에 풉니다.
Releases의 `SHA256SUMS.txt`로 다운로드한 파일의 SHA-256을 비교할 수 있습니다.
동봉한 FFmpeg의 GPL 라이선스·빌드 정보는 [THIRD_PARTY_NOTICES.md](https://github.com/stvois/resolve-cut/blob/main/THIRD_PARTY_NOTICES.md)에 있고,
해당 FFmpeg 소스 아카이브도 같은 Release에서 받을 수 있습니다. 공개 배포 파일은 코드 서명되지 않았습니다.

## AI에게 설치·연결 확인 요청

Resolve가 이미 설치된 Windows 10/11 64비트 PC에서 아래 문구를 복사해 요청하세요.
최신 포터블 CLI를 사용하므로 Python·FFmpeg를 따로 설치할 필요가 없습니다.
Resolve Studio 21.2 이상을 실행하고 **External scripting = Local** 설정은 사용자가 직접 확인해야 합니다.

```text
https://github.com/stvois/resolve-cut 설치하고
리졸브 CLI 연결 확인과 웹앱 자동 시작까지 설정해줘.

저장소의 AGENTS.md와 README.md를 먼저 읽고 따라줘.
GitHub Releases의 최신 Windows x64 포터블 CLI를 우선 사용해줘.
ZIP은 ResolveCutWeb.exe와 _internal을 포함해 폴더 전체를
계속 사용할 고정된 설치 폴더에 압축 해제하고,
배포된 체크섬으로 다운로드 파일도 확인해줘.
압축 해제한 설치 폴더에서 ResolveCutCLI.exe setup-agent를 실행해
새 채팅 호출용 스킬과 CLI 위치를 이 컴퓨터에 등록해줘.

화면 조작 없이 CLI와 Blackmagic 공식 API만 사용해줘.
ResolveCutCLI.exe --help와 doctor를 실행해서
실행 경로, FFmpeg/ffprobe, DRX 템플릿,
Resolve 버전과 현재 프로젝트 이름을 알려줘.

이 PC의 현재 Windows 사용자 계정에 웹앱 자동 시작을 등록해줘.
먼저 기존 서버·자동 시작 설정이 있으면 포트와 데이터 폴더를 확인해서 유지해줘.
그 설정으로 설치한 CLI의 web-startup enable --start-now를 실행하고
(필요하면 --port와 --data-dir 지정), web-startup status에서
enabled/registered 상태와 표시된 접속 주소의 /health 응답을 확인해줘.
기본 주소는 http://127.0.0.1:8970 이야.
진행 중인 작업이 있으면 서버를 강제 종료하지 마.
GUI 창이나 브라우저를 대신 열지 말고, 접속 주소를 알려줘.
자동 시작은 Windows 로그인 후 서버만 실행하는 것으로 설정하고,
재부팅 검증을 실제로 하지 않았다면 했다고 말하지 마.

이번에는 설치·연결 확인·웹앱 자동 시작 설정까지만 하고,
영상 분석·보정·프로젝트 생성은 시작하지 마.
Resolve 연결이 안 되면 원인을 보고하고,
가능한 웹앱 설치·자동 시작 설정은 별도로 마쳐줘.
사용자가 직접 해야 하는 설정이 있으면 안내해줘.
```

`--help`와 `doctor`만 실행할 때는 처리 단계가 필요하지 않습니다.
연결 확인 성공은 실제 보정 검증과 구분합니다. 영상 변환은 별도 요청부터 시작하고, 단계 생략 시 1단계입니다.
위 문구는 해당 PC·사용자 계정의 자동 시작 등록도 요청합니다. 다른 PC에서는 각자 한 번 실행해야 하며,
등록 완료·현재 HTTP 접속 확인과 실제 재부팅 후 실행 검증을 구분합니다.

## 새 채팅에서 짧게 호출하고 씬 번호로 작업

최신 CLI를 고정된 설치 폴더에 압축 해제한 후 **한 번만** 등록합니다. Python 설치는 필요 없습니다.

```powershell
.\ResolveCutCLI.exe setup-agent
```

Codex 사용자 스킬 폴더(`CODEX_HOME/skills`, 기본 `~/.codex/skills`)에 `resolve-cut`을 등록하고,
CLI 경로와 씬 저장소는 이 PC의 `%LOCALAPPDATA%/ResolveCut/settings.json`에 보관합니다.
다른 프로젝트의 사용자 지침은 수정하지 않습니다. 스킬이 새 채팅에 나타나지 않으면 앱을 다시 시작하세요.
자연어 호출은 이 스킬을 읽는 Codex 환경에서 지원하며, 모든 AI 앱의 공통 명령어는 아닙니다.

새 채팅에서 **“리졸브컷 사용해줘”**, **“Use Resolve Cut”**, **“ResolveCut”** 중 하나로 시작하세요.
연결 확인 후 첫 영상 경로를 알려주면 됩니다. 호출만으로 이전 영상의 보정을 다시 시작하지 않습니다.

예: 첫 원본이 `D:\media\project\s12\S12.mov`이면 작업 성공 후 저장소를 `D:\media\project`로 기억합니다.
그다음 **“s21”**, **“21씬”**이라고 하면 그 저장소의 `s21`/`S021` 등 번호가 일치하는 폴더에서 원본을 찾습니다.
특별한 단계 요청이 없으면 1단계로 처리합니다. 새 영상 경로로 프로젝트를 바꾸면 저장소도 그 경로에 맞춰 갱신합니다.

```powershell
.\ResolveCutCLI.exe context show
.\ResolveCutCLI.exe context set 'D:\media\project'
.\ResolveCutCLI.exe scene s21       # 원본 경로만 확인, Resolve 연결 없음
.\ResolveCutCLI.exe run s21         # 기본 1단계, 영상별 새 프로젝트
.\ResolveCutCLI.exe run s21 --level 3
```

씬 폴더 아래를 검색하되 `drt`·`drx`·렌더·캐시 폴더는 제외합니다. 씬 폴더나 원본이 여러 개면 자동 선택하지 않고
후보를 안내하므로 사용할 파일 경로를 지정하세요. 저장소를 추론할 수 없는 폴더 구조에서는 `context set`으로 지정합니다.
설치 폴더를 옮기거나 최신 버전을 다른 폴더에 풀었다면 그 폴더에서 `setup-agent`를 다시 실행하세요.
로컬 설정과 개인 영상 경로는 GitHub에 업로드하지 않습니다.

## 다른 컴퓨터에서 CLI 설치

소스 실행 / 개발자용 안내입니다. 포터블 사용자는 위 다운로드 안내만 따르면 됩니다.

**Resolve가 이미 설치된 Windows 10/11 64비트 사용자를 위한 안내입니다.**
보정 자동화에는 외부 스크립팅을 지원하는 **Resolve Studio 21.2 이상**이 필요합니다.
기존 Resolve를 사용하며, 이 저장소에는 Resolve 설치 프로그램이 포함되지 않습니다.

### 1. Resolve 준비 — 사용자가 직접 확인

- Resolve를 실행합니다. 새 프로젝트의 기본 색 관리가 **SDR Rec.709**인지 확인하세요.
- `--current-project`로 기존 프로젝트에 적용할 때만 대상 SDR Rec.709 프로젝트를 직접 엽니다.
- Preferences → System → General의 **External scripting = Local**을 확인합니다.
  이미 Local이면 변경할 필요가 없습니다. 변경했다면 해당 버전의 안내에 따라 재시작합니다.

### 2. 도구 설치

Git과 64비트 Python 3.11이 준비된 PowerShell에서 실행합니다.
Python은 3.10 이상을 지원하며, 아래 예시는 3.11을 사용합니다.

```powershell
git clone https://github.com/stvois/resolve-cut.git
Set-Location resolve-cut
py -3.11 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements-resolve-cut.txt
```

FFmpeg와 ffprobe가 이미 PATH에 있으면 그대로 사용합니다. 없으면 [FFmpeg 공식 다운로드 안내](https://ffmpeg.org/download.html)를
통해 Windows용 같은 빌드의 **ffmpeg.exe와 ffprobe.exe 둘 다** 준비해 저장소의 `bin` 폴더에 넣으세요.
`libzstd.dll`과 라이선스는 저장소에 포함돼 있습니다. 가상 환경 활성화는 필요 없습니다.

### 3. 연결 확인 후 작업

```powershell
.\resolve_cut.cmd doctor
.\resolve_cut.cmd run 'D:\media\input.mp4' --output 'D:\exports'
```

`doctor`에서 **FFmpeg/ffprobe 경로**, **template_exists: true**, **resolve_version 21.2 이상**,
**현재 project 이름**을 확인한 뒤 `run`합니다. 기본적으로 영상명 기반의 새 프로젝트를 생성합니다. `doctor` 성공이 실제 보정 검증까지 뜻하지는 않습니다.
처음에는 짧은 영상으로 확인하세요. 완료 결과는 새 폴더의 `timeline.drt`와 `resolve_result.json`에 저장됩니다.
영상명 기반의 새 프로젝트에 타임라인·미디어 참조·Gallery 스틸이 추가됩니다. 기존 프로젝트에는 추가하지 않습니다.

설치 후 에이전트에게는 다음처럼 요청하면 됩니다.

> 리졸브 CLI로 작업해줘. 원본: `D:\media\input.mp4`, 결과 폴더: `D:\exports`, 새 프로젝트: `My Resolve Cut`

연결되지 않으면 Resolve 실행 여부·Studio 버전·Local 설정을 먼저 확인하세요. 현재 프로젝트 모드는 프로젝트가 열려 있어야 합니다.
무료판이나 지원하지 않는 버전에서 외부 API가 작동한다고 가정하지 않습니다.

<details>
<summary>비표준 SDK 설치 경로 / 실행 환경 / 배포본 안내</summary>

표준 SDK는 Resolve 설치본의 아래 폴더에서 읽으며 별도로 재배포하지 않습니다.
경로를 자동 감지하지 못할 때만 **실제 존재하는 경로**로 환경 변수를 지정하세요.

```powershell
$env:RESOLVE_SCRIPT_API = 'C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting'
$env:RESOLVE_SCRIPT_LIB = 'C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll'
.\resolve_cut.cmd doctor
```

`resolve_cut.cmd` 실행 순서는 `RESOLVE_CUT_PYTHON` → 저장소 `.venv` → 폴더형 CLI 배포본 → PATH의 `python`입니다.
다른 Python은 `$env:RESOLVE_CUT_PYTHON = 'C:\path\python.exe'`로 지정할 수 있습니다.
단일 GUI EXE는 CLI 설치본이 아닙니다. 폴더형 `ResolveCut8` 배포본은 `_internal`을 포함해 폴더 전체를 옮깁니다.
소스 Git에는 빌드 EXE나 큰 FFmpeg 실행 파일이 포함되지 않습니다.

</details>

**기능 범위:** 이 CLI는 실행 중인 Resolve에 연결합니다. 실제 Cleanup Node Graph 메뉴 실행과
기존 타임라인용 Cleanup 버튼은 현재 구현돼 있지 않습니다. 2번 노드의 스킨톤 기준 전체 Hue 회전은 지원합니다.
새 9노드에는 저장된 정리 배치를 적용합니다. Resolve 제어는 공식 API이며 DRX 구성은 로컬 파일 변환입니다.

## GUI 실행 (사용자가 직접 실행할 때)

GUI: **`dist/ResolveCut-8Nodes.exe`**를 더블클릭합니다. 이 EXE 하나만 복사하거나 이동해도 실행됩니다. Python·FFmpeg·ffprobe·기본 DRX·DRX 처리 DLL이 포함되며 시작 시 내부 파일을 임시 폴더에 자동으로 풉니다. 기존 실행 중인 EXE는 덮어쓰지 않았습니다.

1. Resolve를 실행합니다. 프로젝트 이름을 비우면 **영상명 기반의 새 프로젝트**가 기본입니다.
2. MOV/MP4 파일을 하나 또는 여러 개 드래그합니다. 결과 폴더는 비워두면 원본 경로의 `drt`를 사용합니다. 여러 영상은 각각 별도 프로젝트에 적용합니다.
3. **컷 분석 + DRT 자동 만들기**를 한 번 누르면 컷 분석 → 9노드 생성 → `timeline.drt` 저장까지 자동 진행합니다. 분석 후 두 번째 버튼을 누를 필요가 없습니다.
4. **영상명 기반의 새 프로젝트 안에 타임라인·미디어 참조·Gallery 스틸이 추가됩니다.** 자동 이름이 겹치면 번호를 붙입니다. 한 영상의 이름을 직접 지정할 수도 있으며, 이때 같은 이름이 있으면 중단합니다. 현재 프로젝트에 적용하려면 체크박스를 명시적으로 선택하세요. 분석 도중 프로젝트가 바뀌면 자동 적용을 중단하며 저장된 분석 결과는 남깁니다. 오른쪽 **9노드 DRT 만들기** 버튼은 마지막 분석 결과에 선택한 대상 모드를 적용합니다.
5. 다른 프로젝트에 가져올 때는 결과 폴더의 **`timeline.drt`**를 파일 → 가져오기 → 타임라인으로 가져옵니다. 컷·9노드·이름·연결·오토밸런스가 함께 들어옵니다. 영상 파일 자체는 포함하지 않으므로 원본 경로를 유지하거나 재연결해야 합니다.

새 프로젝트 전환 전 현재 프로젝트를 저장합니다. 저장이 실패하면 전환하지 않습니다. 작업이 끝나면 새 프로젝트를 저장하고 열린 상태로 유지합니다. 실패해도 기존 프로젝트로 자동 적용하지 않으며, 생성된 빈 프로젝트나 부분 작업은 삭제하지 않습니다.

외부 스크립팅 연결 대신 **Resolve 콘솔 명령 복사** → Workspace → Console → Python에서 실행할 수도 있습니다. 복사한 명령에는 선택한 새 프로젝트 이름 또는 현재 프로젝트 모드가 포함됩니다. XML은 중간 편집점 파일이고, 노드까지 포함한 최종 가져오기 파일은 DRT입니다. 같은 결과를 다시 처리하면 `timeline_2.drt`처럼 별도 파일로 저장합니다.

## CLI

작업 폴더의 PowerShell에서:

```powershell
.\resolve_cut.cmd doctor
.\resolve_cut.cmd analyze "D:\media\input.mov" --output "D:\exports"
.\resolve_cut.cmd run "D:\media\input.mp4" --output "D:\exports" --project-name "My Resolve Cut" --threshold auto --minimum 12
.\resolve_cut.cmd apply "D:\exports\input_날짜_시간" --project-name "My Resolve Cut Retry"
.\resolve_cut.cmd gui
```

새 CLI 배포본은 `dist/ResolveCut8/ResolveCutCLI.exe`입니다. CLI를 이동할 때는 `dist/ResolveCut8` 폴더 전체를 함께 보관해야 합니다. GUI 단일 EXE와는 별개입니다. 기존 `resolve_cut.cmd`는 새 CLI를 우선 사용합니다. Python 환경에서는 `python -m resolve_cut_tool`로도 실행할 수 있습니다.

### 자동 컷 기준과 경계 검증 — v0.4.0

기본 `--threshold auto`는 영상마다 변화량 분포에서 최소 변화 기준을 계산합니다.
고정된 FFmpeg `scene > 0.32`만으로 판단하지 않습니다. GUI의 컷 감지 입력도 기본값이 `auto`입니다.

1. 원본의 모든 프레임을 작은 RGB 영상으로 디코딩합니다. 전체 화면과 중앙 영역의 변화량을 함께 비교해
   검은 테두리·뷰파인더 오버레이에 의한 희석을 줄입니다. 중앙 영역만을 실제 화면 영역으로 단정하지는 않습니다.
2. 영상별 90백분위 움직임과 중앙값으로 변화 기준을 정하고, 주변 0.25초 정도의 움직임 대비
   급격한 변화인지 확인합니다. 연속 팬·줌·빠른 동작은 컷으로 오인하지 않도록 거릅니다.
3. 후보 앞뒤의 변화가 지속되는지 확인합니다. 약 0.2초 이내의 짧은 암전/백색 프레임은
   복귀 화면의 차이·상관도를 비교해 같은 샷의 플래시라면 앞뒤 경계를 제외합니다.
   암전 뒤에 다른 화면이 나오는 실제 전환은 유지합니다.
4. 최소 컷 길이를 적용하고 근거가 약한 경계와 제외된 검토 후보를 기록합니다.

```powershell
.\resolve_cut.cmd run 'D:\media\input.mov'
.\resolve_cut.cmd analyze 'D:\media\input.mov' --threshold auto
# 수동 FFmpeg scene 기준을 사용할 때도 플래시/시간 검증 수행
.\resolve_cut.cmd analyze 'D:\media\input.mov' --threshold 0.15
```

숫자를 직접 지정하면 FFmpeg scene 후보를 사용한 뒤 동일한 시간 검증을 적용합니다.
자동 모드의 `calibrated_content_floor`는 내부 RGB 변화량이므로 FFmpeg scene 값과 직접 비교하지 마세요.

`analysis.json`과 별도 `cut_detection.json`에 요청한 설정, 실제 자동 기준, 확정 경계,
제외한 플래시, 최소 길이로 합친 후보, 검토 후보가 기록됩니다. `resolve_result.json`에서도 해당 보고서를 참조합니다.
확정 경계의 근거가 약하면 컷 경고를 남깁니다. 검토 후보는 자동 분할에서 제외된 지점이며 사람이 확인할 수 있습니다.

개선 검증에서는 S23의 기본값 결과 15컷과 수동 저임계값 결과 30컷을 비교했습니다.
자동 검출은 확인된 실제 경계를 포함한 25컷으로 나누고 같은 샷의 셔터 깜빡임 5구간을 제외했습니다.
프레임 번호를 코드에 넣지 않았으며, 공개 테스트는 합성 영상만 사용합니다.

이 검증은 의미 기반 장면 이해가 아닌 휴리스틱입니다. 모든 영상의 정답을 보장하지 않으며,
느린 디졸브·와이프, 매우 비슷한 샷, 플래시 중 실제 편집은 보고서와 원본을 함께 검토해야 합니다.
현재 열린 프로젝트나 이전 결과를 덮어쓰지 않고 영상별 새 프로젝트·작업 폴더를 만듭니다.

### 저장 위치 기본값 — v0.3.1

`--output`을 생략하면 **각 원본 영상이 있는 폴더 안에 `drt` 폴더를 만들어** 저장합니다.
예를 들어 `D:\media\Scene.mov`는 `D:\media\drt\Scene_날짜_시간\timeline.drt`에 저장됩니다.
분석 정보·DRX·보고서도 같은 작업 하위 폴더에 보관하며 기존 결과는 덮어쓰지 않습니다.
여러 폴더의 영상을 처리하면 각 영상의 부모 폴더마다 `drt`를 사용합니다.

```powershell
.\resolve_cut.cmd run 'D:\media\Scene.mov'
.\resolve_cut.cmd run 'D:\media'
# 저장 위치를 직접 지정하면 해당 경로를 우선 사용
.\resolve_cut.cmd run 'D:\media\Scene.mov' --output 'D:\exports'
```

GUI도 **결과 폴더를 비워두면** 동일하게 동작하며 직접 선택하거나 입력한 경로가 있으면 그곳에 저장합니다.
`analyze`도 같은 기본 위치를 사용합니다. 기존 분석에 적용하는 `apply`는 그 분석 폴더에 DRT를 저장합니다.

### 프로젝트 대상 선택 — v0.2.0

`run`과 `apply`는 기본적으로 **영상 파일명에서 새 프로젝트 이름을 자동 생성**합니다.
`Scene.mov`는 `Scene_ResolveCut`에 적용하며, 이미 있으면 `Scene_ResolveCut_2`처럼
번호를 붙여 새로 만듭니다. 기존 프로젝트를 자동 재사용하지 않습니다.
`run`은 여러 파일 또는 MOV/MP4 폴더를 받아 영상별 새 프로젝트를 순차 생성합니다.
폴더는 바로 안의 MOV/MP4 파일만 처리하며 하위 폴더는 검색하지 않습니다.

```powershell
# 영상마다 파일명 기반 새 프로젝트 생성
.\resolve_cut.cmd run 'D:\media\Scene.mov' 'D:\media\Other.mp4' --output 'D:\exports'
.\resolve_cut.cmd run 'D:\media' --output 'D:\exports'
# 한 영상의 새 프로젝트 이름을 직접 지정할 때
.\resolve_cut.cmd run 'D:\media\input.mp4' --output 'D:\exports' --project-name 'My Resolve Cut'
# 현재 프로젝트 사용을 명시적으로 선택할 때만
.\resolve_cut.cmd run 'D:\media\input.mp4' --output 'D:\exports' --current-project
```

새 프로젝트는 현재 프로젝트 라이브러리 폴더에 생성합니다. `--project-name`으로 직접 지정한
이름이 이미 있으면 중단합니다. 여러 영상을 처리할 때는 이 옵션을 생략해야 합니다.
전환 전 현재 프로젝트 저장이 실패하거나 생성 후 이름·고유 ID가 확인되지 않아도 중단합니다.
프로젝트 이름과 고유 ID는 `resolve_result.json`에 기록합니다. 완료 후 새 프로젝트를 저장하고
열린 상태로 유지합니다. 실패한 빈 프로젝트나 부분 작업을 자동 삭제하지 않습니다.
새 프로젝트는 Resolve 기본 프로젝트 설정을 사용하므로 기본 색 관리가 SDR Rec.709인지 확인하세요.
여러 영상을 한 프로젝트에 넣는 예외 작업은 해당 프로젝트를 열고 `--current-project`를 명시합니다.
일괄 처리 중 오류가 나면 중단하며 앞서 완료한 결과는 유지합니다.

`analyze`는 Resolve 실행 없이 컷 XML을 만듭니다. `run`은 분석과 적용을 모두 수행합니다. `apply`는 기존 분석 폴더를 사용합니다. 이전 호환용 `--strength` 인수는 받을 수 있으나 9노드 모드의 RGB 복원 강도에는 영향을 주지 않습니다. 2번은 아래의 별도 계조 분석으로 결정됩니다.

## 보정과 검증

Resolve **21.2 이상**이 필요합니다. `TimelineItem.ApplyAutoColor()`가 생성한 실제 네이티브 보정 데이터를 변경 없이 1번 노드에 배치합니다. 2번은 RGB CDL 보정을 적용하고, 3~9번은 보정 없는 기본 Corrector로 둡니다. Temperature는 3번으로 이동하며 값은 0입니다.

2번 RGB 계조 복원은 컷의 10%·25%·50%·75%·90% 위치를 실제 렌더링해 원본과 Auto Balance 결과를 비교합니다. 원본에 남아 있던 채널값이 Auto Balance 후 검정(0~1) 또는 흰색(254~255)으로 몰린 경우에만 작동합니다. 원본의 검정·흰색과 경계 8단계는 제외하며, 작은 픽셀 수의 변화는 무시합니다. 계조 복원이 필요 없으면 RGB CDL은 기본값으로 두며, 스킨톤 Hue 정렬은 별도로 판단합니다.

RGB별 Slope와 Offset을 조절해 출력 범위 안으로 들어오도록 제한된 보정을 찾습니다. Power·Saturation은 1을 유지합니다. 프레임마다 보정값을 바꾸지 않고 컷 전체에 같은 값을 적용합니다. 검정 레벨·대비·색감도 일부 달라질 수 있으며, 원본에서 이미 사라졌거나 1번에서 실제로 소실된 정보는 후단 노드로 복원할 수 없습니다. 288픽셀 폭의 다섯 프레임 표본 분석이므로 컷의 모든 프레임에 대한 복원을 보장하지 않습니다. 한도에서 남은 클리핑과 실제 계조 증가 확인 결과를 보고서에 기록합니다.

### 최종 출력 품질 검증 — v0.5.0

RGB 탐색의 하이라이트 감쇠 한도를 기존 0.16에서 최대 0.40으로 넓히되, 무조건 강하게 보정하지 않습니다.
기존 범위에서 잔여 클리핑 목표를 달성하면 추가 탐색을 하지 않습니다. 클리핑 보완이 필요 없는 컷과
이미 스킨톤 허용 범위에 있는 컷은 해당 보정값을 다시 쓰지 않습니다. 난도가 높은 특정 영상에 맞춘
프레임 번호나 전역 보정 강도는 사용하지 않습니다.
섀도 Offset은 최대 0.16, 원본 정보가 있는 중간톤의 채널별 평균 절대 변화는 8비트 20코드,
유효한 중성 검정 표본의 평균 상승은 2코드로 제한합니다. 새로 생긴 클리핑도 검사하고,
한도를 넘은 채널은 직전의 가장 좋은 안전한 값으로 복구합니다. Power·Saturation은 1입니다.
이 수치는 자동 처리의 보호 기준이며 사람이 보는 색감이나 전체 프레임 품질의 보장은 아닙니다.

RGB 보정 후와 Hue 적용 후를 구분하며, 최종 경고는 원본·Auto Balance·완성 출력을 다시 렌더링해 계산합니다.
기존 Auto Balance 클리핑이 의미 있게 검출된 경우 90% 이상 줄이는 목표와 잔여 4표본 기준을 유지합니다.
원래 잘리지 않았던 다른 위치가 Hue 후 잘리는 경우도 별도로 검출합니다. 최종 통계가 좋아져도
피부톤 오차가 남거나 피부 근거가 불충분하면 해당 사유를 계속 보고합니다.

실제 Resolve에서 3개 컷의 노드 수 9개, 요청한 이름, 직렬 연결, 활성 상태를 확인했습니다. 3~9번은 변경된 도구가 없고 CDL 값이 기본값임을 읽어 확인했습니다. 3~9번을 모두 우회해도 렌더 픽셀 차이가 0이며, 2번을 우회한 결과에서 원본 Auto Color 출력이 보존됩니다. 각 최종 DRX를 다시 내보내 이 구조를 검증합니다.

노드 배치는 Resolve 21.2에서 실제 **Cleanup Node Graph**를 실행하고 내보낸 좌표를 템플릿으로 사용합니다(윗줄 1~6번, 아랫줄 7~9번). DRX 좌표의 signed/zigzag 인코딩 오류를 수정했습니다. 보고서의 `layout_method: native_cleanup_template`은 이 배치를 적용했다는 뜻이며, `native_cleanup_executed: false`는 매 실행마다 화면 메뉴를 조작하지는 않는다는 뜻입니다. 실제 명령 실행 기록은 `templates/native_cleanup_layout.json`에 있습니다.

별도 테스트 프로젝트의 47개 컷 DRT를 재임포트해 모든 컷의 위치·이름·연결과 Auto Color 데이터 보존을 확인했습니다. 처음·중간·마지막 컷의 렌더 픽셀도 동일했습니다. 같은 그래프를 재적용하면 기존 배치가 남는 경우가 있어, 기존 배치를 수정할 때는 복제 그래프를 다시 구성한 뒤 검증합니다.

새 분석에는 `grade_mode: resolve_native_9`이 기록됩니다. 이전 결과 폴더에 동봉된 스크립트는 당시 기능이 저장되어 있으므로 새 도구로 다시 분석해 사용하세요. 이전 CDL 결과는 읽기 호환을 유지합니다.

### 2번 노드 스킨톤 인디케이터 정렬 — v0.3.0

RGB 계조 복원 다음에 **검출한 피부의 방향을 기준으로 화면 전체의 네이티브 Hue를 회전**합니다.
피부만 선택하는 보정·미용 보정·추가 노드 생성은 하지 않습니다. 배경색도 함께 바뀝니다.

- 피부 측정은 1·2단계에서 25%·50%·75%, 3단계에서 10%·25%·50%·75%·90%를 실제 렌더링합니다. Windows 내장 `FaceDetector`로 얼굴 영역을 찾고,
  얼굴 안의 밝기·채도가 충분한 피부색 후보만 측정합니다. OpenCV나 외부 모델 설치는 필요 없습니다.
- SDR Rec.709 Cb/Cr 평면의 전통적인 스킨톤 기준 방향 123°에 맞춥니다. 네이티브 Hue 값을 바꾼 뒤
  실제 렌더 오차를 다시 측정해 1° 이내를 목표로 합니다. 컷 전체에 고정된 값을 써서 표본별 색 흔들림을 피합니다.
- 네이티브 Hue UI는 기본 50에서 최대 ±10 범위로 탐색합니다. 새 클리핑이 늘면 기존 RGB 계조 보정에
  검정 보존 감쇠를 우선 적용하고, 추가 Offset은 최대 0.005로 제한해 재검증합니다.
  실제 검정 표본이 평균 2코드 넘게 올라가거나 새 클리핑·중간톤 변화가 한도를 넘으면 해당 후보를 거절합니다.
- 얼굴 측정이 실패하면 v0.6.0부터 손·팔·다리 등에 해당할 수 있는 **몸 피부색 후보**를 화면에서 찾습니다.
  영역 크기·밝기 변화·색조를 검사하고 최소 3개이자 전체 60% 이상의 표본 프레임에서 색조가 일관될 때만 사용합니다.
  이는 색과 연결 영역에 근거한 보조 측정이며 신체 부위 인식이 아닙니다. 피부색 나무·의상·화면 속 인물을
  완전히 구별하지 못하므로 후보 기반 적용은 반드시 검토 경고를 남깁니다. 얼굴 측정에 성공한 컷은 기존 방식을 유지합니다.
- 얼굴과 몸 후보 모두 근거가 부족하면 Hue를 유지합니다. Windows FaceDetector가 없는 환경에서는 경고와 함께 Hue만 건너뜁니다.
  미측정 컷은 경고 수와 별도로 완료 로그와 `skin_coverage.unmeasured`에 모두 표시합니다.
- v0.7.0은 위 두 측정이 실패했을 때만 측면 얼굴·작은 얼굴·평평한 애니메이션 피부색에 대응하는
  내부 색조 후보를 추가 검사합니다. 밝기가 충분한 연결 영역에서 가장자리 색을 제외한 주된 색조가
  60% 이상 모이는지 확인하고, 평평한 영역은 화면 경계에 닿지 않고 직사각형 전체를 채우지 않는 윤곽을 요구합니다.
  기존에 측정한 컷의 방식은 유지합니다. 새 후보의 위치·평평한 영역 수·프레임별 근거는
  `profile_skin_evidence`에, 컷 번호는 `skin_coverage.profile_skin_color_fallback`에 기록합니다.
  이 보조 방식도 측면 얼굴의 해부학적 인식이 아니므로 검토 경고와 최종 합산 품질 보호를 적용합니다.
- 안전한 개선이 없으면 기존 RGB 보정을 복원합니다. 목표에 미달한 제한 보정은 잔여 각도와 경고를 남깁니다.
  다섯 프레임 표본이므로 모든 프레임·모든 피부 픽셀의 정확한 일치를 보장하지 않습니다.

`resolve_result.json`의 컷별 `skin_tone`에는 검출 수, 건너뛴 사유, 보정 전후 각도와 오차,
네이티브 Hue UI 값, 새 클리핑 수와 추가 헤드룸이 기록됩니다. `recovery.before/after/groups`와
`final_color`는 Hue 이후 실제 최종 렌더를 기준으로 합니다. 탐색 단계는 `fit_before/fit_after/fit_groups`,
`pre_skin_hue_cdl`로 따로 보존합니다. `final_color.introduced_by_node2`는 원래 잘리지 않았던 위치의
새 클리핑을, `source_boundary_channel_samples`는 원본에서 이미 경계값인 표본 수를 기록합니다.

Hue 파라미터는 기존 DRX 구조를 로컬에서 변환해 공식 `ApplyGradeFromDRX`로 적용합니다.
스코프 화면이나 메뉴를 조작하지 않습니다. 실제 Resolve 21.2의 별도 테스트 타임라인에서 피부 표본의
기준선 오차가 약 27.53°에서 0.13° 미만으로 줄어든 것을 확인했고, DRT 재임포트 후 렌더 픽셀도 동일했습니다.
이는 한 피부 표본의 검증 결과이며 임의 영상 전체에 대한 보장은 아닙니다. GUI 화면 검증은 하지 않았습니다.

참고: [Blackmagic Colorist Guide](https://documents.blackmagicdesign.com/UserManuals/DaVinci-Resolve-20-Colorist-Guide.pdf),
[Windows FaceDetector](https://learn.microsoft.com/en-us/uwp/api/windows.media.faceanalysis.facedetector).

현재 프로젝트의 색 관리는 SDR Rec.709를 전제로 합니다. Log·RAW·HDR·ACES/DWG 입력은 별도 색 공간 처리 없이 사용하지 마세요. 태그 없는 영상의 색 공간을 자동 판단하지 않습니다.

## 결과와 지원 범위

결과 폴더에 `timeline.xml`, `analysis.json`, `apply_in_resolve.py`, `native_grade.py`, `drx_native.py`, `skin_tone.py`, `libzstd.dll`이 생성됩니다. 콘솔 적용에는 동봉 파일을 유지하세요. NumPy/Pillow를 Resolve 콘솔에 별도로 설치할 필요는 없습니다.

적용 후 `native_날짜_시간/cut_grades`에 컷별 DRX와 PNG가 생성됩니다. `resolve_result.json`에는 노드 이름, 네이티브 보정 보존 해시, 3~9번 기본값, 2번 RGB 보정값·복원 전후 픽셀 수·계조 변화, 직렬 연결, 렌더 비교 결과가 기록됩니다. 매번 새 타임라인을 만듭니다. 중단 시 새 타임라인은 부분 적용 상태로 남으며 자동 재시도하지 않습니다.

CFR 24/25/30/48/50/60 및 24000/1001·30000/1001·60000/1001 fps, 정사각형 픽셀, 프로그레시브 비디오 스트림 1개와 오디오 스트림 0~1개를 지원합니다. VFR·회전 메타데이터·HDR PQ/HLG·인터레이스·상이한 영상/오디오 시작 시점은 안내 후 중단합니다. 짧은 플래시·연속 움직임을 검증하지만 오검출/누락 가능성이 남으며 디졸브·와이프는 경계 오차가 있을 수 있습니다. 원본 경로를 유지해야 합니다.

빌드: `build_resolve_cut.py`는 CLI 폴더형 배포, `build_resolve_cut_onefile.py`는 새 단일 GUI를 만듭니다. 기본 검사는 `python -m unittest resolve_cut_tool.test_tool resolve_cut_tool.test_workflow resolve_cut_tool.test_layout resolve_cut_tool.test_recovery -v`입니다. 테스트 의존성은 `requirements-resolve-cut-dev.txt`로 설치합니다. GUI를 실행하는 검증은 CLI 전용 모드에서 하지 않으며, 별도 허용된 환경에서만 진행합니다.

GUI 빌드가 성공하면 바탕화면의 `ResolveCut.exe - 바로 가기.lnk`도 방금 배포한 EXE에 자동 연결하고 저장된 대상을 검증합니다. 파일 이름이 바뀌어도 빌드 결과를 직접 전달하므로 이전 EXE를 선택하지 않습니다. 바로 가기 갱신이 실패하면 빌드 명령도 오류를 보고합니다. 수동 재연결: `python resolve_cut_release.py "dist/ResolveCut-8Nodes.exe"`.

기존 EXE가 실행 중이어서 덮어쓸 수 없으면 날짜가 붙은 새 단일 EXE를 저장하고, 바로 가기를 그 파일에 연결합니다. `dist/resolve_cut_latest.json`에 정확한 최신 경로를 기록하며 실행 스크립트도 이 경로를 우선 사용합니다.

## 참고

- 설치된 Blackmagic 공식 SDK: `C:/ProgramData/Blackmagic Design/DaVinci Resolve/Support/Developer/Scripting/DaVinciResolveScript.pyi`.
- [Apple FCP XML](https://developer.apple.com/library/archive/documentation/AppleApplications/Reference/FinalCutPro_XML/Elements/Elements.html)
- [DRX 구조 참고 소스](https://github.com/samuelgursky/davinci-resolve-mcp/tree/main/resolve-advanced/vendor/drx-codec). 실제 수용 여부는 로컬 Resolve로 검증합니다.

## GitHub 업데이트 규칙

도구의 기능·버그·실행 코드·런타임 의존성을 업데이트할 때마다 **GUI 단일 EXE와 CLI 포터블 ZIP을
같은 소스로 함께 빌드·검증해 새 GitHub Release로 게시**합니다. 소스만 업데이트한 상태를
배포 완료로 안내하지 않습니다. README의 다운로드 방법과 실행 조건도 배포 내용에 맞춰 유지합니다.

최신 다운로드 파일명은 `ResolveCut-GUI-Windows-x64.exe`와 `ResolveCut-CLI-Windows-x64.zip`을 유지해
위의 직접 다운로드 링크를 계속 사용할 수 있게 합니다. 각 릴리스에는 SHA-256, 배포 정보와
동봉한 FFmpeg의 대응 소스를 포함합니다. 게시 후 원격 파일 해시와 다운로드 링크를 확인하며,
이 컴퓨터의 바탕화면 바로가기도 최신 GUI EXE로 연결합니다. 상세 절차는 `AGENTS.md`에 있습니다.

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

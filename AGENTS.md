# Resolve Cut 작업 규칙

이 규칙은 Resolve Cut 작업에 적용한다. 이 작업 폴더에 함께 있는 다른 도구나
사용자 자료를 Resolve Cut의 GitHub 변경에 포함하지 않는다.

## “리졸브 CLI로 작업해줘”를 받았을 때

1. 이 파일과 `resolve_cut_tool/README.md`를 먼저 읽는다. 독립 저장소에서는
   루트 `README.md`도 같은 설치 안내를 제공한다.
2. 저장소 루트에서 실행한다. `resolve_cut.cmd --help`와 `doctor`로 실행 경로,
   FFmpeg/ffprobe, DRX 템플릿, Resolve 버전과 연결된 프로젝트 이름을 확인한다.
   doctor는 실제 보정 테스트가 아니므로 성공만으로 모든 기능이 검증됐다고 말하지 않는다.
3. 원본 영상과 결과 폴더가 이미 대화에 있으면 사용한다. 없을 때만 요청한다.
   특정 컴퓨터의 드라이브 문자, 사용자명, 과거 대화의 프로젝트 이름을 추측하지 않는다.
4. `analyze`는 Resolve 없이 XML을 생성한다. `run`은 컷 분석 → 9노드 적용 → DRT 저장,
   `apply`는 기존 분석 폴더로 새 타임라인을 생성한다. 실제 완료 파일과 보고서를 확인한다.
5. 결과 DRT의 절대 경로와 처리한 컷 수, 남은 경고, 실행한 검증을 알려준다.

## CLI와 공식 API만 사용

- 기본 작업은 셸/CLI와 설치된 Blackmagic 공식 Python Scripting API만 사용한다.
  Resolve 제어에는 `DaVinciResolveScript.scriptapp('Resolve')`를 사용한다.
- 화면 캡처를 통한 조작, 마우스·키보드 입력, 메뉴/콘솔 자동화, UI Automation,
  SendInput/AutoHotkey/좌표 클릭, 이를 호출하는 도우미나 GUI 테스트를 실행하지 않는다.
  작업 에이전트가 GUI를 대신 실행하거나 설정을 클릭하지 않는다.
- 사용자가 화면 조작을 명시적으로 별도 요청하지 않는 한, API에 없는 기능을
  화면 조작으로 우회하지 않는다. 불가능한 기능과 가능한 대안을 먼저 설명한다.
- 실제 `Cleanup Node Graph` 명령은 현재 확인한 공식 SDK에 없다. CLI/API 전용
  모드에서는 이 메뉴를 실행하지 않는다. 저장된 정리 배치를 적용한 것과 실제
  명령을 실행한 것을 구분한다. 미완성 Cleanup 버튼을 완성됐다고 안내하지 않는다.
- 9노드 DRX 구성은 로컬 파일 변환이며 Blackmagic 공식 API 자체가 아니다.
  비공개 앱 메서드·프로세스 메모리·입력 주입은 사용하지 않는다. DRX는 공식
  `ApplyGradeFromDRX`로 적용하고 실제 내보내기/재임포트 검증 결과를 구분해 보고한다.
- Resolve 설치·라이선스·최초 실행·External scripting=Local 설정·대상 프로젝트 열기는
  사용자가 직접 해야 하는 선행 조건이다. 연결 실패를 보정 성공으로 처리하지 않는다.
  API가 제공되지 않는 버전이나 에디션이면 중단하고 설치된 SDK 기준으로 안내한다.

## 프로젝트와 보정 보존

- 사용자의 원본 영상, 기존 타임라인, 보정과 프로젝트를 덮어쓰거나 삭제하지 않는다.
  기존 작업 수정은 사용자가 해당 대상을 명시적으로 지정한 경우에만 한다.
- Resolve 적용은 현재 열린 프로젝트에 새 타임라인·미디어 참조·Gallery 스틸을 추가한다.
  대상 프로젝트를 기록하고 분석 도중 바뀌면 적용을 중단한다.
- 실제 Resolve 검증은 사용자가 지정한 테스트 프로젝트/복제본에서 수행한다.
  이름만으로 객체를 삭제하지 말고, 테스트에서 만든 객체의 고유 ID를 추적한다.
- 노드 순서: 1 Auto Balance, 2 RGB 계조 복원, 3 Temperature,
  4 Lift·Gamma·Gain·Offset, 5 화이트 밸런스 Temp-Tint,
  6 Contrast-Saturation, 7 Secondary balance, 8 Secondary Color, 9 look.
- 1번은 Resolve 자체 Auto Color 데이터를 보존한다. 2번만 컷별 RGB 계조를 보완하고,
  3~9번은 이름만 있는 기본값을 유지한다. 피부 검출/스킨톤 보정은 현재 구현돼 있지 않다.
- 계조 복원은 세 프레임 표본의 제한된 보정이다. 이미 소실된 정보의 완전 복원이나
  전체 프레임의 무클리핑을 보장하지 않는다. 보고서의 잔여 클리핑 경고를 전달한다.

## 개발과 배포

- GUI와 CLI를 함께 유지한다. CLI 전용 요청을 이유로 GUI 코드를 제거하지 않는다.
- 먼저 화면을 조작하지 않는 단위 테스트를 실행한다:
  `python -m unittest resolve_cut_tool.test_tool resolve_cut_tool.test_workflow resolve_cut_tool.test_layout resolve_cut_tool.test_recovery -v`.
  GUI/라이브 Resolve 검증이 필요한데 허용되지 않았다면 미실시 이유를 명시한다.
- GUI EXE를 새로 배포할 때는 `resolve_cut_release.publish_gui`의 바로가기 갱신 훅을 유지한다.
  이 컴퓨터의 기존 `ResolveCut.exe - 바로 가기.lnk`는 정확히 방금 배포한 EXE로 연결하고
  저장된 대상을 검증한다. 수정 시각만 보고 이전 EXE를 선택하지 않는다.
  바로가기 파일 갱신은 셸에서 처리하며 화면을 클릭하지 않는다.
- 다른 컴퓨터에서는 해당 컴퓨터의 Desktop 경로와 실제 설치/빌드 결과를 사용한다.
  이 컴퓨터의 절대 경로나 `dist/resolve_cut_latest.json`을 다른 PC에 복사해 사용하지 않는다.

## 매 도구 업데이트의 필수 포터블 릴리스 — 사용자 상시 요청

기능·버그 수정·실행 코드·런타임 의존성을 업데이트하면 소스 push만으로 완료 처리하지 않는다.
**GUI 단일 EXE와 CLI 포터블 ZIP을 같은 소스 버전으로 함께 빌드·검증하고 GitHub Releases에 게시한다.**
이 범위의 빌드·업로드·공개 게시는 이미 허가됐으므로 매번 추가 허락을 요청하지 않는다.

1. 원격 변경과 기존 태그를 확인하고 버전을 올린다. 공개한 과거 릴리스와 태그는 덮어쓰지 않는다.
2. README의 기능·설치 조건·다운로드·실행 안내를 실제 배포 내용과 맞춘다.
   GUI/CLI 링크는 `/releases/latest/download/` 아래의 아래 고정 파일명을 유지한다.
3. `build_resolve_cut.py`와 `build_resolve_cut_onefile.py`로 같은 공개용 소스를 빌드한다.
   FFmpeg/ffprobe 버전을 맞추고 중립 DRX·zstd·Python 런타임·서드파티 라이선스를 포함한다.
4. `package_resolve_cut_release.py --version vX.Y.Z --ffmpeg-source <해당 소스 아카이브>`로 묶는다.
   FFmpeg를 변경했다면 소스 아카이브 이름·버전·라이선스·빌드 정보도 함께 갱신한다.
   필수 다운로드 파일명:
   - `ResolveCut-GUI-Windows-x64.exe`: EXE 하나만 옮겨도 실행 가능.
   - `ResolveCut-CLI-Windows-x64.zip`: `_internal`과 실행 안내를 포함한 폴더 전체.
   - `SHA256SUMS.txt`, `release-manifest.json`, 동봉한 FFmpeg에 대응하는 소스 아카이브.
5. 단위 테스트, EXE 단독 이동 후 `--runtime-check`, ZIP 별도 압축 해제 후 CLI `--help`와
   합성 영상 `analyze`를 검증한다. PATH의 외부 Python/FFmpeg에 의존하지 않는지 확인한다.
   화면 조작 금지는 계속 적용한다. GUI 창을 열지 않는 런타임 검사를 실제 화면 테스트로 표현하지 않는다.
6. 바탕화면 바로가기가 새 GUI EXE를 가리키는지, 그 파일 해시가 업로드할 EXE와 같은지 확인한다.
7. 검증된 소스를 커밋·push하고 해당 커밋을 대상으로 새 버전의 릴리스 초안을 만든다.
   두 실행 배포본·체크섬·배포 정보·대응 소스를 업로드한 뒤 모든 원격 파일의 크기와 SHA-256을 대조한다.
8. 초안을 공개하고 최신 릴리스로 지정한다. README의 GUI/CLI 직접 다운로드 링크가 HTTP 200인지 확인한다.
   최종 답변에 릴리스 링크와 두 다운로드 링크, 검증 결과와 남은 제약을 간단히 알린다.

빌드·검증·인증·업로드가 실패하면 가능한 로컬 준비를 마치고 미완료 단계를 명시한다.
이전 EXE/ZIP을 새 버전인 것처럼 올리거나 소스만 올라간 상태를 포터블 배포 완료라고 하지 않는다.
문서와 작업 규칙만 수정한 경우에는 소스를 동기화하고 기존 다운로드 안내를 확인한다.

## GitHub 동기화 — 사용자 상시 요청

- 대상: **`stvois/resolve-cut` 공개 저장소**. 앞으로 Resolve Cut 변경은 검증 후
  이 저장소에도 커밋하고 push한다. 사용자에게 이미 허가받은 이 범위의 업데이트는
  매번 다시 허락을 요청하지 않는다. 새 브랜치는 `codex/` 접두사를 사용한다.
- 현재 작업 폴더는 여러 프로젝트가 섞여 있으므로 통째로 올리지 않는다.
  `prepare_resolve_cut_repo.py`의 허용 목록으로 `publish/resolve-cut`에 독립 소스를 준비한다.
  이미 올린 저장소에서는 기존 변경·브랜치를 확인한 뒤 필요한 파일만 stage한다.
- 원본/결과 영상, 프로젝트 DB/DRP/DRT, 결과 DRX, Gallery 스틸, 작업 로그,
  개인 경로가 담긴 결과 JSON, 인증 정보와 다른 프로젝트 파일은 공개하지 않는다.
  허용된 합성 테스트용 DRX/PNG, 중립 템플릿, 재배포 라이선스를 동봉한 zstd DLL만 예외다.
  큰 FFmpeg 바이너리와 빌드 EXE는 Git 소스에 넣지 않는다.
- 원격 주소가 정확히 위 저장소인지, 인증 계정이 접근 권한을 갖는지 확인한다.
  GitHub 로그인은 사용자가 직접 한다. 토큰을 채팅에 요청하거나 출력하지 않는다.
- force push, 원격 기록 재작성, 다른 저장소 덮어쓰기를 하지 않는다.
  인증/네트워크/권한으로 push가 막히면 로컬 준비를 마치고 미업로드 상태를 명확히 알린다.
  실제 원격 커밋 확인 전에는 GitHub 업데이트가 끝났다고 말하지 않는다.

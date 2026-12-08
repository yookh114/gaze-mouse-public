# 배포본 마무리

현재 산출물은 개발 프리뷰다. 구현 마무리 뒤 통합 검증과 사용자 참여 확인을 진행하고,
실제 촬영·입력·통신 개인정보 기준을 충족한 뒤에만 실사용 배포로 승격한다.
GitHub 소스 업로드와 일반 사용자를 위한 Release 공개는 구분한다.

## 실측용 개발 패키지 (2026-11-25, 01)

앱·카메라 작업자·보호 도우미를 동일한 소스에서 빌드했다. `dist/measurement-20261125-01`에
일반 실행 묶음 `GazeMouse`와 설치 대상 `Protection`을 저장했다. 4점 보정 효과 비교,
깜박임 후 회복, 44×44px 표적 및 수신 클릭 경로 확인, 카메라 단계별 성능 집계,
요청할 때만 생성하는 JPEG 미리보기를 포함한다.

보호 묶음 1,333개 파일과 세 실행 파일의 내장 코드를 대조했다. 같은 실행 파일의 화면 없는
미리보기와 표적 준비 화면은 종료 코드 0이었다. 미리보기 집계는 빈 보고서를 생성했고, 표적
시험은 준비 화면에서 종료해 시행 기록이 없다. 로컬 기록은
`work/measurement-static-20261125-01.json`과 `work/measurement-smoke-20261125-01/summary.json`이다.

설치 파일은 `Installer/GazeMouse-CameraProtection-0.1.0-Preview.exe`에 저장했다.
194,408,739바이트이며 SHA-256은
`e667b80551f08335d1d45c4ed1b6d31cfd5002a49f852ed0f39915a258009789`이다.
컴파일 전후 보호 묶음의 파일 해시를 확인했다. 컴파일 기록은
`work/measurement-compile-20261125-01.json`에 있다.

실제 카메라·시선 입력·Jev 연결·통신 프라이버시 검증과 정식 출시 판정은 남아 있다.

## 개인 시선 학습 실행본 (2026-11-08, 01)

선택형 개인 표본 수집·오프라인 재학습·저장 모델 재사용을 메인·작업자·도우미에 함께
빌드했다. 로컬 묶음은 `dist/personal-training-20261108-01`이며, 메인과 작업자는
`GazeMouse`, 설치 대상 보호 payload는 `Protection` 하위 폴더다. 기존 복구용 실행본은
보존하고 기본 출력 루트 한도 8개를 유지했다. 이번 빌드의 임시 작업 폴더 두 개만 정리했다.

- `Protection`의 1,333개 파일과 manifest 해시를 대조했다. GUI 45개·작업자 18개·도우미
  29개 프로젝트 코드와 진입점이 현재 소스와 일치한다. 실제 런타임 실행 결과는 아니다.
- 숫자 관찰 IPC v2와 개인 모델 v5를 포함한다. 메인·작업자·도우미를 함께 업데이트해야
  하며, 기존 IPC v1과 일반 보정 v2~v4의 읽기 호환은 유지한다.
- 개인 표본·모델을 PowerShell 사전 검사에서도 제외한다. 관련 패키지·저장 관리 검사
  38개가 통과했으며, 이전 개인 학습 관련 216개와 검증 범위를 구분한다.
- 빌드 입력과 두 실행 위치의 소스 빌드 MediaPipe·OpenCV 해시, JPEG 고지 4개,
  MIT LICENSE·사용 안내 및 보호 도우미의 정적 권한/의존성 경계를 확인했다.
- 설치본 교체·UAC·촬영·추론·실제 입력·Jev·통신 탐침은 진행하지 않았다. 실제 개인 표본의
  정확도·성능·개인정보와 원래 출시 기준은 미검증이다. 새 GitHub 바이너리 Release는 없다.

로컬 근거: `work/personal-training-{build,static}-20261108-01.json`.
설치 파일은 `Installer/GazeMouse-CameraProtection-0.1.0-Preview.exe`,
194,362,534 bytes / SHA256
`a80ee38addd356b2999503b955deee9a738c40dfbbedec4bcfa19a3d23f67a5e`다.
컴파일 전후 payload 해시가 같았으며 설치 파일은 실행하지 않았다.
[개인 정보 없는 빌드·검사 요약](test-results/2026-11-08-personal-training/package.json).
기능 흐름과 저장 정보는 [개인 시선 학습](PERSONAL-TRAINING.md)을 따른다.

이후 별도 사용자 승인과 직접 UAC 승인으로 08:07:21 UTC에 표준 제거·설치를 완료했다.
설정·보정 및 CameraState의 전체 파일 해시는 제거 전·제거 후·설치 후 같았다.
일반 사용자 권한으로 설치된 1,333개 파일·보호 경로·소유자/쓰기 권한·전용 등록을
읽기 확인하고, 카메라 미시작·시연 입력 모드로 앱을 열어 개인 시선 학습 항목을 확인했다.
실제 표본 수집과 오차 검증은 사용자 참여 단계다.
[업데이트 범위 요약](test-results/2026-11-08-personal-training/installation.json).

## Qtbase 교체 시험본 (2026-10-30, 01)

시간 제한으로 멈췄던 Qt 빌드를 완료하고 Vulkan·DTLS 심볼 누락 87개를 해결했다.
Core·Gui·Widgets·Network와 Windows·offscreen·JPEG 플러그인 7개를 시험 복사본에 적용했다.
일반·지연 import 검사, 7개 DLL 실제 로드, 촬영 없는 자체 점검·화면 실행이 통과했다.
검사 도구·고지 관련 61개 검사도 통과했다. 샌드박스 실행의 시간 초과는 별도 실패 이력이다.

- 로컬 payload: `dist/qtbase-replacement-20261030-01/Protection`.
- manifest 목록 1,337파일의 해시, 교체 DLL 7개와 헤더 의존성 고지의 보존을 확인했다.
  `PROTECTION-BUILD.json` SHA256은
  `66ceb453eb12e886c5951a1e3db8e408181194a3a49e83af6945e370e21a001f`다.
- 도우미 실행·설치·카메라·추론·네트워크 탐침·실제 입력과 이번 작업의 GitHub 업로드는 없다.
  설치 앱의 EXE 및 DLL 7개는 그대로다. 보정 알고리즘도 기존 적응형 v4를 유지한다.
- 전체 Qt/PySide 대응 소스·의존성 검토와 실제 사용자 정확도·성능·개인정보·출시 합격은
  미완료다. 이번 시험본은 설치된 앱의 업데이트나 정식 Release가 아니다.

[검증 결과](test-results/2026-10-30-qtbase-replacement/summary.json) ·
[라이브러리 교체 절차](LIBRARY-REPLACEMENT.md).

## Qt 고지 보완과 추가 모듈 검사 (2026-10-29)

승인된 소스에서 Windows 대상 OpenSSL 헤더를 준비하고 MSVC x64 컴파일 검사를 통과했다.
Qt의 Vulkan·DTLS 기능 재설정도 성공했다. 전체 재빌드는 사용자 시간 제한에 맞춰 중단했고
설치된 앱은 바꾸지 않았다. [저장한 범위와 재개 지점](test-results/2026-10-29-build-headers/summary.json).

FreeType·HarfBuzz·MD4C 원문 고지 9개와 버전이 일치할 때의 FreeType 사용 표시를
다음 패키징 입력에 추가했다. 관련 검사 49개와 실제 38개 배포 메타데이터의 고지
생성·원문/출처 대조가 통과했다. 기존 실행본·설치본의 교체는 하지 않았다.
[고지 검증 범위](test-results/2026-10-28-qtcore-replacement/font-notices.json).

추가 Qtbase 모듈 빌드는 성공했으나 Vulkan·DTLS 기능 차이로 PySide 호환 검사를
통과하지 못해 DLL 적용 전 중단했다. 앞선 Core 단독 교체 성공을 전체 Qt 교체
합격으로 넓혀 해석하지 않는다. [실패 원인과 범위](LIBRARY-REPLACEMENT.md#추가-qtbase-모듈의-빌드와-호환성-검사--2026-10-29).

## 배포 준비: 수정 QtCore 교체 검증 (2026-10-28)

기존 도구로 QtCore 6.11.2를 소스 빌드하고, 수정된 빌드 설명 문자열과 로드 경로를
확인했다. 별도 앱 복사본에서 self-test와 smoke --no-camera가 모두 종료 코드 0으로
끝났으며 실제 수정 DLL 모듈 로드도 관찰했다. 같은 복사본의 보호 payload 재패키징과
manifest의 1,323개 파일 해시 대조도 통과했다. manifest 자체를 포함하면 1,324개다.
설치된 앱과 원래 패키지는 바꾸지 않았고 새 시험본을 설치·공개하지 않았다.
전체 Qt/PySide 대응 소스·의존성 검토나 실제 카메라/성능 합격은 아니다.
원본 소스 네 개와 패치·빌드 안내를 별도 로컬 검토 ZIP으로 보관하고 압축 내부 해시 및
패치의 변경 소스 재구성을 확인했다. 현재 묶음은 `qtcore-replacement-source-20261028-02`이며
73,041,704 bytes/SHA256 `688d7067bcd21c473da87f1878f5d45a7cd79dc2c3feb8da560058f3f91d8f05`다.
원본 소스의 공개 제공과 전체 재배포 검토는 완료하지 않았다.
[절차와 범위](LIBRARY-REPLACEMENT.md) ·
[익명 검증 결과](test-results/2026-10-28-qtcore-replacement/summary.json).

## 적응형 보정 v4 실행본 (2026-10-28, 01)

25점에서 검증 오차가 확실히 줄어드는 경우에만 더 유연한 모델을 선택하고,
보정 후 내부 점검 중앙/최대 px를 표시한다. 기존 v2/v3 파일은 예측을 유지해 읽으며,
새 v4 파일은 이전 앱에서 읽을 수 없다. 실사용 정확도 향상은 아직 별도 확인이 필요하다.

- payload: `dist/protection-adaptive-calibration-20261028-01/Protection`.
- installer: `dist/protection-installer-adaptive-calibration-20261028-01/GazeMouse-CameraProtection-0.1.0-Preview.exe`.
  194,308,643bytes/SHA256 `90b9f1aa293ea03b567b12a00ad23bc6590a8d0415fc8ff6fa28bcb9c27def07`.
- 최종 집중 93개/8.93초와 178파일 lint/format이 통과했다. 전체 2548개/599.197초도
  실패·오류·skip 없이 통과했고, 274개 소스/고지 snapshot은 검사 전후 같았다.
- 패키지 1324파일, GUI43/worker18/helper29 코드(entry 포함), JPEG 고지4개를 대조했다.
  촬영 없는 자체 점검과 smoke --no-camera는 각각 exit0으로 종료했다. 설치 파일 생성도
  완료했다. `work/adaptive-calibration-20261028-{build,static,native,compile}-01.json`.
- 사용자 UAC 승인 뒤 표준 제거·설치가 13:15:56UTC에 exit0으로 완료됐다. CameraState와
  설정·보정 tree hash는 제거 전·후·설치 후 동일했다. 일반 사용자로 설치된 1324파일,
  권한·등록·잠금 해제도 읽기 확인했다. `work/adaptive-calibration-20261028-upgrade-01.json`
  및 `-installed-readonly-01.json`을 보존했다.
- 새 앱을 --no-camera로 열고 실행 경로·응답과 ‘Gaze Mouse · 개발 미리보기’ 창을 확인했다.
  `work/adaptive-calibration-20261028-gui-01.json`. 촬영 동의와 새25점의 실제 위치 정확도는
  사용자 확인 단계다. 아래 25점 설치본은 이 적응형 변경 이전의 이력이다.
  [합성 비교와 검사 범위](test-results/2026-10-28-adaptive-calibration/summary.json)는
  실제 시선 정확도·개인정보·출시 합격을 증명하지 않는다. 새 GitHub binary Release는 없다.

## 이전 정밀 보정 ·25점 추가 실행본 (2026-10-28, 01)

‘보정 및 상태 확인 → 정밀 보정 ·25점’을 선택형으로 추가했다.5×5의 고유 표적으로
새 모델을 계산하며 기본18점·수동9점은 유지한다. 보정 도움과 취소/실패 보존을 재사용한다.

- payload: `dist/protection-calibration-25-20261028-01/Protection`.
- installer: `dist/protection-installer-calibration-25-20261028-01/GazeMouse-CameraProtection-0.1.0-Preview.exe`.
  194,267,504bytes/SHA256 `e903bc7d28b3b32edad1d16e1e198c641be02656dbd3690edccbc66e1b7b5a6e`.
- 관련7개 모듈182개/297.243초 통과,273개 소스/고지 snapshot 동일. 이번 결과는 집중
  회귀이며 아래18·9 전환의 전체2517개 결과와 구분한다.177파일 lint/format도 통과했다.
- 후속 전체2526개/746.023초/실패·오류·skip0도 통과했다.273개 소스/고지 snapshot은
  같았으며 `work/calibration-25-20261028-full-01.json` 및 XML을 보존했다.
- 패키지1324파일,GUI43/worker18/helper29코드(entry 포함),JPEG고지4개 대조,
  촬영 없는 self-test/smoke --no-camera,설치 파일 생성과 최종 해시 대조가 통과했다.
  `work/calibration-25-20261028-{focused,build,static,native,compile,ready}-01.json`.
- 기존 앱·작업자의 종료를 확인하고 요청했던 표준 업데이트가09:40:17UTC에 관리자
  권한으로 시작돼09:41:24UTC에exit0으로 완료됐다. CameraState와 설정·보정tree hash는
  제거 전·후·설치 후 동일했다. 새 설치본1324파일/권한/등록의 일반 사용자 읽기 점검도
  통과했다. `work/calibration-25-20261028-{upgrade,installed-readonly}-01.json`.
- 사용자가 현재PC를 조작할 수 없다고 답해 업데이트 후 앱을 다시 열지 않았다.
  실제25점 시선 정확도·전체 출시 합격·새 GitHub binary Release는 없다.
  [개인 정보 없는 검사 요약](test-results/2026-10-28-calibration-25/summary.json).

## 이전 기본18점·수동9점 보정 실행본 (2026-10-28, 01)

제어 시작 전 기본18점, 수동·재보정9점으로 변경하고 빠른5점 동작을 제거했다.
저장된 모델은 읽기 호환하지만 새 실행의 첫 제어에는 보정이 필요하다. 수동9점 성공도
현재 실행의 준비를 충족하며 일시정지·재개에는 반복보정하지 않는다. 보정 후 입력은
정지 상태로 유지해 사용자가 초록 시선 표시를 확인한 뒤 제어를 시작한다.

- payload: `dist/protection-calibration-18-9-20261028-01/Protection`.
- installer: `dist/protection-installer-calibration-18-9-20261028-01/GazeMouse-CameraProtection-0.1.0-Preview.exe`.
  194,311,755bytes/SHA256 `945094bb41016a63934f72e7de8a52294d209fae9fba2467f863f8f4dcd94133`.
- 최종 전체2517개/654.271초 통과,273개 소스/고지 snapshot 동일. 패키지1324파일,
  GUI43/worker18/helper29 코드(entry 포함), JPEG 원문 고지4개를 대조했다.
- frozen self-test와 smoke --no-camera 각각exit0/종료. 설치 파일 컴파일과 최종
  source/payload/installer 해시 대조 통과. 실제 카메라·추론·입력은 사용하지 않았다.
  `work/calibration-18-9-20261028-{full,build,static,native,compile,ready}-01.json`.
- 사용자 UAC 승인 뒤 표준 제거·설치를 완료했다. CameraState와 설정·보정 tree hash는
  제거 전·후·설치 후 같았다. 새 설치본1324파일/권한/등록 읽기 점검도 통과했다.
  `work/calibration-18-9-20261028-{upgrade,installed-readonly}-01.json`.
- 프로젝트의 `GazeMouse.cmd`로 --no-camera 실행을 확인했다. 창 목록에서
  ‘Gaze Mouse · 개발 미리보기’를 확인했으며 창이 최소화돼 있어 실제 UI 내용의 읽기
  검사는 하지 않았다. `work/calibration-18-9-20261028-gui-01.json` 및 `.window.json`.
- 실제18점 보정의 사용자 위치 정확도와 전체 출시 합격은 미검증이다.
  [개인 정보 없는 검사 요약](test-results/2026-10-28-calibration-18-9/summary.json)을 남겼다.
  새 GitHub binary Release는 없다.

## 이전 눈별 보정 선택·재보정 품질 확인 실행본 (2026-10-28, 02)

새9점에서 양눈/각 눈의 보정 오차와 흔들림을 비교해 선택하고, 빠른5점의 불안정·악화를
거부한다. 평균 점수가 좋아도 최악 지점이 양눈보다2px초과 나빠지는 단안은 제외한다.
v2파일은 예측을 유지해 읽고 새 선택은 v3에 저장한다. 실제 사용자 정확도 합격은 아니다.

- payload: `dist/protection-gaze-precision-20261028-02/Protection`.
- installer: `dist/protection-installer-gaze-precision-20261028-02/GazeMouse-CameraProtection-0.1.0-Preview.exe`.
  194,305,649bytes/SHA256 `215c61517dd1ae75d2fa1d0294d0c4f13bd47dd0713f4bf9b3e67338c56cee19`.
- 최종 전체2510개/581.866초 통과,272개 소스/고지 snapshot 동일. 패키지1324파일과
  GUI43/worker18/helper29개 코드(entry 포함) 및 JPEG 원문 고지4개를 대조했다.
- frozen self-test/smoke --no-camera 각각exit0/종료. build/static/native/compile/ready02
  통과. `work/gaze-precision-20261028-{build,static,native,compile,ready}-02.json`.
- 사용자 UAC 승인 뒤 표준 제거·새 설치를 완료하고 CameraState와 설정·보정 hash 보존을
  확인했다. 새 설치본1324파일/권한/등록 읽기 점검과 프로젝트 실행 파일의 --no-camera
  시작도 통과했다. 새9점 후 사용자 위치 정확도는 별도 확인이 필요하다.
  `work/gaze-precision-20261028-{upgrade,installed-readonly,gui}-02.json`.
  이전01후보와2509개 전체 회귀는 마지막 코너 악화 방지 전의 이력이며 보존했다.
- [공개용 검사 요약](test-results/2026-10-28-precision/summary.json)은 합성 오차를
  실제 사용자 정확도로 해석하지 않는다. 새 GitHub binary Release는 없다.

## 이전 보정 도움·거리 안내 실행본 (2026-10-28 빌드)

큰 표적과 긴 응시의 선택 모드, 거리·안경/렌즈 안내, 보정 실패/취소 결과 유지를 포함한다.
난시 진단·교정 기능이나 실제 시선 정확도의 합격을 의미하지 않는다.

- 메인/worker: `dist/calibration-help-20261027-01/GazeMouse`.
- 최종 payload: `dist/protection-calibration-help-20261027-01/Protection`.
- 설치 파일: `dist/protection-installer-calibration-help-20261027-01/GazeMouse-CameraProtection-0.1.0-Preview.exe`.
  194,304,766bytes/SHA256 `7dd787e8e2fbd1d1f7538506a3ec2d0bc5f2928f564b41ea65d10d892f6c1f5b`.
- 전체2497개 통과 시의272개 소스/고지와 빌드 입력이 현재 파일과 일치했다. 패키지1324파일,
  GUI43/worker18/helper29개 코드(entry 포함), JPEG 원문 고지4개를 대조했다.
- frozen self-test와 smoke --no-camera 각각exit0, stderr0B. 실제 촬영·추론·네트워크 탐침·
  실제 입력은 사용하지 않았다. 설치 파일 컴파일과 최종 해시 대조도 통과했다.
- 근거: `work/calibration-help-20261027-{build,static,native,compile,ready}-01.json`.
  디렉터리/영수증의20261027은 준비 시점의 이름이며 실제 빌드 시각은2026-10-28이다.
- 사용자 UAC 승인 뒤 표준 제거·새 설치가exit0으로 완료됐다. CameraState와 설정·보정
  tree hash는 제거 전·후·설치 후 동일했다. 새 설치본1324파일/권한/등록 읽기 점검을
  통과하고 작업 폴더의 실행 파일로 새 GUI를 --no-camera로 열었다.
  `work/calibration-help-20261027-upgrade-01.json`, `-installed-readonly-01.json`, `-gui-01.json`.
  새 binary의 GitHub Release는 없다.
- `GazeMouse.cmd`는 작업 폴더에서 설치된 앱을 --no-camera로 연다. 보호 도우미의 고정
  Program Files 경로와 기존 동의·UAC·입력 보호는 유지한다.

## 이전 보정 안정성 v2 수정본 (2026-10-27, 01)

9점 뒤 머리를 고정해도 커서가 튄다는 보고에 대응한 새 보정 코드와 JPEG 원문 고지를
포함한다. 이전 보정 파일을 읽기만으로 변경하지 않으며 새9점이 필요하다. 실제 시선
정확도·성능·전체 통신 개인정보·출시 합격은 아직 없고, GitHub 공개도 하지 않았다.

- 메인/worker: `dist/gaze-stability-20261027-01/GazeMouse`.
- 최종 payload: `dist/protection-gaze-stability-20261027-01/Protection`.
- 설치 파일: `dist/protection-installer-gaze-stability-20261027-01/GazeMouse-CameraProtection-0.1.0-Preview.exe`.
  194,321,289bytes/SHA256 `d21acfea510b9f093d9f4c7c4ad29a04bd2175b08f45663ea8543e9cbcecf7f0`.
- GUI SHA256 `e9c837b68d340b8d89b5195e65cd66468f0fe1301878d73cf0c9eb86ca092e04`,
  worker `d27059950f4bd050991d556ce582f3fc58f207eb1c60dadeb8a22c91139afd7e`,
  helper `994701c8a46a40c699a1de0ca0bfcc074bd6b0e9e2a605a692806ede0077c3e4`.
- build/static/native/compile/ready01 모두passed=true.1324개 파일, GUI43/worker18/helper29
  code objects(entry 포함) 및 JPEG 고지4개의 byte hash가 현재 입력과 일치했다.
- 최종 전체2480개/440.87초 통과·272개 소스/고지 snapshot 동일, 새 frozen self-test와
  smoke --no-camera 각각exit0/종료·stderr0B. 실제 촬영·추론·입력 시험과 구분한다.
- 컴파일 뒤에도 전체/빌드 입력과 최종payload/installer hash가 유지됐다.
  근거: `work/gaze-stability-20261027-{build,static,native,compile,ready}-01.json`.
- 사용자 UAC 조작 가능 답변 뒤 승인된 표준 제거·새 설치를 실행했고 exit0으로 완료했다.
  CameraState/설정·보정 tree hash는 제거 전·제거 후·설치 후 동일했다. 설치된1324개 파일/
  권한·소유자·전용등록과 핸들 닫힘을 일반 사용자 token으로 읽기 검증했다.
  `work/gaze-stability-20261027-upgrade-01.json`과
  `work/gaze-stability-20261027-installed-readonly-01.json` passed=true.
- 새 GUI를 일반 사용자 --no-camera로 실행했으며 사용자 새9점/입력 전 초록 표시 확인을
  요청했다. 실제 새 보정의 정확도나 출시 승인이 아니다. 이전 camera-preview01은 아래 이력이다.

## 이전 로컬 카메라·눈 인식 미리보기 실행본 (2026-10-27, 01)

같은 추론 영상의 로컬 미리보기와 눈/홍채 표시, 좌우 눈 뜸·감김 상태를 추가했다.
영상 확인 중 입력은 일시정지된다. 기본 시선 관찰/명시 동의/보호/정리 경로는 유지하며
기존 도우미는 숫자 관찰로 호환하고 영상 업데이트 필요를 안내한다.

- 메인/worker: `dist/camera-preview-20261027-01/GazeMouse`.
- 보호 도우미 payload: `dist/protection-camera-preview-20261027-01/Protection`.
- 설치 파일: `dist/protection-installer-camera-preview-20261027-01/GazeMouse-CameraProtection-0.1.0-Preview.exe`.
  크기 194,270,770 bytes, SHA256 `ab0de250bf74f62e47c1c2bd67a433ee788e068d0aefcdb9e2223fc7f992eac9`.
- GUI SHA256 `d100703605ab3b4b7ea960632ac7d44e0893c49b3f20f416e0e9ef33799ac3b9`,
  worker `c24989a005f00ea451836632ad5ac420f91014a8d3f3de76755859de6eb92282`,
  helper `6349ea9f6ee5953c2ff32932f81d7c15a722b6b4f4860251ade6b60d73b51401`.
- 빌드 전후 및 설치 파일 생성 뒤 입력 snapshot 동일. 1320개 파일/모델/고지·정책과
  GUI43/worker18/helper29개 프로젝트 코드(entry 포함)의 소스 일치를 정적으로 확인했다.
  JPEG plugin과 영상 지원 metadata=1을 포함하며, 승격 helper의 import 경계도 통과했다.
- 동결된 최종 payload에서 촬영 없는 self-test와 앱 smoke를 각각 실행해 exit0/종료 확인.
  JPEG 인코딩/디코딩·모델·화면 밖 UIA·오프라인 Jev 확인이며 실제 얼굴/추론/입력 합격이 아니다.
- 근거: `work/camera-preview-20261027-{build,static,native,compile}-01.json`.
  이전 후보/설치본을 덮어쓰지 않았고 설치/UAC/새 정책·실제 촬영/입력·GitHub 공개는 없다.
- 후속 전체 자동 회귀 2471개가 모두 통과했으며 195개 소스와 빌드 입력 snapshot도 유지됐다.
  `work/full-automation-20261027-01.{xml,json}`. 실제 시선/개인정보/출시 합격과 구분한다.
- 설치된 10월 23일 보호 도우미는 영상 미지원이다. 기존 앱의 정상 종료/정리 확인 뒤
  표준 제거와 새 설치 승인을 별도로 요청했으며 답변 대기다. CameraState/설정/보정은
  보존한다. 실제 얼굴의 눈 표시·시선/클릭/성능·통신 개인정보와 출시 기준은 아직 미완료다.

아래는 이전 실행본의 이력이다.

## 실험용 활성화 실행본 (2026-10-23, 01)

사용자 요청으로 세 개발용 실행 차단을 해제한 메인/worker/helper를 모두 새로 빌드했다.
앱 내 격리 정책 동의·UAC·실제 보호 검사와 F9/추적 상실 중단은 그대로다. 실행 허용은
개인정보·시선 정확도/성능·복구·배포 합격이 아니며 기존 프리뷰를 덮어쓰지 않았다.

- 메인/worker: `dist/experimental-activation-20261023-01/GazeMouse`.
- 보호 도우미 payload: `dist/protection-experimental-20261023-01/Protection`.
- 설치 파일: `dist/protection-installer-experimental-20261023-01/GazeMouse-CameraProtection-0.1.0-Preview.exe`.
  크기 194,234,605 bytes, SHA256 `e67c99b142d99afed198353f520e201fa6871b3eb53009c47ba45f3413e53bfc`.
- reviewed native DLL/SDK hash 대조와 빌드 입력 snapshot 유지, 1,320개 파일 및 GUI41/worker17/
  helper28 code objects(각 entry 포함)의 현재 source compile 대조 통과. 실제 코드 실행 검증과 구분한다.
- 현재 메인 SHA256 `e273d7c5eaa13b1d0be50f5ddebda88cacafc246f21b3e420353ff3032174f49`,
  worker `f6a91e3908d594eaad4e1b58c76b710d90ed41bc4bcda41ba51bbe373aa5dcdb`,
  helper `f89a6544fc27b2c9a2f38f003d1382bba06e6485d0184599305451737c459652`.
- 사용자 승인된 고정 Program Files 시험 설치를 요청했으며, Windows UAC는 사용자가 직접
  승인해야 한다. `experimental-activation-20261023-install-01*.json`이 실제 시작/종료 근거다.
  요청만으로 설치 완료나 helper/카메라 실행을 주장하지 않는다. CameraState는 보존한다.
- GitHub 업로드/Release 공개는 요청·실행하지 않았다. 이전 ZIP/설치본의 차단은 그대로다.

아래 10월 22일 및 이전 내용은 해당 시점의 이력이다.

2026-10-22 GUI 연결 상실 뒤의 로컬 정리 확인창은 소스에만 구현했다. 아래 10월 20일
내부 후보/기존 설치본에는 포함되지 않으며 새 빌드·설치·업로드는 하지 않았다.

2026-10-19 사용자가 기존 개발 브랜치의 GitHub 소스 업데이트를 요청했다. 이번 동기화는
소스/테스트/문서/고지의 개발 백업이며 정식 Release, EXE 업로드나 활성화 승인으로 간주하지 않는다.

## 최신 보호 도우미 내부 후보 (2026-10-20, 01)

- 메인/CameraWorker를 `dist/native-candidate-20261020-01/GazeMouse`에 새로 동결한 뒤,
  보호 도우미를 별도 빌드해 `dist/protection-candidate-20261020-01/Protection`에 합쳤다.
  STOP 검증, 같은 소유자의 정리 재시도, GUI 채널과 활성 프로필 context 보존을 포함한다.
- 두 빌드 모두 exit 0이며 빌드 전후 입력 SHA256이 동일했다. 기존 검토용 native DLL과
  SDK 원본 OpenCV DLL/고지를 재사용했다. DLL 소스 빌드나 새 의존성 설치는 하지 않았다.
- 별도 정적 검사에서 모델/고지/비공개 파일 정책과 전체 파일 목록을 확인하고, payload
  1319개 hash 및 manifest(총 1320개 파일)를 대조했다. 실행하지 않은 code object 대조는
  GUI 41개/worker 17개/helper 28개(각 entry 포함)가 현재 소스와 일치했다.
- helper의 onedir/고정 의존 경로/관리자 manifest/제한된 import도 정적으로 재확인했다.
  이 manifest 검사는 UAC 실행이나 관리자 권한의 런타임 검증이 아니다.
- SHA256 main `d48cfcffb3052f68a595cb817d1f6da234c3b635dacec233635818b163fad07f`,
  worker `2357b4af16b34d7ec735969c4aaec470b70114f2139542314162d0fa56011e28`,
  helper `4c8389e7bc4dbf889e052706febc7d2499cf443d1bf92512a7b2d0a9ca0ab9f6`.
  manifest `c3e96eac815c5708b46f8d7f583ebe4e9f48a3d6bf10102120900b5c4d3eba72`.
- 근거는 로컬 `work/current-source-20261020-build-01.json`과
  `work/github-final-static-20261020.json`이다. 기존 후보/기록은 덮어쓰지 않았다.
  이 빌드/정적 검사 단계에서는 후보 EXE/DLL 실행·설치·촬영·입력·통신 시험·Release 공개를
  하지 않았다. 후속 사용자 승인으로 worker의 시험 복사본만 촬영 없는 native 세션에서
  실행해 정상 종료·프로필/RX 정리를 6706ms/exit 0으로 확인했다. GUI/helper는 실행하지
  않았고 설치·촬영·통신 시험·Release 공개도 없다. [정확한 범위](VALIDATION.md).
  세 activation gate와 privacy/release false를 유지한다. 실행 파일은 소스 백업에 올리지 않는다.

## 이전 보호 도우미 내부 후보 (2026-10-19, 03)

2026-10-20 후속 STOP/로컬 정리 재시도 소스는 이 후보에 포함되지 않는다. 아래의 '현재
소스와 일치'는 2026-10-19 빌드 시점의 대조다. 위 10월 20일 후보가 새 빌드이며
새 설치·Release는 하지 않았다.

- `dist/protection-candidate-20261019-03/Protection`. GUI/worker/helper 모두 이번 현재 소스로
  동결했다. 1319개 payload hash와 manifest(총 1320개 파일), 모델/비공개 파일/고지를 검사했다.
- 처음 main/worker 빌드 wrapper는 마지막 native staging에 SDK 원본 대신 배포 폴더 DLL을
  입력해 고지 검사에서 실패했다. 기존 SDK의 동일 hash DLL/원본 고지로 staging을 완료하고
  helper를 새로 빌드한 후속 receipt가 exit 0이다. 실패 기록을 합격으로 바꾸지 않았다.
- code object를 실행하지 않는 정적 대조에서 GUI 41/worker 17/helper 28개(각 entry 포함)가
  현재 source compile 결과와 일치한다. `work/protected-boundary-20261019-bundle-inspection-01.json`.
- SHA256 main `c62e0a295d00086a6cd68579fd4951e9587641fc61574eab1fe9a36b1ef51aed`,
  worker `f945e1ec52a2bcb01ff2f50a271b0acd6617a3435845615166a685bcc21d405e`,
  helper `dcb9bbdd780f3effcd923c0eb289a8fbc6bb3e3635e57f5a454f59dac3314a5d`.
  manifest `8a4b3e7a43a70b69db817c1407a35f3afba803e6f7b89df035fb87f48b05abbe`.
- 기존 시험 설치본은 사용자 재승인으로 제거됐고 전용 등록/Protection 폴더 부재를 확인했다.
  CameraState 빈 폴더/기록은 보존했다. 새 후보는 설치/실행하지 않았다. 아래 02의 제거 보류는
  이전 상태다. 이 후보에도 세 activation gate가 있고 privacy/release acceptance는 false다.

## 별도 보호 도우미 내부 후보 (2026-10-19, 02)

보호 설치본 03의 컴파일/실제 시험 설치는 exit 0이다. 다만 설치 후 full runtime lease는
상위 C:\의 기존 쓰기 allow 때문에 실패했다. 파일 1322개 일치와 별개로 경로 신뢰 합격은
아니다. 시험 설치본/전용 앱 등록과 CameraState는 현재 보존 중이며 제거 완료로 표시하지
않는다. 이 설치본은 helper/GUI/worker를 실행하지 않았고 정식 공개/활성화 대상이 아니다.

`dist/protection-candidate-20261019-02/Protection`은 현재 helper만 새로 빌드하고 아래
포터블 01의 GUI/worker/모델/고지를 복사한 **비공개 검토용**이다. 1321개 payload 해시와
추가 `PROTECTION-BUILD.json`을 확인했다. helper SHA256:
`2a975834e8277c83138396a2cdd64fbb009aaf60b3fedf2cfd2b12189d124963`.
PyInstaller 6.22.3 onedir/고정 의존 경로/관리자 manifest와 제한된 privileged import를
정적으로 검사했으며 관련 634개 자동 검사가 통과했다. helper 실행/개인정보/릴리스 합격이 아니다.

승인된 별도 Program Files 설치/읽기 점검/제거는 GUI 앱 실행 없이 수행한다. 컴파일 종료
코드·해시 및 설치/점검/제거 receipt가 없는 단계를 완료로 표시하지 않는다. CameraState/
정리 증거를 보존하며 기존 사용자용 GUI 설치본과 전용 앱 ID가 다르다. 이 설치본을 아직
공개/정식 배포하거나 현재 전체 소스를 반영한 앱이라고 안내하지 않는다.

## 최신 내부 포터블 후보 (2026-10-19, 01)

- 새 실행본: `dist/native-candidate-20261019-01/GazeMouse`.
- ZIP: `dist/portable/native-preview-20261019-01/GazeMouse-0.1.0-Windows-Preview.zip`.
  334733590 bytes, SHA256
  `2a1bcaf1389658fa280486a56f9a0e4dec2446b87d0d85f9645d4b4477ec4e20`.
  인접한 `.zip.sha256`에 같은 값을 저장했다. 이전 10월 17일 ZIP보다 7092098 bytes 작다.
- 현재 소스로 메인/CameraWorker를 별도 경로에 빌드했다. 포함 프로젝트 코드 31개/16개
  (각 entry 포함), 네 native DLL과 native source supplement 45개 파일을 대조했다.
  `work/qt-raster-20261019/bundled-sources.json`.
- QWidget raster UI가 사용하지 않는 `opengl32sw.dll` 20639544 bytes를 수집 전에 제외한다.
  PyInstaller의 원래 binding 검사/imports/다른 DLL은 재사용하고 Windows/offscreen·JPEG/SVG는
  유지한다. Qt Quick/OpenGL context 사용을 도입하면 이 제외를 재검토한다.
  [후보별 의존성 범위](DEPENDENCY-REVIEW.md).
- 새 후보에는 아래 Eigen 원본 아카이브·열람 안내를 실제 포함했다. Qt 등 전체 소스/교체/
  간접 구성 조건과 실제 공개 제공을 모두 완료했다는 뜻은 아니다.
- 관련 자동 103개/3.03초와 원본·실제 ZIP 추출본 각각 촬영 없는 실행 5종이 통과했다.
  ZIP CRC/체크섬과 전체 1257개 파일의 원본/ZIP/추출본 SHA256이 일치한다.
  `work/qt-raster-20261019/verification.json`,
  `work/package-check-1c22f18c910749789187ad5f5eb712f4`,
  `work/package-check-336ed9dbca3b465e9be06dd1cae84db4`.
- 최종 전체 자동 회귀는 2121개/344.32초, 실패/오류/skip 0이다.
  `work/qt-raster-20261019/full-tests-02.xml`. 첫 전체 실행의 2120 통과/1 실패도 보존했다.
  모의 trial 상태 기록의 원자적 커밋 구간에서 native status 5가 있었고 관련 87개 재검사 및
  새 전체 실행에서는 재현되지 않았다. OS 원인을 확정하거나 오류를 우회하는 수정은 하지 않았다.
- `Preview-UI.cmd`는 촬영/실제 입력 없는 미리보기와 이 후보 전용 설정 경로로 실행한다.
  메인 EXE SHA256 `323dc9988272a4cd43b0a6a8da29bcb30c35eee772f64d7aea6d363d19509a3a`,
  작업자 SHA256 `3374d85730720546d699f98a04d0b2109d90bd57efba92e1a8892d900851fd54`.

새 설치본을 만들거나 설치/제거·Git/GitHub 작업을 하지 않았다. 이전 ZIP과 설치본 02의
해시는 그대로임을 확인했다. 실제 카메라/추론·시선/입력 성능·통신 개인정보·정식 공개
합격은 여전히 미완료다. factory/촬영 차단을 유지한다. 이후 명시 승인된 localhost
소유 정책 시험은 10월 19일에 한 번 통과했다. [범위](CAMERA-NETWORK-POLICY-DESIGN.md).
이 결과를 새 실행본의 실제 추론·정식 배포 합격으로 확대하지 않는다.

## 후속 Eigen 소스 자료 준비 (2026-10-19, 실행본 변경 없음)

기존 캐시의 SHA256 고정 Eigen 원본과 소스 열람 안내를 native supplement manifest에
추가했다. 캐시 소스 755개 대조 및 관련 패키징 검사 101개를 통과했다.
[원본·포함 경로와 남은 범위](NATIVE-NOTICES.md#eigen-source-access-supplement-2026-10-19).
이전 포터블/설치본의 런타임·해시는 그대로이며, 새 실행본 재빌드나 GitHub 공개는 하지 않았다.
아래 산출물에 새 자료가 이미 들어 있다고 해석하지 않는다. 전체 재배포/출시 합격은 미완료다.

## 최신 설치형 내부 프리뷰 (2026-10-18, 02)

- 설치 파일: `dist/installer-native-preview-20261018-02/GazeMouse-Setup-0.1.0-Preview.exe`.
- 182977080 bytes, SHA256
  `30888f234bac017df3867efcdd903b2df10a3b566475f91b283614cc4667cc61`.
  인접한 `.exe.sha256` 파일에도 기록했다. 코드 서명되지 않은 내부 검토본이다.
- 기반은 아래 최신 포터블 02의 동일한 1256개 파일이다. 앱 EXE·DLL·모델·포함 문서는
  바꾸지 않았으며, 설치 프로그램에만 긴 설치 경로의 복사 전 거부를 추가했다.
  기존 설치본 01·포터블·다른 후보·사용자 설정은 보존했다.
- Inno Setup 6.7.3 컴파일 exit 0, 141.687초.
  `work/installer-native-20261018/compiler-02.log`.
- 사용자 승인 후 **관리자 아닌 일반 사용자 권한으로 실제 설치·촬영 없는 점검·제거를
  통과했다.** 설치된 1256개 파일의 SHA256, HKCU 등록, 두 시작 메뉴 바로가기를 확인했다.
  촬영 없는 실행 5종도 통과했고 제거 후 지정 설치 폴더·앱 등록·메뉴 그룹이 없었다.
  `work/installer-check-22b67fd231434d5e9436283b60a0b8e5/report.json`,
  `work/package-check-37f959ea239949ccb036aca936d2d632`.
- 기존 `%LOCALAPPDATA%/GazeMouse` 파일의 전후 해시 목록이 같다. Credential Manager나
  Windows 전체 상태를 감사한 결과는 아니다. `user-data-before-03.json`과 `user-data-after-03.json`.
- 실제 파일/빈 디렉터리의 상대 길이를 컴파일 때 계산한다. 이 패키지의 설치 루트 예산은
  UTF-16 143단위다. 144단위 경로는 `PrepareToInstall`에서 전용 안내/exit 7로 거부됐고
  설치 폴더·등록·메뉴가 생성되지 않았다.
  `work/installer-path-check-cc88add5e9474498a62b96d8906efa67/report.json`.
  [Inno의 설치 전 오류 처리](https://jrsoftware.org/ishelp/topic_scriptevents.htm),
  [Windows 경로 제한](https://learn.microsoft.com/en-us/windows/win32/fileio/maximum-file-path-limitation).
  기본 설치 경로를 권장하며 Windows long-path 정책을 변경하지 않는다.

이 설치 검증은 실제 시선·마우스 입력·MediaPipe 통신 개인정보·전체 native 재배포 조건·
정식 GitHub 출시 합격을 대신하지 않는다. 이 과정에서 카메라·추론·온라인 Jev·실제 입력·
통신 탐침·방화벽/전역 설정 변경·공개는 하지 않았다. `CAMERA_PRIVACY_BLOCK`을 유지한다.

첫 01 설치 시험은 중복 GUID가 들어간 긴 시험 경로의 파일 복사에서 exit 5/MoveFile code 3으로
실패했다. Inno rollback과 지정 잔류 없음을 확인한 뒤 짧은 시험 경로로 동일 01의 실제
설치·제거가 통과했다. 실패/재시도 보고서 `4b4822b7f624473e993fd96b5d963ab5`와
`726c25a274ca43b09e5c2c18b44d9079`를 `work/installer-check-*`에 보존했다.
그 원인을 설치 프로그램에도 반영한 것이 위 02다. 성공 결과로 첫 실패를 덮어쓰지 않는다.

## 최신 고지 보완 포터블 프리뷰 (2026-10-17, 02)

이전 01과 기반 후보는 보존했다. 실행 파일·DLL·모델을 바꾸지 않고 Qt/PySide의
버전별 고지·귀속 자료 19개를 기존 수집기에 연결했다. 다른 버전에는 재사용하지 않는다.

- ZIP: `dist/portable/native-preview-20261017-02/GazeMouse-0.1.0-Windows-Preview.zip`.
- SHA256: `513a21f6ed8d1d09a5752845bd85d4fc381a946e78a08ff0a737b29eab3cd942`.
  341825688 bytes. 인접한 `.zip.sha256`에 같은 값을 기록했다.
- 공식 Qt/PySide 6.11.2 소스 아카이브 4개를 내려받아 크기·SHA256을 대조했다.
  원본은 `dist/qt-source-review-6.11.2-20261017`에 출처·체크섬과 함께 별도 보관한다.
  앱 ZIP에는 소스 아카이브를 넣지 않았고 소스/빌드 스크립트를 실행하지 않았다.
- 새 고지 19개는 아카이브의 원문과 byte 단위로 일치한다. 귀속 JSON·헤더를 .txt로
  보관하며 기존 GPL/LGPL 등 원문을 유지했다. [범위와 남은 조건](DEPENDENCY-REVIEW.md).
- 고지 파일은 71→90개이며 패키지는 1256개 파일이다. ZIP CRC·checksum과 모든 파일의
  작업 복사본/ZIP/추출본 SHA256이 일치한다. 기반 후보 대비 변경은 고지·안내 자료뿐이다.
- 관련 최종 자동 78개, Ruff lint/format, 일반 사용자 권한의 촬영 없는 실행 5종 통과.
  `work/qt-notices-20261017/tests-03.xml`, `verification.json`,
  `work/package-check-5a7d7a1bba6e475d822e6e01d9999e0b`.
- 소스 아카이브 확보는 실제 wheel의 완전한 대응 소스·빌드 옵션·라이브러리 교체 검증이
  아니다. 개인정보/전체 native 재배포/실사용·출시 합격은 여전히 false다.

`Preview-UI.cmd`는 촬영·실제 입력을 끈 전용 설정 경로로 실행한다. 관리자 UAC·설치·
실제 촬영·추론·입력·온라인 Jev·GitHub 업로드는 이번 단계에서 하지 않았다.

## 이전 내부 포터블 프리뷰 (2026-10-17, 01)

- ZIP: `dist/portable/native-preview-20261017-01/GazeMouse-0.1.0-Windows-Preview.zip`.
- SHA256: `ab1025a031d5196ba79c9ef92530eff755bd3c3e5f55441668ac726f72214389`.
  인접한 `.zip.sha256` 파일에도 기록했다. 크기는 341796077 bytes다.
- 압축을 푼 `GazeMouse/Preview-UI.cmd`는 `--preview --no-camera`와 이 프리뷰 전용
  설정 경로로 실행한다. 관리자 권한·설치가 필요하지 않다. [사용 안내](USER-GUIDE.md).
- 기반은 아래 02 후보다. 원본을 보존하고 새 작업 복사본에서 안내서만 갱신했으며,
  `Preview-UI.cmd`와 `DEPENDENCY-REVIEW.md` 두 파일을 추가했다. 실행 파일·DLL은 동일하다.
- ZIP CRC·checksum과 원본/작업 복사본/ZIP/추출본을 대조했다. 복사본의 1237개 파일이
  ZIP 및 추출본과 모두 일치한다. 원본과의 차이는 위 문서·실행 안내 파일뿐이다.
- 고지 대조는 Python 및 의존성 38개 배포 메타데이터의 고지 파일 71개와 목록,
  소스-native 고지 42개+manifest, OpenCV SDK 고지 31개 및 네 DLL hash를 포함한다.
  [해당 후보의 의존성 검토 범위와 남은 조건](DEPENDENCY-REVIEW.md).
- 추출본의 촬영 없는 실행 5종은 일반 Windows 사용자 권한(관리자 아님)에서 모두 통과했다.
  `work/package-check-e9f654cec6e14d8292c1c70aa0def181`.
  최초 제한된 실행 환경의 self-test 45초 시간 초과 기록도 보존한다. 같은 산출물을
  일반 사용자 실행 환경에서 확인한 것이며 제한 환경의 실패를 합격으로 바꾸지 않았다.
- 종합 파일 대조: `work/portable-prep-20261017/verification.json`.
  설치·제거/코드 서명/GitHub 공개/실제 촬영·추론·입력·온라인 Jev 시험은 하지 않았다.
  개인정보·전체 native 재배포·출시 합격 플래그는 모두 false다.

관리자 localhost 기록 조회는 사용자가 승인했지만 외출 중이라 UAC 실행을 취소했다.
직접 Windows 관리자 승인이 가능한 때 해당 시험을 재개한다. 촬영 차단은 그대로다.

## 기반이 된 내부 후보 (2026-10-16)

후속 패키징에서 사용하지 않는 Qt PDF 플러그인을 제외한 후보
`dist/native-candidate-20261016-02/GazeMouse`를 새로 만들었다. 이전 01은 보존했다.
빌드 exit 0, 관련 118개/21.40초와 촬영 없는 실행 5종 통과.
`work/package-check-b6ca45a229964c40a8db16feb6394abf`.
메인 31개/작업자 16개(각 entry 포함) 코드와 DLL/고지 대조도 통과했다.
파일 목록은 Qt6Pdf.dll/qpdf.dll 두 개만 줄었고 총 4662896 bytes(약 4.45 MiB)를 제외했다.
`work/native-runtime-20261016/candidate-bundled-sources-02.json`.
Windows/offscreen/JPEG/SVG는 유지하며 외부 PDF 뷰어 조작 기능을 제거한 것이 아니다.

02 EXE SHA256: `60f059543ab41251079a11c41a5eb7c875038f40d65b89a9cb5d3c6cd2cd0a53`.
02 CameraWorker SHA256: `1437577fc3635d15f86f236eb6a561586c1716ca20f8f4be6c9b365c37147e40`.
새 후보도 촬영 차단/개인정보·배포 미검증 상태는 동일하다. 관리자 기존 기록 조회는
승인 대기이며, 실제 입력·설치·공개 승인을 추정하지 않는다. 다음의 전체 2001개 결과는
PDF 빌드 훅 변경 전이고, 이번 패키징 변경에는 관련 검사와 새 실제 패키지 점검을 적용했다.

보정 표본 축 검증과 실제 입력 제출 시점의 600ms 클릭 잠금·비클릭 이벤트 거부를 포함한
최종 전체 **2001개/283.775초**, 실패/오류/skip 0이다. Ruff도 통과했다.
이전 실행본/설정은 보존한 채 새 후보를 별도 경로에 빌드했다.

- 후보: `dist/native-candidate-20261016-01/GazeMouse`.
- 소스 대조: `work/native-runtime-20261016/candidate-bundled-sources.json`.
  메인 31개/작업자 16개(각 entry 포함)의 모든 번들 프로젝트 코드가 현재 소스와 일치한다.
  네 DLL hash와 소스-native 고지 42개+manifest 포함 hash도 확인했다.
- 촬영 없는 실행 5종: `work/package-check-3ba439c7927f4a8dba77d4db4a83727b`.
  UI·표적 준비·빈 성능 집계·UIA/offline Jev·작업자 촬영 거부/종료를 통과했다.
- EXE SHA256: `a13301132f56e1413b789b17b0809b6a4718ca088cdd4274978d28ad4c5670db`.
- CameraWorker SHA256: `fd6b12e22e6eb4c9cfdfbd58bcd38a79c892955299435cda3b87f3a9411e57ed`.

이 후보는 카메라/native gate를 유지하는 내부 검토본이다. 이번 실행은 실제 촬영·추론·입력·
외부 Jev·설치/제거·GitHub 공개를 하지 않았으며, 실사용 가능/개인정보/출시 합격이 아니다.
전체 native 고지 조건 감사도 미완료다. 아래 2026-10-15 후보와 다른 새 산출물이며,
이전 후보/ZIP/설치 파일을 덮어쓰지 않았다. 필요한 카메라 시험은 승인됐고 관리자 기록
조회는 별도 승인/실행 대기다. 실제 입력·설치·공개 권한은 자동으로 추정하지 않는다.

## 이전 상태 (2026-10-15~16 고지 보완 당시)

2026-10-16 소스 빌드 DLL의 고지 보완을 추가했다. 실제 링크 입력과 캐시에서 확인한
20개 소스 구성의 원문·출처 42개 파일을 고정하고, 새 native 패키징이 DLL 일치·원문 해시를
검사한 뒤 포함하도록 연결했다. 기존 후보 EXE/폴더는 변경하지 않았다.
이는 고지 수집·패키징 보완이며 전체 재배포 검토나 출시 합격이 아니다.
[원문 출처와 검증 범위](NATIVE-NOTICES.md).

Apple 스타일 UI 소스와 촬영 없는 프리뷰를 마무리했다.
`dist/apple-ui-preview-20261015-verified/GazeMouse/Preview-UI.cmd`로 확인한다.
관련 150개 UI 테스트와 저장된 프리뷰의 소스 대조 기록은 `work/apple-ui-20261015/`에 있다.

기존 **전체 92% 추정은 산정 근거가 없어 철회했다.** 아래 92% 표기는 과거 작업 이력이지
현재의 실사용 가능성이나 출시 준비율이 아니다. 전체 완료일도 실제 합격 결과 전에는 확정하지 않는다.

MediaPipe 0.10.35 C API의 Windows 소스 빌드와 제한된 합성 호환성을 확인했다.
별도 후보 패키징·새 DLL 식별·통신 탐침 없는 격리 합성 시험 도구의 관련 **174개 테스트**를
통과했다. 최종 전체 회귀는 **1902개/301.82초**, 실패/오류/skip 0이다.
14차 DLL의 필수 29개 함수·의존성 검사와, 새 시험 복사본의 capability 없는 AppContainer에서
**검은 이미지 30개의 실제 추론 콜백**을 통과했다. 실제 로드 경로/hash도 일치했고
child 종료·profile/RX 제거와 OS 잔류 없음(매핑/저장소/시험 루트 ACL)을 확인했다.
이 시험은 통신을 관찰하지 않았으므로 개인정보 인증이나 실제 얼굴/시선 성능 합격이 아니다.

새 내부 후보는 `dist/native-candidate-20261015-01/GazeMouse`다. 메인/CameraWorker에 같은
DLL과 OpenCV를 배치했고, 선택한 7개 frozen 모듈은 현재 소스와 일치한다. 촬영 없는 점검
**5종 모두 통과**(UIA/worker UIA, offline Jev, 촬영 거부/종료 포함).
`Preview-UI.cmd`는 촬영·실제 입력 없이 별도 설정 디렉터리로 실행한다.
기존 앱/설정과 Apple 프리뷰는 보존했다. 설치·GitHub 공개는 하지 않았다.

남은 출시 조건은 런타임 개인정보, 실제 보정/시선/클릭의 원래 성능·오작동 기준,
설치/제거와 제3자 고지 조건, 정식 GitHub 배포이다.
실제 촬영·입력·새 시스템 정책·설치/공개 배포는 각각 필요한 승인을 받은 범위에서만 진행한다.

## 현재 프리뷰·설치 파일 (2026-10-11)

화면 구성/배율 변경 시 보정·확대·대기 클릭을 취소하는 최신 소스로 전체 **1843개/210.15초**,
Ruff·141개 포맷을 통과했다. 새 패키지와 ZIP 추출본 각각 촬영 없는 실행 점검 5종,
CRC·checksum과 전체 **1160개** 파일 내용 대조를 확인했다. 이전 산출물은 보존한다.

- 패키지: `dist/display-preview-20261011-c806/GazeMouse`.
- ZIP: `dist/portable/display-preview-20261011-c806/GazeMouse-0.1.0-Windows-Preview.zip`.
- 설치 파일: `dist/installer-display-preview-20261011-c806/GazeMouse-Setup-0.1.0-Preview.exe`.
- 종합 기록: `work/display-preview-verification-20261011-c806.json`.

| 산출물 | SHA256 |
| --- | --- |
| GazeMouse.exe | `515d58af4cb464b47abd1a3838b6bfbf7f30cb59729a6f83c5b124cf0f50d1a3` |
| CameraWorker.exe | `6521296153a9eac77d13a1ff7c43288e03e5c9460724c22bd4c167f038442c83` |
| Preview ZIP | `245db1e7646258d1b8a1537633f35b7119a7cc0cf0a9f10af18ace072b31f8f1` |
| Setup Preview.exe | `1ace3f7d8b4c89974c81d8d0ac9d8c4ceeca082c2c8c066e4d25f26f63604e1e` |

명시적 승인으로 공식 Inno Setup **6.7.3** 컴파일러를 현재 사용자 전용으로 설치했다.
공식 배포 asset digest와 유효 Pyrsys B.V. Authenticode를 확인했다.
[공식 검증 안내](https://jrsoftware.org/isdl-verify.php).
컴파일러는 `%LOCALAPPDATA%/Programs/Inno Setup 6/ISCC.exe`에 있다.
Gaze Mouse 설치 파일은 컴파일만 확인했고 **코드 서명되지 않았다**. 본앱 설치·제거 시험은
별도 승인 대기다. 해시는 손상 확인용이지 이 프리뷰의 게시자 인증이나 실사용 안전성 증거가 아니다.
촬영/native factory 차단·개발 추정 약 92%를 유지한다. 실제 촬영·통신/추론 개인정보·입력과
성능/정확도·설치/제거·제3자 조건·GitHub 출시 합격은 남아 있다. Git/GitHub 업로드는 하지 않았다.

## 이전 프리뷰 (2026-10-08 빌드, 2026-10-11 재확인)

배포 검사 수정을 포함한 전체 **1830개/349.77초**가 통과했고 새 앱·카메라 작업자와 ZIP을
저장했다. 원본/추출본 각각 camera-free 5종과 ZIP CRC·checksum·필수 파일/모델 검사를 통과했다.
2026-10-11에도 소스/빌드 입력 158개와 EXE/ZIP 해시를 확인하고, 원본·추출본·ZIP의
전체 1160개 파일 내용이 동일함을 재확인했다. 이전 패키지를 덮어쓰거나 설치하지 않았다.

- 패키지: `dist/package-boundary-preview-20261008-c87f/GazeMouse`.
- ZIP: `dist/portable/package-boundary-preview-20261008-c87f/GazeMouse-0.1.0-Windows-Preview.zip`.
- 앱 SHA256: `cde2484b8ca0f2b0cd76a0eaa4757ae06377438343aa036e1fc18df0f8974136`.
- 작업자 SHA256: `89bf28839974899b2fd45cf830026d7b2a0dc44f5763aaa7ee5981de13b5f40a`.
- ZIP SHA256: `4162b61bbba5e5a85d8db329dddc6db86fe510ba2812bbf7159b096e04bcada9`.

촬영/native factory 차단은 유지한다. 카메라 없는 실행과 손상 검사는 게시자 인증·실제 시선
성능·개인정보·복구/전체 runtime 신뢰·제3자 조건·설치/제거·정식 GitHub 출시 합격이 아니다.
IPv6 지원 환경과 설치 도구 확보, 새 native/실사용/설치/공개 권한 및 검증이 남아 있다.
Git/GitHub 업로드는 하지 않았다. 개발 추정 약 92% 유지. [검증 범위](VALIDATION.md).

## 배포 검사 구현 당시 이력 (2026-10-08, 전체 회귀/빌드 전)

패키지 상위 연결 경로·ZIP/checksum 출력 연결 경로와 실행 전 알려진 개인정보/숨김
경로 검사 보완을 저장했다. 최종 집중 75개/28.17초, Ruff·141개 포맷·PowerShell 문법과
기존 패키지의 실행 없는 새 검사를 통과했다. 최신 소스 전체 회귀와 새 EXE/ZIP 빌드는 남았다.
아래 저장 프리뷰에는 이번 공통 검사 코드 수정이 들어 있지 않다. 기존 산출물은 보존했다.
시스템 설정·촬영/추론·실제 입력·설치/GitHub 업로드 없음. 차단과 약 92% 개발 추정을 유지한다.
[최신 검증 범위](VALIDATION.md).

## 이전 입력 오류 프리뷰 (2026-10-08, 배포 검사 수정 전)

입력 오류 정지/모드 전환 복구 안내와 오래된 확대 콜백 취소를 반영한 새 프리뷰다.
전체 1802개·최종 변경 조건 16개·안내 렌더 2개, 원본 camera-free 5종을 통과했다.
ZIP CRC/모델/필수 파일 검사와 전체 1160개 파일의 추출 전후 SHA256 동일성도 확인했다.
추출본 camera-free 실행 점검 5종도 통과했다. 이전 산출물은 보존하고 설치·GitHub 업로드는 하지 않았다.

- 패키지: `dist/input-fail-closed-preview-20261008-d509/GazeMouse`.
- ZIP: `dist/portable/input-fail-closed-preview-20261008-d509/GazeMouse-0.1.0-Windows-Preview.zip`.
- 앱 SHA256: `21cfe9da32fa9eadae6a8f457cc82b1d0a0482aafe8161f69414a687bd322528`.
- 작업자 SHA256: `92cb679dca454005c0a99f6b317c9c8a8e55d1c4d807965b29233fbfe1a6e243`.
- ZIP SHA256: `8d215a89138e6a49940a70fdf3617101c08ec9ed84eeaed98161c9d25e82c1fb`.

체크섬은 손상 확인용이다. 실제 촬영/시선·개인정보·설치/제거·전체 native 고지 조건·
정식 공개 합격을 대신하지 않는다. 촬영/native factory 차단·개발 추정 약 92% 유지.
[상세 점검](VALIDATION.md).

## 이전 입력 재개 안전성 프리뷰 (2026-10-08)

버튼 해제 실패 후 재개와 종료 후 재승인을 차단하고, 복구 안내를 추가한 앱·카메라 작업자를
기존 빌드 절차로 새 경로에 컴파일했다. 이전 EXE/ZIP은 보존했다.
촬영/native factory 차단은 유지하고 설치·Git/GitHub 업로드는 하지 않았다.

- 패키지: `dist/input-safety-preview-20261008-c247a/GazeMouse`.
- ZIP: `dist/portable/input-safety-preview-20261008-c247a/GazeMouse-0.1.0-Windows-Preview.zip`.
  인접한 `.zip.sha256` 파일은 손상 확인용이며 게시자 인증은 아니다.
- GazeMouse.exe SHA256:
  `2ff6f26f7d79bcb556f4422226c40b36c4db42bade6fab54d8c814bce6a3fbe9`.
- GazeMouse-CameraWorker.exe SHA256:
  `fba4edbf8bb7164b709378a2af8a3fe5b0e2160072e58d9d7a56eca44c63f2ff`.
- ZIP SHA256:
  `e38a5976627e63a6df1942ff9ec09d1887ecd114bde67b3a1518a91c4791b97f`.

제품 수정 후 전체 1787개, 이후 렌더 테스트 보완 후 관련 87개와 안내 렌더 2개,
원본과 ZIP 추출본 각각 camera-free 점검 5종을 통과했다.
CRC·필수 파일/모델/개인 경로 검사, 1160개 전체 파일의 SHA256 동일성도 확인했다.
복구 안내 자체 위젯 이미지는 기존 Windows 글꼴을 QA 프로세스에만 읽어 380/900px에서
확인했다. 전체 데스크톱 외관·스크린리더·실사용 시선 성능을 검증한 것은 아니다.
카메라 작업자는 촬영을 거부한 뒤 종료했으며 실제 Jev 통신/촬영/추론/입력은 하지 않았다.
별도 통신 기록 판독 도구는 개발용 소스에 유지하고 EXE 기능으로 포함하지 않는다.
[점검 기록](VALIDATION.md).

MIT LICENSE·사용 안내·제3자 고지를 포함하지만 간접 native 전체 재배포 조건, 설치/제거·
촬영 개인정보·원래 실사용 기준·정식 공개는 미검증/미승인 상태다.
IPv6 환경 답변을 기다리며 같은 native 통신 시험은 반복하지 않는다. 개발 추정 약 92% 유지.

직전 `dist/current-source-preview-20261008-b9850/GazeMouse`와 해당 ZIP은 입력 안전성 수정 전
산출물로 보존한다. 당시 관련 70개·camera-free 5종과 ZIP 해시 대조 기록은
[이전 검증 이력](VALIDATION.md)에 유지한다.

## 이전 소스·패키지 검증 이력

2026-10-07 차단 어댑터·대기 작업자·보호 기록/오류 정리 연결의 집중 호환성 449개는 통과했다.
실제 native 활성화/촬영 차단은 유지하며 새 EXE/ZIP을 만들지 않았다. 아래 기존 패키지와
1377개 전체 결과는 이번 기존 모듈 변경 전 자료다. 새 소스 기능을 구형 EXE의 기능으로
표시하지 않는다. [현재 연결 상태](CAMERA-NETWORK-POLICY-DESIGN.md), [검증 기록](VALIDATION.md).

같은 날 context 오류 수정 후 사용자 관리자 시험에서 4개 Add가 성공했으나 commit 전
sublayer 소유 대조에서 실패했다. rollback/profile 삭제는 확인했고 상세 재시험에서 weight만
요청 65535/반환 65534로 달랐다. 생성 요청과 엄격한 검증을 같은 명시 값 65534로 수정하고
집중 모의 283개를 통과했다. 이후 관리자 실행에서 sublayer 대조는 통과하고 개별 필터 header
소유 대조에서 중단됐다. 상세 결과에서 flags만 INDEXED(64)로 달라 해당 플래그를 명시 요청하고
정확히 대조하도록 수정했다. 다른 bit/소유 불일치는 거부하며 집중 모의 298개를 통과했다.
이후 사용자 관리자 실행에서 fresh profile과 규칙 4개의 생성·commit 전후 대조·정리,
보호 기록 확인·profile 제거가 실제로 통과했다(passed=true, failures 0, 104ms).
이는 정상 수명의 제한된 시험 합격이지 통신 차단/worker·고아 복구/촬영 개인정보/실사용·출시
합격이 아니다. GUI/native factory·촬영 차단과 기존 EXE/ZIP은 그대로다. 같은 시험을 반복
요청하지 않으며 다음 native 범위는 별도 승인으로 진행한다. [성공 범위와 검증 기록](VALIDATION.md).

이후 작업자 준비 경로의 적용 전 필터 대조·작업자 재검증과 적용 후 검사를 연결하고 집중 모의
318개를 통과했다. 실제 Windows 작업자 경로의 검증을 대신하지 않으며 기존 EXE/ZIP에는
반영하지 않았다. source/native factory·촬영 차단과 실사용 배포 미완료 상태는 유지한다.

2026-10-08 시험 도구 연결의 집중 모의 384개 이후 사용자 관리자 실행에서 정상 정지 작업자
token/Job·필터 대조·health 및 작업자/정책/handles/pipes·임시 profile/RX 정리가 실제로 통과했다
(passed=true, failures 0, 1188ms). 정상 inert 수명만 검증했으며 resume/통신/촬영은 없다.
실행 중 보호·실제 통신 차단·비정상 종료/고아 복구·촬영 개인정보·실사용/출시는 미완료다.
이번에는 상태 문서만 갱신했고 gate·기존 EXE/ZIP을 유지했다. [성공 범위](VALIDATION.md).

이후 별도 네트워크 opt-in과 소유 filterId 이벤트 대조를 소스에 연결하고 집중 모의
517개를 통과했다. 실제 새 통신 시험은 승인·실행하지 않았으며 기존 EXE/ZIP에도 반영하지
않았다. 정상 제한 통신 시험이 합격해도 전체 개인정보·복구·실사용/출시 합격은 아니다.
factory/촬영 gate 유지, Git 변경 없음. [새 시험 경계](CAMERA-NETWORK-POLICY-DESIGN.md).

그 뒤 승인된 실제 제한 시험에서 netsh 표기 오류를 수정하고 IPv4 TCP·UDP 전용 규칙의
drop과 정상 정리를 확인했다. IPv6 미확인으로 전체 시험은 passed=false이며 촬영/추론
개인정보·복구·실사용/출시 합격이 아니다. 최종 집중 모의 524개와 Ruff·139개 포맷 통과.
이 수정도 기존 EXE/ZIP에 반영하지 않았고 Git 업로드도 하지 않았다. gate는 유지한다.
[실제 결과/원본 해시](VALIDATION.md).

## 기존 버전을 보존하는 빌드

프로젝트 폴더에서 사용하지 않은 출력 이름을 정한다.

```powershell
.\scripts\build.ps1 -PackageDirectory 'dist/new-preview/GazeMouse'
```

`dist` 안의 새 `GazeMouse` 폴더만 허용한다. 기존 출력, 링크/junction, 상위 경로 이동은
거부한다. 메인 앱과 카메라 작업자를 같은 새 패키지에 빌드하며, 별도 work 디렉터리에서
spec·캐시를 생성한다. 기존 실행 중인 앱을 종료하거나 예전 폴더를 교체하지 않는다.
컴파일 실패의 부분 산출물은 성공한 배포본으로 취급하지 않고 보존한다.
새 빌드는 `docs/USER-GUIDE.md`를 패키지의 `USER-GUIDE.md`로 복사해 오프라인 안내를
함께 배포한다. 프로젝트의 MIT `LICENSE`도 패키지 루트에 포함한다. 사용 안내나 프로젝트
라이선스가 누락된 소스 트리는 빌드 시작 전에 거부한다. 제3자 고지는 별도로 유지한다.

설치 없는 프리뷰 ZIP은 동일한 패키지를 지정한다.

```powershell
.\.venv314\Scripts\python.exe scripts/package_preview.py --package 'dist/new-preview/GazeMouse' --output 'dist/portable/new-preview.zip'
```

ZIP과 checksum은 새 경로 전용이다. 기존 패키징 단계의 필수 파일·모델·개인 데이터 제외
검사는 유지한다. 프로젝트 LICENSE·사용 안내·제3자 고지는 반드시 존재하고 비어 있지
않아야 한다. 누락·빈 파일이면 ZIP이나 checksum 출력 디렉터리를 만들기 전에 거부한다.
소스의 격리 준비 검사도 같은 필수 파일 기준을 사용한다. 구형 프리뷰는 삭제하지 않지만
이 문서가 없는 패키지는 새 배포/격리 준비 입력으로 인정하지 않는다.
앱을 실행하거나 카메라를 켜는 명령이 아니다.

## 제3자 고지와 Qt 구성 (2026-10-04)

`collect_notices.py`는 설치된 wheel 기록에서 라이선스·저작권·고지 문서를 복사한다.
dist-info 밖에 있는 폰트/native 고지도 `bundled/` 아래에 포함하고, `dragon4_LICENSE.txt`
같은 접두사 이름도 수집한다. 코드/XML·절대 경로·상위 경로 이동·Qt 상업용 참조는 제외한다.
metadata 경로는 기존 구조를 유지한다. 고지 수집은 native 의존성 전체나 법적 의무 충족의
증명이 아니며 원문을 추정해서 만들어 넣지 않는다.

앱은 Qt Widgets만 사용한다. 기본 GUI hook이 가져오던 가상 키보드 플러그인은 앱의
후속 범위인 자체 키보드와 무관하며, 새 `scripts/hooks/hook-PySide6.QtGui.py`에서 해당
플러그인만 제외한다. 표준 Qt 의존성 수집과 qwindows/qoffscreen 등은 유지한다.
[Qt 6.11 Virtual Keyboard의 공식 문서](https://doc.qt.io/qt-6.11/qtvirtualkeyboard-index.html)는
상업용 또는 GPLv3 조건을 명시한다. 사용하지 않는 이 구성의 제거는 프로젝트 MIT 정책을
바꾸지 않으며 Qt 전체를 MIT로 바꾸거나 재배포를 승인하는 조치도 아니다.

이 단계 패키지는 `dist/license-review-preview-20261004/GazeMouse`이며 이전 프리뷰를
덮어쓰지 않는다. 새 EXE와 ZIP에서 VirtualKeyboard 항목이 없고 Dragon4·DEJAVU·STIX 고지가
포함됐으며 59개 집중 회귀와 카메라 없는 패키지/추출본 점검을 통과했다.

설치 wheel에 없던 PySide 6.11.2 LGPLv3/GPLv3와 FlatBuffers 25.12.19 Apache 2.0 원문은
공식 upstream의 해당 태그에서 받아 `third_party/licenses`에 보존했다. 로컬 원문 해시는
인증서 검증 HTTPS 응답과 동일하며 `manifest.json`에 버전/URL/해시가 있다.
수집기는 정확한 패키지·버전만 오프라인으로 보완하며 파일 변경/누락/링크/잘못된 경로를
고지 출력 생성 전에 거부한다. 미검토 버전에 예전 원문을 자동 적용하지 않는다.
빌드가 원문을 자동 다운로드하지 않으며 버전 변경 시 자산·manifest를 함께 검토해야 한다.
출처 manifest와 원문을 패키지에 포함한다. [원문 출처와 검증 범위](../third_party/licenses/README.md).

2026-10-04 고지 보완 당시 최신 패키지는 `dist/upstream-licenses-preview-20261004/GazeMouse`다. 검증된 실행
파일을 그대로 새 폴더에 복사하고 고지만 보완했으며 EXE 해시는 이전과 같다.
74개 집중 회귀, 원본/ZIP 새 추출본의 카메라 없는 기본 점검을 통과했다.
2026-10-04 당시 이 고지 변경을 포함한 제품 소스 전체는 1377개, 실패·오류·skip 0으로 통과했다.
이후 차단/작업자 구현의 집중 회귀와 실제 제한 시험은 위 기록이며 전체 제품 재검증을 대신하지 않는다.
wheel 고지 MISSING 0은 전체 native 라이선스 검토나 공개 승인으로 해석하지 않는다.

공개 바이너리 배포 전 아직 필요한 확인:

- 위에 보완한 것은 라이선스 원문이다. 배포하는 라이브러리의 저작권·귀속 고지와 간접
  native 구성까지 모두 대응했는지는 별도 확인해야 한다.
- 포함된 Qt 및 간접 native 구성별 적용 조건·소스 접근·라이브러리 교체 경로를 확인한다.
  [Qt 공식 의무 안내](https://www.qt.io/development/open-source-lgpl-obligations)와
  [Qt 6.11 라이선스 구성](https://doc.qt.io/qt-6.11/licensing.html)을 기준으로 검토한다.
  원문 출처 링크만으로 대응 소스 제공·교체 경로를 검증했다고 표시하지 않는다.
- 실제 설치/제거, 카메라 개인정보 및 원래 실사용 기준을 별도로 검증하고 공개 권한을 받는다.

## 설치 프로그램 입력

Inno Setup이 이미 설치된 환경에서 같은 패키지 폴더를 전달한다. 새 설치 도구는 명시적
승인 없이 설치하지 않는다. 실제 Gaze Mouse 설치·제거 시험에도 별도 승인이 필요하다.

```powershell
$packageDirectory = (Resolve-Path -LiteralPath 'dist/new-preview/GazeMouse').Path
$installerOutputDirectory = [IO.Path]::GetFullPath('dist/installer-new-preview')
$innoCompiler = Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'
if (-not (Test-Path -LiteralPath $innoCompiler -PathType Leaf)) { throw 'Set the installed ISCC.exe path first.' }
& .\scripts\verify-build.ps1 -PackageDirectory $packageDirectory -PreflightOnly
if (-not $?) { throw 'Incomplete package; installer compilation is not allowed.' }
& $innoCompiler ('/DPackageDirectory=' + $packageDirectory) ('/O' + $installerOutputDirectory) scripts/installer.iss
if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed.' }
$installers = @(Get-ChildItem -LiteralPath $installerOutputDirectory -Filter 'GazeMouse-Setup-*.exe' -File)
if ($installers.Count -ne 1) { throw 'Expected exactly one compiled preview installer.' }
$installer = $installers[0]
$checksum = (Get-FileHash -LiteralPath $installer.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
($checksum + '  ' + $installer.Name) | Set-Content -LiteralPath ($installer.FullName + '.sha256') -Encoding ascii
```

`PackageDirectory` 생략 시 기존 `dist/GazeMouse`를 사용한다. `/O` 출력은 새 경로로 지정해
이전 설치 프로그램을 보존한다. 사용자별 설치와 기본 미리보기 실행 정책은 유지한다.
설치 스크립트는 실제 입력 패키지의 파일·빈 디렉터리를 재귀적으로 측정해 설치 경로 예산을
계산한다. GUI와 `/VERYSILENT /DIR=...` 모두 복사 전 같은 검사를 거친다. 한 패키지에서
확인한 143단위를 모든 버전에 고정 적용하지 않는다. 긴 경로는 짧은 폴더로 바꾸며 시스템
레지스트리나 Windows 정책을 수정할 필요는 없다.
`verify-build.ps1`은 ZIP 추출본·설치된 패키지의 검사에도 사용하므로 LICENSE·안내·고지
누락 또는 빈 파일은 앱 smoke/self-test 실행 전 거부한다. `-PreflightOnly`는 앱을 실행하지 않는다.
원래 패키지/상위 경로와 내부 연결 항목을 거부하고 숨김 항목을 포함한 알려진 개인정보
이름도 검사한다. 공개 certifi CA 묶음 예외를 유지한다. 이 검사는 게시자/전체 개인정보 인증이 아니다.

실제 로컬 설치·제거를 승인받은 경우에만 다음을 실행한다. PowerShell 7이 필요하며,
기존 Gaze Mouse 설치·메뉴·프로세스가 있으면 건드리지 않고 중단한다. 고유한 프로젝트
시험 폴더에 설치하고 촬영 없는 점검 뒤 생성된 제거 프로그램으로 제거한다. 실패 기록과
정리 불확실한 대상은 보존한다. 기본 CI 호출은 기존처럼 임시 `RUNNER_TEMP`를 사용한다.
로컬 설치 권한을 가장하려고 `RUNNER_TEMP`를 임의로 설정하지 않는다.
인접한 `.exe.sha256`의 digest·파일명이 일치해야 설치 프로세스를 시작한다. 누락/변조/
추가 행과 확인 파일의 연결 경로는 거부한다. SHA256의 대소문자는 구분하지 않는다.
이 파일은 GitHub 수동 빌드에도 포함되지만 게시자 인증이나 실행 안전성 보증은 아니다.

```powershell
& .\scripts\verify-installer.ps1 `
  -InstallerDirectory dist/installer-native-preview-20261018-02 `
  -PackageDirectory dist/portable/native-preview-20261017-02/GazeMouse `
  -AllowLocalInstallTrial
```

## 공개 전 남은 결정과 확인

- 프로젝트 소스 라이선스: 사용자가 2026-10-04 표준 MIT를 최종 선택했다. 상업적 재배포
  금지 조건은 적용하지 않는다. `LICENSE`와 MIT 메타데이터를 포함하며 외부 라이브러리의
  라이선스·고지는 각각 유지한다. 저작권자는 사용자가 지정한 `yookh114`다.
- 카메라 개인정보 격리: 실제 확인 전에는 촬영 차단을 유지한다.
- 코드·패키지 자동 회귀: 날짜별 증거와 변경 후 관련 검사는 위 기록과 [검증 기록](VALIDATION.md)을
  따른다. 테스트 수를 합산하거나 모의/촬영 없는 점검을 실제 사용자 합격으로 대체하지 않는다.
- 기본 파일 구성·ZIP 추출 및 특정 내부 설치본 02의 실제 설치/점검/제거는 확인했다.
  업데이트 설치·다른 Windows 계정/환경·코드 서명·전체 제3자 재배포 조건은 이 시험에 포함되지 않았다.
- GitHub 공개 게시: 승인된 범위에서 수행하며 키·설정·사용자 보정·영상·work 보고서를
  게시하지 않는다. 개발 프리뷰를 정식 실사용 Release라고 표시하지 않는다.

checksum은 파일 손상 확인용이며 게시자 인증이나 실사용 검증을 대신하지 않는다.

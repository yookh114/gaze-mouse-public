# 검증 기록 · 2026년 10월

## 적응형 보정v4 (2026-10-28)

25개 이상 독립 보정 위치에서 선택된 눈의 2차/3차 모델을 비교한다. 훈련 fold마다 정규화하고
모든 표적을 한 번씩 제외해 예측한다. 3차는 각 fold의 10항을 독립적으로 결정할 수 있고,
점수가 15%+2px 여유로 좋고 최악점 오차가 기존/양눈 기준보다 2px 넘게 나빠지지 않을 때만
선택한다. 9/18점과 개선 없는 경우는 2차를 유지한다. v4에 모델 차수와 두 내부 점검 오차를
저장하며 v2/v3의 예측/correction과 파일 무수정 읽기를 유지한다. UI에는 내부 점검과
실사용 오차가 별개임을 표시한다.

최종 집중 93개/8.93초와 178파일 lint/format이 통과했다. 초기 90개 후 최악점 보호 재현과
구형 형식의 잘못된 차수 거부 3개를 추가했다.
`work/adaptive-calibration-focused-20261028-02.xml`이 최종 집중 검사다.
합성 곡선 왜곡/affine/noisy 세 경우 각 3seed의 독립 위치 예측과 구형 파일 roundtrip도
통과했다. 곡선 왜곡에서만 3차 선택/오차 감소, 나머지 6경우는 2차/기존 예측 유지를 확인했다.
`work/adaptive-calibration-compare-20261028-01/summary.json`은 실제 웹캠 성능이 아니다.
평균 점수는 개선되지만 최악점 오차가 113→121px로 악화되는 고정 seed26에서는 2차를 유지한다.
합성 380px 창의 점검 문구 표시도 확인했다. 실제 영상·특징 표본·입력은 사용하지 않았다.
후속 전체 2548개/599.197초/실패·오류·skip0도 통과했고, 274개 소스/고지는 검사 전후
같았다. `work/adaptive-calibration-20261028-full-01.json` 및 XML을 보존했다.
새 실행본 1324파일/GUI43·worker18·helper29 코드(entry 포함)/JPEG고지4개 대조와
촬영 없는 자체 점검·smoke --no-camera, 설치 파일 컴파일과 최종 해시 대조도 통과했다.
`work/adaptive-calibration-20261028-{build,static,native,compile,ready}-01.json`.
사용자 실제 정확도 확인과 전체 출시 합격은 아직 남아 있다.


## 정밀 보정 ·25점 추가 (2026-10-28)

CalibrationKind.PRECISION은5×5의25개 고유 표적을 지그재그 순서로 수집해 새로 계산한다.
기본 시작18점과 수동/재보정9점을 유지한다.25점 성공은 현재 실행의 준비를 충족하며
입력은 계속 정지 상태다. 취소·실패 시 기존 파일을 보존하고 보정 도움도 재사용한다.
새 검사에는 전체 표적 수집/5×5 화면 범위/18개만 수집했을 때 완료 거부/활성 입력 중
정밀 보정 진입 시 정지/취소 보존/완료 후 중복18점 방지/키보드와 응시로 버튼 접근을 포함한다.

합성 UI는 `work/calibration-25-20261028-render-03/`의main380과overlay25를 확인했다.
초기01/02의 offscreen 렌더에는 시스템 글꼴이 자동으로 등록되지 않아 네모가 표시됐다.
03에서 기존 합성 렌더 방식대로 Malgun Gothic/Segoe UI를 명시 등록해 한국어를 확인했다.
실제 카메라·영상·입력은 사용하지 않았다. 실제 사용자 정확도/성능 합격과 구분한다.

관련7개 모듈182개/297.243초가 실패·오류·skip 없이 통과했고273개 소스/고지 snapshot은
검사 전후 동일했다.177파일 lint/format도 통과했다. 이번25점 변경은 집중 회귀이며 전체
재실행이 아니다. 이전2517개 전체 회귀는 아래18·9 전환 소스의 결과다.
`work/calibration-25-20261028-focused-01.json` 및 XML을 보존했다.
새 패키지1324파일과 GUI43/worker18/helper29 코드(entry 포함),JPEG고지4개 대조 및
촬영 없는 자체 점검·smoke --no-camera도 각각exit0/종료로 통과했다.
`work/calibration-25-20261028-{build,static,native}-01.json`.

후속 전체2526개/746.023초/실패·오류·skip0이 통과했고273개 소스/고지는 검사 전후
동일했다. `work/calibration-25-20261028-full-01.json` 및 XML을 보존했다.
이 전체 회귀는25점 추가/v3 모델 소스의 결과이며 이후 적응형 모델 변경의 결과가 아니다.


## 기본18점·수동9점·빠른5점 제거 (2026-10-28)

새 앱 실행 후 첫 제어 시작은18개 고유 표적(6열·3행)을 수집한다. 저장된 보정이 있어도
이번 실행의 보정이 필요하며, 성공한 뒤에만 제어를 시작할 수 있다. 수동·재보정은9점으로
새로 계산하고, 수동9점 성공은 현재 실행의 준비를 충족한다. 일시정지·재개는 반복 수집하지
않는다. 취소/실패는 이전 파일을 보존한다. 카메라 설정·화면 문맥 변경은 준비를 해제한다.

빠른5점 버튼/분기/계산 메서드와 해당 구형 동작 검사만 제거했다. 저장된 v2/v3 모델과
기존 correction의 예측은 읽기 호환한다. Legacy correction 보존 검사를 별도로 유지했다.
새173개 집중 검사/219.36초와177파일 lint/format이 통과했다.
`work/calibration-18-9-focused-20261028-04.xml`. 초기162개 중7개는18점 문구 기대값을
갱신했고 모드UI 선택1개는 수정 없이 재검사에서 통과했다. 그 일시 실패의 원인은 확정하지 않는다.
핵심44개와 실패 관련16개 재확인도 각각 통과했으며 서로 합산하지 않는다.

합성 전용 렌더: `work/calibration-18-9-render-20261028-01/`의 main380/900과 overlay18/9.
실제 카메라 화면은 사용하지 않았다. 전체 회귀·실행본 검증은 별도로 기록하며 실제18점
수집의 사용자 시선 정확도·개인정보·성능 합격을 자동 검사에서 추론하지 않는다.

최종 전체2517개/654.271초/실패·오류·skip0이 통과했고273개 소스/고지 snapshot은
검사 전후 동일했다. `work/calibration-18-9-20261028-full-01.json` 및 XML을 보존했다.
새 실행본1324파일, GUI43/worker18/helper29 코드(entry 포함), JPEG 원문 고지4개를
대조했다. 촬영 없는 frozen self-test와 smoke --no-camera 각각exit0/종료를 확인했다.
설치 파일 컴파일과 source/payload/installer 최종 해시 대조도 통과했다.
`work/calibration-18-9-20261028-{build,static,native,compile,ready}-01.json`.


## 눈별 보정 선택과 빠른 재보정 품질 검사 (2026-10-28)

합성 고정점/별도 응시 표본에서 한쪽 눈의 추정값에만 흔들림을 넣으면 기존 양눈 평균의
위치 오차가 커지는 것을 재현했다. 초기 재현은15통과/3실패였고 빠른5점의 잘못된 표본도
기존 보정을 덮을 수 있었다. 원본: `work/gaze-eye-selection-red-20261028-01.xml`.
이는 실제 사용자의 위치 오차 원인이나 실사용 개선율을 측정한 결과가 아니다.

새 모델은 양눈 평균/각 눈의2축·6항을 비교하며, 지점 전체를 제외한 교차 검증의 정규화도
학습 지점만 사용한다. 표본 잔차를 지점별로 같은 비중으로 평가해 중앙값 뒤에 가려진
흔들림도 비교한다. 양눈 대비15%와2px의 점수 여유가 있어야 단안을 택한다.
빠른5점도 지점 전체 holdout/최대 오차와 기존 보정 대비 악화를 검사하고 실패 시 보존한다.
입력8특징·IPC·MediaPipe·제스처·카메라/통신 동의 경로는 바꾸지 않았다.

최종 집중56개/4.40초와176파일 Ruff check/format이 통과했다.
`work/gaze-eye-selection-focused-20261028-04.xml`. 좌/우 잡음, 양눈 유지, 저장/재보정,
v2 읽기 호환, 잘못된 눈 선택/누락 거부와 실제 GUI의 보정 파일 보존/입력 정지를 포함한다.
선택 경계 보완 전02의2실패/52통과도 보존했으며,03은54개 통과했다. 결과를 합산하지 않는다.
이후 전체2509개/616.79초/실패·오류·skip0과 별도01빌드/촬영 없는 실행 점검도 통과했다.
그러나 추가 합성 비교에서 조용한 눈의 한 지점에만 편향이 있으면 평균 점수는 좋아도
가장자리의 편향이 커지는 경우를 확인했다. 재현 검사1개는 수정 전에 실패했다.
단안의 최악 지점 holdout 오차가 양눈보다2px를 초과해 나쁘면 선택하지 않도록 보완했다.
최종 집중57개/4.84초와176파일 lint/format을 통과했다.
`work/gaze-eye-selection-focused-20261028-05.xml`, `work/gaze-precision-corner-red-20261028-01.xml`.
최종02전체 회귀는2510개/581.866초/실패·오류·skip0으로 통과했다.272개 입력 hash가 유지됐다.
최종02 build/static/native/compile/ready도 모두passed=true다.1324파일/코드/고지 대조와
frozen self-test/smoke --no-camera 각각exit0/종료를 확인했다. 이전 설치본도 읽기 확인했다.
`work/gaze-precision-20261028-{full,build,static,native,compile,ready}-02.json`.
사용자 UAC 승인 뒤 표준 제거·새 설치가exit0으로 완료됐다. CameraState와 설정·보정
tree hash가 제거 전·후·설치 후 동일했다. 일반medium token에서 새 설치본1324파일/
소유자·권한·전용등록·핸들 닫힘을 읽기 확인하고 새 GUI의 제목·응답true를 확인했다.
`work/gaze-precision-20261028-upgrade-02.json`, `-installed-readonly-02.json`, `-gui-02.json`.
카메라 준비·촬영 동의·제어 시작을 대신 누르지 않았다. 새9점의 실제 위치 정확도는 응답 대기다.
개인 데이터를 제외한 [검사 요약](test-results/2026-10-28-precision/summary.json)을 저장했다.
수정 전2509개 통과를 마지막 소스의 전체 검증으로 소급하지 않는다. 실제 사용자 개선은 미검증이다.


## 보정 도움 실행본 빌드·촬영 없는 점검 (2026-10-28)

마지막 전체2497개 통과 시 소스/고지272개가 현재 파일과 같음을 재확인했다. 제품 코드의
추가 변경 없이 새 main/worker/helper를 별도 출력 경로에 만들고 빌드 입력이 유지됐음을
검증했다. 최종1324파일과 프로젝트 코드GUI43/worker18/helper29개(entry 포함)를 소스와
대조했고 JPEG 원문 고지4개와 미리보기 capability1을 확인했다.

새 frozen self-test와 smoke --no-camera는 각각exit0, stderr0B였다. 모델 체크섬·로컬 JPEG
코덱·화면 밖 UIA·오프라인 Jev를 확인했으며 실제 촬영·추론·통신 탐침·입력을 사용하지 않았다.
설치 파일 컴파일exit0과 현재 입력/최종payload/installer 해시 대조도 통과했다.
`work/calibration-help-20261027-{build,static,native,compile,ready}-01.json`.

기존 설치본1324파일/소유자·쓰기 ACL·연결 경로·전용등록을 일반 사용자 token으로 읽기
확인하고 핸들을 닫았다. `work/calibration-help-20261027-old-installed-readonly-01.json`.
사용자 UAC 승인 뒤 표준 업데이트가exit0으로 완료됐다. CameraState와 설정·보정 tree hash가
제거 전·후·설치 후 동일했다. 새 설치본1324파일/권한/등록과 핸들 닫힘도 읽기 확인했다.
`work/calibration-help-20261027-upgrade-01.json`, `-installed-readonly-01.json` 모두passed=true.
전체 pytest를 새로 반복한 것이 아니며 실제 시선 정확도/개인정보/성능/출시 합격은 아니다.

작업 폴더의 실행 파일 `GazeMouse.cmd`를 추가했다. 설치 경로가 없는 합성 환경에서
안내 후exit1임을 확인했으며, 이 오류 경로는 앱이나 카메라를 열지 않았다. 정상 경로는
exit0으로 새 설치본을 --no-camera로 열었고 메인 창 제목과 응답true를 확인했다.
`work/calibration-help-20261027-gui-01.json`. 촬영 동의나 제어 시작을 대신 누르지 않았다.

사용자는 새 보정 확인 질문에 "덜 흔들리지만 위치가 어긋나요"라고 답했다. 정성적
사용자 피드백이며 위치 정확도의 합격이나 측정된 개선율은 아니다. 다음 실사용 개선의
우선순위는 고정 응시 시 남는 위치 오차다. 추가 촬영·모델 수정·입력 시험은 하지 않았다.


## 보정 도움·거리 안내·결과 표시 개선 (2026-10-27)

큰 표적과 더 긴 응시의 선택 모드, 이전 설정 호환, 보정 실패·취소 안내 유지와 새 시도/
성공 시 해제, 거리/안경·렌즈 안내를 구현했다. 기존 모드/보정 품질 거부/입력 차단을 유지한다.
관련215개266.02초 뒤 최종 안내/글꼴 보완에 집중30개3.26초가 통과했고 서로 합산하지 않는다.
Ruff check/format176파일 통과. 첫 전체 회귀는2496통과/1실패/509.24초였다. 실패는 기존
정리 journal의 atomic replace에서 WinError5가 발생한 것으로, 소스 변경 없이 새 폴더에서
관련17개가 모두 통과했다. 정확한 외부 파일 접근 거부 원인은 확정하지 않는다.
기존 실패/미완료 임시 파일을 보존했다. 전체 재검사02: 2497개, 실패0/오류0/skip0, passed=True.
최신 완료 여부는 [공개용 요약](test-results/2026-10-27-assistance/summary.json)을 기준으로 한다.
`work/calibration-help-20261027-focused-{01,02}.xml`.

실제 카메라 없는 합성 렌더로 큰 표적/설정/375·520px 미리보기와380px 한국어 실패 안내를
확인했다. `work/calibration-help-20261027-render-01/`. 파일 이름의 설정420은 요청 폭이고
dialog의 기존 최소 폭 때문에 실제 폭은520px였다. 다른 UI 검증과 실제 시선 정확도는 별개다.
이 단계는 새 실행본 빌드/설치/실제 촬영·입력·난시 교정/정확도 합격을 증명하지 않는다.


## 보정 안정성 v2 최종 자동 회귀 (2026-10-27)

재개 후 마지막 추가 검사까지 포함한 집중 **102 통과/2.68초**, 실패·오류·skip0:
`work/gaze-stability-20261027-focused-04.xml`. Ruff check/format176파일도 통과했다.
focused03은 Codex 샌드박스의 setup 오류와 Python 내부 socketpair accept 대기로 종료했다.
별도 5초 제한 재현과 일반 사용자 token의 정상 socketpair 종료를 확인한 뒤 다시 실행했다.
`work/gaze-stability-20261027-focused-03-environment.json`은 통과 결과가 아니다.

현재 전체 pytest **2480 통과/440.87초**(JUnit440.788초), 실패·오류·skip0/exit0.
검사 전후 소스·고지 자산272개 SHA256이 동일하다.
`work/gaze-stability-20261027-full-01.{xml,json}`, `-sources.json`.
이는 새 v2 보정/고지까지 포함한 자동 회귀다. 실제 새9점·커서/44px 선택·오클릭·성능·
통신 개인정보·출시 acceptance는 증명하지 않는다.

새 main/worker/helper build01이 모두 exit0으로 완료됐고 입력 snapshot이 같다. static01은
최종1324파일과 GUI43/worker18/helper29개 프로젝트 코드(entry 포함)의 현재 소스 일치,
JPEG 원문 고지4개/영상 capability1/승격 import 경계를 실행 없이 대조했다.
최종 frozen payload self-test와 smoke --no-camera도 각각 exit0으로 종료하고 stderr0B다.
JPEG codec·모델·화면 밖 UIA·오프라인 Jev 검사이며 실제 촬영·추론·입력 합격은 아니다.

설치 파일 compile01은 exit0이다. ready01에서 전체 검사/빌드 입력 snapshot과 최종
payload/installer hash가 계속 같은지 재확인했다. 크기/해시는 [배포 기록](RELEASE.md).
`work/gaze-stability-20261027-{build,static,native,compile,ready}-01.json`.
빌드 검증 뒤 사용자 UAC 조작 가능 답변을 받아 실제 업데이트를 별도로 실행했다.
`work/gaze-stability-20261027-upgrade-01.json` passed=true/stage=finished이며 admin PID28476
exit0이다. 표준 제거/새 설치 전 과정에서 CameraState와 사용자 설정·보정 tree hash가
제거 전·제거 후·설치 후 동일했다. WFP 변경·촬영·추론·실제 입력은 이 설치 단계에 없다.

설치 후 medium token8192/비승격/비admin 읽기 확인으로1324개 payload hash/경로·소유자·
쓰기 ACL·hardlink·reparse·전용등록·영상 capability와 핸들 닫힘을 검증했다.
`work/gaze-stability-20261027-installed-readonly-01.json` passed=true.
새 GUI를 일반 사용자 권한의 --no-camera로 열었고 PID7732의 실제 메인 제목
Gaze Mouse · 개발 미리보기/응답true를 후속 관찰했다. 초기 GUI receipt의 GazeMouse라는
제목과 HWND919174는 완전한 메인 창 생성 전 관찰이다. 실제 창 HWND는1378266이었다.
사용자에게 새9점 뒤 **입력을 시작하지 않은 상태의 초록 표시** 확인을 요청했으며 응답 대기다.
설치·시작 성공을 사용자 시선 안정성/개인정보/정확도 합격으로 쓰지 않는다.

업데이트 전 설치본1320개/경로·소유자·ACL·hardlink·전용등록과 닫힌 핸들을 medium token으로
읽기 확인했다. `work/gaze-stability-20261027-old-installed-readonly-01.json` passed=true.
이는 영상 지원 camera-preview01/v1 보정 설치본의 제거 전 이력이다.


## 사용자 실사용 보고와 보정 안정성 수정 중지 이력 (2026-10-27)

보호 도우미 업데이트 후 사용자는 영상과 눈·홍채 표시가 보인다고 답했다. 이후 **9점 보정
뒤 머리를 고정해도 커서가 크게 튄다**고 보고했다. 영상 표시 확인과 시선 정확도는 구분한다.
Gaze Mouse/보호/작업자 프로세스가 모두 없음을 확인했으며 강제 종료나 새 촬영은 하지 않았다.

기존 모델v1의 로컬 분석에서 작은 특징 변화가 화면 좌표 변화를 증폭할 수 있음을 확인했다.
사용자별 모델·계수·민감도 수치는 저장소에 공개하지 않는다. 이는 실제 순간 오차나
임상 정확도 측정이 아니다.

새 보정은 양쪽 홍채 평균2축의 2차Ridge 6항, 표적별 median/동일 가중치와 표적 단위
holdout 검사를 사용한다. 구형v1 파일을 바꾸지 않고 새9점을 요구한다. 새 모델/세션/입력/
미리보기 관련 **101개/4.34초**가 통과했다. `work/gaze-stability-20261027-focused-02.xml`.
그 뒤 보정 완료 시 이전 커서 위치 폐기 검사 1개를 추가했고 lint/format176개는 통과했다.
이 마지막 추가 검사와 새 전체 회귀/수정본 빌드·설치·실사용 재시험은 사용자 중지 요청으로
실행하지 않았다. 아래 full2471개는 이 새 모델 이전의 결과다.


## 미리보기 통합 뒤 전체 자동 회귀 (2026-10-27)

전체 pytest **2471 통과**, 실패/오류/skip 0, exit0. CLI 361.50초, JUnit 361.377초다.
`work/full-automation-20261027-01.xml`과 요약 `work/full-automation-20261027-01.json`에 저장했다.
검사 전후 Python/PowerShell/C#/Inno 소스195개 SHA256이 같았고, 당시 새 동결 실행본의
빌드 입력 snapshot도 당시 소스와 일치했다. 새v2 수정 이후 전체 검사는 위2480개다.
아래 집중478개나 현재 전체 결과와 합산하지 않는다.

모의 기능/오류 경로, 소유 테스트 자식의 종료, 로컬 IPC와 읽기 전용 Windows 통합 등을
확인한 자동 회귀다. 실제 카메라·얼굴/시선·윙크·사용자 의도·44px 정확도·10분 오클릭/
성능·전체 통신 개인정보 및 출시 기준을 대신하지 않는다. 각 acceptance 플래그는 false다.
설치된 도우미 metadata의 영상 지원 항목이 아직 없음을 읽기 전용으로 재확인했다.
기존 설치본 교체는 앞서 요청한 승인 답변 대기이며 설치/업데이트를 실행하지 않았다.


## 같은 카메라의 영상·눈 인식 미리보기 (2026-10-27)

- 같은 추론 영상의 축소 JPEG/눈·홍채 표시, 좌우 반전/해부학적 좌우 눈 상태, 지연/얼굴 상실/
  숨김/중지 상태를 구현했다. 별도 카메라나 비격리 추론은 만들지 않는다.
- 요청된 세션에서만 별도 영상 RPC를 허용하고 구버전 도우미는 숫자 관찰로 유지한다.
  숫자 heartbeat와 영상, Jev 요청과 영상이 섞이지 않는 계약 및 잘못된 크기/스키마 거부를 확인했다.
- 미리보기 중 F9/입/눈 제스처로 입력을 재개하지 않으며 테스트 깜박임/윙크가 다음 실제
  클릭 후보로 남지 않는 UI/제스처 회귀를 추가했다. 카메라 끄기와 숨기기는 구분한다.
- 최종 관련 검사: **478 통과/13.868초**, 실패/오류/skip 0.
  `work/camera-preview-20261027-final-01.xml`. 전체 workspace suite/실제 카메라 시험이 아니다.
  최종 Ruff check 및 format check 176개 파일 통과. 합성 카메라/MP와 로컬 모의 IPC를 사용했다.
- 카메라 없는 self-test에 8×8 합성 JPEG의 Qt 인코딩/디코딩 검사를 추가했다. 이 모드는
  OpenCV/MediaPipe/카메라 작업자를 import/실행하지 않는다. 새 동결 실행본에서도 코덱·모델/
  화면 밖 UIA 왕복·오프라인 Jev 검사를 통과했고, 별도 `--smoke-test --no-camera`도 exit0으로
  종료했다. `work/camera-preview-20261027-native-01.json`. 두 모드의 stderr는 비어 있다.
  실제 촬영·추론·네트워크 탐침·입력이나 설치/UAC는 없다.
- 새 메인/작업자/도우미 빌드 전후 입력 snapshot이 동일하며, 패키지 1320개 파일과 GUI43/
  worker18/helper29개 프로젝트 코드(각 entry 포함)가 소스 compile과 일치했다. 영상 capability
  metadata와 JPEG plugin 포함, 승격 helper의 import 경계도 실행 없이 확인했다.
  `work/camera-preview-20261027-build-01.json`, `work/camera-preview-20261027-static-01.json`.
- Inno Setup의 새 보호 도우미 설치 파일 컴파일 exit0. 설치 파일 생성 뒤에도 빌드 입력
  snapshot 일치를 확인했다. 설치 파일은 실행하지 않았다. 크기/SHA256은 [배포 기록](RELEASE.md).
- Malgun 폰트를 명시한 합성 렌더 375×420/520×440을 시각 확인했다. 처음 offscreen 렌더의
  한글 대체 글꼴 문제를 해결한 뒤 재생성했다. 실제 사용자의 얼굴 이미지를 수집하지 않았다.
  `work/camera-preview-render-20261027-02/preview-375.png`, `preview-520.png`.
- 새 실행본 빌드와 설치본 업그레이드는 구분한다. 설치된 기존 도우미는 영상 미지원이며
  정상 정리/표준 제거/새 설치 승인을 요청한 상태다. 실제 눈 인식·정확도/성능/통신 합격 아님.


## 실험용 실행 활성화와 실제 장치/입력의 제한 시험 (2026-10-23)

- 사용자 요청: 실제 카메라·입력을 진행하고 개발용 차단을 해제. 최신 소스의 세 실행
  block은 비웠으나 런타임 동의/고정 설치 경로/토큰·peer/소유 정책/중단·정리 검사는 유지했다.
  개인정보·복구·정확도 미검증 안내를 동의창에 표시한다. 승격·정책 동의를 자동 승인하지 않는다.
- `work/camera-live-20261023-01.json`: 기존 최대 5초 OpenCV 장치 점검, 3744ms/exit 0.
  MSMF, 1280×720, 프레임 12개, 작업자/pipes/reader 종료 확인. 영상 저장/전송·MediaPipe/
  Jev/입력 없음. 기존 schema의 camera_capture_authorized=false는 이 장치 점검이 시선
  추론용 CAPTURE 세션을 승인/시작하지 않았다는 구분이며 camera_opened=true다.
- `work/input-live-20261023-01.json`: SendInput 접수 뒤 목표 위치 확인 실패, exit 1.
  원인/사용자 개입은 구분되지 않아 보존했다. 이를 수정됐다고 주장하지 않는다.
- `work/input-live-20261023-02.json`: 실제 12px 이동과 원위치 복귀 각각 관찰, 오차 0px,
  exit 0. 버튼/휠 없음. F9/Esc/마우스 개입 감지 시 후속 이동을 하지 않는 제한 runner다.
- `work/input-click-live-20261023-01.json`: 기존 TargetTestWindow가 전경/가림 없음/표적
  위치 조건을 만족할 때만 우/좌 클릭 각 1회 전송. native 누름·뗌 4개가 spontaneous 이벤트로
  수신됐다. exit 0, 창 종료. 별도 `input-click-target-20261023-01.json`은 자동으로 지정한
  표적 1회 뒤 중단한 scripted 입력 증거다. 시선 성공률이나 44px 수동 시험으로 쓰지 않는다.
  해당 Qt 배치의 명목 44px/계산 크기 43.5px도 정확한 물리 표적 검증이 아니다.
- 첫 관련 회귀 01은 기존 UI 검사가 offscreen 동의창에 대기하는 상태를 수집 순서와
  start_camera 호출로 확인해 해당 pytest만 중단했다. 완료된 검사 수/전체 통과를 주장하지
  않는다. 02는 명시 native block을 누락한 옛 테스트로 46 통과/1 실패/4.19초. 03은
  활성화 뒤 실행 불가한 레거시 blocked 진단 CLI를 성공으로 기대해 374 통과/1 실패/38.17초.
  테스트가 필요한 차단 상태를 명시하도록 하고 진단 CLI는 안전한 사전 거부를 검증했다.
- 최종 관련 04: **501 통과/47.94초/exit 0**. `experimental-activation-20261023-04.xml`.
  추가 경로/패키징/장치 검사: **129 통과/4.33초/exit 0**.
  `experimental-activation-20261023-packaging-01.xml`. 서로 합쳐 단일 전체 회귀로 표시하지 않는다.
  169개 소스/테스트/스크립트 lint/format 통과. 자동 검사는 새 실제 촬영/입력/정책 생성/
  설치/UAC 없이 수행했다. 전용 제한 runner의 실제 시험과 구분한다.
- 새 메인/worker/helper 빌드와 1,320개 파일/현재 코드 대조 통과. 정확한 산출물/빌드 hash는
  `experimental-activation-20261023-build-01.json`, `-static-01.json`에 저장했다. 이후 시험 설치는
  별도로 승인됐으며 여기의 정적 성공만으로 설치/실제 helper·시선/개인정보 합격을 뜻하지 않는다.


## GUI 연결 상실 뒤 로컬 확인을 통한 정리 재시도 (2026-10-22)

- 이전 goal turn의 실제 촬영 없는 정상 정리 시험은 진전이며 no-progress 반복이 아니다.
  이번에는 GUI 채널을 잃은 뒤 pending owner가 무기한 보관되기만 하는 제품 경로를 보완했다.
- 수정 전 회귀 01: 9 실패/0.37초, exit 1. 확인 API/로컬 재시도 경로 부재를 재현했다.
  `work/disconnected-host-20261022-red-01.xml`. 실패 결과를 덮어쓰지 않았다.
- `protection_host.py`는 기존 owner가 남은 경우에만 시스템 Retry/Cancel 확인창을 사용한다.
  기본 선택은 Cancel이고 오류/알 수 없는 응답은 동의가 아니다. native UI 호출은 시험에서
  API double로 대체했다. 실제 창/보호 도우미/UAC/카메라를 실행하지 않았다.
- 집중 02: 86 통과/1.38초. 정상 정리에는 창이 없고 실제 ProtectionOwner를 재사용하며
  매 재시도마다 새 확인이 필요한 회귀를 포함한 집중 03: 88 통과/1.38초, exit 0이다.
- 정책/journal 통합 04: 2 통과/48 deselected/0.20초. 실제 제품 owner/session/worker/정책/
  journal 코드를 모의 Win32 API에 연결했다. 확인 전 규칙 4개와 codec/활성 workspace를
  보관하고 확인 후 whole Job → 필터 → journal → monitor/codec → workspace 정리를
  검증했다. resume/새 촬영은 없다. 실제 WFP·프로필·DPAPI·통신 시험은 아니다.
- 최종 관련 회귀 05: **430 통과/5.12초**, 실패/오류/skip 0, exit 0.
  `work/disconnected-host-20261022-regression-05.xml`. 보호/세션/정책/경로/로컬 IPC/패키징
  관련 검사이며 전체 workspace 회귀나 실제 관리자 helper/UI 검증으로 확대하지 않는다.
  제품/테스트 4개 SHA256이 검사 전후 동일했고 최종 Ruff check/format check도 통과했다.
- 일반 권한에서 새 확인창만 모의 표시하는 승인을 요청했다. 아직 답변/실행이 없으며,
  버튼을 선택해도 실제 정리를 하지 않는 UI 확인 범위만 요청한 것이다. 새 system profile/
  파일 ACL/WFP/방화벽·촬영·추론·Jev·실제 입력·설치·GitHub 업로드는 하지 않았다.
  세 activation gate와 전체 privacy/release 미검증을 유지한다. 기존 실행 파일에는 미포함이다.


## 승인된 촬영 없는 실제 격리 정리 시험 (2026-10-20)

- 사용자 승인 후 새 시험 복사본에만 RX 권한과 임시 AppContainer 프로필 1개를 사용했다.
  최신 내부 후보의 파일 목록·SHA256과 빌드 입력 snapshot을 읽기 대조한 뒤, 기존
  `check_blocked_session()`으로 현재 소스의 정상 종료 정리 순서를 시험했다.
- **통과, 6706ms, exit 0**. 작업자 AppContainer token/촬영 차단 응답, 전체 Job 작업자 종료,
  파이프 종료 → RX/프로필 제거를 확인했다. `cleanup_owner_retained=false`이며 잔류 조회의
  mapping/storage/해당 SID ACL이 모두 absent, `no_residue_observed`다.
- 시험 복사본과 증거는 보존했다. 로컬 결과:
  `work/blocked-cleanup-native-20261020-01.json`, 해당 시험 폴더의 `session-report.json`.
  임시 프로필·추가 RX 권한 제거와 시험 파일 전체 삭제는 서로 다른 작업이다.
- 실제 카메라 권한은 none이며 촬영/추론/Jev/통신 탐침/실제 입력/WFP·방화벽 변경/설치/UAC는
  사용하지 않았다. GUI/보호 도우미 실행이나 실패 주입 후 native 재시도 검증도 아니다.
  실제 카메라·개인정보·성능·정식 출시 합격과 세 activation gate는 그대로 남는다.


## GitHub 소스 백업 전 최종 확인 (2026-10-20)

- 최신 제품 소스로 전체 자동 검사 2406개를 실행했다. **2404 통과/2 실패/405.97초**,
  오류/skip 0, exit 1이다. `work/github-final-1792470923372.xml`에 원래 결과를 보존했다.
- 실패는 `test_isolated_worker_cli.py`의 source-remove/packaged-remove 두 경우다. 기존
  모의 Api에 `retain_for_review()`가 없어 AttributeError가 발생했고, 기대 결과도 RX 제거
  실패 뒤 프로필을 삭제하던 과거 동작이었다. 제품의 보수적인 보관 동작을 완화하지 않았다.
- 테스트 모형에 보관 동작을 반영하고, RX 제거 실패 시 프로필 삭제가 실행되지 않으며
  `cleanup_deferred=true`와 잔류 기록이 남는지 단언했다. 이후 CLI/workspace/profile 집중
  검사 **51 통과/6.93초**, 실패/오류/skip 0, exit 0이다.
  `work/github-final-isolated-cli-20261020-01.xml`. 전체 검사는 이 모형 수정 뒤 반복하지
  않았으며 2406개 전체가 한 번에 통과했다고 표시하지 않는다. 제품 소스와 나머지 변경
  테스트의 SHA256은 전체 검사 전후 및 집중 검사 후 동일했다.
- 최종 Ruff check와 format check는 src/tests/scripts 167개 파일에서 통과했다.
  임시 시험 폴더와 결과는 프로젝트 work 안의 새 경로를 사용했고 기존 결과를 보존했다.
- 최신 메인/worker/helper 별도 빌드는 모두 exit 0이다. 파일 1320개 및 현재 소스와의
  code object 대조(GUI 41/worker 17/helper 28, 각 entry 포함)를 실행 없이 통과했다.
  자세한 범위는 [내부 후보 기록](RELEASE.md)을 따른다. 빌드 후 제품 소스는 바꾸지 않았다.
- 이번 확인은 새 실제 프로필/ACL/WFP·카메라·추론·Jev·입력·설치·UAC 실행 검증이 아니다.
  기존 승인 대기 시험은 실행하지 않았다. GitHub에는 소스/테스트/문서만 백업하며 실행 파일,
  work 기록/모델/개인 설정과 키는 제외한다. 세 gate와 privacy/release false는 유지한다.


## 활성 생성 컨텍스트의 RX/프로필 정리 재시도 (2026-10-20)

- 재현 01: 5 실패/53 deselected/0.57초, exit 1. 명시적 profile 삭제 부재·중첩 생성 허용과
  workspace pre-release 실패를 무시하는 경로를 재현했다. 모의 API만 사용했다.
- WindowsProfile에 단일 생성 영수증과 활성 context 내 remove_after_cleanup을 연결했다.
  mutable profile_name/기존 파일을 삭제 권한으로 쓰지 않고 이미 성공한 삭제는 재실행하지
  않는다. workspace는 그 삭제와 RX 정리를 generator 종료 전 수행해 실패 시 context를 보관한다.
- 표적 02: 187 통과/2.93초. 실제 제품 session/workspace/profile 구현을 모의 API에 연결한
  03: 191 통과/3.68초. ACL/삭제 HRESULT 실패 후 활성 context 보관·명시 재시도·한 번의 SID
  해제, 변경된 작업 폴더 거부, legacy unwind에서 profile 보존을 확인했다.
- 확장 04: 608 통과/51 실패/20.20초, exit 1. 기존 ProfileModel이 native constructor를
  생략하면서 새 _used 상태를 초기화하지 않아 공통 fixture에서 실패했다. 제품 guard를
  느슨하게 바꾸지 않고 이 시험 객체의 초기화를 수정했다. 관련 진단 호출자 05: 100 통과/
  14.67초, exit 0. 실패 기록/부분 기록을 보존했다.
- 부분 cleanup journal을 보존하고 성공한 RX 제거를 재실행하거나 profile 삭제로 넘어가지
  않는 회귀를 추가했다. test-only teardown은 부분 표본을 별도 이름으로 보존한 뒤 모의
  소유자를 해제했으며, 이런 수동 복구를 제품이 자동 수행하는 기능은 추가하지 않았다.
- 최종 확장 06: **690 통과/18.42초**, 실패/오류/skip 0, exit 0.
  `work/profile-release-20261020-regression-06.xml`. Ruff check/format 통과. 이 범위는
  현재 profile/session과 기존 정책·진단 호출자이며 전체 workspace 회귀가 아니다.
- 실제 profile/ACL/WFP·카메라·추론·Jev·입력·UAC는 실행하지 않았다. 새 촬영 없는 실제
  격리 정리 시험은 별도 승인 대기다. 기존 EXE/설치본·GitHub에 이 후속 소스는 반영하지 않았다.


## GUI 인증 정리 재시도와 복구 동작 (2026-10-20)

- 내부 로컬 retry 뒤 GUI/owner의 같은 채널에 RETRY_CLEANUP을 연결했다. pending 응답은
  고정 정리 오류와 cleanup_complete=false만 허용하며, 대기 POLL은 정리를 재실행하지 않는다.
  요청/응답마다 기존 nonce/sequence/peer를 재검증하고 잘못된 응답은 fail closed한다.
- 초기 client 회귀 01은 대기 루프 부재로 2 실패/15 deselected였다. 연결 후 02는 120 통과,
  UI 연결 03은 79 통과, 04/05는 140 통과, 메모리 채널 왕복 추가 06은 141 통과/3.86초다.
  중간 결과를 최종 전체 회귀로 합산하지 않는다.
- 앱/UI 확장 07: **320 통과/144.52초**, 실패/오류/skip 0, exit 0. 그 뒤 terminal 상태에서
  오류 문구가 없어도 cleanup_owner_retained=true를 보존하는 공통 판정을 추가했다. 이
  320개 결과는 그 마지막 공통 판정 변경 전이며, 이후 전체 workspace 회귀는 재실행하지 않았다.
- 08은 새 테스트의 경고창 teardown 대기가 의심돼 해당 테스트 프로세스만 Ctrl-C로 중단했다
  (exit 1, 완성된 JUnit 판정 없음). 시험 종료를 명시한 뒤 09는 최종 집중 **143 통과/
  1049.94초**, 실패/오류/skip 0, exit 0. `work/gui-cleanup-20261020-tests-09.xml`.
  긴 실행 중 terminal [reply1]은 127.537초, privacy gate [False]는 913.441초였다. 앞선
  modal 의심으로 이 두 지연의 원인이 확인됐다고 단정하지 않는다. 10의 두 terminal 개별
  검사는 0.24초, 11의 두 느린 검사 재실행은 **2 통과/0.22초**였으며 지연 원인은 미확정이다.
- 최종 보호/정책/journal 회귀 12: **397 통과/14.15초**, 실패/오류/skip 0, exit 0.
  `work/gui-cleanup-20261020-backend-12.xml`. Ruff check/format check도 통과했다.
- 종료 안내에 실제 helper의 CameraState와 로컬 camera-isolation을 함께 표시하도록 문구를
  바로잡고, 관련 단언을 추가한 최종 13은 **143 통과/6.15초**, 실패/오류/skip 0, exit 0이다.
  `work/gui-cleanup-20261020-final-13.xml`. 지연 원인 미확정인 09를 이 결과로 덮어쓰지 않는다.
- 1024×768/1440×900 Qt offscreen 렌더·visible 메인 CTA·44px 높이·문구 폭·포커스를 검사했다.
  첫 이미지에서 상세 영역의 버튼만 남은 문제를 발견해 메인 CTA도 연결하고 재확인했다.
  실제 Windows 데스크톱/스크린리더/SendInput 시험이 아니다. F9/얼굴 제스처는 cleanup을
  요청하지 않으며 준비/정리 상태에서 시선을 유효 입력으로 인정하지 않는다.
- 사용자 종료는 abandon_cleanup을 통해 채널만 종료하고 새 retry/새 helper를 실행하지 않는다.
  이미 전송된 요청·핸들 종료는 기한까지 대기할 수 있다. UI/owner 메모리 채널 통합은 native
  관리자 pipe/UAC/실제 WFP·촬영 개인정보 증거가 아니며 세 activation gate는 유지한다.


## 같은 소유자의 실제 자원 정리 재시도 (2026-10-20)

- 재현 01: 새 회귀 7개 실패/41개 deselected, exit 1. codec/monitor의 조기 해제와 재시도
  메서드 부재를 재현했다. `work/live-cleanup-20261020-red-01.xml`.
- 표적 02: 115 통과/1.15초. 동시성/불명확한 context/보고서 보존 및 active workspace 검사를
  추가한 표적 03은 123 통과/0.79초, 실패/오류/skip 0, exit 0이다.
- 통합 04: 실제 CameraSession/CameraWorker/정책 adapter/journal을 모의 Win32/codec에
  연결했다. 첫 Job 정지 실패 시 규칙 4개와 활성 자원 유지, 명시적 재시도에서 전체 Job →
  필터 제거 → journal COMPLETE → codec/profile 정리를 확인했다. 단발 1 통과/0.18초.
  실제 촬영·WFP 호출·DPAPI·네트워크/입력·helper/UAC는 fixture에서 차단한다.
- 확장 05: 585 통과/1 실패/10.99초. 실패는 journal 하드링크 변조 표본 생성이 sandbox
  WinError 5로 거부된 것이다. 보안 검사를 약화/skip 처리하지 않았다. 일반 사용자 권한의
  새 프로젝트 시험 폴더에서 같은 확장 검사 06을 실행해 **586 통과/7.71초**, 실패/오류/
  skip 0, exit 0을 확인했다. `work/live-cleanup-20261020-regression-06.xml`.
- 최종 제품/테스트 수정 뒤 Ruff check/format check 통과. 전체 회귀 07은 **2378 통과/
  346.77초**, 실패/오류/skip 0, exit 0이다. JUnit suite 346.669초:
  `work/live-cleanup-20261020-full-07.xml`. 변경한 제품/테스트 7개 SHA256은 검사 중 동일했다.
  `work/live-cleanup-20261020-verification.json`에 최종 범위/소스 snapshot을 저장했다.
- 기존 보고서/시도 파일은 덮어쓰지 않으며 소모된 profile context/불확실한 잔류는 검토를
  요구한다. GUI 재시도 채널과 인증된 비정상 종료 복구의 완료 증거는 아니다. 세 activation
  gate/개인정보/출시 미검증 유지. 이번 결과를 기존 EXE/설치본의 실제 합격으로 확대하지 않는다.


## 보호 DACL 경계 수정·이전 설치본 제거 (2026-10-19)

- 전체 회귀 04: **2306 passed / 33 skipped / 402.52초**, failures/errors=0, exit 0.
  JUnit suite 402.300초, `work/protected-boundary-20261019-full-tests-04.xml`.
  skip은 job wrapper 7개와 package preflight 26개가 PowerShell을 찾지 못해서였다.
  helper builder가 process PATH/cache를 복원하지 않은 원인을 수정하고 성공/실패 양쪽의
  cwd/environment 보존 회귀를 추가했다. 전체 수치와 후속 표적 재검사를 합산하지 않는다.
  native 고지의 pinned byte hash가 checkout에서도 유지되도록 `.gitattributes`를 보완했다.
  수정 후 builder+누락된 PowerShell 검사 재실행 05는 **37 passed / 45.33초**, 실패/오류/
  skip 0, exit 0이다. `work/protected-boundary-20261019-shell-tests-05.xml`.
  빌드 스크립트/시험만 바뀌었으며 새 EXE 안의 src snapshot 49개에는 이후 변경이 없다.
- 새 현재 source의 main/worker/helper 검토 후보 03을 완성했다. wrapper 01은 두 EXE
  생성 후 native staging의 SDK 고지 경로 입력 오류로 exit 1이었다. 실패는 보존하고 기존
  SDK의 hash 고정 DLL/고지를 사용해 후속 staging/helper를 exit 0으로 끝냈다. src 49개
  snapshot은 동일하다. 전체 재빌드/기존 결과 덮어쓰기나 고지 검사 완화는 하지 않았다.
  `work/protected-boundary-20261019-complete-build-02.json`.
- 후보 03의 1319개 payload hash+manifest(총 1320개 파일)·모델/비공개 파일·helper 형태/
  제한 import 검사 통과. archive code object를 실행하지 않고 현재 source compile 결과와
  filename만 정규화해 GUI 41/worker 17/helper 28개(각 entry 포함)의 일치를 확인했다.
  `work/protected-boundary-20261019-bundle-inspection-01.json`. 새 EXE/DLL 실행/설치/공개는 없다.
- 실제 volume root의 mutating ACE와 보호된 Program Files 아래의 runtime 권한을 구분했다.
  boundary handle에 DACL_PRESENT/PROTECTED와 기존 owner/ACE 확인을 추가했다. root에도
  trusted owner/ACE 형식·reparse 검사를 유지하고 모든 경로를 no-write/no-delete 공유로 고정한다.
  Program Files 아래 writable ACE/상속 허용/조회·revision 오류/임의 root 역할은 거부한다.
- 새 source의 실제 medium reader: lease 통과/1715개 노드/1322개 payload 해시 일치/
  handles closed true. `work/protected-boundary-20261019-readonly-01.json`. 설치 EXE/DLL
  실행/전체 경합·공격/초기 bootstrap·비정상 복구·개인정보나 실사용 합격은 아니다.
- 최종 Ruff lint/format 후 **649 passed / 53.50초**, failures/errors/skipped=0, exit 0.
  `work/protected-boundary-20261019-tests-03.xml`, suite 53.472초. 모의 보호/UAC/ACL,
  기존 normal-token pipe/Job/token 회귀. 첫 01의 sandbox 기본 임시 폴더 거부(12 통과/
  23 setup 오류)는 보존한다. 새 프로젝트 basetemp의 02는 모의 35개/0.38초 통과다.
- 사용자 재승인으로 이전 시험 설치본 표준 제거 exit 0. 첫 부모 WaitForExit 직후의 사후
  점검은 후속 정리 로그보다 0.34초 빨라 directory 존재로 false였다. 수동 삭제나 재실행
  없이 최종 읽기에서 폴더 없음/등록 0/제거 process 0, CameraState 빈 폴더 보존을 확인했다.
  `work/protected-boundary-20261019-uninstall-final-01.json`. 기록/기존 설치 파일도 보존한다.
- 새 GUI/worker/helper snapshot build는 별도 receipt를 확인한다. 실제 helper 실행·카메라/
  추론/입력/Jev/네트워크 탐침/WFP·전역 권한/기존 방화벽/GitHub는 없다. gate/전체 미검증 유지.


## 보호 도우미 실제 빌드·정적 검사 (2026-10-19)

- 컴파일 03 exit 0 및 실제 시험 설치 exit 0. 일반 medium 비관리자 reader의 full runtime
  lease는 `protection_runtime_writable`로 거부됐다. C:\의 기존 신뢰 그룹 외 mutating allow
  3개를 후속 읽기로 확인했다. Program Files DACL은 protected이며 전용 폴더/제거 파일의
  같은 allow는 0개다. 설치 1322개 파일의 해시는 전부 일치한다. 부분 감사의 일치를 전체
  권한/경로 합격으로 올리지 않는다. ACL summary 01은 이름 변환 오류가 있어 제외하고
  SID 형태를 직접 읽는 `work/helper-bootstrap-20261019-readonly-audit-02.json`을 사용한다.
  Windows 권한·앱 gate는 변경하지 않았다. 제거 여부에 대한 사용자 답변 대기로 시험 설치본/
  전용 앱 등록/CameraState는 보존 중이다. helper/GUI/worker 실행·WFP·촬영/입력은 없다.
- 새 helper 실제 빌드 후보 02의 해시 1321개 불일치 0, 추가 manifest 포함 전체 1322개
  파일의 패키지/모델/비공개 파일 검사 통과. 고정 onedir/x64/windowed/관리자 manifest와
  추출/splash/불필요한 startup hook·privileged 카메라/GUI/Jev import 없음도 정적으로 검사했다.
  어떤 payload EXE/DLL도 실행/로드하지 않았다. 기본 앱/worker는 기존 후보의 복사본이다.
- 첫 후보 01의 과다 전이 의존성을 제외해 `_protection` 파일 총량 196254262 →
  46166527 bytes. 01은 선택하지 않고 보존한다. 검토된 도구 버전 외에는 빌드 전에 거부한다.
- 최종 Ruff lint/format 후 **634 passed / 54.19초**, failures/errors/skipped=0, exit 0.
  `work/helper-bootstrap-20261019-tests-04.xml`, suite 시간 54.154초. helper/UAC/정책은
  모의이고 기존 촬영 없는 normal-token pipe/Job/token 회귀를 포함한다. 이전 수치를 합산하지 않는다.
- 설치 컴파일 01은 exit 미확보, 02는 미완성 가능성으로 둘 다 실행 대상에서 제외했다.
  컴파일 03은 로그/종료 코드/해시의 별도 receipt를 요구한다. 설치 시험은 별도로 명시
  승인되었으나 실제 단계 결과가 없으면 설치/권한/제거 완료로 표시하지 않는다.
- 일반 Windows medium 비관리자/비 AppContainer 토큰에서 설치 전 고정 폴더/부모와
  전용 앱 등록 4개 view가 모두 없음을 확인했다. 샌드박스의 토큰/등록 결과와 구분했다.
- 원래의 실제 촬영/입력/네트워크 개인정보·owner 사망/인증된 고아 복구/BFE 공백·성능/
  재배포 검증은 남았다. 세 gate와 privacy/release false를 유지하며 Git/GitHub 변경은 없다.


## 승인된 보호 도우미의 첫 소스 구현 (2026-10-19)

- 코드 방향 승인에 따라 GUI의 remote session → 제한된 pipe 명령 → helper의 기존 local
  CameraSession 소유 경로를 연결했다. fixed protected-runtime lease·토큰/프로세스 대조·
  UAC launcher와 별도 builder/admin installer 소스를 추가했다. 상세 범위는
  [PROTECTION-HELPER.md](PROTECTION-HELPER.md). 기존 설치본/촬영 차단·새 helper gate 유지.
- 최종 Ruff check/format 통과 후 **606 passed / 45.45초**, failures/errors/skipped=0,
  exit 0. JUnit `work/protection-owner-20261019-tests-06.xml`의 suite 시간은 45.416초다.
  새 보호/UAC/환경/정리는 모의이고 기존 normal-token local pipe/Job/token 회귀를 포함한다.
  관리자 승격을 실행한 검사가 아니다. 모의 BFE 알림이며 실제 서비스 제어/변경은 없다.
- START/POLL/STOP만 수용, caller 경로/SID/규칙/삭제·중복필드·bool/int 혼동·재전송·stale
  reply 거부, 송수신 끊김/승격 취소/잘못된 image/peer 권한/정리 미확인 보존과 자동 retry
  없음, 기본 비동의/Enter 취소/앱 내 비저장 동의 및 GUI 실제 입력 없음 등을 검사했다.
- builder는 원본 GUI/worker/모델 보존·새 출력/별도 도우미 UAC 옵션을 모의 검사했다.
  기존 Inno Setup으로 **가짜 실행 파일의 설치본을 컴파일만** 했고 실행/설치하지 않았다.
  실제 helper 동결, trusted bootstrap/설치된 ACL, WFP·owner 사망/고아 복구 증거가 아니다.
- 01 sandbox의 native 거부 12건/164 통과, 02 모형 str/Path 비교 1건/195 통과,
  03 255 통과, 04 345 통과/exit 0, 05 모형 write count 오류 1건/602 통과를 보존한다.
  06에서 모형을 실제 전송 길이로 수정했으며 production 부분 write 거부를 완화하지 않았다.
- 첫 offscreen 그림의 한글 glyph 누락은 시험에 시스템 폰트를 명시 등록해 해결했다.
  04의 저장 PNG에서 전체 한국어 안내와 취소 기본 버튼을 시각 확인했다. 실제 데스크톱/UAC
  화면이나 live camera/input 검증은 아니다. UI 스킬은 명확한 안내/기본 취소에만 적용했다.
- 실제 설치/승격·원본/시스템 권한 변경·기존 방화벽/전역 설정·새 WFP/profile/RX·촬영·추론·
  Jev·통신 탐침·입력·Git/GitHub는 없다. 일반 실행 회귀의 임시 pipe/Job/모의 파일과 합성
  설치 컴파일 출력만 생성했다. 최종 해시/범위는 `work/protection-owner-20261019-verification.json`.

native/privacy/release와 원래 실사용 기준은 미완료다. gate를 비우거나 완료율을 올린 근거가 아니다.


## BFE 읽기 전용 알림·제품 중단 연결 (2026-10-19)

- 이전 turn은 제품 실행 source/489개 통과의 progress다. 현재 get_goal=active/전체 미완료다.
  고정 BFE QUERY_STATUS/SCM CONNECT와 SecHost 상태 알림을 구현하고 native factory 뒤의
  제품 CAPTURE 준비 전부터 worker의 suspended/running 검증에 연결했다. 콜백은 counter/
  신호만 갱신하고 unsubscribe drain/핸들 해제는 owner가 수행한다. 시작/등록/조회/해제 실패는
  소유자를 유지하며 callback/session이 GC로 사라지지 않도록 수동 재시작 경로도 수정했다.
- [등록](https://learn.microsoft.com/en-us/windows/win32/services/subscribeservicechangenotifications)과
  [콜백 종료 대기 해제](https://learn.microsoft.com/en-us/windows/win32/services/unsubscribeservicechangenotifications)의
  Win32 user-mode API를 사용한다. kernel-only FwpmBfeState API를 user-mode로 바인딩하지 않는다.
  설치된 SDK 10.0.26100.0 winsvc.h의 enum/callback/prototype도 읽어 확인했다.
- 실제 읽기 전용 확인은 샌드박스 안에서 서비스 열기 status 5/핸들 정리 true로 거부됐다.
  제한 밖 첫 실행은 등록 true/관찰 중 무효화/260ms, 익명 알림 관찰 실행도 mask [8]로
  무효화/251ms였다. 늦은 초기 RUNNING 알림을 활성 세션 손실로 다룬 경계 오류를 확인했다.
- 정책/작업자가 실행되기 전 초기 알림 수신(최대 1초)과 fresh RUNNING snapshot/generation
  안정성을 요구하도록 수정했다. arm 후 어떤 알림도 무시/해제하지 않으며 초기 알림 부재나
  스냅샷 경합은 실패다. 이것을 모든 Windows에서의 초기 알림/무공백 보장으로 설명하지 않는다.
- 수정 뒤 실제 읽기 전용 등록/250ms 관찰/해제는 268ms/257ms, 최종 callback owner 보완
  소스는 259ms로
  passed=true/핸들 정리 true였다. 최종 mask는 [8]이다. 서비스 제어/설정·WFP·촬영/MediaPipe/
  Jev·네트워크 탐침·입력·새 profile/RX·UAC 요청은 없다. 제한 밖 실행을 추가 관리자 승격이나
  비관리자 token 증명으로 설명하지 않는다. 실제 서비스 중단/보호 공백·비정상 복구는 미검증이다.
- 관련 최종 **529개/13.42초**, 실패/오류/skip 0, Ruff lint/format 통과.
  `work/bfe-monitor-20261019-tests-06.xml`. 모의 SCM/WFP/제품 lifecycle·offscreen UI 및 기존
  촬영 없는 native Job 검사다. 최초 108개, 수정 뒤 121개와 04/05의 528개를 합산하지 않는다.
  Python caller 참조를 잃어도 unsubscribe drain 전 callback/runtime을 보존하고 그 뒤 해제하는
  모의 GC 검사를 포함했다. native 함수 포인터만으로 Python 객체가 유지된다고 가정하지 않는다.
- 02는 출력 진전 없는 상태에서 새 UI 테스트의 fixture 종료 경고 대기 가능성을 확인하고
  Ctrl+C로 종료했다(exit 1/JUnit 없음). 시험 코드가 경고 패치 유효 중 closeEvent를 처리하도록
  고친 03/04/05/06은 통과했다. OS stack으로 정확한 대기 위치를 확인한 결과는 아니며 02를
  합격으로 세지 않는다. 사용자 앱/시험 외 프로세스 종료나 실제 정책 시험 재실행은 없다.
- 최종 source/시험/helper hash와 실제 읽기 결과는
  `work/bfe-monitor-20261019-verification.json`에 보존했다. 기존 EXE/DLL/ZIP/설치본·Git/GitHub는
  바꾸지 않았다. 두 gate와 전체 privacy/release false를 유지한다. helper의 신뢰 실행·권한/
  사용자 동의·owner 사망/고아 정리·BFE 공백 및 실제 시선/입력/성능·배포 기준은 남았다.


## 제품 보호 정책 실행 lifecycle 연결 (2026-10-19)

- 이전 목표 턴은 전체 Job 종료 수정으로 progress였으며 이번에도 get_goal은 active다.
  별도 진단을 늘리는 대신 CameraSession CAPTURE → 비영구 native policy/journal →
  CameraWorker.prepare_policy/activate_policy → 관찰/health → 정리의 제품 소스를 연결했다.
- prepare는 여전히 실행/IPC 없는 inert 경로다. 별도 activate는 NONPERSISTENT와 준비
  상태에만 허용한다. 실행 직전/직후 token/owned Job/필터 전체 readback, 단발 ResumeThread
  count=1 확인, 그 뒤 IPC reader 시작을 요구한다. gate나 모드/상태가 맞지 않으면 거부한다.
  [ResumeThread 반환 계약](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-resumethread).
- ACTIVE는 기존 startup/stream 제한·latest-only 처리·실제 수신 지연 계측을 재사용한다.
  보호/작업자 변경과 종료 요청은 queued 유효 관찰보다 우선한다. whole Job 종료 전 정책
  삭제 금지, 준비/활성화 실패의 불확실한 정리는 Session finally에서도 자동 retry 금지,
  reader 종료 미확인은 cleanup_owner_retained와 workspace profile/RX 보존에 연결했다.
- 최종 관련 **489개/11.18초**, 실패/오류/skip 0이다.
  `work/policy-activation-20261019-tests-07.xml`. Windows 재개/정책/session은 모의이며 기존
  촬영 없는 실제 Job/pipe/자손 종료 검사를 포함한다. 실제 capture나 활성 WFP 아래 실행을
  시험한 수치가 아니다. Ruff lint/format을 통과했다. 소스 해시는 별도 verification JSON에 고정했다.
- 첫 01은 낡은 session double로 200 통과/1 실패, 02는 231 통과, 03은 __new__ process
  double의 새 필드 누락으로 482 통과/1 실패였다. test double을 맞추고 새 정책 상태/취소/
  mode/gate/reader/단발 resume/소유자 보존 계약을 추가했다. 04/05의 486/487 통과도 별도
  보존하며 수치를 합산하지 않는다. production getattr/느슨한 readback이나 gate 해제는 없다.
- 06은 488 통과/1 실패다. 모의 trial의 상태 JSON 교체가 WinError 5로 거부된 뒤 초기화 전
  모의 inspector에서 profile_name 오류가 이어졌다. `.tmp`와 이전 기록을 보존했다. 실제
  profile/WFP/촬영 전이며 source 오류 처리/권한을 바꾸거나 무시하지 않았다. 새 작업 폴더의
  07은 샌드박스 제한 밖에서 같은 최종 소스로 통과했다. UAC/관리자 승격/실제 정책 변경은
  없으며 접근 거부의 OS 원인이나 근본 해결을 확정하지 않는다.
- 두 factory/capture 차단은 그대로다. 기존 실사용 정확도·지연·오작동/전체 개인정보·복구와
  release 판정은 여전히 미검증이다. 새 profile/RX/WFP/통신/촬영/MediaPipe/Jev/실제 입력·
  기존 설정·EXE/DLL/ZIP/설치본·Git/GitHub는 바꾸지 않았다. source 연결을 앱 활성화나
  전체 2121개 재통과로 표시하지 않는다. 전체 목표는 active/미완료이며 완료율을 임의 산정하지 않는다.


## 일반 owner 전체 Job 종료 확인 (2026-10-19)

- 현재 목표 재개는 실제 localhost 정책 통과 뒤의 progress다. `get_goal`은 active를
  반환했다. 성공한 정책 시험을 반복하지 않고 제품 source의 일반 종료 경로를 수정했다.
- 이전 AUTOMATIC close/실행 실패 정리는 Job 핸들 닫기와 주 process 종료 확인만 수행했다.
  주 process가 끝났어도 자손 종료가 확인되지 않는 모의 상황 7개가 수정 전 실패했다.
  `work/worker-quiescence-20261019-before.xml`. 실제 촬영/통신 유출을 관찰한 결과는 아니다.
- 기존 `stop_and_wait`를 모든 모드의 close/획득된 process의 launch-failure 정리에 적용했다.
  Job 전체 멤버 0개와 주 handle의 실제 signaled 상태를 확인하기 전에는 소유 Job/handle/
  pipe를 해제하지 않는다. 종료 코드 캐시를 신호 확인으로 쓰지 않는다. 종료 코드 조회 오류는
  실제 종료 확인과 분리해 정리를 막지 않되 호출자에게 오류를 유지한다.
  [전체 Job 종료](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-terminatejobobject),
  [소유 Job accounting 조회](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-queryinformationjobobject).
- 수정 직후 선택 모의 46개가 통과했다. cached-primary wait 실패/timeout 2개를 추가한
  최종 관련 337개는 13.47초, 실패/오류/skip 0이다.
  `work/worker-quiescence-20261019-model-01.xml`, `work/worker-quiescence-20261019-tests-02.xml`.
  모델의 실제 원인 재현/소유자 보존/retry 및 기존 실제 카메라 없는 Job/pipe/자손/owner 수명
  검사를 포함한다. 실제 WFP/AppContainer/capture/BFE 장애 복구 검증으로 확대하지 않는다.
- 첫 관련 실행은 223 passed/114 fixture errors였다. sandbox Temp 아래 pytest 번호 폴더를
  생성하지 못했다. `work/worker-quiescence-20261019-tests-01.xml`을 보존했으며 존재하지 않는
  프로젝트 work 경로를 `--basetemp`로 지정해 최종 관련 검사를 실행했다. 기존 폴더 삭제·
  권한 변경·오류 무시·관리자 실행은 하지 않았다. 실행하지 못한 114개를 합격으로 합산하지 않는다.
- Ruff lint와 format을 통과했다. 최종 소스 SHA256은 `windows_process.py`
  `04161d373b48545bcd2fadee050ccde16fb010eaa01e783622aab67f19982d93`,
  `test_windows_process.py` `8e8f2d970f375ea6f3331ff397a39b042aee2f1b4419606c59b6abb3063f134a`다.
- 앱 EXE/DLL/ZIP/설치본·프로필/RX/WFP/통신/촬영/MediaPipe/Jev/입력/기존 설정·Git는 변경하지
  않았다. 최종 전체 2121개는 수정 이전의 결과이며 이번 관련 수치를 새 전체 합격으로 쓰지 않는다.
  factory/촬영 gate·전체 개인정보 false를 유지한다. 실제 활성화, owner 사망/고아 복구·BFE와
  source/runtime 신뢰, 실제 시선/입력/성능·배포는 남았다. 전체 목표 active/미완료다.


## 실제 webcam-only localhost 소유 정책 시험 (2026-10-19)

- 사용자가 pending 질문의 제한 범위를 명시 승인했다. 원래 지정한 10월 17일 프리뷰 02를
  사용했으며 새 10월 19일 후보로 몰래 바꾸지 않았다. 기존 도구를 한 번 실행했다.
  관리자 PID 14748 exit 0, 2182ms, 실패 0, passed=true다.
- localhost TCP/UDP IPv4/IPv6 네 경로 각각 정확한 소유 CONNECT drop 1개가 확인됐다.
  TCP 4/6는 access_denied/10013, UDP 4/6는 sent다. UDP 반환 자체가 아니라 SID/시간/
  포트/방향/주소/loopback·live inventory와 정확한 filterId의 기존 기록으로 대조했다.
- helper 1개와 정지 카메라 Job/handles/pipes 정리, 소유 WFP 전체 제거, 원래 관리자
  owner의 protected journal COMPLETE 검증, RX/profile 제거와 OS mapping/storage/시험
  SID ACL absent를 확인했다. 파일 복사본/저널/로그는 증거로 보존하며 삭제하지 않았다.
- 원본/사본 보고서 SHA256
  `105c2c5de7624d2871425ff61e8f69f286ce8045c06597fb0a4c35a7cb37b314`.
  `work/worker-policy-trial-localhost-20261019-01/report.json`,
  `work/localhost-policy-admin-20261019/trial-report.json`, `verification.json`.
- 추가 일반 권한 검사에서는 PowerShell collection count를 명시적 배열로 고쳐 확인했다.
  보호된 복사본 내부 cleanup-state 원문 추가 읽기는 접근 거부였다. 권한 변경/새 UAC/
  재시험은 하지 않았고 원래 관리자 owner의 journal/OS 검증과 원본·사본 대조를 사용했다.
  별도의 원문 읽기나 helper binary hash를 검증했다고 주장하지 않는다.
- 촬영/추론/Jev/입력·외부 주소·기존 방화벽/전역 옵션/원본 ACL·앱/EXE/DLL/ZIP/설치본/
  Git/GitHub 변경은 없다. 전체 privacy/activation/실사용·출시 false를 유지한다. source trust,
  owner 사망/BFE 복구와 외부/대리 경로 및 원래 시선/입력 기준은 여전히 남아 있다.


## QWidget 전용 새 내부 후보·ZIP 검증 (2026-10-19)

- 원래 PyInstaller hook의 binding 검사/imports/다른 extra DLL을 재사용하면서 미사용
  software OpenGL DLL만 수집 전에 제외했다. Windows/offscreen·JPEG/SVG와 기존 GUI
  모듈은 유지한다. 향후 OpenGL context/Qt Quick 추가 시 재검토한다.
- 관련 **103개/3.03초**, 실패/오류/skip 0. `work/qt-raster-20261019-tests-01.xml`.
  두 새 경우는 upstream hook 전달·선별 제외와 Qt 미설치 반환을 보호한다.
- 최종 전체 **2121개/344.32초**, 실패/오류/skip 0.
  `work/qt-raster-20261019/full-tests-02.xml`. 첫 전체는 2120 통과/1 실패/332.01초였다.
  모의 network trial이 상태 기록 커밋 구간의 native status 5로 실패했고 helper/정책 준비 전이다.
  이전 phase와 새 .tmp 및 보고서를 보존했다. 정확한 fsync/replace 호출이나 OS 원인은
  sanitized 보고서만으로 확정하지 않는다. 관련 87개/3.33초 재확인과 새 전체 실행에서는
  재현되지 않았다. 소스 재시도·권한 약화·오류 무시는 추가하지 않았다.
  첫 XML과 `work/qt-raster-20261019/journal-recheck-01.xml`도 보존하며 중복 수를 합산하지 않는다.
- 메인/작업자 빌드 exit 0, 새 `dist/native-candidate-20261019-01/GazeMouse`다.
  실제 bundle의 프로젝트 코드/entry 31개/16개, 네 DLL, native supplement 45개를 대조했다.
  `work/qt-raster-20261019/bundled-sources.json`. Eigen 원본·열람 안내도 실제 포함됐다.
- 원본과 실제 ZIP 추출본 각각 촬영 없는 실행 5종을 통과했다. 프리뷰 UI/표적 준비/
  빈 성능 집계/UIA·offline Jev/촬영 거부·작업자 정리 경계다. 실제 클릭/통신 차단은 아니다.
  `work/package-check-1c22f18c910749789187ad5f5eb712f4`,
  `work/package-check-336ed9dbca3b465e9be06dd1cae84db4`.
- 새 ZIP 334733590 bytes, SHA256
  `2a1bcaf1389658fa280486a56f9a0e4dec2446b87d0d85f9645d4b4477ec4e20`.
  전체 1257개 파일의 ZIP/원본/추출본 SHA256과 CRC/체크섬을 대조했다.
  `work/qt-raster-20261019/verification.json`. 이전 ZIP과 설치본 02의 해시도 그대로다.
- 새 설치/제거·실제 촬영/추론/입력/온라인 Jev·네트워크 탐침·프로필/ACL/WFP·방화벽/
  전역 설정 변경·Git/GitHub 작업은 하지 않았다. 새 localhost 정책 시험은 승인 대기이고
  전체 개인정보/실사용/제3자 조건/출시 false와 factory/촬영 차단을 유지한다.


## Eigen 원본 소스·패키징 보완 (2026-10-19)

- 빌드 캐시의 기존 upstream archive SHA256과 TensorFlow/XLA의 Eigen repository rule이
  일치한다. 원본 2,891,457 bytes/1,890개 regular file을 보존하고, 캐시 Eigen/unsupported
  전체 755개 파일을 byte hash로 대조했다. `work/eigen-source-20261019/verification.json`.
- source archive와 열람 안내를 기존 native manifest에 연결했다. 기존 staging 경로가
  체크섬을 검사하고 그대로 복사한다. 변조 시 런타임 교체 전 거부하며 추출·실행하지 않는다.
- 관련 **101개/3.71초**, 실패/오류/skip 0. `work/eigen-source-20261019/tests-02.xml`.
  첫 검사 명령은 없는 test_package_preview.py를 지정해 수집하지 못했다. 실제 파일명
  test_portable_package.py를 확인한 뒤 위 결과를 얻었다. 전체 제품 회귀나 실제 출시가 아니다.
- source/build script 실행·다운로드·EXE/DLL/ZIP/설치본 변경·Git/GitHub 공개·실제 카메라/
  추론/입력·정책/네트워크 시험은 없다. 실제 공개 소스 제공·Qt 등 전체 native 검토,
  개인정보/실사용/출시 flags는 false다. localhost 시험은 새 사용자 승인 대기를 유지한다.


## 소유 정책 localhost 경로 연결 (2026-10-19)

- 기존 policy trial/reader/listener/C# helper를 재사용해 별도 승인된 webcam-only localhost
  모드를 연결했다. default/public과 승인·입력을 분리하고 실제 camera worker는 재개하지 않는다.
- 정확한 live filter/SID/layer와 조회 전후 inventory, 네 경로와 bounded observation을 대조한다.
  연결 성공·다른/변경된 필터·기록 없음·권한/승인 혼용은 거부한다. helper whole Job/pipe
  정리 실패 시 공유 camera/policy/profile/RX는 보존한다. 네트워크 원문은 저장하지 않는다.
- 조회 후 inventory를 set으로만 비교하면 중복 항목과 list를 허용하는 오류를 public/
  localhost reader에서 재현했다. 수정 전 12개 실패는
  `work/localhost-policy-20261019/receipt-validation-before.xml`에 보존했다. 기존 전체
  validator를 조회 뒤에도 적용하며 유효한 순서 변경과 native 조회 오류 전파는 유지한다.
- 최종 관련 **565개/6.77초**, 실패/오류/skip 0. `work/localhost-policy-20261019-tests-05.xml`.
  앞의 273/544/553개는 중복된 중간 실행이며 합산하지 않는다. 04 실행은 564 통과와
  시험 하드링크 생성의 샌드박스 WinError 5가 있었다. 별도 새 폴더에서 샌드박스 제한 밖으로
  재실행한 05가 최종 결과다. 관리자 승격은 없었다. Ruff lint/format과 wrapper 구문 통과.
  프로필/WFP/Job/네트워크 API를 모두 모의로 대체한 검사다.
- base Python 3.14.7 `-I -S`의 stdlib-only CLI 도움말도 통과했다. helper의 C# 컴파일 및 잘못된
  포트 조기 종료(exit 255)를 확인했으며 정상 통신 인자는 주지 않았다.
  `work/localhost-policy-20261019/helper-preparation.json`. 준비용 첫 상대 경로 컴파일 명령은
  CS1504였고 절대 경로 지정 후 통과했다. 실제 도구 코드는 처음부터 절대 소스 경로를 쓴다.
- 실제 새 profile/RX/규칙 생성·정상 localhost 통신·기존 기록 조회는 승인 대기이며 시작하지
  않았다. 카메라/MediaPipe/Jev/입력/외부 주소·방화벽/전역 설정·앱 EXE/DLL·설치·Git 작업은 없다.
  전체 개인정보·실사용·출시 flags는 false이며 기존 통신 실패 관찰을 성공으로 바꾸지 않는다.


## 실제 설치·제거 및 설치 경로/확인 파일 (2026-10-18)

- 사용자 승인 후 최신 포터블 02와 동일한 1256개 파일로 설치본 01을 만들었다. 첫 실제
  시험은 너무 긴 시험 경로에서 MoveFile code 3/exit 5로 실패했다. Inno rollback과 지정
  폴더/등록/메뉴 잔류 없음을 확인했으며 첫 실패 보고서와 원본 로그를 보존했다.
- 중복 GUID를 없애고 길이 예산을 실행 전에 검사한 뒤 동일 01의 실제 재시도는 통과했다.
  `work/installer-check-726c25a274ca43b09e5c2c18b44d9079/report.json`.
- 설치 프로그램 자체도 실제 파일·빈 디렉터리 길이를 측정해 복사 전에 긴 경로를 거부한다.
  새 02 컴파일 exit 0/141.687초. 실행본/DLL/모델/포함 문서는 기존 포터블과 같다.
- 새 02의 일반 사용자 권한 실제 설치·점검·제거도 통과했다. 파일 1256개 SHA256, HKCU
  등록과 두 바로가기, 촬영 없는 실행 5종, 제거 후 지정 폴더/등록/메뉴 없음을 확인했다.
  `work/installer-check-22b67fd231434d5e9436283b60a0b8e5/report.json`,
  `work/package-check-37f959ea239949ccb036aca936d2d632`.
- 기존 앱 데이터 파일 전후 해시 목록은 동일하다. `user-data-before-03.json`과
  `user-data-after-03.json` SHA256은 모두
  `3e751d3adc8a489ca168d61dd8bc0c6b24500db37831339494a72322c1a7bf4f`다.
  Credential Manager와 Windows 전체의 불변성을 검사한 것으로 일반화하지 않는다.
- 실제 144 UTF-16단위 설치 루트는 한도 143을 넘는다는 안내/exit 7로 중단됐다. 파일 복사·
  앱 등록·바로가기 생성은 없었다. `work/installer-path-check-cc88add5e9474498a62b96d8906efa67/report.json`.
- 최종 관련 **64개/53.28초**, 실패/오류/skip 0. `work/installer-native-20261018/installer-tests-08.xml`.
  실제 Inno/Pascal abort-only 5개는 상대 경로·중첩·빈 폴더·한글/이모지·경계 길이를 확인한다.
  다른 라이프사이클 검사의 프로세스/등록/바로가기는 모의이며 실앱을 설치하지 않는다.
  확인 파일 누락/변조/이름 불일치/추가 행/연결 거부와 정상 대문자 digest도 포함한다.
  앞선 XML은 보존하고 중복 수를 합산하지 않는다. Ruff lint/format 및 PowerShell 구문 통과.
- GitHub 수동 빌드는 설치 EXE의 `.sha256`도 생성하도록 연결했다. 실제 GitHub 실행·게시나
  전체 제품 소스 회귀는 이번에 하지 않았다. 카메라·추론·온라인 Jev·실제 입력·통신 탐침·
  방화벽/전역 Windows 설정 변경도 없다. 전체 개인정보·시선 성능·출시 합격은 계속 false다.


## Qt 원문 고지·소스 아카이브 후속 보완 (2026-10-17)

- 공식 Qt/PySide 6.11.2 아카이브 4개, 73028200 bytes의 크기·SHA256을 확인했다.
  소스는 실행하지 않았으며 별도 검토 폴더에 원본·출처·체크섬을 보존했다.
- source→asset→collector→패키지의 원문 19개를 byte 단위로 대조했다. 정확한 wheel
  버전만 적용하고 다른 버전은 적용하지 않는 회귀를 포함해 최종 관련 78개 통과했다.
  `work/qt-notices-20261017/tests-03.xml`; Ruff lint/format 통과.
- 새 포터블 02의 1256개 파일 및 ZIP/추출본 CRC·checksum·SHA256을 확인했다.
  기반 후보와 비교해 실행 파일·DLL·모델 등 런타임 파일은 모두 동일하다.
  고지 파일은 90개다. `work/qt-notices-20261017/verification.json`.
- 추출본의 촬영 없는 실행 5종도 관리자 아닌 일반 Windows 사용자 권한에서 통과했다.
  `work/package-check-5a7d7a1bba6e475d822e6e01d9999e0b`; 작업자 종료·파이프 닫힘 true,
  카메라/추론/통신 탐침/실제 입력 false. 네트워크 사용은 공식 소스 다운로드에 한정됐다.
- 이전 ZIP/후보/실행본/설정은 보존했다. 전체 소스 회귀·새 실행 파일 빌드를 반복한
  결과가 아니며, 실제 시선/입력·개인정보/설치·공개 또는 전체 native 재배포 합격은 아니다.


## 내부 포터블 프리뷰·고지 대조 (2026-10-17)

- 검증된 02 후보를 새 경로에 복사해 ZIP·SHA256을 만들었다. EXE/DLL/모델은 변경하지
  않았고 안내서를 갱신해 미리보기 실행 파일·후보별 의존성 검토 문서를 추가했다.
  1237개 파일의 ZIP/추출본 전체 SHA256 및 CRC가 일치한다. 원본과의 문서 차이도 확인했다.
- 기존 수집기로 다시 생성한 Python 및 38개 배포 메타데이터 고지 파일 71개와 목록이
  패키지와 정확히 일치한다. 소스-native 고지 42개+manifest, OpenCV SDK 고지 31개와
  메인/작업자의 네 DLL도 고정 해시와 일치한다. 완전한 native SBOM/재배포 합격은 아니다.
- 최초 제한된 실행 환경에서는 앞선 3개 실행 점검 후 self-test가 45초 시간 초과됐다.
  `work/package-check-fbae8df10e834f538368c10672fbf575`의 로그를 보존한다.
  같은 추출본을 관리자 아닌 일반 Windows 사용자 환경에서 점검한 결과 실행 5종 모두
  통과했다. `work/package-check-e9f654cec6e14d8292c1c70aa0def181`.
  제한 환경의 정확한 정지 지점은 빈 stdout/stderr만으로 확정하지 않는다.
- 로컬 파일 대조 도구의 첫 실행은 상대 경로 정규화 오류로 보고서 생성 전에 실패했다.
  링크 검사 전에 resolve하지 않고 absolute로 정규화한 뒤 Ruff lint/format 및 실제
  상대 경로 재실행을 통과했다. 첫 실패 로그와 최종 대조 결과는 모두 보존한다.
- 기록: `work/portable-prep-20261017/verification.json` 및 `PROGRESS.md`.
  새 제품 회귀 전체를 반복한 결과가 아니며 실사용 시선/클릭·개인정보/설치·공개 합격도 아니다.
  카메라·추론·실제 입력·온라인 Jev·관리자 UAC·방화벽/전역 설정 변경은 없었다.


## 보정 축 검증 및 승인된 native 진단 (2026-10-16)

- 후속 입력 dispatch 검사에서 UIA 지연에 따른 실제 클릭 후 600ms 잠금 단축 및 비클릭
  이벤트의 좌클릭 변환을 모의 재현·수정했다. 비상 드래그 해제/더블클릭은 유지한다.
  input-dispatch-before.xml의 6건 실패 후 관련 121개/20.43초, 최종 전체
  **2001개/283.775초**, 실패/오류/skip 0이다. full-tests-02.xml, Ruff 통과.
- 새 후보 dist/native-candidate-20261016-01/GazeMouse 빌드 exit 0. 메인 31개/작업자
  16개(각 entry 포함)의 모든 번들 프로젝트 코드·네 DLL hash·고지 42개+manifest를 대조했다.
  촬영 없는 실행 5종도 모두 통과했다. 실제 촬영/입력/통신/설치/출시 합격은 아니다.
- 9점/5점 표본이 눈/얼굴 특징의 한 축으로만 움직였어도 다항식 rank 때문에 통과하던
  오류 5건을 재현·수정했다. 원래 특징의 두 축 rank를 검사하며 저장 형식/예측식은 유지한다.
  정상 두 축/고정 머리 보정·기존 quick profile 보존을 포함한 집중 113개/26.30초 통과.
- 전체 자동 회귀 `work/native-runtime-20261016/full-tests-01.xml`: **1947개/271.184초**,
  실패/오류/skip 0. 실제 얼굴·시선 정확도·입력 지연 검증은 아니다.
- 승인된 webcam-only localhost 시험 2회는 추론 전 소켓의 명시적 접근 거부가 확인되지 않아
  중단됐다. 두 번째 결과 TCP timeout/UDP sent는 전달·차단 어느 쪽의 증거로도 쓰지 않았다.
  두 새 프로필/RX/전체 Job 종료 및 지정 범위 OS 잔류 없음은 확인했다. 촬영/입력은 없다.
- 후속 localhost-only 기존 WFP 기록 조회 도구는 관련 **230개/1.257초** 모의 검사 통과.
  전체 회귀 이후 추가한 도구이며 테스트 수는 앞의 전체 검사와 중복된다. C# 컴파일·호스트
  localhost·잘못된 포트 거부·PowerShell 구문/isolated 도움말도 확인했다.
  실제 관리자 기록 조회는 아직 하지 않았으며 현재 환경의 읽기는 상태 5로 거부됐다.
- 카메라 테스트는 명시 승인됐으나 새 DLL+실제 얼굴 추론은 아직 진행하지 않았다.
  앱 차단·전체 개인정보 미검증·실제 입력/설치/GitHub 배포의 별도 승인 경계는 유지한다.


## UI 마무리 및 native 연결 도구 (2026-10-15)

- Apple UI 프리뷰와 관련 150개 테스트는 `work/apple-ui-20261015/`에 보존한다.
  해당 프리뷰는 촬영/실제 입력이 없으며, native 추론이나 출시 합격이 아니다.
- 기존 전체 92% 추정은 철회한다. 아래 과거 백분율을 현재 상태로 재사용하지 않는다.
- 새 native DLL을 로드하지 않는 x64/C API/OpenCV 정적 검사와 별도 후보 패키징을 구현했다.
  기존 wheel 정적 대조의 필수 함수는 29개다. 새 소스 빌드 성공/호환성 증거와 구분한다.
- 합성 도구는 격리 토큰과 후보 hash를 로드 전에 확인하고, 실제 로드 module의 경로/hash도
  대조한 뒤 검은 이미지 30개를 처리한다. 기존 MediaPipe Python loader를 재사용한다.
- `appcontainer_probe.py --native-runtime-only`는 network/다른 probe 옵션과 혼용을 거부한다.
  새 시험 복사본의 RX ACL과 capability 없는 임시 profile만 사용하며, 작업자 종료가
  미확인되면 정리를 강행하지 않는다. 정상 종료 후 ACL/profile 제거와 OS 잔류를 확인한다.
- Ruff 후 최종 관련 **174개/41.84초**, 실패/오류/skip 0.
  `work/native-runtime-20261015/combined-tests-02.xml`. 이전 시험에서 추론 실패 후 journal
  완료 누락과 테스트의 PATH 복구 누락을 발견·수정했고 실패/skip 기록도 보존했다.
- 새 `dist/native-probe-20261015-01/GazeMouse-CameraProbe` 빌드는 exit 0이며, EXE를
  실행하지 않고 CArchive의 entry script와 현재 소스가 일치함을 확인했다.
  이 원본 probe의 DLL은 기존 wheel로 보존했다. 실제 시험은 아래 새 복사본에서 수행했다.
- 소스 빌드의 MSVC 선언/템플릿 호환 수정은 별도 source copy에서 수행했고 계산 본문과
  logging factory를 유지했다. 각 실패 원인·집중 컴파일·전체 빌드 상태는
  `work/mediapipe-source-build-20261011-25a7/tooling-progress.json`에 기록한다.
- 이번 도구 준비는 실제 촬영/얼굴 영상/마우스 입력/Jev/통신 탐침과 Windows 정책 변경,
  설치/GitHub 공개 없이 진행했다. 전체 제품·런타임 개인정보 합격은 미완료다.

### 소스 DLL·격리 합성·후보 패키지 최종 결과

- 13차는 빌드 성공 후 Image C API 22개 누락으로 정적 검사에서 거부했다. 라이브러리의
  alwayslink를 실제 image object에 적용한 14차는 exit 0, 290.110초·5 actions로 성공했다.
  DLL 8905216 bytes, SHA-256 `31c283f440d26ca5873b0b4c99962d646352e9633cd5983e738ceff8b48aa926`.
  `work/native-runtime-20261015/build14-static-contract.json`: x64·필수 29개 함수·OpenCV 대조 통과.
- 사용자 승인 범위의 `--native-runtime-only` 실제 시험 exit 0: **30/30 callbacks**, blank rejection과
  timestamps, 격리 토큰, 로드 전/실제 로드 경로/hash가 모두 통과했다.
  `work/isolation-probe-zqj1h5t0/report.json`. 실제 카메라·얼굴·마우스·Jev·통신 탐침은 없다.
  network_privacy_verified=false이며 실제 얼굴/시선 성능과 구분한다.
- child 종료, 임시 profile 및 새 복사본 RX 제거, OS 매핑·저장 폴더·trial 루트 DACL의 absent를
  확인했다. cleanup journal complete. 복사본/보고서는 프로젝트 work 안에 증거로 보존한다.
- 전체 검사 첫 실행은 Windows asyncio 내부 socketpair/accept 대기로 진행되지 않았다.
  Python RemoteUnwinder의 읽기 전용 스택과 제한 밖 self-pipe 성공을 확인한 뒤, 식별을 재대조한
  해당 검사 PID만 종료했다. 느린 검사라는 이유만으로 중단한 것이 아니다. 재실행은
  **1902개/301.82초**, 실패/오류/skip 0. `work/native-runtime-20261015/full-tests-02.xml`.
- 새 앱 후보 빌드 exit 0: `dist/native-candidate-20261015-01/GazeMouse`.
  main/CameraWorker의 새 DLL·OpenCV 네 경로의 hash를 대조했다. 제공된 OpenCV 고지는 포함했으나
  전체 native 재배포 조건 검토는 미완료다. 선택한 frozen 코드 7개는 현재 소스와 일치한다.
- 후보의 촬영 없는 점검 **5종 통과**. `work/package-check-385e206680704cc49b7c65596a4480db`.
  UIA/worker UIA·offline Jev·worker 촬영 거부 및 종료·pipe 닫힘을 확인했다. 성능 표본은 0이다.
  이 점검에서는 native 추론/카메라/실제 입력/외부 탐침을 수행하지 않았다.
- 기존 .venv 및 Apple 프리뷰의 원본 DLL SHA-256 `aa8e6c1b...9092b7`은 그대로다.
  기존 앱/설정 교체·실제 촬영/입력·방화벽/전역 설정·설치·GitHub 공개는 하지 않았다.


## 화면 구성·DPI 변경 및 설치형 프리뷰 (2026-10-11)

- 기존 화면 변경/입력 정지/선택 취소를 재사용했다. 논리·물리 DPI 알림도 처리하고,
  보정·시선 표시·대기 확대·UI 확인 클릭을 취소한다. 오버레이를 숨기고 조작 창에서
  재시작/9점 보정을 안내한다. 이전 화면 프로필 재로드와 직접 보정 시작도 거부한다.
- 수정 전 새 회귀 6개 실패/3개 통과. 최종 변경 조건 **14개/2.28초**, 전체
  **1843개/210.15초**, 실패·오류·skip 0. XML 시간 210.117초.
  `work/display-full-20261011-c806.xml`, SHA256
  `6ec3dc5bbfa0a6ebf4e9a9b8451dd9c92d472b5ddd9c37a81dd013e32144300f`.
  Ruff·141개 포맷 통과. 화면 알림은 합성 Qt signal이며 실제 OS 배율을 바꾸지 않았다.
- 380/900px offscreen 렌더를 확인했다. Windows 기본 글꼴을 시험 프로세스에만 로드했다.
  초기 렌더 fixture는 넓은 창의 숨김 설정 버튼/비활성 창 focus를 잘못 검사해 2개 실패했다.
  기존 반응형 설정 버튼과 Qt 키보드 이벤트를 사용하도록 fixture를 고친 뒤 전체 회귀를 실행했다.
  실제 화면 배율/키보드 사용성이나 실제 시선 정확도를 확인한 것은 아니다.
- 빌드 exit 0. 입력 스냅샷 **158개** 및 주요 코드 모듈 **5개**(메인 app/package_validation/
  tracking/windows_camera_policy, 작업자 tracking)를 소스와 대조했다.
  `work/display-source-snapshot-20261011-c806.json`, SHA256
  `fb1c6d50c1fffd9ab4916cfc60ec091d86eb6c2441aef076486ceffbbe1d296b`.
  전체 runtime 신뢰/게시자 인증을 대신하지 않는다.
- 원본 camera-free 5종: `work/package-check-dba1984ed9b94a30ae03f2de02d12643`.
  추출본 camera-free 5종: `work/package-check-6b5d6a945bf04661b81cc94cacb96351`.
  ZIP CRC/checksum, 원본·추출본·ZIP의 전체 **1160개/566389610 bytes** 내용 일치.
  ZIP은 **301013634 bytes**. 성능 표본은 0이고 촬영·추론·외부 Jev·실제 입력은 없다.
- 명시적 승인으로 공식 Inno Setup **6.7.3** 컴파일러를 현재 사용자에게 설치했다.
  공식 GitHub asset digest와 다운로드 SHA256, 유효 Pyrsys B.V. Authenticode를 확인했다.
  설치 exit 0, 로그/정확한 HKCU 등록의 버전을 읽어 확인했다. [공식 다운로드/검증](https://jrsoftware.org/isdl-verify.php).
  본앱 설치 파일 컴파일 exit 0. Gaze Mouse 설치 파일은 **NotSigned**이며 실제 설치/제거는
  아직 실행하지 않았다. 정확한 AppId의 HKCU/HKLM 32/64비트 기존 등록은 부재였다.
- 기존 산출물과 촬영/native activation gate는 유지한다. profile/ACL/WFP/방화벽 변경과
  GitHub 업로드는 없다. 개발 추정 약 92%, 실사용/개인정보/설치/출시는 미완료다.
  종합 기록: `work/display-preview-verification-20261011-c806.json`.


## 전체 회귀·새 프리뷰 통합 확인 (2026-10-08 실행, 2026-10-11 재확인)

- 기존 검증/빌드 스크립트를 재사용했다. 전체 **1830개/349.77초**, 실패·오류·skip 0.
  보고서 `work/package-boundary-full-20261008-c87f.xml`, SHA256
  `2a6a096d0f8e3521cfc4e1141f6a7ce5680988104315e983d1cb89f1f109de08`.
  XML 자체 시간은 349.702초다. Ruff·141개 포맷 통과 후 실행했다.
- 빌드 exit 0. `work/package-boundary-build-20261008-c87f.log` 및
  `dist/package-boundary-preview-20261008-c87f/GazeMouse`를 보존했다.
  입력 스냅샷 158개는 검증 전/후와 2026-10-11에도 동일하다.
  `work/package-boundary-source-snapshot-20261008-c87f.json`, SHA256
  `a85b9b092a08110636b658770910cd95d5b42224f9925a60d555ca896cec25af`.
- 메인 EXE의 package_validation/tracking/windows_camera_policy 및 작업자의 tracking,
  총 4개 코드 모듈의 바이트코드·중첩 상수·이름·인수/flags·예외 테이블을 소스와 대조했다.
  촬영/native factory 차단 반영 확인이며 전체 source/runtime 또는 게시자 인증 증거는 아니다.
- 원본 camera-free 5종: `work/package-check-b2282998082e4f3ca3fd08404ebedf76`.
  추출본 camera-free 5종: `work/package-check-7569057dbfe148f28bb0e946398f9c6f`.
  추출 경로 `work/package-boundary-portable-check-20261008-c87f/GazeMouse Portable Check 8c6235947c534b2db5b5a1ec4f65cfb6/GazeMouse`.
  추출 점검의 기존 exec handle 완료 exit 0을 관찰했으며 중단을 이유로 재실행하지 않았다.
  두 보고서의 self-test/촬영 거부·작업자/pipe 종료 및 빈 성능 집계를 재확인했다.
- ZIP CRC·상대 경로·checksum 통과. **1160개/566388551 bytes**, ZIP **301013120 bytes**.
  2026-10-11 원본·추출본의 모든 파일 이름/내용 SHA256을 고정 해시 ZIP 멤버와 대조해 일치를
  확인했다. 새 테스트/빌드를 반복하지 않았다. [EXE/ZIP 해시](RELEASE.md).
- 성능 보고서 started=false, 관찰/GUI 표본 0, release_acceptance_verified와
  network_privacy_verified=false. 실제 영상 처리·시선 정확도·입력/전체 선택·개인정보 합격이 아니다.
  읽기 전용 최신 조회에서 IPv6 기본 경로 0개, Inno Setup 6는 PATH/기본 위치에 없다.
  CIM 조회 제한은 route.exe의 읽기 전용 조회로 대체했다. 네트워크 설정/실제 probe 변경 없음.
- 실제 촬영/추론·외부 Jev/통신 시험·실제 입력·profile/ACL/WFP/방화벽·설치/Git 변경 없음.
  기존 산출물과 촬영/native factory 차단·개발 추정 약 92% 유지. 전체 목표는 미완료다.


## 배포 검사 경계 보완 (2026-10-08, 전체 회귀/빌드 전 이력)

- package_validation의 원래 경로/상위 링크 검사와 ZIP 생성의 공통 검사 재사용,
  ZIP/checksum/출력 상위 링크 거부를 연결했다. PowerShell preflight는 연결 폴더를
  들어가기 전에 거부하고 숨김 항목까지 알려진 개인정보 경로를 검사한다.
  기존 필수 파일·모델·공개 certifi CA 예외는 유지하며 게시자 인증이나 전반적 개인정보 증명은 아니다.
- 수정 전 경계 22개 및 출력 6개 실패를 확인했다. 중간 관련 100개 통과/1개 프로세스 대기
  timeout(1105.98초), 동일 실패 항목을 포함한 최종 **75개/28.17초** 통과.
  모의 메타데이터로 링크를 판정했으며 실제 링크·profile/ACL/WFP 정책을 만들지 않았다.
  timeout 원인은 확정하지 않았다. 최종 제품/테스트 소스는 검증 후 변경하지 않았다.
  보고서 `work/package-boundary-final-20261008-a649.xml`, SHA256
  `d5ca8233fb341ba6f5966f97f1a6424b0acaf44cb56202d1a14e08ca42fe0390`.
- Ruff·141개 포맷·PowerShell 두 파일 문법 통과. 기존 d509 패키지의 새 Python 검사
  **1160개**와 PowerShell `-PreflightOnly`도 통과했다. 앱 실행은 하지 않았다.
- 최신 소스 전체 회귀·새 EXE/ZIP 빌드는 하지 않았다. 아래 1802개 및 프리뷰 결과는
  이번 수정 전 기록이다. 촬영/추론/외부 통신/실제 입력·profile/ACL/WFP/방화벽·설치/Git 변경 없음.
  기존 산출물·native factory/촬영 차단·개발 추정 약 92% 유지. 실사용/개인정보/출시는 미완료다.


## 입력 실패 정지·확대 취소 및 새 프리뷰 (2026-10-08, 이전 프리뷰)

- 모의 오류 10개와 확대 콜백 4개를 수정 전 실패로 재현했다. 기존 pause/held를 재사용해
  이동/버튼/휠/모드 오류 직후 정지·해제 재시도·원래 OSError 전달을 공통 처리했다.
  Qt 모드 버튼은 정지/재시도 안내를 표시한다. 모드 변경은 확대 대기를 취소하며
  요청 번호와 closing 검사로 이전 콜백의 새 요청 덮어쓰기·종료 중 캡처/표시를 막는다.
- 중간 관련 98개/130.20초 이후 최종 변경 조건 **16개/2.80초** 통과.
  `work/input-fail-closed-final-targets-20261008-d509.xml`, SHA256
  `11250c3dfea2b811f5d027449735fb4075646b641dd370ca307d538682d9af47`.
  최종 전체 **1802개/757.73초**, 실패·오류·skip 0.
  `work/input-fail-closed-full-20261008-d509.xml`, SHA256
  `c0987a625748606cfac1c3a903b36a6f3142571e981c947cddab8a143cdb153c`.
  마지막 포맷 후 실행했으며 검증 시작 후 제품·테스트 소스는 변경하지 않았다.
  로컬 파이프/asyncio를 위해 제한 밖에서 실행했고 외부 Jev는 모의 응답·입력은 기록 백엔드다.
- 안내 렌더 **2개/0.99초**, 380/900px 자체 위젯 이미지 확인. 기존 Windows 글꼴을
  QA 프로세스에만 읽었고 실제 데스크톱/스크린리더 전체 검증은 아니다.
  `work/input-fail-closed-visual-20261008-d509.xml`, SHA256
  `436cf4c57fe40e9509517a243fc5e27e6f3e923ba01342e9414c94a255254cae`.
- 새 빌드 exit 0, `dist/input-fail-closed-preview-20261008-d509/GazeMouse`, 로그
  `work/input-fail-closed-build-20261008-d509.log`, 작업 공간
  `work/application-build-8c666d675daa4ee0bfd7b8e446d8d3bf`.
  수정된 7개 메서드/내부 콜백의 바이트코드·상수·이름·예외 테이블을 소스와 대조했다.
  이것이 전체 runtime/source 인증 증거는 아니다. 갱신한 사용 안내의 소스/패키지 해시도 동일하다.
- 원본 camera-free 5종 통과, `work/package-check-f1bbab9b9d1f456a8e0edc05d6a61748`.
  ZIP CRC/체크섬·모델/필수 파일/개인 경로 검사와 **1160개/566388382 bytes** 전체 파일의
  상대 경로·SHA256 동일성 확인 통과. 추출본 `work/input-fail-closed-extract-20261008-d509`.
  ZIP 301012354 bytes. 추출본 camera-free 실행 5종도 통과했다.
  보고서: `work/package-check-5fc7665945da4bb3a3dde4968b789fa6`.
  [산출물/해시](RELEASE.md). 최종 결과를 저장하고 이번 작업을 중지한다.
- 이번 촬영/추론/외부 통신/실제 마우스 입력·profile/ACL/WFP/방화벽/네트워크 설정·
  설치·Git 변경 없음. factory/촬영 차단 유지. IPv6 환경·보호/복구/신뢰·추론 개인정보·
  원래 성능과 설치/공개 배포는 남아 있다. 개발 추정 약 92% 유지.


## 입력 해제 실패 후 재개 차단·새 프리뷰 (2026-10-08, 이전 패키지)

- 수정 전 전체 1780개는 통과했으나 새 합성 회귀에서 6개 실패/1개 통과로 빈틈을 재현했다.
  일반/더블/드래그 해제 실패, 종료 후 재승인, 380/900px UI의 재개 상태를 추가했다.
- 기존 RLock/pause/held 상태를 재사용해 해제 성공 전 새 입력과 종료 후 재개를 막았다.
  진행 중 드래그는 유지한다. UI는 실패를 ‘제어 중’으로 표시하지 않고 정지/재시도 안내와
  접근성 설명을 갱신한다. 입력/앱 외 관련 없는 모듈은 수정하지 않았다.
- 제품 수정 후 전체 **1787개/338.60초**, 실패·오류·skip 0.
  `work/final-input-safe-tests-20261008-c247a.xml`, SHA256
  `9e874af3b92ab8c5699e9e0bf432982ce24402e5ff42cc92f952862ee18eeb93`.
  이후 렌더 테스트에 event 처리와 안내 height 검사만 추가했다. 제품 소스 변경 없이
  최종 관련 **87개/82.11초**, `work/input-rearm-final-20261008-c247a.xml`, SHA256
  `dbe700094414bd001561ab30fa3ab994e38c42274df50c2203ddf337031ca911`을 통과했다.
  최종 Ruff·139개 포맷도 통과했다. 로컬 asyncio 때문에 제한 밖에서 실행했으며 Jev는
  모의 응답, 입력은 RecordingBackend, Windows 수명 시험은 소유 시험 프로세스/Job·파이프만 사용했다.
- 렌더 회귀 **2개/0.42초**, `work/input-rearm-visual-final-20261008-c247a.xml`, SHA256
  `588104aa16e8739433a35337c576e694b02d32ad290007250d789e935c8e176d`.
  Windows Qt에는 448개 글꼴이 있었지만 offscreen 목록은 0개였다. 기존 Segoe UI/Malgun Gothic을
  QA 프로세스에만 등록해 자체 위젯의 380/900px 안내 이미지를 확인했다. 좁은 창도 event 처리 후
  필요한 높이 38px로 갱신되어 재시도 안내가 모두 보인다. 글꼴 설치/시스템 변경이나
  제품 글꼴 강제 변경은 없다. 실제 데스크톱·스크린리더·전체 UI 외관을 모두 검증한 것은 아니다.
- 새 빌드 exit 0, `dist/input-safety-preview-20261008-c247a/GazeMouse`,
  로그 `work/input-safety-build-20261008-c247a.log`, 작업 공간
  `work/application-build-e43cad5edeec4372a214f2b76d5bcd22`. EXE의 arm/toggle_control/refresh_control_ui
  바이트코드·상수·이름·예외 테이블을 소스와 대조했다. 이것이 전체 runtime 신뢰 증거는 아니다.
- 원본/추출본 camera-free 5종 모두 통과. 각각
  `work/package-check-ba754488f97e4d33883c57c0035c9768`,
  `work/package-check-a45f4a8220204e6990b84497e609b834`.
  ZIP CRC·SHA256·필수 파일/모델·개인 경로 검사 및 **1160개/566387536 bytes**의 경로·SHA256
  전체 동일성 확인 통과. 추출본 `work/input-safety-extract-20261008-c247a`.
  이전 패키지/ZIP은 보존했고 [새 산출물 해시](RELEASE.md)에 기록했다.
- MIT LICENSE·갱신된 사용 안내·제3자 고지 포함, 고지 MISSING 0/VirtualKeyboard 파일 0.
  일반 사용자 설치/제거·간접 native 전체 재배포 조건 확인을 대신하지 않는다.
- 이번 실제 촬영/MediaPipe/Jev 외부 통신/마우스 입력·AppContainer/profile/ACL/WFP/방화벽·
  네트워크 설정 변경과 Git/GitHub 작업은 없다. factory/촬영 gate 및 privacy/release false 유지.
  IPv6 환경은 미응답이며 원래 실사용 합격·복구/신뢰·정식 배포가 남아 있다. 개발 추정 약 92% 유지.


## 최신 앱·작업자 프리뷰 및 ZIP 추출본 (2026-10-08, 이전 패키지)

- 기존 `build.ps1/build.py`를 재사용해 새 패키지
  `dist/current-source-preview-20261008-b9850/GazeMouse`에 앱·카메라 작업자를 컴파일했다.
  Python 3.14.7·PyInstaller 6.22.3, 빌드 exit 0. 기존 산출물을 덮어쓰지 않았다.
  로그 `work/preview-build-20261008-b9850.log`, 작업 공간
  `work/application-build-2ccb77f13bb242b89b5a4278037126de`.
- 관련 Ruff·9개 포맷 통과, 집중 회귀 **70개/13.55초**, 실패·오류·skip 0.
  `work/preview-build-tests-20261008-b9850-native.xml`, SHA256
  `8948579c5334b09074162225d61a8146e272853f3b4a753bcc6ac5d590938162`.
  첫 제한 안 실행은 self-test의 로컬 asyncio 소켓 생성에서 멈춰 완료하지 못했다.
  별도 faulthandler 5초 진단에서 socket._fallback_socketpair → accept 대기를 확인했고,
  정확한 명령/런타임 경로의 해당 테스트 프로세스 두 개만 종료했다. 제한 밖에서 같은
  오프라인 회귀를 새 임시 경로로 통과했다. 외부 서비스 장애로 오인하거나 미완료 실행을
  합격으로 세지 않았다. 실제 Jev HTTP 전송은 MockTransport로 차단된 테스트다.
- 원본 패키지의 `verify-build.ps1` 5종 모두 통과:
  smoke-test, target-test-smoke, performance-empty-smoke, self-test, worker-guard-test.
  보고서 `work/package-check-d84da5ba685844b98cd708f44cbe7860`.
  ZIP을 새 `work/preview-extract-20261008-b9850`에 추출하고 같은 5종을 통과했다.
  보고서 `work/package-check-1534b6c9fdfa4185ba38bb3eb387680c`.
  UI는 offscreen 실행이므로 실제 화면 외관을 검증한 것은 아니다. 성능 보고서는
  시작하지 않은 preview-recording, 표본/입력/Jev 작업 0과 release/privacy false를 유지한다.
  UIA 기본 연결·화면 밖 IPC와 오프라인 Jev 응답을 확인했으며 실제 서비스 성능은 아니다.
  작업자는 privacy_block을 반환했고 stopped/pipes_closed=true, 촬영 승인/추론/입력=false다.
- ZIP CRC, SHA256 sidecar, 원본·추출본 필수 파일/모델 해시·개인 경로 제외 검사 통과.
  **1160개 파일, 총 566386955 bytes**의 상대 경로/파일 SHA256 전체가 원본과 추출본에서
  동일하다. ZIP 301013133 bytes, SHA256
  `9df40b97d87f0922c27dcc0ffa442c2a48b07db7d29b723743e9984e7382bdef`.
  [현재 산출물/EXE 해시](RELEASE.md).
- EXE archive의 camera_session/camera_network_policy_design/windows_camera_policy 및
  native 활성화 차단을 확인했다. 작업자 archive에는 촬영 차단이 있고
  PySide6/httpx/keyring/uiautomation 모듈이 없다. 초기 구성 조회에서 시험 전용
  network_evidence도 포함됐을 것으로 잘못 가정해 KeyError가 발생했다. 호출 위치를 확인한
  결과 check_camera_isolation/check_worker_policy_trial 스크립트에서만 사용하는 도구이며,
  앱에 사용하지 않는 모듈을 억지로 넣지 않았다. 판독 수정은 소스 도구 변경으로 구분한다.
- MIT LICENSE·사용 안내·모델·제3자 고지/버전 고정 원문 포함. 고지 목록 MISSING 0,
  VirtualKeyboard 파일 0. 빌드 로그에는 사용하지 않는 MediaPipe LLM 변환/pycparser 표와
  UIA DLL ctypes 검색 경고가 있다. UIA X64/X86 DLL은 실제 패키지에 있으며 camera-free
  UIA self-test는 통과했다. 추가 ML 라이브러리를 설치하거나 전체 간접 native 의존성/법적
  조건을 모두 검증한 것으로 표시하지 않는다.
- 설치·Git/GitHub·실제 촬영/추론/Jev 서비스/입력·임시 AppContainer/profile/ACL/WFP/
  네트워크 설정 변경 없음. 기존 factory/촬영 차단·network_privacy_verified=false 유지.
  IPv6 지원 환경 질문에는 아직 답변이 없으며 같은 native trial을 반복하지 않았다.
  70개는 이 패키지 집중 회귀이지 최신 전체 소스/실사용/복구/설치/공개 합격이 아니다.
  개발 추정 약 92% 유지.


## 승인된 실제 IPv4 TCP·UDP 소유 차단 관찰 (2026-10-08, 최신)

- 사용자 명시 승인 후 관리자 창으로 fresh profile·새 copy RX·exact SID 규칙 4개를 생성하고,
  정지 카메라 owner를 유지한 채 격리 helper로 고정 TCP 443·UDP 53 v4/v6 시험을 수행했다.
  첫 원본 `work/worker-network-trial-019d56e201c06-1791426728389/report.json`, trial_id
  `35b86c1e762246a2b7b33257de34c757`, SHA256
  `745dd24eed1786c69e0807e2a7a00f9513d858e18a4fad37123fb9a7890eebff`.
  passed=false, 5342ms, 네 query 모두 no_matching_drop였고 정상 정리를 확인했다.
- 같은 helper의 기존 이벤트만 관리자 읽기 전용으로 조회했다. collection_enabled=true,
  event_keywords=0, IPv4 TCP/UDP 각 1개, IPv6 0개를 관찰했다. 실제 type은
  `FWPM_NET_EVENT_TYPE_PUBLIC_CLASSIFY_DROP`이었다. 기존 파서는 SDK enum label만 비교했다.
  두 정확한 label만 지원하도록 수정했다. prefix/숫자/allow/다른 drop 종류를 일반 허용하지
  않으며 기존 SID·ID·가족·시간·목적지/프로토콜·native owner 대조를 그대로 유지한다.
  원문 packet/XML은 저장하지 않고 익명 개수·기술적 type label만 보존했다.
  실제 netsh 표기는 이 기기의 관찰이며 SDK enum의 공통 변경을 뜻하지 않는다.
  [SDK enum](https://learn.microsoft.com/en-us/windows/win32/api/fwpmtypes/ne-fwpmtypes-fwpm_net_event_type),
  [조회 기능](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/netsh-wfp).
- 수정/집중 모의 178개 이후 같은 승인 범위의 새 시험을 한 번 수행했다.
  `work/worker-network-fixed-e9b6cab9c7269-1791427140399/report.json`, trial_id
  `d1bdfc48955e4855a1d570582116de51`, SHA256
  `6e185ced6d406314b8d735c809ac49604810481f88eb6251c514114c3cc74e94`.
  **IPv4 TCP(code 1)·UDP(code 2) 각각 소유 CONNECT filterId의 fresh drop 1개**와 query 전후
  native 소유 대조를 확인했다. UDP timeout 자체를 근거로 인정하지 않았다.
- IPv6 TCP/UDP는 일반 소켓 오류(code 3), matching drop 0으로 미확인이다. 현재 IPv6 기본
  경로가 없음을 제한 밖 CIM 읽기 조회로 확인했고 익명 sidecar에 저장했다. 제한 안의 첫 CIM
  접근 거부를 route 없음으로 오인하지 않는다. 기본 경로 부재는 오류 원인의 단서일 뿐 code 3의
  정확한 SocketError 또는 정책 차단 증거가 아니다. 네트워크 설정/route는 변경하지 않았다.
- 전체 trial은 passed=false·owned_network_drops_verified=false, 5574ms다. 네 helper 종료와
  카메라 whole Job/handles/pipes·소유 정책·임시 profile/RX 정리는 통과했다. 해당 mapping/
  storage/시험 루트 ACL no_residue_observed. network 단계 실패 후 journal COMPLETE 읽기는
  미실행이라 protected_journal_verified=false며 이는 owned_wfp_cleanup_verified=true와 구분한다.
  원본 보고서/보호 기록/copy는 보존했다. 전체 OS/하위 파일 감사나 강제 종료/복구 검증은 아니다.
- 최종 집중 모의 **524개/9.38초**, 실패·오류·skip 0, 실제 프로세스 시험 5개 명시 제외.
  `work/public-drop-final-4b49b0c9ea5d45a3908e674e4b365cfb.xml`, SHA256
  `df61e53e0b4ccaa5821c93437bdd9021ca58574560f629fd0a98d6928b7d4d45`.
  전체 Ruff·139개 포맷 통과. SDK/netsh label 호환과 다른 label 거부, 관찰한 label을 기본
  fixture로 사용한 실제 어댑터 모형·제품 owner 통합 순서/실패 회귀를 검증했다.
- 카메라 재개/촬영/MediaPipe/Jev/입력·원본 ACL·기존 방화벽·전역 수집 설정 변경 없음.
  factory/촬영 gate·network_privacy_verified=false 유지. 실제 IPv6 공개 주소·다른 경로·추론
  개인정보·실행 중 보호/고아 복구·시선·설치/출시는 남아 있다. Git·EXE/ZIP 변경 없음.


## 카메라 없는 소유 규칙 TCP·UDP 시험 경로 (2026-10-08, 이전 소스·모의)

- `network_evidence.read_policy_drops`는 기존 이벤트를 helper 경로·고정 목적지·시간·TCP/UDP로
  좁히고 exact SID·outbound/non-loopback·해당 IPv4/IPv6 CONNECT filterId를 요구한다.
  native owner의 전체 소유 규칙을 조회 전후 대조한다. 일반 capability drop, receive/다른 가족
  규칙, stale/누락·잘못된 필드·규칙 변경/조회 불가는 소유 차단 증거가 아니다. 요청 원문은 저장하지 않는다.
  [drop의 filterId 정의](https://learn.microsoft.com/en-us/windows/win32/api/fwpmtypes/ns-fwpmtypes-fwpm_net_event_classify_drop2),
  [읽기 전용 netsh 필터](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/netsh-wfp).
- 기존 worker 시험에 별도 `-AllowNetworkPolicyTrial`을 연결했다. 카메라 EXE를 정지 상태로
  유지하고 동일 fresh SID의 helper만 고정 v4/v6 TCP 443·UDP 53 질의를 시도한다. AppContainer
  network capability·격리 밖 baseline·WFP 수집 설정 변경을 추가하지 않는다. 새 실행 승인 전에는 사용하지 않는다.
- whole helper Job 종료·handles/pipes 정리를 먼저 확인한 뒤 카메라/정책/RX/profile을 정리한다.
  helper 종료 불확실성에는 모두 보존한다. 네 probe 모두 올바른 drop과 helper·정책·profile 정리를
  확인해야 제한 시험이 합격한다. TCP/UDP 성공, 일반 오류/시간 초과만, IPv6 경로 부재는 합격이 아니다.
  이 정상 경로가 실제로 합격하더라도 `network_privacy_verified=false`와 제품 gate를 유지한다.
- 최종 집중 **517개/7.59초**, 실패·오류·skip 0, 실제 프로세스 시험 5개 명시 제외.
  `work/policy-network-final-ac8f5d2e59a04377a5a73184deaf9c09.xml`, SHA256
  `081d18b45c74bf00a3570ea0c5064dcb0f141a14833e42becd1c04fcdad46f22`.
  parser의 정확한 ID/가족/프로토콜·receipt 검증, native 어댑터 모형과 제품 owner를 연결한
  전체 순서, 통신 성공/조회 부재/컴파일·launch·wait·정리·취소·규칙 변조 실패를 검증했다.
  첫 실행은 temp fixture 19개 준비 오류, 확대 회귀는 하드링크 fixture 권한 오류 1개였다.
  제품 검사를 완화하지 않고 최종 동일 회귀를 실행 제한 밖에서 통과했다.
- 전체 Ruff·139개 포맷, PowerShell parser, base Python `-I -S --help` 통과. 새 실제 Windows
  profile/ACL/WFP/프로세스·통신/촬영 시험은 하지 않았다. 모의 합격은 실제 패킷 차단·실행 중
  보호·강제 종료/고아 복구·촬영 개인정보·시선·설치/출시 증거가 아니다. Git·EXE/ZIP 변경 없음.


## 실제 정지 작업자·규칙 준비/정리 시험 성공 (2026-10-08, 이전 실제 결과)

- 사용자 관리자 출력과 원본 JSON을 대조했다.
  `work/worker-policy-trial-ae286b393b9248798fc1bbbde193534e/report.json`, SHA256
  `45295c9bd403c6d86488e051df23e1804474a0acd00d22f5a5d02edb3b9a7a53`.
  trial_id `25b3aa8a51e34033ab814f8b00975076`, **passed=true**, failures 0, 1188ms.
- 새 copy/profile/RX를 사용한 제품 `CameraWorker.prepare_policy`의 CREATE_SUSPENDED
  작업자 token/owned Job·exact SID 필터 4개·적용 전후 대조·inert health가 실제로 통과했다.
  whole Job 종료 → 필터 부재/engine 정리 → handles/pipes 닫기 → copy RX/profile 제거,
  보호 journal COMPLETE 확인도 통과했다. cleanup owner/profile retained 모두 false.
- 해당 profile mapping/storage와 시험 루트 DACL의 읽기 전용 관찰은 `no_residue_observed`,
  mapping/storage/ACL absent, matching/inherited matching ACE 0이다. 전체 OS/모든 하위 파일
  감사는 아니다. 시험 copy·원본 JSON·보호 journal은 보존하고 이번에 삭제하지 않았다.
- resume/camera/추론/통신/입력/원본 ACL/기존 방화벽/전역 옵션/gate 변경은 없었다.
  `independent_suspension_attestation=false`, `network_privacy_verified=false`다.
  실제 트래픽 차단·실행 중 보호·다른 관리자에 대한 정지 증명·강제 종료/고아 복구·촬영
  개인정보·시선/설치/출시 합격으로 확대하지 않는다. 1188ms는 시험 본체의 시간이다.
- 이번에는 상태 문서만 갱신했다. 앱 코드/Windows 정책/추가 시험/Git/EXE·ZIP 변경 없음.
  이전 집중 모의 384개/6.67초 및 Ruff·157개 포맷은 이번 재실행 결과가 아니다.
  정상 inert 시험의 반복 요청은 종료하며, 새 resume/통신/촬영 native 범위는 별도 승인이다.
  production factory/촬영 gate는 유지한다.


## 승인된 정지 작업자·규칙 시험의 준비와 모의 검증 (2026-10-07, 이전 단계)

- 사용자 승인 범위: fresh capability-free profile·새 복사본 RX·전용 규칙 4개, 실제 제품 작업자를
  CREATE_SUSPENDED 상태로만 생성/준비하고 종료·정리한다. 촬영/추론/통신/입력/원본 ACL/
  기존 방화벽/전역 옵션 변경, resume/GUI/native factory 활성화는 포함하지 않는다.
- 새 wrapper/CLI는 제품 `CameraWorker.prepare_policy`와 `IsolationWorkspace`를 재사용한다.
  token/owned Job·적용 전후 필터·inert health 확인 후 whole Job 종료 → 정책 부재/engine 종료 →
  handles/pipes 닫기 → 복사본 RX/profile 제거를 수행한다. 보호 journal COMPLETE 및 해당 profile
  mapping/storage/시험 루트 DACL의 `no_residue_observed`도 성공 조건이다. 전체 OS 감사는 아니다.
- 미완료 정리는 profile/RX를 보존한다. 두 예외를 보존하고 native status/익명 readback을
  추출한다. SID/PID·오류 원문을 aggregate 보고서에 저장하거나 이전 파일로 삭제 권한을 얻지 않는다.
  `worker_resume_requested=false`, `independent_suspension_attestation=false`,
  `network_privacy_verified=false`를 유지한다. 실제 실행 중 보호·독립 정지 증명은 아니다.
- 마지막 수정·포맷 후 집중 **384개/6.67초**, 실패·오류·skip 0. 전체 Ruff·157개 포맷 통과.
  `work/wfp-worker-trial-5c67e580dc5b448f8c3f94ac7e51b56f.xml`, SHA256
  `8c4e95912c444bf028d24b9196cf3616bb89e226ee50d8ac969a0c86f6a57d6a`.
  정상 순서와 준비/조회/정리/중단 실패, profile/RX 보존, 양쪽 예외, 익명 보고 및 파일 재사용 거부를
  모의로 검증했다. 전체 제품 회귀는 재실행하지 않았다.
- PowerShell 문법, base Python `-I -S` bootstrap의 `--help` 및 기존 기본 패키지 읽기 전용
  검증(1160 파일/model hash/필수 파일)은 통과했다. 현재 환경의 관리자 token은 false다.
  wrapper 실제 호출은 관리자 사전 검사에서 변경 없이 종료했다. 새 실제 Windows profile/ACL/
  worker·Job/WFP/DPAPI 시험은 아직 실행하지 않았다. 관리자 직접 실행 결과가 필요한 상태다.
  실행 제한 밖의 읽기 전용 token 확인도 Administrator=false였다. UAC 실행은 하지 않았다.
  소스/촬영 gate·기존 EXE/ZIP 유지, Git 업로드 없음. 아래 profile-only 성공과 이 시험을 구분한다.


## 작업자 준비의 적용 전 대조·취소 정리 (2026-10-07, 이전 단계)

- `TemporaryPolicyPreparation.prepare`는 미커밋 필터를 먼저 대조하고 작업자 identity/정지
  상태를 다시 확인한 뒤 commit한다. 적용 후 전체 대조·작업자 재검증도 유지한다.
  적용 전 불일치/조회 실패/취소에는 commit을 호출하지 않고 작업자 종료 확인 뒤 abort한다.
  적용 후 실패와 정리 불확실성에는 기존 소유 정리/owner 보존 계약을 유지한다.
- 모형에서 미커밋 객체 조회, 적용 전후의 잘못된 SID/layer/ID·누락/중복/추가/타입,
  조회 예외·작업자 identity/정지 상태 변경을 검증했다. native API 모형과 `CameraWorker`의
  flags/SID/ID/누락 변조 및 적용 전 취소가 commit 없이 Job 정지 → abort로 정리되는지도 검증했다.
- 마지막 코드 수정·포맷 후 집중 **318개/2.78초**, 실패·오류·skip 0. 전체 Ruff·155개 포맷 통과.
  `work/wfp-worker-precommit-e6416c0146704ac69ed787654e159216.xml`, SHA256
  `bae7970bc514db6cd4e3e2310a98d478b33fdf52ee31451aaff5ce5ff994f9f7`.
  실제 DLL/profile/worker·Job/WFP/DPAPI/ACL/촬영/추론/통신/입력·시스템 시험은 실행하지 않았다.
  초기 회귀의 순서 기대값 1건을 수정한 뒤 위 최종 결과를 얻었다. 전체 제품 회귀는 재실행하지 않았다.
- 아래 profile-only 실제 성공은 수정된 작업자 경로의 native 검증을 대신하지 않는다.
  factory/촬영 차단과 원본 보고서·보호 기록·기존 EXE/ZIP 유지, Git 업로드 없음.
  native worker 준비·정리 시험은 별도 범위 승인이 필요하며 같은 profile-only 시험은 반복하지 않는다.


## 실제 제한된 생성·대조·정리 시험 성공 (2026-10-07, 이전 단계)

- 사용자 관리자 실행과 저장된 원본 JSON을 대조했다.
  `work/profile-filter-trial-f8cfa2deeb114c599176dfcf28ca0f59/report.json`, SHA256
  `0d8726c46da86a694822f260d988385f71fe62ced8501eae36ddd491c59bbafc`.
  trial_id `9dc2172a468d46508bf8893f8cf9b070`, **passed=true**, failures 0, 104ms.
- profile 생성, Add 4개, commit 전후 전체 native identity/header/SID 조건 대조, commit,
  소유 규칙·sublayer 삭제/부재 확인·engine 종료, 보호 journal COMPLETE 읽기, profile 제거를
  통과했다. filter readback/owned cleanup/protected journal/profile removed 모두 true,
  profile retained false. 이전 context/weight/INDEXED 수정의 이 환경 정상 경로가 실제로 통과했다.
- worker/camera/MediaPipe/통신 요청/입력/ACL/전역 WFP 옵션/기존 방화벽 변경은 없고
  `network_privacy_verified=false`다. 실제 트래픽 차단 효과, 다른 앱의 무영향, 작업자 수명/
  고아 복구·강제 종료·BFE 장애/촬영 개인정보/성능·오선택·출시 합격을 증명하지 않는다.
  104ms는 제한 시험 본체의 시간이지 앱 시작·영상 처리·포인터/Jev 지연 수치가 아니다.
- 원본/보호 기록과 이전 실패 증거를 보존했다. 이번에는 상태 문서만 갱신하고 추가 시험/
  앱 코드/gate/Windows 정책/Git/EXE·ZIP을 변경하지 않았다. 직전 모의 298개/2.09초와
  Ruff·155개 포맷은 그 변경 단계의 결과이며 이번에 다시 실행하지 않았다.
  같은 생성·대조·정리 시험의 반복 요청은 종료하고, 다음 worker/통신/촬영 native 범위는
  별도 승인 후 다룬다. production factory/촬영 gate는 유지한다.


## 실제 INDEXED 플래그 불일치·명시 요청/대조 수정 (2026-10-07, 이전 단계)

- 다섯 번째 사용자 관리자 결과와 원본 JSON을 대조했다.
  `work/profile-filter-trial-562acced2d8f41fea3d9df45a04734c9/report.json`, SHA256
  `bac10ac2c59f63c5955990ffbdbabcfc58d4b4dbe5c9298dcac63d73bb586a4f`.
  Add 4개, commit 전 header에서 flags만 불일치: 요청/기대 0, 반환 64/0x40. 다른 header
  비교는 일치했고 SID 조건 내용은 header 실패로 미실행. abort/owned cleanup true, profile
  제거 true/보존 false, 44ms. commit·실제 차단·보호 기록 읽기의 성공은 아니다.
- [Microsoft SDK 플래그 정의](https://github.com/microsoft/win32metadata/blob/main/generation/WinSDK/RecompiledIdlHeaders/shared/fwpmtypes.h#L446)에서
  0x40은 INDEXED이며 [공식 구조 설명](https://learn.microsoft.com/en-us/windows/win32/api/fwpmtypes/ns-fwpmtypes-fwpm_filter0)은
  classification 중 빠른 lookup을 위한 플래그로 설명한다. 해당 관찰값을 오류로 취급하던
  요청/검증의 불일치를 수정해 INDEXED를 명시 요청하고 정확히 같은 값만 인정한다.
  이것을 모든 OS의 자동 추가 보장, 차단 효과나 우선순위 합격으로 확대하지 않는다.
- 다른 flags를 masking하거나 0/64 선택 허용하지 않는다. persistent/disabled/provider context/
  permit 관련·unknown bit와 기존 GUID/ID/SID/tag/layer/action/weight·조건 검사는 유지한다.
  optional 익명 진단과 실패 정리 계약도 유지하며 production factory/촬영 gate를 해제하지 않는다.
- 마지막 수정/포맷 후 집중 **298개/2.09초**, 실패·오류·skip 0. 모형에서 기존 0 요청의
  INDEXED 반환/commit 전 abort, 명시 요청의 생성·대조·정리, 11가지 다른 flags 및 혼합값의
  삭제 거부와 owner 보존을 검증했다. 전체 Ruff·155개 포맷 통과.
  `work/wfp-indexed-flags-27616df61df949499d8cc3c4b333fd7d.xml`, SHA256
  `3cfdb15fb0c5828dd7c7b44972c73d79ddb72a4e90e6e5845053816812b11dbf`.
  실제 DLL/profile/WFP/DPAPI/촬영/통신/입력·시스템 시험을 추가 실행하지 않았다.
  원본/보호 기록 보존. 수정 후 실제 Windows 생성/대조/정리 성공은 다음 관리자 결과로 확인해야 한다.


## 하위 계층 통과·필터 header 불일치 진단 (2026-10-07, 이전 단계)

- 사용자 네 번째 실행과 저장된 원본을 대조했다.
  `work/profile-filter-trial-e88153d4e6014aed895557860f7b7555/report.json`, SHA256
  `1444166b246c9bc75ce63f792d87e3ff11268c9524ac3824107af5fc532221b3`.
  Add 4개 후 commit 전 `camera_policy_filter_ownership_mismatch`. 소스 호출 순서상 sublayer
  대조 이후 개별 필터 header 실패이며 실제 불일치 필드는 아직 없다. abort/owned cleanup true,
  profile 제거 true/보존 false, 39ms. commit·실제 차단·journal 읽기 합격은 아니다.
- 기존 12개 header 검사의 결과를 `FilterReadback`의 scalar에 모두 복사한다. optional
  `filter_readback`과 `mismatched_fields`만 실패 JSON에 추가하며 reason/native_status와
  sublayer 진단은 유지한다. 실제 GUID/ID/SID/nonce/tag 내용/포인터는 저장하지 않는다.
  조건 내용은 header 전체 검사를 통과한 뒤에만 읽고 RPC allocation 반환 전 snapshot을 복사한다.
  flags/type/필터 ID를 무시하거나 반환값을 자동 채택하지 않는다.
- [Microsoft FWPM_FILTER0 정의](https://learn.microsoft.com/en-us/windows/win32/api/fwpmtypes/ns-fwpmtypes-fwpm_filter0)를
  대조했다. 이것만으로 이번 flags/weight/ID 중 어느 것이 다른지 확정할 수 없어 기대값을 바꾸지 않았다.
  실제 metadata가 담긴 다음 관리자 결과가 필요하며 추측 기반 활성화를 하지 않는다.
- 마지막 수정/포맷 후 집중 **286개/2.05초**, 실패·오류·skip 0. 모든 header 항목의 변조,
  RPC 해제·복원 뒤 snapshot 안정성, 익명 JSON/복수 불일치 표시·조건 dereference 금지,
  commit 전 abort·소유 정리를 모의로 검증했다. 전체 Ruff·155개 포맷 통과.
  `work/wfp-filter-readback-0bd0a292cb594235b2a7604ff7d5fb5b.xml`, SHA256
  `cb611f0271b50031d2ee771e3ce26c95abe13844a75d0ab4747c8fc8b9c92dbb`.
  실제 DLL/profile/WFP/DPAPI/촬영/통신/입력·시스템 시험을 추가 실행하지 않았다.
  원본/보호 기록과 factory/촬영 gate를 유지했다. 원인 및 수정 후 native 성공은 미확정이다.


## 실제 weight 불일치 확인·명시 요청값 수정 (2026-10-07, 이전 단계)

- 사용자의 세 번째 관리자 실행과 원본 JSON을 확인했다.
  `work/profile-filter-trial-6cf345041e9f40bc9c26577d5b062223/report.json`, SHA256
  `830e9438570ea7dcf6e4f37e6dc9aa23e93cc4c946b167c02a207b06310fbf33`.
  4개 Add 후 commit 전 **weight만 불일치**: 요청 65535, 반환 65534. key/flags/provider/tag
  일치, abort/owned cleanup 확인 true, profile 제거 true/보존 false, 40ms. 실제 적용 성공은 아니다.
- 생성 요청과 엄격한 대조값을 같은 `SUBLAYER_WEIGHT=0xFFFE`로 변경했다. 반환값을 자동 채택하거나
  range/masking/예외 허용하지 않는다. 이 기기의 관찰값을 사용하며 OS 전반의 정규화 규칙으로
  주장하지 않는다. 나머지 소유 검사/익명 보고/실패 정리/촬영 및 native factory gate는 유지한다.
- 마지막 수정/포맷 후 집중 **283개/2.02초**, 실패·오류·skip 0. 모형에서 기존 최대값 요청의
  readback 실패와 commit 전 rollback, 명시 요청값의 정상 수명, 다른 weight 거부/삭제 금지를
  검증했다. 전체 Ruff·155개 포맷 통과. 실제 profile/WFP/DPAPI/촬영/통신/입력은 실행하지 않았다.
  `work/wfp-sublayer-weight-e6fefe17c8af4824a4303c429f217bfb.xml`, SHA256
  `5058989226a6c6ba3f12453013f2ea3d72356934d107c92b5e8ae8e989bb28f6`.
  원본/보호 기록 보존. 다음은 같은 관리자 wrapper의 새 실제 결과이며 수정 후 native 성공은 미확인이다.


## 실제 규칙 Add 4개 통과·하위 계층 readback 미확정 (2026-10-07, 이전 단계)

- 사용자 재실행의 원본 JSON을 현재 파일에서 확인했다.
  `work/profile-filter-trial-a2a10211882543e394631446b48c2351/report.json`, SHA256
  `a5bccc6c06019345bd0466700fd5fe0fb420881c5986db20c0476498af1a31a7`.
  4개 Add 성공 후 **precommit_readback**에서 sublayer ownership mismatch. abort/owned cleanup
  확인 true, profile 제거 true/보존 false, 40ms. commit·보호 journal 읽기·실제 차단은 미검증.
  원본은 수정하지 않았다. 어느 필드가 다른지 보고서에 없으므로 원인은 미확정이다.
- ctypes는 현재 Microsoft SDK 헤더와 일치한다. MinGW 헤더는 sublayer flags를 UINT16으로
  선언하고 SDK는 UINT32로 선언한다. size/offset만의 C 대조로 field width를 증명하지 못하므로
  상위 flags bit를 읽는 계약을 추가했다. 실제 ABI 원인이라고 단정하거나 UINT16으로 바꾸지 않았다.
  [Microsoft 헤더](https://github.com/microsoft/win32metadata/blob/main/generation/WinSDK/RecompiledIdlHeaders/shared/fwpmtypes.h),
  [sublayer 구조](https://learn.microsoft.com/en-us/windows/win32/api/fwpmtypes/ns-fwpmtypes-fwpm_sublayer0).
- 예외/시험 JSON에 anonymous snapshot과 `mismatched_fields`를 추가했다. key 일치 여부,
  flags·weight·tag 크기/provider 존재/tag 일치만 복사하고 actual GUID/SID/nonce/bytes/pointer는
  기록하지 않는다. snapshot은 `FwpmFreeMemory0` 전에 복사하며 기존 소유 검사를 모두 유지한다.
  기존 JSON consumer에 optional 필드만 추가했고 reason/native_status/실패 및 정리 계약은 유지한다.
- 마지막 수정/포맷 후 집중 **279개/1.99초**, 실패·오류·skip 0. 다섯 항목 변조·동일 길이 tag
  변조·snapshot/JSON 익명성·native 구조 복원 뒤 snapshot 안정성·precommit abort를 모의로 검증했다.
  전체 Ruff·155개 포맷 통과. 이번에는 실제 native 변경/촬영/통신/입력/설치/Git을 추가 실행하지 않았다.
  `work/wfp-sublayer-readback-4d15f176b96540e6984f0a8c3f5f5274.xml`, SHA256
  `91cf4994c763d3498d7656707b272b87e3dd3d3e5f7bd280dc0f7bdb04a4f184`.
  다음 새 관리자 결과의 불일치 항목이 필요하다. factory와 촬영 차단은 유지한다.


## 실제 첫 시험의 context 오류·수정 후 모의 회귀 (2026-10-07, 이전 단계)

- 사용자가 승인 범위의 관리자 실행 결과를 전달했고 현재 저장된 원본 JSON도 확인했다.
  `work/profile-filter-trial-8d6a7f01bed145a7a97f0e468fe2694d/report.json`, SHA256
  `5a7950146ce84374758146d09f2ab7af4b06c9658d75b09540ae4ab8a84e8c76`.
  관리자/profile 생성/삭제 확인. 첫 filter Add에서 **0x8032002E**로 실패, 추가 영수증 0개.
  owned cleanup true, profile 제거 true/보존 false, 54ms. protected journal 파일 2개 보존.
  이는 제한된 실패 경로의 정상 rollback/정리 자료이지 filter 생성/commit/readback 성공,
  고아 복구, 전체 무잔류나 통신 개인정보 합격이 아니다. 보호 journal 읽기는 실행하지 않았다.
- Microsoft 오류 문서와 SDK 정의상 `FWP_E_CONTEXT_INCOMPATIBLE_WITH_LAYER`다.
  adapter가 built-in ALE context에 nonce 일부를 넣던 것을 0으로 수정했다. reader 역시 0을
  요구하고 GUID/ID/SID/layer/조건/providerData 전체 nonce 검증을 유지한다. 모형에도 해당
  native context 제한을 적용하여 이전 오류를 놓치지 않도록 했다.
  [오류 정의](https://learn.microsoft.com/en-us/windows/win32/fwp/wfp-error-codes),
  [ALE context](https://learn.microsoft.com/en-us/windows/win32/fwp/filter-context-identifiers).
- 마지막 수정/포맷 후 **271개/1.82초**, 실패·오류·skip 0. 네 layer의 zero context+전체 tag,
  동일 길이 tag 변조/keyed inventory 거부, 실제 오류 코드와 rollback/report 계약을 포함했다.
  전체 Ruff·155개 포맷 통과. 새 실제 native 실행/촬영/통신/입력/설치/Git은 하지 않았다.
  `work/wfp-context-fix-final-1a52a7360d4148c7ad38d2473672d9bb.xml`, SHA256
  `20adddf05ab88a6b50e0794de1c6cc681ca1fa50b07fc025e43974c2f66e3939`.
  수정 후 Windows에서 같은 wrapper를 재실행한 새 결과가 필요하다. factory/촬영 차단 유지.


## 제한된 프로필·필터 시험 도구: 모의 합격, 관리자 실행 미완료 (2026-10-07, 이전 단계)

- 사용자가 fresh profile과 그 SID 전용 규칙 4개 생성·정리만 승인했다. 전용 CLI는 기존
  SID/profile/GUID를 입력받지 않고, 승인·관리자·새 출력 조건을 native 작업 전에 확인한다.
  capability 없음, worker 실행 없음. commit 전후 전체 소유 identity를 읽고 삭제/부재를
  확인한 뒤 sublayer·engine·profile 순서로 정리한다. 전역 WFP 옵션/기존 규칙/ACL 변경 없음.
- 모형 시험은 승인 누락/관리자 없음/profile 충돌/crypto 및 native 준비 실패/readback 변조/
  취소·cleanup 중 취소/삭제 실패·재시도/profile 삭제 실패/기존 증거 보존/취소된 launch의
  지연 실행 거부를 검증했다. 실제 profile/WFP/DPAPI DLL을 실행하지 않은 **265개/2.01초**,
  실패·오류·skip 0. 마지막 자동 수정/포맷 후 실행. 전체 Ruff·155개 포맷과 PS 구문 통과.
  `work/profile-filter-trial-saved-59b622385f2c4ea283fdeb09de81e72f.xml`, SHA256
  `d9a678d13f7fc6b0dbb845fe21472ced143fb42123e7afe488ba3cd39d897050`.
- 실제 일반 권한 검사에서 `administrator=false`로 profile/WFP/DPAPI 전 중단했다.
  관리자 요청은 대기만 했으며 native 출력 폴더와 시험 프로세스가 없는 것을 확인했다.
  검증한 대기 실행기 PID 5564만 종료하고 해당 launch ID의 `.cancelled` marker를 저장했다.
  base runtime `-I -S` bootstrap으로 cancelled ID의 실행 거부(종료 2, 출력 폴더 없음)를 확인했다.
  `work/profile-filter-launch-c31ea7b120504aafbc055cbcf375d9e5.json`은 **실행 요청 기록**이고
  profile/filter 시험 결과가 아니다. 실제 관리자 시험 성공/정리 증거는 아직 없다.
- 카메라·추론·통신/입력·Job/ACL·기존 방화벽·전역 옵션·설치·Git·EXE/ZIP 변경 없음.
  GUI factory/촬영 차단 유지. 성공해도 제한된 생성/정리만 증명하고 개인정보 합격으로 쓰지 않는다.
  [승인 범위와 직접 실행 명령](CAMERA-NETWORK-POLICY-DESIGN.md).


## 작업자·정책 연결과 오류 정리 호환성 회귀 (2026-10-07, 이전 단계)

- `CameraWorker.prepare_policy`의 준비/건강 재조회/종료 계약, 기존 자동 실행·격리·세션·
  mock IPC/CLI·offscreen UI를 함께 검증했다. 마지막 Ruff 자동 수정/포맷 뒤 **449개/2.32초**,
  실패·오류·skip 0. 실제 Windows process/Job을 실행하는 11개는 명시 선택 제외했다.
  IPC/CLI는 소스에서 mock임을 확인한 node만 골랐으며 실제 subprocess 시험을 실행하지 않았다.
- 전체 Ruff·Python 153개 포맷 검사 통과. XML의 tests/failures/errors/skipped/time와 해시 확인:
  `work/worker-policy-compatibility-97898cf130764253b520a3f5b4873fa2.xml`, SHA256
  `52bf336c2644ce7e5e6a89cabfe2d842e748054d497286321ed762f2b3da91f1`.
  새 basetemp/cacheprovider 비활성 사용. 이전 캐시·보고서·배포본을 보존했다.
- 카메라 작업자와 비영구 WFP adapter는 모의 API로만 연결했다. profile/lifetime/fresh owner
  검증 → suspended launch → 정책 준비 순서를 확인했다. reader/thread resume/관찰값 발행과
  기존 start() 전환을 허용하지 않으며, 일반 실행의 깨끗한 환경/오류 처리도 회귀했다.
- 필터 소실·worker/token 변경·조회 실패에 대한 종료 우선 처리와 오류 latch, whole Job
  정지/삭제/engine/journal/handle 종료 실패 시 owner 보존·명시 재시도, commit 도중 취소가
  재개/관찰값/활성 worker의 자원 해제로 이어지지 않음을 확인했다. 취소 race에는 Python
  thread만 사용하고 실제 worker/Job/WFP/camera/네트워크는 사용하지 않았다.
- 네 계획 GUID와 native 소유 metadata를 먼저 대조한 뒤 누락 ID binding을 채우는 inventory,
  다른 nonce/SID/sublayer·중복 ID·알려진 ID 변경의 거부, ID 영수증 누락 상태의 정리를
  모의했다. 이것은 **동일 살아 있는 owner의 정리**이며 journal/source 인증이나 새 process의
  고아 복구 권한을 증명하지 않는다. 건강 조회도 BFE 보호 공백이 없다는 증거가 아니다.
- 최초 inventory 변경 회귀는 159개 통과/4개 실패였다. 객체 생성 전 journal/open 실패 처리와
  adapter sublayer 정리의 pending transaction을 retry 전에 abort하는 처리를 보완했다.
  초기 실패 XML은 보존했다: `work/policy-owned-inventory-410389a783b74efb95b1bf26dc448c68.xml`,
  SHA256 `1b154e15f12b09e77021b66bd2ef3feb2304875b61832a1c13353238f7f4b870`.
  수정·취소 시험 보완 후 관련 167개, 위 최종 호환성 449개를 통과했다.
- 실제 Windows 정책/프로필/ACL/Job 변경·DPAPI·촬영·추론·통신·입력·설치·Git 작업 없음.
  EXE/ZIP 재빌드 없음. GUI/CameraSession native 활성화 및 두 gate는 유지한다.
  1377개 전체와 기존 패키지는 이번 변경 전 증거다. 개발 추정 약 92% 유지.


## Windows 어댑터·대기 작업자·보호 기록 집중 회귀 (2026-10-07, 이전 단계)

- 마지막 자동 수정/포맷 후 **312개/1.16초**, 실패·오류·skip 0. 실제 프로세스/Job을
  실행하는 11개는 이름별로 명시 제외했다. 모의 테스트 이름에 real이 있어도 제외하지 않고
  실제 owner 메서드 + native 어댑터 로직 + 메모리 API의 통합 계약을 포함했다.
- 전체 Ruff 검사 및 **152개** Python 포맷 검사 통과. 새 basetemp와 cacheprovider 비활성,
  기존 보고서/실패 기록/캐시 보존. 최종 XML의 tests/failures/errors/skipped/time와 해시 확인:
  `work/native-policy-final-e62cdb1d7f1c4eada48fe068281cfdcf.xml`, SHA256
  `805917962b97bd5d5d086c76be175798370152746d280e4b627dd8ca224f1277`.
- WFP DLL 대신 메모리 ctypes 객체를 주입하고 WinDLL 호출을 금지했다. nonce GUID/SID/
  layer/ID/action/flags/조건/weight 대조, native 실패·메모리 반환·불확실 commit·잔여 객체·
  타 소유 객체 보존·정리 retry를 확인했다. 실제 BFE/필터/권한/통신 차단 증거가 아니다.
- 대기 모드에서 ResumeThread를 부르지 않고 thread owner를 유지하는 모의 검증,
  held-token/loopback/명시 owned Job membership 재검사, primary exit만으로 whole Job
  정지를 주장하지 않는 검증, active count timeout/handle 실패·retry를 포함했다.
  실제 suspended worker·Windows Job 생성/하위 프로세스 종료 시험은 하지 않았다.
- 보호 기록 신규 38개와 어댑터 연결 1개를 포함했다. 임시 파일의 exclusive append/
  flush/fsync·새 reader·범위/단계/ID 불일치·기록 손상/공백/크기/링크·오류 기록 보존을
  확인했다. DPAPI 함수 signature·current-user/UI 금지 flags·추가 digest·메모리 해제는
  주입 API 모형으로만 검증했다. 실제 DPAPI/전원 중단/신뢰 디렉터리/전체 rollback/
  동일 사용자 source 인증/고아 객체 정리 권한의 증거가 아니다.
- 기존 `C:\mingw64\bin\gcc.exe`와 MinGW fwpm 헤더로 `tests/fixtures/wfp_layout.c`를
  `-std=c11 -Wall -Wextra -Werror`로 컴파일하고 실행했다. 구조 크기/offset/SID/action
  **30개 값**이 `tests/fixtures/wfp_layout_x64.json` 및 ctypes와 일치했다.
  SDK 10.0.26100 정의를 별도로 읽었지만 Microsoft SDK 헤더를 사용한 C 빌드는 아니다.
  C 프로그램은 stdio/layout만 사용하고 WFP/Job/촬영/소켓/설정 API를 호출하지 않는다.
  EXE `work/wfp-layout-c4605aa7e83c425abd6888971ee52508.exe`, SHA256
  `b744efa3159169f8ae51abd4eb75a74d092cabb7f1f70072595d3758c3877d00`.
- 실제 시스템 정책/프로필/ACL/촬영/추론/외부 Jev/통신/입력/설치/Git 작업 없음.
  native factory와 촬영 차단 유지, GUI/CameraSession 활성화 연결 없음. 기존 EXE/ZIP은
  재빌드하지 않았고 이번 변경을 포함하지 않는다. 아래 1377개는 이번 기존 모듈 수정 전
  전체 회귀이며 현재 소스 전체 합격으로 재사용하지 않는다. 개발 추정 약 92% 유지.
  [연결 상태와 남은 조건](CAMERA-NETWORK-POLICY-DESIGN.md).


## 카메라 전용 정책 설계의 모의 집중 회귀 (2026-10-04, 이전 단계)

- 사용자 승인 범위는 설계 개발/모의 검증. 실제 Windows 필터·프로필/ACL·기존 Job 정책·
  촬영·추론·외부 Jev·통신·입력·설치·Git 변경 없이 실행했다.
- `camera_network_policy_design.py`의 신규 **72개**와 기존 촬영 차단/세션/격리/UDP 증거
  회귀를 포함한 **164개/0.43초**, 실패·오류·skip 0. 전체 Ruff·145개 Python 포맷 검사 통과.
  최종 포맷 뒤 실행했으며 새 basetemp/cacheprovider 비활성, 이전 보고서와 캐시는 보존했다.
  XML `work/policy-design-regression-f2e8e6c445424bcaa74dff6bffdf5c58.xml`, SHA256
  `dcea434b2409afc0b86750ee89d544322299c4fb419c6ac29f0a7b8860a72702`.
- 부분 준비/불확실 commit/ID·scope 불일치/작업자 변경/stop 미확인/삭제·재조회·abort·close
  실패 시 안전 순서와 owner 보존/retry, dynamic과 nonpersistent 소유자 상실 차이를 모의했다.
  다른 모의 프로필의 필터는 유지하고 SID/ID를 익명 보고서/repr에 노출하지 않았다.
- 어댑터는 in-memory doubles이며 실제 WFP 차단·whole Job 정지·고아 복구·BFE 재시작·
  kernel 보호 공백 없음·실사용/성능/개인정보/출시 합격의 증거가 아니다. 촬영 차단은 유지한다.
- 앱/기존 worker/진단 CLI에서 새 설계 모듈 참조 0개. EXE/ZIP 변경/재빌드 없음.
  아래 1377개는 설계 모듈 추가 **전** 전체 실행이며 이번에는 전체를 반복하지 않았다.
  [설계와 다음 네이티브 조건](CAMERA-NETWORK-POLICY-DESIGN.md). 개발 추정 약 92% 유지.


## 최신 제품 소스 전체 자동 회귀 (2026-10-04, 설계 모듈 추가 전)

- Qt hook·upstream 라이선스 보완·해시/경로 거부 변경을 포함한 전체 **1377개/129.69초,
  실패·오류·skip 0** 통과. 전체 Ruff·127개 Python 포맷 검사 통과.
- 이전 native 이미지 기준 읽기의 샌드박스 제한이 없는 환경에서 한 번 실행했습니다.
  XML `work/final-current-source-5bf24a12c3d446d9b4053799763e93a7.xml`, SHA256
  `97a2bbb1e91aab9a843c82731d83724ec5264083f3104993e594c1023038535c`.
  신규 임시 시험 경로와 비활성 cacheprovider 사용; 기존 보고서/캐시는 보존했습니다.
- 코드·EXE·ZIP 변경/재빌드 없음. 실제 촬영·추론·외부 Jev·입력·설정/ACL/방화벽·
  설치·Git 작업 없음. 최신 패키지/ZIP의 기존 camera-free 증거는 아래에 있습니다.
- source 촬영 차단과 frozen 성능 표본 0·privacy/release=false를 재확인했습니다.
  원래 FPS·지연·정확도·통계·장시간·개인정보·설치·공개 기준은 여전히 미검증입니다.
  ISCC.exe의 PATH/기본 설치 경로 부재도 재확인했으며 새 도구를 설치하지 않았습니다.
- 이 실행 당시 임시 차단 설계 허용 여부는 답변 대기였습니다. 이후 설계/모의 개발만 승인되어
  위 최신 기록에 구분했습니다. 실제 정책 변경/촬영 시험은 여전히 별도 승인이 필요합니다.


## 버전 고정 라이선스 원문·오프라인 보완 검증 (2026-10-04, 이전 단계)

- 공식 upstream PySide 6.11.2 LGPLv3/GPLv3와 FlatBuffers 25.12.19 Apache 2.0 원문 3개를
  인증서 검증 HTTPS로 받아 로컬과 응답의 SHA256 동일함을 확인했습니다.
  파일/원본 URL/해시는 `third_party/licenses/manifest.json`에 보존합니다.
  PowerShell TLS 인증 실패는 다른 검증 클라이언트로 복구했으며 인증서를 우회하지 않았습니다.
- 수집기는 정확한 버전만 오프라인 보완하고 원문의 해시·경로·파일 상태를 먼저 확인합니다.
  다른 버전 재사용, 변조/누락/빈 파일/링크/잘못된 경로/스키마, 실제 등록된 원문 복사 회귀를 포함해
  **74개/13.34초, 실패·오류·skip 0** 통과. 전체 Ruff·127개 포맷 검사 통과.
  XML `work/upstream-license-tests-42955e9bb1e349a0a2c0aeea23312c9d.xml`, SHA256
  `5389d43a818635ac4564f7d46c1083814f828aad4d01ac707c284d551745f92a`.
- 검증된 EXE는 재컴파일하지 않고 새 패키지에 복사해 해시 동일함을 확인했습니다.
  `dist/upstream-licenses-preview-20261004/GazeMouse`. 고지 폴더 71개 파일과 출처 manifest 포함,
  inventory의 MISSING 0, VirtualKeyboard 파일 0. 전체 native 조건의 합격 표시는 아닙니다.
- ZIP `dist/portable/upstream-licenses-preview-20261004/GazeMouse-0.1.0-Windows-Preview.zip`,
  300934132 bytes, SHA256 `ac8ec70855cffefa61465abde9093d04381b6290cd901bd50c06bff7edf78765`.
  체크섬 일치, 원본/새 추출본의 5개 camera-free 점검 exit 0.
  보고서 `work/package-check-9c774aba1cd140dc9d3fcfc2099e7d9b`,
  `work/package-check-5599a9d45a424a57aa6ef7e9724741b7`.
- 공개 라이선스 요청만 사용했습니다. 실제 촬영/추론/Jev/마우스/개인정보 통신/설치/정책 변경/
  Git 명령 없음. 카메라 개인정보 차단 유지, 원래 실사용 기준 미검증, 개발 추정 약 92%.
  아래 전체 1354개 결과는 이번 수집기 변경 이전의 실행입니다.


## 배포 고지 수집·Qt 플러그인 제외 검증 (2026-10-04, 이전 단계)

- 이름 접두사가 있는 Dragon4 고지와 wheel metadata 밖 폰트/native 고지를 보존하도록
  수집기를 수정했습니다. 기존 고지 경로는 유지하고 경로 이동/절대 경로·비문서·Qt
  상업용 참조는 제외합니다. Qt GUI hook은 표준 의존성/플랫폼 플러그인을 유지하면서
  앱에서 쓰지 않는 가상 키보드 플러그인만 제외합니다.
- 전체 Ruff·127개 포맷 검사와 집중 회귀 **59개/13.00초, 실패·오류·skip 0** 통과.
  Windows rooted/drive-relative 경로의 파일 조회 전 거부를 포함합니다.
  XML `work/license-packaging-final-97413bc1b63a4a84a183e7eac0a69f4f.xml`, SHA256
  `58c7d9f02952c7621849ac4cb8a08871a20204b702cc690b116effd3258e1a17`.
  첫 58개 실행 보고서도 보존했습니다. 마지막 경로 거부 보완 뒤 실제 설치 metadata로
  고지를 새 작업 폴더에 생성해 포함된 고지 62개와 동일 SHA256임을 확인했습니다.
- `dist/license-review-preview-20261004/GazeMouse` 빌드 exit 0. 저장된 파일과 ZIP 항목을
  확인해 VirtualKeyboard 제외·Dragon4/DEJAVU/STIX 고지 포함을 확인했습니다.
- ZIP `dist/portable/license-review-preview-20261004/GazeMouse-0.1.0-Windows-Preview.zip`,
  300838106 bytes, SHA256 `7c2e7636f08fc8f30aaacdf894cbd8ead9cc9d1db894f06be96b54abfea44429`.
  저장 체크섬 일치 및 새 추출본의 5개 camera-free 점검 exit 0.
  패키지 보고서 `work/package-check-181bca62042b469485e79d7a92b7b680`,
  추출본 보고서 `work/package-check-51c10f6d52504d27a17e702607e02520`.
- 촬영 차단 유지, 실제 영상/추론/외부 통신/입력/시스템 정책/설치/Git 작업 없음.
  Qt와 간접 native 재배포 조건 완료의 증거가 아닙니다. 이전 1354개 전체 결과는 아래
  시점의 실행이며 이번 변경 뒤 전체 회귀를 반복한 것으로 표시하지 않습니다.


## 최종 자동 회귀·EXE·ZIP 추출본 점검 (2026-10-04, 이전 단계)

- 사용자 승인 후 전체 Ruff 검사·Python 126개 포맷 검사 통과. 집중 회귀 **164개/29.01초** 통과.
- 첫 전체는 1351개 통과/3개 실패(137.28초): 이미지 기준 파일의 상위 사용자 폴더에 대한
  읽기 전용 핸들 접근이 샌드박스에서 native status 5로 거부됐습니다. 코드·ACL 변경 없이
  해당 3개를 샌드박스 밖에서 실행해 3개/0.25초 통과, 같은 환경의 최종 전체도
  **1354개/135.56초, 실패·오류·skip 0** 통과했습니다. 초기 실패 결과도 보존했습니다.
- 집중: `work/final-focused-8cc4c6d9883a47e79b7e8acdd52a66aa.xml`.
  첫 전체: `work/final-full-92d4cb29d06d407da7290deb7aaec12b.xml`.
  3개 재확인: `work/final-native-image-c7a9768601b9409787e82fb7eba99448.xml`.
  최종 전체: `work/final-full-native-15959e2791ec40e8893103d28b8208b8.xml`, SHA256
  `324f83e901c8a2fad3a79685c00779e1a1285da0fd89ec0ca974d2e269c2310d`.
- 저장된 EXE와 ZIP 새 추출본에서 필수 파일·모델·라이선스·사용 안내, smoke/target smoke,
  빈 성능 보고서, UIA offscreen 빈 조회·Jev MockTransport self-test, 촬영 차단 작업자의
  준비/종료·pipe 정리가 통과했습니다. 각 verifier exit 0.
  `work/package-check-4e77245cd30c4eb49ad507f05025b2d6`,
  `work/package-check-5189976714c045849ae5be3798932d38`.
  추출 시험 폴더 `work/portable-final-8c7dfb5bb87c48a38cfcc34985819cf6`.
- source/app/ZIP 변경·재빌드 없음. 실제 카메라·추론·외부 통신·실제 입력·설치·시스템
  설정/ACL/방화벽·Git 변경 없음. pytest 캐시는 보존하고 후속 실행의 캐시만 비활성화했습니다.
- 이 결과는 실사용 영상 속도·지연·정확도·10분 읽기·외부 통신 개인정보 기준의 증거가
  아닙니다. 실제 성능 표본 0, release_acceptance_verified/network_privacy_verified=false.
  촬영 차단 유지, 개발 추정 약 92%, 설치/제거·실사용·정식 공개 검증은 남았습니다.


## 최신 소스 EXE·문서 포함 ZIP 생성, 실행 테스트 보류 (2026-10-04, 이전 단계)

- 배포 문서 검사 변경을 포함한 메인/카메라 EXE 빌드 exit 0:
  `dist/distribution-docs-preview-20261004/GazeMouse`.
  작업 폴더 `work/application-build-02004c25c31d4bbba513c5de31e29632`.
- main SHA256 `e37f63e5e897245e70b107d4e70d4ff8e2c02eb0e7fcb472078424e168ea3494`.
  worker SHA256 `0503c5f6f39f71fa1e78ca445ccefd348c0cb0fbfffbb88d97dd4e02732ec45f`.
- LICENSE·USER-GUIDE.md의 소스/포함 파일 해시는 각각 동일했습니다.
  패키징의 필수 파일·모델 해시·개인 파일/링크 제외 검사를 수행했고 ZIP 생성 exit 0.
  `dist/portable/distribution-docs-preview-20261004/GazeMouse-0.1.0-Windows-Preview.zip`,
  308764188 bytes, SHA256 `09135d70ddc448f2a40af35e93255169ed0b3acb4fdda98f73b68d78d980c8dc`.
  실제 ZIP 해시와 체크섬 동일; LICENSE·사용 안내·제3자 고지 항목의 포함을 읽기 전용 확인.
- 컴파일/파일 포함/해시 확인은 회귀·EXE 동작·설치·실사용 기준의 증거가 아닙니다.
  pytest·앱 실행·촬영·추론·Jev·실제 입력·설치·설정 변경·Git/게시 작업은 하지 않았습니다.
  최종 자동 회귀 재개 질문의 답변 전에는 실행 테스트를 하지 않습니다. 개발 추정 약 92% 유지.


## 배포 필수 고지·안내 검사 강화, 회귀 보류 (2026-10-04, 이전 단계)

- ZIP/격리 준비의 소스 검사 및 Windows 패키지 검사에 LICENSE·USER-GUIDE.md를 필수로
  추가했습니다. 프로젝트 라이선스·사용 안내·제3자 고지가 빈 파일이어도 거부합니다.
- 검사 실패는 ZIP 출력 디렉터리/체크섬 생성 전 또는 앱 smoke/self-test 실행 전 발생합니다.
  기존 모델 해시·비밀 자료/링크 제외는 유지합니다. 존재 검사는 법적 준수의 전체 판단이 아닙니다.
- 누락·빈 문서의 회귀 테스트 정의를 갱신했습니다. Python Ruff 검사·형식 정리와
  `verify-build.ps1`의 PowerShell Parser 구문 검사만 수행했으며 테스트는 실행하지 않았습니다.
- 최종 자동 회귀 전환 여부를 사용자에게 질문했습니다. 답변 전에는 추가 회귀·실제 패키지
  검사·앱 실행·카메라·MediaPipe 추론·Jev·실제 입력·설치·설정 변경을 시작하지 않습니다.
- 재빌드/재압축은 하지 않았습니다. 직전 MIT 프리뷰는 문서를 포함하지만 소스의 이번 검사
  변경은 포함하지 않으므로 최종 회귀 후 새 빌드가 필요합니다. 개발 추정 약 92%, 실사용 미완료.


## 사용자 클릭 정책·MIT 반영, 정적 검사·패키징 (2026-10-04, 이전 단계)

- 사용자 요청에 따라 모든 스냅 대상의 강제 두 번째 확인을 제거했습니다. 사용자의
  좌/우클릭 제스처로 요청하고 새 UIA 조회·창/시선/추적·대상 동일성 확인 후 실행합니다.
  Jev 추천의 자동 클릭은 금지하며 오래되거나 변경된 대상의 요청은 취소합니다.
- 표준 MIT `LICENSE`의 저작권자는 `2026 yookh114`입니다. 소스 메타데이터·빌드의
  LICENSE 포함 경로·사용/배포 안내를 반영했고 비상업 조건은 추가하지 않았습니다.
- 관련 테스트 정의는 갱신했으나 실행하지 않았습니다. 변경 Python 9개 Ruff 검사 통과,
  형식 정리 시 변경 없음. pytest·앱/카메라/추론/Jev/실제 입력 시험은 사용자 지시대로 보류.
- 클릭 동작을 반영한 `dist/manual-click-preview-20261004/GazeMouse` 메인/카메라 EXE
  빌드 exit 0. 이후 LICENSE·빌드 메타데이터를 갱신하고 패키지에 동일 LICENSE를 포함했습니다.
- 소스/패키지 LICENSE SHA256 동일:
  `3d3d4f11b4048264392549684f55ab17eff9c07bbd3796e5b55ca07655087de9`.
  소스/패키지 사용 안내 SHA256도 동일:
  `777d0f15fb3793eb2720b08b73a89bb37522c14174a748068304c479109ac496`.
- 최종 ZIP 생성 exit 0, 308768685 bytes, 실제 SHA256과 인접 체크섬 동일:
  `9c9a7a4780989a15c2444749994212a886181bd9e69a6dfd0504fd717f27e375`.
  `dist/portable/manual-click-mit-yookh114-20261004/GazeMouse-0.1.0-Windows-Preview.zip`.
- 컴파일·정적 검사·압축 생성은 클릭 정확도·동작·원래 성능·개인정보 기준의 증거가 아닙니다.
  촬영 차단 유지, 실사용/최종 회귀/설치/공개 미확인, 개발 추정 약 92%. 기존 파일은 보존했습니다.
  아래의 2회 확인과 라이선스 선택 대기는 이전 시점 기록이며 현재 정책이 아닙니다.


## 도구막대 응시·복합 UI 상태 구현, 프리뷰 저장 (2026-10-04, 이전 단계)

- 유효한 열린 눈·제스처/입 벌리기/입력 잠금 없음 조건에서만 도구막대 응시를 누적.
- 미완료 타이머 취소와 실행한 버튼의 latch를 분리. 같은 버튼의 재실행은 실제 시선 이탈
  이후에만 허용하며 정지/추적 상실/관찰 간격·역행에도 이전 버튼을 재활성화하지 않음.
- Toggle+SelectionItem 컨트롤은 선택 bool과 체크 enum을 각각 보존하고 잘못된 선택 bool 거부.
- Python 3개 형식 정리(변경 없음). 사용자 지시대로 추가 행동/회귀/실사용 테스트는 하지 않음.
- `dist/implementation-checkpoint-20261004/GazeMouse` 메인/카메라 EXE 빌드 exit 0.
  최신 사용 안내도 포함하며 소스/포함 안내 SHA256 동일. 기존 배포본은 보존함.
- ZIP 생성 exit 0, 308767675 bytes, SHA256
  `c52dc7beec2d677d03234377d7b48143b112de175b35ae0779be72d140cd9355`.
  `dist/portable/implementation-checkpoint-20261004/GazeMouse-0.1.0-Windows-Preview.zip`.
  컴파일/압축 생성은 동작 합격이나 원래 성능·개인정보 기준의 증거가 아님.
- 개인정보 gate/목표 미완료/개발 추정 92% 유지. 클릭 확인 정책과 공개 라이선스 선택 대기.


## 클릭 동작 확인·근처 UI 후보 탐색 구현, 테스트 보류 (2026-10-04, 이전 단계)

- 좌/우클릭이 다른 동작의 두 번째 확인으로 이어지지 않도록 같은 UI 스냅샷·동작에 묶음.
  2인자 confirmation API는 기존 좌클릭 기본값 유지, 화면 안내에는 좌/우 및 해당 윙크 표시.
- 기존 점 조회에 가까운 컨테이너 자식과 활성 HWND 시작점을 추가. 추가 자식 검사 96개/
  깊이 6, 140px 기하 범위, 최종 최대 8개 후보의 이름/상태만 읽음. 문서·입력값 조회 없음.
- 탐색 100ms/전체 150ms는 Python 마감시간이며 native UIA 호출의 hard limit가 아님.
  기존 1초 작업자 감시와 확대 대체·촬영 차단·Jev 전송 허용 목록·2회 확인 보호를 유지함.
- 소스 형식 정리만 완료. UIA 실동작·확인 회귀·smoke/self-test·카메라·통신·실제 입력·
  pytest 검증 없음. 실제 권한·설정·방화벽·기존 ACL/프로필·Git 작업 없음.
- 새 `dist/selection-finalization-20261004/GazeMouse` 메인/카메라 EXE 빌드 exit 0.
  ZIP 생성 exit 0, 308763277 bytes, SHA256
  `21991e910578293c3b42e1e9bb2a76b02b4c5f5892f14814d9e267aa3454a3a8`.
  `dist/portable/selection-finalization-20261004/GazeMouse-0.1.0-Windows-Preview.zip`.
  원본/포함 사용 안내 SHA256 동일. 실행/동작 합격은 아니며 기존 산출물을 보존함.
  직전 프리뷰에는 이번 변경이 포함되지 않음. 확인 정책/라이선스 선택과 실사용 합격 대기.


## 제품 후보 상태·응시 시간·사용 안내 구현, 테스트 보류 (2026-10-04, 이전 단계)

- UIA의 선택/체크 상태를 읽기 전용 수집하고 켜짐/꺼짐/중간 상태를 보존했습니다.
- 후보 안의 응시 시간을 로컬 누적하며 눈감음·추적/표본 상실·정지·창 변경에서 초기화합니다.
- 응시 시간 증가는 추천/클릭 재확인 대상의 변경으로 취급하지 않습니다. UI 식별자·경계·
  이름·역할·상태 변경은 이전 응답/확인을 무효화하는 기준에 포함합니다.
- Jev payload 허용 목록·동작 확인 횟수·임계값은 변경하지 않았습니다. 새 상태·응시 시간을
  전송하거나 입력란 값/영상/얼굴 특징을 수집하지 않습니다.
- README 첫 화면과 오프라인 `USER-GUIDE.md`를 정리해 새 배포 폴더에 포함하도록 구현.
- 변경 Python 파일 7개 형식 정리(2개 변경/5개 그대로). 추가 테스트는 실행하지 않았으며
  변경의 자동 회귀·UIA 실동작·실사용 합격은 미확인입니다. 기존 촬영 차단은 유지합니다.
- 새 빌드 `dist/product-preview-20261004/GazeMouse`의 메인/카메라 EXE 및 ZIP 생성 exit 0.
  `dist/portable/product-preview-20261004/GazeMouse-0.1.0-Windows-Preview.zip`, 308764871 bytes,
  SHA256 `f152ca7121d4dc15c4e5cdd8ca671f32921916270fda163cac74606a96f25857`.
  원본/포함 사용 안내의 SHA256 동일. 기존 산출물은 보존했습니다. 실행/동작 합격 아님.
  소스 구현/프리뷰 저장 이후 다음 단계는 최종 통합 검증이며 촬영·추론·입력은 별도 승인 범위.


## 제품 실행 경로 구현·컴파일, 추가 테스트 보류 (2026-10-04, 이전 단계)

- 일반 추적에 MSMF 우선/유효 프레임 확인 뒤 선택/프레임 없는 백엔드 해제와 DSHOW
  전환을 구현했습니다. 취소 후 프레임·callback 제출을 막고 잘못된 pose를 추적 상실로 처리.
- 카메라 stdin close 실패에도 소유 프로세스·Job 정리를 시도하고 오류를 전달하도록 수정.
- 기존 출력을 보존하는 별도 빌드 경로와 해당 패키지를 설치 정의에 전달하는 옵션을 추가.
  사용자 지시에 따라 **pytest/native probe/smoke/self-test/실제 촬영·입력 시험은 실행하지 않음**.
- 메인/카메라 EXE 컴파일과 프리뷰 ZIP 생성 exit 0. 컴파일 성공은 runtime 동작 합격이 아님.
  패키징 내부의 기존 필수 파일·모델·개인 파일 제외 검사는 유지했습니다.
  `dist/application-finalization-6cd5f8ea7bec4c218364ea06ccad1512/GazeMouse`.
  ZIP SHA256 `5770e80a23655f404ba2837b5b9edb265c59c99fdd53aedc8f851b7b811c453e`.
- Python 변경 파일 3개의 형식 정리 시 변경 없음. 이후 build 스크립트의 절대 모델 경로와
  preflight 순서를 수정했으며 lint/회귀 확인을 실시한 것으로 표시하지 않습니다.
- 기존 main/worker 해시는 동일. 실제 설정/방화벽/기존 ACL·프로필 변경/새 설치/Git 작업 없음.
  카메라 개인정보 차단 유지, 전체 목표 active/미완료, 개발 추정 약 92%.
  원래 성능·정확도·오래된 응답 클릭·10분 읽기와 실제 통신 기준은 검증 대기입니다.
  [구현 우선 작업](COMPLETION.md), [최종 배포 안내](RELEASE.md).


## 로컬 통신 상대의 읽기 전용 token 검사 (2026-10-03, 이전 단계)

- `windows_peer_identity.py`의 TokenPinnedProcess를 숫자-only IPC probe 양쪽에 적용.
  기존 OS peer PID/known handle/생존·생성 시각 검증에 사용자 SID/logon SID/session/
  정확한 integrity·승격·활성 관리자 group/primary token·비AppContainer 조건을 추가했습니다.
  매 peer PID 검증마다 자기 token을 초기 baseline과 재대조하고 peer 조회 전후에도
  process pin을 재확인합니다. 조회 중 종료·자기 token 변경도 거부합니다.
- PROBE 정책은 같은 사용자/logon/session/정확한 권한 상태 + medium 이상. 실제 복구용
  ELEVATED_RECOVERY는 elevated/high 이상/enabled non-deny-only Administrators를 추가로
  요구하지만 실제 관리자로 실행/승격/WFP engine 연결은 하지 않았습니다.
- TOKEN_QUERY만 사용, 변경/impersonation/승격/Job·ACL 변경 없음. buffer/SID pointer·경계/
  count/authority·attributes를 검증하며 token query/정리 실패를 성공으로 숨기지 않습니다.
  CloseHandle 실패 owner는 별도 보존 후 명시적 retry로만 정리합니다. identity repr/보고서에
  사용자·logon·session·integrity·원문 오류는 저장하지 않습니다.
- 실제 TokenElevation zero-size query가 ERROR_BAD_LENGTH(24)를 반환한 것을 확인했습니다.
  고정 DWORD class는 고정 크기 직접 조회로 처리하며, 이 계약은 모의 API도 보호합니다.
  공통 ProcessPin의 DuplicateHandle 제출 중 중단 시 부분 반환 handle 정리도 보완했습니다.
- 실제 self/동일 프로세스 pipe/별도 owned 프로세스의 PROBE 조회·메시지 왕복과 잘못된
  예상 PID 거부 확인. 다른 계정·세션·낮은 권한·AppContainer/관리자 정책의 성공·거부는
  모의 시험이며 실제 그런 token/사용자를 생성하거나 승격한 것은 아닙니다.
- 최종 보고서 `work/local-ipc-peer-token-final-04f8bd1647b44e6fb4e35ff16049c14e.json`, 198ms,
  SHA256 `4efe1416f081944c870136ee6f5697cbc4e2fa74dcc7d0a467824ee41e126210`.
  PROBE peer_token_policy/message_exchange/unexpected_peer_rejected/cleanup/passed=true,
  source authentication/independent lifetime/network privacy/recovery ready=false.
  198ms는 두 숫자 IPC 세션 시간이며 원래 영상/선택 성능 측정 아님. 최초 226ms도 보존.
- 최종 집중 **234개/2.59초**, ruff/122개 Python 포맷 검사 통과:
  `work/pytest-peer-token-final-targeted-1159f837d6954a5ba9f90424db57b414`,
  `work/peer-token-final-targeted-1159f837d6954a5ba9f90424db57b414.xml`,
  XML SHA256 `089b206d617b063ff5ee2499c979d50ff36025ef94d2275e13f6d408c8c1d673`.
- 최종 전체 **1272개/118.67초**, 실패/오류/skip 0:
  `work/pytest-peer-token-full-023fc47c453f421786353e001cd7f559`,
  `work/peer-token-full-023fc47c453f421786353e001cd7f559.xml`,
  XML SHA256 `5218d88848d572ded1c1bfe1768f6dcc5d514d216c697561228fd1eccffafbfa`.
  종료 후 ruff/122개 포맷 재검사 통과. 이후 Python 변경 없음.
  첫 전체 1271개/125.72초도 보존하고 부분 process handle capture 회귀 추가 후 재검증했습니다.
- EXE/worker/ZIP 해시 동일, 재빌드 없음. 실제 Windows 설정/WFP engine/촬영·추론/Jev/
  외부 통신 probe/입력/방화벽·Job 정책·탈출/기존 ACL·프로필/설치·승격/Git/새 에이전트 없음.
  전체 목표 active/미완료, 개발 추정 92%. 코드/런타임 신뢰·독립 수명·실제 WFP 복구와
  원래 개인정보/실사용/성능/안전성/Release 검증이 남고 기존 gate를 유지합니다.


## 로컬 복구 통신 동시 I/O·준비 응답 실패 복구 (2026-10-03, 이전 단계)

- `recovery_pipe_io.py`는 이미 peer pin 확인한 pipe를 소유하고 비상속·제한된 권한의
  read/write handle 복사본을 사용합니다. 각 operation의 buffer/event/OVERLAPPED 소유권과
  취소 완료를 분리했습니다. 다른 thread의 close가 사용 중인 buffer를 해제하지 않음.
  일부 정리 실패에도 모든 owned handle 정리를 시도하고 실패 owner는 재정리까지 보존.
- native message 한 개에 ASCII 한 줄/512바이트 제한. 개행/제어 문자/비ASCII/길이 초과를
  잘라서 성공으로 취급하지 않음. EOF와 오류는 기존 reader의 복구 경로로 전달합니다.
- 기존 `wfp_guard.serve`에서 준비 응답 write/flush 실패 시 복구가 생략될 수 있는 예외
  경로를 수정했습니다. 원래 값 확인 이후 finally에서 두 복구 시도·재조회를 수행합니다.
  snapshot 불일치/Job 거부/ready 전 변경 금지·실제 설정 변경 차단은 유지했습니다.
- 숫자 모형으로 실제 로컬 pipe의 기존 serve를 실행해 release/EOF/잘못된 명령·비ASCII/
  읽기 기한·프로토콜 기한/한 복구 실패/ready write·flush 실패를 확인했습니다.
  실제 native read 제출이 ERROR_IO_PENDING(997)인 상태에서 다른 handle의 write가
  완료되고 close로 read 취소·operation 정리가 되는 것도 확인했습니다.
  새 시험은 WFP 엔진을 금지하며 thread 결과를 실제 독립 복구 프로세스 합격으로 세지 않음.
- 기초 별도 프로세스 메시지/잘못된 peer 거부 회귀 보고서:
  `work/local-ipc-duplex-regression-5dba8ba4581a463d83678f4e6ea367d9.json`, 212ms,
  SHA256 `fc63e79ca240c787929d0970cc27d3004f2fc8764e7431b1768c8a242d0a4549`.
  message_exchange/unexpected_peer_rejected/cleanup/passed=true, source authentication/
  independent lifetime/network privacy/recovery ready=false. Jev/시선 선택 시간 측정 아님.
- 최종 집중 **186개/2.43초**, ruff/120개 Python 포맷 검사 통과:
  `work/pytest-duplex-final-targeted-81d0b18950c84f74b4797d7dd55eab05`,
  `work/duplex-final-targeted-81d0b18950c84f74b4797d7dd55eab05.xml`.
  XML SHA256 `4485a18d2e885427708c3584a0811a910a0ae471210848f4a5138bfbc875656c`.
- 최종 전체 **1224개/117.75초**, 실패/오류/skip 0:
  `work/pytest-duplex-full-5d7841c7f17a47d293128bfd0c71b6a5`,
  `work/duplex-full-5d7841c7f17a47d293128bfd0c71b6a5.xml`.
  XML SHA256 `c44c76678527b4c1631d01cd397d1fca2755552d61b63510ff6de92741d86c30`.
  이후 ruff/120개 포맷 재검사 통과, Python 변경 없음. 최초 전체 1224개/118.07초도 보존.
- 기존 main/worker/ZIP 해시 동일, 재빌드·교체 없음. 실제 WFP 엔진/설정 변경·Job 변경/
  탈출·방화벽·기존 ACL·촬영·추론·Jev·외부 통신 probe·실제 입력·설치·승격·Git/
  새 에이전트 작업 없음. 기존 사용자 보고서와 이전 검증 증거도 보존했습니다.
- 전체 목표 **진행 중/미완료**, 개발 추정 **92% 유지**. 상대 코드·권한 인증/실제 복구
  프로세스의 독립 수명·WFP 복구 및 원래 개인정보·실사용·성능·안전성·배포 검증이 남음.
  현재 성공으로 settings 변경·촬영 gate를 해제하지 않습니다.


## 설정 변경 없는 로컬 IPC 구현·native 검증 (2026-10-03, 이전 단계)

- 승인 범위는 기초 로컬 연결/숫자-only owned 시험입니다. source 진단 모듈·probe만
  추가했고 기존 앱/RecoveryGuard/TemporaryEventCollection 실행 경로는 변경하지 않음.
- 새 pipe의 현재 logon SID DACL/최소 client 요청 권한/identification SQOS/비상속,
  remote 거부·최초 instance·최대 1개·고정 로컬 경로·512바이트 계약을 검증했습니다.
  OS peer PID와 owned query/synchronize process pin의 PID/생성 시각/생존 대조 사용.
  process pin은 소스 인증/독립성/관리자 설정 변경의 합격 표시가 아닙니다.
- immediate/pending/먼저 연결한 client/기한·실패한 wait/완료 실패/잘못된 길이/
  연결 끊김/미완료 취소/중단된 submission/close 실패/잘못된 peer를 모의 시험.
  취소 완료 전 buffer/event 해제 금지 및 실패한 owner 보존·재정리 계약 확인.
  보고서에 원문 endpoint/PID/SID/경로/payload/오류 저장 없음, timeout도 고정 실패 처리.
- 실제 같은 프로세스의 양방향 숫자 메시지·중복 instance 거부·connect/read 기한 취소·
  disconnect 감지, 별도 owned 프로세스 왕복·잘못된 예상 client 거부 통과.
  다른 사용자/권한 수준/원격 클라이언트 공격과 실제 감시 Job 독립성은 미검증입니다.
- 최종 실제 보고서:
  `work/local-ipc-probe-final-2ed25e2679fe431d8138969da3b6ef99.json`, 204ms,
  SHA256 `6847c185dffc6f8998ad34acab60922bd7eb21cc48da4731e9fb8849ed6a374a`.
  메시지 왕복/예상치 않은 peer 거부/정리/passed=true, source authentication/
  independent lifetime/network privacy/recovery ready=false. 원래 영상·Jev 성능 측정 아님.
- 최종 집중 **226개/3.09초**, 전체 **1171개/125.87초** 통과:
  `work/pytest-local-pipe-final-targeted-0ec9b5ba53dd47fcbd6cc033ca65cd7f`,
  `work/pytest-local-pipe-full-19f2be3becd247e68b572f96f3315e0c`.
  ruff/119개 Python 포맷 통과. 이후 Python 변경 없음.
- 실제 Analysis TOC에 새 source 진단 모듈 없음, main/worker/ZIP 해시 동일·재빌드 없음.
  Windows 설정/기존 Job 정책·탈출/방화벽/기존 ACL/촬영/추론/Jev/외부 통신/입력/Git/
  새 에이전트 없음. 전체 목표 미완료/개발 추정 92%, 기존 촬영/개인정보 gate 유지.
- [남은 경계와 다음 단계](RECOVERY-OWNER-DESIGN.md): 단일 operation 통신 기반을
  기존 serve의 동시 reader/output에 바로 사용하지 않음. 감시용 I/O 소유권/기한·실패 전달,
  코드/권한 인증과 실제 독립 수명·복구 시험은 미구현/미검증입니다.


## 별도 복구 감시 연결 설계·모의 검증 (2026-10-03, 이전 단계)

- 사용자 실제 wrapper 실행 보고서의 조회 성공/123ms를 파일로 확인했습니다.
  `work/job-lifetime-readonly-1753994efb6144819f5ba7284c876457.json`,
  SHA256 `ac52cc8bb216870b68fee4c146d2900cec328400bd218b7ea76b4ce95829f06a`.
  부모·자식 in_job=true/immediate flags=0x1800/kill_on_job_close=false,
  두 breakaway 비트=true. 원본 보존, Codex 0x2800와 구분. 독립 수명 합격은 아님.
- [설계](RECOVERY-OWNER-DESIGN.md)는 먼저 시작한 단일 세션 감시에 진단이 연결하는
  방향입니다. 기존 Job 거부/ready 전 변경 금지/journal/EOF·고정 기한 복구 계약 유지.
  새 production 서비스·CLI/native IPC를 구현하거나 기존 앱 경로에 연결하지 않았습니다.
- 새 14개 모의 회귀는 thread/queue/숫자 설정/임시 journal로 기존 serve/collection을 실행:
  정상 release/EOF/잘못된 명령/기한 복구, 두 복구 시도와 실패 노출, 본문 예외 보존,
  감시 없음/만료/snapshot 거부 시 변경·성공 차단, Job 소속/조회 실패 시 엔진 전 거부.
  새 시험에서 실제 WinDLL/프로세스 시작을 금지하며 독립성 표시는 false 유지.
- 최종 집중 **167개/2.46초**, 전체 **1113개/125.50초** 통과:
  `work/pytest-external-owner-final-targeted-c6d1e8feaef34a02a0ddabaef3bc0509`,
  `work/pytest-external-owner-full-49ba8c690a734c32969fe6ff213757a6`.
  ruff/114개 Python 포맷 검사 통과. 이후 Python 변경 없음.
  최초 집중의 기존 cache 경고 후 최종 pytest는 cache plugin 없이 실행;
  기존 cache의 ACL/파일을 바꾸거나 삭제하지 않았습니다.
- native pipe ACL/상호 인증/상대 신뢰/실제 독립 프로세스·수명/실제 Windows 복구는
  미구현·미검증입니다. thread 결과나 한 번의 in_job=false로 해당 항목을 합격 처리하지 않음.
  다음 설정 변경 없는 로컬 IPC 시험도 이번 설계·모의 시험 동의와 별도로 구분합니다.
- 기존 산출물 세 해시와 사용자 보고서 해시 동일, 재빌드 없음. Windows 설정/기존 Job
  정책·탈출/방화벽/기존 ACL/촬영/추론/Jev/실제 입력/Git/새 에이전트 변경 없음.
  전체 목표 미완료/개발 추정 92%, 원래 개인정보·성능·안전성·배포 조건 유지.


## Job 진단 PowerShell 인자 전달 오류 수정 (2026-10-03, 이전 단계)

- 실제 wrapper의 double-quoted run name이 Windows PowerShell 5.1/PowerShell 7 Legacy
  native 호출에서 제거되는 오류를 재현했습니다. 수정 전 회귀 **4개 실패/3개 통과**.
  Job 조회 전 NameError였으며 사용자에게 표시된 보고서 파일은 존재하지 않았습니다.
- run name을 별도 argv로 전달하도록 수정하고, 보고서 존재 확인 뒤에만 Report 출력.
  기존 명령/기본 런타임/고정 경로/isolated 실행/Job 안전 거부 조건은 유지했습니다.
- 새 7개 회귀는 실제 wrapper의 native 전달식을 5.1/7 기본/7 Legacy에서 순수 fixture로
  실행해 이름·argv·한글/공백/작은따옴표 경로·isolated/no_site를 검증합니다.
  보고서 존재/부재와 실패 안내·증거 보존도 5.1/7에서 확인합니다.
- 도구 환경의 5.1 `.ps1` 실행은 정책에 막혔고 정책 변경·우회를 하지 않았습니다.
  실제 전달식/안내식의 일반 명령 호출 검증이며, 전체 wrapper 파일 실행은 Codex 7에서만
  확인했습니다. 사용자 외부 5.1 전체 실행과 해당 환경의 Job 제한값은 아직 미검증입니다.
- 최종 집중 **220개/6.93초**, 전체 **1099개/123.33초** 통과:
  `work/pytest-powershell-full-53705832ec6c4ac99d14835dedcbe04d`.
  ruff/114개 Python 파일 포맷 및 PS Parser 검사 통과. 이후 Python 소스 변경 없음.
- Codex 7 실제 wrapper 보고서:
  `work/job-lifetime-readonly-93cc549e43ba413a873da46788efae19.json`, 129ms,
  SHA256 `bf70dfa7ccafefcd336eca9e5388634b7481851c9393cd94726558a32c66af0b`.
  부모·자식 조회 성공/in_job=true/immediate limit_flags=0x2800,
  kill_on_job_close=true/breakaway_ok=true/silent_breakaway_ok=false, 종료·파이프 정리 확인.
  동일 제한 비트는 같은 Job 증거가 아니며 독립 수명/통신 개인정보는 false 유지.
- WFP 엔진/설정·정책 쓰기/Job 탈출/촬영/MediaPipe 추론/Jev/실제 입력/Git/새 에이전트
  없음. 기존 EXE/worker/ZIP 해시 동일, 재빌드 없음. 전체 목표 미완료/개발 추정 92%.
  [다음 사용자 단계](RECOVERY-CHECK.md)의 수정된 동일 명령으로 새 결과가 필요합니다.


## 승인한 Job 상세 진단 추가 (2026-10-03, 이전 단계)

- 새 사용자 venv 부모(102ms)/기본 Python 부모(101ms) 보고서는 모두 초기 조회 성공 후
  job_bound/준비 실패였고 원본·해시를 보존했습니다. 가상환경 단독 원인 가설로는 설명되지 않음.
- 새 진단은 현재 부모·같은 런타임 경로 자식의 Job 소속과 immediate 제한 비트만 조회합니다.
  기존 ABI 재사용, GetCurrentProcess/IsProcessInJob/QueryInformationJobObject 읽기만 사용.
  WFP 모듈 import/엔진/복구 요청 없음, 기존 Job 거부 조건·ready/복구 프로토콜 유지.
- 정상/Job 없음/모든 관련 비트 조합/조회 실패/구조체 크기 오류, unsigned DWORD·bool 분리,
  일관되지 않은 상태·비트/추가 데이터/잘못된·큰 응답/원문 오류 미기록을 검증했습니다.
  조회 완료 후에도 일반 guard가 Job 소속을 거부하며 확대·촬영 gate를 해제하지 않습니다.
- helper의 시작·조회·exit·타임아웃 실패, 보호된 기존/연결 경로 보고서, 새 보고서/종료 코드
  계약 검증. 실제 잠든 조회 자식의 timeout 종료·파이프 정리도 확인(소유 자식만 사용).
- 최종 집중 **228개/3.37초**, 전체 **1092개/116.44초** 통과:
  `work/pytest-job-details-full-ad6cfce473434c08998b22d4a9c8b936`.
  ruff/113개 Python 파일 포맷 검사 및 새 PS wrapper Parser 검사 통과. 이후 Python 변경 없음.
- Codex 안 PS wrapper 실제 실행은 113ms에 조회 완료/자식 종료·파이프 정리 확인:
  `work/job-lifetime-readonly-6a56495f525142f0bd6e0cec75759c6f.json`.
  부모/자식 모두 in_job=true, limit_flags=10240(0x2800), kill_on_job_close=true,
  breakaway_ok=true/silent_breakaway_ok=false. 사용자 외부 환경의 제한값은 아직 미확인.
  immediate 조회·동일 비트는 같은 Job/전체 계층/수명 독립성 증거가 아닙니다.
- 소스 진단 전용 변경이며 실제 main/worker TOC에 진단 모듈이 없음 확인. EXE/ZIP 교체·
  재빌드 없음, 기존 세 해시 동일. Windows 설정/Job 정책·탈출/방화벽/프로필·ACL,
  실제 촬영/MediaPipe 추론/Jev/입력/Git/새 에이전트 없음. 조회 완료는 안전성 합격이 아닙니다.
- [현재 사용자 단계](RECOVERY-CHECK.md)의 Job 전용 명령 결과가 필요하며 같은 WFP 준비
  점검은 반복하지 않습니다. 개인정보·촬영 승인 false, 종류 변경 별도 동의 대기.
  전체 목표 미완료/개발 추정 92%, 원래 통신·성능·정확도·안전성·출시 합격 기준 유지.


## 승인한 감시 런타임 경로 수정 (2026-10-03, 이전 단계)

- 외부 관리자 수동 보고서의 초기 읽기 성공(수집 1/종류 0) 뒤 guardian job_bound,
  준비 실패/121ms/종료·파이프 정리를 확인하고 원본을 보존했습니다. 앞선 status=5의
  초기 조회 실패와 구분하며 Job 소유자는 응답 하나로 단정하지 않습니다.
- Windows venv 런처의 자체 Job 때문에 감시 자식만 기본 Python으로 직접 시작하도록 변경.
  -I -S 및 별도 고정 소스 경로로 환경/현재 폴더/site 모듈을 무시하며 누락/frozen은 거부.
  Job 검사·복구 프로토콜·보고서 형식 유지, 상속된 Codex Job 우회·정책 변경 없음.
- 실제 bootstrap의 한글/따옴표 경로·환경 무시, 실패 시 실행 없음, 모의 JSON 설정의
  부모 종료/기한 복구를 검증. 시험 자식만 소유한 종료 Job에 넣고 native job_bound 거부 확인.
  잘못된 합성 입력으로 WFP 엔진에 접근하지 않았고 소유한 자식·Job·파이프만 정리했습니다.
- 최종 집중 **168개/3.04초**, 전체 **1032개/123.15초** 통과:
  `work/pytest-guard-runtime-full-701e821ff4f34db7bae8b8144f054104`.
  ruff/109개 Python 파일 포맷 검사 통과. 이후 Python 소스 변경 없음.
- main/worker의 실제 Analysis TOC에 진단 모듈이 없는 것을 확인. 소스 도구만 변경했으며
  기존 EXE/ZIP 재빌드·교체 없음, 기존 main/worker/selection-latency ZIP SHA256 동일.
  새 패키지 smoke/설치/원격 GitHub CI를 실행한 것처럼 처리하지 않습니다.
- Windows 설정/방화벽/기존 Job 정책/프로필·ACL, 실제 촬영/MediaPipe 추론/Jev/키 전송/
  마우스 입력/Git/새 에이전트 없음. 촬영 차단·개인정보 승인 false 유지, 개발 추정 92%.
- [외부 관리자 읽기 전용 재점검](RECOVERY-CHECK.md)이 필요합니다. 새 소스의 실제
  독립 준비·복구 성공과 실제 옵션 변경·복구는 미검증, 종류 변경은 별도 동의 대기입니다.
  원래 통신/성능/정확도/안전성 및 정식 배포 목표는 미완료이며 합격 기준을 축소하지 않습니다.


## 필수 사용자 단계 대기 재검증 (2026-10-03, 이전 단계)

- 이전 목표 턴은 실제 구현/전체 1025개 시험/재빌드·ZIP 검증의 progress였습니다.
  이번에는 동일 필수 조건이 재개 후 세 목표 턴에서 미해결임을 현재 파일로 확인했습니다.
  새 manual 보고서 없음, 촬영 gate 유지, 통신·실사용·정식 출시 합격 미확인.
- main/worker/selection-latency ZIP SHA256은 직전 검증값과 같고 실행 중인 앱/worker 없음.
  테스트·빌드·native 점검을 반복 실행하지 않았으며 살아 있는 대기 핸들도 없습니다.
- 원래 요구의 개인정보/성능/44px 비교·읽기 시험과 라이선스/CI·최종 Release는 유지합니다.
  준비된 도구/워크플로/촬영 거부 보고서를 전체 합격으로 세지 않습니다.
- 외부 점검 결과 및 새 권한/사용자 참여 없이는 다음 의미 있는 작업을 진행할 수 없어
  목표 blocked 전환. [우선 필요한 읽기 전용 사용자 단계](RECOVERY-CHECK.md).
  목표 완료/사용자 요청 pause가 아닙니다. 개발 추정 92%, 실사용 합격률이 아닙니다.
  이 턴은 인계 기록만 갱신했으며 프로그램/Windows 설정/촬영/추론/Jev/입력/Git 변경 없음.


## 선택 중복 대기·UIA 시작 실패 복구 (2026-10-03, 이전 단계)

- semantic의 선행 700ms와 후보 250ms 중복 대기를 제거. 빈 후보/시선 이동/후보 변경도
  resolver의 250ms 안정 계약을 적용하며 magnify의 기존 700ms·확대 재개 대기 유지.
  실제 Qt 관찰 경로에서 모의 요청이 안정 이전에 없고 이후 하나만 실행됨을 검증했습니다.
- UIA 생성/시작 실패는 정리 후 확대, 기본 입력 활성 상태 유지. 정리 실패는 전파하며
  복구 성공으로 숨기지 않음. 모든 시험은 모의 작업자/RecordingBackend입니다.
- 선택 취소 뒤에도 살아 있는 Jev 작업의 통신 표시 유지 및 완료 후 해제 검증.
  기존 network 배지와 상태 문구를 사용했고 레이아웃/글꼴/애니메이션 개편은 없습니다.
- 최종 집중 **85개/22.65초**, 전체 **1025개/132.29초** 통과:
  `work/pytest-semantic-final-full-ded3e9c605e7455d93e6945476495c74`.
  ruff/109개 Python 포맷 검사 통과. 이후 Python 소스 변경 없음.
- 앱/worker 재빌드, 1152개 파일 검사, 일반/표적/빈 성능 smoke, camera-free self-test,
  촬영 차단 worker 종료/파이프 검사 통과:
  `work/package-check-719fdb7821aa48fda734a90812d9dbfa`.
  첫 호출 wrapper의 남은 LASTEXITCODE 검사는 잘못된 실패였으며 실제 보고서는 통과.
- 새 selection-latency-20261003 프리뷰 ZIP의 SHA256/1153개 항목 CRC 확인 후 새 소유
  폴더 압축 해제 및 위 실행 검사 모두 재통과:
  `work/package-check-8fa767c9f44e48ae9c6bc1afa0518ea8`. 이전 ZIP/증거 보존.
- Windows 설정/권한/방화벽/프로필·ACL, 실제 촬영/MediaPipe 추론/Jev 실서버/키 전송/
  Windows 입력 없음. 설치본/서명/GitHub CI·업로드/실사용 합격은 미검증.
  [현재 필수 사용자 단계](RECOVERY-CHECK.md)와 별도 종류 변경 동의가 아직 필요하며,
  촬영 gate/전체 개인정보 승인 false 유지. 대기 개선은 실제 선택 700ms 증거가 아닙니다.


## 읽기 오류 구분·Jev 호출 조건 (2026-10-03, 이전 단계)

- 새 manual 보고서는 초기 옵션 조회에서 2ms/passed=false였으며 guardian 증거 없음.
  도구의 고정 실패 이유/직접 반환된 DWORD를 추가한 뒤 일반 권한 읽기 전용 실행에서
  event_collection_read_failed/native_status=5(접근 거부)를 확인했습니다. 기존 manual 파일의
  원인까지 추정하지 않으며 원본은 보존. [현재 사용자 단계와 증거](RECOVERY-CHECK.md).
- native open/read/write/close의 반환 상태, 메모리·종료 정리, 기존 예외 문자열 유지,
  숫자 검증, 오류 원문 미기록/쓰기 및 감시 시작 없음 회귀 검증.
- 단일 후보/명확한 우위의 요소 밖 시선에 대한 불필요한 Jev 요청을 확대 분기로 변경.
  요청 후 로컬 판정이 명확해지면 pending/generation을 취소해 이전 응답의 덮어쓰기를 방지.
  가까운 점수의 두 후보에 대한 250ms 안정 후 요청, 기존 안전 확인/기한/신뢰도는 유지.
- 집중 **206개(6.20초)**, 전체 **1009개(112.65초)** 통과.
  `work/pytest-recovery-and-choice-full-2ff731597dcd454c96d4d10d7a97b0ea`.
  ruff/109개 Python 포맷 검사 통과. 이후 Python 소스 변경 없음.
- 앱/worker 재빌드 후 일반/표적/빈 성능 smoke, camera-free self-test 및 촬영 차단
  worker 수명 검증 통과: `work/package-check-8ef6be4afc424adfb4b734f1aebc6bf5`.
  1152개 패키지 파일 검사. 이전 ZIP 대비 생성된 comtypes 래퍼 4개 추가/제거 없음 확인.
- 새 choice-boundary-20261003 프리뷰 ZIP의 SHA256/1153개 항목 CRC 확인 및 새 소유
  폴더 압축 해제 후 모든 위 실행 검사 재통과:
  `work/package-check-9f9b98f69df245638702b8aab76e4532`. 이전 ZIP/기록 보존.
- Windows 설정/권한/방화벽/프로필·ACL 변경, 실제 촬영/MediaPipe 추론/Jev 실서버/
  API 키 전송/Windows 마우스 입력 없음. Git/설치본/서명/실사용 합격 검증 없음.
  외부 관리자 읽기 전용 결과 및 종류 변경 동의 대기, 촬영 차단·개인정보 승인 false 유지.


## 선택적 성능 계측·프리뷰 재검증 (2026-10-02, 이전 단계)

- 일반 앱에 `--performance-report`와 1~600초 구간을 추가. 처음 보정된 유효 시선으로
  제어가 활성화된 뒤, 자체 조작 창 밖에서만 시작합니다. 촬영 차단·보정·제어 시작을
  대체하지 않으며 기본적으로 계측은 꺼져 있습니다. 합성/진단 세션은 계측을 거부합니다.
- 부모의 모든 수신 메시지와 GUI 최신 표본을 별도 집계. capture.read 뒤 표본 시각부터
  입력 backend 반환까지 direct/snap/magnified/frozen 이동 분포를 구분합니다. 실제 센서
  노출/OS 입력 반영/화면 표시 지연이 아니므로 기존 100ms 기준 합격으로 표시하지 않음.
- Jev 선택 작업의 시작·완료·미완료·형식 계약 성공·후보 개수와 작업 지연만 집계.
  늦은 입력/작업 완료를 누락하지 않으며 중복 요청 거부는 추가 작업으로 세지 않습니다.
  모의 387ms 시험은 실서버/전체 선택 700ms 합격 자료가 아닙니다.
- 좌표·영상·얼굴·UI 이름·후보 ID·키·요청/응답 원문·원시 시각 배열을 저장하지 않음.
  기존 결과 보존, 시작 전 빈 보고서/null 지연, 미래/비정상 시각, 분포 상한/절단 표시,
  동시 수신, 원래 입력 오류 전파, watchdog/촬영 gate 유지, CLI/실행 파일 경계 회귀 시험.
- 집중 **94개(4.33초)**, 전체 **986개(100.11초)** 통과.
  `work/pytest-performance-full-accbdbb9c13f423396a25de683608a15`.
  ruff/107개 src·tests·scripts 파일 및 2개 launch 파일 포맷 검사,
  변경한 verify-build.ps1 Parser 구문 검사 통과. 이후 Python 소스 변경 없음.
- 앱/worker 재빌드, 1148개 패키지 파일 검사, 일반/표적/빈 성능 smoke,
  camera-free self-test 및 촬영 차단 worker Job·종료·파이프 검증 성공:
  `work/package-check-44b75afeacd04062aba18170bc0ccfbd`.
- 새 ZIP의 SHA256/1149개 항목 CRC 확인 후 별도 새 작업 폴더에 압축 해제하여 같은
  모든 검사를 재통과했습니다. `work/package-check-254148ebb3f944eb9371ed0d5153b495`.
  ZIP `dist/portable/performance-20261002-6dd9254d6ef54c57b93c7e235b1abeb2/GazeMouse-0.1.0-Windows-Preview.zip`.
  기존 ZIP·시험 기록 보존. 설치/제거·서명·GitHub CI/업로드는 시험하지 않았습니다.
- 이번 작업에서는 Windows 설정/방화벽/프로필·원본 ACL 변경, 실제 촬영/MediaPipe 추론,
  Jev 실서버/API 키 전송/Windows 마우스 입력이 없었습니다. 개인정보/출시 합격 플래그는
  false, 촬영 차단 유지. 자세한 경계는 [성능 계측](PERFORMANCE-TEST.md)을 참고하세요.
- 실사용 검증의 다음 단계는 여전히 [외부 읽기 전용 점검](RECOVERY-CHECK.md) 결과와
  권한 차단 기록 종류 임시 변경의 별도 동의입니다. Codex Job에서 guardian 독립성을
  확인하지 못하므로 설정 변경이나 Job 탈출을 시도하지 않습니다. 실제 측정은 미완료입니다.


## 표적 시험·레거시 합성 경로 보호 (2026-10-02, 이전 단계)

- 같은 9개 표적의 세 방식 순서, 정답/빗나감/timeout과 실패 포함 중앙값, 키보드 구분,
  배율·이동 중단, 기존 보고서 보존·새 파일 저장 복구, CLI의 카메라/자격 증명/입력 경로
  분리 회귀 검증. Qt 이벤트는 프로세스 내부이며 Windows 실제 마우스 입력이 아닙니다.
- 레거시 합성 Probe의 SID/현재 토큰 필수와 MediaPipe import 전 거부, 부모 인자 전달,
  child token 증거 없는 이전 보고서 거부를 검사했습니다. 이번에 합성 추론을 실행하지 않음.
- 집중 126개(3.85초), 최종 전체 **943개(97.47초)** 통과. ruff/103개 파일 포맷 및
  verify-build.ps1 Parser 검사 통과. 이전 전체 897개는 아래 단계의 결과입니다.
- 앱/worker 재빌드와 preflight, 일반/표적 준비 창 2초 smoke, 모델 해시·UIA·모의 Jev
  camera-free self-test 성공. `work/package-check-50140274cfa84e678108aee964bf79e5`.
  패키지 파일 1148개 검사 통과. 새 표적 준비 smoke는 시행/보고서를 생성하지 않았습니다.
- offscreen 폰트 0개를 확인하고 해당 진단 프로세스에만 Windows 기본 글꼴을 등록한 뒤
  480×580/560×580 이미지를 확인했습니다. 실제 Windows/DPI별 시각 검증은 아닙니다.
- 별도 Probe 재빌드 후 SID 없음 종료2/655ms, 일반 토큰 종료1/128ms의 예상 거부 및
  child 보고서 미생성 확인: `work/probe-refusal-915064826672467f99f5fb937e870124.json`.
  토큰 확인 이전/실패 경로이며 실제 격리 합성 추론이나 통신 차단 합격을 검증한 것은 아닙니다.
- `docs/TARGET-TEST.md`의 표적 결과는 source/method 사용자 지정·Qt 크기 산출·UI 준비부터
  놓기까지 시간입니다. 실제 시선·처리 FPS·포인터 지연·Jev 호출 시간·통계적 합격을 대체하지 않음.
- Windows 설정/방화벽/카메라/MediaPipe 추론/Jev 실서버/API 키 전송/실제 입력 없음. 기존 촬영 차단
  및 개인정보 승인 false 유지. 외부 읽기 전용 guardian 점검/종류 변경 별도 승인 대기.
  Git 검사·커밋·업로드 없음. 새 개발 프리뷰 ZIP과 SHA256을 생성했으며 설치본/정식 배포는 미완료입니다.
  ZIP 1149개 항목 CRC/포함 모델 해시 확인, 최신 앱의 촬영 차단 worker lifecycle도 통과:
  `work/worker-guard-target-build-ba5f0c25a1114efc9ede7c11065027c3.json`.


## 완성 목표·독립 복구 감시 (2026-10-02, 이전 단계)

- 별도 subprocess 복구 protocol의 snapshot/ready/EOF/deadline/해제/오류/두 설정 각각 복구,
  준비 전 쓰기 차단·guardian 종료 미확인 거부·같은 guardian의 반복 종료를 검사했습니다.
  부모 강제 종료와 deadline 시험은 **모의 JSON 설정만 사용**하며 실제 WFP 쓰기가 아닙니다.
- child의 read-only Job 독립성 검사 실패/편입 시 설정 변경 전에 거부하며 정책 해제/탈출을
  시도하지 않습니다. 고정 실패 코드만 기록하고 raw native 오류/이벤트는 저장하지 않습니다.
- 집중 **209개(1.86초)**, 최종 전체 **897개(80.67초)** 통과. ruff/96개 Python 포맷 및
  PowerShell 읽기 전용 wrapper Parser 검사 통과. 중간 전체 893개/79.48초, 895개/80.05초.
- 첫 native read-only 준비·종료 152ms는 성공. 하지만 독립성 검사를 추가한 최신 native
  점검은 173ms/158ms에 ready=false, independent_lifetime_verified=false로 거부됐습니다.
  프로세스/파이프 종료 확인, Windows 설정 쓰기 없음. 직접 helper도 job_bound를 반환.
  앞선 성공은 독립성을 입증하지 않으며 [다음 사용자 점검](RECOVERY-CHECK.md)이 필요합니다.
- 권한 차단 종류 변경은 동의 대기이며 카메라/MediaPipe/Jev/공용 통신/실제 입력/방화벽
  변경 없음. 촬영 차단·전체 개인정보 승인 false 유지. 앱/worker 재빌드·Git 작업·새 설치 없음.


## 수집 스위치·권한 차단 종류 진단 (2026-10-02, 최신)

- WFP native 옵션 snapshot/free/close, 기존 값 보존, 별도 종류 opt-in의 비트 4만 추가·복구,
  부분 enable/restore 실패에도 두 옵션 각각 복구, verify 실패/프로브 오류/인터럽트/기존
  journal/잘못된 플래그/lease 재사용 차단을 검사했습니다. 원문 이벤트나 외부 키를 쓰지 않습니다.
- 권한 drop은 인터넷 클라이언트의 외부 요청만 세고 서버/사설망/loopback/allow/오래된
  시각/다른 SID·목적지/잘못된 filterId를 거부합니다. native 이 종류 수집은 아직 승인 대기이며
  판정 테스트는 합성 XML입니다. [증거와 승인 경계](NETWORK-PROBE.md).
- 집중 **154개(0.84초)**, 최종 전체 **847개(76.51초)** 통과. ruff/90개 파일 포맷 통과.
  앞선 전체 781개(76.45초)도 통과했으며 이후 변경까지 반영한 847개가 최신 결과입니다.
- 승인된 관리자 시험 7903ms 및 종류 읽기 추가 시험 7689ms. 실제 수집 설정은 이미 켜져
  있어 쓰지 않았고 original_value=final_value=1 확인. 권한 drop 종류 비트는 꺼져 있습니다.
  UDP 차단 기록은 없고 passed=false, 임시 프로필/RX 제거 및 지정 범위 잔여 없음 확인.
- 카메라/MediaPipe/Jev/API 키/실제 입력/방화벽 변경 없음. 촬영 차단·개인정보 승인 false 유지.
  진단 전용 변경으로 앱/worker 재빌드·ZIP/설치본 생성·Git 작업·새 설치·하위 에이전트 없음.


## localhost 예외 검사·UDP 기록 조회 재개 (2026-10-02, 최신)

- 작업자 시작 전 해당 프로필의 localhost 예외를 읽기 전용 확인하며 조회 실패/예외 발견
  시 시작을 거부합니다. native 배열·SID 정리, 부분 실패·빈 목록·일치 여부와 시작 차단 시험.
- UDP 기존 drop 조회는 helper 경로/목적지로 범위를 제한한 뒤 정확한 SID/시간/방향/포트/
  유형/유효 필드 표시를 검사합니다. 오래된/다른 프로필/수신 이벤트·조회 오류는 거부.
  실제 netsh의 XML 앞 CRLF 문제를 수정하고 IPv6 필드/UTF-16/빈 출력 회귀 시험 추가.
- 최종 전체 **746개(75.22초)** 통과. 최종 집중 **58개(0.16초)**,
  앞선 native policy 집중 **114개(1.39초)**. ruff/88개 파일 포맷 검사 통과.
- 새 패키지 preflight/smoke/camera-free self-test 및 **1148개** 파일 검사 통과:
  `work/package-check-69fc176b7724470180f148c3477cc3d3`.
  실제 Jev/API 키/카메라/MediaPipe/마우스 입력은 사용하지 않습니다.
- 소스와 packaged 임시 촬영 차단 세션은 각각 2628ms/2516ms에 성공. token/프로세스/
  파이프·프로필/RX 제거 및 지정 범위 잔여 없음 확인. [보고서](APPCONTAINER-PROBE.md).
- 관리자 읽기 전용 진단은 사용자 승인 후 실행. 최종 7819ms: IPv4 TCP 거부, UDP timeout과
  no_matching_drop, IPv6 외부 경로 없음. passed=false를 유지했으며 해당 권한 정리는 확인.
  [증거와 한계](NETWORK-PROBE.md). 방화벽/이벤트 수집 설정은 변경하지 않았습니다.
- 직전 10월 1일 13시 카메라 권한 수정 후 OpenCV-only 격리에서 1280×720 프레임 161개를
  받은 기록도 반영했습니다. 당시 전체 696개 통과/빌드 완료를 현재 파일로 확인했고
  최신 상태가 없던 README/인계 문서를 바로잡았습니다. 이번 카메라 재촬영은 없습니다.
- 일반 촬영 차단 및 개인정보 승인 false 유지. 실제 처리 속도/시선 정확도/클릭 안전성과
  정식 배포 합격을 의미하지 않습니다. ZIP/설치본/Git 작업·새 설치·추가 에이전트 없음.


## Jev 지연/본문 제한 및 10분 작업 저장 (2026-10-01, 최신)

- 기존 eager 본문/phase timeout 문제를 재현한 뒤 전체 요청 timeout, 비압축 32KiB 제한,
  중첩 JSON/OS 오류 정제와 DNS 결과 폐기 경로를 추가했습니다. 모의 헤더/본문 취소 시
  소유한 transport/stream 정리, daemon DNS 지연 시 빠른 반환/늦은 선택 없음도 검사했습니다.
- 최종 집중 **28개(0.39초)**, 전체 **679개(89.59초)** 통과. ruff/85개 파일 포맷 통과.
  AnyIO 직접 의존성과 lock을 오프라인 캐시로 동기화했으며 새 설치는 없습니다.
- 메인/worker/제3자 고지 재조립 완료. 카메라 없는 packaged smoke/self-test와 1148개
  파일 검사 통과. 보고서: `work/package-check-1104bfa173424fc8ba7ed6fffba51786/self-test.json`.
  jev_offline_verified=true는 고정 모의 전송 성공이며 실제 서비스 연결을 뜻하지 않습니다.
  검증 스크립트 단독 재실행 종료 0: `work/package-check-dab7a1285ad14d3bbab8dabde69da1d8`.
- 실제 Jev 호출/API 키 조회/카메라/MediaPipe 추론/입력/통신 시험 없음. 일반 촬영 차단과
  개인정보 승인 false 유지. ZIP/설치본/Git 작업 없음. 요청에 따라 10분 한도 안에 저장 후 중지.
- native DNS 자체의 중단과 모든 cleanup의 물리적 500ms 보장은 미검증입니다.
  실제 카메라·시선 정확도·지연·오클릭·전체 통신 및 정식 배포 기준은 여전히 남아 있습니다.


## 카메라 단계 분리 진단 (2026-10-01, 최신 결과)

- 메타데이터 baseline/격리 비교를 추가. count 범위/오류 코드/잘못된 결과/timeout/정리 실패와
  보고서 보존을 검사하며, 진단 완료를 촬영/개인정보 합격으로 표시하지 않습니다.
- 격리 소스 검사만 opt-in. 일반 환경에서는 소스 초기화를 요청하지 않고 자식 자체 격리 거부와
  native 오류를 구분. 프로세스 생성 시간을 포함한 deadline 및 종료/파이프 선행 정리 테스트 추가.
- 최종 집중 **75개(0.20초)**, 전체 **667개(85.67초)** 통과. ruff/84개 파일 포맷 검사 통과.
  이번 변경은 진단 스크립트/테스트/문서이며 앱/worker/ZIP/설치본은 재생성하지 않았습니다.
- native 메타데이터 1243ms: 정상/격리 초기화/속성 성공, 양쪽 카메라 1대.
  최종 격리 소스 진단 1526ms: 접근 거부 `0x80070005`, 프레임 요청/수신 없음.
  일반 토큰의 소스 초기화 거부 경로는 코드 3000. [보고서/범위](APPCONTAINER-PROBE.md).
- 해당 임시 프로필/RX 제거 및 지정 범위의 잔여 없음 확인. 이전 권한 재정리, 새 설치,
  방화벽/원본 권한 변경, MediaPipe/Jev/입력/통신 시험, Git 작업은 하지 않았습니다.
- 실제 장치 열림/시선 정확도/지연/오작동/전체 통신은 미완료. 약 90% 개발 추정을 유지하며
  촬영 차단을 해제하지 않습니다. 다음 비격리 OpenCV-only 5초 비교는 사람 승인 요청 중입니다.


## 완성 목표의 개인정보·카메라 검증 (2026-10-01)

- webcam-only 정책: 네트워크 capability/임의 문자열 거부, 정확한 SID/수/활성 속성 및
  토큰 메모리 범위를 확인합니다. 카메라/작업자 합성 추론 진입점도 자기 토큰을 검증합니다.
- native 생성 실패 소유권 전달, child 종료가 확인되지 않은 Job/핸들 보존, 모든 자원 해제 후만
  closed 처리, 합성 3개 burst 보존 및 추적 상실 마스킹 전 원본 검증을 보완했습니다.
  정리 실패 소유자는 UI 수명까지 유지합니다. 승인받은 에이전트 1명의 읽기 전용 검토를 반영했습니다.
- 일반 --self-test의 비격리 추론을 제거하고 카메라 없는 명시적 보고서 스키마로 바꿨습니다.
  모델 해시/UIA만 검사하며 추론은 별도 격리 진단입니다. packaged smoke/self-test 통과:
  `work/package-check-e06f70d5f9d846a4934d964e663734c1` (최종 진입점 보강 전 빌드).
- 최종 전체 **627개(84.38초)** 통과. 이후 진단 도구의 SID API 연결 오류를 고치고 실제
  WindowsContainer 인터페이스를 사용하는 관련 **64개(0.38초)** 회귀 검사를 통과했습니다.
  ruff/82개 Python 파일 포맷 통과. 메인/worker/라이선스 최종 재조립 완료.
  최종 packaged preflight/smoke/camera-free self-test와 1148개 파일 검사 통과:
  `work/package-check-db9ca22dd714419bb664343112d8e3d8`. ZIP/설치본은 재생성하지 않았습니다.
- 최종 zero-capability worker 합성 검사: `work/isolation-probe-fzlomb1d/report.json`.
  IPv4 TCP 거부 확인 후 검은 256×256 이미지 3개 수신, EOF 후 종료 0, 전체 7038ms.
  해당 프로필/추가 RX 제거 및 지정 범위의 잔여 없음 확인. webcam-only CameraSession이나
  실제 얼굴/720p LIVE_STREAM 성능을 검증한 결과는 아닙니다.
- 승인된 webcam-only 실제 장치 열기는 MSMF/DirectShow 모두 실패, 프레임 0개.
  Windows 권한 Allow/장치 OK/카메라 번호 0을 읽기 전용으로 확인했습니다.
  두 시험의 native 정리·잔여 관찰은 성공했습니다. [정확한 범위](APPCONTAINER-PROBE.md).
- IPv4 TCP 거부 확인, UDP 응답 시간 초과는 송신 차단 미증명, IPv6 호스트 경로 없음.
  전체 통신/실사용 승인 false 유지. 실제 정확도/지연/44px 성공률/읽기 중 오클릭 검사는 아직 없습니다.
- 비격리 OpenCV-only 5초 비교는 사용자 승인 요청 중. 신규 설치·방화벽 변경·실제 입력·Jev API
  호출·Git 검사/업로드는 하지 않았습니다. 약 90% 개발 추정과 정식 출시 합격은 별개입니다.


## 백그라운드 세션과 일반 UI 연결 (2026-10-01)

- CameraSession의 단일 소유권·준비 취소·최신 관찰·오류 우선 처리·종료/권한 정리 순서를 구현.
  종료나 정리 확인 실패는 성공 처리하지 않고 입력/재시작을 차단합니다.
- 기존 UI 구성을 유지했습니다. UI UX Pro Max 지침에 따라 준비/정리 상태와 취소 동작을
  구분하고, 동의의 기본/ESC 동작을 취소로 설정했습니다. 준비/종료 대기는 UI를 막지 않습니다.
  동의·버튼 상태·경고·창 닫힘은 자동 검사했으며 이번 변경의 화면 렌더를 직접 비교하지는 않았습니다.
- 모의 준비/worker/정리 오류, thread 시작 실패, 취소와 재시작 경쟁, 오래된 표본,
  개인정보 게이트, 동의 중 창 닫기, 정리 실패 경고의 중복 방지 및 CLI 보고서 보존 검사 추가.
- 최종 관련 **53개(1.66초)**, 전체 **563개(76.94초) 통과**. ruff 검사와 75개 파일 포맷 검사 통과.
  앞선 전체 561개(82.89초) 이후 종료 경고와 준비 전 취소 검사를 보강했습니다.
- 사용자 승인으로 소스/배포본의 백그라운드 세션에서 실제 임시 프로필/RX를 생성·제거하고
  촬영 차단·토큰·종료·파이프 정리를 확인했습니다. 각각 2514ms/2632ms이며 시선 지연 수치가 아닙니다.
  해당 매핑·저장 폴더·시험 루트 DACL의 `no_residue_observed` 확인. 복사본/보고서는 보존.
  [보고서 경로와 정확한 범위](APPCONTAINER-PROBE.md).
- 메인/worker/라이선스 최종 재조립 완료. preflight/모델 SHA256 및 **1148개** 패키지 파일 검사 통과.
  촬영/실제 입력 없는 offscreen smoke와 일반 packaged guard 종료 0.
  guard 보고서: `work/worker-guard-final-20261001-0125.json`. ZIP/설치본 재생성 없음.
- 실제 카메라/추론/소켓/외부 API/실제 입력 시험과 방화벽 변경 없음. Git 검사/커밋/업로드 없음.
  새 실행 경로의 합성 추론·전체 통신 검증·시선 정확도/지연/오작동 합격 시험은 남아 있습니다.
  촬영 차단 및 개인정보 승인 false 유지. 예상 개발 완료율 약 90%는 주관적 추정이며 출시 합격률이 아닙니다.

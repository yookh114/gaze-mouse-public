# 카메라 보호 도우미 (2026-10-23)

## 선택적 로컬 미리보기 프로토콜 (2026-10-27 소스)

보호된 `PROTECTION-BUILD.json`의 정수 `camera_preview_protocol=1`로 영상 지원 여부를
확인합니다. 이 값은 버전 호환 정보이며 경로 신뢰·개인정보 검증을 대신하지 않습니다.
누락된 기존 도우미에는 이전 START/POLL 형식을 사용해 숫자 관찰만 받으며 GUI는 업데이트를
안내합니다. 영상이 준비됐다고 표시하거나 지원하지 않는 PREVIEW 명령을 보내지 않습니다.

지원하는 도우미에만 START의 선택 필드 `preview=true`를 보냅니다. 승인된 같은 세션의
PREVIEW 요청만 영상 응답을 받을 수 있고, nonce/순번/peer pin/상태 검사는 유지합니다.
이전 START wire는 변경하지 않았습니다. 제어 요청 256B와 숫자 응답 4096B 상한은 유지하며,
명시적인 PREVIEW만 최대 49152B 영상 envelope를 허용합니다. 파이프의 64KiB 물리 상한이
일반 메시지 계약을 넓히지는 않습니다. 불요청 영상·잘못된 상태/크기는 거부합니다.

작업자에서 JPEG를 만들고 일반 권한 GUI에서만 디코딩합니다. 승격 도우미는 stdlib로
제한된 스키마/크기/JPEG 헤더를 검사하고 전달하며 OpenCV/Qt 디코더를 호출하지 않습니다.
새 보호 도우미는 GUI의 미리보기 요청에 응답할 때만 카메라 작업자에게 한 프레임을 요청합니다.
작업자가 요청을 처리했다는 응답이 올 때까지 다음 요청을 보내지 않습니다. 작업자의 부모 연결이
끊기면 추적을 종료합니다.
영상은 숫자 관찰의 heartbeat/메일박스/성능 기록과 분리합니다. 새 정책·승격·동의·정리
경로는 우회하지 않으며 현재 설치본의 교체는 별도 승인과 정상 정리 뒤 진행합니다.

## 사용자 요청에 따른 실험용 활성화

최신 소스의 세 개발용 실행 차단은 사용자 요청으로 해제했습니다. 아래 이력의 gate 유지
설명은 과거 상태입니다. 고정 Program Files 설치, 동결 실행, 보호 경로/토큰/peer 대조,
명시 동의와 소유 정책·정리 검사는 제거하지 않았습니다. 부트스트랩·사망 후 복구·전체
촬영 개인정보 검증은 여전히 미완료이며 활성화가 검증을 대신하지 않습니다.
사용자는 새 빌드/검사 통과 후 보호 도우미 시험 설치를 승인했습니다. UAC는 직접 승인해야
하며, 카메라용 프로필/RX/규칙 생성 동의는 앱에서 별도로 받습니다. 이전 EXE는 그대로입니다.


## GUI 연결 상실 뒤 같은 도우미의 로컬 정리 확인

GUI 채널 종료 뒤 기존 `serve()`의 정리가 미완료면, 살아 있는 같은 보호 도우미가 Windows
기본 확인창으로 명시적 재시도를 제안한다. Qt/Jev/새 UI 의존성이나 복구 RPC를 추가하지
않았다. 도우미의 기존 실행·경로·토큰·활성화 검사는 그대로이며 이 경로로 우회하지 않는다.

- `다시 시도` 선택만 현재 `ProtectionOwner.retry_cleanup()`을 한 번 호출한다. 새 세션,
  작업자, 프로필, WFP 정책, 임의 경로/SID/PID를 만들거나 저장된 JSON으로 권한을 재구성하지
  않는다. 기존 worker/정책 → 감시자 → codec → 활성 프로필 context 정리 순서를 재사용한다.
- 기본 버튼은 `취소`다. 정상 종료에는 창이 없고, 취소·표시 실패·알 수 없는 응답·복구 불능
  오류에는 기존 owner/runtime/peer/pipe/handle을 보관해 수동 검토를 요구한다. 취소 뒤에도
  도우미가 보관 대기하는 제한은 남는다. 강제 종료를 성공으로 처리하지 않는다.
- 재시도 결과가 아직 pending이면 다시 확인을 받아야 한다. 자동 반복·타이머 재시도·촬영
  재개는 없다. 정리 완료 때만 runtime/연결을 해제하며 원래의 세션/통신 오류도 숨기지 않는다.
- 이 기능은 **살아 있는 도우미**의 로컬 동작이다. 죽은 도우미의 인증된 복구, GUI 재접속,
  소모된 context/불명확한 잔류 복구, protected bootstrap이나 실제 촬영 합격이 아니다.

`MessageBoxW`의 Retry/Cancel·기본 버튼·실패 반환값은
[공식 계약](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-messageboxw)을
따랐다. 코드/모의 검사만 완료했고 실제 확인창·관리자 도우미·스크린리더/키보드 렌더 검증은
아직 하지 않았다. 일반 권한의 확인창 모의 표시 승인을 별도로 요청했다. 실제 자원 정리나
UAC/촬영 승인이 아니며 세 gate를 유지한다. 관련 회귀 430개/5.12초 통과, 전체 suite는
재실행하지 않았다. 아래는 10월 20일 이전 증거다. [정확한 검증 범위](VALIDATION.md).

후속 승인된 카메라 없는 native 세션 시험은 6706ms/exit 0으로 정상 정리를 확인했다.
새 시험 복사본의 작업자·파이프 종료, 임시 프로필/RX 제거와 지정 범위 잔류 없음만 확인한
것이다. GUI/helper·관리자 채널·실패 주입 후 native 재시도나 실제 촬영의 합격은 아니다.
시험 복사본/증거는 보존하며 세 gate와 개인정보·출시 미검증을 유지한다. [시험 범위](VALIDATION.md).

GitHub 백업 직전 전체 검사 2404 통과/2 실패 뒤, 기존 CLI 시험 모형의 보관 동작 누락을
보완하고 관련 51개가 통과했다. 제품 소스의 guard/동작은 바꾸지 않았다. 최종 전체 검사는
반복하지 않았으며 이 결과를 단일 전체 통과로 합산하지 않는다. 후속 내부 후보의 정적
대조도 통과했지만 EXE/DLL 실행·설치·실제 촬영/입력·관리자 채널 검증은 아니다.
[정확한 검증 이력](VALIDATION.md), [새 내부 후보](RELEASE.md).

## 프로필 정리 실패 때 활성 생성 컨텍스트 보존

`cleanup_before_release()`를 worker/정책/pipes → 감시자 → codec 정리 뒤, workspace context를
닫기 전에 호출한다. RX 제거와 프로필 삭제가 실패하면 원래 context와 생성 영수증을 보관해
명시적 재시도를 허용한다. worker를 다시 종료하거나 성공한 RX 제거를 반복하지 않는다.

`WindowsProfile`은 단일 생성 소유자다. 중첩/두 번째 생성으로 영수증을 덮어쓸 수 없으며,
`remove_after_cleanup()`은 성공적으로 생성된 활성 context에서만 동작한다. 삭제 이름은
메모리에 보관한 원래 생성 이름이고, 변경 가능한 공개 속성이나 JSON/SID/PID에서 읽지 않는다.
성공한 삭제는 context의 finally에서 다시 실행하지 않는다. 생성 실패/닫힌 context/보관 중
소유자/교체된 작업 폴더에 대해 삭제 권한을 새로 만들지 않는다.

[DeleteAppContainerProfile 계약](https://learn.microsoft.com/en-us/windows/win32/api/userenv/nf-userenv-deleteappcontainerprofile)은
실패 후 상태가 불명확할 수 있고 재호출이 필요하며, storage 핸들을 먼저 닫으라고 명시한다.
[생성 계약](https://learn.microsoft.com/en-us/windows/win32/api/userenv/nf-userenv-createappcontainerprofile)의
반환 SID 버퍼는 context 종료 때 한 번 해제한다. 이 메모리 영수증/활성 context가 OS 프로필
재생성·교체 공격이나 도우미 사망 후의 인증된 복구까지 증명한다는 뜻은 아니다.

기존 진단 context가 RX 제거 중 실패해 unwind하더라도 프로필을 무조건 삭제하지 않고
보존한다. 이미 소모된 context, 불확실한 잔류, 부분 cleanup journal은 자동 복구하지 않는다.
부분 기록을 덮어쓰거나 profile 삭제를 앞당기지 않으며 후속 검토가 필요하다.

최종 관련 모의 회귀 690개/18.42초, 실패/오류/skip 0과 lint/format 검사를 통과했다.
실제 Windows 프로필·권한·정책·카메라는 사용하지 않았다. 촬영 없는 새 실제 정리 시험은
이 모의 검사 시점에는 사용자 승인 대기였다. 이후 정상 정리의 실제 확인과 내부 빌드는
위 최신 기록과 [배포 기록](RELEASE.md)을 따른다. 설치/Release 공개는 없으며 세 gate 유지.

## GUI의 인증된 명시적 정리 재시도 연결

정리 미완료를 `CLEANUP_PENDING`으로 구분한다. 이 응답은 `cleanup_complete=false`와 고정된
정리 오류만 포함할 수 있다. 프레임·성공·새 촬영 응답으로 해석하지 않는다. 살아 있는 같은
GUI/도우미 채널과 session/순번/peer pin을 유지하며 `RETRY_CLEANUP` 명령만 추가했다.
임의 경로/SID/PID/필터나 삭제 명령 인자는 받지 않는다. 기존 필드와 v1 framing은 그대로이며
새 명령/상태를 모르는 구버전은 거부한다. 혼합 버전의 복구가 검증됐다는 의미는 아니다.

정리 대기 중의 1초 간격 POLL은 peer 생존 확인뿐이다. 소유자는 POLL로 정리를 재시도하거나
관찰을 반환하지 않는다. 명시적 재시도는 원래의 소유자에 한 번 요청되며 STOP을 재전송하지
않는다. STOP/RETRY 응답 대기는 별도 소유자 정리와 충돌하지 않도록 최대 30초다. 응답 오류/
순번·nonce·peer 불일치는 연결을 종료하고 소유자를 보존하며 새 도우미로 우회하지 않는다.

메인 화면의 큰 버튼은 이 상태에서 **정리 다시 시도**로 바뀐다. 접힌 상세 영역을 펼치지
않아도 복구 동작을 찾을 수 있다. 요청 중에는 버튼이 비활성화되고, F9/얼굴 제스처는 정리
재시도로 바뀌지 않는다. 준비/정리 중 시선은 유효 입력으로 취급하지 않는다. 정리 완료 후에도
카메라나 제어를 자동 재시작하지 않으며, 이전 관찰값은 폐기한다.

앱 종료의 `abandon_cleanup()`은 새 재시도 없이 채널 종료를 요청한다. 이미 전송된 요청과
핸들 정리는 응답 기한 안에서 기다릴 수 있다. 실패한 도우미를 강제 종료하거나 정리 성공으로
표시하지 않는다. 도우미 사망/연결을 잃은 뒤의 인증된 복구와 소모된 workspace의 복구는
여전히 미완료이고 세 activation gate도 유지한다.

최종 집중 모의 검사 143개와 보호/정책/journal 회귀 397개 통과. GUI/owner를 같은 메모리 채널로 연결한 왕복과 stale/peer 거부/
명시적 재시도·종료를 확인했다. 실제 Windows 관리자 pipe/UAC/정책/촬영 시험이 아니다.
1024×768/1440×900 offscreen Qt 렌더에서 메인 버튼의 표시·문구·44px 크기·키보드 포커스를
검사하고 결과 이미지를 확인했다. 처음에는 재시도 버튼이 접힌 상세 영역에만 남아 있었고,
렌더 확인 후 메인 CTA를 연결했다. 실제 사용자 데스크톱/스크린리더 시험은 아니다.
이 GUI 구현 단계에서는 수정이 소스에만 있었으며 기존 실행 파일/설치본에 포함되지 않았다.
후속 내부 빌드의 범위는 [배포 기록](RELEASE.md)을 따른다. 이 단계에서는 전체 workspace
회귀를 재실행하지 않았다. 집중 검사 중 일부 긴 지연은
개별 재실행에서 재현되지 않았지만 원인 미확정으로 남겼다. [정확한 검증 기록](VALIDATION.md).

## 같은 소유자의 명시적 정리 재시도

로컬 `CameraSession.retry_cleanup()`이 보관된 실제 worker/정책 소유자를 다시 정리한다.
세션 스레드가 끝나고 정리가 보류된 경우에만 호출할 수 있으며, 동시 재시도·촬영 재시작·
자동 재시도는 거부한다. `ProtectionOwner.retry_cleanup()`도 이 경로를 먼저 호출한다.

정리가 불확실하면 workspace context를 끝내지 않고 BFE 감시자와 journal codec도 보관한다.
명시적 재시도는 전체 Job/소유 정책과 pipes 정리 → 감시자 → codec → **아직 활성인 원래
프로필 context**의 RX/프로필 정리 순서다. 앞 단계가 실패하면 뒤 단계로 진행하지 않는다.
저장된 JSON/SID/PID로 소유권을 재구성하거나 임의 프로필을 삭제하는 API는 추가하지 않았다.

각 재시도 결과는 `session-cleanup-retry-N.json`에 배타적으로 새로 저장한다. 최초 보고서와
기존 시도는 덮어쓰지 않는다. `cleanup_retry_complete`는 이 로컬 정리 결과일 뿐 촬영·통신
개인정보·실사용/출시 합격이 아니다. 정리 성공 후에도 기존 세션 실패는 숨기지 않는다.

프로필 context 자체가 정리 중 예외로 이미 소모됐거나 OS 잔류 검사가 불명확한 경우에는
context를 재생해 성공으로 표시하지 않고 검토를 요구한다. 이 경우의 인증된 복구와 helper
비정상 종료 복구는 여전히 미완료다. 이 시점에 남았던 GUI 채널/안내는 위 후속 소스에서
연결했으며 실제 native 실행 검증을 대신하지 않는다.
현재 내부 메서드가 준비됐다는 이유로 helper의 보관 대기나 세 activation gate를 제거하지 않는다.

관련 검사 586개와 lint/format을 통과했다. 실제 정책 코드는 모의 API와 실제 journal 구현을
연결해 재시도 중에도 codec이 유효한지 확인했다. 실제 WFP·카메라·helper/UAC 시험은 아니다.
후속 전체 자동 회귀 2378개/346.77초, 실패/오류/skip 0도 통과했으며 변경한 제품/테스트
7개 source hash는 검사 전후 동일하다. [검증 기록](VALIDATION.md).
아래 2026-10-19 실행 파일에는 이번 수정이 없으며 새 빌드/설치/Release/GitHub 반영은 없다.

## 종료 응답과 연결 정리 보완

STOP 완료 응답은 세션이 CLOSED/FAILED이고 정리가 확인된 경우에만 인정한다. 종료 응답에
관찰 프레임을 넣거나 CLOSED 상태와 오류를 함께 보내면 거부한다. FAILED 응답은 정리가
확인되었더라도 GUI에서 실패로 표시한다. 잘못된 STOP 응답에도 연결/핸들 정리를 시도하며,
명령을 재전송하지 않고 불확실한 자원의 소유자를 보존한다.

관련 모의 회귀 105개와 lint/format 검사를 통과했다. 실제 helper 실행·카메라·정책·개인정보
검증은 아니며, 아래 2026-10-19 실행 파일에는 이 변경이 포함되지 않는다. 새 빌드/설치나
Release 없이 소스/테스트/문서만 업데이트한다. 세 activation gate는 유지한다.

이 STOP 보완 당시의 재시도는 기존 진단만 다시 확인했으며, 위 후속 변경이 실제 보관된
소유자에 대한 로컬 재시도를 연결했다. 그 이후의 인증된 비정상 종료 복구는 별도 조건이다.

## 보호된 Program Files 경계로 수정 / 이전 시험 설치본 제거

현재 전체 소스를 담은 새 검토 후보는 `dist/protection-candidate-20261019-03/Protection`이다.
이번 main/worker 빌드 뒤 native SDK 고지 경로를 바로잡아 staging을 마무리했고 helper를
새로 동결했다. src snapshot 49개 변동 없음, 1319개 payload hash+manifest(총 1320개),
모델/비공개 파일·helper 정적 검사 통과. GUI 41/worker 17/helper 28개(각 entry 포함)의
archive code object가 현재 source compile 결과와 일치한다. 대상 코드를 실행하지 않았다.
`work/protected-boundary-20261019-bundle-inspection-01.json`. 새 설치/실행/공개는 아니다.

`ProtectedRuntime`은 실제 드라이브 루트/Program Files/하위 조상/payload 역할을 구분한다.
오직 드라이브 루트에 한해 mutating ACE 자체를 runtime 쓰기 권한으로 간주하지 않는다.
대신 OS Program Files handle의 non-null DACL과 `DACL_PRESENT | DACL_PROTECTED` 및
기존 trusted owner/ACE 검사를 반드시 통과해야 한다. 조회 실패/알 수 없는 revision/상속
차단 없음에는 payload를 받지 않는다. root 역할을 임의 경로에 적용하는 것도 거부한다.
루트 owner/ACE 형식/reparse와 모든 조상의 parent-first/no-write/no-delete 공유 핸들,
하위 폴더·파일의 엄격한 ACL/hardlink/reparse 검사 및 실패 정리는 유지한다.

근거는 [DACL 보호](https://learn.microsoft.com/en-us/windows/win32/secauthz/security-descriptor-control),
[handle 공유 계약](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew),
[volume root의 rename 제한](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntifs/ns-ntifs-_file_rename_information)이다.
공유 핸들만으로 WRITE_DAC/모든 속성 변경이 막힌다고 가정하지 않는다. 신뢰 경계 안에서
그런 권한을 허용하는 ACE는 계속 거부하며 boundary의 보호 플래그를 요구한다. 실제 공격/
권한 변경/경합 전체를 재현한 증명이나 서명·초기 bootstrap 인증으로 확대하지 않는다.

새 소스를 사용한 실제 medium 비승격 읽기에서 lease/1715개 노드/1322개 payload hash/
handle close를 통과했다. `work/protected-boundary-20261019-readonly-01.json`.
관련 649개/53.50초, exit 0. 기존 설치 EXE/DLL을 실행하지 않고 Windows 권한도 바꾸지 않았다.
이후 사용자의 별도 제거 승인으로 이전 시험 설치본과 전용 등록은 제거했다. 후속 정리 완료를
최종 읽기로 확인했고 CameraState와 기록은 보존했다. 첫 부모 exit 직후의 조기 사후 확인 false도
보존한다. `work/protected-boundary-20261019-uninstall-final-01.json`이 최종 근거다.

현재 GUI/worker/helper를 모두 새 후보로 빌드한다. build receipt의 exit/소스 snapshot 확인
전에는 완료로 안내하지 않는다. 활성화 세 gate/전체 개인정보·배포 false는 그대로다.
아래 설치 보류·634개·기존 GUI 복사 설명은 이번 수정 전 이력이다.

## 후속 실제 동결·정적 검사

후속 설치 승인으로 컴파일 03/시험 설치는 각각 exit 0이다. 설치 파일 1322개는 원본과
일치하지만 full runtime lease는 첫 조상 C:\의 기존 개별 계정 쓰기 allow 때문에 거부됐다.
Program Files의 protected DACL 및 그 아래 전용 폴더에는 동일한 allow가 관찰되지 않았다.
`work/helper-bootstrap-20261019-readonly-audit-02.json`은 읽기 **부분** 감사이며 실행 허가가
아니다. 기존 Windows 권한/제품 source gate는 그대로다. 시험 설치본/전용 등록/CameraState는
보존 상태이며 제거/보존 선택은 답변 대기다. helper/GUI/worker를 실행하지 않았다.

설계상 후속 검토는 상위 경로 교체 방지와 보호 디렉터리의 권한 상속 경계를 구분하는 것이다.
[보호된 DACL](https://learn.microsoft.com/en-us/windows/win32/secauthz/security-descriptor-control)은
상위 DACL의 상속 수정과 관계가 있으며,
[CreateFile 공유 제한](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew)은
delete/rename 등에 적용되지만 모든 속성·보안 설명자 변경을 막는 증명은 아니다. C:\ 권한만
이유로 전체 경로를 거부하는 기준을 재검토하되, 단순 예외 추가나 PC 전역 권한 변경은 하지 않는다.

현재 `scripts/build_protection.py`는 기존 패키지를 보존하고 새 helper를 실제 동결한다.
`scripts/protection_payload.py`가 빌드 전 PyInstaller **6.22.3**을 요구하고, 병합 전후의
onedir 구조/고정 `_protection`/x64 windowed/admin manifest와 제한된 Python archive를
읽어 검사한다. 실행·DLL 로드·UAC 없이 추출형/splash/다중 패키지/미검토 hook을 거부한다.
카메라/추론/GUI/Jev 모듈은 elevated helper에 필요하지 않으므로 수집에서 제외한다.

정확한 버전의 [onedir 경로 구성](https://github.com/pyinstaller/pyinstaller/blob/v6.22.3/bootloader/src/pyi_main.c)과
[Python DLL 로드](https://github.com/pyinstaller/pyinstaller/blob/v6.22.3/bootloader/src/pyi_dylib_python.c)를
읽어 실행 파일 옆 contents에서 DLL을 찾는 것을 확인했다. inherited onefile 경로 동작과
구분한다. 이 소스 검토/파일 형태 검사만으로 설치된 ACL, 서명/코드 인증, 모든 초기 DLL 검색/
환경 주입, 비정상 종료 복구나 개인정보를 검증했다고 간주하지 않는다.

실제 선택 후보는 `dist/protection-candidate-20261019-02/Protection`이다. 1321개 payload
해시와 추가 manifest(총 1322개 파일), 모델/비공개 파일 범위 및 helper 정적 검사를 확인했다.
빌드 보고서는 `PROTECTION-BUILD.json`. 메인 GUI/worker는 기존 후보를 복사했고 재동결하지
않았으므로 전체 최신 제품 빌드가 아니다. 관련 자동 검사 634개/54.19초, exit 0.

사용자는 별도로 고정 위치 시험 설치/읽기 전용 owner·쓰기 권한 점검/제거를 승인했다.
설치·제거 UAC 외 helper 실행이나 정책/카메라 활성화 승인이 아니다. CameraState를 보존한다.
실제 각 단계 결과는 `work/helper-bootstrap-20261019-*.json`에 저장하며 결과 없는 단계를
완료로 취급하지 않는다. 아래는 이 후속 빌드 전의 첫 소스 구현 이력이다.

## 첫 소스 구현 이력

사용자는 관리자 보호 폴더의 전용 도우미를 카메라 시작 때만 UAC로 실행하는 **코드 구조**를
승인했다. 서비스·드라이버·자동실행은 추가하지 않는다. 실제 설치·승격·규칙 생성·촬영은 이
승인에 포함되지 않는다. 기존 촬영/native gate와 새 helper gate를 유지하며 제품 완료가 아니다.

## 구현한 경계

- GUI의 `ProtectedCameraSession`은 기존 cancellation/latest-only/250ms freshness 구조를
  재사용한다. WFP·프로필·카메라 작업자는 별도 `ProtectionOwner`의 로컬 CameraSession이
  소유한다. GUI/Jev를 승격하지 않는다. 진단 세션을 원격 촬영으로 변환할 수 없다.
- 요청은 임시 session nonce·순번·START(camera 0–10)/POLL/STOP뿐이다. 임의 실행 파일,
  작업 폴더, SID, 필터 ID, 삭제 명령을 받지 않는다. 요청 256B/응답 4096B 제한, 중복 필드/
  순서·nonce 불일치 거부, 기존 숫자 관찰값 decoder를 사용한다. 영상/화면/키/문서값은 없다.
- 기존 peer-pinned local pipe를 재사용한다. 진단 기본 한도 512B는 그대로이며 카메라 채널만
  명시적으로 4096B를 사용한다. 이름·nonce만으로 인증했다고 간주하지 않는다.
- `ProtectionPeer`는 살아 있는 process handle/생성 시각/OS pipe PID와 토큰을 재검사한다.
  같은 사용자·로그인 SID·Windows 세션의 medium 비관리자 GUI와 high 관리자 helper만
  짝지을 수 있다. 다른 계정의 관리자 암호를 넣는 승격은 지원하지 않는다. 토큰 검사는 실행
  코드 인증의 대안이 아니다.
- `ProtectedRuntime`은 OS Known Folder의 고정 `Program Files/GazeMouse/Protection`과
  형제 `CameraState`를 사용한다. 사용자 경로/환경변수를 설치 위치로 받지 않는다. 루트부터
  핸들을 잡고 reparse/type/hardlink·소유자·DACL을 검사하며, 실행 파일/의존 파일과 디렉터리의
  write/delete sharing을 열지 않은 핸들을 유지한다. untrusted write allow, null DACL,
  알 수 없는 ACE/조회 실패는 거부하며 권한을 자동 수정하지 않는다.
- launcher는 명시적인 비저장 승격 요청 동의 및 세 gate를 통과해야 고정 EXE에만 `runas`를
  요청한다. 반환 process handle의 실제 image를 확인하고 pipe peer를 대조한다. UAC 취소나
  인증 실패에 다른 경로나 일반 실행으로 우회하지 않는다. 실제 Windows 승인은 별개다.
- helper는 worker 생성 전에 OS 경로 기반 최소 환경을 새로 만든다. ambient API 키/proxy/
  Python 경로를 worker에 복사하지 않는다. 단, Shell/UAC/동결 bootloader가 **초기부터**
  환경 주입에 안전함을 이 Python 처리만으로 증명한 것은 아니다.
- EOF/잘못된 명령/peer 종료/5초 수신 기한 초과에 기존 whole Job → 소유 정책 → pipe →
  프로필/RX 정리를 요청한다. STOP은 정리 확인 뒤에만 완료 응답을 보낸다. 모호한 정리는
  소유자를 보존하며 finally가 자동 재시도하지 않는다. helper는 이 경우 임의 삭제/종료 대신
  자원을 보유하고 대기한다. 관리자 복구·사용자 통지/재시작 절차의 완성은 별도 남은 작업이다.

Win32 계약은 [Known Folders](https://learn.microsoft.com/en-us/windows/win32/shell/known-folders),
[handle 기반 보안 조회](https://learn.microsoft.com/en-us/windows/win32/api/aclapi/nf-aclapi-getsecurityinfo),
[Shell 실행](https://learn.microsoft.com/en-us/windows/win32/shell/launch)을 참조했다.

## 빌드/설치 소스만 준비

`scripts/build_protection.py`는 검토된 기존 패키지를 새 dist/…/Protection에 복사하고 별도
`GazeMouse-Protection.exe`/`_protection` 의존 폴더를 만든다. 기존 GUI/worker/모델/고지를
덮어쓰지 않는다. `--uac-admin`은 도우미에만 지정한다. `scripts/installer-protection.iss`는
별도 admin 설치이며 고정 Program Files 위치 외 경로와 기존 폴더 덮어쓰기를 거부한다.
Run/아이콘/서비스/드라이버/자동실행 등록이 없고 CameraState 복구 증거를 자동 삭제하지 않는다.
기존 사용자 권한 GUI 설치본의 `PrivilegesRequired=lowest`는 바꾸지 않았다.

이번에는 builder를 모의 실행하고 가짜 실행 파일의 설치본을 **컴파일만** 했다. 실제 helper
동결/새 배포물 생성·설치·제거·승격·ACL 변경·WFP·촬영 시험이 아니다. 이전 EXE/ZIP/설치본에는
이번 소스가 들어 있지 않다. 이 문서의 설명을 새 실행 권한으로 사용하지 않는다.

## 남은 활성화 조건

1. 동결 bootloader/DLL/environment 경계와 실제 설치 후 보호 ACL/업데이트·제거 확인.
2. helper/GUI 강제 종료, 고아 worker/비영구 WFP의 인증된 복구 및 BFE 순간 공백 근거.
   이전 JSON의 ID나 표시 이름을 삭제 권한으로 사용할 수 없다.
3. 승인받은 새 native 실행에서 lifecycle/개인정보를 검증하고 기존 두 gate 및 새 helper
   gate를 별도 검토한다. 녹색 모의 검사나 사용자 동의로 gate를 비우지 않는다.
4. 실제 카메라·보정·입력·44px 정확도/지연/fps·Jev 비교·10분 읽기 및 배포 합격 기준.

`network_privacy_verified`와 release readiness는 여전히 false다. 임의 완료율을 부여하지 않는다.

# 카메라 작업자 전용 임시 차단 설계

## 보호 도우미 구조 승인 및 첫 소스 구현 (2026-10-19)

관리자 보호 폴더의 고정 도우미를 카메라 시작 때 UAC로 실행하는 코드 방향을 사용자가 승인했다.
GUI→bounded control pipe→별도 CameraSession owner 소스 연결, mixed-integrity peer 대조,
read-only protected-runtime lease, 별도 builder/admin installer를 추가했다. 실제 설치·승격·
규칙·촬영 승인은 아니며 새 helper gate와 기존 두 gate를 유지한다. 아래의 '구조 답변 대기'는
과거 상태다. bootstrap/실제 trusted install·owner 사망/고아 복구·BFE 무공백/원래 실사용은
미완료다. 상세 권한/검증 경계는 [PROTECTION-HELPER.md](PROTECTION-HELPER.md)를 따른다.

## BFE 서비스 변경 감시 (2026-10-19)

제품 CAPTURE의 native factory 뒤에서 WindowsBfeMonitor를 만들고 worker 준비 전에
읽기 전용 감시를 시작한다. 서비스는 고정 BFE이고 SCM CONNECT/서비스 QUERY_STATUS만
요청한다. OpenSCManagerW/OpenServiceW/QueryServiceStatusEx/CloseServiceHandle 및
SubscribeServiceChangeNotifications/UnsubscribeServiceChangeNotifications만 바인딩한다.
서비스 제어/설정/설치와 WFP/전역 옵션 쓰기는 이 모듈에 없다.

실제 관찰에서는 최초 RUNNING(8) 알림이 등록 함수 반환 뒤에 도착했다. 새 정책/작업자 실행
전에 초기 알림(최대 1초)을 기다리고 새 RUNNING 조회의 generation이 안정된 뒤에만 arm한다.
이는 해당 런타임의 명시 handshake이며 모든 Windows가 언제 초기 알림을 주는지 보장하지 않는다.
초기 알림 부재/조회 오류/경합은 실패다. arm 뒤 0/RUNNING/미지 bit를 포함한 모든 알림은
이후 RUNNING 통보로 지우지 않으며 세션을 무효화한다. 콜백은 generation과 준비 신호만 갱신한다.
SCM/WFP/파일/대기 작업은 하지 않는다. unsubscribe는 콜백 밖에서 drain 후 핸들을 닫는다.
Python caller의 참조가 사라져도 native callback 수명이 끝나기 전에 GC되지 않도록 등록 전
강한 owner를 보존하고 unsubscribe 완료 뒤 해제한다. 무효 등록/해제 불확실성에는 보존한다.
[서비스 알림 계약](https://learn.microsoft.com/en-us/windows/win32/services/subscribeservicechangenotifications),
[해제 시 콜백 종료 대기](https://learn.microsoft.com/en-us/windows/win32/services/unsubscribeservicechangenotifications).

worker의 suspended/running 검증 전후에 감시 lease를 확인하므로 관찰한 변경은 resume/queued
관찰 발행을 거부하고 기존 Job/규칙 정리를 따른다. 모니터는 Session 소유로 worker 종료 뒤
해제한다. 해제 불확실성에는 콜백 소유 세션을 보존하고 재시작을 막는다. 수동 재시작에서도
같은 소유자 보존을 적용했다. callback 빈도/OS 전달 시점·BFE 중단 사이의 보호 공백이나
owner 사망 후 인증된 고아 정리 문제를 해결한 것은 아니다. 실제 BFE 중단 시험은 하지 않는다.

최종 관련 529개/13.42초와 실제 읽기 전용 등록·짧은 관찰·해제 259ms가 통과했다.
SCM의 mock change와 정상 native 읽기를 실제 서비스 중단/카메라 개인정보 증거로 혼동하지 않는다.
두 activation/capture gate는 그대로다. 관리자 보호 helper의 코드 구현 방향은 사용자 확인
대기이며 설치/권한 상승/실제 WFP·촬영 권한은 별개다. [구체적 범위](VALIDATION.md).

## 제품 실행 경로 source 연결 (2026-10-19, native/capture gate 유지)

진단-only 단계를 넘기 위해 실제 CameraSession CAPTURE의 소스 호출 경로를 연결했다.
fresh workspace의 ProtectedPolicyJournal/비영구 native factory → prepare_policy →
activate_policy → 기존 관찰/시간 제한 loop → whole Job 정지/소유 정책 제거 → reader/pipe
정리 → codec close → profile/RX 정리다. 기본 start/AUTOMATIC은 촬영 경로의 대안이 아니다.
차단 점검/기존 합성 세션은 모드를 바꾸거나 촬영으로 승격하지 않는다.

prepare 자체는 계속 inert다. 별도 activate는 정확한 NONPERSISTENT 정책의 PREPARED에서만
가능하고 ACTIVATING/ACTIVE 상태를 구분한다. 실행 직전 worker/필터/worker를 재확인하고,
실행 직후 token/owned Job/필터를 다시 확인한 다음 IPC reader를 시작한다. ResumeThread는
직전 count가 정확히 1이어야 하며 같은 held thread의 재시도는 거부한다.
[Windows ResumeThread 계약](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-resumethread).
외부 권한 있는 process가 개입하지 않았음을 독립 증명한 것은 아니다.

ACTIVE health는 실행 중인 동일 worker를 확인하고, 소실/오류에는 queued 유효 관찰보다
오류가 우선한다. 종료 요청도 관찰을 차단한다. 종료/정리 확인 실패는 소유자를 보존하고
Session의 finally에서 자동 정리 retry를 하지 않는다. reader가 남으면 worker와 임시
profile/RX도 보존한다. 전체 개인정보와 camera_capture_authorized의 집계 값은 false다.

현재 두 release gate는 그대로다. 일반 CAPTURE는 여전히 staging 전 거부되고, capture
gate만 비워도 native factory가 거부하며 작업자를 실행하지 않는다. 위 native 실행은 모의로만
확인했다. 새 프로필/권한/WFP/통신/추론/촬영·입력·관리자 요청을 실행한 결과가 아니다.
owner 사망/고아·BFE 공백·trusted source/저장소/권한·사용자 동의/관리자 실행과 원래 실사용/
출시 기준은 남는다. 활성화를 위해 임의로 gate를 비우지 않는다. 아래는 이전 단계 이력이다.

## 실제 webcam-only localhost 소유 정책 시험 통과 (2026-10-19)

사용자가 준비된 제한 범위를 명시 승인해 원래 지정한 10월 17일 포터블 02로 한 번
실행했다. 관리자 PID 14748은 exit 0, 시험은 2182ms/실패 0/passed=true다.

- 호스트 localhost baseline과 카메라 전용 토큰/Job, 네 규칙 readback·health가 통과했다.
  카메라 작업자는 정지 상태이며 별도 helper만 고정 합성 문자열을 사용했다.
- TCP IPv4/IPv6는 각각 access_denied/10013이다. UDP IPv4/IPv6는 sent 반환이지만
  네 경로 각각 살아 있는 owner의 정확한 CONNECT 필터 drop 1개가 확인됐다. UDP 반환
  자체를 차단 증거로 쓰지 않았고 다른 필터·주소·시간·SID로 대체하지 않았다.
- helper → camera Job → 소유 WFP/handles/pipes → RX/profile 정리를 확인했다.
  원래 관리자 owner의 protected journal 검증과 OS 관찰에서 mapping/storage/시험 SID
  ACL은 absent, 일치/상속 ACE 0개, cleanup_owner_retained=false다.
- 원본과 사본 보고서 SHA256은
  `105c2c5de7624d2871425ff61e8f69f286ce8045c06597fb0a4c35a7cb37b314`다.
  `work/worker-policy-trial-localhost-20261019-01/report.json`,
  `work/localhost-policy-admin-20261019/trial-report.json`, `verification.json`.

시험 복사본/증거 파일은 보존했다. 기존 방화벽·전역 옵션·원본 권한은 바꾸지 않았고
촬영/추론/Jev/입력/외부 주소도 사용하지 않았다. 아래 준비 절차의 실제 한 번은 완료했으므로
이유 없이 반복하지 않는다. 외부/대리 경로·owner 사망/BFE 복구·신뢰 실행 경로·실제
시선 기준은 남았으며 전체 privacy/activation/출시 false와 카메라 차단을 유지한다.

## 카메라 전용 권한의 localhost 정책 대조 준비 (2026-10-19)

기존 도구의 별도 `-AllowLocalhostPolicyTrial`은 외부 IPv6 경로 없이 소유 정책을 대조할
준비다. 위의 명시 승인 후 실제 한 번은 완료했다. 아래는 설계·재현 범위이며 기본 inert 및 기존
public 시험의 권한을 이 모드로 자동 확대하지 않고, 두 통신 모드의 혼용을 거부한다.

- 새 webcam-only profile·새 runtime copy RX·그 SID 전용 비영구 규칙 4개를 사용한다.
  제품 CameraWorker는 끝까지 suspended이며 resume/촬영/MediaPipe/입력은 없다.
- 기존 `LoopbackSocketProbe.cs`만 같은 SID의 별도 owned Job에서 실행한다. 목적지는
  고정 `127.0.0.1`/`::1`의 호스트가 선택하고 baseline을 확인한 TCP/UDP 포트다.
  UDP 내용은 고정 합성 문자열이며 외부 주소·DNS 질의·Jev·사용자 데이터는 없다.
- helper 전체 Job 종료 후 bounded stdout만 읽고 원문은 저장하지 않는다. parent는 기존
  WindowsCameraProcess가 닫은 child pipe ends를 재사용하지 않는다.
  [Windows 파이프 종료 계약](https://learn.microsoft.com/en-us/windows/win32/ipc/pipe-handle-inheritance).
- 현재 살아 있는 정책의 전체 소유 inventory를 조회 앞뒤로 대조하고, 새 SID/시간/목적지/
  포트/프로토콜/송신 방향/loopback과 가족별 정확한 CONNECT filterId가 일치하는 기존
  classify-drop만 증거로 인정한다. 다른 필터·capability drop·연결 성공을 통과시키지 않는다.
  조회 뒤 목록도 정확히 네 개·tuple·고유 ID/계층·동일 SID인지 재검증하며 set 비교가
  중복이나 잘못된 자료형을 지우도록 두지 않는다. 유효한 목록의 순서 변경은 허용한다.
  [차단 기록의 filterId/방향/loopback 필드](https://learn.microsoft.com/en-us/windows/win32/api/fwpmtypes/ns-fwpmtypes-fwpm_net_event_classify_drop2).
- 기존 helper → camera Job → 소유 정책/handles/pipes → RX/profile 정리 순서를 따른다.
  종료/정리가 불확실하면 소유 객체와 증거를 보존한다. 전역 기록·기존 방화벽·루프백 예외는
  바꾸지 않는다. 기본 패키지는 `dist/portable/native-preview-20261017-02/GazeMouse`다.

승인한 경우에만 관리자 PowerShell에서 한 번 실행한다.

```powershell
& "<gaze-mouse 폴더>\scripts\check-worker-policy-trial.ps1" -AllowSuspendedWorkerTrial -AllowLocalhostPolicyTrial
```

관련 모의 565개와 C# 컴파일/잘못된 포트 거부, isolated stdlib CLI만 확인했다. 실제 정책/
통신 효과가 아니며 전체 `network_privacy_verified=false`, factory/촬영 gate를 유지한다.
이 제한 시험도 외부 경로·대리 통신·owner 사망/BFE 장애·신뢰 소스·실제 시선 기준을
대체하지 않는다. 같은 과거 시험이나 설정 변경을 승인 없이 반복하지 않는다.

## 제한 통신 시험 실제 결과 (2026-10-08, IPv4 확인·IPv6 미확인)

사용자가 아래 새 통신 범위를 명시 승인했고 관리자 실행을 수행했다. 실제 netsh가
PUBLIC_CLASSIFY_DROP을 출력하는 것을 관찰해 SDK label과 이 정확한 label만 인식하도록
수정했다. SID/filterId·가족·시간/목적지·native owner 검사는 완화하지 않았다. 수정 후
IPv4 TCP/UDP 각각 소유 CONNECT drop 1개를 확인했고 helper/카메라 Job·정책/profile/RX
정리도 통과했다. 그러나 IPv6는 code 3·기록 0, 전체 passed=false다. 현재 IPv6 기본 경로가
없음은 읽기 전용으로 확인했다. 네트워크/전역 수집 설정은 변경하지 않는다. code 3의
정확한 소켓 오류나 IPv6 차단을 입증한 것은 아니다. 최종 집중 모의 524개 통과.
IPv4 단일 정상 경로 관찰을 전체 개인정보·추론·복구/실사용/출시 합격으로 확대하지 않는다.
factory/촬영 gate·network_privacy_verified=false와 증거 copy·보고서/보호 기록을 유지한다.
[원본 결과/해시와 남은 경계](VALIDATION.md).

## 카메라 없는 소유 규칙 통신 시험 (2026-10-08, 승인된 도구)

`check-worker-policy-trial.ps1`에 별도 `-AllowNetworkPolicyTrial`을 추가했다. 기존
`-AllowSuspendedWorkerTrial`만 쓰면 통신하지 않는다. 새 옵션의 현재 실제 결과는 위와 같다.
다음 명령은 이미 수행한 시험의 재현용이며, 이유 없이 다시 실행하지 않는다.

새 범위에 명시적으로 동의한 뒤 관리자 PowerShell에서만 사용하는 명령:

```powershell
& "<gaze-mouse 폴더>\scripts\check-worker-policy-trial.ps1" -AllowSuspendedWorkerTrial -AllowNetworkPolicyTrial
```

- 새로운 capability-free profile·copy RX·exact SID 비영구 규칙 4개와 정지 카메라 owner를
  준비한다. 카메라 EXE는 계속 정지시키고 별도 .NET socket helper만 같은 SID의 owned Job에
  넣어 실행한다. 원본 ACL/기존 방화벽/전역 이벤트 수집 설정/loopback 예외는 변경하지 않는다.
- 고정 1.1.1.1 및 2606:4700:4700::1111에 각각 TCP 443 연결 시도와 UDP 53의 고정
  example.com A 질의만 보낸다. 개인정보/HTTP/TLS/카메라/MediaPipe/Jev/마우스 입력·격리 밖
  baseline은 사용하지 않는다. helper가 보호되지 않으면 성공 응답이 생길 수 있으므로
  이 명령 자체가 차단 성공을 보장하지는 않는다.
- 기존 이벤트를 helper 경로/목적지/프로토콜/포트/최근 시간으로 읽고 exact SID·outbound/
  non-loopback·실제 소유 CONNECT filterId를 요구한다. native inventory를 query 전후 검증한다.
  수집이 꺼졌거나 기록이 없으면 자동 활성화하지 않고 미확인으로 실패한다. capability drop이나
  다른 규칙의 거부, timeout만, IPv6 경로 부재/일반 오류는 소유 규칙의 차단 합격이 아니다.
- 각 helper whole Job 종료 → handles/pipes 정리를 확인한 뒤에만 카메라 Job/공유 정책/
  copy RX/profile을 정리한다. helper 종료 불확실성에는 카메라 owner/정책/profile/RX까지
  보존한다. 정상 네 probe와 보호 journal/정리가 모두 통과해야 제한 시험의 passed가 true다.
  이전 보고서·보호 기록을 다른 process의 삭제 권한으로 사용하지 않는다.

연결 당시 집중 모의 517개 이후 표기 수정의 최종 524개를 통과했다. 실제 결과는 위와 같고 전체
`network_privacy_verified=false`와 factory/촬영 gate는 유지한다. DNS 서비스 대리/IPC 중계·
다른 경로/비정상 종료·고아 복구/source·runtime 신뢰/촬영·시선·설치/출시 검증은 별개다.
시험 copy·보고서/보호 journal은 보존하고 불확실한 잔여물을 임의 삭제하지 않는다.
[검증 기록](VALIDATION.md).

## 승인된 프로필·필터 전용 시험 도구 (2026-10-07)

사용자가 **새 시험 프로필과 해당 SID 규칙 4개의 생성·정리만** 별도로 승인했다.
`scripts/check_policy_trial.py`와 `scripts/check-policy-trial.ps1`은 이 범위의 전용 진입점이다.
앱 native factory를 해제하거나 GUI에서 주입 API로 우회하지 않는다. 실제 촬영·추론·
통신 시험, worker/Job 실행, ACL·기존 방화벽 규칙·전역 WFP 옵션 변경은 포함하지 않는다.

관리자 PowerShell에서, 이 제한된 시스템 변경을 승인한 경우에만 실행한다.

```powershell
& .\scripts\check-policy-trial.ps1 -AllowTemporaryProfileFilters
```

새 `work/profile-filter-trial-<random>/`만 생성한다. 기존 증거/프로필/SID/GUID를 입력받지
않으며 관리자 권한이 없으면 profile/DPAPI/WFP 작업 전 거부한다. 기존 base Python으로
`-I -S` 시작하여 sitecustomize·editable hook을 실행하지 않는다. 작업 순서는 다음과 같다.

1. capability 없는 fresh profile 생성 → held SID로 in-memory 소유 plan 작성.
2. DPAPI append 기록 flush → engine/transaction → SID 한정 규칙 4개 추가.
3. native identity를 **commit 전과 후** 대조. commit 전 불일치는 transaction abort.
4. 이 owner의 ID·네 GUID·태그·SID·layer·조건을 대조하여 명시 삭제/부재 확인 →
   sublayer 제거/부재 확인 → engine 종료 → 보호 기록 읽기 → profile 제거.

첫 WFP 호출 전에 profile 보존을 설정하고, 소유 정책 정리가 확인된 뒤에만 제거를 허용한다.
취소·실패 중 정리가 불명확하면 profile과 보호 기록을 보존한다. 강제 프로세스 종료 때는
비영구 규칙이 남을 수 있다. 이 도구는 파일을 복구/삭제 권한으로 사용하거나 다른 process의
고아 객체를 자동 정리하지 않는다. `report.json`의 `passed`는 제한된 생성/대조/정리만 의미한다.
`network_privacy_verified`는 성공하더라도 **false**이며 카메라 차단을 해제하지 않는다.

이후 사용자의 실제 관리자 실행에서 첫 규칙이 0x8032002E(context/layer 호환 오류)로
실패했고 rollback/owned cleanup/profile 삭제를 확인했다. built-in ALE `rawContext`에
무작위 nonce를 넣던 것을 **0**으로 수정했다. 전체 소유 nonce는 providerData에 그대로
유지하며 GUID/ID/tag/SID/layer/조건 대조를 생략하지 않는다.
[ALE context 정의](https://learn.microsoft.com/en-us/windows/win32/fwp/filter-context-identifiers).
context 수정 뒤 사용자 재실행에서 4개 Add가 성공했다. 하지만 commit 전 sublayer 소유
대조에서 실패했고 정상 rollback/profile 삭제만 확인했다. 당시 보고서에 불일치 항목이 없어
그 단계에서는 원인이 미확정이었다. anonymous `mismatched_fields`/`sublayer_readback`을 추가해 집중 모의
279개를 통과했다. GUID/SID/nonce/포인터는 내보내지 않으며 검사를 완화하지 않는다.
세 번째 상세 결과에서 weight만 요청 65535/반환 65534로 달랐고 key/flags/provider/tag는
일치했다. commit 전 abort/owned cleanup/profile 제거 확인 true, 40ms이며 원본/보호 기록을
보존했다. 생성 요청과 정확한 대조에 같은 명시 `SUBLAYER_WEIGHT=0xFFFE`를 사용하도록
수정했다. 임의 반환값 채택·허용 범위 확대는 하지 않으며 다른 weight는 계속 거부한다.
이 기기의 관찰값을 사용한 수정이지 모든 Windows의 정규화나 arbitration 안전성 보장은 아니다.
집중 모의 283개/2.02초와 Ruff·155개 포맷 검사 통과. 수정 후 같은 관리자 명령의 새 실제
결과가 필요했다. 다음 네 번째 실행에서는 sublayer 대조를 통과한 뒤 개별 필터 header의
`camera_policy_filter_ownership_mismatch`로 중단했다. 4개 Add, commit 전 abort/owned cleanup,
profile 제거 확인 true, 39ms. 실제 적용·차단 성공으로 취급하지 않는다.
`FilterReadback`/`filter_readback`에 전체 header의 익명 비교와 모든 불일치 항목을 추가했다.
GUID/ID/SID/nonce/포인터/태그 원문은 기록하지 않으며 기대값·소유 검사·SID 조건 검사는 유지한다.
조건 내용은 header 전체 통과 뒤에만 읽는다. 집중 모의 286개/2.05초와 Ruff·155개 포맷 통과.
이후 다섯 번째 결과에서 header의 flags만 64/0x40으로 달랐다. Microsoft SDK의 INDEXED
정의와 조회 최적화 설명을 확인해 생성 시 명시 요청하고 정확히 같은 값으로 대조하도록 수정했다.
0/64 선택 허용·masking은 하지 않는다. 다른 bit/소유·SID 조건 불일치는 계속 거부한다.
이전 header 실패에서는 조건의 SID 내용 검사를 진행하지 않았으므로 전체 조건 합격으로 세지 않는다.
집중 모의 298개/2.09초와 Ruff·155개 포맷 통과. 이전 0 요청의 실패와 명시 INDEXED의 전체 수명,
11가지 다른 flags/혼합값의 삭제 거부를 검증했다. 해당 수정 단계에서는 실제 시스템 시험을
추가 실행하지 않았다. 이후 사용자 여섯 번째 관리자 결과가 **passed=true**, failures 0,
104ms로 통과했다. fresh profile, 규칙 4개 Add/commit 전후 전체 대조·commit/소유 삭제 및
부재 확인·engine 종료, 보호 journal COMPLETE 읽기·profile 제거를 실제로 확인했다.
원본과 보호 기록을 보존했으며 같은 제한 시험의 반복 요청은 종료한다.
worker/실제 통신/촬영은 사용하지 않았고 network_privacy_verified=false다. 생성 성공을
차단 효과·작업자 실행 중 보호·강제 종료/고아 복구·BFE 장애·개인정보 합격으로 확대하지 않는다.
새 worker/통신/촬영 native 범위는 별도 승인 후 진행하며 앱 factory/촬영 gate를 유지한다.
[정의·원본 해시·성공 범위](VALIDATION.md).
기존 취소 launch의 `.cancelled` marker는 유지하고 새 출력 이름을 사용한다.
[실행 상태와 검증 기록](VALIDATION.md).

## 이전 코드 구현 범위

2026-10-04 설계/모의 검증 승인 이후 2026-10-07 Windows 연결 **코드 개발**을 진행했다.
실제 WFP 필터 추가·삭제, 프로필/ACL/Job 정책 변경, 촬영·MediaPipe·통신 시험은 하지 않았다.
native 차단 어댑터·대기 worker 계약·보호 기록 코드는 구현했지만 **native factory는 차단**하며
`CameraWorker.prepare_policy`에 준비/오류 정리를 연결했지만 GUI/CameraSession/기존 진단
CLI에 실제 정책 활성화 경로를 연결하지 않았다.
촬영 차단을 해제하지 않고, EXE/ZIP 재빌드·설치·Git 작업도 하지 않는다.

## 선택한 방향과 수명 위험

처음 검토한 dynamic 세션은 엔진 세션 종료/소유자 프로세스 종료 시 해당 객체가
자동 삭제된다. 따라서 복구 감시 없이 정리하기는 쉽지만, 소유자가 먼저 종료되면
작업자 종료보다 필터 삭제가 앞설 수 있다. heartbeat나 정상 종료 순서, owned Job의
kill-on-close만으로 이 OS 정리 순서를 증명했다고 취급하지 않는다.
[Microsoft WFP 객체 수명](https://learn.microsoft.com/en-us/windows/win32/fwp/object-management).

이에 **비영구(static) 필터를 작업자 종료 확인 후 명시적으로 제거하는 방식**을
다음 네이티브 구현의 후보로 선택한다. static 필터는 엔진 세션 종료만으로 없어지지
않고, 명시적 삭제/BFE 중단/시스템 종료까지 남는다. persistent 플래그·자동 시작
서비스·예약 작업·드라이버 설치는 사용하지 않는다. BFE 중단/재시작 중의 보호는
아직 별도 과제이며, static 선택만으로 모든 장애에서 안전하다고 주장하지 않는다.
[수명 구분](https://learn.microsoft.com/en-us/windows/win32/fwp/object-management).

| 상황 | dynamic 비교 모형 | 비영구 명시 정리 모형 |
| --- | --- | --- |
| 정상 종료 | 작업자 종료 확인 → 세션 종료 | 작업자 종료 확인 → 소유 필터 삭제 → 부재 재조회 → 세션 종료 |
| 작업자 종료 미확인 | 필터/세션 소유자를 보존하고 정리 실패 | 동일하게 보존, 필터 삭제 금지 |
| 소유자 강제 종료 | 필터가 사라져 보호 공백 가능 | 필터가 남아 정리 필요; BFE 중단/우회까지 증명한 것은 아님 |

강제 종료 시 남은 필터는 **새 시험용 프로필 SID만** 대상으로 해야 한다. 기존 앱,
GUI/Jev, 사용자 전체, 모든 AppContainer를 대상으로 하지 않는다. 프로필을 재사용하지
않고 고아 객체 정리 전에는 해당 세션을 완료로 표시하지 않는다. 실제 static 필터도
방화벽 계층의 시스템 변경이므로 실행 전 범위와 강제 종료 후 정리 부담의 별도 승인을 받는다.

## 제한된 필터 범위

하나의 fresh root AppContainer SID에 대해 아래 네 authorization layer만 계획한다.
`PackageBlockFilter`는 `ALE_PACKAGE_ID/FWP_SID/EQUAL/BLOCK`을 고정하며 주소·포트·
프로토콜 예외를 제공하지 않는다. IPv4/IPv6 또는 loopback을 일부러 제외하지 않는다.

- `ALE_AUTH_CONNECT_V4`, `ALE_AUTH_CONNECT_V6`: 새 송신 연결/흐름.
- `ALE_AUTH_RECV_ACCEPT_V4`, `ALE_AUTH_RECV_ACCEPT_V6`: 새 수신 연결/흐름.

CONNECT는 TCP connect와 새 목적지 UDP/비오류 ICMP 송신, RECV_ACCEPT는 TCP accept와
새 peer의 unicast UDP/비오류 ICMP 수신에 적용된다. 이 설명은 계획한 layer의 범위이며
DNS 서비스 대리 요청, IPC/로컬 프록시, multicast/broadcast, 이미 열린 흐름,
권한 있는 다른 프로세스의 중계까지 네 가지 필터가 모두 막는다는 뜻은 아니다.
이 경로들은 실제 격리/통신 검증에서 따로 확인해야 한다.
[ALE layer 동작](https://learn.microsoft.com/en-us/windows/win32/fwp/ale-layers).

ALE_PACKAGE_ID의 값은 AppContainer SID이고 위 layer들에서 지원된다.
[조건 정의](https://learn.microsoft.com/en-us/windows/win32/fwp/filtering-condition-identifiers-),
[layer별 조건](https://learn.microsoft.com/en-us/windows/win32/fwp/filtering-conditions-available-at-each-filtering-layer).
root SID의 일곱 DWORD 형식만 받고, All Application Packages/Restricted Application
Packages·capability/user SID·child profile·비정규 표기를 거부한다. 형식 검사는 실제 토큰/
새 프로필/동일 사용자/실행 소스 신뢰 증명이 아니다.
[Microsoft의 AppContainer SID 설명](https://devblogs.microsoft.com/oldnewthing/20220502-00/?p=106550/).

## 승인된 정지 작업자·규칙 시험 (2026-10-08, 정상 inert 수명 실제 합격)

사용자 관리자 실행이 passed=true, failures 0, 1188ms로 통과했고 원본 보고서를 대조했다.
실제 제품 prepare 경로의 정지 작업자 token/owned Job·필터 4개·적용 전후 대조·inert health,
Job 종료 → 정책 부재/engine 정리 → handles/pipes 닫기 → copy RX/profile 제거와 보호 journal
확인이 통과했다. 해당 mapping/storage/시험 루트 DACL도 부재를 관찰했다. 정상 수명만 확인한
결과이며 resume/실제 통신/촬영은 없다. 같은 시험을 반복할 필요는 없다.
[원본 보고서·해시 및 남은 경계](VALIDATION.md).

사용자가 fresh profile·새 시험 복사본 RX·해당 SID 규칙 4개와 실제 작업자 준비/정리를 승인했다.
아래 한 줄은 이미 통과한 시험의 재현 명령이다. 기존 profile-only 시험과도 구분한다.

```powershell
& "<gaze-mouse 폴더>\scripts\check-worker-policy-trial.ps1" -AllowSuspendedWorkerTrial
```

기존 base Python을 `-I -S`로 실행하고 제3자 모듈이나 editable hook 없이 제품 소스를 불러온다.
기본 패키지는 `dist/upstream-licenses-preview-20261004/GazeMouse`다. 기존 worker EXE를
새 copy로 복사하되 CREATE_SUSPENDED 상태로 생성할 뿐 그 코드나 MediaPipe를 실행하지 않는다.
현재 제품 소스의 `CameraWorker.prepare_policy`가 새 exact SID·비영구 owner를 대조하고
inert health를 확인한다. resume/IPC reader/촬영/추론/통신/입력은 요청하지 않는다.
내부 보유 스레드와 token/Job 확인은 다른 관리자에 대한 독립적인 OS 정지 증명이 아니다.

whole Job 종료 확인 → 소유 필터 삭제/부재·sublayer/engine 정리 → handles/pipes 닫기를
제품 경로로 수행한 뒤에만 copy RX·profile을 제거한다. 보호 journal COMPLETE와 해당 잔여물
읽기 전용 관찰도 성공 조건이다. 원본 ACL/기존 방화벽/전역 WFP 옵션/루프백 예외를 변경하지 않는다.
단 한 번의 정상 수명 시험이지 실제 패킷 차단·추론 개인정보·비정상 종료/고아 복구 합격이 아니다.

`work/worker-policy-trial-<고유값>/report.json`과 보호 journal은 copy RX 디렉터리 밖에 두며
copy·보고서는 증거로 보존한다. 불확실한 정리는 profile/RX까지 보존하고 실패한다. 실패 시
임의 삭제/동일 객체 재사용/반복 실행을 하지 않는다. 이전 journal/JSON은 삭제 권한이 아니다.

모의 집중 384개, Ruff·157개 포맷, wrapper 문법/stdlib bootstrap 및 기존 패키지 읽기 전용
검증을 통과했다. 개발 환경의 비관리자 사전 검사 뒤 사용자 관리자 실행으로 위 정상 수명의
실제 성공을 확인했다. 독립적인 OS 정지 증명·실행 중 통신 차단/비정상 종료·고아 복구/촬영·
실사용은 미검증이다. 새 native 범위에는 별도 승인이 필요하고 제품 gate·기존 EXE/ZIP은
유지한다. [검증 기록](VALIDATION.md).

## 구현된 모형 계약

`TemporaryPolicyPreparation`은 **single caller·single session** 준비/정리만 담당한다.
수명은 enum으로 명시해야 한다. 생성만으로 native DLL이나 네트워크/장치를 사용하지 않는다.

1. 이미 생성되었지만 아직 suspended인 **owned worker**의 실제 토큰/SID·네트워크 권한 없음·
   loopback 예외 없음·원자적 Job 편입을 검증하는 어댑터 계약.
2. 해당 수명의 새 엔진 세션 → 명시 transaction → 네 개 필터 계획 → worker 재검증 →
   미커밋 filter ID/SID/layer 묶음 대조 → worker 재검증 → commit.
3. 적용 후 정확한 filter ID/SID/layer 묶음 재조회 → worker 재검증 → `prepared_inert`.
4. 정리 시 whole owned Job의 종료를 먼저 확인. 실패하면 필터와 owner를 보존한다.
5. static 모형은 소유 record를 재조회하고 transaction으로 삭제한 뒤 **부재 재조회**한다.
   부분 삭제/commit 응답 불확실/abort 실패/부재 조회 실패를 성공으로 숨기지 않고 retry owner를 보존한다.
6. 실패·중단에도 원래 예외와 정리 예외를 함께 보존한다. 준비 재사용/자동 재접속은 금지한다.

`FilterRecord`는 설계의 ID/SID/layer 영수증일 뿐 완전한 native FWPM_FILTER0 정의가 아니다.
실제 어댑터는 자신의 무작위 filter/sublayer GUID·플래그·조건 수·action·weight·owner를
별도로 기억하고 원본과 대조해야 하며, 다른 객체로 바뀐 ID를 지우면 안 된다. 조회 순서만
다른 것은 허용하지만, 다른 SID/layer/ID·누락·중복·비정상 record는 준비 성공으로 세지 않는다.
static 정리에서는 이미 없어진 소유 필터만 허용하고 다른 객체가 끼면 삭제 전에 중단한다.

보고서에는 SID·PID·경로·필터 ID·패킷/영상/요청 원문을 넣지 않는다. `filter_readback_verified`는
마지막 어댑터 영수증 대조 결과이지 실시간 필터 건강 상태가 아니다. `prepared_inert`에도
`camera_capture_authorized=false`, `network_privacy_verified=false`를 유지하며 resume 기능이 없다.
모의 세션 성공을 근거로 기존 `CAMERA_PRIVACY_BLOCK`을 비우지 않는다.

## Windows 연결 코드 (2026-10-07)

- `windows_policy_types.py`: WFP 최소 API 13개의 ABI binding. import/binding 자체가
  엔진을 열지 않는다. 구조 선언은 SDK 10.0.26100을 확인했고 기존 GCC/MinGW C 프로그램으로
  ctypes의 크기/offset/상수 30개를 대조했다. 실제 BFE 호출의 합격 증거는 아니다.
- `windows_camera_policy.py`: 계획한 네 layer와 exact root SID만 허용하며 fresh
  session/sublayer/filter GUID와 nonce metadata를 보존한다. transaction 안에서 소유 객체의
  GUID/ID/SID/layer/flags/provider/조건/action/weight를 대조하고 GUID로만 삭제한다.
  조회 메모리를 반환하고 잔여 필터·불확실 commit·journal 오류는 owner를 보존해 처리한다.
  공유 sublayer/전역 engine 옵션/기존 DACL/wildcard 삭제 API를 제공하지 않는다.
- `CameraLaunchMode.SUSPENDED`: 기존 `WindowsCameraProcess`의 별도 준비 모드다.
  기존 초기 토큰 검증 후에도 thread를 resume하지 않는다. held process/token/loopback 예외와
  **명시 owned Job handle**의 membership를 재검사하고, 종료 시 Job active process count 0과
  primary 종료를 모두 확인한다. 다른 privileged 프로세스의 resume까지 독립적으로 입증하는
  OS 관찰은 아니다. 기본 AUTOMATIC 경로는 기존 동작을 유지하며 실제 정책 준비에 쓰지 않는다.
- `camera_policy_journal.py`: 계획/commit 이전 ID 묶음/정리 완료 단계를 새 파일에만
  추가하고 flush/fsync한다. 같은 GUID 파일을 덮어쓰지 않고 partial 실패 기록을 보존한다.
  현재 사용자 DPAPI·도메인/세션 entropy·내부 digest 보호와 읽기 schema/scope/chain 검사
  코드를 추가했다. 기록에는 UI 이름/영상/얼굴/입력값/키가 없으며 일반 진단과 구분한다.
  API signature/UI 금지 flag/메모리 해제는 **모의 검증만** 했고 실제 DPAPI를 호출하지 않았다.
  [DPAPI 보호](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata),
  [복호화/무결성 조건](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptunprotectdata).

보호 기록은 **native 객체 삭제 권한이 아니다**. DPAPI는 같은 사용자로 실행되는 다른
프로세스로부터 앱 실행 소스를 인증하지 못하고, 전체 기록 삭제/rollback도 감지하지 못한다.
경로 lstat/파일 대조는 hostile rename 경합이나 trusted DACL의 증명이 아니다. fsync 호출
검증도 전원 중단 내구성 시험이 아니다. source/runtime 신뢰와 독립 native 객체 대조를
완성하기 전에는 기록 파일에서 계획을 복원해 자동 삭제/재개하지 않는다.

초기 모의 어댑터 + 실제 owner 메서드/임시 기록 파일 회귀 312개에 이어, 아래 작업자 연결과
기존 mock session/IPC/CLI/offscreen UI를 포함한 집중 호환성 **449개**를 통과했다.
실제 Windows 프로세스/Job 시험 11개는 명시 제외했다. native activation과 촬영 gate는
유지하고 preparation에는 resume API가 없다. EXE/ZIP 재빌드/설치/Git 작업도 하지 않았다.
[세부 검증과 해시](VALIDATION.md). 이전 1377개 전체 회귀는 이번 변경 전 자료다.

## 작업자 연결·오류 정리 (2026-10-07)

`CameraWorker.prepare_policy(engine)`는 같은 profile의 아직 사용하지 않은 비영구 owner만
받는다. 시작/준비를 한 lifecycle lock으로 직렬화하고, SUSPENDED launch 뒤 기존 preparation
transaction을 연결한다. 준비 모드에는 IPC reader·startup deadline·관찰값 발행·resume이 없다.
준비 transaction의 필터를 commit 전후 모두 대조한다. 적용 전 조회가 끝난 뒤에도 작업자
identity/정지 상태를 재검증하여 취소·변경 상태에서 commit하지 않는다. 이 연결의 집중 모의
318개를 통과했지만 수정된 worker 경로를 실제 Windows에서 실행한 증거는 아직 없다.
기존 `start()`는 정상 자동 실행 계약을 유지하지만 준비 owner를 capture로 바꾸지 못한다.

`check_health()`는 준비된 상태에서 worker → 필터 → worker를 재조회한다. 소실/조회 실패나
worker 변경이면 whole Job 정지를 먼저 요청하고, 성공한 뒤에만 필터/engine/Job/thread/pipe를
정리한다. 결과는 오류로 latch하며 재연결/자동 재시작하지 않는다. 정리 실패는 owner를
보존하고 다음 명시적 close에서만 다시 시도한다. sublayer 삭제 단계의 내부 transaction도
다음 retry 전에 abort한다. 점검 사이의 BFE 중단 보호 공백이나 실제 응답 시간은 미검증이다.

`read_owned_filters()`는 **이 살아 있는 owner가 보존한 네 계획 GUID만** 조회한다. 알려진
numeric ID도 함께 대조하고, GUID/nonce/SID/layer/조건/flags/action/weight가 모두 맞은 뒤에만
누락 binding을 채운다. 같은 layer의 알려진 ID 변경·중복/타 객체는 채택하지 않는다.
전체 inventory 검증 전 부분 adoption/삭제를 하지 않으며 정리 후 네 키의 부재를 재조회한다.
이 경로는 persisted journal에서 새 삭제 권한을 만들거나 전역 filter를 탐색하지 않는다.

이번 연결은 살아 있는 owner의 오류/취소 정리다. **owner 프로세스 자체가 사망한 뒤 새
프로세스의 source-authenticated 복구·trusted 저장소/권한과 actual native Job/BFE 증거는 남아
있다.** 이 한계를 해소하기 전에는 카메라 gate를 비우거나 GUI에서 준비 모드를 활성화하지 않는다.

## 실제 연결 전에 반드시 구현·검증할 것

- 구현한 native ABI·오류/부분 자원 정리를 승인된 실제 경로에서 확인하고 정책 권한을 검증한다.
  무단 승격/기존 DACL 변경 없음. layout/mock 결과를 실제 정책 적용 성공으로 취급하지 않는다.
- fresh owned sublayer만 사용. native 전체 filter 조회와 소유 GUID 대조, 다른 filter/설정 미변경.
  공유 sublayer의 다른 허용 필터나 hard permit/callout과의 arbitration을 추측하지 않는다.
  [WFP filter arbitration](https://learn.microsoft.com/en-us/windows/win32/fwp/filter-arbitration).
- **신뢰 가능한 durable 소유 journal/복구 권한**: commit 이전 최소 식별·lifecycle의
  flush/보호 코드는 구현했다. source authentication·신뢰 저장소·rollback/전원 중단 검증은 남았다.
  사용자 접근성/영상/얼굴 정보 없음.
  고아 필터를 무작위 검색/표시 이름/PID만으로 지우지 않고, 인증된 소유 기록과 실제 객체를 대조한다.
- BFE 중단/정책 소실·권한 실패 시 추론/입력 중단과 worker 종료, 다음 worker는 새 준비 전 실행 금지.
  사용 중 계속 감시만으로 순간 보호 공백이 없음을 보장하지 않는다. OS/격리 근거도 필요하다.
- 필터 준비 이전 worker 자동 resume 금지와 whole Job quiescence의 native 증거, broker/code/
  runtime 신뢰, user/session/token 검증. 새 SUSPENDED 모드는 모의 검증했지만 실제 권한/Job/
  worker 생성 계약은 아직 시험하지 않았다. **기본 AUTOMATIC 생성자를 그대로 쓰면 안 된다**.
- 승인받은 synthetic-only 실제 IPv4/IPv6 TCP/UDP·loopback·대리 경로·소유자 강제 종료/
  고아 정리 시험. route 없음/timeout은 차단 증거가 아니다. 그다음 별도 승인한 촬영/추론 시험.

이 단계는 전역 WFP event-collection 옵션과 기존 Job 독립성 거부를 우회하지 않는다.
기존 복구 감시 구현을 삭제하거나 같은 사용자 Job 명령을 반복할 필요도 없다.
설계 후보와 native 연결 코드를 모의 검증한 것이지, 실제 통신 차단·제품 활성화·출시가 완료된 것은 아니다.

# 별도 복구 감시 연결: 설계와 모의 검증

상태: **로컬 IPC·동시 I/O·primary token 조회와 숫자 복구 모형 시험 완료**.
실제 복구 감시 연결은 미구현·비활성입니다. 앱/EXE/기존 진단 CLI의 실행 방식과
Windows 설정·Job 정책은 변경하지 않습니다. 기존 serve의 복구 예외 경로만 보완했습니다.
시험의 thread/queue와 가짜 숫자 설정을 실제 프로세스 독립성·네이티브 IPC 합격으로
취급하지 않습니다. 카메라·MediaPipe·Jev·네트워크·실제 입력도 사용하지 않습니다.

## 최신: pinned peer의 읽기 전용 token 검사 (2026-10-03)

`windows_peer_identity.py`의 `TokenPinnedProcess`는 기존 ProcessPin의 known handle/
OS peer PID·생성 시각·생존 확인에 primary token 검사를 추가합니다. 숫자-only 로컬
시험의 양쪽에서 사용하며 일반 앱/실제 WFP 감시의 실행 경로에는 아직 연결하지 않습니다.

- OpenProcessToken은 TOKEN_QUERY만 요청. TokenUser/TokenLogonSid/TokenSessionId/
  TokenIntegrityLevel/TokenElevation/TokenGroups/TokenIsAppContainer와 primary type을 조회합니다.
  token 변경/impersonation/승격/임의 PID 검색/Job·ACL 변경 없음.
  [조회 정보의 정의](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ne-winnt-token_information_class).
- 사용자 SID와 logon SID·session·정확한 integrity RID·승격·활성 관리자 group 상태를
  양쪽에서 대조. AppContainer나 medium 미만은 거부. 같은 SID/PID만으로 통과하지 않음.
  매 peer PID 검증마다 자신의 token도 초기 baseline과 다시 대조하고 peer token 전후로
  held process handle의 생존/생성 시각을 확인합니다. token query 중 종료도 거부합니다.
- PROBE 정책은 위 조건, ELEVATED_RECOVERY는 추가로 high 이상/elevated=true와 enabled,
  non-deny-only Administrators group을 요구합니다. 실제 관리자로 승격하거나 WFP를 열지
  않았습니다. 실제 복구 정책 성공은 모의 시험이며 실제 관리자 세션 합격이 아닙니다.
- SID pointer/길이/배열 수·경계/authority와 label/logon attributes를 확인한 뒤만 읽습니다.
  고정 DWORD 정보는 고정 크기로 직접 조회합니다. 실제 Windows의 TokenElevation
  zero-length sizing 호출이 ERROR_BAD_LENGTH(24)를 반환한 것을 확인해 크기 조회에
  의존하지 않도록 구현했습니다. 오류를 무시하거나 권한 조회 실패를 성공으로 처리하지 않음.
- token handle 정리 실패 시 owner를 보존해 명시적 retry까지 유지. SID/logon/session/
  integrity/원문 오류를 저장하지 않음. private identity의 repr도 token 내용을 노출하지 않습니다.

실제 자신/동일 프로세스 pipe 및 별도 owned peer의 읽기 전용 primary token 검사와 숫자
왕복을 확인했습니다. 다른 사용자/세션/낮은 권한/AppContainer 공격은 모의 거부 시험이며
실제 다른 계정·토큰을 만들거나 승격해서 시험하지 않았습니다. 관리자 서비스 인증·코드
서명·immutable 소스/런타임 신뢰·Job 독립 수명·실제 WFP 복구는 아직 미검증입니다.

공통 ProcessPin도 DuplicateHandle 제출 중 예외가 나면 반환된 handle을 정리하도록
보완했습니다. Python 중단을 모의해 부분 capture handle이 남지 않는 것을 확인했습니다.

최종 실제 보고서 `work/local-ipc-peer-token-final-04f8bd1647b44e6fb4e35ff16049c14e.json`, 198ms,
SHA256 `4efe1416f081944c870136ee6f5697cbc4e2fa74dcc7d0a467824ee41e126210`.
peer_token_policy_verified/message_exchange_verified/unexpected_peer_rejected/cleanup_verified/
passed=true. source_authentication_verified/independent_lifetime_verified/network_privacy_verified/
recovery_ready=false. peer_token_policy_verified는 **PROBE 정책**에만 해당합니다.
198ms는 두 숫자 IPC 세션의 전체 시간이며 원래 선택 성능 기준이 아닙니다. 최초 226ms 보고서도 보존.

최종 집중 **234개/2.59초**, ruff/122개 Python 포맷 검사 통과.
`work/peer-token-final-targeted-1159f837d6954a5ba9f90424db57b414.xml`,
SHA256 `089b206d617b063ff5ee2499c979d50ff36025ef94d2275e13f6d408c8c1d673`.
최종 전체 **1272개/118.67초**, 실패/오류/skip 0:
`work/peer-token-full-023fc47c453f421786353e001cd7f559.xml`,
SHA256 `5218d88848d572ded1c1bfe1768f6dcc5d514d216c697561228fd1eccffafbfa`.
종료 후 ruff/122개 포맷 재검사 통과, 이후 Python 변경 없음.
전체 목표 active/미완료, 개발 추정 92% 유지. 같은 사용자 Job 명령을 반복하지 않습니다.
현재 검사로 settings 변경·촬영 gate를 해제하지 않으며 EXE/worker/ZIP도 재빌드하지 않았습니다.

## 이전: 동시 I/O 어댑터와 복구 예외 경로 (2026-10-03)

`recovery_pipe_io.py`는 이미 예상 peer를 확인한 LocalPipe를 받아 원본/읽기/쓰기
핸들을 소유합니다. 읽기·쓰기 복사본은 각각 `0x120081`/`0x120102`만 요청하는 비상속
핸들이며 각자 OVERLAPPED/event/buffer를 사용합니다. 독립 복구 프로세스, 코드 인증,
관리자 설정 변경 기능을 제공하는 어댑터가 아닙니다. 일반 앱이나 실제 WFP 경로에
연결하지 않고 기존 `serve()`와 숫자 모형의 조합으로만 시험했습니다.

- 1개 native message = 최대 512바이트의 printable ASCII 본문 + 단일 LF.
  내부 개행/CR/제어 문자/비ASCII/빈 본문/길이 초과를 자르거나 성공 처리하지 않음.
  disconnect는 EOF, 그 밖의 읽기 오류는 기존 reader의 실패 경로로 전달합니다.
- 동일 handle의 operation은 동시 사용 금지. 다른 thread의 stop은 취소만 요청하고,
  operation 완료·event/buffer 해제는 operation thread가 담당합니다. close는 완료를
  기다린 뒤 handle을 닫으며, 완료 대기/CloseHandle 실패 시 owner와 자원을 보존합니다.
  전체 OS 지연을 포함한 wall-clock 상한을 보장하거나 취소 요청을 완료로 취급하지 않음.
  [동시 작업의 OVERLAPPED 분리](https://learn.microsoft.com/en-us/windows/win32/ipc/synchronous-and-overlapped-input-and-output),
  [취소와 완료의 구분](https://learn.microsoft.com/en-us/windows/win32/api/ioapiset/nf-ioapiset-cancelioex).
- 어댑터 정리는 모든 복사본·원본에 stop을 요청한 뒤 모든 close를 시도합니다.
  일부 close 실패를 성공으로 숨기지 않으며 명시적 재정리만 허용, 재연결/세션 재사용 없음.
- 기존 serve는 원래 값 확인 이후 ready write/flush와 명령 대기를 try/finally로 보호합니다.
  준비 응답의 일부가 전달된 뒤 출력 오류가 나도 키워드·일반 수집 값 모두 복구를 시도하고
  최종 재조회합니다. 복구/최종 응답 실패는 성공으로 처리하지 않습니다. snapshot 불일치와
  Job 거부 조건, 제한된 snapshot 형식, ready 전 설정 변경 금지 조건은 유지합니다.
- 실제 Windows 로컬 pipe와 동일 프로세스 thread로 기존 serve의 ready/release, EOF,
  잘못된 명령/비ASCII, 읽기 timeout/프로토콜 deadline, 한 복구 실패, ready write/flush
  실패 및 대기 중인 읽기 취소를 확인했습니다. 설정은 숫자 모형이며 WFP 엔진은 금지합니다.
  이 시험은 별도 프로세스의 수명이나 실제 Windows 설정 복구를 증명하지 않습니다.

기초 cross-process 통신 회귀 보고서:
`work/local-ipc-duplex-regression-5dba8ba4581a463d83678f4e6ea367d9.json`, 212ms,
SHA256 `fc63e79ca240c787929d0970cc27d3004f2fc8764e7431b1768c8a242d0a4549`.
message_exchange_verified/unexpected_peer_rejected/cleanup_verified/passed=true,
source_authentication_verified/independent_lifetime_verified/network_privacy_verified/
recovery_ready=false. 212ms는 두 숫자 메시지 시험 세션의 시간이며 원래 성능 기준 측정 아님.

최종 집중 검증: **186개/2.43초**, ruff/120개 Python 포맷 검사 통과.
대기 중인 native read의 ERROR_IO_PENDING(997)을 실제 제출 직후 확인한 뒤 쓰기/취소를
시험했습니다. 단순히 reader thread가 시작된 것을 pending I/O 증거로 세지 않습니다.
증거: `work/duplex-final-targeted-81d0b18950c84f74b4797d7dd55eab05.xml`.
SHA256 `4485a18d2e885427708c3584a0811a910a0ae471210848f4a5138bfbc875656c`.
최종 전체 검증 **1224개/117.75초**, 실패/오류/skip 0:
`work/duplex-full-5d7841c7f17a47d293128bfd0c71b6a5.xml`,
SHA256 `c44c76678527b4c1631d01cd397d1fca2755552d61b63510ff6de92741d86c30`.
전체 종료 후 ruff/120개 Python 포맷 재검사 통과, 이후 Python 변경 없음.
기존 EXE/worker/프리뷰 ZIP은 재빌드하지 않았고 세 해시가 이전 기록과 동일합니다.

이 단계 이후 token SID/세션/무결성 대조는 위 최신 기록에 구분했습니다.
남은 필수 조건은 상대 코드/런타임 신뢰와 실제 관리자 정책 검증, 실제 복구 프로세스
독립 수명과 실제 WFP 복구입니다. 기존 Job 검사/settings 변경 차단·촬영 차단을 유지합니다.
전체 목표는 진행 중/미완료, 개발 추정 92% 유지입니다. 모의 시험을 실사용/개인정보/
원래 성능·안전성/정식 배포 합격으로 세지 않습니다.

## 이전: 설정 변경 없는 기초 로컬 통신 시험 (2026-10-03)

사용자가 Windows 설정 변경 없는 로컬 연결 구현·시험을 승인했습니다.
`windows_local_pipe.py`와 `scripts/check_local_pipe.py`는 일반 앱/기존 감시에서
호출하지 않는 소스 진단 전용입니다. 기존 WFP Job 거부 조건은 그대로입니다.

- 고정 로컬 prefix+무작위 endpoint만 허용. 원격 UNC/일반 파일 경로는 native 호출 전 거부.
  message pipe/remote-client 거부/최초 instance/최대 instance 1을 설정했습니다.
  remote-client 거부는 API 설정·모의 인자 검증이며 실제 원격 네트워크 시험은 하지 않음.
- 현재 logon SID만 포함한 새 pipe 객체의 명시적 DACL 사용. 기존 폴더/프로필/Job ACL은
  바꾸지 않습니다. 서버 DACL은 생성에 필요한 pipe 권한도 포함하며, client 요청은
  `0x120183`으로 data/attributes/synchronize만 허용하고 pipe-instance 생성 권한은 요청하지
  않습니다. 같은 로그온의 악성 코드 방어/소스 인증을 이 DACL만으로 입증하지 않습니다.
- 비상속 pipe/event/process 핸들. client의 SQOS는 identification만 허용하고 impersonation
  하지 않음. OS 제공 실제 client/server PID를 caller가 지정한 process pin과 비교합니다.
  pin은 기존 알려진 process handle의 query/synchronize 전용 복사본을 소유하고,
  PID·생성 시각·생존 상태를 재확인합니다. PID를 JSON이 주장하는 값으로 대신하지 않음.
  시험 peer는 자신을 시작한 진단 부모의 지정 PID에 query/synchronize만 요청합니다.
- 512바이트 제한, connect/read/write의 overlapped 완료·기한 및 단일 세션 오류 거부.
  취소 요청만으로 buffer/event를 해제하지 않고 완료를 확인합니다.
  미완료/close 실패이면 owner와 buffer/핸들을 보존해 재정리할 수 있게 합니다.
  전체 OS 지연/서비스 중단까지 wall-clock 종료 상한을 보장하는 것은 아닙니다.
- 실제 동일 프로세스의 양방향 메시지, 중복 instance 거부, 연결·읽기 기한 취소,
  peer 종료 감지, 별도 owned 프로세스와 숫자 메시지 왕복, 잘못된 예상 peer 거부 통과.
  시험 자식만 종료/대기하고 자신의 process handle까지 닫음. 복구 소유자 종료는 없음.

최종 실제 보고서:
`work/local-ipc-probe-final-2ed25e2679fe431d8138969da3b6ef99.json`, 204ms,
SHA256 `6847c185dffc6f8998ad34acab60922bd7eb21cc48da4731e9fb8849ed6a374a`.
message_exchange_verified/unexpected_peer_rejected/cleanup_verified/passed=true.
source_authentication_verified/independent_lifetime_verified/network_privacy_verified/
recovery_ready=false. 설정·WFP 엔진·카메라·추론·통신 probe·입력·Job 정책·방화벽 사용/변경 없음.
204ms는 **두 로컬 시험 세션의 전체 시간**이며 Jev/포인터/표적 선택 지연이 아닙니다.
이전 186ms 보고서도 덮어쓰지 않았습니다.

최종 집중 **226개/3.09초**, 전체 **1171개/125.87초** 통과.
전체 시험 경로: `work/pytest-local-pipe-full-19f2be3becd247e68b572f96f3315e0c`.
ruff/119개 Python 포맷 검사 통과. 이후 Python 변경 없음.

**남은 경계**: pin 확인은 예상 프로세스 확인이지 소스/런타임 서명·무결성 인증이 아닙니다.
이 기초 단계에서는 상대 token/신뢰할 소스·런타임/독립 수명을 검증하지 않았습니다.
이후 읽기 전용 token 검사 범위는 위 최신 기록과 구분합니다.
이 기초 단계에서는 단일 operation/단일 호출자용 LocalPipe만 시험했습니다.
이후 동시 read/write 어댑터와 실패 전달 검증은 위 최신 단계에 구분했습니다.
실제 복구 감시의 인증·독립 수명 검증 전에는 settings 변경·촬영 gate를 해제하지 않습니다.

재현용 명령(현재 결과는 이미 확보했으므로 사용자 재실행 불필요):

```powershell
& .\.venv314\Scripts\python.exe scripts/check_local_pipe.py --local-ipc-check --report ("work/local-ipc-probe-" + [guid]::NewGuid().ToString('N') + ".json")
```

승인 flag와 새 unlinked 보고서 경로가 필수입니다. stderr/stdout 원문·endpoint·PID·SID·
생성 시각·경로·payload는 보고서에 저장하지 않고 익명 결과만 저장합니다.
일반 실행 파일·worker/ZIP에 새 진단 모듈이 없음을 기존 Analysis TOC로 확인했고,
세 산출물 해시는 그대로입니다. EXE/ZIP 재빌드·교체 및 Git 작업은 하지 않았습니다.

## 확인한 문제

사용자의 새 읽기 전용 보고서는 조회 완료/123ms이고 부모·자식 모두 in_job=true입니다.
직접 연결된 Job의 flags=6144(0x1800), kill_on_job_close=false,
breakaway_ok=true/silent_breakaway_ok=true입니다. 실제 파일은
`work/job-lifetime-readonly-1753994efb6144819f5ba7284c876457.json`,
SHA256 `ac52cc8bb216870b68fee4c146d2900cec328400bd218b7ea76b4ce95829f06a`.
기존 Codex의 0x2800 결과와 구분합니다. 원본 보고서는 변경하지 않습니다.

종료 제한 비트가 없다는 것은 독립 수명 합격이 아닙니다. 조회 API의 NULL handle은
[바로 연결된 Job만 반환](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-queryinformationjobobject)하며,
[상위 Job 종료도 하위 프로세스를 종료할 수 있습니다](https://learn.microsoft.com/en-us/windows/win32/procthread/nested-jobs).
silent breakaway가 있어도 자식의 in_job=true가 관찰된 이유(상위 계층/추가 편입 등)는
이번 보고서로 구분할 수 없습니다. 동일 비트로 동일 Job/소유자를 단정하지 않습니다.

`_verify_independent_lifetime()`은 kill 비트가 아닌 **어떤 Job에든 속하는가**를
검사하므로 현재 감시 실행은 거부됩니다. 이 거부와 촬영 차단을 유지합니다.
새 읽기 전용 도구의 independent_lifetime_verified=false는 검증 미수행 표시이며,
이번 속성 조회 실패를 의미하지 않습니다. 같은 명령의 반복 실행은 필요하지 않습니다.

## 선택한 보완 방향

진단 부모가 복구 감시를 만들지 않고, 사용자가 별도로 먼저 시작한 **단일 세션 감시**에
진단이 연결하는 방식을 설계합니다. 별도 시작 자체가 Job 밖 실행을 보장하지는 않습니다.
감시가 Job에 속하거나 검사가 실패하면 연결 준비/설정 변경 전에 그대로 종료합니다.
`CREATE_BREAKAWAY_FROM_JOB`, Job 정책 변경, 서비스/예약 작업 자동 설치,
자동 승격·실행 정책 변경을 대안으로 몰래 사용하지 않습니다.

순서는 다음과 같습니다.

1. 감시: 기존 Job 검사 → 제한된 로컬 IPC 준비 → 하나의 진단 세션 연결 확인.
2. 진단: 연결 상대 확인 → 기존 durable journal에 원래 값 기록 → 복구 snapshot 전달.
3. 감시: 현재 값과 snapshot 대조 → ready 반환 → 갱신되지 않는 최대 30초 복구 기한.
4. 진단: ready/활성 상태 확인 뒤에만 별도 승인한 범위의 설정 변경과 시험.
5. 진단의 finally 또는 감시의 EOF/오류/기한: 원래 값 복구 → 재조회 검증 → 세션 종료.

이 연결은 소스의 관리자용 WFP 진단에만 해당합니다. 일반 앱/카메라 worker/AppContainer의
권한이나 실행 경로에 연결하지 않고, 기존 CLI도 자동으로 이 설계를 사용하지 않습니다.

기존 `serve()`의 제한된 snapshot, ready/release, 키워드 우선 복구, 두 복구 시도,
최종 재조회 및 실패 반환을 재사용합니다. `TemporaryEventCollection.enabled()`의
snapshot journal → start/ensure_active → 변경 → finally 복구 순서도 유지합니다.
새 연결 어댑터는 start/ensure_active/close 계약만 제공합니다. 감시의 프로세스/Job 소유권,
terminate 기능을 진단에 넘기지 않습니다. 실패/종료 후 세션 재사용·자동 재접속 금지.
EOF가 전달되지 않아도 고정 기한으로 복구하며 heartbeat로 기한을 연장하지 않습니다.

기존 직접 실행 경로를 자동 대체하지 않습니다. 사용자가 같은 Job에 속한 환경에서
별도로 시작해도 거부될 수 있습니다. 이 경우 settings를 쓰지 않고 중단하며,
별도 독립 실행 환경/관리자의 정책 확인이 필요합니다. Codex 제한을 벗어나지 않습니다.

## 실제 복구 감시 연결 전에 필요한 보안·검증 조건

예정 채널은 Windows 로컬 named pipe입니다. TCP/HTTP/화면 캡처는 사용하지 않습니다.
아래는 전체 합격 조건입니다. 위의 기초 통신 구현으로 모두 충족한 것이 아니며,
미구현 항목을 queue 시험이나 PID pin 시험으로 확인한 것으로 표시하지 않습니다.

- 기본 pipe ACL을 사용하지 않음. 기존 파일/폴더 ACL을 바꾸지 않고 새 pipe만 현재
  로그온 SID의 최소 읽기/쓰기 권한으로 제한. 다른 세션/익명/원격 연결은 거부.
  [기본 ACL과 최소 권한 주의사항](https://learn.microsoft.com/en-us/windows/win32/ipc/named-pipe-security-and-access-rights).
- 단일 무작위 endpoint, 최초 instance 점유 확인, 연결·읽기·쓰기 기한, 제한된 message 크기.
  인자/설정/로그/클립보드에 인증 비밀·요청 원문을 저장하지 않음.
- 양쪽의 OS 제공 실제 peer PID를 조회하고, 유지한 process handle로 생성 시각·로그온
  SID/세션·무결성 수준·신뢰할 런타임/소스 식별을 확인. JSON이 주장하는 PID는 신뢰하지 않음.
  [서버의 실제 client PID 조회](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-getnamedpipeclientprocessid).
- PID만 일치하거나 같은 SID라는 이유로 인증 완료하지 않음. endpoint 선점·PID 재사용·
  낮은 권한 client·변조한 런타임/소스·다른 세션·재전송·중복 연결의 거부 시험 필요.
  배포 파일 신뢰/상호 인증 설계가 확정되기 전에는 관리자 설정 변경 경로를 연결하지 않음.
- helper의 Job 검사 성공은 세션 전체 수명/다른 관리자 동시 변경/서비스 중단/전원 차단의
  보장이 아님. 실제 부모 종료·복구·기한 시험과 원래 값 journal 보존이 추가로 필요.
- 감시가 실행 중 종료 Job에 추가 편입될 가능성을 고려하고, 네이티브 구현에서 시작·
  arm 시 재검사 및 실제 수명 시험을 별도로 정의. 단일 시점의 in_job=false를 영구 보장으로
  주장하지 않음. 미검증이면 independent_lifetime_verified=false와 설정 변경 차단 유지.

## 이번 모의 시험의 범위

`tests/test_external_recovery_design.py`는 새 production 서비스가 아니라 시험 전용
어댑터와 thread/queue로 **기존 serve와 TemporaryEventCollection 코드를** 실행합니다.
숫자 설정과 임시 journal만 쓰며 네이티브 엔진/API·프로세스 시작을 금지합니다.

- 먼저 시작한 감시에 연결한 뒤 release/EOF/잘못된 명령/기한 만료 시 원래 값 복구.
- 하나의 복구 쓰기 실패에도 두 번째 복구를 시도하고, 실패를 성공으로 숨기지 않음.
- 기존 lease의 정상/본문 예외에서 journal 순서와 부모 finally 복구 유지.
- 감시 없음이면 ready 전 설정 변경/본문 진입 없음. 기한 만료는 lease 성공으로 처리하지 않음.
- 감시가 snapshot을 거부하면 진단의 설정 쓰기/본문 진입을 막고 복구 미검증을 숨기지 않음.
- 기존 main을 모의 WinDLL로 호출해 Job 소속/조회 실패면 가짜 엔진조차 열지 않는 것을 확인.

모의 client report의 independent_lifetime_verified는 **항상 false**입니다.
이 모의 단계에서는 인증·네이티브 pipe·Job 밖 프로세스·실제 Windows 복구를
구현/시험하지 않았습니다. 이후 기초 native pipe 시험은 위 최신 기록과 구분합니다.
따라서 이 단계로 일반 촬영/전체 통신 개인정보 gate를 해제하거나 출시 합격으로 세지 않습니다.

추가 native 합격 시험에는 client 연결 전 종료/준비 직후 종료/변경 직후 종료,
write 실패·최종 read 실패·IPC 타임아웃, 잘못된 상대·다른 세션·중복·재전송,
실제 기한 뒤 거짓 성공 거부, 감시 재편입·종료·부모 종료와 무관한 수명을 포함합니다.
성공/실패와 정리 기록만 저장하며 원문 요청·프로세스 이름·인증 정보는 저장하지 않습니다.
복구 감시가 예기치 않게 죽거나 외부 설정 변경을 감지하면 journal을 보존하고 실패로 반환;
임의의 원래 값 추측/새 감시 자동 시작으로 복구 성공을 만들어내지 않습니다.

다음 단계는 상대 코드/권한 인증과 실제 감시의 독립 수명 점검입니다.
동시 I/O 어댑터의 숫자 모형 검증은 위 최신 단계에 기록했습니다.
관리자 수집 옵션 종류 추가/실제 변경·복구/촬영·추론/통신 시험은 각각 기존의 별도 승인
조건을 유지합니다. 완성도 추정은 92% 유지이며 모의 검증을 실사용 완료율로 바꾸지 않습니다.

이전 모의 단계 검증(2026-10-03): 집중 167개/2.46초, 전체 1113개/125.50초 통과.
전체 시험 경로: `work/pytest-external-owner-full-49ba8c690a734c32969fe6ff213757a6`.
ruff/114개 Python 포맷 검사 통과. 이후 Python 변경 없음. 실행 파일/ZIP은 재빌드하지 않음.

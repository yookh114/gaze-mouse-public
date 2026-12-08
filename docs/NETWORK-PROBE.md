# 카메라 런타임 네트워크 격리 진단 준비

이 도구는 **네트워크 차단을 검증할 준비 단계**입니다. 방화벽 규칙을 만들거나
카메라 차단을 해제하지 않습니다. 진단용 Probe와 앱에서 사용하는 CameraWorker는 다른 실행 파일입니다.

## 최신 localhost 관찰 및 기존 차단 기록 대조 준비 (2026-10-16)

### 관리자 실행 결과 (2026-10-18)

승인된 localhost-only 시험을 실제 관리자 권한으로 실행했다. 정리 확인기가 새 시험 폴더
이름을 거부해 보고서를 쓰지 못하던 버그를 수정했고 관련 최종 90개 테스트가 통과했다.
앞선 시험의 정리 완료와 정확한 OS 잔류 없음을 별도 읽기로 확인한 뒤 동일 범위에서
한 번 재실행해 최종 보고서를 남겼다.

`work/localhost-admin-20261018/fixed-trial-report.json`:
호스트 baseline과 격리 토큰 검증은 통과했다. 격리 IPv4/IPv6 TCP는 timeout, UDP는 sent이고,
기존 정확한 범위의 WFP 조회는 네 경로 모두 `no_matching_drop`/0이다. 이는 명시적 차단
증거가 아니며 유출 증거도 아니다. `passed=false`, `network_privacy_verified=false`를 유지한다.
전체 child/Job 종료, 프로필/RX 제거와 지정 범위 OS `no_residue_observed`를 확인했다.
실제 카메라·MediaPipe·Jev·입력·외부 주소·방화벽·전역 설정·원본 runtime 변경은 없다.
앱의 카메라 차단을 해제하지 않으며 같은 시험이나 기록 설정 변경을 자동 반복하지 않는다.

추가 승인된 기존 옵션 읽기만 수행한 결과는 `collect_net_events=1`,
`net_event_keywords=0`이다. `work/localhost-admin-20261018/collection-options-readonly.json`.
수집이 전역으로 꺼져 있던 것은 아니지만 대응 기록이 없던 원인까지 확인한 것은 아니다.
설정·keywords·방화벽은 변경하지 않았고 새 통신 시험·촬영·추론도 없다.
[공식 엔진 옵션](https://learn.microsoft.com/en-us/windows/win32/api/fwpmtypes/ne-fwpmtypes-fwpm_engine_option)의
수집 여부와 기록 종류는 별개다. 이 읽기 결과로 개인정보 검증이나 카메라 차단을 해제하지 않는다.

아래는 실행 전 준비 기록이다.

새 소스 DLL을 넣은 별도 webcam-only 시험은 추론 전 localhost 점검에서 중단됐다.
`work/isolation-probe-ckm5ru5i/synthetic-runtime.log`에 IPv4/IPv6 TCP timeout,
UDP sent가 기록돼 있다. 이는 명시적 거부나 실제 전달 성공의 증거가 아니며 카메라를
열지 않았다. 시험 프로필/RX/전체 Job 정리와 지정 범위 OS 잔류 없음은 확인했다.

`check-loopback-evidence.ps1`은 이 관찰을 대조하기 위한 별도 localhost-only 도구다.
사용자의 명시적 승인과 관리자 PowerShell이 필요하다. 새 임시 webcam-only 프로필과
시험 폴더 RX 권한만 생성·정리하고, 고정 localhost의 TCP/UDP 합성 패킷을 확인한다.
촬영·MediaPipe·Jev·실제 입력·외부 주소·기존 앱/폴더 권한·방화벽/전역 수집 설정은 사용하거나
변경하지 않는다. 준비 당시 일반 토큰의 조회는 상태 5로 거부됐다. 실제 관리자 실행 결과는 위에 기록했다.

승인 후 실행할 명령:

```powershell
& "<gaze-mouse 폴더>\scripts\check-loopback-evidence.ps1" -AllowLocalhostEvidenceTrial
```

기존 `netsh wfp show netevents`를 시험 실행 파일·주소·프로토콜·포트·짧은 시각으로 한정한다.
파싱 시 새 SID/시험 구간/송신 방향/loopback/drop/필드 유효성/filterId도 대조하고,
일치 개수만 저장한다. 시간 초과나 UDP 송신 반환값만으로 통과시키지 않는다. TCP가 실제
연결됐다면 과거 drop이 있어도 거부 합격으로 세지 않는다. 기록 없음/조회 실패는 미검증이다.
정리 불확실 시 관련 소유 객체를 보존하고, 이 점검이 통과해도 전체 개인정보 합격이나
앱의 `CAMERA_PRIVACY_BLOCK` 해제로 자동 연결하지 않는다.

도구 관련 모의 검사 230개가 통과했고, C# 컴파일/호스트 localhost 4종 및 잘못된 포트
거부·PowerShell 구문·isolated bootstrap을 확인했다. 이는 관리자 기록 조회 성공이 아니다.
[공식 조회 옵션](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/netsh-wfp),
[공식 차단 기록 해석](https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/troubleshooting-uwp-firewall).

## 현재 측정과 통신 검증 한계 (2026-10-02)

2026-10-03 확인한 새 manual 점검은 감시 전 초기 옵션 조회에서 실패했습니다.
후속 일반 권한 읽기 전용 실행에서 상태 5(조회 접근 거부)를 구분했으며, 설정/감시 시작은
없었습니다. 아래 기존 관리자 점검 값은 과거의 증거이며 새 점검의 성공을 뜻하지 않습니다.
[오류 구분과 외부 관리자 재점검](RECOVERY-CHECK.md)을 확인하세요.

최신 승인된 수집 설정 점검에서는 `COLLECT_NET_EVENTS`가 **이미 1(켜짐)**이었으며
시험 종료 후도 1임을 확인했습니다. 따라서 이번에 수집 스위치를 변경하지 않았습니다.
`work/camera-wfp-collection-dc9909d619f4459fb8e7252ee25c377a.json` (7903ms),
추가 읽기 전용 종류 점검을 포함한
`work/camera-wfp-keywords-cd7a6b911389443ea4dd1a0d72d24a7e.json` (7689ms).
두 보고서 모두 TCP 거부/UDP timeout + no_matching_drop/IPv6 경로 없음, passed=false입니다.
새 프로필/RX 제거 및 지정 범위 잔여 없음을 확인했고 실제 카메라/추론/입력은 없습니다.

추가 점검에서 `FWPM_NET_EVENT_KEYWORD_CAPABILITY_DROP` 비트가 꺼져 있음을 확인했습니다.
이는 일반 이벤트 수집 스위치와 별개이며, 기록이 없던 원인일 가능성이 있지만 아직 재현
시험으로 확정하지 않았습니다. 이 종류를 잠시 추가하는 **별도 승인은 요청 중**이며
실제 변경은 하지 않았습니다. 원시 이벤트/다른 앱 정보는 저장하지 않습니다.

webcam-only AppContainer에는 네트워크 capability를 요청하지 않으며 실제 토큰에서도
webcam 전용 이름 SID와 장치 클래스 SID의 정확한 집합·활성 상태를 확인합니다.
정상 환경과 격리 환경의 최신 공용 TCP/UDP 비교 보고서:
`work/camera-network-devicesid-20261001-1322.json` (전체 8063ms).

| 경로 | 정상 환경 | 격리 환경 | 결론 |
| --- | --- | --- | --- |
| IPv4 TCP 1.1.1.1:443 | 연결 성공 | AccessDenied | 해당 TCP 접근 거부 확인 |
| IPv4 UDP DNS example.com | 응답 확인 | 2초 시간 초과 | 송신 차단 증거 부족 |
| IPv6 TCP/UDP | 호스트 경로 없음 | 경로 없음 | 미검증, 합격에 포함하지 않음 |
| IPv4/IPv6 loopback TCP | 연결 성공 | 2초 시간 초과 | 제한 시간 내 연결 없음, 명시적 거부 아님 |

UDP `Send` 성공은 전달을 보증하지 않고 응답 시간 초과도 송신 차단을 증명하지 않습니다.
[Windows sendto 계약](https://learn.microsoft.com/en-us/windows/win32/api/winsock2/nf-winsock2-sendto).
따라서 검사 passed=false/network_privacy_verified=false를 유지했고 이후 webcam-only
CameraSession 합성 검사는 실행하지 않았습니다. 해당 새 프로필/RX 제거 및 지정 범위의
잔여 없음은 확인했습니다. 원본 폴더 권한/방화벽은 바꾸지 않았습니다.

앞선 zero-capability CameraWorker의 검은 이미지 3개 IPC 시험은 별도로 성공했습니다.
이는 전체 통신 검증이나 webcam-only 배경 세션의 성공을 대체하지 않습니다.
카메라 장치 접근 실패는 권한 누락을 수정해 해결했고 OpenCV-only 격리 시험에서 161개
프레임을 받았습니다. 일반 촬영 차단은 유지하며 통신과 실제 시선 성능 검증이 남아 있습니다.

## 읽기 전용 UDP 차단 증거 도구 (2026-10-02)

작업자 시작 전에 해당 임시 프로필의 localhost 예외가 없는지 읽기 전용으로 검사합니다.
예외 발견이나 조회 실패 시 시작하지 않습니다. 다른 앱의 예외 목록은 기록하지 않습니다.

`--wfp-drop-check`를 추가하면 `netsh wfp show netevents`로 시험 helper의 기존 UDP
차단 이벤트만 조회합니다. 정확한 실행 파일·목적지·포트로 조회 범위를 제한한 뒤 프로필
SID·시험 시간·외부 송신 방향·drop 유형과 유효한 필드 표시를 다시 확인합니다. 일치하는
이벤트가 있을 때만 `evidence_kind=wfp_outbound_drop`를 기록합니다. 시간 초과만으로는
계속 실패하며 원시 이벤트/사용자 식별자·다른 앱 트래픽은 보고서에 저장하지 않습니다.
[조회 옵션 계약](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/netsh-wfp),
[Windows 차단 이벤트 형식](https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/troubleshooting-uwp-firewall).

사용자 승인 후 관리자 읽기 전용 조회를 실행했습니다. 최신 결과:
`work/camera-wfp-final-0e70c3de7baf4e6f9a15bc4b509d1f6b.json`, 전체 7819ms.
IPv4 TCP는 정상 환경 성공/격리 AccessDenied, UDP는 정상 응답/격리 시간 초과였으며
기존 이벤트에서 `no_matching_drop`를 반환했습니다. IPv6 외부 경로도 여전히 없습니다.
`passed=false`를 유지했고 새 프로필/RX 제거 및 지정 범위 `no_residue_observed`를 확인했습니다.
이벤트가 없다는 결과는 차단 성공이나 유출을 의미하지 않으며 수집 설정 상태도 단정하지 않습니다.

첫 조회의 `invalid_document`는 netsh가 XML 선언 전에 출력한 CRLF 때문이었습니다.
실제 출력의 길이·XML 오류 위치만 검사해 원인을 확인했고 앞쪽 XML 공백 처리와 회귀
테스트를 추가했습니다. 원시 이벤트를 저장하지 않았으며 첫 보고서도 보존했습니다:
`work/camera-wfp-readonly-319ba412ccda40d2bdb15193e4a73bec.json`.

동일하게 승인된 읽기 전용 검사 명령(새 보고서 경로 사용):

```powershell
.venv314/Scripts/python.exe scripts/check_camera_isolation.py --allow-temporary-profile --public-network-check --wfp-drop-check --device webcam --report work/camera-wfp-new.json
```

카메라·MediaPipe·Jev·입력은 사용하지 않으며 새 임시 프로필/복사본만 사용합니다.
방화벽 규칙·루프백 예외·이벤트 수집 설정을 변경하거나 캡처를 시작하지 않습니다.
기존 이벤트가 없거나 읽기에 실패하면 미검증 상태로 남습니다. IPv6 호스트 경로 없음도
합격으로 세지 않으며 `network_privacy_verified`/`camera_capture_authorized=false`는 유지합니다.
이 읽기 전용 명령 자체는 수집 설정을 바꾸지 않습니다. 이후 별도 승인한 일반 수집
스위치 시험의 최신 결과는 위쪽에 있으며, 권한 차단 종류 설정 변경은 여전히 승인 대기입니다.

## 임시 수집 설정의 보존·복구 도구 (2026-10-02)

`--temporary-event-collection`은 별도 승인한 관리자 시험에서만 사용합니다.
`--wfp-drop-check`와 기존 임시 프로필/네트워크 시험 동의 플래그가 모두 필요합니다.
runtime 준비·컴파일·정상 환경 비교를 먼저 수행하고, 지원되는 UDP 격리 시험과 즉시 조회
주변에서만 설정을 유지합니다. 이미 켜져 있으면 쓰지 않습니다. 새 JSONL journal에 원래
수집 값과 종류 비트마스크를 flush/fsync한 뒤 변경하고, 실패/일반 인터럽트도 finally에서
원상 복구를 시도해 실제 값을 다시 확인합니다. 복구 미확인은 실패이며 합성 추론도 하지 않습니다.
기존 보고서/journal을 덮어쓰거나 같은 lease를 재사용하지 않습니다.

```powershell
.venv314/Scripts/python.exe scripts/check_camera_isolation.py --allow-temporary-profile --public-network-check --wfp-drop-check --temporary-event-collection --device webcam --report work/camera-wfp-approved-new.json
```

추가 `--temporary-capability-drop-events`는 **독립적인 승인 후에만** 사용할 옵션입니다.
기존 종류 비트를 보존하면서 권한 차단 비트 4만 더하고 두 설정을 각각 복구·확인하도록
구현했지만, 현재는 모의 검사만 완료했습니다. 다른 종류·방화벽 규칙·루프백 예외는 변경하지
않습니다. 수집 종류는 머신 전체에 적용되므로 잠시 다른 앱의 해당 이벤트도 OS에 기록될
수 있지만 조회는 고정 목적지를 사용하는 시험 helper에 한정하고 원문을 파일에 쓰지 않습니다.

권한 차단 이벤트를 판정할 때도 정확한 SID/시각/UDP/목적지/포트/필드 유효성 표시가
필요합니다. 인터넷 **클라이언트** 권한 부족, non-loopback, 유효한 filterId일 때만 외부 요청
drop으로 세며 양방향인 서버/사설망 권한이나 allow 이벤트는 인정하지 않습니다.
[Windows 권한 차단 형식](https://learn.microsoft.com/en-us/windows/win32/api/fwpmtypes/ns-fwpmtypes-fwpm_net_event_capability_drop0),
[클라이언트/서버 권한 구분](https://learn.microsoft.com/en-us/windows/win32/api/fwpmtypes/ne-fwpmtypes-fwpm_appc_network_capability_type).

설정은 재부팅 후도 유지되는 Windows 전역 옵션입니다.
[옵션 계약](https://learn.microsoft.com/en-us/windows/win32/api/fwpmu/nf-fwpmu-fwpmenginesetoption0).

추가한 `wfp_guard.py`는 변경 전에 원래 값을 독립적으로 읽고 준비를 확인한 별도 프로세스가
부모 종료(입력 파이프 EOF)나 30초 기준 초과 시 원래 값만 복구하도록 합니다. 모의 JSON
설정과 실제 subprocess에서 정상 해제/시간 초과/부모 강제 종료를 시험했고, 실제 WFP 설정을
쓰지 않는 준비·종료 점검도 실행했습니다. 설정을 켜는 API는 감시 프로세스가 호출하지 않습니다.
기존 값 확인, 부분 복구 오류와 감시 종료/파이프 정리까지 확인되지 않으면 합격하지 않습니다.

**현재 실행 환경의 추가 제한:** 초기 읽기 전용 준비 점검은 152ms에 성공했지만, 종료 Job
독립성을 추가로 검사하자 준비 단계에서 거부됐습니다. 최신 읽기 전용 보고서
`work/wfp-guard-job-reason-90d07f01ed7f45bdb85dfa06cd547d2b.json`, 158ms:
`independent_lifetime_verified=false`, 준비 실패, 프로세스/파이프 종료 확인, 설정 쓰기 없음.
Codex 실행 환경에서 helper 자체의 고정 `job_bound` 응답도 확인했습니다.
이전 성공은 독립성 보장이 아니며 새 검사가 이를 대체합니다.
[Job의 기본 자식 상속 계약](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects).

Job 조회 실패나 Job 편입 시 설정 변경 전에 거부하며 Job 정책 변경/탈출을 시도하지 않습니다.
이후 외부 관리자 PowerShell에서도 초기 조회는 성공했지만 감시가 `job_bound`로 거부됐습니다.
Windows venv 런처가 만드는 자체 Job을 확인하고 감시 자식만 기본 Python의 고정 소스로
격리 실행하도록 수정했습니다. Codex의 상속된 종료 Job은 이 변경으로 해제되지 않습니다.
소유한 시험 자식의 실제 Job 거부와 모의 복구는 검증했지만 새 소스의 외부 관리자 준비는
아직 확인하지 않았습니다. 이후 사용자 venv 부모(102ms)와 기본 Python 부모(101ms)에서도
초기 조회 성공 후 같은 job_bound 거부가 나왔으므로, 같은 준비 점검을 반복하지 않습니다.
[Job 전용 상세 진단](RECOVERY-CHECK.md)이 다음 단계입니다. 새 도구는 WFP 엔진을 열지 않고
부모·자식의 바로 연결된 Job 제한값만 읽습니다. 조회 완료/종료 비트만으로 동일 Job·전체
계층·수명 독립성을 입증하지 않으며 기존 거부 조건과 촬영 차단은 유지합니다.
Windows 전체 서비스 중단/전원 차단/감시도 함께 종료되는 환경/실행 중 새 Job 편입/다른
관리자의 동시 변경까지 보장하는 것은 아닙니다. 그 경우 journal 원래 값과 실제 값을 대조한
승인된 복구가 필요합니다. 30초는 감시 기준이지 native RPC 응답/복구 완료의 절대 상한이 아닙니다.
일반 앱은 이 도구를 자동 호출하지 않으며 카메라 차단/전체 개인정보 승인 false를 유지합니다.

`--self-test`/`verify-build.ps1`는 모델 해시·UIA·파일 존재와 카메라 없는 UI 및
고정 모의 Jev 응답/비동기 백엔드를 검사합니다. 실제 API나 저장된 키를 사용하지 않습니다.
비격리 MediaPipe 빈 이미지 검사는 제거했습니다. 추론 검사는 별도 승인된 격리에서만 실행하세요.

## 초기 백그라운드 세션 연결 범위 (2026-10-01)

일반 UI용 CameraSession에 새 runtime 복사본/프로필/RX의 비동기 준비·취소·종료를 연결했습니다.
촬영 차단은 유지하므로 UI는 지금 준비를 시작하지 않습니다. 승인된 소스/배포본의 별도
`--camera-session-test`에서 촬영 차단과 종료·권한 정리만 확인했습니다. 이 시험은 추론이나
통신 검사를 요청하지 않습니다. 새 경로의 합성 추론·전체 통신 경로와 실제 촬영 검증은 남아 있습니다.
`network_privacy_verified`와 `camera_capture_authorized`는 false입니다.
[새 검사 명령과 확인 범위](APPCONTAINER-PROBE.md). 아래 날짜별 기록은 당시 상태입니다.

## 실제 작업자 종료 보호 (2026-09-30)

메인 앱의 Windows CameraWorker도 이제 생성 시점부터 `KILL_ON_JOB_CLOSE` Job에 포함됩니다.
보호 설정이 실패하면 일반 프로세스로 재시도하지 않습니다. 부모의 정상/비정상 종료와
작업자 종료 시 후손 프로세스 정리를 카메라 없는 Windows 네이티브 시험으로 확인했습니다.
생성 시 Job 연결 및 표준 입출력 핸들만 상속하는 방식은
[Windows 프로세스 속성 API](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute)를 사용합니다.

작업자 환경은 시스템/사용자 경로와 필요한 런타임 변수만 허용합니다. API 키, 프록시,
`PYTHONPATH`와 부모의 전체 PATH를 상속하지 않습니다. 이는 같은 사용자 권한의 파일 접근이나
통신을 차단하는 샌드박스가 아닙니다. 패키지 자식은
[PyInstaller의 공개 환경 초기화 옵션](https://pyinstaller.org/en/stable/advanced-topics.html)을 사용합니다.

첫 응답 제한은 10초이며, 이후 관찰값이 1초 동안 끊기면 작업자를 종료합니다.
입력 중단용 기존 250ms 감시와 별개입니다. 대기열에서 꺼낼 때도 250ms 이상 오래된 값이나
미래 값은 추적 무효로 바꾸고, 중복 JSON 필드는 거부합니다.

촬영 차단이 유지된 상태의 실행/종료 경로만 확인하려면:

```powershell
.\dist\GazeMouse\GazeMouse.exe --worker-guard-test --report work/worker-guard-new.json
```

보고서는 새 경로에만 저장하며 기존 파일을 덮어쓰지 않습니다. 카메라 차단이 없으면 이 시험은
작업자 실행 전에 거절합니다. MediaPipe 추론, 실제 입력, 카메라 촬영을 요청하지 않습니다.
성공해도 `network_privacy_verified`와 `camera_capture_authorized`는 false입니다.
추가 작업에서 준비된 AppContainer를 CameraWorker API와 촬영 차단 진단 EXE에 연결했습니다.
일반 UI의 자동 준비/실제 촬영 통합과 전체 통신 경로 검증은 아직 남아 있습니다.
[촬영 차단 전용 격리 시험](APPCONTAINER-PROBE.md).

## 방화벽 변경 없는 대안 (2026-09-29)

사용자가 방화벽 변경을 거절한 상태이므로 아래 방화벽 방식은 자동으로 진행하지 않습니다.
별도 승인된 AppContainer에서 합성 영상 30개 처리와 공용 IPv4 TCP 접근 거부를 두 번
확인했습니다. 실제 작업자/카메라에는 아직 적용하지 않았습니다.
[실행 명령, 정리 결과 및 검증 한계](APPCONTAINER-PROBE.md)를 먼저 확인하세요.

## 실제 앱 작업자 분리 (2026-09-23)

`scripts/build.py`는 메인 앱을 만든 뒤 그 폴더 아래
`GazeMouse-CameraWorker/GazeMouse-CameraWorker.exe`를 별도로 빌드합니다.
이 작업자는 Qt·UI Automation·Jev·키 저장 라이브러리 없이 실행되며, 메인 앱과 표준 입출력
파이프로만 통신합니다. 카메라 시작은 작업자 내부에서도 기존 개인정보 제한에 막혀 있습니다.

- IPC는 길이 제한(4KB)의 JSON 한 줄이며 허용된 관찰 필드/오류 코드만 받습니다.
  이미지, 임의 명령, pickle, 임의 오류 원문을 보내거나 읽지 않습니다.
- 필드·버전·수치 범위·타임스탬프를 검사합니다. 250ms보다 오래되거나 미래로 튄 관찰값은
  추적 무효로 바꾸며, 비정상 메시지·역행한 시간·예상치 못한 종료는 오류 처리합니다.
- 최신 표본 하나만 유지합니다. 오류는 이전 정상 표본보다 먼저 처리하며 UI는 입력을 중단합니다.
- 첫 응답이 10초 동안 없으면 작업자를 종료하고 오류를 표시합니다.
- 부모 종료/파이프 닫힘을 감시하고 정상 종료를 요청합니다. 0.5초 내 종료되지 않으면
  Windows에서는 자신이 소유한 Job의 작업자와 후손을 종료합니다.
- 현재 `--self-test`는 모델 해시·UIA·모의 Jev 계약만 검사하며 MediaPipe 추론을 요청하지
  않습니다. 이전 추론 포함 검사는 제거했고 승인된 별도 격리 합성 검사로 분리했습니다.

Windows의 블로킹 stdin 읽기와 NumPy 네이티브 모듈 초기화가 충돌하는 현상을 관찰했습니다.
stdin을 읽고 기다리는 대신 [PeekNamedPipe](https://learn.microsoft.com/en-us/windows/win32/api/namedpipeapi/nf-namedpipeapi-peeknamedpipe)로
종료 신호/연결 종료를 확인하도록 바꾸고, 네이티브 import·부모 EOF 회귀 테스트를 추가했습니다.
동일 파이프를 다른 스레드에서 동시에 읽지 않습니다. 이 변경도 OS 네트워크 격리는 아닙니다.

사용자 요청에 따라 이번 세션에서는 방화벽 규칙을 추가·수정·삭제하지 않았습니다.

## 별도 실행 파일

```powershell
.venv314/Scripts/python.exe scripts/build-camera-probe.py
./scripts/check-probe-firewall.ps1
```

- Python 없이 실행 가능한 별도 `GazeMouse-CameraProbe.exe`를 생성합니다. 해당 폴더 전체가 필요합니다.
- 카메라를 열지 않고 검은색 1280×720 프레임 30개만 MediaPipe LIVE_STREAM으로 처리합니다.
- 최신 소스는 `--profile-sid`와 child의 capability-free AppContainer 토큰 확인이 필수입니다.
  일반 셸에서 단독 추론을 실행하지 마세요. 승인된 `appcontainer_probe.py` 부모가 새 시험
  복사본에 SID를 전달하고 실제 격리 실행을 준비합니다. token 확인 전에는 MediaPipe를
  import하지 않으며 새 보고서만 배타적으로 생성합니다. 이전 EXE는 해당 보호가 없을 수
  있으므로 이 단계용 Probe를 재빌드한 뒤 사용해야 합니다.
- Jev HTTP 클라이언트·자격 증명·Qt UI는 빌드에서 제외합니다. MediaPipe 자체 진단 통신은
  여전히 발생할 수 있으며 이 도구를 실행하는 것만으로 차단되지 않습니다.
- 기존 앱 EXE와 다른 경로여서 향후 이 진단 EXE에만 방화벽 규칙을 적용해 시험할 수 있습니다.
- 이전 MediaPipe 0.10.21 실험 환경에서는 `--expected-version 0.10.21`을 명시하세요.

## 읽기 전용 방화벽 사전 점검

`check-probe-firewall.ps1`은
[ActiveStore](https://learn.microsoft.com/en-us/powershell/module/netsecurity/get-netfirewallrule)의
프로필 활성 상태와 이 EXE에 정확히 대응하는 활성 outbound block 규칙 수만 기록합니다.
관리자/조직 정책 때문에 읽기에 실패하면 실패 상태를 저장하며 성공으로 간주하지 않습니다.
다른 앱의 규칙·이름·경로는 보고서에 저장하지 않습니다.

**규칙 수가 1 이상이어도 차단 검증 합격이 아닙니다.** 규칙의 주소·포트·프로필·인터페이스
범위, 적용 상태, IPv4/IPv6, DNS 위임, 로컬 프록시/서비스 등을 따로 검증해야 합니다.
따라서 보고서는 항상 `network_privacy_verified: false`와
`camera_capture_authorized: false`를 유지합니다.

## 방화벽 방식의 이전 계획 (현재 진행하지 않음, 별도 승인 필요)

1. 이 진단 EXE만 대상으로 하는 제한된 방화벽 변경과 정확한 제거/복구 방법을 사용자에게 안내.
2. 승인 후 규칙 적용 전후의 트래픽을 관찰하고 차단 실패/방화벽 꺼짐/프로필 변경도 시험.
3. Jev를 사용하는 앱 프로세스의 통신은 영향을 받지 않는지 확인.
4. Probe와 CameraWorker는 다른 EXE이므로 검증된 정책을 CameraWorker의 정확한 경로에 적용하고
   다시 검증. 설치 경로 변경 및 실제 카메라 입력의 시작/종료/추적 상실도 별도 시험.
5. 실행 시점의 차단 상태 검증까지 갖춘 뒤에만 카메라 제한 해제 검토.

호스트 이름만 막거나 로그 메시지만 숨기는 것을 전체 네트워크 격리로 취급하지 않습니다.

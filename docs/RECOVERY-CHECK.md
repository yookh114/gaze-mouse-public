# 사용자 단계: 복구 감시의 읽기 전용 점검

이 단계는 Windows 설정을 **변경하지 않습니다**. 카메라/MediaPipe/Jev/마우스 입력,
외부 네트워크 요청, 방화벽 규칙/원본 폴더 권한 변경도 하지 않습니다.

현재 Codex에서 실행한 진단 환경은 종료 관리 Job에 속해 있습니다. 또한 Windows의
Python 가상환경 런처도 자체 Job을 만들기 때문에, Codex 밖 관리자 PowerShell에서
실행해도 기존 감시 시작 방식으로는 `job_bound`가 발생할 수 있었습니다.
감시 자식만 기본 Python으로 직접 시작하도록 수정했습니다. 상속된 Job은 그대로 유지하며,
감시가 어떤 Job에든 속하면 수집 설정 변경 전에 거부합니다. 관리자 권한을 독립성의 증거로
취급하거나 Job 해제/탈출·시스템 정책 변경을 시도하지 않습니다.

## 현재 상태: Job 조회·로컬 IPC·권한 조회 시험 완료 (2026-10-03, 최신)

수정된 wrapper를 사용자가 실제 실행해 조회 완료/123ms 결과를 확인했습니다.
`work/job-lifetime-readonly-1753994efb6144819f5ba7284c876457.json`의 부모·자식은
in_job=true, immediate flags=6144(0x1800), kill_on_job_close=false,
breakaway_ok=true/silent_breakaway_ok=true입니다. Codex의 0x2800 관찰과 구분합니다.
새 결과 원본은 보존하며 **같은 Job 조회나 기존 WFP 준비 점검을 반복할 필요가 없습니다**.

종료 제한이 없다는 것만으로 독립성이 입증되지는 않아 기존 Job 거부·설정 변경 차단을 유지합니다.
[설계·모의 시험 이후 승인한 기초 로컬 IPC 구현/시험](RECOVERY-OWNER-DESIGN.md)을 완료했습니다.
실제 임시 pipe와 별도 owned 프로세스의 숫자 메시지 왕복/잘못된 예상 peer 거부를 확인했고,
동시 I/O 어댑터로 기존 복구 프로토콜의 숫자 설정 복구도 실제 로컬 pipe에서 확인했습니다.
준비 응답 write/flush 실패에도 두 값의 복구를 시도하도록 기존 serve를 수정했습니다.
숫자 통신에는 상대 primary token의 사용자·로그온·세션·무결성/권한 대조도 적용했습니다.
token 조회는 읽기 전용이며 실제 관리자 복구 정책은 모의 거부 시험만 통과했습니다.
상대 코드/런타임 신뢰·실제 독립 복구 감시와 WFP 설정 복구는 아직 구현·검증하지 않았습니다.
실제·모의 독립성과 recovery_ready는 false 유지. 현재 source 진단만 추가했으며,
실제 설정 변경·Job 탈출·촬영·추론·외부 통신 시험을 승인받은 것으로 확대하지 않습니다.

## 완료한 단계의 명령: Job 속성만 읽기

감시 자식과 진단 부모를 모두 기본 Python으로 시작한 사용자 결과에서도 `job_bound`가
나왔습니다. **아래의 기존 WFP 준비 점검을 같은 환경에서 반복하지 마세요.**
추가한 Job 전용 진단으로 위의 실제 제한값을 확인했습니다.

사용자가 성공적으로 실행한 명령은 아래와 같습니다. 현재 재실행할 필요는 없습니다.

```powershell
& .\scripts\check-job-readonly.ps1
```

이 스크립트는 기존 `work/python-3.14.7/python.exe`의 `-I -S`와 고정된 소스 경로를
사용합니다. 관리자 권한을 강제하지 않으며 설치·자동 승격·실행 정책 변경을 하지 않습니다.
Windows PowerShell 5.1에서 발생한 내부 따옴표 전달 오류는 수정했습니다.
`__main__`을 Python 코드에 인용하지 않고 별도 인자로 전달하며, 보고서가 실제 생성된 경우에만
`Report:`를 출력합니다. 시작 오류의 미생성 파일을 기존 증거처럼 안내하지 않습니다.
Job 소속 및 바로 연결된 Job의 제한값만 조회하고 **WFP 엔진을 열지 않습니다**.
진단 자식은 기존 감시 자식과 같은 실행 경로에서 조회 전용 모드로만 실행합니다.
기존 ready/복구 프로토콜이나 Job 거부 조건을 바꾸지 않습니다.

실행 정책 때문에 `.ps1`이 차단되면 정책을 변경하지 말고, 같은 프로젝트 폴더에서
아래 한 줄을 대신 실행하세요. 새 보고서 이름을 사용해 기존 증거를 보존합니다.

```powershell
& .\work\python-3.14.7\python.exe -I -S -c "import runpy,sys;sys.path.insert(0,'src');runpy.run_path('scripts/check_job_lifetime.py',run_name='__main__')" --read-only-job-check --report ("work/job-lifetime-readonly-" + [guid]::NewGuid().ToString('N') + ".json")
```

`parent_job`, `helper_job`, 실패 이유 또는 마지막 `Report:` 파일명만 알려주세요.
접근성 이름·영상·얼굴·키·명령줄·프로세스/Job 이름·원문 오류는 이 보고서에 저장하지 않습니다.
타임아웃이면 조회만 하는 소유 자식만 종료·대기·파이프 정리하고 복구 감시에는 영향을 주지 않습니다.

`diagnostic_complete=true`는 두 조회가 완료됐다는 뜻이며 독립성·복구·통신 검증 합격이 아닙니다.
`independent_lifetime_verified`와 `network_privacy_verified`는 항상 false입니다.
`limit_flags`, `kill_on_job_close`, `breakaway_ok`, `silent_breakaway_ok`는 **관찰값**입니다.
breakaway 비트가 있더라도 Job 탈출이나 정책 변경을 시도하지 않습니다.
부모·자식의 비트가 같아도 같은 Job이라고 단정하지 않으며, 종료 비트가 없어도 상위 Job이나
외부 종료 가능성을 배제하지 않습니다. [NULL 조회는 바로 연결된 Job만 반환합니다](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-queryinformationjobobject).

### 새 보고서와 현재 도구 검증

- 사용자 `NameError: __main__`는 Job 조회에 들어가기 전의 스크립트 시작 실패였습니다.
  당시 안내한 `job-lifetime-readonly-1c3e611b3ef743be802c1cf2882524df.json`은 파일이
  생성되지 않은 것을 확인했습니다. 이를 Job 제한값/독립성 실패 보고서로 취급하지 않습니다.
  PowerShell 5.1 및 7 레거시 모드의 실제 인자 전달에서 같은 오류를 재현하고 수정했습니다.
  한글·공백·따옴표 경로/고정 소스·인자/미생성 보고서 안내 회귀 시험을 추가했습니다.
- 수정된 `.ps1`의 **Codex PowerShell 7 안** 전체 실행
  `work/job-lifetime-readonly-93cc549e43ba413a873da46788efae19.json`: 129ms,
  조회 완료·자식 종료·파이프 정리, 부모/자식의 immediate flags=10240(0x2800) 확인.
  외부 사용자 PowerShell의 제한값/독립성 합격 증거는 아닙니다.
  도구 환경의 PowerShell 5.1은 파일 실행 정책에 막혀 `.ps1` 전체 실행은 하지 못했습니다.
  정책을 변경하지 않고 실제 5.1의 일반 명령 호출에서 스크립트의 실행 표현식과 결과 안내를
  시험했습니다. 모의 Python 표본만 사용했으며 WFP/촬영/입력은 없습니다.
- 사용자 venv 부모 재시도 `work/wfp-guard-manual-e01c7b9d64b34da7908c562442540f89.json`:
  수집 1/종류 0 조회 성공, guard_handshake/job_bound, 102ms/passed=false.
- 사용자 기본 Python 부모 비교 `work/wfp-guard-base-0ab09bf84495485a93f96a6be1da9fc2.json`:
  같은 초기 값·단계·실패, 101ms/passed=false. 가상환경만으로 이 실패를 설명할 수 없습니다.
  두 보고서 모두 감시 종료·파이프 정리 확인, 설정 쓰기/촬영/추론/통신/입력 없음, 원본 보존.
- 새 도구의 **Codex 안** 실행 `work/job-lifetime-readonly-6a56495f525142f0bd6e0cec75759c6f.json`:
  113ms, 조회 완료/자식 종료·파이프 정리 확인. 부모와 자식 모두 in_job=true,
  limit_flags=10240(0x2800), kill_on_job_close=true/breakaway_ok=true/silent_breakaway_ok=false.
  이는 Codex 환경의 관찰값이며 사용자 외부 PowerShell의 제한값이나 동일 Job 증거가 아닙니다.

## 기존 WFP 읽기 전용 준비 점검 (현재는 반복하지 않음)

1. Codex 안의 터미널이 아니라 Windows에서 **관리자 Windows PowerShell**을 직접 엽니다.
   시작 메뉴에서 Windows PowerShell을 검색해 **관리자 권한으로 실행**을 선택하고
   Windows 승인 창을 직접 확인하세요. 관리자 그룹의 사용자 계정이라는 것만으로는
   현재 창이 관리자 권한으로 실행 중임을 보장하지 않습니다. 자동 승격은 하지 않습니다.
2. 아래 두 줄을 실행합니다. 새 보고서 이름은 자동으로 만들어 기존 기록을 덮어쓰지 않습니다.

   ```powershell
   Set-Location -LiteralPath "<gaze-mouse 폴더>"
   & .\.venv314\Scripts\python.exe .\scripts\check_wfp_guard.py --read-only-native-check --report ("work/wfp-guard-manual-" + [guid]::NewGuid().ToString('N') + ".json")
   ```

   선택적으로 동일한 읽기 전용 점검을 하는 `scripts/check-recovery-readonly.ps1`도 있습니다.
   실행 정책이 스크립트를 막으면 정책을 바꾸지 말고 위 Python 명령을 사용하세요.

3. `passed`, `recovery_guard`, 실패 시 `failure_stage`/`failure_reason`/`native_status`와
   새 JSON 파일 이름만 알려주세요. API 키나 오류 원문·사용자 계정 이름은 필요하지 않습니다.

정상 결과는 `passed=true`, `ready=true`, `independent_lifetime_verified=true`,
`restoration_verified=true`, `stopped=true`, `pipes_closed=true`입니다. 여기서 복구 검증은
**설정을 쓰지 않은 상태**에서 원래 값을 그대로 확인한 것이며 실제 변경·복구 성공이나
카메라 통신 격리 합격을 뜻하지 않습니다.

`job_bound`, `job_query_failed`, `ready=false` 또는 `passed=false`면 그 보고서를 보존하고
알려주세요. 다른 실행 환경의 독립성을 추가로 확인해야 하므로 촬영 차단 상수나 감시 검사를
제거하지 마세요. PowerShell을 직접 열어도 정상일 것으로 보장하지 않습니다.

## 초기 조회 실패를 구분하기 (2026-10-03)

새로 발견한 `work/wfp-guard-manual-02e1c5d9cf864b0bb5384c74df3d47ae.json`은
read_initial_options에서 2ms에 실패했습니다. 감시 준비 결과가 없고 당시 도구에는
상태 코드 필드도 없어, 이 파일만으로 권한 거부/서비스 오류/Job 편입을 단정할 수 없습니다.
기존 보고서는 그대로 보존했습니다.

진단을 보완한 뒤 현재 Codex의 일반 권한으로 **한 번** 실행한 읽기 전용 보고서는
`work/wfp-guard-status-readonly-0c6141eaee4a49da80fba33f653f78ee.json`입니다.
event_collection_read_failed, native_status=5, passed=false, 2ms였습니다.
5는 [Windows 접근 거부 코드](https://learn.microsoft.com/en-us/windows/win32/debug/system-error-codes--0-499-)이며,
[옵션 조회 API](https://learn.microsoft.com/en-us/windows/win32/api/fwpmu/nf-fwpmu-fwpmenginegetoption0)는
엔진 읽기 권한이 필요합니다. 이는 **이번 실행의** 권한 거부 증거이지 앞선 파일의 원인이나
외부 관리자 창의 성공을 증명하지 않습니다. 조회를 거부하면 감시를 시작하지 않습니다.

새 failure_reason은 허용한 고정 코드만, native_status는 API가 직접 반환한 DWORD만
기록합니다. 오류 메시지·경로·이벤트 원문은 저장하지 않습니다. 일반 OSError의 errno나
마지막 오류 값을 WFP API의 반환 코드인 것처럼 대신 쓰지 않습니다.
관리자 창에서도 조회가 거부되면 결과를 알려주세요. 권한/정책/Job을 변경하거나
차단을 제거해 재시도하지 않습니다. 읽기 성공과 별도 guardian 독립성 모두 필요합니다.

## 관리자 조회 성공 후 Job 거부와 실행 경로 수정 (2026-10-03)

사용자가 관리자 권한을 확인한 외부 PowerShell 결과
`work/wfp-guard-manual-6b8c389ffe454401a241e8a293693367.json`은 초기 조회에 성공했습니다.
원래 값은 수집 1/종류 0이며 121ms에 guard_handshake에서 실패했습니다.
감시의 `failure_reason=job_bound`, `ready=false`, `independent_lifetime_verified=false`이고
종료·파이프 정리는 확인됐습니다. 설정 쓰기/촬영/추론/네트워크/입력/방화벽 변경은 없습니다.
앞선 `native_status=5`의 초기 조회 실패와 다른 단계입니다. 원본 보고서는 보존했습니다.

Python 3.14.7의 [Windows venv 런처 소스](https://github.com/python/cpython/blob/v3.14.7/PC/venvlauncher.c)와
로컬 런처·기본 런타임의 읽기 전용 비교에서 가상환경 런처 자체 Job을 확인했습니다.
다만 `job_bound` 하나만으로 Job의 소유자나 같은 Job에 속한 부모를 특정할 수는 없습니다.
Codex의 기본 런타임에도 종료 Job이 있어, 가상환경 런처를 피하는 것만으로 이 환경의
독립성이 확보되지는 않습니다.

`wfp_guard.py`는 이제 `sys.base_prefix`의 `python.exe`로 고정된 프로젝트 소스만
`-I -S` 격리 실행합니다. 소스 경로는 코드 문자열이 아니라 별도 인자로 전달합니다.
환경 변수·현재 폴더·site 초기화의 모듈은 사용하지 않으며, 런타임/소스가 없거나 frozen 앱이면
실패하고 venv/PATH 실행으로 대체하지 않습니다. 이 도구는 소스 진단 전용이며 기존 앱/ZIP의
일반 실행 경로를 변경하지 않습니다. 감시 프로토콜·원래 값 복구·Job 검사·보고서 형식은 유지합니다.

모의 부모 종료/기한 복구, 환경 경로 무시, 시험 자식만 소유한 종료 Job에 넣었을 때
실제 `job_bound` 거부를 검증했습니다. Job 시험에는 잘못된 합성 입력을 사용해 WFP 엔진
조회·변경 경로에 들어가지 않았습니다. 전체 자동 테스트 **1032개/123.15초** 통과입니다.
이는 수정한 소스의 외부 관리자 준비 성공이나 실제 WFP 변경·복구 합격을 뜻하지 않습니다.

이후 venv 부모와 기본 Python 부모 비교에서도 거부됐습니다. 이제 위의 **Job 전용 진단**이
우선이며 같은 준비 점검을 반복하지 않습니다. 감시의 새 독립성 증거와 별도 승인 없이
설정 변경 시험으로 넘어가지 않습니다.

## 그 다음 단계

독립성 점검이 통과해도 권한 차단 기록 종류를 잠시 추가하는 **별도 동의**가 필요합니다.
승인한 실제 변경 시험에는 원래 값의 durable journal, 부모의 finally 복구와 별도의 30초
감시 복구를 함께 사용합니다. 30초는 감시 기준이며 Windows 서비스 응답 지연/서비스 중단/
전원 차단 또는 다른 관리자의 동시 변경까지 복구 상한을 보장하는 것은 아닙니다.

기록 조회는 시험 helper의 고정 DNS 요청에 한정하고 원문을 저장하지 않습니다.
이 단계를 완료해도 IPv6 환경과 실제 시선 정확도/지연/클릭 안전성 검증이 남아 있으므로
일반 촬영 차단과 전체 개인정보 승인 false를 유지합니다.

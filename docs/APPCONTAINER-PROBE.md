# 방화벽 변경 없는 AppContainer 격리 실험

일반 UI용 격리 준비 경로를 구현했지만 촬영 차단은 유지합니다. 실행 성공만으로 실제 카메라
차단을 해제하지 않으며, 관리자 권한이나 방화벽/루프백 예외 규칙을 만들지 않습니다.
아래 날짜별 과거 기록의 미완료 항목은 당시 상태이며 최신 범위는 다음 절을 따릅니다.

## localhost 통신 예외 검사 (2026-10-02)

작업자 시작 전에 `NetworkIsolationGetAppContainerConfig`로 해당 프로필의 localhost
예외가 없는지 확인합니다. 예외 발견·조회 실패·잘못된 결과에서는 시작을 거부합니다.
다른 앱의 예외를 바꾸거나 이름/SID 목록을 기록하지 않습니다. API가 할당한 배열과 각 SID는
문서에 지정된 process heap으로 해제하며, 일부 해제 실패에도 남은 자원의 정리를 시도합니다.
[Microsoft API 계약](https://learn.microsoft.com/en-us/windows/win32/api/netfw/nf-netfw-networkisolationgetappcontainerconfig).

소스의 임시 촬영 차단 세션에서 이 검사와 token 검증·작업자/파이프 종료·해당 프로필/RX
정리를 확인했습니다: `work/session-loopback-source-e4e9da45f00741a3b734c9976d6aa1e4.json`,
2628ms. 지정 범위 `no_residue_observed`. 실제 촬영·추론·소켓 요청·입력은 없었습니다.
재빌드한 배포본의 같은 검사도 통과했습니다:
`work/session-loopback-packaged-3e9aebd18e084e33a92e2ee7b298a0c2.json`, 2516ms.
프로필/RX 제거와 지정 범위 정리를 확인했으며 실제 촬영·추론·통신·입력은 없었습니다.
관리자에 의한 실행 중 정책 변경이나 전체 통신 차단을 이 검사 하나로 증명하지 않습니다.

## 카메라 장치 클래스 권한 수정 (2026-10-01 13시, 최신 진단)

사용자가 승인한 일반 환경 OpenCV-only 5초 비교는 2988ms에 끝났으며 MSMF에서
1280×720 프레임 1개를 받았습니다. 이 짧은 결과로 영상 처리 fps나 시선 정확도를 평가하지
않습니다. 보고서: `work/camera-desktop-baseline-20261001-1310.json`.
프로세스·파이프·보고서 읽기 스레드 종료를 확인했으며 영상 자체는 저장/전송하지 않았습니다.

기존 `webcam` 이름 유래 SID만으로는 카메라 장치 클래스 권한이 빠져 있었습니다.
이름 SID에 카메라 장치 클래스 SID를 추가하고 부모/자식이 두 SID의 정확한 집합과 활성 상태를
검증하도록 수정했습니다. 순서만 다른 토큰은 허용하고 누락·중복·추가·비활성 SID는 거부합니다.
참고: [Microsoft MXC에 보고된 같은 권한 누락](https://github.com/microsoft/mxc/issues/1260).
이 이슈의 제안을 근거로 조사했으며, 아래 로컬 재검증으로 동작을 확인했습니다.

수정 후 격리 소스 생성·종료 성공:
`work/camera-source-devicesid-20261001-1315.json`, 2473ms,
trial `isolation-probe-ojzjw515`. 새 프로필/RX 제거와 지정 범위 `no_residue_observed` 확인.
이 소스 점검은 프레임 읽기/MediaPipe/Jev/실제 입력을 실행하지 않았습니다.
후속 OpenCV-only 격리 시험은 MSMF에서 1280×720 프레임 **161개**를 수신했습니다.
`work/camera-device-fixed-20261001-1320.json`, trial `isolation-probe-jcyjhlz7`.
보고서 전체 10575ms는 복사본 준비·실행·정리를 포함하며 카메라 작업자 제한은 10초,
자식 프레임 루프는 최대 7초입니다. 부모/자식 token·프로세스/파이프/reader 종료와
새 프로필/RX 제거 및 지정 범위 `no_residue_observed`를 확인했습니다.
MediaPipe/Jev/실제 입력/영상 저장·전송은 없었습니다. 일반 앱 촬영 차단은 유지합니다.

같은 명시적 5초 비교 승인 범위의 실행 명령:

```powershell
.venv314/Scripts/python.exe scripts/check_camera_device.py --desktop-baseline --allow-camera-check --report work/camera-desktop-new.json
```

이 명령은 임시 프로필이나 방화벽을 변경하지 않습니다. 격리 시험 결과와 다른 보고서 유형을
사용하므로 일반 환경의 성공을 격리 성공으로 잘못 집계하지 않습니다.

## 메타데이터 조회와 격리 소스 생성 분리 (2026-10-01 새벽, 이전 진단)

`scripts/check_camera_enumeration.py`는 기본적으로 초기화/속성/장치 개수만 비교합니다.
IMFActivate 목록을 조회하는 [MFEnumDeviceSources](https://learn.microsoft.com/en-us/windows/win32/api/mfidl/nf-mfidl-mfenumdevicesources)와
실제 소스 객체를 생성하는 [ActivateObject](https://learn.microsoft.com/en-us/windows/win32/api/mfobjects/nf-mfobjects-imfactivate-activateobject)는 구분합니다.
MFSTARTUP_NOSOCKET을 사용하며 장치 이름·경로를 수집하지 않습니다.

새 임시 프로필/RX 승인을 받은 메타데이터 검사만:

```powershell
.venv314/Scripts/python.exe scripts/check_camera_enumeration.py --allow-temporary-profile --report work/camera-enumeration-new.json
```

격리 안의 카메라 초기화도 사람이 별도로 승인한 경우에만 `--isolated-source-check`를 추가합니다.
이 플래그는 사람의 승인을 대신하지 않습니다. 소스 검사는 일반 토큰 baseline에서 실행하지 않고,
부모의 프로필 SID 및 webcam 전용 두 SID(이름·장치 클래스) 검증 후 자식을 재개합니다.
자식도 AppContainer 여부를 검사하고
거부 시 코드 3000으로 종료합니다. 카메라 1대일 때만 소스를 생성·종료하며 실행 제한은 6초입니다.
프레임 시작/읽기/저장/전송, MediaPipe/Jev/입력/네트워크 검사는 요청하지 않습니다.
실행 오류/timeout에서도 owned Job/파이프 정리를 먼저 확인하고 해당 임시 프로필/RX만 제거합니다.

- 메타데이터 보고서 `work/camera-enumeration-20261001-0411.json`, 1243ms:
  정상/격리 모두 초기화/속성 성공 및 카메라 1대 조회.
- 최종 소스 보고서 `work/camera-source-final-20261001-0430.json`, 1526ms:
  같은 장치 개수를 확인했지만 격리 소스 검사에서 native 접근 거부 `0x80070005`.
  자기 격리 검사 거부(3000)와 구분되며 소스 생성/종료 성공으로 보고하지 않습니다.
  소스 진단이 초기화/열거를 다시 수행하므로 이 코드 하나로 세부 OS 권한 원인을 단정하지 않습니다.
- 최종 helper의 일반 토큰 거부 경로: 카메라 초기화 전 코드 3000, 촬영 없음.
- 두 보고서와 중간 소스 시험의 프로필/RX 제거 및 지정 범위 no_residue_observed 확인.
  복사본/증거는 보존했고 원본 권한과 방화벽은 변경하지 않았습니다.

`diagnostic_completed=true`/종료 코드 0은 오류 비교가 완료됐다는 뜻이지 촬영/개인정보 합격이
아닙니다. 소스 검사 시 `camera_opened=null`, `frames_requested=false`, `frames_received=0`입니다.
실제 촬영/MediaPipe 성능이나 격리 밖 장치 열기는 이번 검사에 포함하지 않습니다.
당시 비격리 OpenCV-only 비교는 승인 요청 중이었으며, 이후 승인/수정 결과는 상단을 따릅니다.

## 카메라 전용 capability와 장치 점검 (2026-10-01, 완성 목표 검증)

`DeviceAccess`는 none/webcam만 허용합니다. 네트워크 capability 이름이나 임의 문자열은
거부하며 webcam 요청에서는 이름으로 도출한 SID와 카메라 장치 클래스 SID만 활성화합니다.
장치 클래스는 `KSCATEGORY_VIDEO_CAMERA`의 `{E5323777-F976-4F5B-9B55-B94699C46E44}`이며
SID는 `S-1-15-3-3845273463-1331427702-1186551195-1148109977`입니다. 두 SID 모두 같은
카메라 권한을 위한 것이며 마이크·네트워크 권한을 추가하지 않습니다. 부모는 재개 전 토큰을,
장치/합성/촬영 진입점은 native 초기화 전 자기 토큰을 확인합니다. 일반 촬영 차단은 유지합니다.
종료 미확인 시 native 소유자를 세션과 UI에 보유하고 이전 프로필/RX의 자동 재정리는 하지 않습니다.

사용자 승인 후 새 경로의 OpenCV-only 장치 점검:

```powershell
.venv314/Scripts/python.exe scripts/check_camera_device.py --allow-temporary-profile --allow-camera-check --report work/camera-device-new.json
```

기존 패키지를 새 시험 폴더에 복사하고 webcam-only 프로필을 만듭니다. 실행 준비와 보고서
읽기를 포함한 10초 deadline을 적용하며 만료 시 owned Job을 종료합니다. 자식은 최대 7초
안에서 두 백엔드를 시도합니다. 프레임은 프로세스 밖으로 전달하지 않고 개수·해상도·백엔드
및 정리 상태만 저장합니다. MediaPipe/Jev/실제 입력/네트워크 시험/방화벽 변경은 하지 않습니다.
사람의 촬영·임시 권한 승인이 먼저 필요하며 플래그는 그 승인을 대신하지 않습니다.

- 첫 MSMF 점검: `work/camera-device-20261001-0250.json`, 전체 3039ms, 열기 실패.
- 두 백엔드: `work/camera-device-backends-20261001-0315.json`, 전체 2925ms,
  MSMF/DirectShow 모두 열기 실패, camera_opened=false, 프레임 0개.
- 두 시험의 부모/자식 토큰 검사와 worker/파이프 종료, 프로필/RX 제거 확인 성공.
  해당 매핑·저장 폴더·시험 루트 DACL은 no_residue_observed. 전체 OS/하위 파일 감사는 아님.
- Windows 카메라 권한 Allow, Intel AVStream Camera 장치 OK/error 0, 앱 카메라 번호 0.
  비격리 비교 전에는 격리만이 원인이라고 단정하지 않습니다. 현재 5초 비교 승인 요청 중입니다.

합성 진단에는 카메라 권한을 사용하지 않습니다. 이번 zero-capability 시험에서는 실제
CameraWorker가 검은 256×256 이미지 3개를 처리하고 EOF 후 종료했습니다.
`work/isolation-probe-szpily6l/report.json`, 전체 작업자 검사 8356ms.
이는 새 webcam-only CameraSession 합성 경로, 720p LIVE_STREAM 처리 속도나 실제 얼굴의
추적 정확도를 검증한 것이 아닙니다. [통신 증거와 한계](NETWORK-PROBE.md).

최종 자기 토큰 검증 진입점을 포함한 재조립 후 다시 확인했습니다.
`work/isolation-probe-fzlomb1d/report.json`: TCP 거부 확인, 검은 이미지 3개 수신/단조 timestamp,
EOF 후 종료 0, 전체 작업자 검사 7038ms. 최초 연동 실패 `isolation-probe-ete24av3`은 SDK를
시작하기 전에 SID 변환 함수명 오류가 났고 journal은 acl_removed에 멈췄습니다. 이를 수정했습니다.
이 두 시험과 앞선 `isolation-probe-szpily6l`의 매핑/저장 폴더/시험 루트 DACL을 같은 사용자
환경에서 읽기 전용으로 확인하여 no_residue_observed를 관찰했습니다. 상태 파일만으로
정리 성공을 추정하거나 기존 프로필/권한을 다시 제거하지 않았습니다. 보고서/복사본은 보존했습니다.

## 백그라운드 세션과 일반 UI 연결 (2026-10-01)

`CameraSession`은 한 번만 사용하는 준비/실행/종료 소유자입니다. UI는 준비 중 취소할 수
있으며 정리가 끝날 때까지 소유자를 유지합니다. 재시작은 기존 세션 종료 후 한 번만 실행하고
창 닫기는 입력부터 중단한 뒤 타이머로 종료를 기다립니다. UI 스레드에서 준비나 join을 하지 않습니다.
촬영 차단이 해제된 이후의 준비는 이번 앱 실행에 한정된 명시적 동의가 필요하며 취소가 기본입니다.
현재 차단 상태에서는 UI가 프로필 생성이나 동의창을 시작하지 않습니다.

작업자 종료와 파이프 닫힘을 확인한 뒤 새 복사본의 RX와 생성한 프로필만 제거합니다.
종료를 확인하지 못하면 프로필·권한과 정리 기록을 검토용으로 남기고 재시작을 차단합니다.
오래된 기록을 읽었다고 이전 프로필·권한을 제거할 권한이 생기지 않습니다.

사용자 승인 후 실행한 촬영 차단 전용 검사:

```powershell
.venv314/Scripts/python.exe -m gaze_mouse --camera-session-test --allow-temporary-profile --data-dir work/session-source-new --report work/session-source-new.json
.\dist\GazeMouse\GazeMouse.exe --camera-session-test --allow-temporary-profile --data-dir work/session-packaged-new --report work/session-packaged-new.json
```

플래그는 사람의 승인을 대신하지 않습니다. 새 data-dir/보고서 경로를 사용해야 합니다.
카메라 차단이 없는 경우, 다른 진단 옵션과 혼합한 경우, 승인 플래그나 필수 경로가 없는 경우는 거부합니다.
실제 카메라·MediaPipe 추론·소켓/통신 시험·실제 입력·방화벽 변경은 요청하지 않습니다.

- 소스: `work/session-source-20261001-0104.json`, 복사본 `isolation-probe-oy5uumo6`, 2514ms.
- 배포본: `work/session-packaged-20261001-0124.json`, 복사본 `isolation-probe-1wy23akk`, 2632ms.
- 두 시험 모두 토큰 확인·촬영 차단·종료·파이프 닫힘·프로필/RX 제거가 성공했습니다.
  같은 사용자 실행 환경의 프로필 매핑·저장 폴더·시험 루트 DACL에서 잔여 항목이
  관찰되지 않았습니다(`no_residue_observed`). 전체 OS/하위 파일 권한 감사는 아닙니다.

시간은 전체 준비·종료 진단 시간이며 포인터 지연이나 선택 완료 시간이 아닙니다.
시험 복사본·집계 보고서는 보존했습니다. 새 세션 경로의 합성 추론·전체 통신 경로·실제 카메라
검증은 남아 있으며 `camera_capture_authorized`와 `network_privacy_verified`는 false입니다.

## 격리 준비 코드 공통화 (2026-09-30, 추가 30분)

`IsolationWorkspace.prepared()`가 검증된 패키지에서 새 작업자/모델 복사본을 만들고,
새 프로필과 그 복사본의 RX 권한만 소유합니다. Windows 프로필 API와 패키지 검사를
앱 내부 모듈로 분리했으며 촬영 차단 진단도 이 경로를 공유합니다. 개발 스크립트는
README의 편집 가능 패키지 설치를 포함한 개발 환경에서 실행해야 합니다.

이 API는 작업자를 실행하거나 촬영을 승인하지 않습니다. 호출자는 컨텍스트 안에서
작업자를 종료하고 파이프를 닫아야 하며, 그 뒤 해당 RX와 프로필을 정리합니다.
정리 시 폴더의 실제 위치·링크 여부·파일 ID를 재검사하고, 재사용·일반 실행 우회는
허용하지 않습니다. 복사본과 집계 보고서는 보존합니다. 중단된 세션 기록을 읽었다고
다른 세션의 권한을 제거할 권한이 생기지는 않습니다.

현재는 촬영 차단 전용 진단에서만 사용하며 일반 UI의 자동 준비/비동기 연결은 남아 있습니다.
이번 변경의 모의 시험과 기존 안전한 배포 진단은 새 프로필의 실제 생성·정리 시험,
실제 카메라 접근 또는 네트워크 검증을 대신하지 않습니다.
[프로필 생성 계약](https://learn.microsoft.com/en-us/windows/win32/api/userenv/nf-userenv-createappcontainerprofile),
[프로필 제거와 열린 핸들 조건](https://learn.microsoft.com/en-us/windows/win32/api/userenv/nf-userenv-deleteappcontainerprofile).

## 실제 작업자 실행 경로 연결 (2026-09-30, 추가 45분)

`CameraWorker`와 배포 EXE의 촬영 차단 진단에서 준비된 AppContainer 실행을 지원합니다.
`SECURITY_CAPABILITIES`에 capability를 추가하지 않고, 생성 시 Job/표준 핸들 제한과
함께 연결합니다. 자식을 재개하기 전에 토큰의 AppContainer 여부, capability 0개,
요청 SID 일치를 독립적으로 확인합니다. 실패 시 일반 실행으로 재시도하지 않습니다.
토큰의 SID 포인터는 반환 버퍼 안인지 먼저 검사하며 모든 네이티브 메모리/핸들을 정리합니다.
[프로세스 속성 계약](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute),
[토큰 SID 구조](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-token_appcontainer_information).

승인된 촬영 차단 전용 시험:

```powershell
.venv314/Scripts/python.exe scripts/check_isolated_worker.py --allow-temporary-profile --parent-mode packaged
```

플래그 자체는 사용자 승인을 대신하지 않습니다. 이 명령은 새 시험 복사본에만 RX를 부여하고
기존 카메라 차단 응답·종료·파이프 정리를 확인합니다. 실제 카메라, MediaPipe 추론,
소켓/통신 검사, 방화벽/루프백 예외 변경은 하지 않습니다. 원본 패키지 권한은 변경 대상이 아닙니다.
`source` 모드는 개발 소스를 부모로 사용하며 `packaged`는 실제 GazeMouse.exe를 부모로 사용합니다.
보고서는 4KB 제한, 중복/추가 필드 거부, 실제 bool 검사를 거쳐 읽습니다.

실행 제한 안에서는 프로필 생성 실패 후 멈췄습니다(`isolation-probe-d8ktz5rt`).
승인된 실행 제한 밖의 소스 부모 시험은 `isolation-probe-qst8hnjh`에서 성공(2653ms).
패키지 부모 시험은 `isolation-probe-rv6gmoj3`(5487ms), `isolation-probe-g_0ss936`(3552ms),
최종 정리 관찰까지 포함한 `isolation-probe-cxtt9bnl`(2852ms)에서 성공했습니다.
시간은 전체 진단/준비·정리 시간이며 시선 포인터 지연이나 목표 선택 완료 시간이 아닙니다.

성공 시험에서 프로필/추가 권한 제거를 기록하고, Windows의 해당 프로필 매핑·저장 폴더·
시험 폴더 루트 DACL을 읽기 전용으로 확인하여 `no_residue_observed`를 얻었습니다.
최종 도구는 이 관찰을 보고서에 포함하고 관찰이 미완료/실패하면 종료 코드 1을 반환합니다.
다른 사용자 실행 환경의 파일은 접근이 거절될 수 있어, 같은 시험 실행 환경에서 확인합니다.
이것은 전체 OS나 모든 하위 파일의 권한을 감사했다는 뜻이 아닙니다.

일반 UI는 프로필/복사본/권한을 자동 준비하지 않습니다. 추론·실제 카메라 접근 및 전체 통신
경로 검증도 남아 있습니다. `camera_capture_authorized`와 `network_privacy_verified`는 false,
기존 촬영 차단은 유지합니다. 시험용 복사본/보고서는 work에 남기고 임시 프로필·권한만 제거했습니다.

## 범위와 승인

실행마다 고유한 Windows 사용자별 AppContainer 프로필과 `work/isolation-probe-*`
시험 폴더를 만듭니다. 해당 새 폴더에만 프로필 SID의 읽기/실행 권한을 부여합니다.
종료 시 추가한 권한과 생성한 프로필을 제거하고, 실패하면 그 사실을 보고합니다.
이미 존재하는 프로필을 재사용하거나 삭제하지 않습니다. 시험용 EXE와 보고서는
프로젝트 work 폴더에 남으며 카메라 영상이나 API 키를 포함하지 않습니다.

프로필/권한 생성은 먼저 사용자의 명시적 승인을 받아야 합니다. 아래 플래그 자체가
사용자 승인을 대신하지 않습니다. 기존 Windows .NET Framework 컴파일러를 사용하므로
별도 설치하지 않습니다.

### 생성 시 종료 보호와 정리 상태 기록 (2026-09-30)

진단 실행기는 `PROC_THREAD_ATTRIBUTE_JOB_LIST`로 자식을 생성 순간부터 자신의
`KILL_ON_JOB_CLOSE` Job에 포함합니다. 생성 후 수동 할당 사이에 부모가 종료되는 틈을
없애며, 이 속성 설정이 실패하면 자식을 생성하지 않습니다. 격리 토큰을 확인할 때까지
자식은 계속 일시 중지 상태입니다. [Microsoft API 계약](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute).

카메라·네트워크·프로필 없이 일반 대기 자식으로 정상 종료, 부모 비정상 종료,
자식 재개 전 부모 종료를 실제 Windows에서 확인했습니다. 이는 Job 동작 확인이며,
새 생성 방식과 AppContainer 토큰/MediaPipe의 결합 시험은 아직 수행하지 않았습니다.
당시 메인 앱 CameraWorker에는 아직 적용하지 않았고 카메라 차단도 유지했습니다.
2026-09-30에는 메인 작업자에도 생성 시 Job 수명 보호를 연결했습니다.
AppContainer 격리 통합과 카메라 차단 해제는 하지 않았습니다. [현재 경계](NETWORK-PROBE.md).

새 시험은 프로필 생성/ACL 부여 전에 `cleanup-state.json`에 예정 단계를 기록하며,
정리가 끝나면 완료 상태를 기록합니다. 임시 파일 flush 후 원자적 교체를 사용합니다.
저장 실패 시 작업을 계속 진행하지 않지만, 이미 시작한 정리 작업은 기존 finally가 수행합니다.
상태에는 임시 프로필 이름·SID·단계만 포함하고 영상·얼굴·API 키·UI 후보는 포함하지 않습니다.

```powershell
.venv314/Scripts/python.exe scripts/audit_isolation.py
```

이 도구는 work 바로 아래의 시험 폴더만 읽고, 프로필/프로세스/ACL을 변경하거나
파일을 삭제하지 않습니다. `reported_clean`은 파일이 정리 완료를 기록했다는 뜻이지
Windows의 실제 잔여 자원이 없음을 확인했다는 뜻이 아닙니다. 미완료·손상·읽기 실패·
미커밋 임시 파일은 review로 남깁니다. 과거 보고서는 정리 플래그가 실제 JSON true인
경우에만 reported_clean으로 분류합니다. 링크된 시험 폴더/파일은 따라가지 않습니다.
실제 OS 잔여 자원 조회와 사용자 승인된 정리 기능은 다음 단계입니다.

### 읽기 전용 OS 관찰 (2026-09-30 추가 20분)

```powershell
.venv314/Scripts/python.exe scripts/audit_isolation.py --os-check --save-report
```

유효한 시험 UUID 이름에 한해서 SID를 파생하고, 현재 사용자에게서 정확히 해당 SID의
등록 매핑(Moniker), LOCALAPPDATA/Packages의 해당 이름, 시험 폴더 루트의 DACL을 읽습니다.
SID 파생 성공을 프로필 존재로 간주하지 않습니다. 기록의 SID가 파생 SID와 다르면
조회하지 않습니다. [SID 파생 API](https://learn.microsoft.com/en-us/windows/win32/api/userenv/nf-userenv-deriveappcontainersidfromappcontainername),
[DACL 읽기 API](https://learn.microsoft.com/en-us/windows/win32/api/aclapi/nf-aclapi-getnamedsecurityinfow).
등록 매핑 경로는 Windows 구현 세부사항이므로 장기 호환성을 보장하지 않습니다.

단순 allow/deny ACE만 SID를 비교하고, 지원하지 않는 ACE가 있으면 완전한 부재로
판정하지 않습니다. 관련 SID 항목이 있으면 residue_observed, 세 조회에서 모두
부재인 경우에만 no_residue_observed, 권한 거부/링크/불일치 등은 unknown입니다.
기록을 읽을 수 없거나 유효한 이름이 없으면 OS 조회도 not_checked로 남깁니다.
하위 폴더 ACL, 실행 중 프로세스, 다른 Windows 자원은 검사하지 않으므로
os_cleanup_verified는 여전히 false이며 이 결과를 삭제 승인으로 사용하지 않습니다.

기본 실행은 JSON 출력만 합니다. --save-report는 work에 새 집계 파일을 생성하고
기존 보고서를 덮어쓰지 않습니다. 이 옵션도 시스템 자원은 읽기만 합니다.
등록 키 생성/삭제, 프로필 생성/삭제, ACL 변경, 카메라·네트워크 실행은 없습니다.

현재 제한된 실행 환경에서는 과거 시험 보고서와 ACL 읽기가 접근 거부됐으나,
승인된 제한 밖 읽기 전용 점검에서는 15개 시험에서 세 조회 모두 잔여 항목을
관찰하지 않았습니다. 1개는 식별 기록이 없어 조회하지 않았습니다.
실제 전체 정리, 격리 런타임 통신, 카메라 권한의 검증을 대신하지 않습니다.

```powershell
.venv314/Scripts/python.exe scripts/appcontainer_probe.py --allow-temporary-profile
```

기본 시험은 IPv4/IPv6 루프백 TCP 연결만 비교합니다. 외부 TCP 연결 검사는
`--public-tcp-check`를 추가합니다. 이때 `1.1.1.1:443`에 일반/격리 TCP 연결을 비교하며
HTTP, TLS, DNS 질의, 인증키, 앱 데이터는 보내지 않습니다. 상대 서버에는 연결 시도의
IP 주소 등 네트워크 메타데이터가 보일 수 있습니다.

## 2026-09-29 네트워크 단독 결과

- 일반 실행: IPv4/IPv6 루프백 연결 성공.
- 격리 실행: 루프백은 각각 2초 시간 초과. 권한 거부로 오인하지 않으며 원인 확정 아님.
- 공용 IPv4 시험: 일반 실행은 연결 성공, 격리 실행은 `SocketError.AccessDenied`.
- Windows가 생성한 실제 토큰에서 AppContainer 여부와 capability 수 0을 확인한 뒤에만
  일시 중지된 자식 프로세스를 실행했습니다. 토큰 불일치/조회 실패 시 실행하지 않습니다.
- 프로필 및 시험 폴더의 추가 권한 제거 성공. 방화벽/카메라/MediaPipe 사용 없음.
- 결과: `work/isolation-probe-agzueaxi/report.json`.

이는 공용 IPv4 TCP 1개 경로와 기본 실행 환경에 대한 근거입니다. IPv6 인터넷,
UDP/DNS, 서비스 위임, 실제 카메라 접근, IPC 및 배포 위치 변경은
아직 검증되지 않았습니다. 보고서의 `network_privacy_verified`와
`camera_capture_authorized`는 계속 false입니다.

## 합성 런타임 단계 (별도 승인 필요)

`--synthetic-runtime-check`는 별도 사용자 승인을 받은 뒤에만 사용합니다.
공용 TCP 접근 거부와 실제 토큰 검사에 모두 성공해야 실행하며, 원래 배포 폴더의
권한을 바꾸지 않고 별도 카메라 진단 EXE를 시험 폴더에 복사합니다.

2026-10-02 보호 보완: Probe 자체도 전달받은 `--profile-sid`와 capability-free 현재
토큰을 MediaPipe import 전에 확인합니다. 부모는 이 확인 필드가 없는 이전 집계 보고서나
network_privacy_verified=true를 합격으로 받지 않습니다. **Probe 재빌드가 필요하며**,
이번 보완 뒤 합성 추론을 재실행한 것은 아닙니다. 기존 합성 결과는 당시 경로의 과거 증거입니다.

검은 이미지 30개를 처리하고, 생성한 프로필 내부 Temp에만 집계 결과를 기록합니다.
부모 환경의 키/설정을 넘기지 않는 제한된 환경 변수를 사용합니다. 이 검사는 실제
카메라를 열지 않지만 MediaPipe가 진단 통신을 시도할 수 있으므로, 전체 통신 경로
차단이 미검증이라는 위험을 설명하고 허락을 받아야 합니다.

사용자가 별도로 **격리 환경의 합성 시험을 허용**한 뒤 실행했습니다. 실제 얼굴/카메라
시험이나 격리 밖 MediaPipe 실행까지 허용된 것은 아닙니다.

```powershell
.venv314/Scripts/python.exe scripts/appcontainer_probe.py --allow-temporary-profile --public-tcp-check --synthetic-runtime-check
```

### 합성 런타임 결과

- MediaPipe 0.10.35, 검은 이미지 30개 제출/수신, 타임스탬프 일치, 얼굴 없음 판정 통과.
- 공용 IPv4 TCP는 정상 환경에서 연결, 격리 환경에서 접근 거부를 먼저 확인했습니다.
- 정상 종료 코드 0. 임시 프로필과 시험 폴더에 추가한 권한 제거 성공. 실제 카메라와
  마우스 입력을 사용하지 않았으며 방화벽 변경도 없습니다.
- 두 번 성공: `work/isolation-probe-lkt4gu9h/report.json`,
  `work/isolation-probe-umh5idhy/report.json`.
- 첫 성공 실행의 로그에 Clearcut 진단 전송 실패(`Status_ConnectFailed: 12007`)가 있습니다.
  이 오류는 전송 내용이나 모든 통신 경로의 차단을 입증하지 않습니다. 패킷 감사는 미실시입니다.
- 앞선 실패는 PyInstaller 임시 폴더 초기화 단계였습니다. 이미 리디렉션된 `LOCALAPPDATA`를
  전달하면 Windows가 다시 리디렉션하여 `Packages/AC`가 중첩됐습니다. 원래 기본 경로를
  전달하고 Windows에 리디렉션을 맡겨 해결했습니다. 환경 변수는 허용 목록만 전달합니다.
- 로그는 합성 자식의 마지막 8KB만 로컬 시험 폴더에 보존합니다. 로컬 경로가 포함될 수
  있으므로 보고서/로그를 그대로 공개 배포하지 않습니다. 사용자 키/영상/UI 후보는 전달하지 않습니다.

이 결과는 **격리된 합성 런타임 실행 가능성** 검증이지 카메라 기능 완료가 아닙니다.
메인 앱의 실행 경로에는 아직 적용하지 않았습니다. 전체 통신 경로 검사,
배포 경로, 카메라 접근과 권한 최소화가 다음 단계이며, 실제 얼굴 시험 전에
격리 경계를 검증해야 합니다. 실패 시 비격리 실행으로 자동 전환하지 않습니다.

## 실제 CameraWorker의 합성 IPC 시험 (2026-09-29 추가 10분)

`--synthetic-worker-check`는 앱에 포함된 작업자 EXE의 **복사본**을 사용합니다.
메인 배포물에 있는 모델의 SHA256을 확인하고 새 시험 폴더 안에만 복사합니다.
기존 실행 파일·모델·폴더 권한은 변경하지 않습니다. 이전 Probe 시험과 달리
이 작업자의 기존 합성 모드는 256×256 검은 이미지 3개를 처리합니다.

```powershell
.venv314/Scripts/python.exe scripts/appcontainer_probe.py --allow-temporary-profile --public-tcp-check --synthetic-worker-check
```

- 네트워크 단독 사전 검사와 실제 격리 토큰 검사는 동일하게 적용합니다.
- 자식에는 stdin 읽기/ stdout 쓰기/ stderr 로그 핸들만 명시적으로 상속합니다.
  부모 쪽 파이프 끝은 상속하지 않습니다. IPC에는 기존 4KB 제한 JSON 규약만 사용합니다.
- 관찰값 3개의 얼굴 없음/특징 없음/증가하는 타임스탬프를 검사한 뒤 stdin을 닫아
  종료를 요청합니다. 수신 제한 20초, 이후 정상 종료 대기 5초이며 실패하면 자신이
  시작한 자식만 종료합니다. 손상/과대/추가 메시지는 성공으로 인정하지 않습니다.
- 두 번 성공: `work/isolation-probe-n86yh_fz/report.json`,
  `work/isolation-probe-clei6pyq/report.json`. 각각 3개 수신, EOF 전달, 종료 코드 0,
  프로필 및 추가 ACL 제거 성공. 실제 카메라·얼굴·마우스 입력·방화벽 변경 없음.
- 전체 자동 테스트 275개와 ruff 검사/포맷 통과. 이 중 새 IPC 진단 테스트 14개는
  메시지 분할, 잘못된 필드/순서/개수, 시간 초과, 사전 조건과 플래그 충돌을 검사합니다.

이는 작업자 **합성 모드의 격리 IPC 호환성** 검증입니다. 메인 앱의 `CameraWorker.start`
실행 경로는 아직 격리 실행으로 바꾸지 않았고, 실제 카메라 접근도 시험하지 않았습니다.
네트워크 전체 차단 판정 및 카메라 허용 플래그는 여전히 false입니다.

## 종료/시간 초과 보호 검증 (2026-09-30)

격리 진단 실행기는 자식을 일시 중지 상태로 생성하고, 이름 없고 상속되지 않는 Windows
Job Object에 연결한 뒤 토큰을 검사하고 실행합니다. `KILL_ON_JOB_CLOSE`만 설정하며
breakaway는 허용하지 않습니다. Job 생성/설정/연결 실패 시 자식을 재개하지 않습니다.
당시 메인 앱에 아직 연결하지 않은 실행 수명 보호였습니다. 2026-09-30에 실제 작업자에도
Job 보호를 연결했지만 AppContainer는 아직 통합하지 않았습니다. 네트워크 격리의 대체물이 아닙니다.

- 자동 네이티브 시험에서 Job 없는 부모 종료 시 자식이 생존하는 비교군을 확인하고,
  Job을 사용하는 정상 종료/`os._exit` 종료에서 자식이 종료됨을 확인했습니다. 이 시험은
  잠만 자는 자체 Python 자식만 사용하며 MediaPipe/카메라/네트워크/프로필을 사용하지 않습니다.
- `--lifecycle-check`는 AppContainer 안의 대기용 C# 자식을 200ms 제한으로 실행합니다.
  예상한 시간 초과 **및 프로세스 종료 확인**이 모두 있어야 합격합니다. 예상 밖 정상 종료나
  정리 실패는 성공으로 바꾸지 않습니다.
- Job 적용 후 실제 Worker의 합성 IPC와 수명 검사 통과:
  `work/isolation-probe-oq4n6tii/report.json`. 앞선 IPC 단독 실행도 통과:
  `work/isolation-probe-54lb0njy/report.json`.
- `--worker-check-mode early-eof`는 자식을 재개하자마자 부모 stdin을 닫습니다.
  관찰값 수신 후 종료하는 기본 시험과 달리 **초기화 시간도 포함**하므로 20초 제한을 둡니다.
  `work/isolation-probe-o0mejggu/report.json`: 관찰값 출력 없이 종료 코드 0, 전체 8,220ms.
  앞선 5초 제한 실행(`work/isolation-probe-jok3c4tz/report.json`)은 시간 초과였으며
  자식/프로필/추가 ACL 정리는 성공했습니다. 8.2초 지연의 세부 원인은 아직 분리 측정하지
  않았고 즉시 취소 성능 합격으로 보지 않습니다. 앱의 기존 종료 제한은 변경하지 않았습니다.
- 초기 취소 모드는 MediaPipe 초기화 여부를 확인할 수 없으므로 `mediapipe_started: null`을
  유지합니다. 정상 관찰값 3개 수신과 초기 취소 성공을 같은 합격 항목으로 처리하지 않습니다.
- 전체 **294개 테스트**, ruff 검사/포맷 통과. 실제 얼굴/카메라/마우스와 방화벽 변경 없음.

```powershell
.venv314/Scripts/python.exe scripts/appcontainer_probe.py --allow-temporary-profile --public-tcp-check --synthetic-worker-check --lifecycle-check
.venv314/Scripts/python.exe scripts/appcontainer_probe.py --allow-temporary-profile --public-tcp-check --synthetic-worker-check --worker-check-mode early-eof --lifecycle-check
```

남은 경계: Job은 실행 중인 자식을 정리하지만, **진단 부모 자체가 죽었을 때 프로필/ACL의
finally 정리까지 보장하지 않습니다.** 이번 AppContainer 시험에서는 부모를 강제 종료하지
않았고 모두 정상 정리했습니다. 제품 통합에는 별도의 시작 시 복구/정리 설계가 필요합니다.
실제 카메라 접근과 IPv6/UDP/DNS/서비스 위임을 포함한 전체 통신 차단은 여전히 미검증입니다.

## 시작 취소 지연 개선 (2026-09-30 추가 10분)

명시적 `--startup-timing`으로만 stderr에 고정 단계명과 monotonic 시각을 기록합니다.
부모 보고서는 허용 목록 안의 단계와 0~60초 범위 시간만 집계하고 stdout IPC를 변경하지 않습니다.

- 수정 전 `work/isolation-probe-gpij1pu2/report.json`: 총 9,676ms. Python 진입 611ms,
  main 626ms, import 완료 7,660ms, 모델 준비 9,382ms. import 7,034ms와 모델 생성
  1,722ms가 주요 지연이었으며 초기 취소에도 해당 초기화를 진행했습니다.
- 합성 모드 시작 시 부모 파이프를 동기 검사해 EOF면 import 전에 종료하도록 변경.
  감시 스레드의 첫 검사도 즉시 수행하며 import 중 취소는 모델 생성 전에 확인합니다.
- 수정 후 `work/isolation-probe-rnzfzze3/report.json`: 총 713ms, Python 진입 679ms,
  취소/종료 695ms. import/model 단계 없이 정상 종료. 시간 초과 정리 검사와 프로필/ACL
  정리도 성공했습니다. 이 두 실행은 단일 비교이며 통계적 성능 보장으로 사용하지 않습니다.
- 전체 300개 테스트와 ruff 검사/포맷 통과. CameraWorker만 재빌드. 실제 카메라·마우스·
  방화벽 변경 없음. 메인 앱의 격리 통합 및 전체 네트워크 검증은 계속 남아 있습니다.

## 참고 자료

읽기 전용 `audit_isolation.py --os-check`는 잔여 관찰, 미검사/불명 결과 또는
시험 폴더가 없으면 종료 코드 1을 반환합니다. 모두 `no_residue_observed`일 때만
0이며, 이 경우에도 전체 Windows 정리를 보증하지 않고 `os_cleanup_verified=false`입니다.
기본 메타데이터 목록 조회는 종료 코드 0이며 OS 검증으로 해석하지 마세요.
JSON의 `summary`, `os_check_requested`, `exit_code`로 자동화에서 결과를 구분할 수 있습니다.

- [Microsoft AppContainer 실행 절차](https://learn.microsoft.com/en-us/windows/win32/secauthz/implementing-an-appcontainer)
- [Microsoft 네트워크 격리 진단: 기본 필터와 패킷 drop](https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/troubleshooting-uwp-firewall)
- [프로필 삭제와 정리 시 주의점](https://learn.microsoft.com/en-us/windows/win32/api/userenv/nf-userenv-deleteappcontainerprofile)
- [Windows 자식 프로세스의 파이프 상속과 EOF 처리](https://learn.microsoft.com/en-us/windows/win32/procthread/creating-a-child-process-with-redirected-input-and-output)
- [Windows Job Object 수명과 마지막 핸들 종료](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)

루프백을 허용하도록 예외 규칙을 만들거나, 실패한 격리 실행을 일반 실행으로 대체하지 마세요.

# Qt/PySide 라이브러리 교체 경로

이 문서는 현재 onedir 실행본의 라이브러리 교체·재패키징 절차를 설명한다. 2026-10-30에는
Qtbase의 네 라이브러리와 플러그인 세 개를 소스 빌드하고 별도 앱 복사본에서 로드·실행했다.
전체 Qt/PySide 모듈의 대응 소스 검토와 배포 검증은 아직 남아 있다.
[Qt 공식 안내](https://www.qt.io/development/open-source-lgpl-obligations)는 사용한 라이브러리의
대응 소스 제공과 사용자가 교체한 라이브러리로 실행할 수 있는 경로를 별도로 설명한다.
아래 절차만으로 전체 재배포 조건 검토가 끝났다고 판단하지 않는다.

## Qtbase 7개 DLL 교체 검증 · 2026-10-30

전날 시간 제한으로 중단했던 빌드를 이어서 완료했다. OpenSSL runtime·DTLS·Vulkan을
활성화한 구성으로 Core·Gui·Widgets·Network 및 Windows·offscreen·JPEG 플러그인을 만들었다.
`scripts/check_qt_replacement.py`로 패키지의 바이너리 183개에서 일반·지연 로드 import를
확인했고, 네 Qt DLL에 필요한 심볼 누락은 0개였다. 이전 비호환 빌드에서는 Gui 24개와
Network 63개의 누락을 같은 도구로 재현해 거부했다.

별도 프로세스에서 DLL 7개의 실제 로드 경로·해시와 수정 Core의 빌드 설명을 확인했다.
시험 앱의 자체 점검과 offscreen 화면 실행은 일반 사용자 환경에서 각각 exit 0으로
종료했고, 두 실행에서 새 Core·Gui·Widgets를 실제 관찰했다. 첫 샌드박스 실행은 60초
watchdog로 중단된 실패 기록으로 보존했다. 일반 사용자 환경의 재시도 성공으로 이를 덮어쓰지 않는다.

검사 도구·고지 관련 61개 검사가 통과했다. OpenSSL 및 새 Vulkan 헤더의 원문 고지를
시험 복사본에 포함했으며, 보호 payload를 별도 로컬 폴더로 재패키징해 1,337개 목록 파일의
해시와 교체 DLL 7개의 보존을 확인했다. 도우미는 실행하지 않았고, 설치 앱의 EXE와 기존
DLL 7개는 전후 해시가 같았다. 설치·촬영·추론·외부 통신 탐침·실제 입력은 수행하지 않았다.

이는 Qtbase 일부의 교체 경로 검증이다. Svg·추가 이미지 플러그인·PySide·Shiboken 전체의
재빌드나 대응 소스 제공 검토, 실제 시선 정확도·성능·개인정보·정식 배포 합격은 남아 있다.
[검증 범위와 파일 해시](test-results/2026-10-30-qtbase-replacement/summary.json).

## 현재 실행본의 구조

2026-10-28 만든 `dist/adaptive-calibration-20261028-01/GazeMouse`를 기준으로 한다.

- Qt DLL은 `_internal/PySide6`에 별도 파일로 있다. 포함 모듈은 Core, Gui, Network,
  Svg, Widgets 6.11.2다. 플랫폼·이미지 플러그인은 그 아래 `plugins`에 있다.
- PySide6 바인딩과 Shiboken6도 별도 동적 라이브러리다. 교체할 때 x64, Qt/PySide6
  버전, release 빌드, MSVC 런타임과 플러그인의 ABI 호환성을 함께 맞춰야 한다.
- `ProtectedRuntime.open()`은 설치 경로·소유자·쓰기 권한·링크·실행 중 변경을 검사한다.
  제품 코드에 특정 Qt DLL의 SHA256을 고정해 두지는 않는다. 배포 검사에서 사용하는
  파일 해시 영수증과 이 실행 중 경로 보호는 구분한다.
- 카메라를 사용할 최종 실행본과 보호 도우미는 고정 Program Files 경로에 함께 설치한다.
  도우미의 관리자 실행에는 Qt/PySide6를 포함하지 않는다. 라이브러리 교체를 위해
  Windows 보안 설정이나 폴더의 쓰기 권한을 완화할 필요는 없다.

## 별도 복사본에서 교체하고 실행 확인하기

먼저 사용자가 수정·빌드한 호환 라이브러리와 해당 소스·패치·빌드 명령을 준비한다.
버전이 다른 DLL을 하나씩 섞는 대신 호환되는 라이브러리와 플러그인 묶음을 사용한다.
아래 명령은 프로젝트 루트의 PowerShell에서 실행한다.

```powershell
$replacementId = [guid]::NewGuid().ToString('N')
$replacementRoot = Join-Path (Get-Location) ('dist/qt-replacement-' + $replacementId)
$replacementPackage = Join-Path $replacementRoot 'GazeMouse'
if (Test-Path -LiteralPath $replacementRoot) { throw 'Use a fresh output directory.' }
New-Item -ItemType Directory -Path $replacementRoot | Out-Null
Copy-Item -LiteralPath '.\dist\adaptive-calibration-20261028-01\GazeMouse' `
    -Destination $replacementPackage -Recurse
```

Qtbase의 Core·Gui·Widgets·Network와 Windows·offscreen·JPEG 플러그인 7개를 교체할
때는, 기존 개발 환경의 `pefile`로 먼저 읽기 전용 정적 검사를 실행할 수 있다.
`$replacementBuild`에는 해당 7개 파일의 `bin`·`plugins` 폴더가 있는 빌드 경로를 지정한다.

```powershell
& .\.venv314\Scripts\python.exe .\scripts\check_qt_replacement.py `
    --package $replacementPackage --build $replacementBuild `
    --report (Join-Path $replacementRoot 'static-imports.json')
if ($LASTEXITCODE -ne 0) { throw 'Import check failed; do not apply these DLLs.' }
```

검사는 교체할 DLL 자체와 패키지의 모든 EXE·DLL·PYD가 요구하는 네 Qt DLL의 일반·지연
로드 심볼을 함께 비교한다. 잘린 export 목록, 빠진 플러그인 진입점, x64가 아닌 교체 DLL과
검증하지 못한 ordinal import는 통과시키지 않는다. 결과에는 검사한 교체 파일의 SHA256을
기록한다. 라이브러리를 로드하거나 복사하지 않으며, 검사 후 파일이 달라졌다면 다시 검사한다.
이 검사는 다른 DLL의 전체 의존성, 실제 실행·기능·개인정보 또는 전체 배포 적합성의 판정은 아니다.

이 복사본의 `_internal/PySide6`와 필요한 바인딩/플러그인을 사용자가 빌드한 파일로
교체한다. 원래 실행본, 설치된 앱, 보정 파일은 수정하지 않는다. 라이브러리가 교체된 뒤
기존 배포 영수증의 해시 일치를 주장하거나 기존 영수증을 덮어쓰지 않는다.

카메라 없는 점검은 다음과 같다. 첫 명령은 모델·UIA·JPEG 코덱과 오프라인 Jev를
확인하고, 둘째 명령은 별도 설정 경로의 미리보기를 잠깐 띄운 뒤 종료한다.
실제 시선 정확도·통신 개인정보·카메라 보호 도우미의 검증은 이 두 점검에 포함되지 않는다.

```powershell
$replacementReport = Join-Path $replacementRoot 'self-test.json'
& (Join-Path $replacementPackage 'GazeMouse.exe') --self-test --report $replacementReport
if ($LASTEXITCODE -ne 0) { throw 'Replacement self-test failed; preserve the evidence.' }
& (Join-Path $replacementPackage 'GazeMouse.exe') --smoke-test --no-camera `
    --data-dir (Join-Path $replacementRoot 'smoke-profile')
if ($LASTEXITCODE -ne 0) { throw 'Replacement smoke test failed; preserve the evidence.' }
```

## 보호 도우미와 함께 다시 패키징하기

카메라 사용까지 확인하려면 기존 설치 폴더에서 DLL만 바꾸기보다, 위 복사본을 사용해
새 보호 payload와 설치 파일을 만든다. 먼저 기존 `smoke-profile`이 실행 패키지 밖에
있고 카메라 없는 점검이 끝났는지 확인한다. 이 단계에는 프로젝트의 기존 Python 3.14.7
빌드 환경과 PyInstaller 6.22.3, Inno Setup 6이 필요하다.

```powershell
$replacementProtection = Join-Path $replacementRoot 'Protection'
& .\.venv314\Scripts\python.exe .\scripts\build_protection.py `
    --source-package $replacementPackage --output-directory $replacementProtection
if ($LASTEXITCODE -ne 0) { throw 'Protection packaging failed; preserve its output.' }
```

이 빌드는 기존 메인/작업자 파일을 복사하고 Qt를 사용하지 않는 도우미를 새로 만든 뒤,
교체한 파일을 포함한 `PROTECTION-BUILD.json` 해시 목록을 생성한다. 제품의 고정 경로·
관리자 실행·카메라 동의·정리 보호는 바꾸지 않는다. 새 설치 파일을 만들 때는 사용 중인
Inno Setup 6의 `ISCC.exe` 경로를 `$replacementCompiler`에 지정한다.

```powershell
$replacementInstaller = Join-Path $replacementRoot 'Installer'
& $replacementCompiler ("/DProtectionDirectory=" + $replacementProtection) `
    ("/O" + $replacementInstaller) .\scripts\installer-protection.iss
if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed; preserve its output.' }
```

설치는 카메라 작업자와 앱의 정상 종료·정리가 확인된 상태에서 표준 제거·새 설치
절차로 진행한다. 기존 CameraState와 설정·보정 자료는 보존하고 Windows UAC는 사용자가
직접 승인한다. 현재 설치 파일은 기존 보호 폴더를 자동으로 덮어쓰지 않는다.

## 수정한 QtCore의 실제 교체 결과 · 2026-10-28

기존에 보관한 Qt 6.11.2 원본 아카이브를 크기·SHA256과 대조한 뒤, 별도 작업 폴더에서
QtCore를 빌드했다. `QLibraryInfo::build()`의 설명 문자열에
`[GazeMouse replacement trial]`만 추가하고 헤더·ABI·버전은 유지했다.
기존 MSVC 2022, CMake 4.1.0, Ninja 1.13.1을 사용했으며 새 도구를 설치하지 않았다.

| 확인 | 결과 |
| --- | --- |
| 수정 QtCore 소스 빌드 | Release/shared/x64, Core 대상 413단계 성공 |
| 교체 DLL | 10,352,128 bytes, SHA256 `6b4d6d9462878bd60dcde5ef743285d12ce371b667ff3f8bdcadf9ac34c0cb19` |
| 패키지 의존 심볼 | 28개 소비 파일의 이름 있는 import 4,719개 충족, 누락 0개 |
| 원시 DLL 로드 | 실제 로드 경로·해시와 수정된 설명 문자열 확인 |
| 별도 앱의 `--self-test` | 수정 QtCore 모듈 로드 관찰, 종료 코드 0 |
| 별도 앱의 `--smoke-test --no-camera` | 수정 QtCore 모듈 로드 관찰, 종료 코드 0 |
| 보호 payload 재패키징 | 새 manifest의 1,323개 파일 해시와 수정 QtCore 보존 확인 |

앱 시험은 `QT_QPA_PLATFORM=offscreen`, 별도 사용자 자료 폴더와 Windows 기본 경로만
있는 자식 PATH를 사용했다. 설치된 앱과 원래 패키지는 수정하지 않았다. 카메라·추론·실제
입력·통신 탐침은 실행하지 않았다. 두 시험 프로세스의 종료도 확인했다.

최초 PE 심볼 검사는 분석기의 기본 export 이름 제한 8,192개 때문에 실패했다.
상한을 65,536개로 지정하고 DLL의 이름 있는 export 8,477개를 모두 읽은 두 번째 검사에서
누락이 없음을 확인했다. 최초 실패 기록도 보존했다.

로컬 증거는 `work/qt6112r1`의 `preparation.json`, `configure01.json`,
`core-marker.patch`, `core01.json`, `core-probe01.json`, `core-probe02.json`,
`app-copy01.json`, `app-check01.json`, `protection-build01.json`에 있다.
재패키징 결과는 `dist/qtcore-replacement-20261028-01/Protection`이며 manifest 자체를
포함하면 1,324개 파일이다. 도우미는 정적 검사만 했으며 실행·설치하지 않았다.
원본 아카이브는 수정하지 않았다.
이 결과는 해당 PC의 QtCore 한 모듈 교체 가능성을 보여 준다. 모든 Qt 모듈·PySide·Shiboken의
재빌드, 다른 PC의 실행, 카메라 보호 경로, 완전한 대응 소스 제공을 검증한 결과는 아니다.
공유 가능한 익명 결과는 [검증 요약](test-results/2026-10-28-qtcore-replacement/summary.json)에 있다.

## 추가 Qtbase 모듈의 빌드와 호환성 검사 · 2026-10-29

Gui·Widgets·Network와 Windows/offscreen/JPEG 플러그인을 같은 소스에서 빌드했다.
965단계가 종료 코드 0으로 끝났으나, 이후 일반·지연 import를 확인하는 정적 검사에서
Gui의 Vulkan 심볼 24개와 Network의 DTLS 심볼 63개가 부족했다.
해당 빌드 구성에서는 Vulkan·OpenSSL·DTLS가 꺼져 있었다. 버전 번호가 같아도
기존 PySide 바인딩과 같은 기능을 포함해야 한다.

이 결과를 호환 성공으로 처리하지 않았다. 7개 교체 DLL은 준비한 App02에도 적용하지
않았고 원래 DLL 해시가 같은지 재확인했다. 앞선 Core 단독 교체의 성공과 이번 추가
모듈의 실패는 별도 결과다. Vulkan 헤더와 OpenSSL의 DTLS 헤더를 준비해 기능 구성을
맞추는 작업이 남아 있다. 설치된 앱·사용자 자료·Windows 설정은 바꾸지 않았다.
[검사 결과](test-results/2026-10-28-qtcore-replacement/additional-modules.json).

후속으로 허용받은 OpenSSL 3.5.9와 Vulkan-Headers v1.4.365 소스를 준비했다.
기존 Perl의 경로 문제를 기록하고 공개 헤더만 별도 생성했으며, MSVC x64에서 Windows 대상·
버전·DTLS 선언을 실제 컴파일해 확인했다. 이는 OpenSSL 전체 바이너리 빌드가 아니다.
Qt 재설정에서는 Vulkan·OpenSSL runtime·DTLS를 켜는 데 성공했다. 사용자 지정 종료 시각에
맞춰 재빌드를 13:20 KST에 중단했고 소유한 빌드 프로세스 트리의 종료를 확인했다.
전체 재빌드·새 DLL 호환성·앱 실행은 아직 미완료이며 부분 산출물을 앱에 적용하지 않았다.
[소스·패치·헤더 검사 자료](../third_party/qt-replacement-build/README.md) ·
[시간 제한 중단 결과](test-results/2026-10-29-build-headers/summary.json).

## 소스와 검증의 남은 범위

Qt/PySide6 6.11.2의 qtbase, qtsvg, qtimageformats, pyside-setup 원본 아카이브는
`dist/qt-source-review-6.11.2-20261017`에 있다. 원본 크기·SHA256·공식 출처는 그 폴더의
`SOURCES.json`에 기록돼 있다. 실제 wheel의 빌드 옵션·패치·추가 의존성과 대응시키고,
원문·변경 소스·빌드/설치 정보의 공개 제공 방식까지 확인해야 한다.

후속 로컬 소스 묶음은
`dist/qtcore-replacement-source-20261028-02/Qt-6.11.2-Core-Replacement-Review.zip`이다.
73,041,704 bytes/SHA256
`688d7067bcd21c473da87f1878f5d45a7cd79dc2c3feb8da560058f3f91d8f05`.
원본 아카이브 네 개, 기존 출처 기록, 실제 Core 패치·변경 전후 해시, 빌드 안내와 한정된
시험 결과를 포함한다. 압축 내부 10개 파일을 다시 읽어 해시·CRC와 중복 없는 목록을 대조했다.
패치가 빌드에 사용한 변경 소스를 바이트 단위로 재구성하는 것도 확인했다.
안내의 `git -c core.autocrlf=false -c core.eol=lf apply`는 해당 명령에만 LF를 지정하며
사용자 Git 설정을 저장하지 않는다. 일반 `git apply`에서 CRLF로 변환된 첫 결과도 보존했다.
첫 묶음 01은 보존하고, 이 명령을 반영한 02를 현재 검토용으로 구분한다.
이 묶음은 아직 공개하지 않았으며 전체 대응 소스가 검증된 배포 키트는 아니다.

원본 아카이브 네 개는 후속으로 공식 mirrorlist의 현재 크기·SHA256과 재대조했고 모두
일치했다. [재대조 기록](test-results/2026-10-28-qtcore-replacement/upstream-recheck.json)은
이전 소스 키트의 역사적 기록을 덮어쓰지 않는 별도 결과다. 원본 일치 확인과 실제 wheel의
모든 빌드 옵션·패치·간접 의존성 확인은 구분한다.

동적 파일 배치·교체 경로와 수정 QtCore의 빌드·앱 실행은 확인했다. 공개 소스 접근,
모든 포함 모듈의 대응 소스 및 빌드 정보는 아직 확인 중이다. 좁은 범위의
`modified_qtcore_app_replacement_verified` 결과와 전체 배포 판정은 구분한다.
전체 범위를 검증하기 전에는
`library_replacement_verified`, `complete_corresponding_sources_verified`,
`native_dependency_license_audit_complete`를 true로 바꾸지 않는다.

[전체 의존성 검토](DEPENDENCY-REVIEW.md) · [빌드/설치 검증 기록](VALIDATION.md)

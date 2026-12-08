# 내부 프리뷰 의존성 점검

## 새 내부 후보 (2026-10-19)

`native-candidate-20261019-01/GazeMouse`는 현재 소스로 다시 빌드한 별도 내부 후보다.
이전 실행본/설치본은 보존했다. 메인/작업자의 포함 프로젝트 코드 31개/16개(각 entry 포함),
네 native DLL과 source supplement 45개 파일의 해시를 확인했다. 촬영 없는 실행 5종도
통과했으며 실제 시선·입력·개인정보·공개 배포의 합격은 아니다.

새 후보는 QWidget raster UI가 사용하지 않는 `opengl32sw.dll` 20,639,544 bytes를
빌드 수집 단계에서 제외한다. PyInstaller의 원래 binding 검증·hidden imports·다른
extra binaries는 재사용한다. Windows/offscreen·JPEG/SVG와 기존 Qt 모듈은 유지한다.
Qt Quick/QOpenGLWidget/QOpenGLWindow를 도입하면 이 제외를 재검토해야 한다.
[Qt의 동적 OpenGL 설명](https://doc.qt.io/qt-6/windows-graphics.html).

앞서 확보한 Eigen 원본 아카이브와 열람 안내도 새 후보에 실제 포함해 대조했다.
이전 프리뷰에 추가됐다고 해석하지 않는다. 아래 표와 Qt 고지 90개는 동일한 버전의
기본 자료이며, 실제 공개 소스 접근·수정 Qt 라이브러리 교체 실행·전체 재배포 검토는 남았다.

## 기본 고지 점검 (2026-10-17)

이 문서는 `native-preview-20261017-02` 고지 보완 포터블 프리뷰의 기술 점검 범위다.
실행 파일은 `native-candidate-20261016-02`에서 그대로 복사했으며 앱 기능이나
카메라 차단을 변경하지 않았다. 공개 배포 승인이나 라이선스 준수에 대한 법적 판단은 아니다.

## 포함된 파일과 확인 범위

| 구성 | 버전·출처 | 압축을 푼 GazeMouse 폴더의 확인 위치 |
| --- | --- | --- |
| 프로젝트 | 0.1.0, MIT, yookh114 | `LICENSE` |
| Python 및 Python 의존성 38개 배포 메타데이터 | 빌드 환경과 포함 고지의 파일·해시 대조 | `THIRD-PARTY-NOTICES.md`, `THIRD_PARTY_LICENSES` |
| PySide6 / Shiboken6 | 6.11.2 | `THIRD_PARTY_LICENSES/pyside6-6.11.2/upstream`, `THIRD_PARTY_LICENSES/shiboken6-6.11.2/upstream` |
| Qt | Core/Gui/Network/Svg/Widgets, DLL 파일 버전 6.11.2.0 | `_internal/PySide6`, `THIRD_PARTY_LICENSES/pyside6-essentials-6.11.2/upstream` |
| 소스 빌드 MediaPipe | 0.10.35, 20개 소스 구성의 고지 42개와 manifest | `native-notices/MediaPipe-source-0.10.35` |
| 별도 OpenCV C++ DLL | 4.12 SDK | `native-notices/OpenCV-4.12` |
| OpenCV Python wheel | opencv-contrib-python 4.14.0.94, 위 C++ SDK와 별도 | `THIRD_PARTY_LICENSES/opencv-contrib-python-4.14.0.94` |

현재 환경에서 기존 수집기로 다시 생성한 고지 묶음은 90개 파일(Python 및 출처 manifest 포함)이다.
이 묶음과 패키지의 고지 목록·파일 내용을 대조한다. 메타데이터에 없는 간접
native 구성이 모두 식별됐다는 뜻은 아니다. 버전 변경 시 이전 원문을 자동 재사용하지 않는다.

후속 보완으로 double-conversion, libpng, PCRE2/SLJIT, zlib, XSVG, libtiff, libwebp와
Shiboken의 Python 유래 코드에 대한 원문 19개를 추가했다. 기존 수집기가 정확한
Essentials/Addons/Shiboken 6.11.2에만 적용하며, 원본 아카이브·멤버 경로·SHA256을
`THIRD_PARTY_LICENSES/UPSTREAM-SOURCES.json`에서 확인할 수 있다.
JSON 귀속 정보와 Python 유래 헤더는 내용 변경 없이 .txt 파일로 보관하는 고지 자료이며
실행하거나 컴파일하지 않는다. 이는 전체 간접 구성의 귀속 검토 완료가 아니다.

Windows/offscreen 플랫폼과 JPEG/SVG 등 플러그인은 유지한다. 사용하지 않는 Qt PDF와
가상 키보드 구성은 포함하지 않는다. 포함된 플러그인과 DLL의 이름·해시는 로컬 검증 기록에 남긴다.
`NATIVE-RUNTIME-CANDIDATE.json`의 고정 DLL·고지 해시도 함께 대조한다.

## 소스 위치와 남은 공개 조건

2026-10-28 보충: Qtbase의 FreeType·HarfBuzz·MD4C 원문 고지 9개를 추가하고,
기존 수집기의 Essentials 6.11.2 버전·해시 고정에 연결했다. FreeType의 조합된 라이선스와
zlib/BDF/PCF 원문도 포함한다. 패키지 고지에는 FreeType 사용을 명시한다.
관련 검사 49개와 실제 38개 배포 메타데이터의 고지 생성·바이트/출처 대조를 통과했다.
이 변경은 다음 패키징의 입력이며 기존 설치본에는 아직 포함되지 않았다.
[원문과 범위](NATIVE-NOTICES.md#qt-font-and-markdown-notices-2026-10-28-follow-up).

2026-10-28 새 실행본의 Qt/PySide 동적 파일 배치와 보호 경로를 읽기 검토했다.
특정 Qt DLL 해시를 제품 런타임에 고정하지 않는 점과, 교체한 복사본으로 새 보호 payload를
만드는 기존 builder 경로를 확인해 [교체·재패키징 절차](LIBRARY-REPLACEMENT.md)를 정리했다.
후속으로 수정한 QtCore의 소스 빌드, 별도 앱 복사본의 실제 로드와 촬영 없는 실행,
새 보호 payload 재패키징까지 확인했다. QtCore 한 모듈에 대한 기술 검증이며,
전체 대응 소스·공개 제공의 합격을 의미하지 않는다. 범위와 증거는 같은 문서에 구분한다.

2026-10-19 후속 준비: 기존 빌드 캐시의 Eigen 원본 아카이브(2,891,457 bytes)를 확보했다.
repository rule의 SHA256과 일치하고 캐시의 Eigen/unsupported 소스 755개도 원문과 같다.
아카이브 1,890개 파일과 원래 고지를 유지하며 추출·실행·추가 다운로드는 하지 않았다.
새 native 빌드의 기존 manifest에 원본과 [열람 안내](../third_party/native-runtime/eigen_archive/SOURCE-ACCESS.md)를
연결했다. 관련 101개 검사를 통과했지만 이전 프리뷰/설치본은 변경하지 않았고, 아직
공개하거나 새로운 완성 실행본에 포함해 검증한 결과는 아니다. 전체 native audit는 false다.

Qt의 안내는 라이브러리 대응 소스, 교체/재링크 가능성, 눈에 띄는 고지 등을 별도로
확인하도록 설명한다. 원문 LICENSE 파일이 있다는 사실만으로 모든 조건을 충족한 것은 아니다.
[Qt 공식 LGPL 안내](https://www.qt.io/development/open-source-lgpl-obligations)를 기준으로
실제 배포 방식에 맞춘 검토가 남아 있다.

- Qt 6.11.2 소스 위치: [공식 submodules 목록](https://download.qt.io/archive/qt/6.11/6.11.2/submodules/).
  현재 Qt 모듈에 대응하는 qtbase/qtsvg 및 이미지 플러그인의 qtimageformats를 우선 확인한다.
- PySide/Shiboken 6.11.2 소스 위치: [공식 소스 목록](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.2-src/).
  `pyside-setup-everywhere-src-6.11.2.tar.xz`의 공식 메타데이터는 18,053,248 bytes,
  SHA256 `cba47efbaad1bedd529725cbc14e21f156c7a19366f07b3edfbb076ffd7afdf8`이다.
  [메타데이터 출처](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.2-src/pyside-setup-everywhere-src-6.11.2.tar.xz.mirrorlist).
  후속 점검에서 위 PySide/Shiboken과 qtbase/qtsvg/qtimageformats 아카이브 네 개를
  내려받아 공식 크기·SHA256과 대조했다. 별도 검토 폴더
  `dist/qt-source-review-6.11.2-20261017`에 원본·출처 manifest·체크섬을 보관한다.
  앱 ZIP에는 원본 소스 아카이브를 넣지 않았으며 소스 코드를 실행하지 않았다.
- [Qt for Python의 제3자 고지 안내](https://doc.qt.io/qtforpython-6/licenses.html)는
  Python 바인딩과 Qt 자체의 제3자 구성을 구분한다. 실제 포함 구성별 대조가 남아 있다.
- 완전한 대응 소스·빌드 변경사항의 제공 방식, 사용자의 라이브러리 교체 및 실행 절차는
  아직 검증하지 않았다. 위 링크는 소스 위치 정보이며 완전한 대응 소스 제공의 증거가 아니다.
  공식 버전 아카이브 확보를 실제 wheel 빌드의 완전한 대응 소스 검증으로 대체하지 않는다.
- Qt의 간접 구성, Microsoft C/C++ 런타임 등의 적용 조건과
  추가 귀속·소스 관련 항목도 실제 파일 기준으로 최종 검토해야 한다.
  Eigen의 원본/열람 자료는 위 후속 단계에서 준비했으며 실제 배포본 포함·공개 제공은 남았다.
  10월 19일 후보에는 Eigen 자료를 포함했고 `opengl32sw.dll`은 제외했다. 이전 프리뷰는
  그대로이므로 그 파일의 조건을 검토한 것으로 소급하지 않는다.

`native_dependency_license_audit_complete`와 `release_acceptance_verified`는 계속 false다.
프로젝트의 MIT 조건은 외부 구성의 조건을 대체하지 않으며, 이번 ZIP은 내부 검토용이다.
설치·제거, 코드 서명, GitHub 공개와 실제 시선/클릭·개인정보 합격은 별도 단계다.

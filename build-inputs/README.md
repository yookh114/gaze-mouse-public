# 로컬 빌드 입력

`native/libmediapipe.dll`은 이전 시험 실행본에서 분리해 보존한 소스 빌드 입력이다.
출처와 SHA256은 `native/provenance.json`, 관련 고지는
`third_party/native-runtime/manifest.json`을 따른다. 바이너리는 Git에서 제외한다.

네이티브 후보를 빌드할 때 `scripts/build.py --native-library`에 이 경로를 지정할 수 있다.
`--opencv-library`에는 기존 OpenCV 4.12 SDK의 원본 DLL 경로를 함께 지정해야 한다.
SDK의 LICENSE와 `etc/licenses`도 빌드 입력이므로 DLL만 임의로 옮기지 않는다.

이 입력을 보존했다는 사실은 런타임 호환성·개인정보·실사용 배포 합격을 의미하지 않는다.

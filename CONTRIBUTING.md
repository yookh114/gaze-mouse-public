# 개발과 기록 방식

## 변경을 남기는 단위

하나의 문제와 그 검증을 하나의 커밋에 담는다. 기능·버그 수정·빌드 도구·CI·문서는
실제로 독립 검토할 수 있을 때 나눈다. 커밋 수를 늘리기 위한 빈 커밋, 날짜 조작과
작업하지 않은 내용의 기록은 만들지 않는다.

- `feat(ui): ...`: 사용자가 확인할 수 있는 새 동작과 관련 검사.
- `fix(ui): ...`: 재현 조건, 수정된 동작과 회귀 검사.
- `build(qt): ...`, `ci: ...`: 빌드/검증 도구와 실제 확인 범위.
- `docs(validation): ...`, `docs(licenses): ...`: 검증 근거 또는 원문 출처·해시.

기존 작업과 새 변경을 분리하고, 현재 기본 커밋을 확인한 뒤 `codex/` 브랜치에서 작업한다.
기존 개발 브랜치 위에 쌓인 변경은 그 브랜치를 base로 한 초안 PR로 먼저 검토할 수 있다.
PR에는 문제·동작 변화·검증 결과·남은 확인을 적고, 관련 이슈를 연결한다.
아직 완료하지 않은 출시 이슈에 `Closes`를 사용하지 않는다.

## 로컬 검사

기존 Python 3.14.7 환경과 프로젝트의 잠금 파일을 사용한다. 예:

```powershell
& .\.venv314\Scripts\python.exe -m ruff check src tests scripts launch.py camera_launch.py
& .\.venv314\Scripts\python.exe -m ruff format --check src tests scripts launch.py camera_launch.py
& .\.venv314\Scripts\python.exe -m pytest tests/test_ui.py tests/test_connection_ui.py -q
```

변경한 동작부터 검사하고 최종 소스에서 결과를 확인한다. 전체 회귀·새 패키지·실제 계정/
카메라/입력 검증은 각각 별도 근거로 기록한다. `verify.yml`은 카메라 없는 CI 결과를
JUnit artifact로 보관하며, 설치/실사용 합격을 표시하지 않는다.

## 근거와 데이터

공유할 결과에는 검사 범위·표본 종류·실패·미검증 항목을 적는다. 날짜가 다른 검사나
중복된 테스트 수를 더해 새 최종 검증으로 표시하지 않는다. 소스 해시는 테스트 당시
로컬 바이트와 Git 정규화 후 저장소 바이트의 기준을 구분한다.

`work/`, `dist/`, 개인 설정·보정·영상·자격 증명·원본 로그는 로컬에 보존한다.
Git에는 검토된 소스·고지와 개인정보를 제거한 요약만 추가한다. 원문 라이선스는 바이트
보존 규칙을 따르고, 프로젝트가 작성한 문서·메타데이터의 줄바꿈과 구분한다.

[출시 과제](ROADMAP.md) · [현재 프리뷰](docs/RELEASE.md) · [개인정보 경계](docs/PRIVACY.md)

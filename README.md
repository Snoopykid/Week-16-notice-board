

## 기존 Python 방식 (별도 프로필)

PowerShell에서 다음을 실행합니다. Python과 Google Chrome이 필요합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe forum_scraper.py
```

## 일정 관리 프로젝트 설계

- [확정 설계](docs/design.md): 기능·AI 흐름·기술 선택·과제 대응·미정 항목
- [개발 운영 지침](docs/development-workflow.md): Herdr 분업·코드 규칙·디자인 도구·설치/검증 상태

일정 관리 웹앱은 설계 단계이며, 위 Python 실행 안내는 기존 프로젝트 내용입니다.


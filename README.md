

## 기존 Python 방식 (별도 프로필)

PowerShell에서 다음을 실행합니다. Python과 Google Chrome이 필요합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe forum_scraper.py
```


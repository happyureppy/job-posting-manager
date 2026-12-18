@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% -c "import PySide6, selenium, openpyxl, requests, dateutil" 2>nul || (
  echo 처음 실행: 필요한 라이브러리를 설치합니다 ^(1~2분^)
  %PY% -m pip install -r src\requirements.txt || (pause & exit /b 1)
)
%PY% src\main.py

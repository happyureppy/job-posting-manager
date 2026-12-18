@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
echo [1/3] 라이브러리 설치
%PY% -m pip install -q -r src\requirements.txt pyinstaller || goto :fail
echo [2/3] exe 만들기 (1~3분)
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name JobManager --paths src ^
  --collect-data selenium --collect-submodules selenium ^
  --icon "src\qtui\job_manager.ico" --add-data "src\qtui\job_manager.ico;qtui" ^
  --add-data "src\qtui\korea_map.json;qtui" --exclude-module tkinter src\main.py || goto :fail
echo [3/3] exe 점검 (Chrome을 창 없이 한 번 띄워 봅니다)
set JOB_MANAGER_SELFTEST_CHROME=1
start "" /wait dist\JobManager.exe --selftest dist\selftest.txt
type dist\selftest.txt
findstr /x "OK" dist\selftest.txt >nul || goto :fail
echo.
echo 완료: dist\JobManager.exe
pause
exit /b 0
:fail
echo.
echo 실패했습니다. 위 내용을 확인하세요.
pause
exit /b 1

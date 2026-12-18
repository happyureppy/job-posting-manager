@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
echo [1/2] 단위 테스트
set JOB_MANAGER_DATA=%TEMP%\jm-unit-test
%PY% -m unittest discover -s tests -p "test_*.py" || goto :fail
echo.
echo [2/2] 화면 점검 (창이 뜨지 않고 진행, 스크린샷은 ui-screens 폴더)
set QT_QPA_PLATFORM=offscreen
set QT_QPA_FONTDIR=C:\Windows\Fonts
%PY% tests\ui_qt.py ui-screens || goto :fail
echo.
echo 모두 통과했습니다.
pause
exit /b 0
:fail
echo.
echo 실패한 항목이 있습니다. 위 내용을 확인하세요.
pause
exit /b 1

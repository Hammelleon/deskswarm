@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% --version >nul 2>nul || (
  echo Python 3 not found. Install it from https://www.python.org/downloads/ and run install.bat again.
  pause
  exit /b 1
)
set "APP=%~dp0payload\install.py"
if not exist "%APP%" set "APP=%~dp0install.py"
%PY% "%APP%"
pause

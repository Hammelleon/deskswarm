@echo off
chcp 65001 >nul
set PYTHONUTF8=1
echo DeskSwarm: setup of the controlled machine
echo.
set "PY=python"
%PY% --version >nul 2>nul && goto agent
set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PY%" winget install --id Python.Python.3.13 --exact --scope user --accept-source-agreements --accept-package-agreements
if not exist "%PY%" (
  echo Python was not installed. Make a photo of this window and send it.
  pause
  exit /b 1
)
:agent
set "APP=%~dp0payload\install.py"
if not exist "%APP%" set "APP=%~dp0install.py"
"%PY%" "%APP%" 2
pause

@echo off
title MediClinicTrack - keep this window open
cd /d "%~dp0"
set "CONDA=C:\ProgramData\anaconda3"
if exist "%CONDA%\python.exe" set "PATH=%CONDA%;%CONDA%\Library\bin;%CONDA%\Scripts;%PATH%"
python --version
if errorlevel 1 (
  echo Python was not found on this computer.
  pause
  exit /b 1
)
python -c "import flask, google.auth, requests" 2>nul
if errorlevel 1 python -m pip install --user flask google-auth requests
echo Keeping everything you saved last time.
start "" /b cmd /c "timeout /t 5 /nobreak >nul & start http://localhost:5000/"
python app.py --demo
echo.
echo MediClinicTrack has stopped.
pause

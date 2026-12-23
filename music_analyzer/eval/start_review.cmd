@echo off
rem Starts the beat and drop review tool and opens it in the browser. See REVIEW_TOOL.md.
title Beat review tool - close this window to stop it
cd /d "%~dp0"
if not defined LJ_PY set "LJ_PY=C:/Users/Anhad/Documents-Unsynced/LEDJacket_music_data/venv/Scripts/python.exe"
set "PY=%LJ_PY:/=\%"
if not exist "%PY%" (
  echo Cannot find Python at %PY%
  echo Set LJ_PY to a Python that has the tool's packages and try again.
  pause
  exit /b 1
)
"%PY%" ..\lj_data.py
if errorlevel 1 (
  pause
  exit /b 1
)
netstat -ano | findstr /c:"127.0.0.1:8765 " | findstr LISTENING >nul
if not errorlevel 1 (
  echo It is already running, opening the page.
  start "" http://127.0.0.1:8765/%~1
  exit /b 0
)
echo Starting. The page opens by itself when it is ready.
echo Answers are saved each time you press Submit. Close this window to stop the tool.
start "" /b powershell -NoProfile -Command "for($i=0;$i -lt 90;$i++){try{$null=Invoke-WebRequest http://127.0.0.1:8765/ -UseBasicParsing -TimeoutSec 3;Start-Process http://127.0.0.1:8765/%~1;break}catch{Start-Sleep 1}}"
"%PY%" -u beat_review.py
echo.
echo The tool stopped. If there is an error above, copy it to Claude.
pause

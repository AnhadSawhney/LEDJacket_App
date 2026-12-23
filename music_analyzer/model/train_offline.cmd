@echo off
rem Trains the beat model and the tension model offline, or carries on where it stopped. See TRAIN_OFFLINE.md.
title Training - close this window to stop, start it again to carry on
cd /d "%~dp0"
if not defined LJ_PY set "LJ_PY=C:/Users/Anhad/Documents-Unsynced/LEDJacket_music_data/venv/Scripts/python.exe"
"%LJ_PY:/=\%" -u train_offline.py %*
echo.
pause
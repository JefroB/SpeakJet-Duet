@echo off
setlocal
cd /d "%~dp0.."
set "PYTHONPATH=%CD%\src"
echo Starting SpeakJet Duet...
python -u -m speakjet_duet.app %*
if errorlevel 1 (
    echo.
    echo SpeakJet Duet exited with error code %errorlevel%.
    pause
)

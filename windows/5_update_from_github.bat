@echo off
REM UPDATE FROM GITHUB: downloads the latest release, backs up, updates. Close the server window first.
REM Options:  --check   (only look)    --tag v1.0.0   (install or go back to a specific release)
cd /d %~dp0\..
call venv\Scripts\activate
python windows\update_from_github.py %* & pause & exit /b

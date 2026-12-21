@echo off
REM ONE-STEP UPDATE: drag the new mfd_app.zip onto this file (or double-click it to use the newest zip in Downloads).
cd /d %~dp0\..
call venv\Scripts\activate
python windows\update_from_zip.py %1 & pause & exit /b

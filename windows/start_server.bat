@echo off
REM Serves the app on the office network at http://<this-pc-name>:8100   (port 8100, so it does not clash with other programs)
cd /d %~dp0\..
call venv\Scripts\activate
python -m waitress --listen=0.0.0.0:8100 mfdapp.wsgi:application

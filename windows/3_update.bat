@echo off
REM Run this after copying a NEW version of the code over the old folder (keep your .env, db and private_media).
cd /d %~dp0\..
call venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_defaults
python manage.py collectstatic --noinput
echo.
echo Update finished. Restart windows\start_server.bat
pause

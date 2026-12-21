@echo off
cd /d %~dp0\..
call venv\Scripts\activate
python manage.py migrate
python manage.py seed_defaults
python manage.py collectstatic --noinput
echo.
echo Now create the first administrator login:
python manage.py createsuperuser
pause

@echo off
REM One-time setup on the office Windows PC.
REM Install first: Python 3.12 (tick "Add python.exe to PATH") and, for real use, PostgreSQL 16 or newer.
cd /d %~dp0\..
python -m venv venv
call venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
if not exist .env copy .env.example .env
echo.
echo NEXT: open the file .env in Notepad, set DJANGO_SECRET_KEY, DJANGO_ALLOWED_HOSTS and the database lines, save it,
echo then run windows\2_first_run.bat
pause

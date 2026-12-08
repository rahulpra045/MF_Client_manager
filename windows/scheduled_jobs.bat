@echo off
REM Run by Windows Task Scheduler. Argument: daily | frequent
cd /d %~dp0\..
call venv\Scripts\activate
if "%1"=="daily" (
  python manage.py generate_tasks
  python manage.py expire_proposals
)
if "%1"=="frequent" (
  python manage.py process_outbox
)

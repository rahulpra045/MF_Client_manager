@echo off
REM Nightly backup: database dump + private documents. Schedule with Windows Task Scheduler.
REM Set BACKUP_DIR to an EXTERNAL drive or network share, and keep an encrypted offsite copy too.
set BACKUP_DIR=D:\mfd_backups
set STAMP=%date:~-4%%date:~3,2%%date:~0,2%
if not exist "%BACKUP_DIR%" mkdir "%BACKUP_DIR%"
cd /d %~dp0\..
pg_dump -U mfd_user -h 127.0.0.1 -F c -f "%BACKUP_DIR%\mfd_%STAMP%.dump" mfd
robocopy private_media "%BACKUP_DIR%\private_media_%STAMP%" /MIR /NFL /NDL
echo Backup finished.

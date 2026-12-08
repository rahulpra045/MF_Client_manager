# Installing MFD Manager on the office Windows PC

**Version 1 (basic)** shows only the Dashboard, Clients and Administration. The application opens on **port 8100**: `http://localhost:8100/login/`.
To install from a GitHub release and to update later, see `GITHUB_UPDATES.md`.

## 0. What you need (once)
1. **Python 3.12** from python.org. On the first installer screen tick **"Add python.exe to PATH"**.
2. **PostgreSQL 16 or newer** (recommended for real use). Remember the password you set for the `postgres` user.
   (You can skip PostgreSQL while testing: the app then uses a simple local file database.)
3. Keep the PC on a UPS, with Windows Update on, and BitLocker if you have Windows Pro.

## 1. Fresh install
1. Unzip `mfd_app.zip` to `C:\mfd_app` (so that `C:\mfd_app\manage.py` exists).
2. Create the database (skip if testing without PostgreSQL). Open **SQL Shell (psql)** from the Start menu, log in as `postgres`, then run:
   `CREATE USER mfd_user WITH PASSWORD 'choose-a-strong-password';`
   `CREATE DATABASE mfd OWNER mfd_user;`
3. Double-click `C:\mfd_app\windows\1_install.bat`. When it stops, open `C:\mfd_app\.env` in Notepad and set:
   - `DJANGO_SECRET_KEY` to any long random text (30+ characters)
   - `DJANGO_DEBUG=0`
   - `DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,YOUR-PC-NAME,YOUR-PC-IP` (so other office PCs can open it)
   - the `DB_` lines (leave `DB_NAME` empty to test without PostgreSQL)
   Save the file.
4. Double-click `windows\2_first_run.bat` and create your administrator username and password when asked.
5. Double-click `windows\start_server.bat` and keep that window open.
6. In the browser open `http://localhost:8100/login/`. Other PCs on the office network use `http://YOUR-PC-NAME:8100/login/`.
   If they cannot connect, allow port 8100 in Windows Defender Firewall (Inbound rule, TCP 8100, Private network).

## 2. First-time setup inside the app
1. Sign in, open **Administration > Users and roles**. Create each staff member and choose a **Role** (Relationship Manager, Operations Executive, Compliance Reviewer, Administrator, Read-only Auditor).
2. **Administration > Settings and rules**: replace the sample risk questionnaire, check the unsuitability matrix, proposal disclosures, agreement text and email templates. Changes to sensitive items are proposed by one person and approved by a different Compliance user.
3. Branding: add a settings item `branding.company` with your company name (used on PDFs and emails).
4. Email: edit `.env`, add the `COMMS_SMTP_` lines, restart the server, then send a test email to yourself.

## 3. Updating to a newer version (one step, no reinstalling)
**Updating from GitHub (recommended):** close the server window, double-click `windows\5_update_from_github.bat` and type `YES` (setup in `GITHUB_UPDATES.md`).

**Updating from a zip file you downloaded:**
Only the office PC that runs the server needs updating. Everyone else just refreshes their browser.
1. Download the new `mfd_app.zip` from me and leave it in your Downloads folder (do NOT unzip it).
2. Close the server window (`start_server.bat`) so nobody is using the app.
3. **Drag `mfd_app.zip` onto `C:\mfd_app\windows\4_update_from_zip.bat`** (or just double-click that file to use the newest zip in Downloads). Type `YES` when asked.
4. Wait for "DONE", then start `windows\start_server.bat` again.

What it does for you: backs up your settings, database and program files into `C:\mfd_app\backups\update_<date>`; replaces only the program files (your `.env`, database, uploaded documents and virtual environment are never touched); installs any new packages; updates the database; refreshes roles and default settings; collects the style files; and checks the result.

If something looks wrong after an update: run `python windows\update_from_zip.py --rollback backups\update_<date>` from `C:\mfd_app` (with the virtual environment active) to put the old program files back. If the update had changed the database, also restore `database.dump` or `db.sqlite3` from the same backup folder.

(The older manual way still works: copy the new files over the old ones, then run `windows\3_update.bat`.)

## 3b. Switching on more screens later
Version 1 has only Dashboard, Clients and Administration. To add more, set `MFD_FEATURES` in `.env` (for example `v1,risk,goals` or `full`) and restart the server. No reinstall.

## 4. Start automatically and schedule the background jobs (Task Scheduler)
Version 1 needs only the "Start server" and "Backup" tasks below; the daily and email jobs matter only when you switch on tasks, proposals or email.
- **Start server**: trigger "At startup", action `C:\mfd_app\windows\start_server.bat`.
- **Daily jobs**: trigger daily at 7:00, action `C:\mfd_app\windows\scheduled_jobs.bat` with argument `daily` (refreshes tasks, expires old proposals).
- **Email sending**: trigger every 10 minutes, action `C:\mfd_app\windows\scheduled_jobs.bat` with argument `frequent` (sends scheduled emails and birthday greetings).
- **Backup**: trigger nightly, action `C:\mfd_app\windows\backup.bat` after editing the drive letter inside it. Keep an encrypted copy off the premises too.

## 4b. Loading your data
Open **Portfolio > Import data**. For a fresh start import in this order: **Clients**, **Fund master (firm sheet)**, then NAVs and **Holdings**. Use "Download Excel template" on that page to get the exact column headings. Every file is checked first; nothing is saved until you confirm.

## 5. Quick check that everything works
1. Add a client, tick off checklist items, upload a document.
2. Run a risk assessment, then import the files in the `samples` folder (see `samples\README.txt`).
3. Open the Dashboard and the client's Portfolio.

## If something goes wrong
- "Python is not recognised": reinstall Python and tick "Add to PATH".
- Unstyled admin pages: run `windows\3_update.bat` (it collects the style files).
- "Bad request (400)" from another PC: add that PC's name or IP to `DJANGO_ALLOWED_HOSTS` and restart.
- Database errors on start: check the `DB_` values in `.env` and that PostgreSQL is running.

# Installing MFD Manager (Windows)

## 1. Install
1. Download **MFDManager-Setup-vX.Y.Z.exe** from your GitHub Release page.
2. Double-click it. Windows may show a blue **"Windows protected your PC"** screen because the installer is not code-signed: click **More info**, then **Run anyway**. (This is normal for software from a small publisher.)
3. Click through the installer. It installs just for your Windows user, no administrator rights needed, and creates a desktop shortcut.
4. Start **MFD Manager**. A small window opens and your browser goes to `http://localhost:8100`.
5. First time only: the browser shows **Welcome to MFD Manager**. Create the first administrator login. Add the rest of the team under **Administration > Users and roles**.
6. Windows Firewall may ask whether to allow MFD Manager: tick **Private networks** and Allow, so other computers in the office can open it at `http://THIS-PC-NAME:8100` (the small window shows the exact address).

Keep MFD Manager running on this computer while people use it. Tick "Start MFD Manager automatically when I sign in" in the installer if you want that.

## 2. Where your data lives
`C:\Users\<you>\AppData\Local\MFDManager\` holds the database (`db.sqlite3`), uploaded documents (`private_media`), settings (`.env`), backups and logs. Updating or uninstalling the program never deletes it. **Copy this folder to an external drive regularly** (or ask me for a backup button/schedule).

## 3. Updates (nothing to run)
When a newer release exists on GitHub, administrators see an **"Update available"** popup (and a pill at the top). Click **Update now**: the application backs up your database, downloads the new installer, checks its checksum, installs it and restarts by itself. Your data is kept. Click the version number in the top-left of the menu to open the Updates page any time.

**One-time setup for a PRIVATE GitHub repository:** open the Updates page (click the version number), enter a read-only access token (steps in `GITHUB_UPDATES.md`, Part C) and press Save. For a public releases-only repository no token is needed.

## 4. Switching on more screens later
Version 1 shows Dashboard, Clients and Administration. Open `%LOCALAPPDATA%\MFDManager\.env` in Notepad, add a line such as `MFD_FEATURES=v1,risk,goals` (or `full`), and restart MFD Manager. The names are in `GITHUB_UPDATES.md`.

## 5. Using PostgreSQL instead of the built-in database (optional)
Add `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` lines to the same `.env` file and restart. The built-in database is fine for a small team.

## 6. If something goes wrong
- The window does not appear or the page does not open: look at `%LOCALAPPDATA%\MFDManager\logs\app.log` and send it to me.
- "Port 8100 is used by another program": set `MFD_PORT=8200` as a Windows environment variable, or close the other program.
- Other computers cannot connect: allow MFD Manager through the firewall for Private networks, and use the address shown in the window.

(Older script-based installation with Python is described in `INSTALL_ADVANCED.md`.)

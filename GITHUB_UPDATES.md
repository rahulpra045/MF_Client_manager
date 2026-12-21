# Putting MFD Manager on GitHub and updating from Releases

**What goes to GitHub:** the program files only.
**What never goes to GitHub:** your database, uploaded documents, client files, passwords and settings (`.env`). Three safety layers keep it that way: a `.gitignore` list, an automatic check that fails if a data file sneaks in, and a release package that is built from program files only.

## Part A - one-time GitHub setup (publishing)
1. Create a free account at github.com. Click **New repository**: name `mfd-manager`, choose **Private**, do not add any files, click Create.
2. Install **GitHub Desktop** (desktop.github.com) and sign in. Choose **File > Clone repository**, pick `mfd-manager`, and a folder such as `C:\GitHub\mfd-manager`.
3. Unzip the `mfd_app.zip` I gave you. Open the `mfd_app` folder inside it and copy **everything in it** into `C:\GitHub\mfd-manager`, so that `manage.py` sits directly in that folder. (In File Explorer turn on View > Show > Hidden items, so the `.github` and `.gitignore` items are copied too.)
4. GitHub Desktop now lists the changes. You should NOT see `.env`, `db.sqlite3`, `private_media` or `backups` in that list. Type the summary `Version 1.1.1`, click **Commit to main**, then **Publish repository** (keep "Keep this code private" ticked) or **Push origin**.
5. On github.com open the **Actions** tab. "Tests and safety check" runs for a few minutes and should end with a green tick. If it shows a red cross, send me the message.
6. Create the first release: github.com > your repository > **Releases > Draft a new release**. In "Choose a tag" type `v1.1.1` and pick "Create new tag", title it `Version 1.1.1 (basic)`, click **Publish release**.
7. Wait about two minutes and refresh. The release gets its files attached automatically (about 10-15 minutes): the Windows installer `MFDManager-Setup-v1.1.1.exe`, `mfd_app-v1.1.1.zip` and `SHA256SUMS.txt`.

**Rule:** the release tag must match the `VERSION` file (tag `v1.1.1` needs `1.1.1` in VERSION). GitHub refuses to build the package if they differ, so a wrong tag cannot become an update.

## Part B - install on the office PC
Download `MFDManager-Setup-v1.1.1.exe` from the release page and follow `INSTALL.md`. The installer needs no Python and no other software. The application opens at `http://localhost:8100`.

## Part C - let the application check GitHub (private repository only)
The repository name is built into the installer. A private repository also needs a read-only token:
1. On github.com: your picture > **Settings > Developer settings > Personal access tokens > Fine-grained tokens > Generate new token**. Name `mfd-updater`, expiry 1 year, **Only select repositories** > `mfd-manager`. Under Repository permissions set **Contents: Read-only**. Generate and copy the token (shown once).
2. In MFD Manager click the **version number** at the top-left of the menu (Updates page), paste the token into **Access token**, press **Save**, then **Check now**.
3. The token is stored only on that computer and is never shown again. Make a new token before it expires.
(Alternative with no token: keep the source in a private repository and publish releases from a second, public "releases only" repository.)

## Part D - every later update
**You (publish):** copy the new files I give you over the files in `C:\GitHub\mfd-manager` (replace when asked), GitHub Desktop > summary (for example `Version 1.1.1`) > **Commit to main** > **Push origin** > wait for the green tick > **Releases > Draft a new release** with the new tag (the number I tell you, matching `VERSION`) > **Publish**. GitHub now builds the installer and the zip. This takes about 10-15 minutes. Check the **Actions** tab for a green tick; the release page then shows `MFDManager-Setup-v1.1.1.exe`, `mfd_app-v1.1.1.zip` and `SHA256SUMS.txt`.
**Office PC:** nothing to run. Within 6 hours (or when you press **Check now** on the Updates page) administrators see **Update available**; click **Update now**. The application backs up the database, downloads and verifies the installer, installs and restarts itself.

If an update ever misbehaves: the backup is in `%LOCALAPPDATA%\MFDManager\backups\update_<date>`, and you can install an older release by running its `MFDManager-Setup` file.

## If the build fails (red cross in the Actions tab)
Open the failed run, click the red job (for example **windows**) and send me a screenshot of the red step. GitHub reads the build instructions from the version you tagged, so a fix cannot be applied by re-running the old release. After I send a fix: copy the new files into your repository folder, commit and push, then publish a **new** release with the next number (for example `v1.1.2`, matching `VERSION`). You can delete the failed release: **Releases > open it > Delete**, then **Tags** and delete the tag too.

## Part E - things to remember
- **Never put real client files** (Excel exports, PDFs, statements) into the repository folder. Keep them somewhere else. The sample files in `samples\` are fictional.
- If the safety check fails and names a file, delete that file from the repository folder and commit again.
- If the update says "No connection" or "token", check the internet connection, `GITHUB_REPO` and `GITHUB_TOKEN` in `.env`, and the token's expiry.

## Switching on more screens later
Version 1 shows only the Dashboard, Clients and Administration. All other parts are already inside the program but switched off. To turn some on, edit `C:\mfd_app\.env` and restart the server, for example:
`MFD_FEATURES=v1,risk,goals` (add risk profiling and goals) or `MFD_FEATURES=full` (everything).
Available names: risk, goals, schemes, portfolio, imports, reviews, unsuitability, proposals, agreements, servicereq, comms, tasks. No reinstall is needed.

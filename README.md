# MFD Client Lifecycle App

## Version 1 (basic) and feature switches
This release shows only the **Dashboard**, **Clients** (all clients, add client, client workspace with Overview and Onboarding/documents) and **Administration** (Settings and rules, Users and roles, Audit log, Full admin). Everything else described below is built and tested but **switched off**; pages of switched-off parts return "not found". Switch parts on with `MFD_FEATURES` in `.env` (see `core/features.py`): `v1` (default), `v1,risk,goals`, or `full`. Port: **8100**. Windows installer and in-app updates: see `INSTALL.md` and `GITHUB_UPDATES.md`.

# Details of all modules (Phases 0-8 + new interface)

Local-first Django + PostgreSQL. Windows office PC deployment.

## What is built
- **Config engine**: versioned admin config, draft -> review -> published, maker-checker
  (author cannot approve; needs `approve_config`), published versions frozen, full history kept.
- **Locked safeguards** (`core/safeguards.py`): cannot be configured by anyone.
- **Audit trail** and **client timeline**: append-only (update/delete refused).
- **Roles**: six defaults + admin-created roles; record-level scope (RM sees own clients only), read-only auditor.
- **Client Master**: configurable numbering, family/joint holders/nominees, custom fields, never hard-deleted, every change audited with before/after.
- UI for now: Django admin at `/admin/` (React workspace comes later).

## Imports: fund master and clients (Excel or CSV)
- **Fund master (firm sheet)**: import your own fund list with the columns `AMC, Fund, Class, Category, Category (Full Name), Risk, Firm Risk Level, Horizon (Years), Age Suitability, AMC Weightage, Category Weightage, Fund Weightage, Elegibility` (the spelling "Eligibility" also works). Funds are matched by AMC + fund name (or AMFI code/ISIN columns if you add them). Re-importing updates existing funds; blank cells never erase existing values. `Risk` must be a SEBI risk-o-meter level (Low, Low to Moderate, Moderate, Moderately High, High, Very High). `Elegibility` = Yes/No.
- **How the firm fields are used**: `Class` is the asset class shown in portfolios; `Risk` drives unsuitability checks (as before); `Firm Risk Level`, `Horizon`, `Age Suitability` and the weightages are stored and shown in scheme comparison and the Scheme master; **funds marked not eligible need a written reason and Compliance approval before they can go into a proposal**.
- **Clients**: columns `Client Code, Name, Type, PAN, Date of Birth, Email, Mobile, Occupation, Address, Relationship Manager, Communication Preference, Marketing Consent` (only Name is required). Existing clients are matched by PAN or old client code and are **skipped unless you tick "update existing"**; blank cells never erase existing data. New clients get a fresh client number (your old code is kept in the client's record) and the onboarding checklist. A Relationship Manager can only import clients assigned to themselves.
- **Download Excel templates** for every import type from the Import data page. Samples: `samples/6_fund_master_sample.xlsx`, `samples/7_clients_sample.csv`. Every import is checked first and shows row-by-row problems; nothing is saved until you confirm.
- Holdings are matched to clients by the NEW client code (CLIENT-00001...) or PAN, and to funds by AMFI code, ISIN or exact fund name.

## Administration area restyled
The Django admin now uses the same sidebar, colours and light/dark theme as the rest of the app (Settings and rules, Users and roles, Email templates, Scheme master, Audit log, Full admin). Two crashes in older admin pages (Scheme edit page and the Financial strength add page) were found and fixed, and a test now opens every admin page.

## New interface (replaces day-to-day use of the Django admin)
- **One layout everywhere**: left sidebar with grouped child menus (Clients, Portfolio, Suitability and advice, Service desk, Communication, Tasks, Administration), icons, a global client search in the top bar, collapsible sidebar, light and dark theme (remembered per browser). Menu items appear only if the user's role may use them.
- **Dashboard** (`/`): grouped cards (Clients / Reviews and advice / Service and workload) that link to the clients behind each number, your tasks and recent activity. Widgets are configurable (`dashboard.settings`).
- **Clients** (`/clients/`): search and filters, risk status, onboarding progress, portfolio value, last review. **Add client** and **Edit details** forms with validation (PAN format, duplicate PAN, email, mobile, date of birth).
- **Client workspace** with tabs: Overview, Onboarding (checklist with one-click "Mark done" and a More menu for follow-up/skip, document upload with versions), Risk profile, Goals (goals and financial strength forms), Portfolio, Reviews, Agreements, plus quick actions (New proposal, New request, Email).
- **Sign in** at `/login/` (own page). Everyone except Relationship Managers can also open the **Administration** area (settings and rules, users and roles, email templates, scheme master, audit log); Relationship Managers never need it for daily work.
- The Django admin is now for configuration only, with a "Back to MFD Manager" link.
- Older pages (proposals, unsuitability, requests, imports and so on) now sit inside the same layout; their inner screens will be refined further.

## Phase 8 added (requests, complaints, email, tasks)
- **Service and exit requests** (`/requests/`, start from a client's timeline): redemption, switch, SIP cancellation, SIP modification, other (types configurable). Captures scheme, folio, amount/units/all units, reason, how and when received, the client's own instruction (file or wording; phone instructions need written confirmation) and a confirmed declaration. Redemption/switch are checked against the client's imported holdings (unknown folio/scheme, units above holding, amount above value are rejected). Flow: submitted > verified (by a DIFFERENT person with verify permission) > processing > completed (needs the AMC/platform reference). **This app never executes anything; it only collects and tracks the instruction.**
- **Complaints register** (`/complaints/`): number, category, severity, 21-day target (configurable), acknowledgement, investigation, escalation record (AMC / SCORES / ODR reference), resolution with mandatory root cause and corrective action, closure only after resolution. Overdue flagged. History is append-only.
- **Email** (`/comms/outbox/`, compose from a client's timeline): templates with merge fields (edit in admin, unknown placeholders rejected), preview, attachments (only the same client's documents), scheduling, send history, retry (3 attempts, configurable) and a failure task. Sending a proposal, unsuitability letter or agreement by email through the compose link **automatically records it as sent**. Every email and failure appears on the client's timeline. "Sent" means the mail server accepted it; bounces and read receipts are not tracked.
- **Consent for marketing**: newsletters, birthday greetings and scheme communications go only to clients with the new "consents to newsletters and greetings" box ticked on the client record, and carry an unsubscribe line. Business emails (proposals, letters, agreements, reviews, request updates) do not need it. To honour an unsubscribe, untick the box.
- **Campaigns** (`/comms/campaigns/`): audience filters, recipient preview with skipped counts, **approval by a different person with the approve permission** before queuing, no duplicates.
- **Birthdays**: `python manage.py process_outbox` queues today's greetings (consenting clients, once per year) and sends everything due. Schedule it every 5-10 minutes.
- **Tasks** (`/tasks/`): automatic tasks for incomplete onboarding, missing documents, risk profiling/reassessment, annual reviews, unsuitability steps, proposal follow-up (including accepted proposals needing a separate instruction), agreements, open requests, complaints, failed emails and review action points. One task per situation; it resolves itself when the work is done; snoozing needs a reason and a number of days; rules, priorities and day limits are admin-editable (`tasks.rules`). Run `python manage.py generate_tasks` daily (also a "Refresh" button).

### Email setup
Out of the box emails are only printed to the console. For real sending add to `.env`: `COMMS_SMTP_HOST`, `COMMS_SMTP_PORT`, `COMMS_SMTP_USER`, `COMMS_SMTP_PASSWORD`, `COMMS_SMTP_TLS`, `DEFAULT_FROM_EMAIL`. Gmail/Google Workspace normally need an app password; Microsoft 365 often has password-based SMTP disabled and may need your admin to enable it. Test with one email to yourself first.

## Updating from Phase 7
`pip install -r requirements.txt`, `python manage.py migrate`, `python manage.py seed_defaults`. Then schedule: `generate_tasks` (daily), `expire_proposals` (daily), `process_outbox` (every 5-10 minutes).

## How to test Phase 8
1. Tick the consent box on a client, add an email address. Open Email client, load a template, send to yourself (console mode prints it; real SMTP delivers).
2. Email a proposal using its "Email to client" link; confirm it shows as sent.
3. Capture a redemption request for a held scheme; try too many units (rejected); verify as a different user; complete with a reference. Confirm no holding changed.
4. Register a complaint, acknowledge, escalate, resolve with a root cause, close.
5. Open `/tasks/`, press Refresh, follow a task link, complete the work, refresh again and see it disappear. Try snoozing without a reason.
6. Create a campaign, check the preview counts, approve as a different user, queue it.
7. Change a task rule or complaint target days in Config items (author proposes, Compliance approves).

## Phase 7 added (proposals, agreements, client decisions)
- **Proposals** (`/proposals/`; start from a client's timeline > New proposal): draft with proposed schemes (lump sum or SIP, amount, reason per scheme), rationale, optional linked goal, attached saved scheme comparison and supporting documents. Each line shows its fit with the client's CURRENT risk profile.
- **Issue = freeze**: issuing locks the version, snapshots the client's existing holdings and risk profile, copies the disclosures (admin-editable, `proposals.disclosures`), sets a validity date (default 15 days, `proposals.settings`), and produces a hashed PDF stored in the client's documents. Changes need a **new version**; old versions and their client responses stay.
- **Risk-limit exceptions**: a scheme above the client's limit (or not classified) cannot be issued without a documented reason and approval by a different person holding the Compliance permission. Any later edit voids the approval. A proposal cannot be issued for a client with no risk profile.
- **Client decisions** (manual route; relay/e-sign later through the same interface): I Agree / I Do Not Agree / Request Clarification / Request Changes, recorded against the exact version and its hash, with evidence or the client's own wording. The proposal must be marked sent first.
- **Hard rules, in code and tests**: acceptance never creates a transaction or changes a risk profile; silence is never acceptance (proposals simply EXPIRE; run `python manage.py expire_proposals` daily, it also runs when the list is opened); an expired or superseded version cannot be accepted (a query or rejection is still recorded).
- **Agreements** (`/clients/<id>/agreements/`): generate from admin-editable templates (`agreements.templates`, default is a sample distributor agreement for your compliance reviewer to replace), mark sent, record the client's response with evidence. Accepting auto-completes the "agreement" onboarding checklist item.

## Updating from Phase 6
`pip install -r requirements.txt`, `python manage.py migrate`, `python manage.py seed_defaults`.

## How to test Phase 7
1. Give a client a risk profile and holdings; open their timeline > New proposal.
2. Add a scheme within the client's limit, write a rationale, issue it; download the PDF; try editing after issue (blocked) and create a version 2.
3. Add a scheme above the limit: issuing is blocked. Enter a reason, approve as a different Compliance user, then issue.
4. Mark sent, record each of the four decisions (using separate test proposals) and confirm statuses; confirm no holding or risk profile changed.
5. Set a validity in the past (or wait) and run `expire_proposals`; confirm "expired", and that accepting it is refused.
6. Generate an agreement, mark sent, record acceptance with a file; check the onboarding checklist item completes.
7. Check the other RM and the auditor have the access you expect.

## Phase 6 added (unsuitability and scheme comparison)
- **Mismatch detection**: compares each current holding's scheme risk-o-meter level with the client's current risk category using an admin-editable **matrix** (`unsuitability.matrix`, needs Compliance approval) and severity tiers by number of levels above the limit. **The shipped matrix is a conservative PROPOSAL, not your rule: review it before relying on it.** Clients with no risk profile, categories missing from the matrix, and schemes with no risk level are reported, never silently treated as fine.
- **Cases**: `/unsuitability/`. Scan one client or all your clients. Rescans add new items and mark resolved ones; they never reset history.
- **Letters**: PDF generated from admin-editable wording (`unsuitability.letter_template`), versioned and hashed, stored in the client's documents. A letter must be marked **sent** (via email/post/hand) before a response can be recorded.
- **Client responses (manual route)**: staff record read-and-understood / disagree / reassessment request / exit-switch discussion, with evidence file or the client's own wording, tied to the exact letter version and its hash. Immutable. Channel interface (`core/ack_channels.py`) is ready for the later relay or e-sign adapters.
- **Hard rules, enforced in code and tests**: nothing here changes a risk category, creates a transaction, or treats silence as acceptance. A case cannot be closed as "acknowledged" without an acknowledgement on file, "reassessed" needs a new assessment, other reasons need a note. Overdue follow-ups are flagged.
- **Scheme comparison**: `/schemes/compare/` (2 to 4 schemes): AMC, category, risk level, benchmark, NAV, expense ratio, AUM, fund manager, returns, exit load, holdings and sector text and more. Every value shows its **source and effective date**, old values are highlighted, missing values show "-" (never invented). With `?client=` it adds a "fit with this client's risk profile" row. Excel and PDF export; **Save snapshot** freezes the comparison (for proposals later).

## Updating from Phase 5
`pip install -r requirements.txt`, `python manage.py migrate`, `python manage.py seed_defaults`.

## How to test Phase 6
1. Using the Phase 4 sample files, give a client a risk assessment (Moderate or lower) and import holdings.
2. Open `/unsuitability/` > Scan. Open the case; check the mismatched scheme, severity and values.
3. Generate the letter, download the PDF, mark it sent. Try recording a response before marking sent (rejected).
4. Record a response with evidence; confirm status changes and the risk profile is unchanged.
5. Try closing as "acknowledged" with no response (rejected). Record an exit/switch discussion and confirm no order exists anywhere.
6. Change the matrix as Administrator, approve as Compliance Reviewer, rescan; check the effect.
7. Compare 2-3 schemes from a client's page, check source/date under each value, export Excel and PDF, save a snapshot.
8. As another RM and as the auditor, confirm access limits.

## Phase 5 added (integration with your separate year-wise review application)
This app does NOT recompute reviews; it stores and links the results of your existing review application, one record per client per financial year.
- **Attach a review**: `/clients/<id>/reviews/` > Add review. Upload the review file (PDF/Excel) and optionally key in summary values, recommendations and action points. Files are stored as versioned, hashed documents.
- **Or import summaries in bulk**: Imports page > "Annual review summaries" (CSV/Excel, one row per client and year; column names configurable). Sample: `samples/5_review_summary_sample.csv`.
- **Never overwritten**: saving the same year again creates version 2; earlier versions and earlier years stay. Reviews are immutable.
- **Year-on-year view**: portfolio value change, risk category change flagged, recommendations and action points per year.
- **Reviews due**: `/reviews/due/` lists clients (within your access) with no review for the current financial year (April start, configurable in `reviews.settings`).
- A review can record the risk category stated in it but can never change the client's actual risk assessment.
- Action points are captured now; automatic follow-up tasks come in Phase 8.

## Updating from Phase 4
`pip install -r requirements.txt`, `python manage.py migrate`, `python manage.py seed_defaults`.

## How to test Phase 5
1. Open a client > Reviews > Add review with a PDF and a few values for FY 2025-26. Save it again with changed values and confirm version 2 appears and version 1 remains.
2. Add a review for the previous year and check the year-on-year table and risk-change flag.
3. Import `samples/5_review_summary_sample.csv` on the Imports page (edit the client code if needed); import it twice and confirm no duplicate.
4. Open `/reviews/due/`; clients with a current-year review disappear from the list.
5. Log in as another RM and as the auditor: other RM cannot see it; auditor can view but not add.

## Phase 4 added
- **Scheme master** (AMC, scheme, AMFI code, ISIN, category, plan/option, SEBI risk-o-meter level, benchmark) and **append-only scheme data points** (NAV, expense ratio, AUM, fund manager, returns...). Every value stores its **source and effective date**.
- **Controlled imports** at `/imports/` (CSV, Excel .xlsx, and the AMFI NAVAll text file): step 1 validates and shows every error by row with nothing saved; step 2 commits. Re-importing the same file is safe (duplicates skipped, and you are warned). Column names are matched through admin-editable aliases (`imports.mappings`), so your own file layout can be accommodated without code changes.
- **Folios and holdings**: holdings arrive only through validated imports and are stored as append-only snapshots by date, so history is preserved. A folio is never silently reassigned to another client.
- **Client portfolio page** `/clients/<id>/portfolio/`: valuation at the latest NAV on record (with NAV date and source), gain/loss, asset allocation, scheme risk level. Holdings with no NAV are flagged, not hidden; stale NAVs are warned (days configurable in `portfolio.settings`).
- **Goal mapping** of holdings to client goals (cannot exceed 100% per holding).
- Permissions: RMs can import holdings only for their own clients; scheme master, NAV and scheme data imports need the Operations/Admin permission.
- Scheme category to asset class mapping is configurable (`schemes.asset_class_map`).

## Updating from Phase 3
`pip install -r requirements.txt`, `python manage.py migrate`, `python manage.py seed_defaults`.

## How to test Phase 4 (fictional files are in `samples/`)
1. Create a client (its code is usually CLIENT-00001; edit the sample file if different).
2. Open `/imports/`. Import in order: scheme master, AMFI NAV file, scheme data, holdings (see `samples/README.txt`). Review the validation page each time, then commit.
3. Open the client's portfolio page: check values, allocation and NAV dates.
4. Break a file on purpose (wrong risk level, missing source, unknown scheme, bad date) and confirm row-level errors appear and nothing is saved.
5. Re-import the same file and confirm no duplicates and a warning.
6. Log in as another RM: they cannot see the client or import holdings for them, and cannot import the scheme master.
7. Try mapping a holding to goals totalling more than 100% (rejected).

## Phase 3 added
- **Configurable risk questionnaire and scoring** (`risk.questionnaire`, `risk.score_bands`): add/remove questions, change options, scores and weights, sections, and category bands. Invalid config is rejected when proposed. Sensitive changes still need Compliance approval. **The questions shipped are SAMPLES** - replace them with your real questionnaire.
- **Immutable, versioned assessments** that store a snapshot of the questions and bands used, so old assessments stay readable after changes. Reassessment due date from config (default 12 months).
- **Age-based fallback** only as a documented exception (reason required); minors are not profiled. Rules in `risk.age_fallback`.
- **Score remap tool** at `/tools/risk-remap/`: paste a modified questionnaire, get suggested scaled bands and an impact list of existing clients. It changes nothing.
- **Risk page per client**: `/clients/<id>/risk/` (history, run assessment, PDF report stored in documents).
- **Financial goals** (types configurable) with target, date, priority, accumulated value, progress; **financial strength** as separate append-only assessments with configurable thresholds. Neither can change a risk category.

## Updating from Phase 2
`pip install -r requirements.txt`, `python manage.py migrate`, then **`python manage.py seed_defaults`** again (adds new config items and role permissions; safe to re-run).

## How to test Phase 3
1. Open a client's timeline, click "Open risk profile", run an assessment, check the category and history.
2. Generate the PDF report; confirm it appears in Documents and downloads.
3. Run a second assessment; confirm v1 stays unchanged and v2 becomes current.
4. Try "age-based fallback" without a reason (rejected) and with one.
5. Admin > Config items > risk.questionnaire: propose a new version as Administrator, submit for review, then approve as Compliance Reviewer (a different user). Check the author cannot approve their own change.
6. Open `/tools/risk-remap/` after editing questions to see the impact preview.
7. Add goals and a financial strength record in admin; confirm the risk category does not change.
8. Log in as a read-only auditor and confirm they can view but not run assessments.

## Phase 2 added
- **Onboarding checklists**: generated per client type from admin config (`onboarding.checklists`), with built-in defaults for individual, minor, HUF, company, trust, LLP, partnership. Re-generating never resets progress. Skipping a required item needs a reason. Onboarding turns complete automatically when all required items are done or skipped.
- **Documents**: private storage (not web-served), versioned, SHA-256 hash per version, upload rules (types, max size) admin-configurable (`documents.upload_rules`), never deleted.
- **Secure download**: login + record-level permission check, every download audited.
- **PDF**: client profile summary (ReportLab, installs cleanly on Windows). Branding name from config `branding.company`.
- **Client timeline page**: `/clients/<id>/timeline/` (linked from each client in admin) showing checklist progress, documents and the full timeline.

## How to test Phase 2 on your PC
1. Update: copy over the new code, run `pip install -r requirements.txt`, then `python manage.py migrate`.
2. Log in at `/admin/`, create a client (checklist is generated automatically).
3. Open Onboarding > Checklist items, tick items complete using the action menu; try skipping a required item.
4. Open Documents > Add (choose client, type, title, and a file). To add a new version, open the document and choose another file. Then open the client's timeline link and download it.
5. In Clients, select a client and run action "Generate client profile PDF".
6. Log in as a second Relationship Manager and confirm they cannot see the first RM's client, documents or timeline.

## Windows setup
1. Install Python 3.12 (tick "Add to PATH") and PostgreSQL 16+. Create DB `mfd` and user `mfd_user`.
2. Run `windows\1_install.bat`, edit `.env`, then `windows\2_first_run.bat`.
3. Run `windows\start_server.bat`; open `http://localhost:8100/admin/`.
4. Auto-start: Task Scheduler -> run `start_server.bat` at startup (or install as a service with NSSM).
5. Backups: schedule `windows\backup.bat` nightly to an external drive; keep an encrypted offsite copy.

## Office-PC hardening (important)
UPS for power cuts; BitLocker on the drive (Windows Pro); Windows Update on; no client data on
shared folders; server reachable on the office LAN only; unique login per staff member.

## Tests
`python manage.py test` (about 144 tests covering imports, admin pages, the new screens, tasks, requests, complaints, email, proposals, agreements, unsuitability, comparison, reviews, imports, valuation and portfolio plus safeguards, maker-checker, record-level access, audit, checklists, documents, risk scoring, remap, goals, strength).

## Not yet built (next phases)
Onboarding checklists + documents (2), risk profiling (3), portfolios (4), review adapter (5),
unsuitability (6), proposals + acknowledgement channel interface (7), comms + tasks (8), reports (9).

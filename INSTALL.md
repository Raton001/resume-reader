# ResumeExtractor — Installation Guide

How to install and run ResumeExtractor on a new Windows or Mac laptop.

The application runs inside **Docker**, so you do not need to install Python, Node.js, PostgreSQL or Redis yourself.
Docker downloads and runs all of them for you. A first-time installation takes about **20–30 minutes**, most of it
waiting for downloads.

---

## Contents

1. What you need
2. Step 1 — Install Docker Desktop
3. Step 2 — Copy the application to the new laptop
4. Step 3 — Create the configuration file (.env)
5. Step 4 — Start the application
6. Step 5 — Sign in and try it
7. Everyday use: start, stop, status
8. Optional: move your existing data from the old laptop
9. Optional settings
10. Troubleshooting
11. Uninstalling

---

## 1. What you need

| Item | Windows | Mac |
|---|---|---|
| Operating system | Windows 10 (22H2) or Windows 11, 64-bit | A recent macOS version supported by Docker Desktop (Apple Silicon M1–M4 or Intel) |
| Memory (RAM) | 8 GB minimum, 16 GB recommended | 8 GB minimum, 16 GB recommended |
| Free disk space | 10 GB (about 2 GB for the application images, the rest for data) | 10 GB |
| Other | Virtualization enabled in BIOS/UEFI (enabled on most laptops) and administrator rights | Administrator password |
| Internet | Needed for the first installation only | Needed for the first installation only |

You also need the **ResumeExtractor project folder**, either as a ZIP file or from a Git repository (see Step 2).

> **Note:** Docker Desktop is free for personal use, education and small businesses. Larger companies may need a paid
> Docker subscription. Check Docker's licence terms for your organization.

---

## 2. Step 1 — Install Docker Desktop

### Windows

1. Download **Docker Desktop for Windows** from <https://www.docker.com/products/docker-desktop/>.
2. Run the installer. When asked, keep **"Use WSL 2 instead of Hyper-V"** ticked.
3. Restart the laptop if the installer asks you to.
4. Open **Docker Desktop** from the Start menu and accept the licence. Wait until the bottom-left corner says
   **"Engine running"**.
5. If Docker reports that **WSL** is missing or outdated, open **PowerShell as Administrator** and run the commands
   below, then restart the laptop:

```powershell
wsl --install
wsl --update
```

### Mac

1. Download **Docker Desktop for Mac** from <https://www.docker.com/products/docker-desktop/>.
   Choose **Apple Silicon** (M1/M2/M3/M4) or **Intel chip** to match your Mac
   (Apple menu → *About This Mac* shows which you have).
2. Open the downloaded `.dmg` and drag **Docker** into **Applications**.
3. Open **Docker** from Applications, approve the permission prompts and wait until the whale icon in the menu bar
   shows **"Docker Desktop is running"**.

### Check Docker works (both systems)

Open a terminal (**Windows:** PowerShell; **Mac:** the *Terminal* app) and run:

```bash
docker --version
docker compose version
```

Both commands should print a version number. If they don't, see *Troubleshooting*.

---

## 3. Step 2 — Copy the application to the new laptop

### Option A — ZIP file (most common)

**On the old laptop**, create a clean ZIP that leaves out your secrets and the large generated folders.
On a Mac, run this in Terminal from the folder that *contains* `resume-reader` (for example the Desktop):

```bash
cd ~/Desktop
zip -r resume-reader.zip resume-reader -x "*/node_modules/*" "*/.venv/*" "*/.next/*" "*/storage/*" "resume-reader/.env" "resume-reader/backend/.env" "*/__pycache__/*" "*/.pytest_cache/*" "*/.ruff_cache/*" "*.DS_Store"
```

The ZIP is less than 1 MB. Copy it to the new laptop (USB drive, shared drive or email).

If the old laptop is a **Windows** PC, first delete these folders and files inside a *copy* of the project:
`frontend\node_modules`, `frontend\.next`, `backend\.venv`, `backend\storage`, `.env` and `backend\.env`.
Then right-click the copied folder → **Send to → Compressed (zipped) folder**.

> **Important:** never copy the `.env` file to another laptop or send it by email. It contains passwords.
> You will create a new one in Step 3.

**On the new laptop**, extract the ZIP to a simple location:

* **Windows:** right-click the ZIP → **Extract All…** → choose e.g. `C:\Apps\`. You should then have
  `C:\Apps\resume-reader\`. Avoid OneDrive-synced folders (such as *Documents* or *Desktop* when OneDrive backup
  is on), because syncing can lock files.
* **Mac:** double-click the ZIP and move the `resume-reader` folder to e.g. your home folder or Desktop.

### Option B — Git

If the project is in a Git repository:

```bash
git clone <repository-url> resume-reader
```

On **Windows**, the project includes a `.gitattributes` file that keeps the correct (Linux) line endings.
If you use an older copy without it, clone with `git clone --config core.autocrlf=input <repository-url>`.

---

## 4. Step 3 — Create the configuration file (.env)

The application reads its settings from a file called `.env` in the project folder. You create it from the
template `.env.example`.

### 3.1 Open a terminal in the project folder

**Windows (PowerShell):**

```powershell
cd C:\Apps\resume-reader
Copy-Item .env.example .env
```

**Mac (Terminal):**

```bash
cd ~/Desktop/resume-reader
cp .env.example .env
```

### 3.2 Generate two random secrets

You need two random values: one for **SECRET_KEY** and one for **POSTGRES_PASSWORD**.
Run the command **twice** and copy each result.

**Windows (PowerShell):**

```powershell
$b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); -join ($b | ForEach-Object { $_.ToString('x2') })
```

**Mac (Terminal):**

```bash
openssl rand -hex 32
```

Each command prints a 64-character code made of numbers and the letters a–f, which is safe to paste into the file.

### 3.3 Edit the .env file

Open it in a text editor:

* **Windows:** `notepad .env`
* **Mac:** `open -e .env`

Fill in these lines. Leave everything else as it is.

| Setting | What to enter | Example |
|---|---|---|
| `SECRET_KEY` | First random value from 3.2 | `3f9a…` (64 characters) |
| `POSTGRES_PASSWORD` | Second random value from 3.2 | `b71c…` (64 characters) |
| `INITIAL_ADMIN_EMAIL` | Email address of the first administrator | `admin@yourcompany.com` |
| `INITIAL_ADMIN_PASSWORD` | Password for that administrator | `Recruit-2026!Strong` |
| `INITIAL_ORG_NAME` | Your company or agency name | `Acme Recruitment` |

The result should look like this (your values will differ):

```text
SECRET_KEY=3f9a6c0e5b2d...
POSTGRES_PASSWORD=b71c09e4d8a3...
INITIAL_ADMIN_EMAIL=admin@yourcompany.com
INITIAL_ADMIN_PASSWORD=Recruit-2026!Strong
INITIAL_ORG_NAME=Acme Recruitment
```

**Rules that matter:**

* The admin password must be at least **10 characters** and contain at least three of: lowercase letter,
  uppercase letter, number, symbol. Otherwise the administrator is **not created**.
* Use a normal email address. Special internal domains such as `name@company.local` are rejected at sign-in.
* Do not put spaces or quotation marks around the values.
* On Windows, make sure Notepad saves the file as `.env` and not `.env.txt`. In Notepad choose
  *Save as type: All files*, or check the name with `dir` in PowerShell.

Save and close the file.

---

## 5. Step 4 — Start the application

In the same terminal, still inside the project folder, run:

```bash
docker compose up -d --build
```

The first run downloads and builds everything. This usually takes **5–15 minutes** depending on the internet
connection. Later starts take a few seconds.

When the command finishes, check that everything is running:

```bash
docker compose ps
```

You should see six services: `postgres`, `redis` and `backend` showing **(healthy)**, plus `worker`, `beat` and
`frontend` showing **Up**. The backend prepares the database automatically on first start. If `backend` shows
*starting*, wait 30 seconds and run the command again.

---

## 6. Step 5 — Sign in and try it

1. Open a web browser (Chrome, Edge, Safari or Firefox) and go to **<http://localhost:3000>**.
2. Sign in with the `INITIAL_ADMIN_EMAIL` and `INITIAL_ADMIN_PASSWORD` you entered in `.env`.
3. To check everything works, go to **Upload Resumes** and upload the test files from the project's `samples`
   folder: `resumes_january.zip`, `resumes_february.rar` and the files in `samples/individual`. Tick the consent
   box and click **Upload**. Within a few seconds the candidates appear on the **Candidates** page.
4. Add your colleagues under **User Management**.
5. To send emails to candidates, follow the [Email Campaigns user guide](docs/EMAIL_CAMPAIGNS.md). You will
   need the SMTP details (and, for Gmail or Microsoft 365, an app password) of a real mailbox to send from.

> **Tip:** after the first successful sign-in you can remove `INITIAL_ADMIN_PASSWORD` from `.env`. It is only used
> when the database is empty. Change your password any time under **Settings → Account**.

Interactive API documentation for developers is available at <http://localhost:3000/api/docs>.

---

## 7. Everyday use: start, stop, status

**Docker Desktop must be running** before you start the application. You can set it to launch at login:
Docker Desktop → *Settings → General → Start Docker Desktop when you sign in*.

Run these commands in a terminal **inside the project folder**:

| Task | Command |
|---|---|
| Start the application | `docker compose up -d` |
| Stop the application (your data is kept) | `docker compose down` |
| Check what is running | `docker compose ps` |
| View recent logs | `docker compose logs --tail 100 backend worker` |
| Restart after changing `.env` | `docker compose up -d` |
| Rebuild after updating the code | `docker compose up -d --build` |

All data (database and uploaded resumes) is stored in Docker volumes and survives stopping and restarting the
application and the laptop.

> **Warning:** `docker compose down -v` (with `-v`) **permanently deletes all data**. Use it only to start
> completely fresh.

### Updating to a new version

1. Stop the application: `docker compose down`
2. Replace the project files with the new version. **Keep your existing `.env` file.**
3. Start and rebuild: `docker compose up -d --build`

Database changes are applied automatically when the backend starts.

---

## 8. Optional: move your existing data from the old laptop

Skip this section if you want to start with an empty system.

The new installation starts empty. To bring over the candidates, upload history and stored resume files, make a
backup on the old laptop and restore it on the new one. The commands below work in both PowerShell and the Mac
Terminal. Run them inside the project folder.

### 8.1 Back up (old laptop, application running)

```bash
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB" -f /tmp/resumeextractor.dump'
docker compose cp postgres:/tmp/resumeextractor.dump ./resumeextractor.dump
docker run --rm -v resumeextractor_storage:/data -v "${PWD}:/backup" alpine tar czf /backup/storage-backup.tgz -C /data .
```

This creates two files in the project folder: `resumeextractor.dump` (the database) and `storage-backup.tgz` (the
resume files). They contain personal data, so transfer them securely (for example on an encrypted USB drive) and
delete them afterwards.

### 8.2 Restore (new laptop, after Step 3)

Copy both files into the new project folder, then run:

```bash
docker compose up -d postgres
docker compose cp ./resumeextractor.dump postgres:/tmp/resumeextractor.dump
docker compose exec -T postgres sh -c 'pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB" /tmp/resumeextractor.dump'
docker run --rm -v resumeextractor_storage:/data -v "${PWD}:/backup" alpine sh -c "tar xzf /backup/storage-backup.tgz -C /data"
docker compose up -d --build
```

Then sign in with the **same accounts and passwords you used on the old laptop**. Because the restored database
already contains users, `INITIAL_ADMIN_EMAIL` and `INITIAL_ADMIN_PASSWORD` are ignored.

---

## 9. Optional settings

Change these in `.env`, then run `docker compose up -d` to apply them.

| Goal | Settings |
|---|---|
| Use a different web address port (if 3000 is taken) | Add `FRONTEND_PORT=3001`, then open <http://localhost:3001> |
| Port conflicts with another database or Redis on the laptop | Change `POSTGRES_HOST_PORT` (default 5434) or `REDIS_HOST_PORT` (default 6380) |
| Default country for phone numbers without a `+` code | `DEFAULT_PHONE_REGION=MY` (e.g. `SG`, `GB`, `US`); can also be changed in the app under *Settings* |
| Send password-reset emails | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` |
| AI-assisted extraction (optional, paid OpenAI account) | `AI_PROVIDER=openai` and `OPENAI_API_KEY=<your key>` |
| Larger uploads | `MAX_UPLOAD_FILE_SIZE_MB` (per archive), `MAX_RESUME_FILE_SIZE_MB` (per resume) |
| Faster processing of big batches | `WORKER_CONCURRENCY=8` (uses more memory and CPU) |
| Virus scanning of uploads | Set `MALWARE_SCANNER=clamav`, then start with `docker compose --profile clamav up -d` (needs about 2 GB more RAM) |

**Using it from other computers on the same network:** other people can open `http://<this-laptop's-IP>:3000`.
The operating system firewall may ask for permission the first time. For use over the internet or by a whole
company, use a proper server with HTTPS. The *Deployment* section of `README.md` describes this.

---

## 10. Troubleshooting

| Problem | Solution |
|---|---|
| `docker: command not found` / `'docker' is not recognized` | Docker Desktop is not installed or not running. Start Docker Desktop, wait for *Engine running*, then open a **new** terminal window. |
| `Cannot connect to the Docker daemon` / `error during connect` | Docker Desktop is still starting. Wait a minute and try again. |
| Windows: Docker Desktop says WSL 2 is required or fails to start | Run `wsl --install` and `wsl --update` in PowerShell **as Administrator**, restart. If it mentions virtualization, enable *Intel VT-x* / *AMD-V (SVM)* in the BIOS/UEFI settings. |
| `required variable POSTGRES_PASSWORD is missing` / `set POSTGRES_PASSWORD in .env` | The `.env` file is missing, has the wrong name (e.g. `.env.txt`) or the value is empty. Repeat Step 3. Run the command inside the project folder. |
| `port is already allocated` / `address already in use` | Another program uses that port. Set `FRONTEND_PORT`, `POSTGRES_HOST_PORT` or `REDIS_HOST_PORT` in `.env` to a free number (see *Optional settings*), then `docker compose up -d`. |
| The page at localhost:3000 does not load | Run `docker compose ps`. If `backend` is not *healthy*, run `docker compose logs --tail 50 backend` to see why. Wait 1–2 minutes after the first start. |
| Sign-in says *Invalid email or password* on a fresh install | The administrator was probably not created because the password did not meet the rules. Run `docker compose logs backend` and look for *Initial admin not created*. Fix `INITIAL_ADMIN_PASSWORD` in `.env`, then run `docker compose down -v` (wipes the still-empty database) and `docker compose up -d`. |
| Sign-in says the email *is not valid* | Use a normal email domain for the admin, not `.local`, `.test`, `.internal` and similar. |
| Forgot the administrator password (no email set up) | Click *Forgot password?* on the sign-in page, then run `docker compose logs backend` and copy the reset link printed after `[DEV EMAIL]`. |
| Need another administrator account | `docker compose exec backend python -m app.cli create-admin --org "Second Org" --email you@company.com` (prompts for a password; creates a separate organization). For the same organization, add users in the app under *User Management*. |
| First build fails with a network or download error | Check the internet connection (and company proxy or VPN), then run `docker compose up -d --build` again. It continues where it stopped. |
| Mac: very slow or out of memory | Docker Desktop → *Settings → Resources*: give Docker at least 4 GB of memory. |
| A resume shows **Failed** | Open the batch under *Upload History* to see the reason. Scanned image-only PDFs cannot be read (no OCR). Password-protected or damaged files are rejected. |
| Start completely fresh (**deletes all data**) | `docker compose down -v`, then `docker compose up -d --build` |

To get help, send the output of `docker compose ps` and `docker compose logs --tail 200 backend worker`.
Remove any personal data from the logs first.

---

## 11. Uninstalling

1. In the project folder, stop and remove the application **and all its data**:

```bash
docker compose down -v --rmi local
```

2. Delete the project folder.
3. Optionally uninstall Docker Desktop:
   * **Windows:** *Settings → Apps → Installed apps → Docker Desktop → Uninstall*
   * **Mac:** open Docker Desktop → *Troubleshoot* (bug icon) → *Uninstall*, then drag Docker from Applications to
     the Bin.

---

*For developers:* to run the code without Docker (Python 3.13 and Node.js 22), and for architecture, testing and
production deployment, see `README.md`.

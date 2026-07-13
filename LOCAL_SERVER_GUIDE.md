# ORCAS Local Server Guide

This machine is configured to run the backend and PostgreSQL database locally with Docker.

## Current Layout

```text
Frontend source: frontend/
Backend source: backend/
Backend runtime: Docker container orcas-backend
Database runtime: Docker container orcas-postgres
Database volume: orcasvideo_orcas_pgdata
Production database: orcas_prod
Test database: orcas_temp
```

## Start And Stop

Start backend + database:

```powershell
.\scripts\start-stack.ps1
```

Stop backend + database:

```powershell
.\scripts\stop-stack.ps1
```

Check status:

```powershell
docker compose ps
.\scripts\db-status.ps1
```

Backend URLs:

```text
http://127.0.0.1:8000/healthz
http://127.0.0.1:8000/docs
```

## Daily Development Workflow

Use this workflow when a new feature can change data:

```powershell
cd "C:\src\ORCAS VIDEO"

.\scripts\db-status.ps1
.\scripts\backup-prod.ps1
.\scripts\reset-temp.ps1
.\scripts\use-db.ps1 -Target temp
```

Then code and test against `orcas_temp`.

When testing is done:

```powershell
.\scripts\use-db.ps1 -Target prod
```

Important: the public Vercel frontend calls the backend on this PC through ngrok.
If the backend is switched to `orcas_temp`, the public site also reads temp data.
Switch back to `prod` after testing.

## Backend Code Changes

After editing files in `backend/`, rebuild and restart the backend container:

```powershell
cd "C:\src\ORCAS VIDEO"
docker compose up -d --build backend
```

Check backend health:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/healthz
Invoke-RestMethod https://coexist-smuggling-cattle.ngrok-free.dev/healthz -Headers @{ "ngrok-skip-browser-warning" = "1" }
```

If only environment variables changed in `.env`, recreate the backend:

```powershell
docker compose up -d --force-recreate backend
```

## Frontend Code Changes

Test frontend locally:

```powershell
cd "C:\src\ORCAS VIDEO\frontend"
npm run dev
```

Open:

```text
http://127.0.0.1:5173
```

Build before deploying:

```powershell
npm run build
```

Production frontend is hosted on Vercel:

```text
https://orcas-video.vercel.app
```

Deploy from the Vercel project owner account. The production frontend must keep:

```text
VITE_API_BASE=https://coexist-smuggling-cattle.ngrok-free.dev
```

## Auto Start After Windows Login

This machine has a Windows scheduled task that can start Docker, backend, PostgreSQL, and ngrok automatically after login.

Register or update it:

```powershell
.\scripts\register-auto-start.ps1
```

Remove it:

```powershell
.\scripts\unregister-auto-start.ps1
```

Manual run of the same startup flow:

```powershell
.\scripts\start-public-stack.ps1
```

Logs:

```text
.runtime\auto-start.log
.runtime\public-backend-url.txt
```

## Keep The PC Running With The Screen Off

The ORCAS backend keeps running when the screen is off, as long as Windows does not sleep.

Recommended Windows settings:

```text
Settings > System > Power & battery > Screen and sleep
Turn off my screen: any short time is ok
Put my device to sleep: Never
```

Useful keyboard options:

```text
Win + L
```

Locks Windows. The system keeps running. The screen turns off based on Windows power settings.

This repo also creates a desktop shortcut:

```text
%USERPROFILE%\Desktop\Turn Off Screen.lnk
```

Hotkey:

```text
Ctrl + Alt + O
```

This turns the monitor off immediately while Docker, PostgreSQL, backend, and ngrok keep running.
Move the mouse or press any key to wake the monitor.

## Frontend Local

```powershell
cd frontend
npm run dev
```

Open:

```text
http://127.0.0.1:5173
```

## Use Production Or Temp Database

Use production database:

```powershell
.\scripts\use-db.ps1 -Target prod
```

Use temp database for testing:

```powershell
.\scripts\use-db.ps1 -Target temp
```

Reset temp database from production:

```powershell
.\scripts\reset-temp.ps1
```

## Backup And Restore

Create a new backup dump from production:

```powershell
.\scripts\backup-prod.ps1
```

Restore production from a dump:

```powershell
.\scripts\restore-prod.ps1 -DumpPath "C:\path\to\backup.dump" -Force
```

## Cloudflare Tunnel

Temporary quick tunnel without a Cloudflare domain:

```powershell
.\scripts\cloudflare-quick-tunnel.ps1
```

This prints a temporary URL like:

```text
https://example.trycloudflare.com
```

Use this only for testing. The URL changes when the tunnel is recreated.

Login once:

```powershell
.\scripts\cloudflare-login.ps1
```

Create a permanent tunnel after you know the hostname, for example `api.example.com`:

```powershell
.\scripts\cloudflare-create-tunnel.ps1 -Hostname "api.example.com"
```

Run the tunnel:

```powershell
.\scripts\cloudflare-run-tunnel.ps1
```

The tunnel should point the public hostname to:

```text
http://localhost:8000
```

## Vercel

Deploy the frontend from the `frontend/` folder with the project owner's Vercel account.

Current production frontend:

```text
https://orcas-video.vercel.app
```

Set this Vercel environment variable:

```text
VITE_API_BASE=https://coexist-smuggling-cattle.ngrok-free.dev
```

Replace this value if the backend public tunnel URL changes.

## ngrok Free Dev Domain

Use this when you do not have a domain yet but want a more stable free public URL than Cloudflare Quick Tunnel.

1. Create an ngrok account.
2. Install the ngrok CLI.
3. Add your authtoken:

```powershell
.\scripts\ngrok-add-token.ps1
```

4. Find your free Dev Domain in the ngrok dashboard under Gateway > Domains.
5. Start the tunnel:

```powershell
.\scripts\ngrok-start.ps1 -Domain "your-domain.ngrok-free.dev"
```

If you omit `-Domain`, ngrok will print the assigned public URL:

```powershell
.\scripts\ngrok-start.ps1
```

For Vercel, set:

```text
VITE_API_BASE=https://coexist-smuggling-cattle.ngrok-free.dev
```

Backend CORS is configured with:

```text
CORS_ORIGINS=http://127.0.0.1:5173,http://localhost:5173,https://orcas-video.vercel.app
CORS_ORIGIN_REGEX=https://.*\.vercel\.app
```

# ORCAS VIDEO

ORCAS VIDEO is an internal analytics application with three local services:

- React and Vite frontend
- FastAPI backend
- PostgreSQL database

## Local development

Docker Desktop is the supported way to run the complete project locally. It
keeps the backend, frontend, and database versions consistent across developer
machines.

Follow [DEV_SETUP.md](DEV_SETUP.md) for the one-command setup, local accounts,
daily commands, and Git workflow.

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\setup-dev.ps1 `
  -DumpPath ".\backups\orcas-dev-real-sanitized-20260713.dump" `
  -ResetDatabase
```

## Data and secrets

Real operational data is distributed separately and only to authorized
developers. The development dump replaces real login credentials with safe
local accounts. Never commit `.env`, database dumps, spreadsheets, logs, API
keys, or production credentials.

Copy `.env.example` to `.env` for local configuration. Production deployment
credentials are not included in this repository.

## Branches

- `main`: stable release source
- `develop`: shared integration branch
- `feature/*`: developer changes merged into `develop` through pull requests

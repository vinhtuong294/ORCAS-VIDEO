# ORCAS VIDEO local development

This setup runs PostgreSQL, FastAPI, and Vite in Docker. Backend and frontend
source directories are mounted into their containers, so code changes reload
automatically.

## Requirements

- Windows 10/11
- Docker Desktop with WSL 2 enabled
- Git
- The private development dump supplied separately by the project owner

The dump is intentionally excluded from Git because it contains operational
business data. Never commit `.env`, `*.dump`, `*.db`, spreadsheets, or logs.

## First setup

1. Clone the repository and enter its directory.
2. Put the supplied dump somewhere outside the repository, or in the ignored
   `backups` directory.
3. Run PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\setup-dev.ps1 `
  -DumpPath ".\backups\orcas-dev-real-sanitized-20260713.dump" `
  -ResetDatabase
```

The script creates `.env` from `.env.example`, restores the development data,
builds the backend image, installs frontend dependencies, and starts all three
containers.

## Local URLs and accounts

- Frontend: `http://127.0.0.1:5173`
- Backend: `http://127.0.0.1:8000`
- API docs: `http://127.0.0.1:8000/docs`
- Admin: `devadmin` / `DevOnly@123`
- Seller examples: `seller01`, `seller02`, ... / `DevOnly@123`

Seller demo accounts are mapped to the real seller scopes present in the
development dump. Use the admin Manage page to see each mapping.

## Daily development

Start or rebuild the stack:

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```

View logs:

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml logs -f backend
docker compose -f docker-compose.yml -f docker-compose.dev.yml logs -f frontend
```

Run the backend test suite:

```powershell
docker exec orcas-backend-dev pytest -q
```

Stop without deleting development data:

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml down
```

Only use `-ResetDatabase` when the local development database may be erased and
restored from the dump.

## Git workflow

Create a branch for each change:

```powershell
git switch develop
git pull
git switch -c feature/short-description
```

Commit and push the feature branch, then open a pull request into `develop`.
Do not commit local secrets or push directly to production from a feature branch.

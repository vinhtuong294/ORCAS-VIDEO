# ORCAS VIDEO

For production ownership transfer and self-host installation, read
[SELF_HOST_HANDOVER.md](SELF_HOST_HANDOVER.md) and use
[scripts/setup-selfhost-handover.ps1](scripts/setup-selfhost-handover.ps1).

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

## Product and video media

The authenticated `POST /media/resolve` endpoint resolves media for the rows
currently visible in Predict and Report. The backend never crawls a TikTok page
directly. It delegates media lookups to the configured TikTok Scraper API,
which owns the crawler/proxy session:

- `product`: `GET /api/shop?productId={id}` and read `mainImageUrl`. A missing
  main image renders a placeholder and never falls back to a video cover.
- `video`: `GET /api/video?username={username}&videoId={videoId}` and read
  `coverUrl` plus the direct MP4 `videoUrl`.

Product `mainImageUrl` is persisted as both `image_url` and `thumbnail_url`.
Video `coverUrl` is persisted as the image/thumbnail while `videoUrl` is stored
separately in `video_url`. `canonical_url` remains the human-facing TikTok URL
and is not used for crawling.

The video preview uses `video_url` directly and falls back to the saved cover if
the CDN refuses client-side playback. If the crawler returns a URL bound to its
residential proxy or cookie session, it should expose a browser-reachable stream
URL; this backend intentionally does not relay or crawl TikTok media itself.

An admin crawler can publish up to 500 assets per request with
`POST /media/assets/batch-upsert`. Each item must include `user_name`,
`shop_name`, `entity_type` (`product` or `video`), `entity_id`, and an absolute
HTTP(S) `image_url` or `thumbnail_url`. For products, the crawler may instead
send its ordered `main_images` URL list; the API always uses the first item as
the main product image. Optional fields include `canonical_url`, `video_url`,
`source`, `source_video_id`, `width`, `height`, and `display_name`. The API validates
seller/shop ownership and records the batch in the audit log.

The canonical US product page is derived directly from the product ID as
`https://shop.tiktok.com/us/pdp/{product_id}`. Security Check pages or their
images are never accepted as product artwork.

`TIKTOK_SCRAPER_BASE_URL` is the backend-only base URL for the TikTok Scraper
API, and `TIKTOK_SCRAPER_API_KEY` is sent as the `X-API-Key` header on both
`/api/shop` and `/api/video` requests. Never put the API key in frontend/Vite
environment variables. `MEDIA_CRAWLER_BASE_URL` remains a backward-compatible
fallback for older local deployments. Docker Compose can still use
`MEDIA_CRAWLER_DOCKER_BASE_URL` when no TikTok Scraper URL is configured.
`MEDIA_CRAWLER_TIMEOUT_SECONDS` defaults to 20 seconds and is clamped to 1–60
seconds. `MEDIA_CRAWLER_MAX_CONCURRENCY` defaults to 3 and limits outbound
Crawler traffic across all simultaneous API requests. The frontend resolves a
cold page in sequential groups of six, rendering each completed group while
the next one loads. Media resolve requests use a dedicated 90-second timeout;
transient request failures retry at most twice with bounded backoff. Successful
TikTok Scraper results refresh after four hours; provider failures are retried
after two minutes. Curated product assets submitted through batch-upsert remain
authoritative until replaced; video assets still refresh after four hours
because their cover and MP4 URLs may be signed and expire.

## Branches

- `main`: stable release source
- `develop`: shared integration branch
- `feature/*`: developer changes merged into `develop` through pull requests

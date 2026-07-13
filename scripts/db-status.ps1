param(
    [string]$User = "orcas_user",
    [string]$Container = "orcas-postgres"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

Push-Location $Root
try {
    docker compose up -d postgres | Out-Host
    docker exec $Container psql -U $User -d orcas_prod -c "SELECT datname, pg_size_pretty(pg_database_size(datname)) AS size FROM pg_database ORDER BY pg_database_size(datname) DESC;" | Out-Host
    docker exec $Container psql -U $User -d orcas_prod -c "SELECT 'orcas_prod.tiktok_videos' AS table_name, COUNT(*) AS rows FROM tiktok_videos UNION ALL SELECT 'orcas_prod.creator_upload_status', COUNT(*) FROM creator_upload_status UNION ALL SELECT 'orcas_prod.users', COUNT(*) FROM users UNION ALL SELECT 'orcas_prod.shops', COUNT(*) FROM shops;" | Out-Host
    docker exec $Container psql -U $User -d orcas_temp -c "SELECT 'orcas_temp.tiktok_videos' AS table_name, COUNT(*) AS rows FROM tiktok_videos UNION ALL SELECT 'orcas_temp.creator_upload_status', COUNT(*) FROM creator_upload_status UNION ALL SELECT 'orcas_temp.users', COUNT(*) FROM users UNION ALL SELECT 'orcas_temp.shops', COUNT(*) FROM shops;" | Out-Host
} finally {
    Pop-Location
}

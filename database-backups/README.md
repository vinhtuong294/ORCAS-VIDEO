# Encrypted database backups

Files in this directory are encrypted production backups. Raw database dumps
and encryption keys must never be committed.

The encryption format is AES-256-GCM with an authenticated `ORCASDB1` header.
The key is stored separately under the local `.runtime` directory.

Decrypt a backup:

```powershell
python tools/database_backup_crypto.py decrypt `
  --input database-backups/<backup>.aes256 `
  --output backups/<backup>.dump `
  --key-file .runtime/<backup>.key
```

Validate the resulting PostgreSQL custom-format dump with `pg_restore --list`
before restoring it.

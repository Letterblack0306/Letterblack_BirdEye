# Backup Method Comparison — sqlite-wal-safe-operations

## Method Comparison Table

| Method | Min SQLite Version | Concurrency Behavior | Rowid/Format Fidelity | Known Failure Modes | Best Use in Letterblack |
|--------|-------------------|---------------------|----------------------|---------------------|------------------------|
| Raw file copy (cp / robocopy) | N/A | Unsafe while open | Corrupts mid-write or loses -wal commits | Silent corruption (database disk image is malformed); never use across SSHFS (O:) | Only after every writer/reader verified stopped and .db + -wal moved together |
| .backup / Online Backup API | Standard | Copies pages in batches; restarts if another writer commits mid-copy | Byte-faithful (preserves implicit rowids and journal mode) | Can take a long time, fail to finish, or hit lock timeouts on busy, continuously written DBs | Routine low-write backups where exact rowid preservation is required; always pass .timeout 10000 |
| VACUUM INTO 'path' | 3.27.0+ | Single consistent read snapshot; does not restart on concurrent writes | Rebuilds compacted single file; may reassign implicit rowids on tables without INTEGER PRIMARY KEY | Fails if target file already exists; higher CPU/I/O cost; unsafe if callers store implicit rowids | Primary hot snapshot for active, large DBs (workspace.db, eye_workspace_data_01.db) once schema confirms explicit primary keys |
| sqlite3_rsync | 3.47.0+ (Oct 21, 2024) | Live SSH delta protocol | Consistent replica | Requires SQLite 3.47.0 or later | Candidate experimental transport for Oracle <-> Windows replicas |

## Known Failure Case (LET-60, Oct 25, 2026)

Online sqlite3 backup of live WAL-mode workspace.db (247,865,344 bytes) failed mid-run under active write pressure with "database is locked", leaving:
- An incomplete 159,383,552-byte artifact
- A 1,024-byte rollback journal marked INVALID_DO_NOT_RESTORE

## Restore Safety Checklist

- [ ] Stop all writers before restoring
- [ ] Remove or move aside existing -wal and -shm files
- [ ] Place restored .db in target location
- [ ] Run PRAGMA integrity_check; must return ok
- [ ] Run PRAGMA foreign_key_check; if schema migrations apply
- [ ] Restart readers/writers

## Rowid Audit

Before choosing VACUUM INTO, check whether any table relies on implicit rowids (no INTEGER PRIMARY KEY). If yes, prefer .backup because VACUUM INTO may reassign implicit rowids.

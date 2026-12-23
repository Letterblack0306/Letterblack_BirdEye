---
name: sqlite-wal-safe-operations
description: SQLite WAL-mode backup, snapshot, and migration for BirdEye state databases. Uses the online .backup API, VACUUM INTO hot snapshot, and safe restore with -wal/-shm clearing. Never raw-file-copy a live database; never mount writable SQLite across SSHFS.
license: MIT
metadata:
  compatibility: 'sqlite3 3.27+, sqlite3 3.47+'
  source: "Official sqlite.org, LET-60 Oct 25 lock failure, practitioner reports"
  observed_date: "2026-12-20"
  maturity: "READY_TO_AUTHOR"
  tier: "2"
---

# sqlite-wal-safe-operations

## Trigger
Use when you need to back up, snapshot, or restore a live BirdEye SQLite database in WAL mode (workspace.db, eye_workspace_data_01.db, memory.db, derived.db), or when recovering from a divergent or corrupt live database.

## Scope
WAL-mode SQLite databases on the BirdEye Oracle host and Windows workstations. Covers online backup, hot snapshots, restore, integrity validation, and explicit prohibitions.

## Output
A verified, integrity-checked SQLite snapshot or restored database, plus a receipt record.

## Procedure

1. Verify the installed SQLite version: sqlite3 --version. Record the version in the receipt.
2. Inspect the target database before any operation:
   - PRAGMA journal_mode; must return wal.
   - PRAGMA integrity_check; must return ok.
   - List active writers/readers if possible; prefer a quiesced window for .backup.
3. Choose the backup method based on database state:

   | Method | SQLite Version | When to Use |
   |--------|---------------|-------------|
   | .backup | Any | Routine low-write backups where exact rowid preservation is required. Pass .timeout 10000. |
   | VACUUM INTO 'path' | 3.27.0+ | Primary hot snapshot for active, large DBs. Fails if target file already exists. Rebuilds compacted single file; may reassign implicit rowids. |
   | sqlite3_rsync | 3.47.0+ (Oct 21, 2024) | Experimental transport for Oracle <-> Windows replicas. Live SSH delta protocol. |

4. Before choosing, run an explicit rowid audit: check whether any table relies on implicit rowids (no INTEGER PRIMARY KEY). If yes, prefer .backup over VACUUM INTO because VACUUM INTO may reassign implicit rowids.
5. Execute the chosen command.
6. Immediately validate every snapshot: PRAGMA integrity_check; and, where schema migrations apply, PRAGMA foreign_key_check;. Mark usable only if both pass.
7. Preserve failed snapshots out-of-band with an explicit INVALID_DO_NOT_RESTORE marker. Never overwrite or silently retry over the destination.

## Restore Procedure

1. Stop all writers before restoring.
2. Remove or move aside existing -wal and -shm files beside the target .db. Leaving a stale -wal file causes SQLite to replay old frames, silently reverting or corrupting the restore.
3. Place the restored .db in the target location.
4. Restart readers/writers and re-run PRAGMA integrity_check;.

## Prohibitions (Hard Boundaries)

- Never invoke raw file copy (cp, robocopy, xcopy) on a live database. It corrupts mid-write or loses -wal commits.
- Never mount a shared writable SQLite database across SSHFS (O:).
- Never use VACUUM INTO if the target file already exists.
- Never restore without clearing stale -wal/-shm files first.

## Failure Recovery

- If .backup fails mid-run with "database is locked" under active write pressure: do not treat the incomplete artifact as usable. Preserve it with INVALID_DO_NOT_RESTORE, then retry during a quiesced window with .timeout 10000.
- If VACUUM INTO fails because the target exists: choose a unique timestamped path and retry.

## References
- references/backup-method-comparison.md — detailed method comparison table and known failure modes.

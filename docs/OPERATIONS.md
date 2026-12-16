# Operations

Operator runbook for one Weft installation: runtime model, credentials, diagnostics, backup/restore, recovery and schema revisions. Approved product behavior lives in [PRODUCT_CONTRACT.md](PRODUCT_CONTRACT.md); external provider quirks live in [Plaid domain notes](domain/plaid.md) and [OpenAI domain notes](domain/openai.md).

## Runtime model

Run **one backend process** per database. Page-session Undo/Redo, write admission, scheduled jobs and diagnostic memory are process-local; multiple workers are not supported. Each backend holds an exclusive `fcntl` lock on `<database>.lock` for its lifetime, so a second backend refuses to start. Restarts preserve saved data and local-save confirmations but end temporary Undo history.

- **Local-save confirmations:** Local writes record a bounded confirmation row (age and count limits in [commands.py](../backend/app/services/commands.py)) in the same SQLite transaction so a tab can inspect an uncertain save after reload/restart. Recovery requires fresh authoritative reads; if evidence is still missing, the operator can acknowledge **I checked the result—continue**. Never replay rejected writes automatically.
- **Regex evaluator subprocess:** The backend lazily starts one isolated stdlib-only subprocess (`env={}`) over POSIX signals/pipes (macOS and Linux only) to bound payee-rule regex evaluation. It has no database, history, schedules or provider credentials.
- **Scheduled jobs:** Due scheduled transactions enter at startup and before each 6-hour background sync (even with no bank connected) using per-definition savepoints, then run matching at the root.
- **Config reload:** Environment variables require a restart. Plaid credentials and login password settings apply without restart. Always pass absolute paths for `WEFT_DB_PATH`, `WEFT_LOG_DIR`, and stopped-app CLI tools.

## Local security and credentials

Weft supports one local user on the same computer; LAN exposure, public hosting and reverse proxies are outside scope. Requests must target `localhost`, `127.0.0.1`, or `[::1]` (forwarded headers are ignored), and login/unsafe API writes require a matching same-origin `Origin` header.

- **Optional login password:** New installations start password-free (other local users/processes on the same computer can open Weft, export data and change settings). Enable/change/remove in **System settings → Security** (12–4096 chars). State lives in owner-only `<database-stem>.auth.json` (salted scrypt hash + session revision); `WEFT_PASSWORD` and `WEFT_DEV_PASSWORD` are not read. Missing/unreadable auth state on an existing database fails closed. Financial backups exclude this file, and restore preserves destination password settings.
- **Mandatory installation key (`WEFT_SECRET`):** Must be 64 lowercase hex characters; startup and restore refuse invalid keys without modifying saved data. Replacing a key without re-encrypting makes bank tokens, Plaid settings and OpenAI state unreadable. Password changes never rotate this key.
  - Installed runtime: `installation.key` in the [data folder](../README.md#install-and-run) (generated on first Start when neither key nor DB exists; never rewritten; back it up privately and separately from financial backups).
  - Development: `WEFT_DEV_SECRET` in `.env` (`chmod 600 .env`). Generate once with `python3 -c 'import secrets; print(secrets.token_hex(32))'`.

### Private installation files

Keep databases, credentials, backups, recovery keys, diagnostic exports and browser sign-in state in the runtime data folder, `data/`, or outside the checkout. `.gitignore` covers common filenames (`*.db`, `*.sqlite`, `*.plaid.enc*`, `*.openai.enc*`, `*.backup.json*`, `*.age`, `.env`); custom filenames must stay outside the checkout. Never commit credentials, databases or real financial data.

### Local password recovery

Stop Weft first. The reset command requires the existing database's absolute path (not `WEFT_SECRET`), prompts privately, backs up any existing auth file to owner-only `*.auth.json.before-reset-*`, and rotates the session revision without touching financial data or provider credentials. Add `--remove` only to explicitly disable password protection.

Set `DATA` to `"$HOME/Library/Application Support/Weft"` (macOS) or `"${XDG_DATA_HOME:-$HOME/.local/share}/weft"` (Linux):

```bash
./weft stop
(cd backend && uv run --frozen python -m app.auth --database "$DATA/weft.db")
./weft start
```

For development, use `DATA="$PWD/data"`, `./weft dev stop`, `--database "$DATA/dev.db"`, and `./weft dev start`. Keep the recovery copy until the new login succeeds. Password recovery does not recover a lost installation encryption key or a lost backup recovery key.

## Diagnostics

After a failure, open **System settings → Diagnostics → Download diagnostics** before reloading (browser events disappear on reload; a render failure also offers a browser-only download). Reports are never uploaded automatically and omit credentials, cookies, tokens, payloads, query strings, financial amounts, and account/payee/institution names—keep them private anyway because they contain operational IDs and timestamps.

### Storage and retention

Server events write JSON lines to stderr and rotating owner-only files (`logs/weft.db/events.jsonl` in the installed data folder; `data/logs/dev.db/events.jsonl` in dev; override with `WEFT_LOG_DIR`, one process per directory):

| Record | Limit |
| --- | --- |
| Server files | Active file + 3 rotated files, 5 MiB each (up to 20 MiB total). |
| Server report | Up to 1,500 ordinary events and 500 warning/error events (files + memory). |
| Browser page | Up to 150 ordinary events and 50 warning/error events. |

Requests ≥ 1s count as warnings. If file logging fails, `diagnostics.storage_unavailable` emits to stderr and logging falls back to memory without rejecting saves.

### Correlating a failure

| Field | Meaning |
| --- | --- |
| `diagnostic_id` | Request UUID (`X-Diagnostic-ID` header). |
| `ledger_request_id` | Page-session save and recorded-outcome inspection UUID. |
| `job_run_id` | One background job invocation. |
| `item_id` | Local numeric Plaid Item ID. |
| `attempt_id` | Staged account-conversion UUID. |
| `plaid_request_id` | Provider request reference when supplied. |
| `plaid_error_code`, `plaid_error_type` | Allowlisted provider error classifications. |

Matching and lifecycle passes also emit `lifecycle.decision`, `lifecycle.blocked_summary` (suppressed via a 1,000-entry process-local LRU cache; up to 800 transition events and 200 blocked groups per root transaction), and `lifecycle.omitted` after outer commit only.

## Backups and restore

**System settings → Backup & restore** creates a whole-file encrypted `.age` package (limit: 256 MiB encrypted/decrypted; up to ~1 GiB RAM near the limit). See [backup restore](contract/system.md#backup-restore) for inclusion/exclusion, recovery-key setup, custody admission, and post-restore pause rules.

- **Key and state files:** Weft stores only the public recipient and post-restore bank pause in owner-only `<database-stem>.backup.json`, and tracks replacement via `<database>.generation`. Never delete `.backup.json` to clear a pause or replace `.generation` manually.
- **Verify off-machine backups:** Select the `.age` package under Restore, enter its recovery key, confirm the preview accounts/Working balances/dates, then **Cancel** without confirming replacement. Keep one verified current package off this machine and its recovery key separately. Keep old keys and existing raw recovery copies until the replacement package passes a recovery rehearsal.
- **Release backups:** `./weft release publish` backs up Dev to `data/backups/weft-dev-v<version>-<time>-<key id>.age`; `./weft release update` stops Prod, backs it up to `backups/weft-prod-v<version>-<time>-<key id>.age` in the installed data folder, installs the release, and rolls back on failure. Each folder keeps release backups from the two newest versions only and never deletes other files. Release packages are unverified until previewed under Restore. A package restores with any checkout whose schema matches it; after a schema change, restore an older package with the matching older release into an empty data folder.

### Emergency restore

Stop every Weft process first. Supply the destination's installation key as `WEFT_SECRET` and the destination's absolute DB path as `WEFT_DB_PATH`. For a brand-new installed runtime, run `./weft start` once (creates `installation.key` and an empty DB), then `./weft stop`. The CLI prompts privately for the recovery key (never put it in args or env). Incompatible/damaged files are refused without modification; preserve damaged data and its sidecars and recover into a new empty destination instead.

From `backend/` (with `DATA` set as in [local password recovery](#local-password-recovery)):

```bash
# Installed runtime
WEFT_SECRET="$(cat "$DATA/installation.key")" WEFT_DB_PATH="$DATA/weft.db" \
  uv run --frozen python -m app.restore_backup /absolute/path/to/backup.age

# Development (set WEFT_SECRET to the WEFT_DEV_SECRET value from .env)
WEFT_DB_PATH=/absolute/path/to/weft/data/dev.db \
  uv run --frozen python -m app.restore_backup /absolute/path/to/backup.age
```

Both UI and CLI restore share [database_backup.py](../backend/app/services/database_backup.py): they keep a private pre-restore safety copy, persist the bank-sync pause before rotating `.generation` and swapping SQLite, and recover from the safety copy if replacement fails. A failed fallback stops normal admission and requires operator recovery (keep the safety copy with the installation secret). SQLite sidecars (`-journal`, `-wal`, `-shm`) block stopped-app replacement—follow [SQLite recovery](#sqlite-recovery).

### SQLite recovery

If startup reports unreadable DB with `-journal`, `-wal`, or `-shm` sidecars present:

1. Stop every Weft process.
2. Copy the database, `.generation`, and all matching sidecars together (keeping original filenames and `WEFT_SECRET`) into a private backup folder.
3. Make a second working copy of all those files in a separate folder, open it read-write with `sqlite3` to let SQLite replay its journal/WAL, and check integrity, foreign keys, and current schema before deciding whether to restore. If recovery fails, retain both copies for investigation.
4. Never delete a sidecar to force startup, replace only the main DB file, or overwrite with an older backup before attempting recovery of the latest data.

## Schema revisions

Only **schema revision 38** ([schema.sql](../backend/app/schema.sql)) is supported. There is no automatic migration or historical-format support; startup and restore share [schema_admission.py](../backend/app/schema_admission.py) (revision, schema objects, integrity, foreign keys, payee-rule amount directions, icon-library rules) and refuse mismatches without modifying saved data.

- A future schema change requires an explicitly reviewed one-time preserving upgrade procedure validated on isolated data before touching the live database, followed by a verified current-format backup before acceptance. See [data protection](contract/system.md#data-protection-and-schema-upgrades).
- [category_seeds.sql](../backend/app/category_seeds.sql) seeds 17 ordinary categories and 65 subcategories on fresh databases only and never modifies or reseeds an existing installation.

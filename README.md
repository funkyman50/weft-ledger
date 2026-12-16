# Weft Ledger

Weft is a self-hosted, single-user account register for local and Plaid-backed history. It supports transaction review, matching, pending resolution, editing, filtering, sorting, categories, payees, rules, scheduled transactions, whole-transaction account transfers, loan bank-difference resolution, and CSV/ZIP export. Forecasting, budgeting, and loan planning are outside scope.

This pre-alpha is for a browser on the same computer as the service. Only the current database format is supported; there is no automatic schema-upgrade path. Keep a verified encrypted backup and its recovery key separately before updating. This project makes no v1.0 stability or public-internet deployment promise.

## License

Original Weft code and the project artwork listed below are licensed under [PolyForm Noncommercial 1.0.0](LICENSE), to the extent rights are held, with [the required copyright notice](NOTICE) for Daniel Piechowski. This is a source-available project. The license permits personal and other noncommercial use, modification and sharing; commercial use needs separate permission unless the license expressly permits it, including its listed organization exceptions.

Third-party software, fonts and artwork retain their own terms. [Third-party notices](THIRD_PARTY_NOTICES.md) maps the notices generated with each frontend build and retained in source installations. The notice guide describes additional checks before distributing prebuilt binaries. The project license grants no trademark rights. No additional internal-business license or custom exception is included.

### Project artwork

[Wally, the Weft moth](frontend/artwork/wally.svg), was drawn as a vector from a concept supplied by Daniel Piechowski. It uses app blue `#245edb`. The app uses square PNG exports at [512 px](frontend/public/icon.png), [32 px](frontend/public/favicon.png) and [180 px](frontend/public/apple-touch-icon.png).

These images were created for the project with OpenAI image tools under Daniel Piechowski's direction:

- All Accounts icon: [all-accounts-piggy.png](frontend/public/all-accounts-piggy.png).
- Setup illustrations: [Starting Balance](frontend/src/features/accounts/assets/initialization/v2-01-starting-balance.png), [Already included](frontend/src/features/accounts/assets/initialization/v2-02-already-included.png), [Suggested selections](frontend/src/features/accounts/assets/initialization/v2-03-suggested-selections.png) and [Manually cleared](frontend/src/features/accounts/assets/initialization/v2-04-manually-cleared.png).

The published files omit embedded generation metadata; this list records their origin. AI generation does not establish exclusive copyright. User-imported account images retain their owners' rights and are outside this project-artwork list.

## Documentation

| Document | Read it for |
| --- | --- |
| [Product contract](docs/PRODUCT_CONTRACT.md) | Approved product behavior, UX rules, conditions and explicit exclusions. |
| [Operations](docs/OPERATIONS.md) | Running one installation: runtime model, credentials, diagnostics, backup/restore and schema revisions. |
| [Plaid domain notes](docs/domain/plaid.md) | Observed Plaid API behavior, Trial limits, refresh lag and pending-replacement quirks. |
| [OpenAI domain notes](docs/domain/openai.md) | Observed Sign in with ChatGPT loopback OAuth, capability states and error-isolation quirks. |
| [Future features and concepts](docs/FUTURE_FEATURES_AND_CONCEPTS.md) | Known defect leads, acceptance gaps, pending decisions and optional ideas. |
| [Reports and feedback](CONTRIBUTING.md) | Bug reports, ideas, privacy and support expectations. Pull requests are not accepted yet. |
| [Security policy](SECURITY.md) | Supported versions and private vulnerability reporting. |

The contract states intended behavior; source files define the implementation. Saved data is protected, including development data. See [data protection](docs/contract/system.md#data-protection-and-schema-upgrades).

## Accounts, icons and AI setup

For full register, account, category, payee, schedule, loan and transfer behavior, start from the [Product contract index](docs/PRODUCT_CONTRACT.md).

- **Imported account icons:** Account images imported in Account settings stay private in the database and encrypted backups (normalized to 128px PNGs); Weft ships no institution artwork, and importing an image does not grant redistribution rights. There is no library count ceiling, but a sufficiently large database can exceed the 256 MB backup-package limit and prevent backup creation.
- **OpenAI connection:** Optional **System settings → AI** uses locally hosted Sign in with ChatGPT (`Disable all AI` starts enabled; no feature sends ledger data). State lives in `<database-stem>.openai.enc`, excluded from financial backups. See [AI settings](docs/contract/system.md#ai-settings-and-openai-connection) and [OpenAI domain notes](docs/domain/openai.md).

## Plaid setup

Every installation uses its own Plaid developer account; `PLAID_*` environment variables are not read. Open **System settings → Plaid**, obtain Transactions access in the Plaid Dashboard, enter your Client ID and environment-specific Secret, save, and press **Check credentials**.

- New installations default to **Real banks (Production)** (US banks, USD accounts); **Advanced → Environment** offers Sandbox for an isolated test installation.
- Eligible new US/Canada developers can apply for [Plaid Trial](https://support.plaid.com/hc/en-us/articles/39994173227159-What-is-the-Plaid-Trial-plan). Free Weft does not guarantee Trial eligibility, bank access or free service. Trial counts total connection creations (deletions do not replenish the cap), so reuse or repair an existing Item before creating another.
- Encrypted credentials live beside the database in `<database filename>.plaid.enc`, encrypted with `WEFT_SECRET` and excluded from financial backups. Existing bank custody locks Plaid account identity and environment until feeds and staged connections are resolved. See [Plaid settings](docs/contract/system.md#plaid-settings) and [Plaid domain notes](docs/domain/plaid.md).

## Install and run

Weft runs natively on macOS and Linux as one local backend process serving the app and API. Windows is not supported yet. Install these prerequisites first:

- **macOS:** Python 3, `uv`, Node.js 22+ and npm (for example via Homebrew).
- **Linux:** Python 3, `uv`, Node.js 22+, npm, `lsof`, and a `systemd --user` session.

The launcher runs on system Python 3; `uv` downloads Python 3.12+ for the backend if needed. From a checkout, install frontend dependencies once and start the menu:

```bash
(cd frontend && npm ci)
./weft
```

Choose **Start**, then **Open browser** (Google Chrome on macOS, default browser on Linux). Start installs Python packages, builds the frontend and starts Weft at [localhost:9099](http://localhost:9099). Re-run `npm ci` after updating a checkout. Direct commands:

```bash
./weft start
./weft open
./weft status
./weft logs
./weft restart
./weft stop
```

Weft runs as a per-user background service (`launchd` on macOS, transient `systemd --user` unit on Linux; it does not start at login). Override the port with `PORT=9100 ./weft start`; Restart preserves the running port. Data lives outside the checkout:

| System | Data folder |
| --- | --- |
| macOS | `~/Library/Application Support/Weft` |
| Linux | `$XDG_DATA_HOME/weft`, normally `~/.local/share/weft` |

The folder holds `weft.db`, `installation.key`, credential and password files, diagnostics and launcher logs. The first Start of a new installation generates `installation.key` and asks you to back it up separately from financial backups: the key decrypts saved bank and AI connections, and Weft cannot recover it. If a database exists without its key, Start refuses without modifying anything. Only one backend can hold a database lock at a time, and occupied ports block Start. See [local security and credentials](docs/OPERATIONS.md#local-security-and-credentials).

## Development

`./weft dev` controls hot-reload development servers (`start`, `open`, `status`, `logs`, `restart`, `stop`) bound to `127.0.0.1`: Vite on `PORT` (default `9199`) and FastAPI on `WEFT_BACKEND_PORT` (default `8000`), running side by side with the installed runtime on `9099`.

Development data lives in `data/dev.db` and is protected saved data. If `.env` does not exist, copy `.env.example` and set `WEFT_DEV_SECRET` there (see [local security and credentials](docs/OPERATIONS.md#local-security-and-credentials)). Preserve an existing key when it holds encrypted connections. Do not launch `scripts/dev-local.sh` alongside `./weft dev`.

Development servers are read-only toward Plaid (`WEFT_PLAID_READ_ONLY=1`), so a development copy can share an installed runtime's Plaid Items without mutating them: manual **Sync Plaid** and **Refresh** work (no 6-hour background bank sync), while new bank sign-in, repair and remote Item removal are refused.

## Verification

From the repository root, run the applicable source checks:

```bash
(cd backend && uv run --frozen python -m compileall -q app)
uvx ruff==0.16.4 check backend/app backend/tests scripts/ weft
uv run --directory backend --frozen --with mypy==2.4.1 mypy --config-file ../mypy.ini app
python3 scripts/check_invariants.py
(cd frontend && npm run lint && npm run build)
```

`scripts/check.sh` runs everything CI runs: all checks above, all backend defect tests, and a live smoke test on disposable SQLite data. It runs `npm ci`, which clears Vite's dev cache; restart `./weft dev` afterwards if it was running.

Backend regression tests (each uses disposable data):

```bash
(cd backend && uv run --frozen python -m unittest discover -s tests)
```

Start and open the app with `./weft dev` and inspect affected user flows deliberately. New automated tests require a reproduced defect and a durable observable boundary.

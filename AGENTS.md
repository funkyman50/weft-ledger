# Weft project guidance

Weft is a pre-1.0 personal account register. [CONTRIBUTING.md](CONTRIBUTING.md) owns contribution policy (pull requests are not accepted yet). [PRODUCT_CONTRACT.md](docs/PRODUCT_CONTRACT.md) and `docs/contract/` own approved product requirements; the maintainer's explicit current direction controls product decisions. External provider quirks live in [docs/domain/](docs/domain/plaid.md) ([Plaid](docs/domain/plaid.md), [OpenAI](docs/domain/openai.md)). Future ideas and existing or old routes do not expand scope.

## Read and work within the boundary

Read this file and the contract's opening scope, index, terms, and exclusions, then the full affected contract sections and their dependencies (register changes affect history, matching, and transfers; connection changes affect initialization, pending lifecycle, and custody). See [README.md](README.md#documentation) for the doc map and setup.

If code and contract disagree, state the mismatch. A defect fix restores approved behavior; an approved product change updates the contract before implementation. Do not rewrite requirements to justify accidental behavior.

Maintain one current runtime, schema, API, and caller set. Do not add speculative dual readers/writers, aliases, deprecated routes/parameters, old payload parsers, or historical migration support. Obsolete runtime code can be removed without backward compatibility.

Beyond the approved deterministic Scheduled projected balance, do not restore forecasting, budgeting, amortization, loan planning, split transfers, automatic counterpart creation beyond approved scheduled transfers, synchronized twin editing, generic DB-shaped transaction writes, or compatibility routes without a new product decision. `loan` remains an account-type label; Loan details and Resolve difference follow the loan contract.

Preserve unrelated working-tree changes. Make surgical changes and keep APIs intent-shaped. Render client permissions from `LedgerRow.allowed_actions` and `editable_fields`; the backend ledger owns policy.

Use the supported [single-process runtime](docs/OPERATIONS.md#runtime-model). Do not add workers that split page history, recorded outcomes, or scheduled jobs across processes. The regex evaluator subprocess ([rule_regex.py](backend/app/services/rule_regex.py)) is a bounded stdlib-only computation helper with `env={}` and no DB, history, jobs, or credentials.

## Saved data

The [data-protection contract](docs/contract/system.md#data-protection-and-schema-upgrades) governs saved data:

- A schema mismatch never authorizes deletion; startup and restore refuse incompatible schemas without replacing saved data.
- A schema change must state its preserving upgrade procedure for existing installations before execution.
- A destructive reset requires explicit approval of data lost/retained plus a recovery copy.
- Only explicitly designated isolated test data is disposable. Never experiment on a real database; use synthetic data.
- Historical schema migrations, legacy-data conversion, and older-backup recovery are outside scope.
- Never commit databases, backups, recovery keys, `.env` files, logs, or real financial data.

## Code ownership

- `frontend/src/App.tsx` and `frontend/src/api/` own auth, query boundary, ordered page-session writes, and recovery reads.
- `frontend/src/features/<area>/` owns accounts, categories, payees, ledger, plaid, and settings UI.
- `frontend/src/components/` and `frontend/src/lib/` own shared controls and pure helpers; `frontend/src/blueprint.css` owns design tokens.
- `backend/app/services/` owns domain policy (one owner per workflow); `backend/app/routers/` translates HTTP commands without recreating domain policy.
- `backend/app/db.py`, `schema.sql`, `schema_admission.py`, and `models.py` own the current schema and startup admission.

Cross-owner invariants (partially enforced in [scripts/check_invariants.py](scripts/check_invariants.py)):

- `backend/app/services/ledger_projection.py` is the sole read-only ledger projection and action-policy owner. Never add a second one or import domain command owners into it.
- Ledger commands pass through the ordered client transport (`frontend/src/api/client.ts`) and backend command boundary (`backend/app/services/commands.py`). Unknown sent-write outcomes block later writes until prescribed inspection and fresh reads succeed. Provider sync and staged conversion keep their separate provider boundaries.
- **Register read boundaries:** Register reads filter transaction facts before projecting returned rows, sharing field ownership and one read-local time across filters, visibility, balances, and permissions. Page and full-selection tokens share provider-payload loading; selection builds tokens with each row and its existing category snapshot. Full selection still returns every match. Balance reads use reduced facts and the same visibility resolver while preserving loaded session attributes without reloading expired ones. Preserve complete-history inputs for counts and running balances. Page, selection, account-list, payee-assignment-count, schedule, and detailed conversion-review GETs hold a database read snapshot (`read_snapshot`) until their response dicts finish, then release it; final sync review counting holds its own read snapshot before the sync-state save. These read boundaries do not own command writes.
- Bump `LIFECYCLE_RULE_VERSION` in `backend/app/diagnostics.py` when automatic matching or lifecycle policy changes.
- Reuse shared owners for buttons (`Button`), dialogs (`Modal`, `DialogHeader`), menus (`ActionMenu`), pickers (`FilterSelect`), and search before adding surface-specific variants.

## Documentation

Before completion, update the permanent doc whose facts changed and put unresolved findings in [FUTURE_FEATURES_AND_CONCEPTS.md](docs/FUTURE_FEATURES_AND_CONCEPTS.md). Do not create historical audit or plan archives. Never put real financial data, credentials, or personal details in documentation.

## Writing style

Use simplified technical English: lead with the purpose or answer, put conditions before rules (`must` for requirements, `can` for capability), use one term per concept, keep verified facts distinct from proposals, avoid unsupported claims ("safe", "complete", "guaranteed"), and give each explanation one home (link instead of copying).

## Verification and automated tests

Default: no new automated tests. Add one only for a reproduced defect (fails before fix, passes after, protects a durable observable boundary, justifies maintenance). Never add tests for features, refactors, coverage targets, or hypothetical failures.

Run applicable checks from the repo root ([README.md](README.md#verification) lists all commands and tests):

```bash
(cd backend && uv run --frozen python -m compileall -q app)
uvx ruff==0.16.4 check backend/app backend/tests scripts/ weft
uv run --directory backend --frozen --with mypy==2.4.1 mypy --config-file ../mypy.ini app
python3 scripts/check_invariants.py
(cd frontend && npm run lint && npm run build)
```

Every new persistent write route must enter its command or provider boundary, state its history/outcome policy, and pass a persisted-after-success check on disposable data. Schema changes must verify preserving upgrades and refusal-without-mutation on synthetic data.

## Comments and docstrings

Default: none. Add a comment only for a fact code cannot encode (an invariant, rejected alternative likely to recur, hazard, intentional omission, copied algorithm source, or external workaround). One sentence by default, at most three. Never narrate code, add section banners, record history in source, leave commented-out code, or add unlinked TODO/FIXME.

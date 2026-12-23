# Plaid domain notes

Observed Plaid API and bank-aggregator behavior that source code alone cannot explain. Product rules live in [system.md](../contract/system.md#plaid-settings) and [account-workflows.md](../contract/account-workflows.md#plaid-account-workflow).

## Plan and Trial limits

- **Trial connection cap counts total creations, not active Items.** Deleting an Item does not replenish the allowance. An unsuccessful Link flow can still consume a slot after public-token exchange. Never infer remaining allowance from local Item counts.
- **Reuse or repair before creating a new Item.** One Item can supply several accounts; repairing an Item refreshes consent for every account mapped to it.
- **Scope:** Weft requests US institutions and USD accounts. Free Weft does not guarantee Plaid Trial eligibility, bank coverage, or Transactions access.

## Item health and `/transactions/refresh`

- **`/item/get` exposes only the latest success and latest failure timestamps** (`status.transactions.last_successful_update` and `last_failed_update`). Earlier background failures are not retrievable through the API.
- **Silent staleness before failure flagging:** Plaid can return empty deltas (`0 added / 0 modified / 0 removed`) with no sync error even after a bank stops updating. A stale connection may not report `ITEM_LOGIN_REQUIRED` until a refresh or later sync surfaces it.
- **`last_failed_update` ambiguity (unverified):** Whether a failed `/transactions/refresh` updates `last_failed_update`—or whether a transient failure can leave `last_failed_update` newer than `last_successful_update` on an otherwise healthy Item—is unverified.
- **`/transactions/refresh` on Trial:** Observed accepting `/transactions/refresh` (can count toward plan usage) with ~5s bank-to-Plaid lag; immediate follow-up syncs can return zero new rows, so Refresh schedules delayed follow-up syncs (+2 and +6 minutes). An immediate post-repair check sync can also return zero rows (delayed post-repair follow-ups remain an unapproved item in [FUTURE_FEATURES_AND_CONCEPTS.md](../FUTURE_FEATURES_AND_CONCEPTS.md#ledger-and-management)).
- **Entitlement vs. Item support error codes (unverified against real refusal):** Weft distinguishes plan-level refusal (`INVALID_PRODUCT`, `UNAUTHORIZED_ROUTE_ACCESS`) from Item-level lack of support (`PRODUCTS_NOT_SUPPORTED`, `PRODUCT_NOT_ENABLED`) and temporary `PRODUCT_NOT_READY`, but the exact unentitled-plan refusal codes remain untested against a live Plaid refusal.

## `/transactions/sync` pagination and loan accounts

- **Page size and cursor safety:** Request up to 500 records per page and reject a repeated cursor before applying a batch so pagination cannot loop forever. Healthy backlogs may take multiple pages without an arbitrary overall wall-clock limit.
- **Empty cursor with `HISTORICAL_UPDATE_COMPLETE`:** Plaid's Transactions API describes an empty cursor as unavailable transaction data (observed on a linked student-loan account that returned balances without transaction rows; confirm after the next payment before inferring a permanent feed limitation). Do not fabricate bank transactions or auto-clear linked manual rows when a feed supplies balances only.
- **Loan balance semantics:** For student loans, Plaid's `/accounts/get` current balance generally reflects remaining principal, whereas a full payment from checking may include interest; do not infer principal from the whole payment.

## Pending-to-posted churn and identity traps

- **Pending replacement without `pending_transaction_id`:** A bank can remove a pending transaction and later emit a posted transaction—or emit both an active pending and active posted row simultaneously—with no authoritative predecessor link.
- **Misattributed `pending_transaction_id`:** A bank or Plaid feed (observed on Citi) can emit a posted transaction whose `pending_transaction_id` points to an unrelated pending transaction with a different merchant and amount (for example, linking a posted Best Buy purchase to a pending Apple order, or a credit-card payment to a pending Amazon refund). Treat `pending_transaction_id` as high-signal rather than absolute when both signed amount and merchant/name text contradict.
- **Duplicate pending identities:** A single real purchase can produce one removed pending ID and one new active pending ID with matching account, amount, and date. Visual similarity alone cannot distinguish a replaced authorization from a cancelled authorization followed by a genuine charge; never auto-merge two active pending rows.
- **Same-amount multi-merchant competition:** Multiple distinct merchants can produce same-day, same-amount pending/posted pairs without predecessor links, where raw bank descriptions change between pending and posted while `merchant_name` agrees. Keep same-merchant ambiguity manual and preserve authoritative `pending_transaction_id` precedence.
- **Late predecessor-link hazard:** Deleting an earlier pending identity or eagerly rewriting it strands user metadata when a later posting arrives naming the original `pending_transaction_id`.

## Transport, TLS, and shared-Item safety

- **TLS and timeouts:** Plaid uses the `certifi` CA bundle and explicit SDK transport timeouts without automatic retries. Transport timeouts do not guarantee hard cancellation of DNS resolution or a response that continuously streams bytes.
- **Timed-out public-token exchange:** Treat as an unknown provider outcome; an Item may already exist at Plaid, so direct the operator to check Plaid before linking again.
- **Shared-Item read-only mode:** When a development copy shares an installed runtime's Plaid Items, it reads accounts, syncs transactions, and allows `/transactions/refresh` (which changes no Item custody), while refusing Link token creation, public-token exchange, and `/item/remove`.

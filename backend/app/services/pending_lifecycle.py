import hashlib
import json
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Account, Payee, PlaidAccountLink, Transaction, TransactionMatch
from app.schemas import Target
from app.services import payee_identity, ledger_projection, payees, transfer_links
from app.services import transaction_allocations as allocations
from app.services import transaction_matching as matching

PENDING_ROW_FIELDS = (
    "id", "account_id", "date", "description", "amount_cents",
    "status", "manually_cleared", "approved", "source", "plaid_txn_id",
    "plaid_raw", "feed_replacement_id", "plaid_removed_at", "pending_resolved", "pending_replacement_id", "payee_id", "transfer_account_id", "transfer_payee_confirmed",
    "category_id", "category_assigned", "memo", "flag", "transfer_partner_id",
)
PENDING_TRANSFER_FIELDS = (
    "id", "account_id", "transfer_account_id", "category_id", "category_assigned", "amount_cents",
    "manually_cleared", "transfer_partner_id",
)
PENDING_OWNER_FIELDS = (
    "id", "account_id", "date", "description", "payee_id", "transfer_account_id", "transfer_payee_confirmed",
    "category_id", "category_assigned", "memo", "amount_cents", "status",
    "manually_cleared", "approved", "flag", "transfer_partner_id",
)


def _pair(db: Session, pending_id: int, cleared_id: int | None = None):
    pending = db.get(Transaction, pending_id)
    if pending is None:
        raise AppError("transaction_not_found", "Transaction not found", 404)
    if (
        pending.source != "plaid"
        or pending.feed_replacement_id is not None
        or not ledger_projection.missing_or_hidden_pending(pending)
    ):
        raise AppError(
            "pending_lifecycle_not_available",
            "This transaction is not a missing pending Plaid row",
            422,
        )
    if cleared_id is None:
        return pending, None
    cleared = db.get(Transaction, cleared_id)
    if cleared is None:
        raise AppError("transaction_not_found", "Transaction not found", 404)
    if (
        cleared.id == pending.id
        or cleared.feed_replacement_id is not None
        or cleared.source != "plaid"
        or cleared.account_id != pending.account_id
        or cleared.status not in ("cleared", "reconciled")
        or not ledger_projection.plaid_visible(cleared)
    ):
        raise AppError(
            "pending_lifecycle_invalid_pair",
            "Choose a visible cleared or reconciled Plaid transaction in this account",
            422,
        )
    return pending, cleared


def _recommend(db: Session, pending: Transaction) -> tuple[Transaction | None, str]:
    from app.services import bank_continuity

    if pending.pending_replacement_id is not None:
        _, linked = _pair(db, pending.id, pending.pending_replacement_id)
        return linked, (
            "This cleared transaction is the closest match, but the two conflict and need review."
            if bank_continuity.inferred_conflict(db, pending)
            else "Provider linked this pending transaction to the cleared transaction."
        )
    candidate, competition_reason = bank_continuity.eligible_posted_candidate(db, pending)
    if competition_reason or candidate is None:
        return None, competition_reason
    resolver = payees.load_evaluator(db)
    pending_facts = matching.matching_facts(
        pending, ledger_projection.effective_facts(db, pending)["payee_id"]
    )
    candidate_facts = matching.matching_facts(
        candidate, ledger_projection.effective_facts(db, candidate)["payee_id"]
    )
    evidence = matching.candidate_evidence(pending_facts, candidate_facts, resolver)
    assert evidence is not None
    return candidate, "; ".join(evidence.reasons) + "."


def _token(db: Session, pending: Transaction, cleared: Transaction | None) -> str:
    def snapshot(row: Transaction | None):
        if row is None:
            return None
        effective = ledger_projection.effective_facts(db, row)
        facts = ledger_projection.relationship_facts(db, row, effective)
        owner_rows = {owner.id: owner for owner in effective["owners"].values()}
        anchor = db.get(Transaction, facts["transfer"]["anchor_id"])
        assert anchor is not None
        partner = (
            db.get(Transaction, facts["transfer"]["partner_id"])
            if facts["transfer"]["partner_id"] is not None
            else None
        )
        relation_ids = {row.id, *owner_rows, anchor.id}
        if partner is not None:
            relation_ids.add(partner.id)
        relations = db.scalars(
            select(TransactionMatch)
            .where(
                (TransactionMatch.feed_transaction_id.in_(relation_ids))
                | (TransactionMatch.history_transaction_id.in_(relation_ids))
            )
            .order_by(TransactionMatch.id)
        ).all()
        destination = facts["transfer"]["destination"]
        return (
            {
                field: getattr(row, field)
                for field in PENDING_ROW_FIELDS
            }
            | {
                "effective": {
                    "payee_id": facts["effective"]["payee_id"],
                    "transfer_account_id": facts["effective"]["transfer_account_id"],
                    "category": facts["effective"]["category"],
                    "memo": facts["effective"]["memo"],
                    "flag": facts["effective"]["flag"],
                    "owners": {
                        field: facts["owners"][field] for field in effective["owners"]
                    },
                    "owner_facts": {
                        identifier: {
                            field: getattr(owner, field)
                            for field in PENDING_OWNER_FIELDS
                        }
                        | {
                            "allocations": allocations.snapshot(
                                owner,
                                allocations.load(db, [owner.id])[owner.id],
                            )
                        }
                        for identifier, owner in owner_rows.items()
                    },
                }
            }
            | {
                "anchor": {
                    field: getattr(anchor, field)
                    for field in PENDING_TRANSFER_FIELDS
                },
                "partner": (
                    {
                        field: getattr(partner, field)
                        for field in PENDING_TRANSFER_FIELDS
                    }
                    if partner is not None
                    else None
                ),
                "target": (
                    {"id": destination[0], "name": destination[1], "closed": destination[2]}
                    if destination is not None
                    else None
                ),
            }
            | {
                "bank_continuity": ledger_projection.bank_continuity_facts(row),
                "relations": [
                    ledger_projection.match_relation_facts(relation)
                    for relation in relations
                ],
            }
        )

    return hashlib.sha256(
        json.dumps(
            {"pending": snapshot(pending), "cleared": snapshot(cleared)},
            default=str,
            sort_keys=True,
        ).encode()
    ).hexdigest()


def transfer_policy(
    db: Session, pending: Transaction, cleared: Transaction | None
) -> dict:
    pending_effective = ledger_projection.effective_facts(db, pending)
    if cleared is None:
        return {
            "transfer": False,
            "owner": None,
            "targets_conflict": False,
            "blocking_reason": None,
            "blocking_code": None,
            "blocking_status": None,
            "pending_effective": pending_effective,
            "cleared_effective": None,
        }
    cleared_effective = ledger_projection.effective_facts(db, cleared)
    pending_payee = db.get(Payee, pending_effective["payee_id"])
    cleared_payee = db.get(Payee, cleared_effective["payee_id"])
    preferred_payee = "cleared" if (pending_payee is not None and pending_payee.kind in ("unknown", "starting_balance") and cleared_payee is not None and cleared_payee.kind in ("ordinary", "myself")) else "pending"
    facts = payee_identity.combination_facts(db, pending_effective, cleared_effective)
    transfer = facts["has_transfer"]
    pending_anchor = pending_effective["relationship"].anchor
    cleared_anchor = cleared_effective["relationship"].anchor
    owner = "pending" if pending_anchor.transfer_partner_id is not None else "cleared" if cleared_anchor.transfer_partner_id is not None else None
    result = {
        "transfer": transfer,
        "owner": owner if transfer else None,
        "targets_conflict": facts["targets_conflict"],
        "blocking_reason": None,
        "blocking_code": None,
        "blocking_status": None,
        "pending_effective": pending_effective,
        "cleared_effective": cleared_effective,
        "preferred_payee": preferred_payee,
        "cleared_payee_assignable": cleared_payee is not None and cleared_payee.kind in ("ordinary", "myself"),
    }
    if not transfer:
        return result
    if facts["has_split"]:
        result.update(
            blocking_reason="Split transactions cannot be resolved with a transfer.",
            blocking_code="lifecycle_transfer_split",
            blocking_status=422,
        )
    else:
        if (
            pending_anchor.transfer_partner_id is not None
            and cleared_anchor.transfer_partner_id is not None
            and pending_anchor.transfer_partner_id != cleared_anchor.transfer_partner_id
        ):
            result.update(
                blocking_reason="The transfer partners conflict.",
                blocking_code="lifecycle_transfer_partner_conflict",
                blocking_status=409,
            )
        for _source, anchor, effective in (("pending", pending_anchor, pending_effective), ("cleared", cleared_anchor, cleared_effective)):
            if anchor.transfer_partner_id is not None:
                partner = db.get(Transaction, anchor.transfer_partner_id)
                if partner is None or effective["transfer_account_id"] != partner.account_id:
                    result.update(blocking_reason="The transfer target must match its linked partner.", blocking_code="lifecycle_transfer_target_conflict", blocking_status=409)
    return result


def require_transfer_policy(policy: dict) -> None:
    if policy["blocking_code"] is not None:
        raise AppError(
            policy["blocking_code"],
            policy["blocking_reason"],
            policy["blocking_status"],
        )


def default_selections(policy: dict, *, prefer_cleared: bool = False):
    pending_effective = policy["pending_effective"]
    cleared_effective = policy["cleared_effective"]
    if cleared_effective is None:
        return {"payee": "pending", "transfer": "pending", "category": "pending", "memo": "pending", "flag": "pending"}
    if prefer_cleared:
        owner = policy["owner"] or (
            "cleared" if cleared_effective["transfer_account_id"] is not None else "pending"
        )
        return {
            "payee": "cleared" if policy.get("cleared_payee_assignable") else policy["preferred_payee"],
            "transfer": owner,
            "category": "cleared" if (cleared_effective["category"]["category_assigned"] or cleared_effective["category"]["allocations"]) else "pending",
            "memo": "cleared" if cleared_effective["memo"] else "pending",
            "flag": "cleared" if cleared_effective["flag"] is not None else "pending",
        }
    if policy["transfer"]:
        owner = policy["owner"] or ("pending" if pending_effective["transfer_account_id"] is not None else "cleared")
        return {"payee": policy["preferred_payee"], "transfer": owner, "category": "pending" if pending_effective["category"]["category_assigned"] or pending_effective["category"]["allocations"] else "cleared", "memo": "pending" if pending_effective["memo"] else "cleared", "flag": "pending" if pending_effective["flag"] is not None else "cleared"}
    return {
        "payee": policy["preferred_payee"],
        "transfer": "pending" if pending_effective["transfer_account_id"] is not None else "cleared",
        "category": "pending" if pending_effective["category"]["category_assigned"] else "cleared",
        "memo": "pending" if pending_effective["memo"] else "cleared",
        "flag": "pending" if pending_effective["flag"] is not None else "cleared",
    }


def account_inference_ready(db: Session, account_id: int) -> bool:
    account = db.get(Account, account_id)
    if account is None or account.plaid_history_imported_at is None:
        return False
    return (
        db.scalar(
            select(PlaidAccountLink.id)
            .where(PlaidAccountLink.account_id == account_id)
            .limit(1)
        )
        is not None
    )


def reconcile_inferred(
    db: Session,
    account_ids: set[int],
    *,
    auto_hide_ids: set[int] | None = None,
    exclude_source_ids: set[int] | None = None,
    recheck_conflicts: bool = False,
) -> int:
    from app.services import bank_continuity

    return bank_continuity.reconcile(
        db,
        account_ids,
        auto_hide_ids=auto_hide_ids,
        exclude_source_ids=exclude_source_ids,
        recheck_conflicts=recheck_conflicts,
    )


def _resolve(
    db: Session,
    pending_id: int,
    cleared_id: int,
    token: str,
    selections: dict[str, str],
    row_edits=None,
) -> Transaction:
    pending, cleared = _pair(db, pending_id, cleared_id)
    if _token(db, pending, cleared) != token:
        raise AppError(
            "lifecycle_context_stale",
            "The pending lifecycle context changed. Reopen it and review again.",
            409,
        )
    if any(
        selections.get(field) not in ("pending", "cleared")
        for field in ("payee_source", "transfer_source", "category_source", "memo_source", "flag_source")
    ):
        raise AppError(
            "invalid_lifecycle_source",
            "Each editable field must select pending or cleared",
            422,
        )
    policy = transfer_policy(db, pending, cleared)
    require_transfer_policy(policy)
    pending_effective = policy["pending_effective"]
    cleared_effective = policy["cleared_effective"]

    if policy["owner"] is not None:
        owner = policy["owner"]
        if selections["transfer_source"] != owner:
            raise AppError("lifecycle_transfer_fields_fixed", "Transfer target choice is fixed.", 422)
    from app.services import bank_continuity

    values = row_edits.model_dump(exclude_unset=True) if row_edits is not None else {}
    for field in values:
        name = "payee" if field == "payee_id" else "category" if field == "category_id" else field
        if selections[f"{name}_source"] != "cleared":
            raise AppError("lifecycle_edit_source", "An edited field must use Cleared.", 422)
    if "category_id" in values and (pending_effective["category"]["allocations"] or cleared_effective["category"]["allocations"]):
        raise AppError("lifecycle_split_edit", "Edit the split breakdown in the ledger after resolution.", 422)
    return bank_continuity.associate(db, pending, cleared, "explicit", selections)


def resolve(
    db: Session,
    pending_id: int,
    cleared_id: int,
    token: str,
    selections: dict[str, str],
    row_edits=None,
) -> Transaction:
    from app.services import bank_continuity

    cleared = db.get(Transaction, cleared_id)
    former_competitors = (
        bank_continuity.competitors_for_target(db, cleared) - {pending_id}
        if cleared is not None
        else set()
    )
    transaction = _resolve(db, pending_id, cleared_id, token, selections, row_edits)
    db.flush()
    reconcile_inferred(db, {transaction.account_id}, auto_hide_ids=former_competitors)
    db.flush()
    matching.reconcile(db, {transaction.account_id}, allow_automatic=True, expire_stale=True, transaction_ids={transaction.id})
    from app.services import ledger

    ledger.apply_comparison_edits(db, transaction, row_edits)
    transaction.approved = True
    db.flush()
    return transaction


def _release_pending_links(
    db: Session, member_ids: set[int], *, reason: str, delete_all_matches: bool = False
) -> None:
    from app.services import transfers

    transfers.withdraw_automatic(db, member_ids, reason=reason, exact=False)
    match_query = select(TransactionMatch).where(
        (TransactionMatch.feed_transaction_id.in_(member_ids))
        | (TransactionMatch.history_transaction_id.in_(member_ids))
    )
    if not delete_all_matches:
        match_query = match_query.where(TransactionMatch.state.in_(("matched", "suggested")))
    for relation in db.scalars(match_query).all():
        if relation.state == "matched":
            matching.restore_tolerance_partner_amount(db, relation)
        db.delete(relation)
    for row in db.scalars(select(Transaction).where(Transaction.id.in_(member_ids))).all():
        if row.transfer_partner_id is not None:
            transfer_links.unlink(db, row)


def hide(db: Session, targets: list[Target]) -> None:
    selected = ledger_projection.selected_targets(
        db, targets, lambda item: "hide_pending" in item["allowed_actions"], scope="active"
    )
    account_ids: set[int] = set()
    hidden_ids: set[int] = set()
    for row, _, _ in selected:
        account_ids.add(row.account_id)
        hidden_ids.add(row.id)
        _release_pending_links(db, {row.id}, reason="pending_hidden")
        row.pending_resolved = True
    db.flush()
    reconcile_inferred(db, account_ids, exclude_source_ids=hidden_ids)
    db.flush()
    matching.reconcile(db, account_ids, allow_automatic=True, expire_stale=True)
    db.flush()


def unhide(db: Session, targets: list[Target]) -> None:
    from app.services import bank_continuity

    selected = ledger_projection.selected_targets(
        db, targets, lambda item: "unhide_pending" in item["allowed_actions"], scope="hidden_pending"
    )
    for row, _, _ in selected:
        if bank_continuity.inferred_conflict(db, row):
            row.pending_replacement_id = None
        row.pending_resolved = False
    db.flush()


def _delete_pending_chains(db: Session, rows: list[Transaction], *, reason: str) -> int:
    from app.services import bank_continuity

    deleted_ids: set[int] = set()
    for row in rows:
        if row.id in deleted_ids:
            continue
        member_ids = bank_continuity.members(db, row.id)
        chain_rows = list(db.scalars(select(Transaction).where(Transaction.id.in_(member_ids))).all())
        if any(item.status != "pending" or item.feed_historical_at is not None for item in chain_rows):
            continue
        _release_pending_links(db, member_ids, reason=reason, delete_all_matches=True)
        for item in chain_rows:
            db.delete(item)
            deleted_ids.add(item.id)
    if deleted_ids:
        db.flush()
    return len(deleted_ids)


def prune_expired(db: Session, account_ids: set[int]) -> int:
    if not account_ids:
        return 0
    cutoff = datetime.now() - timedelta(days=ledger_projection.MISSING_PENDING_GRACE_DAYS)
    expired = list(
        db.scalars(
            select(Transaction).where(
                Transaction.account_id.in_(account_ids),
                Transaction.source == "plaid",
                Transaction.status == "pending",
                Transaction.feed_replacement_id.is_(None),
                Transaction.feed_historical_at.is_(None),
                Transaction.plaid_removed_at.is_not(None),
                Transaction.plaid_removed_at < cutoff,
                or_(
                    Transaction.pending_replacement_id.is_(None),
                    Transaction.pending_resolved.is_(True),
                ),
            )
        ).all()
    )
    return _delete_pending_chains(db, expired, reason="pending_expired")


def delete_hidden_for_disconnect(db: Session, account_id: int) -> int:
    rows = list(
        db.scalars(
            select(Transaction).where(
                Transaction.account_id == account_id,
                Transaction.source == "plaid",
                Transaction.status == "pending",
                Transaction.feed_replacement_id.is_(None),
                Transaction.feed_historical_at.is_(None),
                Transaction.pending_resolved.is_(True),
            )
        ).all()
    )
    return _delete_pending_chains(db, rows, reason="account_disconnected")


def read_context(
    db: Session,
    pending_transaction_id: int,
    cleared_transaction_id: int | None = None,
) -> dict:
    pending, cleared = _pair(db, pending_transaction_id, cleared_transaction_id)
    rationale = ""
    if cleared is None:
        cleared, rationale = _recommend(db, pending)
    plaid_ids = [pending.id]
    if cleared is not None:
        plaid_ids.append(cleared.id)
    relationships = ledger_projection.resolve_relationships(db, [pending] + ([cleared] if cleared else []))
    displayed_relations = [
        relationships[plaid_id].relation
        for plaid_id in plaid_ids
        if relationships[plaid_id].relation is not None
    ]
    pending_row = ledger_projection.row(db, pending)
    cleared_row = ledger_projection.row(db, cleared) if cleared else None
    policy = transfer_policy(db, pending, cleared)
    defaults = default_selections(policy)
    return {
        "fixed_fields": ["transfer"] if policy["owner"] is not None else [],
        "blocking_reason": policy["blocking_reason"],
        "pending": pending_row,
        "cleared": cleared_row,
        "rationale": rationale,
        "context_token": _token(db, pending, cleared),
        "selections": defaults,
        "history_relations": [
            {
                "id": relation.id,
                "context_token": matching.context_token(db, relation.feed_transaction, relation.history_transaction),
                "state": relation.state,
                "feed_transaction_id": relation.feed_transaction_id,
                "history": ledger_projection.row(db, relation.history_transaction),
            }
            for relation in displayed_relations
        ],
    }

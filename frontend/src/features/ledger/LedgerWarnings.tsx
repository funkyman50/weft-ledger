import { useEffect, useRef, useState } from 'react'
import { ChevronUp, TriangleAlert } from 'lucide-react'
import type { Account } from '../../api/types'
import { ActionMenu, ActionMenuItem } from '../../components/ActionMenu'
import { Button } from '../../components/Button'
import { money } from '../../lib/money'

type LedgerWarning = { key: string; bank: boolean; label: string; details: string[]; onResolve?: () => void }

export function LedgerWarnings({ bankDifferences, combined, missingPendingCount, onResolve }: {
  bankDifferences: { account: Account; difference: number }[]
  combined: boolean
  missingPendingCount: number
  onResolve: (account: Account) => void
}) {
  const [open, setOpen] = useState(false)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const warnings: LedgerWarning[] = [
    ...bankDifferences.map(({ account, difference }) => ({
      key: `bank-${account.id}`,
      bank: true,
      label: `${combined ? `${account.name} · ` : ''}Bank difference ${money(difference, true)}`,
      details: [
        `Bank-reported balance ${money(account.plaid_current_balance_cents!)} · Weft Cleared ${money(account.cleared_balance_cents!)}`,
        `Updated ${account.plaid_balance_updated_at ? new Date(account.plaid_balance_updated_at).toLocaleString() : 'time unavailable'}`,
      ],
      onResolve: account.type === 'loan' ? () => onResolve(account) : undefined,
    })),
    ...missingPendingCount > 0 ? [{ key: 'missing-pending', bank: false, label: `${missingPendingCount} missing pending excluded`, details: [] }] : [],
  ]
  const hasMenu = warnings.length > 1
  useEffect(() => { if (!hasMenu) setOpen(false) }, [hasMenu])
  if (warnings.length === 0) return null
  const first = warnings[0]
  const summary = <>
    <TriangleAlert aria-hidden="true" />
    <span className="bp-ledger-warnings-label">{first.label}</span>
    {first.bank && <span className="bp-visually-hidden">Cleared balance differs from the bank-reported balance.</span>}
  </>
  if (!hasMenu) {
    const title = first.details.join('\n')
    return first.onResolve
      ? <Button className="bp-ledger-warnings" size="sm" variant="quiet" title={`${title}\nResolve difference…`} onClick={first.onResolve}>{summary}</Button>
      : <span className="bp-ledger-warnings" tabIndex={first.bank ? 0 : undefined} title={title || undefined}>{summary}</span>
  }
  return <>
    <Button ref={buttonRef} className="bp-ledger-warnings" size="sm" variant="quiet" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>
      {summary}
      <b className="bp-ledger-warnings-count" aria-hidden="true">{warnings.length}</b><span className="bp-visually-hidden">{warnings.length} warnings</span>
      <ChevronUp aria-hidden="true" />
    </Button>
    {open && <ActionMenu className="bp-ledger-warning-menu" anchorRef={buttonRef} menuRef={menuRef} width="auto" placement="above" aria-label="Register warnings" onDismiss={(reason) => {
      setOpen(false)
      if (reason === 'escape') buttonRef.current?.focus({ preventScroll: true })
    }}>
      {warnings.map((warning) => <div key={warning.key} className="bp-ledger-warning-section" role="group" aria-label={warning.label}>
        <span className="bp-ledger-warning-heading"><TriangleAlert aria-hidden="true" />{warning.label}</span>
        {warning.details.map((detail) => <span key={detail} className="bp-ledger-warning-detail">{detail}</span>)}
        {warning.onResolve && <ActionMenuItem onClick={() => { setOpen(false); warning.onResolve?.() }}>Resolve difference…</ActionMenuItem>}
      </div>)}
    </ActionMenu>}
  </>
}

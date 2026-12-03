import { BookOpen, ChevronDown, ChevronRight, UserRound } from 'lucide-react'
import { useState } from 'react'
import { roleLabel } from '../lib/format'
import { useRole } from '../role'

type Guide = { what: string; steps: string[]; tips: Partial<Record<string, string>> }

/** Plain-language explanation of each page, with a tip for the current role. */
export const GUIDES: Record<string, Guide> = {
  dashboard: {
    what: 'A live overview of every invoice PayCare has processed: how many passed every check, what is waiting for whom, and why invoices get stopped.',
    steps: [
      'Tiles count invoices by status; "Touchless rate" is the share that passed every check first time with no human edits.',
      '"Top exception reasons" and "Exceptions by vendor" show where problems come from, so a pattern can be fixed at the source.',
      '"Priority actions" lists open exceptions, highest priority first; click one to open it.',
    ],
    tips: {
      ap_executive: 'Start your day with Priority actions and the Review Queue badge.',
      procurement: 'A vendor that keeps appearing under "Exceptions by vendor" usually needs a master-data or PO fix.',
      finance_manager: 'Watch the value awaiting authorisation and any exception reason that keeps recurring.',
      admin: 'A reason that dominates "Top exception reasons" may mean a tolerance or severity in Policies needs review.',
    },
  },
  invoices: {
    what: 'Every invoice received, its lifecycle status and the system’s decision. Upload PDFs here or submit a demo sample.',
    steps: [
      'Upload one or more PDFs (or press Submit on a demo sample). Each file gets a reference PC-2026-NNNNN and is processed in the background.',
      'You are taken to the invoice: watch the ten stages run live.',
      'Use the tabs (All / Open / Processing / Decided) and the search box to find an invoice.',
    ],
    tips: {
      ap_executive: 'Exact re-uploads are blocked automatically; you do not need to check for them by hand.',
      finance_manager: '"Export approved (CSV)" downloads authorised invoices for posting in the ERP.',
    },
  },
  invoice: {
    what: 'The full story of one invoice: what the AI read, where on the page each value was found, how it matched the PO and goods receipt, and why the system decided as it did.',
    steps: [
      'Read the decision card first: outcome, reasons and the recommended action.',
      'Use the Review checklist: every area is ✓, ⚠ or ✕, with a link to the tab that explains it.',
      'Extracted data & evidence: hover a row to see the value highlighted on the page. Confirm or correct values, then Save & reprocess (a new run; the old one is kept).',
      'Line matching: invoice lines against PO lines with ordered, received, invoiced and held quantities.',
      'History: every run, every human decision, the quantity reservations and the review items with comments.',
    ],
    tips: {
      ap_executive: 'You can approve up to ₹1,00,000. Larger invoices go to the Finance Manager; use Escalate if it is urgent.',
      procurement: 'Vendor, PO, line and receipt problems are routed to you. Comment on the review item so AP can see your answer.',
      finance_manager: 'Approve only when every checklist row is ✓ or explained. Overriding open issues needs a written justification.',
      admin: 'Administrators cannot approve or reject (segregation of duties).',
    },
  },
  review: {
    what: 'One worklist for everything that needs a person: invoices ready for authorisation, invoices that need review, and blocked invoices.',
    steps: [
      '"Awaiting authorisation": all checks passed; someone with enough authority must approve.',
      '"Needs review": at least one check needs a human decision; the reason and the role it is assigned to are shown.',
      '"Blocked": a hard-stop rule fired (e.g. duplicate, blocked vendor). Blocked invoices can never be approved.',
    ],
    tips: {
      ap_executive: 'Items marked "You" are assigned to your role.',
      procurement: 'Look for "GST check requested" chips: AP or Finance asked you to verify a vendor on the GST portal.',
      finance_manager: 'Open the oldest item first; reservation age shows how long goods have been held for it.',
    },
  },
  procurement: {
    what: 'The master data the rules run on: purchase orders, vendors and goods receipts. Every check is only as good as this data.',
    steps: [
      'Purchase orders: click a PO to see its utilisation: ordered, received, invoiced, held by invoices under review, and what is still open.',
      'Vendors: legal name, GSTIN, status and the manual GST-portal verification record.',
      'Goods receipts: what the warehouse recorded as delivered (and rejected).',
    ],
    tips: {
      procurement: 'Negative "Available" means invoices claim more than was received: chase the delivery or the vendor.',
      ap_executive: 'Use this to answer "was it delivered?" before asking Procurement.',
      finance_manager: '"Open value" is what the vendor may still bill against the PO.',
    },
  },
  policies: {
    what: 'The business rules: price and quantity tolerances, approval limits and how serious each check is. Every change creates a new version; each run records the version it used.',
    steps: [
      'Change a value and "Save as new version" (administrators only). Existing runs keep their version; reprocess an invoice to apply the new rules.',
      'Check severities decide whether a failed check only notes, sends to review, or blocks. Floors stop safety checks from being weakened.',
    ],
    tips: { admin: 'Document why you change a rule in the change note: it is shown in the version history and the audit log.' },
  },
  audit: {
    what: 'An append-only record of every system and human action: uploads, runs, decisions, policy changes. The database refuses edits or deletes.',
    steps: ['Filter by entity or action; click a row to see the before / after values.'],
    tips: {},
  },
}

const KEY = 'paycare.guide.collapsed'

function readCollapsed(): Record<string, boolean> {
  try { return JSON.parse(localStorage.getItem(KEY) || '{}') } catch { return {} }
}

export function PageGuide({ page }: { page: keyof typeof GUIDES }) {
  const g = GUIDES[page]
  const { role } = useRole()
  const [collapsed, setCollapsed] = useState<boolean>(() => !!readCollapsed()[page])
  const toggle = () => {
    const next = !collapsed
    setCollapsed(next)
    try { localStorage.setItem(KEY, JSON.stringify({ ...readCollapsed(), [page]: next })) } catch { /* storage unavailable */ }
  }
  const tip = g.tips[role]
  return (
    <section className="mb-5 rounded-xl border border-indigo-100 bg-indigo-50/40">
      <button type="button" onClick={toggle} className="flex w-full items-center gap-2 px-4 py-2.5 text-left text-sm font-medium text-indigo-900"
              aria-expanded={!collapsed}>
        <BookOpen className="h-4 w-4 text-indigo-600" />
        How this page works
        <span className="ml-auto text-xs font-normal text-indigo-700">{collapsed ? 'Show' : 'Hide'}</span>
        {collapsed ? <ChevronRight className="h-4 w-4 text-indigo-500" /> : <ChevronDown className="h-4 w-4 text-indigo-500" />}
      </button>
      {!collapsed && (
        <div className="grid gap-3 border-t border-indigo-100 px-4 py-3 text-sm text-slate-700 md:grid-cols-[1fr_minmax(220px,320px)]">
          <div>
            <p>{g.what}</p>
            <ol className="mt-2 list-decimal space-y-1 pl-5 text-[13px] text-slate-600">
              {g.steps.map((s) => <li key={s}>{s}</li>)}
            </ol>
          </div>
          {tip && (
            <div className="self-start rounded-lg bg-white/80 px-3 py-2 text-[13px] ring-1 ring-indigo-100">
              <div className="mb-0.5 flex items-center gap-1.5 text-xs font-semibold text-indigo-800">
                <UserRound className="h-3.5 w-3.5" /> Tip for {roleLabel(role)}
              </div>
              {tip}
            </div>
          )}
        </div>
      )}
    </section>
  )
}

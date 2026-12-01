# ReturnLedger R13 — Professional seller workspace

Install over the original R12 Git revision with APPLY_RETURNLEDGER_R13.ps1. No schema migration, no data reset, no new dependencies. Existing R12 reconciliation logic and source evidence remain unchanged.

## Reporting window
- Global From and To are inclusive. To select a single day, set both to the same date. Quick presets use IST; Clear resets the window. Undated rows appear only when all dates are selected.
- Order pages and monthly order reconciliation: original order date. Returns: return creation date. Cancelled: cancellation date. Claims: applicable creation/claim anchor. Claim alerts: alert watch/deadline. Follow-ups: follow-up date. Payment transactions/payouts: their recorded dates. Deductions: latest deduction date. POD: POD report date. Imports, batches, exceptions and SKU costs: import/batch date (IST). Date-filtered city/state reports are calculated from order cohorts, not a filter on undated aggregate source sheets.
- Dashboard combines order-cohort, claim, deduction, payout and import statistics using their respective date bases. Cross-page drilldowns can differ when date bases differ. A report window does not change the actual claim clock or truncate the lifetime reconciliation evidence. The global search intentionally searches all dates within selected workspace and marketplace. Existing per-table filters intersect with the global date filter.
- Payout totals under a range are selected-period UTR groups, not necessarily a complete monthly total. Bank credit is counted once at UTR level. Claims remain review candidates, not confirmed eligibility. Actual bank verification remains optional.

## UI and exports
Neutral warm-white day theme and charcoal night theme, consistent green accents, grouped navigation, compact mobile date controls, global order search (Ctrl+K), responsive tables/card layout and shipment overview. Exported Excel files retain their raw header keys, show gridlines and freeze headers, color relevant statuses and format numeric amounts. Dashboard export includes 21 data sheets. No new AI or external service required.

## Verification
61 pytest tests passed in local SQLite; JS syntax check passed. 21 sidebar views rendered on desktop day/night and 390/768/2560 px day views using the 20 synthetic Excel report files and local backend API responses. The screenshot harness replaced network navigation and browser storage because this sandbox blocks ordinary browser navigation; actual Railway refresh/navigation, PostgreSQL and Windows installer remain unverified. No real bank data was used. Screenshots are genuine code renders, with dummy data. Generated design board is a visual reference only, not the application screenshot. No claim filing or database reset was performed.

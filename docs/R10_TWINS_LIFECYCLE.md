# R10 – TWINS lifecycle and payout reconciliation

For `seller-27670`, payout rows are restricted to the exact Elites alias `MY_Twinslady`; other aliases and unknown/mixed alias payouts are excluded from the settlement projection, dashboard and export. Original evidence remains in the database. This is a workspace-specific payout filter, not a complete multi-tenant or marketplace separation implementation. Existing unidentified orders and unlinked payment identities stay visible for review, not assigned to another alias by guessing. Other workspaces are unchanged.

## Installation and existing imports
Apply the R10 PowerShell installer to the original R9 repo. It checks old/new file hashes and clean git state. Back up the database, stop concurrent imports, then run the following in Railway shell after R10 has deployed:

```
python -m app.reco_backfill --scope seller-27670
python -m app.reco_backfill --scope seller-27670 --apply
```

The first is dry-run, second updates missing Reco status and settlement alias only, from stored XLSX rows whose normalized identity matches. Does not delete or re-import data. Conflicts are skipped. Restart the service after apply to invalidate in-memory cache; refresh the site. Until backfill, existing settlement rows without known alias are intentionally excluded. New uploads preserve these fields. Do not reset the workspace.

## Seller workflow
Order Journey combines original order date, pickup, delivery, return creation, receipt, estimated return/payment, UTR and policy state. View opens structured tabs: Journey, Payments, Claim/return, Source reports. Actual source dates, not invented hub events. Payment splits retain signed parts per order and UTR; credits and debits both contribute to net. Matched UTR and net amount are report reconciliation, not independent bank proof. Payment month and order month are distinct. Reco Order Status is evidence from Elites, not proof of payment or physical receipt. Later month data merges via durable identities; no order duplication from repeated imports. Operational follow-ups cover historical transit/payment estimates and missing payment evidence; claim alerts remain separate. Alerts are in-app; no off-site push/email. Actual due date and eligibility need marketplace policy, especially pre-Sep 2026 cases.

## May sample (local copy)
TWINS 34 Elites UTRs, net INR 2,576,337.14; 17 matched UTRs on both sides INR 1,614,070.66; remaining 17 Elites UTRs INR 962,266.48 need Myntra details. Other aliases excluded. Reco status backfill 11,884 monthly rows; 99 settlement alias records retained. Local tests 45 passed. No live Railway or Windows installer test performed. Full bank verification needs bank evidence. Historical payment estimates require at least five comparable completed orders.

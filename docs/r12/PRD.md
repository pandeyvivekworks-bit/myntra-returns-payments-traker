# ReturnLedger R12 PRD

## Problem and user
TWINS seller staff need a single source-backed order history across Myntra orders, Elites reconciliation, pickup/return POD, settlements, claims and optional bank credits. Avoid confusing a missing report with unpaid money or a POD match with physical receipt.

## MVP journey
1. Import Excel/CSV/ZIP once, detect known formats and duplicates, retain raw evidence.
2. Track the same durable order release/line and AWB across months; show original order date, actual events and historical estimates separately.
3. Compare signed split settlement amounts per order + UTR, then reconcile the aggregate Myntra payout against Elites' transfer amount.
4. If bank statement is supplied, compare the exact UTR and whole payout credit; propagate confirmation only to fully matched order allocations.
5. Show reported order value, explicit NSV if supplied, source charges, positive and negative payments, and claim compensation evidence.
6. Show applicable claim clocks and evidence review. Never automatically submit claims or manufacture receipt dates.

## Success criteria
Existing R11 workflows remain functional; original May data retains order counts and 17 TWINS matching payout totals; one bank credit does not multiply across items; incomplete/ambiguous evidence is clearly visible. User may use the software without bank data.

## Limits / assumptions
Current workspace seller-27670 is TWINS (MY_Twinslady). Single admin workspace model retained; multi-tenant security and new marketplace adapters are separate tasks. One release is a tracking unit; multi-line or multi-piece allocation ambiguity remains reviewable, not silently allocated. Bank CSV/XLSX template requires separate exact UTR field; no bank-specific narration parser until actual statement sample is available. NSV definition and historical policy version require source confirmation. No external APIs, Gmail, automated claim filing, or off-app push in this release.

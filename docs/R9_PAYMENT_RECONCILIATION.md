# ReturnLedger R9 — order payment reconciliation and navigation

## Deployment
Requires original R8 update. The installer verifies SHA-256 of each source file before copying, pulls with fast-forward only, commits only patch files and pushes the current branch. No schema migration or database reset. Retain Railway credentials, backups, archived workspaces and historical tickets. Deploy only to the intended branch.

## Workflow
```
Myntra orders / returns / Return Delivery / POD + Elites order reports
              -> existing evidence store and normalized identities
Myntra part-*.csv -> release / line identity -> exact UTR -> signed amount
Elites detailed payment slots -> latest snapshot per order + UTR -> signed amount
              -> deduplicate source lines -> compare grouped amount
              -> order payment status / transaction detail / review queue
Elites monthly transfer -> independent UTR-level comparison (not bank proof)
Bank statement + explicit allocation -> existing independent bank reconciliation
Missing return -> policy clock -> expired or evidence review -> manual SPF ticket
```

- Portal amounts can contain fractional paise: aggregate at source precision, round the UTR group to two decimals, compare with a one-paise rounding tolerance. Identical source rows are deduplicated by hash. Multiple indistinguishable legitimate source rows cannot be uniquely identified without a transaction line ID.
- UTR alone is shared by many orders. Match on the release, checking known line/seller IDs; only unambiguous line fallback. Keep unlinked payment identities separate; do not create synthetic orders. The ledger is order/release level, with line ID and quantity; a multi-line release is held for review, not fabricated into individually paid pieces.
- Detailed Elites payment slots take priority; repeated reports are not added. Monthly item net is a limited fallback only when both sides have at most one known UTR. Monthly transfer totals are separate, never treated as bank proof.
- Green Payment matched means all available detailed UTR groups match and positive net, not verified cash or proof that no later transactions exist. Red means missing/mismatched evidence, not proof of nonpayment. Partial, matched debit/zero net, cancelled with missing evidence and outside-coverage transactions are separate. Report coverage is inferred from imported payment dates and does not guarantee complete month coverage.
- Order payments: filter original order month. Payment transactions: filter payment month. Search Order ID, AWB, return ID, UTR, SKU where available. Excel exports use the active filters. Return delivery CSV date is courier delivery evidence, never automatic seller receipt.
- SPF expired status explicitly explains filing deadline passed. Historical May 2026 claims use a calculated v5.1 clock for demonstration only; policy v5.1 effective 16 September 2026. Verify historical policy and ticket history. No automatic filing.
- ZIP member limit increased from 100 to 200; 45 MiB compressed, 180 MiB expanded, existing row limit unchanged. Previously unparsed `other` imports with no evidence can be recovered on re-upload. Already-mapped files are skipped; their normalized old dates are not rewritten.
- Navigation uses one page bundle request, cached journey projection, cancel stale browser requests, and URL fragment for selected page/workspace/filter/pagination. Cold cache rebuild still takes time. Server-side request cancellation and production load speed not guaranteed.

## Actual local verification (user's May archive, fresh SQLite)
159 input files: 154 saved, 5 duplicate, 0 failed; 63,426 normalized rows. Repeat import: 159 duplicate, counts stable. 13,741 tracked orders across original dates February-May, 11,907 May-created orders. 15,755 payment records incl. 2,014 unlinked payment identities; 14,215 order/UTR rows. May order statuses: 563 Payment matched; 1,143 Partial payment match; 378 Debit / zero net matched; 6,368 Outside uploaded payment period; 620 Myntra payment missing; 1,821 No payment evidence; 1,014 Cancelled - payment review. 17 UTR totals match the Elites transfer report. 82 additional Elites transfer UTRs have no matching Myntra detail file. 2,002 calculated expired claims and 43 policy-review candidates. 40 tests pass including API import recovery, filter/export and auth. Offline Chromium with real local API results checked 19 sidebar views, initial hash state restoration, payment drawer and 390px page width; actual HTTP navigation/reload blocked by sandbox. Live Railway/PostgreSQL and PowerShell not tested.

# ReturnLedger R5 POD fix

For an unmodified R4 deployment. No database reset or schema migration required. Back up PostgreSQL first. This patch does not include any seller reports, credentials or database.

## Daily use
1. Upload Elites Ready to Ship, marketplace Orders, Returns and Elites Order Analysis reports in the same seller workspace. Any order of upload works; matching is recomputed from stored evidence.
2. Upload the original PICKUPS_YYYY-MM-DD_*.xlsx and RETURNS_YYYY-MM-DD_*.xlsx attachments or a ZIP. Preserve filenames: the Tracking ID-only format gets its type and date from the name. XLSX sheet dimensions are repaired when reading these files.
3. Re-upload the previously failed POD ZIP once. R5 repairs previously saved, unparsed `other` files with no evidence rows (same SHA-256), in place. Later identical uploads skip. If an old file was classified differently, inspect Import Centre before attempting recovery.
4. Pickup/Return POD shows unique AWB records, match method, order ID and actual recorded receipt date. Unmatched and ambiguous AWBs appear in Review Queue. Existing ready-to-ship source rows show pickup POD date and current order status. Return POD lists are reported evidence only, not a warehouse signature; confirm actual receipt using Confirm receipt where available. Ambiguous or multiple order/return identifiers require manual review. Verified receipt confirmation is saved as structured evidence.
5. Return claims use provisional 60–120 day rules. Claim workflow/ticket is still manually filed through the marketplace. No automatic claim submission or bank verification without evidence.
6. Import settlement, bank CSV and order-level allocations for financial verification. Monthly Elites reports reconcile source presence, not all amounts. PDF/EML/images still retained only; no auto-mail download or OCR.

## Local validation
18 pytest tests passed, JS syntax check passed. Actual original reports + POD archive replayed in SQLite: 33,743 order records; 4,784 provisional claims; 932 pickup AWBs (904 linked to Ready to Ship, 20 unmatched, 8 ambiguous); 600 return AWBs (580 exact reverse AWB matched to orders already showing receipt evidence, 20 unmatched). No live Railway/Postgres or Windows installer execution performed. Counts may differ on live data. 209 of 1,113 ready source orders remained Ready to ship in the local replay. No new claim closed solely on raw tracking-only POD. Raw date from filename is report date, not guaranteed physical event timestamp.

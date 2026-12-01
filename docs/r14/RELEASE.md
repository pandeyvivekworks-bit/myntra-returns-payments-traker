# R14 — Import UI and failure handling

- Single file chooser, automatic upload on selection, drag and drop, responsive dialog.
- Source-file history uses database metadata rather than rebuilding all orders. File history is workspace-wide, including unrecognized files; marketplace filtering remains for order/payment reports.
- Large uploads defer matching-summary reconstruction. Small automatic summary requests are guarded when evidence exceeds 60,000 rows. This heuristic is not an assurance of safe memory usage. Notification polling is deferred on the Import Centre.
- Preserve committed per-file results even if batch-history logging fails. Stop remaining ZIP members after database error; report saved, failed and not processed separately. Safe database error categories without credentials.
- HTTP failures are unconfirmed, not proof of rollback. Retry only after reviewing saved files and capacity.
- Full snapshot still uses memory proportional to the data. R13 large dataset peak (~970 MiB) means a 1 GB service is not safe for full reconciliation; R14 is not a full memory architecture rewrite.
- Claim-analysis Excel formats remain unmapped. No policy or financial matching change. No database reset or schema change.
- 63 automated tests passed locally (61 existing + 2 new). Offline browser preview tested single file picker, popup and mobile overflow; live PostgreSQL, Railway and Windows installer pending.

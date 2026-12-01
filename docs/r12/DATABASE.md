# Database
No DDL change. Existing SQLAlchemy tables:
- imports: id integer PK, scope, filename, SHA-256 digest (unique with scope), type, row count, created, raw bytes.
- evidence: id integer PK, indexed scope/import_id, source row_no, kind, payload JSON serialized as text.
- claims: id integer PK, scope/case_key unique, status, ticket, note, updated.
- batch_attempts: id integer PK, indexed scope/day, filename/status/rows/created.

ER: imports 1 -> many evidence (logical import_id association); scope + case_key -> saved claim state; evidence projections -> order release/line -> UTR payout -> bank statement credit. Payouts and orders are computed views, not new stored balances. New optional payload fields: invoice_no, payment_ref, financial_fields (decimal strings in rupees); each Elites payment slot may include charges. Bank source fields already include UTR, credit amount in paise, credit date and bank transaction reference. Preserve original signed source fields and rounding semantics.

Access: existing single-admin application scope restrictions, not a full multi-tenant RLS model. Protect raw files and backups; no bank secrets in logs. Backup before backfill; preserve existing archive. No destructive migration.

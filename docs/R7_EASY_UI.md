# R7 Easy Seller UI
Frontend-only patch for original R6. No database migration or reset.
- Overview: pickup, dispatch, delivery, returns, action queue and daily report guide.
- Ready to Ship membership is separated from pickup-pending status.
- Claim labels are simplified; API filter values and policy calculations are unchanged.
- Compact record tables with full-column toggle, original evidence and claim drawer retained.
- Day/night, sidebar, responsive cards, pagination, export and upload handlers retained.
- Archived workspace warning.
Verification: Node syntax; local FastAPI empty SQLite response fixtures rendered in Chromium; 15 navigation views, dashboard filter, theme switch, 390/768/1280/2560 dashboard widths. No live Railway or PowerShell execution. Upload and claim mutation paths unchanged, not end-to-end tested in R7.

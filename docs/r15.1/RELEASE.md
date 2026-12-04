# R15.1
- Accept Ready to Ship report with Order Item ID, AWB number, Order Release ID, Marketplace and Alias Name headers.
- Import only Myntra MY_Twinslady; skip and report rows from other seller/platform accounts. Never reopen cancelled, shipped/received or conflicting existing records. No schema change; re-upload failed imports after deployment.
- Camera accepts linear barcodes only, exact forward AWB matching. Code 128 shipping label format supported. QR / Data Matrix not passed to cancellation endpoint. Manual keyboard input cannot identify the original symbology; configure USB readers to disable 2D codes.
- Exact user-provided MP3 on successful cancellation; failure vibration where browser/device supports it, plus visible error; 6-second no-read notice, Retry scan.
- Improved import control, inline result, IST timestamps, sidebar/content scrolling, camera framing and mobile sizing.
- No marketplace cancellation API action. No new payment modules or migration; current R15 tables preserved.
- Local SQLite tests: old Ready to Ship export 1113 rows, 744 MY_Twinslady, 369 other accounts excluded; duplicate re-upload skipped. Actual PDF five Code 128 decoded using local ZBar; API cancellation regression tests use synthetic orders. Physical camera, vibration and VPS PostgreSQL not tested here.
- Sound provided by user; confirm rights before public redistribution. Source file is `freesound_community-store-scanner-beep-90395.mp3`.

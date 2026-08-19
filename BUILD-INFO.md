# Build Information

- Product: PMS Inventory Operations Hub
- Version: 0.3.0 Inventory & Expiry Preview
- Package date: 2026-08-19 (Asia/Seoul)
- Target: Windows 10/11, single PC
- Runtime: Python 3.12, Django 5.2, Waitress 1 thread, SQLite `BEGIN IMMEDIATE`
- Desktop shell: .NET Framework WinForms
- Included modules: PMS inventory, ledger/lookup, inbound, expiry analysis, returns/refunds
- Excluded from product core: attendance automation, X-band firmware

## Release verification

- Ruff: passed
- Django check and migration drift check: passed
- Python tests: 103 passed, 9 strict security xfailed
- Security tests: 21 passed, 9 strict xfailed
- Security review: 1 High, 5 Medium, 4 Low, 1 Info finding
- Real expiry workbook smoke: 8,176 observations, 0 parser issues
- Inbound reconciliation: 447 checks, UI smoke, 1,500 × 1,500 stress passed
- Desktop launcher build and `--self-test`: passed
- Waitress start, semantic health, database query, safe stop: passed

`BUILD-MANIFEST.sha256` contains the SHA-256 of every packaged file except the manifest itself.

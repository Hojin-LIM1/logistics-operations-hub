# Backend

Django modular monolith for PMS-first inventory operations. The `inventory` app owns the official snapshot, append-only ledger, current position projection, and reconciliation. Existing `returns`, `refunds`, and `outbox` apps remain bounded modules and connect to inventory through explicit restock commands.

See the repository root `ARCHITECTURE.md` for invariants and deployment contracts.

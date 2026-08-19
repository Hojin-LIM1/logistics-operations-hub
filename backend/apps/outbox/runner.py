from dataclasses import dataclass

from apps.outbox.dispatcher import dispatch
from apps.outbox.services import claim_jobs, mark_failed, mark_succeeded


@dataclass(frozen=True)
class OutboxRunSummary:
    processed: int
    succeeded: int
    failed: int
    lease_lost: int


def run_pending_jobs(*, limit: int = 20) -> OutboxRunSummary:
    """Synchronously drain a bounded number of jobs for the single-PC profile."""

    processed = 0
    succeeded = 0
    failed = 0
    lease_lost = 0
    for _ in range(limit):
        jobs = claim_jobs(limit=1)
        if not jobs:
            break
        job = jobs[0]
        processed += 1
        try:
            dispatch(job)
        except Exception as exc:  # noqa: BLE001 - boundary records the domain failure
            if mark_failed(job, exc):
                failed += 1
            else:
                lease_lost += 1
        else:
            if mark_succeeded(job):
                succeeded += 1
            else:
                lease_lost += 1
    return OutboxRunSummary(
        processed=processed,
        succeeded=succeeded,
        failed=failed,
        lease_lost=lease_lost,
    )

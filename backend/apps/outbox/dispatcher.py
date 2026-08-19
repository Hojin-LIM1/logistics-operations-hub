from apps.integrations.mock import MockPaymentAdapter
from apps.outbox.models import OutboxJob


def dispatch(job: OutboxJob) -> None:
    if job.topic == "refund.requested":
        from apps.refunds.services import execute_refund

        execute_refund(refund_id=job.payload["refund_id"], adapter=MockPaymentAdapter())
        return

    if job.topic in {"return.created", "return.status_changed"}:
        return

    raise ValueError(f"No dispatcher registered for topic {job.topic!r}")

from datetime import timedelta
from uuid import uuid4

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from apps.outbox.models import OutboxJob
from common.errors import DomainError


def enqueue(
    *,
    topic: str,
    aggregate_type: str,
    aggregate_id: str,
    dedupe_key: str,
    payload: dict,
) -> OutboxJob:
    job, created = OutboxJob.objects.get_or_create(
        dedupe_key=dedupe_key,
        defaults={
            "topic": topic,
            "aggregate_type": aggregate_type,
            "aggregate_id": aggregate_id,
            "payload": payload,
        },
    )
    if not created:
        conflicting_fields = [
            field
            for field, incoming in (
                ("topic", topic),
                ("aggregate_type", aggregate_type),
                ("aggregate_id", aggregate_id),
                ("payload", payload),
            )
            if getattr(job, field) != incoming
        ]
        if conflicting_fields:
            raise DomainError(
                "OUTBOX_DEDUPE_CONFLICT",
                "The Outbox dedupe key was already used for a different event.",
                details={
                    "dedupe_key": dedupe_key,
                    "conflicting_fields": conflicting_fields,
                },
            )
    return job


@transaction.atomic
def claim_jobs(*, limit: int = 20, lease_seconds: int = 60) -> list[OutboxJob]:
    now = timezone.now()
    eligible = Q(status=OutboxJob.Status.PENDING) | Q(
        status=OutboxJob.Status.RETRY_WAIT,
        next_attempt_at__lte=now,
    ) | Q(
        status=OutboxJob.Status.PUBLISHING,
        lease_until__lte=now,
    )
    queryset = OutboxJob.objects.filter(eligible).order_by("created_at")
    if connection.features.has_select_for_update_skip_locked:
        queryset = queryset.select_for_update(skip_locked=True)
    else:
        queryset = queryset.select_for_update()

    jobs = list(queryset[:limit])
    lease_until = now + timedelta(seconds=lease_seconds)
    for job in jobs:
        job.status = OutboxJob.Status.PUBLISHING
        job.lease_until = lease_until
        job.lease_token = uuid4()
        job.next_attempt_at = None
        job.attempt_count += 1
        job.save(
            update_fields=(
                "status",
                "lease_until",
                "lease_token",
                "next_attempt_at",
                "attempt_count",
                "updated_at",
            )
        )
    return jobs


def mark_succeeded(job: OutboxJob) -> bool:
    updated = OutboxJob.objects.filter(
        pk=job.pk,
        status=OutboxJob.Status.PUBLISHING,
        lease_token=job.lease_token,
    ).update(
        status=OutboxJob.Status.SUCCEEDED,
        lease_until=None,
        lease_token=None,
        next_attempt_at=None,
        last_error="",
        updated_at=timezone.now(),
    )
    return updated == 1


def mark_failed(job: OutboxJob, error: Exception, *, max_attempts: int = 5) -> bool:
    is_dead_letter = job.attempt_count >= max_attempts
    delay_seconds = min(300, 2 ** max(job.attempt_count, 1))
    updated = OutboxJob.objects.filter(
        pk=job.pk,
        status=OutboxJob.Status.PUBLISHING,
        lease_token=job.lease_token,
    ).update(
        status=(OutboxJob.Status.DEAD_LETTER if is_dead_letter else OutboxJob.Status.RETRY_WAIT),
        lease_until=None,
        lease_token=None,
        next_attempt_at=(
            None if is_dead_letter else timezone.now() + timedelta(seconds=delay_seconds)
        ),
        last_error=str(error)[:2000],
        updated_at=timezone.now(),
    )
    return updated == 1

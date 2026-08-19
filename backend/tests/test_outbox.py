from datetime import timedelta

import pytest
from django.utils import timezone

from apps.outbox.models import OutboxJob
from apps.outbox.services import claim_jobs, enqueue, mark_failed, mark_succeeded

pytestmark = pytest.mark.django_db


def test_outbox_claim_success_and_retry_lifecycle():
    first = OutboxJob.objects.create(
        topic="return.created",
        aggregate_type="ReturnRequest",
        aggregate_id="return-1",
        dedupe_key="return.created:return-1",
        payload={"return_id": "return-1"},
    )
    second = OutboxJob.objects.create(
        topic="return.created",
        aggregate_type="ReturnRequest",
        aggregate_id="return-2",
        dedupe_key="return.created:return-2",
        payload={"return_id": "return-2"},
    )

    claimed = claim_jobs(limit=2)
    assert {job.id for job in claimed} == {first.id, second.id}
    assert all(job.status == OutboxJob.Status.PUBLISHING for job in claimed)

    mark_succeeded(claimed[0])
    mark_failed(claimed[1], RuntimeError("temporary"))
    first.refresh_from_db()
    second.refresh_from_db()

    assert first.status == OutboxJob.Status.SUCCEEDED
    assert second.status == OutboxJob.Status.RETRY_WAIT
    assert second.next_attempt_at is not None


def test_stale_worker_cannot_overwrite_reclaimed_job():
    job = OutboxJob.objects.create(
        topic="return.created",
        aggregate_type="ReturnRequest",
        aggregate_id="return-stale",
        dedupe_key="return.created:return-stale",
        payload={"return_id": "return-stale"},
    )
    first_claim = claim_jobs(limit=1, lease_seconds=-1)[0]
    assert first_claim.lease_until < timezone.now()

    second_claim = claim_jobs(limit=1)[0]
    assert second_claim.lease_token != first_claim.lease_token
    assert mark_succeeded(first_claim) is False

    job.refresh_from_db()
    assert job.status == OutboxJob.Status.PUBLISHING
    assert job.lease_token == second_claim.lease_token
    assert mark_succeeded(second_claim) is True


def test_enqueue_deduplicates_same_business_event():
    first = enqueue(
        topic="return.created",
        aggregate_type="ReturnRequest",
        aggregate_id="return-deduped",
        dedupe_key="return.created:return-deduped",
        payload={"return_id": "return-deduped"},
    )
    replay = enqueue(
        topic="return.created",
        aggregate_type="ReturnRequest",
        aggregate_id="return-deduped",
        dedupe_key="return.created:return-deduped",
        payload={"return_id": "return-deduped"},
    )

    assert replay.id == first.id
    assert OutboxJob.objects.count() == 1


def test_retry_wait_job_is_not_claimed_before_next_attempt():
    OutboxJob.objects.create(
        topic="return.created",
        aggregate_type="ReturnRequest",
        aggregate_id="return-future",
        dedupe_key="return.created:return-future",
        payload={"return_id": "return-future"},
        status=OutboxJob.Status.RETRY_WAIT,
        next_attempt_at=timezone.now() + timedelta(minutes=5),
    )

    assert claim_jobs(limit=1) == []


def test_failed_job_moves_to_dead_letter_at_attempt_limit():
    job = OutboxJob.objects.create(
        topic="unknown.topic",
        aggregate_type="ReturnRequest",
        aggregate_id="return-dead-letter",
        dedupe_key="unknown:return-dead-letter",
        payload={},
    )
    claimed = claim_jobs(limit=1)[0]

    assert mark_failed(claimed, RuntimeError("permanent"), max_attempts=1) is True
    job.refresh_from_db()
    assert job.status == OutboxJob.Status.DEAD_LETTER
    assert job.next_attempt_at is None
    assert job.lease_token is None
    assert job.last_error == "permanent"

import uuid

from django.db import models


class OutboxJob(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PUBLISHING = "PUBLISHING", "Publishing"
        RETRY_WAIT = "RETRY_WAIT", "Retry wait"
        SUCCEEDED = "SUCCEEDED", "Succeeded"
        DEAD_LETTER = "DEAD_LETTER", "Dead letter"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    topic = models.CharField(max_length=100)
    aggregate_type = models.CharField(max_length=80)
    aggregate_id = models.CharField(max_length=100)
    dedupe_key = models.CharField(max_length=200, unique=True)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    attempt_count = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    lease_token = models.UUIDField(null=True, blank=True, editable=False)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("created_at",)
        indexes = [
            models.Index(fields=("status", "next_attempt_at", "created_at")),
            models.Index(fields=("aggregate_type", "aggregate_id")),
        ]

    def __str__(self) -> str:
        return f"{self.topic}:{self.aggregate_id}:{self.status}"

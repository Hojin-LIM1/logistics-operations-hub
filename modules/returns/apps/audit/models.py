import uuid

from django.db import models


class AppendOnlyAuditQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise RuntimeError("AuditLog is append-only and cannot be updated.")

    def delete(self):
        raise RuntimeError("AuditLog is append-only and cannot be deleted.")


class AuditLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=100)
    aggregate_type = models.CharField(max_length=80)
    aggregate_id = models.CharField(max_length=100)
    before = models.JSONField(default=dict, blank=True)
    after = models.JSONField(default=dict, blank=True)
    reason = models.TextField(blank=True)
    request_id = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = AppendOnlyAuditQuerySet.as_manager()

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=("aggregate_type", "aggregate_id", "-created_at"))]

    def __str__(self) -> str:
        return f"{self.action}:{self.aggregate_type}:{self.aggregate_id}"

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise RuntimeError("AuditLog is append-only and cannot be updated.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AuditLog is append-only and cannot be deleted.")

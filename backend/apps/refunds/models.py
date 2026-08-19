import uuid
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models


class Refund(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PROCESSING = "PROCESSING", "Processing"
        RETRY_WAIT = "RETRY_WAIT", "Retry wait"
        UNKNOWN = "UNKNOWN", "Unknown"
        SUCCEEDED = "SUCCEEDED", "Succeeded"
        FAILED = "FAILED", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    return_request = models.ForeignKey(
        "returns.ReturnRequest",
        on_delete=models.PROTECT,
        related_name="refunds",
    )
    payment = models.ForeignKey("orders.Payment", on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    formula_version = models.CharField(max_length=40, default="draft-v1")
    calculation_snapshot = models.JSONField(default=dict)
    idempotency_key = models.CharField(max_length=120)
    request_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    provider_reference = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("payment", "idempotency_key"),
                name="refunds_unique_payment_idempotency_key",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="refunds_amount_positive",
            ),
        ]
        indexes = [models.Index(fields=("return_request", "status"))]

    def __str__(self) -> str:
        return f"{self.return_request_id}:{self.amount}:{self.status}"

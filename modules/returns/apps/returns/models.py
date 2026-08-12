import uuid
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models


class ReturnStatus(models.TextChoices):
    # Provisional until the canonical state policy page is approved.
    REQUESTED = "REQUESTED", "Requested"
    APPROVED = "APPROVED", "Approved"
    PICKUP_REQUESTED = "PICKUP_REQUESTED", "Pickup requested"
    IN_TRANSIT = "IN_TRANSIT", "In transit"
    RECEIVED = "RECEIVED", "Received"
    INSPECTED = "INSPECTED", "Inspected"
    REFUND_PENDING = "REFUND_PENDING", "Refund pending"
    COMPLETED = "COMPLETED", "Completed"
    REJECTED = "REJECTED", "Rejected"
    CANCELLED = "CANCELLED", "Cancelled"


class ReturnRequest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="returns")
    customer_identity = models.ForeignKey(
        "accounts.CustomerIdentity",
        on_delete=models.PROTECT,
        related_name="returns",
    )
    status = models.CharField(
        max_length=30,
        choices=ReturnStatus.choices,
        default=ReturnStatus.REQUESTED,
    )
    reason = models.TextField(blank=True)
    idempotency_key = models.CharField(max_length=120)
    request_hash = models.CharField(max_length=64)
    formula_version = models.CharField(max_length=40, default="draft-v1")
    expected_refund_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0"),
        validators=[MinValueValidator(Decimal("0"))],
    )
    approved_refund_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    final_refund_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("customer_identity", "idempotency_key"),
                name="returns_unique_customer_idempotency_key",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(approved_refund_amount__isnull=True)
                    | (
                        models.Q(approved_refund_amount__gte=0)
                        & models.Q(approved_refund_amount__lte=models.F("expected_refund_amount"))
                    )
                ),
                name="returns_approved_refund_within_expected",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(final_refund_amount__isnull=True)
                    | (
                        models.Q(approved_refund_amount__isnull=False)
                        & models.Q(final_refund_amount__gte=0)
                        & models.Q(final_refund_amount__lte=models.F("approved_refund_amount"))
                    )
                ),
                name="returns_final_refund_within_approved",
            ),
        ]
        indexes = [
            models.Index(fields=("customer_identity", "-created_at")),
            models.Index(fields=("status", "-created_at")),
        ]

    def __str__(self) -> str:
        return f"{self.id}:{self.status}"


class ReturnItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    return_request = models.ForeignKey(
        ReturnRequest,
        on_delete=models.PROTECT,
        related_name="items",
    )
    order_item = models.ForeignKey(
        "orders.OrderItem",
        on_delete=models.PROTECT,
        related_name="return_items",
    )
    quantity = models.PositiveIntegerField()
    reason_code = models.CharField(max_length=50)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("return_request", "order_item"),
                name="returns_unique_item_per_request",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1),
                name="returns_item_quantity_positive",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.return_request_id}:{self.order_item_id}:{self.quantity}"


class ReturnStatusHistory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    return_request = models.ForeignKey(
        ReturnRequest,
        on_delete=models.PROTECT,
        related_name="status_history",
    )
    from_status = models.CharField(max_length=30, blank=True)
    to_status = models.CharField(max_length=30, choices=ReturnStatus.choices)
    actor = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    reason = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at",)

    def __str__(self) -> str:
        return f"{self.return_request_id}:{self.from_status}->{self.to_status}"

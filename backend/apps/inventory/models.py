import uuid

from django.core.exceptions import ValidationError
from django.db import models


class PmsImportBatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    warehouse = models.CharField(max_length=80)
    source_name = models.CharField(max_length=255)
    content_sha256 = models.CharField(max_length=64, unique=True)
    snapshot_at = models.DateTimeField()
    row_count = models.PositiveIntegerField(default=0)
    imported_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pms_imports",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-snapshot_at", "-created_at")

    def __str__(self) -> str:
        return f"{self.warehouse}:{self.snapshot_at:%Y-%m-%d %H:%M}"


class InventoryItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    warehouse = models.CharField(max_length=80)
    sku = models.CharField(max_length=100)
    product_name = models.CharField(max_length=200, blank=True)
    location = models.CharField(max_length=100, blank=True)
    lot_expiration = models.CharField(max_length=40, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("warehouse", "sku", "location", "lot_expiration"),
                name="inventory_unique_stock_key",
            )
        ]
        indexes = [
            models.Index(fields=("warehouse", "sku")),
            models.Index(fields=("warehouse", "location")),
        ]
        ordering = ("warehouse", "sku", "location", "lot_expiration")

    def __str__(self) -> str:
        return f"{self.warehouse}:{self.sku}:{self.location}:{self.lot_expiration}"


class PmsStockSnapshot(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(PmsImportBatch, on_delete=models.PROTECT, related_name="snapshots")
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="snapshots")
    quantity = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("batch", "item"),
                name="inventory_unique_snapshot_item",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=0),
                name="inventory_snapshot_quantity_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.batch_id}:{self.item_id}:{self.quantity}"


class InventoryPosition(models.Model):
    item = models.OneToOneField(
        InventoryItem,
        primary_key=True,
        on_delete=models.PROTECT,
        related_name="position",
    )
    latest_batch = models.ForeignKey(
        PmsImportBatch,
        on_delete=models.PROTECT,
        related_name="positions",
    )
    pms_quantity = models.BigIntegerField(default=0)
    pending_delta = models.BigIntegerField(default=0)
    expected_quantity = models.BigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    expected_quantity=models.F("pms_quantity") + models.F("pending_delta")
                ),
                name="inventory_expected_equals_baseline_plus_delta",
            )
        ]

    def __str__(self) -> str:
        return f"{self.item}:{self.expected_quantity}"


class AppendOnlyMovementQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise RuntimeError("InventoryMovement is append-only and cannot be updated.")

    def delete(self):
        raise RuntimeError("InventoryMovement is append-only and cannot be deleted.")


class InventoryMovement(models.Model):
    class EventType(models.TextChoices):
        INBOUND = "INBOUND", "입고"
        RETURN_RESTOCK = "RETURN_RESTOCK", "반품 재입고"
        OUTBOUND = "OUTBOUND", "출고"
        ADJUSTMENT = "ADJUSTMENT", "재고 조정"
        TRANSFER_IN = "TRANSFER_IN", "이동 입고"
        TRANSFER_OUT = "TRANSFER_OUT", "이동 출고"
        REVERSAL = "REVERSAL", "취소 분개"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="movements")
    baseline_batch = models.ForeignKey(
        PmsImportBatch,
        on_delete=models.PROTECT,
        related_name="movements",
    )
    event_type = models.CharField(max_length=30, choices=EventType.choices)
    quantity_delta = models.BigIntegerField()
    source_type = models.CharField(max_length=40)
    source_id = models.CharField(max_length=160)
    idempotency_key = models.CharField(max_length=200, unique=True)
    reason = models.TextField(blank=True)
    reversed_movement = models.OneToOneField(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reversal",
    )
    occurred_at = models.DateTimeField()
    recorded_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="inventory_movements",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    objects = AppendOnlyMovementQuerySet.as_manager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(quantity_delta=0),
                name="inventory_movement_delta_non_zero",
            )
        ]
        indexes = [
            models.Index(fields=("item", "-occurred_at")),
            models.Index(fields=("event_type", "-occurred_at")),
            models.Index(fields=("source_type", "source_id")),
        ]
        ordering = ("-occurred_at", "-created_at")

    def __str__(self) -> str:
        return f"{self.event_type}:{self.item_id}:{self.quantity_delta}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("재고 원장 이벤트는 수정할 수 없습니다. 취소 분개를 생성하세요.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("재고 원장 이벤트는 삭제할 수 없습니다. 취소 분개를 생성하세요.")


class PmsReconciliationLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(
        PmsImportBatch,
        on_delete=models.PROTECT,
        related_name="reconciliation_lines",
    )
    item = models.ForeignKey(
        InventoryItem,
        on_delete=models.PROTECT,
        related_name="reconciliation_lines",
    )
    previous_expected = models.BigIntegerField(null=True, blank=True)
    imported_quantity = models.BigIntegerField()
    variance = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("batch", "item"),
                name="inventory_unique_reconciliation_item",
            )
        ]
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.batch_id}:{self.item_id}:{self.variance}"

from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from apps.accounts.authorization import require_role
from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.inventory.models import (
    InventoryItem,
    InventoryMovement,
    InventoryPosition,
    PmsImportBatch,
    PmsReconciliationLine,
    PmsStockSnapshot,
)
from common.errors import DomainError

INVENTORY_ROLES = {User.Role.WAREHOUSE, User.Role.ADMIN}
POSITIVE_EVENTS = {
    InventoryMovement.EventType.INBOUND,
    InventoryMovement.EventType.RETURN_RESTOCK,
    InventoryMovement.EventType.TRANSFER_IN,
}
NEGATIVE_EVENTS = {
    InventoryMovement.EventType.OUTBOUND,
    InventoryMovement.EventType.TRANSFER_OUT,
}


@dataclass(frozen=True)
class PmsRow:
    sku: str
    quantity: int
    product_name: str = ""
    location: str = ""
    lot_expiration: str = ""
    received_on: str = ""
    line_number: int = 0

    @property
    def stock_key(self) -> tuple[str, str, str]:
        return self.sku, self.location, self.lot_expiration


@dataclass(frozen=True)
class ImportResult:
    batch: PmsImportBatch
    created: bool
    discrepancy_count: int


def _clean(value: object, *, limit: int) -> str:
    return str(value or "").strip()[:limit]


@transaction.atomic
def import_pms_snapshot(
    *,
    warehouse: str,
    source_name: str,
    content_sha256: str,
    snapshot_at: datetime,
    rows: list[PmsRow],
    actor: User,
    request_id: str = "",
) -> ImportResult:
    actor = require_role(actor, INVENTORY_ROLES)
    warehouse = _clean(warehouse, limit=80)
    if not warehouse:
        raise DomainError("WAREHOUSE_REQUIRED", "창고를 입력해 주세요.")
    if not rows:
        raise DomainError("EMPTY_PMS_SNAPSHOT", "PMS 기준 재고 행이 없습니다.")
    if snapshot_at.tzinfo is None:
        snapshot_at = timezone.make_aware(snapshot_at)

    existing = PmsImportBatch.objects.filter(content_sha256=content_sha256).first()
    if existing:
        return ImportResult(
            batch=existing,
            created=False,
            discrepancy_count=existing.reconciliation_lines.exclude(variance=0).count(),
        )

    normalized: dict[tuple[str, str, str], PmsRow] = {}
    for row in rows:
        sku = _clean(row.sku, limit=100)
        location = _clean(row.location, limit=100)
        lot_expiration = _clean(row.lot_expiration, limit=40)
        if not sku:
            raise DomainError(
                "SKU_REQUIRED",
                f"{row.line_number or '?'}행의 상품코드가 비어 있습니다.",
            )
        if row.quantity < 0:
            raise DomainError(
                "NEGATIVE_PMS_QUANTITY",
                f"{row.line_number or '?'}행의 PMS 수량은 음수일 수 없습니다.",
            )
        key = (sku, location, lot_expiration)
        if key in normalized:
            raise DomainError(
                "DUPLICATE_STOCK_KEY",
                f"PMS 파일에 동일 재고키가 중복되었습니다: {sku} / {location} / {lot_expiration}",
            )
        normalized[key] = PmsRow(
            sku=sku,
            quantity=int(row.quantity),
            product_name=_clean(row.product_name, limit=200),
            location=location,
            lot_expiration=lot_expiration,
            line_number=row.line_number,
        )

    batch = PmsImportBatch.objects.create(
        warehouse=warehouse,
        source_name=_clean(source_name, limit=255),
        content_sha256=content_sha256,
        snapshot_at=snapshot_at,
        row_count=len(normalized),
        imported_by=actor,
    )

    touched_item_ids: set[object] = set()
    discrepancy_count = 0
    for row in normalized.values():
        item, _ = InventoryItem.objects.get_or_create(
            warehouse=warehouse,
            sku=row.sku,
            location=row.location,
            lot_expiration=row.lot_expiration,
            defaults={"product_name": row.product_name},
        )
        if row.product_name and item.product_name != row.product_name:
            item.product_name = row.product_name
            item.save(update_fields=["product_name", "updated_at"])
        touched_item_ids.add(item.id)
        previous = InventoryPosition.objects.select_for_update().filter(item=item).first()
        previous_expected = previous.expected_quantity if previous else None
        variance = 0 if previous_expected is None else row.quantity - previous_expected
        discrepancy_count += int(variance != 0)
        PmsStockSnapshot.objects.create(batch=batch, item=item, quantity=row.quantity)
        PmsReconciliationLine.objects.create(
            batch=batch,
            item=item,
            previous_expected=previous_expected,
            imported_quantity=row.quantity,
            variance=variance,
        )
        InventoryPosition.objects.update_or_create(
            item=item,
            defaults={
                "latest_batch": batch,
                "pms_quantity": row.quantity,
                "pending_delta": 0,
                "expected_quantity": row.quantity,
            },
        )

    # PMS 파일을 해당 창고의 전체 스냅샷으로 취급한다. 이전에는 있었지만
    # 이번 파일에 빠진 재고키도 0으로 명시해 유령 재고가 남지 않게 한다.
    missing_positions = list(
        InventoryPosition.objects.select_for_update()
        .select_related("item")
        .filter(item__warehouse=warehouse)
        .exclude(item_id__in=touched_item_ids)
    )
    for position in missing_positions:
        previous_expected = position.expected_quantity
        variance = -previous_expected
        discrepancy_count += int(variance != 0)
        PmsStockSnapshot.objects.create(batch=batch, item=position.item, quantity=0)
        PmsReconciliationLine.objects.create(
            batch=batch,
            item=position.item,
            previous_expected=previous_expected,
            imported_quantity=0,
            variance=variance,
        )
        position.latest_batch = batch
        position.pms_quantity = 0
        position.pending_delta = 0
        position.expected_quantity = 0
        position.save(
            update_fields=[
                "latest_batch",
                "pms_quantity",
                "pending_delta",
                "expected_quantity",
                "updated_at",
            ]
        )

    AuditLog.objects.create(
        actor=actor,
        action="PMS_SNAPSHOT_IMPORTED",
        aggregate_type="PmsImportBatch",
        aggregate_id=str(batch.id),
        after={
            "warehouse": warehouse,
            "row_count": batch.row_count,
            "discrepancy_count": discrepancy_count,
            "sha256": content_sha256,
        },
        reason="PMS 전체 재고 스냅샷 반영",
        request_id=request_id,
    )
    return ImportResult(batch=batch, created=True, discrepancy_count=discrepancy_count)


@transaction.atomic
def record_movement(
    *,
    item: InventoryItem,
    event_type: str,
    quantity_delta: int,
    source_type: str,
    source_id: str,
    idempotency_key: str,
    actor: User,
    reason: str = "",
    occurred_at: datetime | None = None,
    request_id: str = "",
) -> tuple[InventoryMovement, bool]:
    actor = require_role(actor, INVENTORY_ROLES)
    existing = InventoryMovement.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        same_request = (
            existing.item_id == item.id
            and existing.event_type == event_type
            and existing.quantity_delta == quantity_delta
            and existing.source_type == source_type
            and existing.source_id == source_id
        )
        if not same_request:
            raise DomainError(
                "IDEMPOTENCY_CONFLICT",
                "같은 멱등성 키가 다른 재고 이벤트에 사용되었습니다.",
            )
        return existing, False

    if quantity_delta == 0:
        raise DomainError("ZERO_MOVEMENT", "재고 증감 수량은 0일 수 없습니다.")
    if event_type in POSITIVE_EVENTS and quantity_delta < 0:
        raise DomainError("INVALID_MOVEMENT_SIGN", "입고 계열 이벤트 수량은 양수여야 합니다.")
    if event_type in NEGATIVE_EVENTS and quantity_delta > 0:
        raise DomainError("INVALID_MOVEMENT_SIGN", "출고 계열 이벤트 수량은 음수여야 합니다.")
    if event_type == InventoryMovement.EventType.REVERSAL:
        raise DomainError("USE_REVERSAL_SERVICE", "취소 분개 전용 기능을 사용해 주세요.")

    position = (
        InventoryPosition.objects.select_for_update()
        .select_related("latest_batch")
        .filter(item=item)
        .first()
    )
    if position is None:
        raise DomainError(
            "PMS_BASELINE_REQUIRED",
            "먼저 이 재고키가 포함된 PMS 기준 재고를 업로드해 주세요.",
        )

    movement = InventoryMovement.objects.create(
        item=item,
        baseline_batch=position.latest_batch,
        event_type=event_type,
        quantity_delta=quantity_delta,
        source_type=_clean(source_type, limit=40),
        source_id=_clean(source_id, limit=160),
        idempotency_key=_clean(idempotency_key, limit=200),
        reason=reason.strip(),
        occurred_at=occurred_at or timezone.now(),
        recorded_by=actor,
    )
    position.pending_delta += quantity_delta
    position.expected_quantity = position.pms_quantity + position.pending_delta
    position.save(update_fields=["pending_delta", "expected_quantity", "updated_at"])
    AuditLog.objects.create(
        actor=actor,
        action="INVENTORY_MOVEMENT_RECORDED",
        aggregate_type="InventoryMovement",
        aggregate_id=str(movement.id),
        after={
            "item_id": str(item.id),
            "event_type": event_type,
            "quantity_delta": quantity_delta,
            "expected_quantity": position.expected_quantity,
            "source_type": movement.source_type,
            "source_id": movement.source_id,
        },
        reason=reason.strip(),
        request_id=request_id,
    )
    return movement, True


@transaction.atomic
def reverse_movement(
    *,
    movement: InventoryMovement,
    actor: User,
    reason: str,
    request_id: str = "",
) -> tuple[InventoryMovement, bool]:
    require_role(actor, INVENTORY_ROLES)
    original = (
        InventoryMovement.objects.select_for_update()
        .select_related("item", "baseline_batch")
        .get(pk=movement.pk)
    )
    if hasattr(original, "reversal"):
        return original.reversal, False
    position = InventoryPosition.objects.select_for_update().get(item=original.item)
    if position.latest_batch_id != original.baseline_batch_id:
        raise DomainError(
            "MOVEMENT_ALREADY_BASELINED",
            "새 PMS 기준 재고에 이미 흡수된 이벤트는 현재 원장에서 취소할 수 없습니다.",
        )
    reversal = InventoryMovement.objects.create(
        item=original.item,
        baseline_batch=original.baseline_batch,
        event_type=InventoryMovement.EventType.REVERSAL,
        quantity_delta=-original.quantity_delta,
        source_type="REVERSAL",
        source_id=str(original.id),
        idempotency_key=f"reversal:{original.id}",
        reason=reason.strip(),
        reversed_movement=original,
        occurred_at=timezone.now(),
        recorded_by=actor,
    )
    position.pending_delta -= original.quantity_delta
    position.expected_quantity = position.pms_quantity + position.pending_delta
    position.save(update_fields=["pending_delta", "expected_quantity", "updated_at"])
    AuditLog.objects.create(
        actor=actor,
        action="INVENTORY_MOVEMENT_REVERSED",
        aggregate_type="InventoryMovement",
        aggregate_id=str(reversal.id),
        after={"reversed_movement_id": str(original.id)},
        reason=reason.strip(),
        request_id=request_id,
    )
    return reversal, True

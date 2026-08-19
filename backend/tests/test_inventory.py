from datetime import timedelta
from io import BytesIO

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook

from apps.inventory.models import InventoryItem, InventoryMovement, InventoryPosition
from apps.inventory.services import import_pms_snapshot, record_movement, reverse_movement
from apps.inventory.services.inventory import PmsRow
from apps.returns.models import ReturnItem, ReturnRequest, ReturnStatus


def pms_row(sku="ITEM-001", quantity=10, location="A-01", expiration="2027-12-31"):
    return PmsRow(
        sku=sku,
        product_name="테스트 상품",
        location=location,
        lot_expiration=expiration,
        quantity=quantity,
        line_number=2,
    )


def import_baseline(actor, *, digest="a" * 64, quantity=10, rows=None, snapshot_at=None):
    return import_pms_snapshot(
        warehouse="MAIN",
        source_name="pms.xlsx",
        content_sha256=digest,
        snapshot_at=snapshot_at or timezone.now(),
        rows=rows or [pms_row(quantity=quantity)],
        actor=actor,
        request_id="inventory-test",
    )


@pytest.mark.django_db
def test_pms_snapshot_is_inventory_baseline_and_duplicate_is_idempotent(warehouse_operator):
    first = import_baseline(warehouse_operator)
    replay = import_baseline(warehouse_operator)

    position = InventoryPosition.objects.get(item__sku="ITEM-001")
    assert first.created is True
    assert replay.created is False
    assert replay.batch == first.batch
    assert position.pms_quantity == 10
    assert position.pending_delta == 0
    assert position.expected_quantity == 10


@pytest.mark.django_db
def test_movement_updates_expected_without_overwriting_pms(warehouse_operator):
    import_baseline(warehouse_operator)
    item = InventoryItem.objects.get(sku="ITEM-001")

    movement, created = record_movement(
        item=item,
        event_type=InventoryMovement.EventType.INBOUND,
        quantity_delta=3,
        source_type="INBOUND_FILE",
        source_id="IN-001",
        idempotency_key="inbound-001",
        actor=warehouse_operator,
    )
    replay, replay_created = record_movement(
        item=item,
        event_type=InventoryMovement.EventType.INBOUND,
        quantity_delta=3,
        source_type="INBOUND_FILE",
        source_id="IN-001",
        idempotency_key="inbound-001",
        actor=warehouse_operator,
    )

    position = InventoryPosition.objects.get(item=item)
    assert created is True
    assert replay_created is False
    assert replay == movement
    assert position.pms_quantity == 10
    assert position.pending_delta == 3
    assert position.expected_quantity == 13


@pytest.mark.django_db
def test_next_pms_snapshot_reconciles_previous_expected_and_resets_delta(warehouse_operator):
    first = import_baseline(warehouse_operator, snapshot_at=timezone.now() - timedelta(hours=1))
    item = InventoryItem.objects.get(sku="ITEM-001")
    record_movement(
        item=item,
        event_type=InventoryMovement.EventType.OUTBOUND,
        quantity_delta=-2,
        source_type="MANUAL",
        source_id="OUT-001",
        idempotency_key="outbound-001",
        actor=warehouse_operator,
    )

    second = import_baseline(warehouse_operator, digest="b" * 64, quantity=7)

    line = second.batch.reconciliation_lines.get(item=item)
    position = InventoryPosition.objects.get(item=item)
    assert first.batch != second.batch
    assert line.previous_expected == 8
    assert line.imported_quantity == 7
    assert line.variance == -1
    assert second.discrepancy_count == 1
    assert position.pms_quantity == 7
    assert position.pending_delta == 0
    assert position.expected_quantity == 7


@pytest.mark.django_db
def test_full_snapshot_sets_missing_existing_key_to_zero(warehouse_operator):
    rows = [pms_row(), pms_row(sku="ITEM-002", quantity=4, location="B-01")]
    import_baseline(warehouse_operator, rows=rows)

    result = import_baseline(
        warehouse_operator,
        digest="c" * 64,
        rows=[pms_row(quantity=9)],
    )

    missing = InventoryPosition.objects.get(item__sku="ITEM-002")
    line = result.batch.reconciliation_lines.get(item__sku="ITEM-002")
    assert missing.expected_quantity == 0
    assert line.previous_expected == 4
    assert line.variance == -4


@pytest.mark.django_db
def test_ledger_is_append_only_and_reversal_restores_position(warehouse_operator):
    import_baseline(warehouse_operator)
    item = InventoryItem.objects.get(sku="ITEM-001")
    movement, _ = record_movement(
        item=item,
        event_type=InventoryMovement.EventType.ADJUSTMENT,
        quantity_delta=-3,
        source_type="MANUAL",
        source_id="COUNT-001",
        idempotency_key="adjustment-001",
        actor=warehouse_operator,
        reason="실사 조정",
    )

    movement.reason = "수정 시도"
    with pytest.raises(ValidationError):
        movement.save()
    with pytest.raises(RuntimeError):
        InventoryMovement.objects.filter(pk=movement.pk).update(reason="수정")
    with pytest.raises(ValidationError):
        movement.delete()

    reversal, created = reverse_movement(
        movement=movement,
        actor=warehouse_operator,
        reason="문서 입력 오류",
    )
    assert created is True
    assert reversal.quantity_delta == 3
    assert InventoryPosition.objects.get(item=item).expected_quantity == 10


def make_xlsx() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["상품코드", "상품명", "PMS 로케이션", "유통기한", "PMS 수량"])
    sheet.append(["ITEM-001", "테스트 상품", "A-01", "2027-12-31", 10])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


@pytest.mark.django_db
def test_pms_upload_ui_creates_baseline(client, warehouse_operator):
    client.force_login(warehouse_operator)
    response = client.post(
        reverse("inventory:pms-import"),
        {
            "warehouse": "MAIN",
            "snapshot_at": timezone.localtime().strftime("%Y-%m-%dT%H:%M"),
            "file": SimpleUploadedFile(
                "pms.xlsx",
                make_xlsx(),
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
        },
    )

    assert response.status_code == 302
    assert response["Location"] == reverse("inventory:dashboard")
    assert InventoryPosition.objects.get(item__sku="ITEM-001").expected_quantity == 10


@pytest.mark.django_db
def test_cs_operator_cannot_access_inventory(client, operator):
    client.force_login(operator)
    assert client.get(reverse("inventory:dashboard")).status_code == 403


@pytest.mark.django_db
def test_inspected_return_can_be_restocked_once(
    client, warehouse_operator, customer, order_bundle
):
    _, identity = customer
    order, order_item, _ = order_bundle
    import_baseline(warehouse_operator)
    return_request = ReturnRequest.objects.create(
        order=order,
        customer_identity=identity,
        status=ReturnStatus.INSPECTED,
        idempotency_key="return-for-restock",
        request_hash="d" * 64,
        reason="테스트 반품",
    )
    ReturnItem.objects.create(
        return_request=return_request,
        order_item=order_item,
        quantity=2,
        reason_code="DAMAGED_BOX",
    )
    client.force_login(warehouse_operator)
    url = reverse("inventory:return-restock", args=[return_request.id])
    payload = {
        "warehouse": "MAIN",
        "location": "A-01",
        "lot_expiration": "2027-12-31",
        "reason": "검수 정상",
    }

    first = client.post(url, payload)
    second = client.post(url, payload)

    assert first.status_code == 302
    assert second.status_code == 302
    assert InventoryMovement.objects.filter(event_type="RETURN_RESTOCK").count() == 1
    assert InventoryPosition.objects.get(item__sku="ITEM-001").expected_quantity == 12

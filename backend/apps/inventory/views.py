from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.expiry.services import record_inbound_expiry_observation
from apps.inventory.forms import (
    InboundUploadForm,
    ManualMovementForm,
    PmsUploadForm,
    ReturnRestockForm,
)
from apps.inventory.models import (
    InventoryItem,
    InventoryMovement,
    InventoryPosition,
    PmsImportBatch,
    PmsReconciliationLine,
)
from apps.inventory.services import import_pms_snapshot, record_movement, reverse_movement
from apps.inventory.uploads import parse_inventory_upload
from apps.returns.models import ReturnRequest, ReturnStatus
from common.errors import DomainError
from common.run_history import append_history

INVENTORY_ROLES = {User.Role.WAREHOUSE, User.Role.ADMIN}
RESTOCKABLE_STATUSES = {
    ReturnStatus.INSPECTED,
    ReturnStatus.REFUND_PENDING,
    ReturnStatus.COMPLETED,
}


def _can_inventory(user: User) -> bool:
    return user.is_superuser or user.role in INVENTORY_ROLES


def _request_id(request) -> str:
    return getattr(request, "request_id", "") or request.headers.get("X-Request-ID", "")


def _clean_key(value: str) -> str:
    return (value or "").strip()


@login_required
def dashboard(request):
    if not _can_inventory(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    positions = InventoryPosition.objects.select_related("item", "latest_batch")
    totals = positions.aggregate(expected=Sum("expected_quantity"), pms=Sum("pms_quantity"))
    latest_batch = PmsImportBatch.objects.first()
    discrepancies = PmsReconciliationLine.objects.select_related("item", "batch").exclude(
        variance=0
    )
    if latest_batch:
        discrepancies = discrepancies.filter(batch=latest_batch)
    context = {
        "position_count": positions.count(),
        "expected_total": totals["expected"] or 0,
        "pms_total": totals["pms"] or 0,
        "pending_count": positions.exclude(pending_delta=0).count(),
        "negative_count": positions.filter(expected_quantity__lt=0).count(),
        "latest_batch": latest_batch,
        "discrepancies": discrepancies[:20],
        "recent_movements": InventoryMovement.objects.select_related("item", "recorded_by")[:12],
    }
    return render(request, "inventory/dashboard.html", context)


@login_required
def lookup(request):
    if not _can_inventory(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    positions = InventoryPosition.objects.select_related("item", "latest_batch")
    query = _clean_key(request.GET.get("q", ""))
    warehouse = _clean_key(request.GET.get("warehouse", ""))
    location = _clean_key(request.GET.get("location", ""))
    if query:
        positions = positions.filter(
            Q(item__sku__icontains=query) | Q(item__product_name__icontains=query)
        )
    if warehouse:
        positions = positions.filter(item__warehouse__icontains=warehouse)
    if location:
        positions = positions.filter(item__location__icontains=location)
    return render(
        request,
        "inventory/lookup.html",
        {"positions": positions[:500], "q": query, "warehouse": warehouse, "location": location},
    )


@login_required
def ledger(request):
    if not _can_inventory(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    movements = InventoryMovement.objects.select_related("item", "recorded_by", "baseline_batch")
    query = _clean_key(request.GET.get("q", ""))
    event_type = _clean_key(request.GET.get("event_type", ""))
    if query:
        movements = movements.filter(
            Q(item__sku__icontains=query)
            | Q(item__product_name__icontains=query)
            | Q(source_id__icontains=query)
        )
    if event_type:
        movements = movements.filter(event_type=event_type)
    return render(
        request,
        "inventory/ledger.html",
        {
            "movements": movements[:500],
            "q": query,
            "event_type": event_type,
            "event_choices": InventoryMovement.EventType.choices,
        },
    )


@login_required
def pms_import(request):
    if not _can_inventory(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    form = PmsUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        try:
            parsed = parse_inventory_upload(upload)
            result = import_pms_snapshot(
                warehouse=form.cleaned_data["warehouse"],
                source_name=upload.name,
                content_sha256=parsed.content_sha256,
                snapshot_at=form.cleaned_data["snapshot_at"],
                rows=parsed.rows,
                actor=request.user,
                request_id=_request_id(request),
            )
        except DomainError as exc:
            messages.error(request, f"{exc.code}: {exc.message}")
        else:
            if result.created:
                append_history(
                    action="IMPORT_PMS_SNAPSHOT",
                    status="SUCCEEDED",
                    summary=(
                        f"PMS {result.batch.row_count}행 반영, "
                        f"차이 {result.discrepancy_count}건"
                    ),
                    entity_id=str(result.batch.id),
                    request_id=_request_id(request),
                    module="inventory",
                )
                messages.success(
                    request,
                    (
                        f"PMS 기준 재고 {result.batch.row_count}행을 반영했습니다. "
                        f"대조 차이 {result.discrepancy_count}건입니다."
                    ),
                )
            else:
                messages.info(request, "같은 파일이 이미 반영되어 중복 처리를 건너뛰었습니다.")
            return redirect("inventory:dashboard")
    return render(request, "inventory/pms_import.html", {"form": form})


@login_required
def inbound_import(request):
    if not _can_inventory(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    form = InboundUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        try:
            parsed = parse_inventory_upload(upload, inbound_only=True)
            created_count = 0
            with transaction.atomic():
                for row in parsed.rows:
                    item = InventoryItem.objects.filter(
                        warehouse=form.cleaned_data["warehouse"].strip(),
                        sku=row.sku.strip(),
                        location=row.location.strip(),
                        lot_expiration=row.lot_expiration.strip(),
                    ).first()
                    if item is None:
                        raise DomainError(
                            "PMS_STOCK_KEY_NOT_FOUND",
                            (
                                f"{row.line_number}행 재고키가 PMS 기준 재고에 없습니다: "
                                f"{row.sku}/{row.location}/{row.lot_expiration}"
                            ),
                        )
                    _, created = record_movement(
                        item=item,
                        event_type=InventoryMovement.EventType.INBOUND,
                        quantity_delta=row.quantity,
                        source_type="INBOUND_FILE",
                        source_id=f"{upload.name}:{row.line_number}",
                        idempotency_key=f"inbound:{parsed.content_sha256}:{row.line_number}",
                        actor=request.user,
                        reason="입고 대조 결과 일치 행 반영",
                        request_id=_request_id(request),
                    )
                    record_inbound_expiry_observation(
                        item=item,
                        received_on=row.received_on,
                        source_name=upload.name,
                        source_row=row.line_number,
                        source_sha256=parsed.content_sha256,
                        quantity=row.quantity,
                        actor=request.user,
                    )
                    created_count += int(created)
        except DomainError as exc:
            messages.error(request, f"{exc.code}: {exc.message}")
        else:
            append_history(
                action="IMPORT_INBOUND_RESULT",
                status="SUCCEEDED",
                summary=f"입고 대조 결과 {created_count}건을 재고 원장에 반영",
                request_id=_request_id(request),
                module="inventory",
            )
            messages.success(request, f"입고 이벤트 {created_count}건을 원장에 반영했습니다.")
            return redirect("inventory:ledger")
    return render(request, "inventory/inbound_import.html", {"form": form})


@login_required
def manual_movement(request):
    if not _can_inventory(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    form = ManualMovementForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        item = InventoryItem.objects.filter(
            warehouse=data["warehouse"].strip(),
            sku=data["sku"].strip(),
            location=data["location"].strip(),
            lot_expiration=data["lot_expiration"].strip(),
        ).first()
        if item is None:
            messages.error(request, "PMS 기준 재고에서 해당 재고키를 찾지 못했습니다.")
        else:
            try:
                movement, _ = record_movement(
                    item=item,
                    event_type=data["event_type"],
                    quantity_delta=data["quantity_delta"],
                    source_type="MANUAL",
                    source_id=data["source_id"].strip(),
                    idempotency_key=f"manual:{uuid4()}",
                    actor=request.user,
                    reason=data["reason"],
                    request_id=_request_id(request),
                )
            except DomainError as exc:
                messages.error(request, f"{exc.code}: {exc.message}")
            else:
                messages.success(request, "재고 이벤트를 원장에 기록했습니다.")
                return redirect("inventory:ledger")
    return render(request, "inventory/manual_movement.html", {"form": form})


@require_POST
@login_required
def reverse_movement_view(request, movement_id):
    if not _can_inventory(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    movement = get_object_or_404(InventoryMovement, pk=movement_id)
    reason = _clean_key(request.POST.get("reason", ""))
    if not reason:
        messages.error(request, "취소 사유를 입력해 주세요.")
    else:
        try:
            _, created = reverse_movement(
                movement=movement,
                actor=request.user,
                reason=reason,
                request_id=_request_id(request),
            )
        except DomainError as exc:
            messages.error(request, f"{exc.code}: {exc.message}")
        else:
            messages.success(
                request,
                "취소 분개를 기록했습니다." if created else "이미 취소된 이벤트입니다.",
            )
    return redirect("inventory:ledger")


@login_required
def return_restock(request, return_id):
    if not _can_inventory(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    return_request = get_object_or_404(
        ReturnRequest.objects.prefetch_related("items__order_item"),
        pk=return_id,
    )
    if return_request.status not in RESTOCKABLE_STATUSES:
        return HttpResponseForbidden("검수가 완료된 반품만 재입고할 수 있습니다.")
    form = ReturnRestockForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            created_count = 0
            with transaction.atomic():
                for return_item in return_request.items.all():
                    order_item = return_item.order_item
                    item = InventoryItem.objects.filter(
                        warehouse=data["warehouse"].strip(),
                        sku=order_item.external_item_id.strip(),
                        location=data["location"].strip(),
                        lot_expiration=data["lot_expiration"].strip(),
                    ).first()
                    if item is None:
                        raise DomainError(
                            "PMS_STOCK_KEY_NOT_FOUND",
                            (
                                f"PMS 기준 재고에 {order_item.external_item_id}/"
                                f"{data['location']} 재고키가 없습니다."
                            ),
                        )
                    _, created = record_movement(
                        item=item,
                        event_type=InventoryMovement.EventType.RETURN_RESTOCK,
                        quantity_delta=return_item.quantity,
                        source_type="RETURN",
                        source_id=f"{return_request.id}:{return_item.id}",
                        idempotency_key=f"return-restock:{return_request.id}:{return_item.id}",
                        actor=request.user,
                        reason=data["reason"],
                        request_id=_request_id(request),
                    )
                    created_count += int(created)
        except DomainError as exc:
            messages.error(request, f"{exc.code}: {exc.message}")
        else:
            messages.success(
                request,
                f"반품 재입고 이벤트 {created_count}건을 원장에 반영했습니다.",
            )
            return redirect("returns-operations:detail", return_id=return_request.id)
    return render(
        request,
        "inventory/return_restock.html",
        {"form": form, "return_request": return_request},
    )

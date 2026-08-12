from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from django.db import transaction
from django.db.models import Sum

from apps.accounts.models import CustomerIdentity, User
from apps.audit.models import AuditLog
from apps.orders.models import Order, OrderItem
from apps.outbox.services import enqueue
from apps.returns.models import ReturnItem, ReturnRequest, ReturnStatus, ReturnStatusHistory
from common.errors import DomainError, IdempotencyConflict
from common.hashing import stable_request_hash


@dataclass(frozen=True)
class ReturnItemInput:
    order_item_id: UUID
    quantity: int
    reason_code: str


@dataclass(frozen=True)
class ReturnCreationResult:
    return_request: ReturnRequest
    is_replay: bool


def create_return(
    *,
    customer_identity_id: int,
    order_id: UUID,
    items: list[ReturnItemInput],
    idempotency_key: str,
    reason: str = "",
    actor: User | None = None,
    request_id: str = "",
) -> ReturnCreationResult:
    if not items:
        raise DomainError("RETURN_ITEMS_REQUIRED", "At least one return item is required.")
    if (
        not isinstance(idempotency_key, str)
        or not idempotency_key.strip()
        or len(idempotency_key) > 120
    ):
        raise DomainError(
            "INVALID_IDEMPOTENCY_KEY",
            "Idempotency key must contain between 1 and 120 non-whitespace characters.",
        )
    if len({item.order_item_id for item in items}) != len(items):
        raise DomainError("DUPLICATE_RETURN_ITEM", "Each order item may appear only once.")
    if any(item.quantity < 1 for item in items):
        raise DomainError("INVALID_RETURN_QUANTITY", "Return quantity must be at least one.")
    if any(not item.reason_code or len(item.reason_code) > 50 for item in items):
        raise DomainError(
            "INVALID_RETURN_REASON_CODE",
            "Return reason code must contain between 1 and 50 characters.",
        )

    payload = {
        "order_id": str(order_id),
        "items": sorted(
            [
                {
                    "order_item_id": str(item.order_item_id),
                    "quantity": item.quantity,
                    "reason_code": item.reason_code,
                }
                for item in items
            ],
            key=lambda item: item["order_item_id"],
        ),
        "reason": reason,
    }
    request_hash = stable_request_hash(payload)

    with transaction.atomic():
        # The idempotency key is scoped to the customer, so the customer row is the lock root.
        customer_identity = CustomerIdentity.objects.select_for_update().get(
            pk=customer_identity_id
        )
        if customer_identity.verified_at is None:
            raise DomainError(
                "CUSTOMER_IDENTITY_NOT_VERIFIED",
                "Customer identity must be verified before creating a return.",
            )
        existing = ReturnRequest.objects.filter(
            customer_identity_id=customer_identity_id,
            idempotency_key=idempotency_key,
        ).first()
        if existing:
            if existing.request_hash != request_hash:
                raise IdempotencyConflict()
            return ReturnCreationResult(existing, is_replay=True)

        order = Order.objects.select_for_update().get(pk=order_id)
        if order.customer_identity_id != customer_identity.pk:
            raise DomainError("ORDER_NOT_OWNED", "The order does not belong to this customer.")

        requested_ids = [item.order_item_id for item in items]
        locked_items = {
            item.id: item
            for item in OrderItem.objects.select_for_update()
            .filter(order_id=order_id, id__in=requested_ids)
            .order_by("id")
        }
        if len(locked_items) != len(requested_ids):
            raise DomainError("ORDER_ITEM_NOT_FOUND", "One or more order items were not found.")

        expected_refund = Decimal("0")
        for item_input in items:
            order_item = locked_items[item_input.order_item_id]
            reserved = (
                ReturnItem.objects.filter(order_item=order_item)
                .exclude(return_request__status__in=(ReturnStatus.CANCELLED, ReturnStatus.REJECTED))
                .aggregate(total=Sum("quantity"))["total"]
                or 0
            )
            available = order_item.ordered_quantity - order_item.cancelled_quantity - reserved
            if item_input.quantity > available:
                raise DomainError(
                    "RETURN_QUANTITY_EXCEEDED",
                    "Requested return quantity exceeds the remaining quantity.",
                    details={
                        "order_item_id": str(order_item.id),
                        "requested": item_input.quantity,
                        "available": available,
                    },
                )
            unit_paid = order_item.paid_amount / order_item.ordered_quantity
            expected_refund += unit_paid * item_input.quantity

        expected_refund = expected_refund.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return_request = ReturnRequest.objects.create(
            order=order,
            customer_identity=customer_identity,
            status=ReturnStatus.REQUESTED,
            reason=reason,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            expected_refund_amount=expected_refund,
        )
        ReturnItem.objects.bulk_create(
            [
                ReturnItem(
                    return_request=return_request,
                    order_item=locked_items[item.order_item_id],
                    quantity=item.quantity,
                    reason_code=item.reason_code,
                )
                for item in items
            ]
        )
        ReturnStatusHistory.objects.create(
            return_request=return_request,
            from_status="",
            to_status=ReturnStatus.REQUESTED,
            actor=actor,
            reason="return created",
        )
        AuditLog.objects.create(
            actor=actor,
            action="RETURN_CREATED",
            aggregate_type="ReturnRequest",
            aggregate_id=str(return_request.id),
            after={
                "status": ReturnStatus.REQUESTED,
                "expected_refund_amount": str(expected_refund),
            },
            reason=reason,
            request_id=request_id,
        )
        enqueue(
            topic="return.created",
            aggregate_type="ReturnRequest",
            aggregate_id=str(return_request.id),
            dedupe_key=f"return.created:{return_request.id}",
            payload={"return_id": str(return_request.id)},
        )
        return ReturnCreationResult(return_request, is_replay=False)

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.db.models import Sum

from apps.accounts.authorization import require_role
from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.integrations.ports import PaymentAdapter, PaymentRefundResult, PaymentRefundStatus
from apps.orders.models import Payment
from apps.outbox.services import enqueue
from apps.refunds.models import Refund
from apps.refunds.services.calculator import (
    FORMULA_VERSION,
    RefundBreakdown,
    RefundInputs,
    calculate_refund,
)
from apps.returns.models import ReturnRequest, ReturnStatus
from apps.returns.services.state_machine import complete_return_as_system
from common.errors import DomainError, IdempotencyConflict
from common.hashing import stable_request_hash


@dataclass(frozen=True)
class RefundRequestResult:
    refund: Refund
    is_replay: bool


@transaction.atomic
def request_refund(
    *,
    return_id: UUID,
    payment_id: UUID,
    breakdown: RefundBreakdown,
    idempotency_key: str,
    actor: User | None,
    request_id: str = "",
) -> RefundRequestResult:
    require_role(actor, {User.Role.FINANCE, User.Role.ADMIN})
    if (
        not isinstance(idempotency_key, str)
        or not idempotency_key.strip()
        or len(idempotency_key) > 120
    ):
        raise DomainError(
            "INVALID_IDEMPOTENCY_KEY",
            "Idempotency key must contain between 1 and 120 non-whitespace characters.",
        )
    payload = {
        "return_id": str(return_id),
        "payment_id": str(payment_id),
        "amount": str(breakdown.refund_amount),
        "formula_version": breakdown.formula_version,
        "calculation_snapshot": breakdown.snapshot(),
    }
    request_hash = stable_request_hash(payload)
    return_request = ReturnRequest.objects.select_for_update().get(pk=return_id)
    payment = Payment.objects.select_for_update().get(pk=payment_id)
    if payment.order_id != return_request.order_id:
        raise DomainError(
            "PAYMENT_ORDER_MISMATCH",
            "Payment and return belong to different orders.",
        )

    existing = Refund.objects.filter(payment_id=payment_id, idempotency_key=idempotency_key).first()
    if existing:
        if existing.request_hash != request_hash:
            raise IdempotencyConflict()
        return RefundRequestResult(existing, is_replay=True)

    if return_request.status != ReturnStatus.REFUND_PENDING:
        raise DomainError(
            "RETURN_NOT_REFUNDABLE",
            "The return must be in REFUND_PENDING before a refund is requested.",
        )
    if return_request.approved_refund_amount is None:
        raise DomainError(
            "APPROVED_REFUND_AMOUNT_REQUIRED",
            "The return does not have an approved refund amount.",
        )

    canonical_breakdown = calculate_refund(
        RefundInputs(
            item_list_amount=breakdown.item_list_amount,
            allocated_discount=breakdown.allocated_discount,
            shipping_deduction=breakdown.shipping_deduction,
            other_deduction=breakdown.other_deduction,
        )
    )
    if breakdown.formula_version != FORMULA_VERSION or breakdown != canonical_breakdown:
        raise DomainError(
            "INVALID_REFUND_BREAKDOWN",
            "The refund breakdown was not produced by the active formula.",
        )

    reserved_amount = (
        Refund.objects.filter(
            payment=payment,
            status__in=(
                Refund.Status.PENDING,
                Refund.Status.PROCESSING,
                Refund.Status.RETRY_WAIT,
                Refund.Status.UNKNOWN,
            ),
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0")
    )
    available = payment.paid_amount - payment.refunded_amount - reserved_amount
    if breakdown.refund_amount <= 0:
        raise DomainError("REFUND_AMOUNT_ZERO", "Refund amount must be greater than zero.")
    if breakdown.refund_amount > available:
        raise DomainError(
            "REFUND_AMOUNT_EXCEEDED",
            "Refund amount exceeds the remaining payment amount.",
            details={"requested": str(breakdown.refund_amount), "available": str(available)},
        )

    allocated_for_return = (
        Refund.objects.filter(
            return_request=return_request,
            status__in=(
                Refund.Status.PENDING,
                Refund.Status.PROCESSING,
                Refund.Status.RETRY_WAIT,
                Refund.Status.UNKNOWN,
                Refund.Status.SUCCEEDED,
            ),
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0")
    )
    available_for_return = return_request.approved_refund_amount - allocated_for_return
    if breakdown.refund_amount > available_for_return:
        raise DomainError(
            "RETURN_REFUND_AMOUNT_EXCEEDED",
            "Refund amount exceeds the remaining approved amount for this return.",
            details={
                "requested": str(breakdown.refund_amount),
                "available": str(available_for_return),
                "approved": str(return_request.approved_refund_amount),
            },
        )

    refund = Refund.objects.create(
        return_request=return_request,
        payment=payment,
        amount=breakdown.refund_amount,
        formula_version=breakdown.formula_version,
        calculation_snapshot=breakdown.snapshot(),
        idempotency_key=idempotency_key,
        request_hash=request_hash,
    )
    AuditLog.objects.create(
        actor=actor,
        action="REFUND_REQUESTED",
        aggregate_type="Refund",
        aggregate_id=str(refund.id),
        after={"status": Refund.Status.PENDING, "amount": str(refund.amount)},
        request_id=request_id,
    )
    enqueue(
        topic="refund.requested",
        aggregate_type="Refund",
        aggregate_id=str(refund.id),
        dedupe_key=f"refund.requested:{refund.id}",
        payload={"refund_id": str(refund.id)},
    )
    return RefundRequestResult(refund, is_replay=False)


def _record_non_success_result(*, refund_id: str | UUID, result: PaymentRefundResult) -> Refund:
    try:
        provider_status = PaymentRefundStatus(result.status)
    except (TypeError, ValueError):
        provider_status = PaymentRefundStatus.UNKNOWN

    refund_status = (
        Refund.Status.FAILED
        if provider_status == PaymentRefundStatus.FAILED
        else Refund.Status.UNKNOWN
    )
    with transaction.atomic():
        refund = Refund.objects.select_for_update().get(pk=refund_id)
        if refund.status == Refund.Status.SUCCEEDED:
            return refund
        before_status = refund.status
        refund.status = refund_status
        refund.provider_reference = result.provider_reference
        refund.save(update_fields=("status", "provider_reference", "updated_at"))
        AuditLog.objects.create(
            action=(
                "REFUND_FAILED"
                if refund_status == Refund.Status.FAILED
                else "REFUND_RESULT_UNKNOWN"
            ),
            aggregate_type="Refund",
            aggregate_id=str(refund.id),
            before={"status": before_status},
            after={
                "status": refund_status,
                "provider_status": str(result.status),
                "provider_reference": result.provider_reference,
            },
        )
        return refund


def execute_refund(*, refund_id: str | UUID, adapter: PaymentAdapter) -> Refund:
    with transaction.atomic():
        refund = Refund.objects.select_for_update().select_related("payment").get(pk=refund_id)
        if refund.status == Refund.Status.SUCCEEDED:
            return refund
        if refund.status == Refund.Status.FAILED:
            raise DomainError(
                "REFUND_PERMANENTLY_FAILED",
                "A failed refund requires manual review.",
            )
        refund.status = Refund.Status.PROCESSING
        refund.save(update_fields=("status", "updated_at"))
        external_payment_id = refund.payment.external_payment_id
        amount = refund.amount
        idempotency_key = refund.idempotency_key

    try:
        result = adapter.refund(
            external_payment_id=external_payment_id,
            amount=amount,
            idempotency_key=idempotency_key,
        )
    except Exception:
        Refund.objects.filter(pk=refund_id, status=Refund.Status.PROCESSING).update(
            status=Refund.Status.RETRY_WAIT
        )
        raise

    try:
        provider_status = PaymentRefundStatus(result.status)
    except (TypeError, ValueError):
        provider_status = PaymentRefundStatus.UNKNOWN
    if provider_status != PaymentRefundStatus.SUCCEEDED:
        return _record_non_success_result(refund_id=refund_id, result=result)

    with transaction.atomic():
        refund = Refund.objects.select_for_update().get(pk=refund_id)
        if refund.status == Refund.Status.SUCCEEDED:
            return refund
        payment = Payment.objects.select_for_update().get(pk=refund.payment_id)
        if payment.refunded_amount + refund.amount > payment.paid_amount:
            raise DomainError("REFUND_AMOUNT_EXCEEDED", "Refund would exceed the paid amount.")

        payment.refunded_amount += refund.amount
        payment.status = (
            Payment.Status.REFUNDED
            if payment.refunded_amount == payment.paid_amount
            else Payment.Status.PARTIALLY_REFUNDED
        )
        payment.save(update_fields=("refunded_amount", "status", "updated_at"))

        refund.status = Refund.Status.SUCCEEDED
        refund.provider_reference = result.provider_reference
        refund.save(update_fields=("status", "provider_reference", "updated_at"))

        return_request = ReturnRequest.objects.select_for_update().get(pk=refund.return_request_id)
        succeeded_total = (
            Refund.objects.filter(
                return_request=return_request,
                status=Refund.Status.SUCCEEDED,
            ).aggregate(total=Sum("amount"))["total"]
            or Decimal("0")
        )
        return_request.final_refund_amount = succeeded_total
        return_request.save(update_fields=("final_refund_amount", "updated_at"))

        has_open_refund = Refund.objects.filter(
            return_request=return_request,
            status__in=(
                Refund.Status.PENDING,
                Refund.Status.PROCESSING,
                Refund.Status.RETRY_WAIT,
                Refund.Status.UNKNOWN,
            ),
        ).exists()
        approved_amount = return_request.approved_refund_amount
        if (
            approved_amount is not None
            and succeeded_total == approved_amount
            and not has_open_refund
            and return_request.status == ReturnStatus.REFUND_PENDING
        ):
            complete_return_as_system(
                return_id=return_request.id,
                reason="approved refund amount fully succeeded",
            )

        AuditLog.objects.create(
            action="REFUND_SUCCEEDED",
            aggregate_type="Refund",
            aggregate_id=str(refund.id),
            before={"status": Refund.Status.PROCESSING},
            after={
                "status": Refund.Status.SUCCEEDED,
                "provider_reference": result.provider_reference,
            },
        )
        return refund

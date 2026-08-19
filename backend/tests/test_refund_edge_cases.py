from decimal import Decimal

import pytest
from django.utils import timezone

from apps.integrations.mock import MockPaymentAdapter
from apps.integrations.ports import PaymentRefundResult, PaymentRefundStatus
from apps.orders.models import Order, Payment
from apps.refunds.models import Refund
from apps.refunds.services import (
    RefundBreakdown,
    RefundInputs,
    calculate_refund,
    execute_refund,
    request_refund,
)
from apps.returns.models import ReturnStatus
from apps.returns.services import ReturnItemInput, create_return, transition_return
from common.errors import DomainError, IdempotencyConflict

pytestmark = pytest.mark.django_db


def create_refund_ready_return(
    *,
    identity,
    order,
    item,
    cs_operator,
    warehouse_operator,
    finance_operator,
    approved_amount=Decimal("9000"),
):
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="refund-edge-return",
    ).return_request
    for status, actor in (
        (ReturnStatus.APPROVED, cs_operator),
        (ReturnStatus.PICKUP_REQUESTED, cs_operator),
        (ReturnStatus.RECEIVED, warehouse_operator),
        (ReturnStatus.INSPECTED, warehouse_operator),
    ):
        transition_return(
            return_id=return_request.id,
            to_status=status,
            actor=actor,
            reason="test setup",
        )
    return transition_return(
        return_id=return_request.id,
        to_status=ReturnStatus.REFUND_PENDING,
        actor=finance_operator,
        reason="refund approved",
        approved_refund_amount=approved_amount,
    )


@pytest.fixture
def refund_ready(customer, operator, warehouse_operator, finance_operator, order_bundle):
    _, identity = customer
    order, item, payment = order_bundle
    return_request = create_refund_ready_return(
        identity=identity,
        order=order,
        item=item,
        cs_operator=operator,
        warehouse_operator=warehouse_operator,
        finance_operator=finance_operator,
    )
    return return_request, payment


def test_refund_idempotency_key_rejects_different_payload(refund_ready, finance_operator):
    return_request, payment = refund_ready
    request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("4000"))),
        idempotency_key="same-refund-key",
        actor=finance_operator,
    )

    with pytest.raises(IdempotencyConflict):
        request_refund(
            return_id=return_request.id,
            payment_id=payment.id,
            breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("5000"))),
            idempotency_key="same-refund-key",
            actor=finance_operator,
        )


def test_refund_execution_replay_does_not_double_refund(refund_ready, finance_operator):
    return_request, payment = refund_ready
    refund = request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("9000"))),
        idempotency_key="execute-twice",
        actor=finance_operator,
    ).refund

    execute_refund(refund_id=refund.id, adapter=MockPaymentAdapter())
    execute_refund(refund_id=refund.id, adapter=MockPaymentAdapter())

    payment.refresh_from_db()
    return_request.refresh_from_db()
    assert payment.refunded_amount == Decimal("9000.00")
    assert return_request.final_refund_amount == Decimal("9000.00")
    assert return_request.status == ReturnStatus.COMPLETED


class FailedPaymentAdapter:
    def refund(self, *, external_payment_id, amount, idempotency_key):
        return PaymentRefundResult(
            provider_reference=f"failed-{idempotency_key}",
            status=PaymentRefundStatus.FAILED,
        )


def test_failed_refund_can_be_replaced_without_changing_payment(refund_ready, finance_operator):
    return_request, payment = refund_ready
    failed = request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("9000"))),
        idempotency_key="failed-refund",
        actor=finance_operator,
    ).refund
    failed = execute_refund(refund_id=failed.id, adapter=FailedPaymentAdapter())

    payment.refresh_from_db()
    assert failed.status == Refund.Status.FAILED
    assert payment.refunded_amount == Decimal("0.00")

    replacement = request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("9000"))),
        idempotency_key="replacement-refund",
        actor=finance_operator,
    ).refund
    execute_refund(refund_id=replacement.id, adapter=MockPaymentAdapter())

    payment.refresh_from_db()
    return_request.refresh_from_db()
    assert payment.refunded_amount == Decimal("9000.00")
    assert return_request.status == ReturnStatus.COMPLETED


class ExplodingPaymentAdapter:
    def refund(self, *, external_payment_id, amount, idempotency_key):
        raise RuntimeError("temporary provider outage")


def test_provider_exception_moves_refund_to_retry_wait(refund_ready, finance_operator):
    return_request, payment = refund_ready
    refund = request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("9000"))),
        idempotency_key="provider-exception",
        actor=finance_operator,
    ).refund

    with pytest.raises(RuntimeError, match="temporary provider outage"):
        execute_refund(refund_id=refund.id, adapter=ExplodingPaymentAdapter())

    refund.refresh_from_db()
    payment.refresh_from_db()
    assert refund.status == Refund.Status.RETRY_WAIT
    assert payment.refunded_amount == Decimal("0.00")


def test_refund_rejects_fabricated_breakdown(refund_ready, finance_operator):
    return_request, payment = refund_ready
    fabricated = RefundBreakdown(
        formula_version="draft-v1",
        item_list_amount=Decimal("9000.00"),
        allocated_discount=Decimal("0.00"),
        shipping_deduction=Decimal("0.00"),
        other_deduction=Decimal("0.00"),
        refund_amount=Decimal("8999.00"),
    )

    with pytest.raises(DomainError) as error:
        request_refund(
            return_id=return_request.id,
            payment_id=payment.id,
            breakdown=fabricated,
            idempotency_key="fabricated-breakdown",
            actor=finance_operator,
        )
    assert error.value.code == "INVALID_REFUND_BREAKDOWN"


def test_refund_cannot_exceed_remaining_payment_balance(refund_ready, finance_operator):
    return_request, payment = refund_ready
    Payment.objects.filter(pk=payment.pk).update(paid_amount=Decimal("8000"))

    with pytest.raises(DomainError) as error:
        request_refund(
            return_id=return_request.id,
            payment_id=payment.id,
            breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("9000"))),
            idempotency_key="payment-balance-cap",
            actor=finance_operator,
        )
    assert error.value.code == "REFUND_AMOUNT_EXCEEDED"


def test_refund_rejects_payment_from_another_order(
    customer,
    operator,
    warehouse_operator,
    finance_operator,
    order_bundle,
):
    _, identity = customer
    order, item, _ = order_bundle
    return_request = create_refund_ready_return(
        identity=identity,
        order=order,
        item=item,
        cs_operator=operator,
        warehouse_operator=warehouse_operator,
        finance_operator=finance_operator,
    )
    another_order = Order.objects.create(
        customer_identity=identity,
        external_order_id="ORDER-OTHER",
        ordered_at=timezone.now(),
    )
    another_payment = Payment.objects.create(
        order=another_order,
        provider="MOCK",
        external_payment_id="PAY-OTHER",
        paid_amount=Decimal("9000"),
    )

    with pytest.raises(DomainError) as error:
        request_refund(
            return_id=return_request.id,
            payment_id=another_payment.id,
            breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("9000"))),
            idempotency_key="wrong-payment",
            actor=finance_operator,
        )
    assert error.value.code == "PAYMENT_ORDER_MISMATCH"

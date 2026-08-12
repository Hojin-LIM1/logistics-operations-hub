from decimal import Decimal

import pytest

from apps.integrations.mock import MockPaymentAdapter
from apps.integrations.ports import PaymentRefundResult, PaymentRefundStatus
from apps.outbox.models import OutboxJob
from apps.refunds.models import Refund
from apps.refunds.services import RefundInputs, calculate_refund, execute_refund, request_refund
from apps.returns.models import ReturnStatus
from apps.returns.services import ReturnItemInput, create_return, transition_return
from common.errors import DomainError

pytestmark = pytest.mark.django_db


def move_to_refund_pending(
    return_request,
    *,
    cs_operator,
    warehouse_operator,
    finance_operator,
    approved_amount: Decimal,
):
    transitions = (
        (ReturnStatus.APPROVED, cs_operator),
        (ReturnStatus.PICKUP_REQUESTED, cs_operator),
        (ReturnStatus.RECEIVED, warehouse_operator),
        (ReturnStatus.INSPECTED, warehouse_operator),
    )
    for status, actor in transitions:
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


def test_refund_request_and_mock_execution(
    customer,
    operator,
    warehouse_operator,
    finance_operator,
    order_bundle,
):
    _, identity = customer
    order, item, payment = order_bundle
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="return-for-refund",
    ).return_request
    move_to_refund_pending(
        return_request,
        cs_operator=operator,
        warehouse_operator=warehouse_operator,
        finance_operator=finance_operator,
        approved_amount=Decimal("9000"),
    )
    breakdown = calculate_refund(RefundInputs(item_list_amount=Decimal("9000")))

    requested = request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=breakdown,
        idempotency_key="refund-key-1",
        actor=finance_operator,
    )
    replay = request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=breakdown,
        idempotency_key="refund-key-1",
        actor=finance_operator,
    )

    assert requested.is_replay is False
    assert replay.is_replay is True
    assert OutboxJob.objects.filter(topic="refund.requested").count() == 1

    completed = execute_refund(refund_id=requested.refund.id, adapter=MockPaymentAdapter())
    completed = Refund.objects.get(pk=completed.pk)
    payment.refresh_from_db()
    return_request.refresh_from_db()

    assert completed.status == Refund.Status.SUCCEEDED
    assert completed.provider_reference == "mock-refund-refund-key-1"
    assert payment.refunded_amount == Decimal("9000.00")
    assert return_request.final_refund_amount == Decimal("9000.00")
    assert return_request.status == ReturnStatus.COMPLETED

    replay_after_completion = request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=breakdown,
        idempotency_key="refund-key-1",
        actor=finance_operator,
    )
    assert replay_after_completion.is_replay is True


def test_pending_refund_reserves_approved_return_balance(
    customer,
    operator,
    warehouse_operator,
    finance_operator,
    order_bundle,
):
    _, identity = customer
    order, item, payment = order_bundle
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="return-reserve",
    ).return_request
    move_to_refund_pending(
        return_request,
        cs_operator=operator,
        warehouse_operator=warehouse_operator,
        finance_operator=finance_operator,
        approved_amount=Decimal("9000"),
    )

    first = calculate_refund(RefundInputs(item_list_amount=Decimal("7000")))
    request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=first,
        idempotency_key="refund-reserve-1",
        actor=finance_operator,
    )
    second = calculate_refund(RefundInputs(item_list_amount=Decimal("3000")))

    with pytest.raises(DomainError) as error:
        request_refund(
            return_id=return_request.id,
            payment_id=payment.id,
            breakdown=second,
            idempotency_key="refund-reserve-2",
            actor=finance_operator,
        )

    assert error.value.code == "RETURN_REFUND_AMOUNT_EXCEEDED"


def test_partial_refund_does_not_complete_until_approved_total_succeeds(
    customer,
    operator,
    warehouse_operator,
    finance_operator,
    order_bundle,
):
    _, identity = customer
    order, item, payment = order_bundle
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="return-partial-refund",
    ).return_request
    move_to_refund_pending(
        return_request,
        cs_operator=operator,
        warehouse_operator=warehouse_operator,
        finance_operator=finance_operator,
        approved_amount=Decimal("9000"),
    )

    first = request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("4000"))),
        idempotency_key="partial-1",
        actor=finance_operator,
    ).refund
    execute_refund(refund_id=first.id, adapter=MockPaymentAdapter())
    return_request.refresh_from_db()
    assert return_request.status == ReturnStatus.REFUND_PENDING
    assert return_request.final_refund_amount == Decimal("4000.00")

    second = request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("5000"))),
        idempotency_key="partial-2",
        actor=finance_operator,
    ).refund
    execute_refund(refund_id=second.id, adapter=MockPaymentAdapter())
    return_request.refresh_from_db()
    assert return_request.status == ReturnStatus.COMPLETED
    assert return_request.final_refund_amount == Decimal("9000.00")


class PendingPaymentAdapter:
    def refund(self, *, external_payment_id, amount, idempotency_key):
        return PaymentRefundResult(
            provider_reference=f"pending-{idempotency_key}",
            status=PaymentRefundStatus.PENDING,
        )


def test_pending_provider_result_never_changes_payment_balance(
    customer,
    operator,
    warehouse_operator,
    finance_operator,
    order_bundle,
):
    _, identity = customer
    order, item, payment = order_bundle
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="return-provider-pending",
    ).return_request
    move_to_refund_pending(
        return_request,
        cs_operator=operator,
        warehouse_operator=warehouse_operator,
        finance_operator=finance_operator,
        approved_amount=Decimal("9000"),
    )
    refund = request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("9000"))),
        idempotency_key="provider-pending",
        actor=finance_operator,
    ).refund

    result = execute_refund(refund_id=refund.id, adapter=PendingPaymentAdapter())
    payment.refresh_from_db()
    return_request.refresh_from_db()
    assert result.status == Refund.Status.UNKNOWN
    assert payment.refunded_amount == Decimal("0.00")
    assert return_request.status == ReturnStatus.REFUND_PENDING


def test_cs_operator_cannot_request_refund(
    customer,
    operator,
    warehouse_operator,
    finance_operator,
    order_bundle,
):
    _, identity = customer
    order, item, payment = order_bundle
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="return-refund-auth",
    ).return_request
    move_to_refund_pending(
        return_request,
        cs_operator=operator,
        warehouse_operator=warehouse_operator,
        finance_operator=finance_operator,
        approved_amount=Decimal("9000"),
    )

    with pytest.raises(DomainError) as error:
        request_refund(
            return_id=return_request.id,
            payment_id=payment.id,
            breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("9000"))),
            idempotency_key="unauthorized-refund",
            actor=operator,
        )
    assert error.value.code == "OPERATION_NOT_PERMITTED"

import importlib
from decimal import Decimal

import pytest

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.integrations.mock import MockPaymentAdapter
from apps.integrations.ports import PaymentRefundResult
from apps.outbox.models import OutboxJob
from apps.outbox.services import claim_jobs, mark_failed
from apps.refunds.models import Refund
from apps.refunds.services import RefundInputs, calculate_refund, execute_refund, request_refund
from apps.returns.models import ReturnItem, ReturnRequest, ReturnStatus, ReturnStatusHistory
from apps.returns.services import ReturnItemInput, create_return, transition_return
from apps.returns.services.state_machine import ALLOWED_TRANSITIONS
from common.errors import DomainError

pytestmark = pytest.mark.django_db


def create_refund_ready_return(
    *,
    identity,
    order,
    item,
    cs_operator,
    warehouse_operator,
    finance_operator,
):
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="adversarial-return",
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
            reason="adversarial setup",
        )
    return transition_return(
        return_id=return_request.id,
        to_status=ReturnStatus.REFUND_PENDING,
        actor=finance_operator,
        reason="refund approved",
        approved_refund_amount=Decimal("9000"),
    )


def raise_outbox_failure(**kwargs):
    raise RuntimeError("outbox storage unavailable")


def test_return_creation_rolls_back_every_side_effect_when_outbox_fails(
    monkeypatch,
    customer,
    order_bundle,
):
    _, identity = customer
    order, item, _ = order_bundle
    module = importlib.import_module("apps.returns.services.create_return")
    monkeypatch.setattr(module, "enqueue", raise_outbox_failure)

    with pytest.raises(RuntimeError, match="outbox storage unavailable"):
        create_return(
            customer_identity_id=identity.id,
            order_id=order.id,
            items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
            idempotency_key="rollback-create",
        )

    assert ReturnRequest.objects.filter(idempotency_key="rollback-create").exists() is False
    assert ReturnItem.objects.count() == 0
    assert ReturnStatusHistory.objects.count() == 0
    assert AuditLog.objects.count() == 0
    assert OutboxJob.objects.count() == 0


def test_state_transition_rolls_back_history_and_audit_when_outbox_fails(
    monkeypatch,
    customer,
    operator,
    order_bundle,
):
    _, identity = customer
    order, item, _ = order_bundle
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="rollback-transition",
    ).return_request
    baseline = (
        ReturnStatusHistory.objects.count(),
        AuditLog.objects.count(),
        OutboxJob.objects.count(),
    )
    module = importlib.import_module("apps.returns.services.state_machine")
    monkeypatch.setattr(module, "enqueue", raise_outbox_failure)

    with pytest.raises(RuntimeError, match="outbox storage unavailable"):
        transition_return(
            return_id=return_request.id,
            to_status=ReturnStatus.APPROVED,
            actor=operator,
            reason="must roll back",
        )

    return_request.refresh_from_db()
    assert return_request.status == ReturnStatus.REQUESTED
    assert ReturnStatusHistory.objects.count() == baseline[0]
    assert AuditLog.objects.count() == baseline[1]
    assert OutboxJob.objects.count() == baseline[2]


def test_refund_request_rolls_back_ledger_and_audit_when_outbox_fails(
    monkeypatch,
    customer,
    operator,
    warehouse_operator,
    finance_operator,
    order_bundle,
):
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
    audit_count = AuditLog.objects.count()
    outbox_count = OutboxJob.objects.count()
    module = importlib.import_module("apps.refunds.services.refund_flow")
    monkeypatch.setattr(module, "enqueue", raise_outbox_failure)

    with pytest.raises(RuntimeError, match="outbox storage unavailable"):
        request_refund(
            return_id=return_request.id,
            payment_id=payment.id,
            breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("9000"))),
            idempotency_key="rollback-refund",
            actor=finance_operator,
        )

    assert Refund.objects.filter(idempotency_key="rollback-refund").exists() is False
    assert AuditLog.objects.count() == audit_count
    assert OutboxJob.objects.count() == outbox_count


class CorruptStatusPaymentAdapter:
    def refund(self, *, external_payment_id, amount, idempotency_key):
        return PaymentRefundResult(
            provider_reference=f"corrupt-{idempotency_key}",
            status="NOT_A_PROVIDER_STATUS",  # type: ignore[arg-type]
        )


def test_unknown_provider_status_is_quarantined_without_money_movement(
    customer,
    operator,
    warehouse_operator,
    finance_operator,
    order_bundle,
):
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
    refund = request_refund(
        return_id=return_request.id,
        payment_id=payment.id,
        breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("9000"))),
        idempotency_key="corrupt-provider-status",
        actor=finance_operator,
    ).refund

    refund = execute_refund(refund_id=refund.id, adapter=CorruptStatusPaymentAdapter())
    payment.refresh_from_db()
    return_request.refresh_from_db()
    assert refund.status == Refund.Status.UNKNOWN
    assert payment.refunded_amount == Decimal("0.00")
    assert return_request.status == ReturnStatus.REFUND_PENDING


def test_every_disallowed_state_transition_preserves_current_state(customer, order_bundle):
    _, identity = customer
    order, item, _ = order_bundle
    admin_actor = User.objects.create_user(
        username="state-matrix-admin",
        password="test-pass",
        role=User.Role.ADMIN,
    )
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="state-matrix",
    ).return_request
    history_count = ReturnStatusHistory.objects.count()

    for from_status in ReturnStatus.values:
        ReturnRequest.objects.filter(pk=return_request.pk).update(status=from_status)
        allowed = ALLOWED_TRANSITIONS.get(from_status, set())
        for to_status in ReturnStatus.values:
            if to_status in allowed:
                continue
            with pytest.raises(DomainError) as error:
                transition_return(
                    return_id=return_request.id,
                    to_status=to_status,
                    actor=admin_actor,
                    reason="invalid matrix transition",
                )
            assert error.value.code == "INVALID_STATE_TRANSITION"
            assert ReturnRequest.objects.get(pk=return_request.pk).status == from_status

    assert ReturnStatusHistory.objects.count() == history_count


def test_many_partial_refunds_cannot_overallocate_and_complete_only_at_exact_total(
    customer,
    operator,
    warehouse_operator,
    finance_operator,
    order_bundle,
):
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
    refunds = [
        request_refund(
            return_id=return_request.id,
            payment_id=payment.id,
            breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("1000"))),
            idempotency_key=f"partial-{index}",
            actor=finance_operator,
        ).refund
        for index in range(9)
    ]

    with pytest.raises(DomainError) as overallocated:
        request_refund(
            return_id=return_request.id,
            payment_id=payment.id,
            breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("0.01"))),
            idempotency_key="partial-overflow",
            actor=finance_operator,
        )
    assert overallocated.value.code == "RETURN_REFUND_AMOUNT_EXCEEDED"

    for refund in reversed(refunds[1:]):
        execute_refund(refund_id=refund.id, adapter=MockPaymentAdapter())
        return_request.refresh_from_db()
        assert return_request.status == ReturnStatus.REFUND_PENDING

    execute_refund(refund_id=refunds[0].id, adapter=MockPaymentAdapter())
    payment.refresh_from_db()
    return_request.refresh_from_db()
    assert payment.refunded_amount == Decimal("9000.00")
    assert return_request.final_refund_amount == Decimal("9000.00")
    assert return_request.status == ReturnStatus.COMPLETED


def test_stale_worker_failure_cannot_overwrite_reclaimed_job():
    job = OutboxJob.objects.create(
        topic="return.created",
        aggregate_type="ReturnRequest",
        aggregate_id="adversarial-stale",
        dedupe_key="return.created:adversarial-stale",
        payload={"return_id": "adversarial-stale"},
    )
    stale_claim = claim_jobs(limit=1, lease_seconds=-1)[0]
    current_claim = claim_jobs(limit=1)[0]

    assert mark_failed(stale_claim, RuntimeError("late failure")) is False
    job.refresh_from_db()
    assert job.status == OutboxJob.Status.PUBLISHING
    assert job.lease_token == current_claim.lease_token


def test_outbox_error_is_bounded_before_persistence():
    job = OutboxJob.objects.create(
        topic="unknown.topic",
        aggregate_type="ReturnRequest",
        aggregate_id="large-error",
        dedupe_key="unknown:large-error",
        payload={},
    )
    claimed = claim_jobs(limit=1)[0]

    assert mark_failed(claimed, RuntimeError("x" * 5000)) is True
    job.refresh_from_db()
    assert len(job.last_error) == 2000

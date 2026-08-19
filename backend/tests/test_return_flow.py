from decimal import Decimal

import pytest

from apps.outbox.models import OutboxJob
from apps.returns.models import ReturnRequest, ReturnStatus
from apps.returns.selectors import for_customer, for_operator
from apps.returns.services import ReturnItemInput, create_return, transition_return
from common.errors import DomainError, IdempotencyConflict

pytestmark = pytest.mark.django_db


def test_create_return_is_idempotent_and_creates_outbox(customer, order_bundle):
    _, identity = customer
    order, item, _ = order_bundle
    payload = [ReturnItemInput(order_item_id=item.id, quantity=1, reason_code="CHANGE_MIND")]

    first = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=payload,
        idempotency_key="return-key-1",
    )
    replay = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=payload,
        idempotency_key="return-key-1",
    )

    assert first.is_replay is False
    assert replay.is_replay is True
    assert replay.return_request.id == first.return_request.id
    assert first.return_request.expected_refund_amount == Decimal("9000.00")
    assert ReturnRequest.objects.count() == 1
    assert OutboxJob.objects.filter(topic="return.created").count() == 1


def test_idempotency_key_with_different_payload_is_rejected(customer, order_bundle):
    _, identity = customer
    order, item, _ = order_bundle
    create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="same-key",
    )

    with pytest.raises(IdempotencyConflict):
        create_return(
            customer_identity_id=identity.id,
            order_id=order.id,
            items=[ReturnItemInput(item.id, 1, "DAMAGED")],
            idempotency_key="same-key",
        )


def test_remaining_return_quantity_is_enforced(customer, order_bundle):
    _, identity = customer
    order, item, _ = order_bundle
    create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="first",
    )

    with pytest.raises(DomainError) as error:
        create_return(
            customer_identity_id=identity.id,
            order_id=order.id,
            items=[ReturnItemInput(item.id, 2, "CHANGE_MIND")],
            idempotency_key="second",
        )

    assert error.value.code == "RETURN_QUANTITY_EXCEEDED"
    assert error.value.details["available"] == 1


def test_state_machine_and_selectors(customer, operator, order_bundle):
    _, identity = customer
    order, item, _ = order_bundle
    created = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="state-flow",
    ).return_request

    approved = transition_return(
        return_id=created.id,
        to_status=ReturnStatus.APPROVED,
        actor=operator,
        reason="policy approved",
    )

    assert approved.status == ReturnStatus.APPROVED
    assert approved.status_history.count() == 2
    assert for_customer(identity).filter(pk=approved.pk).exists()
    assert for_operator(operator).filter(pk=approved.pk).exists()

    with pytest.raises(DomainError) as error:
        transition_return(
            return_id=approved.id,
            to_status=ReturnStatus.COMPLETED,
            actor=operator,
            reason="skip steps",
        )
    assert error.value.code == "INVALID_STATE_TRANSITION"


def test_customer_cannot_approve_return(customer, order_bundle):
    customer_user, identity = customer
    order, item, _ = order_bundle
    created = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="customer-cannot-approve",
    ).return_request

    with pytest.raises(DomainError) as error:
        transition_return(
            return_id=created.id,
            to_status=ReturnStatus.APPROVED,
            actor=customer_user,
            reason="unauthorized",
        )
    assert error.value.code == "OPERATION_NOT_PERMITTED"

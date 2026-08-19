from decimal import Decimal

import pytest

from apps.accounts.models import User
from apps.returns.models import ReturnStatus
from apps.returns.services import ReturnItemInput, create_return, transition_return
from common.errors import DomainError

pytestmark = pytest.mark.django_db


def test_customer_can_cancel_own_requested_return(customer, order_bundle):
    customer_user, identity = customer
    order, item, _ = order_bundle
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="owner-cancel",
    ).return_request

    cancelled = transition_return(
        return_id=return_request.id,
        to_status=ReturnStatus.CANCELLED,
        actor=customer_user,
        reason="customer cancelled",
    )
    assert cancelled.status == ReturnStatus.CANCELLED


def test_customer_cannot_cancel_another_customers_return(customer, order_bundle):
    _, identity = customer
    order, item, _ = order_bundle
    another_customer = User.objects.create_user(
        username="another-customer",
        password="test-pass",
        role=User.Role.CUSTOMER,
    )
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="other-cancel",
    ).return_request

    with pytest.raises(DomainError) as error:
        transition_return(
            return_id=return_request.id,
            to_status=ReturnStatus.CANCELLED,
            actor=another_customer,
            reason="not the owner",
        )
    assert error.value.code == "OPERATION_NOT_PERMITTED"


def test_rejected_return_releases_reserved_quantity(customer, operator, order_bundle):
    _, identity = customer
    order, item, _ = order_bundle
    first = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 2, "CHANGE_MIND")],
        idempotency_key="rejected-first",
    ).return_request
    transition_return(
        return_id=first.id,
        to_status=ReturnStatus.REJECTED,
        actor=operator,
        reason="not eligible",
    )

    second = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 2, "DAMAGED")],
        idempotency_key="after-rejection",
    ).return_request
    assert second.items.get().quantity == 2


@pytest.mark.parametrize(
    ("idempotency_key", "reason_code", "expected_code"),
    [
        ("", "CHANGE_MIND", "INVALID_IDEMPOTENCY_KEY"),
        ("   ", "CHANGE_MIND", "INVALID_IDEMPOTENCY_KEY"),
        ("x" * 121, "CHANGE_MIND", "INVALID_IDEMPOTENCY_KEY"),
        ("valid-key", "", "INVALID_RETURN_REASON_CODE"),
    ],
)
def test_return_input_boundaries_are_validated(
    customer,
    order_bundle,
    idempotency_key,
    reason_code,
    expected_code,
):
    _, identity = customer
    order, item, _ = order_bundle

    with pytest.raises(DomainError) as error:
        create_return(
            customer_identity_id=identity.id,
            order_id=order.id,
            items=[ReturnItemInput(item.id, 1, reason_code)],
            idempotency_key=idempotency_key,
        )
    assert error.value.code == expected_code


def test_duplicate_order_item_is_rejected(customer, order_bundle):
    _, identity = customer
    order, item, _ = order_bundle

    with pytest.raises(DomainError) as error:
        create_return(
            customer_identity_id=identity.id,
            order_id=order.id,
            items=[
                ReturnItemInput(item.id, 1, "CHANGE_MIND"),
                ReturnItemInput(item.id, 1, "DAMAGED"),
            ],
            idempotency_key="duplicate-item",
        )
    assert error.value.code == "DUPLICATE_RETURN_ITEM"


def test_refund_approval_requires_amount_and_cent_precision(
    customer,
    operator,
    warehouse_operator,
    finance_operator,
    order_bundle,
):
    _, identity = customer
    order, item, _ = order_bundle
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="approval-boundaries",
    ).return_request
    for status, actor in (
        (ReturnStatus.APPROVED, operator),
        (ReturnStatus.PICKUP_REQUESTED, operator),
        (ReturnStatus.RECEIVED, warehouse_operator),
        (ReturnStatus.INSPECTED, warehouse_operator),
    ):
        transition_return(
            return_id=return_request.id,
            to_status=status,
            actor=actor,
            reason="test setup",
        )

    with pytest.raises(DomainError) as missing:
        transition_return(
            return_id=return_request.id,
            to_status=ReturnStatus.REFUND_PENDING,
            actor=finance_operator,
            reason="missing amount",
        )
    assert missing.value.code == "APPROVED_REFUND_AMOUNT_REQUIRED"

    with pytest.raises(DomainError) as precision:
        transition_return(
            return_id=return_request.id,
            to_status=ReturnStatus.REFUND_PENDING,
            actor=finance_operator,
            reason="too precise",
            approved_refund_amount=Decimal("9000.001"),
        )
    assert precision.value.code == "INVALID_APPROVED_REFUND_PRECISION"


def test_inactive_operator_cannot_transition_return(customer, operator, order_bundle):
    _, identity = customer
    order, item, _ = order_bundle
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="inactive-operator",
    ).return_request
    operator.is_active = False
    operator.save(update_fields=("is_active",))

    with pytest.raises(DomainError) as error:
        transition_return(
            return_id=return_request.id,
            to_status=ReturnStatus.APPROVED,
            actor=operator,
            reason="inactive",
        )
    assert error.value.code == "ACTOR_INACTIVE"

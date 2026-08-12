from decimal import Decimal

import pytest

from apps.outbox.models import OutboxJob
from apps.outbox.services import enqueue
from apps.refunds.models import Refund
from apps.refunds.services import RefundInputs, calculate_refund, request_refund
from common.errors import DomainError
from tests.test_refund_edge_cases import create_refund_ready_return

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_refund_component_is_reported_as_domain_error(value):
    with pytest.raises(DomainError) as error:
        calculate_refund(RefundInputs(item_list_amount=Decimal(value)))
    assert error.value.code == "NON_FINITE_REFUND_COMPONENT"


@pytest.mark.parametrize("idempotency_key", ["", "   ", "x" * 121, None])
def test_invalid_refund_idempotency_key_is_rejected(
    idempotency_key,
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

    with pytest.raises(DomainError) as error:
        request_refund(
            return_id=return_request.id,
            payment_id=payment.id,
            breakdown=calculate_refund(RefundInputs(item_list_amount=Decimal("9000"))),
            idempotency_key=idempotency_key,
            actor=finance_operator,
        )
    assert error.value.code == "INVALID_IDEMPOTENCY_KEY"
    assert Refund.objects.count() == 0


def test_outbox_dedupe_key_collision_with_different_payload_is_rejected():
    first = enqueue(
        topic="return.created",
        aggregate_type="ReturnRequest",
        aggregate_id="return-one",
        dedupe_key="collision-key",
        payload={"return_id": "return-one"},
    )

    with pytest.raises(DomainError) as error:
        enqueue(
            topic="return.created",
            aggregate_type="ReturnRequest",
            aggregate_id="return-two",
            dedupe_key="collision-key",
            payload={"return_id": "return-two"},
        )
    assert error.value.code == "OUTBOX_DEDUPE_CONFLICT"
    assert error.value.details["conflicting_fields"] == ["aggregate_id", "payload"]
    assert OutboxJob.objects.get(pk=first.pk).aggregate_id == "return-one"

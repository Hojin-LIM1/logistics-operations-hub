from decimal import Decimal

import pytest

from apps.refunds.services.calculator import RefundInputs, calculate_refund
from common.errors import DomainError


def test_calculate_refund_and_snapshot():
    result = calculate_refund(
        RefundInputs(
            item_list_amount=Decimal("30000"),
            allocated_discount=Decimal("3000"),
            shipping_deduction=Decimal("2500"),
            other_deduction=Decimal("500"),
        )
    )

    assert result.refund_amount == Decimal("24000.00")
    assert result.snapshot()["formula_version"] == "draft-v1"


def test_refund_never_becomes_negative():
    result = calculate_refund(
        RefundInputs(item_list_amount=Decimal("1000"), shipping_deduction=Decimal("3000"))
    )
    assert result.refund_amount == Decimal("0.00")


def test_negative_component_is_rejected():
    with pytest.raises(DomainError, match="cannot be negative"):
        calculate_refund(
            RefundInputs(item_list_amount=Decimal("1000"), other_deduction=Decimal("-1"))
        )

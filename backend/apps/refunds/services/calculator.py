from dataclasses import asdict, dataclass
from decimal import ROUND_HALF_UP, Decimal

from common.errors import DomainError

FORMULA_VERSION = "draft-v1"
MONEY_QUANTUM = Decimal("0.01")


@dataclass(frozen=True)
class RefundInputs:
    item_list_amount: Decimal
    allocated_discount: Decimal = Decimal("0")
    shipping_deduction: Decimal = Decimal("0")
    other_deduction: Decimal = Decimal("0")


@dataclass(frozen=True)
class RefundBreakdown:
    formula_version: str
    item_list_amount: Decimal
    allocated_discount: Decimal
    shipping_deduction: Decimal
    other_deduction: Decimal
    refund_amount: Decimal

    def snapshot(self) -> dict[str, str]:
        return {key: str(value) for key, value in asdict(self).items()}


def calculate_refund(inputs: RefundInputs) -> RefundBreakdown:
    values = (
        inputs.item_list_amount,
        inputs.allocated_discount,
        inputs.shipping_deduction,
        inputs.other_deduction,
    )
    if any(not value.is_finite() for value in values):
        raise DomainError(
            "NON_FINITE_REFUND_COMPONENT",
            "Refund components must be finite decimal values.",
        )
    if any(value < 0 for value in values):
        raise DomainError("NEGATIVE_REFUND_COMPONENT", "Refund components cannot be negative.")

    refund_amount = max(
        Decimal("0"),
        inputs.item_list_amount
        - inputs.allocated_discount
        - inputs.shipping_deduction
        - inputs.other_deduction,
    ).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
    return RefundBreakdown(
        formula_version=FORMULA_VERSION,
        item_list_amount=inputs.item_list_amount.quantize(MONEY_QUANTUM),
        allocated_discount=inputs.allocated_discount.quantize(MONEY_QUANTUM),
        shipping_deduction=inputs.shipping_deduction.quantize(MONEY_QUANTUM),
        other_deduction=inputs.other_deduction.quantize(MONEY_QUANTUM),
        refund_amount=refund_amount,
    )

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Protocol


class PaymentRefundStatus(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    PENDING = "PENDING"
    UNKNOWN = "UNKNOWN"
    FAILED = "FAILED"


@dataclass(frozen=True)
class PaymentRefundResult:
    provider_reference: str
    status: PaymentRefundStatus


class PaymentAdapter(Protocol):
    def refund(
        self,
        *,
        external_payment_id: str,
        amount: Decimal,
        idempotency_key: str,
    ) -> PaymentRefundResult: ...

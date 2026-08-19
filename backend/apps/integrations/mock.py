from decimal import Decimal

from apps.integrations.ports import PaymentRefundResult, PaymentRefundStatus


class MockPaymentAdapter:
    def refund(
        self,
        *,
        external_payment_id: str,
        amount: Decimal,
        idempotency_key: str,
    ) -> PaymentRefundResult:
        return PaymentRefundResult(
            provider_reference=f"mock-refund-{idempotency_key}",
            status=PaymentRefundStatus.SUCCEEDED,
        )

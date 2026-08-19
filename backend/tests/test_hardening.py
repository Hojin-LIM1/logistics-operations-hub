from decimal import Decimal

import pytest
from django.contrib import admin
from django.db import IntegrityError, transaction

from apps.accounts.models import CustomerIdentity
from apps.audit.models import AuditLog
from apps.refunds.models import Refund
from apps.returns.models import ReturnRequest, ReturnStatus
from apps.returns.services import ReturnItemInput, create_return, transition_return
from common.errors import DomainError

pytestmark = pytest.mark.django_db


def test_unverified_identity_cannot_create_return(order_bundle):
    order, item, _ = order_bundle
    identity = CustomerIdentity.objects.create(
        kind=CustomerIdentity.Kind.PHONE_OTP,
        subject_hash="unverified-subject",
    )

    with pytest.raises(DomainError) as error:
        create_return(
            customer_identity_id=identity.id,
            order_id=order.id,
            items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
            idempotency_key="unverified-return",
        )
    assert error.value.code == "CUSTOMER_IDENTITY_NOT_VERIFIED"


def test_approved_refund_cannot_exceed_expected_amount(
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
        idempotency_key="approval-cap",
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

    with pytest.raises(DomainError) as error:
        transition_return(
            return_id=return_request.id,
            to_status=ReturnStatus.REFUND_PENDING,
            actor=finance_operator,
            reason="too much",
            approved_refund_amount=Decimal("9000.01"),
        )
    assert error.value.code == "APPROVED_REFUND_AMOUNT_EXCEEDED"


def test_audit_log_queryset_is_append_only():
    log = AuditLog.objects.create(
        action="TEST",
        aggregate_type="Test",
        aggregate_id="1",
    )

    with pytest.raises(RuntimeError):
        AuditLog.objects.filter(pk=log.pk).update(action="CHANGED")
    with pytest.raises(RuntimeError):
        AuditLog.objects.filter(pk=log.pk).delete()

    log.action = "CHANGED"
    with pytest.raises(RuntimeError):
        log.save()
    with pytest.raises(RuntimeError):
        log.delete()


def test_core_ledger_admins_are_read_only():
    for model in (ReturnRequest, Refund):
        model_admin = admin.site._registry[model]
        assert model_admin.has_add_permission(None) is False
        assert model_admin.has_change_permission(None) is False
        assert model_admin.has_delete_permission(None) is False


def test_order_quantity_constraint_blocks_direct_database_bypass(order_bundle):
    _, item, _ = order_bundle

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            type(item).objects.filter(pk=item.pk).update(cancelled_quantity=3)

    item.refresh_from_db()
    assert item.cancelled_quantity == 0


def test_refund_amount_constraint_blocks_zero_value(customer, order_bundle):
    _, identity = customer
    order, item, payment = order_bundle
    return_request = create_return(
        customer_identity_id=identity.id,
        order_id=order.id,
        items=[ReturnItemInput(item.id, 1, "CHANGE_MIND")],
        idempotency_key="zero-refund-constraint",
    ).return_request

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Refund.objects.create(
                return_request=return_request,
                payment=payment,
                amount=Decimal("0"),
                formula_version="draft-v1",
                calculation_snapshot={},
                idempotency_key="zero-refund",
                request_hash="0" * 64,
            )

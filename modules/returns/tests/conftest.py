from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import CustomerIdentity, User
from apps.orders.models import Order, OrderItem, Payment


@pytest.fixture
def customer(db):
    user = User.objects.create_user(username="customer", password="test-pass")
    identity = CustomerIdentity.objects.create(
        user=user,
        kind=CustomerIdentity.Kind.MEMBER,
        subject_hash="customer-subject-hash",
        verified_at=timezone.now(),
    )
    return user, identity


@pytest.fixture
def operator(db):
    return User.objects.create_user(
        username="operator",
        password="test-pass",
        role=User.Role.CS,
    )


@pytest.fixture
def warehouse_operator(db):
    return User.objects.create_user(
        username="warehouse",
        password="test-pass",
        role=User.Role.WAREHOUSE,
    )


@pytest.fixture
def finance_operator(db):
    return User.objects.create_user(
        username="finance",
        password="test-pass",
        role=User.Role.FINANCE,
    )


@pytest.fixture
def order_bundle(customer):
    _, identity = customer
    order = Order.objects.create(
        customer_identity=identity,
        external_order_id="ORDER-001",
        ordered_at=timezone.now(),
    )
    item = OrderItem.objects.create(
        order=order,
        external_item_id="ITEM-001",
        product_name="테스트 상품",
        ordered_quantity=2,
        paid_amount=Decimal("18000.00"),
        unit_price=Decimal("10000.00"),
    )
    payment = Payment.objects.create(
        order=order,
        provider="MOCK",
        external_payment_id="PAY-001",
        paid_amount=Decimal("18000.00"),
    )
    return order, item, payment

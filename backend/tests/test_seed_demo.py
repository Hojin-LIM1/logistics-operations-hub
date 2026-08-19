import pytest
from django.core.management import call_command

from apps.accounts.models import CustomerIdentity, User
from apps.orders.models import Order, OrderItem, Payment


@pytest.mark.django_db
def test_seed_demo_is_idempotent_and_does_not_print_password(capsys):
    password = "Portfolio-Test!2026"
    call_command("seed_portfolio_demo", username="demo-admin", password=password)
    call_command("seed_portfolio_demo", username="demo-admin", password=password)

    output = capsys.readouterr().out
    assert password not in output
    assert User.objects.filter(username="demo-admin", is_superuser=True).count() == 1
    assert CustomerIdentity.objects.count() == 1
    assert Order.objects.filter(external_order_id="DEMO-ORDER-20260810-001").count() == 1
    assert OrderItem.objects.filter(external_item_id="DEMO-ITEM-001").count() == 1
    assert Payment.objects.filter(external_payment_id="DEMO-PAYMENT-001").count() == 1

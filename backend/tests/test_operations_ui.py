import json
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.accounts.models import User
from apps.refunds.models import Refund
from apps.returns.models import ReturnRequest, ReturnStatus


@pytest.fixture
def admin_user(db):
    return User.objects.create_superuser(
        username="portfolio-admin",
        email="admin@example.invalid",
        password="test-pass",
    )


@pytest.mark.django_db
def test_operator_ui_completes_full_return_flow(client, admin_user, order_bundle):
    _, order_item, payment = order_bundle
    client.force_login(admin_user)

    response = client.post(
        reverse("returns-operations:create"),
        {
            "order_item": str(order_item.id),
            "quantity": 1,
            "reason_code": "DAMAGED",
            "reason": "portfolio vertical slice",
        },
    )
    assert response.status_code == 302
    return_request = ReturnRequest.objects.get()
    assert return_request.status == ReturnStatus.REQUESTED

    actions = (
        ("approve", ReturnStatus.APPROVED),
        ("request_pickup", ReturnStatus.PICKUP_REQUESTED),
        ("in_transit", ReturnStatus.IN_TRANSIT),
        ("receive", ReturnStatus.RECEIVED),
        ("inspect", ReturnStatus.INSPECTED),
    )
    for action, expected_status in actions:
        response = client.post(
            reverse(
                "returns-operations:transition",
                kwargs={"return_id": return_request.id, "action": action},
            )
        )
        assert response.status_code == 302
        return_request.refresh_from_db()
        assert return_request.status == expected_status

    response = client.post(
        reverse(
            "returns-operations:transition",
            kwargs={"return_id": return_request.id, "action": "approve_refund"},
        ),
        {"approved_refund_amount": "9000.00"},
    )
    assert response.status_code == 302
    return_request.refresh_from_db()
    assert return_request.status == ReturnStatus.REFUND_PENDING

    response = client.post(
        reverse(
            "returns-operations:request-refund",
            kwargs={"return_id": return_request.id},
        ),
        {
            "payment": str(payment.id),
            "item_list_amount": "9000.00",
            "allocated_discount": "0.00",
            "shipping_deduction": "0.00",
            "other_deduction": "0.00",
        },
    )
    assert response.status_code == 302
    refund = Refund.objects.get(return_request=return_request)
    assert refund.status == Refund.Status.PENDING

    response = client.post(reverse("returns-operations:process-outbox"))
    assert response.status_code == 302
    refund.refresh_from_db()
    return_request.refresh_from_db()
    assert refund.status == Refund.Status.SUCCEEDED
    assert return_request.status == ReturnStatus.COMPLETED
    assert return_request.final_refund_amount == Decimal("9000.00")

    detail = client.get(
        reverse("returns-operations:detail", kwargs={"return_id": return_request.id})
    )
    assert detail.status_code == 200
    assert "portfolio vertical slice" not in detail.content.decode("utf-8")
    assert "Completed" in detail.content.decode("utf-8")


@pytest.mark.django_db
def test_customer_cannot_open_operator_dashboard(client, customer):
    user, _ = customer
    client.force_login(user)
    response = client.get(reverse("returns-operations:dashboard"))
    assert response.status_code == 403


@pytest.mark.django_db
def test_anonymous_operator_is_redirected_to_login(client):
    response = client.get(reverse("returns-operations:dashboard"))
    assert response.status_code == 302
    assert "/login/" in response["Location"]


@pytest.mark.django_db
def test_operator_action_writes_privacy_conscious_history(
    client, admin_user, order_bundle, tmp_path, monkeypatch
):
    _, order_item, _ = order_bundle
    history_dir = tmp_path / "history"
    monkeypatch.setenv("LOGISTICS_HISTORY_DIR", str(history_dir))
    client.force_login(admin_user)

    response = client.post(
        reverse("returns-operations:create"),
        {
            "order_item": str(order_item.id),
            "quantity": 1,
            "reason_code": "DAMAGED",
            "reason": "민감한 고객 메모",
        },
    )

    assert response.status_code == 302
    raw_history = (history_dir / "operations.jsonl").read_text(encoding="utf-8")
    event = json.loads(raw_history)
    assert event["module"] == "returns"
    assert event["action"] == "CREATE_RETURN"
    assert event["status"] == "SUCCEEDED"
    assert "민감한 고객 메모" not in raw_history
    assert "customer" not in raw_history.lower()

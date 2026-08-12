import hashlib
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import CustomerIdentity, User
from apps.orders.models import Order, OrderItem, Payment
from common.run_history import append_history


class Command(BaseCommand):
    help = "Create idempotent, fictional data for a local portfolio demonstration."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="demo-admin")
        parser.add_argument("--password", required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        username = options["username"].strip()
        password = options["password"]
        if not username:
            raise CommandError("--username is required.")
        if len(password) < 12:
            raise CommandError("Demo password must contain at least 12 characters.")

        admin, _ = User.objects.get_or_create(username=username)
        admin.is_staff = True
        admin.is_superuser = True
        admin.is_active = True
        admin.role = User.Role.ADMIN
        admin.set_password(password)
        admin.save()

        customer, created = User.objects.get_or_create(username="demo-customer")
        if created or customer.has_usable_password():
            customer.set_unusable_password()
            customer.save(update_fields=["password"])
        subject_hash = hashlib.sha256(b"portfolio-fictional-customer-v1").hexdigest()
        identity, _ = CustomerIdentity.objects.update_or_create(
            subject_hash=subject_hash,
            defaults={
                "user": customer,
                "kind": CustomerIdentity.Kind.MEMBER,
                "verified_at": timezone.now(),
            },
        )
        order, _ = Order.objects.get_or_create(
            external_order_id="DEMO-ORDER-20260810-001",
            defaults={
                "customer_identity": identity,
                "ordered_at": timezone.now(),
                "currency": "KRW",
            },
        )
        OrderItem.objects.get_or_create(
            order=order,
            external_item_id="DEMO-ITEM-001",
            defaults={
                "product_name": "포트폴리오 데모 안전조끼",
                "ordered_quantity": 2,
                "cancelled_quantity": 0,
                "unit_price": Decimal("10000.00"),
                "paid_amount": Decimal("18000.00"),
            },
        )
        Payment.objects.get_or_create(
            provider="MOCK",
            external_payment_id="DEMO-PAYMENT-001",
            defaults={
                "order": order,
                "paid_amount": Decimal("18000.00"),
                "refunded_amount": Decimal("0.00"),
                "status": Payment.Status.PAID,
            },
        )
        append_history(
            action="SEED_DEMO_DATA",
            status="SUCCEEDED",
            summary="가상 포트폴리오 시연 데이터를 준비했습니다.",
        )
        self.stdout.write(self.style.SUCCESS(f"Demo data ready for user '{username}'."))

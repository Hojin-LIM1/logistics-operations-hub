import hashlib
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import CustomerIdentity, User
from apps.inventory.models import InventoryItem, InventoryMovement
from apps.inventory.services import import_pms_snapshot, record_movement
from apps.inventory.services.inventory import PmsRow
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
        pms_rows = [
            PmsRow("DEMO-ITEM-001", 32, "포트폴리오 데모 안전조끼", "A-01", "2027-12-31", 2),
            PmsRow("DEMO-ITEM-002", 18, "포트폴리오 데모 안전모", "A-02", "2028-06-30", 3),
            PmsRow("DEMO-ITEM-003", 7, "포트폴리오 데모 작업장갑", "B-01", "", 4),
            PmsRow("DEMO-ITEM-004", 3, "포트폴리오 데모 스캐너", "C-01", "", 5),
        ]
        import_pms_snapshot(
            warehouse="MAIN",
            source_name="portfolio-demo-pms.xlsx",
            content_sha256=hashlib.sha256(b"portfolio-pms-snapshot-v1").hexdigest(),
            snapshot_at=timezone.now(),
            rows=pms_rows,
            actor=admin,
            request_id="seed-portfolio-demo",
        )
        demo_events = [
            ("DEMO-ITEM-001", InventoryMovement.EventType.INBOUND, 6, "DEMO-IN-001"),
            ("DEMO-ITEM-002", InventoryMovement.EventType.OUTBOUND, -2, "DEMO-OUT-001"),
            ("DEMO-ITEM-003", InventoryMovement.EventType.ADJUSTMENT, -1, "DEMO-COUNT-001"),
        ]
        for sku, event_type, delta, source_id in demo_events:
            inventory_item = InventoryItem.objects.get(warehouse="MAIN", sku=sku)
            record_movement(
                item=inventory_item,
                event_type=event_type,
                quantity_delta=delta,
                source_type="PORTFOLIO_DEMO",
                source_id=source_id,
                idempotency_key=f"portfolio-demo:{source_id}",
                actor=admin,
                reason="가상 포트폴리오 시연 이벤트",
                request_id="seed-portfolio-demo",
            )
        append_history(
            action="SEED_DEMO_DATA",
            status="SUCCEEDED",
            summary="가상 포트폴리오 시연 데이터를 준비했습니다.",
            request_id="seed-portfolio-demo",
            module="setup",
        )
        self.stdout.write(self.style.SUCCESS(f"Demo data ready for user '{username}'."))

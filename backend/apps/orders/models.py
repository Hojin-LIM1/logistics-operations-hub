import uuid
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models


class Order(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer_identity = models.ForeignKey(
        "accounts.CustomerIdentity",
        on_delete=models.PROTECT,
        related_name="orders",
    )
    external_order_id = models.CharField(max_length=100, unique=True)
    ordered_at = models.DateTimeField()
    currency = models.CharField(max_length=3, default="KRW")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.external_order_id


class OrderItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="items")
    external_item_id = models.CharField(max_length=100)
    product_name = models.CharField(max_length=200)
    ordered_quantity = models.PositiveIntegerField()
    cancelled_quantity = models.PositiveIntegerField(default=0)
    unit_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
    )
    paid_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("order", "external_item_id"),
                name="orders_unique_external_item_per_order",
            ),
            models.CheckConstraint(
                condition=models.Q(ordered_quantity__gte=1),
                name="orders_item_quantity_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(cancelled_quantity__gte=0),
                name="orders_cancelled_quantity_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(cancelled_quantity__lte=models.F("ordered_quantity")),
                name="orders_cancelled_not_over_ordered",
            ),
            models.CheckConstraint(
                condition=models.Q(unit_price__gte=0),
                name="orders_unit_price_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(paid_amount__gte=0),
                name="orders_item_paid_amount_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.order.external_order_id}:{self.external_item_id}"


class Payment(models.Model):
    class Status(models.TextChoices):
        PAID = "PAID", "Paid"
        PARTIALLY_REFUNDED = "PARTIALLY_REFUNDED", "Partially refunded"
        REFUNDED = "REFUNDED", "Refunded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="payments")
    provider = models.CharField(max_length=40)
    external_payment_id = models.CharField(max_length=120)
    paid_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
    )
    refunded_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0"),
        validators=[MinValueValidator(Decimal("0"))],
    )
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.PAID)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "external_payment_id"),
                name="orders_unique_provider_payment",
            ),
            models.CheckConstraint(
                condition=models.Q(refunded_amount__lte=models.F("paid_amount")),
                name="orders_refunded_not_over_paid",
            ),
            models.CheckConstraint(
                condition=models.Q(paid_amount__gte=0),
                name="orders_payment_paid_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(refunded_amount__gte=0),
                name="orders_payment_refunded_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.external_payment_id}"

    @property
    def available_refund_amount(self) -> Decimal:
        return self.paid_amount - self.refunded_amount

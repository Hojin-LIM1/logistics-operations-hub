from django.contrib import admin

from apps.orders.models import Order, OrderItem, Payment
from common.admin import ReadOnlyModelAdmin


@admin.register(Order)
class OrderAdmin(ReadOnlyModelAdmin):
    list_display = ("ordered_at", "external_order_id", "customer_identity", "currency")
    search_fields = ("external_order_id",)


@admin.register(OrderItem)
class OrderItemAdmin(ReadOnlyModelAdmin):
    list_display = ("order", "external_item_id", "product_name", "ordered_quantity")
    search_fields = ("external_item_id", "product_name", "order__external_order_id")


@admin.register(Payment)
class PaymentAdmin(ReadOnlyModelAdmin):
    list_display = ("created_at", "provider", "external_payment_id", "paid_amount", "status")
    search_fields = ("external_payment_id", "order__external_order_id")

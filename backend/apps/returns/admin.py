from django.contrib import admin

from apps.returns.models import ReturnItem, ReturnRequest, ReturnStatusHistory
from common.admin import ReadOnlyModelAdmin, ReadOnlyTabularInline


class ReturnItemInline(ReadOnlyTabularInline):
    model = ReturnItem
    extra = 0
    readonly_fields = ("order_item", "quantity", "reason_code")


@admin.register(ReturnRequest)
class ReturnRequestAdmin(ReadOnlyModelAdmin):
    list_display = ("created_at", "id", "order", "status", "expected_refund_amount")
    list_filter = ("status",)
    search_fields = ("id", "order__external_order_id", "idempotency_key")
    inlines = (ReturnItemInline,)


@admin.register(ReturnStatusHistory)
class ReturnStatusHistoryAdmin(ReadOnlyModelAdmin):
    list_display = ("created_at", "return_request", "from_status", "to_status", "actor")

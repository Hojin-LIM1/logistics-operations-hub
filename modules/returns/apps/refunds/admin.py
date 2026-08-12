from django.contrib import admin

from apps.refunds.models import Refund
from common.admin import ReadOnlyModelAdmin


@admin.register(Refund)
class RefundAdmin(ReadOnlyModelAdmin):
    list_display = ("created_at", "id", "return_request", "amount", "status", "payment")
    list_filter = ("status", "formula_version")
    search_fields = ("id", "idempotency_key", "provider_reference")

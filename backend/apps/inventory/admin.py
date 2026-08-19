from django.contrib import admin

from apps.inventory.models import (
    InventoryItem,
    InventoryMovement,
    InventoryPosition,
    PmsImportBatch,
    PmsReconciliationLine,
    PmsStockSnapshot,
)


@admin.register(InventoryItem)
class InventoryItemAdmin(admin.ModelAdmin):
    list_display = ("warehouse", "sku", "product_name", "location", "lot_expiration")
    search_fields = ("sku", "product_name", "location")


@admin.register(InventoryPosition)
class InventoryPositionAdmin(admin.ModelAdmin):
    list_display = ("item", "pms_quantity", "pending_delta", "expected_quantity", "updated_at")
    list_select_related = ("item", "latest_batch")


@admin.register(InventoryMovement)
class InventoryMovementAdmin(admin.ModelAdmin):
    list_display = ("occurred_at", "event_type", "item", "quantity_delta", "source_type")
    list_filter = ("event_type", "source_type")
    search_fields = ("item__sku", "source_id", "idempotency_key")
    readonly_fields = [field.name for field in InventoryMovement._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(PmsImportBatch)
admin.site.register(PmsStockSnapshot)
admin.site.register(PmsReconciliationLine)

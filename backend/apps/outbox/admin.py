from django.contrib import admin

from apps.outbox.models import OutboxJob
from common.admin import ReadOnlyModelAdmin


@admin.register(OutboxJob)
class OutboxJobAdmin(ReadOnlyModelAdmin):
    list_display = ("created_at", "topic", "aggregate_id", "status", "attempt_count")
    list_filter = ("status", "topic")
    search_fields = ("aggregate_id", "dedupe_key")

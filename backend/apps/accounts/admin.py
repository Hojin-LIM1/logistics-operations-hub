from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from apps.accounts.models import CustomerIdentity, User
from common.admin import ReadOnlyModelAdmin


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    fieldsets = (*UserAdmin.fieldsets, ("Return automation", {"fields": ("role",)}))


@admin.register(CustomerIdentity)
class CustomerIdentityAdmin(ReadOnlyModelAdmin):
    list_display = ("created_at", "id", "kind", "user", "verified_at")
    search_fields = ("id", "user__username", "subject_hash")

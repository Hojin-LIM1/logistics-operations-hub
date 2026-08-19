from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.db import connections
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import include, path

from config.version import VERSION


def health(request):
    checks = {"database": "ok"}
    status_code = 200
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        checks["database"] = "error"
        status_code = 503
    return JsonResponse(
        {
            "status": "ok" if status_code == 200 else "degraded",
            "service": "pms-inventory-operations-hub",
            "version": VERSION,
            "checks": checks,
        },
        status=status_code,
    )


urlpatterns = [
    path("", lambda request: redirect("inventory:dashboard")),
    path(
        "login/",
        auth_views.LoginView.as_view(template_name="operations/login.html"),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("operations/returns/", include("apps.returns.urls")),
    path("inventory/", include("apps.inventory.urls")),
    path("expiry/", include("apps.expiry.urls")),
    path("admin/", admin.site.urls),
    path("health/", health, name="health"),
]

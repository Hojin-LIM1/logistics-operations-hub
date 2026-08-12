from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import include, path

from config.version import VERSION


def health(request):
    return JsonResponse(
        {
            "status": "ok",
            "service": "return-automation-backend",
            "version": VERSION,
        }
    )


urlpatterns = [
    path("", lambda request: redirect("returns-operations:dashboard")),
    path(
        "login/",
        auth_views.LoginView.as_view(template_name="operations/login.html"),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("operations/returns/", include("apps.returns.urls")),
    path("admin/", admin.site.urls),
    path("health/", health, name="health"),
]

from django.apps import AppConfig


class ExpiryConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.expiry"
    verbose_name = "유통기한 분석"

from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        CUSTOMER = "CUSTOMER", "Customer"
        CS = "CS", "Customer service"
        WAREHOUSE = "WAREHOUSE", "Warehouse"
        FINANCE = "FINANCE", "Finance"
        ADMIN = "ADMIN", "Administrator"

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CUSTOMER)


class CustomerIdentity(models.Model):
    class Kind(models.TextChoices):
        MEMBER = "MEMBER", "Member account"
        PHONE_OTP = "PHONE_OTP", "Order and phone OTP"
        EMAIL_OTP = "EMAIL_OTP", "Order and email OTP"

    user = models.OneToOneField(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="customer_identity",
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    subject_hash = models.CharField(max_length=64, unique=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.kind}:{self.pk}"

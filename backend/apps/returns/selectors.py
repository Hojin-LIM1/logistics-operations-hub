from django.db.models import QuerySet

from apps.accounts.models import CustomerIdentity, User
from apps.returns.models import ReturnRequest


def for_customer(identity: CustomerIdentity) -> QuerySet[ReturnRequest]:
    return ReturnRequest.objects.filter(customer_identity=identity).select_related("order")


def for_operator(user: User) -> QuerySet[ReturnRequest]:
    if user.is_superuser or user.role in {
        User.Role.CS,
        User.Role.WAREHOUSE,
        User.Role.FINANCE,
        User.Role.ADMIN,
    }:
        return ReturnRequest.objects.all().select_related("order", "customer_identity")
    return ReturnRequest.objects.none()

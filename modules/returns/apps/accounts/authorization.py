from collections.abc import Collection

from apps.accounts.models import User
from common.errors import DomainError


def require_role(actor: User | None, allowed_roles: Collection[str]) -> User:
    if actor is None:
        raise DomainError("AUTHENTICATION_REQUIRED", "An authenticated actor is required.")
    if not actor.is_active:
        raise DomainError("ACTOR_INACTIVE", "The actor account is inactive.")
    if actor.is_superuser:
        return actor
    if actor.role not in allowed_roles:
        raise DomainError(
            "OPERATION_NOT_PERMITTED",
            "The actor is not permitted to perform this operation.",
            details={"actor_role": actor.role, "allowed_roles": sorted(allowed_roles)},
        )
    return actor

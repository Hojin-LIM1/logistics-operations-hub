from decimal import Decimal

from django.db import transaction

from apps.accounts.authorization import require_role
from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.outbox.services import enqueue
from apps.returns.models import ReturnRequest, ReturnStatus, ReturnStatusHistory
from common.errors import DomainError

# Draft-only transitions. Replace this map after the canonical policy is approved.
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    ReturnStatus.REQUESTED: {ReturnStatus.APPROVED, ReturnStatus.REJECTED, ReturnStatus.CANCELLED},
    ReturnStatus.APPROVED: {ReturnStatus.PICKUP_REQUESTED, ReturnStatus.CANCELLED},
    ReturnStatus.PICKUP_REQUESTED: {
        ReturnStatus.IN_TRANSIT,
        ReturnStatus.RECEIVED,
        ReturnStatus.CANCELLED,
    },
    ReturnStatus.IN_TRANSIT: {ReturnStatus.RECEIVED},
    ReturnStatus.RECEIVED: {ReturnStatus.INSPECTED},
    ReturnStatus.INSPECTED: {ReturnStatus.REFUND_PENDING, ReturnStatus.REJECTED},
    ReturnStatus.REFUND_PENDING: {ReturnStatus.COMPLETED},
}

TRANSITION_ROLES: dict[tuple[str, str], set[str]] = {
    (ReturnStatus.REQUESTED, ReturnStatus.APPROVED): {User.Role.CS, User.Role.ADMIN},
    (ReturnStatus.REQUESTED, ReturnStatus.REJECTED): {User.Role.CS, User.Role.ADMIN},
    (ReturnStatus.APPROVED, ReturnStatus.PICKUP_REQUESTED): {User.Role.CS, User.Role.ADMIN},
    (ReturnStatus.PICKUP_REQUESTED, ReturnStatus.IN_TRANSIT): {
        User.Role.WAREHOUSE,
        User.Role.ADMIN,
    },
    (ReturnStatus.PICKUP_REQUESTED, ReturnStatus.RECEIVED): {
        User.Role.WAREHOUSE,
        User.Role.ADMIN,
    },
    (ReturnStatus.IN_TRANSIT, ReturnStatus.RECEIVED): {User.Role.WAREHOUSE, User.Role.ADMIN},
    (ReturnStatus.RECEIVED, ReturnStatus.INSPECTED): {User.Role.WAREHOUSE, User.Role.ADMIN},
    (ReturnStatus.INSPECTED, ReturnStatus.REFUND_PENDING): {
        User.Role.FINANCE,
        User.Role.ADMIN,
    },
    (ReturnStatus.INSPECTED, ReturnStatus.REJECTED): {
        User.Role.WAREHOUSE,
        User.Role.ADMIN,
    },
}


def _authorize_transition(
    *,
    return_request: ReturnRequest,
    from_status: str,
    to_status: str,
    actor: User | None,
) -> None:
    if to_status == ReturnStatus.CANCELLED:
        if (
            actor is not None
            and actor.is_active
            and actor.role == User.Role.CUSTOMER
            and return_request.customer_identity.user_id == actor.id
        ):
            return
        require_role(actor, {User.Role.CS, User.Role.ADMIN})
        return

    allowed_roles = TRANSITION_ROLES.get((from_status, to_status))
    if allowed_roles is None:
        raise DomainError(
            "OPERATION_NOT_PERMITTED",
            "This transition is reserved for an internal system operation.",
        )
    require_role(actor, allowed_roles)


def _apply_transition(
    *,
    return_request: ReturnRequest,
    to_status: str,
    actor: User | None,
    reason: str,
    request_id: str,
    approved_refund_amount: Decimal | None = None,
) -> ReturnRequest:
    from_status = return_request.status
    return_request.status = to_status
    update_fields = ["status", "updated_at"]
    if to_status == ReturnStatus.REFUND_PENDING:
        return_request.approved_refund_amount = approved_refund_amount
        update_fields.append("approved_refund_amount")
    return_request.save(update_fields=update_fields)
    ReturnStatusHistory.objects.create(
        return_request=return_request,
        from_status=from_status,
        to_status=to_status,
        actor=actor,
        reason=reason,
    )
    AuditLog.objects.create(
        actor=actor,
        action="RETURN_STATUS_CHANGED",
        aggregate_type="ReturnRequest",
        aggregate_id=str(return_request.id),
        before={"status": from_status},
        after={
            "status": to_status,
            **(
                {"approved_refund_amount": str(approved_refund_amount)}
                if approved_refund_amount is not None
                else {}
            ),
        },
        reason=reason,
        request_id=request_id,
    )
    enqueue(
        topic="return.status_changed",
        aggregate_type="ReturnRequest",
        aggregate_id=str(return_request.id),
        dedupe_key=f"return.status_changed:{return_request.id}:{to_status}",
        payload={"return_id": str(return_request.id), "status": to_status},
    )
    return return_request


@transaction.atomic
def transition_return(
    *,
    return_id,
    to_status: str,
    actor: User | None,
    reason: str,
    request_id: str = "",
    approved_refund_amount: Decimal | None = None,
) -> ReturnRequest:
    return_request = (
        ReturnRequest.objects.select_for_update()
        .select_related("customer_identity")
        .get(pk=return_id)
    )
    from_status = return_request.status
    if to_status not in ALLOWED_TRANSITIONS.get(from_status, set()):
        raise DomainError(
            "INVALID_STATE_TRANSITION",
            f"Transition from {from_status} to {to_status} is not allowed.",
            details={"from": from_status, "to": to_status},
        )

    _authorize_transition(
        return_request=return_request,
        from_status=from_status,
        to_status=to_status,
        actor=actor,
    )
    if to_status == ReturnStatus.REFUND_PENDING:
        if approved_refund_amount is None or approved_refund_amount <= 0:
            raise DomainError(
                "APPROVED_REFUND_AMOUNT_REQUIRED",
                "A positive approved refund amount is required.",
            )
        if approved_refund_amount.as_tuple().exponent < -2:
            raise DomainError(
                "INVALID_APPROVED_REFUND_PRECISION",
                "Approved refund amount cannot have more than two decimal places.",
            )
        if approved_refund_amount > return_request.expected_refund_amount:
            raise DomainError(
                "APPROVED_REFUND_AMOUNT_EXCEEDED",
                "The approved refund amount exceeds the expected refund amount.",
            )
    elif approved_refund_amount is not None:
        raise DomainError(
            "APPROVED_REFUND_AMOUNT_NOT_ALLOWED",
            "Approved refund amount is only accepted for REFUND_PENDING.",
        )
    return _apply_transition(
        return_request=return_request,
        to_status=to_status,
        actor=actor,
        reason=reason,
        request_id=request_id,
        approved_refund_amount=approved_refund_amount,
    )


@transaction.atomic
def complete_return_as_system(*, return_id, reason: str, request_id: str = "") -> ReturnRequest:
    return_request = ReturnRequest.objects.select_for_update().get(pk=return_id)
    from_status = return_request.status
    if from_status != ReturnStatus.REFUND_PENDING:
        raise DomainError(
            "INVALID_STATE_TRANSITION",
            f"Transition from {from_status} to {ReturnStatus.COMPLETED} is not allowed.",
        )
    return _apply_transition(
        return_request=return_request,
        to_status=ReturnStatus.COMPLETED,
        actor=None,
        reason=reason,
        request_id=request_id,
    )

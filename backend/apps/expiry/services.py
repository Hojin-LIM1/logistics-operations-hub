import hashlib
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from statistics import median

from django.db import transaction
from django.utils import timezone

from apps.accounts.authorization import require_role
from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.expiry.models import (
    ExpiryAssessment,
    ExpiryObservation,
    ExpiryPolicy,
    ShelfLifeReference,
)
from apps.expiry.uploads import ParsedExpiryUpload, parse_date_value

EXPIRY_ROLES = {User.Role.WAREHOUSE, User.Role.ADMIN}


@dataclass(frozen=True)
class ExpiryImportResult:
    created_count: int
    duplicate_count: int
    issue_count: int


def classify_temperature(product_name: str) -> str:
    normalized = str(product_name or "").replace(" ", "")
    if "냉장" in normalized:
        return ExpiryObservation.Temperature.CHILLED
    if "상온" in normalized:
        return ExpiryObservation.Temperature.AMBIENT
    return ExpiryObservation.Temperature.UNKNOWN


def _months_before(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 - months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    return date(year, month, min(value.day, monthrange(year, month)[1]))


def _reference_for(observation: ExpiryObservation) -> ShelfLifeReference | None:
    return (
        ShelfLifeReference.objects.filter(
            warehouse=observation.warehouse,
            sku=observation.sku,
            verification_status=ShelfLifeReference.VerificationStatus.VERIFIED,
            normalized_days__isnull=False,
        )
        .order_by("-fetched_at", "-updated_at")
        .first()
    )


def assess_observation(observation: ExpiryObservation) -> ExpiryAssessment:
    policy, _ = ExpiryPolicy.objects.get_or_create(warehouse=observation.warehouse)
    history_start = _months_before(observation.received_on, policy.history_months)
    history_days = list(
        ExpiryObservation.objects.filter(
            warehouse=observation.warehouse,
            sku=observation.sku,
            received_on__gte=history_start,
            received_on__lt=observation.received_on,
        ).values_list("remaining_days", flat=True)
    )
    sample_count = len(history_days)
    sample_median = (
        Decimal(str(median(history_days))).quantize(Decimal("0.1"))
        if history_days
        else None
    )
    sample_max = max(history_days) if history_days else None
    reference = _reference_for(observation)
    declared_days = reference.normalized_days if reference else None
    remaining_ratio = None
    if declared_days:
        remaining_ratio = (Decimal(observation.remaining_days) / Decimal(declared_days)).quantize(
            Decimal("0.0001")
        )

    if observation.temperature == ExpiryObservation.Temperature.UNKNOWN:
        status = ExpiryAssessment.Status.NOT_APPLICABLE
    else:
        allowance = (
            policy.chilled_allowance_days
            if observation.temperature == ExpiryObservation.Temperature.CHILLED
            else policy.ambient_allowance_days
        )
        if declared_days is not None and observation.remaining_days > declared_days + allowance:
            status = ExpiryAssessment.Status.URGENT_REFERENCE_EXCEEDED
        elif (
            policy.near_expiry_enabled
            and declared_days
            and (
                observation.remaining_days <= policy.near_expiry_min_days
                or remaining_ratio <= policy.near_expiry_ratio
            )
        ):
            status = ExpiryAssessment.Status.REVIEW_NEAR_EXPIRY
        elif sample_count < policy.minimum_samples:
            status = ExpiryAssessment.Status.REVIEW_INSUFFICIENT
        elif sample_max is not None and observation.remaining_days > sample_max + allowance:
            status = ExpiryAssessment.Status.URGENT_ABNORMAL_LONG
        elif sample_median is not None and observation.remaining_days > sample_median + allowance:
            status = ExpiryAssessment.Status.REVIEW_LONG
        elif observation.expiration_on.year > observation.received_on.year:
            status = ExpiryAssessment.Status.REVIEW_YEAR_BOUNDARY
        else:
            status = ExpiryAssessment.Status.NORMAL

    assessment, _ = ExpiryAssessment.objects.update_or_create(
        observation=observation,
        defaults={
            "automatic_status": status,
            "sample_count": sample_count,
            "sample_median_days": sample_median,
            "sample_max_days": sample_max,
            "reference": reference,
            "declared_days": declared_days,
            "remaining_ratio": remaining_ratio,
            "rule_version": "EXPIRY-1.0",
        },
    )
    return assessment


def _idempotency_key(*, warehouse: str, row) -> str:
    external_key = row.sample_key or (
        f"{row.sku}|{row.received_on.isoformat()}|{row.expiration_on.isoformat()}|"
        f"{row.location}|{row.source_row}"
    )
    digest = hashlib.sha256(f"{warehouse}|{external_key}".encode()).hexdigest()
    return f"expiry:{digest}"


@transaction.atomic
def import_expiry_observations(
    *,
    warehouse: str,
    source_name: str,
    parsed: ParsedExpiryUpload,
    actor: User,
    request_id: str = "",
) -> ExpiryImportResult:
    actor = require_role(actor, EXPIRY_ROLES)
    warehouse = str(warehouse or "").strip()[:80]
    if not warehouse:
        raise ValueError("warehouse is required")
    created_observations: list[ExpiryObservation] = []
    duplicate_count = 0
    for row in parsed.rows:
        observation, created = ExpiryObservation.objects.get_or_create(
            idempotency_key=_idempotency_key(warehouse=warehouse, row=row),
            defaults={
                "warehouse": warehouse,
                "sku": row.sku.strip()[:100],
                "product_name": row.product_name.strip()[:255],
                "temperature": classify_temperature(row.product_name),
                "location": row.location.strip()[:100],
                "received_on": row.received_on,
                "expiration_on": row.expiration_on,
                "remaining_days": (row.expiration_on - row.received_on).days,
                "quantity": row.quantity,
                "source_name": source_name.strip()[:255],
                "source_sheet": row.source_sheet.strip()[:100],
                "source_row": row.source_row,
                "source_sha256": parsed.content_sha256,
                "recorded_by": actor,
            },
        )
        if created:
            created_observations.append(observation)
        else:
            duplicate_count += 1
    for observation in created_observations:
        assess_observation(observation)
    AuditLog.objects.create(
        actor=actor,
        action="EXPIRY_SAMPLES_IMPORTED",
        aggregate_type="ExpiryObservation",
        aggregate_id=parsed.content_sha256,
        after={
            "warehouse": warehouse,
            "created_count": len(created_observations),
            "duplicate_count": duplicate_count,
            "issue_count": len(parsed.issues),
            "source_name": source_name,
        },
        reason="유통기한 표본 엑셀 반영",
        request_id=request_id,
    )
    return ExpiryImportResult(
        created_count=len(created_observations),
        duplicate_count=duplicate_count,
        issue_count=len(parsed.issues),
    )


def record_inbound_expiry_observation(
    *,
    item,
    received_on: object,
    source_name: str,
    source_row: int,
    source_sha256: str,
    quantity: int,
    actor: User,
) -> tuple[ExpiryObservation | None, bool]:
    """입고 원장과 같은 트랜잭션에서 유통기한 관측을 멱등하게 적재한다."""
    expiration_on = parse_date_value(item.lot_expiration)
    received_date = parse_date_value(received_on) or timezone.localdate()
    if expiration_on is None:
        return None, False
    observation, created = ExpiryObservation.objects.get_or_create(
        idempotency_key=f"expiry-inbound:{source_sha256}:{source_row}",
        defaults={
            "warehouse": item.warehouse,
            "sku": item.sku,
            "product_name": item.product_name,
            "temperature": classify_temperature(item.product_name),
            "location": item.location,
            "received_on": received_date,
            "expiration_on": expiration_on,
            "remaining_days": (expiration_on - received_date).days,
            "quantity": quantity,
            "source_name": source_name[:255],
            "source_sheet": "입고 대조 결과",
            "source_row": source_row,
            "source_sha256": source_sha256,
            "recorded_by": actor,
        },
    )
    if created or not hasattr(observation, "assessment"):
        assess_observation(observation)
    return observation, created


def reassess_sku(*, warehouse: str, sku: str) -> int:
    observations = ExpiryObservation.objects.filter(warehouse=warehouse, sku=sku).order_by(
        "received_on", "created_at"
    )
    count = 0
    for observation in observations:
        assess_observation(observation)
        count += 1
    return count


def review_assessment(
    *,
    assessment: ExpiryAssessment,
    review_status: str,
    memo: str,
    actor: User,
) -> ExpiryAssessment:
    require_role(actor, EXPIRY_ROLES)
    valid = {choice for choice, _ in ExpiryAssessment.ReviewStatus.choices}
    if review_status not in valid:
        raise ValueError("invalid review status")
    assessment.review_status = review_status
    assessment.review_memo = memo.strip()[:2000]
    assessment.reviewer = actor
    assessment.reviewed_at = timezone.now()
    assessment.save(
        update_fields=["review_status", "review_memo", "reviewer", "reviewed_at", "assessed_at"]
    )
    return assessment

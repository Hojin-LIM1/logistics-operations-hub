import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class ExpiryPolicy(models.Model):
    warehouse = models.CharField(max_length=80, unique=True)
    history_months = models.PositiveSmallIntegerField(
        default=3,
        validators=[MinValueValidator(1), MaxValueValidator(24)],
    )
    minimum_samples = models.PositiveSmallIntegerField(
        default=3,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
    )
    chilled_allowance_days = models.PositiveSmallIntegerField(default=45)
    ambient_allowance_days = models.PositiveSmallIntegerField(default=45)
    near_expiry_enabled = models.BooleanField(default=False)
    near_expiry_ratio = models.DecimalField(
        max_digits=4,
        decimal_places=3,
        default="0.300",
        validators=[MinValueValidator(0), MaxValueValidator(1)],
    )
    near_expiry_min_days = models.PositiveSmallIntegerField(default=60)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("warehouse",)

    def __str__(self) -> str:
        return f"{self.warehouse} 유통기한 정책"


class ShelfLifeReference(models.Model):
    class Provider(models.TextChoices):
        MANUAL = "MANUAL", "수동 등록"
        MFDS_I1250 = "MFDS_I1250", "식품안전나라 I1250"
        FOOD_QR = "FOOD_QR", "푸드QR"

    class MatchMethod(models.TextChoices):
        EXACT_REPORT_NO = "EXACT_REPORT_NO", "품목제조보고번호 일치"
        EXACT_BARCODE = "EXACT_BARCODE", "바코드 일치"
        VERIFIED_MANUAL = "VERIFIED_MANUAL", "담당자 확인"
        NAME_CANDIDATE = "NAME_CANDIDATE", "상품명 후보"

    class VerificationStatus(models.TextChoices):
        VERIFIED = "VERIFIED", "검증 완료"
        CANDIDATE = "CANDIDATE", "후보"
        REJECTED = "REJECTED", "사용 안 함"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    warehouse = models.CharField(max_length=80)
    sku = models.CharField(max_length=100)
    provider = models.CharField(max_length=20, choices=Provider.choices)
    report_no = models.CharField(max_length=80, blank=True)
    barcode = models.CharField(max_length=80, blank=True)
    manufacturer = models.CharField(max_length=200, blank=True)
    official_product_name = models.CharField(max_length=255)
    declared_text = models.CharField(max_length=500)
    normalized_days = models.PositiveIntegerField(null=True, blank=True)
    match_method = models.CharField(max_length=30, choices=MatchMethod.choices)
    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.CANDIDATE,
    )
    source_url = models.URLField(max_length=600, blank=True)
    payload_sha256 = models.CharField(max_length=64, blank=True)
    fetched_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="verified_shelf_life_references",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("warehouse", "sku", "provider"),
                name="expiry_unique_sku_provider",
            )
        ]
        indexes = [
            models.Index(fields=("warehouse", "sku")),
            models.Index(fields=("report_no",)),
            models.Index(fields=("barcode",)),
        ]
        ordering = ("warehouse", "sku", "provider")

    def __str__(self) -> str:
        return f"{self.warehouse}:{self.sku}:{self.provider}"


class ExpiryObservation(models.Model):
    class Temperature(models.TextChoices):
        CHILLED = "CHILLED", "냉장"
        AMBIENT = "AMBIENT", "상온"
        UNKNOWN = "UNKNOWN", "미분류"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    warehouse = models.CharField(max_length=80)
    sku = models.CharField(max_length=100)
    product_name = models.CharField(max_length=255, blank=True)
    temperature = models.CharField(max_length=20, choices=Temperature.choices)
    location = models.CharField(max_length=100, blank=True)
    received_on = models.DateField()
    expiration_on = models.DateField()
    remaining_days = models.IntegerField()
    quantity = models.BigIntegerField(null=True, blank=True)
    source_name = models.CharField(max_length=255)
    source_sheet = models.CharField(max_length=100, blank=True)
    source_row = models.PositiveIntegerField()
    source_sha256 = models.CharField(max_length=64)
    idempotency_key = models.CharField(max_length=220, unique=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="expiry_observations",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=("warehouse", "sku", "received_on")),
            models.Index(fields=("expiration_on",)),
        ]
        ordering = ("-received_on", "sku")

    def __str__(self) -> str:
        return f"{self.warehouse}:{self.sku}:{self.received_on}:{self.expiration_on}"


class ExpiryAssessment(models.Model):
    class Status(models.TextChoices):
        URGENT_REFERENCE_EXCEEDED = (
            "URGENT_REFERENCE_EXCEEDED",
            "긴급-공식기간초과",
        )
        URGENT_ABNORMAL_LONG = "URGENT_ABNORMAL_LONG", "긴급-비정상장기"
        REVIEW_LONG = "REVIEW_LONG", "사람검토-장기"
        REVIEW_YEAR_BOUNDARY = "REVIEW_YEAR_BOUNDARY", "사람검토-연도경계"
        REVIEW_INSUFFICIENT = "REVIEW_INSUFFICIENT", "사람검토-신규/표본부족"
        REVIEW_NEAR_EXPIRY = "REVIEW_NEAR_EXPIRY", "사람검토-잔여기간부족"
        NORMAL = "NORMAL", "정상범위"
        NOT_APPLICABLE = "NOT_APPLICABLE", "분석대상아님"

    class ReviewStatus(models.TextChoices):
        UNREVIEWED = "UNREVIEWED", "미검토"
        APPROVED = "APPROVED", "정상 승인"
        CORRECTION_REQUIRED = "CORRECTION_REQUIRED", "수정 필요"
        SUPPLIER_CHECK = "SUPPLIER_CHECK", "공급사 확인"

    observation = models.OneToOneField(
        ExpiryObservation,
        primary_key=True,
        on_delete=models.PROTECT,
        related_name="assessment",
    )
    automatic_status = models.CharField(max_length=40, choices=Status.choices)
    sample_count = models.PositiveIntegerField(default=0)
    sample_median_days = models.DecimalField(
        max_digits=10,
        decimal_places=1,
        null=True,
        blank=True,
    )
    sample_max_days = models.IntegerField(null=True, blank=True)
    reference = models.ForeignKey(
        ShelfLifeReference,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="assessments",
    )
    declared_days = models.PositiveIntegerField(null=True, blank=True)
    remaining_ratio = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        null=True,
        blank=True,
    )
    rule_version = models.CharField(max_length=20, default="EXPIRY-1.0")
    review_status = models.CharField(
        max_length=30,
        choices=ReviewStatus.choices,
        default=ReviewStatus.UNREVIEWED,
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="expiry_reviews",
    )
    review_memo = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    assessed_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=("automatic_status", "review_status")),
            models.Index(fields=("-assessed_at",)),
        ]
        ordering = ("-assessed_at",)

    def __str__(self) -> str:
        return f"{self.observation_id}:{self.automatic_status}"

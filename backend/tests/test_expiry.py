import json
from datetime import date, timedelta
from io import BytesIO
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import Workbook

from apps.expiry.integrations.mfds import MfdsI1250Client, normalize_declared_days
from apps.expiry.models import (
    ExpiryAssessment,
    ExpiryObservation,
    ExpiryPolicy,
    ShelfLifeReference,
)
from apps.expiry.services import assess_observation, import_expiry_observations
from apps.expiry.uploads import parse_expiry_workbook


def _observation(
    *,
    actor,
    received_on: date,
    remaining_days: int,
    sku: str = "FOOD-001",
    key: str,
) -> ExpiryObservation:
    return ExpiryObservation.objects.create(
        warehouse="MAIN",
        sku=sku,
        product_name="상온_테스트 식품",
        temperature=ExpiryObservation.Temperature.AMBIENT,
        received_on=received_on,
        expiration_on=received_on + timedelta(days=remaining_days),
        remaining_days=remaining_days,
        source_name="sample.xlsx",
        source_sheet="유통기한_표본",
        source_row=2,
        source_sha256="a" * 64,
        idempotency_key=key,
        recorded_by=actor,
    )


def _sample_workbook() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "유통기한_표본"
    sheet.append(
        [
            "표본키",
            "상품코드",
            "상품명",
            "입고일",
            "유통기한",
            "유통가능일수",
            "최초로그일",
            "대표관리번호",
            "중복로그수",
            "원본파일명",
        ]
    )
    sheet.append(["A", "FOOD-001", "상온_식품", date(2026, 5, 1), date(2027, 5, 1)])
    sheet.append(["B", "FOOD-002", "냉장_식품", date(2026, 5, 2), 0])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_declared_duration_normalization():
    assert normalize_declared_days("제조일로부터 24개월") == 720
    assert normalize_declared_days("2년 3개월") == 820
    assert normalize_declared_days("제조일로부터 180일") == 180
    assert normalize_declared_days("별도 표시일까지") is None


def test_mfds_client_parses_official_response_without_exposing_key():
    payload = json.dumps(
        {
            "I1250": {
                "RESULT": {"CODE": "INFO-000", "MSG": "정상"},
                "row": [
                    {
                        "PRDLST_REPORT_NO": "20260001",
                        "PRDLST_NM": "테스트 식품",
                        "BSSH_NM": "테스트 제조사",
                        "PRDLST_DCNM": "소스류",
                        "POG_DAYCNT": "제조일로부터 24개월",
                    }
                ],
            }
        },
        ensure_ascii=False,
    ).encode()

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return payload

    with patch("apps.expiry.integrations.mfds.urlopen", return_value=Response()) as mocked:
        products = MfdsI1250Client(api_key="secret-key").search(product_name="테스트")

    assert products[0].report_no == "20260001"
    assert products[0].normalized_days == 720
    assert "secret-key" in mocked.call_args.args[0].full_url
    assert "secret-key" not in repr(products[0])


def test_expiry_workbook_parser_collects_invalid_rows():
    upload = SimpleUploadedFile("expiry.xlsx", _sample_workbook())
    parsed = parse_expiry_workbook(upload)

    assert len(parsed.rows) == 1
    assert parsed.rows[0].sku == "FOOD-001"
    assert parsed.rows[0].received_on == date(2026, 5, 1)
    assert len(parsed.issues) == 1
    assert parsed.issues[0].code == "INVALID_EXPIRATION_DATE"


@pytest.mark.django_db
def test_excel_rules_detect_abnormally_long_expiry(warehouse_operator):
    for index, (received_on, remaining) in enumerate(
        (
            (date(2026, 1, 20), 100),
            (date(2026, 2, 20), 110),
            (date(2026, 3, 20), 120),
        )
    ):
        _observation(
            actor=warehouse_operator,
            received_on=received_on,
            remaining_days=remaining,
            key=f"history-{index}",
        )
    current = _observation(
        actor=warehouse_operator,
        received_on=date(2026, 4, 20),
        remaining_days=200,
        key="current",
    )

    result = assess_observation(current)

    assert result.sample_count == 3
    assert result.sample_median_days == 110
    assert result.sample_max_days == 120
    assert result.automatic_status == ExpiryAssessment.Status.URGENT_ABNORMAL_LONG


@pytest.mark.django_db
def test_verified_official_reference_overrides_insufficient_samples(warehouse_operator):
    ShelfLifeReference.objects.create(
        warehouse="MAIN",
        sku="FOOD-001",
        provider=ShelfLifeReference.Provider.MFDS_I1250,
        report_no="20260001",
        manufacturer="테스트 제조사",
        official_product_name="테스트 식품",
        declared_text="제조일로부터 180일",
        normalized_days=180,
        match_method=ShelfLifeReference.MatchMethod.EXACT_REPORT_NO,
        verification_status=ShelfLifeReference.VerificationStatus.VERIFIED,
        verified_by=warehouse_operator,
    )
    current = _observation(
        actor=warehouse_operator,
        received_on=date(2026, 4, 20),
        remaining_days=300,
        key="reference-current",
    )

    result = assess_observation(current)

    assert result.reference is not None
    assert result.declared_days == 180
    assert result.automatic_status == ExpiryAssessment.Status.URGENT_REFERENCE_EXCEEDED


@pytest.mark.django_db
def test_near_expiry_rule_is_configurable_and_disabled_by_default(warehouse_operator):
    ShelfLifeReference.objects.create(
        warehouse="MAIN",
        sku="FOOD-001",
        provider=ShelfLifeReference.Provider.MANUAL,
        barcode="8800000000000",
        official_product_name="테스트 식품",
        declared_text="365일",
        normalized_days=365,
        match_method=ShelfLifeReference.MatchMethod.EXACT_BARCODE,
        verification_status=ShelfLifeReference.VerificationStatus.VERIFIED,
        verified_by=warehouse_operator,
    )
    current = _observation(
        actor=warehouse_operator,
        received_on=date(2026, 4, 20),
        remaining_days=30,
        key="near-current",
    )
    first = assess_observation(current)
    assert first.automatic_status == ExpiryAssessment.Status.REVIEW_INSUFFICIENT

    policy = ExpiryPolicy.objects.get(warehouse="MAIN")
    policy.near_expiry_enabled = True
    policy.save()
    second = assess_observation(current)
    assert second.automatic_status == ExpiryAssessment.Status.REVIEW_NEAR_EXPIRY


@pytest.mark.django_db
def test_sample_import_is_idempotent(warehouse_operator):
    first_upload = SimpleUploadedFile("expiry.xlsx", _sample_workbook())
    first_parsed = parse_expiry_workbook(first_upload)
    first = import_expiry_observations(
        warehouse="MAIN",
        source_name="expiry.xlsx",
        parsed=first_parsed,
        actor=warehouse_operator,
    )
    second_upload = SimpleUploadedFile("expiry.xlsx", _sample_workbook())
    second_parsed = parse_expiry_workbook(second_upload)
    second = import_expiry_observations(
        warehouse="MAIN",
        source_name="expiry.xlsx",
        parsed=second_parsed,
        actor=warehouse_operator,
    )

    assert first.created_count == 1
    assert second.created_count == 0
    assert second.duplicate_count == 1
    assert ExpiryObservation.objects.count() == 1


@pytest.mark.django_db
def test_expiry_dashboard_requires_warehouse_role(client, warehouse_operator, operator):
    client.force_login(warehouse_operator)
    assert client.get(reverse("expiry:dashboard")).status_code == 200
    assert client.get(reverse("expiry:upload")).status_code == 200
    assert client.get(reverse("expiry:policy")).status_code == 200
    assert client.get(reverse("expiry:reference-lookup")).status_code == 200
    client.force_login(operator)
    assert client.get(reverse("expiry:dashboard")).status_code == 403

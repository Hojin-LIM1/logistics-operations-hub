import json
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import urlsplit
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile, UploadedFile
from django.test import Client, override_settings
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.expiry.forms import ExpiryUploadForm, ManualReferenceForm
from apps.expiry.integrations.mfds import MfdsI1250Client
from apps.expiry.models import ExpiryObservation, ExpiryPolicy
from apps.expiry.services import assess_observation
from apps.expiry.uploads import parse_expiry_workbook
from apps.inventory.uploads import parse_inventory_upload
from common.errors import DomainError


def _official_response() -> bytes:
    return json.dumps(
        {
            "I1250": {
                "RESULT": {"CODE": "INFO-000", "MSG": "정상"},
                "row": [
                    {
                        "PRDLST_REPORT_NO": "20260001",
                        "PRDLST_NM": "상온_공식상품",
                        "BSSH_NM": "제조사/사업부",
                        "PRDLST_DCNM": "소스류",
                        "POG_DAYCNT": "제조일로부터 12개월",
                    }
                ],
            }
        },
        ensure_ascii=False,
    ).encode()


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def read(self):
        return _official_response()


def _compression_bomb_like_xlsx() -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        archive.writestr("[Content_Types].xml", " " * 2_000_000)
    return output.getvalue()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "url_name",
    (
        "expiry:upload",
        "expiry:policy",
        "expiry:reference-lookup",
        "expiry:reference-confirm",
        "expiry:reference-manual",
    ),
)
def test_expiry_post_endpoints_reject_missing_csrf(warehouse_operator, url_name):
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(warehouse_operator)

    response = csrf_client.post(reverse(url_name), {})

    assert response.status_code == 403


@pytest.mark.django_db
def test_expiry_review_endpoint_rejects_missing_csrf(warehouse_operator):
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(warehouse_operator)

    response = csrf_client.post(reverse("expiry:review", args=[uuid4()]), {})

    assert response.status_code == 403


@pytest.mark.django_db
@pytest.mark.parametrize(
    "url_name",
    ("expiry:dashboard", "expiry:upload", "expiry:policy", "expiry:reference-lookup"),
)
def test_non_warehouse_operator_cannot_access_expiry_module(client, operator, url_name):
    client.force_login(operator)

    response = client.get(reverse(url_name))

    assert response.status_code == 403


@pytest.mark.django_db
@override_settings(MFDS_API_KEY="must-never-appear-in-html")
def test_mfds_api_key_is_not_rendered(client, warehouse_operator):
    client.force_login(warehouse_operator)

    response = client.get(reverse("expiry:reference-lookup"))

    assert response.status_code == 200
    assert b"must-never-appear-in-html" not in response.content


@pytest.mark.django_db
def test_stored_product_and_review_text_are_html_escaped(client, warehouse_operator):
    payload = '<script>alert("stored-xss")</script><img src=x onerror=alert(1)>'
    received_on = date(2026, 8, 19)
    observation = ExpiryObservation.objects.create(
        warehouse="MAIN",
        sku="XSS-001",
        product_name=f"상온_{payload}",
        temperature=ExpiryObservation.Temperature.AMBIENT,
        location=payload,
        received_on=received_on,
        expiration_on=received_on + timedelta(days=90),
        remaining_days=90,
        source_name=payload,
        source_sheet="유통기한_표본",
        source_row=2,
        source_sha256="f" * 64,
        idempotency_key="security-xss-observation",
        recorded_by=warehouse_operator,
    )
    assess_observation(observation)
    client.force_login(warehouse_operator)

    detail_url = reverse("expiry:detail", args=[observation.id])
    response = client.get(detail_url)
    review_response = client.post(
        reverse("expiry:review", args=[observation.id]),
        {"review_status": "SUPPLIER_CHECK", "review_memo": payload},
        follow=True,
    )

    assert response.status_code == 200
    assert review_response.status_code == 200
    for body in (response.content.decode(), review_response.content.decode()):
        assert payload not in body
        assert "&lt;script&gt;" in body
        assert "onerror=alert(1)&gt;" in body


@pytest.mark.django_db
def test_session_cookie_has_browser_security_attributes(client, warehouse_operator):
    response = client.post(
        reverse("login"),
        {"username": warehouse_operator.username, "password": "test-pass"},
    )

    assert response.status_code == 302
    session_cookie = response.cookies["sessionid"]

    assert session_cookie["httponly"] is True
    assert session_cookie["samesite"] == "Lax"


@pytest.mark.django_db
def test_request_id_rejects_header_injection_and_accepts_safe_value(client):
    injected = client.get("/health/", HTTP_X_REQUEST_ID="good\r\nX-Forged: yes")
    oversized = client.get("/health/", HTTP_X_REQUEST_ID="x" * 101)
    safe = client.get("/health/", HTTP_X_REQUEST_ID="safe-request_01:retry")

    assert injected["X-Request-ID"] != "good\r\nX-Forged: yes"
    assert "\r" not in injected["X-Request-ID"]
    assert "\n" not in injected["X-Request-ID"]
    assert oversized["X-Request-ID"] != "x" * 101
    assert safe["X-Request-ID"] == "safe-request_01:retry"


def test_mfds_client_uses_fixed_https_host_and_percent_encoded_filters():
    with patch("apps.expiry.integrations.mfds.urlopen", return_value=_Response()) as mocked:
        products = MfdsI1250Client(api_key="secret/key").search(
            product_name="제품/이름?x=1\nignored",
            manufacturer="제조사/사업부",
            limit=100_000,
        )

    request = mocked.call_args.args[0]
    parsed_url = urlsplit(request.full_url)
    assert parsed_url.scheme == "https"
    assert parsed_url.hostname == "openapi.foodsafetykorea.go.kr"
    assert "/json/1/1000/" in parsed_url.path
    assert "%2F" in request.full_url
    assert "%0A" in request.full_url
    assert products[0].report_no == "20260001"


def test_mfds_transport_error_does_not_expose_api_key():
    with (
        patch(
            "apps.expiry.integrations.mfds.urlopen",
            side_effect=URLError("network unavailable"),
        ),
        pytest.raises(DomainError) as error,
    ):
        MfdsI1250Client(api_key="top-secret-api-key").search(report_no="20260001")

    assert error.value.code == "MFDS_API_UNAVAILABLE"
    assert "top-secret-api-key" not in error.value.message


def test_reference_form_requires_stable_external_identifier():
    form = ManualReferenceForm(
        data={
            "warehouse": "MAIN",
            "sku": "FOOD-001",
            "official_product_name": "상온_테스트",
            "manufacturer": "테스트 제조사",
            "report_no": "",
            "barcode": "",
            "declared_text": "제조일로부터 12개월",
            "normalized_days": 360,
        }
    )

    assert form.is_valid() is False
    assert "품목제조보고번호 또는 바코드" in str(form.non_field_errors())


@pytest.mark.parametrize("name", ("expiry.xlsm", "expiry.exe", "expiry.xlsx.exe"))
def test_expiry_upload_rejects_extension_spoofing(name):
    form = ExpiryUploadForm(
        data={"warehouse": "MAIN"},
        files={"file": SimpleUploadedFile(name, b"not-a-workbook")},
    )

    assert form.is_valid() is False


def test_expiry_upload_rejects_declared_size_over_limit_without_parsing():
    upload = UploadedFile(
        file=BytesIO(b"tiny"),
        name="expiry.xlsx",
        size=30 * 1024 * 1024 + 1,
    )
    form = ExpiryUploadForm(data={"warehouse": "MAIN"}, files={"file": upload})

    assert form.is_valid() is False
    assert "30MB" in str(form.errors)


@pytest.mark.xfail(
    strict=True,
    reason="SEC-MED-001: OOXML 압축률/압축해제 크기 사전검사가 아직 없다.",
)
@pytest.mark.parametrize("parser", (parse_expiry_workbook, parse_inventory_upload))
def test_ooxml_extreme_compression_ratio_is_rejected_by_security_preflight(parser):
    upload = SimpleUploadedFile("bomb.xlsx", _compression_bomb_like_xlsx())

    with pytest.raises(DomainError) as error:
        parser(upload)

    assert error.value.code == "UNSAFE_OOXML"


@pytest.mark.django_db
@pytest.mark.xfail(
    strict=True,
    reason="SEC-LOW-001: 유통기한 정책 GET이 get_or_create로 DB를 변경한다.",
)
def test_expiry_policy_get_is_side_effect_free(client, warehouse_operator):
    client.force_login(warehouse_operator)
    before = ExpiryPolicy.objects.count()

    response = client.get(reverse("expiry:policy"), {"warehouse": "GET-MUTATION"})

    assert response.status_code == 200
    assert ExpiryPolicy.objects.count() == before


@pytest.mark.xfail(
    strict=True,
    reason="SEC-MED-002: Waitress 기본 1GB 대신 명시적 요청 본문 상한이 필요하다.",
)
def test_waitress_startup_caps_request_body_before_django_upload_parsing():
    project_root = Path(__file__).resolve().parents[2]
    startup_script = (project_root / "scripts" / "start_hub.ps1").read_text(encoding="utf-8")

    assert "--max-request-body-size=33554432" in startup_script


@pytest.mark.xfail(
    strict=True,
    reason="SEC-MED-003: 재현 가능한 설치를 위한 해시 고정 의존성 lock 파일이 없다.",
)
def test_runtime_dependencies_are_locked_with_hashes():
    backend_root = Path(__file__).resolve().parents[1]
    lock_file = backend_root / "requirements.lock"

    assert lock_file.is_file()
    content = lock_file.read_text(encoding="utf-8")
    assert "django==" in content.lower()
    assert "openpyxl==" in content.lower()
    assert "waitress==" in content.lower()
    assert "--hash=sha256:" in content.lower()


@pytest.mark.xfail(
    strict=True,
    reason="SEC-HIGH-001: compose가 DEBUG/runserver/고정 비밀번호/DB 공개 포트를 포함한다.",
)
def test_compose_profile_does_not_ship_deployable_insecure_defaults():
    backend_root = Path(__file__).resolve().parents[1]
    compose = (backend_root / "compose.yaml").read_text(encoding="utf-8").lower()

    assert "runserver" not in compose
    assert 'django_debug: "true"' not in compose
    assert "local-compose-secret" not in compose
    assert "postgres_password: pms_inventory" not in compose
    assert '"5432:5432"' not in compose


@pytest.mark.django_db
@pytest.mark.xfail(
    strict=True,
    reason="SEC-MED-004: 반품 생성 UI가 미들웨어에서 정제한 request_id를 우회한다.",
)
def test_return_creation_persists_only_sanitized_request_id(client, operator, order_bundle):
    _, order_item, _ = order_bundle
    client.force_login(operator)

    response = client.post(
        reverse("returns-operations:create"),
        {
            "order_item": str(order_item.id),
            "quantity": 1,
            "reason_code": "SECURITY_TEST",
            "reason": "request id validation",
        },
        HTTP_X_REQUEST_ID="x" * 101,
    )

    audit = AuditLog.objects.get(action="RETURN_CREATED")
    assert response.status_code == 302
    assert audit.request_id == response["X-Request-ID"]
    assert len(audit.request_id) <= 100


@pytest.mark.django_db
@pytest.mark.xfail(
    strict=True,
    reason="SEC-LOW-002: Outbox 처리 후 next 파라미터가 외부 URL로 리다이렉트될 수 있다.",
)
def test_outbox_next_redirect_is_restricted_to_local_paths(client, finance_operator):
    client.force_login(finance_operator)

    response = client.post(
        reverse("returns-operations:process-outbox"),
        {"next": "https://attacker.invalid/phishing"},
    )

    assert response.status_code == 302
    assert response["Location"].startswith("/")
    assert "attacker.invalid" not in response["Location"]


@pytest.mark.xfail(
    strict=True,
    reason="SEC-MED-005: C# Excel COM 어댑터가 UsedRange 전체 할당 전 크기를 제한하지 않는다.",
)
def test_inbound_excel_reader_caps_used_range_before_memory_allocation():
    project_root = Path(__file__).resolve().parents[2]
    reader = (project_root / "modules" / "inbound" / "source" / "ExcelData.cs").read_text(
        encoding="utf-8"
    )

    assert "MaximumInputRows" in reader
    assert "MaximumInputColumns" in reader
    assert "MaximumInputCells" in reader

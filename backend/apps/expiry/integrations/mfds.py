import hashlib
import json
import re
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from common.errors import DomainError

OFFICIAL_INFO_URL = (
    "https://www.foodsafetykorea.go.kr/api/openApiInfo.do?"
    "menu_grp=MENU_GRP31&menu_no=656&svc_no=I1250&svc_type_cd=API_TYPE06"
)


@dataclass(frozen=True)
class MfdsProduct:
    report_no: str
    product_name: str
    manufacturer: str
    product_type: str
    declared_text: str
    normalized_days: int | None
    payload_sha256: str


def normalize_declared_days(value: str) -> int | None:
    text = str(value or "").strip()
    if not text or ("까지" in text and not re.search(r"\d+\s*(년|개월|월|일)", text)):
        return None
    total = 0.0
    matched = False
    for pattern, multiplier in (
        (r"(\d+(?:\.\d+)?)\s*년", 365),
        (r"(\d+(?:\.\d+)?)\s*(?:개월|개월간)", 30),
        (r"(\d+(?:\.\d+)?)\s*일", 1),
    ):
        found = re.findall(pattern, text)
        if found:
            matched = True
            total += sum(float(number) * multiplier for number in found)
    return round(total) if matched and total > 0 else None


class MfdsI1250Client:
    service_id = "I1250"

    def __init__(self, *, api_key: str, timeout_seconds: float = 8.0):
        self.api_key = api_key.strip()
        self.timeout_seconds = timeout_seconds

    def search(
        self,
        *,
        product_name: str = "",
        report_no: str = "",
        manufacturer: str = "",
        limit: int = 100,
    ) -> list[MfdsProduct]:
        if not self.api_key:
            raise DomainError(
                "MFDS_API_KEY_REQUIRED",
                "식품안전나라 OpenAPI 인증키가 설정되지 않았습니다.",
            )
        filters: list[tuple[str, str]] = []
        if report_no.strip():
            filters.append(("PRDLST_REPORT_NO", report_no.strip()))
        if product_name.strip():
            filters.append(("PRDLST_NM", product_name.strip()))
        if manufacturer.strip():
            filters.append(("BSSH_NM", manufacturer.strip()))
        if not filters:
            raise DomainError(
                "MFDS_SEARCH_REQUIRED",
                "상품명 또는 품목제조보고번호를 입력해 주세요.",
            )
        safe_limit = min(max(int(limit), 1), 1000)
        filter_path = "/".join(
            quote(f"{field}={value}", safe="=") for field, value in filters
        )
        url = (
            "https://openapi.foodsafetykorea.go.kr/api/"
            f"{quote(self.api_key, safe='')}/{self.service_id}/json/1/{safe_limit}/{filter_path}"
        )
        request = Request(url, headers={"User-Agent": "PMSInventoryOperationsHub/0.2"})
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                payload = response.read()
        except (HTTPError, URLError, TimeoutError) as exc:
            raise DomainError(
                "MFDS_API_UNAVAILABLE",
                f"식품안전나라 조회에 실패했습니다: {exc}",
            ) from exc
        try:
            decoded = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DomainError(
                "MFDS_INVALID_RESPONSE",
                "식품안전나라 응답 형식이 올바르지 않습니다.",
            ) from exc
        service = decoded.get(self.service_id) or {}
        result = service.get("RESULT") or {}
        code = str(result.get("CODE") or "").upper()
        if code and code not in {"INFO-000", "INFO-200"}:
            message = result.get("MSG") or "조회 오류"
            if code == "INFO-200":
                return []
            raise DomainError("MFDS_API_ERROR", f"식품안전나라 {code}: {message}")
        products: list[MfdsProduct] = []
        for row in service.get("row") or []:
            canonical = json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf-8")
            declared = str(
                row.get("POG_DAYCNT") or row.get("QLITY_MNTNC_TMLMT_DAYCNT") or ""
            ).strip()
            products.append(
                MfdsProduct(
                    report_no=str(row.get("PRDLST_REPORT_NO") or "").strip(),
                    product_name=str(row.get("PRDLST_NM") or "").strip(),
                    manufacturer=str(row.get("BSSH_NM") or "").strip(),
                    product_type=str(row.get("PRDLST_DCNM") or "").strip(),
                    declared_text=declared,
                    normalized_days=normalize_declared_days(declared),
                    payload_sha256=hashlib.sha256(canonical).hexdigest(),
                )
            )
        return products

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO

from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel

from common.errors import DomainError

HEADER_ALIASES = {
    "sample_key": {"표본키", "검토키", "대표관리번호", "관리번호"},
    "sku": {"상품코드", "품목코드", "이지상품코드", "sku"},
    "product_name": {"상품명", "제품명", "품명"},
    "received_on": {"입고일", "입고날짜", "최초로그일", "기준일자"},
    "expiration_on": {"유통기한", "pms유통기한", "소비기한"},
    "location": {"로케이션", "위치", "pms로케이션"},
    "quantity": {"수량", "pms수량", "입고수량"},
    "match": {"일치여부", "대조결과", "자동판정"},
}


@dataclass(frozen=True)
class ExpiryUploadRow:
    sample_key: str
    sku: str
    product_name: str
    received_on: date
    expiration_on: date
    location: str
    quantity: int | None
    source_sheet: str
    source_row: int


@dataclass(frozen=True)
class ExpiryUploadIssue:
    source_sheet: str
    source_row: int
    code: str
    message: str


@dataclass(frozen=True)
class ParsedExpiryUpload:
    rows: list[ExpiryUploadRow]
    issues: list[ExpiryUploadIssue]
    content_sha256: str


def _normalize(value: object) -> str:
    return "".join(str(value or "").strip().lower().split()).replace("_", "")


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _header_mapping(values: tuple[object, ...]) -> dict[str, int]:
    normalized = [_normalize(value) for value in values]
    mapping: dict[str, int] = {}
    for field, aliases in HEADER_ALIASES.items():
        alias_values = {_normalize(alias) for alias in aliases}
        for index, value in enumerate(normalized):
            if value in alias_values:
                mapping[field] = index
                break
    return mapping


def _parse_date(value: object) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float, Decimal)):
        serial = float(value)
        if serial <= 0:
            return None
        try:
            converted = from_excel(serial)
        except (ValueError, OverflowError):
            return None
        return converted.date() if isinstance(converted, datetime) else converted
    raw = _text(value)
    if not raw or raw in {"0", "#VALUE!", "#N/A", "-"}:
        return None
    if re.fullmatch(r"\d+(\.0+)?", raw):
        try:
            return _parse_date(float(raw))
        except ValueError:
            return None
    for fmt in ("%Y-%m-%d", "%Y.%m.%d", "%Y/%m/%d", "%Y%m%d", "%y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def parse_date_value(value: object) -> date | None:
    """공통 입고 연동에서 쓰는 엄격한 날짜 변환 진입점."""
    return _parse_date(value)


def _quantity(value: object) -> int | None:
    raw = _text(value).replace(",", "")
    if not raw:
        return None
    try:
        number = Decimal(raw)
    except (InvalidOperation, ValueError):
        return None
    if number != number.to_integral_value():
        return None
    return int(number)


def _cell(values: tuple[object, ...], mapping: dict[str, int], field: str) -> object:
    index = mapping.get(field)
    if index is None or index >= len(values):
        return None
    return values[index]


def _find_source_sheet(workbook):
    preferred = ("유통기한_표본", "유통기한 표본", "유통기한_이상검토")
    for name in preferred:
        if name in workbook.sheetnames:
            sheet = workbook[name]
            for row_number, values in enumerate(
                sheet.iter_rows(min_row=1, max_row=20, values_only=True),
                start=1,
            ):
                mapping = _header_mapping(values)
                if {"sku", "received_on", "expiration_on"}.issubset(mapping):
                    return sheet, row_number, mapping
    for sheet in workbook.worksheets:
        for row_number, values in enumerate(
            sheet.iter_rows(min_row=1, max_row=30, values_only=True),
            start=1,
        ):
            mapping = _header_mapping(values)
            if {"sku", "received_on", "expiration_on"}.issubset(mapping):
                return sheet, row_number, mapping
    raise DomainError(
        "EXPIRY_HEADERS_NOT_FOUND",
        "상품코드·입고일·유통기한 열이 있는 시트를 찾지 못했습니다.",
    )


def parse_expiry_workbook(uploaded_file) -> ParsedExpiryUpload:
    data = uploaded_file.read()
    if not data:
        raise DomainError("EMPTY_UPLOAD", "업로드 파일이 비어 있습니다.")
    if not uploaded_file.name.lower().endswith(".xlsx"):
        raise DomainError("UNSUPPORTED_FILE", "유통기한 표본은 .xlsx 파일만 지원합니다.")
    try:
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise DomainError("INVALID_XLSX", f"엑셀 파일을 읽지 못했습니다: {exc}") from exc
    try:
        sheet, header_row, mapping = _find_source_sheet(workbook)
        rows: list[ExpiryUploadRow] = []
        issues: list[ExpiryUploadIssue] = []
        for source_row, values in enumerate(
            sheet.iter_rows(min_row=header_row + 1, values_only=True),
            start=header_row + 1,
        ):
            sku = _text(_cell(values, mapping, "sku"))
            if not sku and all(not _text(value) for value in values):
                continue
            match_value = _normalize(_cell(values, mapping, "match"))
            if "match" in mapping and match_value and match_value not in {
                "일치",
                "정상",
                "정상범위",
                "match",
                "matched",
                "ok",
            }:
                continue
            received_on = _parse_date(_cell(values, mapping, "received_on"))
            expiration_on = _parse_date(_cell(values, mapping, "expiration_on"))
            if not sku:
                issues.append(
                    ExpiryUploadIssue(
                        sheet.title,
                        source_row,
                        "SKU_REQUIRED",
                        "상품코드가 비어 있습니다.",
                    )
                )
                continue
            if received_on is None:
                issues.append(
                    ExpiryUploadIssue(
                        sheet.title,
                        source_row,
                        "INVALID_RECEIVED_DATE",
                        "입고일을 날짜로 해석할 수 없습니다.",
                    )
                )
                continue
            if expiration_on is None:
                issues.append(
                    ExpiryUploadIssue(
                        sheet.title,
                        source_row,
                        "INVALID_EXPIRATION_DATE",
                        "유통기한을 날짜로 해석할 수 없습니다.",
                    )
                )
                continue
            rows.append(
                ExpiryUploadRow(
                    sample_key=_text(_cell(values, mapping, "sample_key")),
                    sku=sku,
                    product_name=_text(_cell(values, mapping, "product_name")),
                    received_on=received_on,
                    expiration_on=expiration_on,
                    location=_text(_cell(values, mapping, "location")),
                    quantity=_quantity(_cell(values, mapping, "quantity")),
                    source_sheet=sheet.title,
                    source_row=source_row,
                )
            )
    finally:
        workbook.close()
    rows.sort(key=lambda row: (row.received_on, row.sku, row.source_row))
    return ParsedExpiryUpload(
        rows=rows,
        issues=issues,
        content_sha256=hashlib.sha256(data).hexdigest(),
    )

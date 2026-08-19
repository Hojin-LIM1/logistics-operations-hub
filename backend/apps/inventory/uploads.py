import csv
import hashlib
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
from pathlib import Path

from openpyxl import load_workbook

from apps.inventory.services.inventory import PmsRow
from common.errors import DomainError

HEADER_ALIASES = {
    "sku": {"상품코드", "품목코드", "sku", "이지상품코드"},
    "product_name": {"상품명", "제품명", "품명", "이지상품명"},
    "location": {"로케이션", "위치", "pms로케이션"},
    "lot_expiration": {"유통기한", "lot", "로트", "lot/유통기한"},
    "quantity": {"수량", "재고수량", "pms수량", "입고수량"},
    "match": {"일치여부", "대조결과"},
    "received_on": {"입고일", "입고날짜", "기준일자"},
}


@dataclass(frozen=True)
class ParsedUpload:
    rows: list[PmsRow]
    content_sha256: str


def _normalize_header(value: object) -> str:
    return "".join(str(value or "").strip().lower().split())


def _map_headers(headers: list[object]) -> dict[str, int]:
    normalized = [_normalize_header(value) for value in headers]
    result: dict[str, int] = {}
    for field, aliases in HEADER_ALIASES.items():
        normalized_aliases = {_normalize_header(alias) for alias in aliases}
        for index, value in enumerate(normalized):
            if value in normalized_aliases:
                result[field] = index
                break
    missing = [name for name in ("sku", "quantity") if name not in result]
    if missing:
        raise DomainError(
            "INVALID_UPLOAD_HEADERS",
            "필수 열을 찾을 수 없습니다: 상품코드, 수량(PMS 수량/입고 수량)",
        )
    return result


def _cell(row: list[object], mapping: dict[str, int], field: str) -> object:
    index = mapping.get(field)
    if index is None or index >= len(row):
        return ""
    return row[index]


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


def _quantity(value: object, line_number: int, *, non_negative: bool) -> int:
    raw = _text(value).replace(",", "")
    try:
        number = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise DomainError(
            "INVALID_QUANTITY",
            f"{line_number}행 수량 '{raw}'을 정수로 해석할 수 없습니다.",
        ) from None
    if number != number.to_integral_value():
        raise DomainError("INVALID_QUANTITY", f"{line_number}행 수량은 정수여야 합니다.")
    quantity = int(number)
    if non_negative and quantity < 0:
        raise DomainError("INVALID_QUANTITY", f"{line_number}행 PMS 수량은 음수일 수 없습니다.")
    return quantity


def _read_rows(filename: str, data: bytes) -> list[list[object]]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".xlsx":
        try:
            workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
            sheet = workbook.active
            return [list(row) for row in sheet.iter_rows(values_only=True)]
        except Exception as exc:
            raise DomainError("INVALID_XLSX", f"엑셀 파일을 읽지 못했습니다: {exc}") from exc
    if suffix == ".csv":
        decoded = None
        for encoding in ("utf-8-sig", "cp949"):
            try:
                decoded = data.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if decoded is None:
            raise DomainError("INVALID_CSV_ENCODING", "CSV는 UTF-8 또는 CP949여야 합니다.")
        return [list(row) for row in csv.reader(StringIO(decoded))]
    raise DomainError("UNSUPPORTED_FILE", "지원 형식은 .xlsx 또는 .csv입니다.")


def parse_inventory_upload(uploaded_file, *, inbound_only: bool = False) -> ParsedUpload:
    data = uploaded_file.read()
    if not data:
        raise DomainError("EMPTY_UPLOAD", "업로드 파일이 비어 있습니다.")
    raw_rows = _read_rows(uploaded_file.name, data)
    if not raw_rows:
        raise DomainError("EMPTY_UPLOAD", "업로드 파일에 행이 없습니다.")
    mapping = _map_headers(raw_rows[0])
    rows: list[PmsRow] = []
    for line_number, raw_row in enumerate(raw_rows[1:], start=2):
        sku = _text(_cell(raw_row, mapping, "sku"))
        if not sku and all(not _text(value) for value in raw_row):
            continue
        if inbound_only and "match" in mapping:
            match_value = _normalize_header(_cell(raw_row, mapping, "match"))
            if match_value and match_value not in {"일치", "match", "matched", "ok", "정상"}:
                continue
        quantity = _quantity(
            _cell(raw_row, mapping, "quantity"),
            line_number,
            non_negative=not inbound_only,
        )
        if inbound_only and quantity <= 0:
            raise DomainError("INVALID_QUANTITY", f"{line_number}행 입고 수량은 양수여야 합니다.")
        rows.append(
            PmsRow(
                sku=sku,
                product_name=_text(_cell(raw_row, mapping, "product_name")),
                location=_text(_cell(raw_row, mapping, "location")),
                lot_expiration=_text(_cell(raw_row, mapping, "lot_expiration")),
                quantity=quantity,
                received_on=_text(_cell(raw_row, mapping, "received_on")),
                line_number=line_number,
            )
        )
    return ParsedUpload(rows=rows, content_sha256=hashlib.sha256(data).hexdigest())

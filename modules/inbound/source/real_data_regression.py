from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from openpyxl import load_workbook


WORKERS = {"\uc131\ubcf5\uc9c4", "\uc11c\ud6a8\uc900", "\ubc15\ub2e4\uc19c"}
EXPECTED = {
    "2026-08-01": (0, 0, 0, 0, 0),
    "2026-08-02": (0, 0, 0, 0, 0),
    "2026-08-03": (170, 158, 0, 12, 11),
    "2026-08-04": (223, 202, 0, 21, 25),
}


def clean(value: object) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value).replace("\xa0", " ")).strip()


def normalized_date(value: object) -> str:
    if value in (None, "", 0):
        return ""
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    text = clean(value)
    match = re.search(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if match:
        return f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
    return text[:10]


def quantity(value: object) -> Decimal:
    try:
        return Decimal(clean(value).replace(",", ""))
    except (InvalidOperation, ValueError):
        return Decimal(0)


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: real_data_regression.py <automation-workbook.xlsx>", file=sys.stderr)
        return 2

    workbook = load_workbook(sys.argv[1], read_only=True, data_only=True, keep_links=False)
    pms: dict[str, list[dict[str, object]]] = defaultdict(list)
    ez: dict[str, list[dict[str, object]]] = defaultdict(list)
    try:
        for row_number, row in enumerate(workbook["PMS_ALL"].iter_rows(values_only=True)):
            if row_number == 0:
                continue
            pms[normalized_date(row[0])].append(
                {
                    "location": clean(row[4]),
                    "code": clean(row[5]),
                    "expiration": normalized_date(row[7]),
                    "quantity": quantity(row[8]),
                }
            )

        for row_number, row in enumerate(workbook["EzAdmin_ALL"].iter_rows(values_only=True)):
            if row_number == 0:
                continue
            work_quantity = quantity(row[14])
            if work_quantity == 0 or clean(row[15]) not in WORKERS:
                continue
            ez[normalized_date(row[17])].append(
                {
                    "location": clean(row[9]),
                    "code": clean(row[4]),
                    "expiration": normalized_date(row[8]),
                    "quantity": work_quantity,
                }
            )
    finally:
        workbook.close()

    actual: dict[str, tuple[int, int, int, int, int]] = {}
    carry: list[dict[str, object]] = []
    current = date(2026, 8, 1)
    end = date(2026, 8, 4)
    while current <= end:
        day = current.isoformat()
        combined = [dict(row) for row in carry] + [dict(row) for row in pms[day]]
        combined.sort(key=lambda row: (str(row["code"]), str(row["expiration"]), Decimal(row["quantity"])))
        duplicate_groups = sum(
            1 for count in Counter((row["code"], row["quantity"]) for row in combined).values() if count > 1
        )
        matched = mismatched = 0
        next_carry: list[dict[str, object]] = []
        used_ez_rows: set[int] = set()
        for pms_row in combined:
            candidates = [
                (index, ez_row)
                for index, ez_row in enumerate(ez[day])
                if index not in used_ez_rows
                and ez_row["code"] == pms_row["code"]
                and ez_row["expiration"] == pms_row["expiration"]
                and ez_row["location"] == pms_row["location"]
            ]
            selected = next(
                (candidate for candidate in candidates if candidate[1]["quantity"] == pms_row["quantity"]),
                candidates[0] if candidates else None,
            )
            if selected is None:
                next_carry.append(dict(pms_row))
            else:
                selected_index, selected_row = selected
                used_ez_rows.add(selected_index)
                if selected_row["quantity"] == pms_row["quantity"]:
                    matched += 1
                else:
                    mismatched += 1
        actual[day] = (len(combined), matched, mismatched, len(next_carry), duplicate_groups)
        carry = next_carry
        current += timedelta(days=1)

    for day in sorted(actual):
        print(day, actual[day])
    if actual != EXPECTED:
        print("REAL-DATA REGRESSION FAILED", file=sys.stderr)
        print("expected:", EXPECTED, file=sys.stderr)
        print("actual:", actual, file=sys.stderr)
        return 1
    print("REAL-DATA REGRESSION PASSED: 4 daily snapshots")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

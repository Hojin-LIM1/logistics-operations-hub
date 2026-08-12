"""Generate privacy-free input fixtures and run one complete v3 demonstration."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

from openpyxl import Workbook
from openpyxl.styles import Border, Side
from openpyxl.worksheet.worksheet import Worksheet

from .models import ProcessingRequest, ProcessingResult
from .service import process_attendance


def _attendance_target(path: Path) -> None:
    workbook = Workbook()
    sheet = cast(Worksheet, workbook.active)
    sheet.title = "출근부찐"
    sheet["A1"] = "일자 : 2026-07-20"
    headers = [
        "구간",
        "소속",
        "성명",
        "출근",
        "퇴근",
        "비고",
        "구분",
        "구간",
        "소속",
        "성명",
        "출근",
        "퇴근",
        "비고",
        "구분",
    ]
    for column, value in enumerate(headers, start=1):
        sheet.cell(4, column).value = value
    thin = Side(style="thin", color="000000")
    for row in range(5, 15):
        sheet.row_dimensions[row].height = 23
        for column in range(1, 15):
            sheet.cell(row, column).border = Border(left=thin, right=thin, top=thin, bottom=thin)
    workbook.save(path)
    workbook.close()


def _caps_source(path: Path) -> None:
    workbook = Workbook()
    sheet = cast(Worksheet, workbook.active)
    sheet.title = "CAPS"
    sheet.append(["근무일자", "성명", "출근", "퇴근"])
    sheet.append(["2026-07-21", "테스트직원A", "08:45", "+03:38"])
    sheet.append(["2026-07-21", "테스트직원B", "14:05", None])
    sheet.append(["2026-07-21", "CAPS전용직원", "09:00", "18:00"])
    workbook.save(path)
    workbook.close()


def _caps_target(path: Path) -> None:
    workbook = Workbook()
    sheet = cast(Worksheet, workbook.active)
    sheet.title = "0720"
    sheet.append(
        [
            "이름",
            "근무일자",
            "직급",
            "출근",
            "퇴근",
            "지문",
            "비고",
            "요약",
            "CAPS 특이사항",
        ]
    )
    sheet.append(["기존1", "2026-07-20", "일반", "09:00", "18:00", None, None, 1, None])
    sheet.append(["기존2", "2026-07-20", "일반", "09:00", "18:00", None, None, 1, None])
    sheet.append(["합계", None, None, None, None, None, None, "=SUM(H2:H3)", None])
    workbook.save(path)
    workbook.close()


def create_and_run_demo(output_dir: Path) -> ProcessingResult:
    root = output_dir.expanduser().resolve()
    inputs = root / "demo-inputs"
    results = root / "demo-results"
    inputs.mkdir(parents=True, exist_ok=True)

    manual_json = inputs / "reviewed_ocr.json"
    caps_source = inputs / "20260722.xlsx"
    attendance_target = inputs / "7월(0720).xlsx"
    caps_target = inputs / "26년7월 캡스(0720).xlsx"
    manual_json.write_text(
        json.dumps(
            {
                "work_date": "2026-07-21",
                "workers": [
                    {
                        "source_row": 13,
                        "side": "left",
                        "section": "주간 09:00~18:00",
                        "company": "유진",
                        "name": "테스트직원A",
                        "category": "장비/입고",
                        "manual_in": "08:50",
                        "manual_out": "18:20",
                        "note": "V",
                        "name_yellow": True,
                        "ocr_confidence": 0.98,
                        "review_required": False,
                    },
                    {
                        "source_row": 14,
                        "side": "right",
                        "section": "석간 14:00~22:00",
                        "company": "한울",
                        "name": "테스트직원B",
                        "category": "일반/출고",
                        "manual_in": "14:00",
                        "manual_out": "22:30",
                        "note": "신규",
                        "ocr_confidence": 0.97,
                        "review_required": False,
                    },
                ],
                "review_items": [],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    _caps_source(caps_source)
    _attendance_target(attendance_target)
    _caps_target(caps_target)
    return process_attendance(
        ProcessingRequest(
            manual_json=manual_json,
            caps_file=caps_source,
            attendance_target=attendance_target,
            caps_target=caps_target,
            output_dir=results,
        )
    )

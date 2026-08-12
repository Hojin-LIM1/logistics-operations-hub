from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Border, Side

from logistics_automation.models import ProcessingRequest
from logistics_automation.service import process_attendance


def create_attendance_target(path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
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
    for row in range(5, 11):
        sheet.row_dimensions[row].height = 23
        for column in range(1, 15):
            sheet.cell(row, column).border = Border(left=thin, right=thin, top=thin, bottom=thin)
    workbook.save(path)


def create_caps_source(path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "CAPS"
    sheet.append(["근무일자", "성명", "출근", "퇴근"])
    sheet.append(["2026-07-21", "테스트직원A", "08:45", "+03:38"])
    sheet.append(["2026-07-21", "테스트직원B", "14:05", None])
    sheet.append(["2026-07-21", "CAPS전용직원", "09:00", "18:00"])
    workbook.save(path)


def create_caps_target(path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "0720"
    sheet.append(
        ["이름", "근무일자", "직급", "출근", "퇴근", "지문", "비고", "요약", "CAPS 특이사항"]
    )
    sheet.append(["기존1", "2026-07-20", "일반", "09:00", "18:00", None, None, 1, None])
    sheet.append(["기존2", "2026-07-20", "일반", "09:00", "18:00", None, None, 1, None])
    sheet.append(["합계", None, None, None, None, None, None, "=SUM(H2:H3)", None])
    workbook.save(path)


class ExcelPipelineTests(unittest.TestCase):
    def test_complete_four_input_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manual_json = root / "reviewed.json"
            caps_source = root / "20260722.xlsx"
            attendance_target = root / "7월(0720).xlsx"
            caps_target = root / "26년7월 캡스(0720).xlsx"
            output_dir = root / "outputs"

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
                ),
                encoding="utf-8",
            )
            create_caps_source(caps_source)
            create_attendance_target(attendance_target)
            create_caps_target(caps_target)

            result = process_attendance(
                ProcessingRequest(
                    manual_json=manual_json,
                    caps_file=caps_source,
                    attendance_target=attendance_target,
                    caps_target=caps_target,
                    output_dir=output_dir,
                )
            )

            self.assertTrue(result.attendance_output.exists())
            self.assertTrue(result.caps_output.exists())
            self.assertEqual(result.summary.total_people, 2)
            self.assertEqual(result.summary.caps_only_count, 1)

            original_attendance = load_workbook(attendance_target)
            self.assertEqual(original_attendance.sheetnames, ["출근부찐"])
            original_attendance.close()

            attendance = load_workbook(result.attendance_output, data_only=False)
            self.assertEqual(attendance.sheetnames[:2], ["출근부찐", "0721"])
            generated_attendance = attendance["0721"]
            self.assertEqual(generated_attendance["C5"].value, "테스트직원A")
            self.assertEqual(generated_attendance["D5"].value, "08:50")
            self.assertEqual(generated_attendance["J5"].value, "테스트직원B")
            self.assertEqual(generated_attendance["M5"].value, "신규/연장")
            attendance.close()

            caps = load_workbook(result.caps_output, data_only=False)
            self.assertEqual(caps.sheetnames[0], "0721")
            self.assertIn("CAPS_20260722", caps.sheetnames)
            self.assertIn("검증리포트_0721", caps.sheetnames)
            generated_caps = caps["0721"]
            self.assertEqual(generated_caps["A2"].value, "(유진)테스트직원A")
            self.assertTrue(str(generated_caps["D2"].value).startswith("=XLOOKUP"))
            self.assertTrue(str(generated_caps["E2"].value).startswith("=XLOOKUP"))
            self.assertEqual(generated_caps["E3"].value, "22:30")
            self.assertEqual(generated_caps["I3"].value, "Caps 상 퇴근 기록 없음")
            reference = caps["CAPS_20260722"]
            reference_values = {
                reference.cell(row, 1).value: reference.cell(row, 3).value
                for row in range(2, reference.max_row + 1)
            }
            self.assertEqual(reference_values["(유진)테스트직원A"], "+03:38")
            validation_categories = {
                caps["검증리포트_0721"].cell(row, 1).value
                for row in range(2, caps["검증리포트_0721"].max_row + 1)
            }
            self.assertIn("CAPS 전용 인원", validation_categories)
            caps.close()

            log_text = result.execution_log.read_text(encoding="utf-8")
            self.assertNotIn("테스트직원A", log_text)
            self.assertNotIn("08:45", log_text)

    def test_pending_ocr_review_stops_before_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manual_json = root / "pending.json"
            manual_json.write_text(
                json.dumps(
                    {
                        "work_date": "2026-07-21",
                        "workers": [{"name": "검수대상", "review_required": True}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            caps_source = root / "20260722.xlsx"
            attendance_target = root / "attendance.xlsx"
            caps_target = root / "caps.xlsx"
            create_caps_source(caps_source)
            create_attendance_target(attendance_target)
            create_caps_target(caps_target)
            with self.assertRaisesRegex(ValueError, "검수가 완료되지 않은"):
                process_attendance(
                    ProcessingRequest(
                        manual_json=manual_json,
                        caps_file=caps_source,
                        attendance_target=attendance_target,
                        caps_target=caps_target,
                        output_dir=root / "outputs",
                    )
                )
            self.assertFalse((root / "outputs").exists())

    def test_execution_history_records_success_without_personal_rows(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            history_dir = root / "history"
            manual_json = root / "reviewed.json"
            caps_source = root / "20260722.xlsx"
            attendance_target = root / "attendance.xlsx"
            caps_target = root / "caps.xlsx"
            manual_json.write_text(
                json.dumps(
                    {
                        "work_date": "2026-07-21",
                        "workers": [
                            {
                                "name": "개인정보테스트직원",
                                "manual_in": "09:01",
                                "manual_out": "18:02",
                                "review_required": False,
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(["근무일자", "성명", "출근", "퇴근"])
            sheet.append(["2026-07-21", "개인정보테스트직원", "09:00", "18:00"])
            workbook.save(caps_source)
            create_attendance_target(attendance_target)
            create_caps_target(caps_target)

            with patch.dict(os.environ, {"LOGISTICS_HISTORY_DIR": str(history_dir)}):
                process_attendance(
                    ProcessingRequest(
                        manual_json=manual_json,
                        caps_file=caps_source,
                        attendance_target=attendance_target,
                        caps_target=caps_target,
                        output_dir=root / "outputs",
                    )
                )

            history_text = (history_dir / "attendance.jsonl").read_text(encoding="utf-8")
            events = [json.loads(line) for line in history_text.splitlines()]
            self.assertEqual([event["status"] for event in events], ["STARTED", "SUCCEEDED"])
            self.assertEqual(events[0]["run_id"], events[1]["run_id"])
            self.assertNotIn("개인정보테스트직원", history_text)
            self.assertNotIn("09:01", history_text)
            self.assertEqual(len(events[0]["inputs"]), 4)


if __name__ == "__main__":
    unittest.main()

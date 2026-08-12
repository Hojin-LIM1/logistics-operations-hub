from __future__ import annotations

import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from logistics_automation.core import build_report_rows, normalize_time
from logistics_automation.models import (
    AutomationConfig,
    CapsAggregate,
    IntermediateDocument,
    ManualRow,
)
from logistics_automation.ocr import parse_region_text
from logistics_automation.readers import read_caps_events


class SchemaRegressionTests(unittest.TestCase):
    def test_missing_review_flag_is_rejected(self) -> None:
        """OCR review must fail closed when the producer omits the review flag."""

        with self.assertRaises(ValidationError):
            IntermediateDocument.model_validate(
                {
                    "work_date": "2026-07-21",
                    "workers": [{"name": "테스트직원"}],
                }
            )

    def test_misspelled_review_flag_is_rejected(self) -> None:
        """A typo must not be ignored and converted into a reviewed row."""

        with self.assertRaises(ValidationError):
            IntermediateDocument.model_validate(
                {
                    "work_date": "2026-07-21",
                    "workers": [
                        {
                            "name": "테스트직원",
                            "review_requred": False,
                        }
                    ],
                }
            )

    def test_unknown_runtime_config_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            AutomationConfig.model_validate({"unknown_policy": True})

    def test_manual_alias_fields_are_accepted(self) -> None:
        row = ManualRow.model_validate(
            {
                "성명": "테스트직원",
                "소속": "한울",
                "출근": "09:00",
                "퇴근": "18:00",
                "구분": "일반/출고",
                "review_required": False,
            }
        )
        self.assertEqual(row.name, "테스트직원")
        self.assertEqual(row.company, "한울")
        self.assertEqual(row.manual_in, "09:00")
        self.assertEqual(row.manual_out, "18:00")


class TimeAndIssueRegressionTests(unittest.TestCase):
    def test_invalid_boundary_times_are_rejected(self) -> None:
        self.assertIsNone(normalize_time("24:01"))
        self.assertIsNone(normalize_time("12:60"))
        self.assertIsNone(normalize_time("+24:00"))
        self.assertIsNone(normalize_time("09:00/18:00"))

    def test_next_day_and_compact_string_times_are_preserved(self) -> None:
        self.assertEqual(normalize_time("+03:38"), "+03:38")
        self.assertEqual(normalize_time("930"), "09:30")
        self.assertEqual(normalize_time("2400"), "24:00")

    def test_numeric_hhmm_is_not_silently_converted_to_midnight(self) -> None:
        self.assertIn(normalize_time(930), {"09:30", None})

    def test_missing_caps_field_is_not_also_a_time_mismatch(self) -> None:
        rows = [
            ManualRow(
                source_row=3,
                name="테스트직원",
                category="일반",
                manual_in="09:00",
                manual_out="18:00",
                review_required=False,
            )
        ]
        caps = {
            "테스트직원": CapsAggregate(
                name="테스트직원",
                check_in="09:00",
                check_out=None,
                source_rows=[2],
            )
        }
        _, issues = build_report_rows(rows, caps, date(2026, 7, 21), AutomationConfig())
        categories = {issue.category for issue in issues}
        self.assertIn("CAPS 퇴근 기록 없음", categories)
        self.assertNotIn("수기-CAPS 시간 불일치", categories)


class ReaderAndOcrRegressionTests(unittest.TestCase):
    def test_caps_reader_prefers_nonempty_current_date_sheet(self) -> None:
        matrices = [
            (
                "high-score-empty",
                [
                    ["근무일자", "성명", "출근", "퇴근", "구분"],
                    ["2026-07-20", "이전직원", "09:00", "18:00", "일반"],
                ],
            ),
            (
                "valid-current",
                [
                    ["근무일자", "성명", "출입시간"],
                    ["2026-07-21", "현재직원", "09:00"],
                ],
            ),
        ]
        with patch("logistics_automation.readers._xlsx_matrices", return_value=matrices):
            events = read_caps_events(Path("caps.xlsx"), date(2026, 7, 21))
        self.assertEqual([event.name for event in events], ["현재직원"])

    def test_caps_reader_rejects_unparseable_current_date(self) -> None:
        matrices = [
            (
                "CAPS",
                [
                    ["근무일자", "성명", "출근", "퇴근"],
                    ["날짜불명", "테스트직원", "09:00", "18:00"],
                ],
            )
        ]
        with (
            patch("logistics_automation.readers._xlsx_matrices", return_value=matrices),
            self.assertRaisesRegex(ValueError, "근무일자"),
        ):
            read_caps_events(Path("caps.xlsx"), date(2026, 7, 21))

    def test_ocr_parser_extracts_a_normal_worker_line(self) -> None:
        rows = parse_region_text(
            "유진 테스트직원 09:00 18:00 일반/출고",
            region_id="left-day",
            side="left",
            default_section="주간 09:00~18:00",
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].name, "테스트직원")
        self.assertEqual(rows[0].manual_in, "09:00")
        self.assertEqual(rows[0].manual_out, "18:00")
        self.assertTrue(rows[0].review_required)

    def test_status_only_ocr_line_is_not_a_worker(self) -> None:
        rows = parse_region_text(
            "휴무",
            region_id="left-day",
            side="left",
            default_section="주간 09:00~18:00",
        )
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()

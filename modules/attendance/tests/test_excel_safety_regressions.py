from __future__ import annotations

import os
import tempfile
import unittest
from datetime import date
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as ExcelImage
from PIL import Image

from logistics_automation.excel_writer import (
    build_attendance_workbook,
    build_caps_workbook,
    derive_output_path,
    save_outputs_transactionally,
    save_workbooks_transactionally,
)
from logistics_automation.models import AutomationConfig, ReportRow


def report_row(name: str, section: str = "") -> ReportRow:
    return ReportRow(
        source_row=1,
        work_date=date(2026, 7, 22),
        display_name=name,
        lookup_name=name,
        position="일반",
        section=section,
        category="일반/출고",
        company="유진",
        manual_in="09:00",
        manual_out="18:00",
        caps_in=None,
        caps_out=None,
        output_in="09:00",
        output_out="18:00",
        attendance_note="",
        caps_note="",
        highlighted=False,
        manual_highlighted=False,
        panel_index=0,
        review_required=False,
    )


class ExcelTemplateSafetyRegressionTests(unittest.TestCase):
    def test_attendance_copy_preserves_template_images(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target_path = root / "attendance.xlsx"
            image_buffer = BytesIO()
            Image.new("RGB", (8, 8), "red").save(image_buffer, format="PNG")
            image_buffer.seek(0)

            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "출근부찐"
            sheet.append(["구간", "소속", "성명", "출근", "퇴근", "비고", "구분"])
            sheet.add_image(ExcelImage(image_buffer), "I1")
            workbook.save(target_path)
            workbook.close()
            image_buffer.close()

            workbook = build_attendance_workbook(
                target_path,
                [report_row("테스트직원")],
                date(2026, 7, 22),
                AutomationConfig(),
            )
            try:
                self.assertEqual(
                    len(workbook["0722"]._images),
                    len(workbook["출근부찐"]._images),
                )
            finally:
                workbook.close()

    def test_attendance_rows_are_written_into_matching_section_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target_path = Path(temporary) / "attendance.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "출근부찐"
            headers = ["구간", "소속", "성명", "출근", "퇴근", "비고", "구분"]
            for column, value in enumerate(headers, start=1):
                sheet.cell(4, column).value = value
            sheet.merge_cells("A5:A6")
            sheet["A5"] = "주간"
            sheet.merge_cells("A7:A8")
            sheet["A7"] = "야간"
            sheet["A9"] = "합계"
            workbook.save(target_path)
            workbook.close()

            workbook = build_attendance_workbook(
                target_path,
                [report_row("야간직원", "야간"), report_row("주간직원", "주간")],
                date(2026, 7, 22),
                AutomationConfig(),
            )
            try:
                generated = workbook["0722"]
                self.assertEqual(generated["C5"].value, "주간직원")
                self.assertEqual(generated["C7"].value, "야간직원")
            finally:
                workbook.close()

    def test_caps_expansion_preserves_cells_after_save_and_reload(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target_path = root / "caps.xlsx"
            output_path = root / "result.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "0721"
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
            sheet.append(["기존", "2026-07-21", "일반", "09:00", "18:00", None, None, 1])
            sheet.merge_cells("A3:C3")
            sheet["A3"] = "합계"
            sheet["H3"] = "=SUM(H2:H2)"
            workbook.save(target_path)
            workbook.close()

            workbook = build_caps_workbook(
                target_path,
                [report_row("직원A"), report_row("직원B"), report_row("직원C")],
                {},
                [],
                date(2026, 7, 22),
                date(2026, 7, 23),
                AutomationConfig(),
            )
            workbook.save(output_path)
            workbook.close()

            reopened = load_workbook(output_path, data_only=False)
            try:
                report = reopened["0722"]
                self.assertEqual(report["A3"].value, "직원B")
                self.assertEqual(report["B3"].value.date(), date(2026, 7, 22))
                self.assertEqual(report["C3"].value, "일반")
                self.assertEqual(report["H5"].value, "=SUM(H2:H4)")
            finally:
                reopened.close()

    def test_output_path_never_overwrites_an_existing_result(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "7월(0721).xlsx"
            first = derive_output_path(target, root, date(2026, 7, 22))
            self.assertEqual(first.name, "7월(0722).xlsx")
            first.touch()
            second = derive_output_path(target, root, date(2026, 7, 22))
            self.assertEqual(second.name, "7월(0722)_v2.xlsx")

    def test_caps_missing_boundary_stops_even_with_inflated_max_row(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target_path = Path(temporary) / "caps.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "0721"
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
            sheet.append(["기존", "2026-07-21", "일반", "09:00", "18:00", None, None, 1])
            sheet["A10000"] = "부풀어난 사용 범위"
            workbook.save(target_path)
            workbook.close()

            with self.assertRaisesRegex(ValueError, "요약 행"):
                build_caps_workbook(
                    target_path,
                    [report_row("직원A")],
                    {},
                    [],
                    date(2026, 7, 22),
                    date(2026, 7, 23),
                    AutomationConfig(),
                )

    def test_caps_template_with_ref_formula_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target_path = Path(temporary) / "caps.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "0721"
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
            sheet.append(["기존", "2026-07-21", "일반", "=#REF!", "18:00", None, None, 1])
            sheet.append(["합계", None, None, None, None, None, None, "=SUM(H2:H2)"])
            workbook.save(target_path)
            workbook.close()

            with self.assertRaisesRegex(ValueError, "#REF"):
                build_caps_workbook(
                    target_path,
                    [report_row("직원A")],
                    {},
                    [],
                    date(2026, 7, 22),
                    date(2026, 7, 23),
                    AutomationConfig(),
                )


class WorkbookPublishRegressionTests(unittest.TestCase):
    def test_staging_failure_publishes_no_results(self) -> None:
        class FailingWorkbook:
            def __init__(self, fail: bool = False) -> None:
                self.fail = fail

            def save(self, path: Path) -> None:
                if self.fail:
                    raise OSError("simulated staging failure")
                Path(path).write_bytes(b"test")

            def close(self) -> None:
                return None

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first.xlsx"
            second = root / "second.xlsx"
            with self.assertRaisesRegex(OSError, "staging"):
                save_workbooks_transactionally(
                    [
                        (FailingWorkbook(), first),
                        (FailingWorkbook(fail=True), second),
                    ]
                )
            self.assertFalse(first.exists())
            self.assertFalse(second.exists())

    def test_publish_failure_rolls_back_the_first_result(self) -> None:
        class WorkbookStub:
            def save(self, path: Path) -> None:
                Path(path).write_bytes(b"test")

            def close(self) -> None:
                return None

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first.xlsx"
            second = root / "second.xlsx"
            real_replace = os.replace
            calls = 0

            def fail_second_replace(source: Path, target: Path) -> None:
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("simulated publish failure")
                real_replace(source, target)

            with (
                patch(
                    "logistics_automation.excel_writer.os.replace",
                    side_effect=fail_second_replace,
                ),
                self.assertRaisesRegex(OSError, "publish"),
            ):
                save_workbooks_transactionally([(WorkbookStub(), first), (WorkbookStub(), second)])
            self.assertFalse(first.exists())
            self.assertFalse(second.exists())

    def test_four_artifact_publish_failure_rolls_back_every_result(self) -> None:
        class WorkbookStub:
            def save(self, path: Path) -> None:
                Path(path).write_bytes(b"test")

            def close(self) -> None:
                return None

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            finals = [
                root / "attendance.xlsx",
                root / "caps.xlsx",
                root / "intermediate.json",
                root / "execution.txt",
            ]
            real_replace = os.replace
            calls = 0

            def fail_last_replace(source: Path, target: Path) -> None:
                nonlocal calls
                calls += 1
                if calls == 4:
                    raise OSError("simulated final artifact failure")
                real_replace(source, target)

            with (
                patch(
                    "logistics_automation.excel_writer.os.replace",
                    side_effect=fail_last_replace,
                ),
                self.assertRaisesRegex(OSError, "final artifact"),
            ):
                save_outputs_transactionally(
                    [(WorkbookStub(), finals[0]), (WorkbookStub(), finals[1])],
                    [("{}", finals[2]), ("log", finals[3])],
                )
            self.assertFalse(any(path.exists() for path in finals))


if __name__ == "__main__":
    unittest.main()

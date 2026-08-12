from __future__ import annotations

import unittest
from datetime import date

from logistics_automation.core import (
    aggregate_caps_events,
    build_report_rows,
    classify_position,
    early_late_note,
    normalize_name,
    normalize_time,
    parse_caps_date,
    summarize,
)
from logistics_automation.models import AutomationConfig, CapsEvent, ManualRow


class CorePolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = AutomationConfig()

    def test_caps_filename_and_strict_time_normalization(self) -> None:
        self.assertEqual(parse_caps_date("20260722.xls"), date(2026, 7, 22))
        self.assertEqual(normalize_time("+03:38"), "+03:38")
        self.assertEqual(normalize_time("24:00"), "24:00")
        self.assertEqual(normalize_time("O1:00"), "01:00")
        self.assertEqual(normalize_time("l6:00"), "16:00")
        self.assertEqual(normalize_time("휴무"), "휴무")
        self.assertIsNone(normalize_time("09:00/18:00"))
        self.assertIsNone(normalize_time("2026-07-21 09:00"))

    def test_name_alias_and_position_policy(self) -> None:
        self.assertEqual(normalize_name("(유진)전현민", self.config), "천현민")
        self.assertEqual(normalize_name("유진(박광현)", self.config), "박광현")
        self.assertEqual(classify_position("관리자/주간", "관리"), "관리자")
        self.assertEqual(classify_position("석간", "관리"), "장비")
        self.assertEqual(classify_position("야간", "일반/출고"), "일반")

    def test_early_and_late_schedule_note(self) -> None:
        self.assertEqual(
            early_late_note("08:50", "18:20", "09:00", "18:00"),
            "조출/연장",
        )
        self.assertEqual(
            early_late_note("16:00", "01:20", "16:00", "+01:00"),
            "연장",
        )

    def test_caps_aggregation_preserves_next_day_order(self) -> None:
        events = [
            CapsEvent(
                name="김건우",
                work_date=date(2026, 7, 21),
                check_in="14:00",
                check_out="22:00",
                source_row=2,
            ),
            CapsEvent(
                name="(유진)김건우",
                work_date=date(2026, 7, 21),
                check_out="+03:38",
                source_row=3,
            ),
        ]
        aggregate = aggregate_caps_events(events, self.config)["김건우"]
        self.assertEqual(aggregate.check_in, "14:00")
        self.assertEqual(aggregate.check_out, "+03:38")
        self.assertEqual(aggregate.source_rows, [2, 3])

    def test_manual_list_is_final_population_and_caps_has_time_priority(self) -> None:
        manual = [
            ManualRow(
                source_row=13,
                section="주간 09:00~18:00",
                name="김건우",
                category="장비/입고",
                manual_in="09:00",
                manual_out="18:00",
                note="V",
                review_required=False,
            ),
            ManualRow(
                source_row=14,
                section="석간 14:00~22:00",
                name="천현민",
                category="일반/출고",
                manual_in="14:00",
                manual_out="22:30",
                review_required=False,
            ),
        ]
        caps = aggregate_caps_events(
            [
                CapsEvent(
                    name="김건우",
                    check_in="08:55",
                    check_out="18:10",
                    source_row=2,
                ),
                CapsEvent(name="천현민", check_in="14:05", source_row=3),
                CapsEvent(
                    name="CAPS전용",
                    check_in="09:00",
                    check_out="18:00",
                    source_row=4,
                ),
            ],
            self.config,
        )
        rows, issues = build_report_rows(manual, caps, date(2026, 7, 21), self.config)
        self.assertEqual([row.lookup_name for row in rows], ["김건우", "천현민"])
        self.assertEqual(rows[0].output_in, "08:55")
        self.assertEqual(rows[0].output_out, "18:10")
        self.assertEqual(rows[1].output_in, "14:05")
        self.assertEqual(rows[1].output_out, "22:30")
        self.assertEqual(rows[1].caps_note, "Caps 상 퇴근 기록 없음")
        self.assertIn("CAPS 전용 인원", {issue.category for issue in issues})
        self.assertEqual(summarize(rows, issues).total_people, 2)

    def test_duplicate_manual_names_stop_processing(self) -> None:
        manual = [
            ManualRow(source_row=3, name="전현민", review_required=False),
            ManualRow(source_row=7, name="천현민", review_required=False),
        ]
        with self.assertRaisesRegex(ValueError, "중복 이름"):
            build_report_rows(manual, {}, date(2026, 7, 21), self.config)

    def test_five_hundred_workers_are_not_dropped(self) -> None:
        manual = [
            ManualRow(
                source_row=index + 2,
                name=f"테스트{index:03d}",
                category="일반",
                review_required=False,
            )
            for index in range(500)
        ]
        rows, _ = build_report_rows(manual, {}, date(2026, 7, 21), self.config)
        self.assertEqual(len(rows), 500)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from logistics_automation.ocr import create_ocr_candidate, detect_work_date


class OcrImageSafetyTests(unittest.TestCase):
    def test_detect_work_date_supports_printed_and_compact_forms(self) -> None:
        self.assertEqual(detect_work_date("일자 2026-07-21"), "2026-07-21")
        self.assertEqual(detect_work_date("촬영 20260721"), "2026-07-21")
        self.assertEqual(detect_work_date("2026년 7월 21일"), "2026-07-21")
        self.assertEqual(detect_work_date("2026-02-30"), "")

    def test_ocr_applies_exif_orientation_before_region_cropping(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image_path = root / "rotated.jpg"
            output_path = root / "candidate.json"
            exif = Image.Exif()
            exif[274] = 6
            Image.new("RGB", (30, 20), "white").save(image_path, exif=exif)

            observed_sizes: list[tuple[int, int]] = []

            def fake_ocr(image: Image.Image, language: str) -> str:
                observed_sizes.append(image.size)
                return "2026-07-21"

            full_image_region = [("all", 0.0, 0.0, 1.0, 1.0, "left", "주간")]
            with (
                patch("logistics_automation.ocr.OCR_REGIONS", full_image_region),
                patch("logistics_automation.ocr._tesseract_image_to_string", side_effect=fake_ocr),
            ):
                create_ocr_candidate(image_path, output_path)

            self.assertEqual(observed_sizes, [(20, 30)])
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["work_date"], "2026-07-21")


if __name__ == "__main__":
    unittest.main()

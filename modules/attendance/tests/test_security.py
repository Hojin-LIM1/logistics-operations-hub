from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from logistics_automation.security import inspect_ooxml_archive


class ArchiveSecurityTests(unittest.TestCase):
    def test_macro_part_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            workbook = Path(temporary) / "unsafe.xlsx"
            with zipfile.ZipFile(workbook, "w") as archive:
                archive.writestr("[Content_Types].xml", "<Types/>")
                archive.writestr("xl/vbaProject.bin", b"macro")
            with self.assertRaisesRegex(ValueError, "매크로"):
                inspect_ooxml_archive(workbook)

    def test_non_zip_xlsx_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            workbook = Path(temporary) / "broken.xlsx"
            workbook.write_bytes(b"not an xlsx")
            with self.assertRaisesRegex(ValueError, "정상적인 OOXML"):
                inspect_ooxml_archive(workbook)

    def test_external_link_part_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            workbook = Path(temporary) / "external-link.xlsx"
            with zipfile.ZipFile(workbook, "w") as archive:
                archive.writestr("[Content_Types].xml", "<Types/>")
                archive.writestr("xl/externalLinks/externalLink1.xml", "<externalLink/>")
            with self.assertRaisesRegex(ValueError, "외부 연결"):
                inspect_ooxml_archive(workbook)

    def test_parent_path_entry_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            workbook = Path(temporary) / "path-traversal.xlsx"
            with zipfile.ZipFile(workbook, "w") as archive:
                archive.writestr("[Content_Types].xml", "<Types/>")
                archive.writestr("../outside.bin", b"unsafe")
            with self.assertRaisesRegex(ValueError, "경로"):
                inspect_ooxml_archive(workbook)


if __name__ == "__main__":
    unittest.main()

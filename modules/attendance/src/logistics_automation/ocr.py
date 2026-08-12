"""Optional local OCR candidate generator.

This module intentionally creates review-required JSON only. It never calls the
final Excel pipeline directly.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps

from .core import normalize_time
from .models import IntermediateDocument, ManualRow

OCR_REGIONS: list[tuple[str, float, float, float, float, Literal["left", "right"], str]] = [
    ("date", 0.00, 0.00, 1.00, 0.18, "left", ""),
    ("left_manager", 0.00, 0.12, 0.50, 0.22, "left", "관리자"),
    ("left_day", 0.00, 0.28, 0.50, 0.30, "left", "주간"),
    ("left_night", 0.00, 0.55, 0.50, 0.28, "left", "야간"),
    ("left_extra", 0.00, 0.80, 0.50, 0.20, "left", ""),
    ("right_evening", 0.50, 0.12, 0.50, 0.45, "right", "석간"),
    ("right_parttime", 0.50, 0.52, 0.50, 0.48, "right", "파트타임"),
]
TIME_PATTERN = re.compile(r"\+?[OolI|]?\d{1,2}\s*(?::|;|；|\.|시)\s*\d{2}")
STATUS_PATTERN = re.compile(r"휴무|연차|결근|반차|조퇴")
HEADER_PATTERN = re.compile(r"성명|이름|소속|출근|퇴근|비고|구분|일자|날짜")
CATEGORY_PATTERN = re.compile(r"관리|장비(?:/입고|/출고|/재고)?|일반(?:/출고)?")
NAME_ALIASES = {
    "전현민": "천현민",
    "서향규": "서형규",
    "윤건응": "윤건웅",
    "조훈회": "조훈희",
}
NON_NAME_TOKENS = {
    "유진",
    "한울",
    "관리자",
    "주간",
    "야간",
    "석간",
    "파트타임",
    "휴무",
    "연차",
    "결근",
    "반차",
    "조퇴",
    "교육",
    "신규",
}
MAX_OCR_PIXELS = 40_000_000


def detect_work_date(text: str) -> str:
    full = re.search(
        r"(20\d{2})\s*(?:년|[-./])\s*(\d{1,2})\s*(?:월|[-./])\s*(\d{1,2})",
        text,
    )
    compact = re.search(r"(20\d{2})(\d{2})(\d{2})", text)
    match = full or compact
    if not match:
        return ""
    try:
        return (
            datetime(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            .date()
            .isoformat()
        )
    except ValueError:
        return ""


def _candidate_name(tokens: list[str]) -> str:
    for token in tokens:
        compact = re.sub(r"[^가-힣]", "", token)
        if (
            2 <= len(compact) <= 5
            and not HEADER_PATTERN.search(compact)
            and not CATEGORY_PATTERN.fullmatch(compact)
            and compact not in NON_NAME_TOKENS
        ):
            return NAME_ALIASES.get(compact, compact)
    return ""


def parse_region_text(
    text: str,
    *,
    region_id: str,
    side: Literal["left", "right"],
    default_section: str,
) -> list[ManualRow]:
    rows: list[ManualRow] = []
    for source_row, raw_line in enumerate(text.splitlines(), start=1):
        line = re.sub(r"\s+", " ", raw_line.replace("|", " ")).strip()
        if not line or HEADER_PATTERN.search(line):
            continue
        raw_times = TIME_PATTERN.findall(line)
        times = [normalize_time(value) for value in raw_times]
        times = [value for value in times if value]
        status_match = STATUS_PATTERN.search(line)
        if not times and not status_match:
            continue
        without_times = TIME_PATTERN.sub(" ", line)
        tokens = [token for token in without_times.split() if token]
        name = _candidate_name(tokens)
        if not name:
            continue
        category = next((token for token in tokens if CATEGORY_PATTERN.fullmatch(token)), "")
        company = next((token for token in tokens if token in {"유진", "한울"}), "유진")
        manual_in = times[-2] if len(times) >= 2 else (times[0] if times else None)
        manual_out = times[-1] if len(times) >= 2 else None
        rows.append(
            ManualRow(
                source_row=source_row,
                side=side,
                panel_index=1 if side == "right" else 0,
                section=default_section,
                company=company,
                name=name,
                category=category,
                manual_in=manual_in,
                manual_out=manual_out,
                note=status_match.group(0) if status_match else "",
                review_required=True,
            )
        )
    return rows


def _tesseract_image_to_string(image: Image.Image, language: str) -> str:
    try:
        import pytesseract
    except ImportError as exc:
        raise RuntimeError(
            "로컬 OCR을 사용하려면 'pip install pytesseract'와 Tesseract 프로그램이 필요합니다."
        ) from exc
    return str(pytesseract.image_to_string(image, lang=language, config="--psm 6"))


def create_ocr_candidate(
    image_path: Path,
    output_path: Path,
    *,
    language: str = "kor+eng",
) -> Path:
    """Split one photo, OCR the regions, globally deduplicate, and write JSON."""

    with Image.open(image_path) as source:
        corrected = ImageOps.exif_transpose(source)
        width, height = corrected.size
        if width <= 0 or height <= 0 or width * height > MAX_OCR_PIXELS:
            raise ValueError("OCR 이미지의 크기가 안전 범위를 벗어났습니다.")
        image = corrected.convert("RGB")
    width, height = image.size
    all_text: list[str] = []
    deduplicated: dict[tuple[str, str], ManualRow] = {}
    try:
        for region_id, x, y, region_width, region_height, side, section in OCR_REGIONS:
            crop = image.crop(
                (
                    round(width * x),
                    round(height * y),
                    round(width * (x + region_width)),
                    round(height * (y + region_height)),
                )
            )
            text = _tesseract_image_to_string(crop, language)
            all_text.append(text)
            for row in parse_region_text(
                text,
                region_id=region_id,
                side=side,
                default_section=section,
            ):
                # Global deduplication prevents overlapping crops from creating two workers.
                key = (row.side, re.sub(r"\s+", "", row.name))
                existing = deduplicated.get(key)
                if not existing:
                    deduplicated[key] = row
                else:
                    existing.manual_in = existing.manual_in or row.manual_in
                    existing.manual_out = existing.manual_out or row.manual_out
                    existing.category = existing.category or row.category
                    existing.section = existing.section or row.section
                    existing.note = existing.note or row.note
    finally:
        image.close()

    detected_date = detect_work_date("\n".join(all_text))
    if not detected_date:
        raise ValueError("사진에서 근무일자를 찾지 못했습니다.")
    document = IntermediateDocument(
        work_date=date.fromisoformat(detected_date),
        workers=list(deduplicated.values()),
        review_items=[
            {
                "category": "OCR 전체 검수 필요",
                "detail": "모든 이름·시간·구간·노란색 여부를 원본 사진과 대조해 주세요.",
            }
        ],
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(document.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return output_path

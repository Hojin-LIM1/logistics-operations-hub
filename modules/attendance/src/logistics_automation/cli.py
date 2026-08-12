"""Command-line interface for Python v3."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .models import AutomationConfig, ProcessingRequest
from .ocr import create_ocr_candidate
from .service import process_attendance


def _load_config(path: Path | None) -> AutomationConfig:
    if path is None:
        return AutomationConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"설정 JSON 문법 오류({exc.lineno}행): {exc.msg}") from exc
    return AutomationConfig.model_validate(raw)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="logistics-v3",
        description="수기 출퇴근부·CAPS 월별 누적 자동화 Python v3",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    process = subparsers.add_parser("process", help="검수 JSON과 엑셀을 처리합니다.")
    process.add_argument("--manual-json", required=True, type=Path)
    process.add_argument("--caps", required=True, type=Path)
    process.add_argument("--attendance-target", required=True, type=Path)
    process.add_argument("--caps-target", required=True, type=Path)
    process.add_argument("--output-dir", required=True, type=Path)
    process.add_argument("--config", type=Path)

    ocr = subparsers.add_parser("ocr", help="사진에서 검수 전 OCR 후보 JSON을 만듭니다.")
    ocr.add_argument("--image", required=True, type=Path)
    ocr.add_argument("--output", required=True, type=Path)
    ocr.add_argument("--language", default="kor+eng")

    demo = subparsers.add_parser("demo", help="개인정보 없는 예제로 전체 파이프라인을 실행합니다.")
    demo.add_argument("--output-dir", required=True, type=Path)

    subparsers.add_parser("gui", help="현장 작업자용 파일 선택 화면을 엽니다.")
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "process":
            result = process_attendance(
                ProcessingRequest(
                    manual_json=args.manual_json,
                    caps_file=args.caps,
                    attendance_target=args.attendance_target,
                    caps_target=args.caps_target,
                    output_dir=args.output_dir,
                    config=_load_config(args.config),
                )
            )
            print(
                json.dumps(
                    result.model_dump(mode="json"),
                    ensure_ascii=False,
                    indent=2,
                )
            )
        elif args.command == "ocr":
            output = create_ocr_candidate(args.image, args.output, language=args.language)
            print(f"OCR 후보 JSON 생성: {output}")
            print("검수 후 review_required와 review_items를 정리해야 최종 처리할 수 있습니다.")
        elif args.command == "demo":
            from .demo import create_and_run_demo

            result = create_and_run_demo(args.output_dir)
            print(
                json.dumps(
                    result.model_dump(mode="json"),
                    ensure_ascii=False,
                    indent=2,
                )
            )
        elif args.command == "gui":
            from .gui import main as gui_main

            gui_main()
    except (OSError, RuntimeError, ValueError, ValidationError) as exc:
        print(f"처리할 수 없습니다: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

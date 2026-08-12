"""Pydantic models shared by the Python v3 pipeline.

The models deliberately reject unknown configuration fields. A misspelled policy
setting must stop before an Excel workbook is changed.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


class AutomationConfig(BaseModel):
    """Runtime policy values that may be changed without editing business logic."""

    model_config = ConfigDict(extra="forbid")

    company_prefix: str = "(유진)"
    name_aliases: dict[str, str] = Field(
        default_factory=lambda: {"전현민": "천현민", "서향규": "서형규"}
    )
    highlight_names: list[str] = Field(default_factory=lambda: ["김백용", "김건우"])
    time_tolerance_minutes: int = 0
    attendance_template_sheet: str = "출근부찐"
    caps_template_sheet: str = ""
    formula_mode: Literal["xlookup", "values"] = "xlookup"
    max_file_size_mb: int = 25

    @field_validator("time_tolerance_minutes")
    @classmethod
    def validate_tolerance(cls, value: int) -> int:
        if not 0 <= value <= 180:
            raise ValueError("time_tolerance_minutes는 0~180분이어야 합니다.")
        return value

    @field_validator("max_file_size_mb")
    @classmethod
    def validate_file_size(cls, value: int) -> int:
        if not 1 <= value <= 100:
            raise ValueError("max_file_size_mb는 1~100MB이어야 합니다.")
        return value


class ManualRow(BaseModel):
    """One human-reviewed row extracted from the handwritten attendance sheet."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    source_row: int = Field(default=0, ge=0)
    side: Literal["left", "right"] = "left"
    panel_index: int = Field(default=0, ge=0, le=1)
    section: str = ""
    company: str = Field(
        default="유진",
        validation_alias=AliasChoices("company", "affiliation", "소속"),
    )
    name: str = Field(validation_alias=AliasChoices("name", "name_raw", "name_normalized", "성명"))
    category: str = Field(default="", validation_alias=AliasChoices("category", "구분"))
    manual_in: str | None = Field(
        default=None,
        validation_alias=AliasChoices("manual_in", "check_in", "출근"),
    )
    manual_out: str | None = Field(
        default=None,
        validation_alias=AliasChoices("manual_out", "check_out", "퇴근"),
    )
    note: str = Field(
        default="",
        validation_alias=AliasChoices("note", "original_note", "비고"),
    )
    name_yellow: bool = False
    ocr_confidence: float | None = Field(default=None, ge=0, le=1)
    review_required: bool
    cancelled: bool = False


class IntermediateDocument(BaseModel):
    """Reviewed interchange document between OCR and deterministic Excel output."""

    model_config = ConfigDict(extra="forbid")

    work_date: date
    workers: list[ManualRow]
    review_items: list[dict[str, object]] = Field(default_factory=list)


class CapsEvent(BaseModel):
    """A normalized event or explicit check-in/check-out row from CAPS."""

    name: str
    work_date: date | None = None
    check_in: str | None = None
    check_out: str | None = None
    event_time: str | None = None
    event_type: str = ""
    source_row: int = Field(default=0, ge=0)


class CapsAggregate(BaseModel):
    """Earliest arrival and latest departure for one normalized worker name."""

    name: str
    check_in: str | None
    check_out: str | None
    source_rows: list[int] = Field(default_factory=list)


class ValidationIssue(BaseModel):
    """A review item written to the validation sheet."""

    category: str
    name: str = ""
    sheet_name: str = ""
    source_row: int = 0
    manual_value: str = ""
    caps_value: str = ""
    detail: str
    action_required: bool = True


class ReportRow(BaseModel):
    """Final deterministic values for attendance and CAPS output sheets."""

    source_row: int
    work_date: date
    display_name: str
    lookup_name: str
    position: str
    section: str
    category: str
    company: str
    manual_in: str | None
    manual_out: str | None
    caps_in: str | None
    caps_out: str | None
    output_in: str | None
    output_out: str | None
    attendance_note: str
    caps_note: str
    highlighted: bool
    manual_highlighted: bool
    panel_index: int
    review_required: bool


class ProcessingSummary(BaseModel):
    total_people: int
    normal_count: int
    issue_count: int
    missing_caps_count: int
    mismatch_count: int
    caps_only_count: int
    unclassified_count: int


class ProcessingRequest(BaseModel):
    """Filesystem inputs used by the local CLI/desktop application."""

    model_config = ConfigDict(extra="forbid")

    manual_json: Path
    caps_file: Path
    attendance_target: Path
    caps_target: Path
    output_dir: Path
    config: AutomationConfig = Field(default_factory=AutomationConfig)


class ProcessingResult(BaseModel):
    attendance_output: Path
    caps_output: Path
    intermediate_json: Path
    execution_log: Path
    work_date: date
    caps_file_date: date
    caps_reference_sheet: str
    validation_sheet: str
    summary: ProcessingSummary
    issues: list[ValidationIssue]

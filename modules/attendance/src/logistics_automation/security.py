"""Local file validation and conservative OOXML archive inspection."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

MAX_ZIP_ENTRIES = 2048
MAX_UNCOMPRESSED_BYTES = 128 * 1024 * 1024
MAX_COMPRESSION_RATIO = 120
FORBIDDEN_PARTS = re.compile(
    r"(?:^|/)(?:vbaProject\.bin|activeX/|embeddings/.*(?:ole|bin)|externalLinks/)",
    re.IGNORECASE,
)


def validate_input_file(
    path: Path,
    *,
    allowed_extensions: set[str],
    max_file_size_mb: int,
    inspect_ooxml: bool = True,
) -> Path:
    """Validate a local input without modifying it."""

    resolved = path.expanduser().resolve(strict=True)
    if not resolved.is_file():
        raise ValueError(f"입력 파일이 아닙니다: {path}")
    if resolved.suffix.lower() not in allowed_extensions:
        expected = ", ".join(sorted(allowed_extensions))
        raise ValueError(f"지원하지 않는 파일 형식입니다: {resolved.name} (허용: {expected})")
    size = resolved.stat().st_size
    if size == 0:
        raise ValueError(f"빈 파일은 처리할 수 없습니다: {resolved.name}")
    if size > max_file_size_mb * 1024 * 1024:
        raise ValueError(f"{max_file_size_mb}MB를 초과한 파일입니다: {resolved.name}")
    if inspect_ooxml and resolved.suffix.lower() in {".xlsx", ".xlsm"}:
        inspect_ooxml_archive(resolved)
    return resolved


def inspect_ooxml_archive(path: Path) -> None:
    """Reject zip bombs and executable/linked OOXML content before openpyxl."""

    if not zipfile.is_zipfile(path):
        raise ValueError(f"정상적인 OOXML 파일이 아닙니다: {path.name}")
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ZIP_ENTRIES:
            raise ValueError(f"OOXML 내부 파일 수가 안전 한도를 초과합니다: {path.name}")
        total_uncompressed = sum(item.file_size for item in entries)
        total_compressed = sum(max(item.compress_size, 1) for item in entries)
        if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
            raise ValueError(f"OOXML 예상 압축 해제 크기가 안전 한도를 초과합니다: {path.name}")
        if total_uncompressed / max(total_compressed, 1) > MAX_COMPRESSION_RATIO:
            raise ValueError(f"OOXML 압축률이 비정상적으로 높습니다: {path.name}")
        for item in entries:
            normalized = item.filename.replace("\\", "/").lstrip("/")
            if ".." in Path(normalized).parts:
                raise ValueError(f"OOXML 내부 경로가 안전하지 않습니다: {path.name}")
            if FORBIDDEN_PARTS.search(normalized):
                raise ValueError(
                    f"매크로·ActiveX·OLE·외부 연결이 포함되어 안전하게 중단했습니다: {path.name}"
                )

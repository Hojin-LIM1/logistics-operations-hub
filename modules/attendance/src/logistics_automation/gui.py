"""Small desktop launcher for field workers using only Python's Tk toolkit."""

from __future__ import annotations

import threading
import tkinter as tk
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .models import ProcessingRequest
from .service import process_attendance


class AttendanceWindow(tk.Tk):
    """File picker that keeps all workbook paths visible before processing."""

    def __init__(self) -> None:
        super().__init__()
        self.title("출퇴근 자동화 Python v3")
        self.geometry("820x470")
        self.minsize(760, 430)
        self.paths: dict[str, tk.StringVar] = {
            "manual_json": tk.StringVar(),
            "caps_file": tk.StringVar(),
            "attendance_target": tk.StringVar(),
            "caps_target": tk.StringVar(),
            "output_dir": tk.StringVar(value=str(Path.home() / "Desktop" / "출퇴근_결과")),
        }
        self.status = tk.StringVar(value="검수 완료 JSON과 세 엑셀 파일을 선택해 주세요.")
        self._build()

    def _build(self) -> None:
        root = ttk.Frame(self, padding=24)
        root.pack(fill="both", expand=True)
        ttk.Label(
            root,
            text="수기 출퇴근부 · CAPS 자동화",
            font=("맑은 고딕", 18, "bold"),
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        ttk.Label(
            root,
            text="원본은 변경하지 않고 선택한 결과 폴더에 새 파일을 만듭니다.",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 20))

        fields: list[tuple[str, str, list[tuple[str, str]]]] = [
            ("manual_json", "검수 완료 OCR JSON", [("JSON", "*.json")]),
            ("caps_file", "CAPS 원본", [("Excel", "*.xls *.xlsx")]),
            ("attendance_target", "월별 출근부 누적본", [("Excel", "*.xlsx")]),
            ("caps_target", "월별 CAPS 누적본", [("Excel", "*.xlsx")]),
        ]
        for row, (key, label, file_types) in enumerate(fields, start=2):
            ttk.Label(root, text=label).grid(row=row, column=0, sticky="w", pady=7)
            ttk.Entry(root, textvariable=self.paths[key], width=72).grid(
                row=row, column=1, sticky="ew", padx=12, pady=7
            )
            ttk.Button(
                root,
                text="선택",
                command=partial(self._choose_file, key, file_types),
            ).grid(row=row, column=2, pady=7)

        ttk.Label(root, text="결과 폴더").grid(row=6, column=0, sticky="w", pady=7)
        ttk.Entry(root, textvariable=self.paths["output_dir"], width=72).grid(
            row=6, column=1, sticky="ew", padx=12, pady=7
        )
        ttk.Button(root, text="선택", command=self._choose_output).grid(row=6, column=2, pady=7)

        ttk.Separator(root).grid(row=7, column=0, columnspan=3, sticky="ew", pady=18)
        ttk.Label(root, textvariable=self.status, wraplength=710).grid(
            row=8, column=0, columnspan=3, sticky="w"
        )
        self.run_button = ttk.Button(root, text="검증 후 결과 파일 만들기", command=self._start)
        self.run_button.grid(row=9, column=0, columnspan=3, pady=22, ipadx=28, ipady=8)
        root.columnconfigure(1, weight=1)

    def _choose_file(self, key: str, file_types: list[tuple[str, str]]) -> None:
        selected = filedialog.askopenfilename(filetypes=file_types)
        if selected:
            self.paths[key].set(selected)

    def _choose_output(self) -> None:
        selected = filedialog.askdirectory()
        if selected:
            self.paths["output_dir"].set(selected)

    def _start(self) -> None:
        missing = [key for key, value in self.paths.items() if not value.get().strip()]
        if missing:
            messagebox.showerror("필수 파일 누락", "모든 파일과 결과 폴더를 선택해 주세요.")
            return
        self.run_button.state(["disabled"])
        self.status.set("파일과 날짜를 검증하고 있습니다…")
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            result = process_attendance(
                ProcessingRequest(
                    manual_json=Path(self.paths["manual_json"].get()),
                    caps_file=Path(self.paths["caps_file"].get()),
                    attendance_target=Path(self.paths["attendance_target"].get()),
                    caps_target=Path(self.paths["caps_target"].get()),
                    output_dir=Path(self.paths["output_dir"].get()),
                )
            )
        except Exception as exc:  # The worker reports a sanitized message on the UI thread.
            self.after(0, self._failed, str(exc))
            return
        self.after(
            0,
            self._completed,
            str(result.attendance_output),
            str(result.caps_output),
            result.summary.issue_count,
        )

    def _failed(self, message: str) -> None:
        self.run_button.state(["!disabled"])
        self.status.set("처리를 중단했습니다. 아래 오류를 확인해 주세요.")
        messagebox.showerror("처리할 수 없습니다", message)

    def _completed(self, attendance: str, caps: str, issue_count: int) -> None:
        self.run_button.state(["!disabled"])
        self.status.set(f"완료 · 검증 항목 {issue_count}개")
        messagebox.showinfo(
            "처리 완료",
            f"출근부:\n{attendance}\n\nCAPS:\n{caps}\n\n검증 리포트를 확인해 주세요.",
        )


def main() -> None:
    AttendanceWindow().mainloop()

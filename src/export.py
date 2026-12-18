"""저장 공고 Excel 내보내기 (17개 열, 지원 완료는 초록·마감 지남은 회색 글씨)."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Callable, Iterable

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from commute import STATUS_TEXT
from models import Job

HEADER_FILL = PatternFill("solid", fgColor="E8EEF7")
EXPIRED_FONT = Font(color="9A9A9A")
APPLIED_FONT = Font(color="1E8E3E")


def _value(x):
    """None은 빈칸으로 (0으로 바꾸지 않는다)."""
    return "" if x is None else x


Column = tuple[str, int, Callable[[Job, datetime], object]]
COLUMNS: list[Column] = [
    ("회사", 18, lambda j, now: j.company),
    ("공고명", 42, lambda j, now: j.title),
    ("근무지", 16, lambda j, now: j.location),
    ("경력", 10, lambda j, now: j.career),
    ("학력", 10, lambda j, now: j.education),
    ("마감일시", 17, lambda j, now: j.deadline_label(with_year=True) if j.deadline else (j.deadline_raw or "확인 필요")),
    ("D-day", 7, lambda j, now: j.d_day_label(now)),
    ("평점", 6, lambda j, now: _value(j.rating and j.rating.rating)),
    ("리뷰 수", 8, lambda j, now: _value(j.rating and j.rating.review_count)),
    ("직선거리(km)", 11, lambda j, now: _value(j.commute and j.commute.straight_km)),
    ("자동차(분)", 11, lambda j, now: _value(j.commute and j.commute.drive_min)),
    ("통근 비고", 12, lambda j, now: STATUS_TEXT.get(j.commute.status, j.commute.status) if j.commute else ""),
    ("지원 완료", 9, lambda j, now: "O" if j.applied else ""),
    ("메모", 30, lambda j, now: j.memo),
    ("검색어", 16, lambda j, now: j.field_name),
    ("원문", 10, lambda j, now: "열기"),
    ("출처", 14, lambda j, now: j.source_label),
]
TITLES = [title for title, _, _ in COLUMNS]
LINK_COL = TITLES.index("원문") + 1
MEMO_COL = TITLES.index("메모") + 1


def export_xlsx(jobs: Iterable[Job], path: Path | str, today: date | None = None,
                now: datetime | None = None) -> Path:
    """공고 목록을 xlsx로 저장한다. now(또는 today)는 D-day·마감 지남 판단 기준."""
    now = now or (datetime.combine(today, datetime.min.time()) if today else datetime.now())
    wb = Workbook()
    ws = wb.active
    ws.title = "저장 공고"
    ws.append(TITLES)
    for i, (_, width, _) in enumerate(COLUMNS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width
        header = ws.cell(row=1, column=i)
        header.font, header.fill = Font(bold=True), HEADER_FILL
        header.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"

    for row, job in enumerate(jobs, start=2):
        font = APPLIED_FONT if job.applied else (EXPIRED_FONT if job.is_expired(now) else None)
        for col, (_, _, make) in enumerate(COLUMNS, start=1):
            value = make(job, now)
            cell = ws.cell(row=row, column=col)
            if isinstance(value, str):
                # 공고명이나 메모가 '='로 시작해도 수식으로 실행하지 않는다.
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
                cell.data_type = "s"
            else:
                cell.value = value
            if font is not None and col != LINK_COL:
                cell.font = font
        link = ws.cell(row=row, column=LINK_COL)
        if job.url.startswith(("https://", "http://")):
            link.hyperlink, link.style = job.url, "Hyperlink"
        ws.cell(row=row, column=MEMO_COL).alignment = Alignment(wrap_text=True, vertical="top")

    ws.auto_filter.ref = ws.dimensions
    path = Path(path)
    wb.save(path)
    return path

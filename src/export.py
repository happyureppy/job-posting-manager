"""저장 공고를 Excel(.xlsx)로 내보내기.

마감이 지난 공고는 회색 글씨로 표시한다.
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Callable, Iterable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from commute import STATUS_TEXT
from models import Job

HEADER_FILL = PatternFill("solid", fgColor="E8EEF7")
EXPIRED_FONT = Font(color="9A9A9A")


def _value(x):
    """None은 빈 칸으로."""
    return "" if x is None else x


# (제목, 너비, 값 만드는 함수(job, now))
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
    ("대중교통(분)", 11, lambda j, now: _value(j.commute and j.commute.transit_min)),
    ("통근 비고", 12, lambda j, now: STATUS_TEXT.get(j.commute.status, j.commute.status) if j.commute else ""),
    ("관심", 6, lambda j, now: "O" if j.interested else ""),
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
    """now(또는 today)는 D-day·마감 지남 판단 기준. 주지 않으면 현재 시각."""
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

    for job in jobs:
        ws.append([make(job, now) for _, _, make in COLUMNS])
        row = ws.max_row
        link = ws.cell(row=row, column=LINK_COL)
        link.hyperlink, link.style = job.url, "Hyperlink"
        ws.cell(row=row, column=MEMO_COL).alignment = Alignment(wrap_text=True, vertical="top")
        if job.is_expired(now):
            for col in range(1, len(COLUMNS) + 1):
                ws.cell(row=row, column=col).font = EXPIRED_FONT

    ws.auto_filter.ref = ws.dimensions
    path = Path(path)
    wb.save(path)
    return path

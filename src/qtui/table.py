"""공고 목록 표: 모델(JobTableModel)과 표(JobTableView).

- 맨 왼쪽 칸의 체크를 누르면 저장/저장 취소, 다른 칸을 두 번 누르면 원문을 연다.
- 목록 아래 빈 곳을 누르면 선택이 풀린다 (그러면 '통근 조회'·'평점 조회'가 화면의 공고 전체를 대상으로 한다).
- 저장한 공고는 파란 글씨, 마감이 지난 공고는 회색 글씨.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView

from commute import commute_text
from models import Job
from qtui import theme

RATING_TEXT = {"no_match": "기업 확인 필요", "no_review": "리뷰 없음", "failed": "조회 실패", "pending": ""}
GEO_TEXT = {"address": "상세 주소", "place": "회사명 검색", "district": "시·구 단위(대략)"}

# (칸 이름, 제목, 처음 폭)
# 출처·경력·학력·주소는 오른쪽 상세 패널에 보여 준다 (표는 비교에 필요한 칸만)
COLUMNS = [("mark", "저장", 46), ("dday", "D-day", 58), ("deadline", "마감", 92), ("company", "회사", 132),
           ("title", "공고명", 260), ("location", "근무지", 104), ("rating", "평점", 92), ("commute", "통근", 118)]
COL = {name: i for i, (name, _, _) in enumerate(COLUMNS)}


def rating_text(job: Job) -> str:
    """'4.1 (10)', 조회 실패 시 이전 평점에 '(갱신 실패)', 평점이 없으면 상태 문구."""
    r = job.rating
    if not r:
        return ""
    if r.rating is not None:
        note = "" if r.rating_status == "ok" else " (갱신 실패)"
        return f"{r.rating:.1f} ({r.review_count}){note}"
    return RATING_TEXT.get(r.rating_status, r.rating_status)


class JobTableModel(QAbstractTableModel):
    def __init__(self, on_toggle: Callable[[Job], None]):
        super().__init__()
        self.jobs: list[Job] = []
        self.now = datetime.now()
        self.on_toggle = on_toggle

    def set_jobs(self, jobs: list[Job], now: datetime) -> None:
        self.beginResetModel()
        self.jobs, self.now = list(jobs), now
        self.endResetModel()

    # ---- Qt 모델 기본 ----
    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802 (Qt 이름 규칙)
        return 0 if parent.isValid() else len(self.jobs)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section][1]
        return None

    def flags(self, index):
        f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == COL["mark"]:
            f |= Qt.ItemFlag.ItemIsUserCheckable
        return f

    def text(self, job: Job, column: int) -> str:
        name = COLUMNS[column][0]
        return {
            "mark": "",
            "dday": job.d_day_label(self.now),
            "deadline": job.deadline_label(),
            "company": job.company,
            "title": job.title,
            "location": job.location or "확인 필요",
            "rating": rating_text(job),
            "commute": commute_text(job.commute),
        }[name]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        job, col = self.jobs[index.row()], index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return self.text(job, col)
        if role == Qt.ItemDataRole.CheckStateRole and col == COL["mark"]:
            return Qt.CheckState.Checked if job.saved else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.ForegroundRole:
            if job.is_expired(self.now):
                return QColor(theme.EXPIRED)
            if job.saved:
                return QColor(theme.BLUE)
        if role == Qt.ItemDataRole.FontRole and col in (COL["title"], COL["dday"]) and job.saved \
                and not job.is_expired(self.now):
            f = QFont()
            f.setBold(True)
            return f
        if role == Qt.ItemDataRole.TextAlignmentRole and col in (COL["mark"], COL["dday"]):
            return int(Qt.AlignmentFlag.AlignCenter)
        if role == Qt.ItemDataRole.ToolTipRole and col in (COL["rating"], COL["commute"], COL["location"]):
            return self.text(job, col) or None
        if role == Qt.ItemDataRole.ToolTipRole and col == COL["title"]:
            return f"{job.company}\n{job.title}\n{job.source_label} · {job.career or '경력 확인 필요'}\n(두 번 누르면 원문 열기)"
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):  # noqa: N802
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == COL["mark"]:
            self.on_toggle(self.jobs[index.row()])   # 실제 저장·새로 고침은 화면 쪽에서
            return True
        return False


class JobTableView(QTableView):
    """빈 곳을 누르면 선택 해제, 두 번 누르면 원문 열기(체크 칸 제외)."""

    def __init__(self, model: JobTableModel, on_open: Callable[[Job], None]):
        super().__init__()
        self.setModel(model)
        self.on_open = on_open
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(34)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setStretchLastSection(False)
        for i, (name, _, width) in enumerate(COLUMNS):
            self.setColumnWidth(i, width)
        header.setSectionResizeMode(COL["title"], QHeaderView.ResizeMode.Stretch)
        self.doubleClicked.connect(self._double)

    def mousePressEvent(self, event):  # noqa: N802
        if not self.indexAt(event.position().toPoint()).isValid():
            self.clearSelection()
            return
        super().mousePressEvent(event)

    def _double(self, index) -> None:
        if index.isValid() and index.column() != COL["mark"]:
            self.on_open(self.model().jobs[index.row()])

    def selected_jobs(self) -> list[Job]:
        rows = sorted({i.row() for i in self.selectionModel().selectedRows()})
        return [self.model().jobs[r] for r in rows]

    def visible_jobs(self) -> list[Job]:
        return list(self.model().jobs)

    def select_keys(self, keys: set) -> None:
        """새로 고침 뒤에도 같은 공고를 다시 선택한다."""
        sm = self.selectionModel()
        for r, job in enumerate(self.model().jobs):
            if job.key in keys:
                sm.select(self.model().index(r, 0),
                          sm.SelectionFlag.Select | sm.SelectionFlag.Rows)
